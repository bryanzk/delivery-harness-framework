---
name: project-unknowns-triage
description: Use when a user asks to inventory the unknowns of a project, to run a known/unknown four-quadrant analysis, or to decide the next P0 and P1 of a project from its priorities. Works on any repository that an agent works in. Do not use for an ordinary backlog sort, a code review, or a status summary.
---

# Project Unknowns Triage

The prompts, documents, and context of a project are a map. The code and the
real constraints are the territory. A gap between them is an unknown, and an
agent that reaches a gap has to guess. This skill finds the gaps, ranks them
against the priorities of the project, and names the next P0 and P1.

The method follows the Anthropic article "A field guide to Claude Fable:
finding your unknowns".

This skill analyzes and ranks. It does not change project code.

## Inputs

Three inputs are needed. Ask for a missing one, one question at a time.

- **Project**: a repository path or a project name.
- **Current goal**: what this phase has to deliver.
- **Priorities**: take the first source that exists, and name the source in
  the report:
  1. what the user said in this session;
  2. the instruction files of the repository (`AGENTS.md`, `CLAUDE.md`), a
     roadmap, a plan, or a state log;
  3. priorities and milestones in the issue tracker;
  4. none of these: ask the user for the top three priorities in one or two
     sentences. Do not invent them.

Also ask how well the user knows this code and this domain. The depth of the
blind spot pass depends on the answer.

## Collect evidence

Read both sides and keep the file path of each finding as evidence.

- Map: instruction files, README, specs, plans, implementation notes, state
  logs, skills, issues, and TODO markers.
- Territory: directory layout, core modules, data model and type interfaces,
  tests, recent commits, CI and deploy configuration.

Look for disagreement between the two: the documents say it and the code does
not do it; the code does it and no document says it; one thing is done in two
ways.

## Four quadrants

Each item carries its evidence (a file path or the user's words) and a mark:
`stated` or `inferred`.

| Quadrant | Meaning | Where to look |
| --- | --- | --- |
| Known knowns | Requirements and decisions that are written down | Documents, prompts, approved plans |
| Known unknowns | Questions that are known to be open | TODO, TBD, open issues, open items of a plan, the user saying "not decided" |
| Unknown knowns | Things that are assumed, not written, and recognized on sight | Consistent habits in the code that no document mentions; taste in naming, visuals, and interaction; points the user corrected more than once |
| Unknown unknowns | Things nobody has considered | Blind spot pass: usual traps of the domain, failure modes, security and compliance, operations, cost, a better approach |

How to work each quadrant:

- **Known knowns**: list only those that bear on the current goal. Check them
  for contradiction. Mark a rule that is more specific than it needs to be: it
  makes an agent hold a course when it should turn.
- **Known unknowns**: write each as one answerable question, and name what can
  answer it: the user, the code, an outside source, or an experiment.
- **Unknown knowns**: these are candidates until the user confirms them. Where
  possible, show two or three clearly different options and let the user pick.
  Do not ask the user to describe a preference from nothing.
- **Unknown unknowns**: scale the pass to what the user knows. Say little about
  familiar ground and more about unfamiliar ground. For each item, say why it
  was easy to miss and what happens if it is ignored.

## Score and rank

Score each item of the last three quadrants as high, medium, or low on four
factors:

1. **Priority link**: does it stand in front of a high priority?
2. **Architecture**: does the answer change the data model, a type interface,
   a module boundary, or an outside dependency?
3. **User-facing**: can a user see or feel the difference?
4. **Rework cost**: how hard is it to undo a wrong guess?

Record a fifth value, **cost to resolve**: the effort to find the answer.

Ranks:

- **P0**: it blocks the first priority, and it changes the architecture or its
  rework cost is high. Code should not continue until it is resolved. At most
  three.
- **P1**: it bears on a top priority, and it is user-facing or its rework cost
  is medium or higher. It can be resolved while implementation goes on. At
  most five.
- **Parked**: the rest. Give one sentence of reason and the condition that
  promotes it.

Between two items with similar scores, the one that is cheaper to resolve goes
first. More than three P0 items mean that the goal is too wide: propose a
narrower goal instead of forcing a rank.

## One action per P0 and P1

Choose the cheapest action that is sufficient.

| Action | Use |
| --- | --- |
| Blind spot pass | Unknown unknowns; an unfamiliar module or domain |
| Throwaway prototype | Unknown knowns; one file with fake data, seen before anything is wired |
| Contrasting directions | Taste and interaction; several clearly different directions to react to |
| Option list | The space of solutions is not explored; a list from the cheapest to the most ambitious |
| Interview | Known unknowns; one question at a time, only questions that change the architecture |
| Reference implementation | Detail that is hard to put in words; point at existing source and say what to look at |
| Implementation plan | Before implementation; the decisions most likely to change come first, mechanical changes last |
| Implementation notes | During implementation; log each decision; on a departure from the plan take the conservative option and record it under "Deviations" |
| Explainer and quiz | After implementation; the user passes the quiz before the merge |

For each action state what is done, what it produces, who does it (the user or
an agent), and the condition that shows it is done.

## Output

Answer in the conversation unless the user asks for a document.

```
# <project>: unknowns triage, <date>

Goal: <one sentence>
Priorities: 1. ... 2. ... 3. ... (source: ...)

## Result
P0 (resolve before more code)
1. <unknown> -> <action> -> <done when>

P1 (resolve in parallel)
1. <unknown> -> <action> -> <done when>

## Four quadrants
### Known knowns
### Known unknowns
### Unknown knowns (to confirm)
### Unknown unknowns
(each item: content | evidence | stated or inferred)

## Scores
unknown | quadrant | priority link | architecture | user-facing | rework cost | cost to resolve | rank

## Parked
<item> | <reason> | <promote when>

## To confirm
<at most three questions, the one with the largest effect first>
```

## Rules

- The result comes first: the user reads P0 and P1 before anything else.
- Nothing without evidence is written as fact. An inference is marked
  `inferred`.
- An unknown known does not move to known knowns before the user confirms it.
- When a file or a system cannot be read, say so, and say what that does to
  the result.
- When a long task has gone wrong, return to this procedure and fill in the
  unknowns. Do not recommend the same attempt again.
- After the user answers a question or confirms a candidate, update the
  quadrants, rank again, and report only what changed.
- Where the repository has a lifecycle skill with stage gates, the P0 and P1
  actions enter that lifecycle as ordinary work: each action passes the gate
  of its stage.
