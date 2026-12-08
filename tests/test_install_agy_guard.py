"""The installer of the agy adapter: one transaction, a shared hooks file, and an uninstall that the owner runs."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, load_script, run, write

installer = load_script("install_agy_guard")
transaction = installer.transaction
DIGEST = installer.local_digest()
REAL_WRITE = installer.atomic_write
OTTY = (b'{\n  "_otty" : {\n    "PreInvocation" : [\n      {\n        "command" : "\'\\/Applications\\/Otty.app\\/x\' processing",\n'
        b'        "type" : "command"\n      }\n    ]\n  }\n}')
LABELS = ["LAUNCHER", "GUARD", "OBSERVER", "EVIDENCE_RECORDS", "REGISTRATION_COPY", "SNAPSHOT", "HOOKS"]


class AgyInstallTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.root = Path(self._tmp.name).resolve()
        self.gemini = self.root / "home with space" / ".gemini"
        self.hooks = self.gemini / "config" / "hooks.json"
        self.dhf = self.gemini / "dhf"
        self.addCleanup(setattr, transaction, "write_file", REAL_WRITE)
        installer._EXPECTED.clear()
        installer._CONCURRENT.clear()

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = installer.main(["--gemini-home", str(self.gemini), *args])
        installer._EXPECTED.clear()
        return code, out.getvalue(), err.getvalue()

    def install(self, digest=DIGEST):
        return self.call("--write", "--digest", digest)

    def uninstall(self, digest=DIGEST):
        return self.call("--uninstall", "--write", "--digest", digest)

    def tree(self):
        found = {}
        for directory, _, names in os.walk(self.gemini):
            for name in names:
                path = Path(directory) / name
                found[str(path.relative_to(self.gemini))] = path.read_bytes()
        return found

    def outside_records(self):
        return {path: data for path, data in self.tree().items() if not path.startswith("dhf/install-records")}

    def group(self):
        return json.loads(self.hooks.read_bytes())["dhf"]

    def test_check_install_repeat_and_uninstall_keep_other_groups(self):
        write(self.hooks, OTTY.decode())
        code, out, _ = self.call()
        self.assertEqual(code, 1)
        self.assertEqual([line.split(":")[0] for line in out.splitlines()], LABELS)
        self.assertEqual(self.tree(), {"config/hooks.json": OTTY}, "--check changes nothing")
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        self.assertIn("agy guard installed and current", out)
        hooks = json.loads(self.hooks.read_bytes())
        self.assertEqual(hooks["_otty"], json.loads(OTTY)["_otty"])
        command = self.group()["PreToolUse"][0]["hooks"][0]["command"]
        launcher = self.dhf / "dhf_agy_launcher.py"
        self.assertEqual(shlex.split(command), ["/usr/bin/python3", "-I", "-B", str(launcher)], "the path with a space is quoted for the shell")
        self.assertEqual(self.group()["PreToolUse"][0]["hooks"][0]["timeout"], 30)
        self.assertEqual(json.loads((self.dhf / "registration.json").read_bytes()), self.group())
        self.assertEqual((self.dhf / "install-state" / "hooks.json.orig").read_bytes(), OTTY)
        if transaction.immutable_supported():
            for name in ("dhf_agy_launcher.py", "dhf_agy_guard.py", "dhf_agy_observer.py", "dhf_evidence_records.py", "registration.json"):
                self.assertTrue(transaction.is_immutable(self.dhf / name), name)
        records = len(list((self.dhf / "install-records").glob("*.json")))
        code, out, _ = self.install()
        self.assertEqual(code, 0)
        self.assertIn("SNAPSHOT:kept", out)
        self.assertEqual(len(list((self.dhf / "install-records").glob("*.json"))), records, "a repeat writes nothing")
        code, out, err = self.uninstall()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.hooks.read_bytes(), OTTY, "byte-identical after the uninstall")
        self.assertEqual(sorted(path for path in self.outside_records() if not path.startswith("dhf/install-state")), ["config/hooks.json"])
        code, out, _ = self.uninstall()
        self.assertEqual(code, 0)
        self.assertIn("agy guard not installed", out)
        code, _, err = self.install()
        self.assertEqual(code, 0, f"install again after an uninstall: {err}")
        self.assertEqual((self.dhf / "install-state" / "hooks.json.orig").read_bytes(), OTTY)

    def test_no_hooks_file_before(self):
        code, _, err = self.install()
        self.assertEqual(code, 0, err)
        self.assertEqual(list(json.loads(self.hooks.read_bytes())), ["dhf"])
        code, _, err = self.uninstall()
        self.assertEqual(code, 0, err)
        self.assertFalse(self.hooks.exists(), "there was no file before the install")

    def test_other_tool_changed_the_file_after_the_install(self):
        write(self.hooks, OTTY.decode())
        self.install()
        hooks = json.loads(self.hooks.read_bytes())
        hooks["_otty"]["Stop"] = [{"type": "command", "command": "idle"}]
        write(self.hooks, json.dumps(hooks))
        code, out, err = self.uninstall()
        self.assertEqual(code, 0, err)
        self.assertIn("other groups changed since the install", out)
        after = json.loads(self.hooks.read_bytes())
        self.assertNotIn("dhf", after)
        self.assertEqual(after["_otty"], hooks["_otty"], "the newer group of the other tool stays")

    def test_upgrade_keeps_the_first_snapshot(self):
        write(self.hooks, OTTY.decode())
        self.install()
        with open(self.dhf / "registration.json", "rb") as handle:
            registration = handle.read()
        # An older build of the adapter: a different registration copy and launcher are installed.
        clear_immutable(self.dhf)
        (self.dhf / "dhf_agy_launcher.py").write_text("# older\n", encoding="utf-8")
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        self.assertIn("LAUNCHER:current", out)
        self.assertEqual((self.dhf / "install-state" / "hooks.json.orig").read_bytes(), OTTY)
        self.assertEqual((self.dhf / "registration.json").read_bytes(), registration)
        self.uninstall()
        self.assertEqual(self.hooks.read_bytes(), OTTY)

    def test_refused_hooks_files(self):
        for content, reason in (("{not json", "not valid JSON"), ("[]", "not a JSON object")):
            write(self.hooks, content)
            code, _, err = self.install()
            self.assertEqual(code, 2)
            self.assertIn(reason, err)
            self.assertEqual(self.tree(), {"config/hooks.json": content.encode()})
        foreign = {"dhf": {"PreToolUse": [{"hooks": [{"type": "command", "command": "/opt/other/dhf.sh"}]}]}}
        write(self.hooks, json.dumps(foreign))
        code, _, err = self.install()
        self.assertEqual(code, 2)
        self.assertIn("did not write", err)
        self.assertEqual(json.loads(self.hooks.read_bytes()), foreign)

    def test_own_group_needs_record_and_snapshot(self):
        """A dhf group counts as this installer's only with an install record, the snapshot, and commands in the installed directory."""
        write(self.hooks, OTTY.decode())
        self.install()
        clear_immutable(self.dhf)
        group = self.group()
        group["PostToolUse"][0]["hooks"][0]["timeout"] = 9  # an older build: the group differs
        write(self.hooks, json.dumps({**json.loads(OTTY), "dhf": group}))
        code, _, err = self.install()
        self.assertEqual(code, 0, f"an older group of this installer is replaced: {err}")
        write(self.hooks, json.dumps({**json.loads(OTTY), "dhf": group}))
        (self.dhf / "install-state" / "hooks.json.orig").unlink()
        code, _, err = self.install()
        self.assertEqual(code, 2, "without the snapshot the group is not known to be ours")

    def test_hooks_file_that_became_invalid_is_refused_by_uninstall(self):
        write(self.hooks, OTTY.decode())
        self.install()
        write(self.hooks, "{broken")
        before = self.tree()
        code, _, err = self.uninstall()
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)
        self.assertEqual(self.tree(), before)

    def test_digest_rules(self):
        code, _, err = self.call("--write")
        self.assertEqual(code, 2)
        self.assertIn("--write needs --digest", err)
        code, _, _ = self.install(digest="0" * 64)
        self.assertEqual(code, 2)
        self.assertFalse(self.gemini.exists() and self.tree())
        self.install()
        code, _, err = self.call("--uninstall", "--write")
        self.assertEqual(code, 2, "an uninstall turns Restrict and Observe off: it needs the digest too")
        code, _, err = self.uninstall(digest="0" * 64)
        self.assertEqual(code, 2)
        self.assertIn("latest install record", err)
        self.assertTrue((self.dhf / "dhf_agy_launcher.py").exists())

    def test_uninstall_after_the_checkout_moved_on(self):
        """The uninstall compares with the digest of the installed build, not with this checkout."""
        self.install()
        real = installer.local_digest
        installer.local_digest = lambda targets=None: "f" * 64
        self.addCleanup(setattr, installer, "local_digest", real)
        code, _, err = self.uninstall(digest=DIGEST)
        self.assertEqual(code, 0, err)

    def test_failed_write_restores_every_target(self):
        write(self.hooks, OTTY.decode())
        before = self.tree()
        for failing in range(1, len(LABELS) + 1):
            calls = []

            def failing_write(path, data, mode, failing=failing):
                calls.append(path)
                if len(calls) == failing:
                    raise OSError("injected")
                REAL_WRITE(path, data, mode)

            transaction.write_file = failing_write
            code, _, err = self.install()
            self.assertEqual(code, 4, f"target {failing}: {err}")
            self.assertEqual(self.outside_records(), before, f"target {failing}")
        transaction.write_file = REAL_WRITE
        self.assertEqual(self.install()[0], 0)

    def test_order_files_first_registration_last(self):
        calls = []

        def recording_write(path, data, mode):
            calls.append(Path(path).name)
            REAL_WRITE(path, data, mode)

        transaction.write_file = recording_write
        self.install()
        self.assertEqual(calls[-1], "hooks.json")
        self.assertLess(calls.index("dhf_agy_launcher.py"), calls.index("hooks.json"))

    def test_other_program_changes_the_file_during_the_install(self):
        write(self.hooks, OTTY.decode())
        changed = OTTY.replace(b"processing", b"idle")

        def otty_writes_first(path, data, mode):
            if Path(path) == self.hooks:
                self.hooks.write_bytes(changed)
            REAL_WRITE(path, data, mode)

        transaction.write_file = otty_writes_first
        code, _, err = self.install()
        self.assertEqual(code, 4, err)
        self.assertIn("changed by another program", err)
        self.assertEqual(self.hooks.read_bytes(), changed, "the other program's change is kept")
        self.assertFalse((self.dhf / "dhf_agy_launcher.py").exists())

    def test_other_program_changes_the_file_during_the_uninstall(self):
        write(self.hooks, OTTY.decode())
        self.install()
        changed = json.loads(self.hooks.read_bytes())
        changed["_otty"]["Stop"] = []
        real = installer.atomic_write

        def otty_writes_first(path, data, mode):
            if Path(path) == self.hooks:
                self.hooks.write_text(json.dumps(changed))
            real(path, data, mode)

        installer.atomic_write = otty_writes_first
        self.addCleanup(setattr, installer, "atomic_write", real)
        code, _, err = self.uninstall()
        self.assertEqual(code, 4, err)
        self.assertEqual(json.loads(self.hooks.read_bytes()), changed, "the other program's change is kept")
        self.assertTrue((self.dhf / "dhf_agy_launcher.py").exists(), "nothing was removed")
        if transaction.immutable_supported():
            self.assertTrue(transaction.is_immutable(self.dhf / "dhf_agy_launcher.py"))

    def test_uninstall_keeps_the_files_when_a_group_came_back(self):
        """The group was already gone when the plan was made, then another program wrote a cached file with it: no group may run missing files."""
        write(self.hooks, OTTY.decode())
        self.install()
        cached = self.hooks.read_bytes()
        without = json.loads(cached)
        del without["dhf"]
        self.hooks.write_text(json.dumps(without))
        real = transaction.snapshot

        def cache_written_during(path, *args, **kwargs):
            if Path(path).name == "dhf_agy_launcher.py":
                self.hooks.write_bytes(cached)
            return real(path, *args, **kwargs)

        transaction.snapshot = cache_written_during
        self.addCleanup(setattr, transaction, "snapshot", real)
        code, _, err = self.uninstall()
        self.assertEqual(code, 4, err)
        self.assertIn("has a dhf group again", err)
        for name in ("dhf_agy_launcher.py", "dhf_agy_guard.py"):
            self.assertTrue((self.dhf / name).is_file(), name)

    @unittest.skipUnless(sys.platform == "darwin", "the user immutable flag is a macOS flag")
    def test_uninstall_removes_files_with_the_immutable_flag(self):
        self.install()
        self.assertTrue(transaction.is_immutable(self.dhf / "dhf_agy_guard.py"))
        code, _, err = self.uninstall()
        self.assertEqual(code, 0, err)
        self.assertFalse((self.dhf / "dhf_agy_guard.py").exists())

    def test_symlinked_hooks_file_is_refused(self):
        real = self.root / "elsewhere.json"
        write(real, "{}")
        self.hooks.parent.mkdir(parents=True)
        os.symlink(real, self.hooks)
        code, _, err = self.install()
        self.assertEqual(code, 2)
        self.assertIn("symbolic link", err)

    def test_installed_guard_blocks_in_its_home(self):
        """The installed copy works from the rendered path: a write to the hooks file is denied."""
        home = self.gemini.parent
        write(self.hooks, OTTY.decode())
        self.install()
        payload = {"hookEventName": "PreToolUse", "cwd": str(self.root), "conversationId": "c",
                   "toolCall": {"name": "write_file", "args": {"Path": str(self.hooks), "Content": "x"}}}
        command = self.group()["PreToolUse"][0]["hooks"][0]["command"].replace("/usr/bin/python3", shlex.quote(sys.executable))
        env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
        import subprocess

        process = subprocess.run(command, shell=True, input=json.dumps(payload), capture_output=True, text=True, env=env, check=False)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("active_control_plane_mutation", process.stdout)
        self.assertEqual(json.loads((self.dhf / "guard-receipt.json").read_text())["registration"], "match")

    def test_digest_from_manifest_matches_the_checkout(self):
        manifest = self.root / "m.sha256"
        import hashlib

        lines = [f"{hashlib.sha256((ROOT / path).read_bytes()).hexdigest()}  {path}" for path in installer.digest_paths(installer.load_targets())]
        manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, out, _ = run([sys.executable, str(ROOT / "scripts" / "install_agy_guard.py"), "--digest-from-manifest", str(manifest)])
        self.assertEqual(code, 0)
        self.assertEqual(out, DIGEST)


if __name__ == "__main__":
    unittest.main()
