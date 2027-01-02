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
import re
import sys
from collections.abc import Mapping
from typing import Literal, NamedTuple

_INACTIVE = {"", "0", "false", "off", "no"}

# Session markers take precedence over names a child can inherit from a
# parent. An identifier here does not imply a plugin CLI or an adapter.
_SESSION_MARKERS = {
    "codex": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    "antigravity": ("ANTIGRAVITY_CONVERSATION_ID",),
    "gemini": ("GEMINI_SESSION_ID",),
    "pi": ("PI_SESSION_ID",),
    "grok": ("GROK_SESSION_ID",),
}
SUPPORTED_HARNESSES = tuple(
    sorted(
        {
            *_SESSION_MARKERS,
            "aider",
            "claude",
            "copilot",
            "copilot-cloud",
            "copilot-vscode",
            "cursor",
            "freehand",
            "goose",
            "junie",
            "kiro",
            "opencode",
            "windsurf",
        }
    )
)
_AGENT_NAMES = {name: name for name in SUPPORTED_HARNESSES} | {
    "claude-code": "claude",
    "copilot-cli": "copilot",
    "github-copilot": "copilot",
    "github-copilot-cli": "copilot",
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
    source: Literal["session", "hint", "ambiguous", "absent", "unsupported"]
    candidates: tuple[str, ...] = ()

    def report(self) -> dict[str, object]:
        result: dict[str, object] = {"harness": self.name or "unknown", "source": self.source}
        if self.candidates:
            result["candidates"] = list(self.candidates)
        return result


def _agent_hint(key: str, value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        # Unicode lowercasing can turn an invalid name into a known ID.
        return "unknown"
    name = value.lower()
    if key == "AI_AGENT" and name not in _AGENT_NAMES:
        name = re.sub(r"_[0-9]+-[0-9]+-[0-9]+_agent\Z", "", name)
    return _AGENT_NAMES.get(name, "unknown")


def _match_markers(env: Mapping[str, str]) -> tuple[set[str], Literal["session", "hint"]]:
    """Collect all session matches, falling back to hints only if none match."""

    def present(key: str) -> bool:
        return env.get(key, "").strip().lower() not in _INACTIVE

    ai_agent = env.get("AI_AGENT", "").strip()
    ai_name = _agent_hint("AI_AGENT", ai_agent) if ai_agent else None
    # Copilot Desktop also sets COPILOT_CLI. Respect an explicit Copilot host.
    copilot_host = (
        ai_name in {"copilot-vscode", "copilot-cloud"} or ai_agent.lower() == "github_copilot_app_agent"
    )
    # Older Goose shells can inherit Claude markers and set only AGENT_SESSION_ID.
    # Remove this fallback when Magpie requires Goose 1.60.0 or later.
    has_agent_session_id = present("AGENT_SESSION_ID")
    claude_flag = env.get("CLAUDECODE") == "1" and not has_agent_session_id
    gemini_cli = env.get("GEMINI_CLI") == "1"
    goose_terminal = env.get("GOOSE_TERMINAL") == "1"

    sessions = {name for name, keys in _SESSION_MARKERS.items() if any(map(present, keys))}
    if env.get("COPILOT_CLI") == "1" and not copilot_host:
        sessions.add("copilot")
    # Other CLIs built on Gemini also set GEMINI_CLI.
    if gemini_cli and env.get("GEMINI_CLI_IN_SHELL") == "1":
        sessions.add("gemini")
    # ZCode also exports CLAUDE_CODE_SESSION_ID.
    if claude_flag and present("CLAUDE_CODE_SESSION_ID"):
        sessions.add("claude")
    # OpenCode preserves an outer AI_AGENT but sets its own session ID.
    if env.get("OPENCODE") == "1" and present("OPENCODE_SESSION_ID"):
        sessions.add("opencode")
    if goose_terminal and env.get("AGENT") == "goose":
        sessions.add("goose")
    if sessions:
        return sessions, "session"

    hints = {ai_name} if ai_name else set()
    agent = env.get("AGENT", "").strip()
    if agent and agent != "1":
        hints.add(_agent_hint("AGENT", agent))
    if present("CODEX_SANDBOX"):  # Also set by standalone `codex sandbox`.
        hints.add("codex")
    if present("COPILOT_AGENT_SESSION_ID") and not copilot_host:
        hints.add("copilot")
    if env.get("ANTIGRAVITY_AGENT") == "1" and present("ANTIGRAVITY_TRAJECTORY_ID"):
        hints.add("antigravity")
    # Grok Build shares CURSOR_AGENT. Interactive terminals can set CURSOR_TRACE_ID.
    if env.get("CURSOR_AGENT") == "1" or env.get("CURSOR_EXTENSION_HOST_ROLE") == "agent-exec":
        hints.add("cursor")
    if gemini_cli:
        hints.add("gemini")
    if present("KIRO_SESSION_ID"):
        hints.add("kiro")
    # Callers can set the session directory before starting Freehand.
    if env.get("FREEHAND_SESSION", "").strip().lower() not in _INACTIVE | {"1", "true", "on", "yes"}:
        hints.add("freehand")
    if env.get("PI_CODING_AGENT") == "true":
        hints.add("pi")
    if goose_terminal:
        hints.add("goose")

    # Without a Claude session ID, both the flag and name can be inherited.
    # Accept the pair only when no other hint competes.
    if claude_flag and hints == {"claude"}:
        return hints, "session"
    if not hints and has_agent_session_id:
        hints.add("goose")
    return hints, "hint"


def session_detection(env: Mapping[str, str], *, require_session: bool = False) -> HarnessDetection:
    """Identify the active harness without mistaking compatibility markers for a match."""
    matches, source = _match_markers(env)
    known = matches.intersection(SUPPORTED_HARNESSES)
    # Oh My Pi sets CLAUDECODE and can supply its own PI_SESSION_ID.
    if env.get("OMPCODE") == "1":
        known.difference_update(("claude", "pi"))
    elif not matches:
        return HarnessDetection(None, "absent")
    if len(known) > 1:
        return HarnessDetection(None, "ambiguous", tuple(sorted(known)))
    if not known or known != matches:
        return HarnessDetection(None, "unsupported")
    if require_session and source == "hint":
        return HarnessDetection(None, "hint")
    return HarnessDetection(known.pop(), source)


def detect_harness(env: Mapping[str, str], *, require_session: bool = False) -> str | None:
    """Identify the harness, optionally requiring a session marker."""
    return session_detection(env, require_session=require_session).name


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key in harness report")
    return result


_MAX_REPORT_BYTES = 16 * 1024


def _valid_report(value: dict[str, object]) -> bool:
    name, source = value.get("harness"), value.get("source")
    if source == "ambiguous":
        candidates = value.get("candidates")
        return (
            name == "unknown"
            and value.keys() == {"harness", "source", "candidates"}
            and isinstance(candidates, list)
            and len(candidates) >= 2
            and all(item in SUPPORTED_HARNESSES for item in candidates)
            and candidates == sorted(set(candidates))
        )
    if value.keys() != {"harness", "source"}:
        return False
    if name == "unknown":
        return source in ("hint", "absent", "unsupported", "invalid")
    return name in SUPPORTED_HARNESSES and source in ("session", "hint")


def validate_result(status: int, stdout: bytes) -> dict[str, object]:
    """Validate a completed command's output. Reject malformed or unexpected fields."""
    if status == 0 and len(stdout) <= _MAX_REPORT_BYTES:
        try:
            value = json.loads(stdout.decode("utf-8"), object_pairs_hook=_unique_keys)
        except ValueError, RecursionError:
            pass
        else:
            if isinstance(value, dict) and _valid_report(value):
                return value
    return {"harness": "unknown", "source": "invalid"}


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
        report = session_detection(os.environ, require_session=args.require_session).report()
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
