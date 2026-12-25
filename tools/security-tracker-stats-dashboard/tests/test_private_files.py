# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""The cache and the page are written privately, never through a link."""

import os
import pathlib
import re
import stat
import subprocess

import private_files
import pytest

TOOL_DIR = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = sorted([*TOOL_DIR.glob("fetch_*.py"), TOOL_DIR / "render.py"])


def _mode(path: pathlib.Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_write_replaces_a_link_and_leaves_its_target(tmp_path):
    target = tmp_path / "other"
    target.write_text("keep")
    link = tmp_path / "issues.json"
    link.symlink_to(target)
    private_files.write_text(str(link), "new")
    assert target.read_text() == "keep"
    assert not link.is_symlink()
    assert link.read_text() == "new"
    assert _mode(link) == 0o600


def test_write_accepts_a_bare_file_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    private_files.write_text("page.html", "é")
    assert (tmp_path / "page.html").read_text(encoding="utf-8") == "é"


def test_a_failed_write_keeps_the_old_file_and_leaves_nothing_behind(tmp_path, monkeypatch):
    path = tmp_path / "prs.json"
    path.write_text("old")

    def fail(*_args):
        raise OSError("no space")

    monkeypatch.setattr(private_files.os, "replace", fail)
    with pytest.raises(OSError, match="no space"):
        private_files.write_text(str(path), "new")
    assert path.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["prs.json"]


def test_a_new_directory_is_private(tmp_path):
    private_files.private_dir(str(tmp_path / "a" / "cache"))
    assert _mode(tmp_path / "a" / "cache") == 0o700


def test_an_existing_directory_becomes_private(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    cache.chmod(0o775)
    private_files.private_dir(str(cache))
    assert _mode(cache) == 0o700


@pytest.mark.parametrize("suffix", ["", "/"])
def test_a_linked_directory_is_refused(tmp_path, suffix):
    (tmp_path / "real").mkdir()
    (tmp_path / "cache").symlink_to(tmp_path / "real")
    with pytest.raises(SystemExit, match="symbolic link"):
        private_files.private_dir(f"{tmp_path}/cache{suffix}")


def test_a_directory_of_another_user_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(private_files.os, "getuid", lambda: os.stat(tmp_path).st_uid + 1)
    with pytest.raises(SystemExit, match="another user"):
        private_files.private_dir(str(tmp_path))


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_no_script_opens_a_file_for_writing_itself(script):
    source = script.read_text(encoding="utf-8")
    assert not re.search(r"""open\([^)]*["'][wax]b?\+?["']""", source)
    assert "makedirs" not in source


def test_uv_mode_ignores_the_configuration_of_the_current_directory(tmp_path):
    # `uv run`, even with --no-project, reads the uv.toml of the directory it
    # starts in; `uv tool run` does not.
    log = tmp_path / "log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\n')
    (bin_dir / "uv").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "TRACKER_STATS_PY": "uv-yaml"}
    subprocess.run(["bash", str(TOOL_DIR / "run.sh")], env=env, cwd=tmp_path, check=True, capture_output=True)
    calls = log.read_text().splitlines()
    assert len(calls) == 6
    for call in calls:
        assert re.match(r"tool run --with pyyaml==[0-9.]+ python3 /", call), call
