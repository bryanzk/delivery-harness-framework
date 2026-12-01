#!/usr/bin/env python3
"""SessionStart check: does config.toml still register the DHF hooks that were installed?

The Guard blocks structured edits of config.toml, but Codex itself and the
owner's hook toggles write that file, so it cannot be made read-only. This hook
only detects: at session start it compares the managed hook commands registered
in `~/.codex/config.toml` with `~/.codex/runtime/hook-registration.json`, which
is installed from the adapter. A difference is reported to the session
and recorded in `~/.codex/harness/registration-check.json`; nothing is blocked
or repaired. Hooks the owner turned off in `[hooks.state]` are still registered
and do not count as a difference.

The parsing below is also the implementation behind scripts/hook_registration.py.
Python 3.9 standard library only; the check prints nothing when registration
matches.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

MANAGED_HOOK_DIR = "/.codex/hooks/"
EXPECTED_NAME = "hook-registration.json"
RECEIPT_NAME = "registration-check.json"
_PART = r'(?:[A-Za-z0-9_-]+|"(?:[^"\\]|\\.)*")'
_EVENT_HEADER = re.compile(r"^\[\[\s*(" + _PART + r")\s*\.\s*(" + _PART + r")\s*\]\]\s*(?:#.*)?$")
_HOOK_HEADER = re.compile(r"^\[\[\s*(" + _PART + r")\s*\.\s*(" + _PART + r")\s*\.\s*(" + _PART + r")\s*\]\]\s*(?:#.*)?$")
_COMMAND = re.compile(r'^(?:command|"command")\s*=\s*("(?:[^"\\]|\\.)*")\s*(?:#.*)?$')
_MATCHER = re.compile(r'^(?:matcher|"matcher")\s*=\s*("(?:[^"\\]|\\.)*")\s*(?:#.*)?$')


def _key(part: str) -> str:
    return json.loads(part) if part.startswith('"') else part


def hook_commands(config_text: str) -> dict:
    """Return event -> groups -> commands in file order."""
    return {event: [group["commands"] for group in groups] for event, groups in hook_groups(config_text).items()}


def hook_groups(config_text: str) -> dict:
    """Return event -> groups, each {"matcher": str or None, "commands": [...]}, in file order.

    With tomllib (Python 3.11+) the parsed TOML decides, so every valid
    spelling counts. The registered interpreter is Python 3.9, so the line scan
    also reads the spellings a TOML writer produces: bare or quoted table and key
    names (`[["hooks"."SessionStart"]]`, `"command" = ...`).
    """
    try:
        import tomllib
    except ImportError:
        tomllib = None
    if tomllib is not None:
        try:
            hooks = tomllib.loads(config_text).get("hooks", {})
        except tomllib.TOMLDecodeError:
            hooks = None
        if isinstance(hooks, dict):
            events = {}
            for event, groups in hooks.items():
                if not isinstance(groups, list):
                    continue
                events[event] = [
                    {
                        "matcher": group.get("matcher") if isinstance(group.get("matcher"), str) else None,
                        "commands": [hook["command"] for hook in group.get("hooks", []) if isinstance(hook, dict) and isinstance(hook.get("command"), str)],
                    }
                    for group in groups
                    if isinstance(group, dict)
                ]
            return events
    return _hook_groups_by_line(config_text)


def _hook_commands_by_line(config_text: str) -> dict:
    return {event: [group["commands"] for group in groups] for event, groups in _hook_groups_by_line(config_text).items()}


def _hook_groups_by_line(config_text: str) -> dict:
    events: dict = {}
    current = None
    group = None
    for raw in config_text.splitlines():
        line = raw.strip()
        hook = _HOOK_HEADER.match(line)
        if hook and _key(hook.group(1)) == "hooks" and _key(hook.group(3)) == "hooks":
            groups = events.setdefault(_key(hook.group(2)), [])
            if not groups:
                groups.append({"matcher": None, "commands": []})
            current = groups[-1]["commands"]
            group = None
            continue
        event = _EVENT_HEADER.match(line)
        if event and _key(event.group(1)) == "hooks":
            group = {"matcher": None, "commands": []}
            events.setdefault(_key(event.group(2)), []).append(group)
            current = None
            continue
        if line.startswith("["):
            current = None
            group = None
            continue
        if group is not None:
            matcher = _MATCHER.match(line)
            if matcher:
                group["matcher"] = json.loads(matcher.group(1))
        if current is not None:
            command = _COMMAND.match(line)
            if command:
                current.append(json.loads(command.group(1)))
    return events


def is_managed(command: str) -> bool:
    return MANAGED_HOOK_DIR in command


def managed_commands(events: dict) -> dict:
    """Flatten to event -> managed commands, dropping events with none."""
    managed = {}
    for event, groups in events.items():
        commands = [command for group in groups for command in group if is_managed(command)]
        if commands:
            managed[event] = commands
    return managed


def managed_matchers(groups_by_event: dict) -> dict:
    """event -> [[matcher, command], ...] for managed commands: the matcher decides whether the hook fires."""
    pairs = {}
    for event, groups in groups_by_event.items():
        found = [[group["matcher"], command] for group in groups for command in group["commands"] if is_managed(command)]
        if found:
            pairs[event] = found
    return pairs


def compare(expected: dict, actual: dict) -> dict:
    """Commands missing from the runtime registration, and managed commands it adds."""
    missing = {}
    unexpected = {}
    for event in sorted(set(expected) | set(actual)):
        want = list(expected.get(event, []))
        have = list(actual.get(event, []))
        lost = [command for command in want if command not in have]
        extra = [command for command in have if command not in want]
        if lost:
            missing[event] = lost
        if extra:
            unexpected[event] = extra
        if not lost and not extra and want != have:
            unexpected.setdefault(event, []).append("order changed")
    return {"missing": missing, "unexpected": unexpected}


def codex_home() -> str:
    return os.path.expanduser(os.environ.get("CODEX_HOME") or os.path.join("~", ".codex"))


def check(home: str) -> dict:
    """Return the check result; never raises for missing or unreadable files."""
    try:
        with open(os.path.join(home, "runtime", EXPECTED_NAME), encoding="utf-8") as handle:
            document = json.load(handle)
        expected = document["managed"]
        if not isinstance(expected, dict):
            raise ValueError("managed must be an object")
    except FileNotFoundError:
        return {"status": "no_expectation"}
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "expectation_unreadable"}
    try:
        with open(os.path.join(home, "config.toml"), encoding="utf-8") as handle:
            groups = hook_groups(handle.read())
        actual = managed_commands({event: [group["commands"] for group in items] for event, items in groups.items()})
    except FileNotFoundError:
        return {"status": "config_missing", "missing": expected, "unexpected": {}}
    except (OSError, UnicodeDecodeError):
        return {"status": "config_unreadable"}
    difference = compare(expected, actual)
    matchers = {}
    expected_matchers = document.get("matchers")
    if isinstance(expected_matchers, dict):
        actual_matchers = managed_matchers(groups)
        for event, pairs in sorted(expected_matchers.items()):
            have = {command: matcher for matcher, command in actual_matchers.get(event, [])}
            changed = [f"{command} (expected {want!r}, found {have[command]!r})" for want, command in pairs if command in have and have[command] != want]
            if changed:
                matchers[event] = changed
    status = "mismatch" if difference["missing"] or difference["unexpected"] or matchers else "match"
    return {"status": status, **difference, "matchers": matchers}


def _write_receipt(home: str, result: dict) -> None:
    directory = os.path.join(home, "harness")
    if not os.path.isdir(directory):
        return
    local = time.localtime()
    offset = time.strftime("%z", local) or "+0000"
    receipt = dict(result, schema_version=1, checked_at=time.strftime("%Y-%m-%dT%H:%M:%S", local) + offset[:3] + ":" + offset[3:])
    temporary = os.path.join(directory, ".%s.%d" % (RECEIPT_NAME, os.getpid()))
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(receipt, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, os.path.join(directory, RECEIPT_NAME))
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def render(result: dict) -> str:
    lines = [
        "DHF hook registration check: ~/.codex/config.toml does not register the DHF hooks that were installed.",
        "Tell the owner in your first reply. Do not edit config.toml yourself.",
        "Owner: in a checkout of the DHF repository, copy the missing [[hooks.*]] blocks from"
        " dhf/adapters/codex/config.hooks.toml into ~/.codex/config.toml, then check with"
        " `python3 scripts/hook_registration.py compare --template dhf/adapters/codex/config.hooks.toml --config ~/.codex/config.toml`.",
    ]
    if result.get("status") == "config_missing":
        lines.append("- config.toml is missing.")
    for event, commands in sorted(result.get("missing", {}).items()):
        lines.append(f"- missing on {event}: " + ", ".join(commands))
    for event, commands in sorted(result.get("unexpected", {}).items()):
        lines.append(f"- not in the installed registration, on {event}: " + ", ".join(commands))
    for event, changes in sorted(result.get("matchers", {}).items()):
        lines.append(f"- matcher changed on {event}: " + ", ".join(changes))
    return "\n".join(lines)


def main() -> int:
    try:
        sys.stdin.read()
    except OSError:
        pass
    home = codex_home()
    try:
        result = check(home)
    except Exception:
        result = {"status": "error"}
    try:
        _write_receipt(home, result)
    except Exception:
        pass
    if result.get("status") in {"mismatch", "config_missing"}:
        response = {
            "continue": True,
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": render(result)},
        }
        json.dump(response, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
