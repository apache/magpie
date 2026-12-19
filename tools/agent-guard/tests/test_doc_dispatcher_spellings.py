# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/legal/release-policy.html
"""Every vetted-ops command the docs and skills tell an agent to run passes agent-guard.

A skill that spells a dispatcher launch the guard refuses leaves the agent with a
command it cannot run: the `vetted-ops-spelling` guard rejects `uv run --project` /
`uvx --from` launches of a dispatcher, so the docs must use the launcher instead.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import agent_guard

ROOT = Path(__file__).resolve().parents[3]
_DISPATCHER = re.compile(r"\bvetted-op(?:-[a-z]+)*\b")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
# Prose naming the refused forms with an elided path ("uv run --project … vetted-op-read").
_ELIDED = re.compile(r"(?:--project|--from)\s+…")
# Usage notation, not part of the command: optional `[--json]` groups and a trailing `…`.
_USAGE = re.compile(r"\s+\[[^\]]*\]|\s+…$")


def _markdown_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    paths = (ROOT / name for name in out.split("\0") if name)
    return [p for p in paths if p.is_file() and not p.is_symlink()]


def _uv_dispatcher_commands(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        spans = [line.strip()] if fenced else _INLINE_CODE.findall(line)
        for span in spans:
            command = span.strip().split(" #", 1)[0]
            if not command.startswith(("uv run", "uvx")) or not _DISPATCHER.search(command):
                continue
            if _ELIDED.search(command):
                continue
            found.append((number, _USAGE.sub("", command)))
    return found


def test_documented_dispatcher_launches_pass_the_spelling_guard():
    refused = []
    for path in _markdown_files():
        for number, command in _uv_dispatcher_commands(path.read_text(encoding="utf-8")):
            reason = agent_guard.dispatch(command)
            if reason and "agent-guard[vetted-ops-spelling]" in reason:
                refused.append(f"{path.relative_to(ROOT)}:{number}: {command}")
    hint = "start these through ~/.claude/magpie/vetted-ops/launcher/vetted-op:\n"
    assert not refused, hint + "\n".join(refused)


def test_the_scan_sees_a_refused_launch():
    text = "Run `uvx --from ~/.claude/magpie/vetted-ops vetted-op-grant add x:y` now.\n"
    [(_, command)] = _uv_dispatcher_commands(text)
    assert "agent-guard[vetted-ops-spelling]" in (agent_guard.dispatch(command) or "")


def test_the_scan_skips_elided_prose_and_passes_in_sandbox_launches():
    text = (
        "`uv run --project … vetted-op-read`\n```\nuvx --from ~/.claude/magpie/vetted-ops vetted-op-checks /wt /ws\n"
        "uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-grant plan --json\n```\n"
    )
    for _, command in _uv_dispatcher_commands(text):
        assert agent_guard.dispatch(command) is None
