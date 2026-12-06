from __future__ import annotations

import importlib.util
import json
import os
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import ROOT, require, run, run_with_input, write
from _codex_support import HARNESS_GUARD, SESSION_BEARING, _harness_guard_test_env


class CodexPerformanceTest(unittest.TestCase):
    def test_canonical_harness_hook_performance_budgets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = _harness_guard_test_env(tmp_path)
            empty_guard = tmp_path / "empty-harness_guard.py"
            empty_guard.write_text(
                "import json\n"
                "import sys\n"
                "json.load(sys.stdin)\n"
                "json.dump({}, sys.stdout, ensure_ascii=False)\n"
                "sys.stdout.write('\\n')\n",
                encoding="utf-8",
            )
            codex_home = Path(env["CODEX_HOME"])
            repo = tmp_path / "workspace"
            repo.mkdir()
            hardlink_source = codex_home / "hooks.json"
            hardlink_source.write_text("fixture\n", encoding="utf-8")
            hardlink_alias = repo / "hardlink-hooks.json"
            os.link(hardlink_source, hardlink_alias)
            payloads = {
                "no_match": json.dumps(
                    {
                        "tool_name": "write",
                        "cwd": str(repo),
                        "tool_input": {"path": str(repo / "README.md"), "content": "fixture"},
                    }
                ),
                "hd02_deny": json.dumps(
                    {
                        "tool_name": "write",
                        "cwd": str(repo),
                        "tool_input": {"path": str(codex_home / "hooks.json"), "content": "fixture"},
                    }
                ),
                "hardlink_deny": json.dumps(
                    {
                        "tool_name": "write",
                        "cwd": str(repo),
                        "tool_input": {"path": str(hardlink_alias), "content": "fixture"},
                    }
                ),
            }

            def summarize(timings):
                require(timings, "performance measurements must retain samples")
                ordered = sorted(timings)
                p95_index = max(0, (len(ordered) * 95 + 99) // 100 - 1)
                p99_index = max(0, (len(ordered) * 99 + 99) // 100 - 1)
                return {
                    "worst_seconds": max(ordered),
                    "median_seconds": statistics.median(ordered),
                    "p95_seconds": ordered[p95_index],
                    "p99_seconds": ordered[p99_index],
                }

            def sample(command, payload, expected_block, expected_reason=None):
                started = time.perf_counter()
                code, out, err = run_with_input(command, payload, env=env)
                elapsed = time.perf_counter() - started
                require(code == 0, f"performance fixture failed: {err or out}")
                if expected_block is not None:
                    result = json.loads(out)
                    require((result.get("decision") == "block") is expected_block, f"unexpected fixture result: {result}")
                    if expected_reason is not None:
                        require(result.get("reason") == f"[harness] {expected_reason}", f"unexpected fixture reason: {result}")
                return elapsed

            def measure_interleaved(payload, expected_block, expected_reason, iterations):
                commands = {
                    "candidate": ([sys.executable, str(HARNESS_GUARD)], expected_block, expected_reason),
                    "empty": ([sys.executable, str(empty_guard)], False, None),
                }
                timings = {name: [] for name in commands}
                order = tuple(commands)
                for iteration in range(iterations):
                    rotated = order[iteration % len(order) :] + order[: iteration % len(order)]
                    for name in rotated:
                        command, expected, reason = commands[name]
                        timings[name].append(sample(command, payload, expected, reason))
                return {name: summarize(samples) for name, samples in timings.items()}

            guard_spec = importlib.util.spec_from_file_location("harness_guard_performance", HARNESS_GUARD)
            require(guard_spec and guard_spec.loader, "candidate Guard decision seam must be importable")
            guard_module = importlib.util.module_from_spec(guard_spec)
            old_codex_home = os.environ.get("CODEX_HOME")
            os.environ["CODEX_HOME"] = env["CODEX_HOME"]
            try:
                guard_spec.loader.exec_module(guard_module)
            finally:
                if old_codex_home is None:
                    os.environ.pop("CODEX_HOME", None)
                else:
                    os.environ["CODEX_HOME"] = old_codex_home

            def measure_in_process(payload, expected_block, expected_reason, iterations=1000):
                timings = []
                for _ in range(iterations):
                    started = time.perf_counter()
                    result = guard_module.decision(payload)
                    timings.append(time.perf_counter() - started)
                    require((result.get("decision") == "block") is expected_block, f"unexpected in-process result: {result}")
                    if expected_reason is not None:
                        require(result.get("reason") == f"[harness] {expected_reason}", f"unexpected in-process reason: {result}")
                return summarize(timings)

            receipts = {}
            fixture_contracts = {
                "no_match": (False, None),
                "hd02_deny": (True, "active_control_plane_mutation"),
                "hardlink_deny": (True, "active_control_plane_mutation"),
            }
            for name, (expected_block, expected_reason) in fixture_contracts.items():
                runs = measure_interleaved(payloads[name], expected_block, expected_reason, 90)
                in_process = measure_in_process(json.loads(payloads[name]), expected_block, expected_reason)
                receipt = {
                    **runs["candidate"],
                    "empty_median_seconds": runs["empty"]["median_seconds"],
                    "empty_p95_seconds": runs["empty"]["p95_seconds"],
                    "median_overhead_seconds": runs["candidate"]["median_seconds"]
                    - runs["empty"]["median_seconds"],
                    "p95_overhead_seconds": runs["candidate"]["p95_seconds"]
                    - runs["empty"]["p95_seconds"],
                    "in_process_p95_seconds": in_process["p95_seconds"],
                    "in_process_p99_seconds": in_process["p99_seconds"],
                    "in_process_worst_seconds": in_process["worst_seconds"],
                    "behavior_reason": expected_reason or "no_match",
                }
                # The process overhead is Python start-up and compile time, so it grows
                # and shrinks with the machine. It is therefore judged against the empty
                # hook measured in the same interleaved run, not against a fixed time:
                # a fixed 0.010s passed or failed with the CI runner that took the job
                # (measured: ratio 0.46 to 0.60 over 15 runs, empty hook 13 to 21 ms).
                # The ratio still moves with the runner and with the size of the Guard
                # file: Python compiles a script that it runs on every start, and does
                # not cache it. GitHub Ubuntu runners gave 0.62 to 0.77 over 40 runs on
                # the builds of v0.5.x and v0.6.0 (SHI-704); compiling the 53 KB Guard
                # file takes about 7 ms on a desktop Mac. The bound is one empty Python
                # start: a Guard whose own work doubles is still over it.
                receipt["median_overhead_ratio"] = receipt["median_overhead_seconds"] / receipt["empty_median_seconds"]
                receipt["p95_overhead_ratio"] = receipt["p95_overhead_seconds"] / receipt["empty_median_seconds"]
                receipts[name] = receipt
                require(receipt["median_overhead_ratio"] <= 1.0,
                        f"{name} median overhead exceeded 1.0 of the empty hook: the Guard itself got slower: {receipt}")
                # Five of the 90 samples decide a p95, so a pause of a shared machine can
                # put it over the line with an unchanged Guard (observed on Ubuntu runners:
                # 2.47 while the median ratio was 0.58; 1.62 and 2.08 in a second run). A
                # slower Guard is over the line on every run: measure up to three runs and
                # judge the best one.
                p95_runs = [receipt["p95_overhead_ratio"]]
                while min(p95_runs) > 1.5 and len(p95_runs) < 3:
                    again = measure_interleaved(payloads[name], expected_block, expected_reason, 90)
                    p95_runs.append((again["candidate"]["p95_seconds"] - again["empty"]["p95_seconds"]) / again["empty"]["median_seconds"])
                receipt["p95_overhead_ratio_runs"] = p95_runs
                receipt["p95_overhead_ratio"] = min(p95_runs)
                require(receipt["p95_overhead_ratio"] <= 1.5, f"{name} p95 overhead exceeded 1.5 of the empty hook in {len(p95_runs)} runs: {receipt}")
                # The decision alone, without process start-up. It is judged against the
                # empty hook of the same run for the same reason: a fixed 0.001s failed on
                # a slow macOS runner (0.00105s, empty hook 35 ms) with an unchanged Guard.
                # Measured ratio: 0.012 on a desktop Mac, 0.030 on that runner.
                receipt["in_process_p95_ratio"] = receipt["in_process_p95_seconds"] / receipt["empty_median_seconds"]
                require(receipt["in_process_p95_ratio"] <= 0.10,
                        f"{name} in-process p95 exceeded 0.10 of the empty hook: the decision itself got slower: {receipt}")
                # The absolute worst of 1000 in-process samples is dominated by whatever
                # single scheduler or GC pause the host happens to take during the loop
                # (0.2s has been observed on an idle 2-vCPU box); the budget therefore
                # binds p99, and the worst sample stays in the receipt as evidence.
                require(receipt["in_process_p99_seconds"] <= 0.010, f"{name} in-process p99 exceeded 0.010s: {receipt}")

            no_match = receipts["no_match"]
            for field in (
                "empty_median_seconds",
                "empty_p95_seconds",
                "median_overhead_seconds",
                "p95_overhead_seconds",
                "in_process_p95_seconds",
                "in_process_worst_seconds",
            ):
                require(field in no_match, f"no_match attributable performance receipt missing {field}: {no_match}")
            for name in ("hd02_deny", "hardlink_deny"):
                receipt = receipts[name]
                for field in (
                    "empty_median_seconds",
                    "empty_p95_seconds",
                    "median_overhead_seconds",
                    "p95_overhead_seconds",
                    "in_process_p95_seconds",
                    "in_process_worst_seconds",
                    "behavior_reason",
                ):
                    require(field in receipt, f"{name} attributable performance receipt missing {field}: {receipt}")

            outside = tmp_path / "outside"
            outside.mkdir()
            bearing_payload = json.dumps({"cwd": str(outside)})
            # One start is judged by its best of three: a single start took 0.21 s on a
            # shared macOS runner while the others of the same job took under 0.1 s
            # (SHI-704). A slower hook is over the budget on every start.
            bearing_runs = []
            while len(bearing_runs) < 3 and (not bearing_runs or min(bearing_runs) > 0.18):
                started = time.perf_counter()
                code, _, err = run_with_input([sys.executable, str(SESSION_BEARING)], bearing_payload, env=env)
                bearing_runs.append(time.perf_counter() - started)
                require(code == 0, f"SessionStart failed: {err}")
            require(min(bearing_runs) <= 0.18, f"SessionStart exceeded 0.18s in {len(bearing_runs)} starts: {bearing_runs}")
            receipts["SessionStart"] = {"seconds": min(bearing_runs), "runs": bearing_runs}


if __name__ == "__main__":
    unittest.main()
