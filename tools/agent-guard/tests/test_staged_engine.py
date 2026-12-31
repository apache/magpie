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
"""Snapshot installs and the framework checkout load the guard engine from a user-staged copy."""

import json
import os
import shutil
import stat
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
STAGE = REPO_ROOT / "tools" / "agent-guard" / "stage-engine.sh"
TEMPLATE = REPO_ROOT / "plugins" / "magpie-setup" / "templates" / "snapshot-agent-guard-hooks.json"
KIRO_TEMPLATE = REPO_ROOT / "plugins" / "magpie-setup" / "templates" / "kiro-agent-guard-hook.json"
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
    """A minimal framework copy: the staging script, an engine, and one skill with a guard."""
    root = tmp_path / "framework"
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__pycache__").mkdir(parents=True)
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__init__.py").write_text("# engine\n")
    (root / "tools" / "agent-guard" / "src" / "agent_guard" / "__pycache__" / "x.pyc").write_text("")
    shutil.copy(STAGE, root / "tools" / "agent-guard" / "stage-engine.sh")
    skill = root / "plugins" / "magpie-x" / "skills" / "y"
    (skill / "guards").mkdir(parents=True)
    (skill / "guards" / "g.py").write_text("# guard\n")
    (skill / "SKILL.md").write_text("---\nname: y\n---\n")
    (skill / "steps.md").write_text("Run `vetted-op --caller x-y issue-view 1`.\n")
    (root / "skills").mkdir()
    (root / "skills" / "x-y").symlink_to(Path("..") / "plugins" / "magpie-x" / "skills" / "y")
    (root / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    return root


def _stage(
    framework: Path, home: Path, *args: str, bin_dir: Path | None = None
) -> subprocess.CompletedProcess[str]:
    path = "/usr/bin:/bin" if bin_dir is None else f"{bin_dir}:/usr/bin:/bin"
    return subprocess.run(
        ["/bin/sh", str(framework / "tools" / "agent-guard" / "stage-engine.sh"), *args],
        env={"PATH": path, "HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def _writable(path: Path) -> bool:
    return bool(path.lstat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def test_stage_copies_the_engine_and_skills_read_only(tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    result = _stage(framework, home, "codex", "grok")
    assert result.returncode == 0, result.stderr
    for harness in ("codex", "grok"):
        dest = home / ".local/share/apache-magpie" / harness / "agent-guard/1.2.3"
        engine = dest / "tools/agent-guard/src/agent_guard/__init__.py"
        skill = dest / "plugins/magpie-x/skills/y"
        assert engine.read_text() == "# engine\n"
        assert (skill / "guards/g.py").read_text() == "# guard\n"
        assert (skill / "SKILL.md").is_file()
        assert "--caller x-y" in (skill / "steps.md").read_text()
        assert (dest / "skills/x-y").is_symlink()
        assert (dest / "skills/x-y/SKILL.md").is_file()
        assert not (dest / "tools/agent-guard/src/agent_guard/__pycache__").exists()
        assert not _writable(dest)
        assert not _writable(engine)
        assert not _writable(skill / "guards")
    assert not (home / ".local/share/apache-magpie/claude").exists()


def test_stage_replaces_a_same_version_copy_and_records_it(tmp_path: Path) -> None:
    """A branch or dev version that moved keeps its version number: restaging picks up the new content."""
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(framework, home, "codex").returncode == 0
    (framework / "tools/agent-guard/src/agent_guard/__init__.py").write_text("# changed\n")
    (framework / "plugins/magpie-x/skills/y/guards/g.py").write_text("# changed guard\n")
    again = _stage(framework, home, "codex")
    assert again.returncode == 0, again.stderr
    base = home / ".local/share/apache-magpie/codex/agent-guard"
    dest = base / "1.2.3"
    assert (dest / "tools/agent-guard/src/agent_guard/__init__.py").read_text() == "# changed\n"
    assert (dest / "plugins/magpie-x/skills/y/guards/g.py").read_text() == "# changed guard\n"
    assert not _writable(dest)
    assert sorted(p.name for p in base.iterdir()) == ["1.2.3", "current"]
    assert (base / "current").read_text() == "1.2.3\n"
    staged = (dest / "STAGED").read_text()
    assert "version: 1.2.3\n" in staged
    assert f"source: {framework}\n" in staged
    assert "commit: " in staged


def test_stage_leaves_the_agent_guard_directory_and_current_read_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "a", "1.2.2"), home, "claude").returncode == 0
    second = _stage(_framework(tmp_path / "b", "1.2.3"), home, "claude")
    assert second.returncode == 0, second.stderr
    base = home / ".local/share/apache-magpie/claude/agent-guard"
    for path in (base, base / "current", base / "1.2.2", base / "1.2.3"):
        assert not _writable(path), path
    assert sorted(p.name for p in base.iterdir()) == ["1.2.2", "1.2.3", "current"]


def test_stage_puts_the_previous_copy_back_when_the_new_one_cannot_move_in(tmp_path: Path) -> None:
    framework = _framework(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(framework, home, "codex").returncode == 0
    (framework / "tools/agent-guard/src/agent_guard/__init__.py").write_text("# changed\n")
    bin_dir = tmp_path / "failing-mv"
    bin_dir.mkdir()
    # `mv` refuses only to move a new copy into place.
    (bin_dir / "mv").write_text('#!/bin/sh\ncase "$1" in *.partial.*) exit 1;; esac\nexec /bin/mv "$@"\n')
    (bin_dir / "mv").chmod(0o755)
    result = _stage(framework, home, "codex", bin_dir=bin_dir)
    assert result.returncode != 0
    base = home / ".local/share/apache-magpie/codex/agent-guard"
    assert (base / "1.2.3/tools/agent-guard/src/agent_guard/__init__.py").read_text() == "# engine\n"
    assert (base / "current").read_text() == "1.2.3\n"
    assert sorted(p.name for p in base.iterdir()) == ["1.2.3", "current"]
    assert not _writable(base)


def test_stage_points_no_harness_at_the_new_version_unless_every_copy_is_staged(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "a", "1.2.2"), home, "codex").returncode == 0
    # grok's copy cannot be built: its agent-guard path is a file.
    (home / ".local/share/apache-magpie/grok").mkdir(parents=True)
    (home / ".local/share/apache-magpie/grok/agent-guard").write_text("")
    result = _stage(_framework(tmp_path / "b", "1.2.3"), home, "codex", "grok")
    assert result.returncode != 0
    base = home / ".local/share/apache-magpie/codex/agent-guard"
    assert (base / "current").read_text() == "1.2.2\n"
    assert not [p for p in base.iterdir() if ".partial." in p.name]
    assert not _writable(base)


def test_stage_points_current_at_the_version_staged_last(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "a", "1.2.3"), home, "grok").returncode == 0
    assert _stage(_framework(tmp_path / "b", "1.2.2"), home, "grok").returncode == 0
    base = home / ".local/share/apache-magpie/grok/agent-guard"
    assert (base / "current").read_text() == "1.2.2\n"
    assert (base / "1.2.3/tools/agent-guard/src/agent_guard/__init__.py").is_file()


def test_stage_replaces_the_read_only_current_without_asking(tmp_path: Path) -> None:
    """At a terminal, ``mv`` without ``-f`` asks before it replaces a read-only
    file, and any answer but yes keeps the old one with exit 0."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "mv"
    stub.write_text('#!/bin/sh\n[ "$1" = -f ] || [ ! -f "$2" ] || [ -w "$2" ] || exit 0\nexec /bin/mv "$@"\n')
    stub.chmod(0o755)
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "a", "1.2.2"), home, "codex", bin_dir=bin_dir).returncode == 0
    assert _stage(_framework(tmp_path / "b", "1.2.3"), home, "codex", bin_dir=bin_dir).returncode == 0
    base = home / ".local/share/apache-magpie/codex/agent-guard"
    assert (base / "current").read_text() == "1.2.3\n"
    assert not _writable(base / "current")


@pytest.mark.parametrize(
    "args",
    [
        ("--version", "9.9.9", "codex"),
        # a tag name is not the version
        ("--version", "v1.2.3", "codex"),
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


UPDATE = REPO_ROOT / "plugins/magpie-setup/skills/setup/update.md"


def test_update_stages_what_it_fetched() -> None:
    """`setup update` stages the fetched snapshot's version from the ref it actually cloned
    (a `from:` override included), never the lock's ref (a tag such as v1.0.0), and the
    operator runs the staging and the swap together."""
    update = UPDATE.read_text(encoding="utf-8")
    assert "--version <committed ref>" not in update
    assert "the version from\n   `.apache-magpie.next/pyproject.toml`" in update
    assert "`from:<git-ref>` override when one was passed" in update
    assert "git -C .apache-magpie.next rev-parse HEAD" in update
    assert "rm -rf .apache-magpie\n" not in update
    assert "Insert the swap right\n   after the `stage-engine.sh …` call" in update


def _swap_line() -> str:
    (line,) = [
        x.strip() for x in UPDATE.read_text(encoding="utf-8").splitlines() if "mv .apache-magpie.next" in x
    ]
    assert line.startswith("&& cd <project root> && ")
    return line.removeprefix("&& cd <project root> && ")


@pytest.mark.parametrize(
    "before",
    [
        {".apache-magpie": "old", ".apache-magpie.next": "new"},
        # a recover-snapshot run: no old snapshot
        {".apache-magpie.next": "new"},
        # a leftover from an earlier update
        {".apache-magpie": "old", ".apache-magpie.next": "new", ".apache-magpie.prev": "older"},
        # a retry after the first move of an interrupted swap
        {".apache-magpie.prev": "old", ".apache-magpie.next": "new"},
        # no old snapshot, but a leftover from an earlier update
        {".apache-magpie.prev": "older", ".apache-magpie.next": "new"},
    ],
)
def test_update_swap_leaves_the_new_snapshot_in_place(before: dict[str, str], tmp_path: Path) -> None:
    for name, marker in before.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "marker").write_text(marker)
    result = subprocess.run(
        ["/bin/sh", "-c", _swap_line()], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / ".apache-magpie/marker").read_text() == "new"
    assert not (tmp_path / ".apache-magpie.next").exists()
    prev = tmp_path / ".apache-magpie.prev"
    if ".apache-magpie" in before:
        assert (prev / "marker").read_text() == "old"
    else:
        assert not prev.exists()


def test_update_swaps_without_staging_when_no_snapshot_hook_is_wired() -> None:
    update = UPDATE.read_text(encoding="utf-8")
    assert "When item 2 lists no harness" in update
    assert "nothing to stage: print only `cd <project root> && ` followed by the swap" in update


def test_install_restages_when_another_version_is_current() -> None:
    install = (REPO_ROOT / "plugins/magpie-setup/skills/setup/install.md").read_text(encoding="utf-8")
    assert (
        "and that `~/.local/share/apache-magpie/<harness>/agent-guard/current` names `<version>`" in install
    )
    assert "When either fails for any harness, print the staging command" in install


def _project(tmp_path: Path, version: str | None, *, git: bool = True, snapshot: bool = True) -> Path:
    """An adopter checkout whose snapshot is ``version``, with an in-tree engine copy too."""
    project = tmp_path / "project"
    project.mkdir()
    if snapshot:
        engine = project / ".apache-magpie/tools/agent-guard/src/agent_guard"
        engine.mkdir(parents=True)
        (engine / "__init__.py").write_text("raise SystemExit(0)\n")
        if version is not None:
            (project / ".apache-magpie/pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    if git:
        subprocess.run(["git", "init", "-q", str(project)], check=True)
    return project


def _stub_launcher(home: Path, exit_code: int = 0) -> None:
    """Install a ``magpie-python`` that reports the engine path it was started with."""
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / "magpie-python"
    stub.write_text(f'#!/bin/sh\nprintf "PYTHONPATH=%s\\n" "$PYTHONPATH"\nexit {exit_code}\n')
    stub.chmod(0o755)


def _run(
    harness: str, project: Path, home: Path, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "CLAUDE_PROJECT_DIR": str(project),
        "GROK_WORKSPACE_ROOT": str(project),
    }
    return subprocess.run(
        ["/bin/sh", "-c", _snapshot_command(harness)],
        cwd=cwd or project,
        env=env,
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )


def _assert_blocked(harness: str, result: subprocess.CompletedProcess[str], words: str) -> None:
    """Each harness's own blocking answer: Claude Code exit 2, Codex and
    Copilot CLI a JSON deny, Grok a JSON deny with exit 2."""
    assert words in result.stderr, result.stderr
    if harness == "claude":
        assert (result.returncode, result.stdout) == (2, "")
        return
    decision = json.loads(result.stdout)
    if harness == "codex":
        assert result.returncode == 0
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert words in decision["hookSpecificOutput"]["permissionDecisionReason"]
    elif harness == "copilot":
        assert result.returncode == 0
        assert decision["permissionDecision"] == "deny"
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert words in decision["permissionDecisionReason"]
    else:
        assert result.returncode == 2
        assert decision["decision"] == "deny"
        assert words in decision["reason"]


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_loads_the_staged_copy_of_the_snapshot_version(harness: str, tmp_path: Path) -> None:
    project = _project(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    _stub_launcher(home)
    result = _run(harness, project, home)
    assert result.returncode == 0, result.stderr
    staged = home / ".local/share/apache-magpie" / harness / "agent-guard/1.2.3/tools/agent-guard/src"
    assert result.stdout == f"PYTHONPATH={staged}\n"


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_works_without_git_from_a_subdirectory(harness: str, tmp_path: Path) -> None:
    """A svn-zip install need not be a git checkout."""
    project = _project(tmp_path, "1.2.3", git=False)
    subdir = project / "a" / "b"
    subdir.mkdir(parents=True)
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    _stub_launcher(home)
    result = _run(harness, project, home, cwd=subdir)
    assert result.returncode == 0, result.stderr
    assert "agent-guard/1.2.3/tools/agent-guard/src" in result.stdout


@pytest.mark.parametrize("harness", HARNESSES)
@pytest.mark.parametrize(
    ("snapshot", "staged", "words"),
    [
        ("1.2.3", None, "no staged guard engine for Magpie 1.2.3"),
        ("1.2.4", "1.2.3", "no staged guard engine for Magpie 1.2.4"),
        (None, "1.2.3", "cannot read the Magpie snapshot version"),
    ],
)
def test_snapshot_hook_blocks_without_a_matching_staged_copy(
    harness: str, snapshot: str | None, staged: str | None, words: str, tmp_path: Path
) -> None:
    project = _project(tmp_path, snapshot)
    home = tmp_path / "home"
    if staged is not None:
        assert _stage(_framework(tmp_path, staged), home, *HARNESSES).returncode == 0
    _stub_launcher(home)
    result = _run(harness, project, home)
    _assert_blocked(harness, result, words)
    assert "staged-guard-engine.md" in result.stderr


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_never_loads_an_older_staged_copy_the_snapshot_names(
    harness: str, tmp_path: Path
) -> None:
    """The project's snapshot version cannot select a staged copy other than the current one."""
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "old", "1.2.2"), home, harness).returncode == 0
    assert _stage(_framework(tmp_path / "new", "1.2.3"), home, harness).returncode == 0
    project = _project(tmp_path, "1.2.2")
    _stub_launcher(home)
    result = _run(harness, project, home)
    _assert_blocked(harness, result, "no staged guard engine for Magpie 1.2.2 is current (current: 1.2.3)")
    assert "PYTHONPATH=" not in result.stdout


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_blocks_without_a_snapshot(harness: str, tmp_path: Path) -> None:
    project = _project(tmp_path, None, snapshot=False)
    home = tmp_path / "home"
    _stub_launcher(home)
    result = _run(harness, project, home)
    _assert_blocked(harness, result, "no Magpie snapshot")


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_blocks_on_an_unreadable_engine(harness: str, tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads any file")
    project = _project(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    engine = (
        home / ".local/share/apache-magpie" / harness / "agent-guard/1.2.3/tools/agent-guard/src/agent_guard"
    )
    engine.chmod(0o755)
    (engine / "__init__.py").chmod(0o000)
    _stub_launcher(home)
    result = _run(harness, project, home)
    _assert_blocked(harness, result, "no staged guard engine for Magpie 1.2.3")


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_blocks_when_the_engine_fails(harness: str, tmp_path: Path) -> None:
    project = _project(tmp_path, "1.2.3")
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    _stub_launcher(home, exit_code=1)
    result = _run(harness, project, home)
    _assert_blocked(harness, result, "failed to run (exit 1)")


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_blocks_without_the_launcher(harness: str, tmp_path: Path) -> None:
    # A quote in the project path must not break the JSON answer.
    tmp = tmp_path / 'with "quote'
    tmp.mkdir()
    project = _project(tmp, "1.2.3")
    home = tmp_path / "home"
    assert _stage(_framework(tmp, "1.2.3"), home, harness).returncode == 0
    result = _run(harness, project, home)
    _assert_blocked(harness, result, "magpie-python) is not installed")
    # The install fix itself, where the harness shows it: stderr, and the deny reason.
    for shown in (result.stderr, result.stdout if harness != "claude" else result.stderr):
        assert "uv python install 3.14" in shown
        assert "install -m 0755" in shown


@pytest.mark.parametrize("harness", HARNESSES)
def test_snapshot_hook_never_names_an_engine_under_the_project(harness: str) -> None:
    command = _snapshot_command(harness)
    assert ".apache-magpie/tools/agent-guard" not in command
    assert "git rev-parse" not in command
    assert (
        f'src="$HOME/.local/share/apache-magpie/{harness}/agent-guard/$version/tools/agent-guard/src"'
        in command
    )
    assert (
        '"$HOME/.local/bin/magpie-python" -m agent_guard' + ("" if harness == "claude" else f" --{harness}")
        in command
    )


def _real_framework(tmp_path: Path, version: str) -> Path:
    """This checkout's engine and one skill that names its own --caller."""
    framework = tmp_path / "framework"
    (framework / "tools" / "agent-guard").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "tools/agent-guard/src", framework / "tools/agent-guard/src")
    shutil.copy(STAGE, framework / "tools/agent-guard/stage-engine.sh")
    skill = framework / "plugins" / "magpie-x" / "skills" / "sync"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: sync\ndescription: x\n---\n\nSee steps.md.\n")
    (skill / "steps.md").write_text("Run `vetted-op --caller x-sync issue-add-label <n> <label>`.\n")
    (framework / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    return framework


def test_staged_real_engine_denies_through_the_codex_snapshot_hook(
    tmp_path: Path, launcher_env: Callable[[dict[str, str]], dict[str, str]]
) -> None:
    """Stage this checkout's own engine and run a guard through the Codex snapshot hook."""
    version = "0.0.0.dev1"
    home = tmp_path / "home"
    assert _stage(_real_framework(tmp_path, version), home, "codex").returncode == 0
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


def test_staged_real_engine_denies_and_allows_through_the_kiro_hook(
    tmp_path: Path, launcher_env: Callable[[dict[str, str]], dict[str, str]]
) -> None:
    """Stage this checkout's own engine for Kiro and run the Kiro template, which has no snapshot to match."""
    version = "0.0.0.dev1"
    home = tmp_path / "home"
    assert _stage(_real_framework(tmp_path, version), home, "kiro").returncode == 0
    staged = home / ".local/share/apache-magpie/kiro/agent-guard" / version
    assert f"version: {version}" in (staged / "STAGED").read_text()
    project = tmp_path / "project"
    project.mkdir()
    command = json.loads(KIRO_TEMPLATE.read_text())["hooks"][0]["action"]["command"]
    env = {k: v for k, v in os.environ.items() if k not in ("MAGPIE_AGENT_GUARD_SRC", "MAGPIE_GUARD_OFF")}

    def run(shell_command: str) -> subprocess.CompletedProcess[str]:
        event = {
            "hook_event_name": "PreToolUse",
            "tool_name": "execute_bash",
            "tool_input": {"command": shell_command},
            "cwd": str(project),
        }
        return subprocess.run(
            ["/bin/sh", "-c", command],
            cwd=project,
            env=launcher_env({**env, "HOME": str(home)}),
            input=json.dumps(event),
            capture_output=True,
            text=True,
            check=False,
        )

    denied = run("git commit --no-verify -m x")
    assert denied.returncode == 2, denied.stderr
    assert "agent-guard[no-verify]" in denied.stderr
    allowed = run("git status --short")
    assert allowed.returncode == 0, allowed.stderr


@pytest.mark.parametrize(("caller", "blocked"), [("x-other", True), ("x-sync", False)])
def test_staged_real_engine_still_checks_the_skill_caller(
    caller: str, blocked: bool, tmp_path: Path, launcher_env: Callable[[dict[str, str]], dict[str, str]]
) -> None:
    """The staged copy carries the skills' files, so the --caller check still knows each skill's caller."""
    version = "0.0.0.dev1"
    home = tmp_path / "home"
    assert _stage(_real_framework(tmp_path, version), home, "claude").returncode == 0
    project = _project(tmp_path, version)
    transcript = tmp_path / "session.jsonl"
    call = {
        "type": "assistant",
        "isSidechain": False,
        "message": {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "Skill", "input": {"skill": "sync"}}],
        },
    }
    transcript.write_text(json.dumps(call) + "\n")
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {
            "command": f"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller {caller} issue-add-label 1 x"
        },
        "transcript_path": str(transcript),
        "cwd": str(project),
    }
    env = {k: v for k, v in os.environ.items() if k not in ("MAGPIE_GUARD_OFF", "MAGPIE_ALLOW_ANY_CALLER")}
    result = subprocess.run(
        ["/bin/sh", "-c", _snapshot_command("claude")],
        cwd=project,
        env=launcher_env({**env, "HOME": str(home), "CLAUDE_PROJECT_DIR": str(project)}),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    if blocked:
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        assert "vetted-ops-caller" in decision["permissionDecisionReason"]
    else:
        assert "vetted-ops-caller" not in result.stdout


#: The hooks for a framework checkout: committed for Codex and Copilot CLI, a template for Grok.
CHECKOUT_HARNESSES = ("codex", "copilot", "grok")


def _checkout_command(harness: str) -> str:
    if harness == "copilot":
        hooks = json.loads((REPO_ROOT / ".github/hooks/magpie.json").read_text(encoding="utf-8"))["hooks"]
        (entry,) = hooks["preToolUse"]
        return entry["bash"]
    if harness == "grok":
        template = REPO_ROOT / "plugins/magpie-setup/templates/grok-agent-guard-hook.json"
        (group,) = json.loads(template.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        (handler,) = group["hooks"]
        return handler["command"]
    config = tomllib.loads((REPO_ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
    (group,) = config["hooks"]["PreToolUse"]
    (handler,) = group["hooks"]
    return handler["command"]


def _run_checkout_hook(
    harness: str,
    home: Path,
    *,
    cwd: Path = REPO_ROOT,
    event: str = "{}",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", _checkout_command(harness)],
        cwd=cwd,
        env=env or {"PATH": "/usr/bin:/bin", "HOME": str(home)},
        input=event,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
@pytest.mark.parametrize("version", ["1.2.3", "2.0.0.dev202612240000+g1a2b"])
def test_checkout_hook_loads_the_current_staged_copy(harness: str, version: str, tmp_path: Path) -> None:
    """Whatever version is current is loaded, whichever version the checkout is and from any directory."""
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path / "old", "1.0.0"), home, harness).returncode == 0
    assert _stage(_framework(tmp_path, version), home, harness).returncode == 0
    _stub_launcher(home)
    staged = home / ".local/share/apache-magpie" / harness / f"agent-guard/{version}/tools/agent-guard/src"
    for cwd in (REPO_ROOT, REPO_ROOT / "docs", tmp_path):
        result = _run_checkout_hook(harness, home, cwd=cwd)
        assert (result.returncode, result.stdout) == (0, f"PYTHONPATH={staged}\n"), result.stderr


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_never_loads_the_engine_of_the_tree_it_runs_in(harness: str, tmp_path: Path) -> None:
    """With nothing staged the hook blocks, although the working tree holds an engine."""
    project = _framework(tmp_path, "1.2.3")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    home = tmp_path / "home"
    _stub_launcher(home)
    result = _run_checkout_hook(harness, home, cwd=project)
    _assert_blocked(harness, result, "no staged guard engine")
    assert "(current: none)" in result.stderr
    assert "PYTHONPATH=" not in result.stdout


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_names_the_documented_staging_step(harness: str, tmp_path: Path) -> None:
    result = _run_checkout_hook(harness, tmp_path / "home")
    _assert_blocked(harness, result, f"/tools/agent-guard/stage-engine.sh {harness}")
    _assert_blocked(harness, result, "docs/setup/staged-guard-engine.md#the-framework-checkout")
    page = (REPO_ROOT / "docs/setup/staged-guard-engine.md").read_text(encoding="utf-8")
    assert "\n## The framework checkout\n" in page


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
@pytest.mark.parametrize("current", ["../outside", "1.2.3/../../outside", "latest", '1"2', "1\t2"])
def test_checkout_hook_blocks_a_current_that_is_not_a_version(
    harness: str, current: str, tmp_path: Path
) -> None:
    # An engine sits where the path would lead, so only the version check blocks it.
    home = tmp_path / "home"
    base = home / ".local/share/apache-magpie" / harness / "agent-guard"
    (base / "1.2.3").mkdir(parents=True)
    engine = base / current / "tools/agent-guard/src/agent_guard"
    engine.mkdir(parents=True)
    (engine / "__init__.py").write_text("# engine\n")
    (base / "current").write_text(f"{current}\n")
    _stub_launcher(home)
    _assert_blocked(harness, _run_checkout_hook(harness, home), "no staged guard engine")


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_blocks_when_the_current_copy_is_missing(harness: str, tmp_path: Path) -> None:
    home = tmp_path / "home"
    base = home / ".local/share/apache-magpie" / harness / "agent-guard"
    base.mkdir(parents=True)
    (base / "current").write_text("1.2.3\n")
    _stub_launcher(home)
    _assert_blocked(harness, _run_checkout_hook(harness, home), "(current: 1.2.3)")


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_blocks_when_the_engine_fails(harness: str, tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    _stub_launcher(home, exit_code=1)
    _assert_blocked(harness, _run_checkout_hook(harness, home), "failed to run (exit 1)")


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_blocks_without_the_launcher(harness: str, tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _stage(_framework(tmp_path, "1.2.3"), home, harness).returncode == 0
    result = _run_checkout_hook(harness, home)
    _assert_blocked(harness, result, "magpie-python) is not installed")
    for shown in (result.stderr, result.stdout):
        assert "uv python install 3.14" in shown
        assert "install -m 0755" in shown


@pytest.mark.parametrize("harness", CHECKOUT_HARNESSES)
def test_checkout_hook_answers_as_the_snapshot_hook_does(harness: str) -> None:
    """Both registrations share the deny function and the handling of the engine's exit code."""
    checkout, snapshot = _checkout_command(harness).replace("\n", " "), _snapshot_command(harness)
    assert checkout.startswith(snapshot[: snapshot.index(" root=")])
    assert checkout.endswith(snapshot[snapshot.index("out=$(") :])


# Grok sends another payload: test_grok.py runs its hook end to end.
@pytest.mark.parametrize("harness", ["codex", "copilot"])
def test_staged_real_engine_denies_through_the_checkout_hook(
    harness: str, launcher_env: Callable[[dict[str, str]], dict[str, str]], tmp_path: Path
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    assert _stage(_real_framework(tmp_path, "0.0.0.dev1"), home, harness).returncode == 0
    env = launcher_env({**os.environ, "HOME": str(home)})

    def run(command: str) -> subprocess.CompletedProcess[str]:
        event = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(project),
        }
        return _run_checkout_hook(harness, home, cwd=project, event=json.dumps(event), env=env)

    denied = run("git commit --no-verify -m x")
    assert denied.returncode == 0, denied.stderr
    answer = json.loads(denied.stdout)
    decision = answer.get("hookSpecificOutput", answer)
    assert decision["permissionDecision"] == "deny"
    assert "agent-guard[no-verify]" in decision["permissionDecisionReason"]
    # No opinion on an ordinary command: the harness's own approval flow decides.
    ordinary = run("touch x")
    assert (ordinary.returncode, ordinary.stdout) == (0, ""), ordinary.stderr
