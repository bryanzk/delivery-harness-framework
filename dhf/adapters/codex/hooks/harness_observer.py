#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


def _load_core():
    """Run the core copy next to this file from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evidence_records.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("dhf_evidence_records")
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


TEXT_FIELD_LIMIT = 500
DIRECTORY_MODE = 0o700
FILE_MODE = 0o600


def load_payload() -> dict[str, Any]:
    try:
        return json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()


def tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    for key in ("tool_input", "input", "arguments", "params"):
        value = payload.get(key)
        if isinstance(value, dict):
            return value
    return {}


def command_text(payload: dict[str, Any]) -> str | None:
    data = tool_input(payload)
    for key in ("command", "cmd"):
        if key in data:
            return str(data[key])
    for key in ("command", "cmd"):
        if key in payload:
            return str(payload[key])
    return None


def cwd_text(payload: dict[str, Any]) -> str:
    return str(payload.get("cwd") or tool_input(payload).get("cwd") or os.getcwd())


def fallback_phase(payload: dict[str, Any]) -> str:
    value = str(
        payload.get("phase")
        or tool_input(payload).get("phase")
        or os.environ.get("CODEX_HARNESS_PHASE")
        or "unknown"
    )
    return value


def evidence_dir() -> Path:
    return Path(os.environ.get("CODEX_HARNESS_EVIDENCE_DIR", str(codex_home() / "harness" / "evidence"))).expanduser()


def refresh_loaded_receipt(payload: dict[str, Any]) -> None:
    target_dir = codex_home() / "harness"
    target_dir.mkdir(parents=True, mode=DIRECTORY_MODE, exist_ok=True)
    target_dir.chmod(DIRECTORY_MODE)
    hook_path = Path(__file__).resolve()
    session_id = payload.get("session_id") or os.environ.get("CODEX_SESSION_ID")
    receipt = {
        "schema_version": 1,
        "hook_path": str(hook_path),
        "self_digest": hashlib.sha256(hook_path.read_bytes()).hexdigest(),
        "session_id": str(session_id)[:TEXT_FIELD_LIMIT] if session_id else None,
        "event_kind": str(
            payload.get("hook_event_name")
            or payload.get("event_kind")
            or payload.get("event_type")
            or "unknown"
        ),
        "written_at": now_iso(),
    }
    target = target_dir / "loaded-receipt.json"
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target_dir)
    try:
        os.fchmod(descriptor, FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(receipt, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
        parent_descriptor = os.open(target_dir, os.O_RDONLY)
        try:
            os.fsync(parent_descriptor)
        finally:
            os.close(parent_descriptor)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def observed_output(payload: dict[str, Any]) -> tuple[str, str, bool]:
    """Return (text, source, text_may_be_kept).

    A host puts the tool result in `tool_response`. That text is the raw output
    of an arbitrary command and can hold secrets, so only its length and hash
    are recorded. The older top-level keys are kept for callers that pass a
    short key output on purpose.
    """
    for key in ("key_output", "result", "output"):
        value = payload.get(key)
        if value:
            return str(value), "payload", True
    response = payload.get("tool_response")
    if response is None:
        return "", "none", False
    if isinstance(response, str):
        return response, "tool_response", False
    try:
        return json.dumps(response, ensure_ascii=False, sort_keys=True), "tool_response", False
    except (TypeError, ValueError):
        return str(response), "tool_response", False


def build_event(core, payload: dict[str, Any]) -> dict[str, Any]:
    command = command_text(payload) or ""
    output, output_source, keep_output_text = observed_output(payload)
    return core.build_tool_event(
        timestamp=now_iso(),
        session_id=str(payload.get("session_id") or os.environ.get("CODEX_SESSION_ID") or ""),
        cwd=cwd_text(payload),
        phase=core.known_phase(fallback_phase(payload)),
        tool_name=str(payload.get("tool_name") or payload.get("tool") or payload.get("name") or "unknown"),
        command=command,
        output=output,
        output_source=output_source,
        keep_output_text=keep_output_text,
        exit_code=payload.get("exit_code"),
        raw_capture=os.environ.get("CODEX_HARNESS_EVIDENCE_RAW") == "1",
    )


def main() -> int:
    payload = load_payload()
    try:
        refresh_loaded_receipt(payload)
    except Exception as exc:  # Loaded evidence is best-effort; sync fails closed later.
        print(f"[harness_observer] loaded receipt warning: {exc}", file=sys.stderr)
    try:
        core = _load_core()
        failure = core.record(evidence_dir(), build_event(core, payload))
        if failure is not None:
            print(f"[harness_observer] warning: {failure}", file=sys.stderr)
    except Exception as exc:  # Observer must not block the originating tool call.
        print(f"[harness_observer] warning: {exc}", file=sys.stderr)
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
