from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from _codex_support import _harness_guard_test_env
from _support import ROOT, run, run_at_terminal, run_with_input, write
from dhf.core import state_records, thread_notes as notes

ADAPTERS = ROOT / "dhf" / "adapters"
NOW = datetime(2026, 12, 2, 14, tzinfo=timezone.utc)
HEAD, NEXT_HEAD = "a" * 40, "b" * 40
SECRETS = (
    "ghp_" + "A" * 36,
    "sk-ant-api03-" + "a" * 30,
    "sk-proj-" + "b" * 30,
    "sk-svcacct-" + "c" * 30,
    "export AWS_SECRET_ACCESS_KEY=demo-pass-4821",
    "DB_PASSWORD=demo-pass-4821",
    '"DB_PASSWORD": "demo-pass-4821"',
    '"DB_PASSWORD": "{demo-pass-4821"',
    'TOKEN="$NAME-suffix"',
    "-----BEGIN OPENSSH PRIVATE KEY-----",
    "postgres://admin:demo-pass-4821@db.example.com/app",
    "use redis://:demo-pass-4821@cache:6379 for now",
    "HTTPS://bot:demo-pass-4821@example.com/repo.git",
)
SAFE = (
    "task-state", "ask-owner", "sk-x", "Bearer auth", "PASSWORD: must reset",
    "GITHUB_TOKEN=$GITHUB_TOKEN", "API_KEY=${API_KEY}", "API_KEY=<your-key>",
    '"API_KEY": "<your-key>"', "'TOKEN': '{{placeholder}}'", "export DB_PASSWORD=  ${DB_PASSWORD}",
    "https://bot@example.com/repo.git", "postgres://admin:$DB_PASSWORD@db/app", "postgres://admin:<password>@db/app",
    "see http://localhost:8080/a@b", "git@github.com:org/repo.git", "at 12:30 write to a@b.example",
    # The part before "@" is not in the authority of the URL: a query, a fragment, an IPv6 host.
    "http://localhost:8080?email=alice@example.com", "http://localhost:8080#alice@example.com",
    "https://example.com:8443?next=a:bcd@x", "http://[::1]:8080/a@b", "ssh://git@host.example:2222/repo.git",
)


class ThreadNotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "workspace"
        self.cwd = str(self.workspace)
        self.other = self.root / "worktree"
        self.state = self.root / "state"
        write(self.workspace / ".git" / "HEAD", "ref: refs/heads/main\n")
        write(self.workspace / ".git" / "refs" / "heads" / "main", HEAD + "\n")
        write(self.other / ".git", "gitdir: ../workspace/.git/worktrees/other\n")
        write(self.workspace / ".git" / "worktrees" / "other" / "HEAD", "ref: refs/heads/main\n")
        write(self.workspace / ".git" / "worktrees" / "other" / "commondir", "../..\n")

    def test_head(self):
        common = self.workspace / ".git"
        self.assertEqual(notes.read_head(self.workspace), HEAD)
        self.assertEqual(notes.read_head(self.other), HEAD)
        (common / "refs" / "heads" / "main").unlink()
        packed = common / "packed-refs"
        write(packed, f"# pack-refs with: peeled\n{NEXT_HEAD} refs/heads/main\n^{HEAD}\n")
        self.assertEqual(notes.read_head(self.other), NEXT_HEAD)
        write(packed, f"{NEXT_HEAD} refs/heads/main\nbroken packed refs\n")
        self.assertIsNone(notes.read_head(self.other))
        write(common / "worktrees" / "other" / "HEAD", HEAD + "\n")
        self.assertEqual(notes.read_head(self.other), HEAD)
        write(self.other / ".git", "gitdir: ../missing\n")
        self.assertIsNone(notes.read_head(self.other))

    def test_note_update_keeps_time_and_worktrees_separate(self):
        notes.set_value(self.state, self.cwd, "next_safe_task", "first", now=NOW)
        before = notes.load_notes(self.state, self.cwd, now=NOW)["next_safe_task"]
        notes.add_item(self.state, self.cwd, "blockers", "second", now=NOW + timedelta(seconds=1))
        notes.set_value(self.state, str(self.other), "next_safe_task", "other", now=NOW)
        main = notes.load_notes(self.state, self.cwd, now=NOW)
        self.assertEqual(before, {"value": "first", "at": NOW.isoformat(), "head": HEAD})
        self.assertEqual(main["next_safe_task"], before)
        self.assertEqual(main["blockers"][0]["value"], "second")
        self.assertEqual(notes.load_notes(self.state, str(self.other), now=NOW)["next_safe_task"]["value"], "other")

    def test_concurrent_adds_keep_every_item(self):
        def add(index):
            return notes.add_item(self.state, self.cwd, "findings", str(index), now=NOW)

        with ThreadPoolExecutor(max_workers=8) as workers:
            self.assertEqual(list(workers.map(add, range(8))), [self.workspace] * 8)
        findings = notes.load_notes(self.state, self.cwd, now=NOW)["findings"]
        self.assertEqual({item["value"] for item in findings}, set("01234567"))

    def test_limits_and_bad_files(self):
        for bad, reason in (("", "EMPTY_TEXT"), (" \n", "EMPTY_TEXT"), ("x" * 301, "TEXT_TOO_LONG")):
            with self.assertRaisesRegex(ValueError, reason):
                notes.set_value(self.state, self.cwd, "next_safe_task", bad)
        notes.set_value(self.state, self.cwd, "next_safe_task", "x" * 300, now=NOW)
        notes.set_value(self.state, self.cwd, "working_phase", "requirements", now=NOW)
        with self.assertRaisesRegex(ValueError, "INVALID_PHASE"):
            notes.set_value(self.state, self.cwd, "working_phase", "implementation", now=NOW)
        self.assertEqual(notes.load_notes(self.state, self.cwd, now=NOW)["next_safe_task"]["value"], "x" * 300)
        for key in ("blockers", "findings", "facts"):
            for index in range(9):
                notes.add_item(self.state, self.cwd, key, str(index), now=NOW)
            load = notes.load_facts if key == "facts" else notes.load_notes
            self.assertEqual([item["value"] for item in load(self.state, self.cwd, now=NOW)[key]], list("12345678"))
            notes.drop_item(self.state, self.cwd, key, 1, now=NOW)
            self.assertEqual(load(self.state, self.cwd, now=NOW)[key][0]["value"], "2")
        # A file whose lists were dropped to nothing reads as no notes at all (SHI-714).
        for key in ("blockers", "findings", "facts"):
            load = notes.load_facts if key == "facts" else notes.load_notes
            while load(self.state, self.cwd, now=NOW).get(key):
                notes.drop_item(self.state, self.cwd, key, 1, now=NOW)
        self.assertEqual(notes.load_facts(self.state, self.cwd, now=NOW), {})
        self.assertEqual(set(notes.load_notes(self.state, self.cwd, now=NOW)), {"next_safe_task", "working_phase"})
        path = notes.note_path(self.state, self.cwd)
        for invalid in (" " * (32 * 1024 + 1), "not JSON", '{"blockers": 1}'):
            write(path, invalid)
            self.assertIsNone(notes.load_notes(self.state, self.cwd, now=NOW))
            with self.assertRaisesRegex(ValueError, "UNREADABLE_RECORD"):
                notes.add_item(self.state, self.cwd, "blockers", "keep old file")
            self.assertEqual(path.read_text(), invalid)

    def test_patterns_and_read_cleanup(self):
        policy = json.loads((ADAPTERS / "codex" / "runtime" / "tool-policy.json").read_text())
        self.assertEqual(notes.SECRET_PATTERNS, policy["secret_command_patterns"])
        for value in SECRETS:
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "SECRET_TEXT"):
                    notes.clean_text(value, on_read=False)
                self.assertEqual(notes.clean_text(value, on_read=True), notes.WITHHELD)
        split = SECRETS[0][:6] + "\x00" + SECRETS[0][6:]
        with self.assertRaisesRegex(ValueError, "SECRET_TEXT"):
            notes.clean_text(split, on_read=False)
        self.assertEqual(notes.clean_text(split, on_read=True), notes.WITHHELD)
        # A lone surrogate cannot be written as UTF-8; a bidi control changes what a reader sees. Both are removed.
        for value, cleaned in (("a\ud800b", "ab"), ("ab\u202ec\u2066d\u2069", "abcd"), ("x\u200e\u200f\u061cy", "xy"),
                               ("a\u200db", "a\u200db")):
            with self.subTest(value=ascii(value)):
                self.assertEqual(notes.clean_text(value, on_read=False), cleaned)
                self.assertEqual(notes.clean_text(value, on_read=True), cleaned)
        for mark in ("\ud800", "\u202e"):
            split = SECRETS[0][:6] + mark + SECRETS[0][6:]
            with self.assertRaisesRegex(ValueError, "SECRET_TEXT"):
                notes.clean_text(split, on_read=False)
        notes.set_value(self.state, self.cwd, "next_safe_task", "go \udcff on", now=NOW)
        self.assertEqual(notes.load_notes(self.state, self.cwd, now=NOW)["next_safe_task"]["value"], "go  on")
        for code, text in notes.REASONS.items():
            self.assertEqual(notes.explain(code), f"{code}: {text}")
        self.assertEqual(notes.explain("OTHER"), "OTHER")
        for value in SAFE:
            with self.subTest(value=value):
                self.assertEqual(notes.clean_text(value, on_read=False), value)
                self.assertEqual(notes.clean_text(value, on_read=True), value)
        write(notes.note_path(self.state, self.cwd), json.dumps({
            "by": "owner",
            "working_phase": {"value": 42},
            "next_safe_task": {"value": SECRETS[0], "at": "garbled", "head": "invalid", "by": "owner"},
            "blockers": [{"value": "\r\n\u2028\u2029\x00" + "x" * 301, "at": (NOW + timedelta(minutes=6)).isoformat()}],
        }))
        cleaned = notes.load_notes(self.state, self.cwd, now=NOW)
        self.assertEqual(cleaned, {
            "next_safe_task": {"value": notes.WITHHELD, "at": None, "head": None},
            "blockers": [{"value": "x" * 300, "at": None, "head": None}],
        })
        write(notes.fact_path(self.state, self.cwd), json.dumps({"facts": [{"value": SECRETS[-2]}]}))
        self.assertEqual(notes.load_facts(self.state, self.cwd, now=NOW)["facts"][0]["value"], notes.WITHHELD)

    def test_reminders(self):
        command = self.root / "bin" / "task"
        write(command, "")
        command.chmod(0o755)

        def prompt(session, *, profile="governed", now=NOW, text="work", command_path=command):
            return notes.reminder_due(self.state, self.cwd, session, text, profile=profile, command_path=command_path, now=now)

        with patch.dict(os.environ, {"PATH": str(command.parent)}):
            self.assertIsNone(prompt("missing-note", text=" <task-notification>\n"))
            session_dir = self.state / "thread-state" / "sessions"
            self.assertFalse(session_dir.exists())
            self.assertEqual([prompt("missing-note") for _ in range(5)], [None] * 4 + ["task"])
            self.assertEqual([prompt("missing-note") for _ in range(10)], [None] * 9 + ["task"])

            notes.set_value(self.state, self.cwd, "next_safe_task", "old head", now=NOW)
            write(self.workspace / ".git" / "HEAD", NEXT_HEAD + "\n")
            self.assertEqual([prompt("head-changed") for _ in range(5)], [None] * 4 + ["task"])
            new_note_time = NOW + timedelta(minutes=1)
            for _ in range(3):
                self.assertIsNone(prompt("note-changed"))
            write(self.workspace / ".git" / "HEAD", HEAD + "\n")
            notes.set_value(self.state, self.cwd, "next_safe_task", "fresh note", now=new_note_time)
            write(self.workspace / ".git" / "HEAD", NEXT_HEAD + "\n")
            self.assertEqual([prompt("note-changed", now=new_note_time) for _ in range(5)], [None] * 4 + ["task"])

            notes.set_value(self.state, self.cwd, "next_safe_task", "age only", now=NOW)
            self.assertEqual([prompt("aged", now=NOW + timedelta(hours=25)) if index else prompt("aged")
                              for index in range(5)], [None] * 4 + ["task"])
            self.assertEqual([prompt("missing-command", now=NOW + timedelta(days=2),
                                     command_path=self.root / "missing" / "task") for _ in range(5)], [None] * 5)
        with patch.dict(os.environ, {"PATH": str(self.root)}):
            for profile, expected in (("governed", None), ("standard", str(command)), ("light", str(command))):
                self.assertEqual([prompt(profile, profile=profile, now=NOW + timedelta(days=2)) for _ in range(5)],
                                 [None] * 4 + [expected])
        state = json.loads((session_dir / (hashlib.sha256(b"missing-note").hexdigest() + ".json")).read_text())
        self.assertEqual(state["prompts"], 15)
        self.assertEqual(state["last_reminded_prompt"], 15)

    def test_both_clis(self):
        home = self.root / "home"
        codex = home / ".codex"
        claude = home / ".claude"
        env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude),
                   CLAUDE_PROJECT_DIR=self.cwd)
        for executable, state, mismatched_exit in (
            (ADAPTERS / "codex" / "bin" / "codex-task", codex, 0),
            (ADAPTERS / "claude_code" / "bin" / "dhf-task", claude / "dhf", 2),
        ):
            def cli(*args, cwd=self.workspace, terminal=False):
                command = [sys.executable, str(executable), *args]
                if terminal:
                    return run_at_terminal(command, cwd, env)
                return run(command, cwd=cwd, env=env)

            with self.subTest(executable=executable.name):
                for value in SECRETS:
                    code, out, err = cli("note", "add", "finding", value)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("SECRET_TEXT", err)
                    self.assertNotIn(value, err)
                self.assertEqual(cli("note", "set", "next", "x" * 301)[0], 2)
                self.assertEqual(cli("note", "set", "next", "main")[:2], (0, f"workspace={self.cwd}"))
                code, out, err = cli("note", "set", "next", "other", cwd=self.other)
                self.assertEqual(code, mismatched_exit, err)
                if code == 0:
                    self.assertEqual(out, f"workspace={self.other}")
                    self.assertEqual(notes.load_notes(state, str(self.other))["next_safe_task"]["value"], "other")
                else:
                    self.assertIn("CLAUDE_PROJECT_DIR", err)
                    self.assertEqual(notes.load_notes(state, str(self.other)), {})
                self.assertEqual(json.loads(cli("note", "show", "--json")[1])["next_safe_task"]["value"], "main")
                self.assertEqual(cli("note", "add", "blocker", "first")[0], 0)
                self.assertIn("blockers 1 first", cli("note", "show")[1])
                self.assertEqual(cli("note", "drop", "blocker", "1")[0], 0)
                self.assertEqual(cli("fact", "add", "owner fact")[0], 3)
                self.assertEqual(notes.load_facts(state, self.cwd), {})
                self.assertEqual(cli("fact", "add", "owner fact", terminal=True)[:2], (0, f"workspace={self.cwd}\n"))
                self.assertEqual(notes.load_facts(state, self.cwd)["facts"][0]["value"], "owner fact")
                self.assertIn("facts 1 owner fact", cli("note", "show")[1])
                self.assertEqual(json.loads(cli("note", "show", "--json")[1])["facts"][0]["value"], "owner fact")
                self.assertEqual(cli("fact", "drop", "1", terminal=True)[0], 0)
                self.assertEqual(notes.load_facts(state, self.cwd), {})
                audit_text = (state / "thread-state" / "audit.jsonl").read_text()
                records = [json.loads(line) for line in audit_text.splitlines()]
                self.assertEqual({record["event"] for record in records}, {"note_write"})
                owner_records = (state / "task-state" / "audit.jsonl").read_text().splitlines()
                self.assertEqual([json.loads(line)["event"] for line in owner_records], ["refused", "fact_write", "fact_write"])
                rejected = [record for record in records if record.get("reason") == "SECRET_TEXT"]
                self.assertEqual(len(rejected), len(SECRETS))
                for value, record in zip(SECRETS, rejected):
                    self.assertNotIn(value, audit_text)
                    self.assertEqual(record["length"], len(value))
                    self.assertNotIn("sha256", record)
                    self.assertIn("at", record)
                # A session that may write only the notes directory can still write a note.
                owner = state / "task-state"
                locked = [owner, *owner.rglob("*")]
                modes = {path: path.stat().st_mode for path in locked}
                try:
                    for path in locked:
                        path.chmod(0o555 if path.is_dir() else 0o444)
                    self.assertEqual(cli("note", "set", "next", "owner records read-only")[:2],
                                     (0, f"workspace={self.cwd}"))
                    self.assertIn("next_safe_task owner records read-only", cli("note", "show")[1])
                finally:
                    for path, mode in modes.items():
                        path.chmod(mode)

    def test_both_guards(self):
        home = self.root / "home"
        codex = home / ".codex"
        claude = home / ".claude"
        env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude),
                   CLAUDE_PROJECT_DIR=self.cwd)
        env.pop("CODEX_HARNESS_PHASE", None)
        _harness_guard_test_env(home)
        for script, name, root, tool in (
            (ADAPTERS / "codex" / "hooks" / "harness_guard.py", "codex-task", codex, "Bash"),
            (ADAPTERS / "claude_code" / "dhf_guard.py", "dhf-task", claude / "dhf", "Bash"),
        ):
            for profile in ("light", "governed"):
                state = root / "task-state"
                state_records.write_profile(state, self.cwd, profile, "TEST", "1h")
                state_records.write_declaration(state, self.cwd, "development", "TEST", "1h", None)
                path_reason = "governed_command_names_protected_path" if profile == "governed" else ""
                owner_reason = "owner_command_from_session"
                for command, expected in (
                    (f'{name} note add finding "the profile fact is ok"', ""),
                    (f'{name} note add finding "{root}/thread-state/record.json"', path_reason),
                    (f'{root}/bin/{name} note add finding "the profile fact is ok"', path_reason),
                    (f"{name} fact add text", owner_reason),
                    (f"{name} >note declare development", owner_reason),
                    (f"{name} note x; {name} fact add y", owner_reason),
                    (f'{name} note add finding "the profile is ok"', ""),
                    # The host can pass the command as an argv list: a shell with one script, or the command itself.
                    (["bash", "-lc", f'{name} note add finding "the profile fact is ok"'], ""),
                    (["/bin/zsh", "-c", f'{name} note set next "declare the phase with the owner"'], ""),
                    ([name, "note", "add", "finding", "the profile fact is ok; declare"], ""),
                    (["bash", "-lc", f"{name} fact add text"], owner_reason),
                    # Letter case of the command name: the note exception and the rule read the name the same way.
                    (f'{name.upper()} note add finding "the profile fact is ok"', ""),
                    ([name.upper(), "note", "add", "finding", "the profile fact is ok"], ""),
                    (f"{name.upper()} fact add text", owner_reason),
                    (["bash", "-lc", f"{name} note x; {name} fact add y"], owner_reason),
                    (["bash", "-lc", f"{name} note add finding x", f"{name} profile light"], owner_reason),
                    (["python3", "-c", f"{name} note profile"], owner_reason),
                    ([name, "profile", "light", "--reason", "note"], owner_reason),
                ):
                    with self.subTest(name=name, profile=profile, command=command):
                        payload = {"hook_event_name": "PreToolUse", "session_id": "probe", "cwd": self.cwd,
                                   "tool_name": tool, "tool_input": {"command": command}}
                        code, out, err = run_with_input([sys.executable, str(script)], json.dumps(payload), env=env)
                        self.assertEqual((code, err), (0, ""), err)
                        response = json.loads(out) if out else {}
                        reason = (response.get("reason") or
                                  response.get("hookSpecificOutput", {}).get("permissionDecisionReason", ""))
                        self.assertEqual(reason.removeprefix("[harness] ").split(" ", 1)[0], expected)
