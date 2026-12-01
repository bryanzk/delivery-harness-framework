from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, require, run

DRIVER = Path(__file__).resolve().parent / "guard_spelling_driver.py"
# When the Codex adapter is in this repository, add ("codex-cli", <its path>) here.
ADAPTERS = (("claude-code", ROOT / "dhf" / "adapters" / "claude_code" / "dhf_guard.py"),)
VARIANTS = ("name", "symlink_target", "dangling_symlink_target", "symlinked_parent", "dotdot_after_symlink",
            "hard_link", "relative", "home_variable", "nested_links")


class GuardRegistryTest(unittest.TestCase):
    def test_guard_protects_every_registered_object_under_every_spelling(self):
        """Every object in the core's registry is protected however a call reaches it.

        The test reads the registry (_protected_classes) from each adapter and
        builds, for every object in it, each way of reaching the same file: by
        name, at the destination of a symlinked name (existing or not yet
        created), through a symlinked parent, through a symlink followed by "..",
        through a hard link, by a relative path, and with ~ or $HOME. For every
        protected directory it also builds links that lead to directories that
        hold more links, three levels deep and with a cycle, and hard links to
        the files at every level. The file
        system decides whether a spelling reaches the object; the Guard must block
        it. An object added to the registry is covered without a change here.
        A tree (_protected_trees) is covered for the ways that go by path.
        """
        etc = os.path.realpath("/etc")
        outside_any_home = sorted(
            [os.path.join(etc, name) for name in ("zshrc", "zshenv", "zprofile", "zlogin", "bashrc", "bash.bashrc", "profile")]
            + [os.path.join(root, "member.txt") for root in ("/Library/LaunchAgents", "/Library/LaunchDaemons",
                                                             "/System/Library/LaunchAgents", "/System/Library/LaunchDaemons")]
        )
        for host, guard_path in ADAPTERS:
            for variant in VARIANTS:
                with self.subTest(host=host, variant=variant), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve()
                    home = root / "home"
                    home.mkdir()
                    (root / "project").mkdir()
                    env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE"}}
                    env.update({"HOME": str(home), "CLAUDE_PROJECT_DIR": str(root / "project"), "PYTHONDONTWRITEBYTECODE": "1",
                                # Python keeps compiled files of a control root under this prefix: the
                                # Guard must put that second tree into the registry.
                                "PYTHONPYCACHEPREFIX": str(root / "bytecode")})
                    code, out, err = run([sys.executable, str(DRIVER), host, str(guard_path), variant, str(root)], env=env)
                    require(code == 0, f"spelling driver failed for {host}/{variant}: {err or out}")
                    report = json.loads(out)
                    require(report["untestable"] == outside_any_home,
                            f"{host}: a registry object outside the user's home needs a decision here; "
                            f"either it belongs under the home or add it to outside_any_home: {report['untestable']}")
                    require(report["objects"] >= 15 and (report["cases"] >= report["objects"] or variant in {"home_variable", "nested_links"}) and report["cases"] >= 6,
                            f"{host}/{variant}: the registry or the fixture is too small to mean anything: {report}")
                    require(report["bytecode_objects"] >= 1,
                            f"{host}: the place where Python caches the compiled files of a control root must be in the registry: {report}")
                    require(report["trees"] == (1 if host == "codex-cli" else 0),
                            f"{host}: the session records of Codex are the one tree; a new tree needs a reason "
                            f"why a root costs too much there (_protected_trees): {report}")
                    require(report["failures"] == [],
                            f"{host}/{variant}: {len(report['failures'])} protected objects can be reached; "
                            "protect objects only through _protected_classes() in dhf/core/guard_core.py:\n  "
                            + "\n  ".join(report["failures"][:12]))


if __name__ == "__main__":
    unittest.main()
