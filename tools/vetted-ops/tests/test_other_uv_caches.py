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
"""The session hooks of the other launchers' plugins publish a protected uv cache each."""

import os
import subprocess
from pathlib import Path

import pytest

from test_stable_path_hook import BASH, _env

TOOLS = Path(__file__).resolve().parents[2]
HOOKS = [
    ("adversarial-review", TOOLS / "adversarial-review" / "hooks" / "link-stable-path.sh"),
    ("cve-tool", TOOLS / "security-management" / "hooks" / "link-framework-path.sh"),
]


def _plugin(tmp_path: Path, version: str) -> Path:
    root = tmp_path / f"plugin-{version}"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{\n  "version": "{version}"\n}}\n')
    for tool in ("adversarial-review", "cve-tool"):
        (root / "tools" / tool / "launcher").mkdir(parents=True)
        (root / "tools" / tool / "pyproject.toml").write_text("[project]\n")
    return root


def _run(hook: Path, home: Path, root: Path) -> None:
    subprocess.run([BASH, "-p", str(hook)], env=_env(home, root), input="", check=True, text=True)


@pytest.mark.parametrize(("tool", "hook"), HOOKS)
def test_the_cache_follows_upgrades_and_never_goes_back(tmp_path: Path, tool: str, hook: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".local/share/apache-magpie" / tool / "uv-cache"
    old, new = _plugin(tmp_path, "0.9.0"), _plugin(tmp_path, "0.10.0")
    _run(hook, home, old)
    assert os.readlink(base / "current") == str(base / "0.9.0")
    _run(hook, home, new)
    _run(hook, home, old)
    assert os.readlink(base / "current") == str(base / "0.10.0")


@pytest.mark.parametrize(("tool", "hook"), HOOKS)
def test_a_linked_cache_directory_is_never_followed(tmp_path: Path, tool: str, hook: Path) -> None:
    home, elsewhere = tmp_path / "home", tmp_path / "elsewhere"
    elsewhere.mkdir()
    base = home / ".local/share/apache-magpie" / tool
    base.mkdir(parents=True)
    (base / "uv-cache").symlink_to(elsewhere)
    _run(hook, home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []
