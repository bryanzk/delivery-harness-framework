"""Worktree notes, owner facts, and per-session reminder state."""
from __future__ import annotations

import fcntl
import hashlib
import json
import re
import shutil
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__:
    from . import state_records
    from .evidence_records import PHASES
# Standalone adapter copies receive these two dependencies from the task CLI.

TEXT_LIMIT = 300
ITEM_LIMIT = 8
FILE_LIMIT = 32 * 1024
WITHHELD = "[withheld: looks like a secret]"
_REFERENCE = r"(?:\$[a-z_]\w*|\$\{[a-z_]\w*\}|\{\{[\w.-]+\}\}|<[\w.-]+>)"
_ASSIGNMENT = (
    r"""(?i)(?<![\w'"])(?:["'])?[a-z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|ACCESS_KEY|PRIVATE_KEY)"""
    r"""[a-z0-9_]*(?:["'])?\s*[:=]\s*"""
    rf"""(?!(?:"{_REFERENCE}"|'{_REFERENCE}'|{_REFERENCE})(?=$|[\s,;}}]))"""
    r"""(?:"[^"\r\n]{8,}"|'[^'\r\n]{8,}'|[^\s"',;]{8,})"""
)
# A connection string with a password in it: scheme://user:password@host. A reference in place of the password passes.
_CONNECTION = rf"""(?i)\b[a-z][a-z0-9+.-]*://[^\s/?#:@]*:(?!{_REFERENCE}@)[^\s/?#@]{{3,}}@"""
# Characters that change the direction of the text a reader sees (Unicode bidirectional controls).
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
SECRET_PATTERNS = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bghp_[A-Za-z0-9]{36}\b",
    r"\bgithub_pat_[A-Za-z0-9_]{22,}\b",
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}={0,2}",
    r"""\b(export|set)\s+[A-Za-z_]*(TOKEN|SECRET|PASSWORD|API_KEY)\s*=\s*["']?[A-Za-z0-9_\-./+]{8,}""",
    r"--password=\S{4,}",
    _ASSIGNMENT,
    _CONNECTION,
]
REASONS = {
    "SECRET_TEXT": "the text looks like a secret (a token, a key, or a credential assignment). Nothing was written. Write it without the value",
    "TEXT_TOO_LONG": "the text is longer than 300 characters. Nothing was written. Make it shorter",
    "EMPTY_TEXT": "the text is empty. Nothing was written",
    "INVALID_PHASE": "the phase is not one of the known phase names. Nothing was written",
    "INVALID_INDEX": "no item has this number. Run 'note show' to see the numbers",
    "FILE_TOO_LARGE": "the record file is over 32 KiB. Nothing was written. Drop an item first",
    "UNREADABLE_RECORD": "the record file cannot be read as a record. Nothing was written. The owner can move the file away",
    "NO_WORKSPACE": "the current directory is not in a workspace",
    "INVALID_TEXT": "the text is not valid Unicode. Nothing was written",
    "STATE_IO_ERROR": "the record file cannot be written",
}


def explain(code: str) -> str:
    return f"{code}: {REASONS[code]}" if code in REASONS else code


_SECRET_CHECKS = tuple(re.compile(pattern) for pattern in SECRET_PATTERNS)
_HEAD = re.compile(r"[0-9a-fA-F]{7,40}")
_SINGLE_KEYS = ("working_phase", "next_safe_task")
_LIST_KEYS = ("blockers", "findings", "facts")


def clean_text(value, *, on_read: bool) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value
    # "Cs" is a lone surrogate: it cannot be written as UTF-8.
    value = "".join(char for char in value
                    if unicodedata.category(char) not in {"Cc", "Cs", "Zl", "Zp"} and char not in _BIDI)
    # Both forms: removing a character can join or split a match.
    if any(pattern.search(text) for pattern in _SECRET_CHECKS for text in (raw, value)):
        if on_read:
            return WITHHELD
        raise ValueError("SECRET_TEXT")
    if not on_read and len(value) > TEXT_LIMIT:
        raise ValueError("TEXT_TOO_LONG")
    return value[:TEXT_LIMIT]


def _valid_head(value) -> str | None:
    return value.lower() if isinstance(value, str) and _HEAD.fullmatch(value) else None


def read_head(workspace_root) -> str | None:
    git_dir = Path(workspace_root) / ".git"
    try:
        if not git_dir.is_dir():
            prefix, _, target = git_dir.read_text(encoding="utf-8").strip().partition(":")
            if prefix != "gitdir" or not target.strip():
                return None
            git_dir = git_dir.parent / target.strip()
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return _valid_head(head)
        ref = head[5:]
        if not ref.startswith("refs/") or any(part in {"", ".", ".."} for part in ref.split("/")):
            return None
        try:
            common = (git_dir / "commondir").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            common = "."
        if not common:
            return None
        common_dir = git_dir / common
        for directory in dict.fromkeys((git_dir, common_dir)):
            try:
                return _valid_head((directory / ref).read_text(encoding="utf-8").strip())
            except FileNotFoundError:
                pass
        found = None
        with (common_dir / "packed-refs").open(encoding="utf-8") as handle:
            for line in handle:
                line = line.rstrip("\n")
                if line.startswith("#") or (line.startswith("^") and _valid_head(line[1:])):
                    continue
                oid, _, name = line.partition(" ")
                if not _valid_head(oid) or not name or any(char.isspace() for char in name):
                    return None
                if name == ref:
                    found = _valid_head(oid)
        return found
    except (OSError, ValueError):
        return None


def note_path(state_root: Path, raw_cwd: str) -> Path | None:
    name = state_records._record_name(raw_cwd)
    return state_root / "thread-state" / name if name else None


def fact_path(state_root: Path, raw_cwd: str) -> Path | None:
    name = state_records._record_name(raw_cwd)
    return state_root / "task-state" / "facts" / name if name else None


def _read_object(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            content = handle.read(FILE_LIMIT + 1)
    except FileNotFoundError:
        return {}
    if len(content) > FILE_LIMIT:
        raise ValueError("FILE_TOO_LARGE")
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("UNREADABLE_RECORD")
    return value


def _read_records(path: Path, *, facts: bool) -> dict:
    source = _read_object(path)
    keys = ("facts",) if facts else (*_SINGLE_KEYS, "blockers", "findings")
    data = {}
    for key in keys:
        if key not in source:
            continue
        value = source[key]
        if key in _SINGLE_KEYS:
            if not isinstance(value, dict):
                raise ValueError("UNREADABLE_RECORD")
        elif not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValueError("UNREADABLE_RECORD")
        data[key] = value
    return data


def _valid_time(value, now: datetime) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return parsed if parsed.tzinfo is not None and parsed <= now + timedelta(minutes=5) else None
    except (ValueError, OverflowError):
        return None


def _clean_record(record: dict, now: datetime) -> dict | None:
    value = clean_text(record.get("value"), on_read=True)
    if value is None:
        return None
    at = _valid_time(record.get("at"), now)
    return {"value": value, "at": at.isoformat() if at else None, "head": _valid_head(record.get("head"))}


def _load(path: Path | None, *, facts: bool, now: datetime | None) -> dict | None:
    if path is None:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        records = _read_records(path, facts=facts)
    except (OSError, ValueError, RecursionError):
        return None
    data = {}
    for key, value in records.items():
        if key in _SINGLE_KEYS:
            item = _clean_record(value, now)
            if item is not None:
                data[key] = item
        else:
            items = [item for record in value if (item := _clean_record(record, now)) is not None][-ITEM_LIMIT:]
            # A list dropped to nothing is no note: the file stays, the key does not (SHI-714).
            if items:
                data[key] = items
    return data


def load_notes(state_root: Path, raw_cwd: str, *, now: datetime | None = None) -> dict | None:
    """Return cleaned notes, {} for no file, or None for an unreadable record."""
    return _load(note_path(state_root, raw_cwd), facts=False, now=now)


def load_facts(state_root: Path, raw_cwd: str, *, now: datetime | None = None) -> dict | None:
    return _load(fact_path(state_root, raw_cwd), facts=True, now=now)


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _audit(state_root: Path, operation: str, key: str, value: str, at: str, *, reason: str | None = None) -> None:
    record = {
        "event": "fact_write" if key == "facts" else "note_write",
        "operation": operation, "key": key, "length": len(value),
        "at": at,
    }
    if reason:
        # A refused value can be a secret. Its digest stays out of the audit file.
        record["reason"] = reason
    else:
        record["sha256"] = hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:12]
    # A note is the agent's record: its audit line stays in the notes directory, so that a
    # session which may write notes needs no write access to the owner's records.
    state_records.append_audit(state_root / ("task-state" if key == "facts" else "thread-state"), record)


def _change(state_root: Path, raw_cwd: str, operation: str, key: str, value, now: datetime | None) -> Path:
    facts = key == "facts"
    workspace = state_records.workspace_key(raw_cwd)
    path = fact_path(state_root, raw_cwd) if facts else note_path(state_root, raw_cwd)
    if path is None or workspace is None:
        raise ValueError("NO_WORKSPACE")
    with _locked(path):
        at = (now or datetime.now(timezone.utc)).isoformat()
        if operation != "drop":
            try:
                cleaned = clean_text(value, on_read=False)
                if not cleaned or not cleaned.strip():
                    raise ValueError("EMPTY_TEXT")
                if key == "working_phase" and cleaned not in PHASES:
                    raise ValueError("INVALID_PHASE")
            except ValueError as error:
                if isinstance(value, str):
                    _audit(state_root, operation, key, value, at, reason=str(error))
                raise
            item = {"value": cleaned, "at": at, "head": read_head(workspace)}
        try:
            data = _read_records(path, facts=facts)
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError("UNREADABLE_RECORD") from error
        if operation == "set":
            data[key] = item
        else:
            items = data.setdefault(key, [])
            if operation == "add":
                items.append(item)
                data[key] = items[-ITEM_LIMIT:]
            else:
                visible = [index for index, record in enumerate(items) if isinstance(record.get("value"), str)]
                visible = visible[-ITEM_LIMIT:]
                if type(value) is not int or not 1 <= value <= len(visible):
                    raise ValueError("INVALID_INDEX")
                cleaned = items.pop(visible[value - 1])["value"]
        if len((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > FILE_LIMIT:
            raise ValueError("FILE_TOO_LARGE")
        state_records.atomic_json(path, data)
        _audit(state_root, operation, key, cleaned, at)
    return workspace


def set_value(state_root: Path, raw_cwd: str, key: str, value, *, now: datetime | None = None) -> Path:
    if key not in _SINGLE_KEYS:
        raise ValueError("INVALID_KEY")
    return _change(state_root, raw_cwd, "set", key, value, now)


def add_item(state_root: Path, raw_cwd: str, key: str, value, *, now: datetime | None = None) -> Path:
    if key not in _LIST_KEYS:
        raise ValueError("INVALID_KEY")
    return _change(state_root, raw_cwd, "add", key, value, now)


def drop_item(state_root: Path, raw_cwd: str, key: str, index: int, *, now: datetime | None = None) -> Path:
    if key not in _LIST_KEYS:
        raise ValueError("INVALID_KEY")
    return _change(state_root, raw_cwd, "drop", key, index, now)


def _latest_note(notes: dict, now: datetime) -> tuple[datetime | None, str | None]:
    latest, head = None, None
    for value in notes.values():
        records = value if isinstance(value, list) else [value]
        for item in records:
            at = _valid_time(item["at"], now)
            if at is not None and (latest is None or at > latest):
                latest, head = at, item["head"]
    return latest, head


def _should_remind(state: dict, now: datetime, first_seen: datetime, latest: datetime | None,
                   note_head: str | None, current_head: str | None) -> bool:
    prompts = state["prompts"]
    last = state["last_reminded_prompt"]
    if prompts < 5 or (last is not None and prompts - last < 10):
        return False
    return (
        latest is None or latest < first_seen
        or (note_head is not None and current_head is not None and not current_head.startswith(note_head)
            and prompts - state["prompts_at_seen_note"] >= 5)
        or now - latest > timedelta(hours=24)
    )


def reminder_due(state_root: Path, raw_cwd: str, session_id: str, prompt: str, *,
                 profile: str, command_path: Path, now: datetime | None = None) -> str | None:
    """Count one user prompt. Return the command spelling to suggest, when due."""
    if not session_id or prompt.lstrip().startswith("<task-notification>"):
        return None
    now = now or datetime.now(timezone.utc)
    path = state_root / "thread-state" / "sessions" / (hashlib.sha256(session_id.encode("utf-8")).hexdigest() + ".json")
    with _locked(path):
        try:
            state = _read_object(path)
        except (OSError, ValueError, RecursionError):
            state = {}
        first_seen = _valid_time(state.get("first_seen_at"), now)
        if first_seen is None or not all(type(state.get(key)) is int and state[key] >= 0
                                         for key in ("prompts", "prompts_at_seen_note")):
            first_seen = now
            state = {"first_seen_at": now.isoformat(), "prompts": 0, "last_reminded_prompt": None,
                     "seen_note_at": None, "prompts_at_seen_note": 0}
        if type(state.get("last_reminded_prompt")) is not int:
            state["last_reminded_prompt"] = None
        latest, note_head = _latest_note(load_notes(state_root, raw_cwd, now=now) or {}, now)
        seen_at = latest.isoformat() if latest is not None else None
        if seen_at != state.get("seen_note_at"):
            state["seen_note_at"] = seen_at
            state["prompts_at_seen_note"] = state["prompts"]
        state["prompts"] += 1
        workspace = state_records.workspace_key(raw_cwd)
        current_head = read_head(workspace) if workspace is not None else None
        command = None
        if command_path.is_file() and _should_remind(state, now, first_seen, latest, note_head, current_head):
            if shutil.which(command_path.name):
                command = command_path.name
            elif profile in {"light", "standard"}:
                command = str(command_path.absolute())
        if command is not None:
            state["last_reminded_prompt"] = state["prompts"]
        state_records.atomic_json(path, state)
    return command
