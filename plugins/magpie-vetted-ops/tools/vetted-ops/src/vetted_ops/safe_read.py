#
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
"""
Reading files the agent must not be able to redirect.

The write entry points run outside the sandbox, so every file they act on (the
policy, a body to publish) is read without following a symlink anywhere on its
path, from the very descriptor that was checked.

The three read primitives themselves live in `policy_source`, because that
module has to be importable on its own — `agent-guard` carries a generated copy
of it — and a second implementation of the same safety rule is exactly what must
not exist. They are re-exported here so every existing import keeps working, and
`unlink_regular_file` and `rename_regular_file`, which only this side needs, stay beside them.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from .policy_source import TamperedPath, read_regular_file, symlink_free

__all__ = [
    "TamperedPath",
    "read_regular_file",
    "rename_regular_file",
    "symlink_free",
    "unlink_regular_file",
]


def _parent_fd(target: Path, base: Path) -> tuple[int, str] | None:
    """A descriptor of ``target``'s parent, walked down from ``base`` with ``O_NOFOLLOW``, and the entry name.

    None when ``target`` is not below ``base`` or a directory on the way is not
    one (a symlink swapped in stops the walk). The caller closes the descriptor.
    """
    if base not in target.parents:
        return None
    parts = target.relative_to(base).parts
    dir_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    for name in parts[:-1]:
        try:
            next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
        except OSError:
            os.close(dir_fd)
            return None
        os.close(dir_fd)
        dir_fd = next_fd
    return dir_fd, parts[-1]


def _own_regular_file(name: str, dir_fd: int) -> bool:
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()


def unlink_regular_file(path: Path, root: Path) -> bool:
    """Remove the regular file at ``path`` inside ``root``; True when it was removed.

    ``root`` must already be checked (owned by this user, no symlink on its
    path). Every directory from ``root`` to the file is opened relative to the
    previous one with ``O_NOFOLLOW``, and the entry is examined and unlinked
    relative to its parent's descriptor, so a symlink swapped in anywhere below
    ``root`` stops the walk instead of redirecting the delete. Only a regular
    file this user owns is removed; anything else is left alone.
    """
    found = _parent_fd(Path(os.path.abspath(path)), Path(os.path.abspath(root)))
    if found is None:
        return False
    dir_fd, name = found
    try:
        if not _own_regular_file(name, dir_fd):
            return False
        os.unlink(name, dir_fd=dir_fd)
        return True
    finally:
        os.close(dir_fd)


def rename_regular_file(path: Path, new_name: str, root: Path) -> Path | None:
    """Rename the regular file at ``path`` inside ``root`` to ``new_name`` in the same directory.

    The same walk as `unlink_regular_file`; the new name is linked first and
    the old one removed only then, so an existing ``new_name`` is never
    replaced. Returns the new path, or None when nothing was renamed.
    """
    if not new_name or "/" in new_name or new_name in (".", ".."):
        return None
    target = Path(os.path.abspath(path))
    found = _parent_fd(target, Path(os.path.abspath(root)))
    if found is None:
        return None
    dir_fd, name = found
    try:
        if not _own_regular_file(name, dir_fd):
            return None
        try:
            os.link(name, new_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
        except OSError:
            return None
        os.unlink(name, dir_fd=dir_fd)
        return target.with_name(new_name)
    finally:
        os.close(dir_fd)
