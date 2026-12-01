from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, require, run, run_at_terminal, run_with_input, write

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
DHF_TASK = ADAPTER_DIR / "bin" / "dhf-task"
GUARD = ADAPTER_DIR / "dhf_guard.py"
SESSION = "11111111-2222-4333-8444-555555555555"
OTHER_SESSION = "99999999-2222-4333-8444-555555555555"

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import state_records
finally:
    sys.path.pop(0)


@unittest.skipUnless(os.name == "posix", "the owner's command needs a POSIX terminal")
class ClaudeCodeGrantTest(unittest.TestCase):
    """The example register: push_feature_branch and open_pull_request are in the group feature_delivery."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.claude_home = self.home / ".claude"
        self.claude_home.mkdir(parents=True)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        run(["git", "init", "-q", str(self.repo)], cwd=self.root)
        self.other = self.root / "other-repo"
        self.other.mkdir()
        run(["git", "init", "-q", str(self.other)], cwd=self.root)
        self.state = self.claude_home / "dhf" / "task-state"
        self.env = {key: value for key, value in os.environ.items() if key != "CLAUDE_CONFIG_DIR"}
        self.env["HOME"] = str(self.home)

    def owner(self, *args, script=DHF_TASK, cwd=None):
        return run_at_terminal([sys.executable, str(script), *args], cwd or self.repo, self.env)

    def agent(self, *args, script=DHF_TASK, cwd=None):
        return run_with_input([sys.executable, str(script), *args], "", cwd=cwd or self.repo, env=self.env)

    def grant(self, *args):
        code, out, err = self.owner("grant", "feature_delivery", "--reason", "T7-TEST", *args)
        self.assertEqual(code, 0, out + err)
        return out

    def check(self, action="push_feature_branch", *args, **options):
        code, out, _ = self.agent("grant-check", action, *args, **options)
        return code, out

    def audit(self, event=None):
        path = self.state / "audit.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        return [record for record in records if event is None or record.get("event") == event]

    def grant_file(self):
        return state_records.grants_path(self.state, str(self.repo))

    def test_no_grant(self):
        self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=NO_GRANT"))
        self.assertEqual(self.check("local_commit"), (0, "not required action=local_commit level=0"))
        code, out, err = self.agent("grant-check", "no_such_action")
        self.assertEqual(code, 2)
        self.assertIn("unknown action", err)
        refused = self.audit()
        self.assertEqual([(record["event"], record["action"], record["reason"]) for record in refused],
                         [("group_grant_refused", "push_feature_branch", "NO_GRANT")],
                         "a refused check of a known action is audited; level 0 and an unknown action are not")
        self.assertEqual((refused[0]["workspace"], refused[0]["target"], refused[0]["profile"]), (str(self.repo), str(self.repo), "light"))

    def test_grant_check_use_and_record(self):
        out = self.grant("--ttl", "10m")
        self.assertIn("granted group=feature_delivery", out)
        record = json.loads(self.grant_file().read_text(encoding="utf-8"))["grants"]["feature_delivery"]
        self.assertEqual((record["group"], record["targets"], record["once"], record["reason"]), ("feature_delivery", [str(self.repo)], False, "T7-TEST"))
        created = self.audit("grant")
        self.assertEqual(len(created), 1)
        self.assertEqual(record["audit_id"], created[0]["audit_id"], "the record names the audit record of the command that made it")
        expires = datetime.fromisoformat(record["expires_at"])
        self.assertTrue(500 < (expires - datetime.now(timezone.utc)).total_seconds() <= 600)

        for count in (1, 2):
            code, out = self.check()
            self.assertEqual(code, 0, out)
            self.assertIn("granted action=push_feature_branch group=feature_delivery", out)
            uses = self.audit("group_grant_use")
            self.assertEqual(len(uses), count, "each use writes one audit record")
        self.assertEqual((uses[-1]["action"], uses[-1]["grant_audit_id"], uses[-1]["workspace"], uses[-1]["target"]),
                         ("push_feature_branch", record["audit_id"], str(self.repo), str(self.repo)))
        self.assertEqual(self.check("open_pull_request")[0], 0)
        # What a group never covers.
        self.assertEqual(self.check("merge_to_main"), (3, "not granted action=merge_to_main reason=ACTION_NOT_GROUPABLE"))
        self.assertEqual(self.check("push_main_direct"), (3, "not granted action=push_main_direct reason=LEVEL_2_NEVER_GROUPED"))
        # Another workspace has no grant.
        self.assertEqual(self.check(cwd=self.other)[0], 3)
        # A subdirectory is the same workspace.
        (self.repo / "src").mkdir()
        self.assertEqual(self.check(cwd=self.repo / "src")[0], 0)

    def test_expired_and_revoked(self):
        self.grant("--ttl", "1s")
        self.assertEqual(self.check()[0], 0)
        time.sleep(1.2)
        self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=GRANT_EXPIRED"))
        last = self.audit()[-1]
        self.assertEqual((last["event"], last["reason"]), ("group_grant_refused", "GRANT_EXPIRED"))

        self.grant()
        self.assertEqual(self.check()[0], 0)
        code, out, err = self.owner("revoke-grant", "feature_delivery", "--reason", "T7-DONE")
        self.assertEqual(code, 0, out + err)
        self.assertIn("removed=feature_delivery", out)
        self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=NO_GRANT"))
        self.assertEqual(self.audit("revoke_grant")[-1]["removed"], ["feature_delivery"])
        # `all` removes every grant; with nothing to remove the command still records the decision.
        self.grant()
        self.assertEqual(self.owner("revoke-grant", "all", "--reason", "T7-DONE")[0], 0)
        self.assertEqual(self.check()[0], 3)
        code, out, _ = self.owner("revoke-grant", "all", "--reason", "T7-DONE")
        self.assertEqual((code, "removed=none" in out), (0, True))

    def test_once_is_spent_by_one_use(self):
        self.grant("--once")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("once=true", out)
        self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=NO_GRANT"))
        self.assertEqual(self.check("open_pull_request")[0], 3, "one use, not one use for each action")
        self.assertEqual(len(self.audit("group_grant_use")), 1)
        # A refused check does not spend it.
        self.grant("--once")
        self.assertEqual(self.check("merge_to_main")[0], 3)
        self.assertEqual(self.check("push_feature_branch", "--target", str(self.other))[0], 3)
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.check()[0], 3)

    def test_two_processes_use_one_single_use_grant(self):
        for _ in range(3):
            self.grant("--once")
            command = [sys.executable, str(DHF_TASK), "grant-check", "push_feature_branch"]
            processes = [subprocess.Popen(command, cwd=str(self.repo), env=self.env, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(8)]
            codes = sorted(process.wait(timeout=60) for process in processes)
            for process in processes:
                process.stdout.close()
                process.stderr.close()
            self.assertEqual(codes, [0] + [3] * 7, "exactly one use succeeds")
        self.assertEqual(len(self.audit("group_grant_use")), 3)

    def test_a_use_after_a_revocation_fails(self):
        """Checks run while the owner revokes: no use is recorded after the revocation."""
        self.grant()
        command = [sys.executable, str(DHF_TASK), "grant-check", "push_feature_branch"]
        processes = [subprocess.Popen(command, cwd=str(self.repo), env=self.env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
        record, reason = state_records.revoke_grant(self.state, str(self.repo), "feature_delivery", "T7-RACE")
        require(record is not None, reason)
        late = [subprocess.Popen(command, cwd=str(self.repo), env=self.env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
        for process in processes:
            self.assertIn(process.wait(timeout=60), (0, 3))
        self.assertEqual([process.wait(timeout=60) for process in late], [3] * 6, "started after the revocation returned")
        for process in processes + late:
            process.stdout.close()
            process.stderr.close()
        events = [record["event"] for record in self.audit()]
        position = events.index("revoke_grant")
        self.assertNotIn("group_grant_use", events[position + 1:], "the audit trail has no use after the revocation")

    def test_governed_profile_refuses_every_group_grant(self):
        self.grant()
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.owner("profile", "governed", "--reason", "T7-TEST")[0], 0)
        uses = len(self.audit("group_grant_use"))
        for action in ("push_feature_branch", "open_pull_request"):
            self.assertEqual(self.check(action), (3, f"not granted action={action} reason=GOVERNED_FORBIDS_GROUP_GRANT"))
        self.grant("--once")
        self.assertEqual(self.check()[0], 3)
        self.assertEqual(len(self.audit("group_grant_use")), uses)
        # A damaged profile record is governed.
        profile_record = next((self.state / "profiles").glob("*.json"))
        write(profile_record, "{ not json")
        self.assertEqual(self.check()[0], 3)
        profile_record.unlink()
        self.assertEqual(self.check()[0], 0, "light again: the single-use grant was not spent by the refused checks")

    def test_damaged_records(self):
        self.grant()
        good = self.grant_file().read_text(encoding="utf-8")
        record = json.loads(good)

        def with_change(change):
            data = json.loads(good)
            change(data["grants"]["feature_delivery"])
            return json.dumps(data)

        damaged = ["{ not json", "[]", json.dumps({"grants": []}), json.dumps({"grants": {"feature_delivery": "yes"}}),
                   with_change(lambda r: r.pop("expires_at")), with_change(lambda r: r.update(expires_at="tomorrow")),
                   with_change(lambda r: r.update(expires_at="2999-01-01T00:00:00")), with_change(lambda r: r.update(targets=[])),
                   with_change(lambda r: r.update(targets="everything")), with_change(lambda r: r.update(once="no")),
                   with_change(lambda r: r.pop("audit_id")), with_change(lambda r: r.update(session_id=5)),
                   with_change(lambda r: r.pop("session_id")), with_change(lambda r: r.pop("workspace")), with_change(lambda r: r.pop("once")),
                   with_change(lambda r: r.pop("targets")), with_change(lambda r: r.update(workspace=None)),
                   with_change(lambda r: r.pop("group")), with_change(lambda r: r.update(group="another_group")), with_change(lambda r: r.update(group=None)),
                   with_change(lambda r: r.update(workspace=str(self.other)))]
        for text in damaged:
            write(self.grant_file(), text)
            code, out = self.check()
            self.assertEqual((code, out), (3, "not granted action=push_feature_branch reason=GRANT_INVALID"), text)
        self.assertEqual(self.audit("group_grant_use"), [])
        # A damaged single-use grant is not spent and not audited as used.
        for change in (lambda r: r.pop("group"), lambda r: r.pop("session_id"), lambda r: r.pop("audit_id")):
            data = json.loads(good)
            data["grants"]["feature_delivery"]["once"] = True
            change(data["grants"]["feature_delivery"])
            write(self.grant_file(), json.dumps(data))
            kept = self.grant_file().read_bytes()
            self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=GRANT_INVALID"))
            self.assertEqual(self.grant_file().read_bytes(), kept)
        self.assertEqual(self.audit("group_grant_use"), [])
        # A record copied to another workspace's file does not grant there.
        other_file = state_records.grants_path(self.state, str(self.other))
        write(other_file, json.dumps(record))
        self.assertEqual(self.check(cwd=self.other)[0], 3)
        # A damaged grant of one group does not stop a good grant of another group that covers the action.
        data = json.loads(good)
        data["grants"]["a_damaged_group"] = {"group": "a_damaged_group"}
        write(self.grant_file(), json.dumps(data))
        registry = json.loads((ADAPTER_DIR / "runtime" / "action-registry.json").read_text(encoding="utf-8"))
        registry["groups"]["a_damaged_group"] = {"actions": ["push_feature_branch"]}
        used, reason = state_records.use_grant(self.state, str(self.repo), registry, "push_feature_branch", None, None, "light")
        self.assertEqual((reason, used["group"]), ("GRANTED", "feature_delivery"))
        # The owner's new grant replaces a damaged file.
        write(self.grant_file(), "{ not json")
        self.grant()
        self.assertEqual(self.check()[0], 0)

    def test_target_and_session(self):
        (self.repo / "docs").mkdir()
        self.grant("--target", str(self.repo / "docs"), "--target", "origin/feature-x", "--session-id", SESSION)
        refused = (
            ((), "SESSION_NOT_COVERED"),
            (("--session-id", OTHER_SESSION), "SESSION_NOT_COVERED"),
            (("--session-id", SESSION), "TARGET_NOT_COVERED"),  # the default target is the workspace: wider than the grant
            (("--session-id", SESSION, "--target", str(self.repo / "src" / "a.py")), "TARGET_NOT_COVERED"),
            (("--session-id", SESSION, "--target", str(self.repo / "docs" / ".." / "src")), "TARGET_NOT_COVERED"),
            (("--session-id", SESSION, "--target", "origin/main"), "TARGET_NOT_COVERED"),
            (("--session-id", SESSION, "--target", "origin/feature-x/../main"), "TARGET_NOT_COVERED"),
        )
        for args, reason in refused:
            self.assertEqual(self.check("push_feature_branch", *args), (3, f"not granted action=push_feature_branch reason={reason}"), args)
        os.symlink(self.other, self.repo / "docs" / "link-out")
        self.assertEqual(self.check("push_feature_branch", "--session-id", SESSION, "--target", str(self.repo / "docs" / "link-out" / "a"))[0], 3)
        self.assertEqual(self.audit("group_grant_use"), [])
        for target in (str(self.repo / "docs"), str(self.repo / "docs" / "guide" / "a.md"), "origin/feature-x"):
            self.assertEqual(self.check("push_feature_branch", "--session-id", SESSION, "--target", target)[0], 0, target)
        use = self.audit("group_grant_use")[-1]
        self.assertEqual((use["target"], use["session_id"]), ("origin/feature-x", SESSION))
        # A grant with no target covers the workspace and what is inside it, and no other place.
        self.grant()
        self.assertEqual(self.check("push_feature_branch", "--target", str(self.repo / "src" / "a.py"))[0], 0)
        self.assertEqual(self.check("push_feature_branch", "--target", str(self.other / "a.py"))[0], 3)
        self.assertEqual(self.check("push_feature_branch", "--target", "origin/main")[0], 3)

    def test_grant_and_revoke_grant_need_a_terminal(self):
        for args in (("grant", "feature_delivery", "--reason", "T7-TEST"), ("grant", "feature_delivery", "--reason", "T7-TEST", "--once"),
                     ("revoke-grant", "all", "--reason", "T7-TEST")):
            code, out, err = self.agent(*args)
            self.assertEqual(code, 3, args)
            self.assertIn("terminal", err)
        self.assertFalse(self.grant_file().exists())
        self.assertEqual([(record["event"], record["reason"]) for record in self.audit()], [("refused", "NO_TERMINAL")] * 3)
        self.assertEqual(self.check()[0], 3)
        # Bad input at a terminal: nothing is written.
        for args in (("grant", "Feature-Delivery!", "--reason", "T7-TEST"), ("grant", "feature_delivery", "--reason", "has space"),
                     ("grant", "feature_delivery", "--reason", "T7-TEST", "--ttl", "9d"), ("grant", "feature_delivery", "--reason", "T7-TEST", "--session-id", "abc"),
                     ("grant", "feature_delivery", "--reason", "T7-TEST", "--target", ""), ("revoke-grant", "feature_delivery", "--reason", "")):
            code, out, err = self.owner(*args)
            self.assertEqual(code, 2, args)
        self.assertFalse(self.grant_file().exists())
        # A group that the register does not have: written, with a note, and it covers nothing.
        code, out, err = self.owner("grant", "no_such_group", "--reason", "T7-TEST")
        self.assertEqual(code, 0)
        self.assertIn("the action register has no group 'no_such_group'", err)
        self.assertEqual(self.check(), (3, "not granted action=push_feature_branch reason=GROUP_DOES_NOT_COVER_ACTION"))

    def test_an_evidence_record_is_not_a_grant(self):
        self.grant()
        valid = json.loads(self.grant_file().read_text(encoding="utf-8"))
        self.assertEqual(self.owner("revoke-grant", "all", "--reason", "T7-TEST")[0], 0)
        before = self.check()
        self.assertEqual(before[0], 3)
        evidence = self.claude_home / "dhf" / "evidence"
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        lines = [json.dumps({"event": "grant", **valid["grants"]["feature_delivery"]}),
                 json.dumps({"event_type": "tool_call", "group_grant": "feature_delivery", "granted": True, "cwd": str(self.repo)})]
        write(evidence / f"{today}.jsonl", "\n".join(lines) + "\n")
        write(evidence / self.grant_file().name, json.dumps(valid))
        write(evidence / "grants" / self.grant_file().name, json.dumps(valid))
        write(self.claude_home / "dhf" / "guard-receipt.json", json.dumps({"grants": valid["grants"]}))
        self.assertEqual(self.check(), before, "records are not grants")
        # The audit trail is not a grant either: it still holds the `grant` record of the revoked grant.
        self.assertEqual(len(self.audit("grant")), 1)
        self.assertEqual(self.audit("group_grant_use"), [])

    def test_guard_protects_the_grant_records_and_the_register(self):
        self.grant()
        targets = (self.grant_file(), self.state / "grants" / "new.json", self.state / "grants" / ".lock",
                   self.claude_home / "dhf" / "runtime" / "action-registry.json")
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.repo))
        for target in targets:
            for tool, tool_input in (("Write", {"file_path": str(target), "content": "{}"}),
                                     ("Edit", {"file_path": str(target), "old_string": "false", "new_string": "true"})):
                payload = {"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(self.repo), "tool_name": tool, "tool_input": tool_input}
                code, out, err = run_with_input([sys.executable, str(GUARD)], json.dumps(payload), env=env)
                self.assertEqual((code, err), (0, ""))
                require(out, f"{tool} {target} was not blocked")
                self.assertIn("active_control_plane_mutation", json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_installed_command_and_the_owners_register(self):
        code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home), "--write"])
        require(code == 0 and "ACTION_REGISTRY:current" in out, f"user installer --write failed: {out} {err}")
        installed = self.claude_home / "dhf" / "bin" / "dhf-task"
        register_path = self.claude_home / "dhf" / "runtime" / "action-registry.json"
        self.assertEqual(self.agent("grant-check", "push_feature_branch", script=installed)[0], 3)
        # The owner edits the register. The installer keeps that file.
        register = json.loads(register_path.read_text(encoding="utf-8"))
        register["groups"]["docs"] = {"actions": ["publish_docs"]}
        register["actions"].append({"id": "publish_docs", "level": 1, "groupable": True})
        clear_immutable(self.claude_home)  # the owner removes the flag before an edit
        write(register_path, json.dumps(register))
        code, out, err = install_claude_code(["--user", "--claude-home", str(self.claude_home), "--write"])
        require(code == 0 and "ACTION_REGISTRY:owner_edited" in out, f"the installer must keep the owner's register: {out} {err}")
        self.assertIn("publish_docs", register_path.read_text(encoding="utf-8"))
        self.assertEqual(self.owner("grant", "docs", "--reason", "T7-TEST", script=installed)[0:1], (0,))
        self.assertEqual(self.agent("grant-check", "publish_docs", script=installed)[0], 0)
        self.assertEqual(self.agent("grant-check", "push_feature_branch", script=installed)[0], 3)
        # A register that cannot be read: bad input, not a grant.
        clear_immutable(self.claude_home)
        write(register_path, "{ not json")
        code, out, err = self.agent("grant-check", "publish_docs", script=installed)
        self.assertEqual(code, 2)
        self.assertIn("cannot read the action register", err)

    def test_the_two_example_registers_have_the_same_format(self):
        ours = json.loads((ADAPTER_DIR / "runtime" / "action-registry.json").read_text(encoding="utf-8"))
        theirs = json.loads((ROOT / "dhf" / "adapters" / "codex" / "runtime" / "action-registry.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(ours), sorted(theirs))
        self.assertEqual((ours["groups"], ours["actions"], ours["levels"]), (theirs["groups"], theirs["actions"], theirs["levels"]))
        self.assertEqual(sorted(ours["group_grant"]), sorted(theirs["group_grant"]))


if __name__ == "__main__":
    unittest.main()
