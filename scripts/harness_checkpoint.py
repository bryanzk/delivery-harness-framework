#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from harness_checkpoint_contract import PHASES, validate_checkpoint_artifact

GATE_DECISIONS = {"continue-to-boundary", "immediate-successor", "none"}
# Field size caps keep each State Log entry near one screen.
# Detail beyond the caps belongs in the delivery report, not in the state file.
FIELD_LIMITS: dict[str, int] = {
    "summary": 120,
    "verification_command": 240,
    "verification_key_output": 320,
    "next_safe_task": 240,
}
MAX_CHANGED_SURFACES = 12


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def run_git(repo_root: Path, args: list[str], empty_value: str = "unknown") -> str:
    proc = subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return "unknown"
    return proc.stdout.strip() or empty_value


def git_root(value: str | None) -> Path:
    if value:
        return Path(value).expanduser().resolve()
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    if proc.returncode == 0:
        return Path(proc.stdout.strip()).resolve()
    return Path.cwd().resolve()


def git_snapshot(repo_root: Path) -> dict[str, str | int]:
    status = run_git(repo_root, ["status", "--short"], empty_value="")
    dirty_lines = [] if status == "unknown" else [line for line in status.splitlines() if line.strip()]
    return {
        "branch": run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"]),
        "latest_commit": run_git(repo_root, ["rev-parse", "--short", "HEAD"]),
        "dirty_status": "unknown" if status == "unknown" else ("dirty" if dirty_lines else "clean"),
        "dirty_count": len(dirty_lines),
    }


def validate_args(args: argparse.Namespace) -> list[str]:
    errors: list[str] = []
    if args.phase not in PHASES:
        errors.append(f"--phase must be one of {', '.join(sorted(PHASES))}")
    if not args.summary.strip():
        errors.append("--summary is required")
    if not args.next_safe_task.strip():
        errors.append("--next-safe-task is required")
    if args.compaction_ordinal is not None and args.compaction_ordinal < 0:
        errors.append("--compaction-ordinal must be non-negative")
    if args.transition_key is not None and not args.transition_key.strip():
        errors.append("--transition-key must be non-empty")
    for name, limit in FIELD_LIMITS.items():
        value = getattr(args, name) or ""
        if "\n" in value:
            errors.append(f"--{name.replace('_', '-')} must be a single line")
        elif len(value) > limit:
            errors.append(
                f"--{name.replace('_', '-')} exceeds {limit} characters ({len(value)}); "
                "move detail to the delivery report"
            )
    if len(args.changed_surface) > MAX_CHANGED_SURFACES:
        errors.append(f"--changed-surface exceeds {MAX_CHANGED_SURFACES} entries ({len(args.changed_surface)})")

    verification_values = [
        args.verification_command,
        args.verification_exit_code,
        args.verification_key_output,
    ]
    has_any_verification = any(value not in (None, "") for value in verification_values)
    has_full_verification = all(value not in (None, "") for value in verification_values)

    if args.allow_unverified:
        if args.phase != "handoff":
            errors.append("--allow-unverified is only allowed for --phase handoff")
        if not args.blocker:
            errors.append("--allow-unverified requires at least one --blocker")
        if has_any_verification and not has_full_verification:
            errors.append("partial verification is not allowed; provide all verification fields or none")
    elif not has_full_verification:
        errors.append("fresh verification requires --verification-command, --verification-exit-code, and --verification-key-output")
    return errors


def replace_snapshot_line(lines: list[str], prefix: str, value: str) -> bool:
    for idx, line in enumerate(lines):
        if line.startswith(prefix):
            lines[idx] = f"{prefix}{value}"
            return True
    return False


def upsert_snapshot_line(lines: list[str], prefix: str, value: str) -> None:
    if replace_snapshot_line(lines, prefix, value):
        return
    snapshot_start = next(
        (index for index, line in enumerate(lines) if line.strip().lower() == "## current snapshot"),
        None,
    )
    if snapshot_start is None:
        return
    section_end = next(
        (index for index in range(snapshot_start + 1, len(lines)) if lines[index].startswith("## ")),
        len(lines),
    )
    insert_at = section_end
    while insert_at > snapshot_start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, f"{prefix}{value}")


def update_current_snapshot(content: str, args: argparse.Namespace, timestamp: str) -> str:
    lines = content.splitlines()
    replace_snapshot_line(lines, "- phase: ", args.phase)
    replace_snapshot_line(lines, "- next_safe_task: ", args.next_safe_task)
    replace_snapshot_line(lines, "- latest_checkpoint: ", f"{timestamp} {args.summary}")
    if args.verification_command:
        latest_verification = (
            f"{timestamp} command={args.verification_command}; "
            f"exit_code={args.verification_exit_code}; key_output={args.verification_key_output}"
        )
    else:
        latest_verification = f"{timestamp} unverified handoff; blockers={'; '.join(args.blocker)}"
    replace_snapshot_line(lines, "- latest_verification: ", latest_verification)
    if args.compaction_ordinal is not None:
        upsert_snapshot_line(lines, "- compaction_ordinal: ", str(args.compaction_ordinal))
    if args.transition_key is not None:
        upsert_snapshot_line(lines, "- transition_key: ", args.transition_key)
    if args.gate_decision is not None:
        upsert_snapshot_line(lines, "- gate_decision: ", args.gate_decision)
    structured = structured_checkpoint(args, timestamp)
    for key in ("constraints", "ownership", "next_action"):
        value = json.dumps(structured[key], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if not replace_snapshot_line(lines, f"- {key}: ", value):
            lines.append(f"- {key}: {value}")
    return "\n".join(lines).rstrip() + "\n"


def parse_json_object(raw: str | None, flag: str) -> dict[str, object]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{flag} must be valid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{flag} must be a JSON object")
    return value


def structured_checkpoint(args: argparse.Namespace, timestamp: str) -> dict[str, object]:
    next_action = parse_json_object(args.next_action_json, "--next-action-json")
    if not next_action:
        next_action = {"command": args.next_safe_task}
    evidence_timestamp = args.verification_timestamp or timestamp
    verification = {
        "command": args.verification_command,
        "exit_code": args.verification_exit_code,
        "key_output": args.verification_key_output,
        "timestamp": evidence_timestamp,
        "freshness": args.verification_freshness if args.verification_command else "unknown",
    }
    return {
        "schema": "dhf_checkpoint_v1",
        "phase": args.phase,
        "constraints": list(args.constraint),
        "ownership": parse_json_object(args.ownership_json, "--ownership-json"),
        "next_action": next_action,
        "verification_evidence": verification,
    }


def render_checkpoint(args: argparse.Namespace, timestamp: str, git: dict[str, str | int]) -> str:
    structured = structured_checkpoint(args, timestamp)
    lines = [
        f"### {timestamp}",
        f"- phase: {args.phase}",
        "- event: checkpoint",
        f"- summary: {args.summary}",
        "- git:",
        f"  - branch: {git['branch']}",
        f"  - latest_commit: {git['latest_commit']}",
        f"  - dirty_status: {git['dirty_status']}",
        f"  - dirty_count: {git['dirty_count']}",
    ]
    if args.compaction_ordinal is not None:
        lines.append(f"- compaction_ordinal: {args.compaction_ordinal}")
    if args.transition_key is not None:
        lines.append(f"- transition_key: {args.transition_key}")
    if args.gate_decision is not None:
        lines.append(f"- gate_decision: {args.gate_decision}")
    lines.append("- changed_surfaces:")
    if args.changed_surface:
        for surface in args.changed_surface:
            lines.append(f"  - `{surface}`")
    else:
        lines.append("  - none")
    lines.append("- verification:")
    if args.verification_command:
        lines.extend(
            [
                f"  - command: `{args.verification_command}`",
                f"  - exit_code: {args.verification_exit_code}",
                f"  - key_output: {args.verification_key_output}",
            ]
        )
    else:
        lines.append("  - unverified: true")
    lines.append("- blockers:")
    if args.blocker:
        for blocker in args.blocker:
            lines.append(f"  - {blocker}")
    else:
        lines.append("  - none")
    lines.append(f"- next_safe_task: {args.next_safe_task}")
    lines.append(
        "- checkpoint_data: "
        + json.dumps(structured, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    return "\n".join(lines) + "\n"


def append_checkpoint(args: argparse.Namespace) -> int:
    errors = validate_args(args)
    try:
        structured = structured_checkpoint(args, now_iso())
    except ValueError as exc:
        errors.append(str(exc))
    else:
        errors.extend(validate_checkpoint_artifact(structured))
    if errors:
        print("ERROR: " + "; ".join(errors), file=sys.stderr)
        return 1

    repo_root = git_root(args.repo_root)
    state_file = Path(args.state_file).expanduser() if args.state_file else repo_root / "docs/harness-state.md"
    if not state_file.exists():
        print(f"ERROR: state file does not exist: {state_file}", file=sys.stderr)
        return 1

    timestamp = now_iso()
    git = git_snapshot(repo_root)
    try:
        # Keep concurrent read-modify-write operations on the state file serialized.
        lock = os.open(state_file.parent, os.O_RDONLY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            content = state_file.read_text(encoding="utf-8")
            updated = update_current_snapshot(content, args, timestamp)
            if "\n## State Log\n" not in updated:
                updated += "\n## State Log\n"
            updated = updated.rstrip() + "\n\n" + render_checkpoint(args, timestamp, git)
            mode = stat.S_IMODE(state_file.stat().st_mode)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=state_file.parent, delete=False,
            ) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(updated)
                    handle.close()
                    temporary.chmod(mode)
                    os.replace(temporary, state_file)
                finally:
                    temporary.unlink(missing_ok=True)
        finally:
            os.close(lock)
    except (OSError, UnicodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(str(state_file))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Append a Harness Runtime checkpoint to docs/harness-state.md.")
    subparsers = parser.add_subparsers(dest="cmd", required=True)

    append_parser = subparsers.add_parser("append", help="Append one checkpoint entry")
    append_parser.add_argument("--repo-root")
    append_parser.add_argument("--state-file", help="State file (default: docs/harness-state.md under the repository root)")
    append_parser.add_argument("--phase", required=True)
    append_parser.add_argument("--summary", required=True)
    append_parser.add_argument("--changed-surface", action="append", default=[])
    append_parser.add_argument("--verification-command")
    append_parser.add_argument("--verification-exit-code", type=int)
    append_parser.add_argument("--verification-key-output")
    append_parser.add_argument("--verification-timestamp")
    append_parser.add_argument("--verification-freshness", choices=("fresh", "stale", "unknown"), default="fresh")
    append_parser.add_argument("--next-safe-task", required=True)
    append_parser.add_argument("--compaction-ordinal", type=int)
    append_parser.add_argument("--transition-key")
    append_parser.add_argument("--gate-decision", choices=sorted(GATE_DECISIONS))
    append_parser.add_argument("--constraint", action="append", default=[])
    append_parser.add_argument("--ownership-json")
    append_parser.add_argument("--next-action-json")
    append_parser.add_argument("--blocker", action="append", default=[])
    append_parser.add_argument("--allow-unverified", action="store_true")
    append_parser.set_defaults(func=append_checkpoint)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
