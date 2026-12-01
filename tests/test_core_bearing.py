from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, load_script, require, write

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import bearing
finally:
    sys.path.pop(0)


class CoreBearingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name).resolve()
        self.repo = root / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.helper = self.repo / "scripts" / "harness_recover.py"
        self.receipts = root / "receipts"
        self.receipts.mkdir()
        self.receipt = self.receipts / bearing.RECEIPT_NAME

    def _helper(self, body):
        write(self.helper, body)

    def _receipt(self):
        return json.loads(self.receipt.read_text(encoding="utf-8"))

    def test_adapter_copy_is_the_core_file(self):
        bundle = load_script("build_guard_bundle")
        source = Path("dhf/core/bearing.py")
        copies = [copy for origin, copy in bundle.MODULE_COPIES if origin == source]
        require(len(copies) == 2, f"each adapter that gives a bearing carries one copy of the core file: {copies}")
        for copy in copies:
            self.assertEqual((ROOT / copy).read_bytes(), (ROOT / source).read_bytes(),
                             "run: python3 scripts/build_guard_bundle.py --write")

    def test_value_limit_and_missing_helper_record(self):
        self.assertEqual(bearing.one_line("a" * 50, 10), "a" * 10)
        self.assertEqual(bearing.one_line("a" * 50), "a" * 50)
        self.assertEqual(bearing.one_line(["x" * 8, "y" * 8], 10), "x" * 8 + "; ")
        text = bearing.render_context({"phase": "p" * 40, "blockers": "one\ntwo"}, 12)
        self.assertEqual(text.splitlines()[1], "- phase=" + "p" * 12)
        self.assertEqual(text.splitlines()[-1], "- blockers=one two")
        # A repository without the helper leaves a trace only when the adapter asks for it.
        self.assertIsNone(bearing.run(str(self.repo), self.receipts))
        self.assertFalse(self.receipt.exists())
        self.assertIsNone(bearing.run(str(self.repo), self.receipts, record_missing_helper=True))
        self.assertEqual(self._receipt()["last_outcome"], "no_recover_helper")

    def test_the_four_items_of_the_specification_are_always_present(self):
        """Phase, confirmed facts, blockers, next safe task: each has a line, and a missing one is unknown."""
        self.assertEqual(bearing.ITEMS[:2], ("phase", "next_safe_task"))
        for item in ("phase", "confirmed_facts", "blockers", "next_safe_task"):
            self.assertIn(item, bearing.ITEMS)
        empty = bearing.render_context({})
        self.assertEqual(empty.splitlines()[0], bearing.HEADER)
        self.assertEqual(empty.splitlines()[1:], [f"- {item}=unknown" for item in bearing.ITEMS])
        full = bearing.render_context({
            "phase": "review", "next_safe_task": "run\nthe gate", "boundary_verdict": "safe", "dirty_status": "clean",
            "confirmed_facts": ["tests pass", "branch is pushed"], "blockers": [], "grant": "push_main", "extra": "ignored",
        })
        self.assertEqual(full.splitlines()[1:], [
            "- phase=review", "- next_safe_task=run the gate", "- boundary_verdict=safe", "- dirty_status=clean",
            "- confirmed_facts=tests pass; branch is pushed", "- blockers=none",
        ])
        # The bearing restores facts, not permission: a key that is not an item never reaches the text.
        self.assertNotIn("grant", full)
        self.assertNotIn("push_main", full)
        self.assertEqual(bearing.one_line(None), "unknown")
        self.assertEqual(bearing.one_line("  "), "unknown")

    def test_delivered_and_receipt(self):
        self._helper("import json\nprint(json.dumps({'phase': 'validation', 'next_safe_task': 'run gate', 'blockers': ['CI is red']}))\n")
        nested = self.repo / "a" / "b"
        nested.mkdir(parents=True)
        text = bearing.run(str(nested), self.receipts, 5.0)
        self.assertIn("- phase=validation", text)
        self.assertIn("- blockers=CI is red", text)
        self.assertIn("- confirmed_facts=unknown", text)
        receipt = self._receipt()
        self.assertEqual((receipt["last_outcome"], receipt["runs"], receipt["delivered"], receipt["misses"], receipt["budget_seconds"]),
                         ("delivered", 1, 1, 0, 5.0))
        self.assertEqual(receipt["last_repo_root"], str(self.repo))

    def test_flag_chain_falls_back_only_on_an_unknown_flag(self):
        self._helper("import json, sys\n"
                     "if '--bearing' in sys.argv or '--boundary' in sys.argv:\n"
                     "    flag = '--bearing' if '--bearing' in sys.argv else '--boundary'\n"
                     "    print('error: unrecognized arguments: ' + flag, file=sys.stderr)\n"
                     "    raise SystemExit(2)\n"
                     "print(json.dumps({'phase': 'planning'}))\n")
        self.assertIn("- phase=planning", bearing.run(str(self.repo), self.receipts, 5.0))
        self._helper("raise SystemExit(4)\n")
        self.assertIsNone(bearing.run(str(self.repo), self.receipts, 5.0))
        self.assertEqual(self._receipt()["last_outcome"], "recover_failed")

    def test_a_helper_that_is_too_slow_is_a_miss_inside_the_budget(self):
        self._helper("import time\ntime.sleep(5)\n")
        started = time.monotonic()
        self.assertIsNone(bearing.run(str(self.repo), self.receipts, 0.2))
        self.assertLess(time.monotonic() - started, 2.0, "the helper must be stopped at the budget")
        receipt = self._receipt()
        self.assertEqual((receipt["last_outcome"], receipt["misses"], receipt["last_miss_outcome"]), ("timeout", 1, "timeout"))

    def test_invalid_output_is_a_miss(self):
        for body in ("print('not json')\n", "print('[1, 2]')\n", "pass\n"):
            self._helper(body)
            self.assertIsNone(bearing.run(str(self.repo), self.receipts, 5.0), body)
            self.assertEqual(self._receipt()["last_outcome"], "recover_output_invalid", body)

    def test_runs_that_leave_no_trace(self):
        outside = Path(self._tmp.name).resolve() / "outside"
        outside.mkdir()
        for cwd in (str(outside), "", None, 3, str(outside / "missing")):
            self.assertIsNone(bearing.run(cwd, self.receipts, 5.0))
        # A repository without the helper is not governed.
        self.assertIsNone(bearing.run(str(self.repo), self.receipts, 5.0))
        self.assertFalse(self.receipt.exists())
        # The receipt directory is never created.
        self._helper("import json\nprint(json.dumps({'phase': 'review'}))\n")
        absent = Path(self._tmp.name) / "absent"
        self.assertIn("- phase=review", bearing.run(str(self.repo), absent, 5.0))
        self.assertFalse(absent.exists())

    def test_a_damaged_receipt_is_replaced(self):
        self._helper("import json\nprint(json.dumps({'phase': 'review'}))\n")
        for damaged in ("", "{", "[]"):
            self.receipt.write_text(damaged, encoding="utf-8")
            self.assertIsNotNone(bearing.run(str(self.repo), self.receipts, 5.0))
            self.assertEqual(self._receipt()["runs"], 1, damaged)


if __name__ == "__main__":
    unittest.main()
