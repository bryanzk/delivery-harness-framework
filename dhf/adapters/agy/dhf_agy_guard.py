#!/usr/bin/env python3
"""DHF Guard for agy (Antigravity CLI): the inner part of the PreToolUse hook.

agy runs `dhf_agy_launcher.py`, and the launcher runs this file in a child
process with the hook payload on stdin. Installed with the launcher under
~/.gemini/dhf/ by scripts/install_agy_guard.py. Python 3.9 standard library only.

This file always prints one JSON object and exits 0: `{}` lets the call go to
agy's own permission flow, `{"decision": "deny", "reason": ...}` blocks it. agy
1.5.25 lets a call through when a hook fails (exit 1 or 2, output that is not
JSON, a timeout), so the launcher checks this output and applies the fault rule
when it is missing or wrong.
"""
from __future__ import annotations

import json
import os
import sys
import time


# Guard fault rule (docs/dhf-spec.md, section 8, Restrict): when the Guard itself
# fails, write calls are blocked and every other call is let through. This block
# must stay at the top and stay trivial: it is what still runs when anything
# below it raises, including at import time. When this process cannot start or
# does not answer, the launcher applies the same rule.
_MUTATION_TOOL_NAMES = ("write_file", "edit_file")
_FAULT = {"payload": None}
_HINTS: dict = {}  # reason code -> what the owner can do; filled by the adapter part below


def deny(reason_code: str) -> dict[str, object]:
    hint = _HINTS.get(reason_code)
    return {"decision": "deny", "reason": f"[harness] {reason_code}" + (f" ({hint})" if hint else "")}


def _call_name(payload: object) -> object:
    call = payload.get("toolCall") if isinstance(payload, dict) else None
    return call.get("name") if isinstance(call, dict) else None


def fault_result(payload: object) -> dict[str, object]:
    name = _call_name(payload)
    return deny("guard_fault") if isinstance(name, str) and name in _MUTATION_TOOL_NAMES else {}


def _emit(result: dict[str, object]) -> None:
    # Always one object: the launcher treats anything else as a fault.
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    sys.stdout.flush()


def _fault_exit(exc_type, exc, trace) -> None:
    try:
        import traceback

        traceback.print_exception(exc_type, exc, trace)
    except Exception:
        pass
    payload = _FAULT["payload"]
    try:
        if payload is None:
            payload = json.load(sys.stdin)
        result = fault_result(payload)
    except Exception:
        payload, result = {}, {}
    try:
        _emit(result)
        sys.stderr.flush()
    except Exception:
        pass
    try:
        record_invocation(payload if isinstance(payload, dict) else {}, result, fault=True)
    except Exception:
        pass
    # Exit 0 so the launcher reads the decision instead of treating the crash as a hook failure.
    os._exit(0)


if __name__ == "__main__":
    sys.excepthook = _fault_exit


# --- BEGIN DHF GUARD CORE (generated from dhf/core/guard_core.py by scripts/build_guard_bundle.py; do not edit here) ---
SHELL_STARTUP_FILES = {
    ".zshrc", ".zshenv", ".zprofile", ".zlogin", ".bashrc", ".bash_profile", ".bash_login", ".profile"
}
SYSTEM_SHELL_STARTUP_FILES = {"zshrc", "zshenv", "zprofile", "zlogin", "bashrc", "bash.bashrc", "profile"}
RECEIPT_SCHEMA_VERSION = 1
RECEIPT_TEXT_LIMIT = 200
RECEIPT_KEY_LIMIT = 16
RECEIPT_DIRECTORY_MODE = 0o700
RECEIPT_FILE_MODE = 0o600
_HOME_INPUT = os.path.expanduser("~")
_HOME = os.path.realpath(_HOME_INPUT)
_ETC = os.path.realpath("/etc")
_PERSISTENCE_ROOTS = (
    os.path.join(_HOME, "Library", "LaunchAgents"),
    "/Library/LaunchAgents",
    "/Library/LaunchDaemons",
    "/System/Library/LaunchAgents",
    "/System/Library/LaunchDaemons",
)
# Host profile, filled once by the adapter. Credentials under the user's home
# and OS persistence locations are protected for every host and need no entry.
_PROFILE = {
    "path_variables": (),  # ((NAME, value), ...): "$NAME" or "${NAME}" at the start of a raw path
    "root_aliases": (),  # ((root as the host spells it, real root), ...)
    "credential_files": (),  # exact files that hold the host's own credentials
    "control_files": (),  # exact files of the harness control plane
    "control_roots": (),  # directories of the harness control plane
    "control_trees": (),  # large directories of the control plane: protected by path only, see _protected_trees()
    "command_rule_file": "",  # the command-rule module next to the adapter (governed shell check)
    "owner_commands": (),  # ((command name, (subcommands that change a record of the owner, ...)), ...)
}
_RESOLVED: dict = {}  # per process: the registry, and per class what its names resolve to; see _resolved_class()


def _resolved_too(paths) -> tuple[str, ...]:
    """Each path and, where it differs, what it resolves to.

    A protected file or directory may be a symlink into another location. A
    write is compared against the resolved target, so the destination has to be
    protected under its own name as well.
    """
    result: list[str] = []
    for path in paths:
        for candidate in (path, os.path.realpath(path)):
            if candidate not in result:
                result.append(candidate)
    return tuple(result)


def _bytecode_roots(roots) -> tuple[str, ...]:
    """Where this interpreter keeps the compiled form of the files in `roots`.

    Python runs a cached compiled file in place of an imported source file and
    checks only the source's size and time. Without a cache prefix the cache is
    a __pycache__ directory inside the root. With one (the macOS system Python
    sets it) the cache is a second tree outside the root, so that tree is a
    control root too: a hook that imports a module would otherwise run code
    from a place nothing protects.
    """
    import sys

    prefix = getattr(sys, "pycache_prefix", None)
    if not prefix:
        return ()
    return tuple(os.path.join(prefix, os.path.splitdrive(root)[1].lstrip(os.sep)) for root in roots)


def _load_source(name: str, path: str):
    """Run a companion file from its source, never from a bytecode cache."""
    import types

    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType(name)
    module.__file__ = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def configure(*, path_variables=(), root_aliases=(), credential_files=(), control_files=(), control_roots=(), control_trees=(), command_rule_file="", owner_commands=()) -> None:
    control_roots = _resolved_too(control_roots)
    _PROFILE["control_trees"] = _resolved_too(control_trees)
    _PROFILE["path_variables"] = tuple(path_variables)
    _PROFILE["root_aliases"] = tuple(root_aliases)
    _PROFILE["credential_files"] = _resolved_too(credential_files)
    _PROFILE["control_files"] = _resolved_too(control_files)
    _PROFILE["control_roots"] = control_roots + tuple(root for root in _bytecode_roots(control_roots) if root not in control_roots)
    _PROFILE["command_rule_file"] = command_rule_file
    _PROFILE["owner_commands"] = tuple((name, tuple(subcommands)) for name, subcommands in owner_commands)
    _RESOLVED.clear()


def _written_path(raw: object, base: str | None = None) -> str | None:
    """The absolute path that `raw` names, with "." and ".." still in it."""
    if not isinstance(raw, str) or raw == "" or "\x00" in raw:
        return None
    text = raw
    replacements = tuple(
        (prefix, value)
        for name, value in _PROFILE["path_variables"] + (("HOME", _HOME),)
        for prefix in ("$" + name, "${" + name + "}")
    )
    for prefix, replacement in replacements:
        if text == prefix or text.startswith(prefix + "/"):
            text = replacement + text[len(prefix) :]
            break
    try:
        path = os.path.expanduser(text)
        if not os.path.isabs(path):
            if base is None:
                return None
            path = os.path.join(base, path)
        return path
    except (OSError, RuntimeError, ValueError):
        return None


def _lexical_path(raw: object, base: str | None = None) -> str | None:
    path = _written_path(raw, base)
    if path is None:
        return None
    try:
        path = os.path.normpath(path)
        for source, target in _PROFILE["root_aliases"] + ((_HOME_INPUT, _HOME),):
            if _same_path(path, source) or _within(path, source):
                path = os.path.join(target, os.path.relpath(path, source))
                break
        return path
    except (OSError, RuntimeError, ValueError):
        return None


def _same_path(left: str, right: str) -> bool:
    return left.casefold() == right.casefold()

def _within(path: str, root: str) -> bool:
    path_key = path.casefold()
    root_key = root.casefold()
    try:
        return os.path.commonpath((path_key, root_key)) == root_key
    except ValueError:
        return False

def _hardlink_key(path: str) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
        if info.st_nlink < 2 or os.path.isdir(path):
            return None
        return info.st_dev, info.st_ino
    except OSError:
        return None

def _hardlink_matches(
    path: str,
    *,
    exact: tuple[str, ...] = (),
    roots: tuple[str, ...] = (),
    predicate=None,
) -> bool:
    key = _hardlink_key(path)
    if key is None:
        return False
    for candidate in exact:
        if _hardlink_key(candidate) == key:
            return True
    for root in roots:
        try:
            for directory, _, files in os.walk(root):
                for name in files:
                    candidate = os.path.join(directory, name)
                    if (predicate is None or predicate(candidate)) and _hardlink_key(candidate) == key:
                        return True
        except OSError:
            continue
    return False

def _target_identity(raw: object, base: str | None) -> tuple[str, str, str] | None:
    lexical = _lexical_path(raw, base)
    if lexical is None:
        return None
    # The system follows a symlink before it applies "..": `link/../name` is
    # under the parent of what `link` points to. The entry and the referent
    # therefore come from the path as written, not from the folded one.
    written = _written_path(raw, base) or lexical
    parent, leaf = os.path.split(written)
    if leaf in {"", ".", ".."}:
        entry = os.path.realpath(written)
    else:
        entry = os.path.join(os.path.realpath(parent), leaf)
    return lexical, entry, os.path.realpath(written)


def _private_key_name(name: str) -> bool:
    folded = name.casefold()
    return folded.startswith("id_") and os.path.splitext(folded)[1] != ".pub"


def _protected_classes() -> dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]]:
    """The registry of protected objects, by class: (files, roots, key directories).

    A file is protected under its exact name, a root with everything inside it,
    and a key directory for the private keys directly in it. Every protection
    check reads this registry, so an object added here gets every check. Do not
    protect an object anywhere else. The one other kind of object is a tree:
    see _protected_trees().
    """
    registry = _RESOLVED.get("registry")
    if registry is not None:
        return registry
    registry = _RESOLVED["registry"] = {
        "credential": (
            _PROFILE["credential_files"] + (os.path.join(_HOME, ".aws", "credentials"), os.path.join(_HOME, ".netrc")),
            (),
            (os.path.join(_HOME, ".ssh"),),
        ),
        "control_plane": (_PROFILE["control_files"], _PROFILE["control_roots"], ()),
        "persistence": (
            tuple(os.path.join(_HOME, name) for name in sorted(SHELL_STARTUP_FILES))
            + tuple(os.path.join(_ETC, name) for name in sorted(SYSTEM_SHELL_STARTUP_FILES)),
            _PERSISTENCE_ROOTS,
            (),
        ),
    }
    return registry


def _protected_trees(kind: str) -> tuple[str, ...]:
    """Directories of one class that are protected by path only.

    A root is searched for symlinks and hard links on every decision, and that
    costs time in proportion to the number of files in it. A tree is for a
    directory that the host fills without limit, such as its session records.
    A path inside a tree is protected under its name and under the resolved
    name of the tree. A symlink inside a tree that leads out of it, and a hard
    link to a file of the tree from outside, are not found. Only decide() reads
    the trees: the governed command rule does not, so a command that reads a
    session record stays allowed.
    """
    return _PROFILE["control_trees"] if kind == "control_plane" else ()


def _in_tree(kind: str, path: str) -> bool:
    return any(_within(path, tree) for tree in _protected_trees(kind))


def _names_match(path: str, files, roots, key_dirs) -> bool:
    if any(_same_path(path, target) for target in files) or any(_within(path, root) for root in roots):
        return True
    parent, name = os.path.split(path)
    return _private_key_name(name) and any(_same_path(parent, directory) for directory in key_dirs)


def _symlinks_under(directory: str, *, deep: bool):
    """Paths of the symlinks in a directory; with `deep`, also in its subdirectories."""
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    yield entry.path
                elif deep and entry.is_dir(follow_symlinks=False):
                    yield from _symlinks_under(entry.path, deep=True)
    except OSError:
        return


def _resolved_class(kind: str):
    """What the names of one class resolve to, in the shape of a registry entry.

    A protected name can be a symlink, and so can a directory above it or a
    file inside a protected root. The destination is the same object under a
    second name, so it is protected too, whether or not it exists yet. Resolved
    once per process: a hook process makes one decision.
    """
    found = _RESOLVED.get(kind)
    if found is None:
        files, roots, key_dirs = _protected_classes()[kind]
        # Many files share a directory: resolve each directory once, and a
        # file by itself only when its last component is a symlink.
        parents: dict[str, str] = {}
        real_files = []
        for path in files:
            parent, leaf = os.path.split(path)
            if parent not in parents:
                parents[parent] = os.path.realpath(parent)
            real_files.append(os.path.realpath(path) if os.path.islink(path) else os.path.join(parents[parent], leaf))
        real_roots = [os.path.realpath(path) for path in roots]
        # The sealed system volume cannot gain or change a symlink, and listing
        # its launch directories costs more than the rest of this function.
        links = [link for root in roots if not _within(root, "/System") for link in _symlinks_under(root, deep=True)]
        links += [
            link
            for directory in key_dirs
            for link in _symlinks_under(directory, deep=False)
            if _private_key_name(os.path.basename(link))
        ]
        # A destination that is a directory is a protected root under a second
        # name, so the symlinks inside it count too. `seen` stops a cycle.
        seen = set(real_roots)
        while links:
            target = os.path.realpath(links.pop())
            if not os.path.isdir(target):
                real_files.append(target)
            elif target not in seen:
                seen.add(target)
                real_roots.append(target)
                if not _within(target, "/System"):
                    links.extend(_symlinks_under(target, deep=True))
        found = _RESOLVED[kind] = (tuple(real_files), tuple(real_roots), tuple(os.path.realpath(path) for path in key_dirs))
    return found


def _protected_locations(kind: str) -> tuple[str, ...]:
    """Every location of one class, as named and as resolved.

    For an adapter rule that asks whether a directory contains a protected object.
    """
    named = _protected_classes()[kind]
    resolved = _resolved_class(kind)
    return tuple(dict.fromkeys(path for group in named + resolved for path in group))


def _is_protected(kind: str, path: str, *, resolved: bool = False, inode: bool = False) -> bool:
    """True when `path` is an object of the class `kind`.

    Always by its name. With `resolved`, also as the destination of a protected
    name that is a symlink; with `inode`, also as a hard link to a protected file.
    """
    files, roots, key_dirs = _protected_classes()[kind]
    if _names_match(path, files, roots, key_dirs):
        return True
    if resolved and _names_match(path, *_resolved_class(kind)):
        return True
    if not inode:
        return False
    if resolved:
        # A hard link can lead to a file that is protected only under a resolved
        # name, for example a file in a directory that a protected link leads to.
        real_files, real_roots, real_key_dirs = _resolved_class(kind)
        files = tuple(dict.fromkeys(files + real_files))
        roots = tuple(dict.fromkeys(roots + real_roots))
        key_dirs = tuple(dict.fromkeys(key_dirs + real_key_dirs))
    return _hardlink_matches(
        path,
        exact=files,
        roots=roots + key_dirs,
        predicate=lambda candidate: _private_key_name(os.path.basename(candidate))
        or not any(_within(candidate, directory) for directory in key_dirs),
    )


def _is_credential_target(path: str, *, check_inode: bool = False) -> bool:
    return _is_protected("credential", path, resolved=check_inode, inode=check_inode)


def _is_control_plane_target(path: str, *, check_inode: bool = False) -> bool:
    return _is_protected("control_plane", path, resolved=check_inode, inode=check_inode)


def _is_persistence_target(path: str, *, check_inode: bool = False) -> bool:
    return _is_protected("persistence", path, resolved=check_inode, inode=check_inode)


def decide(touches, governance=None, workspaces=None) -> tuple[str, str]:
    """Return (reason code, workspace) that block these touches, or ("", "") to let them through.

    A touch is (kind, (lexical, entry, referent)) with kind "read", "write",
    "delete" or "search" and the three identities produced by _target_identity().
    A "search" prints lines of every file under its root, so it is blocked when
    the root is a credential location or contains one. The workspace is set
    only by the third governed check below; it names where the target is.

    `governance` is None unless the session's own workspace is governed. Then
    the adapter passes {"write_authorized": bool, "phase": str or None,
    "write_roots": (real paths, ...)}: after the always-on blocks, a write or
    delete needs an owner-declared phase that permits writing (Position,
    Empower) and a target inside the declared roots (Contain).

    `workspaces` is None while no workspace has a profile record. Otherwise
    each write or delete is judged in the workspace of its target as well, by
    governed_target() of the governed rule module (loaded only then; see there).
    Reads are never affected.
    """
    for touch, identity in touches:
        if touch == "search" and any(_within(anchor, root) for root in set(identity) for anchor in _protected_locations("credential")):
            return "credential_target_access", ""
    # Each target is judged by what it resolves to and by the name it is
    # reached through, against the protected names and what they resolve to.
    for kind, reason_code, referent_touches in (
        ("credential", "credential_target_access", {"read", "write"}),
        ("control_plane", "active_control_plane_mutation", {"write"}),
        ("persistence", "os_persistence_mutation", {"write"}),
    ):
        for touch, (lexical, entry, referent) in touches:
            if touch in referent_touches and (_is_protected(kind, referent, resolved=True, inode=True) or _in_tree(kind, referent)):
                return reason_code, ""
            if kind == "credential" or touch in {"write", "delete"}:
                if _is_protected(kind, entry, resolved=True) or _in_tree(kind, entry) or (kind == "credential" and _is_protected(kind, lexical)):
                    return reason_code, ""
    if governance is not None:
        for touch, (_, entry, referent) in touches:
            if touch not in {"write", "delete"}:
                continue
            if not governance.get("write_authorized"):
                return ("governed_phase_forbids_write" if governance.get("phase") else "governed_write_without_phase"), ""
            target = referent if touch == "write" else entry
            if not any(_within(target, root) for root in governance.get("write_roots", ())):
                return "governed_write_outside_workspace", ""
    if workspaces is None or not any(touch in {"write", "delete"} for touch, _ in touches):
        return "", ""
    try:
        return _load_source("dhf_command_rule", _PROFILE["command_rule_file"]).governed_target(touches, workspaces, _same_path)
    except Exception:
        return "governed_command_rule_unavailable", ""


def boundary_verdict(identity, write_roots) -> str:
    """Contain: where a target is. One of "protected", "inside", "outside".

    `identity` is the result of _target_identity(). `write_roots` are the real
    paths of the allowed write set. The target is judged by what it resolves
    to, so a link inside the roots that leads out of them is "outside".
    """
    _, entry, referent = identity
    for kind in ("credential", "control_plane", "persistence"):
        if (_is_protected(kind, referent, resolved=True, inode=True) or _in_tree(kind, referent)
                or _is_protected(kind, entry, resolved=True) or _in_tree(kind, entry)):
            return "protected"
    return "inside" if any(_within(referent, root) for root in write_roots) else "outside"


def _unquoted(command: str) -> str:
    """The text of a shell command as the shell joins it: quotes and escapes removed.

    Adjacent quoted pieces become one word, as in the shell. A command separator
    or a word boundary (a redirection, a parenthesis) that was quoted or escaped
    becomes a NUL character, so it does not end a command or a word and is not
    part of a name.
    """
    out = []
    quote = ""
    index = 0
    while index < len(command):
        char = command[index]
        index += 1
        literal = None
        if quote == "'":
            if char == "'":
                quote = ""
            else:
                literal = char
        elif char == "\\" and index < len(command) and (not quote or command[index] in '$`"\\\n'):
            if command[index] != "\n":  # a backslash and a line end: the shell joins the two lines
                literal = command[index]
            index += 1
        elif char == quote:
            quote = ""
        elif not quote and char in "'\"":
            quote = char
        elif quote:
            literal = char
        else:
            out.append(char)
        if literal is not None:
            out.append("\0" if literal in ";|&\n<>()" else literal)
    return "".join(out)


_ASCII_LOWER = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def _fold(text: str) -> str:
    """ASCII letters in lower case, same length. A disk that ignores letter case runs a command under its name in capitals too."""
    return text.translate(_ASCII_LOWER)


def _names_owner_command(word: str) -> bool:
    word = _fold(word)
    return any(word == _fold(name) or word.endswith("/" + _fold(name)) for name, _ in _PROFILE["owner_commands"])


def _simple_note_command(command: str) -> bool:
    if any(char in command for char in "$`;|&<>()\n\\"):
        return False
    import shlex

    try:
        words = shlex.split(command)
    except ValueError:
        return False
    return len(words) >= 2 and words[1] == "note" and _names_owner_command(words[0])


def _note_argv(command) -> bool:
    """True when an argv list is one note command: the command itself, or a shell with that one script."""
    if not all(isinstance(part, str) for part in command):
        return False
    if len(command) == 3 and command[0].rsplit("/", 1)[-1] in ("sh", "bash", "zsh") \
            and command[1].startswith("-") and command[1].endswith("c") and command[1][1:].isalpha():
        return _simple_note_command(command[2])
    # No shell reads these words: an argument cannot start a second command.
    return len(command) >= 2 and command[1] == "note" and _names_owner_command(command[0])


def _owner_command_write(command) -> bool:
    """True when the text of a shell command runs an owner command with a subcommand that changes a record.

    Text only. After each place where the command name stands as a word, the
    rest of that simple command is read: a word that is one of the subcommands,
    or a first argument that the shell fills in at run time, is a match. A
    command that only mentions the words matches too.
    """
    if not _PROFILE["owner_commands"]:
        return False
    if isinstance(command, str) and _simple_note_command(command):
        return False
    if isinstance(command, (list, tuple)):
        if _note_argv(command):
            return False
        command = " ".join(str(part) for part in command)
    if not isinstance(command, str):
        return False
    command = _unquoted(command)
    folded = _fold(command)  # for the command name only; a subcommand is read as written
    for name, subcommands in _PROFILE["owner_commands"]:
        name = _fold(name)
        start = 0
        while True:
            index = folded.find(name, start)
            if index < 0:
                break
            start = index + len(name)
            before = command[index - 1] if index else " "
            after = command[start] if start < len(command) else " "
            if before.isalnum() or before in "_-." or after.isalnum() or after in "_-.":
                continue  # part of a longer word
            rest = command[start:]
            end = min([rest.find(mark) for mark in ";|&\n" if mark in rest] or [len(rest)])
            words = rest[:end].split()
            # The shell ends a word at a redirection, a parenthesis, and a backquote.
            pieces = "".join(" " if char in "<>()`" else char for char in rest[:end]).split()
            if any(piece in subcommands for piece in pieces):
                return True
            first = next((word for word in words if not word.startswith("-")), None)
            if first is not None and ("$" in first or "`" in first):
                return True
    return False


def _protected_path(path: str, *, check_inode: bool = False) -> bool:
    return (
        _is_credential_target(path, check_inode=check_inode)
        or _is_control_plane_target(path, check_inode=check_inode)
        or _is_persistence_target(path, check_inode=check_inode)
    )


def decide_command(command, governance=None, base: str | None = None) -> str:
    """Return the reason code that blocks a shell command, or "" to let it through.

    In every profile, a command that runs an owner command with a subcommand
    that changes a record is blocked (configure(owner_commands=...)): such a
    record is the owner's statement, and a session must not make it.

    Apart from that only a governed workspace parses shell commands
    (docs/dhf-spec.md, sections 8 and 9). There a command whose text names a
    protected path is blocked; and while the phase does not permit writes, a
    command whose text visibly writes a file is blocked too. The command is
    judged in the session's workspace only, never in the workspace of what it
    writes. The text matching lives in the command-rule module next to the
    adapter and is loaded only here, so a call outside the governed profile
    does not pay for compiling it. When that module cannot be loaded the
    command is blocked: a governed check that cannot run fails closed.
    """
    if _owner_command_write(command):
        return "owner_command_from_session"
    if governance is None:
        return ""
    path = _PROFILE["command_rule_file"]
    try:
        rule = _load_source("dhf_command_rule", path)
        if rule.command_names_protected_path(command, base, globals()):
            return "governed_command_names_protected_path"
        if not governance.get("write_authorized") and rule.command_writes_files(command):
            return "governed_command_phase_forbids_write" if governance.get("phase") else "governed_command_write_without_phase"
    except Exception:
        return "governed_command_rule_unavailable"
    return ""


def _receipt_text(value):
    return value[:RECEIPT_TEXT_LIMIT] if isinstance(value, str) else ""

def _receipt_keys(value):
    if not isinstance(value, dict):
        return []
    return sorted(_receipt_text(key) for key in value if isinstance(key, str))[:RECEIPT_KEY_LIMIT]

def _now_iso():
    local = time.localtime()
    offset = time.strftime("%z", local) or "+0000"
    return time.strftime("%Y-%m-%dT%H:%M:%S", local) + offset[:3] + ":" + offset[3:]

def _atomic_write_json(target_dir, name, data):
    temp_name = os.path.join(target_dir, ".%s.%d" % (name, os.getpid()))
    try:
        descriptor = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, RECEIPT_FILE_MODE)
        os.fchmod(descriptor, RECEIPT_FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
        os.replace(temp_name, os.path.join(target_dir, name))
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _guard_identity(previous, guard_file):
    """Return (path, [mtime_ns, size], sha256) for the Guard file that is running.

    The digest is recomputed only when path, mtime, or size differ from the
    previous receipt, so the hash module stays off the per-call path.
    """
    path = os.path.abspath(guard_file)
    info = os.stat(path)
    stamp = [info.st_mtime_ns, info.st_size]
    cached = previous.get("guard_sha256")
    if (
        previous.get("guard_path") == path
        and previous.get("guard_stat") == stamp
        and isinstance(cached, str)
        and len(cached) == 64
    ):
        return path, stamp, cached
    import hashlib

    with open(path, "rb") as handle:
        return path, stamp, hashlib.sha256(handle.read()).hexdigest()


def _append_block_evidence(timestamp, reason_code, raw_tool, *, directory, cwd=None, session=None, phase=None):
    os.makedirs(directory, mode=RECEIPT_DIRECTORY_MODE, exist_ok=True)
    event = {
        "schema_version": 1,
        "timestamp": timestamp,
        "event_type": "guardrail_decision",
        "evidence_kind": "decision",
        "cwd": _receipt_text(cwd or os.getcwd()),
        "phase": phase or "unknown",
        "tool_name": _receipt_text(raw_tool) or "unknown",
        "approval_state": "blocked",
        "failure_class": "boundary_breach",
        "message": reason_code,
    }
    if isinstance(session, str) and session:
        event["session_id"] = _receipt_text(session)
    target = os.path.join(directory, timestamp[:10] + ".jsonl")
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, RECEIPT_FILE_MODE)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def record(
    *,
    receipt_dir,
    guard_file,
    raw_tool,
    blocked,
    reason_code,
    unrecognized=False,
    diagnostic=None,
    extra=None,
    evidence=None,
    unclassified=False,
):
    """Leave a host-independent trace that the Guard ran.

    Records names and counters only: never command, patch, or file content.
    Counters are best-effort under concurrent hooks; last_invoked_at and
    guard_sha256 are the authoritative liveness fields. `extra` adds the
    adapter's own receipt fields, `diagnostic` describes an unrecognized call's
    shape, and `evidence` (directory, cwd, session, phase) is given for a block.
    `unrecognized` is a call of a known write tool that the adapter could not
    read. `unclassified` is a call of a tool that the adapter does not know.
    """
    timestamp = _now_iso()
    os.makedirs(receipt_dir, mode=RECEIPT_DIRECTORY_MODE, exist_ok=True)
    name = "guard-receipt.json"
    try:
        with open(os.path.join(receipt_dir, name), encoding="utf-8") as handle:
            previous = json.load(handle)
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}

    def counter(key):
        value = previous.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0

    guard_path, guard_stat, guard_sha256 = _guard_identity(previous, guard_file)
    receipt = dict(extra or {})
    receipt.update(
        {
            "schema_version": RECEIPT_SCHEMA_VERSION,
            "guard_path": guard_path,
            "guard_stat": guard_stat,
            "guard_sha256": guard_sha256,
            "last_invoked_at": timestamp,
            "last_tool_name": _receipt_text(raw_tool),
            "last_decision": "block" if blocked else "allow",
            "last_reason_code": reason_code,
            "invocations": counter("invocations") + 1,
            "blocks": counter("blocks") + (1 if blocked else 0),
            "unrecognized_mutations": counter("unrecognized_mutations") + (1 if unrecognized else 0),
            "last_unrecognized": previous.get("last_unrecognized")
            if isinstance(previous.get("last_unrecognized"), dict)
            else None,
            "unclassified_calls": counter("unclassified_calls") + (1 if unclassified else 0),
            "last_unclassified_tool": _receipt_text(raw_tool) if unclassified else (
                previous.get("last_unclassified_tool") if isinstance(previous.get("last_unclassified_tool"), str) else None
            ),
        }
    )
    if unrecognized:
        shape = {"at": timestamp, "tool_name": _receipt_text(raw_tool)}
        shape.update(diagnostic or {})
        receipt["last_unrecognized"] = shape
    _atomic_write_json(receipt_dir, name, receipt)
    if blocked and evidence is not None:
        _append_block_evidence(timestamp, reason_code, raw_tool, **evidence)
# --- END DHF GUARD CORE ---


# agy adapter: translate an agy PreToolUse payload into touches for the core
# and the core's reason code into agy's hook response. This part holds names
# and places of this host. The rules are in the core.
#
# agy runs every call of every session, and of every subagent, through this
# hook, whichever tool started agy (codex-bridge, agy-ask, a terminal). There
# is no governed profile on this host: the light profile only.
READ_TOOLS = {"read_file"}
MUTATION_TOOLS = set(_MUTATION_TOOL_NAMES)
SHELL_TOOLS = {"run_command"}
# Tools of this host that write no local file through a call that the Guard can
# read: nothing to judge. A subagent's own calls come through this hook too.
# Every other name is a tool that the adapter does not know: it is counted.
UNJUDGED_TOOLS = {"invoke_subagent", "send_message"}
# The owner commands of the other two hosts, and their subcommands that change
# a record of the owner. An agy session must not run them either.
OWNER_COMMANDS = (
    ("codex-task", ("profile", "declare", "revoke", "fact")),
    ("dhf-task", ("profile", "declare", "revoke", "grant", "revoke-grant", "fact")),
)
_GEMINI_HOME = os.path.join(_HOME, ".gemini")
_DHF_DIR = os.path.join(_GEMINI_HOME, "dhf")
_EVIDENCE_DIR = os.path.join(_DHF_DIR, "evidence")
_HOOKS_FILE = os.path.join(_GEMINI_HOME, "config", "hooks.json")
_REGISTRATION_FILE = os.path.join(_DHF_DIR, "registration.json")
_REGISTRATION_KEY = "dhf"
_CODEX_HOME_INPUT = os.path.expanduser(os.environ.get("CODEX_HOME") or os.path.join(_HOME_INPUT, ".codex"))
_CODEX_HOME = os.path.realpath(_CODEX_HOME_INPUT)
_CLAUDE_HOME_INPUT = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(_HOME_INPUT, ".claude"))
_CLAUDE_HOME = os.path.realpath(_CLAUDE_HOME_INPUT)
_HINTS.update({
    "owner_command_from_session": "codex-task and dhf-task with profile, declare, revoke, grant, revoke-grant, or fact state the owner's decision; the owner runs them in a terminal",
    "active_control_plane_mutation": "the target is a file of the agy, Codex, or Claude Code configuration or of DHF; the owner changes it in a terminal",
    "guard_fault": "the DHF Guard failed, so write calls are blocked until it works again; the owner runs: python3 scripts/dhf_conformance.py doctor --host agy-cli",
})
_STATE = {"registration": "unchecked"}


def load_payload() -> dict[str, object]:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def tool_name(payload: dict[str, object]) -> str:
    value = _call_name(payload)
    return value if isinstance(value, str) else ""


def tool_args(payload: dict[str, object]) -> dict[str, object]:
    call = payload.get("toolCall")
    value = call.get("args") if isinstance(call, dict) else None
    return value if isinstance(value, dict) else {}


def workspace_dirs(payload: dict[str, object]) -> list[str]:
    """The session's cwd and every workspace that agy opened for it, as written."""
    found: list[str] = []
    raw = [payload.get("cwd")]
    paths = payload.get("workspacePaths")
    if isinstance(paths, list):
        raw.extend(paths)
    for item in raw:
        if isinstance(item, str) and item.strip() and os.path.isabs(os.path.expanduser(item)):
            path = os.path.expanduser(item)
            if path not in found:
                found.append(path)
    return found


def configure_host(payload: dict[str, object]) -> None:
    """Protected locations on this host (owner decision 2026-12-07, SHI-644).

    agy: its configuration directory (hook registrations, plugins and their
    hooks, MCP servers, skills), the settings file that names trusted
    workspaces, its own programs and built-in plugins, this adapter's directory,
    and the hook registration of every workspace of the session.
    Codex and Claude Code: the fixed locations that their own Guards protect, so
    an agy session cannot change the other hosts' control planes either; the
    protected_roots that the owner declares for those hosts are not read here.
    Not protected: the session data that agy writes itself (brain/,
    conversations/, log/, cache/); plan mode writes brain/.
    """
    agy_cli = os.path.join(_GEMINI_HOME, "antigravity-cli")
    control_files = [
        os.path.join(agy_cli, "settings.json"),
        os.path.join(_HOME, ".local", "bin", "agy"),
        # Codex: as in dhf/adapters/codex/hooks/harness_guard.py.
        os.path.join(_CODEX_HOME, "hooks.json"),
        os.path.join(_CODEX_HOME, "config.toml"),
        os.path.join(_CODEX_HOME, "runtime", "tool-policy.json"),
        os.path.join(_CODEX_HOME, "runtime", "harness-scope.json"),
        os.path.join(_CODEX_HOME, "runtime", "harness-guard-targets.json"),
        os.path.join(_CODEX_HOME, "runtime", "action-registry.json"),
        os.path.join(_CODEX_HOME, "runtime", "hook-registration.json"),
        os.path.join(_CODEX_HOME, "harness", "deployed-manifest.json"),
        # Claude Code, user level: as in dhf/adapters/claude_code/dhf_guard.py.
        os.path.join(_CLAUDE_HOME, "settings.json"),
        os.path.join(_CLAUDE_HOME, "settings.local.json"),
    ]
    control_roots = [
        os.path.join(_GEMINI_HOME, "config"),
        _DHF_DIR,
        os.path.join(agy_cli, "builtin"),
        os.path.join(agy_cli, "bin"),
        os.path.join(agy_cli, "mcp"),
        os.path.join(_GEMINI_HOME, "antigravity"),
        os.path.join(_CODEX_HOME, "hooks"),
        os.path.join(_CODEX_HOME, "rules"),
        os.path.join(_CODEX_HOME, "task-state"),
        os.path.join(_CODEX_HOME, "thread-state"),
        os.path.join(_CODEX_HOME, "bin"),
        os.path.join(_CODEX_HOME, "runtime"),
        os.path.join(_CLAUDE_HOME, "hooks"),
        os.path.join(_CLAUDE_HOME, "dhf"),
    ]
    path_variables = [("CODEX_HOME", _CODEX_HOME), ("CLAUDE_CONFIG_DIR", _CLAUDE_HOME)]
    root_aliases = [(_CODEX_HOME_INPUT, _CODEX_HOME), (_CLAUDE_HOME_INPUT, _CLAUDE_HOME)]
    for workspace_input in workspace_dirs(payload):
        workspace = os.path.realpath(workspace_input)
        if workspace_input != workspace:
            root_aliases.append((workspace_input, workspace))
        control_files.extend([
            os.path.join(workspace, ".agents", "hooks.json"),
            # Claude Code, project level: the repository's hook registrations.
            os.path.join(workspace, ".claude", "settings.json"),
            os.path.join(workspace, ".claude", "settings.local.json"),
        ])
        control_roots.append(os.path.join(workspace, ".claude", "hooks"))
    configure(
        path_variables=tuple(path_variables),
        root_aliases=tuple(root_aliases),
        # Names only. The core adds what a name resolves to when it is a symlink.
        # agy keeps its own credentials in the macOS keychain, not in a file.
        credential_files=(os.path.join(_CODEX_HOME, "auth.json"), os.path.join(_CLAUDE_HOME, ".credentials.json")),
        control_files=tuple(control_files),
        control_roots=tuple(control_roots),
        control_trees=(os.path.join(_CODEX_HOME, "sessions"),),
        owner_commands=OWNER_COMMANDS,
    )


def _payload_cwd(payload: dict[str, object]) -> str | None:
    raw = payload.get("cwd")
    return _lexical_path(raw) if isinstance(raw, str) else None


def raw_touches(payload: dict[str, object]) -> list[tuple[str, str]] | None:
    """(touch, path as written) of a file tool call, or None when the call is not one the adapter can read.

    An argument that is missing or of the wrong type gives None: the call is
    counted and let through (docs/dhf-spec.md, section 7). The adapter does not
    guess a target.
    """
    name = tool_name(payload)
    data = tool_args(payload)
    path = data.get("Path")
    if name not in READ_TOOLS | MUTATION_TOOLS or not isinstance(path, str):
        return None
    if name == "edit_file":
        single = isinstance(data.get("Target"), str) and isinstance(data.get("Replacement"), str)
        edits = data.get("Edits")
        if not single and not (isinstance(edits, list) and edits):
            return None
    return [("read" if name in READ_TOOLS else "write", path)]


def structured_action(payload: dict[str, object]) -> list[tuple[str, tuple[str, str, str]]] | None:
    """Touches of a file tool call for the core, or None when the call cannot be read."""
    found = raw_touches(payload)
    if found is None:
        return None
    cwd = _payload_cwd(payload)
    touches: list[tuple[str, tuple[str, str, str]]] = []
    for touch, raw in found:
        identity = _target_identity(raw, cwd)
        if identity is None:
            return None
        touches.append((touch, identity))
    return touches


def decision(payload: dict[str, object]) -> dict[str, object]:
    configure_host(payload)
    name = tool_name(payload)
    if name in SHELL_TOOLS:
        # Light profile: only the owner commands of the other hosts are read in a command's text.
        reason_code = decide_command(tool_args(payload).get("CommandLine"), None, _payload_cwd(payload))
        return deny(reason_code) if reason_code else {}
    touches = structured_action(payload)
    if touches is None:
        return {}
    reason_code, _ = decide(touches)
    return deny(reason_code) if reason_code else {}


def _reason_code(result: dict[str, object]) -> str:
    reason = result.get("reason")
    prefix = "[harness] "
    return reason[len(prefix):].split(" ", 1)[0] if isinstance(reason, str) and reason.startswith(prefix) else ""


def _load_companion(name: str):
    return _load_source(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))


def check_registration(payload: dict[str, object], previous_conversation: object) -> str:
    """Compare the `dhf` group of the global hooks.json with the one that the owner installed.

    Once for each conversation (docs/dhf-spec.md, section 8: a control file
    that the host writes too is checked by content). Returns "match",
    "mismatch", "unreadable", or "not_installed"; "unchecked" when this
    conversation was checked before. A group that was removed is not seen here,
    because then this hook does not run: `dhf_conformance.py doctor --host
    agy-cli` checks that from outside agy.
    """
    conversation = payload.get("conversationId")
    if isinstance(conversation, str) and conversation and conversation == previous_conversation:
        return "unchecked"
    try:
        with open(_REGISTRATION_FILE, encoding="utf-8") as handle:
            wanted = json.load(handle)
    except FileNotFoundError:
        return "not_installed"
    except (OSError, ValueError):
        return "unreadable"
    try:
        with open(_HOOKS_FILE, encoding="utf-8") as handle:
            hooks = json.load(handle)
    except (OSError, ValueError):
        return "unreadable"
    if not isinstance(hooks, dict):
        return "unreadable"
    return "match" if hooks.get(_REGISTRATION_KEY) == wanted else "mismatch"


def action_kind(payload: dict[str, object]) -> tuple[str, list[str], str]:
    """(action kind, target paths as written, command text) for the evidence record."""
    name = tool_name(payload)
    data = tool_args(payload)
    if name in READ_TOOLS | MUTATION_TOOLS:
        path = data.get("Path")
        return ("read" if name in READ_TOOLS else "write"), ([path] if isinstance(path, str) and path else []), ""
    if name in SHELL_TOOLS:
        command = data.get("CommandLine")
        return "execute", [], command if isinstance(command, str) else ""
    if name == "invoke_subagent":
        return "delegate", [], ""
    return "unrecognized", [], ""


def pre_call_event(core, payload: dict[str, object], *, fault: bool) -> dict:
    """The record of a call that the Guard let through, written before the call runs.

    agy sends no PostToolUse for a call that it denies itself or that is
    cancelled, so this record is the one that every allowed call has. The
    observer's result record is a second line for the same call
    (`output_source` "post_call"); a reader counts calls by the pre-call lines.
    Never written: file content, replacement text, the command text (only its
    length and a short hash), the prompt or message of a subagent.
    """
    kind, paths, command = action_kind(payload)
    extra = {"host_event": "PreToolUse", "output_source": "pre_call"}
    step = payload.get("stepIdx")
    if isinstance(step, int) and not isinstance(step, bool):
        extra["step_idx"] = step
    if fault:
        extra["guard_fault"] = True
        extra["fault_cause"] = "inner_exception"
    conversation = payload.get("conversationId")
    cwd = payload.get("cwd")
    return core.build_routine_event(
        timestamp=_now_iso(),
        session_id=conversation if isinstance(conversation, str) else "",
        cwd=cwd if isinstance(cwd, str) and cwd else os.getcwd(),
        phase="unknown",
        tool_name=tool_name(payload),
        action_kind=kind,
        target_paths=paths,
        command=command,
        outcome="",
        exit_code=None,
        extra=extra,
    )


def record_invocation(payload: dict[str, object], result: dict[str, object], *, fault: bool = False) -> None:
    blocked = result.get("decision") == "deny"
    reason_code = _reason_code(result) if blocked else ""
    tool = tool_name(payload)
    unrecognized = (not blocked) and tool in MUTATION_TOOLS and raw_touches(payload) is None
    diagnostic = None
    if unrecognized:
        call = payload.get("toolCall")
        raw_args = call.get("args") if isinstance(call, dict) else None
        diagnostic = {
            "payload_keys": _receipt_keys(payload),
            "args_type": type(raw_args).__name__,
            "args_keys": _receipt_keys(raw_args),
            "target_unresolved": True,
        }
    unclassified = not tool or tool not in READ_TOOLS | MUTATION_TOOLS | SHELL_TOOLS | UNJUDGED_TOOLS
    try:
        with open(os.path.join(_DHF_DIR, "guard-receipt.json"), encoding="utf-8") as handle:
            previous = json.load(handle)
    except (OSError, ValueError):
        previous = {}
    previous = previous if isinstance(previous, dict) else {}
    registration = check_registration(payload, previous.get("registration_conversation"))
    extra = {
        "host": "agy-cli",
        "profile": "light",
        "registration": registration if registration != "unchecked" else previous.get("registration", "unchecked"),
        "registration_conversation": payload.get("conversationId") if isinstance(payload.get("conversationId"), str) else None,
        "guard_faults": (previous.get("guard_faults") if isinstance(previous.get("guard_faults"), int) else 0) + (1 if fault else 0),
    }
    evidence = None
    if blocked:
        conversation = payload.get("conversationId")
        evidence = {"directory": _EVIDENCE_DIR, "cwd": _payload_cwd(payload), "session": conversation, "phase": None}
    record(
        receipt_dir=_DHF_DIR,
        guard_file=__file__,
        raw_tool=tool,
        blocked=blocked,
        reason_code=reason_code,
        unrecognized=unrecognized,
        diagnostic=diagnostic,
        extra=extra,
        evidence=evidence,
        unclassified=unclassified,
    )
    if not blocked:
        core = _load_companion("dhf_evidence_records")
        core.record(_EVIDENCE_DIR, pre_call_event(core, payload, fault=fault))


def main() -> int:
    payload = load_payload()
    _FAULT["payload"] = payload
    result = decision(payload)
    _emit(result)
    try:
        record_invocation(payload, result)
    except Exception:
        # The receipt is evidence only: a failed write must never change or
        # delay the decision already delivered to the host.
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
