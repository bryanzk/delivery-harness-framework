#!/usr/bin/env python3
"""Status text for the public site, generated from docs/dhf-conformance.json.

build_site.py replaces these placeholders in a page body:

  {{status:host-table}}   the table of the seven functions on each host, with the
                          state of each cell and the date and host version of its
                          oldest current receipt
  {{status:host-summary}} one line per host: which functions are verified
  {{status:latest}}       the date of the newest receipt
  {{status:receipts}}     the number of receipts

The output depends only on the table, so a page is the same whenever it is
built. A receipt goes stale 30 days after its date; the page says so and shows
the dates, and `python3 scripts/dhf_conformance.py doctor` computes staleness.
"""
from __future__ import annotations

import html
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dhf_conformance  # noqa: E402

PLACEHOLDER = re.compile(r"\{\{status:([a-z-]+)\}\}")
HOSTS = ["codex-cli", "claude-code-local", "claude-code-cloud", "claude-code-project", "agy-cli"]
HOST_NAMES = {
    "en": {"codex-cli": "Codex CLI", "claude-code-local": "Claude Code, local",
           "claude-code-cloud": "Claude Code, cloud (one repository)",
           "claude-code-project": "Claude Code, claude.ai Project thread", "agy-cli": "Antigravity CLI (agy)"},
    "zh-CN": {"codex-cli": "Codex CLI", "claude-code-local": "Claude Code 本地",
              "claude-code-cloud": "Claude Code 云端（单仓库）",
              "claude-code-project": "Claude Code，claude.ai Project 线程", "agy-cli": "Antigravity CLI（agy）"},
}
FUNCTION_NAMES = {"position": "Position", "restrict": "Restrict", "observe": "Observe", "thread": "Thread",
                  "empower": "Empower", "contain": "Contain", "transact": "Transact"}
STATUS_NAMES = {
    "en": {"enforced_verified": "verified", "registered_unverified": "registered, not probed",
           "installed_not_wired": "installed, not wired", "disabled_by_owner": "off by owner",
           "text_only": "written rules only", "absent": "not wired", "not_applicable": "does not apply"},
    "zh-CN": {"enforced_verified": "已验证", "registered_unverified": "已登记，未探测",
              "installed_not_wired": "已安装，未接线", "disabled_by_owner": "owner 已关闭",
              "text_only": "只有文字规则", "absent": "未接线", "not_applicable": "不适用"},
}
CAPTION = {
    "en": "Generated from docs/dhf-conformance.json when the site is built. Each cell gives the state, then the date and the host version of the oldest receipt behind it.",
    "zh-CN": "网站构建时从 docs/dhf-conformance.json 生成。每格先写状态，再写它背后最早一条回执的日期和宿主版本。",
}
WORDS = {
    "en": {"host": "Host", "verified": "verified", "none": "none verified", "on": "on", "and": "and"},
    "zh-CN": {"host": "宿主", "verified": "已验证", "none": "没有已验证的函数", "on": "，", "and": "、"},
}


class StatusError(Exception):
    pass


def load() -> dict:
    data = dhf_conformance.load()
    problems = dhf_conformance.validate(data)
    if problems:
        raise StatusError("docs/dhf-conformance.json is not consistent: " + "; ".join(problems[:3]))
    now = datetime.now(timezone.utc)
    cells = {}
    for host in HOSTS:
        for function in data["functions"]:
            view = dhf_conformance.cell_view(data, host, function, None, now)
            cells[(host, function)] = {
                "status": view["status"],
                "date": (view["evidence_at"] or "")[:10],
                "version": view["evidence_version"] or "",
            }
    dates = [receipt["timestamp"][:10] for receipt in data["receipts"]]
    # The oldest evidence behind a verified cell: the page shows a stale notice 30 days after it.
    oldest = min(cell["date"] for cell in cells.values() if cell["status"] == "enforced_verified" and cell["date"])
    return {"functions": data["functions"], "cells": cells, "latest": max(dates), "oldest": oldest,
            "receipts": len(dates)}


def host_table(status: dict, lang: str) -> str:
    names, labels, words = HOST_NAMES[lang], STATUS_NAMES[lang], WORDS[lang]
    head = "".join(f"<th scope=\"col\">{FUNCTION_NAMES[f]}</th>" for f in status["functions"])
    rows = []
    for host in HOSTS:
        cells = []
        for function in status["functions"]:
            cell = status["cells"][(host, function)]
            text = html.escape(labels[cell["status"]])
            if cell["date"]:
                text += f"<small>{cell['date']} · {html.escape(cell['version'])}</small>"
            cells.append(f"<td data-dhf-cell=\"{cell['status']}\">{text}</td>")
        rows.append(f"<tr><th scope=\"row\">{html.escape(names[host])}</th>{''.join(cells)}</tr>")
    return ("<div class=\"dhf-table-scroll\"><table class=\"dhf-host-table\" data-dhf-generated=\"conformance\">"
            f"<caption>{html.escape(CAPTION[lang])}</caption><thead><tr><th scope=\"col\">{words['host']}</th>{head}</tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></div>")


def host_summary(status: dict, lang: str) -> str:
    names, words = HOST_NAMES[lang], WORDS[lang]
    items = []
    for host in HOSTS:
        verified = [FUNCTION_NAMES[f] for f in status["functions"]
                    if status["cells"][(host, f)]["status"] == "enforced_verified"]
        if len(verified) == len(status["functions"]):
            what = "all seven functions" if lang == "en" else "七个函数全部"
        elif verified:
            what = ", ".join(verified) if lang == "en" else "、".join(verified)
        else:
            what = words["none"]
        sep = ": " if lang == "en" else "："
        items.append(f"<li><strong>{html.escape(names[host])}</strong>{sep}{html.escape(what)}</li>")
    return f"<ul class=\"dhf-host-summary\" data-dhf-generated=\"conformance\">{''.join(items)}</ul>"


def fill(text: str, status: dict, lang: str, page: str) -> str:
    def one(match: re.Match) -> str:
        key = match.group(1)
        if key == "host-table":
            return host_table(status, lang)
        if key == "host-summary":
            return host_summary(status, lang)
        if key == "latest":
            return status["latest"]
        if key == "receipts":
            return str(status["receipts"])
        raise StatusError(f"{page}: unknown placeholder {{{{status:{key}}}}}")

    return PLACEHOLDER.sub(one, text)


if __name__ == "__main__":
    loaded = load()
    print(f"latest receipt {loaded['latest']}, {loaded['receipts']} receipts")
