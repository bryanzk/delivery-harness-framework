from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from _support import ROOT, load_script, require

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import state_records
finally:
    sys.path.pop(0)

POLICY = {"phases": {"development": {}, "review": {}}}


class CoreStateRecordsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name).resolve()
        self.state = root / "state"
        self.workspace = root / "workspace"
        (self.workspace / ".git").mkdir(parents=True)
        self.cwd = str(self.workspace)

    def _rewrite(self, path, **changes):
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(changes)
        path.write_text(json.dumps(record), encoding="utf-8")

    def test_no_core_file_names_a_host(self):
        """A hit means host knowledge reached the core: move it to the adapter of that host."""
        hits = [f"{path.name}: {word}" for path in sorted((ROOT / "dhf" / "core").glob("*.py"))
                for word in ("codex", "claude") if word in path.read_text(encoding="utf-8").lower()]
        self.assertEqual(hits, [], "dhf/core must name no host; move these to an adapter: " + ", ".join(hits))

    def test_adapter_copy_is_the_core_file(self):
        """The copy next to the hooks must be the core file, byte for byte."""
        bundle = load_script("build_guard_bundle")
        copies = dict(bundle.MODULE_COPIES)
        source = Path("dhf/core/state_records.py")
        require(source in copies, "scripts/build_guard_bundle.py must list dhf/core/state_records.py in MODULE_COPIES")
        self.assertEqual((ROOT / copies[source]).read_bytes(), (ROOT / source).read_bytes(),
                         "run: python3 scripts/build_guard_bundle.py --write")

    def test_profile_status_sources_and_remaining_time(self):
        from datetime import datetime, timedelta, timezone
        status = state_records.profile_status
        self.assertEqual(status(self.state, None), {"profile": "light", "source": "NO_WORKSPACE", "expires_at": None, "remaining_seconds": None, "created_at": None})
        self.assertEqual(status(self.state, self.cwd), {"profile": "light", "source": "NO_PROFILE", "expires_at": None, "remaining_seconds": None, "created_at": None})
        state_records.write_profile(self.state, self.cwd, "governed", "T-1", "2h")
        path = state_records.profile_path(self.state, self.cwd)
        end = datetime(2030, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        created = datetime(2029, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
        self._rewrite(path, expires_at="2030-01-01T12:00:00Z", created_at=created.isoformat())
        for seconds, soon in ((3601, False), (3600, False), (3599, True), (1, True)):
            answer = status(self.state, self.cwd, now=end - timedelta(seconds=seconds))
            self.assertEqual(answer, {"profile": "governed", "source": "OWNER_DECLARED", "expires_at": end, "remaining_seconds": seconds, "created_at": created})
            text = state_records.profile_expiry_text(answer)
            self.assertEqual(text.endswith(", less than 1 hour left"), soon, seconds)
            self.assertEqual(datetime.fromisoformat(text.split(",")[0]), end, "the time is the same instant, written with an offset")
        for late in (0, 5):
            answer = status(self.state, self.cwd, now=end + timedelta(seconds=late))
            self.assertEqual(answer, {"profile": "light", "source": "PROFILE_EXPIRED", "expires_at": end, "remaining_seconds": None, "created_at": created,
                                      "expired_profile": "governed"})
            self.assertNotIn("left", state_records.profile_expiry_text(answer))
        self._rewrite(path, profile="standard")
        self.assertEqual(status(self.state, self.cwd, now=end - timedelta(hours=3))["profile"], "standard")
        invalid = {"profile": "governed", "source": "PROFILE_INVALID", "expires_at": None, "remaining_seconds": None, "created_at": None}
        for damaged in ("", "{", "[]", "{}", "7", json.dumps({"profile": "light"}),
                        json.dumps({"profile": "open", "expires_at": "2999-01-01T00:00:00+00:00"}),
                        json.dumps({"profile": "light", "expires_at": "2999-01-01T00:00:00"}),
                        "[" * 100000, json.dumps({"profile": "light", "expires_at": "2999-01-01T00:00:00+00:00", "pad": "x" * 70000})):
            path.write_text(damaged, encoding="utf-8")
            self.assertEqual(status(self.state, self.cwd), invalid, damaged[:40])
            self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("governed", "PROFILE_INVALID"))
        # Nested too deep for the parser, and still below the size limit.
        path.write_text("[" * 60000, encoding="utf-8")
        self.assertLess(path.stat().st_size, state_records.PROFILE_READ_LIMIT)
        self.assertEqual(status(self.state, self.cwd), invalid)
        path.write_bytes(b"\xff\xfe{")
        self.assertEqual(status(self.state, self.cwd), invalid)
        self.assertIsNone(state_records.profile_expiry_text(invalid))
        self.assertIsNone(state_records.profile_expiry_text(None))

    def test_profile_status_is_a_small_read(self):
        import time
        state_records.write_profile(self.state, self.cwd, "governed", "T-1", "2h")
        started = time.monotonic()
        for _ in range(50):
            state_records.profile_status(self.state, self.cwd)
        self.assertLess((time.monotonic() - started) / 50, 0.01, "reading the profile record must stay far below the session-start budget")

    def test_workspace_key_is_the_repository_root(self):
        nested = self.workspace / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(state_records.workspace_key(str(nested)), self.workspace)
        self.assertEqual(state_records.declaration_path(self.state, str(nested)), state_records.declaration_path(self.state, self.cwd))
        for bad in (None, "", "   ", 7):
            self.assertIsNone(state_records.workspace_key(bad))
            self.assertIsNone(state_records.declaration_path(self.state, bad))
            self.assertEqual(state_records.resolve_profile(self.state, bad), ("light", "NO_WORKSPACE"))

    def test_profile_none_declared_expired_and_damaged(self):
        self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("light", "NO_PROFILE"))
        record, reason = state_records.write_profile(self.state, self.cwd, "Governed", "T-1", "1h")
        self.assertEqual((record["profile"], reason), ("governed", "PROFILE_DECLARED"))
        self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("governed", "OWNER_DECLARED"))
        path = state_records.profile_path(self.state, self.cwd)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

        past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self._rewrite(path, expires_at=past)
        self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("light", "PROFILE_EXPIRED"))

        # A record that cannot be trusted must not lower the profile.
        for damaged in ("", "{", "[]", "{}", json.dumps({"profile": "light"}),
                        json.dumps({"profile": "open", "expires_at": "2999-01-01T00:00:00+00:00"}),
                        json.dumps({"profile": "light", "expires_at": "2999-01-01T00:00:00"}),
                        json.dumps({"profile": "light", "expires_at": "soon"})):
            path.write_text(damaged, encoding="utf-8")
            self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("governed", "PROFILE_INVALID"), damaged)

        record, reason = state_records.write_profile(self.state, self.cwd, "light", "T-2", "8h")
        self.assertEqual((reason, record["declaration_existed"]), ("PROFILE_REMOVED", True))
        self.assertFalse(path.exists())
        self.assertEqual(state_records.resolve_profile(self.state, self.cwd), ("light", "NO_PROFILE"))

    def test_declaration_declared_expired_revoked_and_damaged(self):
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, POLICY), (None, "NO_DECLARATION"))
        self.assertEqual(state_records.declaration_status(self.state, self.cwd), (None, "NO_DECLARATION"))
        record, reason = state_records.write_declaration(self.state, self.cwd, "Implementation", "T-1", "30m", None)
        self.assertEqual((record["phase"], record["declared_alias"], record["ttl_seconds"], reason),
                         ("development", "implementation", 1800, "DECLARED"))
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, POLICY), ("development", "SELF_DECLARED"))
        self.assertEqual(state_records.declaration_status(self.state, self.cwd)[0], "development")
        # A phase that the policy does not name gives no phase.
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, {"phases": {"review": {}}}), (None, "DECLARATION_INVALID"))
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, {}), (None, "DECLARATION_INVALID"))

        path = state_records.declaration_path(self.state, self.cwd)
        self._rewrite(path, expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, POLICY), (None, "DECLARATION_EXPIRED"))
        self.assertEqual(state_records.declaration_status(self.state, self.cwd), (None, "DECLARATION_EXPIRED"))

        for damaged in ("", "{", "[]", "{}", json.dumps({"phase": "development"}),
                        json.dumps({"phase": "development", "expires_at": "2999-01-01T00:00:00"}),
                        json.dumps({"phase": 3, "expires_at": "2999-01-01T00:00:00+00:00"})):
            path.write_text(damaged, encoding="utf-8")
            self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, POLICY), (None, "DECLARATION_INVALID"), damaged)

        state_records.write_declaration(self.state, self.cwd, "review", "T-2", "8h", None)
        record, reason = state_records.revoke_declaration(self.state, self.cwd, "T-2-done")
        self.assertEqual((reason, record["declaration_existed"]), ("REVOKED", True))
        self.assertEqual(state_records.resolve_self_declared(self.state, self.cwd, POLICY), (None, "NO_DECLARATION"))
        record, _ = state_records.revoke_declaration(self.state, self.cwd, "T-2-again")
        self.assertFalse(record["declaration_existed"])
        events = [json.loads(line)["event"] for line in (self.state / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events, ["declare", "declare", "revoke", "revoke"])

    def test_invalid_arguments_write_nothing(self):
        session = "00000000-0000-4000-8000-000000000001"
        cases = [
            lambda: state_records.write_declaration(self.state, self.cwd, "ship", "T-1", "8h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "has space", "8h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "", "8h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "x" * 65, "8h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "T-1", "0h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "T-1", "25h", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "T-1", "8", None),
            lambda: state_records.write_declaration(self.state, self.cwd, "review", "T-1", "8h", "not-a-session"),
            lambda: state_records.write_declaration(self.state, "", "review", "T-1", "8h", session),
            lambda: state_records.write_profile(self.state, self.cwd, "open", "T-1", "8h"),
            lambda: state_records.write_profile(self.state, self.cwd, "governed", "T-1", "1d"),
            lambda: state_records.revoke_declaration(self.state, self.cwd, "has space"),
        ]
        for index, case in enumerate(cases):
            record, reason = case()
            self.assertIsNone(record, f"case {index} must be refused, got {reason}")
        self.assertFalse(self.state.exists(), "a refused call must write no record and no audit line")
        self.assertEqual(state_records.parse_ttl("24h"), timedelta(hours=24))
        self.assertEqual(state_records.parse_ttl("90m"), timedelta(minutes=90))
        self.assertEqual(state_records.parse_ttl("45s"), timedelta(seconds=45))
        self.assertEqual(state_records.parse_ttl("86400s"), timedelta(hours=24))
        for refused in ("0s", "86401s", "1d", "s", "-5s", "1.5h"):
            self.assertIsNone(state_records.parse_ttl(refused), refused)

    def test_group_grant_lines(self):
        groups = state_records.groups_from_owner_texts
        self.assertEqual(groups([]), (set(), "NO_GROUP_GRANT"))
        self.assertEqual(groups(["do the ticket", ""]), (set(), "NO_GROUP_GRANT"))
        self.assertEqual(groups(["do it\n成组授权: feature_delivery"]), ({"feature_delivery"}, "GROUP_GRANTED"))
        self.assertEqual(groups(["group-grant: a_b, c1"]), ({"a_b", "c1"}, "GROUP_GRANTED"))
        self.assertEqual(groups(["group-grant: a", "group-grant: none"]), (set(), "GROUP_GRANT_WITHDRAWN"))
        self.assertEqual(groups(["group-grant: a", "成组授权：无", "group-grant: b"]), ({"b"}, "GROUP_GRANTED"))
        # A line with a name that is not a group name does not replace an earlier grant.
        self.assertEqual(groups(["group-grant: a", "group-grant: Bad-Name!"]), ({"a"}, "GROUP_GRANTED"))
        # The grant line must be a whole line.
        self.assertEqual(groups(["please group-grant: a"]), (set(), "NO_GROUP_GRANT"))

    def test_group_grant_requirement(self):
        registry = {
            "actions": [
                {"id": "read", "level": 0, "groupable": False},
                {"id": "push", "level": 1, "groupable": True},
                {"id": "merge", "level": 1, "groupable": False},
                {"id": "rewrite", "level": 2, "groupable": False},
                "not-an-entry",
            ],
            "groups": {"delivery": {"actions": ["push"]}, "other": {"actions": []}},
        }
        need = state_records.group_grant_requirement
        self.assertEqual(need(registry, "missing", "light"), ("unknown", "merge, push, read, rewrite"))
        self.assertEqual(need(registry, "read", "governed"), ("not_required", ""))
        self.assertEqual(need(registry, "rewrite", "light"), ("refused", "LEVEL_2_NEVER_GROUPED"))
        self.assertEqual(need(registry, "merge", "light"), ("refused", "ACTION_NOT_GROUPABLE"))
        self.assertEqual(need(registry, "push", "governed"), ("refused", "GOVERNED_FORBIDS_GROUP_GRANT"))
        self.assertEqual(need(registry, "push", "standard"), ("needs_grant", ""))
        self.assertEqual(need({}, "push", "light"), ("unknown", ""))
        self.assertEqual(state_records.covering_groups(registry, "push", {"delivery", "other", "absent"}), ["delivery"])
        self.assertEqual(state_records.covering_groups(registry, "push", set()), [])
        record = state_records.record_group_grant_use(self.state, self.cwd, "push", "delivery",
                                                      "00000000-0000-4000-8000-000000000001", "light")
        line = json.loads((self.state / "audit.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(line, record)
        self.assertEqual((line["event"], line["workspace"]), ("group_grant_use", str(self.workspace)))


if __name__ == "__main__":
    unittest.main()
