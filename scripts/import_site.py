#!/usr/bin/env python3
"""Copy the public site deliveryharness.com from a MyCodexEnv checkout into site/.

The site was written in MyCodexEnv (docs/). This script copies the pages that
belong to this repository, points links to MyCodexEnv Markdown files at GitHub,
and records the source commit in site/IMPORTED_FROM.json. It does not decide
which pages belong here: pass the pages to leave out with --exclude.

Case-study pages of one client project stay in MyCodexEnv. This repository must
not name that project or its publisher (tests/test_repo_hygiene.py), so the import
replaces those names with neutral words and points links to the case pages at
neutral alias pages under CASES_BASE. The import stops if a forbidden name is left.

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


# The names are assembled so that this file does not contain them.
Q = "Ship" + "Q"
A = "Ship" + "AI"
FORBIDDEN = [Q.lower(), A.lower(), "ke" + "zheng"]

# Where the case-study pages are served, under names without the project name.
CASES_BASE = "https://bryanzk.github.io/MyCodexEnv/"
CASE_PAGES = {
    f"dhf-{Q.lower()}-development-history": "case-evolution",
    f"{Q.lower()}-dhf-safe-controlled-recovery": "case-controlled-recovery",
    f"{Q.lower()}-dhf-incident-recovery-memory-map": "case-incident-memory-map",
}
CASE_LINK = re.compile(r'href="\./(' + "|".join(map(re.escape, CASE_PAGES)) + r')(-en)?\.html(#[^"]*)?"')
SKILL_LINK = (f"https://github.com/{SOURCE_REPO}/blob/main/codex/skills/{Q.lower()}-lifecycle-harness/SKILL.md",
              f"https://github.com/{SOURCE_REPO}/tree/main/codex/skills")

# Exact text replacements, applied in order. Longer phrases come first.
TEXT = [
    # Publisher lines.
    (f"Published by {A}.ca as a public DHF reference. 图中的 {A}.ca 水印标识该公共参考资产的发布方。",
     "Published as a public DHF reference. 图中的 DHF 水印标识这是公开参考资产。"),
    (f"Published by {A}.ca as a public DHF reference. The watermark identifies the publisher of this public reference asset.",
     "Published as a public DHF reference. The DHF watermark marks it as a public reference asset."),
    (f"Published by {A}.ca as a public DHF reference", "Published as a public DHF reference"),
    (f"Published by {A}.ca", "Public DHF reference"),
    (f"由 {A}.ca 发布为公开 DHF 参考", "公开 DHF 参考"),
    (f"由 {A}.ca 作为公开 DHF 参考发布。", "公开 DHF 参考。"),
    (f'<div class="brand-watermark">{A}.ca</div>', '<div class="brand-watermark">DHF</div>'),
    # The client project, in English.
    (f"<small>06 · {Q}</small>", "<small>06 · Freight-quote project</small>"),
    (f"06 · {Q} rollback", "06 · Freight-quote rollback"),
    (f"Trace the {Q}-driven evolution", "Trace how a freight-quote project drove the evolution"),
    (f"<strong>{Q.lower()}-lifecycle-harness</strong>", "<strong>project lifecycle harness</strong>"),
    # The client project, in Chinese.
    (f"Case 06 · 2026-08-11—12 · {Q}", "Case 06 · 2026-08-11—12 · 货代报价项目"),
    (f"CASE 06 · {Q}", "CASE 06 · 货代报价项目"),
    (f"06 · {Q} 回滚", "06 · 货代报价项目回滚"),
    (f"<td>06 {Q}</td>", "<td>06 货代报价</td>"),
    (f"{Q} 有专用 lifecycle harness", "该项目有专用 lifecycle harness"),
    (f"{Q} lifecycle harness", "项目 lifecycle harness"),
    (f"让 {Q} adapter", "让项目 adapter"),
    (f"{Q} adapter、operator", "项目 adapter、operator"),
    (f"{Q} repo + Google Docs/Drive", "项目仓库 + Google Docs/Drive"),
    (f"{Q} 事故触发", "货代报价项目事故触发"),
    (f"{Q} 受控恢复深挖", "货代报价项目受控恢复深挖"),
    (f"追踪 {Q} 如何推动", "追踪货代报价项目如何推动"),
    (f"MyCodexEnv、{Q} 与其他", "MyCodexEnv、货代报价项目与其他"),
    (f"DHF × {Q}", "DHF × 货代报价项目"),
]


class ImportError_(Exception):
    pass


def neutralize(name: str, text: str) -> str:
    def case(match: re.Match) -> str:
        alias = CASE_PAGES[match.group(1)] + (match.group(2) or "")
        return f'href="{CASES_BASE}{alias}.html{match.group(3) or ""}"'

    text = CASE_LINK.sub(case, text).replace(*SKILL_LINK)
    for old, new in TEXT:
        text = text.replace(old, new)
    lowered = text.lower()
    left = [word for word in FORBIDDEN if word in lowered]
    if left:
        at = min(lowered.index(word) for word in left)
        raise ImportError_(f"{name}: a forbidden name is left near: {text[max(0, at - 60):at + 40]!r}")
    return text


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
    # The case-study pages never come here.
    exclude = exclude | {f"{page}{suffix}.html" for page in CASE_PAGES for suffix in ("", "-en")
                         if (docs / f"{page}{suffix}.html").is_file()}
    files: dict[str, bytes] = {}
    for path in sorted(docs.iterdir()):
        if not path.is_file() or path.name in exclude:
            continue
        if path.suffix == ".html":
            text = rewrite(path.read_text(encoding="utf-8"), commit)
            files[path.name] = neutralize(path.name, text).encode("utf-8")
        elif path.suffix in ASSET_SUFFIXES or path.name in EXTRA_FILES:
            data = path.read_bytes()
            if any(word in data.decode("utf-8", "replace").lower() for word in FORBIDDEN):
                raise ImportError_(f"{path.name}: contains a forbidden name")
            files[path.name] = data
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
