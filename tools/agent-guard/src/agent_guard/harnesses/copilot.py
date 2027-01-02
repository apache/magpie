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
"""Copilot CLI ``PreToolUse`` adapter (``--copilot``), with its read-only allowlist."""

import json
import os
import re
import shlex
import subprocess
import sys

from .. import ALLOW_EXIT, DENY_EXIT, emit, evaluate, find_program, writable

# Read-only commands the Copilot adapter answers ``allow`` for, so they never
# prompt (PRINCIPLES.md §1, "Avoiding prompt fatigue"). Matching is on parsed
# argv of a single simple command only: any shell metacharacter, redirection,
# substitution, chaining or glob character (`*`, `?`, `[`) falls back to
# Copilot's normal prompt, so every word runs exactly as it was matched.
_COPILOT_SHELL_META = re.compile(r"[;&|<>`$()\n\r\\{}*?\[]")
# The gh reads that skip the prompt: each names the options that take a value and
# the ones that do not. The subcommand comes first on the command line, an option
# is compared by its exact name, and an option that is not listed gets the prompt.
_COPILOT_GH_JSON = {"--json", "-q", "--jq"}
_COPILOT_GH_REPO = {"-R", "--repo"}
_COPILOT_GH_LIMIT = {"-L", "--limit"}
_COPILOT_GH_SEARCH = _COPILOT_GH_JSON | _COPILOT_GH_LIMIT | {
    "--created", "--language", "--match", "--order", "--owner", "--sort", "--updated", "--visibility",
}  # fmt: skip
_COPILOT_GH_SEARCH_THREADS = _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {
    "--app", "--assignee", "--author", "--closed", "--commenter", "--comments", "--interactions",
    "--involves", "--label", "--mentions", "--milestone", "--project", "--reactions", "--state",
    "--team-mentions",
}  # fmt: skip
_COPILOT_GH_SEARCH_THREAD_FLAGS = {
    "--archived", "--locked", "--no-assignee", "--no-label", "--no-milestone", "--no-project",
}  # fmt: skip
_COPILOT_GH_READ: dict[tuple[str, str], tuple[set[str], set[str]]] = {
    ("pr", "view"): (_COPILOT_GH_JSON | _COPILOT_GH_REPO, {"-c", "--comments"}),
    ("pr", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {
            "--app", "-a", "--assignee", "-A", "--author", "-B", "--base", "-H", "--head",
            "-l", "--label", "-S", "--search", "-s", "--state",
        },
        {"-d", "--draft"},
    ),
    ("pr", "diff"): (_COPILOT_GH_REPO | {"--color", "-e", "--exclude"}, {"--name-only", "--patch"}),
    ("pr", "checks"): (_COPILOT_GH_JSON | _COPILOT_GH_REPO, {"--required"}),
    ("issue", "view"): (_COPILOT_GH_JSON | _COPILOT_GH_REPO, {"-c", "--comments"}),
    ("issue", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {
            "--app", "-a", "--assignee", "-A", "--author", "-l", "--label", "--mention",
            "-m", "--milestone", "-S", "--search", "-s", "--state", "--type",
        },
        set(),
    ),
    ("repo", "view"): (_COPILOT_GH_JSON | {"-b", "--branch"}, set()),
    ("repo", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_LIMIT | {"-l", "--language", "--topic", "--visibility"},
        {"--archived", "--no-archived", "--fork", "--source"},
    ),
    ("run", "view"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | {"-a", "--attempt", "-j", "--job"},
        {"--exit-status", "--log", "--log-failed", "-v", "--verbose"},
    ),
    ("run", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {
            "-b", "--branch", "-c", "--commit", "--created", "-e", "--event", "-s", "--status",
            "-u", "--user", "-w", "--workflow",
        },
        {"-a", "--all"},
    ),
    ("workflow", "view"): (_COPILOT_GH_REPO | {"-r", "--ref"}, {"-y", "--yaml"}),
    ("workflow", "list"): (_COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT, {"-a", "--all"}),
    ("release", "view"): (_COPILOT_GH_JSON | _COPILOT_GH_REPO, set()),
    ("release", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {"-O", "--order"},
        {"--exclude-drafts", "--exclude-pre-releases"},
    ),
    ("label", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {"--order", "-S", "--search", "--sort"},
        set(),
    ),
    ("cache", "list"): (
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT | {
            "-k", "--key", "-O", "--order", "-r", "--ref", "-S", "--sort",
        },
        set(),
    ),
    ("search", "issues"): (_COPILOT_GH_SEARCH_THREADS, _COPILOT_GH_SEARCH_THREAD_FLAGS | {"--include-prs"}),
    ("search", "prs"): (
        _COPILOT_GH_SEARCH_THREADS | {
            "-B", "--base", "--checks", "-H", "--head", "--merged-at", "--review",
            "--review-requested", "--reviewed-by",
        },
        _COPILOT_GH_SEARCH_THREAD_FLAGS | {"--draft", "--merged"},
    ),
    ("search", "repos"): (
        _COPILOT_GH_SEARCH | {
            "--followers", "--forks", "--good-first-issues", "--help-wanted-issues", "--include-forks",
            "--license", "--number-topics", "--size", "--stars", "--topic",
        },
        {"--archived"},
    ),
    ("search", "code"): (
        _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {"--extension", "--filename", "--size"},
        set(),
    ),
    ("search", "commits"): (
        _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {
            "--author", "--author-date", "--author-email", "--author-name", "--committer",
            "--committer-date", "--committer-email", "--committer-name", "--hash", "--parent", "--tree",
        },
        {"--merge"},
    ),
    ("auth", "status"): (set(), {"-a", "--active"}),
}  # fmt: skip
_COPILOT_GH_API: tuple[set[str], set[str]] = (
    {"-q", "--jq", "--cache", "--header"},
    {"-i", "--include", "--paginate", "--slurp", "--silent"},
)
# A repository on github.com, with or without the host written out.
_COPILOT_GH_REPO_NAME = re.compile(r"((https://)?github\.com/)?[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_COPILOT_GH_ACCEPT = re.compile(r"accept:[ A-Za-z0-9/.+;=,-]*", re.IGNORECASE)
# jq's `env` reads the environment of the gh process.
_COPILOT_GH_JQ_ENV = re.compile(r"\benv\b", re.IGNORECASE)
# The git reads that skip the prompt, each with the only options it may carry.
# An option is compared by its exact name (the part before any `=`), so an
# abbreviation git would expand (`--ext` for `--ext-diff`) is not on the list and
# gets the prompt. No option here takes a value that names a program or a file.
_COPILOT_GIT_DIFF_OUTPUT = {
    "-p", "--patch", "-s", "--no-patch", "--stat", "--numstat", "--shortstat", "--summary",
    "--name-only", "--name-status", "--raw", "-z", "-U", "--unified", "-w", "--ignore-all-space",
    "-b", "--ignore-space-change", "--color", "--no-color", "--word-diff", "--color-moved",
    "-M", "--find-renames", "--diff-filter", "--relative", "--minimal",
    "--no-ext-diff", "--no-textconv", "--abbrev",
}  # fmt: skip
_COPILOT_GIT_REVISIONS = {
    "-n", "--max-count", "--skip", "--all", "--branches", "--tags", "--remotes",
    "--since", "--until", "--after", "--before", "--author", "--committer", "--grep", "-i",
    "--first-parent", "--merges", "--no-merges", "--reverse", "--left-right", "--cherry-pick",
    "--ancestry-path", "--no-walk",
}  # fmt: skip
_COPILOT_GIT_FORMAT = {
    "--oneline", "--format", "--pretty", "--graph", "--decorate", "--no-decorate",
    "--abbrev-commit", "--date", "--follow",
}  # fmt: skip
_COPILOT_GIT_READ: dict[str, frozenset[str]] = {
    "status": frozenset({
        "-s", "--short", "-b", "--branch", "--porcelain", "--long", "-z", "--untracked-files",
        "--ignored", "--show-stash", "--ahead-behind", "--no-ahead-behind",
    }),
    "diff": frozenset(_COPILOT_GIT_DIFF_OUTPUT | {"--cached", "--staged", "--merge-base", "--check"}),
    "log": frozenset(_COPILOT_GIT_DIFF_OUTPUT | _COPILOT_GIT_REVISIONS | _COPILOT_GIT_FORMAT),
    "show": frozenset(_COPILOT_GIT_DIFF_OUTPUT | _COPILOT_GIT_FORMAT | {"--quiet"}),
    "rev-parse": frozenset({
        "--abbrev-ref", "--short", "--verify", "-q", "--quiet", "--symbolic-full-name",
        "--show-toplevel", "--show-prefix", "--git-dir", "--git-common-dir", "--absolute-git-dir",
        "--is-inside-work-tree", "--is-shallow-repository",
    }),
    "ls-files": frozenset({
        "-c", "--cached", "-m", "--modified", "-o", "--others", "-d", "--deleted",
        "--exclude-standard", "-s", "--stage", "-z", "--full-name", "--directory", "--error-unmatch",
    }),
    "blame": frozenset({"-L", "-w", "-e", "--show-email", "-s", "--porcelain", "--line-porcelain", "-M", "--date"}),
    "describe": frozenset({
        "--tags", "--all", "--always", "--abbrev", "--long", "--exact-match", "--dirty",
        "--contains", "--match", "--exclude",
    }),
    "merge-base": frozenset({"--is-ancestor", "--all", "--fork-point", "--octopus", "--independent"}),
    "cat-file": frozenset({"-p", "-t", "-s", "-e"}),
    "rev-list": frozenset(_COPILOT_GIT_REVISIONS | {"--count", "--objects", "--abbrev-commit", "--oneline"}),
    "shortlog": frozenset(_COPILOT_GIT_REVISIONS | {"-s", "--summary", "--numbered", "-e", "--email", "-sn", "-sne", "--group"}),
}  # fmt: skip
# Short options whose value may be written onto the flag (`-n5`, `-U3`, `-L10,20`),
# accepted that way only where the subcommand allows the option itself, and only
# with the value's own shape: a count, or a line range.
_COPILOT_GIT_SHORT_VALUE = {"-n": r"[0-9]+", "-U": r"[0-9]+", "-L": r"[0-9]+(,[+-]?[0-9]+)?"}
# The listed options that take the next word as their value, whatever it is, when
# none is attached. `git shortlog` has two of the names as flags.
_COPILOT_GIT_NEXT_VALUE = {
    "-n", "--max-count", "--skip", "--since", "--until", "--after", "--before", "--author",
    "--committer", "--grep", "--date", "--diff-filter", "-L", "--match", "--exclude", "--group",
}  # fmt: skip
_COPILOT_GIT_SHORTLOG_FLAGS = {"-n", "--committer"}
# A `git diff` word that may name a path outside the working directory: absolute,
# expanded by the shell (`~`, zsh's `=name`), or with a `..` component. `git diff`
# prints such files; the other listed reads refuse them.
_COPILOT_GIT_OUTSIDE_PATH = re.compile(r"[/~=]|[A-Za-z]:/|(.*/)?\.\.(/|$)")
# Configuration keys that make a git read run a program: the fsmonitor hook, a
# pager, an external diff, a textconv or diff driver, a clean/smudge filter, and
# the signature check `log.showSignature` turns on with its gpg program. A driver's
# name may be empty (`[filter ""]`). Also those that lead to one: another hooks
# directory or a hook command, a partial clone, whose missing objects a read
# fetches with the remote's own commands, and the submodule summaries, which
# start a git in each submodule.
_COPILOT_GIT_PROGRAM_KEY = re.compile(
    r"core\.fsmonitor|core\.pager|pager\..+|diff\.external|diff\..*\.(textconv|command)"
    r"|filter\..*\.(clean|smudge|process)|gpg\.program|gpg\..*\.program|log\.showsignature"
    r"|core\.hookspath|hook\..*|extensions\.partialclone|remote\..*\.(promisor|partialclonefilter)"
    r"|diff\.submodule|status\.submodulesummary",
    re.IGNORECASE,
)
# The scopes the repository, the worktree or the command line set: what an agent
# can plant. The user's own global and system files are not counted, so a
# personal `core.pager` does not turn every read into a prompt.
_COPILOT_GIT_PLANTABLE_SCOPES = {"local", "worktree", "command"}
_COPILOT_GIT_CONFIG_TIMEOUT = 2.0
# The reads that compare the working tree and so look into each submodule, where
# git follows that repository's own config and hooks.
_COPILOT_GIT_ENTERS_SUBMODULES = {"status", "diff", "describe", "ls-files"}
# The launch of the read-only dispatcher the allowlist accepts, word for word,
# before ``--caller <name>``: the protected-cache launcher, the only form the
# sandbox exclusion names.
_COPILOT_VETTED_READ_PREFIXES = (["~/.claude/magpie/vetted-ops/launcher/vetted-op", "vetted-op-read"],)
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


def copilot_read_only(command: str, cwd: str | None = None) -> bool:
    """True when *command* is one simple, side-effect-free read.

    Deliberately narrow: the answer ``allow`` skips Copilot's own prompt, so
    anything uncertain returns False and keeps the default behaviour. A ``git``
    read also needs *cwd*, the directory it runs in, whose repository must name
    no program git would run.
    """
    if _COPILOT_SHELL_META.search(command):
        return False
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if len(argv) < 2:
        return False
    if argv[0] == "gh":
        return _copilot_gh_read(argv[1:])
    if argv[0] == "git":
        return _copilot_git_read(argv[1], argv[2:]) and _copilot_git_runs_nothing(argv[1], cwd)
    return _copilot_vetted_read(command, argv)


def _copilot_gh_read(args: list[str]) -> bool:
    """True when ``gh <args>`` is a listed read with only the options listed for it.

    The subcommand is the leading words, never searched for further on.
    ``gh api`` takes one REST path on the default host and no request option.
    """
    if args[0] == "api":
        paths = _copilot_gh_arguments(args[1:], *_COPILOT_GH_API)
        return (
            paths is not None
            and len(paths) == 1
            and not paths[0].startswith("//")
            and "://" not in paths[0]
            and paths[0].strip("/") != "graphql"
        )
    key = (args[0], args[1]) if len(args) > 1 else ("", "")
    if key not in _COPILOT_GH_READ:
        return False
    names = _copilot_gh_arguments(args[2:], *_COPILOT_GH_READ[key])
    if names is None:
        return False
    if key == ("repo", "view"):
        return all(re.fullmatch(r"[A-Za-z0-9_.-]+", n) or _COPILOT_GH_REPO_NAME.fullmatch(n) for n in names)
    return all("://" not in n or n.startswith("https://github.com/") for n in names)


def _copilot_gh_arguments(args: list[str], values: set[str], flags: set[str]) -> list[str] | None:
    """The positional words of *args*, or None when an option or its value is not accepted.

    *values* are the options that take a value (``--opt value`` or ``--opt=value``)
    and *flags* the ones that do not. A value never starts with ``-``.
    """
    names: list[str] = []
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--":
            return names + rest
        if not arg.startswith("-"):
            names.append(arg)
            continue
        if arg in flags or ("-L" in values and re.fullmatch(r"-L[0-9]+", arg)):
            continue
        option, attached, value = arg.partition("=")
        if option not in values or (attached and not option.startswith("--")):
            return None
        if not attached:
            if not rest:
                return None
            value = rest.pop(0)
        if value.startswith("-") or not _copilot_gh_value(option, value):
            return None
    return names


def _copilot_gh_value(option: str, value: str) -> bool:
    """True when *value* has the shape *option* may carry without a prompt."""
    if option in _COPILOT_GH_REPO:
        return bool(_COPILOT_GH_REPO_NAME.fullmatch(value))
    if option in {"-q", "--jq"}:
        return not _COPILOT_GH_JQ_ENV.search(value)
    if option == "--header":
        return bool(_COPILOT_GH_ACCEPT.fullmatch(value))
    return True


def _copilot_git_runs_nothing(subcommand: str, cwd: str | None) -> bool:
    """True when ``git <subcommand>`` in *cwd* finds no program of the repository's to run.

    That is no such key in the config git reads there, no ``post-index-change``
    hook, which git runs when a read writes the refreshed index, and for a read
    that looks into submodules none in the index. The calls made here follow
    ``include.path`` and ``includeIf`` and run nothing themselves. A missing or
    relative *cwd*, one outside a repository, a failure or a timeout returns False.
    """
    if cwd is None or not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return False
    git = find_program("git", cwd)
    if git is None:
        return False

    def ask(*args: str) -> bytes | None:
        try:
            done = subprocess.run(
                [git, "-C", cwd, *args],
                capture_output=True,
                timeout=_COPILOT_GIT_CONFIG_TIMEOUT,
                check=False,
            )
        except OSError, subprocess.SubprocessError:
            return None
        return done.stdout if done.returncode == 0 else None

    config = ask("config", "-z", "--show-scope", "--get-regexp", ".")
    if config is None:
        return False
    fields = config.split(b"\0")
    if b"local" not in fields[0::2]:  # not in a repository
        return False
    for scope, entry in zip(fields[0::2], fields[1::2], strict=False):
        key = entry.split(b"\n", 1)[0].decode("utf-8", "replace")
        if scope.decode(
            "ascii", "replace"
        ) in _COPILOT_GIT_PLANTABLE_SCOPES and _COPILOT_GIT_PROGRAM_KEY.fullmatch(key):
            return False
    hook = ask("rev-parse", "--git-path", "hooks/post-index-change")
    if hook is None or os.path.lexists(os.path.join(cwd, os.fsdecode(hook.removesuffix(b"\n")))):
        return False
    if subcommand in _COPILOT_GIT_ENTERS_SUBMODULES:
        entries = ask("ls-files", "-s", "-z", "--", ":(top)")
        return entries is not None and not any(e.startswith(b"160000 ") for e in entries.split(b"\0"))
    return True


def _copilot_git_read(subcommand: str, args: list[str]) -> bool:
    """True when every option of ``git <subcommand>`` is on that subcommand's list.

    A value in the word after its option never starts with ``-``, so a ``--``
    that ends the check also ends the options for git. ``git diff`` names no path
    outside the working directory, before or after the ``--``.
    """
    allowed = _COPILOT_GIT_READ.get(subcommand)
    if allowed is None:
        return False
    if subcommand == "diff" and any(_COPILOT_GIT_OUTSIDE_PATH.match(arg) for arg in args):
        return False
    next_value = _COPILOT_GIT_NEXT_VALUE - (
        _COPILOT_GIT_SHORTLOG_FLAGS if subcommand == "shortlog" else set()
    )
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--":
            return True
        if not arg.startswith("-"):
            continue
        if arg in allowed and arg in next_value:
            if not rest or rest.pop(0).startswith("-"):
                return False
            continue
        if re.fullmatch(r"-[0-9]+", arg):
            if "-n" not in allowed:
                return False
            continue
        if arg.startswith("--") and arg.split("=", 1)[0] in allowed:
            continue
        if arg in allowed:
            continue
        if any(
            short in allowed and re.fullmatch(re.escape(short) + value, arg)
            for short, value in _COPILOT_GIT_SHORT_VALUE.items()
        ):
            continue
        return False
    return True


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


def _copilot_emit(decision: str, reason: str) -> bool:
    reason = writable(reason)
    text = json.dumps(
        {
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            },
        },
    )
    return emit("stdout", text + "\n")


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
    # Copilot runs the command when its hook times out, after the 10 seconds
    # `timeoutSec` gives it
    verdict = evaluate(command, cwd, can_ask=False, deadline=8)
    reason = verdict.reason if verdict else None
    if reason:
        return ALLOW_EXIT if _copilot_emit("deny", reason) else DENY_EXIT
    if copilot_read_only(command, cwd):
        _copilot_emit("allow", "magpie: read-only command")
    return ALLOW_EXIT
