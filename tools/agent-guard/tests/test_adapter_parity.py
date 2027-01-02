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

"""Pin every adapter's verdicts as the safety net for later steps of #2639."""

import io
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

import agent_guard
from agent_guard.harnesses import shell

CORE_DENY = "git commit -m 'x\n\nCo-Authored-By: A <a@b.c>'"
CHECKOUT_LAUNCH = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller x viewer"
PLAIN = "git status"
COMMANDS = {
    "core-deny": CORE_DENY,
    "checkout-launch": CHECKOUT_LAUNCH,
    "plain": PLAIN,
}


@dataclass(frozen=True)
class Outcome:
    returncode: int | None
    stdout: str
    stderr: str
    exec_argv: tuple[str, ...] | None = None


Invoke = Callable[[str, pytest.MonkeyPatch, pytest.CaptureFixture[str]], Outcome]
Normalised = tuple[str, str]
Normalise = Callable[[Outcome, str], Normalised]


@dataclass(frozen=True)
class Adapter:
    invoke: Invoke
    normalise: Normalise
    expected: dict[str, Normalised]


def _raw(outcome: Outcome) -> str:
    return (
        f"returncode={outcome.returncode!r}, stdout={outcome.stdout!r}, "
        f"stderr={outcome.stderr!r}, exec_argv={outcome.exec_argv!r}"
    )


def _unrecognised(adapter: str, outcome: Outcome) -> BaseException:
    return pytest.fail.Exception(f"unrecognised {adapter} output: {_raw(outcome)}")


def _feed(monkeypatch: pytest.MonkeyPatch, event: object) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))


def _claude_event(command: str) -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": os.getcwd(),
    }


def _codex_plugin_event(command: str) -> dict[str, object]:
    # Codex adds `turn_id` and `model`; only a no-flag plugin hook sees them without `--codex`.
    return {**_claude_event(command), "turn_id": "t1", "model": "m"}


def _claude_with_model_event(command: str) -> dict[str, object]:
    return {**_claude_event(command), "model": "m"}


def _claude_with_turn_id_event(command: str) -> dict[str, object]:
    return {**_claude_event(command), "turn_id": "t1"}


def _opencode_event(command: str) -> dict[str, str]:
    return {"command": command, "cwd": os.getcwd()}


def _kiro_event(command: str) -> dict[str, object]:
    return {
        "hook_event_name": "preToolUse",
        "tool_name": "execute_bash",
        "tool_input": {"command": command},
        "cwd": os.getcwd(),
    }


def _antigravity_event(command: str) -> dict[str, object]:
    return {
        "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
        "workspacePaths": [os.getcwd()],
    }


def _grok_event(command: str) -> dict[str, object]:
    return {
        "toolName": "run_terminal_command",
        "toolInput": {"command": command},
        "cwd": os.getcwd(),
    }


def _invoke_json(
    flag: str | None,
    event_factory: Callable[[str], object],
) -> Invoke:
    def invoke(
        command: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> Outcome:
        _feed(monkeypatch, event_factory(command))
        returncode = agent_guard.cli([] if flag is None else [flag])
        captured = capsys.readouterr()
        return Outcome(returncode, captured.out, captured.err)

    return invoke


def _invoke_argv(flag: str) -> Invoke:
    def invoke(
        command: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> Outcome:
        argv = shlex.split(command)
        exec_argv: list[tuple[str, ...]] = []

        class ExecCalled(Exception):
            pass

        if flag == "--exec":

            def fake_execvp(_file: str, args: list[str]) -> None:
                exec_argv.append(tuple(args))
                raise ExecCalled

            monkeypatch.setattr(agent_guard.os, "execvp", fake_execvp)
        try:
            returncode = agent_guard.cli([flag, *argv])
        except ExecCalled:
            returncode = None
        captured = capsys.readouterr()
        return Outcome(returncode, captured.out, captured.err, exec_argv[0] if exec_argv else None)

    return invoke


def _decision_payload(outcome: Outcome, adapter: str) -> tuple[str, str]:
    if outcome.returncode != 0 or outcome.stderr or not outcome.stdout.endswith("\n"):
        raise _unrecognised(adapter, outcome)
    try:
        payload = json.loads(outcome.stdout)
    except json.JSONDecodeError:
        raise _unrecognised(adapter, outcome)
    if not isinstance(payload, dict) or set(payload) != {"hookSpecificOutput"}:
        raise _unrecognised(adapter, outcome)
    hook = payload["hookSpecificOutput"]
    if not isinstance(hook, dict) or set(hook) != {
        "hookEventName",
        "permissionDecision",
        "permissionDecisionReason",
    }:
        raise _unrecognised(adapter, outcome)
    if hook["hookEventName"] != "PreToolUse" or not isinstance(hook["permissionDecisionReason"], str):
        raise _unrecognised(adapter, outcome)
    return hook["permissionDecision"], hook["permissionDecisionReason"]


def _normalise_claude(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    decision, reason = _decision_payload(outcome, "Claude Code")
    if decision in {"deny", "ask"} and reason:
        return decision, reason
    raise _unrecognised("Claude Code", outcome)


def _normalise_codex(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    decision, reason = _decision_payload(outcome, "Codex")
    if decision == "deny" and reason:
        return "deny", reason
    raise _unrecognised("Codex", outcome)


def _normalise_stdout_deny(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    if (
        outcome.returncode == 2
        and outcome.stdout.endswith("\n")
        and outcome.stdout.strip()
        and not outcome.stderr
    ):
        return "deny", outcome.stdout.strip()
    raise _unrecognised("stdout/exit-2 adapter", outcome)


def _normalise_kiro(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    if (
        outcome.returncode == 2
        and not outcome.stdout
        and outcome.stderr.endswith("\n")
        and outcome.stderr.strip()
    ):
        return "deny", outcome.stderr.strip()
    raise _unrecognised("Kiro", outcome)


def _normalise_antigravity(outcome: Outcome, _command: str) -> Normalised:
    if outcome.returncode != 0 or outcome.stderr or not outcome.stdout.endswith("\n"):
        raise _unrecognised("Antigravity", outcome)
    try:
        payload = json.loads(outcome.stdout)
    except json.JSONDecodeError:
        raise _unrecognised("Antigravity", outcome)
    if not isinstance(payload, dict):
        raise _unrecognised("Antigravity", outcome)
    if payload == {"decision": "allow"}:
        return "allow", ""
    if (
        set(payload) == {"decision", "reason"}
        and payload["decision"] == "deny"
        and isinstance(payload["reason"], str)
        and payload["reason"]
    ):
        return "deny", payload["reason"]
    raise _unrecognised("Antigravity", outcome)


def _normalise_copilot(outcome: Outcome, _command: str) -> Normalised:
    if outcome.returncode != 0 or outcome.stderr or not outcome.stdout.endswith("\n"):
        raise _unrecognised("Copilot", outcome)
    try:
        payload = json.loads(outcome.stdout)
    except json.JSONDecodeError:
        raise _unrecognised("Copilot", outcome)
    if not isinstance(payload, dict) or set(payload) != {
        "permissionDecision",
        "permissionDecisionReason",
        "hookSpecificOutput",
    }:
        raise _unrecognised("Copilot", outcome)
    decision = payload["permissionDecision"]
    reason = payload["permissionDecisionReason"]
    hook = payload["hookSpecificOutput"]
    expected_hook = {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }
    if (
        hook != expected_hook
        or decision not in {"allow", "deny"}
        or not isinstance(reason, str)
        or not reason
    ):
        raise _unrecognised("Copilot", outcome)
    return (decision, reason) if decision == "deny" else (decision, "")


def _normalise_grok(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    if outcome.returncode != 2 or outcome.stderr or not outcome.stdout.endswith("\n"):
        raise _unrecognised("Grok", outcome)
    try:
        payload = json.loads(outcome.stdout)
    except json.JSONDecodeError:
        raise _unrecognised("Grok", outcome)
    if not isinstance(payload, dict):
        raise _unrecognised("Grok", outcome)
    if (
        set(payload) == {"decision", "reason"}
        and payload["decision"] == "deny"
        and isinstance(payload["reason"], str)
        and payload["reason"]
    ):
        return "deny", payload["reason"]
    raise _unrecognised("Grok", outcome)


def _normalise_junie(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "no-op", ""
    if outcome.returncode != 2 or not outcome.stdout.endswith("\n") or not outcome.stderr.endswith("\n"):
        raise _unrecognised("Junie", outcome)
    try:
        payload = json.loads(outcome.stdout)
    except json.JSONDecodeError:
        raise _unrecognised("Junie", outcome)
    if not isinstance(payload, dict):
        raise _unrecognised("Junie", outcome)
    if (
        set(payload) == {"decision", "reason"}
        and payload["decision"] == "deny"
        and isinstance(payload["reason"], str)
        and payload["reason"]
        and outcome.stderr == payload["reason"] + "\n"
    ):
        return "deny", payload["reason"]
    raise _unrecognised("Junie", outcome)


def _normalise_check(outcome: Outcome, _command: str) -> Normalised:
    if outcome == Outcome(0, "", ""):
        return "allow", ""
    if (
        outcome.returncode == 2
        and outcome.stdout.endswith("\n")
        and outcome.stdout.strip()
        and not outcome.stderr
    ):
        return "deny", outcome.stdout.strip()
    raise _unrecognised("--check", outcome)


def _normalise_exec(outcome: Outcome, command: str) -> Normalised:
    if (
        outcome.returncode is None
        and not outcome.stdout
        and not outcome.stderr
        and outcome.exec_argv == tuple(shlex.split(command))
    ):
        return "ran", ""
    if (
        outcome.returncode == 2
        and not outcome.stdout
        and outcome.stderr.startswith("agent-guard: ")
        and outcome.stderr.endswith("\n")
    ):
        return "deny", outcome.stderr.strip()
    raise _unrecognised("--exec", outcome)


ADAPTERS = {
    "claude": Adapter(
        _invoke_json(None, _claude_event),
        _normalise_claude,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("ask", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    # One of the two Codex-only fields is not enough: still the Claude route, which asks.
    "claude-with-model": Adapter(
        _invoke_json(None, _claude_with_model_event),
        _normalise_claude,
        {"checkout-launch": ("ask", "vetted-ops-source")},
    ),
    "claude-with-turn-id": Adapter(
        _invoke_json(None, _claude_with_turn_id_event),
        _normalise_claude,
        {"checkout-launch": ("ask", "vetted-ops-source")},
    ),
    # The plugin route (no flag) must answer a Codex event like `--codex`: Codex ignores `ask`.
    "codex-plugin": Adapter(
        _invoke_json(None, _codex_plugin_event),
        _normalise_codex,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "codex": Adapter(
        _invoke_json("--codex", _claude_event),
        _normalise_codex,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "opencode": Adapter(
        _invoke_json("--opencode", _opencode_event),
        _normalise_stdout_deny,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "pi": Adapter(
        _invoke_json("--pi", _opencode_event),
        _normalise_stdout_deny,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "goose": Adapter(
        _invoke_json("--goose", _opencode_event),
        _normalise_stdout_deny,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "kiro": Adapter(
        _invoke_json("--kiro", _kiro_event),
        _normalise_kiro,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "antigravity": Adapter(
        _invoke_json("--antigravity", _antigravity_event),
        _normalise_antigravity,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("allow", ""),
        },
    ),
    "copilot": Adapter(
        _invoke_json("--copilot", _claude_event),
        _normalise_copilot,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("allow", ""),
        },
    ),
    "grok": Adapter(
        _invoke_json(None, _grok_event),
        _normalise_grok,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "grok-flag": Adapter(
        _invoke_json("--grok", _grok_event),
        _normalise_grok,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "junie": Adapter(
        _invoke_json("--junie", _claude_event),
        _normalise_junie,
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-source"),
            "plain": ("no-op", ""),
        },
    ),
    "check": Adapter(
        _invoke_argv("--check"),
        _normalise_check,
        # argv is re-joined with shlex.join, so the launch never reaches
        # vetted-ops-source; the verdict still matches the #2639 table.
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-spelling"),
            "plain": ("allow", ""),
        },
    ),
    "exec": Adapter(
        _invoke_argv("--exec"),
        _normalise_exec,
        # argv is re-joined with shlex.join, so the launch never reaches
        # vetted-ops-source; the verdict still matches the #2639 table.
        {
            "core-deny": ("deny", "commit-trailer"),
            "checkout-launch": ("deny", "vetted-ops-spelling"),
            "plain": ("ran", ""),
        },
    ),
}


CASES = [
    pytest.param(adapter_name, command_name, id=f"{adapter_name}-{command_name}")
    for adapter_name, adapter in ADAPTERS.items()
    for command_name in adapter.expected
]


@pytest.mark.parametrize("adapter_name,command_name", CASES)
def test_adapter_verdict(
    adapter_name: str,
    command_name: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    checkout = tmp_path / "code" / "magpie" / "tools" / "vetted-ops"
    checkout.mkdir(parents=True)
    stable = home / ".claude" / "magpie"
    stable.mkdir(parents=True)
    (stable / "vetted-ops").symlink_to(checkout, target_is_directory=True)
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    worktree = tmp_path / "worktree"
    subprocess.run(["git", "init", "-q", str(worktree)], check=True)

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(worktree))
    monkeypatch.setenv(shell._EXEC_DEPTH_VAR, "0")
    for name in (
        "MAGPIE_GUARD_OFF",
        "MAGPIE_GUARD_DIRS",
        "MAGPIE_ALLOW_COAUTHOR",
        "MAGPIE_ALLOW_EMPTY_PUSH",
        "MAGPIE_ALLOW_NO_VERIFY",
        "MAGPIE_ALLOW_VETTED_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(worktree)

    assert agent_guard.ALLOW_EXIT == 0
    assert agent_guard.DENY_EXIT == 2
    adapter = ADAPTERS[adapter_name]
    command = COMMANDS[command_name]
    outcome = adapter.invoke(command, monkeypatch, capsys)
    verdict, reason = adapter.normalise(outcome, command)
    expected_verdict, tag = adapter.expected[command_name]
    assert verdict == expected_verdict
    if tag:
        assert f"agent-guard[{tag}]" in reason
    else:
        assert reason == ""


# A deny reaches the harness as a deny whatever its reason holds: the
# `$'…'` string decodes to a byte that is not UTF-8, and the JSON `\udcff`
# escape puts a lone surrogate in the command the reason quotes.
LAUNCHER = Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup" / "launcher" / "magpie-python"
UNDECODABLE_DENY = "$'\\xff'git commit --no-verify -m x"
SURROGATE_DENY = "\udcffgit commit --no-verify -m x"

# flag, event (None: the command goes on argv), the exit a deny returns,
# the stream that carries the reason, and whether that stream is JSON.
OUTPUT_ADAPTERS = {
    "claude": ([], _claude_event, 0, "stdout", True),
    "codex": (["--codex"], _claude_event, 0, "stdout", True),
    "opencode": (["--opencode"], _opencode_event, 2, "stdout", False),
    "pi": (["--pi"], _opencode_event, 2, "stdout", False),
    "goose": (["--goose"], _opencode_event, 2, "stdout", False),
    "freehand": (["--freehand"], _opencode_event, 2, "stdout", False),
    "kiro": (["--kiro"], _kiro_event, 2, "stderr", False),
    "antigravity": (["--antigravity"], _antigravity_event, 0, "stdout", True),
    "copilot": (["--copilot"], _claude_event, 0, "stdout", True),
    "grok": (["--grok"], _grok_event, 2, "stdout", True),
    "junie": (["--junie"], _claude_event, 2, "stdout", True),
    "check": (["--check"], None, 2, "stdout", False),
    "exec": (["--exec"], None, 2, "stderr", False),
}


def _deny_reason(payload: object) -> str:
    """The reason of a deny decision in any of the JSON hook schemas."""
    assert isinstance(payload, dict)
    hook = payload.get("hookSpecificOutput", payload)
    assert isinstance(hook, dict)
    decision = hook.get("permissionDecision", hook.get("decision"))
    reason = hook.get("permissionDecisionReason", hook.get("reason"))
    assert decision == "deny" and isinstance(reason, str)
    return reason


@pytest.mark.parametrize("io_encoding", ["utf-8:strict", "ascii:strict"])
@pytest.mark.parametrize("source", ["undecodable", "surrogate"])
@pytest.mark.parametrize("adapter_name", OUTPUT_ADAPTERS)
def test_a_deny_quoting_text_no_encoder_takes_still_denies(
    adapter_name: str, source: str, io_encoding: str, tmp_path: Path
) -> None:
    flag, event_factory, deny_exit, stream, is_json = OUTPUT_ADAPTERS[adapter_name]
    command = UNDECODABLE_DENY if source == "undecodable" else SURROGATE_DENY
    env = {
        name: value
        for name, value in os.environ.items()
        if name != "PYTHONUTF8" and not name.startswith("MAGPIE_ALLOW_") and name != "MAGPIE_GUARD_OFF"
    }
    env.update(PYTHONPATH=str(Path(agent_guard.__file__).parents[1]), PYTHONIOENCODING=io_encoding)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if event_factory is None:
        argv = ["bash", "-c", command] if source == "undecodable" else command.split()
        stdin = b""
    else:
        argv = []
        event = event_factory(command)
        if isinstance(event, dict) and "cwd" in event:
            event["cwd"] = str(tmp_path)
        stdin = json.dumps(event).encode("ascii")
    result = subprocess.run(
        ["sh", str(LAUNCHER), "-m", "agent_guard", *flag, *argv],
        input=stdin,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    codec = io_encoding.split(":")[0]
    out = {"stdout": result.stdout.decode(codec), "stderr": result.stderr.decode(codec)}
    assert result.returncode == deny_exit, out
    reason = _deny_reason(json.loads(out[stream])) if is_json else out[stream]
    assert "agent-guard[" in reason, out
    reason.encode("utf-8")  # no lone surrogate reaches the harness


class _ClosedStream(io.StringIO):
    def write(self, s: str) -> int:
        raise BrokenPipeError(32, "Broken pipe")


@pytest.mark.parametrize("adapter_name", OUTPUT_ADAPTERS)
def test_a_deny_that_cannot_be_written_exits_deny(
    adapter_name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    flag, event_factory, _deny_exit, stream, _is_json = OUTPUT_ADAPTERS[adapter_name]
    command = "git commit --no-verify -m x"
    monkeypatch.delenv("MAGPIE_ALLOW_NO_VERIFY", raising=False)
    monkeypatch.delenv("MAGPIE_GUARD_OFF", raising=False)
    monkeypatch.chdir(tmp_path)
    if event_factory is None:
        argv = [*flag, *command.split()]
    else:
        argv = flag
        _feed(monkeypatch, event_factory(command))
    monkeypatch.setattr(sys, stream, _ClosedStream())
    assert agent_guard.cli(argv) == agent_guard.DENY_EXIT
    # the failed stream is dropped, so the flush at exit cannot fail again
    assert getattr(sys, stream) is None
