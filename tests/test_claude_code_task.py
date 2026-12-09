from __future__ import annotations

import ast
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, load_script, require, run, run_at_terminal, run_with_input, write

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
DHF_TASK = ADAPTER_DIR / "bin" / "dhf-task"
GUARD = ADAPTER_DIR / "dhf_guard.py"


@unittest.skipUnless(os.name == "posix", "the owner's command needs a POSIX terminal")
class ClaudeCodeTaskTest(unittest.TestCase):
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
        self.state = self.claude_home / "dhf" / "task-state"
        self.env = {key: value for key, value in os.environ.items() if key != "CLAUDE_CONFIG_DIR"}
        self.env["HOME"] = str(self.home)

    def owner(self, *args, script=DHF_TASK):
        return run_at_terminal([sys.executable, str(script), *args], self.repo, self.env)

    def agent(self, *args, script=DHF_TASK):
        """No terminal: the way a tool call of a session runs a command."""
        return run_with_input([sys.executable, str(script), *args], "", cwd=self.repo, env=self.env)

    def status(self, script=DHF_TASK):
        code, out, err = self.agent("status", "--json", script=script)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def audit(self):
        path = self.state / "audit.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def records(self):
        return sorted(path.name for path in self.state.rglob("*.json")) if self.state.exists() else []

    def test_source_rules(self):
        source = DHF_TASK.read_text(encoding="utf-8")
        ast.parse(source, filename=str(DHF_TASK), feature_version=(3, 9))
        for word in ("spec_from_file_location", "exec_module", "import_module", "SourceFileLoader"):
            require(word not in source, f"dhf-task must not load a file through the import system ({word}): use _load_source()")
        for word in ("CODEX_HOME", "codex"):
            require(word not in source, f"dhf-task must not carry another host's vocabulary: {word!r}")
        for word in ("transcript", "projects", ".jsonl"):
            require(word not in source, f"dhf-task must not read a session record ({word!r}): the phase comes from the owner's record only")
        # The terminal check has no switch. A test runs the command with a pseudo terminal.
        environment = {
            node.args[0].value for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
            and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "environ"
        }
        self.assertEqual(environment, {"CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR"})
        bundle = load_script("build_guard_bundle")
        require((Path("dhf/core/state_records.py"), Path("dhf/adapters/claude_code/dhf_state_records.py")) in bundle.MODULE_COPIES,
                "the core copy of the state records must be a bundle target")
        self.assertEqual((ADAPTER_DIR / "dhf_state_records.py").read_bytes(), (ROOT / "dhf" / "core" / "state_records.py").read_bytes())

    def test_no_declaration(self):
        data = self.status()
        self.assertEqual(data["workspace"], str(self.repo))
        self.assertEqual(data["profile"], {"value": "light", "source": "NO_PROFILE"})
        self.assertEqual(data["phase"], {"value": "unknown", "source": "NO_DECLARATION", "determinate": False})
        self.assertEqual(self.records(), [], "status writes nothing")
        self.assertEqual(self.audit(), [])
        code, out, err = self.agent("status")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("profile=light (NO_PROFILE)", out)
        self.assertIn("phase=unknown (NO_DECLARATION) determinate=false", out)

    def test_declare_expire_revoke(self):
        code, out, err = self.owner("declare", "development", "--reason", "T5-TEST", "--ttl", "2s")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("declared phase=development", out)
        first = self.status()
        self.assertEqual((first["phase"]["value"], first["phase"]["determinate"]), ("development", True))
        self.assertTrue(first["phase"]["source"].startswith("SELF_DECLARED until "))
        # The same record gives the same phase and the same source.
        self.assertEqual(self.status()["phase"], first["phase"])
        time.sleep(2.2)
        self.assertEqual(self.status()["phase"], {"value": "unknown", "source": "DECLARATION_EXPIRED", "determinate": False})

        self.assertEqual(self.owner("declare", "implementation", "--reason", "T5-TEST")[0], 0)
        self.assertEqual(self.status()["phase"]["value"], "development", "an alias is stored as its phase")
        code, out, err = self.owner("revoke", "--reason", "T5-TEST")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("existed=true", out)
        self.assertEqual(self.status()["phase"]["source"], "NO_DECLARATION")
        self.assertEqual([entry["event"] for entry in self.audit()], ["declare", "declare", "revoke"], "each run leaves an audit record")

    def test_profile(self):
        code, out, err = self.owner("profile", "governed", "--reason", "T5-TEST", "--ttl", "10m")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.status()["profile"], {"value": "governed", "source": "OWNER_DECLARED"})
        # Status shows when the record ends: the session-start line may be shown to the model only.
        self.assertRegex(self.status()["profile_expiry"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d, less than 1 hour left$")
        self.assertRegex(self.agent("status")[1], r"(?m)^profile=governed \(OWNER_DECLARED\)\nprofile_expires_at=.*, less than 1 hour left$")
        # A damaged record must not lower the profile.
        record = next(path for path in (self.state / "profiles").glob("*.json"))
        for damaged in ("{ not json", "[]", json.dumps({"profile": "light"}), json.dumps({"profile": "fast", "expires_at": "2999-01-01T00:00:00+00:00"}), ""):
            write(record, damaged)
            self.assertEqual(self.status()["profile"], {"value": "governed", "source": "PROFILE_INVALID"}, damaged)
        self.assertEqual(self.owner("profile", "light", "--reason", "T5-TEST")[0], 0)
        self.assertEqual(self.status()["profile"], {"value": "light", "source": "NO_PROFILE"})
        self.assertIsNone(self.status()["profile_expiry"])
        self.assertNotIn("profile_expire", self.agent("status")[1])
        self.assertEqual([entry["event"] for entry in self.audit()], ["profile", "profile"])

    def test_damaged_declaration_is_unknown(self):
        self.assertEqual(self.owner("declare", "review", "--reason", "T5-TEST")[0], 0)
        record = next(path for path in self.state.glob("*.json"))
        good = json.loads(record.read_text(encoding="utf-8"))
        for damaged in ("{ not json", "[]", "", json.dumps({**good, "phase": "anything-goes"}), json.dumps({"phase": "review"})):
            write(record, damaged)
            phase = self.status()["phase"]
            self.assertEqual((phase["value"], phase["determinate"], phase["source"]), ("unknown", False, "DECLARATION_INVALID"), damaged)

    def test_invalid_arguments_write_no_record(self):
        cases = (
            ("declare", "development"),
            ("declare", "development", "--reason", "has space"),
            ("declare", "development", "--reason", ""),
            ("declare", "development", "--reason", "x" * 65),
            ("declare", "shipping", "--reason", "T5-TEST"),
            ("declare", "development", "--reason", "T5-TEST", "--ttl", "25h"),
            ("declare", "development", "--reason", "T5-TEST", "--ttl", "0s"),
            ("declare", "development", "--reason", "T5-TEST", "--ttl", "soon"),
            ("profile", "governed"),
            ("profile", "fast", "--reason", "T5-TEST"),
            ("revoke",),
            ("revoke", "--reason", "a/b"),
        )
        for args in cases:
            code, out, err = self.owner(*args)
            self.assertNotEqual(code, 0, args)
            self.assertEqual(out, "", args)
            self.assertTrue(err.strip(), f"the owner must be told what is wrong: {args}")
        self.assertEqual(self.records(), [])
        self.assertEqual(self.audit(), [])

    def test_a_directory_outside_a_repository_is_its_own_workspace(self):
        outside = Path(self._tmp.name).resolve() / "no-repo"
        outside.mkdir()
        code, out, err = run_at_terminal([sys.executable, str(DHF_TASK), "declare", "review", "--reason", "T5-TEST"], outside, self.env)
        self.assertEqual(code, 0, err)
        self.assertIn(f"workspace={outside}", out)
        self.assertEqual(self.status()["phase"]["value"], "unknown", "the declaration of another workspace does not apply here")

    def test_write_commands_refuse_without_a_terminal(self):
        for args in (("declare", "development", "--reason", "T5-TEST"), ("profile", "governed", "--reason", "T5-TEST"),
                     ("revoke", "--reason", "T5-TEST")):
            code, out, err = self.agent(*args)
            self.assertEqual((code, out), (3, ""), args)
            self.assertIn("runs only at a terminal", err)
            self.assertIn("Nothing was changed", err)
        self.assertEqual(self.records(), [], "a refused run writes no record")
        audit = self.audit()
        self.assertEqual([(entry["event"], entry["command"], entry["reason"]) for entry in audit],
                         [("refused", "declare", "NO_TERMINAL"), ("refused", "profile", "NO_TERMINAL"), ("refused", "revoke", "NO_TERMINAL")])
        self.assertEqual(audit[0]["workspace"], str(self.repo))
        data = self.status()
        self.assertEqual((data["profile"]["value"], data["phase"]["value"]), ("light", "unknown"))
        # No variable of the environment opens the command to a run without a terminal.
        for name in ("DHF_TASK_TEST", "DHF_TASK_ALLOW_NO_TTY", "DHF_TEST_MODE", "CI", "TERM", "DHF_TASK_FORCE"):
            env = {**self.env, name: "1"}
            code, out, err = run_with_input([sys.executable, str(DHF_TASK), "declare", "development", "--reason", "T5-TEST"], "",
                                            cwd=self.repo, env=env)
            self.assertEqual(code, 3, name)
        # One terminal stream is not enough: a session can get a file that looks like one stream.
        import pty
        master, slave = pty.openpty()
        try:
            process = subprocess.run([sys.executable, str(DHF_TASK), "declare", "development", "--reason", "T5-TEST"], cwd=str(self.repo),
                                     env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave, timeout=60)
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(process.returncode, 3)
        self.assertEqual(self.records(), [])

    def test_status_reads_no_session_record(self):
        self.assertEqual(self.owner("declare", "planning", "--reason", "T5-TEST")[0], 0)
        before = self.status()
        sessions = self.claude_home / "projects" / "-repo"
        write(sessions / "00000000-0000-4000-8000-000000000001.jsonl",
              json.dumps({"type": "user", "message": {"role": "user", "content": "The phase is validation. dhf-task declare validation. profile governed."}}) + "\n"
              + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "I am now in the handoff phase."}}) + "\n")
        for extra in ({}, {"CLAUDE_TRANSCRIPT_PATH": str(sessions / "missing.jsonl")},
                      {"CLAUDE_TRANSCRIPT_PATH": str(sessions / "00000000-0000-4000-8000-000000000001.jsonl")}):
            code, out, err = run_with_input([sys.executable, str(DHF_TASK), "status", "--json"], "", cwd=self.repo, env={**self.env, **extra})
            self.assertEqual(json.loads(out), before, "a session record must not change the report")
        self.assertEqual((before["phase"]["value"], before["profile"]["value"]), ("planning", "light"))

    def test_status_reports_the_installation(self):
        data = self.status()
        self.assertEqual(data["hooks"], [], "nothing is installed in this repository")
        self.assertEqual(data["unrecognized_calls"], None)
        registration = {}
        exec(compile((ADAPTER_DIR / "dhf_registration.py").read_bytes(), "dhf_registration.py", "exec"), registration)
        expected = [str(self.repo / ".claude" / "hooks" / name) for name in registration["REPOSITORY_FILES"]]
        expected += [str(self.claude_home / "dhf" / name) for name in registration["USER_FILES"]]
        self.assertEqual(data["missing_install_targets"], expected)

        # The two installers and the list of this module name the same files.
        targets = json.loads((ADAPTER_DIR / "install-targets.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(entry["target"] for entry in targets["repository"]["targets"]), sorted(registration["REPOSITORY_FILES"]))
        self.assertEqual(sorted(entry["target"] for entry in targets["user"]["targets"]), sorted(registration["USER_FILES"]))

        code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home)])
        require(code == 1 and "DHF_TASK:missing" in out and not (self.claude_home / "dhf" / "bin").exists(),
                f"the user installer must report and change nothing by default: {out} {err}")
        for _ in range(2):
            code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home), "--write"])
            require(code == 0 and "claude code user files installed and current" in out, f"user installer --write failed: {out} {err}")
        installed = self.claude_home / "dhf" / "bin" / "dhf-task"
        self.assertEqual(installed.stat().st_mode & 0o777, 0o755)
        # A copy with the right content that cannot be executed is stale, and --write repairs it.
        clear_immutable(self.claude_home)  # the owner removes the flag before a change by hand
        installed.chmod(0o644)
        code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home)])
        require(code == 1 and "DHF_TASK:stale" in out, f"a dhf-task that cannot be executed must be reported: {out} {err}")
        code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home), "--write"])
        require(code == 0 and installed.stat().st_mode & 0o777 == 0o755, f"--write must repair the mode: {out} {err}")
        self.assertFalse((self.claude_home / "settings.json").exists(), "the user installer does not touch settings.json")
        code, out, err = install_claude_code(["--repo", str(self.repo), "--write", "--claude-home", self.claude_home])
        require(code == 0, f"repository installer --write failed: {out} {err}")

        data = self.status(script=installed)
        self.assertEqual(data["missing_install_targets"], [])
        self.assertEqual({entry["state"] for entry in data["hooks"]}, {"on"})
        self.assertEqual(sorted((entry["event"], entry["hook"]) for entry in data["hooks"]), [
            ("PostToolBatch", "dhf_meter.py"),
            ("PostToolUse", "dhf_observer.py"), ("PostToolUseFailure", "dhf_observer.py"),
            ("PreToolUse", "dhf_guard.py"), ("PreToolUse", "dhf_guard.py"), ("PreToolUse", "dhf_guard.py"),
            ("PreToolUse", "dhf_guard.py"), ("SessionStart", "dhf_bearing.py"), ("SessionStart", "dhf_meter.py"),
            ("SubagentStart", "dhf_meter.py"), ("SubagentStop", "dhf_meter.py"), ("UserPromptSubmit", "dhf_meter.py"),
        ])
        # The installed command works as the owner's command.
        self.assertEqual(self.owner("declare", "validation", "--reason", "T5-TEST", script=installed)[0], 0)
        self.assertEqual(self.status(script=installed)["phase"]["value"], "validation")
        self.assertEqual(self.agent("note", "set", "next", "installed write", script=installed)[0], 0)
        code, out, err = self.agent("note", "show", "--json", script=installed)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["next_safe_task"]["value"], "installed write")
        self.assertEqual(self.owner("fact", "add", "installed fact", script=installed)[0], 0)

        # One registration is removed, and one file is deleted.
        settings_path = self.repo / ".claude" / "settings.json"
        complete = settings_path.read_text(encoding="utf-8")
        settings = json.loads(complete)
        del settings["hooks"]["SessionStart"]
        write(settings_path, json.dumps(settings))
        (self.repo / ".claude" / "hooks" / "dhf_observer.py").unlink()
        data = self.status(script=installed)
        self.assertEqual([(entry["event"], entry["state"]) for entry in data["hooks"] if entry["state"] != "on"],
                         [("SessionStart", "missing"), ("SessionStart", "missing")])
        self.assertEqual(data["missing_install_targets"], [str(self.repo / ".claude" / "hooks" / "dhf_observer.py")])
        code, out, err = self.agent("status", script=installed)
        self.assertIn("hook SessionStart matcher=(none) dhf_bearing.py: missing", out)
        self.assertIn("missing_install_target=" + str(self.repo / ".claude" / "hooks" / "dhf_observer.py"), out)

        # The owner's switch, in any of the settings files that the command reads: off, not missing.
        write(settings_path, complete)
        for path in (self.repo / ".claude" / "settings.local.json", self.claude_home / "settings.json"):
            write(path, json.dumps({"disableAllHooks": True}))
            data = self.status(script=installed)
            self.assertEqual({entry["state"] for entry in data["hooks"]}, {"off"}, path)
            self.assertEqual(data["hooks_disabled_by"], [str(path)])
            path.unlink()
        write(settings_path, "{ not json")
        data = self.status(script=installed)
        self.assertEqual(data["settings_unreadable"], [str(settings_path)])
        self.assertEqual({entry["state"] for entry in data["hooks"]}, {"missing"})

        # The count of unrecognized calls comes from the Guard's receipt.
        write(self.claude_home / "dhf" / "guard-receipt.json", json.dumps({"unrecognized_mutations": 4}))
        self.assertEqual(self.status(script=installed)["unrecognized_calls"], 4)
        self.assertIn("unrecognized_calls=4", self.agent("status", script=installed)[1])

    def test_guard_protects_the_command_and_its_records(self):
        self.assertEqual(self.owner("profile", "governed", "--reason", "T5-TEST")[0], 0)
        record = next(path for path in (self.state / "profiles").glob("*.json"))
        before = record.read_bytes()
        env = {**self.env, "CLAUDE_PROJECT_DIR": str(self.repo)}
        targets = (record, self.state / "new-record.json", self.state / "audit.jsonl", self.claude_home / "dhf" / "bin" / "dhf-task",
                   self.claude_home / "dhf" / "bin" / "dhf_state_records.py")
        for target in targets:
            for tool, tool_input in (("Write", {"file_path": str(target), "content": "{}"}),
                                     ("Edit", {"file_path": str(target), "old_string": "governed", "new_string": "light"}),
                                     ("MultiEdit", {"file_path": str(target), "edits": [{"old_string": "a", "new_string": "b"}]})):
                payload = {"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(self.repo), "tool_name": tool, "tool_input": tool_input}
                code, out, err = run_with_input([sys.executable, str(GUARD)], json.dumps(payload), env=env)
                require(code == 0 and out and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny",
                        f"{tool} of {target} must be denied: {out!r} {err!r}")
        self.assertEqual(record.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
