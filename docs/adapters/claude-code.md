# DHF Guard for Claude Code

Status: adapter and installer are in the repository and tested. Installed only in
`bryanzk/dhf-host-probe`, a private probe repository, and the owner's command
under `~/.claude/dhf/` of one Mac; not installed in any working repository.

Host probe receipts are in `docs/dhf-conformance.json`. The local probes ran
on 2026-12-09 on Claude Code 2.1.340, on the adapter build `main@135bb33`
(after `v0.8.0`, no tag yet; the digest came from a release manifest built
locally from that commit).
The cloud probes ran on 2026-12-06 on the adapter build of release `v0.6.0`;
`v0.7.1` changed only the note reader, and the cloud receipts still count.
The resource meter of `main@135bb33` was not probed in a cloud session.

- Local session: all seven functions are `enforced_verified`. All eighteen
  local probes passed. The sessions were started with `claude -p`; an interactive session
  was not probed.
- Cloud session with one repository, outside a Project: Restrict, Observe, and
  Thread are `enforced_verified`, with five probes of 2026-12-06 on the build
  of `v0.6.0`. The session was a cloud scheduled-task run that the executing agent
  session started; a cloud session that the owner opens by hand was not
  probed. Position, Empower, and Contain are
  `absent`: the owner's records are on the owner's machine. Transact is
  `not_applicable`: a cloud session has no release step.
- Cloud thread in a claude.ai Project: every function is `text_only`, and
  Transact is `not_applicable`. Repository hooks do not run there.

Who ran the local probes: the executing session, not the owner. Where a probe
needs the owner's command, the executing session ran `dhf-task` through a
pseudo terminal; on 2026-12-06, 2026-12-07, and 2026-12-09 it did so on the
owner's one-time authorization for that run. On 2026-12-09 the executing
session also ran the release into the probe repository, on the same
authorization, with the digest of a release manifest built locally from
`main@135bb33`. The receipts say so.

Position, Empower, and Contain leave an audit trail only; they are not a hard
boundary. The owner's command and its records are reachable from a session
through a pseudo terminal or a shell command.

Each receipt names the adapter build that was probed (`adapter_digest`, the
value that the installer compares). `scripts/dhf_conformance.py require-receipt
--host claude-code-local` fails when a receipt is of another build, when the
host version changed, or when a cell that claims a mechanism names no probe. A
receipt counts only for the host version and machine it names.
`docs/dhf-conformance.json` holds the current state of every cell.

Claude Code 2.1.333 folds `..` in a file path before it calls the hook. A path
with a symlink followed by `..` therefore reaches neither the Guard nor the
protected file on this host, and no probe uses one.

Contract: `docs/dhf-spec.md`, sections 7 to 9. The adapter covers all seven
functions on a local session. What each probe covers, and what has tests only,
is in the note of each cell.

## Files

| File | Role |
| --- | --- |
| `dhf/core/guard_core.py` | Host-neutral decision and receipt. Shared with the Codex adapter |
| `dhf/adapters/claude_code/dhf_guard.py` | Claude Code adapter. Carries a verbatim copy of the core (`scripts/build_guard_bundle.py`) |
| `dhf/adapters/claude_code/dhf_observer.py` | Observe: writes one evidence record for each tool call that ran |
| `dhf/core/evidence_records.py` | Host-neutral fields and limits of an evidence record |
| `dhf/adapters/claude_code/dhf_evidence_records.py` | A verbatim copy of that core file (`scripts/build_guard_bundle.py`). The observer runs it from source |
| `dhf/adapters/claude_code/dhf_bearing.py` | Thread: gives a starting session the state of the workspace, and checks the registrations |
| `dhf/core/bearing.py` | Host-neutral rules of the session bearing |
| `dhf/adapters/claude_code/dhf_bearing_core.py` | A verbatim copy of that core file. The bearing hook runs it from source |
| `dhf/adapters/claude_code/dhf_meter.py` | Resource meter: tells the model the elapsed time, the owner's time budget, and context usage. See [Resource meter](#resource-meter) |
| `dhf/core/resource_meter.py` | Host-neutral rules of the resource meter |
| `dhf/adapters/claude_code/dhf_resource_meter.py` | A verbatim copy of that core file. The meter hook, `dhf-task`, and the statusline bridge run it from source |
| `dhf/adapters/claude_code/bin/dhf-meter-statusline` | Opt-in statusLine command that hands context usage to the meter. Installed, never registered |
| `dhf/adapters/claude_code/dhf_registration.py` | The list of this adapter's files, and the comparison of a repository's settings with the registrations. Used by the bearing hook and by `dhf-task status` |
| `dhf/adapters/claude_code/bin/dhf-task` | Position and Empower: the owner's command for the profile, the phase, and the grants of a workspace |
| `dhf/adapters/claude_code/runtime/action-registry.json` | Empower: an example of the action register, in the format of the Codex adapter |
| `dhf/core/state_records.py` | Host-neutral rules of the owner's records |
| `dhf/adapters/claude_code/dhf_state_records.py` | A verbatim copy of that core file. `dhf-task` and the Guard run it from source |
| `dhf/core/command_rule.py` | Host-neutral check of the text of a shell command for protected paths |
| `dhf/adapters/claude_code/dhf_command_rule.py` | A verbatim copy of that core file. The Guard runs it from source: for a shell call in the governed profile, and for a file write while any profile record exists |
| `dhf/adapters/claude_code/settings.fragment.json` | The registrations: four for `PreToolUse`, one each for `PostToolUse` and `PostToolUseFailure`, two for `SessionStart` (bearing, then meter), and one each for `SubagentStart`, `SubagentStop`, `UserPromptSubmit`, and `PostToolBatch` (meter) |
| `scripts/install_claude_code_guard.py` | Transact: installs the adapter as one transaction, into a repository (`--repo`) and into the Claude Code configuration directory (`--user`) |
| `dhf/adapters/claude_code/install-targets.json` | The fixed list of what the installer writes |
| `dhf/core/install_transaction.py` | Host-neutral transaction: digest check, lock, backup, restore in the reverse order, read-back, release record |

## Where the Guard runs

The hooks travel with the repository: twelve files in `.claude/hooks/`
(`dhf_guard.py`, `dhf_observer.py`, `dhf_evidence_records.py`, `dhf_bearing.py`,
`dhf_bearing_core.py`, `dhf_registration.py`, `dhf_state_records.py`,
`dhf_thread_notes.py`, `dhf_command_rule.py`, `dhf_meter.py`,
`dhf_resource_meter.py`, and `dhf_settings.fragment.json`), plus twelve entries
in `.claude/settings.json`.

| Kind of session | Repository hooks | Source |
| --- | --- | --- |
| Local Claude Code | run | documentation, and probed on 2026-11-27 |
| Cloud session with one repository, outside a Project | run | documentation, and probed on 2026-11-27 and 2026-12-01 (`PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `SessionStart`) |
| Cloud thread in a claude.ai Project | do not run | documentation, and observed twice on 2026-11-27 |
| Anthropic-hosted cloud session with several repositories | do not run | documentation; not probed |

For the last two kinds the Guard is not a landing point. Enforcement there has
to come from host-external points: branch protection, CI, credential scope.

## Tool mapping

Tool names are case-sensitive on this host.

| Tool | Field read | Action kind |
| --- | --- | --- |
| `Write` | `file_path`, `content` | write |
| `Edit` | `file_path`, `old_string`, `new_string` | write |
| `MultiEdit` | `file_path`, `edits` | write |
| `NotebookEdit` | `notebook_path` | write |
| `Read` | `file_path` | read |
| `Glob` | `path` (optional) | read |
| `Grep` | `path` (optional) | read |
| `Bash` | `command` | execute: the text is checked, see "Shell commands" |
| `Agent`, `Task`, `Skill`, `ToolSearch`, `TodoWrite`, `WebFetch`, `WebSearch`, `AskUserQuestion`, `ExitPlanMode`, `BashOutput`, `KillShell` | none | not a write of a local file: not judged |
| a tool with the prefix `mcp__` | none | the server decides what it does: not judged |
| every other name | none | unrecognized: counted in the receipt (`unclassified_calls`), not blocked |

The write tools are the first four rows. A call of one of them that the adapter
cannot read (no `file_path`, for example) is an unrecognized write call: the
target is not resolved. The light profile counts it in the receipt
(`unrecognized_mutations`) and lets it through. The governed profile counts it
and blocks it with `governed_unrecognized_mutation`.

Registration: four `PreToolUse` groups, and each tool name reaches exactly one.

| Matcher | `onFailure` |
| --- | --- |
| `Write\|Edit\|MultiEdit\|NotebookEdit` | `block` |
| `Read\|Glob\|Grep` | none |
| `Bash` | none |
| `^(?!(Write\|Edit\|MultiEdit\|NotebookEdit\|Read\|Glob\|Grep\|Bash)$).*` | none |

The last matcher is a pattern, not a list, so a tool that the host adds later
reaches the Guard and is counted. A write tool that the host adds later is not
blocked: the adapter does not know that it writes. After a host upgrade, a
count of `unclassified_calls` above 0 needs a decision.

There is no structured delete on this host. Every delete and move goes through
`Bash`, which the Guard does not parse. This is the known gap of specification
section 8, and it is wider here than on Codex.

A `Grep` whose root is a credential location or contains one is denied with
`credential_target_access`. A content search prints matching lines of every
file under its root. The rule is in the core (a touch of the kind `search`);
the adapter passes the root of the search. The adapter holds no rule.

## Profiles

The profile and the phase of a workspace come from the owner's records
(`dhf-task`, see "Position"). The workspace of the session is the one that the
session started in (`CLAUDE_PROJECT_DIR`), not the current directory of a call.

- Light, the default: the fixed protections of "Protected locations", and the
  rule for the owner's command in "Shell commands". With no profile record on
  the machine the Guard reads one directory listing and loads nothing else.
- Standard: the same as light.
- Governed: in addition, a write needs a declared phase that permits writes
  (`development`), and its target must be inside the allowed write set. A read
  is never governed. A block says how to declare a phase. While the phase does
  not permit writes, a shell command whose text visibly writes a file is
  blocked too (see "Shell commands").
- A write or edit is also judged in the workspace of its target, in every
  profile of the session. The workspace of a target is the first directory
  above it with `.git`, or, with none, the first directory above it that has a
  profile record. The file that is written counts, after symbolic links. When
  that workspace is another one, is governed, and has no phase that the owner
  declared for it with `dhf-task declare` that permits writes, the call is
  blocked and the message names that workspace. The phase of the session's own
  workspace does not count there. The governed rules of the session's own
  workspace come first.
- A git worktree is a workspace of its own: a session in a worktree of a
  governed repository is light until the owner sets a profile for the
  worktree, and a write from it to a file of the main directory is judged in
  the main directory.
- Profile records of this host are not read by the Codex Guard, and the other
  way round.

| Reason code | Meaning |
| --- | --- |
| `governed_write_without_phase` | governed profile, and no phase is declared; or the target is in another governed workspace with no phase. The message then names that workspace |
| `governed_phase_forbids_write` | the declared phase does not permit writes; or that of the target's governed workspace does not |
| `governed_write_outside_workspace` | the target is outside the allowed write set |
| `governed_unrecognized_mutation` | a call of a write tool that the adapter cannot read |
| `governed_command_names_protected_path` | the text of a shell command names a protected path |
| `governed_command_rule_unavailable` | the governed rule file `dhf_command_rule.py` cannot be loaded: a shell command in a governed workspace, or a file write while any profile record exists |
| `governed_command_write_without_phase` | governed profile, no phase, and the text of a shell command writes a file |
| `governed_command_phase_forbids_write` | governed profile, a phase that does not permit writes, and the text of a shell command writes a file |
| `owner_command_from_session` | a shell command runs `dhf-task` with a subcommand that changes a record; every profile |

## Contain

For a target the core answers one of three: `protected`, `inside`, or
`outside` (`boundary_verdict` in `dhf/core/guard_core.py`). The target is
judged by the file that the system reaches, so a link inside the workspace
that leads out of it is `outside`.

- Protected: the fixed protections, and `protected_roots` of the boundary
  declaration. Protected in every profile.
- Inside, the allowed write set: the workspace, the temp directories (`/tmp`
  and `$TMPDIR`), and `extra_write_roots` of the boundary declaration.
- Outside: every other place. The governed profile blocks a write there.

The boundary declaration is the owner's file
`~/.claude/dhf/runtime/harness-scope.json`:

```json
{
  "schema_version": 1,
  "protected_roots": ["~/Vault"],
  "extra_write_roots": ["~/Scratch"]
}
```

- No file: the fixed protections work, and the write set is the workspace and
  the temp directories.
- A file that cannot be read, or with a value of the wrong type: no root of it
  is used, the governed write set is the workspace alone, and the receipt says
  `boundary_declaration: invalid`.
- The governed root on this host is the workspace whose profile is governed.
  The file has no list of governed roots.

## Shell commands

`Bash` is not parsed: a write target inside a command is not judged. This is
the known gap of specification section 8. The Guard reads the text of a
command for two things.

- Every profile: a command that runs `dhf-task` with `profile`, `declare`,
  `revoke`, `grant`, or `revoke-grant` is blocked (`owner_command_from_session`). These
  subcommands state the owner's decision. `dhf-task status` and
  `dhf-task grant-check` are not blocked by this rule. In the light profile
  this is the only check of a shell command, and no rule file is loaded.
- Governed profile: a command whose text names a protected path is blocked,
  also a read-only one. The directory of `dhf-task` is a protected path, so in
  the governed profile a session runs `dhf-task status` by its bare name.
- Governed profile, while the phase does not permit writes: a command whose
  text visibly writes a file is blocked (`governed_command_write_without_phase`,
  `governed_command_phase_forbids_write`). Two kinds of text count: an output
  redirection to a file (`>`, `>>`, `>|`, `&>`, `<>`; not `/dev/null`, not
  `2>&1`), and a simple command named `rm`, `mv`, `cp`, `mkdir`, `rmdir`,
  `touch`, `truncate`, `chmod`, `chown`, `ln`, `patch`, `install`, `dd of=`,
  `tee <file>`, `sed -i`, `perl -i`, or `git` with `add`, `commit`, `checkout`,
  `restore`, `reset`, `clean`, `rm`, `mv`, `apply`, `am`, `merge`, `rebase`,
  `cherry-pick`, `revert`, or `stash` (except `stash list` and `stash show`).
  `VAR=value`, and `sudo`, `doas`, `env`, `exec`, `command`, `nohup`, `nice`,
  `time`, `timeout`, and `stdbuf` with their options, before the name are
  skipped; `env -S` and `time -o` are read too. The script of `sh`, `bash`, or
  `zsh -c` is read too. In `[[ ]]` and `(( ))`, `>` and `<` compare and are
  not redirections. Tests,
  `git status`, `git diff`, `git switch`, `git fetch`, `git pull`, and
  `dhf-task status` still run. This is a Bash command of this host, so a
  delete in a phase that does not permit writes is blocked here.
- These shell rules use the session's workspace only. A command does not look
  at the workspace that it writes to.

Limits. Both checks compare text:

- The check for `dhf-task` reads a command as the shell joins it: quotes and
  escapes are removed first. It does not see a call inside a script file,
  through an alias or a function, or with the name built at run time. A command that
  only mentions the words, in a commit message for example, is blocked too.
- The check for protected paths does not see a path built at run time with a
  variable, a command substitution, `eval`, or decoding; a path in a script
  file; and the wildcard forms that the specification lists in its section of
  gaps.
- A session can write the owner's records with a shell command, with no
  `dhf-task`. In the light profile nothing stops that.
- The check for writes does not see a write inside an interpreter, a script
  file, or `make` (`python3 -c ...`), a command name built from a variable, a
  command substitution, or an alias, files that a test or a build makes, and
  `xargs rm`, `find -delete`, `find -exec rm`. A light or standard session can
  write a file of a governed workspace with a shell command.
- It blocks more than a write of the repository: `cmd > file` for any file,
  also under `/tmp`, `tee file`, `mkdir`, `touch`, and `git checkout <branch>`.
  Keep a log with a pipe, and change branches with `git switch`.
- A session that starts in a repository without the hooks of this adapter
  does not run the Guard, so nothing judges its writes to a governed
  repository.

## Protected locations

Owner decision of 2026-11-26.

- Control plane, for the project: `.claude/settings.json`,
  `.claude/settings.local.json`, `.claude/hooks/`.
- Control plane, for the user: `~/.claude/settings.json`,
  `~/.claude/settings.local.json`, `~/.claude/hooks/`, `~/.claude/dhf/`.
- Credentials: `~/.claude/.credentials.json`, plus the core's own list
  (private keys under `~/.ssh`, `~/.aws/credentials`, `~/.netrc`).
- OS persistence: the core's own list (shell startup files, launch agents).

The core keeps these objects in one registry. When a protected name is a
symlink, its destination is protected too, and a path that goes through a
symlink and then `..` is judged by the file the system reaches.

Known limit: a content search (Grep) is judged by the directory it searches.
A hard link to a credential file inside that directory is not found. Read,
Write, and Edit of the hard link are denied.

Not protected: `CLAUDE.md`, `.claude/skills/`, `.claude/agents/`. They change in
ordinary work and stay under written rules and review.

## Response and fault rule

- A denial is `hookSpecificOutput.permissionDecision = "deny"` with the reason
  `[harness] <reason code>`, exit code 0.
- No output means no decision: the host's own permission flow continues.
- A reason can carry a hint in parentheses after the code: what the owner
  runs to go on.
- When the adapter raises, it denies `Write`, `Edit`, `MultiEdit`, and
  `NotebookEdit` with `[harness] guard_fault` and lets every other call through.
  This covers a governed profile whose records or rule files cannot be loaded.
- A Guard that cannot start or that times out never reaches that rule. The
  write registration therefore carries `"onFailure": "block"`, which makes the
  host block the call. The other three registrations do not, so a broken Guard
  cannot stop reads, shell commands, or other tools. `onFailure` needs Claude
  Code 2.1.295 or later.

## Receipt

`~/.claude/dhf/guard-receipt.json` and `~/.claude/dhf/evidence/<date>.jsonl`,
in the same format as the Codex receipt, with `host`, `remote`, `project_dir`,
`profile`, `phase`, and `boundary_declaration` added. `profile` and `phase` are
the values that the Guard used for the last call. In a cloud session these files live in the session's
virtual machine and are lost with it. Evidence for a cloud host is the probe
receipt in the conformance table.

## Observe

`dhf_observer.py` runs on `PostToolUse` and `PostToolUseFailure` for every
tool, and appends one line to `~/.claude/dhf/evidence/<date>.jsonl`. A line has
only fields of `schemas/evidence.schema.json`.

- What a record keeps: the tool name, the action kind, the target path of a
  file tool, the length and a short hash of a shell command, the outcome that
  the host reported, the session, the time, and short host facts (permission
  mode, subagent id and type, tool use id, duration).
- What a record never keeps: the text of a command, the text of a tool result,
  the content of a file, the prompt of a subagent. The observer has no switch
  that turns raw capture on.
- Exit code: the host gives none for a call that it reports as a success, so
  the record has no `exit_code` then; it does not write 0. For a failed shell
  call the number comes from the first line of the error text, `Exit code N`.
- A record is a tool event (`event_type` is `tool_call`). It is not a
  verification receipt: that needs the command, the exit code, and the key
  output, and the observer keeps no text.
- A tool that the adapter cannot classify (an MCP tool, for example) is
  recorded with the action kind `unrecognized` and no target.
- A call that the Guard denies does not run, and the host sends no
  `PostToolUse` and no `PostToolUseFailure` for it (measured on 2026-12-01,
  Claude Code 2.1.333, `claude -p`). The Guard
  writes the record of that call; the observer does not write a second one.
- The hook always exits 0 and prints nothing, also when the input cannot be
  read or the directory cannot be written. Its registration has no
  `onFailure`, and a timeout of 5 seconds.

Limits: the host probe covers one failed `Read`. A session can remove the
registration with one `Bash` command, and `disableAllHooks` turns the hook off;
no record shows either. In a cloud session the records are lost with the
virtual machine.

## Thread

`dhf_bearing.py` runs on `SessionStart`, for every source: `startup`, `resume`,
`clear`, `compact`, and `fork`. Its registration has no matcher. The bearing
does not depend on the host's own session restore.

- All session reads use `CLAUDE_PROJECT_DIR`, falling back to the payload's
  `cwd` as the Guard does. The hook combines the recovery helper, worktree
  notes, owner facts, and the terminal phase and profile records. The Guard
  re-reads the phase on each tool call. The phase line says when it was read:
  `as of compaction` for the source `compact`, `as of session start` for every
  other source. The helper and agent phase lines provide clues.
- Data lines label their sources as `owner record`, `helper`, `computed now`,
  `agent`, or `agent finding, not a receipt`. Placeholders use `no source`.
  Missing times show `time unknown`. An item with a different HEAD or an age
  over 24 hours is marked stale and can still appear. The text carries no
  grant or completion receipt.
- The helper gets 2 seconds. Failed or timed-out helpers supply no items.
- The helper is the workspace's `scripts/harness_recover.py`. Since release
  `v0.7.0` this repository ships a reference copy; see "Skills and workspace
  helpers" in `README.md`.
  Values are cleaned and limited to 300 characters. The core fits whole lines
  within 10,000 characters after reserving space for registration diagnostics.
  HEAD is read from Git files without spawning Git. The only dirty state
  shown is a qualitative `clean` or `dirty` value from the helper.
- The profile line starts with `- profile=`. An active record shows creation
  and expiry times. Absent, expired, and unreadable records show a computed
  profile. If the profile is the only record, the short output starts with
  `DHF profile:`. When the owner's record has expired, the line names the
  profile of that record (`previous governed record expired <time>`). When
  that profile was governed, a line `- profile_notice=` follows: it tells the
  agent to tell the owner that the workspace is now light. The two lines come
  back at every new session, resume, and compaction, until the owner sets a
  profile again, or removes the record with `dhf-task profile light --reason
  <CODE>`. A record that expires during a session gives no notice in that
  session until the next compaction or session: no hook runs at that time. An empty workspace supplies no bearing text. A cloud session
  has no local records and can still receive the helper and diagnostic lines.
- The existing `~/.claude/dhf/bearing-receipt.json` records timing and outcomes.
  It can record `notes_only` when local continuity data supplies the output
  without a helper, along with the displayed data sources in first-appearance order (`sources`)
  and the final entry in that list (`last_source`).
- Registration check: the installed hook compares `.claude/settings.json` with
  `dhf_settings.fragment.json` next to it. For each registration of this
  adapter that is missing, the text has one line, for example
  `- registration_missing=PostToolUse matcher=* hook=dhf_observer.py [computed now]`. With
  `disableAllHooks` in that file the line is
  `- registration=disabled_by_owner (disableAllHooks) [computed now]`. The hook reports. It
  repairs nothing.

Two host probes of this build quote lines of the text in `claude -p` sessions:
the profile line and the note of the agent. After a compaction the hook reads
every record again and injects the text again. Host probe
`thread.cc-local-reinject-after-compaction` of 2026-12-09 (Claude Code
2.1.340, build `main@135bb33`): after each of four automatic compactions the
session record holds one `hook_additional_context` attachment before the next
tool call, with a note that was written from outside the session after its
start and the phase line marked `as of compaction`. Not covered on this
build: a manual compaction, a compaction that is cancelled. The registration check cannot run
when its own registration is missing or when the host has turned every hook
off; then no hook runs and nothing is reported. A setting from
`--settings` or from another settings file is not read.

## Resource meter

`dhf_meter.py` gives the model the real numbers it can plan around, as the
Anthropic article "Unhobbling agent harnesses" (2026-12-08) recommends: the
elapsed time, the owner's time budget when one is set, and context usage when
the host reports it. It is not one of the seven functions of the spec and
enforces nothing: it always exits 0, never blocks, and writes only under
`${CLAUDE_CONFIG_DIR:-~/.claude}/dhf/meter/`. The rules are in
`dhf/core/resource_meter.py`, which knows no host names; this hook maps the
host's events onto it.

Every line ends with its source in square brackets, as in the session start
text. A value the meter cannot read is `unknown [no source]` or left out; no
number is invented. Example:

```text
DHF resource meter (as of 2026-12-09T14:02:11-05:00):
- elapsed=47m wall time since 13:15, when DHF first saw this session; idle time included [computed now]
- time_budget=90m from 13:10, 38m left, ends 14:40; nothing enforces it; applies to this workspace [owner record, 2026-12-09T13:10:00-05:00]
- context_input=82,300 of 200,000 tokens in the model window; host reports 47% used of its auto-compact window (of the model window when auto-compaction is off) [host statusline, observed 14:01:40]
```

- Elapsed: wall time, idle time included, from the first event DHF saw for the
  session id. The origin is printed (with its date when it is not today), so a
  restarted clock is visible: a fork or `/clear` that gives a new session id, a
  meter turned on mid-session, a session directory pruned after 7 days idle.
- At a resume or fork the start block adds the host's own figures once:
  `resumed: last response was 3h 10m ago; tokens re-sent at resume=61,200 [host, at resume]`.
- Time budget: only from the owner, at a terminal, for the workspace:
  `dhf-task budget 90m --reason <code>` (5m to 24h), `dhf-task budget clear --reason <code>`.
  After the end the line says `ended N ago` for 60 minutes, then the record
  expires. A budget applies to every session of the workspace.
- Context: only with the statusline bridge (below). Without it the line is
  `context_input=unknown [no source]` at a start and left out later. Tokens
  are `total_input_tokens` of `context_window_size`. The host's percentage is
  shown only when the host is 2.1.336 or later, the session is local, and the
  host gives one. Its denominator is the auto-compact window, or the model
  window when auto-compaction is off; the statusline input does not say which
  applies, so the line names both. Otherwise the line says
  `auto-compact threshold not shown by this meter`. A figure is shown only
  when it is at most 10 minutes old, newer than the last compaction or
  `/clear`, has an API response behind it, and was not taken while a
  sub-agent ran (the docs do not say whose figure the statusline shows then).
  A sub-agent never sees the context line: it has its own context window.

When it speaks:

| Event | Text |
| --- | --- |
| `SessionStart` (every source) | always: elapsed, budget (or `none set`), context (or `unknown`) |
| `SubagentStart` | the first time for that sub-agent: elapsed and budget. A resumed sub-agent or a teammate message follows the interval rule |
| `UserPromptSubmit`, `PostToolBatch` | 10 minutes after the last block of the same session or sub-agent, or when the budget started, ended, or was cleared: elapsed, the budget if any, the context if fresh |
| `SubagentStop` | never; records that the sub-agent stopped |

So the first prompt after a start adds nothing, and a long autonomous turn
gets at most one short block every 10 minutes. `Stop` is not used: context
from a `Stop` hook makes the session continue.

Switch: Claude Code cannot turn off one hook (`disableAllHooks` turns off all
of them, the Guard included), and the installer adds a removed entry back. So
the owner turns the meter off for a workspace at a terminal:
`dhf-task meter off --reason <code>`; it stays off until
`dhf-task meter on --reason <code>`. An unreadable switch record keeps the
meter silent. `dhf-task status` shows `meter=` and `budget=`.

Cloud sessions (`CLAUDE_CODE_REMOTE=true`): as in the bearing hook, the owner
records of `~/.claude` are not read, so the budget is `none set` and the switch
does not apply. There the owner removes the meter's entries from
`.claude/settings.json` (the bearing hook then reports them as
`registration_missing`) or sets `disableAllHooks`. Cloud behaviour has unit
tests only.

Statusline bridge, opt-in: Claude Code has one `statusLine` command and it is
the owner's, so the installer copies `~/.claude/dhf/bin/dhf-meter-statusline`
and registers nothing. To use it, add to `~/.claude/settings.json`:

```json
"statusLine": {"type": "command", "command": "~/.claude/dhf/bin/dhf-meter-statusline"}
```

To keep an existing status line, pass it with `--then`; it gets the same input
and its output is printed unchanged:
`"command": "~/.claude/dhf/bin/dhf-meter-statusline --then '~/.claude/my-statusline.sh'"`.
The bridge writes `meter/<session_id>/statusline.json`. In `claude -p` the
host does not run the status line (probe of 2026-12-09, Claude Code 2.1.340):
there the context line stays `unknown`.

State: one directory per session under `dhf/meter/`, mode 0700: `clock.json`,
one file per caller (`main.json`, or the sub-agent id), and `statusline.json`.
Session and sub-agent ids must match `[A-Za-z0-9_-]{1,128}`; anything else
writes nothing. A probe run can shorten the 10 minutes with
`DHF_METER_TEST=1 DHF_METER_INTERVAL_SECONDS=<n>`.

Delivery probe of 2026-12-09 (SHI-722; Claude Code 2.1.340, `claude -p`,
build `main@135bb33`): the start block, the budget line, `PostToolBatch`
context, the interval, the `resumed:` line, the reset at `/compact`, and
`SubagentStart` context in the sub-agent's own session record were observed.
A sub-agent that a killed session left open is closed at the resume, and the
context line comes back. Not observed: any statusline input of this host, so
whose figure the status line shows while a sub-agent runs. That needs an
interactive session with the bridge, which first shows the folder trust
dialog to the owner. The snapshots in the probe came from the installed bridge
fed a hand-made input. `/compact` also fires one `SubagentStop` with an empty
`agent_type` and no `SubagentStart`; the meter writes nothing for it. The
conformance table lists the meter as the supporting entry
`resource-meter-claude-code-local` with state `observed`.

## Position

The owner states the profile and the phase of a workspace with `dhf-task`, in a
terminal:

```
~/.claude/dhf/bin/dhf-task profile governed --reason <reason code>
~/.claude/dhf/bin/dhf-task declare development --reason <reason code> --ttl 8h
~/.claude/dhf/bin/dhf-task revoke --reason <reason code>
~/.claude/dhf/bin/dhf-task status
```

- Records: `~/.claude/dhf/task-state/`. A workspace is a repository root, or
  the directory itself outside a repository. `--ttl` takes a number and `h`,
  `m`, or `s`, at most 24 hours; the default is 8 hours.
- With no record the profile is light and the phase is `unknown`. An expired
  record counts as no record. A damaged profile record is read as governed: a
  damaged record must not lower the profile. A damaged phase record is
  `unknown`.
- `profile`, `declare`, `revoke`, `grant`, and `revoke-grant` run only when
  the input and the error stream are a terminal. Without one the command changes nothing, exits with 3,
  and writes an audit record. Every run that changes a record writes an audit
  record too: `~/.claude/dhf/task-state/audit.jsonl`.
- `status` shows the profile and the phase with the source of each, whether
  the phase is determinate, each registration of this adapter in the workspace
  (`on`, `missing`, or `off` when a settings file has `disableAllHooks`), the
  files of the installation that are missing, and the count of unrecognized
  calls from the Guard's receipt. `--json` gives the same as JSON. For an
  expired record the profile reads `light (PROFILE_EXPIRED; previous=governed)`,
  and `--json` has `expired_profile`. `status` reads the workspace of the
  directory where it runs: in a git worktree it shows the profile of the
  worktree.
- `status` reads the records and the installation only. It reads no session
  record and no statement of a model: with the same records it gives the same
  phase.
- The Guard denies a `Write`, `Edit`, or `MultiEdit` of `~/.claude/dhf/`, so of
  `bin/` and `task-state/` too.

Limits. This is an audit trail and a speed bump. It is not a hard boundary:

- The Guard reads the profile and the phase (see "Profiles"). There is no
  host probe receipt for that yet.
- A session can run `dhf-task` from `Bash`. The terminal check stops the plain
  call. It does not stop a call through a pseudo terminal (`script`, `expect`,
  Python's `pty`).
- A session can write the record files with a `Bash` command, with no
  `dhf-task` at all. The governed profile blocks a command whose text names
  the directory; the light profile does not.
- `status` reads `disableAllHooks` in four files: `.claude/settings.json` and
  `.claude/settings.local.json` of the workspace, and `settings.json` and
  `settings.local.json` of the user. It does not see a managed settings file or
  a value from `--settings`.

## Empower

The owner grants a group of actions for a workspace with `dhf-task`, in a
terminal. A session asks whether a grant covers an action before it acts:

```
~/.claude/dhf/bin/dhf-task grant feature_delivery --reason <reason code> --ttl 2h
~/.claude/dhf/bin/dhf-task grant feature_delivery --reason <reason code> --once
~/.claude/dhf/bin/dhf-task revoke-grant feature_delivery --reason <reason code>
dhf-task grant-check push_feature_branch --target <target>
```

- The groups and the actions are in the action register,
  `~/.claude/dhf/runtime/action-registry.json`. The installer copies an
  example there once; after that the file is the owner's, and the installer
  does not replace it.
- A grant record holds the group, the targets, the expiry time, whether it is
  for one use, the session when the owner binds it to one, and the id of the
  audit record of the command that made it. Records:
  `~/.claude/dhf/task-state/grants/`, one file for each workspace.
- `--target` names what the grant covers, and can be given more than once.
  The default is the workspace. A target of a check is covered when it is the
  same text, or a path inside a granted path. The file that the system reaches
  is compared, so a link that leads out is not covered.
- `--ttl` is as for `declare`; the default is 8 hours. `--once` makes the grant
  valid for one use: the use removes it. `--session-id` binds it to one session.
- `grant-check <action>` exits with 0 when a grant covers the action, with 3
  when not, and with 2 on bad input. Exit 0 writes one audit record
  (`group_grant_use`). A refused check spends nothing and writes one audit
  record too (`group_grant_refused`, with the reason).
- A check and a write of the grant records hold one lock. When two checks use
  one single-use grant, one gets it. A check after a revocation is refused.
- The governed profile allows no group grant: every check is refused.
- An action of level 0 needs no grant. An action of level 2, or one that the
  register does not mark `groupable`, is never covered.
- A record that cannot be read grants nothing. Only the grant records are
  read: an evidence record, a receipt, or a line of the audit trail is not a
  grant, and no session message is read.

Limits. This leaves an audit trail only; it is not a hard boundary:

- `grant-check` is not connected to the action. A session that does not run
  it, and acts, is stopped by nothing here.
- A session can run `dhf-task grant` through a pseudo terminal, or write a
  grant record with a `Bash` command. See the limits of "Position".
- The target is the text that the session gives. Nothing compares it with what
  the session does next.
- The session id is the one that the session gives. A session can give the id
  of another session.

## Install (Transact)

The owner runs a release. An agent does not run a release.

```
python3 scripts/install_claude_code_guard.py --repo <path>            # report only
python3 scripts/install_claude_code_guard.py --user                   # report only
python3 scripts/install_claude_code_guard.py --digest-from-manifest dhf-<version>.sha256
python3 scripts/install_claude_code_guard.py --repo <path> --user --write --digest <value>
```

Two groups of targets, from the fixed list
`dhf/adapters/claude_code/install-targets.json`:

- `--repo <path>`: twelve files in `.claude/hooks/` of the repository, and the
  registrations in its `.claude/settings.json`. Commit the thirteen files so
  cloud sessions get them.
- `--user`: `dhf-task`, `dhf-meter-statusline`, `dhf_state_records.py`,
  `dhf_thread_notes.py`, `dhf_evidence_records.py`, `dhf_registration.py`, and
  `dhf_resource_meter.py` in `~/.claude/dhf/bin/`, and an example of the action register in
  `~/.claude/dhf/runtime/`. No settings file of the user is changed.

The installer writes these targets and its record directory
`~/.claude/dhf/install-records/`. It writes no other place.

- Digest: `--write` needs `--digest <value>`, the value that the owner
  approved. The installer computes one value from the source files, the target
  list, the transaction core, and the installer itself. When the two differ,
  nothing is written. The approved value comes from the manifest of the release
  (`--digest-from-manifest`), never from the checkout that is installed. The
  installer does not print the value that it would accept.
- Lock: one release at a time. A second one exits with 3 and writes nothing.
- Backup and restore: every target is backed up before the first write. When a
  write fails, every target is restored in the reverse order: the content, the
  mode, and the immutable flag are as before, a target that was not there is
  removed, and a directory that the release made is removed. Exit code 4.
- Read-back: after the last write the hash and the mode of every target are
  compared with the source. A difference restores every target.
- `.claude/settings.json` is merged, so it has no fixed hash. The read-back
  compares its entries: each registration of this adapter equals the fragment,
  and each entry and key of another tool is as before the release. `--write`
  replaces only the entries that run `.claude/hooks/dhf_guard.py`,
  `.claude/hooks/dhf_observer.py`, `.claude/hooks/dhf_bearing.py`, or
  `.claude/hooks/dhf_meter.py`.
- Release record: one file for each release that changed or tried to change a
  target. It holds the transaction id, the digest, the outcome, and the hash of
  each target before and after. A release that changes nothing writes no record.
  The record is a part of the release: when it cannot be written, every target
  is restored. When no record can be written at all, the backup stays.
- A target that is a symbolic link, or that is there and is not a regular
  file, is refused before the first write (exit code 2). The same for a target
  below a directory that is a link, inside the repository or inside the
  configuration directory. A write through a link changes a file that is not
  in the list. The configuration directory itself can be a link.
- A restore that fails: exit code 5. The error lists each target that was not
  restored, and the record names the backup directory, which is kept.
- The action register is the owner's file after the first release: a copy that
  is there is not replaced (`owner_edited`).
- Immutable flag: on macOS the user-level targets get the user immutable flag
  (`chflags uchg`) after a release. The next release takes it off, writes, and
  puts it on again. The repository targets get no flag: a flag there makes
  `git checkout` and `git pull` fail. On another system no flag is set, and the
  record says so.

Limits:

- The flag is a speed bump. The owner removes it with `chflags nouchg`, and a
  session can run the same command in `Bash`. To edit the action register the
  owner removes the flag first.
- The digest shows that the checkout is the release that the owner approved.
  It does not show who ran the installer. A session that has the approved value
  can run `--write`; the Guard does not block the installer.
- A release that is killed leaves its backup directory in the record directory
  and restores nothing by itself.
- The lock is advisory (`flock`). On a system with no `fcntl` there is no lock.
- Not installed on any machine but the probe repository; the tests run it in
  temporary directories. No host probe receipt.

## Host facts

Measured on 2026-12-01 on Claude Code 2.1.333, local, macOS. Every session was
a headless one (`claude -p`) in the private probe repository, with temporary
hooks that wrote their stdin to a file. The hooks were removed afterwards. An
interactive session and a cloud session were not probed. Samples of the stdin,
with paths and identifiers replaced, are in
`tests/fixtures/claude_code_hook_stdin.json`.

On 2026-12-02, on Claude Code 2.1.334, a recording hook showed which events
fire around a compaction and whether their output reaches the model. The
result is the entry `compaction-events-claude-code-local` under `supporting`
in `docs/dhf-conformance.json`. No hook of this adapter was changed for it.

| Question | Result on 2026-12-01, Claude Code 2.1.333 |
| --- | --- |
| Do repository hooks run in `claude -p`? | Yes. `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, and `SessionEnd` all ran |
| Do a subagent's tool calls reach the hooks? | Yes. `PreToolUse` and `PostToolUse` ran for a subagent's `Bash` and `Write`, with `agent_id` and `agent_type` in the stdin. A deny blocked the subagent's `Write`; the file was not created |
| Does a deny hold in `bypassPermissions` mode? | Yes. With `--permission-mode bypassPermissions` and with `--dangerously-skip-permissions`, a deny blocked a `Write` and a `Bash` call; neither file was created. The stdin has `permission_mode: "bypassPermissions"` in both |
| Is a change of `.claude/settings.json` applied in the running session? | Yes, in both directions. A hook added by a `Bash` command blocked the next `Write`, less than 2 seconds later. After a `Bash` command removed all hooks, no hook ran again in that session, and two `Write` calls that the removed hook would have blocked created their files |
| Which calls reach a hook with which matcher? | `"*"`, `""`, an omitted matcher, and `".*"` each matched every tool that was called: `Bash`, `Write`, `Glob`, `ToolSearch`, `Agent`, `Skill`, `Read`, and an MCP tool. `"mcp__.*"` matched only the MCP tool. A negative lookahead, `^(?!(Write\|Edit\|MultiEdit\|NotebookEdit\|Read\|Glob\|Grep)$).*`, matched `Bash`, `ToolSearch`, and the MCP tool, and did not match `Write` or `Glob` |
| What is in the `PreToolUse` stdin of `Bash`? | `tool_input` had `command` and `description`. The documentation also lists `timeout` and `run_in_background`; the probe calls did not set them |
| How does a hook learn the exit code of `Bash`? | A call that exits with 0 goes to `PostToolUse`: `tool_response` has `stdout`, `stderr`, `interrupted`, `isImage`, and `noOutputExpected`, and no exit code. A call that exits with 3 goes to `PostToolUseFailure`: `error` is `"Exit code 3\n"` followed by the stderr text, and there is no `tool_response` |
| What is in the `SessionStart` stdin? | `session_id`, `transcript_path`, `cwd`, `hook_event_name`, and `source` (`startup`; `resume` with `--resume`). No `permission_mode` and no `model`. On `resume` four more keys about the prompt cache were present |
| What does an MCP call look like? | `tool_name` is `mcp__<server>__<tool>`, `tool_input` is the tool's own arguments, and `mcp_server` names the server. A deny blocked the call |
| How long does a hook that decides nothing take? | Process time only, 25 runs each: a script that reads stdin and exits, median 32 ms with Python 3.9 and 24 ms with Python 3.14; the Guard of this repository on a `Bash` call, median 39 ms and 33 ms. The host's own overhead per hook was not measured |
| Where is "hooks are off" recorded? | In the key `disableAllHooks` of a settings file. Passed as `--settings '{"disableAllHooks": true}'`, it stopped every repository hook, and a `Write` that the hook would have blocked created its file. The documentation states that a single hook cannot be turned off. A value passed with `--settings` is in no file that a status report can read |
| What does `claude --version` print? | One line: `2.1.333 (Claude Code)` |
| Does `UserPromptSubmit` run for input that no person wrote? | Yes. When the subagent finished, `UserPromptSubmit` ran with a `<task-notification>` text as `prompt`. Its stdin has the same keys as the one for the prompt of the session |
| Does the session record tell the owner's messages from other input? | The record has the fields `promptSource` (`typed`, `sdk`, `system`) and `turnOrigin` (`human`, `sdk`, `task_notification`) on a prompt entry, and a tool result is a separate kind of entry. The documentation does not describe these fields, and the record is a file that a `Bash` command can write. The adapter therefore does not read it as a source of the owner's intent |

What follows for the adapter:

- A hook in `.claude/settings.json` is a control that an agent can remove with one
  `Bash` command, with effect in the same session. The light profile does not
  judge `Bash`.
- `disableAllHooks` and `--settings` turn every hook off with no record on the
  hook side. A hook cannot report that it did not run.
- A record of an exit code can be exact only for a failed `Bash` call. For a
  call that reached `PostToolUse` the adapter can record that the host reported
  success, not a number.

## Not done

- No host probe of this build on a host version other than 2.1.340, and none
  in an interactive session. Probes are defined in `docs/dhf-conformance.json`.
- No probe in a cloud session that the owner opens by hand. The five cloud
  probes ran in a cloud scheduled-task run.
- No host probe of these parts, which have tests only: a write call that the
  Guard cannot read in the governed profile, a valid grant, a grant for one
  use, a digest that does not match, the lock of a release, a restore that
  fails, and the sources `resume`, `clear`, `compact`, and `fork` of the
  bearing.
- `dhf-task` is installed on one Mac only, by the executing session, for the
  probes.
- No `permissions.deny` rules as a second layer. The rule syntax has to be
  checked against the Claude Code permissions documentation first.
- No probe of these host facts in an interactive session or in a cloud
  session. "Host facts" below covers `claude -p` on one machine only.

## Worktree notes and owner facts

Run these commands from the worktree.

```text
dhf-task note set phase|next <value>
dhf-task note add blocker|finding <text>
dhf-task note drop blocker|finding <index>
dhf-task note show [--json]
dhf-task fact add <text>
dhf-task fact drop <index>
```

`dhf-task note show` also lists the owner facts with their numbers. Read the
numbers there before `fact drop`: a full list drops its oldest item, and the
numbers then change.

Use one-based indexes. Only the owner uses `fact`, from a terminal.
Write a finding after verification. Write a blocker and the next safe task
when blocked or about to stop. Set the working phase when it changes.

Notes live in `~/.claude/dhf/thread-state/<h>.json`, and each note write adds
a line to `~/.claude/dhf/thread-state/audit.jsonl`. Owner facts live in
`~/.claude/dhf/task-state/facts/<h>.json`, with their audit lines in
`~/.claude/dhf/task-state/audit.jsonl`. Sessions in one worktree share its files.
Writes print the worktree root. If the current worktree differs from `CLAUDE_PROJECT_DIR`, writes exit with code 2.

Each value is one line and at most 300 characters. Each list keeps the newest
eight entries. Each file has a 32 KiB limit. The secret pattern check rejects
likely credentials on write and withholds matches on read. A connection string
with a password in it (`scheme://user:password@host`) is one of the patterns.
A secret passed as an argument can already be in the host's tool log. Control
characters, lone surrogates, and the Unicode characters that change the
direction of text are removed from a value.

The Guard lets one `dhf-task note` command through when the words after `note`
contain a subcommand name such as `profile`. This holds for a plain command
line and for an argv list (the command itself, or `bash -lc` with that one
command). A command line with `;`, `|`, `&`, `$`, a backquote, a redirect, or
a parenthesis gets the full check.

In the governed profile, put `~/.claude/dhf/bin` on PATH and use the bare
name `dhf-task`. The Guard blocks shell text that names protected paths,
including the full installed command path and protected paths in note text.

The session-start hook injects these records. One host probe covers the path
from `note set` in one session to the injected line in the next
(`thread.cc-local-note-roundtrip`, sessions started with `claude -p`). The
reminder has no hook registration. The hook is registered for every source of
`SessionStart`, `compact` included, and reads every record again on each run;
probe `thread.cc-local-reinject-after-compaction` covers an automatic
compaction.
