from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, require, run, run_with_input, write

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
OBSERVER = ADAPTER_DIR / "dhf_observer.py"
SAMPLES = json.loads((ROOT / "tests" / "fixtures" / "claude_code_hook_stdin.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((ROOT / "schemas" / "evidence.schema.json").read_text(encoding="utf-8"))
SECRET = "sk-" + "f4ke" * 6


def conforms(record):
    """The checks of schemas/evidence.schema.json that a tool_call record can fail."""
    require(set(SCHEMA["required"]) <= set(record), f"required fields are missing: {record}")
    require(set(record) <= set(SCHEMA["properties"]), f"fields outside the schema: {sorted(set(record) - set(SCHEMA['properties']))}")
    for key in ("event_type", "phase", "approval_state", "failure_class", "evidence_kind"):
        require(record[key] in SCHEMA["properties"][key]["enum"], f"{key} is outside the schema enum: {record[key]!r}")
    require(record["schema_version"] == 1 and isinstance(record["metadata"], dict) and record["cwd"], f"bad value: {record}")
    require("exit_code" not in record or (isinstance(record["exit_code"], int) and not isinstance(record["exit_code"], bool)),
            f"exit_code must be an integer: {record}")


class ClaudeCodeObserverTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.home = Path(self._tmp.name).resolve() / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.evidence = self.home / ".claude" / "dhf" / "evidence"
        self.env = {key: value for key, value in os.environ.items() if key != "CLAUDE_CONFIG_DIR"}
        self.env["HOME"] = str(self.home)

    def observe(self, payload, script=OBSERVER, interpreter=sys.executable, env=None):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        code, out, err = run_with_input([interpreter, str(script)], text, env=env or self.env)
        self.assertEqual((code, out, err), (0, "", ""), "the observer always exits 0 and prints nothing")

    def records(self):
        return [json.loads(line) for path in sorted(self.evidence.glob("*.jsonl"))
                for line in path.read_text(encoding="utf-8").splitlines()]

    def test_source_rules(self):
        source = OBSERVER.read_text(encoding="utf-8")
        ast.parse(source, filename=str(OBSERVER), feature_version=(3, 9))
        for word in ("spec_from_file_location", "exec_module", "import_module", "SourceFileLoader"):
            require(word not in source, f"the observer must not load a file through the import system ({word}): "
                    "run the core copy from source, as _load_core() does")
        for word in ("CODEX_HOME", "codex", "apply_patch"):
            require(word not in source, f"the observer must not carry another host's vocabulary: {word!r}")
        for word in ("EVIDENCE_RAW", "command_head", "key_output"):
            require(word not in source, f"this adapter has no raw capture and keeps no output text: {word!r}")

    def test_registration(self):
        fragment = json.loads((ADAPTER_DIR / "settings.fragment.json").read_text(encoding="utf-8"))["hooks"]
        for event in ("PostToolUse", "PostToolUseFailure"):
            groups = fragment[event]
            require(len(groups) == 1 and groups[0]["matcher"] == "*" and len(groups[0]["hooks"]) == 1,
                    f"{event} has one group for every tool: {groups}")
            hook = groups[0]["hooks"][0]
            require(hook["type"] == "command" and ".claude/hooks/dhf_observer.py" in hook["command"], f"{event} runs the observer: {hook}")
            require("onFailure" not in hook, "an observer that cannot start must never block a call: no onFailure")
            require(isinstance(hook.get("timeout"), int) and hook["timeout"] <= 10, f"the observer has a small timeout: {hook}")

    def test_three_samples_give_three_records_of_the_schema(self):
        interpreters = [sys.executable] + (["/usr/bin/python3"] if Path("/usr/bin/python3").exists() else [])
        for interpreter in interpreters:
            for name in ("post_tool_use_bash_success", "post_tool_use_failure_bash_exit_3", "post_tool_use_write"):
                self.observe(SAMPLES[name], interpreter=interpreter)
        records = self.records()
        self.assertEqual(len(records), 3 * len(interpreters))
        for record in records:
            conforms(record)
        success, failure, written = records[:3]
        self.assertEqual((success["tool_name"], success["event_type"], success["evidence_kind"]), ("Bash", "tool_call", "routine"))
        # The host gives no exit code for a call that it reports as a success: nothing is written, not 0.
        self.assertNotIn("exit_code", success)
        self.assertEqual((success["metadata"]["outcome"], success["metadata"]["exit_code_observed"], success["failure_class"]),
                         ("host_reported_success", False, "none"))
        self.assertEqual((success["metadata"]["action_kind"], success["metadata"]["command_present"]), ("execute", True))
        # A failed shell call: the number comes from the first line of the error text, "Exit code N".
        self.assertEqual((failure["exit_code"], failure["metadata"]["outcome"], failure["metadata"]["exit_code_observed"]),
                         (3, "host_reported_failure", True))
        self.assertEqual((written["tool_name"], written["metadata"]["action_kind"], written["metadata"]["target_paths"]),
                         ("Write", "write", [SAMPLES["post_tool_use_write"]["tool_input"]["file_path"]]))
        self.assertEqual(success["session_id"], SAMPLES["post_tool_use_bash_success"]["session_id"])
        if os.name == "posix":
            self.assertEqual(self.evidence.stat().st_mode & 0o777, 0o700)

    def test_a_record_is_a_tool_event_never_a_verification_receipt(self):
        """A verification receipt needs command, exit_code, key_output, and timestamp. The observer keeps no text, so it writes none."""
        for name in ("post_tool_use_bash_success", "post_tool_use_failure_bash_exit_3"):
            self.observe(SAMPLES[name])
        for record in self.records():
            self.assertEqual(record["event_type"], "tool_call")
            self.assertNotIn("command", record)
            self.assertNotIn("key_output", record)

    def test_exit_code_is_never_guessed(self):
        base = dict(SAMPLES["post_tool_use_failure_bash_exit_3"])
        for error, expected in (("Exit code 127\nnot found", 127), ("Exit code 1", 1), ("exit code 3", None),
                                ("Command failed: Exit code 3", None), ("Exit code three", None), ("", None), (None, None), (7, None)):
            self.observe({**base, "error": error})
            record = self.records()[-1]
            self.assertEqual(record.get("exit_code"), expected, repr(error))
            self.assertEqual(record["metadata"]["outcome"], "host_reported_failure")
        # A success payload that carries an error-like text in its result still has no exit code.
        success = dict(SAMPLES["post_tool_use_bash_success"])
        success["tool_response"] = {"stdout": "Exit code 9", "stderr": ""}
        self.observe(success)
        self.assertNotIn("exit_code", self.records()[-1])

    def test_secrets_of_the_input_do_not_reach_the_record(self):
        bash = json.loads(json.dumps(SAMPLES["post_tool_use_bash_success"]))
        bash["tool_input"] = {"command": f"curl -H 'Authorization: Bearer {SECRET}' https://example.test", "description": SECRET}
        bash["tool_response"] = {"stdout": f"token={SECRET}", "stderr": SECRET}
        failed = json.loads(json.dumps(SAMPLES["post_tool_use_failure_bash_exit_3"]))
        failed["tool_input"]["command"] = f"echo {SECRET}; exit 3"
        failed["error"] = f"Exit code 3\n{SECRET}"
        written = json.loads(json.dumps(SAMPLES["post_tool_use_write"]))
        written["tool_input"]["content"] = SECRET
        written["tool_response"]["content"] = SECRET
        mcp = json.loads(json.dumps(SAMPLES["post_tool_use_mcp"]))
        mcp["tool_input"] = {"text": SECRET}
        mcp["tool_response"] = [{"type": "text", "text": SECRET}]
        for payload in (bash, failed, written, mcp):
            self.observe({**payload, "unknown_key": SECRET, "agent_type": {"nested": SECRET}})
        stored = "".join(path.read_text(encoding="utf-8") for path in self.evidence.glob("*"))
        self.assertEqual(len(stored.splitlines()), 4)
        self.assertNotIn(SECRET, stored)
        self.assertNotIn("f4ke", stored)
        self.assertEqual(self.records()[1]["exit_code"], 3)

    def test_other_tools(self):
        self.observe(SAMPLES["post_tool_use_mcp"])
        self.observe(SAMPLES["post_tool_use_bash_in_subagent"])
        agent = {**SAMPLES["pre_tool_use_agent"], "hook_event_name": "PostToolUse"}
        self.observe(agent)
        mcp, in_subagent, delegated = self.records()
        for record in (mcp, in_subagent, delegated):
            conforms(record)
        # A call that the adapter cannot classify is recorded as unrecognized, with no guessed target.
        self.assertEqual((mcp["metadata"]["action_kind"], mcp["metadata"]["target_unresolved"], mcp["metadata"]["target_paths"]),
                         ("unrecognized", True, []))
        self.assertEqual((in_subagent["metadata"]["agent_id"], in_subagent["metadata"]["agent_type"]),
                         (SAMPLES["post_tool_use_bash_in_subagent"]["agent_id"], "general-purpose"))
        self.assertEqual(delegated["metadata"]["action_kind"], "delegate")
        self.assertNotIn(agent["tool_input"]["prompt"][:30], json.dumps(delegated), "the prompt of a subagent is not kept")

    def test_a_call_that_did_not_run_is_not_recorded_here(self):
        """The Guard records a call that it denies. The host sends no PostToolUse for it, and the observer ignores every other event."""
        for name in ("pre_tool_use_bash", "pre_tool_use_write", "session_start_startup"):
            self.observe(SAMPLES[name])
        self.observe({"tool_name": "Bash", "tool_input": {"command": "true"}})
        self.assertEqual(self.records(), [])

    def test_a_denied_call_has_one_record_and_the_guard_writes_it(self):
        project = Path(self._tmp.name).resolve() / "project"
        (project / ".claude" / "hooks").mkdir(parents=True)
        run(["git", "init", "-q", str(project)], cwd=ROOT)
        payload = {**SAMPLES["pre_tool_use_write"], "cwd": str(project),
                   "tool_input": {"file_path": str(project / ".claude" / "hooks" / "x.py"), "content": "x"}}
        env = {**self.env, "CLAUDE_PROJECT_DIR": str(project)}
        code, out, err = run_with_input([sys.executable, str(ADAPTER_DIR / "dhf_guard.py")], json.dumps(payload), env=env)
        require(code == 0 and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny", f"the Guard must deny: {out} {err}")
        # The host sends no PostToolUse for a denied call. The only event of this call is PreToolUse, and the observer ignores it.
        self.observe(payload)
        records = self.records()
        self.assertEqual([record["event_type"] for record in records], ["guardrail_decision"])
        self.assertEqual((records[0]["tool_name"], records[0]["approval_state"]), ("Write", "blocked"))
        # A call that the Guard allows and the host runs has one record too, and the observer writes it.
        allowed = {**payload, "tool_input": {"file_path": str(project / "a.txt"), "content": "x"}}
        code, out, err = run_with_input([sys.executable, str(ADAPTER_DIR / "dhf_guard.py")], json.dumps(allowed), env=env)
        require(code == 0 and "deny" not in out, f"the Guard must allow: {out} {err}")
        self.observe({**allowed, "hook_event_name": "PostToolUse", "tool_response": {"type": "create"}})
        self.assertEqual([record["event_type"] for record in self.records()], ["guardrail_decision", "tool_call"])

    def test_input_that_cannot_be_used(self):
        for text in ("not json", "", "[1, 2]", "null", '"text"'):
            self.observe(text)
        self.observe({"hook_event_name": "PostToolUse"})
        self.observe({"hook_event_name": "PostToolUse", "tool_name": 3, "tool_input": "x", "cwd": 5, "session_id": None})
        records = self.records()
        self.assertEqual(len(records), 2, "a PostToolUse payload with unusable fields is still recorded")
        for record in records:
            conforms(record)
            self.assertEqual((record["tool_name"], record["metadata"]["action_kind"]), ("unknown", "unrecognized"))

    def test_evidence_directory_that_cannot_be_written(self):
        write(self.home / ".claude" / "dhf", "a file where the directory must be")
        self.observe(SAMPLES["post_tool_use_bash_success"])
        self.assertFalse(self.evidence.exists())
        other = Path(self._tmp.name) / "config"
        other.mkdir()
        self.observe(SAMPLES["post_tool_use_bash_success"], env={**self.env, "CLAUDE_CONFIG_DIR": str(other)})
        self.assertEqual(len(list((other / "dhf" / "evidence").glob("*.jsonl"))), 1, "CLAUDE_CONFIG_DIR moves the evidence directory")

    def test_missing_core_copy(self):
        lone = Path(self._tmp.name) / "lone" / "dhf_observer.py"
        write(lone, OBSERVER.read_text(encoding="utf-8"))
        self.observe(SAMPLES["post_tool_use_bash_success"], script=lone)
        self.assertEqual(self.records(), [])

    def test_installer_installs_the_observer(self):
        target = Path(self._tmp.name) / "target-repo"
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo other"}]}
        write(target / ".claude" / "settings.json", json.dumps({"hooks": {"PostToolUse": [foreign], "Stop": []}}))
        code, out, err = install_claude_code(["--repo", str(target), "--claude-home", self.home / ".claude"])
        require(code == 1 and "OBSERVER:missing" in out and "EVIDENCE_RECORDS:missing" in out and "SETTINGS:stale" in out,
                f"the installer must report the observer and change nothing by default: {out} {err}")
        require(not (target / ".claude" / "hooks").exists(), "the installer must not write without --write")
        for _ in range(2):
            code, out, err = install_claude_code(["--repo", str(target), "--write", "--claude-home", self.home / ".claude"])
            require(code == 0 and "OBSERVER:current" in out, f"installer --write failed: {out} {err}")
        fragment = json.loads((ADAPTER_DIR / "settings.fragment.json").read_text(encoding="utf-8"))["hooks"]
        installed = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(installed["PostToolUse"], [foreign, *fragment["PostToolUse"]], "a foreign hook stays, and ours is there once")
        self.assertEqual(installed["PostToolUseFailure"], fragment["PostToolUseFailure"])
        self.assertEqual(installed["PreToolUse"], fragment["PreToolUse"])
        self.assertEqual(installed["Stop"], [])
        for name in ("dhf_guard.py", "dhf_observer.py", "dhf_evidence_records.py"):
            self.assertEqual((target / ".claude" / "hooks" / name).read_bytes(), (ADAPTER_DIR / name).read_bytes(), name)
        self.assertEqual((ADAPTER_DIR / "dhf_evidence_records.py").read_bytes(), (ROOT / "dhf" / "core" / "evidence_records.py").read_bytes())
        code, out, err = install_claude_code(["--repo", str(target), "--check", "--claude-home", self.home / ".claude"])
        require(code == 0, f"a fresh install must pass --check: {out} {err}")

        # The installed observer works from the target repository.
        self.observe(SAMPLES["post_tool_use_write"], script=target / ".claude" / "hooks" / "dhf_observer.py")
        self.assertEqual(len(self.records()), 1)
        # A changed copy is reported as stale.
        write(target / ".claude" / "hooks" / "dhf_observer.py", "# changed\n")
        code, out, err = install_claude_code(["--repo", str(target), "--claude-home", self.home / ".claude"])
        require(code == 1 and "OBSERVER:stale" in out and "GUARD:current" in out, f"a changed observer must be reported: {out}")


if __name__ == "__main__":
    unittest.main()
