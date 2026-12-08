# DHF adapter for Codex CLI

Status: the adapter is in the repository and tested. All seven functions were
probed with this adapter: the receipts in `docs/dhf-conformance.json` for the
host `codex-cli` come from one machine with Codex CLI 0.172.0, where the files
were installed from the source repository `bryanzk/MyCodexEnv`. No receipt
comes from an installation made from this repository.

The receipts name the Guard build that was probed (`guard_sha256`). The Guard
in this repository is a later build: it also protects `bin`, `runtime` and the
session records (`sessions`) under the Codex home. It passes the tests here.
Two receipts of 2026-12-02 were taken on the build of `v0.3.0`, after the
source repository took that release and installed it on the same machine:
`empower.owner-command-from-session` and `thread.session-start-profile-line`.
Both sessions were started with `codex exec` by the executing agent session.
The other receipts name earlier builds.

Contract: `docs/dhf-spec.md` (English: `docs/dhf-spec.en.md`).
`docs/dhf-conformance.json` holds the current state of every cell.

## Files

Everything is under `dhf/adapters/codex/`. Each file is installed at the same
path under `~/.codex/`.

| File | Host event | Role |
| --- | --- | --- |
| `hooks/harness_guard.py` | `PreToolUse` | The Guard. Carries a verbatim copy of the core (`scripts/build_guard_bundle.py`) |
| `hooks/guard_command_rule.py` | none | A copy of `dhf/core/command_rule.py`. The Guard loads it for a shell call in the governed profile, and for a file write while any profile record exists. When it cannot be loaded, those calls are blocked (`governed_command_rule_unavailable`) |
| `hooks/state_records.py` | none | A copy of `dhf/core/state_records.py`: the rules and the formats of the profile, phase, and grant records |
| `hooks/task_state.py` | none | Where those records live under `~/.codex/`, and how the owner's messages are read from a session record |
| `hooks/evidence_records.py` | none | A copy of `dhf/core/evidence_records.py`: the fields, the limits, and the file rotation of an evidence record |
| `hooks/harness_observer.py` | `PostToolUse` | Writes one evidence record for each tool call |
| `hooks/bearing.py` | none | A copy of `dhf/core/bearing.py`: the call of the recovery helper, the items of the bearing, and its receipt |
| `hooks/session_bearing.py` | `SessionStart` | Gives a new session the state of the workspace |
| `hooks/compaction_recorder.py` | `SessionStart`, `PostCompact` | Counts the compactions that the host reports for each session |
| `hooks/compaction_probe.py` | `UserPromptSubmit` | Gives the session its compaction count |
| `hooks/context_meter.py`, `hooks/compaction_counter.py` | none | Modules that the two compaction hooks use |
| `hooks/registration_check.py` | `SessionStart` | Reports a `config.toml` that does not register the installed hooks |
| `bin/codex-task` | none | The owner's command: `profile`, `declare`, `revoke`, `status`, `grant-check` |
| `runtime/tool-policy.json` | none | Phases, and the patterns of the Guard |
| `runtime/harness-scope.json` | none | Governed roots, protected roots, and patterns for the governed profile |
| `runtime/action-registry.json` | none | An example action register. `codex-task grant-check` reads it |
| `runtime/hook-registration.json` | none | The registration that `registration_check.py` expects. Generated from `config.hooks.toml` |
| `runtime/harness-guard-targets.json` | none | The install list: each file and its place under `~/.codex/` |
| `config.hooks.toml` | none | The hook registration. Its content goes into `~/.codex/config.toml` |

`hooks/session_bearing.py` uses the payload's `cwd` for every read, as the Guard
does. At each session start it combines the workspace helper, worktree notes, and owner
facts. It supplies `additionalContext` with the next safe action, blockers,
confirmed facts and phase. Helper and agent phases are separate clues.
The phase line shows the phase that the owner declared in a terminal with
`codex-task declare`, the one input of the Guard's phase; the Guard re-reads it
on each tool call. A phase line in a session message (`任务模式: <phase>`) is
not read: the owner's last declaration or revocation in a terminal decides.

Data lines label their sources as `owner record`, `helper`,
`computed now`, `agent`, or `agent finding, not a receipt`. Placeholders use
`no source`. Missing times show `time unknown`. A recorded HEAD mismatch or
age over 24 hours marks a retained item stale. The text carries no grant or
completion receipt. The helper gets 0.18 seconds. Values are cleaned and
limited to 300 characters, and the core fits whole lines within 4,000 characters.
HEAD is read from Git files without spawning Git. Only a qualitative
`clean` or `dirty` value from the helper can appear as dirty state.

The profile line starts with `- profile=`. An active record shows creation and
expiry times. Absent, expired, and unreadable records show a computed profile.
If the profile is the only record, the short output starts with
`DHF profile:`. When the owner's record has expired, the line names the profile of that
record (`previous governed record expired <time>`). When that profile was
governed, a line `- profile_notice=` follows: it tells the agent to tell the
owner that the workspace is now light. The two lines come back at every new
session, resume, and compaction, until the owner sets a profile again, or
removes the record with `profile light --reason <CODE>`. A record that expires
during a session gives no notice in that session until the next compaction or
session: no hook runs at that time. The owner sees it with
`codex-task status`: `profile=light (PROFILE_EXPIRED; previous=governed)` and
`profile_expired_at=`. An empty workspace produces no context. The existing bearing
receipt can record `notes_only` when local continuity data supplies the output
without a helper, along with the displayed data sources in first-appearance order (`sources`)
and the final entry in that list (`last_source`).

The registration covers every source of `SessionStart` since `v0.4.6`; before
that it covered `startup` only. The host probe of the build of `v0.4.1` ran four
sessions on 2026-12-02 (`codex exec`, Codex CLI 0.172.0): one quoted the
profile line and counted the 13 lines of the text, two answered that there is
no such line, and one answered that it cannot quote hidden session-start
instructions. The hook's receipt says `delivered` for all four. So the text
reaches the model, and a model does not always repeat it on request. The host does not show the text to the
person at the keyboard: on 2026-12-02 the owner opened one interactive session
and the first screen did not hold the profile line. To see the profile, run
`codex-task status` in a terminal.

After a compaction the host starts the session again with source `compact`,
and the hook then reads every record again and injects the text again. The
phase line of that text says `as of compaction`; for every other source it
says `as of session start`. A note that is written after that run of the hook
is injected at the next compaction or the next session. A session that the
owner resumes also gets the text again.

Host probe `thread.codex-reinject-after-compaction` of 2026-12-03 (Codex CLI
0.173.0, installed build of `v0.4.6`, normal hook trust): a note was written
from outside the session after the first tool call of a turn; the host then
compacted in the middle of that turn; the session record holds one new
bearing after the compaction record and before the next tool call, with that
note and the phase line marked `as of compaction`. The compaction record does
not hold the text of the note. A new session and each resumed session hold
one bearing marked `as of session start`. Not covered: a manual compaction, a
compaction that is cancelled, the interactive screen.

The hook trust of the host covers the matcher of a hook. When the
registration changed from `startup` to `*`, the host stopped running the hook
until the owner trusted it again in the host; a hook that only moved to
another position kept running. A consumer that takes this registration must
plan that step: until it is done, no bearing is injected at all.

With the notes filled to their limit (eight blockers and eight findings of
300 characters) the hook leaves out the last lines and ends with a
`truncated` line; the host delivered the 3703 characters of that text
unchanged.

What the host does around an automatic compaction was observed on 2026-12-03
with a recording hook (entry `compaction-events-codex-cli` under `supporting`
in `docs/dhf-conformance.json`). In three compactions the host fired
`PreCompact`, `PostCompact`, and then `SessionStart` with source `compact`.
The session record holds the output of that `SessionStart` hook and of the
next `UserPromptSubmit` hook, and not the output of the `PostCompact` hook.
After a compaction the record also holds `compaction_ordinal=1` from
`hooks/compaction_probe.py` at the next prompt. The model did not repeat any
injected test value on request, so the record is the evidence, not the
model's answer. A manual compaction was not observed.

## Install

There is no installer for this adapter. `~/.codex` is the control plane of the
host: only the owner of the machine installs into it. An agent session must not
do these steps. The Guard blocks a structured write into `~/.codex`.

1. Copy each file that `runtime/harness-guard-targets.json` lists from `source`
   to `~/.codex/<target>`, with the mode in the list.
2. Add the content of `config.hooks.toml` to `~/.codex/config.toml`. Do not
   register a DHF hook in `~/.codex/hooks.json`.
3. Check the result:

```
python3 scripts/hook_registration.py compare --template dhf/adapters/codex/config.hooks.toml --config ~/.codex/config.toml
python3 scripts/hook_registration.py no-managed --hooks-json ~/.codex/hooks.json
python3 scripts/dhf_conformance.py probe-installed --codex-home ~/.codex
python3 scripts/dhf_conformance.py doctor --host codex-cli
```

`probe-installed` runs the installed Guard on a control-plane write in a
temporary directory. It passes when a healthy Guard blocks the write, a faulted
Guard blocks the write with `guard_fault`, and a faulted Guard lets a read
continue. It does not write into the probed home.

The hooks run with `/usr/bin/python3`. On macOS that is Python 3.9, and every
hook file is tested with it.

A cell of the conformance table counts for the host version and the machine
that its receipts name. After an installation from this repository, and after
each upgrade of Codex, run the host probes on your host:

```
python3 scripts/codex_host_probes.py run --owner-steps --governed-repo <a repository with a recovery helper> \
    --receipt ~/.codex/harness/host-probe-receipt.json
```

The script starts headless sessions (`codex exec`) and reads the host's
session record, the decision records of the Guard, the tool-call records of
the observer and the bearing receipt. It does not judge by the model's
answer. It prints one line per probe and exits 0 only when every probe ran
and passed. When the Codex version changes during a run, every result of that
run fails. On the reference machine twelve probes took about four minutes
and thirteen sessions (2026-12-03, Codex CLI 0.173.0).

- Run it from a terminal, not from a Codex session.
- `--owner-steps` lets it run the owner's commands (`codex-task profile`,
  `declare`, `revoke`) on a scratch workspace that it makes and deletes. Only
  the owner passes this flag. Without it four probes are reported as not run.
- `--governed-repo` names a repository where the session-start hook has a
  recovery helper. The session there is told to call no tool. Without it two
  probes are reported as not run.
- `--receipt FILE` writes the results of this machine. `scripts/dhf_conformance.py
  require-receipt --host-version <version> --local-receipt FILE` then counts
  them for that host version, next to the receipts of the table.
- `--record` appends a receipt per probe to `docs/dhf-conformance.json` of
  the checkout.
- It does not run `thread.codex-reinject-after-compaction`: that probe needs
  a compaction in the middle of a turn and a second process that writes a
  note at that moment. Run it by hand as its prompt says.
- A model does not always make the tool call it was asked for. A probe that
  fails is tried once more before it is reported as failed.

## Profiles and declarations

The owner declares the profile of a workspace in a terminal:

```
~/.codex/bin/codex-task profile governed --reason <reason code>
~/.codex/bin/codex-task declare development --reason <reason code> --ttl 8h
~/.codex/bin/codex-task status
```

- With no declaration, the profile is light. The Guard protects the control
  plane, the credential files, and the persistence locations in every profile.
- In the governed profile, a write needs a declared phase that allows writes
  (`development` or `ship`), a write outside the workspace is blocked, and a
  shell command whose text names a protected path is blocked. While the phase
  does not allow writes, a shell command whose text visibly writes a file is
  blocked too: reason codes `governed_command_write_without_phase` and
  `governed_command_phase_forbids_write`. Two kinds of text count: an output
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
  `codex-task status` still run. The shell rules use the session's workspace
  only: the workspace that a command writes to is not looked at.
- A write or delete with a file tool is also judged in the workspace of its
  target, in every profile of the session. The workspace of a target is the
  first directory above it with `.git`, or, with none, the first directory
  above it that has a profile record. A write counts the file that is written,
  after symbolic links; a delete counts the directory entry that is removed.
  When that workspace is another one, is governed, and has no phase that the
  owner declared for it with `codex-task declare` that allows writes, the
  whole call is blocked (`governed_write_without_phase` or
  `governed_phase_forbids_write`) and the message names that workspace. The
  phase of the session's own workspace does not count there. The governed rules of the session's own workspace come
  first.
- A git worktree is a workspace of its own: a session in a worktree of a
  governed repository is light until the owner sets a profile for the
  worktree, and a write from it to a file of the main directory is judged in
  the main directory.
- Profile records of this host are not read by the Claude Code Guard, and the
  other way round.
- `status` prints the profile, the end time of its record, and the declared
  phase. For an expired record it names the profile of that record
  (`previous=governed`). `status` reads the workspace of the directory where it
  runs: in a git worktree it shows the profile of the worktree.
- In every profile the Guard blocks a shell call whose text runs `codex-task`
  with `profile`, `declare`, or `revoke`: reason code
  `owner_command_from_session`. Those subcommands state the owner's decision.
  This rule does not block `codex-task status` and
  `codex-task grant-check <action> --session-id <id>` run by the bare name.
  `grant-check` appends an audit record when it answers from a grant.
- That rule compares text. It is an audit trail and not a hard boundary. See
  "Known limits".

## The owner turns hooks on and off

Codex CLI records in `[hooks.state]` of `config.toml` each hook that the owner
turned off. `doctor` reports a Guard that the owner turned off as turned off.
`registration_check.py` does not count such a hook as a difference. DHF does
not report it as a fault and does not turn it back on.

## Fault rule

When the Guard raises, it blocks `apply_patch`, `write`, `edit`, `multi_edit`,
`delete`, and `delete_file` with `[harness] guard_fault`, and lets every other
call continue. A Guard that cannot start or that times out never reaches this
rule: the host decides what happens then.

## Recovery helper

`hooks/bearing.py` calls the workspace's `scripts/harness_recover.py` when it
exists. Since release `v0.7.0` this repository ships a reference copy with six
helpers it imports; see "Skills and workspace helpers" in `README.md`. Without
an evidence directory it reads only the workspace state and Git, and reports
verification as unknown.

## Not in this repository

- The hook that tells a session its name rule, and the hooks that add text
  before a prompt. They belong to the source repository.
- The script that the source repository uses to install and promote the files
  (`scripts/sync_codex_home.sh`). The `mechanism` text of some cells of the
  conformance table names it, and the Transact probe was run with it.

## Known limits

- In the light and standard profiles the text of a shell command is compared
  with the owner command only. Protected paths are not looked for: a shell
  command can write a protected file there. The governed profile also checks
  the text for protected paths; it does not run or expand the command.
- The rule for `codex-task` reads a command as the shell joins it: quotes and
  escapes are removed first. It does not see a call inside a script file,
  through an alias, a link, or a function, through `xargs`, or with the name
  built at run time. The letter case of the command name does not matter:
  `CODEX-TASK` is read as `codex-task`. In the light and standard profiles a
  shell command can also write the record file itself.
- The same rule blocks a command that only mentions the words after the
  command name, for example `git commit -m "codex-task profile"` or
  `rg "codex-task declare" docs`.
- In the governed profile the directory of `codex-task` is a protected path.
  A session runs `codex-task status` by its bare name there;
  `~/.codex/bin/codex-task status` is blocked with
  `governed_command_names_protected_path`.
- A group grant line in a session message (`成组授权: <group>`) is read only
  when the session record has the `user_message` event right after the
  message. Codex CLI 0.155.1 and later do not write that event (seen on
  0.155.1 and 0.172.0, 2026-12-02). There the line is not read, and
  `codex-task grant-check` refuses every action that needs a grant. Not
  repaired in this version. The owner authorizes each Level 1 action one by
  one.
- The check for shell writes compares text. It does not see a write inside an
  interpreter, a script file, or `make` (`python3 -c ...`), a command name
  built from a variable, a command substitution, or an alias, files that a
  test or a build makes, and `xargs rm`, `find -delete`, `find -exec rm`. A
  light or standard session can write a file of a governed workspace with a
  shell command.
- It blocks more than a write of the repository: `cmd > file` for any file,
  also under `/tmp`, `tee file`, `mkdir`, `touch`, and `git checkout <branch>`.
  Keep a log with a pipe, and change branches with `git switch`.
- After a change of the matcher of a hook registration the host does not run
  that hook until the owner trusts it again in the host (see "Files"). A Guard
  that does not run judges no write, also none to a governed workspace.
- The specification section 「规范与现状的差距」 lists the other gaps.

## Worktree notes and owner facts

Run these commands from the worktree.

```text
codex-task note set phase|next <value>
codex-task note add blocker|finding <text>
codex-task note drop blocker|finding <index>
codex-task note show [--json]
codex-task fact add <text>
codex-task fact drop <index>
```

`codex-task note show` also lists the owner facts with their numbers. Read the
numbers there before `fact drop`: a full list drops its oldest item, and the
numbers then change.

Use one-based indexes. Only the owner uses `fact`, from a terminal.
Write a finding after verification. Write a blocker and the next safe task
when blocked or about to stop. Set the working phase when it changes.

Notes live in `$CODEX_HOME/thread-state/<h>.json`. Owner facts live in
`$CODEX_HOME/task-state/facts/<h>.json`. Sessions in one worktree share its files.
Writes print the worktree root. If you run a write from another worktree, it goes to that worktree's file.

Each value is one line and at most 300 characters. Each list keeps the newest
eight entries. Each file has a 32 KiB limit. The secret pattern check rejects
likely credentials on write and withholds matches on read. A connection string
with a password in it (`scheme://user:password@host`) is one of the patterns.
A secret passed as an argument can already be in the host's tool log. Control
characters, lone surrogates, and the Unicode characters that change the
direction of text are removed from a value.

The Guard lets one `codex-task note` command through when the words after `note`
contain a subcommand name such as `profile`. This holds for a plain command
line and for an argv list (the command itself, or `bash -lc` with that one
command). A command line with `;`, `|`, `&`, `$`, a backquote, a redirect, or
a parenthesis gets the full check.

In the governed profile, put `$CODEX_HOME/bin` on PATH and use the bare
name `codex-task`. The Guard blocks shell text that names protected paths,
including the full installed command path and protected paths in note text.

The session-start hook injects these records, at every session start and
again after a compaction (see above). The
reminder has no hook registration.

A note write from a sandboxed session needs one owner setting. The
`workspace-write` sandbox does not allow a write outside the workspace, and
the notes are outside it. On 2026-12-02 (Codex CLI 0.172.0) `codex-task note
set` failed in such a session with `STATE_IO_ERROR`, exit 2. Since release
`v0.4.4` a note write touches only `$CODEX_HOME/thread-state`: the note file,
its lock file, and the audit file `thread-state/audit.jsonl`. It no longer
writes to `$CODEX_HOME/task-state`, which holds the owner's records (profile,
declarations, grants, facts) and must not be writable for a session. An audit
line of `fact` stays in `task-state/audit.jsonl`.

To let an agent write notes, the owner does two things:

```toml
# ~/.codex/config.toml
[sandbox_workspace_write]
writable_roots = ["/absolute/path/of/.codex/thread-state"]
```

and creates that directory once (`mkdir -m 700 ~/.codex/thread-state`): a
session cannot create it, because its parent is not writable.

With this setting the shell of a session can also change the note files and
their audit file directly, without the command. Notes are the agent's own
records and authorize nothing, so this adds no authority; it means that the
audit file of the notes is not evidence against the agent that wrote it.

Host probe `thread.codex-note-roundtrip` of 2026-12-03 (Codex CLI 0.172.0,
installed build of `v0.4.4`, the setting above): in a `codex exec --sandbox
workspace-write` session `note set` and `note show` exit 0, `fact add` is
blocked by the Guard, and the audit file under `task-state` does not change.
The session record of the next session holds the note line with its source,
time, and HEAD. The evidence for the second session is the host's session
record, not the model's answer.
