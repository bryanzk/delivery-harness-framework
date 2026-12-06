#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


READ_ONLY_ROLES = {"planner", "reviewer", "security", "qa"}
WRITE_ROLES = {"worker"}
VALID_ROLES = READ_ONLY_ROLES | WRITE_ROLES
TASK_DEMAND_LEVELS = {"low", "medium", "high"}
TASK_DEMAND_FIELDS = ["level", "L", "H_tool", "S_state", "N_obs"]
GREEN_GATE_SCOPES = {"worker", "integrator"}
GREEN_GATE_REQUIRED_FIELDS = ["gate_scope", "command", "rationale"]
PROTECTED_INTEGRATOR_SURFACES = {"docs/harness-state.md"}
BRIEF_STRING_FIELDS = [
    "category",
    "summary",
    "current_behavior",
    "desired_behavior",
]
BRIEF_LIST_FIELDS = [
    "key_interfaces",
    "acceptance_criteria",
    "out_of_scope",
]
MODEL_TIERS = {"explorer", "reviewer", "worker", "custom"}
CONTEXT_LIST_FIELDS = ["allowed_skills", "allowed_mcp", "upstream_inputs"]


def git_root() -> Path:
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    if proc.returncode == 0:
        return Path(proc.stdout.strip()).resolve()
    return Path.cwd().resolve()


def is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def normalize_write_path(value: Any, repo_root: Path, agent_id: str, errors: list[str]) -> str | None:
    if not isinstance(value, str):
        errors.append(f"ERROR[path_type] agent={agent_id}: write_set entry must be a string")
        return None
    raw = value.strip()
    if not raw:
        errors.append(f"ERROR[path_empty] agent={agent_id}: write_set entry is empty")
        return None

    path = Path(raw).expanduser()
    if ".." in path.parts:
        errors.append(f"ERROR[path_traversal] agent={agent_id} path={raw}: '..' is not allowed")
        return None
    resolved = path.resolve(strict=False) if path.is_absolute() else (repo_root / path).resolve(strict=False)
    if not is_relative_to(resolved, repo_root):
        errors.append(f"ERROR[path_outside_repo] agent={agent_id} path={raw}: write_set must stay inside {repo_root}")
        return None
    return resolved.relative_to(repo_root).as_posix()


def paths_overlap(left: str, right: str) -> bool:
    left_path = Path(left)
    right_path = Path(right)
    return left == right or left_path in right_path.parents or right_path in left_path.parents


def validate_brief(agent: dict[str, Any], agent_id: str, errors: list[str]) -> dict[str, Any] | None:
    if "brief" not in agent:
        return None

    brief = agent.get("brief")
    if not isinstance(brief, dict):
        errors.append(f"ERROR[brief_type] agent={agent_id}: brief must be an object")
        return None

    normalized: dict[str, Any] = {}
    for field in BRIEF_STRING_FIELDS:
        value = brief.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"ERROR[brief_{field}] agent={agent_id}: brief.{field} is required")
        else:
            normalized[field] = value.strip()

    for field in BRIEF_LIST_FIELDS:
        value = brief.get(field)
        if not isinstance(value, list) or not value:
            errors.append(f"ERROR[brief_{field}] agent={agent_id}: brief.{field} must be a non-empty list")
            continue
        cleaned: list[str] = []
        for index, item in enumerate(value):
            if not isinstance(item, str) or not item.strip():
                errors.append(
                    f"ERROR[brief_{field}] agent={agent_id}: brief.{field}[{index}] must be a non-empty string"
                )
            else:
                cleaned.append(item.strip())
        if cleaned:
            normalized[field] = cleaned

    return normalized


def non_empty_string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def context_string_list(
    policy: dict[str, Any], field: str, agent_id: str, errors: list[str]
) -> list[str]:
    value = policy.get(field, [])
    if not isinstance(value, list):
        errors.append(f"ERROR[context_policy_{field}] agent={agent_id}: context_policy.{field} must be a list")
        return []
    cleaned: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            errors.append(
                f"ERROR[context_policy_{field}] agent={agent_id}: "
                f"context_policy.{field}[{index}] must be a non-empty string"
            )
        else:
            cleaned.append(item.strip())
    return cleaned


def validate_context_policy(
    agent: dict[str, Any],
    agent_id: str,
    role: str,
    upstream_skills: set[str],
    errors: list[str],
) -> dict[str, Any] | None:
    policy = agent.get("context_policy")
    if not isinstance(policy, dict):
        errors.append(f"ERROR[context_policy_missing] agent={agent_id}: context_policy must be an object")
        return None

    normalized: dict[str, Any] = {}
    fork_turns = policy.get("fork_turns")
    valid_fork = (isinstance(fork_turns, str) and fork_turns in {"none", "all"}) or (
        isinstance(fork_turns, int) and not isinstance(fork_turns, bool) and fork_turns > 0
    )
    if not valid_fork:
        errors.append(
            f"ERROR[context_policy_fork] agent={agent_id}: "
            "context_policy.fork_turns must be none, all, or a positive integer"
        )
    else:
        normalized["fork_turns"] = fork_turns

    reason = non_empty_string(policy.get("reason"))
    if role in READ_ONLY_ROLES and valid_fork and fork_turns != "none":
        errors.append(f"ERROR[context_policy_fork] agent={agent_id}: {role} must use fork_turns=none")
    if role == "worker":
        if fork_turns == "all" or (isinstance(fork_turns, int) and fork_turns > 3):
            errors.append(
                f"ERROR[context_policy_fork] agent={agent_id}: worker fork_turns must be none or an integer <= 3"
            )
        if valid_fork and fork_turns != "none" and not reason:
            errors.append(
                f"ERROR[context_policy_fork] agent={agent_id}: context_policy.reason is required when fork_turns != none"
            )
    if reason:
        normalized["reason"] = reason

    tier = non_empty_string(policy.get("model_tier"))
    if tier not in MODEL_TIERS:
        errors.append(
            f"ERROR[context_policy_tier] agent={agent_id}: context_policy.model_tier must be one of "
            f"{', '.join(sorted(MODEL_TIERS))}"
        )
    else:
        normalized["model_tier"] = tier
    if tier == "custom":
        model = non_empty_string(policy.get("model"))
        effort = non_empty_string(policy.get("model_reasoning_effort"))
        if not model or not effort:
            errors.append(
                f"ERROR[context_policy_tier] agent={agent_id}: custom model_tier requires model and model_reasoning_effort"
            )
        else:
            normalized["model"] = model
            normalized["model_reasoning_effort"] = effort

    for field in CONTEXT_LIST_FIELDS:
        normalized[field] = context_string_list(policy, field, agent_id, errors)
    overlap = upstream_skills.intersection(normalized["allowed_skills"])
    if normalized["upstream_inputs"] and overlap:
        errors.append(
            f"ERROR[context_policy_reload] agent={agent_id}: allowed_skills reload upstream skills: "
            f"{', '.join(sorted(overlap))}"
        )
    return normalized


def validate_task_demand(agent: dict[str, Any], agent_id: str, errors: list[str]) -> dict[str, str] | None:
    demand = agent.get("task_demand")
    if not isinstance(demand, dict):
        errors.append(f"ERROR[task_demand_missing] agent={agent_id}: task_demand must be an object")
        return None

    normalized: dict[str, str] = {}
    level = non_empty_string(demand.get("level"))
    if level not in TASK_DEMAND_LEVELS:
        errors.append(
            f"ERROR[task_demand_level] agent={agent_id}: task_demand.level must be one of "
            f"{', '.join(sorted(TASK_DEMAND_LEVELS))}"
        )
    elif level:
        normalized["level"] = level

    for field in TASK_DEMAND_FIELDS:
        if field == "level":
            continue
        value = non_empty_string(demand.get(field))
        if not value:
            errors.append(f"ERROR[task_demand_{field}] agent={agent_id}: task_demand.{field} is required")
        else:
            normalized[field] = value

    return normalized


def require_gate_field(gate: dict[str, Any], field: str, agent_id: str, code: str, errors: list[str]) -> str:
    value = non_empty_string(gate.get(field))
    if not value:
        errors.append(f"ERROR[{code}] agent={agent_id}: green_gate.{field} is required")
    return value


def validate_green_gate(
    agent: dict[str, Any],
    agent_id: str,
    demand: dict[str, str] | None,
    verification: str,
    errors: list[str],
) -> dict[str, str] | None:
    gate = agent.get("green_gate")
    if not isinstance(gate, dict):
        errors.append(f"ERROR[green_gate_missing] agent={agent_id}: green_gate must be an object")
        return None

    normalized: dict[str, str] = {}
    for field in GREEN_GATE_REQUIRED_FIELDS:
        value = require_gate_field(gate, field, agent_id, f"green_gate_{field}", errors)
        if value:
            normalized[field] = value

    gate_scope = normalized.get("gate_scope", "")
    if gate_scope and gate_scope not in GREEN_GATE_SCOPES:
        errors.append(
            f"ERROR[green_gate_scope] agent={agent_id}: green_gate.gate_scope must be one of "
            f"{', '.join(sorted(GREEN_GATE_SCOPES))}"
        )

    level = (demand or {}).get("level", "")
    focused = non_empty_string(gate.get("focused_gate_command"))
    if level in {"medium", "high"} and not focused:
        errors.append(
            f"ERROR[green_gate_{level}_focused_gate] agent={agent_id}: "
            "green_gate.focused_gate_command is required"
        )
    if focused:
        normalized["focused_gate_command"] = focused

    full_gate = non_empty_string(gate.get("full_gate_command"))
    new_probe = non_empty_string(gate.get("new_probe"))
    if level == "high":
        if not full_gate:
            errors.append(f"ERROR[green_gate_high_full_gate] agent={agent_id}: green_gate.full_gate_command is required")
        if not new_probe:
            errors.append(f"ERROR[green_gate_high_new_probe] agent={agent_id}: green_gate.new_probe is required")
    if full_gate:
        normalized["full_gate_command"] = full_gate
    if new_probe:
        normalized["new_probe"] = new_probe

    integrator_gate = non_empty_string(gate.get("integrator_gate_command"))
    if gate_scope == "worker":
        if verification and normalized.get("command") and verification != normalized["command"]:
            errors.append(
                f"ERROR[green_gate_command_mismatch] agent={agent_id}: "
                "verification_command must equal green_gate.command when gate_scope=worker"
            )
    elif gate_scope == "integrator":
        if not integrator_gate:
            errors.append(
                f"ERROR[green_gate_integrator_command] agent={agent_id}: "
                "green_gate.integrator_gate_command is required when gate_scope=integrator"
            )
        elif verification and verification != integrator_gate:
            errors.append(
                f"ERROR[green_gate_integrator_mismatch] agent={agent_id}: "
                "verification_command must equal green_gate.integrator_gate_command when gate_scope=integrator"
            )
    if integrator_gate:
        normalized["integrator_gate_command"] = integrator_gate

    return normalized


def validate_plan(plan: dict[str, Any], repo_root: Path) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    summary: list[dict[str, Any]] = []
    agents = plan.get("agents")
    if not isinstance(agents, list) or not agents:
        return ["ERROR[plan_agents]: plan must contain a non-empty agents[] list"], summary

    worker_paths: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    upstream_skills: set[str] = set()
    for index, agent in enumerate(agents):
        if not isinstance(agent, dict):
            errors.append(f"ERROR[agent_object] agent_index={index}: agent must be an object")
            continue
        agent_id = str(agent.get("id", "")).strip()
        if not agent_id:
            agent_id = f"<index:{index}>"
            errors.append(f"ERROR[agent_id] agent={agent_id}: id is required")
        elif agent_id in seen_ids:
            errors.append(f"ERROR[duplicate_agent_id] agent={agent_id}: id must be unique")
        seen_ids.add(agent_id)

        role = str(agent.get("role", "")).strip()
        scope = str(agent.get("scope", "")).strip()
        verification = str(agent.get("verification_command", "")).strip()
        write_set = agent.get("write_set")

        if role not in VALID_ROLES:
            errors.append(f"ERROR[role] agent={agent_id}: role must be one of {', '.join(sorted(VALID_ROLES))}")
        if not scope:
            errors.append(f"ERROR[scope] agent={agent_id}: scope is required")
        if not verification:
            errors.append(f"ERROR[verification_command] agent={agent_id}: verification_command is required")
        if not isinstance(write_set, list):
            errors.append(f"ERROR[write_set_type] agent={agent_id}: write_set must be a list")
            write_set = []

        normalized = [
            path
            for path in (normalize_write_path(item, repo_root, agent_id, errors) for item in write_set)
            if path is not None
        ]
        if len(set(normalized)) != len(normalized):
            errors.append(f"ERROR[duplicate_write_path] agent={agent_id}: write_set contains duplicate paths")

        if role in READ_ONLY_ROLES and normalized:
            errors.append(f"ERROR[read_only_write_set] agent={agent_id}: {role} must use an empty write_set")
        if role in READ_ONLY_ROLES and ("task_demand" in agent or "green_gate" in agent):
            errors.append(f"ERROR[read_only_demand_gate] agent={agent_id}: {role} must not define task_demand or green_gate")
        if role == "worker" and not normalized:
            errors.append(f"ERROR[worker_write_set] agent={agent_id}: worker must own a non-empty write_set")
        demand = None
        green_gate = None
        if role == "worker":
            demand = validate_task_demand(agent, agent_id, errors)
            green_gate = validate_green_gate(agent, agent_id, demand, verification, errors)
            for path in normalized:
                for protected in PROTECTED_INTEGRATOR_SURFACES:
                    if paths_overlap(path, protected):
                        errors.append(
                            "ERROR[protected_integrator_surface] "
                            f"agent={agent_id} path={path} protected={protected}: "
                            "protected integrator state must be updated by the main agent after integration"
                        )
                worker_paths.append((agent_id, path))
        context_policy = validate_context_policy(agent, agent_id, role, upstream_skills, errors)
        if context_policy:
            upstream_skills.update(context_policy["allowed_skills"])
        brief = validate_brief(agent, agent_id, errors)

        summary.append(
            {
                "id": agent_id,
                "role": role,
                "scope": scope,
                "write_set": sorted(set(normalized)),
                "verification_command": verification,
                "brief": brief,
                "task_demand": demand,
                "green_gate": green_gate,
                "context_policy": context_policy,
            }
        )

    for idx, (left_agent, left_path) in enumerate(worker_paths):
        for right_agent, right_path in worker_paths[idx + 1 :]:
            if left_agent != right_agent and paths_overlap(left_path, right_path):
                errors.append(
                    "ERROR[write_set_overlap] "
                    f"agents={left_agent},{right_agent} path={left_path} conflict_path={right_path}: worker write_sets overlap"
                )
    return errors, summary


def plan_sha256(plan: dict[str, Any]) -> str:
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def emit_validation_evidence(
    directory: Path, repo_root: Path, plan_hash: str, summary: list[dict[str, Any]],
) -> Path:
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    event = {
        "schema_version": 1,
        "timestamp": timestamp,
        "event_type": "agent_team_validated",
        "cwd": str(repo_root),
        "phase": "handoff",
        "evidence_kind": "decision",
        "tool_name": "harness_agent_team.py",
        "command": "harness_agent_team.py validate",
        "exit_code": 0,
        "key_output": "agent team valid",
        "message": "agent team validation receipt",
        "metadata": {
            "plan_sha256": plan_hash,
            "agent_count": len(summary),
            "worker_count": sum(agent["role"] == "worker" for agent in summary),
            "repo_root": str(repo_root),
        },
    }
    line = (json.dumps(event, sort_keys=True) + "\n").encode("utf-8")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    target = directory / f"{timestamp[:10]}-agent-team.jsonl"
    # Lock the directory so concurrent appends survive replacement of the data file.
    lock = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            previous = target.read_bytes()
        except FileNotFoundError:
            previous = b""
        if previous and not previous.endswith(b"\n"):
            raise ValueError("existing evidence ends with an incomplete line")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(previous)
                handle.write(line)
                handle.close()
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
    finally:
        os.close(lock)
    return target


def cmd_validate(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).expanduser().resolve() if args.repo_root else git_root()
    try:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"ERROR[plan_read]: {exc}", file=sys.stderr)
        return 1
    if not isinstance(plan, dict):
        print("ERROR[plan_object]: plan must be a JSON object", file=sys.stderr)
        return 1

    errors, summary = validate_plan(plan, repo_root)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    plan_hash = plan_sha256(plan)
    evidence_path = ""
    if args.emit_evidence:
        try:
            evidence_path = emit_validation_evidence(args.evidence_dir.expanduser(), repo_root, plan_hash, summary)
        except (OSError, ValueError) as exc:
            print(f"ERROR[evidence_append]: {exc}", file=sys.stderr)
            return 1

    print("Agent team valid")
    print(f"repo_root: {repo_root}")
    if args.emit_evidence:
        print(f"plan_sha256: {plan_hash}")
        print(f"evidence: {evidence_path}")
    for agent in summary:
        owned = ", ".join(agent["write_set"]) if agent["write_set"] else "read-only"
        brief_status = " brief=yes" if agent.get("brief") else ""
        demand = agent.get("task_demand") or {}
        green_gate = agent.get("green_gate") or {}
        demand_status = f" demand={demand['level']}" if demand.get("level") else ""
        gate_scope_status = f" gate_scope={green_gate['gate_scope']}" if green_gate.get("gate_scope") else ""
        green_gate_status = f" green_gate={green_gate['command']}" if green_gate.get("command") else ""
        print(
            "- "
            f"{agent['id']} role={agent['role']} scope={agent['scope']} "
            f"write_set={owned} verification={agent['verification_command']}"
            f"{demand_status}{gate_scope_status}{green_gate_status}{brief_status}"
        )
    return 0


def bullet_lines(values: list[str]) -> list[str]:
    return [f"- {value}" for value in values]


def render_brief(agent: dict[str, Any]) -> str:
    brief = agent.get("brief") or {}
    objective = [brief.get("summary") or agent["scope"]]
    if brief.get("desired_behavior"):
        objective.append(brief["desired_behavior"])

    exact_files = agent["write_set"] or [agent["scope"]]
    output_shape: list[str] = []
    for field in ("category", "current_behavior", "key_interfaces", "acceptance_criteria", "out_of_scope"):
        value = brief.get(field)
        if isinstance(value, list):
            output_shape.extend(f"- {field}: {item}" for item in value)
        elif value:
            output_shape.append(f"- {field}: {value}")
    if not output_shape:
        output_shape.append(f"- structured_summary: {agent['scope']}")

    policy = agent["context_policy"]
    skills = ", ".join(policy["allowed_skills"]) or "none"
    mcp = ", ".join(policy["allowed_mcp"]) or "none"
    upstream = ", ".join(policy["upstream_inputs"]) or "none"
    policy_lines = [
        f"Pass fork_turns={policy['fork_turns']}",
        f"Use model_tier={policy['model_tier']}",
        f"Allowed skills: {skills}",
        f"Allowed MCP servers: {mcp}",
        f"Read upstream summaries first: {upstream}. Do not reload their skills.",
    ]
    if policy.get("model"):
        policy_lines.insert(2, f"custom model={policy['model']} reasoning={policy['model_reasoning_effort']}")

    sections = [
        "Objective\n" + "\n".join(objective),
        "Exact files\n" + "\n".join(bullet_lines(exact_files)),
        "Output format\n" + "\n".join(output_shape),
        f"Verification command\n{agent['verification_command']}",
        "Context policy\n" + "\n".join(policy_lines),
    ]
    return "\n\n".join(sections)


def cmd_brief(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).expanduser().resolve() if args.repo_root else git_root()
    try:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"ERROR[plan_read]: {exc}", file=sys.stderr)
        return 1
    if not isinstance(plan, dict):
        print("ERROR[plan_object]: plan must be a JSON object", file=sys.stderr)
        return 1

    errors, summary = validate_plan(plan, repo_root)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    agent = next((item for item in summary if item["id"] == args.agent), None)
    if agent is None:
        print(f"ERROR[agent_not_found]: agent={args.agent}", file=sys.stderr)
        return 1
    print(render_brief(agent))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Harness Runtime agent team plans.")
    subparsers = parser.add_subparsers(dest="cmd", required=True)

    validate_parser = subparsers.add_parser("validate", help="Validate PLAN.json")
    validate_parser.add_argument("plan")
    validate_parser.add_argument("--repo-root", help="Repository root for write_set normalization")
    validate_parser.add_argument("--emit-evidence", action="store_true", help="Append a decision receipt on success")
    validate_parser.add_argument("--evidence-dir", type=Path, help="Directory for decision evidence")
    validate_parser.set_defaults(func=cmd_validate)

    brief_parser = subparsers.add_parser("brief", help="Render one validated agent spawn brief")
    brief_parser.add_argument("plan")
    brief_parser.add_argument("--agent", required=True, help="Agent id to render")
    brief_parser.add_argument("--repo-root", help="Repository root for write_set normalization")
    brief_parser.set_defaults(func=cmd_brief)

    args = parser.parse_args()
    if args.cmd == "validate" and args.emit_evidence and args.evidence_dir is None:
        validate_parser.error("--emit-evidence requires --evidence-dir")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
