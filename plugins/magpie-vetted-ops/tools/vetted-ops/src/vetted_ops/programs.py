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
Which directories on ``PATH`` the dispatchers start programs from.

The dispatchers run outside the sandbox and start ``gh``, ``git`` and ``uv`` by
name, so these are looked up outside the directories sandboxed commands can
write: the project (the working directory, the checkout it is in and that
checkout's main one), the user's cache directory, and the temporary directories.
`restrict_path` takes those directories, and relative entries, off ``PATH`` once
at the start of an entry point, so everything started afterwards, the programs
``gh`` and ``git`` start included, comes from elsewhere. The launcher
(``launcher/vetted-op``) applies the same rule to ``uv`` and to its own ``PATH``.

Only the location counts, not the owner or the mode: Homebrew's directories are
group-writable, and Nix's store belongs to its build group. `cloud` keeps its
own, stricter rule for the cloud CLIs.
"""

import os
import shutil
from pathlib import Path

from .home import account_home
from .layers import OVERRIDES_DIR, main_worktree

#: The programs the dispatchers start by name.
PROGRAMS = ("gh", "git", "uv")

#: What marks a directory as the root of a project.
_PROJECT_MARKERS = (".git", ".svn", OVERRIDES_DIR)

_TEMPORARY = (
    "/tmp",
    "/private/tmp",
    "/var/tmp",
    "/private/var/tmp",
    "/var/folders",
    "/private/var/folders",
)


class ProgramMissing(FileNotFoundError):
    """A program has no copy outside the refused directories; the message names the one inside."""


def _real(path: str | Path) -> Path:
    return Path(os.path.realpath(path))


def project_roots() -> list[Path]:
    """The working directory, every checkout it is in, and the main checkout of each.

    A repository at the home directory or above it (dotfiles) is not a project:
    counting it would refuse every program installed under the home directory.
    """
    home = _real(account_home())
    start = _real(os.getcwd())
    roots = [start]
    for folder in (start, *start.parents):
        if home.is_relative_to(folder):
            break
        if any(os.path.lexists(folder / marker) for marker in _PROJECT_MARKERS):
            roots.append(folder)
            main = main_worktree(folder)
            if main is not None and not home.is_relative_to(_real(main)):
                roots.append(_real(main))
    return [root for root in dict.fromkeys(roots) if root != Path(root.anchor)]


def refusal(path: Path) -> str | None:
    """Why nothing is started from ``path`` (a real path), or None."""
    if any(path.is_relative_to(root) for root in project_roots()):
        return "inside the project"
    home = account_home()
    caches = [_real(cache) for cache in (home / ".cache", os.environ.get("XDG_CACHE_HOME")) if cache]
    if any(path.is_relative_to(cache) for cache in caches):
        return "inside a sandbox-writable directory"
    # As in the launcher: the sandbox's allow-list protects the rest of the home
    # directory, also when that itself sits under a temporary directory.
    if path.is_relative_to(_real(home)):
        return None
    temporary = [_real(folder) for folder in (os.environ.get("TMPDIR"), *_TEMPORARY) if folder]
    if any(path.is_relative_to(folder) for folder in temporary):
        return "inside a sandbox-writable directory"
    return None


def safe_path(raw: str) -> str:
    """``raw`` (a ``PATH`` value) without the refused directories, by real path, each once."""
    kept = [_real(entry) for entry in raw.split(os.pathsep) if os.path.isabs(entry)]
    return os.pathsep.join(str(d) for d in dict.fromkeys(kept) if d.is_dir() and refusal(d) is None)


#: Programs `restrict_path` found only in a refused directory, and the message that says so.
_refused: dict[str, str] = {}


def _refused_message(name: str, found: str) -> str:
    why = refusal(_real(found)) or refusal(_real(os.path.dirname(found))) or "in a relative PATH entry"
    return (
        f"the {name} on PATH is {os.path.abspath(found)!r}, {why}; "
        f"put a {name} installed outside the project and the sandbox-writable directories on PATH, then retry"
    )


def _look_up(name: str, raw: str) -> str | None:
    """``name`` in the directories of ``raw`` that are not refused, or None."""
    found = shutil.which(name, path=safe_path(raw))
    if found is not None and refusal(_real(found)) is not None:
        raise ProgramMissing(_refused_message(name, found))
    return found


def restrict_path() -> None:
    """Take the refused directories off ``PATH``, for this process and everything it starts.

    Raises `ProgramMissing` when a remaining directory holds a link to a program
    in a refused one. A program found only in a refused directory is no error
    here, since the operation may not need it: `explain` names it later.
    """
    raw = os.environ.get("PATH", os.defpath)
    for name in PROGRAMS:
        if _look_up(name, raw) is None and (found := shutil.which(name, path=raw)) is not None:
            _refused[name] = _refused_message(name, found)
    # Never empty: that would mean the working directory.
    os.environ["PATH"] = safe_path(raw) or safe_path(os.defpath)


def explain(exc: Exception) -> str:
    """``exc`` as a message; for a program that could not be started, where the refused one is."""
    name = exc.filename if isinstance(exc, FileNotFoundError) else None
    if name in PROGRAMS:
        return _refused.get(name, f"{name} is not on PATH")
    return str(exc)


def find(name: str) -> str:
    """``name`` as an absolute path outside the refused directories.

    The file a link leads to, unless that has another name: mise and snap link
    ``uv`` or ``gh`` to one program that acts by the name it is started with.
    """
    raw = os.environ.get("PATH", os.defpath)
    found = _look_up(name, raw)
    if found is None:
        hidden = shutil.which(name, path=raw)
        message = _refused_message(name, hidden) if hidden else _refused.get(name, f"{name} is not on PATH")
        raise ProgramMissing(message)
    real = _real(found)
    return str(real) if real.name == name else found
