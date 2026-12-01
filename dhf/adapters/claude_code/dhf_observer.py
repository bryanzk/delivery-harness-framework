#!/usr/bin/env python3
"""DHF Observe for Claude Code: one evidence record for each tool call that ran.

Registered for `PostToolUse` and `PostToolUseFailure`. The hook never decides
anything: it always exits 0 and prints nothing, also when the input cannot be
read or the record cannot be written.

The fields and the limits of a record are in the core
(`dhf/core/evidence_records.py`); a verbatim copy of that file,
`dhf_evidence_records.py`, is next to this one and is run from source. This file
holds what only this host has: the payload, the tool names, the place of the
evidence directory, and how this host reports an exit code.

A call that the Guard denies does not run, so the host sends no `PostToolUse`
for it. The Guard writes the record of that call.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime

EVENTS = ("PostToolUse", "PostToolUseFailure")
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path", "Glob": "path", "Grep": "path"}
DELEGATE_TOOLS = ("Agent", "Task")
# The host gives no exit code field. A failed shell call starts its error text with this line.
EXIT_CODE_LINE = re.compile(r"^Exit code (-?\d{1,5})$")


def _load_core():
    """Run the core copy next to this file from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dhf_evidence_records.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("dhf_evidence_records")
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def evidence_dir() -> str:
    home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".claude")))
    return os.path.join(home, "dhf", "evidence")


def action(tool: str, tool_input: dict) -> tuple:
    """Return (action kind, target paths, command text) for a tool call of this host."""
    if tool in WRITE_TOOLS or tool in READ_TOOLS:
        key = WRITE_TOOLS.get(tool) or READ_TOOLS[tool]
        path = tool_input.get(key)
        return ("write" if tool in WRITE_TOOLS else "read"), ([path] if isinstance(path, str) and path else []), ""
    if tool == "Bash":
        command = tool_input.get("command")
        return "execute", [], command if isinstance(command, str) else ""
    if tool in DELEGATE_TOOLS:
        return "delegate", [], ""
    return "unrecognized", [], ""


def exit_code_of(payload: dict):
    """The exit code that the host reported, or None. Never a guess."""
    if payload.get("hook_event_name") != "PostToolUseFailure":
        return None
    error = payload.get("error")
    if not isinstance(error, str):
        return None
    match = EXIT_CODE_LINE.match(error.split("\n", 1)[0].strip())
    return int(match.group(1)) if match else None


def build_event(core, payload: dict) -> dict:
    tool = payload.get("tool_name")
    tool = tool if isinstance(tool, str) else ""
    tool_input = payload.get("tool_input")
    kind, paths, command = action(tool, tool_input if isinstance(tool_input, dict) else {})
    failed = payload.get("hook_event_name") == "PostToolUseFailure"
    extra = {"host_event": payload.get("hook_event_name")}
    for key in ("permission_mode", "agent_id", "agent_type", "tool_use_id", "duration_ms", "is_interrupt"):
        if key in payload:
            extra[key] = payload[key]
    session = payload.get("session_id")
    cwd = payload.get("cwd")
    return core.build_routine_event(
        timestamp=datetime.now().astimezone().replace(microsecond=0).isoformat(),
        session_id=session if isinstance(session, str) else "",
        cwd=cwd if isinstance(cwd, str) and cwd else os.getcwd(),
        phase="unknown",
        tool_name=tool,
        action_kind=kind,
        target_paths=paths,
        command=command,
        outcome="host_reported_failure" if failed else "host_reported_success",
        exit_code=exit_code_of(payload),
        extra=extra,
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or payload.get("hook_event_name") not in EVENTS:
            return 0
        core = _load_core()
        core.record(evidence_dir(), build_event(core, payload))
    except Exception:
        # An observer must not stop or change the call that it observes.
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
