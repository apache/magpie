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

"""Codex native PreToolUse contract: block guards, defer ordinary approvals."""

import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

import agent_guard
from agent_guard.harnesses import codex


def event(command="git status", **extra):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, **extra}


def run(monkeypatch, capsys, payload):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    rc = agent_guard.cli(["--codex"])
    return rc, capsys.readouterr()


def test_deny_uses_native_schema_and_passes_cwd(monkeypatch, capsys):
    calls = []

    def guard(command, cwd=None, transcript_path=None, *, extra_vetted_read_roots=()):
        calls.append((command, cwd, transcript_path, set(extra_vetted_read_roots)))
        return "test denial"

    monkeypatch.setattr(codex, "codex_stable_roots", lambda: {"/stable/vetted-ops"})
    monkeypatch.setattr(agent_guard, "dispatch", guard)
    rc, out = run(monkeypatch, capsys, event("git push", cwd="/tmp/worktree"))
    # Codex's transcript is in its own format, so it is not passed on; its stable roots are.
    assert calls == [("git push", "/tmp/worktree", None, {"/stable/vetted-ops"})]
    assert rc == 0
    assert json.loads(out.out) == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "test denial",
        }
    }
    assert out.err == ""


@pytest.mark.parametrize(
    "payload",
    [
        event(),
        event(None),
        event([]),
        [],
        None,
        event(tool_name="apply_patch"),
        event(hook_event_name="PostToolUse"),
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "bad"},
    ],
)
def test_ordinary_and_unhandled_events_never_auto_approve(monkeypatch, capsys, payload):
    rc, out = run(monkeypatch, capsys, payload)
    assert (rc, out.out, out.err) == (0, "", "")


def test_invalid_json_is_silent(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("invalid"))
    assert agent_guard.cli(["--codex"]) == 0
    assert capsys.readouterr().out == ""


def _codex_route(route: str, monkeypatch, capsys, payload):
    """Run the payload through the `--codex` hook or the no-flag plugin hook (which needs Codex's fields)."""
    if route == "plugin" and isinstance(payload, dict):
        payload = {**payload, "turn_id": "t1", "model": "m"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    rc = agent_guard.cli(["--codex"] if route == "--codex" else [])
    return rc, capsys.readouterr()


@pytest.mark.parametrize("route", ["--codex", "plugin"])
@pytest.mark.parametrize(
    "payload",
    [
        event(None),
        event([]),
        event(tool_name="apply_patch"),
        event(hook_event_name="PostToolUse"),
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "bad"},
    ],
)
def test_both_codex_routes_skip_events_the_hook_does_not_handle(route, payload, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(codex, "evaluate", lambda *a, **k: calls.append(a) or "test denial")
    rc, out = _codex_route(route, monkeypatch, capsys, payload)
    assert calls == []
    assert (rc, out.out, out.err) == (0, "", "")


@pytest.mark.parametrize("route", ["--codex", "plugin"])
def test_both_codex_routes_evaluate_a_pretooluse_bash_command(route, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        codex,
        "evaluate",
        lambda command, *a, **k: calls.append(command) or SimpleNamespace(reason="test denial"),
    )
    rc, out = _codex_route(route, monkeypatch, capsys, event("git push"))
    assert calls == ["git push"]
    assert rc == 0
    assert json.loads(out.out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_real_guard_blocks_before_side_effect(tmp_path):
    marker = tmp_path / "should-not-exist"
    command = f"git commit --no-verify -m test; touch {marker}"
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--codex"],
        input=json.dumps(event(command, cwd=str(Path(__file__).resolve().parents[3]))),
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert not marker.exists()


def test_snapshot_hook_works_in_a_snapshot_adopter(
    tmp_path: Path, launcher_env: Callable[[dict[str, str]], dict[str, str]]
):
    """The snapshot registration loads the staged copy of the snapshot's version, from any subdirectory."""
    import shutil

    root = Path(__file__).resolve().parents[3]
    template = json.loads(
        (root / "plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json").read_text()
    )
    command = template["codex"]["hooks"][0]["command"]
    project = tmp_path / "project"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    (project / ".apache-magpie").mkdir()
    (project / ".apache-magpie/pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    home = tmp_path / "home"
    target = home / ".local/share/apache-magpie/codex/agent-guard/1.0.0/tools/agent-guard/src/agent_guard"
    shutil.copytree(Path(agent_guard.__file__).parent, target, ignore=shutil.ignore_patterns("__pycache__"))
    subdir = project / "subdir"
    subdir.mkdir()
    result = subprocess.run(
        command,
        shell=True,
        cwd=subdir,
        env=launcher_env({**os.environ, "HOME": str(home)}),
        input=json.dumps(event("git commit --no-verify -m test", cwd=str(project))),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
