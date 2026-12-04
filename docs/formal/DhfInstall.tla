------------------------------ MODULE DhfInstall ------------------------------
(* A release of control files as one transaction.                             *)
(* Source: dhf/core/install_transaction.py (run, _run_locked, _restore,       *)
(* write_file, target_state).                                                 *)
EXTENDS Naturals, FiniteSets

CONSTANTS N,        \* the targets are 1..N, written in this order
          Keep,     \* targets marked keep: a file that is there is the owner's
          Faults,   \* TRUE: a step can fail with an error (the code then restores)
          Crashes   \* TRUE: the process can be killed at any step

Targets == 1..N
Content == {"missing", "old", "new", "torn"}  \* torn: a part of a write

VARIABLES disk,       \* [target -> content]
          before,     \* the snapshot taken under the lock
          backup,     \* targets with a backup file
          pc, idx,
          touched,    \* targets that the release started to write
          unrestored,
          outcome,
          recorded    \* the release record is written

vars == <<disk, before, backup, pc, idx, touched, unrestored, outcome, recorded>>

Writes(t) == before[t] = "missing" \/ (before[t] = "old" /\ t \notin Keep)
Final(t) == IF Writes(t) THEN "new" ELSE before[t]

Init ==
  /\ disk \in [Targets -> {"missing", "old", "new"}]
  /\ before = disk /\ backup = {} /\ pc = "start" /\ idx = 1
  /\ touched = {} /\ unrestored = {} /\ outcome = "none" /\ recorded = FALSE

Stop(o) == /\ pc' = "done" /\ outcome' = o

\* The digest check, the lock, the unsafe-target check, and the plan.
Start ==
  /\ pc = "start"
  /\ \/ /\ Stop("digest_mismatch")
        /\ UNCHANGED <<disk, before, backup, idx, touched, unrestored, recorded>>
     \/ /\ before' = disk
        /\ IF \A t \in Targets : ~(disk[t] = "missing" \/ (disk[t] = "old" /\ t \notin Keep))
           THEN Stop("unchanged") /\ UNCHANGED backup
           ELSE /\ pc' = "write" /\ UNCHANGED outcome
                \* every backup is on disk before the first write
                /\ backup' = {t \in Targets : disk[t] = "old" /\ t \notin Keep}
        /\ UNCHANGED <<disk, idx, touched, unrestored, recorded>>

\* write_file: path.write_bytes, then chmod. Not a rename: a part of the file can be on disk.
Write ==
  /\ pc = "write" /\ idx <= N
  /\ IF ~Writes(idx)
     THEN idx' = idx + 1 /\ UNCHANGED <<disk, touched, pc>>
     ELSE /\ touched' = touched \cup {idx}
          /\ \/ disk' = [disk EXCEPT ![idx] = "new"] /\ idx' = idx + 1 /\ UNCHANGED pc
             \/ /\ Faults
                /\ \E c \in {disk[idx], "torn"} : disk' = [disk EXCEPT ![idx] = c]
                /\ pc' = "restore" /\ idx' = N
  /\ UNCHANGED <<before, backup, unrestored, outcome, recorded>>

\* The read-back of every target, then the release record.
Finish ==
  /\ pc = "write" /\ idx > N
  /\ \/ /\ Stop("committed") /\ recorded' = TRUE /\ backup' = {}
        /\ UNCHANGED <<disk, before, idx, touched, unrestored>>
     \/ /\ Faults /\ pc' = "restore" /\ idx' = N
        /\ UNCHANGED <<disk, before, backup, touched, unrestored, outcome, recorded>>

\* _restore: every touched target, last one first.
Restore ==
  /\ pc = "restore" /\ idx >= 1
  /\ IF idx \notin touched
     THEN UNCHANGED <<disk, unrestored>>
     ELSE \/ disk' = [disk EXCEPT ![idx] = before[idx]] /\ UNCHANGED unrestored
          \/ /\ Faults /\ unrestored' = unrestored \cup {idx}
             /\ \E c \in {disk[idx], "torn"} : disk' = [disk EXCEPT ![idx] = c]
  /\ idx' = idx - 1
  /\ UNCHANGED <<before, backup, pc, touched, outcome, recorded>>

\* The record of a restore. The backup goes only when the record is written and every target is back.
FinishRestore ==
  /\ pc = "restore" /\ idx = 0
  /\ Stop(IF unrestored = {} THEN "restored" ELSE "restore_failed")
  /\ \E ok \in (IF Faults THEN BOOLEAN ELSE {TRUE}) :
       /\ recorded' = ok
       /\ backup' = IF ok /\ unrestored = {} THEN {} ELSE backup
  /\ UNCHANGED <<disk, before, idx, touched, unrestored>>

\* The process is killed. A write that is in progress can leave a part of the file.
Crash ==
  /\ Crashes /\ pc \in {"write", "restore"}
  /\ pc' = "crashed"
  /\ \/ UNCHANGED <<disk, touched>>
     \/ /\ pc = "write" /\ idx <= N /\ Writes(idx)
        /\ disk' = [disk EXCEPT ![idx] = "torn"] /\ touched' = touched \cup {idx}
  /\ UNCHANGED <<before, backup, idx, unrestored, outcome, recorded>>

Next == Start \/ Write \/ Finish \/ Restore \/ FinishRestore \/ Crash

Spec == Init /\ [][Next]_vars

\* --- invariants that the design must keep ---

\* committed: every target has the new content, a kept file of the owner stays, and there is a record.
CommittedIsComplete ==
  outcome = "committed" => (recorded /\ \A t \in Targets : disk[t] = Final(t))

\* restored: every target is as it was.
RestoredIsBefore == outcome = "restored" => \A t \in Targets : disk[t] = before[t]

\* A file that the owner edited and that is marked keep is never written.
KeepUntouched == \A t \in Keep : before[t] = "old" => disk[t] = "old"

\* While a target differs from what it was, its backup is on disk (except after a commit).
BackupWhileChanged ==
  (pc # "start" /\ outcome # "committed") =>
    \A t \in Targets : (disk[t] # before[t] /\ before[t] = "old") => t \in backup

\* restore_failed keeps the backup.
FailedRestoreKeepsBackup ==
  outcome = "restore_failed" => \A t \in unrestored : before[t] = "old" => t \in backup

\* --- properties that are asked about ---

\* Q8. No target is ever a part of a file when the release has stopped.
NoTornFileAtRest ==
  (pc \in {"done", "crashed"} /\ outcome # "restore_failed") => \A t \in Targets : disk[t] # "torn"

\* Q9. A release that stops with whole files leaves all targets old or all targets new: no half release.
NoHalfRelease ==
  (pc \in {"done", "crashed"} /\ outcome # "restore_failed" /\ \A t \in Targets : disk[t] # "torn") =>
    \/ \A t \in Targets : disk[t] = before[t]
    \/ \A t \in Targets : disk[t] = Final(t)
=============================================================================
