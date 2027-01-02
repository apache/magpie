# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/legal/release-policy.html
"""Every tool the docs hand the user for their own terminal has its own package cache.

Such a command runs outside the sandbox, and uv's default cache, `~/.cache/uv`,
is writable from inside it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_LAUNCH = re.compile(r"(?P<before>.*?)uvx --from ~/\.claude/magpie/security-tools/(?P<tool>[\w/-]+)")
# Started through a launcher that sets the cache; the pages only name its older spelling.
_LAUNCHER = {"cve-tool"}
_TESTS = re.compile(r"(^|/)tests/")


def _without_cache(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in _LAUNCH.finditer(line):
            tool = match["tool"].rsplit("/", 1)[-1]
            cache = f'UV_CACHE_DIR="$HOME/.local/share/apache-magpie/{tool}/uv-cache" '
            if tool not in _LAUNCHER and not match["before"].endswith(cache):
                found.append((number, match["tool"]))
    return found


def test_every_command_for_the_own_terminal_sets_its_cache():
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    missing = [
        f"{name}:{number}: {tool}"
        for name in out.split("\0")
        if name and not _TESTS.search(name) and (ROOT / name).is_file() and not (ROOT / name).is_symlink()
        for number, tool in _without_cache((ROOT / name).read_text(encoding="utf-8"))
    ]
    hint = 'put UV_CACHE_DIR="$HOME/.local/share/apache-magpie/<tool>/uv-cache" before uvx:\n'
    assert not missing, hint + "\n".join(missing)


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("uvx --from ~/.claude/magpie/security-tools/gmail/oauth-draft x", 1),
        ('UV_CACHE_DIR="$HOME/.cache/uv" uvx --from ~/.claude/magpie/security-tools/local-tracker x', 1),
        (
            (
                'UV_CACHE_DIR="$HOME/.local/share/apache-magpie/local-tracker/uv-cache" '
                "uvx --from ~/.claude/magpie/security-tools/local-tracker x"
            ),
            0,
        ),
        ("uvx --from ~/.claude/magpie/security-tools/cve-tool cve-tool which", 0),
    ],
)
def test_the_scan_sees_a_command_without_its_cache(line, found):
    assert len(_without_cache(line)) == found
