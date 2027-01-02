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
"""Atomic edit of `.claude/settings*.json` permission allow-list.

Concurrent writers (notably `setup-isolated-setup-install`, which
writes the same file's `sandbox.filesystem.*` arrays) must not
silently clobber each other. The edit path is:

1. POSIX `fcntl.flock` advisory exclusive lock on the target file.
   If a competing writer replaced (or removed) the file while we
   waited, the lock is on the old inode: drop it and start again on
   the file now at the path (giving up after `_LOCK_ATTEMPTS` tries).
2. Re-parse the file under the lock (so the in-memory copy reflects
   any change a competing writer landed between our audit pass and
   our edit pass).
3. Mutate `permissions.allow[]` in place.
4. Write to a new file, with the target's mode, in a private directory
   under `~/.claude`. Not next to the target: the project's `.claude/` is
   writable inside the agent sandbox, and a command there could open the
   new file before the rename and keep writing to it afterwards.
5. `os.replace(tmp, target)` — atomic on the same filesystem. On another
   filesystem the locked target is rewritten in place instead.
6. Release the lock.

On Windows, apply refuses to edit with ValueError before any filesystem access.

A settings file that is a symbolic link is refused: the edit would
replace the link with a copy of what it points at. So is one whose folder
is a link. The folder is opened once, and the file is created, opened and
replaced relative to it, so a link put in the folder's place meanwhile is
never followed.

The lock is taken on the **target file** itself. Two edit
processes serialize without either losing work
(`sandbox-add-project-root.sh` takes no lock: it replaces the file
with `mv`, which the same-file check above detects); a reader
takes no lock and may briefly observe pre- or post-edit content
but never a partial JSON.

The function preserves every other key in the file verbatim
(indent, ordering, unknown fields) — only `permissions.allow[]`
is touched. Top-level keys are written in their original order.
"""

import errno
import json
import os
import stat
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

# Importing the tool works on Windows, but apply_changes refuses without fcntl.
if sys.platform != "win32":
    import fcntl
else:
    fcntl = None  # type: ignore[assignment]

# Each retry means another writer finished an edit while we waited for the
# lock; give up rather than spin if the file never stops being replaced.
_LOCK_ATTEMPTS = 100


@dataclass(frozen=True)
class EditOutcome:
    added: list[str]
    removed: list[str]
    file_was_created: bool


def _open_folder(folder: Path) -> int:
    """Open `folder` itself, never what a link at that path leads to."""
    try:
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        if folder.is_symlink():
            raise ValueError(f"{folder}: is a symbolic link; pass the path of the real folder") from e
        raise


def _is_file_at(fh: TextIO, name: str, folder_fd: int) -> bool:
    """True when `name` in the open folder is still the file open on `fh`."""
    locked = os.fstat(fh.fileno())
    try:
        current = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return os.path.samestat(locked, current)


def _lock_current(settings_path: Path, folder_fd: int) -> TextIO | None:
    """Open `settings_path`, in its open folder, in r+ mode and take the exclusive lock on it.

    Returns None when, by the time the lock is granted, the path no longer
    names the locked file: another writer's `os.replace` (or a removal)
    landed while we waited, so the lock and the content behind it are stale.
    """
    assert fcntl is not None
    try:
        fd = os.open(settings_path.name, os.O_RDWR | os.O_NOFOLLOW, dir_fd=folder_fd)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise ValueError(
                f"{settings_path}: is a symbolic link; pass the path of the file it points at"
            ) from e
        raise
    fh = os.fdopen(fd, "r+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        if _is_file_at(fh, settings_path.name, folder_fd):
            return fh
    except BaseException:
        fh.close()
        raise
    fh.close()  # closing the descriptor releases its lock
    return None


def apply_changes(
    settings_path: Path,
    additions: Iterable[str],
    removals: Iterable[str],
    create_if_missing: bool = False,
) -> EditOutcome:
    """Apply additions and removals to a settings file's allow list.

    Args:
        settings_path: absolute path to `.claude/settings.json` or
            `.claude/settings.local.json`.
        additions: allow-list entries to add (skipped if already
            present; preserves declaration order otherwise).
        removals: allow-list entries to remove (no-op if absent).
        create_if_missing: when True, create the file with the
            minimum-viable JSON (`{"permissions": {"allow": []}}`)
            if it does not exist. Default False — most callers
            should never be in a state where the file does not
            already exist (the sandbox-allowlist helper would have
            created it).

    Returns:
        `EditOutcome` describing what changed.

    Raises:
        FileNotFoundError: if the file does not exist and
            `create_if_missing` is False.
        ValueError: if the file or its folder is a symbolic link, if the
            file is not valid JSON, or if `permissions.allow` is present
            but not a list, or if fcntl is unavailable.
        RuntimeError: if another writer replaced the file every time
            the lock was granted, `_LOCK_ATTEMPTS` times in a row.
    """
    if fcntl is None:
        raise ValueError(
            "permission-audit edit requires POSIX fcntl.flock; editing is not supported on Windows"
        )

    if create_if_missing:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
    folder_fd = _open_folder(settings_path.parent)
    try:
        return _apply_in_folder(settings_path, folder_fd, additions, removals, create_if_missing)
    finally:
        os.close(folder_fd)


def _apply_in_folder(
    settings_path: Path,
    folder_fd: int,
    additions: Iterable[str],
    removals: Iterable[str],
    create_if_missing: bool,
) -> EditOutcome:
    """`apply_changes` on the settings file in the open folder `folder_fd`."""
    additions_list = list(additions)
    removals_set = set(removals)
    file_was_created = False

    for _attempt in range(_LOCK_ATTEMPTS):
        try:
            locked_fh = _lock_current(settings_path, folder_fd)
        except FileNotFoundError:
            if not create_if_missing:
                raise
            # Exclusive create: a file another writer created meanwhile is
            # kept, locked and edited, never truncated.
            try:
                fd = os.open(
                    settings_path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder_fd
                )
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as created:
                created.write("{}\n")
            file_was_created = True
            continue
        if locked_fh is not None:
            break
    else:
        raise RuntimeError(
            f"{settings_path}: another writer replaced the file each time it was locked "
            f"({_LOCK_ATTEMPTS} attempts); not editing it"
        )

    with locked_fh as fh:
        try:
            fh.seek(0)
            raw = fh.read()
            try:
                data = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError as e:
                raise ValueError(f"{settings_path}: invalid JSON: {e}") from e

            if not isinstance(data, dict):
                raise ValueError(f"{settings_path}: top-level value is not an object")

            perms = data.setdefault("permissions", {})
            if not isinstance(perms, dict):
                raise ValueError(f"{settings_path}: .permissions is not an object")
            allow = perms.setdefault("allow", [])
            if not isinstance(allow, list):
                raise ValueError(f"{settings_path}: .permissions.allow is not a list")

            existing = set(allow)
            removed: list[str] = []
            added: list[str] = []

            if removals_set:
                kept: list[str] = []
                for entry in allow:
                    if entry in removals_set:
                        removed.append(entry)
                    else:
                        kept.append(entry)
                allow[:] = kept
                existing -= removals_set

            for entry in additions_list:
                if entry not in existing:
                    allow.append(entry)
                    existing.add(entry)
                    added.append(entry)

            if not added and not removed:
                return EditOutcome(added=[], removed=[], file_was_created=file_was_created)

            text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
            stage_parent = Path.home() / ".claude"
            stage_parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=stage_parent, prefix=".settings-stage.") as stage:
                staged = Path(stage) / settings_path.name
                staged.write_text(text, encoding="utf-8")
                staged.chmod(stat.S_IMODE(os.fstat(fh.fileno()).st_mode))
                try:
                    os.replace(staged, settings_path.name, dst_dir_fd=folder_fd)
                except OSError as e:
                    if e.errno != errno.EXDEV:
                        raise
                    fh.seek(0)
                    fh.write(text)
                    fh.truncate()
                    fh.flush()

            return EditOutcome(added=added, removed=removed, file_was_created=file_was_created)
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
