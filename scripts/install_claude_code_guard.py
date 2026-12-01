#!/usr/bin/env python3
"""Install the DHF adapter for Claude Code into one repository.

The adapter travels with the repository: its hooks are copied to
`.claude/hooks/` and registered in `.claude/settings.json`, so a local session
and a single-repository cloud session both load them from the clone.

Default is `--check`: report what differs and change nothing. `--write` applies
it. Entries that other tools registered are kept; only the entries whose command
runs one of this adapter's hooks are replaced.

A repository's `.claude/settings.json` is a control file. Run `--write` only
with the owner's authorization for that repository.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
ADAPTER = ADAPTER_DIR / "dhf_guard.py"
FRAGMENT = ADAPTER_DIR / "settings.fragment.json"
HOOKS_RELATIVE = Path(".claude") / "hooks"
GUARD_RELATIVE = HOOKS_RELATIVE / "dhf_guard.py"
SETTINGS_RELATIVE = Path(".claude") / "settings.json"
# (label of the report line, source file name, name under .claude/hooks/).
FILES = (
    ("GUARD", "dhf_guard.py", "dhf_guard.py"),
    ("OBSERVER", "dhf_observer.py", "dhf_observer.py"),
    ("EVIDENCE_RECORDS", "dhf_evidence_records.py", "dhf_evidence_records.py"),
    ("BEARING", "dhf_bearing.py", "dhf_bearing.py"),
    ("BEARING_CORE", "dhf_bearing_core.py", "dhf_bearing_core.py"),
    ("REGISTRATION", "dhf_registration.py", "dhf_registration.py"),
    # The Guard runs these two in the governed profile.
    ("STATE_RECORDS", "dhf_state_records.py", "dhf_state_records.py"),
    ("COMMAND_RULE", "dhf_command_rule.py", "dhf_command_rule.py"),
    # The bearing hook compares the settings of the repository with this copy.
    ("FRAGMENT", "settings.fragment.json", "dhf_settings.fragment.json"),
)
# A hook is this adapter's when its command runs one of these files.
MANAGED_MARKS = (".claude/hooks/dhf_guard.py", ".claude/hooks/dhf_observer.py", ".claude/hooks/dhf_bearing.py")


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True, help="repository to install into")
    parser.add_argument("--write", action="store_true", help="apply the changes (default: report only)")
    parser.add_argument("--check", action="store_true", help="report only and exit 1 when something differs (default)")
    args = parser.parse_args(argv)
    if args.write and args.check:
        parser.error("--write and --check are mutually exclusive")

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR:{repo} is not a directory", file=sys.stderr)
        return 2
    settings_target = repo / SETTINGS_RELATIVE
    try:
        sources = {name: (ADAPTER_DIR / source).read_text(encoding="utf-8") for _, source, name in FILES}
        fragment = json.loads(FRAGMENT.read_text(encoding="utf-8"))
        current = load_settings(settings_target)
        wanted = merged_settings(current, fragment)
    except (OSError, ValueError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2

    def file_state(target: Path, text: str) -> str:
        if not target.exists():
            return "missing"
        return "current" if target.read_text(encoding="utf-8") == text else "stale"

    states = {name: file_state(repo / HOOKS_RELATIVE / name, sources[name]) for _, _, name in FILES}
    settings_state = "current" if wanted == current else ("missing" if not settings_target.exists() else "stale")

    if args.write:
        # Files first, registration last: a registered hook must find its file.
        for _, _, name in FILES:
            if states[name] != "current":
                target = repo / HOOKS_RELATIVE / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(sources[name], encoding="utf-8")
                target.chmod(0o755 if name.endswith(".py") else 0o644)
                states[name] = "current"
        if settings_state != "current":
            settings_target.parent.mkdir(parents=True, exist_ok=True)
            settings_target.write_text(json.dumps(wanted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            settings_state = "current"

    for label, _, name in FILES:
        print(f"{label}:{states[name]}:{repo / HOOKS_RELATIVE / name}")
    print(f"SETTINGS:{settings_state}:{settings_target}")
    if settings_state == "current" and all(state == "current" for state in states.values()):
        print("claude code guard installed and current")
        return 0
    print("run with --write to install (owner authorization required for the target repository)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
