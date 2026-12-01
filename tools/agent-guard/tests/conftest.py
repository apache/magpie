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
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from agent_guard import policy_source

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = REPO_ROOT / "plugins" / "magpie-setup" / "bin" / "magpie-python"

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
def _policy_reader(monkeypatch, policy_reader_stand_in):
    """Give the guard's resolver the stand-in reader, where the real one cannot run."""
    if policy_reader_stand_in is not None:
        monkeypatch.setattr(policy_source, "read_regular_file", policy_reader_stand_in(policy_source))


@pytest.fixture
def launcher_env(tmp_path: Path) -> Callable[[dict[str, str]], dict[str, str]]:
    """Return a function that adds ``magpie-python`` to an environment, as an installed machine has it.

    The uv Python directory is resolved with the real environment first, so a
    test that moves ``HOME`` still finds the installed Python 3.14.
    """
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    python_dir = subprocess.run(
        [uv, "python", "dir", "--no-config"], capture_output=True, text=True, check=True
    ).stdout.strip()
    bin_dir = tmp_path / "launcher-bin"
    bin_dir.mkdir()
    (bin_dir / "magpie-python").symlink_to(LAUNCHER)

    def add(env: dict[str, str]) -> dict[str, str]:
        path = env.get("PATH", os.environ.get("PATH", ""))
        return {**env, "PATH": f"{bin_dir}{os.pathsep}{path}", "UV_PYTHON_INSTALL_DIR": python_dir}

    return add
