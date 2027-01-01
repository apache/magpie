# SPDX-License-Identifier: Apache-2.0
#   https://www.apache.org/licenses/LICENSE-2.0
"""The quick pass of ``run-workspace-check.sh`` must not change a verdict.

ruff and ty check every member at once first, with the output thrown away. A
member that fails there has to be run again with its output and named, and the
hook has to fail. The check command is a stub script here, so neither tool runs.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[3]
_LAUNCHER = "plugins/magpie-setup/launcher/magpie-python"
_MEMBERS = ("a", "b", "c")

# Fails when run in, or given, a directory that holds `broken`.
_STUB = """#!/bin/sh
for dir in . "$@"; do
  [ -f "$dir/broken" ] && { echo "finding in $(cat "$dir/broken")"; exit 1; }
done
exit 0
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for name in _MEMBERS:
        member = root / "tools" / name
        member.mkdir(parents=True)
        (member / "pyproject.toml").write_text(
            f'[project]\nname = "pkg-{name}"\nversion = "1"\nrequires-python = ">=3.14"\n[tool.ruff]\n'
        )
    members = ", ".join(f'"tools/{name}"' for name in _MEMBERS)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "root"\nversion = "1"\nrequires-python = ">=3.14"\n'
        f"[tool.uv.workspace]\nmembers = [{members}]\n"
    )
    for rel in ("tools/dev/run-workspace-check.sh", "tools/dev/shared/ty.toml", _LAUNCHER):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_REPO / rel, root / rel)
    (root / "check.sh").write_text(_STUB)
    return root


def _run(root: Path, key: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "tools/dev/run-workspace-check.sh", key, f"sh {root}/check.sh"],
        cwd=root,
        env={**os.environ, "UV_NO_SYNC": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("key", ["ruff", "ty"])
def test_a_clean_tree_passes_every_member(repo: Path, key: str) -> None:
    result = _run(repo, key)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed for all 3 applicable members" in result.stdout


@pytest.mark.parametrize("key", ["ruff", "ty"])
def test_a_failing_member_is_named_with_its_output(repo: Path, key: str) -> None:
    (repo / "tools/b/broken").write_text("member b")
    result = _run(repo, key)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "finding in member b" in result.stdout
    assert f"{key} failed for: b\n" in result.stderr
