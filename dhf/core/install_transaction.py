#!/usr/bin/env python3
"""A release of control files as one transaction. Host-neutral.

An adapter gives a list of targets. This module does the parts that are the
same for every host:

- the digest of the source files must be the value that the owner approved;
- one transaction at a time (a lock);
- every target is backed up before the first write;
- a failure restores every target in the reverse order;
- after the last write every target is read back;
- a release record holds the transaction id and the hash of each target before
  and after.

It writes the targets, and files in the record directory. It writes no other
place: a target that is a symbolic link, or that is there and is not a regular
file, is refused before the first write. Standard library only; Python 3.9.

A target is a dict:

    path       the file to write
    root       optional: the directory that the target belongs to; no directory
               between it and the file may be a symbolic link
    data       its content (bytes)
    mode       its permission bits
    keep       True: a file that is there is the owner's, and is not replaced
    immutable  True: set the user immutable flag after the release, where the
               system has one (macOS)
    verify     optional callable(path) -> "" or a problem; replaces the hash
               comparison of the read-back (for a file that is merged)
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

COMMITTED = "committed"
UNCHANGED = "unchanged"
DIGEST_MISMATCH = "digest_mismatch"
BUSY = "busy"
RESTORED = "restored"
RESTORE_FAILED = "restore_failed"
UNSAFE_TARGET = "unsafe_target"

IMMUTABLE_FLAG = getattr(stat, "UF_IMMUTABLE", 0)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sources_digest(root: Path, relative_paths) -> str:
    """One value for a set of source files: the sha256 of their release manifest lines.

    A line is "<sha256>  <path>" and the lines are sorted by path, as in the
    release manifest. The owner takes the same value from the manifest of the
    release (`manifest_digest`), so a changed source file gives another value.
    """
    lines = [f"{sha256_bytes((Path(root) / path).read_bytes())}  {path}\n" for path in sorted(set(relative_paths))]
    return sha256_bytes("".join(lines).encode("utf-8"))


def manifest_digest(manifest_text: str, relative_paths) -> str:
    """The same value as `sources_digest`, from the text of a release manifest. Raises ValueError for a path that it does not name."""
    known = {}
    for line in manifest_text.splitlines():
        digest, separator, path = line.partition("  ")
        if separator and len(digest) == 64:
            known[path] = digest
    missing = [path for path in sorted(set(relative_paths)) if path not in known]
    if missing:
        raise ValueError("the manifest does not name: " + ", ".join(missing))
    return sha256_bytes("".join(f"{known[path]}  {path}\n" for path in sorted(set(relative_paths))).encode("utf-8"))


def immutable_supported() -> bool:
    return sys.platform == "darwin" and bool(IMMUTABLE_FLAG) and hasattr(os, "chflags")


def is_immutable(path: Path) -> bool:
    try:
        return immutable_supported() and bool(os.lstat(path).st_flags & IMMUTABLE_FLAG)
    except OSError:
        return False


def set_immutable(path: Path, value: bool) -> None:
    if not immutable_supported():
        return
    flags = os.lstat(path).st_flags
    wanted = (flags | IMMUTABLE_FLAG) if value else (flags & ~IMMUTABLE_FLAG)
    if wanted != flags:
        os.chflags(path, wanted)


def write_file(path: Path, data: bytes, mode: int) -> None:
    """Write one target. A separate function, so a test can make one write fail."""
    path.write_bytes(data)
    path.chmod(mode)


def unsafe_reason(path: Path, root: Path | None = None) -> str:
    """Why a release must not write this path, or "".

    A write through a symbolic link changes a file that is not in the list, and
    a restore cannot put a directory or a link back. With `root`, a directory
    below it on the way to the file must not be a link either.
    """
    if path.is_symlink():
        return "is a symbolic link"
    if root is not None:
        for parent in path.parents:
            if parent == root or root not in parent.parents:
                break
            if parent.is_symlink():
                return f"is below a symbolic link ({parent})"
    if path.exists() and not path.is_file():
        return "is there and is not a regular file"
    if path.is_file() and not os.access(path, os.R_OK):
        return "cannot be read, so it cannot be backed up"
    return ""


def target_unsafe(target: dict) -> str:
    root = target.get("root")
    return unsafe_reason(Path(target["path"]), Path(root) if root is not None else None)


def snapshot(path: Path) -> dict:
    """What is at a target now: content, mode, and immutable flag."""
    if not path.is_file():
        return {"exists": False, "data": None, "mode": None, "sha256": None, "immutable": False}
    data = path.read_bytes()
    return {"exists": True, "data": data, "mode": stat.S_IMODE(path.stat().st_mode), "sha256": sha256_bytes(data), "immutable": is_immutable(path)}


def target_state(target: dict, before: dict | None = None) -> str:
    """missing, stale, current, owner_edited (a kept file that differs from the source), or unsafe."""
    if before is None and target_unsafe(target):
        return "unsafe"
    before = before or snapshot(Path(target["path"]))
    if not before["exists"]:
        return "missing"
    if before["data"] != target["data"]:
        return "owner_edited" if target.get("keep") else "stale"
    return "current" if before["mode"] == target["mode"] else "stale"


def _needs_flag(target: dict, before: dict) -> bool:
    return bool(target.get("immutable")) and immutable_supported() and not before["immutable"]


class _Lock:
    def __init__(self, record_dir: Path):
        self.path = Path(record_dir) / ".lock"
        self.handle = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.handle = self.path.open("a")
        try:
            import fcntl
        except ImportError:
            return True
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            self.handle = None
            return False
        return True

    def release(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None


def _read_back(target: dict) -> str:
    path = Path(target["path"])
    if not path.is_file():
        return "missing after the write"
    verify = target.get("verify")
    if verify is not None:
        return verify(path) or ""
    if sha256_bytes(path.read_bytes()) != sha256_bytes(target["data"]):
        return "the content read back is not the content written"
    if stat.S_IMODE(path.stat().st_mode) != target["mode"]:
        return "the mode read back is not the mode written"
    return ""


def _restore(touched: list, created_dirs: list) -> list:
    """Put every touched target back, last one first. Returns the paths that could not be restored."""
    unrestored = []
    for target, before in reversed(touched):
        path = Path(target["path"])
        try:
            if path.exists() or path.is_symlink():
                set_immutable(path, False)
            if before["exists"]:
                path.write_bytes(before["data"])
                path.chmod(before["mode"])
                if sha256_bytes(path.read_bytes()) != before["sha256"]:
                    raise OSError("the restored content is not the content of the backup")
                set_immutable(path, before["immutable"])
            elif path.exists() or path.is_symlink():
                path.unlink()
        except OSError as error:
            unrestored.append(f"{path}: {error}")
    for directory in reversed(created_dirs):
        try:
            directory.rmdir()
        except OSError:
            pass  # not empty: something else is in it now
    return unrestored


def _write_record(path: Path, record: dict) -> None:
    """Write the release record so that a reader never finds a part of it."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def run(targets: list, *, record_dir: Path, approved_digest: str, source_digest: str) -> dict:
    """Release the targets as one transaction.

    Returns a result dict with `outcome` (one of the constants of this module),
    `record` (the path of the release record, or None), `error`, `unrestored`,
    and `targets` (one entry for each target: path, action, hashes).
    """
    result = {"outcome": DIGEST_MISMATCH, "record": None, "error": "", "unrestored": [], "targets": []}
    if not approved_digest or approved_digest.strip().lower() != source_digest:
        result["error"] = "the source files do not have the approved digest"
        return result
    record_dir = Path(record_dir)
    lock = _Lock(record_dir)
    if not lock.acquire():
        result.update(outcome=BUSY, error="another release holds the lock")
        return result
    try:
        return _run_locked(targets, record_dir, source_digest, result)
    finally:
        lock.release()


def _run_locked(targets: list, record_dir: Path, source_digest: str, result: dict) -> dict:
    unsafe = [f"{target['path']}: {reason}" for target in targets for reason in [target_unsafe(target)] if reason]
    if unsafe:
        result.update(outcome=UNSAFE_TARGET, error="; ".join(unsafe))
        return result
    befores = [snapshot(Path(target["path"])) for target in targets]
    states = [target_state(target, before) for target, before in zip(targets, befores)]
    writes = [state in {"missing", "stale"} for state in states]
    flags = [_needs_flag(target, before) for target, before in zip(targets, befores)]
    entries = [{
        "path": str(target["path"]),
        "action": "written" if write else ("kept" if state == "owner_edited" else "unchanged"),
        "before_sha256": before["sha256"],
        "after_sha256": before["sha256"],
        "before_mode": before["mode"],
        "immutable": "not_requested",
    } for target, before, state, write in zip(targets, befores, states, writes)]
    result["targets"] = entries
    if not any(writes) and not any(flags):
        result["outcome"] = UNCHANGED
        return result

    transaction_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    started = now.isoformat()
    record_path = record_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}-{transaction_id}.json"
    backup_dir = record_dir / f"{transaction_id}.backup"

    touched: list = []
    created_dirs: list = []
    record = {
        "schema_version": 1,
        "transaction_id": transaction_id,
        "started_at": started,
        "source_digest": source_digest,
        "outcome": COMMITTED,
        "error": "",
        "targets": entries,
        "unrestored": [],
    }
    error = ""
    try:
        # The backup is on disk before the first write, so a release that is killed leaves it behind.
        backup_dir.mkdir(parents=True, mode=0o700)
        for index, (before, write, flag) in enumerate(zip(befores, writes, flags)):
            if (write or flag) and before["exists"]:
                (backup_dir / f"{index:03d}").write_bytes(before["data"])
        for target, before, write, flag in zip(targets, befores, writes, flags):
            if not write and not flag:
                continue
            path = Path(target["path"])
            touched.append((target, before))
            if not write:
                continue
            missing = [parent for parent in [path.parent, *path.parent.parents] if not parent.exists()]
            for parent in reversed(missing):
                parent.mkdir(mode=0o755)
                created_dirs.append(parent)
            if before["exists"]:
                set_immutable(path, False)
            write_file(path, target["data"], target["mode"])
        for target, state in zip(targets, states):
            if state == "owner_edited":
                continue
            problem = _read_back(target)
            if problem:
                raise OSError(f"{target['path']}: {problem}")
        for target, entry in zip(targets, entries):
            path = Path(target["path"])
            entry["after_sha256"] = sha256_bytes(path.read_bytes())
            if target.get("immutable"):
                if immutable_supported():
                    set_immutable(path, True)
                    entry["immutable"] = "set"
                else:
                    entry["immutable"] = "not_supported_on_this_system"
        # The record is a part of the release: a release that cannot be recorded is restored.
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write_record(record_path, record)
    except Exception as failure:  # any failure restores: a half release must not stay
        error = f"{type(failure).__name__}: {failure}"

    recorded = not error
    if error:
        unrestored = _restore(touched, created_dirs)
        for entry in entries:
            entry["after_sha256"] = snapshot(Path(entry["path"]))["sha256"] if not unsafe_reason(Path(entry["path"])) else None
            entry["action"] = "restored" if entry["action"] == "written" else entry["action"]
            entry["immutable"] = "as_before"
        record.update(outcome=RESTORE_FAILED if unrestored else RESTORED, error=error, unrestored=unrestored)
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        if unrestored:
            record["backup"] = str(backup_dir)
        try:
            _write_record(record_path, record)
            recorded = True
        except OSError as failure:
            error += f"; the release record could not be written: {failure}"
    # The backup goes only when every target is as the record says. After a restore that failed,
    # or with no record, it is what the owner restores from.
    if recorded and record["outcome"] != RESTORE_FAILED and backup_dir.is_dir():
        for item in backup_dir.iterdir():
            item.unlink()
        backup_dir.rmdir()
    result.update(outcome=record["outcome"], error=error, unrestored=record["unrestored"], transaction_id=transaction_id,
                  record=str(record_path) if recorded else None, backup=str(backup_dir) if backup_dir.exists() else None)
    return result
