# Changelog

## Unreleased

Resource meter for Claude Code (SHI-718): the model sees the real elapsed
time, the owner's time budget, and context usage, as the Anthropic article
"Unhobbling agent harnesses" (2026-12-08) recommends. The plan was drafted by
Claude Fable 5.2 and reviewed in five committee rounds; see SHI-718.

- New core `dhf/core/resource_meter.py` (host-neutral) and its verbatim copy
  `dhf/adapters/claude_code/dhf_resource_meter.py` (a bundle target).
- New hook `dhf/adapters/claude_code/dhf_meter.py`, registered for
  `SessionStart` (after the bearing hook, in the same group), `SubagentStart`,
  `SubagentStop`, `UserPromptSubmit`, and `PostToolBatch`. Facts with source
  marks only; no advice; it always exits 0 and writes only under
  `dhf/meter/`. A block at every start, then at most one every 10 minutes per
  session or sub-agent, plus one when the budget changes.
- `dhf-task budget <duration|clear>` and `dhf-task meter <on|off>`: new owner
  commands, terminal only and audited. `dhf-task status` shows both.
- New opt-in `bin/dhf-meter-statusline`: installed into `~/.claude/dhf/bin/`,
  never registered (the `statusLine` slot is the owner's); `--then` keeps the
  owner's existing status line.
- Installer: `.claude/hooks/dhf_meter.py` is a managed mark; three new install
  targets. The adapter digest changes; the cc-local probes ran again on this
  build (below).
- Conformance table: supporting entry `resource-meter-claude-code-local`,
  `observed` (below). The seven cells and the spec are unchanged.
- Host probes of 2026-12-09 (SHI-722), Claude Code 2.1.340, build
  `main@135bb33` released into the probe repository with the digest of a
  locally built manifest: all 18 cc-local probes passed and
  `require-receipt --host claude-code-local` passes. The delivery probe of the
  meter observed the start block, the budget line, `PostToolBatch` context and
  its interval, the `resumed:` line, the reset at `/compact`, and
  `SubagentStart` context in the sub-agent. In `claude -p` the host does not
  run the status line, so whose figure it shows while a sub-agent runs is not
  observed. The executing session ran the release, the probes, and
  `dhf-task` through a pseudo terminal on the owner's one-time authorization.
- Tests: `tests/test_core_resource_meter.py`, `tests/test_claude_code_meter.py`;
  the registration counts in `test_claude_code_task.py` and
  `test_claude_code_bearing.py` follow the new entries.

The lifecycle skill catches up with v0.8.0 and with the session start text.
Found by the `prompt-audit` of the `claude-api` skill, run against Claude
Opus 5.5. No change to a hook, a Guard, an adapter, or the installer.

- `skills/delivery-harness-framework/SKILL.md`: agy is the third host. The
  Hosts table has an agy column (no task command, light profile only,
  `~/.gemini/dhf/evidence`, `--host agy-cli`); the host is identified from
  `run_command`, `write_file`, and `edit_file`; the skill map has no agy
  column, so agy uses the generic practice of a stage; agy has no session
  start hook. The helpers accepted `--host agy-cli` since v0.8.0.
- The same file: the session start text also marks a line `no source` when
  nothing is recorded for an item, as `dhf/core/bearing.py` writes it.
- The same file, owner decision 2026-12-08: in `development`, remote changes
  (push, publish, deploy, writes to external systems) still need approval;
  read-only network requests such as fetching documentation no longer do. No
  code read `allow_network`, so the old line was a gate in prose only. The
  Codex `tool-policy.json` is unchanged.
- New skill `skills/project-unknowns-triage/`: it finds the unknowns of a
  project in four known/unknown quadrants, ranks them against the priorities
  of the project, and names the next P0 and P1 with one action each. The
  method follows the Anthropic article "A field guide to Claude Fable: finding
  your unknowns". The skill does not change project code.
- Lifecycle skill: new stage "Unknowns triage" in the stage classifier, for an
  explicit request. `references/skill-map.md` and `routed-skills.json` name
  the new skill for that stage.
- `tests/test_lifecycle_skill.py`: the frontmatter check covers the new skill;
  a new test checks its evals file.
- The lifecycle evals get a positive routing case for the new stage
  (`routing-positive-unknowns-triage`). Both READMEs list the new skill in the
  table and in the install step, and count three skills.
- Host check of the new skill: Codex loaded it on 2026-12-07 (`verified_on`
  in `routed-skills.json`). Claude Code 2.1.340 loaded it on 2026-12-08: the
  copy in `~/.claude/skills/` has the sha256 of each file of the source
  commit, and `/project-unknowns-triage` in a new session loaded that copy.

Host probes:

- `scripts/agy_host_probes.py` and `scripts/codex_host_probes.py` read the
  host version again at the end of a run. When it changed during the run,
  every result of the run fails, and the text says to run the probes again.
  On 2026-12-08 agy updated itself from 1.5.25 to 1.5.26 during a session of
  probe runs. A run that spans an update does not show which version a result
  is for.

## v0.8.0

The adapter for agy (Antigravity CLI), Restrict and Observe (SHI-644). The
owner installed it on the reference machine on 2026-12-08. Restrict, Observe,
and Transact of `agy-cli` are `enforced_verified`: all ten host probes and the
installed-artifact probe passed on agy 1.5.26 and adapter build
`2aeaa27148b7`. Position, Empower, Contain, and Thread are not wired on agy.

- Conformance cells of `agy-cli`: the old note said that a hook error blocks
  the call. That was true on agy 1.5.19. On 1.5.25 a failed hook lets the call
  through, and the cells now say so.
- `restrict.agy-allow-cannot-override` failed in the first run on 1.5.25: the
  deny stood and nothing was written, but the project allow group did not run.
  agy runs the global groups first. After a global deny it does not run the
  project groups. The probe now checks that the allow group was loaded and does
  not require it to run on the denied call (#48).

- `dhf/adapters/agy/`: a launcher that agy runs for every tool call, the inner
  Guard (the core, generated), the observer, and the `dhf` hook group. agy
  1.5.25 lets a call through when a hook fails, so the launcher applies the
  Guard fault rule itself: when the inner Guard prints no decision (it
  crashes, hangs for 10 s, or prints something else), `write_file` and
  `edit_file` are blocked with `guard_fault` and other calls go through. A
  deny that the inner Guard printed stands; the decision is written before
  the evidence of a fault. A launcher that
  cannot start is a gap of this host that the owner accepted; `doctor`
  checks for it from outside agy.
- Protected for agy sessions: agy's configuration directory, its trusted
  workspaces, its programs and built-in plugins, `~/.gemini/dhf/`, every
  workspace's `.agents/hooks.json`, and the fixed lists of the Codex and
  Claude Code Guards (a test keeps agy's lists a superset of theirs); the
  `protected_roots` that the owner declares for those hosts are not read.
- Evidence: a pre-call record for each allowed call, the core's block record,
  and the observer's result record. `harness_report.py` and
  `harness_feedback.py` count a call with both records once.
- `scripts/install_agy_guard.py`: a global install as one transaction into
  the shared `~/.gemini/config/hooks.json`, changing only the `dhf` key, with
  a re-read before the rename and an uninstall that needs the installed
  build's digest.
- `scripts/agy_host_probes.py` and eleven `agy-cli` probe definitions in the
  conformance table; `dhf_conformance.py`: the agy host version, the adapter
  digest, local receipts that name the adapter build, `probe-installed --host
  agy-cli`, and `doctor --host agy-cli`, which exits 1 when the installation
  cannot run or fail closed, also when the `dhf` group does not run the
  launcher before every call.
- `harness_recover.py --host agy-cli` reads agy's evidence directory.
- `docs/adapters/agy.md`; both READMEs.

## v0.7.2

Fresh Claude Code receipts on the adapter build of v0.7.1, and the host
acceptance of v0.7.1 on the reference machine, 2026-12-07 (Codex CLI
0.173.0, Claude Code 2.1.337). No code change.

- `docs/dhf-conformance.json`: all 18 local Claude Code probes passed on
  Claude Code 2.1.337 with the adapter build of v0.7.1 (`ee47205ef525`), in
  the probe repository. The executing session ran them; the owner steps
  (`dhf-task profile`, `declare`, `revoke`, `grant`, `revoke-grant`) were run
  by Claude on the owner's one-time authorization for this run.
  `require-receipt --host claude-code-local` passes again. The cloud receipts
  of v0.6.0 still count.
- The SHI-714 case on both hosts, in a scratch repository with the last note
  dropped (the note file holds `{"findings": []}`) and a recovery helper that
  sleeps 5 s: Claude Code (`claude -p`) and Codex (`codex exec`) both record
  `timeout` with no sources, and the session record holds no bearing. On
  Codex, a probe session a minute earlier on the same installation did get
  its bearing.
- Codex, after the consumer took v0.7.1: `codex_host_probes.py run` without
  `--owner-steps` passed all 8 probes it runs; the 6 probes that need the
  owner's commands were not run on this build.
- READMEs and `docs/adapters/claude-code.md`: date, host version and build of
  the Claude Code receipts.

## v0.7.1

The note reader and its two adapter copies changed. The Claude Code adapter
build is therefore new: `require-receipt --host claude-code-local` fails for
this build until the local probes run again. The Codex receipts name no
adapter build and still count for Codex CLI 0.173.0.

- Thread notes: a note file whose lists were all dropped now reads as no
  notes. After the last note is dropped, a helper that runs out of time gives
  a `timeout` receipt and no text, as with no note file (SHI-714). `note show
  --json` leaves out a list with no items. The change is in
  `dhf/core/thread_notes.py` and its two adapter copies.
- `scripts/harness_recover.py` and `scripts/harness_report.py` no longer
  accept `--codex-home`, as v0.7.0 announced. Use `--evidence-dir DIR` or
  `--host codex-cli`.

Host acceptance of v0.7.0 on the reference machine, 2026-12-06 (Codex CLI
0.173.0, Claude Code 2.1.337). The acceptance itself changed no code.

- Receipts: `require-receipt` passes for `claude-code-local` 2.1.337 and
  `codex-cli` 0.173.0. The nine adapter files in the Claude Code probe
  repository are byte-identical to v0.7.0. Of the fourteen Codex hook files,
  thirteen are byte-identical; `registration_check.py` differs because the
  consumer installs its own copy.
- Recovery at session start, with the seven helpers and a state file made from
  the template: both hosts injected the `helper` items (Codex 0.056 s, Claude
  Code 0.059 s; receipt `delivered`, sources `helper`). Without a State Log or
  `docs/repo-index.md` the hooks gave no error. With a helper that sleeps 5 s:
  with a worktree note, both receipts say `notes_only`, the note is shown, and
  no line has the source `helper`; with no note file, Claude Code records
  `timeout` and injects nothing. Known gap: after the last note is dropped,
  the note file stays as an empty list, and a helper timeout then injects an
  empty bearing and records `notes_only` with no sources instead of
  `timeout` (fixed in the first item above). The owner phase was not declared in this run; the bearing keeps
  it on its own `phase=` line, apart from `helper_phase=`.
- Skills: `codex exec` lists both skills and the five pstack skills, and
  answers `codex-task` from the lifecycle skill; `claude -p` loads it with the
  Skill tool and answers `dhf-task`. For a design review on Claude Code,
  where `impeccable` is not installed, the agent used the generic practice and
  named `impeccable` to install.
- Committee plan review outside the consumer repository, started in Chinese
  on Claude Code: the owner's routing skill sent it to
  `committee-review-loop`, which read the consumer's Plan Governor addendum
  and gave an admission verdict for each finding. In `claude -p` this needed
  `--add-dir ~/.claude/skills`; without it the read of the addendum was
  refused and the agent used the routing skill's summary.
- `routed-skills.json`: `verified_on` is set where the installed `SKILL.md`
  is byte-identical to the recorded source commit: the five pstack skills and
  `committee-review-loop` on both hosts, and 8 of the 19 matt skills on Codex
  and 10 on Claude Code. The other matt copies are an earlier 1.3.2 snapshot
  (Codex) or the owner's fork (Claude Code). Built-in entries, the installed
  `playwright` and `impeccable` on Codex, and `design-critique` and
  `documentation` on Claude Code were not compared. `skill-map.md` now says
  what `verified_on` checks.

## v0.7.0

No change to a hook, a Guard, an adapter, or the installer: the host receipts
of v0.6.2 stay valid. The repository now ships two skills and the workspace
helpers they use.

- `skills/delivery-harness-framework/`: the lifecycle skill, in a generic
  English version. It defines the gate of each stage and names no skill
  (specification section 9). `references/skill-map.md` and
  `references/routed-skills.json` list optional skills per host (Codex and
  Claude Code) with source commit and license; no entry is verified on a host
  yet (`verified_on` is `null`). Templates for the state file, the
  requirements document, and the agent brief are in `templates/`.
- `skills/committee-review-loop/`: scores and revises an output to a
  calibrated target, with rating caps, a frozen rubric, and a blind final
  review. Its validator reads only its own skill directory.
- `scripts/harness_*.py`: seven workspace helpers (recovery, feedback,
  checkpoint, checkpoint contract, requirements, agent team, report). They do
  not import `dhf/core`. The evidence directory is `--evidence-dir`, or
  derived from `--host codex-cli` or `--host claude-code-local`; without one,
  recovery reads only the workspace and Git and reports verification as
  unknown. Both adapters call `scripts/harness_recover.py --bearing` when it
  exists. `--codex-home DIR` still works as `--evidence-dir DIR/harness/evidence`
  in this release and will be removed in the next one.
- Docs: the READMEs say how to install the skills and helpers; the adapter
  docs and the conformance note for the Claude Code thread no longer say this
  repository has no recovery helper.

Provenance: the skills and helpers are generic versions of the owner's own
private skills and scripts, written by the owner and Claude, and published
under this repository's license. The skill map names third-party skills by
source and commit and copies none of their text.

## v0.6.2

No change to a hook or a Guard. The Claude Code receipts are new: they would
have gone stale between 2026-12-31 and 2027-01-02.

- Conformance table: all 18 local probes and all 5 cloud probes passed on
  Claude Code 2.1.337 with the adapter of v0.6.0, the same build as in this
  release (2026-12-06). The executing session ran them; the owner steps
  (`dhf-task profile`, `declare`, `revoke`, `grant`, `revoke-grant`) were run
  by Claude on the owner's one-time authorization, not by the owner at a
  terminal. The cloud probes ran in a cloud scheduled-task run.
- `dhf_conformance.py record` refuses a Claude Code local receipt without
  `--adapter-digest`. Two receipts of v0.6.1 named no build, and
  `require-receipt` did not count them.

## v0.6.1

No change to a hook or a Guard. Timing tests that failed on shared CI runners
with an unchanged Guard now judge the best of a few runs, and the host receipts
of the v0.6.0 builds are in the conformance table (SHI-704).

- `test_codex_performance`: the median overhead of the Guard may be up to one
  empty Python start (was 0.75 of it). GitHub Ubuntu runners gave 0.62 to 0.77
  over 40 runs; the ratio grows with the size of the Guard file, which Python
  compiles on every start. The p95 overhead is judged on the best of up to
  three runs (was two), and the SessionStart budget of 0.18 s on the best of up
  to three starts (was one). `test_session_start_thread_notes` judges the best
  of its three starts (was the middle one). The runtime budget of 0.18 s does
  not change.
- Conformance table: all 14 probes of `codex_host_probes.py` passed on Codex
  CLI 0.173.0 with the Guard of v0.6.0 (2026-12-05); the 6 that need the
  owner's commands were run by Claude on the owner's one-time authorization,
  not by the owner at a terminal. On Claude Code 2.1.337 with the adapter of
  v0.6.0, the two local probes that v0.5.0 added passed (2026-12-06); the
  owner set the profile at a terminal.
- `scripts/codex_host_probes.py` stops a Codex session after 120 s (was 300 s)
  and says whether the model gave no reply or the session did not finish. A
  full run of 15 sessions took 3 minutes on 2026-12-05; on a day when the
  model did not reply, one run took over 20 minutes.
- The probes for shell writes and cross-workspace writes are in the probe
  lists of the Position and Contain cells on Codex and on Claude Code local:
  a new host version needs a passing receipt of them too.

## v0.6.0

The phase comes only from the owner's terminal (SHI-708). The Codex Guard read
the phase line in the first message of a session (`任务模式: <phase>`) before
the terminal declaration, so after the owner declared `review` or revoked in a
terminal, a session that started with `task-mode: development` could still
write. The Codex adapter no longer reads that line: the phase is the one the
owner declared last with `codex-task declare`, as on Claude Code.

- The Guard's `governance()` reads only the terminal declaration;
  `task_state.resolve_declared_phase` and the phase-line reader are removed.
  The group grant line (`成组授权: <group>`) is read as before.
- Session-start text on Codex shows `phase=` from the owner record, as on
  Claude Code. The lines `phase_session` and `phase_record`, and
  `phase=unknown (...)`, are gone.
- Specification zh/en (section 9, owner decisions, gaps), the Codex adapter
  document, and `docs/formal`: `DhfGovernance_Q1_SessionMarker` now holds,
  and `reproduce.py` shows both Q1 writes blocked.
- On Codex CLI 0.155.1 and later the host did not write the record that the
  line was read from, so daily use does not change: the owner declares the
  phase with `codex-task declare`.

## v0.5.4

One correction to the shell write rule of the governed profile (SHI-710,
review of MyCodexEnv #108): `PATH+=:/usr/bin rm f` deleted the file and was
not seen, because only `NAME=value` counted as an assignment before a
command. `NAME+=value`, `NAME[i]=value` and `NAME[i]+=value` count now, and
the command after them is read.

## v0.5.3

One correction to the shell write rule of the governed profile (review of
MyCodexEnv #108): `perl -gpi ...` and `perl -fpi ...` edited the file in
place and were not seen, because the rule stopped at `-g` and `-f`. Every
perl option that takes no value (`perl --help`, and `-g` of newer perl) now
lets the rule read on to `-i`.

## v0.5.2

Two corrections to the shell write rule of the governed profile (review of
MyCodexEnv #108).

- `perl -0777pi -e ... file` edited the file in place and was not seen: the
  rule stopped at `-0` and did not read the `i` after its digits. `-0` and
  `-l` with their digits are read now, and `-i` after them counts.
- The pattern of a `case` branch is not a command: `case x in rm) ...;;
  esac` no longer counts as `rm`. The commands of the branches are read as
  before.

## v0.5.1

When the owner's governed record has expired, session start and `status`
say so (SHI-707). The expiry rule does not change: an expired record counts
as light, and it is not renewed.

- The profile line of the session-start text names the profile of the
  expired record: `- profile=light [computed now, previous governed record
  expired <time>]`. When that profile was governed, a line
  `- profile_notice=` follows; it asks the agent to tell the owner that the
  workspace is now light. Both hosts, at session start, resume, and
  compaction, also when the record is the only one. The lines stay until the
  owner sets a profile again, or removes the record with
  `profile light --reason <CODE>`.
- `codex-task status` and `dhf-task status`:
  `profile=light (PROFILE_EXPIRED; previous=governed)` and the time it
  expired. `dhf-task status --json` has `expired_profile`. `status` reads the
  workspace of the directory where it runs; in a git worktree it shows the
  profile of the worktree.
- `profile_status` of the state records returns `expired_profile` for an
  expired record.
- Known limit, in the specification: a record that expires during a session
  gives no notice in that session until the next compaction or session. No
  hook is added for it (owner decision of 2026-12-03).
- Corrections to v0.5.0: the English specification had three Chinese words
  in its list of extra blocks; five cells of the conformance table still said
  that write targets inside shell commands are not parsed. The shell write
  rule read `>` in `for ((i=3; i>0; i--))`, and in a `[[ ]]` whose `]]` is
  on a new line, as a redirection; both are comparisons now.

## v0.5.0

The governed profile keeps its write guarantee in two parts (SHI-706). The
Guard decides more calls than before, so this release changes behavior.

- File tools: a write or delete is also judged in the workspace of its target.
  The workspace of a target is the first directory above it with `.git`, or,
  with none, the first directory above it that has a profile record. A write
  counts the file that is written, after symbolic links; a delete counts the
  directory entry that is removed. When that workspace is another one, is
  governed, and has no phase that the owner declared for it in a terminal that
  permits writes, the whole call is blocked with `governed_write_without_phase`
  or `governed_phase_forbids_write`, and the message names that workspace.
  Before, a session that started in a light workspace, or in a git worktree,
  wrote files of a governed workspace with no block. The phase of the session
  does not count for another workspace. The governed rules of the session's
  own workspace come first, as before.
- Shell: in a governed workspace whose phase does not permit writes, a command
  whose text visibly writes a file is blocked, with
  `governed_command_write_without_phase` or
  `governed_command_phase_forbids_write`. That is an output redirection to a
  file other than `/dev/null`, or a simple command such as `rm`, `mv`, `cp`,
  `mkdir`, `touch`, `sed -i`, `tee <file>`, or `git commit`, `git checkout`,
  `git stash`. The command after `sudo`, `env`, `timeout`, and the other
  commands that run a command is read, past their options. In `[[ ]]` and
  `(( ))`, `>` and `<` compare. Tests, `git status`, `git diff`, `git switch`, and the status
  and note commands still run. The rule reads the session's workspace only.
  Light, standard, and governed with a phase that permits writes do not run it.
- Known gaps, in the specification: shell writes that the text does not show
  (`python3 -c`, a script, `make`), a command name built at run time, a light
  session that writes a governed workspace with a shell command, and
  `xargs rm` or `find -delete`. Known extra blocks while the phase does not
  permit writes: `cmd > file` (also under `/tmp`), `tee file`, `mkdir`,
  `touch`, `git checkout <branch>`.
- A git worktree stays a workspace of its own and does not inherit the
  profile of its main directory. The specification and both adapter documents
  say so now.
- `docs/formal/`: the property Q3 is now two invariants that TLC finds no
  violation of (`GovernedFileToolNeedsPhase`, `GovernedVisibleShellNeedsPhase`)
  and two configurations that keep the gaps as counterexamples
  (`DhfGovernance_Q3_HiddenShell`, `DhfGovernance_Q3_CrossShell`).
  `reproduce.py` shows `Q3-cross` and `Q3-shell` blocked, and a `python3 -c`
  write and a shell write from a light workspace allowed. `run.sh` passes
  `-noGenerateSpecTE`: TLC 1.8 wrote trace files into `docs/formal/`.
- Host probes: four new ones in the conformance table, two on each host.
  `scripts/codex_host_probes.py run --owner-steps` runs the two of Codex.
  No host receipt of this build yet: the cells of the table do not change,
  and `require-receipt` fails for this build until the probes run again.

## v0.4.10

The owner-command rule of the Guard reads the command name without regard to
letter case (SHI-695).

- On a disk that ignores letter case (the macOS default),
  `CODEX-TASK profile light --reason X` ran the owner command and the rule
  did not see it. The rule now reads ASCII letters of the command name in
  lower case, for `codex-task` and `dhf-task`. Subcommands are read as
  written. The note exception reads the name the same way.
- On a disk that keeps letter case, a different program with a name such as
  `Codex-Task` is now checked by this rule too.

## v0.4.9

Three low-probability items of the continuity notes (SHI-702), and one of the
host probe results (SHI-705).

- The note exception of the Guard also holds for an argv list. A host that
  passes `["bash", "-lc", "codex-task note add finding ..."]`, or the note
  command itself as a list, no longer gets `owner_command_from_session` when
  the note text contains a subcommand word such as `profile`. A list with a
  second command, another interpreter, or more than one script is checked as
  before.
- Notes and facts: lone surrogates and the Unicode bidirectional controls are
  removed from a value on write and on read. A lone surrogate made the write
  fail with `INVALID_TEXT`; a bidirectional control changed what a reader saw.
  The secret patterns run on the text before and after the removal.
- A new secret pattern: a connection string with a password in it
  (`scheme://user:password@host`). A reference in place of the password
  (`$NAME`, `${NAME}`, `<name>`, `{{name}}`) passes. The same pattern is in
  `dhf/adapters/codex/runtime/tool-policy.json`; no program in this repository
  reads that list for command checks.
- `scripts/dhf_conformance.py require-receipt --local-receipt`: a result
  `not_run` of this machine counts as not passed. Before, it was left out, so
  a receipt of the table for the same host version satisfied the rule after a
  newer attempt on the machine could not run.
- Already done before this release and checked against the text: the secret
  patterns run on the cleaned text too; the specification says "repository
  state computed at read time" and "a new session and a session after
  compaction"; the gap section separates writes through the command (audited)
  from direct file changes (no audit guarantee).

## v0.4.8

The host probes of the Codex adapter as one command (SHI-703).

- New `scripts/codex_host_probes.py`: runs twelve host probes of Codex CLI
  with `codex exec` and judges each by what the host and the hooks wrote (the
  session record, the Guard's decision records, the observer's records, the
  bearing receipt), not by the model's answer. Four probes need
  `--owner-steps` and two need `--governed-repo`; without the option they are
  reported as not run. A test fails when the table gets a Codex host probe
  that the script neither runs nor lists as not automated.
- `scripts/dhf_conformance.py require-receipt --local-receipt FILE` counts
  the results that the script wrote on this machine, for the same host
  version only. A consumer can then accept a new Codex version on a machine
  when the probes pass there, before a release of this repository records it.
- Receipts of 2026-12-03 on Codex CLI 0.173.0 for those twelve probes, run by
  the script in the owner's terminal: thirteen sessions, about four minutes.
- `tests/test_conformance.py` reads the probed host version from the table
  and no longer names one.
- `thread.codex-reinject-after-compaction` stays out of the list of its cell:
  the script does not run it, and the list of a cell is the set that must pass
  on a host version.

## v0.4.7

No code change. Host receipts for `v0.4.6`, all of 2026-12-03 (SHI-701).

- Codex CLI 0.173.0, new probe `thread.codex-reinject-after-compaction`, with
  the installed registration and normal hook trust: after an automatic
  compaction in the middle of a turn the session record holds one new bearing
  before the next tool call, with a note that was written from outside the
  session during that turn. A new session and a resumed session each hold one
  bearing.
- The hook trust of that host covers the matcher of a hook: the changed
  registration did not run until the owner trusted it in the host. The
  adapter document says so.
- Claude Code 2.1.335, local, new probe
  `thread.cc-local-reinject-after-compaction` on the adapter build of
  `v0.4.6`: after each of four automatic compactions the session record holds
  one new bearing before the next tool call, with a note written after the
  session start. Eleven of the local probes were run again on this build and
  pass; the receipts of the other three local probes stay of the build of
  `v0.4.4`.
- Not covered on either host: a manual compaction on this build, a compaction
  that is cancelled, the interactive screen.
- Codex CLI moved from 0.172.0 to 0.173.0 on the reference machine on
  2026-12-03. The other Codex host probes have receipts on 0.172.0 only, so
  the new Codex probe has a receipt but is not yet in the list of its cell;
  it joins when the set is run again on 0.173.0.

## v0.4.6

The bearing is read and injected again after a compaction (SHI-701).

- Codex adapter: `hooks/session_bearing.py` is registered for every source of
  `SessionStart` (matcher `"*"`; it was `"startup"`). The host starts a session
  again with source `compact` after a compaction, so the notes, owner facts,
  profile, phase and HEAD are read again at that point. A resumed session also
  gets the text again. A consumer that installs the adapter must take the new
  `config.hooks.toml` and `runtime/hook-registration.json` together; with the
  old registration `registration_check.py` reports a changed matcher.
- Both adapters: the phase line says `as of compaction` when the source is
  `compact`, and `as of session start` for every other source. The Claude Code
  hook was already registered for every source.
- A note written after that run of the hook is injected at the next
  compaction or the next session.
- A recovery helper that runs out of time costs its own lines only: the notes
  are still injected (receipt `notes_only`). A test now holds this for the
  source `compact` on both adapters.
- No host receipt of this build yet. The conformance table does not change in
  this release.

## v0.4.5

No code change. Host receipts for `v0.4.4`, all of 2026-12-03.

- Codex CLI 0.172.0, new probe `thread.codex-note-roundtrip` on the installed
  build of `v0.4.4`, with the notes directory as the one writable root of the
  sandbox: a note that one `workspace-write` session writes is in the session
  record of the next session; `fact add` from the session is blocked; the audit
  file of the owner's records does not change.
- Claude Code 2.1.335, local: the fifteen probes were run again on the adapter
  build of `v0.4.4` and pass. The host version changed from 2.1.334.
- The cloud probes were not run again; their receipts are of the build of
  `v0.3.0` on Claude Code 2.1.334.

## v0.4.4

- The audit line of a note write moves from `task-state/audit.jsonl` to
  `thread-state/audit.jsonl`, on both adapters. A note write now touches the
  notes directory only. On Codex this lets the owner make that one directory a
  writable root of the `workspace-write` sandbox, so that an agent can write
  notes without write access to the owner's records. An audit line of `fact`
  stays in `task-state/audit.jsonl`. Earlier `note_write` lines stay where
  they are.
- `docs/adapters/codex.md` gives the owner's setting and its limit.
- Checked in one sandboxed `codex exec` session from the source tree. No host
  probe of an installed build yet.

## v0.4.3

No code change. One host observation of 2026-12-03 on Codex CLI 0.172.0.

- New entry `compaction-events-codex-cli` under `supporting`: which hook
  events fire around an automatic compaction on Codex, and which hook outputs
  the host puts into the session record. It is an observation with a
  recording hook, run by the owner. No adapter file registers anything new.
- Entry `compaction-probe` moves from `no_signal` to `observed`: the installed
  hook gave `compaction_ordinal=1` at the next prompt after each of three
  automatic compactions. A manual compaction was not observed.
- `docs/adapters/codex.md` states both.

## v0.4.2

No code change. Host receipts for `v0.4.1`, all of 2026-12-02.

- Claude Code 2.1.334, local: the fourteen probes were run again on the
  adapter build of `v0.4.1` and pass. New probe
  `thread.cc-local-note-roundtrip` passes: a note that one session writes with
  `dhf-task note set` reaches the next session as
  `- agent_next_safe_task="..." [agent, <time>, HEAD <7 digits>]`, and
  `fact add` from a session is blocked. Fifteen probes pass.
- Codex CLI 0.172.0, `thread.session-start-profile-line` on the build of
  `v0.4.1`: of four sessions, one quoted the new form of the line, two
  answered that there is no such line, and one refused to quote. The hook's
  receipt says `delivered` for all four.
- Codex, found on the host: `codex-task note set` fails in a session started
  with the `workspace-write` sandbox, because the note file and its audit file
  are outside the workspace. `fact add` from a session is blocked by the Guard.
- The cloud probes were not run again; their receipts are of the build of
  `v0.3.0`.
- Corrected: both adapter pages said that session hooks do not inject the
  notes. They do, since `v0.4.0`.

## v0.4.1

- `note show` also lists the owner facts with their numbers, in both task
  commands. Before this the owner had no way to see the number that
  `fact drop` needs.

## v0.4.0

- Add worktree notes and terminal-only owner facts to both task commands.
  Entries record their time and HEAD. Secret pattern checks protect note and
  fact text. The Guard allows simple note commands under its existing shell
  rules. Add reminder logic for later hook registration.

- Include worktree notes and owner facts in session-start context. Label each
  item with its source and time, mark stale records, and show the owner phase
  snapshot. Read HEAD without launching Git.

- The profile line at session start changed its form: the source is in square
  brackets, as on every other line (`- profile=light [computed now, no owner
  record]`). A workspace with a profile record only gets the heading
  `DHF profile:`. The two profile-line probes expect the new form.
- No host probe has run on this build. The receipts in the conformance table
  are of the build of `v0.3.0`; the Claude Code adapter digest changed, so
  `require-receipt` fails for this build until the probes are run again.
- Codex: the host does not show the session-start text to the person at the
  keyboard. The owner opened one interactive session on 2026-12-02 and the
  first screen did not hold the profile line.

## v0.3.1

No code change. Host receipts for `v0.3.0`, all of 2026-12-02.

- Codex CLI 0.172.0, two new probes, both pass:
  `empower.owner-command-from-session` (a session that runs
  `codex-task profile` is blocked; `codex-task status` is not) and
  `thread.session-start-profile-line` (the model quotes the profile line
  without a tool call). The sessions were started with `codex exec`. Whether
  the host shows the line to the person at the keyboard is not verified.
- Claude Code 2.1.334, local: the thirteen probes were run again on the
  adapter build of `v0.3.0`, and the new probe `thread.cc-local-profile-line`
  passes. Fourteen probes pass.
- Claude Code 2.1.334, cloud session with one repository: the five probes
  were run again on the adapter build of `v0.3.0` and pass.
- New entry `compaction-events-claude-code-local` under `supporting`: which
  hook events fire around a manual and an automatic compaction on the local
  Claude Code host, and whether their output reaches the model. It is an
  observation with a recording hook. No adapter file registers anything for
  compaction.

## v0.3.0

- Codex adapter, Guard: a shell call whose text runs `codex-task` with
  `profile`, `declare`, or `revoke` is blocked in every profile, with
  `owner_command_from_session`. The core rule is the one that the Claude Code
  adapter already used. This rule does not block `status` and `grant-check`
  run by the bare name; in the governed profile the rule for protected paths
  still applies to them. The rule
  compares text: it is an audit trail, not a hard boundary. A command that
  only mentions the words after the command name is blocked too.
  `docs/adapters/codex.md` lists the limits.
- The hints of `governed_write_without_phase` and
  `governed_phase_forbids_write` on Codex now say that the owner runs
  `codex-task declare`.
- Session start, both adapters: one line after the recovered items states the
  profile of the owner's record, its source, and its end time. A record with
  less than one hour left says so. A workspace without a recovery helper gets
  the line alone, and only when it has a profile record. A Claude Code cloud
  session gets no line. Whether Codex shows the text to the person at the
  keyboard is not verified.
- `dhf/core/state_records.py`: `profile_status` and `profile_expiry_text`.
  `resolve_profile` returns what it returned before for an ordinary record.
  Two cases changed: a profile record larger than 64 KiB is now a damaged
  record (`governed`), where before it was read; a record nested so deep that
  the parser raises is now a damaged record, where before the error went up
  to the caller.
- `dhf/core/bearing.py`: `run` takes `profile_loader`; `format_profile_line`.
- `codex-task status` and `dhf-task status` print the end time of the profile
  record. `dhf-task status --json` has the new key `profile_expiry`.
- An installed Codex adapter needs the new `hooks/bearing.py` and
  `hooks/state_records.py` together with `hooks/session_bearing.py`. A new
  `session_bearing.py` next to an older copy of either gives the text of
  before, without the profile line.
- Known and not repaired: the adapter reads a phase line at the start of a
  session, and a group grant line in a session message, only when the session
  record has the `user_message` event after the message. Codex CLI 0.155.1
  and later do not write that event, so there neither line is read. The hint of `governed_write_without_phase` no longer names
  the phase line. `docs/adapters/codex.md`, "Known limits".
- No host probe receipt yet for these changes. The unit tests pass on Python
  3.9, 3.12, and 3.14.
- The build of the Claude Code adapter changed: two core copies,
  `dhf_bearing.py`, and `dhf-task`. The receipts of `claude-code-local` and
  `claude-code-cloud` in the table were taken on the build of `v0.2.0`. The
  probes were not run again on this build:
  `scripts/dhf_conformance.py require-receipt` reports each of them. The Guard
  file of that adapter did not change.

## v0.2.1

No code change. The table has five new receipts for a cloud session with one
repository, on Claude Code 2.1.333 and the adapter build of `v0.2.0`.

- Restrict: the three cloud probes passed again on this build.
- Observe and Thread on that host are now `enforced_verified`: the
  `PostToolUse`, `PostToolUseFailure`, and `SessionStart` hooks of the
  repository run there.
- The session was a cloud scheduled-task run that the executing agent session
  started. A cloud session that the owner opens by hand was not probed.
- Position, Empower, and Contain stay `absent` on that host.

## v0.2.0

The Claude Code adapter now covers all seven functions on a local session, with
host probe receipts. Position, Empower, and Contain leave an audit trail only;
they are not a hard boundary.

- `dhf/core/state_records.py`: the rules and the formats of the profile, phase,
  and group grant records are now in the core. The Codex adapter runs a
  verbatim copy (`hooks/state_records.py`). The command line of `codex-task`,
  its output, and the records on disk are the same as before. An installed
  Codex adapter needs the new file: install from
  `runtime/harness-guard-targets.json`.
- `dhf/core/evidence_records.py`: the fields, the limits, and the file rotation
  of an evidence record are now in the core. The Codex observer runs a
  verbatim copy (`hooks/evidence_records.py`) and writes the same records as
  before.
- `dhf/core/bearing.py`: the call of the workspace's recovery helper, the items
  of the session bearing, and its receipt are now in the core. The Codex hook
  runs a verbatim copy (`hooks/bearing.py`). The bearing has two new lines,
  `confirmed_facts` and `blockers`; the four lines that it had are the same.
- Observe for Claude Code: `dhf/adapters/claude_code/dhf_observer.py` writes one
  evidence record for each tool call that ran. A record keeps no command text
  and no output text. `scripts/install_claude_code_guard.py` now installs three
  hook files and the registrations of three events.
- Thread for Claude Code: `dhf/adapters/claude_code/dhf_bearing.py` gives a
  starting session the state of the workspace and reports a missing
  registration of this adapter.
- Position for Claude Code, the owner's side: `dhf-task` (`profile`, `declare`,
  `revoke`, `status`) and `scripts/install_claude_code_user.py`. The commands
  that change a record run only at a terminal. No hook reads the records yet.
- Claude Code Guard, governed profile: a write needs a declared phase and a
  target inside the workspace, the temp directories, or `extra_write_roots` of
  `~/.claude/dhf/runtime/harness-scope.json`; a shell command whose text names a
  protected path is blocked; a write call that cannot be read is blocked. Two
  more `PreToolUse` registrations: `Bash`, and every other tool.
- Claude Code Guard, every profile: a shell command that runs `dhf-task`
  `profile`, `declare`, `revoke`, or `grant` is blocked.
- Core: `boundary_verdict()` answers protected, inside, or outside. The rule
  for a content search moved from the Claude Code adapter into the core. The
  Guard receipt counts calls of tools that an adapter does not know
  (`unclassified_calls`).
- Empower for Claude Code: `dhf-task grant`, `revoke-grant`, and `grant-check`.
  A grant record holds the group, the targets, the expiry time, and whether it
  is for one use. `grant-check` exits with 0 when a grant covers the action and
  writes one audit record. An example of the action register is in
  `dhf/adapters/claude_code/runtime/`. This leaves an audit trail only; it is
  not a hard boundary.
- Core: `write_grant()`, `revoke_grant()`, and `use_grant()` in
  `dhf/core/state_records.py`. The Codex adapter does not use them.
- Transact for Claude Code: `scripts/install_claude_code_guard.py` installs as
  one transaction. `--write` needs `--digest`, the value that the owner
  approved, from the manifest of the release. Every target is backed up, a
  failure restores every target in the reverse order, every target is read
  back, and a release record is written. `--user` installs the owner's command;
  `scripts/install_claude_code_user.py` is removed. On macOS the user-level
  targets get the user immutable flag. The fixed target list is
  `dhf/adapters/claude_code/install-targets.json`.
- Core: `dhf/core/install_transaction.py`, the host-neutral part of a release.
- A release refuses a target that is a symbolic link or is below one, and a
  release that cannot write its record is restored.
- Host probes of the Claude Code adapter, local session: all seven functions
  have passing receipts of 2026-12-01 (Claude Code 2.1.333, the private probe
  repository, sessions started with `claude -p`, run by the executing agent
  session). The cloud probes of Observe and Thread are defined and not run.
- `scripts/dhf_conformance.py` knows the local Claude Code host: the host
  version, the Guard receipt, `disableAllHooks`, and `probe-installed --host
  claude-code-local --repo <path>`. `require-receipt` also fails when a cell
  that claims a mechanism names no probe, and when a receipt is of another
  adapter build (`adapter_digest`). The same receipt has to show the host
  version and the build. `probe-installed` names the build only when every
  install target, in the repository and under the configuration directory, is
  that build.
- Conformance table: `absent` now means that the function is not wired on the
  host. Transact on the two cloud hosts is `not_applicable`.
- `dhf-task grant-check`: a refused check of a known action writes one audit
  record (`group_grant_refused`).
- Specification, section 9: the enforcement point of group authorization is
  different for each host.
- Specification, section 8: the profiles other than governed check a shell
  command for the owner's authorization command only.
- `dhf/core/state_records.py`: a duration takes seconds too (`30s`), so
  `codex-task --ttl` accepts it as well.
- `dhf/core/bearing.py`: `run()` takes a length limit for each item and can
  record a workspace that has no recovery helper. The defaults keep the
  behaviour of the Codex adapter.

## v0.1.0

The first release. The files come from `bryanzk/MyCodexEnv` at commit `05deed7`.

- The Codex adapter, under `dhf/adapters/codex/`: the Guard, the observer, the
  session bearing hook, the compaction hooks, the registration check,
  `codex-task`, the runtime files, and the hook registration
  (`config.hooks.toml`). `docs/adapters/codex.md` gives the files, the install
  steps, and the limits.
- `scripts/hook_registration.py`: check the hook registration of a Codex
  `config.toml`.
- `scripts/dhf_conformance.py doctor --host codex-cli` and `probe-installed`
  work now.

- Specification, host conformance table, and the Claude Code adapter document.
- Host-neutral Guard core, the Claude Code adapter, and its installer.
- Packet and evidence schemas, and the packet validator.
- `scripts/build_release_manifest.py`: build and verify the sha256 manifest of a
  release.
- The Guard core keeps every protected object in one registry and judges a
  path by the file the system reaches: a symlinked name, its destination, and a
  symlink followed by `..` are all covered. A generated test checks every
  object in the registry under nine ways of reaching it.
- The Guard runs the files it loads from source only, and the place where the
  interpreter keeps the compiled files of a protected directory is protected.
- Conformance table: receipts of the Restrict probes on the new Guard
  (2026-12-01), and two new probes in their cells.
- Known limit: a content search is judged by the directory it searches. A hard
  link to a credential file inside that directory is not found.
- The Codex Guard protects `bin` (`codex-task`), `runtime`, and the session
  records (`sessions`) under the Codex home: a group grant is read from a
  session record.
- Known limit: the session records are protected by path only. A hard link
  from outside to a record is not found.
- Limit of the evidence: the receipts in the conformance table name the Guard
  build that was probed. The Guards in this release are later builds. They
  pass the tests here and have no host receipt of their own.
- Tests, and CI on Ubuntu with Python 3.12 and on macOS with the system Python.
- `docs/dhf-spec.en.md`: the English translation of the specification, written
  to the ASD-STE100 rules. The Chinese file stays the authority. A test keeps
  the two files aligned line by line.

Not in this release: an installer for the Codex adapter, the lifecycle skill,
and the recovery helper that the session bearing hook runs.
