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

"""Backend-dispatching implementation of the source-control (VCS) capability.

This module extracts the abstraction documented in
``tools/github/source-control.md`` into runnable code: one abstract
:class:`VCSBackend` interface listing the operations the dev-loop skills
need, and complete Git, Mercurial, Fossil, Subversion, Jujutsu, and
Perforce backends.

A skill calls the abstract operation (``magpie-vcs diff``) instead of a raw
``git`` command; the active backend is detected from the working copy (or
forced with ``--backend`` / ``MAGPIE_VCS``), so the same skill text works
whatever VCS the project enables under *Tools enabled -> Source control*.
"""

import argparse
import functools
import json
import os
import re
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, override
from urllib.parse import quote, unquote, urlsplit

from magpie_vcs import publication

__all__ = [
    "BACKENDS",
    "GitBackend",
    "JujutsuBackend",
    "MercurialBackend",
    "PerforceBackend",
    "SubversionBackend",
    "VCSBackend",
    "VCSError",
    "detect_backend",
    "get_backend",
    "main",
    "probe",
]

# Env var a project / skill can set to force a backend instead of detecting it.
BACKEND_ENV = "MAGPIE_VCS"

# Location-redirecting VCS env vars. The tool resolves the working copy from
# its --cwd, so these must not leak in from an outer context (e.g. when a skill
# invokes magpie-vcs from inside a git hook, which exports GIT_DIR / GIT_INDEX_FILE
# and would otherwise point operations at the wrong repository).
_LOCATION_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_PREFIX",
)

#: The largest `fossil timeline -n`, which Fossil reads into a C int.
_FOSSIL_MAX_ENTRIES = 2**31 - 1


def _clean_env() -> dict[str, str]:
    """Process environment with location-redirecting VCS vars removed."""
    return {k: v for k, v in os.environ.items() if k not in _LOCATION_ENV_VARS}


class VCSError(Exception):
    """A source-control operation failed, or is unsupported on this backend."""


class VCSBackend(ABC):
    """Abstract source-control capability.

    Each concrete backend binds these abstract operations to one VCS. The
    operation set mirrors the *What the skills require* table in
    ``tools/github/source-control.md``. Backends that cannot satisfy an
    operation raise :class:`VCSError` rather than silently degrading.
    """

    #: Short backend name (``git``, ``hg``, ``svn`` ...).
    name: str = ""
    #: Whether the backend is distributed (local commits + fetch/push split)
    #: as opposed to centralized (server-side commits, e.g. Subversion).
    distributed: bool = True

    def __init__(self, root: Path) -> None:
        self.root = root

    # -- detection ---------------------------------------------------------

    @classmethod
    @abstractmethod
    def detect(cls, start: Path) -> Path | None:
        """Return the working-copy root governed by this backend, or ``None``.

        ``start`` is any path inside (or equal to) a candidate working copy.
        """

    @classmethod
    def is_available(cls) -> bool:
        """Whether the backend's CLI binary is installed and runnable."""
        return False

    # -- read operations ---------------------------------------------------

    @abstractmethod
    def status(self) -> str:
        """Porcelain working-tree status (one line per changed path)."""

    def is_clean(self) -> bool:
        """Whether the working tree has no uncommitted changes."""
        return self.status().strip() == ""

    @abstractmethod
    def current_branch(self) -> str:
        """Name of the current branch / bookmark / equivalent."""

    @abstractmethod
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        """Unified diff of the working copy (optionally vs ``base`` / staged)."""

    @abstractmethod
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        """History read, optionally filtered."""

    # -- write operations (callers gate these on explicit confirmation) ----

    @abstractmethod
    def create_branch(self, name: str) -> None:
        """Create and switch to a new line of work."""

    @abstractmethod
    def switch(self, ref: str) -> None:
        """Switch the working copy to an existing ref."""

    @abstractmethod
    def stage(self, paths: Sequence[str]) -> None:
        """Mark paths for inclusion in the next commit."""

    @abstractmethod
    def commit(self, message: str) -> None:
        """Record the staged change."""

    @abstractmethod
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        """Sync refs from the forge without changing the working copy."""

    @abstractmethod
    def update(self) -> None:
        """Bring the working copy up to date with its upstream, never by merging."""

    @classmethod
    def checkout(cls, url: str, dest: Path) -> None:
        """Create a new working copy of ``url`` at ``dest`` (which must not exist)."""
        raise VCSError(f"{cls.name}: checkout is not supported on this backend")

    @abstractmethod
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        """Publish a ref to the forge."""

    @abstractmethod
    def reset_worktree(self) -> None:
        """Discard all uncommitted changes (the per-run reset protocol)."""

    @abstractmethod
    def cat(self, rev: str, path: str) -> str:
        """Return the contents of *path* at revision *rev*."""

    def changed_paths(self) -> list[tuple[str, str]]:
        """``(item, path)`` per changed path, ``item`` in svn's ``wc-status`` vocabulary.

        Backends whose commit records every working-copy change implement it
        so a proposal can list them; the others raise.
        """
        raise VCSError(f"{self.name}: changed-paths listing is not implemented")

    def prepare_paths(self, paths: Sequence[str]) -> None:
        """Prepare paths for editing when the VCS requires it before a write.

        Most backends need nothing: files are writable as they are. Perforce
        opens a revisioned file for edit, add or delete with ``p4 edit`` /
        ``p4 add`` / ``p4 delete`` before it can be changed.
        """
        return None

    def checkpoint(self, message: str) -> None:
        """Save the staged change without publishing it.

        Distributed backends record a local commit; Perforce shelves the open
        files. A backend whose only record operation publishes (svn) refuses.
        """
        raise VCSError(f"{self.name}: checkpoint is not supported on this backend")


def _run(
    args: Sequence[str],
    cwd: Path,
    *,
    capture: bool = True,
    check: bool = True,
    extra_env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> str:
    """Run a subprocess, returning stdout. Raise :class:`VCSError` on failure."""
    try:
        proc = subprocess.run(
            list(args),
            cwd=cwd,
            text=True,
            capture_output=capture,
            check=False,
            env=_clean_env() | (extra_env or {}),
            input=input_text,
        )
    except FileNotFoundError as exc:  # binary not installed
        raise VCSError(f"{args[0]}: command not found") from exc
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() if capture else ""
        raise VCSError(f"`{' '.join(args)}` failed (rc={proc.returncode}): {detail}")
    return proc.stdout if capture else ""


def _require_new_dest(dest: Path) -> None:
    """Refuse a checkout onto an existing path, or under a missing parent."""
    if dest.exists():
        raise VCSError(f"checkout: {dest} already exists")
    if not dest.parent.is_dir():
        raise VCSError(f"checkout: parent directory {dest.parent} does not exist")


class GitBackend(VCSBackend):
    """Git binding of the source-control capability (GitHub's native VCS)."""

    name = "git"
    distributed = True

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        for d in (start, *start.parents):
            if (d / ".git").exists():
                return d
        return None

    @classmethod
    @override
    def is_available(cls) -> bool:
        try:
            subprocess.run(["git", "--version"], capture_output=True, check=True)
        except OSError, subprocess.CalledProcessError:
            return False
        return True

    @override
    def status(self) -> str:
        return _run(["git", "status", "--porcelain"], self.root)

    @override
    def current_branch(self) -> str:
        return _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], self.root).strip()

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        args = ["git", "diff"]
        if cached:
            args.append("--cached")
        if base:
            args.append(base)
        if paths:
            args = [*args, "--", *paths]
        return _run(args, self.root)

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        args = ["git", "log", "--oneline"]
        if max_count is not None:
            args.append(f"-n{max_count}")
        if grep:
            args.append(f"--grep={grep}")
        if author:
            args.append(f"--author={author}")
        if since:
            args.append(f"--since={since}")
        if paths:
            args = [*args, "--", *paths]
        return _run(args, self.root)

    @override
    def create_branch(self, name: str) -> None:
        _run(["git", "checkout", "-b", name], self.root, capture=False)

    @override
    def switch(self, ref: str) -> None:
        _run(["git", "checkout", ref], self.root, capture=False)

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing (pass explicit paths)")
        _run(["git", "add", "--", *paths], self.root, capture=False)

    @override
    def commit(self, message: str) -> None:
        _run(["git", "commit", "-m", message], self.root, capture=False)

    @override
    def checkpoint(self, message: str) -> None:
        self.commit(message)

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        args = ["git", "fetch"]
        if remote:
            args.append(remote)
        if ref:
            args.append(ref)
        _run(args, self.root, capture=False)

    @override
    def update(self) -> None:
        # Fast-forward only: a diverged local branch is an error, never a merge.
        _run(["git", "pull", "--ff-only"], self.root, capture=False)

    @classmethod
    @override
    def checkout(cls, url: str, dest: Path) -> None:
        _require_new_dest(dest)
        _run(["git", "clone", "--", url, str(dest)], dest.parent, capture=False)

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        args = ["git", "push"]
        if set_upstream:
            args.append("-u")
        args.extend([remote, ref])
        _run(args, self.root, capture=False)

    @override
    def reset_worktree(self) -> None:
        # The Git binding of the reset protocol in
        # tools/github/source-control.md / issue-reproducer runtime-recipes.
        _run(["git", "stash", "--include-untracked"], self.root, check=False, capture=False)
        _run(["git", "clean", "-fd"], self.root, capture=False)
        _run(["git", "checkout", "--", "."], self.root, capture=False)

    @override
    def cat(self, rev: str, path: str) -> str:
        return _run(["git", "show", f"{rev}:{path}"], self.root)


class MercurialBackend(VCSBackend):
    """Mercurial (Hg) backend implementation."""

    name = "hg"
    distributed = True

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        for d in (start, *start.parents):
            if (d / ".hg").exists():
                return d
        return None

    @classmethod
    @override
    def is_available(cls) -> bool:
        try:
            subprocess.run(["hg", "--version"], capture_output=True, check=True)
        except OSError, subprocess.CalledProcessError:
            return False
        return True

    @override
    def status(self) -> str:
        return _run(["hg", "status"], self.root)

    @override
    def current_branch(self) -> str:
        # Prefer the active bookmark (analogous to Git branches in our usage)
        # and fall back to the named branch if no bookmark is active.
        active = _run(["hg", "log", "-r", ".", "-T", "{activebookmark}"], self.root).strip()
        if active:
            return active
        return _run(["hg", "branch"], self.root).strip()

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        if cached:
            raise VCSError("hg does not support staging area/cached diff")
        args = ["hg", "diff"]
        if base:
            args.extend(["-r", base])
        if paths:
            args.extend(["--", *paths])
        return _run(args, self.root)

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        args = ["hg", "log", "--template", "{node|short} {desc|firstline}\n"]
        if max_count is not None:
            args.extend(["-l", str(max_count)])
        if grep:
            args.extend(["-k", grep])
        if author:
            args.extend(["-u", author])
        if since:
            args.extend(["-d", f">= {since}"])
        if paths:
            args.extend(["--", *paths])
        return _run(args, self.root)

    @override
    def create_branch(self, name: str) -> None:
        # Creates and automatically activates the bookmark on the current revision,
        # switching the working directory to this bookmark for subsequent commits.
        _run(["hg", "bookmark", name], self.root, capture=False)

    @override
    def switch(self, ref: str) -> None:
        _run(["hg", "update", ref], self.root, capture=False)

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing")
        _run(["hg", "add", "--", *paths], self.root, capture=False)

    @override
    def commit(self, message: str) -> None:
        _run(["hg", "commit", "-m", message], self.root, capture=False)

    @override
    def checkpoint(self, message: str) -> None:
        self.commit(message)

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        args = ["hg", "pull"]
        if remote:
            args.append(remote)
        _run(args, self.root, capture=False)

    @override
    def update(self) -> None:
        # `pull -u` updates only when it can do so without a merge.
        _run(["hg", "pull", "-u"], self.root, capture=False)

    @classmethod
    @override
    def checkout(cls, url: str, dest: Path) -> None:
        _require_new_dest(dest)
        _run(["hg", "clone", "--", url, str(dest)], dest.parent, capture=False)

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        args = ["hg", "push", "-B", ref, remote]
        _run(args, self.root, capture=False)

    @override
    def reset_worktree(self) -> None:
        _run(["hg", "update", "--clean"], self.root, check=False, capture=False)
        _run(["hg", "purge", "--config", "extensions.purge="], self.root, check=False, capture=False)

    @override
    def cat(self, rev: str, path: str) -> str:
        return _run(["hg", "cat", "-r", rev, path], self.root)


class FossilBackend(VCSBackend):
    """Fossil SCM binding of the source-control capability."""

    name = "fossil"
    distributed = True

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        for d in (start, *start.parents):
            if (d / ".fslckout").exists() or (d / "_FOSSIL_").exists():
                return d
        return None

    @classmethod
    @override
    def is_available(cls) -> bool:
        try:
            subprocess.run(["fossil", "version"], capture_output=True, check=True)
        except OSError, subprocess.CalledProcessError:
            return False
        return True

    @override
    def status(self) -> str:
        try:
            out = _run(["fossil", "changes", "--no-merge"], self.root)
        except VCSError:
            out = ""
        try:
            extras = _run(["fossil", "extras"], self.root)
        except VCSError:
            extras = ""

        lines = []
        for line in out.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                status_type, path = parts
                status_char = {
                    "EDITED": "M",
                    "ADDED": "A",
                    "ADDED_BY_MERGE": "A",
                    "ADDED_BY_INTEGRATE": "A",
                    "DELETED": "D",
                    # Like Git's working-tree D: the tracked path is absent.
                    "MISSING": "D",
                    "CONFLICT": "U",
                    "RENAMED": "R",
                    "UPDATED_BY_MERGE": "M",
                    "UPDATED_BY_INTEGRATE": "M",
                }.get(status_type, "M")
                lines.append(f"{status_char} {path}")
        for path in extras.splitlines():
            if path.strip():
                lines.append(f"? {path.strip()}")
        return "\n".join(lines) + ("\n" if lines else "")

    @override
    def current_branch(self) -> str:
        return _run(["fossil", "branch", "current"], self.root).strip()

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        if cached:
            raise VCSError("fossil does not support staging area/cached diff")
        args = ["fossil", "diff"]
        if base:
            args.extend(["-r", base])
        if paths:
            args.extend(paths)
        return _run(args, self.root)

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        args = ["fossil", "timeline", "-t", "ci"]
        if since:
            try:
                since_dt = datetime.fromisoformat(since)
            except ValueError as exc:
                raise VCSError(f"fossil log --since needs an ISO 8601 date, got {since!r}") from exc
            # Fossil's "after" selects the oldest entries when limited, even
            # though it prints newest first. Apply the limit to parsed output.
            # Not `-n 0`, its documented "no limit": 2.26 puts the number in the
            # SQL of an "after" query as `LIMIT abs(n)`, so 0 returns nothing.
            args.extend(["after", since_dt.isoformat(), "-n", str(_FOSSIL_MAX_ENTRIES)])
        elif max_count is not None:
            args.extend(["-n", str(max_count)])
        if author:
            args.extend(["-u", author])
        if len(paths) > 1:
            raise VCSError("fossil log takes a single path, not several")
        if paths:
            args.extend(["-p", paths[0]])

        out = _run(args, self.root)

        lines = []
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("===") and line.endswith("==="):
                continue
            if " [" in line and "] " in line:
                parts = line.split(" [", 1)
                if len(parts) == 2:
                    h_parts = parts[1].split("] ", 1)
                    if len(h_parts) == 2:
                        rev_hash = h_parts[0]
                        comment = h_parts[1]
                        if " (user: " in comment:
                            comment = comment.rsplit(" (user: ", 1)[0]
                        if grep and grep.lower() not in comment.lower():
                            continue
                        lines.append(f"{rev_hash} {comment}")
        if since and max_count:
            lines = lines[: abs(max_count)]
        return "\n".join(lines) + ("\n" if lines else "")

    @override
    def create_branch(self, name: str) -> None:
        basis = self.current_branch()
        _run(["fossil", "branch", "new", name, basis], self.root, capture=False)
        _run(["fossil", "update", name], self.root, capture=False)

    @override
    def switch(self, ref: str) -> None:
        _run(["fossil", "update", ref], self.root, capture=False)

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing")
        _run(["fossil", "add", "--", *paths], self.root, capture=False)

    @override
    def commit(self, message: str) -> None:
        _run(["fossil", "commit", "-m", message, "--no-warnings"], self.root, capture=False)

    @override
    def checkpoint(self, message: str) -> None:
        self.commit(message)

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        args = ["fossil", "pull"]
        if remote:
            args.append(remote)
        _run(args, self.root, capture=False)

    @override
    def update(self) -> None:
        # With autosync (fossil's default) `update` pulls before it updates.
        _run(["fossil", "update"], self.root, capture=False)

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        args = ["fossil", "push"]
        if remote:
            args.append(remote)
        _run(args, self.root, capture=False)

    @override
    def reset_worktree(self) -> None:
        _run(["fossil", "revert"], self.root, check=False, capture=False)
        _run(["fossil", "clean", "--force"], self.root, check=False, capture=False)

    @override
    def cat(self, rev: str, path: str) -> str:
        return _run(["fossil", "cat", path, "-r", rev], self.root)


_JJ_LOG_TEMPLATE = (
    r'change_id.short() ++ "\t" ++ author.name() ++ "\t" ++ author.email() ++ "\t" ++ '
    r'committer.timestamp() ++ "\t" ++ description.first_line() ++ "\n"'
)
_JJ_TIMESTAMP_OFFSET = re.compile(r" ([+-]\d{2}:\d{2})$")


def _parse_jj_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(_JJ_TIMESTAMP_OFFSET.sub(r"\1", value.strip()))
    except ValueError as exc:
        raise VCSError(f"jj log: could not parse commit timestamp {value!r}") from exc
    return parsed.astimezone() if parsed.tzinfo is None else parsed


class JujutsuBackend(VCSBackend):
    """Jujutsu (jj) binding of the source-control capability."""

    name = "jj"
    distributed = True

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        for d in (start, *start.parents):
            if (d / ".jj").exists():
                return d
        return None

    @classmethod
    @override
    def is_available(cls) -> bool:
        try:
            subprocess.run(["jj", "--version"], capture_output=True, check=True)
        except OSError, subprocess.CalledProcessError:
            return False
        return True

    def _local_bookmarks(self, rev: str) -> list[str]:
        template = r'local_bookmarks.map(|b| b.name() ++ "\n").join("")'
        return _run(["jj", "log", "--no-graph", "-r", rev, "-T", template], self.root).splitlines()

    @property
    def _stage_file(self) -> Path:
        # Jujutsu has no staging area, and stage and commit are separate CLI calls.
        return self.root / ".jj" / "magpie-staged.json"

    def _change_id(self) -> str:
        return _run(["jj", "log", "--no-graph", "-r", "@", "-T", "change_id"], self.root)

    def _staged(self) -> list[str]:
        """The paths staged for the current working-copy change."""
        if not self._stage_file.exists():
            return []
        staged = json.loads(self._stage_file.read_text())
        # A list left from another change (after a `switch` or a plain `jj commit`) is stale.
        return staged["paths"] if staged["change"] == self._change_id() else []

    def _relative(self, path: str) -> str:
        relative = os.path.relpath(self.root / path, self.root)
        if relative.split(os.sep)[0] == os.pardir:
            raise VCSError(f"jj: {path} is outside the repository")
        return relative

    def _filesets(self, paths: Sequence[str]) -> list[str]:
        """Quote the paths, so that fileset characters stay literal."""
        return [f"root:{json.dumps(self._relative(path), ensure_ascii=False)}" for path in paths]

    @override
    def status(self) -> str:
        return _run(["jj", "diff", "--summary"], self.root)

    @override
    def current_branch(self) -> str:
        for rev in ("@", "@-"):
            names = self._local_bookmarks(rev)
            if len(names) > 1:
                raise VCSError(
                    f"current_branch: cannot tell which bookmark was selected because {rev} has "
                    f"multiple bookmarks: {', '.join(sorted(names))}"
                )
            if names:
                return names[0]
        return ""

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        # The cached diff is what commit records: the staged paths, or the
        # whole working-copy change when nothing was staged.
        args = ["jj", "diff", "--git"]
        staged = self._filesets(self._staged()) if cached else []
        wanted = self._filesets(paths)
        if base:
            args.extend(["--from", base])
        if staged and wanted:
            args.extend(["--", f"({' | '.join(staged)}) & ({' | '.join(wanted)})"])
        elif staged or wanted:
            args.extend(["--", *staged, *wanted])
        return _run(args, self.root)

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        if max_count is not None and max_count <= 0:
            return ""
        try:
            grep_re = re.compile(grep) if grep else None
            author_re = re.compile(author) if author else None
        except re.error as exc:
            raise VCSError(f"jj log: invalid pattern: {exc}") from exc
        since_dt: datetime | None = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            except ValueError as exc:
                raise VCSError(f"jj log --since needs an ISO 8601 date, got {since!r}") from exc
            if since_dt.tzinfo is None:
                since_dt = since_dt.astimezone()
        args = ["jj", "log", "--no-graph", "-r", "::@- ~ root()", "-T", _JJ_LOG_TEMPLATE]
        if paths:
            args.extend(["--", *self._filesets(paths)])
        lines: list[str] = []
        for raw in _run(args, self.root).splitlines():
            fields = raw.split("\t", 4)
            if len(fields) != 5:
                continue
            change_id, name, email, stamp_text, subject = fields
            if grep_re and not grep_re.search(subject):
                continue
            if author_re and not author_re.search(f"{name} <{email}>"):
                continue
            if since_dt is not None and _parse_jj_timestamp(stamp_text) < since_dt:
                continue
            lines.append(f"{change_id} {subject}".rstrip())
            if max_count is not None and len(lines) >= max_count:
                break
        return "".join(f"{line}\n" for line in lines)

    @override
    def create_branch(self, name: str) -> None:
        # Captured so the empty-working-copy notice does not reach stderr.
        _run(["jj", "bookmark", "create", "-r", "@", "--", name], self.root)

    @override
    def switch(self, ref: str) -> None:
        _run(["jj", "new", "--", ref], self.root, capture=False)

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing")
        staged = sorted({*self._staged(), *map(self._relative, paths)})
        self._stage_file.write_text(json.dumps({"change": self._change_id(), "paths": staged}))

    @override
    def changed_paths(self) -> list[tuple[str, str]]:
        # `--summary` abbreviates a rename (`dir/{old => new}`); the template prints full paths.
        template = r'self.status() ++ "\t" ++ json(self.source().path()) ++ "\t" ++ json(self.path()) ++ "\n"'
        changes: list[tuple[str, str]] = []
        for line in _run(["jj", "diff", "-T", template], self.root).splitlines():
            status, source, target = line.split("\t")
            if status in ("renamed", "removed"):
                changes.append(("deleted", json.loads(source)))
            if status != "removed":
                changes.append(("modified" if status == "modified" else "added", json.loads(target)))
        return changes

    @override
    def commit(self, message: str) -> None:
        advance: list[str] = []
        if not self._local_bookmarks("@"):
            parents = self._local_bookmarks("@-")
            if len(parents) > 1:
                raise VCSError(
                    "commit: cannot tell which bookmark was selected because the parent commit has "
                    f"multiple bookmarks: {', '.join(sorted(parents))}"
                )
            advance = parents
        args = ["jj", "commit", "-m", message]
        if staged := self._staged():
            if not self.diff(cached=True):
                raise VCSError(f"commit: no changes in the staged paths: {', '.join(staged)}")
            args.extend(["--", *self._filesets(staged)])
        _run(args, self.root, capture=False)
        self._stage_file.unlink(missing_ok=True)
        for name in advance:
            _run(["jj", "bookmark", "set", name, "-r", "@-"], self.root)

    @override
    def checkpoint(self, message: str) -> None:
        self.commit(message)

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        args = ["jj", "git", "fetch"]
        if remote:
            args.extend(["--remote", remote])
        if ref:
            args.extend(["--branch", ref])
        _run(args, self.root, capture=False)

    @override
    def update(self) -> None:
        _run(["jj", "git", "fetch"], self.root, capture=False)
        _run(["jj", "rebase", "-d", "trunk()"], self.root, capture=False)

    @classmethod
    @override
    def checkout(cls, url: str, dest: Path) -> None:
        _require_new_dest(dest)
        _run(["jj", "git", "clone", "--", url, str(dest)], dest.parent, capture=False)

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        _run(["jj", "git", "push", "--remote", remote, "--bookmark", ref], self.root, capture=False)

    @override
    def reset_worktree(self) -> None:
        _run(["jj", "restore"], self.root, capture=False)
        self._stage_file.unlink(missing_ok=True)

    @override
    def cat(self, rev: str, path: str) -> str:
        return _run(["jj", "file", "show", "-r", rev, "--", *self._filesets([path])], self.root)


def _split_layout(base: str, parts: Sequence[str]) -> tuple[str, str, str] | None:
    """Split the path ``parts`` below ``base`` at the line of work.

    Returns ``(project base URL, line of work, path below the line)`` for a path
    under ``trunk`` / ``branches/<name>`` / ``tags/<name>``, or ``None`` outside
    that layout. The rightmost marker wins (see :meth:`SubversionBackend._layout`).
    """
    for i in reversed(range(len(parts))):
        if i > 0 and parts[i - 1] in ("branches", "tags"):
            # The segment after branches/ or tags/ is a name, even `trunk`.
            start, width = i - 1, 2
        elif parts[i] == "trunk":
            start, width = i, 1
        else:
            continue
        project = "/".join([base, *parts[:start]])
        return project, "/".join(parts[start : start + width]), "/".join(parts[start + width :])
    return None


class SubversionBackend(VCSBackend):
    """Apache Subversion (SVN) binding of the source-control capability.

    SVN is centralized (see ``tools/asf-svn/source-control.md``): ``commit``
    writes straight to the server, so there is nothing to ``fetch`` or ``push``;
    there is no staging area, so ``commit`` records every change in the working
    copy; and a line of work is a server-side directory under the conventional
    ``trunk`` / ``branches/<name>`` / ``tags/<name>`` layout.
    """

    name = "svn"
    distributed = False

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        # SVN 1.7+ keeps a single .svn directory at the working-copy root.
        for d in (start, *start.parents):
            if (d / ".svn").exists():
                return d
        return None

    #: `svn info --show-item` and `svn cleanup --remove-unversioned` arrived in 1.9.
    min_version: tuple[int, int] = (1, 9)

    @staticmethod
    @functools.cache
    def _version() -> tuple[int, int] | None:
        try:
            out = subprocess.run(
                ["svn", "--version", "--quiet"], capture_output=True, text=True, check=True
            ).stdout
        except OSError, subprocess.CalledProcessError:
            return None
        match = re.match(r"(\d+)\.(\d+)", out.strip())
        return (int(match[1]), int(match[2])) if match else None

    @classmethod
    @override
    def is_available(cls) -> bool:
        version = cls._version()
        return version is not None and version >= cls.min_version

    def _svn(self, *args: str, capture: bool = True, check: bool = True) -> str:
        version = self._version()
        if version is not None and version < self.min_version:
            have = ".".join(map(str, version))
            need = ".".join(map(str, self.min_version))
            raise VCSError(f"svn {have} is too old: the svn backend needs Subversion {need}+")
        # --non-interactive: never block on an auth or conflict prompt the caller cannot answer.
        return _run(["svn", "--non-interactive", *args], self.root, capture=capture, check=check)

    @staticmethod
    def _relative_ref(ref: str) -> str:
        """Validate a layout-relative ref (``trunk``, ``feature``, ``branches/a/b``) and URL-quote it."""
        segments = ref.split("/")
        if any(seg in ("", ".", "..") for seg in segments):
            raise VCSError(f"svn: invalid branch or ref name {ref!r} (empty, '.' or '..' path segment)")
        return quote(ref, safe="/")

    def _url(self) -> str:
        return self._svn("info", "--show-item", "url").strip()

    def _layout(self) -> tuple[str, str, str] | None:
        """Split the working copy's URL at its line of work.

        Returns ``(project base URL, line of work, path below the line)`` for a
        URL under ``trunk`` / ``branches/<name>`` / ``tags/<name>`` — e.g.
        ``(".../asf/foo", "branches/fix", "sub")`` — or ``None`` outside that layout.
        The rightmost marker wins, so a project nested under a directory that is
        itself named ``branches`` (``^/branches/projects/foo/trunk``) resolves to
        ``foo``'s ``trunk``.
        """
        info = ET.fromstring(self._svn("info", "--xml"))
        root = info.findtext("entry/repository/root", "")
        rel = info.findtext("entry/relative-url", "").removeprefix("^").strip("/")
        return _split_layout(root, rel.split("/") if rel else [])

    def _require_layout(self, op: str) -> tuple[str, str, str]:
        layout = self._layout()
        if layout is None:
            raise VCSError(
                f"svn {op}: {self._url()} is not under a trunk/branches/tags layout; "
                f"pass a full URL (or ^/ repository-relative path) instead"
            )
        return layout

    @override
    def status(self) -> str:
        return self._svn("status", "--ignore-externals")

    @override
    def current_branch(self) -> str:
        # relative-url is URL-encoded; report the name decoded so it round-trips
        # through switch / new-branch, which quote exactly once.
        layout = self._layout()
        if layout is not None:
            return unquote(layout[1])
        # Outside the conventional layout, the repository-relative path is the line of work.
        return unquote(self._svn("info", "--show-item", "relative-url").strip().removeprefix("^").strip("/"))

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        if cached:
            raise VCSError("svn does not support staging area/cached diff")
        args = ["diff"]
        if base:
            # svn compares the working copy against a *revision*; a line-of-work
            # name (`trunk`, a branch) would end in svn's own syntax error.
            if not re.fullmatch(r"\d+|HEAD|BASE|COMMITTED|PREV|\{[^{}]+\}", base):
                raise VCSError(
                    f"svn diff --base takes a revision (a number, HEAD, BASE, COMMITTED, PREV "
                    f"or {{DATE}}), not {base!r}"
                )
            args.extend(["-r", base])
        return self._svn(*args, "--", *paths)

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        # History lives on the server: read the line of work up to HEAD. svn log
        # takes one working-copy target, or a URL plus paths relative to it.
        targets = [self._url(), *paths] if len(paths) > 1 else list(paths) or ["."]
        since_dt: datetime | None = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since)
            except ValueError as exc:
                raise VCSError(f"svn log --since needs an ISO 8601 date, got {since!r}") from exc
            if since_dt.tzinfo is None:
                since_dt = since_dt.astimezone()  # naive dates are local time, as svn's {DATE} is
            # {DATE} resolves to the last revision *before* the date; the boundary is filtered below.
            rev_range = f"HEAD:{{{since}}}"
        else:
            rev_range = "HEAD:1"
        filtered = bool(grep or author or since)
        args = ["log", "--xml", "-r", rev_range]
        if max_count is not None and not filtered:
            args.extend(["-l", str(max_count)])
        try:
            grep_re = re.compile(grep) if grep else None
            author_re = re.compile(author) if author else None
        except re.error as exc:
            raise VCSError(f"svn log: invalid pattern: {exc}") from exc

        lines: list[str] = []
        for entry in ET.fromstring(self._svn(*args, "--", *targets)).iter("logentry"):
            msg = entry.findtext("msg", "")
            if grep_re and not grep_re.search(msg):
                continue
            if author_re and not author_re.search(entry.findtext("author", "")):
                continue
            # svn writes UTC dates ("...Z"); astimezone() keeps both sides aware.
            if since_dt and datetime.fromisoformat(entry.findtext("date", "")).astimezone() < since_dt:
                continue
            first_line = msg.splitlines()[0] if msg else ""
            lines.append(f"r{entry.get('revision')} {first_line}")
            if max_count is not None and len(lines) >= max_count:
                break
        return "".join(f"{line}\n" for line in lines)

    @override
    def create_branch(self, name: str) -> None:
        # A branch is a server-side copy of the current line of work at the
        # working copy's revision; the working copy then switches onto it,
        # carrying any local modifications, as `git checkout -b` does.
        base, line, sub = self._require_layout("new-branch")
        rev = self._svn("info", "--show-item", "revision").strip()
        if "/" in name:
            # The layout reads a line of work as branches/<one segment>.
            raise VCSError(f"svn: invalid branch or ref name {name!r} (a branch name is one path segment)")
        target = f"{base}/branches/{self._relative_ref(name)}"
        self._svn("copy", f"{base}/{line}@{rev}", target, "-m", f"Create branch {name} from {line}@{rev}")
        self._svn("switch", "/".join(filter(None, [target, sub])), capture=False)

    @override
    def switch(self, ref: str) -> None:
        # A URL or ^/ path is used as-is; otherwise `trunk`, `branches/<n>` and
        # `tags/<n>` name a line of work, and a bare name is a branch (the name
        # create_branch was given).
        if "://" in ref or ref.startswith("^/"):
            target = ref
        else:
            base, _, sub = self._require_layout("switch")
            if ref == "trunk" or ref.startswith(("branches/", "tags/")):
                line = ref
            elif "/" in ref:
                raise VCSError(f"svn: invalid branch or ref name {ref!r} (a branch name is one path segment)")
            else:
                line = f"branches/{ref}"
            target = "/".join(filter(None, [base, self._relative_ref(line), sub]))
        self._svn("switch", target, capture=False)

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing (pass explicit paths)")
        # `svn add` schedules new paths (and their unversioned parents) and
        # skips versioned ones; a versioned path gone from disk, given directly
        # or found under a given directory (`!` in `svn status`), is scheduled
        # for deletion, as `git add <dir>` stages removals.
        # lexists, not exists: a versioned symlink whose target is missing is
        # still on disk and must not be scheduled for deletion.
        missing = [p for p in paths if not os.path.lexists(self.root / p)]
        present = [p for p in paths if p not in missing]
        if present:
            status = ET.fromstring(self._svn("status", "--xml", "--", *present))
            missing += [
                entry.get("path", "")
                for entry in status.iter("entry")
                if entry.find("wc-status[@item='missing']") is not None
            ]
        if missing:
            self._svn("delete", "--", *missing, capture=False)
        if present:
            self._svn("add", "--force", "--parents", "--", *present, capture=False)

    @override
    def commit(self, message: str) -> None:
        # No staging area: this writes every change in the working copy to the server.
        self._svn("commit", "-m", message, capture=False)

    @override
    def changed_paths(self) -> list[tuple[str, str]]:
        status = ET.fromstring(self._svn("status", "--xml", "--ignore-externals"))
        out: list[tuple[str, str]] = []
        for entry in status.iter("entry"):
            wc = entry.find("wc-status")
            if wc is None:
                continue
            item = wc.get("item", "")
            if item in ("normal", "external", "ignored", "none") and wc.get("props") == "modified":
                item = "modified"  # a property-only change is still committed
            if item in ("normal", "external", "ignored", "none"):
                continue
            path = Path(entry.get("path", ""))
            rel = path.relative_to(self.root) if path.is_absolute() else path
            out.append((item, rel.as_posix()))
        return out

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        # Nothing to sync: refs live on the server and every history read
        # (log, cat, diff --base) queries it directly. `svn update` would
        # change the working copy, which fetch must not do.
        return None

    @override
    def update(self) -> None:
        # A commit from an out-of-date working copy fails, so callers update first.
        self._svn("update", capture=False)

    @classmethod
    @override
    def checkout(cls, url: str, dest: Path) -> None:
        _require_new_dest(dest)
        _run(["svn", "--non-interactive", "checkout", "--", url, str(dest)], dest.parent, capture=False)

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        raise VCSError(
            "svn is centralized: `commit` already published the change to the server; there is nothing to push"
        )

    @override
    def reset_worktree(self) -> None:
        self._svn("revert", "--recursive", ".", capture=False)
        # Removes unversioned files but keeps ignored ones, like `git clean -fd`.
        self._svn("cleanup", "--remove-unversioned", capture=False)

    @override
    def cat(self, rev: str, path: str) -> str:
        # Operative revision on the working-copy path (pegged at BASE) follows
        # copy history, so a pre-branch revision resolves through trunk. A
        # trailing "@" keeps an "@" inside the path from being read as a peg.
        try:
            return self._svn("cat", "-r", rev, "--", f"{path}@")
        except VCSError:
            pass
        # The path is no longer in the working copy. Find the revision on this
        # line of work that deleted it (or a parent) and read it through the
        # revision before that, so copy history is still followed back past
        # the branch point.
        info = ET.fromstring(self._svn("info", "--xml"))
        root = info.findtext("entry/repository/root", "")
        line = unquote(info.findtext("entry/relative-url", "").removeprefix("^")).rstrip("/")
        target = f"{line}/{path.strip('/')}"
        for entry in ET.fromstring(self._svn("log", "--xml", "-v", "-r", "HEAD:1", ".")).iter("logentry"):
            for changed in entry.iter("path"):
                gone = changed.text or ""
                if changed.get("action") in ("D", "R") and (target == gone or target.startswith(f"{gone}/")):
                    peg = int(entry.get("revision", "0")) - 1
                    return self._svn("cat", "-r", rev, f"{root}{quote(target)}@{peg}")
        # Never deleted on this line: resolve it as it was at rev.
        return self._svn("cat", f"{root}{quote(target)}@{rev}")


def _parse_ztag(text: str) -> list[dict[str, str]]:
    """Parse ``p4 -ztag`` output into one dictionary per record.

    Each field starts with ``... key value``. A repeated key starts a new
    record (``p4 -ztag opened`` repeats ``depotFile`` and ``changes`` repeats
    ``change``), and lines that do not start with ``...`` continue the previous
    field value, so a multi-line description stays intact.
    """
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    last_key: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if current and last_key is not None:
                current[last_key] += "\n"
            continue
        if not line.startswith("..."):
            if current and last_key is not None:
                current[last_key] += (
                    "\n" if current[last_key] and not current[last_key].endswith("\n") else ""
                ) + line
            continue
        key, _, value = line[3:].lstrip().partition(" ")
        if key in current:
            records.append(current)
            current = {}
        current[key] = value.strip()
        last_key = key
    if current:
        records.append(current)
    return records


_P4_ERROR_PREFIX = re.compile(r"^`[^`]*` failed \(rc=-?\d+\):\s*", re.DOTALL)
_P4_NOT_OPENED = re.compile(
    r"^(?:p4 [\w-]+:\s*)?(?:file\(s\) not opened|no files opened) on this client\.?$", re.IGNORECASE
)
_P4_NO_FILES_TO_RECONCILE = re.compile(r"^(?:p4 [\w-]+:\s*)?no files to reconcile\.?$", re.IGNORECASE)
_P4_NO_FILES_TO_DIFF = re.compile(r"^(?:p4 [\w-]+:\s*)?no files to diff\.?$", re.IGNORECASE)
_P4_NO_FILES_TO_CLEAN = re.compile(r"^(?:p4 [\w-]+:\s*)?no files to clean\.?$", re.IGNORECASE)
_P4_NO_SUCH_FILE = re.compile(r"^(?:p4 [\w-]+:\s*)?\S.* - no such file\(s\)\.?$", re.IGNORECASE)
_P4_ALREADY_SHELVED = re.compile(r"^(?:p4 [\w-]+:\s*)?change \d+ is already shelved\.?$", re.IGNORECASE)


def _is_benign_p4_error(exc: VCSError, pattern: re.Pattern[str]) -> bool:
    """Whether a p4 failure consists solely of the expected benign diagnostic.

    Matching every diagnostic line against an anchored pattern keeps an
    unrelated server or permission error that happens to mention the same
    words from being treated as an expected outcome.
    """
    detail = _P4_ERROR_PREFIX.sub("", str(exc), count=1)
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    return bool(lines) and all(pattern.match(line) for line in lines)


class PerforceBackend(VCSBackend):
    """Perforce / Helix Core (``p4``) binding of the source-control capability.

    Perforce is centralized: an opened file lives in the default changelist or
    a numbered pending changelist, and ``commit`` submits it to the depot with
    ``p4 submit``. ``stage`` opens the actual workspace changes with
    ``p4 reconcile``; ``prepare-paths`` opens explicit paths for edit, add or
    delete before they are modified; and ``checkpoint`` shelves a pending
    changelist without submitting it. Branches are server-side streams, so
    ``create-branch`` and ``switch`` are not managed here.
    """

    name = "p4"
    distributed = False

    @classmethod
    @override
    def detect(cls, start: Path) -> Path | None:
        # P4CONFIG names the config file searched for in a working directory and
        # its parents; the default is .p4config. An absolute value is not a
        # per-directory filename, so use its basename instead of matching everything.
        config = os.environ.get("P4CONFIG") or ".p4config"
        if os.path.isabs(config):
            config = Path(config).name
        for d in (start, *start.parents):
            if (d / config).is_file():
                return d
        return None

    @classmethod
    @override
    def is_available(cls) -> bool:
        try:
            subprocess.run(["p4", "-V"], capture_output=True, check=True)
        except OSError, subprocess.CalledProcessError:
            return False
        return True

    def _p4(
        self,
        *args: str,
        capture: bool = True,
        check: bool = True,
        input_text: str | None = None,
    ) -> str:
        return _run(["p4", *args], self.root, capture=capture, check=check, input_text=input_text)

    def _relative(self, path: str) -> str:
        p = Path(path)
        if p.is_absolute():
            try:
                p = p.resolve().relative_to(self.root.resolve())
            except ValueError as exc:
                raise VCSError(f"p4: {path} is outside the workspace root {self.root}") from exc
        return p.as_posix()

    _PATHSPEC_SPECIAL = ("@", "#", "%", "*", "...")

    def _pathspec(self, path: str) -> str:
        if path.startswith("//"):
            self._reject_pathspec_syntax(path)
            return path
        rel = self._relative(path)
        self._reject_pathspec_syntax(rel)
        # A leading dash would read as an option; ./ keeps it a pathname.
        return f"./{rel}" if rel.startswith("-") else rel

    @classmethod
    def _reject_pathspec_syntax(cls, spec: str) -> None:
        # Perforce reads @ and # as revision separators and %, *, ... as
        # wildcards. Reject them so a workspace path cannot widen or redirect
        # the filespec handed to reconcile, edit, add, delete, files or print.
        found = [char for char in cls._PATHSPEC_SPECIAL if char in spec]
        if found:
            raise VCSError(
                f"p4: path {spec!r} contains Perforce revision or wildcard syntax "
                f"({', '.join(found)}), which is not supported as a literal path"
            )

    def _normalise_status_path(self, raw: str) -> str | None:
        raw = raw.strip()
        p = Path(raw)
        if p.is_absolute():
            try:
                return p.resolve().relative_to(self.root.resolve()).as_posix()
            except ValueError:
                return None
        return p.as_posix().removeprefix("./")

    @staticmethod
    def _client_relative(client_file: str) -> str | None:
        # //client/relative/path: the first component is the client name,
        # whose root is the workspace root.
        rest = client_file.removeprefix("//")
        _, sep, rel = rest.partition("/")
        return rel if sep else None

    def _opened(self) -> list[dict[str, str]]:
        """Opened workspace files with workspace-relative path, action and changelist."""
        try:
            out = self._p4("-ztag", "opened")
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_NOT_OPENED):
                return []
            raise
        opened: list[dict[str, str]] = []
        for rec in _parse_ztag(out):
            depot_file = rec.get("depotFile", "")
            if not depot_file:
                continue
            rel: str | None = None
            host_path = rec.get("path")
            if host_path:
                try:
                    rel = Path(host_path).resolve().relative_to(self.root.resolve()).as_posix()
                except ValueError:
                    rel = None
            if rel is None:
                rel = self._client_relative(rec.get("clientFile", ""))
            if rel is None:
                continue
            opened.append(
                {
                    "path": rel,
                    "action": rec.get("action", "").lower(),
                    "change": rec.get("change", "default").lower(),
                    "depotFile": depot_file,
                }
            )
        return opened

    @staticmethod
    def _status_letter(action: str) -> str:
        if action in ("add", "branch", "move/add", "import"):
            return "A"
        if action in ("delete", "move/delete", "purge", "archive"):
            return "D"
        return "M"

    @override
    def status(self) -> str:
        entries: dict[str, str] = {}
        for item in self._opened():
            entries[item["path"]] = self._status_letter(item["action"])
        try:
            out = self._p4("status")
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_NO_FILES_TO_RECONCILE):
                out = ""
            else:
                raise
        for line in out.splitlines():
            match = re.match(r"^(.*?) - reconcile to (add|edit|delete)\b", line)
            if not match:
                continue
            raw_path, action = match.groups()
            rel = self._normalise_status_path(raw_path)
            if rel is None:
                continue
            entries[rel] = {"add": "A", "edit": "M", "delete": "D"}[action]
        return "".join(f"{letter} {path}\n" for path, letter in sorted(entries.items()))

    @override
    def changed_paths(self) -> list[tuple[str, str]]:
        added = {"add", "branch", "move/add", "import"}
        deleted = {"delete", "move/delete", "purge", "archive"}
        out: list[tuple[str, str]] = []
        for item in self._opened():
            if item["action"] in added:
                out.append(("added", item["path"]))
            elif item["action"] in deleted:
                out.append(("deleted", item["path"]))
            else:
                out.append(("modified", item["path"]))
        return sorted(out, key=lambda change: change[1])

    def _info(self) -> dict[str, str]:
        records = _parse_ztag(self._p4("-ztag", "info"))
        return records[0] if records else {}

    @override
    def current_branch(self) -> str:
        info = self._info()
        stream = info.get("clientStream")
        if stream:
            return stream
        return info.get("clientName", "")

    @override
    def diff(self, base: str | None = None, cached: bool = False, paths: Sequence[str] = ()) -> str:
        # Perforce has no staging area: opened files are the staged set, and
        # `p4 diff` compares them with their synced revisions.
        args = ["diff", "-du"]
        specs = [self._pathspec(p) for p in paths]
        if base:
            suffix = base if base.startswith(("#", "@")) else f"@{base}"
            specs = [f"{spec}{suffix}" for spec in specs] if specs else [f"@{base}"]
        args.extend(specs)
        try:
            return self._p4(*args)
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_NO_FILES_TO_DIFF) or _is_benign_p4_error(exc, _P4_NOT_OPENED):
                return ""
            raise

    @override
    def log(
        self,
        max_count: int | None = None,
        grep: str | None = None,
        author: str | None = None,
        since: str | None = None,
        paths: Sequence[str] = (),
    ) -> str:
        if max_count is not None and max_count <= 0:
            return ""
        try:
            grep_re = re.compile(grep) if grep else None
            author_re = re.compile(author) if author else None
        except re.error as exc:
            raise VCSError(f"p4 log: invalid pattern: {exc}") from exc
        since_dt: datetime | None = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            except ValueError as exc:
                raise VCSError(f"p4 log --since needs an ISO 8601 date, got {since!r}") from exc
            if since_dt.tzinfo is None:
                since_dt = since_dt.astimezone()
        specs: list[str] = []
        for path in paths:
            spec = self._pathspec(path)
            if not spec.startswith("//") and (self.root / spec).is_dir():
                spec = f"{spec}/..."
            specs.append(spec)
        args = ["-ztag", "changes", "-l", "-s", "submitted"]
        filtered = bool(grep_re or author_re or since_dt)
        if max_count is not None and not filtered:
            args.extend(["-m", str(max_count)])
        args.extend(specs)
        lines: list[str] = []
        for rec in _parse_ztag(self._p4(*args)):
            desc = rec.get("desc", "")
            first_line = desc.splitlines()[0] if desc else ""
            if grep_re and not grep_re.search(desc):
                continue
            user = rec.get("user", "")
            if author_re and not author_re.search(user):
                continue
            if since_dt is not None:
                stamp = rec.get("time")
                if not stamp:
                    continue
                try:
                    when = datetime.fromtimestamp(int(stamp), tz=since_dt.tzinfo)
                except ValueError, OSError:
                    continue
                if when < since_dt:
                    continue
            lines.append(f"{rec.get('change', '')} {first_line}".rstrip())
            if max_count is not None and len(lines) >= max_count:
                break
        return "".join(f"{line}\n" for line in lines)

    @override
    def create_branch(self, name: str) -> None:
        raise VCSError(
            "p4: branches are server-side streams and are not created by magpie-vcs; "
            "create the stream in Perforce and switch to it with `p4 switch`, then sync "
            "(see tools/perforce/README.md)"
        )

    @override
    def switch(self, ref: str) -> None:
        raise VCSError(
            "p4: stream switching is not managed by magpie-vcs; use `p4 switch <stream>` "
            "and `p4 sync` (see tools/perforce/README.md)"
        )

    def _active_changelist(self, opened: Sequence[dict[str, str]] | None = None) -> str | None:
        """The one numbered pending changelist the opened files belong to, if any."""
        items = self._opened() if opened is None else opened
        changes = {item["change"] for item in items}
        numbered = sorted(change for change in changes if change != "default")
        if len(numbered) == 1 and "default" not in changes:
            return numbered[0]
        return None

    @override
    def stage(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("stage: refusing to stage nothing (pass explicit paths)")
        specs = [self._pathspec(p) for p in paths]
        args = ["reconcile", "-e", "-a", "-d"]
        change = self._active_changelist()
        if change:
            args.extend(["-c", change])
        try:
            # reconcile opens only the real changes: modified files for edit,
            # new files for add and missing ones for delete.
            self._p4(*args, *specs)
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_NO_FILES_TO_RECONCILE):
                return
            raise

    @override
    def prepare_paths(self, paths: Sequence[str]) -> None:
        if not paths:
            raise VCSError("prepare-paths: refusing to prepare nothing (pass explicit paths)")
        opened_items = self._opened()
        opened = {item["path"] for item in opened_items}
        change = self._active_changelist(opened_items)
        edits: list[str] = []
        adds: list[str] = []
        deletes: list[str] = []
        for path in paths:
            spec = self._pathspec(path)
            rel = self._relative(path)
            if rel in opened:
                continue
            if not os.path.lexists(self.root / rel):
                deletes.append(spec)
            elif self._tracked(spec):
                edits.append(spec)
            else:
                adds.append(spec)
        options = ["-c", change] if change else []
        if edits:
            self._p4("edit", *options, *edits)
        if adds:
            self._p4("add", *options, *adds)
        if deletes:
            self._p4("delete", *options, *deletes)

    def _tracked(self, spec: str) -> bool:
        try:
            return bool(self._p4("files", spec).strip())
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_NO_SUCH_FILE):
                return False
            raise

    @staticmethod
    def _with_safe_description(form: str, message: str) -> str:
        """Replace the Description value of a ``p4 change -o`` form safely.

        Each message line is indented with a tab so form-like lines such as
        ``Files:`` or ``Jobs:`` remain part of the Description value instead of
        becoming fields of the changelist form parsed by ``p4 change -i``.
        """
        lines = form.splitlines()
        out: list[str] = []
        replaced = False
        index = 0
        while index < len(lines):
            line = lines[index]
            if not replaced and line.startswith("Description:"):
                out.append("Description:")
                normalized = message.replace("\r\n", "\n").replace("\r", "\n")
                for message_line in normalized.split("\n"):
                    out.append(f"\t{message_line}" if message_line else "\t")
                index += 1
                while index < len(lines) and lines[index].startswith((" ", "\t")):
                    index += 1
                replaced = True
                continue
            out.append(line)
            index += 1
        if not replaced:
            raise VCSError("p4 change: form is missing a Description field")
        return "\n".join(out) + ("\n" if form.endswith("\n") else "")

    def _update_pending_changelist(
        self,
        message: str,
        action: str,
        opened: Sequence[dict[str, str]] | None = None,
    ) -> str:
        """Describe the single pending changelist for the opened files.

        Shared by ``checkpoint`` and ``commit`` so both create or update a
        numbered changelist and report the action name in error messages.
        """
        items = self._opened() if opened is None else opened
        if not items:
            raise VCSError(f"p4 {action}: nothing is opened")
        changes = sorted({item["change"] for item in items})
        if changes == ["default"]:
            form = self._p4("change", "-o")
            created = self._p4("change", "-i", input_text=self._with_safe_description(form, message))
            match = re.search(r"Change (\d+) created", created)
            if not match:
                raise VCSError(f"p4 {action}: could not read the new changelist number from {created!r}")
            return match[1]
        if len(changes) == 1 and changes[0] != "default":
            change = changes[0]
            form = self._p4("change", "-o", change)
            self._p4("change", "-i", input_text=self._with_safe_description(form, message))
            return change
        raise VCSError(
            f"p4 {action}: opened files span several changelists ({', '.join(changes)}); "
            "use one pending changelist"
        )

    @override
    def checkpoint(self, message: str) -> None:
        change = self._update_pending_changelist(message, "checkpoint")
        try:
            self._p4("shelve", "-c", change)
        except VCSError as exc:
            if _is_benign_p4_error(exc, _P4_ALREADY_SHELVED):
                self._p4("shelve", "-r", "-c", change)
            else:
                raise

    @override
    def commit(self, message: str) -> None:
        opened = self._opened()
        if not opened:
            raise VCSError("p4 commit: nothing is opened (run stage or prepare-paths first)")
        if sorted({item["change"] for item in opened}) == ["default"]:
            self._p4("submit", "-d", message, capture=False)
            return
        change = self._update_pending_changelist(message, "commit", opened)
        self._p4("submit", "-c", change, capture=False)

    @override
    def fetch(self, remote: str | None = None, ref: str | None = None) -> None:
        # Nothing to sync: opened files and history live on the server, and
        # `p4 sync` changes the working copy, which fetch must not do.
        return None

    @override
    def update(self) -> None:
        self._p4("sync", capture=False)

    @classmethod
    @override
    def checkout(cls, url: str, dest: Path) -> None:
        raise VCSError(
            "p4: checkout is not supported; create a Perforce workspace with `p4 client` "
            "and sync it (see tools/perforce/README.md)"
        )

    @override
    def push(self, remote: str, ref: str, set_upstream: bool = False) -> None:
        raise VCSError(
            "p4 is centralized: `commit` already submits the opened change to the depot with "
            "`p4 submit`; there is nothing to push"
        )

    @override
    def reset_worktree(self) -> None:
        opened = self._opened()
        if opened:
            self._p4("revert", *(item["depotFile"] for item in opened))
        # clean restores unopened edits and removes untracked files in the
        # client view, like `git clean -fd` plus `git checkout -- .`. Only the
        # expected "no files to clean" outcome is ignored; server, permission
        # or locked-file errors must reach the caller.
        try:
            self._p4("clean")
        except VCSError as exc:
            if not _is_benign_p4_error(exc, _P4_NO_FILES_TO_CLEAN):
                raise

    @override
    def cat(self, rev: str, path: str) -> str:
        if "," in rev:
            raise VCSError(f"p4 cat: revision {rev!r} is a range; pass a single revision")
        spec = self._pathspec(path)
        if rev.startswith(("#", "@")):
            filespec = f"{spec}{rev}"
        elif re.fullmatch(r"\d+", rev) or "/" in rev:
            # A change number (what `log` prints), date or label.
            filespec = f"{spec}@{rev}"
        else:
            # A revision such as head, have or none, or a revision number.
            filespec = f"{spec}#{rev}"
        return self._p4("print", "-q", filespec)


# Registry, in detection-priority order. New VCS bridges register here.
# Jujutsu precedes Git: a colocated jj/Git repository carries both .jj and
# .git at the same root, and detection keeps the first match on a tie.
BACKENDS: tuple[type[VCSBackend], ...] = (
    JujutsuBackend,
    GitBackend,
    MercurialBackend,
    FossilBackend,
    SubversionBackend,
    PerforceBackend,
)

_BACKENDS_BY_NAME: dict[str, type[VCSBackend]] = {b.name: b for b in BACKENDS}


def detect_backend(start: Path) -> VCSBackend | None:
    """Detect the backend governing the working copy at/above ``start``.

    When working copies of two VCS nest, the innermost (longest root path)
    wins, matching how the VCS tools themselves resolve the active repo.
    """
    best: VCSBackend | None = None
    best_len = -1
    for backend_cls in BACKENDS:
        root = backend_cls.detect(start)
        if root is not None and len(root.parts) > best_len:
            best = backend_cls(root)
            best_len = len(root.parts)
    return best


def get_backend(start: Path, override: str | None = None) -> VCSBackend:
    """Resolve the backend: explicit ``override`` / ``MAGPIE_VCS`` else detect."""
    forced = override or os.environ.get(BACKEND_ENV)
    if forced:
        backend_cls = _BACKENDS_BY_NAME.get(forced)
        if backend_cls is None:
            known = ", ".join(sorted(_BACKENDS_BY_NAME))
            raise VCSError(f"unknown backend '{forced}' (known: {known})")
        root = backend_cls.detect(start) or start
        return backend_cls(root)
    backend = detect_backend(start)
    if backend is None:
        raise VCSError(f"no supported VCS working copy found at or above {start}")
    return backend


# --------------------------------------------------------------------------
# Hosting probe — is the project Subversion-hosted? (read by `setup`)
# --------------------------------------------------------------------------

#: The trailer git-svn writes into every commit it imports from Subversion.
_GIT_SVN_ID = re.compile(r"^git-svn-id: (\S+)@(\d+) ([0-9a-fA-F-]{36})\s*$", re.MULTILINE)

#: The layout the svn backend supports, as `probe` reports it.
STANDARD_LAYOUT = "trunk/branches/tags"


def _svn_location(url: str, repository_root: str | None) -> dict[str, str | None]:
    """Describe an svn URL: its repository root, project base URL, line of work and layout."""
    url = url.rstrip("/")
    root = repository_root.rstrip("/") if repository_root else None
    if root and (url == root or url.startswith(root + "/")):
        base, rel = root, url[len(root) :].strip("/")
    else:
        # Root unknown: split the URL's path, which the rightmost-marker rule makes safe.
        split = urlsplit(url)
        base, rel = f"{split.scheme}://{split.netloc}", split.path.strip("/")
    layout = _split_layout(base, rel.split("/") if rel else [])
    return {
        "url": url,
        "repository_root": root,
        "project_url": layout[0] if layout else url,
        "line_of_work": unquote(layout[1]) if layout else None,
        "layout": STANDARD_LAYOUT if layout else "other",
    }


def _probe_svn_wc(root: Path, notes: list[str]) -> dict[str, str | None] | None:
    """Read an svn working copy's URL and repository from local metadata only."""
    if SubversionBackend.is_available():
        try:
            # `svn info` on a working-copy path reads .svn/ only; it never contacts the server.
            info = ET.fromstring(_run(["svn", "--non-interactive", "info", "--xml", "."], root))
        except (VCSError, ET.ParseError) as exc:
            notes.append(f"`svn info` failed ({exc}); read .svn/wc.db instead")
        else:
            url = info.findtext("entry/url")
            if url:
                location = _svn_location(url, info.findtext("entry/repository/root") or None)
                return {
                    **location,
                    "uuid": info.findtext("entry/repository/uuid") or None,
                    "source": "svn info",
                }
    else:
        notes.append("svn 1.9+ is not installed; read .svn/wc.db instead")
    db = root / ".svn" / "wc.db"
    try:
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT r.root, r.uuid, n.repos_path FROM nodes n JOIN repository r ON r.id = n.repos_id "
                "WHERE n.local_relpath = '' AND n.op_depth = 0"
            ).fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        notes.append(f"could not read {db}: {exc}")
        return None
    if row is None:
        notes.append(f"{db} names no repository for the working-copy root")
        return None
    repository_root, uuid, repos_path = (str(v) if v is not None else "" for v in row)
    url = repository_root.rstrip("/") + (f"/{quote(repos_path)}" if repos_path else "")
    return {**_svn_location(url, repository_root or None), "uuid": uuid or None, "source": ".svn/wc.db"}


# `probe` is offline: git fetches no missing object, and has no transport to do it with.
_OFFLINE_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}


def _git_read(root: Path, *args: str) -> str | None:
    try:
        return _run(["git", *args], root, extra_env=_OFFLINE_ENV)
    except VCSError:
        return None


# Without its signature: `log.showSignature` would start the program `gpg.program` names.
_GIT_LAST_MESSAGE = ("log", "-n", "1", "--no-show-signature", "--format=%B", "HEAD")


def _probe_git(root: Path, notes: list[str]) -> tuple[str, dict[str, str | None] | None]:
    """Classify a Git checkout: a git-svn clone, a git-svn mirror, or plain Git."""
    remotes: dict[str, dict[str, str]] = {}
    for line in (_git_read(root, "config", "--get-regexp", r"^svn-remote\.") or "").splitlines():
        key, _, value = line.partition(" ")
        name, _, field = key.removeprefix("svn-remote.").rpartition(".")
        remotes.setdefault(name, {}).setdefault(field, value)  # first `fetch` wins
    named = {n: r for n, r in remotes.items() if r.get("url")}
    if named:
        name = "svn" if "svn" in named else sorted(named)[0]
        remote = named[name]
        fetched = remote.get("fetch", "").partition(":")[0].strip("/")
        url = remote["url"].rstrip("/") + (f"/{fetched}" if fetched else "")
        repository_root = uuid = None
        common = _git_read(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        metadata = Path(common.strip()) / "svn" / ".metadata" if common else None
        if metadata is not None and metadata.is_file():
            repository_root = _git_read(root, "config", "-f", str(metadata), f"svn-remote.{name}.reposRoot")
            uuid = _git_read(root, "config", "-f", str(metadata), f"svn-remote.{name}.uuid")
        if not repository_root:
            notes.append("git-svn has not recorded the repository root yet (no .git/svn/.metadata)")
        location = _svn_location(url, repository_root.strip() if repository_root else None)
        return "git-svn-clone", {
            **location,
            "uuid": uuid.strip() if uuid else None,
            "source": "git-svn config",
        }
    match = _GIT_SVN_ID.search(_git_read(root, *_GIT_LAST_MESSAGE) or "")
    if match:
        notes.append(
            "HEAD carries a git-svn-id trailer but there is no svn-remote: a read-only mirror of "
            "Subversion; its repository root is not knowable offline"
        )
        return "git-svn-mirror", {**_svn_location(match[1], None), "uuid": match[3], "source": "git-svn-id"}
    return "git", None


def probe(start: Path) -> dict[str, object]:
    """Report whether the project at ``start`` is Subversion-hosted, and where.

    Read-only and offline: it reads working-copy metadata (``svn info``, ``.svn/wc.db``,
    git config, ``.git/svn/.metadata``, HEAD's message) and never runs a command that
    reaches a server. ``kind`` is ``svn-working-copy``, ``git-svn-clone``, ``git-svn-mirror``,
    another backend's name (``git``, ``hg``, ``fossil``, ``jj``, ``p4``) or ``none``; ``proposal`` holds the
    ``project.md`` values a Subversion-hosted project would declare, else ``None``.
    """
    notes: list[str] = []
    backend = detect_backend(start)
    kind = backend.name if backend else "none"
    svn: dict[str, str | None] | None = None
    if isinstance(backend, SubversionBackend):
        kind = "svn-working-copy"
        svn = _probe_svn_wc(backend.root, notes)
    elif isinstance(backend, GitBackend):
        kind, svn = _probe_git(backend.root, notes)
        svn_root = SubversionBackend.detect(start)
        if svn_root is not None:
            notes.append(
                f"an svn working copy at {svn_root} also contains this path; magpie-vcs uses git here"
            )
    svn_hosted = kind in ("svn-working-copy", "git-svn-clone", "git-svn-mirror")
    proposal: dict[str, str | None] | None = None
    if svn_hosted:
        proposal = {
            "vcs_backend": "svn",
            "svn_url": svn["project_url"] if svn else None,
            "svn_repository_root": svn["repository_root"] if svn else None,
            "upstream_default_branch": "trunk" if svn and svn["layout"] == STANDARD_LAYOUT else None,
        }
        if svn and svn["layout"] != STANDARD_LAYOUT:
            notes.append(
                f"{svn['url']} is not under a trunk/branches/tags layout: the svn backend's "
                "new-branch and name-based switch refuse there"
            )
        if kind != "svn-working-copy":
            notes.append(
                "this checkout is Git: magpie-vcs drives it with the git backend, which cannot commit "
                "to Subversion; the svn backend needs an `svn checkout` of the project"
            )
    return {
        "path": str(start),
        "backend": backend.name if backend else None,
        "root": str(backend.root) if backend else None,
        "kind": kind,
        "svn_hosted": svn_hosted,
        "svn": svn,
        "proposal": proposal,
        "notes": notes,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="magpie-vcs",
        description="Source-control capability — backend-dispatching VCS operations.",
    )
    parser.add_argument("-C", "--cwd", default=".", help="working-copy path (default: .)")
    parser.add_argument("--backend", help=f"force a backend (else detect / ${BACKEND_ENV})")
    sub = parser.add_subparsers(dest="op", required=True)

    sub.add_parser("detect", help="print the detected backend name")
    sub.add_parser("backends", help="list registered backends + availability")
    sub.add_parser("root", help="print the working-copy root")
    sub.add_parser("probe", help="JSON: is the project Subversion-hosted, and where (read-only, offline)")
    sub.add_parser("status", help="porcelain working-tree status")
    sub.add_parser("clean", help="exit 0 if clean, 1 if dirty")
    sub.add_parser("branch", help="print the current branch")

    p = sub.add_parser("diff", help="show changes")
    p.add_argument("--base", help="diff against this ref")
    p.add_argument("--cached", action="store_true", help="diff the staged change")
    p.add_argument("-o", "--output", help="write the diff to this file (a patch) instead of stdout")
    p.add_argument("paths", nargs="*")

    p = sub.add_parser("log", help="history read")
    p.add_argument("-n", "--max-count", type=int)
    p.add_argument("--grep")
    p.add_argument("--author")
    p.add_argument("--since")
    p.add_argument("paths", nargs="*")

    p = sub.add_parser("new-branch", help="create + switch to a branch")
    _add_scrub_args(p, gate=True)
    p.add_argument("name")

    p = sub.add_parser("switch", help="switch to an existing ref")
    p.add_argument("ref")

    p = sub.add_parser("stage", help="stage paths for commit")
    p.add_argument("paths", nargs="+")

    p = sub.add_parser("prepare-paths", help="open paths for edit/add/delete before changing them")
    p.add_argument("paths", nargs="+")

    p = sub.add_parser("commit", help="record the staged change")
    msg = p.add_mutually_exclusive_group(required=True)
    msg.add_argument("-m", "--message")
    msg.add_argument("-F", "--message-file", help="read the message from this file")
    _add_scrub_args(p, gate=True)

    p = sub.add_parser("checkpoint", help="save the staged change without publishing it")
    msg = p.add_mutually_exclusive_group(required=True)
    msg.add_argument("-m", "--message")
    msg.add_argument("-F", "--message-file", help="read the message from this file")
    _add_scrub_args(p, gate=True)

    p = sub.add_parser("fix-flow", help="print (JSON) the security fix flow for this working copy")
    p.add_argument("--declared", help="the manifest's Tools enabled -> Source control value")

    p = sub.add_parser("scrub", help="embargo scrub of a message, the working-copy diff and a branch name")
    p.add_argument("-F", "--message-file", help="the commit message to scrub")
    p.add_argument("--diff", action="store_true", help="scrub the lines the working-copy diff adds")
    p.add_argument("--diff-file", help="scrub the lines this patch file adds")
    p.add_argument("--branch", help="a branch name to scrub")
    _add_scrub_args(p, gate=False)

    p = sub.add_parser(
        "propose-commit", help="print (JSON) the scrubbed commit proposal (centralized backends)"
    )
    p.add_argument("-F", "--message-file", required=True, help="the agreed commit message")
    p.add_argument("--branch", help="also propose new-branch <name> before the commit")
    p.add_argument(
        "--expect", action="append", required=True, help="an agreed path (file or directory); repeatable"
    )
    _add_scrub_args(p, gate=False)

    p = sub.add_parser("fetch", help="sync refs from the forge")
    p.add_argument("remote", nargs="?")
    p.add_argument("ref", nargs="?")

    sub.add_parser("update", help="bring the working copy up to date (never merges)")

    p = sub.add_parser("checkout", help="create a new working copy (needs --backend)")
    p.add_argument("url")
    p.add_argument("dest")

    p = sub.add_parser("push", help="publish a ref to the forge")
    p.add_argument("-u", "--set-upstream", action="store_true")
    p.add_argument("remote")
    p.add_argument("ref")

    sub.add_parser("reset-worktree", help="discard all uncommitted changes")

    p = sub.add_parser("cat", help="print file content at a specific revision")
    p.add_argument("rev", help="revision or ref")
    p.add_argument("path", help="file path relative to repository root")

    return parser


def _add_scrub_args(p: argparse.ArgumentParser, *, gate: bool) -> None:
    if gate:
        p.add_argument(
            "--scrub",
            action="store_true",
            help="refuse (exit 3) before running the VCS when the publication scrub finds a hit",
        )
    p.add_argument("--term", action="append", default=[], help="an extra forbidden term; repeatable")
    p.add_argument(
        "--allow", action="append", default=[], help="drop a default term by its label (the user's call)"
    )
    p.add_argument(
        "--private-file",
        action="append",
        default=[],
        help="private text (e.g. the tracker issue) the message must not quote; repeatable",
    )


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError as exc:
        raise VCSError(f"cannot read {path}: {exc.strerror}") from exc


def _scrub_kwargs(ns: argparse.Namespace) -> dict[str, Any]:
    return {
        "extra_terms": ns.term,
        "allow": ns.allow,
        "private_texts": [_read(f) for f in ns.private_file],
    }


def _gate(ns: argparse.Namespace, **surfaces: Any) -> int | None:
    """Run the publication scrub for a gated write; return 3 (and say why) on a hit."""
    if not getattr(ns, "scrub", False):
        return None
    result = publication.scrub(**surfaces, **_scrub_kwargs(ns))
    if result["clean"]:
        return None
    print(f"magpie-vcs: {ns.op} refused by the publication scrub:", file=sys.stderr)
    print(json.dumps(result["hits"], indent=2), file=sys.stderr)
    return 3


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns a process exit code."""
    parser = _build_parser()
    ns = parser.parse_args(argv)
    start = Path(ns.cwd).resolve()

    try:
        if ns.op == "backends":
            for backend_cls in BACKENDS:
                avail = "available" if backend_cls.is_available() else "not installed"
                print(f"{backend_cls.name}\t{avail}")
            return 0
        if ns.op == "probe":
            print(json.dumps(probe(start), indent=2))
            return 0

        if ns.op == "fix-flow":
            try:
                found: VCSBackend | None = get_backend(start, ns.backend)
            except VCSError:
                if not ns.declared:
                    raise
                found = None
            flow = publication.fix_flow(
                found.name if found else None, found.distributed if found else None, ns.declared
            )
            print(json.dumps(flow, indent=2))
            return 0

        if ns.op == "checkout":
            # There is no working copy to detect yet, so the backend is named.
            forced = ns.backend or os.environ.get(BACKEND_ENV) or ""
            checkout_cls = _BACKENDS_BY_NAME.get(forced)
            if checkout_cls is None:
                known = ", ".join(sorted(_BACKENDS_BY_NAME))
                raise VCSError(f"checkout needs --backend (or ${BACKEND_ENV}) naming one of: {known}")
            checkout_cls.checkout(ns.url, (start / ns.dest).resolve())
            return 0

        backend = get_backend(start, ns.backend)

        if ns.op == "detect":
            print(backend.name)
        elif ns.op == "root":
            print(str(backend.root))
        elif ns.op == "status":
            sys.stdout.write(backend.status())
        elif ns.op == "clean":
            return 0 if backend.is_clean() else 1
        elif ns.op == "branch":
            print(backend.current_branch())
        elif ns.op == "diff":
            patch = backend.diff(base=ns.base, cached=ns.cached, paths=ns.paths)
            if ns.output:
                Path(ns.output).write_text(patch)
            else:
                sys.stdout.write(patch)
        elif ns.op == "log":
            sys.stdout.write(
                backend.log(
                    max_count=ns.max_count,
                    grep=ns.grep,
                    author=ns.author,
                    since=ns.since,
                    paths=ns.paths,
                )
            )
        elif ns.op == "new-branch":
            refused = _gate(ns, branch=ns.name)
            if refused:
                return refused
            backend.create_branch(ns.name)
        elif ns.op == "switch":
            backend.switch(ns.ref)
        elif ns.op == "stage":
            backend.stage(ns.paths)
        elif ns.op == "prepare-paths":
            backend.prepare_paths(ns.paths)
        elif ns.op == "commit":
            message = ns.message if ns.message is not None else _read(ns.message_file)
            if ns.scrub:
                # What the commit publishes: staged changes on a distributed
                # backend, every change in the working copy on a centralized one.
                diff = backend.diff(cached=True) if backend.distributed else backend.diff()
                refused = _gate(ns, message=message, diff=diff)
                if refused:
                    return refused
            backend.commit(message)
        elif ns.op == "checkpoint":
            message = ns.message if ns.message is not None else _read(ns.message_file)
            if ns.scrub:
                diff = backend.diff(cached=True) if backend.distributed else backend.diff()
                refused = _gate(ns, message=message, diff=diff)
                if refused:
                    return refused
            backend.checkpoint(message)
        elif ns.op == "scrub":
            result = publication.scrub(
                message=_read(ns.message_file) if ns.message_file else None,
                diff=(backend.diff() if ns.diff else "") + (_read(ns.diff_file) if ns.diff_file else ""),
                branch=ns.branch,
                **_scrub_kwargs(ns),
            )
            print(json.dumps(result, indent=2))
            return 0 if result["clean"] else 1
        elif ns.op == "propose-commit":
            proposal = publication.commit_proposal(
                backend,
                message=_read(ns.message_file),
                message_file=str(Path(ns.message_file).resolve()),
                branch=ns.branch,
                expect=ns.expect,
                extra_terms=ns.term,
                allow=ns.allow,
                private_files=[str(Path(f).resolve()) for f in ns.private_file],
            )
            print(json.dumps(proposal, indent=2))
            return 0 if proposal["ready"] else 1
        elif ns.op == "fetch":
            backend.fetch(ns.remote, ns.ref)
        elif ns.op == "update":
            backend.update()
        elif ns.op == "push":
            backend.push(ns.remote, ns.ref, set_upstream=ns.set_upstream)
        elif ns.op == "reset-worktree":
            backend.reset_worktree()
        elif ns.op == "cat":
            sys.stdout.write(backend.cat(ns.rev, ns.path))
        else:  # pragma: no cover - argparse enforces the choices
            parser.error(f"unknown operation {ns.op!r}")
    except (VCSError, publication.PublicationError) as exc:
        print(f"magpie-vcs: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
