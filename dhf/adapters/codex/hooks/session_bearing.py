#!/usr/bin/env python3
"""SessionStart hook of the Codex adapter: give a new session the state of the workspace.

The rules are in the core (`dhf/core/bearing.py`); a verbatim copy of that file
is next to this one and is run from source. This file holds what only this
host has: the payload, the place of the receipt under the Codex home, the time
budget of this host's session start, the place of the owner's profile record,
and the shape of the answer.
"""
from __future__ import annotations

import json
import os
import sys
from inspect import signature
from pathlib import Path
from typing import Any


BUDGET_SECONDS = 0.18
CONTEXT_LIMIT = 4000


def _load_sibling(filename: str, name: str):
    """Run a core copy next to this file from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType(name)
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def _load_core():
    return _load_sibling("bearing.py", "dhf_bearing")


def phase_loader(payload: dict[str, Any], home: Path, records: Any):
    """Read both inputs independently of the Guard's own hook payload."""
    def load():
        session = {}
        try:
            policy = json.loads((home / "runtime" / "tool-policy.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {"session": session}
        if not isinstance(policy, dict):
            return {"session": session}
        task_state = _load_sibling("task_state.py", "dhf_task_state")
        resolver = task_state.resolve_declared_phase
        if "message" in signature(resolver).parameters:
            session["phase"], _ = resolver(payload, policy, message=session)
        else:
            session["phase"], _ = resolver(payload, policy)
        terminal = getattr(records, "phase_status", None)
        return {"session": session, "record": terminal(home / "task-state", payload.get("cwd"), policy) if terminal else None}
    return load


def bearing_text(payload: dict[str, Any]) -> Any:
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip():
        return None
    core = _load_core()
    home = codex_home()
    receipts = home / "harness"

    def profile_loader():
        return records.profile_status(home / "task-state", cwd)

    records = _load_sibling("state_records.py", "dhf_state_records")
    parameters = signature(core.run).parameters
    if "phase_loader" not in parameters:
        # Sync can update the hook before its adjacent core files.
        if "profile_loader" in parameters:
            return core.run(cwd, receipts, BUDGET_SECONDS, profile_loader=profile_loader)
        return core.run(cwd, receipts, BUDGET_SECONDS)
    notes = _load_sibling("thread_notes.py", "dhf_thread_notes")
    notes.state_records = records
    return core.run(
        cwd, receipts, BUDGET_SECONDS, profile_loader=profile_loader,
        phase_loader=phase_loader(payload, home, records), thread_notes=notes, state_root=home,
        context_limit=CONTEXT_LIMIT, snapshot=snapshot_name(payload),
    )


def snapshot_name(payload: dict[str, Any]) -> str:
    """Say when the phase line was read: the host starts this hook again after a compaction."""
    return "compaction" if payload.get("source") == "compact" else "session start"


def load_payload() -> dict[str, Any]:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def codex_home() -> Path:
    if os.environ.get("CODEX_HOME"):
        return Path(os.environ["CODEX_HOME"]).expanduser()
    return Path.home() / ".codex"


def main() -> int:
    try:
        payload = load_payload()
        context = bearing_text(payload)
        if context is None:
            return 0
        response = {
            "continue": True,
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context,
            },
        }
        json.dump(response, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
