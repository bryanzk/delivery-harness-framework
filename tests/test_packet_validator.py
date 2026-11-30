from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, run

PACKET_VALIDATOR = ROOT / "scripts" / "validate_dhf_packet.py"
SCHEMA = ROOT / "schemas" / "dhf-packet.schema.json"


class PacketValidatorTest(unittest.TestCase):
    def setUp(self):
        self.example = json.loads(SCHEMA.read_text(encoding="utf-8"))["examples"][0]

    def validate(self, packet, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "packet.json"
            path.write_text(packet if isinstance(packet, str) else json.dumps(packet), encoding="utf-8")
            return run([sys.executable, str(PACKET_VALIDATOR), str(path), *extra, "--json"], cwd=tmp)

    def test_packet_validator_accepts_schema_example(self):
        code, out, err = self.validate(self.example, "--schema", str(SCHEMA))
        self.assertEqual(code, 0, err or out)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "valid")
        self.assertTrue(payload["ok"])

    def test_packet_validator_finds_the_schema_by_default(self):
        """Without --schema the validator reads schemas/dhf-packet.schema.json of this repository."""
        code, out, err = self.validate(self.example)
        self.assertEqual(code, 0, err or out)
        self.assertEqual(Path(json.loads(out)["schema"]), SCHEMA.resolve())

    def test_packet_validator_rejects_invalid_and_sensitive_fields(self):
        invalid = dict(self.example)
        invalid["phase"] = "finished"
        invalid["secret"] = "must-not-enter-a-packet"
        code, out, err = self.validate(invalid, "--schema", str(SCHEMA))
        self.assertEqual(code, 1, err or out)
        paths = {item["path"] for item in json.loads(out)["errors"]}
        self.assertIn("$.phase", paths)
        self.assertIn("$.secret", paths)
        self.assertNotIn("must-not-enter-a-packet", out)

    def test_packet_validator_rejects_empty_and_unreadable_packets(self):
        code, out, err = self.validate({}, "--schema", str(SCHEMA))
        self.assertEqual(code, 1, err or out)
        self.assertEqual(json.loads(out)["status"], "invalid")
        code, out, err = self.validate("not json", "--schema", str(SCHEMA))
        self.assertEqual(code, 1, err or out)
        self.assertEqual(json.loads(out)["errors"][0]["code"], "packet_json")

    def test_packet_validator_reports_a_missing_schema_as_an_error(self):
        code, out, err = self.validate(self.example, "--schema", str(ROOT / "schemas" / "absent.schema.json"))
        self.assertEqual(code, 2, err or out)
        self.assertEqual(json.loads(out)["status"], "error")


if __name__ == "__main__":
    unittest.main()
