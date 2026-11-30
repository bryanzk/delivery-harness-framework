from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, run, write

SCRIPT = ROOT / "scripts" / "build_release_manifest.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class ReleaseManifestTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        write(self.repo / "b.txt", "b\n")
        write(self.repo / "dir" / "a b.txt", "a\n")
        write(self.repo / "empty.txt", "")
        git(self.repo, "add", "-A")
        write(self.repo / "untracked.txt", "not in the release\n")

    def script(self, *args):
        return run([sys.executable, str(SCRIPT), *args])

    def build(self) -> Path:
        manifest = self.tmp / "manifest.sha256"
        code, out, err = self.script("build", "--root", str(self.repo), "--output", str(manifest))
        self.assertEqual(code, 0, err or out)
        return manifest

    def test_build_lists_tracked_files_sorted_with_their_sha256(self):
        code, out, err = self.script("build", "--root", str(self.repo))
        self.assertEqual(code, 0, err)
        expected = [
            f"{hashlib.sha256(b'b' + bytes([10])).hexdigest()}  b.txt",
            f"{hashlib.sha256(b'a' + bytes([10])).hexdigest()}  dir/a b.txt",
            f"{hashlib.sha256(b'').hexdigest()}  empty.txt",
        ]
        self.assertEqual(out.splitlines(), expected)
        self.assertEqual(self.build().read_text(encoding="utf-8"), out + "\n", "build must be deterministic")

    def test_build_fails_without_tracked_files_or_outside_git(self):
        empty = self.tmp / "empty-repo"
        empty.mkdir()
        git(empty, "init", "-q")
        code, out, err = self.script("build", "--root", str(empty))
        self.assertEqual((code, out), (2, ""), err)
        plain = self.tmp / "plain"
        plain.mkdir()
        code, out, err = run([sys.executable, str(SCRIPT), "build", "--root", str(plain)],
                             env={"GIT_CEILING_DIRECTORIES": str(self.tmp), "PATH": __import__("os").environ["PATH"]})
        self.assertEqual((code, out), (2, ""), err)

    def test_verify_accepts_the_tree_and_a_partial_copy_is_reported(self):
        manifest = self.build()
        code, out, err = self.script("verify", str(manifest), "--root", str(self.repo))
        self.assertEqual(code, 0, err or out)
        self.assertIn("release manifest consistent: 3 files", out)
        write(self.repo / "extra.txt", "a file the manifest does not name is not checked\n")
        self.assertEqual(self.script("verify", str(manifest), "--root", str(self.repo))[0], 0)

    def test_verify_reports_changed_and_missing_files(self):
        manifest = self.build()
        write(self.repo / "b.txt", "changed\n")
        (self.repo / "empty.txt").unlink()
        code, out, err = self.script("verify", str(manifest), "--root", str(self.repo))
        self.assertEqual(code, 1, err)
        self.assertEqual(out.splitlines(), ["CHANGED:b.txt", "MISSING:empty.txt"])

    def test_verify_rejects_manifests_it_cannot_follow(self):
        digest = "0" * 64
        cases = {
            "empty": "",
            "not a manifest": "hello\n",
            "parent path": f"{digest}  ../escape\n",
            "absolute path": f"{digest}  /etc/hosts\n",
            "duplicate": f"{digest}  b.txt\n{digest}  b.txt\n",
            "uppercase digest": f"{'A' * 64}  b.txt\n",
        }
        for label, text in cases.items():
            manifest = self.tmp / "bad.sha256"
            manifest.write_text(text, encoding="utf-8")
            code, out, err = self.script("verify", str(manifest), "--root", str(self.repo))
            self.assertEqual((code, out), (2, ""), f"{label}: {err}")
            self.assertTrue(err.startswith("ERROR:"), label)
        code, out, err = self.script("verify", str(self.tmp / "absent.sha256"), "--root", str(self.repo))
        self.assertEqual(code, 2, err or out)


if __name__ == "__main__":
    unittest.main()
