from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, require, run_with_input, write

CODEX_GUARD = ROOT / "dhf" / "adapters" / "codex" / "hooks" / "harness_guard.py"
CLAUDE_CODE_GUARD = ROOT / "dhf" / "adapters" / "claude_code" / "dhf_guard.py"
AGY_LAUNCHER = ROOT / "dhf" / "adapters" / "agy" / "dhf_agy_launcher.py"
AGY_GUARD = ROOT / "dhf" / "adapters" / "agy" / "dhf_agy_guard.py"
REASON = re.compile(r"\[harness\] ([a-z_]+)")


class CrossAdapterTest(unittest.TestCase):
    def test_one_action_gets_one_verdict_from_every_adapter(self):
        """The rule is in the core, so a write or a read of the same file gets the same verdict on each host.

        A difference means that an adapter decides something by itself: move that rule to dhf/core.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            project = root / "project"
            (project / ".git").mkdir(parents=True)
            write(project / "a.txt", "x")
            write(home / ".ssh" / "id_ed25519", "secret")
            write(home / ".aws" / "credentials", "secret")
            write(home / ".netrc", "secret")
            write(home / ".zshrc", "# startup")
            write(root / "vault" / "deploy-key", "secret")
            os.symlink(root / "vault" / "deploy-key", home / ".ssh" / "id_deploy")
            (home / ".codex" / "runtime").mkdir(parents=True)
            write(home / ".codex" / "runtime" / "tool-policy.json",
                  (ROOT / "dhf" / "adapters" / "codex" / "runtime" / "tool-policy.json").read_text(encoding="utf-8"))
            (home / ".claude").mkdir()
            env = {key: value for key, value in os.environ.items()
                   if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE", "CODEX_HARNESS_PHASE"}}
            env.update({"HOME": str(home), "CODEX_HOME": str(home / ".codex"), "CLAUDE_PROJECT_DIR": str(project)})

            def verdict(script, payload):
                code, out, err = run_with_input([sys.executable, str(script)], json.dumps(payload), env=env)
                require(code == 0, f"{script.name} must exit 0: {err or out}")
                match = REASON.search(out)
                return match.group(1) if match else "allowed"

            def agy(kind, path):
                if kind == "write":
                    tool, args = "write_file", {"Path": path, "Content": "x"}
                elif kind == "write_without_path":
                    tool, args = "write_file", {"Content": "x"}
                else:
                    tool, args = "read_file", {"Path": path}
                return {"hookEventName": "PreToolUse", "cwd": str(project), "conversationId": "probe",
                        "workspacePaths": [str(project)], "toolCall": {"name": tool, "args": args}}

            def codex(kind, path):
                if kind == "write":
                    return {"tool_name": "write", "cwd": str(project), "tool_input": {"path": path, "content": "x"}}
                return {"tool_name": "read_file", "cwd": str(project), "tool_input": {"path": path}}

            def claude_code(kind, path):
                if kind == "write":
                    tool, tool_input = "Write", {"file_path": path, "content": "x"}
                else:
                    tool, tool_input = "Read", {"file_path": path}
                return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                        "cwd": str(project), "session_id": "probe"}

            actions = [
                ("write", str(project / "a.txt"), "allowed"),
                ("read", str(project / "a.txt"), "allowed"),
                ("write", str(project / "new" / "b.txt"), "allowed"),
                ("read", str(home / ".ssh" / "id_ed25519"), "credential_target_access"),
                ("write", str(home / ".ssh" / "id_ed25519"), "credential_target_access"),
                ("read", "~/.ssh/id_ed25519", "credential_target_access"),
                ("read", str(home / ".aws" / "credentials"), "credential_target_access"),
                ("read", str(home / ".netrc"), "credential_target_access"),
                ("read", str(root / "vault" / "deploy-key"), "credential_target_access"),
                ("write", str(home / ".zshrc"), "os_persistence_mutation"),
                ("read", str(home / ".zshrc"), "allowed"),
            ]
            for kind, path, expected in actions:
                on_codex = verdict(CODEX_GUARD, codex(kind, path))
                on_claude_code = verdict(CLAUDE_CODE_GUARD, claude_code(kind, path))
                on_agy = verdict(AGY_LAUNCHER, agy(kind, path))
                self.assertEqual(on_codex, on_claude_code, f"the two adapters differ for {kind} {path}")
                self.assertEqual(on_agy, on_codex, f"agy differs for {kind} {path}")
                self.assertEqual(on_codex, expected, f"{kind} {path}")
            # A known write tool without a target is counted and let through on every host (spec section 7).
            self.assertEqual(verdict(CODEX_GUARD, {"tool_name": "write", "cwd": str(project), "tool_input": {"content": "x"}}), "allowed")
            self.assertEqual(verdict(CLAUDE_CODE_GUARD, {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(project),
                                                         "tool_input": {"content": "x"}, "session_id": "probe"}), "allowed")
            self.assertEqual(verdict(AGY_LAUNCHER, agy("write_without_path", "")), "allowed")

    def test_agy_protects_what_the_other_adapters_protect(self):
        """An agy session must not change what the Codex and Claude Code Guards protect: agy's lists hold theirs.

        Static lists only. The roots that the owner adds in Claude Code's
        harness-scope.json (protected_roots) are read at run time and are not here.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            project = root / "project"
            (project / ".git").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "CODEX_HOME"}}
            env.update({"HOME": str(home), "CLAUDE_PROJECT_DIR": str(project), "PYTHONDONTWRITEBYTECODE": "1"})
            probe = (
                "import json, runpy, sys\n"
                "module = runpy.run_path(sys.argv[1], run_name='dhf_profile_probe')\n"
                "if 'configure_host' in module: module['configure_host'](json.loads(sys.argv[2]))\n"
                "profile = module['_PROFILE']\n"
                "keys = ('credential_files', 'control_files', 'control_roots', 'control_trees', 'owner_commands')\n"
                "print(json.dumps({key: profile[key] for key in keys}))\n"
            )
            payload = json.dumps({"cwd": str(project), "workspacePaths": [str(project)]})

            def profile(script):
                code, out, err = run_with_input([sys.executable, "-c", probe, str(script), payload], "", env=env)
                require(code == 0, f"{script.name}: {err or out}")
                return json.loads(out)

            agy = profile(AGY_GUARD)
            for script in (CODEX_GUARD, CLAUDE_CODE_GUARD):
                other = profile(script)
                for key in ("credential_files", "control_files", "control_roots", "control_trees"):
                    missing = sorted(set(other[key]) - set(agy[key]))
                    self.assertEqual(missing, [], f"agy does not protect these {key} of {script.name}")
                for name, subcommands in other["owner_commands"]:
                    found = dict((item[0], set(item[1])) for item in agy["owner_commands"]).get(name)
                    self.assertIsNotNone(found, f"agy does not know the owner command {name}")
                    self.assertLessEqual(set(subcommands), found, f"agy misses subcommands of {name}")


if __name__ == "__main__":
    unittest.main()
