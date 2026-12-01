from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, SCRIPTS, clear_immutable, install_claude_code, load_script, require, run, write

ADAPTER_DIR = ROOT / "dhf" / "adapters" / "claude_code"
TARGETS = json.loads((ADAPTER_DIR / "install-targets.json").read_text(encoding="utf-8"))
installer = load_script("install_claude_code_guard")
transaction = installer.transaction
DIGEST = installer.local_digest()
REPOSITORY_COUNT = len(TARGETS["repository"]["targets"]) + 1  # and the settings file
USER_COUNT = len(TARGETS["user"]["targets"])
REAL_WRITE = transaction.write_file


def tree(root: Path) -> dict:
    """Every file and directory under `root`: path -> (sha256, mode), or "dir"."""
    found = {}
    for directory, names, files in os.walk(str(root)):
        for name in names:
            path = os.path.join(directory, name)
            found[path] = ("link", os.readlink(path)) if os.path.islink(path) else "dir"
        for name in files:
            path = Path(directory) / name
            if path.is_symlink():
                found[str(path)] = ("link", os.readlink(path))
            else:
                found[str(path)] = (hashlib.sha256(path.read_bytes()).hexdigest(), stat.S_IMODE(path.stat().st_mode))
    return found


class ClaudeCodeInstallTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.root = Path(self._tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.claude_home = self.root / "home" / ".claude"
        self.claude_home.mkdir(parents=True)
        self.records = self.claude_home / "dhf" / "install-records"
        self.hooks = self.repo / ".claude" / "hooks"
        self.settings = self.repo / ".claude" / "settings.json"
        self.args = ["--repo", str(self.repo), "--user", "--claude-home", str(self.claude_home)]
        self.addCleanup(setattr, transaction, "write_file", REAL_WRITE)

    def release(self, *extra, digest=DIGEST):
        """Run the installer in this process, so a test can make one write fail."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = installer.main([*self.args, "--write", "--digest", digest, *extra])
        return code, out.getvalue(), err.getvalue()

    def record_files(self):
        return sorted(self.records.glob("*.json")) if self.records.exists() else []

    def last_record(self):
        # Two releases can have the same second in the file name: the record holds the exact time.
        records = [json.loads(path.read_text(encoding="utf-8")) for path in self.record_files()]
        return max(records, key=lambda record: record["started_at"])

    def outside_the_records(self):
        return {path: value for path, value in tree(self.root).items() if not path.startswith(str(self.records))}

    def fail_write(self, call_number):
        """Make the write of the target number `call_number` of this release fail."""
        calls = []

        def write_file(path, data, mode):
            calls.append(path)
            if len(calls) == call_number:
                raise OSError(f"injected failure at target {call_number}")
            REAL_WRITE(path, data, mode)

        transaction.write_file = write_file
        return calls

    def existing_installation(self):
        """A repository and a home that hold older files, a foreign hook, and files of other tools."""
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo other"}]}
        write(self.settings, json.dumps({"permissions": {"allow": ["mcp__linear"]}, "hooks": {"PreToolUse": [foreign], "Stop": []}}))
        self.settings.chmod(0o600)
        write(self.hooks / "dhf_guard.py", "# an older guard\n")
        (self.hooks / "dhf_guard.py").chmod(0o700)
        write(self.hooks / "other_tool.py", "# not ours\n")
        write(self.repo / "README.md", "# repo\n")
        write(self.claude_home / "settings.json", json.dumps({"model": "x"}))
        write(self.claude_home / "dhf" / "bin" / "dhf-task", "#!/bin/sh\n# an older command\n")
        (self.claude_home / "dhf" / "bin" / "dhf-task").chmod(0o711)
        write(self.claude_home / "dhf" / "task-state" / "audit.jsonl", "{}\n")
        return foreign

    def test_release_read_back_record_and_repeat(self):
        foreign = self.existing_installation()
        before = tree(self.root)
        code, out, err = install_claude_code(self.args)
        self.assertEqual(code, 1)
        self.assertIn("GUARD:stale", out)
        self.assertIn("DHF_TASK:stale", out)
        self.assertIn("OBSERVER:missing", out)
        self.assertEqual(tree(self.root), before, "a report changes nothing")

        code, out, err = self.release()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("claude code guard installed and current", out)
        self.assertIn("claude code user files installed and current", out)
        # Each target holds the source, with the mode of the list.
        for group, base in (("repository", self.repo / TARGETS["repository"]["root"]), ("user", self.claude_home / TARGETS["user"]["root"])):
            for entry in TARGETS[group]["targets"]:
                target = base / entry["target"]
                self.assertEqual(target.read_bytes(), (ROOT / entry["source"]).read_bytes(), entry["target"])
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), entry["mode"], entry["target"])
        settings = json.loads(self.settings.read_text(encoding="utf-8"))
        fragment = json.loads((ADAPTER_DIR / "settings.fragment.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(settings["permissions"], {"allow": ["mcp__linear"]})
        self.assertEqual(settings["hooks"]["PreToolUse"], [foreign, *fragment["PreToolUse"]])
        self.assertEqual(settings["hooks"]["Stop"], [])
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o600, "the mode of the settings file stays")

        # The release record.
        self.assertEqual(len(self.record_files()), 1)
        record = self.last_record()
        self.assertEqual((record["outcome"], record["source_digest"], record["error"], record["unrestored"]), ("committed", DIGEST, "", []))
        self.assertRegex(record["transaction_id"], r"^[0-9a-f]{32}$")
        self.assertIn(record["transaction_id"], self.record_files()[0].name)
        self.assertEqual(len(record["targets"]), REPOSITORY_COUNT + USER_COUNT)
        for entry in record["targets"]:
            self.assertEqual(entry["action"], "written")
            self.assertEqual(entry["before_sha256"], before.get(entry["path"], (None,))[0], entry["path"])
            self.assertEqual(entry["after_sha256"], hashlib.sha256(Path(entry["path"]).read_bytes()).hexdigest(), entry["path"])
        self.assertFalse(list(self.records.glob("*.backup")), "the backup of a release that succeeded is removed")

        # Only the targets and the record directory changed.
        after = tree(self.root)
        targets = {entry["path"] for entry in record["targets"]}
        changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path) and after.get(path) != "dir"}
        self.assertEqual({path for path in changed if not path.startswith(str(self.records))}, targets)
        for path in (self.hooks / "other_tool.py", self.repo / "README.md", self.claude_home / "settings.json", self.claude_home / "dhf" / "task-state" / "audit.jsonl"):
            self.assertEqual(after[str(path)], before[str(path)], path)

        # A second release changes nothing and writes no record.
        code, out, err = self.release()
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("RECORD:", out)
        self.assertEqual(tree(self.root), after)
        self.assertEqual(install_claude_code([*self.args, "--check"])[0], 0)

    def test_the_digest_must_be_the_approved_one(self):
        self.existing_installation()
        before = tree(self.root)
        code, out, err = install_claude_code([*self.args])  # no --write: a report
        self.assertEqual(code, 1)
        code, out, err = run([sys.executable, str(SCRIPTS / "install_claude_code_guard.py"), *self.args, "--write"], cwd=ROOT)
        self.assertEqual(code, 2)
        self.assertIn("--write needs --digest", err)
        for wrong in ("0" * 64, DIGEST[:-1] + ("0" if DIGEST[-1] != "0" else "1"), "abc", DIGEST + "0"):
            code, out, err = self.release(digest=wrong)
            self.assertEqual(code, 2, wrong)
            self.assertIn("do not have the approved digest; nothing was written", err)
            self.assertNotIn(DIGEST, out + err, "the installer does not print the value that it would accept")
        self.assertEqual(tree(self.root), before, "no file changed, and no record directory was made")

        # The value comes from the manifest of a release, and a changed source file gives another value.
        paths = installer.digest_paths(TARGETS)
        for path in ("dhf/adapters/claude_code/install-targets.json", "scripts/install_claude_code_guard.py", "dhf/core/install_transaction.py",
                     "dhf/adapters/claude_code/dhf_guard.py", "dhf/adapters/claude_code/bin/dhf-task", "dhf/adapters/claude_code/settings.fragment.json"):
            self.assertIn(path, paths)
        manifest = "".join(f"{hashlib.sha256((ROOT / path).read_bytes()).hexdigest()}  {path}\n" for path in paths)
        manifest += f"{'1' * 64}  some/other/file.txt\n"
        manifest_path = self.root / "dhf-test.sha256"
        write(manifest_path, manifest)
        code, out, err = run([sys.executable, str(SCRIPTS / "install_claude_code_guard.py"), "--digest-from-manifest", str(manifest_path)], cwd=ROOT)
        self.assertEqual((code, out), (0, DIGEST))
        changed = manifest.replace(manifest[:64], "f" * 64, 1)
        self.assertNotEqual(transaction.manifest_digest(changed, paths), DIGEST)
        write(manifest_path, "".join(manifest.splitlines(keepends=True)[1:]))
        code, out, err = run([sys.executable, str(SCRIPTS / "install_claude_code_guard.py"), "--digest-from-manifest", str(manifest_path)], cwd=ROOT)
        self.assertEqual(code, 2)
        self.assertIn("the manifest does not name", err)
        # The digest of a tree follows its files.
        copy = self.root / "copy"
        write(copy / "a.txt", "a")
        write(copy / "b.txt", "b")
        first = transaction.sources_digest(copy, ["a.txt", "b.txt"])
        self.assertEqual(first, transaction.sources_digest(copy, ["b.txt", "a.txt", "a.txt"]))
        write(copy / "b.txt", "B")
        self.assertNotEqual(first, transaction.sources_digest(copy, ["a.txt", "b.txt"]))

    def test_a_failure_at_the_second_target_restores_every_target(self):
        for prepared in (True, False):
            if prepared:
                self.existing_installation()
            before = self.outside_the_records()
            calls = self.fail_write(2)
            code, out, err = self.release()
            self.assertEqual(code, 4, err)
            self.assertIn("injected failure at target 2", err)
            self.assertIn("every target was restored", err)
            self.assertEqual(len(calls), 2)
            self.assertEqual(self.outside_the_records(), before, "content, mode, and directories are as before the release")
            record = self.last_record()
            self.assertEqual((record["outcome"], record["unrestored"]), ("restored", []))
            for entry in record["targets"]:
                self.assertEqual(entry["after_sha256"], entry["before_sha256"], entry["path"])
            self.assertFalse(list(self.records.glob("*.backup")))
            transaction.write_file = REAL_WRITE
        # The same release then succeeds.
        self.assertEqual(self.release()[0], 0)

    def test_a_failure_at_the_last_target_and_a_wrong_read_back(self):
        self.existing_installation()
        before = self.outside_the_records()
        real = REAL_WRITE

        # The last target of the release fails: every earlier target is restored.
        count = []

        def fail_last(path, data, mode):
            count.append(path)
            if len(count) == REPOSITORY_COUNT + USER_COUNT:
                raise OSError("injected failure at the last target")
            real(path, data, mode)

        transaction.write_file = fail_last
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertEqual(self.outside_the_records(), before)

        # A write that puts other content: the read-back finds it, and every target is restored.
        def wrong_content(path, data, mode):
            real(path, data + b"\n# changed on the way\n" if path.name == "dhf_observer.py" else data, mode)

        transaction.write_file = wrong_content
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertIn("the content read back is not the content written", err)
        self.assertEqual(self.outside_the_records(), before)

        # A write that puts another mode.
        def wrong_mode(path, data, mode):
            real(path, data, 0o600 if path.name == "dhf_bearing.py" else mode)

        transaction.write_file = wrong_mode
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertIn("the mode read back is not the mode written", err)
        self.assertEqual(self.outside_the_records(), before)

        # A settings file that loses the entry of another tool on the way.
        def drop_foreign(path, data, mode):
            if path.name == "settings.json":
                settings = json.loads(data)
                settings["hooks"]["PreToolUse"] = settings["hooks"]["PreToolUse"][1:]
                data = json.dumps(settings).encode("utf-8")
            real(path, data, mode)

        transaction.write_file = drop_foreign
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertIn("an entry of another tool changed", err)
        self.assertEqual(self.outside_the_records(), before)
        self.assertEqual([json.loads(path.read_text(encoding="utf-8"))["outcome"] for path in self.record_files()], ["restored"] * 4)

    def test_a_restore_that_fails_is_reported(self):
        self.existing_installation()
        guard = self.hooks / "dhf_guard.py"
        old = guard.read_bytes()
        real = REAL_WRITE
        count = []

        def fail_and_block(path, data, mode):
            count.append(path)
            if len(count) == 3:
                # The first target cannot be written again: a directory is in its place.
                guard.unlink()
                guard.mkdir()
                (guard / "in-the-way").write_text("x", encoding="utf-8")
                raise OSError("injected failure at target 3")
            real(path, data, mode)

        transaction.write_file = fail_and_block
        code, out, err = self.release()
        self.assertEqual(code, 5, err)
        self.assertIn(f"NOT_RESTORED:{guard}", err)
        self.assertIn("restore these targets by hand from the backup", err)
        record = self.last_record()
        self.assertEqual(record["outcome"], "restore_failed")
        self.assertEqual(len(record["unrestored"]), 1)
        self.assertTrue(record["unrestored"][0].startswith(str(guard)))
        backup = Path(record["backup"])
        self.assertEqual((backup / "000").read_bytes(), old, "the backup stays: the owner restores from it")
        # The other target that was written is restored.
        self.assertFalse((self.hooks / "dhf_observer.py").exists())

    def test_a_release_that_cannot_be_recorded_is_restored(self):
        self.existing_installation()
        before = self.outside_the_records()
        real = transaction._write_record
        self.addCleanup(setattr, transaction, "_write_record", real)
        calls = []

        def no_space(path, record):
            calls.append(record["outcome"])
            if len(calls) == 1:
                raise OSError("injected: no space left on device")
            real(path, record)

        transaction._write_record = no_space
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertIn("no space left on device", err)
        self.assertEqual(self.outside_the_records(), before, "an installation with no record does not stay")
        self.assertEqual(calls, ["committed", "restored"])
        self.assertEqual(self.last_record()["outcome"], "restored")
        self.assertFalse(list(self.records.glob("*.backup")))

        # The record cannot be written at all: every target is restored, and the backup stays.
        transaction._write_record = lambda path, record: (_ for _ in ()).throw(OSError("injected: read-only file system"))
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertIn("no record could be written; the backup stays", err)
        self.assertEqual(self.outside_the_records(), before)
        backups = list(self.records.glob("*.backup"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "000").read_bytes(), b"# an older guard\n")
        self.assertEqual(len(self.record_files()), 1, "no second record")

    def test_a_target_that_is_a_link_or_a_directory_is_refused(self):
        self.existing_installation()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        guard = self.hooks / "dhf_guard.py"
        observer = self.hooks / "dhf_observer.py"
        cases = {
            "a dangling link": lambda: os.symlink(elsewhere / "not-there.py", observer),
            "a link to a file": lambda: (write(elsewhere / "real.py", "# real\n"), os.symlink(elsewhere / "real.py", observer)),
            "a directory": lambda: observer.mkdir(),
            "a link in the place of a file that was there": lambda: (guard.unlink(), os.symlink(elsewhere / "guard.py", guard)),
            "a hook directory that is a link": lambda: (os.rename(self.hooks, elsewhere / "hooks-moved"), os.symlink(elsewhere / "hooks-moved", self.hooks)),
            "a dhf directory of the home that is a link": lambda: (os.rename(self.claude_home / "dhf", elsewhere / "dhf-moved"), os.symlink(elsewhere / "dhf-moved", self.claude_home / "dhf")),
        }
        for name, prepare in cases.items():
            prepare()
            before = tree(self.root)
            for extra in ((), ("--write",)):
                code, out, err = install_claude_code([*self.args, *extra])
                self.assertEqual(code, 2, f"{name}: {out} {err}")
                self.assertIn("UNSAFE:", err)
                self.assertIn("nothing was written", err)
            self.assertEqual(tree(self.root), before, f"{name}: nothing changed, also not at the destination of a link")
            # Put the fixture back.
            for link, moved in ((self.hooks, elsewhere / "hooks-moved"), (self.claude_home / "dhf", elsewhere / "dhf-moved")):
                if link.is_symlink():
                    link.unlink()
                    os.rename(moved, link)
            for path in (observer, guard):
                if path.is_symlink():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            (elsewhere / "real.py").unlink() if (elsewhere / "real.py").exists() else None
            write(guard, "# an older guard\n")
        self.assertEqual(self.record_files(), [])
        # The configuration directory itself can be a link.
        os.symlink(self.claude_home, self.root / "home-link")
        code, out, err = install_claude_code(["--user", "--claude-home", self.root / "home-link"])
        self.assertEqual(code, 1, err)
        # The core refuses too, when a caller did not look first.
        os.symlink(elsewhere / "not-there.py", observer)
        plan = installer.build_plan(TARGETS, self.repo, None)
        result = transaction.run(plan, record_dir=self.records, approved_digest=DIGEST, source_digest=DIGEST)
        self.assertEqual(result["outcome"], "unsafe_target")
        self.assertIn("is a symbolic link", result["error"])
        self.assertFalse((elsewhere / "not-there.py").exists())

    @unittest.skipUnless(os.name == "posix", "the lock needs fcntl")
    def test_one_release_at_a_time(self):
        import fcntl

        self.existing_installation()
        self.records.mkdir(parents=True)
        before = self.outside_the_records()
        with (self.records / ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            code, out, err = install_claude_code([*self.args, "--write"])
            self.assertEqual(code, 3)
            self.assertIn("another release runs; nothing was written", err)
            self.assertEqual(self.outside_the_records(), before)
            self.assertEqual(self.record_files(), [])
        code, out, err = install_claude_code([*self.args, "--write"])
        self.assertEqual(code, 0, err)

    def test_groups_and_the_owners_file(self):
        # Only the repository group: nothing under dhf/ of the home but the record directory.
        code, out, err = install_claude_code(["--repo", self.repo, "--claude-home", self.claude_home, "--write"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("user files", out)
        self.assertEqual(sorted(path.name for path in (self.claude_home / "dhf").iterdir()), ["install-records"])
        self.assertEqual(len(self.last_record()["targets"]), REPOSITORY_COUNT)
        # Only the user group: the repository does not change.
        before = tree(self.repo)
        code, out, err = install_claude_code(["--user", "--claude-home", self.claude_home, "--write"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("claude code guard installed", out)
        self.assertEqual(tree(self.repo), before)
        # No group: bad input.
        code, out, err = run([sys.executable, str(SCRIPTS / "install_claude_code_guard.py"), "--claude-home", str(self.claude_home)], cwd=ROOT)
        self.assertEqual(code, 2)

        # The action register is the owner's after the first release.
        register = self.claude_home / "dhf" / "runtime" / "action-registry.json"
        clear_immutable(self.claude_home)
        write(register, json.dumps({"groups": {}, "actions": []}))
        mine = register.read_bytes()
        (self.claude_home / "dhf" / "bin" / "dhf-task").write_text("# changed\n", encoding="utf-8")
        code, out, err = install_claude_code(["--user", "--claude-home", self.claude_home])
        self.assertEqual(code, 1)
        self.assertIn("ACTION_REGISTRY:owner_edited", out)
        code, out, err = install_claude_code(["--user", "--claude-home", self.claude_home, "--write"])
        self.assertEqual(code, 0, err)
        self.assertEqual(register.read_bytes(), mine)
        actions = {Path(entry["path"]).name: entry["action"] for entry in self.last_record()["targets"]}
        self.assertEqual((actions["action-registry.json"], actions["dhf-task"], actions["dhf_registration.py"]), ("kept", "written", "unchanged"))

    def test_settings_verifier(self):
        fragment = json.loads((ADAPTER_DIR / "settings.fragment.json").read_text(encoding="utf-8"))
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo other"}]}
        before = {"model": "x", "hooks": {"PreToolUse": [foreign], "Stop": []}}
        verify = installer.settings_verifier(before, fragment)
        good = installer.merged_settings(before, fragment)
        path = self.root / "settings.json"

        def problem(settings):
            write(path, settings if isinstance(settings, str) else json.dumps(settings))
            return verify(path)

        self.assertEqual(problem(good), "")
        self.assertEqual(problem(json.dumps(good, indent=8)), "", "formatting is not compared")
        changed = json.loads(json.dumps(good))
        changed["hooks"]["PreToolUse"][-1]["matcher"] = "Bash|Write"
        self.assertIn("not those of the fragment", problem(changed))
        changed = json.loads(json.dumps(good))
        del changed["hooks"]["SessionStart"]
        self.assertIn("SessionStart", problem(changed))
        changed = json.loads(json.dumps(good))
        changed["hooks"]["PreToolUse"] = changed["hooks"]["PreToolUse"] + [fragment["hooks"]["PreToolUse"][0]]
        self.assertIn("PreToolUse", problem(changed), "a registration that is there twice")
        changed = json.loads(json.dumps(good))
        changed["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = "echo changed"
        self.assertEqual(problem(changed), "an entry of another tool changed")
        changed = json.loads(json.dumps(good))
        changed["model"] = "y"
        self.assertEqual(problem(changed), "an entry of another tool changed")
        self.assertIn("cannot read the settings back", problem("{ not json"))

    def test_immutable_flag_of_the_user_targets(self):
        code, out, err = self.release()
        self.assertEqual(code, 0, err)
        record = self.last_record()
        user_root = str(self.claude_home / "dhf")
        states = {entry["path"]: entry["immutable"] for entry in record["targets"]}
        task = self.claude_home / "dhf" / "bin" / "dhf-task"
        guard = self.hooks / "dhf_guard.py"
        self.assertEqual(states[str(guard)], "not_requested", "a flag on a repository file makes git checkout fail")
        if not transaction.immutable_supported():
            self.assertEqual({state for path, state in states.items() if path.startswith(user_root)}, {"not_supported_on_this_system"})
            return
        self.assertEqual({state for path, state in states.items() if path.startswith(user_root)}, {"set"})
        for entry in TARGETS["user"]["targets"]:
            self.assertTrue(transaction.is_immutable(self.claude_home / "dhf" / entry["target"]), entry["target"])
        self.assertFalse(transaction.is_immutable(guard))
        with self.assertRaises(OSError):
            task.write_text("# changed\n", encoding="utf-8")
        with self.assertRaises(OSError):
            task.unlink()

        # A file that changed and has the flag: the release takes the flag off, writes, and puts it on again.
        transaction.set_immutable(task, False)
        task.write_text("# an older command\n", encoding="utf-8")
        transaction.set_immutable(task, True)
        changed = task.read_bytes()
        self.fail_write(1)
        code, out, err = self.release()
        self.assertEqual(code, 4, err)
        self.assertEqual(task.read_bytes(), changed)
        self.assertTrue(transaction.is_immutable(task), "a restore puts the flag back as it was")
        transaction.write_file = REAL_WRITE
        code, out, err = self.release()
        self.assertEqual(code, 0, err)
        self.assertEqual(task.read_bytes(), (ADAPTER_DIR / "bin" / "dhf-task").read_bytes())
        self.assertTrue(transaction.is_immutable(task))
        # A flag that the owner took off comes back with the next release, with no other change.
        transaction.set_immutable(task, False)
        code, out, err = self.release()
        self.assertEqual(code, 0, err)
        self.assertTrue(transaction.is_immutable(task))
        self.assertEqual({entry["action"] for entry in self.last_record()["targets"]}, {"unchanged"})

    def test_the_target_list(self):
        sources = {entry["source"] for group in ("repository", "user") for entry in TARGETS[group]["targets"]}
        # Every file of the adapter is a source of the list, or the list itself.
        files = sorted(str(path.relative_to(ROOT)).replace(os.sep, "/") for path in ADAPTER_DIR.rglob("*")
                       if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
        self.assertEqual(sorted(sources | {"dhf/adapters/claude_code/install-targets.json"}), files,
                         "add a new file of the adapter to dhf/adapters/claude_code/install-targets.json, and a file that left the adapter must leave the list")
        for group in ("repository", "user"):
            names = [entry["target"] for entry in TARGETS[group]["targets"]]
            self.assertEqual(len(names), len(set(names)))
            for entry in TARGETS[group]["targets"]:
                self.assertTrue((ROOT / entry["source"]).is_file(), entry["source"])
                target = Path(entry["target"])
                self.assertFalse(target.is_absolute() or ".." in target.parts, entry["target"])
                self.assertIn(entry["mode"], (0o755, 0o644))
        self.assertEqual(sorted(set(sources) | {TARGETS["repository"]["fragment"]} | set(TARGETS["digest_extra"])), installer.digest_paths(TARGETS))
        # The two places that a release may write, and no other.
        self.assertEqual((TARGETS["repository"]["root"], TARGETS["repository"]["settings"], TARGETS["user"]["root"], TARGETS["record_dir"]),
                         (".claude/hooks", ".claude/settings.json", "dhf", "dhf/install-records"))
        # The transaction core names no host.
        core = (ROOT / "dhf" / "core" / "install_transaction.py").read_text(encoding="utf-8").lower()
        for word in ("claude", "codex", "dhf-task", "settings.json"):
            self.assertNotIn(word, core)


if __name__ == "__main__":
    unittest.main()
