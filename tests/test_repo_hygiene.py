from __future__ import annotations

import re
import subprocess
import unittest

from _support import ROOT

# Words that must not appear in this public repository. They are assembled here
# so that this file does not contain them.
FORBIDDEN = ["ship" + "q", "ship" + "ai", "ke" + "zheng"]
# A home directory with a user name in it. A pattern that matches any user name,
# as in runtime/harness-scope.json, is not a machine path.
MACHINE_PATH = re.compile("/" + "Users" + "/[a-z0-9_]")


class RepoHygieneTest(unittest.TestCase):
    def test_tracked_files_carry_no_internal_names_or_machine_paths(self):
        """A hit means internal information reached a public file: remove it from that file."""
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
        paths = [item for item in listed.stdout.decode("utf-8").split("\0") if item]
        self.assertTrue(paths, "git ls-files returned no file")
        hits = []
        for path in paths:
            text = (ROOT / path).read_bytes().decode("utf-8", "replace").lower()
            hits += [f"{path}: {word}" for word in FORBIDDEN if word.lower() in text or word.lower() in path.lower()]
            hits += [f"{path}: a home directory path" for target in (text, path.lower()) if MACHINE_PATH.search(target)]
        self.assertEqual(hits, [], "remove these internal names or machine paths: " + ", ".join(hits))


if __name__ == "__main__":
    unittest.main()
