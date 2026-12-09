#!/usr/bin/env python3
"""Install the DHF adapter for Claude Code, as one transaction.

Two groups of targets, from the fixed list
`dhf/adapters/claude_code/install-targets.json`:

  --repo <path>   the hooks of one repository: files in `.claude/hooks/` and the
                  registrations in `.claude/settings.json`. They travel with the
                  repository, so a local session and a single-repository cloud
                  session both load them from the clone.
  --user          the owner's command `dhf-task`, the files that it runs, and an
                  example of the action register, under `dhf/` of the Claude Code
                  configuration directory (`~/.claude` by default).

Default is `--check`: report what differs and change nothing. `--write` applies
it and needs `--digest <value>`: the value that the owner approved for the
source files. Take it from the manifest of the release:

  python3 scripts/install_claude_code_guard.py --digest-from-manifest dhf-<version>.sha256

The installer never takes the approved value from this checkout. When the
source files do not have that value, nothing is written.

A release is a transaction: every target is backed up first, a failure restores
every target in the reverse order, every target is read back after the last
write, and a release record goes to `dhf/install-records/` of the configuration
directory. A release that cannot write its record is restored too. A target
that is a symbolic link, or that is there and is not a regular file, is
refused before the first write: the installer writes only the targets of its
list. Entries of `.claude/settings.json` that other tools registered are
kept; only the entries whose command runs one of this adapter's hooks are
replaced. The action register is the owner's file after the first install: a
copy that is there is not replaced. On macOS the user-level targets get the
user immutable flag after the release.

The owner runs `--write`. An agent does not run a release.

Exit codes: 0 installed and current; 1 something differs (report only);
2 bad input, or the digest is not the approved one; 3 another release runs;
4 a failure, and every target was restored; 5 a failure, and a target could
not be restored.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
TARGETS_FILE = ADAPTER_DIR / "install-targets.json"
# A hook is this adapter's when its command runs one of these files.
MANAGED_MARKS = (".claude/hooks/dhf_guard.py", ".claude/hooks/dhf_observer.py", ".claude/hooks/dhf_bearing.py",
                 ".claude/hooks/dhf_meter.py")


def _load_core():
    """Run the transaction core from source: no bytecode cache next to it."""
    path = ROOT / "dhf" / "core" / "install_transaction.py"
    module = types.ModuleType("dhf_install_transaction")
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    return module


transaction = _load_core()


def load_targets() -> dict:
    value = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError(f"{TARGETS_FILE} is not a target list of schema version 1")
    return value


def digest_paths(targets: dict) -> list:
    """Every file that decides what a release writes: the sources, the list, the transaction core, this installer."""
    paths = {entry["source"] for group in ("repository", "user") for entry in targets[group]["targets"]}
    paths.add(targets["repository"]["fragment"])
    paths.update(targets["digest_extra"])
    return sorted(paths)


def local_digest(targets: dict | None = None) -> str:
    return transaction.sources_digest(ROOT, digest_paths(targets or load_targets()))


def is_managed_hook(hook: object) -> bool:
    return isinstance(hook, dict) and any(mark in str(hook.get("command", "")) for mark in MANAGED_MARKS)


def without_managed_hooks(groups: list) -> list:
    """Drop this installer's hooks and keep everything else.

    A matcher group can hold hooks of several tools. Only the hooks that run the
    adapter are removed; a group goes away only when nothing foreign is left in it.
    """
    kept = []
    for group in groups:
        hooks = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(hooks, list) or not any(is_managed_hook(hook) for hook in hooks):
            kept.append(group)
            continue
        foreign = [hook for hook in hooks if not is_managed_hook(hook)]
        if foreign:
            kept.append({**group, "hooks": foreign})
    return kept


def only_managed_hooks(groups: list) -> list:
    kept = []
    for group in groups:
        hooks = group.get("hooks") if isinstance(group, dict) else None
        managed = [hook for hook in hooks if is_managed_hook(hook)] if isinstance(hooks, list) else []
        if managed:
            kept.append({**group, "hooks": managed})
    return kept


def merged_settings(current: dict, fragment: dict) -> dict:
    """Return settings with the managed entries of every event replaced by the fragment's.

    An event that the fragment no longer names loses its managed entries too.
    """
    result = json.loads(json.dumps(current))
    hooks = result.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("settings key 'hooks' must be an object")
    for event in sorted(set(hooks) | set(fragment["hooks"])):
        existing = hooks.get(event, [])
        if not isinstance(existing, list):
            raise ValueError(f"settings key 'hooks.{event}' must be a list")
        merged = without_managed_hooks(existing) + fragment["hooks"].get(event, [])
        if merged or event in hooks:
            hooks[event] = merged
    return result


def load_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def settings_verifier(before: dict, fragment: dict):
    """The read-back of a merged file: it has no fixed hash, so its entries are compared.

    Every registration of this adapter equals the fragment, and every other
    entry and every other key is as it was before the release.
    """
    def foreign(settings: dict) -> dict:
        hooks = settings.get("hooks", {})
        rest = {key: value for key, value in settings.items() if key != "hooks"}
        events = {event: without_managed_hooks(groups) for event, groups in hooks.items()}
        return {"rest": rest, "hooks": {event: groups for event, groups in events.items() if groups}}

    def verify(path: Path) -> str:
        try:
            after = load_settings(path)
        except (OSError, ValueError) as error:
            return f"cannot read the settings back: {error}"
        hooks = after.get("hooks", {})
        for event in sorted(set(hooks) | set(fragment["hooks"])):
            if only_managed_hooks(hooks.get(event, [])) != fragment["hooks"].get(event, []):
                return f"the registrations of this adapter for {event} are not those of the fragment"
        if foreign(after) != foreign(before):
            return "an entry of another tool changed"
        return ""

    return verify


def build_plan(targets: dict, repo: Path | None, claude_home: Path | None) -> list:
    """The targets of this run, in the order of the release. Each has a `label` and a `group` for the report."""
    plan = []
    if repo is not None:
        group = targets["repository"]
        for entry in group["targets"]:
            plan.append({"group": "repository", "label": entry["label"], "path": repo / group["root"] / entry["target"], "root": repo,
                         "data": (ROOT / entry["source"]).read_bytes(), "mode": entry["mode"]})
        # Files first, registration last: a registered hook must find its file.
        settings_path = repo / group["settings"]
        fragment = json.loads((ROOT / group["fragment"]).read_text(encoding="utf-8"))
        current = load_settings(settings_path)
        wanted = merged_settings(current, fragment)
        if settings_path.exists() and wanted == current:
            data = settings_path.read_bytes()  # the same entries: the owner's formatting stays
        else:
            data = (json.dumps(wanted, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        mode = settings_path.stat().st_mode & 0o777 if settings_path.exists() else 0o644
        plan.append({"group": "repository", "label": "SETTINGS", "path": settings_path, "root": repo, "data": data, "mode": mode,
                     "verify": settings_verifier(current, fragment)})
    if claude_home is not None:
        group = targets["user"]
        for entry in group["targets"]:
            plan.append({"group": "user", "label": entry["label"], "path": claude_home / group["root"] / entry["target"], "root": claude_home,
                         "data": (ROOT / entry["source"]).read_bytes(), "mode": entry["mode"],
                         "keep": bool(entry.get("keep")), "immutable": bool(group.get("immutable"))})
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", help="repository to install the hooks into")
    parser.add_argument("--user", action="store_true", help="install the owner's command and its files")
    parser.add_argument("--claude-home", help="Claude Code configuration directory (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    parser.add_argument("--write", action="store_true", help="apply the changes (default: report only); needs --digest")
    parser.add_argument("--check", action="store_true", help="report only and exit 1 when something differs (default)")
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
        if not args.repo and not args.user:
            parser.error("give --repo <path>, --user, or both")
        if args.write and not args.digest:
            print("ERROR:--write needs --digest <value>: the approved digest of the source files. "
                  "Take it from the manifest of the release with --digest-from-manifest", file=sys.stderr)
            return 2
        repo = Path(args.repo).expanduser().resolve() if args.repo else None
        if repo is not None and not repo.is_dir():
            print(f"ERROR:{repo} is not a directory", file=sys.stderr)
            return 2
        # The configuration directory itself can be a link (a dotfiles setup); what is below it cannot.
        claude_home = Path(os.path.realpath(os.path.expanduser(args.claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")))
        plan = build_plan(targets, repo, claude_home if args.user else None)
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

    outcome = None
    if args.write:
        result = transaction.run(plan, record_dir=claude_home / targets["record_dir"], approved_digest=args.digest, source_digest=source_digest)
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
            where = f"record: {result['record']}" if result["record"] else f"no record could be written; the backup stays: {result['backup']}"
            if outcome == transaction.RESTORED:
                print(f"every target was restored; {where}", file=sys.stderr)
                return 4
            for item in result["unrestored"]:
                print(f"NOT_RESTORED:{item}", file=sys.stderr)
            print(f"restore these targets by hand from the backup: {result['backup']}; {where}", file=sys.stderr)
            return 5
        if result["record"]:
            print(f"RECORD:{result['record']}")

    states = {id(target): transaction.target_state(target) for target in plan}
    for target in plan:
        print(f"{target['label']}:{states[id(target)]}:{target['path']}")
    done = {"current", "owner_edited"}
    ready = all(state in done for state in states.values())
    if ready:
        if repo is not None:
            print("claude code guard installed and current")
        if args.user:
            print("claude code user files installed and current")
        return 0
    print("run with --write --digest <value> to install (the owner runs a release, for this repository or this machine)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
