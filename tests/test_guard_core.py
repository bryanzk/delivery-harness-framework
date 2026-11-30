from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script, require, run, write


class GuardCoreTest(unittest.TestCase):
    def test_guard_core_is_host_neutral_and_bundled(self):
        """The Guard core names no host; every adapter carries an exact copy of it."""
        core_path = ROOT / "dhf" / "core" / "guard_core.py"
        core = core_path.read_text(encoding="utf-8")
        lowered = core.lower()
        for word in ("codex", "claude", "apply_patch", "multi_edit", "tool_input", "pretooluse", "hooks.json", "config.toml"):
            require(word not in lowered, f"dhf/core/guard_core.py must stay host-neutral; found {word!r}")
        rule = (ROOT / "dhf" / "core" / "command_rule.py").read_text(encoding="utf-8")
        for word in ("codex", "claude", "apply_patch", "tool_input", "pretooluse", "hooks.json", "config.toml"):
            require(word not in rule.lower(), f"dhf/core/command_rule.py must stay host-neutral; found {word!r}")
        rule_imports = sorted(alias.name for node in ast.parse(rule, feature_version=(3, 9)).body if isinstance(node, ast.Import) for alias in node.names)
        require(rule_imports == ["fnmatch", "glob", "os"], f"the command rule uses the standard library only: {rule_imports}")
        tree = ast.parse(core, filename=str(core_path), feature_version=(3, 9))
        top_imports = sorted(alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names)
        require(top_imports == ["json", "os", "time"],
                f"the core body is inlined into hooks and may only import json, os, time at module level: {top_imports}")
        builder = ROOT / "scripts" / "build_guard_bundle.py"
        code, out, err = run([sys.executable, str(builder), "--check"], cwd=ROOT)
        require(code == 0 and "guard bundle consistent" in out,
                f"adapters must carry the current core; run build_guard_bundle.py --write: {err or out}")
        build_guard_bundle = load_script("build_guard_bundle")
        require(len(build_guard_bundle.ADAPTERS) >= 1, "the bundle must have at least one adapter")
        body = build_guard_bundle.core_body(core)
        for adapter in build_guard_bundle.ADAPTERS:
            guard = (ROOT / adapter).read_text(encoding="utf-8")
            require(body in guard, f"{adapter} must contain the core body verbatim")
            adapter_only = guard.replace(body, "")
            for name in ("_is_credential_target", "_is_control_plane_target", "_is_persistence_target", "_hardlink_matches"):
                require(f"def {name}(" not in adapter_only, f"{name} belongs to the core, not to {adapter}")
        with tempfile.TemporaryDirectory() as tmp:
            stale_root = Path(tmp)
            copies = [path for pair in build_guard_bundle.MODULE_COPIES for path in pair]
            for relative in (build_guard_bundle.CORE, *build_guard_bundle.ADAPTERS, *copies):
                write(stale_root / relative, (ROOT / relative).read_text(encoding="utf-8"))
            require(build_guard_bundle.stale_adapters(stale_root) == [], "a fresh copy of the bundle must not be stale")
            write(stale_root / build_guard_bundle.CORE, core + "\n# drift\n")
            require(build_guard_bundle.stale_adapters(stale_root) == list(build_guard_bundle.ADAPTERS),
                    "a core change that is not re-inlined must be reported as stale")
            for source, copy in build_guard_bundle.MODULE_COPIES:
                write(stale_root / source, (ROOT / source).read_text(encoding="utf-8") + "\n# drift\n")
                require(copy in build_guard_bundle.stale_adapters(stale_root),
                        f"a changed {source} that is not copied must be reported as stale")


if __name__ == "__main__":
    unittest.main()
