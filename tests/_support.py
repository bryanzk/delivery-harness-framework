"""Helpers shared by the tests. Standard library only."""
from __future__ import annotations

import os
import select
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def run(cmd, cwd=None, env=None):
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def run_with_input(cmd, input_text, env=None, cwd=None):
    proc = subprocess.run(cmd, input=input_text, capture_output=True, text=True, check=False, env=env, cwd=cwd)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def run_at_terminal(command, cwd, env):
    """Run a command with a pseudo terminal as its input and its error stream, as the owner's terminal gives it."""
    import pty

    master, slave = pty.openpty()
    chunks = []
    try:
        process = subprocess.Popen(command, cwd=str(cwd), env=env, stdin=slave, stdout=subprocess.PIPE, stderr=slave)
        out, _ = process.communicate(timeout=60)
        # Read what the command wrote to the terminal while this side still holds it open.
        while select.select([master], [], [], 0.05)[0]:
            data = os.read(master, 4096)
            if not data:
                break
            chunks.append(data)
    except OSError:
        pass
    finally:
        os.close(slave)
        os.close(master)
    return process.returncode, out.decode("utf-8"), b"".join(chunks).decode("utf-8", "replace")


_INSTALL_DIGEST = []


def install_claude_code(args, env=None):
    """Run the installer of the Claude Code adapter. With --write, the digest of this checkout is given as the approved one."""
    args = [str(item) for item in args]
    if "--write" in args:
        if not _INSTALL_DIGEST:
            _INSTALL_DIGEST.append(load_script("install_claude_code_guard").local_digest())
        args += ["--digest", _INSTALL_DIGEST[0]]
    return run([sys.executable, str(SCRIPTS / "install_claude_code_guard.py"), *args], cwd=ROOT, env=env)


def clear_immutable(root):
    """Remove the user immutable flag from every file under `root`, as the owner does with `chflags -R nouchg`."""
    import stat

    flag = getattr(stat, "UF_IMMUTABLE", 0)
    if not flag or not hasattr(os, "chflags"):
        return
    for directory, _, names in os.walk(str(root)):
        for name in names:
            path = os.path.join(directory, name)
            try:
                flags = os.lstat(path).st_flags
                if flags & flag:
                    os.chflags(path, flags & ~flag)
            except OSError:
                pass


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def load_script(name: str):
    """Import a module from scripts/ by name."""
    sys.path.insert(0, str(SCRIPTS))
    try:
        return __import__(name)
    finally:
        sys.path.pop(0)
