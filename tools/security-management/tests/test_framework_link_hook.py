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
"""The magpie-security-tools session hook: a writable framework copy per version."""

import functools
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "link-framework-path.sh"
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
    root = tmp_path / f"plugin-{version}"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{\n  "version": "{version}"\n}}\n')
    (root / "tools" / "demo").mkdir(parents=True)
    (root / "tools" / "demo" / "pyproject.toml").write_text('[project]\nname = "demo"\n')
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return root


def _run(home: Path, root: Path) -> None:
    subprocess.run([BASH, "-p", HOOK.as_posix()], env=_env(home, root), input="", check=True, text=True)


def test_the_copy_is_writable_and_current_follows_upgrades(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    base = home / ".cache" / "apache-magpie" / "framework"
    _run(home, _plugin(tmp_path, "1.0"))
    project = base / "current" / "tools" / "demo"
    assert (project / "pyproject.toml").is_file()
    assert os.access(project, os.W_OK)  # uv run writes .venv and uv.lock here
    _run(home, _plugin(tmp_path, "2.0"))
    assert os.readlink(base / "current") == str(base / "2.0")


def test_the_organization_manifests_ship_under_the_framework_root(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "plugin-org"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{\n  "version": "1.0"\n}\n')
    (root / "tools").mkdir()
    (root / "organizations" / "ASF").mkdir(parents=True)
    (root / "organizations" / "ASF" / "organization.md").write_text("cve_authority:\n  tool: vulnogram\n")
    _run(home, root)
    current = home / ".cache" / "apache-magpie" / "framework" / "current"
    assert (current / "organizations" / "ASF" / "organization.md").is_file()


def test_a_real_directory_at_current_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    current = home / ".cache" / "apache-magpie" / "framework" / "current"
    current.mkdir(parents=True)
    _run(home, _plugin(tmp_path, "1.0"))
    assert current.is_dir() and not current.is_symlink()


def test_concurrent_first_starts_publish_one_tree(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    root = _plugin(tmp_path, "1.0")
    env = _env(home, root)
    # Eight, not four: `ln -sfn` on one link from several sessions used to lose
    # the race with "File exists" about once in four rounds of eight.
    runs = [
        subprocess.Popen(
            [BASH, "-p", HOOK.as_posix()],
            env=env,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(8)
    ]
    errors = [r.communicate()[1] for r in runs]
    assert [r.returncode for r in runs] == [0] * 8, errors
    base = home / ".cache" / "apache-magpie" / "framework"
    assert (base / "1.0" / ".complete").is_file()
    assert not list(base.glob(".staging.*")) or all(
        (p / ".complete").is_file() for p in base.glob(".staging.*")
    )
    assert not (base / ".lock.1.0").exists()


def test_concurrent_versions_keep_both_links_on_the_newer_install(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    old, new = _plugin(tmp_path, "0.9.0"), _plugin(tmp_path, "0.10.0")
    runs = [
        subprocess.Popen(
            [BASH, "-p", HOOK.as_posix()],
            env=_env(home, root),
            stdin=subprocess.DEVNULL,
        )
        for root in (new, old, new, old)
    ]
    assert [run.wait(timeout=10) for run in runs] == [0] * len(runs)
    assert (home / ".claude" / "magpie" / "security-tools").readlink() == new / "tools"
    base = home / ".cache" / "apache-magpie" / "framework"
    assert (base / "current").readlink() == base / "0.10.0"


def test_a_lock_left_by_a_killed_installer_is_reclaimed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    base = home / ".cache" / "apache-magpie" / "framework"
    lock = base / ".lock.1.0"
    lock.mkdir(parents=True)
    dead = subprocess.run(
        ["bash", "-c", "echo $$"], capture_output=True, text=True, check=True
    ).stdout.strip()
    (lock / "pid").write_text(dead)
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "1.0" / ".complete").is_file()
    assert not lock.exists()


def test_the_stable_path_names_the_plugin_tools(tmp_path: Path) -> None:
    home = tmp_path / "home"
    old, new = _plugin(tmp_path, "1.0.0"), _plugin(tmp_path, "1.1.0")
    _run(home, old)
    stable = home / ".claude" / "magpie" / "security-tools"
    assert stable.is_symlink() and Path(os.readlink(stable)) == old / "tools"
    _run(home, new)
    assert Path(os.readlink(stable)) == new / "tools"


def test_external_link_is_preserved_only_while_its_target_exists(tmp_path: Path) -> None:
    home = tmp_path / "home"
    stable = home / ".claude" / "magpie" / "security-tools"
    stable.parent.mkdir(parents=True)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    stable.symlink_to(checkout)
    root = _plugin(tmp_path, "1.0")
    _run(home, root)
    assert stable.readlink() == checkout
    checkout.rmdir()
    _run(home, root)
    assert stable.readlink() == root / "tools"


def test_a_real_directory_at_the_stable_path_is_left_alone(tmp_path: Path) -> None:
    home = tmp_path / "home"
    stable = home / ".claude" / "magpie" / "security-tools"
    stable.mkdir(parents=True)
    (stable / "keep").write_text("mine")
    _run(home, _plugin(tmp_path, "1.0.0"))
    assert not stable.is_symlink() and (stable / "keep").read_text() == "mine"
    # The framework copy is still made.
    assert (home / ".cache" / "apache-magpie" / "framework" / "current").is_symlink()


def test_a_symlinked_cache_directory_is_left_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    base = home / ".cache" / "apache-magpie" / "framework"
    base.parent.mkdir(parents=True)
    base.symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert base.is_symlink() and list(elsewhere.iterdir()) == []


def test_a_symlinked_version_directory_is_left_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "keep").mkdir(parents=True)
    base = home / ".cache" / "apache-magpie" / "framework"
    base.mkdir(parents=True)
    (base / "1.0").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "1.0").is_symlink() and [p.name for p in elsewhere.iterdir()] == ["keep"]
    assert not (base / "current").exists()


def test_a_symlinked_parent_of_the_stable_path_is_left_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "magpie").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0.0"))
    assert list(elsewhere.iterdir()) == []
    # The framework copy is still made.
    assert (home / ".cache" / "apache-magpie" / "framework" / "current").is_symlink()


def test_a_symlinked_parent_of_the_cache_directory_is_left_untouched(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".cache").mkdir(parents=True)
    (home / ".cache" / "apache-magpie").symlink_to(elsewhere)
    _run(home, _plugin(tmp_path, "1.0"))
    assert list(elsewhere.iterdir()) == []


def _hook_with_stub(tmp_path: Path, name: str, body: str) -> Path:
    """A copy of the hook whose fixed PATH starts with a `name` that runs the real one, then `body` once."""
    real = shutil.which(name)
    assert real
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / name
    done = tmp_path / "swapped"
    stub.write_text(f'#!/bin/sh\n{real} "$@" || exit $?\nif [ ! -e "{done}" ]; then\n{body}\nfi\n')
    stub.chmod(0o755)
    hook = tmp_path / "copy" / "tools" / "security-management" / "hooks" / HOOK.name
    hook.parent.mkdir(parents=True)
    text = HOOK.read_text()
    assert text.count("\nPATH=/usr/bin:") == 1
    hook.write_text(text.replace("\nPATH=/usr/bin:", f"\nPATH={bin_dir}:/usr/bin:"))
    shutil.copyfile(HOOK.parents[2] / "plugin-links.sh", tmp_path / "copy" / "tools" / "plugin-links.sh")
    return hook


def _wrap_launcher(home: Path, body: str) -> None:
    """Make the installed launcher run `body` (with the arguments it was given) before the real one."""
    launcher = home / ".local" / "bin" / "magpie-python"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f'#!/bin/sh\n{body}\nexec "{LAUNCHER}" "$@"\n')
    launcher.chmod(0o755)


def test_a_parent_swapped_after_mkdir_is_not_written_through(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "magpie").mkdir(parents=True)
    # Once ~/.claude/magpie exists, ~/.claude becomes a link to another tree.
    hook = _hook_with_stub(
        tmp_path,
        "mkdir",
        f'case "$*" in *"/.claude/magpie"*) : > "{tmp_path / "swapped"}"; '
        f'mv "$HOME/.claude" "$HOME/.claude-real"; ln -s "{elsewhere}" "$HOME/.claude" ;; esac',
    )
    env = _env(home, _plugin(tmp_path, "1.0.0"))
    subprocess.run([BASH, "-p", str(hook)], env=env, input="", check=True, text=True)
    assert (tmp_path / "swapped").exists()
    assert list((elsewhere / "magpie").iterdir()) == []


def test_a_parent_swapped_while_copying_is_not_written_through(tmp_path: Path) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    # At the copy, ~/.cache/apache-magpie becomes a link to a copy of itself elsewhere.
    _wrap_launcher(
        home,
        f'cp -R "$HOME/.cache/apache-magpie" "{elsewhere}/am"; '
        f'mv "$HOME/.cache/apache-magpie" "$HOME/.cache/am-real"; '
        f'ln -s "{elsewhere}/am" "$HOME/.cache/apache-magpie"',
    )
    _run(home, _plugin(tmp_path, "1.0"))
    assert (elsewhere / "am" / "framework").is_dir()
    assert not (elsewhere / "am" / "framework" / "1.0").exists()
    assert not (elsewhere / "am" / "framework" / "current").exists()


def test_a_link_at_the_version_is_never_moved_into(tmp_path: Path) -> None:
    """The copy is renamed onto the name itself; a link that appears there is left, not followed."""
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _wrap_launcher(home, f'ln -s "{elsewhere}" "$HOME/.cache/apache-magpie/framework/1.0"')
    out = _run_out(home, _plugin(tmp_path, "1.0"))
    base = home / ".cache" / "apache-magpie" / "framework"
    assert (base / "1.0").is_symlink() and list(elsewhere.iterdir()) == []
    assert not (base / "current").exists() and not list(base.glob(".staging.*"))
    assert "were not copied" in json.loads(out)["systemMessage"]


def test_the_lock_pid_is_never_written_through_a_link(tmp_path: Path) -> None:
    home = tmp_path / "home"
    keep = tmp_path / "keep"
    keep.write_text("mine")
    # As soon as the lock directory exists, its pid file is a link to another file.
    hook = _hook_with_stub(
        tmp_path,
        "mkdir",
        f'case "$*" in *".lock.1.0") : > "{tmp_path / "swapped"}"; '
        f'for d in "$@"; do :; done; ln -s "{keep}" "$d/pid" ;; esac',
    )
    env = _env(home, _plugin(tmp_path, "1.0"))
    subprocess.run([BASH, "-p", str(hook)], env=env, input="", check=True, text=True)
    assert (tmp_path / "swapped").exists()
    assert keep.read_text() == "mine"


def _copy_program() -> str:
    return HOOK.read_text().split("copy_framework='", 1)[1].split("\n'\n", 1)[0]


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_the_copy_writes_through_no_link(tmp_path: Path, kind: str) -> None:
    """A link that appears in the unfinished copy is refused, and what it names is unchanged."""
    root = _plugin(tmp_path, "1.0")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "pyproject.toml").write_text("mine")
    base = tmp_path / "base"
    base.mkdir()
    # Add the link right after the copy has made the directory it belongs in.
    name, target = (
        ("tools", elsewhere) if kind == "directory" else ("pyproject.toml", elsewhere / "pyproject.toml")
    )
    parent = ".staging." if kind == "directory" else "demo"
    program = (
        "import os\nmkdir = os.mkdir\n"
        "def adding(path, *args, dir_fd=None, **kwargs):\n"
        "    mkdir(path, *args, dir_fd=dir_fd, **kwargs)\n"
        f"    if path.startswith({parent!r}):\n"
        "        made = os.open(path, os.O_RDONLY, dir_fd=dir_fd)\n"
        f"        os.symlink({str(target)!r}, {name!r}, dir_fd=made)\n"
        "        os.close(made)\n"
        "os.mkdir = adding\n" + _copy_program()
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", program, str(root), "1.0"],
        cwd=base,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1 and "File exists" in done.stderr, done.stderr
    assert (elsewhere / "pyproject.toml").read_text() == "mine"
    assert [p.name for p in elsewhere.iterdir()] == ["pyproject.toml"]
    assert list(base.iterdir()) == []


def test_an_incomplete_copy_is_replaced(tmp_path: Path) -> None:
    home = tmp_path / "home"
    left = home / ".cache" / "apache-magpie" / "framework" / "1.0"
    (left / "tools").mkdir(parents=True)
    (left / "stale").write_text("old")
    _run(home, _plugin(tmp_path, "1.0"))
    assert (left / ".complete").is_file() and not (left / "stale").exists()


def test_without_the_launcher_nothing_is_copied_and_the_user_is_told(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = _plugin(tmp_path, "1.0")
    env = _env(home, root)
    (home / ".local" / "bin" / "magpie-python").unlink()
    done = subprocess.run(
        [BASH, "-p", str(HOOK)], env=env, input="", check=True, text=True, capture_output=True
    )
    message = json.loads(done.stdout)["systemMessage"]
    assert "magpie-python) is not installed" in message and "uv python install 3.14" in message
    base = home / ".cache" / "apache-magpie" / "framework"
    assert list(base.iterdir()) == []
    # The link into the plugin itself needs no launcher.
    assert (home / ".claude" / "magpie" / "security-tools").readlink() == root / "tools"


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
    base = home / ".cache" / "apache-magpie" / "framework"
    assert os.readlink(base / "current") == str(base / "2.0")


def _run_out(home: Path, root: Path, trusted: str | None = None) -> str:
    env = _env(home, root)
    env.pop("MAGPIE_TRUSTED_SYMLINK_DIRS", None)
    if trusted is not None:
        env["MAGPIE_TRUSTED_SYMLINK_DIRS"] = trusted
    return subprocess.run(
        [BASH, "-p", str(HOOK)], env=env, input="", check=True, text=True, capture_output=True
    ).stdout


def _linked_cache(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".cache").mkdir(parents=True)
    (home / ".cache" / "apache-magpie").symlink_to(elsewhere)
    return home, elsewhere


def test_a_refusal_is_shown_to_the_user_with_the_opt_out(tmp_path: Path) -> None:
    home, elsewhere = _linked_cache(tmp_path)
    out = _run_out(home, _plugin(tmp_path, "1.0"))
    message = json.loads(out)["systemMessage"]
    assert str(home / ".cache" / "apache-magpie") in message
    assert "MAGPIE_TRUSTED_SYMLINK_DIRS" in message
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("spelling", ["absolute", "tilde", "trailing slash"])
def test_a_listed_symlink_is_used(tmp_path: Path, spelling: str) -> None:
    home, elsewhere = _linked_cache(tmp_path)
    listed = {
        "absolute": str(home / ".cache" / "apache-magpie"),
        "tilde": "~/.cache/apache-magpie",
        "trailing slash": f"{home / '.cache' / 'apache-magpie'}/",
    }[spelling]
    out = _run_out(home, _plugin(tmp_path, "1.0"), trusted=f"/unrelated:{listed}")
    assert out == ""
    assert (elsewhere / "framework" / "1.0" / ".complete").is_file()
    assert (elsewhere / "framework" / "current").is_symlink()


def test_listing_a_parent_does_not_trust_a_link_below_it(tmp_path: Path) -> None:
    home, elsewhere = _linked_cache(tmp_path)
    out = _run_out(home, _plugin(tmp_path, "1.0"), trusted=str(home / ".cache"))
    assert "MAGPIE_TRUSTED_SYMLINK_DIRS" in json.loads(out)["systemMessage"]
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("listed", ["~/.claude/magpie", "~/.claude", "~/.claude/magpie/security-tools"])
def test_the_opt_out_never_applies_under_the_claude_directory(tmp_path: Path, listed: str) -> None:
    home = tmp_path / "home"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "magpie").symlink_to(elsewhere)
    out = _run_out(home, _plugin(tmp_path, "1.0.0"), trusted=listed)
    assert list(elsewhere.iterdir()) == []
    message = json.loads(out)["systemMessage"]
    assert "must be real directories" in message
    assert "MAGPIE_TRUSTED_SYMLINK_DIRS" not in message
    # The opt-out still covers the writable copy in the same run.
    assert (home / ".cache" / "apache-magpie" / "framework" / "current").is_symlink()


def test_a_listed_cache_link_still_works_beside_a_listed_claude_path(tmp_path: Path) -> None:
    home, elsewhere = _linked_cache(tmp_path)
    trusted = f"~/.claude/magpie:{home / '.cache' / 'apache-magpie'}"
    out = _run_out(home, _plugin(tmp_path, "1.0"), trusted=trusted)
    assert out == ""
    assert (elsewhere / "framework" / "1.0" / ".complete").is_file()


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
    hook = tmp_path / "copy" / "tools" / "security-management" / "hooks" / HOOK.name
    hook.parent.mkdir(parents=True)
    text = HOOK.read_text()
    assert text.count("\nPATH=/usr/bin:") == 1
    hook.write_text(text.replace("\nPATH=/usr/bin:", f"\nPATH={bin_dir}:/usr/bin:"))
    shutil.copyfile(HOOK.parents[2] / "plugin-links.sh", tmp_path / "copy" / "tools" / "plugin-links.sh")
    return hook


def test_a_copy_lock_another_session_holds_is_kept(tmp_path: Path) -> None:
    home = tmp_path / "home"
    base = home / ".cache" / "apache-magpie" / "framework"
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


def test_a_copy_lock_left_without_a_pid_is_reclaimed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    base = home / ".cache" / "apache-magpie" / "framework"
    lock = base / ".lock.1.0"
    lock.mkdir(parents=True)
    old = lock.stat().st_mtime - 120
    os.utime(lock, (old, old))
    _run(home, _plugin(tmp_path, "1.0"))
    assert (base / "1.0" / ".complete").is_file()
    assert not lock.exists()
