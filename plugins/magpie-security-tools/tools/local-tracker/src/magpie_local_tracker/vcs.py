# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""The working copy under the tracker: Git or SVN.

Only three things are needed from it: what changed under the tracker root,
a history-preserving move (closing a report in a folder-per-state tracker),
and the commit-and-push that shares a session's work with the team. All of
it is scoped to the tracker root — nothing outside it is ever staged.
"""

import contextlib
import errno
import os
import posixpath
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.platform != "win32":
    import fcntl
    import pwd
else:
    fcntl = None  # type: ignore[assignment]
    pwd = None  # type: ignore[assignment]


class VcsError(RuntimeError):
    pass


class VcsRefused(VcsError):
    """A publish that would send something other than tracker changes."""


# Every git call runs with the helpers git can execute switched off. These
# operations may run outside the sandbox (vetted-op-read / vetted-op-tracker),
# and the repository is chosen by a policy file; its own configuration must
# not be able to start a program there.
_GIT_SAFE = (
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.sshCommand=ssh",
    # No automatic gc or maintenance: gc.recentObjectsHook and friends are commands.
    "-c", "gc.auto=0",
    "-c", "maintenance.auto=false",
    # Parents come from the commits themselves, not from a commit-graph file,
    # which git does not compare with them.
    "-c", "core.commitGraph=false",
    # The grafts file is switched off through a variable git warns about (`git_env`).
    "-c", "advice.graftFileDeprecated=false",
    # Only network transports: a local-path or file:// remote would run
    # receive-pack — and that repository's own hooks — on this machine.
    "-c", "protocol.allow=never",
    "-c", "protocol.https.allow=always",
    "-c", "protocol.ssh.allow=always",
    "-c", "submodule.recurse=false",
)  # fmt: skip

#: Push URL schemes publish accepts. Tests widen this; production cannot.
_PUSH_SCHEMES = ("https", "ssh")
_SCP_LIKE = re.compile(r"^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}:(?!/)")


def push_url_allowed(url: str) -> bool:
    """An https:// or ssh:// URL with a host, or scp-style ``user@host.tld:path``."""
    url = url.strip()
    if "://" in url:
        parts = urllib.parse.urlsplit(url)
        return parts.scheme.lower() in _PUSH_SCHEMES and bool(parts.hostname)
    return "ssh" in _PUSH_SCHEMES and bool(_SCP_LIKE.match(url))


# Repository-local configuration keys known not to run anything. Any other
# key set in the repository's own config (filter drivers, merge or diff
# drivers, aliases, include files, url rewrites, gpg.program, …) refuses the
# operation: a helper there could run a program outside the sandbox.
_SAFE_LOCAL_KEY = re.compile(
    r"^(?:"
    r"core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode"
    r"|autocrlf|safecrlf|eol|symlinks|sparsecheckout|untrackedcache|splitindex|commitgraph|longpaths"
    r"|quotepath|checkstat|trustctime)"
    r"|extensions\.(?:objectformat|worktreeconfig|refstorage)"
    # A remote name without ":": git applies the settings of a remote named exactly
    # like the URL a push goes to. A "/" is fine, people use such names (`team/tracker`).
    r"|remote\.[^\s:]+\.(?:url|pushurl|fetch|push|prune|tagopt|mirror|skipdefaultupdate|promisor)"
    r"|branch\.[^\s]+\.(?:remote|merge|pushremote|rebase|description)"
    r"|user\.(?:name|email|signingkey|useconfigonly)"
    r"|push\.(?:default|autosetupremote|followtags)|pull\.(?:rebase|ff)|fetch\.prune"
    r"|init\.defaultbranch|commit\.gpgsign|tag\.gpgsign|gpg\.format"
    r"|index\.(?:version|threads|skiphash)|feature\.(?:manyfiles|experimental)"
    # Written by git-lfs into a repository that does not use it, when one of its
    # commands (`git lfs status`, `fetch`, ...) or its hooks run there: its
    # version marker, and the authentication mode and lock-check setting the
    # pre-push hook records for an http(s) endpoint. Only git-lfs reads them,
    # and every filter driver, git-lfs included, is switched off here and no
    # hook runs.
    r"|lfs\.repositoryformatversion"
    r"|lfs\.https?://\S+/info/lfs\.(?:access|locksverify)"
    r")$",
    re.IGNORECASE,
)


#: A setting of a remote whose name holds a ":", as every URL `push_url_allowed` accepts does.
_URL_NAMED_REMOTE = re.compile(r"^remote\..*:.*\.[^.]+$", re.IGNORECASE | re.DOTALL)

#: The one remote of the repository `WorkingCopy._destination` makes.
_DESTINATION = "magpie-destination"

#: Settings that change which objects `git pack-objects` selects; git before 2.50 does not know this one.
_PACK_PINS = ("-c", "pack.usePathWalk=false")

#: The first git that reads the user's configuration from ``GIT_CONFIG_GLOBAL``.
_MIN_PUSH_GIT = (2, 32)


def _windows_profile_dir() -> Path:
    """The profile directory of the account this process runs as, from its
    access token (``GetUserProfileDirectoryW``), never from ``USERPROFILE``."""
    import ctypes.wintypes

    win_dll = getattr(ctypes, "WinDLL", None)  # absent off Windows
    if win_dll is None:
        raise OSError("not on Windows")
    advapi32 = win_dll("advapi32", use_last_error=True)
    kernel32 = win_dll("kernel32", use_last_error=True)
    userenv = win_dll("userenv", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    token_query = 0x0008
    token = ctypes.wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), token_query, ctypes.byref(token)):
        raise OSError("OpenProcessToken failed")
    try:
        size = ctypes.wintypes.DWORD(0)
        userenv.GetUserProfileDirectoryW(token, None, ctypes.byref(size))
        buffer = ctypes.create_unicode_buffer(size.value or 1)
        if not userenv.GetUserProfileDirectoryW(token, buffer, ctypes.byref(size)) or not buffer.value:
            raise OSError("GetUserProfileDirectoryW failed")
        return Path(buffer.value)
    finally:
        kernel32.CloseHandle(token)


def account_home() -> Path | None:
    """The account's home directory, never `$HOME` (or `USERPROFILE`), which
    whoever runs the command can set: from the password database, or on
    Windows from the process's access token. None when the account has no
    entry (a container uid without a passwd line) or the lookup fails."""
    if sys.platform == "win32":
        try:
            home = _windows_profile_dir()
        except OSError:
            return None
    else:
        assert pwd is not None
        try:
            home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        except KeyError:
            return None
    # An empty entry reads as ".", which would put the global configuration in the working tree.
    return home if home.is_absolute() else None


@contextlib.contextmanager
def _home_for_git() -> Generator[Path]:
    """The account's home, or, when it cannot be found, an empty directory
    made for this one call and removed after it: no global configuration."""
    home = account_home()
    if home is not None:
        yield home
        return
    with tempfile.TemporaryDirectory(prefix="magpie-git-home-") as tmp:
        yield Path(tmp)


#: Variables that name a home or configuration directory; `git_env` pins HOME instead.
_HOME_VARIABLES = frozenset({"HOME", "XDG_CONFIG_HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"})


def git_env(environ: dict[str, str] | None = None, home: Path | None = None) -> dict[str, str]:
    """The caller's environment, minus everything that would let it reconfigure git.

    Every ``GIT_*`` variable is dropped (``GIT_DIR``, ``GIT_COMMON_DIR``,
    ``GIT_WORK_TREE``, ``GIT_INDEX_FILE``, ``GIT_OBJECT_DIRECTORY``,
    ``GIT_ALTERNATE_OBJECT_DIRECTORIES``, ``GIT_CONFIG_*``, ...), and the global
    configuration is pinned to the account's own: ``HOME`` is ``home`` (by
    default `account_home`), never the caller's, and ``XDG_CONFIG_HOME`` is
    dropped, as are ``USERPROFILE``, ``HOMEDRIVE`` and ``HOMEPATH`` (which git
    on Windows falls back to), so a configuration written somewhere the agent
    can write is never read as the user's global one. What remains (``PATH``, ``LANG``,
    ``SSH_AUTH_SOCK``, ...) is what the user's own git and ssh setup needs.

    Replace refs and grafts are switched off: both live in the writable git
    directory and would let the outgoing-commit checks see a history other
    than the one a push sends (a graft file is also refused up front, with a
    clearer message). ``GIT_TERMINAL_PROMPT=0``: nothing here can answer a
    prompt. ``GIT_NO_LAZY_FETCH=1``: a partial clone fetches no missing object.
    """
    source = os.environ if environ is None else environ
    env = {
        k: v
        for k, v in source.items()
        if not k.upper().startswith("GIT_") and k.upper() not in _HOME_VARIABLES
    }
    if home is None:
        home = account_home()
    if home is None:
        raise VcsRefused("cannot find the account's home directory; run git through `run_git`")
    env["HOME"] = str(home)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["GIT_GRAFT_FILE"] = os.devnull
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


#: The only variables a caller may add on top of `git_env`.
_EXTRA_ENV_ALLOWED = frozenset({"GIT_ATTR_SOURCE", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"})


def _push_parent() -> Path:
    """The directory the repositories of `WorkingCopy._destination` are made in, created on first use.

    Not the temporary directory: git reads such a repository's own
    configuration while it runs here, outside the sandbox, so it lives where
    sandboxed commands cannot write (as vetted-ops' own temporary clones do).
    Every folder from ``apache-magpie`` down must be the account's own."""
    home = account_home()
    if home is None:
        raise VcsRefused("cannot find the account's home directory, where the push is prepared; push by hand")
    folder = home / ".local" / "share"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("apache-magpie", "local-tracker", "push"):
        folder = folder / name
        with contextlib.suppress(FileExistsError):
            folder.mkdir(mode=0o700)
        found = os.lstat(folder)
        if not stat.S_ISDIR(found.st_mode) or (os.name == "posix" and found.st_uid != os.getuid()):
            raise VcsRefused(f"{str(folder)!r} is not a directory of yours")
        if os.name == "posix" and found.st_mode & 0o022:
            raise VcsRefused(f"{str(folder)!r} is writable by other accounts; run chmod go-w on it")
    return folder


def _lock(fd: int, *, wait: bool = False) -> bool:
    """Lock ``fd``'s file until it is closed or the process ends; False when that is not possible."""
    if fcntl is None:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except OSError:  # locked by another process, or a file system without locks
        return False
    return True


def _remove_leftovers(parent: Path) -> None:
    """Remove the folders of runs that ended without doing so (a kill, a crash).

    A run holds the lock in its folder as long as it lives, so a folder whose
    lock can be taken has no run. Called with ``parent``'s own lock held, so no
    folder is seen between its creation and its locking."""
    for folder in parent.glob("magpie-push-*"):
        try:
            fd = os.open(folder / "lock", os.O_RDWR)
        except FileNotFoundError:
            shutil.rmtree(folder, ignore_errors=True)
            continue
        except OSError:
            continue
        try:
            if _lock(fd):
                shutil.rmtree(folder, ignore_errors=True)
        finally:
            os.close(fd)


@contextlib.contextmanager
def _push_folder() -> Generator[Path]:
    """A private folder in `_push_parent` for one push, removed afterwards; first removes leftovers."""
    flags = os.O_RDWR | os.O_CREAT
    fds: list[int] = []
    try:
        try:
            parent = _push_parent()
            guard = os.open(parent / ".lock", flags, 0o600)
            try:
                if _lock(guard, wait=True):
                    _remove_leftovers(parent)
                folder = Path(tempfile.mkdtemp(prefix="magpie-push-", dir=parent))
                fds.append(os.open(folder / "lock", flags, 0o600))
                _lock(fds[0])
            finally:
                os.close(guard)
        except OSError as exc:
            where = f" in {exc.filename!r}" if exc.filename else ""
            problem = f"cannot prepare the push{where}: {exc.strerror}"
            if exc.errno not in (errno.EPERM, errno.EACCES, errno.EROFS):
                raise VcsError(problem) from None
            raise VcsRefused(
                f"{problem}. A sandboxed command cannot write there: publish through the vetted operation "
                "(`vetted-op-tracker ... tracker-publish`), which runs outside the sandbox"
            ) from None
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    finally:
        for fd in fds:
            os.close(fd)


@contextlib.contextmanager
def _exit_on_termination() -> Generator[None]:
    """Turn SIGTERM and SIGHUP into a normal exit, so that `_push_folder` cleans up.

    Only where they would end the process at once: a handler the caller set and
    an ignored signal (``nohup``) stay. Handlers belong to the main thread;
    elsewhere nothing changes, and the next publish removes what is left."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    signals = [
        number
        for number in (getattr(signal, name, None) for name in ("SIGTERM", "SIGHUP"))
        if number is not None and signal.getsignal(number) == signal.SIG_DFL
    ]

    def leave(number: int, _frame: object) -> None:
        for each in signals:  # a second signal does not interrupt the cleaning up
            signal.signal(each, signal.SIG_IGN)
        raise SystemExit(128 + number)

    try:
        for number in signals:
            signal.signal(number, leave)
        yield
    finally:
        for number in signals:
            signal.signal(number, signal.SIG_DFL)


def _config_text(entries: Sequence[tuple[str, str | None]]) -> str:
    """``entries`` as a git configuration file, in order; a value of None is a key without one."""

    def quoted(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'

    lines = []
    for key, value in entries:
        # section[.subsection].variable: only the subsection may hold a dot.
        section, _, rest = key.partition(".")
        subsection, dot, name = rest.rpartition(".")
        lines.append(f"[{section} {quoted(subsection)}]" if dot else f"[{section}]")
        lines.append(f"\t{name}" if value is None else f"\t{name} = {quoted(value)}")
    return "".join(f"{line}\n" for line in lines)


def filter_pins(names: Sequence[str]) -> list[tuple[str, str]]:
    """Configuration that switches off each named filter driver: an empty
    ``clean``, ``smudge`` and ``process`` command, and not ``required``."""
    pins: list[tuple[str, str]] = []
    for name in names:
        pins += [(f"filter.{name}.{var}", "") for var in ("clean", "smudge", "process")]
        pins.append((f"filter.{name}.required", "false"))
    return pins


#: How long a stopped git may take to remove its lock files.
_END_SECONDS = 5.0


def _run_to_end(args: Sequence[str], stdin: Any, **options: Any) -> subprocess.CompletedProcess[Any]:
    """`subprocess.run` with the output captured, but a child that is running
    when an exception (a signal, Ctrl-C) arrives is asked to end before it is
    killed: git then removes its lock files, such as ``index.lock``."""
    with subprocess.Popen(
        list(args),
        stdin=None if stdin is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **options,
    ) as child:
        try:
            out, err = child.communicate(stdin)
        except BaseException:
            try:
                child.terminate()
                child.wait(_END_SECONDS)
            except subprocess.TimeoutExpired:
                pass  # it did not end in time, so it is killed below
            finally:
                child.kill()  # nothing when it has ended
                child.wait()
            raise
    return subprocess.CompletedProcess(child.args, child.returncode, out, err)


def run_git(
    args: Sequence[str],
    cwd: Path | None,
    *,
    text: bool = True,
    extra_env: dict[str, str] | None = None,
    config: Sequence[tuple[str, str]] = (),
    stdin: str | bytes | None = None,
) -> subprocess.CompletedProcess[Any]:
    """Run git with `git_env` (plus ``extra_env``), output captured, never raising on its exit code.

    ``config`` entries are passed through ``GIT_CONFIG_*``, which takes any
    key a configuration file can hold, a subsection with ``=`` or ``.`` in it included."""
    if extra_env and set(extra_env) - _EXTRA_ENV_ALLOWED:
        raise ValueError(f"run_git: extra_env may set only {sorted(_EXTRA_ENV_ALLOWED)}")
    with _home_for_git() as home:
        env = {**git_env(home=home), **(extra_env or {})}
        for n, (key, value) in enumerate(config):
            env[f"GIT_CONFIG_KEY_{n}"] = key
            env[f"GIT_CONFIG_VALUE_{n}"] = value
        if config:
            env["GIT_CONFIG_COUNT"] = str(len(config))
        return _run_to_end(args, stdin, cwd=cwd, text=text, env=env)


def _has_control_byte(data: bytes) -> bool:
    return any(b < 0x20 or b == 0x7F for b in data)


#: Files at the top of a git directory that git reads refs, configuration or
#: the location of another git directory from, and writes through a link.
_LINK_FREE_FILES = (
    "HEAD",
    "index",
    "ORIG_HEAD",
    "FETCH_HEAD",
    "MERGE_HEAD",
    "packed-refs",
    "config",
    "config.worktree",
    "commondir",
    "gitdir",
    "shallow",
)

#: Directories of a git directory that git writes into, or reads the checks'
#: files from, by name, following a symbolic link it finds there: loose objects
#: and packs, loose refs, reflogs, reftable files, and `info` (grafts, excludes).
_LINK_FREE_DIRS = ("objects", "refs", "logs", "reftable", "info")


#: Windows marks junctions and other redirecting entries with this attribute; they are not S_ISLNK.
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _redirects(path: Path) -> bool:
    """A symbolic link, or on Windows a junction or other reparse point."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def _refuse_links_in_git_dir(git_dir: Path) -> None:
    """Refuse a symbolic link at `_LINK_FREE_FILES` of ``git_dir``, or anywhere under its
    `_LINK_FREE_DIRS`, those directories included."""
    pending = [git_dir / name for name in (*_LINK_FREE_FILES, *_LINK_FREE_DIRS)]
    while pending:
        here = pending.pop()
        try:
            st = os.lstat(here)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & _REPARSE_POINT:
            raise VcsRefused(
                f"{str(here)!r} is a symbolic link or junction; git follows it when it reads or writes objects, refs, "
                "reflogs or configuration, which would put them outside this git directory. Replace it with what it "
                "points at and retry"
            )
        if stat.S_ISDIR(st.st_mode):
            with os.scandir(here) as entries:
                pending.extend(
                    Path(entry.path)
                    for entry in entries
                    if entry.is_symlink() or entry.is_dir(follow_symlinks=False)
                )


#: The empty tree, per object format: attributes are read from it (see `_run`).
_EMPTY_TREE = {
    "sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
    "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321",
}


def _svn_path(rel: str) -> str:
    """A working-copy path for an svn argument: the trailing "@" ends it, so an
    "@" inside a name is not read as a peg revision."""
    return f"{rel}@"


#: `svn status --xml` item values, as the one-letter codes of the text output.
_SVN_ITEM_CODE = {
    "added": "A",
    "conflicted": "C",
    "deleted": "D",
    "external": "X",
    "ignored": "I",
    "incomplete": "!",
    "merged": "G",
    "missing": "!",
    "modified": "M",
    "obstructed": "~",
    "replaced": "R",
    "unversioned": "?",
}


@dataclass
class _SvnEntry:
    path: str
    item: str
    props: str
    switched: bool
    file_external: bool


def _parse_svn_status_xml(out: str) -> list[_SvnEntry]:
    """The entries of `svn status --xml`: names come from attributes, so no
    character in a name (a line separator included) can split one in two."""
    # svn never writes a document type declaration; with none, the parser has
    # no entity to expand.
    if "<!" in out:
        raise VcsRefused("unexpected declaration in the output of svn status")
    try:
        doc = ET.fromstring(out)
    except ET.ParseError as exc:
        raise VcsRefused(f"cannot read the output of svn status: {exc}") from exc
    entries = []
    for entry in doc.iter("entry"):
        status = entry.find("wc-status")
        if status is None:
            continue
        entries.append(
            _SvnEntry(
                path=entry.get("path", ""),
                item=status.get("item", ""),
                props=status.get("props", ""),
                switched=status.get("switched") == "true",
                file_external=status.get("file-external") == "true",
            )
        )
    return entries


@dataclass
class WorkingCopy:
    kind: str  # "git", "svn", or "none"
    top: Path
    #: The repository root URL an SVN working copy must belong to before
    #: anything is moved or committed in it (``--svn-repos-root``).
    svn_repos_root: str = ""
    #: The URL a Git tracker's branch must push to before anything is pushed
    #: (``--git-push-url``).
    git_push_url: str = ""
    _empty_tree: str = field(default=_EMPTY_TREE["sha1"], repr=False)
    #: Filter drivers git's configuration defines here, from every scope.
    _filters: tuple[str, ...] = field(default=(), repr=False)
    #: Git's configuration here without the repository's own (see `_destination`).
    _user_config: tuple[tuple[str, str | None], ...] = field(default=(), repr=False)

    def _check_git_config(self) -> None:
        """Refuse a repository whose own config sets anything outside the
        known-safe keys (see `_SAFE_LOCAL_KEY`), and note every filter driver
        configured in any scope and the user's own settings. Reading config runs nothing."""
        proc = run_git(["git", "config", "--list", "--show-scope", "--null"], self.top)
        if proc.returncode != 0:
            raise VcsRefused(f"cannot read the repository's git config: {proc.stderr.strip()}")
        risky = []
        filters = set()
        user_config: list[tuple[str, str | None]] = []
        sha256 = False
        # With --show-scope --null git emits "scope\0key\nvalue\0" per entry.
        fields = proc.stdout.split("\0")
        for scope, entry in zip(fields[0::2], fields[1::2], strict=False):
            key, has_value, value = entry.partition("\n")
            if scope in ("local", "worktree"):
                if not _SAFE_LOCAL_KEY.match(key):
                    risky.append(key)
            elif not key.lower().startswith(("include.", "includeif.")):
                # What an include brings in is listed itself.
                user_config.append((key, value if has_value else None))
            # filter.<name>.<var>: the name may itself contain dots.
            if key[:7].lower() == "filter." and key.count(".") >= 2:
                filters.add(key[7 : key.rfind(".")])
            if key.lower() == "extensions.objectformat" and value.strip().lower() == "sha256":
                sha256 = True
        self._empty_tree = _EMPTY_TREE["sha256" if sha256 else "sha1"]
        self._filters = tuple(sorted(filters))
        self._user_config = tuple(user_config)
        url_named = sorted({key for key in risky if _URL_NAMED_REMOTE.match(key)})
        if url_named:
            raise VcsRefused(
                f"the repository's own git config sets {', '.join(url_named[:5])}: a remote named like a URL, "
                "whose settings git applies to every push to that URL. Give the remote a plain name "
                "(`git remote rename`), or remove that section from .git/config, and retry"
            )
        if risky:
            raise VcsRefused(
                "the repository's own git config sets "
                + ", ".join(sorted(set(risky))[:5])
                + ", which could run a program when git runs here outside the sandbox; "
                "remove it from .git/config, or run the git step by hand"
            )

    def _rev_parse_path(self, option: str) -> Path:
        """One directory from ``git rev-parse <option>``, absolute.

        Asked one at a time and read as bytes, with only git's single
        trailing newline removed, so a directory name that itself holds a
        newline or carriage return cannot be split or shortened into another
        path; a name holding any control byte is refused instead. A relative
        answer (``--git-common-dir`` gives one) is resolved against the working
        directory git ran in. ``--path-format`` is not used: git before 2.31
        does not know it.
        """
        proc = run_git(["git", *_GIT_SAFE, "rev-parse", option], self.top, text=False)
        raw = proc.stdout.removesuffix(b"\n")
        if proc.returncode != 0 or not raw:
            stderr = proc.stderr.decode("utf-8", "replace").strip()
            raise VcsRefused(f"cannot locate the repository's git directory: {stderr}")
        if _has_control_byte(raw):
            raise VcsRefused(
                f"the repository's git directory {raw!r} holds a control character; "
                "move the repository to a plain path and retry"
            )
        path = Path(os.fsdecode(raw))
        return path if path.is_absolute() else self.top / path

    def _check_git_dirs(self) -> None:
        """Refuse a repository that borrows objects or rewrites its history.

        ``objects/info/alternates`` makes git read objects from another object
        store, outside this working copy, and a push could send them;
        ``info/grafts`` rewrites the parents git reports, so the outgoing-commit
        checks could pass on a history other than the one a push sends. A
        symbolic link anywhere under ``objects``, ``refs``, ``logs``,
        ``reftable`` or ``info`` would put the object store, refs or the files
        checked here somewhere else (see `_refuse_links_in_git_dir`).
        Both the common git directory and a linked worktree's own are checked,
        and they must be this folder's (see `_check_git_dir_is_own`).
        """
        own = self._rev_parse_path("--absolute-git-dir")
        common = self._rev_parse_path("--git-common-dir")
        for linked in (self.top / ".git", own, common):
            if _redirects(linked):
                raise VcsRefused(
                    f"{str(linked)!r} is a symbolic link or junction; git would use the repository it points at. "
                    "Replace it with the directory it points at and retry"
                )
        self._check_git_dir_is_own(own, common)
        for git_dir in dict.fromkeys((common, own)):
            _refuse_links_in_git_dir(git_dir)
            alternates = git_dir / "objects" / "info" / "alternates"
            if os.path.lexists(alternates):
                raise VcsRefused(
                    f"{str(alternates)!r} exists; git would read objects from another object store, "
                    "outside this working copy, and a push could send them. Copy them in with "
                    "`git repack -a -d`, remove the file, and retry"
                )
            grafts = git_dir / "info" / "grafts"
            if os.path.lexists(grafts):
                raise VcsRefused(
                    f"{str(grafts)!r} exists; grafts rewrite the history git reports, so the checks here "
                    "could pass on a history other than the one a push sends. Remove the graft file "
                    "and retry"
                )

    def _check_git_dir_is_own(self, own: Path, common: Path) -> None:
        """Refuse a git directory that belongs to another working copy.

        A ``.git`` directory must be its own common directory. A ``.git`` file
        must name a linked worktree of the common directory whose ``gitdir``
        file names this ``.git`` back, which is what `git worktree add` writes.
        """
        dot_git = self.top.resolve() / ".git"
        if dot_git.is_dir():
            if own.resolve() == dot_git and common.resolve() == dot_git:
                return
            raise VcsRefused(
                f"{str(dot_git)!r} uses the git directory {str(common)!r} of another working copy; "
                "keep the tracker in an ordinary clone, or in a worktree made with `git worktree add`"
            )
        if own.resolve().parent == common.resolve() / "worktrees":
            try:
                back = (own / "gitdir").read_text(encoding="utf-8", errors="surrogateescape").strip()
            except OSError:
                back = ""
            registered = own.resolve() / back
            if back and registered.name == ".git" and registered.parent.resolve() == dot_git.parent:
                return
        raise VcsRefused(
            f"{str(dot_git)!r} names the git directory {str(own)!r}, which does not list this folder as its "
            "worktree. Keep the tracker in an ordinary clone, or in a worktree made with `git worktree add` "
            "(after moving one, run `git worktree repair`)"
        )

    def _check_no_filter(self, paths: Sequence[str]) -> None:
        """Refuse when a ``filter`` attribute applies to any of ``paths``.

        Every filter driver is switched off here, so a file with a filter (Git
        LFS, git-crypt, transcrypt, ...) would be committed as it is in the
        working tree, not as the filter would store it. The attributes are read
        where git reads them when it adds a file: the working tree's
        ``.gitattributes``, ``info/attributes`` and the global attributes file,
        so this one call goes without the empty-tree pin. ``check-attr`` runs no
        driver."""
        if not paths:
            return
        out = self._run(
            "git",
            "check-attr",
            "-z",
            "--stdin",
            "filter",
            stdin="".join(f"{path}\0" for path in paths),
            worktree_attributes=True,
        )
        fields = out.split("\0")
        for path, _attr, value in zip(fields[0::3], fields[1::3], fields[2::3], strict=False):
            if value in ("unspecified", "unset"):
                continue
            if value == "lfs":
                raise VcsRefused(
                    f"{path!r} is stored with Git LFS (filter=lfs); the tracker's files cannot use Git LFS. "
                    "Remove the attribute from the tracker's files; the rest of the repository may keep it"
                )
            raise VcsRefused(
                f"{path!r} has the attribute filter={value}; filter drivers are switched off here, so it "
                "would be committed without that filter. Remove the attribute from the tracker's files, "
                "or keep the tracker where no filter applies"
            )

    def _files_under(self, rel: str) -> list[str]:
        """Tracked and untracked (not ignored) files under ``rel``, from the top.

        A repository nested there (a submodule, or a clone git would add as
        one) is refused: git reads that repository's own configuration when it
        adds the folder, and `_check_git_config` does not cover it."""
        staged = self._run("git", "ls-files", "-z", "--stage", "--", rel)
        nested = [entry.partition("\t")[2] for entry in staged.split("\0") if entry.startswith("160000 ")]
        out = self._run("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", rel)
        names = [name for name in out.split("\0") if name]
        # git lists an untracked repository as its folder, with a trailing slash.
        nested += [name for name in names if name.endswith("/")]
        if nested:
            raise VcsRefused(
                f"{nested[0]!r} is a Git repository of its own inside the tracker folder, which must hold plain "
                "files. Move it out (for a submodule, `git rm --cached` it as well) and retry"
            )
        return names

    def _run(
        self, *args: str, check: bool = True, stdin: str | None = None, worktree_attributes: bool = False
    ) -> str:
        git = bool(args) and args[0] == "git"
        if git:
            # Checked before *every* git command, not once: the window between
            # the check and the command is as small as it can be made.
            self._check_git_config()
            self._check_git_dirs()
            args = ("git", *_GIT_SAFE, *args[1:])
            # And within that window, attributes come from the empty tree, not
            # the working tree the agent can write: no `.gitattributes` there can
            # switch on a filter, diff or merge driver whatever the config says
            # by then. Git older than 2.42 ignores the variable. No other GIT_*
            # variable of the caller's reaches git (see `git_env`). Every filter
            # driver configured anywhere is switched off as well, which also
            # covers `.git/info/attributes`, the global attributes file and older git.
        try:
            if git:
                proc = run_git(
                    args,
                    self.top,
                    extra_env=None if worktree_attributes else {"GIT_ATTR_SOURCE": self._empty_tree},
                    config=filter_pins(self._filters),
                    stdin=stdin,
                )
            else:
                proc = subprocess.run(args, cwd=self.top, capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise VcsError(f"{args[0]} not found on PATH") from exc
        if check and proc.returncode != 0:
            raise VcsError(f"{' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.stdout

    def check_svn_root(self, *targets: Path) -> None:
        """Refuse an SVN working copy whose repository root is not the expected one.

        A move or commit changes the repository the working copy belongs to, so
        that repository must be the one named in the configuration; with no root
        configured there is nothing to compare against and the step is refused.
        Each of ``targets`` (the paths the step adds, moves or commits under) is
        checked as well: it must belong to the same repository root, and nothing
        under it may be switched (``svn switch``) or come from an externals
        definition, since a commit there would go to another location. Any svn
        error refuses the step. Other working copies pass.
        """
        if self.kind != "svn":
            return
        # The targets file names paths from the working-copy root, one per line.
        if any(unicodedata.category(c) == "Cc" for c in str(self.top.resolve())):
            raise VcsRefused(
                f"the working copy at {str(self.top)!r} has a line break or control character in its path; "
                "move it to a path without one before moving or committing"
            )
        expected = self.svn_repos_root.strip().rstrip("/")
        if not expected:
            raise VcsRefused(
                "an SVN tracker needs its expected repository root: set `svn_repos_root` in the "
                "vetted-ops policy's [tracker] table (or pass --svn-repos-root) before moving or committing"
            )
        for rel in (".", *(self.rel(self._versioned_ancestor(t)) for t in targets)):
            try:
                actual = (
                    self._run("svn", "info", "--show-item", "repos-root-url", _svn_path(rel))
                    .strip()
                    .rstrip("/")
                )
            except VcsError as exc:
                raise VcsRefused(f"cannot read the repository root of {rel}: {exc}") from exc
            if actual != expected:
                where = self.top if rel == "." else self.top / rel
                raise VcsRefused(
                    f"the working copy at {where} belongs to {actual or 'an unknown repository'!r}, "
                    f"not the configured repository root {expected!r}; refusing"
                )
        self._check_svn_locations(targets)
        for target in targets:
            # The same versioned folder the checks above read: a folder not yet
            # under version control shows no switched or external items itself.
            self._check_svn_tree(self.rel(self._versioned_ancestor(target)))

    def _check_svn_locations(self, targets: tuple[Path, ...]) -> None:
        """Refuse a target whose repository location is not the top's location
        plus its path below the top: then a folder between the two is switched
        (`svn status` marks a switch only on the switched folder itself)."""
        if not targets:
            return
        top_url = self._svn_relative_url(".")
        for target in targets:
            rel = self.rel(self._versioned_ancestor(target))
            if rel == ".":
                continue
            actual = self._svn_relative_url(rel)
            expected = f"{top_url}/{rel}"
            if actual != expected:
                raise VcsRefused(
                    f"{self.top / rel} is at {actual!r} in the repository, not at {expected!r}: "
                    "a folder on the way there is switched (`svn switch`). Switch it back before "
                    "moving or committing"
                )

    def _svn_relative_url(self, rel: str) -> str:
        try:
            out = self._run("svn", "info", "--show-item", "relative-url", _svn_path(rel))
        except VcsError as exc:
            raise VcsRefused(f"cannot read the repository location of {rel}: {exc}") from exc
        # svn prints the URL percent-encoded; compare decoded paths.
        return urllib.parse.unquote(out.strip()).rstrip("/")

    def _versioned_ancestor(self, path: Path) -> Path:
        """``path``, or its nearest ancestor under version control (a tracker
        folder not yet added has no repository root of its own)."""
        top = self.top.resolve()
        path = path.resolve()
        while path != top and top in path.parents and not self._tracked(path):
            path = path.parent
        return path

    def _check_svn_tree(self, rel: str) -> None:
        """Refuse when anything under ``rel`` is switched or an external.

        `svn status` lists such items even when unmodified; in its XML form
        they carry ``switched="true"``, ``file-external="true"`` or
        ``item="external"``.
        """
        try:
            out = self._run("svn", "status", "--xml", "--depth", "infinity", _svn_path(rel))
        except VcsError as exc:
            raise VcsRefused(f"cannot read the status of {rel}: {exc}") from exc
        for entry in _parse_svn_status_xml(out):
            if entry.switched:
                raise VcsRefused(
                    f"{entry.path!r} is switched to another repository location; a commit there would not go "
                    "to the tracker's location. Switch it back (`svn switch`) before moving or committing"
                )
            if entry.item == "external" or entry.file_external:
                raise VcsRefused(
                    f"{entry.path!r} comes from an externals definition (svn:externals); remove it from the "
                    "tracker folder before moving or committing"
                )

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.top.resolve()).as_posix()

    # ------------------------------------------------------------ status

    def status(self, root: Path) -> list[dict[str, str]]:
        if self.kind == "git":
            out = self._run(
                "git",
                "status",
                "--porcelain=v1",
                "--untracked-files=all",
                "--ignore-submodules=all",
                "--",
                self.rel(root),
            )
            return [{"status": ln[:2].strip() or "?", "path": ln[3:]} for ln in out.splitlines() if ln]
        if self.kind == "svn":
            out = self._run("svn", "status", "--xml", _svn_path(self.rel(root)))
            # Items with a change in the first status column; changelists only group them.
            return [
                {"status": _SVN_ITEM_CODE[e.item], "path": e.path}
                for e in _parse_svn_status_xml(out)
                if e.item in _SVN_ITEM_CODE
            ]
        return []

    def push_destination(self) -> str | None:
        """The remote-tracking ref of the branch `git push` sends this branch to (`@{push}`), or None.

        A local ref: what this repository last recorded of the remote, not
        what the remote holds now (see `_destination_tip`).
        """
        if self.kind != "git":
            return None
        try:
            ref = self._run("git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{push}").strip()
            if not ref:
                return None
            self._run("git", "rev-parse", "--verify", "--quiet", ref)
        except VcsRefused:
            raise
        except VcsError:
            return None
        return ref

    def outgoing(self) -> list[str] | None:
        """Commits not in the local `push_destination` ref; None when there is none.

        Offline, so an estimate: what a push really sends is measured against
        the remote's own answer in `_check_before_push` and `_push`. The one ref counts,
        not "every remote": a commit already on `origin/feature` but not on
        `origin/main` would still be sent when the branch pushes to `main`.
        """
        if self.kind != "git":
            return []
        dest = self.push_destination()
        if dest is None:
            return None
        out = self._run("git", "rev-list", "HEAD", "--not", dest)
        return [ln for ln in out.split() if ln]

    def push_target(self) -> tuple[str, str] | None:
        """``(remote, remote ref)`` this branch pushes to, or None when unknown.

        The remote is git's own push resolution (``%(push:remotename)``), so a
        remote whose name contains ``/`` is not split in the wrong place. The
        ref is ``%(push:remoteref)`` when git fills it in; otherwise it is what
        ``push.default`` would push to: the upstream branch for ``simple`` /
        ``upstream`` (git's default), the same name for ``current`` /
        ``matching``.
        """
        if self.kind != "git":
            return None
        branch = self._run("git", "symbolic-ref", "-q", "HEAD", check=False).strip()
        if not branch.startswith("refs/heads/"):
            return None
        out = self._run(
            "git", "for-each-ref", "--format=%(push:remotename)%00%(push:remoteref)", branch, check=False
        ).strip()
        remote, _, ref = out.partition("\0")
        if remote and not ref:
            short = branch.removeprefix("refs/heads/")
            mode = self._run("git", "config", "--get", "push.default", check=False).strip().lower()
            if mode in ("", "simple", "upstream", "tracking"):
                ref = self._run("git", "config", "--get", f"branch.{short}.merge", check=False).strip()
            elif mode in ("current", "matching"):
                ref = branch
        return (remote, ref) if remote and ref.startswith("refs/heads/") else None

    @contextlib.contextmanager
    def _destination(self) -> Generator[Callable[..., subprocess.CompletedProcess[Any]]]:
        """Run git commands that reach the configured URL, as the remote `_DESTINATION`.

        They run in an empty bare repository made for the purpose, whose only
        remote is ``git_push_url``, in a folder sandboxed commands cannot write
        (`_push_parent`). Nothing in this repository's git directory is read
        there: no configuration, no ``remotes/`` or ``branches/`` file and no
        object, so a change to it has no effect on what runs there. The user's
        own configuration, as it applies in this folder (``includeIf`` sections
        included), is written to a file there and read as the global one, so
        the credentials are the ones git uses here. Git is first asked where
        that remote leads: any answer but exactly the URL (the user's own
        ``url.*.insteadOf`` can rewrite it) is refused.
        """
        url = self.git_push_url.strip()
        self._check_git_config()
        self._check_git_dirs()
        with _push_folder() as tmp, contextlib.ExitStack() as cleaning:
            repository, user_config = tmp / "push.git", tmp / "user.gitconfig"
            # It can hold credentials: readable by the account only, and the first thing to go.
            cleaning.callback(user_config.unlink, missing_ok=True)
            fd = os.open(user_config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as file:
                file.write(_config_text(self._user_config).encode("utf-8", "surrogateescape"))

            def git(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[Any]:
                return run_git(
                    ["git", *_GIT_SAFE, f"--git-dir={repository}", *args],
                    tmp,
                    text=stdin is None,
                    extra_env={"GIT_CONFIG_GLOBAL": str(user_config), "GIT_CONFIG_NOSYSTEM": "1"},
                    stdin=stdin,
                )

            object_format = next(name for name, tree in _EMPTY_TREE.items() if tree == self._empty_tree)
            for args in (
                # No template: one could bring its own config.
                ("init", "-q", "--bare", "--template=", f"--object-format={object_format}"),
                ("config", f"remote.{_DESTINATION}.url", url),
            ):
                made = git(*args)
                if made.returncode != 0:
                    raise VcsError(f"cannot prepare the push: {made.stderr.strip()}")
            for asked in (
                git("remote", "get-url", "--push", "--all", _DESTINATION),
                git("ls-remote", "--get-url", _DESTINATION),
            ):
                if asked.returncode != 0 or asked.stdout.splitlines() != [url]:
                    raise VcsRefused(
                        f"git would not go to the configured git_push_url {url!r} but to "
                        f"{asked.stdout.strip() or asked.stderr.strip()!r}; refusing. Your own git "
                        "configuration rewrites that URL (`url.<base>.insteadOf` or `pushInsteadOf`)"
                    )
            yield git

    def _destination_tip(self, target: tuple[str, str]) -> str:
        """The object ``target``'s branch has now, asked of the configured URL itself.

        ``refs/remotes/...`` is only this repository's record of it, and
        anything that writes to the git directory can move it."""
        remote, ref = target
        url = self.git_push_url.strip()
        with self._destination() as git:
            asked = git("ls-remote", _DESTINATION, ref)
        if asked.returncode != 0:
            raise VcsError(
                f"cannot read {ref} at {url}, so nothing was committed or pushed: {asked.stderr.strip()}. "
                "Check the connection and your credentials for it, then publish again"
            )
        # ls-remote matches the end of a ref name, so another ref can be listed too.
        rows = [line.split("\t", 1) for line in asked.stdout.splitlines()]
        tips = [row[0] for row in rows if row[1:] == [ref]]
        if len(tips) != 1:
            branch = ref.removeprefix("refs/heads/")
            raise VcsRefused(
                f"{url} has no branch {branch!r} (it is empty, or the branch is new or was deleted), so what a "
                f"push would publish cannot be checked. Push it once by hand (`git push -u {remote} "
                f"HEAD:{ref}`), then publish again"
            )
        return tips[0]

    def _pack(self, wanted: Sequence[str], *options: str) -> bytes:
        """A pack of the objects ``wanted`` (`git pack-objects --revs` lines) selects here.

        Which published objects it leaves out must not depend on the
        repository or the user's settings: a bitmap leaves out everything
        published, however old, and `_copy_outgoing` counts on those that the
        commits built on do not hold. ``--sparse`` leaves out the fewest. It
        only goes to a process next door: no time is spent on making it small."""
        self._check_git_config()
        self._check_git_dirs()
        packed = run_git(
            [
                "git",
                *_GIT_SAFE,
                *_PACK_PINS,
                "pack-objects",
                "-q",
                "--revs",
                "--stdout",
                "--no-use-bitmap-index",
                "--sparse",
                "--window=0",
                *options,
            ],
            self.top,
            text=False,
            stdin="".join(f"{line}\n" for line in wanted).encode(),
        )
        if packed.returncode != 0:
            raise VcsError(
                f"cannot read the commits to push: {packed.stderr.decode('utf-8', 'replace').strip()}"
            )
        return packed.stdout

    def _copy_outgoing(
        self, git: Callable[..., subprocess.CompletedProcess[Any]], commit: str, tip: str
    ) -> None:
        """Copy into `_destination`'s repository what pushing ``commit`` over ``tip`` needs.

        That is every commit object of both histories, the outgoing commits' own
        files, and the folder listings of the published commits they build on:
        enough for every check, without the contents of files already published,
        so the cost follows what is pushed and the number of commits, not the
        size of the repository. ``git index-pack`` computes each object's name
        from its content, so an object stored here under another's name is
        missing there, and the last check below, or a later one, fails.
        It runs without ``--strict``: that also refuses old histories with
        harmless format defects, and adds nothing to the names.
        """

        def copy(wanted: Sequence[str], *options: str) -> None:
            stored = git("index-pack", "--stdin", stdin=self._pack(wanted, *options))
            if stored.returncode != 0:
                raise VcsError(
                    f"cannot copy the commits to push: {stored.stderr.decode('utf-8', 'replace').strip()}"
                )

        def complete(*args: str) -> str:
            found = git("rev-list", *args)
            if found.returncode != 0:
                raise VcsRefused(
                    f"the history of {commit[:12]} is incomplete, or an object's content does not match its "
                    f"name: {found.stderr.strip()}. Nothing was pushed. Run `git fsck`, and publish again"
                )
            return found.stdout

        copy([commit, tip], "--filter=tree:0")
        lines = complete("--boundary", commit, f"^{tip}").split()
        published = [line[1:] for line in lines if line.startswith("-")]
        copy([commit, f"^{tip}"])
        if published:
            copy([f"{sha}^{{tree}}" for sha in published], "--filter=blob:none")
        complete("--objects", "--quiet", commit, f"^{tip}")

    def _push(self, target: tuple[str, str], commit: str, tip: str, rel_root: str) -> bool:
        """Push ``commit`` to exactly the checked ref; False when it is there already.

        The checks that count are made here, on a copy whose objects have
        proven names and which nothing else writes (see `_copy_outgoing`), and
        the push is made from that copy: what was checked is what is sent.
        The explicit refspec keeps ``push.default=matching``, a remote's
        ``push`` refspecs and ``push.followTags`` from adding other branches or
        tags.

        ``--force-with-lease=<ref>:<tip>`` refuses the push when the ref is no
        longer at ``tip``, but also turns off git's own refusal of a push that
        is no fast-forward; git has no option for both. `_check_commits` makes
        up for it: it asks git the same question, whether ``tip`` is in the
        history of ``commit``, of the same objects this push reads.
        """
        if commit == tip:
            return False
        remote, ref = target

        with self._destination() as git:

            def run(*args: str) -> str:
                done = git(*args)
                if done.returncode != 0:
                    raise VcsError(f"cannot check the commits to push: {done.stderr.strip()}")
                return done.stdout

            self._copy_outgoing(git, commit, tip)
            self._check_commits(run, target, commit, tip, rel_root)
            pushed = git(
                *_PACK_PINS,
                # Leave out every file the published commits hold: they are not all copied.
                "-c",
                "pack.useSparse=false",
                "push",
                "--no-verify",
                "--no-follow-tags",
                "--no-recurse-submodules",
                # A thin pack would look for the published files, which are not copied.
                "--no-thin",
                f"--force-with-lease={ref}:{tip}",
                _DESTINATION,
                f"{commit}:{ref}",
            )
        if pushed.returncode != 0:
            advice = ""
            if re.search(r"^ ! \[rejected\].*\(stale info\)$", pushed.stderr, re.MULTILINE):
                advice = f"\nThe branch moved there meanwhile: run `git fetch {remote}`, then merge or rebase"
            raise VcsError(f"the push to {self.git_push_url.strip()} failed: {pushed.stderr.strip()}{advice}")
        # Git records a push made elsewhere in no remote-tracking ref here. The
        # push is done: a problem with that record is not a failed publish.
        with contextlib.suppress(VcsError, OSError):
            tracking = self._run("git", "rev-parse", "--symbolic-full-name", "@{push}").strip()
            if tracking.startswith("refs/remotes/"):
                self._run("git", "update-ref", tracking, commit)
        return True

    def _head(self) -> str:
        return self._run("git", "rev-parse", "--verify", "HEAD^{commit}").strip()

    @contextlib.contextmanager
    def _commit_is_kept(self, before: str = "") -> Generator[None]:
        """Whatever stops the block also says that a commit is made, when HEAD is no longer at ``before``."""
        try:
            yield
        except BaseException as exc:
            try:
                head = self._head()
            except VcsError, OSError:
                head = ""
            if head == before:
                raise
            made = f"The commit {head[:12]} is" if head else "If the commit was made, it is"
            go_on = f"{made} on the local branch; when the cause is solved, run the same command again to publish it"
            if not isinstance(exc, Exception):  # interrupted or terminated
                print(f"stopped. {go_on}", file=sys.stderr)
                raise
            kind = VcsRefused if isinstance(exc, VcsRefused) else VcsError
            raise kind(f"{exc}\n{go_on}") from exc

    def _check_push_urls(self, remote: str) -> None:
        """Refuse a remote that pushes anywhere but the configured ``git_push_url``.

        Every push URL of the remote is compared: a push sends to all of them."""
        expected = self.git_push_url.strip().rstrip("/")
        for url in self._run("git", "remote", "get-url", "--push", "--all", remote).splitlines():
            if not push_url_allowed(url):
                raise VcsRefused(
                    f"refusing to push to {url!r}: publish pushes only to an https:// or ssh:// remote "
                    "(a local path or file:// remote would run that repository's hooks on this machine)"
                )
            if not expected:
                raise VcsRefused(
                    "a Git tracker needs the URL it is pushed to: set `git_push_url` in the vetted-ops policy's "
                    f"[tracker] table (or pass --git-push-url) before pushing. The remote {remote!r} now pushes to "
                    f"{url!r}; use that value only if it is the tracker's repository"
                )
            if url.strip().rstrip("/") != expected:
                raise VcsRefused(
                    f"the remote {remote!r} pushes to {url!r}, not to the configured git_push_url "
                    f"{expected!r}; refusing"
                )

    def _check_before_push(self, rel_root: str) -> tuple[tuple[str, str], str]:
        """Refuse, before anything is staged, a publish whose push would be
        refused. Returns the ``(remote, ref)`` to push to and the commit there.

        The remote is asked once: the push is refused when it moved since. The
        commits are checked here for an early answer only, on objects other
        processes can write; `_push` checks them again on its own copy.
        """
        found = run_git(["git", "--version"], None).stdout.strip()
        version = re.search(r"\b(\d+)\.(\d+)", found)
        if version is None or tuple(map(int, version.groups())) < _MIN_PUSH_GIT:
            raise VcsRefused(
                f"publish --push needs git {'.'.join(map(str, _MIN_PUSH_GIT))} or later (found {found or 'none'}); "
                "nothing was committed or pushed"
            )
        target = self.push_target()
        # `@{push}` too: git itself refuses to push when it cannot resolve it.
        if self.push_destination() is None or target is None:
            raise VcsRefused(
                "cannot tell where `git push` would send this branch (no upstream or push destination); "
                "set one (for example `git push -u origin <branch>` once, by hand) before publishing"
            )
        remote, ref = target
        self._check_push_urls(remote)
        if self._run("git", "rev-parse", "--is-shallow-repository").strip() == "true":
            raise VcsRefused(
                "this is a shallow clone, so what a push would publish cannot be checked. Run "
                f"`git fetch --unshallow {remote}`, then publish again"
            )
        tip = self._destination_tip(target)
        kind = self._run("git", "cat-file", "-t", tip, check=False).strip()
        branch = f"{ref.removeprefix('refs/heads/')!r} at {self.git_push_url.strip()}"
        if not kind:
            raise VcsRefused(
                f"{branch} is at {tip[:12]}, which is not in this repository: someone else pushed. "
                f"Run `git fetch {remote}`, merge or rebase, then publish again"
            )
        if kind != "commit":
            raise VcsRefused(
                f"{branch} holds the {kind} object {tip[:12]}, not a commit; set the branch to a commit there first"
            )
        head = self._run("git", "rev-parse", "--verify", "HEAD^{commit}").strip()
        self._check_commits(lambda *args: self._run("git", *args), target, head, tip, rel_root)
        return target, tip

    def _check_commits(
        self, run: Callable[..., str], target: tuple[str, str], commit: str, tip: str, rel_root: str
    ) -> None:
        """Refuse when pushing ``commit`` over ``tip`` would drop a published
        commit, or publish anything outside the tracker folder: on a shared
        branch that is someone else's work. ``run`` runs git where the commits
        are to be read."""
        if run("rev-list", "-n", "1", tip, "--not", commit).strip():
            remote, ref = target
            raise VcsRefused(
                f"{ref.removeprefix('refs/heads/')!r} at {self.git_push_url.strip()} is at {tip[:12]}, which this "
                f"branch does not contain; a push would drop it. Run `git fetch {remote}`, merge or rebase, then "
                "publish again"
            )
        prefix = "" if rel_root in ("", ".") else rel_root.rstrip("/") + "/"
        for sha in run("rev-list", commit, "--not", tip).split():
            # A plain commit is compared with its parent. A merge is compared
            # with --cc: only paths that differ from *every* parent, i.e. changes
            # made in the merge itself. What a merge brings in from a parent is
            # judged where it was made — that parent's commits are either
            # already at the destination or outgoing and checked here too.
            # -z: paths unquoted.
            parents = run("rev-list", "--parents", "-n", "1", sha).split()[1:]
            mode = ["--cc"] if len(parents) > 1 else ["--root"]
            out = run("diff-tree", *mode, "-r", "--no-commit-id", "--name-only", "-z", sha)
            paths = [p for p in out.split("\0") if p]
            stray = [p for p in paths if prefix and not p.startswith(prefix)]
            if stray:
                raise VcsRefused(
                    f"the branch has unpushed commit {sha[:12]} touching files outside {rel_root}/ "
                    f"({', '.join(stray[:3])}); pushing would publish them too. Push or move that work "
                    "first, or keep the tracker on its own branch."
                )
        # Per-commit checks cannot see a merge that keeps an *old* version of a
        # file the destination has since changed (-s ours): that is a revert the
        # push would publish. Compare the trees too.
        tree = run("diff-tree", "-r", "--no-renames", "--name-only", "-z", tip, commit)
        stray = [p for p in tree.split("\0") if p and prefix and not p.startswith(prefix)]
        if stray:
            raise VcsRefused(
                f"pushing would change files outside {rel_root}/ at the destination "
                f"({', '.join(stray[:3])}); refusing"
            )

    def unpushed(self) -> int | None:
        """How many commits `outgoing` lists, as far as this repository knows; None when unknown.

        A publish whose commit succeeded but whose push failed leaves the tracker
        clean yet unpublished; this is how `pending` and `publish` still see it.
        """
        if self.kind != "git":
            return 0
        commits = self.outgoing()
        return None if commits is None else len(commits)

    def remotes(self) -> list[str]:
        if self.kind == "git":
            out = self._run("git", "remote", "-v", check=False)
            return sorted({ln.split()[1] for ln in out.splitlines() if len(ln.split()) >= 2})
        if self.kind == "svn":
            out = self._run("svn", "info", "--show-item", "url", check=False)
            return [out.strip()] if out.strip() else []
        return []

    # ------------------------------------------------------------ move

    def _tracked(self, path: Path) -> bool:
        if self.kind == "git":
            return bool(self._run("git", "ls-files", "--", self.rel(path), check=False).strip())
        if self.kind == "svn":
            out = self._run("svn", "status", "--depth", "empty", _svn_path(self.rel(path)), check=False)
            return not out.startswith("?")
        return False

    def check_move(self, src: Path, dst: Path) -> None:
        """Refuse a move `move` would refuse, before anything is written."""
        if self.kind == "svn" and self._tracked(src):
            # Both ends and everything between: the common directory.
            self.check_svn_root(Path(os.path.commonpath([src.resolve(), dst.resolve()])))

    def move(self, src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if self.kind == "git" and self._tracked(src):
            rel_src, rel_dst = self.rel(src), self.rel(dst)
            moved = self._files_under(rel_src)
            self._check_no_filter([*moved, *(rel_dst + name[len(rel_src) :] for name in moved)])
            self._run("git", "mv", rel_src, rel_dst)
        elif self.kind == "svn" and self._tracked(src):
            self.check_move(src, dst)
            self._run(
                "svn",
                "add",
                "--parents",
                "--force",
                "--depth",
                "empty",
                _svn_path(self.rel(dst.parent)),
                check=False,
            )
            # svn reads no peg revision in a destination: it is passed as it is.
            self._run("svn", "mv", _svn_path(self.rel(src)), self.rel(dst))
        else:
            shutil.move(str(src), str(dst))

    # ------------------------------------------------------------ publish

    def _svn_commit_targets(self, rel_root: str) -> list[str]:
        """Every path under ``rel_root`` a commit of the whole folder would send.

        A path counts when `svn status` shows it added, deleted, modified,
        replaced or conflicted, or its properties modified or conflicted.
        Below a deleted directory only the directory itself is listed: its
        commit removes everything under it. A path outside ``rel_root``, or
        one the targets file cannot hold on one line, refuses the publish.
        """
        paths: list[str] = []
        deleted: list[str] = []
        out = self._run("svn", "status", "--xml", _svn_path(rel_root))
        for entry in _parse_svn_status_xml(out):
            if entry.item not in (
                "added",
                "deleted",
                "modified",
                "replaced",
                "conflicted",
            ) and entry.props not in (
                "modified",
                "conflicted",
            ):
                continue
            path = entry.path
            # svn splits a targets file at line ends; a control character has no place there either.
            if any(unicodedata.category(c) == "Cc" for c in path):
                raise VcsRefused(
                    f"refusing to commit {path!r}: its name holds a line break or control character"
                )
            norm = posixpath.normpath(path)
            inside = rel_root in ("", ".") and not norm.startswith(("../", "/")) and norm != ".."
            if not inside and norm != rel_root and not norm.startswith(rel_root.rstrip("/") + "/"):
                raise VcsRefused(
                    f"refusing to commit {path!r}: it is not inside the tracker folder {rel_root!r}"
                )
            if any(path.startswith(d + "/") for d in deleted):
                continue
            if entry.item == "deleted":
                deleted.append(path)
            paths.append(path)
        return sorted(p for p in paths if not any(p.startswith(d + "/") for d in deleted))

    def publish(self, root: Path, message: str, trailers: list[str], push: bool) -> dict[str, object]:
        with _exit_on_termination() if self.kind == "git" and push else contextlib.nullcontext():
            return self._publish(root, message, trailers, push)

    def _publish(self, root: Path, message: str, trailers: list[str], push: bool) -> dict[str, object]:
        rel_root = self.rel(root)
        if self.kind == "git":
            self._check_no_filter(self._files_under(rel_root))
            checked = self._check_before_push(rel_root) if push else None
            self._run("git", "add", "-A", "--", rel_root)
            if not self._run("git", "diff", "--cached", "--name-only", "--", rel_root).strip():
                # An earlier publish may have committed without pushing; with
                # --push, push it now (an unknown destination was refused above).
                if checked:
                    with self._commit_is_kept():
                        head = self._head()
                        pushed = self._push(checked[0], head, checked[1], rel_root)
                    if pushed:
                        return {
                            "committed": False,
                            "pushed": True,
                            "revision": head,
                            "note": "pushed earlier commits",
                        }
                return {"committed": False, "pushed": False, "revision": None, "note": "nothing to commit"}
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
                fh.write(message)
                msg_path = fh.name
            args = ["git", "commit", "--no-verify", "-F", msg_path]
            for trailer in trailers:
                args += ["--trailer", trailer]
            args += ["--", rel_root]
            with self._commit_is_kept(self._head()) if checked else contextlib.nullcontext():
                try:
                    self._run(*args)
                finally:
                    Path(msg_path).unlink(missing_ok=True)
                revision = self._head()
                if checked:
                    self._push(checked[0], revision, checked[1], rel_root)
            return {"committed": True, "pushed": bool(checked), "revision": revision}
        if self.kind == "svn":
            self.check_svn_root(root)
            for entry in self.status(root):
                if entry["status"] == "?":
                    self._run("svn", "add", "--parents", "--force", _svn_path(entry["path"]))
                elif entry["status"] == "!":
                    self._run("svn", "rm", "--force", _svn_path(entry["path"]))
            # The commit targets, not status(): a change to properties alone counts.
            if not self._svn_commit_targets(rel_root):
                return {"committed": False, "pushed": False, "revision": None, "note": "nothing to commit"}
            full = message.rstrip("\n") + ("\n\n" + "\n".join(trailers) if trailers else "") + "\n"
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
                fh.write(full)
                msg_path = fh.name
            try:
                # Checked again right before the commit, which names exactly the
                # changed paths under the tracker root rather than the whole folder.
                self.check_svn_root(root)
                changed = self._svn_commit_targets(rel_root)
                if not changed:
                    # With no target named, `svn commit` would commit the
                    # current directory: the whole working copy.
                    return {
                        "committed": False,
                        "pushed": False,
                        "revision": None,
                        "note": "nothing to commit",
                    }
                with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
                    # Absolute paths: svn trims leading spaces from each line of
                    # a targets file, and every line here starts with "/".
                    top = self.top.resolve()
                    fh.write("".join(f"{_svn_path(str(top / path))}\n" for path in changed))
                    targets_path = fh.name
                try:
                    out = self._run("svn", "commit", "-F", msg_path, "--targets", targets_path)
                finally:
                    Path(targets_path).unlink(missing_ok=True)
            finally:
                Path(msg_path).unlink(missing_ok=True)
            m = re.search(r"Committed revision (\d+)", out)
            # An SVN commit is the publish: there is no separate push.
            return {"committed": True, "pushed": True, "revision": m.group(1) if m else None}
        raise VcsError("the tracker root is not inside a Git or SVN working copy")


def _is_git_dir(path: Path) -> bool:
    return path.is_dir() and not _redirects(path) and (path / "HEAD").is_file()


def _is_repo_root(candidate: Path) -> bool:
    """``candidate/.git`` is a git directory (it holds HEAD), a linked
    worktree's file whose ``gitdir:`` line names one, or a symbolic link
    (kept, so every git command refuses it). An empty directory or any other
    file named ``.git`` is not a repository root."""
    dot_git = candidate / ".git"
    if _redirects(dot_git):
        return True
    if dot_git.is_dir():
        return _is_git_dir(dot_git)
    if not dot_git.is_file():
        return False
    try:
        first = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
    except OSError:
        return False
    if not first or not first[0].startswith("gitdir: "):
        return False
    gitdir = Path(first[0][len("gitdir: ") :].strip())
    return _is_git_dir(gitdir if gitdir.is_absolute() else candidate / gitdir)


def detect(root: Path) -> WorkingCopy:
    """Find the working copy that contains ``root`` (nearest ``.git`` / ``.svn``)."""
    start = root.resolve()
    for candidate in [start, *start.parents]:
        if _is_repo_root(candidate):
            return WorkingCopy("git", candidate)
        if (candidate / ".svn").is_dir():
            return WorkingCopy("svn", candidate)
    return WorkingCopy("none", start)
