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
"""The magpie-vetted-ops session hook: the stable links, and the copy `vetted-op-checks` runs from."""

import functools
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "link-stable-path.sh"
LAUNCHER = Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup" / "launcher" / "magpie-python"

BASH = "/bin/bash" if os.access("/bin/bash", os.X_OK) else shutil.which("bash") or "bash"


@functools.cache
def _uv_and_python_dir() -> tuple[str, str]:
    """uv, and its Python directory resolved before a test moves ``HOME``."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    python_dir = subprocess.run(
        [uv, "python", "dir", "--no-config", "--color", "never"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return uv, python_dir


def _env(home: Path, root: Path) -> dict[str, str]:
    """The hook's environment on an installed machine: uv and the launcher in ``~/.local/bin``."""
    uv, python_dir = _uv_and_python_dir()
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    # The launcher refuses a uv linked into a temporary directory, so it gets the real one's.
    launcher = bin_dir / "magpie-python"
    if not launcher.exists():
        launcher.write_text(
            f'#!/bin/sh\nPATH="$PATH:{Path(uv).resolve().parent}" exec /bin/sh "{LAUNCHER}" "$@"\n',
            encoding="utf-8",
        )
        launcher.chmod(0o755)
    return {
        **os.environ,
        "HOME": str(home),
        "CLAUDE_PLUGIN_ROOT": str(root),
        "UV_PYTHON_INSTALL_DIR": python_dir,
    }


def _plugin(tmp_path: Path, version: str) -> Path:
    """A read-only plugin root carrying tools/vetted-ops and tools/skill-lock, as the plugin cache does."""
    root = tmp_path / f"plugin-{version}"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{\n  "version": "{version}"\n}}\n')
    (root / "tools" / "vetted-ops").mkdir(parents=True)
    (root / "tools" / "vetted-ops" / "pyproject.toml").write_text('[project]\nname = "vetted-ops"\n')
    (root / "tools" / "skill-lock").mkdir()
    (root / "tools" / "skill-lock" / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return root


def _run(home: Path, root: Path) -> None:
    subprocess.run([BASH, "-p", str(HOOK)], env=_env(home, root), input="", check=True, text=True)


def test_without_the_launcher_nothing_is_published_and_the_fix_is_printed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    root = _plugin(tmp_path, "1.0.0")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)}
    done = subprocess.run(
        [BASH, "-p", str(HOOK)], env=env, input="", capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert "magpie-python) is not installed" in done.stderr
    assert "uv python install 3.14" in done.stderr
    assert f"install -m 0755 {root}/launcher/magpie-python ~/.local/bin/magpie-python" in done.stderr
    assert not (home / ".cache" / "apache-magpie" / "vetted-ops" / "1.0.0").exists()
    # The half-made copy is cleaned up, not left staged.
    assert not list((home / ".local" / "state" / "apache-magpie").glob("vetted-ops.*"))


def test_the_stable_link_still_points_into_the_plugin(tmp_path: Path) -> None:
    """Every command that runs outside the sandbox keeps the path the agent cannot edit."""
    home = tmp_path / "home"
    home.mkdir()
    root = _plugin(tmp_path, "1.0")
    _run(home, root)
    assert os.readlink(home / ".claude" / "magpie" / "vetted-ops") == str(root / "tools" / "vetted-ops")


def test_a_readable_copy_for_the_checks_follows_upgrades(tmp_path: Path) -> None:
    """`vetted-op-checks` runs sandboxed, where only ~/.cache is readable."""
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".cache" / "apache-magpie" / "vetted-ops"
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "current" / "pyproject.toml").is_file()
    assert os.access(base / "current", os.W_OK)  # uvx builds from it
    _run(home, _plugin(tmp_path, "2.0"))
    assert os.readlink(base / "current") == str(base / "2.0")
    assert (base / "2.0" / ".complete").is_file()


def test_a_readable_copy_of_the_write_lock_follows_upgrades(tmp_path: Path) -> None:
    """Skills take the write lock sandboxed, where ~/.claude/magpie is read-denied."""
    home = tmp_path / "home"
    home.mkdir()
    lock = home / ".cache" / "apache-magpie" / "vetted-ops" / "current" / "skill-lock"
    for version in ("1.0", "2.0"):
        _run(home, _plugin(tmp_path, version))
        assert f'version = "{version}"' in (lock / "pyproject.toml").read_text()
        assert os.access(lock, os.W_OK)
        assert not lock.is_symlink()


def test_the_protected_uv_cache_follows_upgrades(tmp_path: Path) -> None:
    """The launcher runs outside the sandbox; its cache must be out of reach there."""
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".local" / "share" / "apache-magpie" / "vetted-ops" / "uv-cache"
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "1.0").is_dir()
    assert os.readlink(base / "current") == str(base / "1.0")
    _run(home, _plugin(tmp_path, "2.0"))
    assert (base / "2.0").is_dir()
    assert os.readlink(base / "current") == str(base / "2.0")


def test_an_older_session_does_not_move_the_cache_link_back(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".local" / "share" / "apache-magpie" / "vetted-ops" / "uv-cache"
    old = _plugin(tmp_path, "1.0.0")
    new = _plugin(tmp_path, "2.0.0")
    _run(home, old)
    _run(home, new)
    _run(home, old)
    assert (base / "1.0.0").is_dir()
    assert (base / "2.0.0").is_dir()
    assert os.readlink(base / "current") == str(base / "2.0.0")


def test_the_cache_link_points_at_the_highest_version(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".local" / "share" / "apache-magpie" / "vetted-ops" / "uv-cache"
    versions = ["0.9.0", "0.10.0", "1.0.0.dev20261214", "1.0.0"]
    plugins = {version: _plugin(tmp_path, version) for version in versions}
    for version in versions:
        _run(home, plugins[version])
        assert os.readlink(base / "current") == str(base / version)
    for version in ["0.9.0", "1.0.0.dev20261214", "0.10.0"]:
        _run(home, plugins[version])
        assert os.readlink(base / "current") == str(base / "1.0.0")


def test_a_real_directory_at_the_cache_current_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    current = home / ".local" / "share" / "apache-magpie" / "vetted-ops" / "uv-cache" / "current"
    current.mkdir(parents=True)
    _run(home, _plugin(tmp_path, "1.0"))
    assert current.is_dir() and not current.is_symlink()


def test_a_real_directory_at_current_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    current = home / ".cache" / "apache-magpie" / "vetted-ops" / "current"
    current.mkdir(parents=True)
    _run(home, _plugin(tmp_path, "1.0"))
    assert current.is_dir() and not current.is_symlink()


def test_a_plugin_without_the_package_copies_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "plugin-bare"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{\n  "version": "1.0"\n}\n')
    _run(home, root)
    assert not (home / ".cache" / "apache-magpie" / "vetted-ops").exists()


def test_a_symlinked_cache_directory_is_never_followed(tmp_path: Path) -> None:
    """The hook runs outside the sandbox in a tree the sandbox can write."""
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".cache" / "apache-magpie").mkdir(parents=True)
    (home / ".cache" / "apache-magpie" / "vetted-ops").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []


def test_a_symlinked_protected_cache_is_never_followed(tmp_path: Path) -> None:
    """A planted cache link must not stop the dispatcher copy or receive writes."""
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    uv_cache = home / ".local" / "share" / "apache-magpie" / "vetted-ops" / "uv-cache"
    uv_cache.parent.mkdir(parents=True)
    uv_cache.symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []
    assert (home / ".cache" / "apache-magpie" / "vetted-ops" / "current").is_dir()


def test_a_planted_symlink_at_the_version_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    base = home / ".cache" / "apache-magpie" / "vetted-ops"
    base.mkdir(parents=True)
    (base / "1.0").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []
    assert not (base / "current").exists()


def test_a_lock_left_without_a_pid_is_reclaimed(tmp_path: Path) -> None:
    """An installer killed between taking the lock and writing its pid must not block the version for good."""
    home = tmp_path / "home"
    base = home / ".cache" / "apache-magpie" / "vetted-ops"
    lock = base / ".lock.1.0"
    lock.mkdir(parents=True)
    old = lock.stat().st_mtime - 120
    os.utime(lock, (old, old))
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "current" / "pyproject.toml").is_file()
    assert not lock.exists()


def test_a_symlinked_staging_directory_is_never_followed(tmp_path: Path) -> None:
    """The copy is staged where the sandbox cannot write; a link planted there is refused, not followed."""
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".local" / "state").mkdir(parents=True)
    (home / ".local" / "state" / "apache-magpie").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []
    assert not (home / ".cache" / "apache-magpie" / "vetted-ops" / "current").exists()


def test_no_staging_directory_is_left_behind(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _run(home, _plugin(tmp_path, "1.0"))
    assert list((home / ".local" / "state" / "apache-magpie").iterdir()) == []


def test_a_link_into_a_checkout_is_left_alone(tmp_path: Path) -> None:
    """A framework checkout links the stable path into its own tools/; the plugin must not undo it."""
    home = tmp_path / "home"
    checkout = tmp_path / "code" / "magpie" / "tools" / "vetted-ops"
    checkout.mkdir(parents=True)
    magpie = home / ".claude" / "magpie"
    magpie.mkdir(parents=True)
    (magpie / "vetted-ops").symlink_to(checkout)
    _run(home, _plugin(tmp_path / "cache", "1.0"))
    assert os.readlink(magpie / "vetted-ops") == str(checkout)


def test_a_snapshot_copy_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    copy = home / ".claude" / "magpie" / "vetted-ops"
    copy.mkdir(parents=True)
    (copy / "pyproject.toml").write_text("snapshot\n")
    _run(home, _plugin(tmp_path, "1.0"))
    assert not copy.is_symlink() and (copy / "pyproject.toml").read_text() == "snapshot\n"


def test_a_link_to_an_older_plugin_version_is_moved(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    old = _plugin(tmp_path / "cache", "1.0")
    _run(home, old)
    new = _plugin(tmp_path / "cache", "2.0")
    _run(home, new)
    assert os.readlink(home / ".claude" / "magpie" / "vetted-ops") == str(new / "tools" / "vetted-ops")


def test_programs_on_the_session_path_are_never_run(tmp_path: Path) -> None:
    """The hook takes its helpers and the launcher from fixed places, whatever PATH holds."""
    home = tmp_path / "home"
    marker = tmp_path / "ran"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    names = "awk bash cat chmod cp dirname find head id ln magpie-python mkdir mktemp mv"
    for name in f"{names} readlink realpath rm sed sleep touch uv".split():
        (bin_dir / name).write_text(f'#!/bin/sh\necho {name} >> "{marker}"\nexit 1\n')
        (bin_dir / name).chmod(0o755)
    for version in ("1.0", "2.0"):  # the second start also compares versions
        env = _env(home, _plugin(tmp_path, version))
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        subprocess.run([BASH, "-p", str(HOOK)], env=env, input="", check=True, text=True)
    assert not marker.exists(), marker.read_text()
    base = home / ".cache" / "apache-magpie" / "vetted-ops"
    assert os.readlink(base / "current") == str(base / "2.0")


def _hook_where_mkdir_shares_locks(tmp_path: Path) -> Path:
    """A copy of the hook whose `mkdir` succeeds on a lock that is there, as two racing calls can on Ubuntu 26.04."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "mkdir").write_text(
        '#!/bin/sh\nfor d in "$@"; do :; done\n'
        'case "${d##*/}" in .lock.* | *.lock) [ -d "$d" ] && exit 0 ;; esac\n'
        'exec /bin/mkdir "$@"\n'
    )
    (bin_dir / "sleep").write_text("#!/bin/sh\n")  # the wait for a held lock, without the waiting
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    hook = tmp_path / "copy" / "tools" / "vetted-ops" / "hooks" / HOOK.name
    hook.parent.mkdir(parents=True)
    text = HOOK.read_text()
    assert text.count("\nPATH=/usr/bin:") == 1
    hook.write_text(text.replace("\nPATH=/usr/bin:", f"\nPATH={bin_dir}:/usr/bin:"))
    shutil.copyfile(HOOK.parents[2] / "plugin-links.sh", tmp_path / "copy" / "tools" / "plugin-links.sh")
    return hook


def test_a_copy_lock_another_session_holds_is_kept(tmp_path: Path) -> None:
    home = tmp_path / "home"
    base = home / ".cache" / "apache-magpie" / "vetted-ops"
    lock = base / ".lock.1.0"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(f"{os.getpid()}\n")
    hook = _hook_where_mkdir_shares_locks(tmp_path)
    env = _env(home, _plugin(tmp_path, "1.0"))
    done = subprocess.run(
        [BASH, "-p", str(hook)], env=env, input="", capture_output=True, check=True, text=True
    )
    assert (lock / "pid").read_text() == f"{os.getpid()}\n"
    assert not (base / "1.0").exists()
    assert ".lock.1.0 is held" in done.stderr


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_a_link_lock_another_session_holds_is_kept(tmp_path: Path, kind: str) -> None:
    """A directory is the lock of an older plugin version."""
    home = tmp_path / "home"
    lock = home / ".claude" / "magpie" / "vetted-ops.lock"
    lock.parent.mkdir(parents=True)
    lock.touch() if kind == "file" else lock.mkdir()
    hook = _hook_where_mkdir_shares_locks(tmp_path)
    env = _env(home, _plugin(tmp_path, "1.0"))
    done = subprocess.run(
        [BASH, "-p", str(hook)], env=env, input="", capture_output=True, check=True, text=True
    )
    assert lock.exists()
    assert not (lock.parent / "vetted-ops").is_symlink()
    assert "vetted-ops.lock is held" in done.stderr


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_a_link_lock_left_by_a_killed_session_is_reclaimed(tmp_path: Path, kind: str) -> None:
    home = tmp_path / "home"
    lock = home / ".claude" / "magpie" / "vetted-ops.lock"
    lock.parent.mkdir(parents=True)
    lock.touch() if kind == "file" else lock.mkdir()
    old = lock.stat().st_mtime - 120
    os.utime(lock, (old, old))
    root = _plugin(tmp_path, "1.0")
    _run(home, root)
    assert (lock.parent / "vetted-ops").readlink() == root / "tools" / "vetted-ops"
    assert not lock.exists()
