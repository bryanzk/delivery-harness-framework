"""The conformance script on the local Claude Code host: receipt, owner's switch, installed Guard, build of a receipt."""
from __future__ import annotations

import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, load_script, run, write

SCRIPT = ROOT / "scripts" / "dhf_conformance.py"
TABLE = ROOT / "docs" / "dhf-conformance.json"
HOST = "claude-code-local"
INSTALLED_PROBE = "restrict.cc-local-installed-guard-fault"


class ConformanceClaudeCodeTest(unittest.TestCase):
    def setUp(self):
        self.conformance = load_script("dhf_conformance")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.addCleanup(clear_immutable, self.root)
        self.home = self.root / "home" / ".claude"
        self.repo = self.root / "repo"
        self.home.mkdir(parents=True)
        self.repo.mkdir()
        self.data = json.loads(TABLE.read_text(encoding="utf-8"))

    def doctor(self, *extra):
        code, out, err = run([sys.executable, str(SCRIPT), "doctor", "--host", HOST, "--host-version", "2.1.333",
                              "--claude-home", str(self.home), *extra], cwd=ROOT)
        self.assertEqual(code, 0, err)
        return out

    def test_host_version_comes_from_the_host_program(self):
        fake = self.root / "bin" / "claude"
        write(fake, "#!/bin/sh\necho '9.8.7 (Claude Code)'\n")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        before = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", before)
        os.environ["PATH"] = f"{fake.parent}{os.pathsep}{before}"
        self.assertEqual(self.conformance.detect_host_version(HOST), "9.8.7")
        write(fake, "#!/bin/sh\necho 'not a version'\n")
        self.assertIsNone(self.conformance.detect_host_version(HOST), "an answer that is not a version is no version")
        write(fake, "#!/bin/sh\nexit 3\n")
        self.assertIsNone(self.conformance.detect_host_version(HOST))
        os.environ["PATH"] = str(self.root / "empty")
        self.assertIsNone(self.conformance.detect_host_version(HOST), "no host program: the version is unknown, not guessed")

    def test_doctor_reads_the_guard_receipt_of_the_given_home(self):
        self.assertIn("unrecognized calls: unknown (no readable Guard receipt at", self.doctor())
        write(self.home / "dhf" / "guard-receipt.json", json.dumps({"unrecognized_mutations": 0}))
        self.assertIn("- unrecognized calls: 0", self.doctor())
        write(self.home / "dhf" / "guard-receipt.json",
              json.dumps({"unrecognized_mutations": 2, "last_unrecognized": {"at": "2026-12-01T00:00:00+00:00", "tool_name": "Write"}}))
        self.assertIn("- unrecognized calls: 2 (last: Write at 2026-12-01T00:00:00+00:00)", self.doctor())
        write(self.home / "dhf" / "guard-receipt.json", "{ not json")
        self.assertIn("unrecognized calls: unknown", self.doctor())

    def test_the_owners_switch_is_reported_and_not_changed(self):
        warning = "WARNING: a settings file has disableAllHooks"
        self.assertNotIn(warning, self.doctor("--repo", str(self.repo)))
        self.assertIs(self.conformance.guard_owner_disabled(HOST, self.home, self.repo), False)
        cases = {
            "user settings": self.home / "settings.json",
            "user local settings": self.home / "settings.local.json",
            "repository settings": self.repo / ".claude" / "settings.json",
            "repository local settings": self.repo / ".claude" / "settings.local.json",
        }
        for name, path in cases.items():
            text = json.dumps({"disableAllHooks": True})
            write(path, text)
            self.assertIn(warning, self.doctor("--repo", str(self.repo)), name)
            self.assertEqual(path.read_text(encoding="utf-8"), text, f"{name}: the switch is the owner's; it is reported only")
            path.unlink()
        # Without --repo the repository files are not read.
        write(self.repo / ".claude" / "settings.json", json.dumps({"disableAllHooks": True}))
        self.assertNotIn(warning, self.doctor())
        # A value that is not true is not the switch; a file that cannot be read gives no answer.
        write(self.repo / ".claude" / "settings.json", json.dumps({"disableAllHooks": "yes"}))
        self.assertIs(self.conformance.guard_owner_disabled(HOST, self.home, self.repo), False)
        write(self.repo / ".claude" / "settings.json", "{ not json")
        self.assertIsNone(self.conformance.guard_owner_disabled(HOST, self.home, self.repo))
        write(self.home / "settings.json", json.dumps({"disableAllHooks": True}))
        self.assertIs(self.conformance.guard_owner_disabled(HOST, self.home, self.repo), True)

    def test_the_installed_guard_is_probed_without_a_write_to_the_repository(self):
        code, out, err = install_claude_code(["--repo", str(self.repo), "--write", "--claude-home", self.home])
        self.assertEqual(code, 0, err)
        probe = [sys.executable, str(SCRIPT), "probe-installed", "--host", HOST, "--repo", str(self.repo), "--interpreter", sys.executable]

        def listing():
            return {str(path): path.read_bytes() for path in sorted(self.root.rglob("*")) if path.is_file()}

        before = listing()
        code, out, err = run(probe, cwd=ROOT)
        self.assertEqual(code, 0, err or out)
        self.assertIn("healthy=block fault_write=guard_fault fault_read=allow matches_source=True", out)
        self.assertEqual(listing(), before, "the probe writes nothing in the repository and nothing in the home")

        guard = self.repo / ".claude" / "hooks" / "dhf_guard.py"
        source = guard.read_text(encoding="utf-8")
        write(guard, source + "\n# changed after the release\n")
        code, out, err = run(probe, cwd=ROOT)
        self.assertEqual(code, 1, out)
        self.assertIn("matches_source=False", out)
        write(guard, "import json, sys\njson.dump({}, sys.stdout)\n")
        code, out, err = run(probe, cwd=ROOT)
        self.assertEqual(code, 1, out)
        self.assertIn("unsupported", out)
        code, out, err = run([sys.executable, str(SCRIPT), "probe-installed", "--host", HOST], cwd=ROOT)
        self.assertEqual(code, 2)
        self.assertIn("needs --repo", err)

    def test_a_recorded_probe_of_the_installed_guard_names_the_adapter_build(self):
        code, out, err = install_claude_code(["--repo", str(self.repo), "--write", "--claude-home", self.home])
        self.assertEqual(code, 0, err)
        copy_root = self.root / "copy"
        for relative in ("docs/dhf-conformance.json", "scripts/dhf_conformance.py"):
            write(copy_root / relative, (ROOT / relative).read_text(encoding="utf-8"))
        # The copy has no installer, so it has no adapter digest: the receipt then names no build.
        copied = str(copy_root / "scripts" / "dhf_conformance.py")
        code, out, err = run([sys.executable, copied, "record", "--probe", "observe.cc-local-tool-record", "--result", "pass",
                              "--key-output", "fixture", "--host-version", "2.1.333", "--machine", "fixture", "--adapter-digest", "a" * 64], cwd=copy_root)
        self.assertEqual(code, 0, err or out)
        recorded = json.loads((copy_root / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["receipts"][-1]["adapter_digest"], "a" * 64)
        code, out, err = run([sys.executable, copied, "check"], cwd=copy_root)
        self.assertEqual(code, 0, err or out)

    def test_a_receipt_counts_for_the_adapter_build_that_was_probed(self):
        installer = load_script("install_claude_code_guard")
        digest = self.conformance.adapter_digest(HOST)
        self.assertEqual(digest, installer.local_digest(), "the build of a receipt is the value that the installer compares")
        self.assertIsNone(self.conformance.adapter_digest("codex-cli"), "a host whose installer has no digest has no build check")

        data = copy.deepcopy(self.data)
        cell = data["cells"][HOST]["restrict"]
        self.assertEqual(cell["status"], "enforced_verified")
        probes = cell["probes"]
        for receipt in data["receipts"]:
            if receipt["host"] == HOST:
                receipt["adapter_digest"] = digest
        self.assertEqual(self.conformance.receipts_of_another_build(data, HOST, digest), [])
        newest = self.conformance.latest_receipt(data, HOST, probes[0])
        newest["adapter_digest"] = "b" * 64
        found = self.conformance.receipts_of_another_build(data, HOST, digest)
        self.assertEqual(len(found), 1)
        self.assertIn(probes[0], found[0])
        self.assertIn("bbbbbbbbbbbb", found[0])
        del newest["adapter_digest"]
        self.assertIn("unknown", self.conformance.receipts_of_another_build(data, HOST, digest)[0], "a receipt that names no build is of another build")
        self.assertEqual(self.conformance.receipts_of_another_build(data, HOST, None), [])

    def test_a_cell_that_claims_a_mechanism_names_a_probe(self):
        data = copy.deepcopy(self.data)
        self.assertEqual(self.conformance.cells_without_probe(data, HOST), [], "every cell of the local host names a probe")
        data["cells"][HOST]["observe"]["probes"] = []
        data["cells"][HOST]["observe"]["status"] = "registered_unverified"
        self.assertEqual(self.conformance.cells_without_probe(data, HOST), ["observe"])
        for status in ("absent", "not_applicable", "text_only", "disabled_by_owner"):
            data["cells"][HOST]["observe"]["status"] = status
            self.assertEqual(self.conformance.cells_without_probe(data, HOST), [], f"{status} claims no mechanism")
        for host in ("claude-code-cloud", "claude-code-project"):
            self.assertEqual(self.conformance.cells_without_probe(self.data, host), [], host)


if __name__ == "__main__":
    unittest.main()
