#!/usr/bin/env python3
"""Install the user-level files of the DHF adapter for Claude Code.

The owner's command `dhf-task` and the files that it runs go to `dhf/bin/`
under the Claude Code configuration directory (`~/.claude` by default). The
records that `dhf-task` writes go to `dhf/task-state/` next to it. Nothing in
`settings.json` is changed.

Default is `--check`: report what differs and change nothing. `--write` applies
it. Run `--write` only with the owner's authorization for that machine.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
# (label of the report line, source path under the adapter directory, name under dhf/bin/).
FILES = (
    ("DHF_TASK", "bin/dhf-task", "dhf-task"),
    ("STATE_RECORDS", "dhf_state_records.py", "dhf_state_records.py"),
    ("REGISTRATION", "dhf_registration.py", "dhf_registration.py"),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--claude-home", help="Claude Code configuration directory (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    parser.add_argument("--write", action="store_true", help="apply the changes (default: report only)")
    parser.add_argument("--check", action="store_true", help="report only and exit 1 when something differs (default)")
    args = parser.parse_args(argv)
    if args.write and args.check:
        parser.error("--write and --check are mutually exclusive")

    home = Path(os.path.expanduser(args.claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
    target_dir = home / "dhf" / "bin"
    try:
        sources = {name: (ADAPTER_DIR / source).read_bytes() for _, source, name in FILES}
    except OSError as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2

    def state(name: str) -> str:
        target = target_dir / name
        if not target.exists():
            return "missing"
        if target.read_bytes() != sources[name]:
            return "stale"
        # The owner runs the command by its path: a copy that cannot be executed is not installed.
        return "current" if name != "dhf-task" or os.access(target, os.X_OK) else "stale"

    states = {name: state(name) for _, _, name in FILES}
    if args.write:
        target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for _, _, name in FILES:
            if states[name] != "current":
                target = target_dir / name
                target.write_bytes(sources[name])
                target.chmod(0o755 if name == "dhf-task" else 0o644)
                states[name] = "current"

    for label, _, name in FILES:
        print(f"{label}:{states[name]}:{target_dir / name}")
    if all(value == "current" for value in states.values()):
        print("claude code user files installed and current")
        return 0
    print("run with --write to install (owner authorization required for this machine)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
