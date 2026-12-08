#!/usr/bin/env python3
"""Install the DHF adapter for agy (Antigravity CLI), as one transaction.

The targets come from the fixed list `dhf/adapters/agy/install-targets.json`:
the launcher, the inner Guard, the observer, and the evidence module under
`dhf/` of the agy home (`~/.gemini` by default); a copy of the rendered
registration next to them; a snapshot of the hooks file as it was before the
first install; and last the `dhf` group of `config/hooks.json`. The install is
global: every agy session on this machine runs the Guard, whichever tool
started agy.

Default is `--check`: report what differs and change nothing. `--write` applies
it and needs `--digest <value>`: the value that the owner approved for the
source files. Take it from the manifest of the release:

  python3 scripts/install_agy_guard.py --digest-from-manifest dhf-<version>.sha256

The installer never takes the approved value from this checkout. When the
source files do not have that value, nothing is written.

`--uninstall` removes the `dhf` group and the installed files (a report only;
with `--write` it applies it). It turns Restrict and Observe off for agy, so it
needs `--digest` too: the source digest of the latest install record. The
evidence, the Guard receipt, and the install records stay.

The hooks file is shared: Otty and other tools register their own groups in
it. Only the `dhf` key is changed. Every write is a temporary file and a
rename, and the hooks file is read again right before the rename: when another
program changed it during the release, the release stops and every target is
restored. Uninstall writes the bytes of the snapshot back when nothing else in
the file changed since the install, and otherwise removes only the `dhf` key.
On macOS the installed files get the user immutable flag.

The owner runs `--write`. An agent does not run a release.

Exit codes: 0 installed and current (or nothing left to remove); 1 something
differs (report only); 2 bad input, a refused hooks file, or the digest is not
the approved one; 3 another release runs; 4 a failure, and every target was
restored; 5 a failure, and a target could not be restored.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import types
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS_FILE = ROOT / "dhf" / "adapters" / "agy" / "install-targets.json"
# The snapshot of a hooks file that was not there before the first install.
NO_FILE = b"DHF-AGY: there was no hooks file before the first install\n"


def _load_core():
    """Run the transaction core from source: no bytecode cache next to it."""
    path = ROOT / "dhf" / "core" / "install_transaction.py"
    module = types.ModuleType("dhf_install_transaction")
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    return module


transaction = _load_core()
# path -> the bytes that the release read from it (None: no file). The hooks
# file is compared with them right before its rename.
_EXPECTED: dict = {}
# path -> what another program had written there when the release stopped
# (None: it removed the file). The core's restore puts back what it read at the
# start, so the installer then writes this back: the other program's change stays.
_CONCURRENT: dict = {}


def _json_object(data: bytes) -> dict:
    """The hooks file as an object; anything else counts as an object without keys."""
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def atomic_write(path: Path, data: bytes, mode: int) -> None:
    """Write a target as a temporary file and a rename, so a reader never finds a part of it.

    Replaces `write_file` of the transaction core, which writes in place. The
    core clears the immutable flag before it calls this. For the hooks file,
    the content is compared with what the release read: another program that
    changed it in the meantime stops the release.
    """
    path = Path(path)
    temporary = path.with_name(f".{path.name}.dhf-{os.getpid()}.tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        if str(path) in _EXPECTED:
            current = path.read_bytes() if path.is_file() else None
            if current != _EXPECTED[str(path)]:
                _CONCURRENT[str(path)] = current
                raise OSError(f"{path} was changed by another program during the release; run the release again")
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


transaction.write_file = atomic_write


def load_targets() -> dict:
    value = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError(f"{TARGETS_FILE} is not a target list of schema version 1")
    return value


def digest_paths(targets: dict) -> list:
    """Every file that decides what a release writes: the sources, the fragment, the list, the transaction core, this installer."""
    paths = {entry["source"] for entry in targets["targets"]}
    paths.add(targets["fragment"])
    paths.update(targets["digest_extra"])
    return sorted(paths)


def local_digest(targets: dict | None = None) -> str:
    return transaction.sources_digest(ROOT, digest_paths(targets or load_targets()))


def rendered_group(targets: dict, dhf_dir: Path) -> dict:
    """The `dhf` group with the shell-quoted absolute path of each installed file.

    agy runs a hook command with a shell, so a path with a space must be quoted.
    """
    text = (ROOT / targets["fragment"]).read_text(encoding="utf-8")
    placeholder = re.escape(targets["placeholder"])

    def quoted(match: re.Match) -> str:
        return json.dumps(shlex.quote(str(dhf_dir / match.group(1))))[1:-1]

    return json.loads(re.sub(placeholder + r"/([A-Za-z0-9_.-]+)", quoted, text))


def registration_bytes(group: dict) -> bytes:
    return (json.dumps(group, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def read_hooks(path: Path) -> tuple[bytes | None, dict]:
    """(bytes, parsed object) of the hooks file; (None, {}) when there is none. Raises ValueError when it is not a JSON object."""
    if not path.is_file():
        if path.exists() or path.is_symlink():
            raise ValueError(f"{path} is there and is not a regular file")
        return None, {}
    data = path.read_bytes()
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"{path} is not valid JSON ({error}); nothing was written. Repair it by hand") from error
    if not isinstance(value, dict):
        raise ValueError(f"{path} is not a JSON object; nothing was written. Repair it by hand")
    return data, value


def without_key(value: dict, key: str) -> dict:
    return {name: item for name, item in value.items() if name != key}


def hooks_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def install_records(record_dir: Path) -> list:
    """The release records of this adapter, oldest first. A record that cannot be read is skipped."""
    found = []
    if not record_dir.is_dir():
        return found
    for path in sorted(record_dir.glob("*.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(value, dict) and value.get("outcome") == transaction.COMMITTED:
            found.append(value)
    # Two records of the same second have names in random order: the start time decides.
    return sorted(found, key=lambda value: str(value.get("started_at", "")))


def installed_record(record_dir: Path) -> dict | None:
    """The latest committed install record, or None when there is none or an uninstall came after it."""
    records = install_records(record_dir)
    if not records or records[-1].get("kind") == "uninstall":
        return None
    return records[-1]


def ours(group: object, dhf_dir: Path, record_dir: Path, snapshot: Path) -> bool:
    """True when an existing `dhf` group was written by this installer.

    It was when an install record and the snapshot are there, and every
    command of the group runs a file in the installed directory.
    """
    if installed_record(record_dir) is None or not snapshot.is_file() or not isinstance(group, dict):
        return False
    commands = [hook.get("command") for groups in group.values() if isinstance(groups, list)
                for entry in groups if isinstance(entry, dict)
                for hook in (entry.get("hooks") or []) if isinstance(hook, dict)]
    return bool(commands) and all(isinstance(command, str) and str(dhf_dir) in command for command in commands)


def hooks_verifier(before: dict, key: str, group: dict | None):
    """The read-back of the merged hooks file: the `dhf` group as wanted, every other key as before."""
    def verify(path: Path) -> str:
        try:
            _, after = read_hooks(path)
        except (OSError, ValueError) as error:
            return f"cannot read the hooks file back: {error}"
        if group is not None and after.get(key) != group:
            return "the dhf group read back is not the one written"
        if group is None and key in after:
            return "the dhf group is still there"
        if without_key(after, key) != without_key(before, key):
            return "a group of another tool changed"
        return ""

    return verify


def paths(targets: dict, gemini_home: Path) -> dict:
    dhf_dir = gemini_home / targets["root"]
    return {
        "dhf_dir": dhf_dir,
        "hooks": gemini_home / targets["hooks_file"],
        "snapshot": dhf_dir / targets["snapshot"],
        "registration": dhf_dir / targets["registration_copy"],
        "record_dir": gemini_home / targets["record_dir"],
    }


def build_plan(targets: dict, gemini_home: Path) -> list:
    """The targets of an install, in the order of the release: files first, the registration last."""
    where = paths(targets, gemini_home)
    key = targets["registration_key"]
    group = rendered_group(targets, where["dhf_dir"])
    current_bytes, current = read_hooks(where["hooks"])
    if key in current and current[key] != group and not ours(current[key], where["dhf_dir"], where["record_dir"], where["snapshot"]):
        raise ValueError(f"{where['hooks']} has a '{key}' group that this installer did not write; nothing was written. "
                         "Remove or rename that group by hand")
    immutable = bool(targets.get("immutable"))
    plan = [{"label": entry["label"], "path": where["dhf_dir"] / entry["target"], "root": gemini_home,
             "data": (ROOT / entry["source"]).read_bytes(), "mode": entry["mode"], "immutable": immutable}
            for entry in targets["targets"]]
    plan.append({"label": "REGISTRATION_COPY", "path": where["registration"], "root": gemini_home,
                 "data": registration_bytes(group), "mode": 0o644, "immutable": immutable})
    # The hooks file as it was before the first install. An upgrade keeps the first snapshot.
    plan.append({"label": "SNAPSHOT", "path": where["snapshot"], "root": gemini_home,
                 "data": NO_FILE if current_bytes is None else current_bytes, "mode": 0o600, "keep": True})
    wanted = dict(current)
    wanted[key] = group
    if current.get(key) == group and current_bytes is not None:
        data = current_bytes  # the same entries: the other tools' formatting stays
    else:
        data = hooks_bytes(wanted)
    mode = where["hooks"].stat().st_mode & 0o777 if current_bytes is not None else 0o644
    plan.append({"label": "HOOKS", "path": where["hooks"], "root": gemini_home, "data": data, "mode": mode,
                 "verify": hooks_verifier(current, key, group), "read": current_bytes})
    return plan


def install(args, targets: dict, gemini_home: Path) -> int:
    try:
        plan = build_plan(targets, gemini_home)
        source_digest = local_digest(targets)
    except (OSError, ValueError, KeyError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2
    unsafe = [f"{target['path']}: {reason}" for target in plan for reason in [transaction.target_unsafe(target)] if reason]
    if unsafe:
        for item in unsafe:
            print(f"UNSAFE:{item}", file=sys.stderr)
        print("ERROR:the installer writes only the targets of its list, as regular files; nothing was written. "
              "Remove the link or the directory, or install by hand", file=sys.stderr)
        return 2
    if args.write:
        hooks = plan[-1]
        _EXPECTED[str(hooks["path"])] = hooks["read"]
        record_dir = paths(targets, gemini_home)["record_dir"]
        result = transaction.run(plan, record_dir=record_dir, approved_digest=args.digest, source_digest=source_digest)
        if str(hooks["path"]) in _CONCURRENT:
            keep_concurrent(hooks["path"], hooks["mode"])
        code = report_outcome(result)
        if code:
            return code
    states = {id(target): transaction.target_state(target) for target in plan}
    for target in plan:
        state = states[id(target)]
        # The snapshot differs from the hooks file once the group is in it: that is the point of it.
        print(f"{target['label']}:{'kept' if state == 'owner_edited' else state}:{target['path']}")
    if all(state in {"current", "owner_edited"} for state in states.values()):
        print("agy guard installed and current")
        return 0
    print("run with --write --digest <value> to install (the owner runs a release for this machine)", file=sys.stderr)
    return 1


def keep_concurrent(path: Path, mode: int) -> None:
    """Put back the other program's version of the hooks file after the core restored the older one."""
    data = _CONCURRENT.pop(str(path))
    _EXPECTED.pop(str(path), None)
    try:
        if data is None:
            if path.is_file():
                path.unlink()
        else:
            atomic_write(path, data, mode)
        print(f"NOTE:{path} was changed by another program during the release; that change is kept", file=sys.stderr)
    except OSError as error:
        print(f"NOT_RESTORED:{path}: the other program's change could not be put back: {error}", file=sys.stderr)


def report_outcome(result: dict) -> int:
    outcome = result["outcome"]
    if outcome == transaction.DIGEST_MISMATCH:
        print("ERROR:the source files do not have the approved digest; nothing was written. "
              "Compare this checkout with the release: scripts/build_release_manifest.py verify <manifest>", file=sys.stderr)
        return 2
    if outcome == transaction.UNSAFE_TARGET:
        print(f"ERROR:{result['error']}; nothing was written", file=sys.stderr)
        return 2
    if outcome == transaction.BUSY:
        print("ERROR:another release runs; nothing was written", file=sys.stderr)
        return 3
    if outcome in {transaction.RESTORED, transaction.RESTORE_FAILED}:
        print(f"ERROR:the release failed: {result['error']}", file=sys.stderr)
        where = f"record: {result['record']}" if result.get("record") else f"no record could be written; the backup stays: {result.get('backup')}"
        if outcome == transaction.RESTORED:
            print(f"every target was restored; {where}", file=sys.stderr)
            return 4
        for item in result["unrestored"]:
            print(f"NOT_RESTORED:{item}", file=sys.stderr)
        print(f"restore these targets by hand from the backup: {result.get('backup')}; {where}", file=sys.stderr)
        return 5
    if result.get("record"):
        print(f"RECORD:{result['record']}")
    return 0


# --- uninstall ------------------------------------------------------------------
# The transaction core writes and never deletes, so the uninstall does its own
# backup, order, read-back, and record. Changing the core would change the
# digest of the Claude Code adapter's release.


def uninstall_plan(targets: dict, gemini_home: Path) -> dict:
    """What an uninstall changes: the new hooks file (bytes, or None to delete it) and the files to delete."""
    where = paths(targets, gemini_home)
    key = targets["registration_key"]
    current_bytes, current = read_hooks(where["hooks"])
    others = without_key(current, key)
    snapshot = where["snapshot"].read_bytes() if where["snapshot"].is_file() else None
    if current_bytes is None or key not in current:
        new_hooks, how = current_bytes, "no dhf group"
    elif snapshot == NO_FILE:
        new_hooks, how = (None, "delete: there was no file before the install") if not others else (hooks_bytes(others), "remove the dhf group")
    elif snapshot is not None:
        try:
            original = json.loads(snapshot.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            original = None
        if isinstance(original, dict) and without_key(original, key) == others:
            new_hooks, how = snapshot, "write back the bytes from before the install"
        else:
            new_hooks, how = hooks_bytes(others), "remove the dhf group; other groups changed since the install"
    else:
        new_hooks, how = hooks_bytes(others), "remove the dhf group; no snapshot"
    files = [where["dhf_dir"] / entry["target"] for entry in targets["targets"]] + [where["registration"], where["snapshot"]]
    return {"hooks": where["hooks"], "read": current_bytes, "others": others, "new_hooks": new_hooks, "how": how,
            "files": [path for path in files if path.exists() or path.is_symlink()], "key": key}


def uninstall(args, targets: dict, gemini_home: Path) -> int:
    where = paths(targets, gemini_home)
    try:
        plan = uninstall_plan(targets, gemini_home)
    except (OSError, ValueError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2
    unsafe = [f"{path}: {reason}" for path in [plan["hooks"], *plan["files"]]
              for reason in [transaction.unsafe_reason(path, gemini_home)] if reason]
    if unsafe:
        for item in unsafe:
            print(f"UNSAFE:{item}", file=sys.stderr)
        print("ERROR:nothing was removed", file=sys.stderr)
        return 2
    to_do = plan["new_hooks"] != plan["read"] or bool(plan["files"])
    print(f"HOOKS:{plan['how']}:{plan['hooks']}")
    for path in plan["files"]:
        print(f"DELETE:{path}")
    if not to_do:
        print("agy guard not installed")
        return 0
    if not args.write:
        print("run with --uninstall --write --digest <value> to remove it (the owner runs it)", file=sys.stderr)
        return 1
    record = installed_record(where["record_dir"])
    if record is None:
        print("ERROR:no install record: the digest of the installed build is not known; nothing was removed", file=sys.stderr)
        return 2
    if args.digest.strip().lower() != record.get("source_digest"):
        print("ERROR:--digest is not the source digest of the latest install record; nothing was removed", file=sys.stderr)
        return 2
    lock = transaction._Lock(where["record_dir"])
    if not lock.acquire():
        print("ERROR:another release runs; nothing was removed", file=sys.stderr)
        return 3
    try:
        return _uninstall_locked(plan, where["record_dir"], record["source_digest"])
    finally:
        lock.release()


def _uninstall_locked(plan: dict, record_dir: Path, source_digest: str) -> int:
    transaction_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    record_path = record_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}-{transaction_id}.json"
    backup_dir = record_dir / f"{transaction_id}.backup"
    hooks = plan["hooks"]
    befores = [(path, transaction.snapshot(path)) for path in [hooks, *plan["files"]]]
    record = {"schema_version": 1, "kind": "uninstall", "transaction_id": transaction_id, "started_at": now.isoformat(),
              "source_digest": source_digest, "outcome": transaction.COMMITTED, "error": "", "unrestored": [],
              "targets": [{"path": str(path), "before_sha256": before["sha256"],
                           "action": "hooks_written" if path == hooks else "deleted"} for path, before in befores]}
    error = ""
    touched = []
    try:
        backup_dir.mkdir(parents=True, mode=0o700)
        for index, (path, before) in enumerate(befores):
            if before["exists"]:
                (backup_dir / f"{index:03d}").write_bytes(before["data"])
        # The registration goes first: after a stop at any later point, no group runs a missing file.
        # The hooks file joins the restore list only once it was replaced: a stop before the
        # rename (another program changed it) leaves that program's version as it is.
        if plan["new_hooks"] != plan["read"]:
            _EXPECTED[str(hooks)] = plan["read"]
            if plan["new_hooks"] is None:
                current = hooks.read_bytes() if hooks.is_file() else None
                if current != plan["read"]:
                    raise OSError(f"{hooks} was changed by another program during the release; run the release again")
                hooks.unlink()
            else:
                atomic_write(hooks, plan["new_hooks"], befores[0][1]["mode"] or 0o644)
            touched.append(befores[0])
            if plan["new_hooks"] is not None:
                problem = hooks_verifier({plan["key"]: None, **plan["others"]}, plan["key"], None)(hooks)
                if problem:
                    raise OSError(f"{hooks}: {problem}")
        # Read the registration again right before the files go: a group that runs them must not be left behind,
        # also when another program wrote the hooks file after the plan was made.
        current = hooks.read_bytes() if hooks.is_file() else None
        if current is not None and plan["key"] in _json_object(current):
            raise OSError(f"{hooks} has a {plan['key']} group again; the installed files stay; run the uninstall again")
        for path, before in befores[1:]:
            touched.append((path, before))
            transaction.set_immutable(path, False)
            path.unlink()
            if path.exists():
                raise OSError(f"{path}: still there after the delete")
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        transaction._write_record(record_path, record)
    except Exception as failure:
        error = f"{type(failure).__name__}: {failure}"
    if error:
        unrestored = []
        for path, before in reversed(touched):
            try:
                if path.exists():
                    transaction.set_immutable(path, False)
                if before["exists"]:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(before["data"])
                    path.chmod(before["mode"])
                    if transaction.sha256_bytes(path.read_bytes()) != before["sha256"]:
                        raise OSError("the restored content is not the content of the backup")
                    transaction.set_immutable(path, before["immutable"])
                elif path.exists():
                    path.unlink()
            except OSError as failure:
                unrestored.append(f"{path}: {failure}")
        record.update(outcome=transaction.RESTORE_FAILED if unrestored else transaction.RESTORED, error=error, unrestored=unrestored,
                      finished_at=datetime.now(timezone.utc).isoformat())
        if unrestored:
            record["backup"] = str(backup_dir)
        try:
            transaction._write_record(record_path, record)
        except OSError:
            pass
        print(f"ERROR:the uninstall failed: {error}", file=sys.stderr)
        if unrestored:
            for item in unrestored:
                print(f"NOT_RESTORED:{item}", file=sys.stderr)
            print(f"restore these files by hand from the backup: {backup_dir}", file=sys.stderr)
            return 5
        _remove_backup(backup_dir)
        print("every file was restored", file=sys.stderr)
        return 4
    _remove_backup(backup_dir)
    print(f"RECORD:{record_path}")
    print("agy guard removed")
    return 0


def _remove_backup(backup_dir: Path) -> None:
    if backup_dir.is_dir():
        for item in backup_dir.iterdir():
            item.unlink()
        backup_dir.rmdir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gemini-home", help="agy home directory (default: ~/.gemini); for tests")
    parser.add_argument("--write", action="store_true", help="apply the changes (default: report only); needs --digest")
    parser.add_argument("--check", action="store_true", help="report only and exit 1 when something differs (default)")
    parser.add_argument("--uninstall", action="store_true", help="remove the dhf group and the installed files")
    parser.add_argument("--digest", help="the approved digest of the source files, from the manifest of the release")
    parser.add_argument("--digest-from-manifest", metavar="MANIFEST", help="print the digest that a release manifest gives, and exit")
    args = parser.parse_args(argv)
    if args.write and args.check:
        parser.error("--write and --check are mutually exclusive")
    try:
        targets = load_targets()
        if args.digest_from_manifest:
            print(transaction.manifest_digest(Path(args.digest_from_manifest).read_text(encoding="utf-8"), digest_paths(targets)))
            return 0
    except (OSError, ValueError, KeyError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2
    if args.write and not args.digest:
        print("ERROR:--write needs --digest <value>: the approved digest of the source files. "
              "Take it from the manifest of the release with --digest-from-manifest", file=sys.stderr)
        return 2
    # The home itself can be a link (a dotfiles setup); what is below it cannot.
    gemini_home = Path(os.path.realpath(os.path.expanduser(args.gemini_home or "~/.gemini")))
    if args.uninstall:
        return uninstall(args, targets, gemini_home)
    return install(args, targets, gemini_home)


if __name__ == "__main__":
    raise SystemExit(main())
