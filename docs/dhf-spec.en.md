# DHF specification

Version: v0.5 (2026-11-26).
Status: Sections 1 to 6 and section 10 are the v0.1 content, and the owner approved them on 2026-11-26. Sections 7 to 9 are new in v0.2, and the owner approved their merge on 2026-11-26. v0.3 adds four owner decisions of the same day. v0.4 adds the second round of owner decisions of the same day. That round has three topics: group authorization, "unrecognized" calls by profile, and the two enforcement points for the "execute" gap. v0.5 adds two topics: who sets the profile, and which functions each of the three profiles enables.
Language: English. This file, `docs/dhf-spec.en.md`, is a translation of `docs/dhf-spec.md`. The Chinese file is the authoritative source. The authoritative copy is in the repository `bryanzk/delivery-harness-framework`. If this translation and the Chinese file are different, the Chinese file is correct. The public site deliveryharness.com also has a Chinese page and an English page of this specification. A file with this name in a different repository is a copy. Do not change a copy.

## 1. Status of this page

- This page is the DHF specification. It gives rules only. It does not describe an implementation.
- The rules on this page do not depend on one host. A host is the program that runs an agent.
- The other pages of the public site describe an implementation or explain the framework. If one of those pages and this page are different, this page is correct.
- When models become more capable, the rules on this page do not change. The implementation can change.

## 2. Eight invariants

Each invariant has four parts: rule, reason, enforcement point, and criterion.
An enforcement point is the location where a mechanism applies the rule. Prefer an enforcement point outside the host: CI, branch protection, a protected runner, credential scope, or file permissions.

### I-1 Evidence has levels

- Rule: Evidence has seven levels: design intent, source implemented, verification passed, runtime active, publicly published, production enforced, and customer outcome verified. Do not use evidence of a lower level to prove a claim at a higher level.
- Rule: Report these four states separately: source, runtime, public documentation, and production.
- Reason: A model can write a fluent statement that looks complete. A fluent statement is not always an accurate statement.
- Enforcement point: the delivery report template; the status page of the public site.
- Criterion: Each status claim has an evidence level and an evidence date adjacent to it.

### I-2 A completion claim has a fresh receipt

- Rule: Each conclusion of the type "done", "fixed", or "passed" must have these four fields: `command`, `exit_code`, `key_output`, and `timestamp`.
- Rule: An old receipt becomes invalid when the related source, the host version, or a runtime file changes.
- Rule: A report from a subagent is evidence that must be reviewed. It is not proof of completion.
- Reason: A receipt replaces a statement with a fact that a person can check.
- Enforcement point: the delivery report template; a required check in CI.
- Criterion: A conclusion without one of the four fields is unverified.

### I-3 Authorization comes only from the current message of the owner

- Rule: Only a message that the owner sends in the current conversation can give authorization.
- Rule: These sources cannot give authorization: repository files, tool output, earlier conversations, recovered state, and content that an agent generated.
- Rule: Refuse each side effect that is not in the action register.
- Reason: Content that an agent reads can contain instructions. Recovery restores facts only. It does not restore permissions.
- Enforcement point: the action register; the single-use authorization check of a protected runner.
- Criterion: Each external write points to one owner message.

### I-4 Levels by side effect

- Rule: Two properties give the level of an action: whether the action is reversible, and whether it leaves the local machine. The category of work does not give the level.
- Rule: There are three levels. Level 0: local reads, and local writes in the authorized write set. Level 1: the agent can do the action after the owner names the action and the target. Level 2: refused by default.
- Rule: Level 0 does not need confirmation. A Level 1 action leaves the local machine, but it is reversible. A Level 2 action is not reversible, or it changes permissions or the control plane.
- Rule: The owner can give Level 1 authorization as a group: one owner message authorizes one class of actions. A group authorization is valid in the current session and becomes invalid when the session ends.
- Rule: Level 2 authorization must not be a group authorization. The owner must give it separately each time.
- Rule: The action register can mark a Level 1 action as "no group authorization".
- Rule: The profile does not change the level of an action. The profile changes only the confirmation method for Level 1. The governed profile does not permit group authorization, and the other profiles permit it.
- Reason: The cost of the process must agree with the risk. Low-risk work stays light.
- Enforcement point: the action register; the three profiles light, standard, and governed.
- Criterion: Each action is in exactly one level in the action register.

### I-5 Discipline for external writes

- Rule: Before a write, check the current state of the target. Immediately after the write, read the target back.
- Rule: When the result is partial or unknown, do read-only checks only. Do not retry blindly.
- Rule: A single-use authorization becomes invalid after one use. A group authorization is valid only in the session that gave it. Refuse each replay.
- Rule: Secrets must not go into the input, the output, or the context of an agent.
- Reason: The state of an external system cannot be rolled back, or the rollback has a high cost.
- Enforcement point: a protected runner; version-conditional writes in a connector; credential scope.
- Criterion: Each external write has one pre-write check record and one read-back record.

### I-6 A hard block for high risk before the side effect

- Rule: A mechanism must block a high-risk action before the side effect occurs. A prompt alone is not sufficient.
- Rule: Prefer an enforcement point outside the host. A hook in the host is only a supplement.
- Rule: Each blocking point must leave a record of its operation. If no record shows whether a blocking point was called, that blocking point is unverified.
- Reason: A prompt can only give advice. A hook in the host stops when the host is replaced, when the host is upgraded, or when a third party rewrites the configuration.
- Enforcement point: branch protection; CI; a protected runner; file permissions; a host hook (as a supplement).
- Criterion: In the action-to-enforcement-point table, each Level 2 action has a minimum of one verified enforcement point, or an acceptance record from the owner.

### I-7 Continuity is kept outside the conversation

- Rule: One fact has only one authoritative source. Other locations contain only a pointer.
- Rule: Trust sources in this sequence: stable rules, repository map, terminology contract, current state, decision rationale, source and Git, execution evidence, conversation history. Conversation history can give clues only.
- Rule: A new session and a session after compaction recover the phase, confirmed facts, blockers, and next safe action from durable files. Recovery can also include current repository state computed at read time and labeled agent clues. Each item shows its source and time. Missing times are marked unknown, and items whose source changed or whose freshness period elapsed are marked stale. Owner records and workspace recovery results are current state. Neither provides an execution receipt or authorization. Agent notes are clues below source and Git and below execution evidence.
- Rule: Write each owner correction into a durable file.
- Reason: The context window is limited, compaction loses data, and a model does not learn from a correction.
- Enforcement point: the rule files, the policy, and the State Log in the repository.
- Criterion: After all conversation history is deleted, a new session can still give all four items and distinguish current items, stale items, and clues. The same holds for each supported host and compaction scenario by the recovery point in the conformance table. Recovery is immediate after compaction or at the next user prompt. The table lists unsupported hosts and scenarios and any interval of work before delayed recovery.

### I-8 Business decisions are explicit

- Rule: Before implementation, decide each case that affects money, authorization level, customer-visible output, persistence, or runtime permissions. Decide the cases one at a time.
- Rule: There are only four decisions: allow, refuse, human decision, and existing path unchanged. Each case has exactly one decision.
- Rule: When the evidence is not sufficient, the only permitted results are a human decision or a blocker. Do not guess.
- Rule: A test that passes must not change a business guess into a contract.
- Reason: A model does not know the niche business rules that only the customer has.
- Enforcement point: the pre-implementation decision matrix (PIDM); the terminology contract.
- Criterion: Each implementation task has a complete decision matrix before work starts.

## 3. Four conditions before a state change (SAFE)

Before each state change, all four conditions must be true.

| Condition | Meaning | Related invariants |
| --- | --- | --- |
| S: Specification | The scope, the acceptance conditions, and the state definitions are written | I-8 |
| A: Authorization | The current authorization of the owner includes this action and this target | I-3, I-4 |
| F: Facts | There is a fresh test, receipt, or read-back | I-1, I-2 |
| E: Error recovery | There is a checkpoint, a rollback method, or a handoff method | I-5, I-7 |

## 4. Sequence after a failure (RECOVER)

1. Recognize: Identify which of these occurred: a failure, a partial completion, or an unknown result.
2. End: Stop the subsequent side effects.
3. Capture: Save the failure receipt, the target, the version, and the scope of the effect.
4. Obtain: Get the last trusted state from Git, a checkpoint, or the version history.
5. Verify: Check the state with an independent read-back.
6. Escalate: Get owner authorization again for a new HEAD, digest, or version.
7. Resume: Continue only from the next safe action that the checkpoint records.

## 5. Host applicability

This section is the only location in the specification where host names can appear.

| Invariant | Type of enforcement point | Codex local | Claude Code local | Claude Code cloud | agy local |
| --- | --- | --- | --- | --- | --- |
| I-1 to I-5, I-7, I-8 | Repository files, templates, CI, runner | Applicable | Applicable | Applicable | Applicable |
| I-6, enforcement point outside the host | Branch protection, CI, runner, credential scope | Applicable | Applicable | Applicable | Applicable |
| I-6, enforcement point in the host | Hook | Verified on 2026-11-27 (Mac Studio, Codex CLI 0.172.0) | Verified on 2026-12-01 (probe repository, Claude Code 2.1.333) | Single-repository session: verified on 2026-12-01 (probe repository, Claude Code 2.1.333). Project thread: does not run the hooks of the repository | Restrict only: verified on 2026-12-08 (Mac, agy 1.5.26, global install) |

- Each cell in this table must have an evidence date. Mark a cell as "stale" when its date is more than 30 days old.
- "Verified" is true only for the machine and the host version that the cell gives. Other machines and other versions must be probed again.
- `docs/dhf-conformance.json` records the state of each cell, the probe method, and the probe receipt for the seven functions on each host. If this table and that file are different, that file is correct.

## 6. Categories of mnemonics

| Category | Mnemonics | Meaning |
| --- | --- | --- |
| Specification | SAFE, AIRCRAFT, CAP, RECOVER | Rules. This page is their authoritative source. |
| Implementation | PROTECT, BRIDGE | The implementation and the maturity stage of the seven functions on one host. The functions do not change. The implementation changes with the host. |
| Explanation | TRUST, BEST, CARE | Explanations for different readers. They do not add rules. |

Locations of the specification mnemonics on this page:

| Mnemonic | Location on this page |
| --- | --- |
| SAFE | Section 3 |
| RECOVER | Section 4 |
| AIRCRAFT | The trust sequence in I-7. The eight source types, in the sequence that I-7 gives, agree with the eight letters |
| CAP | Continuity agrees with I-7. Accuracy agrees with I-1 and I-2. Permission agrees with I-3, I-4, and I-6 |

## 7. One action description

The core is the decision logic that does not depend on a host. An adapter is the layer that connects one host to the core.
The core accepts only the input that follows. The data structures of a host must not go into the core.

| Field | Meaning |
| --- | --- |
| Session | The identifier of this session |
| Working directory | The working directory at the time of the action, as an absolute path |
| Action type | One of the seven types in the table that follows, or "unrecognized" |
| Target paths | The list of paths that the action uses, as absolute paths |
| Original tool name | The name that the host gives to this call |

| Action type | Meaning |
| --- | --- |
| Read | Read a local file or directory |
| Write | Create or change a local file |
| Delete | Delete a local file, or move it away |
| Execute | Run a local command or program |
| Network | Send a request out of the local machine, with no change to the remote state |
| Remote | Change state outside the local machine: push, publish, send, or call an external write interface |
| Delegate to subagent | Give work to a different agent |

Rules:

- One tool call can make more than one action description. For example, a patch that changes 3 files makes 3 descriptions. A move makes one "delete" and one "write".
- Normalize the target paths before they go into the core: resolve relative paths and symbolic links.
- The original tool name is only for the record. The core must not use the original tool name to make a decision.
- When the adapter cannot classify a call, the action type is "unrecognized". Each "unrecognized" call must leave a record.
- The profile decides whether an "unrecognized" call is blocked. The governed profile blocks such a call of the write type. The other profiles only record it.
- The number of "unrecognized" calls must be in the status report. After the host version changes, a number larger than 0 must be resolved.
- When the adapter cannot get the target paths, it leaves the target paths empty and writes "target not resolved" in the record. It must not guess.

## 8. Contracts of the seven functions

The seven functions are invariants. The implementation can be different on each host.
Each function has four parts: input, output, criterion, and "must not depend on".
For all seven functions, "must not depend on" includes five items: host name, host file names, host data structures, the prompt, and the conversation history. Each function below gives only the additional items.

### Position

- Purpose: Tell which phase the task is in now.
- Input: the durable task state record; the session; the working directory.
- Output: the current phase; the source of this conclusion; whether the conclusion is certain. When the conclusion is not certain, the output is "unknown".
- Criterion: With the same durable state, two calculations give the same result.
- Criterion: After all conversation history is deleted, the result does not change.
- Criterion: When the conclusion is not certain, the output must not be a phase that permits more than "unknown".
- Rule: Phases in agent notes and workspace recovery results are for reference.
- Must not depend on: the statement of the model about its own phase.

### Restrict

- Purpose: Before the side effect occurs, decide whether to allow an action.
- Input: one action description; the boundary from Contain; the phase from Position; the valid authorization from Empower. The profile decides whether the last two inputs are used.
- Output: allow or block. A block has a reason code. Each call leaves one call receipt.
- Criterion: The block occurs before the side effect.
- Criterion: The same input gives the same decision.
- Criterion: The call receipt answers three questions. Was Restrict called? What was the last decision? Is the installed version the version that was called?
- Criterion: A read action is blocked only when the target is a credential.
- Criterion: When the core itself fails, a call with the action type "write" or "delete" is blocked, and the reason code identifies a core fault. Calls of the other types are allowed and leave a record. A failure includes a crash, a timeout, and a result that cannot be parsed. The adapter must make sure that this criterion is satisfied.
- Criterion: Restrict does not resolve the write targets in an "execute" action. This is a known gap. The two enforcement points that follow cover the gap, and Restrict does not.
- Criterion: The immutable flag of the operating system protects the control plane files that change only at a release. The release transaction removes the flag first, and sets it again after the release is complete.
- Criterion: The control plane files that the host also writes do not get the immutable flag. Their content is compared at session start, and a difference from the source must be reported.
- Criterion: The governed profile can add one rule: block a command when its text contains a protected path. The other profiles check only for the authorization command of the owner. They do not check for protected paths, because that check incorrectly blocks read-only commands.
- Criterion: In the governed profile, when the phase does not permit writes, a command is also blocked when its text visibly writes a file. One form is an output redirection to a file other than `/dev/null`. The other form is a command that changes files, such as `rm`, `mv`, `cp`, `touch`, `sed -i`, or `git commit`. This rule uses the workspace of the session. It does not examine the workspace that the command writes to. It reads only the text. It cannot find a write in an interpreter or a script, or a command that a variable or a command substitution assembles.
- Must not depend on: the original tool name; the location of the host configuration files.

### Observe

- Purpose: Record what occurred, for checks and for recovery.
- Input: the action description; the result of the action; the decision from Restrict.
- Output: an append-only evidence record. A verification record has the four fields `command`, `exit_code`, `key_output`, and `timestamp`.
- Criterion: The record is kept outside the conversation, and a new session can read it.
- Criterion: A record does not give authorization.
- Criterion: Secrets do not go into the record.
- Criterion: A failure to write the record must not change the result of the action.
- Must not depend on: the statement of the model about the result.

### Thread

- Purpose: Restore continuity for a new session or a session after compaction.
- Input: Durable state, owner records, workspace recovery results, and agent notes.
- Output: The phase, confirmed facts, blockers, and next safe action at session start and after compaction. Each item has a source and time.
- Criterion: All four items remain available after conversation history is deleted.
- Criterion: Continuity notes and facts grant no permission. Restrict, Position, Empower, and Contain do not read them. The owner's profile, phase, authorization, and boundary declarations remain inputs to decisions.
- Criterion: Agent statements do not satisfy I-2 or serve as receipts. Owner corrections go into owner records. Secrets stay out of continuity records. A previous session's authorization is invalid in a new session.
- Must not depend on: The host's session recovery function or compaction summary.

### Empower

- Purpose: Let the owner explicitly open one capability, and then examine it and revoke it.
- Input: an explicit declaration from the owner that contains the action, the target, and the validity period.
- Output: one authorization record. It can be examined, it can be revoked, and it has an expiry time.
- Criterion: Each authorization record points to one operation by the owner.
- Criterion: After expiry or revocation, the authorization is immediately invalid.
- Criterion: An authorization that is marked as single-use becomes invalid after one use. A replay is refused.
- Criterion: An agent must not create, change, or extend an authorization record.
- Must not depend on: a location that an agent can write to by itself.

### Contain

- Purpose: Tell whether a path is in the permitted range.
- Input: a boundary declaration that the owner maintains. It contains the governed root directories, the protected root directories, and the permitted write set.
- Output: for each target path, one of three answers: inside the boundary, outside the boundary, or protected.
- Criterion: Normalize the path first, then make the decision. Symbolic links and hard links must not bypass the decision.
- Criterion: Three classes are always protected: the installation location of the harness, the credentials, and the autostart locations of the operating system. When the boundary declaration is missing, these three classes stay protected.
- Criterion: An agent must not change the boundary declaration.
- Must not depend on: a working directory that happens to be at a fixed location.

### Transact

- Purpose: Release a set of control plane files to the runtime together, or restore all of them together.
- Input: a fixed list of release targets; a source digest that the owner approved.
- Output: all targets are updated, or all targets are restored. One release record, with the transaction identifier and the hash of each target before and after the release.
- Criterion: If one target fails, the updated targets are restored in the opposite sequence.
- Criterion: When the owner did not approve the digest, the release is refused.
- Criterion: Files that are not in the list are not changed.
- Criterion: A read-back after the release shows that the runtime hashes agree with the source.
- Criterion: The owner does the release. An agent must not do a release and must not approve a digest.
- Must not depend on: the directory structure of the runtime installation. The adapter supplies the target locations.

## 9. Core and adapters

- The core implements the decision logic of the seven functions. The core accepts only the action description of section 7.
- Each host has one adapter. An adapter does only three things. It translates the host call into action descriptions. It translates the core decision into the return format of the host. It registers itself in the host.
- An adapter must not contain rules. The same action description gets the same decision on each host.
- Each combination of function and host must have one probe without side effects and one dated probe receipt. A combination without a receipt is unverified.
- After the host version changes, all the probe receipts of that host become invalid.
- The owner sets the profile explicitly, for each workspace, with an expiry time. When no profile is set, or the profile is expired, the profile is light. When the record is damaged, the profile is governed.
- When a governed record expires, the profile is light, and the record is not renewed. The resumption text at session start, at resume, and after compaction says that the previous governed record expired. It asks the agent to tell the owner. `status` says it too. The notice stays until the owner sets a profile again.
- An agent must not set the profile. Keywords in the prompt must not change the profile.
- Enforcement point of the profile: the owner runs `codex-task profile <profile> --reason <reason code>` in the workspace (`--ttl` is optional, and the default is 8 hours). `task_state` keeps the record. The Guard and the DHF skill read this record. The pre-prompt hook (`dhf_preprompt.py`) does not decide the profile, and the owner keeps it disabled at this time.
- Enforcement point of group authorization: the owner writes the line `成组授权: <group name>` by itself in a session message. A comma separates the groups when there is more than one. The line `成组授权: none` revokes all group authorizations. The action register `codex/runtime/action-registry.json` contains the groups and the actions in each group. Before the agent uses a group authorization, it runs `codex-task grant-check <action> --session-id <session id>`. Only exit code 0 means that the action is authorized, and each use writes one audit record. The governed profile always refuses. The enforcement point of group authorization is different for each host. On Claude Code the owner runs `dhf-task grant <group name> --reason <reason code>` in a terminal. The agent checks with `dhf-task grant-check <action>`, and no session message is read.
- DHF defines only gates (the conditions to go to the next step). It does not define routes (which skill to use). Select skills as necessary. `docs/LIFECYCLE_SKILL_ROUTING.md` is only reference material. It is not a contract, and it is not in the required reading list.
- Functions that the three profiles enable: light has only the fixed blocks of Restrict. Standard is the same as light at this time. Governed also enables Position, Empower, and Contain, and it blocks "unrecognized" calls of the write type.
- In the governed profile, when there is no phase that the owner declared, writes and deletes are blocked, and reads are not affected. The block message must tell how to declare a phase.
- A phase comes only from a declaration of the owner in a terminal (`codex-task declare` on Codex, `dhf-task declare` on Claude Code). The last declaration or revocation counts. A phase line in a session message is not a phase.
- The write guarantee of the governed profile has two parts. File tools: the Guard judges each write or delete in the workspace of the session and also in the workspace of the target. The workspace of a target is the first directory above the target that contains `.git`. When no directory above contains `.git`, it is the first directory above that has a profile record. A write uses the file that is actually written, after symbolic links. A delete uses the directory entry that is removed. The target can be in another governed workspace for which the owner declared no phase that permits writes in a terminal. Then the Guard blocks the full call, and the block message names that workspace. The phase of the session that writes does not authorize that workspace. Shell: the Guard uses only the workspace of the session, see Restrict in section 8. A git worktree is a different workspace, and it does not inherit the profile of the main directory. The two parts are true only when the session that writes loaded the Guard. The Guard must also recognize the action and the target of the call. Each host keeps its own profile records.
- The owner can disable one function on one host. The status report must list a disabled function accurately. Do not report "disabled" as "fault", and do not report it as "normal".
- The owner controls whether each hook is enabled, in the interface of the host (in Codex: `/hooks`). DHF does not supply a switch command that an agent can run, and it does not automatically enable a disabled hook again. When a sync changes the registration location of a hook, the enabled state follows the command of the hook, not its sequence number. When the Guard is disabled, the status report must show this clearly.
- In parallel work, the write sets of the agents and the worktrees must not overlap. The main agent does the integration and the final verification. A shared repository does not mean shared write permission.
- While the owner runs a command in a workspace, an agent does not change the same workspace.
- Each worktree writes its verification receipts into the delivery report, not into the State Log. The main session appends one State Log record on the integration branch, and the record merges to main with the integration PR. When only one session works in series, its own PR is the integration PR.

## 10. Content that is not part of the specification

The content that follows can change with the model and the host. It is not written into the specification:

- Which skill completes which phase.
- The layout, length, freshness threshold, and reminder conditions for continuity text. The specification requires source and time labels, identifiable stale items and clues, and no authorization from continuity text.
- The method that detects context pressure.
- The file name, the registration location, and the data structure of a host hook.
- The specific keywords for the profiles.

## Owner decisions (2026-11-26)

| Topic | Decision | Written in |
| --- | --- | --- |
| Whether the three-level definition of I-4 applies to this repository | It applies | I-4 |
| The default decision when the core itself fails | Block "write" and "delete". Allow the other types and leave a record | Section 8, Restrict |
| Whether to block "unrecognized" calls (first round, replaced by the second round) | Record only, do not block | Section 7 |
| Whether to resolve the write targets in an "execute" action | Do not resolve. It is a known gap, and enforcement points outside the host cover it | Section 8, Restrict |
| Whether Level 1 authorization can be a group authorization | Yes, valid in the session. Not for Level 2. Not in the governed profile | I-4, I-5 |
| "Unrecognized" calls (second round) | Changed to depend on the profile: the governed profile blocks, and the other profiles only record. The number goes into the status report | Section 7 |
| Enforcement points for the "execute" gap | The immutable flag, and a content comparison at session start | Section 8, Restrict |
| Who sets the profile | The owner sets it explicitly, for each workspace, with a time limit. Keywords must not change the profile | Section 9 |
| Which profiles enable Position, Empower, and Contain first | Only the governed profile. The standard profile is temporarily the same as light | Section 9 |
| No phase declaration in the governed profile | Block writes and deletes. Reads continue. The block message tells how to declare a phase | Section 9 |
| Expiry of a governed record (2026-12-03) | The expiry rule does not change, and after expiry the profile is light. Session start, resume, compaction, and `status` say that the previous governed record expired. No hook is added for an expiry during a session; it is a known limit | Section 9 |
| Where a phase comes from (2026-12-04) | Only the last declaration or revocation of the owner in a terminal. Codex no longer reads the phase line in the first line of a session | Section 9 |
| Which workspace decides a governed write (2026-12-03) | File tools: the workspace of the target, with the phase that the owner declared for it in a terminal. Shell: the workspace of the session, and only writes that the text shows | Section 8 Restrict, section 9 |

## Gaps between the specification and the current state

This section records the rules that the specification gives and that the implementation does not satisfy yet. When an item is satisfied, it is removed from this section.

- Block when the core fails: The crash case is implemented and promoted to the runtime. It passes the tests on Python 3.12 and 3.9.6, and no real fault has occurred in a host yet. The host decides the timeout case and the case of a result that cannot be parsed. The adapter cannot make sure of these two cases by itself. A file that cannot be compiled cannot apply this rule. agy 1.5.25 lets a call through when a hook crashes, times out, or returns a result that cannot be parsed. Thus its adapter runs the core in a child process of a launcher. The launcher applies this rule for the three cases (host probe receipt restrict.agy-host-fault). When the launcher itself cannot start, agy lets every call through. By owner decision, this gap stays. `doctor` finds it from outside the host. agy has no delete tool, so on agy this rule covers the write tools only.
- Gap for "execute" actions: The source of the three enforcement points is implemented and promoted to the runtime of the reference machine. The command text check has a host probe receipt (restrict.governed-command-protected-path), and the other two enforcement points do not have one yet. The immutable flag works only on macOS, and the owner can remove it with `chflags nouchg`. The Claude Code adapter sets this flag only on the user-level install targets. It does not set the flag on the hook files in a repository. Its release transaction has a host probe receipt (transact.cc-local-injected-failure), and the flag itself has none. The comparison at session start only reports. It does not repair. The command text check for protected paths works only in the governed profile. The two adapters each have a host probe receipt for it (Claude Code: restrict.cc-local-governed-shell-and-other-tools). It compares text, and it is known that it cannot find the four forms that follow. Form 1: a path that is assembled at run time with a variable, a command substitution, eval, or decoding. A leading `$HOME` or `$CODEX_HOME` is an exception. Form 2: a path that is written in a script file. Form 3: a path with a wildcard in the name of a symbolic-link directory, followed by `..`. Form 4: a wildcard for a file that does not exist yet at the time of the check. By owner decision, these forms are not fixed one at a time.
- Group authorization: The source is implemented and not yet promoted. On Codex CLI 0.155.1 and later versions, the Codex adapter cannot read the authorization line in a session. The host no longer writes the session record that the adapter waits for. This was found on 0.172.0 on 2026-12-02 and is not repaired. The next sentences describe the behavior when the adapter can read the session records. The authorization is written in a session message of the owner, so it is valid only in that session and that repository. The agent checks it with `codex-task grant-check`, and each check that succeeds and uses an authorization writes one audit record. The agent must supply the session id for the check. Thus the agent can also use the authorization of a parallel session in the same repository. No mechanism checks whether the agent does the check first. The grant records of the Claude Code adapter have one host probe receipt: an expired grant is refused (empower.cc-local-expired-grant). A valid grant and a grant for one use have tests only. The agent can run `dhf-task grant` itself in Bash through a pseudo terminal. Thus they leave an audit trail only and are not a hard boundary.
- Action register: It exists in the Codex adapter. The file in the repository `bryanzk/delivery-harness-framework` (`dhf/adapters/codex/runtime/action-registry.json`) is an example. No program other than `codex-task grant-check` reads the action register. The Claude Code adapter has an example in the same format (`dhf/adapters/claude_code/runtime/action-registry.json`). Only `dhf-task` reads that file.
- Path normalization: The protected objects are registered in one table in the core. When a name in the table is a symbolic link, the link and its target are both protected. The same is true for a symbolic link in a protected directory. When a path goes through a symbolic link and then `..`, the decision uses the file that the system actually reaches. This item is promoted to the runtime of the reference machine (2026-12-01). It has host probe receipts (Codex: restrict.symlink-then-parent; Claude Code local: restrict.cc-local-symlinked-key-destination). Claude Code 2.1.333 folds `..` itself before it calls the hook. Thus, on this host, a path with a symbolic link and then `..` reaches neither the Guard nor the protected file. The Guard does not examine the symbolic links in the autostart directories of the system volume (`/System`). The system volume is sealed, and symbolic links in it cannot be added or changed. When a link points to a directory, the Guard also examines the links in that directory, level by level, to the end. When Python imports a module, it runs a cached compiled file and does not examine its content. Thus, the location where the interpreter keeps the compiled files of a protected directory is also registered as a protected directory. The Guard runs the files that it loads only from source. Three directories under the Codex home are control plane too: `sessions` (the session records), `bin` (where `codex-task` is) and `runtime`. A group authorization and a phase line of a session are read from the session records. The number of files in the session records has no limit, so that directory is protected by path only. A symbolic link inside it that leads out is not found. A hard link from outside to a record is not found. The command check of the governed profile does not cover that directory. A command that reads a session record continues. Three cases are not covered. Case 1: paths in shell commands are not resolved (see the gap for "execute" actions). Case 2: the Guard checks only once before the call, so it cannot find a symbolic link that is created or changed after the check. Case 3: a content search (Grep in Claude Code) examines only the search directory. It does not examine whether each file in that directory is a hard link to a protected file. A scan of the full directory before each search is much longer than the time budget of the hook.
- "An agent must not create an authorization record" in Empower: The edit tools of the agent cannot change the declaration. The Guard of each of the two adapters compares the command text, and blocks a declaration command that a session runs directly. The Guard does not see a command that is written into a script file and then run. The Guard also blocks text that only mentions the command. The current state is an audit record only, not a hard boundary.
- "An agent must not set the profile": This is the same as the previous item. The Guard blocks only a profile command that a session runs directly.
- Host coverage: All seven functions have probe receipts on only one machine of one host. On agy, only Restrict, Observe, and Transact are wired. For the state of each cell, see `docs/dhf-conformance.json`.
- Write guarantee of the governed profile: the Guard does not block the forms that follow. A light or standard session writes a file of a governed workspace with a shell command. A write in an interpreter, a script file, or `make` (for example `python3 -c`). A command that a variable, a command substitution, or an alias assembles. Files that a test or a build makes by itself. `xargs rm`, `find -delete`, and `find -exec rm`. Some sessions do not call the Guard. One is a Claude Code session that starts in a repository without the DHF hooks. Another is a Codex session after the hook registration changed and before the owner trusted the hooks again. The Guard of one host cannot read a profile that the owner set on the other host. Known extra blocks: when the phase does not permit writes, the Guard blocks `cmd > any file` (also a file in `/tmp`), `tee file`, `mkdir`, `touch`, and `git checkout <branch>`. To keep a log, use a pipe. To change branches, use `git switch`.
- Notice of an expired governed record: a record can expire during a session. That session then gets no notice until the next compaction or the next session. No mechanical check makes the agent tell the owner. The owner reads `status`.
- Parallel rules: In the current state, the rules are written only in the specification, and no tool enforces them. "A worktree branch does not write the State Log" is a convention without a check. No test has shown yet that two worktrees can merge in parallel without a State Log conflict.
- Thread: The source implements writes to durable continuity records and reads at session start. See the conformance table for runtime evidence. Reminders can prompt a write. Recovery after compaction applies only to hosts and scenarios verified by probes. A direct shell write, a pseudo-terminal, or an owner operation inside a script can bypass safeguards. Operations through the write entry point leave an audit trail. Direct file edits carry no audit guarantee. Secret detection uses patterns. A secret supplied as an argument is already in context and the tool call record before the check. Recovery after compaction is counted when the hook writes its output. The recovery is lost if the host discards that output.
