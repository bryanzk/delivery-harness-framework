----------------------------- MODULE DhfCompaction -----------------------------
(* The compaction ordinal of a Codex session.                                 *)
(* Source: dhf/adapters/codex/hooks/compaction_recorder.py (apply_event),     *)
(* dhf/adapters/codex/hooks/compaction_probe.py (session_ordinal).            *)
EXTENDS Naturals

CONSTANTS Sessions,
          MaxCompactions,
          StartupOnlyFirst,  \* TRUE: the host gives source "startup" only for the first event of a session
          Misses             \* TRUE: a hook run can be lost (hook disabled, timeout, write error)

Sources == {"startup", "resume", "compact", "clear", "other"}

VARIABLES entry,   \* [session -> record] in compaction_ordinals.json
          truth,   \* ghost: compactions that the host completed in the session
          begun,   \* ghost: sessions that started
          report   \* ghost: the last answer of the probe

vars == <<entry, truth, begun, report>>

NoEntry == [st |-> "none", ord |-> 0, complete |-> FALSE]
Entry(o, c) == [st |-> "ok", ord |-> o, complete |-> c]

Init ==
  /\ entry = [s \in Sessions |-> NoEntry]
  /\ truth = [s \in Sessions |-> 0]
  /\ begun = {}
  /\ report = [outcome |-> "none", ord |-> 0, truth |-> 0]

\* apply_event for SessionStart.
RecordStart(s, src) ==
  IF entry[s].st = "none" THEN [entry EXCEPT ![s] = Entry(0, src = "startup")]
  ELSE entry  \* a known source only refreshes the time; an unknown one changes nothing

\* apply_event for PostCompact.
RecordCompact(s) ==
  IF entry[s].st = "none" THEN [entry EXCEPT ![s] = Entry(1, FALSE)]
  ELSE [entry EXCEPT ![s] = Entry(entry[s].ord + 1, entry[s].complete)]

Observed(new) == \/ entry' = new
                 \/ Misses /\ UNCHANGED entry

\* The host starts or continues a session.
HostStart(s, src) ==
  /\ src = "startup" => (s \notin begun \/ ~StartupOnlyFirst)
  /\ src # "startup" => s \in begun
  /\ begun' = begun \cup {s}
  /\ Observed(RecordStart(s, src))
  /\ UNCHANGED <<truth, report>>

\* The host completes a compaction.
HostCompact(s) ==
  /\ s \in begun /\ truth[s] < MaxCompactions
  /\ truth' = [truth EXCEPT ![s] = @ + 1]
  /\ Observed(RecordCompact(s))
  /\ UNCHANGED <<begun, report>>

\* The record of a session goes: 30 days without an event, or a state file that cannot be read.
Forget(s) ==
  /\ entry[s].st = "ok"
  /\ entry' = [entry EXCEPT ![s] = NoEntry]
  /\ UNCHANGED <<truth, begun, report>>

\* compaction_probe at a prompt of the user.
Probe(s) ==
  /\ s \in begun
  /\ report' = [outcome |-> IF entry[s].st = "none" THEN "no_record"
                            ELSE IF ~entry[s].complete THEN "incomplete_record" ELSE "hit",
                ord |-> entry[s].ord, truth |-> truth[s]]
  /\ UNCHANGED <<entry, truth, begun>>

Next == \E s \in Sessions :
          \/ \E src \in Sources : HostStart(s, src)
          \/ HostCompact(s) \/ Forget(s) \/ Probe(s)

Spec == Init /\ [][Next]_vars

\* The ordinal that the probe gives to the model is the number of compactions of the session.
OrdinalExact == report.outcome = "hit" => report.ord = report.truth

\* The same, for the record itself.
CompleteMeansExact == \A s \in Sessions : (entry[s].st = "ok" /\ entry[s].complete) => entry[s].ord = truth[s]
=============================================================================
