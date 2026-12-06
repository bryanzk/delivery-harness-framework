# Gates and escalation

Low-frequency gates of the delivery harness framework. The main skill names
their triggers; this file holds the full gate.

## Architecture alignment gate

Use this gate before implementation or parallel dispatch when durable sources
no longer give one coherent decision surface: competing product surfaces, stale
handoffs, architecture branches, unclear local or live lane boundaries, slices
that mix technical layers instead of business outcomes, or an explicit request
to align business and application architecture before cutting work. Do not use
it for ordinary architecture planning without such a conflict.

The checkpoint is decision-focused, not a second requirements document. Keep
project paths, commands, customer names, and domain fixtures in the
repository's own instructions or in the resulting checkpoint artifact.

1. Read durable sources in source-of-truth order: repository instructions, repo
   index, state and handoff surfaces, requirements, contracts, ADRs,
   architecture and slice plans, then source and tests as needed.
2. Scan for conflicts across product surface, business process, application
   components, data ownership, execution lanes, deployment readiness, security
   boundary, current slices, and the latest handoff.
3. Record the decision in an ADR or checkpoint: chosen path, rejected options,
   open decisions, lane boundary, blockers, validation gate, and the owner of
   the next decision.
4. Make a stakeholder-readable architecture view when the decision affects
   product, business, engineering, security, or rollout coordination.
5. Recut work into vertical slices that begin with a user or business event and
   end in an independently observable result.
6. Review the checkpoint from the needed perspectives: product boundary,
   engineering architecture, security and privacy. Use a committee loop only
   when the user asks for one.
7. Append or update the repository's state surface with the decision, fresh
   evidence, dirty-state classification, next safe task, blockers, and any
   agent-team dispatch rules.

The checkpoint does not approve remote mutation, secret reads, deploys,
promotion of external captures, or customer data writes. Those keep their own
lane and readiness gates. Before dispatching workers after the checkpoint,
check that each has a durable task contract, a disjoint write set, a first
feedback loop, a green gate, and handoff expectations. The integrator owns the
final state append.

## External capture promotion gate

Live provider output, browser exports, API captures, model responses, customer
files, and other external data stay temporary until promoted. Promotion needs
all of:

1. Raw storage that is local only.
2. Contract, schema, or count validation.
3. A secret and private-data leak scan.
4. A policy or human review.
5. Promotion of a sanitized fixture or artifact only.
6. Fresh evidence of the decision.

If a step fails, keep useful local state, do not commit the raw capture, and
report the blocker.

## Deployment readiness gate

Before a remote mutation, customer-owned infrastructure, production auth, an
OAuth install, a database migration, a deploy, or a live cutover, confirm:

- owner, project, and environment
- auth actor and minimum IAM
- secret handling
- data store and rollback
- public or private boundary and audit trail
- smoke or canary check
- explicit approval, or the blocker

Missing readiness keeps the task in planning or local validation. A local demo
never becomes a live deployment by implication.

## Governed escalation table

Apply only the row of the active escalation signal. For several signals, use
the union of their helpers, fields, and gates before the risky action. "Status"
means the task command's `status` subcommand on the current host.

| Escalation signal | Required helpers | Additional output fields | Gates |
| --- | --- | --- | --- |
| `resume_or_handoff` | `harness_recover.py`, status, `harness_report.py`, `harness_checkpoint.py` | `phase`, `ownership`, `freshness_state` | Startup sequence, state snapshot, checkpoint |
| `unknown_or_overlapping_worktree_ownership` | `harness_recover.py`, `harness_checkpoint.py` | `ownership` | Dirty worktree, checkpoint |
| `external_capture_or_private_data` | status, `harness_report.py`, `harness_checkpoint.py` | `data_boundary` | External capture promotion, evidence and report, checkpoint |
| `remote_or_deployment_action` | status, `harness_report.py`, `harness_checkpoint.py` | `authorization_state`, `rollback` | Execution lane, deployment readiness, checkpoint |
| `multiple_agents_or_overlapping_write_sets` | `harness_agent_team.py`, `harness_checkpoint.py` | `agent_write_sets` | Agent team, checkpoint |
| `durable_architecture_source_conflict` | `harness_recover.py`, `harness_requirements.py`, `harness_checkpoint.py` | `source_conflict`, `decision_state` | Source of truth order, architecture alignment, checkpoint |
| `destructive_or_irreversible_action` | `harness_recover.py`, status, `harness_report.py`, `harness_checkpoint.py` | `authorization_state`, `rollback` | Execution lane, deployment readiness, checkpoint |
| `profile_record_unreadable` | `harness_recover.py`, status, `harness_report.py`, `harness_checkpoint.py` | `profile_state`, `freshness_state` | Startup sequence, state snapshot, checkpoint |
