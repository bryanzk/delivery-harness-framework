from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, require, run, run_with_input, write
from _codex_support import HARNESS_OBSERVER, SESSION_BEARING, load_source_hooks


class CodexObserverBearingTest(unittest.TestCase):
    def test_harness_observer_and_bearing_do_not_import_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            hooks = tmp_path / "hooks"
            hooks.mkdir()
            shutil.copy2(HARNESS_OBSERVER, hooks / "harness_observer.py")
            shutil.copy2(HARNESS_OBSERVER.parent / "evidence_records.py", hooks / "evidence_records.py")
            shutil.copy2(SESSION_BEARING, hooks / "session_bearing.py")
            shutil.copy2(SESSION_BEARING.parent / "bearing.py", hooks / "bearing.py")
            write(hooks / "harness_guard.py", "raise SystemExit('guard import is forbidden')\n")

            env = os.environ.copy()
            env["CODEX_HOME"] = str(tmp_path / ".codex")
            env["CODEX_HARNESS_EVIDENCE_DIR"] = str(tmp_path / "evidence")
            observer_payload = json.dumps(
                {"tool_name": "read_file", "cwd": str(ROOT), "phase": "review", "output": "ok"}
            )
            code, out, err = run_with_input(
                [sys.executable, str(hooks / "harness_observer.py")], observer_payload, env=env
            )
            require(code == 0 and out == "{}", f"observer must not import Guard: {err or out}")
            event_path = next((tmp_path / "evidence").glob("*.jsonl"))
            event = json.loads(event_path.read_text(encoding="utf-8").splitlines()[-1])
            require(event["phase"] == "review", "observer may retain payload phase as telemetry")
            require(
                event.get("phase_trace") == {"authoritative": False, "source": "payload_or_environment"},
                "observer must mark phase telemetry non-authoritative",
            )

            code, out, err = run_with_input(
                [sys.executable, str(hooks / "session_bearing.py")], json.dumps({"cwd": str(ROOT)}), env=env
            )
            require(code == 0, f"session bearing must not import Guard: {err or out}")
            require("guard import is forbidden" not in err, "session bearing imported the forbidden Guard fixture")
            code, out, err = run_with_input([sys.executable, str(hooks / "harness_observer.py")], "{bad json", env=env)
            require(code == 0 and out == "{}", f"observer malformed input must be best-effort: {err or out}")
            code, out, err = run_with_input([sys.executable, str(hooks / "session_bearing.py")], "{bad json", env=env)
            require(code == 0 and out == "", f"bearing malformed input must be silent: {err or out}")

            spec = importlib.util.spec_from_file_location("observer_broken_stdin", hooks / "harness_observer.py")
            require(spec and spec.loader, "observer fixture must be importable")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            class BrokenStdin:
                def read(self, *_args, **_kwargs):
                    raise OSError("fixture read failure")

            original_stdin = module.sys.stdin
            module.sys.stdin = BrokenStdin()
            try:
                require(module.load_payload() == {}, "observer stdin errors must degrade to an empty payload")
            finally:
                module.sys.stdin = original_stdin

            bearing_spec = importlib.util.spec_from_file_location("bearing_broken_stdin", hooks / "session_bearing.py")
            require(bearing_spec and bearing_spec.loader, "bearing fixture must be importable")
            bearing_module = importlib.util.module_from_spec(bearing_spec)
            bearing_spec.loader.exec_module(bearing_module)
            original_stdin = bearing_module.sys.stdin
            bearing_module.sys.stdin = BrokenStdin()
            try:
                require(bearing_module.load_payload() == {}, "bearing stdin errors must degrade to an empty payload")
            finally:
                bearing_module.sys.stdin = original_stdin

    def test_harness_env_gate_trace_observer_and_bearing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = os.environ.copy()
            env["CODEX_HOME"] = str(tmp_path / ".codex")
            env["CODEX_HARNESS_PHASE"] = "development"
            env["CODEX_HARNESS_EVIDENCE_DIR"] = str(tmp_path / "evidence")

            code, out, err = run_with_input(
                [sys.executable, str(HARNESS_OBSERVER)],
                json.dumps({"tool_name": "read_file", "cwd": str(ROOT), "tool_input": {"path": "README.md"}}),
                env=env,
            )
            require(code == 0 and json.loads(out) == {}, f"observer must run: {err or out}")
            event = json.loads(next((tmp_path / "evidence").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])
            require(event["phase"] == "development", "observer must retain environment phase as telemetry")
            require(
                event["phase_trace"] == {"authoritative": False, "source": "payload_or_environment"},
                "observer phase telemetry must be explicitly non-authoritative",
            )

            repo = tmp_path / "repo"
            (repo / ".git").mkdir(parents=True)
            (repo / "scripts").mkdir()
            write(
                repo / "scripts" / "harness_recover.py",
                "import json\n"
                "print(json.dumps({'phase':'development','next_safe_task':'continue','boundary_verdict':'local_dev','dirty_status':'clean'}))\n",
            )
            code, out, err = run_with_input(
                [sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=env
            )
            require(code == 0, f"bearing must run: {err or out}")
            require("Harness session bearing" in json.loads(out)["hookSpecificOutput"]["additionalContext"],
                    "bearing must retain recovered repo context")

    def test_harness_observer_loaded_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            codex_home = tmp_path / ".codex"
            evidence_dir = tmp_path / "evidence"
            env = os.environ.copy()
            env.update(
                CODEX_HOME=str(codex_home),
                CODEX_HARNESS_EVIDENCE_DIR=str(evidence_dir),
            )
            payload = json.dumps(
                {
                    "session_id": "loaded-receipt-session",
                    "hook_event_name": "PostToolUse",
                    "tool_name": "exec_command",
                    "tool_input": {"cmd": "pwd"},
                }
            )
            code, out, err = run_with_input([sys.executable, str(HARNESS_OBSERVER)], payload, env=env)
            require(code == 0 and json.loads(out) == {}, f"observer receipt run failed: {err or out}")
            receipt_path = codex_home / "harness" / "loaded-receipt.json"
            require(receipt_path.is_file(), "observer must write loaded receipt")
            require(receipt_path.stat().st_mode & 0o777 == 0o600, "loaded receipt mode must be 0600")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            require(
                set(receipt)
                == {"schema_version", "hook_path", "self_digest", "session_id", "event_kind", "written_at"},
                "loaded receipt fields mismatch",
            )
            require(receipt["schema_version"] == 1, "loaded receipt schema mismatch")
            require(receipt["hook_path"] == str(HARNESS_OBSERVER.resolve()), "loaded receipt hook path mismatch")
            require(
                receipt["self_digest"] == hashlib.sha256(HARNESS_OBSERVER.read_bytes()).hexdigest(),
                "loaded receipt self digest mismatch",
            )
            require(receipt["session_id"] == "loaded-receipt-session", "loaded receipt session mismatch")
            require(receipt["event_kind"] == "PostToolUse", "loaded receipt event kind mismatch")
            written_at = dt.datetime.fromisoformat(receipt["written_at"].replace("Z", "+00:00"))
            require(written_at.tzinfo is not None, "loaded receipt timestamp must be timezone-aware")

            blocked_home = tmp_path / "blocked-home"
            blocked_home.write_text("not a directory", encoding="utf-8")
            failure_env = env.copy()
            failure_env["CODEX_HOME"] = str(blocked_home)
            failure_env["CODEX_HARNESS_EVIDENCE_DIR"] = str(tmp_path / "failure-evidence")
            code, out, err = run_with_input([sys.executable, str(HARNESS_OBSERVER)], payload, env=failure_env)
            require(code == 0 and json.loads(out) == {}, "receipt write failure must not block observer")
            require(list((tmp_path / "failure-evidence").glob("*.jsonl")), "receipt failure must preserve evidence")

    def test_harness_observer_evidence_minimization_matrix(self):
        sensitive_command = "PHASE0A_SENSITIVE_FIXTURE_DO_NOT_PERSIST"
        long_command = "printf '" + ("x" * 400) + "'"
        long_output = "y" * 600
        oversized_command = "x" * (1024 * 1024 + 1)
        shared_command = "python3 test_runner.py --observer-fixture"
        cases = [
            {"name": "default", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": long_command}, "key_output": long_output})]},
            {"name": "sensitive", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": sensitive_command}})]},
            {"name": "oversized", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": oversized_command}})]},
            {"name": "raw", "raw": True, "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": long_command}})]},
            {"name": "stable_hash", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": shared_command}})] * 2},
            {"name": "permissions", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": "pwd"}})]},
            {"name": "fail_safe", "payloads": ["{bad json", ""]},
        ]

        host_secret = "HOST_OUTPUT_FIXTURE_DO_NOT_PERSIST"
        cases += [
            # Shapes measured on Codex CLI 0.172.0: the shell result is the output text
            # in tool_response, with no exit status anywhere in the payload.
            {"name": "host_shell", "payloads": [json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                                             "tool_input": {"command": "sh -c 'echo x; exit 3'"},
                                                             "tool_response": host_secret + "\n"})]},
            {"name": "host_mcp", "payloads": [json.dumps({"hook_event_name": "PostToolUse", "tool_name": "mcp__a__b",
                                                           "tool_input": {}, "tool_response": {"content": [{"text": host_secret}]}})]},
            {"name": "explicit_exit", "payloads": [json.dumps({"tool_name": "exec_command", "tool_input": {"cmd": "false"},
                                                                "exit_code": 2, "key_output": "boom"})]},
        ]

        for case in cases:
            with tempfile.TemporaryDirectory() as tmp:
                evidence_dir = Path(tmp) / "evidence"
                env = os.environ.copy()
                env["CODEX_HARNESS_EVIDENCE_DIR"] = str(evidence_dir)
                env.pop("CODEX_HARNESS_EVIDENCE_RAW", None)
                if case.get("raw"):
                    env["CODEX_HARNESS_EVIDENCE_RAW"] = "1"

                for payload in case["payloads"]:
                    code, out, err = run_with_input([sys.executable, str(HARNESS_OBSERVER)], payload, env=env)
                    require(code == 0, f"observer {case['name']} case should exit 0: {err or out}")
                    require(json.loads(out) == {}, f"observer {case['name']} case should return an empty hook response")
                    require("Traceback" not in err, f"observer {case['name']} case must not emit a traceback")

                evidence_files = sorted(evidence_dir.glob("*.jsonl"))
                require(evidence_files, f"observer {case['name']} case should write evidence")
                evidence_text = "".join(path.read_text(encoding="utf-8") for path in evidence_files)
                lines = [line for line in evidence_text.splitlines() if line]
                events = [json.loads(line) for line in lines]

                if case["name"] == "default":
                    require(long_command not in evidence_text, "raw command found in evidence")
                    require("command" not in events[-1], "default evidence must not retain the command field")
                    require(events[-1].get("command_present") is True, "missing command_present")
                    require(events[-1].get("command_length") == len(long_command), "missing command_length")
                    require(
                        events[-1].get("command_sha256_prefix") == hashlib.sha256(long_command.encode()).hexdigest()[:12],
                        "missing command_sha256_prefix",
                    )
                    require(events[-1].get("key_output") == long_output[:500], "key_output cap mismatch")
                    require(events[-1].get("output_length") == len(long_output), "missing output_length")
                    require(
                        events[-1].get("output_sha256_prefix") == hashlib.sha256(long_output.encode()).hexdigest()[:12],
                        "missing output_sha256_prefix",
                    )
                elif case["name"] == "sensitive":
                    require(sensitive_command not in evidence_text, "sensitive command found in evidence")
                elif case["name"] in {"host_shell", "host_mcp"}:
                    event = events[-1]
                    require(host_secret not in evidence_text, "host tool output must not be stored as text")
                    require(event.get("output_source") == "tool_response" and event.get("output_length", 0) > len(host_secret) - 1
                            and event.get("key_output") == "", f"host output must be recorded by length and hash only: {event}")
                    require("exit_code" not in event and event.get("exit_code_observed") is False,
                            f"an exit status the host did not pass must not be recorded as 0: {event}")
                elif case["name"] == "explicit_exit":
                    require(events[-1].get("exit_code") == 2 and events[-1].get("exit_code_observed") is True
                            and events[-1].get("key_output") == "boom" and events[-1].get("output_source") == "payload",
                            f"an exit status and key output passed on purpose are kept: {events[-1]}")
                elif case["name"] == "oversized":
                    require(all(len(line.encode("utf-8")) <= 8 * 1024 for line in lines), "record exceeds cap")
                    require(events[-1].get("truncated") is True, "oversized record must be marked truncated")
                elif case["name"] == "raw":
                    require(events[-1].get("raw_capture") is True, "raw debug capture must be auditable")
                    require(events[-1].get("command_head") == long_command[:200], "raw command head mismatch")
                    require(len(events[-1]["command_head"]) <= 200, "raw command head exceeds cap")
                elif case["name"] == "stable_hash":
                    require(len(events) == 2, "stable hash case should write two events")
                    require(
                        events[0].get("command_sha256_prefix") == events[1].get("command_sha256_prefix"),
                        "same command must keep a stable hash prefix",
                    )
                elif case["name"] == "permissions":
                    require(evidence_dir.stat().st_mode & 0o777 == 0o700, "evidence directory mode must be 0700")
                    require(evidence_files[-1].stat().st_mode & 0o777 == 0o600, "evidence file mode must be 0600")
                    with evidence_files[-1].open("r+b") as handle:
                        handle.seek(32 * 1024 * 1024 - 1)
                        handle.write(b"\0")
                    code, out, err = run_with_input(
                        [sys.executable, str(HARNESS_OBSERVER)], case["payloads"][0], env=env
                    )
                    require(code == 0 and json.loads(out) == {}, f"observer rotation case failed: {err or out}")
                    require(list(evidence_dir.glob("????-??-??.1.jsonl")), "full daily evidence file should rotate")

    def test_session_bearing_hook(self):
        hooks = load_source_hooks()
        session_commands = [
            hook["command"]
            for group in hooks["hooks"]["SessionStart"]
            for hook in group.get("hooks", [])
        ]
        require(
            "/usr/bin/python3 ~/.codex/hooks/session_bearing.py" in session_commands,
            "SessionStart chain should register session_bearing.py",
        )
        source = SESSION_BEARING.read_text(encoding="utf-8")
        require("BUDGET_SECONDS = 0.18" in source, "session bearing should keep an explicit sub-200ms budget")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            scripts_dir = repo / "scripts"
            scripts_dir.mkdir(parents=True)
            code, out, err = run(["git", "init", str(repo)])
            require(code == 0, f"session bearing fixture git init failed: {err or out}")
            recover = scripts_dir / "harness_recover.py"

            write(
                recover,
                "import json\n"
                "print(json.dumps({'phase': 'validation', 'next_safe_task': 'run gate', "
                "'boundary_verdict': 'safe', 'dirty_status': 'clean'}))\n",
            )
            bearing_home = Path(tmp) / "codex-home"
            (bearing_home / "harness").mkdir(parents=True)
            bearing_env = {**os.environ, "CODEX_HOME": str(bearing_home)}
            bearing_receipt = bearing_home / "harness" / "bearing-receipt.json"
            started = time.monotonic()
            code, out, err = run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=bearing_env)
            elapsed = time.monotonic() - started
            require(code == 0, f"session bearing injection failed: {err or out}")
            receipt = json.loads(bearing_receipt.read_text(encoding="utf-8"))
            require(receipt["last_outcome"] == "delivered" and receipt["runs"] == 1 and receipt["misses"] == 0,
                    f"a delivered bearing must be recorded in the receipt: {receipt}")
            require(elapsed < 1.0, f"session bearing should stay bounded, elapsed={elapsed:.3f}s")
            response = json.loads(out)
            require(response["continue"] is True, "session bearing must not block SessionStart")
            hook_output = response["hookSpecificOutput"]
            require(hook_output["hookEventName"] == "SessionStart", "session bearing hook event shape mismatch")
            context = hook_output["additionalContext"]
            for expected in ['helper_phase="validation"', 'next_safe_task="run gate"', 'boundary_verdict="safe"', 'dirty_status="clean"']:
                require(expected in context, f"session bearing context missing {expected}")

            write(
                recover,
                "import json, sys\n"
                "if '--boundary' in sys.argv:\n"
                "    print('error: unrecognized arguments: --boundary', file=sys.stderr)\n"
                "    raise SystemExit(2)\n"
                "print(json.dumps({'phase': 'development', 'next_safe_task': 'continue safely', "
                "'dirty_status': 'dirty'}))\n",
            )
            code, out, err = run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=bearing_env)
            require(code == 0, f"degraded session bearing should succeed: {err or out}")
            degraded_context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            for expected in ['helper_phase="development"', 'next_safe_task="continue safely"', 'dirty_status="dirty"']:
                require(expected + " [helper, time unknown]" in degraded_context, f"session bearing context missing {expected}")
            require("boundary_verdict=" not in degraded_context, "omit missing legacy helper keys")

            write(
                recover,
                "import json, sys\n"
                "if '--bearing' not in sys.argv:\n"
                "    raise SystemExit(3)\n"
                "print(json.dumps({'phase': 'ship', 'next_safe_task': 'fast path', "
                "'boundary_verdict': 'safe', 'dirty_status': 'clean'}))\n",
            )
            code, out, err = run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=bearing_env)
            require(code == 0 and 'next_safe_task="fast path" [helper, time unknown]' in json.loads(out)["hookSpecificOutput"]["additionalContext"],
                    f"session bearing must ask the recovery helper for the bounded --bearing path first: {err or out}")

            write(recover, "import time\ntime.sleep(1)\n")
            code, out, err = run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=bearing_env)
            require(code == 0, f"failed session bearing must leave SessionStart unaffected: {err or out}")
            require(out == "" and err == "", "session bearing failures must be silent")
            receipt = json.loads(bearing_receipt.read_text(encoding="utf-8"))
            require(receipt["last_outcome"] == "timeout" and receipt["misses"] == 1
                    and receipt["last_miss_outcome"] == "timeout" and receipt["delivered"] == 3,
                    f"a bearing that timed out must leave a miss in the receipt: {receipt}")

            write(recover, "raise SystemExit(4)\n")
            run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}), env=bearing_env)
            receipt = json.loads(bearing_receipt.read_text(encoding="utf-8"))
            require(receipt["last_outcome"] == "recover_failed" and receipt["misses"] == 2,
                    f"a failing recovery helper must be recorded as a miss: {receipt}")

            outside = Path(tmp) / "outside"
            outside.mkdir()
            runs_before = receipt["runs"]
            run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(outside)}), env=bearing_env)
            require(json.loads(bearing_receipt.read_text(encoding="utf-8"))["runs"] == runs_before,
                    "a session outside any repository must not touch the bearing receipt")

            no_harness_home = Path(tmp) / "bare-home"
            no_harness_home.mkdir()
            write(recover, "import time\ntime.sleep(1)\n")
            code, out, err = run_with_input([sys.executable, str(SESSION_BEARING)], json.dumps({"cwd": str(repo)}),
                                            env={**os.environ, "CODEX_HOME": str(no_harness_home)})
            require(code == 0 and out == "" and err == "" and not (no_harness_home / "harness").exists(),
                    "session bearing must not create the harness directory to write its receipt")


if __name__ == "__main__":
    unittest.main()
