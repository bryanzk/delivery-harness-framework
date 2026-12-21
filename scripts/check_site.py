#!/usr/bin/env python3
"""Check the public site in site/ before it is published.

Checks:
  - every relative link and asset in a page points to a file in site/;
  - every page has a lang attribute and a <title>;
  - the pages that carry an architecture-status marker (data-dhf-status) agree on its date;
  - CNAME names deliveryharness.com;
  - no page shows an internal tracker id (SHI-<number>).

Usage: python3 scripts/check_site.py [--site DIR]
Exit 0 when all checks pass, 1 otherwise; each problem is printed on its own line.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "deliveryharness.com"
REF = re.compile(r'\b(?:href|src)="([^"]*)"')
STATUS = re.compile(r'data-dhf-status="([^"]*)"')
TRACKER_ID = re.compile(r"\bSHI-\d+")
EXTERNAL = ("http://", "https://", "mailto:", "data:", "#", "javascript:")


def page_problems(page: Path, site: Path) -> list[str]:
    text = page.read_text(encoding="utf-8")
    out = []
    if not re.search(r"<html[^>]*\blang=\"[^\"]+\"", text):
        out.append(f"{page.name}: <html> has no lang attribute")
    if not re.search(r"<title>[^<]+</title>", text):
        out.append(f"{page.name}: no <title>")
    if TRACKER_ID.search(text):
        out.append(f"{page.name}: internal tracker id {TRACKER_ID.search(text).group(0)}")
    for ref in REF.findall(text):
        if not ref or ref.startswith(EXTERNAL):
            continue
        target = unquote(ref.split("#", 1)[0].split("?", 1)[0])
        if target in ("", "./", "/"):
            target = "index.html"
        path = (site / target.lstrip("/")).resolve()
        if path.is_dir():
            path = path / "index.html"
        if site.resolve() not in path.parents or not path.is_file():
            out.append(f"{page.name}: link to a missing file: {ref}")
    return out


def check(site: Path) -> list[str]:
    if not site.is_dir():
        return [f"{site} does not exist"]
    pages = sorted(site.glob("*.html"))
    if not pages:
        return [f"{site} has no page"]
    problems = []
    for page in pages:
        problems += page_problems(page, site)
    dates = {}
    for page in pages:
        for value in STATUS.findall(page.read_text(encoding="utf-8")):
            dates.setdefault(value, []).append(page.name)
    if len(dates) > 1:
        problems.append("pages disagree on data-dhf-status: " + "; ".join(
            f"{value} in {len(names)} pages (for example {names[0]})" for value, names in sorted(dates.items())))
    cname = site / "CNAME"
    if not cname.is_file() or cname.read_text(encoding="utf-8").strip() != DOMAIN:
        problems.append(f"CNAME must contain {DOMAIN}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", type=Path, default=ROOT / "site")
    args = parser.parse_args(argv)
    problems = check(args.site)
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
