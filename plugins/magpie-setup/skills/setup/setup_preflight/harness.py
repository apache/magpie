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
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, NamedTuple, TypeGuard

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


# Generated from setup/agents.md by check-family-plugins.py --fix.
# Keep the detector usable as a standalone file before setup.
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


def _project_link(root: Path, path: Path) -> Path | None:
    """Read a link only when its parent directories are inside the project."""
    return path.readlink() if stat.S_ISLNK(_project_mode(root, path)) else None


def _is_canonical_entry(root: Path, entry: Path, alias: str) -> bool:
    """Accept the copied setup bootstrap, framework links or a snapshot detector."""
    destination = _project_link(root, root / entry)
    if destination is None:
        return alias == "setup" and stat.S_ISREG(_project_mode(root, root / entry / "SKILL.md"))

    source = Path("plugins/magpie-setup/skills") / alias
    if destination == Path("../..") / source:
        return stat.S_ISREG(_project_mode(root, root / source / "SKILL.md"))

    detector = Path(".apache-magpie/skills/setup-detect-harness")
    if alias != "detect-harness" or destination != Path("../..") / detector:
        return False

    # Worktrees can share a snapshot. Check the link without traversing it.
    snapshot = root / ".apache-magpie"
    shared = _project_link(root, snapshot)
    if shared is not None:
        target = Path(os.path.abspath(root / shared))
        return target.name == snapshot.name and target != Path(os.path.abspath(snapshot))

    path = root / detector
    if _project_link(root, path) == Path("..") / source:
        path = snapshot / source
    return stat.S_ISREG(_project_mode(root, path / "SKILL.md"))


def registered_targets(project_root: Path) -> dict[str, str]:
    """Map registered target IDs to their project-relative skill directories."""
    if not stat.S_ISDIR(project_root.stat().st_mode):
        raise NotADirectoryError(project_root)

    canonical = PROJECT_TARGETS["universal"]
    expected_links = {}
    for skill, alias in (("setup", "setup"), ("setup-detect-harness", "detect-harness")):
        entry = Path(canonical) / f"magpie-{skill}"
        if _is_canonical_entry(project_root, entry, alias):
            expected_links[entry.name] = Path("../..") / entry
    if not expected_links:
        return {}

    targets = {"universal": canonical}
    for target, directory in PROJECT_TARGETS.items():
        if target == "universal":
            continue
        base = project_root / directory
        if any(_project_link(project_root, base / name) == dest for name, dest in expected_links.items()):
            targets[target] = directory
    return dict(sorted(targets.items()))


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key in harness report")
    return result


_MAX_REPORT_BYTES = 16 * 1024


def _ids(value: object, allowed: tuple[str, ...]) -> TypeGuard[list[str]]:
    return (
        isinstance(value, list)
        and all(isinstance(item, str) and item in allowed for item in value)
        and len(set(value)) == len(value)
    )


def _valid_targets(targets: object) -> bool:
    if targets is None:
        return True
    if not isinstance(targets, dict):
        return False
    if targets and "universal" not in targets:
        return False
    return all(key in PROJECT_TARGETS and path == PROJECT_TARGETS[key] for key, path in targets.items())


def _valid_report(value: dict[str, object], *, project: bool) -> bool:
    supported = SUPPORTED_HARNESSES
    if project:
        if "registered_targets" not in value or value.get("source") == "invalid":
            return False
        value = value.copy()
        if not _valid_targets(value.pop("registered_targets")):
            return False
        ids = value.pop("recognized_harnesses", None)
        if not ids or not _ids(ids, SUPPORTED_HARNESSES):
            return False
        supported = tuple(ids)
    name, source = value.get("harness"), value.get("source")
    if source == "ambiguous":
        candidates = value.get("candidates")
        return (
            name == "unknown"
            and value.keys() == {"harness", "source", "candidates"}
            and _ids(candidates, supported)
            and len(candidates) >= 2
            and candidates == sorted(candidates)
        )
    if value.keys() != {"harness", "source"}:
        return False
    if name == "unknown":
        return source in ("hint", "absent", "unsupported", "invalid")
    return name in supported and source in ("session", "hint")


def validate_result(status: int, stdout: bytes, *, project: bool = False) -> dict[str, object]:
    """Validate a completed command's output. Reject malformed or unexpected fields."""
    invalid = {"harness": "unknown", "source": "invalid"}
    if status != 0 or len(stdout) > _MAX_REPORT_BYTES:
        return invalid
    try:
        value = json.loads(stdout.decode("utf-8"), object_pairs_hook=_unique_keys)
    except ValueError, RecursionError:
        return invalid
    if not isinstance(value, dict) or not _valid_report(value, project=project):
        return invalid
    return value


def _report(project_root: Path | None, *, require_session: bool) -> dict[str, object]:
    report = session_detection(os.environ, require_session=require_session).report()
    if project_root is None:
        return report

    report["recognized_harnesses"] = list(SUPPORTED_HARNESSES)
    try:
        report["registered_targets"] = registered_targets(project_root)
    except OSError:
        report["registered_targets"] = None
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--project-root", type=Path, help="Also report recognized harnesses and registered skill directories"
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
    args = parser.parse_args()
    if args.validate_result is not None:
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
