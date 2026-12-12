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

"""Own the run directory, the pid file, the sockets and the process lifetime.

The daemon runs OUTSIDE the sandbox, with the operator's own privileges,
while the run directory it serves out of (``.apache-magpie-local/run/``
in an adopted project, ``<git-common-dir>/apache-magpie/run/<worktree-id>/``
otherwise
-- see ``layers.default_run_dir``) lives where the sandboxed agent can write,
delete and symlink freely. Every guard in this module exists to stop a
planted symlink, a pre-existing non-directory, or a stale/foreign pid
file from turning "start the gateway" into "the daemon opens, writes or
binds something the agent chose instead of something the operator
chose". See the Task 10 round-1 review findings for the threat model
each function below closes.
"""

import asyncio
import contextlib
import fcntl
import functools
import logging
import os
import platform as _platform
import re
import signal
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from . import backends as _backends
from .builder import BUILDER_MEMORY_BYTES, BUILDER_PIDS_LIMIT, BuilderManager
from .labels import project_slug
from .layers import LOCAL_DIR, git_common_dir, main_worktree, personal_dir, personal_layers
from .ledger import ImageLedger, default_ledger_path
from .policy import PolicyContext, write_protected_paths
from .relay import Handler, Relay, serve_unix, unix_connector

log = logging.getLogger("container-gateway")
MAX_SUN_PATH = 103
_PID_RE = re.compile(r"^[0-9]{1,10}$")
# How long shutdown waits for a listening socket to finish closing once
# its handlers have been cancelled. Nothing should reach it: the wait is
# a backstop against an unexpected straggler holding the process open,
# not part of the normal path.
_CLOSE_TIMEOUT = 5.0


@dataclass
class Config:
    project_root: Path
    run_dir: Path
    backends: tuple[str, ...]
    egress_mode: str
    egress_port: int
    egress_host: str | None
    extra_bind_roots: tuple[Path, ...]
    idle_timeout: float
    log_level: str
    pid_file: Path
    # Bounds every short backend round trip the relay makes on the
    # client's behalf (label-check inspects, the connect, the first
    # response head). Never bounds a streamed body or a hijacked pipe.
    # See Task 10 addendum Ruling A.
    backend_timeout: float = 60.0
    # Run the gateway-owned BuildKit builder (builder.py) for buildx's
    # docker-container driver. Off unless the operator asks for it.
    buildkit: bool = False
    # The builder's limits, set only by the operator (--buildkit-memory,
    # --buildkit-pids); None leaves that limit unset.
    buildkit_memory: int | None = BUILDER_MEMORY_BYTES
    buildkit_pids: int | None = BUILDER_PIDS_LIMIT


def backend_key(socket_path: Path) -> Path:
    """One key per daemon: the socket's resolved path, else the path as given.

    Two sockets can reach one daemon -- a symlink, or a docker socket that
    resolves to podman's -- and each daemon must have exactly one builder
    manager: two would share the builder's fixed name and force-remove
    each other's container.
    """
    try:
        return Path(os.path.realpath(socket_path))
    except OSError, ValueError:
        return socket_path


def builder_for(
    builders: dict[Path, BuilderManager], socket_path: Path, make: Callable[[], BuilderManager]
) -> BuilderManager:
    """The manager for the daemon behind ``socket_path``, made on first use and then shared."""
    key = backend_key(socket_path)
    manager = builders.get(key)
    if manager is None:
        manager = builders[key] = make()
    return manager


def ledger_for(ledgers: dict[Path, ImageLedger], ledger_path: Path | None) -> ImageLedger | None:
    """One ``ImageLedger`` per resolved ledger path, shared across relays in a daemon."""
    if ledger_path is None:
        return None
    try:
        key = Path(os.path.realpath(ledger_path))
    except OSError, ValueError:
        key = ledger_path
    ledger = ledgers.get(key)
    if ledger is None:
        ledger = ledgers[key] = ImageLedger(ledger_path)
    return ledger


def paths(run_dir: Path) -> dict[str, Path]:
    return {
        "podman": run_dir / "podman.sock",
        "docker": run_dir / "docker.sock",
        "pid": run_dir / "container-gateway.pid",
    }


def check_socket_path(p: Path) -> None:
    if len(str(p).encode()) > MAX_SUN_PATH:
        print(
            f"container-gateway: socket path too long ({len(str(p).encode())} bytes > {MAX_SUN_PATH}: {p}); "
            "pass a shorter --run-dir",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _refuse(message: str) -> NoReturn:
    print(f"container-gateway: {message}", file=sys.stderr)
    raise SystemExit(2)


def _lstat_or_none(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _refuse_if_symlink(path: Path, label: str) -> None:
    st = _lstat_or_none(path)
    if st is not None and stat.S_ISLNK(st.st_mode):
        _refuse(f"{label} ({path}) is a symlink; refusing")


def _resolved_existing_project_root(project_root: Path) -> Path:
    resolved = project_root.resolve()
    if not resolved.is_dir():
        _refuse(f"project root ({resolved}) does not exist")
    return resolved


def _owned_private_dir_status(path: Path, label: str) -> bool:
    """Whether ``path`` exists and is a safe, private directory -- without creating it.

    ``True``: exists, is a directory, owned by the current effective
    user, not group- or world-writable. ``False``: does not exist yet
    (not an attack -- just "nothing here"). Refuses (``SystemExit(2)``)
    for every other shape a present path could have: a symlink, a
    regular file, a foreign owner, a group/world-writable mode.
    """
    _refuse_if_symlink(path, label)
    st = _lstat_or_none(path)
    if st is None:
        return False
    if not stat.S_ISDIR(st.st_mode):
        _refuse(f"{label} ({path}) is not a directory; refusing")
    if st.st_uid != os.geteuid():
        _refuse(f"{label} ({path}) is not owned by the current user; refusing")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        _refuse(f"{label} ({path}) is group- or world-writable; refusing")
    return True


def _ensure_owned_private_dir(path: Path, label: str) -> None:
    """``path`` must not be a symlink; created 0700 when absent.

    An explicit ``mkdir()``, never ``parents=True`` -- each component is
    checked and created one at a time by the caller so a symlink planted
    at an intermediate component is never silently traversed. When it
    already exists it must be a directory owned by the current effective
    user and not group- or world-writable (``_owned_private_dir_status``).
    A ``FileExistsError`` from the ``mkdir`` itself (something else
    created -- or planted -- this path between our check and this call)
    re-runs that same check against whatever is actually there now,
    rather than trusting the race's winner.
    """
    if _owned_private_dir_status(path, label):
        return
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        if not _owned_private_dir_status(path, label):
            _refuse(f"{label} ({path}) could not be created or inspected")


def _project_relative_parts(run_dir: Path, resolved_root: Path, project_root: Path) -> tuple[str, ...] | None:
    """``run_dir``'s components below the project root, or ``None`` when it sits outside it.

    Both spellings of the root are tried -- the resolved one and the one
    the caller passed -- because a caller may have derived ``run_dir``
    from an unresolved ``--project`` value, in which case the two share
    no common prefix even though they name the same directory. The parts
    come back relative either way, to be rebuilt under the *resolved*
    root so the walk below never starts from an unresolved path.

    A ``..`` among the parts gives up on the component-by-component walk
    and reports "outside": ``lstat`` resolves ``..`` in the kernel, so a
    path built one component at a time out of them would not be checking
    what it appears to be checking. Such a ``--run-dir`` is handled by
    the outside branch instead, which resolves the whole parent chain
    once and then ``lstat``s a single final component.
    """
    for base in (resolved_root, project_root):
        try:
            parts = run_dir.relative_to(base).parts
        except ValueError:
            continue
        if parts and ".." not in parts:
            return parts
    return None


def _core_worktree(git_dir: Path) -> Path | None:
    """The resolved ``core.worktree`` of ``git_dir/config``, or None when unset or unreadable."""
    try:
        lines = (git_dir / "config").read_text(encoding="utf-8").splitlines()
    except OSError, UnicodeDecodeError:
        return None
    section = ""
    value = None
    for raw in lines:
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("["):
            section = line[1:].split("]", 1)[0].strip().lower()
            continue
        key, sep, val = line.partition("=")
        if sep and section == "core" and key.strip().lower() == "worktree":
            value = val.strip().strip('"')
    if not value:
        return None
    path = Path(value)
    return (path if path.is_absolute() else git_dir / path).resolve()


def _verified_common_dir(resolved_root: Path, common: Path) -> Path:
    """The resolved git common directory, once it is shown to be this repository's.

    The common directory of a linked worktree is read from the worktree's
    ``.git`` file, which the sandboxed agent can rewrite. Left unchecked,
    that would let it choose where the gateway creates its run directory
    and binds its sockets. So the anchor is accepted only the way git
    itself links a checkout to its repository: the common directory is
    owned by this user, not group- or world-writable, and holds ``HEAD``
    and ``objects/``; and it links back to this checkout. For a linked worktree the private git directory is
    ``<common>/worktrees/<name>`` and its ``gitdir`` file points back at
    this worktree's ``.git``; for a submodule the ``.git`` file names the
    common directory itself, whose ``core.worktree`` points back at this
    checkout. Anything else refuses -- in particular a ``.git`` file
    naming another repository's git directory outright.

    The ownership check does not tell the sandboxed agent from the
    operator, since both run as the same user; it only rules out a
    directory planted by someone else. The back-link is what ties the
    anchor to this checkout.
    """
    resolved_common = common.resolve()
    st = _lstat_or_none(resolved_common)
    if st is None or not stat.S_ISDIR(st.st_mode):
        _refuse(f"the repository's git directory ({common}) is not a directory; refusing")
    if st.st_uid != os.getuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        _refuse(
            f"the repository's git directory ({resolved_common}) is not owned by you "
            "or is group/world-writable; refusing (pass --run-dir)"
        )
    if not (resolved_common / "HEAD").is_file() or not (resolved_common / "objects").is_dir():
        _refuse(f"{resolved_common} is not a git directory (no HEAD/objects); refusing (pass --run-dir)")
    dotgit = resolved_root / ".git"
    if dotgit.is_file():
        try:
            first = dotgit.read_text(encoding="utf-8").splitlines()[0].strip()
        except OSError, UnicodeDecodeError, IndexError:
            _refuse(f"cannot read {dotgit}; refusing (pass --run-dir)")
        gitdir = (dotgit.parent / first.removeprefix("gitdir:").strip()).resolve()
        if gitdir == resolved_common:  # a submodule's gitdir is its own common dir
            if _core_worktree(resolved_common) != resolved_root:
                _refuse(
                    f"{resolved_common}/config has no core.worktree pointing back at {resolved_root}; "
                    "refusing (pass --run-dir)"
                )
        else:
            if gitdir.parent != resolved_common / "worktrees":
                _refuse(
                    f"worktree git directory {gitdir} is not under {resolved_common}/worktrees; "
                    "refusing (pass --run-dir)"
                )
            try:
                back = (gitdir / "gitdir").read_text(encoding="utf-8").strip()
            except OSError, UnicodeDecodeError:
                _refuse(f"{gitdir}/gitdir is missing or unreadable; refusing (pass --run-dir)")
            back_path = Path(back) if Path(back).is_absolute() else gitdir / back
            if back_path.resolve() != dotgit.resolve():
                _refuse(f"{gitdir}/gitdir does not point back at {dotgit}; refusing (pass --run-dir)")
    return resolved_common


def _owned_components(
    run_dir: Path, resolved_root: Path, project_root: Path
) -> list[tuple[Path, str]] | None:
    """Every path component the gateway itself creates and opens, top-down.

    The trust anchor is the operator's own ``--project`` value, resolved
    once. A symlink anywhere in the ancestor chain *above* that anchor is
    the operating system's or the operator's own layout -- ``/tmp`` and
    ``/var`` are symlinks on macOS, a home directory can sit on a linked
    volume -- and is followed, not treated as hostile. What the sandboxed
    agent can actually plant is a component the gateway creates *below*
    the anchor, and each of those is checked one at a time with ``lstat``.

    Inside the project tree the components are every step from the
    resolved project root down to the run directory --
    ``.apache-magpie-local`` then ``run`` in an adopted project's default
    layout, ``.git`` then ``apache-magpie``, ``run`` and ``main`` in an
    unadopted main checkout. An unadopted linked worktree's run directory
    sits under the repository's git common directory (the main checkout's
    ``.git``), which is then the anchor and ``apache-magpie``, ``run`` and
    ``<worktree-id>`` the owned components. For a custom
    ``--run-dir`` outside both, the anchor is that
    directory's own parent, which this module never creates and which is
    resolved rather than refused; the run directory itself is then the
    only owned component. Either way the pid file and the sockets inside
    the run directory are guarded separately, by ``check_socket_type``
    and the ``O_NOFOLLOW`` opens.

    ``None`` means an ancestor the gateway does not own is simply absent:
    a refusal for ``check_run_dir``, "nothing has ever been served here"
    for ``validate_run_dir``.
    """
    parts = _project_relative_parts(run_dir, resolved_root, project_root)
    if parts is not None:
        components: list[tuple[Path, str]] = []
        current = resolved_root
        for part in parts[:-1]:
            current = current / part
            components.append((current, f"the project's {part} directory"))
        components.append((current / parts[-1], "the run directory"))
        return components
    # A linked worktree of a repository that has not adopted Magpie serves
    # from `<git-common-dir>/apache-magpie/run/<id>`, and its common directory is
    # the main checkout's `.git`, outside this worktree. That directory is
    # the second trust anchor: it exists whenever the repository does, and
    # the components below it -- `apache-magpie`, `run`, `<worktree-id>` -- are created
    # and checked one at a time exactly like the in-tree ones above.
    common = git_common_dir(resolved_root)
    if common is not None:
        parts = _project_relative_parts(run_dir, common.resolve(), common)
        if parts is not None:
            resolved_common = _verified_common_dir(resolved_root, common)
            components = []
            current = resolved_common
            for part in parts[:-1]:
                current = current / part
                components.append((current, f"the repository's git-directory {part} directory"))
            components.append((current / parts[-1], "the run directory"))
            return components
    parent = run_dir.parent
    if _lstat_or_none(parent) is None:
        return None
    resolved_parent = parent.resolve()
    if not resolved_parent.is_dir():
        _refuse(f"the run directory's parent ({parent}) is not a directory; refusing")
    return [(resolved_parent / run_dir.name, "the run directory")]


def check_run_dir(run_dir: Path, project_root: Path) -> None:
    """Guarantee ``run_dir`` is a real, owned, non-symlinked, private directory
    at the moment this check runs.

    ``project_root`` is resolved once -- a symlinked *project root*, or a
    symlink anywhere above it, is the operator's or the host's own
    layout, and it must already exist (this function creates directories
    below the anchor, never the anchor itself). Every component the
    gateway owns below that anchor is then walked top-down with
    ``lstat``, refusing a symlink, a non-directory, a foreign owner or a
    group/world-writable mode on each one before creating or trusting the
    next: see ``_owned_components`` for which components those are.

    This closes the symlink-plant attack *at check time*; it does not by
    itself pin the directory components against a race between this
    check and a later operation inside them -- an attacker who can still
    write to a checked-safe parent after this call returns could still
    swap a directory for a symlink before the next thing that touches it.
    What IS pinned across that gap is the *file* opens downstream of this
    check: the pid file and the daemon log are opened with ``O_NOFOLLOW``,
    which atomically refuses a symlink at the exact moment of that open,
    independent of whatever this function saw a moment earlier.
    """
    resolved_root = _resolved_existing_project_root(project_root)
    components = _owned_components(run_dir, resolved_root, project_root)
    if components is None:
        _refuse(f"the run directory's parent ({run_dir.parent}) does not exist")
    for path, label in components:
        _ensure_owned_private_dir(path, label)


def validate_run_dir(run_dir: Path, project_root: Path) -> bool:
    """Read-only counterpart to ``check_run_dir``, for ``status``/``stop``.

    Those commands must never create anything -- inspecting a project
    that has never been served should have no side effects -- but they
    must not silently walk *through* a planted symlink just because they
    only read. Returns ``True`` when every relevant component exists and
    passes the same checks ``check_run_dir`` enforces; ``False`` when a
    component is simply missing, which callers read as "not running", not
    as an attack. A symlink, wrong owner, wrong type or wrong mode on a
    component that DOES exist still refuses with ``SystemExit(2)``.
    """
    resolved_root = project_root.resolve()
    if not resolved_root.is_dir():
        return False  # nothing has ever been served from a project that is not there
    components = _owned_components(run_dir, resolved_root, project_root)
    if components is None:
        return False
    # `all` short-circuits, so the first missing component stops the walk
    # rather than reporting on paths below one that is not there yet.
    return all(_owned_private_dir_status(path, label) for path, label in components)


def check_socket_type(p: Path) -> None:
    """Refuse to bind over anything but a stale unix socket or nothing at all.

    A symlink, a regular file or a directory sitting at a gateway socket
    path is not something ``run()`` should ever silently remove and
    replace -- it only unlinks a path after this check has confirmed
    whatever is there really is a stale socket (or nothing).
    """
    st = _lstat_or_none(p)
    if st is not None and not stat.S_ISSOCK(st.st_mode):
        _refuse(f"{p} exists and is not a socket; refusing to bind over it")


def read_pid(pid_file: Path) -> int | None:
    """The pid recorded in ``pid_file``, or ``None`` if it is missing or unsafe.

    Only a bare, base-10, 1-to-10-digit integer greater than 1 is
    accepted -- ``-1``, ``0``, ``1``, non-numeric content and anything
    with trailing garbage all read as ``None``. This is what keeps a
    corrupted or hostile pid file from ever reaching ``os.kill()``:
    ``kill(-1, ...)`` signals every process the caller owns, and ``kill(1,
    ...)`` targets init.
    """
    try:
        text = pid_file.read_text().strip()
    except OSError:
        return None
    if not _PID_RE.fullmatch(text):
        return None
    pid = int(text)
    return pid if pid > 1 else None


def pid_file_is_trustworthy(pid_file: Path) -> bool | None:
    """Whether ``pid_file`` is safe for ``status``/``stop`` to act on.

    ``None``: does not exist yet -- nothing has been distrusted, there is
    simply nothing there. ``True``: exists, is a regular file (not a
    symlink), owned by the current effective user, mode exactly ``0600``
    -- exactly the shape ``acquire_pid_lock`` creates. ``False``: exists
    but fails one of those checks -- a symlink, someone else's file, or a
    mode the agent (or anything else) widened or narrowed after the fact.
    Callers never signal or otherwise trust a file this returns ``False``
    for, and never need to distinguish "doesn't exist" from "exists but
    is fine" for their own decision -- both are handled by the ``bool()``
    of this return value except where the caller needs to tell "never
    served" apart from "untrustworthy", which is why this returns
    ``None`` rather than folding that case into ``False``.
    """
    st = _lstat_or_none(pid_file)
    if st is None:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return False
    if st.st_uid != os.geteuid():
        return False
    return st.st_mode & 0o777 == 0o600


def pid_alive(pid: int) -> bool:
    """A cheap liveness probe -- kept only as a fast-path helper for the
    ``stop`` wait loop. The authoritative liveness signal is the pid-file
    flock (see ``acquire_pid_lock`` / ``probe_pid_lock``), not this.
    """
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _open_pid_fd(pid_file: Path, flags: int) -> int:
    """Open the pid file, never following a symlink at that exact path."""
    return os.open(pid_file, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)


def acquire_pid_lock(pid_file: Path) -> int | None:
    """Become the single serving instance for ``pid_file``, or find out we are not.

    On success, returns an fd holding ``LOCK_EX`` for as long as it stays
    open, with our pid already written into it. The caller keeps this fd
    open (and never closes it) for the process's entire life -- closing
    it, or letting it be garbage collected, drops the lock. Returns
    ``None`` when another live instance already holds the lock.

    The fd is opened WITHOUT ``O_TRUNC`` -- truncating unconditionally at
    open time would blank a live daemon's pid file the instant a second,
    losing ``serve`` invocation merely probes it, even though that
    second invocation never wins the lock. The file's content is only
    ever rewritten *after* the lock is actually won, so a contended probe
    leaves the live instance's displayed pid untouched.
    """
    try:
        fd = _open_pid_fd(pid_file, os.O_WRONLY | os.O_CREAT)
    except OSError as exc:
        _refuse(f"{pid_file} could not be opened safely (symlink?): {exc}")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, 0)
    os.write(fd, f"{os.getpid()}\n".encode())
    os.fsync(fd)
    return fd


def probe_pid_lock(pid_file: Path) -> tuple[bool, int | None]:
    """Whether some instance currently holds ``pid_file``'s lock, and its pid.

    ``(False, None)``: nothing has ever served here (the run directory
    does not exist yet), or nothing holds the lock -- a stale pid file,
    if any, is removed in that second case. ``(True, pid)``: the lock is
    held; ``pid`` is whatever ``read_pid`` can validate out of the file,
    which may itself be ``None`` even while the lock is held (unreadable
    or invalid content) -- callers must not signal in that case.
    """
    try:
        fd = _open_pid_fd(pid_file, os.O_RDWR | os.O_CREAT)
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        _refuse(f"{pid_file} could not be opened safely (symlink?): {exc}")
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True, read_pid(pid_file)
        fcntl.flock(fd, fcntl.LOCK_UN)
        pid_file.unlink(missing_ok=True)
        return False, None
    finally:
        os.close(fd)


async def probe_egress(host: str, port: int) -> bool:
    """Whether something is listening on the host loopback at ``port``.

    ``host`` is the in-container alias (``host.containers.internal`` and
    friends) -- it is not dialled directly. The probe checks the gateway
    from the host side, on ``127.0.0.1``, since that is where the
    listener actually binds; the alias only matters once the request is
    inside a container's own network namespace.
    """
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1.0)
    except OSError:
        return False
    w.close()
    with contextlib.suppress(OSError):
        await w.wait_closed()
    return True


def build_context(cfg: Config, backend: _backends.Backend, proxy_env: dict[str, str] | None) -> PolicyContext:
    """The policy context for one backend's relay.

    The project root and whatever ``--extra-bind-root`` names are the only
    bind-mount roots. ``TMPDIR`` was one too and is not any more: on macOS
    it is per-*user*, not per-project (``/var/folders/<..>/T/``), so every
    project on the machine shared one bind root and could mount another
    project's scratch tree -- and the agent's own scratch directory sits
    inside it. An adopter whose tests need a directory outside the project
    tree names it explicitly with ``--extra-bind-root``, which is logged at
    start.
    """
    roots = [cfg.project_root.resolve()]
    roots.extend(root.resolve() for root in cfg.extra_bind_roots)
    # The personal config layer and the run directory are never a bind
    # source on their own: the run directory holds this gateway's sockets,
    # and an unadopted repository's personal layer sits inside `.git/`,
    # which a bind of the project root reaches but a container has no
    # business being handed directly.  A linked worktree of an adopted
    # repository may read and write its main checkout's
    # `.apache-magpie-local/`, so both that one and the worktree's own are
    # excluded, whichever of them exists today.
    root = cfg.project_root.resolve()
    personal: list[Path | None] = [personal_dir(root), *personal_layers(root), root / LOCAL_DIR]
    if (main := main_worktree(root)) is not None:
        personal.append(main / LOCAL_DIR)
    excluded = tuple(dict.fromkeys(p.resolve() for p in (cfg.run_dir, *personal) if p is not None))
    # Files that configure or run code outside the sandbox (the harness
    # settings, hooks and skills, the git hooks and config) are never under a
    # writable bind: the daemon writes for the container, unsandboxed.
    # Snapshotted here from the layout at start, so a `.git` file rewritten
    # mid-session cannot move the git directory out of view; the policy adds
    # the current layout on every request.
    protected_roots = [root, *roots]
    if main is not None:
        protected_roots.append(main.resolve())
    protected = write_protected_paths(*protected_roots)
    return PolicyContext(
        project_slug(cfg.project_root),
        cfg.project_root.resolve(),
        tuple(roots),
        proxy_env,
        cfg.egress_mode,
        excluded_bind_roots=excluded,
        write_protected=protected,
    )


class _Activity:
    """Idle tracking: every accepted connection bumps the clock."""

    def __init__(self) -> None:
        self.last = time.monotonic()

    def wrap(self, relay: Relay) -> Handler:
        async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            self.last = time.monotonic()
            await relay.handle(r, w)
            self.last = time.monotonic()

        return handler


class _Handlers:
    """Every live connection handler, so shutdown can end them itself.

    Since Python 3.12.1 ``asyncio.Server.wait_closed()`` returns only
    once every accepted connection's handler has finished, and the
    relay's handler sits reading the next request for as long as a
    keep-alive client keeps its connection open.
    A gateway that closed its listening sockets and then waited would
    therefore never exit while any client is connected -- not on its
    idle timeout, not on SIGTERM -- so ``container-gateway stop`` would
    wait out its timeout and the session hook would leave a daemon
    behind.
    Shutting down means ending the handlers, not waiting for clients to
    go away on their own: the gateway exits promptly whatever a client
    is doing, and an in-flight request losing its connection at that
    moment is the correct outcome.
    """

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def track(self, handler: Handler) -> Handler:
        """``handler``, with each invocation's own task registered while it runs."""

        async def tracked(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            task = asyncio.current_task()
            if task is not None:
                self._tasks.add(task)
            try:
                await handler(reader, writer)
            finally:
                if task is not None:
                    self._tasks.discard(task)

        return tracked

    async def cancel_all(self) -> None:
        """Cancel every live handler and wait for it to unwind.

        A cancelled handler discards itself as it unwinds, so a second
        pass can only ever see a connection accepted while the first
        pass was running -- which the caller has already made impossible
        by closing the listening sockets before calling this.
        """
        while self._tasks:
            pending = list(self._tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)


async def run(
    cfg: Config,
    *,
    discover_fn: Callable[..., list[_backends.Backend]] = _backends.discover,
    platform: str = _platform.system(),
) -> int:
    logging.basicConfig(level=cfg.log_level.upper(), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    check_run_dir(cfg.run_dir, cfg.project_root)
    p = paths(cfg.run_dir)
    for key in ("podman", "docker"):
        check_socket_path(p[key])

    pid_fd = acquire_pid_lock(cfg.pid_file)
    if pid_fd is None:
        log.info("another instance already holds the pid lock at %s; exiting", cfg.pid_file)
        return 0

    try:
        found = discover_fn(
            platform, os.environ, _backends.default_runner, _backends.socket_answers, frozenset(cfg.backends)
        )
        if not found:
            log.info("no podman or docker backend found; nothing to serve")
            return 0
        by_kind = {b.kind: b for b in found}
        podman = by_kind.get("podman")
        docker = by_kind.get("docker") or podman  # docker CLI speaks the compat API on podman too

        servers: list[asyncio.AbstractServer] = []
        builders: dict[Path, BuilderManager] = {}
        ledgers: dict[Path, ImageLedger] = {}
        project_ledger = ledger_for(
            ledgers,
            default_ledger_path(
                cfg.project_root,
                excluded_roots=(cfg.project_root, cfg.run_dir, *cfg.extra_bind_roots),
            ),
        )
        bound_sockets: list[Path] = []
        activity = _Activity()
        handlers = _Handlers()
        signal_handlers_installed: list[signal.Signals] = []
        loop = asyncio.get_running_loop()
        try:
            for key, backend in (("podman", podman), ("docker", docker)):
                if backend is None:
                    continue
                proxy_env: dict[str, str] | None = None
                if cfg.egress_mode != "off":
                    alias_backend = (
                        backend
                        if cfg.egress_host is None
                        else _backends.Backend(backend.kind, backend.socket, cfg.egress_host)
                    )
                    if await probe_egress(alias_backend.host_alias, cfg.egress_port):
                        proxy_env = _backends.egress_proxy_env(alias_backend, cfg.egress_port)
                    elif cfg.egress_mode == "require":
                        log.warning(
                            "egress gateway unreachable; every container create will be refused (--egress require)"
                        )
                    else:
                        log.warning(
                            "egress gateway not reachable on 127.0.0.1:%s; containers get no proxy (--egress %s)",
                            cfg.egress_port,
                            cfg.egress_mode,
                        )
                ctx = build_context(cfg, backend, proxy_env)
                relay = Relay(
                    unix_connector(backend.socket),
                    ctx,
                    backend_label=str(backend.socket),
                    backend_timeout=cfg.backend_timeout,
                    ledger=project_ledger,
                )
                if cfg.buildkit:
                    # One builder per daemon: when the docker socket is
                    # served by podman too, or is a link to the same
                    # socket, both relays share one manager and its lock.
                    relay.builder = builder_for(
                        builders,
                        backend.socket,
                        functools.partial(
                            BuilderManager,
                            relay.backend_call,
                            ctx.slug,
                            proxy_env,
                            cfg.egress_mode,
                            memory=cfg.buildkit_memory,
                            pids=cfg.buildkit_pids,
                            backend_kind=backend.kind,
                        ),
                    )
                sock_path = p[key]
                check_socket_type(sock_path)
                # The lock is already held (we would not be here
                # otherwise) and `check_socket_type` just confirmed
                # anything present really is a stale socket -- only now
                # is it safe to remove it. `serve_unix` itself performs
                # no unlink of its own.
                sock_path.unlink(missing_ok=True)
                server = await serve_unix(sock_path, handlers.track(activity.wrap(relay)))
                servers.append(server)
                bound_sockets.append(sock_path)
                log.info("%s CLI -> %s (backend %s at %s)", key, sock_path, backend.kind, backend.socket)

            stop = asyncio.Event()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, stop.set)
                signal_handlers_installed.append(sig)
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1.0)
                except TimeoutError:
                    if time.monotonic() - activity.last > cfg.idle_timeout:
                        log.info("idle for %.0fs; exiting", cfg.idle_timeout)
                        break
        finally:
            for sig in signal_handlers_installed:
                loop.remove_signal_handler(sig)
            for s in servers:
                s.close()
            # Only once nothing new can be accepted are the handlers
            # ended; `wait_closed` waits for them, so cancelling them
            # first is what lets that wait return at all.
            await handlers.cancel_all()
            # The builder lives no longer than the gateway that started it.
            for manager in builders.values():
                try:
                    await asyncio.wait_for(manager.shutdown(), _CLOSE_TIMEOUT * 6)
                except TimeoutError:
                    log.warning("removing the BuildKit builder %s timed out", manager.name)
            for s in servers:
                try:
                    await asyncio.wait_for(s.wait_closed(), _CLOSE_TIMEOUT)
                except TimeoutError:
                    log.warning(
                        "a listening socket did not finish closing within %.0fs; exiting anyway",
                        _CLOSE_TIMEOUT,
                    )
            # Only the sockets *this process* bound -- a partial bind
            # failure must not delete a sibling socket another (already
            # running) instance might still be serving from.
            for sock_path in bound_sockets:
                sock_path.unlink(missing_ok=True)
    finally:
        # Unlink FIRST, while the lock is still held (the fd is still
        # open): once the fd is closed the lock is gone, and any window
        # between that and the unlink is a window where a racing `serve`
        # could win the lock on a *new* inode while this pid file is
        # still the old one on disk. Unlinking before closing removes
        # that window instead of merely narrowing it.
        cfg.pid_file.unlink(missing_ok=True)
        os.close(pid_fd)
    return 0
