from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _support import require, run, run_with_input, write
from _codex_support import CODEX, CODEX_TASK, TASK_STATE, _marker_transcript_path, _write_marker_transcript


class CodexTaskTest(unittest.TestCase):
    def test_codex_task_group_grant_check(self):
        """A group grant lives in the owner's message of one session; governed refuses it; Level 2 and merge never group."""
        codex_task = CODEX / "bin" / "codex-task"
        registry = json.loads((CODEX / "runtime" / "action-registry.json").read_text(encoding="utf-8"))
        actions = {item["id"]: item for item in registry["actions"]}
        for item in registry["actions"]:
            require(item["level"] in (0, 1, 2) and isinstance(item["groupable"], bool), f"action entry malformed: {item}")
            require(not item["groupable"] or item["level"] == 1, f"only Level 1 actions may be groupable: {item}")
            require(item["level"] == 0 or item.get("enforcement"), f"every Level 1 and 2 action names its enforcement point: {item}")
            require(item.get("enforcement") != "none" or item.get("accepted"), f"an action without an enforcement point needs an acceptance note: {item}")
        for name, group in registry["groups"].items():
            require(all(actions[action]["groupable"] for action in group["actions"]), f"group {name} holds a non-groupable action")
        require(actions["merge_to_main"]["level"] == 1 and not actions["merge_to_main"]["groupable"], "merging into main stays Level 1 and never groups")
        require(actions["push_main_direct"]["level"] == 2 and actions["rewrite_main_history"]["level"] == 2, "a direct push to main and a history rewrite are Level 2")

        session = "0f0e0d0c-0b0a-4909-8807-060504030201"
        other_session = "1f0e0d0c-0b0a-4909-8807-060504030201"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / ".codex"
            workspace = tmp_path / "workspace"
            (workspace / ".git").mkdir(parents=True)
            env = dict(os.environ, CODEX_HOME=str(home))
            env.pop("CODEX_SESSION_ID", None)

            def check(action, session_id=session, cwd=workspace):
                return run([sys.executable, str(codex_task), "grant-check", action, "--session-id", session_id], cwd=cwd, env=env)

            def transcript(session_id, messages, cwd=workspace):
                _write_marker_transcript(_marker_transcript_path(home, session_id), session_id=session_id, cwd=cwd, messages=messages)

            code, out, _ = check("push_feature_branch")
            require(code == 3 and "reason=NO_TRANSCRIPT" in out, f"no transcript means no grant: {out}")
            transcript(session, [("please work on the parser", True)])
            code, out, _ = check("push_feature_branch")
            require(code == 3 and "reason=NO_GROUP_GRANT" in out, f"a session without a grant line grants nothing: {out}")

            transcript(session, [("做这张票\n成组授权: feature_delivery", True)])
            code, out, _ = check("push_feature_branch")
            require(code == 0 and "group=feature_delivery" in out, f"the owner's grant line must grant the group: {out}")
            code, out, _ = check("open_pull_request")
            require(code == 0, f"the group covers opening a PR: {out}")
            audit = [json.loads(line) for line in (home / "task-state" / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
            require([record["action"] for record in audit if record["event"] == "group_grant_use"] == ["push_feature_branch", "open_pull_request"]
                    and audit[-1]["session_id"] == session, f"each use of a grant is audited: {audit}")
            for action, why in (("merge_to_main", "ACTION_NOT_GROUPABLE"), ("push_main_direct", "LEVEL_2_NEVER_GROUPED")):
                code, out, _ = check(action)
                require(code == 3 and f"reason={why}" in out, f"{action} must never be granted by a group: {out}")
            code, out, _ = check("local_commit")
            require(code == 0 and "not required" in out, f"Level 0 needs no grant: {out}")
            code, out, err = check("deploy_everything")
            require(code == 2 and "unknown action" in err, f"an unknown action is an input error: {err}")

            code, out, _ = check("push_feature_branch", session_id=other_session)
            require(code == 3 and "reason=NO_TRANSCRIPT" in out, f"a grant does not carry into another session: {out}")
            transcript(other_session, [("成组授权: feature_delivery", False)])
            code, out, _ = check("push_feature_branch", session_id=other_session)
            require(code == 3 and "reason=NO_GROUP_GRANT" in out, f"text the host did not confirm as the owner's does not grant: {out}")
            elsewhere = tmp_path / "elsewhere"
            (elsewhere / ".git").mkdir(parents=True)
            code, out, _ = check("push_feature_branch", cwd=elsewhere)
            require(code == 3 and "reason=ROOT_REPO_MISMATCH" in out, f"a grant is bound to the session's repository: {out}")

            code, out, err = run([sys.executable, str(codex_task), "profile", "governed", "--reason", "TEST", "--ttl", "10m"], cwd=workspace, env=env)
            require(code == 0, err or out)
            code, out, _ = check("push_feature_branch")
            require(code == 3 and "reason=GOVERNED_FORBIDS_GROUP_GRANT" in out, f"the governed profile allows no group grant: {out}")
            run([sys.executable, str(codex_task), "profile", "light", "--reason", "TEST"], cwd=workspace, env=env)

            transcript(session, [("成组授权: feature_delivery", True), ("改主意了\n成组授权: none", True)])
            code, out, _ = check("push_feature_branch")
            require(code == 3 and "reason=GROUP_GRANT_WITHDRAWN" in out, f"the last grant line wins and none withdraws: {out}")

    def test_task_state_non_git_workspace_and_host_wrappers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            codex_home = tmp_path / ".codex"
            plain = tmp_path / "Job Application"
            other = tmp_path / "Other"
            plain.mkdir()
            other.mkdir()
            session_id = "00000000-0000-4000-8000-000000000031"
            transcript = _marker_transcript_path(codex_home, session_id)
            wrapped = (
                "<recommended_plugins>\nplugin-a\n</recommended_plugins>\n\n"
                "task-mode: implementation\n\nplease implement"
            )
            _write_marker_transcript(
                transcript,
                session_id=session_id,
                cwd=plain,
                messages=[(wrapped, True)],
            )
            spec = importlib.util.spec_from_file_location("task_state_non_git", TASK_STATE)
            require(spec and spec.loader, "task_state must be importable")
            module = importlib.util.module_from_spec(spec)
            old_home = os.environ.get("CODEX_HOME")
            os.environ["CODEX_HOME"] = str(codex_home)
            try:
                spec.loader.exec_module(module)
                policy = {"phases": {"development": {}}}
                payload = {"session_id": session_id, "transcript_path": str(transcript), "cwd": str(plain)}
                require(
                    module.resolve_declared_phase(payload, policy) == ("development", "DECLARED"),
                    "same canonical non-Git workspace must accept a marker after host wrappers",
                )
                payload["cwd"] = str(other)
                require(
                    module.resolve_declared_phase(payload, policy) == (None, "ROOT_WORKSPACE_MISMATCH"),
                    "different non-Git workspaces must fail closed",
                )
            finally:
                if old_home is None:
                    os.environ.pop("CODEX_HOME", None)
                else:
                    os.environ["CODEX_HOME"] = old_home

    def test_codex_task_declare_revoke_and_admin_allowlist(self):
        require(CODEX_TASK.is_file(), "canonical codex-task CLI must exist")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            codex_home = tmp_path / ".codex"
            workspace = tmp_path / "workspace"
            workspace.mkdir()
            env = os.environ.copy()
            env["CODEX_HOME"] = str(codex_home)

            code, out, err = run(
                [sys.executable, str(CODEX_TASK), "declare", "implementation", "--reason", "MCE-20260810", "--ttl", "8h"],
                cwd=workspace,
                env=env,
            )
            require(code == 0, f"declare must succeed: {err or out}")
            state_files = list((codex_home / "task-state").glob("*.json"))
            require(len(state_files) == 1, "declare must write one workspace-bound state file")
            record = json.loads(state_files[0].read_text(encoding="utf-8"))
            require(record.get("phase") == "development", "implementation alias must resolve to development")
            require(record.get("reason") == "MCE-20260810", "reason code must be recorded exactly")

            code, out, err = run(
                [sys.executable, str(CODEX_TASK), "revoke", "--reason", "MCE-20260810-done"], cwd=workspace, env=env
            )
            require(code == 0, f"revoke must succeed: {err or out}")
            require(not state_files[0].exists(), "revoke must remove the workspace declaration")
            audit = (codex_home / "task-state" / "audit.jsonl").read_text(encoding="utf-8")
            require('"event": "declare"' in audit and '"event": "revoke"' in audit, "declare and revoke must be audited")

            for reason in ("contains space", "x" * 65, ""):
                code, _, _ = run(
                    [sys.executable, str(CODEX_TASK), "declare", "implementation", "--reason", reason],
                    cwd=workspace,
                    env=env,
                )
                require(code != 0, f"invalid reason code must fail: {reason!r}")


if __name__ == "__main__":
    unittest.main()
