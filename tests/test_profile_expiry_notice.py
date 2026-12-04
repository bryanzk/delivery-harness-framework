"""SHI-707: when the owner's governed record has expired, session start and `status` say so.

The expiry rule does not change: an expired record counts as light, and the
Guard lets a write without a phase through. Only the text changes.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from _codex_support import CODEX_TASK, _harness_guard_test_env
from _support import ROOT, clear_immutable, run, run_with_input, write
from dhf.core import bearing, state_records

CLAUDE = ROOT / "dhf/adapters/claude_code"
CODEX = ROOT / "dhf/adapters/codex"
CLAUDE_HOOK = CLAUDE / "dhf_bearing.py"
CODEX_HOOK = CODEX / "hooks/session_bearing.py"
DHF_TASK = CLAUDE / "bin/dhf-task"
PAST = "2026-01-01T12:00:00+00:00"
NOTICE = ("- profile_notice=the previous governed record expired; this workspace is now light. "
          "Tell the owner in your next reply. Only the owner sets the profile. [computed now]")


def shown(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone().replace(microsecond=0).isoformat()


class CoreExpiryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.state = root / "state"
        self.cwd = str(root / "repo")
        write(root / "repo/.git/HEAD", "a" * 40)

    def test_expired_record_names_its_profile_and_stays_on_disk(self):
        for profile in ("governed", "standard"):
            with self.subTest(profile=profile):
                record, _ = state_records.write_profile(self.state, self.cwd, profile, "T-1", "2h")
                end = datetime.fromisoformat(record["expires_at"])
                path = state_records.profile_path(self.state, self.cwd)
                before = path.read_bytes()
                live = state_records.profile_status(self.state, self.cwd, now=end - timedelta(seconds=1))
                self.assertNotIn("expired_profile", live, "only an expired record has the key")
                answer = state_records.profile_status(self.state, self.cwd, now=end)
                self.assertEqual((answer["profile"], answer["source"], answer["expired_profile"]),
                                 ("light", "PROFILE_EXPIRED", profile))
                self.assertEqual(state_records.resolve_profile(self.state, self.cwd)[0], profile, "the record is still live now")
                self.assertEqual(path.read_bytes(), before, "reading never changes the record")

    def test_no_record_and_damaged_record_have_no_expired_profile(self):
        self.assertNotIn("expired_profile", state_records.profile_status(self.state, self.cwd))
        state_records.write_profile(self.state, self.cwd, "governed", "T-1", "2h")
        write(state_records.profile_path(self.state, self.cwd), "{")
        self.assertNotIn("expired_profile", state_records.profile_status(self.state, self.cwd))

    def test_profile_lines(self):
        end = datetime(2030, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        stamp = end.astimezone().isoformat()
        expired = {"profile": "light", "source": "PROFILE_EXPIRED", "expires_at": end, "remaining_seconds": None}
        self.assertEqual(bearing.profile_lines({**expired, "expired_profile": "governed"}),
                         [f"- profile=light [computed now, previous governed record expired {stamp}]", NOTICE])
        self.assertEqual(bearing.profile_lines({**expired, "expired_profile": "standard"}),
                         [f"- profile=light [computed now, previous standard record expired {stamp}]"])
        # A status from a record reader of before this release has no `expired_profile`.
        self.assertEqual(bearing.profile_lines(expired), [f"- profile=light [computed now, owner record expired {stamp}]"])
        self.assertEqual(bearing.profile_lines({**expired, "expired_profile": "root"}),
                         [f"- profile=light [computed now, owner record expired {stamp}]"])
        self.assertEqual(bearing.profile_lines(None), [])
        self.assertEqual(bearing.profile_lines({"profile": "light", "source": "NO_PROFILE"}),
                         ["- profile=light [computed now, no owner record]"])


class HostExpiryTest(unittest.TestCase):
    """Both hosts, from one expired record of each host's state directory."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(clear_immutable, tmp.name)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.env = _harness_guard_test_env(self.home)
        self.env.update(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home / ".claude"),
                        CODEX_HOME=str(self.home / ".codex"),
                        CODEX_HARNESS_EVIDENCE_DIR=str(self.home / ".codex/harness/evidence"))
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.env.pop("CLAUDE_CODE_REMOTE", None)
        self.repo = self.root / "repo"
        write(self.repo / ".git/HEAD", "a" * 40)
        self.hosts = (
            ("claude", CLAUDE_HOOK, self.home / ".claude/dhf/task-state"),
            ("codex", CODEX_HOOK, self.home / ".codex/task-state"),
        )

    def call(self, script, payload):
        code, out, err = run_with_input([sys.executable, str(script)], json.dumps(payload), env=self.env)
        self.assertEqual((code, err), (0, ""), script.name)
        return json.loads(out) if out else {}

    def start(self, hook, source="startup"):
        answer = self.call(hook, {"cwd": str(self.repo), "hook_event_name": "SessionStart", "source": source})
        return answer.get("hookSpecificOutput", {}).get("additionalContext", "")

    def guard(self, name, path):
        if name == "codex":
            script, tool = CODEX / "hooks/harness_guard.py", {"tool_name": "write", "tool_input": {"path": str(path), "content": "x"}}
        else:
            script, tool = CLAUDE / "dhf_guard.py", {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "x"}}
        answer = self.call(script, {"cwd": str(self.repo), "hook_event_name": "PreToolUse",
                                    "session_id": "019b0000-0000-7000-8000-000000000000", **tool})
        reason = answer.get("reason") or answer.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
        return reason.removeprefix("[harness] ").split(" ", 1)[0]

    def expire(self, state, profile="governed"):
        state_records.write_profile(state, str(self.repo), profile, "T-1", "2h")
        path = state_records.profile_path(state, str(self.repo))
        write(path, json.dumps({**json.loads(path.read_text()), "expires_at": PAST}))
        return path

    def status(self, name):
        if name == "codex":
            code, out, err = run([sys.executable, str(CODEX_TASK), "status"], cwd=self.repo, env=self.env)
        else:
            code, out, err = run_with_input([sys.executable, str(DHF_TASK), "status"], "", cwd=self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        return out

    def test_expiry_lets_writes_through_and_keeps_the_control_plane(self):
        for name, _, state in self.hosts:
            with self.subTest(host=name):
                state_records.write_profile(state, str(self.repo), "governed", "T-1", "2h")
                self.assertEqual(self.guard(name, self.repo / "a.txt"), "governed_write_without_phase")
                path = self.expire(state)
                before = path.read_bytes()
                self.assertEqual(self.guard(name, self.repo / "a.txt"), "", "an expired record is light")
                plane = self.home / ".codex/hooks/x.py" if name == "codex" else self.repo / ".claude/hooks/x.py"
                self.assertNotEqual(self.guard(name, plane), "", "the control plane stays protected")
                self.assertEqual(path.read_bytes(), before)
                state_records.write_profile(state, str(self.repo), "light", "T-1", "8h")

    def test_session_text_names_the_expired_governed_record(self):
        for name, hook, state in self.hosts:
            with self.subTest(host=name):
                self.expire(state)
                expected = f"- profile=light [computed now, previous governed record expired {shown(PAST)}]"
                # Only the record: the short text.
                self.assertEqual(self.start(hook).splitlines(), ["DHF profile:", expected, NOTICE])
                # With a recovery helper, for every source of a new context.
                write(self.repo / "scripts/harness_recover.py", "print('{\"phase\": \"review\"}')")
                for source in ("startup", "resume", "compact"):
                    lines = self.start(hook, source).splitlines()
                    self.assertIn(expected, lines, source)
                    self.assertEqual(lines[lines.index(expected) + 1], NOTICE, source)
                (self.repo / "scripts/harness_recover.py").unlink()
                # The owner sets the profile to light: the record and the notice are gone.
                state_records.write_profile(state, str(self.repo), "light", "T-1", "8h")
                self.assertEqual(self.start(hook), "")

    def test_an_expired_standard_record_has_no_notice(self):
        for name, hook, state in self.hosts:
            with self.subTest(host=name):
                self.expire(state, "standard")
                self.assertEqual(self.start(hook).splitlines(),
                                 ["DHF profile:", f"- profile=light [computed now, previous standard record expired {shown(PAST)}]"])
                state_records.write_profile(state, str(self.repo), "light", "T-1", "8h")

    def test_status_names_the_previous_profile(self):
        for name, _, state in self.hosts:
            with self.subTest(host=name):
                self.expire(state)
                out = self.status(name)
                self.assertIn("profile=light (PROFILE_EXPIRED; previous=governed)\n", out + "\n")
                self.assertIn(f"profile_expired_at={shown(PAST)}", out)
                state_records.write_profile(state, str(self.repo), "light", "T-1", "8h")
                out = self.status(name)
                self.assertIn("profile=light (NO_PROFILE)", out)
                self.assertNotIn("previous=", out)
        self.expire(self.hosts[0][2])
        code, out, err = run_with_input([sys.executable, str(DHF_TASK), "status", "--json"], "", cwd=self.repo, env=self.env)
        data = json.loads(out)
        self.assertEqual((data["profile"], data["expired_profile"]), ({"value": "light", "source": "PROFILE_EXPIRED"}, "governed"))
        state_records.write_profile(self.hosts[0][2], str(self.repo), "light", "T-1", "8h")
        code, out, err = run_with_input([sys.executable, str(DHF_TASK), "status", "--json"], "", cwd=self.repo, env=self.env)
        self.assertIsNone(json.loads(out)["expired_profile"])


if __name__ == "__main__":
    unittest.main()
