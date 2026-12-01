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
REASON = re.compile(r"\[harness\] ([a-z_]+)")


class CrossAdapterTest(unittest.TestCase):
    def test_one_action_gets_one_verdict_from_both_adapters(self):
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
                self.assertEqual(on_codex, on_claude_code, f"the two adapters differ for {kind} {path}")
                self.assertEqual(on_codex, expected, f"{kind} {path}")


if __name__ == "__main__":
    unittest.main()
