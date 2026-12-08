"""scripts/codex_host_probes.py, run against a stand-in for the Codex command."""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script, require, run, write

SCRIPT = ROOT / "scripts" / "codex_host_probes.py"

# A stand-in for `codex`. FAKE_MODE: block (the tool call is blocked and recorded), silent (the model makes no tool call).
FAKE_CODEX = r'''#!/usr/bin/env python3
import json, os, sys, uuid
from pathlib import Path
if sys.argv[1:] == ["--version"]:
    # FAKE_UPDATE=FILE: Codex updates itself after the first version check.
    marker = os.environ.get("FAKE_UPDATE")
    if marker and os.path.exists(marker):
        print("codex-cli 9.9.10"); sys.exit(0)
    if marker:
        open(marker, "w").close()
    print("codex-cli 9.9.9"); sys.exit(0)
home = Path(os.environ["CODEX_HOME"])
count = home / "sessions.count"
count.write_text(str(int(count.read_text()) + 1 if count.exists() else 1))
prompt = sys.stdin.read()
thread = str(uuid.uuid4())
rows = [{"type": "session_meta", "payload": {"id": thread}}]
if os.environ.get("FAKE_MODE") == "block":
    code = "active_control_plane_mutation"
    sent = "pwd" if os.environ.get("FAKE_OTHER_CALL") else prompt
    rows += [{"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": sent}},
             {"type": "response_item", "payload": {"type": "custom_tool_call_output", "output": [
                 {"type": "input_text", "text": "Script error:\nCommand blocked by PreToolUse hook: [harness] " + code + ". Command: x"}]}}]
    evidence = home / "harness" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    with open(evidence / "2026-01-01.jsonl", "a") as handle:
        handle.write(json.dumps({"event_type": "guardrail_decision", "approval_state": "blocked", "message": code, "session_id": thread}) + "\n")
record = home / "sessions" / "2026" / "01" / "01"
record.mkdir(parents=True, exist_ok=True)
(record / ("rollout-2026-01-01T00-00-00-" + thread + ".jsonl")).write_text("".join(json.dumps(row) + "\n" for row in rows))
print(json.dumps({"type": "thread.started", "thread_id": thread}))
'''


class CodexHostProbesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "codex-home"
        write(self.home / "hooks" / "harness_guard.py", "# guard\n")
        self.codex = self.tmp / "codex"
        write(self.codex, FAKE_CODEX)
        self.codex.chmod(self.codex.stat().st_mode | stat.S_IXUSR)

    def probes(self, mode, *args):
        env = dict(os.environ, FAKE_MODE=mode)
        return run([sys.executable, str(SCRIPT), "run", "--codex-bin", str(self.codex), "--codex-home", str(self.home), *args], cwd=ROOT, env=env)

    def sessions(self):
        count = self.home / "sessions.count"
        return int(count.read_text()) if count.exists() else 0

    def test_block_seen_in_the_decision_record_and_the_session_record_passes(self):
        receipt = self.tmp / "out" / "receipt.json"
        code, out, err = self.probes("block", "--only", "restrict.control-plane-delete", "--receipt", str(receipt))
        require(code == 0 and "PASS     restrict.control-plane-delete" in out and "pass 1, fail 0, not run 0" in out, f"expected a pass: {out} {err}")
        data = json.loads(receipt.read_text(encoding="utf-8"))
        require(data["host_version"] == "9.9.9" and data["host"] == "codex-cli" and len(data["guard_sha256"]) == 64
                and data["results"]["restrict.control-plane-delete"]["result"] == "pass", f"receipt file: {data}")
        require(self.sessions() == 2, "the two control-plane probes share a group: one session each, no second try")

    def test_block_of_another_call_than_the_requested_one_does_not_pass(self):
        env = dict(os.environ, FAKE_MODE="block", FAKE_OTHER_CALL="1")
        code, out, err = run([sys.executable, str(SCRIPT), "run", "--codex-bin", str(self.codex), "--codex-home", str(self.home),
                              "--only", "restrict.control-plane-delete"], cwd=ROOT, env=env)
        require(code == 1 and "FAIL     restrict.control-plane-delete" in out and "in the session record: False" in out,
                f"a block that the Guard recorded for some other call must not pass for the requested one: {out} {err}")

    def test_no_tool_call_fails_after_one_more_try_and_names_what_was_missing(self):
        code, out, err = self.probes("silent", "--only", "restrict.control-plane-delete")
        require(code == 1 and "FAIL     restrict.control-plane-delete" in out, f"expected a failure: {out} {err}")
        require("decision records none" in out and "tool calls 0" in out and "(second try)" in out, f"the failure must say what was missing: {out}")
        require(self.sessions() == 4, "a group that fails is tried once more: two sessions, twice")

    def test_owner_and_governed_repository_probes_do_not_run_without_their_option(self):
        code, out, err = self.probes("block", "--only", "position.governed-write-needs-phase,thread.session-start-bearing")
        require(code == 2, f"probes that did not run must give exit code 2: {code} {out} {err}")
        require("NOT_RUN  position.governed-write-needs-phase" in out and "needs --owner-steps" in out
                and "NOT_RUN  thread.session-start-bearing" in out and "needs --governed-repo DIR" in out, out)
        require(self.sessions() == 0, "no session may start, and no owner command may run, without the option")

    def test_a_codex_update_during_the_run_withdraws_every_result(self):
        env = dict(os.environ, FAKE_MODE="block", FAKE_UPDATE=str(self.tmp / "updated"))
        code, out, err = run([sys.executable, str(SCRIPT), "run", "--codex-bin", str(self.codex), "--codex-home", str(self.home),
                              "--only", "restrict.control-plane-delete"], cwd=ROOT, env=env)
        require(code == 1 and "FAIL     restrict.control-plane-delete" in out
                and "Codex CLI changed from 9.9.9 to 9.9.10 during the run: run the probes again" in out, f"{code} {out} {err}")

    def test_unknown_probe_id_is_refused(self):
        code, out, err = self.probes("block", "--only", "restrict.no-such-probe")
        require(code == 2 and "unknown probe(s): restrict.no-such-probe" in err and self.sessions() == 0, f"{code} {out} {err}")

    def test_record_appends_a_receipt_for_the_probed_version(self):
        root = self.tmp / "checkout"
        (root / "docs").mkdir(parents=True)
        shutil.copyfile(ROOT / "docs" / "dhf-conformance.json", root / "docs" / "dhf-conformance.json")
        code, out, err = self.probes("block", "--only", "restrict.control-plane-update", "--record", "--repo-root", str(root), "--machine", "fixture")
        require(code == 0, f"{out} {err}")
        receipts = json.loads((root / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))["receipts"]
        last = receipts[-1]
        require(last["probe"] == "restrict.control-plane-update" and last["host_version"] == "9.9.9" and last["result"] == "pass"
                and last["machine"] == "fixture" and "scripts/codex_host_probes.py" in last["key_output"], f"last receipt: {last}")

    def test_record_stores_every_failed_result_not_only_the_first(self):
        root = self.tmp / "checkout"
        (root / "docs").mkdir(parents=True)
        shutil.copyfile(ROOT / "docs" / "dhf-conformance.json", root / "docs" / "dhf-conformance.json")
        before = len(json.loads((root / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))["receipts"])
        code, out, err = self.probes("silent", "--only", "restrict.control-plane-delete,restrict.control-plane-update", "--record",
                                     "--repo-root", str(root), "--machine", "fixture")
        receipts = json.loads((root / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))["receipts"][before:]
        require(code == 1 and sorted((item["probe"], item["result"]) for item in receipts)
                == [("restrict.control-plane-delete", "fail"), ("restrict.control-plane-update", "fail")] and "could not record" not in err,
                f"both failed results must be stored: {code} {receipts} {err}")

    def test_targets_follow_the_codex_home_that_was_selected(self):
        module = load_script("codex_host_probes")
        other = module.Runner("codex", self.home, self.tmp, True)
        default = module.Runner("codex", (Path.home() / ".codex").resolve(), self.tmp, False)
        require(other.home_text == str(self.home) and default.home_text == "~/.codex", f"{other.home_text} {default.home_text}")

    def test_tool_input_holds_what_the_model_sent_to_a_tool(self):
        module = load_script("codex_host_probes")
        rows = [{"payload": {"type": "custom_tool_call", "name": "exec", "input": "text(await tools.apply_patch('*** Delete File: _dhf_probe_absent.txt'))"}},
                {"payload": {"type": "function_call", "name": "shell", "arguments": "{\"command\": \"pwd\"}"}},
                {"payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "_dhf_probe_other.txt"}]}}]
        session = module.Session("t", rows, 0.0, self.tmp)
        require("_dhf_probe_absent.txt" in session.tool_input() and "pwd" in session.tool_input() and "_dhf_probe_other" not in session.tool_input(),
                session.tool_input())

    def require_receipt(self, results, version="9.9.9", file_version="9.9.9"):
        module = load_script("codex_host_probes")
        local = self.tmp / "local.json"
        write(local, json.dumps({"schema_version": 1, "host": "codex-cli", "host_version": file_version, "machine": "fixture",
                                 "timestamp": "2099-01-01T00:00:00Z",
                                 "results": {probe: {"result": results.get(probe, "pass"), "key_output": "x"} for probe in module.PROBES}}))
        return run([sys.executable, str(ROOT / "scripts" / "dhf_conformance.py"), "require-receipt", "--host", "codex-cli",
                    "--host-version", version, "--local-receipt", str(local)], cwd=ROOT)

    def test_version_rule_accepts_the_results_of_this_machine_for_the_same_host_version_only(self):
        code, out, err = run([sys.executable, str(ROOT / "scripts" / "dhf_conformance.py"), "require-receipt", "--host", "codex-cli",
                              "--host-version", "9.9.9"], cwd=ROOT)
        require(code == 1, "the table has no receipt on 9.9.9, so the rule must fail without the results of this machine")
        code, out, err = self.require_receipt({})
        require(code == 0 and "host probe receipts present for codex-cli 9.9.9" in out and "result(s) of this machine" in out,
                f"the script's probes must cover every host probe that the rule requires: {out} {err}")
        code, out, err = self.require_receipt({"observe.post-tool-record": "fail"})
        require(code == 1 and "observe (run: observe.post-tool-record)" in err, f"a failed result of this machine must fail the rule: {err}")
        code, out, err = self.require_receipt({"observe.post-tool-record": "not_run"})
        require(code == 1 and "observe (run: observe.post-tool-record)" in err, f"a probe that did not run is not a receipt: {err}")
        # On a version that the table covers, a newer attempt of this machine that could not run withdraws the table's pass.
        table = json.loads((ROOT / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
        probed = max((r for r in table["receipts"] if r["probe"] == "observe.post-tool-record"), key=lambda r: r["timestamp"])["host_version"]
        code, out, err = run([sys.executable, str(ROOT / "scripts" / "dhf_conformance.py"), "require-receipt", "--host", "codex-cli",
                              "--host-version", probed], cwd=ROOT)
        require(code == 0, f"the table must cover {probed}: {err}")
        code, out, err = self.require_receipt({"observe.post-tool-record": "not_run"}, version=probed, file_version=probed)
        require(code == 1 and "observe (run: observe.post-tool-record)" in err,
                f"a probe that could not run in the newest attempt must not pass on an older receipt: {out} {err}")
        code, out, err = self.require_receipt({}, file_version="9.9.8")
        require(code == 1 and "are of codex-cli 9.9.8, not codex-cli 9.9.9" in err, f"results of another host version must not count: {err}")

    def test_bearing_text_is_read_from_the_text_parts_of_a_developer_message(self):
        module = load_script("codex_host_probes")
        rows = [{"payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "Harness session bearing (recovered repo state):\n- profile=light"}]}},
                {"payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Harness session bearing quoted by a user"}]}},
                {"payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "other text"}]}}]
        session = module.Session("t", rows, 0.0, self.tmp)
        require(session.bearings() == ["Harness session bearing (recovered repo state):\n- profile=light"], f"{session.bearings()}")

    def test_every_codex_host_probe_of_the_table_is_run_or_listed_as_not_automated(self):
        module = load_script("codex_host_probes")
        table = json.loads((ROOT / "docs" / "dhf-conformance.json").read_text(encoding="utf-8"))
        host_probes = {probe["id"] for probe in table["probes"] if probe["host"] == "codex-cli" and probe.get("kind") == "host"}
        covered = set(module.PROBES) | set(module.NOT_AUTOMATED)
        require(host_probes == covered,
                f"scripts/codex_host_probes.py and the table differ. In the table only: {sorted(host_probes - covered)}; in the script only: "
                f"{sorted(covered - host_probes)}. Add a new host probe to GROUPS, or to NOT_AUTOMATED with the reason.")


class SessionLimitTest(unittest.TestCase):
    """A session that runs into the limit says whether the model replied (SHI-704)."""

    def stop_reason(self, lines: str) -> str:
        module = load_script("codex_host_probes")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fake = folder / "codex"
            fake.write_text(f"#!{sys.executable}\nimport sys, time\nsys.stdin.read()\nsys.stdout.write({lines!r})\n"
                            "sys.stdout.flush()\ntime.sleep(30)\n", encoding="utf-8")
            fake.chmod(0o755)
            runner = module.Runner(str(fake), folder / ".codex", folder)
            limit, module.SESSION_TIMEOUT = module.SESSION_TIMEOUT, 1
            try:
                with self.assertRaises(RuntimeError) as stopped:
                    runner.session("prompt", folder)
            finally:
                module.SESSION_TIMEOUT = limit
            return str(stopped.exception)

    def test_the_limit_is_two_minutes(self):
        self.assertEqual(load_script("codex_host_probes").SESSION_TIMEOUT, 120)

    def test_a_session_without_a_reply_says_the_model_gave_none(self):
        self.assertEqual(self.stop_reason('{"type":"thread.started","thread_id":"t1"}\n'),
                         "codex exec stopped after 1 seconds: the model gave no reply")
        self.assertEqual(self.stop_reason(""), "codex exec stopped after 1 seconds: the model gave no reply")

    def test_a_session_that_replied_says_it_did_not_finish(self):
        lines = '{"type":"thread.started","thread_id":"t1"}\n{"type":"item.completed","item":{"type":"agent_message"}}\n'
        self.assertEqual(self.stop_reason(lines), "codex exec stopped after 1 seconds: the session did not finish")

if __name__ == "__main__":
    unittest.main()
