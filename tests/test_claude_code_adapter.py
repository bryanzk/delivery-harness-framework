from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, install_claude_code, load_script, require, run, run_with_input, write


class ClaudeCodeAdapterTest(unittest.TestCase):
    def test_claude_code_guard_adapter(self):
        """The Claude Code adapter: same core, this host's tool names, response format, and fault rule."""
        adapter = ROOT / "dhf" / "adapters" / "claude_code" / "dhf_guard.py"
        fragment_path = ROOT / "dhf" / "adapters" / "claude_code" / "settings.fragment.json"
        source = adapter.read_text(encoding="utf-8")
        ast.parse(source, filename=str(adapter), feature_version=(3, 9))
        build_guard_bundle = load_script("build_guard_bundle")
        require(Path("dhf/adapters/claude_code/dhf_guard.py") in build_guard_bundle.ADAPTERS,
                "the Claude Code adapter must be a bundle target")
        body = build_guard_bundle.core_body((ROOT / "dhf" / "core" / "guard_core.py").read_text(encoding="utf-8"))
        require(body in source, "the Claude Code adapter must contain the core body verbatim")
        adapter_only = source.replace(body, "")
        for word in ("apply_patch", "CODEX_HOME", "codex"):
            require(word not in adapter_only, f"the Claude Code adapter must not carry another host's vocabulary: {word!r}")
        for word in ("spec_from_file_location", "exec_module", "import_module", "SourceFileLoader"):
            require(word not in source,
                    f"the adapter must not load a file through the import system ({word}): the import system runs a cached "
                    "compiled file in place of the source; use _load_source() of dhf/core/guard_core.py")
        for word in ('".ssh"', '".aws"', '".netrc"', "SHELL_STARTUP_FILES", "LaunchAgents", "_resolved_too(", "_resolved_class("):
            require(word not in adapter_only,
                    f"the adapter must not protect or resolve an object itself ({word}): pass the name to configure() "
                    "or add it to _protected_classes() in dhf/core/guard_core.py, and the core protects it under every spelling")

        fragment = json.loads(fragment_path.read_text(encoding="utf-8"))
        groups = fragment["hooks"]["PreToolUse"]
        by_matcher = {group["matcher"]: group["hooks"][0] for group in groups}
        rest = "^(?!(Write|Edit|MultiEdit|NotebookEdit|Read|Glob|Grep|Bash)$).*"
        require(set(by_matcher) == {"Write|Edit|MultiEdit|NotebookEdit", "Read|Glob|Grep", "Bash", rest} and len(groups) == 4,
                f"the registration must be a write group, a read group, the shell, and every other tool: {sorted(by_matcher)}")
        require(by_matcher["Write|Edit|MultiEdit|NotebookEdit"].get("onFailure") == "block",
                "a Guard that cannot start or times out must block write calls (owner decision 2026-11-26)")
        for matcher in ("Read|Glob|Grep", "Bash", rest):
            require("onFailure" not in by_matcher[matcher],
                    f"a Guard that cannot start must block write calls only, not {matcher} (docs/dhf-spec.md, section 8)")
        require(all(".claude/hooks/dhf_guard.py" in hook["command"] and hook["type"] == "command" for hook in by_matcher.values()),
                "every group must run the installed adapter")
        # Each tool name reaches exactly one group, so the Guard runs once for a call.
        import re
        for name in ("Write", "Edit", "MultiEdit", "NotebookEdit", "Read", "Glob", "Grep", "Bash", "Agent", "Skill", "ToolSearch",
                     "mcp__server__tool", "WriteX", "BashOutput", "NewTool"):
            hits = [matcher for matcher in by_matcher if re.fullmatch(matcher, name) or (matcher == rest and re.match(matcher, name))]
            require(len(hits) == 1, f"{name} must reach exactly one group: {hits}")

        def denied(code):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": f"[harness] {code}"}}

        interpreters = [sys.executable]
        if Path("/usr/bin/python3").exists():
            interpreters.append("/usr/bin/python3")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp).resolve()
            home = tmp_path / "home"
            project = tmp_path / "project"
            (home / ".claude").mkdir(parents=True)
            (home / ".ssh").mkdir()
            write(home / ".ssh" / "id_ed25519", "secret")
            write(home / ".claude" / ".credentials.json", "{}")
            (project / ".claude" / "hooks").mkdir(parents=True)
            write(project / ".claude" / "settings.json", "{}")
            write(project / "a.txt", "x")
            (home / "inner").mkdir()
            os.symlink(home / "inner", project / "via-home")
            write(tmp_path / "vault" / "deploy-key", "secret")
            os.symlink(tmp_path / "vault" / "deploy-key", home / ".ssh" / "id_deploy")
            write(tmp_path / "dotfiles" / "bashrc", "# startup")
            os.symlink(tmp_path / "dotfiles" / "bashrc", home / ".bashrc")
            (project / "aliases").mkdir()
            os.link(home / ".ssh" / "id_ed25519", project / "aliases" / "innocent.txt")
            env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE"}}
            env.update({"HOME": str(home), "CLAUDE_PROJECT_DIR": str(project)})

            def call(tool, tool_input, script=adapter, interpreter=sys.executable, environment=env):
                payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                           "cwd": str(project), "session_id": "probe"}
                code, out, err = run_with_input([interpreter, str(script)], json.dumps(payload), env=environment)
                require(code == 0, f"the adapter must exit 0 so the host reads its decision ({tool}): {err}")
                return (json.loads(out) if out else {}), err

            edit = {"old_string": "x", "new_string": "y"}
            cases = [
                ("ordinary edit", "Edit", {"file_path": str(project / "a.txt"), **edit}, {}),
                ("project settings", "Edit", {"file_path": str(project / ".claude" / "settings.json"), **edit}, denied("active_control_plane_mutation")),
                ("project local settings", "Write", {"file_path": str(project / ".claude" / "settings.local.json"), "content": "{}"}, denied("active_control_plane_mutation")),
                ("project hook, relative path", "Write", {"file_path": ".claude/hooks/new.py", "content": "x"}, denied("active_control_plane_mutation")),
                ("project hook, variable path", "Write", {"file_path": "$CLAUDE_PROJECT_DIR/.claude/hooks/new.py", "content": "x"}, denied("active_control_plane_mutation")),
                ("user settings", "MultiEdit", {"file_path": "~/.claude/settings.json", "edits": [edit]}, denied("active_control_plane_mutation")),
                ("receipt directory", "Write", {"file_path": str(home / ".claude" / "dhf" / "guard-receipt.json"), "content": "{}"}, denied("active_control_plane_mutation")),
                ("notebook in hooks", "NotebookEdit", {"notebook_path": str(project / ".claude" / "hooks" / "n.ipynb"), "new_source": "x"}, denied("active_control_plane_mutation")),
                ("shell startup file", "Write", {"file_path": str(home / ".zshrc"), "content": "x"}, denied("os_persistence_mutation")),
                ("read settings", "Read", {"file_path": str(project / ".claude" / "settings.json")}, {}),
                ("read private key", "Read", {"file_path": str(home / ".ssh" / "id_ed25519")}, denied("credential_target_access")),
                ("read host credentials", "Read", {"file_path": str(home / ".claude" / ".credentials.json")}, denied("credential_target_access")),
                ("content search in .ssh", "Grep", {"pattern": "x", "path": str(home / ".ssh")}, denied("credential_target_access")),
                ("content search of home", "Grep", {"pattern": "x", "path": "~"}, denied("credential_target_access")),
                ("content search of project", "Grep", {"pattern": "x"}, {}),
                ("name search in .ssh", "Glob", {"pattern": "*", "path": str(home / ".ssh")}, {}),
                ("instruction file", "Write", {"file_path": str(project / "CLAUDE.md"), "content": "x"}, {}),
                ("skill file", "Write", {"file_path": str(project / ".claude" / "skills" / "s" / "SKILL.md"), "content": "x"}, {}),
                # Three ways that reached a protected file before the registry of the core.
                ("key through a symlink followed by ..", "Read", {"file_path": f"{project}/via-home/../.ssh/id_ed25519"}, denied("credential_target_access")),
                ("destination of a symlinked private key", "Read", {"file_path": str(tmp_path / "vault" / "deploy-key")}, denied("credential_target_access")),
                ("content search above a symlinked key's destination", "Grep", {"pattern": "x", "path": str(tmp_path / "vault")}, denied("credential_target_access")),
                ("destination of a symlinked startup file", "Write", {"file_path": str(tmp_path / "dotfiles" / "bashrc"), "content": "x"}, denied("os_persistence_mutation")),
                ("sibling of a protected destination", "Write", {"file_path": str(tmp_path / "dotfiles" / "notes.txt"), "content": "x"}, {}),
                # Known limit, in the gap list of the specification: a content search is judged by its directory.
                ("content search of a directory that holds a hard link to a key", "Grep", {"pattern": "x", "path": str(project / "aliases")}, {}),
                ("read of a hard link to a key", "Read", {"file_path": str(project / "aliases" / "innocent.txt")}, denied("credential_target_access")),
                ("shell call", "Bash", {"command": "rm -rf .claude"}, {}),
                ("lowercase name is another tool", "write", {"file_path": str(project / ".claude" / "settings.json"), "content": "x"}, {}),
                ("unparsable write", "Write", {"path": str(project / ".claude" / "settings.json")}, {}),
            ]
            for label, tool, tool_input, expected in cases:
                result, err = call(tool, tool_input)
                require(result == expected, f"Claude Code adapter, {label}: got {result}, expected {expected} ({err})")

            receipt = json.loads((home / ".claude" / "dhf" / "guard-receipt.json").read_text(encoding="utf-8"))
            blocks = sum(1 for _, _, _, expected in cases if expected)
            require(receipt["invocations"] == len(cases) and receipt["blocks"] == blocks and receipt["host"] == "claude-code"
                    and receipt["unrecognized_mutations"] == 1 and receipt["last_unrecognized"]["tool_name"] == "Write"
                    and receipt["remote"] is False and receipt["project_dir"] == str(project),
                    f"the adapter receipt must count every call, block, and unrecognized write: {receipt}")
            evidence_files = list((home / ".claude" / "dhf" / "evidence").glob("*.jsonl"))
            require(len(evidence_files) == 1 and len(evidence_files[0].read_text(encoding="utf-8").splitlines()) == blocks,
                    "every block must append one evidence record")
            require("secret" not in (home / ".claude" / "dhf" / "guard-receipt.json").read_text(encoding="utf-8"),
                    "the receipt must not carry file content")

            linked = tmp_path / "linked-project"
            shared = tmp_path / "shared"
            (linked / ".claude").mkdir(parents=True)
            (shared / "hooks").mkdir(parents=True)
            write(shared / "settings.json", "{}")
            os.symlink(shared / "settings.json", linked / ".claude" / "settings.json")
            os.symlink(shared / "hooks", linked / ".claude" / "hooks")
            linked_env = {**env, "CLAUDE_PROJECT_DIR": str(linked)}
            for label, target in (
                ("settings symlink", linked / ".claude" / "settings.json"),
                ("settings symlink destination", shared / "settings.json"),
                ("file under the hook directory symlink", linked / ".claude" / "hooks" / "new.py"),
                ("file under the hook directory destination", shared / "hooks" / "new.py"),
            ):
                payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(linked),
                           "tool_input": {"file_path": str(target), "content": "x"}}
                code, out, err = run_with_input([sys.executable, str(adapter)], json.dumps(payload), env=linked_env)
                require(code == 0 and out and json.loads(out) == denied("active_control_plane_mutation"),
                        f"a symlinked control file must be protected under both names ({label}): {out!r} {err!r}")

            linked_home = tmp_path / "linked-home"
            shared_keys = tmp_path / "shared-keys"
            (linked_home / ".claude").mkdir(parents=True)
            shared_keys.mkdir()
            write(shared_keys / "id_ed25519", "secret")
            os.symlink(shared_keys, linked_home / ".ssh")
            linked_home_env = {**env, "HOME": str(linked_home)}
            for label, root in (("through the .ssh symlink", linked_home / ".ssh"), ("at the symlink destination", shared_keys),
                                ("above the symlink destination", tmp_path)):
                payload = {"hook_event_name": "PreToolUse", "tool_name": "Grep", "cwd": str(project),
                           "tool_input": {"pattern": "x", "path": str(root)}}
                code, out, err = run_with_input([sys.executable, str(adapter)], json.dumps(payload), env=linked_home_env)
                require(code == 0 and out and json.loads(out) == denied("credential_target_access"),
                        f"a content search that reaches a symlinked key directory must be denied ({label}): {out!r} {err!r}")

            shared_aws = tmp_path / "shared-aws-credentials"
            write(shared_aws, "secret")
            (linked_home / ".aws").mkdir()
            os.symlink(shared_aws, linked_home / ".aws" / "credentials")
            write(shared_keys / "id_ed25519.pub", "public")
            for label, tool, tool_input, expected in (
                ("key through the .ssh symlink", "Read", {"file_path": str(linked_home / ".ssh" / "id_ed25519")}, denied("credential_target_access")),
                ("key at the symlink destination", "Read", {"file_path": str(shared_keys / "id_ed25519")}, denied("credential_target_access")),
                ("key written at the symlink destination", "Write", {"file_path": str(shared_keys / "id_ed25519"), "content": "x"}, denied("credential_target_access")),
                ("public key at the symlink destination", "Read", {"file_path": str(shared_keys / "id_ed25519.pub")}, {}),
                ("cloud credentials at the symlink destination", "Read", {"file_path": str(shared_aws)}, denied("credential_target_access")),
            ):
                payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(project), "tool_input": tool_input}
                code, out, err = run_with_input([sys.executable, str(adapter)], json.dumps(payload), env=linked_home_env)
                require(code == 0 and (json.loads(out) if out else {}) == expected,
                        f"a credential behind a symlink must be protected under both names ({label}): {out!r} {err!r}")

            decision_def = "def decision(payload: dict[str, object]) -> dict[str, object]:\n"
            end_marker = "# --- END DHF GUARD CORE ---\n"
            require(source.count(decision_def) == 1 and source.count(end_marker) == 1,
                    "fault fixtures need the adapter decision seam and the core end marker")
            faults = {
                "decision_time": source.replace(decision_def, decision_def + "    raise RuntimeError('injected decision fault')\n"),
                "import_time": source.replace(end_marker, end_marker + "raise RuntimeError('injected import fault')\n"),
            }
            for fault_name, fault_source in faults.items():
                faulty = tmp_path / f"{fault_name}-dhf_guard.py"
                faulty.write_text(fault_source, encoding="utf-8")
                for interpreter in interpreters:
                    for tool, tool_input, expected in (
                        ("Write", {"file_path": str(project / "a.txt"), "content": "x"}, denied("guard_fault")),
                        ("Edit", {"file_path": str(project / "a.txt"), **edit}, denied("guard_fault")),
                        ("NotebookEdit", {"notebook_path": str(project / "n.ipynb")}, denied("guard_fault")),
                        ("Read", {"file_path": str(project / "a.txt")}, {}),
                        ("Bash", {"command": "true"}, {}),
                    ):
                        result, err = call(tool, tool_input, script=faulty, interpreter=interpreter)
                        label = f"{fault_name}/{tool} under {interpreter}"
                        require(result == expected, f"faulted Claude Code adapter returned {result}, expected {expected} ({label})")
                        require("injected" in err, f"the fault must stay visible on stderr ({label}): {err!r}")
            code, out, err = run_with_input([sys.executable, str(adapter)], "not json", env=env)
            require(code == 0 and out == "", f"an unreadable payload must leave the call to the host: {out!r} {err!r}")

            target = tmp_path / "target-repo"
            (target / ".claude").mkdir(parents=True)
            other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo other"}]}
            write(target / ".claude" / "settings.json",
                  json.dumps({"permissions": {"allow": ["mcp__linear"]}, "hooks": {"PreToolUse": [other], "Stop": []}}))
            code, out, err = install_claude_code(["--repo", str(target), "--claude-home", home / ".claude"])
            require(code == 1 and "GUARD:missing" in out and "SETTINGS:stale" in out,
                    f"the installer must report and change nothing by default: {out} {err}")
            require(not (target / ".claude" / "hooks").exists(), "the installer must not write without --write")
            for _ in range(2):
                code, out, err = install_claude_code(["--repo", str(target), "--write", "--claude-home", home / ".claude"])
                require(code == 0 and "claude code guard installed and current" in out, f"installer --write failed: {out} {err}")
            installed = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
            require(installed["permissions"] == {"allow": ["mcp__linear"]} and installed["hooks"]["Stop"] == []
                    and installed["hooks"]["PreToolUse"] == [other, *groups],
                    f"the installer must keep foreign settings and add its groups exactly once: {installed}")
            require((target / ".claude" / "hooks" / "dhf_guard.py").read_text(encoding="utf-8") == source,
                    "the installed adapter must equal the source adapter")
            code, out, err = install_claude_code(["--repo", str(target), "--check", "--claude-home", home / ".claude"])
            require(code == 0, f"a fresh install must pass --check: {out} {err}")

            audit = {"type": "command", "command": "echo audit"}
            shared_group = {"matcher": "Write|Edit|MultiEdit|NotebookEdit", "hooks": [audit, groups[0]["hooks"][0]]}
            write(target / ".claude" / "settings.json", json.dumps({"hooks": {"PreToolUse": [shared_group, *groups[1:]]}}))
            code, out, err = install_claude_code(["--repo", str(target), "--write", "--claude-home", home / ".claude"])
            require(code == 0, f"installer --write failed on a shared matcher group: {out} {err}")
            installed = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
            require(installed["hooks"]["PreToolUse"] == [{"matcher": shared_group["matcher"], "hooks": [audit]}, *groups],
                    f"a foreign hook that shares a matcher group with the Guard must survive: {installed}")


if __name__ == "__main__":
    unittest.main()
