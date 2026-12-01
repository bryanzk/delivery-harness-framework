"""Governed shell-command rule: does a command's text name a protected path?

Host-neutral, Python 3.9 standard library only. Loaded lazily by
decide_command() in dhf/core/guard_core.py, and only in the governed profile,
so the hook does not compile it on every call. `core` is the Guard's global
namespace: the protected-path tests and the host profile come from there, so
this module holds no rule of its own about which paths are protected.
scripts/build_guard_bundle.py copies this file next to each adapter that uses
it; edit it here.
"""
from __future__ import annotations

import fnmatch
import glob
import os

_COMMAND_SEPARATORS = ";|&<>()`'\"\n\t "
_GLOB_CHARACTERS = "*?["


def _shell_words(text: str) -> list[str]:
    """The words a POSIX shell would build: adjacent quoted and unquoted pieces
    join into one word; blanks and operators outside quotes separate words. An
    unterminated quote ends the word instead of failing."""
    words: list[str] = []
    word = ""
    started = False
    quote = ""
    index = 0
    while index < len(text):
        character = text[index]
        if quote == "'":
            if character == "'":
                quote = ""
            else:
                word += character
        elif quote == '"':
            if character == '"':
                quote = ""
            elif character == "\\" and index + 1 < len(text) and text[index + 1] == "\n":
                index += 1  # a line continuation disappears inside double quotes too
            elif character == "\\" and index + 1 < len(text) and text[index + 1] in '"\\$`':
                index += 1
                word += text[index]
            else:
                word += character
        elif character in "'\"":
            quote = character
            started = True
        elif character == "\\" and index + 1 < len(text):
            index += 1
            if text[index] != "\n":  # a line continuation joins the two lines
                word += text[index]
            started = True
        elif character in ";|&<>()` \t\n":
            if word or started:
                words.append(word)
            word, started = "", False
        else:
            word += character
            started = True
        index += 1
    if word:
        words.append(word)
    return words


_BRACE_LIMIT = 256
_GLOB_MATCH_LIMIT = 1024


class _TooManyExpansions(Exception):
    """A brace expression expands past the limit, so it cannot be checked whole."""


def _sequence(body: str) -> list[str] | None:
    """Items of a Bash sequence body such as `1..3`, `a..e` or `01..10..2`, or None."""
    parts = body.split("..")
    if len(parts) not in (2, 3):
        return None
    first, last = parts[0], parts[1]
    step = 1
    if len(parts) == 3:
        try:
            step = abs(int(parts[2])) or 1
        except ValueError:
            return None
    if len(first) == 1 and len(last) == 1 and first.isalpha() and last.isalpha():
        low, high = ord(first), ord(last)
        span = range(low, high + 1, step) if low <= high else range(low, high - 1, -step)
        if len(span) > _BRACE_LIMIT:
            raise _TooManyExpansions(body)
        return [chr(code) for code in span]
    try:
        low, high = int(first), int(last)
    except ValueError:
        return None
    span = range(low, high + 1, step) if low <= high else range(low, high - 1, -step)
    if len(span) > _BRACE_LIMIT:
        raise _TooManyExpansions(body)
    width = max(len(first), len(last)) if (first.lstrip("-").startswith("0") or last.lstrip("-").startswith("0")) else 0
    return [str(number).zfill(width) if width else str(number) for number in span]


def _brace_expansions(word: str) -> list[str]:
    """Bash brace expansion of one word, `a{b,c}d` -> `abd`, `acd`, nested too.

    Comma lists and sequences ({1..3}, {a..e}) are expanded. Past the cap the
    word cannot be checked whole, so _TooManyExpansions is raised and the
    caller fails closed.
    """
    results: list[str] = []
    pending = [word]
    while pending:
        if len(results) + len(pending) > _BRACE_LIMIT:
            raise _TooManyExpansions(word)
        current = pending.pop()
        depth, start, commas, found = 0, -1, [], None
        for index, character in enumerate(current):
            if character == "{":
                if depth == 0:
                    start, commas = index, []
                depth += 1
            elif character == "}" and depth:
                depth -= 1
                if depth == 0:
                    if commas:
                        found = (start, commas, index)
                        break
                    items = _sequence(current[start + 1 : index])
                    if items is not None:
                        found = (start, items, index)
                        break
                    start = -1
            elif character == "," and depth == 1:
                commas.append(index)
        if found is None:
            results.append(current)
            continue
        start, inner, end = found
        if inner and isinstance(inner[0], int):
            bounds = [start, *inner, end]
            pieces = [current[left + 1 : right] for left, right in zip(bounds, bounds[1:])]
        else:
            pieces = inner
        for piece in pieces:
            pending.append(current[:start] + piece + current[end + 1 :])
    return results


def _command_words(command) -> list[str]:
    """Split a shell command into the words that could name a file.

    `command` is the command string or an argv list. Words come from four
    readings, all kept: the text split at every separator, quote, and blank;
    the text of each quoted span whole, so a path with a blank still counts;
    the words a shell would build, where `"$HOME"/.netrc` is one word; and
    each argv element whole. A word with a comma brace list (`{a,b}`) adds its
    expansions, as Bash would. An argv element or a quoted span may itself
    hold a command line (`bash -lc "..."`), so it is split again. A backslash
    keeps the next character inside the word. A parse error must not let a
    command through, so nothing here can fail. `--opt=PATH` and `NAME=PATH`
    contribute the part after the last "=" as well.
    """
    if isinstance(command, str):
        texts = [command]
    elif isinstance(command, (list, tuple)):
        texts = [item for item in command if isinstance(item, str)]
    else:
        texts = []
    words: list[str] = list(texts) if isinstance(command, (list, tuple)) else []
    pending = list(texts)
    while pending:
        text = pending.pop()
        word = ""
        quote = ""
        span = ""
        escaped = False
        for character in text:
            if quote:
                if character == quote:
                    words.append(span)
                    pending.append(span)
                    quote, span = "", ""
                else:
                    span += character
            elif character in "'\"":
                quote = character
            if escaped:
                word += character
                escaped = False
            elif character == "\\":
                escaped = True
            elif character in _COMMAND_SEPARATORS:
                if word:
                    words.append(word)
                word = ""
            else:
                word += character
        if word:
            words.append(word)
        words.extend(_shell_words(text))
    for word in list(words):
        if "{" in word and ("," in word or ".." in word):
            words.extend(_brace_expansions(word))
    for word in list(words):
        if "=" in word:
            words.append(word.rsplit("=", 1)[1])
    return [word for word in words if word]


def _glob_reaches_protected(pattern: str, core) -> bool:
    """A glob such as ~/.ssh/id_* or ~/.[a]ws/credentials names protected files
    without spelling one. The pattern is matched component by component: it
    reaches a protected directory (or anything inside it) when its leading
    components match that directory's, a private key when it can match one in
    ~/.ssh, and a protected file when every component matches."""
    def parts(path):
        return [part for part in path.split("/") if part]

    def matches(pattern_parts, path_parts):
        # Case-insensitive, as _same_path is: macOS volumes usually are.
        return all(
            fnmatch.fnmatchcase(path_part.casefold(), pattern_part.casefold())
            for pattern_part, path_part in zip(pattern_parts, path_parts)
        )

    wanted = parts(pattern)
    for root in core["_PROFILE"]["control_roots"] + core["_PERSISTENCE_ROOTS"]:
        root_parts = parts(root)
        if len(wanted) >= len(root_parts) and matches(wanted, root_parts):
            return True
    # In ~/.ssh only private keys are protected, as in _is_credential_target:
    # a name starting with id_ and not ending in .pub, directly in that
    # directory. The pattern is tried against common key names and the ones
    # present there.
    ssh = os.path.join(core["_HOME"], ".ssh")
    ssh_parts = parts(ssh)
    if len(wanted) == len(ssh_parts) + 1 and matches(wanted, ssh_parts):
        names = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk"}
        try:
            names.update(name for name in os.listdir(ssh) if name.casefold().startswith("id_") and not name.casefold().endswith(".pub"))
        except OSError:
            pass
        if any(fnmatch.fnmatchcase(name.casefold(), wanted[-1].casefold()) for name in names):
            return True
    exact = (
        core["_PROFILE"]["credential_files"]
        + core["_PROFILE"]["control_files"]
        + (os.path.join(core["_HOME"], ".aws", "credentials"), os.path.join(core["_HOME"], ".netrc"))
        + tuple(os.path.join(core["_HOME"], name) for name in core["SHELL_STARTUP_FILES"])
        + tuple(os.path.join(core["_ETC"], name) for name in core["SYSTEM_SHELL_STARTUP_FILES"])
    )
    return any(len(parts(target)) == len(wanted) and matches(wanted, parts(target)) for target in exact)


def command_names_protected_path(command, base, core) -> bool:
    """True when a shell command's text names a credential, control-plane, or
    OS persistence path, directly, relative to `base`, or through a glob.

    This reads the command as text and does not know what the command does: a
    read-only command that names a protected path matches too. That is why only
    the governed profile uses it (docs/dhf-spec.md, section 8).
    """
    try:
        words = _command_words(command)
    except _TooManyExpansions:
        return True  # a brace expression too large to check whole is treated as naming a protected path
    for word in words:
        lexical = core["_lexical_path"](word, base)
        if lexical is None:
            continue
        if any(character in lexical for character in _GLOB_CHARACTERS):
            # The literal directories before the first wildcard may be a symlink
            # into a protected place: match the pattern through them as well.
            components = lexical.split("/")
            fixed = next(index for index, part in enumerate(components) if any(character in part for character in _GLOB_CHARACTERS))
            prefix = "/".join(components[:fixed]) or "/"
            resolved = os.path.join(os.path.realpath(prefix), *components[fixed:])
            if _glob_reaches_protected(lexical, core) or _glob_reaches_protected(resolved, core):
                return True
            # What the glob matches on disk right now, through any symlink in it.
            for count, match in enumerate(glob.iglob(lexical, recursive=False)):
                if count >= _GLOB_MATCH_LIMIT:
                    return True  # too many matches to check: fail closed
                if core["_protected_path"](match, check_inode=True) or core["_protected_path"](os.path.realpath(match)):
                    return True
            continue
        parent, leaf = os.path.split(lexical)
        candidates = [lexical, os.path.join(os.path.realpath(parent), leaf), os.path.realpath(lexical)]
        if ".." in word:
            # _lexical_path folds ".." before any symlink is resolved, but the
            # shell resolves `link/..` through the link: check that target too.
            raw = os.path.expanduser(os.path.expandvars(word))
            candidates.append(os.path.realpath(raw if os.path.isabs(raw) else os.path.join(base or os.getcwd(), raw)))
        for candidate in candidates:
            # check_inode: a hard link to a protected file is the same file, as for structured calls.
            if core["_protected_path"](candidate, check_inode=True):
                return True
    return False
