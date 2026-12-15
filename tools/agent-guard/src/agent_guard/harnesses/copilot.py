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
import sys

from .. import ALLOW_EXIT, evaluate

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
