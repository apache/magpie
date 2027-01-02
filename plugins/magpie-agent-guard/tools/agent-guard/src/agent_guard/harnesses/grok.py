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
"""Grok Build ``PreToolUse`` adapter (``--grok``, or the payload shape)."""

import json
import os
import sys

from .. import ALLOW_EXIT, DENY_EXIT, emit, evaluate, set_project_dir, writable

#: Grok's tools that run a shell command from ``toolInput.command``.
#: ``monitor`` runs a script in the background and streams its lines (Grok Build 1.0.106).
SHELL_TOOLS = frozenset({"run_terminal_command", "monitor"})


def grok_event(event: object) -> int:
    """Handle one parsed Grok Build ``PreToolUse`` event."""
    if not isinstance(event, dict):
        return ALLOW_EXIT
    if event.get("toolName") not in SHELL_TOOLS:
        return ALLOW_EXIT
    tool_input = event.get("toolInput")
    if not isinstance(tool_input, dict):
        return ALLOW_EXIT
    command = tool_input.get("command")
    if not isinstance(command, str):
        return ALLOW_EXIT

    cwd = event.get("cwd")
    set_project_dir(os.environ.get("GROK_WORKSPACE_ROOT"))
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        emit("stdout", json.dumps({"decision": "deny", "reason": writable(reason)}) + "\n")
        return DENY_EXIT

    return ALLOW_EXIT


def grok_main() -> int:
    """Translate Grok Build ``PreToolUse`` input to the shared guard core.

    Verified with Grok Build 1.0.46 (2765805b9442). ``PreToolUse`` supplies
    camelCase ``toolName`` / ``toolInput`` fields; the captured shell event uses
    ``run_terminal_command`` and carries the command in ``toolInput.command``.
    Grok Build 1.0.106's ``monitor`` tool carries its command the same way.
    Relevant calls emit Grok's explicit JSON decision. Malformed or unrelated
    events stay silent and fail open inside the adapter.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return grok_event(event)
