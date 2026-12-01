# DHF Guard for Claude Code

Status: adapter and installer are in the repository and tested. Installed only in
`bryanzk/dhf-host-probe`, a private probe repository; not installed in any
working repository.

Host probes ran on 2026-11-27 on Claude Code 2.1.332, and their receipts are in
`docs/dhf-conformance.json`:

- Local session: Restrict is `enforced_verified`. Four probes passed.
- Cloud session with one repository, outside a Project: Restrict is
  `enforced_verified`. Three probes passed.
- Cloud thread in a claude.ai Project: Restrict is `text_only`. Repository hooks
  do not run there.

Each receipt names the adapter build that was probed. The local probes of
2026-12-01 ran on build `71517763` with Claude Code 2.1.333. The cloud probes
and the on-failure probe of 2026-11-27 ran on build `46a376de`. The adapter in
this repository is a later build (`a5ea24e3`): the core changed once more after
the probes and was inlined again. The later build passes the repository tests;
it has no host probe receipt of its own. A receipt counts only for the host
version and machine it names. `docs/dhf-conformance.json` holds the current
state of every cell.

Claude Code 2.1.333 folds `..` in a file path before it calls the hook. A path
with a symlink followed by `..` therefore reaches neither the Guard nor the
protected file on this host, and no probe uses one.

Contract: `docs/dhf-spec.md`, sections 7 to 9. The adapter covers Restrict in
the default profile, with host probe receipts, and Observe and Thread, with no
host probe receipt yet. Position has the owner's command, `dhf-task`; no hook
reads its records yet. Empower, Contain, and Transact have no Claude Code
adapter.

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
| `dhf/adapters/claude_code/dhf_registration.py` | The list of this adapter's files, and the comparison of a repository's settings with the registrations. Used by the bearing hook and by `dhf-task status` |
| `dhf/adapters/claude_code/bin/dhf-task` | Position: the owner's command for the profile and the phase of a workspace |
| `dhf/core/state_records.py` | Host-neutral rules of the owner's records |
| `dhf/adapters/claude_code/dhf_state_records.py` | A verbatim copy of that core file. `dhf-task` runs it from source |
| `scripts/install_claude_code_user.py` | Copies `dhf-task` and the two files that it runs to `dhf/bin/` under the Claude Code configuration directory |
| `dhf/adapters/claude_code/settings.fragment.json` | The registrations: two for `PreToolUse`, one each for `PostToolUse`, `PostToolUseFailure`, and `SessionStart` |
| `scripts/install_claude_code_guard.py` | Copies the hook files and a copy of the registrations into a repository, and merges the registrations |

## Where the Guard runs

The hooks travel with the repository: seven files in `.claude/hooks/`
(`dhf_guard.py`, `dhf_observer.py`, `dhf_evidence_records.py`, `dhf_bearing.py`,
`dhf_bearing_core.py`, `dhf_registration.py`, and `dhf_settings.fragment.json`),
plus five entries in `.claude/settings.json`.

| Kind of session | Repository hooks | Source |
| --- | --- | --- |
| Local Claude Code | run | documentation, and probed on 2026-11-27 |
| Cloud session with one repository, outside a Project | run | documentation, and probed on 2026-11-27 |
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
| `Bash` and every other tool | none | not judged |

There is no structured delete on this host. Every delete and move goes through
`Bash`, which the Guard does not parse. This is the known gap of specification
section 8, and it is wider here than on Codex.

One rule lives in the adapter, not in the core: a `Grep` whose root is a
credential location or contains one is denied with `credential_target_access`.
A content search prints matching lines of every file under its root, and the
core judges single files.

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
- When the adapter raises, it denies `Write`, `Edit`, `MultiEdit`, and
  `NotebookEdit` with `[harness] guard_fault` and lets every other call through.
- A Guard that cannot start or that times out never reaches that rule. The
  write registration therefore carries `"onFailure": "block"`, which makes the
  host block the call. The read registration does not, so a broken Guard cannot
  stop reads. `onFailure` needs Claude Code 2.1.295 or later.

## Receipt

`~/.claude/dhf/guard-receipt.json` and `~/.claude/dhf/evidence/<date>.jsonl`,
in the same format as the Codex receipt, with `host`, `remote`, `project_dir`,
and `profile` added. In a cloud session these files live in the session's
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

Limits: the observer has no host probe receipt yet. A session can remove the
registration with one `Bash` command, and `disableAllHooks` turns the hook off;
no record shows either. In a cloud session the records are lost with the
virtual machine.

## Thread

`dhf_bearing.py` runs on `SessionStart`, for every source: `startup`, `resume`,
`clear`, `compact`, and `fork`. Its registration has no matcher. The bearing
does not depend on the host's own session restore.

- It runs the recovery helper of the workspace, `scripts/harness_recover.py`,
  and gives the session one line for each of these items, as
  `hookSpecificOutput.additionalContext`: `phase`, `next_safe_task`,
  `boundary_verdict`, `dirty_status`, `confirmed_facts`, and `blockers`. An item
  that the helper does not give is `unknown`.
- The answer of the helper is data. Only those six keys are read. Each value
  becomes one line of at most 1,000 characters, so a value cannot add a line.
  The whole text has at most 10,000 characters. The text holds no grant and no
  profile.
- The helper and the hook are both files of the repository, with the same
  level of trust. A person who can change one can change the other.
- Time budget: the helper gets 2 seconds. The registration gives the hook 10.
  A helper that is too slow, fails, or prints something that is not a JSON
  object gives no text.
- Receipt: `~/.claude/dhf/bearing-receipt.json` has the last outcome, the
  elapsed time, the repository, and a count of each outcome. This repository
  has no recovery helper; a workspace without one gives no text, and the
  receipt says `no_recover_helper`.
- Registration check: the installed hook compares `.claude/settings.json` with
  `dhf_settings.fragment.json` next to it. For each registration of this
  adapter that is missing, the text has one line, for example
  `- registration_missing=PostToolUse matcher=* hook=dhf_observer.py`. With
  `disableAllHooks` in that file the line is
  `- registration=disabled_by_owner (disableAllHooks)`. The hook reports. It
  repairs nothing.

Limits: the bearing hook has no host probe receipt yet. The check cannot run
when its own registration is missing or when the host has turned every hook
off; then no hook runs and nothing is reported. A setting from
`--settings` or from another settings file is not read.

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
- `profile`, `declare`, and `revoke` run only when the input and the error
  stream are a terminal. Without one the command changes nothing, exits with 3,
  and writes an audit record. Every run that changes a record writes an audit
  record too: `~/.claude/dhf/task-state/audit.jsonl`.
- `status` shows the profile and the phase with the source of each, whether
  the phase is determinate, each registration of this adapter in the workspace
  (`on`, `missing`, or `off` when a settings file has `disableAllHooks`), the
  files of the installation that are missing, and the count of unrecognized
  calls from the Guard's receipt. `--json` gives the same as JSON.
- `status` reads the records and the installation only. It reads no session
  record and no statement of a model: with the same records it gives the same
  phase.
- The Guard denies a `Write`, `Edit`, or `MultiEdit` of `~/.claude/dhf/`, so of
  `bin/` and `task-state/` too.

Limits. This is an audit trail and a speed bump. It is not a hard boundary:

- No hook reads the profile or the phase yet. Until one does, a record changes
  what `status` shows and nothing else.
- A session can run `dhf-task` from `Bash`. The terminal check stops the plain
  call. It does not stop a call through a pseudo terminal (`script`, `expect`,
  Python's `pty`).
- A session can write the record files with a `Bash` command, with no
  `dhf-task` at all. The Guard does not parse shell commands.
- `status` reads `disableAllHooks` in four files: `.claude/settings.json` and
  `.claude/settings.local.json` of the workspace, and `settings.json` and
  `settings.local.json` of the user. It does not see a managed settings file or
  a value from `--settings`.

## Install

```
python3 scripts/install_claude_code_guard.py --repo <path>          # report only
python3 scripts/install_claude_code_guard.py --repo <path> --write  # apply
```

`--write` keeps every setting and hook that other tools registered and replaces
only the entries that run `.claude/hooks/dhf_guard.py`,
`.claude/hooks/dhf_observer.py`, or `.claude/hooks/dhf_bearing.py`. A repository's
`.claude/settings.json` is a control file: run `--write` only with the owner's
authorization for that repository, and commit the eight files so cloud sessions
get them.

The owner's command is a user-level file. It does not travel with a repository:

```
python3 scripts/install_claude_code_user.py          # report only
python3 scripts/install_claude_code_user.py --write  # apply
```

This copies `dhf-task`, `dhf_state_records.py`, and `dhf_registration.py` to
`~/.claude/dhf/bin/`. It changes no settings file. It is not installed on any
machine yet; the tests run it in a temporary home directory.

## Host facts

Measured on 2026-12-01 on Claude Code 2.1.333, local, macOS. Every session was
a headless one (`claude -p`) in the private probe repository, with temporary
hooks that wrote their stdin to a file. The hooks were removed afterwards. An
interactive session and a cloud session were not probed. Samples of the stdin,
with paths and identifiers replaced, are in
`tests/fixtures/claude_code_hook_stdin.json`.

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

- No host probe of the current adapter build, and none on a host version other
  than 2.1.332. Probes are defined in `docs/dhf-conformance.json`
  (`restrict.cc-local-*`, `restrict.cc-cloud-*`) and in `PROBE.md` of the
  private probe repository `bryanzk/dhf-host-probe`.
- No host probe of Observe or Thread. Both hooks are tested with the stdin
  samples of "Host facts" only; they are not installed in any repository.
- `dhf-task` is not installed on any machine, and no hook reads its records.
- No `permissions.deny` rules as a second layer. The rule syntax has to be
  checked against the Claude Code permissions documentation first.
- No probe of these host facts in an interactive session or in a cloud
  session. "Host facts" below covers `claude -p` on one machine only.
- Whether `SessionStart` and `PostToolUse` hooks run in a cloud session with one
  repository: not verified. Only `PreToolUse` has a cloud receipt.
