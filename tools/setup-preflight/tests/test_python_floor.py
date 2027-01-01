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

"""The checker runs on Python 3.11+ only, and says so on anything older."""

import ast
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import setup_preflight

MAIN = Path(setup_preflight.__file__).with_name("__main__.py")


def test_an_old_python_is_refused_before_the_checker_loads(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "version_info", (3, 9, 6, "final", 0))
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("setup_preflight", run_name="__main__")
    assert excinfo.value.code == 3
    assert "needs Python 3.11 or later; this is 3.9" in capsys.readouterr().err


def test_the_entry_point_parses_on_an_old_grammar() -> None:
    """An old `python3` must reach the refusal, not stop on a SyntaxError."""
    ast.parse(MAIN.read_text(encoding="utf-8"), feature_version=(3, 6))


BLOCK = Path(__file__).resolve().parents[2] / "dev" / "preflight-block.md"
LAUNCHER = Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup" / "launcher" / "magpie-python"


def _temp_env() -> dict[str, str]:
    """The caller's `TMPDIR`, if any: `uv`, which the launcher runs, writes its temporary files there.

    Without it uv falls back to the platform's default, which a sandboxed run
    (an agent's, say) may not be allowed to write.
    """
    return {"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {}


def _block_pythonpath(cwd: Path, home: Path) -> str:
    """What the shared block's PYTHONPATH expands to when run in `cwd`, with no git on PATH."""
    line = next(ln for ln in BLOCK.read_text(encoding="utf-8").splitlines() if ln.startswith("PYTHONPATH="))
    assignment = line.rstrip(" \\")
    # Only what the block needs to pick its directory, and no git: the launcher,
    # the uv it asks, and a Python 3.14 it can find outside any virtualenv.
    bin_dir = home.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("needs uv")
    base = Path(sys.base_prefix) / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    realpath = shutil.which("realpath") or "/bin/realpath"
    if not (bin_dir / "realpath").exists():
        (bin_dir / "realpath").symlink_to(realpath)
    # The launcher uses no uv or Python linked into a temporary directory, so it gets the real ones'.
    launcher = bin_dir / "magpie-python"
    launcher.write_text(
        f'#!/bin/sh\nPATH="$PATH:{Path(uv).resolve().parent}:{base.parent}" exec /bin/sh "{LAUNCHER}" "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    done = subprocess.run(
        ["/bin/sh", "-c", f'{assignment}; printf %s "$PYTHONPATH"'],
        cwd=cwd,
        env={"PATH": str(bin_dir), "HOME": str(home), **_temp_env()},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_a_planted_vcs_dir_is_never_on_the_path(tmp_path: Path) -> None:
    """An archive or a Subversion checkout can carry `.svn/` (`wc.db` included) or `.git/`; neither counts."""
    home = tmp_path / "home"
    project = tmp_path / "project"
    expected = str(home / ".cache" / "apache-magpie" / "preflight")
    (project / ".svn" / "apache-magpie" / "setup_preflight").mkdir(parents=True)
    (project / ".git" / "apache-magpie" / "setup_preflight").mkdir(parents=True)
    assert _block_pythonpath(project, home) == expected
    (project / ".svn" / "wc.db").write_bytes(b"")
    (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    assert _block_pythonpath(project, home) == expected
