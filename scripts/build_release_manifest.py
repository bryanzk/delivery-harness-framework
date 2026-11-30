#!/usr/bin/env python3
"""Build and verify the sha256 manifest of a release.

A consumer pins a release tag and keeps the manifest of that tag. Subcommands:

  build   print one line per file tracked by Git: "<sha256>  <path>", sorted by path
  verify  fail unless every file the manifest names exists under --root with that sha256

The format is the one `shasum -a 256 -c` reads. `verify` does not look at files
the manifest does not name: a consumer may copy only a part of the release.
Exit codes: 0 consistent, 1 a file is missing or changed, 2 the input cannot be used.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


class ManifestError(ValueError):
    pass


def tracked_files(root: Path) -> list[str]:
    done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=False)
    if done.returncode != 0:
        raise ManifestError(f"git ls-files failed in {root}: {done.stderr.decode('utf-8', 'replace').strip()}")
    paths = sorted(item for item in done.stdout.decode("utf-8").split("\0") if item)
    for path in paths:
        if "\n" in path or "\r" in path:
            raise ManifestError(f"a tracked path contains a line break: {path!r}")
    return paths


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(root: Path) -> str:
    return "".join(f"{file_sha256(root / path)}  {path}\n" for path in tracked_files(root))


def parse(text: str) -> list[tuple[str, str]]:
    """Return (sha256, path) pairs. Reject any line or path that is not safe to follow."""
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        match = LINE.match(line)
        if match is None:
            raise ManifestError(f"line {number}: expected '<sha256>  <path>'")
        digest, path = match.groups()
        pure = PurePosixPath(path)
        if pure.is_absolute() or ".." in pure.parts or "\\" in path:
            raise ManifestError(f"line {number}: unsafe path {path!r}")
        if path in seen:
            raise ManifestError(f"line {number}: duplicate path {path!r}")
        seen.add(path)
        entries.append((digest, path))
    if not entries:
        raise ManifestError("the manifest names no file")
    return entries


def verify(root: Path, entries: list[tuple[str, str]]) -> list[str]:
    problems = []
    for digest, path in entries:
        target = root / path
        if not target.is_file():
            problems.append(f"MISSING:{path}")
        elif file_sha256(target) != digest:
            problems.append(f"CHANGED:{path}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and verify the sha256 manifest of a release.")
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("--root", type=Path, default=ROOT)
    build_parser.add_argument("--output", type=Path, help="write the manifest to this file instead of stdout")
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("manifest", type=Path)
    verify_parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            text = build(args.root.resolve())
            if not text:
                raise ManifestError(f"no tracked file in {args.root}")
            if args.output:
                args.output.write_text(text, encoding="utf-8")
            else:
                sys.stdout.write(text)
            return 0
        entries = parse(args.manifest.read_text(encoding="utf-8"))
        problems = verify(args.root.resolve(), entries)
    except (OSError, UnicodeDecodeError, ManifestError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(f"release manifest consistent: {len(entries)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
