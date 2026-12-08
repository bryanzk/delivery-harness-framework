#!/usr/bin/env python3
"""DHF Guard for agy (Antigravity CLI): the outer part of the PreToolUse hook.

agy runs this file for every tool call (registration: the `dhf` group of
~/.gemini/config/hooks.json, `/usr/bin/python3 -I -B`). It runs the inner
Guard, `dhf_agy_guard.py` next to it, in a child process and passes its
decision to agy.

Why two parts: agy 1.5.25 lets a call through when a hook fails (exit 1 or 2,
output that is not JSON, a timeout), and it has no setting that makes a
failed hook block. The Guard fault rule (docs/dhf-spec.md, section 8) says
that a Guard that fails blocks write calls, so this file applies that rule
when the inner Guard crashes, hangs, or prints something that is not a
decision. It must stay small: the only thing that can fail open is this file
itself (missing, broken, or no interpreter), and `dhf_conformance.py doctor
--host agy-cli` checks for that from outside agy.

Timing: the decision is made within TOTAL_SECONDS, also reading stdin; the
inner Guard gets INNER_SECONDS. The decision is written before the evidence of
a fault, which gets EVIDENCE_SECONDS of its own; the registration gives agy's
limit of 30 seconds.
Python 3.9 standard library only.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

WRITE_TOOLS = ("write_file", "edit_file")
TOTAL_SECONDS = 15
INNER_SECONDS = 10
EVIDENCE_SECONDS = 3
HERE = os.path.dirname(os.path.abspath(__file__))
INNER = os.path.join(HERE, "dhf_agy_guard.py")
FAULT_REASON = ("[harness] guard_fault (the DHF Guard failed, so write calls are blocked until it works again; "
                "the owner runs: python3 scripts/dhf_conformance.py doctor --host agy-cli)")


class _Expired(Exception):
    pass


def _expired(signum, frame):
    raise _Expired()


def _payload(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _tool(payload: dict) -> str:
    call = payload.get("toolCall")
    name = call.get("name") if isinstance(call, dict) else None
    return name if isinstance(name, str) else ""


def valid_decision(text: object) -> dict | None:
    """The inner Guard's decision, or None when its output is not exactly one decision object."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str):
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    if value == {}:
        return value
    if (isinstance(value, dict) and set(value) == {"decision", "reason"} and value["decision"] == "deny"
            and isinstance(value["reason"], str) and value["reason"].startswith("[harness] ")):
        return value
    return None


def _record_fault(payload: dict, blocked: bool, why: str) -> None:
    """Leave the evidence of a fault. Never raises: evidence must not change the decision."""
    try:
        import types

        path = os.path.join(HERE, "dhf_evidence_records.py")
        with open(path, "rb") as handle:
            core = types.ModuleType("dhf_evidence_records")
            core.__file__ = path
            exec(compile(handle.read(), path, "exec"), core.__dict__)
        local = time.localtime()
        offset = time.strftime("%z", local) or "+0000"
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", local) + offset[:3] + ":" + offset[3:]
        conversation = payload.get("conversationId")
        cwd = payload.get("cwd")
        cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
        tool = _tool(payload)
        if blocked:
            # The same fields as the Guard core's record of a block, with the fault's own reason.
            event = {
                "schema_version": 1,
                "timestamp": timestamp,
                "event_type": "guardrail_decision",
                "evidence_kind": "decision",
                "cwd": cwd[:200],
                "phase": "unknown",
                "tool_name": tool[:200] or "unknown",
                "approval_state": "blocked",
                "failure_class": "boundary_breach",
                "message": "guard_fault",
                "metadata": {"fault_cause": why},
            }
            if isinstance(conversation, str) and conversation:
                event["session_id"] = conversation[:200]
        else:
            # A call that the fault rule lets through: a pre-call record that names the fault, not a block.
            event = core.build_routine_event(
                timestamp=timestamp,
                session_id=conversation if isinstance(conversation, str) else "",
                cwd=cwd,
                phase="unknown",
                tool_name=tool,
                action_kind="unrecognized",
                target_paths=[],
                command="",
                outcome="",
                exit_code=None,
                extra={"host_event": "PreToolUse", "output_source": "pre_call", "guard_fault": True, "fault_cause": why},
            )
        core.record(os.path.join(os.path.expanduser("~"), ".gemini", "dhf", "evidence"), event)
    except Exception:
        pass


def fault(payload: dict) -> dict:
    """The fault rule: block a write call, let every other call through."""
    return {"decision": "deny", "reason": FAULT_REASON} if _tool(payload) in WRITE_TOOLS else {}


def decide(raw: bytes) -> tuple[dict, str]:
    """The decision and, when the fault rule made it, the cause ("" otherwise)."""
    payload = _payload(raw)
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-B", INNER],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=INNER_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as expired:
        # The inner Guard prints its decision before it writes evidence: a deny that it printed stands.
        printed = valid_decision(expired.stdout or b"")
        if printed and printed.get("decision") == "deny":
            return printed, ""
        return fault(payload), "inner_timeout"
    except _Expired:
        return fault(payload), "total_timeout"
    except Exception:
        return fault(payload), "inner_not_started"
    result = valid_decision(process.stdout)
    if result and result.get("decision") == "deny":
        return result, ""
    if process.returncode != 0:
        return fault(payload), "inner_exit_%d" % process.returncode
    if result is None:
        return fault(payload), "inner_invalid_output"
    return result, ""


def main() -> int:
    raw = b""
    result: dict = {}
    why = ""
    try:
        signal.signal(signal.SIGALRM, _expired)
        signal.alarm(TOTAL_SECONDS)
        raw = sys.stdin.buffer.read()
        result, why = decide(raw)
    except BaseException:
        # Anything else that fails here, the timer included, is a fault of the Guard.
        try:
            result, why = fault(_payload(raw)), "launcher_error"
        except BaseException:
            result, why = {}, ""
    try:
        signal.alarm(0)
    except Exception:
        pass
    try:
        # The decision goes out first. No output means "no decision": agy's own permission flow continues.
        if result:
            sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except BaseException:
        pass
    if why:
        # Evidence of the fault, within its own limit: it cannot delay or change the decision above.
        try:
            signal.alarm(EVIDENCE_SECONDS)
            print(f"dhf_agy_launcher: guard fault ({why})", file=sys.stderr)
            _record_fault(_payload(raw), bool(result), why)
        except BaseException:
            pass
        try:
            signal.alarm(0)
        except BaseException:
            pass
    return 0


if __name__ == "__main__":
    os._exit(main())
