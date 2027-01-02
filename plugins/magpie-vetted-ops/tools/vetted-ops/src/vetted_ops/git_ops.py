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
``vetted-op-git``: the git operations a sandboxed agent cannot run, as closed shapes.

Three things a sandboxed session routinely cannot do, and used to hand to the
user as a command to paste:

* **Push over SSH.** The sandbox routes network through an HTTP proxy, so an
  SSH transport gets no TCP at all, and a hardware key's touch prompt cannot
  reach the user from inside it.
* **Write a linked worktree's administrative directory.** Harnesses keep
  ``.git/worktrees/<name>/`` read-only for worktrees the session did not
  create, so moving such a worktree to a rebased commit fails half-way.
* **Add or remove a linked worktree**, for the same reason.

Each operation here is one of those, with every parameter validated and every
target bounded by the approved policy's ``[git]`` table. The entry point runs
outside the sandbox and stays behind the harness's confirmation (``ask``), like
``vetted-op``: it removes the copy and paste, not the human decision.

What makes running git outside the sandbox safe here, beyond the closed shapes:

* **The pre-push checks run in the sandbox, not here.** A push never runs a
  hook. Whatever a ``pre-push`` hook would run — ``.git/hooks/pre-push``, or a
  hook manager reading its configuration from the working tree — is code the
  agent can write, and running it here would run that code outside the
  sandbox; the harness confirmation shows the push, not the code the hook
  would execute. The caller runs the same checks inside the sandbox first
  (for prek: ``prek run --hook-stage pre-push --from-ref <base> --to-ref
  <branch>``), fixes what they report, and only then pushes. The checks still
  run; they just run where working-tree code belongs.
* **No repository code runs.** Every operation switches hooks off
  (``core.hooksPath=/dev/null``, plus ``--no-verify`` on the push), so neither
  a ``pre-push`` nor a ``post-checkout`` hook can run code from the working
  tree.
* **No repository configuration steers git.** A key that makes git run a
  program, rewrite a URL, or pick credentials (``core.sshCommand``,
  ``url.*.insteadOf``, ``filter.*``, ``core.fsmonitor``, ``include.path``, …)
  can be planted in a repository's own config by anything that writes it. The
  operation refuses to run when the local or worktree config holds any key
  outside a short list of inert ones (`SAFE_LOCAL_KEY`). Global and system
  configuration are the user's own and stay in effect, so an SSH wrapper or a
  signing setup there keeps working.
* **No environment steers git.** Every ``GIT_*`` variable is dropped, and
  ``HOME`` comes from the password database, so the global configuration read
  is the account's own.
* **What is re-checked cannot change in between.** The configuration check
  runs again right before the command that acts, and the keys that could start
  a program in that window are pinned on the command line (`PINNED_CONFIG`,
  ``core.sshCommand`` set to the user's global value, the signing and
  verification settings (`SIGNING_KEYS`) set to the user's own, hooks off where
  they are not wanted). Attributes come from the empty tree, so no ``.gitattributes``
  can switch on a filter; a repository with ``.git/info/attributes`` is refused,
  and so is a ``.lfsconfig`` when the user's configuration defines the Git LFS
  filter. Every filter driver the configuration defines is also switched off
  on every call (empty ``clean``, ``smudge`` and ``process``, not ``required``),
  which covers an attributes file that appears after the check and the user's
  own global attributes. Submodules are not entered and a partial clone
  fetches no missing object. ``GIT_ALLOW_PROTOCOL`` limits transports whatever
  the configuration says. Validated directories are opened without following
  a symlink and git runs inside them by descriptor, so a directory swapped for
  a symlink after the checks cannot redirect it. Git itself still finds a
  repository's ``.git`` by name; its identity is re-checked, by name, right
  before the acting command, and a linked worktree's validated git directory
  is passed explicitly (``--git-dir``, ``--work-tree=.``) so its agent-writable
  ``.git`` file is never read again. That the git directory cannot be swapped
  in the moment between rests, like the next point, on the harness protecting
  it. A rewrite
  such as ``url.*.insteadOf`` cannot be
  pinned away; that it cannot appear while the confirmed command runs rests on
  the harness keeping ``.git/config`` write-protected, as Claude Code's sandbox
  does.
* **The destination is not addressable.** A push goes to a URL built from the
  policy's repository names, never to a remote the repository configures.
  Protected branches are refused whatever the policy says, and the upstream
  repository accepts only branches matching the policy's globs.
* **Nothing is lost silently.** A push always uses ``--force-with-lease`` with
  the full SHA the caller expects the remote branch to have (or ``new``), and
  a worktree moves with ``reset --keep`` only when it has no local changes;
  the previous commit is printed and stays in the reflog.
"""

import argparse
import dataclasses
import errno
import fnmatch
import functools
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import agent_identity, layers, policy_source
from .config import (
    OPERATOR_GIT_FILE,
    Config,
    ConfigError,
    _expand_home,
    account_home,
    approved_dir,
    describe,
    load,
)
from .layers import main_worktree
from .safe_read import TamperedPath, read_regular_file

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_POLICY = 3
EXIT_COMMAND = 4

PROG = "vetted-op-git"

#: A full object name. Short SHAs are refused: they can become ambiguous, and
#: the caller always has the full one from `git rev-parse` or the forge.
_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
#: A branch name, before `git check-ref-format --branch` has its say.
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+-]{0,199}$")
#: The last component of a new worktree's path.
_WORKTREE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,99}$")
#: `owner/name`, as in `config._REPO`.
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}/[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")
_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
#: A remote name: no `/` or `:`, so it can neither nest nor read as a URL.
_REMOTE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
#: Paths one `git-stage` call may name, at most.
MAX_STAGE_PATHS = 500
#: Longest commit message `git-commit` accepts, in characters.
MAX_COMMIT_MESSAGE = 20000

#: Branches no operation pushes to, whatever the policy adds or grants.
DEFAULT_PROTECTED = (
    "main",
    "master",
    "trunk",
    "develop",
    "gh-pages",
    "release",
    "release/*",
    "release-*",
    "v*-test",
    "v*-stable",
    "*-stable",
    "asf-site",
)

#: Repository-scope configuration keys that cannot make git run a program,
#: pick a credential, change a destination or transform file contents. Every
#: other key at `local` or `worktree` scope makes an operation refuse.
SAFE_LOCAL_KEY = re.compile(
    r"""^(?:
      core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode
              |symlinks|autocrlf|eol|safecrlf|quotepath|abbrev|commitgraph|untrackedcache
              |splitindex|multipackindex|sparsecheckout|sparsecheckoutcone|checkstat|trustctime)
    | extensions\.(?:worktreeconfig|objectformat|refstorage|preciousobjects|partialclone|noop)
    # A remote name without `:` or `/`: git applies the settings of a remote named exactly
    # like the URL a push goes to, so a URL-shaped name could redirect it.
    | remote\.[A-Za-z0-9._-]+\.(?:url|pushurl|fetch|tagopt|prune|prunetags|promisor|partialclonefilter
                         |mirror|skipdefaultupdate|skipfetchall|gh-resolved)
    | branch\.[^\x00]+\.(?:remote|pushremote|merge|rebase|description|vscode-merge-base)
    | user\.(?:name|email)
    | (?:pull|fetch)\.(?:rebase|ff|prune|prunetags|parallel|writecommitgraph)
    | push\.(?:default|autosetupremote|followtags)
    | rerere\.(?:enabled|autoupdate)
    | gc\.(?:auto|autopacklimit|autodetach|reflogexpire|reflogexpireunreachable|prunexpire|worktreepruneexpire)
    | maintenance\.(?:auto|strategy|repo)
    | index\.(?:version|threads|skiphash)
    | feature\.(?:manyfiles|experimental)
    | color\.[a-z.]+
    | advice\.[a-z]+
    | (?:commit|tag)\.gpgsign
    | init\.defaultbranch
    | merge\.conflictstyle
    | diff\.(?:renames|algorithm|colormoved)
    | log\.(?:date|decorate|follow)
    | status\.(?:showuntrackedfiles|submodulesummary)
    # Read by the `gh stack` extension (AGENTS.md recommends it for stacked pull
    # requests), which writes it to the repository; git itself never reads it.
    | gh-stack\.remote
    # Written by Git LFS into a repository that does not use it, when one of its
    # commands (`git lfs status`, `fetch`, ...) or its hooks (installed in the
    # repository, or for every repository through a `core.hooksPath`) run there:
    # its storage format, and the authentication mode and lock-check setting the
    # pre-push hook records for an http(s) endpoint (the subsection keeps its
    # case; the key is compared lowercased). Only Git LFS reads them, and no
    # filter or hook runs it here.
    | lfs\.repositoryformatversion
    | lfs\.https?://\S+/info/lfs\.(?:access|locksverify)
    )$""",
    re.VERBOSE,
)


class GitRefused(ValueError):
    """A parameter or the repository state that the operation does not accept."""


class GitFailed(RuntimeError):
    """A git command that ran and failed."""

    def __init__(self, argv: Sequence[str], returncode: int, stderr: str, stdout: str = "") -> None:
        command = " ".join(a for a in argv if a != "-c" and "=" not in a)
        super().__init__(f"{command} exited {returncode}")
        self.returncode = returncode
        self.stderr = stderr
        #: A hook may explain its failure on stdout; it is shown with stderr.
        self.stdout = stdout


@dataclass(frozen=True)
class GitPolicy:
    """The validated ``[git]`` table of the policy."""

    #: Main checkouts (their top-level directories) the operations may act on,
    #: together with the linked worktrees that share their ``.git``.
    checkouts: tuple[Path, ...]
    upstream_repo: str
    fork_repo: str | None = None
    #: Globs of the branches a push may create or move on the upstream
    #: repository. Empty: no push to upstream at all.
    upstream_push: tuple[str, ...] = ()
    #: Globs of the upstream branches ``git-fast-forward-pr`` may fast-forward
    #: (a release test branch such as ``v*-test``). Empty: none.
    fast_forward_bases: tuple[str, ...] = ()
    protected: tuple[str, ...] = DEFAULT_PROTECTED
    #: Directories new linked worktrees may be created in (directly).
    worktree_roots: tuple[Path, ...] = ()
    host: str = "github.com"
    transport: str = "ssh"
    #: The policy's workspace: commit messages, path lists and pull-request
    #: texts are read from files there only (see `ops.read_body`).
    workspace: Path | None = None
    #: The remote-tracking namespace `git-fetch` writes upstream branches to.
    upstream_remote: str = "upstream"
    #: The upstream branch a pull request opened by `git-pr-create` targets.
    pr_base: str = "main"
    #: Paths `git-switch` treats as steering the harness, beyond `HARNESS_PATHS`.
    harness_paths: tuple[str, ...] = ()
    #: Never-publish terms `git-pr-create` lets through for this repository,
    #: from `PUBLISHABLE_TERMS` only: a site repository whose pull requests add
    #: records that are public by the time they are opened.
    published_terms: tuple[str, ...] = ()
    #: Relative path prefixes the `published_terms` exemption is bound to: it
    #: applies only to a branch whose every changed file lies under one of them.
    published_paths: tuple[str, ...] = ()
    #: `"skip"`: a records site's own hooks may be recorded as skipped by
    #: `vetted-op-checks` (they need the checkout's git directory, which the
    #: sandbox cannot read); the site's CI runs them on the pull request.
    site_hooks: str | None = None

    def push_url(self, repo: str) -> str:
        if self.transport == "https":
            return f"https://{self.host}/{repo}.git"
        return f"git@{self.host}:{repo}.git"


#: The never-publish terms a policy may let through in `git-pr-create`'s text
#: (``[git] published_terms``): only a published record's identifier. A policy
#: that names one is for a repository whose pull requests carry records already
#: public (the project's security records site), never for its source repository.
PUBLISHABLE_TERMS = frozenset({"CVE id", "CVE"})


_GLOB_CHARS = frozenset("*?[]{}\\")


def _published_path(raw: str) -> str:
    """A relative, glob-free path prefix, without ``.``/``..`` parts, normalised without its trailing ``/``."""
    path = raw.strip().rstrip("/")
    parts = path.split("/")
    if (
        not path
        or path.startswith("/")
        or any(part in ("", ".", "..") for part in parts)
        or any(c in _GLOB_CHARS or unicodedata.category(c).startswith("C") for c in path)
    ):
        raise ConfigError(
            f"[git] published_paths entries must be relative path prefixes without globs or '..', got {raw!r}"
        )
    return path


def _under(path: str, prefixes: Sequence[str]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


#: The forge's compare of the pull request's base and head: every changed file
#: and the head commit it compared. A renamed or copied file contributes its old
#: path too, so moving a file out of a path outside `published_paths` counts as
#: changing that path.
_COMPARE_JQ = (
    "{files: [.files[]? | .filename, (.previous_filename // empty)], "
    "head: (.commits | last | .sha), total: .files | length}"
)
#: GitHub's compare lists at most this many files; a longer list is incomplete.
_COMPARE_FILE_LIMIT = 300


def _published_paths_only(git: Git, policy: GitPolicy, worktree: Path, branch: str) -> None:
    """Refuse unless every file the branch changes against ``pr_base`` is under ``published_paths``.

    The forge answers, for the branch as pushed to the fork, and its head must
    be the local branch's: the exemption follows what the pull request will
    show, never a ref the agent can move.
    """
    assert policy.fork_repo is not None
    local = git.run(worktree, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}").strip()
    fork_owner = policy.fork_repo.split("/", 1)[0]
    argv = [
        "gh", "api", "--hostname", policy.host, "--method", "GET",
        f"repos/{policy.upstream_repo}/compare/{policy.pr_base}...{fork_owner}:{branch}",
        "--jq", _COMPARE_JQ,
    ]  # fmt: skip
    completed = git.gh_runner(argv, clean_env(), "")
    if completed.returncode != 0:
        raise GitFailed(argv, completed.returncode, completed.stderr or "", completed.stdout or "")
    try:
        answer = json.loads(completed.stdout)
    except json.JSONDecodeError:
        raise GitRefused("the forge's compare of the branch is not JSON") from None
    files = answer.get("files") if isinstance(answer, dict) else None
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        raise GitRefused(
            "the forge lists no changed file for the branch; the published_terms exemption needs them"
        )
    if answer.get("head") != local:
        raise GitRefused(
            f"the fork's {branch} is not at the local branch's {local}; push it first, then open the pull request"
        )
    if len(files) >= _COMPARE_FILE_LIMIT:
        raise GitRefused("the branch changes too many files for the forge to list them all")
    outside = sorted(f for f in files if not _under(f, policy.published_paths))
    if outside:
        raise GitRefused(
            "the published_terms exemption covers only branches that change files under "
            f"{', '.join(policy.published_paths)}; this one also changes {', '.join(outside[:5])}"
        )


def _absolute_real_dir(raw: object, key: str) -> Path:
    if not isinstance(raw, str) or not raw or not _expand_home(raw).is_absolute():
        raise ConfigError(f"[git] {key} entries must be absolute paths (or start with ~/), got {raw!r}")
    path = Path(os.path.abspath(_expand_home(raw)))
    if str(path) != os.path.realpath(path):
        raise ConfigError(
            f"[git] {key} entry {raw!r} must be an absolute path with no symlink on it "
            f"(its real location is {os.path.realpath(path)!r})"
        )
    return path


def _str_list(table: dict[str, object], key: str) -> list[str]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"[git] {key} must be a list of non-empty strings")
    return list(value)


#: Each operator's own ``[git]`` values live in `OPERATOR_GIT_FILE`, one table
#: per upstream repository (``["apache/airflow"]``), in the approved-policy
#: directory: outside every repository and every sandbox-writable root, so only
#: the operator puts them there, and a shared, committed policy never has to
#: name one person's paths.
#:
#: What an operator's table may set: where their clones, worktrees and fork are,
#: and how they reach the forge. The project-wide keys (``upstream_push``,
#: ``fast_forward_bases``, ``pr_base``, ``host``) stay in the shared policy, and ``protected`` only adds
#: branches to the policy's list.
OPERATOR_KEYS = frozenset(
    {"checkouts", "fork", "worktree_roots", "upstream_remote", "transport", "protected"}
)


def operator_git_path() -> Path:
    return approved_dir() / OPERATOR_GIT_FILE


def operator_git_table(upstream_repo: str) -> dict[str, object] | None:
    """The operator's table for ``upstream_repo``, or None when they declare none."""
    path = operator_git_path()
    try:
        data = read_regular_file(path)
    except TamperedPath as exc:
        raise ConfigError(str(exc)) from None
    if data is None:
        return None
    try:
        raw = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from None
    table = raw.get(upstream_repo)
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError(f'{path}: ["{upstream_repo}"] must be a table')
    unknown = sorted(set(table) - OPERATOR_KEYS)
    if unknown:
        raise ConfigError(
            f'{path}: ["{upstream_repo}"] may not set {", ".join(unknown)}; '
            "those are the project's, in the shared policy's [git] table"
        )
    return table


def _operator() -> policy_source.Operator:
    """The operator's own files, for `policy_source` (see its ``Operator``).

    ``operator_git_path()`` is read through this module's namespace, so a test —
    or an adopter — that points `approved_dir` at another directory authorises
    against that directory's table too.
    """
    return policy_source.Operator(table=operator_git_path(), home=account_home())


def policy_from_checkout(raw: Path) -> Path:
    """The directory ``--policy-from`` names, refused unless it is a checkout the operator listed.

    The read dispatcher runs outside the sandbox without a prompt, so a free
    choice of directory would let an agent probe the host for directories and
    approved policies, or read through another project's policy unseen. Only a
    ``checkouts`` entry of the operator's own `OPERATOR_GIT_FILE` (which only
    they write) is accepted, and the check runs before anything on disk is
    looked at, so an unlisted path learns nothing about the file system.

    The rule itself lives in `policy_source.policy_from_checkout`, which
    `agent-guard` runs too: a guard that checked a different directory than the
    one the write reaches would report the wrong PR as clean.
    """
    return policy_source.policy_from_checkout(raw, _operator())


def check_policy_from_upstream(config: Config, base: Path) -> None:
    """Refuse a policy found in ``base`` whose upstream's operator table does not list ``base``."""
    policy_source.check_upstream_checkout(config.upstream_repo, base, _operator())


def load_source(policy_from: Path | None) -> policy_source.Source:
    """The policy a write entry point acts on, once its directory is settled.

    ``policy_from`` is a directory `policy_from_checkout` has already accepted, or
    ``None`` for the working directory. What is read here is what `config.load`
    then approves and validates — and what `agent-guard` checked the target
    repository of independently. Both use the same discovery rules.
    Parsing waits for `load`, after its approval check, where it always was.
    """
    if policy_from is None:
        return policy_source.read_policy(Path.cwd(), layers.personal_layers)
    return policy_source.read_policy(policy_from, layers.personal_layers, authorized=policy_from)


def operator_git_draft(upstream_repo: str, base: Path | None = None) -> str:
    """A ready-to-save ``["<upstream>"]`` table for the operator file, for a refusal to show.

    Filled from what is known without running anything: the main checkout of
    the working directory and the upstream's repository name. The fork stays a
    placeholder, since it is the operator's, not the repository's. Only keys in
    `OPERATOR_KEYS` appear, so the draft is always one the file accepts.
    """
    here = (base or Path.cwd()).resolve()
    checkout = main_worktree(here) or here
    name = upstream_repo.split("/", 1)[-1] if "/" in upstream_repo else checkout.name
    roots = Path(os.path.realpath(checkout.parent)) / f"{checkout.name}-worktrees"
    path = operator_git_path()
    return "\n".join(
        [
            "",
            f"Add your own values: append this table to {path}",
            "(create the worktree_roots directory first; no symlink may be on its path),",
            "with your fork filled in. Only you can write that file:",
            "",
            f'["{upstream_repo}"]',
            f'checkouts = ["{checkout}"]',
            f'fork = "<your-github-login>/{name}"',
            f'worktree_roots = ["{roots}"]',
            'upstream_remote = "upstream"',
        ]
    )


def _git_table(config: Config, base: Path | None = None) -> dict[str, object]:
    """The shared policy's ``[git]`` table with the operator's own values over it."""
    project = config.git
    if project is not None and not isinstance(project, dict):
        raise ConfigError("[git] must be a table")
    operator = operator_git_table(config.upstream_repo)
    if project is None and operator is None:
        raise ConfigError(
            f"no [git] values for {config.upstream_repo}: the policy has no [git] table and "
            f'{operator_git_path()} has no ["{config.upstream_repo}"] table, so no git operation may run'
            + operator_git_draft(config.upstream_repo, base)
        )
    merged = dict(project or {})
    if operator is not None:
        protected = _str_list(merged, "protected") + _str_list(operator, "protected")
        merged.update(operator)
        merged["protected"] = protected
    return merged


def describe_git(config: Config, policy: GitPolicy) -> str:
    """The effective ``[git]`` values, each with the file it came from."""
    operator = operator_git_table(config.upstream_repo) or {}
    project = config.git if isinstance(config.git, dict) else {}

    def source(key: str) -> str:
        if key in operator:
            return str(operator_git_path())
        return "policy" if key in project else "default"

    values: list[tuple[str, object]] = [
        ("checkouts", [str(p) for p in policy.checkouts]),
        ("fork", policy.fork_repo),
        ("worktree_roots", [str(p) for p in policy.worktree_roots]),
        ("upstream_remote", policy.upstream_remote),
        ("transport", policy.transport),
        ("host", policy.host),
        ("upstream_push", list(policy.upstream_push)),
        ("fast_forward_bases", list(policy.fast_forward_bases)),
        ("pr_base", policy.pr_base),
        ("harness_paths", list(policy.harness_paths)),
        ("published_terms", list(policy.published_terms)),
        ("published_paths", list(policy.published_paths)),
        ("site_hooks", policy.site_hooks),
    ]
    lines = ["[git] (effective)"]
    lines += [f"  {key} = {value!r}  # {source(key)}" for key, value in values]
    extra = [p for p in policy.protected if p not in DEFAULT_PROTECTED]
    origins = [
        s for s, table in ((str(operator_git_path()), operator), ("policy", project)) if "protected" in table
    ]
    lines.append(f"  protected += {extra!r}  # {', '.join(origins) or 'default'}")
    return "\n".join(lines)


def _owned_private_dir(path: Path, key: str) -> Path:
    """Refuse a directory another account owns or may write: worktrees there hold
    unpublished work and are where git later runs outside the sandbox."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise ConfigError(f"[git] {key} entry {str(path)!r} does not exist") from None
    if not stat.S_ISDIR(st.st_mode):
        raise ConfigError(f"[git] {key} entry {str(path)!r} is not a directory")
    if st.st_uid != os.getuid():
        raise ConfigError(f"[git] {key} entry {str(path)!r} is not owned by you")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ConfigError(f"[git] {key} entry {str(path)!r} is writable by others (chmod go-w it)")
    return path


def git_policy(config: Config, base: Path | None = None) -> GitPolicy:
    """Validate the ``[git]`` values; without any, every operation refuses.

    ``base`` is the directory the policy was discovered from, for the draft a
    refusal shows (default: the working directory).
    """
    table = _git_table(config, base)
    checkouts = tuple(_absolute_real_dir(raw, "checkouts") for raw in _str_list(table, "checkouts"))
    if not checkouts:
        raise ConfigError(
            "[git] checkouts must name at least one main checkout"
            + operator_git_draft(config.upstream_repo, base)
        )
    fork = table.get("fork")
    if fork is not None and (not isinstance(fork, str) or not _REPO.fullmatch(fork)):
        raise ConfigError(f"[git] fork must be an 'owner/name' string, got {fork!r}")
    host = table.get("host", "github.com")
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise ConfigError(f"[git] host must be a host name, got {host!r}")
    transport = table.get("transport", "ssh")
    if not isinstance(transport, str) or transport not in ("ssh", "https"):
        raise ConfigError(f"[git] transport must be 'ssh' or 'https', got {transport!r}")
    upstream_remote = table.get("upstream_remote", "upstream")
    if not isinstance(upstream_remote, str) or not _REMOTE_NAME.fullmatch(upstream_remote):
        raise ConfigError(f"[git] upstream_remote must be a plain remote name, got {upstream_remote!r}")
    pr_base = table.get("pr_base", "main")
    if not isinstance(pr_base, str) or not _BRANCH.fullmatch(pr_base):
        raise ConfigError(f"[git] pr_base must be a branch name, got {pr_base!r}")
    published_terms = _str_list(table, "published_terms")
    published_paths = [_published_path(raw) for raw in _str_list(table, "published_paths")]
    if published_terms and not published_paths:
        raise ConfigError(
            "[git] published_terms needs published_paths: the records directories the exemption is bound to"
        )
    if published_paths and not published_terms:
        raise ConfigError("[git] published_paths applies only with published_terms")
    site_hooks = table.get("site_hooks")
    if site_hooks is not None:
        if not isinstance(site_hooks, str) or site_hooks != "skip":
            raise ConfigError(f'[git] site_hooks may only be "skip", got {site_hooks!r}')
        if not published_paths:
            raise ConfigError(
                "[git] site_hooks applies only in a records-site policy, one that sets published_paths"
            )
    unknown_terms = sorted(set(published_terms) - PUBLISHABLE_TERMS)
    if unknown_terms:
        raise ConfigError(
            f"[git] published_terms may name only {', '.join(sorted(PUBLISHABLE_TERMS))}, "
            f"got {', '.join(unknown_terms)}"
        )
    return GitPolicy(
        checkouts=checkouts,
        upstream_repo=config.upstream_repo,
        fork_repo=fork,
        upstream_push=tuple(_str_list(table, "upstream_push")),
        fast_forward_bases=tuple(_str_list(table, "fast_forward_bases")),
        protected=DEFAULT_PROTECTED + tuple(_str_list(table, "protected")),
        worktree_roots=tuple(
            _owned_private_dir(_absolute_real_dir(raw, "worktree_roots"), "worktree_roots")
            for raw in _str_list(table, "worktree_roots")
        ),
        host=host,
        transport=transport,
        workspace=config.workspace,
        upstream_remote=upstream_remote,
        pr_base=pr_base,
        harness_paths=tuple(path.removeprefix("./").strip("/") for path in _str_list(table, "harness_paths")),
        published_terms=tuple(published_terms),
        published_paths=tuple(published_paths),
        site_hooks=site_hooks,
    )


# --- running git -----------------------------------------------------------


def clean_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The caller's environment, minus everything that would let it reconfigure git.

    Every ``GIT_*`` variable is dropped (``GIT_DIR``, ``GIT_SSH_COMMAND``,
    ``GIT_CONFIG_GLOBAL``, ``GIT_CONFIG_PARAMETERS``, …), and the global
    configuration is pinned to the account's own: ``HOME`` comes from the
    password database, never from the caller, and ``XDG_CONFIG_HOME`` is
    dropped, so a configuration written somewhere the agent can write is never
    read as the user's global one. What remains (``PATH``, ``SSH_AUTH_SOCK``,
    ``GNUPGHOME``, …) is what the user's own git and ssh setup needs.
    """
    source = os.environ if environ is None else environ
    env = {k: v for k, v in source.items() if not k.startswith("GIT_") and k != "XDG_CONFIG_HOME"}
    env["HOME"] = str(account_home())
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


#: Runs ``argv`` with ``env``, in the directory open as ``cwd_fd`` when one is given.
Runner = Callable[[list[str], dict[str, str], "int | None"], "subprocess.CompletedProcess[str]"]
#: Runs ``gh`` (``argv``) with ``env``, feeding ``stdin``.
GhRunner = Callable[[list[str], dict[str, str], str], "subprocess.CompletedProcess[str]"]


def _default_gh_runner(argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, check=False, capture_output=True, text=True, env=env, input=stdin)


def _default_runner(
    argv: list[str], env: dict[str, str], cwd_fd: int | None
) -> subprocess.CompletedProcess[str]:
    if cwd_fd is None:
        return subprocess.run(argv, check=False, capture_output=True, text=True, env=env)
    return subprocess.run(
        argv,
        check=False,
        capture_output=True,
        text=True,
        env=env,
        pass_fds=(cwd_fd,),
        preexec_fn=lambda: os.fchdir(cwd_fd),
    )


def open_dir(path: Path) -> int:
    """Open ``path`` as a directory, refusing a symlink at any component.

    Walked one component at a time from ``/`` with ``O_NOFOLLOW``, so the
    descriptor is the directory the name led to when it was checked. Git then
    runs *in* that descriptor rather than at the name, and swapping a directory
    on the path for a symlink afterwards (the agent can write inside a
    checkout) cannot send git somewhere else.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
    except OSError as exc:
        os.close(fd)
        raise GitRefused(
            f"{str(path)!r} is not a directory reachable without a symlink: {exc.strerror}"
        ) from None
    return fd


#: Pinned on every call, so a key the repository's configuration gains between
#: `check_repository_config` and the command cannot take effect: no file-system
#: monitor program, no automatic gc or maintenance (their hooks are commands),
#: and only network transports (a local path would run that repository's
#: receive-pack and hooks here). The same pins as the local tracker's git.
PINNED_CONFIG = (
    "core.fsmonitor=false",
    "gc.auto=0",
    "maintenance.auto=false",
    "protocol.allow=never",
    # The commit-graph file is in the agent-writable `.git` and git trusts the
    # parents it lists: the graph checks must read the commit objects instead.
    "core.commitGraph=false",
    # A submodule is never entered: its own configuration is not checked here.
    "submodule.recurse=false",
    # The state git keeps in its directory between commands is not acted on. A
    # recorded conflict resolution (`MERGE_RR`, `rr-cache`) is neither stored nor
    # replayed, and changes set aside by an autostash are never applied: git does
    # that by running `git stash`, which stops at a value that is not a boolean,
    # and which no operation here runs itself.
    "rerere.enabled=false",
    "rerere.autoUpdate=false",
    "stash.showPatch=never",
)

#: The settings that pick the program that signs or verifies a commit, the key
#: it signs with, and whom a signature is trusted from (see `Git.signing_pins`).
SIGNING_KEYS = (
    "gpg.format",
    "gpg.program",
    "gpg.openpgp.program",
    "gpg.ssh.program",
    "gpg.x509.program",
    "gpg.ssh.allowedSignersFile",
    "gpg.ssh.defaultKeyCommand",
    "gpg.ssh.revocationFile",
    "gpg.minTrustLevel",
    "user.signingKey",
)

#: The first git that honours ``GIT_ATTR_SOURCE``.
MIN_GIT_VERSION = (2, 42)

#: The empty tree, per object format: attributes are read from it, so no
#: `.gitattributes` in the working tree can switch on a filter or driver.
EMPTY_TREE = {
    "sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
    "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321",
}


@dataclass
class Git:
    """Runs git with the pins above; injectable for tests."""

    runner: Runner = field(default=_default_runner)
    #: Runs ``gh`` for `git-pr-create`; injectable for tests.
    gh_runner: GhRunner = field(default=_default_gh_runner)
    #: Transports a push may use. Tests add ``file``; production cannot.
    protocols: tuple[str, ...] = ("https", "ssh")
    #: The user's global ``core.sshCommand`` (or plain ``ssh``), pinned on every
    #: call so the repository's configuration cannot replace it.
    _ssh_command: str | None = field(default=None, repr=False)
    #: The user's signing and verification settings, pinned on every call (see `signing_pins`).
    _signing_pins: list[str] | None = field(default=None, repr=False)
    #: The validated working tree the user's configuration is read for (see
    #: `_user_config`), so an ``includeIf`` section that matches it applies.
    config_root: Path | None = None
    #: Set once the object format is known (see `check_repository_config`).
    attr_source: str | None = None
    #: The repository's object format (`sha1` or `sha256`), set with `attr_source`.
    object_format: str = "sha1"
    #: Validated directories, open (see `open_dir`); git runs in these, never at the name.
    anchors: dict[Path, int] = field(default_factory=dict)
    #: Validated working tree -> its git directory. Git gets these explicitly
    #: (``--git-dir``, ``--work-tree=.``) and never reads the ``.git`` file of a
    #: linked worktree again: that file is in the tree the agent can write.
    git_dirs: dict[Path, Path] = field(default_factory=dict)

    def anchor(self, path: Path, fd: int | None = None) -> int:
        """Return the open descriptor for ``path``, opening it on first use.

        Takes ownership of a passed ``fd``: it is kept until `close`, or closed
        at once when ``path`` already has a descriptor.
        """
        if path in self.anchors:
            if fd is not None and fd != self.anchors[path]:
                os.close(fd)
        else:
            self.anchors[path] = open_dir(path) if fd is None else fd
        return self.anchors[path]

    def close(self) -> None:
        for fd in self.anchors.values():
            os.close(fd)
        self.anchors.clear()

    def check_version(self) -> None:
        """Refuse a git older than `MIN_GIT_VERSION`, which ignores ``GIT_ATTR_SOURCE``."""
        found = self.runner(["git", "version"], clean_env(), None)
        match = re.search(r"(\d+)\.(\d+)", found.stdout or "")
        version = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
        if found.returncode != 0 or version < MIN_GIT_VERSION:
            raise GitRefused(
                f"git {'.'.join(map(str, MIN_GIT_VERSION))} or later is required (found "
                f"{(found.stdout or '').strip() or 'none'}): an older git ignores GIT_ATTR_SOURCE, so a "
                ".gitattributes could switch on a filter outside the sandbox"
            )

    def ssh_command(self) -> str:
        if self._ssh_command is None:
            argv = ["git", "config", "--global", "--get", "core.sshCommand"]
            found = self.runner(argv, clean_env(), None)
            value = found.stdout.strip() if found.returncode == 0 else ""
            self._ssh_command = value if value and "\n" not in value else "ssh"
        return self._ssh_command

    def signs_commits(self, directory: Path) -> bool:
        """Whether a commit git writes in ``directory`` is signed (``commit.gpgSign``).

        Read in that repository, as the command that writes the commit reads it:
        the repository's own setting and an ``includeIf`` section of the user's
        configuration that matches the repository count, not only the global value.
        """
        _, found = self._call(directory, "config", "--bool", "--get", "commit.gpgsign")
        value = (found.stdout or "").strip()
        if found.returncode == 0 and value in ("true", "false"):
            return value == "true"
        # Exit 1 with no output: the key is not set anywhere.
        if found.returncode == 1 and not value:
            return False
        raise GitRefused(
            f"commit.gpgsign could not be read in {str(directory)!r}: "
            f"{(found.stderr or '').strip() or 'git config exited ' + str(found.returncode)}. "
            "Fix the value (true or false) and retry"
        )

    def read_user_config_for(self, directory: Path) -> None:
        """Read the user's configuration for the validated ``directory`` from now on (see `_user_config`)."""
        if self.config_root != directory:
            self.config_root = directory
            self._signing_pins = None

    def filter_drivers(self) -> tuple[str, ...]:
        """The filter drivers git's configuration defines, from every scope.

        Read where `_user_config` reads (so an ``includeIf`` section applies),
        afresh for every git call (see `_env`): a driver the repository's
        configuration gains in the middle of an operation is switched off too.
        Reading configuration runs nothing.
        """
        root = self.config_root
        where = ["-C", "/"] if root is None else self._where(root)
        argv = ["git", *where, "config", "--name-only", "-z", "--get-regexp", r"^filter\."]
        found = self.runner(argv, clean_env(), None if root is None else self.anchors.get(root))
        # Exit 1 with no output: no filter driver is configured.
        if found.returncode not in (0, 1) or (found.returncode == 1 and found.stdout):
            raise GitRefused(
                "the configured filter drivers could not be read: "
                f"{(found.stderr or '').strip() or 'git config exited ' + str(found.returncode)}"
            )
        keys = (found.stdout or "").split("\0") if found.returncode == 0 else []
        # filter.<name>.<var>: the name may itself contain dots.
        return tuple(sorted({key[7 : key.rfind(".")] for key in keys if key.count(".") >= 2}))

    def _where(self, directory: Path) -> list[str]:
        """How a command names ``directory``: by descriptor when anchored, and its git directory when known."""
        where = [] if directory in self.anchors else ["-C", str(directory)]
        if directory in self.git_dirs:
            where += [f"--git-dir={self.git_dirs[directory]}", "--work-tree=."]
        return where

    def _user_config(self, key: str) -> str | None:
        """``key`` from the user's own (system and global) configuration, never a repository's.

        Once `read_user_config_for` names a validated working tree, the value is
        read in that repository, so the ``includeIf`` sections of the user's
        configuration that match it apply; values from the repository's own
        files are still ignored.
        """
        if self.config_root is None:
            found = self.runner(["git", "-C", "/", "config", "--get", key], clean_env(), None)
            value = found.stdout.strip() if found.returncode == 0 else ""
            return value if value and "\n" not in value else None
        root = self.config_root
        argv = ["git", *self._where(root), "config", "--show-scope", "--includes", "-z", "--get-all", key]
        found = self.runner(argv, clean_env(), self.anchors.get(root))
        fields = (found.stdout or "").split("\0") if found.returncode == 0 else []
        values = [
            value.strip()
            for scope, value in zip(fields[0::2], fields[1::2], strict=False)
            if scope in ("system", "global")
        ]
        value = values[-1] if values else ""
        return value if value and "\n" not in value else None

    def signing_pins(self) -> list[str]:
        """The signing and verification settings, pinned to the user's own values on every call.

        Signing a commit and checking a signature (``%G?``) start a program and
        read a list of trusted signers. The repository-config check refuses a
        repository that sets any of these, but it cannot cover the moment
        between that check and the command, so the command carries the user's
        values itself: a key the repository gains in between cannot name
        another program or another allowed-signers file. A key the user leaves
        unset is pinned to git's default, so the repository cannot set it
        either; an unset allowed-signers file is pinned to an empty one.
        """
        if self._signing_pins is None:
            values = {key: self._user_config(key) for key in SIGNING_KEYS}
            program = values["gpg.program"] or "gpg"
            defaults = {
                "gpg.format": "openpgp",
                "gpg.program": program,
                "gpg.openpgp.program": program,
                "gpg.ssh.program": "ssh-keygen",
                "gpg.x509.program": "gpgsm",
                "gpg.ssh.allowedSignersFile": os.devnull,
            }
            self._signing_pins = [
                f"{key}={values[key] or defaults[key]}"
                for key in SIGNING_KEYS
                if values[key] is not None or key in defaults
            ]
        return self._signing_pins

    def argv(self, directory: Path, *args: str, hooks: bool = False) -> list[str]:
        """A git command in ``directory``, with hooks switched off unless ``hooks``.

        An anchored directory is entered by descriptor (see `open_dir`), so the
        argv names it only when it is not anchored (dry runs print the name).
        """
        pins = [*PINNED_CONFIG, *(f"protocol.{p}.allow=always" for p in self.protocols)]
        pins.append(f"core.sshCommand={self.ssh_command()}")
        pins.extend(self.signing_pins())
        if not hooks:
            pins.append("core.hooksPath=/dev/null")
        return ["git", *(arg for pin in pins for arg in ("-c", pin)), *self._where(directory), *args]

    def _env(self) -> dict[str, str]:
        env = clean_env()
        # Overrides every protocol.* setting, the repository's included.
        env["GIT_ALLOW_PROTOCOL"] = ":".join(self.protocols)
        # Replace refs live in the agent-writable `.git`: honoured, they would let
        # the graph checks (ancestry, merges, commit counts) see a history other
        # than the one a push sends. Grafts likewise: none is read (the file is
        # also refused up front in `check_repository_config`, with a clearer message).
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
        env["GIT_GRAFT_FILE"] = os.devnull
        # A shallow file ends the history at the commits it lists: none is read either.
        env["GIT_SHALLOW_FILE"] = os.devnull
        # A partial clone fetches no missing object: that would reach a remote
        # the repository's configuration names, in the middle of a check.
        env["GIT_NO_LAZY_FETCH"] = "1"
        # Every configured filter driver is switched off: an empty clean, smudge
        # and process command, and not required. Through GIT_CONFIG_*, which
        # takes any driver name (`-c` would split one holding "="). This covers
        # an attributes file that appears after `check_repository_config`
        # looked, and the user's own global or system attributes.
        pins = [
            (f"filter.{name}.{var}", "false" if var == "required" else "")
            for name in self.filter_drivers()
            for var in ("clean", "smudge", "process", "required")
        ]
        for n, (key, value) in enumerate(pins):
            env[f"GIT_CONFIG_KEY_{n}"] = key
            env[f"GIT_CONFIG_VALUE_{n}"] = value
        if pins:
            env["GIT_CONFIG_COUNT"] = str(len(pins))
        if self.attr_source is not None:
            env["GIT_ATTR_SOURCE"] = self.attr_source
        return env

    def _call(
        self, directory: Path, *args: str, hooks: bool = False
    ) -> tuple[list[str], subprocess.CompletedProcess[str]]:
        argv = self.argv(directory, *args, hooks=hooks)
        return argv, self.runner(argv, self._env(), self.anchors.get(directory))

    def run(self, directory: Path, *args: str, hooks: bool = False) -> str:
        argv, completed = self._call(directory, *args, hooks=hooks)
        if completed.returncode != 0:
            raise GitFailed(argv, completed.returncode, completed.stderr or "", completed.stdout or "")
        return completed.stdout

    def run_bytes(
        self, directory: Path, *args: str, stdin: str | bytes = "", env: Mapping[str, str] | None = None
    ) -> bytes:
        """Like `run`, for output that is not text (object contents), with ``stdin`` fed to git.

        ``env`` adds variables to the ones every call gets.
        """
        argv = self.argv(directory, *args)
        cwd_fd = self.anchors.get(directory)
        completed = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            input=stdin if isinstance(stdin, bytes) else stdin.encode(),
            env={**self._env(), **(env or {})},
            pass_fds=(cwd_fd,) if cwd_fd is not None else (),
            preexec_fn=(lambda: os.fchdir(cwd_fd)) if cwd_fd is not None else None,
        )
        if completed.returncode != 0:
            raise GitFailed(argv, completed.returncode, completed.stderr.decode("utf-8", "replace"))
        return completed.stdout

    def ok(self, directory: Path, *args: str) -> bool:
        return self._call(directory, *args)[1].returncode == 0


# --- validation ------------------------------------------------------------


def _param(raw: str, name: str) -> str:
    if not raw or raw.startswith("-") or "\x00" in raw or "\n" in raw:
        raise GitRefused(f"parameter {name!r} may not be empty, start with '-' or span lines: {raw!r}")
    return raw


def sha(raw: str, name: str) -> str:
    if not _SHA.fullmatch(_param(raw, name)):
        raise GitRefused(f"{name} must be a full lowercase commit SHA, got {raw!r}")
    return raw


def branch_name(git: Git, directory: Path, raw: str, name: str) -> str:
    _param(raw, name)
    if not _BRANCH.fullmatch(raw) or ".." in raw or raw.endswith((".lock", "/", ".")):
        raise GitRefused(f"{name} is not an acceptable branch name: {raw!r}")
    if not git.ok(directory, "check-ref-format", "--branch", raw):
        raise GitRefused(f"{name} is not a valid branch name: {raw!r}")
    return raw


def is_protected(branch: str, policy: GitPolicy) -> bool:
    return any(fnmatch.fnmatchcase(branch, glob) for glob in policy.protected)


def current_branch(git: Git, worktree: Worktree) -> str:
    """The branch checked out in ``worktree``, its exact name without ``refs/heads/``.

    Never ``symbolic-ref --short``: with a tag of the same name it answers
    ``heads/main``, which no protected-branch glob matches.
    """
    if not git.ok(worktree.path, "symbolic-ref", "--quiet", "HEAD"):
        raise GitRefused(f"{str(worktree.path)!r} has a detached HEAD; check out a branch first")
    ref = git.run(worktree.path, "symbolic-ref", "HEAD").strip()
    if not ref.startswith("refs/heads/"):
        raise GitRefused(f"HEAD of {str(worktree.path)!r} points at {ref!r}, not a local branch")
    # Validated like a branch parameter: a ref named `refs/heads/-x` is valid
    # git, and the name may reach a command line (`git-rebase` passes it).
    return branch_name(git, worktree.path, ref.removeprefix("refs/heads/"), "the checked-out branch")


def _absolute(raw: str, name: str) -> Path:
    expanded = _expand_home(_param(raw, name))
    if not expanded.is_absolute():
        raise GitRefused(f"{name} must be an absolute path (or start with ~/), got {raw!r}")
    return Path(os.path.abspath(expanded))


def _real_dir(raw: str, name: str) -> Path:
    path = _absolute(raw, name)
    if str(path) != os.path.realpath(path):
        raise GitRefused(f"{name} {raw!r} has a symlink on its path; name its real location")
    return path


@dataclass(frozen=True)
class Worktree:
    """A working tree of one of the policy's checkouts."""

    path: Path
    checkout: Path
    #: (device, inode) of the checkout's `.git` directory when it was validated.
    git_dir_id: tuple[int, int] = (0, 0)
    #: The worktree's own git directory: `.git` for the main checkout, the
    #: registered `.git/worktrees/<name>` for a linked one.
    git_dir: Path = Path("/nonexistent")

    @property
    def linked(self) -> bool:
        return self.path != self.checkout


def resolve_worktree(git: Git, raw: str, policy: GitPolicy, name: str = "worktree") -> Worktree:
    """The working tree at ``raw``, if it is a policy checkout or one of its linked worktrees."""
    path = _real_dir(raw, name)
    if not path.is_dir():
        raise GitRefused(f"{name} {str(path)!r} is not a directory")
    git.anchor(path)
    lines = git.run(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    top, common = (Path(os.path.realpath(line)) for line in lines.splitlines()[:2])
    if top != path:
        raise GitRefused(f"{name} {str(path)!r} is not the top of a working tree (that is {str(top)!r})")
    for checkout in policy.checkouts:
        if common == checkout / ".git" and (checkout / ".git").is_dir():
            git.anchor(checkout)
            worktree = Worktree(path=path, checkout=checkout, git_dir_id=git_dir_identity(checkout))
            worktree = _check_registered(git, worktree, name)
            git.git_dirs[path] = worktree.git_dir
            git.git_dirs.setdefault(checkout, checkout / ".git")
            return worktree
    allowed = ", ".join(str(c) for c in policy.checkouts)
    raise GitRefused(f"{name} {str(path)!r} does not belong to a checkout the policy names ({allowed})")


def git_dir_identity(checkout: Path) -> tuple[int, int]:
    """The checkout's `.git`, looked up by name now, with no symlink anywhere on the way.

    Looked up afresh each time rather than through an anchor, so a directory
    swapped anywhere on the path since the last look shows as a different one.
    """
    fd = open_dir(checkout)
    try:
        found = os.stat(".git", dir_fd=fd, follow_symlinks=False)
    except OSError as exc:
        raise GitRefused(f"cannot read {str(checkout / '.git')!r}: {exc.strerror}") from None
    finally:
        os.close(fd)
    if not stat.S_ISDIR(found.st_mode):
        raise GitRefused(f"{str(checkout / '.git')!r} is not a directory")
    return (found.st_dev, found.st_ino)


def _check_registered(git: Git, worktree: Worktree, name: str) -> Worktree:
    """A linked worktree must be one git registered for this path, not a copy pointing at `.git`."""
    git_dir = Path(os.path.realpath(git.run(worktree.path, "rev-parse", "--absolute-git-dir").strip()))
    main = worktree.checkout / ".git"
    if not worktree.linked:
        if git_dir != main:
            raise GitRefused(f"{name} {str(worktree.path)!r} does not use {str(main)!r} as its git directory")
        return dataclasses.replace(worktree, git_dir=main)
    if git_dir.parent != main / "worktrees":
        raise GitRefused(
            f"{name} {str(worktree.path)!r} is not a linked worktree registered with {str(main)!r}"
        )
    try:
        registered = (git_dir / "gitdir").read_text().strip()
    except OSError:
        registered = ""
    if Path(os.path.realpath(registered)) != worktree.path / ".git":
        raise GitRefused(f"{name} {str(worktree.path)!r} is not where git registered {git_dir.name!r}")
    return dataclasses.replace(worktree, git_dir=git_dir)


def parse_config_scopes(output: str) -> list[tuple[str, str]]:
    """``git config --list --show-scope --name-only -z`` output as (scope, key) pairs."""
    items = [item for item in output.split("\x00") if item]
    pairs: list[tuple[str, str]] = []
    pending: str | None = None
    for item in items:
        if "\t" in item:
            scope, key = item.split("\t", 1)
            pairs.append((scope, key))
        elif pending is None:
            pending = item
        else:
            pairs.append((pending, item))
            pending = None
    return pairs


def check_repository_config(git: Git, worktree: Worktree, targets: Sequence[str] = ()) -> None:
    """Refuse a repository whose own configuration holds a key outside `SAFE_LOCAL_KEY`.

    Checked in every working tree an operation runs git in (a linked worktree
    has its own ``config.worktree``), and again right before the command that
    acts, so a key added after the first check is still caught; what cannot
    be re-checked in between is pinned by `PINNED_CONFIG`. ``targets`` are
    the commits the operation is about to check out (see `_check_lfs_config`).

    ``.git/info/attributes`` and ``.git/info/grafts`` are checked here, not
    pinned: git has no setting that skips them, so a file created between this
    check and the command still applies, as with ``.git/config``.
    """
    git.check_version()
    if git_dir_identity(worktree.checkout) != worktree.git_dir_id:
        raise GitRefused(f"{str(worktree.checkout / '.git')!r} changed since it was validated")
    # A linked worktree's common directory comes from its `commondir` file, which
    # can be rewritten after `resolve_worktree` looked: ask git again, through the
    # same pinned git directory the command will use, and require the same answer.
    lines = git.run(
        worktree.path, "rev-parse", "--path-format=absolute", "--git-common-dir", "--absolute-git-dir"
    )
    common, git_dir = (Path(os.path.realpath(line)) for line in lines.splitlines()[:2])
    if common != worktree.checkout / ".git":
        raise GitRefused(
            f"the common git directory of {str(worktree.path)!r} is now {str(common)!r}, "
            f"not {str(worktree.checkout / '.git')!r}"
        )
    if git_dir != worktree.git_dir:
        raise GitRefused(f"the git directory of {str(worktree.path)!r} changed since it was validated")
    if os.path.lexists(worktree.checkout / ".git" / "info" / "grafts"):
        raise GitRefused(
            f"{str(worktree.checkout / '.git' / 'info' / 'grafts')!r} exists; grafts rewrite the history "
            "git reports, so the checks here could pass on a history other than the one a push sends. "
            "Remove the file (or convert it with `git replace --convert-graft-file`) and retry"
        )
    if os.path.lexists(worktree.checkout / ".git" / "shallow"):
        raise GitRefused(
            f"{str(worktree.checkout / '.git' / 'shallow')!r} exists; the history ends at the commits it "
            "lists, so the checks here could miss commits before them. Fetch the whole history with "
            "`git fetch --unshallow` and retry"
        )
    # `GIT_ATTR_SOURCE` replaces the working tree's `.gitattributes` only; git
    # still reads this file, which can name a filter, diff or merge driver.
    # Where git looks for it is asked of git itself (a linked worktree reads
    # the common directory's); the main checkout's is checked as well.
    resolved = git.run(worktree.path, "rev-parse", "--path-format=absolute", "--git-path", "info/attributes")
    for attributes in dict.fromkeys(
        (Path(resolved.strip()), worktree.checkout / ".git" / "info" / "attributes")
    ):
        if not os.path.lexists(attributes):
            continue
        raise GitRefused(
            f"{str(attributes)!r} exists; git runs outside the sandbox here, and that file can switch on a "
            "filter or driver for any path. Remove it (or move its rules to your global core.attributesFile) "
            "and retry"
        )
    alternates = worktree.checkout / ".git" / "objects" / "info" / "alternates"
    if os.path.lexists(alternates) and not _is_empty_file(alternates):
        raise GitRefused(
            f"{str(alternates)!r} exists; git would read objects from another object store, outside this "
            "checkout, and a push could send them. Copy them in with `git repack -a -d`, remove the file, "
            "and retry"
        )
    for directory in dict.fromkeys((worktree.path, worktree.checkout)):
        _check_config_in(git, directory)
    _check_lfs_config(git, worktree, targets)
    _check_not_lfs(git, worktree, targets)
    object_format = git.run(worktree.path, "rev-parse", "--show-object-format").strip()
    if object_format not in EMPTY_TREE:
        raise GitRefused(f"unsupported object format {object_format!r}")
    git.attr_source = EMPTY_TREE[object_format]
    git.object_format = object_format
    git.read_user_config_for(worktree.path)
    # Last: the checks above take longer the more the repository holds, and the
    # caller's command comes next.
    _refuse_links(worktree)


def _is_empty_file(path: Path) -> bool:
    """Whether ``path`` is itself a regular file (not a link to one) with no content.

    The Linux sandbox leaves an empty file where it protected a missing path. An
    empty alternates file names no other object store, so git reads it as none.
    """
    try:
        status = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(status.st_mode) and status.st_size == 0


#: A filter driver's command keys: any of them can start Git LFS, whatever the driver is named
#: (its name may be empty).
_FILTER_COMMAND = re.compile(r"^filter\..*\.(?:clean|smudge|process)$")
_LFSCONFIG = ".lfsconfig"


def _check_lfs_config(git: Git, worktree: Worktree, targets: Sequence[str] = ()) -> None:
    """Refuse a repository ``.lfsconfig`` when the user's configuration defines any filter driver.

    Git LFS reads ``.lfsconfig`` from the working tree, or from the index or
    ``HEAD`` when the working tree has none, and takes the server it talks to
    (with the user's credentials) from it. The file is content of the
    repository, so a filter run outside the sandbox must not follow it. Which
    program a driver runs cannot be told from its name or command (a wrapper
    script can start Git LFS), so any configured filter driver counts. The
    commits in ``targets`` are checked too: an operation that checks one out
    writes its ``.lfsconfig`` into the working tree while the filter runs.
    Names are compared case-insensitively, as a case-insensitive file system
    opens them.
    """
    _, found = git._call(worktree.path, "config", "--name-only", "--list", "-z")
    keys = [key for key in (found.stdout or "").split("\0") if key] if found.returncode == 0 else []
    if not any(_FILTER_COMMAND.fullmatch(key.lower()) for key in keys):
        return
    where = _lfsconfig_in(git, worktree, targets)
    if where:
        raise GitRefused(
            f"{where} has a .lfsconfig and your git configuration defines a filter driver; git runs outside "
            "the sandbox here, and Git LFS, if a driver runs it, would take its server from that file. Remove "
            "the file (or the filter driver from your configuration) and retry"
        )


def _lfsconfig_in(git: Git, worktree: Worktree, targets: Sequence[str]) -> str | None:
    """Where a ``.lfsconfig`` (in any letter case) is: the working tree, the index, ``HEAD`` or a target."""
    try:
        names = os.listdir(git.anchors.get(worktree.path, worktree.path))
    except OSError as exc:
        # Not knowing is not the same as not having one.
        return (
            f"the working tree of {str(worktree.path)!r} (it could not be listed: {exc.strerror}, so it may)"
        )
    if any(name.casefold() == _LFSCONFIG for name in names):
        return f"the working tree of {str(worktree.path)!r}"
    _, staged = git._call(worktree.path, "ls-files", "-z", "--", f":(icase){_LFSCONFIG}")
    if staged.returncode != 0 or any(path for path in (staged.stdout or "").split("\0")):
        return f"the index of {str(worktree.path)!r}"
    head = git._call(worktree.path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")[1]
    # An unborn branch has no tree yet.
    revisions = ["HEAD"] if head.returncode == 0 else []
    return _lfsconfig_in_commits(git, worktree.path, [*revisions, *targets])


def _lfsconfig_in_commits(git: Git, directory: Path, revisions: Sequence[str]) -> str | None:
    """The first of ``revisions`` whose top-level tree holds a ``.lfsconfig`` in any letter case.

    A commit whose tree cannot be listed counts as holding one.
    """
    for revision in revisions:
        _, listed = git._call(directory, "ls-tree", "-z", "--name-only", revision)
        if listed.returncode != 0 or any(
            name.casefold() == _LFSCONFIG for name in (listed.stdout or "").split("\0")
        ):
            return "HEAD" if revision == "HEAD" else f"commit {revision}"
    return None


#: An attribute that hands a path to Git LFS, on an attributes line.
_LFS_ATTRIBUTE = re.compile(r"\sfilter=lfs(?:\s|$)")
#: Every `.gitattributes`, at the top and in any directory.
_ATTRIBUTES_FILES = ":(glob)**/.gitattributes"


def _assigns_lfs(text: str) -> bool:
    """An attributes file that assigns ``filter=lfs`` on a line that is not a comment."""
    return any(_LFS_ATTRIBUTE.search(line) for line in text.splitlines() if not line.lstrip().startswith("#"))


def _has_entries(directory: Path) -> bool:
    """Whether ``directory`` is a directory holding at least one entry.

    One that exists but cannot be listed counts as holding one: not knowing is
    not the same as not having.
    """
    try:
        with os.scandir(directory) as entries:
            return next(entries, None) is not None
    except FileNotFoundError, NotADirectoryError:
        return False
    except OSError:
        return True


def _check_not_lfs(git: Git, worktree: Worktree, targets: Sequence[str] = ()) -> None:
    """Refuse a repository that uses Git LFS.

    Every filter driver is switched off here (see `Git._env`) and hooks do not
    run, so a file would be staged whole where Git LFS stores a pointer, and a
    push would not upload the objects. It counts as one when the common git
    directory holds a non-empty ``lfs/objects`` store, or a ``.gitattributes`` in
    the index, ``HEAD`` or a commit the operation checks out (``targets``)
    assigns ``filter=lfs``. The files are read as objects, never through a
    filter. An empty ``lfs/objects`` and the rest of ``lfs`` (``tmp``,
    ``cache``) are not a sign: Git LFS creates them in any repository its hooks
    or commands run in (``git lfs env`` and ``git lfs prune`` create an empty
    ``lfs/objects``).
    """
    store = worktree.checkout / ".git" / "lfs" / "objects"
    where = f"{str(store)!r}" if _has_entries(store) else None
    if where is None:
        listed = git.run(worktree.path, "ls-files", "-z", "--", _ATTRIBUTES_FILES)
        sources = [(f":{name}", f"{name} in the index") for name in listed.split("\0") if name]
        head = git._call(worktree.path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")[1]
        for revision in [*(["HEAD"] if head.returncode == 0 else []), *targets]:
            # ls-tree takes no glob pathspec: every path, matched here by name.
            tree = git.run(worktree.path, "ls-tree", "-r", "-z", "--name-only", revision)
            label = "HEAD" if revision == "HEAD" else f"commit {revision}"
            sources += [
                (f"{revision}:{name}", f"{name} in {label}")
                for name in tree.split("\0")
                if name.rpartition("/")[2] == ".gitattributes"
            ]
        for spec, label in sources:
            if _assigns_lfs(git.run(worktree.path, "cat-file", "blob", spec)):
                where = label
                break
    if where:
        raise GitRefused(
            f"this repository uses Git LFS ({where}); vetted-op-git does not support Git LFS repositories, "
            "since it runs no filter driver and no hook. Run this git step by hand"
        )


#: Entries at the top of a git directory that may be symbolic links, because git
#: writes to neither here: hooks are switched off, and `apache-magpie` is
#: Magpie's own personal layer.
LINKABLE_ENTRIES = frozenset({"hooks", "apache-magpie"})

#: Directories of a git directory that git writes into by name, following a
#: symbolic link it finds there: loose objects and packs, loose refs, the
#: reflogs it appends to, the reftable files of a repository whose
#: `extensions.refStorage` is `reftable`, recorded conflict resolutions, and
#: the state of a rebase, cherry-pick or revert. A link in them would make git,
#: running here outside the sandbox, write files wherever the link points.
LINK_FREE_DIRS = (
    "objects",
    "refs",
    "logs",
    "reftable",
    "rr-cache",
    "rebase-apply",
    "rebase-merge",
    "sequencer",
)


def _refuse_links_in_git_dir(git_dir: Path) -> None:
    """Refuse a link git could write through: at the top of ``git_dir``, or anywhere under `LINK_FREE_DIRS`.

    The files at the top are checked by what they are, not from a list of
    names: git writes many of them (`COMMIT_EDITMSG`, `index`, `HEAD`, …), and
    a newer git may write others. A hard link counts where git rewrites or
    appends to the file in place: at the top, and in the reflogs.
    """

    def refuse(path: str, what: str) -> None:
        raise GitRefused(
            f"{path!r} is a {what} link; git follows it when it writes to its git directory, "
            "which would put the data outside the repository. Replace it with a copy of what it points at "
            "and retry"
        )

    with os.scandir(git_dir) as entries:
        for entry in entries:
            if entry.name in LINKABLE_ENTRIES:
                continue
            if entry.is_symlink():
                refuse(entry.path, "symbolic")
            if entry.is_file(follow_symlinks=False) and os.lstat(entry.path).st_nlink > 1:
                refuse(entry.path, "hard")
    logs = str(git_dir / "logs") + os.sep
    pending = [str(git_dir / name) for name in LINK_FREE_DIRS if (git_dir / name).is_dir()]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.is_symlink():
                    refuse(entry.path, "symbolic")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                elif entry.path.startswith(logs) and os.lstat(entry.path).st_nlink > 1:
                    refuse(entry.path, "hard")


def _refuse_links(worktree: Worktree) -> None:
    """`_refuse_links_in_git_dir` for the main git directory and a linked worktree's own."""
    for directory in dict.fromkeys((worktree.checkout / ".git", worktree.git_dir)):
        _refuse_links_in_git_dir(directory)


def _check_config_in(git: Git, directory: Path) -> None:
    output = git.run(directory, "config", "--list", "--show-scope", "--name-only", "--includes", "-z")
    unsafe = sorted(
        {
            key
            for scope, key in parse_config_scopes(output)
            # `command` scope is this module's own `-c` pins; `GIT_CONFIG_*` is dropped.
            if scope in ("local", "worktree") and not SAFE_LOCAL_KEY.fullmatch(key.lower())
        }
    )
    if unsafe:
        raise GitRefused(
            f"the repository configuration of {str(directory)!r} sets {', '.join(unsafe)}; "
            "git runs outside the sandbox here, so only inert repository settings are accepted. "
            "Move those settings to your global git configuration, or remove them, and retry"
        )


def _has_local_changes(git: Git, worktree: Worktree) -> bool:
    """Whether ``worktree`` has uncommitted changes to tracked files.

    A submodule counts only when the commit it is at differs from the one
    recorded (``--ignore-submodules=dirty``): git never runs status inside it,
    under a configuration this module has not checked.
    """
    return bool(
        git.run(
            worktree.path, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=dirty"
        ).strip()
    )


def _refuse_pending_stash(git: Git, worktree: Worktree) -> None:
    """Refuse while an unfinished merge holds changes git set aside for it (``MERGE_AUTOSTASH``).

    They are uncommitted changes that `git status` does not show. Finishing the
    merge would write them into the working tree, and other commands drop them.
    """
    # `rev-parse` as well: a reftable repository has no file for the ref.
    if os.path.lexists(worktree.git_dir / "MERGE_AUTOSTASH") or git.ok(
        worktree.path, "rev-parse", "--verify", "--quiet", "MERGE_AUTOSTASH"
    ):
        raise GitRefused(
            f"{str(worktree.path)!r} has uncommitted changes that git set aside for an unfinished merge "
            "(MERGE_AUTOSTASH); finish or abort that merge yourself, which puts them back, and retry"
        )


def _refuse_local_changes(git: Git, policy: GitPolicy, worktree: Worktree) -> None:
    """Refuse a working tree with uncommitted changes to tracked files.

    `git status` skips a file whose index entry is marked assume-unchanged or
    skip-worktree, so a harness file with such a mark is compared here: one
    that differs from the index is a local change too. A marked file that is
    not on disk is a sparse checkout.
    """
    if _has_local_changes(git, worktree):
        raise GitRefused(f"{str(worktree.path)!r} has uncommitted changes; commit or set them aside first")
    _refuse_pending_stash(git, worktree)
    objects = _VerifiedObjects(git, worktree.path)
    for tag, mode, oid, _stage, path in _index_entries(git, worktree):
        if not (tag.islower() or tag == "S") or not is_harness_path(path, policy.harness_paths):
            continue
        if mode in _FILE_MODES and _holds(worktree, path, mode, objects.get(oid, "blob")) is False:
            raise GitRefused(
                f"{path!r} in {str(worktree.path)!r} has uncommitted changes that git status does not show: "
                "it is marked assume-unchanged or skip-worktree in the index. Clear the mark (git "
                "update-index --no-assume-unchanged --no-skip-worktree) and commit or set the change aside first"
            )


def resolve_commit(git: Git, directory: Path, commit: str, name: str) -> str:
    if not git.ok(directory, "cat-file", "-e", f"{commit}^{{commit}}"):
        raise GitRefused(f"{name} {commit} is not a commit in this repository")
    return commit


# --- operations ------------------------------------------------------------


@dataclass(frozen=True)
class GitOp:
    name: str
    params: tuple[str, ...]
    summary: str
    run: Callable[[Git, GitPolicy, dict[str, str], bool], str]


def _refuse_empty_branch(git: Git, worktree: Worktree, commit: str, local: str) -> None:
    """The agent-guard `empty-rebase` rule, for the push this dispatcher runs.

    Moving an existing branch to a commit with nothing over a default branch
    (a rebase that dropped every commit) closes the pull request it heads and
    revokes maintainers' push access to it. The bases are the remotes' default
    branches (`refs/remotes/*/HEAD`); with none known, nothing is refused, as
    in the guard. There is no override: closing a pull request is not a push.
    """
    heads = git.run(worktree.path, "for-each-ref", "--format=%(symref)", "refs/remotes/*/HEAD")
    for base in sorted({line for line in heads.splitlines() if line}):
        if git.run(worktree.path, "rev-list", "--count", f"{base}..{commit}").strip() == "0":
            raise GitRefused(
                f"{local!r} has no commits over {base.removeprefix('refs/remotes/')}; force-pushing it "
                "would empty the branch, which closes a pull request it heads. Check the rebase result"
            )


def push_branch(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Push a local branch's commit to the fork or upstream, with a lease on the expected SHA."""
    worktree = resolve_worktree(git, p["checkout"], policy, "checkout")
    check_repository_config(git, worktree)
    local = branch_name(git, worktree.path, p["branch"], "branch")
    remote_branch = branch_name(git, worktree.path, p["remote_branch"], "remote_branch")
    if is_protected(remote_branch, policy):
        raise GitRefused(f"{remote_branch!r} is a protected branch; no operation pushes to it")
    target = _param(p["target"], "target")
    if target == "fork":
        if policy.fork_repo is None:
            raise GitRefused("the policy names no [git] fork, so nothing may be pushed to one")
        repo = policy.fork_repo
    elif target == "upstream":
        if not any(fnmatch.fnmatchcase(remote_branch, glob) for glob in policy.upstream_push):
            raise GitRefused(
                f"{remote_branch!r} matches no [git] upstream_push glob "
                f"({', '.join(policy.upstream_push) or 'none declared'}), so it may not be pushed upstream"
            )
        repo = policy.upstream_repo
    else:
        raise GitRefused(f"target must be 'fork' or 'upstream', got {target!r}")
    expected = p["expected"]
    lease = "" if expected == "new" else sha(expected, "expected")
    if not git.ok(worktree.path, "show-ref", "--verify", "--quiet", f"refs/heads/{local}"):
        raise GitRefused(f"there is no local branch {local!r}")
    commit = git.run(worktree.path, "rev-parse", "--verify", f"refs/heads/{local}^{{commit}}").strip()
    if lease:
        _refuse_empty_branch(git, worktree, commit, local)
    args = [
        "push",
        # The pre-push checks run in the sandbox before this call (see the module
        # docstring): a hook here would run working-tree code outside it.
        "--no-verify",
        # Only the one ref: `push.followTags` would also publish reachable tags.
        "--no-follow-tags",
        "--porcelain",
        f"--force-with-lease=refs/heads/{remote_branch}:{lease}",
        policy.push_url(repo),
        f"{commit}:refs/heads/{remote_branch}",
    ]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    was = "created" if not lease else f"was {lease}"
    return f"pushed {commit} to {repo} {remote_branch} ({was})"


#: The merged pull requests `git-delete-fork-branch` reads, as a JSON list.
_MERGED_PRS_JQ = (
    "[.[] | select(.merged_at != null) | {number: .number, head_repo: .head.repo.full_name, "
    "head_ref: .head.ref, head_sha: .head.sha}]"
)


def delete_fork_branch(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Delete a branch on the user's fork once the pull request it headed has merged.

    The cleanup after a merge. Only the policy's fork, never a protected
    branch, and only a branch the forge reports as the head of a merged pull
    request against the upstream repository, at exactly ``expected``: a squash
    or rebase merge leaves no trace of the branch in the base's history, so the
    forge's word is the check. The deletion is leased on ``expected``, so a
    branch pushed to since the merge is never removed.
    """
    if policy.fork_repo is None:
        raise GitRefused("the policy names no [git] fork, so no branch can be deleted from one")
    worktree = resolve_worktree(git, p["checkout"], policy, "checkout")
    check_repository_config(git, worktree)
    branch = branch_name(git, worktree.path, p["branch"], "branch")
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; it is never deleted")
    expected = sha(p["expected"], "expected")
    fork_owner = policy.fork_repo.split("/", 1)[0]
    args = [
        "push",
        "--no-verify",
        "--porcelain",
        f"--force-with-lease=refs/heads/{branch}:{expected}",
        policy.push_url(policy.fork_repo),
        f":refs/heads/{branch}",
    ]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    argv = [
        "gh",
        "api",
        "--hostname",
        policy.host,
        "--method",
        "GET",
        f"repos/{policy.upstream_repo}/pulls",
        "-f",
        f"head={fork_owner}:{branch}",
        "-f",
        "state=closed",
        "-f",
        "per_page=100",
        "--jq",
        _MERGED_PRS_JQ,
    ]
    completed = git.gh_runner(argv, clean_env(), "")
    if completed.returncode != 0:
        raise GitFailed(argv, completed.returncode, completed.stderr or "", completed.stdout or "")
    try:
        merged = json.loads(completed.stdout)
    except json.JSONDecodeError:
        raise GitRefused("the forge's answer about merged pull requests is not JSON") from None
    matching = [
        pr
        for pr in (merged if isinstance(merged, list) else [])
        if isinstance(pr, dict)
        and str(pr.get("head_repo") or "").casefold() == policy.fork_repo.casefold()
        and pr.get("head_ref") == branch
        and pr.get("head_sha") == expected
    ]
    if not matching:
        raise GitRefused(
            f"no merged pull request against {policy.upstream_repo} had {policy.fork_repo} {branch} at "
            f"{expected} as its head; only a merged pull request's branch is deleted, at the commit that merged"
        )
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    return (
        f"deleted {policy.fork_repo} {branch} (was {expected}, head of merged #{matching[0].get('number')})"
    )


#: A pull request number, as GitHub assigns them.
_PR_NUMBER = re.compile(r"^[1-9][0-9]{0,9}$")

#: What `git-push-pr-head` reads about the pull request, as one JSON object.
_PR_HEAD_JQ = (
    "{state: .state, maintainer_can_modify: .maintainer_can_modify, base_repo: .base.repo.full_name, "
    "head_repo: .head.repo.full_name, head_ref: .head.ref, head_sha: .head.sha}"
)


def _pull_request_head(git: Git, policy: GitPolicy, number: str, jq: str = _PR_HEAD_JQ) -> dict[str, object]:
    """The head of upstream pull request ``number``, read from the forge, never from the caller."""
    argv = [
        "gh",
        "api",
        "--hostname",
        policy.host,
        f"repos/{policy.upstream_repo}/pulls/{number}",
        "--jq",
        jq,
    ]
    completed = git.gh_runner(argv, clean_env(), "")
    if completed.returncode != 0:
        raise GitFailed(argv, completed.returncode, completed.stderr or "", completed.stdout or "")
    try:
        head = json.loads(completed.stdout)
    except json.JSONDecodeError:
        raise GitRefused(f"pull request #{number}: the forge's answer is not JSON") from None
    if not isinstance(head, dict):
        raise GitRefused(f"pull request #{number}: the forge's answer is not an object")
    return head


#: Commits one `git-push-pr-head` may add on top of the pull request's head.
MAX_FIXUP_COMMITS = 10


def push_pr_head(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Fast-forward an open upstream pull request's head branch to a local branch's commit.

    The maintainer-fixup push, to a repository the policy does not name: the
    contributor's fork. Three things keep that destination bounded. The caller
    names it (``head_repo``, ``head_branch``), so the confirmation the user
    approves shows where the commits go, and the forge must report that same
    head for pull request ``number``: open, against the upstream repository,
    still at ``expected``, with maintainer edits allowed (or, on the upstream
    repository itself, an ``upstream_push`` branch). And only a fixup goes: at
    most `MAX_FIXUP_COMMITS` commits on top of ``expected``, none of them a
    merge, so no other local history can be carried along. The push is a
    fast-forward under a lease on ``expected``, so it adds commits to the
    contributor's branch and never rewrites or drops theirs.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    local = branch_name(git, worktree.path, p["branch"], "branch")
    number = _param(p["number"], "number")
    if not _PR_NUMBER.fullmatch(number):
        raise GitRefused(f"number must be a pull request number, got {number!r}")
    named_repo = _param(p["head_repo"], "head_repo")
    if not _REPO.fullmatch(named_repo):
        raise GitRefused(f"head_repo must be 'owner/name', got {named_repo!r}")
    named_branch = branch_name(git, worktree.path, p["head_branch"], "head_branch")
    expected = sha(p["expected"], "expected")
    if not git.ok(worktree.path, "show-ref", "--verify", "--quiet", f"refs/heads/{local}"):
        raise GitRefused(f"there is no local branch {local!r}")
    commit = git.run(worktree.path, "rev-parse", "--verify", f"refs/heads/{local}^{{commit}}").strip()
    resolve_commit(git, worktree.path, expected, "expected")
    if commit == expected:
        raise GitRefused(f"{local!r} is still at the pull request's head {expected}; commit the fixup first")
    if not git.ok(worktree.path, "merge-base", "--is-ancestor", expected, commit):
        raise GitRefused(
            f"{local!r} does not build on the pull request's head {expected}; a fixup adds commits on top "
            "of the contributor's and never rewrites them"
        )
    # One kind of merge may go along: upstream's pr_base merged in
    # (`git-merge-upstream`), its other parent on the pr_base fetched here.
    # Upstream's own commits are then public history, not part of the fixup.
    merges = git.run(worktree.path, "rev-list", "--merges", f"{expected}..{commit}").split()
    upstream_tip = _fetch_base(git, worktree, policy) if merges else None
    excluded = [f"^{upstream_tip}"] if upstream_tip else []
    for merge in merges:
        others = git.run(worktree.path, "rev-list", "--parents", "-n", "1", merge).split()[2:]
        if (
            not upstream_tip
            or len(others) != 1
            or not git.ok(worktree.path, "merge-base", "--is-ancestor", others[0], upstream_tip)
        ):
            raise GitRefused(
                f"{local!r} has a merge commit ({merge}) on top of the pull request's head that does not "
                f"merge {policy.upstream_repo} {policy.pr_base}; a fixup is plain commits, or upstream "
                "merged in, so no other branch's history goes with it"
            )
    added = git.run(worktree.path, "rev-list", "--count", f"{expected}..{commit}", *excluded).strip()
    if int(added) > MAX_FIXUP_COMMITS:
        raise GitRefused(
            f"{local!r} adds {added} commits on top of the pull request's head; a fixup adds at most "
            f"{MAX_FIXUP_COMMITS}"
        )

    head = _pull_request_head(git, policy, number)
    # GitHub repository names are case-insensitive; the forge answers in its own casing.
    if str(head.get("base_repo") or "").casefold() != policy.upstream_repo.casefold():
        raise GitRefused(f"pull request #{number} is not against {policy.upstream_repo}")
    if head.get("state") != "open":
        raise GitRefused(f"pull request #{number} is {head.get('state')!r}, not open")
    if head.get("head_sha") != expected:
        raise GitRefused(
            f"pull request #{number}'s head is now {head.get('head_sha')}, not {expected}; "
            "fetch it again and rebuild the fixup on it"
        )
    repo = head.get("head_repo")
    if not isinstance(repo, str) or not _REPO.fullmatch(repo):
        raise GitRefused(f"pull request #{number} has no head repository (was its fork deleted?)")
    remote_branch = branch_name(git, worktree.path, str(head.get("head_ref") or ""), "the head branch")
    if (repo.casefold(), remote_branch) != (named_repo.casefold(), named_branch):
        raise GitRefused(
            f"pull request #{number}'s head is {repo} {remote_branch}, not {named_repo} {named_branch}; "
            "name the head the forge reports"
        )
    if is_protected(remote_branch, policy):
        raise GitRefused(f"{remote_branch!r} is a protected branch; no operation pushes to it")
    if repo.casefold() == policy.upstream_repo.casefold():
        if not any(fnmatch.fnmatchcase(remote_branch, glob) for glob in policy.upstream_push):
            raise GitRefused(
                f"{remote_branch!r} matches no [git] upstream_push glob "
                f"({', '.join(policy.upstream_push) or 'none declared'}), so it may not be pushed upstream"
            )
    elif head.get("maintainer_can_modify") is not True:
        raise GitRefused(
            f"the author of pull request #{number} does not allow edits from maintainers, "
            f"so nothing may be pushed to {repo} {remote_branch}"
        )

    args = [
        "push",
        # The pre-push checks run in the sandbox before this call (see the module docstring).
        "--no-verify",
        "--no-follow-tags",
        "--porcelain",
        f"--force-with-lease=refs/heads/{remote_branch}:{expected}",
        policy.push_url(repo),
        f"{commit}:refs/heads/{remote_branch}",
    ]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    return f"pushed {commit} to {repo} {remote_branch}, the head of #{number} (was {expected})"


#: What `git-fast-forward-pr` reads about the pull request, as one JSON object.
_FF_PR_JQ = "{state: .state, base_repo: .base.repo.full_name, base_ref: .base.ref, head_sha: .head.sha}"
#: The required checks of a branch's active rules, one JSON object per line.
_REQUIRED_CHECKS_JQ = (
    '.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[] '
    "| {context: .context, integration_id: .integration_id}"
)
#: A commit's check runs, every run of each (not only the latest), one JSON object per line.
_CHECK_RUNS_JQ = (
    ".check_runs[] | {id: .id, name: .name, app_id: .app.id, status: .status, conclusion: .conclusion, "
    "started_at: .started_at}"
)
#: A commit's statuses, one JSON object per line.
_STATUSES_JQ = ".statuses[] | {id: .id, context: .context, state: .state, updated_at: .updated_at}"


def _forge_lines(git: Git, policy: GitPolicy, path: str, jq: str, what: str) -> list[dict[str, object]]:
    """The JSON objects, one per line, that ``jq`` makes of every page of `gh api <path>`."""
    argv = ["gh", "api", "--hostname", policy.host, "--paginate", path, "--jq", jq]
    completed = git.gh_runner(argv, clean_env(), "")
    if completed.returncode != 0:
        raise GitFailed(argv, completed.returncode, completed.stderr or "", completed.stdout or "")
    found: list[dict[str, object]] = []
    for line in (completed.stdout or "").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            raise GitRefused(f"the forge's answer about {what} is not JSON") from None
        if not isinstance(item, dict):
            raise GitRefused(f"the forge's answer about {what} is not a list of objects")
        found.append(item)
    return found


#: One result of a check on a commit: when, its id (to order results of the same moment), the
#: source it came from (an app's check runs, or the commit statuses), its name, and its verdict.
_Result = tuple[str, int, str, str, str]


def _check_results(runs: list[dict[str, object]], statuses: list[dict[str, object]]) -> list[_Result]:
    """The check runs and statuses of a commit as results: ``success``, ``pending`` or what else concluded."""
    results: list[_Result] = []
    for run in runs:
        status, conclusion = run.get("status"), run.get("conclusion")
        verdict = "pending" if status != "completed" else str(conclusion or "no conclusion")
        source = f"app {_int(run.get('app_id'))}"
        results.append(
            (str(run.get("started_at") or ""), _int(run.get("id")), source, str(run.get("name")), verdict)
        )
    for entry in statuses:
        state = str(entry.get("state") or "no state")
        results.append(
            (
                str(entry.get("updated_at") or ""),
                _int(entry.get("id")),
                "status",
                str(entry.get("context")),
                state,
            )
        )
    return results


def _required_verdict(context: str, integration_id: int | None, results: list[_Result]) -> str:
    """What a required check reports on a commit: ``success``, ``missing``, ``pending`` or another conclusion.

    GitHub matches a required check by name: a check run's ``name`` or a
    status's ``context``. A check the rule pins to an app (``integration_id``)
    counts only from that app's check runs, so no other app, workflow or
    status posting the same name stands in for it. An unpinned one needs a
    check run of that name, and must pass in every source that reports it
    (each app's check runs, and the commit statuses), so a green result from
    one never hides a red one from another. A status can only refuse: anyone
    who may write to the repository can post one, so a status alone never
    stands for a check that ran. Within a source a re-run is a new result
    under the same name, and the newest, by when it started, is the one that counts.
    """
    wanted = f"app {integration_id}" if integration_id is not None else None
    newest: dict[str, str] = {}
    for _, _, source, name, verdict in sorted(results):
        if name == context and (wanted is None or source == wanted):
            newest[source] = verdict
    failing = sorted(verdict for verdict in newest.values() if verdict != "success")
    if failing:
        return failing[0]
    if not any(source.startswith("app ") for source in newest):
        return "missing"
    return "success"


#: Classic branch protection's summary of a branch, as one JSON object (readable without admin rights).
_CLASSIC_PROTECTION_JQ = "{protected: .protected, required_status_checks: .protection.required_status_checks}"


def _app_id(value: object, context: object, where: str) -> int | None:
    """The app a required check is pinned to, or None for any; anything else refuses."""
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    raise GitRefused(f"the forge's answer about {where} pins {context!r} to no app id")


def _required_checks(git: Git, policy: GitPolicy, base: str) -> set[tuple[str, int | None]]:
    """The ``(context, app id or None)`` pairs ``base`` requires: its rulesets' and its classic protection's.

    The union of both, since GitHub enforces both. A branch the forge reports
    protected whose required-checks summary is missing or malformed refuses:
    a check that cannot be read cannot be checked.
    """
    upstream = policy.upstream_repo
    required: set[tuple[str, int | None]] = set()
    rules_of = f"the rules of {base}"
    for rule in _forge_lines(
        git, policy, f"repos/{upstream}/rules/branches/{base}", _REQUIRED_CHECKS_JQ, rules_of
    ):
        context = rule.get("context")
        if context:
            required.add((str(context), _app_id(rule.get("integration_id"), context, rules_of)))
    protection_of = f"the branch protection of {base}"
    branch = _forge_lines(
        git, policy, f"repos/{upstream}/branches/{base}", _CLASSIC_PROTECTION_JQ, protection_of
    )
    if len(branch) != 1:
        raise GitRefused(f"the forge's answer about {protection_of} is not one object")
    protected = branch[0].get("protected")
    if not isinstance(protected, bool):
        raise GitRefused(
            f"the forge's answer about {protection_of} does not say whether {base} is protected; "
            "refusing what cannot be checked"
        )
    if not protected:
        return required
    summary = branch[0].get("required_status_checks")
    contexts = summary.get("contexts") if isinstance(summary, dict) else None
    checks = summary.get("checks", []) if isinstance(summary, dict) else None
    if not isinstance(contexts, list) or not isinstance(checks, list):
        raise GitRefused(
            f"{upstream} {base} is protected, but the forge's answer about {protection_of} does not list "
            "its required checks; refusing what cannot be checked"
        )
    # `checks` says which app each one comes from; `contexts` names them all again, pinned or not.
    pinned: set[str] = set()
    for check in checks:
        context = check.get("context") if isinstance(check, dict) else None
        if not isinstance(context, str) or not context:
            raise GitRefused(f"the forge's answer about {protection_of} lists a check with no name")
        required.add((context, _app_id(check.get("app_id"), context, protection_of)))
        pinned.add(context)
    for context in contexts:
        if not isinstance(context, str) or not context:
            raise GitRefused(f"the forge's answer about {protection_of} lists a check with no name")
        if context not in pinned:
            required.add((context, None))
    return required


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


#: Paths that decide what the forge's required checks run and how a branch is protected:
#: workflows, the local composite actions they run, and the ASF repository settings.
GATE_PATHS = (".github/workflows", ".github/actions", ".asf.yaml")
#: The required status that holds the merge button on a pull request which must land by
#: fast-forward. It stays pending for as long as that pull request is open, and the operation
#: it asks for is this one, so `git-fast-forward-pr` does not wait for it.
FAST_FORWARD_ONLY = "fast-forward-only"
#: Commits `git-fast-forward-pr` lands at once, at most.
MAX_LANDING = 1000
#: The line `git cherry-pick -x` ends a message with, naming the commit picked.
_PICKED_FROM = re.compile(r"^\(cherry picked from commit ([0-9a-f]{40}|[0-9a-f]{64})\)$", re.MULTILINE)


def _is_gate_path(path: str) -> bool:
    """Whether ``path`` is, is inside, or is a directory on the way to a `GATE_PATHS` entry."""
    return any(path == g or path.startswith(f"{g}/") or g.startswith(f"{path}/") for g in GATE_PATHS)


def _gate_entries(objects: _VerifiedObjects, commit: str, extra: Sequence[str]) -> dict[str, tuple[str, str]]:
    """``commit``'s entries at `GATE_PATHS` and at every harness path, walked through verified trees.

    ``extra`` are the policy's `harness_paths`. Harness paths count at any
    depth, so the whole tree is walked, as `harness_entries` walks it.
    """
    return objects.entries(commit, lambda path: _is_gate_path(path) or is_harness_path(path, extra))


def _check_landing(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    objects: _VerifiedObjects,
    base: str,
    tip: str,
    expected: str,
    between: Sequence[str],
    *,
    fetch: bool,
) -> None:
    """Refuse to fast-forward ``base`` from ``tip`` to ``expected`` unless what lands came through vetted operations.

    A committer's push skips review, and `fast_forward_bases` admits any open
    pull request against the branch, so the commits themselves must show
    where they came from. They are read from ``expected`` back to ``tip``
    through re-hashed parent links, and must be a linear series (the branch
    keeps a linear history) that is the one git lists (``between``). Each
    must carry a good signature (``%G?`` is ``G``) from a key the user trusts,
    their gpg keyring or `gpg.ssh.allowedSignersFile`, checked as
    `require_signed` checks a replay: `git-backport-pick` and `git-commit`
    sign what they write, so a commit the agent made in the sandbox, or one
    pushed to the pull request by someone whose key the user does not trust,
    does not. A user who does not sign has nothing to prove this with, so the
    operation refuses.

    The required checks run the workflow definitions (and local actions) of
    ``expected`` itself, and `.asf.yaml` sets the branch's protection, so a
    commit changing `GATE_PATHS` could make them pass. A harness file is no
    better: `git-commit` signs whatever the agent staged, and a harness file
    on such a branch's tip is then written outside the sandbox
    (`_on_release_line`). A commit changing either is refused unless it is a
    `git cherry-pick -x` of a plain commit reached from the upstream
    ``pr_base`` through re-hashed parent links, whose change to those paths
    (each path's entry before and after) is the very same. Without ``fetch``
    (a dry run), a ``pr_base`` commit not yet in the repository skips that
    comparison; the real call makes it.
    """
    commits: list[str] = []
    at = expected
    while at != tip:
        if len(commits) >= MAX_LANDING:
            raise GitRefused(
                f"{expected} is more than {MAX_LANDING} commits ahead of {tip}; land it in parts"
            )
        parents = objects.parents(at)
        if len(parents) != 1:
            raise GitRefused(
                f"{at} is {'a merge' if parents else 'a root'} commit; a fast-forward of {base} lands a "
                "linear series of commits only"
            )
        commits.append(at)
        at = parents[0]
    if sorted(commits) != sorted(between):
        raise GitRefused(
            f"git and the re-hashed objects disagree on the commits between {tip} and {expected}; "
            "the repository's history has been tampered with"
        )
    if not git.signs_commits(worktree.path):
        raise GitRefused(
            "the fast-forward needs signed commits to prove the content came through vetted operations "
            "(git-backport-pick and git-commit sign what they write), and your git configuration does not "
            "sign commits; turn commit signing on, rebuild the branch through those operations, and retry"
        )
    require_signed(git, worktree, [expected, f"^{tip}"], "fast-forward", lands=True)

    upstream: list[str | None] = []
    for commit in reversed(commits):
        extra = policy.harness_paths
        before = _gate_entries(objects, objects.parents(commit)[0], extra)
        after = _gate_entries(objects, commit, extra)
        changed = _changed_harness(before, after)
        if not changed:
            continue
        shown = ", ".join(changed[:10]) + (" …" if len(changed) > 10 else "")
        refusal = (
            f"{commit} changes {shown}, which decide what the required checks of {base} run, how it is "
            "protected, or what steers the agent harness; such a change must land on the line through its "
            f"own reviewed pull request first, unless it is a git-backport-pick of an upstream {policy.pr_base} "
            "commit making the same change"
        )
        origins = _PICKED_FROM.findall(objects.message(commit))
        if not origins:
            raise GitRefused(refusal)
        origin = origins[-1]
        if not upstream:
            upstream.append(_upstream_base(git, policy, worktree, fetch=fetch))
        if upstream[0] is None:
            continue
        try:
            if not git.ok(worktree.path, "cat-file", "-e", f"{origin}^{{commit}}"):
                raise GitRefused(f"{origin} is not in the repository")
            _require_on_base(git, worktree, policy, origin, upstream[0], "pick", what="its origin")
        except GitRefused as exc:
            raise GitRefused(f"{refusal} ({exc})") from None
        origin_parents = objects.parents(origin)
        if len(origin_parents) != 1:
            raise GitRefused(f"{refusal} ({origin} is not a plain commit)")
        was, now = _gate_entries(objects, origin_parents[0], extra), _gate_entries(objects, origin, extra)
        paths = set(changed) | set(_changed_harness(was, now))
        if any((before.get(path), after.get(path)) != (was.get(path), now.get(path)) for path in paths):
            raise GitRefused(f"{refusal} ({origin} changes them differently)")


def fast_forward_pr(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Land upstream pull request ``number`` by fast-forwarding its base branch to its head, ``expected``.

    For a release test branch (``[git] fast_forward_bases``) built by
    cherry-picking: each pick keeps its identity, which a merge button would
    not. A committer's own push is not held by the branch's required checks,
    so this operation holds it instead: every required check of the base,
    across its active rulesets and its classic branch protection, must report
    success on exactly ``expected``, except `FAST_FORWARD_ONLY`, which only
    holds the merge button. The forge must report the pull request
    open against upstream, at ``expected``, and the base's tip as upstream
    reports it now (never a local ref) must be an ancestor of ``expected``.

    The committer's push skips review too, so what lands must be shown to
    have come through vetted operations: the commits between the base's tip
    and ``expected``, a linear series read through re-hashed objects, must
    each carry a good signature from a key the user trusts (their keyring or
    allowed-signers file), which `git-backport-pick` and `git-commit` put
    there (`_check_landing`). The required checks run the head's own
    workflow definitions, so a commit there that changes them, or a harness
    file, is
    refused unless it is a verified pick of the same upstream change. The
    push is a plain one, never forced, so the forge itself refuses anything
    but a fast-forward.
    """
    worktree = resolve_worktree(git, p["checkout"], policy, "checkout")
    check_repository_config(git, worktree)
    number = _param(p["number"], "number")
    if not _PR_NUMBER.fullmatch(number):
        raise GitRefused(f"number must be a pull request number, got {number!r}")
    expected = sha(p["expected"], "expected")
    if not policy.fast_forward_bases:
        raise GitRefused(
            "the policy declares no [git] fast_forward_bases, so no branch may be fast-forwarded"
        )

    head = _pull_request_head(git, policy, number, _FF_PR_JQ)
    # GitHub repository names are case-insensitive; the forge answers in its own casing.
    if str(head.get("base_repo") or "").casefold() != policy.upstream_repo.casefold():
        raise GitRefused(f"pull request #{number} is not against {policy.upstream_repo}")
    if head.get("state") != "open":
        raise GitRefused(f"pull request #{number} is {head.get('state')!r}, not open")
    if head.get("head_sha") != expected:
        raise GitRefused(f"pull request #{number}'s head is now {head.get('head_sha')}, not {expected}")
    base = branch_name(git, worktree.path, str(head.get("base_ref") or ""), "the base branch")
    if not any(fnmatch.fnmatchcase(base, glob) for glob in policy.fast_forward_bases):
        raise GitRefused(
            f"pull request #{number} is against {base!r}, which matches no [git] fast_forward_bases glob "
            f"({', '.join(policy.fast_forward_bases)})"
        )
    resolve_commit(git, worktree.path, expected, "expected")

    tip = _upstream_tip(git, policy, worktree, base, fetch=not dry_run)
    if tip == expected:
        raise GitRefused(f"{policy.upstream_repo} {base} is already at {expected}")
    if tip is not None:
        refusal = (
            f"{policy.upstream_repo} {base} is now at {tip}, which is not an ancestor of {expected}: "
            "the base moved; rebuild the branch on it"
        )
        if not git.ok(worktree.path, "merge-base", "--is-ancestor", tip, expected):
            raise GitRefused(refusal)
        between = git.run(worktree.path, "rev-list", expected, f"^{tip}").split()
        objects = _VerifiedObjects(git, worktree.path)
        if not objects.is_ancestor(tip, expected, between):
            raise GitRefused(f"{refusal}; the repository's history has been tampered with")
        _check_landing(git, policy, worktree, objects, base, tip, expected, between, fetch=not dry_run)

    upstream = policy.upstream_repo
    required = _required_checks(git, policy, base) - {(FAST_FORWARD_ONLY, None)}
    if not required:
        raise GitRefused(
            f"{upstream} {base} has no required checks in its active rules or branch protection; this "
            "operation lands only what the branch's required checks passed"
        )
    runs = _forge_lines(
        git,
        policy,
        f"repos/{upstream}/commits/{expected}/check-runs?filter=all&per_page=100",
        _CHECK_RUNS_JQ,
        f"the check runs of {expected}",
    )
    statuses = _forge_lines(
        git,
        policy,
        f"repos/{upstream}/commits/{expected}/status",
        _STATUSES_JQ,
        f"the statuses of {expected}",
    )
    results = _check_results(runs, statuses)
    offending: dict[str, set[str]] = {}
    for context, integration_id in required:
        verdict = _required_verdict(context, integration_id, results)
        if verdict != "success":
            offending.setdefault(verdict, set()).add(context)
    if offending:
        listed = "; ".join(
            f"{verdict}: {', '.join(sorted(names))}" for verdict, names in sorted(offending.items())
        )
        advice = ""
        if offending.keys() & {"neutral", "skipped"}:
            advice = (
                ". GitHub counts a neutral or skipped check as passing, but this operation lands only a "
                "success: re-run the check, or fix the gate job so that it reports success"
            )
        raise GitRefused(
            f"the required checks of {upstream} {base} are not all green on {expected} ({listed}){advice}"
        )

    args = [
        "push",
        # The pre-push checks run in the sandbox before this call (see the module docstring).
        "--no-verify",
        "--no-follow-tags",
        "--porcelain",
        policy.push_url(upstream),
        f"{expected}:refs/heads/{base}",
    ]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    return f"fast-forwarded {upstream} {base} from {tip} to {expected}, the head of #{number}"


def _refuse_moved_tip(git: Git, worktree: Worktree, branch: str, tip: str, when: str) -> None:
    """Refuse unless ``branch`` is still checked out in ``worktree`` at ``tip``."""
    now = git.run(worktree.path, "symbolic-ref", "--quiet", "HEAD").strip()
    head = git.run(worktree.path, "rev-parse", "HEAD").strip()
    if now != f"refs/heads/{branch}" or head != tip:
        raise GitRefused(
            f"{worktree.path} moved from {branch} at {tip} to {now or 'a detached HEAD'} at {head} {when}"
        )


def worktree_sync(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Move a clean worktree's branch to a commit (``reset --keep``).

    A linked worktree moves to any commit whose harness files pass the check.
    The main checkout only fast-forwards its ``pr_base`` to a commit in
    upstream's history: it holds the policy every worktree acts on, so what it
    checks out is upstream's, and a policy the move changes stays unapproved
    until the user approves it again.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    commit = resolve_commit(git, worktree.path, sha(p["commit"], "commit"), "commit")
    branch = current_branch(git, worktree)
    if not worktree.linked and branch != policy.pr_base:
        raise GitRefused(
            f"the main checkout is on {branch!r}; worktree-sync moves it only on {policy.pr_base!r}, "
            "to bring it up to date with upstream"
        )
    _refuse_local_changes(git, policy, worktree)
    previous = git.run(worktree.path, "rev-parse", "HEAD").strip()
    if not worktree.linked and not git.ok(worktree.path, "merge-base", "--is-ancestor", previous, commit):
        raise GitRefused(
            f"{commit} is not ahead of the main checkout's {policy.pr_base} ({previous}); "
            "worktree-sync only fast-forwards the main checkout, so no commit of its own is dropped"
        )
    args = ["reset", "--keep", commit]
    # The reset writes the commit's harness files outside the sandbox: they must
    # be the ones on disk now, or upstream's where the commit left it.
    objects = _VerifiedObjects(git, worktree.path)
    if not worktree.linked:
        fork_point = _fork_point(git, policy, worktree, objects, commit, commit, fetch=not dry_run)
        if fork_point is None:
            return " ".join(git.argv(worktree.path, *args)) + f"  # after fetching {policy.pr_base}"
        if fork_point != commit:
            raise GitRefused(
                f"{commit} is not in upstream {policy.pr_base}'s history; the main checkout moves "
                "only to upstream's commits"
            )
    current = objects.harness_entries(previous, policy.harness_paths)
    found = _harness_from_upstream(
        git,
        policy,
        worktree,
        objects,
        commit,
        commit,
        "move a worktree to it",
        fetch=not dry_run,
        known=current,
    )
    if found is None:
        return " ".join(git.argv(worktree.path, *args)) + f"  # after fetching {policy.pr_base}"
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree, [commit])
    # The upstream checks above took network round trips: the branch must still
    # be the one checked out, at the commit the checks started from.
    _refuse_moved_tip(git, worktree, branch, previous, "while it was checked; look at it again")
    git.run(worktree.path, *args)
    # `reset --keep` takes no expected tip: if the branch moved in the last
    # instant, say where it was, and leave putting it back to the user.
    before = git.run(worktree.path, "rev-parse", "--verify", "--quiet", "ORIG_HEAD").strip()
    if before != previous:
        raise GitRefused(
            f"{branch} in {worktree.path} moved to {before} just before the reset, which then moved it to "
            f"{commit}; check it by hand before running anything there"
        )
    note = _verify_harness_written(
        git, policy, worktree, found, objects, f"moved {branch} in {worktree.path} to {commit}"
    )
    policy_path = policy_source.DEFAULT_RELATIVE_PATH.as_posix()
    if not worktree.linked and policy_path in _changed_harness(current, found):
        note += (
            f"; {policy_path} changed, so the operations refuse to act until you approve it "
            "again (vetted-op-approve)"
        )
    return f"moved {branch} in {worktree.path} from {previous} to {commit}{note}"


#: A replayed change stays on the path its commit names: the harness checks
#: compare paths, and git would otherwise follow a file to where it was renamed.
RENAME_CONFIG = (
    "merge.renames=false",
    "merge.directoryRenames=false",
)

#: Pinned on a cherry-pick on top of `PINNED_CONFIG`: no recorded conflict
#: resolution is replayed (`rerere` would write content no check passed), and
#: no editor is started.
CHERRY_PICK_CONFIG = (
    "rerere.enabled=false",
    "rerere.autoUpdate=false",
    "core.editor=false",
    "sequence.editor=false",
)


def _signing_pin(signs: bool) -> list[str]:
    """The ``-c commit.gpgSign=...`` pin that makes a command sign, or not, as ``signs`` says."""
    return ["-c", f"commit.gpgSign={'true' if signs else 'false'}"]


def require_signed(
    git: Git, worktree: Worktree, revisions: str | Sequence[str], operation: str, *, lands: bool = False
) -> list[str]:
    """Refuse to re-sign a commit that does not already carry the user's good signature.

    An operation that replays commits (a rebase, a cherry-pick, a merge) signs
    what it writes with the user's key, outside the sandbox. Inside it, the
    agent can make commits of its own, unsigned and with content the sandboxed
    checks never saw; replaying those here would put the user's signature on
    them. So when the user signs commits, every replayed commit must already
    verify (``%G?`` is ``G``) against their global configuration: one made
    through `git-commit`, or one they signed themselves. Verifying runs here,
    outside the sandbox, because the allowed-signers file and keyring are
    out of its reach. When the user does not sign, nothing is signed here
    either, and there is no signature to protect.

    Whether commits are signed is read in the repository, as the replaying
    command reads it (its own ``commit.gpgSign`` and a matching ``includeIf``
    section count). Returns the ``-c commit.gpgSign=...`` pin for that command,
    so the setting it acts on is the one checked here. With ``lands`` the
    commits are pushed as they are, not signed again (`git-fast-forward-pr`),
    and the refusal says so.
    """
    signs = git.signs_commits(worktree.path)
    pin = _signing_pin(signs)
    if not signs:
        return pin
    spec = [revisions] if isinstance(revisions, str) else list(revisions)
    output = git.run(worktree.path, "log", "--format=%H %G?", *spec)
    unsigned = [fields[0] for fields in (line.split() for line in output.splitlines()) if fields[1:] != ["G"]]
    if unsigned:
        shown = ", ".join(unsigned[:10]) + (" …" if len(unsigned) > 10 else "")
        if lands:
            raise GitRefused(
                f"the {operation} would land commits that carry no good signature from a key you trust (your gpg "
                f"keyring or gpg.ssh.allowedSignersFile): {shown}. Commits made through git-backport-pick or "
                "git-commit, which sign them, show that they came through vetted operations; rebuild the branch "
                "through those operations and retry"
            )
        raise GitRefused(
            f"the {operation} would sign commits that carry no good signature of yours: {shown}. Commit through "
            "git-commit, or sign those commits yourself, and retry. Signatures are checked against your global "
            "gpg configuration (for ssh signing, gpg.ssh.allowedSignersFile)"
        )
    return pin


def _fetch_base(git: Git, worktree: Worktree, policy: GitPolicy) -> str:
    """Fetch the policy's ``pr_base`` from the upstream URL and return the commit it fetched.

    The commit comes from this fetch's own output, not from the remote-tracking
    ref afterwards: that ref is in the repository, which a sandboxed `git fetch`
    from a URL the repository configures can also write.
    """
    ref = f"refs/remotes/{policy.upstream_remote}/{policy.pr_base}"
    output = git.run(
        worktree.path,
        "fetch",
        "--porcelain",
        # Without it an up-to-date ref is left out of the porcelain output.
        "--verbose",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-write-fetch-head",
        policy.push_url(policy.upstream_repo),
        f"+refs/heads/{policy.pr_base}:{ref}",
    )
    # `<flag> <old> <new> <ref>`, where the flag is one character and a
    # fast-forward's is a space, so the columns are found by position;
    # `!` is a rejected update, which fetched nothing into the ref.
    for line in output.splitlines():
        flag, gap, fields = line[:1], line[1:2], line[2:].split()
        if flag in ("", "!") or gap != " " or len(fields) != 3:
            continue
        if fields[2] == ref and _SHA.fullmatch(fields[1]):
            return fields[1]
    raise GitRefused(f"fetching {policy.upstream_repo} {policy.pr_base} reported no commit for {ref}")


def _require_on_base(
    git: Git, worktree: Worktree, policy: GitPolicy, onto: str, base: str, verb: str, what: str = "onto"
) -> None:
    """Refuse an ``onto`` that is not on the upstream ``base`` just fetched; ``what`` names it.

    Git answers first; then ``onto`` must also be reached from ``base`` through
    parent links read with `_VerifiedObjects`, as `git-switch` reads them. Git
    does not re-hash what it reads, and the fetch keeps a commit the
    repository already holds, so a forged object stored under the upstream
    commit's name could otherwise make any commit look like upstream's.
    """
    refusal = (
        f"{what} {onto} is not on {policy.upstream_repo} {policy.pr_base} (fetched just now at {base}); "
        f"{verb} a commit of {policy.pr_base}"
    )
    if not git.ok(worktree.path, "merge-base", "--is-ancestor", onto, base):
        raise GitRefused(refusal)
    between = git.run(worktree.path, "rev-list", base, f"^{onto}").split()
    if not _VerifiedObjects(git, worktree.path).is_ancestor(onto, base, between):
        raise GitRefused(f"{refusal}; the repository's history has been tampered with")


def _undo_stopped(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    branch: str,
    tip: str,
    command: str,
    harness: dict[str, tuple[str, str]],
    objects: _VerifiedObjects,
) -> str:
    """End a ``command`` that stopped on a conflict and go back to ``tip``; return what to tell the user.

    ``--abort`` would check out the commit named in the git directory, or the
    one the branch is at by then, and nothing checked those: this goes back to
    ``tip``, which was checked. It does so on a detached HEAD, so a branch that
    has moved stays where it is.

    The reset writes ``tip``'s harness files from an object store git does not
    re-hash, so they are compared with ``harness``, ``tip``'s verified entries.
    """
    where = str(worktree.path)

    def moved() -> str | None:
        ref = git._call(worktree.path, "rev-parse", "--verify", f"refs/heads/{branch}")[1].stdout or ""
        return None if ref.strip() == tip else ref.strip() or "no commit"

    if at := moved():
        return (
            f"{branch} moved to {at}, so the {command} was not undone; {where!r} is mid-{command}, check it "
            "by hand before running anything there"
        )
    for args in (
        [command, "--quit"],
        ["update-ref", "--no-deref", "HEAD", tip],
        ["reset", "--hard", tip],
        ["symbolic-ref", "HEAD", f"refs/heads/{branch}"],
    ):
        if git._call(worktree.path, *args)[1].returncode != 0:
            return f"`git {' '.join(args)}` failed too; check {where!r} by hand before running anything there"
    try:
        note = _verify_harness_written(git, policy, worktree, harness, objects, f"the {command} was aborted")
    except GitRefused as exc:
        return str(exc)
    if at := moved():
        return (
            f"the {command} was aborted, but {branch} moved to {at} meanwhile; the files are those of {tip}, "
            f"check the branch by hand before running anything there{note}"
        )
    return f"the {command} was aborted and {branch} is still at {tip}{note}"


def _conflicting_paths(git: Git, worktree: Worktree) -> list[str]:
    """The unmerged paths, from the index alone: comparing the working tree would enter a submodule."""
    records = (git._call(worktree.path, "ls-files", "--unmerged", "-z")[1].stdout or "").split("\0")
    return list(dict.fromkeys(record.partition("\t")[2] for record in records if record))


def _merge_tree_args(ours: str, theirs: str, *options: str) -> list[str]:
    """The command that merges two commits in the object store; it touches no branch, index or file."""
    return ["merge-tree", "--write-tree", "--no-messages", "--name-only", "-z", *options, ours, theirs]


def _merged_tree(git: Git, worktree: Worktree, args: Sequence[str], state: str) -> str:
    """Run a `_merge_tree_args` command and return the tree; a conflict names the paths and says ``state``."""
    argv, completed = git._call(worktree.path, *args)
    tree, *paths = [field for field in (completed.stdout or "").split("\0") if field] or [""]
    if completed.returncode != 0 or not _SHA.fullmatch(tree):
        shown = ", ".join(paths[:20]) + (" …" if len(paths) > 20 else "") if paths else "none reported"
        raise GitFailed(
            argv,
            completed.returncode,
            f"{completed.stderr or ''}conflicting paths: {shown}; {state}. Resolve the conflict in the "
            "sandbox and commit it with git-commit\n",
        )
    return tree


def _sign_option(signing: Sequence[str]) -> str:
    """`commit-tree` signs only when told to; ``signing`` is the pin `require_signed` settled on."""
    return "-S" if signing[-1].endswith("=true") else "--no-gpg-sign"


_AUTHOR = re.compile(rb"([^\0<>]*?) ?<([^\0<>]*)> ([0-9]+ [+-][0-9]+)")


def _authored(objects: _VerifiedObjects, commit: str) -> tuple[bytes, bytes, bytes]:
    """The author line, the encoding (empty when none is named) and the message of ``commit``, as stored."""
    head, _, message = objects.get(commit, "commit").partition(b"\n\n")
    fields = dict(line.partition(b" ")[::2] for line in reversed(head.split(b"\n")))
    return fields.get(b"author", b""), fields.get(b"encoding", b""), message


def _commit_again(
    git: Git, worktree: Worktree, objects: _VerifiedObjects, commit: str, tree: str, parent: str, sign: str
) -> str:
    """Commit ``tree`` on ``parent`` with the author, date, encoding and message of ``commit``."""
    original = _authored(objects, commit)
    author, encoding, message = original
    ident = _AUTHOR.fullmatch(author)
    if ident is None:
        raise GitRefused(f"the author line of {commit} cannot be read; nothing was changed")
    name, email, date = (os.fsdecode(part) for part in ident.groups())
    made = git.run_bytes(
        worktree.path,
        "-c",
        f"i18n.commitEncoding={os.fsdecode(encoding) or 'UTF-8'}",
        "commit-tree",
        sign,
        "-p",
        parent,
        tree,
        stdin=message,
        env={"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": f"@{date}"},
    )
    new = made.decode("ascii", "replace").strip()
    # Git tidies a name, and converts a message that is not UTF-8 and names no other encoding.
    if _authored(objects, new) != original:
        raise GitRefused(
            f"git would not keep the author, encoding or message of {commit} as they are; nothing was "
            "changed. Write that commit again in the sandbox, commit it with git-commit, and retry"
        )
    return new


def _move_branch(git: Git, worktree: Worktree, branch: str, old: str, new: str, reason: str) -> None:
    """Move the checked-out ``branch`` from ``old`` to ``new``, then the index and the working tree.

    The branch moves only if it is still at ``old``, and before any file is
    written. If the files cannot be updated it goes back.
    """
    ref = f"refs/heads/{branch}"
    moved = git._call(worktree.path, "update-ref", "-m", reason, ref, new, old)[1]
    if moved.returncode != 0:
        _refuse_moved_tip(git, worktree, branch, old, "just before it was updated; look at it again")
        raise GitRefused(
            f"{branch!r} could not be moved from {old} to {new}: {(moved.stderr or '').strip()}; nothing was changed"
        )
    argv, updated = git._call(worktree.path, "read-tree", "-m", "-u", old, new)
    if updated.returncode != 0:
        back = git._call(worktree.path, "update-ref", "-m", f"undo {reason}", ref, old, new)[1]
        if back.returncode != 0:
            state = f"{branch} could not be put back at {old}; check it by hand before running anything there"
        elif _has_local_changes(git, worktree):
            state = f"{branch} is back at {old}, but some files were written; check them with git status"
        else:
            state = f"{branch} is still at {old} and no file was changed"
        raise GitFailed(argv, updated.returncode, f"{updated.stderr or ''}{state}\n", updated.stdout or "")
    now = git.run(worktree.path, "symbolic-ref", "--quiet", "HEAD").strip()
    at = git.run(worktree.path, "rev-parse", "--verify", ref).strip()
    if now != ref or at != new:
        raise GitRefused(
            f"{branch!r} was moved to {new}, but {worktree.path} is now on {now or 'a detached HEAD'} and "
            f"{branch!r} at {at}; check it by hand before running anything there"
        )


def rebase_onto(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Rebase a clean topic branch onto an upstream commit; on a conflict, stop and report it.

    The rebase re-creates each commit, so it signs them per the user's global
    configuration, which the sandbox cannot reach. Nothing in it is decided by
    hand: git replays each commit already on the branch onto a commit of the
    upstream ``pr_base`` (fetched here, from the policy's URL), merging the
    two sides only where that needs no decision. A conflict is never resolved
    out here; the branch is left where it was, and the conflicting paths are
    named, to be resolved in the sandbox and committed through `git-commit`.

    `git rebase` itself does not run: it keeps its list of steps in the git
    directory and reads it back. Each commit is merged (``git merge-tree``) and
    committed (``git commit-tree``) in the object store instead, and the branch,
    the index and the files change once, after the last one. A conflict before
    that leaves all of them untouched.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    onto = sha(p["onto"], "onto")
    expected = sha(p["expected"], "expected")
    branch = current_branch(git, worktree)
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; only a topic branch is rebased")
    previous = git.run(worktree.path, "rev-parse", "HEAD").strip()
    if previous != expected:
        raise GitRefused(
            f"{branch!r} is at {previous}, not the expected {expected}; it moved since the rebase was "
            "approved, so look at it again"
        )
    _refuse_local_changes(git, policy, worktree)
    elsewhere = _checked_out_elsewhere(git, worktree, branch)
    if elsewhere:
        raise GitRefused(
            f"{branch!r} is also checked out in {elsewhere}; its files there would be left behind"
        )
    pins = [arg for pin in RENAME_CONFIG for arg in ("-c", pin)]
    if dry_run:
        shown = [*pins, *_merge_tree_args(onto, "<commit>", "--merge-base=<commit>^")]
        return (
            " ".join(git.argv(worktree.path, *shown))
            + f"  # and commit-tree, to rebase each <commit> of {onto}..{previous}, oldest first"
        )
    base = _fetch_base(git, worktree, policy)
    resolve_commit(git, worktree.path, onto, "onto")
    _require_on_base(git, worktree, policy, onto, base, "rebase onto")
    if git.ok(worktree.path, "merge-base", "--is-ancestor", onto, previous):
        return f"{branch} in {worktree.path} already contains {onto}; nothing to rebase"
    if git.run(worktree.path, "rev-list", "--count", f"{onto}..{previous}").strip() == "0":
        raise GitRefused(f"{branch!r} has no commits over {onto}; a rebase would leave it empty")
    if git.run(worktree.path, "rev-list", "--merges", "--count", f"{onto}..{previous}").strip() != "0":
        raise GitRefused(
            f"{branch!r} has merge commits over {onto}; a rebase would flatten them and could drop what "
            "they resolved. Rebase it in the sandbox instead"
        )
    replayed = git.run(worktree.path, "rev-list", f"{onto}..{previous}").split()
    # None of the replayed commits may change a harness file, not even one that a
    # later commit changes back, so the result carries upstream's (`onto`'s).
    objects = _VerifiedObjects(git, worktree.path)
    objects.read(replayed)
    own: set[str] = set()
    for commit in replayed:
        parents = objects.parents(commit)
        if len(parents) != 1:
            raise GitRefused(f"{commit} has {len(parents)} parents; only plain commits are replayed")
        own.update(
            _changed_harness(
                objects.harness_entries(parents[0], policy.harness_paths),
                objects.harness_entries(commit, policy.harness_paths),
            )
        )
    _refuse_harness_changes(sorted(own), repr(branch), "rebase it")
    harness = objects.harness_entries(onto, policy.harness_paths)
    # The branch's own are read too: other content stored under their names is refused.
    own_harness = objects.harness_entries(previous, policy.harness_paths)
    objects.read([oid for mode, oid in (*harness.values(), *own_harness.values()) if mode in _FILE_MODES])
    check_repository_config(git, worktree, [onto, *replayed])
    # After the last configuration check; verifying runs with the user's own
    # signing settings pinned (`Git.signing_pins`).
    signing = require_signed(git, worktree, f"{onto}..{previous}", "rebase")
    # The checks above took time (a fetch, signatures): nothing is written if the branch moved.
    _refuse_moved_tip(git, worktree, branch, previous, "while it was checked; look at it again")
    _refuse_links(worktree)
    # A commit whose change upstream already has is left out, as `git rebase` does.
    marked = git.run(worktree.path, "rev-list", "--cherry-mark", "--right-only", f"{onto}...{previous}")
    upstreamed = {line[1:] for line in marked.split() if line.startswith("=")}
    rebased, count = onto, 0
    for commit in reversed(replayed):
        parent = objects.parents(commit)[0]
        empty = objects.tree(commit) == objects.tree(parent)
        if commit in upstreamed and not empty:
            continue
        merge = [*pins, *_merge_tree_args(rebased, commit, f"--merge-base={parent}")]
        state = f"{commit} does not apply there, nothing was changed and {branch} is still at {previous}"
        tree = _merged_tree(git, worktree, merge, state)
        # Dropped when nothing is left of its change; a commit that was empty from the start is kept.
        if tree == objects.tree(rebased) and not empty:
            continue
        rebased = _commit_again(git, worktree, objects, commit, tree, rebased, _sign_option(signing))
        count += 1
    # Checked in the object store, before any file is written.
    other = _changed_harness(harness, objects.harness_entries(rebased, policy.harness_paths))
    if other:
        raise GitRefused(
            f"rebasing {branch!r} would write {', '.join(other[:10])}{' …' if len(other) > 10 else ''} other "
            f"than upstream has it; those files steer the agent harness, so nothing was changed"
        )
    # Signing may have waited for the user: look at the branch and the links again.
    _refuse_moved_tip(git, worktree, branch, previous, "while its commits were replayed; look at it again")
    _refuse_links(worktree)
    _move_branch(git, worktree, branch, previous, rebased, f"rebase onto {onto}")
    note = _verify_harness_written(
        git, policy, worktree, harness, objects, f"rebased {branch} in {worktree.path} onto {onto}"
    )
    return f"rebased {branch} in {worktree.path} onto {onto}: {previous} -> {rebased} ({count} commits){note}"


def cherry_pick(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Replay one commit onto a clean topic branch; on a conflict, abort and report it.

    The way to finish a rebase that conflicted: start a branch on the upstream
    base, then replay the commits one at a time, resolving the one that
    conflicts in the sandbox and committing it through `git-commit`. The new
    commit is signed per the user's configuration, so when the user signs,
    the commit replayed must already carry their good signature: one of their
    own, never one the agent made unsigned in the sandbox. A merge commit is
    refused, since a pick of it needs a decision about its parents.
    """
    return _replay_one(git, policy, p, dry_run, backport=False)


def backport_pick(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Replay one upstream ``pr_base`` commit onto a clean topic branch with ``-x``; on a conflict, abort.

    How a release-line branch is built from what was merged upstream: each
    squash-merge commit of ``pr_base`` is replayed in turn, recording where it
    came from. Those commits are signed by the forge, never by the user, so
    `cherry_pick`'s signature check would refuse every one. What stands in for
    it is where the commit is: ``pr_base`` is fetched from the policy's URL
    during this call, and ``commit`` must be reached from the commit that
    fetch returned through parent links re-hashed against their names, as
    `rebase_onto` checks ``onto``, so the commit and its history are
    upstream's; a commit only in the local object store, or behind a ref or
    forged object in the agent-writable `.git`, is refused. The new
    commit is signed per the user's configuration and keeps the original
    author. Everything else is `cherry_pick`'s.
    """
    return _replay_one(git, policy, p, dry_run, backport=True)


def _replay_one(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool, *, backport: bool) -> str:
    """The body of `cherry_pick` and, with ``backport``, of `backport_pick`."""
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    commit = sha(p["commit"], "commit")
    expected = sha(p["expected"], "expected")
    branch = current_branch(git, worktree)
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; commits are replayed onto a topic branch only")
    previous = git.run(worktree.path, "rev-parse", "HEAD").strip()
    if previous != expected:
        raise GitRefused(
            f"{branch!r} is at {previous}, not the expected {expected}; it moved since the "
            f"{'backport pick' if backport else 'cherry-pick'} was approved, so look at it again"
        )
    _refuse_local_changes(git, policy, worktree)
    # Fetched first, so a commit merged upstream since the last `git-fetch` is there to resolve.
    base = _fetch_base(git, worktree, policy) if backport and not dry_run else None
    resolve_commit(git, worktree.path, commit, "commit")
    if base is not None:
        _require_on_base(git, worktree, policy, commit, base, "backport", what="commit")
    parents = git.run(worktree.path, "rev-list", "--parents", "-n", "1", commit).split()[1:]
    if len(parents) != 1:
        raise GitRefused(
            f"{commit} is {'a merge' if parents else 'a root'} commit; only a plain commit is replayed"
        )
    if git.ok(worktree.path, "merge-base", "--is-ancestor", commit, previous):
        return f"{branch} in {worktree.path} already contains {commit}; nothing to replay"
    # The pick writes the commit's changes outside the sandbox: it may not change
    # a harness file, so the branch keeps the ones it has. Those must be the ones
    # on disk already, or upstream's where the branch left it. A backported
    # commit is upstream's, reviewed there, so it may write a harness file, but
    # only with the content it has itself (checked after the pick).
    objects = _VerifiedObjects(git, worktree.path)
    if objects.parents(commit) != parents:
        raise GitRefused(
            f"{commit}'s parents are not the ones git reports; the object store has been tampered with"
        )
    own_entries = objects.harness_entries(commit, policy.harness_paths)
    own = _changed_harness(objects.harness_entries(parents[0], policy.harness_paths), own_entries)
    if not backport:
        _refuse_harness_changes(own, commit, "replay it")
    harness = _harness_from_upstream(
        git,
        policy,
        worktree,
        objects,
        previous,
        repr(branch),
        "replay a commit onto it",
        fetch=not dry_run,
        known=objects.harness_entries(previous, policy.harness_paths),
        release_lines=backport,
    )
    pins = [arg for pin in (*CHERRY_PICK_CONFIG, *RENAME_CONFIG) for arg in ("-c", pin)]
    args = [
        *pins,
        "cherry-pick",
        "--no-edit",
        "--no-rerere-autoupdate",
        # Implies --allow-empty. Without it, a commit whose change is already there
        # makes git report the working tree's state, which enters a submodule.
        "--keep-redundant-commits",
        # Records `(cherry picked from commit <commit>)`, which tells a later run it is there.
        *(["-x"] if backport else []),
        "--end-of-options",
        commit,
    ]
    if harness is None:
        return " ".join(git.argv(worktree.path, *args)) + f"  # after fetching {policy.pr_base}"
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree, [commit])
    # A backported commit is upstream's, checked above, and carries no signature of the user's.
    signing = (
        _signing_pin(git.signs_commits(worktree.path))
        if backport
        else require_signed(git, worktree, f"{commit}^!", "cherry-pick")
    )
    # The checks above took time (a fetch, signatures): nothing is written if the branch moved.
    _refuse_moved_tip(git, worktree, branch, previous, "while it was checked; look at it again")
    _refuse_links(worktree)
    argv, completed = git._call(worktree.path, *signing, *args)
    if completed.returncode != 0:
        paths = _conflicting_paths(git, worktree)
        shown = ", ".join(paths[:20]) + (" …" if len(paths) > 20 else "") if paths else "none reported"
        state = _undo_stopped(git, policy, worktree, branch, previous, "cherry-pick", harness, objects)
        # A later sync finds the change on the branch by this line.
        keep_origin = (
            f", ending its message with the line `(cherry picked from commit {commit})`" if backport else ""
        )
        raise GitFailed(
            argv,
            completed.returncode,
            f"{completed.stderr or ''}conflicting paths: {shown}; {state}. Make the change in the sandbox "
            f"and commit it with git-commit{keep_origin}\n",
            completed.stdout or "",
        )
    picked = git.run(worktree.path, "rev-parse", "HEAD").strip()
    landed = git.run(worktree.path, "rev-list", "--parents", "-n", "1", picked).split()[1:]
    now = git.run(worktree.path, "symbolic-ref", "--quiet", "HEAD").strip()
    if landed != [expected] or now != f"refs/heads/{branch}":
        # Nothing checked those commits, so none is checked out here.
        raise GitRefused(
            f"the cherry-pick landed as {picked} on {now or 'a detached HEAD'} at {' '.join(landed) or 'no commit'}, "
            f"not on {branch!r} at the approved {expected}; check it by hand before running anything there"
        )
    tree, before, own_tree, parent = git.run(
        worktree.path, "rev-parse", *(f"{c}^{{tree}}" for c in (picked, expected, commit, parents[0]))
    ).split()
    if tree == before and own_tree != parent:
        git.run(worktree.path, "reset", "--keep", expected)
        return f"{branch} in {worktree.path} already has the change of {commit}; nothing to replay"
    done = f"replayed {commit} onto {branch} in {worktree.path}"
    if not own:
        note = _verify_harness_written(git, policy, worktree, harness, objects, done)
        return f"{done}: {previous} -> {picked}{note}"
    # A backport only: each harness path the commit changed must now be exactly as
    # the commit has it, what upstream reviewed; every other one stays the branch's.
    wanted = {path: entry for path, entry in harness.items() if path not in own}
    wanted.update({path: own_entries[path] for path in own if path in own_entries})
    # The picked commit's own tree, re-hashed, decides: the index is agent-writable.
    # The index and the files on disk are then checked against it below.
    written = objects.harness_entries(picked, policy.harness_paths)
    other = _changed_harness(wanted, written)
    if other:
        shown = ", ".join(other[:10]) + (" …" if len(other) > 10 else "")
        reset = git._call(worktree.path, "reset", "--keep", expected)[1]
        if reset.returncode != 0:
            state = f"`git reset --keep {expected}` failed; check {str(worktree.path)!r} by hand"
        else:
            try:
                state = f"{branch} is back at {expected}" + _verify_harness_written(
                    git, policy, worktree, harness, objects, f"{branch} went back to {expected}"
                )
            except GitRefused as exc:
                state = str(exc)
        raise GitRefused(
            f"the pick of {commit} would write {shown} not as upstream's {commit} has it, and a harness file "
            f"lands only with the content upstream reviewed; {state}. Those files steer the agent harness, "
            "so only you may merge them: bring the change to the line through its own reviewed pull request"
        )
    objects.read([oid for mode, oid in wanted.values() if mode in _FILE_MODES])
    note = _verify_harness_written(git, policy, worktree, wanted, objects, done)
    shown = ", ".join(own)
    return f"{done}: {previous} -> {picked}; wrote the harness files {shown} as upstream's {commit} has them{note}"


def merge_upstream(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Merge an upstream ``pr_base`` commit into a clean topic branch; on a conflict, abort and report it.

    For a branch whose history must not be rewritten (a contributor's pull
    request), where a rebase would. The merge commit is signed per the user's
    configuration, so the same rule as for a rebase holds: when the user
    signs, the commits the merge vouches for must already carry their
    signature. On the user's own branch (``pr`` is ``none``) that is every
    commit not on upstream. On a pull request's branch (``pr`` is its number)
    the contributor's commits are theirs, already published, and never carry
    the user's signature, so only the commits on top of the head the forge
    reports for that pull request are checked. The message is fixed, the
    other parent must be on the upstream ``pr_base`` fetched here, and a
    conflict is never resolved out here.

    The merge is computed in the object store (``git merge-tree``), committed
    (``git commit-tree``) and then checked out (``reset --keep``): the commit
    holds exactly the tree git computed from the two commits, a conflict leaves
    the working tree untouched, and no merge state is left in the git directory.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    onto = sha(p["onto"], "onto")
    expected = sha(p["expected"], "expected")
    pr = _param(p["pr"], "pr")
    if pr != "none" and not _PR_NUMBER.fullmatch(pr):
        raise GitRefused(f"pr must be a pull request number, or 'none' for your own branch; got {pr!r}")
    branch = current_branch(git, worktree)
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; upstream is merged into a topic branch only")
    previous = git.run(worktree.path, "rev-parse", "HEAD").strip()
    if previous != expected:
        raise GitRefused(
            f"{branch!r} is at {previous}, not the expected {expected}; it moved since the merge was "
            "approved, so look at it again"
        )
    _refuse_local_changes(git, policy, worktree)
    message = f"Merge {policy.upstream_repo} {policy.pr_base} into {branch}"
    args = _merge_tree_args(previous, onto)
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    base = _fetch_base(git, worktree, policy)
    resolve_commit(git, worktree.path, onto, "onto")
    _require_on_base(git, worktree, policy, onto, base, "merge")
    if git.ok(worktree.path, "merge-base", "--is-ancestor", onto, previous):
        return f"{branch} in {worktree.path} already contains {onto}; nothing to merge"
    # The commits the merge commit vouches for: the branch's own, not upstream's,
    # and on a pull request's branch not the contributor's either.
    vouched = [f"{onto}..{previous}"]
    if pr != "none":
        head = _pull_request_head(git, policy, pr)
        if str(head.get("base_repo") or "").casefold() != policy.upstream_repo.casefold():
            raise GitRefused(f"pull request #{pr} is not against {policy.upstream_repo}")
        if head.get("state") != "open":
            raise GitRefused(f"pull request #{pr} is {head.get('state')!r}, not open")
        head_sha = head.get("head_sha")
        if not isinstance(head_sha, str) or not _SHA.fullmatch(head_sha):
            raise GitRefused(f"pull request #{pr}: the forge reports no head commit")
        if not git.ok(worktree.path, "cat-file", "-e", f"{head_sha}^{{commit}}") or not git.ok(
            worktree.path, "merge-base", "--is-ancestor", head_sha, previous
        ):
            raise GitRefused(
                f"{branch!r} does not build on pull request #{pr}'s head {head_sha}; fetch the pull request "
                "and build on its head"
            )
        vouched.append(f"^{head_sha}")
    # The merge writes upstream's harness files and keeps the branch's: a file
    # both sides changed would be written as content neither of them has.
    objects = _VerifiedObjects(git, worktree.path)
    fork = git._call(worktree.path, "merge-base", onto, previous)[1]
    if fork.returncode != 0:
        raise GitRefused(f"{branch!r} shares no history with upstream {policy.pr_base}")
    ours, theirs, common = (
        objects.harness_entries(commit, policy.harness_paths)
        for commit in (previous, onto, fork.stdout.strip())
    )
    # What it keeps must be on disk already, or upstream's where the branch left it.
    _harness_from_upstream(
        git, policy, worktree, objects, previous, repr(branch), "merge into it", fetch=True, known=ours
    )
    both = [
        path
        for path in sorted(set(_changed_harness(common, ours)) & set(_changed_harness(common, theirs)))
        if ours.get(path) != theirs.get(path)
    ]
    if both:
        shown = ", ".join(both[:10]) + (" …" if len(both) > 10 else "")
        raise GitRefused(
            f"{branch!r} and upstream both change {shown}; the merge would write those files, which steer the "
            "agent harness, with content neither side has, outside the sandbox, so only you may merge them"
        )
    harness: dict[str, tuple[str, str]] = {}
    for path in ours.keys() | theirs.keys():
        entry = theirs.get(path) if ours.get(path) == common.get(path) else ours.get(path)
        if entry is not None:
            harness[path] = entry
    objects.read([oid for mode, oid in harness.values() if mode in _FILE_MODES])
    check_repository_config(git, worktree, [onto])
    signing = require_signed(git, worktree, vouched, "merge")
    tree = _merged_tree(git, worktree, args, f"the merge was aborted and {branch} is still at {previous}")
    sign = _sign_option(signing)
    _refuse_links(worktree)
    merged = git.run(
        worktree.path, "commit-tree", sign, "-p", expected, "-p", onto, "-m", message, tree
    ).strip()
    # Signing may have waited for the user: look at the branch and the links again.
    _refuse_moved_tip(git, worktree, branch, expected, "while the merge was made; look at it again")
    _refuse_links(worktree)
    git.run(worktree.path, "reset", "--keep", merged)
    # The reset acts on whatever HEAD is when it starts. If the branch or its tip
    # changed after the checks, say so, and leave putting it back to the user: a
    # commit named in the git directory was never checked, so it is not checked out here.
    before = git.run(worktree.path, "rev-parse", "--verify", "ORIG_HEAD").strip()
    now = git.run(worktree.path, "symbolic-ref", "--quiet", "HEAD").strip()
    if before != expected or now != f"refs/heads/{branch}":
        raise GitRefused(
            f"the merge {merged} landed on {now or 'a detached HEAD'} at {before}, not on {branch!r} at the "
            f"approved {expected}; check it by hand before running anything there"
        )
    note = _verify_harness_written(
        git, policy, worktree, harness, objects, f"merged {onto} into {branch} in {worktree.path}"
    )
    return (
        f"merged {policy.upstream_repo} {policy.pr_base} {onto} into {branch} in {worktree.path}: "
        f"{previous} -> {merged}{note}"
    )


#: Tracked paths that steer an agent harness, an editor or this dispatcher:
#: settings, hooks, skills, agents, MCP servers, plugin manifests, editor
#: tasks and run configurations, and the vetted-ops policy. What they say runs
#: outside the sandbox, and harnesses keep many of them read-only in it, which
#: is also why a branch switch inside the sandbox fails half-way. `git-switch`
#: writes them, so it only ever writes a version that came from upstream. A
#: project adds its own with `[git] harness_paths`. Each harness's page in
#: `docs/adapters/harnesses/` names its paths; a test checks that every one the
#: container gateway write-protects is here. Instruction files (`AGENTS.md`,
#: `.goosehints`) are ordinary content, and so is `.env`, an application's file
#: in most projects: one that tracks it for Aider lists it in `harness_paths`.
#: Shell tools' files are left out too: `.envrc` (direnv asks again when it
#: changes), `mise.toml` and `.tool-versions` (tool versions, changed often).
HARNESS_PATHS = (
    ".claude",
    ".agents",
    ".codex",
    ".gemini",
    ".cursor",
    ".agent",  # Antigravity, legacy spelling
    ".freehand",
    ".goose",
    ".grok",
    ".junie",
    ".kiro",
    ".opencode",
    "opencode.json",
    "opencode.jsonc",
    ".pi",
    ".windsurf",
    ".devin",  # Windsurf's successor
    ".aider.conf.yml",  # its lint-cmd and test-cmd run commands
    ".github/skills",
    ".github/hooks",  # Copilot CLI, like the entries below
    ".github/copilot",
    ".github/agents",  # an agent's `mcp-servers` name commands
    ".github/extensions",
    ".github/lsp.json",
    ".github/mcp.json",
    ".github/plugin",
    ".mcp.json",
    ".vscode/mcp.json",
    ".vscode/settings.json",  # approvals: its agent can take auto-approve rules from here
    ".vscode/tasks.json",
    ".idea/runConfigurations",
    ".claude-plugin",
    ".codex-plugin",
    ".cursor-plugin",
    ".goose-plugin",
    ".apache-magpie-overrides/tools/vetted-ops",
    ".apache-magpie-local/tools/vetted-ops",
    # A Subversion working copy's personal layer; a tree can carry `.svn` as plain files.
    ".svn/apache-magpie/tools/vetted-ops",
)


def _path_key(path: str) -> str:
    """``path`` as a case-insensitive, normalising file system sees it.

    On such a file system (macOS by default) a tracked `.Claude/settings.json`
    is written to `.claude/settings.json`, and HFS+ also drops Unicode format
    characters, so a byte-exact comparison would miss both.
    """
    composed = unicodedata.normalize("NFC", path)
    return "".join(c for c in composed if unicodedata.category(c) != "Cf").casefold()


@functools.lru_cache
def _harness_keys(extra: tuple[str, ...]) -> tuple[str, ...]:
    """The `_path_key` of every harness path; a tree walk asks for them once per file."""
    return tuple(_path_key(h) for h in (*HARNESS_PATHS, *extra))


def is_harness_path(path: str, extra: Sequence[str] = ()) -> bool:
    """Whether ``path`` is, is inside, or stands in for a directory of a harness path, at any depth.

    Any depth, because harnesses also read nested `.claude/` directories. And
    an ancestor counts (a tracked `.github` or `.apache-magpie-overrides/tools`
    entry), because a symlink there would redirect every harness path below it.
    ``extra`` are the policy's `harness_paths`.
    """
    keys = _harness_keys(tuple(extra))
    parts = _path_key(path).split("/")
    for start in range(len(parts)):
        tail = "/".join(parts[start:])
        if any(tail == h or tail.startswith(f"{h}/") or h.startswith(f"{tail}/") for h in keys):
            return True
    return False


def _upstream_base(git: Git, policy: GitPolicy, worktree: Worktree, fetch: bool = True) -> str | None:
    """The upstream ``pr_base`` commit, as `_upstream_tip` asks for it."""
    return _upstream_tip(git, policy, worktree, policy.pr_base, fetch)


def _upstream_tip(
    git: Git, policy: GitPolicy, worktree: Worktree, branch: str, fetch: bool = True
) -> str | None:
    """The upstream ``branch`` commit, asked of the policy's URL now, with its objects present.

    Never a local ref: `refs/remotes/...` lives in the agent-writable `.git`,
    so a ref there could name a commit of the agent's own as "upstream". The
    objects behind the answer are then read through `_VerifiedObjects`, so a
    forged object stored under that name is caught too. Without ``fetch`` (a
    dry run) a commit not yet in the repository is None.
    """
    url = policy.push_url(policy.upstream_repo)
    ref = f"refs/heads/{branch}"
    # The URL is built from the policy and starts with a scheme or `git@`, never `-`.
    lines = git.run(worktree.path, "ls-remote", url, ref).splitlines()
    found = [line.split("\t", 1)[0] for line in lines if line.endswith(f"\t{ref}")]
    if len(found) != 1 or not _SHA.fullmatch(found[0]):
        raise GitRefused(f"{policy.upstream_repo} has no branch {branch!r} to check against")
    base = found[0]
    if not git.ok(worktree.path, "cat-file", "-e", f"{base}^{{commit}}"):
        if not fetch:
            return None
        git.run(
            worktree.path, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", url, ref
        )
    if not git.ok(worktree.path, "cat-file", "-e", f"{base}^{{commit}}"):
        raise GitRefused(
            f"upstream {branch} ({base}) is missing or damaged in the repository even after fetching "
            "it: it moved meanwhile (retry), or the object store has been tampered with"
        )
    return base


#: Tree entry modes `git-switch` writes as files: regular, executable, symlink.
_FILE_MODES = ("100644", "100755", "120000")
#: Every mode a well-formed tree uses; `git fsck` flags any other spelling.
_TREE_MODES = ("40000", *_FILE_MODES, "160000")
#: Commits read to confirm the fork point is upstream's, at most.
MAX_ANCESTRY = 200_000


class _VerifiedObjects:
    """Objects read from the repository and re-hashed before they are believed.

    The object store is in the agent-writable `.git`, and git does not re-hash
    what it reads, so a loose object holding other content under a name would
    be taken as genuine. Every object here is hashed again and must match the
    name it was asked for, so a walk that starts from a commit name obtained
    from the forge reads only content the forge's history really holds.
    """

    def __init__(self, git: Git, directory: Path) -> None:
        self.git = git
        self.directory = directory
        self.cache: dict[str, tuple[str, bytes]] = {}

    def read(self, oids: Sequence[str]) -> None:
        wanted = [oid for oid in dict.fromkeys(oids) if oid not in self.cache]
        if not wanted:
            return
        output = self.git.run_bytes(
            self.directory, "cat-file", "--batch", stdin="".join(f"{o}\n" for o in wanted)
        )
        at = 0
        for oid in wanted:
            end = output.index(b"\n", at)
            header = output[at:end].decode("ascii", "replace").split()
            if len(header) != 3 or header[0] != oid:
                raise GitRefused(f"object {oid} is missing from the repository")
            kind, size = header[1], int(header[2])
            body = output[end + 1 : end + 1 + size]
            at = end + 1 + size + 1
            digest = hashlib.new(self.git.object_format, f"{kind} {size}\0".encode() + body).hexdigest()
            if digest != oid:
                raise GitRefused(
                    f"object {oid} in the repository holds other content (it hashes to {digest}); "
                    "the object store has been tampered with"
                )
            self.cache[oid] = (kind, body)

    def get(self, oid: str, kind: str) -> bytes:
        self.read([oid])
        found, body = self.cache[oid]
        if found != kind:
            raise GitRefused(f"object {oid} is a {found}, not a {kind}")
        return body

    def _commit_lines(self, oid: str) -> list[list[str]]:
        head = self.get(oid, "commit").split(b"\n\n", 1)[0].decode("utf-8", "replace")
        return [line.split(" ", 1) for line in head.split("\n") if " " in line]

    def parents(self, oid: str) -> list[str]:
        return [value for key, value in self._commit_lines(oid) if key == "parent" and _SHA.fullmatch(value)]

    def tree(self, oid: str) -> str:
        trees = [value for key, value in self._commit_lines(oid) if key == "tree"]
        if len(trees) != 1 or not _SHA.fullmatch(trees[0]):
            raise GitRefused(f"commit {oid} has no single tree line")
        return trees[0]

    def is_ancestor(self, ancestor: str, of: str, hint: Sequence[str] = ()) -> bool:
        """Whether ``ancestor`` is reachable from ``of`` through verified parent links.

        ``hint`` (commits git lists in between) is only read ahead in one batch;
        nothing in it is believed until a verified parent link reaches it.
        ``ancestor`` itself is read and re-hashed too before the answer is yes,
        so a caller that goes on to use its content uses what was verified.
        """
        self.read([of, *hint])
        seen = {of}
        frontier = [of]
        while frontier:
            if ancestor in seen:
                self.get(ancestor, "commit")
                return True
            if len(seen) > MAX_ANCESTRY:
                raise GitRefused(f"{of} is more than {MAX_ANCESTRY} commits from {ancestor}; do this by hand")
            self.read(frontier)
            nxt = [p for oid in frontier for p in self.parents(oid) if p not in seen]
            seen.update(nxt)
            frontier = list(dict.fromkeys(nxt))
        return ancestor in seen

    def message(self, oid: str) -> str:
        """The message of commit ``oid``, as re-hashed: everything after its header."""
        parts = self.get(oid, "commit").split(b"\n\n", 1)
        return parts[1].decode("utf-8", "replace") if len(parts) == 2 else ""

    def harness_entries(self, commit: str, extra: Sequence[str]) -> dict[str, tuple[str, str]]:
        """Every harness path in ``commit``'s tree, as ``{path: (mode, oid)}``, walked through verified trees."""
        return self.entries(commit, lambda path: is_harness_path(path, extra))

    def entries(
        self, commit: str, keep: Callable[[str], bool], descend: Callable[[str], bool] = lambda _path: True
    ) -> dict[str, tuple[str, str]]:
        """The non-tree entries ``keep`` takes in ``commit``'s tree, as ``{path: (mode, oid)}``.

        Walked through verified trees, entering only the directories ``descend`` takes.
        """
        width = 32 if self.git.object_format == "sha256" else 20
        entries: dict[str, tuple[str, str]] = {}
        level = [("", self.tree(commit))]
        while level:
            self.read([oid for _, oid in level])
            below: list[tuple[str, str]] = []
            for prefix, oid in level:
                raw = self.get(oid, "tree")
                at = 0
                while at < len(raw):
                    space = raw.index(b" ", at)
                    nul = raw.index(b"\0", space)
                    mode = raw[at:space].decode("ascii", "replace")
                    name = raw[space + 1 : nul].decode("utf-8", "surrogateescape")
                    child = raw[nul + 1 : nul + 1 + width].hex()
                    at = nul + 1 + width
                    # Git's own walker accepts other spellings of a mode (`040000`); refusing
                    # them keeps this walk and the checkout reading the same tree.
                    if mode not in _TREE_MODES or name in ("", ".", "..") or "/" in name:
                        raise GitRefused(f"tree {oid} has a malformed entry {mode} {name!r}")
                    path = f"{prefix}{name}"
                    if mode == "40000":
                        if descend(path):
                            below.append((f"{path}/", child))
                    elif keep(path):
                        entries[path] = (mode, child)
            level = below
        return entries


def _plain_directories(root: Path, parts: Sequence[str]) -> bool:
    """Whether every directory on ``parts`` under ``root`` exists; a symlink on the way fails closed."""
    here = root
    for part in parts:
        here = here / part
        try:
            st = os.lstat(here)
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(st.st_mode):
            raise GitRefused(f"{str(here.relative_to(root))!r} is not a plain directory")
    return True


def _holds(worktree: Worktree, path: str, mode: str, content: bytes) -> bool | None:
    """Whether ``path`` on disk is a file (or symlink, for ``mode`` 120000) with ``content``; None when missing.

    A symlink where a directory should be raises (see `_plain_directories`).
    """
    parts = Path(path).parts
    if not _plain_directories(worktree.path, parts[:-1]):
        return None
    dir_fd = open_dir((worktree.path / path).parent)
    try:
        return _entry_holds(dir_fd, parts[-1], mode, content)
    finally:
        os.close(dir_fd)


def _entry_holds(dir_fd: int, name: str, mode: str, content: bytes) -> bool | None:
    """`_holds` for the entry ``name`` of an open directory."""
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if mode == "120000":
        return stat.S_ISLNK(st.st_mode) and os.readlink(name, dir_fd=dir_fd).encode() == content
    if not stat.S_ISREG(st.st_mode):
        return False
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    with os.fdopen(fd, "rb") as handle:
        return stat.S_ISREG(os.fstat(handle.fileno()).st_mode) and handle.read() == content


def _harness_on_disk(
    worktree: Worktree, entries: dict[str, tuple[str, str]], objects: _VerifiedObjects
) -> bool:
    """Whether every one of ``entries`` is in the working tree with exactly that content.

    Read from the files themselves: neither ``HEAD`` nor the index says what is on disk.
    """
    try:
        return all(
            mode in _FILE_MODES and _holds(worktree, path, mode, objects.get(oid, "blob"))
            for path, (mode, oid) in entries.items()
        )
    except GitRefused, OSError:
        return False


def _restore_written(
    worktree: Worktree, entries: dict[str, tuple[str, str]], objects: _VerifiedObjects
) -> list[str]:
    """Re-hash each harness file the switch wrote, and put back verified content where it differs.

    Git read those files from the same object store, and something could have
    changed an object between the walk and the checkout; this is the check that
    what is on disk is what was verified. A missing file whose directory exists
    is written too; a missing directory is a sparse checkout and is left alone.
    """
    restored = []
    for path, (mode, oid) in sorted(entries.items()):
        if mode not in _FILE_MODES:
            continue
        content = objects.get(oid, "blob")
        parts = Path(path).parts
        if not _plain_directories(worktree.path, parts[:-1]):
            continue  # not written: a sparse checkout
        dir_fd = open_dir((worktree.path / path).parent)
        name = parts[-1]
        try:
            if _entry_holds(dir_fd, name, mode, content):
                continue
            temp = f".{name}.vetted-op-git-{os.urandom(8).hex()}"
            if mode == "120000":
                os.symlink(content, temp, dir_fd=dir_fd)
            else:
                # Owner-only: git tracks only the executable bit, and these files
                # (settings, hooks, the policy) are nobody else's to read.
                fd = os.open(
                    temp,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o700 if mode == "100755" else 0o600,
                    dir_fd=dir_fd,
                )
                with os.fdopen(fd, "wb") as handle:
                    handle.write(content)
            os.replace(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            restored.append(path)
        finally:
            os.close(dir_fd)
    return restored


def _index_entries(git: Git, worktree: Worktree) -> Iterator[tuple[str, str, str, str, str]]:
    """The index's entries, as (tag, mode, oid, stage, path).

    The tag is `git ls-files -v`'s: lowercase for an assume-unchanged entry, ``S`` for a skip-worktree one.
    """
    for record in git.run(worktree.path, "ls-files", "-v", "--stage", "-z").split("\0"):
        if record:
            info, _, path = record.partition("\t")
            tag, mode, oid, stage = info.split(" ")
            yield tag, mode, oid, stage, path


def _index_harness_entries(git: Git, worktree: Worktree, extra: Sequence[str]) -> dict[str, tuple[str, str]]:
    """The harness entries of the index the checkout just wrote, as ``{path: (mode, oid)}``."""
    return {
        path: (mode, oid)
        for _tag, mode, oid, _stage, path in _index_entries(git, worktree)
        if is_harness_path(path, extra)
    }


def _changed_harness(before: dict[str, tuple[str, str]], after: dict[str, tuple[str, str]]) -> list[str]:
    """The harness paths whose entry differs between two trees' `harness_entries`."""
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def _refuse_harness_changes(changed: Sequence[str], subject: str, action: str) -> None:
    """Refuse an operation that would write harness files ``subject`` changed itself."""
    if changed:
        shown = ", ".join(changed[:10]) + (" …" if len(changed) > 10 else "")
        raise GitRefused(
            f"{subject} changes {shown} in its own commits; those files steer the agent harness "
            f"outside the sandbox, so only you may {action}"
        )


def _fork_point(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    objects: _VerifiedObjects,
    target: str,
    name: str,
    fetch: bool,
) -> str | None:
    """Where ``target`` left upstream's ``pr_base``, reached from upstream through verified parent links.

    Upstream is asked of the policy's URL now (`_upstream_base`), never a local
    ref. None in a dry run that would have to fetch it first.
    """
    base = _upstream_base(git, policy, worktree, fetch=fetch)
    if base is None:
        return None
    merge_base = git._call(worktree.path, "merge-base", target, base)[1]
    if merge_base.returncode != 0:
        raise GitRefused(f"{name} shares no history with upstream {policy.pr_base}")
    fork_point = merge_base.stdout.strip()
    between = git.run(worktree.path, "rev-list", f"{base}", f"^{fork_point}").split()
    if not objects.is_ancestor(fork_point, base, between):
        raise GitRefused(
            f"{fork_point}, where git says {name} left {policy.pr_base}, is not in upstream's history; "
            "the repository's history has been tampered with"
        )
    return fork_point


def _on_release_line(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    objects: _VerifiedObjects,
    target: str,
    found: dict[str, tuple[str, str]],
) -> bool:
    """Whether ``target`` is, or reaches, the upstream tip of a `fast_forward_bases` branch with ``found``'s harness.

    The tips are asked of the policy's upstream URL now, never a local ref,
    as `_upstream_tip` asks; a tip reached from ``target`` through parent
    links re-hashed against their names, as `_require_on_base` checks, and
    whose harness entries (read through verified trees) are exactly
    ``found``, means the files written are the ones that release line has
    upstream. A harness file reaches such a tip only through a reviewed pull
    request, or through `git-fast-forward-pr`, which lands a harness change
    only as a verified `-x` pick of an upstream ``pr_base`` commit making the
    same change (`_check_landing`); a committer who pushes to the branch
    directly, outside both, is trusted as the branch's protection trusts
    them. A tip not in the repository is not in ``target``'s history either,
    so nothing is fetched.
    """
    if not policy.fast_forward_bases:
        return False
    url = policy.push_url(policy.upstream_repo)
    # The URL is built from the policy and starts with a scheme or `git@`, never `-`.
    for line in git.run(worktree.path, "ls-remote", "--heads", url).splitlines():
        oid, _, ref = line.partition("\t")
        branch = ref.removeprefix("refs/heads/")
        if branch == ref or not _SHA.fullmatch(oid):
            continue
        if not any(fnmatch.fnmatchcase(branch, glob) for glob in policy.fast_forward_bases):
            continue
        if not git.ok(worktree.path, "cat-file", "-e", f"{oid}^{{commit}}"):
            continue
        if oid != target:
            if not git.ok(worktree.path, "merge-base", "--is-ancestor", oid, target):
                continue
            between = git.run(worktree.path, "rev-list", target, f"^{oid}").split()
            if not objects.is_ancestor(oid, target, between):
                continue
        if objects.harness_entries(oid, policy.harness_paths) == found:
            return True
    return False


def _harness_from_upstream(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    objects: _VerifiedObjects,
    target: str,
    name: str,
    action: str,
    *,
    fetch: bool,
    known: dict[str, tuple[str, str]] | None = None,
    release_lines: bool = False,
) -> dict[str, tuple[str, str]] | None:
    """``target``'s harness entries, refused unless they are upstream's where it left upstream.

    The check `git-switch` makes, for every operation that checks a commit out:
    the commit's own history must not change a harness file. ``known`` are the
    entries of the commit checked out in ``worktree``; a target with exactly
    those writes no harness file, so it needs no upstream, provided the files
    on disk are those too: ``HEAD`` is a ref in the agent-writable `.git`, so on
    its own it does not say what is checked out. The file contents are read
    ahead, for `_verify_harness_written`. None in a dry run that would have to
    fetch upstream first.

    With ``release_lines`` (`git-worktree-add`, `git-backport-pick`), a target
    whose harness entries are exactly those at the upstream tip of a
    `fast_forward_bases` branch, and that is that tip or reaches it, is taken
    too (`_on_release_line`): a release line changes its harness files in its
    own reviewed history, which `pr_base` never had.
    """
    found = objects.harness_entries(target, policy.harness_paths)
    if known is None or found != known or not _harness_on_disk(worktree, found, objects):
        fork_point = _fork_point(git, policy, worktree, objects, target, name, fetch)
        if fork_point is None:
            return None
        expected = objects.harness_entries(fork_point, policy.harness_paths)
        changed = _changed_harness(expected, found)
        if changed and not (
            release_lines and _on_release_line(git, policy, worktree, objects, target, found)
        ):
            _refuse_harness_changes(changed, name, action)
    objects.read([oid for mode, oid in found.values() if mode in _FILE_MODES])
    return found


def _verify_harness_written(
    git: Git,
    policy: GitPolicy,
    worktree: Worktree,
    expected: dict[str, tuple[str, str]],
    objects: _VerifiedObjects,
    done: str,
) -> str:
    """After git wrote a tree: its harness entries must be ``expected``, and each file is re-hashed.

    A file that differs from the verified content is put back. Returns a note
    naming what was put back; any other mismatch is refused, saying ``done``.
    """
    try:
        written = _index_harness_entries(git, worktree, policy.harness_paths)
        if written != expected:
            other = sorted(
                path for path in written.keys() | expected.keys() if written.get(path) != expected.get(path)
            )
            raise GitRefused(
                "the checkout wrote harness entries other than the verified ones"
                + (f" ({', '.join(other[:10])})" if other else "")
            )
        restored = _restore_written(worktree, expected, objects)
    except (GitRefused, OSError) as exc:
        raise GitRefused(
            f"{done}, but its harness files could not be verified ({exc}); check them by hand before "
            "running anything there"
        ) from None
    return f"; put back the verified content of {', '.join(restored)}" if restored else ""


def _checked_out_elsewhere(git: Git, worktree: Worktree, branch: str) -> str | None:
    """The other working tree that has ``branch`` checked out, if any."""
    current = None
    for line in git.run(worktree.path, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            current = line[len("worktree ") :]
        elif (
            line == f"branch refs/heads/{branch}"
            and current is not None
            and os.path.realpath(current) != str(worktree.path)
        ):
            return current
    return None


def switch_branch(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Switch a clean working tree to an existing local branch.

    Inside the sandbox a switch fails half-way: the harness keeps its files
    (`HARNESS_PATHS`, plus the policy's `harness_paths`) read-only, so git
    updates everything else, leaves those behind and reports them as local
    changes. Out here it can write them, and that is the risk: a branch whose
    own commits change `.claude/settings.json` or a hook would be installed by
    a confirmation that shows only a branch name. So the branch's harness
    files must be upstream's from where the branch left it: any branch that
    did not change them itself switches, however old.

    - The upstream commit is asked of the policy's URL during this call, so a
      local ref the agent moved cannot stand in for it.
    - The fork point must be reached from it through verified parent links,
      and both trees are walked through `_VerifiedObjects`, so a forged
      object or a forged history in the agent-writable `.git` is refused.
    - After the checkout, the index's harness entries must be the verified
      ones, and every harness file on disk is hashed again; any that differs
      is replaced with the verified content.

    The files written are those of the commit checked here, whatever the
    branch name points at later.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    branch = branch_name(git, worktree.path, p["branch"], "branch")
    if not git.ok(worktree.path, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"):
        raise GitRefused(f"there is no local branch {branch!r}; git-switch never creates one")
    elsewhere = _checked_out_elsewhere(git, worktree, branch)
    if elsewhere:
        raise GitRefused(
            f"{branch!r} is checked out in {elsewhere}; a branch is checked out in one place only"
        )
    target = git.run(worktree.path, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}").strip()
    _refuse_local_changes(git, policy, worktree)
    # --quiet: otherwise git lists the local changes it kept, entering each submodule to do so.
    args = ["switch", "--quiet", "--detach", "--no-recurse-submodules", target]
    objects = _VerifiedObjects(git, worktree.path)
    found = _harness_from_upstream(
        git, policy, worktree, objects, target, repr(branch), "switch to it", fetch=not dry_run
    )
    if found is None:
        return " ".join(git.argv(worktree.path, *args)) + f"  # after fetching {policy.pr_base}"
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree, [target])
    previous = git.run(worktree.path, "rev-parse", "--abbrev-ref", "HEAD").strip()
    git.run(worktree.path, *args)
    note = _verify_harness_written(
        git, policy, worktree, found, objects, f"checked out {target} in {worktree.path} with a detached HEAD"
    )
    git.run(worktree.path, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
    # Attached only to the commit that was checked: a branch moved meanwhile leaves HEAD detached there.
    if git.run(worktree.path, "rev-parse", "--verify", "HEAD^{commit}").strip() != target:
        git.run(worktree.path, "update-ref", "--no-deref", "HEAD", target)
        return (
            f"checked out {target} in {worktree.path} (from {previous}) with a detached HEAD: "
            f"{branch} moved during the switch, so it was not attached{note}"
        )
    return f"switched {worktree.path} from {previous} to {branch} at {target}{note}"


def switch_create(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Create a branch at the upstream ``pr_base`` and switch a clean working tree to it.

    The start of a new change in the main checkout, which a sandboxed
    ``git switch -c`` cannot finish: the new branch starts where upstream is
    now, asked of the policy's URL during this call, never where a local ref
    says. Its harness files are then upstream's, so `switch_branch`, which
    does the switch, finds nothing of the branch's own to refuse; every check
    it makes still runs. A new branch that could not be switched to is
    deleted again.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    branch = branch_name(git, worktree.path, p["branch"], "branch")
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; a new topic branch is created only")
    if git.ok(worktree.path, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"):
        raise GitRefused(f"branch {branch!r} already exists; switch to it with git-switch")
    _refuse_local_changes(git, policy, worktree)
    if dry_run:
        create = git.argv(
            worktree.path, "branch", "--no-track", branch, f"<{policy.pr_base} from the policy URL>"
        )
        return " ".join(create) + "; then git-switch " + branch
    base = _upstream_base(git, policy, worktree, fetch=True)
    if base is None:
        raise GitRefused(f"upstream {policy.pr_base} could not be read from the policy's URL")
    check_repository_config(git, worktree)
    # Created only if absent (the zero old value), so an existing branch is never moved.
    git.run(worktree.path, "update-ref", f"refs/heads/{branch}", base, "0" * len(base))
    try:
        switched = switch_branch(git, policy, {"worktree": p["worktree"], "branch": branch}, False)
    except GitRefused, GitFailed:
        git._call(worktree.path, "update-ref", "-d", f"refs/heads/{branch}", base)
        raise
    return f"created {branch} at upstream {policy.pr_base} {base}; {switched}"


def worktree_add(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Create a linked worktree on a new branch, inside a policy worktree root."""
    checkout = resolve_worktree(git, p["checkout"], policy, "checkout")
    if checkout.linked:
        raise GitRefused("checkout must be the main checkout, not a linked worktree")
    check_repository_config(git, checkout)
    path = _absolute(p["path"], "path")
    if not _WORKTREE_NAME.fullmatch(path.name):
        raise GitRefused(f"the new worktree's directory name is not acceptable: {path.name!r}")
    if not any(
        path.parent == root and str(root) == os.path.realpath(path.parent) for root in policy.worktree_roots
    ):
        roots = ", ".join(str(r) for r in policy.worktree_roots) or "none declared"
        raise GitRefused(f"{str(path)!r} is not directly inside a [git] worktree_roots directory ({roots})")
    if os.path.lexists(path):
        raise GitRefused(f"{str(path)!r} already exists")
    branch = branch_name(git, checkout.path, p["branch"], "branch")
    if git.ok(checkout.path, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"):
        raise GitRefused(f"branch {branch!r} already exists; worktree-add creates a new one")
    start = resolve_commit(git, checkout.path, sha(p["start"], "start"), "start")
    # The new worktree gets the start's harness files, written outside the
    # sandbox: they must be the ones on disk in the checkout, or upstream's where
    # the start left it.
    objects = _VerifiedObjects(git, checkout.path)
    head = git._call(checkout.path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")[1]
    known = (
        objects.harness_entries(head.stdout.strip(), policy.harness_paths) if head.returncode == 0 else None
    )
    found = _harness_from_upstream(
        git,
        policy,
        checkout,
        objects,
        start,
        f"start {start}",
        "start a worktree there",
        fetch=not dry_run,
        known=known,
        release_lines=True,
    )
    if dry_run or found is None:
        return " ".join(git.argv(checkout.path, "worktree", "add", "-b", branch, str(path), start)) + (
            f"  # after fetching {policy.pr_base}" if found is None else ""
        )
    check_repository_config(git, checkout, [start])
    # The new worktree's configuration can differ from the checkout's (an
    # `includeIf "gitdir:…"` can match the new path only), so whether a filter
    # driver runs there cannot be told from here: a start commit carrying a
    # `.lfsconfig` is refused whatever the configuration.
    if _lfsconfig_in_commits(git, checkout.path, [start]):
        raise GitRefused(
            f"start {start} has a .lfsconfig; git runs outside the sandbox here, and the new worktree's "
            "configuration, which this check cannot read before it exists, could run Git LFS, which takes its "
            "server from that file. Start it from a commit without one, or create it yourself"
        )
    # Created through the root's descriptor and entered by descriptor, then
    # added as `.`: a root swapped for a symlink after the checks above still
    # cannot make git write anywhere but this new, empty directory. (Git names
    # its administrative directory after the path given, so it is `-` here.)
    root_fd = open_dir(path.parent)
    try:
        os.mkdir(path.name, 0o777, dir_fd=root_fd)
        new_fd = os.open(path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        git.anchor(path, new_fd)
        try:
            git.run(
                path, f"--git-dir={checkout.checkout / '.git'}", "worktree", "add", "-b", branch, ".", start
            )
        except GitFailed:
            os.rmdir(path.name, dir_fd=root_fd)
            raise
    finally:
        os.close(root_fd)
    created = f"created {path} on new branch {branch} at {start}"
    # The new worktree is reached only through its descriptor (its root may have
    # been swapped since), so its index is checked; its files are not rewritten
    # by path here.
    written = _index_harness_entries(
        git, Worktree(path=path, checkout=checkout.checkout), policy.harness_paths
    )
    if written != found:
        other = sorted(n for n in written.keys() | found.keys() if written.get(n) != found.get(n))
        raise GitRefused(
            f"{created}, but it wrote harness entries other than the verified ones ({', '.join(other[:10])}); "
            "check them by hand before running anything there"
        )
    return created


def _linked_worktree(git: Git, raw: str, policy: GitPolicy) -> Worktree:
    """The linked worktree at ``raw`` that a removal may act on."""
    worktree = resolve_worktree(git, raw, policy)
    if not worktree.linked:
        raise GitRefused("worktree-remove removes linked worktrees only; this is the main checkout")
    return worktree


def _remove_worktree(git: Git, worktree: Worktree, dry_run: bool) -> str:
    """Remove one resolved linked worktree that has no changes (never ``--force``)."""
    check_repository_config(git, worktree)
    args = ["worktree", "remove", str(worktree.path)]
    if dry_run:
        return " ".join(git.argv(worktree.checkout, *args))
    # Without --force git itself refuses a worktree with modified or untracked files.
    check_repository_config(git, worktree)
    git.run(worktree.checkout, *args)
    # The user's configuration was read in the worktree, which is gone now: read it
    # in the validated checkout, so a later command (the next removal) can still run.
    git.read_user_config_for(worktree.checkout)
    return f"removed {worktree.path}"


def worktree_remove(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Remove a linked worktree that has no changes (never ``--force``)."""
    return _remove_worktree(git, _linked_worktree(git, p["worktree"], policy), dry_run)


#: Worktrees one `git-worktree-remove-batch` call may name, at most.
MAX_WORKTREE_REMOVE_BATCH = 50


def worktree_remove_batch(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Remove the linked worktrees listed in a workspace file, each as `git-worktree-remove` does.

    The whole list is validated before anything is removed: an empty or
    oversized list, a duplicate, or an entry that is not a linked worktree of
    a policy checkout refuses the batch. After that each worktree is removed
    in turn, and one that git refuses (it has changes) does not stop the rest;
    any failure makes the operation fail at the end, naming every outcome.
    """
    text = _workspace_text(policy, p["list_file"], "list_file")
    entries = [line for line in (raw.strip() for raw in text.splitlines()) if line]
    if not entries:
        raise GitRefused("the worktree list is empty")
    if len(entries) > MAX_WORKTREE_REMOVE_BATCH:
        raise GitRefused(
            f"the worktree list names {len(entries)} worktrees; at most {MAX_WORKTREE_REMOVE_BATCH} per call"
        )
    worktrees: list[Worktree] = []
    seen: set[Path] = set()
    for entry in entries:
        try:
            worktree = _linked_worktree(git, entry, policy)
        except GitRefused as exc:
            raise GitRefused(f"{entry!r}: {exc}; nothing was removed") from None
        if worktree.path in seen:
            raise GitRefused(f"{str(worktree.path)!r} is listed more than once; nothing was removed")
        seen.add(worktree.path)
        worktrees.append(worktree)
    lines: list[str] = []
    failed = 0
    for worktree in worktrees:
        try:
            lines.append(_remove_worktree(git, worktree, dry_run))
        except GitRefused as exc:
            failed += 1
            lines.append(f"refused {worktree.path}: {exc}")
        except GitFailed as exc:
            failed += 1
            reason = (exc.stderr or exc.stdout).strip().splitlines()
            lines.append(f"refused {worktree.path}: {reason[-1] if reason else exc}")
    if dry_run:
        return "\n".join(lines)
    summary = f"removed {len(worktrees) - failed} of {len(worktrees)} worktrees"
    if failed:
        raise GitRefused("\n".join([*lines, summary]))
    return "\n".join([*lines, summary])


def _workspace_text(policy: GitPolicy, value: str, what: str) -> str:
    """A UTF-8 text file read from the policy's workspace (see `ops.read_body`)."""
    from .ops import ParamError, read_body

    if policy.workspace is None:
        raise GitRefused(f"the policy names no workspace, so no {what} file can be read")
    try:
        data = read_body(_param(value, what), workspace=policy.workspace)
    except ParamError as exc:
        raise GitRefused(str(exc)) from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise GitRefused(f"the {what} file is not UTF-8 text") from None
    if "\x00" in text:
        raise GitRefused(f"the {what} file holds a NUL character")
    return text


def _stage_paths(worktree: Worktree, text: str) -> list[str]:
    """The paths of a `git-stage` list: relative, inside the worktree, one per line."""
    paths = [line for line in (raw.strip() for raw in text.splitlines()) if line]
    if not paths:
        raise GitRefused("the path list is empty")
    if len(paths) > MAX_STAGE_PATHS:
        raise GitRefused(f"the path list names {len(paths)} paths; at most {MAX_STAGE_PATHS} per call")
    for path in paths:
        parts = Path(path).parts
        if path.startswith(("-", "/", ":")) or ".." in parts or ".git" in map(_path_key, parts):
            raise GitRefused(
                f"{path!r} is not a plain relative path inside the worktree "
                "(no leading '-', '/' or ':', no '..', nothing under .git)"
            )
        resolved = os.path.abspath(worktree.path / path)
        if os.path.commonpath([str(worktree.path), resolved]) != str(worktree.path):
            raise GitRefused(f"{path!r} resolves outside {str(worktree.path)!r}")
    return paths


#: Names the agent sandbox does not let commands read, so `git-stage` does not
#: store their content in the object store, which they can read.
UNREADABLE_NAMES = (".env", ".env.local", ".env.*.local")


def _working_file(git: Git, worktree: Worktree, path: str) -> tuple[int, bytes] | None:
    """The ``st_mode`` and content of ``path`` (a symlink's is its target text); None when it is not there.

    Opened one directory at a time from the worktree's own descriptor, never
    following a symlink, so the content is that of a file inside the worktree
    whatever a directory on the path is replaced with meanwhile.
    """
    *directories, name = Path(path).parts
    fd = os.dup(git.anchor(worktree.path))
    try:
        for directory in directories:
            try:
                child = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                # A file or a symlink where a directory was: nothing of the worktree is at this path.
                if exc.errno in (errno.ENOTDIR, errno.ELOOP):
                    return None
                raise
            os.close(fd)
            fd = child
        found = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(found.st_mode):
            return found.st_mode, os.fsencode(os.readlink(name, dir_fd=fd))
        if stat.S_ISREG(found.st_mode):
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(handle, "rb") as stream:
                found = os.fstat(stream.fileno())
                if stat.S_ISREG(found.st_mode):
                    return found.st_mode, stream.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GitRefused(f"{path!r} cannot be read: {exc.strerror}") from None
    finally:
        os.close(fd)
    raise GitRefused(f"{path!r} is not a file or a symlink; list the files of a directory one by one")


def _core_flag(git: Git, worktree: Worktree, key: str, default: bool) -> bool:
    """A boolean ``core.*`` setting, as git reads it in ``worktree``."""
    found = git._call(worktree.path, "config", "--bool", "--get", f"core.{key}")[1]
    return (found.stdout or "").strip() == "true" if found.returncode == 0 else default


def _index_mode(st_mode: int, tracked: str | None, *, file_mode: bool, symlinks: bool) -> str:
    """The mode git records for a file: from the file, or from its entry where the file system cannot tell."""
    if stat.S_ISLNK(st_mode):
        return "120000"
    if not symlinks and tracked == "120000":
        return tracked
    if not file_mode:
        return "100755" if tracked == "100755" else "100644"
    return "100755" if st_mode & stat.S_IXUSR else "100644"


def stage_paths(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Stage exactly the files listed in a workspace file.

    `git add` opens each path by name, one after another, so a directory
    replaced by a symlink meanwhile would lead it out of the worktree. Each file
    is read here instead (`_working_file`), stored with ``git hash-object``, and
    entered into the index by its object name, all in one ``git update-index``.
    """
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    paths = [
        "/".join(Path(path).parts)
        for path in _stage_paths(worktree, _workspace_text(policy, p["paths_file"], "paths_file"))
    ]
    # As `git add` does with the names it is given.
    if _core_flag(git, worktree, "precomposeunicode", False):
        paths = [unicodedata.normalize("NFC", path) for path in paths]
    index = {path: (tag, mode) for tag, mode, _oid, _stage, path in _index_entries(git, worktree)}
    new = [path for path in paths if path not in index]
    if new:
        # A tracked file is staged whatever the user's ignore rules say; a new one they cover is not.
        # Literal pathspecs: a listed path is a name, never a glob or `:(magic)`.
        ignored = git.run(
            worktree.path, "--literal-pathspecs", "ls-files", "-z", "--others", "--ignored",
            "--exclude-standard", "--", *new,
        )  # fmt: skip
        if ignored:
            raise GitRefused(f"an ignore rule covers {ignored.strip(chr(0)).replace(chr(0), ', ')}")
        if _core_flag(git, worktree, "ignorecase", False):
            folded = {path.casefold(): path for path in index}
            for path in new:
                if path.casefold() in folded:
                    raise GitRefused(f"{path!r} is tracked as {folded[path.casefold()]!r}; list that name")
    file_mode = _core_flag(git, worktree, "filemode", True)
    symlinks = _core_flag(git, worktree, "symlinks", True)
    args = ["update-index", "-z", "--index-info"]
    records = []
    for path in paths:
        tag, tracked = index.get(path, ("", None))
        parts = path.split("/")
        inside = ["/".join(parts[:n]) for n in range(1, len(parts))]
        if any(index.get(directory, ("", ""))[1] == "160000" for directory in inside):
            raise GitRefused(f"{path!r} is inside a submodule")
        found = _working_file(git, worktree, path)
        if found is None:
            if tracked is None:
                raise GitRefused(f"{path!r} is neither a file in the worktree nor tracked")
            if tag in ("S", "s"):
                raise GitRefused(f"{path!r} is left out by a sparse checkout; it is not a deletion")
            records.append(f"0 {'0' * (hashlib.new(git.object_format).digest_size * 2)}\t{path}\0")
            continue
        st_mode, content = found
        if any(fnmatch.fnmatchcase(_path_key(parts[-1]), name) for name in UNREADABLE_NAMES):
            raise GitRefused(f"{path!r} is a file the sandbox does not let commands read; stage it yourself")
        if dry_run:
            continue
        mode = _index_mode(st_mode, tracked, file_mode=file_mode, symlinks=symlinks)
        # `--path` applies the user's line-ending settings, as `git add` does; a symlink's text gets none.
        named = [] if mode == "120000" else ["--path", path]
        oid = git.run_bytes(worktree.path, "hash-object", "-w", "--stdin", *named, stdin=content)
        records.append(f"{mode} {oid.decode('ascii').strip()}\t{path}\0")
    if dry_run:
        return " ".join(git.argv(worktree.path, *args)) + f"  # {', '.join(paths)}"
    check_repository_config(git, worktree)
    git.run_bytes(worktree.path, *args, stdin="".join(records))
    return f"staged {len(paths)} path(s) in {worktree.path}"


def _require_checked(git: Git, policy: GitPolicy, worktree: Worktree) -> None:
    """Refuse a staged change whose content the sandboxed checks did not pass.

    `vetted-op-checks` records, per path, the content it checked; every staged
    path must be in that record with the same content. The record sits in the
    workspace, which sandboxed commands can write, so this keeps an agent
    honest the way CI does; it is not a proof against one forging it.
    """
    from .checks import DELETED, SITE_HOOKS_SKIPPED, stamp_path
    from .checks import PROG as CHECKS

    assert policy.workspace is not None  # the message file was read from it
    hint = f"run `{CHECKS} {worktree.path} <workspace>/<paths_file>` in the sandbox, then stage again"
    path = stamp_path(policy.workspace, worktree.path)
    try:
        data = read_regular_file(path)
    except (OSError, TamperedPath) as exc:
        raise GitRefused(f"the checks record {str(path)!r} cannot be read ({exc}): {hint}") from None
    if data is None:
        raise GitRefused(f"no checks were recorded for {str(worktree.path)!r}: {hint}")
    try:
        record = json.loads(data.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        raise GitRefused(f"the checks record {str(path)!r} is not valid JSON: {hint}") from None
    files = record.get("files") if isinstance(record, dict) else None
    if not isinstance(files, dict):
        raise GitRefused(f"the checks record {str(path)!r} lists no files: {hint}")
    if record.get("checks") == SITE_HOOKS_SKIPPED and policy.site_hooks != "skip":
        raise GitRefused(
            "the checks record says the site's hooks were skipped, and this policy does not allow that "
            '([git] site_hooks = "skip", in a records-site policy only); run the checks with the hooks instead'
        )
    staged = [
        p
        for p in git.run(worktree.path, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0")
        if p
    ]
    unchecked = []
    for staged_path in staged:
        entry = git.run(worktree.path, "--literal-pathspecs", "ls-files", "--stage", "-z", "--", staged_path)
        blob = entry.split()[1] if entry.strip("\0").strip() else DELETED
        if files.get(staged_path) != blob:
            unchecked.append(staged_path)
    if unchecked:
        shown = ", ".join(unchecked[:10]) + (" …" if len(unchecked) > 10 else "")
        raise GitRefused(f"the checks did not pass these staged paths as they are now: {shown}; {hint}")


def commit_staged(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Commit what is staged, with a message from a workspace file, signed per the user's own config."""
    worktree = resolve_worktree(git, p["worktree"], policy)
    check_repository_config(git, worktree)
    message = _workspace_text(policy, p["message_file"], "message_file").strip()
    if not message:
        raise GitRefused("the commit message is empty")
    if len(message) > MAX_COMMIT_MESSAGE:
        raise GitRefused(f"the commit message is longer than {MAX_COMMIT_MESSAGE} characters")
    branch = current_branch(git, worktree)
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; commit on a topic branch")
    if git.ok(worktree.path, "diff", "--cached", "--quiet"):
        raise GitRefused("nothing is staged; stage the change first (git-stage)")
    _refuse_pending_stash(git, worktree)
    _require_checked(git, policy, worktree)
    # No hook runs (`core.hooksPath=/dev/null`, `--no-verify`): the pre-commit
    # checks are working-tree code, so `vetted-op-checks` runs them in the
    # sandbox before this call, and `_require_checked` refuses a staged change
    # they did not pass. Signing follows the user's global git configuration,
    # which is theirs; the repository's cannot change it.
    # Something is staged, as checked above; --allow-empty keeps git from reporting
    # the working tree's state, which enters a submodule, should that change.
    args = ["commit", "--no-verify", "--allow-empty", "--cleanup=strip", "-m", message]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args[:-1], "<message from message_file>"))
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    commit = git.run(worktree.path, "rev-parse", "HEAD").strip()
    return f"committed {commit} on {branch} in {worktree.path}"


def fetch_upstream(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Fetch one upstream branch into ``refs/remotes/<upstream_remote>/<branch>``."""
    worktree = resolve_worktree(git, p["checkout"], policy, "checkout")
    check_repository_config(git, worktree)
    branch = branch_name(git, worktree.path, p["branch"], "branch")
    # The URL comes from the policy, never from a remote the repository configures.
    ref = f"refs/remotes/{policy.upstream_remote}/{branch}"
    args = [
        "fetch",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-write-fetch-head",
        policy.push_url(policy.upstream_repo),
        f"+refs/heads/{branch}:{ref}",
    ]
    if dry_run:
        return " ".join(git.argv(worktree.path, *args))
    check_repository_config(git, worktree)
    git.run(worktree.path, *args)
    head = git.run(worktree.path, "rev-parse", ref).strip()
    return f"fetched {policy.upstream_repo} {branch} into {ref} at {head}"


def _strip_framework_identifiers(text: str) -> str:
    """``text`` with each exact framework name (``FRAMEWORK_IDENTIFIERS``) replaced by a space.

    Whole names only, case-sensitive, longest first: ``cve-tool`` is not cut out of
    ``cve-tool-x``, nor ``cve-allocate`` out of ``xcve-allocate``. The same rule as the
    publication guard's ``stripFrameworkIdentifiers``.
    """
    from .forbidden_terms import FRAMEWORK_IDENTIFIERS

    for name in sorted(FRAMEWORK_IDENTIFIERS, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9_:-]){re.escape(name)}(?![A-Za-z0-9_-])", " ", text)
    return text


def _forbidden_hits(text: str, *, framework: bool = False) -> list[str]:
    """The labels of the never-publish terms in ``text``.

    With ``framework`` (the policy's upstream is the framework repository itself) the
    framework's own skill and tool names are cut out first, so they cannot trip a term by
    themselves, and the labels in ``FRAMEWORK_ALLOWED_TERMS`` (the bare record word) are not
    reported; ``ALWAYS_SCANNED_TERMS`` (a CVE id, security-fix framing) are still matched on
    the text as written, and every other term is still matched.
    """
    from .forbidden_terms import ALWAYS_SCANNED_TERMS, DEFAULT_TERMS, FRAMEWORK_ALLOWED_TERMS

    scanned = _strip_framework_identifiers(text) if framework else text
    allowed = set(FRAMEWORK_ALLOWED_TERMS) - set(ALWAYS_SCANNED_TERMS) if framework else set()
    return [
        label
        for label, pattern in DEFAULT_TERMS
        if label not in allowed
        and re.search(pattern, text if label in ALWAYS_SCANNED_TERMS else scanned, re.IGNORECASE)
    ]


def pr_create(git: Git, policy: GitPolicy, p: dict[str, str], dry_run: bool) -> str:
    """Open a pull request from ``<fork>:<branch>`` against the policy's ``pr_base`` upstream."""
    if policy.fork_repo is None:
        raise GitRefused("the policy names no [git] fork, so no pull request can be opened from one")
    worktree = resolve_worktree(git, p["checkout"], policy, "checkout")
    check_repository_config(git, worktree)
    branch = branch_name(git, worktree.path, p["branch"], "branch")
    if is_protected(branch, policy):
        raise GitRefused(f"{branch!r} is a protected branch; open pull requests from a topic branch")
    # The title travels on the command line, not in a file, so the confirmation
    # the user approves shows exactly the title that will be published.
    title = _param(p["title"], "title").strip()
    if not title or len(title) > 256 or any(unicodedata.category(c).startswith("C") for c in title):
        raise GitRefused("the title must be one line of 1 to 256 printable characters")
    body = _workspace_text(policy, p["body_file"], "body_file")
    # A pull request is public. The same terms the publication guard refuses in
    # any public text are refused here, so a security detail cannot reach the
    # upstream repository through a file the guard does not read. A policy for a
    # repository of published records lets the record's identifier through
    # (`published_terms`, from `PUBLISHABLE_TERMS` only), and only for a branch
    # that changes nothing outside `published_paths`; every other term stays.
    # On the framework repository itself, its own skill and tool names (`generate-cve-json`)
    # and the bare record word (`FRAMEWORK_ALLOWED_TERMS`) may be named: the target is the
    # approved policy's upstream, never the text.
    from .forbidden_terms import FRAMEWORK_REPO

    framework = policy.upstream_repo.lower() == FRAMEWORK_REPO
    found = set(_forbidden_hits(title, framework=framework) + _forbidden_hits(body, framework=framework))
    hits = sorted(found - set(policy.published_terms))
    if hits:
        raise GitRefused(
            "the pull request text contains terms that are never published before disclosure: "
            f"{', '.join(hits)}; describe the change in neutral functional terms"
        )
    exempted = sorted(found & set(policy.published_terms))
    if exempted and not dry_run:
        try:
            _published_paths_only(git, policy, worktree.path, branch)
        except GitRefused as exc:
            raise GitRefused(
                "the pull request text contains terms that are never published before disclosure: "
                f"{', '.join(exempted)}, and the policy's exemption does not apply: {exc}"
            ) from None
    head = f"{policy.fork_repo.split('/', 1)[0]}:{branch}"
    argv = [
        "gh",
        "api",
        "--hostname",
        policy.host,
        "--method",
        "POST",
        f"repos/{policy.upstream_repo}/pulls",
        "-f",
        f"head={head}",
        "-f",
        f"base={policy.pr_base}",
        "-f",
        f"title={title}",
        "-F",
        "body=@-",
        "--jq",
        ".html_url",
    ]
    if dry_run:
        return " ".join([*argv[:-4], "-F", "body=@<body_file>", *argv[-2:]])
    completed = git.gh_runner(argv, clean_env(), body)
    if completed.returncode != 0:
        raise GitFailed(argv[:7], completed.returncode, completed.stderr or "", completed.stdout or "")
    return f"opened {completed.stdout.strip()} ({head} -> {policy.upstream_repo} {policy.pr_base})"


OPS: dict[str, GitOp] = {
    op.name: op
    for op in (
        GitOp(
            "git-push-branch",
            ("checkout", "branch", "target", "remote_branch", "expected"),
            "push local <branch> to <remote_branch> of the fork or upstream; <expected> is the "
            "remote branch's current full SHA, or 'new'. No hook runs: run the pre-push checks "
            "in the sandbox first",
            push_branch,
        ),
        GitOp(
            "git-delete-fork-branch",
            ("checkout", "branch", "expected"),
            "delete <branch> on the policy's fork once the forge reports it as the head of a merged pull "
            "request against upstream at exactly <expected>; never a protected branch, leased on <expected>",
            delete_fork_branch,
        ),
        GitOp(
            "git-push-pr-head",
            ("worktree", "branch", "number", "head_repo", "head_branch", "expected"),
            "fast-forward <head_branch> of <head_repo>, the head of upstream pull request <number>, "
            "from <expected> (its full SHA) to local <branch>: refused unless the forge reports that "
            "head, a fork allows maintainer edits, and <branch> adds at most "
            f"{MAX_FIXUP_COMMITS} non-merge commits. No hook runs: run the pre-push checks in the "
            "sandbox first",
            push_pr_head,
        ),
        GitOp(
            "git-fast-forward-pr",
            ("checkout", "number", "expected"),
            "land upstream pull request <number> by fast-forwarding its base, a [git] fast_forward_bases "
            "branch, to its head <expected> (its full SHA): refused unless the forge reports the pull request "
            "open at <expected>, the base's upstream tip is an ancestor of it, every commit between them is "
            "signed by a key you trust (your keyring or allowed-signers file), none changes a workflow, a local "
            "action, .asf.yaml or a harness file unless it is a verified pick of the same upstream change, and "
            "every required check of the base reports success on it. Never forced. No hook runs: run the pre-push checks in the sandbox first",
            fast_forward_pr,
        ),
        GitOp(
            "git-worktree-sync",
            ("worktree", "commit"),
            "move a clean linked worktree's branch to <commit> (reset --keep); refused when <commit> "
            "changes a file that steers the agent harness in its own commits, as for git-switch. The "
            "main checkout only fast-forwards its pr_base to a commit in upstream's history",
            worktree_sync,
        ),
        GitOp(
            "git-rebase",
            ("worktree", "onto", "expected"),
            "rebase the clean topic branch checked out in <worktree> onto <onto>, a full SHA on a "
            "branch git-fetch brought in; <expected> is the branch's current full SHA. Re-signs per "
            "the user's global git config; refused when a replayed commit changes a file that steers "
            "the agent harness; on a conflict, changes nothing and names the conflicting paths",
            rebase_onto,
        ),
        GitOp(
            "git-cherry-pick",
            ("worktree", "commit", "expected"),
            "replay one plain <commit> onto the clean topic branch checked out in <worktree>; <expected> is "
            "the branch's current full SHA. Signs per the user's global git config, and when that signs, "
            "<commit> must already carry the user's signature; refused when <commit> changes a file that "
            "steers the agent harness; on a conflict, aborts and names the paths",
            cherry_pick,
        ),
        GitOp(
            "git-backport-pick",
            ("worktree", "commit", "expected"),
            "replay one plain <commit> of the upstream pr_base (fetched by the operation) onto the clean "
            "topic branch checked out in <worktree> with -x, keeping its author; <expected> is the branch's "
            "current full SHA. Signs per the user's global git config; refused when <commit> is not on "
            "upstream or changes a file that steers the agent harness; on a conflict, aborts and names the paths",
            backport_pick,
        ),
        GitOp(
            "git-merge-upstream",
            ("worktree", "onto", "expected", "pr"),
            "merge <onto>, a full SHA on the upstream pr_base (fetched by the operation), into the clean "
            "topic branch checked out in <worktree>; <expected> is the branch's current full SHA, <pr> the "
            "pull request whose branch it is ('none' for your own). A signed merge commit with a fixed "
            "message; when you sign, only your commits (on top of the pull request's head) must carry "
            "your signature. Refused when the branch and upstream both change a file that steers the agent "
            "harness. On a conflict, aborts and names the conflicting paths",
            merge_upstream,
        ),
        GitOp(
            "git-switch",
            ("worktree", "branch"),
            "switch a clean working tree to an existing local <branch>; refused when the branch's own "
            "commits change a file that steers the agent harness (.claude/, hooks, skills, the policy)",
            switch_branch,
        ),
        GitOp(
            "git-switch-create",
            ("worktree", "branch"),
            "create a new topic <branch> at upstream's pr_base, asked of the policy's URL now, and switch "
            "the clean working tree to it, with git-switch's checks; never a protected or existing branch",
            switch_create,
        ),
        GitOp(
            "git-worktree-add",
            ("checkout", "path", "branch", "start"),
            "create a linked worktree at <path> on a new <branch> starting at <start>; refused when "
            "<start> changes a file that steers the agent harness in its own commits, as for git-switch",
            worktree_add,
        ),
        GitOp(
            "git-worktree-remove",
            ("worktree",),
            "remove a linked worktree that has no changes",
            worktree_remove,
        ),
        GitOp(
            "git-worktree-remove-batch",
            ("list_file",),
            "remove the linked worktrees listed, one path per line, in <list_file> (a workspace file; "
            f"at most {MAX_WORKTREE_REMOVE_BATCH}), each as git-worktree-remove does. The whole list is "
            "checked before anything is removed; a worktree with changes is kept and the rest still go, "
            "and the operation then fails naming each outcome",
            worktree_remove_batch,
        ),
        GitOp(
            "git-stage",
            ("worktree", "paths_file"),
            "stage exactly the relative paths listed, one per line, in <paths_file> (a workspace "
            "file): files and symlinks only, never a directory, read without following a symlink; "
            "nothing outside the worktree",
            stage_paths,
        ),
        GitOp(
            "git-commit",
            ("worktree", "message_file"),
            "commit what is staged on the current (non-protected) branch, message from <message_file> "
            "(a workspace file), signed per the user's global git config. No hook runs out here: "
            "refused unless `vetted-op-checks` passed every staged path, as it is now, in the sandbox",
            commit_staged,
        ),
        GitOp(
            "git-fetch",
            ("checkout", "branch"),
            "fetch upstream <branch> into refs/remotes/<upstream_remote>/<branch>, from the policy's "
            "upstream URL",
            fetch_upstream,
        ),
        GitOp(
            "git-pr-create",
            ("checkout", "branch", "title", "body_file"),
            "open a pull request from <fork>:<branch> against the upstream's pr_base; <title> on the "
            "command line (so the confirmation shows it), body from a workspace file; refused if "
            "either holds a never-publish term",
            pr_create,
        ),
    )
}


def main(argv: list[str] | None = None, *, git: Git | None = None) -> int:
    """The ``vetted-op-git`` console script."""
    raw = list(sys.argv[1:] if argv is None else argv)
    # allow_abbrev=False: every long option is matched exactly, as the `--caller`
    # count below assumes; a prefix such as `--call` is an argparse error.
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Run one fixed, policy-scoped git operation outside the sandbox. No pass-through arguments.",
        allow_abbrev=False,
    )
    parser.add_argument("--caller", help="the skill or plugin invoking this operation")
    parser.add_argument("--dry-run", action="store_true", help="validate, print the git command, run nothing")
    parser.add_argument(
        "--policy-from",
        metavar="DIR",
        type=Path,
        default=None,
        help="discover the policy from this absolute directory instead of the working directory",
    )
    parser.add_argument("operation", nargs="?", help="operation name, or 'list-ops' / 'policy'")
    parser.add_argument("params", nargs="*", help="operation parameters, positionally")
    args = parser.parse_args(raw)

    if args.operation in (None, "list-ops"):
        for name, entry in sorted(OPS.items()):
            print(f"write  {name:<22} {' '.join(entry.params)}\n        {entry.summary}")
        return EXIT_OK

    for option in ("--caller", "--policy-from"):
        if sum(1 for a in raw if a == option or a.startswith(f"{option}=")) > 1:
            print(f"{PROG}: refused: {option} given more than once", file=sys.stderr)
            return EXIT_POLICY

    # Where the policy is discovered: the working directory, or the directory
    # `--policy-from` names. Either is the caller's choice, and either way only
    # a policy the user approved acts (`load`'s ``approved_only``), so naming it
    # widens nothing; it lets a session in one repository reach the policy of
    # another (a site repository) and shows that choice in the confirmed command.
    base: Path | None = None
    if args.policy_from is not None:
        try:
            base = policy_from_checkout(args.policy_from)
        except ConfigError as exc:
            print(f"{PROG}: refused: {exc}", file=sys.stderr)
            return EXIT_POLICY

    # Like every entry point that runs outside the sandbox: only a policy the user
    # placed in the approved directory themselves drives git. A dry run against
    # one that is not approved yet still checks its parameters, but runs no git
    # command at all: even read-only git, out here, is steered by that policy.
    approved = True
    try:
        try:
            config = load(cwd=base, approved_only=args.operation != "policy")
        except ConfigError:
            if not args.dry_run:
                raise
            config = load(cwd=base, approved_only=False)
            approved = False
        if base is not None:
            check_policy_from_upstream(config, base)
        policy = git_policy(config) if base is None else git_policy(config, base)
    except ConfigError as exc:
        print(f"{PROG}: config error: {exc}", file=sys.stderr)
        return EXIT_POLICY

    if args.operation == "policy":
        print(describe(config))
        print(describe_git(config, policy))
        return EXIT_OK

    if not args.caller:
        print(f"{PROG}: --caller is required for any operation", file=sys.stderr)
        return EXIT_USAGE

    op = OPS.get(args.operation)
    try:
        if op is None:
            raise GitRefused(f"unknown operation {args.operation!r}; see '{PROG} list-ops'")
        permitted = config.ops_for(args.caller)
        if op.name not in permitted:
            raise GitRefused(
                f"caller {args.caller!r} is not permitted to run {op.name!r}; "
                f"permitted: {', '.join(sorted(permitted)) or '(none)'}"
            )
        if len(args.params) != len(op.params):
            raise GitRefused(
                f"operation {op.name!r} takes {len(op.params)} parameter(s) ({', '.join(op.params)}), "
                f"got {len(args.params)}"
            )
        params = dict(zip(op.params, args.params, strict=True))
        for name, value in params.items():
            _param(value, name)
        if not approved:
            print(
                f"{PROG}: dry run against a policy that is not approved: the parameters are well formed; "
                "no git command was run. Approve the policy to see the command it would run."
            )
            return EXIT_OK
        # Even an approved dry run can query the forge or run git ls-remote.
        try:
            agent_identity.bind("dispatch", op.name)
        except agent_identity.IdentityError:
            raise GitRefused("identity adapter refused dispatch") from None
        runner = git or Git()
        try:
            print(op.run(runner, policy, params, args.dry_run))
        finally:
            runner.close()
    except (GitRefused, ConfigError) as exc:
        print(f"{PROG}: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    except GitFailed as exc:
        sys.stderr.write(exc.stdout)
        sys.stderr.write(exc.stderr)
        print(f"{PROG}: {op.name if op else args.operation} failed: {exc}", file=sys.stderr)
        return EXIT_COMMAND
    return EXIT_OK
