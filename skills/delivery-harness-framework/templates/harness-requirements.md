# Harness Requirements

## Goal
Define the concrete outcome this slice must deliver.

## Audience
- The person who asked for the work
- A future agent resuming this repository

## Scope
- Describe the files, scripts, docs, or runtime surfaces in scope.

## Non-Goals
- Describe related work that is intentionally out of scope.

## Constraints
- Use the dependencies the repository already has.
- Do not commit local evidence logs, credentials, auth files, or transcripts.
- Preserve append-only state and unrelated user changes.

## Task Demand (D_task)
- estimated_level: medium
- L (reasoning/action steps): Estimate the concrete reasoning and action steps required.
- H_tool (tool-selection ambiguity): Describe tool choice uncertainty.
- S_state (cross-module state tracking): Describe state or cross-surface coordination demand.
- N_obs (observation/external noise): Describe external observation or noise demand.

## Source Of Truth
- `AGENTS.md` or `CLAUDE.md`
- `docs/repo-index.md`
- `docs/harness-state.md`

## Acceptance Criteria
- [ ] Define at least one concrete, observable acceptance criterion.

## open_questions_resolved
- question: Describe any user-facing or architecture ambiguity that was resolved.
  answer: Record the confirmed answer or cite the repository source that resolved it.

## Verification Gate
- `<the repository's full test command>`
- `git diff --check`

## Risks
- Docs and scripts can drift if tests do not cover the contract.

## Handoff Notes
- Record phase, verification evidence, blockers, and next safe task in `docs/harness-state.md`.
