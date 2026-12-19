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
"""Fixtures the guard's suite shares.

`policy_source.read_regular_file` walks a path one descriptor at a time with
`O_NOFOLLOW` and `O_DIRECTORY`, which exist only on POSIX. Where they do not
(Windows) the real reader raises on its first `os.open`, so `vetted-op` itself
cannot run there and the guard's answer for a vetted label write is a refusal —
`test_skill_guards.py` pins that explicitly, with the real reader.

For every other test the resolution *logic* is what is under test: which
candidate wins, what authorises a `--policy-from` directory, what is refused.
So, on such a platform only, the reader is replaced by a stand-in with the same
contract minus the race-freedom — a symlink on the path or a non-regular file
is refused, a missing file is `None`. On POSIX this file changes nothing.

Every test also starts without the inherited variables the guards read as the
shell's own (see `split_segments`): a developer's exported function,
`SHELLOPTS`, `CDPATH` or `GH_REPO` would otherwise change what a line runs.
It also starts without the variables that move `gh`'s configuration
(`XDG_CONFIG_HOME`, `GH_CONFIG_DIR`, ...), which the public-surface guard
reads as removing trust; CI runners set `XDG_CONFIG_HOME`.
"""

from __future__ import annotations

import errno
import functools
import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from agent_guard import REPOSITORY_SELECTING_ENV_VARS, policy_source

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = REPO_ROOT / "plugins" / "magpie-setup" / "launcher" / "magpie-python"

#: Whether the real reader can run here at all.
DESCRIPTOR_WALK = hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")


def stand_in_reader(module):
    """A reader with `read_regular_file`'s contract, for one copy of the resolver.

    Built per module, because the write side's `policy_source` is a second copy
    of the same source with its *own* `TamperedPath`: a stand-in that raised the
    guard copy's class would sail past the write side's `except TamperedPath`.

    Weaker than the real reader by a window: a symlink swapped in between the
    check and the read would be followed. It exists for tests only, and only
    where the real reader cannot run.
    """

    def read_regular_file(path: Path) -> bytes | None:
        if not module.symlink_free(path):
            raise module.TamperedPath(f"{path}: a component of its path is a symlink")
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise module.TamperedPath(f"{path} is not a regular file")
        data = Path(path).read_bytes()
        if not module.symlink_free(path):
            raise module.TamperedPath(f"{path}: its path became a symlink while it was read")
        return data

    return read_regular_file


@pytest.fixture(scope="session")
def policy_reader_stand_in():
    """`stand_in_reader`, or ``None`` where the real descriptor walk runs."""
    return None if DESCRIPTOR_WALK else stand_in_reader


@pytest.fixture(autouse=True)
def _shell_environment(monkeypatch):
    """Clear what bash would take from the environment the hook inherits."""
    for name in (
        *REPOSITORY_SELECTING_ENV_VARS,
        "CDPATH",
        "BASH_ENV",
        "ENV",
        "SHELLOPTS",
        "GH_CONFIG_DIR",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "XDG_CONFIG_HOME",
        *(name for name in os.environ if name.startswith("BASH_FUNC_")),
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _policy_reader(monkeypatch, policy_reader_stand_in):
    """Give the guard's resolver the stand-in reader, where the real one cannot run."""
    if policy_reader_stand_in is not None:
        monkeypatch.setattr(policy_source, "read_regular_file", policy_reader_stand_in(policy_source))


@pytest.fixture
def launcher_project(tmp_path: Path) -> Path:
    """Run hooks beside the temporary home, not in a directory containing it.

    Pair this fixture with ``launcher_env`` and use it as cwd instead of ``REPO_ROOT``.
    With HOME moved, a checkout under the real home makes the launcher treat
    that home as a project ancestor and reject uv's Python installed there.
    """
    project = tmp_path / "launcher-project"
    project.mkdir()
    return project


@pytest.fixture
def launcher_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, str]], dict[str, str]]:
    """Return a function that installs ``magpie-python`` in the environment's ``~/.local/bin``.

    An environment that keeps the real ``HOME`` gets one of its own, so no test writes to it.

    The uv Python directory is resolved with the real environment first, so a
    test that moves ``HOME`` still finds the installed Python 3.14.
    """
    if os.name == "nt" or not Path("/bin/sh").exists():
        pytest.skip("magpie-python is a POSIX /bin/sh launcher")
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    python_dir = subprocess.run(
        [uv, "python", "dir", "--no-config", "--color", "never"], capture_output=True, text=True, check=True
    ).stdout.strip()
    # The launcher checks both roots independently of cwd. Only use roots set by the test.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("GROK_WORKSPACE_ROOT", raising=False)

    def add(env: dict[str, str]) -> dict[str, str]:
        home = env.get("HOME")
        if home is None or home == os.environ.get("HOME"):
            home = str(tmp_path / "launcher-home")
        launcher = Path(home) / ".local" / "bin" / "magpie-python"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        if not launcher.is_symlink():
            launcher.symlink_to(LAUNCHER)
        path = env.get("PATH", os.environ.get("PATH", ""))
        return {**env, "HOME": home, "PATH": path, "UV_PYTHON_INSTALL_DIR": python_dir}

    return add


#: The policy locations the secure setup denies to every sandboxed write, as in
#: vetted-ops' own conftest: tests that build a policy there cannot run inside
#: that sandbox, so they skip there; CI runs them outside it.
_POLICY_PATH = re.compile(
    r"/(?:\.apache-magpie-overrides|\.apache-magpie-local|\.git(?:/[^/]+)*/apache-magpie|\.svn/apache-magpie)"
    r"/tools/vetted-ops(?:/|$)"
)


@functools.cache
def _policy_paths_writable() -> bool:
    """Whether this process may create a policy directory at all (False inside the secure sandbox)."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.makedirs(Path(tmp) / policy_source.DEFAULT_RELATIVE_PATH.parent)
        except PermissionError:
            return False
    return True


def _denied_policy_path(exc: BaseException) -> str | None:
    for err in (exc, exc.__cause__, exc.__context__):
        if isinstance(err, OSError) and err.errno in (errno.EPERM, errno.EACCES):
            for name in (err.filename, err.filename2):
                if name and _POLICY_PATH.search(os.fspath(name)):
                    return os.fspath(name)
    return None


def _skip_if_denied(exc: OSError) -> None:
    path = _denied_policy_path(exc)
    if path is None or _policy_paths_writable():
        return
    pytest.skip(f"the sandbox denies writes to vetted-ops policy paths ({path}); CI runs this test")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Iterator[None]:
    """The same skip for a fixture that builds the policy before the test runs."""
    try:
        return (yield)
    except OSError as exc:
        _skip_if_denied(exc)
        raise


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """Skip, rather than fail, a test the secure sandbox stops from writing a policy."""
    try:
        return (yield)
    except OSError as exc:
        _skip_if_denied(exc)
        raise
