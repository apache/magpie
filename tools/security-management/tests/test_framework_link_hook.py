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

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "link-framework-path.sh"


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
    env = {**os.environ, "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)}
    subprocess.run(["bash", HOOK.as_posix()], env=env, input="", check=True, text=True)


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
    env = {**os.environ, "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)}
    # Eight, not four: `ln -sfn` on one link from several sessions used to lose
    # the race with "File exists" about once in four rounds of eight.
    runs = [
        subprocess.Popen(
            ["bash", HOOK.as_posix()], env=env, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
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
            ["bash", HOOK.as_posix()],
            env={**os.environ, "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)},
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


def _stub(bin_dir: Path, name: str, body: str) -> None:
    """A `name` on PATH that runs the real one, then `body` once."""
    real = shutil.which(name)
    assert real
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / name
    stub.write_text(f'#!/bin/sh\n{real} "$@" || exit $?\nif [ ! -e "$SWAP_DONE" ]; then\n{body}\nfi\n')
    stub.chmod(0o755)


def _run_with(home: Path, root: Path, bin_dir: Path, tmp_path: Path) -> None:
    env = {
        **os.environ,
        "HOME": str(home),
        "CLAUDE_PLUGIN_ROOT": str(root),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "SWAP_DONE": str(tmp_path / "swapped"),
    }
    subprocess.run(["bash", str(HOOK)], env=env, input="", check=True, text=True)


def test_a_parent_swapped_after_mkdir_is_not_written_through(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "magpie").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    # Once ~/.claude/magpie exists, ~/.claude becomes a link to another tree.
    _stub(
        bin_dir,
        "mkdir",
        f'case "$*" in *"/.claude/magpie"*) : > "$SWAP_DONE"; '
        f'{shutil.which("mv")} "$HOME/.claude" "$HOME/.claude-real"; '
        f'{shutil.which("ln")} -s "{elsewhere}" "$HOME/.claude" ;; esac',
    )
    _run_with(home, _plugin(tmp_path, "1.0.0"), bin_dir, tmp_path)
    assert (tmp_path / "swapped").exists()
    assert list((elsewhere / "magpie").iterdir()) == []


def test_a_parent_swapped_while_copying_is_not_written_through(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    bin_dir = tmp_path / "bin"
    # During the copy, ~/.cache/apache-magpie becomes a link to a copy of itself elsewhere.
    _stub(
        bin_dir,
        "cp",
        f': > "$SWAP_DONE"; {shutil.which("cp")} -R "$HOME/.cache/apache-magpie" "{elsewhere}/am"; '
        f'{shutil.which("mv")} "$HOME/.cache/apache-magpie" "$HOME/.cache/am-real"; '
        f'{shutil.which("ln")} -s "{elsewhere}/am" "$HOME/.cache/apache-magpie"',
    )
    _run_with(home, _plugin(tmp_path, "1.0"), bin_dir, tmp_path)
    assert (tmp_path / "swapped").exists()
    assert not (elsewhere / "am" / "framework" / "1.0").exists()
    assert not (elsewhere / "am" / "framework" / "current").exists()


def _run_out(home: Path, root: Path, trusted: str | None = None) -> str:
    env = {**os.environ, "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)}
    env.pop("MAGPIE_TRUSTED_SYMLINK_DIRS", None)
    if trusted is not None:
        env["MAGPIE_TRUSTED_SYMLINK_DIRS"] = trusted
    return subprocess.run(
        ["bash", str(HOOK)], env=env, input="", check=True, text=True, capture_output=True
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
