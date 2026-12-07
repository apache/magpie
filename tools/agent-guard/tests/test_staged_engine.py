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
"""Snapshot installs load the guard engine from a user-staged copy, never from the project."""

import json
import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
STAGE = REPO_ROOT / "tools" / "agent-guard" / "stage-engine.sh"
TEMPLATE = REPO_ROOT / "plugins" / "magpie-setup" / "templates" / "snapshot-agent-guard-hooks.json"
HARNESSES = ("claude", "codex", "copilot", "grok")

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="hook commands require POSIX /bin/sh"
)


def _snapshot_command(harness: str) -> str:
    entry = json.loads(TEMPLATE.read_text(encoding="utf-8"))[harness]
    if harness == "copilot":
        return entry["bash"]
    (handler,) = entry["hooks"]
    return handler["command"]


def _framework(tmp_path: Path, version: str) -> Path:
    """A minimal framework copy holding the staging script, an engine and one skill guard."""
    root = tmp_path / "framework"
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__pycache__").mkdir(parents=True)
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__init__.py").write_text("# engine\n")
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__pycache__" / "x.pyc").write_text("")
    shutil.copy(STAGE, root / "tools" / "agent-guard" / "stage-engine.sh")
    (root / "plugins" / "magpie-x" / "skills" / "y" / "guards").mkdir(parents=True)
    (root / "plugins" / "magpie-x" / "skills" / "y" / "guards" / "g.py").write_text("# guard\n")
    (root / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    return root


def _stage(framework: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", str(framework / "tools" / "agent-guard" / "stage-engine.sh"), *args],
        env={"PATH": "/usr/bin:/bin", "HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def _writable(path: Path) -> bool:
    return bool(path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def test_stage_copies_the_engine_and_skill_guards_read_only(tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    result = _stage(framework, home, "codex", "grok")
    assert result.returncode == 0, result.stderr
    for harness in ("codex", "grok"):
        dest = home / ".local/share/apache-magpie" / harness / "agent-guard/1.2.3"
        engine = dest / "tools/agent-guard/src/agent_guard/__init__.py"
        guard = dest / "plugins/magpie-x/skills/y/guards/g.py"
        assert engine.read_text() == "# engine\n"
        assert guard.read_text() == "# guard\n"
        assert not (dest / "tools/agent-guard/src/agent_guard/__pycache__").exists()
        assert not _writable(dest)
        assert not _writable(engine)
        assert not _writable(guard.parent)
    assert not (home / ".local/share/apache-magpie/claude").exists()


def test_stage_leaves_an_existing_version_unchanged(tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(framework, home, "codex").returncode == 0
    (framework / "tools/agent-guard/src/agent_guard/__init__.py").write_text("# changed\n")
    again = _stage(framework, home, "codex")
    assert again.returncode == 0
    assert "already staged" in again.stdout
    engine = (
        home
        / ".local/share/apache-magpie/codex/agent-guard/1.2.3/tools/agent-guard/src/agent_guard/__init__.py"
    )
    assert engine.read_text() == "# engine\n"


@pytest.mark.parametrize(
    "args",
    [
        ("--version", "9.9.9", "codex"),
        ("junie",),
        ("../codex",),
        (),
        ("--version",),
    ],
)
def test_stage_refuses(args: tuple[str, ...], tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    result = _stage(framework, home, *args)
    assert result.returncode == 2
    assert not (home / ".local/share/apache-magpie").exists()


def test_stage_accepts_the_matching_version(tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    result = _stage(framework, tmp_path / "home", "--version", "1.2.3", "copilot")
    assert result.returncode == 0, result.stderr


def _project(tmp_path: Path, version: str | None) -> Path:
    """An adopter checkout whose snapshot is ``version``, with an in-tree engine copy too."""
    project = tmp_path / "project"
    snapshot = project / ".apache-magpie"
    (snapshot / "tools/agent-guard/src/agent_guard").mkdir(parents=True)
    (snapshot / "tools/agent-guard/src/agent_guard/__init__.py").write_text("raise SystemExit(0)\n")
    if version is not None:
        (snapshot / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    return project


def _stub_launcher(tmp_path: Path) -> Path:
    """A ``magpie-python`` that reports the engine path it was started with."""
    bin_dir = tmp_path / "stub-bin"
    bin_dir.mkdir()
    stub = bin_dir / "magpie-python"
    stub.write_text('#!/bin/sh\nprintf "PYTHONPATH=%s\\n" "$PYTHONPATH"\n')
    stub.chmod(0o755)
    return bin_dir


def _run(harness: str, project: Path, home: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "CLAUDE_PROJECT_DIR": str(project),
        "GROK_WORKSPACE_ROOT": str(project),
    }
    return subprocess.run(
        ["/bin/sh", "-c", _snapshot_command(harness)],
        cwd=project,
        env=env,
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_loads_the_staged_copy_of_the_snapshot_version(harness: str, tmp_path: Path) -> None:
    project = _project(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    result = _run(harness, project, home, _stub_launcher(tmp_path))
    assert result.returncode == 0, result.stderr
    staged = home / ".local/share/apache-magpie" / harness / "agent-guard/1.2.3/tools/agent-guard/src"
    assert result.stdout == f"PYTHONPATH={staged}\n"


@pytest.mark.parametrize("harness", HARNESSES)
@pytest.mark.parametrize(
    ("snapshot", "staged"),
    [
        ("1.2.3", None),  # nothing staged
        ("1.2.4", "1.2.3"),  # staged for another version
        (None, "1.2.3"),  # the snapshot names no version
    ],
)
def test_snapshot_hook_blocks_without_a_matching_staged_copy(
    harness: str, snapshot: str | None, staged: str | None, tmp_path: Path
) -> None:
    project = _project(tmp_path, snapshot)
    home = tmp_path / "home"
    if staged is not None:
        other = _stage(_framework(tmp_path, staged), home, *HARNESSES)
        assert other.returncode == 0
    result = _run(harness, project, home, _stub_launcher(tmp_path))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "no staged guard engine" in result.stderr
    assert "staged-guard-engine.md" in result.stderr


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_never_names_an_engine_under_the_project(harness: str) -> None:
    command = _snapshot_command(harness)
    assert ".apache-magpie/tools/agent-guard" not in command
    assert (
        f'src="$HOME/.local/share/apache-magpie/{harness}/agent-guard/$version/tools/agent-guard/src"'
        in command
    )
    assert command.endswith(
        "exec magpie-python -m agent_guard" + ("" if harness == "claude" else f" --{harness}")
    )


def test_staged_real_engine_denies_through_the_codex_snapshot_hook(
    tmp_path: Path, launcher_env: Callable[[dict[str, str]], dict[str, str]]
) -> None:
    """Stage this checkout's own engine and run a guard through the Codex snapshot hook."""
    version = "0.0.0.dev1"
    framework = tmp_path / "framework"
    (framework / "tools" / "agent-guard").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "tools/agent-guard/src", framework / "tools/agent-guard/src")
    shutil.copy(STAGE, framework / "tools/agent-guard/stage-engine.sh")
    (framework / "plugins").mkdir()
    (framework / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    home = tmp_path / "home"
    assert _stage(framework, home, "codex").returncode == 0
    project = _project(tmp_path, version)
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git commit --no-verify -m x"},
        "cwd": str(project),
    }
    result = subprocess.run(
        ["/bin/sh", "-c", _snapshot_command("codex")],
        cwd=project,
        env=launcher_env({**os.environ, "HOME": str(home)}),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
