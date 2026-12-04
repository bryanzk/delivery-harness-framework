from __future__ import annotations

import json
import os
import shutil
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, require, run, run_with_input, write

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
GUARD = ADAPTER_DIR / "dhf_guard.py"

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import guard_core
    import state_records
finally:
    sys.path.pop(0)

DECLARE_HINT = "dhf-task declare development --reason <CODE>"


def fixture_base():
    """A directory for the fixtures that is not inside `/tmp`.

    The governed profile lets a session write in `/tmp`, so a fixture there is
    never outside the boundary. On Linux the default temp directory is `/tmp`.
    """
    shared = os.path.realpath("/tmp")
    for candidate in (tempfile.gettempdir(), "/var/tmp"):
        real = os.path.realpath(candidate)
        if real != shared and not real.startswith(shared + os.sep) and os.access(real, os.W_OK):
            return real
    raise unittest.SkipTest("no temp directory outside /tmp on this machine")


class ClaudeCodeGovernedTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=fixture_base())
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.claude_home = self.home / ".claude"
        self.claude_home.mkdir(parents=True)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        run(["git", "init", "-q", str(self.repo)], cwd=self.root)
        self.other = self.root / "other-repo"
        self.other.mkdir()
        run(["git", "init", "-q", str(self.other)], cwd=self.root)
        self.state = self.claude_home / "dhf" / "task-state"
        self.scope = self.claude_home / "dhf" / "runtime" / "harness-scope.json"
        self.tmpdir = self.root / "tmpdir"
        self.tmpdir.mkdir()
        self.env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE"}}
        self.env.update({"HOME": str(self.home), "CLAUDE_PROJECT_DIR": str(self.repo), "TMPDIR": str(self.tmpdir)})

    # The owner's records, written the way dhf-task writes them.
    def profile(self, name="governed", workspace=None):
        record, reason = state_records.write_profile(self.state, str(workspace or self.repo), name, "T6-TEST", "10m")
        require(record is not None, reason)

    def declare(self, phase, workspace=None):
        record, reason = state_records.write_declaration(self.state, str(workspace or self.repo), phase, "T6-TEST", "10m", None)
        require(record is not None, reason)

    def call(self, tool, tool_input, script=GUARD, cwd=None, expect_stderr=False):
        payload = {"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(cwd or self.repo),
                   "tool_name": tool, "tool_input": tool_input}
        code, out, err = run_with_input([sys.executable, str(script)], json.dumps(payload), env=self.env)
        self.assertEqual(code, 0, err)
        if not expect_stderr:
            self.assertEqual(err, "", f"{tool} {tool_input}")
        if not out:
            return "", ""
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((output["hookEventName"], output["permissionDecision"]), ("PreToolUse", "deny"))
        reason = output["permissionDecisionReason"]
        self.assertTrue(reason.startswith("[harness] "))
        return reason[len("[harness] "):].split(" ", 1)[0], reason

    def code(self, tool, tool_input, **options):
        return self.call(tool, tool_input, **options)[0]

    def write_call(self, path, **options):
        return self.code("Write", {"file_path": str(path), "content": "x"}, **options)

    def receipt(self):
        return json.loads((self.claude_home / "dhf" / "guard-receipt.json").read_text(encoding="utf-8"))

    def test_light_profile_shell_calls_give_no_output(self):
        for command in ("ls -la", "cat ~/.ssh/id_rsa", f"rm -rf {self.repo}/build", "echo hi > ~/.claude/settings.json", ""):
            self.assertEqual(self.call("Bash", {"command": command, "description": "x"}), ("", ""), command)
        self.assertEqual(self.code("Bash", {}), "")
        self.assertEqual(self.code("Bash", {"command": 5}), "")
        receipt = self.receipt()
        self.assertEqual((receipt["profile"], receipt["phase"], receipt["blocks"], receipt["boundary_declaration"]), ("light", None, 0, "absent"))
        self.assertEqual(receipt["last_tool_name"], "Bash")

    def test_owner_command_in_a_shell_call_is_blocked_in_every_profile(self):
        blocked = (
            "dhf-task declare development --reason X",
            "~/.claude/dhf/bin/dhf-task profile light --reason X",
            '"$HOME/.claude/dhf/bin/dhf-task" revoke --reason X',
            "python3 ~/.claude/dhf/bin/dhf-task declare development --reason X",
            "cd /tmp && dhf-task grant deploy --once",
            "dhf-task revoke-grant feature_delivery --reason X",
            "true; dhf-task --help declare",
            "dhf-task 'declare' development --reason X",
            'dhf-task "pro""file" governed --reason X',
            'dhf-task "de""clare" development --reason X',
            "dhf-task de'cla're development --reason X",
            "dhf-task de\\clare development --reason X",
            "dhf-task de\\\nclare development --reason X",
            'dhf-"task" declare development --reason X',
            "dhf\\-task 'revoke' --reason X",
            '"dhf-task" --reason "a;b" declare development',
            "dhf-task declare>/dev/null development --reason X",
            "dhf-task 2>/dev/null declare development --reason X",
            "dhf-task declare</dev/null development --reason X",
            "(dhf-task declare)",
            # A disk that ignores letter case runs the same file under these names.
            "DHF-TASK profile light --reason X",
            "~/.claude/dhf/bin/Dhf-Task revoke",
            "echo $(dhf-task revoke)",
            "echo `dhf-task profile`",
            "x=$(dhf-task --reason X grant)",
            "dhf-task $SUB development --reason X",
            "dhf-task `echo declare` development --reason X",
            "dhf-task \\\ndeclare development --reason X",
            "script -q /dev/null dhf-task declare development --reason X",
            "echo 'run dhf-task declare development'",
        )
        allowed = (
            "dhf-task status",
            "~/.claude/dhf/bin/dhf-task status --json",
            "dhf-task grant-check deploy",
            "cat ~/.claude/dhf/bin/dhf-task",
            "grep -n declare dhf/adapters/claude_code/bin/dhf-task",
            "ls dhf-task-notes && echo declare",
            "dhf-task status; git revoke-something; echo profile",
            "python3 my-dhf-task.py declare",
            "dhf-task status 'declare>x'",
        )
        for profile in ("light", "governed"):
            if profile == "governed":
                self.profile()
                self.declare("development")
            for command in blocked:
                code, reason = self.call("Bash", {"command": command})
                self.assertEqual(code, "owner_command_from_session", f"{profile}: {command!r}")
                self.assertIn("the owner runs them in a terminal", reason)
            for command in allowed:
                # The governed profile has a second rule: a command that names a protected path is blocked.
                # The directory of dhf-task is one. There the read-only subcommands run by the bare name.
                names_protected_path = profile == "governed" and ".claude/dhf/" in command
                self.assertEqual(self.code("Bash", {"command": command}),
                                 "governed_command_names_protected_path" if names_protected_path else "", f"{profile}: {command!r}")
        self.assertEqual(self.receipt()["last_decision"], "allow")

    def test_governed_without_a_declaration(self):
        self.profile()
        code, reason = self.call("Write", {"file_path": str(self.repo / "a.txt"), "content": "x"})
        self.assertEqual(code, "governed_write_without_phase")
        self.assertIn(DECLARE_HINT, reason, "the block must say how to declare a phase")
        self.assertEqual(self.code("Edit", {"file_path": str(self.repo / "a.txt"), "old_string": "a", "new_string": "b"}), "governed_write_without_phase")
        self.assertEqual(self.code("NotebookEdit", {"notebook_path": str(self.repo / "n.ipynb")}), "governed_write_without_phase")
        for tool, tool_input in (("Read", {"file_path": str(self.repo / "a.txt")}), ("Glob", {"pattern": "*.py"}),
                                 ("Grep", {"pattern": "x", "path": str(self.repo)}), ("Bash", {"command": "ls"})):
            self.assertEqual(self.code(tool, tool_input), "", f"{tool} is not a write")
        receipt = self.receipt()
        self.assertEqual((receipt["profile"], receipt["phase"]), ("governed", None), "the receipt holds the real profile and phase")
        # Another workspace has no profile: light.
        self.env["CLAUDE_PROJECT_DIR"] = str(self.other)
        self.assertEqual(self.write_call(self.other / "a.txt", cwd=self.other), "")
        self.assertEqual(self.receipt()["profile"], "light")

    def test_governed_with_a_phase_that_forbids_writes(self):
        self.profile()
        for phase in ("planning", "review", "validation", "handoff"):
            self.declare(phase)
            code, reason = self.call("Write", {"file_path": str(self.repo / "a.txt"), "content": "x"})
            self.assertEqual(code, "governed_phase_forbids_write", phase)
            self.assertIn(DECLARE_HINT, reason)
        self.assertEqual(self.receipt()["phase"], "handoff")
        # An expired or damaged declaration is no declaration.
        record = next(path for path in self.state.glob("*.json"))
        write(record, "{ not json")
        self.assertEqual(self.write_call(self.repo / "a.txt"), "governed_write_without_phase")

    def test_governed_development_and_the_boundary(self):
        self.profile()
        self.declare("development")
        (self.repo / "src").mkdir()
        self.assertEqual(self.write_call(self.repo / "src" / "a.txt"), "")
        self.assertEqual(self.write_call("src/b.txt"), "", "a relative path is inside the workspace")
        self.assertEqual(self.receipt()["phase"], "development")
        outside = self.root / "outside"
        outside.mkdir()
        code, reason = self.call("Write", {"file_path": str(outside / "a.txt"), "content": "x"})
        self.assertEqual(code, "governed_write_outside_workspace")
        self.assertIn("harness-scope.json", reason)
        # Another workspace is outside this one.
        self.assertEqual(self.write_call(self.other / "a.txt"), "governed_write_outside_workspace")
        # A link inside the workspace that leads out of it.
        os.symlink(outside, self.repo / "link-out")
        self.assertEqual(self.write_call(self.repo / "link-out" / "a.txt"), "governed_write_outside_workspace")
        os.symlink(outside / "target.txt", self.repo / "link-file")
        self.assertEqual(self.write_call(self.repo / "link-file"), "governed_write_outside_workspace")
        self.assertEqual(self.write_call(self.repo / "src" / ".." / ".." / "outside" / "a.txt"), "governed_write_outside_workspace")
        # The temp directories are in the write set.
        self.assertEqual(self.write_call(self.tmpdir / "scratch.txt"), "")
        # The fixed protections stay on, with a phase and inside the workspace.
        self.assertEqual(self.write_call(self.repo / ".claude" / "settings.json"), "active_control_plane_mutation")
        self.assertEqual(self.write_call(self.claude_home / "dhf" / "task-state" / "x.json"), "active_control_plane_mutation")
        self.assertEqual(self.code("Read", {"file_path": str(self.home / ".ssh" / "id_rsa")}), "credential_target_access")
        # The session's cwd does not move the workspace: it is where the session started.
        self.assertEqual(self.write_call(outside / "a.txt", cwd=outside), "governed_write_outside_workspace")

    def test_boundary_declaration(self):
        extra = self.root / "extra"
        extra.mkdir()
        guarded = self.root / "guarded"
        guarded.mkdir()
        # Absent: the fixed protections work, and a root of the declaration is not known.
        self.assertEqual(self.write_call(self.claude_home / "settings.json"), "active_control_plane_mutation")
        self.assertEqual(self.write_call(guarded / "a.txt"), "")
        self.assertEqual(self.receipt()["boundary_declaration"], "absent")

        write(self.scope, json.dumps({"schema_version": 1, "protected_roots": [str(guarded)], "extra_write_roots": [str(extra)]}))
        # A protected root of the declaration is protected in the light profile too.
        self.assertEqual(self.write_call(guarded / "a.txt"), "active_control_plane_mutation")
        self.assertEqual(self.write_call(guarded / "deep" / "a.txt"), "active_control_plane_mutation")
        self.assertEqual(self.code("Read", {"file_path": str(guarded / "a.txt")}), "", "a protected root can be read")
        self.assertEqual(self.receipt()["boundary_declaration"], "declared")
        self.assertEqual(self.write_call(self.scope), "active_control_plane_mutation", "the declaration itself is protected")

        self.profile()
        self.declare("development")
        self.assertEqual(self.write_call(extra / "a.txt"), "", "the allowed write set")
        os.symlink(guarded, extra / "to-guarded")
        self.assertEqual(self.write_call(extra / "to-guarded" / "a.txt"), "active_control_plane_mutation")
        self.assertEqual(self.write_call(self.root / "elsewhere.txt"), "governed_write_outside_workspace")

        # Damaged: the narrowest write set, and the receipt says so.
        for damaged in ("{ not json", "[]", json.dumps({"extra_write_roots": "everything"}), json.dumps({"protected_roots": [3]}),
                        json.dumps({"extra_write_roots": [""]})):
            write(self.scope, damaged)
            self.assertEqual(self.write_call(self.repo / "a.txt"), "", damaged)
            self.assertEqual(self.receipt()["boundary_declaration"], "invalid", damaged)
            self.assertEqual(self.write_call(extra / "a.txt"), "governed_write_outside_workspace", damaged)
            self.assertEqual(self.write_call(self.tmpdir / "scratch.txt"), "governed_write_outside_workspace", damaged)
            self.assertEqual(self.write_call(self.claude_home / "settings.json"), "active_control_plane_mutation", damaged)

    def test_boundary_verdict_has_three_states(self):
        workspace = os.path.realpath(self.repo)
        outside = self.root / "outside"
        outside.mkdir()
        protected = self.root / "protected-root"
        protected.mkdir()
        os.symlink(outside, self.repo / "link-out")
        os.symlink(protected, self.repo / "link-protected")
        guard_core.configure(control_roots=(str(protected),))
        self.addCleanup(guard_core.configure)

        def verdict(path):
            return guard_core.boundary_verdict(guard_core._target_identity(str(path), workspace), (workspace,))

        self.assertEqual(verdict(self.repo / "a.txt"), "inside")
        self.assertEqual(verdict("sub/dir/a.txt"), "inside")
        self.assertEqual(verdict(outside / "a.txt"), "outside")
        self.assertEqual(verdict(self.other / "a.txt"), "outside")
        self.assertEqual(verdict(self.repo / "link-out" / "a.txt"), "outside")
        self.assertEqual(verdict(self.repo / ".." / "outside" / "a.txt"), "outside")
        self.assertEqual(verdict(protected / "a.txt"), "protected")
        self.assertEqual(verdict(self.repo / "link-protected" / "a.txt"), "protected")
        self.assertEqual(verdict(Path.home() / ".ssh" / "id_rsa"), "protected")
        self.assertEqual(guard_core.boundary_verdict(guard_core._target_identity(str(outside / "a.txt"), workspace), ()), "outside")

    def test_governed_shell_calls(self):
        self.profile()
        key = self.home / ".ssh" / "id_rsa"
        for command in (f"cat {key}", "cat ~/.ssh/id_rsa", "ls ~/.claude/hooks", f"echo x >> {self.claude_home}/settings.json",
                        f"cat {self.claude_home}/dhf/task-state/audit.jsonl", "cp a ~/.zshrc"):
            code, reason = self.call("Bash", {"command": command})
            self.assertEqual(code, "governed_command_names_protected_path", command)
            self.assertIn("the owner runs such a command in a terminal", reason)
        for command in ("ls -la", "git status", f"cat {self.repo}/README.md", "python3 -m unittest"):
            self.assertEqual(self.code("Bash", {"command": command}), "", command)
        self.assertEqual(self.receipt()["profile"], "governed")

        # The command rule cannot be loaded: a governed check that cannot run blocks.
        lone = self.root / "lone-hooks"
        lone.mkdir()
        for name in ("dhf_guard.py", "dhf_state_records.py"):
            shutil.copy(ADAPTER_DIR / name, lone / name)
        code, reason = self.call("Bash", {"command": "ls"}, script=lone / "dhf_guard.py")
        self.assertEqual(code, "governed_command_rule_unavailable")
        self.assertIn("installs the adapter again", reason)
        write(lone / "dhf_command_rule.py", "raise RuntimeError('injected')\n")
        self.assertEqual(self.code("Bash", {"command": "ls"}, script=lone / "dhf_guard.py"), "governed_command_rule_unavailable")
        # In the light profile the same hook loads no rule file and decides nothing.
        self.profile("light")
        self.assertEqual(self.code("Bash", {"command": "cat ~/.ssh/id_rsa"}, script=lone / "dhf_guard.py"), "")

    def test_write_call_that_cannot_be_read(self):
        unreadable = (("Write", {"content": "x"}), ("Write", {"file_path": 3, "content": "x"}), ("Edit", {"old_string": "a", "new_string": "b"}),
                      ("MultiEdit", {"file_path": str(self.repo / "a.txt")}), ("NotebookEdit", {}), ("Write", "not an object"))
        # Light profile: recorded, not blocked.
        for index, (tool, tool_input) in enumerate(unreadable, start=1):
            self.assertEqual(self.code(tool, tool_input), "", f"light: {tool} {tool_input}")
            receipt = self.receipt()
            self.assertEqual((receipt["unrecognized_mutations"], receipt["blocks"]), (index, 0))
            self.assertEqual((receipt["last_unrecognized"]["tool_name"], receipt["last_unrecognized"]["target_unresolved"]), (tool, True))
        # Governed profile: blocked, and counted too. A phase does not open it.
        self.profile()
        self.declare("development")
        for index, (tool, tool_input) in enumerate(unreadable, start=1):
            code, reason = self.call(tool, tool_input)
            self.assertEqual(code, "governed_unrecognized_mutation", f"governed: {tool} {tool_input}")
            self.assertIn("the target is not resolved", reason)
            receipt = self.receipt()
            self.assertEqual((receipt["unrecognized_mutations"], receipt["blocks"]), (len(unreadable) + index, index))
        self.assertEqual(self.receipt()["last_reason_code"], "governed_unrecognized_mutation")

    def test_tools_that_the_adapter_does_not_judge(self):
        for profile in ("light", "governed"):
            if profile == "governed":
                self.profile()
            for tool in ("Agent", "Skill", "ToolSearch", "TodoWrite", "WebFetch", "mcp__server__write_file", "mcp__linear__save_issue"):
                self.assertEqual(self.code(tool, {"file_path": str(self.home / ".ssh" / "id_rsa"), "x": 1}), "", f"{profile}: {tool}")
            receipt = self.receipt()
            self.assertEqual((receipt["unclassified_calls"], receipt["last_unclassified_tool"], receipt["unrecognized_mutations"]), (0, None, 0))
        # A tool name that the adapter does not know is counted, in both profiles, and not blocked.
        self.assertEqual(self.code("NewWriteTool", {"file_path": str(self.repo / "a.txt")}), "")
        self.profile("light")
        self.assertEqual(self.code("AnotherTool", {}), "")
        receipt = self.receipt()
        self.assertEqual((receipt["unclassified_calls"], receipt["last_unclassified_tool"], receipt["blocks"]), (2, "AnotherTool", 0))
        self.assertEqual(self.code("Read", {"file_path": str(self.repo / "a.txt")}), "")
        self.assertEqual((self.receipt()["unclassified_calls"], self.receipt()["last_unclassified_tool"]), (2, "AnotherTool"))

    def test_guard_fault_in_the_governed_profile(self):
        """The Guard cannot load the owner's records: write calls are blocked, every other call goes on."""
        self.profile()
        self.declare("development")
        lone = self.root / "lone-hooks"
        lone.mkdir()
        shutil.copy(GUARD, lone / "dhf_guard.py")
        script = lone / "dhf_guard.py"
        for tool, tool_input in (("Write", {"file_path": str(self.repo / "a.txt"), "content": "x"}),
                                 ("Edit", {"file_path": str(self.repo / "a.txt"), "old_string": "a", "new_string": "b"}),
                                 ("NotebookEdit", {"notebook_path": str(self.repo / "n.ipynb")})):
            self.assertEqual(self.code(tool, tool_input, script=script, expect_stderr=True), "guard_fault", tool)
        for tool, tool_input in (("Read", {"file_path": str(self.repo / "a.txt")}), ("Bash", {"command": "ls"}), ("Agent", {"prompt": "x"})):
            self.assertEqual(self.code(tool, tool_input, script=script, expect_stderr=True), "", tool)
        # A damaged profile record is governed, not light.
        record = next(path for path in (self.state / "profiles").glob("*.json"))
        write(record, "{ not json")
        write(next(path for path in self.state.glob("*.json")), "{ not json")
        self.assertEqual(self.write_call(self.repo / "a.txt"), "governed_write_without_phase")

    def test_control_plane_of_the_adapter_under_other_spellings(self):
        base = self.claude_home / "dhf"
        targets = [base / "bin" / "dhf-task", base / "task-state" / "audit.jsonl", base / "runtime" / "harness-scope.json"]
        for target in targets:
            write(target, "fixture\n")
        os.symlink(base, self.repo / "dhf-link")
        os.symlink(base / "bin", self.repo / "bin-link")
        for target in targets:
            relative = target.relative_to(base)
            hard = self.repo / ("hard-" + target.name)
            os.link(target, hard)
            spellings = [str(target), str(self.repo / "dhf-link" / relative), "~/.claude/dhf/" + str(relative),
                         "$HOME/.claude/dhf/" + str(relative), str(self.repo / "dhf-link" / relative.parent / ".." / relative), str(hard)]
            for spelling in spellings:
                self.assertEqual(self.write_call(spelling), "active_control_plane_mutation", spelling)
                self.assertEqual(self.code("Edit", {"file_path": spelling, "old_string": "a", "new_string": "b"}), "active_control_plane_mutation", spelling)
        self.assertEqual(self.write_call(self.repo / "bin-link" / "new-tool"), "active_control_plane_mutation")
        for name in ("bin", "task-state", "runtime"):
            self.assertEqual(self.write_call(base / name / "__pycache__" / "x.cpython-39.pyc"), "active_control_plane_mutation")

    def test_phase_policy_of_the_core(self):
        phases = set(state_records.DECLARABLE_PHASES.values())
        self.assertEqual({phase for phase in phases if state_records.phase_permits_write(phase)}, {"development"})
        for value in (None, "", "ship", 5, ["development"]):
            self.assertFalse(state_records.phase_permits_write(value))
        # The other adapter reads the same answer from its policy file.
        policy = json.loads((ROOT / "dhf" / "adapters" / "codex" / "runtime" / "tool-policy.json").read_text(encoding="utf-8"))
        for phase in sorted(phases):
            self.assertEqual(bool(policy["phases"][phase]["allow_repo_write"]), state_records.phase_permits_write(phase), phase)
        self.assertEqual(state_records.declared_phase(self.state, str(self.repo)), (None, "NO_DECLARATION"))
        self.declare("implementation")
        self.assertEqual(state_records.declared_phase(self.state, str(self.repo)), ("development", "SELF_DECLARED"))

    def test_light_profile_cost_of_the_new_registrations(self):
        """Bash and every other tool now start the Guard. In the light profile it must return at once.

        The time is judged against a hook that reads its input and exits, measured
        in the same interleaved run: a fixed time would pass or fail with the machine.
        """
        empty = self.root / "empty_hook.py"
        write(empty, "import json\nimport sys\njson.load(sys.stdin)\n")
        payloads = {
            "shell": {"tool_name": "Bash", "tool_input": {"command": "git status && ls -la", "description": "x"}},
            "other_tool": {"tool_name": "mcp__server__tool", "tool_input": {"query": "x"}},
        }

        def measure(payload, rounds):
            text = json.dumps({"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(self.repo), **payload})
            timings = {"guard": [], "empty": []}
            for index in range(rounds):
                for name in (("guard", "empty") if index % 2 == 0 else ("empty", "guard")):
                    started = time.perf_counter()
                    code, out, err = run_with_input([sys.executable, str(GUARD if name == "guard" else empty)], text, env=self.env)
                    timings[name].append(time.perf_counter() - started)
                    require(code == 0 and out == "", f"the light profile decides nothing here: {out!r} {err!r}")
            return (statistics.median(timings["guard"]) - statistics.median(timings["empty"])) / statistics.median(timings["empty"])

        for name, payload in payloads.items():
            ratio = measure(payload, 40)
            if ratio > 0.75:
                ratio = measure(payload, 40)  # a pause of a shared machine: judge a second run
            require(ratio <= 0.75, f"{name}: the Guard costs {ratio:.2f} of an empty hook above an empty hook in the light profile (limit 0.75)")


if __name__ == "__main__":
    unittest.main()
