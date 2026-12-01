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
