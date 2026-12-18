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

"""Standalone harness detection."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from setup_preflight import harness


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, None),
        ({"CLAUDECODE": "0"}, None),
        ({"CODEX_THREAD_ID": " ", "GROK_SESSION_ID": ""}, None),
        ({"CODEX_HOME": "/installed", "CODEX_COMPANION_SESSION_ID": "x", "MODEL": "claude"}, None),
        ({"CLAUDECODE": "1"}, "claude"),
        ({"CODEX_THREAD_ID": "abc"}, "codex"),
        ({"CODEX_SESSION_ID": "abc"}, "codex"),
        ({"CODEX_SANDBOX": "0", "COPILOT_CLI": "false", "PI_CODING_AGENT": "false"}, None),
        ({"CODEX_SESSION_ID": "abc", "CODEX_THREAD_ID": "xyz"}, "codex"),
        ({"COPILOT_CLI": "1"}, "copilot"),
        ({"ANTIGRAVITY_CONVERSATION_ID": "abc"}, "antigravity"),
        ({"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_TRAJECTORY_ID": "abc"}, "antigravity"),
        ({"ANTIGRAVITY_AGENT": "1"}, None),
        ({"ANTIGRAVITY_TRAJECTORY_ID": "abc"}, None),
        ({"GEMINI_CLI": "1"}, "gemini"),
        ({"JUNIE_SESSION_ID": "resume-option"}, None),
        ({"JUNIE_SESSION_ID": "resume-option", "AI_AGENT": "junie-cli", "CLAUDECODE": "1"}, "junie"),
        ({"OPENCODE": "1", "AGENT": "1", "AI_AGENT": "outer", "OPENCODE_SESSION_ID": "s"}, "opencode"),
        ({"OPENCODE": "1", "OPENCODE_SESSION_ID": "s", "CODEX_THREAD_ID": "t"}, None),
        ({"OPENCODE": "1", "CLAUDECODE": "1", "OPENCODE_SESSION_ID": "s"}, "opencode"),
        ({"OPENCODE_SESSION_ID": "stale"}, None),
        ({"AGENT": "1"}, None),
        ({"AGENT": "1", "AI_AGENT": "opencode"}, "opencode"),
        ({"CURSOR_TRACE_ID": "terminal"}, None),
        ({"CURSOR_EXTENSION_HOST_ROLE": "agent-exec"}, "cursor"),
        ({"CURSOR_AGENT": "1", "CURSOR_TRACE_ID": "abc"}, "cursor"),
        ({"CURSOR_AGENT": "0", "CURSOR_EXTENSION_HOST_ROLE": "terminal"}, None),
        ({"PI_CODING_AGENT": "true", "CLAUDECODE": "1"}, "pi"),
        ({"AI_AGENT": "pi", "PI_CODING_AGENT": "true", "CODEX_THREAD_ID": "t"}, "codex"),
        ({"GOOSE_PROVIDER": "example"}, None),
        ({"GOOSE_TERMINAL": "1"}, "goose"),
        ({"GOOSE_TERMINAL": "1", "AGENT": "goose", "CODEX_THREAD_ID": "t"}, None),
        ({"GOOSE_TERMINAL": "1", "AGENT": "not-goose"}, None),
        ({"GROK_SESSION_ID": "abc", "CLAUDECODE": "1"}, "grok"),
        ({"PI_SESSION_ID": "abc", "AGENT_SESSION_ID": "abc"}, "pi"),
        ({"CODEX_SANDBOX": "seatbelt", "CLAUDECODE": "1"}, "codex"),
        ({"CODEX_THREAD_ID": "abc", "COPILOT_CLI": "1", "CLAUDECODE": "1"}, None),
        ({"AI_AGENT": " codex "}, "codex"),
        ({"AGENT": "CLI-Unknown", "CLAUDECODE": "1"}, None),
        ({"AI_AGENT": "unsupported", "AGENT_SESSION_ID": "generic"}, None),
        ({"AI_AGENT": "Claude-Code", "AGENT": "claude"}, "claude"),
        ({"AI_AGENT": "github_copilot_vscode_agent"}, "copilot-vscode"),
        ({"AI_AGENT": "github_copilot_cloud_agent"}, "copilot-cloud"),
        ({"AI_AGENT": "github-copilot"}, "copilot"),
        ({"AI_AGENT": "copilot-cli"}, "copilot"),
        ({"AGENT": "goose", "CLAUDECODE": "1"}, "goose"),
        ({"AI_AGENT": "pi", "AGENT": "codex"}, None),
        ({"AI_AGENT": "codex", "PI_CODING_AGENT": "true"}, None),
        ({"AGENT": "unrecognized", "AI_AGENT": "codex"}, None),
        ({"AI_AGENT": " ", "AGENT": "kiro-cli"}, "kiro"),
        ({"AI_AGENT": "codex-extra"}, None),
    ],
)
def test_detection(env: dict[str, str], expected: str | None) -> None:
    assert harness.detect_harness(env) == expected


def test_supported_harnesses_round_trip_as_agent_names() -> None:
    for name in harness.SUPPORTED_HARNESSES:
        env = {"AI_AGENT": name}
        assert harness.detect_harness(env) == name
        assert harness.detect_harness(env, require_session=True) is None


@pytest.fixture
def cli(tmp_path: Path):
    """The marketplace copy must work alone, outside a checkout or configured home."""
    script = tmp_path / "harness.py"
    script.write_bytes(Path(harness.__file__).read_bytes())
    project = tmp_path / "first-run"
    project.mkdir()

    def run(*args: str, env: dict[str, str] | None = None, stdin: str = "") -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, "-I", script, *args],
            cwd=project,
            env={"HOME": str(project), **(env or {})},
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stderr == ""
        return json.loads(result.stdout)

    yield run
    assert not any(project.iterdir())


@pytest.mark.parametrize(
    ("env", "active", "confirmed"),
    [
        ({"AGENT": "goose", "GOOSE_TERMINAL": "1", "CLAUDECODE": "1"}, "goose", "goose"),
        ({"AGENT_SESSION_ID": "s", "CLAUDECODE": "1"}, "goose", "unknown"),
        ({"AI_AGENT": "codex"}, "codex", "unknown"),
        ({"AI_AGENT": "claude-code", "CLAUDECODE": "1"}, "claude", "claude"),
        ({"AI_AGENT": "claude-code", "CLAUDECODE": "1", "AGENT_SESSION_ID": "s"}, "claude", "unknown"),
    ],
)
def test_standalone_command(cli, env: dict[str, str], active: str, confirmed: str) -> None:
    assert cli(env=env) == {"harness": active}
    assert cli("--require-session", env=env) == {"harness": confirmed}


@pytest.mark.parametrize(
    ("status", "output", "expected"),
    [
        ("0", '{"harness":"codex"}', "codex"),
        ("1", '{"harness":"codex"}', "unknown"),
        ("0", "invalid", "unknown"),
        ("0", '{"harness":"codex"}\n{"harness":"pi"}', "unknown"),
        ("0", '{"harness":"pi","harness":"codex"}', "unknown"),
        ("0", '{"harness":"codex","thread_id":"private"}', "unknown"),
        ("0", '{"harness":"private"}', "unknown"),
        ("0", '{"harness":"codex"}' + " " * 16384, "unknown"),
        ("0", '{"harness":["codex"]}', "unknown"),
    ],
)
def test_validate_result(cli, status: str, output: str, expected: str) -> None:
    assert cli("--validate-result", status, stdin=output) == {"harness": expected}
