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
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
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
    """Only a session marker can select a plugin-listing command."""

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
    """Return a routing hint, optionally requiring a matching session marker."""
    detected = session_detection(env)
    return detected.name if not require_session or detected.source == "session" else None


# This command also ships as a single file. The registry test compares
# these project targets with setup/agents.md via the status collector.
PROJECT_TARGETS = {
    "universal": ".agents/skills",
    "claude-code": ".claude/skills",
    "github": ".github/skills",
    "windsurf": ".windsurf/skills",
    "kiro": ".kiro/skills",
    "grok": ".grok/skills",
}


def _project_mode(root: Path, path: Path) -> int:
    """Inspect a known entry without following redirects in the project."""
    try:
        parent = root
        for part in path.parent.relative_to(root).parts:
            parent /= part
            if not stat.S_ISDIR(parent.lstat().st_mode) or parent.is_junction():
                return 0
        return path.lstat().st_mode
    except FileNotFoundError, NotADirectoryError:
        return 0


def _canonical_entries(root: Path) -> list[Path]:
    """Find the committed bootstrap and the independently wired detector."""
    canonical = Path(PROJECT_TARGETS["universal"])
    entries = []
    for skill, alias in (("setup", "setup"), ("setup-detect-harness", "detect-harness")):
        entry = canonical / f"magpie-{skill}"
        path = root / entry
        if stat.S_ISLNK(_project_mode(root, path)):
            destination = path.readlink()
            source = Path("plugins/magpie-setup/skills") / alias
            if destination == Path("../..") / source:
                path = root / source
            elif skill != "setup" and destination == Path("../../.apache-magpie/skills") / skill:
                # Worktrees can predate adoption and share a snapshot.
                # Inspect the registration without traversing that link.
                snapshot = root / ".apache-magpie"
                mode = _project_mode(root, snapshot)
                if stat.S_ISLNK(mode):
                    target = Path(os.path.abspath(root / snapshot.readlink()))
                    if target.name == snapshot.name and target != Path(os.path.abspath(snapshot)):
                        entries.append(entry)
                    continue
                path = snapshot / "skills" / skill
                if stat.S_ISLNK(_project_mode(root, path)) and path.readlink() == Path("..") / source:
                    path = snapshot / source
            else:
                continue
        elif skill != "setup":
            continue
        if stat.S_ISREG(_project_mode(root, path / "SKILL.md")):
            entries.append(entry)
    return entries


def registered_targets(project_root: Path) -> list[str]:
    """Return project targets wired to either canonical Magpie entry."""
    if not stat.S_ISDIR(project_root.stat().st_mode):
        raise NotADirectoryError(project_root)
    entries = _canonical_entries(project_root)
    if not entries:
        return []

    targets = ["universal"]
    for target, directory in PROJECT_TARGETS.items():
        if target == "universal":
            continue
        for entry in entries:
            relay = project_root / directory / entry.name
            if stat.S_ISLNK(_project_mode(project_root, relay)) and relay.readlink() == Path("../..") / entry:
                targets.append(target)
                break
    return sorted(targets)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key in harness report")
    return result


def _ids(value: object, allowed: tuple[str, ...]) -> bool:
    return (
        isinstance(value, list)
        and all(isinstance(item, str) and item in allowed for item in value)
        and len(set(value)) == len(value)
    )


def _checked_report(value: object, *, project: bool) -> dict[str, object]:
    """Reject the entire report rather than salvaging an ID or exposing unexpected fields."""
    unknown = {"harness": "unknown"}
    if not isinstance(value, dict):
        return unknown
    active = value.get("harness")
    if active != "unknown" and active not in SUPPORTED_HARNESSES:
        return unknown
    if not project:
        return value if value.keys() == {"harness"} else unknown
    if value.keys() != {"harness", "supported_harnesses", "registered_targets"}:
        return unknown
    supported = value["supported_harnesses"]
    targets = value["registered_targets"]
    if not supported or not _ids(supported, SUPPORTED_HARNESSES):
        return unknown
    if active != "unknown" and active not in supported:
        return unknown
    if targets is not None and (
        not _ids(targets, tuple(PROJECT_TARGETS)) or (targets and "universal" not in targets)
    ):
        return unknown
    return value


# Even a report with every supported ID and registration is under 1 KiB.
_MAX_REPORT_BYTES = 16 * 1024


def validate_result(status: int, stdout: bytes, *, project: bool) -> dict[str, object]:
    """Validate a completed command's output. A transcript cannot confirm a live session."""
    if status == 0 and len(stdout) <= _MAX_REPORT_BYTES:
        try:
            value = json.loads(stdout.decode("utf-8"), object_pairs_hook=_unique_keys)
        except ValueError, RecursionError:
            pass
        else:
            return _checked_report(value, project=project)
    return {"harness": "unknown"}


def _report(project_root: Path | None, *, require_session: bool) -> dict[str, object]:
    active = detect_harness(os.environ, require_session=require_session)
    report: dict[str, object] = {"harness": active or "unknown"}
    if project_root is not None:
        report["supported_harnesses"] = list(SUPPORTED_HARNESSES)
        try:
            report["registered_targets"] = registered_targets(project_root)
        except OSError:
            report["registered_targets"] = None
    return _checked_report(report, project=project_root is not None)


# These are the sections of isolated-setup-verify/runtime-routing.md, not all
# detectable harnesses. The standalone command cannot assume the guide is installed.
VERIFY_GUIDES = frozenset({"antigravity", "claude", "codex", "copilot", "goose", "grok", "junie", "pi"})
_LISTING_CLIENTS = frozenset({"antigravity", "codex", "goose", "pi"})
# Step M2 also handles clients that need the snapshot path.
_INSTALL_CLIENTS = frozenset(
    {
        "aider",
        "antigravity",
        "claude",
        "codex",
        "copilot",
        "copilot-vscode",
        "cursor",
        "goose",
        "grok",
        "junie",
        "kiro",
        "microsoft/apm",
        "opencode",
        "pi",
        "windsurf",
    }
)


def route(
    operation: Literal["verify", "install"], requested: str | None, env: Mapping[str, str]
) -> dict[str, object]:
    """Pick a target and gate session-only work from one local observation."""
    detected = session_detection(env)
    confirmed = detected.name if detected.source == "session" else None
    if requested is None:
        target = detected.name if operation == "verify" else confirmed
    else:
        key = requested.strip().lower().replace(" ", "-")
        target = _ALIASES.get(key, key)
        if target not in SUPPORTED_HARNESSES and not (operation == "install" and target in _INSTALL_CLIENTS):
            target = None

    matches = target is not None and target == confirmed
    fallback = "ask" if requested is None and target is None else "unsupported"
    if operation == "install":
        return {
            "target": target,
            "action": "inspect" if target in _INSTALL_CLIENTS else fallback,
            "session_matches": matches,
            "run_listing": matches and target in _LISTING_CLIENTS,
        }

    guide = f"runtime-routing.md#{target}" if target in VERIFY_GUIDES else None
    return {
        "target": target,
        "action": "verify" if guide else fallback,
        "guide": guide,
        "live_checks": matches and guide is not None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--project-root", type=Path, help="Also report supported harnesses and project skill targets"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--require-session",
        action="store_true",
        help="Return unknown for a routing hint without a session marker",
    )
    mode.add_argument(
        "--validate-result", type=int, metavar="STATUS", help="Validate a prior report on stdin"
    )
    mode.add_argument("--route", choices=("verify", "install"), help="Decide how to handle this request")
    parser.add_argument(
        "--target",
        metavar="ID",
        help="Requested harness ID: "
        + ", ".join(SUPPORTED_HARNESSES)
        + ". Installation also accepts microsoft/apm.",
    )
    args = parser.parse_args()
    if args.target is not None and not args.route:
        parser.error("--target requires --route")
    if args.route:
        if args.project_root is not None:
            parser.error("--route cannot use project registrations")
        report = route(args.route, args.target, os.environ)
    elif args.validate_result is not None:
        try:
            stdout = sys.stdin.buffer.read(_MAX_REPORT_BYTES + 1) if args.validate_result == 0 else b""
        except OSError:
            stdout = b""
        report = validate_result(args.validate_result, stdout, project=args.project_root is not None)
    else:
        report = _report(args.project_root, require_session=args.require_session)
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
