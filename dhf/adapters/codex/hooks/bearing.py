#!/usr/bin/env python3
"""Host-neutral session bearing: what a new session gets from persistent state.

The workspace owns a recovery helper, `scripts/harness_recover.py`. This file
calls it inside a time budget and combines its answer with worktree notes
and owner records. It also updates the session-start receipt. A host adapter decides when this runs, where the receipt
lives, and how the text reaches the session. This file names no host.

The text is facts only. It carries no grant: a grant of an earlier session is
not valid in a new one.

An adapter runs this file from a verbatim copy next to its hooks
(`scripts/build_guard_bundle.py`). Standard library only; Python 3.9.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_BUDGET_SECONDS = 0.18
RECEIPT_NAME = "bearing-receipt.json"
RECEIPT_LOCK_SECONDS = 0.05
# Tried in order. A repository whose recovery helper does not know a flag
# answers "unrecognized arguments", and only that answer moves to the next one.
RECOVER_FLAG_CHAIN = (("--bearing", "--json"), ("--boundary", "--json"), ("--json",))
# The existing helper allowlist. Legacy items have the lowest retention priority.
ITEMS = ("phase", "next_safe_task", "boundary_verdict", "dirty_status", "confirmed_facts", "blockers")
HEADER = "Harness session bearing (recovered repo state):"
# The header of a text that holds the profile line only: nothing was recovered.
PROFILE_HEADER = "DHF profile:"


def run_recover(command: list[str], deadline: float) -> subprocess.CompletedProcess[str] | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=remaining,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def recover_bearing(repo_root: Path, deadline: float) -> tuple[dict[str, Any] | None, str]:
    """Return the recovered payload and an outcome word for the receipt."""
    recover = repo_root / "scripts" / "harness_recover.py"
    if not recover.is_file():
        return None, "no_recover_helper"
    base = [sys.executable, str(recover), "--repo-root", str(repo_root)]
    result = None
    for index, flags in enumerate(RECOVER_FLAG_CHAIN):
        try:
            result = run_recover([*base, *flags], deadline)
        except UnicodeError:
            return None, "recover_output_invalid"
        if result is None:
            return None, "timeout"
        if result.returncode == 0:
            break
        last = index == len(RECOVER_FLAG_CHAIN) - 1
        if last or f"unrecognized arguments: {flags[0]}" not in result.stderr:
            return None, "recover_failed"
    try:
        payload = json.loads(result.stdout)
    except (ValueError, RecursionError):
        return None, "recover_output_invalid"
    if not isinstance(payload, dict):
        return None, "recover_output_invalid"
    return {key: payload[key] for key in ITEMS if key in payload}, "delivered"


def _stamp(value: Any) -> str:
    # Whole seconds: the fraction costs length and tells the reader nothing.
    # In the zone of the machine, as before this change: the owner reads the end time against the clock.
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone().replace(microsecond=0).isoformat()
    return "time unknown"


def _short(head: str) -> str:
    return head[:7]


def _owner_mark(status: dict) -> str:
    return f"owner record, {_stamp(status.get('created_at'))}, expires {_stamp(status.get('expires_at'))}"


def _note_mark(source: str, item: dict, head: str | None, now: datetime) -> str:
    marks = [source, _stamp(datetime.fromisoformat(item["at"])) if item["at"] else "time unknown"]
    if item["head"]:
        marks.append(f"HEAD {_short(item['head'])}")
        if head and not head.startswith(item["head"]):
            marks.append(f"stale: HEAD is now {_short(head)}")
    if item["at"]:
        age = now - datetime.fromisoformat(item["at"])
        if age > timedelta(hours=24):
            marks.append(f"stale: written {age // timedelta(hours=1)}h ago")
    return ", ".join(marks)


def _quoted(value: str) -> str:
    # Escape isolated surrogates so a damaged record cannot break stdout encoding.
    return json.dumps(value, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8")


def _fit(lines: list[tuple[str, int]], limit: int) -> str | None:
    size = sum(len(line) + 1 for line, _ in lines) - 1
    if size <= limit:
        return "\n".join(line for line, _ in lines)
    marker = "- truncated=additional lines omitted [computed now]"
    size += 1 + len(marker)
    # A zero priority protects a required line. Within a group, drop in input order.
    dropped = set()
    for priority, index in sorted((priority, index) for index, (_, priority) in enumerate(lines) if priority):
        if size <= limit:
            break
        dropped.add(index)
        size -= len(lines[index][0]) + 1
    if size > limit:
        # Values full of quotes or backslashes double in length when encoded, and the
        # required lines alone can pass the limit. Keep the required lines that fit, in order.
        kept, used = [], len(marker)
        for index, (line, _) in enumerate(lines):
            if index not in dropped and used + len(line) + 1 <= limit:
                kept.append(line)
                used += len(line) + 1
        return "\n".join(kept + [marker]) if kept else None
    return "\n".join([line for index, (line, _) in enumerate(lines) if index not in dropped] + [marker])


def render_context(recovered: dict, notes: dict | None, facts: dict | None, profile: dict,
                   phase: dict, head: str | None, now: datetime, snapshot: str,
                   context_limit: int, clean_text: Any) -> tuple[str | None, tuple[str, ...]]:
    """Render whole lines and describe the sources that survived truncation."""
    lines = [(HEADER, 0)]
    sources: dict[int, tuple[str, ...]] = {}

    def add(key, value, mark, *, quoted=False, drop=0, source=()):
        if source:
            sources[len(lines)] = source
        lines.append((f"- {key}={_quoted(value) if quoted else value} [{mark}]", drop))

    def helper(key):
        values = recovered.get(key)
        if not isinstance(values, list):
            values = [values]
        return [value for raw in values if (value := clean_text(raw, on_read=True)) and value.strip()]

    def helper_line(key, value, drop=0):
        add(key, value, "helper, time unknown", quoted=True, drop=drop, source=("helper",))

    def note_line(key, item, source="agent", drop=0):
        add(key, item["value"], _note_mark(source, item, head, now), quoted=True, drop=drop, source=(source,))

    note = ("facts only, not authorization; the Guard re-reads the phase on every tool call; "
            "helper items are the workspace record; agent items are clues; verify items marked stale")
    add("note", note, "computed now")
    for index, profile_line in enumerate(profile_lines(profile)):
        if index == 0 and profile.get("source") == "OWNER_DECLARED":
            sources[len(lines)] = ("owner record",)
        lines.append((profile_line, 0))
    add("head", _short(head) if head else "unknown", "computed now")

    record = phase.get("record") or {}
    session = phase.get("session")
    effective = record.get("phase")
    caveat = "" if profile.get("profile") == "governed" else " (not used by the Guard in this profile)"
    as_of = f"as of {snapshot}"
    comparisons = {}
    if session is None:
        if effective:
            add("phase", _quoted(effective) + caveat, f"{_owner_mark(record)}, {as_of}", source=("owner record",))
            comparisons["owner record"] = effective
        else:
            add("phase", "none declared by owner" + caveat, f"computed now, {as_of}")
    else:
        session_phase = session.get("phase")
        session_mark = f"owner message, {_stamp(session.get('created_at'))}"
        if effective and effective == session_phase:
            add("phase", _quoted(effective) + caveat,
                f"{session_mark}; {_owner_mark(record)}; agree, {as_of}", source=("owner message", "owner record"))
            comparisons["owner declarations"] = effective
        else:
            effective = None
            add("phase", "unknown (the Guard's phase depends on whether it can read the session declaration)" + caveat,
                f"computed now, {as_of}")
            if session_phase:
                add("phase_session", session_phase, session_mark, quoted=True, source=("owner message",))
                comparisons["phase_session (owner message)"] = session_phase
            else:
                add("phase_session", "not read by this hook", "computed now")
            if record.get("phase"):
                add("phase_record", record["phase"], f"{_owner_mark(record)}, {as_of}",
                    quoted=True, source=("owner record",))
                comparisons["phase_record (owner record)"] = record["phase"]
            else:
                add("phase_record", "none declared by owner", "computed now")

    notes_data = notes or {}
    helper_phases = helper("phase")
    agent_phase = notes_data.get("working_phase")
    for index, value in enumerate(helper_phases):
        helper_line("helper_phase", value, 6 if effective or index else 0)
    if agent_phase:
        note_line("agent_phase", agent_phase, drop=6 if effective or helper_phases else 0)
    helper_next = helper("next_safe_task")
    agent_next = notes_data.get("next_safe_task")
    conflicts = []
    if helper_next and agent_next and any(value != agent_next["value"] for value in helper_next):
        conflicts.append("next_safe_task: the helper and agent values differ")
    for label, owner_phase in comparisons.items():
        different = []
        if any(value != owner_phase for value in helper_phases):
            different.append("helper_phase")
        if agent_phase and agent_phase["value"] != owner_phase:
            different.append("agent_phase")
        if different:
            conflicts.append(f"phase: {label} says {_quoted(owner_phase)}; {', '.join(different)} differs; "
                             "the Guard uses its owner declaration")
    for conflict in conflicts:
        add("conflict", conflict, "computed now")

    for index, value in enumerate(helper_next):
        helper_line("next_safe_task", value, 1 if index else 0)
    if agent_next:
        note_line("agent_next_safe_task" if helper_next else "next_safe_task", agent_next)
    elif not helper_next:
        add("next_safe_task", "unknown", "no source")

    helper_blockers = helper("blockers")
    agent_blockers = notes_data.get("blockers", [])
    for index, value in enumerate(helper_blockers):
        helper_line("blockers", value, 4 if index >= 2 else 0)
    for index, item in enumerate(agent_blockers, start=len(helper_blockers)):
        note_line("blockers", item, drop=4 if index >= 2 else 0)
    if not (helper_blockers or agent_blockers):
        add("blockers", "none recorded", "no source")

    owner_facts = (facts or {}).get("facts", [])
    helper_facts = helper("confirmed_facts")
    for index, value in enumerate(helper_facts):
        helper_line("confirmed_facts", value, 3 if owner_facts or index else 0)
    for index, item in enumerate(owner_facts):
        note_line("confirmed_facts", item, "owner record", drop=5 if index < len(owner_facts) - 1 else 0)
    if not (owner_facts or helper_facts):
        add("confirmed_facts", "none recorded", "no source")

    for item in notes_data.get("findings", []):
        note_line("agent_finding", item, "agent finding, not a receipt", drop=2)
    for value in helper("boundary_verdict"):
        helper_line("boundary_verdict", value, 1)
    for value in helper("dirty_status"):
        if value in {"clean", "dirty"}:
            helper_line("dirty_status", value, 1)
    if notes is None:
        add("thread_note", "unreadable", "computed now")
    if facts is None:
        add("owner_fact", "unreadable", "computed now")

    context = _fit(lines, context_limit)
    present = set(context.split("\n")) if context else set()
    delivered_sources = dict.fromkeys(source for index, tags in sources.items() if lines[index][0] in present for source in tags)
    return context, tuple(delivered_sources)


def write_receipt(target_dir: Path, outcome: str, repo_root: Path | None, elapsed: float, budget_seconds: float = DEFAULT_BUDGET_SECONDS,
                  sources: tuple[str, ...] = ()) -> None:
    """Leave a trace of every run inside a repository, so a bearing that never
    arrives can be seen. Writes only into an existing directory and never
    raises."""
    try:
        target_dir = Path(target_dir)
        if not target_dir.is_dir():
            return
        target = target_dir / RECEIPT_NAME
        # Two sessions can start at once. The lock covers the whole
        # read-modify-write so neither run, nor a miss, is lost.
        with (target_dir / f".{RECEIPT_NAME}.lock").open("a") as lock:
            if not _lock_within(lock, RECEIPT_LOCK_SECONDS):
                # The receipt is evidence only. A lock that another session holds
                # too long must not keep this session start waiting.
                return
            _update_receipt(target_dir, target, outcome, repo_root, elapsed, budget_seconds, sources)
    except Exception:
        return


def _lock_within(lock, seconds: float) -> bool:
    """Take the advisory lock, waiting at most `seconds`. True on a platform without flock."""
    try:
        import fcntl
    except ImportError:
        return True
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.002)


def _update_receipt(target_dir: Path, target: Path, outcome: str, repo_root: Path | None, elapsed: float, budget_seconds: float, sources: tuple[str, ...]) -> None:
    try:
        receipt = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(receipt, dict):
            receipt = {}
    except (OSError, ValueError, RecursionError):
        receipt = {}
    now = datetime.now().astimezone().replace(microsecond=0).isoformat()
    delivered = outcome in {"delivered", "notes_only"}
    counts = receipt.get("outcomes") if isinstance(receipt.get("outcomes"), dict) else {}
    counts[outcome] = int(counts.get(outcome, 0) or 0) + 1
    receipt.update(
        {
            "schema_version": 1,
            "budget_seconds": budget_seconds,
            "last_run_at": now,
            "last_outcome": outcome,
            "sources": sources,
            "last_source": sources[-1] if sources else None,
            "last_elapsed_seconds": round(elapsed, 4),
            "last_repo_root": str(repo_root) if repo_root is not None else None,
            "runs": int(receipt.get("runs", 0) or 0) + 1,
            "delivered": int(receipt.get("delivered", 0) or 0) + (1 if delivered else 0),
            "misses": int(receipt.get("misses", 0) or 0) + (0 if delivered else 1),
            "outcomes": counts,
        }
    )
    if delivered:
        receipt["last_delivered_at"] = now
    else:
        receipt["last_miss_at"] = now
        receipt["last_miss_outcome"] = outcome
        receipt["last_miss_repo_root"] = str(repo_root) if repo_root is not None else None
    temporary = target_dir / f".{RECEIPT_NAME}.{os.getpid()}.tmp"
    temporary.write_text(json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def format_profile_line(status: Any) -> str | None:
    """One line of facts about the governance profile of the workspace, or None.

    `status` is the answer of `profile_status` of the state records. The line
    names no command and gives no advice: only the owner sets a profile.
    """
    if not isinstance(status, dict):
        return None
    profile, source = status.get("profile"), status.get("source")
    if source == "OWNER_DECLARED" and profile in ("light", "standard", "governed") and isinstance(status.get("expires_at"), datetime):
        remaining = status.get("remaining_seconds")
        soon = isinstance(remaining, int) and not isinstance(remaining, bool) and remaining < 3600
        return f"- profile={profile} [{_owner_mark(status)}{', less than 1 hour left' if soon else ''}]"
    if source == "NO_PROFILE":
        return "- profile=light [computed now, no owner record]"
    if source == "PROFILE_EXPIRED":
        previous = status.get("expired_profile")
        whose = f"previous {previous} record" if previous in ("light", "standard", "governed") else "owner record"
        return f"- profile=light [computed now, {whose} expired {_stamp(status.get('expires_at'))}]"
    if source == "PROFILE_INVALID":
        return "- profile=governed [computed now, owner record cannot be read; the strictest profile applies]"
    return None


PROFILE_NOTICE = ("- profile_notice=the previous governed record expired; this workspace is now light. "
                  "Tell the owner in your next reply. Only the owner sets the profile. [computed now]")


def profile_lines(status: Any) -> list[str]:
    """The profile line, and after it a notice when the expired record was governed.

    Both outputs of `run` use it: the full text and the text of a profile
    record alone. The notice stays until the owner sets a profile again.
    """
    line = format_profile_line(status)
    if line is None:
        return []
    if status.get("source") == "PROFILE_EXPIRED" and status.get("expired_profile") == "governed":
        return [line, PROFILE_NOTICE]
    return [line]


def _load_status(loader: Any) -> dict:
    if loader is not None:
        try:
            status = loader()
            if isinstance(status, dict):
                return status
        except Exception:
            pass
    return {}


def run(
    cwd_value: Any,
    receipt_dir: Path,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    record_missing_helper: bool = False,
    profile_loader: Any = None,
    *,
    phase_loader: Any = None,
    thread_notes: Any = None,
    state_root: Path | None = None,
    context_limit: int = 4000,
    snapshot: str = "session start",
) -> str | None:
    """Read and render a workspace snapshot; only the recovery helper runs as a subprocess."""
    started = time.monotonic()
    repo_root = None
    context = None
    outcome = "error"
    sources = ()
    try:
        if thread_notes is None:
            from dhf.core import thread_notes
        repo_root = thread_notes.state_records.git_root_from_cwd(cwd_value)
        recovered, outcome = recover_bearing(repo_root, started + budget_seconds) if repo_root else (None, "no_workspace")
        profile = _load_status(profile_loader)
        now = datetime.now(timezone.utc)
        notes, facts = {}, {}
        if state_root is not None and cwd_value:
            notes = thread_notes.load_notes(state_root, cwd_value, now=now)
            facts = thread_notes.load_facts(state_root, cwd_value, now=now)
        phase = _load_status(phase_loader)
        has_phase = any(status and status.get("phase") for status in phase.values())
        if recovered is not None or notes != {} or facts != {} or has_phase:
            profile = profile or {"profile": "light", "source": "NO_PROFILE"}
            head = thread_notes.read_head(repo_root) if repo_root else None
            context, sources = render_context(recovered or {}, notes, facts, profile, phase, head, now,
                                              snapshot, context_limit, thread_notes.clean_text)
            if context is None:
                outcome = "error"
            elif recovered is None:
                outcome = "notes_only"
        elif profile.get("source") != "NO_PROFILE" and (shown := profile_lines(profile)):
            context = _fit([(PROFILE_HEADER, 0), *((line, 0) for line in shown)], context_limit)
            if context and profile["source"] == "OWNER_DECLARED":
                sources = ("owner record",)
    except Exception:
        outcome, context, sources = "error", None, ()
    finally:
        if repo_root is not None and (record_missing_helper or outcome != "no_recover_helper"):
            write_receipt(receipt_dir, outcome, repo_root, time.monotonic() - started, budget_seconds, sources)
    return context
