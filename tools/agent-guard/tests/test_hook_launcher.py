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
"""Every shipped agent-guard hook starts through magpie-python, and fails closed without it."""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]

# (hook file, key holding the command)
HOOKS = [
    ("plugins/magpie-agent-guard/hooks/hooks.json", "command"),
    ("tools/agent-isolation/antigravity/hooks.json", "command"),
    ("plugins/magpie-setup/templates/grok-agent-guard-hook.json", "command"),
    ("plugins/magpie-setup/templates/kiro-agent-guard-hook.json", "command"),
    (".github/hooks/magpie.json", "bash"),
]
#: The checkout's Copilot and Grok hooks load a staged engine and also deny on stdout;
#: test_staged_engine.py covers their answers.
STAGED_HOOKS = [hook for hook in HOOKS if "magpie.json" in hook[0] or "grok" in hook[0]]
#: Hooks whose harness blocks on exit 2. Antigravity treats every non-zero exit
#: as a failure it logs and ignores, so its hook denies on stdout and exits 0.
#: Each harness here runs the command on any other non-zero exit, so the hook
#: itself turns an engine failure into a block.
EXIT_2_HOOKS = [hook for hook in HOOKS if "antigravity" not in hook[0] and hook not in STAGED_HOOKS]
(ANTIGRAVITY_HOOK,) = [hook for hook in HOOKS if "antigravity" in hook[0]]
(KIRO_HOOK,) = [hook for hook in HOOKS if "kiro" in hook[0]]
#: The engine path the shipped Antigravity hook checks and runs: the installed plugin.
ANTIGRAVITY_ENGINE = "${HOME}/.gemini/config/plugins/magpie/tools/agent-guard/src"
CHECKOUT_ENGINE = REPO_ROOT / "tools" / "agent-guard" / "src"
POSIX_SH = pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="hook commands require POSIX /bin/sh"
)


def _command(path: str, key: str) -> str:
    data = json.loads((REPO_ROOT / path).read_text(encoding="utf-8"))
    hooks = data["hooks"] if "hooks" in data else data["magpie-agent-guard"]
    if isinstance(hooks, list):  # Kiro V3 standalone hook: a list of {"action": {"command": …}}
        return hooks[0]["action"][key]
    if "preToolUse" in hooks:
        return hooks["preToolUse"][0][key]
    return hooks["PreToolUse"][0]["hooks"][0][key]


@pytest.mark.parametrize(("path", "key"), HOOKS)
def test_hook_starts_the_guard_through_the_launcher(path: str, key: str) -> None:
    command = _command(path, key)
    # No hook execs the guard: each keeps control after the engine exits, to turn a
    # failure into a deny or a block.
    assert '"$HOME/.local/bin/magpie-python" -m agent_guard' in command
    assert "command -v magpie-python" not in command
    assert 'exec "$HOME/.local/bin/magpie-python"' not in command
    if (path, key) in EXIT_2_HOOKS:
        assert "case $rc in 0|2) exit $rc;; esac" in command
    assert "python3" not in command
    # The retired engine-file form; the Antigravity hook only tests that the file exists.
    assert not re.search(r'__init__\.py"?\s+--', command)


@pytest.mark.parametrize(("path", "key"), EXIT_2_HOOKS)
def test_hook_without_the_launcher_blocks_and_prints_the_install_commands(
    path: str, key: str, tmp_path: Path
) -> None:
    if os.name == "nt" or not Path("/bin/sh").exists():
        pytest.skip("hook commands require POSIX /bin/sh")
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT / "plugins" / "magpie-agent-guard"),
        "GROK_WORKSPACE_ROOT": str(REPO_ROOT),
        "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE),
    }
    result = subprocess.run(
        ["/bin/sh", "-c", _command(path, key)],
        cwd=REPO_ROOT,
        env=env,
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )
    # Exit 2 is the non-zero code these harnesses treat as "block".
    assert result.returncode == 2
    assert result.stdout == ""
    assert "magpie-python) is not installed" in result.stderr
    assert "uv python install 3.14" in result.stderr
    assert "install -m 0755" in result.stderr
    assert "~/.local/bin/magpie-python" in result.stderr


def _antigravity_hook(
    env: dict[str, str], payload: dict, engine: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the shipped Antigravity hook, with its engine path pointed at ``engine`` if given."""
    command = _command(*ANTIGRAVITY_HOOK)
    assert command.count(ANTIGRAVITY_ENGINE) == 2
    if engine is not None:
        command = command.replace(ANTIGRAVITY_ENGINE, str(engine))
    return subprocess.run(
        ["/bin/sh", "-c", command],
        cwd=payload["toolCall"]["args"]["Cwd"],
        env=env,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def _decision(result: subprocess.CompletedProcess[str]) -> dict:
    # Antigravity blocks only on exit 0 with one JSON decision on stdout
    # (https://antigravity.google/docs/hooks, "Timeouts and failure behavior").
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("\n") == 1, result.stdout
    return json.loads(result.stdout)


def _stub_launcher(home: Path, script: str) -> str:
    """Install a ``magpie-python`` that runs ``script`` under ``home``; return a PATH without it."""
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    stub = bin_dir / "magpie-python"
    stub.write_text("#!/bin/sh\n" + script)
    stub.chmod(0o755)
    return "/usr/bin:/bin"


def _run_command(command: str, cwd: Path) -> dict:
    return {"toolCall": {"name": "run_command", "args": {"CommandLine": command, "Cwd": str(cwd)}}}


@POSIX_SH
def test_antigravity_hook_without_the_launcher_denies_with_the_install_commands(tmp_path: Path) -> None:
    decision = _decision(
        _antigravity_hook(
            {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}, _run_command("git status", REPO_ROOT)
        )
    )
    assert decision["decision"] == "deny"
    assert "magpie-python) is not installed" in decision["reason"]
    assert "uv python install 3.14" in decision["reason"]
    assert "install -m 0755" in decision["reason"]
    assert "~/.local/bin/magpie-python" in decision["reason"]


@POSIX_SH
def test_antigravity_hook_without_the_engine_names_the_plugin_path_not_the_launcher(tmp_path: Path) -> None:
    # A launcher that works: `magpie-python -c pass` would succeed, so it is not the fix to point at.
    path = _stub_launcher(tmp_path, "exit 0\n")
    decision = _decision(
        _antigravity_hook({"PATH": path, "HOME": str(tmp_path)}, _run_command("git status", REPO_ROOT))
    )
    assert decision["decision"] == "deny"
    assert "guard engine is not at the PYTHONPATH" in decision["reason"]
    assert "agy plugin list --json" in decision["reason"]
    assert "magpie-python -c pass" not in decision["reason"]


@POSIX_SH
def test_antigravity_hook_denies_when_the_launcher_refuses(tmp_path: Path) -> None:
    path = _stub_launcher(tmp_path, "echo 'magpie-python: refused' >&2\nexit 2\n")
    decision = _decision(
        _antigravity_hook(
            {"PATH": path, "HOME": str(tmp_path)},
            _run_command("git status", REPO_ROOT),
            engine=CHECKOUT_ENGINE,
        )
    )
    assert decision["decision"] == "deny"
    assert "did not start or did not finish" in decision["reason"]
    assert "magpie-python -c pass" in decision["reason"]


def test_antigravity_hook_denies_when_the_guard_crashes(
    launcher_env: Callable[[dict[str, str]], dict[str, str]], launcher_project: Path, tmp_path: Path
) -> None:
    engine = tmp_path / "src"
    (engine / "agent_guard").mkdir(parents=True)
    (engine / "agent_guard" / "__init__.py").write_text("")
    (engine / "agent_guard" / "__main__.py").write_text("raise RuntimeError('guard crashed')\n")
    result = _antigravity_hook(
        launcher_env(dict(os.environ)), _run_command("git status", launcher_project), engine=engine
    )
    assert "guard crashed" in result.stderr
    decision = _decision(result)
    assert decision["decision"] == "deny"
    assert "did not start or did not finish" in decision["reason"]


def test_antigravity_hook_with_the_launcher_denies_and_allows_once(
    launcher_env: Callable[[dict[str, str]], dict[str, str]], launcher_project: Path
) -> None:
    env = launcher_env(dict(os.environ))
    trailer = "Co-Authored-By: A <a@b.c>"
    denied = _decision(
        _antigravity_hook(
            env,
            _run_command(f"git commit -m x --trailer '{trailer}'", launcher_project),
            engine=CHECKOUT_ENGINE,
        )
    )
    assert denied["decision"] == "deny"
    assert "agent-guard[" in denied["reason"]
    allowed = _decision(
        _antigravity_hook(env, _run_command("git status", launcher_project), engine=CHECKOUT_ENGINE)
    )
    assert allowed == {"decision": "allow"}


@POSIX_SH
@pytest.mark.parametrize(("path", "key"), HOOKS)
def test_hook_never_starts_a_launcher_found_on_path(path: str, key: str, tmp_path: Path) -> None:
    bin_dir = tmp_path / "project" / "bin"
    bin_dir.mkdir(parents=True)
    other = bin_dir / "magpie-python"
    other.write_text(f'#!/bin/sh\ntouch "{tmp_path}/ran"\nexit 0\n')
    other.chmod(0o755)
    # The Copilot and Grok hooks look for their staged engine before the launcher.
    for harness in ("copilot", "grok"):
        staged = tmp_path / ".local/share/apache-magpie" / harness / "agent-guard"
        (staged / "1.2.3/tools/agent-guard/src/agent_guard").mkdir(parents=True)
        (staged / "1.2.3/tools/agent-guard/src/agent_guard/__init__.py").write_text("")
        (staged / "current").write_text("1.2.3\n")
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT / "plugins" / "magpie-agent-guard"),
        "GROK_WORKSPACE_ROOT": str(REPO_ROOT),
        "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE),
    }
    result = subprocess.run(
        ["/bin/sh", "-c", _command(path, key)],
        cwd=REPO_ROOT,
        env=env,
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )
    assert not (tmp_path / "ran").exists()
    assert "magpie-python) is not installed" in result.stdout + result.stderr


def test_plugin_hook_names_the_launcher_copy_inside_the_plugin(tmp_path: Path) -> None:
    """The marketplace plugin ships its own launcher copy, the install source the message names."""
    if os.name == "nt" or not Path("/bin/sh").exists():
        pytest.skip("hook commands require POSIX /bin/sh")
    plugin = REPO_ROOT / "plugins" / "magpie-agent-guard"
    copy = plugin / "launcher" / "magpie-python"
    assert (
        copy.read_bytes()
        == (REPO_ROOT / "plugins" / "magpie-setup" / "launcher" / "magpie-python").read_bytes()
    )
    result = subprocess.run(
        ["/bin/sh", "-c", _command(*HOOKS[0])],
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "CLAUDE_PLUGIN_ROOT": str(plugin)},
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )
    assert f"install -m 0755 {copy} ~/.local/bin/magpie-python" in result.stderr


def _kiro_hook(
    env: dict[str, str], command: str, tool_name: str = "execute_bash", *, cwd: Path
) -> subprocess.CompletedProcess[str]:
    """Run the shipped Kiro V3 hook on a ``PreToolUse`` event for the shell tool."""
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": {"command": command},
        "cwd": str(cwd),
    }
    return subprocess.run(
        ["/bin/sh", "-c", _command(*KIRO_HOOK)],
        cwd=cwd,
        env=env,
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
    )


def test_kiro_hook_with_the_launcher_denies_no_verify_and_allows_status(
    launcher_env: Callable[[dict[str, str]], dict[str, str]], launcher_project: Path
) -> None:
    env = {**launcher_env(dict(os.environ)), "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE)}
    denied = _kiro_hook(env, "git commit --no-verify -m x", cwd=launcher_project)
    assert denied.returncode == 2, denied.stderr
    assert "agent-guard[no-verify]" in denied.stderr
    allowed = _kiro_hook(env, "git status --short", cwd=launcher_project)
    assert allowed.returncode == 0, allowed.stderr


def _stage_kiro(home: Path, version: str = "1.2.3", engine: str | None = "") -> Path:
    """Lay out a staged Kiro copy under ``home`` as stage-engine.sh does; return its src directory."""
    root = home / ".local" / "share" / "apache-magpie" / "kiro" / "agent-guard"
    src = root / version / "tools" / "agent-guard" / "src"
    root.mkdir(parents=True, exist_ok=True)
    (root / "current").write_text(f"{version}\n", encoding="utf-8")
    if engine is not None:
        (src / "agent_guard").mkdir(parents=True)
        (src / "agent_guard" / "__init__.py").write_text(engine, encoding="utf-8")
    return src


def _without_override(env: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items() if k != "MAGPIE_AGENT_GUARD_SRC"}


@POSIX_SH
@pytest.mark.parametrize(
    ("shape", "current"),
    [("no-current", "none"), ("empty-current", "none"), ("missing-copy", "1.2.3")],
)
def test_kiro_hook_without_an_override_or_a_staged_engine_blocks_with_exit_2(
    shape: str,
    current: str,
    launcher_project: Path,
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    if shape == "empty-current":
        _stage_kiro(home, version="", engine=None)
    elif shape == "missing-copy":
        _stage_kiro(home, engine=None)
    env = _without_override(launcher_env({**os.environ, "HOME": str(home)}))
    result = _kiro_hook(env, "git status --short", cwd=launcher_project)
    # Kiro lets a call through on any non-zero exit other than 2, so this must be 2.
    assert result.returncode == 2
    assert "no staged guard engine for Kiro" in result.stderr
    assert f"current: {current})" in result.stderr
    assert "stage-engine.sh kiro" in result.stderr
    assert "staged-guard-engine.md" in result.stderr


@POSIX_SH
@pytest.mark.parametrize("current", ["../outside", "1.2.3/../../outside", "latest"])
def test_kiro_hook_blocks_a_current_that_is_not_a_version(current: str, tmp_path: Path) -> None:
    # An engine sits where the path would lead, so only the version check blocks it.
    home = tmp_path / "home"
    _stage_kiro(home, version=current)
    path = _stub_launcher(home, f'touch "{tmp_path}/ran"\nexit 0\n')
    result = _kiro_hook({"PATH": path, "HOME": str(home)}, "git status --short", cwd=REPO_ROOT)
    assert result.returncode == 2
    assert "no staged guard engine for Kiro" in result.stderr
    assert f"current: {current})" in result.stderr
    assert not (tmp_path / "ran").exists()


@POSIX_SH
def test_kiro_hook_loads_the_staged_current_copy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    src = _stage_kiro(home)
    path = _stub_launcher(home, f'printf %s "$PYTHONPATH" > "{tmp_path}/pythonpath"\nexit 0\n')
    result = _kiro_hook({"PATH": path, "HOME": str(home)}, "git status --short", cwd=REPO_ROOT)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "pythonpath").read_text(encoding="utf-8") == str(src)


@POSIX_SH
def test_kiro_hook_override_wins_over_the_staged_copy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _stage_kiro(home)
    path = _stub_launcher(home, f'printf %s "$PYTHONPATH" > "{tmp_path}/pythonpath"\nexit 0\n')
    env = {"PATH": path, "HOME": str(home), "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE)}
    result = _kiro_hook(env, "git status --short", cwd=REPO_ROOT)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "pythonpath").read_text(encoding="utf-8") == str(CHECKOUT_ENGINE)


@POSIX_SH
def test_kiro_hook_blocks_when_the_staged_engine_cannot_run(
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
    launcher_project: Path,
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    _stage_kiro(home)  # an empty agent_guard/__init__.py: ``-m agent_guard`` has no __main__ and exits 1
    env = _without_override(launcher_env({**os.environ, "HOME": str(home)}))
    result = _kiro_hook(env, "git status --short", cwd=launcher_project)
    assert result.returncode == 2, result.stderr
    assert "agent-guard: blocked, the guard engine failed to run (exit 1)" in result.stderr


@POSIX_SH
def test_kiro_hook_with_a_wrong_engine_path_blocks_with_exit_2(
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
    launcher_project: Path,
    tmp_path: Path,
) -> None:
    env = {
        **launcher_env(dict(os.environ)),
        "MAGPIE_AGENT_GUARD_SRC": str(tmp_path / "nonexistent" / "src"),
    }
    result = _kiro_hook(env, "git status --short", cwd=launcher_project)
    # The engine exits 1 (module not found), which Kiro treats as a warning and allows.
    assert result.returncode == 2, result.stderr
    assert "failed to run (exit 1)" in result.stderr


def test_kiro_hook_matches_the_shell_category() -> None:
    # A hook whose matcher misses the shell tool never runs, so the guard would be off with
    # no error; Kiro's `shell` category covers every built-in shell tool, whatever its ID.
    (hook,) = json.loads((REPO_ROOT / KIRO_HOOK[0]).read_text(encoding="utf-8"))["hooks"]
    assert hook["trigger"] == "PreToolUse"
    assert hook["matcher"] == "shell"


@POSIX_SH
@pytest.mark.parametrize("tool_name", ["execute_bash", "shell", "execute_cmd"])
def test_kiro_hook_denies_under_every_shell_tool_name(
    tool_name: str, launcher_env: Callable[[dict[str, str]], dict[str, str]], launcher_project: Path
) -> None:
    env = {**launcher_env(dict(os.environ)), "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE)}
    denied = _kiro_hook(env, "git commit --no-verify -m x", tool_name, cwd=launcher_project)
    assert denied.returncode == 2, denied.stderr
    assert "agent-guard[no-verify]" in denied.stderr


def test_copilot_hook_with_the_launcher_denies_a_forbidden_commit(
    launcher_env: Callable[[dict[str, str]], dict[str, str]], launcher_project: Path
) -> None:
    env = launcher_env(dict(os.environ))
    staged = Path(env["HOME"]) / ".local/share/apache-magpie/copilot/agent-guard"
    shutil.copytree(CHECKOUT_ENGINE, staged / "1.2.3/tools/agent-guard/src")
    (staged / "current").write_text("1.2.3\n", encoding="utf-8")
    trailer = "Co-Authored-By: A <a@b.c>"
    payload = {
        "toolName": "bash",
        "toolArgs": json.dumps({"command": f"git commit -m x --trailer '{trailer}'"}),
    }
    result = subprocess.run(
        ["/bin/sh", "-c", _command(*HOOKS[-1])],
        cwd=launcher_project,
        env=env,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    decision = json.loads(result.stdout)
    assert decision["permissionDecision"] == "deny"
    assert "commit-trailer" in decision["permissionDecisionReason"]


def test_hooks_that_only_exit_2_are_the_plugin_and_the_kiro_template() -> None:
    assert [path for path, _ in EXIT_2_HOOKS] == [
        "plugins/magpie-agent-guard/hooks/hooks.json",
        "plugins/magpie-setup/templates/kiro-agent-guard-hook.json",
    ]


EVENT = json.dumps(
    {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git commit --no-verify -m x"},
        "cwd": "/tmp",
    }
)


def _engine_stub(tmp_path: Path, code: int) -> dict[str, str]:
    """Return an environment whose ``magpie-python`` records its input and exits with ``code``."""
    path = _stub_launcher(
        tmp_path,
        f'cat > "{tmp_path}/stdin"\nprintf %s "$*" > "{tmp_path}/argv"\n'
        f"echo engine-out\necho engine-err >&2\nexit {code}\n",
    )
    return {
        "PATH": path,
        "HOME": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT / "plugins" / "magpie-agent-guard"),
        "GROK_WORKSPACE_ROOT": str(REPO_ROOT),
        "MAGPIE_AGENT_GUARD_SRC": str(CHECKOUT_ENGINE),
    }


def _run_hook(
    path: str, key: str, env: dict[str, str], event: str = EVENT, *, cwd: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", _command(path, key)],
        cwd=cwd,
        env=env,
        input=event,
        capture_output=True,
        text=True,
        check=False,
    )


@POSIX_SH
@pytest.mark.parametrize("code", [0, 2])
@pytest.mark.parametrize(("path", "key"), EXIT_2_HOOKS)
def test_hook_passes_the_engine_decision_through(path: str, key: str, code: int, tmp_path: Path) -> None:
    result = _run_hook(path, key, _engine_stub(tmp_path, code), cwd=REPO_ROOT)
    assert result.returncode == code
    assert result.stdout == "engine-out\n"
    assert "engine-err" in result.stderr
    assert "failed to run" not in result.stderr
    assert (tmp_path / "stdin").read_text(encoding="utf-8") == EVENT
    assert "-m agent_guard" in (tmp_path / "argv").read_text(encoding="utf-8")


@POSIX_SH
@pytest.mark.parametrize("code", [1, 3, 126, 127, 137])
@pytest.mark.parametrize(("path", "key"), EXIT_2_HOOKS)
def test_hook_blocks_when_the_engine_fails(path: str, key: str, code: int, tmp_path: Path) -> None:
    result = _run_hook(path, key, _engine_stub(tmp_path, code), cwd=REPO_ROOT)
    assert result.returncode == 2
    assert f"agent-guard: blocked, the guard engine failed to run (exit {code})" in result.stderr


@POSIX_SH
@pytest.mark.parametrize(("path", "key"), EXIT_2_HOOKS)
def test_hook_blocks_when_the_engine_cannot_import(
    path: str,
    key: str,
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
    launcher_project: Path,
    tmp_path: Path,
) -> None:
    # The real launcher with an engine directory that holds no agent_guard package: the
    # import error exits 1, which a harness would run as a non-blocking hook error.
    plugin = tmp_path / "plugin"
    src = plugin / "tools" / "agent-guard" / "src"
    src.mkdir(parents=True)
    env = launcher_env(dict(os.environ))
    env["CLAUDE_PLUGIN_ROOT"] = str(plugin)
    env["GROK_WORKSPACE_ROOT"] = str(launcher_project)
    env["MAGPIE_AGENT_GUARD_SRC"] = str(src)
    env.pop("GROK_PLUGIN_ROOT", None)
    result = _run_hook(path, key, env, cwd=launcher_project)
    assert result.returncode == 2
    assert "agent-guard: blocked, the guard engine failed to run (exit 1)" in result.stderr
