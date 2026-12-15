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
"""Codex ``PreToolUse`` adapter (``--codex``): Claude Code's event and denial
schema, without ``ask``."""

import json
import sys

from .. import ALLOW_EXIT, _codex_stable_roots, evaluate
from .claude import _bash_event, _emit_deny


def _codex_event(event: object) -> int:
    """Handle one parsed Codex ``PreToolUse`` event (Claude's schema).

    Codex does not honour ``ask`` from a hook, so a launch Claude Code would ask
    about is refused. Its transcript is in its own format and is not read.
    """
    parsed = _bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, _tool_input = parsed
    verdict = evaluate(command, cwd, can_ask=False, extra_vetted_read_roots=_codex_stable_roots())
    if verdict:
        _emit_deny(verdict.reason)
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
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        return ALLOW_EXIT
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
        return ALLOW_EXIT
    return _codex_event(event)
