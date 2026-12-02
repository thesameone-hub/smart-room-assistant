"""Materialize a reviewed source profile from pinned Git blobs and hashed overlays."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import unicodedata

MAX_FILE = 16 * 1024 * 1024
MAX_ENTRIES = 2048
ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9]|conin\$|conout\$)(?:\.|$)")
BLOCKED_NAMES = {
    ".git", ".esphome", ".venv", ".agents", ".codex", ".aws", ".env", ".gitmodules",
    "secrets.yaml", "secrets.local.yaml",
    "project_status.md", "session_handover.md", "known_issues.md", "deployment_registry.json",
    "stock_icons.h", "gen_stock_icons.py", "test_gen_stock_icons.py", "cgdn1_win_ble_provision.py",
    "backup-routers-hook.sh",
}
BLOCKED_SUFFIXES = {
    ".bin", ".img", ".elf", ".map", ".o", ".a", ".exe", ".dll", ".pyd", ".so", ".hex",
    ".key", ".pem", ".pfx", ".p12", ".der", ".crt", ".zip", ".gz", ".xz", ".7z", ".log",
}
ASSET_HEADERS = {".ttf": b"\x00\x01\x00\x00", ".png": b"\x89PNG\r\n\x1a\n", ".woff2": b"wOF2"}


class ExportError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical_part(part):
    return unicodedata.normalize("NFKC", part).casefold()


def safe_name(value):
    if type(value) is not str or not 1 <= len(value) <= 240 or unicodedata.normalize("NFC", value) != value:
        raise ExportError("invalid or non-normalized path")
    components = value.split("/")
    for original in components:
        part = canonical_part(original)
        if (not part or part in (".", "..") or part.endswith((" ", ".")) or len(part) > 128
                or any(c in '<>:"/\\|?*' or unicodedata.category(c).startswith("C") for c in part)
                or part in BLOCKED_NAMES or RESERVED.match(part) or part.startswith((".env.", ".cgdn1_ota_state"))
                or part.endswith(("~", ".local.json", ".local.yaml"))
                or "private-backup" in part or "firmware-archive" in part
                or Path(part).suffix in BLOCKED_SUFFIXES):
            raise ExportError("forbidden source or destination path")
    return value


def unique_paths(paths):
    known = {}
    files = set()
    for name in paths:
        parent = ()
        parts = safe_name(name).split("/")
        for part in parts:
            if parent in files:
                raise ExportError("file also used as a directory")
            key = parent + (canonical_part(part),)
            prior = known.setdefault(key, part)
            if prior != part:
                raise ExportError("case or Unicode collision")
            parent = key
        if parent in files:
            raise ExportError("duplicate path")
        files.add(parent)
    if any(key[:i] in files for key in files for i in range(1, len(key))):
        raise ExportError("file also used as a directory")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ExportError("duplicate JSON key")
        result[key] = value
    return result


def lstat_safe(path, *, absent=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if absent:
            return None
        raise ExportError("required input is missing") from None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ExportError("link or reparse point")
    if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        raise ExportError("hardlinked file")
    return info


def absolute_safe(path, *, absent=False):
    path = Path(os.path.abspath(path))
    for parent in reversed(path.parents):
        if not stat.S_ISDIR(lstat_safe(parent).st_mode):
            raise ExportError("expected directory")
    lstat_safe(path, absent=absent)
    return path


def bounded_read(path):
    info = lstat_safe(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
        raise ExportError("input is too large or is not a regular file")
    with path.open("rb") as file:
        data = file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ExportError("input exceeds file size limit")
    return data


def read_json(path):
    return json.loads(bounded_read(absolute_safe(path)), object_pairs_hook=unique_keys)


@dataclass(frozen=True)
class Entry:
    path: str
    kind: str
    source: str
    mode: str
    sha256: str

    @classmethod
    def parse(cls, value):
        if type(value) is not dict or value.keys() != {"path", "kind", "source", "mode", "sha256", "approvals"}:
            raise ExportError("invalid manifest entry")
        if value["approvals"] != {"source": "approved", "privacy": "approved", "license": "approved"}:
            raise ExportError("missing release approvals")
        if (value["kind"] not in ("git", "overlay") or value["mode"] not in ("100644", "100755")
                or type(value["sha256"]) is not str or not DIGEST.fullmatch(value["sha256"])):
            raise ExportError("invalid source kind, mode, or hash")
        safe_name(value["path"])
        safe_name(value["source"])
        return cls(**{key: item for key, item in value.items() if key != "approvals"})


def load_manifest(path):
    data = read_json(path)
    if type(data) is dict and "format" in data:
        if (data.keys() != {"format", "source_commit", "files"} or type(data["format"]) is not int
                or data["format"] != 1 or type(data["files"]) is not list
                or type(data["source_commit"]) is not str
                or not re.fullmatch(r"[0-9a-f]{40}", data["source_commit"])):
            raise ExportError("invalid packet manifest")
        files = []
        for item in data["files"]:
            if type(item) is not dict or item.keys() != {
                "source_kind", "source_path", "destination_path", "git_mode", "sha256", "license_status", "privacy_status"
            } or item["sha256"] == "0" * 64:
                raise ExportError("invalid packet manifest entry")
            kind = {"candidate_git_blob": "git", "reviewed_public_overlay": "overlay"}.get(item["source_kind"])
            files.append(dict(kind=kind, source=item["source_path"], path=item["destination_path"],
                              mode=item["git_mode"], sha256=item["sha256"],
                              approvals={"source": "approved", "license": item["license_status"],
                                         "privacy": item["privacy_status"]}))
        data = dict(version=1, commit=data["source_commit"], profile="full-source", files=files)
    if (type(data) is not dict or data.keys() != {"version", "commit", "profile", "files"}
            or type(data["version"]) is not int or data["version"] != 1 or type(data["commit"]) is not str
            or not ID.fullmatch(data["commit"]) or type(data["profile"]) is not str
            or type(data["files"]) is not list or not 1 <= len(data["files"]) <= MAX_ENTRIES):
        raise ExportError("invalid manifest")
    entries = [Entry.parse(value) for value in data["files"]]
    unique_paths(entry.path for entry in entries)
    for kind in ("git", "overlay"):
        unique_paths(dict.fromkeys(entry.source for entry in entries if entry.kind == kind))
    return data["commit"], data["profile"], sorted(entries, key=lambda entry: entry.path)


def match_policy(path, profile, entries):
    policy = read_json(path)
    if (type(policy) is not dict or policy.keys() != {"version", "profiles"}
            or type(policy["version"]) is not int or policy["version"] != 1
            or type(policy["profiles"]) is not dict):
        raise ExportError("invalid policy")
    expected = policy["profiles"].get(profile)
    exact = {entry.path: {"kind": entry.kind, "source": entry.source, "mode": entry.mode} for entry in entries}
    if expected != exact:
        raise ExportError("manifest and exact profile paths differ")


def git(source, *args):
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    environment.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0",
                       GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    result = subprocess.run(["git", "-c", "protocol.allow=never", "--literal-pathspecs", "-C", str(source), *args],
                            capture_output=True, env=environment)
    if result.returncode:
        raise ExportError("required Git object or source repository is unavailable")
    return result.stdout


def leaf_under(root, relative, *, absent=False):
    path = root
    for part in relative.split("/"):
        path = path / part
        if lstat_safe(path, absent=absent) is None:
            return None
    return path


def check_bytes(entry, data):
    if sha(data) != entry.sha256:
        raise ExportError(f"hash mismatch for {entry.path}")
    suffix = Path(entry.path).suffix.lower()
    if suffix in ASSET_HEADERS:
        if not data.startswith(ASSET_HEADERS[suffix]):
            raise ExportError(f"invalid file signature for {entry.path}")
    elif b"\0" in data:
        raise ExportError(f"binary content at {entry.path}")
    else:
        data.decode("utf-8")


def materialize(source, overlays, commit, entries, stage):
    if git(source, "rev-parse", "--verify", commit + "^{commit}").strip().decode("ascii") != commit:
        raise ExportError("manifest must name the full commit object ID")
    for entry in entries:
        if entry.kind == "git":
            leaf_under(source, entry.source, absent=True)
            record = git(source, "ls-tree", "-z", commit, "--", entry.source).split(b"\0")
            if len(record) != 2 or record[1]:
                raise ExportError(f"missing exact Git blob for {entry.path}")
            metadata, tree_path = record[0].split(b"\t", 1)
            mode, kind, oid = metadata.decode("ascii").split(" ")
            if tree_path.decode("utf-8") != entry.source or mode != entry.mode or kind != "blob":
                raise ExportError(f"tracked path or mode mismatch for {entry.path}")
            if int(git(source, "cat-file", "-s", oid)) > MAX_FILE:
                raise ExportError(f"oversized Git blob for {entry.path}")
            data = git(source, "cat-file", "blob", oid)
        else:
            if overlays is None:
                raise ExportError("reviewed overlay directory required")
            overlay = leaf_under(overlays, entry.source)
            data = bounded_read(overlay)
            if os.name != "nt" and bool(overlay.stat().st_mode & stat.S_IXUSR) != (entry.mode == "100755"):
                raise ExportError(f"overlay mode mismatch for {entry.path}")
        check_bytes(entry, data)
        destination = stage.joinpath(*entry.path.split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        destination.chmod(0o755 if entry.mode == "100755" else 0o644)


def output_paths(folder):
    found = set()
    pending = [folder]
    while pending:
        for path in pending.pop().iterdir():
            relative = path.relative_to(folder).as_posix()
            safe_name(relative)
            info = lstat_safe(path)
            if stat.S_ISDIR(info.st_mode):
                if not any(path.iterdir()):
                    raise ExportError("unexpected empty output directory")
                pending.append(path)
            elif stat.S_ISREG(info.st_mode):
                found.add(relative)
            else:
                raise ExportError("unexpected output file type")
    unique_paths(found)
    return found


def verify_output(folder, entries):
    if output_paths(folder) != {entry.path for entry in entries}:
        raise ExportError("stale or unexpected output paths")
    for entry in entries:
        target = leaf_under(folder, entry.path)
        check_bytes(entry, bounded_read(target))
        if os.name != "nt":
            executable = bool(target.stat().st_mode & stat.S_IXUSR)
            if executable != (entry.mode == "100755"):
                raise ExportError(f"stale output mode for {entry.path}")


def export(source, policy, manifest, output, *, overlays=None, previous=None):
    source, output = absolute_safe(source), absolute_safe(output, absent=True)
    overlays = absolute_safe(overlays) if overlays is not None else None
    forbidden_roots = [source] + ([overlays] if overlays is not None else [])
    if any(output.is_relative_to(root) or root.is_relative_to(output) for root in forbidden_roots):
        raise ExportError("source, overlays, and output must be separated")
    safe_name(output.name)
    commit, profile, entries = load_manifest(manifest)
    match_policy(policy, profile, entries)
    old_entries = load_manifest(previous)[2] if previous is not None else None

    lock = output.with_name(f".{output.name}.export-lock")
    try:
        lock.mkdir()
    except FileExistsError:
        raise ExportError("output is locked") from None
    try:
        info = lstat_safe(output, absent=True)
        exists = info is not None
        if exists and not stat.S_ISDIR(info.st_mode):
            raise ExportError("output is not a directory")
        if exists and any(output.iterdir()):
            verify_output(output, old_entries if old_entries is not None else entries)
        elif old_entries is not None:
            raise ExportError("previous manifest supplied without matching output")
        with tempfile.TemporaryDirectory(prefix=".sra-export-", dir=output.parent) as temp:
            stage = Path(temp) / "next"
            stage.mkdir()
            materialize(source, overlays, commit, entries, stage)
            verify_output(stage, entries)
            if exists and old_entries is None and any(output.iterdir()):
                return
            if exists:
                old = lock / "previous"
                os.replace(output, old)
                try:
                    os.replace(stage, output)
                except OSError:
                    try:
                        os.replace(old, output)
                    except OSError as error:
                        raise ExportError("replacement failed; previous output is in the export lock directory") from error
                    raise
                shutil.rmtree(old)
            else:
                os.replace(stage, output)
    finally:
        if not any(lock.iterdir()):
            lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("source", "policy", "manifest", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--overlays", type=Path)
    parser.add_argument("--previous", type=Path, help="verified previous manifest for deletion sync")
    args = parser.parse_args()
    try:
        export(**vars(args))
    except (OSError, ValueError) as error:
        if isinstance(error, ExportError):
            parser.exit(1, f"export rejected: {error}\n")
        parser.exit(1, "export could not read or verify the specified inputs\n")


if __name__ == "__main__":
    main()
