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
"""The adversarial-review and cve-tool launchers, and what all launchers refuse."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2]
CASES = [
    ("adversarial-review", TOOLS / "adversarial-review" / "launcher" / "adversarial-review"),
    ("cve-tool", TOOLS / "cve-tool" / "launcher" / "cve-tool"),
]
ALL = [*CASES, ("vetted-ops", TOOLS / "vetted-ops" / "launcher" / "vetted-op")]


def _cache(home: Path, tool: str) -> Path:
    return home / ".local/share/apache-magpie" / tool / "uv-cache" / "current"


def _start(tmp_path: Path, launcher: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """Run ``launcher`` with a stand-in uv that prints what it was given."""
    home = tmp_path / "home"
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    uv = bin_dir / "uv"
    uv.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$UV_CACHE_DIR" "${UV_NO_CACHE-unset}" "$PWD" "$@"\n', encoding="utf-8"
    )
    uv.chmod(0o755)
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SANDBOX_RUNTIME"}
    env |= {"HOME": str(home), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **extra}
    return subprocess.run(
        [str(launcher), *args], capture_output=True, text=True, env=env, cwd=repo, check=False
    )


@pytest.mark.parametrize(("tool", "launcher"), CASES)
def test_it_runs_the_tool_on_its_own_protected_cache(tmp_path: Path, tool: str, launcher: Path) -> None:
    cache = _cache(tmp_path / "home", tool)
    cache.mkdir(parents=True)
    done = _start(tmp_path, launcher, "run", "--title", "a b", UV_CACHE_DIR="/x", UV_NO_CACHE="1")
    assert done.returncode == 0, done.stderr
    stable = str(launcher.parents[1])
    assert done.stdout.splitlines() == [
        str(cache.resolve()),
        "unset",
        str((tmp_path / "repo").resolve()),
        *["tool", "run", "--from", stable, tool, "run", "--title", "a b"],
    ]


@pytest.mark.parametrize(("tool", "launcher"), ALL)
def test_uv_gets_no_setting_from_the_callers_environment(tmp_path: Path, tool: str, launcher: Path) -> None:
    cache = _cache(tmp_path / "home", tool)
    cache.mkdir(parents=True)
    _start(tmp_path, launcher)  # creates the stand-in uv
    uv = tmp_path / "home" / ".local" / "bin" / "uv"
    uv.write_text("#!/bin/sh\nenv\n", encoding="utf-8")
    names = (
        *("UV_CONFIG_FILE", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS", "UV_INDEX"),
        *("UV_INDEX_URL", "UV_OVERRIDE", "UV_PYTHON", "UV_PYTHON_INSTALL_DIR", "UV_PROJECT", "UV_NO_CACHE"),
        "UV_A_SETTING_ADDED_LATER",
    )
    env = {k: v for k, v in os.environ.items() if k != "SANDBOX_RUNTIME"}
    env |= {"HOME": str(tmp_path / "home"), "PATH": f"{uv.parent}{os.pathsep}{os.environ['PATH']}"}
    env |= dict.fromkeys(names, "/elsewhere") | {"UV_CACHE_DIR": "/elsewhere", "KEPT": "yes"}
    # neither a value that is not text nor one over several lines hides a later name
    raw = {os.fsencode(k): os.fsencode(v) for k, v in env.items()}
    raw[b"UV_AAA"] = b"\xff\xfe"
    raw[b"AAA"] = b"one\nUV_NOT-A-NAME=two"
    done = subprocess.run(
        [str(launcher), "x"], capture_output=True, env=raw, cwd=tmp_path / "repo", check=False
    )
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert [line for line in lines if line.startswith(b"UV_") and line != b"UV_NOT-A-NAME=two"] == [
        b"UV_CACHE_DIR=" + os.fsencode(cache.resolve())
    ]
    assert b"KEPT=yes" in lines


@pytest.mark.parametrize(("tool", "launcher"), CASES)
def test_a_missing_cache_is_refused_and_named(tmp_path: Path, tool: str, launcher: Path) -> None:
    done = _start(tmp_path, launcher, "run")
    assert (done.returncode, done.stdout) == (2, "")
    assert f'mkdir -p "{_cache(tmp_path / "home", tool)}"' in done.stderr
    inside = _start(tmp_path, launcher, "run", SANDBOX_RUNTIME="1")
    assert (inside.returncode, inside.stdout) == (2, "")
    assert "ran inside the sandbox" in inside.stderr and "/magpie-setup:upgrade" in inside.stderr
    assert "mkdir -p" not in inside.stderr


@pytest.mark.parametrize(("tool", "launcher"), CASES)
def test_the_vetted_ops_override_is_not_read(tmp_path: Path, tool: str, launcher: Path) -> None:
    other = tmp_path / "home" / "other"
    other.mkdir(parents=True)
    done = _start(tmp_path, launcher, "run", MAGPIE_VETTED_OPS_UV_CACHE=str(other))
    assert (done.returncode, done.stdout) == (2, "")


@pytest.mark.parametrize("where", ["home/.cache/uv", "repo/cache"])
@pytest.mark.parametrize(("tool", "launcher"), ALL)
def test_a_cache_link_into_a_writable_place_is_refused(
    tmp_path: Path, tool: str, launcher: Path, where: str
) -> None:
    target = tmp_path / where
    target.mkdir(parents=True)
    cache = _cache(tmp_path / "home", tool)
    cache.parent.mkdir(parents=True)
    cache.symlink_to(target)
    done = _start(tmp_path, launcher, "run")
    assert (done.returncode, done.stdout) == (2, "")
    assert "a sandboxed command can write" in done.stderr


@pytest.mark.parametrize(("tool", "launcher"), CASES)
def test_it_works_from_a_copy_of_its_tool_directory_alone(tmp_path: Path, tool: str, launcher: Path) -> None:
    copy = tmp_path / "home" / "install" / tool
    shutil.copytree(launcher.parent, copy / "launcher")
    _cache(tmp_path / "home", tool).mkdir(parents=True)
    done = _start(tmp_path, copy / "launcher" / launcher.name, "which")
    assert done.returncode == 0, done.stderr
    assert str(copy.resolve()) in done.stdout.splitlines()
