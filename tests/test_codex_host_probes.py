"""The session limit of scripts/codex_host_probes.py says why a session stopped."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("codex_host_probes", ROOT / "scripts" / "codex_host_probes.py")
probes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probes)


class SessionLimitTest(unittest.TestCase):
    def fake_codex(self, folder: Path, lines: str) -> str:
        script = folder / "codex"
        script.write_text(f"#!{sys.executable}\nimport sys, time\nsys.stdin.read()\nsys.stdout.write({lines!r})\nsys.stdout.flush()\ntime.sleep(30)\n",
                          encoding="utf-8")
        script.chmod(0o755)
        return str(script)

    def stop_reason(self, lines: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            runner = probes.Runner(self.fake_codex(folder, lines), folder / ".codex", folder)
            limit = probes.SESSION_TIMEOUT
            probes.SESSION_TIMEOUT = 1
            try:
                with self.assertRaises(RuntimeError) as stopped:
                    runner.session("prompt", folder)
            finally:
                probes.SESSION_TIMEOUT = limit
            return str(stopped.exception)

    def test_the_limit_is_two_minutes(self):
        self.assertEqual(probes.SESSION_TIMEOUT, 120)

    def test_a_session_without_a_reply_says_the_model_gave_none(self):
        self.assertEqual(self.stop_reason('{"type":"thread.started","thread_id":"t1"}\n'),
                         "codex exec stopped after 1 seconds: the model gave no reply")
        self.assertEqual(self.stop_reason(""), "codex exec stopped after 1 seconds: the model gave no reply")

    def test_a_session_that_replied_says_it_did_not_finish(self):
        lines = '{"type":"thread.started","thread_id":"t1"}\n{"type":"item.completed","item":{"type":"agent_message"}}\n'
        self.assertEqual(self.stop_reason(lines), "codex exec stopped after 1 seconds: the session did not finish")


if __name__ == "__main__":
    unittest.main()
