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

"""Active harness detection and the standalone JSON command."""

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
def test_standalone_command(tmp_path: Path, env: dict[str, str], active: str, confirmed: str) -> None:
    # The framework copy on a marketplace install carries this file alone.
    script = tmp_path / "harness.py"
    script.write_bytes(Path(harness.__file__).read_bytes())
    project = tmp_path / "first-run"
    project.mkdir()
    for args, expected in [([], active), (["--require-session"], confirmed)]:
        result = subprocess.run(
            [sys.executable, "-I", str(script), *args],
            env={**env, "HOME": str(project)},
            cwd=project,
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stderr == ""
        assert json.loads(result.stdout) == {"harness": expected}
    assert not list(project.iterdir())


def _command(*args: str, env: dict[str, str] | None = None, stdin: str = "") -> dict[str, object]:
    result = subprocess.run(
        [sys.executable, "-I", harness.__file__, *args],
        env=env or {},
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stderr == ""
    return json.loads(result.stdout)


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
def test_validate_result(status: str, output: str, expected: str) -> None:
    assert _command("--validate-result", status, stdin=output) == {"harness": expected}


@pytest.mark.parametrize(("active", "targets"), [("codex", None), ("codex", []), ("unknown", ["universal"])])
def test_validate_project_report(active: str, targets: list[str] | None) -> None:
    report = {"harness": active, "supported_harnesses": ["claude", "codex"], "registered_targets": targets}
    assert _command("--validate-result", "0", "--project-root", ".", stdin=json.dumps(report)) == report


@pytest.mark.parametrize(
    "output",
    [
        {"harness": "codex", "registered_targets": []},
        {"harness": "unknown", "supported_harnesses": [], "registered_targets": []},
        {"harness": "codex", "supported_harnesses": ["codex"], "registered_targets": ["github"]},
        {"harness": "codex", "supported_harnesses": ["pi"], "registered_targets": []},
        {"harness": "codex", "supported_harnesses": ["codex", "private"], "registered_targets": []},
        {"harness": "codex", "supported_harnesses": ["codex"], "registered_targets": ["codex"]},
    ],
)
def test_invalid_project_report_discards_every_field(output: dict[str, object]) -> None:
    assert _command("--validate-result", "0", "--project-root", ".", stdin=json.dumps(output)) == {
        "harness": "unknown"
    }


@pytest.mark.parametrize(
    ("env", "args", "target", "action", "live"),
    [
        ({}, [], None, "ask", False),
        ({"AI_AGENT": "junie-cli"}, [], "junie", "verify", False),
        ({"CLAUDECODE": "1"}, [], "claude", "verify", True),
        ({"COPILOT_CLI": "1"}, ["--target", "copilot-cli"], "copilot", "verify", True),
        ({}, ["--target", "goose"], "goose", "verify", False),
        ({"CODEX_THREAD_ID": "s"}, ["--target", "goose"], "goose", "verify", False),
        ({"CODEX_THREAD_ID": "s", "PI_SESSION_ID": "t"}, ["--target", "pi"], "pi", "verify", False),
        ({"GEMINI_CLI": "1"}, [], "gemini", "unsupported", False),
        ({"CODEX_THREAD_ID": "s"}, ["--target", "other"], None, "unsupported", False),
    ],
)
def test_verify_route(
    env: dict[str, str], args: list[str], target: str | None, action: str, live: bool
) -> None:
    assert _command("--route", "verify", *args, env=env) == {
        "target": target,
        "action": action,
        "guide": f"runtime-routing.md#{target}" if action == "verify" else None,
        "live_checks": live,
    }


def test_verification_guides_match_runtime_sections() -> None:
    guide = Path(harness.__file__).resolve().parents[2] / "isolated-setup-verify" / "runtime-routing.md"
    sections = {line[3:] for line in guide.read_text(encoding="utf-8").splitlines() if line.startswith("## ")}
    assert set(harness.VERIFY_GUIDES) == sections
    assert sections <= set(harness.SUPPORTED_HARNESSES)


@pytest.mark.parametrize(
    ("env", "args", "target", "action", "matches", "listing"),
    [
        ({"AI_AGENT": "codex"}, [], None, "ask", False, False),
        ({"CODEX_THREAD_ID": "s", "PI_SESSION_ID": "t"}, [], None, "ask", False, False),
        ({}, ["--target", "codex"], "codex", "inspect", False, False),
        ({}, ["--target", "microsoft/apm"], "microsoft/apm", "inspect", False, False),
        ({"GEMINI_CLI": "1"}, [], "gemini", "unsupported", True, False),
        ({}, ["--target", "windsurf"], "windsurf", "inspect", False, False),
        ({"CODEX_THREAD_ID": "s"}, ["--target", "goose"], "goose", "inspect", False, False),
        ({"CODEX_THREAD_ID": "s"}, ["--target", "other"], None, "unsupported", False, False),
        ({"CLAUDECODE": "1"}, [], "claude", "inspect", True, False),
        ({"CODEX_THREAD_ID": "s"}, ["--target", "codex"], "codex", "inspect", True, True),
        ({"ANTIGRAVITY_CONVERSATION_ID": "s"}, [], "antigravity", "inspect", True, True),
        ({"PI_SESSION_ID": "s"}, [], "pi", "inspect", True, True),
        ({"GOOSE_TERMINAL": "1", "AGENT": "goose"}, [], "goose", "inspect", True, True),
    ],
)
def test_install_route(
    env: dict[str, str], args: list[str], target: str | None, action: str, matches: bool, listing: bool
) -> None:
    assert _command("--route", "install", *args, env=env) == {
        "target": target,
        "action": action,
        "session_matches": matches,
        "run_listing": listing,
    }


@pytest.mark.parametrize("operation", ["verify", "install"])
def test_route_does_not_accept_a_session_from_stdin(operation: str) -> None:
    assert _command("--route", operation, stdin='{"harness":"codex"}')["action"] == "ask"


@pytest.mark.parametrize("args", [["--validate-result", "0"], ["--project-root", "."], ["--require-session"]])
def test_route_rejects_detection_options(args: list[str]) -> None:
    result = subprocess.run(
        [sys.executable, "-I", harness.__file__, "--route", "verify", *args],
        env={},
        input='{"harness":"codex"}',
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert not result.stdout
