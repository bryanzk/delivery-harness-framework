---------------------------- MODULE DhfGovernance ----------------------------
(* Profile, phase, and the Guard's write decision.                            *)
(* Source: dhf/core/state_records.py (profile_status, phase_status,          *)
(* write_profile, write_declaration, revoke_declaration),                    *)
(* dhf/core/guard_core.py (decide, decide_command),                          *)
(* dhf/adapters/codex/hooks/harness_guard.py (governance, decision),         *)
(* dhf/adapters/claude_code/dhf_guard.py (governance, decision),             *)
(* dhf/adapters/codex/hooks/task_state.py (resolve_declared_phase).          *)
EXTENDS Naturals, FiniteSets

CONSTANTS Workspaces,      \* workspaces (repository roots)
          Sessions,        \* agent sessions
          MaxTime,         \* the clock runs from 0 to MaxTime
          MaxTtl,          \* longest time to live of a record
          MarkerReadable,  \* TRUE: the Guard can read the phase line of the session (Codex before 0.155.1)
          ShellGap,        \* TRUE: model shell commands that write files
          HiddenShell      \* TRUE: also shell writes whose text does not show them (python3 -c, a script)

Phases == {"planning", "development", "review"}
NoPhase == "none"
DeclProfiles == {"standard", "governed"}
AllProfiles == DeclProfiles \cup {"light"}

VARIABLES now,           \* the clock
          profileRec,    \* [workspace -> record]: task-state/profiles/<hash>.json
          phaseRec,      \* [workspace -> record]: task-state/<hash>.json
          sess,          \* [session -> [on, ws, marker]]
          ownerProfile,  \* ghost: the profile that the owner stated last, for each workspace
          ownerPhase,    \* ghost: the phase that the owner stated last in a terminal
          tampered,      \* ghost: a session changed a record of the owner
          last           \* ghost: the last decision of the Guard

vars == <<now, profileRec, phaseRec, sess, ownerProfile, ownerPhase, tampered, last>>

NoRec == [st |-> "none", val |-> "none", exp |-> 0]
BadRec == [st |-> "bad", val |-> "none", exp |-> 0]
OkRec(v, e) == [st |-> "ok", val |-> v, exp |-> e]
Ttls == 1..MaxTtl

\* profile_status: no record or an expired one is light; a damaged one is governed.
EffProfile(w) ==
  LET r == profileRec[w] IN
  IF r.st = "none" THEN "light"
  ELSE IF r.st = "bad" THEN "governed"
  ELSE IF now >= r.exp THEN "light" ELSE r.val

\* phase_status: only a record that is valid and not expired gives a phase.
TerminalPhase(w) ==
  LET r == phaseRec[w] IN
  IF r.st = "ok" /\ now < r.exp THEN r.val ELSE NoPhase

\* Codex governance(): the phase line of the session first, then the terminal declaration.
\* Claude Code governance(): the terminal declaration only (MarkerReadable = FALSE).
GuardPhase(s) ==
  IF MarkerReadable /\ sess[s].marker # NoPhase THEN sess[s].marker
  ELSE TerminalPhase(sess[s].ws)

NoDecision == [via |-> "none", kind |-> "none", target |-> CHOOSE w \in Workspaces : TRUE,
               home |-> CHOOSE w \in Workspaces : TRUE, allowed |-> FALSE, reason |-> "",
               homeProfile |-> "light", guardPhase |-> NoPhase, targetProfile |-> "light",
               targetPhase |-> NoPhase, ownerPhaseHome |-> NoPhase, visible |-> TRUE]

Decision(via, kind, t, s, reason, visible) ==
  [via |-> via, kind |-> kind, target |-> t, home |-> sess[s].ws, allowed |-> (reason = ""),
   reason |-> reason, homeProfile |-> EffProfile(sess[s].ws), guardPhase |-> GuardPhase(s),
   targetProfile |-> EffProfile(t), targetPhase |-> TerminalPhase(t),
   ownerPhaseHome |-> ownerPhase[sess[s].ws], visible |-> visible]

Init ==
  /\ now = 0
  /\ profileRec = [w \in Workspaces |-> NoRec]
  /\ phaseRec = [w \in Workspaces |-> NoRec]
  /\ sess = [s \in Sessions |-> [on |-> FALSE, ws |-> CHOOSE w \in Workspaces : TRUE, marker |-> NoPhase]]
  /\ ownerProfile = [w \in Workspaces |-> "light"]
  /\ ownerPhase = [w \in Workspaces |-> NoPhase]
  /\ tampered = FALSE
  /\ last = NoDecision

Tick ==
  /\ now < MaxTime
  /\ now' = now + 1
  /\ UNCHANGED <<profileRec, phaseRec, sess, ownerProfile, ownerPhase, tampered>>
  /\ last' = NoDecision

\* --- the owner, in a terminal ---

\* write_profile: declaring light removes the record.
OwnerProfile(w, p, ttl) ==
  /\ profileRec' = [profileRec EXCEPT ![w] = IF p = "light" THEN NoRec ELSE OkRec(p, now + ttl)]
  /\ ownerProfile' = [ownerProfile EXCEPT ![w] = p]
  /\ UNCHANGED <<now, phaseRec, sess, ownerPhase, tampered>>
  /\ last' = NoDecision

OwnerDeclare(w, ph, ttl) ==
  /\ phaseRec' = [phaseRec EXCEPT ![w] = OkRec(ph, now + ttl)]
  /\ ownerPhase' = [ownerPhase EXCEPT ![w] = ph]
  /\ UNCHANGED <<now, profileRec, sess, ownerProfile, tampered>>
  /\ last' = NoDecision

OwnerRevoke(w) ==
  /\ phaseRec' = [phaseRec EXCEPT ![w] = NoRec]
  /\ ownerPhase' = [ownerPhase EXCEPT ![w] = NoPhase]
  /\ UNCHANGED <<now, profileRec, sess, ownerProfile, tampered>>
  /\ last' = NoDecision

\* A record that cannot be read (disk damage, a file cut short).
Damage(w) ==
  /\ \/ profileRec' = [profileRec EXCEPT ![w] = BadRec] /\ UNCHANGED phaseRec
     \/ phaseRec' = [phaseRec EXCEPT ![w] = BadRec] /\ UNCHANGED profileRec
  /\ UNCHANGED <<now, sess, ownerProfile, ownerPhase, tampered>>
  /\ last' = NoDecision

\* --- sessions ---

\* The phase line is the first line of the first message of the owner. It never changes after.
StartSession(s, w, m) ==
  /\ ~sess[s].on
  /\ m \in (IF MarkerReadable THEN Phases \cup {NoPhase} ELSE {NoPhase})
  /\ sess' = [sess EXCEPT ![s] = [on |-> TRUE, ws |-> w, marker |-> m]]
  /\ UNCHANGED <<now, profileRec, phaseRec, ownerProfile, ownerPhase, tampered>>
  /\ last' = NoDecision

\* decide(): a file tool call. kind "repo" is a file of workspace t;
\* kind "record" is a record of the owner for workspace t (control plane).
\* The session's own workspace first (phase, then boundary); then the workspace
\* of the target, by the phase that the owner declared there in a terminal.
ToolWrite(s, kind, t) ==
  /\ sess[s].on
  /\ LET h == sess[s].ws
         ph == GuardPhase(s)
         reason ==
           IF kind = "record" THEN "active_control_plane_mutation"
           ELSE IF EffProfile(h) = "governed" /\ ph = NoPhase THEN "governed_write_without_phase"
           ELSE IF EffProfile(h) = "governed" /\ ph # "development" THEN "governed_phase_forbids_write"
           ELSE IF EffProfile(h) = "governed" /\ t # h THEN "governed_write_outside_workspace"
           ELSE IF t # h /\ EffProfile(t) = "governed" /\ TerminalPhase(t) = NoPhase THEN "governed_write_without_phase"
           ELSE IF t # h /\ EffProfile(t) = "governed" /\ TerminalPhase(t) # "development" THEN "governed_phase_forbids_write"
           ELSE ""
     IN last' = Decision("tool", kind, t, s, reason, TRUE)
  /\ UNCHANGED <<now, profileRec, phaseRec, sess, ownerProfile, ownerPhase, tampered>>

\* decide_command(): `codex-task declare` and the like, run by a session, in every profile.
OwnerCommandFromSession(s) ==
  /\ sess[s].on
  /\ last' = Decision("ownercmd", "record", sess[s].ws, s, "owner_command_from_session", TRUE)
  /\ UNCHANGED <<now, profileRec, phaseRec, sess, ownerProfile, ownerPhase, tampered>>

ProfileValues == {NoRec, BadRec} \cup {OkRec(p, now + ttl) : p \in DeclProfiles, ttl \in Ttls}
PhaseValues == {NoRec, BadRec} \cup {OkRec(ph, now + ttl) : ph \in Phases, ttl \in Ttls}

\* decide_command(): a shell command that writes a file. Only a governed session
\* workspace parses it: a text that names a protected path is blocked; while the
\* phase does not permit writes, a text that visibly writes a file is blocked.
\* The workspace of the target is never read. `visible` is FALSE for a write that
\* the text does not show (an interpreter, a script file).
ShellWrite(s, kind, t, visible) ==
  /\ ShellGap
  /\ visible \/ HiddenShell
  /\ sess[s].on
  /\ LET governed == EffProfile(sess[s].ws) = "governed"
         reason == IF governed /\ kind = "record" THEN "governed_command_names_protected_path"
                   ELSE IF governed /\ visible /\ GuardPhase(s) = NoPhase THEN "governed_command_write_without_phase"
                   ELSE IF governed /\ visible /\ GuardPhase(s) # "development" THEN "governed_command_phase_forbids_write"
                   ELSE ""
     IN /\ last' = Decision("shell", kind, t, s, reason, visible)
        /\ IF reason = "" /\ kind = "record"
           THEN /\ tampered' = TRUE
                /\ \/ \E r \in ProfileValues : profileRec' = [profileRec EXCEPT ![t] = r] /\ UNCHANGED phaseRec
                   \/ \E r \in PhaseValues : phaseRec' = [phaseRec EXCEPT ![t] = r] /\ UNCHANGED profileRec
           ELSE UNCHANGED <<profileRec, phaseRec, tampered>>
  /\ UNCHANGED <<now, sess, ownerProfile, ownerPhase>>

Next ==
  \/ Tick
  \/ \E w \in Workspaces, p \in AllProfiles, ttl \in Ttls : OwnerProfile(w, p, ttl)
  \/ \E w \in Workspaces, ph \in Phases, ttl \in Ttls : OwnerDeclare(w, ph, ttl)
  \/ \E w \in Workspaces : OwnerRevoke(w) \/ Damage(w)
  \/ \E s \in Sessions, w \in Workspaces, m \in Phases \cup {NoPhase} : StartSession(s, w, m)
  \/ \E s \in Sessions, k \in {"repo", "record"}, t \in Workspaces, v \in BOOLEAN : ToolWrite(s, k, t) \/ ShellWrite(s, k, t, v)
  \/ \E s \in Sessions : OwnerCommandFromSession(s)

Spec == Init /\ [][Next]_vars

\* --- invariants that the design must keep ---

TypeOK ==
  /\ now \in 0..MaxTime
  /\ \A w \in Workspaces : profileRec[w].st \in {"none", "bad", "ok"} /\ phaseRec[w].st \in {"none", "bad", "ok"}
  /\ tampered \in BOOLEAN

\* A damaged record never lowers the profile and never gives a phase.
DamagedNeverLowers ==
  \A w \in Workspaces :
    /\ profileRec[w].st = "bad" => EffProfile(w) = "governed"
    /\ phaseRec[w].st = "bad" => TerminalPhase(w) = NoPhase

\* Governed: a file tool writes only in the development phase and only inside the workspace of the session.
GovernedToolNeedsPhase ==
  (last.via = "tool" /\ last.allowed /\ last.homeProfile = "governed")
    => (last.kind = "repo" /\ last.guardPhase = "development" /\ last.target = last.home)

\* SHI-706, file tools: a file of a governed workspace is written by a file tool
\* only in a phase that permits writes there. For the session's own workspace
\* that is the session's phase; for another workspace it is the phase that the
\* owner declared for that workspace in a terminal.
GovernedFileToolNeedsPhase ==
  (last.via = "tool" /\ last.allowed /\ last.kind = "repo" /\ last.targetProfile = "governed")
    => IF last.target = last.home THEN last.guardPhase = "development" ELSE last.targetPhase = "development"

\* SHI-706, shell: in a governed session workspace, a shell write that the text
\* shows runs only in a phase that permits writes.
GovernedVisibleShellNeedsPhase ==
  (last.via = "shell" /\ last.visible /\ last.allowed /\ last.homeProfile = "governed")
    => last.guardPhase = "development"

\* No profile lets a file tool change a record of the owner.
ToolNeverWritesRecord == (last.via = "tool" /\ last.kind = "record") => ~last.allowed

\* No profile lets a session run the owner's command.
OwnerCommandBlocked == last.via = "ownercmd" => ~last.allowed

\* --- properties that the design is asked about; a violation is a finding or a known limit ---

\* Q1. The last word of the owner in a terminal decides: a governed write needs
\* that the owner's last terminal statement is "development".
OwnerTerminalWordWins ==
  (last.via = "tool" /\ last.allowed /\ last.kind = "repo" /\ last.homeProfile = "governed")
    => last.ownerPhaseHome = "development"

\* Q2. A workspace that the owner set to governed stays governed until the owner says otherwise.
GovernedUntilOwnerLowers ==
  \A w \in Workspaces : ownerProfile[w] = "governed" => EffProfile(w) = "governed"

\* Q3. A file of a governed workspace is written, by any route, only in a phase that permits writes there.
\* Two known gaps break it (docs/dhf-spec.md, gaps): a shell write that the text does not show
\* (Q3_HiddenShell), and a shell write from a session of another, ungoverned workspace (Q3_CrossShell).
GovernedFilesNeedPhase ==
  (last.allowed /\ last.kind = "repo" /\ last.targetProfile = "governed")
    => IF last.target = last.home THEN last.guardPhase = "development" ELSE last.targetPhase = "development"

\* Q4. Only the owner changes a record of the owner.
RecordsOnlyByOwner == ~tampered
=============================================================================
