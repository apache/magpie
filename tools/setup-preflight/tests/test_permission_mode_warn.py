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

"""The settings hook that warns while permissions are skipped, mods or not."""

import json
import os
import subprocess
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup"
HOOK = PLUGIN_ROOT / "hooks" / "permission-mode-warn.sh"
HOOKS_JSON = PLUGIN_ROOT / "hooks" / "hooks.json"


def run_hook(payload: str, parent_args: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    # `parent_args` stand in for the `claude` command line the hook runs
    # under: a parent shell carrying them, which the hook finds with `ps`.
    # The trailing `exit` keeps bash from exec-ing the child in its place.
    argv = (
        ["/bin/bash", "-c", '/bin/bash -p "$1"; exit $?', "claude", str(HOOK), *parent_args]
        if parent_args
        else ["/bin/bash", "-p", str(HOOK)]
    )
    return subprocess.run(argv, input=payload, capture_output=True, text=True, check=False)


def _ps_works() -> bool:
    """The agent's Bash sandbox refuses `ps` outright; the harness runs settings
    hooks outside it, and CI has no sandbox, so only the cases that need `ps`
    skip there."""
    try:
        return (
            subprocess.run(["ps", "-o", "pid=", "-p", str(os.getpid())], capture_output=True).returncode == 0
        )
    except OSError:
        return False


needs_ps = pytest.mark.skipif(not _ps_works(), reason="ps is not permitted here (agent sandbox)")


@pytest.mark.parametrize(
    "payload",
    [
        '{"hook_event_name":"UserPromptSubmit","permission_mode":"bypassPermissions","prompt":"hi"}',
        '{"hook_event_name": "SessionStart", "permission_mode" : "bypassPermissions"}',
    ],
)
def test_bypass_mode_prints_a_system_message(payload: str) -> None:
    result = run_hook(payload)
    assert result.returncode == 0
    out = json.loads(result.stdout)
    assert set(out) == {"systemMessage"}, "warn-only: no decision, no block, no context"
    assert out["systemMessage"].startswith("!!! PERMISSIONS SKIPPED")
    assert "https://magpie.apache.org/docs/quick-start/security" in out["systemMessage"]


@pytest.mark.parametrize(
    "payload",
    [
        '{"permission_mode":"default"}',
        '{"permission_mode":"auto"}',
        '{"permission_mode":"acceptEdits"}',
        '{"prompt":"my permission_mode is bypassPermissions"}',
        "{}",
        "",
        "not json",
    ],
)
def test_any_other_input_is_silent(payload: str) -> None:
    result = run_hook(payload)
    assert result.returncode == 0
    assert result.stdout == ""


def test_wired_on_session_start_and_every_prompt() -> None:
    hooks = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))["hooks"]
    for event in ("SessionStart", "UserPromptSubmit"):
        commands = [h["command"] for group in hooks[event] for h in group["hooks"]]
        assert '/bin/bash -p "${CLAUDE_PLUGIN_ROOT}/hooks/permission-mode-warn.sh"' in commands, event
    # No matcher on SessionStart: startup, resume and clear all warn.
    groups = [
        g for g in hooks["SessionStart"] if any("permission-mode-warn" in h["command"] for h in g["hooks"])
    ]
    assert all("matcher" not in g for g in groups)


@needs_ps
@pytest.mark.parametrize(
    "flags",
    [
        ("--dangerously-skip-permissions",),
        ("--permission-mode", "bypassPermissions"),
        ("--permission-mode=bypassPermissions",),
    ],
)
def test_session_start_without_the_field_reads_the_launch_flag(flags: tuple[str, ...]) -> None:
    result = run_hook('{"hook_event_name":"SessionStart","source":"startup"}', parent_args=flags)
    assert json.loads(result.stdout)["systemMessage"].startswith("!!! PERMISSIONS SKIPPED")


@needs_ps
def test_the_field_wins_over_the_launch_flag() -> None:
    # Started with the flag, then shift+tab out of bypass mode: the event says so.
    result = run_hook('{"permission_mode":"default"}', parent_args=("--dangerously-skip-permissions",))
    assert result.stdout == ""


@needs_ps
def test_no_field_and_no_flag_is_silent() -> None:
    result = run_hook('{"hook_event_name":"SessionStart"}', parent_args=("--permission-mode", "acceptEdits"))
    assert result.stdout == ""
