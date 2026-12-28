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

"""Tests for Grok Build's PreToolUse adapter."""

import io
import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

import agent_guard


def _feed(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


# Captured verbatim from Grok Build 1.0.46 (2765805b9442) on 2026-10-08.
# Trigger: "Run pwd in the terminal and tell me the output."
# No payload fields were normalized or reconstructed.
_REAL_PRE_TOOL_USE = r"""{"hookEventName":"pre_tool_use","sessionId":"01a11c20-860b-7ea1-b883-16fdf069a238","cwd":"/private/tmp/magpie-grok-hook-capture","workspaceRoot":"/private/tmp/magpie-grok-hook-capture/","timestamp":"2026-10-08T15:27:41.895713+00:00","transcriptPath":"/Users/kavyakatal/.grok/sessions/%2Fprivate%2Ftmp%2Fmagpie-grok-hook-capture/01a11c20-860b-7ea1-b883-16fdf069a238/updates.jsonl","permissionMode":"default","toolName":"run_terminal_command","toolUseId":"call-7804e01f-ea34-41f2-999f-93ec4bd87d88-0","toolInput":{"command":"pwd","description":"Print the current working directory"},"toolInputTruncated":false,"hook_event_name":"PreToolUse","session_id":"01a11c20-860b-7ea1-b883-16fdf069a238","transcript_path":"/Users/kavyakatal/.grok/sessions/%2Fprivate%2Ftmp%2Fmagpie-grok-hook-capture/01a11c20-860b-7ea1-b883-16fdf069a238/updates.jsonl","permission_mode":"default","tool_name":"run_terminal_command","tool_input":{"command":"pwd","description":"Print the current working directory"},"tool_use_id":"call-7804e01f-ea34-41f2-999f-93ec4bd87d88-0"}"""


# Captured verbatim from Grok Build 1.0.106 (f5c6f2a85b5a) on 2026-12-28.
# Trigger: "use your monitor tool to run `echo monitor-probe`".
# `monitor` runs a shell command in the background; Grok does not map the
# Claude Code matcher `Monitor` to it, so the hooks name it as `monitor`.
_REAL_MONITOR_PRE_TOOL_USE = r"""{"hookEventName":"pre_tool_use","sessionId":"01a2bd61-4d4a-76e2-97c6-178ed539e072","cwd":"/Users/Shared/magpie-grok-home2/code/ws","workspaceRoot":"/Users/Shared/magpie-grok-home2/code/ws","timestamp":"2026-12-28T16:00:14.788290+00:00","transcriptPath":"/Users/Shared/magpie-grok-home2/.grok/sessions/%2FUsers%2FShared%2Fmagpie-grok-home2%2Fcode%2Fws/01a2bd61-4d4a-76e2-97c6-178ed539e072/updates.jsonl","permissionMode":"bypassPermissions","toolName":"monitor","toolUseId":"call_794f8396a45f4fe2a5e71eaf","toolInput":{"command":"echo monitor-probe","description":"Run the second requested probe: echo monitor-probe."},"toolInputTruncated":false,"hook_event_name":"PreToolUse","session_id":"01a2bd61-4d4a-76e2-97c6-178ed539e072","transcript_path":"/Users/Shared/magpie-grok-home2/.grok/sessions/%2FUsers%2FShared%2Fmagpie-grok-home2%2Fcode%2Fws/01a2bd61-4d4a-76e2-97c6-178ed539e072/updates.jsonl","permission_mode":"bypassPermissions","tool_name":"monitor","tool_input":{"command":"echo monitor-probe","description":"Run the second requested probe: echo monitor-probe."},"tool_use_id":"call_794f8396a45f4fe2a5e71eaf"}"""


def _captured_event(
    *,
    command: str = "pwd",
    cwd: object = "/private/tmp/magpie-grok-hook-capture",
    raw: str = _REAL_PRE_TOOL_USE,
) -> dict[str, object]:
    """Return a captured event (``run_terminal_command`` by default) with only test-specific command/cwd changes."""
    event = json.loads(raw)
    event["toolInput"]["command"] = command
    if cwd is None:
        event.pop("cwd", None)
    else:
        event["cwd"] = cwd
    return event


def test_denied_command_emits_exact_grok_decision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        agent_guard,
        "dispatch",
        lambda command, cwd=None, *_, **__: "blocked by test",
    )
    _feed(monkeypatch, _captured_event(command="git push"))

    assert agent_guard.grok_main() == agent_guard.DENY_EXIT

    captured = capsys.readouterr()
    assert captured.out == '{"decision": "deny", "reason": "blocked by test"}\n'
    assert captured.err == ""


def test_allowed_command_emits_exact_grok_decision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: None)
    _feed(monkeypatch, _captured_event(command="git status"))

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_real_captured_pre_tool_use_payload_reaches_dispatch(monkeypatch):
    """The verbatim Grok 1.0.46 capture reaches the shared dispatcher unchanged."""
    seen = []

    def fake_dispatch(command, cwd=None, *_, **__):
        seen.append((command, cwd))
        return None

    monkeypatch.setattr("agent_guard.dispatch", fake_dispatch)
    _feed(monkeypatch, _REAL_PRE_TOOL_USE)

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT
    assert seen == [
        ("pwd", "/private/tmp/magpie-grok-hook-capture"),
    ]


def test_captured_shell_tool_reaches_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str | None]] = []

    def fake_dispatch(command: str, cwd: str | None = None, *_: object, **__: object) -> str | None:
        seen.append((command, cwd))
        return None

    monkeypatch.setattr(agent_guard, "dispatch", fake_dispatch)
    _feed(
        monkeypatch,
        _captured_event(command="git status", cwd="/repo"),
    )

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT
    assert seen == [("git status", "/repo")]


def test_real_captured_monitor_payload_reaches_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The verbatim Grok 1.0.106 `monitor` capture is checked like a terminal command."""
    seen: list[tuple[str, str | None]] = []

    def fake_dispatch(command: str, cwd: str | None = None, *_: object, **__: object) -> str | None:
        seen.append((command, cwd))
        return None

    monkeypatch.setattr(agent_guard, "dispatch", fake_dispatch)
    _feed(monkeypatch, _REAL_MONITOR_PRE_TOOL_USE)

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT
    assert seen == [("echo monitor-probe", "/Users/Shared/magpie-grok-home2/code/ws")]


def test_monitor_command_is_denied_with_grok_decision(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_root = Path(agent_guard.__file__).resolve().parents[4]
    _feed(
        monkeypatch,
        _captured_event(
            command="git commit --no-verify -m x", cwd=str(repo_root), raw=_REAL_MONITOR_PRE_TOOL_USE
        ),
    )

    assert agent_guard.grok_main() == agent_guard.DENY_EXIT

    response = json.loads(capsys.readouterr().out)
    assert response["decision"] == "deny"
    assert "agent-guard[no-verify]" in response["reason"]


@pytest.mark.parametrize("cwd", [None, [], 42])
def test_invalid_or_missing_cwd_forwards_none(
    monkeypatch: pytest.MonkeyPatch,
    cwd: object,
) -> None:
    seen: list[str | None] = []

    def fake_dispatch(command: str, cwd: str | None = None, *_: object, **__: object) -> str | None:
        seen.append(cwd)
        return None

    monkeypatch.setattr(agent_guard, "dispatch", fake_dispatch)

    event = _captured_event(command="git status", cwd=cwd)

    _feed(monkeypatch, event)

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT
    assert seen == [None]


@pytest.mark.parametrize(
    "payload",
    [
        "not JSON",
        "[]",
        "null",
        json.dumps(
            {
                "toolName": "read_file",
                "toolInput": {"path": "README.md"},
            }
        ),
        json.dumps({"toolName": "run_terminal_command"}),
        json.dumps(
            {
                "toolName": "run_terminal_command",
                "toolInput": [],
            }
        ),
        json.dumps(
            {
                "toolName": "run_terminal_command",
                "toolInput": {},
            }
        ),
        json.dumps(
            {
                "toolName": "run_terminal_command",
                "toolInput": {"command": None},
            }
        ),
        json.dumps(
            {
                "toolName": "run_terminal_command",
                "toolInput": {"command": 42},
            }
        ),
    ],
)
def test_irrelevant_or_malformed_event_fails_open_silently(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    payload: str,
) -> None:
    def unexpected_dispatch(*args: object) -> None:
        pytest.fail("Malformed or irrelevant Grok event reached dispatch")

    monkeypatch.setattr(agent_guard, "dispatch", unexpected_dispatch)
    _feed(monkeypatch, payload)

    assert agent_guard.grok_main() == agent_guard.ALLOW_EXIT
    assert capsys.readouterr() == ("", "")


def test_cli_routes_grok_flag_to_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent_guard, "grok_main", lambda: 37)

    assert agent_guard.cli(["--grok"]) == 37


def test_default_invocation_routes_real_grok_payload_by_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _feed(monkeypatch, _REAL_PRE_TOOL_USE)
    monkeypatch.setattr(agent_guard, "grok_event", lambda event: 41)
    monkeypatch.setattr(
        agent_guard,
        "claude_event",
        lambda event: pytest.fail("Grok payload must not route to Claude"),
    )

    assert agent_guard.cli([]) == 41


def test_default_invocation_routes_real_grok_monitor_payload_by_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plugin hook runs without --grok: a `monitor` call must still reach the Grok adapter."""
    _feed(monkeypatch, _REAL_MONITOR_PRE_TOOL_USE)
    monkeypatch.setattr(agent_guard, "grok_event", lambda event: 47)
    monkeypatch.setattr(
        agent_guard,
        "claude_event",
        lambda event: pytest.fail("Grok monitor payload must not route to Claude"),
    )

    assert agent_guard.cli([]) == 47


def test_default_invocation_routes_claude_payload_by_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _feed(
        monkeypatch,
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
    )
    monkeypatch.setenv("GROK_HOOK_EVENT", "pre_tool_use")
    monkeypatch.setattr(agent_guard, "claude_event", lambda event: 43)
    monkeypatch.setattr(
        agent_guard,
        "grok_event",
        lambda event: pytest.fail("Inherited GROK_HOOK_EVENT must not reroute a Claude payload"),
    )

    assert agent_guard.cli([]) == 43


def test_snapshot_hook_template_covers_grok_monitor() -> None:
    """A snapshot install registers the same Grok matcher as a framework checkout."""
    repo_root = Path(agent_guard.__file__).resolve().parents[4]
    template = repo_root / "plugins" / "magpie-setup" / "templates" / "snapshot-agent-guard-hooks.json"

    assert json.loads(template.read_text())["grok"]["matcher"] == "Bash|monitor"


GROK_SHELL_EVENTS = pytest.mark.parametrize(
    "raw", [_REAL_PRE_TOOL_USE, _REAL_MONITOR_PRE_TOOL_USE], ids=["run_terminal_command", "monitor"]
)


@GROK_SHELL_EVENTS
def test_project_hook_template_runs_grok_adapter_end_to_end(
    raw: str, launcher_env: Callable[[dict[str, str]], dict[str, str]], tmp_path: Path
) -> None:
    """The setup template must invoke this adapter, from the staged engine, not the tool command."""
    repo_root = Path(agent_guard.__file__).resolve().parents[4]
    hook_file = repo_root / "plugins" / "magpie-setup" / "templates" / "grok-agent-guard-hook.json"

    config = json.loads(hook_file.read_text())
    groups = config["hooks"]["PreToolUse"]

    assert len(groups) == 1
    # Grok maps `Bash` to `run_terminal_command`, but not `Monitor` to `monitor`
    assert groups[0]["matcher"] == "Bash|monitor"

    handlers = groups[0]["hooks"]
    assert len(handlers) == 1

    handler = handlers[0]
    assert handler["type"] == "command"
    assert handler["timeout"] == 30
    assert '"$HOME/.local/bin/magpie-python" -m agent_guard --grok); rc=$?' in handler["command"]
    assert "GROK_WORKSPACE_ROOT" not in handler["command"]
    assert 'exec "$HOME' not in handler["command"]

    home = tmp_path / "home"
    home.mkdir()
    subprocess.run(
        ["/bin/sh", str(repo_root / "tools" / "agent-guard" / "stage-engine.sh"), "grok"],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        check=True,
    )

    event = _captured_event(
        command="git commit -m 'x\\n\\nCo-Authored-By: A <a@b.c>'",
        cwd=str(repo_root),
        raw=raw,
    )

    result = subprocess.run(
        handler["command"],
        shell=True,
        cwd=repo_root,
        env=launcher_env({**os.environ, "HOME": str(home), "GROK_WORKSPACE_ROOT": str(repo_root)}),
        input=json.dumps(event),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == agent_guard.DENY_EXIT
    assert result.stderr == ""

    response = json.loads(result.stdout)
    assert response["decision"] == "deny"
    assert "commit-trailer" in response["reason"]


@GROK_SHELL_EVENTS
def test_marketplace_plugin_hook_denies_through_each_grok_shell_tool(
    raw: str, launcher_env: Callable[[dict[str, str]], dict[str, str]]
) -> None:
    """The plugin entry Grok selects for the tool runs the Grok adapter and denies.

    Grok matches a matcher against the whole tool name and reads `Bash` as `run_terminal_command`.
    """
    repo_root = Path(agent_guard.__file__).resolve().parents[4]
    plugin = repo_root / "plugins" / "magpie-agent-guard"
    groups = json.loads((plugin / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"]
    event = _captured_event(command="git commit --no-verify -m x", cwd=str(repo_root), raw=raw)
    names = {"Bash"} if event["toolName"] == "run_terminal_command" else {event["toolName"]}
    selected = [group for group in groups if any(re.fullmatch(group["matcher"], name) for name in names)]
    assert len(selected) == 1

    result = subprocess.run(
        selected[0]["hooks"][0]["command"],
        shell=True,
        cwd=repo_root,
        env=launcher_env({**os.environ, "GROK_PLUGIN_ROOT": str(plugin)}),
        input=json.dumps(event),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == agent_guard.DENY_EXIT, result.stderr
    response = json.loads(result.stdout)
    assert response["decision"] == "deny"
    assert "agent-guard[no-verify]" in response["reason"]
