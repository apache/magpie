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
The ``wiki`` backend: report and release-plan pages on the tracker's GitHub wiki.

The GitHub-wiki implementation of the report-store contract
(``tools/report-store/README.md``): a report lives at ``reports/report-<name>.md``
(the page ``report-<name>``: GitHub addresses wiki pages by file name, so the
prefix keeps reports apart from every other page) in
the wiki of the policy's tracker repository, so it has exactly the tracker's
access. GitHub has no API for wiki pages; a wiki is a git repository beside the
tracker (``<tracker>.wiki.git``), so the operations clone it, and the page write
commits and pushes.

A release plan is the contract's second page kind, at
``release-plans/release-plan-<plan>.md``, through the same runner. A
:class:`Store` names each kind's folder, page prefix, commit message and name
rule; a runner admits only its own store's path and message, so neither kind
can write the other's pages.

Every command goes through :class:`WikiRunner`, the wiki's counterpart of
``procedures.Runner``, which checks each argv before it runs:

- the program is ``git``, or the one ``gh api --hostname github.com
  repos/<tracker> --jq …`` read that proves the store private: the tracker
  repository is private and its wiki is enabled, checked before a page write
  clones anything. It runs with no ``GH_*`` / ``GITHUB_*`` variable but the two
  tokens, no proxy variable and the account's ``HOME`` (:func:`gh_env`), so
  nothing in the caller's environment can aim it at another host. Only the
  write path runs it: a read of the tracker's own wiki puts nothing anywhere,
  runs no ``gh``, and keeps the caller's proxy variables for its git, so it
  works inside a proxied sandbox;
- the remote is ``git@github.com:<tracker>.wiki.git``, or
  ``https://github.com/<tracker>.wiki.git`` when the operator's ``[git]
  transport`` is ``https`` (read as ``vetted-op-git`` reads it), built here from
  the policy's tracker; no parameter reaches a URL, and a clone or push naming
  any other remote, the other transport's included, is refused;
- the git subcommands are a closed list (clone, add, commit, push, and the
  ``rev-parse`` and ``config --get`` reads they need), each in a fixed shape,
  inside the runner's own fresh, owner-only temporary directory;
- add, commit and push are writes: refused on a read operation, printed instead
  of run in a dry run.

**Configuration.** The clone, the push and every command in the clone run with
``GIT_CONFIG_NOSYSTEM=1`` and ``GIT_CONFIG_GLOBAL=/dev/null``, every other
``GIT_*`` variable dropped, hooks off (``core.hooksPath=/dev/null``), no
file-system monitor, symlinks checked out as plain files, and only the chosen
transport (``GIT_ALLOW_PROTOCOL`` and ``protocol.<transport>.allow``). No
``url.*.insteadOf``, include or hook from any configuration file applies. The
few values that must stay the user's own are read from the user's
configuration first (``git -C / config --get``, the account's ``HOME``) and
pinned on the command line: on the clone and push, ``core.sshCommand`` for ssh,
or for https the user's ``credential.helper`` (and its ``github.com``-scoped
form), which ``vetted-op-git`` likewise takes from the user's global
configuration — so no helper runs on ssh, and on https only the user's own;
on the commit, the identity and signing settings (``user.name``,
``user.email``, ``commit.gpgSign``, ``git_ops.SIGNING_KEYS``) on the commit, so
a signed commit is still signed with the user's key.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from . import release_plan
from .config import Config, ConfigError
from .git_ops import SIGNING_KEYS, operator_git_table
from .home import account_home
from .procedures import CommandFailed, ProcedureRefused, RunnerRefused
from .wiki_plan import REPORT_NAME as NAME
from .wiki_plan import WikiPlan as WikiPlan  # re-exported: callers name it wiki.WikiPlan
from .wiki_plan import is_plan_name


@dataclass(frozen=True)
class Store:
    """One page kind in the wiki: where its pages live and what a write to them may say."""

    #: The fixed folder every page of the kind lives in, inside the wiki.
    folder: str
    #: Every page's file name starts with this. GitHub addresses wiki pages by
    #: file name, whatever folder they are in, so the prefix keeps a page from
    #: taking the name of a page outside the store (or in the other store).
    page_prefix: str
    #: The only commit message a page write makes.
    commit_message: str
    #: What a page is called in messages.
    noun: str
    is_name: Callable[[str], bool]

    def page_file(self, name: str) -> str:
        """The page's file name under the store's folder."""
        return f"{self.page_prefix}{name}.md"

    def is_path(self, path: str) -> bool:
        """Whether ``path`` is exactly one page of this store: ``<folder>/<prefix><name>.md``."""
        folder, _, file = path.partition("/")
        stem = file.removeprefix(self.page_prefix).removesuffix(".md")
        return folder == self.folder and file == self.page_file(stem) and self.is_name(stem)

    def is_message(self, message: str) -> bool:
        """Whether ``message`` is this store's commit message for a valid name."""
        prefix = self.commit_message.format(name="")
        return message.startswith(prefix) and self.is_name(message.removeprefix(prefix))


REPORTS = Store("reports", "report-", "Update report {name}", "report", lambda n: bool(NAME.fullmatch(n)))
RELEASE_PLANS = Store(
    "release-plans", "release-plan-", "Update release plan {name}", "release plan", is_plan_name
)

#: The wiki operations of the release-plan store; every other one is the report store's.
_PLAN_OPS = frozenset({"release-plan-put", "release-plan-get", "release-plan-list"})


def store_for(op_name: str) -> Store:
    """The page kind a wiki operation works on."""
    return RELEASE_PLANS if op_name in _PLAN_OPS else REPORTS


#: The reports store's values, kept under their old names.
PREFIX = REPORTS.folder
COMMIT_MESSAGE = REPORTS.commit_message
HOST = "github.com"
#: A branch name the wiki's HEAD may resolve to.
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")
#: The fields the store check reads from ``gh api repos/<tracker>``.
_REPO_JQ = "{private: .private, has_wiki: .has_wiki}"

PAGE_PREFIX = REPORTS.page_prefix
#: The transports the operator's ``[git] transport`` may pick (as in `git_ops`).
TRANSPORTS = ("ssh", "https")

#: Pinned on every git call, with the value given, beside ``protocol.<transport>.allow=always``.
BASE_PINS = (
    "core.hooksPath=/dev/null",
    "core.fsmonitor=false",
    "core.symlinks=false",
    "gc.auto=0",
    "maintenance.auto=false",
    "protocol.allow=never",
)
#: Read from the user's own configuration and pinned on the clone and the push:
#: the SSH command for ssh, the credential helper for https (the global
#: configuration that would otherwise supply it is not read).
TRANSPORT_KEYS = {
    "ssh": ("core.sshCommand",),
    "https": ("credential.helper", f"credential.https://{HOST}.helper"),
}
#: Read from the user's own configuration and pinned on the commit.
COMMIT_KEYS = ("user.name", "user.email", "commit.gpgSign", *SIGNING_KEYS)
#: Every key ``git config --get`` may read.
USER_KEYS = (*TRANSPORT_KEYS["ssh"], *TRANSPORT_KEYS["https"], *COMMIT_KEYS)
#: Removed from the store check's environment, beside every ``GH_*`` and
#: ``GITHUB_*`` variable but the two tokens: each could aim that one ``gh`` read
#: at another host or through another path than the push takes.
_GH_DROPPED = frozenset(
    {"HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "XDG_CONFIG_HOME"}
    | {"https_proxy", "http_proxy", "all_proxy", "no_proxy"}
)
_GH_KEPT = frozenset({"GH_TOKEN", "GITHUB_TOKEN"})


def pins_for(transport: str) -> tuple[str, ...]:
    """The fixed pins for one transport: every other protocol stays off."""
    return (*BASE_PINS, f"protocol.{transport}.allow=always")


def page_file(name: str, store: Store = REPORTS) -> str:
    """The page's file name under the store's folder."""
    return store.page_file(name)


def wiki_url(tracker: str, transport: str = "ssh") -> str:
    """The wiki remote, from the policy's tracker and the operator's transport, nothing else."""
    if transport == "https":
        return f"https://{HOST}/{tracker}.wiki.git"
    if transport == "ssh":
        return f"git@{HOST}:{tracker}.wiki.git"
    raise ValueError(f"transport must be one of {list(TRANSPORTS)}, not {transport!r}")


def page_url(tracker: str, name: str, store: Store = REPORTS) -> str:
    """Where GitHub shows the page: wiki pages are addressed by file name."""
    return f"https://{HOST}/{tracker}/wiki/{page_file(name, store).removesuffix('.md')}"


def transport_for(config: Config) -> str:
    """``[git] transport``, the operator's value over the policy's, as `git_ops.git_policy` reads it."""
    project = config.git
    if project is not None and not isinstance(project, dict):
        raise ConfigError("[git] must be a table")
    operator = operator_git_table(config.upstream_repo) or {}
    transport = operator.get("transport", (project or {}).get("transport", "ssh"))
    if not isinstance(transport, str) or transport not in TRANSPORTS:
        raise ConfigError(f"[git] transport must be 'ssh' or 'https', got {transport!r}")
    return transport


#: Executes one argv with an environment in a directory; returns (returncode, stdout, stderr).
ExecFn = Callable[[list[str], dict[str, str], str], tuple[int, bytes, bytes]]


def subprocess_exec(argv: list[str], env: dict[str, str], cwd: str) -> tuple[int, bytes, bytes]:
    """The real executor: no shell, argv passed verbatim, output captured."""
    completed = subprocess.run(argv, capture_output=True, check=False, env=env, cwd=cwd)
    return completed.returncode, completed.stdout, completed.stderr


def user_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The caller's environment minus every ``GIT_*`` variable, with the account's own ``HOME``."""
    source = os.environ if environ is None else environ
    env = {k: v for k, v in source.items() if not k.startswith("GIT_") and k != "XDG_CONFIG_HOME"}
    env["HOME"] = str(account_home())
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def clone_parent() -> Path:
    """The directory temporary clones are made in, created on first use.

    Beside the launcher's protected uv cache, not in the temporary directory:
    git reads the clone's own configuration while it runs here, outside the
    sandbox, so the clone lives where sandboxed commands cannot write.
    """
    parent = account_home() / ".local" / "share" / "apache-magpie" / "vetted-ops" / "clones"
    try:
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        found = os.lstat(parent)
    except OSError as exc:
        raise ProcedureRefused(f"cannot create {str(parent)!r} for the clone: {exc.strerror}") from None
    if not stat.S_ISDIR(found.st_mode) or (os.name == "posix" and found.st_uid != os.getuid()):
        raise ProcedureRefused(f"{str(parent)!r} is not a directory of yours")
    if os.name == "posix" and found.st_mode & 0o022:
        raise ProcedureRefused(f"{str(parent)!r} is writable by other accounts; run chmod 700 on it")
    return parent


def isolated_env(environ: dict[str, str] | None = None, transport: str = "ssh") -> dict[str, str]:
    """As :func:`user_env`, with no system or global configuration read at all, and one transport."""
    env = user_env(environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_ALLOW_PROTOCOL"] = transport
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    return env


def gh_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The store check's environment: nothing that picks gh's host, repository, token source or route.

    Every ``GH_*`` and ``GITHUB_*`` variable but ``GH_TOKEN`` / ``GITHUB_TOKEN``
    is dropped (``GH_HOST``, ``GH_REPO``, ``GH_ENTERPRISE_TOKEN``,
    ``GH_CONFIG_DIR``, ``GH_DEBUG``, …), with the proxy variables in both cases
    and ``XDG_CONFIG_HOME``; ``HOME`` is the account's own, so gh reads the
    user's own login. The call itself names ``--hostname github.com``.
    """
    env = {
        k: v
        for k, v in user_env(environ).items()
        if k not in _GH_DROPPED and (k in _GH_KEPT or not k.startswith(("GH_", "GITHUB_")))
    }
    env.pop("GIT_TERMINAL_PROMPT", None)
    return env


class WikiRunner:
    """
    The only way a wiki procedure reaches ``gh`` or ``git``.

    ``allow_writes`` comes from the operation's ``writes`` flag, so a read
    operation — reachable through ``vetted-op-read`` — cannot add, commit or
    push even if its procedure tried to, nor run ``gh`` at all: the store check
    (:meth:`check_store`) is reachable only from the write path. The runner owns a fresh temporary
    directory (mode 0700, made by ``tempfile.mkdtemp`` in :func:`clone_parent`); the clone goes in its
    ``wiki`` subdirectory, and every git command after the clone runs there.
    """

    def __init__(
        self,
        tracker: str,
        *,
        allow_writes: bool,
        transport: str = "ssh",
        dry_run: bool = False,
        exec_fn: ExecFn | None = None,
        out: TextIO | None = None,
        store: Store = REPORTS,
    ) -> None:
        self.tracker = tracker
        self.store = store
        self.transport = transport
        self.url = wiki_url(tracker, transport)
        self.fixed_pins = pins_for(transport)
        self.transport_keys = TRANSPORT_KEYS[transport]
        self.allow_writes = allow_writes
        self.dry_run = dry_run
        self._exec = exec_fn or subprocess_exec
        self._out = out
        self.root = Path(tempfile.mkdtemp(prefix="wiki-", dir=clone_parent()))
        self.clone_dir = self.root / "wiki"
        #: Every call that passed the checks, in order, as (kind, argv).
        self.calls: list[tuple[str, list[str]]] = []
        self._user: dict[str, str | None] = {}

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> WikiRunner:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ---- checks ---------------------------------------------------------

    def _check(self, argv: list[str]) -> str:
        """Refuse anything but the closed list of shapes; return ``read``, ``write`` or ``store-check``."""
        if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
            raise RunnerRefused("argv must be a list of strings")
        if any("\x00" in a or "\n" in a for a in argv):
            raise RunnerRefused("argv may not contain NUL or a newline")
        if not argv or argv[0] not in ("gh", "git"):
            raise RunnerRefused(f"only gh and git may run, got {argv[:1]!r}")
        if argv[0] == "gh":
            if argv != self.gh_argv():
                raise RunnerRefused("the only gh call is the tracker's visibility and wiki read")
            return "store-check"

        # `git config --get <key>`: the user's own value of a key the runner pins.
        if argv[1:3] == ["-C", "/"] and argv[3:5] == ["config", "--get"]:
            if len(argv) != 6 or argv[5] not in USER_KEYS:
                raise RunnerRefused(f"git config may read only {list(USER_KEYS)}")
            return "read"

        pins: dict[str, str] = {}
        i = 1
        while i < len(argv) and argv[i] == "-c":
            if i + 1 >= len(argv) or "=" not in argv[i + 1]:
                raise RunnerRefused("git -c needs key=value")
            key, _, value = argv[i + 1].partition("=")
            if key in pins:
                raise RunnerRefused(f"git -c {key} given twice")
            pins[key] = value
            i += 2
        fixed = {pin.partition("=")[0]: pin.partition("=")[2] for pin in self.fixed_pins}
        for key, value in fixed.items():
            if pins.get(key) != value:
                raise RunnerRefused(f"git call must pin {key}={value}")
        rest = argv[i:]
        extra = set(pins) - set(fixed)

        if rest[:2] == ["clone", "--depth"]:
            want = ["clone", "--depth", "1", "--no-tags", "--single-branch", "--quiet", "--"]
            if rest[:-2] != want or len(rest) != len(want) + 2:
                raise RunnerRefused("git clone must take the fixed shallow-clone shape")
            if rest[-2] != self.url:
                raise RunnerRefused(f"git clone remote {rest[-2]!r} is not the tracker's wiki")
            if rest[-1] != str(self.clone_dir):
                raise RunnerRefused("git clone must write into the runner's own directory")
            if extra - set(self.transport_keys):
                raise RunnerRefused(f"git clone may not set {sorted(extra - set(self.transport_keys))}")
            return "read"

        if rest[:2] != ["-C", str(self.clone_dir)]:
            raise RunnerRefused("git must run in the runner's own clone")
        sub = rest[2:]
        if sub in (["rev-parse", "HEAD"], ["rev-parse", "--abbrev-ref", "HEAD"]):
            if extra:
                raise RunnerRefused(f"git rev-parse may not set {sorted(extra)}")
            return "read"
        if sub[:2] == ["add", "--"]:
            if len(sub) != 3 or not self.store.is_path(sub[2]) or extra:
                raise RunnerRefused(f"git add takes exactly one {self.store.noun} page")
            return "write"
        if sub[:1] == ["commit"]:
            if len(sub) != 4 or sub[1:3] != ["--no-verify", "-m"] or not self.store.is_message(sub[3]):
                raise RunnerRefused(f"git commit takes only the fixed {self.store.noun} message")
            if extra - set(COMMIT_KEYS):
                raise RunnerRefused(f"git commit may not set {sorted(extra - set(COMMIT_KEYS))}")
            return "write"
        if sub[:1] == ["push"]:
            if len(sub) != 5 or sub[1:3] != ["--no-verify", "--"]:
                raise RunnerRefused("git push must take the fixed shape")
            if sub[3] != self.url:
                raise RunnerRefused(f"git push remote {sub[3]!r} is not the tracker's wiki")
            refspec = sub[4]
            if not refspec.startswith("HEAD:refs/heads/") or not _BRANCH.fullmatch(
                refspec.removeprefix("HEAD:refs/heads/")
            ):
                raise RunnerRefused(f"git push refspec {refspec!r} is not HEAD to a branch")
            if extra - set(self.transport_keys):
                raise RunnerRefused(f"git push may not set {sorted(extra - set(self.transport_keys))}")
            return "write"
        raise RunnerRefused(f"git {' '.join(sub[:1])!r} is not a wiki call")

    def _render(self, argv: list[str]) -> str:
        return " ".join(argv)

    def _run(self, argv: list[str], env: dict[str, str]) -> str:
        code, stdout, stderr = self._exec(argv, env, str(self.root))
        if code != 0:
            raise CommandFailed(argv, code, stderr.decode("utf-8", "replace"))
        return stdout.decode("utf-8")

    # ---- the doors --------------------------------------------------------

    def read(self, argv: list[str]) -> str:
        if self._check(argv) != "read":
            raise RunnerRefused(f"this {argv[0]} call is not a git read; a read runs no gh and no write")
        self.calls.append(("read", list(argv)))
        return self._run(argv, isolated_env(transport=self.transport))

    def write(self, argv: list[str]) -> str:
        if self._check(argv) != "write":
            raise RunnerRefused(f"{' '.join(argv[:4])} is not a write")
        if not self.allow_writes:
            raise RunnerRefused("this operation is read-only; it may not write")
        self.calls.append(("write", list(argv)))
        if self.dry_run:
            print(f"dry-run: would run: {self._render(argv)}", file=self._out or sys.stdout)
            return ""
        return self._run(argv, isolated_env(transport=self.transport))

    # ---- the shapes -------------------------------------------------------

    def user_value(self, key: str) -> str | None:
        """``key`` from the user's own configuration (system and global), never a repository's."""
        if key not in self._user:
            argv = ["git", "-C", "/", "config", "--get", key]
            self._check(argv)
            self.calls.append(("read", argv))
            code, stdout, _ = self._exec(argv, user_env(), str(self.root))
            value = stdout.decode("utf-8", "replace").strip() if code == 0 else ""
            self._user[key] = value if value and "\n" not in value else None
        return self._user[key]

    def _pins(self, keys: tuple[str, ...]) -> list[str]:
        pins = list(self.fixed_pins)
        for key in keys:
            value = self.user_value(key)
            if value is not None:
                pins.append(f"{key}={value}")
        return [arg for pin in pins for arg in ("-c", pin)]

    def git(self, *args: str, keys: tuple[str, ...] = ()) -> list[str]:
        return ["git", *self._pins(keys), "-C", str(self.clone_dir), *args]

    def gh_argv(self) -> list[str]:
        """The one gh call: the tracker's visibility and wiki flag, on github.com by name."""
        return ["gh", "api", "--hostname", HOST, f"repos/{self.tracker}", "--jq", _REPO_JQ]

    def check_store(self) -> None:
        """Refuse unless the tracker is private and its wiki enabled: the store must be ``private``.

        The write path's guard, and the runner's only door to ``gh``: a read
        runner refuses it, so a read never runs ``gh`` (a read of the
        tracker's own wiki puts nothing anywhere, and keeps the caller's proxy
        variables for its git). The call runs in :func:`gh_env`.
        """
        if not self.allow_writes:
            raise RunnerRefused("a read runs no gh: the store check guards the write path only")
        argv = self.gh_argv()
        if self._check(argv) != "store-check":  # pragma: no cover - gh_argv is the store check
            raise RunnerRefused("the store check must be the fixed gh call")
        self.calls.append(("store-check", list(argv)))
        state = json.loads(self._run(argv, gh_env()))
        if state.get("private") is not True:
            raise ProcedureRefused(
                f"{self.tracker} is not a private repository; its wiki is no private store"
            )
        if state.get("has_wiki") is not True:
            raise ProcedureRefused(
                f"{self.tracker} has its wiki disabled; enable it in the repository settings and create "
                "its first page in the web interface"
            )

    def clone(self) -> str:
        """Clone the wiki shallowly; return its default branch."""
        argv = [
            "git",
            *self._pins(self.transport_keys),
            "clone",
            "--depth",
            "1",
            "--no-tags",
            "--single-branch",
            "--quiet",
            "--",
            self.url,
            str(self.clone_dir),
        ]
        self.read(argv)
        branch = self.read(self.git("rev-parse", "--abbrev-ref", "HEAD")).strip()
        if not _BRANCH.fullmatch(branch) or branch == "HEAD":
            raise ProcedureRefused(f"the wiki's default branch is not a plain branch name: {branch!r}")
        return branch


# ---- page files in the clone -------------------------------------------------


def _open_folder(r: WikiRunner, *, create: bool) -> int | None:
    """The clone's folder for the runner's store, opened without following a symlink; None when absent."""
    folder = r.store.folder
    clone_fd = os.open(r.clone_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            st = os.stat(folder, dir_fd=clone_fd, follow_symlinks=False)
        except FileNotFoundError:
            if not create:
                return None
            os.mkdir(folder, 0o700, dir_fd=clone_fd)
            st = os.stat(folder, dir_fd=clone_fd, follow_symlinks=False)
        if not stat.S_ISDIR(st.st_mode):
            raise ProcedureRefused(f"{folder}/ in the wiki is not a folder")
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=clone_fd)
    finally:
        os.close(clone_fd)


def _read_page(r: WikiRunner, name: str) -> bytes | None:
    dir_fd = _open_folder(r, create=False)
    if dir_fd is None:
        return None
    file = r.store.page_file(name)
    try:
        try:
            fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ProcedureRefused(f"{r.store.folder}/{file} in the wiki is not a regular file")
            return handle.read()
    finally:
        os.close(dir_fd)


def _write_page(r: WikiRunner, name: str, data: bytes) -> None:
    dir_fd = _open_folder(r, create=True)
    if dir_fd is None:  # pragma: no cover - create=True always opens it
        raise ProcedureRefused(f"cannot create {r.store.folder}/ in the wiki clone")
    try:
        fd = os.open(
            r.store.page_file(name),
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o600,
            dir_fd=dir_fd,
        )
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    finally:
        os.close(dir_fd)


def compose(title: str, text: str) -> bytes:
    """The page: the title as its heading, then the body unchanged."""
    return f"# {title}\n\n{text if text.endswith(chr(10)) else text + chr(10)}".encode()


def _say(message: str) -> None:
    sys.stderr.write(f"{message}\n")


# ---- the procedures ------------------------------------------------------------


def _expect(r: WikiRunner, store: Store) -> None:
    """Refuse a procedure run through a runner of the other store, so it never writes the other's pages."""
    if r.store is not store:
        raise ProcedureRefused(f"this operation works on {store.noun} pages, not {r.store.noun} pages")


def _publish(r: WikiRunner, name: str, make: Callable[[bytes | None], bytes]) -> int:
    """
    Clone, write the page ``make`` builds from the current one (None when absent),
    and commit and push it unless it already holds that.
    """
    store = r.store
    file = f"{store.folder}/{store.page_file(name)}"
    branch = r.clone()
    url = page_url(r.tracker, name, store)
    current = _read_page(r, name)
    data = make(current)
    if current == data:
        revision = r.read(r.git("rev-parse", "HEAD")).strip()
        _say(f"unchanged: {file} already holds this {store.noun}")
        sys.stdout.write(json.dumps({"url": url, "revision": revision}) + "\n")
        return 0
    _write_page(r, name, data)
    r.write(r.git("add", "--", file))
    r.write(r.git("commit", "--no-verify", "-m", store.commit_message.format(name=name), keys=COMMIT_KEYS))
    push = [
        "git",
        *r._pins(r.transport_keys),
        "-C",
        str(r.clone_dir),
        "push",
        "--no-verify",
        "--",
        r.url,
        f"HEAD:refs/heads/{branch}",
    ]
    r.write(push)
    if r.dry_run:
        _say(f"dry-run: would write {file} ({len(data)} bytes) to {r.tracker}'s wiki")
        return 0
    revision = r.read(r.git("rev-parse", "HEAD")).strip()
    _say(f"wrote {file} to {r.tracker}'s wiki")
    sys.stdout.write(json.dumps({"url": url, "revision": revision}) + "\n")
    return 0


def _names(r: WikiRunner) -> list[str]:
    """The names of the runner's store's pages in the clone, sorted; anything else in the folder is not one."""
    dir_fd = _open_folder(r, create=False)
    names: list[str] = []
    if dir_fd is not None:
        try:
            for entry in os.listdir(dir_fd):
                stem = entry.removeprefix(r.store.page_prefix).removesuffix(".md")
                if entry == r.store.page_file(stem) and r.store.is_name(stem):
                    names.append(stem)
        finally:
            os.close(dir_fd)
    return sorted(names)


def page_put(r: WikiRunner, *, name: str, title: str, text: str) -> int:
    _expect(r, REPORTS)
    r.check_store()
    data = compose(title, text)
    return _publish(r, name, lambda _current: data)


def page_get(r: WikiRunner, *, name: str) -> int:
    _expect(r, REPORTS)
    # No store check: a read of the tracker's own wiki cannot put anything anywhere.
    r.clone()
    data = _read_page(r, name)
    if data is None:
        raise ProcedureRefused(f"no report {name!r} in {r.tracker}'s wiki")
    sys.stdout.write(data.decode("utf-8", "replace"))
    return 0


def page_list(r: WikiRunner) -> int:
    _expect(r, REPORTS)
    # No store check, as for page_get.
    r.clone()
    reports = [{"name": n, "url": page_url(r.tracker, n)} for n in _names(r)]
    sys.stdout.write(json.dumps({"reports": reports}) + "\n")
    return 0


def plan_put(
    r: WikiRunner,
    *,
    plan: str,
    text: str,
    expected_hash: str | None = None,
    update_only: str | bool | None = None,
) -> int:
    _expect(r, RELEASE_PLANS)
    # The body is checked before the store check and any git call: a malformed plan clones nothing.
    try:
        release_plan.parse(text)
    except ValueError as exc:
        raise ProcedureRefused(f"the release plan body is malformed: {exc}") from None
    r.check_store()
    return _publish(
        r,
        plan,
        lambda current: _plan_page(
            plan,
            text,
            current,
            expected_hash=expected_hash,
            update_only=update_only is True or update_only == "true",
        ),
    )


def _plan_page(
    plan: str,
    text: str,
    current: bytes | None,
    *,
    expected_hash: str | None = None,
    update_only: bool = False,
) -> bytes:
    """A new plan page, or the current one with only its block replaced, so its notes stay."""
    if current is None:
        if update_only or expected_hash is not None:
            raise ProcedureRefused(
                f"release plan {plan!r} no longer exists; the guarded put refused to create it"
            )
        return compose(f"Release plan {plan}", text)
    try:
        page = current.decode("utf-8")
        if expected_hash is not None and release_plan.block_hash(page) != expected_hash:
            raise ProcedureRefused(
                f"release plan {plan!r} changed since it was read; its block no longer matches"
            )
        return release_plan.splice(page, text).encode()
    except ValueError as exc:  # UnicodeDecodeError is one
        raise ProcedureRefused(
            f"release plan {plan!r} in the wiki has no single block to update: {exc}; fix the page in the wiki"
        ) from None


def plan_get(r: WikiRunner, *, plan: str) -> int:
    _expect(r, RELEASE_PLANS)
    r.clone()
    data = _read_page(r, plan)
    if data is None:
        raise ProcedureRefused(f"no release plan {plan!r} in {r.tracker}'s wiki")
    try:
        fields = release_plan.parse(data.decode("utf-8"))
    except ValueError as exc:  # UnicodeDecodeError is one: the page is refused, never printed raw
        raise ProcedureRefused(f"release plan {plan!r} is malformed: {exc}") from None
    out = {
        "plan": plan,
        "url": page_url(r.tracker, plan, RELEASE_PLANS),
        "block_hash": release_plan.block_hash(data.decode("utf-8")),
        **fields,
    }
    sys.stdout.write(json.dumps(out) + "\n")
    return 0


def plan_list(r: WikiRunner) -> int:
    _expect(r, RELEASE_PLANS)
    r.clone()
    plans = [{"plan": n, "url": page_url(r.tracker, n, RELEASE_PLANS)} for n in _names(r)]
    sys.stdout.write(json.dumps({"release_plans": plans}) + "\n")
    return 0


_PROCEDURES: dict[str, Callable[..., int]] = {
    "wiki-page-put": page_put,
    "wiki-page-get": page_get,
    "wiki-page-list": page_list,
    "release-plan-put": plan_put,
    "release-plan-get": plan_get,
    "release-plan-list": plan_list,
}


def execute(plan: WikiPlan, runner: WikiRunner, body: bytes | None) -> int:
    """Run ``plan`` with ``runner``, decoding ``body`` as UTF-8 text when present."""
    run = _PROCEDURES.get(plan.op)
    if run is None:
        raise ProcedureRefused(f"unknown wiki operation: {plan.op!r}")
    kwargs: dict[str, object] = dict(plan.params)
    if body is not None:
        try:
            kwargs["text"] = body.decode("utf-8")
        except UnicodeDecodeError:
            raise ProcedureRefused("body file is not valid UTF-8") from None
    return run(runner, **kwargs)
