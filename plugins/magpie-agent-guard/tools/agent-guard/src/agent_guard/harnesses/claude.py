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
"""Claude Code ``PreToolUse`` adapter (no argument): Claude Code's answer to
whether it runs a command inside its sandbox, which the engine's vetted-git
check needs. The hook schema it shares with Codex is in ``pretooluse``."""

import json
import os
import sys
from pathlib import Path

from .. import (
    ALLOW_EXIT,
    Sandbox,
    Segment,
    evaluate,
    find_repo_root,
    set_project_dir,
    split_segments,
)
from .pretooluse import bash_event, emit_decision

#: Where Claude Code reads managed settings, highest precedence first.
CLAUDE_MANAGED_DIRS = (Path("/Library/Application Support/ClaudeCode"), Path("/etc/claude-code"))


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
        if seg.redirected or seg.wrapped or seg.env:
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


#: What Claude Code's sandbox keeps read-only under the secure setup.
CLAUDE_READ_ONLY = (
    "the harness files (`.claude/` settings, hooks and skills, the other harnesses' skill "
    "directories, `.mcp.json`, plugin manifests, the vetted-ops policy and its `harness_paths`)"
)


def claude_sandbox(
    tool_input: dict[str, object],
    cwd: str | None,
    *,
    home: str | None = None,
    project_dir: str | None = None,
    managed_dirs: tuple[Path, ...] | None = None,
) -> Sandbox:
    """The :class:`Sandbox` :func:`evaluate` takes, read from Claude Code's settings for this call."""

    def runs_inside(command: str) -> bool:
        root_home = Path(home or os.path.expanduser("~"))
        base = Path(cwd) if cwd else Path.cwd()
        session = Path(project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or find_repo_root(base) or base)
        return claude_sandboxed(command, tool_input, session, root_home, managed_dirs)

    return Sandbox(runs_inside, CLAUDE_READ_ONLY)


def claude_event(event: object) -> int:
    """Handle one parsed Claude Code ``PreToolUse`` event."""
    parsed = bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, tool_input = parsed
    set_project_dir(os.environ.get("CLAUDE_PROJECT_DIR"))
    transcript = event.get("transcript_path") if isinstance(event, dict) else None
    verdict = evaluate(
        command,
        cwd,
        can_ask=True,
        transcript_path=transcript if isinstance(transcript, str) else None,
        sandbox=claude_sandbox(tool_input, cwd),
    )
    if verdict:
        emit_decision(verdict.decision, verdict.reason)
    return ALLOW_EXIT


def main() -> int:
    """Claude Code ``PreToolUse`` entry point."""
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return claude_event(event)
