# Helper Requirements

## Goal
Validate a self-contained workspace.

## Audience
Workspace maintainers.

## Scope
Read the local state file.

## Non-Goals
Publishing.

## Constraints
Use local inputs.

## Task Demand (D_task)
- estimated_level: medium
- L (reasoning/action steps): Inspect and verify.
- H_tool (tool-selection ambiguity): Low.
- S_state (cross-module state tracking): Medium.
- N_obs (observation/external noise): Low.

## Source Of Truth
The workspace state file.

## Acceptance Criteria
- [ ] The helper reads the latest checkpoint.

## Verification Gate
- `python3 -m unittest discover -s tests`

## Risks
Missing state file.

## Handoff Notes
Record the verification result.
