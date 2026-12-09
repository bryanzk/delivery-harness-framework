#!/usr/bin/env python3
"""DHF resource meter: tell the model the real elapsed time, an owner-set time budget, and context usage.

Host-neutral core. An adapter maps the events of its host onto these kinds:

    start           a session starts; reason is startup, resume, clear, compact, or fork
    subagent_start  a sub-agent starts, resumes, or gets a new message
    subagent_stop   a sub-agent stops
    prompt          the user sends a prompt
    batch           a batch of tool calls has finished

and hands in two optional records in this vocabulary:

    resume    {"idle_seconds": int, "resent_tokens": int}
    snapshot  written by write_snapshot(): {"observed_at", "input_tokens", "window_tokens",
              "autocompact_percent", "valid", "source"}

The meter only reports. It enforces nothing, blocks nothing, and never invents a
number: a value it cannot read is shown as unknown with the mark [no source],
or left out. Every line ends with its source in square brackets.

`state_records` (the core records module) is set by the adapter before use.
Standard library only; Python 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

if __package__:
    from . import state_records
# A standalone adapter copy receives `state_records` from the adapter that runs it.

INTERVAL_SECONDS = 600
SNAPSHOT_MAX_AGE_SECONDS = 600
BUDGET_DISPLAY_AFTER_END = timedelta(minutes=60)
PRUNE_AFTER = timedelta(days=7)
MIN_BUDGET = timedelta(minutes=5)
MAX_BUDGET = timedelta(hours=24)
DURATION_PATTERN = re.compile(r"^(\d+)([mh])$")
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
START_REASONS = ("startup", "resume", "clear", "compact", "fork")
EVENTS = ("start", "subagent_start", "subagent_stop", "prompt", "batch")
HEADER = "DHF resource meter (as of {now}):"


# --- small helpers -----------------------------------------------------------

def valid_id(value: Any) -> bool:
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def parse_duration(raw: Any) -> timedelta | None:
    """`90m` or `2h`, from 5 minutes to 24 hours."""
    if not isinstance(raw, str):
        return None
    match = DURATION_PATTERN.fullmatch(raw.strip())
    if match is None:
        return None
    amount = int(match.group(1))
    value = timedelta(minutes=amount) if match.group(2) == "m" else timedelta(hours=amount)
    return value if MIN_BUDGET <= value <= MAX_BUDGET else None


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    minutes = seconds // 60
    if minutes < 120:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h"


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _local(moment: datetime) -> datetime:
    return moment.astimezone()


def clock_text(moment: datetime, now: datetime) -> str:
    """HH:MM on the current local day, else MM-DD HH:MM."""
    local, today = _local(moment), _local(now)
    return local.strftime("%H:%M") if local.date() == today.date() else local.strftime("%m-%d %H:%M")


def _read_json(path: Path) -> Any:
    """The object in a file; None when there is no file; "unreadable" for anything else."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, UnicodeError):
        return "unreadable"
    return value if isinstance(value, dict) else "unreadable"


def _atomic_json(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False)
            handle.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _create_exclusive(path: Path, record: dict) -> bool:
    """Create a file only if it does not exist yet. True when this call created it."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False)
        handle.write("\n")
    return True


# --- owner records: budget and switch ----------------------------------------

def _record_name(cwd: Any) -> tuple[Path, str] | None:
    workspace = state_records.workspace_key(cwd)
    if workspace is None:
        return None
    return workspace, hashlib.sha256(str(workspace).encode("utf-8")).hexdigest() + ".json"


def budget_path(state_dir: Path, cwd: Any) -> Path | None:
    found = _record_name(cwd)
    return None if found is None else Path(state_dir) / "budgets" / found[1]


def switch_path(state_dir: Path, cwd: Any) -> Path | None:
    found = _record_name(cwd)
    return None if found is None else Path(state_dir) / "meter" / found[1]


def write_budget(state_dir: Path, cwd: str, duration_raw: str, reason: str) -> tuple[dict | None, str]:
    """Write the owner's time budget of the workspace of `cwd` and audit it."""
    duration = parse_duration(duration_raw)
    if duration is None or not state_records.valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    found = _record_name(cwd)
    if found is None:
        return None, "NO_WORKSPACE"
    now = datetime.now(timezone.utc)
    record = {
        "schema_version": 1,
        "budget_seconds": int(duration.total_seconds()),
        "reason": reason,
        "workspace": str(found[0]),
        "created_at": now.isoformat(),
        "ends_at": (now + duration).isoformat(),
        "expires_at": (now + duration + BUDGET_DISPLAY_AFTER_END).isoformat(),
    }
    state_records.atomic_json(Path(state_dir) / "budgets" / found[1], record)
    state_records.append_audit(state_dir, {"event": "budget", **record})
    return record, "BUDGET_SET"


def clear_budget(state_dir: Path, cwd: str, reason: str) -> tuple[dict | None, str]:
    if not state_records.valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    found = _record_name(cwd)
    if found is None:
        return None, "NO_WORKSPACE"
    path = Path(state_dir) / "budgets" / found[1]
    existed = path.exists()
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    record = {"event": "budget-clear", "schema_version": 1, "reason": reason, "workspace": str(found[0]),
              "cleared_at": datetime.now(timezone.utc).isoformat(), "budget_existed": existed}
    state_records.append_audit(state_dir, record)
    return record, "BUDGET_CLEARED"


def write_switch(state_dir: Path, cwd: str, enabled: bool, reason: str) -> tuple[dict | None, str]:
    """Turn the meter on or off for the workspace of `cwd`. Off stays off until it is turned on."""
    if not state_records.valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    found = _record_name(cwd)
    if found is None:
        return None, "NO_WORKSPACE"
    path = Path(state_dir) / "meter" / found[1]
    now = datetime.now(timezone.utc).isoformat()
    record = {"schema_version": 1, "meter": "on" if enabled else "off", "reason": reason,
              "workspace": str(found[0]), "created_at": now}
    if enabled:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    else:
        state_records.atomic_json(path, record)
    state_records.append_audit(state_dir, {"event": "meter", **record})
    return record, "METER_ON" if enabled else "METER_OFF"


def meter_enabled(state_dir: Path, cwd: Any) -> bool:
    """False when the owner turned the meter off, or when the switch record cannot be read."""
    path = switch_path(state_dir, cwd)
    if path is None:
        return True
    value = _read_json(path)
    if value is None:
        return True
    return isinstance(value, dict) and value.get("meter") == "on"


def budget_status(state_dir: Path, cwd: Any, now: datetime | None = None) -> dict | None:
    """The owner's budget of the workspace: running, ended, or None (none, expired, or unreadable)."""
    now = now or datetime.now(timezone.utc)
    path = budget_path(state_dir, cwd)
    if path is None:
        return None
    value = _read_json(path)
    if not isinstance(value, dict):
        return None
    created, ends, expires = (parse_time(value.get(key)) for key in ("created_at", "ends_at", "expires_at"))
    seconds = value.get("budget_seconds")
    if None in (created, ends, expires) or not isinstance(seconds, int) or isinstance(seconds, bool) or now >= expires:
        return None
    return {"budget_seconds": seconds, "created_at": created, "ends_at": ends,
            "state": "running" if now < ends else "ended"}


# --- usage snapshot ----------------------------------------------------------

def write_snapshot(meter_root: Path, session_id: Any, *, input_tokens: Any, window_tokens: Any,
                   autocompact_percent: Any, valid: bool, source: str, now: datetime | None = None) -> bool:
    """Record what the host reported about context usage. A record with valid=False marks a reset."""
    if not valid_id(session_id):
        return False

    def count(value: Any) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    percent = autocompact_percent if isinstance(autocompact_percent, (int, float)) and not isinstance(autocompact_percent, bool) else None
    tokens, window = count(input_tokens), count(window_tokens)
    record = {
        "observed_at": (now or datetime.now(timezone.utc)).isoformat(),
        "input_tokens": tokens,
        "window_tokens": window,
        "autocompact_percent": percent,
        "valid": bool(valid and tokens and window),
        "source": source,
    }
    _atomic_json(Path(meter_root) / session_id / "statusline.json", record)
    return True


def _running_intervals(session_dir: Path) -> list:
    intervals = []
    try:
        names = os.listdir(session_dir)
    except OSError:
        return intervals
    for name in names:
        if not name.endswith(".json") or name in ("clock.json", "main.json", "statusline.json"):
            continue
        value = _read_json(session_dir / name)
        if isinstance(value, dict):
            started = parse_time(value.get("started_at"))
            if started is not None:
                intervals.append((started, parse_time(value.get("stopped_at"))))
            for run in value.get("past_runs") or []:
                if isinstance(run, list) and len(run) == 2:
                    began, ended = parse_time(run[0]), parse_time(run[1])
                    if began is not None and ended is not None:
                        intervals.append((began, ended))
    return intervals


def fresh_snapshot(session_dir: Path, last_reset: datetime | None, now: datetime) -> dict | None:
    value = _read_json(session_dir / "statusline.json")
    if not isinstance(value, dict) or value.get("valid") is not True:
        return None
    observed = parse_time(value.get("observed_at"))
    tokens, window = value.get("input_tokens"), value.get("window_tokens")
    if observed is None or not isinstance(tokens, int) or not isinstance(window, int) or tokens <= 0 or window <= 0:
        return None
    if (now - observed).total_seconds() > SNAPSHOT_MAX_AGE_SECONDS or observed > now + timedelta(seconds=5):
        return None
    if last_reset is not None and observed <= last_reset:
        return None
    for started, stopped in _running_intervals(session_dir):
        if observed >= started and (stopped is None or observed <= stopped):
            return None
    return {**value, "observed_at": observed}


# --- rendering ---------------------------------------------------------------

def _owner_mark(created: datetime) -> str:
    return f"[owner record, {_local(created).replace(microsecond=0).isoformat()}]"


def budget_line(budget: dict | None, now: datetime) -> str:
    if budget is None:
        return "- time_budget=none set [no source]"
    total = format_duration(budget["budget_seconds"])
    mark = _owner_mark(budget["created_at"])
    if budget["state"] == "running":
        left = format_duration((budget["ends_at"] - now).total_seconds())
        return (f"- time_budget={total} from {clock_text(budget['created_at'], now)}, {left} left, "
                f"ends {clock_text(budget['ends_at'], now)}; nothing enforces it; applies to this workspace {mark}")
    ago = format_duration((now - budget["ends_at"]).total_seconds())
    return f"- time_budget={total} ended {ago} ago; nothing enforces it {mark}"


def context_line(snapshot: dict | None, now: datetime) -> str:
    if snapshot is None:
        return "- context_input=unknown [no source]"
    percent = snapshot.get("autocompact_percent")
    clause = (f"host reports {int(round(percent))}% used of its auto-compact window (of the model window when auto-compaction is off)" if isinstance(percent, (int, float))
              else "auto-compact threshold not shown by this meter")
    observed = _local(snapshot["observed_at"]).strftime("%H:%M:%S")
    source = snapshot.get("source") if isinstance(snapshot.get("source"), str) and snapshot["source"].strip() else "host"
    return (f"- context_input={snapshot['input_tokens']:,} of {snapshot['window_tokens']:,} tokens in the model window; "
            f"{clause} [{source}, observed {observed}]")


def resume_line(resume: Any) -> str | None:
    if not isinstance(resume, dict):
        return None
    parts = []
    idle = resume.get("idle_seconds")
    if isinstance(idle, (int, float)) and not isinstance(idle, bool) and idle >= 0:
        parts.append(f"last response was {format_duration(idle)} ago")
    tokens = resume.get("resent_tokens")
    if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0:
        parts.append(f"tokens re-sent at resume={tokens:,}")
    return f"- resumed: {'; '.join(parts)} [host, at resume]" if parts else None


# --- session state -----------------------------------------------------------

def prune(meter_root: Path, now: datetime) -> None:
    """Remove session directories whose newest file is older than PRUNE_AFTER."""
    try:
        entries = list(os.scandir(meter_root))
    except OSError:
        return
    limit = (now - PRUNE_AFTER).timestamp()
    for entry in entries:
        if not entry.is_dir(follow_symlinks=False) or not valid_id(entry.name):
            continue
        try:
            newest = max([entry.stat(follow_symlinks=False).st_mtime] +
                         [item.stat(follow_symlinks=False).st_mtime for item in os.scandir(entry.path)])
        except OSError:
            continue
        if newest < limit:
            shutil.rmtree(entry.path, ignore_errors=True)


def _close_open_subagents(session_dir: Path, now: datetime) -> None:
    try:
        names = os.listdir(session_dir)
    except OSError:
        return
    for name in names:
        if not name.endswith(".json") or name in ("clock.json", "main.json", "statusline.json"):
            continue
        path = session_dir / name
        value = _read_json(path)
        if isinstance(value, dict) and value.get("started_at") and not value.get("stopped_at"):
            _atomic_json(path, {**value, "stopped_at": now.isoformat()})


def _budget_state(budget: dict | None) -> str:
    """What the model was last told about the budget: none, or which record and whether it ran or ended.

    The record's creation time is part of it, so a budget the owner replaces counts as a change.
    """
    return "none" if budget is None else f"{budget['state']}:{budget['created_at'].isoformat()}"


def run(event: str, *, meter_root: Path, session_id: Any, agent_id: Any = None, reason: Any = None,
        resume: Any = None, budget: dict | None = None, now: datetime | None = None,
        interval: int = INTERVAL_SECONDS) -> str | None:
    """Update the session state for one event and return the text to give the model, or None."""
    now = now or datetime.now(timezone.utc)
    if event not in EVENTS or not valid_id(session_id) or (agent_id is not None and not valid_id(agent_id)):
        return None
    if event == "subagent_stop" and agent_id is None:
        return None
    meter_root = Path(meter_root)
    session_dir = meter_root / session_id
    clock_path = session_dir / "clock.json"

    # The clock.
    clock = _read_json(clock_path)
    if event == "start":
        if reason == "startup":
            prune(meter_root, now)
        if not isinstance(clock, dict) or parse_time(clock.get("first_seen")) is None:
            clock = {"first_seen": now.isoformat(), "last_reset_at": None}
        if reason in ("compact", "clear"):
            clock = {**clock, "last_reset_at": now.isoformat()}
        _atomic_json(clock_path, clock)
        if reason in ("startup", "resume", "clear"):
            _close_open_subagents(session_dir, now)
    elif clock is None:
        clock = {"first_seen": now.isoformat(), "last_reset_at": None}
        if not _create_exclusive(clock_path, clock):
            clock = _read_json(clock_path)
    first_seen = parse_time(clock.get("first_seen")) if isinstance(clock, dict) else None
    last_reset = parse_time(clock.get("last_reset_at")) if isinstance(clock, dict) else None

    # The key of this caller.
    key = agent_id if agent_id is not None else "main"
    key_path = session_dir / f"{key}.json"
    state = _read_json(key_path)
    state = state if isinstance(state, dict) else {}
    if event == "subagent_stop":
        if state.get("started_at"):
            _atomic_json(key_path, {**state, "stopped_at": now.isoformat()})
        return None
    if event == "subagent_start":
        # Keep the earlier runs of this sub-agent: a snapshot taken during one stays excluded after a resume.
        past = [run for run in state.get("past_runs") or [] if isinstance(run, list) and len(run) == 2]
        if state.get("started_at") and state.get("stopped_at"):
            past.append([state["started_at"], state["stopped_at"]])
        cutoff = now - timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS)
        past = [run for run in past if (parse_time(run[1]) or now) >= cutoff]
        state = {**state, "started_at": now.isoformat(), "stopped_at": None, "past_runs": past}

    last = parse_time(state.get("last_injected_at"))
    current = _budget_state(budget)
    full = event == "start" or (event == "subagent_start" and last is None)
    changed = state.get("budget_shown") is not None and state.get("budget_shown") != current
    due = last is None or (now - last).total_seconds() >= interval
    if not (full or due or changed):
        if event == "subagent_start":
            _atomic_json(key_path, state)
        return None

    lines = [HEADER.format(now=_local(now).replace(microsecond=0).isoformat())]
    if first_seen is not None:
        lines.append(f"- elapsed={format_duration((now - first_seen).total_seconds())} wall time since "
                     f"{clock_text(first_seen, now)}, when DHF first saw this session; idle time included [computed now]")
    else:
        lines.append("- elapsed=unknown [no source]")
    if event == "start" and reason in ("resume", "fork"):
        line = resume_line(resume)
        if line:
            lines.append(line)
    if full or budget is not None or changed:
        lines.append(budget_line(budget, now))
    if agent_id is None:
        snapshot = fresh_snapshot(session_dir, last_reset, now)
        if full or snapshot is not None:
            lines.append(context_line(snapshot, now))
    _atomic_json(key_path, {**state, "last_injected_at": now.isoformat(), "budget_shown": current})
    return "\n".join(lines)
