"""Check relative Markdown link destinations in the tracked source tree."""

import argparse
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit

from export_public import unique_paths


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"(?<!!)\[[^]\n]+\]\((<[^>\n]+>|[^)\s]+)(?: [^)]+)?\)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-list", type=Path, help="reviewed list of every source archive path")
    parser.add_argument("pages", nargs="*", help="check specific tracked Markdown files")
    args = parser.parse_args()
    listing = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).decode("utf-8")
    files = set(listing.strip("\0").split("\0"))
    if args.release_list:
        expected = args.release_list.read_text(encoding="utf-8").splitlines()
        unique_paths(expected)
        if set(expected) != files:
            parser.exit(1, "tracked paths differ from the reviewed release list\n")
        staged = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "--stage", "-z"])
        if any(record.split(b" ", 1)[0] not in (b"100644", b"100755") for record in staged.split(b"\0") if record):
            parser.exit(1, "release tree includes a non-regular tracked object\n")
    if args.pages and not set(args.pages).issubset(files):
        parser.exit(1, "listed Markdown page is untracked\n")
    missing = []
    for name in sorted(args.pages or files):
        path = ROOT / name
        if path.suffix.lower() != ".md":
            continue
        text = path.read_text(encoding="utf-8")
        for match in LINK.finditer(text):
            target = urlsplit(match[1].strip("<>"))
            if target.scheme or target.netloc or not target.path:
                continue
            resolved = (path.parent / unquote(target.path)).resolve()
            if not resolved.is_relative_to(ROOT):
                missing.append((name, target.path))
                continue
            relative = resolved.relative_to(ROOT).as_posix()
            if relative not in files and not any(item.startswith(relative + "/") for item in files):
                missing.append((name, target.path))
    if missing:
        for page, link in missing:
            print(f"{page} has an unresolved local link to {link}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
