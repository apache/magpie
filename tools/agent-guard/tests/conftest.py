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
"""Put the Magpie launcher on PATH for tests that run a shipped hook command."""

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = REPO_ROOT / "plugins" / "magpie-setup" / "bin" / "magpie-python"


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
