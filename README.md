<h1><img src="assets/readme/hero.svg" width="100%" alt="Delivery Harness Framework (DHF) — seven PROTECT functions and a local Claude Code probe receipt"></h1>

**Delivery Harness Framework (DHF)** helps teams set limits on AI coding agents, record what each agent did, and pick up work in a new session. A shared Guard checks tool calls through adapters for Codex, Claude Code and Antigravity CLI (agy).

[简体中文](README.zh-CN.md) · [Public guide](https://deliveryharness.com) · [Architecture status](https://deliveryharness.com/dhf-architecture-status-en.html) · [Changelog](CHANGELOG.md)

## Inspect a real run

On December 9, 2026, **18 of 18 local probes passed** on one Mac running Claude Code 2.1.340. The agent ran them in a private test repository with `claude -p` and adapter build [`135bb33`](https://github.com/bryanzk/delivery-harness-framework/commit/135bb33bd58733ebfc6a6b38dfbc2d688b1b7c32). The run did not cover interactive sessions.

You can inspect the [recorded evidence](docs/dhf-conformance.json) without installing hooks. Use the [snapshot behind this example](https://github.com/bryanzk/delivery-harness-framework/tree/cb2193e30dbf8a7b1ace9fcbc7cecd51d2a17ea9) and run the commands from its root with Python 3.9 or later. The standard library is enough.

```sh
python3 scripts/dhf_conformance.py check
python3 scripts/dhf_conformance.py doctor --host claude-code-local --host-version 2.1.340
```

The first command prints `conformance table consistent` when the records agree. The second shows the probes behind each function. For example, look for this heading in the report.

```text
## position: enforced_verified
```

In the governed profile, the probe tried to write without a phase that permitted writes. The Guard blocked the write. The receipt documents that specific check on the recorded machine. Running `doctor` reads the table and does not test your installation.

## Choose a host

- **[Codex CLI](docs/adapters/codex.md)** — CLI 0.172.0 on one Mac, across several Guard builds. Most receipts predate the current Guard. Sandbox permissions affect note writes.
- **[Claude Code local](docs/adapters/claude-code.md)** — All seven functions in the run above. Position, Empower and Contain leave an audit trail. They cannot prevent every bypass.
- **[Claude Code cloud](docs/adapters/claude-code.md)** — Restrict, Observe and Thread in a single-repository scheduled task on build `v0.6.0`. A cloud thread in a claude.ai Project runs no repository hook.
- **[Antigravity CLI](docs/adapters/agy.md)** — Restrict, Observe and Transact on agy 1.5.26 with adapter `v0.8.0`. The other four functions are unwired. If the launcher cannot start, calls pass through.

Receipts become stale after 30 days or when the host version changes. Claude Code receipts also bind to the adapter build. For the local run above, the agent performed the owner steps with one-time permission. See the [probe notes](docs/adapters/claude-code.md) before relying on that result.

## How the Guard decides

Suppose an agent resumes a task and tries to edit a file. The workspace owner chooses the profile (`light`, `standard` or `governed`) and which hooks run. The profile determines which checks apply. A prompt cannot change the profile.

The [specification](docs/dhf-spec.en.md) names seven functions **PROTECT**. Each answers a different question.

- **Position** — Which phase does the owner's record permit?
- **Restrict** — Can this call proceed? If blocked, why?
- **Observe** — What did the agent try, and what happened?
- **Thread** — What facts, blockers and next action survive a new session?
- **Empower** — Which action and target did the owner authorize, and until when?
- **Contain** — Is the target inside the permitted write set or protected?
- **Transact** — Can a release update all approved targets together or restore them?

If the Guard core fails, it blocks writes and deletes. Other calls proceed with a record. An owner-disabled hook stays off. For limits that must hold outside the agent, use branch protection, CI and scoped credentials. Written instructions guide the agent even on hosts without hooks.

## Install an adapter

Start with the guide for your host. The two installer commands below only report proposed changes.

- **[Claude Code](docs/adapters/claude-code.md#install-transact)** — The repository owner controls `.claude/settings.json`. Replace `/path/to/repo` with the target repository.
- **[agy](docs/adapters/agy.md#install)** — The machine owner controls installation and removal under `~/.gemini/`. The change affects every agy session.
- **[Codex](docs/adapters/codex.md)** — The machine owner installs the adapter manually under `~/.codex`. Follow the guide's registration checks.

```sh
python3 scripts/install_claude_code_guard.py --repo /path/to/repo
python3 scripts/install_agy_guard.py
```

Only the owner runs an installer with `--write`. Both installers require `--digest` with the approved digest from the [release manifest](scripts/build_release_manifest.py). The latest tagged release is [v0.8.0](https://github.com/bryanzk/delivery-harness-framework/tree/v0.8.0). The local Claude Code run above used a later, untagged build.

<details>
<summary>Set up delivery skills and workspace recovery</summary>

The Claude Code installer leaves skills and workspace helpers separate.

1. Copy [delivery-harness-framework](skills/delivery-harness-framework/), [committee-review-loop](skills/committee-review-loop/) and [project-unknowns-triage](skills/project-unknowns-triage/) into `~/.codex/skills/`, `~/.claude/skills/` or the repository's `.claude/skills/`, depending on the host.
2. Copy all seven `harness_*.py` files from [scripts](scripts/) into the workspace's `scripts/` directory. They import one another. Both adapters use [harness_recover.py](scripts/harness_recover.py) to show workspace records at session start.
3. Copy the [state template](skills/delivery-harness-framework/templates/harness-state.md) to `docs/harness-state.md` in the workspace.

The lifecycle skill defines stage gates. The [skill map](skills/delivery-harness-framework/references/skill-map.md) lists tools for each host.

</details>

## Check the implementation

The [Chinese specification](docs/dhf-spec.md) is authoritative. The [English translation](docs/dhf-spec.en.md) follows it line by line and lists gaps in the implementation. Compare the [Guard core](dhf/core/) with the [host adapters](dhf/adapters/) or inspect the [packet and evidence schemas](schemas/).

```sh
python3 scripts/build_guard_bundle.py --check
python3 -m unittest discover -s tests
```

For a specific packet, run `python3 scripts/validate_dhf_packet.py path/to/packet.json`. To inspect the release file hashes, run `python3 scripts/build_release_manifest.py build`.

The source of [deliveryharness.com](https://deliveryharness.com/) is in [site/](site/). The newer pages are written in [site-src/pages/](site-src/pages/): run `python3 scripts/build_site.py` after a change, or after the conformance table changes, and `python3 scripts/check_site.py` to check the links. A push to `main` publishes the site after CI passes.

<details>
<summary>Source history and file changes in v0.1.0</summary>

Some Codex mechanism paths in the conformance table still refer to the source repository. The adapter lives in [dhf/adapters/codex/](dhf/adapters/codex/) here. The source repository's `scripts/sync_codex_home.sh` is absent.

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

</details>

## License

[Apache-2.0](LICENSE) · [Notice](NOTICE)
