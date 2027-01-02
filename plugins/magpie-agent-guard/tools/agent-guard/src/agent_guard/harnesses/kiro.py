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
"""Kiro CLI ``preToolUse`` adapter (``--kiro``)."""

import json
import sys

from .. import ALLOW_EXIT, DENY_EXIT, evaluate, write_reason


def kiro_main() -> int:
    """Harness-neutral entry point for Kiro CLI's ``preToolUse`` hook.

    Reads Kiro's hook event on stdin — ``{"tool_name": "...", "tool_input":
    {"command": "..."}, "cwd": "..."}`` — matches the shell tool
    (``execute_bash`` / its ``shell`` alias / ``execute_cmd``), and runs the
    **same** :func:`dispatch` core as every other harness. On a deny it writes
    the reason to **stderr** (which Kiro returns to the model) and exits
    ``DENY_EXIT`` (2 = block for ``PreToolUse``); on allow, a non-shell tool, or
    any malformed input it exits ``ALLOW_EXIT`` — fail-open, exactly like the
    Claude and OpenCode paths. Only this thin I/O shell differs; the guard
    decisions are identical across harnesses.
    """
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    if not isinstance(event, dict):
        return ALLOW_EXIT
    if event.get("tool_name") not in ("execute_bash", "shell", "execute_cmd"):
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return ALLOW_EXIT
    command = str(tool_input.get("command", ""))
    cwd = event.get("cwd")
    verdict = evaluate(command, cwd if isinstance(cwd, str) else None, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        write_reason(sys.stderr, reason)
        return DENY_EXIT
    return ALLOW_EXIT
