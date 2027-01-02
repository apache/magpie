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
import errno
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from permission_audit import edit
from permission_audit.edit import apply_changes

if sys.platform != "win32":
    import fcntl
else:  # Windows has no fcntl; the advisory-lock tests are POSIX-only
    fcntl = None  # type: ignore[assignment]

_POSIX_FLOCK_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="fcntl.flock is POSIX-only")
pytestmark = _POSIX_FLOCK_ONLY


@pytest.fixture(autouse=True)
def home(tmp_path_factory, monkeypatch) -> Path:
    """A home of its own: the edit stages its output under ``~/.claude``."""
    path = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(path))
    return path


def _write_settings(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def test_add_appends_new_entry_in_order(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(git status *)"]}})
    outcome = apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert outcome.added == ["Bash(lychee *)"]
    assert outcome.removed == []
    final = json.loads(p.read_text())["permissions"]["allow"]
    assert final == ["Bash(git status *)", "Bash(lychee *)"]


def test_add_existing_entry_is_noop(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(lychee *)"]}})
    outcome = apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert outcome.added == []
    final = json.loads(p.read_text())["permissions"]["allow"]
    assert final == ["Bash(lychee *)"]


def test_remove_drops_first_and_subsequent_duplicates(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(
        p,
        {"permissions": {"allow": ["Bash(uv run *)", "Bash(git status *)", "Bash(uv run *)"]}},
    )
    outcome = apply_changes(p, additions=[], removals=["Bash(uv run *)"])
    # Both duplicates removed.
    assert outcome.removed == ["Bash(uv run *)", "Bash(uv run *)"]
    final = json.loads(p.read_text())["permissions"]["allow"]
    assert final == ["Bash(git status *)"]


def test_remove_absent_entry_is_noop(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(git status *)"]}})
    outcome = apply_changes(p, additions=[], removals=["Bash(uv run *)"])
    assert outcome.removed == []
    assert outcome.added == []
    # File untouched.
    final = json.loads(p.read_text())["permissions"]["allow"]
    assert final == ["Bash(git status *)"]


def test_unrelated_keys_preserved(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(
        p,
        {
            "extraKnownMarketplaces": {"foo": "bar"},
            "permissions": {"allow": ["Bash(uv run *)"], "deny": ["Bash(rm -rf /)"]},
            "hooks": {"PostToolUse": [{"matcher": "X", "hooks": []}]},
        },
    )
    apply_changes(p, additions=["Bash(lychee *)"], removals=["Bash(uv run *)"])
    final = json.loads(p.read_text())
    assert final["extraKnownMarketplaces"] == {"foo": "bar"}
    assert final["permissions"]["deny"] == ["Bash(rm -rf /)"]
    assert final["hooks"] == {"PostToolUse": [{"matcher": "X", "hooks": []}]}
    assert final["permissions"]["allow"] == ["Bash(lychee *)"]


def test_missing_file_raises_unless_create(tmp_path):
    p = tmp_path / "absent.json"
    with pytest.raises(FileNotFoundError):
        apply_changes(p, additions=["x"], removals=[])
    outcome = apply_changes(p, additions=["x"], removals=[], create_if_missing=True)
    assert outcome.file_was_created is True
    assert outcome.added == ["x"]


def test_a_created_file_is_private_whatever_the_umask(tmp_path):
    p = tmp_path / "settings.json"
    old = os.umask(0)
    try:
        apply_changes(p, additions=["x"], removals=[], create_if_missing=True)
    finally:
        os.umask(old)
    assert p.stat().st_mode & 0o777 == 0o600


def test_invalid_json_raises_value_error(tmp_path):
    p = tmp_path / "settings.local.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        apply_changes(p, additions=["x"], removals=[])


def test_non_object_top_level_raises(tmp_path):
    p = tmp_path / "settings.local.json"
    p.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="not an object"):
        apply_changes(p, additions=["x"], removals=[])


def test_allow_not_a_list_raises(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": "not-a-list"}})
    with pytest.raises(ValueError, match="not a list"):
        apply_changes(p, additions=["x"], removals=[])


def test_no_changes_does_not_rewrite_file(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(lychee *)"]}})
    mtime_before = p.stat().st_mtime_ns
    outcome = apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert outcome.added == []
    assert outcome.removed == []
    # File should not have been rewritten — same mtime.
    assert p.stat().st_mtime_ns == mtime_before


def _before_first_lock(monkeypatch, competing_writer: Callable[[], object]) -> list[int]:
    """Run `competing_writer` once, after the edit has opened the file but
    before its exclusive lock is granted: the window in which another
    process can replace or remove the file. Returns the list of descriptors
    the edit asked to lock, one per attempt."""
    real_flock = fcntl.flock
    attempts: list[int] = []
    in_competitor = False

    def flock(fd, operation):
        nonlocal in_competitor
        if operation == fcntl.LOCK_EX and not in_competitor:
            attempts.append(fd)
            if len(attempts) == 1:
                in_competitor = True
                try:
                    competing_writer()
                finally:
                    in_competitor = False
        return real_flock(fd, operation)

    monkeypatch.setattr(fcntl, "flock", flock)
    return attempts


def test_writer_that_replaced_the_file_while_we_waited_is_not_lost(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    attempts = _before_first_lock(monkeypatch, lambda: apply_changes(p, additions=["A"], removals=[]))
    outcome = apply_changes(p, additions=["B"], removals=[])
    assert outcome.added == ["B"]
    assert json.loads(p.read_text())["permissions"]["allow"] == ["A", "B"]
    assert len(attempts) == 2  # the stale lock was dropped and retaken on the new file
    assert list(tmp_path.glob("*.tmp.*")) == []


def test_file_removed_while_we_waited_raises(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    _before_first_lock(monkeypatch, p.unlink)
    with pytest.raises(FileNotFoundError):
        apply_changes(p, additions=["A"], removals=[])
    assert not p.exists()


def test_file_removed_while_we_waited_is_recreated_when_allowed(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    attempts = _before_first_lock(monkeypatch, p.unlink)
    outcome = apply_changes(p, additions=["A"], removals=[], create_if_missing=True)
    assert outcome.file_was_created is True
    assert outcome.added == ["A"]
    assert json.loads(p.read_text()) == {"permissions": {"allow": ["A"]}}
    assert len(attempts) == 2


def test_a_file_created_by_another_writer_after_the_check_is_kept(tmp_path, monkeypatch):
    # The file does not exist when first opened, but another writer creates it,
    # with its own entries, before we create ours: it must be edited, not wiped.
    p = tmp_path / "settings.local.json"
    real_open = os.open

    def competing_create_then_open(path, flags, *args, **kwargs):
        if flags & os.O_EXCL and path == p.name:
            _write_settings(p, {"permissions": {"allow": ["theirs"], "deny": ["keep-me"]}})
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(edit.os, "open", competing_create_then_open)
    outcome = apply_changes(p, additions=["ours"], removals=[], create_if_missing=True)
    monkeypatch.undo()
    assert outcome.file_was_created is False
    assert json.loads(p.read_text()) == {"permissions": {"allow": ["theirs", "ours"], "deny": ["keep-me"]}}


def test_gives_up_when_every_lock_lands_on_a_replaced_file(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    real_flock = fcntl.flock
    attempts = 0

    def replace_then_lock(fd, operation):
        nonlocal attempts
        if operation == fcntl.LOCK_EX:
            attempts += 1
            fresh = tmp_path / "fresh.json"
            _write_settings(fresh, {"permissions": {"allow": [f"X{attempts}"]}})
            os.replace(fresh, p)
        return real_flock(fd, operation)

    monkeypatch.setattr(fcntl, "flock", replace_then_lock)
    with pytest.raises(RuntimeError, match="replaced the file each time"):
        apply_changes(p, additions=["A"], removals=[])
    assert attempts == edit._LOCK_ATTEMPTS
    assert json.loads(p.read_text())["permissions"]["allow"] == [f"X{attempts}"]


def test_failure_after_lock_closes_the_file(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    attempts = _before_first_lock(monkeypatch, lambda: None)

    def failing_check(fh, name, folder_fd):
        raise PermissionError(13, "Permission denied", name)

    monkeypatch.setattr(edit, "_is_file_at", failing_check)
    with pytest.raises(PermissionError) as excinfo:
        apply_changes(p, additions=["A"], removals=[])
    monkeypatch.undo()
    # `excinfo` keeps the traceback, and with it the helper's frame, alive:
    # only an explicit close releases the descriptor (and its lock) here.
    assert excinfo.traceback
    with pytest.raises(OSError) as closed:
        os.fstat(attempts[0])
    assert closed.value.errno == errno.EBADF
    assert json.loads(p.read_text()) == {"permissions": {"allow": []}}


@pytest.mark.parametrize("target_exists", [True, False])
def test_a_linked_settings_file_is_refused(tmp_path, target_exists):
    target = tmp_path / "target.json"
    if target_exists:
        _write_settings(target, {"key": "value"})
    p = tmp_path / "settings.local.json"
    p.symlink_to(target)
    with pytest.raises(ValueError, match="symbolic link"):
        apply_changes(p, additions=["Bash(lychee *)"], removals=[], create_if_missing=True)
    assert p.is_symlink()
    assert target.exists() is target_exists


def test_a_linked_folder_is_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    target = real / "settings.json"
    _write_settings(target, {"key": "value"})
    folder = tmp_path / ".claude"
    folder.symlink_to(real)
    with pytest.raises(ValueError, match="symbolic link"):
        apply_changes(folder / "settings.json", additions=["A"], removals=[], create_if_missing=True)
    assert json.loads(target.read_text()) == {"key": "value"}


@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
@pytest.mark.parametrize("moment", ["lock", "replace"])
def test_a_folder_swapped_for_a_link_is_not_followed(tmp_path, monkeypatch, home, name, moment):
    folder, moved = tmp_path / ".claude", tmp_path / "moved"
    folder.mkdir()
    _write_settings(folder / name, {"permissions": {"allow": []}})
    linked = tmp_path / "linked"
    linked.mkdir()
    _write_settings(linked / name, {"mine": True})
    replace = os.replace

    def swap():
        folder.rename(moved)
        folder.symlink_to(linked)

    def swap_then_replace(source, target, **kwargs):
        swap()
        replace(source, target, **kwargs)

    if moment == "lock":
        _before_first_lock(monkeypatch, swap)
    else:
        monkeypatch.setattr(edit.os, "replace", swap_then_replace)
    apply_changes(folder / name, additions=["A"], removals=[])
    assert json.loads((linked / name).read_text()) == {"mine": True}
    assert json.loads((moved / name).read_text()) == {"permissions": {"allow": ["A"]}}


def test_an_edit_writes_to_a_new_file_and_keeps_the_mode(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    p.chmod(0o640)
    other = tmp_path / "other"
    other.write_text("unchanged")
    (tmp_path / f"{p.name}.tmp.{os.getpid()}").symlink_to(other)
    apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert not p.is_symlink()
    assert p.stat().st_mode & 0o777 == 0o640
    assert other.read_text() == "unchanged"
    assert len(list(tmp_path.iterdir())) == 3


def test_the_new_file_is_staged_outside_the_project(tmp_path, monkeypatch, home):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    staged = []
    replace = os.replace

    def record(source, target, **kwargs):
        staged.append(Path(source))
        replace(source, target, **kwargs)

    monkeypatch.setattr(edit.os, "replace", record)
    apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert staged[0].is_relative_to(home / ".claude")
    assert list((home / ".claude").iterdir()) == []


def test_a_target_on_another_filesystem_is_rewritten_in_place(tmp_path, monkeypatch):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(a-long-entry-that-goes *)"]}})
    inode = p.stat().st_ino

    def other_filesystem(*args, **kwargs):
        raise OSError(errno.EXDEV, "cross-device link")

    monkeypatch.setattr(edit.os, "replace", other_filesystem)
    apply_changes(p, additions=["B"], removals=["Bash(a-long-entry-that-goes *)"])
    assert json.loads(p.read_text()) == {"permissions": {"allow": ["B"]}}
    assert p.stat().st_ino == inode


def test_a_failed_replace_leaves_no_temporary_file(tmp_path, monkeypatch, home):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})

    def fail(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(edit.os, "replace", fail)
    with pytest.raises(PermissionError):
        apply_changes(p, additions=["Bash(lychee *)"], removals=[])
    assert list(tmp_path.iterdir()) == [p]
    assert list((home / ".claude").iterdir()) == []
