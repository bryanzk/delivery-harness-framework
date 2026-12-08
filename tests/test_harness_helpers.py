from __future__ import annotations

import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from dhf.core.bearing import recover_bearing
from dhf.core.evidence_records import build_routine_event, build_tool_event


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "helpers"
HELPERS = ("recover", "report", "checkpoint", "checkpoint_contract", "requirements", "feedback", "agent_team")


class HarnessHelpersTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.repo = self.base / "repo"
        self.scripts = self.repo / "scripts"
        self.scripts.mkdir(parents=True)
        for helper in HELPERS:
            name = f"harness_{helper}.py"
            shutil.copyfile(ROOT / "scripts" / name, self.scripts / name)
        self.state = self.repo / "docs" / "harness-state.md"
        self.state.parent.mkdir()
        shutil.copyfile(FIXTURES / self.state.name, self.state)
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("CODEX_HARNESS_EVIDENCE_DIR", None)
        for key in ("HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME"):
            directory = self.base / key
            directory.mkdir()
            self.env[key] = str(directory)
        for arguments in (("init", "-q"), ("add", "."), ("-c", "user.name=Test", "-c",
                           "user.email=test@example.invalid", "commit", "-qm", "Fixture")):
            subprocess.run(["git", *arguments], cwd=self.repo, env=self.env, check=True, capture_output=True)
        self.timestamp = datetime.now(timezone.utc).isoformat()

    def run_helper(self, helper, *arguments, code=0):
        result = subprocess.run(
            [sys.executable, "-B", str(self.scripts / f"harness_{helper}.py"), *map(str, arguments)],
            cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def run_python(self, script, *arguments):
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, *map(str, arguments)],
            cwd=self.scripts, env=self.env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def verification(self, command):
        return {"event_type": "verification_result", "timestamp": self.timestamp,
                "cwd": str(self.repo), "command": command, "exit_code": 0, "key_output": "ok"}

    def write_events(self, directory, events):
        directory.mkdir(parents=True, exist_ok=True)
        log = directory / f"{self.timestamp[:10]}.jsonl"
        log.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
        return log

    def observer_records(self, command):
        shared = dict(timestamp=self.timestamp, session_id="test", cwd=str(self.repo),
                      phase="validation", tool_name="shell", command=command, exit_code=None)
        codex = build_tool_event(**shared, output="", output_source="none",
                                 keep_output_text=False, raw_capture=False)
        claude = build_routine_event(**shared, action_kind="shell", target_paths=[],
                                     outcome="unknown")
        return codex, claude

    def test_helpers_import_and_have_clean_portable_source(self):
        forbidden = ("Ship" + "Q", "Ship" + "AI", "My" + "CodexEnv", "codex/" + "agents/",
                     "test_" + "runner.py", "verify_" + "codex_env", "/" + "Users" + "/",
                     "ke" + "zheng")
        for helper in self.scripts.glob("*.py"):
            with self.subTest(helper=helper.name):
                source = helper.read_text(encoding="ascii")
                self.assertTrue(source.splitlines()[1] == "from __future__ import annotations")
                ast.parse(source, feature_version=(3, 9))
                for word in forbidden:
                    self.assertNotIn(word.lower(), source.lower())
        self.run_python("import importlib, sys\nfor name in sys.argv[1:]: importlib.import_module(name)",
                        *(f"harness_{name}" for name in HELPERS))

    def test_recover_no_evidence_no_index_and_host_bearing_budget(self):
        self.assertFalse(self.state.with_name("repo-index.md").exists())
        start = time.monotonic()
        result = self.run_helper("recover", "--repo-root", self.repo, "--bearing", "--json")
        elapsed = time.monotonic() - start
        bearing = json.loads(result.stdout)
        print(f"Helper bearing wall time ({sys.version.split()[0]}): {elapsed:.3f}s", flush=True)
        if "CI" not in os.environ:
            self.assertLess(elapsed, 0.15)
        for payload in (bearing, json.loads(self.run_helper("recover", "--json").stdout),
                        json.loads(self.run_helper("recover", "--boundary", "--json").stdout)):
            self.assertEqual(payload["evidence_status"], "empty")
            self.assertEqual(payload["boundary_verdict"], "unknown")

        self.run_python("""
import contextlib, importlib.abc, io, os, pathlib, sys
# Apple Python can probe its interpreter cache in HOME even with -B.
sys.pycache_prefix = None
homes = tuple(pathlib.Path(os.environ[key]) for key in ("HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR"))
def check(path):
    if isinstance(path, (str, os.PathLike)):
        path = pathlib.Path(path)
        assert not any(home == path or home in path.parents for home in homes), path
def audit(event, args):
    if event in ("open", "os.listdir", "os.scandir"):
        check(args[0])
sys.addaudithook(audit)
stat = os.stat
def checked_stat(path, *args, **kwargs):
    check(path)
    return stat(path, *args, **kwargs)
os.stat = checked_stat
blocked = {"harness_feedback", "harness_requirements"}
class CheckImports(importlib.abc.MetaPathFinder):
    def find_spec(self, name, *args):
        assert name not in blocked, name
sys.meta_path.insert(0, CheckImports())
import harness_recover
with contextlib.redirect_stdout(io.StringIO()):
    assert harness_recover.main(["--repo-root", sys.argv[1], "--bearing", "--json"]) == 0
    blocked.clear()
    assert harness_recover.main(["--repo-root", sys.argv[1], "--json"]) == 0
""", self.repo)
        for key in ("HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
            self.assertEqual(list(Path(self.env[key]).iterdir()), [])
        recovered, outcome = recover_bearing(self.repo, time.monotonic() + 0.18)
        self.assertEqual(outcome, "delivered")
        self.assertEqual(recovered["phase"], bearing["phase"])
        self.assertEqual(recovered["next_safe_task"], bearing["next_safe_task"])

    def test_recover_rejects_missing_malformed_and_invalid_checkpoint(self):
        self.state.unlink()
        self.assertIn("missing state file", self.run_helper("recover", "--bearing", code=1).stderr)
        for content, message in ((b"\xff", "cannot read state file"),
                                 (b"- checkpoint_data: {\n", "malformed"),
                                 (b'- checkpoint_data: {"phase": []}\n', "schema-invalid")):
            self.state.write_bytes(content)
            for flags in (("--bearing",), ("--json",)):
                self.assertIn(message, self.run_helper("recover", *flags, code=1).stderr)
            self.assertEqual(self.state.read_bytes(), content)

    def test_evidence_precedence_and_host_defaults(self):
        explicit = self.base / "explicit"
        override = self.base / "override"
        codex = Path(self.env["CODEX_HOME"]) / "harness" / "evidence"
        claude = Path(self.env["CLAUDE_CONFIG_DIR"]) / "dhf" / "evidence"
        agy = Path(self.env["HOME"]) / ".gemini" / "dhf" / "evidence"
        for directory in (explicit, override, codex, claude, agy):
            self.write_events(directory, [self.verification(str(directory))])
        self.env["CODEX_HARNESS_EVIDENCE_DIR"] = str(override)
        for directory, args in (
            (explicit, ("--evidence-dir", explicit, "--host", "codex-cli")),
            (override, ("--host", "codex-cli")),
            (claude, ("--host", "claude-code-local")),
            (agy, ("--host", "agy-cli")),
            (codex, ("--host", "codex-cli")),
        ):
            if directory == codex:
                self.env.pop("CODEX_HARNESS_EVIDENCE_DIR")
            with self.subTest(directory=directory):
                recover = json.loads(self.run_helper("recover", "--boundary", "--json", *args).stdout)
                self.assertEqual(recover["latest_verification"]["command"], str(directory))
                self.assertEqual(recover["boundary_verdict"], "safe")
                bearing = json.loads(self.run_helper("recover", "--bearing", *args).stdout)
                self.assertEqual(bearing["boundary_verdict"], "safe")
                report = json.loads(self.run_helper("report", "--json", *args).stdout)
                self.assertEqual(report["evidence_dir"], str(directory))
                self.assertEqual(report["recent_verifications"][0]["command"], str(directory))

    def test_report_observer_records_legacy_skip_and_failure(self):
        codex, claude = self.observer_records("python -V")
        rejected = {"event_type": "unsupported", "evidence_kind": "routine"}
        guard = {"event_type": "guardrail_decision", "evidence_kind": "decision", "failure_class": "none"}
        directory = self.base / "events"
        log = self.write_events(directory, [codex, claude, guard, self.verification("legacy gate"), rejected, []])
        with log.open("a", encoding="utf-8") as handle:
            handle.write("{\n")
        before = log.read_bytes()
        report = json.loads(self.run_helper("report", "--evidence-dir", directory, "--json").stdout)
        self.assertEqual(report["event_type_counts"], {"tool_call": 2, "guardrail_decision": 1, "verification_result": 1})
        self.assertEqual(report["evidence_kind_counts"], {"unknown": 2, "routine": 1, "decision": 1})
        self.assertEqual(report["skipped_event_count"], 1)
        self.assertEqual(report["malformed_count"], 2)
        self.assertEqual(report["failure_count"], 1)
        self.assertEqual(report["recent_failures"][0]["event_type"], "guardrail_decision")
        self.assertEqual(log.read_bytes(), before)
        missing = json.loads(self.run_helper("report", "--json", "--evidence-dir", self.base / "missing").stdout)
        self.assertEqual(missing["total_events"], 0)
        error = self.run_helper("report", code=2).stderr
        for flag in ("--evidence-dir", "--host"):
            self.assertIn(flag, error)
        # --codex-home was accepted for one release (v0.7.0) and is gone.
        self.assertNotIn("--codex-home", error)
        for helper in ("recover", "report"):
            gone = self.run_helper(helper, "--json", "--codex-home", self.base / "legacy", code=2).stderr
            self.assertIn("unrecognized arguments: --codex-home", gone)
        self.assertFalse((self.base / "missing").exists())

    def test_feedback_command_precedence_and_unusable_records(self):
        no_shell, _ = self.observer_records("")
        codex, claude = self.observer_records("python -V")
        self.run_python("""
import json, sys
from harness_feedback import compute_conversion_health, with_malformed_evidence_signal
empty, codex, claude = json.loads(sys.argv[1])
assert compute_conversion_health([])["status"] == "insufficient_evidence"
assert compute_conversion_health([dict(empty, command="")] * 3)["repeated_command_count"] == 0
for event in (codex, claude):
    assert compute_conversion_health([event] * 3)["repeated_command_count"] == 3
assert compute_conversion_health([claude, dict(codex, command="other"), claude])["repeated_command_count"] == 1
assert compute_conversion_health([codex, dict(codex, command_sha256_prefix=[]), codex])["repeated_command_count"] == 1
assert compute_conversion_health([codex, empty, claude])["repeated_command_count"] == 1
# agy writes a pre-call and a result record for one call: the call counts once, also as a repeated command.
pre = {"event_type": "tool_call", "timestamp": "2026-12-07T10:00:00+00:00", "metadata": {"output_source": "pre_call", "command_present": True, "command_sha256_prefix": "abc"}}
post = dict(pre, timestamp="2026-12-07T10:00:01+00:00", metadata=dict(pre["metadata"], output_source="post_call"))
pair = compute_conversion_health([pre, post, dict(pre, timestamp="2026-12-07T10:00:02+00:00")])
assert pair["tool_call_count"] == 2 and pair["repeated_command_count"] == 2, pair
health = compute_conversion_health([])
assert with_malformed_evidence_signal(health, 1)["low_conversion_signals"] == ["malformed_evidence_present"]
assert health["low_conversion_signals"] == []
""", json.dumps([no_shell, codex, claude]))

    def checkpoint_args(self):
        return ("append", "--phase", "validation", "--summary", "Check workspace",
                "--next-safe-task", "Review the result", "--verification-command", "python -V",
                "--verification-exit-code", "0", "--verification-key-output", "ok")

    def test_checkpoint_round_trip_and_contract(self):
        self.run_helper("checkpoint", *self.checkpoint_args())
        payload = json.loads(self.run_helper("recover", "--bearing", "--json").stdout)
        self.assertEqual(payload["checkpoint_status"], "valid")
        self.assertEqual(payload["phase"], "validation")
        self.assertEqual(payload["next_safe_task"], "Review the result")
        checkpoint = next(line.split(": ", 1)[1] for line in self.state.read_text().splitlines()
                          if line.startswith("- checkpoint_data: "))
        self.run_python("""
import json, sys
from harness_checkpoint_contract import validate_checkpoint_artifact as validate
record = json.loads(sys.argv[1])
assert validate(record) == []
assert "checkpoint artifact must be an object" in validate(None)
assert "checkpoint phase is invalid" in validate(dict(record, phase=[]))
del record["next_action"]
assert "next_action.command must be a non-empty string" in validate(record)
record["verification_evidence"]["exit_code"] = True
assert "verification_evidence.exit_code must be an integer" in validate(record)
""", checkpoint)
        self.assertEqual(set(self.state.parent.iterdir()), {self.state})

    def test_checkpoint_rejected_input_and_failed_replace_preserve_state(self):
        args = self.checkpoint_args()
        before = self.state.read_bytes()
        self.assertIn("must be a JSON object",
                      self.run_helper("checkpoint", *args, "--ownership-json", "[]", code=1).stderr)
        self.assertIn("must be valid JSON",
                      self.run_helper("checkpoint", *args, "--ownership-json", "{", code=1).stderr)
        self.assertIn("does not exist", self.run_helper(
            "checkpoint", *args, "--state-file", self.base / "absent", code=1).stderr)
        self.run_python("""
import sys
from unittest.mock import patch
import harness_checkpoint
with patch("harness_checkpoint.os.replace", side_effect=OSError("replace blocked")):
    sys.argv = sys.argv[1:]
    assert harness_checkpoint.main() == 1
""", "harness_checkpoint.py", *args, "--repo-root", self.repo)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(set(self.state.parent.iterdir()), {self.state})
        self.assertFalse((self.base / "absent").exists())

    def test_requirements_valid_missing_malformed_and_rejected(self):
        source = FIXTURES / "harness-requirements.md"
        plan = self.state.parent / "plans" / source.name
        plan.parent.mkdir()
        shutil.copyfile(source, plan)
        self.assertEqual(self.run_helper("requirements", "validate", plan).stdout.strip(), "valid")
        recovered = json.loads(self.run_helper("recover", "--json").stdout)
        self.assertEqual(recovered["task_demand"], {"estimated_level": "medium", "S_state": "Medium."})
        self.assertIn("read failed", self.run_helper("requirements", "validate", self.base / "absent", code=1).stderr)
        self.assertFalse((self.base / "absent").exists())
        for content, expected in ((b"\xff", "read failed"),
                                  (b"# Incomplete\n", "missing heading: ## Task Demand (D_task)"),
                                  (source.read_bytes().replace(b"level: medium", b"level: low | medium"),
                                   "estimated_level must be one of")):
            plan.write_bytes(content)
            self.assertIn(expected, self.run_helper("requirements", "validate", plan, code=1).stderr)
            self.assertEqual(plan.read_bytes(), content)
            self.assertEqual(set(plan.parent.iterdir()), {plan})

    def test_agent_team_receipt_schema_permissions_append_and_brief(self):
        plan = self.base / "team.json"
        directory = self.base / "decisions"
        agent = {"id": "reviewer", "role": "reviewer", "scope": "Review the state file",
                 "write_set": [], "verification_command": "python -V",
                 "context_policy": {"fork_turns": "none", "model_tier": "reviewer",
                                    "allowed_skills": [], "allowed_mcp": [], "upstream_inputs": []}}
        args = ("validate", plan, "--emit-evidence")
        self.assertIn("--emit-evidence requires --evidence-dir", self.run_helper("agent_team", *args, code=2).stderr)
        self.assertFalse(directory.exists())
        args += ("--evidence-dir", directory)
        self.assertIn("plan_read", self.run_helper("agent_team", *args, code=1).stderr)
        for text, message in (("{", "plan_read"), ("[]", "plan_object"),
                              (json.dumps({"agents": [dict(agent, write_set=["docs/harness-state.md"])]}),
                               "read_only_write_set")):
            plan.write_text(text, encoding="utf-8")
            self.assertIn(message, self.run_helper("agent_team", *args, code=1).stderr)
            self.assertFalse(directory.exists())
            self.assertEqual(plan.read_text(), text)
        plan.write_text(json.dumps({"agents": [agent]}), encoding="utf-8")
        brief = self.run_helper("agent_team", "brief", plan, "--agent", "reviewer").stdout
        self.assertTrue(brief.isascii())
        self.assertIn("Objective\nReview the state file", brief)
        for _ in range(2):
            self.assertIn("Agent team valid", self.run_helper("agent_team", *args).stdout)
        log, = directory.glob("*.jsonl")
        lines = log.read_bytes().splitlines(keepends=True)
        self.assertEqual(len(lines), 2)
        schema = json.loads((ROOT / "schemas/evidence/decision-evidence.schema.json").read_text())
        self.assertFalse(schema["additionalProperties"])
        types = {"integer": int, "string": str, "object": dict}
        for line in lines:
            self.assertTrue(line.endswith(b"\n"))
            record = json.loads(line)
            self.assertLessEqual(set(schema["required"]), set(record))
            self.assertLessEqual(set(record), set(schema["properties"]))
            for key, value in record.items():
                definition = schema["properties"][key]
                self.assertIs(type(value), types[definition["type"]])
                if "const" in definition:
                    self.assertEqual(value, definition["const"])
                if "enum" in definition:
                    self.assertIn(value, definition["enum"])
                if "pattern" in definition:
                    self.assertRegex(value, definition["pattern"])
                if "minLength" in definition:
                    self.assertGreaterEqual(len(value), definition["minLength"])
            self.assertEqual(record["event_type"], "agent_team_validated")
            self.assertEqual(record["metadata"]["agent_count"], 1)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        self.run_python("""
import sys
from unittest.mock import patch
import harness_agent_team
with patch("harness_agent_team.os.replace", side_effect=OSError("replace blocked")):
    sys.argv = sys.argv[1:]
    assert harness_agent_team.main() == 1
""", "harness_agent_team.py", *args)
        self.assertEqual(log.read_bytes(), b"".join(lines))
        self.assertEqual(set(directory.iterdir()), {log})


if __name__ == "__main__":
    unittest.main()
