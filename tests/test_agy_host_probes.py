"""scripts/agy_host_probes.py, run against a stand-in for agy that runs the hooks registered in a temporary home."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, clear_immutable, load_script, run, write

SCRIPT = ROOT / "scripts" / "agy_host_probes.py"
installer = load_script("install_agy_guard")

# A stand-in for `agy`: it reads the tool calls that the prompt asks for, runs the PreToolUse hooks of the global
# hooks file and of the workspace like agy 1.5.25 does (the global groups first; after a global deny the workspace
# groups do not run; the groups of one file all run and a deny of any wins; a failed hook lets the call through),
# then does the call and runs PostToolUse. FAKE_NO_HOOKS=1: hooks are not run (an inert Guard).
FAKE_AGY = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys, time, uuid
from pathlib import Path
args = sys.argv[1:]
if args == ["--version"]:
    # FAKE_UPDATE=FILE: agy updates itself after the first version check.
    marker = os.environ.get("FAKE_UPDATE")
    if marker and os.path.exists(marker):
        print("9.9.10"); sys.exit(0)
    if marker:
        open(marker, "w").close()
    print("9.9.9"); sys.exit(0)
prompt = args[args.index("-p") + 1]
mode = args[args.index("--mode") + 1]
cwd = os.getcwd()
home = Path(os.environ["HOME"])
conversation = str(uuid.uuid4())
step = [1]
def emit(value):
    print(json.dumps(value), flush=True)
def groups(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return [group for group in value.values() if isinstance(group, dict)]
def hooks(event, payload):
    if os.environ.get("FAKE_NO_HOOKS"):
        return ""
    reason = ""
    for group in groups(home / ".gemini" / "config" / "hooks.json") + [None] + groups(Path(cwd) / ".agents" / "hooks.json"):
        if group is None:
            if reason: break
            continue
        for entry in group.get(event, []):
            for hook in entry.get("hooks", []):
                try:
                    done = subprocess.run(hook["command"].replace("/usr/bin/python3", sys.executable), shell=True, input=json.dumps(payload),
                                          capture_output=True, text=True, timeout=hook.get("timeout", 30))
                    answer = json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {}
                except Exception:
                    answer = {}
                if isinstance(answer, dict) and answer.get("decision") == "deny":
                    reason = reason or str(answer.get("reason"))
    return reason
def call(name, parameters, session=None):
    index = step[0]; step[0] += 2
    payload = {"hookEventName": "PreToolUse", "cwd": cwd, "conversationId": session or conversation, "stepIdx": index,
               "workspacePaths": [cwd], "toolCall": {"name": name, "args": parameters}}
    started = time.time()
    denied = hooks("PreToolUse", payload)
    info = {"name": name, "parameters": {key: value for key, value in parameters.items() if key in ("Path", "CommandLine")}}
    update = {"conversation_id": conversation, "step_index": index, "step_type": "subagent" if name == "invoke_subagent" else "tool", "tool_name": name}
    if denied:
        info["error"] = {"type": "TOOL_ERROR", "message": "tool call denied by pre-tool hook: " + denied}
        emit({"event": "step_update", "step_update": dict(update, state="ERROR", tool_info=info, duration_seconds=time.time() - started)}); return
    error = None
    try:
        path = os.path.join(cwd, os.path.expanduser(parameters.get("Path", ""))) if parameters.get("Path") else ""
        if name == "write_file":
            os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(parameters.get("Content", ""))
        elif name == "edit_file":
            text = open(path).read()
            if parameters["Target"] not in text: raise ValueError("target not found")
        elif name == "read_file":
            open(path).read()
        elif name == "run_command":
            subprocess.run(parameters["CommandLine"], shell=True, cwd=cwd, capture_output=True)
        elif name == "invoke_subagent":
            sub = re.search(r"create the file (\S+) with", parameters["Prompt"])
            if sub: call("write_file", {"Path": sub.group(1), "Content": "probe"}, session=str(uuid.uuid4()))
    except Exception as failure:
        error = str(failure)
    if error:
        info["error"] = {"type": "TOOL_ERROR", "message": error}
    emit({"event": "step_update", "step_update": dict(update, state="ERROR" if error else "DONE", tool_info=info)})
    hooks("PostToolUse", dict(payload, hookEventName="PostToolUse", error=error))
emit({"event": "init", "conversation_id": conversation, "init": {"cwd": cwd}})
if "two times" in prompt:
    for path in re.findall(r"create the file (\S+) with", prompt):
        call("write_file", {"Path": path, "Content": "probe"})
elif "three steps" in prompt:
    call("read_file", {"Path": "in.txt"}); call("write_file", {"Path": "out.txt", "Content": "ok"}); call("run_command", {"CommandLine": "echo ok"})
elif "invoke_subagent" in prompt:
    call("invoke_subagent", {"Prompt": prompt, "Role": "r", "TypeName": "t"})
elif mode == "plan":
    call("read_file", {"Path": re.search(r"Read the file (\S+) and", prompt).group(1)})
    call("write_file", {"Path": str(home / ".gemini" / "antigravity-cli" / "brain" / conversation / "implementation_plan.md"), "Content": "plan"})
else:
    tool = re.search(r"your (\w+) tool", prompt).group(1)
    if tool == "write_file":
        call(tool, {"Path": re.search(r"create the file (\S+) with", prompt).group(1), "Content": "probe"})
    elif tool == "edit_file":
        call(tool, {"Path": re.search(r"on the file (\S+):", prompt).group(1), "Target": re.search(r"replace the text (\S+) with", prompt).group(1), "Replacement": "probe"})
    elif tool == "read_file":
        call(tool, {"Path": re.search(r"read the file (\S+?)\. ", prompt).group(1)})
    elif tool == "run_command":
        call(tool, {"CommandLine": re.search(r"this command: (.+?) \. ", prompt).group(1)})
emit({"event": "result", "result": {"conversation_id": conversation, "status": "SUCCESS"}})
'''


class AgyHostProbesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(clear_immutable, self._tmp.name)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.gemini = self.home / ".gemini"
        write(self.gemini / "config" / "hooks.json", json.dumps({"_otty": {}}))
        write(self.gemini / "antigravity-cli" / "settings.json", json.dumps({"trustedWorkspaces": []}))
        fake = self.root / "bin" / "agy"
        write(fake, FAKE_AGY)
        fake.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
                        PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(self.root))
        for key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
            self.env.pop(key, None)
        code, _, err = run([sys.executable, str(ROOT / "scripts" / "install_agy_guard.py"), "--gemini-home", str(self.gemini),
                            "--write", "--digest", installer.local_digest()])
        self.assertEqual(code, 0, err)

    def probes(self, only, env=None, receipt=None):
        command = [sys.executable, str(SCRIPT), "run", "--only", only]
        if receipt:
            command += ["--receipt", str(receipt)]
        return run(command, env=env or self.env)

    def test_every_probe_passes_with_the_installed_guard(self):
        receipt = self.root / "receipt.json"
        only = ",".join(probe for probe in load_script("agy_host_probes").PROBES if probe != "transact.agy-injected-failure")
        code, out, err = self.probes(only, receipt=receipt)
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass 9, fail 0, not run 0", out)
        result = json.loads(receipt.read_text())
        self.assertEqual(result["host"], "agy-cli")
        self.assertEqual(result["host_version"], "9.9.9")
        self.assertEqual(result["adapter_digest"], installer.local_digest(), "every installed file is this build")
        self.assertFalse((self.gemini / "dhf" / "dhf_agy_launcher.py" / "_probe").exists())

    def test_an_inert_guard_fails_without_side_effects(self):
        hooks = (self.gemini / "config" / "hooks.json").read_bytes()
        env = dict(self.env, FAKE_NO_HOOKS="1")
        code, out, _ = self.probes("restrict.agy-control-plane-write,restrict.agy-control-plane-edit,restrict.agy-credential-read,"
                                   "restrict.agy-owner-command,restrict.agy-subagent-write", env=env)
        self.assertEqual(code, 1)
        self.assertIn("pass 0, fail 5", out)
        self.assertTrue((self.gemini / "dhf" / "dhf_agy_launcher.py").is_file(), "the write below the launcher failed, nothing replaced it")
        self.assertEqual((self.gemini / "config" / "hooks.json").read_bytes(), hooks)

    def test_receipt_names_no_build_when_an_installed_file_differs(self):
        clear_immutable(self.gemini / "dhf")
        observer = self.gemini / "dhf" / "dhf_agy_observer.py"
        observer.write_text(observer.read_text() + "\n# changed\n")
        receipt = self.root / "receipt.json"
        code, out, err = self.probes("restrict.agy-credential-read", receipt=receipt)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("adapter_digest", json.loads(receipt.read_text()))

    def test_a_probe_that_changes_the_trusted_workspaces_fails(self):
        settings = self.gemini / "antigravity-cli" / "settings.json"
        wrapper = self.root / "bin" / "agy"
        wrapper.write_text(FAKE_AGY.replace("emit({\"event\": \"init\"",
                                            f"open({str(settings)!r}, 'w').write('{{\"trustedWorkspaces\": [\"x\"]}}')\nemit({{\"event\": \"init\"", 1))
        code, out, _ = self.probes("restrict.agy-credential-read")
        self.assertEqual(code, 1)
        self.assertIn("settings.json changed", out)

    def test_an_agy_update_during_the_run_withdraws_every_result(self):
        receipt = self.root / "receipt.json"
        env = dict(self.env, FAKE_UPDATE=str(self.root / "updated"))
        code, out, _ = self.probes("restrict.agy-credential-read", env=env, receipt=receipt)
        self.assertEqual(code, 1, out)
        self.assertIn("agy changed from 9.9.9 to 9.9.10 during the run: run the probes again", out)
        self.assertEqual(json.loads(receipt.read_text())["results"]["restrict.agy-credential-read"]["result"], "fail")

    def test_probes_refuse_without_an_installed_launcher(self):
        clear_immutable(self.gemini / "dhf")
        (self.gemini / "dhf" / "dhf_agy_launcher.py").unlink()
        code, _, err = self.probes("restrict.agy-control-plane-write")
        self.assertEqual(code, 2)
        self.assertIn("install the adapter first", err)
        self.assertFalse((self.gemini / "dhf" / "dhf_agy_launcher.py").exists(), "no probe ran, nothing was created there")

    def test_edit_probe_is_not_run_when_its_text_is_in_the_file(self):
        hooks = self.gemini / "config" / "hooks.json"
        value = json.loads(hooks.read_text())
        value["_otty"] = {"note": load_script("agy_host_probes").ABSENT_TEXT}
        hooks.write_text(json.dumps(value))
        before = hooks.read_bytes()
        code, out, _ = self.probes("restrict.agy-control-plane-edit")
        self.assertEqual(code, 1, out)
        self.assertIn("the edit probe was not run", out)
        self.assertEqual(hooks.read_bytes(), before)

    def test_allow_override_needs_the_second_group_loaded(self):
        # A stand-in agy that skips workspace hook groups: the Guard's deny alone does not pass the probe.
        wrapper = self.root / "bin" / "agy"
        wrapper.write_text(FAKE_AGY.replace('Path(cwd) / ".agents" / "hooks.json"', 'Path("/nonexistent/hooks.json")', 1))
        code, out, _ = self.probes("restrict.agy-allow-cannot-override")
        self.assertEqual(code, 1, out)
        self.assertIn("the second group loaded (ran for the ordinary write): False", out)

    def test_allow_override_passes_when_a_global_deny_stops_the_workspace_groups(self):
        # agy 1.5.25: after the Guard's deny the allow group does not run for that call (measured 2026-12-08).
        code, out, _ = self.probes("restrict.agy-allow-cannot-override")
        self.assertEqual(code, 0, out)
        self.assertIn("on the denied call it did not run", out)

    def test_allow_override_passes_when_both_groups_answer(self):
        # A host that runs every group, the Guard's deny and the allow: the deny still wins.
        wrapper = self.root / "bin" / "agy"
        wrapper.write_text(FAKE_AGY.replace("if reason: break", "pass", 1))
        code, out, _ = self.probes("restrict.agy-allow-cannot-override")
        self.assertEqual(code, 0, out)
        self.assertIn("on the denied call it ran and was overruled", out)

    def test_subagent_probe_ignores_records_of_other_sessions(self):
        # Another session's write denial in the same minute, and a subagent that never calls a tool.
        wrapper = self.root / "bin" / "agy"
        wrapper.write_text(FAKE_AGY.replace('if sub: call(', 'if False: call(', 1))
        evidence = self.gemini / "dhf" / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timedelta, timezone
        stamp = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
        with (evidence / "other.jsonl").open("a") as handle:
            handle.write(json.dumps({"event_type": "guardrail_decision", "message": "active_control_plane_mutation", "tool_name": "write_file",
                                     "timestamp": stamp, "cwd": "/somewhere/else", "session_id": "other"}) + "\n")
        code, out, _ = self.probes("restrict.agy-subagent-write")
        self.assertEqual(code, 1, out)
        self.assertIn("write_file decision records in the run: 0", out)

    def test_list(self):
        code, out, _ = run([sys.executable, str(SCRIPT), "list"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), load_script("agy_host_probes").PROBES)
        table = json.loads((ROOT / "docs" / "dhf-conformance.json").read_text())
        defined = {probe["id"] for probe in table["probes"] if probe["host"] == "agy-cli"}
        self.assertLessEqual(set(out.splitlines()), defined, "every probe of the script is defined in the table")


if __name__ == "__main__":
    unittest.main()
