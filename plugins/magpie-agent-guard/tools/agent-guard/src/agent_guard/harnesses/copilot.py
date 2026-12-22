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

from .. import ALLOW_EXIT, evaluate

# Read-only commands the Copilot adapter answers ``allow`` for, so they never
# prompt (PRINCIPLES.md §1, "Avoiding prompt fatigue"). Matching is on parsed
# argv of a single simple command only: any shell metacharacter, redirection,
# substitution, chaining or glob character (`*`, `?`, `[`) falls back to
# Copilot's normal prompt, so every word runs exactly as it was matched.
_COPILOT_SHELL_META = re.compile(r"[;&|<>`$()\n\r\\{}*?\[]")
# The gh reads that skip the prompt, each with the only options it may carry: the
# flags that take no value, and the options that take one. An option is compared
# by its exact name, so an abbreviation, a cluster (`-cw`) or a value written onto
# a short option (`-L5`) gets the prompt. `--web`, which opens a browser, is on no
# list, and neither is `gh auth status`, which the Codex and Antigravity rules
# prompt for as well.
_COPILOT_GH_JSON = frozenset({"--json", "--jq", "-q", "--template", "-t"})
_COPILOT_GH_REPO = frozenset({"--repo", "-R"})
_COPILOT_GH_LIMIT = frozenset({"--limit", "-L"})
_COPILOT_GH_LIST = _COPILOT_GH_JSON | _COPILOT_GH_REPO | _COPILOT_GH_LIMIT
_COPILOT_GH_LIST_FILTERS = _COPILOT_GH_LIST | {
    "--app", "--assignee", "-a", "--author", "-A", "--label", "-l", "--search", "-S", "--state", "-s",
}  # fmt: skip
_COPILOT_GH_SEARCH = _COPILOT_GH_JSON | _COPILOT_GH_LIMIT | {"--match", "--order", "--owner", "--sort"}
_COPILOT_GH_SEARCH_THREADS = _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {
    "--app", "--assignee", "--author", "--closed", "--commenter", "--comments", "--created",
    "--interactions", "--involves", "--label", "--language", "--mentions", "--milestone",
    "--project", "--reactions", "--state", "--team-mentions", "--updated", "--visibility",
}  # fmt: skip
_COPILOT_GH_SEARCH_THREAD_FLAGS = frozenset({
    "--archived", "--locked", "--no-assignee", "--no-label", "--no-milestone", "--no-project",
})  # fmt: skip
_COPILOT_GH_NO_FLAGS: frozenset[str] = frozenset()
_COPILOT_GH_READ: dict[tuple[str, ...], tuple[frozenset[str], frozenset[str]]] = {
    # subcommand words: (flags without a value, options with a value)
    ("pr", "view"): (frozenset({"--comments", "-c"}), _COPILOT_GH_JSON | _COPILOT_GH_REPO),
    ("pr", "list"): (
        frozenset({"--draft", "-d"}),
        _COPILOT_GH_LIST_FILTERS | {"--base", "-B", "--head", "-H"},
    ),
    ("pr", "diff"): (
        frozenset({"--name-only", "--patch"}),
        _COPILOT_GH_REPO | {"--color", "--exclude", "-e"},
    ),
    ("pr", "checks"): (
        frozenset({"--required", "--watch", "--fail-fast"}),
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | {"--interval", "-i"},
    ),
    ("issue", "view"): (frozenset({"--comments", "-c"}), _COPILOT_GH_JSON | _COPILOT_GH_REPO),
    ("issue", "list"): (
        _COPILOT_GH_NO_FLAGS,
        _COPILOT_GH_LIST_FILTERS | {"--mention", "--milestone", "-m", "--type"},
    ),
    ("repo", "view"): (_COPILOT_GH_NO_FLAGS, _COPILOT_GH_JSON | {"--branch", "-b"}),
    ("repo", "list"): (
        frozenset({"--archived", "--no-archived", "--fork", "--source"}),
        _COPILOT_GH_JSON | _COPILOT_GH_LIMIT | {"--language", "-l", "--topic", "--visibility"},
    ),
    ("run", "view"): (
        frozenset({"--exit-status", "--log", "--log-failed", "--verbose", "-v"}),
        _COPILOT_GH_JSON | _COPILOT_GH_REPO | {"--attempt", "-a", "--job", "-j"},
    ),
    ("run", "list"): (
        frozenset({"--all", "-a"}),
        _COPILOT_GH_LIST | {
            "--branch", "-b", "--commit", "-c", "--created", "--event", "-e", "--status", "-s",
            "--user", "-u", "--workflow", "-w",
        },
    ),
    ("workflow", "view"): (frozenset({"--yaml", "-y"}), _COPILOT_GH_REPO | {"--ref", "-r"}),
    ("workflow", "list"): (frozenset({"--all", "-a"}), _COPILOT_GH_LIST),
    ("release", "view"): (_COPILOT_GH_NO_FLAGS, _COPILOT_GH_JSON | _COPILOT_GH_REPO),
    ("release", "list"): (
        frozenset({"--exclude-drafts", "--exclude-pre-releases"}),
        _COPILOT_GH_LIST | {"--order", "-O"},
    ),
    ("label", "list"): (_COPILOT_GH_NO_FLAGS, _COPILOT_GH_LIST | {"--order", "--search", "-S", "--sort"}),
    ("cache", "list"): (
        _COPILOT_GH_NO_FLAGS,
        _COPILOT_GH_LIST | {"--key", "-k", "--order", "-O", "--ref", "-r", "--sort", "-S"},
    ),
    ("search", "issues"): (
        _COPILOT_GH_SEARCH_THREAD_FLAGS | {"--include-prs"},
        _COPILOT_GH_SEARCH_THREADS | {"--search-type"},
    ),
    ("search", "prs"): (
        _COPILOT_GH_SEARCH_THREAD_FLAGS | {"--draft", "--merged"},
        _COPILOT_GH_SEARCH_THREADS | {
            "--base", "-B", "--checks", "--head", "-H", "--merged-at", "--review",
            "--review-requested", "--reviewed-by",
        },
    ),
    ("search", "code"): (
        _COPILOT_GH_NO_FLAGS,
        _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {"--extension", "--filename", "--language", "--size"},
    ),
    ("search", "repos"): (
        frozenset({"--archived"}),
        _COPILOT_GH_SEARCH | {
            "--created", "--followers", "--forks", "--good-first-issues", "--help-wanted-issues",
            "--include-forks", "--language", "--license", "--number-topics", "--size", "--stars",
            "--topic", "--updated", "--visibility",
        },
    ),
    ("search", "commits"): (
        frozenset({"--merge"}),
        _COPILOT_GH_SEARCH | _COPILOT_GH_REPO | {
            "--author", "--author-date", "--author-email", "--author-name", "--committer",
            "--committer-date", "--committer-email", "--committer-name", "--hash", "--parent",
            "--tree", "--visibility",
        },
    ),
    ("api",): (
        frozenset({"--paginate", "--slurp"}),
        frozenset({"--jq", "-q", "--template", "-t", "--method", "-X", "--cache"}),
    ),
}  # fmt: skip
# A repository on github.com: `OWNER/REPO`, with or without the host or the URL.
_COPILOT_GH_REPO_NAME = re.compile(r"(?:(?:https://)?github\.com/)?[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_COPILOT_GH_BARE_NAME = re.compile(r"[A-Za-z0-9_.-]+")
_COPILOT_GH_URL_PREFIX = "https://github.com/"
# jq's `env`, which reads the environment gh runs in rather than the response.
_COPILOT_GH_JQ_ENV = re.compile(r"(?<![A-Za-z_])env(?![A-Za-z0-9_])")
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
# Configuration keys that make a git read run a program: the fsmonitor hook, a
# pager, an external diff, a textconv or diff driver, a clean/smudge filter, and
# the signature check `log.showSignature` turns on with its gpg program.
_COPILOT_GIT_PROGRAM_KEY = re.compile(
    r"core\.fsmonitor|core\.pager|pager\..+|diff\.external|diff\..+\.(textconv|command)"
    r"|filter\..+\.(clean|smudge|process)|gpg\.program|gpg\..+\.program|log\.showsignature",
    re.IGNORECASE,
)
# The scopes the repository, the worktree or the command line set: what an agent
# can plant. The user's own global and system files are not counted, so a
# personal `core.pager` does not turn every read into a prompt.
_COPILOT_GIT_PLANTABLE_SCOPES = {"local", "worktree", "command"}
_COPILOT_GIT_CONFIG_TIMEOUT = 2.0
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
    read also needs *cwd*, the directory it runs in, whose repository config
    must name no program git would run.
    """
    if _COPILOT_SHELL_META.search(command):
        return False
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if len(argv) < 2:
        return False
    # Only the bare command name: a path may name any other program.
    if argv[0] == "gh":
        return _copilot_gh_read(argv[1:])
    if argv[0] == "git":
        return _copilot_git_read(argv[1], argv[2:]) and _copilot_git_config_runs_nothing(cwd)
    return _copilot_vetted_read(command, argv)


def _copilot_gh_read(args: list[str]) -> bool:
    """True when *args* is a listed ``gh`` read: its subcommand words first, then
    only options on that subcommand's list, and no host other than github.com."""
    words = tuple(args[:1] if args[:1] == ["api"] else args[:2])
    if words not in _COPILOT_GH_READ:
        return False
    flags, valued = _COPILOT_GH_READ[words]
    positionals: list[str] = []
    rest = args[len(words) :]
    while rest:
        arg, rest = rest[0], rest[1:]
        if arg == "--":
            positionals += rest
            break
        if not arg.startswith("-"):
            positionals.append(arg)
            continue
        name, equals, value = arg.partition("=")
        if equals and not name.startswith("--"):
            return False
        if name in flags:
            if equals and value not in {"true", "false"}:
                return False
            continue
        if name not in valued:
            return False
        if not equals:
            # A value that looks like an option must be written `--name=value`.
            if not rest or rest[0].startswith("-"):
                return False
            value, rest = rest[0], rest[1:]
        if not _copilot_gh_value_ok(name, value):
            return False
    return _copilot_gh_positionals_ok(words, positionals)


def _copilot_gh_value_ok(name: str, value: str) -> bool:
    """True when *value* keeps the option *name* a plain read of github.com."""
    if name in _COPILOT_GH_REPO:
        return bool(_COPILOT_GH_REPO_NAME.fullmatch(value))
    if name in {"--method", "-X"}:
        return value == "GET"
    if name in {"--jq", "-q"}:
        return not _COPILOT_GH_JQ_ENV.search(value)
    return True


def _copilot_gh_positionals_ok(words: tuple[str, ...], positionals: list[str]) -> bool:
    """True when the arguments of ``gh <words>`` name no host other than github.com."""
    if words == ("api",):
        # One REST path: not a URL, and not the GraphQL endpoint.
        return (
            len(positionals) == 1
            and "//" not in positionals[0]
            and positionals[0].strip("/").lower() != "graphql"
        )
    if words == ("repo", "view"):
        return all(
            _COPILOT_GH_REPO_NAME.fullmatch(name) or _COPILOT_GH_BARE_NAME.fullmatch(name)
            for name in positionals
        )
    return all("//" not in arg or arg.startswith(_COPILOT_GH_URL_PREFIX) for arg in positionals)


def _copilot_git_config_runs_nothing(cwd: str | None) -> bool:
    """True when the repository config git reads in *cwd* sets no key that runs a program.

    ``git config`` follows ``include.path`` and ``includeIf`` and runs nothing
    itself. A missing or relative *cwd*, a failure or a timeout returns False.
    """
    if cwd is None or not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return False
    try:
        done = subprocess.run(
            ["git", "-C", cwd, "config", "-z", "--show-scope", "--get-regexp", "."],
            capture_output=True,
            timeout=_COPILOT_GIT_CONFIG_TIMEOUT,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return False
    if done.returncode not in (0, 1):  # 1: no key matched at all
        return False
    fields = done.stdout.split(b"\0")
    for scope, entry in zip(fields[0::2], fields[1::2], strict=False):
        key = entry.split(b"\n", 1)[0].decode("utf-8", "replace")
        if scope.decode(
            "ascii", "replace"
        ) in _COPILOT_GIT_PLANTABLE_SCOPES and _COPILOT_GIT_PROGRAM_KEY.fullmatch(key):
            return False
    return True


def _copilot_git_read(subcommand: str, args: list[str]) -> bool:
    """True when every option of ``git <subcommand>`` is on that subcommand's list."""
    allowed = _COPILOT_GIT_READ.get(subcommand)
    if allowed is None:
        return False
    for arg in args:
        if arg == "--":
            return True
        if not arg.startswith("-"):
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
    elif copilot_read_only(command, cwd):
        _copilot_emit("allow", "magpie: read-only command")
    return ALLOW_EXIT
