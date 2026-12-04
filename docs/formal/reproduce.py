"""Run the counterexamples of the models against the code, in a temporary home. Writes nothing in the repository."""
import json, os, subprocess, sys, tempfile, uuid, shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(REPO))
from dhf.core import bearing, state_records as sr, thread_notes as tn
sys.path.insert(0, str(REPO / "dhf/adapters/codex/hooks"))
import compaction_recorder as cr

tmp = Path(tempfile.mkdtemp(prefix="dhf-tla-")).resolve()
home = tmp / "home"; codex = home / ".codex"; state = codex / "task-state"
(codex / "runtime").mkdir(parents=True)
shutil.copy(REPO / "dhf/adapters/codex/runtime/tool-policy.json", codex / "runtime")
A, B = tmp / "A", tmp / "B"
for w in (A, B): (w / ".git").mkdir(parents=True)
env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(codex), "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp / "t")}
GUARD = REPO / "dhf/adapters/codex/hooks/harness_guard.py"
def guard(payload):
    out = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True, env=env)
    r = json.loads(out.stdout or "{}"); return r.get("reason", "ALLOWED").split(" (")[0]
def show(q, text): print(f"{q}: {text}")

sr.write_profile(state, str(A), "governed", "TEST", "1h")
w = lambda cwd, path: {"tool_name": "write", "tool_input": {"path": str(path), "content": "x"}, "cwd": str(cwd)}
show("control  governed, no phase, session in A writes A/f", guard(w(A, A / "f")))
show("Q3-cross governed A, session in B (light) writes A/f", guard(w(B, A / "f")))
show("Q3-shell governed, no phase, shell `echo x > f` in A", guard({"tool_name": "shell", "tool_input": {"command": "echo x > f"}, "cwd": str(A)}))
show("Q3-hidden governed, no phase, shell `python3 -c` writes A/f (text does not show it)",
     guard({"tool_name": "shell", "tool_input": {"command": "python3 -c \"open('f', 'w')\""}, "cwd": str(A)}))
show("Q3-cross-shell governed A, session in B (light), shell `echo x > A/f`",
     guard({"tool_name": "shell", "tool_input": {"command": f"echo x > {A / 'f'}"}, "cwd": str(B)}))
show("control  governed, shell `codex-task declare development`", guard({"tool_name": "shell", "tool_input": {"command": "codex-task declare development --reason X"}, "cwd": str(A)}))
show("Q4-shell session in B (light), shell writes the profile record of A",
     guard({"tool_name": "shell", "tool_input": {"command": f"rm {sr.profile_path(state, str(A))}"}, "cwd": str(B)}))

# Q1: the phase line of the session says development; the owner then declares review in a terminal.
# Since v0.6.0 the Guard does not read the session line, so both writes are blocked (SHI-708).
sid = str(uuid.uuid4()); d = codex / "sessions/2026/12/03"; d.mkdir(parents=True)
t = d / f"rollout-x-{sid}.jsonl"
ev = [{"type": "session_meta", "payload": {"id": sid, "cwd": str(A), "thread_source": "user"}},
      {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "task-mode: development\nwork"}]}},
      {"type": "event_msg", "payload": {"type": "user_message"}}, {"type": "event_msg", "payload": {}}]
t.write_text("".join(json.dumps(e) + "\n" for e in ev))
sr.write_declaration(state, str(A), "review", "TEST", "1h", None)
p = w(A, A / "f"); p.update(session_id=sid, transcript_path=str(t))
show("Q1 session line=development, terminal declare=review, write A/f", guard(p))
sr.revoke_declaration(state, str(A), "TEST")
show("Q1 session line=development, terminal revoked, write A/f", guard(p))

# Q2: expiry
st = sr.profile_status(state, str(A), now=datetime.now(timezone.utc) + timedelta(hours=2))
show("Q2 governed declared with ttl 1h, 2h later", f"{st['profile']} ({st['source']}; previous={st.get('expired_profile')})")
show("Q2 session-start lines 2h later", " | ".join(line.split(" [")[0] for line in bearing.profile_lines(st)))

# Q5: the audit line fails after the record is written
state2 = tmp / "state2"; (state2 / "audit.jsonl").mkdir(parents=True)
try:
    sr.write_declaration(state2, str(A), "development", "TEST", "1h", None); res = "returned"
except OSError as e: res = f"raised {type(e).__name__}"
show("Q5 declare with an audit file that cannot be written", f"{res}; phase now = {sr.declared_phase(state2, str(A))}")

# Q6/Q7: compaction ordinal
s = cr.empty_state(); ev = lambda e, **k: cr.apply_event(s, {"session_id": "s", "hook_event_name": e, **k}, 0.0)
ev("SessionStart", source="startup"); ev("PostCompact"); del s["sessions"]["s"]; ev("SessionStart", source="startup")
show("Q6 startup, compact, record forgotten, startup again", f"record={ {k: s['sessions']['s'][k] for k in ('ordinal','complete')} } real compactions=1")
s = cr.empty_state(); ev("SessionStart", source="startup"); ev("PostCompact")  # a second PostCompact is lost
show("Q7 startup, compact, compact (second hook run lost)", f"record={ {k: s['sessions']['s'][k] for k in ('ordinal','complete')} } real compactions=2")

# Q10: drop by number after another actor added an item
root = tmp / "notes"
for i in range(1, 9): tn.add_item(root, str(A), "blockers", f"item {i}")
seen = [x["value"] for x in tn.load_notes(root, str(A))["blockers"]]
tn.add_item(root, str(A), "blockers", "item 9")          # another session
tn.drop_item(root, str(A), "blockers", 1)                 # the first actor drops number 1
now = [x["value"] for x in tn.load_notes(root, str(A))["blockers"]]
show("Q10 actor saw number 1 =", f"{seen[0]!r}; still in the list: {seen[0] in now or 'no (pushed out by the cap)'}; removed instead: {sorted(set(seen[1:]) - set(now))}")
shutil.rmtree(tmp)
