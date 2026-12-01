from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import require, run, run_with_input, write
from _codex_support import COMPACTION_PROBE, COMPACTION_RECORDER, CONTEXT_METER, load_source_hooks


class CodexCompactionTest(unittest.TestCase):
    def test_compaction_recorder_records_host_events(self):
        spec = importlib.util.spec_from_file_location("compaction_recorder_test", COMPACTION_RECORDER)
        require(spec is not None and spec.loader is not None, "compaction recorder should be importable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_file = tmp_path / "harness" / "compaction_ordinals.json"

            def entry(session_id):
                return module.lookup(session_id, state_file)

            now = 1_800_000_000.0
            require(module.record({"hook_event_name": "SessionStart", "source": "startup", "session_id": "s1"}, state_file, now),
                    "startup should create a record")
            require(entry("s1") == {"ordinal": 0, "complete": True, "updated_at": now},
                    f"startup record should be complete at ordinal 0: {entry('s1')}")
            for _ in range(2):
                module.record({"hook_event_name": "PostCompact", "trigger": "manual", "session_id": "s1"}, state_file, now)
            require(entry("s1")["ordinal"] == 2 and entry("s1")["complete"] and entry("s1")["last_trigger"] == "manual",
                    f"each PostCompact should add one: {entry('s1')}")
            module.record({"hook_event_name": "SessionStart", "source": "compact", "session_id": "s1"}, state_file, now)
            module.record({"hook_event_name": "SessionStart", "source": "startup", "session_id": "s1"}, state_file, now)
            require(entry("s1")["ordinal"] == 2, "a later SessionStart must not reset or add to the ordinal")

            module.record({"hook_event_name": "SessionStart", "source": "resume", "session_id": "s2"}, state_file, now)
            require(entry("s2") == {"ordinal": 0, "complete": False, "updated_at": now},
                    "a session first seen on resume is incomplete: earlier compactions were not observed")
            module.record({"hook_event_name": "PostCompact", "trigger": "auto", "session_id": "s3"}, state_file, now)
            require(entry("s3")["ordinal"] == 1 and not entry("s3")["complete"],
                    "a session first seen on PostCompact is incomplete")

            before = state_file.read_bytes()
            for payload in (
                {"hook_event_name": "PostCompact"},
                {"hook_event_name": "PostCompact", "session_id": "  "},
                {"hook_event_name": "UserPromptSubmit", "session_id": "s1"},
                {"session_id": "s1"},
                {"hook_event_name": "SessionStart", "source": "unexpected", "session_id": "s1"},
            ):
                require(not module.record(payload, state_file, now), f"payload must not change state: {payload}")
            require(state_file.read_bytes() == before, "ignored payloads must leave the state file unchanged")

            later = now + module.RETENTION_SECONDS + 1
            module.record({"hook_event_name": "SessionStart", "source": "startup", "session_id": "s4"}, state_file, later)
            require(entry("s1") is None and entry("s4") is not None, "records unused past retention should be dropped")

            state_file.write_text("{not json\n", encoding="utf-8")
            module.record({"hook_event_name": "PostCompact", "session_id": "s5"}, state_file, later)
            require(entry("s5")["ordinal"] == 1, "a corrupt state file should be replaced, not block recording")
            require(oct(state_file.stat().st_mode & 0o777) == "0o600", "state file should be private")

            codex_home = tmp_path / ".codex"
            env = {**os.environ, "CODEX_HOME": str(codex_home)}
            for text in (json.dumps({"hook_event_name": "PostCompact", "session_id": "cli"}), "not-json", ""):
                code, out, err = run_with_input([sys.executable, str(COMPACTION_RECORDER)], text, env=env)
                require(code == 0 and out == "" and err == "", f"recorder must exit 0 and print nothing: {code} {out!r} {err!r}")
            require(module.lookup("cli", codex_home / "harness" / "compaction_ordinals.json")["ordinal"] == 1,
                    "the CLI should record into $CODEX_HOME/harness")

            hooks = load_source_hooks()["hooks"]
            recorder = "/usr/bin/python3 ~/.codex/hooks/compaction_recorder.py"
            post = [h["command"] for g in hooks.get("PostCompact", []) for h in g["hooks"]]
            start_groups = hooks["SessionStart"]
            require(post == [recorder], f"PostCompact should register only the recorder: {post}")
            recorder_groups = [group for group in start_groups if recorder in [h["command"] for h in group["hooks"]]]
            require(len(recorder_groups) == 1 and [h["command"] for h in recorder_groups[0]["hooks"]] == [recorder]
                    and recorder_groups[0].get("matcher") == "*" and start_groups.index(recorder_groups[0]) == 1,
                    "the recorder should run in its own second SessionStart group for every source")
            require(recorder not in [h["command"] for h in start_groups[0]["hooks"]],
                    "the existing SessionStart group keeps its hook indexes")

    def test_compaction_probe_reads_recorded_ordinal(self):
        recorder_spec = importlib.util.spec_from_file_location("compaction_recorder_probe_test", COMPACTION_RECORDER)
        recorder = importlib.util.module_from_spec(recorder_spec)
        recorder_spec.loader.exec_module(recorder)
        with tempfile.TemporaryDirectory() as tmp:
            codex_home = Path(tmp) / ".codex"
            state_file = codex_home / "harness" / "compaction_ordinals.json"
            recorder.record({"hook_event_name": "SessionStart", "source": "startup", "session_id": "complete"}, state_file)
            recorder.record({"hook_event_name": "PostCompact", "session_id": "complete"}, state_file)
            recorder.record({"hook_event_name": "PostCompact", "session_id": "complete"}, state_file)
            recorder.record({"hook_event_name": "PostCompact", "session_id": "partial"}, state_file)
            env = {**os.environ, "CODEX_HOME": str(codex_home)}

            started = time.perf_counter()
            code, out, err = run_with_input([sys.executable, str(COMPACTION_PROBE)],
                                            json.dumps({"session_id": "complete", "cwd": tmp}), env=env)
            elapsed = time.perf_counter() - started
            require(code == 0 and err == "", f"probe should succeed silently: {err or out}")
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            require("compaction_ordinal=2 (host-observed)" in context, f"complete record should inject its ordinal: {context}")
            require(elapsed < 0.5, f"probe should stay fast, got {elapsed:.3f}s")

            for text in (json.dumps({"session_id": "partial"}), json.dumps({"session_id": "unknown"}),
                         json.dumps({"cwd": tmp}), "not-json"):
                code, out, err = run_with_input([sys.executable, str(COMPACTION_PROBE)], text, env=env)
                require(code == 0 and err == "" and json.loads(out) == {"continue": True},
                        f"no complete record must inject nothing: {text} -> {out}")

            receipt = json.loads((codex_home / "harness" / "compaction_probe_receipt.json").read_text(encoding="utf-8"))
            require(receipt["outcomes"] == {"hit": 1, "incomplete_record": 1, "no_record": 1, "no_session_id": 2},
                    f"each outcome should be counted once per prompt: {receipt}")
            require(not (codex_home / "harness" / "evidence").exists(), "a miss must not write evidence")
            procs = [subprocess.Popen([sys.executable, str(COMPACTION_PROBE)], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
                     for _ in range(8)]
            for proc in procs:
                proc.communicate(json.dumps({"session_id": "complete"}).encode())
            receipt = json.loads((codex_home / "harness" / "compaction_probe_receipt.json").read_text(encoding="utf-8"))
            require(receipt["outcomes"]["hit"] == 9, f"concurrent prompts must not lose counts: {receipt}")
            source = COMPACTION_PROBE.read_text(encoding="utf-8")
            require('"sessions"' not in source and "rglob" not in source and "transcript_path" not in source,
                    "the probe must not read session transcripts")

    def test_context_meter_persistence(self):
        spec = importlib.util.spec_from_file_location("context_meter_test", CONTEXT_METER)
        require(spec is not None and spec.loader is not None, "context meter should be importable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        require(module.USAGE_FIELDS_PRESENT is False, "R4 must consume the W2a usage-fields-absent conclusion")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            absent_home = tmp_path / "absent-home"
            observed_payload = {
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "total_tokens": 150,
                    "context_window": 1000,
                }
            }
            degraded = module.build_context(
                observed_payload,
                ordinal=3,
                codex_home=absent_home,
                usage_fields_present=False,
            )
            require(degraded["signal"] == "ordinal-only", "usage-absent conclusion must degrade to ordinal-only")
            require(degraded["token_usage"] == "unknown", "degraded context must not consume unproven usage")
            require(degraded["remaining_capacity"] == "unknown", "degraded context must not invent capacity")
            require("compaction_ordinal=3 (host-observed)" in degraded["additional_context"],
                    "degraded context should preserve the host-observed ordinal")
            require(not (absent_home / "harness" / "meter.json").exists(),
                    "usage-absent path must not create meter.json")

            present_home = tmp_path / "present-home"
            metered = module.build_context(
                observed_payload,
                ordinal=4,
                codex_home=present_home,
                usage_fields_present=True,
            )
            meter_path = present_home / "harness" / "meter.json"
            require(meter_path.is_file(), "usage-present path should persist observed meter data")
            meter = json.loads(meter_path.read_text(encoding="utf-8"))
            require(
                meter["token_usage"] == {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                "meter should persist only observed token usage",
            )
            require(meter["context_window"] == 1000 and meter["remaining_capacity"] == 850,
                    "meter should calculate capacity only from observed total and window")
            require(metered["remaining_capacity"] == 850, "metered context should expose observed remaining capacity")

            missing_usage_home = tmp_path / "missing-usage-home"
            unavailable = module.build_context(
                {},
                ordinal=5,
                codex_home=missing_usage_home,
                usage_fields_present=True,
            )
            require(unavailable["token_usage"] == "unknown" and unavailable["remaining_capacity"] == "unknown",
                    "a usage-capable shape without values must stay unknown")
            require(not (missing_usage_home / "harness" / "meter.json").exists(),
                    "missing usage values must not persist fabricated meter data")

            probe_spec = importlib.util.spec_from_file_location("compaction_probe_meter_test", COMPACTION_PROBE)
            require(probe_spec is not None and probe_spec.loader is not None, "compaction probe should be importable")
            probe_module = importlib.util.module_from_spec(probe_spec)
            probe_spec.loader.exec_module(probe_module)
            response = probe_module.inject_response(6, observed_payload, absent_home)
            context = response["hookSpecificOutput"]["additionalContext"]
            require(
                context == "compaction_ordinal=6 (host-observed); context_pressure_signal=ordinal-only",
                "compaction probe should inject only the host-observed ordinal pressure signal",
            )
            require(not (absent_home / "harness" / "meter.json").exists(),
                    "source integration must follow the usage-absent conclusion")


if __name__ == "__main__":
    unittest.main()
