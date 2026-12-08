#!/usr/bin/env python3
"""DHF Observe for agy (Antigravity CLI): the result of each tool call that ran.

Registered for `PostToolUse`. The hook never decides anything: it always exits
0 and prints nothing, also when the input cannot be read or the record cannot
be written.

Every call that the Guard lets through already has a record that the Guard
wrote before the call ran (`output_source` "pre_call"). agy sends no
PostToolUse for a call that is denied or cancelled, so this record is a second
line for the calls that finished (`output_source` "post_call"): it adds what
agy reported, success or failure. The two lines of one call have the same
conversation, tool name, and step index.

The fields and the limits of a record are in the core
(`dhf/core/evidence_records.py`); a verbatim copy of that file,
`dhf_evidence_records.py`, is next to this one and is run from source.
Never read or written: the tool result, the error text, file content, the
command text (only its length and a short hash), the prompt or message of a
subagent, the user's last input, and the transcript.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

WRITE_TOOLS = ("write_file", "edit_file")
READ_TOOLS = ("read_file",)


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
    return os.path.join(os.path.expanduser("~"), ".gemini", "dhf", "evidence")


def action(tool: str, args: dict) -> tuple:
    """Return (action kind, target paths, command text) for a tool call of this host."""
    if tool in WRITE_TOOLS or tool in READ_TOOLS:
        path = args.get("Path")
        return ("write" if tool in WRITE_TOOLS else "read"), ([path] if isinstance(path, str) and path else []), ""
    if tool == "run_command":
        command = args.get("CommandLine")
        return "execute", [], command if isinstance(command, str) else ""
    if tool == "invoke_subagent":
        return "delegate", [], ""
    return "unrecognized", [], ""


def build_event(core, payload: dict) -> dict:
    call = payload.get("toolCall")
    call = call if isinstance(call, dict) else {}
    tool = call.get("name") if isinstance(call.get("name"), str) else ""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    kind, paths, command = action(tool, args)
    failed = bool(payload.get("error"))
    extra = {"host_event": "PostToolUse", "output_source": "post_call"}
    step = payload.get("stepIdx")
    if isinstance(step, int) and not isinstance(step, bool):
        extra["step_idx"] = step
    conversation = payload.get("conversationId")
    cwd = payload.get("cwd")
    return core.build_routine_event(
        timestamp=datetime.now().astimezone().replace(microsecond=0).isoformat(),
        session_id=conversation if isinstance(conversation, str) else "",
        cwd=cwd if isinstance(cwd, str) and cwd else os.getcwd(),
        phase="unknown",
        tool_name=tool,
        action_kind=kind,
        target_paths=paths,
        command=command,
        outcome="host_reported_failure" if failed else "host_reported_success",
        exit_code=None,
        extra=extra,
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or payload.get("hookEventName") != "PostToolUse":
            return 0
        core = _load_core()
        problem = core.record(evidence_dir(), build_event(core, payload))
        if problem:
            print(f"dhf_agy_observer: the record was not written: {problem}", file=sys.stderr)
    except Exception:
        # An observer must not stop or change the call that it observes.
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
