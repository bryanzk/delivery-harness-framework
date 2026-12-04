"""Governed rules: does a command's text name a protected path or write a file,
and is a file-tool target in a governed workspace of its own?

Host-neutral, Python 3.9 standard library only. Loaded lazily by
decide_command() in dhf/core/guard_core.py, only in the governed profile, and
by decide() only while some workspace has a profile record, so the hook does
not compile it on every call. `core` is the Guard's global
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


# --- governed shell writes ---------------------------------------------------
#
# In the governed profile, while the phase does not permit writes, a command
# whose text visibly writes a file is blocked (docs/dhf-spec.md, section 9).
# The text is read only: nothing is run or expanded. What it cannot see is a
# known gap: writes inside an interpreter or a script file, a command name
# built from a variable, a command substitution or an alias, and files that a
# test or a build makes by itself.

_OUTPUT_REDIRECTIONS = (">", ">>", ">|", "&>", "&>>", "<>")
_INPUT_REDIRECTIONS = ("<", "<<", "<<-", "<<<", "<&")
# Longest first, so that ">>" is read before ">".
_OPERATORS = ("&>>", "<<<", "<<-", ">>", ">|", "&>", "<>", "<<", ">&", "<&", "&&", "||", ";;", ">", "<", ";", "|", "&", "(", ")", "\n")
_CONTROL = {"&&", "||", ";;", ";", "|", "&", "(", ")", "\n"}
_WRITING_NAMES = {"rm", "mv", "cp", "mkdir", "rmdir", "touch", "truncate", "chmod", "chown", "ln", "patch", "install"}
_GIT_WRITING = {"add", "commit", "checkout", "restore", "reset", "clean", "rm", "mv", "apply", "am", "merge", "rebase", "cherry-pick", "revert"}
_GIT_STASH_WRITING = {"push", "save", "pop", "apply", "drop", "clear", "branch", "store"}
_GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
# Words before the command name that do not name the command.
# Reserved words before a command. A conditional or arithmetic expression can follow them.
_KEYWORDS = {"!", "{", "}", "if", "then", "elif", "else", "while", "until", "do", "time"}
# Commands that run the command after them: (short options that take a value,
# long options that take a value, operands before the command).
_WRAPPERS = {
    "sudo": ("CDghpRrTtUu", {"--chdir", "--chroot", "--close-from", "--command-timeout", "--group", "--host",
                             "--other-user", "--prompt", "--role", "--type", "--user"}, 0),
    "doas": ("Cu", set(), 0),
    "env": ("CSu", {"--chdir", "--split-string", "--unset"}, 0),
    "exec": ("a", set(), 0),
    "time": ("fo", {"--format", "--output"}, 0),
    "nice": ("n", {"--adjustment"}, 0),
    "nohup": ("", set(), 0),
    "command": ("", set(), 0),
    "stdbuf": ("eio", {"--error", "--input", "--output"}, 0),
    "timeout": ("ks", {"--kill-after", "--signal"}, 1),
}
_SHELLS = {"sh", "bash", "zsh"}
_ASSIGNMENT_START = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"


def _consume_group(text: str, index: int, opening: str, closing: str) -> int:
    """The index after the `closing` that matches the `opening` at text[index]; quotes inside are skipped."""
    depth = 0
    quote = ""
    while index < len(text):
        character = text[index]
        if quote:
            if character == "\\" and quote == '"':
                index += 1
            elif character == quote:
                quote = ""
        elif character in "'\"":
            quote = character
        elif character == "\\":
            index += 1
        elif character == opening:
            depth += 1
        elif character == closing:
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return index


def _at_command_start(tokens: list[tuple[str, str]]) -> bool:
    if not tokens:
        return True
    kind, value = tokens[-1]
    return value in _CONTROL if kind == "op" else value in _KEYWORDS


def _consume_expression(text: str, index: int) -> int | None:
    """The end of `[[ ... ]]` or `(( ... ))` that starts at `index`, or None when it is not one.

    In these expressions `>` and `<` compare; they are not redirections.
    """
    if text.startswith("((", index):
        end = _consume_group(text, index, "(", ")")
        return end if text[end - 2 : end] == "))" else None
    if text[index + 2 : index + 3] not in (" ", "\t", "\n"):
        return None
    quote = ""
    position = index + 2
    while position < len(text):
        character = text[position]
        if quote:
            if character == "\\" and quote == '"':
                position += 1
            elif character == quote:
                quote = ""
        elif character in "'\"":
            quote = character
        elif character == "\\":
            position += 1
        elif (text.startswith("]]", position) and text[position - 1] in " \t\n"
              and text[position + 2 : position + 3] in ("", " ", "\t", "\n", ";", "&", "|", ")", ">", "<")):
            return position + 2
        position += 1
    return None


def _lex(text: str) -> list[tuple[str, str]]:
    """Tokens of a shell command string: ("word", text with quotes removed) or ("op", operator).

    A quoted operator stays inside its word. A command substitution and a
    backquote stay inside their word, unread. The body of a here-document is
    dropped: it is input, not command text. A comment is dropped.
    """
    tokens: list[tuple[str, str]] = []
    word = ""
    started = False
    heredocs: list[tuple[str, bool]] = []  # (delimiter, strip leading tabs)
    want_delimiter = 0  # 1 after "<<", 2 after "<<-": the next word is a delimiter
    index = 0

    def finish():
        nonlocal word, started, want_delimiter
        if started:
            if want_delimiter:
                heredocs.append((word, want_delimiter == 2))
                want_delimiter = 0
            tokens.append(("word", word))
        word, started = "", False

    while index < len(text):
        character = text[index]
        if character == "'":
            end = text.find("'", index + 1)
            end = len(text) if end < 0 else end
            word += text[index + 1 : end]
            started = True
            index = end + 1
            continue
        if character == '"':
            index += 1
            while index < len(text) and text[index] != '"':
                if text[index] == "\\" and index + 1 < len(text) and text[index + 1] in '"\\$`\n':
                    index += 1
                    if text[index] != "\n":
                        word += text[index]
                elif text[index] == "$" and text[index + 1 : index + 2] == "(":
                    end = _consume_group(text, index + 1, "(", ")")
                    word += text[index:end]
                    index = end
                    continue
                else:
                    word += text[index]
                index += 1
            started = True
            index += 1
            continue
        if character == "\\":
            if index + 1 < len(text) and text[index + 1] != "\n":
                word += text[index + 1]
                started = True
            index += 2
            continue
        if character == "$" and text[index + 1 : index + 2] == "(":
            end = _consume_group(text, index + 1, "(", ")")
            word += text[index:end]
            started = True
            index = end
            continue
        if character == "`":
            end = text.find("`", index + 1)
            end = len(text) if end < 0 else end + 1
            word += text[index:end]
            started = True
            index = end
            continue
        if not started and text.startswith(("[[", "((") , index) and (
                _at_command_start(tokens) or (text.startswith("((", index) and tokens[-1:] == [("word", "for")])):
            end = _consume_expression(text, index)
            if end is not None:
                tokens.append(("word", text[index:end]))
                index = end
                continue
        if character == "#" and not started:
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        if character in " \t":
            finish()
            index += 1
            continue
        operator = next((item for item in _OPERATORS if text.startswith(item, index)), None)
        if operator is None:
            word += character
            started = True
            index += 1
            continue
        # A number right before a redirection is its file descriptor, not a word.
        if operator[0] in "<>" and started and word.isdigit():
            word, started = "", False
        finish()
        if operator in (">", "<") and text[index + 1 : index + 2] == "(":
            # Process substitution: a command run in place of a file name.
            end = _consume_group(text, index + 1, "(", ")")
            tokens.append(("word", text[index:end]))
            index = end
            continue
        tokens.append(("op", operator))
        index += len(operator)
        if operator in ("<<", "<<-"):
            want_delimiter = 2 if operator == "<<-" else 1
        if operator == "\n" and heredocs:
            # Skip each here-document body up to its delimiter line.
            for delimiter, strip_tabs in heredocs:
                while index < len(text):
                    end = text.find("\n", index)
                    line = text[index : len(text) if end < 0 else end]
                    index = len(text) if end < 0 else end + 1
                    if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                        break
            heredocs = []
    finish()
    return tokens


def _simple_commands(tokens: list[tuple[str, str]]):
    """Each simple command as (words, output redirection targets).

    In `case WORD in PATTERN) COMMANDS;; ... esac` the patterns are not commands.
    """
    words: list[str] = []
    outputs: list[str] = []
    cases = 0  # open `case` statements
    pattern = False  # reading the pattern of a case branch, up to its `)`
    index = 0
    while index < len(tokens):
        kind, value = tokens[index]
        if pattern:
            if kind == "op" and value == ")":
                pattern = False
            elif kind == "word" and value == "esac":
                cases -= 1
                pattern = False
            index += 1
            continue
        if (kind == "word" and value == "case" and not outputs and all(word in _KEYWORDS for word in words)
                and index + 2 < len(tokens) and tokens[index + 1][0] == "word" and tokens[index + 2] == ("word", "in")):
            # `case WORD in`: the subject is one word, not a command. Any other shape is an ordinary command.
            cases += 1
            pattern = True
            index += 3
            continue
        if cases and kind == "word" and not words and not outputs and value == "esac":
            cases -= 1
            index += 1
            continue
        if cases and kind == "op" and value == ";;":
            if words or outputs:
                yield words, outputs
            words, outputs = [], []
            pattern = True
            index += 1
            continue
        if kind == "op" and value in _CONTROL:
            if words or outputs:
                yield words, outputs
            words, outputs = [], []
        elif kind == "op":
            target = tokens[index + 1][1] if index + 1 < len(tokens) and tokens[index + 1][0] == "word" else None
            if target is not None:
                index += 1
            if value in _OUTPUT_REDIRECTIONS:
                outputs.append(target if target is not None else "")
            elif value == ">&" and target is not None and not (target.isdigit() or target == "-"):
                outputs.append(target)  # `>& file` sends both streams to a file
        else:
            words.append(value)
        index += 1
    if words or outputs:
        yield words, outputs


def _fold_ascii(text: str) -> str:
    return "".join(chr(ord(character) + 32) if "A" <= character <= "Z" else character for character in text)


def _is_assignment(word: str) -> bool:
    """`NAME=v`, `NAME+=v`, `NAME[i]=v` and `NAME[i]+=v`: an assignment before a command."""
    name, equals, _ = word.partition("=")
    if not equals:
        return False
    if name.endswith("+"):
        name = name[:-1]
    if name.endswith("]") and "[" in name:
        name = name[: name.index("[")]
    return bool(name) and name[0] in _ASSIGNMENT_START and all(
        character.isalnum() or character == "_" for character in name)


def _argv_writes(words: list[str]) -> bool:
    """True when the argv of one simple command runs a command that changes files."""
    index = 0
    while index < len(words):
        word = words[index]
        if _is_assignment(word) or _fold_ascii(word) in _KEYWORDS - {"time"}:
            index += 1
            continue
        wrapper = _fold_ascii(word.rsplit("/", 1)[-1])
        if wrapper not in _WRAPPERS:
            break
        short_with_value, long_with_value, operands = _WRAPPERS[wrapper]
        index += 1
        while index < len(words) and words[index].startswith("-") and words[index] != "-":
            option = words[index]
            index += 1
            if option == "--":
                break
            if option.startswith("--"):
                key, equals, value = option.partition("=")
                if key not in long_with_value:
                    continue
                if not equals:
                    value = words[index] if index < len(words) else ""
                    index += 1
            else:
                key = ""
                for position, flag in enumerate(option[1:], 2):
                    if flag in short_with_value:
                        key, value = "-" + flag, option[position:]
                        if not value:
                            value = words[index] if index < len(words) else ""
                            index += 1
                        break
                if not key:
                    if wrapper == "command" and ("v" in option or "V" in option):
                        return False  # `command -v name` prints where the name is; it runs nothing
                    continue
            if wrapper == "time" and key in ("-o", "--output"):
                return True
            if wrapper == "env" and key in ("-S", "--split-string"):
                return _argv_writes([item for kind, item in _lex(value) if kind == "word"] + words[index:])
        index += operands
    if index >= len(words):
        return False
    name = _fold_ascii(words[index].rsplit("/", 1)[-1])
    arguments = words[index + 1 :]
    if name in _WRITING_NAMES:
        return True
    if name == "dd":
        return any(argument.startswith("of=") for argument in arguments)
    if name == "tee":
        return any(not argument.startswith("-") and argument != "/dev/null" for argument in arguments)
    if name == "sed":
        return any(argument == "--in-place" or argument.startswith("--in-place=")
                   or (argument.startswith("-") and not argument.startswith("--") and "i" in _short_flags(argument, "nErsuz"))
                   for argument in arguments)
    if name == "perl":
        return any(_perl_edits_in_place(argument) for argument in arguments)
    if name == "git":
        return _git_writes(arguments)
    if name in _SHELLS:
        script = _shell_script(arguments)
        return script is not None and command_writes_files(script)
    return False


def _shell_script(arguments: list[str]):
    """The script of `sh`, `bash`, or `zsh` with `-c`, past all their options; None without `-c`."""
    command_mode = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 1
        if argument == "--" or argument == "-":
            break
        if argument.startswith("--"):
            continue  # --login, --norc, --rcfile is not taken with -c here
        if argument[:1] not in "-+" or len(argument) < 2:
            index -= 1
            break
        flags = argument[1:]
        if "c" in flags and argument[0] == "-":
            command_mode = True
        if flags[-1:] in ("o", "O"):
            index += 1  # -o pipefail, +O extglob: the next word is the option name
    if command_mode and index < len(arguments):
        return arguments[index]
    return None


def _perl_edits_in_place(argument: str) -> bool:
    """True when a perl option cluster holds -i (`-0777pi`, `-gpi`).

    Options without a value let the scan go on; -0 and -l take only their own
    digits (`perl --help`); every other option, -C included, takes the rest of
    the word as its value.
    """
    if not argument.startswith("-") or argument.startswith("--"):
        return False
    position = 1
    while position < len(argument):
        flag = argument[position]
        position += 1
        if flag == "i":
            return True
        if flag in "0l":
            digits = "01234567"
            if flag == "0" and argument[position : position + 1] in ("x", "X"):
                digits, position = "0123456789abcdefABCDEF", position + 1  # -0xHH: hexadecimal
            while position < len(argument) and argument[position] in digits:
                position += 1
        elif flag not in "acfghnpsStTuUvwWX":
            return False  # -C, -d, -D, -e, -E, -F, -I, -m, -M, -V, -x take the rest of the word as their value
    return False


def _short_flags(argument: str, flags_without_value: str) -> str:
    """The flags of a short option cluster up to and including the first one that is not in `flags_without_value`."""
    result = ""
    for character in argument[1:]:
        result += character
        if character not in flags_without_value:
            break
    return result


def _git_writes(arguments: list[str]) -> bool:
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        index += 2 if arguments[index] in _GIT_OPTIONS_WITH_VALUE else 1
    if index >= len(arguments):
        return False
    subcommand = arguments[index]
    if subcommand in _GIT_WRITING:
        return True
    if subcommand == "stash":
        rest = arguments[index + 1 :]
        # With no subcommand, or with an option first (`git stash -m note`), stash means push.
        return not rest or rest[0].startswith("-") or rest[0] in _GIT_STASH_WRITING
    return False


def command_writes_files(command) -> bool:
    """True when the text of a shell command visibly writes a file.

    `command` is a string, read as a shell reads it, or an argv list, whose
    words are taken as written: in `["echo", ">"]` the `>` is an argument. A
    shell with `-c` reads its script as a string. Two kinds of text count: an
    output redirection to a file other than /dev/null, and a simple command
    whose name is a command that changes files. Never raises.
    """
    try:
        if isinstance(command, (list, tuple)):
            return all(isinstance(word, str) for word in command) and _argv_writes(list(command))
        if not isinstance(command, str):
            return False
        for words, outputs in _simple_commands(_lex(command)):
            if any(target != "/dev/null" for target in outputs):
                return True
            if _argv_writes(words):
                return True
        return False
    except (IndexError, ValueError, RecursionError):
        return False


def target_workspace(directory: str, has_record) -> str | None:
    """The workspace that a directory belongs to, or None.

    The first directory upward that holds `.git`; with none on the way, the
    first directory upward that has a profile record (`has_record(path)`), so
    that a profile the owner set on a directory outside any repository is
    found from a file below it. A git worktree has its own `.git`, so it is a
    workspace of its own.
    """
    chain = []
    current = directory
    while True:
        chain.append(current)
        try:
            if os.path.lexists(os.path.join(current, ".git")):
                return current
        except (OSError, ValueError):
            return None
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return next((candidate for candidate in chain if has_record(candidate)), None)


def governed_target(touches, workspaces, same_path) -> tuple[str, str]:
    """(reason code, workspace) when a write or delete targets a governed workspace other than the session's.

    `workspaces` is {"home": the session's workspace (a real path) or None,
    "has_record": callable(path) -> bool, "lookup": callable(workspace) -> None
    or {"write_authorized": bool, "phase": str or None}}. `lookup` answers None
    unless that workspace is governed, and reads only the phase that the owner
    declared for that workspace: the session's own phase is never one of
    another workspace. The target is the file written (after symlinks) for a
    write and the directory entry removed for a delete. One such target blocks
    the whole call.
    """
    home = workspaces.get("home")
    found: dict = {}  # directory -> workspace
    judged: dict = {}  # workspace -> lookup result
    for touch, (_, entry, referent) in touches:
        if touch not in {"write", "delete"}:
            continue
        directory = os.path.dirname(referent if touch == "write" else entry)
        if directory not in found:
            found[directory] = target_workspace(directory, workspaces["has_record"])
        workspace = found[directory]
        if workspace is None or (home and same_path(workspace, home)):
            continue
        if workspace not in judged:
            judged[workspace] = workspaces["lookup"](workspace)
        verdict = judged[workspace]
        if verdict is not None and not verdict.get("write_authorized"):
            return ("governed_phase_forbids_write" if verdict.get("phase") else "governed_write_without_phase"), workspace
    return "", ""
