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

"""Tests for the OpenHands ``--openhands`` agent-guard adapter."""

from __future__ import annotations

import io
import json
import sys

import pytest

import agent_guard


def _event(command: str, tool_name: str = "terminal") -> dict[str, object]:
    """The event OpenHands' ``PreToolUse`` hook receives on stdin."""
    return {
        "event_type": "PreToolUse",
        "tool_name": tool_name,
        "session_id": "s1",
        "working_dir": ".",
        "tool_input": {"command": command},
    }


def test_openhands_allows_safe_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_event("git status"))))
    rc = agent_guard.cli(["--openhands"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_openhands_denies_blocked_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps(_event("git commit --no-verify -m test"))),
    )
    rc = agent_guard.cli(["--openhands"])
    assert rc == agent_guard.DENY_EXIT
    data = json.loads(capsys.readouterr().out)
    assert data["decision"] == "deny"
    assert isinstance(data["reason"], str)
    assert data["reason"]


def test_openhands_ignores_other_tools(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    event = _event("git commit --no-verify -m test", tool_name="file_editor")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    rc = agent_guard.cli(["--openhands"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_openhands_fails_open_on_malformed_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("not-json"))
    assert agent_guard.cli(["--openhands"]) == agent_guard.ALLOW_EXIT
