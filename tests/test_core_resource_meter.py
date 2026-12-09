from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from _support import ROOT

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import resource_meter as meter
    import state_records
finally:
    sys.path.pop(0)

meter.state_records = state_records
T0 = datetime(2026, 12, 9, 13, 0, tzinfo=timezone.utc)
SID = "session-1"


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


class CoreResourceMeterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name).resolve()
        self.root = root / "meter"
        self.state = root / "task-state"
        self.repo = root / "repo"
        (self.repo / ".git").mkdir(parents=True)

    def run_event(self, event, minutes, **kwargs):
        kwargs.setdefault("session_id", SID)
        return meter.run(event, meter_root=self.root, now=at(minutes), **kwargs)

    def budget(self, total_minutes, created_minutes_ago, now_minutes):
        created = at(now_minutes - created_minutes_ago)
        ends = created + timedelta(minutes=total_minutes)
        now = at(now_minutes)
        if now >= ends + meter.BUDGET_DISPLAY_AFTER_END:
            return None
        return {"budget_seconds": total_minutes * 60, "created_at": created, "ends_at": ends,
                "state": "running" if now < ends else "ended"}

    def snapshot(self, minutes, tokens=82300, window=200000, percent=None, valid=True):
        meter.write_snapshot(self.root, SID, input_tokens=tokens, window_tokens=window, autocompact_percent=percent,
                             valid=valid, source="host statusline", now=at(minutes))

    # --- rendering ---

    def test_no_budget_renders_no_source_and_no_invented_number(self):
        text = self.run_event("start", 0, reason="startup")
        self.assertIn("- time_budget=none set [no source]", text)
        self.assertIn("- context_input=unknown [no source]", text)
        numbers = [line for line in text.splitlines()[1:] if re.search(r"\d", line)]
        self.assertEqual(len(numbers), 1, text)
        self.assertTrue(numbers[0].startswith("- elapsed=0m wall time since "), text)
        self.assertTrue(numbers[0].endswith("idle time included [computed now]"))
        for word in ("hurry", "must", "should", "IMPORTANT", "quickly"):
            self.assertNotIn(word, text)

    def test_running_budget(self):
        text = self.run_event("start", 52, reason="startup", budget=self.budget(90, 52, 52))
        line = [item for item in text.splitlines() if item.startswith("- time_budget=")][0]
        self.assertIn("time_budget=90m from ", line)
        self.assertIn(", 38m left, ends ", line)
        self.assertIn("nothing enforces it; applies to this workspace [owner record, ", line)

    def test_ended_budget_and_expiry(self):
        text = self.run_event("start", 0, reason="startup", budget=self.budget(90, 102, 0))
        self.assertIn("time_budget=90m ended 12m ago; nothing enforces it [owner record, ", text)
        self.assertIsNone(self.budget(90, 151, 0), "61 minutes after the end the record is gone")

    def test_durations(self):
        self.assertEqual(meter.format_duration(47 * 60), "47m")
        self.assertEqual(meter.format_duration(130 * 60), "2h 10m")
        self.assertEqual(meter.format_duration(120 * 60), "2h")
        self.assertEqual(meter.format_duration(51 * 3600), "2d 3h")
        self.assertEqual(meter.parse_duration("90m"), timedelta(minutes=90))
        self.assertEqual(meter.parse_duration("2h"), timedelta(hours=2))
        for bad in ("4m", "25h", "90", "1d", "-5m", "", None):
            self.assertIsNone(meter.parse_duration(bad), bad)

    def test_origin_on_earlier_day_has_a_date(self):
        self.run_event("start", 0, reason="startup")
        text = self.run_event("prompt", 60 * 26)
        origin = meter.clock_text(T0, at(60 * 26))
        self.assertRegex(origin, r"^\d\d-\d\d \d\d:\d\d$")
        self.assertIn(f"since {origin}, when DHF first saw this session", text)
        self.assertIn("elapsed=26h wall time", text)

    def test_resume_line_only_at_resume(self):
        self.run_event("start", 0, reason="startup")
        text = self.run_event("start", 300, reason="resume", resume={"idle_seconds": 3 * 3600 + 600, "resent_tokens": 61200})
        self.assertIn("- resumed: last response was 3h 10m ago; tokens re-sent at resume=61,200 [host, at resume]", text)
        later = self.run_event("prompt", 311)
        self.assertNotIn("resumed", later)

    # --- cadence ---

    def test_throttle(self):
        self.run_event("start", 0, reason="startup")
        self.assertIsNone(self.run_event("prompt", 0.1), "no duplicate after the start")
        self.assertIsNone(self.run_event("batch", 3), "three minutes after the last block")
        text = self.run_event("batch", 10)
        self.assertIn("elapsed=10m", text)
        self.assertNotIn("none set", text, "unknown lines appear only at a start")
        self.assertNotIn("context_input=unknown", text)

    def test_budget_change_injects_before_interval(self):
        self.run_event("start", 0, reason="startup", budget=self.budget(30, 0, 0))
        self.assertIsNone(self.run_event("batch", 5, budget=self.budget(30, 5, 5)))
        text = self.run_event("batch", 31, budget=self.budget(30, 31, 31))
        self.assertIsNotNone(text)
        self.assertIn("ended 1m ago", text)
        gone = self.run_event("batch", 32, budget=None)
        self.assertIn("- time_budget=none set [no source]", gone, "the model learns that the budget is gone")

    def test_replaced_budget_injects_before_interval(self):
        self.run_event("start", 0, reason="startup", budget=self.budget(90, 0, 0))
        text = self.run_event("batch", 1, budget=self.budget(5, 0, 1))
        self.assertIsNotNone(text, "a replaced budget is a change")
        self.assertIn("time_budget=5m from ", text)
        self.assertIsNone(self.run_event("batch", 2, budget=self.budget(5, 1, 2)))

    def test_subagent(self):
        self.run_event("start", 0, reason="startup")
        self.snapshot(0.5)
        text = self.run_event("subagent_start", 1, agent_id="agent-a")
        self.assertIn("time_budget=none set", text)
        self.assertNotIn("context_input", text, "a sub-agent has its own context window")
        self.assertIsNone(self.run_event("subagent_start", 4, agent_id="agent-a"), "a teammate message within the interval")
        self.assertIsNone(self.run_event("batch", 5, agent_id="agent-a"))
        later = self.run_event("batch", 12, agent_id="agent-a")
        self.assertNotIn("context_input", later)

    def test_subagent_stop_rules(self):
        self.run_event("start", 0, reason="startup")
        self.assertIsNone(self.run_event("subagent_stop", 1))
        self.assertIsNone(self.run_event("subagent_stop", 1, agent_id="internal"))
        self.assertFalse((self.root / SID / "internal.json").exists(), "a stop without a start writes nothing")
        self.assertFalse((self.root / SID / "main.json").read_text().count("stopped_at"))
        self.run_event("subagent_start", 2, agent_id="agent-a")
        self.assertIsNone(self.run_event("subagent_stop", 3, agent_id="agent-a"))
        state = json.loads((self.root / SID / "agent-a.json").read_text())
        self.assertTrue(state["stopped_at"])

    # --- snapshot freshness ---

    def test_fresh_snapshot_and_autocompact_clause(self):
        self.run_event("start", 0, reason="startup")
        self.snapshot(9.5, percent=47.2)
        text = self.run_event("prompt", 10)
        self.assertIn("context_input=82,300 of 200,000 tokens in the model window; host reports 47% used of its auto-compact window (of the model window when auto-compaction is off) "
                      "[host statusline, observed ", text)
        self.snapshot(20.5)
        text = self.run_event("prompt", 21)
        self.assertIn("; auto-compact threshold not shown by this meter [host statusline", text)

    def test_stale_or_other_snapshots_are_not_shown(self):
        self.run_event("start", 0, reason="startup")
        self.snapshot(0)
        text = self.run_event("prompt", 11)
        self.assertNotIn("context_input", text, "older than ten minutes")
        meter.write_snapshot(self.root, "other", input_tokens=5, window_tokens=10, autocompact_percent=None,
                             valid=True, source="x", now=at(21))
        self.assertNotIn("context_input", self.run_event("prompt", 22), "another session's snapshot")

    def test_snapshot_before_compaction_is_not_fresh(self):
        self.run_event("start", 0, reason="startup")
        self.snapshot(5, tokens=180000)
        text = self.run_event("start", 6, reason="compact")
        self.assertIn("context_input=unknown [no source]", text)
        self.assertNotIn("180,000", text)

    def test_reset_snapshot_is_not_fresh(self):
        self.run_event("start", 0, reason="startup")
        self.snapshot(1, tokens=0)
        self.assertIn("context_input=unknown", self.run_event("start", 2, reason="resume"))
        self.snapshot(3, valid=False)
        self.assertIn("context_input=unknown", self.run_event("start", 4, reason="resume"))

    def test_snapshot_while_subagent_runs_is_not_fresh(self):
        self.run_event("start", 0, reason="startup")
        self.run_event("subagent_start", 1, agent_id="agent-a")
        self.snapshot(2)
        self.assertNotIn("82,300", self.run_event("prompt", 11))
        self.run_event("subagent_stop", 12, agent_id="agent-a")
        self.snapshot(13)
        self.assertIn("82,300", self.run_event("prompt", 22))
        # A resumed sub-agent runs again.
        self.run_event("subagent_start", 23, agent_id="agent-a")
        self.snapshot(24)
        self.assertNotIn("82,300", self.run_event("prompt", 33))

    def test_resume_keeps_earlier_run_excluded(self):
        self.run_event("start", 0, reason="startup")
        self.run_event("subagent_start", 1, agent_id="agent-a")
        self.snapshot(2)
        self.run_event("subagent_stop", 3, agent_id="agent-a")
        self.run_event("subagent_start", 5, agent_id="agent-a")
        self.run_event("subagent_stop", 6, agent_id="agent-a")
        self.assertNotIn("82,300", self.run_event("batch", 10), "the snapshot of the first run stays excluded")

    def test_open_subagent_from_earlier_process_is_closed_at_resume_not_compact(self):
        self.run_event("start", 0, reason="startup")
        self.run_event("subagent_start", 1, agent_id="agent-a")
        self.run_event("start", 2, reason="compact")
        self.assertFalse(json.loads((self.root / SID / "agent-a.json").read_text()).get("stopped_at"))
        self.run_event("start", 3, reason="resume")
        self.assertTrue(json.loads((self.root / SID / "agent-a.json").read_text()).get("stopped_at"))
        self.snapshot(4)
        self.assertIn("82,300", self.run_event("prompt", 14))

    # --- state and failure ---

    def test_bad_ids_write_nothing(self):
        for session_id, agent_id in (("../x", None), ("a/b", None), ("", None), (SID, "../x"), (SID, "a b")):
            self.assertIsNone(meter.run("start", meter_root=self.root, session_id=session_id, agent_id=agent_id,
                                        reason="startup", now=T0))
        self.assertFalse(self.root.exists() and any(self.root.rglob("*")))
        self.assertFalse(meter.write_snapshot(self.root, "../x", input_tokens=1, window_tokens=2,
                                              autocompact_percent=None, valid=True, source="x"))

    def test_corrupt_state(self):
        self.run_event("start", 0, reason="startup")
        (self.root / SID / "clock.json").write_text("{", encoding="utf-8")
        (self.root / SID / "main.json").write_text("[]", encoding="utf-8")
        text = self.run_event("prompt", 5)
        self.assertIn("- elapsed=unknown [no source]", text)
        self.assertEqual((self.root / SID / "clock.json").read_text(), "{", "only a start rewrites the clock")
        text = self.run_event("start", 6, reason="resume")
        self.assertIn("elapsed=0m wall time since", text, "a restarted clock shows its new origin")

    def test_unknown_event(self):
        self.assertIsNone(self.run_event("Stop", 0))

    def test_concurrent_keys(self):
        self.run_event("start", 0, reason="startup")
        threads = [threading.Thread(target=self.run_event, args=("subagent_start", 1), kwargs={"agent_id": f"agent-{n}"})
                   for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for n in range(8):
            self.assertTrue(json.loads((self.root / SID / f"agent-{n}.json").read_text())["last_injected_at"])

    def test_prune(self):
        self.run_event("start", 0, reason="startup", session_id="old")
        old = (T0 - timedelta(days=8)).timestamp()
        for path in [self.root / "old", *(self.root / "old").iterdir()]:
            os.utime(path, (old, old))
        self.run_event("start", 0, reason="startup")
        self.assertFalse((self.root / "old").exists())
        self.assertTrue((self.root / SID).exists())

    # --- owner records ---

    def test_owner_records(self):
        cwd = str(self.repo)
        self.assertEqual(meter.write_budget(self.state, cwd, "4m", "T")[1], "INVALID_ARGUMENT")
        self.assertEqual(meter.write_budget(self.state, cwd, "90m", "bad reason")[1], "INVALID_ARGUMENT")
        record, reason = meter.write_budget(self.state, cwd, "90m", "T-1")
        self.assertEqual(reason, "BUDGET_SET")
        status = meter.budget_status(self.state, cwd)
        self.assertEqual((status["budget_seconds"], status["state"]), (5400, "running"))
        self.assertIsNone(meter.budget_status(self.state, cwd, now=datetime.now(timezone.utc) + timedelta(minutes=151)))
        self.assertEqual(meter.clear_budget(self.state, cwd, "T-2")[1], "BUDGET_CLEARED")
        self.assertIsNone(meter.budget_status(self.state, cwd))
        self.assertTrue(meter.meter_enabled(self.state, cwd))
        self.assertEqual(meter.write_switch(self.state, cwd, False, "T-3")[1], "METER_OFF")
        self.assertFalse(meter.meter_enabled(self.state, cwd))
        self.assertEqual(meter.write_switch(self.state, cwd, True, "T-4")[1], "METER_ON")
        self.assertTrue(meter.meter_enabled(self.state, cwd))
        meter.switch_path(self.state, cwd).parent.mkdir(parents=True, exist_ok=True)
        meter.switch_path(self.state, cwd).write_text("{", encoding="utf-8")
        self.assertFalse(meter.meter_enabled(self.state, cwd), "an unreadable switch keeps the meter silent")
        events = [json.loads(line)["event"] for line in (self.state / "audit.jsonl").read_text().splitlines()]
        self.assertEqual(events, ["budget", "budget-clear", "meter", "meter"])

    def test_core_has_no_host_vocabulary(self):
        source = (ROOT / "dhf" / "core" / "resource_meter.py").read_text(encoding="utf-8")
        for word in ("SessionStart", "SubagentStart", "SubagentStop", "PostToolBatch", "UserPromptSubmit",
                     "current_usage", "total_input_tokens", "context_window", "CLAUDE", "codex"):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
