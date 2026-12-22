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

_VERSIONED_CLAUDE = "claude-code_2-1-354_agent"


def _session(name: str, **env: str):
    return env, {"harness": name, "source": "session"}


def _hint(name: str, **env: str):
    return env, {"harness": name, "source": "hint"}


def _unknown(source: str = "absent", **env: str):
    return env, {"harness": "unknown", "source": source}


def _conflict(*names: str, **env: str):
    return env, {"harness": "unknown", "source": "ambiguous", "candidates": list(names)}


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        # Session markers and weaker signals from the same tools.
        _session("codex", CODEX_THREAD_ID="abc"),
        _session("codex", CODEX_SESSION_ID="abc"),
        _session("codex", CODEX_SESSION_ID="abc", CODEX_THREAD_ID="xyz"),
        _hint("codex", CODEX_SANDBOX="seatbelt", CLAUDECODE="1"),
        _session("codex", AI_AGENT="pi", PI_CODING_AGENT="true", CODEX_THREAD_ID="t"),
        _session("codex", OMPCODE="1", CLAUDECODE="1", CODEX_THREAD_ID="t"),
        _session("codex", FREEHAND_SESSION="/tmp/session", CODEX_THREAD_ID="t"),
        _session("copilot", COPILOT_CLI="1"),
        _hint("copilot", COPILOT_AGENT_SESSION_ID="s"),
        _unknown("unsupported", AI_AGENT="github_copilot_app_agent", COPILOT_CLI="1"),
        _session("antigravity", ANTIGRAVITY_CONVERSATION_ID="abc"),
        _hint("antigravity", ANTIGRAVITY_AGENT="1", ANTIGRAVITY_TRAJECTORY_ID="abc"),
        _session("gemini", GEMINI_SESSION_ID="s"),
        _session("gemini", GEMINI_CLI="1", GEMINI_CLI_IN_SHELL="1"),
        _hint("gemini", GEMINI_CLI="1"),
        _session("opencode", OPENCODE="1", AGENT="1", AI_AGENT="outer", OPENCODE_SESSION_ID="s"),
        _session("opencode", OPENCODE="1", CLAUDECODE="1", OPENCODE_SESSION_ID="s"),
        _session("opencode", OPENCODE="1", OPENCODE_SESSION_ID="s", AI_AGENT=_VERSIONED_CLAUDE),
        _hint("cursor", CURSOR_EXTENSION_HOST_ROLE="agent-exec"),
        _hint("cursor", CURSOR_AGENT="1", CURSOR_TRACE_ID="abc"),
        _session("grok", GROK_SESSION_ID="abc", CURSOR_AGENT="1"),
        _session("pi", PI_SESSION_ID="abc", AGENT_SESSION_ID="abc"),
        _session("goose", AGENT="goose", GOOSE_TERMINAL="1", CLAUDECODE="1"),
        # Claude markers can be inherited by another harness.
        _session("claude", AI_AGENT="claude-code", CLAUDECODE="1"),
        _session("claude", CLAUDE_CODE_SESSION_ID="s", CLAUDECODE="1", KIRO_SESSION_ID="parent"),
        _conflict("claude", "kiro", AI_AGENT=_VERSIONED_CLAUDE, CLAUDECODE="1", KIRO_SESSION_ID="k"),
        _conflict("claude", "codex", CLAUDE_CODE_SESSION_ID="s", CLAUDECODE="1", CODEX_THREAD_ID="t"),
        # Names, aliases and other hints without a confirmed session.
        *(_hint(name, AI_AGENT=name) for name in harness.SUPPORTED_HARNESSES),
        *(_hint(name, AI_AGENT=f"{name}_1-2-3_agent") for name in harness.SUPPORTED_HARNESSES),
        _hint("codex", AI_AGENT=" codex "),
        _hint("claude", AI_AGENT="Claude-Code", AGENT="claude"),
        _hint("claude", AI_AGENT=_VERSIONED_CLAUDE),
        _hint("claude", AI_AGENT=_VERSIONED_CLAUDE, CLAUDECODE="1", AGENT_SESSION_ID="s"),
        _hint("goose", CLAUDE_CODE_SESSION_ID="c", CLAUDECODE="1", AGENT_SESSION_ID="s"),
        _hint("copilot-vscode", AI_AGENT="github_copilot_vscode_agent", COPILOT_AGENT="1"),
        _hint("copilot-cloud", AI_AGENT="github_copilot_cloud_agent", COPILOT_CLI="1"),
        _hint("copilot", AI_AGENT="github-copilot"),
        _hint("copilot", AI_AGENT="github-copilot-cli"),
        _hint("copilot", AI_AGENT="copilot-cli"),
        _hint("freehand", FREEHAND_SESSION="custom-session"),
        _hint("goose", AGENT="goose", CLAUDECODE="1"),
        _hint("goose", GOOSE_TERMINAL="1"),
        _hint("junie", JUNIE_SESSION_ID="resume-option", AI_AGENT="junie-cli", CLAUDECODE="1"),
        _hint("kiro", AI_AGENT=" ", AGENT="kiro-cli"),
        _hint("kiro", KIRO_SESSION_ID="parent"),
        _hint("opencode", AGENT="1", AI_AGENT="opencode"),
        _hint("pi", PI_CODING_AGENT="true", CLAUDECODE="1"),
        # Inactive, incomplete or unrelated markers.
        _unknown(),
        _unknown(CLAUDECODE="1"),
        _unknown(CLAUDE_CODE_SESSION_ID="compat"),
        _unknown(CODEX_THREAD_ID=" ", GROK_SESSION_ID=""),
        _unknown(CODEX_HOME="/installed", CODEX_COMPANION_SESSION_ID="x", MODEL="claude"),
        _unknown(CODEX_SANDBOX="0", COPILOT_CLI="true", PI_CODING_AGENT="false"),
        _unknown(ANTIGRAVITY_AGENT="1"),
        _unknown(ANTIGRAVITY_TRAJECTORY_ID="abc"),
        _unknown(FREEHAND_HOME="/home/test"),
        *(_unknown(FREEHAND_SESSION=flag) for flag in ("1", "off", " ")),
        _unknown(JUNIE_SESSION_ID="resume-option"),
        _unknown(OPENCODE_SESSION_ID="stale"),
        _unknown(AGENT="1"),
        _unknown(CURSOR_TRACE_ID="terminal"),
        _unknown(CURSOR_AGENT="0", CURSOR_EXTENSION_HOST_ROLE="terminal"),
        _unknown(GOOSE_PROVIDER="example"),
        # Unsupported names and malformed version suffixes.
        _unknown("unsupported", AGENT="CLI-Unknown", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="unsupported", AGENT_SESSION_ID="generic"),
        _unknown("unsupported", AI_AGENT="codex-extra"),
        _unknown("unsupported", AI_AGENT="pine_1-2-3_agent"),
        _unknown("unsupported", AI_AGENT="claude-code_junk", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="claude-code_2-1-354_agent_extra"),
        _unknown("unsupported", AI_AGENT="\N{KELVIN SIGN}iro", CLAUDECODE="1"),
        _unknown("unsupported", AGENT="\N{KELVIN SIGN}iro", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="pi_" + "1" * 52 + "-2-3_agent"),  # 65 characters
        _unknown("unsupported", AGENT="pi_1-2-3_agent"),
        # Competing sessions or hints.
        _conflict("codex", "opencode", OPENCODE="1", OPENCODE_SESSION_ID="s", CODEX_THREAD_ID="t"),
        _conflict("codex", "copilot", CODEX_THREAD_ID="abc", COPILOT_CLI="1", CLAUDECODE="1"),
        _conflict("codex", "goose", GOOSE_TERMINAL="1", AGENT="goose", CODEX_THREAD_ID="t"),
        _unknown("unsupported", GOOSE_TERMINAL="1", AGENT="not-goose"),
        _conflict("codex", "pi", AI_AGENT="pi", AGENT="codex"),
        _conflict("codex", "pi", AI_AGENT="codex", PI_CODING_AGENT="true"),
        _conflict("codex", "freehand", AI_AGENT="codex", FREEHAND_SESSION="/tmp/session"),
        _unknown("unsupported", AGENT="unrecognized", AI_AGENT="codex"),
        # Oh My Pi can also set Pi and Claude markers.
        _unknown("unsupported", OMPCODE="1", PI_SESSION_ID="s", CODEX_THREAD_ID="t"),
        _unknown("unsupported", OMPCODE="1", CLAUDECODE="1", AI_AGENT=_VERSIONED_CLAUDE),
        _unknown("unsupported", OMPCODE="1", CLAUDECODE="1", PI_SESSION_ID="s"),
    ],
    ids=lambda data: data.get("source") or "+".join(f"{k}={v!r}" for k, v in data.items()) or "empty",
)
def test_detection(env: dict[str, str], expected: dict[str, object]) -> None:
    assert harness.session_detection(env).report() == expected
    assert harness.detect_harness(env, require_session=True) == (
        expected["harness"] if expected["source"] == "session" else None
    )
    assert harness.validate_result(0, json.dumps(expected).encode()) == expected


_INVALID = {"harness": "unknown", "source": "invalid"}


@pytest.mark.parametrize(
    "output",
    [
        b"invalid",
        b'{"harness":"codex"}',
        b'{"harness":"pi","harness":"codex","source":"session"}',
        b'{"harness":"codex","source":"session","thread_id":"private"}',
        b'{"harness":"private","source":"session"}',
        b'{"harness":["codex"],"source":"hint"}',
        b'{"harness":"unknown","source":"session"}',
        b'{"harness":"codex","source":"hint","candidates":["codex","pi"]}',
        b'{"harness":"unknown","source":"ambiguous"}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi","codex"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi","pi"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["codex","private"]}',
    ],
)
def test_reject_invalid_report(output: bytes) -> None:
    assert harness.validate_result(0, output) == _INVALID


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


def test_standalone_command(cli) -> None:
    session = {"AI_AGENT": _VERSIONED_CLAUDE, "CLAUDECODE": "1"}
    hint = {"FREEHAND_SESSION": "/tmp/session"}
    claude = {"harness": "claude", "source": "session"}
    assert cli(env=session) == claude
    assert cli("--require-session", env=session) == claude
    assert cli(env=hint) == {"harness": "freehand", "source": "hint"}
    assert cli("--require-session", env=hint) == {"harness": "unknown", "source": "hint"}
    conflict = {"harness": "unknown", "source": "ambiguous", "candidates": ["codex", "pi"]}
    assert cli(env={"PI_SESSION_ID": "p", "CODEX_THREAD_ID": "c"}) == conflict


def test_validate_result_command(cli) -> None:
    report = '{"harness":"freehand","source":"hint"}'
    assert cli("--validate-result", "0", stdin=report) == json.loads(report)
    assert cli("--validate-result", "1", stdin=report) == _INVALID
    assert cli("--validate-result", "0", stdin=f"{report}\n{report}") == _INVALID
    assert cli("--validate-result", "0", stdin=report + " " * 16384) == _INVALID
