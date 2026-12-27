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

"""Security invariants for Apache Magpie's project-scoped Codex profile."""

import os
import re
import shlex
import stat
from pathlib import Path
from typing import Any, NamedTuple

# Pattern lists nest exactly one level: ["gh", "auth", ["token", "refresh"]].
_PATTERN_RE = re.compile(r"pattern\s*=\s*(\[(?:[^\[\]]|\[[^\]]*\])*\])")
_DECISION_RE = re.compile(r'decision\s*=\s*"(allow|prompt|forbidden)"')
_ELEMENT_RE = re.compile(r'\[[^\]]*\]|"[^"]*"')
_TOKEN_RE = re.compile(r'"([^"]*)"')

# Verbs that mutate remote or local state when they terminate a pattern.
# Only the final element is checked: "run" is the noun in read-only
# patterns such as gh run view, but a mutation when final (gh workflow run).
_MUTATION_VERBS = frozenset(
    {
        "create",
        "edit",
        "close",
        "reopen",
        "merge",
        "ready",
        "review",
        "comment",
        "delete",
        "develop",
        "lock",
        "pin",
        "transfer",
        "push",
        "upload",
        "download",
        "enable",
        "disable",
        "run",
        "refresh",
    }
)


class _Rule(NamedTuple):
    elements: tuple[tuple[str, ...], ...]
    decision: str

    def has(self, *words: str) -> bool:
        tokens = {token for element in self.elements for token in element}
        return all(word in tokens for word in words)

    def matches(self, *words: str) -> bool:
        """True when this prefix rule matches a command line starting with ``words``."""
        return len(self.elements) <= len(words) and all(
            word in element for word, element in zip(words, self.elements, strict=False)
        )


def _runs_unprompted(rules: list[_Rule], *words: str) -> bool:
    """Whether an allow rule runs some command starting with ``words`` unprompted.

    A prefix rule matches any further arguments, and Codex applies the
    strictest decision among the matching rules, so an allow rule is held
    back only by a prompt or forbidden rule that matches every command
    starting with ``words``.
    """
    if not any(
        rule.decision == "allow"
        and all(word in element for word, element in zip(words, rule.elements, strict=False))
        for rule in rules
    ):
        return False
    return not any(rule.decision != "allow" and rule.matches(*words) for rule in rules)


def _starts_the_guard(command: str) -> bool:
    """True for a hook command that starts agent-guard.

    The launcher form is ``magpie-python -m agent_guard``; the older form runs
    the engine file by path, and installed configurations keep it until they
    are updated.
    """
    return "agent_guard/__init__.py" in command or re.search(r"\s-m\s+agent_guard\b", command) is not None


def _parse_rules(rules_text: str) -> list[_Rule]:
    """Parse prefix_rule declarations into pattern elements plus decision.

    Comment lines are dropped first: a commented-out rule must not satisfy
    an invariant. Splitting happens on declaration starts instead of the
    closing paren: a ')' inside a justification string must not truncate a
    block. Invariants then match the extracted pattern tokens only, so a
    justification string that mentions "push" or "download" can neither
    satisfy nor trip a check.
    """
    code = "\n".join(line for line in rules_text.splitlines() if not line.lstrip().startswith("#"))
    rules: list[_Rule] = []
    for block in code.split("prefix_rule(")[1:]:
        pattern_match = _PATTERN_RE.search(block)
        decision_match = _DECISION_RE.search(block)
        if not pattern_match or not decision_match:
            continue
        inner = pattern_match.group(1)[1:-1]
        elements = tuple(tuple(_TOKEN_RE.findall(chunk.group(0))) for chunk in _ELEMENT_RE.finditer(inner))
        rules.append(_Rule(elements=elements, decision=decision_match.group(1)))
    return rules


#: Where a project's Codex hook loads the engine: the user-staged copy, for the
#: snapshot's version on a snapshot install (plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json)
#: and for the current version in the framework checkout (.codex/config.toml).
# The user-scope file naming the one staged version the hook may load.
STAGED_ENGINE_CURRENT = '"$HOME/.local/share/apache-magpie/codex/agent-guard/current"'
STAGED_ENGINE_SOURCE = '"$HOME/.local/share/apache-magpie/codex/agent-guard/$version/tools/agent-guard/src"'
#: Where the snapshot registration reads the version the staged copy must have.
_SNAPSHOT_VERSION_FILE = '"$root/.apache-magpie/pyproject.toml"'
_SNAPSHOT_VERSION = re.compile(r'^version = "([0-9][0-9A-Za-z.+-]*)"$', re.MULTILINE)


def _loads_the_staged_engine(command: str) -> bool:
    """True for a hook command that loads the staged copy the ``current`` file names."""
    return f"src={STAGED_ENGINE_SOURCE}" in command and STAGED_ENGINE_CURRENT in command


def _snapshot_engine_errors(commands: list[str], repo_root: Path) -> list[str]:
    """A snapshot install loads the guard from the user-staged copy of its own
    version, never from the project: the registered command must be the
    template's, and that copy must be staged on this machine."""
    template = "plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json"
    if any(".apache-magpie/tools/agent-guard" in command for command in commands) or not any(
        _loads_the_staged_engine(command) and _SNAPSHOT_VERSION_FILE in command for command in commands
    ):
        return [
            (
                "config.toml: a snapshot install must load agent-guard from the user-staged copy; "
                f'register the "codex" command from {template}'
            )
        ]
    try:
        text = (repo_root / ".apache-magpie" / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        text = ""
    match = _SNAPSHOT_VERSION.search(text)
    if match is None:
        return ["config.toml: cannot read the snapshot version from .apache-magpie/pyproject.toml"]
    version = match.group(1)
    staged = Path.home() / ".local/share/apache-magpie/codex/agent-guard" / version
    engine = staged / "tools/agent-guard/src/agent_guard/__init__.py"
    if not engine.is_file() or not os.access(engine, os.R_OK):
        return [
            (
                f"config.toml: no readable staged agent-guard engine for snapshot version {version} at {staged}; "
                "stage it as docs/setup/staged-guard-engine.md describes"
            )
        ]
    try:
        current = (staged.parent / "current").read_text(encoding="utf-8").splitlines()[0].strip()
    except OSError, IndexError:
        current = ""
    if current != version:
        return [
            (
                f"config.toml: the current staged agent-guard engine is {current or 'none'}, "
                f"not the snapshot version {version}; stage {version} as docs/setup/staged-guard-engine.md describes"
            )
        ]
    return _staged_tree_errors(staged)


def _staged_tree_errors(staged: Path) -> list[str]:
    """Every file and directory of a staged copy must be the user's own and
    writable by nobody else."""
    errors: list[str] = []
    getuid = getattr(os, "getuid", None)  # absent on Windows
    uid = getuid() if getuid is not None else None
    for path in [staged, *sorted(staged.rglob("*"))]:
        try:
            st = path.lstat()
        except OSError:
            continue
        if uid is not None and st.st_uid != uid:
            errors.append(f"config.toml: staged agent-guard file {path} is not owned by the current user")
        elif not stat.S_ISLNK(st.st_mode) and st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            errors.append(f"config.toml: staged agent-guard file {path} is group- or world-writable")
        if len(errors) >= 5:
            errors.append(
                "config.toml: more staged agent-guard files have the same problem; restage the copy"
            )
            break
    return errors


def _checkout_engine_errors(commands: list[str], repo_root: Path) -> list[str]:
    """Without a snapshot, the registered command must load the user-staged copy, as
    the framework checkout's does, or name an existing engine outside the project by
    absolute path. Whether a copy is staged is not checked: that differs per machine,
    and the hook itself blocks without one."""
    in_project = any(
        root + "tools/agent-guard/src" in command
        for root in ("$root/", "$(git rev-parse --show-toplevel)/", "PYTHONPATH=")
        for command in commands
    )
    candidates: list[Path] = []
    for command in commands:
        try:
            words = shlex.split(command)
        except ValueError:
            continue
        candidates.extend(
            Path(word)
            for word in words
            if Path(word).is_absolute() and word.endswith("/agent_guard/__init__.py")
        )
        candidates.extend(
            Path(word.removeprefix("PYTHONPATH=")) / "agent_guard" / "__init__.py"
            for word in words
            if word.startswith("PYTHONPATH=/")
        )
    if in_project or any(path.resolve().is_relative_to(repo_root.resolve()) for path in candidates):
        return [
            (
                "config.toml: the hook must not load agent-guard from the project tree; load the user-staged copy, "
                "as docs/setup/staged-guard-engine.md describes"
            )
        ]
    if any(_loads_the_staged_engine(command) for command in commands):
        return []
    if not candidates:
        return [
            (
                "config.toml: unrecognized agent-guard engine path; "
                "load the user-staged copy, or use an absolute engine path and verify manually"
            )
        ]
    if not any(path.is_file() for path in candidates):
        return ["config.toml: registered agent-guard engine is missing; load the user-staged copy instead"]
    return []


def check_codex_invariants(
    config: dict[str, Any], rules_text: str, *, guard_from_plugin: bool = False, repo_root: Path | None = None
) -> list[str]:
    """Return invariant violations; empty means the Codex profile is safe."""
    errors: list[str] = []

    if config.get("sandbox_mode") != "workspace-write":
        errors.append('config.toml: sandbox_mode must be "workspace-write"')
    if config.get("approval_policy") != "on-request":
        errors.append('config.toml: approval_policy must be "on-request"')

    workspace = config.get("sandbox_workspace_write")
    if not isinstance(workspace, dict) or workspace.get("network_access") is not False:
        errors.append(
            "config.toml: sandbox_workspace_write.network_access must be false "
            "so network bridges cross the native approval boundary"
        )

    features = config.get("features", {})
    if isinstance(features, dict):
        hook_features = (
            ("hooks", "codex_hooks", "plugin_hooks") if guard_from_plugin else ("hooks", "codex_hooks")
        )
        for feature in hook_features:
            if features.get(feature) is False:
                errors.append(f"config.toml: features.{feature} must not disable the native guard")
    hooks = config.get("hooks", {})
    groups = hooks.get("PreToolUse", []) if isinstance(hooks, dict) else []
    if not isinstance(groups, list):
        groups = []
    guarded = any(
        isinstance(group, dict)
        and group.get("matcher") in ("Bash", "^Bash$", "*", "")
        and isinstance(group.get("hooks"), list)
        and any(
            isinstance(handler, dict)
            and handler.get("type") == "command"
            and isinstance(handler.get("command"), str)
            and _starts_the_guard(handler["command"])
            and "--codex" in handler["command"]
            and not handler.get("async", False)
            for handler in group.get("hooks", [])
        )
        for group in groups
    )
    if guarded and guard_from_plugin:
        errors.append(
            "config.toml: remove the duplicate project agent-guard hook when using --guard-from-plugin"
        )
    if not guarded and not guard_from_plugin:
        errors.append("config.toml: register a synchronous Bash PreToolUse agent-guard --codex hook")
    if guarded and not guard_from_plugin and repo_root is not None:
        # Recognize the reviewed forms without executing hook text.
        commands = [
            handler["command"]
            for group in groups
            if isinstance(group, dict)
            and group.get("matcher") in ("Bash", "^Bash$", "*", "")
            and isinstance(group.get("hooks"), list)
            for handler in group["hooks"]
            if isinstance(handler, dict)
            and handler.get("type") == "command"
            and isinstance(handler.get("command"), str)
            and "--codex" in handler["command"]
            and not handler.get("async", False)
        ]
        if (repo_root / ".apache-magpie").exists():
            errors.extend(_snapshot_engine_errors(commands, repo_root))
        else:
            errors.extend(_checkout_engine_errors(commands, repo_root))

    rules = _parse_rules(rules_text)
    if not rules:
        errors.append("rules/magpie.rules: no parseable prefix_rule declarations found")
        return errors

    prompt_rules = [rule for rule in rules if rule.decision == "prompt"]
    allow_rules = [rule for rule in rules if rule.decision == "allow"]
    forbidden_rules = [rule for rule in rules if rule.decision == "forbidden"]

    if not any(rule.has("gh", "pr") for rule in prompt_rules):
        errors.append("rules/magpie.rules: GitHub pull-request mutations must prompt")
    if not any(rule.has("gh", "issue") for rule in prompt_rules):
        errors.append("rules/magpie.rules: GitHub issue mutations must prompt")
    if not any(rule.has("git", "push") for rule in prompt_rules):
        errors.append("rules/magpie.rules: git push must prompt")
    if _runs_unprompted(rules, "git", "fetch"):
        errors.append(
            "rules/magpie.rules: git fetch must not be allowed; a prefix rule also matches "
            "--upload-pack, which runs a command, and local-path remotes"
        )
    for cli in ("aws", "gcloud", "az", "gsutil", "bq", "aws-vault"):
        if not any(rule.matches(cli) for rule in forbidden_rules):
            errors.append(f"rules/magpie.rules: direct {cli} commands must be forbidden")
    if not any(rule.has("gh", "auth", "token") for rule in forbidden_rules):
        errors.append("rules/magpie.rules: gh auth token must be forbidden")
    if not any(rule.has("gh", "auth", "refresh") for rule in forbidden_rules):
        errors.append("rules/magpie.rules: gh auth refresh must be forbidden")
    if _runs_unprompted(rules, "gh", "auth", "status"):
        errors.append(
            "rules/magpie.rules: gh auth status must not be allowed; "
            "a prefix rule also matches --show-token, which prints the credential"
        )
    if not any(rule.has("gh", "api") for rule in prompt_rules + forbidden_rules):
        errors.append("rules/magpie.rules: the gh api passthrough must prompt or be forbidden")
    if _runs_unprompted(rules, "gh"):
        errors.append(
            "rules/magpie.rules: direct gh commands must not be allowed; "
            "a prefix rule also matches a repository on another host"
        )
    if any(rule.has("gh", "release", "download") for rule in allow_rules):
        errors.append(
            "rules/magpie.rules: gh release download must not be allowed without "
            "confirmation because it writes local files"
        )

    for rule in allow_rules:
        final_element = rule.elements[-1] if rule.elements else ()
        verbs = sorted(set(final_element) & _MUTATION_VERBS)
        if verbs:
            errors.append(
                f"rules/magpie.rules: allow rule must not end in mutation verb(s): {', '.join(verbs)}"
            )

    return errors
