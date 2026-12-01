#!/usr/bin/env python3
"""DHF Thread for Claude Code: give a session the state of the workspace when it starts.

Registered for `SessionStart`, for every source (startup, resume, clear,
compact, fork). The rules are in the core (`dhf/core/bearing.py`); a verbatim
copy of that file, `dhf_bearing_core.py`, is next to this one and is run from
source. This file holds what only this host has: the payload, the place of the
receipt, the time budget, the shape of the answer, and the check of this
adapter's registrations.

The text is data. It holds the items of the bearing and, when a registration
of this adapter is missing, one line for each missing one. It grants nothing.
The hook repairs nothing. It always exits 0.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

# The recovery helper of the workspace gets this long. The registration gives the hook 10 seconds.
BUDGET_SECONDS = 2.0
VALUE_LIMIT = 1000
CONTEXT_LIMIT = 10000
FRAGMENT_NAME = "dhf_settings.fragment.json"
REGISTRATION_HEADER = "DHF adapter registration (this repository):"


def _load_core():
    """Run the core copy next to this file from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dhf_bearing_core.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("dhf_bearing_core")
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def receipt_dir() -> Path:
    home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".claude")))
    return Path(home) / "dhf"


def _hook_file(hook: Any) -> str:
    command = str(hook.get("command", "")) if isinstance(hook, dict) else ""
    return os.path.basename(command.rstrip('"')) or "unknown"


def registration_lines(settings: Any, fragment: Any) -> list:
    """One line for each registration of the fragment that the settings do not have.

    `disableAllHooks` is the owner's switch: it is reported as disabled, not as a fault.
    """
    if not isinstance(fragment, dict) or not isinstance(fragment.get("hooks"), dict):
        return []
    if not isinstance(settings, dict):
        settings = {}
    if settings.get("disableAllHooks") is True:
        return ["- registration=disabled_by_owner (disableAllHooks)"]
    registered = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    lines = []
    for event in sorted(fragment["hooks"]):
        groups = fragment["hooks"][event] if isinstance(fragment["hooks"][event], list) else []
        present = registered.get(event) if isinstance(registered.get(event), list) else []
        for group in groups:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher")
            for hook in group.get("hooks") or []:
                found = any(
                    isinstance(other, dict) and other.get("matcher") == matcher
                    and isinstance(other.get("hooks"), list) and hook in other["hooks"]
                    for other in present
                )
                if not found:
                    shown = matcher if matcher is not None else "(none)"
                    lines.append(f"- registration_missing={event} matcher={shown} hook={_hook_file(hook)}")
    return lines


def check_registration() -> list:
    """Compare the settings of the repository that holds this hook with the installed fragment.

    The check runs only for an installed hook: `.claude/hooks/` with the copy of
    the fragment next to it.
    """
    here = Path(os.path.abspath(__file__)).parent
    fragment_path = here / FRAGMENT_NAME
    if here.name != "hooks" or here.parent.name != ".claude" or not fragment_path.is_file():
        return []
    try:
        fragment = json.loads(fragment_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    settings_path = here.parent / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
    except (OSError, ValueError):
        return ["- registration=unreadable (.claude/settings.json)"]
    return registration_lines(settings, fragment)


def main() -> int:
    try:
        try:
            payload = json.load(sys.stdin)
        except (ValueError, OSError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        target = receipt_dir()
        try:
            os.makedirs(target, mode=0o700, exist_ok=True)
        except OSError:
            pass
        context = _load_core().run(payload.get("cwd"), target, BUDGET_SECONDS, value_limit=VALUE_LIMIT, record_missing_helper=True)
        lines = check_registration()
        if context is None and not lines:
            return 0
        parts = ([context] if context else []) + ([REGISTRATION_HEADER] + lines if lines else [])
        text = "\n".join(parts)[:CONTEXT_LIMIT]
        json.dump({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
