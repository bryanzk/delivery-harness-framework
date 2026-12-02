from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from _support import require, run, run_with_input, write
from _codex_support import CODEX, CODEX_TASK, SESSION_BEARING

HEADER = "Harness session bearing (recovered repo state):"
PROFILE_HEADER = "DHF profile (owner record):"
NO_RECORD = "- profile=light (no owner record)"
HELPER = "import json\nprint(json.dumps({'phase': 'review', 'profile': 'light'}))\n"


class CodexBearingProfileTest(unittest.TestCase):
    """The session-start text of the Codex adapter states the profile of the owner's record (SHI-691)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name).resolve()
        self.home = root / ".codex"
        self.repo = root / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.env = dict(os.environ, CODEX_HOME=str(self.home))
        # A copy of the hooks with a long budget: these tests are about the text, not about the speed of this machine.
        self.hooks = root / "hooks"
        shutil.copytree(CODEX / "hooks", self.hooks, ignore=shutil.ignore_patterns("__pycache__"))
        source = (self.hooks / "session_bearing.py").read_text(encoding="utf-8")
        require("BUDGET_SECONDS = 0.18" in source, "the budget line moved")
        write(self.hooks / "session_bearing.py", source.replace("BUDGET_SECONDS = 0.18", "BUDGET_SECONDS = 5.0"))

    def start(self, cwd=None, script=None, interpreter=sys.executable):
        code, out, err = run_with_input([interpreter, str(script or self.hooks / "session_bearing.py")],
                                        json.dumps({"cwd": str(cwd or self.repo)}), env=self.env)
        self.assertEqual((code, err), (0, ""), "the hook always exits 0 and writes nothing to stderr")
        if not out:
            return []
        answer = json.loads(out)
        self.assertIs(answer["continue"], True)
        return answer["hookSpecificOutput"]["additionalContext"].splitlines()

    def task(self, *args):
        code, out, err = run([sys.executable, str(CODEX_TASK), *args], cwd=self.repo, env=self.env)
        require(code == 0, f"codex-task {' '.join(args)} failed: {err or out}")
        return out

    def record(self):
        return next((self.home / "task-state" / "profiles").glob("*.json"))

    def test_the_four_sources_with_a_recovery_helper(self):
        write(self.repo / "scripts" / "harness_recover.py", HELPER)
        lines = self.start()
        self.assertEqual((lines[0], len(lines), lines[-1]), (HEADER, 8, NO_RECORD), "the helper said profile=light; that key is dropped")
        self.task("profile", "governed", "--reason", "T-1", "--ttl", "2h")
        self.assertRegex(self.start()[-1], r"^- profile=governed \(owner record, expires \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d\)$")
        nested = self.repo / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(self.start(cwd=nested)[-1], self.start()[-1], "a session opened in a subdirectory has the profile of the repository")
        self.task("profile", "standard", "--reason", "T-1", "--ttl", "30m")
        self.assertRegex(self.start()[-1], r"^- profile=standard \(owner record, expires .*, less than 1 hour left\)$")
        if Path("/usr/bin/python3").exists():
            self.assertEqual(self.start(interpreter="/usr/bin/python3"), self.start(), "the registered interpreter gives the same text")
        path = self.record()
        saved = json.loads(path.read_text(encoding="utf-8"))
        write(path, json.dumps({**saved, "expires_at": "2020-01-01T00:00:00+00:00"}))
        self.assertRegex(self.start()[-1], r"^- profile=light \(owner record expired 20\d\d-.*\)$")
        write(path, "{")
        self.assertEqual(self.start()[-1], "- profile=governed (owner record cannot be read; the strictest profile applies)")
        for line in self.start():
            self.assertNotIn("codex-task", line, "the text names no command")

    def test_without_a_helper_the_line_needs_a_record(self):
        plain = self.repo.parent / "plain"
        plain.mkdir()
        for cwd in (self.repo, plain):
            self.assertEqual(self.start(cwd=cwd), [], "no record: no text")
        self.assertFalse((self.home / "harness" / "bearing-receipt.json").exists(), "and no trace")
        self.task("profile", "governed", "--reason", "T-1")
        lines = self.start()
        self.assertEqual((lines[0], len(lines)), (PROFILE_HEADER, 2))
        self.assertIn("- profile=governed (owner record, expires ", lines[1])
        self.assertEqual(self.start(cwd=plain), [], "the record of one workspace says nothing about another")
        self.assertFalse((self.home / "harness" / "bearing-receipt.json").exists(), "the receipt is about the recovery only")
        # The real file, with the real budget of 0.18 seconds.
        self.assertEqual(self.start(script=SESSION_BEARING), lines)

    def test_older_copies_next_to_the_hook_give_the_text_of_before(self):
        """The sync deploys the files one by one. A new hook next to an old core copy must still give the items."""
        write(self.repo / "scripts" / "harness_recover.py", HELPER)
        self.task("profile", "governed", "--reason", "T-1")
        new = self.start()
        self.assertEqual(len(new), 8)
        records = (self.hooks / "state_records.py").read_text(encoding="utf-8")
        require("def profile_status(" in records, "state_records.py must define profile_status")
        write(self.hooks / "state_records.py", records.replace("def profile_status(", "def _renamed_profile_status("))
        self.assertEqual(self.start(), new[:7], "an old state_records.py: the items, without the profile line")
        core = (self.hooks / "bearing.py").read_text(encoding="utf-8")
        require("    profile_loader: Any = None,\n" in core, "bearing.run must take profile_loader")
        write(self.hooks / "bearing.py", core.replace("    profile_loader: Any = None,\n", "").replace("_profile_line(profile_loader)", "(None, False)"))
        self.assertEqual(self.start(), new[:7], "an old bearing.py: the items, without the profile line")

    def test_status_shows_when_the_profile_ends(self):
        out = self.task("status")
        self.assertIn("profile=light (NO_PROFILE)", out)
        self.assertNotIn("profile_expire", out)
        self.task("profile", "governed", "--reason", "T-1", "--ttl", "2h")
        self.assertRegex(self.task("status"), r"(?m)^profile=governed \(OWNER_DECLARED\)\nprofile_expires_at=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.task("profile", "governed", "--reason", "T-1", "--ttl", "30m")
        self.assertRegex(self.task("status"), r"(?m)^profile_expires_at=.*, less than 1 hour left$")
        path = self.record()
        saved = json.loads(path.read_text(encoding="utf-8"))
        write(path, json.dumps({**saved, "expires_at": "2020-01-01T00:00:00+00:00"}))
        self.assertRegex(self.task("status"), r"(?m)^profile=light \(PROFILE_EXPIRED\)\nprofile_expired_at=20\d\d-")


if __name__ == "__main__":
    unittest.main()
