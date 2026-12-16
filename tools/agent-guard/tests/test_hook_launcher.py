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
    (".github/hooks/magpie.json", "bash"),
]
#: Hooks whose harness blocks on exit 2. Antigravity treats every non-zero exit
#: as a failure it logs and ignores, so its hook denies on stdout and exits 0.
EXIT_2_HOOKS = [hook for hook in HOOKS if "antigravity" not in hook[0]]
ANTIGRAVITY_HOOK = ("tools/agent-isolation/antigravity/hooks.json", "command")


def _command(path: str, key: str) -> str:
    data = json.loads((REPO_ROOT / path).read_text(encoding="utf-8"))
    hooks = data["hooks"] if "hooks" in data else data["magpie-agent-guard"]
    if "preToolUse" in hooks:
        return hooks["preToolUse"][0][key]
    return hooks["PreToolUse"][0]["hooks"][0][key]


@pytest.mark.parametrize(("path", "key"), HOOKS)
def test_hook_starts_the_guard_through_the_launcher(path: str, key: str) -> None:
    command = _command(path, key)
    assert "magpie-python -m agent_guard" in command
    assert "python3" not in command
    assert "__init__.py" not in command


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


def _antigravity_hook(env: dict[str, str], payload: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", _command(*ANTIGRAVITY_HOOK)],
        cwd=REPO_ROOT,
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
    return json.loads(result.stdout)


def _run_command(command: str) -> dict:
    return {"toolCall": {"name": "run_command", "args": {"CommandLine": command, "Cwd": str(REPO_ROOT)}}}


@pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="hook commands require POSIX /bin/sh"
)
def test_antigravity_hook_without_the_launcher_denies_with_the_install_commands(tmp_path: Path) -> None:
    decision = _decision(
        _antigravity_hook({"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}, _run_command("git status"))
    )
    assert decision["decision"] == "deny"
    assert "magpie-python) is not installed" in decision["reason"]
    assert "uv python install 3.14" in decision["reason"]
    assert "install -m 0755" in decision["reason"]
    assert "~/.local/bin/magpie-python" in decision["reason"]


@pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="hook commands require POSIX /bin/sh"
)
def test_antigravity_hook_denies_when_the_guard_fails_to_start(tmp_path: Path) -> None:
    # A launcher refusal (exit 2) or a crashing guard must not let the call through.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    refusing = bin_dir / "magpie-python"
    refusing.write_text("#!/bin/sh\necho 'magpie-python: refused' >&2\nexit 2\n")
    refusing.chmod(0o755)
    decision = _decision(
        _antigravity_hook(
            {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}, _run_command("git status")
        )
    )
    assert decision["decision"] == "deny"
    assert "did not start or did not finish" in decision["reason"]


def test_antigravity_hook_with_the_launcher_denies_and_allows_once(
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
) -> None:
    # The hook's engine path is the installed plugin; point it at this checkout's engine.
    installed = "${HOME}/.gemini/config/plugins/magpie/tools/agent-guard/src"
    command = _command(*ANTIGRAVITY_HOOK)
    assert installed in command
    command = command.replace(installed, str(REPO_ROOT / "tools" / "agent-guard" / "src"))
    env = launcher_env(dict(os.environ))

    def run(payload: dict) -> dict:
        return _decision(
            subprocess.run(
                ["/bin/sh", "-c", command],
                cwd=REPO_ROOT,
                env=env,
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                check=False,
            )
        )

    trailer = "Co-Authored-By: A <a@b.c>"
    denied = run(_run_command(f"git commit -m x --trailer '{trailer}'"))
    assert denied["decision"] == "deny"
    assert "agent-guard[" in denied["reason"]
    assert run(_run_command("git status")) == {"decision": "allow"}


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


def test_copilot_hook_with_the_launcher_denies_a_forbidden_commit(
    launcher_env: Callable[[dict[str, str]], dict[str, str]],
) -> None:
    trailer = "Co-Authored-By: A <a@b.c>"
    payload = {
        "toolName": "bash",
        "toolArgs": json.dumps({"command": f"git commit -m x --trailer '{trailer}'"}),
    }
    result = subprocess.run(
        ["/bin/sh", "-c", _command(*HOOKS[3])],
        cwd=REPO_ROOT,
        env=launcher_env(dict(os.environ)),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["permissionDecision"] == "deny"
