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
"""Codex ``PreToolUse`` adapter (``--codex``): the hook schema it shares with
Claude Code (``pretooluse``), without ``ask``."""

import json
import os
import shlex
import sys
import tomllib
from pathlib import Path

from .. import ALLOW_EXIT, VETTED_STABLE_BASE, account_home, evaluate
from .pretooluse import bash_event, emit_decision

CODEX_HOOK_SCRIPT = "codex-expand-stable-path.py"


def codex_stable_roots() -> set[str]:
    """The absolute vetted-ops roots Codex's rewrite hook may substitute for `~`.

    The hook rewrites to the root it was registered with: `--stable-path` in
    the Codex configuration (`vetted-ops-codex-rules --hook --tool-root …`),
    else the account's home. Only those exact roots are let through; a path
    the agent could build itself is not.
    """
    home = account_home()
    if home is None:
        return set()
    roots = {f"{home.rstrip('/')}/{VETTED_STABLE_BASE[2:]}vetted-ops"}
    config = Path(os.environ.get("CODEX_HOME") or f"{home}/.codex") / "config.toml"
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return roots
    for command in _toml_commands(data):
        if CODEX_HOOK_SCRIPT not in command:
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


def codex_event(event: object) -> int:
    """Handle one parsed Codex ``PreToolUse`` event (Claude's schema).

    Codex does not honour ``ask`` from a hook, so a launch Claude Code would ask
    about is refused. Its transcript is passed on for the vetted-ops-caller
    rule, which reads Codex's own transcript format.
    Both the ``--codex`` route and the plugin route call this, so it owns the input checks.
    """
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
        return ALLOW_EXIT
    parsed = bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, _tool_input = parsed
    transcript = event.get("transcript_path")
    verdict = evaluate(
        command,
        cwd,
        can_ask=False,
        transcript_path=transcript if isinstance(transcript, str) else None,
        extra_vetted_read_roots=codex_stable_roots(),
    )
    if verdict:
        emit_decision("deny", verdict.reason)
    return ALLOW_EXIT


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
    return codex_event(event)
