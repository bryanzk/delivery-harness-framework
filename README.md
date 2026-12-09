# Delivery Harness Framework (DHF)

DHF is a set of rules and reference code for delivery work done by AI coding
agents. Seven functions keep the agent inside limits that the owner sets, and
they keep a record that a new session can continue from. The rules do not depend
on one agent host; an adapter connects each host.

中文说明：[README.zh-CN.md](README.zh-CN.md)

Public guide: [deliveryharness.com](https://deliveryharness.com). Its
[Architecture Status page](https://deliveryharness.com/dhf-architecture-status-en.html)
says what is implemented, what runs, and what is not verified in the reference
setup.

## Status

- The current release is `v0.8.0`; the first one was `v0.1.0`. A release has a
  tag and a sha256 manifest of every file
  (`scripts/build_release_manifest.py`). `CHANGELOG.md` lists the changes.
- In this repository: the specification, the host conformance table, the
  host-neutral Guard core, the Codex adapter, the Claude Code adapter with its
  installer, the agy (Antigravity CLI) adapter with its installer, the packet and evidence schemas, the tools that check them, and
  three skills with the workspace helpers they use.
- The `mechanism` paths in the Codex cells of the conformance table
  (`codex/hooks/...`, `codex/bin/...`, `scripts/sync_codex_home.sh`) are paths
  in the source repository. Here the adapter is under `dhf/adapters/codex/`,
  and the script `scripts/sync_codex_home.sh` is not in this repository.
- The specification, `docs/dhf-spec.md`, is in Chinese. `docs/dhf-spec.en.md` is
  its English translation, line by line. The Chinese text is the authority.

## What DHF holds constant

The source of these six points is `docs/dhf-spec.md` (English:
`docs/dhf-spec.en.md`).

1. **Seven functions, always all seven.** Position, Restrict, Observe, Thread,
   Empower, Contain, Transact (PROTECT). The functions do not change. How a
   function is wired can differ on each host.
2. **Three kinds of landing point.** Outside the host: CI, branch protection,
   credential scope. Inside the host: a hook. In text: the specification,
   `AGENTS.md`, `CLAUDE.md`, a skill. A host that has no hooks can still use
   DHF, with the points outside the host and the text.
3. **A fault in the core blocks by default.** When the core fails, a write or a
   delete is blocked and the reason says that the core failed. Other calls
   continue and leave a record.
4. **Only the owner sets the profile.** The profiles are light, standard, and
   governed. The owner declares one for a workspace. An agent cannot set it,
   and a word in a prompt cannot change it.
5. **The owner can turn each hook on or off.** DHF reports a hook that the owner
   turned off as turned off. DHF does not report it as a fault and does not
   turn it back on.
6. **"Implemented in source" is not "active at runtime".** A cell of the
   conformance table says `enforced_verified` only after a probe passed on the
   host and its receipt is in the table. A receipt counts for the host version
   and the machine that it names.

## What the evidence covers

`docs/dhf-conformance.json` has one cell for each function on each host, the
probes, and the receipts. Read it with:

```
python3 scripts/dhf_conformance.py doctor --host claude-code-local --host-version 2.1.340
```

Limits of the evidence:

- The Codex CLI receipts come from the reference setup of the source
  repository: one Mac, Codex CLI 0.172.0. Most of them name an
  earlier build of the Guard. Two receipts of 2026-12-02 were taken on the
  build of `v0.3.0`, installed there through the source repository: the owner
  command rule and the profile line at session start. See
  `docs/adapters/codex.md`.
- The local Claude Code receipts were taken on 2026-12-09 from an installation
  made from this repository: Claude Code 2.1.340, one Mac, the private probe
  repository `bryanzk/dhf-host-probe` with the adapter build `main@135bb33`
  (no tag yet), sessions started with `claude -p`. All seven functions have receipts there,
  and all 18 local probes passed. The executing agent session ran the probes,
  not the owner; the owner steps were run by Claude on the owner's one-time authorization, not by the owner at a terminal. See `docs/adapters/claude-code.md`.
- The agy receipts were taken on 2026-12-08 on the owner's Mac with the
  global install of this repository's adapter build of `v0.8.0`: agy 1.5.26,
  headless sessions started with codex-bridge's arguments. Restrict, Observe,
  and Transact have receipts; the other four functions are not wired on agy.
  A launcher that cannot start lets every agy call through; `doctor --host
  agy-cli` checks for it. See `docs/adapters/agy.md`.
- Release `v0.4.0` changed both adapters (worktree notes, owner facts, and
  source and time marks at session start). The fifteen local Claude Code
  probes ran on the build of `v0.4.4` on 2026-12-03. On Codex, two probes ran
  on builds since `v0.4.0`: the profile line at session start (`v0.4.1`) and
  the note round trip (`v0.4.4`).
- On Codex, an agent in a session started with the `workspace-write` sandbox
  can write a note only after the owner makes the notes directory a writable
  root of the sandbox. Since `v0.4.4` a note write touches that directory only.
  See `docs/adapters/codex.md`. One host probe of 2026-12-03 covers it on the
  reference machine, where the owner made that setting.
- Release `v0.5.0` changed the governed rules of both adapters: a write is
  judged in the workspace of its target too, and a governed session with no
  phase that permits writes cannot run shell text that visibly writes a file.
  These rules have tests on both adapters. Their host probes are listed in the
  conformance table; see `CHANGELOG.md` for which of them have receipts.
  Release `v0.5.1` makes session start and `status` say when the owner's
  governed record has expired.
- On Claude Code, Position, Empower, and Contain leave an audit trail only;
  they are not a hard boundary.
- A cloud session with one repository has receipts for Restrict, Observe, and
  Thread (2026-12-06, Claude Code 2.1.337, the adapter build of `v0.6.0`, a
  cloud scheduled-task run that the executing agent session started). Position, Empower, and Contain are not wired there. A cloud thread in a claude.ai Project runs no
  repository hook.
- A Claude Code receipt names the adapter build that was probed. A receipt of
  another build does not count for this one
  (`scripts/dhf_conformance.py require-receipt`).
- Evidence becomes stale 30 days after the receipt, and when the host version
  changes.
- The section "Gaps between the specification and the current state"
  (「规范与现状的差距」) of the specification lists the rules that the code does
  not do yet.

## Contents

| Path | Content |
| --- | --- |
| `docs/dhf-spec.md` | The specification (Chinese, the authority) |
| `docs/dhf-spec.en.md` | The specification, English translation |
| `docs/dhf-conformance.json` | Host conformance table: cells, probes, receipts |
| `docs/adapters/codex.md` | The Codex adapter: its files, how to install it, and what it does not cover |
| `docs/adapters/claude-code.md` | The Claude Code adapter: what it covers and what it does not |
| `docs/adapters/agy.md` | The agy (Antigravity CLI) adapter: what it covers, how to install it, and what it does not cover |
| `dhf/core/` | Host-neutral Guard core, the governed shell rule, the records of the owner's declarations, the evidence record, and the session bearing |
| `dhf/adapters/codex/` | Codex adapter: hooks, `codex-task`, runtime files, and the hook registration |
| `dhf/adapters/claude_code/` | Claude Code adapter and its hook registration |
| `dhf/adapters/agy/` | agy adapter: the launcher, the Guard, the observer, and the hook registration |
| `schemas/` | JSON schemas of the DHF packet and of evidence records |
| `skills/delivery-harness-framework/` | The lifecycle skill: stage gates, templates, and the skill map (`references/skill-map.md`) |
| `skills/committee-review-loop/` | A skill that scores and revises an output to a calibrated target |
| `skills/project-unknowns-triage/` | A skill that finds the unknowns of a project in four known/unknown quadrants and ranks the next P0 and P1 against its priorities |
| `scripts/harness_*.py` | Seven workspace helpers that the lifecycle skill uses: recovery, checkpoint, requirements, agent team, report |
| `scripts/dhf_conformance.py` | Check and read the conformance table; record receipts |
| `scripts/codex_host_probes.py` | Run the host probes of the Codex adapter against the installed Codex |
| `scripts/agy_host_probes.py` | Run the host probes of the agy adapter against the installed agy |
| `scripts/build_guard_bundle.py` | Check that each adapter carries the current core |
| `scripts/install_claude_code_guard.py` | Install the Claude Code adapter into a repository |
| `scripts/install_agy_guard.py` | Install the agy adapter on this machine |
| `scripts/hook_registration.py` | Check the hook registration of a Codex `config.toml` |
| `scripts/validate_dhf_packet.py` | Validate a DHF packet |
| `scripts/build_release_manifest.py` | Build and verify the sha256 manifest of a release |
| `tests/` | Tests |

## Use

Python 3.9 or later. The standard library is sufficient.

```
python3 -m unittest discover -s tests                      # all tests
python3 scripts/dhf_conformance.py check                   # the table is consistent
python3 scripts/build_guard_bundle.py --check              # adapters carry the current core
python3 scripts/install_claude_code_guard.py --repo <path> # report only; --write needs --digest
python3 scripts/install_agy_guard.py                       # report only; --write needs --digest
python3 scripts/validate_dhf_packet.py <packet.json>       # validate a packet
python3 scripts/build_release_manifest.py build            # sha256 of every tracked file
```

`.claude/settings.json` of a repository is a control file. The owner of that
repository runs the installer with `--write`. A release is one transaction, and
`--digest` is the value that the owner approved, from the manifest of the
release (`docs/adapters/claude-code.md`, "Install").

The agy adapter is installed for every agy session of the machine, in
`~/.gemini/`, which is a control plane: the owner of the machine runs the
installer with `--write`, and an uninstall too (`docs/adapters/agy.md`,
"Install").

The Codex adapter has no installer. `docs/adapters/codex.md` gives the steps
and the commands that check an installation. `~/.codex` is a control plane:
only the owner of the machine installs into it.

## Skills and workspace helpers

The lifecycle skill defines the gate of each stage of delivery work. It does not
choose the skill that does the work; `references/skill-map.md` lists optional
skills per host, with their sources. The skills have CI tests; whether a host
loads them was checked on the hosts and dates in `CHANGELOG.md`.

Install:

1. Copy `skills/delivery-harness-framework/`, `skills/committee-review-loop/`,
   and `skills/project-unknowns-triage/`
   to `~/.codex/skills/` (Codex) or to `~/.claude/skills/` or the repository's
   `.claude/skills/` (Claude Code).
2. Copy the seven `scripts/harness_*.py` together to the `scripts/` directory
   of the workspace. They import each other. With them, the session start text
   of both adapters carries `helper` lines from `scripts/harness_recover.py`.
3. Copy `skills/delivery-harness-framework/templates/harness-state.md` to the
   workspace's `docs/harness-state.md`.

The installer of the Claude Code adapter does not install the skills or the
helpers.

## Where the files come from

This repository is a clean copy, without Git history, of files from
[`bryanzk/MyCodexEnv`](https://github.com/bryanzk/MyCodexEnv) at commit
`05deed7`.

This section describes release `v0.1.0`. Later changes are in `CHANGELOG.md`:
several of the files below changed after that release.

Copied byte for byte at `v0.1.0` (the sha256 was the same as in the source):

- `dhf/core/guard_core.py`, `dhf/core/command_rule.py`
- `dhf/adapters/claude_code/dhf_guard.py`,
  `dhf/adapters/claude_code/settings.fragment.json`
- `scripts/install_claude_code_guard.py`
- The four files in `schemas/`. In the source they are in `codex/runtime/`.
- In `dhf/adapters/codex/` (in the source: `codex/`): `bin/codex-task`, all
  files in `hooks/` except `registration_check.py`, and
  `runtime/tool-policy.json` and `runtime/harness-scope.json`.
- `tests/fixtures/guard_light_profile_decisions.json`

Changed:

- `docs/dhf-conformance.json`, two changes only. No receipt was changed.
  1. The `source` paths in `supporting`. A file that will be in this repository
     has its path here. A file that stays in the source repository is written
     as `bryanzk/MyCodexEnv@ef3ab56:<path>`.
  2. One cell note, `cells.claude-code-project.restrict.note`: "a thread of the
     … Project", which named an internal project, is now "a thread of a
     claude.ai Project".
- `docs/dhf-spec.md`: sections 1 to 10 are the same. In the header, the line
  about the public site pages changed. In 「规范与现状的差距」, ticket numbers
  are removed and one path is updated. The section 「已确认」 is removed: its
  one item referred to pages of the public site.
- `docs/dhf-spec.en.md` is not in the source. It was written in this repository
  as a translation of `docs/dhf-spec.md`, and a test keeps the two files
  aligned line by line.
- `docs/adapters/claude-code.md` (in the source: `docs/dhf-claude-code-adapter.md`):
  the status is rewritten from the conformance table.
- `scripts/dhf_conformance.py`: the path of the Codex Guard source is the path
  in this repository. A timestamp that ends with `Z` is read on Python 3.9 and
  3.10 also. The Codex version comes from `codex --version`: the script of the
  source repository that finds the Codex binary is not here.
- `scripts/build_guard_bundle.py`: the paths of the Codex adapter are the paths
  in this repository.
- `dhf/adapters/codex/config.hooks.toml`: the hook registration, taken out of
  `codex/config.template.toml` of the source. Two hooks of the source are not
  registered because they are not in this repository: the session name rule
  and the hook that adds text before a prompt.
- `dhf/adapters/codex/runtime/hook-registration.json`: generated from
  `config.hooks.toml`.
- `dhf/adapters/codex/hooks/registration_check.py` and
  `scripts/hook_registration.py`: the paths and the text of the report name
  this repository. The logic is the same.
- `dhf/adapters/codex/runtime/action-registry.json`: an example. The register
  of the source describes the source repository.
- `dhf/adapters/codex/runtime/harness-guard-targets.json`: lists every file of
  the adapter. In the source it lists the seven files that one promotion
  writes.
- `scripts/validate_dhf_packet.py`: the default schema is
  `schemas/dhf-packet.schema.json`.

Some identifiers of the source repository's issue tracker stay in the copied
files and in the conformance table (for example `SHI-627`). They are kept
because receipts record the sha256 of those files.

## License

Apache-2.0. See `LICENSE` and `NOTICE`.
