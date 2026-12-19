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
"""Antigravity ``PreToolUse`` adapter (``--antigravity``)."""

import json
import sys

from .. import ALLOW_EXIT, DENY_EXIT, emit, evaluate, writable


def antigravity_main() -> int:
    """Translate Antigravity's ``PreToolUse`` hook event to the shared guard core.

    Antigravity pipes ``{"toolCall": {"name": "run_command", "args":
    {"CommandLine": "...", "Cwd": "..."}}, "workspacePaths": [...], ...}`` on
    stdin and reads a JSON decision from stdout. A deny is
    ``{"decision": "deny", "reason": ...}``, which blocks the call and returns
    the reason to the model. Everything else prints ``{"decision": "allow"}``,
    which defers to the user's permission rules rather than approving the call.
    Malformed and non-shell events allow, matching the other adapters'
    fail-open contract.

    The hook runs with its ``hooks.json`` directory as the working directory,
    so Git checks use the command's ``Cwd`` when present, else the first
    workspace root.
    """
    allow = json.dumps({"decision": "allow"})
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    tool_call = event.get("toolCall") if isinstance(event, dict) else None
    if not isinstance(tool_call, dict) or tool_call.get("name") != "run_command":
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    args = tool_call.get("args")
    command = args.get("CommandLine") if isinstance(args, dict) else None
    if not isinstance(args, dict) or not isinstance(command, str):
        sys.stdout.write(allow + "\n")
        return ALLOW_EXIT
    cwd = args.get("Cwd")
    if not isinstance(cwd, str) or not cwd:
        roots = event.get("workspacePaths")
        cwd = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else None
    verdict = evaluate(command, cwd, can_ask=False)
    reason = verdict.reason if verdict else None
    if reason:
        written = emit("stdout", json.dumps({"decision": "deny", "reason": writable(reason)}) + "\n")
        # Antigravity blocks only on exit 0; a deny that did not get out exits
        # DENY_EXIT, which it logs, rather than passing as a clean allow.
        return ALLOW_EXIT if written else DENY_EXIT
    sys.stdout.write(allow + "\n")
    return ALLOW_EXIT
