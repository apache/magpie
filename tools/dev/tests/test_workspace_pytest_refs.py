# SPDX-License-Identifier: Apache-2.0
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

"""The `workspace-pytest` hook selects as a pull request does, on commit and over a ref range.

Runs the real `run-workspace-check.sh` in a throwaway repository with
`WORKSPACE_CHECK_DRY_RUN=1`, which lists the members it would test instead of
testing them.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_DEV = Path(__file__).resolve().parents[1]
_REPO = _DEV.parents[1]
_PYTEST = "[tool.pytest.ini_options]\ntestpaths = ['tests']\n"
_ROOT = '[project]\nname = "root"\nversion = "1.0.dev1"\n\n[tool.uv.workspace]\nmembers = ["tools/a", "tools/b"]\n'

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None, reason="needs git and bash"
)


def _lock(requests: str = "2.0", root: str = "1.0.dev1") -> str:
    return "\n".join(
        [
            "version = 1",
            "revision = 3",
            'requires-python = ">=3.14"',
            "",
            "[[package]]",
            'name = "root"',
            f'version = "{root}"',
            "",
            "[[package]]",
            'name = "pkg-a"',
            'version = "0.1"',
            'dependencies = [{ name = "requests" }]',
            "",
            "[[package]]",
            'name = "pkg-b"',
            'version = "0.1"',
            "",
            "[[package]]",
            'name = "requests"',
            f'version = "{requests}"',
            "",
        ]
    )


def _git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", "-C", str(root), *identity, *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for name in ("a", "b"):
        (root / "tools" / name / "tests").mkdir(parents=True)
        (root / "tools" / name / "pyproject.toml").write_text(f'[project]\nname = "pkg-{name}"\n' + _PYTEST)
    (root / "pyproject.toml").write_text(_ROOT)
    (root / "uv.lock").write_text(_lock())
    for rel in ("tools/dev/run-workspace-check.sh", "tools/dev/ci-pytest-batches.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_DEV / Path(rel).name, root / rel)
    launcher = root / "plugins/magpie-setup/launcher/magpie-python"
    launcher.parent.mkdir(parents=True)
    shutil.copy2(_REPO / "plugins/magpie-setup/launcher/magpie-python", launcher)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _run(root: Path, files: list[str], **env: str) -> list[str]:
    """The members the hook would test (`WORKSPACE_CHECK_DRY_RUN`)."""
    base = {k: v for k, v in os.environ.items() if not k.startswith("PRE_COMMIT_")}
    completed = subprocess.run(
        ["bash", "tools/dev/run-workspace-check.sh", "pytest", "pytest -n auto", *files],
        cwd=root,
        env={**base, **env, "WORKSPACE_CHECK_DRY_RUN": "1"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    if "no applicable workspace members" in completed.stdout:
        return []
    return [line for line in completed.stdout.splitlines() if line.strip()]


def _bump_version(root: Path) -> None:
    (root / "pyproject.toml").write_text(_ROOT.replace("1.0.dev1", "1.0.dev2"))
    (root / "uv.lock").write_text(_lock(root="1.0.dev2"))


def test_on_commit_a_version_bump_runs_no_member(repo):
    _bump_version(repo)
    assert _run(repo, ["pyproject.toml", "uv.lock"]) == []


def test_on_commit_a_lock_change_runs_only_the_members_it_reaches(repo):
    (repo / "uv.lock").write_text(_lock(requests="2.1"))
    assert _run(repo, ["uv.lock"]) == ["tools/a"]


def test_a_ref_range_is_compared_at_its_head(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "uv.lock").write_text(_lock(requests="2.1"))
    _git(repo, "commit", "-q", "-am", "bump requests")
    head = _git(repo, "rev-parse", "HEAD")
    # The working tree moves on after the commit; `--to-ref` still names `head`.
    _bump_version(repo)
    members = _run(repo, ["uv.lock"], PRE_COMMIT_FROM_REF=base, PRE_COMMIT_TO_REF=head)
    assert members == ["tools/a"]


def test_a_version_bump_in_a_ref_range_runs_no_member(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _bump_version(repo)
    _git(repo, "commit", "-q", "-am", "bump version")
    head = _git(repo, "rev-parse", "HEAD")
    files = ["pyproject.toml", "uv.lock"]
    assert _run(repo, files, PRE_COMMIT_FROM_REF=base, PRE_COMMIT_TO_REF=head) == []


def test_an_unknown_base_runs_every_member(repo):
    (repo / "uv.lock").write_text(_lock(requests="2.1"))
    members = _run(repo, ["uv.lock"], PRE_COMMIT_FROM_REF="0" * 40, PRE_COMMIT_TO_REF="HEAD")
    assert members == ["tools/a", "tools/b"]
