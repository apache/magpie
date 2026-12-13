# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Deterministic pre-execution guard dispatcher for apache-magpie.

Inspects a shell command before it runs and **denies** the ones that would
violate a hard framework rule that should never depend on the model remembering
a SKILL.md instruction. The guard decisions live in one harness-agnostic core,
reached only through :func:`evaluate`; a thin per-harness adapter translates that
harness's pre-tool hook to/from the core, passing its differences (whether it can
ask, its transcript, its own stable paths) as arguments, so every wired harness
enforces one rule set:

* :func:`main` — Claude Code ``PreToolUse`` hook (reads the event on stdin,
  emits a deny decision as JSON). The default, no-argument invocation.
* :func:`codex_main` — Codex native ``PreToolUse`` hook (``--codex``):
  consumes canonical ``Bash`` events and emits a native JSON denial.
* :func:`opencode_main` — OpenCode ``tool.execute.before`` plugin adapter
  (``--opencode``): reads ``{"command", "cwd"}`` on stdin, signals deny via a
  non-zero exit so the plugin can throw and abort the tool call. The Pi
  extension (``--pi``) and the Goose hook (``--goose``) use the same transport.
* :func:`antigravity_main` — Antigravity ``PreToolUse`` hook
  (``--antigravity``): matches ``run_command`` and prints a JSON
  ``{"decision": "deny", "reason": ...}`` on stdout.
* :func:`grok_main` — Grok Build ``PreToolUse`` adapter (``--grok`` or
  automatic no-argument payload-shape detection): reads the documented
  camelCase event and emits Grok's JSON allow/deny decision.
* :func:`junie_main` — Junie CLI ``PreToolUse`` hook (``--junie``): reads the
  snake_case event and blocks with a ``decision`` JSON and exit 2.
* :func:`check_main` — Harness-neutral check-only entry point (``--check``):
  takes the command as remaining CLI args, exits ``DENY_EXIT`` with the reason
  on stdout on a deny, ``ALLOW_EXIT`` silently on allow, ``USAGE_EXIT`` when no
  command is supplied. Suitable for shell scripts and wrappers that inspect the
  guard decision before acting.
* :func:`exec_main` — Harness-neutral check-then-exec entry point (``--exec``):
  same guard check, but on allow it exec-replaces this process with the command
  so the exit code and output are indistinguishable from a direct invocation.
  On deny it prints the reason to stderr and exits ``DENY_EXIT``. Any harness
  that can be configured to wrap commands through an executable can use this to
  enforce guard rules without a harness-specific hook adapter.

The engine ships two **bundled** guards — the universal ``git`` hygiene rules
that apply to every project:

1. **commit-trailer** — never let a ``git commit`` carry a ``Co-Authored-By:``
   trailer unless the repository's commit-attribution convention is
   ``co-authored-by`` (see :func:`resolve_commit_attribution` and
   ``docs/setup/commit-attribution.md``; the default is ``generated-by``).
2. **empty-rebase** — never force-push a branch that has no commits over its
   base (an empty push to a PR head auto-closes the PR and revokes write).

Domain-specific guards are **owned and contributed by the skills that need
them** via the discovery mechanism below — e.g. the ``mention`` and
``mark-ready`` guards live in ``skills/pr-management-triage/guards/`` and the
``security-language`` guard in ``skills/security-issue-fix/guards/``.

The hook fires on *every* ``Bash`` call, so this module is **stdlib-only** and
meant to be invoked directly as ``python3 .../agent_guard/__init__.py`` — never
through ``uv run`` — and returns in a few milliseconds for any command that is
not a guarded ``gh`` / ``git commit`` / ``git push`` (the fast path).

Some guards accept a visible, per-command inline env assignment so a
maintainer can consciously proceed (``MAGPIE_ALLOW_MENTIONS=1 gh pr comment …``).
Per-guard overrides are read from the command string itself (and from the
hook's own environment). The whole dispatcher is disabled by
``MAGPIE_GUARD_OFF=1``, which is read from the hook's own environment only — an
inline ``MAGPIE_GUARD_OFF=1`` in the command is ignored.

**Contributing guards.** Beyond the two bundled guards, any skill adds its own
deterministic guard **without re-wiring the hook**: drop an import-free ``*.py``
file that defines a module-level ``guard(ctx)`` returning a deny string or
``None`` into any discovered guard directory — see ``GuardContext`` and
``guards.d/no_verify_commit.py`` for the template. Three sources are discovered,
in this order: every dir in ``$MAGPIE_GUARD_DIRS``; every
``plugins/<plugin>/skills/<skill>/guards`` and ``skills/<skill>/guards`` in the
framework tree this file is running from, or, from a marketplace install, the
skill guards of the sibling family plugins; and the ``guards.d`` sibling of this
file. A skill therefore owns its guards in its
own directory and they take effect as soon as the framework is installed —
nothing collects, copies, or syncs them.
"""

import functools
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Collection
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, NamedTuple

# --------------------------------------------------------------------------- #
# Configuration / constants
# --------------------------------------------------------------------------- #

GLOBAL_OFF_ENV = "MAGPIE_GUARD_OFF"
READY_LABEL_ENV = "MAGPIE_READY_LABEL"
DEFAULT_READY_LABEL = "ready for maintainer review"

# Shell control operators that separate one simple command from the next.
SHELL_OPERATORS = frozenset({"&&", "||", "|", ";", "&", "|&"})

# A GitHub @mention: an `@` that is NOT part of an email address (so it is not
# preceded by a word char or a dot), followed by a login (or `org/team`).
# Logins are 1-39 chars, alphanumeric or single hyphens.
MENTION_RE = re.compile(r"(?<![\w.@])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:/[A-Za-z0-9._-]+)?)")

# Fenced code blocks and inline code spans — GitHub does not turn @mentions
# inside them into notifications, so we strip them before scanning.
_FENCED_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")

GUARD_TIMEOUT = 10  # seconds for any subprocess (gh / git) a guard shells out to.

# Commit attribution (docs/setup/commit-attribution.md): one small TOML file
# per layer, the project's committed and the contributor's gitignored.
ATTRIBUTION_FILE = "commit-attribution.toml"
ATTRIBUTION_CONVENTIONS = frozenset({"generated-by", "assisted-by", "co-authored-by", "none", "custom"})
ATTRIBUTION_CONTRIBUTOR_CHOICE = "contributor-choice"  # project file only
DEFAULT_ATTRIBUTION = "generated-by"


_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
# A redirection word: an optional fd (or `{name}`), the operator, and the
# target when written attached to it (`>file`, `2>&1`, `&>>log`, `<<<word`).
_REDIRECTION_RE = re.compile(
    r"(?:\d+|\{[A-Za-z_][A-Za-z0-9_]*\})?(?:&>>?|>&|<&|>>?\|?|<>|<<<|<)(?P<target>[^<>&|].*)?", re.DOTALL
)

# `env` options (GNU coreutils and BSD): flags without a value, long options
# whose value is optional (`--default-signal[=SIG]`), and — handled in
# `_env_inner` — `-u`/`--unset` and `-C`/`--chdir`, which take one. Any other
# option leaves the command unparsed, and refused. That includes
# `-S`/`--split-string`: env splits its string with its own escapes (`\_`,
# `\c`, `${VAR}`), which shlex does not reproduce, so the guards would see a
# different command from the one env runs.
_ENV_SHORT_FLAGS = frozenset("i0v")
_ENV_LONG_FLAGS = frozenset({"ignore-environment", "null", "debug", "list-signal-handling"})
_ENV_LONG_OPTIONAL = frozenset({"block-signal", "default-signal", "ignore-signal"})
# Wrappers unwrapped per segment before the command counts as unparsed. Each
# step consumes input, so only a crafted line ever reaches this.
_UNWRAP_LIMIT = 64
# `exec [-cl] [-a NAME]` (bash / zsh builtin): `a` takes a value.
_EXEC_FLAGS = frozenset("cl")
# `time` (the shell keyword's `-p`, and GNU / BSD /usr/bin/time): flags without
# a value, flags that take one, and the GNU long spellings of both.
_TIME_FLAGS = frozenset("ahlpqv")
_TIME_VALUE_FLAGS = frozenset({"f", "o"})
_TIME_LONG_FLAGS = frozenset({"append", "verbose", "portability", "quiet"})
_TIME_LONG_VALUE = frozenset({"format", "output"})
# Shells whose `-c <string>` is split and guarded like a command line of its
# own. One level only: a `-c` string inside a `-c` string that names a guarded
# head is refused rather than unwrapped again.
_SHELLS = frozenset({"bash", "sh", "zsh", "ksh", "dash"})
_SHELL_DEPTH = 1
# Short shell options that take a value (`-o pipefail`, bash's `-O extglob`),
# and the long options that do (`--rcfile FILE`); other long options are flags.
_SHELL_VALUE_FLAGS = frozenset("oO")
_SHELL_LONG_VALUE = frozenset({"rcfile", "init-file"})
# A guarded head anywhere in a command line, as a word: what makes a line that
# cannot be tokenised worth refusing rather than letting through.
_GUARDED_WORD_RE = re.compile(r"\b(?:git|gh)\b")
# Quoting bash removes from a word before running it (`g'i't`, `"g"h`, `g\it`,
# `g\<newline>it`, `$'g'h`).
_QUOTING_RE = re.compile(r"\\\n|\$(?=['\"])|['\"\\]")
# An expansion, a glob or a line continuation: on a line that cannot be
# tokenised it may build any word (`g$()it`, `$CMD`, `/usr/bin/gi?`,
# `g{i,}t`), so such a line is refused outright.
_EXPANSION_RE = re.compile(r"[$`*?\[{(]|\\\n")
# A command name the guards can trust to name itself: literal characters only,
# with an optional leading `~/`. Anything else may be expanded by the shell
# (`$CMD`, `/usr/bin/gi?`, zsh's `=git` and `g(i)t` globs), so the guards
# cannot see which command it resolves to.
_LITERAL_HEAD_RE = re.compile(
    r"(?:~(?=/|$))?[A-Za-z0-9_./+:@%,\\-]*" if os.name == "nt" else r"(?:~(?=/|$))?[A-Za-z0-9_./+:@%,-]*"
)


def _guarded_word(text: str) -> str | None:
    """For cloud CLIs and Docker require a command head, not just a mention."""
    stripped = _QUOTING_RE.sub("", text)
    match = _GUARDED_WORD_RE.search(stripped)
    if match:
        return match.group()
    lower = stripped.lower()
    if "docker" not in stripped and not any(name in lower for name in _CLOUD_HEADS):
        return None
    # Recover complete words up to a broken quote. An argument or filename
    # mentioning a provider or Docker must not turn an unrelated parse error into a denial.
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    words: list[str] = []
    while True:
        try:
            token = lexer.get_token()
        except ValueError:
            token = None
        if token and token[0] not in ";&|()\n":
            words.append(token)
            continue
        if words:
            seg = Segment(words, text)
            launch = _uv_launch(seg.argv)
            if launch and command_name(launch[2]).lower() in _CLOUD_HEADS:
                return launch[2]
            if seg.argv and (seg.argv[0].lower() in _CLOUD_HEADS or _credential_runner(seg.argv)):
                return seg.argv[0]
            if seg.argv and seg.argv[0] in _DOCKER_HEADS and _targets_gateway(seg):
                return seg.argv[0]
            words = []
        if token is None:
            return None


def _truthy(val: str | None) -> bool:
    return val not in (None, "", "0", "false", "False")


def _drop_redirections(args: list[str]) -> list[str]:
    """Remove the redirection words at the front of ``args``, in place.

    Bash takes a redirection out of a simple command wherever it stands, so a
    wrapper's options can have one between them (`env 2>/dev/null -i git …`).
    Each wrapper parser calls this before it reads an option, so it sees the
    words bash passes on. Where an option is expected this is safe even for a
    quoted word that only looks like a redirection (`env '>x' git …`, which
    runs `>x`): dropping it makes the guards read further, never less.
    """
    while args and (m := _REDIRECTION_RE.fullmatch(args[0])):
        del args[: 1 if m.group("target") else 2]
    return args


def _plain_value(args: list[str]) -> bool:
    """Whether ``args`` starts with a word an option can take as its value.

    Tokens carry no quoting, so a redirection-shaped word here is ambiguous:
    `env -u 2>/dev/null NAME git …` puts a redirection before the value, while
    `env -u '>x' git …` makes `>x` the value. Reading the wrong one shifts the
    command by a word, so the wrapper counts as unparsed and is refused.
    """
    return bool(args) and not _REDIRECTION_RE.fullmatch(args[0])


def _exec_inner(args: list[str]) -> list[str] | None:
    """The command ``exec`` runs; None on an option bash / zsh ``exec`` lacks."""
    args = list(args)
    while _drop_redirections(args) and args[0].startswith("-") and args[0] != "-":
        tok = args.pop(0)
        if tok == "--":
            break
        letters = tok[1:]
        for pos, ch in enumerate(letters):
            if ch in _EXEC_FLAGS:
                continue
            if ch == "a":
                if not letters[pos + 1 :]:
                    if not _plain_value(args):
                        return None
                    args.pop(0)
                break
            return None
    return args


def _nohup_inner(args: list[str]) -> list[str] | None:
    """The command ``nohup`` runs; ``[]`` for ``--help`` / ``--version``."""
    args = _drop_redirections(list(args))
    if args[:1] == ["--"]:
        return args[1:]
    if args[:1] in (["--help"], ["--version"]):
        return []
    if args and args[0].startswith("-") and args[0] != "-":
        return None
    return args


def _time_inner(args: list[str]) -> list[str] | None:
    """The command ``time`` runs; None on an option neither the shell keyword
    nor GNU / BSD ``time`` documents."""
    args = list(args)
    while _drop_redirections(args) and args[0].startswith("-") and args[0] != "-":
        tok = args.pop(0)
        if tok == "--":
            break
        if tok.startswith("--"):
            name, eq, _ = tok[2:].partition("=")
            if name in _TIME_LONG_FLAGS:
                continue
            if name in _TIME_LONG_VALUE:
                if not eq:
                    if not _plain_value(args):
                        return None
                    args.pop(0)
                continue
            return None
        letters = tok[1:]
        for pos, ch in enumerate(letters):
            if ch in _TIME_FLAGS:
                continue
            if ch in _TIME_VALUE_FLAGS:
                if not letters[pos + 1 :]:
                    if not _plain_value(args):
                        return None
                    args.pop(0)
                break
            return None
    return args


class _Options:
    """The options of a wrapper command that runs its operand as a command,
    read the way getopt reads them: short flags may be combined (``-vs9``), a
    short value may be attached (``-oL``) or the next word, a long value may be
    ``=``-joined or the next word, and an optional value only ever attached."""

    def __init__(
        self,
        flags: str = "",
        values: str = "",
        optional: str = "",
        long_flags: frozenset[str] = frozenset(),
        long_values: frozenset[str] = frozenset(),
        long_optional: frozenset[str] = frozenset(),
        numeric: bool = False,
        operands: int = 0,
    ) -> None:
        self.flags, self.values, self.optional = flags, values, optional
        self.long_flags, self.long_values = long_flags, long_values
        self.long_optional = long_optional
        #: whether a bare number is an option (`nice -10 cmd`)
        self.numeric = numeric
        #: operands read before the command (`timeout 5 cmd`)
        self.operands = operands

    def inner(self, args: list[str]) -> list[str] | None:
        """The command these options leave in ``args``; ``[]`` for ``--help`` /
        ``--version``; None on an option the wrapper does not document."""
        args = list(args)
        while _drop_redirections(args) and args[0].startswith("-") and args[0] != "-":
            tok = args.pop(0)
            if tok == "--":
                break
            if tok in ("--help", "--version"):
                return []
            if tok.startswith("--"):
                name, eq, _ = tok[2:].partition("=")
                if name in self.long_optional or (name in self.long_flags and not eq):
                    continue
                if name not in self.long_values:
                    return None
                if not eq:
                    if not _plain_value(args):
                        return None
                    args.pop(0)
                continue
            if self.numeric and re.fullmatch(r"-[+-]?\d+", tok):
                continue
            letters = tok[1:]
            for pos, ch in enumerate(letters):
                if ch in self.flags:
                    continue
                if ch in self.values:
                    if not letters[pos + 1 :]:
                        if not _plain_value(args):
                            return None
                        args.pop(0)
                    break
                if ch in self.optional:
                    break
                return None
        for _ in range(self.operands):
            if not args:
                return []  # `timeout` alone: no command is named
            if not _plain_value(args):
                return None
            args.pop(0)
        return args


# Wrappers that run their operand as the command (GNU coreutils, findutils and
# util-linux, and the BSD spellings), with the options each documents.
_WRAPPER_OPTIONS = {
    "nice": _Options(values="n", long_values=frozenset({"adjustment"}), numeric=True),
    "timeout": _Options(
        flags="v",
        values="sk",
        long_flags=frozenset({"foreground", "preserve-status", "verbose"}),
        long_values=frozenset({"signal", "kill-after"}),
        operands=1,
    ),
    "xargs": _Options(
        flags="0oprtx",
        values="adEILJnPRSs",
        optional="eil",
        long_flags=frozenset(
            {"null", "no-run-if-empty", "verbose", "interactive", "exit", "open-tty", "show-limits"}
        ),
        long_values=frozenset(
            {"arg-file", "delimiter", "max-args", "max-procs", "max-chars", "process-slot-var"}
        ),
        long_optional=frozenset({"eof", "replace", "max-lines"}),
    ),
    "stdbuf": _Options(values="ioe", long_values=frozenset({"input", "output", "error"})),
    "setsid": _Options(flags="cfw", long_flags=frozenset({"ctty", "fork", "wait"})),
    "builtin": _Options(),
}


class Segment:
    """One simple command from a (possibly compound) shell line.

    ``argv`` has leading ``NAME=value`` env assignments stripped into ``env``;
    ``raw`` is a reconstruction of this segment's own tokens only (used for
    substring scans that survive heredocs, e.g. the Co-Authored-By trailer).
    """

    def __init__(self, tokens: list[str], raw: str, command: str = "") -> None:
        self.env: dict[str, str] = {}
        #: True when ``env -i`` / ``--ignore-environment`` cleared inherited env.
        self.env_cleared = False
        #: Variable names removed from inherited env by ``env -u NAME``.
        self.unset_env: set[str] = set()
        #: Effective ``SSH_AUTH_SOCK`` state established by prior commands in
        #: the same shell (``"cleared"``, ``"set"``, or ``None`` for inherited).
        self.ssh_auth_sock_state: str | None = None
        #: Effective ``DOCKER_BUILDKIT`` state established by prior commands in
        #: the same shell (``"classic"``, ``"buildkit"``, or ``None`` for inherited).
        self.docker_buildkit_state: str | None = None
        #: True when an `env` / `command` wrapper was looked through. Sandbox
        #: exclusions match a command line by its start, so a wrapped excluded
        #: command runs sandboxed even when the command itself is spelled right.
        self.wrapped = False
        #: True when a wrapper could not be parsed; `dispatch` refuses the line.
        self.unparsed = False
        #: True when the line (or a shell `-c` string in it) could not be
        #: tokenised and names a guarded head; `dispatch` refuses the line.
        self.untokenised = False
        self.parse_head: str | None = None
        argv = self._take_assignments(tokens)
        for _ in range(_UNWRAP_LIMIT):
            before = argv
            argv = self._unwrap(argv)
            while argv and (m := _REDIRECTION_RE.fullmatch(argv[0])):
                # a wrapper's own redirections (`exec 3>&1`, `nohup >log env git …`)
                argv = argv[1 if m.group("target") else 2 :]
            if argv == before or self.unparsed:
                break
        else:
            # wrappers and redirections nested past the limit: never a way past the guards
            self.unparsed = True
        #: The command head as written (`~/.claude/scripts/x.sh`, `/usr/bin/git`),
        #: for the rules that care how a command is spelled, not just its name.
        self.head = argv[0] if argv else ""
        # Normalise the command head to its name so a path-qualified invocation
        # (`/usr/bin/git`, `./git`, `C:\Git\cmd\git.exe`) is guarded identically
        # to the bare name. Guard rules only inspect argv[0] as a command *name*;
        # the real execution path is untouched (exec_main hands the original
        # argv to os.execvp).
        if argv:
            argv[0] = command_name(argv[0])
            argv = _package_runner_target(argv) or argv
        if argv[:1] == ["git"]:
            # `git -c alias.ci=commit ci …` runs `git commit …`
            expanded = _git_alias_expansion(argv)
            if expanded is None:
                self.unparsed = True
            else:
                argv = expanded
        self.argv: list[str] = argv
        self.raw = raw
        #: The whole command line as written, before tokenising: the one place
        #: quoting is still visible (a quoted `~` is not expanded by the shell).
        self.command = command

    def _take_assignments(self, tokens: list[str]) -> list[str]:
        """Strip leading ``NAME=value`` assignments into ``env``, and leading
        redirections (``>/dev/null git …``, ``2>&1 git …``), which bash allows
        before the command name too."""
        i = 0
        while i < len(tokens):
            if _ASSIGNMENT_RE.fullmatch(tokens[i]):
                name, _, value = tokens[i].partition("=")
                self.env[name] = value
                self.unset_env.discard(name)
                i += 1
            elif m := _REDIRECTION_RE.fullmatch(tokens[i]):
                # `> file` takes the next word as its target; `>file`, `2>&1` do not
                i += 1 if m.group("target") else 2
            else:
                break
        return tokens[i:]

    def _unwrap(self, argv: list[str]) -> list[str]:
        """Look through prefix wrappers that run their argument as the command:
        ``env [options] [NAME=value…] cmd …`` (its assignments join ``env``, so
        an inline override still counts), ``command [-p] cmd …``,
        ``exec [-cl] [-a NAME] cmd …``, ``nohup cmd …``, ``time [options] cmd …``,
        and the wrappers in ``_WRAPPER_OPTIONS`` (``nice``, ``timeout``,
        ``xargs``, ``stdbuf``, ``setsid``, ``builtin``).
        A shell's ``-c <string>`` is not a prefix: :func:`split_segments` splits
        the string into segments of its own.

        Unwrapping runs until no wrapper is left — every step consumes input, so
        it ends — and anything it cannot parse sets ``unparsed``, which
        ``dispatch`` refuses: a wrapper is never a way past the guards.
        """
        steps = 0
        while argv:
            steps += 1
            if steps > _UNWRAP_LIMIT:
                self.unparsed = True
                return argv
            head = os.path.basename(argv[0])
            if head == "env":
                inner = self._env_inner(argv[1:])
                if inner is None:
                    self.unparsed = True
                    return argv
                self.wrapped = True
                argv = inner
            elif head == "command":
                rest = argv[1:]
                while _drop_redirections(rest) and rest[0].startswith("-") and rest[0] != "-":
                    flag = rest.pop(0)
                    if flag == "--":
                        break
                    letters = flag[1:]
                    if any(ch in "vV" for ch in letters):
                        return argv  # `command -v x`: a lookup, not an execution
                    if any(ch != "p" for ch in letters):
                        self.unparsed = True
                        return argv
                self.wrapped = True
                argv = rest
            elif head in ("exec", "nohup", "time"):
                inner = {"exec": _exec_inner, "nohup": _nohup_inner, "time": _time_inner}[head](argv[1:])
                if inner is None:
                    self.unparsed = True
                    return argv
                if head == "time":
                    # the shell keyword times a pipeline, which may open with
                    # assignments: `time FOO=1 git commit …`
                    inner = self._take_assignments(inner)
                if not inner:
                    return argv  # `exec` alone, `nohup --help`: nothing is run
                self.wrapped = True
                argv = inner
            elif head in _WRAPPER_OPTIONS:
                inner = _WRAPPER_OPTIONS[head].inner(argv[1:])
                if inner is None:
                    self.unparsed = True
                    return argv
                if not inner:
                    return argv  # `nice` alone, `timeout --help`: no command is named
                self.wrapped = True
                argv = inner
            else:
                return argv
        return argv

    def _env_inner(self, args: list[str]) -> list[str] | None:
        """The command ``env`` runs, after its options and assignments; None
        when an option is not one GNU / BSD ``env`` documents, or is ``-S``."""
        args = list(args)
        while _drop_redirections(args):
            tok = args[0]
            if tok == "--":
                args.pop(0)
                break
            if tok.startswith("--"):
                name, eq, val = tok[2:].partition("=")
                if name in _ENV_LONG_FLAGS or name in _ENV_LONG_OPTIONAL:
                    if name == "ignore-environment":
                        self.env_cleared = True
                        self.env.clear()
                        self.unset_env.clear()
                    args.pop(0)
                    continue
                if name in ("unset", "chdir"):
                    args.pop(0)
                    if not eq:
                        if not _plain_value(args):
                            return None
                        val = args.pop(0)
                    if name == "unset":
                        self.unset_env.add(val)
                        self.env.pop(val, None)
                    continue
                return None
            if tok.startswith("-") and tok != "-":
                args.pop(0)
                letters = tok[1:]
                for pos, ch in enumerate(letters):
                    if ch in _ENV_SHORT_FLAGS:
                        if ch == "i":
                            self.env_cleared = True
                            self.env.clear()
                            self.unset_env.clear()
                        continue
                    if ch in "uC":
                        if not letters[pos + 1 :]:
                            if not _plain_value(args):
                                return None
                            val = args.pop(0)
                        else:
                            val = letters[pos + 1 :]
                        if ch == "u":
                            self.unset_env.add(val)
                            self.env.pop(val, None)
                        break
                    return None
                continue
            break
        return self._take_assignments(args)

    def override(self, *names: str) -> bool:
        """True if any of ``names`` is set truthy, either as an inline env
        assignment on this segment or in the hook's own environment, or if the
        global off switch is set truthy in the hook's own environment.

        The global switch is never taken from the command: it turns every guard
        off at once, so it belongs to whoever starts the agent, not to a line
        the agent writes."""
        if _truthy(os.environ.get(GLOBAL_OFF_ENV)):
            return True
        return any(_truthy(self.env.get(name, os.environ.get(name))) for name in names)


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #


# Characters that end a shell word, and after which a `#` starts a comment.
_SHELL_META = frozenset(" \t;&|()<>")
# Arithmetic and parameter expansion, inside which `<<` is a shift.
_ARITHMETIC_OPENERS = ("$((", "((", "$[", "${")
# Command substitution, which bash still runs inside the body of a heredoc
# whose delimiter is unquoted.
_SUBSTITUTION_RE = re.compile(r"\$\(|`")
# One heredoc a line opens: (delimiter, strip_tabs, quoted).
_Heredoc = tuple[str, bool, bool]


def _heredoc_word(line: str, i: int) -> tuple[str, bool, int] | None:
    """The heredoc delimiter starting at ``line[i]``, as bash reads it: the
    whole word up to the next metacharacter, after quote removal. Returns
    ``(delimiter, quoted, end)``, or None for a word this parser does not
    reproduce (empty, unclosed, or holding an expansion)."""
    word: list[str] = []
    quoted = False
    n = len(line)
    while i < n and line[i] not in _SHELL_META:
        ch = line[i]
        if ch == "\\":
            if i + 1 >= n:
                return None
            word.append(line[i + 1])
            i += 2
        elif ch in "'\"":
            end = line.find(ch, i + 1)
            if end < 0 or (ch == '"' and "\\" in line[i + 1 : end]):
                return None
            word.append(line[i + 1 : end])
            i = end + 1
        elif ch in "$`":
            return None
        else:
            word.append(ch)
            i += 1
            continue
        quoted = True
    if not word:
        return None
    return "".join(word), quoted, i


def _heredocs_opened(line: str, quote: str | None) -> tuple[list[_Heredoc], str | None, str] | None:
    """The heredocs ``line`` opens, the quote still open at its end, and
    ``line`` without its heredoc operators.

    ``quote`` is the quote open when ``line`` starts (``'``, ``"``, ``$'`` or
    None). A ``<<`` inside quotes or a ``#`` comment opens no heredoc: bash
    reads the lines after it as commands. None when the line has a ``<<``
    this parser cannot place: inside arithmetic or a parameter expansion, or
    before a delimiter it does not reproduce."""
    found: list[_Heredoc] = []
    rest: list[str] = []
    i = kept = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote == "'":
            if ch == "'":
                quote = None
        elif quote in ('"', "$'"):
            if ch == "\\":
                i += 1
            elif ch == quote[-1]:
                quote = None
        elif ch == "\\":
            i += 1
        elif ch in "'\"":
            quote = ch
        elif line.startswith("$'", i):
            quote = "$'"
            i += 1
        elif ch == "#" and (i == 0 or line[i - 1] in _SHELL_META):
            break
        elif line.startswith(_ARITHMETIC_OPENERS, i) and "<<" in line[i:]:
            return None
        elif line.startswith("<<<", i):
            i += 3
            continue
        elif line.startswith("<<", i):
            start = i
            i += 2
            strip_tabs = line.startswith("-", i)
            if strip_tabs:
                i += 1
            while i < n and line[i] in " \t":
                i += 1
            word = _heredoc_word(line, i)
            if word is None:
                return None
            delim, quoted, i = word
            found.append((delim, strip_tabs, quoted))
            rest.append(line[kept:start])
            kept = i
            continue
        i += 1
    rest.append(line[kept:])
    return found, quote, " ".join(rest)


# Commands that only store what a heredoc feeds them. A body naming a guarded
# head is stripped only in the narrowest shape known to be data: the
# introducing line starts a command and is one of these, exactly, with plain
# file arguments and redirections, and the rest of the command has nothing
# that could run the output or redefine the sink. Anything else may run the
# body, so the command is kept whole.
_HEREDOC_DATA_SINKS = frozenset({"cat", "tee", "/bin/cat", "/usr/bin/cat"})
_SINK_ARG_RE = re.compile(r"(?:>>?)?[\w./~+-]*")
# Line endings that carry the command on to the next line.
_CONTINUED_RE = re.compile(r"(?:\\|\||&&)\s*$")
# In the command without its heredoc bodies: an expansion, a substitution, a
# subshell, group or function, or an alias. Any of these rules out stripping a
# body that names a guarded head, since the sink's output may be run or the
# sink may not be `cat`.
_SINK_DEFEATED_RE = re.compile(r"[$`(){}]|\balias\b")
# The same, for a word that can run a file or redefine a command, anywhere in
# the command after quote and backslash removal (`xargs e'v'al`, `env . s`).
_SINK_DEFEATING_WORD_RE = re.compile(r"(?<![\w./-])(?:eval|source|hash|enable|\.)(?![\w./-])")
_QUOTE_CHARS_RE = re.compile(r"['\"\\]")


def _sink_defeated(stripped: str) -> bool:
    """Whether ``stripped`` (a command without its heredoc bodies) could run a
    sink's output or redefine the sink (see ``_SINK_DEFEATED_RE``)."""
    if _SINK_DEFEATED_RE.search(stripped):
        return True
    return bool(_SINK_DEFEATING_WORD_RE.search(_QUOTE_CHARS_RE.sub("", stripped)))


def _is_data_sink(intro: str, previous: str | None) -> bool:
    """Whether ``intro``, without its heredoc operators, is a bare ``cat`` /
    ``tee`` with only plain words and ``>`` / ``>>`` redirections after it,
    starting a command rather than continuing ``previous``."""
    if previous is not None and _CONTINUED_RE.search(previous):
        return False
    words = intro.split()
    if not words or words[0] not in _HEREDOC_DATA_SINKS:
        return False
    return all(_SINK_ARG_RE.fullmatch(word) for word in words[1:])


def _strip_heredoc_bodies(command: str) -> str:
    """``command`` with each heredoc's body and closing delimiter line removed,
    so text that is only fed to a command's stdin is not read as shell syntax.

    ``command`` comes back unchanged when a heredoc is never closed, when a
    ``<<`` cannot be placed (see :func:`_heredocs_opened`), when a line
    outside a body ends in a backslash (bash joins it with the next, so line
    starts and comments are no longer where this reader sees them), or when a body
    naming ``git`` / ``gh`` may run: fed to anything but a bare ``cat`` /
    ``tee``, holding a command substitution under an unquoted delimiter,
    which bash expands, in a command whose other lines could run the sink's
    output (see :func:`_sink_defeated`), or next to any heredoc that is not a
    sink: its body is stripped too, and may redefine the sink."""
    out: list[str] = []
    pending: list[_Heredoc] = []
    quote: str | None = None
    sink = False
    guarded = False
    all_sinks = True
    body: list[str] = []
    for line in command.split("\n"):
        if pending:
            delim, strip_tabs, quoted = pending[0]
            if (line.lstrip("\t") if strip_tabs else line) == delim:
                pending.pop(0)
                text = "\n".join(body)
                all_sinks = all_sinks and sink
                if _guarded_word(text):
                    expands = not quoted and _SUBSTITUTION_RE.search(text)
                    if expands or not sink:
                        return command
                    guarded = True
                body = []
            else:
                body.append(line)
            continue
        if line.rstrip().endswith("\\"):
            # a continued line: bash joins it with the next one, so a `#` at
            # the start of that line may sit mid-word and a heredoc body
            # starts after the logical line ends; this reader follows neither
            return command
        previous = out[-1] if out else None
        out.append(line)
        opened = _heredocs_opened(line, quote)
        if opened is None:
            return command
        pending, quote, rest = opened
        sink = _is_data_sink(rest, previous)
    if pending:
        return command
    stripped = "\n".join(out)
    if guarded and (not all_sinks or _sink_defeated(stripped)):
        return command
    return stripped


# Reserved words bash recognises at the start of a command; the command that
# follows one (`if git push; then …`, `{ git push; }`, `! git push`) is the one
# that runs.
_RESERVED_WORDS = frozenset(
    {"!", "{", "}", "if", "then", "else", "elif", "fi", "while", "until", "do", "done"}
    | {"case", "esac", "for", "select", "function"}
)
# Nesting of substitutions, subshells and groups the lexer follows; a deeper
# command line is not tokenised (and is refused when it names a guarded head).
_LEX_DEPTH = 32


class _Command:
    """One simple command as :class:`_Lexer` reads it: its words, and the
    bodies of the heredocs it opens (data on its stdin, kept for the scans of
    ``Segment.raw``)."""

    __slots__ = ("bodies", "next_sep", "sep", "tokens", "top_level")

    def __init__(self) -> None:
        self.tokens: list[str] = []
        self.bodies: list[str] = []
        self.top_level: bool = False
        self.sep: str = ""
        self.next_sep: str = ""


class _Lexer:
    """Split a command line into simple commands the way bash reads it.

    Words are read with bash's quoting (``'…'``, ``"…"``, ``$'…'``,
    backslashes, line continuations) and ``#`` comments at the start of a
    word. A command ends at a newline or an unquoted control operator (``;``,
    ``&``, ``|``, ``&&``, ``||``, ``|&``, ``;;``), whether or not spaces
    surround it; ``>&`` / ``<&`` / ``&>`` / ``>|`` stay inside the redirection
    word. A subshell ``( … )``, a command substitution ``$( … )`` / backticks,
    a process substitution ``<( … )`` / ``>( … )``, and the contents of
    ``$(( … ))``, ``$[ … ]`` and ``${ … }`` are read as commands of their own,
    since bash runs them. A heredoc's body (the lines after its operator's
    line, up to the delimiter) is data on the command's stdin, with two
    exceptions: substitutions in a body whose delimiter is unquoted, which
    bash expands, and a body naming ``git`` / ``gh`` that may be run (``run_bodies``,
    or a command that is not a bare ``cat`` / ``tee``), which is read as
    commands too. Raises ValueError on input it cannot read like bash."""

    def __init__(self, text: str, run_bodies: bool, heredocs: bool = True) -> None:
        self.text = text
        self.n = len(text)
        self.run_bodies = run_bodies
        self.heredocs = heredocs
        self.commands: list[_Command] = []

    def run(self, depth: int = 0) -> list[_Command]:
        self.parse(0, None, depth)
        return self.commands

    def _sub(self, text: str, depth: int, heredocs: bool = True) -> None:
        """Read ``text`` as a command line of its own, at ``depth``."""
        self.commands.extend(_Lexer(text, self.run_bodies, heredocs).run(depth))

    def parse(self, i: int, closer: str | None, depth: int) -> int:
        """Read commands from ``text[i]`` to the end, or past the ``)`` that
        closes a construct when ``closer`` is set; return the index after it."""
        if depth > _LEX_DEPTH:
            raise ValueError("nested too deeply")
        text, n = self.text, self.n
        cur = _Command()
        word: list[str] | None = None
        word_start = 0
        # whether the last character read was an unquoted, unescaped `>` / `<`
        redirect = False
        pending: list[tuple[str, bool, bool, _Command]] = []
        last_top: _Command | None = None
        next_sep = ""
        # Open `case` statements, innermost last: what each expects next
        # ("subject", "in", "pattern" or "body") and, while reading a pattern
        # list, where in `cur.tokens` the patterns start. The subject and the
        # patterns are words, not a command: they are dropped at the
        # pattern list's `)`. Their substitutions are read as commands as always.
        cases: list[list] = []

        def add(piece: str) -> None:
            nonlocal word, word_start
            if word is None:
                word, word_start = [], i
            word.append(piece)

        def flush(sep_after: str = "") -> None:
            nonlocal cur, last_top, next_sep
            if cur.tokens or cur.bodies:
                is_top = depth == 0 and closer is None and not cases
                cur.top_level = is_top
                cur.sep = next_sep if is_top else ""
                if is_top:
                    last_top = cur
                    next_sep = ""
                self.commands.append(cur)
                cur = _Command()
            if sep_after and depth == 0 and closer is None and not cases:
                if last_top is not None and not last_top.next_sep:
                    last_top.next_sep = sep_after
                next_sep = sep_after

        def end_word() -> None:
            nonlocal word
            if word is None:
                return
            tok, source = "".join(word), text[word_start:i]
            word = None
            if source == "{" and _group_opens(cur.tokens):
                # a group in command position (`{ git push; }`, `function f {`)
                flush()
                return
            if source == "}" and not cur.tokens:
                # a group's closer, right after a control operator or newline
                return
            if source == "case" and closer is not None:
                # a `case` pattern's `)` would close this construct early
                raise ValueError("`case` inside a substitution or subshell")
            state = cases[-1][0] if cases else None
            in_command_position = all(t in _RESERVED_WORDS for t in cur.tokens)
            if state == "subject":
                cases[-1][0] = "in"
            elif state == "in":
                if source != "in":
                    raise ValueError("a `case` this parser does not read")
                cases[-1] = ["pattern", len(cur.tokens) + 1]
            elif source == "esac" and (
                (state == "pattern" and len(cur.tokens) == cases[-1][1])
                or (state == "body" and in_command_position)
            ):
                if state == "pattern":
                    # `case WORD in esac`: the header is no command either
                    del cur.tokens[:]
                cases.pop()
            elif source == "case" and state != "pattern" and in_command_position:
                cases.append(["subject", 0])
            cur.tokens.append(tok)

        def end_command(sep_after: str = "") -> None:
            end_word()
            flush(sep_after)

        while i < n:
            c = text[i]
            after_redirect, redirect = redirect, False
            if cases and (c in ");\n" or (c == "|" and not after_redirect)):
                # end the word first: an `esac` there closes its `case`
                # before the operator is read
                end_word()
            if c == ")" and cases and cases[-1][0] == "pattern":
                # the end of a `case` pattern list: its words (and the
                # `case WORD in` before the first one) are no command
                end_word()
                cur = _Command()
                cases[-1][0] = "body"
                i += 1
                continue
            if c == ")":
                end_command()
                if closer == ")":
                    if pending:
                        raise ValueError("heredoc left open in a substitution")
                    return i + 1
                # a `case` pattern (`a) git push;;`): the command follows it
                i += 1
                continue
            if c in " \t":
                end_word()
                i += 1
                continue
            if c == "\n" and cases and cases[-1][0] != "body":
                # `case WORD in` and a pattern list may span lines
                end_word()
                i += 1
                if pending:
                    i = self._bodies(i, pending, depth)
                    pending = []
                continue
            if c == "\n":
                end_command("\n")
                i += 1
                if pending:
                    i = self._bodies(i, pending, depth)
                    pending = []
                continue
            if c == "#" and word is None:
                nl = text.find("\n", i)
                i = n if nl < 0 else nl
                continue
            if c == "\\":
                if i + 1 >= n:
                    raise ValueError("no escaped character")
                if text[i + 1] != "\n":
                    add(text[i + 1])
                i += 2
                continue
            if c == "'":
                end = text.find("'", i + 1)
                if end < 0:
                    raise ValueError("no closing quotation")
                add(text[i + 1 : end])
                i = end + 1
                continue
            if text.startswith("$'", i):
                decoded, end = _ansi_c_string(text, i + 2)
                add(decoded)
                i = end
                continue
            if c == '"' or text.startswith('$"', i):
                add("")
                assert word is not None
                i = self._double(i + (2 if c == "$" else 1), word, depth)
                continue
            if c == "$" or c == "`" or (c in "<>" and text.startswith("(", i + 1)):
                start = i
                end = self._expansion(i, depth)
                if end > start:
                    add(text[start:end])
                    i = end
                    continue
            if self.heredocs and text.startswith("<<", i) and not text.startswith("<<<", i):
                end_word()
                j = i + 2
                strip_tabs = text.startswith("-", j)
                if strip_tabs:
                    j += 1
                while j < n and text[j] in " \t":
                    j += 1
                nl = text.find("\n", j)
                found = _heredoc_word(text if nl < 0 else text[:nl], j)
                if found is None:
                    raise ValueError("a heredoc delimiter this parser does not read")
                delim, quoted, i = found
                cur.tokens.append("<<" + ("-" if strip_tabs else "") + delim)
                pending.append((delim, strip_tabs, quoted, cur))
                continue
            if text.startswith("<<<", i):
                add("<<<")
                i += 3
                continue
            if cases and cases[-1][0] == "body" and text.startswith((";;", ";&"), i):
                # the end of a `case` clause: a pattern list follows
                end_command()
                cases[-1] = ["pattern", 0]
                i += 3 if text.startswith(";;&", i) else 2
                continue
            if c == "|" and cases and cases[-1][0] == "pattern":
                # `a|b)`: one pattern list, not a pipeline
                end_word()
                i += 1
                continue
            if c in ";&|":
                # `>&` / `<&` / `>|` / `&>` stay inside the redirection word
                if (c == "&" and (after_redirect or text.startswith(">", i + 1))) or (
                    c == "|" and after_redirect and text[i - 1] == ">"
                ):
                    add(c)
                    i += 1
                    continue
                op = text[i : i + 2] if text.startswith(("&&", "||", "|&"), i) else c
                end_command(op)
                i += len(op)
                continue
            if (
                c == "("
                and word is None
                and cases
                and cases[-1][0] == "pattern"
                and len(cur.tokens) == cases[-1][1]
            ):
                # `(a) …`: the optional `(` before a pattern list
                i += 1
                continue
            if c == "(":
                if word is not None and not text.startswith(")", i + 1) and not "".join(word).endswith("="):
                    # mid-word `(` (`g(i)t`): a syntax error in bash, a glob
                    # group in zsh; `name()` and `arr=(…)` aside
                    raise ValueError("`(` inside a word")
                end_command()
                i = self.parse(i + 1, ")", depth + 1)
                continue
            add(c)
            redirect = c in "<>"
            i += 1
        end_command()
        if closer is not None:
            raise ValueError("unbalanced `(`")
        if cases:
            raise ValueError("a `case` without its `esac`")
        if pending:
            # bash reads a heredoc never closed as running to the end
            self._bodies(n, pending, depth)
        return i

    def _expansion(self, i: int, depth: int) -> int:
        """Read the substitution or expansion at ``text[i]`` (``$( … )``,
        backticks, ``<( … )``, ``$(( … ))``, ``$[ … ]``, ``${ … }``) and
        return the index after it, or ``i`` when there is none."""
        text = self.text
        if text.startswith("$((", i):
            end = _closing(text, i + 3, "(", ")", 2)
            self._sub(text[i + 3 : end - 2], depth + 1, heredocs=False)
            return end
        if text.startswith("$[", i):
            end = _closing(text, i + 2, "[", "]", 1)
            self._sub(text[i + 2 : end - 1], depth + 1, heredocs=False)
            return end
        if text.startswith("${", i):
            end = _closing(text, i + 2, "{", "}", 1)
            self._sub(text[i + 2 : end - 1], depth + 1, heredocs=False)
            return end
        if text.startswith(("$(", "<(", ">("), i):
            return self.parse(i + 2, ")", depth + 1)
        if text[i] == "`":
            end = _backtick_end(text, i + 1)
            self._sub(_unescape_backticks(text[i + 1 : end]), depth + 1)
            return end + 1
        return i

    def _double(self, i: int, word: list[str], depth: int) -> int:
        """Read a double-quoted string from ``text[i]`` into ``word``; return
        the index after its closing quote."""
        text, n = self.text, self.n
        while i < n:
            c = text[i]
            if c == '"':
                return i + 1
            if c == "\\" and i + 1 < n:
                nx = text[i + 1]
                if nx != "\n":
                    word.append(nx if nx in '$`"\\' else "\\" + nx)
                i += 2
                continue
            if c in "$`":
                start = i
                i = self._expansion(i, depth)
                if i > start:
                    word.append(text[start:i])
                    continue
            word.append(c)
            i += 1
        raise ValueError("no closing quotation")

    def _bodies(self, i: int, pending: list[tuple[str, bool, bool, _Command]], depth: int) -> int:
        """Read the bodies of ``pending`` heredocs from ``text[i]``, one after
        another; return the index after the last delimiter line."""
        text, n = self.text, self.n
        for delim, strip_tabs, quoted, target in pending:
            lines: list[str] = []
            while i < n:
                nl = text.find("\n", i)
                line = text[i:] if nl < 0 else text[i:nl]
                i = n if nl < 0 else nl + 1
                if (line.lstrip("\t") if strip_tabs else line) == delim:
                    break
                lines.append(line)
            body = "\n".join(lines)
            target.bodies.append(body)
            if not quoted:
                self._body_substitutions(body, depth)
            if _guarded_word(body) and (self.run_bodies or not _is_sink_command(target)):
                self._sub(body, depth + 1)
        return i

    def _body_substitutions(self, body: str, depth: int) -> None:
        """Read the substitutions bash expands in a heredoc body whose
        delimiter is unquoted; quotes there are plain text."""
        lexer = _Lexer(body, self.run_bodies)
        i = 0
        while i < len(body):
            if body[i] == "\\":
                i += 2
                continue
            if body[i] in "$`":
                end = lexer._expansion(i, depth + 1)
                if end > i:
                    i = end
                    continue
            i += 1
        self.commands.extend(lexer.commands)


# bash's `$'…'` escapes that stand for one fixed character.
_ANSI_C_SIMPLE = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}
# `\nnn` (octal), `\xHH`, `\uHHHH` and `\UHHHHHHHH`: digits the escape takes.
_ANSI_C_NUMERIC = {
    "x": (re.compile(r"[0-9A-Fa-f]{1,2}"), 16),
    "u": (re.compile(r"[0-9A-Fa-f]{1,4}"), 16),
    "U": (re.compile(r"[0-9A-Fa-f]{1,8}"), 16),
}
_ANSI_C_OCTAL = re.compile(r"[0-7]{1,3}")


def _group_opens(tokens: list[str]) -> bool:
    """Whether a ``{`` read after ``tokens`` opens a group: in command position
    (only reserved words before it), or as a function's body after
    ``function name`` (``name()`` already ended its command at the ``(``).
    ``time`` (with ``-p`` / ``--``) and ``coproc`` (with an optional name) keep
    command position, as in ``time -p { git push; }`` and ``coproc c { … }``."""
    i, n = 0, len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "function":
            return i == n - 2
        if tok == "time":
            i += 1
            while i < n and tokens[i] in ("-p", "--"):
                i += 1
        elif tok == "coproc":
            # `coproc NAME { … }`: the name is the only word before the group
            return n - (i + 1) <= 1
        elif tok in _RESERVED_WORDS:
            i += 1
        else:
            return False
    return True


def _ansi_c_string(text: str, i: int) -> tuple[str, int]:
    """Decode the ``$'…'`` string whose text starts at ``text[i]`` as bash
    does; return it and the index after its closing quote. Raises ValueError
    on ``\\c`` (a control character, which also ends the string's value in
    some bash versions), on an escape decoding to NUL (bash truncates the word
    there) and on an unclosed string."""
    out: list[str] = []
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            decoded = "".join(out)
            if "\x00" in decoded:
                raise ValueError("a NUL in a $'…' string")
            return decoded, i + 1
        if c != "\\":
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            break
        esc = text[i + 1]
        if esc in _ANSI_C_SIMPLE:
            out.append(_ANSI_C_SIMPLE[esc])
            i += 2
        elif esc in _ANSI_C_NUMERIC:
            pattern, base = _ANSI_C_NUMERIC[esc]
            m = pattern.match(text, i + 2)
            if m is None:
                out.append("\\" + esc)
                i += 2
            else:
                out.append(chr(int(m.group(), base)))
                i = m.end()
        elif m := _ANSI_C_OCTAL.match(text, i + 1):
            out.append(chr(int(m.group(), 8) & 0xFF))
            i = m.end()
        elif esc == "c":
            raise ValueError("`\\c` in a $'…' string")
        else:
            out.append("\\" + esc)
            i += 2
    raise ValueError("no closing quotation")


def _closing(text: str, i: int, opener: str, closer: str, open_count: int) -> int:
    """The index after the ``closer`` that balances ``open_count`` openers
    before ``text[i]``, skipping quoted text and escaped characters."""
    count, n = open_count, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'" and opener == "{":
            end = text.find("'", i + 1)
            if end < 0:
                raise ValueError("no closing quotation")
            i = end + 1
            continue
        if c == opener:
            count += 1
        elif c == closer:
            count -= 1
            if count == 0:
                return i + 1
        i += 1
    raise ValueError(f"unbalanced `{opener}`")


def _backtick_end(text: str, i: int) -> int:
    """The index of the backtick closing one opened before ``text[i]``."""
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i
        i += 1
    raise ValueError("no closing backtick")


def _unescape_backticks(text: str) -> str:
    """A backtick substitution's command as bash runs it: ``\\```, ``\\\\``
    and ``\\$`` lose their backslash."""
    return re.sub(r"\\([`\\$])", r"\1", text)


def _is_sink_command(cmd: _Command) -> bool:
    """Whether ``cmd`` is a bare ``cat`` / ``tee``, the only commands whose
    heredoc body is read as data when it names a guarded head."""
    words = [tok for tok in cmd.tokens if tok not in _RESERVED_WORDS]
    return bool(words) and words[0] in _HEREDOC_DATA_SINKS


_CTRL_OPEN_WORDS = frozenset({"if", "for", "while", "until", "select", "case", "{"})
_CTRL_CLOSE_WORDS = frozenset({"fi", "done", "esac", "}"})


def _ssh_env_mutation(tokens: list[str]) -> str | None:
    """Whether a simple command's tokens mutate ``SSH_AUTH_SOCK`` in its shell:
    ``"cleared"``, ``"set"``, or None."""
    assigns: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        if _ASSIGNMENT_RE.fullmatch(tokens[i]):
            name, _, value = tokens[i].partition("=")
            assigns.append((name, value))
            i += 1
        elif m := _REDIRECTION_RE.fullmatch(tokens[i]):
            i += 1 if m.group("target") else 2
        else:
            break
    rest = tokens[i:]
    if not rest:
        ssh_vals = [v for k, v in assigns if k == "SSH_AUTH_SOCK"]
        if not ssh_vals:
            return None
        return "set" if ssh_vals[-1] else "cleared"
    if rest[0] == "builtin":
        rest = rest[1:]
    if not rest:
        return None
    head = rest[0]
    if head == "unset":
        fn_mode = False
        after_opts = False
        for tok in rest[1:]:
            if not after_opts and tok == "--":
                after_opts = True
                continue
            if not after_opts and tok.startswith("-") and tok != "-":
                if "f" in tok[1:]:
                    fn_mode = True
                continue
            if not fn_mode and tok == "SSH_AUTH_SOCK":
                return "cleared"
    elif head == "export":
        unexport = False
        fn_mode = False
        after_opts = False
        seen: str | None = None
        for tok in rest[1:]:
            if not after_opts and tok == "--":
                after_opts = True
                continue
            if not after_opts and tok.startswith("-") and tok != "-":
                if "n" in tok[1:]:
                    unexport = True
                if "f" in tok[1:]:
                    fn_mode = True
                continue
            if fn_mode:
                continue
            name, eq, val = tok.partition("=")
            if name != "SSH_AUTH_SOCK":
                continue
            if unexport:
                seen = "cleared"
            elif eq:
                seen = "set" if val else "cleared"
        return seen
    return None


def _unconditional_ssh_sock_states(
    commands: list[_Command],
    initial: str | None = None,
) -> list[str | None]:
    """Effective shell ``SSH_AUTH_SOCK`` state entering each command in ``commands``.

    Tracks top-level unconditional ``unset SSH_AUTH_SOCK`` / ``SSH_AUTH_SOCK=``
    (never clearing across conditionals, ``||``, pipelines, background ``&``,
    or subshells, and scoping ``&&``-chained clears to that ``&&`` chain),
    while invalidating cleared state if any command sets ``SSH_AUTH_SOCK``.
    """
    uncond_state: str | None = initial
    chain_state: str | None = initial
    ctrl_depth = 0
    states: list[str | None] = []
    for cmd in commands:
        start = 0
        reserved: list[str] = []
        while start < len(cmd.tokens) and cmd.tokens[start] in _RESERVED_WORDS:
            reserved.append(cmd.tokens[start])
            start += 1
        if any(tok in _CTRL_OPEN_WORDS for tok in reserved):
            ctrl_depth += 1
        tokens = cmd.tokens[start:]
        if cmd.top_level and cmd.sep != "&&":
            chain_state = uncond_state
        states.append(chain_state)
        mutation = _ssh_env_mutation(tokens) if tokens else None
        if mutation == "set":
            chain_state = "set"
            uncond_state = "set"
        elif (
            mutation == "cleared"
            and cmd.top_level
            and ctrl_depth == 0
            and not reserved
            and cmd.next_sep not in ("|", "|&", "&")
        ):
            if cmd.sep in ("", ";", "\n"):
                chain_state = "cleared"
                uncond_state = "cleared"
            elif cmd.sep == "&&":
                chain_state = "cleared"
        for tok in reserved:
            if tok in _CTRL_CLOSE_WORDS and ctrl_depth > 0:
                ctrl_depth -= 1
    return states


def _is_classic_buildkit_value(val: str) -> bool:
    """Whether ``DOCKER_BUILDKIT`` explicitly selects the classic builder."""
    return val.strip().lower() in ("0", "false")


def _docker_buildkit_env_mutation(tokens: list[str]) -> str | None:
    """When a simple command updates ``DOCKER_BUILDKIT`` for following commands,
    return ``"classic"`` (explicitly exported ``0`` / ``false``) or ``"buildkit"``
    (unset or set to any non-classic value), else None."""
    assigns: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        if _ASSIGNMENT_RE.fullmatch(tokens[i]):
            name, _, value = tokens[i].partition("=")
            assigns.append((name, value))
            i += 1
        elif m := _REDIRECTION_RE.fullmatch(tokens[i]):
            i += 1 if m.group("target") else 2
        else:
            break
    rest = tokens[i:]
    if not rest:
        bk_vals = [v for k, v in assigns if k == "DOCKER_BUILDKIT"]
        if not bk_vals:
            return None
        # Bare assignment without `export` cannot export to child `docker`,
        # yet overwrites an already-exported variable if non-classic.
        return None if _is_classic_buildkit_value(bk_vals[-1]) else "buildkit"
    if rest[0] == "builtin":
        rest = rest[1:]
    if not rest:
        return None
    head = rest[0]
    if head == "unset":
        fn_mode = False
        after_opts = False
        for tok in rest[1:]:
            if not after_opts and tok == "--":
                after_opts = True
                continue
            if not after_opts and tok.startswith("-") and tok != "-":
                if "f" in tok[1:]:
                    fn_mode = True
                continue
            if not fn_mode and tok == "DOCKER_BUILDKIT":
                return "buildkit"
    elif head == "export":
        unexport = False
        fn_mode = False
        after_opts = False
        seen: str | None = None
        for tok in rest[1:]:
            if not after_opts and tok == "--":
                after_opts = True
                continue
            if not after_opts and tok.startswith("-") and tok != "-":
                if "n" in tok[1:]:
                    unexport = True
                if "f" in tok[1:]:
                    fn_mode = True
                continue
            if fn_mode:
                continue
            name, eq, val = tok.partition("=")
            if name != "DOCKER_BUILDKIT":
                continue
            if unexport:
                seen = "buildkit"
            elif eq:
                seen = "classic" if _is_classic_buildkit_value(val) else "buildkit"
        return seen
    return None


def _unconditional_docker_buildkit_states(
    commands: list[_Command],
    initial: str | None = None,
) -> list[str | None]:
    """Effective shell ``DOCKER_BUILDKIT`` state entering each command in ``commands``.

    Tracks top-level unconditional ``export DOCKER_BUILDKIT=0`` / ``false``
    (never propagating across conditionals, ``||``, pipelines, background ``&``,
    or subshells, and scoping ``&&``-chained exports to that ``&&`` chain),
    while invalidating classic state if any command unsets or sets another value.
    """
    uncond_state: str | None = initial
    chain_state: str | None = initial
    ctrl_depth = 0
    states: list[str | None] = []
    for cmd in commands:
        start = 0
        reserved: list[str] = []
        while start < len(cmd.tokens) and cmd.tokens[start] in _RESERVED_WORDS:
            reserved.append(cmd.tokens[start])
            start += 1
        if any(tok in _CTRL_OPEN_WORDS for tok in reserved):
            ctrl_depth += 1
        tokens = cmd.tokens[start:]
        if cmd.top_level and cmd.sep != "&&":
            chain_state = uncond_state
        states.append(chain_state)
        mutation = _docker_buildkit_env_mutation(tokens) if tokens else None
        if mutation == "buildkit":
            chain_state = "buildkit"
            uncond_state = "buildkit"
        elif (
            mutation == "classic"
            and cmd.top_level
            and ctrl_depth == 0
            and not reserved
            and cmd.next_sep not in ("|", "|&", "&")
        ):
            if cmd.sep in ("", ";", "\n"):
                chain_state = "classic"
                uncond_state = "classic"
            elif cmd.sep == "&&":
                chain_state = "classic"
        for tok in reserved:
            if tok in _CTRL_CLOSE_WORDS and ctrl_depth > 0:
                ctrl_depth -= 1
    return states


def split_segments(
    command: str,
    _depth: int = 0,
    _bodies_stripped: bool = False,
    _initial_ssh_state: str | None = None,
    _initial_buildkit_state: str | None = None,
) -> list[Segment]:
    """Split ``command`` into simple-command segments, as bash separates them
    (see :class:`_Lexer`): on newlines and control operators, spaced or not,
    and into subshells, groups and substitutions. A leading reserved word
    (``if``, ``then``, ``{``, ``!`` …) is dropped from its segment. A shell
    ``-c <string>`` segment is followed by the segments of its string (see
    :func:`_shell_segments`).

    A command that cannot be tokenised (an unbalanced quote, a trailing
    backslash) yields one opaque segment with no ``argv``, never no segments,
    so a caller asking what every part of the line runs cannot take it for an
    empty line. The segment is marked ``untokenised``, which ``dispatch``
    refuses, when the line names git or gh, runs a cloud CLI or a gateway Docker command,
    or holds an expansion or line continuation that could
    build one, since the guards cannot see what such a line runs."""
    try:
        # A heredoc body naming a guarded head is data only where
        # `_strip_heredoc_bodies` would strip it; elsewhere it may run.
        run_bodies = _strip_heredoc_bodies(command) == command
        commands = _Lexer(command, run_bodies).run()
    except ValueError, RecursionError:
        without_bodies = command if _bodies_stripped else _strip_heredoc_bodies(command)
        if without_bodies != command:
            # a heredoc body is data, and its apostrophes are not quoting
            return split_segments(
                without_bodies,
                _depth,
                _bodies_stripped=True,
                _initial_ssh_state=_initial_ssh_state,
                _initial_buildkit_state=_initial_buildkit_state,
            )
        seg = Segment([], command, command)
        seg.parse_head = _guarded_word(command)
        seg.untokenised = bool(seg.parse_head or _EXPANSION_RE.search(command))
        return [seg]
    segments: list[Segment] = []
    ssh_states = _unconditional_ssh_sock_states(commands, initial=_initial_ssh_state)
    buildkit_states = _unconditional_docker_buildkit_states(commands, initial=_initial_buildkit_state)
    for cmd, ssh_state, buildkit_state in zip(commands, ssh_states, buildkit_states, strict=True):
        start = 0
        while start < len(cmd.tokens) and cmd.tokens[start] in _RESERVED_WORDS:
            start += 1
        tokens = cmd.tokens[start:]
        if not tokens:
            continue
        raw = shlex.join(tokens)
        if cmd.bodies:
            raw += "\n" + "\n".join(cmd.bodies)
        seg = Segment(tokens, raw, command)
        seg.ssh_auth_sock_state = ssh_state
        seg.docker_buildkit_state = buildkit_state
        segments.extend(_shell_segments(seg, _depth))
    return segments


# Words `eval` may sit behind: `builtin command -- eval …`, `command -p eval …`.
_EVAL_PREFIXES = frozenset({"builtin", "command", "--", "-p"})


def _eval_call(argv: list[str]) -> tuple[list[str] | None, bool]:
    """The arguments of an ``eval`` behind any chain of ``builtin`` /
    ``command`` / ``--`` / ``-p``, after one leading ``--``, and whether the
    call is one the guards do not parse: an ``eval`` with an option, or an
    option in the prefix chain. ``(None, False)`` when ``argv`` is no ``eval``.
    """
    i = 0
    while i < len(argv) and argv[i] in _EVAL_PREFIXES:
        i += 1
    if i < len(argv) and argv[i] != "eval":
        # an unknown option behind `builtin` / `command`, in front of an eval
        if i and argv[i].startswith("-") and "eval" in argv[i:]:
            return None, True
        return None, False
    if i == len(argv):
        return None, False
    args = argv[i + 1 :]
    if args[:1] == ["--"]:
        args = args[1:]
    elif args and args[0].startswith("-") and args[0] != "-":
        return args, True
    return args, False


def _eval_args(argv: list[str]) -> list[str] | None:
    """The arguments of ``eval`` (see :func:`_eval_call`), or None."""
    return _eval_call(argv)[0]


def _eval_has_option(argv: list[str]) -> bool:
    """Whether ``argv`` is an ``eval`` the guards do not parse: bash rejects
    an option there, and the guards do not guess at it."""
    return _eval_call(argv)[1]


def _shell_script(argv: list[str]) -> str | None:
    """The ``<string>`` of ``bash|sh|zsh [options] -c <string> …``, or of
    ``eval <args>…`` (its arguments joined by spaces, as bash joins them), or
    None when ``argv`` is not such a call (a script, an interactive shell)."""
    args = _eval_args(argv)
    if args is not None:
        return " ".join(args) or None
    if not argv or argv[0] not in _SHELLS:
        return None
    args = argv[1:]
    run_string = False
    while args:
        tok = args[0]
        if tok == "--":
            args = args[1:]
            break
        if tok.startswith("--"):
            args = args[1:]
            if tok[2:] in _SHELL_LONG_VALUE and args:
                args = args[1:]
            continue
        if tok[:1] in ("-", "+") and len(tok) > 1:
            args = args[1:]
            letters = tok[1:]
            if argv[0] == "zsh":
                # zsh reads the rest of the cluster as the option's value
                # (`-oSH_WORD_SPLIT`); a bare `-o` takes the next argument
                for pos, ch in enumerate(letters):
                    if ch == "c":
                        run_string = True
                    elif ch in _SHELL_VALUE_FLAGS:
                        if pos == len(letters) - 1 and args:
                            args = args[1:]
                        break
            else:
                # bash / sh read every letter as a flag, and each value flag
                # takes the next argument in turn (`-oc pipefail '<script>'`)
                run_string = run_string or "c" in letters
                values = sum(ch in _SHELL_VALUE_FLAGS for ch in letters)
                args = args[values:]
            continue
        break
    if not run_string or not args:
        return None
    return args[0]


def _shell_segments(seg: Segment, depth: int) -> list[Segment]:
    """``seg``, followed by the segments of its shell ``-c`` string if it has one.

    The string's segments inherit ``seg``'s inline assignments (the shell
    exports them to what it runs) and count as wrapped. Past ``_SHELL_DEPTH``
    a ``-c`` string that names a guarded head marks ``seg`` unparsed instead,
    as does an ``eval`` with an option.
    """
    if _eval_has_option(seg.argv):
        seg.unparsed = True
        return [seg]
    script = _shell_script(seg.argv)
    if script is None:
        return [seg]
    if depth >= _SHELL_DEPTH:
        if _guarded_word(script):
            seg.unparsed = True
        return [seg]
    if "SSH_AUTH_SOCK" in seg.env:
        child_ssh_state: str | None = "set" if seg.env["SSH_AUTH_SOCK"] else "cleared"
    elif seg.env_cleared or "SSH_AUTH_SOCK" in seg.unset_env:
        child_ssh_state = "cleared"
    else:
        child_ssh_state = seg.ssh_auth_sock_state
    if "DOCKER_BUILDKIT" in seg.env:
        child_buildkit_state: str | None = (
            "classic" if _is_classic_buildkit_value(seg.env["DOCKER_BUILDKIT"]) else "buildkit"
        )
    elif seg.env_cleared or "DOCKER_BUILDKIT" in seg.unset_env:
        child_buildkit_state = "buildkit"
    else:
        child_buildkit_state = seg.docker_buildkit_state
    inner = split_segments(
        script,
        depth + 1,
        _initial_ssh_state=child_ssh_state,
        _initial_buildkit_state=child_buildkit_state,
    )
    for sub in inner:
        inherited_env = dict(seg.env)
        if sub.env_cleared:
            inherited_env.clear()
        else:
            for key in sub.unset_env:
                inherited_env.pop(key, None)
            if sub.ssh_auth_sock_state == "cleared":
                inherited_env.pop("SSH_AUTH_SOCK", None)
            if sub.docker_buildkit_state == "buildkit":
                inherited_env.pop("DOCKER_BUILDKIT", None)
        sub.env = {**inherited_env, **sub.env}
        sub.wrapped = True
    return [seg, *inner]


def strip_code(text: str) -> str:
    """Remove fenced code blocks and inline code spans — mentions inside them do
    not notify on GitHub."""
    return _INLINE_CODE_RE.sub(" ", _FENCED_RE.sub(" ", text))


def find_mentions(text: str) -> list[str]:
    """Lower-cased GitHub mentions (logins and ``org/team``) in ``text``, with
    code spans stripped first."""
    return [m.group(1).lower() for m in MENTION_RE.finditer(strip_code(text))]


#: Long options of ``gh`` and ``git`` subcommands that take a separate value.
#: :func:`_opt_value` steps over their values, so a value that looks like the
#: option being read (``--title --body``) is not taken for it.
_LONG_VALUE_OPTIONS = frozenset(
    {
        "--add-assignee",
        "--add-label",
        "--add-project",
        "--add-reviewer",
        "--assignee",
        "--author-email",
        "--base",
        "--body",
        "--body-file",
        "--file",
        "--head",
        "--hostname",
        "--jq",
        "--json",
        "--label",
        "--match-head-commit",
        "--message",
        "--milestone",
        "--project",
        "--remove-assignee",
        "--remove-label",
        "--remove-project",
        "--remove-reviewer",
        "--repo",
        "--reviewer",
        "--subject",
        "--template",
        "--title",
    }
)


def _attached_short(tok: str, short: str) -> str | None:
    """The value of ``short`` written in the same word (``-bTEXT``, ``-b=TEXT``),
    or None when ``tok`` is not that spelling."""
    if len(short) != 2 or not short.startswith("-") or tok.startswith("--"):
        return None
    if not tok.startswith(short) or len(tok) <= 2:
        return None
    return tok[3:] if tok[2] == "=" else tok[2:]


def _opt_value(argv: list[str], short: str, long: str) -> str | None:
    """The value of a ``-x``/``--xxx`` option as ``gh`` and ``git`` read it, or None.

    When the option is given more than once the last occurrence wins, as it
    does for both tools. Each value is read in the spelling the tools accept:
    a separate word, ``--xxx=value``, ``-x=value`` and ``-xvalue``. A separate
    value is never read again as an option (``--body --body`` sets the body to
    ``--body``), and nor is the value of another known long option. Options
    stop at ``--``.
    """
    value: str | None = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            break
        if tok in (short, long) and tok:
            if i + 1 < len(argv):
                value = argv[i + 1]
            i += 2
            continue
        if tok.startswith(f"{long}="):
            value = tok[len(long) + 1 :]
        elif (attached := _attached_short(tok, short)) is not None:
            value = attached
        elif tok in _LONG_VALUE_OPTIONS:
            i += 2
            continue
        i += 1
    return value


def _opt_values(argv: list[str], short: str, long: str) -> list[str]:
    """Every value of a repeatable ``-x``/``--xxx`` flag (a separate word,
    ``=``-joined, or attached to the short flag as in ``-xvalue``), in order.

    The token taken as a value is still scanned as a possible flag: without
    knowing every flag's arity, ``--body --add-label --add-label X`` cannot be
    told apart from ``--add-label --add-label``, so both readings are kept."""
    values: list[str] = []
    for i, tok in enumerate(argv):
        if tok and tok in (short, long):
            if i + 1 < len(argv):
                values.append(argv[i + 1])
            continue
        if tok.startswith(f"{long}="):
            values.append(tok[len(long) + 1 :])
        elif (attached := _attached_short(tok, short)) is not None:
            values.append(attached)
    return values


# ``gh`` command groups, used to anchor subcommand detection. Matching against
# this set means a flag VALUE can never be mistaken for the command group.
GH_COMMAND_GROUPS = frozenset(
    {
        "alias",
        "api",
        "attestation",
        "auth",
        "browse",
        "cache",
        "codespace",
        "completion",
        "config",
        "extension",
        "gist",
        "gpg-key",
        "issue",
        "label",
        "org",
        "pr",
        "project",
        "release",
        "repo",
        "ruleset",
        "run",
        "search",
        "secret",
        "ssh-key",
        "status",
        "variable",
        "workflow",
    }
)

# Flags that take no value while ``gh`` looks for its command group and
# subcommand. ``gh`` (cobra) finds a command by stepping over flags, and there
# every other ``--flag`` without ``=``, and every other two-letter ``-x``, takes
# the next word as its value: ``gh pr --body hi comment 1`` runs ``pr comment``,
# so ``hi`` must be consumed or it is mistaken for the subcommand.
GH_BOOL_FLAGS = frozenset({"-h", "--help", "--version"})

# Global `git` options that take a separate value and may appear before the
# subcommand, e.g. `git -C /path commit ...`. Their value must be consumed for
# the same reason a `gh` flag's is: leaving it behind shifts the subcommand one
# token to the right.
GIT_VALUE_FLAGS = frozenset(
    {
        "-C",
        "-c",
        "--exec-path",
        "--html-path",
        "--man-path",
        "--info-path",
        "--namespace",
        "--work-tree",
        "--git-dir",
        "--super-prefix",
        "--config-env",
        "--attr-source",
        "--shallow-file",
    }
)


def git_subcommand_index(argv: list[str]) -> int | None:
    """Index into ``argv`` of the ``git`` subcommand (``\"commit\"``,
    ``\"push\"``, ...), skipping global flags and their values so
    ``git -C /tmp commit`` resolves the same as ``git commit``. None if
    ``argv`` is not a ``git`` call, or if no subcommand can be identified.

    Without this, a guard anchored on a fixed ``argv[:2]`` slice is fail-open
    for any ordinary global flag before the subcommand (``git -C <dir>
    commit``, ``git -c core.editor=true commit``, ``git --no-pager commit``),
    the same bypass ``gh_subcommand`` above already guards against for ``gh``.
    """
    if not argv or argv[0] != "git":
        return None
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok.startswith("-") and tok != "-":
            if "=" not in tok and tok in GIT_VALUE_FLAGS:
                i += 2
                continue
            i += 1
            continue
        return i
    return None


# Alias expansions followed per command before it counts as unparsed; git
# itself refuses an alias loop.
_GIT_ALIAS_LIMIT = 16
_git_builtins_cache: frozenset[str] | None = None


def _git_builtins() -> frozenset[str] | None:
    """The names of git's built-in commands, which no alias can replace, or None."""
    global _git_builtins_cache
    if _git_builtins_cache is None:
        listed = _run(["git", "--list-cmds=builtins"])
        if listed:
            _git_builtins_cache = frozenset(listed.split())
    return _git_builtins_cache


def _git_alias_definitions(globals_: list[str]) -> dict[str, str | None]:
    """The aliases ``-c alias.<name>=<value>`` / ``--config-env alias.<name>=<var>``
    define among git's global options, keyed by lower-cased name; the last
    definition wins, and a value read from the environment is None."""
    aliases: dict[str, str | None] = {}
    i = 0
    while i < len(globals_):
        tok = globals_[i]
        setting: str | None = None
        from_env = False
        if tok in ("-c", "--config-env") and i + 1 < len(globals_):
            setting, from_env = globals_[i + 1], tok == "--config-env"
            i += 1
        elif tok.startswith("--config-env="):
            setting, from_env = tok.partition("=")[2], True
        i += 1
        if setting is None:
            continue
        key, eq, value = setting.partition("=")
        section, dot, name = key.partition(".")
        if dot and eq and section.lower() == "alias" and name:
            aliases[name.lower()] = None if from_env else value
    return aliases


def _git_alias_expansion(argv: list[str]) -> list[str] | None:
    """``argv`` with an alias its own ``-c alias.<name>=<value>`` defines
    expanded, as git expands it; ``argv`` itself when no such alias is run.

    ``git -c alias.ci=commit ci …`` runs ``git commit …``, and an alias
    starting with ``!`` runs its text in a shell with the remaining arguments
    (returned as an ``sh -c`` call, which :func:`split_segments` splits like any
    other). A built-in command is never replaced by an alias, so it is kept.
    None when the expansion cannot be read: a value taken from the environment,
    unbalanced quoting, or git's built-in commands cannot be listed.
    """
    for _ in range(_GIT_ALIAS_LIMIT):
        idx = git_subcommand_index(argv)
        if idx is None:
            return argv
        aliases = _git_alias_definitions(argv[1:idx])
        name = argv[idx]
        if name.lower() not in aliases:
            return argv
        builtins = _git_builtins()
        if builtins is None:
            return None
        if name in builtins:
            return argv
        value = aliases[name.lower()]
        if value is None:
            return None
        if value.startswith("!"):
            return ["sh", "-c", " ".join([value[1:], *map(shlex.quote, argv[idx + 1 :])])]
        try:
            words = shlex.split(value)
        except ValueError:
            return None
        if not words:
            return None
        argv = [*argv[:idx], *words, *argv[idx + 1 :]]
    return None


def gh_subcommand(argv: list[str]) -> tuple[str, str] | None:
    """For an argv whose first token is ``gh``, return ``(group, sub)`` skipping
    global flags and their values, e.g. ``(\"pr\", \"comment\")``. None if not a
    ``gh`` call, or if no command group can be identified.

    Flag values are *consumed*, not merely filtered out. Dropping only the
    tokens that start with ``-`` leaves their values behind, so
    ``gh --repo apache/airflow pr create`` reads as
    ``("apache/airflow", "pr")`` and every guard keyed on ``("pr", "create")``
    silently stops running — a fail-open bypass reachable by ordinary flag
    ordering rather than by anything adversarial.
    """
    if not argv or argv[0] != "gh":
        return None

    positional: list[str] = []
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            positional.extend(argv[i + 1 :])
            break
        if tok.startswith("-") and tok != "-":
            # ``--flag=value`` and ``-xvalue`` carry their value in the same
            # token; any other flag but a known boolean takes the next word.
            takes_next = "=" not in tok and (tok.startswith("--") or len(tok) == 2)
            i += 2 if takes_next and tok not in GH_BOOL_FLAGS else 1
            continue
        positional.append(tok)
        i += 1

    # Anchor on the first known command group so an unrecognised value-taking
    # flag before the group cannot shift the result.
    for n, tok in enumerate(positional):
        if tok in GH_COMMAND_GROUPS:
            return (tok, positional[n + 1]) if n + 1 < len(positional) else None

    if len(positional) >= 2:
        return positional[0], positional[1]
    return None


def _json_strings(value: object) -> list[str]:
    """Every string in a JSON value, depth first."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _json_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _json_strings(v)]
    return []


def gh_body_text(argv: list[str], *, include_title: bool, read_files: bool) -> str:
    """Concatenate the inline ``--body`` (and optionally ``--title``) plus, when
    ``read_files`` is set, the contents of any ``--body-file``."""
    parts: list[str] = []
    body = _opt_value(argv, "-b", "--body")
    if body:
        parts.append(body)
    if include_title:
        title = _opt_value(argv, "-t", "--title")
        if title:
            parts.append(title)
    if read_files:
        path = _opt_value(argv, "-F", "--body-file")
        if path and path != "-":
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    parts.append(fh.read())
            except OSError:
                parts.append("\x00UNREADABLE_BODY_FILE\x00")
    return "\n".join(parts)


# Repository config git would otherwise act on by running a program: the opened
# tree's `.git/config` may be crafted (a tarball, or an svn checkout carrying a
# `.git/`), and the hook runs before every command.
# Besides fsmonitor and hooks, the pins keep any ssh command the config names
# from running, allow only the https and ssh transports, and keep submodules
# out. An empty `diff.external` is not a pin: git runs it as a program named "".
_GIT_SAFE_CONFIG = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "core.sshCommand=ssh",
    "-c",
    "protocol.allow=never",
    "-c",
    "protocol.https.allow=always",
    "-c",
    "protocol.ssh.allow=always",
    "-c",
    "submodule.recurse=false",
)

# A partial clone does not fetch a missing object from its promisor remote.
_GIT_SAFE_ENV = {"GIT_NO_LAZY_FETCH": "1"}


def _run(args: list[str], cwd: str | None = None) -> str | None:
    """Run a subprocess, returning stripped stdout, or None on any failure.

    A `git` command runs with `_GIT_SAFE_CONFIG` and `_GIT_SAFE_ENV`, so no
    program named in the repository's own config runs."""
    env = None
    if args[:1] == ["git"]:
        args = ["git", *_GIT_SAFE_CONFIG, *args[1:]]
        env = {**os.environ, **_GIT_SAFE_ENV}
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=GUARD_TIMEOUT,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _positional_target(argv: list[str], sub_index: int) -> str | None:
    """First non-flag token after the subcommand — the PR/issue number or URL.
    ``sub_index`` is the index of the subcommand token in ``argv``.

    Only a known value-taking flag written apart from its value (``--body x``,
    ``-R o/r``) consumes the next token; any other flag stands alone, so
    ``gh pr comment --editor 12`` targets ``12``. Everything after ``--`` is
    positional."""
    i = sub_index + 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return argv[i + 1] if i + 1 < len(argv) else None
        if tok.startswith("-") and tok != "-":
            separate = tok in _GH_TARGET_VALUE_LONG or tok in _LONG_VALUE_OPTIONS or tok == "-R"
            separate = separate or (len(tok) == 2 and tok[1] in _GH_TARGET_VALUE_SHORT)
            i += 2 if separate else 1
            continue
        return tok
    return None


def _repo_flag(argv: list[str]) -> list[str]:
    repo = _opt_value(argv, "-R", "--repo")
    return ["--repo", repo] if repo else []


# --------------------------------------------------------------------------- #
# Guards — each returns a deny reason string, or None to allow.
# --------------------------------------------------------------------------- #


def _find_repo_root(start: Path) -> Path | None:
    """The nearest ancestor of ``start`` (inclusive) holding a ``.git`` entry.

    A plain filesystem walk rather than ``git rev-parse``: this runs on every
    ``git commit`` the agent makes, and ``.git`` is a directory in a main
    checkout and a file in a linked worktree, so ``exists()`` covers both.
    """
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


# --------------------------------------------------------------------------- #
# Where a project's Magpie configuration lives
#
# A copy of `setup_preflight/layers.py`, inlined because this file runs as a
# plain script (``python3 .../agent_guard/__init__.py``) and cannot import a
# sibling.  Keep ``git_common_dir`` identical to that copy;
# ``tools/setup-preflight/tests/test_layers.py`` checks every copy.  Adopted
# repository (a committed ``.apache-magpie.lock``): the personal layer is
# ``<repo>/.apache-magpie-local/``.  Not adopted: ``<git-common-dir>/apache-magpie/``,
# with a legacy in-tree ``.apache-magpie-local/`` still read after it.  The
# committed layer is ``<repo>/.apache-magpie-overrides/``.  Nothing here
# creates a directory.
# --------------------------------------------------------------------------- #

LOCK_NAME = ".apache-magpie.lock"
LOCAL_DIR = ".apache-magpie-local"
OVERRIDES_DIR = ".apache-magpie-overrides"

_REPO_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")

#: ``gh api`` flags that take a separate value, so the endpoint is the first other token.
_GH_API_VALUE_FLAGS = frozenset(
    {
        "-X",
        "--method",
        "-f",
        "--raw-field",
        "-F",
        "--field",
        "-H",
        "--header",
        "--input",
        "-q",
        "--jq",
        "-t",
        "--template",
        "--hostname",
        "--cache",
        "-p",
        "--preview",
    }
)


#: ``gh api`` flags that take no value.
_GH_API_BOOL_FLAGS = frozenset({"--paginate", "--slurp", "-i", "--include", "--silent", "--verbose"})


def _gh_api_endpoint(args: list[str]) -> str | None:
    """The endpoint positional of a ``gh api`` argument list (everything after ``api``).

    None unless the line parses unambiguously: an unknown flag (whose arity
    the guard cannot know) or a second positional means the endpoint cannot
    be told for certain.
    """
    endpoint: str | None = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--":
            rest = args[i + 1 :]
            if endpoint is not None or len(rest) != 1:
                return None
            return rest[0]
        if tok.startswith("--"):
            name = tok.split("=", 1)[0]
            if name in _GH_API_VALUE_FLAGS:
                i += 1 if "=" in tok else 2
                continue
            if name in _GH_API_BOOL_FLAGS and "=" not in tok:
                i += 1
                continue
            return None
        if tok.startswith("-") and len(tok) > 1:
            flag = tok[:2]
            if flag in _GH_API_VALUE_FLAGS:
                i += 1 if len(tok) > 2 else 2
                continue
            if tok in _GH_API_BOOL_FLAGS:
                i += 1
                continue
            return None
        if endpoint is not None:
            return None
        endpoint = tok
        i += 1
    return endpoint


#: Value-taking flags of the ``gh pr`` / ``gh issue`` commands the mention
#: guards widen (comment, edit, review), besides ``-R`` / ``--repo``.
_GH_TARGET_VALUE_LONG = frozenset(
    {
        "--body",
        "--body-file",
        "--title",
        "--base",
        "--milestone",
        "--add-label",
        "--remove-label",
        "--add-reviewer",
        "--remove-reviewer",
        "--add-assignee",
        "--remove-assignee",
        "--add-project",
        "--remove-project",
    }
)
_GH_TARGET_BOOL_LONG = frozenset(
    {
        "--approve",
        "--comment",
        "--request-changes",
        "--edit-last",
        "--delete-last",
        "--yes",
        "--create-if-none",
        "--editor",
        "--web",
        "--remove-milestone",
    }
)
_GH_TARGET_VALUE_SHORT = frozenset("bFtBm")
_GH_TARGET_BOOL_SHORT = frozenset("acrew")


def _gh_target_args(args: list[str]) -> tuple[list[str], list[str]] | None:
    """Every ``--repo`` value and the positionals of a ``gh pr|issue`` argument list.

    Parsed with each flag's arity, the way ``gh`` reads the line, so a flag's
    value is never mistaken for a repository or a selector — ``--body
    -Racme/x`` is body text, not ``-R``. None when the line cannot be read
    for certain: an unknown flag, or combined short flags.
    """
    repos: list[str] = []
    positionals: list[str] = []
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--":
            positionals.extend(args[i + 1 :])
            break
        if tok.startswith("--"):
            name, eq, value = tok.partition("=")
            if name == "--repo":
                if not eq:
                    if i + 1 >= len(args):
                        return None
                    value = args[i + 1]
                    i += 1
                repos.append(value)
            elif name in _GH_TARGET_VALUE_LONG:
                i += 0 if eq else 1
            elif name not in _GH_TARGET_BOOL_LONG or eq:
                return None
            i += 1
            continue
        if tok.startswith("-") and len(tok) > 1:
            letter, rest = tok[1], tok[2:]
            if letter == "R":
                value = rest[1:] if rest.startswith("=") else rest
                if not value:
                    if i + 1 >= len(args):
                        return None
                    value = args[i + 1]
                    i += 1
                repos.append(value)
            elif letter in _GH_TARGET_VALUE_SHORT:
                i += 0 if rest else 1
            elif letter not in _GH_TARGET_BOOL_SHORT or rest:
                return None
            i += 1
            continue
        positionals.append(tok)
        i += 1
    if len(positionals) > 1:
        return None
    return repos, positionals


GIT_HOME_NAME = "apache-magpie"


def _absolute(path: Path) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def git_common_dir(root: Path) -> Path | None:
    """The repository's common git directory, or `None` when `root` is not a repo.

    `<root>/.git` a directory → that directory.  A file reading
    `gitdir: <path>` (a linked worktree, or a submodule) → that worktree git
    directory, and then the directory its `commondir` file names (relative
    to the worktree git directory), when it has one.  Relative paths resolve
    against the file that holds them.
    """
    dotgit = _absolute(root) / ".git"
    if dotgit.is_dir():
        return dotgit
    if not dotgit.is_file():
        return None
    try:
        first = dotgit.read_text(encoding="utf-8").splitlines()[0].strip()
    except OSError, UnicodeDecodeError, IndexError:
        return None
    if not first.startswith("gitdir:"):
        return None
    target = first.removeprefix("gitdir:").strip()
    if not target:
        return None
    gitdir = _absolute(dotgit.parent / target)
    if not gitdir.is_dir():
        return None
    commondir = gitdir / "commondir"
    if not commondir.is_file():
        return gitdir
    try:
        common = commondir.read_text(encoding="utf-8").strip()
    except OSError, UnicodeDecodeError:
        return None
    if not common:
        return gitdir
    resolved = _absolute(gitdir / common)
    return resolved if resolved.is_dir() else None


def adopted(root: Path) -> bool:
    """Whether the project has adopted Magpie: a committed lock exists."""
    return (root / LOCK_NAME).is_file()


def main_worktree(root: Path) -> Path | None:
    """The main checkout of the linked worktree `root`, or `None`.

    `<root>/.git` a file whose common git directory is named `.git` and is
    the `.git` directory of its parent (a non-bare main checkout) → that
    parent.  `None` for the main checkout itself, a bare repository, a
    submodule, or no repository.  Reads files only, never spawns `git`.

    The main checkout is located from the worktree's `.git` file, which an
    agent able to write the worktree can rewrite.  That only selects
    configuration the agent could already write into the worktree's own
    `.apache-magpie-local/`, so following it grants no new capability.
    """
    if not (_absolute(root) / ".git").is_file():
        return None
    common = git_common_dir(root)
    if common is None or common.name != ".git":
        return None
    main = common.parent
    return main if (main / ".git").is_dir() else None


def svn_admin_dir(root: Path) -> Path | None:
    """`<root>/.svn` when `root` is the root of a Subversion working copy, else `None`.

    Subversion keeps one `.svn`, holding a `wc.db`, at the root of a working
    copy.  Only `root`'s own is accepted, as with `.git`: following one in an
    ancestor would let any directory above the project redirect where its
    configuration is read and written.  Reads files only, never spawns `svn`.
    """
    admin = _absolute(root) / ".svn"
    return admin if (admin / "wc.db").is_file() else None


def unadopted_home(root: Path) -> Path:
    """Where an unadopted project keeps personal configuration; never created here.

    `<git-common-dir>/apache-magpie` in a git repository, else
    `<.svn>/apache-magpie` in a Subversion working copy: both inside the
    VCS's own directory, so never committed.  With no VCS at all there is
    nothing to commit it to, so it is the in-tree `<root>/.apache-magpie-local`.

    A VCS directory is trusted as the home only when it is this user's and
    the only one at the root.  With both a `.git` and a Subversion working
    copy there, one may be versioned content of the other's checkout
    (Subversion versions a `.git/`, git a `.svn/`), so a crafted tree could
    supply configuration where nobody looks; and a directory another user
    owns is one git itself would not trust (`safe.directory`).  Either way
    the home is the in-tree `<root>/.apache-magpie-local`, in plain sight.
    """
    common = git_common_dir(root)
    svn = svn_admin_dir(root)
    admin = common if svn is None else svn if common is None else None
    if admin is None:
        return root / LOCAL_DIR
    getuid = getattr(os, "getuid", None)
    try:
        if getuid is not None and os.stat(admin).st_uid != getuid():
            return root / LOCAL_DIR
    except OSError:
        return root / LOCAL_DIR
    return admin / GIT_HOME_NAME


def personal_dir(root: Path) -> Path:
    """Where this user's configuration for `root` is written; never created here.

    Adopted → `<root>/.apache-magpie-local`, except in a linked worktree
    that has none while its main checkout has one: then the main
    checkout's, so a worktree writes where it already reads.  Not adopted →
    `unadopted_home`.  May not exist yet.
    """
    if adopted(root):
        own = root / LOCAL_DIR
        main = main_worktree(root)
        if _holds_config(own) or main is None or not (main / LOCAL_DIR).is_dir():
            return own
        return main / LOCAL_DIR
    return unadopted_home(root)


#: Personal-layer entries that are bookkeeping, never configuration: the
#: stamp, the pre-flight cache, the container gateway's run directory and a
#: checker copy.  Dot-files (temporary files among them) never count either.
BOOKKEEPING = frozenset(
    {"reconciled.json", "repo-health-state.json", ".preflight-cache.json", "run", "setup_preflight"}
)


def _holds_config(layer: Path) -> bool:
    """Whether `layer` holds any configuration, not only bookkeeping.

    A layer that exists but cannot be listed counts as holding some, so
    configuration is never redirected away from it on a read error.
    """
    try:
        names = [entry.name for entry in layer.iterdir()]
    except FileNotFoundError, NotADirectoryError:
        return False
    except OSError:
        return True
    return any(name not in BOOKKEEPING and not name.startswith(".") for name in names)


def personal_layers(root: Path) -> list[Path]:
    """Every personal directory a config file is looked up in, first match wins.

    Adopted → `<root>/.apache-magpie-local`, then, in a linked worktree,
    the main checkout's when it exists: `.apache-magpie-local/` is
    gitignored, so a new worktree has none, and a file missing from its own
    is found in the main checkout's.  Not adopted → `unadopted_home`
    (in git, already shared by every worktree), then a legacy in-tree
    `.apache-magpie-local/`.
    """
    if adopted(root):
        found = [root / LOCAL_DIR]
        main = main_worktree(root)
        if main is not None and (main / LOCAL_DIR).is_dir():
            found.append(main / LOCAL_DIR)
        return found
    found = [unadopted_home(root)]
    legacy = root / LOCAL_DIR
    if legacy.is_dir() and legacy not in found:
        found.append(legacy)
    return found


def config_layers(root: Path) -> list[Path]:
    """Every directory a config file is looked up in, first match wins."""
    return [*personal_layers(root), root / OVERRIDES_DIR]


ATTRIBUTION_PROJECT_DIR = OVERRIDES_DIR


def _read_attribution(path: Path) -> str | None:
    """The ``convention`` value of one ``commit-attribution.toml``.

    ``None`` when the file does not exist. Raises ``ValueError`` when it
    exists but cannot be read or parsed, so the caller can fail closed.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    # Imported here, not at the top: the module must import on a pre-3.11
    # ``python3`` so ``_reexec_under_supported_python`` can run.
    import tomllib

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    value = data.get("convention")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{path}: convention must be a string")
    return value.strip().lower()


def resolve_commit_attribution(repo_root: Path | None) -> str:
    """The commit-attribution convention in force for ``repo_root``.

    See ``docs/setup/commit-attribution.md``. The project's committed choice
    wins when it makes one; the contributor's personal choice (the first
    personal layer holding the file, see ``personal_layers``) applies only
    when the project's file is absent, sets no ``convention``, or sets
    ``contributor-choice``. Anything unreadable, unparsable or unknown
    resolves to the default, which is the conservative answer for every guard
    that consults this: the default never permits ``Co-Authored-By:``.
    """
    if repo_root is None:
        return DEFAULT_ATTRIBUTION
    try:
        project = _read_attribution(repo_root / ATTRIBUTION_PROJECT_DIR / ATTRIBUTION_FILE)
        if project is not None and project != ATTRIBUTION_CONTRIBUTOR_CHOICE:
            return project if project in ATTRIBUTION_CONVENTIONS else DEFAULT_ATTRIBUTION
        local = None
        for layer in personal_layers(repo_root):
            local = _read_attribution(layer / ATTRIBUTION_FILE)
            if local is not None:
                break
    except ValueError:
        return DEFAULT_ATTRIBUTION
    if local in ATTRIBUTION_CONVENTIONS:
        return local
    return DEFAULT_ATTRIBUTION


def _git_start_dir(argv: list[str], sub_index: int, cwd: str | None) -> Path:
    """The directory ``git [-C <dir>]… <subcommand>`` runs as if started in."""
    base = Path(cwd) if cwd else Path.cwd()
    i = 1
    while i < sub_index:
        if argv[i] == "-C" and i + 1 < sub_index:
            base = base / argv[i + 1]
            i += 2
            continue
        i += 1
    return base


def _commit_repo_root(argv: list[str], sub_index: int, cwd: str | None) -> Path | None:
    """The repository a ``git [-C <dir>]… commit`` would commit to."""
    return _find_repo_root(_git_start_dir(argv, sub_index, cwd))


COMMIT_MESSAGE_FILE_MAX = 1024 * 1024  # bytes read from a `git commit -F` file


def _commit_message_file_text(argv: list[str], sub_index: int, cwd: str | None) -> str:
    """The message a ``git commit -F/--file <path>`` would read, or ``""``.

    AGENTS.md sends commit bodies through a file, so the command line alone
    no longer shows what the commit will say. A relative path is resolved the
    way git resolves it, against the ``-C``-adjusted start directory. A file
    that is missing or unreadable now yields nothing: git itself would fail on
    it, and one written earlier in the same command line does not exist yet
    when the hook runs — a known limit of any pre-execution check.
    """
    path = _opt_value(argv[sub_index + 1 :], "-F", "--file")
    if not path or path == "-":
        return ""
    target = Path(path)
    if not target.is_absolute():
        target = _git_start_dir(argv, sub_index, cwd) / target
    try:
        with open(target, encoding="utf-8", errors="replace") as fh:
            return fh.read(COMMIT_MESSAGE_FILE_MAX)
    except OSError:
        return ""


def guard_commit_trailer(seg: Segment, cwd: str | None) -> str | None:
    idx = git_subcommand_index(seg.argv)
    if idx is None or seg.argv[idx] != "commit":
        return None
    message = seg.raw + "\n" + _commit_message_file_text(seg.argv, idx, cwd)
    if not re.search(r"co-authored-by:", message, re.IGNORECASE):
        return None
    if seg.override("MAGPIE_ALLOW_COAUTHOR"):
        return None
    convention = resolve_commit_attribution(_commit_repo_root(seg.argv, idx, cwd))
    if convention == "co-authored-by":
        return None
    return (
        "agent-guard[commit-trailer]: this commit message carries a 'Co-Authored-By:' "
        f"trailer, but this repository's commit-attribution convention is '{convention}'. "
        "Agents are assistants, not authors: remove the Co-Authored-By line and add the "
        "trailer the convention names with `git commit --trailer` (see "
        "docs/setup/commit-attribution.md). Override (not for AI co-authorship): "
        "MAGPIE_ALLOW_COAUTHOR=1."
    )


def _push_forces(tok: str) -> bool:
    """Whether the ``git push`` option ``tok`` forces the push: ``--force``,
    ``--force-with-lease[=…]``, or ``-f`` alone or among combined short flags
    (``-uf``), read letter by letter up to ``-o``, whose value is the rest."""
    if tok == "--force" or tok == "--force-with-lease" or tok.startswith("--force-with-lease="):
        return True
    if not tok.startswith("-") or tok.startswith("--"):
        return False
    for ch in tok[1:]:
        if ch == "f":
            return True
        if ch == "o":
            return False
    return False


def guard_empty_rebase(seg: Segment, cwd: str | None) -> str | None:
    idx = git_subcommand_index(seg.argv)
    if idx is None or seg.argv[idx] != "push":
        return None
    # `+refspec` is git's other force spelling: git-push(1) documents it as
    # equivalent to `--force` for that refspec, so it must be recognized here
    # and stripped from the refs the resolution below reads.
    refspecs = [t for t in seg.argv[idx + 1 :] if not t.startswith("-")]
    forced = any(_push_forces(t) for t in seg.argv[idx + 1 :]) or any(r.startswith("+") for r in refspecs)
    if not forced:
        return None
    if seg.override("MAGPIE_ALLOW_EMPTY_PUSH"):
        return None
    # Read the refs in the repository the push runs in: `git -C <worktree> push`
    # from the main checkout pushes the worktree's HEAD, not the checkout's.
    if cwd is not None or "-C" in seg.argv[1:idx]:
        cwd = str(_git_start_dir(seg.argv, idx, cwd))

    # Resolve the source ref being pushed: last `src[:dst]` positional, else HEAD.
    positionals = [t.removeprefix("+") for t in refspecs]
    src = "HEAD"
    if len(positionals) >= 2:
        src = positionals[1].split(":", 1)[0] or "HEAD"
    elif len(positionals) == 1 and _run(
        ["git", "rev-parse", "--verify", "--quiet", f"{positionals[0]}^{{commit}}"], cwd=cwd
    ):
        # A lone positional that resolves to a commit is the ref; else it is the remote.
        src = positionals[0]

    default_ref = _run(["git", "rev-parse", "--abbrev-ref", "origin/HEAD"], cwd=cwd)
    if not default_ref:
        return None  # fail-open: no base to compare against.
    base = _run(["git", "merge-base", default_ref, src], cwd=cwd)
    if not base:
        return None  # fail-open.
    count = _run(["git", "rev-list", "--count", f"{base}..{src}"], cwd=cwd)
    if count is not None and count.isdigit() and int(count) == 0:
        return (
            f"agent-guard[empty-rebase]: refusing to force-push '{src}' — it has 0 commits "
            f"over its merge-base with {default_ref}. Pushing an empty branch to a PR head "
            "auto-closes the PR and revokes maintainer write access. Verify the rebase "
            "result is non-empty first. Pushing from another checkout? Name it with "
            "`git -C <dir> push`: the guard does not follow a `cd` earlier on the line. "
            "Override: MAGPIE_ALLOW_EMPTY_PUSH=1."
        )
    return None


_DOCKER_HEADS = frozenset({"docker", "docker-buildx", "docker-compose"})
BUILDX_SSH_OVERRIDE_ENV = "MAGPIE_ALLOW_BUILDX_SSH"
BUILDX_ALLOW_OVERRIDE_ENV = "MAGPIE_ALLOW_BUILDX_ALLOW"
BUILDX_CONFIG_OVERRIDE_ENV = "MAGPIE_ALLOW_BUILDX_CONFIG"

_DOCKER_GLOBAL_VALUE_FLAGS = frozenset(
    {
        "-H",
        "--host",
        "-c",
        "--context",
        "-l",
        "--log-level",
        "--config",
        "--tlscacert",
        "--tlscert",
        "--tlskey",
    }
)
_BUILDX_GLOBAL_VALUE_FLAGS = frozenset({"--builder"})
_COMPOSE_GLOBAL_VALUE_FLAGS = frozenset(
    {
        "-f",
        "--file",
        "-p",
        "--project-name",
        "--profile",
        "--project-directory",
        "--env-file",
        "--ansi",
        "--progress",
        "--parallel",
    }
)
_COMPOSE_UP_CREATE_VALUE_FLAGS = frozenset(
    {
        "--attach",
        "--exit-code-from",
        "--menu",
        "--no-attach",
        "--pull",
        "--scale",
        "-t",
        "--timeout",
        "--wait-timeout",
    }
)
_COMPOSE_RUN_VALUE_FLAGS = frozenset(
    {
        "-e",
        "--env",
        "--env-from-file",
        "-l",
        "--label",
        "--name",
        "--entrypoint",
        "-p",
        "--publish",
        "--pull",
        "-u",
        "--user",
        "-v",
        "--volume",
        "-w",
        "--workdir",
        "--cap-add",
        "--cap-drop",
    }
)
_COMPOSE_RUN_BOOL_FLAGS = frozenset(
    {
        "--build",
        "--no-build",
        "-d",
        "--detach",
        "-i",
        "--interactive",
        "--no-TTY",
        "-T",
        "--no-deps",
        "--quiet-pull",
        "--remove-orphans",
        "--rm",
        "--service-ports",
        "--use-aliases",
        "-P",
        "--publish-all",
    }
)


def _skip_cli_opts(argv: list[str], start: int, value_flags: frozenset[str]) -> int:
    """Index of the first non-option token at or after ``start``."""
    i = start
    n = len(argv)
    while i < n:
        tok = argv[i]
        if tok == "--":
            return i + 1
        if not tok.startswith("-") or tok == "-":
            return i
        flag, eq, _ = tok.partition("=")
        if not eq and flag in value_flags and i + 1 < n:
            i += 2
            continue
        i += 1
    return i


def _compose_disables_build(sub: str, args: list[str]) -> bool:
    """Whether ``compose up|create|run`` explicitly disables automatic builds.

    Compose automatically builds services with a ``build:`` section on ``up``,
    ``create``, and ``run`` unless ``--no-build`` is passed (and neither
    ``--build`` nor ``--watch``/``-w`` enables building).
    """
    no_build = False
    explicit_build = False
    watch = False
    i = 0
    n = len(args)
    while i < n:
        tok = args[i]
        if tok == "--":
            break
        if not tok.startswith("-") or tok == "-":
            if sub == "run":
                break
            i += 1
            continue
        if tok == "--no-build":
            no_build = True
            i += 1
            continue
        if tok.startswith("--no-build="):
            no_build = _truthy(tok.partition("=")[2])
            i += 1
            continue
        if tok == "--build" or (tok.startswith("--build=") and _truthy(tok.partition("=")[2])):
            explicit_build = True
            i += 1
            continue
        if sub == "up" and (
            tok == "--watch" or (tok.startswith("--watch=") and _truthy(tok.partition("=")[2]))
        ):
            watch = True
            i += 1
            continue
        if tok.startswith("--"):
            flag, eq, _ = tok.partition("=")
            value_flags = _COMPOSE_RUN_VALUE_FLAGS if sub == "run" else _COMPOSE_UP_CREATE_VALUE_FLAGS
            if not eq and flag in value_flags and i + 1 < n:
                i += 2
                continue
            if sub == "run" and not eq and flag not in _COMPOSE_RUN_BOOL_FLAGS:
                return False
            i += 1
            continue
        # Short options (`-d`, `-dw`, `-t 10`, `-e FOO=1`)
        j = 1
        consumed_next = False
        while j < len(tok):
            ch = tok[j]
            if sub == "run":
                if ch in ("e", "l", "p", "u", "v", "w"):
                    if j == len(tok) - 1 and i + 1 < n:
                        consumed_next = True
                    break
                if ch not in ("d", "i", "T", "P"):
                    return False
            else:
                if ch == "t":
                    if j == len(tok) - 1 and i + 1 < n:
                        consumed_next = True
                    break
                if sub == "up" and ch == "w":
                    watch = True
            j += 1
        i += 2 if consumed_next else 1
    return no_build and not explicit_build and not watch


def _compose_build_invocation(sub: str, rest: list[str]) -> tuple[str, list[str]] | None:
    """Build invocation classification for ``docker compose`` / ``docker-compose``."""
    if sub in ("build", "watch"):
        return ("compose-build", rest)
    if sub in ("up", "create", "run") and not _compose_disables_build(sub, rest):
        return ("compose-auto", rest)
    return None


def _docker_build_invocation(argv: list[str]) -> tuple[str, list[str]] | None:
    """``(kind, args)`` when ``argv`` reaches a Docker/BuildKit build command.

    ``kind`` is one of ``"docker-build"``, ``"buildx-build"``, ``"bake"``,
    ``"compose-build"``, or ``"compose-auto"``, and ``args`` holds the tokens
    after that subcommand; returns None for every other command.
    """
    if not argv:
        return None
    head = argv[0]
    if head == "docker-buildx":
        i = _skip_cli_opts(argv, 1, _BUILDX_GLOBAL_VALUE_FLAGS)
        if i >= len(argv):
            return None
        sub = argv[i]
        if sub in ("build", "b"):
            return ("buildx-build", argv[i + 1 :])
        if sub in ("bake", "f"):
            return ("bake", argv[i + 1 :])
        return None
    if head == "docker-compose":
        i = _skip_cli_opts(argv, 1, _COMPOSE_GLOBAL_VALUE_FLAGS)
        if i >= len(argv):
            return None
        return _compose_build_invocation(argv[i], argv[i + 1 :])
    if head != "docker":
        return None
    i = _skip_cli_opts(argv, 1, _DOCKER_GLOBAL_VALUE_FLAGS)
    if i >= len(argv):
        return None
    sub = argv[i]
    if sub == "build":
        return ("docker-build", argv[i + 1 :])
    if sub == "image":
        j = _skip_cli_opts(argv, i + 1, frozenset())
        if j < len(argv) and argv[j] == "build":
            return ("docker-build", argv[j + 1 :])
        return None
    if sub == "builder":
        j = _skip_cli_opts(argv, i + 1, _BUILDX_GLOBAL_VALUE_FLAGS)
        if j < len(argv):
            if argv[j] == "build":
                return ("buildx-build", argv[j + 1 :])
            if argv[j] == "bake":
                return ("bake", argv[j + 1 :])
        return None
    if sub == "buildx":
        j = _skip_cli_opts(argv, i + 1, _BUILDX_GLOBAL_VALUE_FLAGS)
        if j < len(argv):
            if argv[j] in ("build", "b"):
                return ("buildx-build", argv[j + 1 :])
            if argv[j] in ("bake", "f"):
                return ("bake", argv[j + 1 :])
        return None
    if sub == "compose":
        j = _skip_cli_opts(argv, i + 1, _COMPOSE_GLOBAL_VALUE_FLAGS)
        if j < len(argv):
            return _compose_build_invocation(argv[j], argv[j + 1 :])
        return None
    return None


def _hook_override(name: str) -> bool:
    """True only when ``MAGPIE_GUARD_OFF`` or ``name`` is set truthy in the
    hook's own environment — inline assignments are ignored."""
    return _truthy(os.environ.get(GLOBAL_OFF_ENV)) or _truthy(os.environ.get(name))


def _ssh_auth_sock_active(seg: Segment) -> bool:
    """Whether ``SSH_AUTH_SOCK`` is active (non-empty) in ``seg``'s build env."""
    if "SSH_AUTH_SOCK" in seg.env:
        return bool(seg.env["SSH_AUTH_SOCK"])
    if seg.env_cleared or "SSH_AUTH_SOCK" in seg.unset_env:
        return False
    if seg.ssh_auth_sock_state == "cleared":
        return False
    if seg.ssh_auth_sock_state == "set":
        return True
    return bool(os.environ.get("SSH_AUTH_SOCK"))


def _explicit_classic_builder(seg: Segment, kind: str) -> bool:
    """Whether ``seg`` invokes ``docker [image] build`` with ``DOCKER_BUILDKIT=0|false``."""
    if kind != "docker-build":
        return False
    if "DOCKER_BUILDKIT" in seg.env:
        return _is_classic_buildkit_value(seg.env["DOCKER_BUILDKIT"])
    if seg.env_cleared or "DOCKER_BUILDKIT" in seg.unset_env:
        return False
    if seg.docker_buildkit_state == "classic":
        return True
    if seg.docker_buildkit_state == "buildkit":
        return False
    return _is_classic_buildkit_value(os.environ.get("DOCKER_BUILDKIT", ""))


def _targets_gateway(seg: Segment) -> bool:
    """Recognise gateway settings without probing a socket or reading client files."""

    def env(name: str) -> str:
        if name in seg.env:
            return seg.env[name]
        if seg.env_cleared or name in seg.unset_env:
            return ""
        return os.environ.get(name, "")

    options = seg.argv[1 : _skip_cli_opts(seg.argv, 1, _DOCKER_GLOBAL_VALUE_FLAGS)]
    host = _opt_value(options, "-H", "--host")
    if _opt_value(options, "-c", "--context") or (host is None and env("DOCKER_CONTEXT")):
        return False
    if host is None:
        host = env("DOCKER_HOST")
    if not host.startswith("unix:///") or not host.endswith("/docker.sock"):
        return False
    run = Path(host.removeprefix("unix://")).parent
    # Adopted checkout, git-common-dir worktree, or a custom --run-dir
    # paired with the buildx directory proposed by gateway settings.
    return (
        run.parts[-2:] == (".apache-magpie-local", "run")
        or run.parts[-3:-1] == ("apache-magpie", "run")
        or env("BUILDX_CONFIG") == str(run / "buildx")
    )


def guard_buildx_security(seg: Segment, cwd: str | None) -> str | None:
    """Refuse ``buildx`` SSH agent forwarding, capability entitlements, active
    ``SSH_AUTH_SOCK`` in BuildKit-capable builds, and unverifiable config-driven
    Bake/Compose builds."""
    del cwd
    invocation = _docker_build_invocation(seg.argv)
    if invocation is None or not _targets_gateway(seg):
        return None
    kind, args = invocation
    has_ssh = False
    has_allow = False
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--":
            break
        if tok == "--ssh" or tok.startswith("--ssh="):
            has_ssh = True
        elif tok == "--allow" or tok.startswith("--allow="):
            has_allow = True
        elif kind == "bake" and (tok == "--set" or tok.startswith("--set=")):
            if tok.startswith("--set="):
                raw_set = tok.partition("=")[2]
            elif i + 1 < len(args):
                raw_set = args[i + 1]
                i += 1
            else:
                raw_set = ""
            key_part = raw_set.partition("=")[0].strip().lower()
            if key_part == "ssh" or key_part.endswith(".ssh") or ".ssh." in key_part:
                has_ssh = True
            if (
                key_part == "entitlements"
                or key_part.endswith(".entitlements")
                or ".entitlements." in key_part
            ):
                has_allow = True
        i += 1

    if has_ssh and not _hook_override(BUILDX_SSH_OVERRIDE_ENV):
        return (
            "agent-guard[buildx-ssh]: refusing Docker/BuildKit build with SSH agent forwarding "
            "(`--ssh` / bake `.ssh`), which exposes host SSH keys to build steps. Remove `--ssh` "
            "or use explicit read-only credentials outside SSH agent forwarding. Override (hook "
            f"environment only, not inline): {BUILDX_SSH_OVERRIDE_ENV}=1."
        )
    if has_allow and not _hook_override(BUILDX_ALLOW_OVERRIDE_ENV):
        return (
            "agent-guard[buildx-allow]: refusing Docker/BuildKit build requesting elevated "
            "entitlements (`--allow` / bake `.entitlements`), which grants host network or "
            "insecure capabilities during the build. Remove `--allow` / `.entitlements`. Override "
            f"(hook environment only, not inline): {BUILDX_ALLOW_OVERRIDE_ENV}=1."
        )
    if (
        not _explicit_classic_builder(seg, kind)
        and _ssh_auth_sock_active(seg)
        and not _hook_override(BUILDX_SSH_OVERRIDE_ENV)
    ):
        return (
            "agent-guard[buildx-ssh]: refusing Docker/BuildKit build while `SSH_AUTH_SOCK` is set "
            "in the build environment. Clear it for the build (for example, `env -u SSH_AUTH_SOCK "
            "docker build ...` or `unset SSH_AUTH_SOCK && docker build ...`), or use the classic "
            "builder (`DOCKER_BUILDKIT=0 docker build ...`) when no BuildKit features are needed. "
            f"Override (hook environment only, not inline): {BUILDX_SSH_OVERRIDE_ENV}=1."
        )
    if kind in ("bake", "compose-build", "compose-auto") and not _hook_override(BUILDX_CONFIG_OVERRIDE_ENV):
        if kind == "bake":
            return (
                "agent-guard[buildx-config]: refusing Bake build because Bake files can declare "
                "SSH agent forwarding (`ssh`) or elevated entitlements (`entitlements`) that cannot "
                "be verified from the command line. Run explicit `docker buildx build ...` "
                "commands instead. Override (hook environment only, not inline): "
                f"{BUILDX_CONFIG_OVERRIDE_ENV}=1."
            )
        if kind == "compose-auto":
            return (
                "agent-guard[buildx-config]: refusing Compose `up`/`create`/`run` without "
                "`--no-build` because Compose can automatically build services whose configuration "
                "declares `build.ssh` or `build.entitlements` that cannot be verified from the "
                "command line. Pass `--no-build`, or build images explicitly with "
                "`docker buildx build ...` (or `DOCKER_BUILDKIT=0 docker build ...`) first. "
                f"Override (hook environment only, not inline): {BUILDX_CONFIG_OVERRIDE_ENV}=1."
            )
        return (
            "agent-guard[buildx-config]: refusing Compose `build`/`watch` because Compose files "
            "can declare `build.ssh` or `build.entitlements` that cannot be verified from the "
            "command line. Build images explicitly with `docker buildx build ...` (or "
            "`DOCKER_BUILDKIT=0 docker build ...`) instead. Override (hook environment only, "
            f"not inline): {BUILDX_CONFIG_OVERRIDE_ENV}=1."
        )
    return None


# The dispatchers' entry points and the stable directory each must be launched
# from. `sandbox.excludedCommands` and the `permissions.allow` rules name the
# literal `~/.claude/magpie/<tool>` spelling, so only that spelling runs outside
# the sandbox without a prompt (docs/setup/secure-agent-setup.md).
VETTED_ENTRY_POINTS = {
    "vetted-op": "vetted-ops",
    "vetted-op-read": "vetted-ops",
    "vetted-op-tracker": "vetted-ops",
    "vetted-op-tracker-batch": "vetted-ops",
    "vetted-op-tracker-batch-unprompted": "vetted-ops",
    "vetted-op-git": "vetted-ops",
    "vetted-op-cloud": "vetted-ops",
    "adversarial-review": "adversarial-review",
}
VETTED_STABLE_BASE = "~/.claude/magpie/"
# `uv run` / `uvx` options that take a value, so the value is not mistaken for
# the command they launch.
_UV_VALUE_OPTIONS = frozenset(
    {
        "--project",
        "--from",
        "--directory",
        "-C",
        "--with",
        "--with-editable",
        "--with-requirements",
        "--group",
        "--extra",
        "--package",
        "--python",
        "-p",
        "--env-file",
        "--index",
        "--default-index",
        "--cache-dir",
        "--config-file",
    }
)


def _uv_launch(argv: list[str]) -> tuple[str, str | None, str, int] | None:
    """Find the program uv runs, including calls without an explicit package."""
    if not argv or argv[0] not in ("uv", "uvx"):
        return None
    # `uv` takes its options on either side of `run` (`uv --project X run …`
    # is the same launch as `uv run --project X …`); `uvx` has no subcommand.
    option, rest = ("--project", argv[1:]) if argv[0] == "uv" else ("--from", argv[1:])
    needs_run = argv[0] == "uv"
    base: str | None = None
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == option:
            base = rest[i + 1] if i + 1 < len(rest) else None
            i += 2
            continue
        if tok.startswith(option + "="):
            base = tok[len(option) + 1 :]
            i += 1
            continue
        if tok in _UV_VALUE_OPTIONS:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        if needs_run:
            if tok != "run":
                return None  # another uv subcommand
            needs_run = False
            i += 1
            continue
        break
    if needs_run or i >= len(rest):
        return None
    return option, base, rest[i], len(argv) - len(rest) + i


def _vetted_launch(argv: list[str]) -> tuple[str, str, str, int] | None:
    """``(option, base, entry_point, index)`` for a ``uv run --project`` /
    ``uvx --from`` launch of a vetted dispatcher, or None for any other command.
    ``index`` is the entry point's position in ``argv``, so the caller can read
    what the dispatcher was asked to run."""
    launch = _uv_launch(argv)
    if launch is None:
        return None
    option, base, entry, index = launch
    if base is None or entry not in VETTED_ENTRY_POINTS:
        return None
    return option, base, entry, index


_CLOUD_CLIS = frozenset({"aws", "gcloud", "az", "gsutil", "bq"})
_CLOUD_HEADS = _CLOUD_CLIS | {"vetted-op-cloud"}
#: Credential helpers whose ``exec`` starts any program with provider
#: credentials, read from a store such as the OS keychain rather than ``~/.aws``.
_CLOUD_CREDENTIAL_RUNNERS = frozenset({"aws-vault"})


def _credential_runner(argv: list[str]) -> bool:
    """Whether ``argv`` runs a program through a cloud credential helper."""
    if not argv or command_name(argv[0]).lower() not in _CLOUD_CREDENTIAL_RUNNERS:
        return False
    words = argv[1:]
    if "--" in words:
        words = words[: words.index("--")]
    return "exec" in words


def guard_cloud_cli(
    seg: Segment, *, standalone: bool, extra_vetted_read_roots: Collection[str] = ()
) -> str | None:
    """Keep cloud reads behind the prompted dispatcher, on this checkout's policy.

    The dispatcher discovers and verifies the policy from its working directory.
    Keep the launcher literal so uv cannot change directory or inject other code.
    The hook never starts the dispatcher or reads the operator's credentials.
    ``extra_vetted_read_roots`` is as in :func:`dispatch`.
    """
    if not seg.argv:
        return None
    if _credential_runner(seg.argv) and not seg.override():
        return (
            f"agent-guard[cloud-cli]: `{seg.argv[0]} exec` starts a program with provider credentials "
            "and is refused. For a cloud read use "
            "`uvx --from ~/.claude/magpie/vetted-ops vetted-op-cloud --caller <skill> <operation>`."
        )
    launch = _uv_launch(seg.argv)
    head = command_name(launch[2]).lower() if launch else seg.argv[0].lower()
    if head not in _CLOUD_HEADS or seg.override():
        return None
    if head in _CLOUD_CLIS:
        return (
            f"agent-guard[cloud-cli]: direct `{head}` calls are refused. For a cloud read use "
            "`uvx --from ~/.claude/magpie/vetted-ops vetted-op-cloud --caller <skill> <operation>`."
        )
    if launch and standalone and not seg.wrapped and not seg.env:
        _, base, _, index = launch
        prefix = ["uv", "run", "--project"] if seg.argv[0] == "uv" else ["uvx", "--from"]
        stable = VETTED_STABLE_BASE + "vetted-ops"
        # Check the raw prefix too. A leading redirection is absent from argv,
        # and quoted words can miss the harness's literal exclusion and ask rule.
        raw = seg.command.strip()
        expected = " ".join([*prefix, stable, "vetted-op-cloud"])
        literal = raw == expected or raw.startswith(expected + " ")
        native = (
            base in extra_vetted_read_roots
            and raw.startswith(" ".join(prefix) + " ")
            and seg.argv[: index + 1] == [*prefix, base, "vetted-op-cloud"]
        )
        if (literal or native) and not any(
            token.partition("=")[0] in {"--config", "--policy-from"} or _REDIRECTION_RE.fullmatch(token)
            for token in seg.argv[index + 1 :]
        ):
            return None
    return (
        "agent-guard[cloud-cli]: run `uvx --from ~/.claude/magpie/vetted-ops vetted-op-cloud …` "
        "or `uv run --project ~/.claude/magpie/vetted-ops vetted-op-cloud …` alone, "
        "with the current checkout's policy and no launcher options or policy overrides."
    )


#: ``vetted-op``'s own options that take a value, so the value is not read as
#: the operation name. Matches the dispatcher's `argparse` definitions.
_VETTED_VALUE_OPTIONS = frozenset({"--caller", "--config", "--policy-from", "--save"})

#: Vetted operations that stand in for a ``gh`` write a contributed guard
#: already enforces. They reach the contributed guards as the ``vetted-op`` and
#: ``vetted-op:<operation>`` kinds, with ``GuardContext.vetted_op`` handing over
#: the operation and its arguments — so moving a call from ``gh`` into the
#: operation does not move it out of the guard's sight. ``pr-remove-label`` is
#: not here: removing the ready label is not a step rule 1b guards, and the
#: entry is added with the rule that needs it.
VETTED_GUARDED_OPS = frozenset({"pr-add-label", "pr-comment"})


def vetted_op_call(argv: list[str]) -> tuple[str, list[str]] | None:
    """``(operation, arguments)`` when ``argv`` launches a ``vetted-op`` operation.

    Only the write dispatcher is recognised: ``vetted-op-read`` and the tracker
    entry points run operations no guard has a rule for. Options come before the
    operation and ``--opt=value`` is accepted, as `argparse` accepts them, with
    ``--`` ending them as it does. An option the catalogue does not define ends
    the reading (None): the dispatcher's own parser refuses such a command, so
    there is no write for a guard to miss.
    """
    launch = _vetted_launch(argv)
    if launch is None:
        return None
    _option, _base, entry, index = launch
    if entry != "vetted-op":
        return None
    args = argv[index + 1 :]
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--":
            i += 1
            break
        if tok == "--dry-run":
            i += 1
            continue
        if tok in _VETTED_VALUE_OPTIONS:
            i += 2
            continue
        if tok.startswith("--") and tok.split("=", 1)[0] in _VETTED_VALUE_OPTIONS:
            i += 1
            continue
        if tok.startswith("-"):
            return None  # an option the catalogue does not define
        break
    if i >= len(args):
        return None
    return args[i], args[i + 1 :]


#: The read-only policy resolution the vetted-ops write entry points also run.
#:
#: ``policy_source.py`` beside this file is generated, byte for byte, from
#: ``tools/vetted-ops/src/vetted_ops/policy_source.py`` by
#: ``tools/dev/sync-policy-source.py``: one implementation of "which policy does
#: this write act on, and which repository does it name", not two that drift.
#: Loaded here rather than at the top of the module for the same reason the TOML
#: reader is: on a pre-3.11 ``python3`` this module still has to import, so
#: `_reexec_under_supported_python` can replace the interpreter.
#:
#: ``None`` when the resolver cannot be loaded at all — a hand-assembled copy
#: left the file behind, or it is damaged: `vetted_policy` then refuses every
#: vetted label write, which is the one rule that needs it, instead of the whole
#: hook dying at import and taking every other rule with it.
def _load_policy_source() -> Any:
    """The generated resolver, as a package submodule or from beside this file.

    ``__package__`` alone does not decide it: a package whose ``__init__.py`` was
    loaded from a path (a cached plugin copy, this engine's own discovery tests)
    carries a package name that is not in ``sys.modules``, and importing a
    ``.policy_source`` relative to it fails. Registered package first, then the
    file beside this one. ``None`` only when neither yields a working module.
    """
    try:
        if __package__ and __package__ in sys.modules:
            try:
                return importlib.import_module(".policy_source", __package__)
            except ImportError:
                pass
        beside = Path(__file__).with_name("policy_source.py")
        if not beside.is_file():
            return None
        spec = importlib.util.spec_from_file_location("agent_guard_policy_source", beside)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        # Registered before it runs: the module defines dataclasses, and
        # resolving their annotations looks the defining module up here.
        sys.modules[spec.name] = module
        loaded = False
        try:
            spec.loader.exec_module(module)
            loaded = True
        finally:
            if not loaded:
                sys.modules.pop(spec.name, None)
        return module
    except Exception:
        return None


policy_source: Any = _load_policy_source()


def _vetted_policy_from(args: list[str]) -> tuple[str | None, int]:
    """``(--policy-from value, how many times it was given)``, both spellings.

    Read here rather than through ``_opt_value`` because this one decides
    whether a directory is authorised: an empty short flag would also match a
    bare ``=value`` token, which is not this option.
    """
    values: list[str] = []
    for i, tok in enumerate(args):
        if tok == "--policy-from":
            if i + 1 < len(args):
                values.append(args[i + 1])
        elif tok.startswith("--policy-from="):
            values.append(tok.split("=", 1)[1])
    return (values[0] if values else None), len(values)


def vetted_policy(
    argv: list[str], cwd: str | None = None, home: str | None = None
) -> dict[str, object] | None:
    """The policy a ``vetted-op`` launch will act on, and its ``[repos] upstream``.

    Neither ``pr-add-label`` nor ``pr-comment`` names a repository on the command line. Each
    reads it from the policy, found from the working directory or
    ``--policy-from`` exactly as the dispatcher finds it. A guard enforcing a
    rule *on that repository* therefore has to read the same file, not the
    checkout's default — the two differ whenever the operator triages another
    project.

    The resolution itself is ``policy_source.resolve``: the same function
    `cli.main` and `batch.load_policy` run, so the target, the authorisation of a
    ``--policy-from`` checkout and the refusal reasons are the write entry
    point's own, not a second opinion. Nothing is executed to get them: the
    dispatcher would run agent-authored code before the write is approved.
    Approval of the copy is still the dispatcher's to check.

    Returns None when ``argv`` is not a ``vetted-op`` launch. Otherwise a dict
    with ``upstream_repo`` (``None`` when it is not certain), ``policy`` (the
    file that takes effect), ``policies`` (every candidate path) and ``error``
    (why the target is not certain, if it is not).
    """
    launch = _vetted_launch(argv)
    if launch is None or launch[2] != "vetted-op":
        return None
    args = argv[launch[3] + 1 :]
    policy_from, given = _vetted_policy_from(args)
    result: dict[str, object] = {"upstream_repo": None, "policy": None, "policies": [], "error": None}
    if given > 1:
        result["error"] = "--policy-from is given more than once; the dispatcher refuses that"
        return result
    if policy_source is None:
        # A hand-assembled copy without the generated resolver: the target
        # repository cannot be established, so rule 1b refuses (fail closed).
        result["error"] = "the shared policy resolver (policy_source.py) is not beside agent-guard"
        return result

    # The operator's own files, for the authorisation a `--policy-from` needs.
    # Without an account home (Windows) there is nothing to authorise against,
    # and `policy_source` refuses rather than treating that as "none listed".
    operator = None
    if policy_from is not None:
        root = home if home is not None else _account_home()
        if root:
            operator = policy_source.Operator(
                table=policy_source.approved_dir(Path(root)) / policy_source.OPERATOR_GIT_FILE,
                home=Path(root),
            )
    try:
        source = policy_source.resolve(
            cwd=Path(cwd) if cwd else None,
            policy_from=Path(policy_from) if policy_from is not None else None,
            personal=personal_layers,
            operator=operator,
        )
    except policy_source.ConfigError as exc:
        result["error"] = str(exc)
        return result
    result["upstream_repo"] = source.upstream
    workspace = source.raw.get("workspace")
    if isinstance(workspace, str) and workspace:
        result["workspace"] = _vetted_path(workspace, source.base)
    result["policy"] = str(source.policy)
    result["policies"] = [
        str(path) for path in policy_source.candidates(source.base, personal_layers(source.base))
    ]
    return result


def _vetted_path(value: str, base: Path) -> Path | None:
    """Expand a vetted workspace or file without following links or trusting HOME."""
    if value == "~" or value.startswith("~/"):
        # Match vetted_ops.home.account_home on Windows, where there is no pwd.
        home = str(Path.home()) if sys.platform == "win32" else _account_home()
        if not home:
            return None
        base, value = Path(home), value[2:]
    return Path(os.path.abspath(base / value))


def _account_home() -> str | None:
    """The account's home from the password database, never from ``HOME``,
    which an earlier command can reassign. None where there is none (Windows).
    Spelled as the database spells it, unresolved: Codex's rewrite hook writes
    that spelling, and ``_within`` resolves the roots it compares itself."""
    try:
        import pwd  # POSIX only; the engine also runs on Windows.

        return pwd.getpwuid(os.getuid()).pw_dir
    except ImportError, KeyError, OSError:
        return None


def _within(path: str, root: str) -> bool:
    root = os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _inside_checkout(base: str, cwd: str | None) -> bool:
    """True when the absolute ``base`` lies in a git working tree: the one the
    command runs from, or the one ``base`` itself sits in, whatever the cwd.
    A dispatcher there is code the agent can edit. The account's own plugin
    cache is exempt, even when the home directory is version-controlled; a
    directory merely named like one elsewhere is not."""
    target = os.path.realpath(base)
    home = _account_home()
    if home and _within(target, os.path.join(home, ".claude", "plugins", "cache")):
        return False
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd=cwd)
    if top and _within(target, top):
        return True
    probe = target
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd=probe)
    return top is not None and _within(target, top)


_CODEX_HOOK_SCRIPT = "codex-expand-stable-path.py"


def _codex_stable_roots() -> set[str]:
    """The absolute vetted-ops roots Codex's rewrite hook may substitute for `~`.

    The hook rewrites to the root it was registered with: `--stable-path` in
    the Codex configuration (`vetted-ops-codex-rules --hook --tool-root …`),
    else the account's home. Only those exact roots are let through; a path
    the agent could build itself is not.
    """
    home = _account_home()
    if home is None:
        return set()
    roots = {f"{home.rstrip('/')}/{VETTED_STABLE_BASE[2:]}vetted-ops"}
    config = Path(os.environ.get("CODEX_HOME") or f"{home}/.codex") / "config.toml"
    try:
        import tomllib  # 3.11+, the engine's floor.

        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except ImportError, OSError, ValueError:
        return roots
    for command in _toml_commands(data):
        if _CODEX_HOOK_SCRIPT not in command:
            continue
        try:
            argv = shlex.split(command)
        except ValueError:
            continue
        if "--stable-path" in argv[:-1]:
            root = argv[argv.index("--stable-path") + 1].rstrip("/")
            if os.path.isabs(root):
                roots.add(root)
    return roots


def _toml_commands(node: object) -> list[str]:
    """Every string ``command`` value anywhere in parsed TOML."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "command" and isinstance(value, str):
                found.append(value)
            else:
                found += _toml_commands(value)
    elif isinstance(node, list):
        for item in node:
            found += _toml_commands(item)
    return found


#: User-scope scripts the sandbox exclusion names by their literal `~` path
#: (docs/setup/secure-agent-setup.md): basename -> the one spelling that matches.
EXCLUDED_SCRIPTS = {
    "magpie-run-evals.sh": "~/.claude/scripts/magpie-run-evals.sh",
}


def guard_excluded_script_spelling(seg: Segment) -> str | None:
    """Refuse a sandbox-excluded user-scope script launched by any other spelling.

    The exclusion matches only ``~/.claude/scripts/<name>``: an expanded home
    path (``/Users/<you>/…``), ``$HOME/…``, a quoted ``~`` or a repository copy
    runs *inside* the sandbox, where the script cannot reach what it was
    excluded for (the eval wrapper: the model API), so every case errors
    without being graded.
    """
    stable = EXCLUDED_SCRIPTS.get(seg.argv[0])
    if stable is None:
        return None
    # Accept only the bare spelling as written: tokenising drops quotes, and a
    # quote anywhere in a `~` prefix (`"~/…"`, `~"/…"`, `\\~/…`) stops the shell
    # from expanding it, so the line itself must carry `~/.claude/scripts/<name>`.
    bare = re.search(rf"(?:^|[\s;&|(]){re.escape(stable)}(?=\s|$)", seg.command)
    if seg.head == stable and bare and not seg.wrapped:
        return None
    if seg.override("MAGPIE_ALLOW_SCRIPT_PATH"):
        return None
    shown = f"{'env/command … ' if seg.wrapped else ''}{seg.head}"
    return (
        f"agent-guard[vetted-ops-spelling]: run `{stable} …` exactly so, as the whole command "
        f"with a bare `~`, not `{shown}`. The sandbox exclusion names only that spelling; any "
        "other runs the script inside the sandbox, where it fails. Override: MAGPIE_ALLOW_SCRIPT_PATH=1."
    )


def _excluded_launch(seg: Segment) -> str | None:
    """The sandbox-excluded command ``seg`` launches, as written, or None.

    That is a user-scope script the exclusion names, or a ``uv run --project`` /
    ``uvx --from`` launch from a stable ``~/.claude/magpie/…`` link (vetted-ops,
    adversarial-review and any later tool installed the same way).
    """
    if not seg.argv:
        return None
    if seg.argv[0] in EXCLUDED_SCRIPTS:
        return seg.head
    if seg.argv[0] not in ("uv", "uvx"):
        return None
    for i, tok in enumerate(seg.argv[1:-1], start=1):
        if tok in ("--from", "--project") and seg.argv[i + 1].startswith(VETTED_STABLE_BASE):
            return " ".join(seg.argv[: i + 2])
    return None


def guard_chained_exclusion(segments: list[Segment]) -> str | None:
    """Refuse a sandbox-excluded command that is not the whole command line.

    Claude Code runs an excluded command outside the sandbox only when the line
    is that command alone: chained with ``&&`` / ``;`` / a pipe, inside
    ``$(…)``, or with a redirection, it runs inside the sandbox, where it fails
    on something unrelated to the cause (uv cannot create its tool
    environment, ``gh`` cannot verify TLS, a credential file is unreadable).
    """
    for seg in segments:
        launch = _excluded_launch(seg)
        if launch is None:
            continue
        redirected = any(_REDIRECTION_RE.fullmatch(tok) for tok in seg.argv[1:])
        if len(segments) == 1 and not redirected:
            return None
        if any(s.override("MAGPIE_ALLOW_CHAINED_EXCLUSION") for s in segments):
            return None
        how = "with a redirection" if len(segments) == 1 else "chained with other commands"
        return (
            f"agent-guard[excluded-chain]: `{launch} …` runs outside the sandbox only as the whole "
            f"command line; {how} it runs inside the sandbox and fails there. Run it as a "
            "command of its own: change directory in a separate call, and pass output files "
            "through the command's own options (such as `--save`) instead of `>` or a pipe. "
            "Override: MAGPIE_ALLOW_CHAINED_EXCLUSION=1."
        )
    return None


def _unquoted_word_starts(command: str) -> list[int]:
    """Offsets in ``command`` where a shell word starts outside any quote or escape."""
    starts: list[int] = []
    quote = ""
    escaped = False
    boundary = True  # the previous character ends a word
    for i, ch in enumerate(command):
        if escaped:
            escaped, boundary = False, False
            continue
        if quote:
            if ch == quote:
                quote = ""
            elif ch == "\\" and quote == '"':
                escaped = True
            continue
        if ch.isspace() or ch in ";&|()":
            boundary = True
            continue
        if boundary:
            starts.append(i)
        boundary = False
        if ch == "\\":
            escaped = True
        elif ch in "'\"":
            quote = ch
    return starts


def _bare_base(command: str, option: str, base: str) -> bool:
    """True when the first ``option`` word of ``command`` is followed by ``base``
    exactly as written, unquoted.

    Tokenising drops quotes, but a quote or backslash anywhere in a `~` prefix
    (`"~/…"`, `~"/…"`, `\\~/…`) stops the shell from expanding it, so the raw
    line must show the bare spelling. Only whole words outside quotes count:
    the same text inside a quoted argument is not the option.
    """
    # Space-separated only: `--project=~/…` is not an assignment, so the shell
    # leaves that `~` alone too (and the exclusion is written with a space).
    pattern = re.compile(rf"{re.escape(option)}\s+{re.escape(base)}/?(?=[\s;&|)]|$)")
    for start in _unquoted_word_starts(command):
        if re.match(rf"{re.escape(option)}(?=\s)", command[start:]):
            return pattern.match(command, start) is not None
    return False


def guard_vetted_ops_spelling(
    seg: Segment, cwd: str | None = None, extra_vetted_read_roots: Collection[str] = ()
) -> str | None:
    launch = _vetted_launch(seg.argv)
    if launch is None:
        return None
    option, base, entry, _index = launch
    tool = VETTED_ENTRY_POINTS[entry]
    stable = VETTED_STABLE_BASE + tool
    base = base.rstrip("/")
    if base.startswith("~") and not _bare_base(seg.command, option, base):
        # Tokenising drops the quotes, but the shell does not expand a quoted
        # or escaped `~`: uv would get a directory literally named `~`, and the
        # exclusion (which names the bare spelling) would not match either.
        if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
            return None
        return (
            f"agent-guard[vetted-ops-spelling]: the `~` in `{option} {base}` is quoted or escaped, "
            "so the shell will not expand it and the sandbox exclusion will not match. "
            f"Write it bare: `{seg.argv[0]} {'run ' if seg.argv[0] == 'uv' else ''}{option} {stable} {entry} …`."
        )
    if base == stable and seg.wrapped:
        # Right spelling, but behind `env` / `command`: the exclusion matches a
        # command line by its start, so this would run inside the sandbox.
        if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
            return None
        return (
            f"agent-guard[vetted-ops-spelling]: run `{seg.argv[0]} {'run ' if seg.argv[0] == 'uv' else ''}"
            f"{option} {stable} {entry} …` as the whole command, not behind `env` / `command`: "
            "the sandbox exclusion matches only a command line that starts with it."
        )
    if base == stable:
        return None
    if entry in {"vetted-op-read", "vetted-op-cloud"} and base in extra_vetted_read_roots:
        # A harness whose own rewrite hook substitutes an absolute stable root
        # (Codex execpolicy). Only vetted-op-read is rewritten by that hook;
        # a cloud launch at that root still prompts.
        return None
    # What is refused: the stable path spelled any other way (expanded home,
    # `$HOME`, the wrong dispatcher's link), a relative path, and an absolute
    # path inside the working tree: both are a checkout the agent can edit.
    # Another absolute or `~` path is a harness's own installed plugin
    # directory (docs: tools/adversarial-review/README.md) and is left to that
    # harness's rules.
    stable_elsewhere = "/.claude/magpie/" in base.replace("\\", "/") or base.startswith(VETTED_STABLE_BASE)
    is_abs = base.startswith("/") or os.path.isabs(base)
    relative = not base.startswith("~") and not is_abs
    checkout = is_abs and not stable_elsewhere and _inside_checkout(base, cwd)
    if not (stable_elsewhere or relative or checkout or base.startswith("$")):
        return None
    if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
        return None
    return (
        f"agent-guard[vetted-ops-spelling]: `{entry}` must be launched as "
        f"`{seg.argv[0]} {'run ' if seg.argv[0] == 'uv' else ''}{option} {stable} {entry} …`, "
        f"spelled with the literal `~`, not `{base}`. The sandbox exclusion and the "
        "permission rules name only that spelling: an expanded home path runs inside the "
        "sandbox, where gh cannot verify TLS, and a checkout path runs code the agent can "
        "edit, which must never be excluded from the sandbox. Re-run it with the `~` form. "
        "Override (developing the dispatcher itself): MAGPIE_ALLOW_VETTED_PATH=1."
    )


# --------------------------------------------------------------------------- #
# vetted-ops-caller: --caller must be the running skill's own
# --------------------------------------------------------------------------- #

#: Lets a launch through under any caller. Read from the hook's own environment
#: only, never from the command: an inline assignment is exactly the borrowing
#: this rule is there to stop.
CALLER_OVERRIDE_ENV = "MAGPIE_ALLOW_ANY_CALLER"
#: Only this much of a transcript's tail is read; the skill that is running is
#: near the end, and a long session can grow to many megabytes.
_TRANSCRIPT_TAIL_BYTES = 32 * 1024 * 1024
_CALLER_IN_DOCS = re.compile(r"--caller[ =]([A-Za-z0-9][A-Za-z0-9._-]*)")
#: A slash command entry starts with its ``<command-name>`` tag. Claude Code
#: writes ``<command-message>`` first, so that tag may come before it.
_SLASH_COMMAND = re.compile(
    r"\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>/?([^<\s]+)</command-name>"
)


def _caller_values(argv: list[str], entry: str) -> list[str]:
    """Every ``--caller`` value after the dispatcher's entry point."""
    rest = argv[argv.index(entry) + 1 :]
    values: list[str] = []
    for i, tok in enumerate(rest):
        if tok == "--":
            break
        if tok == "--caller" and i + 1 < len(rest):
            values.append(rest[i + 1])
        elif tok.startswith("--caller="):
            values.append(tok[len("--caller=") :])
    return values


def _skill_dirs() -> list[tuple[str, Path]]:
    """``(plugin, skill_dir)`` for every skill this engine can see: the
    framework tree it runs from, or the family plugins installed beside it."""
    found: list[tuple[str, Path]] = []
    if (root := framework_root()) is not None:
        for d in sorted((root / "plugins").glob("*/skills/*")):
            found.append((d.parent.parent.name, d))
        for d in sorted((root / "skills").glob("*")):
            found.append(("", d))
        return [(plugin, d) for plugin, d in found if (d / "SKILL.md").is_file()]
    # A marketplace install: the same cache layout installed_plugin_guard_dirs reads.
    for plugin, chosen in _installed_family_plugins():
        found.extend((plugin, d) for d in sorted(chosen.glob("skills/*")) if (d / "SKILL.md").is_file())
    return found


def _skill_names(plugin: str, skill_dir: Path) -> set[str]:
    """The names a harness may invoke a skill by: its directory name and its
    frontmatter ``name``, bare and prefixed with its plugin."""
    names = {skill_dir.name}
    try:
        for line in (skill_dir / "SKILL.md").read_text(encoding="utf-8").splitlines()[1:40]:
            if line.strip() == "---":
                break
            if line.startswith("name:"):
                names.add(line[len("name:") :].strip().strip("\"'"))
    except OSError, ValueError:
        # An unreadable SKILL.md: the skill is still known by its directory name.
        pass
    if not plugin:
        # A ``skills/`` link; snapshot and self-adoption installs expose it to
        # the harness as ``.claude/skills/magpie-<link name>``.
        names.add(f"magpie-{skill_dir.name}")
    return names | {f"{plugin}:{n}" for n in names if plugin}


@functools.cache
def _skill_callers(skill: str) -> frozenset[str] | None:
    """The ``--caller`` names written in the files of every skill called
    ``skill``: ``None`` when no skill of that name is known, empty when it is
    known but its files name no caller. Cached: the hook is one short-lived
    process per command."""
    callers: set[str] = set()
    known = False
    for plugin, skill_dir in _skill_dirs():
        if skill not in _skill_names(plugin, skill_dir):
            continue
        known = True
        for doc in skill_dir.rglob("*.md"):
            try:
                callers.update(_CALLER_IN_DOCS.findall(doc.read_text(encoding="utf-8")))
            except OSError, ValueError:
                continue
    return frozenset(callers) if known else None


def _transcript_lines(path: Path) -> list[str]:
    """The transcript's lines, newest first, from its tail only."""
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - _TRANSCRIPT_TAIL_BYTES))
        data = fh.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    if size > _TRANSCRIPT_TAIL_BYTES:
        lines = lines[1:]  # the first line is cut mid-record
    return lines[::-1]


def _skill_invocation(entry: dict[str, object]) -> str | None:
    """The skill a Claude Code transcript entry invokes, or None.

    A ``Skill`` tool call is an ``assistant`` entry; the same call is repeated in
    bookkeeping entries of other types, which are not counted. A slash command
    is a ``user`` entry whose content starts with ``<command-name>``, or with
    ``<command-message>`` and then ``<command-name>`` as Claude Code writes it; built-in
    commands (``/model``, ``/clear`` …) are recorded the same way, so a slash
    command counts only when it names a known skill.
    """
    message = entry.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if entry.get("type") == "assistant" and isinstance(content, list):
        for item in reversed(content):
            if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == "Skill":
                skill = (
                    (item.get("input") or {}).get("skill") if isinstance(item.get("input"), dict) else None
                )
                if isinstance(skill, str) and skill:
                    return skill
    if entry.get("type") == "user" and isinstance(content, str):
        match = _SLASH_COMMAND.match(content)
        # A known skill, or a plugin's namespaced command, starts a new run; a
        # built-in command such as /compact does not.
        if match and (_skill_callers(match.group(1)) is not None or ":" in match.group(1)):
            return match.group(1)
    return None


def _is_user_turn(entry: dict[str, object]) -> bool:
    """A prompt the user sent: a ``user`` entry that is neither a tool result
    nor an injected (``isMeta``) message."""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    message = entry.get("message")
    if not isinstance(message, dict):
        return False
    content = message.get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and not any(
        isinstance(item, dict) and item.get("type") == "tool_result" for item in content
    )


def running_skills(transcript_path: str | None) -> list[str]:
    """The skills that may be running, newest first, from a Claude Code
    transcript: every skill invoked in the session, back to the last prompt
    that is a slash command starting a skill. Empty when there is none or the
    transcript cannot be read.

    One skill can run another and carry on, also after the user answers in
    between: ``security-issue-fix`` runs ``security-issue-sync``, the user
    confirms its corrections, and issue-fix goes on writing. So the latest
    invocation alone is not the running skill, and a run can span any number
    of the user's prompts. The rule catches accidental caller swaps only, so
    the wider set is a cheaper error than refusing a skill's own caller. A
    prompt that is itself a slash command naming a skill starts that skill,
    and nothing before it counts.

    A subagent's own transcript (``<session>/subagents/agent-*.jsonl``) holds no
    skill invocation of its own when the skill that started it is its parent's,
    so that parent session's transcript is read next.
    """
    if not transcript_path:
        return []
    path = Path(transcript_path)
    candidates = [path]
    if path.parent.name == "subagents":
        session_dir = path.parent.parent
        candidates.append(session_dir.parent / f"{session_dir.name}.jsonl")
    for candidate in candidates:
        try:
            lines = _transcript_lines(candidate)
        except OSError:
            continue
        skills: list[str] = []
        for line in lines:
            if '"Skill"' not in line and "<command-name>" not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            skill = _skill_invocation(entry)
            if skill and skill not in skills:
                skills.append(skill)
            if skill and _is_user_turn(entry):
                break  # a slash command started this skill; nothing before it counts
        if skills:
            return skills
    return []


def guard_vetted_ops_caller(seg: Segment, transcript_path: str | None) -> str | None:
    """Refuse a ``vetted-op*`` launch whose ``--caller`` no running skill uses.

    The policy grants operations per caller, but the caller is whatever the
    agent writes. When the transcript shows which skills are running (see
    ``running_skills``) and their files name the callers they use, any other
    caller is refused. The agent chooses its own Skill calls, so this catches
    an accidental caller swap, not a deliberate one. In every other case (no
    transcript, a format this does not read, no skill invoked, a running skill
    it does not know, or no running skill naming a caller) it allows, as
    before. A known skill that names no caller adds nothing to the allowed set.
    """
    launch = _vetted_launch(seg.argv)
    if launch is None or not launch[2].startswith("vetted-op") or not transcript_path:
        return None
    passed = _caller_values(seg.argv, launch[2])
    if not passed:
        return None  # the dispatcher itself refuses a launch with no caller
    if _truthy(os.environ.get(GLOBAL_OFF_ENV)) or _truthy(os.environ.get(CALLER_OVERRIDE_ENV)):
        return None
    skills = running_skills(transcript_path)
    if not skills:
        return None
    per_skill = [_skill_callers(skill) for skill in skills]
    known = [callers for callers in per_skill if callers is not None]
    if len(known) != len(per_skill):
        return None  # a running skill this does not know
    allowed = frozenset().union(*known)
    if not allowed:
        return None  # no running skill names a caller
    wrong = [c for c in passed if c not in allowed]
    if not wrong:
        return None
    running = ", ".join(f"`{skill}`" for skill in skills)
    names = ", ".join(f"`{c}`" for c in sorted(allowed))
    return (
        f"agent-guard[vetted-ops-caller]: this turn runs {running}, whose callers are {names}, "
        f"but this launch passes `--caller {wrong[0]}`. A skill uses only its own caller's grants: "
        "if its caller is refused an operation, stop and tell the user, so they can grant it in "
        "the policy's `[callers]` table, rather than borrowing another skill's caller. "
        f"Override (set by whoever starts the agent, not inline): {CALLER_OVERRIDE_ENV}=1."
    )


# The framework's bundled guards — the universal `git` hygiene rules that apply
# to every project regardless of which skills are installed. Domain-specific
# guards are owned and contributed by the skills that need them (e.g. the
# mention + mark-ready guards live in `skills/pr-management-triage/guards/`, the
# security-language guard in `skills/security-issue-fix/guards/`); they are
# discovered at runtime, in place, without editing this file or re-wiring the
# hook — see "Contributing guards" above.
BUILTIN_GUARDS: tuple[Callable[[Segment, str | None], str | None], ...] = (
    guard_commit_trailer,
    guard_empty_rebase,
)

# Only commands in these families are inspected; everything else takes the
# instant fast path. Bundled and contributed guards alike operate on the
# `gh` / `git` outbound/destructive surface, on `docker` / `docker-buildx` /
# `docker-compose` BuildKit invocations, and on `lefthook`, whose
# `install` can undo the whole-user hook setup. A vetted label write is
# inspected too, as `vetted-op:<operation>`: it runs the same `gh pr edit` a
# guard enforces, so moving the call into the operation must not move it out
# of the guard's sight.
GUARDED_HEADS = _DOCKER_HEADS | frozenset({"gh", "git", "lefthook"})

# Colon-separated extra guard directories, searched before the discovered ones.
# Skill-owned guards no longer need it (``framework_root`` finds them in place);
# it remains the escape hatch for guards kept outside the framework tree.
GUARD_DIRS_ENV = "MAGPIE_GUARD_DIRS"


# --------------------------------------------------------------------------- #
# Contributed-guard extension API
# --------------------------------------------------------------------------- #


class GuardContext:
    """The API passed to every **contributed** guard — ``guard(ctx) -> str | None``.

    A skill adds a guard by dropping an import-free ``*.py`` file in a discovered
    ``guards.d`` directory that defines a module-level ``guard(ctx)`` (and an
    optional ``TRIGGERS`` list of command families, e.g. ``["gh"]`` /
    ``["git:commit"]``). Returning a string denies the command with that reason;
    returning ``None`` allows it. Everything the guard needs is on ``ctx`` — it
    never imports ``agent_guard`` — so guards stay decoupled from the engine.
    """

    def __init__(self, seg: Segment, cwd: str | None) -> None:
        self.seg = seg
        self.cwd = cwd
        self._policy: dict[str, object] | None = None

    @property
    def argv(self) -> list[str]:
        return self.seg.argv

    @property
    def raw(self) -> str:
        return self.seg.raw

    @property
    def ready_label(self) -> str:
        return os.environ.get(READY_LABEL_ENV, DEFAULT_READY_LABEL)

    def override(self, *names: str) -> bool:
        return self.seg.override(*names)

    def gh_subcommand(self) -> tuple[str, str] | None:
        return gh_subcommand(self.argv)

    def vetted_op(self) -> tuple[str, list[str]] | None:
        """``(operation, arguments)`` when this segment launches ``vetted-op``.

        A label write that moved into ``pr-add-label`` / ``pr-remove-label`` runs
        the ``gh pr edit`` a guard enforces, so a guard written for the ``gh``
        form reads the operation here and keeps its rule in force.
        """
        return vetted_op_call(self.argv)

    def vetted_policy(self) -> dict[str, object] | None:
        """The policy this ``vetted-op`` launch reads — see :func:`vetted_policy`.

        The vetted label operations name no repository: they write to the
        policy's ``[repos] upstream``. A guard that checks a rule *on the target
        repository* reads the target here rather than from the checkout, and
        gets the same policy the dispatcher would pick, including the
        ``--policy-from`` authorisation. ``None`` when this is not a
        ``vetted-op`` launch.
        """
        if self._policy is None:
            self._policy = vetted_policy(self.argv, self.cwd)
        return self._policy

    def vetted_dry_run(self) -> bool:
        """Recognise the dispatcher's preview flag before or after the operation."""
        launch = _vetted_launch(self.argv)
        if launch is None:
            return False
        for arg in self.argv[launch[3] + 1 :]:
            if arg == "--":
                break
            if arg == "--dry-run":
                return True
        return False

    def vetted_comment_body(self) -> str | None:
        """Read a pr-comment file under the selected workspace, refusing symlinks."""
        call = self.vetted_op()
        if not call or call[0] != "pr-comment" or len(call[1]) != 2 or policy_source is None:
            return None
        number, path = call[1]
        # Match vetted_ops.procedures.NUMBER before looking up the author.
        if not re.fullmatch(r"[0-9]{1,10}", number) or any(c in path for c in "$`*?[]{}"):
            return None
        workspace = (self.vetted_policy() or {}).get("workspace")
        candidate = _vetted_path(path, Path(self.cwd or "."))
        if not isinstance(workspace, Path) or candidate is None or workspace not in candidate.parents:
            return None
        try:
            data = policy_source.read_regular_file(candidate)
            return data.decode("utf-8") if data is not None else None
        except (OSError, ValueError, policy_source.TamperedPath) as _error:
            return None

    def git_subcommand(self) -> str | None:
        """The ``git`` subcommand (``\"commit\"``, ``\"push\"``, ...), skipping
        global flags and their values the same way :func:`gh_subcommand` does
        for ``gh``. None if this segment is not a ``git`` call."""
        idx = git_subcommand_index(self.argv)
        return self.argv[idx] if idx is not None else None

    def opt(self, short: str, long: str) -> str | None:
        return _opt_value(self.argv, short, long)

    def opts(self, short: str, long: str) -> list[str]:
        """Every value of a repeatable flag; :meth:`opt` returns only the first."""
        return _opt_values(self.argv, short, long)

    def gh_body(self, *, include_title: bool = False, read_files: bool = True) -> str:
        return gh_body_text(self.argv, include_title=include_title, read_files=read_files)

    def mentions(self, text: str) -> list[str]:
        return find_mentions(text)

    def _committed_config_text(self, filename: str) -> str | None:
        """``.apache-magpie-overrides/<filename>`` on the target repository's default branch, on GitHub.

        A value that widens what a guard allows must come from somewhere the
        agent cannot write. Anything local fails that test — the agent can
        edit a file, commit it, or ``cd`` into a scratch repository it made —
        so the guard reads the copy GitHub serves from the default branch of
        the repository the command posts to, which only a reviewed, merged
        change can alter. A fork or scratch repository only ever governs
        itself. Unreadable → None, and the guard falls back to the strict rule.
        """
        repo = self.target_repo()
        if repo is None:
            return None
        return self.run(
            [
                "gh",
                "api",
                f"repos/{repo}/contents/{OVERRIDES_DIR}/{filename}",
                "-H",
                "Accept: application/vnd.github.raw",
            ]
        )

    def _committed_row(self, filename: str, key: str) -> str | None:
        text = self._committed_config_text(filename)
        for line in (text or "").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] == f"`{key}`":
                return cells[1]
        return None

    def committed_config_value(self, filename: str, key: str) -> str | None:
        """The first backticked value of a `` | `key` | value | `` row of the config on the target repository's default branch."""
        cell = self._committed_row(filename, key)
        match = re.match(r"`([^`]+)`", cell or "")
        return match.group(1).strip() if match else None

    def committed_config_values(self, filename: str, key: str) -> list[str]:
        """Every backticked value of a `` | `key` | value | `` row of the config on the target repository's default branch."""
        return [t.strip() for t in re.findall(r"`([^`]+)`", self._committed_row(filename, key) or "")]

    def gh_input_json(self) -> object | None:
        """The JSON payload of ``gh api --input <file>``, or None."""
        path = self.opt("--input", "--input")
        if not path or path == "-":
            return None
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError, ValueError:
            return None

    def target_repo(self) -> str | None:
        """The explicit ``gh`` target or a vetted comment's policy upstream, if certain.

        Only guards that *widen* a rule ask, so anything ambiguous answers
        None and the strict rule stands. ``gh api`` acts on the repository in
        a plain ``repos/OWNER/REPO/…`` endpoint; ``graphql`` and any other
        endpoint can reach any repository, and an endpoint with ``.`` / ``..``
        segments, percent-encoding or ``{owner}`` placeholders is refused
        rather than resolved. Every other command must name its repository —
        through ``--repo`` and/or a PR / issue URL as the selector
        positional — and all of them must agree. There is no fallback to the
        checkout: a ``cd`` or ``GH_REPO`` earlier on the line would change
        what ``gh`` posts to without the guard seeing it.
        """
        call = self.vetted_op()
        if call and call[0] == "pr-comment":
            upstream = (self.vetted_policy() or {}).get("upstream_repo")
            return upstream if isinstance(upstream, str) else None
        sub = self.gh_subcommand()
        if sub is not None and sub[0] == "api" and "api" in self.argv:
            endpoint = _gh_api_endpoint(self.argv[self.argv.index("api") + 1 :]) or ""
            path = endpoint.split("?", 1)[0].split("#", 1)[0]
            if any(c in path for c in "%{}\\") or any(seg in (".", "..") for seg in path.split("/")):
                return None
            m = re.fullmatch(r"/?repos/([^/]+/[^/]+)(?:/.*)?", path)
            found = {m.group(1).lower()} if m else set()
        else:
            parsed = _gh_target_args(self.argv[self.argv.index(sub[1]) + 1 :]) if sub is not None else None
            if parsed is None:
                return None
            repos, positionals = parsed
            found = {r.lower() for r in repos}
            # Only the selector positional (`gh pr comment <URL>`) names a
            # repository; a URL inside --body or any other value is text.
            m = re.fullmatch(
                r"https?://(?:www\.)?github\.com/([^/]+/[^/#?]+)/(?:pull|issues)/\d+(?:[/#?].*)?",
                positionals[0] if positionals else "",
                re.IGNORECASE,
            )
            if m:
                found.add(m.group(1).lower())
        if len(found) != 1:
            return None
        repo = found.pop()
        return repo if _REPO_SLUG.fullmatch(repo) else None

    def target_repo_owner(self) -> str | None:
        """The owner of the repository a ``gh`` command acts on (see :meth:`target_repo`)."""
        repo = self.target_repo()
        return repo.split("/", 1)[0] if repo else None

    def gh_api_posted_text(self) -> tuple[list[str], bool] | None:
        """Every value a non-``GET`` ``gh api`` call would send, and whether all of it was readable.

        ``None`` for anything that is not ``gh api``, and for an explicit
        ``GET``. No endpoint or mutation list: a write to any endpoint is
        scanned, so a newly added endpoint cannot slip past. The flags are
        parsed the way ``gh`` accepts them — ``-X POST``, ``-XPOST``,
        ``--method=POST``, ``-f k=v``, ``-fk=v``, ``--raw-field=k=v``, the
        same for ``-F`` / ``--field`` (whose ``@file`` is read) and
        ``--input`` (every string in its JSON). Text on stdin cannot be
        inspected, so it comes back as not readable.
        """
        sub = self.gh_subcommand()
        if sub is None or sub[0] != "api" or "api" not in self.argv:
            return None
        idx = self.argv.index("api")
        method: str | None = None
        raw_fields: list[str] = []
        typed_fields: list[str] = []
        inputs: list[str] = []
        tokens = self.argv[idx + 1 :]
        k = 0
        while k < len(tokens):
            tok = tokens[k]
            value: str | None = None
            for flags, sink in (
                (("-X", "--method"), "method"),
                (("-f", "--raw-field"), "raw"),
                (("-F", "--field"), "typed"),
                (("--input",), "input"),
            ):
                for flag in flags:
                    if tok == flag:
                        value = tokens[k + 1] if k + 1 < len(tokens) else ""
                        k += 1
                    elif flag.startswith("--") and tok.startswith(flag + "="):
                        value = tok[len(flag) + 1 :]
                    elif not flag.startswith("--") and tok.startswith(flag) and len(tok) > len(flag):
                        value = tok[len(flag) :]
                    if value is not None:
                        break
                if value is not None:
                    if sink == "method":
                        method = value.upper()
                    elif sink == "raw":
                        raw_fields.append(value)
                    elif sink == "typed":
                        typed_fields.append(value)
                    else:
                        inputs.append(value)
                    break
            k += 1
        if method is None:
            method = "POST" if (raw_fields or typed_fields or inputs) else "GET"
        if method == "GET":
            return None
        texts: list[str] = [v.partition("=")[2] for v in raw_fields]
        readable = True
        for field in typed_fields:
            value = field.partition("=")[2]
            if value.startswith("@"):
                if value == "@-":
                    readable = False
                    continue
                try:
                    texts.append(Path(value[1:]).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    readable = False
            else:
                texts.append(value)
        for path in inputs:
            if path == "-":
                readable = False
                continue
            try:
                texts.extend(_json_strings(json.loads(Path(path).read_text(encoding="utf-8"))))
            except OSError, ValueError:
                readable = False
        return texts, readable

    def positional_after(self, sub_token: str) -> str | None:
        try:
            idx = self.argv.index(sub_token)
        except ValueError:
            return None
        return _positional_target(self.argv, idx)

    def repo_flag(self) -> list[str]:
        return _repo_flag(self.argv)

    def run(self, args: list[str]) -> str | None:
        return _run(args, cwd=self.cwd)


_WINDOWS_EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat")


def command_name(head: str) -> str:
    """The name a command head runs: its basename on any platform, without a
    Windows executable suffix (``.exe``, and the ``.cmd`` / ``.bat`` shims npm
    installs, e.g. ``npx.cmd``).

    :class:`Segment` stores ``argv[0]`` in this form, so the rules that key on
    a literal ``argv[0] == "git"`` see the same name :func:`guarded_head` does.
    """
    base = head.replace("\\", "/").rsplit("/", 1)[-1]
    if base.lower().endswith(_WINDOWS_EXECUTABLE_SUFFIXES):
        base = base[:-4]
    return base


# Package runners that reach a package's binary without it being on PATH
# (`npx lefthook`, `pnpm exec lefthook`, `yarn dlx lefthook`, `bunx lefthook`,
# `corepack pnpm exec lefthook`).
_PACKAGE_RUNNERS = frozenset({"npx", "pnpx", "bunx", "npm", "pnpm", "yarn", "bun", "corepack"})
_RUNNER_TARGETS = frozenset({"lefthook"})
# Runner options whose next word is a command line run by a shell
# (`npx -c '<cmd>'`, `npm exec --call '<cmd>'`, `pnpm exec --shell-mode '<cmd>'`).
_RUNNER_SCRIPT_FLAGS = frozenset({"-c", "--call", "--shell-mode"})
_RUNNER_TARGET_WORD_RE = re.compile(r"\b(?:" + "|".join(sorted(_RUNNER_TARGETS)) + r")\b")


def _package_runner_target(argv: list[str]) -> list[str] | None:
    """The guarded command a package runner launches, or None.

    Fails closed: the first word naming a guarded package (``lefthook``,
    ``lefthook@1.11``, ``@evilmartians/lefthook``) is taken as the command, so
    the runner's own options and subcommand never need parsing. Only package
    managers whose CLI can run a package's binary are looked through.

    A command line the runner hands to a shell comes back as a shell ``-c``
    call, so :func:`split_segments` splits it like any other: the value of
    ``-c`` / ``--call`` / ``--shell-mode`` (``npx -c 'lefthook install'``),
    and a shell the runner launches (``pnpm exec bash -c '…'``). A ``-c``
    value that names no guarded package and holds no expansion is skipped
    instead, since another runner reads ``-c`` as an option of its own
    (``bun -c bunfig.toml x lefthook …``).
    """
    if not argv or argv[0] not in _PACKAGE_RUNNERS:
        return None
    index = 1
    while index < len(argv):
        token = argv[index]
        flag, eq, value = token.partition("=")
        if flag in _RUNNER_SCRIPT_FLAGS:
            if not eq:
                index += 1
                value = argv[index] if index < len(argv) else ""
            unquoted = _QUOTING_RE.sub("", value)
            if _RUNNER_TARGET_WORD_RE.search(unquoted) or _EXPANSION_RE.search(value):
                return ["sh", "-c", value]
        elif not token.startswith("-"):
            name = command_name(token)
            if name in _SHELLS and _shell_script([name, *argv[index + 1 :]]) is not None:
                return [name, *argv[index + 1 :]]
            package = token.rsplit("/", 1)[-1].split("@", 1)[0]
            if package in _RUNNER_TARGETS:
                return [package, *argv[index + 1 :]]
        index += 1
    return None


def guarded_head(argv: list[str]) -> str | None:
    """The guarded command family a segment runs, or None.

    The head is usually the bare name, but a manager installed from a package
    tree is reached by path (``node_modules/.bin/lefthook``), so the basename
    counts too.
    """
    if not argv:
        return None
    name = command_name(argv[0])
    return name if name in GUARDED_HEADS else None


def command_kinds(seg: Segment) -> set[str]:
    """The command-family tags a segment matches, e.g. ``{"git", "git:commit"}``.

    A vetted label write is tagged too (``{"vetted-op", "vetted-op:pr-add-label"}``):
    it runs the same ``gh pr edit`` a contributed guard enforces, so the guard
    must keep seeing it after the skill moves the call into the operation.
    """
    kinds: set[str] = set()
    if not seg.argv:
        return kinds
    head = guarded_head(seg.argv)
    if head is None:
        call = vetted_op_call(seg.argv)
        if call is not None and call[0] in VETTED_GUARDED_OPS:
            kinds.add("vetted-op")
            kinds.add(f"vetted-op:{call[0]}")
        return kinds
    kinds.add(head)
    if head == "git":
        # A TRIGGERS = ["git:commit"] contributed guard must still fire behind
        # an ordinary global flag (`git -C <dir> commit`); a plain seg.argv[1]
        # read is the same fail-open shape guard_commit_trailer had.
        idx = git_subcommand_index(seg.argv)
        if idx is not None:
            kinds.add(f"git:{seg.argv[idx]}")
    elif len(seg.argv) > 1 and head == "gh":
        # Same for TRIGGERS = ["gh:pr"] behind `gh -R <repo> pr ...`.
        sub = gh_subcommand(seg.argv)
        kinds.add(f"{head}:{sub[0] if sub else seg.argv[1]}")
    elif head == "lefthook":
        # lefthook accepts global flags before the subcommand, and one can take
        # its value as a separate word (`--colors off install`), so the first
        # bare word is not always the subcommand. Fail closed on `install`.
        lefthook_sub = next((tok for tok in seg.argv[1:] if not tok.startswith("-")), None)
        if lefthook_sub:
            kinds.add(f"lefthook:{lefthook_sub}")
        if "install" in seg.argv[1:]:
            kinds.add("lefthook:install")
    return kinds


def framework_root() -> Path | None:
    """The framework tree this engine is running out of, or ``None``.

    Recognised by the two directories the engine always sits beside: a
    ``skills/`` or ``plugins/`` tree and the ``tools/agent-guard`` package holding this file.
    That holds whether the hook runs from an installed plugin, a framework
    checkout, or an adopter's snapshot — and does not hold for a standalone copy
    of this one file, which is why the result is optional rather than a path
    computed by counting ``parents``.
    """
    for parent in Path(__file__).resolve().parents:
        if ((parent / "skills").is_dir() or (parent / "plugins").is_dir()) and (
            parent / "tools" / "agent-guard"
        ).is_dir():
            return parent
    return None


#: The plugin that ships this engine, as named in a marketplace's plugin cache.
ENGINE_PLUGIN = "magpie-agent-guard"


def installed_plugin_guard_dirs() -> list[Path]:
    """Skill guards of the family plugins installed beside this engine's plugin.

    A marketplace install caches every plugin on its own, as
    ``<marketplace>/<plugin>/<version>/``, so the plugins whose skills own guards
    are siblings of this one rather than a framework tree above it. Each sibling's
    copy at this engine's version is used, since the families are released
    together; failing that, its most recently installed version. Empty when the
    engine is not running from such a cache.
    """
    dirs: list[Path] = []
    for plugin, chosen in _installed_family_plugins():
        if plugin != ENGINE_PLUGIN:
            dirs.extend(sorted(chosen.glob("skills/*/guards")))
    return dirs


def _installed_family_plugins() -> list[tuple[str, Path]]:
    """``(plugin, version directory)`` for every plugin cached beside this
    engine's own, ``<marketplace>/<plugin>/<version>/``: each one's copy at this
    engine's version, else its most recently installed one. Empty when the
    engine is not running from such a cache."""
    for plugin_root in Path(__file__).resolve().parents:
        if (plugin_root / ".claude-plugin").is_dir():
            break
    else:
        return []
    if plugin_root.parent.name != ENGINE_PLUGIN:
        return []
    found: list[tuple[str, Path]] = []
    for plugin in sorted(plugin_root.parent.parent.iterdir()):
        if not plugin.is_dir():
            continue
        installed = [v for v in plugin.iterdir() if (v / ".claude-plugin").is_dir()]
        same = plugin / plugin_root.name
        if same in installed:
            found.append((plugin.name, same))
        elif installed:
            found.append((plugin.name, max(installed, key=lambda v: v.stat().st_mtime)))
    return found


def guard_dirs() -> list[Path]:
    """Directories scanned for contributed guards: ``$MAGPIE_GUARD_DIRS`` entries,
    then every ``plugins/*/skills/*/guards`` and ``skills/*/guards`` in the framework
    tree this file runs from, or, from a marketplace install, the skill guards of
    the sibling family plugins; then the ``guards.d`` sibling of this file."""
    dirs: list[Path] = []
    env = os.environ.get(GUARD_DIRS_ENV)
    if env:
        dirs.extend(Path(p) for p in env.split(os.pathsep) if p)
    if (root := framework_root()) is not None:
        dirs.extend(sorted((root / "plugins").glob("*/skills/*/guards")))
        dirs.extend(sorted((root / "skills").glob("*/guards")))
    else:
        dirs.extend(installed_plugin_guard_dirs())
    dirs.append(Path(__file__).resolve().parent / "guards.d")
    seen: set[Path] = set()
    out: list[Path] = []
    for d in dirs:
        if d.is_dir():
            real = d.resolve()
            if real not in seen:
                seen.add(real)
                out.append(d)
    return out


def discover_guards() -> list[tuple[Callable[[GuardContext], str | None], set[str] | None]]:
    """Load contributed guards from the guard dirs. Each is returned with its
    declared ``TRIGGERS`` set (or None to mean "any guarded command"). A guard
    file that fails to import is skipped — a broken contribution must never break
    the user's shell."""
    found: list[tuple[Callable[[GuardContext], str | None], set[str] | None]] = []
    for directory in guard_dirs():
        for path in sorted(directory.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"_agentguard_{path.stem}", path)
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception:
                continue
            fn = getattr(module, "guard", None)
            if not callable(fn):
                continue
            triggers = getattr(module, "TRIGGERS", None)
            found.append((fn, set(triggers) if triggers else None))
    return found


# --------------------------------------------------------------------------- #
# Dispatch / entry point
# --------------------------------------------------------------------------- #


def dispatch(
    command: str,
    cwd: str | None = None,
    transcript_path: str | None = None,
    *,
    extra_vetted_read_roots: Collection[str] = (),
) -> str | None:
    """Return a deny reason for ``command``, or None to allow it.

    ``transcript_path`` is the Claude Code session transcript, when the hook
    has one (see guard_vetted_ops_caller). ``extra_vetted_read_roots`` are the
    absolute vetted-ops roots the harness's own hook rewrites the stable ``~``
    path to (Codex, see guard_vetted_ops_spelling); a launch from one of them
    is let through as if it were spelled with ``~``.
    """
    if not command:
        return None
    contributed: list[tuple[Callable[[GuardContext], str | None], set[str] | None]] | None = None
    segments = split_segments(command)
    for seg in segments:
        if seg.untokenised and not seg.override():
            word = seg.parse_head
            subject = f"names `{word}`" if word else "contains a possible command expansion"
            return (
                f"agent-guard[parse]: this command {subject}, but its quoting cannot be parsed "
                "(an unbalanced quote or a trailing backslash). Simplify the quoting so the "
                "guards can see what runs."
            )
        if seg.unparsed and not seg.override():
            return (
                "agent-guard[wrapper]: this command runs behind a wrapper the guards cannot parse "
                "(`env`, `command`, `exec`, `nohup`, `time`, `nice`, `timeout`, `xargs`, `stdbuf`, "
                "`setsid`, `builtin`, a shell `-c` string inside another, or a `git -c alias.…` "
                "it cannot expand), so they cannot see what it runs. Run the command without the "
                "wrapper (inline `NAME=value` assignments work on their own)."
            )
        if seg.argv and seg.argv[0] in EXCLUDED_SCRIPTS:
            # Its spelling rule accepts only the literal stable path, so an
            # expanded head is refused there, with the spelling to use.
            reason = guard_excluded_script_spelling(seg)
            if reason:
                return reason
            continue
        # Before the `uv` rule, which is keyed on the basename: `${CMD}/uv` has
        # the basename `uv`, yet the shell splits `$CMD` into words and may run `git`.
        if (
            seg.head
            and not _LITERAL_HEAD_RE.fullmatch(seg.head)
            and seg.head not in ("[", "[[")
            and not seg.override()
        ):
            return (
                "agent-guard[expansion]: this command's name is built by an expansion or a glob "
                f"(`{seg.head}`), so the guards cannot see which command runs. "
                "Spell the command name out."
            )
        reason = guard_cloud_cli(
            seg, standalone=len(segments) == 1, extra_vetted_read_roots=extra_vetted_read_roots
        )
        if reason:
            return reason
        if seg.argv and seg.argv[0] in ("uv", "uvx"):
            # `command_kinds` still tags the label operations a contributed
            # guard enforces, so those reach it like their `gh` form.
            reason = guard_vetted_ops_spelling(seg, cwd, extra_vetted_read_roots) or guard_vetted_ops_caller(
                seg, transcript_path
            )
            if reason:
                return reason
        kinds = command_kinds(seg)
        if not kinds:
            continue  # fast path — non-guarded command family
        # Docker has only the gateway-specific rule. Skip universal git
        # checks and contributed guard discovery on ordinary Docker calls.
        if kinds & _DOCKER_HEADS:
            reason = guard_buildx_security(seg, cwd)
            if reason:
                return reason
            continue
        # Bundled guards (trusted, in-process; each self-filters its command).
        for builtin in BUILTIN_GUARDS:
            try:
                reason = builtin(seg, cwd)
            except Exception:
                continue
            if reason:
                return reason
        # Contributed guards, discovered lazily once per command.
        if contributed is None:
            contributed = discover_guards()
        ctx = GuardContext(seg, cwd)
        for fn, triggers in contributed:
            if triggers is not None and not (triggers & kinds):
                continue
            try:
                reason = fn(ctx)
            except Exception:
                continue
            if reason:
                return reason
    return guard_chained_exclusion(segments)


def vetted_ops_ask(command: str, home: str | None = None) -> str | None:
    """A reason to confirm a vetted-ops launch whose code the agent could have edited, or None.

    The dispatchers run outside the sandbox from ``~/.claude/magpie/<tool>``.
    The plugin cache and a pinned snapshot's copy both sit under ``~/.claude/``,
    which the sandbox cannot write. A framework checkout links that path into its
    own ``tools/`` instead, so its code is the agent's to edit: every launch
    through such a link must be confirmed, even `vetted-op-read`, which the
    permission rules otherwise allow without asking. `vetted-op-checks` runs
    inside the sandbox and is never asked about.
    """
    root = Path(home or os.path.expanduser("~"))
    protected = os.path.realpath(root / ".claude")
    # The absolute spellings of the stable path the guards let through: the
    # expanded home form, and the roots Codex's own rewrite hook substitutes.
    absolute_roots = {root / ".claude" / "magpie"} | {
        Path(r).parent for r in (_codex_stable_roots() if home is None else set())
    }
    for seg in split_segments(command):
        launch = _vetted_launch(seg.argv)
        if launch is None:
            continue
        _option, base, entry, _index = launch
        base = base.rstrip("/\\")
        base_path = Path(base)
        if base.startswith(VETTED_STABLE_BASE):
            path = root / ".claude" / "magpie" / base[len(VETTED_STABLE_BASE) :]
        elif base_path.is_absolute() and any(
            base_path == r or r in base_path.parents for r in absolute_roots
        ):
            path = base_path
        else:
            continue  # any other spelling is guard_vetted_ops_spelling's to refuse
        if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
            continue
        resolved = os.path.realpath(path)
        if os.path.commonpath([resolved, protected]) != protected:
            return (
                f"agent-guard[vetted-ops-source]: `{entry}` would run outside the sandbox from "
                f"{resolved}, a framework checkout the agent can edit. Confirm only if that code "
                "is what you expect to run."
            )
    return None


class Verdict(NamedTuple):
    """What the engine decided about a command: ``deny`` or ``ask``, and why."""

    decision: Literal["deny", "ask"]
    reason: str


def evaluate(
    command: str,
    cwd: str | None = None,
    *,
    can_ask: bool,
    transcript_path: str | None = None,
    extra_vetted_read_roots: Collection[str] = (),
) -> Verdict | None:
    """The one route from an adapter into the engine: a verdict, or None to allow.

    Runs :func:`dispatch`, then :func:`vetted_ops_ask`. ``can_ask`` says whether
    the harness's hook can ask the user; where it cannot, a launch that would be
    asked about is refused instead, with the override named. The other
    arguments are passed to :func:`dispatch`. Each adapter renders the verdict
    in its own hook format.
    """
    reason = dispatch(command, cwd, transcript_path, extra_vetted_read_roots=extra_vetted_read_roots)
    if reason:
        return Verdict("deny", reason)
    ask = vetted_ops_ask(command)
    if not ask:
        return None
    if can_ask:
        return Verdict("ask", ask)
    return Verdict(
        "deny",
        ask.replace("Confirm only if", "This harness cannot ask, so it is refused; run it only if")
        + " Override: MAGPIE_ALLOW_VETTED_PATH=1.",
    )


# --------------------------------------------------------------------------- #
# vetted-git-redirect: a plain branch-moving `git` command inside the sandbox
#
# The sandbox keeps the harness files read-only (`.claude/` settings, hooks and
# skills, the other harnesses' skill directories, `.mcp.json`, plugin
# manifests, the vetted-ops policy and its `harness_paths`). A rebase, merge,
# pull, switch or branch checkout whose new commit changes one of them fails
# half-way: git has already rewritten the rest of the working tree, and HEAD
# and the index stay behind. `vetted-op-git` runs the same moves outside the
# sandbox, so the guard names it before the plain command runs.
# --------------------------------------------------------------------------- #

VETTED_GIT_OVERRIDE = "MAGPIE_ALLOW_SANDBOXED_GIT"
VETTED_GIT_LAUNCH = "uvx --from ~/.claude/magpie/vetted-ops vetted-op-git --caller <skill>"
#: Where Claude Code reads managed settings, highest precedence first.
CLAUDE_MANAGED_DIRS = (Path("/Library/Application Support/ClaudeCode"), Path("/etc/claude-code"))
#: Options that act on a rebase / merge already under way, not start one.
_GIT_IN_PROGRESS = {
    "rebase": frozenset({"--abort", "--quit", "--continue", "--skip", "--edit-todo", "--show-current-patch"}),
    "merge": frozenset({"--abort", "--quit", "--continue"}),
}
_GIT_HELP = frozenset({"-h", "--help"})
_SWITCH_CREATE = frozenset({"-c", "-C", "--create", "--force-create", "--orphan"})
_CHECKOUT_CREATE = frozenset({"-b", "-B", "--orphan"})
#: `git checkout` forms that restore files, never move HEAD.
_CHECKOUT_RESTORE = frozenset({"-p", "--patch"})
_CHECKOUT_VALUE_OPTIONS = frozenset({"-b", "-B", "--orphan", "--pathspec-from-file"})


def _read_json_file(path: Path) -> dict[str, object]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def claude_settings_layers(
    project_dir: Path, home: Path, managed_dirs: tuple[Path, ...] | None = None
) -> list[dict[str, object]]:
    """Claude Code's settings files that exist, highest precedence first.

    Managed settings (a `managed-settings.json` and its `managed-settings.d/`
    drop-ins), then the project's `settings.local.json` and `settings.json`,
    then the user's. A file that is missing or not valid JSON counts as empty.
    """
    paths: list[Path] = []
    for managed in CLAUDE_MANAGED_DIRS if managed_dirs is None else managed_dirs:
        paths.append(managed / "managed-settings.json")
        drop_ins = managed / "managed-settings.d"
        if drop_ins.is_dir():
            paths.extend(sorted(drop_ins.glob("*.json"), reverse=True))
    user_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    paths += [
        project_dir / ".claude" / "settings.local.json",
        project_dir / ".claude" / "settings.json",
        user_dir / "settings.json",
    ]
    return [layer for layer in (_read_json_file(p) for p in paths) if layer]


def _sandbox_setting(layers: list[dict[str, object]], key: str) -> object:
    """The first value of ``sandbox.<key>`` in ``layers``, or None when no layer sets it."""
    for layer in layers:
        sandbox = layer.get("sandbox")
        if isinstance(sandbox, dict) and key in sandbox:
            return sandbox[key]
    return None


def _excluded_patterns(layers: list[dict[str, object]]) -> list[str]:
    """Every `sandbox.excludedCommands` entry: Claude Code merges the lists of all layers."""
    found: list[str] = []
    for layer in layers:
        sandbox = layer.get("sandbox")
        entries = sandbox.get("excludedCommands") if isinstance(sandbox, dict) else None
        if isinstance(entries, list):
            found += [e for e in entries if isinstance(e, str)]
    return found


def _excluded_match(pattern: str, command: str) -> bool:
    """Whether the `excludedCommands` entry ``pattern`` names ``command``."""
    import fnmatch

    pattern = pattern.strip()
    if pattern.endswith(":*"):
        prefix = pattern[:-2]
        return command == prefix or command.startswith(prefix + " ")
    if "*" in pattern:
        return fnmatch.fnmatchcase(command, pattern) or (pattern.endswith(" *") and command == pattern[:-2])
    return command == pattern or command.startswith(pattern + " ")


def _runs_excluded(segments: list[Segment], patterns: list[str]) -> bool:
    """Whether Claude Code would run this line outside the sandbox through `excludedCommands`.

    An exclusion applies only to a line every part of which is `cd …` or an
    excluded command, with no redirection; anything else runs sandboxed.
    """
    if not patterns:
        return False
    for seg in segments:
        if any(_REDIRECTION_RE.fullmatch(tok) for tok in seg.argv[1:]) or seg.wrapped or seg.env:
            return False
        if seg.argv[:1] == ["cd"]:
            continue
        text = " ".join(seg.argv)
        if not any(_excluded_match(p, text) for p in patterns):
            return False
    return True


def claude_sandboxed(
    command: str,
    tool_input: dict[str, object],
    project_dir: Path,
    home: Path,
    managed_dirs: tuple[Path, ...] | None = None,
) -> bool:
    """Whether Claude Code would run ``command`` inside its sandbox.

    The sandbox must be enabled in the settings; a `dangerouslyDisableSandbox`
    call runs outside it unless `sandbox.allowUnsandboxedCommands` is false;
    and a line `sandbox.excludedCommands` covers runs outside it too.
    """
    layers = claude_settings_layers(project_dir, home, managed_dirs)
    if _sandbox_setting(layers, "enabled") is not True:
        return False
    if tool_input.get("dangerouslyDisableSandbox") is True and (
        _sandbox_setting(layers, "allowUnsandboxedCommands") is not False
    ):
        return False
    return not _runs_excluded(split_segments(command), _excluded_patterns(layers))


def _policy_source() -> ModuleType | None:
    """The shared policy resolver (`policy_source`), or None when the engine runs without it.

    Imported lazily: the engine also runs as a single file, with no sibling to import.
    """
    try:
        from agent_guard import policy_source
    except ImportError:
        return None
    return policy_source


def _approved_git_policy(root: Path, home: Path) -> bool:
    """Whether `vetted-op-git` would act on the policy discovered from ``root``, with `[git]` values.

    The policy is found the way the dispatcher finds it (`policy_source.discover_optional`:
    the committed layer, then a protected personal layer) and must be, byte for byte,
    the checkout's own approved copy in `~/.config/apache-magpie/vetted-ops/`, as the
    write entry points require (`policy_source.is_approved`): an unapproved policy makes every
    vetted operation refuse, so naming one would send the agent to a command that
    fails too. It must also give git operations values: a `[git]` table, or the
    operator's own `operator-git.toml` table for its upstream. Anything missing,
    unreadable or tampered with counts as no: this guard only advises.
    """
    ps = _policy_source()
    if ps is None:
        return False
    try:
        found = ps.discover_optional(root, personal_layers(root))
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False
    if found is None:
        return False
    data = found[1]
    approved = ps.approved_dir(home)
    checkout = ps.checkout_root(root, main_worktree=main_worktree)
    if not ps.is_approved(data, approved, checkout):
        return False
    try:
        raw = ps.parse_toml(data, "the vetted-ops policy")
        if isinstance(raw.get("git"), dict):
            return True
        upstream = ps.upstream_of(raw)
        table = ps.read_regular_file(approved / ps.OPERATOR_GIT_FILE)
        if table is None:
            return False
        return isinstance(ps.parse_toml(table, ps.OPERATOR_GIT_FILE).get(upstream), dict)
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False


def _checkout_target(argv: list[str], idx: int, cwd: str | None) -> str | None:
    """`create` or `switch` for a `git checkout` that moves HEAD, None for a file restore."""
    rest = argv[idx + 1 :]
    if "--" in rest or any(t in _CHECKOUT_RESTORE or t.startswith("--pathspec-from-file") for t in rest):
        return None
    if any(t in _CHECKOUT_CREATE for t in rest):
        return "create"
    positionals: list[str] = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _CHECKOUT_VALUE_OPTIONS:
            i += 2
            continue
        if not tok.startswith("-") or tok == "-":
            positionals.append(tok)
        i += 1
    if "--detach" in rest and len(positionals) <= 1:
        return "switch"
    if len(positionals) != 1:
        return None  # nothing to switch to, or `<tree-ish> <path>…`: a file restore
    target = positionals[0]
    if target == "-":
        return "switch"
    # One word is a branch or commit when git resolves it as one, else a path.
    start = str(_git_start_dir(argv, idx, cwd))
    if _run(["git", "rev-parse", "--verify", "--quiet", f"{target}^{{commit}}"], cwd=start):
        return "switch"
    return None


def _vetted_git_op(seg: Segment, cwd: str | None) -> tuple[str, str] | None:
    """The plain command ``seg`` runs and the vetted operation to use instead, or None."""
    idx = git_subcommand_index(seg.argv)
    if idx is None:
        return None
    sub = seg.argv[idx]
    rest = seg.argv[idx + 1 :]
    if any(t in _GIT_HELP for t in rest):
        return None
    if sub in _GIT_IN_PROGRESS and any(t in _GIT_IN_PROGRESS[sub] for t in rest):
        return None
    if sub == "rebase":
        return (
            "git rebase",
            (
                "`git-rebase <worktree> <onto> <expected>` (`onto` a full SHA on upstream's `pr_base`, "
                "`expected` the branch's current full SHA; finish a conflicting one with `git-cherry-pick`)"
            ),
        )
    if sub == "merge":
        return (
            "git merge",
            (
                "`git-merge-upstream <worktree> <onto> <expected> <pr>` to merge upstream's `pr_base` "
                "into a topic branch (`pr` a pull request number, or `none` for your own branch)"
            ),
        )
    if sub == "pull":
        return (
            "git pull",
            (
                "`git-fetch <checkout> <branch>` and then `git-rebase <worktree> <onto> <expected>` for a topic "
                "branch, or `git-worktree-sync <worktree> <commit>` to move a clean worktree to the fetched commit"
            ),
        )
    if sub == "switch":
        if any(t in _SWITCH_CREATE for t in rest):
            return (
                "git switch -c",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if not [t for t in rest if not t.startswith("-") or t == "-"]:
            return None  # `git switch` alone switches nothing
        return "git switch", "`git-switch <worktree> <branch>`"
    if sub == "checkout":
        kind = _checkout_target(seg.argv, idx, cwd)
        if kind == "create":
            return (
                "git checkout -b",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if kind == "switch":
            return "git checkout <branch>", "`git-switch <worktree> <branch>`"
    return None


def vetted_git_ask(
    command: str,
    cwd: str | None,
    tool_input: dict[str, object],
    *,
    home: str | None = None,
    project_dir: str | None = None,
    managed_dirs: tuple[Path, ...] | None = None,
) -> str | None:
    """A reason to confirm a plain branch-moving `git` command Claude Code would run sandboxed, or None.

    It asks only when the line runs inside the sandbox and the project's
    vetted-ops policy is approved and configures git operations, so the
    vetted operation it names is one that can run here.
    """
    segments = split_segments(command)
    found: list[tuple[Segment, str, str]] = []
    for seg in segments:
        if not seg.argv or guarded_head(seg.argv) != "git":
            continue
        op = _vetted_git_op(seg, cwd)
        if op is not None and not seg.override(VETTED_GIT_OVERRIDE):
            found.append((seg, *op))
    if not found:
        return None
    root_home = Path(home or os.path.expanduser("~"))
    base = Path(cwd) if cwd else Path.cwd()
    session = Path(project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or _find_repo_root(base) or base)
    if not claude_sandboxed(command, tool_input, session, root_home, managed_dirs):
        return None
    for seg, plain, vetted in found:
        idx = git_subcommand_index(seg.argv)
        start = _git_start_dir(seg.argv, idx, cwd) if idx is not None else base
        root = _find_repo_root(start)
        if root is None or not _approved_git_policy(root, root_home):
            continue
        return (
            f"agent-guard[vetted-git-redirect]: `{plain}` would run inside the sandbox, which keeps the "
            "harness files read-only (`.claude/` settings, hooks and skills, the other harnesses' skill "
            "directories, `.mcp.json`, plugin manifests, the vetted-ops policy and its `harness_paths`). "
            "If the new commit changes one of them, git fails half-way and leaves the working tree out of "
            "step with HEAD and the index. Use the vetted operation instead, which runs outside the sandbox: "
            f"`{VETTED_GIT_LAUNCH} …` with {vetted}; `vetted-op-git list-ops` lists them all. "
            "Confirm the plain command only if no harness file differs between the two commits. "
            f"Override: {VETTED_GIT_OVERRIDE}=1."
        )
    return None


def _emit_deny(reason: str) -> None:
    _emit_decision("deny", reason)


def _emit_decision(decision: str, reason: str) -> None:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    sys.stdout.write("\n")


def _bash_event(event: object) -> tuple[str, str | None, dict[str, Any]] | None:
    """The command, cwd and tool input of a Claude-shaped ``Bash`` event, or None."""
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return None
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    cwd = event.get("cwd")
    return str(tool_input.get("command", "")), cwd if isinstance(cwd, str) else None, tool_input


def _claude_event(event: object) -> int:
    """Handle one parsed Claude Code ``PreToolUse`` event."""
    parsed = _bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, tool_input = parsed
    transcript = event.get("transcript_path") if isinstance(event, dict) else None
    verdict = evaluate(
        command, cwd, can_ask=True, transcript_path=transcript if isinstance(transcript, str) else None
    )
    if verdict is None:
        # Claude Code's own settings say whether the line runs sandboxed.
        try:
            ask = vetted_git_ask(command, cwd, tool_input)
        except Exception:
            ask = None  # an advisory check: never break the shell
        if ask:
            verdict = Verdict("ask", ask)
    if verdict:
        _emit_decision(verdict.decision, verdict.reason)
    return ALLOW_EXIT


def _codex_event(event: object) -> int:
    """Handle one parsed Codex ``PreToolUse`` event (Claude's schema).

    Codex does not honour ``ask`` from a hook, so a launch Claude Code would ask
    about is refused. Its transcript is in its own format and is not read.
    """
    parsed = _bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, _tool_input = parsed
    verdict = evaluate(command, cwd, can_ask=False, extra_vetted_read_roots=_codex_stable_roots())
    if verdict:
        _emit_deny(verdict.reason)
    return ALLOW_EXIT


def main() -> int:
    """Claude Code ``PreToolUse`` entry point."""
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return _claude_event(event)


def codex_main() -> int:
    """Codex's native Bash hook shares Claude's event and denial schema.

    Unified exec is reported as Bash with tool_input.command by Codex.
    Never emit an allow decision: ordinary commands still need the native
    sandbox and exec-policy approval checks. Malformed input follows the
    shared fail-open contract; this hook is not a sandbox replacement.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
        return ALLOW_EXIT
    return _codex_event(event)


# Exit codes for the harness-neutral entry point (``--opencode`` and any future
# harness whose hook blocks on a non-zero child exit): 0 = allow, DENY = block.
ALLOW_EXIT = 0
DENY_EXIT = 2
# Usage error (no command supplied to ``--check`` / ``--exec``). Deliberately
# distinct from DENY_EXIT so a wrapper testing ``$? -eq 2`` for a *policy* deny
# never mistakes a misinvocation for a block. Matches sysexits ``EX_USAGE``.
USAGE_EXIT = 64
# Cap on ``--exec`` self-re-entry. A wrapper named e.g. ``git`` placed earlier on
# ``$PATH`` that calls ``--exec git`` will have ``os.execvp`` re-resolve the bare
# name back to itself and loop; this bound turns that runaway into a clear error.
_EXEC_DEPTH_VAR = "_AGENT_GUARD_EXEC_DEPTH"
_EXEC_DEPTH_MAX = 20


def opencode_main() -> int:
    """Harness-neutral entry point used by the OpenCode plugin.

    Reads a minimal ``{"command": "...", "cwd": "..."}`` JSON object on stdin —
    the shape the OpenCode ``tool.execute.before`` plugin forwards for the
    ``bash`` tool — and runs the **same** :func:`dispatch` core that backs the
    Claude Code hook. On a deny it writes the reason to stdout and exits
    ``DENY_EXIT``; the plugin turns that non-zero exit into a thrown error that
    aborts the tool call. On allow (or any malformed input) it exits
    ``ALLOW_EXIT`` — fail-open, exactly like the Claude path, so a guard glitch
    never wedges the user's session.

    The guard *decisions* are therefore identical across harnesses; only this
    thin I/O shell differs from :func:`main`.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    if not isinstance(event, dict):
        return ALLOW_EXIT
    command = str(event.get("command", ""))
    cwd = event.get("cwd")
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        sys.stdout.write(reason + "\n")
        return DENY_EXIT
    return ALLOW_EXIT


def kiro_main() -> int:
    """Harness-neutral entry point for Kiro CLI's ``preToolUse`` hook.

    Reads Kiro's hook event on stdin — ``{"tool_name": "...", "tool_input":
    {"command": "..."}, "cwd": "..."}`` — matches the shell tool
    (``execute_bash`` / its ``shell`` alias / ``execute_cmd``), and runs the
    **same** :func:`dispatch` core as every other harness. On a deny it writes
    the reason to **stderr** (which Kiro returns to the model) and exits
    ``DENY_EXIT`` (2 = block for ``PreToolUse``); on allow, a non-shell tool, or
    any malformed input it exits ``ALLOW_EXIT`` — fail-open, exactly like the
    Claude and OpenCode paths. Only this thin I/O shell differs; the guard
    decisions are identical across harnesses.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    if not isinstance(event, dict):
        return ALLOW_EXIT
    if event.get("tool_name") not in ("execute_bash", "shell", "execute_cmd"):
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return ALLOW_EXIT
    command = str(tool_input.get("command", ""))
    cwd = event.get("cwd")
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        sys.stderr.write(reason + "\n")
        return DENY_EXIT
    return ALLOW_EXIT


def antigravity_main() -> int:
    """Translate Antigravity's ``PreToolUse`` hook event to the shared guard core.

    Antigravity pipes ``{"toolCall": {"name": "run_command", "args":
    {"CommandLine": "...", "Cwd": "..."}}, "workspacePaths": [...], ...}`` on
    stdin and reads a JSON decision from stdout. A deny is
    ``{"decision": "deny", "reason": ...}``, which blocks the call and returns
    the reason to the model. Everything else prints ``{"decision": "allow"}``,
    which defers to the user's permission rules rather than approving the call.
    Malformed and non-shell events allow, matching the other adapters'
    fail-open contract.

    The hook runs with its ``hooks.json`` directory as the working directory,
    so Git checks use the command's ``Cwd`` when present, else the first
    workspace root.
    """
    allow = json.dumps({"decision": "allow"})
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    tool_call = event.get("toolCall") if isinstance(event, dict) else None
    if not isinstance(tool_call, dict) or tool_call.get("name") != "run_command":
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    args = tool_call.get("args")
    command = args.get("CommandLine") if isinstance(args, dict) else None
    if not isinstance(args, dict) or not isinstance(command, str):
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    cwd = args.get("Cwd")
    if not isinstance(cwd, str) or not cwd:
        roots = event.get("workspacePaths")
        cwd = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else None
    verdict = evaluate(command, cwd, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}) + "\n")
        return ALLOW_EXIT
    sys.stdout.write(allow + "\n")
    return ALLOW_EXIT


# Read-only commands the Copilot adapter answers ``allow`` for, so they never
# prompt (PRINCIPLES.md §1, "Avoiding prompt fatigue"). Matching is on parsed
# argv of a single simple command only: any shell metacharacter, redirection,
# substitution, chaining or glob character (`*`, `?`, `[`) falls back to
# Copilot's normal prompt, so every word runs exactly as it was matched.
_COPILOT_SHELL_META = re.compile(r"[;&|<>`$()\n\r\\{}*?\[]")
_COPILOT_GH_READ = {
    ("pr", "view"), ("pr", "list"), ("pr", "diff"), ("pr", "checks"),
    ("issue", "view"), ("issue", "list"),
    ("repo", "view"), ("repo", "list"),
    ("run", "view"), ("run", "list"),
    ("workflow", "view"), ("workflow", "list"),
    ("release", "view"), ("release", "list"),
    ("label", "list"), ("cache", "list"),
}  # fmt: skip
_COPILOT_GH_API_WRITE = re.compile(r"^(-X|--method|-f|-F|--field|--raw-field|--input)(=.*)?$|^-[XfF].+")
_COPILOT_GIT_READ = {
    "status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "describe",
    "merge-base", "cat-file", "rev-list", "shortlog", "ls-remote",
}  # fmt: skip
_COPILOT_GIT_FLAG_DENY = {"--output", "--ext-diff", "--textconv", "--exec-path"}
# The two launch shapes of the read-only dispatcher the allowlist accepts, word
# for word, before ``--caller <name>``.
_COPILOT_VETTED_READ_PREFIXES = (
    ["uvx", "--from", "~/.claude/magpie/vetted-ops", "vetted-op-read"],
    ["uv", "run", "--project", "~/.claude/magpie/vetted-ops", "vetted-op-read"],
)
# The launch words as the command line spells them: unquoted, so the shell
# expands the `~` the way the sandbox exclusion names it.
_COPILOT_VETTED_READ_RAW = tuple(
    re.compile(r"\s*" + r"\s+".join(re.escape(word) for word in prefix) + r"\s")
    for prefix in _COPILOT_VETTED_READ_PREFIXES
)
_COPILOT_VETTED_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# The dispatcher's own ``--save`` name rule (vetted_ops.ops._SAVE_NAME).
_COPILOT_VETTED_SAVE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _copilot_vetted_read(command: str, argv: list[str]) -> bool:
    """True when *argv* is exactly ``<prefix> --caller <name> [--save <file>]
    [--dry-run] <operation> [<param>…]`` for one of
    :data:`_COPILOT_VETTED_READ_PREFIXES`, with no option after the operation,
    and *command* spells the prefix with unquoted words.
    Any other option of the dispatcher (``--config``, ``--policy-from``), a
    ``--caller=`` spelling, a quoted prefix word or a word added to the prefix
    is not matched."""
    for prefix, raw in zip(_COPILOT_VETTED_READ_PREFIXES, _COPILOT_VETTED_READ_RAW, strict=True):
        if argv[: len(prefix)] != prefix:
            continue
        if not raw.match(command):
            return False
        rest = argv[len(prefix) :]
        if rest[:1] != ["--caller"] or len(rest) < 3 or not _COPILOT_VETTED_NAME.fullmatch(rest[1]):
            return False
        rest = rest[2:]
        seen: set[str] = set()
        while rest and rest[0].startswith("-") and rest[0] not in seen:
            seen.add(rest[0])
            if rest[0] == "--dry-run":
                rest = rest[1:]
            elif rest[0] == "--save" and len(rest) > 1 and _COPILOT_VETTED_SAVE.fullmatch(rest[1]):
                rest = rest[2:]
            else:
                return False
        return (
            bool(rest)
            and bool(_COPILOT_VETTED_NAME.fullmatch(rest[0]))
            and not any(a.startswith("-") for a in rest[1:])
        )
    return False


def copilot_read_only(command: str) -> bool:
    """True when *command* is one simple, side-effect-free read.

    Deliberately narrow: the answer ``allow`` skips Copilot's own prompt, so
    anything uncertain returns False and keeps the default behaviour.
    """
    if _COPILOT_SHELL_META.search(command):
        return False
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if len(argv) < 2:
        return False
    head = os.path.basename(argv[0])
    if head == "gh":
        rest = [a for a in argv[1:] if not a.startswith("-")]
        if len(rest) >= 2 and (rest[0], rest[1]) in _COPILOT_GH_READ:
            return True
        if rest[:1] == ["search"] or rest[:2] == ["auth", "status"]:
            return True
        if rest[:1] == ["api"] and rest[1:2] != ["graphql"]:
            return not any(_COPILOT_GH_API_WRITE.match(a) for a in argv[2:])
        return False
    if head == "git":
        if any(a.split("=")[0] in _COPILOT_GIT_FLAG_DENY for a in argv):
            return False
        return argv[1] in _COPILOT_GIT_READ
    return _copilot_vetted_read(command, argv)


def _copilot_command(event: dict[str, object]) -> tuple[str, str | None] | None:
    """Extract ``(command, cwd)`` from either Copilot payload shape."""
    name = event.get("tool_name", event.get("toolName"))
    if not isinstance(name, str) or name.lower() not in {"bash", "shell"}:
        return None
    args = event.get("tool_input", event.get("toolArgs"))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError, ValueError:
            return None
    if not isinstance(args, dict) or not isinstance(args.get("command"), str):
        return None
    cwd = event.get("cwd")
    return args["command"], cwd if isinstance(cwd, str) else None


def _copilot_emit(decision: str, reason: str) -> None:
    json.dump(
        {
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            },
        },
        sys.stdout,
    )
    sys.stdout.write("\n")


def copilot_main() -> int:
    """Copilot CLI ``PreToolUse`` adapter.

    Accepts both the PascalCase (Claude/VS Code-compatible) and camelCase
    payloads. A guard hit emits one ``deny`` decision; a provably read-only
    command emits ``allow`` so it does not prompt; everything else prints
    nothing and Copilot's normal permission flow decides. Malformed events are
    silent, like every other adapter.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    if not isinstance(event, dict):
        return ALLOW_EXIT
    parsed = _copilot_command(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd = parsed
    verdict = evaluate(command, cwd, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        _copilot_emit("deny", reason)
    elif copilot_read_only(command):
        _copilot_emit("allow", "magpie: read-only command")
    return ALLOW_EXIT


def _grok_event(event: object) -> int:
    """Handle one parsed Grok Build ``PreToolUse`` event."""
    if not isinstance(event, dict):
        return ALLOW_EXIT
    if event.get("toolName") != "run_terminal_command":
        return ALLOW_EXIT
    tool_input = event.get("toolInput")
    if not isinstance(tool_input, dict):
        return ALLOW_EXIT
    command = tool_input.get("command")
    if not isinstance(command, str):
        return ALLOW_EXIT

    cwd = event.get("cwd")
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        json.dump({"decision": "deny", "reason": reason}, sys.stdout)
        sys.stdout.write("\n")
        return DENY_EXIT

    return ALLOW_EXIT


def grok_main() -> int:
    """Translate Grok Build ``PreToolUse`` input to the shared guard core.

    Verified with Grok Build 1.0.46 (2765805b9442). ``PreToolUse`` supplies
    camelCase ``toolName`` / ``toolInput`` fields; the captured shell event uses
    ``run_terminal_command`` and carries the command in ``toolInput.command``.
    Relevant calls emit Grok's explicit JSON decision. Malformed or unrelated
    events stay silent and fail open inside the adapter.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return _grok_event(event)


_JUNIE_NATIVE_TOOLS = {"Read", "Write", "Edit", "apply_patch"}
_JUNIE_SENSITIVE_HOME_DIRS = (
    ".aws",
    ".ssh",
    ".docker",
    ".kube",
    ".config/gh",
    ".config/apache-magpie",
    ".config/gcloud",
    ".azure",
    ".junie",
)
_JUNIE_SENSITIVE_HOME_FILES = {".netrc", ".config/uv/uv.toml"}


def _junie_deny(reason: str) -> int:
    json.dump({"decision": "deny", "reason": reason}, sys.stdout)
    sys.stdout.write("\n")
    sys.stderr.write(reason + "\n")
    return DENY_EXIT


def _junie_path_candidates(path: str) -> tuple[Path, ...] | None:
    """Return the literal and resolved Junie file-tool path, or None if unsafe."""
    if not os.path.isabs(path):
        return None
    literal = Path(os.path.normpath(path))
    try:
        resolved = literal.resolve(strict=False)
    except OSError, RuntimeError:
        return None
    return (literal,) if resolved == literal else (literal, resolved)


def _junie_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root.resolve(strict=False))
        return True
    except OSError, RuntimeError, ValueError:
        return False


def _junie_sensitive_path(path: Path, home: Path) -> bool:
    if path.name == ".env" or path.name.startswith(".env."):
        return True
    if any(_junie_under(path, home / relative) for relative in _JUNIE_SENSITIVE_HOME_DIRS):
        return True
    return any(path == (home / relative).resolve(strict=False) for relative in _JUNIE_SENSITIVE_HOME_FILES)


def _junie_protected_write(path: Path, home: Path) -> str | None:
    if path.name == ".env" or path.name.startswith(".env."):
        return "environment files are protected from native writes"
    if any(
        _junie_under(path, home / relative)
        for relative in (
            ".junie",
            ".config/apache-magpie",
            ".local/share/apache-magpie/junie/agent-guard",
        )
    ):
        return "Junie and Magpie user configuration must be changed from your own terminal"
    if ".junie" in path.parts:
        return "project Junie configuration must be changed from your own terminal"
    return None


def _junie_native_path_reason(tool: str, path: str, cwd: str | None = None) -> str | None:
    if path.startswith("~/"):
        path = os.path.expanduser(path)
    elif not os.path.isabs(path) and cwd is not None and os.path.isabs(cwd):
        path = str(Path(cwd) / path)
    candidates = _junie_path_candidates(path)
    if candidates is None:
        return f"agent-guard[junie]: {tool} has an invalid or unresolved file path; refusing the native operation"
    home = Path.home().resolve(strict=False)
    for candidate in candidates:
        if tool == "Read" and _junie_sensitive_path(candidate, home):
            return f"agent-guard[junie]: reading sensitive path `{path}` is denied"
        if tool != "Read":
            if _junie_sensitive_path(candidate, home):
                return f"agent-guard[junie]: writing sensitive path `{path}` is denied"
            reason = _junie_protected_write(candidate, home)
            if reason:
                return f"agent-guard[junie]: {reason} (`{path}`)"
    return None


def _junie_patch_paths(patch: str) -> list[str] | None:
    """Extract paths from Junie's documented raw patch input; reject unknown shapes."""
    paths: list[str] = []
    lines = patch.splitlines()
    for index, line in enumerate(lines):
        for marker in (
            "*** Update File: ",
            "*** Add File: ",
            "*** Delete File: ",
            "*** Move to: ",
        ):
            if line.startswith(marker):
                path = line[len(marker) :].strip()
                if path:
                    paths.append(path)
                else:
                    return None
                break
        else:
            if line.startswith("--- ") and index + 1 < len(lines) and lines[index + 1].startswith("+++ "):
                for header in (line[4:], lines[index + 1][4:]):
                    name = header.split("\t", 1)[0].strip()
                    if name != "/dev/null":
                        if name.startswith(("a/", "b/")):
                            name = name[2:]
                        if name:
                            paths.append(name)
                        else:
                            return None
    return paths or None


def _junie_event(event: object) -> int:
    """Handle Junie CLI shell and documented native-file ``PreToolUse`` events."""
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        return _junie_deny("agent-guard[junie]: malformed PreToolUse event; refusing the tool call")
    tool = event.get("tool_name")
    if not isinstance(tool, str) or (tool != "Bash" and tool not in _JUNIE_NATIVE_TOOLS):
        return _junie_deny(f"agent-guard[junie]: unsupported tool event {tool!r}; refusing the tool call")
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return _junie_deny(f"agent-guard[junie]: malformed {tool} input; refusing the tool call")

    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str) or not command:
            return _junie_deny("agent-guard[junie]: malformed Bash command; refusing the tool call")
        cwd = event.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            return _junie_deny("agent-guard[junie]: malformed Bash working directory; refusing the tool call")
        verdict = evaluate(command, cwd, can_ask=False)
        reason = verdict.reason if verdict else None
        return _junie_deny(reason) if reason else ALLOW_EXIT

    if tool == "apply_patch":
        patch = tool_input.get("patch")
        cwd = event.get("cwd")
        if not isinstance(patch, str) or not isinstance(cwd, str) or not os.path.isabs(cwd):
            return _junie_deny("agent-guard[junie]: malformed apply_patch input; refusing the tool call")
        paths = _junie_patch_paths(patch)
        if paths is None:
            return _junie_deny("agent-guard[junie]: cannot validate apply_patch paths; refusing the patch")
        paths = [path if os.path.isabs(path) else str(Path(cwd) / path) for path in paths]
    else:
        path = tool_input.get("file_path")
        if not isinstance(path, str):
            return _junie_deny(f"agent-guard[junie]: malformed {tool} file path; refusing the tool call")
        cwd = event.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            return _junie_deny(
                f"agent-guard[junie]: malformed {tool} working directory; refusing the tool call"
            )
        paths = [path]

    for path in paths:
        reason = _junie_native_path_reason(tool, path, cwd if tool != "apply_patch" else None)
        if reason:
            return _junie_deny(reason)
    return ALLOW_EXIT


def junie_main() -> int:
    """Apply the shell guard and explicit sensitive-path checks to Junie events.

    Junie uses top-level ``decision`` and exit code 2 for a block, not Claude's
    ``hookSpecificOutput``. Malformed events fail closed; this adapter should be
    configured with ``blockOnError`` and ``strictJsonOutput`` as a second check.
    Native protection is limited to the documented ``file_path`` fields for
    ``Read``, ``Write`` and ``Edit``, plus parseable ``apply_patch`` paths. It
    does not establish coverage for ``Glob``, ``Grep`` or MCP tools.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return _junie_deny("agent-guard[junie]: invalid JSON event; refusing the tool call")
    return _junie_event(event)


def check_main(argv: list[str]) -> int:
    """Harness-neutral check-only entry point (``--check``).

    Takes the command to inspect as ``argv`` (the remaining arguments after the
    ``--check`` flag), joins them into a command string, and runs
    :func:`dispatch`. On a deny it writes the reason to *stdout* and exits
    ``DENY_EXIT``; on allow it exits ``ALLOW_EXIT`` silently.

    Stdout is used (matching the ``--opencode`` convention) so callers can
    capture the reason::

        reason=$(python3 agent-guard.py --check git push origin main)
        if [ $? -eq 2 ]; then echo "blocked: $reason"; exit 1; fi
        git push origin main

    **Fail-open on decision, like every other entry point:** a *present*
    command that matches no guard rule — or one the engine cannot evaluate
    (a :func:`dispatch` error) — returns ``ALLOW_EXIT`` so a misconfigured
    wrapper never hard-blocks the user. Invoking with **no command at all** is
    a usage error and returns ``USAGE_EXIT`` (not ``DENY_EXIT``), so a caller
    testing ``$? -eq 2`` for a policy deny never mistakes a misinvocation for a
    block.
    """
    if not argv:
        sys.stderr.write("agent-guard --check: no command specified\n")
        return USAGE_EXIT
    command = shlex.join(argv)
    cwd = os.getcwd()
    try:
        verdict = evaluate(command, cwd, can_ask=False)
        reason = verdict.reason if verdict else None
    except Exception as exc:  # fail-open: a guard glitch never blocks the user
        sys.stderr.write(f"agent-guard --check: guard engine error, allowing: {exc}\n")
        return ALLOW_EXIT
    if reason:
        sys.stdout.write(reason + "\n")
        return DENY_EXIT
    return ALLOW_EXIT


#: Characters ``cmd.exe`` acts on when it reads a batch file's command line,
#: which it does by its own rules rather than the ones ``shlex.join`` quoted for.
_BATCH_SPECIAL = frozenset('"%!^&|<>()\r\n')
_BATCH_SUFFIXES = (".bat", ".cmd")


def _windows_program(argv0: str, search_path: str) -> str | None:
    """The file ``--exec`` runs for ``argv0`` on Windows, or ``None``.

    As ``CreateProcess`` would, a name without an extension gets ``.exe``. An
    explicit path is taken as given; a bare name is looked up in the absolute
    entries of ``search_path`` only, never in the working directory, so a file
    in the opened project cannot stand in for the program that was checked.
    """
    name = argv0 if os.path.splitext(argv0)[1] else argv0 + ".exe"
    if os.path.dirname(argv0):
        found = os.path.abspath(name)
        return found if os.path.isfile(found) else None
    for directory in search_path.split(os.pathsep):
        if directory and os.path.isabs(directory):
            candidate = os.path.join(directory, name)
            if os.path.isfile(candidate):
                return candidate
    return None


def _windows_name_is_plain(argv0: str) -> bool:
    """Whether Windows opens the file ``argv0`` names, and no other.

    Windows drops trailing dots and spaces from a file name and reads
    ``name:stream`` as a data stream, so ``x.cmd.`` or ``x.cmd::$DATA`` would
    run ``x.cmd`` past an extension check.  A drive prefix sits before the
    last component and is not affected.
    """
    base = os.path.basename(argv0.replace("\\", "/"))
    return bool(base) and base == base.rstrip(". \t") and ":" not in base


def _run_on_windows(argv: list[str]) -> int:
    """Run an allowed command on Windows: resolved as above, no batch reparse."""
    if not _windows_name_is_plain(argv[0]):
        sys.stderr.write(
            f"agent-guard --exec: refusing to run {argv[0]!r}: a program name ending in a dot or a space, "
            "or holding ':' after the drive, is not run on Windows\n"
        )
        return 1
    program = _windows_program(argv[0], os.environ.get("PATH", ""))
    if program is None:
        sys.stderr.write(
            f"agent-guard --exec: {argv[0]}: not found on PATH (the working directory is not searched; "
            "pass a path to run a program from it)\n"
        )
        return 1
    if program.lower().endswith(_BATCH_SUFFIXES) and any(
        _BATCH_SPECIAL.intersection(arg) for arg in argv[1:]
    ):
        sys.stderr.write(
            f"agent-guard --exec: refusing to run batch file {program}: cmd.exe would read its arguments "
            'again, and one contains a character it acts on (" % ! ^ & | < > ( ) or a line break)\n'
        )
        return 1
    # `executable` picks the file; the command line keeps the name the guard saw.
    return subprocess.run(argv, executable=program, check=False).returncode


def exec_main(argv: list[str]) -> int:
    """Harness-neutral check-then-exec entry point (``--exec``).

    Takes the command to execute as ``argv`` (remaining arguments after
    ``--exec``), runs :func:`dispatch`, and either exec-replaces this process
    with the command (allow) or prints the deny reason to *stderr* and exits
    ``DENY_EXIT`` (deny). On allow the process image is replaced via
    :func:`os.execvp` (or executed via :func:`subprocess.run` on Windows, so
    arguments with spaces are quoted properly), so the command's own exit code
    and output are indistinguishable from a direct invocation. On Windows a
    bare name is resolved through ``PATH`` alone, never the working directory,
    and a ``.bat`` / ``.cmd`` target is refused when an argument carries a
    character ``cmd.exe`` would act on (see :func:`_run_on_windows`).

    Any harness or shell integration that can substitute this as the executor
    for ``git`` and ``gh`` commands enforces guard rules without a
    harness-specific hook adapter::

        # As a shell alias (project .bashrc / .zshrc). Safe: aliases are
        # invisible to os.execvp, so the bare name resolves to the real binary.
        alias git='python3 /path/to/agent-guard.py --exec git'
        alias gh='python3 /path/to/agent-guard.py --exec gh'

        # As a wrapper script named 'git' earlier on $PATH than the real one.
        # It MUST exec the real git by absolute path — otherwise --exec would
        # re-resolve the bare name 'git' through $PATH, find this wrapper again,
        # and loop. Adjust the path to your real git.
        #!/usr/bin/env bash
        exec python3 /path/to/agent-guard.py --exec /usr/bin/git "$@"

    On allow, ``argv[0]`` is passed to :func:`os.execvp`, which resolves a bare
    name through ``$PATH``; pass an absolute path when a same-named wrapper
    shadows the real binary (see above). As a backstop, runaway self-re-entry is
    bounded by ``_EXEC_DEPTH_MAX`` and turned into a clear error rather than an
    unbounded loop.

    **Fail-open on decision, like every other entry point:** if the guard
    engine itself errors (a :func:`dispatch` exception) the command is still
    executed. Invoking with no command is a usage error (``USAGE_EXIT``).
    """
    if not argv:
        sys.stderr.write("agent-guard --exec: no command specified\n")
        return USAGE_EXIT
    command = shlex.join(argv)
    cwd = os.getcwd()
    try:
        verdict = evaluate(command, cwd, can_ask=False)
        reason = verdict.reason if verdict else None
    except Exception as exc:  # fail-open: a guard glitch never blocks the user
        sys.stderr.write(f"agent-guard --exec: guard engine error, allowing: {exc}\n")
        reason = None
    if reason:
        sys.stderr.write(f"agent-guard: {reason}\n")
        return DENY_EXIT
    # Backstop against a same-named PATH wrapper re-resolving into agent-guard.
    depth = 0
    try:
        depth = int(os.environ.get(_EXEC_DEPTH_VAR, "0"))
    except ValueError:
        depth = 0
    if depth >= _EXEC_DEPTH_MAX:
        sys.stderr.write(
            "agent-guard --exec: refusing to exec — self-re-entry depth "
            f"({depth}) exceeded. A PATH wrapper is re-resolving the bare "
            "command name back to agent-guard; point it at the real binary by "
            "absolute path.\n"
        )
        return 1
    os.environ[_EXEC_DEPTH_VAR] = str(depth + 1)
    # On Windows, subprocess.run quotes arguments properly; on POSIX, execvp
    # replaces the process image on success; on failure either raises OSError
    # and control falls through to the explicit return below.
    try:
        if os.name == "nt":
            return _run_on_windows(argv)
        os.execvp(argv[0], argv)
    except OSError as exc:
        sys.stderr.write(f"agent-guard --exec: {exc}\n")
    return 1


def cli(argv: list[str] | None = None) -> int:
    """Route to the harness adapter named on the command line.

    No argument → inspect the parsed ``PreToolUse`` payload shape: Grok's
    camelCase ``toolName`` / ``toolInput`` routes to :func:`_grok_event`;
    Claude Code's snake_case ``tool_name`` / ``tool_input`` routes to
    :func:`_claude_event`.
    ``--opencode`` → the OpenCode adapter (:func:`opencode_main`).
    ``--pi`` / ``--goose`` → the Pi extension and the Goose hook, which use
    the same ``{"command", "cwd"}``
    transport (:func:`opencode_main`).
    ``--kiro`` → the Kiro CLI adapter (:func:`kiro_main`).
    ``--antigravity`` → the Antigravity adapter (:func:`antigravity_main`).
    ``--copilot`` → the Copilot CLI adapter (:func:`copilot_main`).
    ``--codex`` → the Codex native hook adapter (:func:`codex_main`).
    ``--grok`` → the Grok Build adapter (:func:`grok_main`).
    ``--junie`` → the Junie CLI adapter (:func:`junie_main`).
    ``--check <cmd…>`` → harness-neutral check-only (:func:`check_main`).
    ``--exec <cmd…>`` → harness-neutral check-then-exec (:func:`exec_main`).

    A single self-contained file thus serves every wired harness, so
    ``/magpie-setup`` ships one script and each harness (or wrapper) points its
    own hook at it.
    """
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "--codex":
        return codex_main()
    if args and args[0] in ("--opencode", "--pi", "--goose"):
        return opencode_main()
    if args and args[0] == "--kiro":
        return kiro_main()
    if args and args[0] == "--antigravity":
        return antigravity_main()
    if args and args[0] == "--copilot":
        return copilot_main()
    if args and args[0] == "--grok":
        return grok_main()
    if args and args[0] == "--junie":
        return junie_main()
    if not args:
        try:
            event = json.load(sys.stdin)
        except json.JSONDecodeError, ValueError:
            return ALLOW_EXIT
        if isinstance(event, dict) and event.get("toolName") == "run_terminal_command":
            return _grok_event(event)
        return _claude_event(event)
    if args and args[0] == "--check":
        return check_main(args[1:])
    if args and args[0] == "--exec":
        return exec_main(args[1:])
    return main()


_MIN_PYTHON = (3, 11)
_REEXEC_VAR = "_AGENT_GUARD_REEXEC"


def _reexec_under_supported_python() -> None:
    """Re-run this script under a 3.11+ interpreter when ``python3`` is older.

    Hooks invoke the engine as a bare ``python3``, which resolves through the
    user's ``PATH`` — often an activated project virtualenv pinned to an older
    Python. Look for a versioned ``python3.N`` instead of failing; when there is
    none, exit 1 with an actionable message rather than an ImportError
    traceback on every shell call.
    """
    if sys.version_info[:2] >= _MIN_PYTHON:
        # Drop the marker so commands the guard runs (``--exec``) do not
        # inherit it and skip the search in a nested guard run.
        os.environ.pop(_REEXEC_VAR, None)
        return
    import shutil

    found = ".".join(map(str, sys.version_info[:3]))
    if os.environ.get(_REEXEC_VAR):
        sys.stderr.write(
            f"agent-guard: needs Python 3.11+, but the interpreter it re-ran under is "
            f"{found} ({sys.executable}). The guard is NOT running. "
            "Check which python3.N is first on PATH.\n"
        )
        raise SystemExit(1)
    # Probes python3.20 down to python3.11; raise the upper bound when 3.21 ships.
    for minor in range(20, _MIN_PYTHON[1] - 1, -1):
        interpreter = shutil.which(f"python3.{minor}")
        if interpreter:
            os.environ[_REEXEC_VAR] = "1"
            os.execv(interpreter, [interpreter, os.path.abspath(__file__), *sys.argv[1:]])
    sys.stderr.write(
        f"agent-guard: needs Python 3.11+, but python3 is {found} ({sys.executable}) "
        "and no python3.11+ is on PATH. The guard is NOT running. "
        "Install Python 3.11+ or put a newer python3 first on PATH.\n"
    )
    raise SystemExit(1)


if __name__ == "__main__":
    _reexec_under_supported_python()
    raise SystemExit(cli())
