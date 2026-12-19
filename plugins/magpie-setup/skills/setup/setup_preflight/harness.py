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

"""Identify the active harness from local session markers.

Also shipped as a standalone, standard-library-only command for detect-harness.
"""

import argparse
import json
import os
import sys
from collections.abc import Mapping
from typing import Literal, NamedTuple

# Session markers take precedence over names a child can inherit from a
# parent. An identifier here does not imply a plugin CLI or an adapter.
_SESSION_MARKERS = {
    "codex": ("CODEX_SANDBOX", "CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    "copilot": ("COPILOT_CLI",),
    "antigravity": ("ANTIGRAVITY_CONVERSATION_ID",),
    "pi": ("PI_SESSION_ID",),
    "grok": ("GROK_SESSION_ID",),
}
SUPPORTED_HARNESSES = tuple(
    sorted(
        {
            *_SESSION_MARKERS,
            "aider",
            "claude",
            "copilot-cloud",
            "copilot-vscode",
            "cursor",
            "gemini",
            "goose",
            "junie",
            "kiro",
            "opencode",
            "windsurf",
        }
    )
)
_ALIASES = {
    "claude-code": "claude",
    "copilot-cli": "copilot",
    "github-copilot": "copilot",
    "github_copilot_vscode_agent": "copilot-vscode",
    "github_copilot_cloud_agent": "copilot-cloud",
    "cursor-cli": "cursor",
    "gemini-cli": "gemini",
    "grok-build": "grok",
    "junie-cli": "junie",
    "kiro-cli": "kiro",
}


class HarnessDetection(NamedTuple):
    """Distinguish a confirmed session from a name hint or conflicting evidence."""

    name: str | None
    source: Literal["session", "hint", "ambiguous", "absent"]


def session_detection(env: Mapping[str, str]) -> HarnessDetection:
    """Match one harness per tier, keeping conflicts distinct from missing evidence."""

    def present(key: str) -> bool:
        return env.get(key, "").strip().lower() not in {"", "0", "false", "off", "no"}

    sessions = {name for name, keys in _SESSION_MARKERS.items() if any(map(present, keys))}
    if env.get("ANTIGRAVITY_AGENT") == "1" and present("ANTIGRAVITY_TRAJECTORY_ID"):
        sessions.add("antigravity")
    # Cursor sets CURSOR_TRACE_ID in interactive terminals too.
    if env.get("CURSOR_AGENT") == "1" or env.get("CURSOR_EXTENSION_HOST_ROLE") == "agent-exec":
        sessions.add("cursor")
    if env.get("GEMINI_CLI") == "1":
        sessions.add("gemini")
    # The OpenCode shell tool preserves an outer AI_AGENT but sets its
    # own session ID. AGENT=1 by itself is a generic flag.
    if env.get("OPENCODE") == "1" and present("OPENCODE_SESSION_ID"):
        sessions.add("opencode")
    # Goose's shell clears AGENT_SESSION_ID if there is no session ID.
    if env.get("GOOSE_TERMINAL") == "1" and env.get("AGENT") == "goose":
        sessions.add("goose")
    if len(sessions) > 1:
        return HarnessDetection(None, "ambiguous")
    if sessions:
        return HarnessDetection(sessions.pop(), "session")

    hints: set[str] = set()
    for key in ("AI_AGENT", "AGENT"):
        value = env.get(key, "").strip().lower()
        if key == "AGENT" and value == "1":
            continue
        if value:
            hints.add(_ALIASES.get(value, value))
    if env.get("PI_CODING_AGENT") == "true":
        hints.add("pi")
    if env.get("GOOSE_TERMINAL") == "1":
        hints.add("goose")
    if len(hints) > 1:
        return HarnessDetection(None, "ambiguous")
    if hints:
        name = hints.pop()
        if name not in SUPPORTED_HARNESSES:
            return HarnessDetection(None, "hint")
        # A legacy Goose shell can inherit both the Claude name and flag.
        if name == "claude" and env.get("CLAUDECODE") == "1" and not present("AGENT_SESSION_ID"):
            return HarnessDetection(name, "session")
        return HarnessDetection(name, "hint")

    # Keep Magpie's historical Goose fallback ahead of the commonly
    # inherited Claude flag only when no more specific evidence exists.
    if present("AGENT_SESSION_ID"):
        return HarnessDetection("goose", "hint")
    if env.get("CLAUDECODE") == "1":
        return HarnessDetection("claude", "session")
    return HarnessDetection(None, "absent")


def detect_harness(env: Mapping[str, str], *, require_session: bool = False) -> str | None:
    """Identify the harness, optionally requiring a session marker."""
    detected = session_detection(env)
    return detected.name if not require_session or detected.source == "session" else None


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key in harness report")
    return result


_MAX_REPORT_BYTES = 16 * 1024


def validate_result(status: int, stdout: bytes) -> dict[str, object]:
    """Validate a completed command's output. Reject malformed or unexpected fields."""
    if status == 0 and len(stdout) <= _MAX_REPORT_BYTES:
        try:
            value = json.loads(stdout.decode("utf-8"), object_pairs_hook=_unique_keys)
        except ValueError, RecursionError:
            pass
        else:
            if (
                isinstance(value, dict)
                and value.keys() == {"harness"}
                and value["harness"] in SUPPORTED_HARNESSES
            ):
                return value
    return {"harness": "unknown"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--require-session",
        action="store_true",
        help="Return unknown for a routing hint without a session marker",
    )
    mode.add_argument(
        "--validate-result", type=int, metavar="STATUS", help="Validate a prior report on stdin"
    )
    args = parser.parse_args()
    if args.validate_result is not None:
        try:
            stdout = sys.stdin.buffer.read(_MAX_REPORT_BYTES + 1) if args.validate_result == 0 else b""
        except OSError:
            stdout = b""
        report = validate_result(args.validate_result, stdout)
    else:
        active = detect_harness(os.environ, require_session=args.require_session)
        report = {"harness": active or "unknown"}
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
