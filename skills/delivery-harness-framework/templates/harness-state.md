# Harness State

Append-only state for this workspace. Stable rules belong in `AGENTS.md`,
`CLAUDE.md`, `README.md`, or `docs/repo-index.md`. Session facts and phase
transitions are appended here by `scripts/harness_checkpoint.py`.

State Log rules:

- `scripts/harness_checkpoint.py` caps each entry: summary 120 characters,
  verification command 240, key output 320, next safe task 240, at most 12
  changed surfaces. Detail beyond the caps goes in the delivery report.
- Only the integrating session appends. Delegated workers report to it.
- Archiving old entries is configured by the workspace; DHF ships no archiver.

## Current Snapshot
- phase: research
- source_of_truth:
  - `AGENTS.md`
  - `docs/repo-index.md`
- blocked_sources: none
- unsafe_inputs: none
- next_safe_task: none
- required_commands:
  - `git diff --check`
- latest_checkpoint: none
- latest_verification: none
- constraints: []
- ownership: {}

## State Log
