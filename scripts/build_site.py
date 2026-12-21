#!/usr/bin/env python3
"""Build the generated pages of the public site from site-src/.

Each file site-src/pages/<name>.html is one page body. Its first line is an HTML
comment that holds a JSON object:

  <!-- {"title": "...", "description": "...", "lang": "en", "pair": "dhf-quickstart-cn",
        "nav": "quickstart"} -->

  title        the page title
  description  one sentence for search results and link previews
  lang         "en" or "zh-CN"
  pair         the page in the other language, without .html
  nav          optional: the key of the navigation link that is the current page
  url          optional: the canonical address, when it is not DOMAIN/<name>.html
  copies       optional: other names to write the same page under (index-en for index)

The rest of the file is the content of <main>.

The other pages of site/ came from MyCodexEnv and are edited by hand. For them
the script keeps two shared parts current: the navigation links (NAV) and the
date of the status bar.

 The script wraps it in the head,
navigation and footer that every generated page shares, and writes
site/<name>.html. Text in the body can use {{status:<key>}} placeholders, which
site_status.py fills from docs/dhf-conformance.json.

Usage:
  python3 scripts/build_site.py          write the pages
  python3 scripts/build_site.py --check  change nothing; exit 1 if a page is not current
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "site-src" / "pages"
SITE = ROOT / "site"
DOMAIN = "https://deliveryharness.com/"
REPO = "https://github.com/bryanzk/delivery-harness-framework"
STYLE_VERSION = "20261221c"
# Latin: Newsreader (headings), IBM Plex Sans (text), IBM Plex Mono (labels, code).
# Chinese pages add Noto Serif SC (headings) and Noto Sans SC (text) for CJK glyphs.
FONTS_LATIN = ("https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600"
               "&family=IBM+Plex+Sans:wght@400;500;600;700&family=Newsreader:opsz,wght@6..72,400..800")
FONTS_ZH = "&family=Noto+Sans+SC:wght@400;500;700&family=Noto+Serif+SC:wght@500;600;700;900"
META = re.compile(r"\A<!--\s*(\{.*?\})\s*-->\s*\n", re.DOTALL)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_status  # noqa: E402

# Navigation shared by every page of the site: (key, English page, English label, Chinese page, Chinese label).
NAV = [
    ("home", "./", "Home", "./index-zh.html", "首页"),
    ("quickstart", "./dhf-quickstart-en.html", "Quickstart", "./dhf-quickstart-cn.html", "快速上手"),
    ("beginner", "./delivery-harness-beginner-guide-en.html", "Beginner",
     "./delivery-harness-beginner-guide-cn.html", "新手指南"),
    ("context", "./dhf-context-engineering-en.html", "Context", "./dhf-context-engineering-cn.html", "上下文工程"),
    ("lifecycle", "./project-lifecycle-harness-flow-en.html", "Lifecycle",
     "./project-lifecycle-harness-flow-cn.html", "生命周期"),
    ("governance", "./dhf-governance-decision-flow-en.html", "Governance",
     "./dhf-governance-decision-flow-cn.html", "治理判定"),
    ("evidence", "./dhf-value-evidence-en.html", "Evidence", "./dhf-value-evidence-cn.html", "证据"),
    ("status", "./dhf-architecture-status-en.html", "Status", "./dhf-architecture-status-cn.html", "架构状态"),
]
GITHUB_ICON = ('<svg class="dhf-gh-icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" '
               'focusable="false"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 '
               '7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13'
               '-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78'
               '-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 '
               '1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27'
               '.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55'
               '.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>')

TEMPLATE = """<!DOCTYPE html>
<html lang="{lang}" data-dhf-palette="warm">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  <meta name="description" content="{description}">
  <link rel="canonical" href="{url}">
  <link rel="alternate" hreflang="en" href="{url_en}">
  <link rel="alternate" hreflang="zh-CN" href="{url_zh}">
  <link rel="alternate" hreflang="x-default" href="{url_en}">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="https://deliveryharness.com/dhf-social-card.png">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="{fonts}" rel="stylesheet">
  <link rel="stylesheet" href="./dhf-site-status.css?v={style}">
  <link rel="stylesheet" href="./dhf-pages.css?v={style}">
</head>
<body class="dhf-page">
  <a class="dhf-skip" href="#dhf-main">{skip}</a>
  <nav class="dhf-nav" aria-label="{nav_label}">
    <a class="dhf-nav-home" href="{home}">DHF</a>
    <div class="dhf-nav-links">
{nav}
    </div>
    <a class="dhf-nav-repo" href="{repo}" rel="noopener" aria-label="{repo_label}" title="{repo_label}">{icon}<span>GitHub</span></a>
    <a class="dhf-nav-lang" href="{pair_href}" lang="{other_lang}" hreflang="{other_lang}">{other_name}</a>
  </nav>
  <main id="dhf-main" class="wrap dhf-doc">
{body}
    <footer class="footer">
      <span>{footer_note}</span>
      <span><a href="{pair_href}" hreflang="{other_lang}">{other_name}</a> · <a href="{repo}" rel="noopener">GitHub</a> · <a href="{repo}/blob/main/CHANGELOG.md" rel="noopener">CHANGELOG</a></span>
    </footer>
  </main>
</body>
</html>
"""

WORDS = {
    "en": {"skip": "Skip to content", "nav_label": "Site navigation", "repo_label": "DHF source repository on GitHub",
           "other_lang": "zh-CN", "other_name": "中文",
           "footer_note": "DHF is 0.x: interfaces can change between releases. Generated from site-src/."},
    "zh-CN": {"skip": "跳到正文", "nav_label": "站点导航", "repo_label": "GitHub 上的 DHF 源码仓库",
              "other_lang": "en", "other_name": "English",
              "footer_note": "DHF 目前是 0.x：版本之间接口可能变化。本页由 site-src/ 生成。"},
}


class BuildError(Exception):
    pass


def nav_html(lang: str, current: str | None) -> str:
    lines = []
    for key, en_href, en_label, zh_href, zh_label in NAV:
        href, label = (en_href, en_label) if lang == "en" else (zh_href, zh_label)
        mark = ' aria-current="page"' if key == current else ""
        lines.append(f'        <a href="{href}"{mark}>{label}</a>')
    return "\n".join(lines)


SKILL_MAP = ROOT / "skills" / "delivery-harness-framework" / "references" / "skill-map.md"
SKILL_PLACEHOLDER = re.compile(r"\{\{skill-map:([^}]+)\}\}")


def inline_md(text: str) -> str:
    """Code spans and plain text of one Markdown line, as HTML."""
    parts = re.split(r"(`[^`]*`)", text)
    return "".join(f"<code>{html.escape(part[1:-1])}</code>" if part.startswith("`") and part.endswith("`")
                   else html.escape(part) for part in parts)


def markdown_block(lines: list[str]) -> str:
    """The small Markdown of skill-map.md: paragraphs, bullet and numbered lists, tables."""
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [cell.strip() for cell in lines[i].strip().strip("|").split("|")]
                if not all(set(cell) <= set("-: ") for cell in cells):
                    rows.append(cells)
                i += 1
            head = "".join(f"<th>{inline_md(cell)}</th>" for cell in rows[0])
            body = "".join("<tr>" + "".join(f"<td>{inline_md(cell)}</td>" for cell in row) + "</tr>"
                           for row in rows[1:])
            out.append(f'<div class="dhf-table-scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
        elif re.match(r"(- |\d+\. )", line):
            tag = "ul" if line.startswith("- ") else "ol"
            items = []
            while i < len(lines) and lines[i].strip():
                if re.match(r"(- |\d+\. )", lines[i]):
                    items.append(re.sub(r"^(- |\d+\. )", "", lines[i]).strip())
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline_md(item)}</li>" for item in items) + f"</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not lines[i].startswith("|") \
                    and not re.match(r"(- |\d+\. )", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{inline_md(' '.join(para))}</p>")
    return "\n".join(out)


def skill_map_section(title: str, page: str) -> str:
    text = SKILL_MAP.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    if not match:
        raise BuildError(f"{page}: skill-map.md has no section '{title}'")
    return markdown_block(match.group(1).splitlines())


def read_meta(name: str, text: str) -> tuple[dict, str]:
    match = META.match(text)
    if not match:
        raise BuildError(f"{name}: the first line must be <!-- {{...}} --> with the page metadata")
    meta = json.loads(match.group(1))
    if meta.get("lang") not in WORDS:
        raise BuildError(f"{name}: lang must be en or zh-CN")
    for key in ("title", "description", "pair"):
        if not meta.get(key):
            raise BuildError(f"{name}: metadata needs {key}")
    return meta, text[match.end():]


def url_of(name: str, metas: dict) -> str:
    return metas.get(name, {}).get("url") or DOMAIN + f"{name}.html"


def href_of(name: str, metas: dict) -> str:
    url = url_of(name, metas)
    return "./" + url[len(DOMAIN):] if url.startswith(DOMAIN) else url


def render(name: str, meta: dict, body: str, metas: dict, status: dict) -> str:
    lang = meta["lang"]
    body = SKILL_PLACEHOLDER.sub(lambda m: skill_map_section(m.group(1), name), body)
    body = site_status.fill(body, status, lang, name)
    url, pair_url = url_of(name, metas), url_of(meta["pair"], metas)
    url_en, url_zh = (url, pair_url) if lang == "en" else (pair_url, url)
    return TEMPLATE.format(
        lang=lang, title=html.escape(meta["title"]), description=html.escape(meta["description"]),
        url=url, url_en=url_en, url_zh=url_zh, style=STYLE_VERSION,
        fonts=html.escape(FONTS_LATIN + (FONTS_ZH if lang != "en" else "") + "&display=swap"), body=body.rstrip("\n"),
        nav=nav_html(lang, meta.get("nav")), home="./" if lang == "en" else "./index-zh.html",
        repo=REPO, icon=GITHUB_ICON, pair_href=href_of(meta["pair"], metas), **WORDS[lang],
    )


NAV_BLOCK = re.compile(r'(<div class="dhf-nav-links">)(.*?)(</div>)', re.DOTALL)
STATUS_MARK = re.compile(r'data-dhf-status="[^"]*"')
STATUS_TEXT = re.compile(r"(Architecture status|架构状态) · \d{4}-\d{2}-\d{2}")
GENERATED = re.compile(r"(<!-- dhf:generated ([a-z-]+) -->\n)(.*?)(<!-- /dhf:generated -->)", re.DOTALL)
CONFORMANCE_DATE = re.compile(r'data-dhf-conformance="[^"]*"')
HTML_LANG = re.compile(r'<html[^>]*\blang="([^"]+)"')


def current_key(name: str, lang: str) -> str | None:
    for key, en_href, _, zh_href, _ in NAV:
        href = en_href if lang == "en" else zh_href
        if href == f"./{name}" or (href == "./" and name in ("index.html", "index-en.html")):
            return key
    return None


def shared_parts(name: str, text: str, status: dict) -> str:
    """The navigation links and the status date of a page that is not generated from site-src/."""
    match = HTML_LANG.search(text)
    lang = "zh-CN" if match and match.group(1).startswith("zh") else "en"
    text = NAV_BLOCK.sub(lambda m: m.group(1) + "\n" + nav_html(lang, current_key(name, lang)) + "\n    " + m.group(3),
                         text, count=1)
    text = STATUS_MARK.sub(f'data-dhf-status="{status["latest"]}"', text)
    # A region between <!-- dhf:generated KEY --> and <!-- /dhf:generated --> holds {{status:KEY}}.
    text = GENERATED.sub(lambda m: m.group(1) + site_status.fill("{{status:" + m.group(2) + "}}", status, lang, name)
                         + "\n" + m.group(4), text)
    text = CONFORMANCE_DATE.sub(f'data-dhf-conformance="{status["oldest"]}"', text)
    return STATUS_TEXT.sub(lambda m: f"{m.group(1)} · {status['latest']}", text)


def planned() -> dict[str, str]:
    status = site_status.load()
    sources = {path.stem: read_meta(path.stem, path.read_text(encoding="utf-8"))
               for path in sorted(SOURCE.glob("*.html"))}
    metas = {name: meta for name, (meta, _) in sources.items()}
    pages = {}
    for name, (meta, body) in sources.items():
        if meta["pair"] not in sources and not (SITE / f"{meta['pair']}.html").is_file():
            raise BuildError(f"{name}: its pair {meta['pair']}.html does not exist")
        page = render(name, meta, body, metas, status)
        for target in [name, *meta.get("copies", [])]:
            pages[f"{target}.html"] = page
    for path in sorted(SITE.glob("*.html")):
        if path.name not in pages:
            pages[path.name] = shared_parts(path.name, path.read_text(encoding="utf-8"), status)
    return pages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        pages = planned()
    except (BuildError, site_status.StatusError) as exc:
        print(f"build_site: {exc}", file=sys.stderr)
        return 2
    stale = [name for name, text in pages.items()
             if not (SITE / name).is_file() or (SITE / name).read_text(encoding="utf-8") != text]
    if args.check:
        for name in stale:
            print(f"not current: site/{name} (run python3 scripts/build_site.py)")
        return 1 if stale else 0
    for name in stale:
        (SITE / name).write_text(pages[name], encoding="utf-8")
    print(f"build_site: {len(pages)} pages checked, {len(stale)} written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
