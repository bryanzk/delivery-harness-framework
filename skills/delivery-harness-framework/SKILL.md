---
name: delivery-harness-framework
description: Use when starting, resuming, or taking over complex software work that needs durable repo state, lifecycle stage gates, execution lane classification, dirty worktree ownership, append-only state handling, parallel agent planning, deployment readiness, verification evidence, or handoff checkpoints.
---

# Delivery Harness Framework

## Overview

Use this skill before non-trivial project work. It turns an ambiguous request
into a staged workflow with explicit state, source of truth, helper commands,
verification evidence, and handoff rules.

This skill defines gates: the condition for entering and leaving each stage.
It does not choose the tool or skill that does the work of a stage. Optional
skills for each stage, per host, are listed in
[the skill map](references/skill-map.md). The map is a reference, not a
contract.

Low-frequency gates (architecture alignment, external capture promotion,
deployment readiness, and the governed escalation table) are in
[gates and escalation](references/gates-and-escalation.md). Read that file when
one of their triggers below applies.

## Ownership

- This skill owns startup, state recovery, stage classification, helper
  routing, evidence requirements, and generic safety gates.
- A repository's own instructions (`AGENTS.md`, `CLAUDE.md`, or a
  repository-specific lifecycle skill) own project paths, local commands,
  domain source-of-truth files, fixtures, deployment topology, and
  project-specific safety boundaries.
- Local instructions that name a skill for a stage take precedence over the
  skill map.

## Hosts

DHF runs on more than one agent host. Each host has its own evidence
directory; Codex and Claude Code also have a task command:

| Item | Codex | Claude Code | agy |
| --- | --- | --- | --- |
| Task command (the owner's terminal) | `codex-task` | `dhf-task` | none |
| Profile and phase | `codex-task status` | `dhf-task status` | none; the light profile always applies |
| Evidence directory | `$CODEX_HARNESS_EVIDENCE_DIR`, else `$CODEX_HOME/harness/evidence` | `${CLAUDE_CONFIG_DIR:-~/.claude}/dhf/evidence` | `~/.gemini/dhf/evidence` |
| `--host` value for the helpers | `codex-cli` | `claude-code-local` | `agy-cli` |

This text calls either command "the task command". Which phases the owner can
declare is set by each host's adapter documentation, not by this skill.

To pick a skill from the skill map, identify the host from the tools of the
current session only: `Bash`, `Edit`, and `Skill` mean Claude Code;
`exec_command` and `apply_patch` mean Codex; `run_command`, `write_file`, and
`edit_file` mean agy. If more than one set or none is present, treat the host
as unknown and use the generic practice of the stage. The skill map has no agy
column: on agy, use the generic practice of the stage.
Do not identify the host from environment variables or directories: one host
can start another and pass its variables on, and one machine often has several.
When the skill a stage names is not installed, follow the generic practice of
the stage and tell the user which skill they can install.

## Profile Boundary

Only the owner sets the governance profile, per workspace, with the task
command; its `status` subcommand shows it. This skill reads that profile. It
does not select one, and a word in a prompt does not change it. The profiles
are `light`, `standard`, and `governed`.

## Session Start Text

On Codex and Claude Code with the DHF adapter, a new session begins with a
short text from the session start hook (agy has no such hook). Read it as
follows:

- Each line ends with its source and time in square brackets: `owner record`
  (the owner's terminal), `helper` (the workspace's recovery helper), `agent`
  (a note an agent wrote), `computed now`, or `no source` (nothing is recorded
  for that item). Helper lines are the workspace
  record; agent lines are clues. Only owner records carry authority.
- A line marked `stale` (a different HEAD, or older than 24 hours) or expired
  describes the past. Check it against the repository before acting on it.
- The phase comes only from the owner's declaration in a terminal. A phase in a
  helper or agent line is a hint.

There are two ways to carry context to the next session. Do not write the same
fact to both:

- A note (`note set` of the task command) stays on this machine and is not
  committed. Use it for session threads.
- The State Log in `docs/harness-state.md` is committed and shared. Only the
  integrating session appends to it, with `scripts/harness_checkpoint.py`.

## Helper Router

The helpers are a set of seven scripts in the workspace's `scripts/`
directory; install them together, since they import each other. Select a
helper only after the owner's profile and the task identify the matching
standard or governed signal. Light requires no helper. For several governed
signals, use the union of their rows. Fall back to manual inspection only when
a required helper is unavailable; a helper being present does not make it
mandatory.

| Need | Route | Matching profile and signal |
| --- | --- | --- |
| Recover phase and next safe task | `python3 scripts/harness_recover.py --repo-root "$(pwd)" --host <host>` | Governed: resume or handoff, ownership conflict, architecture source conflict, destructive action, or an unreadable profile record. |
| Check the host's profile and phase | The task command's `status` | Governed: resume or handoff, external or private data, remote or deployment, destructive action, or an unreadable profile record. |
| Validate a requirements artifact | `python3 scripts/harness_requirements.py validate PATH` | Standard: a requirements artifact becomes source of truth. Governed: architecture source conflict. |
| Summarize local evidence | `python3 scripts/harness_report.py --host <host>` | Governed: resume or handoff, external or private data, remote or deployment, destructive action, or an unreadable profile record. |
| Validate a parallel agent plan | `python3 scripts/harness_agent_team.py validate PLAN.json` | Governed: several agents or overlapping write sets. |
| Append checkpoint state | `python3 scripts/harness_checkpoint.py append` | Governed: only the signals in the escalation table. |

`<host>` is `codex-cli`, `claude-code-local`, or `agy-cli`. `--evidence-dir DIR` overrides
it. Without either, `harness_recover.py` reads no evidence and reports
verification as unknown; `harness_report.py` stops and asks for one.

## Startup Sequence

Use the full sequence only for governed work with a recovery, handoff,
durable-state, or environment signal. Light and standard work read the
narrowest local instructions and sources the task needs; they do not run
helpers by default.

1. Read the local `AGENTS.md` or `CLAUDE.md`, then `docs/repo-index.md` and the
   glossary (`GLOSSARY.md`, or `CONTEXT.md` in older repositories) if present.
2. Run only the helpers that the active governed signals require:

```bash
python3 scripts/harness_recover.py --repo-root "$(pwd)" --host <host> --json
git status --short --branch
```

3. Read the state and handoff files that the repo index names.
4. Classify dirty worktree ownership before editing.
5. If a helper is unavailable, use cheap manual probes:

```bash
git status --short --branch
git log --max-count=8 --pretty=format:'%h %ad %s' --date=short
find . -maxdepth 3 \( -name '*harness-state.md' -o -name '*handoff*.md' -o -name 'TODOS.md' \) -print
```

For an append-only state file, read both the header and the latest tail. Do not
rely on chat history when durable state exists.

## Dirty Worktree Gate

Before development, review, ship, or handoff, classify the status:

- `clean`: no modified or untracked files.
- `user_owned`: modified or untracked files outside the current task.
- `agent_owned`: files created or changed by the current task.
- `generated_disposable`: regenerable local artifacts; commit only if promoted.
- `unknown_owner`: unclear ownership; do not overwrite, and ask only if blocked.

State the classification when it affects write, review, or ship scope. Never
clean, reset, delete, stage, or fold unrelated files into the task.

## Source Of Truth Order

1. Repository or subdirectory `AGENTS.md` or `CLAUDE.md`.
2. The repo index, usually `docs/repo-index.md`.
3. The glossary, usually `GLOSSARY.md` or `CONTEXT.md`.
4. State and handoff surfaces such as `docs/harness-state.md` or `TODOS.md`.
5. Validated requirements artifacts, contracts, ADRs, fixtures, design docs.
6. Source code, scripts, tests, CI configuration, local evidence reports.
7. Chat history, only as a hint.

If sources conflict, keep the conflict in the output. Ask only when the choice
affects architecture, data shape, public API, security, destructive operations,
or release behavior.

## State Snapshot Gate

For an append-only state file, prefer the `## Current Snapshot` near its top:
phase and execution lane, branch or commit, dirty-state note, latest
checkpoint, fresh verification, next safe task, blockers. If it is absent or
stale, read the header and latest tail, report the gap, and update only the
snapshot area the repository approves. This skill's
`templates/harness-state.md` is an empty state file: copy it to the
workspace's `docs/harness-state.md` to start one.

## Standard Stages

| Phase | Purpose | Default permissions | Exit gate |
| --- | --- | --- | --- |
| `research` | Find and verify source context. | Read-only; network only if allowed. | Sources read and cited. |
| `requirements` | Lock goal, audience, success criteria, scope, constraints, vocabulary. | Read-only. | Success criteria captured; observable and traceable to a test or check. |
| `planning` | Decide architecture, interfaces, data flow, risks, slices, tests. | Read-only by default. | Decision-complete plan with slice contracts. |
| `development` | Make scoped repository changes. | Scoped writes. Remote changes (push, publish, deploy, writes to external systems) need approval; read-only network requests such as fetching documentation do not. | Focused tests for the touched behavior. |
| `validation` | Run tests, smoke checks, evidence capture. | No edits by default. | Fresh evidence: command, exit code, key output, timestamp. |
| `review` | Inspect diff, risks, behavior, test gaps. | Read-only by default. | Findings, or an explicit no-issue statement. |
| `ship` | Commit, push, PR, release, deploy, production checks. | Requested release actions only. | Release gates and a rollback note. |
| `handoff` | Preserve state for the next session. | Docs and state only. | State log entry and next safe task. |

## Execution Lane Gate

Classify the execution lane separately from the phase whenever external
systems, credentials, customer data, captures, deploys, or demos are in scope:

| Lane | Meaning | Default boundary |
| --- | --- | --- |
| `local_dev` | Local work with fixtures, fake providers, local services, browser checks. | No live external calls, secret reads, remote mutations, deploys, or customer data writes. |
| `operator_live_demo` | A temporary live demo or capture owned by the operator. | Explicit opt-in, local secret source, temporary outputs, no production authority. |
| `customer_or_production` | Customer-owned or production infrastructure and auth. | Needs the deployment readiness gate before any mutation. |

State the lane, the allowed external systems, the forbidden actions, and the
upgrade gate when they are in scope. Otherwise keep the local boundary without
narrating a lane.

## Stage Classifier

Choose the first matching stage; if several match, choose the earliest that
changes the decision. Optional skills for each stage are in the skill map.

| Stage | Signals | Gate |
| --- | --- | --- |
| Research | Unknown repo, stale handoff, unclear ownership, missing context. | Read durable sources and recover state, then classify again. |
| Unknowns triage | An explicit request to inventory the unknowns of a project, or to choose its next P0 and P1 from its priorities. | The priorities have a named source; each unknown carries evidence and a stated or inferred mark; each P0 and P1 has one action and a done condition; no project code changes. |
| Requirements | Goal, audience, success criteria, scope, terms, or acceptance unclear. | Interrogate until each acceptance criterion is observable; use the glossary and ADRs; validate any requirements artifact. |
| Backlog and spec | A fuzzy request must become a spec or tickets before work starts. | The spec and each ticket inherit source-of-truth reads, lane, acceptance scenarios, and validation gates. |
| Product boundary | What to build, for whom, positioning, pricing, demo scope. | Record the decision in a durable artifact before planning. |
| Architecture alignment | Durable sources conflict or are stale; competing branches; lane or slice boundaries conflict; explicit request. | See gates and escalation. |
| Engineering plan | Architecture, data model, API, migration, runtime, cross-module workflow. | Vertical slices marked `AFK` or `HITL`, each with a slice contract; include distribution paths for new artifacts. |
| Prototype | A model, state machine, interface, or UI direction needs fast learning. | A marked throwaway that answers one named question; delete it or record the decision before handoff. |
| Design | UX direction, information architecture, visual system, responsive behavior. | Design acceptance written down; prefer reviewing a mockup over prose. |
| Committee loop | An explicit request for a committee, expert panel, or a rating loop to a target score. | Record the target score; validate the agent team; ordinary reviews keep their own route. |
| Implementation | Clear acceptance criteria and bounded files. | Test first where the repository supports it; scoped workers only after source context is read. |
| Debug | Failing tests, wrong output, errors, broken flows, unclear root cause. | Debug feedback gate. |
| QA, browser, device | Pages, browser smoke, console and network errors, screenshots, accessibility. | Browser-visible checks; the full verification gate before release. |
| Security and privacy | Auth, tokens, credentials, public or private boundary, PII, audit trail. | Security review before implementation. |
| Review | A diff exists near handoff, PR, or landing. | Review gate. |
| Ship and deploy | Commit, push, PR, merge, release, deploy, production verification. | The repository's release workflow and rollback docs; act only when asked. |
| Documentation | Public docs, release notes, missing docs for shipped behavior. | Update the documents a change affects in the same change. |
| Handoff and learning | Save or restore state, summarize, capture lessons. | Checkpoint gate for repository state; a session handoff for the user. |

## Requirements Gate

For complex, ambiguous, cross-session, data-sensitive, or release-facing work,
capture success criteria before planning. Write acceptance criteria as
observable scenarios (given, when, then) so that each one maps to a test or a
check. A requirements artifact is source of truth only after it validates:

```bash
python3 scripts/harness_requirements.py validate PATH
```

This skill's `templates/harness-requirements.md` is a starting artifact. If no
artifact exists, the plan or state log still records definition of done, scope,
constraints, verification commands, user-visible behavior, and known blockers.
If success is a committee score that the user asked for, record it as the loop
target before development.

## Engineering Planning Gate

For multi-step work, cut vertical slices, not layers. Each slice is
independently verifiable, lists its blocking dependencies, and is marked `AFK`
when an agent can do it from durable context or `HITL` when it needs human
judgment, credentials, design approval, or external access. Each slice
contract records:

- `task_demand`: `low | medium | high`, justified by `L` (minimum reasoning and
  action steps), `H_tool` (tool-selection ambiguity), `S_state` (cross-module
  state tracking), and `N_obs` (observation or external noise)
- execution lane, scope, allowed surfaces, and out-of-scope actions
- the acceptance scenarios it satisfies
- first failing test or observable check, focused green gate, full gate
- docs, state, or checkpoint update; handoff and next safe task

Scale the gate with `task_demand`: low demand does not need a full regression;
high demand needs more than the default gate. Prefer deep modules: a small
public interface over meaningful behavior, with the interface as the test
surface, named in the repository's vocabulary.

## Debug Feedback Gate

Do not patch a hard bug from inspection alone. First build or find a feedback
loop: a failing test, CLI fixture, curl script, browser check, trace replay,
throwaway harness, or differential run. If no loop can be built, report the
missing artifact or access before forming hypotheses.

## Review Gate

Review a diff for correctness against the acceptance criteria and the
repository's rules. For a large or risky change, also cover security,
performance, and compatibility, and use a reviewer with fresh context. Fix
mechanical findings directly when the review surface is narrow and the fix does
not change product intent.

## Tool Defaults

If the repository provides a runtime tool policy, use it. Otherwise:

- research, requirements, planning, review: read-only.
- development: scoped writes after source context is read.
- validation: tests, static checks, browser smoke; edits only to fix a found
  issue.
- ship: commit, push, PR, merge, remote, or deploy actions only when asked.
- handoff: docs and state only.

Secret paths, destructive commands, remote operations, and running downloaded
code need an explicit safety check in every phase.

## Agent Team Gate

Before dispatching several agents or parallel workers, write a small plan with
`agents[]` and validate it:

```bash
python3 scripts/harness_agent_team.py validate PLAN.json
```

Each agent needs role, scope, write set, verification command, and report
expectations. Planner, reviewer, security, and QA roles are read-only. Worker
write sets are non-empty, repository-relative, and disjoint; overlapping write
sets block dispatch until the task is split again. A read-only agent never
writes. A writer does not commit, push, deploy, change remote or shared
runtime, or write outside its assigned paths.

Workers do not write the global state file (`docs/harness-state.md`) or a parent
path such as `docs/`. They report to the integrating agent, which appends the
consolidated checkpoint after integration and fresh verification.

Every agent includes `context_policy` (see
[the context-policy reference](references/agent-team-context-policy.md)).
Render dispatch text with
`python3 scripts/harness_agent_team.py brief PLAN.json --agent ID`. For a
durable task contract, use this skill's `templates/harness-agent-brief.md`:
behavior, interfaces, and acceptance criteria, not line numbers. To record the
validation as evidence, add `--emit-evidence --evidence-dir DIR`.

If workers depend on an unresolved product surface, runtime topology, lane, or
shared state file, run the architecture alignment gate first. Do not let
parallel workers settle an architecture conflict through competing
implementations.

## Evidence And Report Gate

For an implemented, fixed, documented, or configured completion claim, give the
narrowest fresh gate with `command`, `exit_code`, `key_output`, and
`timestamp`. A diagnosed blocker needs concrete inspected evidence and the
exact blocker. A pure explanation uses `verification_not_applicable` and must
not invent a command. Do not reuse stale verification as fresh evidence.

When governed recovery or report evidence is required:

```bash
python3 scripts/harness_report.py --host <host> --limit 20
python3 scripts/harness_report.py --evidence-dir DIR --phase validation --json
```

Surface `conversion_health.status` and its reason when the helpers give it.
Treat `stalled` as a planning warning, not a failure. For governed work with a
feedback-stall signal, classify the feedback loops spent as informative, valid,
non-redundant, and retained, and name low-conversion segments.

| Work type | Minimum gate |
| --- | --- |
| Any repository change | `git diff --check` and repository status. |
| Code behavior | Existing tests for the touched modules. |
| CLI, script, harness | Success, missing input, malformed input, forbidden input, no partial write. |
| API boundary | Auth success, auth failure, bad request, server error where practical. |
| Browser or UI | Local server, network and console checks, key interactions, visible error state. |
| Data or public artifact | Allowlist, denylist, count parity, source hash or provenance. |
| Docs or config only | Link, path, and command consistency plus `git diff --check`. |

## Checkpoint Gate

Write a checkpoint only when a governed escalation signal calls for one:
resume or handoff, ownership conflict, external capture or private data,
destructive, remote, deployment, or release action, multi-agent execution,
architecture source conflict, or an unreadable profile record. Light and
standard work do not checkpoint by default.

```bash
python3 scripts/harness_checkpoint.py append \
  --phase handoff \
  --summary "SUMMARY" \
  --changed-surface "PATH_OR_SURFACE" \
  --verification-command "COMMAND" \
  --verification-exit-code "0" \
  --verification-key-output "KEY_OUTPUT" \
  --next-safe-task "NEXT_TASK"
```

The helper appends state; it does not commit or push.

## Exception Handling

For every planned code path or command, name the failure mode and the required
behavior:

- Missing source artifact: fail non-zero, print the path, write nothing.
- Malformed input: fail non-zero, print the field error, do not guess.
- Forbidden field or string: fail non-zero, print the offender and location.
- Empty dataset where data is required: fail non-zero with the count.
- Auth-required endpoint without a token: expect `401`; never fall back to a
  privileged mode.
- Public or private boundary breach: block the output and name the field.
- External service unavailable: report a retryable status, keep local state, no
  destructive cleanup.
- Partial write risk: write to a temporary path, validate, then promote.

If an error can affect users, define what they see. Silent failure is a
critical gap.

## Output Contract

Every completed task keeps these four result fields; concise prose is fine
when the mapping is clear:

1. `result`: the artifact, answer, or explicit blocker.
2. `scope_and_constraints`: material boundaries and forbidden actions.
3. `verification_receipt`: per the claim classes below; never stale or invented.
4. `remaining_risk_or_next_action`: an open risk, a needed decision, or the
   next safe action, when one exists.

| Profile | Required output | Helpers required before the first action |
| --- | --- | --- |
| `light` | The four result fields | None |
| `standard` | The four result fields | None; use the repository's focused checks |
| `governed` | The four fields plus the fields of the matching escalation row | The matching row in gates and escalation |

Without a matching escalation signal, light and standard output does not
narrate phase, lane, dirty status, recovery output, conversion health, or
checkpoints. Safety, permission, recovery, ownership, and fresh-verification
gates are never waived by concise output.

| Claim class | Required `verification_receipt` |
| --- | --- |
| `implemented_or_fixed` | Fresh `command`, `exit_code`, `key_output`, `timestamp`. |
| `documented_or_configured` | Fresh structural or contract validation with the same four fields. |
| `diagnosed_or_blocked` | Concrete inspected evidence and the exact blocker; the four fields when a command ran. |
| `verification_not_applicable` | Pure explanation only; say why verification does not apply. |

Any generated or edited artifact needs fresh validation and cannot use
`verification_not_applicable`. `evals/validate_completion_output.py` checks a
structured sample against these rules.
