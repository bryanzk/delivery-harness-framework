"""The two write guarantees of the governed profile (docs/dhf-spec.md, section 9).

File tools: a write or a delete is judged in the workspace of its target too.
The target's workspace is governed and has no phase that the owner declared
for it in a terminal: the call is blocked, whichever workspace the session
started in.

Shell: in a governed workspace whose phase does not permit writes, a command
whose text visibly writes a file is blocked. The rule reads text only.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from _support import ROOT, run_with_input, write

CODEX = ROOT / "dhf" / "adapters" / "codex"
CODEX_GUARD = CODEX / "hooks" / "harness_guard.py"
CLAUDE_CODE_GUARD = ROOT / "dhf" / "adapters" / "claude_code" / "dhf_guard.py"

sys.path.insert(0, str(ROOT / "dhf" / "core"))
try:
    import command_rule
    import state_records
finally:
    sys.path.pop(0)


def fixture_base():
    """A directory outside `/tmp`: the governed write set holds `/tmp`, so a fixture there is never outside it."""
    shared = os.path.realpath("/tmp")
    for candidate in (tempfile.gettempdir(), "/var/tmp"):
        real = os.path.realpath(candidate)
        if real != shared and not real.startswith(shared + os.sep) and os.access(real, os.W_OK):
            return real
    raise unittest.SkipTest("no temp directory outside /tmp on this machine")


# Text that visibly writes a file. Each one is blocked while the phase does not permit writes.
WRITING_COMMANDS = (
    "echo x > f",
    "echo x >> f",
    "echo x >| f",
    "echo x &> f",
    "echo x 1> f",
    "cat <> f",
    "cmd 2> err.log",
    "cat <<EOF > f\nbody\nEOF",
    "rm f",
    "rm -rf build",
    "/bin/rm f",
    "mv a b",
    "cp a b",
    "mkdir d",
    "rmdir d",
    "touch f",
    "truncate -s 0 f",
    "chmod +x f",
    "chown me f",
    "ln -s a b",
    "patch -p1 < fix.diff",
    "install -m 644 a b",
    "dd if=/dev/zero of=f bs=1 count=1",
    "tee f",
    "echo x | tee -a f",
    "sed -i '' s/a/b/ f",
    "sed -i.bak s/a/b/ f",
    "sed --in-place s/a/b/ f",
    "sed -Ei s/a/b/ f",
    "perl -pi -e 's/a/b/' f",
    "perl -i -pe 's/a/b/' f",
    "git add .",
    "git commit -m x",
    "git checkout -- f",
    "git checkout main",
    "git restore f",
    "git reset --hard",
    "git clean -fd",
    "git rm f",
    "git mv a b",
    "git apply fix.diff",
    "git am fix.patch",
    "git merge main",
    "git rebase main",
    "git cherry-pick abc",
    "git revert abc",
    "git stash",
    "git stash push",
    "git stash pop",
    "git stash apply",
    "git stash drop",
    "git stash clear",
    "git -C sub add x",
    "git -c user.name=x commit -m y",
    "FOO=1 rm f",
    "sudo rm f",
    "env rm f",
    "env FOO=1 rm f",
    "command rm f",
    "nohup rm f",
    "time rm f",
    "echo x > \"a b\"",
    "'rm' f",
    "\"rm\" f",
    "r\\m f",
    "ls; rm f",
    "ls && rm f",
    "false || rm f",
    "ls | xargs echo; touch f",
    "(rm f)",
    "{ rm f; }",
    "if true; then rm f; fi",
    "echo x > /tmp/scratch.log",
    "bash -c 'echo x > f'",
    "sh -lc \"rm f\"",
    "RM f",
    "echo ok\nrm f",
    "echo x >f",
    "echo x>f",
    "echo x >& out.log",
    # Wrapper commands with options, and options that take a value.
    "env -u UNUSED rm f",
    "env --unset UNUSED rm f",
    "env --unset=UNUSED rm f",
    "env -i rm f",
    "env -C sub rm f",
    "env -S 'rm f'",
    "env --split-string='touch f'",
    "/usr/bin/env -u X rm f",
    "sudo -u root rm f",
    "sudo -Eu root rm f",
    "sudo -uroot rm f",
    "sudo --user root rm f",
    "sudo -- rm f",
    "exec -a name rm f",
    "time -p rm f",
    "/usr/bin/time -f %e rm f",
    "/usr/bin/time -o t.log ls",
    "nice rm f",
    "nice -n 5 rm f",
    "timeout 5 rm f",
    "timeout -s KILL 5 rm f",
    "timeout --kill-after=1 5 rm f",
    "stdbuf -o0 rm f",
    "doas -u root rm f",
    # A conditional or arithmetic expression next to a write.
    "[[ -n x ]] && rm f",
    "(( 1 )) && rm f",
    "[[ a > b ]] > out.log",
    "if [[ a < b ]]; then touch f; fi",
    "[ b > a ]",
    "test b > a",
    "echo [[ a > b ]]",
    "case x in a) rm f;; esac",
    "'case'; touch marker",
    "case; touch marker",
    "case x; touch marker",
    "case x in\n a) echo no;;\n *) touch f;;\nesac",
    "case x in a) echo;; esac; rm f",
    "case x in a) echo ok\nesac\nrm f",
    "perl -0777pi -e 's/a/b/g' f",
    "perl -l0pi -e 1 f",
    "perl -0x1Fpi -e 1 f",
    "perl -pi.bak -e 1 f",
    "perl -gpi -e 's/a/b/g' f",
    "PATH+=:/usr/bin rm victim",
    "A+=1 touch f",
    "A[0]=1 rm f",
    "A[i]+=x B=2 mv a b",
    "perl -fpi -e 1 f",
    "perl -hpi -e 1 f",
    "perl -wTpi -e 1 f",
    "for ((i=0; i<3; i++)); do echo $i > out.log; done",
    "for x in a b; do echo $x > f; done",
    # Shell options around -c, and a stash push with no subcommand.
    "bash -c -- 'touch f'",
    "bash -c -l 'touch f'",
    "bash -e -c 'touch f'",
    "bash -o pipefail -c 'touch f'",
    "bash +O extglob -c 'touch f'",
    "sh -ec 'rm f'",
    "zsh --no-rcs -c 'rm f'",
    "git stash -m backup",
    "git stash --message backup",
    "git stash -q",
    "git stash -- f",
    "git stash branch x",
)

# Text that writes no file, or writes only where the rule does not look.
READING_COMMANDS = (
    "git status",
    "git diff",
    "git log --oneline -5",
    "git show HEAD",
    "git switch x",
    "git fetch",
    "git pull",
    "git stash list",
    "git stash show",
    "git branch -a",
    "rg foo 2>/dev/null",
    "rg foo > /dev/null 2>&1",
    "pytest 2>&1",
    "pytest | tee",
    "npm test",
    "python3 -m unittest",
    "echo \"a > b\"",
    "echo 'rm f'",
    "echo rm f",
    "sed -n 1,5p f",
    "sed -e s/i/x/ f",
    "perl -e 'print 1'",
    "perl -Mstrict -e 'print 1'",
    "cat <<EOF\na > b\nrm f\nEOF",
    "cat <<'EOF'\n> f\nEOF",
    "cat <<-EOF\n\ttouch f\n\tEOF",
    "grep x < input.txt",
    "cat <<< 'a > b'",
    "ls >&2",
    "ls 2>&-",
    "ls 1>&2",
    "echo x # > f",
    "dd if=f bs=1 count=1",
    "tee < f",
    "ls -la",
    "",
    "codex-task status",
    "dhf-task status",
    "codex-task note add blockers 'a > b'",
    "dhf-task note add blockers 'waiting'",
    "python3 -c 'open(\"f\", \"w\")'",
    "make",
    # In `[[ ]]` and `(( ))`, `>` and `<` compare.
    "[[ b > a ]]",
    "(( 3 > 2 ))",
    "[[ b > a ]] && echo yes",
    "! [[ a > b ]]",
    "if [[ $x > 3 ]]; then echo y; fi",
    "while (( i < 3 )); do echo $i; done",
    "echo $(( 3 > 2 ))",
    "[[ \"a ]] > b\" == x ]]",
    "[[ a > b ]]; ls",
    "command -v rm",
    "command -V rm",
    "env -u UNUSED ls",
    "sudo -u root ls",
    "timeout 5 ls",
    "nice -n 5 ls",
    "case x in\n rm) printf yes;;\n *) printf no;;\nesac",
    "case $1 in rm|mv) echo name;; (touch) echo t;; esac",
    "perl -0777 -ne 'print' f",
    "if true; then case x in rm) echo;; esac; fi",
    "perl -l -ne 'print' f",
    "perl -le'if (1) { print 1 }'",
    "perl -Ci -ne 'print' f",
    "perl -Mstrict=vars,i -ne 'print' f",
    "perl -V:osname",
    "A+=1 echo x",
    "A[0]=1 ls",
    "+=1 echo x",
    "perl -aFpi -e 1 f",
    "perl -CSDpi -e 1 f",
    "perl -0e'if (1) { print 1 }'",
    "perl -l012e'if (1) { print 1 }'",
    "for ((i=3; i>0; i--)); do printf '%s\\n' \"$i\"; done",
    "if [[ b > a\n]]; then printf yes; fi",
    "[[\n b > a\n]]",
    "bash -c -- 'git status'",
    "bash -o pipefail -c 'ls | wc -l'",
    "bash script.sh",
    "bash -l",
    "git stash list -n 3",
    "git stash show -p",
)

# Argv lists: each element is a word as written; no shell reads them.
WRITING_ARGV = (
    ["rm", "f"],
    ["git", "commit", "-m", "x"],
    ["bash", "-lc", "echo x > f"],
    ["sed", "-i", "s/a/b/", "f"],
    ["env", "-u", "X", "rm", "f"],
    ["timeout", "5", "rm", "f"],
)
READING_ARGV = (
    ["echo", ">"],
    ["echo", "rm", "f"],
    ["git", "status"],
    ["bash", "-lc", "git status"],
    ["command", "-v", "rm"],
    [],
)


class CommandRuleTextTest(unittest.TestCase):
    """The table of the shell rule, on the core module directly."""

    def test_commands_that_write(self):
        for command in WRITING_COMMANDS:
            self.assertTrue(command_rule.command_writes_files(command), repr(command))
        for command in WRITING_ARGV:
            self.assertTrue(command_rule.command_writes_files(command), repr(command))

    def test_commands_that_do_not_write(self):
        for command in READING_COMMANDS:
            self.assertFalse(command_rule.command_writes_files(command), repr(command))
        for command in READING_ARGV:
            self.assertFalse(command_rule.command_writes_files(command), repr(command))

    def test_text_that_cannot_be_read_does_not_raise(self):
        for command in ("echo 'unterminated > f", "cat <<EOF > f", "echo $(rm f", "`", "\\", None, 5, ["rm", 5]):
            command_rule.command_writes_files(command)


class _Hosts:
    """One fixture with both hosts: the same owner records are written to each host's state directory."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=fixture_base())
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.codex_home = self.home / ".codex"
        (self.codex_home / "runtime").mkdir(parents=True)
        write(self.codex_home / "runtime" / "tool-policy.json", (CODEX / "runtime" / "tool-policy.json").read_text(encoding="utf-8"))
        (self.home / ".claude").mkdir()
        self.states = {"codex": self.codex_home / "task-state", "claude": self.home / ".claude" / "dhf" / "task-state"}
        self.tmpdir = self.root / "tmpdir"
        self.tmpdir.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if key not in {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_REMOTE", "CODEX_HARNESS_PHASE", "CLAUDE_PROJECT_DIR"}}
        self.env.update({"HOME": str(self.home), "CODEX_HOME": str(self.codex_home), "TMPDIR": str(self.tmpdir),
                         "PYTHONDONTWRITEBYTECODE": "1"})

    def repo(self, name):
        path = self.root / name
        path.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        return path

    def profile(self, workspace, name="governed"):
        for state in self.states.values():
            record, reason = state_records.write_profile(state, str(workspace), name, "TEST", "10m")
            self.assertIsNotNone(record, reason)

    def declare(self, workspace, phase):
        for state in self.states.values():
            record, reason = state_records.write_declaration(state, str(workspace), phase, "TEST", "10m", None)
            self.assertIsNotNone(record, reason)

    def _run(self, script, payload, env=None):
        code, out, err = run_with_input([sys.executable, str(script)], json.dumps(payload), env=env or self.env)
        self.assertEqual(code, 0, err)
        return out

    def codex(self, session, tool, tool_input, **extra):
        out = self._run(CODEX_GUARD, {"tool_name": tool, "tool_input": tool_input, "cwd": str(session), **extra})
        result = json.loads(out)
        return result.get("reason", "")

    def claude(self, session, tool, tool_input):
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(session))
        out = self._run(CLAUDE_CODE_GUARD, {"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(session),
                                            "tool_name": tool, "tool_input": tool_input}, env)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""

    @staticmethod
    def code(reason):
        return reason[len("[harness] "):].split(" ", 1)[0] if reason.startswith("[harness] ") else ""

    def write_both(self, session, target):
        """The verdict of one file-tool write on each host, as (code, full reason) pairs."""
        on_codex = self.codex(session, "write", {"path": str(target), "content": "x"})
        on_claude = self.claude(session, "Write", {"file_path": str(target), "content": "x"})
        self.assertEqual(self.code(on_codex), self.code(on_claude), f"the two adapters differ for a write of {target}")
        return self.code(on_codex), on_codex, on_claude

    def shell_both(self, session, command):
        on_codex = self.codex(session, "shell", {"command": command})
        on_claude = self.claude(session, "Bash", {"command": command} if isinstance(command, str) else {"command": command})
        return self.code(on_codex), self.code(on_claude), on_codex, on_claude


class CrossWorkspaceFileToolTest(_Hosts, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.a = self.repo("A")
        self.b = self.repo("B")
        self.profile(self.a)

    def widen_boundary(self, root):
        write(self.codex_home / "runtime" / "harness-scope.json", json.dumps({"extra_write_roots": [str(root)]}))
        write(self.home / ".claude" / "dhf" / "runtime" / "harness-scope.json",
              json.dumps({"schema_version": 1, "protected_roots": [], "extra_write_roots": [str(root)]}))

    def assert_blocked_in_a(self, session, target):
        code, on_codex, on_claude = self.write_both(session, target)
        self.assertEqual(code, "governed_write_without_phase", target)
        for reason in (on_codex, on_claude):
            self.assertIn(str(self.a), reason, "the block must name the governed workspace of the target")
            self.assertIn("declare development", reason, "the block must say how the owner declares a phase")

    def test_light_standard_and_writable_governed_sessions_cannot_write_a(self):
        os.symlink(self.a / "f", self.b / "leaf-link")
        os.symlink(self.a, self.b / "dir-link")
        for state in ("light", "standard", "governed"):
            if state != "light":
                self.profile(self.b, state)
            if state == "governed":
                self.declare(self.b, "development")
                self.assertEqual(self.write_both(self.b, self.b / "own.txt")[0], "", "B writes its own files")
                # The boundary of B comes first: A is outside it.
                self.assertEqual(self.write_both(self.b, self.a / "f")[0], "governed_write_outside_workspace")
                # The owner widens the boundary of B to A: the phase of A still decides.
                self.widen_boundary(self.a)
            self.assert_blocked_in_a(self.b, self.a / "f")
            self.assert_blocked_in_a(self.b, self.b / "leaf-link")
            self.assert_blocked_in_a(self.b, self.b / "dir-link" / "f")
            self.assert_blocked_in_a(self.b, self.a / "new" / "deep" / "f")
            # Codex has a delete tool: a delete through a directory link removes A/f, a delete of the leaf link removes B's entry.
            delete_through = self.codex(self.b, "delete_file", {"path": str(self.b / "dir-link" / "f")})
            self.assertEqual(self.code(delete_through), "governed_write_without_phase", state)
            self.assertIn(str(self.a), delete_through)
            self.assertEqual(self.codex(self.b, "delete_file", {"path": str(self.b / "leaf-link")}), "", state)

    def test_one_target_in_a_blocks_the_whole_patch(self):
        patch = f"*** Begin Patch\n*** Add File: {self.b / 'x'}\n+x\n*** Add File: {self.a / 'f'}\n+x\n*** End Patch\n"
        reason = self.codex(self.b, "apply_patch", {"patch": patch})
        self.assertEqual(self.code(reason), "governed_write_without_phase")
        self.assertIn(str(self.a), reason)
        move = f"*** Begin Patch\n*** Update File: {self.a / 'f'}\n*** Move to: {self.b / 'f'}\n@@\n-x\n+x\n*** End Patch\n"
        self.assertEqual(self.code(self.codex(self.b, "apply_patch", {"patch": move})), "governed_write_without_phase",
                         "a move out of A deletes a file of A")

    def test_a_non_git_workspace_is_found_by_its_record(self):
        plain = self.root / "plain"
        (plain / "sub").mkdir(parents=True)
        self.profile(plain)
        code, on_codex, _ = self.write_both(self.b, plain / "sub" / "f")
        self.assertEqual(code, "governed_write_without_phase")
        self.assertIn(str(plain), on_codex)

    def test_the_phase_of_the_session_is_not_a_phase_of_a(self):
        # B is governed with its own development phase, and its boundary holds A: the phase of B does not authorize A.
        self.profile(self.b)
        self.declare(self.b, "development")
        self.widen_boundary(self.a)
        self.assertEqual(self.write_both(self.b, self.a / "f")[0], "governed_write_without_phase")
        # A Codex session line that says development is no phase: neither of B nor of A (SHI-708).
        for state in self.states.values():
            state_records.revoke_declaration(state, str(self.b), "TEST")
        session_id = str(uuid.uuid4())
        transcript = self.codex_home / "sessions" / "2026" / "12" / "03" / f"rollout-x-{session_id}.jsonl"
        transcript.parent.mkdir(parents=True)
        events = [{"type": "session_meta", "payload": {"id": session_id, "cwd": str(self.b), "thread_source": "user"}},
                  {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                        "content": [{"type": "input_text", "text": "task-mode: development\nwork"}]}},
                  {"type": "event_msg", "payload": {"type": "user_message"}}, {"type": "event_msg", "payload": {}}]
        transcript.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
        marked = {"session_id": session_id, "transcript_path": str(transcript)}
        for target in (self.b / "f", self.a / "f"):
            reason = self.codex(self.b, "write", {"path": str(target), "content": "x"}, **marked)
            self.assertEqual(self.code(reason), "governed_write_without_phase", target)
        # The owner's word in a terminal decides: declare, then revoke.
        self.declare(self.b, "development")
        self.assertEqual(self.codex(self.b, "write", {"path": str(self.b / "f"), "content": "x"}, **marked), "")
        self.declare(self.b, "review")
        self.assertEqual(self.code(self.codex(self.b, "write", {"path": str(self.b / "f"), "content": "x"}, **marked)),
                         "governed_phase_forbids_write")
        for state in self.states.values():
            state_records.revoke_declaration(state, str(self.b), "TEST")
        self.assertEqual(self.code(self.codex(self.b, "write", {"path": str(self.b / "f"), "content": "x"}, **marked)),
                         "governed_write_without_phase")

    def test_a_phase_that_the_owner_declares_in_a_opens_a(self):
        self.declare(self.a, "review")
        code, on_codex, _ = self.write_both(self.b, self.a / "f")
        self.assertEqual(code, "governed_phase_forbids_write")
        self.assertIn(str(self.a), on_codex)
        self.declare(self.a, "development")
        self.assertEqual(self.write_both(self.b, self.a / "f")[0], "")
        # B is governed in a phase that permits writes: its own boundary still comes first.
        self.profile(self.b)
        self.declare(self.b, "development")
        self.assertEqual(self.write_both(self.b, self.a / "f")[0], "governed_write_outside_workspace")

    def test_a_worktree_is_a_workspace_of_its_own(self):
        write(self.a / "README.md", "x")
        subprocess.run(["git", "-C", str(self.a), "-c", "user.name=t", "-c", "user.email=t@t", "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.a), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], check=True)
        tree = self.root / "A-tree"
        subprocess.run(["git", "-C", str(self.a), "worktree", "add", "-q", str(tree)], check=True)
        self.assertEqual(self.write_both(tree, tree / "README.md")[0], "", "the worktree does not inherit the governed profile of A")
        self.assert_blocked_in_a(tree, self.a / "README.md")

    def test_reads_and_the_own_workspace_are_unchanged(self):
        self.assertEqual(self.codex(self.b, "read_file", {"path": str(self.a / "f")}), "")
        self.assertEqual(self.claude(self.b, "Read", {"file_path": str(self.a / "f")}), "")
        self.assertEqual(self.write_both(self.b, self.b / "f")[0], "")
        self.assertEqual(self.write_both(self.a, self.a / "f")[0], "governed_write_without_phase")

    def test_without_the_rule_module_a_write_fails_closed(self):
        """The target check lives in the governed rule module; when it cannot be loaded, a write is blocked."""
        import shutil
        lone = self.root / "lone"
        for host, names in (("codex", ("harness_guard.py", "task_state.py", "state_records.py")),
                            ("claude", ("dhf_guard.py", "dhf_state_records.py"))):
            (lone / host).mkdir(parents=True)
            for name in names:
                shutil.copy(Path(CODEX_GUARD).parent / name if host == "codex" else Path(CLAUDE_CODE_GUARD).parent / name, lone / host / name)
        payload = {"tool_name": "write", "tool_input": {"path": str(self.b / "f"), "content": "x"}, "cwd": str(self.b)}
        reason = json.loads(self._run(lone / "codex" / "harness_guard.py", payload)).get("reason", "")
        self.assertEqual(self.code(reason), "governed_command_rule_unavailable")
        out = self._run(lone / "claude" / "dhf_guard.py",
                        {"hook_event_name": "PreToolUse", "session_id": "s-1", "cwd": str(self.b), "tool_name": "Write",
                         "tool_input": {"file_path": str(self.b / "f"), "content": "x"}}, dict(self.env, CLAUDE_PROJECT_DIR=str(self.b)))
        self.assertEqual(self.code(json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]), "governed_command_rule_unavailable")
        read = {"tool_name": "read_file", "tool_input": {"path": str(self.b / "f")}, "cwd": str(self.b)}
        self.assertEqual(json.loads(self._run(lone / "codex" / "harness_guard.py", read) or "{}"), {}, "a read loads no rule")

    def test_expired_record_of_a_is_light(self):
        for state in self.states.values():
            path = state_records.profile_path(state, str(self.a))
            record = json.loads(path.read_text(encoding="utf-8"))
            record["expires_at"] = "2020-01-01T00:00:00+00:00"
            path.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.write_both(self.b, self.a / "f")[0], "")
        for state in self.states.values():
            state_records.profile_path(state, str(self.a)).write_text("{ damaged", encoding="utf-8")
        self.assertEqual(self.write_both(self.b, self.a / "f")[0], "governed_write_without_phase",
                         "a damaged record of A counts as governed")


class GovernedShellWriteTest(_Hosts, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.a = self.repo("A")

    def test_without_a_phase_visible_writes_are_blocked_on_both_hosts(self):
        self.profile(self.a)
        for command in WRITING_COMMANDS + WRITING_ARGV:
            on_codex, on_claude, codex_reason, claude_reason = self.shell_both(self.a, command)
            self.assertEqual((on_codex, on_claude), ("governed_command_write_without_phase",) * 2, repr(command))
            self.assertIn("codex-task declare development", codex_reason)
            self.assertIn("dhf-task declare development", claude_reason)
        for command in READING_COMMANDS + READING_ARGV:
            if command in ("codex-task status", "dhf-task status"):
                continue  # the other host's command; each host's own one is checked below
            on_codex, on_claude, _, _ = self.shell_both(self.a, command)
            self.assertEqual((on_codex, on_claude), ("", ""), repr(command))
        self.assertEqual(self.code(self.codex(self.a, "shell", {"command": "codex-task status"})), "")
        self.assertEqual(self.code(self.claude(self.a, "Bash", {"command": "dhf-task status"})), "")

    def test_a_phase_that_forbids_writes(self):
        self.profile(self.a)
        self.declare(self.a, "review")
        on_codex, on_claude, codex_reason, _ = self.shell_both(self.a, "echo x > f")
        self.assertEqual((on_codex, on_claude), ("governed_command_phase_forbids_write",) * 2)
        self.assertIn("codex-task declare development", codex_reason)
        self.assertEqual(self.shell_both(self.a, "pytest 2>&1")[:2], ("", ""), "review runs tests")

    def test_a_phase_that_permits_writes_and_other_profiles_run_no_new_rule(self):
        for profile in ("light", "standard"):
            if profile != "light":
                self.profile(self.a, profile)
            for command in WRITING_COMMANDS:
                self.assertEqual(self.shell_both(self.a, command)[:2], ("", ""), f"{profile}: {command!r}")
        self.profile(self.a)
        self.declare(self.a, "development")
        for command in WRITING_COMMANDS:
            self.assertEqual(self.shell_both(self.a, command)[:2], ("", ""), f"development: {command!r}")
        # The fixed protections stay.
        self.assertEqual(self.shell_both(self.a, "echo x >> ~/.zshrc")[:2], ("governed_command_names_protected_path",) * 2)

    def test_ship_follows_the_phase_rule_of_each_host(self):
        # The phase rules are not changed: Codex writes in ship, Claude Code only in development.
        self.profile(self.a)
        policy = json.loads((self.codex_home / "runtime" / "tool-policy.json").read_text(encoding="utf-8"))
        self.assertTrue(policy["phases"]["ship"]["allow_repo_write"])
        self.assertFalse(state_records.phase_permits_write("ship"))


class GovernedTargetPerformanceTest(_Hosts, unittest.TestCase):
    def test_a_patch_of_fifty_targets_with_records_present(self):
        a = self.repo("A")
        b = self.repo("B")
        self.profile(a)
        self.profile(b, "standard")
        patch = "*** Begin Patch\n" + "".join(f"*** Add File: {b / 'dir' / f'f{index}.txt'}\n+x\n" for index in range(50)) + "*** End Patch\n"
        payload = {"tool_name": "apply_patch", "tool_input": {"patch": patch}, "cwd": str(b)}
        light = {"tool_name": "write", "tool_input": {"path": str(b / "one.txt"), "content": "x"}, "cwd": str(b)}
        timings = {"fifty": [], "one": []}
        for _ in range(15):
            for name, item in (("fifty", payload), ("one", light)):
                started = time.perf_counter()
                self.assertEqual(json.loads(self._run(CODEX_GUARD, item)), {})
                timings[name].append(time.perf_counter() - started)
        fifty, one = statistics.median(timings["fifty"]), statistics.median(timings["one"])
        # The targets share one directory: the workspace is found once. Fifty targets cost little more than one.
        self.assertLess(fifty, one * 1.5 + 0.02, f"fifty targets: {fifty:.4f}s, one target: {one:.4f}s")


if __name__ == "__main__":
    unittest.main()
