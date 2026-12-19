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
reached only through :func:`evaluate`; a thin per-harness adapter (one module
each under ``harnesses/``, routed to by :func:`cli`) translates that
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
``public-surface`` guard in ``skills/security-issue-fix/guards/``.

The hook fires on *every* ``Bash`` call, so this package is **stdlib-only** and
run as ``PYTHONPATH=<src> magpie-python -m agent_guard`` — never through
``uv run`` — and returns in a few milliseconds for any command that is not a
guarded ``gh`` / ``git commit`` / ``git push`` (the fast path). It is always
run as a package, so its helpers are ordinary sibling modules: ``layers``
(where a project's configuration lives), ``policy_source`` (the vetted-ops
policy resolver) and ``vetted_git`` (the ``vetted-git-redirect`` check).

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

import contextlib
import functools
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import stat
import string
import subprocess
import sys
import threading
import time
import tomllib
import types
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Literal, NamedTuple

# Run as a lone file — the pre-plugin ``~/.claude/scripts/agent-guard.py`` — the
# sibling imports below cannot resolve. Block with the way out rather than die on
# the import, which would let the command run unguarded: exit 2 for the harnesses
# that block on it, and for Antigravity, which ignores any non-zero exit, a deny
# decision on stdout with exit 0. This needs Python 3.14 to compile the file at
# all; on an older python3 it exits 1, which is why sandbox-lint rejects that
# registration.
if not __package__:
    if "--antigravity" in sys.argv[1:]:
        reason = (
            "agent-guard: blocked, this copy of the engine can no longer run on its own: it is a package"
            " (run as `PYTHONPATH=<src> magpie-python -m agent_guard --antigravity`)."
            " In your own terminal or editor, update the `magpie-agent-guard` entry in"
            " ~/.gemini/config/hooks.json from tools/agent-isolation/antigravity/hooks.json; see"
            " https://magpie.apache.org/docs/adapters/harnesses/antigravity/#install"
        )
        sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}) + "\n")
        raise SystemExit(0)
    else:
        sys.stderr.write(
            "agent-guard: blocked, this copy of the engine can no longer run on its own: it is a package"
            " (run as `PYTHONPATH=<src> magpie-python -m agent_guard`). Install the magpie-agent-guard"
            " plugin, then remove this file, the guards.d/ beside it and its ~/.claude/settings.json"
            " hook entry; see"
            " https://magpie.apache.org/docs/setup/secure-agent-setup/#pre-plugin-setups-legacy\n"
        )
    raise SystemExit(2)

from .layers import OVERRIDES_DIR, personal_layers

#: The read-only policy resolution the vetted-ops write entry points also run.
#:
#: ``policy_source.py`` beside this file is generated, byte for byte, from
#: ``tools/vetted-ops/src/vetted_ops/policy_source.py`` by
#: ``tools/dev/sync-policy-source.py``: one implementation of "which policy does
#: this write act on, and which repository does it name", not two that drift.
#:
#: ``None`` when the resolver cannot be imported — a hand-assembled copy left the
#: file behind, or it is damaged: `vetted_policy` then refuses every vetted label
#: write, which is the one rule that needs it, instead of the whole hook dying at
#: import and taking every other rule with it.
try:
    from . import policy_source
except Exception:  # any failure to load it must leave the other rules running
    policy_source = None

#: The disclosure terms public text must not carry, and the framework names a
#: text aimed at the framework repository may: generated from
#: ``tools/vcs/src/magpie_vcs/publication.py`` by
#: ``tools/dev/sync-forbidden-terms.py``. ``None`` when it cannot be imported:
#: :func:`find_forbidden_terms` then raises, and a guard scanning text fails
#: closed, while every other rule keeps running.
try:
    from . import forbidden_terms
except Exception:  # any failure to load it must leave the other rules running
    forbidden_terms = None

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

# GuardContext.private_destination: the manifest it reads, the framework
# repository it never treats as private, and the seconds all of its git and
# GitHub lookups for one dispatched command may take together. It stays below
# the smallest hook timeout a shipped adapter sets (Copilot CLI's 10 s).
PROJECT_MANIFEST = "project.md"
FRAMEWORK_REPO = "apache/magpie"
PRIVATE_DESTINATION_BUDGET = 4.0

# Commit attribution (docs/setup/commit-attribution.md): one small TOML file
# per layer, the project's committed and the contributor's gitignored.
ATTRIBUTION_FILE = "commit-attribution.toml"
ATTRIBUTION_CONVENTIONS = frozenset({"generated-by", "assisted-by", "co-authored-by", "none", "custom"})
ATTRIBUTION_CONTRIBUTOR_CHOICE = "contributor-choice"  # project file only
DEFAULT_ATTRIBUTION = "generated-by"


_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
# The start of a word, as written (line continuations removed), that the shell
# reads as a redirection: an unquoted operator, after a descriptor or `{name}`
# when there is one. `<(` and `>(` open a process substitution, which is an
# argument, as is zsh's numeric glob (`<->`, `<1-9>`).
_REDIRECTION_SOURCE_RE = re.compile(r"(?:\d+|\{[A-Za-z_][A-Za-z0-9_]*\}|&)?(?!<\d*-\d*>)[<>](?!\()")
# zsh's numeric glob, matching the file names that are numbers in a range
# (`<->` any, `<1-9>`): part of a word in zsh, where bash reads two redirections
# (`a<->b` is `a`, `<-` and `>b`). The lexer gives the guards the words of both:
# the word before it ends as in bash, and the glob starts a word of its own, one
# whose value the guards cannot know.
_ZSH_NUMERIC_GLOB_RE = re.compile(r"<\d*-\d*>")
# A word read so far, as written (line continuations removed), that an unquoted
# `<` / `>` continues as one redirection: its descriptor (`2>`, `{fd}<`), or an
# operator it lengthens (`>>`, `<>`, `<<`, `&>`, `2>>`). Any other open word
# ends there, `<` and `>` being metacharacters (`x<a` is `x` and `<a`).
_REDIRECTION_PREFIX_RE = re.compile(r"(?:\d+|\{[A-Za-z_][A-Za-z0-9_]*\})?(?:<<?|>)?|&>?")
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
            launch = _uv_launch(seg.argv) or _launcher_launch(seg.argv)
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
        #: Directories ``env -C`` / ``--chdir`` moves to before running the command.
        self.chdir: list[str] = []
        #: The directory the command starts in, after any ``cd`` earlier on the
        #: line and ``env -C``; None when unknown (see :func:`split_segments`).
        self.cwd: str | None = None
        #: The directory the whole line starts in, for the guards that only
        #: refuse and so may read it where ``cwd`` is unknown.
        self.line_cwd: str | None = None
        #: True when the inherited environment, an earlier segment of the line
        #: or this segment's own environment may point ``git`` / ``gh`` at
        #: another repository than its directory and arguments say.
        self.repository_redirected = False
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
        #: True when a wrapper that adds arguments of its own (``xargs``) was
        #: looked through: they may name another repository (``--repo``).
        self.appends_args = False
        #: True when a wrapper could not be parsed; `dispatch` refuses the line.
        self.unparsed = False
        #: True when the line (or a shell `-c` string in it) could not be
        #: tokenised and names a guarded head; `dispatch` refuses the line.
        self.untokenised = False
        self.parse_head: str | None = None
        #: Every word the shell may look up as a command: each wrapper the
        #: unwrapping looked through, and the command it runs. Any of them
        #: may be a function.
        self.command_words: list[str] = []
        #: The index of each of ``command_words`` in the tokens the segment
        #: was made from.
        self.command_word_positions: list[int] = []
        self._token_count = len(tokens)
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
        #: This command's own words as written, quoting and expansions included
        #: (the whole line when it could not be tokenised).
        self.source = command if not tokens else ""
        #: The indices in ``argv`` of the words the shell reads as a redirection,
        #: written with an unquoted operator (``>log``, ``2>&1``, ``{fd}<x``, or
        #: a lone ``<`` whose file is the next word); None when the words as
        #: written are not known (see :func:`split_segments`). A quoted word that
        #: only looks like one (``"<!-- x -->"``) is an argument.
        self.redirections: frozenset[int] | None = None
        #: The words of ``argv`` as written, quotes included; None when they are
        #: not known (see :func:`split_segments`).
        self.sources: list[str] | None = None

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
            self.command_words.append(argv[0])
            # each step keeps a tail of the tokens
            self.command_word_positions.append(self._token_count - len(argv))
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
                self.appends_args = self.appends_args or head == "xargs"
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
                    else:
                        self.chdir.append(val)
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
                        else:
                            self.chdir.append(val)
                        break
                    return None
                continue
            break
        return self._take_assignments(args)

    @property
    def redirected(self) -> bool:
        """Whether a redirection (``>``, ``2>&1``, ``<``, …) follows the command name."""
        return any(_REDIRECTION_RE.fullmatch(tok) for tok in self.argv[1:])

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
# The reserved words that open an `if` or a loop, and those that close one,
# with the words each closes (see `_Command.compound_head`).
_COMPOUND_OPEN_WORDS = frozenset({"if", "for", "while", "until", "select"})
_COMPOUND_CLOSE_WORDS = {"fi": ("if",), "done": ("for", "while", "until", "select")}
# Nesting of substitutions, subshells and groups the lexer follows; a deeper
# command line is not tokenised (and is refused when it names a guarded head).
_LEX_DEPTH = 32


class _Scope:
    """The shell a command runs in: the line's own, or a child one (a subshell,
    a substitution, a heredoc body a shell reads). A child starts in the state
    its ``parent`` is in when it opens. For a heredoc body, read after its
    line, the ``anchor`` command (the one the body feeds) decides: the
    substitutions of an unquoted body are expanded by the shell the anchor
    commands a body the anchor ``reads`` as
    commands runs where the anchor itself does (after its ``env -C``).

    ``pending`` is the operator the parent read last when the child opened,
    and whether it was read inside a group or ``case`` body: after a
    subshell or group, which carries none itself, it reaches the parent only
    with the parent's next simple command, which the child may precede
    (``(a); (b)``, ``(a); echo $(b)``)."""

    __slots__ = ("anchor", "parent", "pending", "reads")

    def __init__(
        self,
        parent: _Scope | None = None,
        anchor: _Command | None = None,
        reads: bool = False,
        pending: tuple[str, bool] = ("", False),
    ) -> None:
        self.parent = parent
        self.anchor = anchor
        self.reads = reads
        self.pending = pending


class _Command:
    """One simple command as :class:`_Lexer` reads it: its words, and the
    bodies of the heredocs it opens (data on its stdin, kept for the scans of
    ``Segment.raw``).

    ``sep`` / ``next_sep`` are the operators around a command of the line's
    own shell; ``op_before`` / ``op_after`` are the same for a command of any
    shell, inside its own subshell or substitution. ``in_compound`` is set
    inside a ``{ … }`` group or a ``case`` body, which the shell may run
    conditionally or in a subshell of its own; ``op_before_in_compound``
    when ``op_before`` was read there (not for the first command of a group,
    whose ``op_before`` precedes the group's ``{``). ``source`` is the
    command's words as written, quoting and expansions included."""

    __slots__ = (
        "bodies",
        "compound_head",
        "defines_function",
        "expands",
        "in_compound",
        "next_sep",
        "op_after",
        "op_before",
        "op_before_in_compound",
        "reads_body",
        "scope",
        "sep",
        "source",
        "sources",
        "span",
        "substituted",
        "tokens",
        "top_level",
    )

    def __init__(self) -> None:
        self.tokens: list[str] = []
        #: Each token as written, quotes and expansions included.
        self.sources: list[str] = []
        self.source: str = ""
        #: Where the command's first word starts and its last word ends.
        self.span: tuple[int, int] | None = None
        self.bodies: list[str] = []
        self.top_level: bool = False
        self.sep: str = ""
        self.next_sep: str = ""
        self.op_before: str = ""
        self.op_before_in_compound: bool = False
        self.op_after: str = ""
        self.scope: _Scope | None = None
        self.in_compound: bool = False
        #: ``name() …``: the command defines a function rather than running one.
        self.defines_function: bool = False
        #: A heredoc body of this command is read as commands (run, or expanded).
        self.reads_body: bool = False
        #: The shell may run code or assign in its own shell while it expands
        #: this command's words, before the command runs (see
        #: :meth:`_Lexer._dollar`, :func:`_plain_arithmetic`).
        self.expands: bool = False
        #: The first command of the compound command (a subshell, group, loop,
        #: ``if`` or ``case``) whose redirections and heredocs this command
        #: carries (``( … ) > …``, ``done <<E``): the shell expands them before
        #: that command runs, so an ``expands`` here marks it too, as does a
        #: ``substituted``.
        self.compound_head: _Command | None = None
        #: A substitution the shell runs before this command is read after it:
        #: one in its unquoted heredoc body, or in the redirections, here-string
        #: or heredoc of the compound command it heads. Whatever that
        #: substitution changes (a symlink, the repository's configuration),
        #: this command and the ones after it see.
        self.substituted: bool = False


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

    def __init__(
        self, text: str, run_bodies: bool, heredocs: bool = True, scope: _Scope | None = None
    ) -> None:
        self.text = text
        self.n = len(text)
        self.run_bodies = run_bodies
        self.heredocs = heredocs
        self.commands: list[_Command] = []
        #: The shell the commands being read run in.
        self.scope = scope or _Scope()
        #: The operator before the command being read, for a child shell
        #: opening in it (see ``_Scope.pending``).
        self.pending: tuple[str, bool] = ("", False)
        #: An expansion that may run code or assign was read since the last
        #: command was taken: the next one taken is marked ``expands``. That
        #: command runs no later than the one the expansion belongs to.
        self.expands = False
        #: A substitution whose commands were read since the last command
        #: was taken: in a compound's redirection or here-string, it marks
        #: the compound's head (see ``_Command.substituted``).
        self.substituted = False

    def run(self, depth: int = 0) -> list[_Command]:
        self.parse(0, None, depth)
        if self.expands and self.commands:
            self.commands[-1].expands = True
        # a compound's head comes before the command carrying its redirections
        for cmd in reversed(self.commands):
            if cmd.compound_head is not None:
                cmd.compound_head.expands = cmd.compound_head.expands or cmd.expands
                cmd.compound_head.substituted = cmd.compound_head.substituted or cmd.substituted
        return self.commands

    def _sub(self, text: str, depth: int, heredocs: bool = True, anchor: _Command | None = None) -> None:
        """Read ``text`` as a command line of its own, at ``depth``, in a child shell."""
        lexer = _Lexer(
            text, self.run_bodies, heredocs, _Scope(self.scope, anchor, anchor is not None, self.pending)
        )
        self.commands.extend(lexer.run(depth))

    def _subshell(self, i: int, depth: int) -> int:
        """Read the commands of a ``( … )`` / ``$( … )`` from ``text[i]``, in a
        child shell; return the index after its ``)``."""
        outer, pending = self.scope, self.pending
        self.scope = _Scope(outer, pending=pending)
        try:
            return self.parse(i, ")", depth + 1)
        finally:
            self.scope, self.pending = outer, pending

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
        # The same, for every command this call reads, and the open `{ … }` groups.
        last: _Command | None = None
        op_before = ""
        op_before_in_compound = False
        # nothing was read since a `|`, `&&` or `||`: a newline continues its list
        continued = False
        groups = 0
        # Open `case` statements, innermost last: what each expects next
        # ("subject", "in", "pattern" or "body") and, while reading a pattern
        # list, where in `cur.tokens` the patterns start. The subject and the
        # patterns are words, not a command: they are dropped at the
        # pattern list's `)`. Their substitutions are read as commands as always.
        cases: list[list] = []
        # The compound commands open in this call, innermost last: the word
        # that opened each, and the index in `self.commands` of its first
        # command. `closed` is that index for the compound that just closed,
        # until the command carrying its redirections is taken.
        start = len(self.commands)
        opened: list[tuple[str, int]] = []
        closed: int | None = None

        def close(openers: tuple[str, ...]) -> None:
            nonlocal closed
            while opened:
                opener, index = opened.pop()
                if opener in openers:
                    closed = index
                    return
            # no opener matches: the earliest command this call read
            closed = start

        def add(piece: str) -> None:
            nonlocal word, word_start
            if word is None:
                word, word_start = [], i
            word.append(piece)

        def flush(sep_after: str = "") -> None:
            nonlocal cur, last_top, next_sep, last, op_before, op_before_in_compound, continued, closed
            if cur.tokens or cur.bodies:
                if closed is not None and closed < len(self.commands):
                    cur.compound_head = self.commands[closed]
                    cur.substituted = cur.substituted or self.substituted
                closed = None
                self.substituted = False
                continued = False
                if cur.span is not None:
                    cur.source = text[cur.span[0] : cur.span[1]]
                is_top = depth == 0 and closer is None and not cases
                cur.top_level = is_top
                cur.sep = next_sep if is_top else ""
                if is_top:
                    last_top = cur
                    next_sep = ""
                cur.scope = self.scope
                cur.in_compound = groups > 0 or bool(cases)
                cur.op_before = op_before
                cur.op_before_in_compound = op_before_in_compound
                cur.expands = cur.expands or self.expands
                self.expands = False
                op_before = ""
                last = cur
                self.commands.append(cur)
                cur = _Command()
            if sep_after:
                if last is not None and not last.op_after:
                    last.op_after = sep_after
                if not (sep_after == "\n" and continued):
                    op_before = sep_after
                    op_before_in_compound = groups > 0 or bool(cases)
                    continued = sep_after in _CONTINUED_OPS
            if sep_after and depth == 0 and closer is None and not cases:
                if last_top is not None and not last_top.next_sep:
                    last_top.next_sep = sep_after
                next_sep = sep_after
            if sep_after:
                closed = None

        def end_word() -> None:
            nonlocal word, groups
            if word is None:
                return
            tok, source = "".join(word), text[word_start:i]
            word = None
            if source == "{" and _group_opens(cur.tokens):
                # a group in command position (`{ git push; }`, `function f {`)
                flush()
                groups += 1
                opened.append(("{", len(self.commands)))
                return
            if source == "}" and not cur.tokens:
                # a group's closer, right after a control operator or newline
                groups = max(groups - 1, 0)
                close(("{",))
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
                    del cur.sources[:]
                cases.pop()
                close(("case",))
            elif source == "case" and state != "pattern" and in_command_position:
                cases.append(["subject", 0])
                opened.append(("case", len(self.commands)))
            elif in_command_position and state != "pattern" and source in _COMPOUND_OPEN_WORDS:
                opened.append((source, len(self.commands)))
            elif in_command_position and state != "pattern" and source in _COMPOUND_CLOSE_WORDS:
                close(_COMPOUND_CLOSE_WORDS[source])
            cur.span = (cur.span[0] if cur.span and cur.tokens else word_start, i)
            cur.tokens.append(tok)
            cur.sources.append(source)

        def end_command(sep_after: str = "") -> None:
            end_word()
            flush(sep_after)

        def operator_ends_word() -> None:
            # an unquoted `<` / `>` ends the open word unless that word, as
            # written, is its descriptor or the operator so far
            if word is not None and not _REDIRECTION_PREFIX_RE.fullmatch(
                text[word_start:i].replace("\\\n", "")
            ):
                end_word()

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
                self.pending = (op_before, op_before_in_compound)
                i = self._double(i + (2 if c == "$" else 1), word, depth)
                continue
            if c == "$" or c == "`" or (c in "<>" and text.startswith("(", i + 1)):
                start = i
                self.pending = (op_before, op_before_in_compound)
                end = self._expansion_marking(i, depth)
                if end > start:
                    add(text[start:end])
                    i = end
                    continue
                self._dollar(i)
            if c == "<" and (glob := _ZSH_NUMERIC_GLOB_RE.match(text, i)):
                # bash's two redirections end the word before them, zsh's
                # glob continues it: the word ends as in bash, and the glob
                # starts a word of its own, which bash does not pass. Only a
                # descriptor both shells read as one (`2<->`) or an operator so
                # far keeps it. So does a command name, as zsh reads it, so
                # the name is no literal one.
                written = text[word_start:i]
                operator = _REDIRECTION_PREFIX_RE.fullmatch(written.replace("\\\n", "")) is not None and any(
                    ch in written for ch in "<>&"
                )
                if (
                    word is not None
                    and not written.isdigit()
                    and not operator
                    and not all(
                        tok in _RESERVED_WORDS
                        or _ASSIGNMENT_RE.fullmatch(tok)
                        or _REDIRECTION_RE.fullmatch(tok)
                        for tok in cur.tokens
                    )
                ):
                    end_word()
                add(glob.group())
                i = glob.end()
                continue
            # a `<` a line continuation joins to the `<` before it lengthens
            # that operator (`<\<newline><<-` is `<<<` and `-`), read a
            # character at a time below
            joined = (
                c == "<"
                and word is not None
                and text[word_start:i].replace("\\\n", "").endswith("<")
                and _REDIRECTION_PREFIX_RE.fullmatch(text[word_start:i].replace("\\\n", "")) is not None
            )
            if self.heredocs and not joined and text.startswith("<<", i) and not text.startswith("<<<", i):
                end_word()
                here = i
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
                cur.span = (cur.span[0] if cur.span and cur.tokens else here, i)
                cur.tokens.append("<<" + ("-" if strip_tabs else "") + delim)
                cur.sources.append(cur.tokens[-1])
                pending.append((delim, strip_tabs, quoted, cur))
                continue
            if not joined and text.startswith("<<<", i):
                operator_ends_word()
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
                if c == "&" and after_redirect:
                    # bash reads a `-` after `>&` / `<&`, blanks or line
                    # continuations between, as the close it names and
                    # starts a new word after it (`>&--t` is `>&-` and `-t`)
                    j = i + 1
                    while j < n and (text[j] in " \t" or text.startswith("\\\n", j)):
                        j += 2 if text[j] == "\\" else 1
                    if j < n and text[j] == "-":
                        add("&-")
                        i = j + 1
                        end_word()
                        continue
                if c == "&" and not after_redirect and text.startswith(">", i + 1):
                    # `&>` takes no descriptor: it ends the word before it
                    # (`notes.md&>log` is `notes.md` and `&>log`)
                    end_word()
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
            if c == "(" and word is None and text.startswith("(", i + 1):
                # `(( … ))`, or a subshell opening with one: arithmetic may
                # assign, to a name its text or a variable's value names
                try:
                    end = _closing(text, i + 2, "(", ")", 2)
                    plain = _plain_arithmetic(text[i + 2 : end - 2])
                except ValueError:
                    plain = False
                self.expands = self.expands or not plain
            if c == "(":
                assigns = word is not None and "".join(word).endswith("=")
                # `()`, `( )`: after a word, a function definition
                empty = _EMPTY_PARENS_RE.match(text, i + 1) is not None
                if word is not None and not empty and not assigns:
                    # mid-word `(` (`g(i)t`): a syntax error in bash, a glob
                    # group in zsh; `name()` and `arr=(…)` aside
                    raise ValueError("`(` inside a word")
                if empty and not assigns and (word is not None or cur.tokens):
                    # `name()`, `name ()` (as `declare -f` prints it), zsh's
                    # `a b () …` defining both
                    cur.defines_function = True
                end_command()
                self.pending = (op_before, op_before_in_compound)
                continued = False
                first = len(self.commands)
                i = self._subshell(i + 1, depth)
                closed = first
                continue
            if c in "<>":
                operator_ends_word()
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
            self.expands = self.expands or not _plain_arithmetic(text[i + 3 : end - 2])
            self._sub(text[i + 3 : end - 2], depth + 1, heredocs=False)
            return end
        if text.startswith("$[", i):
            end = _closing(text, i + 2, "[", "]", 1)
            self.expands = self.expands or not _plain_arithmetic(text[i + 2 : end - 1])
            self._sub(text[i + 2 : end - 1], depth + 1, heredocs=False)
            return end
        if text.startswith("${", i):
            end = _closing(text, i + 2, "{", "}", 1)
            self.expands = self.expands or not _PLAIN_PARAMETER_RE.fullmatch(text[i + 2 : end - 1])
            self._sub(text[i + 2 : end - 1], depth + 1, heredocs=False)
            return end
        if text.startswith(("$(", "<(", ">("), i):
            return self._subshell(i + 2, depth)
        if text[i] == "`":
            end = _backtick_end(text, i + 1)
            self._sub(_unescape_backticks(text[i + 1 : end]), depth + 1)
            return end + 1
        return i

    def _expansion_marking(self, i: int, depth: int) -> int:
        """:meth:`_expansion`, noting in ``substituted`` that it read commands."""
        read = len(self.commands)
        end = self._expansion(i, depth)
        if len(self.commands) > read:
            self.substituted = True
        return end

    def _dollar(self, i: int) -> None:
        """Read a ``$`` at ``text[i]`` that opens no substitution: a plain
        ``$name``, ``$1``, ``$?`` or a literal ``$`` expands without running
        anything; any other form (zsh's ``$~name``, whose glob qualifiers
        run code, ``$=name``, ``$^name``, ``$+name``, and its ``$name[…]``
        subscript, which is arithmetic) marks the command."""
        text = self.text
        if text[i] != "$":
            return
        if text[i + 1 : i + 2] not in _PLAIN_DOLLAR_NEXT or _DOLLAR_SUBSCRIPT_RE.match(text, i + 1):
            self.expands = True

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
                i = self._expansion_marking(i, depth)
                if i > start:
                    word.append(text[start:i])
                    continue
                self._dollar(i)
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
            read = len(self.commands)
            if not quoted:
                self._body_substitutions(body, depth, target)
            if _guarded_word(body) and (self.run_bodies or not _is_sink_command(target)):
                self._sub(body, depth + 1, anchor=target)
            if len(self.commands) > read:
                target.reads_body = True
        return i

    def _body_substitutions(self, body: str, depth: int, target: _Command) -> None:
        """Read the substitutions bash expands in a heredoc body whose
        delimiter is unquoted; quotes there are plain text. They run when
        ``target`` does, in shells of their own."""
        lexer = _Lexer(body, self.run_bodies, scope=_Scope(self.scope, target))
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
        # the body is expanded before ``target`` runs, its substitutions
        # too, though they are read after it
        target.expands = target.expands or lexer.expands or any(c.expands for c in lexer.commands)
        target.substituted = target.substituted or bool(lexer.commands)
        self.commands.extend(lexer.commands)


# The `$'…'` escapes that stand for one fixed character in bash 3.2, bash 5
# and zsh alike.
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
# `\xHH` and `\nnn` (octal): the digits each escape takes in all three
# shells, which keep the low byte of an octal value above `\377`.
_ANSI_C_HEX = re.compile(r"[0-9A-Fa-f]{1,2}")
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
    """Decode the ``$'…'`` string whose text starts at ``text[i]``; return it
    and the index after its closing quote. The escapes are read as bytes,
    which bash 3.2, bash 5 and zsh all produce alike, and the result is
    decoded as UTF-8. Raises ValueError on bytes that are not UTF-8: no
    ``str`` holds them as the shell does, and a string split across two
    ``$'…'`` words would decode apart. Raises it too on an escape outside
    those it decodes: those in ``_ANSI_C_SIMPLE``, ``\\xHH`` and an octal
    ``\\nnn`` (``\\u``, ``\\x{…}``, ``\\c``, ``\\M-``, ``\\;`` all count, the
    shells read them differently), on an escape decoding to NUL (bash
    truncates the word there) and on an unclosed string."""
    out = bytearray()
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            if 0 in out:
                raise ValueError("a NUL in a $'…' string")
            try:
                return out.decode("utf-8"), i + 1
            except UnicodeDecodeError:
                raise ValueError("a $'…' string whose bytes are not UTF-8") from None
        if c != "\\":
            try:
                out += c.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("a $'…' string holding a lone surrogate") from None
            i += 1
            continue
        if i + 1 >= n:
            break
        esc = text[i + 1]
        if esc in _ANSI_C_SIMPLE:
            out += _ANSI_C_SIMPLE[esc].encode()
            i += 2
            continue
        if esc == "x":
            m, base = _ANSI_C_HEX.match(text, i + 2), 16
        else:
            m, base = _ANSI_C_OCTAL.match(text, i + 1), 8
        if m is None:
            raise ValueError("a $'…' escape outside those the guard decodes")
        out.append(int(m.group(), base) & 0xFF)
        i = m.end()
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


def _zsh_reads_a_command_in_its_words(cmd: _Command) -> bool:
    """Whether zsh may run a command among ``cmd``'s words, where bash reads
    arguments or refuses the line: a sole ``}`` after its first word, which
    closes a group anywhere in zsh (``{ true } always { cd .. }``), or a word
    other than a redirection after the ``]]`` closing the ``[[ … ]]`` it
    starts with, which zsh runs as the body of a short ``if``, ``elif``,
    ``while`` or ``until`` (``if [[ -d x ]] { cd x }``, ``if [[ -d x ]] cd x``)."""
    tokens, sources = cmd.tokens, cmd.sources
    start = 0
    while start < len(tokens) and tokens[start] in _RESERVED_WORDS:
        start += 1
    if "}" in sources[start + 1 :]:
        return True
    if start >= len(sources) or sources[start] != "[[" or "]]" not in sources[start + 1 :]:
        return False
    i = sources.index("]]", start + 1) + 1
    while i < len(tokens):
        m = _REDIRECTION_RE.fullmatch(tokens[i])
        if m is None:
            return True
        i += 1 if m.group("target") else 2
    return False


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


#: Environment variables that choose which repository ``git`` or ``gh`` acts
#: on. Inherited by the hook, any of them may point a bare command at another
#: repository than its directory says.
REPOSITORY_SELECTING_ENV_VARS = frozenset(
    {
        "GH_REPO",
        "GH_HOST",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
        "GIT_CEILING_DIRECTORIES",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_PARAMETERS",
    }
)
# Commands that change neither the shell's environment nor the repository's
# configuration for the commands after them. An allow-list, failing closed: the
# shell has too many ways to change its environment (`export`, `declare`, an
# assignment, `eval`, `source`, a function or alias, `read`, `shopt` …) for a
# deny-list to stay complete. `cd` is followed by the directory tracking; `git`
# and `gh` count only with a subcommand that reads.
_ENVIRONMENT_PRESERVING_COMMANDS = frozenset(
    {"git", "gh", "echo", "test", "[", "true", "false", ":", "pwd", "ls", "cat", "cd"}
)
_REPOSITORY_PRESERVING_GIT_SUBCOMMANDS = frozenset({"add", "status", "diff", "log", "show"})
_READ_ONLY_GH_VERBS = frozenset({"view", "list", "status", "diff"})
# Commands that may move the shell to a directory the tracking does not follow:
# the directory stack, and zsh's `chdir` (a `cd` there, not a command in bash).
_DIRECTORY_CHANGING_COMMANDS = frozenset({"pushd", "popd", "chdir"})
# Commands after which no directory on the line is known: they run code the
# tracking does not read, which may move the shell, redefine `cd` or make it
# follow physical paths (`eval set -P`, `source x.sh`, an alias), and zsh's
# precommand modifiers (`noglob`, `nocorrect`, `-`, `repeat N`) run any of
# these in this shell (`noglob setopt chaselinks`). A function definition
# untracks too (see `_LineContext.step`), as does zsh's `autoload`, which
# defines one from a file on `fpath`, and its `zmodload`, which loads builtins.
_CODE_RUNNING_COMMANDS = frozenset(
    {"eval", "source", ".", "alias", "noglob", "nocorrect", "-", "repeat", "autoload", "zmodload"}
)
# Commands after which no directory on the line is known: they change how a
# later command or `cd` runs (a `trap … DEBUG` running before each command,
# `shopt -s autocd`, `enable -n cd`, zsh's `setopt` / `unsetopt` / `emulate`
# and `disable cd`, `exec` redirections), or, for `set`, may make `cd` follow
# physical paths (`set -P`, `set -o physical`, zsh's `set -w`, `set -o chase_links`).
_DIRECTORY_UNTRACKING_COMMANDS = _CODE_RUNNING_COMMANDS | frozenset(
    {"trap", "shopt", "enable", "exec", "setopt", "unsetopt", "emulate", "disable"}
)
_SET_PHYSICAL_RE = re.compile(r"^[-+][A-Za-z]*[Pw]|^physical$|[$`]")
# The rest of a `(` that, after a word, makes a function definition (see
# `_Lexer`): blanks, newlines and line continuations, then `)`.
_EMPTY_PARENS_RE = re.compile(r"(?:[ \t\n]|\\\n)*\)")
# A command word the shell runs as written: no quoting, expansion, brace,
# glob or `~` / `=` expansion may make it another command (`$x`, `${X:-cd}`,
# `$(echo cd)`, `{cd,}`, `'!'`, `c\d`). `[` alone is the `test` command,
# and `[[` a reserved word. A leading `~/` (the vetted-ops launcher,
# `~/.claude/magpie/vetted-ops/launcher/vetted-op`) expands to a path under
# `$HOME`, like `./x` and `/usr/bin/env`. A word with a `/` is never a
# builtin, but bash and zsh both run a function of that name: one can only
# come from a definition or a write to zsh's function table earlier in the
# line, which untracks the rest of it, since bash refuses to import an
# exported one whose name holds a `/`. `~user`, `~+`, `~-` and zsh's named
# directories stay refused.
_PLAIN_COMMAND_WORD_RE = re.compile(r"\[\[?|(?:~/)?[A-Za-z0-9_./+:@%,-]+")
# The text of a `${…}` that only reads a parameter: `${name}`, `${1}`,
# `${#name}`, `${?}`. Any other form may assign (`${x:=v}`, zsh's
# `${x::=v}`) or run code (zsh's `${(e)…}`, `${~x}` glob qualifiers).
_PLAIN_PARAMETER_RE = re.compile(r"#?(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)|[@*#?$!-]")
# What may follow a `$` that opens no substitution for the expansion to stay
# a plain one: a parameter name or special parameter, or a character that
# leaves the `$` literal.
_PLAIN_DOLLAR_NEXT = frozenset(
    ["", *string.ascii_letters, *string.digits, *"_@*#?$!-", *" \t\n;&|()<>/.,:%]}\"'\\"]
)
# A `$name[`, `$#name[`: zsh reads the subscript as arithmetic.
_DOLLAR_SUBSCRIPT_RE = re.compile(r"#?[A-Za-z_][A-Za-z0-9_]*\[")
# Arithmetic that assigns nothing: numbers and operators only. A name may
# assign, through `=`, `++`, `--` or its value (`x='y=1'; (( x ))`).
_PLAIN_ARITHMETIC_RE = re.compile(r"[0-9 \t\n+*/%()-]*")


def _plain_arithmetic(text: str) -> bool:
    """Whether the arithmetic ``text`` assigns nothing (see ``_PLAIN_ARITHMETIC_RE``)."""
    return bool(_PLAIN_ARITHMETIC_RE.fullmatch(text))


# zsh's function table, which defines a function as a function definition
# does: an assignment to it (`functions[cd]=…`, `functions+=( … )`) is no
# plain command word. Too many zsh builtins write a variable an argument
# names (`set -A`, `typeset`, `read`, `printf -v`, `print -v`, `zstyle -s`,
# `zformat -f` …) for a list of them to stay complete: deny by default, any
# command off ``_ENVIRONMENT_PRESERVING_COMMANDS`` but `[[` counts when an argument
# holds `functions` (`dis_functions` too) anywhere, an option letter before it
# included (`-v'functions[cd]'`), or, as written, an expansion that may build
# the name (`"${x}[cd]"`, `{fun,}ctions'[cd]'`, `f*s\[cd\]`, see
# `_expands_as_written`). `functions` and `unfunction` change it themselves
# (`functions -c`).
_FUNCTION_TABLE_NAME = "functions"
_FUNCTION_TABLE_COMMANDS = frozenset({"functions", "unfunction"})
# The characters that start a glob or a brace expansion outside quotes.
_GLOB_CHARS = frozenset("*?[{")
# zsh evaluates some builtins' arguments as arithmetic, where a name may
# assign through its value (`x='functions[cd]=…'; shift x`), as running every
# zsh builtin on such a name shows: the counts of `shift`, `return`, `break`,
# `continue` and `exit`, `printf`'s (and `print -f`'s) numeric conversions,
# `test -t` and `[[`'s arithmetic comparisons, `test -v`, which evaluates an
# array subscript (in bash 4.2 and later too), and a declaration with an
# integer or float attribute or a subscript. Only literal numbers keep the
# line tracked there; `let`, `integer` and `float` always untrack.
_ARITHMETIC_COUNT_COMMANDS = frozenset({"shift", "return", "break", "continue", "exit", "logout", "bye"})
_ARITHMETIC_TEST_OPERATORS = frozenset({"-eq", "-ne", "-lt", "-le", "-gt", "-ge", "-t"})
_TEST_SYNTAX_WORDS = frozenset({"[", "]", "[[", "]]", "!", "(", ")", "&&", "||", "-a", "-o"})
_DECLARATION_COMMANDS = frozenset({"typeset", "declare", "local", "private", "readonly", "export"})
_NUMBER_RE = re.compile(r"[0-9]+")
# A `printf` format with a conversion that reads its argument as a number.
_NUMERIC_FORMAT_RE = re.compile(r"%[^%a-zA-Z]*[diouxXeEfgGaAc]|%[^%a-zA-Z]*\*")
# zsh option names ignore case and underscores: `CHASE_LINKS`, `nochasedots`.
_ZSH_PHYSICAL_OPTION_RE = re.compile(r"^(?:no)?chase(?:links|dots)$")
# Operators that run the command before them in a subshell of its own.
_SUBSHELL_OPS = frozenset({"|", "|&", "&"})
# Operators that end an and-or list (the unit `&&` / `||` chain over).
_LIST_END_OPS = frozenset({";", "\n", "&"})
# Operators a newline after does not end the list of.
_CONTINUED_OPS = frozenset({"|", "|&", "&&", "||"})
# `git` options before the subcommand that choose another repository, work
# tree, ref namespace or configuration than the directory says.
_GIT_REPOSITORY_OPTIONS = ("--git-dir", "--work-tree", "--namespace", "--config-env", "--bare")
# An output redirection, an expansion or a substitution: it can write or assign
# something before a later command runs.
_SIDE_EFFECT_RE = re.compile(r"[>`$]|<\(")
# A path the shell may expand into something else than its text.
_DYNAMIC_PATH_RE = re.compile(r"^~|[$`*?\[{]")
# The `cd` operands bash does not look up in CDPATH.
_CDPATH_EXEMPT_RE = re.compile(r"/|\.\.?(?:/|$)")


def _resolve_dir(base: str | None, path: str, *, changed: bool = False) -> str | None:
    """``path`` taken from ``base``, as ``cd`` would take it; None when either is unknown.

    A ``..`` is taken as a ``cd`` takes it by default, dropping the component
    before it, only where that component is a directory and not a symlink now:
    a ``chdir()`` (``env -C``, ``git -C``) and a physical ``cd`` (``set -P``, an
    inherited ``SHELLOPTS``, zsh's ``chaselinks`` restored from a snapshot)
    take the parent of the symlink's target instead. ``changed`` (an earlier
    command may have replaced a directory with a symlink) makes a ``..``
    unknown; a ``chdir()`` passes it."""
    if not path or _DYNAMIC_PATH_RE.search(path):
        return None
    if os.path.isabs(path):
        joined = path
    elif base is None or not os.path.isabs(base):
        return None
    else:
        joined = os.path.join(base, path)
    parts: list[str] = []
    for part in joined.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                current = "/" + "/".join(parts)
                if changed or os.path.islink(current) or not os.path.isdir(current):
                    return None
                parts.pop()
            continue
        parts.append(part)
    # POSIX leaves a leading `//` to the implementation: bash keeps it in
    # `$PWD`, zsh drops it
    if joined.startswith("//") and not joined.startswith("///"):
        return None
    return "/" + "/".join(parts)


def _cd_lands(path: str | None) -> str | None:
    """``path`` when a ``cd`` to it can succeed now, else None: a ``cd`` that
    fails leaves its shell where it was, and the commands after it on a
    ``;`` run there."""
    if path is None or not os.path.isdir(path) or not os.access(path, os.X_OK):
        return None
    return path


def _expand_home(path: str) -> str:
    """``~`` and ``~/…`` taken from the inherited ``HOME``, as the shell would;
    anything else (``~user``, no ``HOME``) is left for :func:`_resolve_dir` to refuse."""
    home = os.environ.get("HOME", "")
    if home and os.path.isabs(home) and (path == "~" or path.startswith("~/")):
        return home + path[1:]
    return path


def _redirects_itself(seg: Segment) -> bool:
    """Whether ``seg`` itself may act on another repository than its directory
    and arguments say: ``xargs`` adds arguments the guards cannot see (a
    ``--repo``), and a ``git`` option before the subcommand may choose the
    repository, work tree or configuration (``--git-dir``, ``--work-tree``,
    ``--namespace``, ``-c`` …)."""
    if seg.appends_args:
        return True
    if not seg.argv or seg.argv[0] != "git":
        return False
    idx = git_subcommand_index(seg.argv, seg.redirections)
    for tok in seg.argv[1 : len(seg.argv) if idx is None else idx]:
        if tok == "-c" or (tok.startswith("-c") and not tok.startswith("--")):
            return True
        if any(tok == opt or tok.startswith(opt + "=") for opt in _GIT_REPOSITORY_OPTIONS):
            return True
    return False


def _untracks_directories(seg: Segment) -> bool:
    """Whether no directory is known after ``seg`` (see
    ``_DIRECTORY_UNTRACKING_COMMANDS``)."""
    head = seg.argv[0] if seg.argv else ""
    if head in _DIRECTORY_UNTRACKING_COMMANDS:
        return True
    return head == "set" and any(
        _SET_PHYSICAL_RE.search(tok) or _ZSH_PHYSICAL_OPTION_RE.match(tok.replace("_", "").lower())
        for tok in seg.argv[1:]
    )


def _literal_command_words(cmd: _Command, reserved: list[str], seg: Segment) -> bool:
    """Whether every word of ``seg`` the shell looks up as a command (see
    ``Segment.command_words``) is written as a plain word, which the shell
    runs as it reads (see ``_PLAIN_COMMAND_WORD_RE``)."""
    for word, pos in zip(seg.command_words, seg.command_word_positions, strict=True):
        index = len(reserved) + pos
        if not 0 <= index < len(cmd.tokens) or cmd.tokens[index] != word:
            return False
        if not _PLAIN_COMMAND_WORD_RE.fullmatch(cmd.sources[index]):
            return False
    return True


def _printf_format(argv: list[str]) -> str | None:
    """The format of a ``printf`` or ``print -f`` call, or None when it has none."""
    args = argv[1:]
    if argv[0] == "printf":
        while args and args[0].startswith("-") and args[0] != "-":
            option = args.pop(0)
            if option == "--":
                break
            if option == "-v" and args:
                args.pop(0)
        return args[0] if args else None
    while args and args[0].startswith("-") and args[0] not in ("-", "--"):
        option = args.pop(0)
        if "f" in option:
            return option[option.index("f") + 1 :] or (args[0] if args else None)
    return None


def _evaluates_arithmetic(seg: Segment) -> bool:
    """Whether zsh may evaluate an argument of ``seg`` as arithmetic
    naming a variable (see ``_ARITHMETIC_COUNT_COMMANDS``)."""
    if not seg.argv:
        return False
    head, args = seg.argv[0], seg.argv[1:]
    if head in ("let", "integer", "float"):
        return True
    if head in _ARITHMETIC_COUNT_COMMANDS:
        return not all(_NUMBER_RE.fullmatch(arg) or arg == "--" for arg in args)
    if head in ("test", "[") and "-v" in args:
        # `-v` evaluates an array subscript in its operand (`a[x=1]`), in
        # bash 4.2 and later and in zsh
        return True
    if head == "[[" or (head in ("test", "[") and "-t" in args):
        # `test` and `[` compare integers without arithmetic; only their
        # `-t` reads its operand as arithmetic
        return not _ARITHMETIC_TEST_OPERATORS.isdisjoint(args) and not all(
            _NUMBER_RE.fullmatch(arg) or arg in _ARITHMETIC_TEST_OPERATORS or arg in _TEST_SYNTAX_WORDS
            for arg in args
        )
    if head in ("printf", "print"):
        fmt = _printf_format(seg.argv)
        return fmt is not None and bool(_NUMERIC_FORMAT_RE.search(fmt) or "$" in fmt or "`" in fmt)
    if head in _DECLARATION_COMMANDS:
        return any((arg[:1] in ("-", "+") and any(ch in arg for ch in "iEF")) or "[" in arg for arg in args)
    return False


def _writes_function_table(seg: Segment, cmd: _Command, reserved: list[str]) -> bool:
    """Whether ``seg`` (``cmd``'s segment, after the ``reserved`` words) may
    write zsh's function table (see ``_FUNCTION_TABLE_NAME``)."""
    if any(_FUNCTION_TABLE_NAME in name for name in seg.env):
        return True
    head = seg.argv[0] if seg.argv else ""
    if head in _FUNCTION_TABLE_COMMANDS:
        return True
    # the words after the command word, as written (see `Segment.command_word_positions`)
    if not seg.command_word_positions:
        # assignments alone (`functions[cd]=…` is in `env`)
        return False
    first_argument = len(reserved) + seg.command_word_positions[-1] + 1
    # `[[` assigns only through arithmetic (see `_evaluates_arithmetic`)
    # and to its own match variables
    return (
        head not in _ENVIRONMENT_PRESERVING_COMMANDS
        and head != "[["
        and (
            any(_FUNCTION_TABLE_NAME in tok or "$" in tok or "`" in tok for tok in seg.argv[1:])
            or any(_expands_as_written(source) for source in cmd.sources[first_argument:])
        )
    )


def _sets_own_context(seg: Segment) -> bool:
    """Whether ``seg`` runs with an environment of its own (an assignment, an
    ``env`` that clears or unsets): any variable may choose the repository,
    host, account or binary. The guards' own overrides do not count."""
    return seg.env_cleared or bool(seg.unset_env) or any(not name.startswith("MAGPIE_") for name in seg.env)


def _may_redirect_later(seg: Segment, cmd: _Command) -> bool:
    """Whether ``seg`` may change which repository a later ``git`` / ``gh``
    command on the line acts on, without a ``cd`` (see
    ``_ENVIRONMENT_PRESERVING_COMMANDS``)."""
    if seg.env or seg.env_cleared or seg.unset_env or seg.wrapped or seg.unparsed:
        return True
    if cmd.reads_body or cmd.defines_function or any(_SIDE_EFFECT_RE.search(tok) for tok in cmd.tokens):
        return True
    argv = seg.argv
    if not argv:
        return False
    head = argv[0]
    if head not in _ENVIRONMENT_PRESERVING_COMMANDS:
        return True
    if head == "gh":
        sub = gh_subcommand(argv, seg.redirections)
        return sub is None or sub[1] not in _READ_ONLY_GH_VERBS
    if head == "git":
        # `git diff --output=.git/config` writes a file
        return (
            len(argv) < 2
            or argv[1] not in _REPOSITORY_PRESERVING_GIT_SUBCOMMANDS
            or any(tok.startswith("--output") or tok == "-o" for tok in argv[2:])
        )
    if head == "cd":
        return len(argv) != 2 or argv[1].startswith("-")
    return False


class _ShellState:
    """What the tracking knows of one shell as a line runs in it: its
    directory (None when unknown), the control structures open in it, whether
    a ``|`` / ``&`` has been read in the current list, and where it is in the
    current and-or list
    (the commands an ``&&`` / ``||`` chain joins).

    ``provisional`` marks a directory a ``cd`` inside an ``&&`` chain moved
    to: the commands the chain still joins run only if that ``cd`` did, so
    they run there, but the commands after the chain may run without it."""

    __slots__ = ("and_list", "control", "cwd", "list_cwd", "list_moved", "mid_list", "piped", "provisional")

    def __init__(self, cwd: str | None) -> None:
        self.cwd = cwd
        self.control = 0
        self.piped = False
        #: The directory the current and-or list started in.
        self.list_cwd = cwd
        #: A command of the current and-or list has been read.
        self.mid_list = False
        #: Every operator of the current and-or list so far is `&&` (or `|`).
        self.and_list = True
        #: A command of the current and-or list may have moved this shell.
        self.list_moved = False
        self.provisional = False

    def apply_op(self, op: str) -> None:
        """Read the operator ``op`` after a command of this shell. Reading the
        same operator twice changes nothing."""
        if op in _SUBSHELL_OPS:
            self.piped = True
        if op in _LIST_END_OPS:
            if op == "&":
                # bash runs the whole and-or list in the background, in a
                # subshell; zsh runs the first command of a longer one in
                # this shell (`cd x && true & …` runs `…` in x)
                self.cwd = None if self.mid_list and self.list_moved else self.list_cwd
            elif self.provisional:
                self.cwd = None
            # a pipeline ends with its list: what follows runs in this shell
            self.piped = False
            self.provisional = False
            self.mid_list = False
            self.and_list = True
            self.list_moved = False
            self.list_cwd = self.cwd
            return
        self.mid_list = True
        if op == "||":
            # what follows runs when something before it failed, a `cd` too
            self.and_list = False
            if self.provisional:
                self.cwd = None
                self.provisional = False


def _exported_functions() -> frozenset[str]:
    """The names of the functions bash imports from the environment:
    ``BASH_FUNC_<name>%%``, or ``BASH_FUNC_<name>()`` as older patched bashes
    export them."""
    names = set()
    for key in os.environ:
        if key.startswith("BASH_FUNC_"):
            name = key[len("BASH_FUNC_") :]
            names.add(name[:-2] if name.endswith(("%%", "()")) else name)
    return frozenset(names)


class _LineContext:
    """Follows a line command by command, the way the shell runs it, to give
    each segment its directory and its ``repository_redirected`` flag.

    A plain ``cd <dir>`` to a directory that exists moves its shell; a
    subshell, a substitution and a shell's heredoc body start where their
    parent was (a body: where the command reading it runs) and leave it
    there. A ``cd`` inside an ``&&`` chain moves the commands the chain still
    joins, which run only if it did. The directory becomes unknown wherever
    the shell may disagree with the tracking, never known but wrong: a
    ``cd`` that may not run (after an ``||``, or after the end of the ``&&``
    chain it is in), one that may fail (to a directory that does not exist
    now, or with an ``||`` after it; past its ``&&`` chain, any after a
    command that may have removed its directory), one in a pipeline or the
    background (it runs in a subshell), everything after a backgrounded
    and-or list of more than one command that moved the shell (zsh runs its
    first command in the shell itself), a ``cd`` in a group, ``case`` or
    control structure, with an option, a dynamic or directory-stack operand,
    an environment of its own, a wrapper or a zsh precommand modifier, a
    relative ``cd`` CDPATH may redirect, ``pushd`` / ``popd`` / ``chdir``, a
    ``..`` that may follow a symlink (see :func:`_resolve_dir`), everything
    from a command whose words zsh may run as a command (see
    :func:`_zsh_reads_a_command_in_its_words`), and
    everything after a command that runs code the tracking does not read or
    changes how ``cd`` runs (``eval``, ``source``, ``.``, ``alias``, a
    function definition or a write to zsh's function table, a zsh precommand
    modifier, see ``_DIRECTORY_UNTRACKING_COMMANDS``). Deny by default,
    everything from the first command whose command words (a wrapper or the
    command it runs) are not all plain words (see
    ``_PLAIN_COMMAND_WORD_RE``), or that may run a function the inherited
    environment exports (``BASH_FUNC_…``), or whose words hold an expansion
    other than a plain parameter or a substitution, or arithmetic that may
    assign (see ``_Command.expands``), and on a line whose inherited
    environment exports a ``command_not_found_handle`` or sets ``keyword``
    in ``SHELLOPTS``. Everything that untracks goes through
    :meth:`_untrack`, so an untracked line is a redirected one. A
    physical ``cd`` (an inherited ``SHELLOPTS`` with ``physical``) lands in
    the same directory as the tracked one: no tracked ``..`` follows a
    symlink (see :func:`_resolve_dir`).
    """

    def __init__(self, cwd: str | None, changed: bool) -> None:
        self.root_cwd = cwd
        #: An earlier segment (or the line a `-c` string runs from) may have
        #: changed the shell's environment or the repository's configuration.
        self.changed = changed
        #: The functions bash imports from the environment (`BASH_FUNC_cd%%`).
        self.exported = _exported_functions()
        # bash runs an exported `command_not_found_handle` for any command it
        # does not find, and applies an exported `SHELLOPTS`, whose `keyword`
        # makes any `NAME=value` argument an assignment (`gh pr view GH_REPO=a/b`)
        everywhere = "command_not_found_handle" in self.exported or "keyword" in os.environ.get(
            "SHELLOPTS", ""
        ).split(":")
        self.inherited = everywhere or any(os.environ.get(name) for name in REPOSITORY_SELECTING_ENV_VARS)
        #: A command that changes how later commands and `cd`s run was read.
        #: A `-c` string whose line may have changed the environment may run
        #: a startup file first, or a function the line defined and exported
        #: (`cd() { …; }; export -f cd`). Only :meth:`_untrack` sets it, with
        #: ``changed``: an untracked line is a redirected one.
        self.untracked = False
        if changed or everywhere:
            self._untrack(None)
        self.states: dict[_Scope | None, _ShellState] = {}
        #: The directory of each command's shell when it starts (where an
        #: unquoted heredoc body is expanded), and where the command itself
        #: runs (where a heredoc body it reads as commands runs).
        self.before: dict[_Command, str | None] = {}
        self.reader: dict[_Command, str | None] = {}

    def _state(self, scope: _Scope | None) -> _ShellState:
        state = self.states.get(scope)
        if state is None:
            if scope is None or scope.parent is None:
                cwd = self.root_cwd
            elif scope.anchor is not None:
                cwd = (self.reader if scope.reads else self.before).get(scope.anchor)
            else:
                parent = self._state(scope.parent)
                op, in_compound = scope.pending
                if op and not in_compound and not parent.control:
                    # the operator after a subshell or group before this
                    # one, which the parent has not read yet
                    parent.apply_op(op)
                cwd = parent.cwd
            state = self.states[scope] = _ShellState(cwd)
        return state

    def _untrack(self, state: _ShellState | None) -> None:
        """Know no directory from here on, and take the line as redirected:
        what untracks may have changed the environment too."""
        self.untracked = self.changed = True
        if state is not None:
            state.cwd = state.list_cwd = None
            state.list_moved = True

    def step(self, cmd: _Command, reserved: list[str], seg: Segment | None) -> None:
        """Give ``seg`` (``cmd``'s segment, None for reserved words alone) its
        context, then apply ``cmd`` to the state of its shell."""
        state = self._state(cmd.scope)
        if _zsh_reads_a_command_in_its_words(cmd):
            # a command the tracking reads as words may move zsh's shell
            self._untrack(state)
        if cmd.expands or (
            seg is not None
            and (
                not self.exported.isdisjoint(seg.command_words)
                or not _literal_command_words(cmd, reserved, seg)
            )
        ):
            # Expanding the command's words may run code in this shell, and a
            # command word that is not plain or an exported function may be
            # any command: either may move the shell, export anything or
            # redefine `cd` before or as the command runs.
            self._untrack(state)
        if self.untracked:
            state.cwd = state.list_cwd = None
        if cmd.op_before and not cmd.op_before_in_compound and not state.control:
            # the operator before the command: after a subshell or group,
            # which carries none itself, it is read here (or when a child
            # shell opens before it, see `_state`)
            state.apply_op(cmd.op_before)
        self.before[cmd] = state.cwd
        self.reader[cmd] = None
        if cmd.substituted:
            # a substitution read after the command ran before it, where the
            # command starts (see `_Command.substituted`)
            self._untrack(state)
        if any(tok in _CTRL_OPEN_WORDS for tok in reserved):
            state.control += 1
        if seg is not None:
            seg.cwd = state.cwd
            for path in seg.chdir:
                # `env` itself may be a function by now
                seg.cwd = (
                    None if self.untracked else _cd_lands(_resolve_dir(seg.cwd, path, changed=self.changed))
                )
            seg.repository_redirected = (
                self.inherited
                or self.changed
                or _sets_own_context(seg)
                or cmd.reads_body
                or _redirects_itself(seg)
            )
            if seg.argv and not seg.argv[0].startswith("<<") and not _is_sink_command(cmd):
                # A body fed to a compound command (`( … ) <<EOF`) or to a
                # `cat` piping it on is read by a command the tracking does
                # not place: unknown.
                self.reader[cmd] = seg.cwd
            self._move(state, cmd, reserved, seg)
            if _may_redirect_later(seg, cmd):
                self.changed = True
            if (
                _untracks_directories(seg)
                or _writes_function_table(seg, cmd, reserved)
                or _evaluates_arithmetic(seg)
            ):
                self._untrack(state)
        if cmd.defines_function or "function" in reserved:
            # a function may redefine `cd` (`cd() { builtin cd /; }`)
            self._untrack(state)
        for tok in reserved:
            if tok in _CTRL_CLOSE_WORDS and state.control > 0:
                state.control -= 1
        if cmd.op_after in _SUBSHELL_OPS:
            state.piped = True
        if cmd.op_after and not cmd.in_compound and not state.control:
            # an operator inside a group or control structure neither ends nor
            # chains the list the structure is part of
            state.apply_op(cmd.op_after)

    def _move(self, state: _ShellState, cmd: _Command, reserved: list[str], seg: Segment) -> None:
        head = seg.argv[0] if seg.argv else ""
        if head in _DIRECTORY_CHANGING_COMMANDS or _untracks_directories(seg):
            state.cwd = None
            state.list_moved = True
            return
        if head != "cd":
            return
        state.list_moved = True
        target = seg.argv[1] if len(seg.argv) == 2 else ""
        if not self.changed:
            # nothing earlier on the line can have changed HOME
            target = _expand_home(target)
        searched = not _CDPATH_EXEMPT_RE.match(target)
        if (
            not target
            # an option, or zsh's directory stack (`cd -1`, `cd +0`)
            or target.startswith(("-", "+"))
            or reserved
            or state.control
            or cmd.in_compound
            or seg.wrapped
            or seg.chdir
            or _sets_own_context(seg)
            or (state.mid_list and not state.and_list)
            or state.piped
            or cmd.op_after in _SUBSHELL_OPS
            or cmd.op_after == "||"
            or (searched and (self.changed or bool(os.environ.get("CDPATH"))))
        ):
            state.cwd = None
            state.provisional = False
            return
        state.cwd = _cd_lands(_resolve_dir(state.cwd, target))
        if state.cwd is not None and (state.mid_list or self.changed):
            # An earlier command may have removed or renamed the directory
            # since the hook looked (`rm -rf ./b; cd ./b`): the `cd` may fail,
            # so it moves only what its `&&` chain still joins.
            state.provisional = True


def split_segments(
    command: str,
    _depth: int = 0,
    _bodies_stripped: bool = False,
    _initial_ssh_state: str | None = None,
    _initial_buildkit_state: str | None = None,
    *,
    cwd: str | None = None,
    _redirected: bool = False,
) -> list[Segment]:
    """Split ``command`` into simple-command segments, as bash separates them
    (see :class:`_Lexer`): on newlines and control operators, spaced or not,
    and into subshells, groups and substitutions. A leading reserved word
    (``if``, ``then``, ``{``, ``!`` …), unquoted, is dropped from its segment. A shell
    ``-c <string>`` segment is followed by the segments of its string (see
    :func:`_shell_segments`).

    A command that cannot be tokenised (an unbalanced quote, a trailing
    backslash) yields one opaque segment with no ``argv``, never no segments,
    so a caller asking what every part of the line runs cannot take it for an
    empty line. The segment is marked ``untokenised``, which ``dispatch``
    refuses, when the line names git or gh, runs a cloud CLI or a gateway Docker command,
    or holds an expansion or line continuation that could
    build one, since the guards cannot see what such a line runs.

    Each segment carries its own context (see :class:`_LineContext`):
    ``cwd``, the directory it starts in when the line starts in ``cwd``
    (None when unknown), ``line_cwd`` (``cwd`` itself), and
    ``repository_redirected``. ``_redirected`` carries the latter into the
    segments of a shell ``-c`` string, which then follow no ``cd``."""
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
                cwd=cwd,
                _redirected=_redirected,
            )
        seg = Segment([], command, command)
        seg.parse_head = _guarded_word(command)
        seg.untokenised = bool(seg.parse_head or _EXPANSION_RE.search(command))
        seg.repository_redirected = True
        seg.line_cwd = cwd
        return [seg]
    segments: list[Segment] = []
    ssh_states = _unconditional_ssh_sock_states(commands, initial=_initial_ssh_state)
    buildkit_states = _unconditional_docker_buildkit_states(commands, initial=_initial_buildkit_state)
    context = _LineContext(cwd, _redirected)
    for cmd, ssh_state, buildkit_state in zip(commands, ssh_states, buildkit_states, strict=True):
        start = 0
        # a quoted or escaped word (`'!'`, `\{`) is no reserved word
        while (
            start < len(cmd.tokens)
            and cmd.tokens[start] in _RESERVED_WORDS
            and cmd.sources[start] == cmd.tokens[start]
        ):
            start += 1
        reserved, tokens = cmd.tokens[:start], cmd.tokens[start:]
        if not tokens:
            context.step(cmd, reserved, None)
            continue
        raw = shlex.join(tokens)
        if cmd.bodies:
            raw += "\n" + "\n".join(cmd.bodies)
        seg = Segment(tokens, raw, command)
        seg.source = cmd.source
        seg.redirections = _redirection_indices(seg.argv, tokens, cmd.sources[start:])
        if seg.argv and seg.argv[1:] == tokens[len(tokens) - len(seg.argv) + 1 :]:
            seg.sources = cmd.sources[len(cmd.sources) - len(seg.argv) :]
        if seg.argv[:1] in (["git"], ["gh"]) and _ambiguous_redirection(seg, tokens, cmd.sources[start:]):
            # a word the shell passes on that the guards would not see
            seg.untokenised = True
            seg.parse_head = seg.argv[0]
        if seg.argv[:1] == ["git"] and seg.redirections:
            idx = git_subcommand_index(seg.argv, seg.redirections)
            words = [seg.argv[k] for k in _argument_indices(seg.argv, seg.redirections) if 0 < k < (idx or 0)]
            if idx is not None and min(seg.redirections) < idx and _git_alias_definitions(words):
                # the alias expansion read a redirection as the subcommand
                # (`git -c alias.ci=commit 2>/dev/null ci`)
                seg.unparsed = True
        seg.ssh_auth_sock_state = ssh_state
        seg.docker_buildkit_state = buildkit_state
        seg.line_cwd = cwd
        context.step(cmd, reserved, seg)
        segments.extend(_shell_segments(seg, _depth, tokens, cmd.sources[start:]))
    return segments


def _ambiguous_redirection(seg: Segment, tokens: list[str], sources: list[str]) -> bool:
    """Whether a redirection of ``seg`` hides a word a shell passes on.

    A target that is empty once its quotes are removed (``<<<''``) leaves the
    operator alone in its word, which reads as if the next word were its
    target. The descriptor rule is bash's: zsh reads a descriptor of more than
    one digit (``10>``) or one a line continuation joins to its operator
    (``2\\<newline>>``) as an argument, and bash 3.2 a ``{name}`` one."""
    offset = len(tokens) - len(seg.argv)
    for index in seg.redirections or ():
        source = sources[offset + index]
        written = source.replace("\\\n", "")
        m = _REDIRECTION_RE.fullmatch(seg.argv[index])
        as_written = _REDIRECTION_RE.fullmatch(written)
        if m and not m.group("target") and as_written and as_written.group("target"):
            return True
        fd = re.match(r"\d+|\{[A-Za-z_][A-Za-z0-9_]*\}", written)
        if fd and (len(fd.group()) > 1 or not source.startswith(written[: fd.end() + 1])):
            return True
    return False


def _redirection_indices(argv: list[str], tokens: list[str], sources: list[str]) -> frozenset[int] | None:
    """The indices in ``argv`` of the words ``sources`` writes with an unquoted
    redirection operator; None when ``argv`` is not the tail of ``tokens`` the
    unwrapping left (an alias expansion rewrote it)."""
    offset = len(tokens) - len(argv)
    if not argv or offset < 0 or tokens[offset + 1 :] != argv[1:]:
        return None
    return frozenset(
        index
        for index in range(1, len(argv))
        if _REDIRECTION_SOURCE_RE.match(sources[offset + index].replace("\\\n", ""))
    )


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


def _shell_script(argv: list[str]) -> tuple[str, int, int] | None:
    """The ``<string>`` of ``bash|sh|zsh [options] -c <string> …``, or of
    ``eval <args>…`` (its arguments joined by spaces, as bash joins them),
    with the slice of ``argv`` it is made of; None when ``argv`` is not such
    a call (a script, an interactive shell)."""
    args = _eval_args(argv)
    if args is not None:
        script = " ".join(args)
        return (script, len(argv) - len(args), len(argv)) if script else None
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
    return args[0], len(argv) - len(args), len(argv) - len(args) + 1


def _shell_reads_startup_files(seg: Segment) -> bool:
    """Whether the shell ``seg`` starts may run a startup file before its
    ``-c`` string, which may ``cd`` or export anything: zsh always reads
    ``~/.zshenv``, a login or interactive shell (``-l``, ``-i``, ``--login``,
    ``--rcfile``) its profile or rc file, and bash a ``BASH_ENV`` (``ENV``
    for the shells that read it)."""
    if _eval_args(seg.argv) is not None:
        return False
    if seg.argv[0] == "zsh":
        return True
    if any((seg.env.get(name) if name in seg.env else os.environ.get(name)) for name in ("BASH_ENV", "ENV")):
        return True
    args = seg.argv[1:]
    while args:
        tok = args.pop(0)
        if tok == "--" or tok[:1] not in ("-", "+") or len(tok) < 2:
            break
        if tok.startswith("--"):
            name = tok[2:].split("=", 1)[0]
            if name in ("login", "interactive", *_SHELL_LONG_VALUE):
                return True
            continue
        letters = tok[1:]
        if "l" in letters or "i" in letters:
            return True
        del args[: sum(ch in _SHELL_VALUE_FLAGS for ch in letters)]
    return False


def _expands_as_written(source: str) -> bool:
    """Whether the word ``source``, as written, holds an expansion the shell
    replaces with a value only known when it runs: a ``$`` or a backtick that
    is not inside single quotes or a ``$'…'`` string and not backslash-escaped,
    a glob or brace character (``*``, ``?``, ``[``, ``{``) outside any quotes
    and not backslash-escaped, or an unquoted ``~`` at the start of the word
    or after a ``=`` or ``:`` (zsh's ``=cmd`` too, at the start)."""
    i, n = 0, len(source)
    double = False
    if source[:1] in ("~", "="):
        return True
    while i < n:
        c = source[i]
        if c == "\\":
            i += 2
        elif not double and (c in _GLOB_CHARS or (c in "=:" and source.startswith("~", i + 1))):
            return True
        elif c in "$`":
            if double or not source.startswith("$'", i):
                return True
            i += 2
            while i < n and source[i] != "'":
                i += 2 if source[i] == "\\" else 1
            i += 1
        elif c == '"':
            double = not double
            i += 1
        elif c == "'" and not double:
            end = source.find("'", i + 1)
            i = n if end < 0 else end + 1
        else:
            i += 1
    return False


def _script_expands(argv: list[str], first: int, end: int, tokens: list[str], sources: list[str]) -> bool:
    """Whether the words ``argv[first:end]`` of a ``-c`` or ``eval`` string
    hold an expansion as written (see :func:`_expands_as_written`),
    ``tokens`` and ``sources`` being the segment's words before and after
    quote removal. Where ``argv`` is no longer a tail of ``tokens`` (a package
    runner's ``-c`` rewritten to ``sh -c``), every word counts."""
    offset = len(tokens) - len(argv)
    picked = sources
    if offset >= 0 and tokens[offset + 1 :] == argv[1:]:
        picked = sources[offset + first : offset + end]
    return any(_expands_as_written(source) for source in picked)


def _shell_segments(seg: Segment, depth: int, tokens: list[str], sources: list[str]) -> list[Segment]:
    """``seg``, followed by the segments of its shell ``-c`` string if it has
    one. ``tokens`` and ``sources`` are ``seg``'s words before unwrapping,
    after and before quote removal.

    The string's segments inherit ``seg``'s inline assignments (the shell
    exports them to what it runs) and count as wrapped. Past ``_SHELL_DEPTH``
    a ``-c`` string that names a guarded head marks ``seg`` unparsed instead,
    as does an ``eval`` with an option.
    """
    if _eval_has_option(seg.argv):
        seg.unparsed = True
        return [seg]
    found = _shell_script(seg.argv)
    if found is None:
        return [seg]
    script, first, end = found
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
    # The string starts where the shell does, and follows its own `cd`s,
    # unless something may run before it or change how its `cd` runs: a
    # startup file, one an earlier segment or the segment's own environment
    # may name (`export BASH_ENV=…`), or a function the line defined and may
    # have exported (`cd() { …; }; export -f cd`, see `_LineContext`), or
    # an expansion in the string as written, whose value, known only when the
    # shell runs, is read as code (`eval "echo $x; gh …"`).
    unknown = (
        _shell_reads_startup_files(seg)
        or seg.repository_redirected
        or _script_expands(seg.argv, first, end, tokens, sources)
    )
    inner = split_segments(
        script,
        depth + 1,
        _initial_ssh_state=child_ssh_state,
        _initial_buildkit_state=child_buildkit_state,
        cwd=None if unknown else seg.cwd,
        _redirected=unknown,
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
        sub.line_cwd = seg.line_cwd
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

# ``gh``'s own second names for a subcommand a guard keys on.
GH_SUBCOMMAND_ALIASES = {
    ("issue", "new"): "create",
    ("pr", "new"): "create",
    ("release", "new"): "create",
}

# The one-letter flags without a value, per subcommand that takes a title or a
# body. ``gh`` reads them grouped with a flag that has one (``-dt TITLE``). The
# same letter can take a value elsewhere: ``-r`` is ``--request-changes`` for
# ``pr review`` and ``--reviewer`` for ``pr create``.
_GH_BOOL_SHORTS = {
    ("issue", "comment"): "ew",
    ("issue", "create"): "ew",
    ("pr", "comment"): "ew",
    ("pr", "create"): "defw",
    ("pr", "merge"): "dmrs",
    ("pr", "review"): "acr",
}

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


def _argument_indices(argv: list[str], redirections: Collection[int] | None) -> list[int]:
    """The indices of the words of ``argv`` the command sees: without the
    redirections at ``redirections`` (see ``Segment.redirections``) and, for
    one whose operator stands alone, the word after it."""
    redirections = redirections or ()
    out: list[int] = []
    i = 0
    while i < len(argv):
        if i in redirections:
            m = _REDIRECTION_RE.fullmatch(argv[i])
            i += 1 if m is None or m.group("target") else 2
            continue
        out.append(i)
        i += 1
    return out


def git_subcommand_index(argv: list[str], redirections: Collection[int] | None = None) -> int | None:
    """Index into ``argv`` of the ``git`` subcommand (``\"commit\"``,
    ``\"push\"``, ...), skipping global flags and their values so
    ``git -C /tmp commit`` resolves the same as ``git commit``, and the
    redirections at ``redirections`` (``git 2>/dev/null commit``). None if
    ``argv`` is not a ``git`` call, or if no subcommand can be identified.

    Without this, a guard anchored on a fixed ``argv[:2]`` slice is fail-open
    for any ordinary global flag before the subcommand (``git -C <dir>
    commit``, ``git -c core.editor=true commit``, ``git --no-pager commit``),
    the same bypass ``gh_subcommand`` above already guards against for ``gh``.
    """
    if not argv or argv[0] != "git":
        return None
    words = _argument_indices(argv, redirections)
    k = 1
    while k < len(words):
        tok = argv[words[k]]
        if tok.startswith("-") and tok != "-":
            k += 2 if "=" not in tok and tok in GIT_VALUE_FLAGS else 1
            continue
        return words[k]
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


def gh_subcommand(argv: list[str], redirections: Collection[int] | None = None) -> tuple[str, str] | None:
    """For an argv whose first token is ``gh``, return ``(group, sub)`` skipping
    global flags and their values, and the redirections at ``redirections``
    (``gh pr 2>/dev/null create``), e.g. ``(\"pr\", \"comment\")``. None if not a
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
    argv = [argv[k] for k in _argument_indices(argv, redirections)]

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
            if n + 1 >= len(positional):
                return None
            sub = positional[n + 1]
            return tok, GH_SUBCOMMAND_ALIASES.get((tok, sub), sub)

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


def _ungroup_gh_shorts(argv: list[str]) -> list[str]:
    """``argv`` with grouped one-letter flags written apart (``-dt X`` as
    ``-d -t X``), so :func:`_opt_value` finds the one that takes a value. A word
    that is itself an option's value stays as it is."""
    bools = _GH_BOOL_SHORTS.get(gh_subcommand(argv) or ("", ""), "")
    if not bools:
        return argv
    out: list[str] = []
    is_value = False
    for n, tok in enumerate(argv):
        if is_value:
            out.append(tok)
            is_value = False
            continue
        if tok == "--":
            return out + argv[n:]
        while len(tok) > 2 and tok[0] == "-" and tok[1] in bools and tok[2] != "=":
            out.append(tok[:2])
            tok = f"-{tok[2:]}"
        out.append(tok)
        is_value = tok in _LONG_VALUE_OPTIONS or (len(tok) == 2 and tok[0] == "-" and tok[1] in "btFR")
    return out


#: The largest file a command names that the guards read; a larger one is unreadable.
COMMAND_FILE_MAX = 1024 * 1024


def _read_command_file(path: Path, *, errors: str = "replace") -> str:
    """The text of the regular file ``path``, read the way a guard may: opened
    without blocking, and only when it is a regular file of at most
    ``COMMAND_FILE_MAX`` bytes. Raises ``OSError`` for anything else (a FIFO,
    a device, ``/dev/stdin``, a directory, a larger file): reading one could
    hold the hook past its timeout, which some harnesses treat as allow, or
    read input the command itself was meant to get."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > COMMAND_FILE_MAX:
            raise OSError(f"{path}: not a regular file of at most {COMMAND_FILE_MAX} bytes")
        data = os.read(fd, COMMAND_FILE_MAX + 1)
        if len(data) > COMMAND_FILE_MAX:
            raise OSError(f"{path}: larger than {COMMAND_FILE_MAX} bytes")
    finally:
        os.close(fd)
    return data.decode("utf-8", errors=errors)


def _command_file(path: str, cwd: str | None) -> Path | None:
    """The file a command running in ``cwd`` opens as ``path``: a relative
    path is taken from ``cwd``, and is None (unreadable) when ``cwd`` is
    unknown, never from the hook's own directory."""
    if os.path.isabs(path):
        return Path(path)
    return None if cwd is None else Path(cwd) / path


def gh_body_text(argv: list[str], *, include_title: bool, read_files: bool, cwd: str | None) -> str:
    """Concatenate the inline ``--body`` (and optionally ``--title``) plus, when
    ``read_files`` is set, the contents of any ``--body-file``, read from
    ``cwd``, the directory the command runs in (see :func:`_command_file`)."""
    argv = _ungroup_gh_shorts(argv)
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
            target = _command_file(path, cwd)
            try:
                if target is None:
                    raise OSError(path)
                parts.append(_read_command_file(target))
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
    # Explicitly, since a repository's own `protocol.<name>.allow` would
    # otherwise re-enable them over `protocol.allow`.
    "-c",
    "protocol.ext.allow=never",
    "-c",
    "protocol.file.allow=never",
    "-c",
    "submodule.recurse=false",
)

# A partial clone does not fetch a missing object from its promisor remote.
_GIT_SAFE_ENV = {"GIT_NO_LAZY_FETCH": "1"}

#: The options of the ``git`` lookups that may narrow a check
#: (:meth:`GuardContext.private_destination` and the lookups sharing its
#: deadline), before the subcommand: ``--no-lazy-fetch`` as well as
#: ``_GIT_SAFE_ENV``, since git before 2.44 ignores the variable but exits with
#: an error on the option, so such a lookup fails and nothing is exempt.
GIT_LOOKUP_OPTIONS = ("--no-lazy-fetch",)


# Directories that hold installed programs, not a checkout, when the session
# starts below them.
_INSTALL_DIRS = frozenset({
    "/usr", "/usr/local", "/opt", "/opt/homebrew", "/opt/local", "/nix", "/nix/store",
    "/bin", "/sbin", "/Library", "/System", "/Applications",
})  # fmt: skip


def _project_dirs() -> list[str]:
    """The launch directory and those above it that may be a checkout, resolved.

    Home, its parents and the install locations are left out, as in the launcher."""
    home = os.path.realpath(os.path.expanduser("~"))
    here = Path(os.path.realpath(os.getcwd()))
    return [
        str(up)
        for up in (here, *here.parents)
        if up != up.parent and str(up) not in _INSTALL_DIRS and not Path(home).is_relative_to(up)
    ]


def _checkout_dirs(cwd: str) -> list[str]:
    """The checkout that holds ``cwd``, resolved, or ``cwd`` itself outside one."""
    start = Path(os.path.realpath(cwd))
    top = next((up for up in (start, *start.parents) if (up / ".git").exists()), start)
    home = os.path.realpath(os.path.expanduser("~"))
    if top == top.parent or str(top) in _INSTALL_DIRS or Path(home).is_relative_to(top):
        return []
    return [str(top)]


def find_program(name: str, cwd: str | None = None) -> str | None:
    """The first ``name`` on ``PATH`` that is not a file of the project or a cache, or None.

    ``PATH`` can hold directories of the project (a virtualenv, ``node_modules/.bin``)
    and the guard runs outside the sandbox. ``cwd`` names another checkout it is run for."""
    caches = [os.path.expanduser("~/.cache"), os.environ.get("XDG_CACHE_HOME")]
    checkouts = [*_project_dirs(), *(_checkout_dirs(cwd) if cwd else [])]
    skipped = [*map(Path, checkouts), *(Path(os.path.realpath(cache)) for cache in caches if cache)]
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        found = shutil.which(name, path=entry) if os.path.isabs(entry) else None
        if found is None:
            continue
        places = (Path(os.path.realpath(entry)), Path(os.path.realpath(found)))
        if not any(place.is_relative_to(directory) for place in places for directory in skipped):
            return found
    return None


def _kill_process_group(child: subprocess.Popen[str]) -> None:
    """Kill ``child`` and, on POSIX, the process group it leads.

    A child started with ``start_new_session`` leads its own group, so a
    wrapper script that runs the real tool without ``exec`` loses that
    grandchild too. A child not yet reaped keeps its pid, so the group id
    cannot name another process; a child that leads no group is only
    killed itself.
    """
    if child.returncode is None and sys.platform != "win32":
        with contextlib.suppress(OSError):
            os.killpg(child.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        child.kill()


def _run(
    args: list[str],
    cwd: str | None = None,
    timeout: float = GUARD_TIMEOUT,
    spawn: Callable[[list[str], str | None, dict[str, str] | None], subprocess.Popen[str]] | None = None,
) -> str | None:
    """Run a subprocess, returning stripped stdout, or None on any failure.

    The program is found with :func:`find_program`.

    A `git` command runs with `_GIT_SAFE_CONFIG` and `_GIT_SAFE_ENV`, so no
    program named in the repository's own config runs. A child still running
    after ``timeout`` seconds is killed. With ``spawn``, a stand-in for
    ``subprocess.Popen``, the child is started through it, so whoever owns
    ``spawn`` can kill the child as well, and a timeout kills the process
    group the child leads with it."""
    env = None
    if args[:1] == ["git"]:
        args = ["git", *_GIT_SAFE_CONFIG, *args[1:]]
        env = {**os.environ, **_GIT_SAFE_ENV}
    program = find_program(args[0], cwd)
    if program is None:
        return None
    try:
        if spawn is None:
            result = subprocess.run(
                [program, *args[1:]],
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            returncode, stdout = result.returncode, result.stdout
        else:
            with spawn([program, *args[1:]], cwd, env) as child:
                try:
                    stdout, _ = child.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    _kill_process_group(child)
                    raise
                returncode = child.returncode
    except OSError, subprocess.SubprocessError:
        return None
    if returncode != 0:
        return None
    return stdout.strip()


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


def find_repo_root(start: Path) -> Path | None:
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
# gh argument parsing
# --------------------------------------------------------------------------- #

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


def _git_start_dir(
    argv: list[str], sub_index: int, cwd: str | None, redirections: Collection[int] | None = None
) -> Path:
    """The directory ``git [-C <dir>]… <subcommand>`` runs as if started in."""
    base = Path(cwd) if cwd else Path.cwd()
    words = [k for k in _argument_indices(argv, redirections) if k < sub_index]
    k = 1
    while k < len(words):
        if argv[words[k]] == "-C" and k + 1 < len(words):
            base = base / argv[words[k + 1]]
            k += 2
            continue
        k += 1
    return base


def _command_dir(seg: Segment) -> str | None:
    """The directory ``seg`` acts in: its own (see :func:`split_segments`), moved
    by a ``git [-C <dir>]…`` before the subcommand; None when unknown."""
    cwd = seg.cwd
    idx = git_subcommand_index(seg.argv, seg.redirections)
    if idx is None:
        return cwd
    words = [k for k in _argument_indices(seg.argv, seg.redirections) if k < idx]
    k = 1
    while k < len(words):
        if seg.argv[words[k]] == "-C" and k + 1 < len(words):
            # `chdir()` takes a `..` after a symlink physically, and an
            # earlier command may have replaced a directory with one
            cwd = _resolve_dir(cwd, seg.argv[words[k + 1]], changed=seg.repository_redirected)
            k += 2
            continue
        k += 1
    return cwd


def _commit_repo_root(
    argv: list[str], sub_index: int, cwd: str | None, redirections: Collection[int] | None = None
) -> Path | None:
    """The repository a ``git [-C <dir>]… commit`` would commit to."""
    return find_repo_root(_git_start_dir(argv, sub_index, cwd, redirections))


COMMIT_MESSAGE_FILE_MAX = 1024 * 1024  # bytes read from a `git commit -F` file


def _commit_message_file_text(
    argv: list[str], sub_index: int, cwd: str | None, redirections: Collection[int] | None = None
) -> str:
    """The message a ``git commit -F/--file <path>`` would read, or ``""``.

    AGENTS.md sends commit bodies through a file, so the command line alone
    no longer shows what the commit will say. A relative path is resolved the
    way git resolves it, against the ``-C``-adjusted start directory. A file
    that is missing or unreadable now yields nothing: git itself would fail on
    it, and one written earlier in the same command line does not exist yet
    when the hook runs — a known limit of any pre-execution check. So is a
    relative path where the directory the commit runs in is unknown.
    """
    # `-sF msg`: git reads the value-less flags before the `F` one by one.
    words = [re.sub(r"^-[aeinopqsvz]+(?=F)", "-", word) for word in argv[sub_index + 1 :]]
    path = _opt_value(words, "-F", "--file")
    if not path or path == "-":
        return ""
    target = Path(path)
    if not target.is_absolute():
        if cwd is None:
            return ""
        target = _git_start_dir(argv, sub_index, cwd, redirections) / target
    try:
        return _read_command_file(target)[:COMMIT_MESSAGE_FILE_MAX]
    except OSError:
        return ""


def guard_commit_trailer(seg: Segment, cwd: str | None) -> str | None:
    idx = git_subcommand_index(seg.argv, seg.redirections)
    if idx is None or seg.argv[idx] != "commit":
        return None
    message = seg.raw + "\n" + _commit_message_file_text(seg.argv, idx, cwd, seg.redirections)
    if not re.search(r"co-authored-by:", message, re.IGNORECASE):
        return None
    if seg.override("MAGPIE_ALLOW_COAUTHOR"):
        return None
    # The convention can only widen what is allowed: with the directory
    # unknown, the default stands.
    convention = resolve_commit_attribution(
        _commit_repo_root(seg.argv, idx, cwd, seg.redirections) if cwd is not None else None
    )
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


# jq's `env` and `$ENV` read the environment of the gh process.
_GH_JQ_ENV_RE = re.compile(r"\benv\b", re.IGNORECASE)
# `--jq` / `-q`, also last among combined short flags (`-cq`), with the filter
# in the next word or in the same one.
_GH_JQ_OPTION_RE = re.compile(r"--jq|-[A-Za-z]*?q")
_GH_JQ_ATTACHED_RE = re.compile(r"(?:--jq=|-[A-Za-z]*?q=?)(.+)", re.DOTALL)
# An option whose name the shell still builds (`-{q,q}`, `--j${X}q`), and an
# expansion that spells the option out (`${X:--q}`, `$(echo --jq)`).
_GH_BUILT_OPTION_RE = re.compile(r"-[^=\s]*[$`*?\[{]")
_GH_JQ_IN_EXPANSION_RE = re.compile(r"[$`].*(?<!\w)-+[A-Za-z]*q", re.DOTALL)


def _shell_expands(source: str) -> bool:
    """Whether the shell may still change the word written as ``source``."""
    i = 0
    in_double = False
    while i < len(source):
        c = source[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            in_double = not in_double
        elif c == "'" and not in_double:
            ansi = source[i - 1 : i] == "$"
            i += 1
            while i < len(source) and source[i] != "'":
                i += 2 if ansi and source[i] == "\\" else 1
        elif c == "$" and source[i + 1 : i + 2] in ("", "'", '"', " "):
            pass  # a plain `$`, or the start of `$'…'`
        elif c in "$`" or (c in "*?[{" and not in_double):
            return True
        i += 1
    return False


def _gh_jq_filters(argv: list[str], redirections: Collection[int] | None = None) -> dict[int, str]:
    """Every ``--jq`` / ``-q`` value of a ``gh`` call, in any spelling gh accepts,
    by the index of the word that holds it. The redirections at ``redirections``
    are not words gh sees (``--jq 2>/dev/null .x``)."""
    filters: dict[int, str] = {}
    words = _argument_indices(argv, redirections)
    for i, following in zip(words, [*words[1:], None], strict=True):
        tok = argv[i]
        attached = _GH_JQ_ATTACHED_RE.fullmatch(tok)
        if attached:
            filters[i] = attached[1]
        elif _GH_JQ_OPTION_RE.fullmatch(tok) and following is not None:
            filters[following] = argv[following]
    return filters


def _gh_option_built(word: str, source: str) -> bool:
    """Whether the shell may turn ``word``, written as ``source``, into the
    ``--jq`` / ``-q`` option of a ``gh`` call."""
    if _GH_BUILT_OPTION_RE.match(word) or _GH_JQ_IN_EXPANSION_RE.match(word):
        return True
    # a brace list that starts the word is several words: `{-q,.x}`
    return word.startswith("{") and "," in word and _shell_expands(source.partition("$")[0])


def guard_gh_jq_env(seg: Segment, cwd: str | None) -> str | None:
    if not seg.argv or seg.argv[0] != "gh" or seg.override():
        return None
    filters = _gh_jq_filters(seg.argv, seg.redirections)
    built = {i: source for i, source in enumerate(seg.sources or ()) if _shell_expands(source)}
    if any(i in filters or _gh_option_built(seg.argv[i], source) for i, source in built.items()):
        return (
            "agent-guard[gh-jq-env]: the shell would still change this `gh` call's `--jq` filter or an "
            "option name (a variable, a substitution, a brace or a glob), so the guard cannot read it. "
            "Write options out, put a space before their value, and put the filter in single quotes."
        )
    if not any(_GH_JQ_ENV_RE.search(value) for value in filters.values()):
        return None
    return (
        "agent-guard[gh-jq-env]: this `gh` call's `--jq` filter uses `env` or `$ENV`, which reads the "
        "environment instead of GitHub's answer. Filter on the returned fields only; when a field or a "
        "value is itself named `env`, print the JSON without `--jq` and pick it out there."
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
    idx = git_subcommand_index(seg.argv, seg.redirections)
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
    # The guard only refuses, so with that directory unknown it reads the one
    # the line starts in (``seg.line_cwd``), as it did before it followed `cd`.
    if cwd is None:
        cwd = seg.line_cwd
    if cwd is None:
        return None
    cwd = str(_git_start_dir(seg.argv, idx, cwd, seg.redirections))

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
            "`git -C <dir> push`: the guard follows only a plain `cd` earlier on the line, "
            "and reads the directory the line starts in where it cannot follow one. "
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
    "vetted-op-label": "vetted-ops",
    "vetted-op-tracker": "vetted-ops",
    "vetted-op-tracker-batch": "vetted-ops",
    "vetted-op-tracker-batch-unprompted": "vetted-ops",
    "vetted-op-git": "vetted-ops",
    "vetted-op-cloud": "vetted-ops",
    "vetted-op-grant": "vetted-ops",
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


#: The protected-cache launcher (tools/vetted-ops/launcher/vetted-op), relative
#: to the vetted-ops stable directory. It is the only supported way to start a
#: vetted-ops dispatcher outside the sandbox: it points uv at a cache the
#: sandbox cannot write, where a bare `uv run` / `uvx` reuses `~/.cache/uv`.
VETTED_LAUNCHER = "launcher/vetted-op"
VETTED_LAUNCHER_STABLE = VETTED_STABLE_BASE + "vetted-ops/" + VETTED_LAUNCHER
#: The ``option`` ``_vetted_launch`` reports for a launcher launch.
LAUNCHER_OPTION = "launcher"
#: Entry points the launcher selects with its first argument; with none of
#: these first, it runs the write dispatcher ``vetted-op``.
_LAUNCHER_ENTRIES = frozenset(
    {
        "vetted-op",
        "vetted-op-read",
        "vetted-op-label",
        "vetted-op-tracker",
        "vetted-op-tracker-batch",
        "vetted-op-tracker-batch-unprompted",
        "vetted-op-git",
        "vetted-op-checks",
        "vetted-op-cloud",
        "vetted-op-approve",
        "vetted-op-grant",
        "vetted-ops-codex-rules",
    }
)


def _launcher_launch(argv: list[str]) -> tuple[str, str, str, int] | None:
    """``(LAUNCHER_OPTION, "", entry_point, index)`` for a launcher command, or None.

    The tokeniser keeps only the basename in ``argv[0]``; where the launcher
    was spelled is ``Segment.head``, which :func:`_vetted_launch` takes.
    """
    if not argv or argv[0] != "vetted-op":
        return None
    if len(argv) > 1 and argv[1] in _LAUNCHER_ENTRIES:
        return LAUNCHER_OPTION, "", argv[1], 1
    return LAUNCHER_OPTION, "", "vetted-op", 0


def _vetted_launch(argv: list[str], head: str | None = None) -> tuple[str, str, str, int] | None:
    """``(option, base, entry_point, index)`` for a launch of a vetted
    dispatcher, or None for any other command.

    A launcher launch reports ``LAUNCHER_OPTION`` and, as ``base``, the
    directory above the launcher's ``launcher/`` as ``head`` (the command name
    as written) spells it. A ``uv run --project`` / ``uvx --from`` launch
    reports that flag and its value. ``index`` is the entry point's position in
    ``argv``, so the caller can read what the dispatcher was asked to run.
    """
    launcher = _launcher_launch(argv)
    if launcher is not None:
        option, _, entry, index = launcher
        if entry not in VETTED_ENTRY_POINTS:
            return None  # vetted-op-checks and the helpers: nothing to guard
        written = (head or argv[0]).replace("\\", "/")
        suffix = "/" + VETTED_LAUNCHER
        base = written[: -len(suffix)] if written.endswith(suffix) else written
        return option, base, entry, index
    launch = _uv_launch(argv)
    if launch is None:
        return None
    option, base, entry, index = launch
    if base is None or entry not in VETTED_ENTRY_POINTS:
        return None
    return option, base, entry, index


def _vetted_spelling(entry: str) -> str:
    """The one spelling of ``entry`` the sandbox exclusion and permission rules name."""
    tool = VETTED_ENTRY_POINTS[entry]
    if tool == "vetted-ops":
        return f"{VETTED_LAUNCHER_STABLE} {entry}"
    return f"uvx --from {VETTED_STABLE_BASE}{tool} {entry}"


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
            f"`{VETTED_LAUNCHER_STABLE} vetted-op-cloud --caller <skill> <operation>`."
        )
    launch = _launcher_launch(seg.argv) or _uv_launch(seg.argv)
    head = command_name(launch[2]).lower() if launch else seg.argv[0].lower()
    if head not in _CLOUD_HEADS or seg.override():
        return None
    if head in _CLOUD_CLIS:
        return (
            f"agent-guard[cloud-cli]: direct `{head}` calls are refused. For a cloud read use "
            f"`{VETTED_LAUNCHER_STABLE} vetted-op-cloud --caller <skill> <operation>`."
        )
    if launch and launch[0] == LAUNCHER_OPTION and standalone and not seg.wrapped and not seg.env:
        index = launch[3]
        # Check the raw prefix too. A leading redirection is absent from argv,
        # and quoted words can miss the harness's literal exclusion and ask rule.
        raw = seg.command.strip()
        expected = f"{VETTED_LAUNCHER_STABLE} vetted-op-cloud"
        literal = index == 1 and (raw == expected or raw.startswith(expected + " "))
        native = (
            index == 1
            and any(seg.head == f"{root.rstrip('/')}/{VETTED_LAUNCHER}" for root in extra_vetted_read_roots)
            and raw.startswith(f"{seg.head} vetted-op-cloud")
        )
        if (literal or native) and not any(
            token.partition("=")[0] in {"--config", "--policy-from"} or _REDIRECTION_RE.fullmatch(token)
            for token in seg.argv[index + 1 :]
        ):
            return None
    return (
        f"agent-guard[cloud-cli]: run `{VETTED_LAUNCHER_STABLE} vetted-op-cloud …` alone, "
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

#: The entry points that run those writes: `vetted-op`, and `vetted-op-label`,
#: which runs the label writes without a prompt. A guard sees both alike, and
#: reads the same policy behind both.
VETTED_WRITE_ENTRIES = frozenset({"vetted-op", "vetted-op-label"})


def vetted_op_call(argv: list[str]) -> tuple[str, list[str]] | None:
    """``(operation, arguments)`` when ``argv`` launches a ``vetted-op`` operation.

    Only the write dispatchers are recognised: ``vetted-op`` and ``vetted-op-label``,
    which runs the same label writes without a prompt, so a guard on
    ``pr-add-label`` sees it from either. ``vetted-op-read`` and the tracker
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
    if entry not in VETTED_WRITE_ENTRIES:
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

    Returns None when ``argv`` launches neither ``vetted-op`` nor ``vetted-op-label``. Otherwise a dict
    with ``upstream_repo`` (``None`` when it is not certain), ``policy`` (the
    file that takes effect), ``policies`` (every candidate path) and ``error``
    (why the target is not certain, if it is not).
    """
    launch = _vetted_launch(argv)
    if launch is None or launch[2] not in VETTED_WRITE_ENTRIES:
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
        root = home if home is not None else account_home()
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
        home = str(Path.home()) if sys.platform == "win32" else account_home()
        if not home:
            return None
        base, value = Path(home), value[2:]
    return Path(os.path.abspath(base / value))


def account_home() -> str | None:
    """The account's home from the password database, never from ``HOME``,
    which an earlier command can reassign. None where there is none (Windows).
    Spelled as the database spells it, unresolved: a harness's rewrite hook
    writes that spelling, and ``_within`` resolves the roots it compares itself."""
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
    home = account_home()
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

    That is a user-scope script the exclusion names, the vetted-ops launcher
    under the stable ``~/.claude/magpie/…`` link, or a ``uv run --project`` /
    ``uvx --from`` launch from such a link (adversarial-review and any later
    tool installed the same way).
    """
    if not seg.argv:
        return None
    if seg.argv[0] in EXCLUDED_SCRIPTS:
        return seg.head
    if seg.argv[0] == "vetted-op" and seg.head.startswith(VETTED_STABLE_BASE):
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
        if len(segments) == 1 and not seg.redirected:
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


def _launcher_spelling(
    seg: Segment, base: str, entry: str, cwd: str | None, extra_vetted_read_roots: Collection[str]
) -> str | None:
    """The spelling rule for a launcher launch (see guard_vetted_ops_spelling)."""
    head = seg.head.replace("\\", "/")
    if head == VETTED_LAUNCHER_STABLE:
        # Tokenising drops quotes, but a quoted or escaped `~` is not expanded:
        # the raw line must carry the bare spelling, and the exclusion matches a
        # command line only by its start, so not behind `env` / `command` either.
        bare = re.search(rf"(?:^|[\s;&|(]){re.escape(VETTED_LAUNCHER_STABLE)}(?=\s|$)", seg.command)
        if bare and not seg.wrapped:
            return None
        if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
            return None
        how = "behind `env` / `command`" if bare else "with a quoted or escaped `~`"
        return (
            f"agent-guard[vetted-ops-spelling]: run `{_vetted_spelling(entry)} …` as the whole "
            f"command with a bare `~`, not {how}: the sandbox exclusion matches only a command "
            "line that starts with that spelling."
        )
    if entry in {"vetted-op-read", "vetted-op-cloud"} and any(
        base == root.replace("\\", "/").rstrip("/") for root in extra_vetted_read_roots
    ):
        # A harness whose own rewrite hook substitutes an absolute stable root.
        return None
    # Refused: the stable path spelled any other way (expanded home, `$HOME`),
    # a bare or relative name (resolved from PATH or the working directory),
    # and a path inside the working tree, which is a checkout the agent can
    # edit. Another absolute or `~` path is a harness's own installed plugin
    # directory and is left to that harness's rules.
    stable_elsewhere = "/.claude/magpie/" in head or head.startswith(VETTED_STABLE_BASE)
    is_abs = head.startswith("/") or os.path.isabs(head)
    relative = not head.startswith("~") and not is_abs
    checkout = (
        (is_abs or head.startswith("~"))
        and not stable_elsewhere
        and _inside_checkout(os.path.expanduser(head), cwd)
    )
    if not (stable_elsewhere or relative or checkout or head.startswith("$")):
        return None
    if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
        return None
    return (
        f"agent-guard[vetted-ops-spelling]: `{entry}` must be launched as "
        f"`{_vetted_spelling(entry)} …`, spelled with the literal `~`, not `{seg.head}`. "
        "The sandbox exclusion and the permission rules name only that spelling: an expanded "
        "home path runs inside the sandbox, where gh cannot verify TLS, and a checkout path "
        "runs code the agent can edit, which must never be excluded from the sandbox. "
        "Re-run it with the `~` form. Override (developing the dispatcher itself): "
        "MAGPIE_ALLOW_VETTED_PATH=1."
    )


#: The sandbox-readable copy of vetted-ops that `vetted-op-checks` also starts from.
VETTED_OPS_SANDBOX_COPY = "~/.cache/apache-magpie/vetted-ops/current"


def _in_sandbox_grant_plan(seg: Segment, entry: str) -> bool:
    """Whether ``seg`` is `vetted-op-grant plan` started inside the sandbox, as documented.

    `plan` only reads the policy and the installed example, and it runs inside the
    sandbox, where the launcher's protected cache is not writable. No exclusion names
    a uv launch, so the uv cache it reuses cannot steer code outside the sandbox:
    the risk the launcher rule guards against does not arise. `add`, which writes,
    stays on the launcher. Only the one spelling the docs give is let through, with
    nothing else on the line: no other uv option (`--with` would add code), and no
    argument but `--json`.
    """
    expected = ["uv", "run", "--project", VETTED_OPS_SANDBOX_COPY, "vetted-op-grant", "plan"]
    return (
        entry == "vetted-op-grant"
        and seg.argv in (expected, [*expected, "--json"])
        and _bare_base(seg.command, "--project", VETTED_OPS_SANDBOX_COPY)
        and not seg.wrapped
        and not seg.env
    )


def guard_vetted_ops_spelling(
    seg: Segment, cwd: str | None = None, extra_vetted_read_roots: Collection[str] = ()
) -> str | None:
    launch = _vetted_launch(seg.argv, seg.head)
    if launch is None:
        return None
    option, base, entry, _index = launch
    tool = VETTED_ENTRY_POINTS[entry]
    if option == LAUNCHER_OPTION:
        return _launcher_spelling(seg, base, entry, cwd, extra_vetted_read_roots)
    if _in_sandbox_grant_plan(seg, entry):
        return None
    if tool == "vetted-ops":
        # A dispatcher started by uv directly reuses `~/.cache/uv`, which the
        # sandbox can write, so a sandboxed command could change the code that
        # then runs outside it. Only the launcher points uv at the protected cache.
        if seg.override("MAGPIE_ALLOW_VETTED_PATH"):
            return None
        return (
            f"agent-guard[vetted-ops-spelling]: start `{entry}` through the launcher, "
            f"`{_vetted_spelling(entry)} …`, not `{seg.argv[0]} {option} {base}`. "
            "The launcher runs it from a uv cache the sandbox cannot write; a direct "
            "`uv run` / `uvx` reuses `~/.cache/uv`, which a sandboxed command can change, "
            "and the sandbox exclusion no longer names that form. "
            "Override (developing the dispatcher itself): MAGPIE_ALLOW_VETTED_PATH=1."
        )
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
        # A harness whose own rewrite hook substitutes an absolute stable root;
        # its adapter passes the roots. Only vetted-op-read is rewritten by
        # that hook; a cloud launch at that root still prompts.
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
#: A Codex skill prompt is a user message the harness wraps in ``<skill>`` and ``</skill>``;
#: the name comes first.
_CODEX_SKILL_BLOCK = re.compile(r"<skill>\s*<name>([^<]+)</name>")


def _caller_values(argv: list[str], index: int) -> list[str]:
    """Every ``--caller`` value after the dispatcher's entry point, at ``argv[index]``."""
    rest = argv[index + 1 :]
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


def _codex_skill_invocations(entry: dict[str, object]) -> list[str]:
    """The skills a Codex transcript entry invokes, or an empty list.

    Codex has no ``Skill`` tool. When a skill is selected explicitly (``$name``
    or a structured ``skill`` input item), Codex injects its instructions as a
    user message wrapped in ``<skill>`` and ``</skill>``, with ``<name>`` first;
    that message is the invocation.
    """
    if entry.get("type") != "response_item":
        return []
    payload = entry.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "message" or payload.get("role") != "user":
        return []
    content = payload.get("content")
    if not isinstance(content, list):
        return []
    names: list[str] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") not in ("input_text", "text"):
            continue
        text = item.get("text")
        if not isinstance(text, str):
            continue
        stripped = text.strip()
        if not (stripped.startswith("<skill>") and stripped.endswith("</skill>")):
            continue
        match = _CODEX_SKILL_BLOCK.match(stripped)
        if match:
            name = match.group(1).strip()
            if name and name not in names:
                names.append(name)
    return names


def _is_codex_user_message(entry: dict[str, object]) -> bool:
    if entry.get("type") != "response_item":
        return False
    payload = entry.get("payload")
    return isinstance(payload, dict) and payload.get("type") == "message" and payload.get("role") == "user"


def running_skills(transcript_path: str | None) -> list[str]:
    """The skills that may be running, newest first, from a Claude Code or
    Codex transcript. Empty when there is none or the transcript cannot be read.

    In a Claude Code transcript, every skill invoked in the session back to the
    last prompt that is a slash command starting a skill counts. One skill can
    run another and carry on, also after the user answers in between:
    ``security-issue-fix`` runs ``security-issue-sync``, the user confirms its
    corrections, and issue-fix goes on writing. So the latest invocation alone
    is not the running skill, and a run can span any number of the user's
    prompts. The rule catches accidental caller swaps only, so the wider set is
    a cheaper error than refusing a skill's own caller. A prompt that is itself
    a slash command naming a skill starts that skill, and nothing before it
    counts.

    In a Codex transcript, the newest ``<skill>`` instruction message names the
    running skill, and an earlier skill prompt before it is replaced; the user's
    plain replies in between keep it running. Codex injects that message only
    for an explicit skill selection, so a skill the model reads implicitly is
    not seen; after an explicit skill, an implicit skill is checked against that
    explicit skill's callers.

    A Claude Code subagent's own transcript
    (``<session>/subagents/agent-*.jsonl``) holds no skill invocation of its own
    when the skill that started it is its parent's, so that parent session's
    transcript is read next.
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
            if (
                '"Skill"' not in line
                and "<command-name>" not in line
                and "<skill>" not in line
                and not ('"response_item"' in line and '"user"' in line)
            ):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            codex_names = _codex_skill_invocations(entry)
            if codex_names:
                for name in codex_names:
                    if name not in skills:
                        skills.append(name)
                continue
            if entry.get("type") == "response_item":
                if skills and _is_codex_user_message(entry):
                    break  # the prompt that selected this skill; nothing before it counts
                continue
            skill = _skill_invocation(entry)
            if skill and skill not in skills:
                skills.append(skill)
            if skill and _is_user_turn(entry):
                break  # a slash command started this skill; nothing before it counts
        if skills:
            return skills
    return []


def _is_codex_transcript(transcript_path: str | None) -> bool:
    """Whether the transcript is a Codex one (entries of type ``response_item``)."""
    if not transcript_path:
        return False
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
        for line in lines:
            if '"response_item"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("type") == "response_item":
                return True
    return False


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
    launch = _vetted_launch(seg.argv, seg.head)
    if launch is None or not launch[2].startswith("vetted-op") or not transcript_path:
        return None
    passed = _caller_values(seg.argv, launch[3])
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
    codex_hint = (
        " In Codex, start the intended skill explicitly with `$name` so it becomes the running skill."
        if _is_codex_transcript(transcript_path)
        else ""
    )
    return (
        f"agent-guard[vetted-ops-caller]: this turn runs {running}, whose callers are {names}, "
        f"but this launch passes `--caller {wrong[0]}`. A skill uses only its own caller's grants: "
        "if its caller is refused an operation, stop and tell the user, so they can grant it in "
        "the policy's `[callers]` table, rather than borrowing another skill's caller. "
        f"Override (set by whoever starts the agent, not inline): {CALLER_OVERRIDE_ENV}=1.{codex_hint}"
    )


# The framework's bundled guards — the universal `git` and `gh` rules that apply
# to every project regardless of which skills are installed. Domain-specific
# guards are owned and contributed by the skills that need them (e.g. the
# mention + mark-ready guards live in `skills/pr-management-triage/guards/`, the
# public-surface guard in `skills/security-issue-fix/guards/`); they are
# discovered at runtime, in place, without editing this file or re-wiring the
# hook — see "Contributing guards" above.
BUILTIN_GUARDS: tuple[Callable[[Segment, str | None], str | None], ...] = (
    guard_commit_trailer,
    guard_empty_rebase,
    guard_gh_jq_env,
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

# Wrappers the guards do not look through (they run their command as another
# user, under a tracer, a lock or a scheduler, repeatedly, or once per input).
# A segment of one that names `git` or `gh` as a word is tagged
# `opaque-wrapper`, so a guard that must fail closed on a command it cannot
# read sees it rather than letting it take the fast path.
OPAQUE_WRAPPERS = frozenset(
    {
        "sudo",
        "doas",
        "strace",
        "ltrace",
        "watch",
        "ionice",
        "chrt",
        "taskset",
        "flock",
        "unbuffer",
        "find",
        "parallel",
    }
)

# Colon-separated extra guard directories, searched before the discovered ones.
# Skill-owned guards no longer need it (``framework_root`` finds them in place);
# it remains the escape hatch for guards kept outside the framework tree.
GUARD_DIRS_ENV = "MAGPIE_GUARD_DIRS"


# --------------------------------------------------------------------------- #
# Contributed-guard extension API
# --------------------------------------------------------------------------- #


def _config_cell(text: str | None, key: str) -> str | None:
    """The value cell of the `` | `key` | value | `` row of a config text, or None."""
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] == f"`{key}`":
            return cells[1]
    return None


def _config_slugs(cell: str | None) -> set[str]:
    """The ``owner/name`` slugs of a cell that holds nothing else (backticked or
    not, comma or whitespace separated), lowercased; a TODO note, an ``e.g.``
    example or a placeholder declares nothing."""
    tokens = [t for t in re.split(r"[\s,]+", (cell or "").replace("`", " ")) if t]
    # Matched before lowercasing: some non-ASCII letters lowercase to ASCII.
    if tokens and all(_REPO_SLUG.fullmatch(t) for t in tokens):
        return {t.lower() for t in tokens}
    return set()


def _github_config_args(repo: str, filename: str) -> list[str]:
    """The ``gh`` call reading ``.apache-magpie-overrides/<filename>`` on ``repo``'s default branch."""
    return [
        "gh",
        "api",
        f"repos/{repo}/contents/{OVERRIDES_DIR}/{filename}",
        "-H",
        "Accept: application/vnd.github.raw",
    ]


def _term_module() -> types.ModuleType:
    """The generated ``forbidden_terms`` module; raises when it could not be imported."""
    if forbidden_terms is None:
        raise RuntimeError("the generated forbidden-term list could not be imported")
    return forbidden_terms


@functools.cache
def _term_rules() -> tuple[tuple[tuple[str, re.Pattern[str]], ...], tuple[re.Pattern[str], ...]]:
    """The compiled ``DEFAULT_TERMS``, and one pattern per framework identifier,
    longest first, matching it only as a whole name."""
    module = _term_module()
    terms = tuple(
        (label, re.compile(pattern, re.IGNORECASE | re.ASCII)) for label, pattern in module.DEFAULT_TERMS
    )
    names: list[str] = sorted(module.FRAMEWORK_IDENTIFIERS, key=len, reverse=True)
    identifiers = tuple(
        re.compile(rf"(?<![A-Za-z0-9_:-]){re.escape(name)}(?![A-Za-z0-9_-])") for name in names
    )
    return terms, identifiers


def find_forbidden_terms(
    text: str, *, framework_target: bool = False, framework_words: bool = False
) -> list[str]:
    """The labels of the disclosure terms in ``text`` (see :meth:`GuardContext.forbidden_terms`).

    With ``framework_target`` the exact framework identifiers are replaced by a
    space before the scan, except for the always-scanned terms; with
    ``framework_words`` as well, the framework-allowed labels are skipped.
    """
    terms, identifiers = _term_rules()
    if not text:
        return []
    scanned = text
    if framework_target:
        for rule in identifiers:
            scanned = rule.sub(" ", scanned)
    module = _term_module()
    always = module.ALWAYS_SCANNED_TERMS
    skipped = (
        set(module.FRAMEWORK_ALLOWED_TERMS) - set(always) if framework_target and framework_words else set()
    )
    return [
        label
        for label, rule in terms
        if label not in skipped and rule.search(text if label in always else scanned)
    ]


def _public_side(repo: str, upstreams: set[str], tracker: str, *, forks: bool = True) -> bool:
    """The framework repository, an upstream, or (with ``forks``) a fork of one:
    the same name under another owner, except under the tracker's own owner."""
    if repo == FRAMEWORK_REPO or repo in upstreams:
        return True
    owner, name = repo.split("/", 1)
    if not forks or owner == tracker.split("/", 1)[0]:
        return False
    return any(name == up.split("/", 1)[1] for up in upstreams)


#: The ``--jq`` filter of :meth:`GuardContext.repository_names`.
REPOSITORY_NAMES_JQ = "[.full_name, .parent.full_name, .source.full_name]"


def _plain_repo_slug(repo: str) -> bool:
    """Whether ``repo`` is written as a plain, lowercase ``owner/name``: the only
    form whose name a guard compares. ``HOST/OWNER/REPO``, a URL,
    ``owner/name.git`` and the wiki ``owner/name.wiki`` name a repository under
    another spelling, and an owner with a dot names a host, never a GitHub owner."""
    return (
        _REPO_SLUG.fullmatch(repo) is not None
        and repo == repo.lower()
        and "." not in repo.split("/", 1)[0]
        and not repo.endswith((".git", ".wiki"))
    )


def _remote_url_slug(url: str) -> str | None:
    """The ``owner/name`` of a remote URL on github.com (``https://github.com/owner/name``,
    ``ssh://github.com/owner/name``, ``git://github.com/owner/name``,
    ``user@github.com:owner/name``, any with ``.git``), or None for anything else,
    such as a local path, or a name that is not a plain ``owner/name``
    (:func:`_plain_repo_slug`). A remote on another host, or behind an ssh host
    alias, is None too: the lookups ask github.com, which may hold another
    repository of the same ``owner/name``."""
    m = re.fullmatch(
        r"(?:(?:https?|ssh|git)://(?:[^@/\s]+@)?([^/\s]+)/|[^@/\s]+@([^:/\s]+):)([^/\s]+/[^/\s]+?)(?:\.git)?/?",
        url.strip().lower(),
    )
    if m is None or re.sub(r":\d*$", "", m.group(1) or m.group(2)) != "github.com":
        return None
    slug = m.group(3)
    return slug if _plain_repo_slug(slug) else None


class _PrivateLookups:
    """What :meth:`GuardContext.private_destination`,
    :meth:`GuardContext.verified_upstreams`,
    :meth:`GuardContext.remote_repositories` and
    :meth:`GuardContext.repository_names` share across one dispatched command.

    One deadline, set by the first lookup, bounds every lookup of every
    segment and guard together; each answer, ``False`` included, each tracker
    found from a HEAD manifest, each GitHub manifest fetch, each visibility
    and each repository's names, failed ones included, is kept, so nothing is asked twice. Every ``git`` / ``gh`` child of a lookup
    is started through :meth:`spawn`, so :meth:`expire` can kill it from the
    thread that stopped waiting once its start has completed.
    """

    def __init__(self) -> None:
        self.deadline: float | None = None
        self.answers: dict[tuple[str | None, str], bool] = {}
        self.upstreams: dict[str | None, frozenset[str] | None] = {}
        self.remotes: dict[str | None, frozenset[str] | None] = {}
        self.trackers: dict[str | None, tuple[str, str, str] | None] = {}
        self.visibility: dict[str, bool] = {}
        self.names: dict[str, tuple[str, ...] | None] = {}
        self.manifests: dict[str, str | None] = {}
        self._lock = threading.Lock()
        self._children: list[subprocess.Popen[str]] = []
        self._expired = False

    def remaining(self) -> float:
        if self.deadline is None:
            self.deadline = time.monotonic() + PRIVATE_DESTINATION_BUDGET
        return max(0.0, self.deadline - time.monotonic())

    def spawn(self, args: list[str], cwd: str | None, env: dict[str, str] | None) -> subprocess.Popen[str]:
        """``subprocess.Popen`` for a lookup, refused once :meth:`expire` has run.

        The child starts outside the lock, so a slow start never holds up
        :meth:`expire`; a child whose start began before it and completes
        after it is killed here, which needs the hook process to still be running. A child
        still starting when the hook exits, as when its ``exec`` stalls on a
        hung mount, can outlive the hook.
        """
        with self._lock:
            if self._expired:
                raise OSError("the private-destination deadline has passed")
        child = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=sys.platform != "win32",
        )
        with self._lock:
            if not self._expired:
                self._children.append(child)
                return child
        _kill_process_group(child)
        raise OSError("the private-destination deadline has passed")

    def expire(self) -> None:
        """Kill every lookup child whose start has completed, with its process group, and refuse new starts."""
        with self._lock:
            self._expired = True
            for child in self._children:
                _kill_process_group(child)


class GuardContext:
    """The API passed to every **contributed** guard — ``guard(ctx) -> str | None``.

    A skill adds a guard by dropping an import-free ``*.py`` file in a discovered
    ``guards.d`` directory that defines a module-level ``guard(ctx)`` (and an
    optional ``TRIGGERS`` list of command families, e.g. ``["gh"]`` /
    ``["git:commit"]``). Returning a string denies the command with that reason;
    returning ``None`` allows it. Everything the guard needs is on ``ctx`` — it
    never imports ``agent_guard`` — so guards stay decoupled from the engine.

    The context is the segment's own, not the line's: ``cwd`` is the
    directory this command runs in, after any ``cd`` earlier on the line,
    ``env -C`` and ``git -C``, or None when the guards cannot know it (see
    :func:`split_segments`); ``repository_redirected`` is True when the
    inherited environment, an earlier segment or the segment's own
    environment may point ``git`` / ``gh`` at another repository. A guard
    that lets a command through because of where it runs (its checkout, its
    default repository) must not do so when ``cwd`` is None or
    ``repository_redirected`` is set. :meth:`run` runs in ``cwd``, or in the
    hook's own directory when ``cwd`` is None. ``cwd_assumed`` is True when
    the harness named no directory, so the line started in the hook's own
    one, which is only where the session started. ``earlier`` holds the
    segments that run before this one on the line, in order.
    """

    def __init__(
        self,
        seg: Segment,
        lookups: _PrivateLookups | None = None,
        earlier: Collection[Segment] = (),
        *,
        cwd_assumed: bool = False,
    ) -> None:
        self.seg = seg
        self.earlier: tuple[Segment, ...] = tuple(earlier)
        self.cwd = _command_dir(seg)
        self.cwd_assumed = cwd_assumed
        self.repository_redirected = seg.repository_redirected
        self._policy: dict[str, object] | None = None
        # Shared by every context of one dispatched command.
        self._lookups = lookups if lookups is not None else _PrivateLookups()

    @property
    def argv(self) -> list[str]:
        return self.seg.argv

    @property
    def raw(self) -> str:
        return self.seg.raw

    @property
    def source(self) -> str:
        """This command's words as written, quoting and expansions included."""
        return self.seg.source

    @property
    def ready_label(self) -> str:
        return os.environ.get(READY_LABEL_ENV, DEFAULT_READY_LABEL)

    def override(self, *names: str) -> bool:
        return self.seg.override(*names)

    def hook_override(self, *names: str) -> bool:
        """Whether one of ``names`` is set to exactly ``1`` in the hook's own
        environment, or ``MAGPIE_GUARD_OFF`` is set truthy there: for an
        override whoever starts the agent sets, never the command line
        (inline assignments are ignored)."""
        return any(os.environ.get(name) == "1" for name in names) or _hook_override(GLOBAL_OFF_ENV)

    def gh_subcommand(self) -> tuple[str, str] | None:
        return gh_subcommand(self.argv, self.seg.redirections)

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
        ``vetted-op`` launch, or when the directory it runs in is unknown.
        """
        if self._policy is None and self.cwd is not None:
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
        idx = git_subcommand_index(self.argv, self.seg.redirections)
        return self.argv[idx] if idx is not None else None

    def opt(self, short: str, long: str) -> str | None:
        return _opt_value(_ungroup_gh_shorts(self.argv), short, long)

    def opts(self, short: str, long: str) -> list[str]:
        """Every value of a repeatable flag; :meth:`opt` returns only the first."""
        return _opt_values(self.argv, short, long)

    def gh_body(self, *, include_title: bool = False, read_files: bool = True) -> str:
        return gh_body_text(self.argv, include_title=include_title, read_files=read_files, cwd=self.cwd)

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
        return self._github_config_text(repo, filename)

    def _github_config_text(self, repo: str, filename: str) -> str | None:
        """``.apache-magpie-overrides/<filename>`` on ``repo``'s default branch, on GitHub, or None."""
        return self.run(_github_config_args(repo, filename))

    def _committed_row(self, filename: str, key: str) -> str | None:
        return _config_cell(self._committed_config_text(filename), key)

    def private_destination(self, repo: str) -> bool:
        """Whether ``repo`` is the adopter's private tracker, or a private repository that tracker lists.

        The one way a guard widens a rule for a private destination. A value
        that narrows a check comes only from what the agent cannot write:

        - the tracker is the single ``tracker_repo`` of the project manifest
          committed at HEAD of the checkout at ``self.cwd``, the directory the
          command runs in (``git show``, never the working tree); with no such
          manifest, an unknown directory or a ``repository_redirected``
          command there is no tracker;
        - the tracker's own manifest, as GitHub serves it from its default
          branch, names itself ``tracker_repo``; its ``upstream_repo`` adds to
          the local one, and only its ``private_repos`` lists other
          repositories. ``repo``'s own manifest is never read, so a repository
          cannot name itself the tracker or list itself;
        - a repository ``private_repos`` lists counts only when that manifest
          also names an ``upstream_repo`` and GitHub reports the tracker
          ``private`` as well: a public tracker could list anything;
        - ``repo`` is not the framework repository, an ``upstream_repo``, or a
          fork of one (same name under another owner) unless it sits under the
          tracker's owner;
        - GitHub reports ``repo``'s ``visibility`` as ``private`` (not
          ``internal``);
        - every manifest cell used is wholly a list of ``owner/name`` slugs.

        It judges only the repository it is given. The caller establishes
        that ``repo`` is exactly where the command acts: one explicit
        repository, no ``GH_HOST`` / ``GH_REPO`` / ``GH_CONFIG_DIR`` in the
        hook's environment, and nothing earlier on the line that moves the
        command to another checkout or host.

        Every lookup of one dispatched command, across its segments and
        guards (:meth:`verified_upstreams`, :meth:`remote_repositories`
        and :meth:`repository_names` included),
        runs before one deadline
        ``PRIVATE_DESTINATION_BUDGET`` seconds after the first, in a daemon
        thread. The calling thread stops
        waiting at the deadline and itself kills every ``git`` / ``gh`` child
        whose start has completed by then, on POSIX with the process group it
        leads, so neither that child nor a process it started in that group
        outlives the hook. Once the hook stops waiting, no lookup begins to
        start another child. A child whose start was already under way then
        and completes later is killed by the lookup that started it while the
        hook process still runs; one still starting when the hook exits can
        outlive the hook. The budget stays below the smallest hook timeout a shipped
        adapter sets, so these lookups alone
        never reach a hook timeout, which some harnesses treat as allow. Any
        error, timeout or missing data answers False. Each answer, each
        tracker found from a HEAD manifest, each GitHub manifest fetch and
        each visibility, failed ones included, is kept for the rest of the
        command.
        """
        if not isinstance(repo, str) or not _REPO_SLUG.fullmatch(repo):
            return False
        # Lowercased only after the ASCII match: some non-ASCII letters
        # (the Kelvin sign) lowercase to ASCII.
        repo = repo.lower()
        if repo == FRAMEWORK_REPO:
            return False
        if self.cwd is None or self.repository_redirected:
            return False
        lookups = self._lookups
        key = (self.cwd, repo)
        if key not in lookups.answers:
            lookups.answers[key] = self._bounded(lambda: self._private_destination(repo)) is True
        return lookups.answers[key]

    def verified_upstreams(self) -> frozenset[str] | None:
        """The adopter's ``upstream_repo`` set, as only what the agent cannot write establishes it, or None.

        The way a guard tells a repository unrelated to the project (neither
        an upstream nor a fork of one) from one that may be the upstream. The
        tracker is found and confirmed as :meth:`private_destination` finds it
        (the manifest committed at HEAD of the checkout names it, its own
        manifest on GitHub's default branch names itself), and GitHub must
        report the tracker ``private``: a public repository can name itself a
        tracker too. The set is the ``upstream_repo`` of that GitHub manifest
        plus any the local HEAD manifest adds; None when the GitHub manifest
        names none (any repository may then be the upstream), and on any
        error, timeout or missing data. Shares the deadline and the caches of
        :meth:`private_destination`.
        """
        lookups = self._lookups
        if self.cwd not in lookups.upstreams:
            answer = self._bounded(lambda: self._verified_list("upstream_repo"))
            lookups.upstreams[self.cwd] = answer if isinstance(answer, frozenset) and answer else None
        return lookups.upstreams[self.cwd]

    def remote_repositories(self) -> frozenset[str] | None:
        """Every ``owner/name`` the remotes of the checkout at ``cwd`` name, as git resolves them, or None.

        Read from ``git remote -v`` (fetch and push URLs, after ``insteadOf``,
        ``pushInsteadOf`` and ``pushurl``), never from ``.git/config`` as
        written. None when ``cwd`` is None, ``repository_redirected`` is set,
        the checkout has no remote, a remote's URL names no ``owner/name``
        (a local path), or on any error or timeout. Shares the deadline of
        :meth:`private_destination`.
        """
        if self.cwd is None or self.repository_redirected:
            return None
        lookups = self._lookups
        if self.cwd not in lookups.remotes:
            answer = self._bounded(self._remote_repositories)
            lookups.remotes[self.cwd] = answer if isinstance(answer, frozenset) and answer else None
        return lookups.remotes[self.cwd]

    def _remote_repositories(self) -> frozenset[str] | None:
        listed = self._lookup_run(["git", "remote", "-v"])
        if listed is None:
            return None
        slugs: set[str] = set()
        for line in listed.splitlines():
            if not line.strip():
                continue
            # A partial clone's fetch line ends in its filter: `origin\t<url> (fetch) [blob:none]`.
            m = re.fullmatch(r"\S+\t(\S+) \((?:fetch|push)\)(?: \[[^\]\s]+\])?", line.rstrip("\r"))
            slug = _remote_url_slug(m.group(1)) if m else None
            if slug is None:
                return None
            slugs.add(slug)
        return frozenset(slugs)

    def repository_names(self, repo: str) -> tuple[str, ...] | None:
        """The names GitHub gives ``repo``, lowercased, or None.

        Its own after any rename or transfer (GitHub redirects the old name,
        and ``gh`` follows the redirect), and, for a fork, its parent's and its
        source's: a guard comparing a repository with an upstream compares
        these too, so neither a renamed upstream nor a fork under another name
        passes as unrelated. None when ``repo`` is not a plain ``owner/name``,
        when the answer is anything but those names, and on any error or
        timeout. Shares the deadline and the caches of
        :meth:`private_destination`.
        """
        if not isinstance(repo, str) or not _plain_repo_slug(repo):
            return None
        known = self._lookups.names
        if repo not in known:
            answer = self._bounded(lambda: self._repository_names(repo))
            known[repo] = answer if isinstance(answer, tuple) else None
        return known[repo]

    def _repository_names(self, repo: str) -> tuple[str, ...] | None:
        answer = self._lookup_run(["gh", "api", f"repos/{repo}", "--jq", REPOSITORY_NAMES_JQ])
        if answer is None:
            return None
        try:
            names = json.loads(answer)
        except ValueError:
            return None
        if not isinstance(names, list) or len(names) != 3 or not isinstance(names[0], str):
            return None
        if any(name is not None and not isinstance(name, str) for name in names):
            return None
        return tuple(name.lower() for name in names if isinstance(name, str))

    def _bounded(self, lookup: Callable[[], object]) -> object:
        """``lookup()`` run in a daemon thread within what is left of the
        command's one lookup budget; None on an error or when out of time."""
        remaining = self._lookups.remaining()
        if remaining <= 0:
            return None
        answer: list[object] = []

        def _lookup() -> None:
            try:
                answer.append(lookup())
            except Exception:
                answer.append(None)

        try:
            worker = threading.Thread(target=_lookup, daemon=True)
            worker.start()
            worker.join(remaining)
            if worker.is_alive():
                # Killed here, not by the worker's own timer, which can fire
                # only after this thread has returned and the hook has exited.
                self._lookups.expire()
                return None
        except Exception:
            self._lookups.expire()
            return None
        return answer[0] if answer else None

    def _lookup_run(self, args: list[str]) -> str | None:
        """``self.run`` for :meth:`private_destination`, killed at the command's deadline."""
        remaining = self._lookups.remaining()
        if remaining <= 0:
            return None
        if args[:1] == ["git"]:
            args = ["git", *GIT_LOOKUP_OPTIONS, *args[1:]]
        return _run(args, cwd=self.cwd, timeout=min(GUARD_TIMEOUT, remaining), spawn=self._lookups.spawn)

    def _tracker_manifests(self) -> tuple[str, str, str] | None:
        """``(tracker, local HEAD manifest, the tracker's GitHub manifest)``
        when the tracker confirms itself on GitHub, else None."""
        # The tracker candidate comes from the checkout this command runs in;
        # where that directory is unknown or git may be repointed, there is none.
        if self.cwd is None or self.repository_redirected:
            return None
        known = self._lookups.trackers
        if self.cwd not in known:
            known[self.cwd] = self._find_tracker()
        return known[self.cwd]

    def _find_tracker(self) -> tuple[str, str, str] | None:
        local = self._lookup_run(["git", "show", f"HEAD:{OVERRIDES_DIR}/{PROJECT_MANIFEST}"])
        if local is None:
            return None
        trackers = _config_slugs(_config_cell(local, "tracker_repo"))
        if len(trackers) != 1:
            return None
        tracker = next(iter(trackers))
        manifests = self._lookups.manifests
        if tracker not in manifests:
            manifests[tracker] = self._lookup_run(_github_config_args(tracker, PROJECT_MANIFEST))
        text = manifests[tracker]
        if text is None:
            return None
        if _config_slugs(_config_cell(text, "tracker_repo")) != {tracker}:
            return None
        return tracker, local, text

    def _is_private(self, repo: str) -> bool:
        # `visibility`, not `private`: an `internal` repository on GitHub
        # Enterprise also reports `private: true`, and is not private.
        known = self._lookups.visibility
        if repo not in known:
            visibility = self._lookup_run(["gh", "api", f"repos/{repo}", "--jq", ".visibility"])
            known[repo] = (visibility or "").strip() == "private"
        return known[repo]

    def _verified_list(self, key: str) -> frozenset[str] | None:
        """``key`` of the confirmed tracker's GitHub manifest, the tracker private
        on GitHub; for ``upstream_repo`` None when it names none, and with any
        the local HEAD manifest adds."""
        found = self._tracker_manifests()
        if found is None:
            return None
        tracker, local, text = found
        remote = _config_slugs(_config_cell(text, key))
        if key == "upstream_repo" and not remote:
            return None
        if not self._is_private(tracker):
            return None
        if key == "upstream_repo":
            remote |= _config_slugs(_config_cell(local, key))
        return frozenset(remote)

    def _private_destination(self, repo: str) -> bool:
        found = self._tracker_manifests()
        if found is None:
            return False
        tracker, local, text = found
        upstreams = _config_slugs(_config_cell(local, "upstream_repo"))
        upstreams |= _config_slugs(_config_cell(text, "upstream_repo"))
        if repo == tracker:
            return not _public_side(repo, upstreams, tracker, forks=False) and self._is_private(repo)
        # A listed repository rests on the tracker's manifest: only a private
        # tracker whose manifest names its upstream may list one.
        return (
            repo in _config_slugs(_config_cell(text, "private_repos"))
            and bool(_config_slugs(_config_cell(text, "upstream_repo")))
            and not _public_side(repo, upstreams, tracker)
            and self._is_private(tracker)
            and self._is_private(repo)
        )

    def forbidden_terms(
        self, text: str, *, target: str | None = None, trusted_target: bool = False
    ) -> list[str]:
        """The labels of the disclosure terms ``text`` holds, in the canonical
        order (``DEFAULT_TERMS`` of ``tools/vcs/src/magpie_vcs/publication.py``).

        With ``target`` the framework repository, its exact identifiers
        (``FRAMEWORK_IDENTIFIERS``) are cut out first, except for the
        ``ALWAYS_SCANNED_TERMS``, which are matched on the text as written; with
        ``trusted_target`` as well (nothing could steer the command to another
        repository), the ``FRAMEWORK_ALLOWED_TERMS`` words are not reported.
        Raises when the generated term list is missing, so a guard fails closed.
        """
        return find_forbidden_terms(
            text,
            framework_target=isinstance(target, str) and target.lower() == _term_module().FRAMEWORK_REPO,
            framework_words=trusted_target,
        )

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
        target = _command_file(path, self.cwd)
        if target is None:
            return None
        try:
            return json.loads(_read_command_file(target, errors="strict"))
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
                target = _command_file(value[1:], self.cwd)
                try:
                    if target is None:
                        raise OSError(value)
                    texts.append(_read_command_file(target))
                except OSError:
                    readable = False
            else:
                texts.append(value)
        for path in inputs:
            target = _command_file(path, self.cwd) if path != "-" else None
            if target is None:
                readable = False
                continue
            try:
                texts.extend(_json_strings(json.loads(_read_command_file(target, errors="strict"))))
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

    A guarded name (``GUARDED_HEADS``) or an opaque wrapper
    (``OPAQUE_WRAPPERS``) in any letter case is lowercased: on a
    case-insensitive filesystem (macOS, Windows) ``GIT`` and ``Gh`` run
    ``git`` and ``gh``, and where it is not, reading them as the command
    only adds a check.
    """
    base = head.replace("\\", "/").rsplit("/", 1)[-1]
    if base.lower().endswith(_WINDOWS_EXECUTABLE_SUFFIXES):
        base = base[:-4]
    if base.lower() in GUARDED_HEADS or base.lower() in OPAQUE_WRAPPERS:
        return base.lower()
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
        if command_name(seg.argv[0]) in OPAQUE_WRAPPERS and any(
            command_name(tok) in ("git", "gh") for tok in seg.argv[1:]
        ):
            kinds.add("opaque-wrapper")
            return kinds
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
        idx = git_subcommand_index(seg.argv, seg.redirections)
        if idx is not None:
            kinds.add(f"git:{seg.argv[idx]}")
    elif len(seg.argv) > 1 and head == "gh":
        # Same for TRIGGERS = ["gh:pr"] behind `gh -R <repo> pr ...`.
        sub = gh_subcommand(seg.argv, seg.redirections)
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
    path to, passed by its adapter (see guard_vetted_ops_spelling); a launch
    from one of them is let through as if it were spelled with ``~``.

    ``cwd`` is the directory the line starts in (the hook's own when None);
    every guard sees the directory of its own segment (see
    :func:`split_segments`).
    """
    if not command:
        return None
    # The harness named no directory: the line starts in the hook's own one,
    # which is only where the session started.
    cwd_assumed = cwd is None
    if cwd is None:
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = None
    contributed: list[tuple[Callable[[GuardContext], str | None], set[str] | None]] | None = None
    lookups = _PrivateLookups()
    segments = split_segments(command, cwd=cwd)
    for index, seg in enumerate(segments):
        if seg.untokenised and not seg.override():
            word = seg.parse_head
            subject = f"names `{word}`" if word else "contains a possible command expansion"
            return (
                f"agent-guard[parse]: this command {subject}, but its quoting cannot be parsed "
                "(an unbalanced quote, a trailing backslash, a `$'…'` escape the guard does "
                "not decode or that decodes to bytes that are not UTF-8, or a redirection bash and "
                "zsh read differently). Simplify the quoting so the "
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
        if seg.argv and seg.argv[0] in ("uv", "uvx", "vetted-op"):
            # `command_kinds` still tags the label operations a contributed
            # guard enforces, so those reach it like their `gh` form.
            # The checkout test only ever refuses: with the segment's directory
            # unknown it asks about the one the line starts in.
            reason = guard_vetted_ops_spelling(
                seg, seg.cwd if seg.cwd is not None else cwd, extra_vetted_read_roots
            ) or guard_vetted_ops_caller(seg, transcript_path)
            if reason:
                return reason
        kinds = command_kinds(seg)
        if not kinds:
            continue  # fast path — non-guarded command family
        # Docker has only the gateway-specific rule. Skip universal git
        # checks and contributed guard discovery on ordinary Docker calls.
        if kinds & _DOCKER_HEADS:
            reason = guard_buildx_security(seg, seg.cwd)
            if reason:
                return reason
            continue
        # Bundled guards (trusted, in-process; each self-filters its command).
        for builtin in BUILTIN_GUARDS:
            try:
                reason = builtin(seg, seg.cwd)
            except Exception:
                continue
            if reason:
                return reason
        # Contributed guards, discovered lazily once per command.
        if contributed is None:
            contributed = discover_guards()
        ctx = GuardContext(seg, lookups, segments[:index], cwd_assumed=cwd_assumed)
        for fn, triggers in contributed:
            if triggers is not None and not (triggers & kinds):
                continue
            try:
                reason = fn(ctx)
            except Exception as exc:
                if ctx.cwd is None:
                    # A guard written for a known directory (`Path(ctx.cwd)`)
                    # fails here: letting the command through would skip it.
                    # One that fails on a known directory is skipped, as before.
                    name = getattr(fn, "__module__", "").removeprefix("_agentguard_") or "contributed"
                    return (
                        f"agent-guard[{name}]: this guard failed ({type(exc).__name__}) on a "
                        "command whose directory is unknown (a `cd` earlier on the line the "
                        "guards do not follow), so it could not check it. Run the command from "
                        "its directory on a line of its own, or name the repository "
                        "(`--repo`, `git -C <dir>`)."
                    )
                continue
            if reason:
                return reason
    return guard_chained_exclusion(segments)


def vetted_ops_ask(command: str, home: str | None = None, extra_roots: Collection[str] = ()) -> str | None:
    """A reason to confirm a vetted-ops launch whose code the agent could have edited, or None.

    The dispatchers run outside the sandbox from ``~/.claude/magpie/<tool>``.
    The plugin cache and a pinned snapshot's copy both sit under ``~/.claude/``,
    which the sandbox cannot write. A framework checkout links that path into its
    own ``tools/`` instead, so its code is the agent's to edit: every launch
    through such a link must be confirmed, even `vetted-op-read`, which the
    permission rules otherwise allow without asking. `vetted-op-checks` runs
    inside the sandbox and is never asked about. ``extra_roots`` are the
    absolute stable roots the harness's own rewrite hook substitutes for `~`,
    passed by its adapter and checked the same way.
    """
    root = Path(home or os.path.expanduser("~"))
    protected = os.path.realpath(root / ".claude")
    # The absolute spellings of the stable path the guards let through: the
    # expanded home form, and the roots the harness's own rewrite hook substitutes.
    absolute_roots = {root / ".claude" / "magpie"} | {Path(r).parent for r in extra_roots}
    for seg in split_segments(command):
        launch = _vetted_launch(seg.argv, seg.head)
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


def writable(text: str) -> str:
    """``text`` with every lone surrogate spelled as its ``\\udcff`` escape.

    A reason quoting the event's command or a path can carry one from a JSON
    ``\\udcff`` escape; no encoder takes it and a strict JSON reader refuses
    it, so every reason an adapter writes goes through here."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _verdict(decision: Literal["deny", "ask"], reason: str) -> Verdict:
    """A :class:`Verdict` whose reason every adapter can write (see :func:`writable`)."""
    return Verdict(decision, writable(reason))


def evaluate(
    command: str,
    cwd: str | None = None,
    *,
    can_ask: bool,
    transcript_path: str | None = None,
    extra_vetted_read_roots: Collection[str] = (),
    sandbox: Sandbox | None = None,
) -> Verdict | None:
    """The one route from an adapter into the engine: a verdict, or None to allow.

    Runs :func:`dispatch`, then :func:`vetted_ops_ask`. ``can_ask`` says whether
    the harness's hook can ask the user; where it cannot, a launch that would be
    asked about is refused instead, with the override named. ``sandbox``
    describes the sandbox the harness runs commands in; given,
    :func:`~agent_guard.vetted_git.vetted_git_ask` runs when nothing else
    decided. That check only advises, so it is never turned into a refusal:
    ``sandbox`` requires ``can_ask=True``, and passing it without raises
    ``ValueError``. ``extra_vetted_read_roots`` are the absolute vetted-ops
    roots the harness itself rewrites the stable path to; they go to
    :func:`dispatch` and :func:`vetted_ops_ask`. The other arguments are passed
    to :func:`dispatch`. Each adapter renders the verdict in its own hook
    format.
    """
    if sandbox is not None and not can_ask:
        raise ValueError("`sandbox` only serves a hook that can ask; pass it with can_ask=True")
    reason = dispatch(command, cwd, transcript_path, extra_vetted_read_roots=extra_vetted_read_roots)
    if reason:
        return _verdict("deny", reason)
    ask = vetted_ops_ask(command, extra_roots=extra_vetted_read_roots)
    if not ask:
        if sandbox is None:
            return None
        try:
            git_ask = vetted_git_ask(command, cwd, sandbox)
        except Exception:
            git_ask = None  # an advisory check: never break the shell
        return _verdict("ask", git_ask) if git_ask else None
    if can_ask:
        return _verdict("ask", ask)
    return _verdict(
        "deny",
        ask.replace("Confirm only if", "This harness cannot ask, so it is refused; run it only if")
        + " Override: MAGPIE_ALLOW_VETTED_PATH=1.",
    )


# The vetted-git check imports the engine above and is loaded before the
# adapters, which take ``Sandbox`` from here.
from .vetted_git import Sandbox, vetted_git_ask  # noqa: E402

# Exit codes for the harness-neutral entry point (``--opencode`` and any future
# harness whose hook blocks on a non-zero child exit): 0 = allow, DENY = block.
ALLOW_EXIT = 0
DENY_EXIT = 2
# Usage error (no command supplied to ``--check`` / ``--exec``). Deliberately
# distinct from DENY_EXIT so a wrapper testing ``$? -eq 2`` for a *policy* deny
# never mistakes a misinvocation for a block. Matches sysexits ``EX_USAGE``.
USAGE_EXIT = 64


def emit(stream: Literal["stdout", "stderr"], text: str) -> bool:
    """Write ``text`` to ``sys.stdout`` or ``sys.stderr`` and flush it; False
    when the stream refused it. A character the stream's encoding lacks is
    written as a backslash escape. A stream that fails (a closed pipe) is
    dropped from ``sys``, so the flush at exit cannot fail again and replace the
    exit code the adapter returns: an adapter returns its deny exit whenever
    a deny it writes does not get out."""
    try:
        out = getattr(sys, stream)
        reconfigure = getattr(out, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
        out.write(text)
        out.flush()
    except Exception:
        setattr(sys, stream, None)
        return False
    return True


# The adapters (one module per harness, plus the hook schema two of them
# share) import the engine above, so they are loaded last; ``cli`` routes to
# them and the hook commands stay as they were.
from .harnesses.antigravity import antigravity_main  # noqa: E402
from .harnesses.claude import claude_event, main  # noqa: E402
from .harnesses.codex import codex_event, codex_main  # noqa: E402
from .harnesses.copilot import copilot_main  # noqa: E402
from .harnesses.freehand import freehand_main  # noqa: E402
from .harnesses.grok import grok_event, grok_main  # noqa: E402
from .harnesses.junie import junie_main  # noqa: E402
from .harnesses.kiro import kiro_main  # noqa: E402
from .harnesses.opencode import opencode_main  # noqa: E402
from .harnesses.shell import check_main, exec_main  # noqa: E402


def cli(argv: list[str] | None = None) -> int:
    """Route to the harness adapter named on the command line.

    No argument → inspect the parsed ``PreToolUse`` payload shape: Grok's
    camelCase ``toolName`` / ``toolInput`` routes to :func:`grok_event`;
    Claude Code's snake_case ``tool_name`` / ``tool_input`` routes to
    :func:`claude_event`, unless the event also carries Codex's ``turn_id`` and
    ``model``, which routes it to the Codex handler (no ``ask``).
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
    if args and args[0] == "--freehand":
        return freehand_main()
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
            return grok_event(event)
        # Codex runs the shared plugin hook without --codex and ignores `ask`; only it sends both fields.
        if isinstance(event, dict) and "turn_id" in event and "model" in event:
            return codex_event(event)
        return claude_event(event)
    if args and args[0] == "--check":
        return check_main(args[1:])
    if args and args[0] == "--exec":
        return exec_main(args[1:])
    return main()
