------------------------------- MODULE DhfNotes -------------------------------
(* A list of notes (blockers, findings, facts) with numbered items.           *)
(* Source: dhf/core/thread_notes.py (_change: add, drop; _load),              *)
(* the `note show` and `note drop` / `fact drop` commands of both adapters.   *)
EXTENDS Naturals, Sequences

CONSTANTS Actors,   \* who runs the command: sessions of one worktree, or the owner
          Cap,      \* ITEM_LIMIT (8 in the code)
          MaxId     \* how many items are added in one run of the model

VARIABLES items,     \* the list in the file, oldest first
          view,      \* [actor -> the list that the actor saw last with `show`]
          nextId,
          lastDrop   \* ghost: the item that the actor meant and the item that went

vars == <<items, view, nextId, lastDrop>>

Trim(s) == IF Len(s) > Cap THEN Tail(s) ELSE s
Without(s, k) == [i \in 1..(Len(s) - 1) |-> IF i < k THEN s[i] ELSE s[i + 1]]

Init ==
  /\ items = <<>> /\ view = [a \in Actors |-> <<>>] /\ nextId = 1
  /\ lastDrop = [done |-> FALSE, meant |-> 0, went |-> 0]

\* add: append, keep the last Cap items. The actor's own view is then old.
Add(a) ==
  /\ nextId <= MaxId
  /\ items' = Trim(Append(items, nextId))
  /\ nextId' = nextId + 1
  /\ view' = [view EXCEPT ![a] = <<>>]
  /\ UNCHANGED lastDrop

\* show: the items with their numbers.
Show(a) == /\ view' = [view EXCEPT ![a] = items]
           /\ UNCHANGED <<items, nextId, lastDrop>>

\* drop <number>: the number comes from the list that the actor saw.
\* The command takes the item that has this number now.
Drop(a, k) ==
  /\ k \in 1..Len(view[a])
  /\ k <= Len(items)   \* otherwise INVALID_INDEX and no change
  /\ lastDrop' = [done |-> TRUE, meant |-> view[a][k], went |-> items[k]]
  /\ items' = Without(items, k)
  /\ view' = [view EXCEPT ![a] = <<>>]
  /\ UNCHANGED nextId

Next == \E a \in Actors : Add(a) \/ Show(a) \/ \E k \in 1..Cap : Drop(a, k)

Spec == Init /\ [][Next]_vars

\* The list never holds more than Cap items.
CapHolds == Len(items) <= Cap

\* Q10. `drop` removes the item that the actor saw under that number.
DropTakesTheItemMeant == lastDrop.done => lastDrop.meant = lastDrop.went
=============================================================================
