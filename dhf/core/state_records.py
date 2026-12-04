#!/usr/bin/env python3
"""Host-neutral records of the owner's declarations for a workspace.

Three kinds of record: the governance profile, the phase declaration, and the
use of a group grant. Each function takes the directory that holds the
records; a host adapter decides where that directory is and how the owner
reaches these functions. This file names no host.

An adapter runs this file from a verbatim copy next to its hooks
(`scripts/build_guard_bundle.py`). Standard library only; Python 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PROFILES = ("light", "standard", "governed")
DECLARABLE_PHASES = {
    "planning": "planning",
    "plan": "planning",
    "development": "development",
    "implementation": "development",
    "review": "review",
    "validation": "validation",
    "handoff": "handoff",
    "report-only": "review",
}
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    flags=re.IGNORECASE,
)
# A write or a delete in the governed profile needs one of these phases.
WRITE_PHASES = frozenset({"development"})
DEFAULT_TTL = timedelta(hours=8)
MAX_TTL = timedelta(hours=24)
TTL_PATTERN = re.compile(r"^(\d+)([hms])$")
REASON_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
GROUP_GRANT_PATTERN = re.compile(
    r"^\s*(?:成组授权|group-grant)\s*[:：]\s*(.+?)\s*$",
    flags=re.IGNORECASE,
)
GROUP_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
GROUP_GRANT_NONE = {"none", "无"}


# --- workspace ---------------------------------------------------------------

def git_root_from_cwd(raw_cwd: Any) -> Path | None:
    if not isinstance(raw_cwd, str) or not raw_cwd.strip():
        return None
    try:
        cwd = Path(raw_cwd).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None
    for candidate in (cwd, *cwd.parents):
        marker = candidate / ".git"
        try:
            if marker.exists() or marker.is_symlink():
                return candidate
        except OSError:
            return None
    return None


def canonical_cwd(raw_cwd: Any) -> Path | None:
    if not isinstance(raw_cwd, str) or not raw_cwd.strip():
        return None
    try:
        return Path(raw_cwd).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def workspace_key(raw_cwd: Any) -> Path | None:
    """The repository root of a directory, or the directory itself outside a repository."""
    return git_root_from_cwd(raw_cwd) or canonical_cwd(raw_cwd)


def _record_name(raw_cwd: Any) -> str | None:
    key = workspace_key(raw_cwd)
    if key is None:
        return None
    return hashlib.sha256(str(key).encode("utf-8")).hexdigest() + ".json"


def declaration_path(state_dir: Path, raw_cwd: Any) -> Path | None:
    name = _record_name(raw_cwd)
    return None if name is None else Path(state_dir) / name


def profile_path(state_dir: Path, raw_cwd: Any) -> Path | None:
    name = _record_name(raw_cwd)
    return None if name is None else Path(state_dir) / "profiles" / name


# --- reading -----------------------------------------------------------------

# A profile record is a few hundred bytes. A larger file is not one.
PROFILE_READ_LIMIT = 65536
EXPIRING_SOON_SECONDS = 3600


def _record_time(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed
        except ValueError:
            pass
    return None


def profile_status(state_dir: Path, raw_cwd: Any, *, now: datetime | None = None) -> dict[str, Any]:
    """The governance profile of this workspace, with where it comes from and when it ends.

    Keys: `profile`, `source`, `expires_at`, `created_at` (both aware datetimes
    or None), and `remaining_seconds` (an int or None). `source` is NO_WORKSPACE,
    NO_PROFILE, OWNER_DECLARED, PROFILE_EXPIRED, or PROFILE_INVALID.
    No declaration, or an expired one, is `light`. An expired one adds
    `expired_profile`: the profile that the record declared. A declaration that cannot be
    read is `governed`: a damaged record must not lower the profile.
    Read-only. `now` is for tests.
    """
    def status(profile: str, source: str, expires: datetime | None = None, remaining: int | None = None,
               created: datetime | None = None) -> dict[str, Any]:
        return {"profile": profile, "source": source, "expires_at": expires,
                "remaining_seconds": remaining, "created_at": created}

    path = profile_path(state_dir, raw_cwd)
    if path is None:
        return status("light", "NO_WORKSPACE")
    if not path.is_file():
        return status("light", "NO_PROFILE")
    try:
        with open(path, "rb") as handle:
            raw = handle.read(PROFILE_READ_LIMIT + 1)
        if len(raw) > PROFILE_READ_LIMIT:
            return status("governed", "PROFILE_INVALID")
        record = json.loads(raw.decode("utf-8"))
        expires = datetime.fromisoformat(str(record["expires_at"]).replace("Z", "+00:00"))
        profile = record["profile"]
        if expires.tzinfo is None or profile not in PROFILES:
            return status("governed", "PROFILE_INVALID")
        current = now if now is not None else datetime.now(timezone.utc)
        if current >= expires:
            return {**status("light", "PROFILE_EXPIRED", expires, created=_record_time(record.get("created_at"))),
                    "expired_profile": profile}
        return status(profile, "OWNER_DECLARED", expires, int((expires - current).total_seconds()),
                      _record_time(record.get("created_at")))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return status("governed", "PROFILE_INVALID")


def resolve_profile(state_dir: Path, raw_cwd: Any) -> tuple[str, str]:
    """Return the governance profile the owner declared for this workspace, and the source of that answer."""
    status = profile_status(state_dir, raw_cwd)
    return status["profile"], status["source"]


def profile_expiry_text(status: Any) -> str | None:
    """`<local time with offset>`, with a note when less than an hour is left; None when there is no end time."""
    if not isinstance(status, dict) or not isinstance(status.get("expires_at"), datetime):
        return None
    stamp = status["expires_at"].astimezone().replace(microsecond=0).isoformat()
    remaining = status.get("remaining_seconds")
    soon = status.get("source") == "OWNER_DECLARED" and isinstance(remaining, int) and remaining < EXPIRING_SOON_SECONDS
    return stamp + (", less than 1 hour left" if soon else "")


def phase_status(state_dir: Path, raw_cwd: Any, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read the terminal declaration using the same validity rules as the Guard."""
    def status(phase, source, created=None, expires=None):
        return {"phase": phase, "source": source, "created_at": created, "expires_at": expires}

    try:
        path = declaration_path(state_dir, raw_cwd)
        if path is None:
            return status(None, "NO_WORKSPACE")
        if not path.is_file():
            return status(None, "NO_DECLARATION")
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return status(None, "DECLARATION_INVALID")
        expires = _record_time(record.get("expires_at"))
        if expires is None:
            return status(None, "DECLARATION_INVALID")
        created = _record_time(record.get("created_at"))
        if datetime.now(timezone.utc) >= expires:
            return status(None, "DECLARATION_EXPIRED", created, expires)
        phase = record.get("phase")
        phases = DECLARABLE_PHASES.values() if policy is None else policy.get("phases")
        if not isinstance(phase, str) or (policy is not None and not isinstance(phases, dict)) or phase not in phases:
            return status(None, "DECLARATION_INVALID")
        return status(phase, "SELF_DECLARED", created, expires)
    except (OSError, ValueError, TypeError, RecursionError):
        return status(None, "DECLARATION_INVALID")


def resolve_self_declared(state_dir: Path, raw_cwd: Any, policy: dict[str, Any]) -> tuple[str | None, str]:
    status = phase_status(state_dir, raw_cwd, policy)
    return status["phase"], status["source"]


def declared_phase(state_dir: Path, raw_cwd: Any) -> tuple[str | None, str]:
    """The phase that the owner declared for a host with no phase policy file."""
    status = phase_status(state_dir, raw_cwd)
    return status["phase"], status["source"]


def phase_permits_write(phase: Any) -> bool:
    return isinstance(phase, str) and phase in WRITE_PHASES


def target_workspaces(state_dir: Path, raw_cwd: Any, names: Any, read_phase: Any, permits: Any) -> dict[str, Any]:
    """What the Guard core needs to judge a write in the workspace of its target (decide(), `workspaces`).

    `names` are the file names in the profile directory. `read_phase(workspace)`
    gives only the phase that the owner declared for that workspace in a
    terminal; `permits(phase)` says whether the host lets that phase write.
    The adapter loads this module only while some profile record exists.
    """
    home = workspace_key(raw_cwd)

    def has_record(directory: str) -> bool:
        path = profile_path(state_dir, directory)
        return path is not None and path.name in names

    def lookup(workspace: str) -> dict[str, Any] | None:
        if resolve_profile(state_dir, workspace)[0] != "governed":
            return None
        phase = read_phase(workspace)
        return {"phase": phase, "write_authorized": bool(permits(phase))}

    return {"home": str(home) if home is not None else None, "has_record": has_record, "lookup": lookup}


def declaration_status(state_dir: Path, raw_cwd: Any) -> tuple[Any, str]:
    """The phase of the declaration record as a status report shows it, with no policy at hand."""
    path = declaration_path(state_dir, raw_cwd)
    if path is None or not path.is_file():
        return None, "NO_DECLARATION"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        expires = datetime.fromisoformat(str(record["expires_at"]).replace("Z", "+00:00"))
        if datetime.now(timezone.utc) < expires:
            return record.get("phase"), f"SELF_DECLARED until {record['expires_at']}"
        return None, "DECLARATION_EXPIRED"
    except (OSError, ValueError, TypeError, KeyError):
        return None, "DECLARATION_INVALID"


# --- writing -----------------------------------------------------------------

def parse_ttl(raw: str) -> timedelta | None:
    match = TTL_PATTERN.fullmatch(raw)
    if match is None:
        return None
    amount = int(match.group(1))
    ttl = timedelta(**{{"h": "hours", "m": "minutes", "s": "seconds"}[match.group(2)]: amount})
    return ttl if amount > 0 and ttl <= MAX_TTL else None


def valid_reason(raw: str) -> bool:
    return REASON_PATTERN.fullmatch(raw) is not None


def atomic_json(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def append_audit(state_dir: Path, record: dict) -> None:
    directory = Path(state_dir)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    audit = directory / "audit.jsonl"
    with audit.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(audit, 0o600)


def write_declaration(state_dir: Path, cwd: str, alias: str, reason: str, ttl_raw: str, session_id: str | None) -> tuple[dict | None, str]:
    """Write the phase declaration of the workspace of `cwd` and audit it.

    Returns the record, or None and one of INVALID_ARGUMENT, INVALID_SESSION_ID,
    NO_WORKSPACE. Nothing is written in those three cases.
    """
    alias = alias.lower()
    phase = DECLARABLE_PHASES.get(alias)
    ttl = parse_ttl(ttl_raw)
    if phase is None or ttl is None or not valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    if session_id is not None and UUID_PATTERN.fullmatch(session_id) is None:
        return None, "INVALID_SESSION_ID"
    workspace = workspace_key(cwd)
    path = declaration_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    now = datetime.now(timezone.utc)
    record = {
        "schema_version": 1,
        "phase": phase,
        "declared_alias": alias,
        "reason": reason,
        "workspace": str(workspace),
        "created_at": now.isoformat(),
        "expires_at": (now + ttl).isoformat(),
        "ttl_seconds": int(ttl.total_seconds()),
        "session_id": session_id,
        "declared_from_cwd": cwd,
    }
    atomic_json(path, record)
    append_audit(state_dir, {"event": "declare", **record})
    return record, "DECLARED"


def revoke_declaration(state_dir: Path, cwd: str, reason: str) -> tuple[dict | None, str]:
    """Remove the phase declaration of the workspace of `cwd` and audit it."""
    if not valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    workspace = workspace_key(cwd)
    path = declaration_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    existed = path.exists()
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    record = {
        "event": "revoke",
        "schema_version": 1,
        "reason": reason,
        "workspace": str(workspace),
        "revoked_at": datetime.now(timezone.utc).isoformat(),
        "declaration_existed": existed,
    }
    append_audit(state_dir, record)
    return record, "REVOKED"


def write_profile(state_dir: Path, cwd: str, name: str, reason: str, ttl_raw: str) -> tuple[dict | None, str]:
    """Write the profile declaration of the workspace of `cwd` and audit it.

    `light` is the default, so declaring it removes the record.
    """
    name = name.lower()
    ttl = parse_ttl(ttl_raw)
    if name not in PROFILES or ttl is None or not valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    workspace = workspace_key(cwd)
    path = profile_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    now = datetime.now(timezone.utc)
    if name == "light":
        existed = path.exists()
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        record = {"event": "profile", "schema_version": 1, "profile": "light", "reason": reason,
                  "workspace": str(workspace), "created_at": now.isoformat(), "declaration_existed": existed}
        append_audit(state_dir, record)
        return record, "PROFILE_REMOVED"
    record = {
        "schema_version": 1,
        "profile": name,
        "reason": reason,
        "workspace": str(workspace),
        "created_at": now.isoformat(),
        "expires_at": (now + ttl).isoformat(),
        "ttl_seconds": int(ttl.total_seconds()),
        "declared_from_cwd": cwd,
    }
    atomic_json(path, record)
    append_audit(state_dir, {"event": "profile", **record})
    return record, "PROFILE_DECLARED"


# --- group grants ------------------------------------------------------------

def groups_from_owner_texts(texts: list[str]) -> tuple[set[str], str]:
    """The groups that the owner's messages grant. The adapter supplies the messages.

    The last grant line wins; `none` withdraws every grant. A line with a name
    that is not a group name is ignored.
    """
    granted: set[str] | None = None
    for text in texts:
        for line in text.splitlines():
            match = GROUP_GRANT_PATTERN.fullmatch(line)
            if match is None:
                continue
            names = {name.strip().lower() for name in re.split(r"[,，\s]+", match.group(1)) if name.strip()}
            if names & GROUP_GRANT_NONE:
                granted = set()
            elif names and all(GROUP_NAME_PATTERN.fullmatch(name) for name in names):
                granted = names
    if granted is None:
        return set(), "NO_GROUP_GRANT"
    return granted, "GROUP_GRANTED" if granted else "GROUP_GRANT_WITHDRAWN"


def group_grant_requirement(registry: dict, action_id: str, profile: str) -> tuple[str, str]:
    """What an action needs before a group grant can cover it.

    Returns ("unknown", ""), ("not_required", ""), ("refused", reason), or
    ("needs_grant", ""). The rule: only a Level 1 action that the register marks
    groupable can be covered, and never in the governed profile.
    """
    actions = {item.get("id"): item for item in registry.get("actions", []) if isinstance(item, dict)}
    action = actions.get(action_id)
    if action is None:
        return "unknown", ", ".join(sorted(actions))
    if action.get("level") == 0:
        return "not_required", ""
    if action.get("level") != 1:
        return "refused", "LEVEL_2_NEVER_GROUPED"
    if action.get("groupable") is not True:
        return "refused", "ACTION_NOT_GROUPABLE"
    if profile == "governed":
        return "refused", "GOVERNED_FORBIDS_GROUP_GRANT"
    return "needs_grant", ""


def covering_groups(registry: dict, action_id: str, granted: set[str]) -> list[str]:
    return sorted(name for name, group in registry.get("groups", {}).items()
                  if name in granted and action_id in group.get("actions", []))


def record_group_grant_use(state_dir: Path, cwd: str, action_id: str, group: str, session_id: str, profile: str) -> dict:
    record = {
        "event": "group_grant_use",
        "schema_version": 1,
        "action": action_id,
        "group": group,
        "session_id": session_id,
        "workspace": str(workspace_key(cwd)),
        "profile": profile,
        "used_at": datetime.now(timezone.utc).isoformat(),
    }
    append_audit(state_dir, record)
    return record


# --- grant records -----------------------------------------------------------
# For a host whose session messages cannot carry a grant: the owner's command
# writes a record, and a check consumes it.

GRANT_LOCK_SECONDS = 2.0
GRANT_TARGET_LIMIT = 16


def grants_path(state_dir: Path, raw_cwd: Any) -> Path | None:
    name = _record_name(raw_cwd)
    return None if name is None else Path(state_dir) / "grants" / name


class _GrantLock:
    """One writer or one check at a time for the grant records of a state directory."""

    def __init__(self, state_dir: Path):
        self.directory = Path(state_dir) / "grants"
        self.handle = None

    def __enter__(self) -> bool:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.handle = (self.directory / ".lock").open("a")
        try:
            import fcntl
        except ImportError:
            return True
        deadline = time.monotonic() + GRANT_LOCK_SECONDS
        while True:
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except OSError:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.005)

    def __exit__(self, *_exc) -> None:
        if self.handle is not None:
            self.handle.close()


def _read_grants(path: Path) -> tuple[dict | None, str]:
    """The grants of one workspace: ({group: record}, "") or (None, "GRANT_INVALID")."""
    if not path.is_file():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "GRANT_INVALID"
    grants = data.get("grants") if isinstance(data, dict) else None
    if not isinstance(grants, dict) or any(not isinstance(record, dict) for record in grants.values()):
        return None, "GRANT_INVALID"
    return grants, ""


def _write_grants(path: Path, workspace: Path, grants: dict) -> None:
    atomic_json(path, {"schema_version": 1, "workspace": str(workspace), "grants": grants})


def _grant_state(group: str, record: dict, now: datetime) -> str:
    """"" for a record that is in effect, else GRANT_INVALID or GRANT_EXPIRED.

    Every field that a use or its caller reads is checked here, so a damaged
    record is refused before anything is spent or audited.
    """
    try:
        if record["group"] != group:
            return "GRANT_INVALID"
        expires = datetime.fromisoformat(str(record["expires_at"]).replace("Z", "+00:00"))
        targets = record["targets"]
        if expires.tzinfo is None or not isinstance(targets, list) or not targets or any(not isinstance(item, str) or not item for item in targets):
            return "GRANT_INVALID"
        if not isinstance(record.get("once"), bool) or not isinstance(record.get("audit_id"), str):
            return "GRANT_INVALID"
        # Every field that a use reads must be there: a record with a field missing is damaged.
        if record["session_id"] is not None and not isinstance(record["session_id"], str):
            return "GRANT_INVALID"
        if not isinstance(record["workspace"], str):
            return "GRANT_INVALID"
    except (KeyError, ValueError, TypeError):
        return "GRANT_INVALID"
    return "GRANT_EXPIRED" if now >= expires else ""


def _target_covered(target: str, targets: list) -> bool:
    """A target is covered when it is one of the granted targets, or a path inside a granted path."""
    for granted in targets:
        if target == granted:
            return True
        if os.path.isabs(target) and os.path.isabs(granted):
            real_target, real_granted = os.path.realpath(target), os.path.realpath(granted)
            if real_target == real_granted or real_target.startswith(real_granted.rstrip(os.sep) + os.sep):
                return True
    return False


def write_grant(state_dir: Path, cwd: str, group: str, reason: str, ttl_raw: str, once: bool,
                session_id: str | None, targets: list | None) -> tuple[dict | None, str]:
    """Write the owner's grant of an action group for the workspace of `cwd` and audit it.

    The targets default to the workspace. Returns the record, or None and one of
    INVALID_ARGUMENT, INVALID_SESSION_ID, NO_WORKSPACE, GRANT_BUSY. Nothing is
    written in those cases.
    """
    group = group.lower()
    ttl = parse_ttl(ttl_raw)
    if GROUP_NAME_PATTERN.fullmatch(group) is None or ttl is None or not valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    if session_id is not None and UUID_PATTERN.fullmatch(session_id) is None:
        return None, "INVALID_SESSION_ID"
    workspace = workspace_key(cwd)
    path = grants_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    targets = list(targets) if targets else [str(workspace)]
    if len(targets) > GRANT_TARGET_LIMIT or any(not isinstance(item, str) or not item.strip() or "\n" in item for item in targets):
        return None, "INVALID_ARGUMENT"
    now = datetime.now(timezone.utc)
    record = {
        "schema_version": 1,
        "group": group,
        "targets": targets,
        "once": bool(once),
        "reason": reason,
        "workspace": str(workspace),
        "session_id": session_id,
        "created_at": now.isoformat(),
        "expires_at": (now + ttl).isoformat(),
        "ttl_seconds": int(ttl.total_seconds()),
        "audit_id": uuid.uuid4().hex,
    }
    with _GrantLock(state_dir) as locked:
        if not locked:
            return None, "GRANT_BUSY"
        grants, _ = _read_grants(path)
        # A file that cannot be read holds no grant that a check accepts: the owner's new grant replaces it.
        grants = grants if grants is not None else {}
        grants[group] = record
        _write_grants(path, workspace, grants)
        append_audit(state_dir, {"event": "grant", **record})
    return record, "GRANTED"


def revoke_grant(state_dir: Path, cwd: str, group: str, reason: str) -> tuple[dict | None, str]:
    """Remove the grant of a group for the workspace of `cwd` and audit it. `all` removes every grant."""
    group = group.lower()
    if (group != "all" and GROUP_NAME_PATTERN.fullmatch(group) is None) or not valid_reason(reason):
        return None, "INVALID_ARGUMENT"
    workspace = workspace_key(cwd)
    path = grants_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    with _GrantLock(state_dir) as locked:
        if not locked:
            return None, "GRANT_BUSY"
        grants, _ = _read_grants(path)
        grants = grants if grants is not None else {}
        removed = sorted(grants) if group == "all" else [name for name in (group,) if name in grants]
        for name in removed:
            del grants[name]
        if path.exists():
            _write_grants(path, workspace, grants)
        record = {
            "event": "revoke_grant",
            "schema_version": 1,
            "group": group,
            "removed": removed,
            "reason": reason,
            "workspace": str(workspace),
            "revoked_at": datetime.now(timezone.utc).isoformat(),
        }
        append_audit(state_dir, record)
    return record, "GRANT_REVOKED"


def use_grant(state_dir: Path, cwd: str, registry: dict, action_id: str, target: str | None,
              session_id: str | None, profile: str) -> tuple[dict | None, str]:
    """Does a grant record of the owner cover this action on this target? A use is audited.

    Returns (record, "GRANTED"), ({}, "NOT_REQUIRED") for a Level 0 action, or
    (None, reason). A grant marked `once` is removed by the use that it covers,
    inside the lock, so a second use and a replay are refused. This reads the
    grant records only: an evidence record is not a grant. A refused check of a
    known action is audited too (`group_grant_refused`), and spends nothing.
    """
    need, detail = group_grant_requirement(registry, action_id, profile)
    if need == "unknown":
        return None, "UNKNOWN_ACTION"
    if need == "not_required":
        return {}, "NOT_REQUIRED"
    workspace = workspace_key(cwd)
    path = grants_path(state_dir, cwd)
    if workspace is None or path is None:
        return None, "NO_WORKSPACE"
    target = target if isinstance(target, str) and target else str(workspace)

    def refused(reason: str) -> tuple[None, str]:
        append_audit(state_dir, {
            "event": "group_grant_refused",
            "schema_version": 1,
            "action": action_id,
            "reason": reason,
            "target": target,
            "session_id": session_id if isinstance(session_id, str) else None,
            "workspace": str(workspace),
            "profile": profile,
            "refused_at": datetime.now(timezone.utc).isoformat(),
        })
        return None, reason

    if need == "refused":
        return refused(detail)
    with _GrantLock(state_dir) as locked:
        if not locked:
            return None, "GRANT_BUSY"
        grants, problem = _read_grants(path)
        if grants is None:
            return refused(problem)
        if not grants:
            return refused("NO_GRANT")
        covering = covering_groups(registry, action_id, set(grants))
        if not covering:
            return refused("GROUP_DOES_NOT_COVER_ACTION")
        now = datetime.now(timezone.utc)
        refusal = "NO_GRANT"
        for group in covering:
            record = grants[group]
            state = _grant_state(group, record, now)
            if state:
                refusal = state
                continue
            if record.get("workspace") != str(workspace):
                refusal = "GRANT_INVALID"
                continue
            if record["session_id"] is not None and record["session_id"] != session_id:
                refusal = "SESSION_NOT_COVERED"
                continue
            if not _target_covered(target, record["targets"]):
                refusal = "TARGET_NOT_COVERED"
                continue
            if record["once"]:
                del grants[group]
                _write_grants(path, workspace, grants)
            append_audit(state_dir, {
                "event": "group_grant_use",
                "schema_version": 1,
                "action": action_id,
                "group": group,
                "target": target,
                "once": record["once"],
                "grant_audit_id": record["audit_id"],
                "session_id": session_id,
                "workspace": str(workspace),
                "profile": profile,
                "used_at": now.isoformat(),
            })
            return record, "GRANTED"
        return refused(refusal)
