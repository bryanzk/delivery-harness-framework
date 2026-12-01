#!/usr/bin/env python3
"""Host-neutral evidence records: one line for each observed tool call.

A host adapter reads the host's payload and passes plain values to
`build_tool_event`; `record` appends the line. This file decides the fields,
the limits, what is kept of a command and of its output, and the rotation of
the files. It names no host.

The text of a command and of its output can hold secrets. A record keeps only
their length and a short hash, unless the caller states that the text may be
kept.

An adapter runs this file from a verbatim copy next to its hooks
(`scripts/build_guard_bundle.py`). Standard library only; Python 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

COMMAND_HEAD_LIMIT = 200
KEY_OUTPUT_LIMIT = 500
TEXT_FIELD_LIMIT = 500
MAX_RECORD_BYTES = 8 * 1024
MAX_FILE_BYTES = 32 * 1024 * 1024
DIRECTORY_MODE = 0o700
FILE_MODE = 0o600
PHASES = ("research", "requirements", "planning", "development", "validation", "review", "ship", "handoff")


def sha256_prefix(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def known_phase(value: Any) -> str:
    text = str(value)
    return text if text in PHASES else "unknown"


def build_tool_event(
    *,
    timestamp: str,
    session_id: str,
    cwd: str,
    phase: str,
    tool_name: str,
    command: str,
    output: str,
    output_source: str,
    keep_output_text: bool,
    exit_code: Any,
    raw_capture: bool,
) -> dict[str, Any]:
    """Build the record of one tool call.

    `exit_code` is recorded only when it is an integer. A host that reports no
    status gives None, and writing 0 for it would record a success that nobody
    observed. `keep_output_text` is True only when the caller passed a short
    key output on purpose; the raw result of a tool is never kept.
    """
    event = {
        "schema_version": 1,
        "timestamp": timestamp,
        "session_id": session_id[:TEXT_FIELD_LIMIT],
        "event_type": "tool_call",
        "cwd": cwd[:TEXT_FIELD_LIMIT],
        "phase": phase[:TEXT_FIELD_LIMIT],
        "tool_name": tool_name[:TEXT_FIELD_LIMIT],
        "command_present": bool(command),
        "command_length": len(command),
        "command_sha256_prefix": sha256_prefix(command),
        "raw_capture": raw_capture,
        "key_output": output[:KEY_OUTPUT_LIMIT] if keep_output_text else "",
        "output_length": len(output),
        "output_sha256_prefix": sha256_prefix(output),
        "output_source": output_source,
        "approval_state": "unknown",
        "failure_class": "none",
        "phase_trace": {"authoritative": False, "source": "payload_or_environment"},
    }
    event["exit_code_observed"] = isinstance(exit_code, int) and not isinstance(exit_code, bool)
    if event["exit_code_observed"]:
        event["exit_code"] = exit_code
    if raw_capture:
        event["command_head"] = command[:COMMAND_HEAD_LIMIT]
    if len(command.encode("utf-8")) > MAX_RECORD_BYTES or (keep_output_text and len(output) > KEY_OUTPUT_LIMIT):
        event["truncated"] = True
    return event


def serialize_event(event: dict[str, Any]) -> str:
    serialized = json.dumps(event, ensure_ascii=False, sort_keys=True)
    if len(serialized.encode("utf-8")) <= MAX_RECORD_BYTES:
        return serialized

    shortened = {
        key: value[:64] if isinstance(value, str) else value
        for key, value in event.items()
    }
    shortened["truncated"] = True
    serialized = json.dumps(shortened, ensure_ascii=False, sort_keys=True)
    if len(serialized.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ValueError("evidence record exceeds hard limit after truncation")
    return serialized


def writable_target(target_dir: Path, date: str, record_size: int) -> Path:
    """The file of that date with room for the record: `<date>.jsonl`, then `<date>.1.jsonl`, and so on."""
    sequence = 0
    while True:
        suffix = "" if sequence == 0 else f".{sequence}"
        target = target_dir / f"{date}{suffix}.jsonl"
        if not target.exists() or target.stat().st_size + record_size <= MAX_FILE_BYTES:
            return target
        sequence += 1


def append_event(target_dir: Path, event: dict[str, Any]) -> None:
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, mode=DIRECTORY_MODE, exist_ok=True)
    target_dir.chmod(DIRECTORY_MODE)
    record = serialize_event(event) + "\n"
    target = writable_target(target_dir, str(event["timestamp"])[:10], len(record.encode("utf-8")))
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, FILE_MODE)
    os.fchmod(descriptor, FILE_MODE)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        handle.write(record)


def record(target_dir: Path, event: dict[str, Any]) -> str | None:
    """Append the event. Never raises: returns None, or the text of the failure.

    An observer must not stop the tool call that it observes, so a directory
    that cannot be written, or a record that is too large, is reported and not
    raised.
    """
    try:
        append_event(target_dir, event)
    except Exception as exc:
        return str(exc) or type(exc).__name__
    return None
