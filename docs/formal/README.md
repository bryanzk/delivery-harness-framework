# Formal models (TLA+)

DHF has state machines that no file names as such: a record on disk, a clock,
and a hook that reads both decide what a tool call may do. These models write
the state machines down and let TLC, the TLA+ model checker, try every order of
events in a small world.

The models are of the code at `a262d53` (v0.4.10), and `DhfGovernance` of the
code at v0.5.0 (SHI-706: a write is judged in the workspace of its target too,
and a governed session with no phase that permits writes blocks shell text that
visibly writes a file). They are not part of a release and no hook reads them.
When a state machine below changes, change its model and run the check again.

## The state machines

| State machine | States | What moves it | Code | Model |
| --- | --- | --- | --- | --- |
| Profile of a workspace | no record, standard, governed, expired, damaged | the owner's `profile` command, the clock, a damaged file | `dhf/core/state_records.py` `profile_status`, `write_profile` | `DhfGovernance` |
| Phase declaration of the terminal | none, declared, expired, damaged | `declare`, `revoke`, the clock | `dhf/core/state_records.py` `phase_status`, `write_declaration` | `DhfGovernance` |
| Phase line of a session (Codex) | not read by the Guard since v0.6.0; the model keeps it to show that it does not count | the first message of the owner | none | `DhfGovernance` |
| Decision of the Guard | fault, fixed protection, owner command, governed rules of the session's workspace, governed rules of the target's workspace | each tool call | `dhf/core/guard_core.py` `decide`, `decide_command`; `dhf/core/command_rule.py` `command_writes_files` | `DhfGovernance` |
| Grant record (Claude Code) | none, in effect, expired, damaged, spent | `grant`, `revoke-grant`, a use, the clock | `dhf/core/state_records.py` `write_grant`, `use_grant` | `DhfGrant` |
| Notes and facts | a list of at most 8 items | `add`, `drop <number>`, `set` | `dhf/core/thread_notes.py` `_change` | `DhfNotes` |
| Compaction ordinal (Codex) | no record, incomplete, complete with a number | SessionStart, PostCompact, the 30-day cleanup | `dhf/adapters/codex/hooks/compaction_recorder.py` `apply_event` | `DhfCompaction` |
| Release transaction | check, lock, backup, write, read back, record; committed, restored, restore_failed | each step, its failure, a killed process | `dhf/core/install_transaction.py` `_run_locked` | `DhfInstall` |

Not modelled:

- The group grant in a session message (Codex): the host does not write the
  session record that it is read from (Codex CLI 0.155.1 and later).
- The reminder counter (`thread_notes.reminder_due`): no hook is registered for it.
- The hook registration check and the outcome of the session-start hook: they
  report and change no state that a decision reads.

## How to run

```sh
TLA2TOOLS=/path/to/tla2tools.jar docs/formal/run.sh
```

It needs Java and `tla2tools.jar` from <https://github.com/tlaplus/tlaplus/releases>.
`run.sh` checks every configuration and compares the result with
`expected.txt`. It exits with 1 when a result is different.

`python3 docs/formal/reproduce.py` runs the counterexamples below against the
code, in a temporary home directory.

## What the configurations say

A `Base` configuration checks the properties that the design must keep. TLC
finds no violation in any of them.

A `Q` configuration asks a question as a property. TLC answers with the
shortest sequence of events that breaks it. A broken `Q` property is a limit of
the design or a decision of the owner, not a failed test: `expected.txt` holds
the property that each configuration breaks today.

| Configuration | Property | Shortest counterexample |
| --- | --- | --- |
| `DhfGovernance_Q1_SessionMarker` | The last word of the owner in a terminal decides the phase | None: TLC finds no violation. Before v0.6.0: the owner set governed and declared no phase in a terminal; a session started with the line `task-mode: development`; a write was allowed, also after the owner declared `review` or revoked in a terminal. The owner decided (SHI-708) that the Guard reads the phase only from the terminal; `reproduce.py` shows both writes blocked |
| `DhfGovernance_Q2_Expiry` | A governed workspace stays governed until the owner lowers it | The owner sets governed; the record expires; the profile is light. The owner decided to keep this (SHI-707): since `v0.5.1` the text of session start, resume, and compaction, and `status`, say that the previous governed record expired. A record that expires during a session gives no notice until the next compaction or session |
| `DhfGovernance_Q3_CrossWorkspace` | A file of a governed workspace is written only in a phase that permits writes there: the session's phase in its own workspace, the phase that the owner declared in a terminal for any other | None: TLC finds no violation (two workspaces, one session). Before v0.5.0: a session of a second, light workspace wrote a file of the governed workspace with a file tool |
| `DhfGovernance_Q3_Shell` | The same, and a shell write that the text shows runs in a governed session only in a phase that permits writes | None: TLC finds no violation. Before v0.5.0: a session of the governed workspace, with no phase, wrote a file with `echo x > f` |
| `DhfGovernance_Q3_HiddenShell` | The same | A session of the governed workspace, with no phase, writes a file with a shell command whose text does not show the write (`python3 -c`, a script). Known gap |
| `DhfGovernance_Q3_CrossShell` | The same | A session of a second, light workspace writes a file of the governed workspace with a shell command: the shell rule reads the session's workspace only. Known gap |
| `DhfGovernance_Q4_Shell` | Only the owner changes a record of the owner | A session of a light workspace changes the record with a shell command that is not the owner command |
| `DhfGrant_Q5_Crash` | Every grant in effect and every grant spent has its audit line | The process stops after the file write and before the audit line |
| `DhfCompaction_Q6_StartupTwice` | A complete record holds the number of compactions | The record is removed, and the host then gives the source `startup` again for the same session |
| `DhfCompaction_Q7_LostEvent` | The same | One run of the PostCompact hook is lost |
| `DhfInstall_Q8_TornFile` | No target is a part of a file after the release stops | The process is killed during the write of a target |
| `DhfInstall_Q9_HalfRelease` | After the release stops, all targets are old or all are new | The process is killed after the write of one target and before the next. The backup is on disk; nothing restores from it |
| `DhfNotes_Q10_TwoActors` | `drop <number>` removes the item that the actor saw under that number | A second actor adds an item to a full list after the first actor read it |

## Limits of the models

- A model is a small world: one or two workspaces, two sessions, a clock of
  three steps (the configurations with two workspaces: one session and a clock
  of two steps). TLC tries every order of events in that world and no other.
- `DhfGovernance` assumes that the session that writes loaded the Guard and
  that the Guard recognized the call. A session in a repository without the
  Claude Code hooks, and a Codex hook that the owner has not trusted again
  after its registration changed, decide nothing; the model does not hold them.
- In `DhfGovernance` every step that is not a decision clears the last
  decision: the properties about it are read in the state right after it.
- A model holds the rules as this directory reads them from the code. It does
  not read the code. `reproduce.py` is the link between the two for the
  counterexamples; nothing links the `Base` properties to the code but review.
- Paths, symbolic links, how a target's workspace is found, and the text
  rules for shell commands are not modelled. Their tests are in `tests/`
  (`tests/test_governed_writes.py`).
