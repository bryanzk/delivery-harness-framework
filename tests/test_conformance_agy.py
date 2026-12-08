"""scripts/dhf_conformance.py for the agy-cli host: digest, local receipts, probe-installed, and doctor."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, load_script, run, write

conformance = load_script("dhf_conformance")
installer = load_script("install_agy_guard")
SCRIPT = ROOT / "scripts" / "dhf_conformance.py"


class AgyConformanceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.root = Path(self._tmp.name).resolve()
        self.gemini = self.root / ".gemini"
        write(self.gemini / "config" / "hooks.json", json.dumps({"_otty": {}}))

    def install(self):
        code, _, err = run([sys.executable, str(ROOT / "scripts" / "install_agy_guard.py"), "--gemini-home", str(self.gemini),
                            "--write", "--digest", installer.local_digest()])
        self.assertEqual(code, 0, err)

    def conformance(self, *args):
        return run([sys.executable, str(SCRIPT), *args], env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def test_adapter_digest_is_the_installer_digest(self):
        self.assertEqual(conformance.adapter_digest("agy-cli"), installer.local_digest())

    def test_local_receipts_name_the_adapter_build(self):
        table = conformance.load()
        path = self.root / "receipt.json"
        path.write_text(json.dumps({"host": "agy-cli", "host_version": "1.5.25", "timestamp": "2026-12-07T00:00:00Z",
                                    "adapter_digest": "a" * 64,
                                    "results": {"restrict.agy-credential-read": {"result": "pass", "key_output": "x"}}}))
        merged, note = conformance.with_local_results(table, path, "agy-cli", "1.5.25")
        added = merged["receipts"][len(table["receipts"]):]
        self.assertEqual([receipt["adapter_digest"] for receipt in added], ["a" * 64], note)

    def test_probe_installed_and_differences(self):
        self.install()
        code, out, err = self.conformance("probe-installed", "--host", "agy-cli", "--gemini-home", str(self.gemini),
                                          "--interpreter", sys.executable)
        self.assertEqual(code, 0, out + err)
        self.assertIn("healthy=block fault_write=guard_fault fault_read=allow broken_write=guard_fault broken_read=allow matches_source=True", out)
        clear_immutable(self.gemini / "dhf")
        (self.gemini / "dhf" / "dhf_agy_observer.py").write_text("# other\n", encoding="utf-8")
        code, out, _ = self.conformance("probe-installed", "--host", "agy-cli", "--gemini-home", str(self.gemini), "--interpreter", sys.executable)
        self.assertEqual(code, 1)
        self.assertIn("not the build of this checkout: OBSERVER", out)

    def test_doctor_fails_when_the_installation_cannot_run_or_fail_closed(self):
        args = ("doctor", "--host", "agy-cli", "--host-version", "1.5.25", "--gemini-home", str(self.gemini))
        code, _, err = self.conformance(*args)
        self.assertEqual(code, 1, "nothing installed")
        self.install()
        code, out, err = self.conformance(*args)
        self.assertEqual(code, 0, out + err)
        hooks = json.loads((self.gemini / "config" / "hooks.json").read_text())
        changed = dict(hooks, dhf={"PreToolUse": []})
        (self.gemini / "config" / "hooks.json").write_text(json.dumps(changed))
        code, out, _ = self.conformance(*args)
        self.assertEqual(code, 1)
        self.assertIn("is not the one that the owner installed", out)
        del changed["dhf"]
        (self.gemini / "config" / "hooks.json").write_text(json.dumps(changed))
        code, out, _ = self.conformance(*args)
        self.assertEqual(code, 1)
        self.assertIn("has no dhf group", out)
        (self.gemini / "config" / "hooks.json").write_text(json.dumps(hooks))
        clear_immutable(self.gemini / "dhf")
        (self.gemini / "dhf" / "dhf_agy_launcher.py").write_text("def (:\n", encoding="utf-8")
        code, out, _ = self.conformance(*args)
        self.assertEqual(code, 1)
        self.assertIn("dhf_agy_launcher.py does not compile", out)
        if sys.platform == "darwin":
            self.assertIn("has no immutable flag", out)

    def test_doctor_checks_the_group_itself_not_only_its_copy(self):
        """A copy and a group that agree but run no Guard: both empty, or a group without the launcher."""
        self.install()
        clear_immutable(self.gemini / "dhf")
        (self.gemini / "dhf" / "registration.json").write_text("{}")
        hooks = json.loads((self.gemini / "config" / "hooks.json").read_text())
        installed = hooks["dhf"]
        for group in ({}, None, {"PreToolUse": installed["PreToolUse"]},
                      {**installed, "PreToolUse": [{"matcher": "write_file", "hooks": installed["PreToolUse"][0]["hooks"]}]},
                      {**installed, "PreToolUse": [{"matcher": "*", "hooks": [dict(installed["PreToolUse"][0]["hooks"][0], timeout=16)]}]},
                      {**installed, "PreToolUse": [{"matcher": "*", "hooks": [None]}]},
                      {**installed, "PreToolUse": [{"matcher": "*", "hooks": [dict(installed["PreToolUse"][0]["hooks"][0],
                          command=installed["PreToolUse"][0]["hooks"][0]["command"].replace("/usr/bin/python3", "/usr/bin/env python3"))]}]}):
            with self.subTest(group=group):
                (self.gemini / "config" / "hooks.json").write_text(json.dumps(dict(hooks, dhf=group)))
                (self.gemini / "dhf" / "registration.json").write_text(json.dumps(group))
                problems = conformance.agy_installation_problems(self.gemini)
                self.assertTrue(any("the dhf group" in problem for problem in problems), problems)

    @unittest.skipUnless(sys.platform == "darwin", "the user immutable flag is a macOS flag")
    def test_probe_installed_fails_on_an_installation_problem(self):
        self.install()
        launcher = self.gemini / "dhf" / "dhf_agy_launcher.py"
        os.chflags(launcher, os.lstat(launcher).st_flags & ~stat.UF_IMMUTABLE)
        code, out, _ = self.conformance("probe-installed", "--host", "agy-cli", "--gemini-home", str(self.gemini), "--interpreter", sys.executable)
        self.assertEqual(code, 1, out)
        self.assertIn("installation_problems=1", out)

    def test_doctor_names_a_missing_interpreter(self):
        self.install()
        problems = conformance.agy_installation_problems(self.gemini, interpreter=str(self.root / "no-python"))
        self.assertTrue(any("no-python is missing" in problem for problem in problems), problems)

    def test_receipt_of_agy_needs_the_adapter_build(self):
        code, _, err = self.conformance("--repo-root", str(self.copy_table()), "record", "--probe", "restrict.agy-credential-read",
                                        "--result", "pass", "--key-output", "x", "--host-version", "1.5.25")
        self.assertEqual(code, 2)
        self.assertIn("must name the adapter build", err)

    def copy_table(self) -> Path:
        repo = self.root / "repo"
        write(repo / "docs" / "dhf-conformance.json", (ROOT / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
        return repo


if __name__ == "__main__":
    unittest.main()
