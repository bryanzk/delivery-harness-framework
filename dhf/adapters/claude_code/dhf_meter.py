#!/usr/bin/env python3
"""DHF resource meter for Claude Code: give the model the real elapsed time, the owner's time budget, and context usage.

Registered for SessionStart (every source), SubagentStart, SubagentStop,
UserPromptSubmit, and PostToolBatch. The rules are in the core
(`dhf/core/resource_meter.py`); a verbatim copy, `dhf_resource_meter.py`, is
next to this file and is run from source. This file only maps the host's events
and fields onto the core's vocabulary and shapes the answer.

The text is data: facts with their source in square brackets. The hook blocks
nothing, enforces nothing, and always exits 0. It writes only under
`${CLAUDE_CONFIG_DIR:-~/.claude}/dhf/meter/`. The owner turns it off for a
workspace with `dhf-task meter off` at a terminal.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

EVENTS = {
    "SessionStart": "start",
    "SubagentStart": "subagent_start",
    "SubagentStop": "subagent_stop",
    "UserPromptSubmit": "prompt",
    "PostToolBatch": "batch",
}


def _load_source(name: str, **bindings):
    """Run a file next to this one from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType(name[:-3])
    module.__file__ = path
    module.__dict__.update(bindings)
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def dhf_home() -> Path:
    home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".claude")))
    return Path(home) / "dhf"


def project_dir(payload: dict) -> str | None:
    raw = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    return os.path.expanduser(raw) if isinstance(raw, str) and raw.strip() else None


def interval_seconds(meter) -> int:
    """The core's interval; a shorter one only for a probe run (DHF_METER_TEST=1)."""
    if os.environ.get("DHF_METER_TEST") == "1":
        try:
            return max(1, int(os.environ.get("DHF_METER_INTERVAL_SECONDS", "")))
        except ValueError:
            pass
    return meter.INTERVAL_SECONDS


def resume_record(payload: dict) -> dict | None:
    record = {}
    if isinstance(payload.get("seconds_since_last_response"), (int, float)):
        record["idle_seconds"] = payload["seconds_since_last_response"]
    if isinstance(payload.get("context_tokens"), int):
        record["resent_tokens"] = payload["context_tokens"]
    return record or None


def main() -> int:
    try:
        try:
            payload = json.load(sys.stdin)
        except (ValueError, OSError, UnicodeError):
            return 0
        if not isinstance(payload, dict):
            return 0
        host_event = payload.get("hook_event_name")
        event = EVENTS.get(host_event)
        if event is None:
            return 0
        records = _load_source("dhf_state_records.py")
        meter = _load_source("dhf_resource_meter.py", state_records=records)
        home = dhf_home()
        state_dir = home / "task-state"
        where = project_dir(payload)
        # In a cloud session the owner records of ~/.claude are not the owner's (as in the bearing hook).
        cloud = os.environ.get("CLAUDE_CODE_REMOTE") == "true"
        if not cloud and where is not None and not meter.meter_enabled(state_dir, where):
            return 0
        budget = None if cloud or where is None else meter.budget_status(state_dir, where)
        reason = payload.get("source") if event == "start" else None
        text = meter.run(
            event,
            meter_root=home / "meter",
            session_id=payload.get("session_id"),
            agent_id=payload.get("agent_id") if event != "start" else None,
            reason=reason if reason in meter.START_REASONS else "startup" if event == "start" else None,
            resume=resume_record(payload) if event == "start" else None,
            budget=budget,
            interval=interval_seconds(meter),
        )
        if not text:
            return 0
        json.dump({"hookSpecificOutput": {"hookEventName": host_event, "additionalContext": text}}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
