#!/usr/bin/env python3
"""The owner's declarations as the Codex host supplies them.

The rules and the record formats are in the core (`dhf/core/state_records.py`).
A verbatim copy of that file is next to this one, and it is run from source.
This file holds what only this host has: where the records live under the
Codex home, and how to read the owner's grant lines from a session record.
"""
from __future__ import annotations

import json
import os
import types
from pathlib import Path
from typing import Any


def _load_core() -> types.ModuleType:
    """Run the core copy from its source, never from a bytecode cache."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state_records.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("dhf_state_records")
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


_core = _load_core()

DECLARABLE_PHASES = _core.DECLARABLE_PHASES
UUID_PATTERN = _core.UUID_PATTERN
PROFILES = _core.PROFILES
workspace_key = _core.workspace_key
_git_root_from_cwd = _core.git_root_from_cwd
_canonical_cwd = _core.canonical_cwd


def _codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()


def state_dir() -> Path:
    return _codex_home() / "task-state"


def _sessions_root() -> Path:
    return (_codex_home() / "sessions").resolve(strict=False)


def _path_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _session_meta(events: list[dict[str, Any]], session_id: str) -> tuple[dict[str, Any] | None, str | None]:
    first = events[0]
    payload = first.get("payload")
    if first.get("type") != "session_meta" or not isinstance(payload, dict):
        return None, "TRANSCRIPT_INVALID"
    if session_id not in {payload.get("id"), payload.get("session_id")}:
        return None, "TRANSCRIPT_IDENTITY_MISMATCH"
    return payload, None


def _is_user_message(event: dict[str, Any]) -> bool:
    payload = event.get("payload")
    return (
        event.get("type") == "response_item"
        and isinstance(payload, dict)
        and payload.get("type") == "message"
        and payload.get("role") == "user"
    )


def _is_owner_confirmation(event: dict[str, Any]) -> bool:
    payload = event.get("payload")
    return (
        event.get("type") == "event_msg"
        and isinstance(payload, dict)
        and payload.get("type") == "user_message"
    )


def _eligible_root_path(path: Path, session_id: str, sessions_root: Path) -> Path | None:
    try:
        resolved = path.resolve(strict=False)
    except (OSError, RuntimeError):
        return None
    if not _path_within(resolved, sessions_root):
        return None
    if not resolved.name.endswith(f"-{session_id}.jsonl"):
        return None
    return resolved if resolved.is_file() else None


def _find_root_transcript(session_id: str) -> Path | None:
    if not UUID_PATTERN.fullmatch(session_id):
        return None
    sessions_root = _sessions_root()
    try:
        paths = sessions_root.glob(f"*/*/*/rollout-*-{session_id}.jsonl")
        matches = [candidate for path in paths if (candidate := _eligible_root_path(path, session_id, sessions_root))]
    except OSError:
        return None
    return matches[0] if len(matches) == 1 else None


def declaration_path(raw_cwd: Any) -> Path | None:
    return _core.declaration_path(state_dir(), raw_cwd)


def profile_path(raw_cwd: Any) -> Path | None:
    return _core.profile_path(state_dir(), raw_cwd)


def resolve_profile(raw_cwd: Any) -> tuple[str, str]:
    return _core.resolve_profile(state_dir(), raw_cwd)


def resolve_self_declared(raw_cwd: Any, policy: dict[str, Any]) -> tuple[str | None, str]:
    return _core.resolve_self_declared(state_dir(), raw_cwd, policy)


def target_workspaces(raw_cwd: Any, names: Any, read_phase: Any, permits: Any) -> dict[str, Any]:
    return _core.target_workspaces(state_dir(), raw_cwd, names, read_phase, permits)


def _read_all_events(path: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Every event of a transcript. A line that does not decode is skipped,
    except the first: the host may be writing the last line right now."""
    events: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for index, line in enumerate(handle):
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    if index == 0:
                        return None, "TRANSCRIPT_INVALID"
                    continue
                if isinstance(event, dict):
                    events.append(event)
    except OSError:
        return None, "NO_TRANSCRIPT"
    return (events, None) if events else (None, "TRANSCRIPT_INVALID")


def _owner_texts(events: list[dict[str, Any]]) -> list[str]:
    """Text of every message the owner typed, in order.

    A user message counts only when the host confirms it with the user_message
    event right after it: text the host injects into the user role is not
    the owner's.
    """
    texts: list[str] = []
    for index in range(1, len(events) - 1):
        if not _is_user_message(events[index]) or not _is_owner_confirmation(events[index + 1]):
            continue
        content = events[index]["payload"].get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "input_text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
    return texts


def resolve_group_grants(session_id: Any, raw_cwd: Any) -> tuple[set[str] | None, str]:
    """Return the groups the owner granted in this session, or None and a reason.

    The grant lives in the session's own transcript, so it is valid in that
    session only and ends with it. The session must be a user thread opened in
    the same repository (or directory) as `raw_cwd`. The last grant line wins;
    `none` withdraws every grant.
    """
    if not isinstance(session_id, str) or UUID_PATTERN.fullmatch(session_id) is None:
        return None, "INVALID_SESSION_ID"
    transcript = _find_root_transcript(session_id)
    if transcript is None:
        return None, "NO_TRANSCRIPT"
    events, error = _read_all_events(transcript)
    if events is None:
        return None, error or "TRANSCRIPT_INVALID"
    meta, error = _session_meta(events, session_id)
    if meta is None or meta.get("id") != session_id:
        return None, error or "TRANSCRIPT_IDENTITY_MISMATCH"
    if meta.get("thread_source") != "user":
        return None, "THREAD_SOURCE_NOT_ELIGIBLE"
    root_repo = _git_root_from_cwd(meta.get("cwd"))
    current_repo = _git_root_from_cwd(raw_cwd)
    if root_repo is not None or current_repo is not None:
        if root_repo is None or current_repo is None or root_repo != current_repo:
            return None, "ROOT_REPO_MISMATCH"
    elif _canonical_cwd(meta.get("cwd")) is None or _canonical_cwd(meta.get("cwd")) != _canonical_cwd(raw_cwd):
        return None, "ROOT_WORKSPACE_MISMATCH"
    return _core.groups_from_owner_texts(_owner_texts(events))
