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
"""Programs are looked up outside the project and the sandbox-writable directories."""

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from vetted_ops import (
    cli,
    config,
    cve_tool,
    discussions,
    host_probes,
    procedures,
    programs,
    transient,
    trust,
    wiki,
)


def _program(folder: Path, name: str, says: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\necho {says}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The account's home, so that programs under it count as installed."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(programs, "account_home", lambda: home)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    return home


@pytest.fixture
def installed(home: Path) -> Path:
    folder = home / ".local" / "bin"
    for name in programs.PROGRAMS:
        _program(folder, name, "installed")
    return folder


@pytest.fixture
def project(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout with its own copies in ``.venv/bin``; the working directory is a folder in it."""
    project = home / "code" / "project"
    (project / ".git").mkdir(parents=True)
    (project / "docs").mkdir()
    for name in programs.PROGRAMS:
        _program(project / ".venv" / "bin", name, "project")
    monkeypatch.chdir(project / "docs")
    return project


def _set_path(monkeypatch: pytest.MonkeyPatch, *folders: Path | str) -> None:
    monkeypatch.setenv("PATH", os.pathsep.join([*map(str, folders), "/usr/bin", "/bin"]))


EXECUTORS: dict[str, Callable[[], str]] = {
    "trust": lambda: trust.default_runner(["gh", "api"])[1],
    "procedures": lambda: procedures.subprocess_exec(["gh", "api"], None)[1].decode(),
    "wiki-gh": lambda: wiki.subprocess_exec(["gh", "api"], wiki.gh_env(), "/")[1].decode(),
    "wiki-git": lambda: wiki.subprocess_exec(["git", "clone"], wiki.isolated_env(), "/")[1].decode(),
    "host-probes": lambda: host_probes._git(["version"]) or "",
}


@pytest.mark.parametrize("name", EXECUTORS)
def test_every_executor_starts_the_installed_program(
    name: str, installed: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_path(monkeypatch, project / ".venv" / "bin", installed)
    said: list[str] = []

    @cli._with_safe_path
    def entry() -> int:
        said.append(EXECUTORS[name]().strip())
        return cli.EXIT_OK

    assert entry() == cli.EXIT_OK
    assert said == ["installed"]


def test_the_batch_executor_starts_the_installed_program(
    installed: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    _set_path(monkeypatch, project / ".venv" / "bin", installed)
    programs.restrict_path()
    assert transient.passthrough_exec(["gh", "api"], None)[0] == 0
    assert capfd.readouterr().out == "installed\n"


POLICY = """
workspace = '{workspace}'
[repos]
upstream = "acme/product"
[callers]
triage = ["pr-view", "pr-diff"]
"""


@pytest.fixture
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An approved policy, without writing one where the secure sandbox denies it."""
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    path = tmp_path / "config.toml"
    path.write_text(POLICY.format(workspace=workspace), encoding="utf-8")
    loaded = config.load(path)
    monkeypatch.setattr(cli, "load", lambda *_a, **_k: loaded)


@pytest.mark.parametrize("operation", ["pr-view", "pr-diff"])  # captured output, and passed through
def test_an_operation_runs_the_installed_gh(
    operation: str,
    installed: Path,
    project: Path,
    policy: None,
    monkeypatch: pytest.MonkeyPatch,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> None:
    _set_path(monkeypatch, project / ".venv" / "bin", installed)
    assert cli.main_read(["--caller", "triage", operation, "7"]) == cli.EXIT_OK
    assert capfdbinary.readouterr().out == b"installed\n"


def test_a_gh_only_in_the_project_is_named_and_not_run(
    home: Path,
    project: Path,
    policy: None,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("PATH", str(project / ".venv" / "bin"))
    monkeypatch.setattr(os, "defpath", str(home))
    assert cli.main_read(["--caller", "triage", "pr-diff", "7"]) == cli.EXIT_POLICY
    out, err = capfd.readouterr()
    assert out == ""
    assert f"the gh on PATH is {str(project / '.venv' / 'bin' / 'gh')!r}, inside the project" in err


def test_an_operation_that_needs_no_program_still_runs(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PATH", str(project / ".venv" / "bin"))
    assert cli.main_read(["source"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["stable"]


@pytest.mark.parametrize("lookup", [cve_tool.uv_executable, lambda: discussions.executable("gh")])
def test_an_absolute_lookup_passes_over_the_project(
    lookup: Callable[[], str], installed: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_path(monkeypatch, project / ".venv" / "bin", installed)
    assert Path(lookup()).parent == installed.resolve()


def test_the_checkout_and_its_main_one_are_the_project(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = home / "main"
    admin = main / ".git" / "worktrees" / "topic"
    admin.mkdir(parents=True)
    (admin / "commondir").write_text("../..\n")
    tree = home / "trees" / "topic"
    (tree / "src").mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {admin}\n")
    monkeypatch.chdir(tree / "src")
    for refused in (tree / "src", tree / "bin", main / ".venv" / "bin"):
        assert programs.refusal(refused.resolve()) == "inside the project"
    assert programs.refusal((home / "trees" / "other").resolve()) is None


def test_a_repository_at_home_is_not_the_project(
    home: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / ".git").mkdir()
    (home / "notes").mkdir()
    monkeypatch.chdir(home / "notes")
    assert programs.refusal(installed.resolve()) is None


def test_relative_cache_and_temporary_entries_are_dropped(
    tmp_path: Path, home: Path, installed: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    cache, temporary = home / ".cache" / "bin", tmp_path / "tmp" / "bin"
    cache.mkdir(parents=True)
    temporary.mkdir(parents=True)
    raw = os.pathsep.join(["", ".", "docs", str(cache), str(temporary), str(installed), str(installed)])
    assert programs.safe_path(raw) == str(installed.resolve())


def test_the_path_is_never_left_empty(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(project / ".venv" / "bin"))
    programs.restrict_path()
    assert os.environ["PATH"]


def test_a_group_writable_directory_is_kept(home: Path, installed: Path, project: Path) -> None:
    installed.chmod(0o775)  # as Homebrew makes its own
    assert programs.safe_path(str(installed)) == str(installed.resolve())


def test_an_entry_linked_to_an_installed_profile_is_kept_by_its_real_path(
    installed: Path, project: Path
) -> None:
    link = project / "profile"  # as a Nix development shell has
    link.symlink_to(installed)
    assert programs.safe_path(str(link)) == str(installed.resolve())


def test_an_installed_link_into_the_project_is_refused(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = home / "bin"
    folder.mkdir()
    (folder / "gh").symlink_to(project / ".venv" / "bin" / "gh")
    _set_path(monkeypatch, folder)
    assert cli.main_read(["source"]) == cli.EXIT_POLICY
    assert "inside the project" in capsys.readouterr().err


def test_find_follows_a_link_but_keeps_a_shims_name(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cellar = _program(home / "Cellar" / "uv" / "bin", "uv", "uv").resolve()
    manager = _program(home / "Cellar" / "mise" / "bin", "mise", "mise")
    folder = home / "bin"
    folder.mkdir()
    (folder / "uv").symlink_to(cellar)
    (folder / "gh").symlink_to(manager)
    _set_path(monkeypatch, folder)
    assert programs.find("uv") == str(cellar)
    assert programs.find("gh") == str(folder.resolve() / "gh")


def test_the_probe_git_gets_none_of_the_callers_git_variables(
    home: Path, installed: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (installed / "git").write_text('#!/bin/sh\necho "[${GIT_CONFIG_COUNT:-}]"\n', encoding="utf-8")
    _set_path(monkeypatch, installed)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    assert host_probes._git(["version"]) == "[]"
