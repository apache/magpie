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
"""Junie CLI ``PreToolUse`` adapter (``--junie``)."""

import json
import os
import sys
from pathlib import Path

from .. import ALLOW_EXIT, DENY_EXIT, evaluate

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
