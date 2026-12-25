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
Configuration loading for the vetted-op surface.

The config is the *policy*: which repositories the operations act on, which
label / milestone / column values are permitted, and which caller may invoke
which operation. It is adopter-owned data, read from the adopter repo, and is
never supplied on the command line — a caller cannot widen its own policy.
"""

import hashlib
import json
import os
import re
import shlex
import tomllib
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import layers, policy_source
from .home import account_home
from .policy_source import ConfigError, symlink_free
from .tracker_backends import PLATFORMS, TrackerBackend, backend_dir

#: `owner/name`, conservative on both halves.
_REPO = policy_source.REPO_SLUG
#: A Jira project key.
_JIRA_KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,30}$")
#: A Jira user name (server) or account ID (cloud): one token, never an option.
_JIRA_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@:+-]{0,127}$")

DEFAULT_RELATIVE_PATH = policy_source.DEFAULT_RELATIVE_PATH
#: The same policy in a personal layer, for a maintainer whose project has not
#: adopted Magpie. It grants nothing `--config` does not: the policy supplies
#: data only, never code (see `tracker_backends`).
PERSONAL_RELATIVE_PATH = policy_source.PERSONAL_RELATIVE_PATH
#: Where the user keeps the policies the write entry points may act on, under
#: the account's home directory. Outside every sandbox-writable root, and
#: `Edit`-denied, so neither a sandboxed command nor the agent's file tools can
#: put a policy there; a renamed directory or a symlink elsewhere cannot either.
APPROVED_RELATIVE_DIR = policy_source.APPROVED_RELATIVE_DIR
#: The operator's own ``[git]`` values (see `git_ops.operator_git_table`), kept
#: beside the approved policies but never one of them.
OPERATOR_GIT_FILE = policy_source.OPERATOR_GIT_FILE

#: `values.<key>_patterns` adds full-match patterns to the enum list `<key>`.
PATTERNS_SUFFIX = "_patterns"
#: The enum keys a pattern may widen. Milestones are minted on a schedule and
#: have no syntax of their own to check. Upstream labels come in families
#: (`area:*`, `kind:*`): a value a pattern admits must also be a plain name
#: (`ops._pattern_value_ok`), which keeps the quote out of a `label:"…"` search
#: qualifier and the comma out of `gh`'s label lists. The tracker's `labels` and
#: the assignees are not here: tracker labels drive the security lifecycle, and a
#: login has its own format check, so both stay listed by name.
PATTERN_KEYS = frozenset({"milestones", "upstream_labels"})

#: ``values.upstream_labels_from_repo = true`` also admits, as a plain name, any
#: label the upstream repository already defines, read live just before the call.
LABELS_FROM_REPO = "upstream_labels_from_repo"
#: ``values.upstream_labels_guarded``: patterns (searched, case as written) for
#: the labels that make the forge do something — start CI with the project's
#: secrets, merge, release, backport, deploy. A label a write would add or remove
#: that matches one is admitted only when ``upstream_labels`` names it exactly,
#: never through a pattern or the repository's own list. An empty list turns the
#: guard off; leaving the key out keeps `DEFAULT_LABEL_GUARDS`.
LABELS_GUARDED = "upstream_labels_guarded"
DEFAULT_LABEL_GUARDS = (
    r"(?i)\bci\b",
    r"(?i)\btest(s|ing)?\b",
    r"(?i)merg",
    r"(?i)release|releasing",
    r"(?i)backport",
    r"(?i)deploy",
)

#: ``[approval] private_tracker_writes``: how writes to the private tracker are
#: approved. ``each`` (the default) keeps one confirmation per call and turns
#: `vetted-op-tracker-batch` off; ``batch`` turns it on, so a checked manifest of
#: tracker writes runs under one confirmation; ``none`` also turns it on and
#: records that the adopter allows the batch entry point without a prompt. The
#: prompt itself comes from the harness's permission rules, never from this tool,
#: so ``batch`` and ``none`` act alike here (see `batch.py`).
PRIVATE_TRACKER_WRITES = ("each", "batch", "none")


def cast_patterns(raw: object, key: str) -> list[str]:
    """
    Check one ``values.<key>_patterns`` entry: a list of compilable patterns.

    An empty pattern, or one that matches the empty string, would accept any
    value (``.*``) or none worth having; both are refused, so a pattern is
    always a real constraint the policy's author wrote on purpose.
    """
    name = f"values.{key}{PATTERNS_SUFFIX}"
    if key not in PATTERN_KEYS:
        raise ConfigError(f"{name}: only {sorted(PATTERN_KEYS)} may be widened by patterns")
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise ConfigError(f"{name} must be a list of regular-expression strings")
    for pattern in raw:
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{name}: {pattern!r} is not a valid regular expression ({exc})") from None
        if compiled.fullmatch(""):
            raise ConfigError(f"{name}: {pattern!r} matches the empty string, so it constrains nothing")
    return list(raw)


def cast_label_guards(raw: object) -> list[str]:
    """Check ``values.upstream_labels_guarded``: a list of compilable patterns (possibly empty)."""
    name = f"values.{LABELS_GUARDED}"
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise ConfigError(f"{name} must be a list of regular-expression strings")
    for pattern in raw:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{name}: {pattern!r} is not a valid regular expression ({exc})") from None
    return list(raw)


def approved_dir() -> Path:
    """The directory of approved policies the entry points act on."""
    return account_home() / APPROVED_RELATIVE_DIR


def checkout_root(base: Path) -> Path:
    """The checkout ``base``'s approval belongs to; a worktree's is its main checkout's."""
    return policy_source.checkout_root(base, main_worktree=layers.main_worktree)


def approved_copy_name(base: Path) -> str:
    """The file name of the approved copy for the checkout discovery ran from (`policy_source`)."""
    return policy_source.approved_copy_name(checkout_root(base))


def _approved(data: bytes, base: Path) -> bool:
    """Whether ``data`` is byte-for-byte the approved copy of ``base``'s checkout."""
    return policy_source.is_approved(data, approved_dir(), checkout_root(base))


def _expand_home(raw: str) -> Path:
    """`~` and `~/…` against `account_home`, not `$HOME`."""
    if raw == "~":
        return account_home()
    if raw.startswith("~/"):
        return account_home() / raw[2:]
    return Path(raw)


def candidates(base: Path) -> list[Path]:
    """Where the policy is looked for, first match wins: committed, then personal.

    Delegates to `policy_source.candidates`, which is also what `agent-guard`
    resolves a label write's target with; the layers come from `layers` here
    because that walk is each package's own (and is pinned cross-package).
    """
    return policy_source.candidates(base, layers.personal_layers(base))


@dataclass(frozen=True)
class Config:
    """Resolved, validated policy."""

    #: The private tracker, when the policy declares one. Optional: an adopter
    #: whose skills only touch public work has no tracker to name, and requiring
    #: one would make every operation — including upstream-only reads — fail at
    #: load time over a value they never use. Operations that address the tracker
    #: refuse individually instead; see `_tracker` in ops.py.
    tracker_repo: str | None
    upstream_repo: str
    workspace: Path
    #: Enum name -> permitted values. Board columns map name -> option id.
    values: dict[str, object]
    #: Endpoint name -> URL. Defaults are provided for canonical OSV/CVE APIs.
    endpoints: dict[str, str]
    #: Caller name -> permitted operation names.
    callers: dict[str, frozenset[str]]
    #: The non-GitHub security tracker, when ``[tracker] platform`` selects one.
    #: ``None`` means GitHub: tracker operations run their ``gh`` builders.
    tracker_backend: TrackerBackend | None = None
    #: The raw ``[git]`` table, validated by `git_ops.git_policy` for `vetted-op-git`.
    git: object = None
    #: The raw ``[cloud]`` table, validated by `cloud.cloud_policy` for `vetted-op-cloud`.
    cloud: object = None
    #: ``[approval] private_tracker_writes``, one of `PRIVATE_TRACKER_WRITES`.
    private_tracker_writes: str = "each"
    #: SHA-256 of the policy file's bytes: binds a checked batch to the very
    #: policy (and so the approved copy) it was checked against.
    policy_sha256: str = ""
    #: The policy file this was loaded from (the discovered one, not its approved copy).
    policy_path: Path | None = None
    #: The directory discovery started from; names the approved copy (`approved_copy`).
    base: Path | None = None
    #: Whether these very bytes are this checkout's approved copy: decided once,
    #: in `load`, from the data that was parsed, never by reading the file again.
    approved: bool = False

    def approved_copy(self) -> Path | None:
        """Where the user's approval command copies this policy to, slug filled in."""
        if self.base is None:
            return None
        return approved_dir() / approved_copy_name(self.base)

    def as_mapping(self) -> dict[str, object]:
        """The mapping handed to an operation's ``build`` callable."""
        merged: dict[str, object] = dict(self.values)
        merged.update(self.endpoints)
        merged["tracker_repo"] = self.tracker_repo
        merged["upstream_repo"] = self.upstream_repo
        return merged

    def enum_patterns(self, key: str) -> list[re.Pattern[str]]:
        """
        The full-match patterns ``values.<key>_patterns`` adds to ``key``'s list.

        A pattern widens what an enum-gated parameter accepts without a policy
        edit per value: a release train that cuts a dated milestone every two
        weeks declares ``milestones_patterns = ['Providers \\d{4}-\\d{2}-\\d{2}']``
        once instead of re-approving the policy for each wave. The patterns are
        compiled and checked when the policy loads, so here they are known good.
        """
        raw = self.values.get(f"{key}{PATTERNS_SUFFIX}")
        if raw is None:
            return []
        return [re.compile(p) for p in cast_patterns(raw, key)]

    def labels_from_repo(self) -> bool:
        """Whether a label the upstream already defines is admitted (`LABELS_FROM_REPO`)."""
        return self.values.get(LABELS_FROM_REPO) is True

    def label_guards(self) -> list[re.Pattern[str]]:
        """The guarded-label patterns (`LABELS_GUARDED`), or the defaults when the key is absent."""
        raw = self.values.get(LABELS_GUARDED)
        return [re.compile(p) for p in (DEFAULT_LABEL_GUARDS if raw is None else cast_label_guards(raw))]

    def enum_values(self, key: str) -> list[str]:
        raw = self.values.get(key)
        if raw is None and f"{key}{PATTERNS_SUFFIX}" in self.values:
            # Patterns alone are a complete declaration: nothing is listed by name.
            return []
        if raw is None:
            raise ConfigError(f"config declares no {key!r} list, so no operation may use it")
        if isinstance(raw, dict):
            return sorted(raw)
        if isinstance(raw, list) and all(isinstance(v, str) for v in raw):
            return list(raw)
        raise ConfigError(f"config key {key!r} must be a list of strings or a table")

    def ops_for(self, caller: str) -> frozenset[str]:
        try:
            return self.callers[caller]
        except KeyError:
            known = ", ".join(sorted(self.callers)) or "(none)"
            raise ConfigError(
                f"caller {caller!r} is not declared in the config; declared callers: {known}"
            ) from None


def _require_repo(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not _REPO.fullmatch(value):
        raise ConfigError(f"{key!r} must be an 'owner/name' string, got {value!r}")
    return value


def _optional_repo(raw: dict[str, object], key: str) -> str | None:
    """Validate a repo that the policy may legitimately omit.

    Absent is allowed; present-but-malformed is not. Silently ignoring a
    typo'd repo would point operations somewhere unintended, which is the one
    outcome this dispatcher exists to prevent.
    """
    if key not in raw:
        return None
    return _require_repo(raw, key)


def _absolute_dir(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ConfigError(f"[tracker] needs {key!r} (an absolute path)")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ConfigError(f"[tracker] {key!r} must be absolute, got {value!r}")
    return str(path)


def _one_line(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip() or "\n" in value or value.startswith("-"):
        raise ConfigError(f"[tracker] needs {key!r} as one line not starting with '-', got {value!r}")
    return value.strip()


#: URL schemes an SVN repository root may use.
_SVN_SCHEMES = ("http", "https", "svn", "svn+ssh", "file")


def _svn_repos_root(raw: dict[str, object]) -> str:
    """The optional ``svn_repos_root`` of a local-files tracker.

    One URL with no spaces: an http, https, svn or svn+ssh URL with a host, or
    a file:// URL with a path; no query or fragment, no password, and a user
    name only in an svn+ssh URL.
    """
    if "svn_repos_root" not in raw:
        return ""
    value = _one_line(raw, "svn_repos_root")
    bad = ConfigError(
        "[tracker] svn_repos_root must be a repository root URL "
        f"({', '.join(s + '://' for s in _SVN_SCHEMES)}; no query, fragment or password, "
        f"a user name only with svn+ssh), got {value!r}"
    )
    if any(c.isspace() for c in value) or "?" in value or "#" in value:
        raise bad
    try:
        parts = urllib.parse.urlsplit(value)
        port_ok = parts.port is None or parts.port > 0
    except ValueError:
        raise bad from None
    if parts.scheme not in _SVN_SCHEMES or not value.lower().startswith(parts.scheme + "://") or not port_ok:
        raise bad
    # svn reports an svn+ssh root with the user name it was checked out with,
    # so svn+ssh may carry one; no other scheme may, and none a password.
    if "@" in parts.netloc and (
        parts.scheme != "svn+ssh"
        or parts.password is not None
        or not parts.username
        or parts.netloc.count("@") > 1
    ):
        raise bad
    if parts.scheme == "file":
        if parts.netloc not in ("", "localhost") or not parts.path.strip("/"):
            raise bad
    elif not parts.hostname:
        raise bad
    return value.rstrip("/")


#: An scp-style ``user@host.tld:path`` push URL.
_SCP_LIKE = re.compile(r"(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}:(?!/)\S+")


def _git_push_url(raw: dict[str, object]) -> str:
    """The optional ``git_push_url`` of a local-files tracker.

    An https or ssh URL with a host and a path, or the scp-style form; no
    whitespace, query, fragment or password.
    """
    if "git_push_url" not in raw:
        return ""
    value = _one_line(raw, "git_push_url")
    try:
        parts = urllib.parse.urlsplit(value)
        ok = (
            parts.scheme in ("https", "ssh")
            and bool(parts.hostname)
            and (parts.port is None or parts.port > 0)
            and parts.password is None
            and bool(parts.path.strip("/"))
            and not any(c.isspace() or c in "?#" for c in value)
        )
    except ValueError:
        ok = False
    if not ok and ("://" in value or not _SCP_LIKE.fullmatch(value)):
        raise ConfigError(
            "[tracker] git_push_url must be the tracker's push URL "
            f"(https://, ssh:// or user@host:path; no query, fragment or password), got {value!r}"
        )
    return value.rstrip("/")


def _tracker_backend(raw: object) -> TrackerBackend | None:
    """
    Validate the optional ``[tracker]`` table.

    Only data comes from the policy — the backend's pinned target. The program
    and the backend's code are fixed in tracker_backends.py (the tool directory
    installed beside vetted-ops), so no policy — including one an agent wrote
    and passed with --config — can choose code to run.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("[tracker] must be a table")
    platform = raw.get("platform", "github")
    if platform not in PLATFORMS:
        raise ConfigError(f"[tracker] platform must be one of {', '.join(PLATFORMS)}, got {platform!r}")
    if platform == "github":
        return None
    if "project" in raw:
        raise ConfigError(
            "[tracker] no longer takes 'project': the backend runs from the tool directory "
            "installed beside vetted-ops, never from a path a policy names"
        )
    trusted = backend_dir(platform)
    if not (trusted / "pyproject.toml").is_file():
        raise ConfigError(
            f"the {platform} tracker backend is not installed beside vetted-ops (expected {trusted}); "
            "re-run the secure-setup install or update to copy it"
        )
    project = str(trusted)
    if platform == "local-files":
        return TrackerBackend(
            platform=platform,
            project=project,
            root=_absolute_dir(raw, "root"),
            svn_repos_root=_svn_repos_root(raw),
            git_push_url=_git_push_url(raw),
        )
    url = _one_line(raw, "jira_url")
    if not url.startswith("https://"):
        raise ConfigError(f"[tracker] jira_url must use https://, got {url!r}")
    key = _one_line(raw, "jira_project")
    if not _JIRA_KEY.fullmatch(key):
        raise ConfigError(f"[tracker] jira_project must be a Jira project key, got {key!r}")
    authors = raw.get("jira_rollup_authors", [])
    if not isinstance(authors, list) or not all(
        isinstance(a, str) and _JIRA_USER.fullmatch(a) for a in authors
    ):
        raise ConfigError(
            f"[tracker] jira_rollup_authors must be a list of Jira user names or account IDs, got {authors!r}"
        )
    deployment = raw.get("jira_deployment", "server")
    if deployment not in ("server", "cloud"):
        raise ConfigError(f"[tracker] jira_deployment must be server or cloud, got {deployment!r}")
    return TrackerBackend(
        platform=platform,
        project=project,
        jira_url=url.rstrip("/"),
        jira_project=key,
        jira_security_level=_one_line(raw, "jira_security_level"),
        jira_issue_type=_one_line(raw, "jira_issue_type") if "jira_issue_type" in raw else "Bug",
        jira_cloud=deployment == "cloud",
        jira_rollup_authors=tuple(authors),
    )


def _approval(raw: object) -> str:
    """Validate the optional ``[approval]`` table; return ``private_tracker_writes``."""
    if raw is None:
        return "each"
    if not isinstance(raw, dict):
        raise ConfigError("[approval] must be a table")
    unknown = sorted(set(raw) - {"private_tracker_writes"})
    if unknown:
        raise ConfigError(f"[approval] takes only 'private_tracker_writes', got {', '.join(unknown)}")
    value = raw.get("private_tracker_writes", "each")
    if value not in PRIVATE_TRACKER_WRITES:
        raise ConfigError(
            f"[approval] private_tracker_writes must be one of {', '.join(PRIVATE_TRACKER_WRITES)}, "
            f"got {value!r}"
        )
    return str(value)


def _discover(base: Path) -> tuple[Path, bytes]:
    """The policy that takes effect for ``base`` — see `policy_source.discover`."""
    return policy_source.discover(base, layers.personal_layers(base))


def _discover_optional(
    base: Path, *, reader: Callable[[Path], bytes | None] = policy_source.read_regular_file
) -> tuple[Path, bytes] | None:
    """The discovered policy and its bytes, ``None`` when there is none (``reader``: see `policy_source`)."""
    return policy_source.discover_optional(base, layers.personal_layers(base), reader=reader)


#: The approval command, run from the checkout in the user's own terminal. The
#: literal `~` is for their shell; it names the same stable path every skill uses.
APPROVE_ENTRY = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve"


def approval_command(base: Path) -> str:
    """The command the user runs in their own terminal to approve ``base``'s checkout.

    It runs from the main checkout, the only place a policy is approved from:
    `vetted-op-approve` shows the main checkout's policy (or its diff against the
    approved copy), asks, and writes the copy; it refuses without a terminal.
    """
    return f"cd {shlex.quote(str(checkout_root(base)))} && {APPROVE_ENTRY}"


def worktree_note(base: Path) -> str:
    """For a linked worktree, why its own policy is never the one approved; else empty."""
    root = checkout_root(base)
    if root == Path(os.path.realpath(base)):
        return ""
    return (
        f"This is a worktree of {root}, whose policy is authoritative: a worktree acts only while its "
        "policy is byte for byte the one approved there, so a change to the policy takes effect once it "
        "is in the main checkout and approved from there. "
    )


def _main_policy(base: Path) -> tuple[Path, bytes] | None:
    """The main checkout's policy, or ``None`` when there is none or it cannot be read."""
    try:
        return _discover_optional(checkout_root(base))
    except ConfigError, OSError:
        return None


def manual_approval_command(base: Path) -> str | None:
    """The same approval done by hand: the main checkout's policy copied to its name.

    ``None`` when the main checkout holds no policy it can read.
    """
    found = _main_policy(base)
    if found is None:
        return None
    root = approved_dir()
    return " && ".join(
        [
            shlex.join(["mkdir", "-p", str(root)]),
            shlex.join(["cp", str(found[0]), str(root / approved_copy_name(base))]),
        ]
    )


def approval_status(cwd: Path | None = None) -> dict[str, object]:
    """Whether the entry points would act on the policy discovered from ``cwd``.

    The same discovery and the same byte-for-byte comparison `load` applies with
    ``approved_only``, without parsing the policy or acting on it. It reports
    two paths, one boolean, the approval command and a note, never a file's content, so
    a sandboxed agent that cannot read `approved_dir` learns only whether an
    approval is stale. It takes no explicit path: discovery only, so it cannot
    be pointed at an arbitrary file to learn whether it exists or matches an
    approved policy.
    """
    base = (cwd or Path.cwd()).resolve()
    found = _discover_optional(base)
    approved = found is not None and _approved(found[1], base)
    # What the user runs to approve it, so a skill shows that rather than
    # deriving the checkout's copy name itself.
    command = approval_command(base) if found else None
    note = None
    if found is not None and not approved and worktree_note(base):
        main = _main_policy(base)
        if main is None or main[1] != found[1]:
            # Approving the main checkout would not cover this worktree's policy.
            command, note = None, worktree_note(base).strip()
    return {
        "policy": str(found[0]) if found else None,
        "approved": approved,
        "approved_dir": str(approved_dir()),
        "approve_command": command,
        "note": note,
    }


def unapproved_policy_error(policy: Path, base: Path) -> ConfigError:
    """The refusal for a policy that is not this checkout's approved copy, with the approval commands."""
    by_hand = manual_approval_command(base)
    return ConfigError(
        f"the policy at {policy} is not an approved copy for this checkout in {approved_dir()}; "
        "the vetted-ops entry points run outside the sandbox, so they act only on a policy you "
        "approved yourself. "
        + worktree_note(base)
        + "In your own terminal, review and approve it with: "
        + approval_command(base)
        + (f" (or by hand: {by_hand})" if by_hand else "")
        + "; repeat after every change to the policy"
    )


def load(
    path: Path | None = None,
    *,
    cwd: Path | None = None,
    approved_only: bool = False,
    source: policy_source.Source | None = None,
) -> Config:
    """Load and validate the policy.

    ``approved_only`` is for the entry points running an operation, which run outside the
    sandbox: the policy found must be byte-for-byte the copy the user placed in
    `approved_dir` for this checkout (`approved_copy_name`; a linked worktree
    is held to its main checkout's). The working directory is the caller's choice,
    so whatever discovery finds there, a planted copy included, is only ever a
    policy the user already approved for that checkout.

    ``source`` is a resolution already made by `policy_source.resolve` — the
    ``--policy-from`` path resolves once per invocation and validates the
    same bytes it compared with the approved copy.
    """
    if source is not None and path is not None:
        raise ConfigError("an explicit config path and a resolved source exclude each other")
    base = source.base if source is not None else (cwd or Path.cwd()).resolve()
    raw: dict[str, object] | None = None
    if path is not None:
        if approved_only:
            raise ConfigError("an explicit config path is not accepted where only an approved policy may act")
        resolved = path
        if not resolved.is_file():
            raise ConfigError(f"no vetted-ops config at {resolved}")
        data = resolved.read_bytes()
    elif source is not None:
        resolved, data = source.policy, source.data
    else:
        resolved, data = _discover(base)

    # An explicit path is never an approved policy; a discovered one is when
    # these bytes match the checkout's approved copy.
    approved = path is None and _approved(data, base)
    if approved_only and not approved:
        raise unapproved_policy_error(resolved, base)

    if raw is None:
        try:
            # A resolved source parses here, after the approval check, from the
            # bytes that were discovered — not from a second read of the path.
            raw = source.raw if source is not None else tomllib.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"the vetted-ops config at {resolved} is not valid TOML: {exc}") from None

    repos = raw.get("repos")
    if not isinstance(repos, dict):
        raise ConfigError("config needs a [repos] table declaring at least 'upstream'")

    workspace_raw = raw.get("workspace")
    if not isinstance(workspace_raw, str) or not workspace_raw:
        raise ConfigError("config needs a top-level 'workspace' path for body files")
    # Made absolute without following links, then refused if a symlink sits
    # anywhere on it: a workspace resolved through a link (the directory swapped
    # for one pointing at ~/.ssh, say) would turn private files into bodies.
    workspace = Path(os.path.abspath(base / _expand_home(workspace_raw)))
    if not symlink_free(workspace):
        raise ConfigError(
            f"the workspace {str(workspace)!r} has a symlink on its path; name its real location "
            f"({os.path.realpath(workspace)!r} if that is the one you mean)"
        )

    values_raw = raw.get("values", {})
    if not isinstance(values_raw, dict):
        raise ConfigError("[values] must be a table")
    for key, value in values_raw.items():
        if key.endswith(PATTERNS_SUFFIX):
            cast_patterns(value, key.removesuffix(PATTERNS_SUFFIX))
        elif key == LABELS_GUARDED:
            cast_label_guards(value)
        elif key == LABELS_FROM_REPO and not isinstance(value, bool):
            raise ConfigError(f"values.{LABELS_FROM_REPO} must be true or false")

    callers_raw = raw.get("callers", {})
    if not isinstance(callers_raw, dict):
        raise ConfigError("[callers] must be a table of caller -> list of operation names")

    callers: dict[str, frozenset[str]] = {}
    for name, ops in callers_raw.items():
        if not isinstance(ops, list) or not all(isinstance(o, str) for o in ops):
            raise ConfigError(f"callers.{name} must be a list of operation names")
        callers[name] = frozenset(ops)

    endpoints_raw = raw.get("endpoints", {})
    if not isinstance(endpoints_raw, dict):
        raise ConfigError("[endpoints] must be a table")

    endpoints = {
        "osv_api": "https://api.osv.dev/v1",
        "cve_services_api": "https://cveawg.mitre.org/api",
    }
    for name, url in endpoints_raw.items():
        if not isinstance(url, str):
            raise ConfigError(f"endpoints.{name} must be a URL string")
        if not url.startswith("https://"):
            raise ConfigError(f"endpoints.{name} must use the https:// scheme (got {url!r})")
        endpoints[name] = url.rstrip("/")

    return Config(
        tracker_repo=_optional_repo(repos, "tracker"),
        upstream_repo=_require_repo(repos, "upstream"),
        workspace=workspace,
        values=dict(values_raw),
        endpoints=endpoints,
        callers=callers,
        tracker_backend=_tracker_backend(raw.get("tracker")),
        git=raw.get("git"),
        cloud=raw.get("cloud"),
        private_tracker_writes=_approval(raw.get("approval")),
        policy_sha256=hashlib.sha256(data).hexdigest(),
        policy_path=Path(os.path.abspath(resolved)),
        base=base,
        approved=approved,
    )


def describe(config: Config) -> str:
    """A stable, machine-readable summary — used by `vetted-op policy`."""
    return json.dumps(
        {
            "tracker_repo": config.tracker_repo,
            "upstream_repo": config.upstream_repo,
            "workspace": str(config.workspace),
            "values": {k: (sorted(v) if isinstance(v, dict) else v) for k, v in config.values.items()},
            "endpoints": dict(sorted(config.endpoints.items())),
            "callers": {k: sorted(v) for k, v in sorted(config.callers.items())},
            "tracker_backend": (dict(vars(config.tracker_backend)) if config.tracker_backend else "github"),
            "git": config.git,
            "approval": {"private_tracker_writes": config.private_tracker_writes},
        },
        indent=2,
        sort_keys=True,
    )
