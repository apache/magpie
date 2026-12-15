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

"""Tests for the Microsoft Freehand ``--freehand`` agent-guard adapter."""

from __future__ import annotations

import io
import json
import sys

import pytest

import agent_guard


def test_freehand_allows_safe_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"command": "git status", "cwd": "."})))
    rc = agent_guard.cli(["--freehand"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_freehand_denies_blocked_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"command": "git commit --no-verify -m test", "cwd": "."})),
    )
    rc = agent_guard.cli(["--freehand"])
    assert rc == agent_guard.DENY_EXIT
    assert capsys.readouterr().out.strip() != ""


def test_freehand_fails_open_on_malformed_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("not-json"))
    assert agent_guard.cli(["--freehand"]) == agent_guard.ALLOW_EXIT
