"""Exercise exact, read-only source export and reviewed deletion sync."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from export_public import ExportError, export, safe_name, sha, unique_paths


def git(repository, *args, data=None):
    return subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "core.autocrlf=false", "-C", str(repository), *args],
        input=data, check=True, capture_output=True,
    ).stdout.strip()


def write_plan(directory, commit, entries):
    import json

    manifest = directory / "review.json"
    manifest.write_text(json.dumps({"version": 1, "commit": commit, "profile": "connected", "files": entries}),
                        encoding="utf-8")
    policy = directory / "policy.json"
    mapping = {entry["path"]: {key: entry[key] for key in ("kind", "source", "mode")} for entry in entries}
    policy.write_text(json.dumps({"version": 1, "profiles": {"connected": mapping}}), encoding="utf-8")
    return policy, manifest


def entry(path, source, data, *, kind="git", mode="100644"):
    return {"path": path, "source": source, "kind": kind, "mode": mode, "sha256": sha(data),
            "approvals": {"source": "approved", "privacy": "approved", "license": "approved"}}


@pytest.fixture
def local_source(tmp_path):
    source = tmp_path / "candidate"
    source.mkdir()
    git(source, "init", "-q")
    original = b"original source\n"
    (source / "program.py").write_bytes(original)
    (source / "remove.md").write_bytes(b"old\n")
    git(source, "add", "--", "program.py", "remove.md")
    git(source, "commit", "-m", "synthetic source")
    commit = git(source, "rev-parse", "HEAD").decode()
    return source, commit, original


def test_pinned_blobs_repeat_and_source_is_unchanged(tmp_path, local_source):
    source, commit, original = local_source
    overlays = tmp_path / "overlays"
    overlays.mkdir()
    (overlays / "readme.md").write_bytes(b"reviewed overlay\n")
    paths = [entry("program.py", "program.py", original),
             entry("README.md", "readme.md", b"reviewed overlay\n", kind="overlay")]
    policy, manifest = write_plan(tmp_path, commit, paths)
    (source / "program.py").write_bytes(b"uncommitted changes\n")
    (source / "secrets.yaml").write_bytes(b"synthetic private value\n")
    index = (source / ".git/index").read_bytes()
    refs = git(source, "show-ref")
    output = tmp_path / "public"
    export(source, policy, manifest, output, overlays=overlays)
    state = {path.name: sha(path.read_bytes()) for path in output.iterdir()}
    export(source, policy, manifest, output, overlays=overlays)
    assert state == {path.name: sha(path.read_bytes()) for path in output.iterdir()}
    assert (output / "program.py").read_bytes() == original
    assert (source / ".git/index").read_bytes() == index and git(source, "show-ref") == refs
    assert (source / "program.py").read_bytes() == b"uncommitted changes\n"
    assert not (output / ".git").exists() and not (output / "secrets.yaml").exists()


def test_reviewed_deletion_sync_rejects_unexpected_files(tmp_path, local_source):
    source, commit, original = local_source
    paths = [entry("program.py", "program.py", original), entry("remove.md", "remove.md", b"old\n")]
    policy, manifest = write_plan(tmp_path, commit, paths)
    output = tmp_path / "public"
    export(source, policy, manifest, output)
    previous = tmp_path / "previous.json"
    previous.write_bytes(manifest.read_bytes())

    policy, manifest = write_plan(tmp_path, commit, paths[:1])
    with pytest.raises(ExportError, match="stale or unexpected"):
        export(source, policy, manifest, output)
    stranger = output / "unapproved.txt"
    stranger.write_bytes(b"unknown output")
    with pytest.raises(ExportError, match="stale or unexpected"):
        export(source, policy, manifest, output, previous=previous)
    assert stranger.read_bytes() == b"unknown output"
    stranger.unlink()
    export(source, policy, manifest, output, previous=previous)
    assert {path.name for path in output.iterdir()} == {"program.py"}


@pytest.mark.parametrize("bad", [
    "../file", "folder/../file", "", "/root", "//server/share", r"C:\file", "C:/file", "x:stream",
    "foo//bar", "foo/", "AUX", "x/con.txt", "COM¹.ini", "z /file", "x.", "x/.GIT/config",
    "dev/.esphome/file", "secrets.yaml", "secrets.local.yaml", "firmware.ota.bin", "dir/id.key",
    "dir\\file", "a\u202eb", "cafe\u0301.md", "a/\uff0e\uff0e/b", "deployment_registry.json",
])
def test_rejects_nonportable_or_private_paths(bad):
    with pytest.raises(ExportError):
        safe_name(bad)


@pytest.mark.parametrize("paths", [
    ["Lib/one.py", "lib/two.py"], ["straße.md", "strasse.md"], ["file", "file/tool"], ["a.md", "a.md"],
])
def test_rejects_path_aliases(paths):
    with pytest.raises(ExportError):
        unique_paths(paths)


@pytest.mark.parametrize("issue", ["missing", "changed", "unapproved", "mode", "wrong_policy"])
def test_failed_preflight_leaves_existing_output_untouched(tmp_path, local_source, issue):
    source, commit, original = local_source
    checked = entry("program.py", "program.py", original)
    if issue == "missing":
        checked["source"] = "other.py"
    if issue == "changed":
        checked["sha256"] = "0" * 64
    if issue == "unapproved":
        checked["approvals"]["privacy"] = "pending"
    if issue == "mode":
        checked["mode"] = "100755"
    policy, manifest = write_plan(tmp_path, commit, [checked])
    if issue == "wrong_policy":
        policy.write_text('{"version":1,"profiles":{"connected":{}}}', encoding="utf-8")
    output = tmp_path / "public"
    output.mkdir()
    with pytest.raises(ExportError):
        export(source, policy, manifest, output)
    assert list(output.iterdir()) == []


@pytest.mark.parametrize("mode", ["120000", "160000"])
def test_rejects_symlink_and_gitlink_objects(tmp_path, local_source, mode):
    source, commit, original = local_source
    oid = git(source, "hash-object", "-w", "--stdin", data=original).decode() if mode == "120000" else commit
    git(source, "update-index", "--add", "--cacheinfo", f"{mode},{oid},link")
    git(source, "commit", "-m", "synthetic link object")
    commit = git(source, "rev-parse", "HEAD").decode()
    policy, manifest = write_plan(tmp_path, commit, [entry("link", "link", original)])
    with pytest.raises(ExportError, match="mode mismatch"):
        export(source, policy, manifest, tmp_path / "public")


def test_rejects_symlink_overlay(tmp_path, local_source):
    source, commit, original = local_source
    overlays = tmp_path / "overlays"
    overlays.mkdir()
    linked = overlays / "linked"
    if os.name == "nt":
        result = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(linked), str(source)], capture_output=True)
        if result.returncode:
            pytest.skip("creating a junction requires filesystem support")
    else:
        linked.symlink_to(source, target_is_directory=True)
    policy, manifest = write_plan(tmp_path, commit, [entry("program.py", "linked/program.py", original, kind="overlay")])
    with pytest.raises(ExportError, match="reparse|link"):
        export(source, policy, manifest, tmp_path / "public", overlays=overlays)



def test_publish_failure_restores_previous_tree(tmp_path, local_source, monkeypatch):
    import export_public

    source, commit, original = local_source
    paths = [entry("program.py", "program.py", original), entry("remove.md", "remove.md", b"old\n")]
    policy, manifest = write_plan(tmp_path, commit, paths)
    output = tmp_path / "public"
    export(source, policy, manifest, output)
    previous = tmp_path / "previous.json"
    previous.write_bytes(manifest.read_bytes())
    policy, manifest = write_plan(tmp_path, commit, paths[:1])
    replace = export_public.os.replace

    def fail_next(origin, destination):
        if origin.name == "next":
            raise OSError("synthetic move failure")
        replace(origin, destination)

    monkeypatch.setattr(export_public.os, "replace", fail_next)
    with pytest.raises(OSError, match="synthetic move failure"):
        export(source, policy, manifest, output, previous=previous)
    assert (output / "program.py").read_bytes() == original
    assert (output / "remove.md").read_bytes() == b"old\n"
