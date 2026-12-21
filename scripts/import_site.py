#!/usr/bin/env python3
"""Copy the public site deliveryharness.com from a MyCodexEnv checkout into site/.

The site was written in MyCodexEnv (docs/). This script copies the pages that
belong to this repository, points links to MyCodexEnv Markdown files at GitHub,
and records the source commit in site/IMPORTED_FROM.json. It does not decide
which pages belong here: pass the pages to leave out with --exclude.

Usage:
  python3 scripts/import_site.py --source ../MyCodexEnv [--exclude NAME ...] [--check]

With --check, the script changes nothing and exits 1 if site/ differs from what
an import would write.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
SOURCE_REPO = "bryanzk/MyCodexEnv"
# Files the published site needs besides its pages.
ASSET_SUFFIXES = {".css", ".png", ".svg", ".jpg", ".ico"}
EXTRA_FILES = ["CNAME", ".nojekyll"]
# A relative link to a Markdown file of the source repository, such as ./repo-index.md.
MD_LINK = re.compile(r'href="\./([A-Za-z0-9_.-]+\.md)(#[^"]*)?"')


class ImportError_(Exception):
    pass


def source_commit(source: Path) -> str:
    done = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True)
    if done.returncode != 0:
        raise ImportError_(f"{source} is not a git checkout: {done.stderr.strip()}")
    return done.stdout.strip()


def rewrite(text: str, commit: str) -> str:
    def repl(match: re.Match) -> str:
        name, anchor = match.group(1), match.group(2) or ""
        return f'href="https://github.com/{SOURCE_REPO}/blob/{commit}/docs/{name}{anchor}"'

    return MD_LINK.sub(repl, text)


def planned(source: Path, exclude: set[str]) -> dict[str, bytes]:
    docs = source / "docs"
    if not docs.is_dir():
        raise ImportError_(f"{docs} does not exist")
    unknown = sorted(name for name in exclude if not (docs / name).is_file())
    if unknown:
        raise ImportError_("--exclude names a file that is not in docs/: " + ", ".join(unknown))
    commit = source_commit(source)
    files: dict[str, bytes] = {}
    for path in sorted(docs.iterdir()):
        if not path.is_file() or path.name in exclude:
            continue
        if path.suffix == ".html":
            files[path.name] = rewrite(path.read_text(encoding="utf-8"), commit).encode("utf-8")
        elif path.suffix in ASSET_SUFFIXES or path.name in EXTRA_FILES:
            files[path.name] = path.read_bytes()
    record = {
        "source_repository": SOURCE_REPO,
        "source_commit": commit,
        "source_directory": "docs",
        # Only the number: a left-out page may carry a name this repository must not hold.
        "excluded_count": len(exclude),
    }
    files["IMPORTED_FROM.json"] = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    return files


def differences(files: dict[str, bytes]) -> list[str]:
    present = {p.name for p in SITE.iterdir() if p.is_file()} if SITE.is_dir() else set()
    out = [f"missing or changed: {name}" for name, data in files.items()
           if not (SITE / name).is_file() or (SITE / name).read_bytes() != data]
    out += [f"not in the import: {name}" for name in sorted(present - set(files))]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, type=Path, help="a MyCodexEnv checkout")
    parser.add_argument("--exclude", action="append", default=[], help="a docs/ file name to leave out")
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 if site/ differs")
    args = parser.parse_args(argv)
    try:
        files = planned(args.source.resolve(), set(args.exclude))
    except ImportError_ as exc:
        print(f"import_site: {exc}", file=sys.stderr)
        return 2
    if args.check:
        diff = differences(files)
        for line in diff:
            print(line)
        return 1 if diff else 0
    SITE.mkdir(exist_ok=True)
    for stale in SITE.iterdir():
        if stale.is_file() and stale.name not in files:
            stale.unlink()
    for name, data in files.items():
        (SITE / name).write_bytes(data)
    print(f"import_site: wrote {len(files)} files to site/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
