------------------------------- MODULE DhfGrant -------------------------------
(* The grant record of the owner on Claude Code: one group, one workspace.    *)
(* Source: dhf/core/state_records.py (write_grant, revoke_grant, use_grant,   *)
(* _grant_state, _GrantLock).                                                 *)
EXTENDS Naturals, FiniteSets

CONSTANTS Sessions,   \* agent sessions
          MaxTime, MaxTtl,
          MaxGrants,  \* how many grants the owner writes in one run of the model
          Crashes     \* TRUE: a process can stop between the file write and the audit line

Any == "any"
Ids == 1..MaxGrants

VARIABLES now,
          profile,       \* "light" or "governed"
          grant,         \* the record of the group in grants/<hash>.json
          nextId,
          op,            \* the step that holds the lock: idle, grant2 (audit of a grant), use2 (audit of a use)
          grantAudited,  \* ids with a "grant" audit line
          useAudited,    \* ids with a "group_grant_use" audit line
          spent,         \* ghost: once-grants that a use removed
          revoked,       \* ghost: ids that the owner removed or replaced
          granted,       \* ghost: [id -> number of uses that returned GRANTED, counted up to 2]
          lastUse        \* ghost: the last answer of use_grant

vars == <<now, profile, grant, nextId, op, grantAudited, useAudited, spent, revoked, granted, lastUse>>

None == [st |-> "none", once |-> FALSE, sid |-> Any, exp |-> 0, id |-> 0]
Bad == [st |-> "bad", once |-> FALSE, sid |-> Any, exp |-> 0, id |-> 0]
Idle == [kind |-> "idle", id |-> 0, s |-> Any]
NoUse == [res |-> "none", id |-> 0, s |-> Any, sid |-> Any, profile |-> "light", afterRevoke |-> FALSE]

Init ==
  /\ now = 0 /\ profile = "light" /\ grant = None /\ nextId = 1 /\ op = Idle
  /\ grantAudited = {} /\ useAudited = {} /\ spent = {} /\ revoked = {}
  /\ granted = [i \in Ids |-> 0] /\ lastUse = NoUse

Tick == /\ now < MaxTime /\ now' = now + 1
        /\ UNCHANGED <<profile, grant, nextId, op, grantAudited, useAudited, spent, revoked, granted, lastUse>>

OwnerProfile(p) == /\ profile' = p
                   /\ UNCHANGED <<now, grant, nextId, op, grantAudited, useAudited, spent, revoked, granted, lastUse>>

\* write_grant: under the lock, write the file, then append the audit line.
OwnerGrant(once, sid, ttl) ==
  /\ op.kind = "idle" /\ nextId <= MaxGrants
  /\ grant' = [st |-> "ok", once |-> once, sid |-> sid, exp |-> now + ttl, id |-> nextId]
  /\ revoked' = IF grant.st = "ok" THEN revoked \cup {grant.id} ELSE revoked
  /\ nextId' = nextId + 1
  /\ IF Crashes THEN op' = [kind |-> "grant2", id |-> nextId, s |-> Any] /\ UNCHANGED grantAudited
     ELSE op' = Idle /\ grantAudited' = grantAudited \cup {nextId}
  /\ UNCHANGED <<now, profile, useAudited, spent, granted, lastUse>>

FinishGrant ==
  /\ op.kind = "grant2"
  /\ grantAudited' = grantAudited \cup {op.id} /\ op' = Idle
  /\ UNCHANGED <<now, profile, grant, nextId, useAudited, spent, revoked, granted, lastUse>>

\* revoke_grant: under the lock.
OwnerRevoke ==
  /\ op.kind = "idle"
  /\ grant' = None
  /\ revoked' = IF grant.st = "ok" THEN revoked \cup {grant.id} ELSE revoked
  /\ UNCHANGED <<now, profile, nextId, op, grantAudited, useAudited, spent, granted, lastUse>>

Damage == /\ op.kind = "idle" /\ grant' = Bad
          /\ UNCHANGED <<now, profile, nextId, op, grantAudited, useAudited, spent, revoked, granted, lastUse>>

Answer(res, s) == [res |-> res, id |-> grant.id, s |-> s, sid |-> grant.sid, profile |-> profile,
                   afterRevoke |-> grant.id \in revoked]

\* use_grant: `covered` says that the target is one of the granted targets.
Use(s, covered) ==
  /\ op.kind = "idle"
  /\ LET res == IF profile = "governed" THEN "GOVERNED_FORBIDS_GROUP_GRANT"
                ELSE IF grant.st = "bad" THEN "GRANT_INVALID"
                ELSE IF grant.st = "none" THEN "NO_GRANT"
                ELSE IF now >= grant.exp THEN "GRANT_EXPIRED"
                ELSE IF grant.sid # Any /\ grant.sid # s THEN "SESSION_NOT_COVERED"
                ELSE IF ~covered THEN "TARGET_NOT_COVERED"
                ELSE "GRANTED"
     IN IF res # "GRANTED"
        THEN /\ lastUse' = Answer(res, s)
             /\ UNCHANGED <<grant, op, useAudited, spent, granted>>
        ELSE /\ grant' = IF grant.once THEN None ELSE grant
             /\ spent' = IF grant.once THEN spent \cup {grant.id} ELSE spent
             /\ IF Crashes
                THEN /\ op' = [kind |-> "use2", id |-> grant.id, s |-> s]
                     /\ UNCHANGED <<useAudited, granted, lastUse>>
                ELSE /\ useAudited' = useAudited \cup {grant.id}
                     /\ granted' = [granted EXCEPT ![grant.id] = IF @ < 2 THEN @ + 1 ELSE @]
                     /\ lastUse' = Answer("GRANTED", s)
                     /\ UNCHANGED op
  /\ UNCHANGED <<now, profile, nextId, grantAudited, revoked>>

FinishUse ==
  /\ op.kind = "use2"
  /\ useAudited' = useAudited \cup {op.id}
  /\ granted' = [granted EXCEPT ![op.id] = IF @ < 2 THEN @ + 1 ELSE @]
  /\ lastUse' = [res |-> "GRANTED", id |-> op.id, s |-> op.s, sid |-> Any, profile |-> profile,
                 afterRevoke |-> FALSE]
  /\ op' = Idle
  /\ UNCHANGED <<now, profile, grant, nextId, grantAudited, spent, revoked>>

\* The process stops after the file write and before the audit line. The lock goes with it.
Crash ==
  /\ Crashes /\ op.kind # "idle" /\ op' = Idle
  /\ UNCHANGED <<now, profile, grant, nextId, grantAudited, useAudited, spent, revoked, granted, lastUse>>

Next ==
  \/ Tick \/ FinishGrant \/ OwnerRevoke \/ Damage \/ FinishUse \/ Crash
  \/ \E p \in {"light", "governed"} : OwnerProfile(p)
  \/ \E once \in BOOLEAN, sid \in Sessions \cup {Any}, ttl \in 1..MaxTtl : OwnerGrant(once, sid, ttl)
  \/ \E s \in Sessions, covered \in BOOLEAN : Use(s, covered)

Spec == Init /\ [][Next]_vars

\* --- invariants that the design must keep ---

\* A grant marked `once` covers one use.
OnceAtMostOnce == \A i \in spent : granted[i] <= 1

\* A use never succeeds from a grant that the owner removed or replaced.
NoUseAfterRevoke == lastUse.res = "GRANTED" => ~lastUse.afterRevoke

\* A grant for one session is not used by another session.
SessionBound == (lastUse.res = "GRANTED" /\ lastUse.sid # Any) => lastUse.sid = lastUse.s

\* A use that succeeds has its audit line.
UseIsAudited == \A i \in Ids : granted[i] > 0 => i \in useAudited

\* --- property that is asked about ---

\* Q5. Every grant that is in effect, and every grant that was spent, has its audit line.
AuditComplete ==
  op.kind = "idle" =>
    /\ grant.st = "ok" => grant.id \in grantAudited
    /\ spent \subseteq useAudited
=============================================================================
