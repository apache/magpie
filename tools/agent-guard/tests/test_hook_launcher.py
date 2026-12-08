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


def _command(path: str, key: str) -> str:
    data = json.loads((REPO_ROOT / path).read_text(encoding="utf-8"))
    hooks = data["hooks"] if "hooks" in data else data["magpie-agent-guard"]
    if "preToolUse" in hooks:
        return hooks["preToolUse"][0][key]
    return hooks["PreToolUse"][0]["hooks"][0][key]


@pytest.mark.parametrize(("path", "key"), HOOKS)
def test_hook_starts_the_guard_through_the_launcher(path: str, key: str) -> None:
    command = _command(path, key)
    assert "exec magpie-python -m agent_guard" in command
    assert "python3" not in command
    assert "__init__.py" not in command


@pytest.mark.parametrize(("path", "key"), HOOKS)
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
    # Exit 2 is the one non-zero code every harness treats as "block".
    assert result.returncode == 2
    assert result.stdout == ""
    assert "magpie-python) is not installed" in result.stderr
    assert "uv python install 3.14" in result.stderr
    assert "install -m 0755" in result.stderr
    assert "~/.local/bin/magpie-python" in result.stderr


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
