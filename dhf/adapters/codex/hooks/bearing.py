#!/usr/bin/env python3
"""Host-neutral session bearing: what a new session gets from persistent state.

The workspace owns a recovery helper, `scripts/harness_recover.py`. This file
calls it inside a time budget, turns its answer into the four items of the
specification (phase, confirmed facts, blockers, next safe task), and keeps a
receipt of every run. A host adapter decides when this runs, where the receipt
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
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_BUDGET_SECONDS = 0.18
RECEIPT_NAME = "bearing-receipt.json"
RECEIPT_LOCK_SECONDS = 0.05
# Tried in order. A repository whose recovery helper does not know a flag
# answers "unrecognized arguments", and only that answer moves to the next one.
RECOVER_FLAG_CHAIN = (("--bearing", "--json"), ("--boundary", "--json"), ("--json",))
# The four items of the specification, then two facts that the helper reports
# on its own keys. An item that the helper does not give is "unknown".
ITEMS = ("phase", "next_safe_task", "boundary_verdict", "dirty_status", "confirmed_facts", "blockers")
HEADER = "Harness session bearing (recovered repo state):"
# The header of a text that holds the profile line only: nothing was recovered.
PROFILE_HEADER = "DHF profile (owner record):"


def find_repo_root(cwd_value: Any) -> Path | None:
    if not isinstance(cwd_value, str) or not cwd_value.strip():
        return None
    cwd = Path(cwd_value).expanduser().resolve(strict=False)
    if not cwd.is_dir():
        return None
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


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
        result = run_recover([*base, *flags], deadline)
        if result is None:
            return None, "timeout"
        if result.returncode == 0:
            break
        last = index == len(RECOVER_FLAG_CHAIN) - 1
        if last or f"unrecognized arguments: {flags[0]}" not in result.stderr:
            return None, "recover_failed"
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None, "recover_output_invalid"
    if not isinstance(payload, dict):
        return None, "recover_output_invalid"
    return payload, "delivered"


def one_line(value: Any, limit: int | None = None) -> str:
    if isinstance(value, (list, tuple)):
        value = "; ".join(one_line(item) for item in value) if value else "none"
    text = str(value) if value is not None else "unknown"
    text = " ".join(text.splitlines()).strip() or "unknown"
    return text if limit is None or len(text) <= limit else text[:limit]


def bearing_items(payload: dict[str, Any], value_limit: int | None = None) -> dict[str, str]:
    """The items of the bearing, each on one line. A missing item is "unknown".

    Only the keys of ITEMS are read. Every other key of the payload is dropped.
    """
    return {key: one_line(payload.get(key, "unknown"), value_limit) for key in ITEMS}


def render_context(payload: dict[str, Any], value_limit: int | None = None) -> str:
    lines = [HEADER]
    lines.extend(f"- {key}={value}" for key, value in bearing_items(payload, value_limit).items())
    return "\n".join(lines)


def write_receipt(target_dir: Path, outcome: str, repo_root: Path | None, elapsed: float, budget_seconds: float = DEFAULT_BUDGET_SECONDS) -> None:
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
            _update_receipt(target_dir, target, outcome, repo_root, elapsed, budget_seconds)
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


def _update_receipt(target_dir: Path, target: Path, outcome: str, repo_root: Path | None, elapsed: float, budget_seconds: float) -> None:
    try:
        receipt = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(receipt, dict):
            receipt = {}
    except (OSError, json.JSONDecodeError):
        receipt = {}
    now = datetime.now().astimezone().replace(microsecond=0).isoformat()
    delivered = outcome == "delivered"
    counts = receipt.get("outcomes") if isinstance(receipt.get("outcomes"), dict) else {}
    counts[outcome] = int(counts.get(outcome, 0) or 0) + 1
    receipt.update(
        {
            "schema_version": 1,
            "budget_seconds": budget_seconds,
            "last_run_at": now,
            "last_outcome": outcome,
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
    expires = status.get("expires_at")
    stamp = expires.astimezone().replace(microsecond=0).isoformat() if isinstance(expires, datetime) else None
    if source == "OWNER_DECLARED" and profile in ("light", "standard", "governed") and stamp:
        remaining = status.get("remaining_seconds")
        soon = isinstance(remaining, int) and remaining < 3600
        return f"- profile={profile} (owner record, expires {stamp}{', less than 1 hour left' if soon else ''})"
    if source == "NO_PROFILE":
        return "- profile=light (no owner record)"
    if source == "PROFILE_EXPIRED":
        return f"- profile=light (owner record expired{' ' + stamp if stamp else ''})"
    if source == "PROFILE_INVALID":
        return "- profile=governed (owner record cannot be read; the strictest profile applies)"
    return None


def _profile_line(profile_loader: Any) -> tuple[str | None, bool]:
    """The profile line and whether the workspace has a profile record. Never raises."""
    if profile_loader is None:
        return None, False
    try:
        status = profile_loader()
        line = format_profile_line(status)
        return line, line is not None and status.get("source") != "NO_PROFILE"
    except Exception:
        return None, False


def run(
    cwd_value: Any,
    receipt_dir: Path,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    value_limit: int | None = None,
    record_missing_helper: bool = False,
    profile_loader: Any = None,
) -> str | None:
    """Return the bearing text for the workspace of `cwd_value`, or None.

    Never raises. A directory outside any repository is the ordinary case and
    leaves no trace. A repository without the recovery helper is not governed:
    no trace either, unless the adapter sets `record_missing_helper`. Every
    other run updates the receipt. `value_limit` cuts each item to that length.

    `profile_loader` is a callable without arguments that the adapter gives:
    it returns the `profile_status` of the workspace, read with the same
    workspace input as the Guard of that host. It runs after the recovery, so
    it takes no time from the budget of the helper, and it is not part of the
    receipt. Its line follows the recovered items. When nothing was recovered,
    the line is given alone, under its own header, and only when the workspace
    has a profile record: a workspace without one gets no text.
    """
    started = time.monotonic()
    deadline = started + budget_seconds
    repo_root: Path | None = None
    outcome = "error"
    context: str | None = None
    try:
        repo_root = find_repo_root(cwd_value)
        if repo_root is not None:
            recovered, outcome = recover_bearing(repo_root, deadline)
            if recovered is not None:
                context = render_context(recovered, value_limit)
    except Exception:
        outcome = "error"
        context = None
    finally:
        if repo_root is not None and (record_missing_helper or outcome != "no_recover_helper"):
            write_receipt(receipt_dir, outcome, repo_root, time.monotonic() - started, budget_seconds)
    line, has_record = _profile_line(profile_loader)
    if line is None:
        return context
    if context is None:
        return f"{PROFILE_HEADER}\n{line}" if has_record else None
    return f"{context}\n{line}"
