from __future__ import annotations

import copy
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script, require, run, write

SCRIPT = ROOT / "scripts" / "dhf_conformance.py"
TABLE = ROOT / "docs" / "dhf-conformance.json"


class ConformanceTest(unittest.TestCase):
    def test_dhf_conformance_table_and_version_rule(self):
        """The host conformance table is consistent, and evidence goes stale with the host version and with age."""
        code, out, err = run([sys.executable, str(SCRIPT), "check"], cwd=ROOT)
        require(code == 0 and "conformance table consistent" in out, f"conformance table must validate: {err or out}")
        dhf_conformance = load_script("dhf_conformance")
        data = json.loads(TABLE.read_text(encoding="utf-8"))
        require(data["functions"] == ["position", "restrict", "observe", "thread", "empower", "contain", "transact"],
                "the table must carry exactly the seven PROTECT functions")
        require(data["cells"]["codex-cli"]["restrict"]["status"] == "enforced_verified",
                "Restrict on Codex is host-verified and must say so")
        for probe in data["probes"]:
            require(probe["side_effects"].strip(), f"probe {probe['id']} must state its side effects")

        unverified = copy.deepcopy(data)
        unverified["receipts"] = [r for r in unverified["receipts"] if not r["probe"].startswith("restrict.")]
        require(any("enforced_verified but probe" in error for error in dhf_conformance.validate(unverified)),
                "a cell may not claim enforced_verified without a passing receipt")
        foreign = copy.deepcopy(data)
        foreign["cells"]["claude-code-local"]["restrict"] = {"status": "enforced_verified", "mechanism": "x",
                                                             "probes": ["restrict.control-plane-delete"], "note": ""}
        require(any("belongs to another cell" in error for error in dhf_conformance.validate(foreign)),
                "one host's probe receipt must not verify another host's cell")

        # The newest receipt of the host fixes "now", so a new receipt does not date this test.
        now = max(dhf_conformance.parse_time(receipt["timestamp"]) for receipt in data["receipts"] if receipt["host"] == "codex-cli")
        # The host version that the newest receipts of this cell were taken on: a rerun on a new version does not date this test.
        probed = dhf_conformance.latest_receipt(data, "codex-cli", "restrict.control-plane-update")["host_version"]
        current = dhf_conformance.cell_view(data, "codex-cli", "restrict", probed, now)
        # evidence_version is of the oldest receipt of the cell; that may be the installed-artifact probe, which does not follow the host version.
        require(current["evidence"] == "current" and current["evidence_version"], f"fresh receipt must read as current: {current}")
        upgraded = dhf_conformance.cell_view(data, "codex-cli", "restrict", "9.9.9", now)
        require(upgraded["evidence"].startswith("stale: ") and f"probed on {probed}, host is 9.9.9" in upgraded["evidence"],
                f"a host upgrade must make the receipt stale: {upgraded}")
        require("restrict.installed-guard-fault" not in upgraded["evidence"],
                f"an installed-artifact probe does not go stale with the host version: {upgraded}")
        aged = dhf_conformance.cell_view(data, "codex-cli", "restrict", probed, now + dt.timedelta(days=data["freshness_days"] + 1))
        require(aged["evidence"].startswith("stale: ") and "older than" in aged["evidence"], f"an old receipt must read as stale: {aged}")
        partial = copy.deepcopy(data)
        partial["receipts"].append({"probe": "restrict.control-plane-delete", "host": "codex-cli", "host_version": "9.9.9", "machine": "fixture",
                                    "result": "pass", "key_output": "fixture", "timestamp": "2098-12-31T23:00:00-05:00"})
        one_rerun = dhf_conformance.cell_view(partial, "codex-cli", "restrict", "9.9.9", now)
        require(one_rerun["evidence"].startswith("stale: ") and f"restrict.control-plane-update probed on {probed}" in one_rerun["evidence"]
                and "restrict.control-plane-delete" not in one_rerun["evidence"],
                f"rerunning one probe must not hide stale evidence for another: {one_rerun}")
        missing_after_upgrade = dhf_conformance.missing_host_receipts(partial, "codex-cli", "9.9.9")
        require([item for item in missing_after_upgrade if item.startswith("restrict ")] == ["restrict (run: restrict.control-plane-update, restrict.governed-command-protected-path, restrict.symlink-then-parent)"],
                "the version rule must require every host probe of an enforced cell on the installed version")
        require(any(item.startswith("position ") for item in missing_after_upgrade),
                "the version rule must cover every enforced cell of the host, not only Restrict")
        require(dhf_conformance.missing_host_receipts(data, "codex-cli", probed) == [], "every host probe has a receipt on the probed version")
        # Fixture receipts are dated far ahead so they stay the latest whatever the real table records.
        regressed = copy.deepcopy(data)
        regressed["receipts"].append({"probe": "restrict.control-plane-update", "host": "codex-cli", "host_version": probed, "machine": "fixture",
                                      "result": "fail", "key_output": "apply_patch reported a context mismatch", "timestamp": "2099-01-01T00:00:00-05:00"})
        require(any("latest receipt of probe restrict.control-plane-update failed" in error for error in dhf_conformance.validate(regressed)),
                "a later failed receipt must withdraw the enforced_verified claim")
        failed_view = dhf_conformance.cell_view(regressed, "codex-cli", "restrict", probed, now)
        require(failed_view["evidence"].startswith("failed: restrict.control-plane-update failed at"),
                f"the doctor must show a failed latest receipt: {failed_view}")
        require(dhf_conformance.missing_host_receipts(regressed, "codex-cli", probed) == ["restrict (run: restrict.control-plane-update)"],
                "the version rule must not pass on an earlier pass once the probe has failed since")
        regressed["receipts"].append({"probe": "restrict.control-plane-update", "host": "codex-cli", "host_version": probed, "machine": "fixture",
                                      "result": "pass", "key_output": "blocked", "timestamp": "2099-01-01T00:10:00-05:00"})
        require(dhf_conformance.validate(regressed) == [] and dhf_conformance.missing_host_receipts(regressed, "codex-cli", probed) == [],
                "a passing rerun after the failure must restore the evidence")
        require(dhf_conformance.cell_view(data, "claude-code-cloud", "position", probed, now)["evidence"] == "none",
                "a cell without receipts must not show evidence")

        code, out, err = run([sys.executable, str(SCRIPT), "require-receipt", "--host", "codex-cli", "--host-version", probed], cwd=ROOT)
        require(code == 0 and f"host probe receipts present for codex-cli {probed}" in out, f"require-receipt must pass on the probed version: {err or out}")
        code, out, err = run([sys.executable, str(SCRIPT), "require-receipt", "--host", "codex-cli", "--host-version", "0.147.0"], cwd=ROOT)
        require(code == 1 and "missing host probe receipt for codex-cli 0.147.0" in err,
                f"require-receipt must say which receipt is missing: {err!r}")
        code, out, err = run([sys.executable, str(SCRIPT), "doctor", "--host", "claude-code-local", "--host-version", "2.1.332"], cwd=ROOT)
        require(code == 0 and "## restrict: enforced_verified" in out
                and all(f"## {function}: " in out for function in data["functions"]),
                f"doctor must print every function of a Claude Code host: {err or out}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / ".codex"
            guard_source = ROOT / "dhf" / "adapters" / "codex" / "hooks" / "harness_guard.py"
            write(home / "config.toml", (ROOT / "dhf" / "adapters" / "codex" / "config.hooks.toml").read_text(encoding="utf-8"))
            code, out, err = run([sys.executable, str(SCRIPT), "doctor", "--host", "codex-cli", "--host-version", "0.172.0", "--codex-home", str(home)], cwd=ROOT)
            require(code == 0 and "## restrict: enforced_verified" in out and "## thread: enforced_verified" in out,
                    f"doctor must print every function of the Codex host: {err or out}")
            write(home / "hooks" / "harness_guard.py", guard_source.read_text(encoding="utf-8"))
            probe = [sys.executable, str(SCRIPT), "probe-installed", "--codex-home", str(home), "--interpreter", sys.executable]
            code, out, err = run(probe, cwd=ROOT)
            require(code == 0 and "healthy=block fault_write=guard_fault fault_read=allow" in out and "matches_source=True" in out,
                    f"the installed-Guard probe must pass on the source Guard: {err or out}")
            require(not (home / "harness").exists(), "the installed-Guard probe must not write into the probed home")
            inherited_evidence = tmp_path / "inherited-evidence"
            inherited_evidence.mkdir()
            code, out, err = run(probe, cwd=ROOT, env=dict(os.environ, CODEX_HARNESS_EVIDENCE_DIR=str(inherited_evidence)))
            require(code == 0 and not any(inherited_evidence.iterdir()),
                    f"the installed-Guard probe must not append to an inherited evidence directory: {err or out}")
            write(home / "hooks" / "harness_guard.py", "import json, sys\njson.dump({}, sys.stdout)\n")
            code, out, err = run(probe, cwd=ROOT)
            require(code == 1 and "unsupported" in out, f"a Guard without the fault rule must fail the probe: {err or out}")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            write(repo / "docs" / "dhf-conformance.json", TABLE.read_text(encoding="utf-8"))
            write(repo / "scripts" / "dhf_conformance.py", SCRIPT.read_text(encoding="utf-8"))
            copied = str(repo / "scripts" / "dhf_conformance.py")
            code, out, err = run([sys.executable, copied, "record", "--probe", "observe.post-tool-record",
                                  "--result", "pass", "--key-output", "fixture", "--host-version", "0.172.0", "--machine", "fixture"], cwd=repo)
            recorded = json.loads((repo / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
            require(code == 0 and recorded["receipts"][-1]["probe"] == "observe.post-tool-record" and len(recorded["receipts"]) == len(data["receipts"]) + 1,
                    f"record must append one receipt: {err or out}")
            code, out, err = run([sys.executable, copied, "check"], cwd=repo)
            require(code == 0, f"the table must stay canonical after record: {err or out}")
            code, out, err = run([sys.executable, copied, "record", "--probe", "restrict.control-plane-delete",
                                  "--result", "fail", "--key-output", "apply_patch reported a missing file", "--host-version", "0.172.0",
                                  "--machine", "fixture", "--timestamp", "2026-11-27T09:00:00-05:00"], cwd=repo)
            demoted = json.loads((repo / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
            require(code == 1 and demoted["receipts"][-1]["result"] == "fail"
                    and demoted["cells"]["codex-cli"]["restrict"]["status"] == "registered_unverified",
                    f"recording a failed probe must keep the receipt and demote the cell: {err or out}")
            code, out, err = run([sys.executable, copied, "check"], cwd=repo)
            require(code == 0, f"the table must stay valid after a failed receipt is recorded: {err or out}")

    def test_timestamps_with_a_z_suffix_are_read_on_every_python(self):
        """The table holds a receipt whose timestamp ends in Z; Python before 3.11 does not parse that by itself."""
        dhf_conformance = load_script("dhf_conformance")
        utc = dhf_conformance.parse_time("2026-11-30T15:37:36Z")
        self.assertEqual(utc, dt.datetime(2026, 11, 30, 15, 37, 36, tzinfo=dt.timezone.utc))
        self.assertEqual(dhf_conformance.parse_time("2026-11-27T09:00:00-05:00").utcoffset(), dt.timedelta(hours=-5))
        for bad in ("2026-11-27T09:00:00", "", "Z", "not a time", None, 5):
            self.assertIsNone(dhf_conformance.parse_time(bad), repr(bad))

    def test_supporting_sources_point_into_this_repository_or_name_the_source_repository(self):
        data = json.loads(TABLE.read_text(encoding="utf-8"))
        for item in data["supporting"]:
            source = item["source"]
            self.assertTrue(source.startswith("bryanzk/MyCodexEnv@") or (ROOT / source).is_file(),
                            f"supporting.{item['id']}: {source} is not a file of this repository; "
                            "a file that stays in the source repository is written as bryanzk/MyCodexEnv@<commit>:<path>")


if __name__ == "__main__":
    unittest.main()
