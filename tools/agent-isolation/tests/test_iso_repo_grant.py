# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Which repository roots claude-iso adds to the session's sandbox allowRead."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from .iso_testbed import SCRIPT, executable, fake_home

SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]


@pytest.fixture(params=SHELLS)
def shell(request: pytest.FixtureRequest) -> str:
    return request.param


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "commit", "-q", "--allow-empty", "-m", "first")
    return path


def _granted(
    shell: str, tmp_path: Path, cwd: Path, *args: str, home: Path | None = None
) -> tuple[list[str], str]:
    """The allowRead entries of a launch from `cwd`, and what it printed to stderr."""
    home = home or fake_home(tmp_path)
    bin_dir = home / ".local" / "bin"
    executable(bin_dir / "claude", '#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n')
    path = f"{bin_dir}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    result = subprocess.run(
        [shutil.which(shell) or shell, "-c", f'. "{SCRIPT}"; claude-iso "$@"', "_", *args],
        cwd=cwd,
        env={"HOME": str(home), "PATH": path, "TMPDIR": str(tmp_path / "tmp")},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    if "--settings" not in lines:
        return [], result.stderr
    settings = json.loads(lines[lines.index("--settings") + 1])
    return settings["sandbox"]["filesystem"]["allowRead"], result.stderr


def test_the_checkout_is_added_from_a_subdirectory(shell: str, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    assert _granted(shell, tmp_path, repo / "sub")[0] == [str(repo.resolve())]


def test_a_root_set_by_core_worktree_is_not_added(shell: str, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    other = tmp_path / "other"
    other.mkdir()
    _git(repo, "config", "core.worktree", str(other))
    granted, stderr = _granted(shell, tmp_path, repo)
    assert granted == []
    assert "not added to sandbox allowRead" in stderr


@pytest.mark.parametrize("up", [0, 1])
def test_home_and_its_parents_are_not_added(shell: str, tmp_path: Path, up: int) -> None:
    home = tmp_path / "users" / "me"
    project = home / "project"
    project.mkdir(parents=True)
    _git([home, home.parent][up], "init", "-q")
    granted, stderr = _granted(shell, tmp_path, project, home=home)
    assert granted == []
    assert "holds your home directory" in stderr


def test_worktree_mode_adds_the_main_repo(shell: str, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _git(repo, "worktree", "add", "-q", str(tmp_path / "wt"))
    granted, _ = _granted(shell, tmp_path, tmp_path / "wt", "-w")
    assert granted == [str((tmp_path / "wt").resolve()), str(repo.resolve())]


def test_worktree_mode_adds_the_main_repo_of_a_bare_layout(shell: str, tmp_path: Path) -> None:
    project = tmp_path / "project"
    _git(tmp_path, "clone", "-q", "--bare", str(_repo(tmp_path / "seed")), str(project / ".bare"))
    _git(project / ".bare", "worktree", "add", "-q", str(project / "main"))
    granted, _ = _granted(shell, tmp_path, project / "main", "-w")
    assert granted == [str((project / "main").resolve()), str(project.resolve())]


def test_worktree_mode_skips_a_repo_that_does_not_list_the_worktree(shell: str, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _git(repo, "worktree", "add", "-q", str(tmp_path / "listed"))
    unlisted = tmp_path / "unlisted"
    unlisted.mkdir()
    shutil.copy(tmp_path / "listed" / ".git", unlisted / ".git")
    granted, stderr = _granted(shell, tmp_path, unlisted, "-w")
    assert str(repo.resolve()) not in granted
    assert "does not list this worktree" in stderr


@pytest.mark.parametrize("sub", ["", "sub"])
def test_worktree_mode_skips_a_git_directory_that_holds_the_checkout(
    shell: str, tmp_path: Path, sub: str
) -> None:
    outer = tmp_path / "code" / "outer"
    top = outer / sub
    top.mkdir(parents=True)
    entry = outer / "worktrees" / "w"
    entry.mkdir(parents=True)
    for name in ("objects", "refs"):
        (outer / name).mkdir()
    (outer / "HEAD").write_text("ref: refs/heads/main\n")
    (entry / "HEAD").write_text("ref: refs/heads/main\n")
    (entry / "commondir").write_text("../..\n")
    (entry / "gitdir").write_text(f"{top / '.git'}\n")
    (top / ".git").write_text(f"gitdir: {entry}\n")
    granted, stderr = _granted(shell, tmp_path, top, "-w")
    assert granted == [str(top.resolve())]
    assert "main repo not added" in stderr


def test_worktree_mode_in_a_submodule_adds_its_git_directory(shell: str, tmp_path: Path) -> None:
    source = _repo(tmp_path / "source")
    top = _repo(tmp_path / "top")
    _git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "sub")
    granted, _ = _granted(shell, tmp_path, top / "sub", "-w")
    assert granted == [str((top / "sub").resolve()), str((top / ".git" / "modules" / "sub").resolve())]


def test_worktree_mode_skips_a_submodule_git_directory_of_another_checkout(shell: str, tmp_path: Path) -> None:
    source = _repo(tmp_path / "source")
    top = _repo(tmp_path / "top")
    _git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "sub")
    modules = top / ".git" / "modules"
    other = top / "other"
    other.mkdir()
    (other / ".git").write_text(f"gitdir: {modules / 'sub'}\n")
    granted, _ = _granted(shell, tmp_path, other, "-w")
    assert not any(path.startswith(str(modules.resolve())) for path in granted)


def test_worktree_mode_adds_the_git_directory_of_a_submodule_worktree(shell: str, tmp_path: Path) -> None:
    source = _repo(tmp_path / "source")
    top = _repo(tmp_path / "top")
    _git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "sub")
    _git(top / "sub", "worktree", "add", "-q", str(tmp_path / "wt"))
    granted, _ = _granted(shell, tmp_path, tmp_path / "wt", "-w")
    assert granted == [str((tmp_path / "wt").resolve()), str((top / ".git" / "modules" / "sub").resolve())]
