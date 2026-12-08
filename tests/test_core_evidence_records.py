from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script, require

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import evidence_records
finally:
    sys.path.pop(0)

SECRET = "sk-" + "s3cret" * 4


def event(**changes):
    values = dict(timestamp="2026-12-01T10:00:00+00:00", session_id="s-1", cwd="/work/repo", phase="review",
                  tool_name="shell", command="echo ok", output="ok", output_source="tool_response",
                  keep_output_text=False, exit_code=None, raw_capture=False)
    values.update(changes)
    return evidence_records.build_tool_event(**values)


class CoreEvidenceRecordsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "evidence"

    def test_adapter_copy_is_the_core_file(self):
        bundle = load_script("build_guard_bundle")
        source = Path("dhf/core/evidence_records.py")
        copies = [copy for origin, copy in bundle.MODULE_COPIES if origin == source]
        adapters = sorted(path.name for path in (ROOT / "dhf" / "adapters").iterdir() if path.is_dir())
        owners = sorted(copy.parts[2] for copy in copies)
        require(owners == adapters, f"each adapter that writes evidence carries one copy of the core file: {copies}")
        for copy in copies:
            self.assertEqual((ROOT / copy).read_bytes(), (ROOT / source).read_bytes(),
                             "run: python3 scripts/build_guard_bundle.py --write")

    def test_command_and_tool_output_text_are_not_kept(self):
        built = event(command=f"curl -H 'Authorization: {SECRET}' https://example.test", output=f"token={SECRET}")
        self.assertNotIn(SECRET, json.dumps(built))
        self.assertEqual(built["key_output"], "")
        self.assertEqual((built["command_present"], built["command_length"]), (True, len(f"curl -H 'Authorization: {SECRET}' https://example.test")))
        self.assertEqual(built["output_length"], len(f"token={SECRET}"))
        self.assertEqual(len(built["command_sha256_prefix"]), 12)
        self.assertNotIn("command_head", built)
        self.assertEqual(event(command="a")["command_sha256_prefix"], event(command="a")["command_sha256_prefix"])
        self.assertNotEqual(event(command="a")["command_sha256_prefix"], event(command="b")["command_sha256_prefix"])

    def test_text_is_kept_only_when_the_caller_states_it(self):
        kept = event(output="x" * 900, keep_output_text=True)
        self.assertEqual((len(kept["key_output"]), kept["output_length"], kept["truncated"]), (500, 900, True))
        raw = event(command="c" * 300, raw_capture=True)
        self.assertEqual((len(raw["command_head"]), raw["raw_capture"]), (200, True))

    def test_exit_code_is_recorded_only_when_it_is_an_integer(self):
        for value, observed in ((0, True), (3, True), (None, False), ("0", False), (True, False), (1.0, False)):
            built = event(exit_code=value)
            self.assertEqual(built["exit_code_observed"], observed, repr(value))
            self.assertEqual("exit_code" in built, observed, repr(value))
        self.assertEqual(event(exit_code=3)["exit_code"], 3)

    def test_empty_values_and_unknown_phase(self):
        built = event(session_id="", command="", output="", output_source="none")
        self.assertEqual((built["command_present"], built["command_length"], built["output_length"]), (False, 0, 0))
        self.assertEqual(evidence_records.known_phase("review"), "review")
        for value in ("", "deploy", None, 3):
            self.assertEqual(evidence_records.known_phase(value), "unknown")
        self.assertEqual(len(event(cwd="d" * 900)["cwd"]), 500)

    def test_record_appends_with_owner_only_modes(self):
        self.assertIsNone(evidence_records.record(self.dir, event()))
        self.assertIsNone(evidence_records.record(self.dir, event(tool_name="second")))
        target = self.dir / "2026-12-01.jsonl"
        lines = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([line["tool_name"] for line in lines], ["shell", "second"])
        self.assertEqual(stat.S_IMODE(self.dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_a_full_file_rotates(self):
        self.assertIsNone(evidence_records.record(self.dir, event()))
        target = self.dir / "2026-12-01.jsonl"
        with target.open("r+b") as handle:
            handle.seek(evidence_records.MAX_FILE_BYTES - 1)
            handle.write(b"\0")
        self.assertIsNone(evidence_records.record(self.dir, event(tool_name="rotated")))
        rotated = self.dir / "2026-12-01.1.jsonl"
        self.assertEqual(json.loads(rotated.read_text(encoding="utf-8"))["tool_name"], "rotated")

    def test_an_oversized_record_is_shortened_or_refused(self):
        big = event()
        big["note"] = "n" * (evidence_records.MAX_RECORD_BYTES + 1)
        shortened = json.loads(evidence_records.serialize_event(big))
        self.assertEqual((shortened["truncated"], len(shortened["note"])), (True, 64))
        hopeless = event()
        hopeless["blob"] = ["n" * 64] * 400
        with self.assertRaises(ValueError):
            evidence_records.serialize_event(hopeless)
        failure = evidence_records.record(self.dir, hopeless)
        self.assertIn("hard limit", failure)
        self.assertEqual(list(self.dir.glob("*.jsonl")), [], "a refused record must write no line")

    def test_a_directory_that_cannot_be_written_is_reported_not_raised(self):
        blocker = Path(self._tmp.name) / "a-file"
        blocker.write_text("x", encoding="utf-8")
        failure = evidence_records.record(blocker / "evidence", event())
        self.assertIsInstance(failure, str)
        self.assertTrue(failure)
        if os.geteuid() != 0:
            locked = Path(self._tmp.name) / "locked"
            locked.mkdir()
            self.assertIsNone(evidence_records.record(locked, event()))
            os.chmod(locked / "2026-12-01.jsonl", 0o400)
            os.chmod(locked, 0o500)
            try:
                # append_event sets the directory mode back to 0700, so the write succeeds
                # or fails by the file mode; in both cases nothing is raised.
                result = evidence_records.record(locked, event())
                self.assertTrue(result is None or isinstance(result, str))
            finally:
                os.chmod(locked, 0o700)
        self.assertIsInstance(evidence_records.record(self.dir, {"no": "timestamp"}), str)

    def test_routine_event_has_only_the_fields_of_the_schema(self):
        schema = json.loads((ROOT / "schemas" / "evidence.schema.json").read_text(encoding="utf-8"))
        built = evidence_records.build_routine_event(
            timestamp="2026-12-01T10:00:00+00:00", session_id="s-1", cwd="/work/repo", phase="deploy", tool_name="shell",
            action_kind="execute", target_paths=[], command=f"echo {SECRET}", outcome="host_reported_failure", exit_code=3,
            extra={"agent": "a-1", "duration_ms": 12, "flag": True, "nested": {"x": SECRET}, "list": [SECRET], "empty": "",
                   "outcome": "forged", "long": "L" * 200, 5: "not a string key"})
        self.assertLessEqual(set(schema["required"]), set(built))
        self.assertLessEqual(set(built), set(schema["properties"]))
        self.assertNotIn(SECRET, json.dumps(built))
        self.assertEqual((built["phase"], built["exit_code"], built["failure_class"], built["evidence_kind"]), ("unknown", 3, "unknown", "routine"))
        metadata = built["metadata"]
        self.assertEqual((metadata["outcome"], metadata["agent"], metadata["duration_ms"], metadata["flag"], len(metadata["long"])),
                         ("host_reported_failure", "a-1", 12, True, 64))
        for dropped in ("nested", "list", "empty", 5):
            self.assertNotIn(dropped, metadata)
        self.assertEqual((metadata["target_paths"], metadata["target_unresolved"]), ([], True))
        self.assertIsNone(evidence_records.record(self.dir, built))

        plain = evidence_records.build_routine_event(
            timestamp="2026-12-01T10:00:00+00:00", session_id="", cwd="", phase="review", tool_name="", action_kind="fly",
            target_paths=["/a", "", 3, None] + ["/p"] * 30, command="", outcome="fine", exit_code=None)
        self.assertNotIn("session_id", plain)
        self.assertNotIn("exit_code", plain)
        self.assertEqual((plain["cwd"], plain["tool_name"], plain["phase"], plain["failure_class"]), ("unknown", "unknown", "review", "none"))
        metadata = plain["metadata"]
        self.assertEqual((metadata["action_kind"], metadata["outcome"], metadata["command_present"], metadata["exit_code_observed"]),
                         ("unrecognized", "unknown", False, False))
        self.assertEqual((len(metadata["target_paths"]), metadata["target_paths_truncated"]), (20, True))
        self.assertNotIn("target_unresolved", metadata)
        self.assertNotIn("command_sha256_prefix", metadata)


if __name__ == "__main__":
    unittest.main()
