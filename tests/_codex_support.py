"""Helpers for the tests of the Codex adapter. Standard library only."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from _support import ROOT, require, run_with_input

CODEX = ROOT / "dhf" / "adapters" / "codex"
HOOKS_FRAGMENT = CODEX / "config.hooks.toml"
HARNESS_GUARD = CODEX / "hooks" / "harness_guard.py"
TASK_STATE = CODEX / "hooks" / "task_state.py"
HARNESS_OBSERVER = CODEX / "hooks" / "harness_observer.py"
SESSION_BEARING = CODEX / "hooks" / "session_bearing.py"
COMPACTION_PROBE = CODEX / "hooks" / "compaction_probe.py"
COMPACTION_RECORDER = CODEX / "hooks" / "compaction_recorder.py"
CONTEXT_METER = CODEX / "hooks" / "context_meter.py"
CODEX_TASK = CODEX / "bin" / "codex-task"
HOOK_REGISTRATION = ROOT / "scripts" / "hook_registration.py"


def load_registration_check():
    """The module that reads hook registration. It runs on Python 3.9, which has no tomllib."""
    sys.path.insert(0, str(CODEX / "hooks"))
    try:
        return __import__("registration_check")
    finally:
        sys.path.pop(0)


def load_source_hooks():
    """The hook registration of the fragment, as {"hooks": {event: [{"matcher": ..., "hooks": [{"command": ...}]}]}}."""
    groups = load_registration_check().hook_groups(HOOKS_FRAGMENT.read_text(encoding="utf-8"))
    return {"hooks": {event: [{"matcher": group["matcher"], "hooks": [{"command": command} for command in group["commands"]]}
                              for group in items] for event, items in groups.items()}}


def _harness_guard_test_env(tmp_path):
    runtime_dir = tmp_path / ".codex" / "runtime"
    runtime_dir.mkdir(parents=True)
    (runtime_dir / "tool-policy.json").write_text(
        (CODEX / "runtime" / "tool-policy.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["CODEX_HOME"] = str(tmp_path / ".codex")
    env.pop("CODEX_HARNESS_PHASE", None)
    return env


def _run_harness_guard(payload, env):
    code, out, err = run_with_input(
        [sys.executable, str(HARNESS_GUARD)],
        json.dumps(payload),
        env=env,
    )
    require(code == 0, f"guard run failed: {err or out}")
    return json.loads(out)


def _marker_transcript_path(codex_home, session_id, day="2026/08/04"):
    path = codex_home / "sessions" / Path(day) / f"rollout-fixture-{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_marker_transcript(
    path,
    *,
    session_id,
    root_session_id=None,
    cwd,
    thread_source="user",
    source=None,
    messages=None,
    prefix_events=None,
):
    meta = {
        "type": "session_meta",
        "payload": {
            "id": session_id,
            "session_id": root_session_id or session_id,
            "cwd": str(cwd),
            "thread_source": thread_source,
        },
    }
    if source is not None:
        meta["payload"]["source"] = source
    events = [meta]
    events.extend(prefix_events or [])
    for content, confirmed in messages or []:
        if isinstance(content, str):
            content = [{"type": "input_text", "text": content}]
        events.append(
            {
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": content},
            }
        )
        if confirmed:
            events.append({"type": "event_msg", "payload": {"type": "user_message"}})
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    return path
