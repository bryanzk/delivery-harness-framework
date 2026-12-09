#!/usr/bin/env python3
"""Inline the host-neutral Guard core into each host adapter.

A hook is promoted and run as a single file, so the core is not imported at
runtime: its body is copied between the BEGIN/END markers of every adapter.
`--check` (default) fails when an adapter's copy differs from the core;
`--write` refreshes the copies. An installed copy of an adapter is a control
file: refresh an installed copy only with the owner's approval.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = Path("dhf/core/guard_core.py")
ADAPTERS = (
    Path("dhf/adapters/codex/hooks/harness_guard.py"),
    Path("dhf/adapters/claude_code/dhf_guard.py"),
    Path("dhf/adapters/agy/dhf_agy_guard.py"),
)
# Verbatim copies of core modules that an adapter loads lazily from its own
# directory (the governed shell rule is compiled only when it is used).
MODULE_COPIES = (
    (Path("dhf/core/command_rule.py"), Path("dhf/adapters/codex/hooks/guard_command_rule.py")),
    (Path("dhf/core/state_records.py"), Path("dhf/adapters/codex/hooks/state_records.py")),
    (Path("dhf/core/thread_notes.py"), Path("dhf/adapters/codex/hooks/thread_notes.py")),
    (Path("dhf/core/evidence_records.py"), Path("dhf/adapters/codex/hooks/evidence_records.py")),
    (Path("dhf/core/evidence_records.py"), Path("dhf/adapters/claude_code/dhf_evidence_records.py")),
    (Path("dhf/core/bearing.py"), Path("dhf/adapters/codex/hooks/bearing.py")),
    (Path("dhf/core/bearing.py"), Path("dhf/adapters/claude_code/dhf_bearing_core.py")),
    (Path("dhf/core/state_records.py"), Path("dhf/adapters/claude_code/dhf_state_records.py")),
    (Path("dhf/core/thread_notes.py"), Path("dhf/adapters/claude_code/dhf_thread_notes.py")),
    (Path("dhf/core/command_rule.py"), Path("dhf/adapters/claude_code/dhf_command_rule.py")),
    (Path("dhf/core/resource_meter.py"), Path("dhf/adapters/claude_code/dhf_resource_meter.py")),
    (Path("dhf/core/evidence_records.py"), Path("dhf/adapters/agy/dhf_evidence_records.py")),
)
BODY_MARKER = "# --- core body:"
BEGIN_MARKER = "# --- BEGIN DHF GUARD CORE "
END_MARKER = "# --- END DHF GUARD CORE ---"


def core_body(core_text: str) -> str:
    lines = core_text.splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith(BODY_MARKER)]
    if len(starts) != 1:
        raise ValueError(f"{CORE} must contain exactly one line starting with {BODY_MARKER!r}")
    return "\n".join(lines[starts[0] + 1 :]).strip("\n")


def render(adapter_text: str, body: str) -> str:
    lines = adapter_text.splitlines()
    begins = [index for index, line in enumerate(lines) if line.startswith(BEGIN_MARKER)]
    ends = [index for index, line in enumerate(lines) if line == END_MARKER]
    if len(begins) != 1 or len(ends) != 1 or ends[0] <= begins[0]:
        raise ValueError("adapter must contain exactly one BEGIN marker followed by one END marker")
    merged = lines[: begins[0] + 1] + body.splitlines() + lines[ends[0] :]
    return "\n".join(merged) + "\n"


def stale_adapters(root: Path = ROOT) -> list[Path]:
    body = core_body((root / CORE).read_text(encoding="utf-8"))
    stale = []
    for adapter in ADAPTERS:
        text = (root / adapter).read_text(encoding="utf-8")
        if render(text, body) != text:
            stale.append(adapter)
    for source, copy in MODULE_COPIES:
        target = root / copy
        if not target.exists() or target.read_bytes() != (root / source).read_bytes():
            stale.append(copy)
    return stale


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh the inlined core in every adapter")
    parser.add_argument("--check", action="store_true", help="fail when an adapter's copy is stale (default)")
    args = parser.parse_args()
    if args.write and args.check:
        parser.error("--write and --check are mutually exclusive")
    try:
        stale = stale_adapters()
        if args.write:
            body = core_body((ROOT / CORE).read_text(encoding="utf-8"))
            copies = dict((copy, source) for source, copy in MODULE_COPIES)
            for adapter in stale:
                path = ROOT / adapter
                if adapter in copies:
                    path.write_bytes((ROOT / copies[adapter]).read_bytes())
                else:
                    path.write_text(render(path.read_text(encoding="utf-8"), body), encoding="utf-8")
                print(f"UPDATED:{adapter}")
            stale = stale_adapters()
    except (OSError, ValueError) as error:
        print(f"ERROR:{error}", file=sys.stderr)
        return 2
    for adapter in stale:
        print(f"STALE:{adapter}")
    if stale:
        print(f"run: python3 scripts/build_guard_bundle.py --write", file=sys.stderr)
        return 1
    print("guard bundle consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
