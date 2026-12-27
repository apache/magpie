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

"""Where the dashboard keeps its files, and how it writes them.

The cache holds a copy of a private tracker, so its directory and files are
readable by their owner only. Every file is written beside its target and
renamed into place: a reader never sees half a file, and a link at the target
is replaced, not followed.
"""

import os
import stat
import tempfile


def cache_root() -> str:
    """Return the cache directory: `$TRACKER_STATS_CACHE`, else one under the temp root.

    The default is under the platform temp root rather than a hardcoded `/tmp`:
    a sandboxed run is typically granted its own scratch directory and cannot
    write `/tmp`. `tempfile.gettempdir()` honours `$TMPDIR` (POSIX) and
    `%TEMP%` (Windows).
    """
    return os.environ.get("TRACKER_STATS_CACHE") or os.path.join(tempfile.gettempdir(), "tracker-stats-cache")


def private_dir(path: str) -> None:
    """Create *path*, or make an existing one private to the current user.

    Stops the run when *path* is a symbolic link or belongs to someone else.
    Windows has no such modes: there the directory keeps the access rules of its
    parent, which for the default (`%TEMP%`) is the user's own.
    """
    path = path.rstrip(os.sep) or path
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.path.islink(path):
        raise SystemExit(f"{path} is a symbolic link; set TRACKER_STATS_CACHE to a real directory.")
    if not hasattr(os, "getuid"):
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid():
            raise SystemExit(
                f"{path} belongs to another user; set TRACKER_STATS_CACHE to a directory of your own."
            )
        if stat.S_IMODE(info.st_mode) & 0o077:
            os.fchmod(fd, 0o700)
    finally:
        os.close(fd)


def write_text(path: str, text: str) -> None:
    """Write *text* to *path* through a new private file renamed over it."""
    fd, partial = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".tracker-stats-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(partial, path)
    except BaseException:
        os.unlink(partial)
        raise
