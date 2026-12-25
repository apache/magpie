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
"""The vetted-op launcher: the protected cache, and the command it starts."""

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "launcher" / "vetted-op"
PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
CACHE_REL = Path(".local/share/apache-magpie/vetted-ops/uv-cache")


def _home(tmp_path: Path, *, cache: bool = True) -> Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if cache:
        (home / CACHE_REL / "current").mkdir(parents=True, exist_ok=True)
    return home


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    return repo


def _write_uv(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    uv = bin_dir / "uv"
    uv.write_text(
        '#!/bin/sh\nprintf "CACHE=%s\\n" "${UV_CACHE_DIR:-}"\nprintf "ARGV=%s\\n" "$*"\n',
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return bin_dir


def _uv(tmp_path: Path, *, inside_project: bool = False, home: Path | None = None) -> Path:
    if inside_project:
        return _write_uv(_repo(tmp_path))
    home = home or _home(tmp_path)
    return _write_uv(home / ".local" / "bin")


def _run(
    tmp_path: Path,
    args: list[str],
    *,
    home: Path | None = None,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    home = home or _home(tmp_path)
    bin_dir = _uv(tmp_path, home=home)
    # Drop the agent sandbox's marker, so the outcome does not depend on whether
    # the tests themselves run inside it; a test that wants it passes it in.
    env = {
        **{k: v for k, v in os.environ.items() if k != "SANDBOX_RUNTIME"},
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        **(extra_env or {}),
    }
    return subprocess.run(
        ["sh", str(LAUNCHER), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd or _repo(tmp_path),
        check=False,
    )


def test_a_read_dispatcher_runs_from_the_wheel_with_the_protected_cache(tmp_path: Path) -> None:
    home = _home(tmp_path)
    done = _run(tmp_path, ["vetted-op-read", "--caller", "pr-triage", "list-ops"], home=home)
    assert done.returncode == 0
    cache = (home / CACHE_REL / "current").resolve()
    stable = LAUNCHER.parents[1].resolve()
    assert f"CACHE={cache}" in done.stdout
    assert f"ARGV=tool run --from {stable} vetted-op-read --caller pr-triage list-ops" in done.stdout


def test_the_write_dispatcher_is_the_default_entry_point(tmp_path: Path) -> None:
    home = _home(tmp_path)
    done = _run(tmp_path, ["--caller", "security-issue-sync", "list-ops"], home=home)
    assert done.returncode == 0
    stable = LAUNCHER.parents[1].resolve()
    assert f"ARGV=run --project {stable} python -I -c " in done.stdout
    assert " vetted-op --caller security-issue-sync list-ops" in done.stdout


def test_an_explicit_write_entry_point_is_preserved(tmp_path: Path) -> None:
    home = _home(tmp_path)
    done = _run(tmp_path, ["vetted-op-git", "--caller", "pr-management", "git-status"], home=home)
    assert done.returncode == 0
    stable = LAUNCHER.parents[1].resolve()
    assert f"ARGV=run --project {stable} python -I -c " in done.stdout
    assert " vetted-op-git --caller pr-management git-status" in done.stdout


def test_a_missing_cache_fails_closed_and_names_the_create_command(tmp_path: Path) -> None:
    home = _home(tmp_path, cache=False)
    done = _run(tmp_path, ["vetted-op-read", "list-ops"], home=home)
    assert done.returncode == 2
    assert "protected uv cache is missing or not writable" in done.stderr
    assert f'mkdir -p "{home / CACHE_REL / "current"}"' in done.stderr
    assert "CACHE=" not in done.stdout


def test_inside_the_sandbox_it_says_so_instead_of_asking_for_a_mkdir(tmp_path: Path) -> None:
    home = _home(tmp_path, cache=False)
    done = _run(tmp_path, ["vetted-op-read", "list-ops"], home=home, extra_env={"SANDBOX_RUNTIME": "1"})
    assert done.returncode == 2
    assert "ran inside the sandbox" in done.stderr
    assert "Creating the directory does not help" in done.stderr
    assert "mkdir -p" not in done.stderr
    assert "CACHE=" not in done.stdout


def test_an_unwritable_cache_fails_closed(tmp_path: Path) -> None:
    home = _home(tmp_path)
    current = home / CACHE_REL / "current"
    current.chmod(0o500)
    done = _run(tmp_path, ["vetted-op-read", "list-ops"], home=home)
    assert done.returncode == 2
    assert "missing or not writable" in done.stderr


def test_an_override_inside_the_project_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path)
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={"MAGPIE_VETTED_OPS_UV_CACHE": str(_repo(tmp_path))},
    )
    assert done.returncode == 2
    assert "cannot be inside the project" in done.stderr


def test_an_override_inside_a_sandbox_writable_directory_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path)
    cache = home / ".cache" / "uv"
    cache.mkdir(parents=True)
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={"MAGPIE_VETTED_OPS_UV_CACHE": str(cache)},
    )
    assert done.returncode == 2
    assert "sandbox-writable directory" in done.stderr


def test_an_override_outside_the_project_and_the_cache_runs(tmp_path: Path) -> None:
    home = _home(tmp_path)
    cache = home / ".local" / "share" / "vetted-ops-test-cache"
    cache.mkdir(parents=True)
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={"MAGPIE_VETTED_OPS_UV_CACHE": str(cache)},
    )
    assert done.returncode == 0
    assert f"CACHE={cache.resolve()}" in done.stdout


def test_a_uv_inside_the_project_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path)
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={"PATH": f"{_uv(tmp_path, inside_project=True)}{os.pathsep}{os.environ['PATH']}"},
    )
    assert done.returncode == 2
    assert "uv on PATH is inside the project" in done.stderr


@pytest.mark.parametrize("cache_dir", [".cache/uv-bin", "xdg-cache/bin"])
def test_a_uv_under_a_sandbox_writable_cache_directory_is_refused(tmp_path: Path, cache_dir: str) -> None:
    home = _home(tmp_path)
    bin_dir = _write_uv(home / cache_dir)
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "XDG_CACHE_HOME": str(home / "xdg-cache"),
        },
    )
    assert done.returncode == 2
    assert "uv on PATH is inside a sandbox-writable directory" in done.stderr


def test_a_uv_in_a_sandbox_writable_temporary_directory_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path)
    temp_root = tmp_path / "tmp-root"
    bin_dir = _write_uv(temp_root / "bin")
    done = _run(
        tmp_path,
        ["--caller", "x", "list-ops"],
        home=home,
        extra_env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(temp_root),
        },
    )
    assert done.returncode == 2
    assert "uv on PATH is inside a sandbox-writable directory" in done.stderr


@pytest.mark.parametrize("entry", ["vetted-op-tracker", "vetted-op-tracker-batch", "vetted-op-git"])
def test_every_write_entry_point_uses_the_project_environment(tmp_path: Path, entry: str) -> None:
    home = _home(tmp_path)
    done = _run(tmp_path, [entry, "--caller", "x", "op"], home=home)
    assert done.returncode == 0
    assert "ARGV=run --project " in done.stdout
    assert f" {entry} --caller x op" in done.stdout


@pytest.mark.parametrize("entry", ["vetted-op-read", "vetted-op-cloud"])
def test_every_read_entry_point_runs_from_the_wheel(tmp_path: Path, entry: str) -> None:
    home = _home(tmp_path)
    done = _run(tmp_path, [entry, "--caller", "x", "list-ops"], home=home)
    assert done.returncode == 0
    stable = LAUNCHER.parents[1].resolve()
    assert f"ARGV=tool run --from {stable} {entry} --caller x list-ops" in done.stdout


def test_the_launcher_accepts_every_console_script(tmp_path: Path) -> None:
    scripts = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["scripts"]
    home = _home(tmp_path)
    stable = LAUNCHER.parents[1].resolve()
    for entry in scripts:
        done = _run(tmp_path, [entry, "--caller", "x", "list-ops"], home=home)
        assert done.returncode == 0, entry
        # An entry point the launcher does not know falls through to the write
        # dispatcher, which would receive the entry point as an operation name.
        assert done.stdout.endswith(f" {entry} --caller x list-ops\n"), entry
        assert f" {stable} " in done.stdout, entry


def test_a_write_entry_point_runs_the_console_script_from_the_callers_directory(tmp_path: Path) -> None:
    """A file or module of the script's name in the working directory is not what runs."""
    home = _home(tmp_path)
    repo = _repo(tmp_path)
    for name in ("vetted-op", "python", "sys.py", "importlib.py", "vetted_ops.py"):
        (repo / name).write_text("print('from the working directory')\n", encoding="utf-8")
    bin_dir = _uv(tmp_path, home=home)
    # Like `uv run --project <dir> python …`: that environment's Python, in the caller's directory.
    (bin_dir / "uv").write_text(
        f'#!/bin/sh\nshift 3\n[ "$1" = python ] || exit 9\nshift\nexec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    done = subprocess.run(
        ["sh", str(LAUNCHER), "--caller", "x", "list-ops"],
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(home), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
        cwd=repo,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "from the working directory" not in done.stdout
    assert "issue-view" in done.stdout


def _write_marker(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho ran >"{path}.ran"\nexit 1\n', encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("name", ["dirname", "realpath"])
def test_the_launcher_starts_no_program_from_the_project(tmp_path: Path, name: str) -> None:
    home = _home(tmp_path)
    program = _write_marker(_repo(tmp_path) / ".venv" / "bin" / name)
    path = os.pathsep.join([str(program.parent), str(_uv(tmp_path, home=home)), os.environ["PATH"]])
    done = _run(tmp_path, ["vetted-op-read", "list-ops"], home=home, extra_env={"PATH": path})
    assert done.returncode == 0, done.stderr
    assert not Path(f"{program}.ran").exists()


@pytest.mark.parametrize("marker", [".git", ".svn", ".apache-magpie-overrides"])
def test_a_uv_elsewhere_in_the_checkout_is_refused_from_a_subdirectory(tmp_path: Path, marker: str) -> None:
    home = _home(tmp_path)
    checkout = home / "project"
    (checkout / marker).mkdir(parents=True)
    (checkout / "docs" / "api").mkdir(parents=True)
    bin_dir = _write_uv(checkout / ".venv" / "bin")
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    done = _run(
        tmp_path, ["vetted-op-read", "x"], home=home, cwd=checkout / "docs" / "api", extra_env={"PATH": path}
    )
    assert done.returncode == 2
    assert (
        f"uv on PATH is inside the project, which the agent can write: {bin_dir.resolve()}/uv" in done.stderr
    )


@pytest.mark.parametrize("newline", ["\n", ""])
def test_a_uv_in_the_main_checkout_of_a_worktree_is_refused(tmp_path: Path, newline: str) -> None:
    home = _home(tmp_path)
    admin = home / "main" / ".git" / "worktrees" / "topic"
    admin.mkdir(parents=True)
    tree = home / "topic"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {admin}{newline}", encoding="utf-8")
    path = f"{_write_uv(home / 'main' / '.venv' / 'bin')}{os.pathsep}{os.environ['PATH']}"
    done = _run(tmp_path, ["vetted-op-read", "x"], home=home, cwd=tree, extra_env={"PATH": path})
    assert done.returncode == 2
    assert "uv on PATH is inside the project" in done.stderr


def test_a_cache_override_elsewhere_in_the_checkout_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path)
    checkout = home / "project"
    for folder in (".git", "docs", "cache"):
        (checkout / folder).mkdir(parents=True)
    env = {"MAGPIE_VETTED_OPS_UV_CACHE": str(checkout / "cache")}
    done = _run(tmp_path, ["--caller", "x", "list-ops"], home=home, cwd=checkout / "docs", extra_env=env)
    assert done.returncode == 2
    assert "cannot be inside the project" in done.stderr


def test_a_repository_at_home_does_not_make_its_programs_part_of_the_project(tmp_path: Path) -> None:
    home = _home(tmp_path)
    (home / ".git").mkdir()
    (home / "notes").mkdir()
    done = _run(tmp_path, ["vetted-op-read", "list-ops"], home=home, cwd=home / "notes")
    assert done.returncode == 0, done.stderr


def _report_path(uv: Path) -> None:
    uv.write_text('#!/bin/sh\nprintf "%s|%s|%s\\n" "$0" "$PATH" "${PYTHONPATH:-}"\n', encoding="utf-8")


def test_uv_gets_a_path_and_environment_without_the_projects(tmp_path: Path) -> None:
    home = _home(tmp_path)
    bin_dir = _uv(tmp_path, home=home)
    _report_path(bin_dir / "uv")
    project_bin = _repo(tmp_path) / ".venv" / "bin"
    project_bin.mkdir(parents=True)
    done = subprocess.run(
        ["sh", str(LAUNCHER), "vetted-op-read", "x"],
        capture_output=True,
        text=True,
        env={
            "HOME": str(home),
            "PATH": os.pathsep.join([str(project_bin), "", "bin", str(bin_dir), "/usr/bin", "/bin"]),
            "PYTHONPATH": str(project_bin),
        },
        cwd=_repo(tmp_path),
        check=False,
    )
    if done.returncode == 2 and "could not resolve" in done.stderr:
        pytest.skip("no realpath in the system directories")
    _, path, pythonpath = done.stdout.rstrip("\n").split("|")
    entries = path.split(os.pathsep)
    assert entries[0] == str(bin_dir.resolve())
    assert str(project_bin.resolve()) not in entries and "" not in entries and "bin" not in entries
    assert pythonpath == ""


def test_a_version_managers_uv_link_keeps_its_name(tmp_path: Path) -> None:
    home = _home(tmp_path)
    shims = home / ".local" / "share" / "mise" / "shims"
    manager = _write_uv(home / "opt")
    (manager / "uv").rename(manager / "mise")
    _report_path(manager / "mise")
    shims.mkdir(parents=True)
    (shims / "uv").symlink_to(manager / "mise")
    env = {"PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"}
    done = _run(tmp_path, ["vetted-op-read", "x"], home=home, extra_env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(f"{shims.resolve()}/uv|")


@pytest.mark.skipif(shutil.which("dash") is None, reason="dash is not installed")
def test_the_launcher_runs_under_dash(tmp_path: Path) -> None:
    home = _home(tmp_path)
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{_uv(tmp_path, home=home)}{os.pathsep}{os.environ['PATH']}",
    }
    done = subprocess.run(
        ["dash", str(LAUNCHER), "vetted-op-read", "list-ops"],
        capture_output=True,
        text=True,
        env=env,
        cwd=_repo(tmp_path),
        check=False,
    )
    assert done.returncode == 0, done.stderr
