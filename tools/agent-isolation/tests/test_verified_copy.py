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


"""Tests for verified-copy.sh.

Each test builds a bare "upstream" repository and a clone of it, then runs
the helper against the clone with `--upstream` pointing at the bare
repository, so nothing reaches the network.
"""

import hashlib
import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "verified-copy.sh"

SCRIPT_PATH = "tools/agent-isolation/claude-term-bg.sh"
PACKAGE_PATH = "tools/container-gateway/src/container_gateway"


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.org",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.org",
    )
    return env


def _git(env: dict[str, str], cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """An upstream bare repository with main, and a clean clone of it."""
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(env, seed, "init", "-q", "-b", "main")
    (seed / SCRIPT_PATH).parent.mkdir(parents=True)
    (seed / SCRIPT_PATH).write_text("#!/bin/sh\necho tint\n")
    (seed / PACKAGE_PATH).mkdir(parents=True)
    (seed / PACKAGE_PATH / "__init__.py").write_text("")
    (seed / PACKAGE_PATH / "daemon.py").write_text("RUN = 1\n")
    (seed / ".gitignore").write_text("__pycache__/\n")
    _git(env, seed, "add", ".")
    _git(env, seed, "commit", "-q", "-m", "seed")
    upstream = tmp_path / "upstream.git"
    _git(env, tmp_path, "clone", "-q", "--bare", str(seed), str(upstream))
    checkout = tmp_path / "checkout"
    _git(env, tmp_path, "clone", "-q", str(upstream), str(checkout))
    return checkout, upstream, env


def _run(env: dict[str, str], upstream: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), "--upstream", str(upstream), *args],
        capture_output=True,
        text=True,
        env=env,
    )


class TestCopiesWhenClean:
    def test_a_script_is_installed_executable(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        dest = tmp_path / "scripts" / "claude-term-bg.sh"
        result = _run(env, upstream, str(checkout), SCRIPT_PATH, str(dest))
        assert result.returncode == 0, result.stderr
        assert dest.read_text() == "#!/bin/sh\necho tint\n"
        assert stat.S_IMODE(dest.stat().st_mode) == 0o755

    def test_a_package_directory_copies_its_tracked_files(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        dest = tmp_path / "scripts" / "container-gateway" / "src" / "container_gateway"
        result = _run(env, upstream, str(checkout), PACKAGE_PATH, str(dest))
        assert result.returncode == 0, result.stderr
        assert sorted(p.name for p in dest.iterdir()) == ["__init__.py", "daemon.py"]
        assert stat.S_IMODE((dest / "daemon.py").stat().st_mode) == 0o644

    def test_a_package_refresh_drops_files_the_source_no_longer_has(self, repos, tmp_path: Path) -> None:
        # An earlier copy may hold a module upstream has since removed; left in
        # place, it would still be importable from the refreshed package.
        checkout, upstream, env = repos
        dest = tmp_path / "scripts" / "container-gateway" / "src" / "container_gateway"
        dest.mkdir(parents=True)
        (dest / "removed.py").write_text("OLD = 1\n")
        (dest / "daemon.py").write_text("RUN = 0\n")
        result = _run(env, upstream, str(checkout), PACKAGE_PATH, str(dest))
        assert result.returncode == 0, result.stderr
        assert sorted(p.name for p in dest.iterdir()) == ["__init__.py", "daemon.py"]
        assert (dest / "daemon.py").read_text() == "RUN = 1\n"
        assert [p.name for p in dest.parent.iterdir()] == ["container_gateway"]

    def test_the_checkout_config_runs_no_command(self, repos, tmp_path: Path) -> None:
        # `git status` runs core.fsmonitor; the helper reads nothing from the
        # checkout's repository, so a command configured there never runs.
        checkout, upstream, env = repos
        marker = tmp_path / "fsmonitor-ran"
        monitor = tmp_path / "monitor.sh"
        monitor.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        monitor.chmod(0o755)
        _git(env, checkout, "config", "core.fsmonitor", str(monitor))
        dest = tmp_path / "scripts" / "claude-term-bg.sh"
        result = _run(env, upstream, str(checkout), SCRIPT_PATH, str(dest))
        assert result.returncode == 0, result.stderr
        assert not marker.exists()

    def test_check_prints_hashes_and_copies_nothing(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        result = _run(env, upstream, "--check", str(checkout), SCRIPT_PATH)
        assert result.returncode == 0, result.stderr
        digest = hashlib.sha256(b"#!/bin/sh\necho tint\n").hexdigest()
        assert result.stdout == f"{digest}  {SCRIPT_PATH}\n"


class TestRefuses:
    def _refused(self, result: subprocess.CompletedProcess[str], dest: Path) -> None:
        assert result.returncode == 1, result.stdout + result.stderr
        assert "refused" in result.stderr
        assert not dest.exists()

    def test_a_modified_file(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        (checkout / SCRIPT_PATH).write_text("#!/bin/sh\necho changed\n")
        dest = tmp_path / "out.sh"
        self._refused(_run(env, upstream, str(checkout), SCRIPT_PATH, str(dest)), dest)

    def test_an_untracked_file_under_a_copied_directory(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        (checkout / PACKAGE_PATH / "extra.py").write_text("X = 1\n")
        dest = tmp_path / "pkg"
        self._refused(_run(env, upstream, str(checkout), PACKAGE_PATH, str(dest)), dest)

    def test_an_ignored_file_under_a_copied_directory(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        cache = checkout / PACKAGE_PATH / "__pycache__"
        cache.mkdir()
        (cache / "daemon.cpython-314.pyc").write_bytes(b"\0")
        dest = tmp_path / "pkg"
        self._refused(_run(env, upstream, str(checkout), PACKAGE_PATH, str(dest)), dest)

    def test_a_committed_change_that_is_not_on_upstream_main(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        (checkout / SCRIPT_PATH).write_text("#!/bin/sh\necho local\n")
        _git(env, checkout, "commit", "-q", "-am", "local")
        dest = tmp_path / "out.sh"
        result = _run(env, upstream, str(checkout), SCRIPT_PATH, str(dest))
        self._refused(result, dest)
        assert "differs from 'main'" in result.stderr

    def test_a_checkout_behind_upstream_main(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        ahead = tmp_path / "ahead"
        _git(env, tmp_path, "clone", "-q", str(upstream), str(ahead))
        (ahead / SCRIPT_PATH).write_text("#!/bin/sh\necho newer\n")
        _git(env, ahead, "commit", "-q", "-am", "newer")
        _git(env, ahead, "push", "-q", "origin", "main")
        dest = tmp_path / "out.sh"
        self._refused(_run(env, upstream, str(checkout), SCRIPT_PATH, str(dest)), dest)

    def test_the_marketplace_writable_copy(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        cached = Path(env["HOME"]) / ".cache" / "apache-magpie" / "framework" / "current"
        cached.parent.mkdir(parents=True)
        _git(env, tmp_path, "clone", "-q", str(upstream), str(cached))
        dest = tmp_path / "out.sh"
        result = _run(env, upstream, str(cached), SCRIPT_PATH, str(dest))
        self._refused(result, dest)
        assert "writable copy" in result.stderr

    def test_a_tracked_symlink(self, repos, tmp_path: Path) -> None:
        # install would copy the link's target, which the status and diff
        # checks on <path> never looked at.
        checkout, upstream, env = repos
        outside = tmp_path / "outside.py"
        outside.write_text("UNCHECKED = 1\n")
        (checkout / PACKAGE_PATH / "linked.py").symlink_to(outside)
        _git(env, checkout, "add", PACKAGE_PATH)
        _git(env, checkout, "commit", "-q", "-m", "link")
        _git(env, checkout, "push", "-q", "origin", "main")
        dest = tmp_path / "pkg"
        result = _run(env, upstream, str(checkout), PACKAGE_PATH, str(dest))
        self._refused(result, dest)
        assert "symbolic link" in result.stderr

    def test_an_insteadof_rewrite_in_the_checkout_does_not_redirect_upstream(self, repos, tmp_path: Path) -> None:
        # The checkout's own config is the agent's to write: a rewrite there
        # must not swap upstream for a repository that carries its change.
        checkout, upstream, env = repos
        (checkout / SCRIPT_PATH).write_text("#!/bin/sh\necho planted\n")
        _git(env, checkout, "commit", "-q", "-am", "planted")
        decoy = tmp_path / "decoy.git"
        _git(env, tmp_path, "clone", "-q", "--bare", str(checkout), str(decoy))
        _git(env, checkout, "config", f"url.{decoy}.insteadOf", str(upstream))
        dest = tmp_path / "out.sh"
        result = _run(env, upstream, str(checkout), SCRIPT_PATH, str(dest))
        self._refused(result, dest)
        assert "differs from 'main'" in result.stderr

    def test_an_insteadof_rewrite_in_the_global_config_does_not_redirect_upstream(
        self, repos, tmp_path: Path
    ) -> None:
        # An `include` in ~/.gitconfig can name a file the agent can write, so
        # the fetch reads no global configuration at all.
        checkout, upstream, env = repos
        (checkout / SCRIPT_PATH).write_text("#!/bin/sh\necho planted\n")
        _git(env, checkout, "commit", "-q", "-am", "planted")
        decoy = tmp_path / "decoy.git"
        _git(env, tmp_path, "clone", "-q", "--bare", str(checkout), str(decoy))
        (Path(env["HOME"]) / ".gitconfig").write_text(f'[url "{decoy}"]\n\tinsteadOf = {upstream}\n')
        dest = tmp_path / "out.sh"
        result = _run(env, upstream, str(checkout), SCRIPT_PATH, str(dest))
        self._refused(result, dest)
        assert "differs from 'main'" in result.stderr

    def test_a_directory_below_the_checkout_root(self, repos, tmp_path: Path) -> None:
        checkout, upstream, env = repos
        dest = tmp_path / "out.sh"
        result = _run(env, upstream, str(checkout / "tools"), "agent-isolation/claude-term-bg.sh", str(dest))
        self._refused(result, dest)
