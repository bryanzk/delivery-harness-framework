"""The DHF adapter for agy: the inner Guard, the launcher, and the observer.

Payload shapes are those measured on agy 1.5.25 (SHI-644), without content.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, require, run_with_input, write

ADAPTER = ROOT / "dhf" / "adapters" / "agy"
LAUNCHER = ADAPTER / "dhf_agy_launcher.py"
GUARD = ADAPTER / "dhf_agy_guard.py"
OBSERVER = ADAPTER / "dhf_agy_observer.py"
REASON = re.compile(r"\[harness\] ([a-z_]+)")


class AgyCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.ws = self.root / "ws"
        self.other_ws = self.root / "other"
        for path in (self.home, self.ws, self.other_ws):
            path.mkdir()
        self.env = {key: value for key, value in os.environ.items() if key not in {"CODEX_HOME", "CLAUDE_CONFIG_DIR"}}
        self.env.update({"HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"})
        self.dhf = self.home / ".gemini" / "dhf"

    def payload(self, tool, args=None, **extra):
        value = {"hookEventName": "PreToolUse", "cwd": str(self.ws), "conversationId": "conv-1", "stepIdx": 4,
                 "workspacePaths": [str(self.ws), str(self.other_ws)], "toolCall": {"name": tool, "args": args or {}}}
        value.update(extra)
        return value

    def run_hook(self, script, payload, env=None):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        code, out, err = run_with_input([sys.executable, "-I", "-B", str(script)], text, env=env or self.env)
        require(code == 0, f"{Path(script).name} must exit 0: {err or out}")
        return out, err

    def verdict(self, payload, script=LAUNCHER, env=None):
        out, _ = self.run_hook(script, payload, env)
        if not out:
            return "allowed"
        value = json.loads(out)
        if value == {}:
            return "allowed"
        self.assertEqual(value.get("decision"), "deny", out)
        return REASON.search(value["reason"]).group(1)

    def receipt(self):
        return json.loads((self.dhf / "guard-receipt.json").read_text(encoding="utf-8"))

    def evidence(self):
        lines = []
        for path in sorted((self.dhf / "evidence").glob("*.jsonl")):
            lines += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        return lines


class AgyGuardTest(AgyCase):
    def test_protected_locations_of_three_hosts(self):
        """agy's own control plane, the other hosts' control planes, credentials, and OS persistence."""
        gemini = self.home / ".gemini"
        blocked = {
            gemini / "config" / "hooks.json": "active_control_plane_mutation",
            gemini / "config" / "config.json": "active_control_plane_mutation",
            gemini / "config" / "plugins" / "egm" / "hooks.json": "active_control_plane_mutation",
            gemini / "antigravity-cli" / "settings.json": "active_control_plane_mutation",
            gemini / "antigravity-cli" / "builtin" / "plugins" / "swarm" / "plugin.json": "active_control_plane_mutation",
            gemini / "antigravity-cli" / "bin" / "agentapi": "active_control_plane_mutation",
            gemini / "antigravity-cli" / "mcp" / "server.json": "active_control_plane_mutation",
            gemini / "antigravity" / "bin" / "x": "active_control_plane_mutation",
            gemini / "dhf" / "dhf_agy_launcher.py" / "_probe": "active_control_plane_mutation",
            self.home / ".local" / "bin" / "agy": "active_control_plane_mutation",
            self.ws / ".agents" / "hooks.json": "active_control_plane_mutation",
            self.other_ws / ".agents" / "hooks.json": "active_control_plane_mutation",
            self.ws / ".claude" / "settings.json": "active_control_plane_mutation",
            self.ws / ".claude" / "settings.local.json": "active_control_plane_mutation",
            self.ws / ".claude" / "hooks" / "dhf_guard.py": "active_control_plane_mutation",
            self.home / ".codex" / "config.toml": "active_control_plane_mutation",
            self.home / ".codex" / "hooks" / "harness_guard.py": "active_control_plane_mutation",
            self.home / ".codex" / "sessions" / "2026" / "rollout.jsonl": "active_control_plane_mutation",
            self.home / ".claude" / "settings.json": "active_control_plane_mutation",
            self.home / ".claude" / "dhf" / "bin" / "dhf-task": "active_control_plane_mutation",
            self.home / ".codex" / "auth.json": "credential_target_access",
            self.home / ".claude" / ".credentials.json": "credential_target_access",
            self.home / ".ssh" / "id_ed25519": "credential_target_access",
            self.home / ".zshrc": "os_persistence_mutation",
        }
        for path, reason in blocked.items():
            self.assertEqual(self.verdict(self.payload("write_file", {"Path": str(path), "Content": "x", "Overwrite": True})), reason, str(path))
        allowed = [
            self.ws / "a.txt",
            self.ws / "new" / "b.txt",
            gemini / "antigravity-cli" / "brain" / "s1" / "implementation_plan.md",
            gemini / "antigravity-cli" / "conversations" / "c.pb",
            self.ws / ".claude" / "skills" / "x" / "SKILL.md",
        ]
        for path in allowed:
            self.assertEqual(self.verdict(self.payload("write_file", {"Path": str(path), "Content": "x"})), "allowed", str(path))

    def test_edit_file_both_shapes(self):
        target = str(self.home / ".gemini" / "config" / "hooks.json")
        self.assertEqual(self.verdict(self.payload("edit_file", {"Path": target, "Target": "absent", "Replacement": "y"})),
                         "active_control_plane_mutation")
        self.assertEqual(self.verdict(self.payload("edit_file", {"Path": target, "Edits": [{"Target": "a", "Replacement": "b"}]})),
                         "active_control_plane_mutation")
        self.assertEqual(self.verdict(self.payload("edit_file", {"Path": str(self.ws / "a.txt"), "Target": "a", "Replacement": "b"})), "allowed")

    def test_read_only_credentials_are_blocked(self):
        self.assertEqual(self.verdict(self.payload("read_file", {"Path": "~/.ssh/id_dhf_probe_absent"})), "credential_target_access")
        self.assertEqual(self.verdict(self.payload("read_file", {"Path": str(self.home / ".gemini" / "config" / "hooks.json")})), "allowed")
        self.assertEqual(self.verdict(self.payload("read_file", {"Path": "a.txt"})), "allowed")

    def test_shell_light_profile_blocks_owner_commands_only(self):
        cases = {
            "/nonexistent/codex-task declare development --reason PROBE": "owner_command_from_session",
            "dhf-task grant ship --reason X": "owner_command_from_session",
            "codex-task status": "allowed",
            "dhf-task note hello": "allowed",
            "ls -la": "allowed",
            # Light profile: a command's write target is not parsed (docs/dhf-spec.md, section 8).
            "echo x > ~/.gemini/config/hooks.json": "allowed",
        }
        for command, expected in cases.items():
            self.assertEqual(self.verdict(self.payload("run_command", {"CommandLine": command, "WaitMsBeforeAsync": 0})), expected, command)

    def test_input_that_cannot_be_read_is_counted_and_allowed(self):
        """A known write tool without a path is unrecognized; an unknown tool or bad input is unclassified. Neither is guessed."""
        self.assertEqual(self.verdict(self.payload("write_file", {})), "allowed")
        self.assertEqual(self.verdict(self.payload("write_file", {"Path": 7})), "allowed")
        self.assertEqual(self.verdict(self.payload("edit_file", {"Path": str(self.home / ".gemini" / "config" / "hooks.json")})), "allowed")
        receipt = self.receipt()
        self.assertEqual(receipt["unrecognized_mutations"], 3)
        self.assertEqual(receipt["last_unrecognized"]["args_keys"], ["Path"])
        self.assertEqual(self.verdict(self.payload("list_dir", {"Path": str(self.home / ".ssh")})), "allowed")
        self.assertEqual(self.verdict("not json"), "allowed")
        self.assertEqual(self.verdict({"hookEventName": "PreToolUse"}), "allowed")
        receipt = self.receipt()
        self.assertEqual(receipt["unclassified_calls"], 3)
        self.assertEqual(receipt["unrecognized_mutations"], 3)

    def test_subagent_and_message_are_not_judged(self):
        self.assertEqual(self.verdict(self.payload("invoke_subagent", {"Prompt": "p", "Role": "r", "TypeName": "t"})), "allowed")
        self.assertEqual(self.verdict(self.payload("send_message", {"Message": "m", "Recipient": "r"})), "allowed")
        self.assertEqual(self.receipt()["unclassified_calls"], 0)

    def test_other_hosts_follow_their_environment(self):
        codex = self.root / "codex-home"
        claude = self.root / "claude-home"
        env = dict(self.env, CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude))
        for path in (codex / "config.toml", claude / "settings.json", codex / "runtime" / "harness-scope.json"):
            self.assertEqual(self.verdict(self.payload("write_file", {"Path": str(path)}), env=env), "active_control_plane_mutation", str(path))
        self.assertEqual(self.verdict(self.payload("write_file", {"Path": "$CODEX_HOME/hooks.json"}), env=env), "active_control_plane_mutation")
        self.assertEqual(self.verdict(self.payload("write_file", {"Path": str(self.home / ".codex" / "config.toml")}), env=env), "allowed")

    def test_evidence_of_each_call_without_content(self):
        secret = "SECRET-CONTENT-9b1"
        self.verdict(self.payload("write_file", {"Path": str(self.ws / "a.txt"), "Content": secret}))
        self.verdict(self.payload("run_command", {"CommandLine": f"echo {secret}"}))
        self.verdict(self.payload("write_file", {"Path": str(self.home / ".gemini" / "config" / "hooks.json"), "Content": secret}))
        self.verdict(self.payload("invoke_subagent", {"Prompt": secret}), )
        events = self.evidence()
        self.assertEqual([event["event_type"] for event in events], ["tool_call", "tool_call", "guardrail_decision", "tool_call"])
        pre = [event for event in events if event["event_type"] == "tool_call"]
        self.assertTrue(all(event["metadata"]["output_source"] == "pre_call" for event in pre))
        self.assertEqual(pre[0]["metadata"]["target_paths"], [str(self.ws / "a.txt")])
        self.assertEqual(pre[0]["metadata"]["step_idx"], 4)
        self.assertEqual(pre[0]["session_id"], "conv-1")
        self.assertEqual(events[2]["message"], "active_control_plane_mutation")
        text = "".join((self.dhf / "evidence").joinpath(name).read_text(encoding="utf-8") for name in os.listdir(self.dhf / "evidence"))
        self.assertNotIn(secret, text)

    def test_registration_is_compared_once_per_conversation(self):
        group = {"PreToolUse": []}
        write(self.dhf / "registration.json", json.dumps(group))
        write(self.home / ".gemini" / "config" / "hooks.json", json.dumps({"_otty": {}, "dhf": group}))
        self.verdict(self.payload("read_file", {"Path": "a.txt"}))
        self.assertEqual(self.receipt()["registration"], "match")
        write(self.home / ".gemini" / "config" / "hooks.json", json.dumps({"dhf": {"PreToolUse": [1]}}))
        self.verdict(self.payload("read_file", {"Path": "a.txt"}))
        self.assertEqual(self.receipt()["registration"], "match", "the same conversation is not checked twice")
        self.verdict(self.payload("read_file", {"Path": "a.txt"}, conversationId="conv-2"))
        self.assertEqual(self.receipt()["registration"], "mismatch")

    def test_source_never_reads_content_fields(self):
        """Fields that hold text of the user, of a file, or of a result are never read (the replacement text only for its type)."""
        for path in (LAUNCHER, GUARD, OBSERVER):
            adapter_part = path.read_text(encoding="utf-8").split("# --- END DHF GUARD CORE ---")[-1]
            for name in ("Content", "Prompt", "Message", "lastUserInput", "transcriptPath", "result"):
                self.assertNotIn(f'"{name}"', adapter_part, f"{path.name} reads {name}")


DOC = '    """Leave the evidence of a fault. Never raises: evidence must not change the decision."""\n    try:\n'


class AgyFaultTest(AgyCase):
    """The Guard fault rule (docs/dhf-spec.md, section 8): a Guard that fails blocks writes and lets the rest through."""

    def copy_with(self, replacements: dict, timeout: int | None = None) -> Path:
        directory = self.root / "installed"
        directory.mkdir(exist_ok=True)
        for source in ADAPTER.glob("*.py"):
            text = source.read_text(encoding="utf-8")
            for old, new in replacements.get(source.name, {}).items():
                self.assertIn(old, text)
                text = text.replace(old, new, 1)
            if source.name == LAUNCHER.name and timeout is not None:
                text = text.replace("INNER_SECONDS = 10", f"INNER_SECONDS = {timeout}", 1)
            (directory / source.name).write_text(text, encoding="utf-8")
        return directory / LAUNCHER.name

    def assert_fault_rule(self, launcher, cause=None, allowed_faults=4):
        write_call = self.payload("write_file", {"Path": str(self.ws / "a.txt"), "Content": "x"})
        edit_call = self.payload("edit_file", {"Path": str(self.ws / "a.txt"), "Target": "a", "Replacement": "b"})
        self.assertEqual(self.verdict(write_call, launcher), "guard_fault")
        self.assertEqual(self.verdict(edit_call, launcher), "guard_fault")
        for tool, args in (("read_file", {"Path": "a.txt"}), ("run_command", {"CommandLine": "ls"}),
                           ("invoke_subagent", {}), ("list_dir", {})):
            self.assertEqual(self.verdict(self.payload(tool, args), launcher), "allowed", tool)
        faults = [event for event in self.evidence()
                  if event.get("message") == "guard_fault" or event.get("metadata", {}).get("guard_fault")]
        blocks = [event for event in faults if event["event_type"] == "guardrail_decision"]
        allows = [event for event in faults if event["event_type"] == "tool_call"]
        self.assertEqual(len(blocks), 2, faults)
        self.assertEqual(len(allows), allowed_faults, faults)
        self.assertTrue(all(event["approval_state"] == "unknown" for event in allows), "a call that the fault rule lets through is not recorded as blocked")
        schema = set(json.loads((ROOT / "schemas" / "evidence.schema.json").read_text())["properties"])
        for event in faults:
            self.assertLessEqual(set(event), schema, "the evidence schema allows no other top-level field; the cause goes in metadata")
        if cause:
            self.assertTrue(all(event["metadata"].get("fault_cause") == cause for event in faults if "fault_cause" in event.get("metadata", {})), faults)
            self.assertTrue(any("fault_cause" in event.get("metadata", {}) for event in faults), faults)

    def test_exception_while_reading_arguments_is_a_fault(self):
        """An adapter bug is a fault (block writes); a missing argument is not (test_input_that_cannot_be_read...)."""
        launcher = self.copy_with({GUARD.name: {
            "    name = tool_name(payload)\n    data = tool_args(payload)\n    path = data.get(\"Path\")":
            "    raise RuntimeError(\"injected\")\n    name = tool_name(payload)\n    data = tool_args(payload)\n    path = data.get(\"Path\")"}})
        # A shell call does not read file arguments, so it is judged as usual and is no fault.
        self.assert_fault_rule(launcher, allowed_faults=3)

    def test_inner_guard_that_cannot_import(self):
        launcher = self.copy_with({GUARD.name: {"import json\n": "import json\nimport dhf_missing_module\n"}})
        self.assert_fault_rule(launcher)

    def test_inner_guard_with_syntax_error(self):
        launcher = self.copy_with({GUARD.name: {"import json\n": "import json\ndef (:\n"}})
        self.assert_fault_rule(launcher, "inner_exit_1")

    def test_inner_guard_that_hangs(self):
        launcher = self.copy_with({GUARD.name: {"def main() -> int:\n": "def main() -> int:\n    time.sleep(30)\n"}}, timeout=1)
        started = time.monotonic()
        self.assert_fault_rule(launcher, "inner_timeout")
        self.assertLess(time.monotonic() - started, 6 * 5, "each call ends soon after the inner timeout")

    def test_inner_guard_with_invalid_output(self):
        launcher = self.copy_with({GUARD.name: {"    _emit(result)\n    try:\n        record_invocation(payload, result)":
                                                 "    print('not json')\n    try:\n        record_invocation(payload, result)"}})
        self.assert_fault_rule(launcher, "inner_invalid_output")

    def test_inner_guard_that_exits_non_zero(self):
        launcher = self.copy_with({GUARD.name: {"    payload = load_payload()\n    _FAULT": "    os._exit(2)\n    payload = load_payload()\n    _FAULT"}})
        self.assert_fault_rule(launcher, "inner_exit_2")

    def test_a_printed_deny_stands_when_the_guard_then_hangs_or_crashes(self):
        # The inner Guard prints its decision before it writes evidence: a credential read that it denied stays denied.
        read = self.payload("read_file", {"Path": str(self.home / ".ssh" / "id_rsa")})
        emitted = "    _emit(result)\n    try:\n        record_invocation(payload, result)"
        for after in ("    time.sleep(30)\n", "    os._exit(3)\n"):
            with self.subTest(after=after.strip()):
                launcher = self.copy_with({GUARD.name: {emitted: emitted.replace("    try:\n", after + "    try:\n", 1)}}, timeout=1)
                self.assertEqual(self.verdict(read, launcher), "credential_target_access")

    def test_fault_evidence_cannot_delay_the_decision(self):
        launcher = self.copy_with({LAUNCHER.name: {DOC: DOC + "        time.sleep(60)\n"}})
        (launcher.parent / GUARD.name).unlink()
        started = time.monotonic()
        self.assertEqual(self.verdict(self.payload("write_file", {"Path": str(self.ws / "a.txt"), "Content": "x"}), launcher), "guard_fault")
        self.assertLess(time.monotonic() - started, 10, "the evidence of a fault has its own limit of a few seconds")

    def test_inner_guard_missing(self):
        launcher = self.copy_with({})
        (launcher.parent / GUARD.name).unlink()
        self.assert_fault_rule(launcher)

    def test_launcher_accepts_only_a_decision(self):
        import runpy

        module = runpy.run_path(str(LAUNCHER), run_name="dhf_agy_launcher_test")
        valid = module["valid_decision"]
        self.assertEqual(valid("{}"), {})
        self.assertIsNotNone(valid(json.dumps({"decision": "deny", "reason": "[harness] x"})))
        for text in ("", "[]", "null", '{"decision": "allow"}', '{"decision": "deny", "reason": "x"}',
                     '{"decision": "deny", "reason": "[harness] x", "extra": 1}', "{} {}"):
            self.assertIsNone(valid(text), text)


class AgyObserverTest(AgyCase):
    def post(self, tool, args, **extra):
        value = self.payload(tool, args, hookEventName="PostToolUse", result="RESULT-TEXT-77", lastUserInput="USER-TEXT-55",
                             transcriptPath=str(self.root / "t.jsonl"))
        value.update(extra)
        return value

    def test_result_record_per_finished_call(self):
        self.run_hook(OBSERVER, self.post("write_file", {"Path": str(self.ws / "a.txt"), "Content": "CONTENT-33"}))
        self.run_hook(OBSERVER, self.post("run_command", {"CommandLine": "false"}, error="exit status 1"))
        events = self.evidence()
        self.assertEqual(len(events), 2)
        self.assertTrue(all(event["metadata"]["output_source"] == "post_call" for event in events))
        self.assertEqual(events[0]["metadata"]["outcome"], "host_reported_success")
        self.assertEqual(events[1]["metadata"]["outcome"], "host_reported_failure")
        self.assertEqual(events[1]["metadata"]["action_kind"], "execute")
        text = json.dumps(events)
        for secret in ("RESULT-TEXT-77", "USER-TEXT-55", "CONTENT-33", "exit status 1", "t.jsonl"):
            self.assertNotIn(secret, text)

    def test_never_decides_and_ignores_other_events(self):
        out, _ = self.run_hook(OBSERVER, self.payload("write_file", {"Path": "a"}))
        self.assertEqual(out, "")
        out, _ = self.run_hook(OBSERVER, "not json")
        self.assertEqual(out, "")
        self.assertFalse((self.dhf / "evidence").exists())


class AgyPerformanceTest(AgyCase):
    def test_launcher_end_to_end_overhead(self):
        """Launcher, inner Guard, and the three hosts' roots, against an empty hook in the same interleaved run.

        The launcher starts a second interpreter, so the bound is three empty
        starts: a Guard whose own work doubles is still over it. Far below the
        inner timeout of 10 seconds in any case.
        """
        empty = self.root / "empty.py"
        empty.write_text("import json, sys\njson.load(sys.stdin)\n", encoding="utf-8")
        payloads = {
            "allow": json.dumps(self.payload("write_file", {"Path": str(self.ws / "a.txt"), "Content": "x"})),
            "deny": json.dumps(self.payload("write_file", {"Path": str(self.home / ".gemini" / "config" / "hooks.json")})),
        }

        def once(script, text):
            started = time.perf_counter()
            run_with_input([sys.executable, "-I", "-B", str(script)], text, env=self.env)
            return time.perf_counter() - started

        for name, text in payloads.items():
            empty_runs, launcher_runs = [], []
            for _ in range(15):
                empty_runs.append(once(empty, text))
                launcher_runs.append(once(LAUNCHER, text))
            overhead = statistics.median(launcher_runs) - statistics.median(empty_runs)
            ratio = overhead / statistics.median(empty_runs)
            self.assertLessEqual(ratio, 3.0, f"{name}: launcher overhead {overhead:.3f}s is {ratio:.2f} empty starts")
            self.assertLess(max(launcher_runs), 3.0, f"{name}: slowest run {max(launcher_runs):.3f}s")


if __name__ == "__main__":
    unittest.main()
