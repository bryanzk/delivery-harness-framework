#!/usr/bin/env python3
"""SessionStart hook of the Codex adapter: give a new session the state of the workspace.

The rules are in the core (`dhf/core/bearing.py`); a verbatim copy of that file
is next to this one and is run from source. This file holds what only this
host has: the payload, the place of the receipt under the Codex home, the time
budget of this host's session start, and the shape of the answer.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


BUDGET_SECONDS = 0.18


def _load_core():
    """Run the core copy next to this file from its source, never from a bytecode cache."""
    import types

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bearing.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("dhf_bearing")
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def load_payload() -> dict[str, Any]:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def codex_home() -> Path:
    if os.environ.get("CODEX_HOME"):
        return Path(os.environ["CODEX_HOME"]).expanduser()
    return Path.home() / ".codex"


def main() -> int:
    try:
        payload = load_payload()
        context = _load_core().run(payload.get("cwd"), codex_home() / "harness", BUDGET_SECONDS)
        if context is None:
            return 0
        response = {
            "continue": True,
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context,
            },
        }
        json.dump(response, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
