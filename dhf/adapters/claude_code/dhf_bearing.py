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
CONTEXT_LIMIT = 10000
FRAGMENT_NAME = "dhf_settings.fragment.json"
REGISTRATION_HEADER = "DHF adapter registration (this repository):"


def _load_source(name: str):
    """Run a file next to this one from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType(name[:-3])
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def receipt_dir() -> Path:
    home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".claude")))
    return Path(home) / "dhf"


def project_dir(payload: dict) -> str | None:
    raw = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    return os.path.expanduser(raw) if isinstance(raw, str) and raw.strip() else None


def registration_lines(registration: Any, settings: Any, fragment: Any) -> list:
    """One line for each registration of the fragment that the settings do not have.

    `disableAllHooks` is the owner's switch: it is reported as disabled, not as a fault.
    """
    if registration.hooks_disabled(settings):
        return ["- registration=disabled_by_owner (disableAllHooks)"]
    return [
        f"- registration_missing={entry['event']} matcher={entry['matcher']} hook={entry['hook']}"
        for entry in registration.registration_state(settings, fragment)
        if entry["state"] == "missing"
    ]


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
        registration = _load_source("dhf_registration.py")
        fragment = json.loads(fragment_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, SyntaxError):
        return []
    settings_path = here.parent / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
    except (OSError, ValueError):
        return ["- registration=unreadable (.claude/settings.json)"]
    return registration_lines(registration, settings, fragment)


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
        try:
            lines = check_registration()
        except Exception:
            lines = []
        diagnostics = "\n".join([REGISTRATION_HEADER, *(line + " [computed now]" for line in lines)]) if lines else ""
        where = project_dir(payload)
        records = _load_source("dhf_state_records.py")
        notes = _load_source("dhf_thread_notes.py")
        notes.state_records = records
        state_dir = target / "task-state"
        cloud = os.environ.get("CLAUDE_CODE_REMOTE") == "true"
        context = _load_source("dhf_bearing_core.py").run(
            where, target, BUDGET_SECONDS, record_missing_helper=True,
            profile_loader=None if cloud else lambda: records.profile_status(state_dir, where),
            phase_loader=None if cloud else lambda: {"record": records.phase_status(state_dir, where)},
            thread_notes=notes, state_root=None if cloud else target,
            context_limit=CONTEXT_LIMIT - (len(diagnostics) + 1 if diagnostics else 0),
            # The host starts this hook again after a compaction: say when the phase line was read.
            snapshot="compaction" if payload.get("source") == "compact" else "session start",
        )
        text = "\n".join(part for part in (context, diagnostics) if part)
        if not text:
            return 0
        json.dump({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
