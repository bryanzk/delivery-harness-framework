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
the default profile. Position, Empower, Contain, Observe, Thread, and Transact
have no Claude Code adapter.

## Files

| File | Role |
| --- | --- |
| `dhf/core/guard_core.py` | Host-neutral decision and receipt. Shared with the Codex adapter |
| `dhf/adapters/claude_code/dhf_guard.py` | Claude Code adapter. Carries a verbatim copy of the core (`scripts/build_guard_bundle.py`) |
| `dhf/adapters/claude_code/settings.fragment.json` | The two `PreToolUse` registrations |
| `scripts/install_claude_code_guard.py` | Copies the adapter into a repository and merges the registrations |

## Where the Guard runs

The Guard travels with the repository: `.claude/hooks/dhf_guard.py` plus two
entries in `.claude/settings.json`.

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

## Install

```
python3 scripts/install_claude_code_guard.py --repo <path>          # report only
python3 scripts/install_claude_code_guard.py --repo <path> --write  # apply
```

`--write` keeps every setting and hook that other tools registered and replaces
only the entries that run `.claude/hooks/dhf_guard.py`. A repository's
`.claude/settings.json` is a control file: run `--write` only with the owner's
authorization for that repository, and commit the two files so cloud sessions
get them.

## Not done

- No host probe of the current adapter build, and none on a host version other
  than 2.1.332. Probes are defined in `docs/dhf-conformance.json`
  (`restrict.cc-local-*`, `restrict.cc-cloud-*`) and in `PROBE.md` of the
  private probe repository `bryanzk/dhf-host-probe`.
- No `permissions.deny` rules as a second layer. The rule syntax has to be
  checked against the Claude Code permissions documentation first.
- Whether a `deny` from a hook holds in `bypassPermissions` mode, and whether a
  subagent's tool calls reach the hook, are not confirmed.
