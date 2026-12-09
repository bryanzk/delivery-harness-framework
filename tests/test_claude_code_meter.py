from __future__ import annotations

import ast
import json
import os
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, load_script, run, run_at_terminal, run_with_input

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
METER = ADAPTER_DIR / "dhf_meter.py"
STATUSLINE = ADAPTER_DIR / "bin" / "dhf-meter-statusline"
DHF_TASK = ADAPTER_DIR / "bin" / "dhf-task"
EVENTS = ("SessionStart", "SubagentStart", "SubagentStop", "UserPromptSubmit", "PostToolBatch")


@unittest.skipUnless(os.name == "posix", "the owner's command needs a POSIX terminal")
class ClaudeCodeMeterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        root = Path(self._tmp.name).resolve()
        self.home = root / "home"
        self.claude_home = self.home / ".claude"
        self.claude_home.mkdir(parents=True)
        self.repo = root / "repo"
        self.repo.mkdir()
        run(["git", "init", "-q", str(self.repo)], cwd=root)
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE", "DHF_METER_TEST", "DHF_METER_INTERVAL_SECONDS")}
        self.env["HOME"] = str(self.home)
        self.env["CLAUDE_PROJECT_DIR"] = str(self.repo)
        self.meter_root = self.claude_home / "dhf" / "meter"

    def hook(self, payload, env=None, raw=None):
        text = raw if raw is not None else json.dumps(payload)
        return run_with_input([sys.executable, str(METER)], text, cwd=self.repo, env=env or self.env)

    def event(self, name, session="s-1", **fields):
        return self.hook({"hook_event_name": name, "session_id": session, "cwd": str(self.repo), **fields})

    def context(self, out):
        data = json.loads(out)
        return data["hookSpecificOutput"]["hookEventName"], data["hookSpecificOutput"]["additionalContext"]

    def owner(self, *args):
        return run_at_terminal([sys.executable, str(DHF_TASK), *args], self.repo, self.env)

    def files(self):
        """Files under the Claude configuration directory. macOS system Python caches its own bytecode under
        ~/Library/Caches/com.apple.python, which is the interpreter's, not the hook's."""
        return sorted(str(path.relative_to(self.home)) for path in self.claude_home.rglob("*") if path.is_file())

    # --- registration and source rules ---

    def test_fragment_registers_meter_for_five_events(self):
        hooks = json.loads((ADAPTER_DIR / "settings.fragment.json").read_text(encoding="utf-8"))["hooks"]
        for event in EVENTS:
            groups = hooks[event]
            self.assertEqual(len(groups), 1, event)
            self.assertNotIn("matcher", groups[0])
            meter = groups[0]["hooks"][-1]
            self.assertIn(".claude/hooks/dhf_meter.py", meter["command"])
            self.assertEqual(meter["timeout"], 5)
            self.assertNotIn("onFailure", meter)
        self.assertIn("dhf_bearing.py", hooks["SessionStart"][0]["hooks"][0]["command"], "the bearing hook stays first")
        installer = load_script("install_claude_code_guard")
        self.assertIn(".claude/hooks/dhf_meter.py", installer.MANAGED_MARKS)
        bundle = load_script("build_guard_bundle")
        self.assertIn((Path("dhf/core/resource_meter.py"), Path("dhf/adapters/claude_code/dhf_resource_meter.py")), bundle.MODULE_COPIES)
        self.assertEqual((ADAPTER_DIR / "dhf_resource_meter.py").read_bytes(), (ROOT / "dhf" / "core" / "resource_meter.py").read_bytes())

    def test_source_rules(self):
        for path in (METER, STATUSLINE):
            source = path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(path), feature_version=(3, 9))
            for word in ("spec_from_file_location", "exec_module", "import_module", "CODEX_HOME", "transcript_path"):
                self.assertNotIn(word, source, f"{path.name}: {word}")

    # --- the hook ---

    def test_start_then_prompt(self):
        code, out, err = self.event("SessionStart", source="startup")
        self.assertEqual((code, err), (0, ""))
        name, text = self.context(out)
        self.assertEqual(name, "SessionStart")
        self.assertTrue(text.startswith("DHF resource meter (as of "))
        self.assertIn("- time_budget=none set [no source]", text)
        self.assertIn("- context_input=unknown [no source]", text)
        self.assertEqual(self.event("UserPromptSubmit", prompt="hi"), (0, "", ""), "no duplicate right after the start")

    def test_prompt_without_prior_state(self):
        code, out, err = self.event("UserPromptSubmit", prompt="hi")
        self.assertEqual((code, err), (0, ""))
        name, text = self.context(out)
        self.assertEqual(name, "UserPromptSubmit")
        self.assertIn("elapsed=0m", text)

    def test_resume_fields(self):
        self.event("SessionStart", source="startup")
        _, text = self.context(self.event("SessionStart", source="resume", context_tokens=61200, seconds_since_last_response=600)[1])
        self.assertIn("- resumed: last response was 10m ago; tokens re-sent at resume=61,200 [host, at resume]", text)

    def test_probe_interval_only_in_test_mode(self):
        env = dict(self.env, DHF_METER_INTERVAL_SECONDS="1")
        self.hook({"hook_event_name": "SessionStart", "session_id": "s-1", "source": "startup"}, env=env)
        time.sleep(1.1)
        self.assertEqual(self.hook({"hook_event_name": "PostToolBatch", "session_id": "s-1", "tool_calls": []}, env=env)[1], "")
        env["DHF_METER_TEST"] = "1"
        out = self.hook({"hook_event_name": "PostToolBatch", "session_id": "s-1", "tool_calls": []}, env=env)[1]
        self.assertIn("elapsed=", self.context(out)[1])

    def test_subagent_events(self):
        self.event("SessionStart", source="startup")
        name, text = self.context(self.event("SubagentStart", agent_id="a1", agent_type="Explore")[1])
        self.assertEqual(name, "SubagentStart")
        self.assertNotIn("context_input", text)
        self.assertEqual(self.event("SubagentStop", agent_id="a1"), (0, "", ""))
        self.assertEqual(self.event("SubagentStop"), (0, "", ""), "a stop without an agent id writes nothing")
        state = json.loads((self.meter_root / "s-1" / "a1.json").read_text())
        self.assertTrue(state["stopped_at"])

    def test_owner_budget_and_switch(self):
        code, out, err = run_with_input([sys.executable, str(DHF_TASK), "budget", "90m", "--reason", "T-1"], "", cwd=self.repo, env=self.env)
        self.assertEqual(code, 3, (out, err))
        audit = (self.claude_home / "dhf" / "task-state" / "audit.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(audit[-1])["command"], "budget")
        self.assertEqual(self.owner("budget", "90m", "--reason", "T-1")[0], 0)
        _, text = self.context(self.event("SessionStart", source="startup")[1])
        self.assertIn("time_budget=90m from ", text)
        self.assertRegex(text, r", (89|90)m left, ends ")
        self.assertIn("nothing enforces it; applies to this workspace [owner record, ", text)
        status = json.loads(run_with_input([sys.executable, str(DHF_TASK), "status", "--json"], "", cwd=self.repo, env=self.env)[1])
        self.assertEqual((status["meter"], status["budget"]["state"]), ("on", "running"))
        code, out, err = run_with_input([sys.executable, str(DHF_TASK), "meter", "off", "--reason", "T-2"], "", cwd=self.repo, env=self.env)
        self.assertEqual(code, 3)
        self.assertEqual(self.owner("meter", "off", "--reason", "T-2")[0], 0)
        before = self.files()
        self.assertEqual(self.event("SessionStart", source="startup", session="s-2"), (0, "", ""))
        self.assertEqual(self.files(), before, "off: no output and no state write")
        self.assertEqual(self.owner("meter", "on", "--reason", "T-3")[0], 0)
        self.assertNotEqual(self.event("SessionStart", source="startup", session="s-2")[1], "")

    def test_workspace_follows_project_dir_not_cwd(self):
        self.assertEqual(self.owner("budget", "2h", "--reason", "T-1")[0], 0)
        other = Path(self._tmp.name).resolve() / "elsewhere"
        other.mkdir()
        _, text = self.context(self.hook({"hook_event_name": "SessionStart", "session_id": "s-1", "source": "startup",
                                          "cwd": str(other)})[1])
        self.assertIn("time_budget=2h from ", text)

    def test_cloud_ignores_owner_records(self):
        self.assertEqual(self.owner("budget", "2h", "--reason", "T-1")[0], 0)
        self.assertEqual(self.owner("meter", "off", "--reason", "T-2")[0], 0)
        env = dict(self.env, CLAUDE_CODE_REMOTE="true")
        _, text = self.context(self.hook({"hook_event_name": "SessionStart", "session_id": "s-1", "source": "startup"}, env=env)[1])
        self.assertIn("- time_budget=none set [no source]", text)

    def test_bad_input(self):
        for raw in ("", "not json", "[]", json.dumps({"hook_event_name": "Stop", "session_id": "s"}),
                    json.dumps({"hook_event_name": "SessionStart", "session_id": "../x"}),
                    json.dumps({"hook_event_name": "SubagentStart", "session_id": "s", "agent_id": "../x"})):
            self.assertEqual(self.hook(None, raw=raw), (0, "", ""), raw)
        self.assertEqual(self.files(), [], "nothing written for bad input")

    def test_writes_only_under_meter(self):
        self.event("SessionStart", source="startup")
        self.event("SubagentStart", agent_id="a1")
        self.event("PostToolBatch", tool_calls=[])
        for path in self.files():
            self.assertTrue(path.startswith(".claude/dhf/meter/s-1/"), path)
        self.assertEqual(os.stat(self.meter_root / "s-1").st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(self.meter_root / "s-1" / "clock.json").st_mode & 0o777, 0o600)

    def test_hook_time(self):
        timings = []
        for index in range(7):
            started = time.perf_counter()
            self.event("UserPromptSubmit", session=f"p-{index}", prompt="x")
            timings.append(time.perf_counter() - started)
        self.assertLess(statistics.median(timings), 0.5, timings)

    # --- the statusline bridge ---

    def statusline(self, payload, *args, env=None):
        return run_with_input([sys.executable, str(STATUSLINE), *args], json.dumps(payload), cwd=self.repo, env=env or self.env)

    def payload(self, tokens=82300, version="2.1.340", percent=47.2, usage=True, session="s-1"):
        return {"session_id": session, "version": version, "cost": {"total_duration_ms": 47 * 60000},
                "context_window": {"total_input_tokens": tokens, "context_window_size": 200000,
                                   "used_percentage": percent,
                                   "current_usage": {"input_tokens": 300, "cache_read_input_tokens": tokens - 300} if usage else None}}

    def snapshot(self):
        return json.loads((self.meter_root / "s-1" / "statusline.json").read_text())

    def test_snapshot_written_and_line_printed(self):
        code, out, err = self.statusline(self.payload())
        self.assertEqual((code, out, err), (0, "ctx 82k/200k · 47m", ""))
        record = self.snapshot()
        self.assertEqual((record["input_tokens"], record["window_tokens"], record["autocompact_percent"], record["valid"]),
                         (82300, 200000, 47.2, True))
        self.event("SessionStart", source="startup")
        self.statusline(self.payload())
        env = dict(self.env, DHF_METER_TEST="1", DHF_METER_INTERVAL_SECONDS="1")
        time.sleep(1.1)
        out = self.hook({"hook_event_name": "UserPromptSubmit", "session_id": "s-1", "prompt": "x"}, env=env)[1]
        self.assertIn("context_input=82,300 of 200,000 tokens in the model window; host reports 47% used of its auto-compact window (of the model window when auto-compaction is off) "
                      "[host statusline, observed ", self.context(out)[1])

    def test_percentage_only_where_it_means_autocompact(self):
        self.statusline(self.payload(version="2.1.335"))
        self.assertIsNone(self.snapshot()["autocompact_percent"])
        self.statusline(self.payload(percent=None))
        self.assertIsNone(self.snapshot()["autocompact_percent"])
        self.statusline(self.payload(), env=dict(self.env, CLAUDE_CODE_REMOTE="true"))
        self.assertIsNone(self.snapshot()["autocompact_percent"])

    def test_reset_after_compaction(self):
        self.statusline(self.payload())
        self.statusline(self.payload(tokens=0, usage=False))
        self.assertFalse(self.snapshot()["valid"], "a figure with no API response behind it replaces the old one as a reset")
        self.statusline(self.payload())
        self.statusline(self.payload(usage=False))
        self.assertFalse(self.snapshot()["valid"])

    def test_then_passes_through(self):
        script = Path(self._tmp.name) / "mine.sh"
        script.write_text("#!/bin/sh\ncat >/dev/null\necho mine\n", encoding="utf-8")
        script.chmod(0o755)
        self.assertEqual(self.statusline(self.payload(), "--then", str(script)), (0, "mine", ""))
        self.assertTrue(self.snapshot()["valid"])

    def test_statusline_bad_input(self):
        self.assertEqual(run_with_input([sys.executable, str(STATUSLINE)], "nope", cwd=self.repo, env=self.env)[0], 0)
        self.statusline(self.payload(session="../x"))
        self.assertEqual(self.files(), [])

    # --- the installer ---

    def test_install_twice_one_meter_entry_per_event(self):
        for _ in range(2):
            code, out, err = install_claude_code(["--repo", str(self.repo), "--write", "--claude-home", self.claude_home], env=self.env)
            self.assertEqual(code, 0, (out, err))
        settings = json.loads((self.repo / ".claude" / "settings.json").read_text())
        for event in EVENTS:
            commands = [hook["command"] for group in settings["hooks"][event] for hook in group["hooks"]]
            self.assertEqual(sum("dhf_meter.py" in command for command in commands), 1, (event, commands))
        self.assertTrue((self.repo / ".claude" / "hooks" / "dhf_meter.py").is_file())
        self.assertTrue((self.repo / ".claude" / "hooks" / "dhf_resource_meter.py").is_file())


if __name__ == "__main__":
    unittest.main()
