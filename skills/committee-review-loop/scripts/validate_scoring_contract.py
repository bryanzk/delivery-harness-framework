#!/usr/bin/env python3
"""Validate the calibrated scoring contract of the committee-review-loop skill.

Maintenance check only: run it when SKILL.md or evals/evals.json of this skill
changes. It reads nothing outside the skill directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


REQUIRED_TERMS = (
    "review_rubric",
    "acceptance_ledger",
    "rating caps",
    "max_rounds",
    "blind final review",
    "prior rating",
    "rubric_challenges",
    "residual_risks",
)

FORBIDDEN_TERMS = (
    "`committee.rating >= target` and fresh verification passes",
)

REQUIRED_EVALS = {
    "end-to-end-committee-generates-rubric-ledger",
    "rating-contract-severity-caps",
    "blind-final-review-no-score-anchoring",
    "loop-control-max-rounds",
}

REQUIRED_EVAL_KEYS = {
    "id",
    "category",
    "name",
    "prompt",
    "expected_load",
    "expected_output",
    "assertions",
}


class ContractError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def check_skill(path: Path) -> None:
    require(path.is_file(), f"missing {path}")
    text = path.read_text(encoding="utf-8")
    for term in REQUIRED_TERMS:
        require(term in text, f"{path} missing scoring-contract term: {term}")
    for term in FORBIDDEN_TERMS:
        require(term not in text, f"{path} retains obsolete score shortcut: {term}")


def load_eval_ids(path: Path) -> set[str]:
    require(path.is_file(), f"missing {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError(f"{path} is not valid JSON: {exc.msg}") from exc
    evals = data.get("evals") if isinstance(data, dict) else None
    require(isinstance(evals, list) and bool(evals), f"{path} must contain evals")
    ids: list[str] = []
    for case in evals:
        require(isinstance(case, dict), f"{path}: every eval must be an object")
        missing = REQUIRED_EVAL_KEYS - case.keys()
        require(not missing, f"{path}: eval {case.get('id')} missing {sorted(missing)}")
        assertions = case.get("assertions")
        require(isinstance(assertions, list) and bool(assertions), f"{path}: {case['id']} needs assertions")
        ids.append(case["id"])
    require(len(ids) == len(set(ids)), f"{path}: eval IDs must be unique")
    return set(ids)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--committee-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="the committee-review-loop skill directory (default: this script's skill)",
    )
    args = parser.parse_args(argv)
    root = args.committee_root.resolve()
    try:
        check_skill(root / "SKILL.md")
        ids = load_eval_ids(root / "evals" / "evals.json")
        missing = REQUIRED_EVALS - ids
        require(not missing, f"committee evals missing {sorted(missing)}")
    except ContractError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"PASS: calibrated scoring contract; committee_evals={len(ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
