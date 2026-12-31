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

"""Check the catalogue measures that read repository files, against a local checkout.

A measure belongs to the file checks when the first entry of its
``check_kind`` is ``R`` and :data:`OWNER_OVERRIDES` does not move it
elsewhere; :func:`owner` gives the owner of every measure (the API checks
use the same rule), and :data:`CHECKS` holds one function per file measure.  When such
a measure also has an API or external part, a file part that passes yields
UNKNOWN with the setting to confirm, and a file part that fails yields GAP.

The checkout is read through :class:`repo_hardening.repo_files.Repo`: regular
files only, no symbolic links, nothing executed.  ``.asf.yaml`` is read only
when the profile is ``asf``; under any other profile the checks neither open
it nor name it.

:func:`main` is the ``repo-hardening-check-files`` command.  It reads the
``--out`` file of ``repo-hardening-select`` and writes one result record per
selected file measure.  Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import posixpath
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from repo_hardening import asf_allowlist
from repo_hardening.repo_files import (
    Repo,
    Workflow,
    action_name,
    all_steps,
    as_list,
    effective_permissions,
    incomplete_paths,
    is_false,
    is_true,
    joined,
    load_actions,
    load_workflows,
    load_yaml,
    permissions_read_only,
    permissions_write,
    run_of,
    scope_write,
    step_line,
    steps_of,
    uses_of,
    uses_path,
    with_of,
)
from repo_hardening.yaml_subset import Map, strip_comment

SCHEMA = 1
SOURCE = "files"
STATUSES = ("PASS", "GAP", "UNKNOWN")
SOURCES = {"R": "files", "A": "api", "E": "external"}
ASF_FILE = ".asf.yaml"

_MAX_ITEMS = 4
_MAX_ITEM = 140
_MAX_EVIDENCE = 480
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


#: Measures whose owner is not the first entry of their ``check_kind``.
OWNER_OVERRIDES = {"H-ASF-03": "api"}


def owner(measure: dict[str, Any]) -> str:
    """``files``, ``api`` or ``external``: the check that emits the measure's one record.

    The first entry of ``check_kind`` decides (``R`` files, ``A`` api,
    ``E`` external), unless :data:`OWNER_OVERRIDES` names the measure.
    """
    override = OWNER_OVERRIDES.get(str(measure.get("id")))
    if override:
        return override
    kinds = measure.get("check_kind") or []
    return SOURCES.get(str(kinds[0]), "external") if kinds else "external"


# -- result records -------------------------------------------------------------


def _clean(text: str, limit: int = _MAX_ITEM) -> str:
    text = _CONTROL.sub(" ", text).strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def summarize(items: list[str]) -> str:
    """Up to a few items on one line, with the count of the rest."""
    unique = list(dict.fromkeys(_clean(item) for item in items if item))
    shown = "; ".join(unique[:_MAX_ITEMS])
    if len(unique) > _MAX_ITEMS:
        shown += f" (+{len(unique) - _MAX_ITEMS} more)"
    return _clean(shown, _MAX_EVIDENCE)


def record(measure_id: str, status: str, evidence: str, confirm: str | None = None) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    result: dict[str, Any] = {"id": measure_id, "status": status, "evidence": _clean(evidence, _MAX_EVIDENCE)}
    if status == "UNKNOWN":
        result["confirm"] = _clean(confirm or "check this measure by hand", _MAX_EVIDENCE)
    return result


@dataclass
class Outcome:
    """What one check saw: gaps, parts it could not read, and the evidence of a pass."""

    gaps: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    passed: str = ""
    #: The API or external part still to confirm when the file part passes.
    confirm: str | None = None
    #: The file part itself could not be decided (no unreadable file involved).
    undecided: str | None = None
    undecided_confirm: str | None = None
    #: Extra fields copied into the result record of a PASS (H-ASF-06's ``asf_report``).
    extra: dict[str, Any] = field(default_factory=dict)
    #: Extra fields copied into the result record whatever its status (H-ASF-06's
    #: ``asf_report_notes``), so the evidence's length limit never cuts them off.
    extra_always: dict[str, Any] = field(default_factory=dict)


def finish(measure: dict[str, Any], outcome: Outcome) -> dict[str, Any]:
    result = _finish(measure, outcome)
    if result["status"] == "PASS":
        result.update(outcome.extra)
    result.update(outcome.extra_always)
    return result


def _finish(measure: dict[str, Any], outcome: Outcome) -> dict[str, Any]:
    measure_id = str(measure["id"])
    if outcome.gaps:
        evidence = summarize(outcome.gaps)
        if outcome.unreadable:
            evidence = _clean(f"{evidence}; not read: {summarize(outcome.unreadable)}", _MAX_EVIDENCE)
        return record(measure_id, "GAP", evidence)
    if outcome.unreadable:
        return record(
            measure_id,
            "UNKNOWN",
            f"could not read {summarize(outcome.unreadable)}",
            f"read by hand: {measure.get('detect', '')}",
        )
    if outcome.undecided:
        return record(measure_id, "UNKNOWN", outcome.undecided, outcome.undecided_confirm)
    if outcome.confirm:
        return record(measure_id, "UNKNOWN", f"file part passes: {outcome.passed}", outcome.confirm)
    return record(measure_id, "PASS", outcome.passed)


# -- the checkout as the checks see it -------------------------------------------


@dataclass
class Context:
    repo: Repo
    profile: str
    workflows: list[Workflow]
    actions: list[Workflow]
    _asf: tuple[Any, str | None] | None = None
    _files: list[str] | None = None
    #: Release branch to the context of its workflow and action files (those trees hold nothing else).
    branches: dict[str, Context] = field(default_factory=dict)
    #: The saved ASF allowlist (``actions.yml``) and sub-issue list, for H-ASF-06; ``None`` when not given.
    allowlist_text: str | None = None
    allowlist_issues: list[Any] | None = None
    #: ``owner/repo`` of the audited repository, for the marker of the sub-issue comment.
    repository: str | None = None
    #: The release branches the maintainer confirmed; one without a branch root was never read.
    confirmed: list[str] = field(default_factory=list)
    #: The default branch's name, when given; it is never one of the release *branches*.
    default_branch: str | None = None
    #: The default branch's workflow and action files as read from upstream, for H-ASF-06 only;
    #: every other check reads the checkout.
    default_upstream: Context | None = None
    #: Branch roots whose directory carries the ``files`` command's incomplete marker, to the paths not read.
    incomplete: dict[str, list[str]] = field(default_factory=dict)
    today: date = field(default_factory=date.today)

    @classmethod
    def load(
        cls,
        root: Path,
        profile: str,
        branch_roots: dict[str, Path] | None = None,
        default_branch: str | None = None,
    ) -> Context:
        repo = Repo(root)
        ctx = cls(repo, profile, load_workflows(repo), load_actions(repo))
        ctx.default_branch = default_branch or None
        for name, branch_root in (branch_roots or {}).items():
            missed = incomplete_paths(branch_root)
            if missed is not None:
                # Some of its files were not read: the branch counts as not read at all.
                ctx.incomplete[name] = missed
                continue
            branch_repo = Repo(branch_root)
            loaded = cls(branch_repo, profile, load_workflows(branch_repo), load_actions(branch_repo))
            if name == ctx.default_branch:
                ctx.default_upstream = loaded
            else:
                ctx.branches[name] = loaded
        return ctx

    @property
    def release_branches(self) -> list[str]:
        return sorted(self.branches)

    def unread_branches(self) -> list[str]:
        """A line per release branch whose files were not read, or not all of them, for ``Outcome.unreadable``."""
        names = [*self.confirmed, *(n for n in self.incomplete if n != self.default_branch)]
        return [self.unread_line(name) for name in dict.fromkeys(names) if name not in self.branches]

    def unread_line(self, name: str) -> str:
        if name in self.incomplete:
            return f"{name}: not every workflow file was read ({', '.join(self.incomplete[name])})"
        return f"{name}: the branch's workflow files were not read"

    @property
    def readable(self) -> list[Workflow]:
        return [w for w in self.workflows if w.error is None]

    @property
    def readable_all(self) -> list[Workflow]:
        return [w for w in self.workflows + self.actions if w.error is None]

    def unreadable(self, include_actions: bool = True) -> list[str]:
        files = self.workflows + (self.actions if include_actions else [])
        return [f"{w.path} ({w.error})" for w in files if w.error is not None]

    def files(self) -> list[str]:
        if self._files is None:
            self._files = sorted(self.repo.walk(4))
        return self._files

    def asf_yaml(self) -> tuple[Any, str | None]:
        """``(data, error)`` of ``.asf.yaml``; only ever called under the ``asf`` profile."""
        if self.profile != "asf":
            raise RuntimeError(".asf.yaml is read only under the asf profile")
        if self._asf is None:
            self._asf = load_yaml(self.repo, ASF_FILE)
        return self._asf

    def publishing(self) -> list[Workflow]:
        return [w for w in self.readable if is_publishing(w)]


Check = Callable[[Context], Outcome]
CHECKS: dict[str, Check] = {}


def check(measure_id: str) -> Callable[[Check], Check]:
    def register(func: Check) -> Check:
        CHECKS[measure_id] = func
        return func

    return register


# -- shared detectors --------------------------------------------------------------

SECRET_REF = re.compile(r"\bsecrets\.(?!GITHUB_TOKEN\b)[A-Za-z_][\w-]*|\bsecrets\[")
ANY_SECRET = re.compile(r"\bsecrets\.[A-Za-z_]|\bsecrets\[|\bgithub\.token\b")
SHA_REF = re.compile(r"@[0-9a-f]{40}$")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}")

PUBLISH_RUN = re.compile(
    r"\b(twine\s+upload|npm\s+publish|yarn\s+(npm\s+)?publish|pnpm\s+publish|docker\s+push|podman\s+push"
    r"|cargo\s+publish|gem\s+push|mvn\b[^\n]*\bdeploy\b|gradlew?\b[^\n]*\bpublish|gh\s+release\s+(create|upload)"
    r"|uv\s+publish|poetry\s+publish|flit\s+publish|hatch\s+publish|helm\s+push|aws\s+s3\s+(cp|sync)"
    r"|gsutil\s+(-m\s+)?(cp|rsync)|gcloud\s+storage\s+(cp|rsync)|az\s+storage\s+blob\s+upload|crane\s+(push|copy|cp)"
    r"|skopeo\s+copy|oras\s+push|buildx\s+imagetools\s+create)\b"
)
PUBLISH_ACTIONS = frozenset(
    {
        "pypa/gh-action-pypi-publish",
        "softprops/action-gh-release",
        "ncipollo/release-action",
        "js-devtools/npm-publish",
        "actions/deploy-pages",
        "peaceiris/actions-gh-pages",
        "google-github-actions/upload-cloud-storage",
    }
)
BUILD_RUN = re.compile(
    r"\b(python3?\s+-m\s+build|uv\s+build|poetry\s+build|hatch\s+build|flit\s+build|npm\s+(ci|install|run\s+build)"
    r"|yarn\s+(install|build)|pnpm\s+(install|build)|mvn\b|gradlew?\b|\./gradlew\b|make\b|cargo\s+build|go\s+build"
    r"|docker\s+build|podman\s+build|buildx\s+build|pip3?\s+install|bazel\s+build)"
)
BUILD_ACTIONS = frozenset({"docker/build-push-action"})
PUSH_ACTIONS = frozenset(
    {
        "stefanzweifel/git-auto-commit-action",
        "ad-m/github-push-action",
        "endbug/add-and-commit",
        "s0/git-publish-subdir-action",
    }
)
PR_ACTIONS = frozenset({"peter-evans/create-pull-request"})
CLOUD_LOGIN = frozenset(
    {"aws-actions/configure-aws-credentials", "google-github-actions/auth", "azure/login"}
)
CLOUD_STATIC_INPUTS = frozenset(
    {"aws-access-key-id", "aws-secret-access-key", "credentials_json", "creds", "client-secret"}
)
CLOUD_SECRET = re.compile(
    r"\bsecrets\.\w*(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|SA_KEY|SERVICE_ACCOUNT_KEY"
    r"|GCP_CREDENTIALS|GOOGLE_CREDENTIALS|GOOGLE_APPLICATION_CREDENTIALS|AZURE_CREDENTIALS|AZURE_CLIENT_SECRET"
    r"|ARM_CLIENT_SECRET)\w*",
    re.IGNORECASE,
)
GIT_PUSH = re.compile(r"\bgit\b[^\n]*\bpush\b")
TAG_PUSH = re.compile(r"--tags\b|refs/tags/|\btag\b|\$\{\{\s*github\.ref_name", re.IGNORECASE)
PR_CREATE = re.compile(r"\bgh\s+pr\s+create\b|\bhub\s+pull-request\b")


def step_publishes(step: Map) -> bool:
    name = action_name(uses_of(step))
    if name in PUBLISH_ACTIONS:
        return True
    if name == "docker/build-push-action" and is_true(with_of(step).get("push")):
        return True
    return bool(PUBLISH_RUN.search(run_of(step)))


def job_publishes(job: Map) -> bool:
    return any(step_publishes(step) for step in steps_of(job))


def is_publishing(workflow: Workflow) -> bool:
    triggers = workflow.triggers
    if "release" in triggers:
        return True
    push = triggers.get("push")
    if isinstance(push, dict) and "tags" in push:
        return True
    return any(job_publishes(job) for _, job in workflow.jobs())


def step_builds(step: Map) -> bool:
    return action_name(uses_of(step)) in BUILD_ACTIONS or bool(BUILD_RUN.search(run_of(step)))


def job_pushes(job: Map, include_tags: bool = True) -> bool:
    for step in steps_of(job):
        name = action_name(uses_of(step))
        if name in PUSH_ACTIONS or name in PR_ACTIONS or name == "peaceiris/actions-gh-pages":
            return True
        for line in run_of(step).splitlines():
            if GIT_PUSH.search(line) and (include_tags or not TAG_PUSH.search(line)):
                return True
    return False


def job_direct_sync(job: Map) -> tuple[bool, bool]:
    """``(pushes content, opens a PR)`` for one job; tag pushes are not content."""
    pushes = False
    opens_pr = False
    for step in steps_of(job):
        name = action_name(uses_of(step))
        if name in PUSH_ACTIONS:
            pushes = True
        if name in PR_ACTIONS:
            opens_pr = True
        run = run_of(step)
        if PR_CREATE.search(run):
            opens_pr = True
        for line in run.splitlines():
            if GIT_PUSH.search(line) and not TAG_PUSH.search(line):
                pushes = True
    return pushes, opens_pr


def job_where(workflow: Workflow, job_id: str) -> str:
    return f"{workflow.where(workflow.job_line(job_id))} job {job_id}"


def step_where(workflow: Workflow, job_id: str, step: Map, key: str = "uses") -> str:
    where = workflow.where(step_line(step, key))
    return f"{where} job {job_id}" if job_id else where


def job_secret_text(workflow: Workflow, job: Map) -> str:
    """The job's own text plus the workflow-level env, which every job sees."""
    return joined(job) + "\n" + joined(workflow.data.get("env"))


def cloud_logins(ctx: Context) -> list[tuple[Workflow, str, Map | None, Map]]:
    return [item for item in all_steps(ctx.readable_all) if action_name(uses_of(item[3])) in CLOUD_LOGIN]


# -- unpinned installs -----------------------------------------------------------------

_SEGMENT_END = r"[^\n;&|]*"
_PIP = re.compile(
    r"(?:\bpython3?\s+-m\s+pip|\buv\s+pip|\bpip3?|\bpipx|\buv\s+tool)\s+install\b(" + _SEGMENT_END + ")"
)
_NPM = re.compile(r"\b(?:npm|pnpm|yarn)\s+(?:install|i|add)\b(" + _SEGMENT_END + ")")
_NPX = re.compile(r"\b(?:npx|pnpx|bunx)\s+((?:-\S+\s+)*)([^\s;&|]+)")
_UVX = re.compile(r"\buvx\s+((?:--?\S+\s+)*)([^\s;&|]+)")
_GO = re.compile(r"\bgo\s+install\s+((?:-\S+\s+)*)([^\s;&|]+)")
_CARGO = re.compile(r"\bcargo\s+install\b(" + _SEGMENT_END + ")")
_GEM = re.compile(r"\bgem\s+install\b(" + _SEGMENT_END + ")")
_PIP_VALUE_OPTIONS = frozenset(
    {
        "-r",
        "--requirement",
        "-c",
        "--constraint",
        "-e",
        "--editable",
        "-i",
        "--index-url",
        "--extra-index-url",
        "-t",
        "--target",
        "--prefix",
        "--root",
        "--python",
        "-p",
        "-f",
        "--find-links",
        "--python-version",
        "--platform",
        "--with",
        "--from",
    }
)


def _tokens(segment: str) -> list[str]:
    return [token.strip("'\"") for token in segment.split()]


def _pathlike(token: str) -> bool:
    return (
        token in (".", "..")
        or token.startswith(("./", "../", "/", "~", "file:"))
        or token.endswith((".whl", ".tar.gz", ".zip", ".txt"))
        or "$" in token
        or "{" in token
    )


def unpinned_installs(run: str) -> list[str]:
    """Package installs in a ``run:`` script that name a package without a version."""
    found: list[str] = []
    for match in _PIP.finditer(run):
        tokens = _tokens(match.group(1))
        skip = False
        for token in tokens:
            if skip:
                skip = False
                continue
            if token in _PIP_VALUE_OPTIONS:
                skip = True
                continue
            if token.startswith("-") or _pathlike(token):
                continue
            if "==" not in token and "@" not in token:
                found.append(f"pip install {token}")
    for match in _NPM.finditer(run):
        packages = [t for t in _tokens(match.group(1)) if not t.startswith("-")]
        if not packages:
            found.append("npm install without the lock file (npm ci)")
        found.extend(f"npm install {t}" for t in packages if not _pathlike(t) and not re.search(r".@\d", t))
    for regex, label in ((_NPX, "npx"), (_UVX, "uvx")):
        for match in regex.finditer(run):
            token = match.group(2).strip("'\"")
            if not _pathlike(token) and not re.search(r".@\d|==", token):
                found.append(f"{label} {token}")
    for match in _GO.finditer(run):
        token = match.group(2)
        if not _pathlike(token) and not re.search(r"@(v\d|[0-9a-f]{7,})", token):
            found.append(f"go install {token}")
    for regex, label, pin in ((_CARGO, "cargo", ("--version", "--vers")), (_GEM, "gem", ("-v", "--version"))):
        for match in regex.finditer(run):
            tokens = _tokens(match.group(1))
            if not any(t in pin or "@" in t for t in tokens):
                names = [t for t in tokens if not t.startswith("-") and not _pathlike(t)]
                found.extend(f"{label} install {name}" for name in names[:1])
    return found


def install_gaps(ctx: Context) -> list[str]:
    gaps: list[str] = []
    for workflow, job_id, _job, step in all_steps(ctx.readable_all):
        for item in unpinned_installs(run_of(step)):
            gaps.append(f"{step_where(workflow, job_id, step, 'run')}: unpinned {item}")
    return gaps


# -- the branch measures -------------------------------------------------------------------

_GATE_IF = re.compile(r"\balways\(\)|!\s*cancelled\(\)")
_NEEDS_RESULT = re.compile(
    r"\bneeds\b[^\n]*\bresult\b|toJSON\(\s*needs\s*\)|contains\(\s*needs\.", re.IGNORECASE
)


@check("H-BR-05")
def check_ci_gate(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    pr_workflows = [w for w in ctx.readable if w.is_pr_triggered()]
    if not pr_workflows:
        outcome.gaps.append("no workflow runs on pull requests, so no CI gate can be required")
        return outcome
    gates: list[str] = []
    weak: list[str] = []
    for workflow in pr_workflows:
        for job_id, job in workflow.jobs():
            needs = as_list(job.get("needs"))
            if len(needs) < 2:
                continue
            condition = str(job.get("if") or "")
            body = joined(job)
            if _GATE_IF.search(condition) and _NEEDS_RESULT.search(body):
                gates.append(job_where(workflow, job_id))
            else:
                weak.append(job_where(workflow, job_id))
    if gates:
        outcome.passed = (
            f"gate job that runs always and fails on the results of its needs: {summarize(gates)}"
        )
    elif weak:
        outcome.gaps.extend(
            f"{where}: gate job is skipped, not failed, when a job it needs fails (no if: always() "
            "with a check of needs.*.result)"
            for where in weak
        )
    else:
        outcome.gaps.append("no gate job collects the pull request jobs into one required result")
    return outcome


_CODEOWNERS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
_RELEASE_SCRIPT = re.compile(
    r"(^|/)(release|publish)[^/]*\.(sh|py|ps1|bash)$|(^|/)(dev/)?release/[^/]+$", re.I
)
_SETTINGS_FILES = (".github/settings.yml", ".github/dependabot.yml", ".github/dependabot.yaml")


def _codeowners_regex(pattern: str) -> re.Pattern[str]:
    directory = pattern.endswith("/")
    body = pattern.strip("/")
    anchored = pattern.startswith("/") or "/" in body
    out = ""
    index = 0
    while index < len(body):
        if body.startswith("**/", index):
            out += "(?:.*/)?"
            index += 3
        elif body.startswith("/**", index) and index + 3 == len(body):
            out += "/.*"
            index += 3
        elif body.startswith("**", index):
            out += ".*"
            index += 2
        elif body[index] == "*":
            out += "[^/]*"
            index += 1
        elif body[index] == "?":
            out += "[^/]"
            index += 1
        else:
            out += re.escape(body[index])
            index += 1
    prefix = "^" if anchored else "^(?:.*/)?"
    suffix = "/.*$" if directory else "(?:/.*)?$"
    return re.compile(prefix + out + suffix)


def codeowners_rules(text: str) -> list[tuple[re.Pattern[str], bool]]:
    """``(path regex, has owners)`` per CODEOWNERS line, in file order."""
    rules: list[tuple[re.Pattern[str], bool]] = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        rules.append((_codeowners_regex(parts[0]), len(parts) > 1))
    return rules


def owned(rules: list[tuple[re.Pattern[str], bool]], path: str) -> bool:
    result = False
    for regex, has_owners in rules:
        if regex.match(path):
            result = has_owners
    return result


@check("H-BR-06")
def check_codeowners(ctx: Context) -> Outcome:
    outcome = Outcome(
        confirm="code-owner review is required on the default branch (require_code_owner_review in its ruleset)"
    )
    rel = ctx.repo.find_first(_CODEOWNERS)
    if rel is None:
        outcome.gaps.append("no CODEOWNERS file in .github/, the root or docs/")
        return outcome
    rules = codeowners_rules(ctx.repo.read(rel) or "")
    paths = [w.path for w in ctx.workflows] or [".github/workflows/ci.yml"]
    paths += [w.path for w in ctx.actions]
    paths += [p for p in _SETTINGS_FILES if ctx.repo.is_file(p)]
    if ctx.profile == "asf" and ctx.repo.is_file(ASF_FILE):
        paths.append(ASF_FILE)
    paths += [p for p in ctx.files() if _RELEASE_SCRIPT.search(p) and not p.startswith(".github/")]
    missing = [p for p in paths if not owned(rules, p)]
    if missing:
        outcome.gaps.append(f"{rel} assigns no owner to {summarize(missing)}")
    else:
        outcome.passed = f"{rel} assigns owners to the workflow, settings and release paths"
    return outcome


# -- the workflow measures ---------------------------------------------------------------


@check("H-WF-01")
def check_permissions(ctx: Context) -> Outcome:
    outcome = Outcome(
        unreadable=ctx.unreadable(include_actions=False),
        confirm="the repository's default workflow permissions are read-only (Actions settings, "
        "default GITHUB_TOKEN permission)",
    )
    for workflow in ctx.readable:
        if "permissions" not in workflow.data:
            outcome.gaps.append(f"{workflow.path}: no top-level permissions block")
        elif not permissions_read_only(workflow.data.get("permissions")):
            line = workflow.data.line_of("permissions")
            outcome.gaps.append(f"{workflow.where(line)}: top-level permissions are not read-only")
    outcome.passed = (
        f"{len(ctx.readable)} workflows set read-only top-level permissions"
        if ctx.readable
        else "no workflows"
    )
    return outcome


_DOWNLOAD = re.compile(
    r"\bcurl\b[^\n]*(\s-[a-zA-Z]*[oO]\b|--output|--remote-name|>\s*\S|\|\s*(sudo\s+)?(tar|unzip|gunzip|sh|bash|python))"
    r"|\bwget\b|\b(Invoke-WebRequest|iwr)\b"
)
_CHECKSUM = re.compile(
    r"sha(1|224|256|384|512)sum|shasum|--checksum|Get-FileHash|gpg\s+--verify|cosign\s+verify|minisign|sha256:",
    re.IGNORECASE,
)


def _images(job: Map) -> Iterator[tuple[str, int]]:
    container = job.get("container")
    if isinstance(container, str):
        yield container, job.line_of("container")
    elif isinstance(container, Map) and isinstance(container.get("image"), str):
        yield container["image"], container.line_of("image")
    services = job.get("services")
    if isinstance(services, Map):
        for service in services.values():
            if isinstance(service, Map) and isinstance(service.get("image"), str):
                yield service["image"], service.line_of("image")


def _has_comment(workflow: Workflow, line: int) -> bool:
    lines = workflow.text.splitlines()
    if not 0 < line <= len(lines):
        return False
    raw = lines[line - 1]
    return len(strip_comment(raw)) < len(raw.rstrip()) and "#" in raw


def _uses_entries(workflow: Workflow) -> Iterator[tuple[str, str, int]]:
    """``(job id, uses, line)`` for reusable-workflow jobs and every step."""
    if workflow.kind == "action":
        for step in workflow.action_steps():
            if uses_of(step):
                yield "", uses_of(step), step.line_of("uses")
        return
    for job_id, job in workflow.jobs():
        if uses_of(job):
            yield job_id, uses_of(job), job.line_of("uses")
        for step in steps_of(job):
            if uses_of(step):
                yield job_id, uses_of(step), step.line_of("uses")


@check("H-WF-02")
def check_pinning(ctx: Context) -> Outcome:
    outcome = _pinning_gaps(ctx, "")
    outcome.unreadable.extend(ctx.unread_branches())
    for name in ctx.release_branches:
        branch = _pinning_gaps(ctx.branches[name], f"{name}: ")
        outcome.gaps.extend(branch.gaps)
        outcome.unreadable.extend(branch.unreadable)
    for name in dependabot_uncovered(ctx):
        outcome.gaps.append(f"{name}: no update bot covers this branch (H-DP-01)")
    outcome.passed = "actions are SHA-pinned with version comments, images by digest, downloads checked"
    if ctx.branches:
        undecided = dependabot_undecided(ctx)
        decided = [b for b in ctx.release_branches if b not in undecided]
        if decided:
            outcome.passed += f" (also on {', '.join(decided)})"
        if undecided:
            outcome.passed += f"; {', '.join(undecided)}: update-bot coverage undecided, see H-DP-01"
    return outcome


def _pinning_gaps(ctx: Context, prefix: str) -> Outcome:
    outcome = Outcome(unreadable=[prefix + u for u in ctx.unreadable()])
    for workflow in ctx.readable_all:
        for job_id, uses, line in _uses_entries(workflow):
            where = prefix + workflow.where(line) + (f" job {job_id}" if job_id else "")
            if uses.startswith("./"):
                continue
            if uses.startswith("docker://"):
                if not DIGEST.search(uses):
                    outcome.gaps.append(f"{where}: image {uses} is not pinned by digest")
                continue
            if not SHA_REF.search(uses):
                outcome.gaps.append(f"{where}: {uses_path(uses)} is not pinned to a commit SHA")
            elif not _has_comment(workflow, line):
                outcome.gaps.append(f"{where}: {uses_path(uses)} has no version comment")
        for job_id, job in workflow.jobs():
            for image, line in _images(job):
                if "${{" in image:
                    continue
                if not DIGEST.search(image):
                    outcome.gaps.append(
                        f"{prefix}{workflow.where(line)} job {job_id}: image {image} is not pinned by digest"
                    )
    for workflow, job_id, _job, step in all_steps(ctx.readable_all):
        run = run_of(step)
        if _DOWNLOAD.search(run) and not _CHECKSUM.search(run):
            outcome.gaps.append(
                f"{prefix}{step_where(workflow, job_id, step, 'run')}: download without a checksum check"
            )
    return outcome


@check("H-WF-03")
def check_persist_credentials(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    count = 0
    for workflow, job_id, job, step in all_steps(ctx.readable_all):
        if action_name(uses_of(step)) != "actions/checkout":
            continue
        count += 1
        if is_false(with_of(step).get("persist-credentials")):
            continue
        if job is not None and job_pushes(job):
            continue
        outcome.gaps.append(f"{step_where(workflow, job_id, step)}: checkout keeps credentials")
    outcome.passed = f"{count} checkout steps set persist-credentials: false or push"
    return outcome


_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_EVENT_REF = re.compile(r"github\.event\.[\w.\[\]'\"*-]*|github\.head_ref")
_SAFE_SUFFIX = re.compile(r"(\.number|\.id|_id|\.sha|_sha|\.run_attempt)$")


def unsafe_expressions(script: str) -> list[str]:
    """Event values expanded straight into a script (numeric IDs and SHAs excepted)."""
    found: list[str] = []
    for match in _EXPR.finditer(script):
        for ref in _EVENT_REF.findall(match.group(1)):
            if not _SAFE_SUFFIX.search(ref):
                found.append(ref)
    return found


@check("H-WF-04")
def check_triggers(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    for workflow in ctx.readable:
        if "pull_request_target" in workflow.triggers:
            outcome.gaps.append(f"{workflow.where(workflow.data.line_of('on'))}: pull_request_target trigger")
        if "workflow_run" in workflow.triggers:
            for job_id, job in workflow.jobs():
                for step in steps_of(job):
                    if action_name(uses_of(step)) != "actions/checkout":
                        continue
                    ref = joined(with_of(step).get("ref")) + joined(with_of(step).get("repository"))
                    if "workflow_run" in ref or "head_" in ref:
                        outcome.gaps.append(
                            f"{step_where(workflow, job_id, step)}: workflow_run job checks out the PR head"
                        )
    for workflow, job_id, _job, step in all_steps(ctx.readable_all):
        script = run_of(step)
        key = "run"
        if action_name(uses_of(step)) == "actions/github-script":
            script = str(with_of(step).get("script") or "")
            key = "uses"
        refs = unsafe_expressions(script)
        if refs:
            outcome.gaps.append(f"{step_where(workflow, job_id, step, key)}: {refs[0]} expanded in a script")
    outcome.passed = "no pull_request_target, no PR checkout under workflow_run, event values only via env"
    return outcome


_GUARD = re.compile(
    r"github\.repository\b|github\.repository_owner\b|head\.repo\b|head_repository\b|\.fork\b"
)
_CANCEL = re.compile(r"\bcancel\b", re.IGNORECASE)
_FORK = re.compile(r"fork|head_repository|head\.repo", re.IGNORECASE)


@check("H-WF-05")
def check_fork_guards(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    pr_jobs = [
        (workflow, job_id, job)
        for workflow in ctx.readable
        if workflow.is_pr_triggered()
        for job_id, job in workflow.jobs()
    ]
    if not pr_jobs:
        outcome.passed = "no workflow runs on pull requests"
        return outcome
    guarded = [(w, j) for w, j, job in pr_jobs if _GUARD.search(str(job.get("if") or ""))]
    if not guarded:
        outcome.undecided = "no pull request job is guarded on the repository or head repository"
        outcome.undecided_confirm = (
            "whether the repository runs workflows only for its own branches; if it does, guard each job on "
            "the repository and head repository, cancel fork runs on a schedule, and require approval for all "
            "outside contributors"
        )
        return outcome
    for workflow, job_id, job in pr_jobs:
        if not _GUARD.search(str(job.get("if") or "")):
            outcome.gaps.append(
                f"{job_where(workflow, job_id)}: no guard on the repository and head repository"
            )
    cancels = [
        w
        for w in ctx.readable
        if w.is_scheduled() and _CANCEL.search(joined(w.data.get("jobs"))) and _FORK.search(joined(w.data))
    ]
    if not cancels:
        outcome.gaps.append("no scheduled workflow cancels runs from forks")
    outcome.passed = f"pull request jobs are guarded; {cancels[0].path if cancels else ''} cancels fork runs"
    outcome.confirm = (
        "approval is required for workflow runs from all outside contributors (Actions settings)"
    )
    return outcome


_HOSTED = re.compile(r"^(ubuntu|windows|macos)-[\w.-]+$")


def _runs_on_kind(value: Any) -> str:
    """``hosted``, ``other`` or ``expression``."""
    labels = [value] if isinstance(value, str) else value if isinstance(value, list) else None
    if labels is None:
        return "other"
    labels = [str(label) for label in labels]
    if any("${{" in label for label in labels):
        return "expression"
    return "hosted" if labels and all(_HOSTED.match(label) for label in labels) else "other"


@check("H-WF-06")
def check_pr_runners(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    expressions: list[str] = []
    for workflow in ctx.readable:
        if not workflow.is_pr_triggered():
            continue
        for job_id, job in workflow.jobs():
            if uses_of(job) or "environment" in job:
                continue
            kind = _runs_on_kind(job.get("runs-on"))
            if kind == "other":
                outcome.gaps.append(
                    f"{job_where(workflow, job_id)}: PR code on a non-hosted runner with no gate"
                )
            elif kind == "expression":
                expressions.append(job_where(workflow, job_id))
    if expressions and not outcome.gaps:
        outcome.undecided = f"runs-on is an expression in {summarize(expressions)}"
        outcome.undecided_confirm = (
            "which runners those pull request jobs use, and the review gate in front of them"
        )
    outcome.passed = "pull request jobs run on GitHub-hosted runners or behind an environment"
    return outcome


@check("H-WF-07")
def check_build_publish_split(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    publishing = ctx.publishing()
    if not publishing:
        outcome.passed = "no publishing workflow"
        return outcome
    for workflow in publishing:
        for job_id, job in workflow.jobs():
            if job_publishes(job):
                if any(step_builds(step) for step in steps_of(job)):
                    outcome.gaps.append(f"{job_where(workflow, job_id)}: builds and publishes in one job")
                continue
            if SECRET_REF.search(job_secret_text(workflow, job)) or job.get("secrets") == "inherit":
                outcome.gaps.append(f"{job_where(workflow, job_id)}: build job receives secrets")
            if permissions_write(effective_permissions(workflow, job)):
                outcome.gaps.append(f"{job_where(workflow, job_id)}: build job has write permissions")
    outcome.passed = f"build and publish are separate jobs in {summarize([w.path for w in publishing])}"
    return outcome


@check("H-WF-08")
def check_secret_scope(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    for workflow in ctx.readable:
        env = workflow.data.get("env")
        if ANY_SECRET.search(joined(env)):
            outcome.gaps.append(
                f"{workflow.where(workflow.data.line_of('env'))}: workflow-level env holds a secret"
            )
        for job_id, job in workflow.jobs():
            if ANY_SECRET.search(joined(job.get("env"))):
                outcome.gaps.append(
                    f"{workflow.where(job.line_of('env'))} job {job_id}: job-level env holds a secret"
                )
    outcome.passed = "secrets are passed in step-level env or inputs only"
    return outcome


_REMOTE_EXEC = re.compile(
    r"\b(curl|wget)\b[^\n]*\|\s*(sudo\s+)?(-?\w+=\S+\s+)*(bash|zsh|dash|ksh|sh)\b"
    r"|\b(curl|wget)\b[^\n]*\|\s*(sudo\s+)?(python3?|node|perl|ruby)\b"
    r"|<\(\s*(curl|wget)\b|\$\(\s*(curl|wget)\b[^)]*\)\s*\"?\s*$|\b(iex|Invoke-Expression)\b[^\n]*(iwr|Invoke-WebRequest|DownloadString)",
    re.MULTILINE,
)


@check("H-WF-09")
def check_remote_code(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    for workflow, job_id, _job, step in all_steps(ctx.readable_all):
        if _REMOTE_EXEC.search(run_of(step)):
            outcome.gaps.append(
                f"{step_where(workflow, job_id, step, 'run')}: runs a script fetched at run time"
            )
        if action_name(uses_of(step)) == "actions/checkout":
            repository = with_of(step).get("repository")
            if isinstance(repository, str) and repository and "github.repository" not in repository:
                outcome.gaps.append(
                    f"{step_where(workflow, job_id, step)}: checks out {repository} at run time"
                )
    outcome.passed = "no script fetched and run at run time, no checkout of another repository"
    return outcome


_OTHER_REF = re.compile(r"head|workflow_run|pull_request|inputs\.|github\.event")


@check("H-WF-10")
def check_untrusted_checkout(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    seen: list[str] = []
    for workflow in ctx.readable:
        for job_id, job in workflow.jobs():
            privileged = bool(SECRET_REF.search(job_secret_text(workflow, job))) or permissions_write(
                effective_permissions(workflow, job)
            )
            if not privileged:
                continue
            for step in steps_of(job):
                if action_name(uses_of(step)) != "actions/checkout":
                    continue
                options = with_of(step)
                if not _OTHER_REF.search(joined(options.get("ref"))):
                    continue
                where = step_where(workflow, job_id, step)
                seen.append(where)
                path = options.get("path")
                if not isinstance(path, str) or path.strip() in ("", ".", "./"):
                    outcome.gaps.append(
                        f"{where}: other ref checked out into the workspace root, not a content path"
                    )
                if not is_false(options.get("persist-credentials")):
                    outcome.gaps.append(f"{where}: other ref checked out with persisted credentials")
    outcome.passed = (
        f"other refs are checked out content-only in {summarize(seen)}"
        if seen
        else "no job with credentials checks out a ref other than the triggering one"
    )
    return outcome


_PRECOMMIT = (".pre-commit-config.yaml", ".pre-commit-config.yml")


def precommit_hooks(ctx: Context) -> tuple[list[str], str | None, str | None]:
    """``(hook ids and repo URLs, file, error)`` of the pre-commit / prek configuration."""
    rel = ctx.repo.find_first(_PRECOMMIT)
    if rel is None:
        return [], None, None
    data, error = load_yaml(ctx.repo, rel)
    if error:
        return [], rel, error
    found: list[str] = []
    for repo in as_list(data.get("repos") if isinstance(data, dict) else None):
        if not isinstance(repo, dict):
            continue
        found.append(str(repo.get("repo") or ""))
        for hook in as_list(repo.get("hooks")):
            if isinstance(hook, dict):
                found.append(str(hook.get("id") or ""))
    return found, rel, None


@check("H-WF-11")
def check_zizmor(ctx: Context) -> Outcome:
    outcome = Outcome(
        unreadable=ctx.unreadable(include_actions=False),
        confirm="the zizmor job is a required status check on the default branch",
    )
    runs = [
        w.path
        for w in ctx.readable
        if w.is_pr_triggered()
        and any(
            "zizmor" in uses_of(step).lower() or "zizmor" in run_of(step)
            for _, job in w.jobs()
            for step in steps_of(job)
        )
    ]
    if not runs:
        outcome.gaps.append("no workflow runs zizmor on pull requests")
    hooks, rel, error = precommit_hooks(ctx)
    if error:
        outcome.unreadable.append(f"{rel} ({error})")
    elif not any("zizmor" in hook for hook in hooks):
        outcome.gaps.append("no zizmor hook in the pre-commit configuration")
    outcome.passed = f"zizmor runs on pull requests in {summarize(runs)} and as a {rel} hook"
    return outcome


_FIRST_PARTY = ("actions/", "github/")
_DOC_SUFFIX = (".md", ".rst", ".txt", ".adoc")


@check("H-WF-12")
def check_token_inventory(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    receivers: dict[str, str] = {}
    for workflow, job_id, _job, step in all_steps(ctx.readable_all):
        name = action_name(uses_of(step))
        if not name or name.startswith(_FIRST_PARTY):
            continue
        if ANY_SECRET.search(joined(step.get("with")) + joined(step.get("env"))):
            receivers.setdefault(name, step_where(workflow, job_id, step))
    if not receivers:
        outcome.passed = "no third-party action receives a token"
        return outcome
    docs = [
        p
        for p in ctx.files()
        if p.lower().endswith(_DOC_SUFFIX) and p.count("/") <= 3 and not p.lower().startswith("changes")
    ][:400]
    corpus = "\n".join((ctx.repo.read(p) or "").lower() for p in docs)
    missing = [f"{name} ({where})" for name, where in receivers.items() if name not in corpus]
    if missing:
        outcome.gaps.extend(
            f"{item} receives a token and is not listed in the repository docs" for item in missing
        )
    outcome.passed = f"third-party actions that receive tokens are listed: {summarize(sorted(receivers))}"
    return outcome


_SETUP_DEFAULT_CACHE = frozenset({"actions/setup-go", "astral-sh/setup-uv"})


@check("H-WF-13")
def check_release_cache(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    publishing = ctx.publishing()
    if not publishing:
        outcome.passed = "no publishing workflow"
        return outcome
    for workflow in publishing:
        for job_id, job in workflow.jobs():
            for step in steps_of(job):
                path = uses_path(uses_of(step))
                name = action_name(uses_of(step))
                options = with_of(step)
                where = step_where(workflow, job_id, step)
                if path.startswith("actions/cache"):
                    outcome.gaps.append(f"{where}: actions/cache in a publishing workflow")
                    continue
                if not name.startswith(("actions/setup-", "astral-sh/setup-")):
                    continue
                cache = options.get("cache", options.get("enable-cache"))
                if cache is None and name in _SETUP_DEFAULT_CACHE:
                    outcome.gaps.append(f"{where}: {name} caches by default in a publishing workflow")
                elif cache is not None and cache != "" and not is_false(cache):
                    outcome.gaps.append(f"{where}: {name} cache enabled in a publishing workflow")
    outcome.passed = f"no Actions cache in {summarize([w.path for w in publishing])}"
    return outcome


_DEPENDABOT = (".github/dependabot.yml", ".github/dependabot.yaml")


def _walk_keys(node: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key), value
            yield from _walk_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_keys(item)


@check("H-WF-15")
def check_external_code(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    rel = ctx.repo.find_first(_DEPENDABOT)
    if rel is not None:
        data, error = load_yaml(ctx.repo, rel)
        if error:
            outcome.unreadable.append(f"{rel} ({error})")
        elif any(
            key == "insecure-external-code-execution" and str(value).strip().lower() == "allow"
            for key, value in _walk_keys(data)
        ):
            outcome.gaps.append(f"{rel}: insecure-external-code-execution: allow")
    outcome.gaps.extend(install_gaps(ctx))
    outcome.passed = "Dependabot allows no external code execution; run steps install pinned versions"
    return outcome


# -- secrets and cloud -----------------------------------------------------------------------


@check("H-SC-03")
def check_federation(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    logins = cloud_logins(ctx)
    for workflow in ctx.readable_all:
        if workflow.kind == "workflow" and scope_write(workflow.data.get("permissions"), "id-token"):
            outcome.gaps.append(
                f"{workflow.where(workflow.data.line_of('permissions'))}: id-token: write at workflow level"
            )
        for match in CLOUD_SECRET.finditer(workflow.text):
            line = workflow.text.count("\n", 0, match.start()) + 1
            outcome.gaps.append(f"{workflow.where(line)}: cloud credential held as a secret")
    for workflow, job_id, _job, step in logins:
        where = step_where(workflow, job_id, step)
        if not SHA_REF.search(uses_of(step)):
            outcome.gaps.append(f"{where}: cloud login action not pinned to a commit SHA")
        static = sorted(CLOUD_STATIC_INPUTS & set(with_of(step)))
        if static:
            outcome.gaps.append(f"{where}: cloud login with a static credential ({static[0]})")
    outcome.passed = (
        f"cloud logins use federation from SHA-pinned actions: {summarize([s[0].path for s in logins])}"
        if logins
        else "no workflow logs in to a cloud account"
    )
    return outcome


_TF = re.compile(r"\.(tf|tofu)$")
_APPLY = re.compile(r"\b(terraform|tofu)\b([^\n]*?)\bapply\b([^\n]*)")
_PLAN = re.compile(r"\b(terraform|tofu)\b[^\n]*\bplan\b")
_EVENT_CONDITION = re.compile(r"github\.event_name\b|github\.ref\b|github\.ref_name\b")
_IAC_TOOLS = ("terraform", "tofu")


def _iac_aliases(*envs: object) -> dict[str, str]:
    """Environment variables whose value names the infrastructure tool, later scopes winning."""
    aliases: dict[str, str] = {}
    for env in envs:
        if isinstance(env, dict):
            for name, value in env.items():
                if isinstance(value, str) and value.strip() in _IAC_TOOLS:
                    aliases[str(name)] = value.strip()
                else:
                    aliases.pop(str(name), None)
    return aliases


def _resolve_iac(script: str, aliases: dict[str, str]) -> str:
    """Spell ``"$TOOL"``, ``$TOOL`` and ``${TOOL}`` as the tool a variable names."""
    for name, tool in aliases.items():
        script = re.sub(rf'"?\$(?:\{{{re.escape(name)}\}}|{re.escape(name)}\b)"?', tool, script)
    return script


def tf_modules(ctx: Context) -> dict[str, list[str]]:
    """Directory to its ``.tf`` / ``.tofu`` files."""
    modules: dict[str, list[str]] = {}
    for path in ctx.files():
        if _TF.search(path):
            directory = path.rsplit("/", 1)[0] if "/" in path else ""
            modules.setdefault(directory, []).append(path)
    return modules


def _lock_platforms(text: str) -> list[tuple[str, int]]:
    """``(provider, h1 hash count)`` per provider block of a ``.terraform.lock.hcl``."""
    found: list[tuple[str, int]] = []
    for block in re.split(r'(?m)^provider\s+"', text)[1:]:
        name = block.split('"', 1)[0]
        found.append((name, len(re.findall(r'"h1:', block))))
    return found


@check("H-CL-09")
def check_infra_code(ctx: Context) -> Outcome:
    outcome = Outcome(
        unreadable=ctx.unreadable(),
        confirm="the infrastructure code declares every cloud resource CI uses, in an access layer and a "
        "workload layer",
    )
    modules = tf_modules(ctx)
    logins = cloud_logins(ctx)
    if not modules:
        if logins:
            outcome.gaps.append(
                f"workflows log in to a cloud account ({logins[0][0].path}) and the repository holds no "
                "infrastructure code"
            )
        else:
            outcome.passed = (
                "no workflow logs in to a cloud account and the repository holds no infrastructure code"
            )
            outcome.confirm = None
        return outcome
    roots = []
    for directory, files in sorted(modules.items()):
        text = "\n".join(ctx.repo.read(f) or "" for f in files)
        if "required_providers" not in text:
            continue
        roots.append(directory or ".")
        lock_rel = f"{directory}/.terraform.lock.hcl" if directory else ".terraform.lock.hcl"
        lock = ctx.repo.read(lock_rel)
        if lock is None:
            outcome.gaps.append(f"{directory or '.'}: no committed .terraform.lock.hcl")
        else:
            single = [name for name, count in _lock_platforms(lock) if count < 2]
            if single:
                outcome.gaps.append(f"{lock_rel}: {single[0]} has checksums for one platform only")
        providers = re.findall(r"(?s)required_providers\s*\{(.*?)\n\s*\}", text)
        if providers and "version" not in "".join(providers):
            outcome.gaps.append(f"{directory or '.'}: required_providers without version constraints")
    outcome.passed = f"infrastructure code with lock files in {summarize(roots) or 'the repository'}"
    return outcome


@check("H-CL-10")
def check_plan_apply(ctx: Context) -> Outcome:
    outcome = Outcome(
        unreadable=ctx.unreadable(include_actions=False),
        confirm="the plan and apply environments have required reviewers, and each trusts its own cloud identity",
    )
    modules = tf_modules(ctx)
    applies: list[tuple[Workflow, str, Map, str]] = []
    plans: list[tuple[Workflow, str, Map]] = []
    for workflow in ctx.readable:
        for job_id, job in workflow.jobs():
            script = "\n".join(
                _resolve_iac(
                    run_of(step), _iac_aliases(workflow.data.get("env"), job.get("env"), step.get("env"))
                )
                for step in steps_of(job)
            )
            for match in _APPLY.finditer(script):
                applies.append((workflow, job_id, job, match.group(3)))
            if _PLAN.search(script):
                plans.append((workflow, job_id, job))
    if not modules and not applies:
        outcome.passed = "no infrastructure code and no apply workflow"
        outcome.confirm = None
        return outcome
    if not applies:
        outcome.gaps.append("no workflow applies the infrastructure code through a reviewed environment")
        return outcome
    for workflow, job_id, job, arguments in applies:
        where = job_where(workflow, job_id)
        if "environment" not in job:
            outcome.gaps.append(f"{where}: apply job has no environment")
        if workflow.is_pr_triggered() and not _EVENT_CONDITION.search(str(job.get("if") or "")):
            outcome.gaps.append(f"{where}: apply runs on pull requests")
        positional = [
            token for token in arguments.split() if not token.startswith("-") and token not in ("\\",)
        ]
        if not positional:
            outcome.gaps.append(f"{where}: apply does not use a saved plan file")
        plan_envs = {
            joined(plan_job.get("environment"))
            for plan_workflow, plan_id, plan_job in plans
            if plan_workflow is workflow and plan_id != job_id
        }
        if "environment" in job and joined(job.get("environment")) in plan_envs:
            outcome.gaps.append(f"{where}: plan and apply share one environment")
    outcome.passed = (
        f"apply runs from a saved plan behind an environment: {summarize([a[0].path for a in applies])}"
    )
    return outcome


_HCL_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_HCL_LINE_COMMENT = re.compile(r"(?m)^\s*(?:#|//).*$")
_BACKEND = re.compile(r'(?m)^\s*backend\s+"([^"]+)"')
_CLOUD_BLOCK = re.compile(r"(?m)^\s*cloud\s*\{")
_MODULE_START = re.compile(r'(?m)^\s*module\s+"[^"]+"\s*\{')
_SOURCE_LINE = re.compile(r'(?m)^\s*source\s*=\s*"([^"]+)"')


def _strip_hcl_comments(text: str) -> str:
    return _HCL_LINE_COMMENT.sub("", _HCL_BLOCK_COMMENT.sub("", text))


def _module_block_sources(stripped: str) -> list[str]:
    sources: list[str] = []
    for match in _MODULE_START.finditer(stripped):
        depth = 1
        pos = match.end()
        in_quote = False
        escaped = False
        while pos < len(stripped) and depth > 0:
            ch = stripped[pos]
            if in_quote:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_quote = False
            elif ch == '"':
                in_quote = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        block = stripped[match.end() : pos]
        src = _SOURCE_LINE.search(block)
        if src:
            sources.append(src.group(1))
    return sources


def _child_module_dirs(ctx: Context, modules: dict[str, list[Any]]) -> set[str]:
    children: set[str] = set()
    for directory, files in modules.items():
        base = Path(directory) if directory else Path(".")
        for file_ref in files:
            stripped = _strip_hcl_comments(ctx.repo.read(file_ref) or "")
            for source in _module_block_sources(stripped):
                if source.startswith(("./", "../")):
                    resolved = posixpath.normpath((base / source).as_posix())
                    children.add("" if resolved == "." else resolved)
    return children


@check("H-CL-11")
def check_state_backend(ctx: Context) -> Outcome:
    outcome = Outcome()
    modules = tf_modules(ctx)
    if not modules:
        outcome.passed = "no infrastructure code"
        return outcome
    children = _child_module_dirs(ctx, modules)
    roots = [(d, files) for d, files in sorted(modules.items()) if d not in children]
    if not roots:
        roots = sorted(modules.items())
    remote: set[str] = set()
    for directory, files in roots:
        label = directory or "."
        dir_backends: set[str] = set()
        for file_ref in files:
            stripped = _strip_hcl_comments(ctx.repo.read(file_ref) or "")
            for match in _BACKEND.finditer(stripped):
                dir_backends.add(match.group(1))
            if _CLOUD_BLOCK.search(stripped):
                dir_backends.add("cloud")
        if not dir_backends:
            outcome.gaps.append(f"{label}: no remote state backend configured in infrastructure code")
        elif dir_backends == {"local"}:
            outcome.gaps.append(
                f"{label}: infrastructure state uses a local backend instead of a remote backend"
            )
        else:
            if "local" in dir_backends:
                outcome.gaps.append(
                    f"{label}: some infrastructure code uses a local backend instead of a remote backend"
                )
            remote.update(b for b in dir_backends if b != "local")
    if remote:
        outcome.passed = f"remote state backend ({summarize(sorted(remote))}) configured"
        outcome.confirm = (
            "the state storage has locking, versioning and encryption enabled, and the apply identity writes it "
            "while the plan identity only reads it"
        )
    return outcome


@check("H-CL-12")
def check_drift_plan(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    if not tf_modules(ctx):
        outcome.passed = "no infrastructure code"
        return outcome
    scheduled = [
        w.path
        for w in ctx.readable
        if w.is_scheduled() and any(_PLAN.search(run_of(s)) for _, job in w.jobs() for s in steps_of(job))
    ]
    if not scheduled:
        outcome.gaps.append("no scheduled workflow runs a read-only plan of the infrastructure code")
    outcome.passed = f"scheduled plan in {summarize(scheduled)}"
    return outcome


# -- dependencies ---------------------------------------------------------------------------

_SKIP_PARTS = frozenset({"tests", "test", "testdata", "fixtures", "examples", "docs", "third_party"})
_ECOSYSTEMS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"(^|/)(pyproject\.toml|setup\.py|setup\.cfg|requirements[^/]*\.txt|Pipfile)$"),
        ("pip", "uv"),
    ),
    (re.compile(r"(^|/)package\.json$"), ("npm", "bun")),
    (re.compile(r"(^|/)pom\.xml$"), ("maven",)),
    (re.compile(r"(^|/)(build|settings)\.gradle(\.kts)?$"), ("gradle",)),
    (re.compile(r"(^|/)go\.mod$"), ("gomod",)),
    (re.compile(r"(^|/)Cargo\.toml$"), ("cargo",)),
    (re.compile(r"(^|/)Gemfile$"), ("bundler",)),
    (re.compile(r"(^|/)composer\.json$"), ("composer",)),
    (re.compile(r"(^|/)([^/]*\.)?Dockerfile(\.[^/]*)?$"), ("docker",)),
    (re.compile(r"\.tf$"), ("terraform",)),
    (re.compile(r"\.csproj$"), ("nuget",)),
)
_RENOVATE = (
    "renovate.json",
    "renovate.json5",
    ".github/renovate.json",
    ".github/renovate.json5",
    ".renovaterc",
    ".renovaterc.json",
)


def _project_files(ctx: Context) -> list[str]:
    return [p for p in ctx.files() if not (_SKIP_PARTS & set(PurePosixPath(p).parts[:-1]))]


def ecosystems(ctx: Context) -> dict[tuple[str, ...], str]:
    """Accepted Dependabot ecosystem names to the first file that needs them."""
    found: dict[tuple[str, ...], str] = {}
    if ctx.workflows or ctx.actions:
        found[("github-actions",)] = (ctx.workflows or ctx.actions)[0].path
    for path in _project_files(ctx):
        for regex, names in _ECOSYSTEMS:
            if regex.search(path):
                found.setdefault(names, path)
    return found


def _renovate_config(ctx: Context) -> tuple[str | None, dict[str, Any] | None]:
    """``(file, data)`` of the Renovate configuration; ``data`` is ``None`` when it cannot be read strictly.

    Only strict JSON is parsed: a ``.json5`` file, or JSON with comments, leaves the coverage undecided.
    """
    rel = ctx.repo.find_first(_RENOVATE)
    if rel is None:
        return None, None
    text = ctx.repo.read(rel)
    if text is None or rel.endswith(".json5"):
        return rel, None
    try:
        data = json.loads(text)
    except ValueError:
        return rel, None
    return rel, data if isinstance(data, dict) else None


def _renovate_matches(pattern: str, branch: str) -> bool:
    if len(pattern) > 2 and pattern.startswith("/") and pattern.endswith("/"):
        try:
            return re.search(pattern[1:-1], branch) is not None
        except re.error:
            return False
    return fnmatch.fnmatchcase(branch, pattern)


def _renovate_state(data: dict[str, Any], branch: str) -> bool | None:
    """Whether Renovate updates *branch*: ``True``, ``False``, or ``None`` when the file cannot settle it."""
    patterns = data.get("baseBranchPatterns")
    if patterns is None:
        patterns = data.get("baseBranches")
    names = [str(p) for p in as_list(patterns)]
    if any(p.startswith("!") for p in names):
        return None
    if not any(_renovate_matches(p, branch) for p in names):
        # A preset in ``extends`` may set the base branches or the managers.
        return None if as_list(data.get("extends")) else False
    managers = data.get("enabledManagers")
    return managers is None or "github-actions" in [str(m) for m in as_list(managers)]


def branch_coverage(ctx: Context) -> dict[str, bool | None]:
    """Release branch to whether an update bot covers it; ``None`` when that cannot be decided."""
    if not ctx.branches:
        return {}
    dependabot = ctx.repo.find_first(_DEPENDABOT)
    if dependabot is not None:
        data, error = load_yaml(ctx.repo, dependabot)
        if error or not isinstance(data, dict):
            return dict.fromkeys(ctx.release_branches)
        targets = {
            str(u.get("target-branch"))
            for u in as_list(data.get("updates"))
            if isinstance(u, dict) and u.get("package-ecosystem") == "github-actions"
        }
        return {b: b in targets for b in ctx.release_branches}
    renovate, data = _renovate_config(ctx)
    if renovate is None:
        return dict.fromkeys(ctx.release_branches, False)
    if data is None:
        return dict.fromkeys(ctx.release_branches)
    return {b: _renovate_state(data, b) for b in ctx.release_branches}


def dependabot_uncovered(ctx: Context) -> list[str]:
    """The release branches no update bot is known to cover; those it cannot decide are left out."""
    return [b for b, covered in branch_coverage(ctx).items() if covered is False]


def dependabot_undecided(ctx: Context) -> list[str]:
    return [b for b, covered in branch_coverage(ctx).items() if covered is None]


@check("H-DP-01")
def check_dependabot(ctx: Context) -> Outcome:
    outcome = Outcome()
    rel = ctx.repo.find_first(_DEPENDABOT)
    if rel is None:
        renovate, data = _renovate_config(ctx)
        if renovate is not None:
            for name in dependabot_uncovered(ctx):
                outcome.gaps.append(
                    f"{renovate}: Renovate does not update {name} "
                    "(baseBranchPatterns or enabledManagers leave it out)"
                )
            outcome.undecided = f"{renovate} configures Renovate; this check reads only Dependabot"
            if dependabot_undecided(ctx):
                outcome.undecided += (
                    f"; whether it covers {', '.join(dependabot_undecided(ctx))} is not decided"
                )
            outcome.undecided_confirm = (
                "Renovate groups updates per ecosystem, waits four to seven days before an update, "
                "and groups security updates"
            )
        else:
            outcome.gaps.append("no .github/dependabot.yml and no Renovate configuration")
        return outcome
    data, error = load_yaml(ctx.repo, rel)
    if error or not isinstance(data, dict):
        outcome.unreadable.append(f"{rel} ({error or 'not a mapping'})")
        return outcome
    updates = [u for u in as_list(data.get("updates")) if isinstance(u, dict)]
    configured = {
        str(u.get("package-ecosystem")) for u in updates if str(u.get("target-branch")) not in ctx.branches
    }
    for names, path in ecosystems(ctx).items():
        if not configured & set(names):
            outcome.gaps.append(f"{rel}: no {names[0]} updates (needed for {path})")
    for name in dependabot_uncovered(ctx):
        outcome.gaps.append(f"{rel}: no github-actions updates for {name}")
    security_group = False
    for update in updates:
        eco = str(update.get("package-ecosystem"))
        if update.get("target-branch"):
            eco = f"{eco} on {update.get('target-branch')}"
        cooldown = update.get("cooldown")
        days = cooldown.get("default-days") if isinstance(cooldown, dict) else None
        if not isinstance(days, int) or not 4 <= days <= 7:
            outcome.gaps.append(f"{rel}: {eco} has no cooldown of four to seven days")
        groups = update.get("groups")
        groups = groups if isinstance(groups, dict) else {}
        kinds = [str(g.get("applies-to", "version-updates")) for g in groups.values() if isinstance(g, dict)]
        if "version-updates" not in kinds:
            outcome.gaps.append(f"{rel}: {eco} version updates are not grouped")
        security_group = security_group or "security-updates" in kinds
    if updates and not security_group:
        outcome.gaps.append(f"{rel}: no group for security updates")
    outcome.passed = f"{rel} covers {', '.join(sorted(configured))}, grouped, with a cooldown"
    if ctx.branches:
        outcome.passed += f"; also github-actions on {', '.join(ctx.release_branches)}"
    return outcome


_LOCKS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    (
        "package.json",
        ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock"),
        True,
    ),
    ("pyproject.toml", ("uv.lock", "poetry.lock", "pdm.lock", "pylock.toml"), True),
    ("Pipfile", ("Pipfile.lock",), False),
    ("Cargo.toml", ("Cargo.lock",), True),
    ("go.mod", ("go.sum",), False),
    ("Gemfile", ("Gemfile.lock",), False),
    ("composer.json", ("composer.lock",), False),
)


def _has_lock(ctx: Context, directory: str, locks: tuple[str, ...], ancestors: bool) -> bool:
    parts = list(PurePosixPath(directory).parts) if directory else []
    while True:
        base = "/".join(parts)
        if any(ctx.repo.is_file(f"{base}/{lock}" if base else lock) for lock in locks):
            return True
        if not ancestors or not parts:
            return False
        parts.pop()


@check("H-DP-02")
def check_lock_files(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable())
    manifests = 0
    for path in _project_files(ctx):
        directory, _, name = path.rpartition("/")
        for manifest, locks, ancestors in _LOCKS:
            if name != manifest:
                continue
            if manifest == "go.mod" and "require" not in (ctx.repo.read(path) or ""):
                continue
            if manifest == "pyproject.toml" and not re.search(
                r"(?m)^\s*dependencies\s*=\s*\[\s*[\"']", ctx.repo.read(path) or ""
            ):
                continue
            manifests += 1
            if not _has_lock(ctx, directory, locks, ancestors):
                outcome.gaps.append(f"{path}: no committed lock file")
    outcome.gaps.extend(install_gaps(ctx))
    outcome.passed = f"lock files for {manifests} manifests; CI installs pinned versions"
    return outcome


@check("H-DP-03")
def check_dependency_review(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    runs = [
        w.path
        for w in ctx.readable
        if w.is_pr_triggered()
        and any(
            action_name(uses_of(s)) == "actions/dependency-review-action"
            for _, job in w.jobs()
            for s in steps_of(job)
        )
    ]
    if not runs:
        outcome.gaps.append("no pull request workflow runs actions/dependency-review-action")
    outcome.passed = f"actions/dependency-review-action runs in {summarize(runs)}"
    return outcome


# -- releases -------------------------------------------------------------------------------

_REF_CONDITION = re.compile(r"github\.ref\b|github\.ref_name\b|github\.ref_type\b|startsWith\(\s*github\.ref")


@check("H-RL-02")
def check_release_refs(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    publishing = ctx.publishing()
    if not publishing:
        outcome.passed = "no publishing workflow"
        return outcome
    for workflow in publishing:
        if workflow.is_pr_triggered():
            outcome.gaps.append(f"{workflow.path}: publishing workflow runs on pull requests")
        for job_id, job in workflow.jobs():
            if not job_publishes(job):
                continue
            if "environment" not in job and not _REF_CONDITION.search(str(job.get("if") or "")):
                outcome.gaps.append(
                    f"{job_where(workflow, job_id)}: publishes with no environment or ref condition"
                )
    outcome.passed = f"publish jobs are limited to allowed refs in {summarize([w.path for w in publishing])}"
    return outcome


@check("H-RL-03")
def check_attestations(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    publishing = ctx.publishing()
    if not publishing:
        outcome.passed = "no publishing workflow"
        return outcome
    for workflow in publishing:
        provenance = sbom = False
        for _, job in workflow.jobs():
            for step in steps_of(job):
                path = uses_path(uses_of(step))
                options = with_of(step)
                if path in (
                    "actions/attest-build-provenance",
                    "slsa-framework/slsa-github-generator",
                ) or path.startswith("slsa-framework/slsa-github-generator/"):
                    provenance = True
                elif path == "actions/attest-sbom":
                    sbom = True
                elif path == "actions/attest":
                    if "sbom-path" in options or re.search(r"spdx|cyclonedx", joined(options), re.I):
                        sbom = True
                    else:
                        provenance = True
        if not provenance:
            outcome.gaps.append(f"{workflow.path}: no build-provenance attestation")
        if not sbom:
            outcome.gaps.append(f"{workflow.path}: no SBOM attestation")
    outcome.passed = f"provenance and SBOM attestations in {summarize([w.path for w in publishing])}"
    return outcome


_COPY = re.compile(
    r"\b(crane\s+(copy|cp|tag)|skopeo\s+copy|buildx\s+imagetools\s+create|oras\s+cp|docker\s+tag)\b([^\n]*)"
)
_RUN_UNIQUE = re.compile(r"run_id|run_number|run_attempt|github\.sha|GITHUB_SHA|GITHUB_RUN_ID|digest|@sha256")


@check("H-RL-04")
def check_staging_names(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    publishing = ctx.publishing()
    if not publishing:
        outcome.passed = "no publishing workflow"
        return outcome
    copies = 0
    for workflow in publishing:
        for job_id, job in workflow.jobs():
            for step in steps_of(job):
                for match in _COPY.finditer(run_of(step)):
                    copies += 1
                    if not _RUN_UNIQUE.search(match.group(3)):
                        outcome.gaps.append(
                            f"{step_where(workflow, job_id, step, 'run')}: {match.group(1)} by a tag that is not "
                            "unique per run or a digest"
                        )
    outcome.passed = (
        f"{copies} copy steps use run-unique names or digests"
        if copies
        else "no staging copy step in publishing workflows"
    )
    return outcome


@check("H-RL-06")
def check_content_sync(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    via_pr: list[str] = []
    for workflow in ctx.readable:
        for job_id, job in workflow.jobs():
            pushes, opens_pr = job_direct_sync(job)
            if opens_pr:
                via_pr.append(job_where(workflow, job_id))
            elif pushes:
                outcome.gaps.append(f"{job_where(workflow, job_id)}: pushes generated content directly")
    if not via_pr:
        outcome.passed = "no workflow pushes generated content"
        return outcome
    outcome.passed = f"content syncs open a PR: {summarize(via_pr)}"
    outcome.confirm = "auto-merge is allowed for the repository and the sync PRs need a human approval"
    return outcome


# -- registry uploads (H-RL-08 to H-RL-13) ------------------------------------------------------

#: Uploads to a package registry: the subset of publishing that trusted publishing covers.
REGISTRY_RUN = re.compile(
    r"\b(twine\s+upload|npm\s+publish|yarn\s+(npm\s+)?publish|pnpm\s+publish|cargo\s+publish|gem\s+push"
    r"|mvn\b[^\n]*\bdeploy\b|gradlew?\b[^\n]*\bpublish|uv\s+publish|poetry\s+publish|flit\s+publish"
    r"|hatch\s+publish)\b"
)
REGISTRY_ACTIONS = frozenset({"pypa/gh-action-pypi-publish", "js-devtools/npm-publish"})
#: Triggers that can start a workflow from something other than a release tag.
NON_TAG_TRIGGERS = ("pull_request", "pull_request_target", "schedule", "workflow_run", "merge_group")
KEY_IMPORT = re.compile(r"\bgpg\b[^\n]*--import\b")
TAG_VERIFY = re.compile(r"\bgit\s+(verify-tag|tag\s+(-v|--verify))\b")
DISPATCH_RUN = re.compile(r"\bgh\s+workflow\s+run\b|createWorkflowDispatch|/dispatches\b")
RUN_READ = re.compile(r"actions/runs/(?![^\s\"']*approvals)")
APPROVALS_READ = re.compile(r"actions/runs/[^\s\"']*/approvals")
SIGNATURE_VERIFY = re.compile(r"\bgpg\b[^\n]*--verify\b")
CHECKSUM_VERIFY = re.compile(r"\bsha(256|512)sum\b|\bshasum\b|\.sha(256|512)\b")
BYTE_COMPARE = re.compile(r"\bcmp\b|\bdiffoscope\b")


def step_uploads(step: Map) -> bool:
    """The step uploads to a package registry."""
    return action_name(uses_of(step)) in REGISTRY_ACTIONS or bool(REGISTRY_RUN.search(run_of(step)))


def job_uploads(job: Map) -> bool:
    return any(step_uploads(step) for step in steps_of(job))


def registry_uploads(ctx: Context) -> list[tuple[Workflow, list[tuple[str, Map]]]]:
    """Each readable workflow with jobs that upload to a package registry, and those jobs."""
    found = []
    for workflow in ctx.readable:
        jobs = [(job_id, job) for job_id, job in workflow.jobs() if job_uploads(job)]
        if jobs:
            found.append((workflow, jobs))
    return found


def workflow_runs(workflow: Workflow) -> list[str]:
    """The ``run`` text of every step of every job of *workflow*."""
    return [run_of(step) for _, job in workflow.jobs() for step in steps_of(job)]


def upload_trigger_gaps(workflow: Workflow) -> list[str]:
    """Why *workflow* can upload from something other than a release tag."""
    gaps = [
        f"{workflow.path}: upload workflow runs on {name}"
        for name in NON_TAG_TRIGGERS
        if name in workflow.triggers
    ]
    if "push" in workflow.triggers:
        push = workflow.triggers["push"]
        if not (isinstance(push, dict) and "tags" in push and "branches" not in push):
            gaps.append(f"{workflow.path}: upload workflow runs on branch pushes")
    return gaps


def _no_uploads(outcome: Outcome) -> Outcome:
    outcome.passed = "no workflow uploads to a package registry"
    return outcome


@check("H-RL-09")
def check_tag_signature(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    uploads = registry_uploads(ctx)
    if not uploads:
        return _no_uploads(outcome)
    for workflow, _jobs in uploads:
        runs = workflow_runs(workflow)
        if not any(KEY_IMPORT.search(run) for run in runs):
            outcome.gaps.append(f"{workflow.path}: imports no signing keys")
        if not any(TAG_VERIFY.search(run) for run in runs):
            outcome.gaps.append(f"{workflow.path}: does not verify the release tag's signature")
    outcome.passed = f"the release tag's signature is verified in {summarize([w.path for w, _ in uploads])}"
    return outcome


@check("H-RL-10")
def check_upload_start(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    uploads = registry_uploads(ctx)
    if not uploads:
        return _no_uploads(outcome)
    for workflow, _jobs in uploads:
        filename = PurePosixPath(workflow.path).name
        starters = [
            other.path
            for other in ctx.readable
            if other is not workflow
            and filename in other.text
            and any(DISPATCH_RUN.search(run) for run in workflow_runs(other))
        ]
        if not starters:
            outcome.gaps.append(f"{workflow.path}: no start workflow dispatches it")
        if not any(RUN_READ.search(run) for run in workflow_runs(workflow)):
            outcome.gaps.append(f"{workflow.path}: does not check the run that started it")
    outcome.passed = (
        f"uploads are started by a start workflow and check it: {summarize([w.path for w, _ in uploads])}"
    )
    return outcome


@check("H-RL-12")
def check_upload_identity(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    uploads = registry_uploads(ctx)
    if not uploads:
        return _no_uploads(outcome)
    for workflow, jobs in uploads:
        if scope_write(workflow.data.get("permissions"), "id-token"):
            outcome.gaps.append(
                f"{workflow.where(workflow.data.line_of('permissions'))}: id-token: write at workflow level"
            )
        upload_ids = {job_id for job_id, _ in jobs}
        for job_id, job in workflow.jobs():
            where = job_where(workflow, job_id)
            if job_id in upload_ids:
                if any(step_builds(step) for step in steps_of(job)):
                    outcome.gaps.append(f"{where}: builds in the upload job")
            elif scope_write(job.get("permissions"), "id-token"):
                outcome.gaps.append(f"{where}: id-token: write on a job that does not upload")
    outcome.passed = (
        f"only upload jobs can request an identity token in {summarize([w.path for w, _ in uploads])}"
    )
    return outcome


@check("H-RL-13")
def check_voted_bytes(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    uploads = registry_uploads(ctx)
    if not uploads:
        return _no_uploads(outcome)
    for workflow, _jobs in uploads:
        runs = workflow_runs(workflow)
        missing = [
            what
            for what, pattern in (
                ("signature check", SIGNATURE_VERIFY),
                ("checksum check", CHECKSUM_VERIFY),
                ("byte-for-byte comparison", BYTE_COMPARE),
            )
            if not any(pattern.search(run) for run in runs)
        ]
        if missing:
            outcome.gaps.append(f"{workflow.path}: no {', '.join(missing)} of the voted artefacts")
    outcome.passed = (
        f"final uploads are compared with the voted artefacts in {summarize([w.path for w, _ in uploads])}"
    )
    return outcome


# -- contact and monitoring --------------------------------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PRIVATE_FORM = re.compile(r"/security/advisories/new\b")
_RESPONSE_TIME = re.compile(
    r"\b\d+\s*(?:-\s*\d+\s*)?(?:business\s+|working\s+|calendar\s+)?(hours?|days?|weeks?)\b"
    r"|\b(one|two|three|four|five|seven|ten|fourteen)\s+(business\s+|working\s+)?(hours?|days?|weeks?)\b",
    re.IGNORECASE,
)


@check("H-CC-01")
def check_security_md(ctx: Context) -> Outcome:
    outcome = Outcome()
    rel = None
    for directory in ("", ".github", "docs"):
        for name in ctx.repo.listdir(directory):
            candidate = f"{directory}/{name}" if directory else name
            if name.lower() == "security.md" and ctx.repo.is_file(candidate):
                rel = candidate
                break
        if rel:
            break
    if rel is None:
        outcome.gaps.append("no SECURITY.md in the root, .github/ or docs/")
        return outcome
    text = ctx.repo.read(rel) or ""
    if not (_EMAIL.search(text) or _PRIVATE_FORM.search(text)):
        outcome.gaps.append(f"{rel}: names no private contact address")
    if not _RESPONSE_TIME.search(text):
        outcome.gaps.append(f"{rel}: states no expected response time")
    outcome.passed = f"{rel} names a private contact and response times"
    return outcome


_NOTIFY_ACTION = re.compile(r"slack|discord|mattermost|teams|matrix|zulip|mail|telegram|notif|webhook", re.I)
_NOTIFY_RUN = re.compile(
    r"(curl|wget|Invoke-RestMethod)[^\n]*(webhook|hooks\.slack\.com|discord(app)?\.com/api|chat\.googleapis)"
    r"|\bsendmail\b|\bmail\s+-s\b",
    re.IGNORECASE,
)
_ON_FAILURE = re.compile(r"\bfailure\(\)|\balways\(\)")


def _notifies(workflow: Workflow) -> bool:
    for _job_id, job in workflow.jobs():
        job_failure = bool(_ON_FAILURE.search(str(job.get("if") or "")))
        for step in steps_of(job):
            sends = bool(
                _NOTIFY_ACTION.search(action_name(uses_of(step))) or _NOTIFY_RUN.search(run_of(step))
            )
            sends = sends or bool(re.search(r"secrets\.\w*WEBHOOK", joined(step.get("env")), re.I))
            if sends and (job_failure or _ON_FAILURE.search(str(step.get("if") or ""))):
                return True
    return False


@check("H-MN-03")
def check_notifications(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    watched = [
        w
        for w in ctx.readable
        if is_publishing(w) or any(job_direct_sync(job)[0] or job_direct_sync(job)[1] for _, job in w.jobs())
    ]
    if not watched:
        outcome.passed = "no publish or sync workflow"
        return outcome
    for workflow in watched:
        if not _notifies(workflow):
            outcome.gaps.append(f"{workflow.path}: posts no success or failure notice to a channel")
    outcome.passed = (
        f"publish and sync workflows post their result: {summarize([w.path for w in watched])} "
        "(Actions failure mails are a per-person setting and are not read)"
    )
    return outcome


@check("H-MN-05")
def check_scorecard(ctx: Context) -> Outcome:
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    runs = [
        w.path
        for w in ctx.readable
        if w.is_scheduled()
        and any(
            action_name(uses_of(s)) == "ossf/scorecard-action" or "scorecard" in run_of(s)
            for _, job in w.jobs()
            for s in steps_of(job)
        )
    ]
    if not runs:
        outcome.gaps.append("no scheduled workflow runs OpenSSF Scorecard")
    outcome.passed = f"scheduled Scorecard run in {summarize(runs)}"
    return outcome


# -- measures of the asf profile ------------------------------------------------------------------


def _asf_outcome(ctx: Context) -> tuple[Any, Outcome | None]:
    """The parsed ``.asf.yaml``, or a finished outcome when it is absent or unreadable."""
    data, error = ctx.asf_yaml()
    if error:
        return None, Outcome(unreadable=[f"{ASF_FILE} ({error})"])
    if data is None:
        return None, Outcome(passed=f"no {ASF_FILE}")
    return data, None


def _team_entries(node: Any) -> list[str]:
    found: list[str] = []
    for key, value in _walk_keys(node):
        if key == "bypass_teams" and value:
            found.append("bypass_teams")
        elif key in ("actor_type", "type", "reviewer_type") and str(value) == "Team":
            found.append(f"{key}: Team")
    return found


@check("H-ASF-01")
def check_asf_no_teams(ctx: Context) -> Outcome:
    data, done = _asf_outcome(ctx)
    if done is not None:
        return done
    outcome = Outcome()
    teams = _team_entries(data)
    if teams:
        outcome.gaps.append(f"{ASF_FILE} names teams: {summarize(teams)}")
    hooks, rel, error = precommit_hooks(ctx)
    if error:
        outcome.unreadable.append(f"{rel} ({error})")
    elif "check-asf-yaml-no-teams" not in hooks:
        outcome.gaps.append("no check-asf-yaml-no-teams hook in the pre-commit configuration")
    outcome.passed = f"{ASF_FILE} names no teams and the check-asf-yaml-no-teams hook enforces it"
    return outcome


def required_contexts(node: Any) -> list[str]:
    """Status check names under every ``required_status_checks`` key of *node*."""
    found: list[str] = []
    for key, value in _walk_keys(node):
        if key != "required_status_checks":
            continue
        items: list[Any] = []
        if isinstance(value, dict):
            items = as_list(value.get("contexts")) + as_list(value.get("checks"))
            items += as_list(value.get("required_status_checks"))
        elif isinstance(value, list):
            items = list(value)
        for item in items:
            if isinstance(item, str):
                found.append(item)
            elif isinstance(item, dict) and isinstance(item.get("context"), str):
                found.append(item["context"])
    return list(dict.fromkeys(found))


def job_check_names(ctx: Context) -> list[re.Pattern[str]]:
    """Patterns for the check names the workflow jobs produce (matrix suffixes and expressions allowed)."""
    patterns: list[re.Pattern[str]] = []
    for workflow in ctx.readable:
        for job_id, job in workflow.jobs():
            name = job.get("name") if isinstance(job.get("name"), str) else job_id
            parts = re.split(r"\$\{\{.*?\}\}", str(name))
            body = ".*".join(re.escape(part) for part in parts)
            patterns.append(re.compile(rf"^(?:.+ / )?{body}(?: \(.*\))?(?: / .+)?$"))
    return patterns


@check("H-ASF-05")
def check_asf_required_checks(ctx: Context) -> Outcome:
    data, done = _asf_outcome(ctx)
    if done is not None:
        return done
    outcome = Outcome(unreadable=ctx.unreadable(include_actions=False))
    contexts = required_contexts(data)
    if not contexts:
        outcome.passed = f"{ASF_FILE} names no required status checks"
        return outcome
    patterns = job_check_names(ctx)
    missing = [c for c in contexts if not any(p.match(c) for p in patterns)]
    if missing:
        outcome.gaps.append(f"{ASF_FILE} requires checks no workflow job produces: {summarize(missing)}")
    outcome.passed = f"{len(contexts)} required checks in {ASF_FILE} match workflow jobs"
    return outcome


#: What a version comment may be; any other comment text never reaches the public sub-issue comment.
_VERSION_COMMENT = re.compile(r"^v?\d+(\.\d+)*([-.+][0-9A-Za-z.-]+)?$")


def _version_comment(workflow: Workflow, line: int) -> str:
    """The trailing ``# vX`` comment of a ``uses:`` line when it is a version, or ``""``."""
    lines = workflow.text.splitlines()
    if not 0 < line <= len(lines):
        return ""
    raw = lines[line - 1]
    code = strip_comment(raw)
    if "#" not in raw[len(code) :]:
        return ""
    comment = raw[len(code) :].lstrip().lstrip("#").strip()
    return comment if _VERSION_COMMENT.fullmatch(comment) else ""


def _asf_report(
    ctx: Context,
    allow: dict[str, asf_allowlist.Entry],
    issues: list[Any],
    uses: list[tuple[str, str, str, str]],
) -> tuple[list[dict[str, str]], list[str]]:
    """Comments to draft, one per matching sub-issue not yet reported, and the notes on those it skipped."""
    notes: list[str] = []
    repository = ctx.repository
    if not repository:
        return [], ["no repository given: no sub-issue comment drafted"]
    branches = [str(ctx.default_branch), *ctx.release_branches]
    reports: list[dict[str, str]] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        # A closed sub-issue is done with: nothing is drafted for it.
        if str(issue.get("state") or "").upper() != "OPEN":
            continue
        number = issue.get("number")
        key_uses = [u for u in uses if asf_allowlist.sub_issues_for(u[0], [issue])]
        if not key_uses:
            continue
        if issue.get("comments_complete") is not True:
            notes.append(f"#{number}: comments not fully read, no comment drafted")
            continue
        if asf_allowlist.reported(issue, repository):
            continue
        listed: dict[tuple[str, str], asf_allowlist.ReportRow] = {}
        awaiting: dict[tuple[str, str], asf_allowlist.ReportRow] = {}
        for action, ref, branch_label, comment in key_uses:
            entry = allow[action]
            commit = entry.commits.get(ref)
            version = (commit.tag if commit and commit.tag else "") or ("" if commit else comment)
            bucket = listed if commit else awaiting
            row = bucket.setdefault((action, ref), asf_allowlist.ReportRow(action, ref, version, []))
            if branch_label not in row.branches:
                row.branches.append(branch_label)
        body = asf_allowlist.report_body(repository, list(listed.values()), branches, list(awaiting.values()))
        reports.append({"issue": str(number), "body": body})
    return reports, notes


@check("H-ASF-06")
def check_asf_allowlist(ctx: Context) -> Outcome:
    if ctx.allowlist_text is None:
        return Outcome(
            undecided="the ASF actions allowlist was not read",
            undecided_confirm="run with --allowlist <actions.yml of apache/infrastructure-actions>",
        )
    try:
        allow = asf_allowlist.load_allowlist(ctx.allowlist_text)
    except ValueError as exc:
        return Outcome(
            undecided=f"the ASF actions allowlist could not be parsed: {exc}",
            undecided_confirm="check the saved actions.yml",
        )
    issues = ctx.allowlist_issues or []
    outcome = Outcome()
    expiring: list[str] = []
    awaiting: list[str] = []
    gaps_found = False
    seen: list[tuple[str, str, str, str]] = []  # (action, ref, branch label) of pinned uses that are done
    # The comment tells Infra what upstream holds, so only the default branch's upstream copy can
    # back it; without that copy the checkout decides the measure and no comment is drafted.
    default = ctx.default_branch
    upstream = ctx.default_upstream if default else None
    upstream_default = upstream is not None
    if upstream is not None and default:
        first = (f"{default}: ", default, upstream)
    else:
        first = ("", default or "the checkout", ctx)
    roots = [first] + [(f"{n}: ", n, ctx.branches[n]) for n in ctx.release_branches]
    # A confirmed branch never read must not let the measure pass, or a comment report it clean.
    outcome.unreadable.extend(ctx.unread_branches())
    if default and default in ctx.incomplete:
        outcome.unreadable.append(ctx.unread_line(default))
    for prefix, label, root in roots:
        outcome.unreadable.extend(prefix + u for u in root.unreadable())
        for workflow in root.readable_all:
            for _job, uses, line in _uses_entries(workflow):
                if uses.startswith(("./", "docker://")):
                    continue
                kind = asf_allowlist.classify(uses, allow, ctx.today)
                key = asf_allowlist.action_key(uses)
                where = f"{prefix}{workflow.where(line)}"
                if kind == "relies-on-star":
                    gaps_found = True
                    subs = asf_allowlist.sub_issues_for(key, issues)
                    see = f" (see #{subs[0]})" if subs else ""
                    outcome.gaps.append(f"{where} {uses} relies on '*'{see}")
                elif kind == "expiring":
                    expiring.append(f"{where} {key}")
                elif kind == "awaiting-infra":
                    awaiting.append(f"{where} {key}")
                if kind in ("listed", "expiring", "awaiting-infra"):
                    seen.append((key, asf_allowlist.ref_of(uses), label, _version_comment(workflow, line)))
    notes: list[str] = []
    if expiring:
        notes.append(f"listed commits expiring soon: {summarize(expiring)}")
    if awaiting:
        notes.append(f"awaiting Infra: {summarize(awaiting)}")
    report_notes: list[str] = []
    outcome.extra_always["asf_report_notes"] = report_notes
    if gaps_found:
        outcome.gaps.extend(f"note: {n}" for n in notes)
        return outcome
    outcome.passed = "no action relies on a '*' allowlist entry on the covered branches"
    reports: list[dict[str, str]] = []
    if not upstream_default:
        name = f"the default branch ({default})" if default else "the default branch"
        report_notes.append(
            f"{name} was judged from the local checkout, not from its upstream copy: no comment drafted"
        )
    elif ctx.allowlist_issues is None:
        report_notes.append("sub-issues of #666 not read (--allowlist-issues): no comment drafted")
    else:
        reports, extra = _asf_report(ctx, allow, issues, seen)
        report_notes.extend(extra)
    notes.extend(report_notes)
    outcome.extra["asf_report"] = reports
    if notes:
        outcome.passed += "; " + "; ".join(notes)
    return outcome


# -- command ------------------------------------------------------------------------------------


def run_checks(
    selection: dict[str, Any],
    root: Path,
    branch_roots: dict[str, Path] | None = None,
    *,
    allowlist_text: str | None = None,
    allowlist_issues: list[Any] | None = None,
    repository: str | None = None,
    today: date | None = None,
    release_branches: list[str] | None = None,
    default_branch: str | None = None,
) -> dict[str, Any]:
    """The result document for every selected measure the file checks own.

    The confirmed branches are *release_branches* and the selection's ``release_branches``;
    one with no entry in *branch_roots* leaves H-WF-02 and H-ASF-06 UNKNOWN.
    The entry of *branch_roots* named *default_branch* is that branch's upstream copy: only H-ASF-06
    reads it, and only with it does H-ASF-06 draft a sub-issue comment.
    """
    profile = str(selection.get("profile") or "")
    ctx = Context.load(root, profile, branch_roots, default_branch)
    selected = selection.get("release_branches")
    ctx.confirmed = [
        b
        for b in [*(release_branches or []), *(selected if isinstance(selected, list) else [])]
        if isinstance(b, str) and b and b != ctx.default_branch
    ]
    ctx.allowlist_text = allowlist_text
    ctx.allowlist_issues = allowlist_issues
    ctx.repository = repository
    if today is not None:
        ctx.today = today
    results: list[dict[str, Any]] = []
    for measure in selection.get("measures") or []:
        if not isinstance(measure, dict) or owner(measure) != SOURCE:
            continue
        if measure.get("applies_to") == "asf" and profile != "asf":
            continue
        measure_id = str(measure.get("id"))
        func = CHECKS.get(measure_id)
        if func is None:
            results.append(
                record(
                    measure_id, "UNKNOWN", "no file check for this measure", str(measure.get("detect") or "")
                )
            )
            continue
        results.append(finish(measure, func(ctx)))
    return {"schema": SCHEMA, "profile": profile, "source": SOURCE, "results": results}


def _repository(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", value):
        raise argparse.ArgumentTypeError(f"expected OWNER/REPO, got {value!r}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-check-files",
        description="Check the selected hardening measures that read repository files, against a local checkout.",
    )
    parser.add_argument(
        "--selection", type=Path, required=True, help="the --out file of repo-hardening-select"
    )
    parser.add_argument("--repo", type=Path, required=True, help="local checkout to read (files only)")
    parser.add_argument("--out", type=Path, required=True, help="write the result records to this JSON file")
    parser.add_argument(
        "--branch-root",
        action="append",
        default=[],
        metavar="BRANCH=DIR",
        help="a covered release branch, or the --default-branch as read from upstream, and the "
        "directory holding its workflow files; repeatable",
    )
    parser.add_argument(
        "--default-branch",
        metavar="NAME",
        help="the default branch: H-ASF-06 judges its --branch-root (the upstream copy) and names it "
        "in the sub-issue comment; every other check reads --repo",
    )
    parser.add_argument(
        "--release-branch",
        action="append",
        default=[],
        metavar="B",
        help="a confirmed release branch; one with no --branch-root leaves H-WF-02 and H-ASF-06 UNKNOWN; repeatable",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        help="the saved actions.yml of apache/infrastructure-actions (the asf-allowlist read); H-ASF-06 needs it",
    )
    parser.add_argument(
        "--allowlist-issues",
        type=Path,
        help="the saved JSON of the sub-issues of #666 (the asf-allowlist-issues read)",
    )
    parser.add_argument(
        "--repository",
        type=_repository,
        help="OWNER/REPO being audited, for the marker of the H-ASF-06 sub-issue comment",
    )
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    """The summary printed by :func:`main`, and the exit code."""
    args = _parser().parse_args(argv)
    try:
        selection = json.loads(args.selection.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read the selection: {exc}"}, 1
    if not isinstance(selection, dict) or not isinstance(selection.get("measures"), list):
        return {"ok": False, "error": "the selection has no measures list"}, 1
    if not args.repo.is_dir():
        return {"ok": False, "error": f"not a directory: {args.repo}"}, 1
    branch_roots: dict[str, Path] = {}
    for item in args.branch_root:
        name, sep, directory = item.partition("=")
        if not sep or not name or not directory or not Path(directory).is_dir():
            return {"ok": False, "error": f"--branch-root needs BRANCH=DIR with an existing DIR: {item}"}, 1
        branch_roots[name] = Path(directory)
    allowlist_text: str | None = None
    allowlist_issues: list[Any] | None = None
    try:
        if args.allowlist is not None:
            allowlist_text = args.allowlist.read_text(encoding="utf-8")
        if args.allowlist_issues is not None:
            allowlist_issues = json.loads(args.allowlist_issues.read_text(encoding="utf-8"))
            if not isinstance(allowlist_issues, list):
                return {"ok": False, "error": "--allowlist-issues is not a JSON list"}, 1
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read the allowlist input: {exc}"}, 1
    document = run_checks(
        selection,
        args.repo,
        branch_roots,
        allowlist_text=allowlist_text,
        allowlist_issues=allowlist_issues,
        repository=args.repository,
        release_branches=list(args.release_branch),
        default_branch=args.default_branch,
    )
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = dict.fromkeys(STATUSES, 0)
    for result in document["results"]:
        counts[result["status"]] += 1
    summary = {
        "ok": True,
        "profile": document["profile"],
        "source": SOURCE,
        "checked": len(document["results"]),
        "counts": counts,
        "out": str(args.out),
    }
    return summary, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-check-files``."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
