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
"""Tests for the Junie CLI PreToolUse adapter."""

import io
import json
from pathlib import Path

import pytest

import agent_guard


def _feed(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def _event(command: object = "git status", tool: str = "Bash") -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"command": command, "run_in_background": False, "timeout": 30},
    }


def _file_event(tool: str, file_path: object) -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": file_path},
    }


def test_denied_command_exits_2_with_reason_on_stderr_and_decision(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: "blocked by test")
    _feed(monkeypatch, _event("git push"))

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT == 2

    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"decision": "deny", "reason": "blocked by test"}
    assert captured.err == "blocked by test\n"


def test_allowed_command_is_silent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: None)
    _feed(monkeypatch, _event())

    assert agent_guard.junie_main() == agent_guard.ALLOW_EXIT

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
@pytest.mark.parametrize(
    "path",
    [
        ".aws/credentials",
        ".config/gcloud/configurations",
        ".azure/config",
        ".config/apache-magpie/cloud/aws/config",
        ".git-credentials",
        ".npmrc",
        ".pypirc",
        ".codex/auth.json",
        ".claude/.credentials.json",
        ".config/goose/secrets.yaml",
        ".gemini/antigravity-cli/antigravity-oauth-token-unified",
        ".gemini/antigravity-cli/antigravity-oauth-token-unified-session",
        ".gnupg/private-keys-v1.d/x",
        ".gnupg/openpgp-revocs.d/x.rev",
        ".gnupg/secring.gpg",
        ".config/git/credentials",
        ".local/share/uv/credentials/credentials.toml",
        ".cache/huggingface/token",
        ".ponymail-mcp/session.json",
        ".subversion/auth/svn.simple/0123456789abcdef",
    ],
)
def test_native_file_tool_denies_sensitive_home_paths(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    tool: str,
    path: str,
) -> None:
    home = tmp_path / "home"
    secret = home / path
    secret.parent.mkdir(parents=True)
    secret.write_text("test credential")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    _feed(monkeypatch, _file_event(tool, str(secret)))

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    captured = capsys.readouterr()
    assert json.loads(captured.out)["decision"] == "deny"
    assert "sensitive path" in captured.err


def test_native_file_tool_deny_escapes_a_lone_surrogate_in_the_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    _feed(
        monkeypatch,
        '{"hook_event_name": "PreToolUse", "tool_name": "Read", '
        f'"tool_input": {{"file_path": {json.dumps(str(home / ".ssh"))[:-1]}/id_\\udcff"}}}}',
    )

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    captured = capsys.readouterr()
    reason = json.loads(captured.out)["reason"]
    assert "id_\\udcff" in reason
    reason.encode("utf-8")  # no lone surrogate reaches the harness
    captured.err.encode("utf-8")


def test_native_edit_denies_project_junie_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target = tmp_path / "project" / ".junie" / "mcp" / "mcp.json"
    target.parent.mkdir(parents=True)
    _feed(monkeypatch, _file_event("Write", str(target)))

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "Junie configuration" in capsys.readouterr().err


def test_native_edit_resolves_relative_path_against_event_cwd(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _feed(
        monkeypatch,
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "cwd": str(tmp_path / "project"),
            "tool_input": {"file_path": ".junie/rules.md"},
        },
    )

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "Junie configuration" in capsys.readouterr().err


def test_native_write_denies_staged_guard_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    home = tmp_path / "home"
    target = home / ".local/share/apache-magpie/junie/agent-guard/v1/agent_guard/__init__.py"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    _feed(monkeypatch, _file_event("Write", str(target)))

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "Junie and Magpie user configuration" in capsys.readouterr().err


def test_native_read_denies_symlink_to_sensitive_home_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    home = tmp_path / "home"
    secret = home / ".ssh" / "id_test"
    secret.parent.mkdir(parents=True)
    secret.write_text("test key")
    link = tmp_path / "project" / "ordinary.txt"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(secret)
    except OSError as exc:
        pytest.skip(f"symlinks not supported on this platform: {exc}")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    _feed(monkeypatch, _file_event("Read", str(link)))

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "sensitive path" in capsys.readouterr().err


def test_apply_patch_denies_junie_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _feed(
        monkeypatch,
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "apply_patch",
            "cwd": str(tmp_path),
            "tool_input": {
                "patch": "*** Begin Patch\n*** Update File: .junie/rules.md\n@@\n-old\n+new\n*** End Patch"
            },
        },
    )

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "Junie configuration" in capsys.readouterr().err


def test_apply_patch_denies_move_into_junie_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _feed(
        monkeypatch,
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "apply_patch",
            "cwd": str(tmp_path),
            "tool_input": {
                "patch": "*** Begin Patch\n*** Update File: README.md\n*** Move to: .junie/rules.md\n@@\n-old\n+new\n*** End Patch"
            },
        },
    )

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert "Junie configuration" in capsys.readouterr().err


def test_native_file_tool_allows_ordinary_project_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target = tmp_path / "project" / "README.md"
    target.parent.mkdir(parents=True)
    _feed(monkeypatch, _file_event("Read", str(target)))

    assert agent_guard.junie_main() == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("tool", ["Glob", ["Bash"]])
def test_unsupported_tool_event_fails_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tool: object
) -> None:
    _feed(
        monkeypatch,
        {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {"pattern": "*.env"},
        },
    )

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT

    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


def test_cwd_is_forwarded_when_a_string(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: seen.append(cwd))
    event = _event()
    event["cwd"] = "/work"
    _feed(monkeypatch, event)

    agent_guard.junie_main()

    assert seen == ["/work"]


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "[]",
        _event(tool="Read"),
        {"tool_name": "Bash"},
        {"tool_name": "Bash", "tool_input": {"command": 5}},
    ],
)
def test_malformed_or_unrelated_input_fails_closed(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    def _boom(command: str, cwd: str | None = None) -> str:
        raise AssertionError("dispatch must not run")

    monkeypatch.setattr(agent_guard, "dispatch", _boom)
    _feed(monkeypatch, payload)

    assert agent_guard.junie_main() == agent_guard.DENY_EXIT


def test_cli_routes_junie_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: "no")
    _feed(monkeypatch, _event("git push"))

    assert agent_guard.cli(["--junie"]) == agent_guard.DENY_EXIT
