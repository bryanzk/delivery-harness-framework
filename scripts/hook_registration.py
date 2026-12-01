#!/usr/bin/env python3
"""Read DHF hook registration from Codex config.toml text.

The registration source of truth is `dhf/adapters/codex/config.hooks.toml`; the
runtime copy lives in `~/.codex/config.toml`. `~/.codex/hooks.json` belongs to
other tools and is never written by this repository. Parsing is line-based on purpose
so it also runs on interpreters without `tomllib`.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

# The parser lives in the deployed SessionStart check, so the runtime check and
# this script cannot read config.toml differently.
_CHECK_PATH = Path(__file__).resolve().parents[1] / "dhf" / "adapters" / "codex" / "hooks" / "registration_check.py"
_spec = importlib.util.spec_from_file_location("dhf_registration_check", _CHECK_PATH)
registration_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(registration_check)
hook_commands = registration_check.hook_commands
is_managed = registration_check.is_managed
managed_commands = registration_check.managed_commands
MANAGED_HOOK_DIR = registration_check.MANAGED_HOOK_DIR

REQUIRED_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse")
STATE_EVENT_NAMES = {
    "session_start": "SessionStart",
    "user_prompt_submit": "UserPromptSubmit",
    "pre_tool_use": "PreToolUse",
    "post_tool_use": "PostToolUse",
    "post_compact": "PostCompact",
}
_STATE_HEADER = re.compile(r'^\[hooks\.state\."((?:[^"\\]|\\.)*)"\]\s*$')
_STATE_KEY = re.compile(r"config\.toml:([a-z_]+):(\d+):(\d+)$")


def disabled_managed_commands(config_text: str) -> list[str]:
    """Managed commands whose `[hooks.state."...config.toml:<event>:<g>:<i>"]` says enabled = false.

    With tomllib (Python 3.11+) the state and registrations are read from parsed
    TOML, so any valid spelling counts. Older interpreters use the line scan.
    """
    try:
        import tomllib
    except ImportError:
        return _disabled_managed_commands_by_line(config_text)
    try:
        hooks = tomllib.loads(config_text).get("hooks", {})
    except tomllib.TOMLDecodeError:
        return _disabled_managed_commands_by_line(config_text)
    state = hooks.get("state", {}) if isinstance(hooks, dict) else {}
    disabled: list[str] = []
    for key, value in (state.items() if isinstance(state, dict) else []):
        if not isinstance(value, dict) or value.get("enabled") is not False:
            continue
        match = _STATE_KEY.search(key)
        if not match:
            continue
        groups = hooks.get(STATE_EVENT_NAMES.get(match.group(1), ""), [])
        group_index, hook_index = int(match.group(2)), int(match.group(3))
        try:
            command = groups[group_index]["hooks"][hook_index]["command"]
        except (IndexError, KeyError, TypeError):
            continue
        if isinstance(command, str) and is_managed(command) and command not in disabled:
            disabled.append(command)
    return disabled


def _disabled_managed_commands_by_line(config_text: str) -> list[str]:
    events = hook_commands(config_text)
    disabled: list[str] = []
    key: str | None = None
    for raw in config_text.splitlines():
        line = raw.strip()
        header = _STATE_HEADER.match(line)
        if header:
            key = header.group(1)
            continue
        if line.startswith("["):
            key = None
            continue
        if key and re.match(r"^enabled\s*=\s*false\s*(?:#.*)?$", line):
            match = _STATE_KEY.search(key)
            if not match:
                continue
            groups = events.get(STATE_EVENT_NAMES.get(match.group(1), ""), [])
            group_index, hook_index = int(match.group(2)), int(match.group(3))
            if group_index < len(groups) and hook_index < len(groups[group_index]):
                command = groups[group_index][hook_index]
                if is_managed(command) and command not in disabled:
                    disabled.append(command)
    return disabled


def hooks_json_managed_commands(hooks_json_text: str) -> list[str]:
    """Managed commands still registered in a hooks.json document (should be none)."""
    try:
        payload = json.loads(hooks_json_text)
    except json.JSONDecodeError:
        return []
    found: list[str] = []
    hooks = payload.get("hooks") if isinstance(payload, dict) else None
    for groups in (hooks.values() if isinstance(hooks, dict) else []):
        for group in groups if isinstance(groups, list) else []:
            for hook in (group.get("hooks") if isinstance(group, dict) else None) or []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if isinstance(command, str) and is_managed(command):
                    found.append(command)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check DHF hook registration.")
    sub = parser.add_subparsers(dest="command", required=True)
    source = sub.add_parser("source", help="template registers every required event")
    source.add_argument("--template", type=Path, required=True)
    compare = sub.add_parser("compare", help="runtime config registers exactly the template's managed hooks, each with the template's matcher")
    compare.add_argument("--template", type=Path, required=True)
    compare.add_argument("--config", type=Path, required=True)
    expected = sub.add_parser("expected", help="the deployed expectation equals the template's managed hooks")
    expected.add_argument("--template", type=Path, required=True)
    expected.add_argument("--output", type=Path, required=True)
    expected.add_argument("--write", action="store_true", help="rewrite the expectation instead of checking it")
    foreign = sub.add_parser("no-managed", help="hooks.json carries no managed hook commands")
    foreign.add_argument("--hooks-json", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "source":
        managed = managed_commands(hook_commands(args.template.read_text(encoding="utf-8")))
        missing = [event for event in REQUIRED_EVENTS if event not in managed]
        if missing:
            print(f"template does not register: {missing}", file=sys.stderr)
            return 1
        return 0
    if args.command == "compare":
        template_text = args.template.read_text(encoding="utf-8")
        config_text = args.config.read_text(encoding="utf-8")
        expected = managed_commands(hook_commands(template_text))
        actual = managed_commands(hook_commands(config_text))
        if expected != actual:
            print(json.dumps({"expected": expected, "actual": actual}, sort_keys=True), file=sys.stderr)
            return 1
        # A hook whose matcher changed is still registered, but the host may never run it.
        expected_matchers = registration_check.managed_matchers(registration_check.hook_groups(template_text))
        actual_matchers = registration_check.managed_matchers(registration_check.hook_groups(config_text))
        if expected_matchers != actual_matchers:
            print(json.dumps({"expected_matchers": expected_matchers, "actual_matchers": actual_matchers}, sort_keys=True), file=sys.stderr)
            return 1
        return 0
    if args.command == "expected":
        document = {
            "schema_version": 1,
            "source": "dhf/adapters/codex/config.hooks.toml",
            "note": "Generated by scripts/hook_registration.py expected --write. dhf/adapters/codex/hooks/registration_check.py compares ~/.codex/config.toml with this at session start.",
            "managed": managed_commands(hook_commands(args.template.read_text(encoding="utf-8"))),
            "matchers": registration_check.managed_matchers(registration_check.hook_groups(args.template.read_text(encoding="utf-8"))),
        }
        text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        if args.write:
            args.output.write_text(text, encoding="utf-8")
            return 0
        if not args.output.exists() or args.output.read_text(encoding="utf-8") != text:
            print(f"{args.output} is stale; run: python3 scripts/hook_registration.py expected --template {args.template} --output {args.output} --write", file=sys.stderr)
            return 1
        return 0
    if not args.hooks_json.exists():
        return 0
    stale = hooks_json_managed_commands(args.hooks_json.read_text(encoding="utf-8"))
    if stale:
        print(f"hooks.json still registers managed hooks: {stale}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
