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
"""OpenHands ``PreToolUse`` adapter (``--openhands``)."""

import json
import os
import sys

from .. import ALLOW_EXIT, DENY_EXIT, evaluate, set_project_dir

#: OpenHands' tools that run a shell command from ``tool_input.command``.
SHELL_TOOLS = frozenset({"terminal"})


def openhands_event(event: object) -> int:
    """Handle one parsed OpenHands ``PreToolUse`` event."""

    if not isinstance(event, dict):
        return ALLOW_EXIT
    # Other tools, such as ``file_editor``, run no shell command.
    if event.get("tool_name") not in SHELL_TOOLS:
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return ALLOW_EXIT
    command = tool_input.get("command")
    if not isinstance(command, str):
        return ALLOW_EXIT

    # The folder the command runs in.
    cwd = event.get("working_dir")
    # The guard takes no program, such as ``git``, from inside the project.
    set_project_dir(os.environ.get("OPENHANDS_PROJECT_DIR"))
    # OpenHands hooks can only allow or deny, so the guard must not answer "ask".
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    # OpenHands reads ``reason`` from this JSON; either it or exit code 2 blocks the command.
    if reason:
        json.dump({"decision": "deny", "reason": reason}, sys.stdout)
        sys.stdout.write("\n")
        return DENY_EXIT

    return ALLOW_EXIT


def openhands_main() -> int:
    """Translate OpenHands ``PreToolUse`` input to the shared guard core.

    OpenHands sends snake_case ``tool_name`` / ``tool_input`` fields. It blocks
    a command on exit code 2 or a JSON ``deny`` decision; any other failure, such
    as the exit code 1 of an uncaught Python error, lets the command run.
    Malformed or unrelated events fail open, as in the other shell adapters.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return openhands_event(event)
