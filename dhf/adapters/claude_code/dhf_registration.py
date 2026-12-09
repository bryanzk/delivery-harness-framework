#!/usr/bin/env python3
"""What this adapter installs, and whether a repository still registers it.

Used by the bearing hook (a report at session start) and by `dhf-task status`.
Both run this file from source. Standard library only; Python 3.9.
"""
from __future__ import annotations

import os
from typing import Any

FRAGMENT_NAME = "dhf_settings.fragment.json"
# Files of this adapter under .claude/hooks/ of a repository.
REPOSITORY_FILES = (
    "dhf_guard.py",
    "dhf_observer.py",
    "dhf_evidence_records.py",
    "dhf_bearing.py",
    "dhf_bearing_core.py",
    "dhf_registration.py",
    "dhf_state_records.py",
    "dhf_thread_notes.py",
    "dhf_command_rule.py",
    "dhf_meter.py",
    "dhf_resource_meter.py",
    FRAGMENT_NAME,
)
# Files of this adapter under dhf/ of the user's configuration directory.
USER_FILES = (
    "bin/dhf-task", "bin/dhf_state_records.py", "bin/dhf_thread_notes.py",
    "bin/dhf_evidence_records.py", "bin/dhf_registration.py", "bin/dhf_resource_meter.py",
    "bin/dhf-meter-statusline", "runtime/action-registry.json",
)


def hook_file(hook: Any) -> str:
    command = str(hook.get("command", "")) if isinstance(hook, dict) else ""
    return os.path.basename(command.rstrip('"')) or "unknown"


def hooks_disabled(settings: Any) -> bool:
    """`disableAllHooks` is the owner's switch for every hook."""
    return isinstance(settings, dict) and settings.get("disableAllHooks") is True


def registration_state(settings: Any, fragment: Any, disabled: bool = False) -> list:
    """One entry for each registration of the fragment: is it in the settings?

    An entry has `event`, `matcher`, `hook`, and `state`. The state is `on`,
    `missing`, or, when the owner turned every hook off, `off`.
    """
    if not isinstance(fragment, dict) or not isinstance(fragment.get("hooks"), dict):
        return []
    if not isinstance(settings, dict):
        settings = {}
    disabled = disabled or hooks_disabled(settings)
    registered = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    entries = []
    for event in sorted(fragment["hooks"]):
        groups = fragment["hooks"][event] if isinstance(fragment["hooks"][event], list) else []
        present = registered.get(event) if isinstance(registered.get(event), list) else []
        for group in groups:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher")
            for hook in group.get("hooks") or []:
                found = any(
                    isinstance(other, dict) and other.get("matcher") == matcher
                    and isinstance(other.get("hooks"), list) and hook in other["hooks"]
                    for other in present
                )
                entries.append({
                    "event": event,
                    "matcher": matcher if matcher is not None else "(none)",
                    "hook": hook_file(hook),
                    "state": "off" if disabled else ("on" if found else "missing"),
                })
    return entries
