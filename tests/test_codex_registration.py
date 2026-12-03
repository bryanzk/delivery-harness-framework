from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, load_script, require, run, run_with_input, write
from _codex_support import CODEX, HOOKS_FRAGMENT, HOOK_REGISTRATION, load_registration_check, load_source_hooks


class CodexRegistrationTest(unittest.TestCase):
    def test_session_start_registration_check(self):
        """At session start the installed hook registration is compared with config.toml; a difference is reported, never repaired."""
        check = CODEX / "hooks" / "registration_check.py"
        expectation = CODEX / "runtime" / "hook-registration.json"
        code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "expected", "--template", str(HOOKS_FRAGMENT), "--output", str(expectation)])
        require(code == 0, f"runtime/hook-registration.json must match config.hooks.toml: {err or out}")
        template = HOOKS_FRAGMENT.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / ".codex"
            (home / "harness").mkdir(parents=True)
            env = dict(os.environ, CODEX_HOME=str(home))

            def session_start():
                code, out, err = run_with_input([sys.executable, str(check)], json.dumps({"hook_event_name": "SessionStart", "source": "startup"}), env=env)
                require(code == 0, f"registration check must exit 0: {err or out}")
                receipt = json.loads((home / "harness" / "registration-check.json").read_text(encoding="utf-8"))
                return (json.loads(out) if out.strip() else None), receipt

            write(home / "config.toml", template)
            output, receipt = session_start()
            require(output is None and receipt["status"] == "no_expectation", f"without a deployed expectation the check stays silent: {output} {receipt}")

            write(home / "runtime" / "hook-registration.json", expectation.read_text(encoding="utf-8"))
            output, receipt = session_start()
            require(output is None and receipt["status"] == "match", f"a matching registration prints nothing: {output} {receipt}")

            # A TOML writer may quote table and key names. Python 3.9 has no tomllib, so the
            # fixture comes from the reader that both interpreters have.

            def emit(path, table, lines):
                for key, value in table.items():
                    if not isinstance(value, (dict, list)) or (isinstance(value, list) and not all(isinstance(item, dict) for item in value)):
                        lines.append(f"{json.dumps(key)} = {json.dumps(value)}")
                for key, value in table.items():
                    name = ".".join(json.dumps(part) for part in path + (key,))
                    if isinstance(value, dict):
                        lines.extend(["", f"[{name}]"])
                        emit(path + (key,), value, lines)
                    elif isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
                        for element in value:
                            lines.extend(["", f"[[{name}]]"])
                            emit(path + (key,), element, lines)

            quoted_lines = []
            emit((), {"hooks": {event: [{"matcher": group["matcher"], "hooks": [{"type": "command", "command": command} for command in group["commands"]]}
                                        for group in groups] for event, groups in load_registration_check().hook_groups(template).items()}}, quoted_lines)
            quoted = "\n".join(quoted_lines) + "\n"
            require('[["hooks"."SessionStart"]]' in quoted and '"command" = ' in quoted, "fixture must use the quoted spelling")
            write(home / "config.toml", quoted)
            output, receipt = session_start()
            require(output is None and receipt["status"] == "match", f"the quoted spelling must match: {receipt}")
            spec = importlib.util.spec_from_file_location("registration_check_under_test", check)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            require(module.managed_commands(module._hook_commands_by_line(quoted)) == module.managed_commands(module.hook_commands(template)),
                    "the Python 3.9 line scan must read the quoted spelling like tomllib does")

            toggled = template + '\n[hooks.state."' + str(home / "config.toml") + ':pre_tool_use:0:0"]\nenabled = false\n'
            write(home / "config.toml", toggled)
            output, receipt = session_start()
            require(output is None and receipt["status"] == "match", f"a hook the owner turned off is still registered: {receipt}")

            guard_group = '[[hooks.PreToolUse]]\nmatcher = "*"\n[[hooks.PreToolUse.hooks]]\ntype = "command"\ncommand = "/usr/bin/python3 ~/.codex/hooks/harness_guard.py"\n'
            require(guard_group in template, "test fixture must find the Guard group in the template")
            write(home / "config.toml", template.replace(guard_group, guard_group.replace('matcher = "*"', 'matcher = "never_matches"')))
            output, receipt = session_start()
            require(receipt["status"] == "mismatch" and "PreToolUse" in receipt["matchers"] and output is not None
                    and "matcher changed on PreToolUse" in output["hookSpecificOutput"]["additionalContext"],
                    f"a Guard whose matcher no longer fires must be reported: {receipt}")
            require(module.managed_matchers(module._hook_groups_by_line(quoted)) == module.managed_matchers(module.hook_groups(template)),
                    "the Python 3.9 line scan must read matchers like tomllib does")

            guard_block = '[[hooks.PreToolUse.hooks]]\ntype = "command"\ncommand = "/usr/bin/python3 ~/.codex/hooks/harness_guard.py"\n'
            require(guard_block in template, "test fixture must find the Guard registration in the template")
            write(home / "config.toml", template.replace(guard_block, "") + '\n[[hooks.PostToolUse]]\nmatcher = "*"\n[[hooks.PostToolUse.hooks]]\ntype = "command"\ncommand = "/bin/sh ~/.codex/hooks/extra.sh"\n')
            output, receipt = session_start()
            context = output["hookSpecificOutput"]["additionalContext"]
            require(receipt["status"] == "mismatch" and receipt["missing"] == {"PreToolUse": ["/usr/bin/python3 ~/.codex/hooks/harness_guard.py"]}
                    and receipt["unexpected"] == {"PostToolUse": ["/bin/sh ~/.codex/hooks/extra.sh"]}, f"the receipt must name both differences: {receipt}")
            require(output["continue"] is True and "missing on PreToolUse" in context and "Do not edit config.toml" in context
                    and "dhf/adapters/codex/config.hooks.toml" in context and "hook_registration.py compare" in context,
                    f"a mismatch must be reported to the session without blocking it: {output}")
            require((home / "config.toml").read_text(encoding="utf-8").count("harness_guard.py") == 0, "the check must never repair config.toml")

            # SHI-701: the bearing hook runs at every session start, so that it runs again after a compaction.
            expected = json.loads(expectation.read_text(encoding="utf-8"))["matchers"]["SessionStart"]
            require(expected == [["*", "/usr/bin/python3 ~/.codex/hooks/session_bearing.py"],
                                 ["*", "/usr/bin/python3 ~/.codex/hooks/compaction_recorder.py"],
                                 ["startup", "/usr/bin/python3 ~/.codex/hooks/registration_check.py"]],
                    f"SessionStart must register the bearing for every source, then the recorder, then the check: {expected}")
            bearing_group = '[[hooks.SessionStart]]\nmatcher = "*"\n[[hooks.SessionStart.hooks]]\ntype = "command"\ncommand = "/usr/bin/python3 ~/.codex/hooks/session_bearing.py"\n'
            require(bearing_group in template, "test fixture must find the bearing group in the template")
            write(home / "config.toml", template)
            output, receipt = session_start()
            require(output is None and receipt["status"] == "match", f"the new registration must match: {receipt}")
            write(home / "config.toml", template.replace(bearing_group, bearing_group.replace('matcher = "*"', 'matcher = "startup"')))
            output, receipt = session_start()
            require(receipt["status"] == "mismatch" and "SessionStart" in receipt["matchers"] and output is not None
                    and "matcher changed on SessionStart" in output["hookSpecificOutput"]["additionalContext"],
                    f"a bearing that still runs at startup only must be reported: {receipt}")

            (home / "config.toml").unlink()
            output, receipt = session_start()
            require(receipt["status"] == "config_missing" and output is not None, f"a missing config.toml is reported: {receipt}")


    def test_hook_registration_single_source(self):
        """DHF hooks are registered in config.toml only; hooks.json belongs to other tools."""
        guard = "/usr/bin/python3 ~/.codex/hooks/harness_guard.py"
        source = load_source_hooks()["hooks"]
        flat = {event: [hook["command"] for group in groups for hook in group["hooks"]] for event, groups in source.items()}
        require(flat == {
            "SessionStart": ["/usr/bin/python3 ~/.codex/hooks/session_bearing.py",
                             "/usr/bin/python3 ~/.codex/hooks/compaction_recorder.py",
                             "/usr/bin/python3 ~/.codex/hooks/registration_check.py"],
            "UserPromptSubmit": ["/usr/bin/python3 ~/.codex/hooks/compaction_probe.py"],
            "PostCompact": ["/usr/bin/python3 ~/.codex/hooks/compaction_recorder.py"],
            "PreToolUse": [guard],
            "PostToolUse": ["/usr/bin/python3 ~/.codex/hooks/harness_observer.py"],
        }, f"the hook registration of config.hooks.toml changed: {flat}")
        code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "source", "--template", str(HOOKS_FRAGMENT)])
        require(code == 0, f"config.hooks.toml must register every required event: {err or out}")
        fragment = HOOKS_FRAGMENT.read_text(encoding="utf-8")
        hook_registration = load_script("hook_registration")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / ".codex"
            base = 'sandbox_mode = "workspace-write"\n[features]\nhooks = true\n'
            state = '\n[hooks.state."' + str(home / "config.toml") + ':user_prompt_submit:0:0"]\nenabled = false\n'
            write(home / "config.toml", base + "\n" + fragment + state)
            write(home / "hooks.json", json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "/Applications/Foreign.app/hook.sh"}]}]}}))
            code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "compare",
                                  "--template", str(HOOKS_FRAGMENT), "--config", str(home / "config.toml")])
            require(code == 0, f"a runtime registration equal to the fragment must compare clean: {err or out}")
            config_text = (home / "config.toml").read_text(encoding="utf-8")
            disabled = ["/usr/bin/python3 ~/.codex/hooks/compaction_probe.py"]
            require(hook_registration.disabled_managed_commands(config_text) == disabled
                    and hook_registration._disabled_managed_commands_by_line(config_text) == disabled,
                    "a hook the owner turned off in hooks.state must be reported, by both readers")
            code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "no-managed", "--hooks-json", str(home / "hooks.json")])
            require(code == 0, f"a foreign hooks.json must pass the no-managed check: {err or out}")

            write(home / "config.toml", base + "\n" + fragment.replace("harness_guard.py", "harness_guard_missing.py"))
            code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "compare",
                                  "--template", str(HOOKS_FRAGMENT), "--config", str(home / "config.toml")])
            require(code == 1, "a runtime registration that differs from the fragment must fail the comparison")
            guard_group = '[[hooks.PreToolUse]]\nmatcher = "*"\n'
            require(guard_group in fragment, "test fixture must find the matcher of the Guard in the fragment")
            write(home / "config.toml", base + "\n" + fragment.replace(guard_group, '[[hooks.PreToolUse]]\nmatcher = "never_matches"\n'))
            code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "compare",
                                  "--template", str(HOOKS_FRAGMENT), "--config", str(home / "config.toml")])
            require(code == 1 and "never_matches" in err,
                    f"a Guard that stays registered with a matcher that never fires must fail the comparison: {err or out}")
            write(home / "hooks.json", json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": guard}]}]}}))
            code, out, err = run([sys.executable, str(HOOK_REGISTRATION), "no-managed", "--hooks-json", str(home / "hooks.json")])
            require(code == 1 and "harness_guard.py" in err,
                    "a managed hook left in hooks.json would run twice and must fail the check")

    def test_install_list_names_every_adapter_file(self):
        """runtime/harness-guard-targets.json is the install list: every file of the adapter, each to its place under ~/.codex."""
        targets = json.loads((CODEX / "runtime" / "harness-guard-targets.json").read_text(encoding="utf-8"))["targets"]
        listed = sorted(item["source"] for item in targets)
        present = sorted(path.relative_to(ROOT).as_posix() for path in CODEX.rglob("*")
                         if path.is_file() and path != HOOKS_FRAGMENT and "__pycache__" not in path.parts)
        require(listed == present,
                f"add each new adapter file to runtime/harness-guard-targets.json, and remove a deleted one: listed only {sorted(set(listed) - set(present))}, "
                f"not listed {sorted(set(present) - set(listed))}")
        for item in targets:
            require(item["source"] == "dhf/adapters/codex/" + item["target"], f"a file is installed at its path inside the adapter: {item}")
            require(item["mode"] == (0o644 if item["target"].startswith("runtime/") else 0o755), f"unexpected mode: {item}")
        registered = {Path(hook["command"].split()[1]).name for groups in load_source_hooks()["hooks"].values() for group in groups for hook in group["hooks"]}
        require(registered <= {Path(item["target"]).name for item in targets if item["target"].startswith("hooks/")},
                f"every registered hook must be in the install list: {sorted(registered)}")


if __name__ == "__main__":
    unittest.main()
