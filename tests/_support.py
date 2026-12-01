"""Helpers shared by the tests. Standard library only."""
from __future__ import annotations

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
