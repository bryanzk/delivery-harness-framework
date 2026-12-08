# Skill map

Optional skills for the stages of the delivery harness framework, per host.
This is a reference, not a contract: the main skill defines the gates, and any
skill here is one way to do the work of a stage. Local instructions
(`AGENTS.md`, `CLAUDE.md`, or a local routing skill) take precedence.

`routed-skills.json` in this directory is the machine-readable copy, with the
source commit, license, invocation name per host, and the date the copy
installed on a host was found byte-identical to that source commit
(`verified_on`; `null` means not installed there, a different version is
installed, or not checked).

How to use it:

1. Identify the host from the tools of the current session (see the main
   skill). An unknown host uses the generic practice of the stage.
2. Take the entry in that host's column.
3. If it is not installed, follow the generic practice and tell the user what
   they can install.
4. "Ask the user to run `/name`" marks a skill that the model cannot invoke
   itself (`disable-model-invocation: true` upstream). Ask the user to run it.

Nothing here is copied into this repository; each entry names its source.

## Sources

- mattpocock/skills, MIT, v1.3.2 (commit `d1478fc`). Install as a plugin on
  Claude Code (commands take the `mattpocock-skills:` prefix) or as skills on
  Codex. The engineering skills (`/to-spec`, `/to-tickets`, `/implement`,
  `/implement-spec`, `/wayfinder`) expect the repository to have run
  `/setup-matt-pocock-skills` once.
- pstack, in cursor/plugins, MIT (`pstack/LICENSE`), commit `aa9d1df`. Only its
  five verification skills are used, not the whole plugin (see Verification).
- openai/skills curated skills, Apache-2.0 per skill, commit `49f948f`.
- anthropics/claude-plugins-official, Apache-2.0, commit `6690391`.
- anthropics/knowledge-work-plugins, Apache-2.0, commit `93a4bd1`.
- ChromeDevTools/chrome-devtools-mcp, Apache-2.0, commit `dff6128`.
- pbakaus/impeccable, Apache-2.0, commit `2c8eadf`.

## By stage

| Stage | Codex | Claude Code |
| --- | --- | --- |
| Research | `research` | `research` |
| Requirements | `grilling`; with ADRs and glossary: ask the user to run `/grill-with-docs`; terms and ADRs: `domain-modeling` | same |
| Backlog and spec | ask the user to run `/to-spec`, then `/to-tickets` | same |
| Engineering plan | larger than one session: ask the user to run `/wayfinder`; otherwise `/to-spec` + `/to-tickets` (user) and `codebase-design` | same |
| Prototype | `prototype` | `prototype` |
| Implementation | `tdd`; from a spec or tickets: ask the user to run `/implement` or `/implement-spec` | same |
| Debug | `diagnosing-bugs` | `diagnosing-bugs` |
| Design | `impeccable` | `impeccable`; also `design-critique` |
| Design critique | `impeccable` (its `critique` and `audit` commands) | same; also `design-critique` |
| QA and browser | `chrome-devtools`; `playwright` | `chrome-devtools`; Claude in Chrome (built in); the `playwright` plugin |
| Verification | pstack verification skills (see below) | same |
| Security and privacy | `security-best-practices`; threat model: `security-threat-model` | `/security-review` (built in); plugins `security-guidance`, `claude-security` |
| Review | `code-review`; built in: `/review`, `codex review` | `code-review`; built in: `/code-review` |
| Committee loop | `committee-review-loop` (this repository) | same |
| Unknowns triage | `project-unknowns-triage` (this repository) | same |
| Ship and deploy | `pr` for the PR text | same |
| Documentation | none; update the documents a change affects in the same change | `documentation` (knowledge-work-plugins, `engineering`); for CLAUDE.md only: plugin `claude-md-management` |
| Handoff and learning | ask the user to run `/handoff`; review a session: ask the user to run `/retro` | same |
| Docs written for agents | `writing-for-agents` | same |

"Same" means the same skill name; the invocation differs by host (Codex:
`$name`; Claude Code with the matt plugin: `/mattpocock-skills:name`). See
`routed-skills.json` for each exact form.

## Verification

Use the five verification skills of pstack. Do not install the whole pstack
plugin.

| Skill | Use |
| --- | --- |
| `principle-prove-it-works` | Before declaring work done: check the real artifact, not a proxy. Ask the user to run it. |
| `create-verification-skill` | The project has no scripted way to prove behavior: generate a project verification skill. Ask the user to run it. |
| `maintain-verification-skill` | The generated verification skill has drifted from the app. Ask the user to run it. |
| `create-formal-verification-skill` | Tests cannot reach a race, retry, state machine, parser, or unsafe code: verify one property formally. Ask the user to run it. |
| `maintain-formal-verification-skill` | Code covered by formal verification changed. Ask the user to run it. |

Install, both hosts: copy the five directories from
`harness/pstack/claude-code/skills/` at commit `aa9d1df` of cursor/plugins into
`~/.claude/skills/` or `~/.codex/skills/`, and put a copy of `pstack/LICENSE`
in each directory. Without the plugin there is no `pstack:` prefix: run them as
`/principle-prove-it-works` and so on.

A stand-alone copy loses two things. Handle them as follows; the pstack text is
not changed:

- Four of the skills start by asking you to read pstack's host notes
  (`../../docs/harness/claude-code.md`), which are not copied. What they need
  from it is one path: `create-verification-skill` writes the project skill to
  `.cursor/skills/verify-<app>/`, and `maintain-verification-skill` looks for it
  in `.cursor/skills/verify-*/`. On Claude Code use `.claude/skills/` instead.
  On Codex use the directory Codex reads project skills from (not yet checked
  on a host).
- `create-formal-verification-skill` tells the next agent to read TLA+ results
  with pstack's `statechart` skill. That skill is not a verification skill and
  is not copied. Read the model checker's output directly, and do not write
  `/statechart` into the generated project skill.

Not yet checked on a host: whether Codex honors `disable-model-invocation`.

## Not mapped

These lifecycle needs have no named skill. Follow the gate in the main skill:

- Product boundary decisions.
- Architecture alignment (see gates and escalation).
- Ship and deploy beyond the PR text: use the repository's release workflow.
