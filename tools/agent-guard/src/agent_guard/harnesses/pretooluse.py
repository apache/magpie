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
"""The ``PreToolUse`` hook schema Claude Code and Codex share: the ``Bash``
event they send and the decision they read back. Not a harness of its own;
each of the two adapters keeps what only its harness knows."""

import json
import sys
from typing import Any

#: The tools that run a shell command and give it as ``command``.
SHELL_TOOLS = frozenset({"Bash", "Monitor", "PowerShell"})


def bash_event(event: object) -> tuple[str, str | None, dict[str, Any]] | None:
    """The command, cwd and tool input of a shell tool's event, or None."""
    if not isinstance(event, dict) or event.get("tool_name") not in SHELL_TOOLS:
        return None
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    cwd = event.get("cwd")
    return str(tool_input.get("command", "")), cwd if isinstance(cwd, str) else None, tool_input


def emit_decision(decision: str, reason: str) -> None:
    """Write a ``deny`` or ``ask`` decision in the shared hook schema."""
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    sys.stdout.write("\n")
