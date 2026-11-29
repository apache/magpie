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
`unlink_regular_file`, which only this side needs, stays beside them.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from .policy_source import TamperedPath, read_regular_file, symlink_free

__all__ = ["TamperedPath", "read_regular_file", "symlink_free", "unlink_regular_file"]


def unlink_regular_file(path: Path, root: Path) -> bool:
    """Remove the regular file at ``path`` inside ``root``; True when it was removed.

    ``root`` must already be checked (owned by this user, no symlink on its
    path). Every directory from ``root`` to the file is opened relative to the
    previous one with ``O_NOFOLLOW``, and the entry is examined and unlinked
    relative to its parent's descriptor, so a symlink swapped in anywhere below
    ``root`` stops the walk instead of redirecting the delete. Only a regular
    file this user owns is removed; anything else is left alone.
    """
    target = Path(os.path.abspath(path))
    base = Path(os.path.abspath(root))
    if base not in target.parents:
        return False
    parts = target.relative_to(base).parts
    dir_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in parts[:-1]:
            try:
                next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
            except OSError:
                return False
            os.close(dir_fd)
            dir_fd = next_fd
        try:
            st = os.stat(parts[-1], dir_fd=dir_fd, follow_symlinks=False)
        except OSError:
            return False
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return False
        os.unlink(parts[-1], dir_fd=dir_fd)
        return True
    finally:
        os.close(dir_fd)
