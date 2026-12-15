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

"""Tests for the harness-neutral --check and --exec entry points.

``--check`` inspects a command and reports allow/deny without running it.
``--exec`` inspects then exec-replaces the process on allow, so tests that
reach the exec path use subprocess so the test runner process survives.

The point of both modes is that any harness (or shell wrapper) can call them
without a harness-specific hook adapter — the guard decisions still come from
the same :func:`agent_guard.dispatch` core that backs Claude Code and OpenCode.
"""

import os
import shlex
import subprocess
import sys

import pytest

import agent_guard
from agent_guard.harnesses import shell

# ---------------------------------------------------------------------------
# --check mode (check_main called directly — safe, no exec)
# ---------------------------------------------------------------------------


def test_check_denied_coauthor(capsys: pytest.CaptureFixture[str]) -> None:
    """--check should exit DENY_EXIT and print reason for a Co-Authored-By commit."""
    rc = agent_guard.check_main(["git", "commit", "-m", "fix\n\nCo-Authored-By: A <a@b.c>"])
    out = capsys.readouterr().out
    assert rc == agent_guard.DENY_EXIT
    assert "commit-trailer" in out


def test_check_allowed_safe(capsys: pytest.CaptureFixture[str]) -> None:
    """--check should exit ALLOW_EXIT silently for a non-guarded command."""
    rc = agent_guard.check_main(["git", "status"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_check_non_git_command(capsys: pytest.CaptureFixture[str]) -> None:
    """--check fast-path allows commands that are not in GUARDED_HEADS."""
    rc = agent_guard.check_main(["ls", "-la"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_check_empty_argv(capsys: pytest.CaptureFixture[str]) -> None:
    """--check with no argv is a usage error: USAGE_EXIT, not DENY_EXIT."""
    rc = agent_guard.check_main([])
    err = capsys.readouterr().err
    assert rc == agent_guard.USAGE_EXIT
    assert rc != agent_guard.DENY_EXIT  # a misinvocation must not read as a policy block
    assert "no command" in err


def test_check_fail_open_on_dispatch_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A guard-engine error must fail open (ALLOW_EXIT), never block the user."""

    def _boom(_command: str, _cwd: str | None = None) -> str | None:
        raise RuntimeError("guard exploded")

    monkeypatch.setattr(agent_guard, "dispatch", _boom)
    rc = agent_guard.check_main(["git", "push", "origin", "main"])
    assert rc == agent_guard.ALLOW_EXIT
    assert "guard engine error" in capsys.readouterr().err


def test_check_decision_matches_dispatch() -> None:
    """--check must deny exactly what dispatch() denies (shared core)."""
    command_tokens = ["git", "commit", "-m", "x\n\nCo-Authored-By: A <a@b.c>"]
    # Quoted as check_main quotes it: unquoted, the newline would end the command.
    dispatch_denies = agent_guard.dispatch(shlex.join(command_tokens)) is not None
    check_denies = agent_guard.check_main(command_tokens) == agent_guard.DENY_EXIT
    assert dispatch_denies is check_denies is True


def test_check_allowed_decision_matches_dispatch() -> None:
    """--check allows exactly what dispatch() allows."""
    command_tokens = ["git", "log", "--oneline"]
    dispatch_allows = agent_guard.dispatch(" ".join(command_tokens)) is None
    check_allows = agent_guard.check_main(command_tokens) == agent_guard.ALLOW_EXIT
    assert dispatch_allows is check_allows is True


def test_cli_routes_check_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """cli() should route --check to check_main."""
    rc = agent_guard.cli(["--check", "git", "status"])
    assert rc == agent_guard.ALLOW_EXIT
    assert capsys.readouterr().out == ""


def test_cli_check_denied(capsys: pytest.CaptureFixture[str]) -> None:
    """cli() --check routing should propagate deny from check_main."""
    rc = agent_guard.cli(["--check", "git", "commit", "-m", "x\n\nCo-Authored-By: A <a@b.c>"])
    assert rc == agent_guard.DENY_EXIT
    assert "commit-trailer" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# --exec mode (subprocess — exec replaces the process image)
# ---------------------------------------------------------------------------


def _run_exec(*args: str) -> subprocess.CompletedProcess[str]:
    """Run agent-guard --exec <args> in a child process."""
    return subprocess.run(
        [sys.executable, "-m", "agent_guard", "--exec", *args],
        capture_output=True,
        text=True,
    )


def test_exec_allowed_runs_command() -> None:
    """--exec should exec the command on allow; its output and exit code survive."""
    proc = _run_exec(sys.executable, "-c", "print('guard-passed')")
    assert proc.returncode == 0
    assert "guard-passed" in proc.stdout


def test_exec_denied_does_not_run_command() -> None:
    """--exec should exit DENY_EXIT and NOT run the command on deny."""
    proc = _run_exec("git", "commit", "-m", "x\n\nCo-Authored-By: A <a@b.c>")
    assert proc.returncode == agent_guard.DENY_EXIT
    # Command never ran — no git error on stdout, reason on stderr.
    assert "Co-Authored-By" in proc.stderr or "commit-trailer" in proc.stderr


def test_exec_denied_prints_reason_to_stderr() -> None:
    """--exec deny reason must go to stderr (stdout belongs to the exec'd command)."""
    proc = _run_exec("git", "commit", "-m", "fix\n\nCo-Authored-By: A <a@b.c>")
    assert proc.returncode == agent_guard.DENY_EXIT
    assert proc.stderr.strip() != ""
    assert proc.stdout.strip() == ""


def test_exec_allowed_exit_code_propagates() -> None:
    """The exec'd command's own exit code propagates through --exec."""
    proc = _run_exec(sys.executable, "-c", "import sys; sys.exit(42)")
    assert proc.returncode == 42


def test_exec_empty_argv() -> None:
    """--exec with no command is a usage error: USAGE_EXIT, not DENY_EXIT."""
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--exec"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == agent_guard.USAGE_EXIT
    assert proc.returncode != agent_guard.DENY_EXIT
    assert "no command" in proc.stderr


def test_exec_nonexistent_command() -> None:
    """--exec with a nonexistent binary should exit 1 with an OS error."""
    proc = _run_exec("__nonexistent_command_xyz__")
    assert proc.returncode == 1
    assert proc.stderr.strip() != ""


def test_exec_recursion_guard_refuses_at_depth_cap() -> None:
    """A PATH wrapper re-resolving into --exec must error out, not loop forever.

    Simulated by pre-seeding the depth counter at the cap: the next --exec of an
    allowed command must refuse with exit 1 and a diagnostic, rather than exec.
    """
    env = dict(os.environ)
    env[agent_guard._EXEC_DEPTH_VAR] = str(agent_guard._EXEC_DEPTH_MAX)
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--exec", "echo", "should-not-run"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 1
    assert "should-not-run" not in proc.stdout
    assert "re-entry depth" in proc.stderr


def test_exec_depth_counter_increments_for_child() -> None:
    """A normally-run command sees the depth counter bumped to 1 in its env."""
    proc = _run_exec(
        sys.executable,
        "-c",
        f"import os; print(os.environ.get({agent_guard._EXEC_DEPTH_VAR!r}))",
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == "1"


def test_cli_routes_exec_flag() -> None:
    """cli() should route --exec to exec_main (allowed → runs python)."""
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--exec", sys.executable, "-c", "print('cli-exec-ok')"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "cli-exec-ok" in proc.stdout


# --- Windows: how the allowed command is found and run ---------------------------------
# The resolution is plain path logic, so it runs on every platform with a
# temporary PATH; only the os.name switch is simulated.


def _program(directory, name: str):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text("")
    return path


def test_windows_resolves_a_bare_name_through_path_with_exe(tmp_path) -> None:
    tool = _program(tmp_path / "bin", "tool.exe")
    assert shell._windows_program("tool", str(tmp_path / "bin")) == str(tool)


def test_windows_never_takes_a_bare_name_from_the_working_directory(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(tmp_path / "project", "git.exe")
    monkeypatch.chdir(tmp_path / "project")
    assert shell._windows_program("git", os.pathsep.join([".", "", "relative"])) is None


def test_windows_takes_an_explicit_path_as_given(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    tool = _program(tmp_path / "project", "tool.exe")
    monkeypatch.chdir(tmp_path / "project")
    assert shell._windows_program(os.path.join(".", "tool"), "") == str(tool)


def test_windows_keeps_a_named_extension(tmp_path) -> None:
    script = _program(tmp_path / "bin", "deploy.cmd")
    assert shell._windows_program("deploy.cmd", str(tmp_path / "bin")) == str(script)


@pytest.fixture
def windows_exec(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """exec_main on a simulated Windows: allowed by the guard, subprocess.run recorded."""
    calls: list[tuple[list[str], str]] = []

    def run(argv, executable=None, check=False):
        calls.append((argv, executable))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(shell, "evaluate", lambda command, cwd, **_: None)
    monkeypatch.setattr(agent_guard.subprocess, "run", run)
    monkeypatch.setattr(agent_guard.os, "name", "nt")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv(agent_guard._EXEC_DEPTH_VAR, raising=False)
    return calls


def test_windows_exec_runs_the_resolved_program_under_its_own_name(windows_exec, tmp_path) -> None:
    tool = _program(tmp_path / "bin", "gh.exe")
    assert agent_guard.exec_main(["gh", "pr", "view", "a & b"]) == 0
    assert windows_exec == [(["gh", "pr", "view", "a & b"], str(tool))]


def test_windows_exec_refuses_a_batch_file_with_a_special_argument(
    windows_exec, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    _program(tmp_path / "bin", "npm.cmd")
    assert agent_guard.exec_main(["npm.cmd", "run", "x&calc"]) == 1
    assert windows_exec == []
    assert "refusing to run batch file" in capsys.readouterr().err


def test_windows_exec_runs_a_batch_file_with_plain_arguments(windows_exec, tmp_path) -> None:
    script = _program(tmp_path / "bin", "npm.cmd")
    assert agent_guard.exec_main(["npm.cmd", "run", "build"]) == 0
    assert windows_exec == [(["npm.cmd", "run", "build"], str(script))]


def test_windows_exec_reports_a_program_not_on_path(
    windows_exec, tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _program(tmp_path / "project", "git.exe")
    monkeypatch.chdir(tmp_path / "project")
    assert agent_guard.exec_main(["git", "status"]) == 1
    assert windows_exec == []
    assert "not found on PATH" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["npm.cmd.", "npm.cmd ", "npm.cmd. .", "npm.cmd::$DATA", "npm.cmd:x", ""])
def test_windows_exec_refuses_a_name_windows_would_rewrite(
    windows_exec, tmp_path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    _program(tmp_path / "bin", "npm.cmd")
    assert agent_guard.exec_main([name, "run", "x&calc"]) == 1
    assert windows_exec == []


@pytest.mark.parametrize("name", ["gh", "gh.exe", "C:\\Tools\\gh.exe", "C:/Tools/gh", "./gh"])
def test_windows_plain_names_pass(name: str) -> None:
    assert shell._windows_name_is_plain(name)
