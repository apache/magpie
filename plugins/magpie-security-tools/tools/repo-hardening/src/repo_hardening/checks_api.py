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

"""Check the catalogue measures that read the GitHub API, from saved vetted reads.

The command makes no network call.  The skill saves each read with
``vetted-op-read --caller repo-hardening-audit --save <name>.json <op> [arg]``
into the vetted-ops ``<workspace>/saved/`` directory and passes that directory
as ``--reads``.  A read with a parameter is saved as ``<op>-<arg>.json``.

When a read a check needs is not there, the command writes nothing and exits
``3`` with ``{"needs": [{"op", "args", "save"}, ...]}``; the skill runs those
reads and calls it again.  Reads that depend on another read (one
``ruleset-get`` per ruleset, the policies and secret names per environment)
are asked for once the read they depend on is saved.

``vetted-op-read --save`` saves nothing when a read fails (the API answers
403 or 404): it prints ``vetted-op: <op> failed`` and exits non-zero.  The
skill passes such a read with ``--failed <name>``.  A failed read yields
UNKNOWN with ``confirm`` naming the setting to check, never a GAP, except
where the API answers 404 for "off" and the viewer is known to be an admin
(``branch-protection-get``, ``dependabot-alerts-status``): there a failed read
means the protection or feature is off.

Under the ``asf`` profile, ``--repo <checkout>`` gives the ``.asf.yaml`` whose
declared state H-ASF-03 compares with the live settings.  Under other
profiles ``.asf.yaml`` is never read.

Which measures this command owns: the catalogue's ``check_kind`` lists the
kinds of check a measure needs, main one first.  A measure whose first kind is
``A`` is owned here; :data:`OWNER_OVERRIDES` adds the measures whose first
kind is another but whose decisive part is an API read.

:func:`main` is the ``repo-hardening-check-api`` command.  Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from repo_hardening import checks_files, yaml_subset

SOURCE = "api"
SCHEMA = 1

#: Exit code when reads are missing; stdout lists them under ``needs``.
EXIT_NEEDS_READS = 3

#: ``check_kind`` letter to the source that owns the measure.
KIND_OWNER = {"R": "files", "A": "api", "E": "external"}

#: Measures owned by the API checks although ``check_kind`` lists another kind first.
#: H-ASF-03: its other part is a mailing-list check, not a file check, and the
#: declared-versus-live comparison needs the API.
OWNER_OVERRIDES = {"H-ASF-03": "api"}

#: Reads whose failure means "off" when the viewer is an admin: the API answers
#: 404 both for "not set" and for "not allowed to see".
ABSENT_WHEN_ADMIN = frozenset({"branch-protection-get", "dependabot-alerts-status"})

#: The setting a maintainer can check for each measure when a read fails or no read covers it.
CONFIRM = {
    "H-BR-01": "the rules on the default branch (Settings, Rules and Branches): pull request required, "
    "approvals, dismiss stale approvals, approval of the most recent push",
    "H-BR-02": "the deployment branches of each environment (Settings, Environments) and the review rules "
    "of every branch they allow",
    "H-BR-03": "block force pushes and restrict deletions on the default branch (Settings, Rules and Branches)",
    "H-BR-04": "required status checks on the default branch and the Allow auto-merge setting (Settings, General)",
    "H-BR-07": "a tag ruleset that restricts updates and deletions of release tags (Settings, Rules)",
    "H-BR-08": "require signed commits on the default branch (Settings, Rules and Branches)",
    "H-BR-09": "which branches publish on push, and whether their ruleset lets only the publish job "
    "(a deploy key or the Actions app) update them",
    "H-BR-10": "the people and teams with admin or maintain permission (Settings, Collaborators and teams)",
    "H-WF-14": "Allow GitHub Actions to create and approve pull requests (Settings, Actions, General)",
    "H-SC-01": "the repository-level Actions secrets (Settings, Secrets and variables, Actions)",
    "H-SC-02": "each environment's deployment branches, wait timer, required reviewers and prevent "
    "self-review (Settings, Environments)",
    "H-SC-04": "the repository and environment secrets compared with the secrets the workflows reference",
    "H-SC-05": "the scope of each stored credential: read-only for the jobs that only read, such as a pull-only "
    "registry token",
    "H-SC-06": "deploy keys with write access (Settings, Deploy keys) and the environments that hold "
    "their private keys",
    "H-SC-08": "Allow administrators to bypass configured protection rules, on each environment "
    "(Settings, Environments)",
    "H-CL-08": "the OIDC subject claim format of the repository (default or customised) and the subject "
    "conditions of each cloud trust",
    "H-DP-04": "Dependabot alerts (Settings, Advanced Security)",
    "H-RL-05": "Immutable releases (Settings, General, Releases)",
    "H-RL-08": "the deployment tags of the upload environment (Settings, Environments), and the tag rulesets that block updating and deleting them and let only a release-managers team create them (Settings, Rules)",
    "H-RL-11": "the required reviewers and Prevent self-review of the upload environment (Settings, Environments)",
    "H-CC-02": "the private advisory intake setting and who can see submissions (Settings, Advanced Security)",
    "H-MN-01": "Secret scanning and Push protection (Settings, Advanced Security)",
    "H-MN-02": "Code scanning (Settings, Advanced Security): default setup, or a workflow that uploads results "
    "on PRs and the default branch",
    "H-MN-04": "that each setting changed since the last run reads back with the new value",
    "H-ASF-03": "each setting .asf.yaml declares, compared with the repository settings on GitHub",
}

_SAVE_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_SECRET_REF = re.compile(r"secrets\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)")
_SECRET_INDEX = re.compile(r"secrets\s*\[\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*\]")
_ALL_SECRETS = re.compile(r"toJSON\(\s*secrets\s*\)", re.IGNORECASE)


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Result:
    """One record of the shared result file."""

    id: str
    status: str  # "PASS", "GAP" or "UNKNOWN"
    evidence: str
    confirm: str | None = None

    def as_dict(self) -> dict[str, str]:
        record = {"id": self.id, "status": self.status, "evidence": self.evidence}
        if self.status == "UNKNOWN":
            record["confirm"] = self.confirm or CONFIRM.get(self.id, "the setting in the repository settings")
        return record


def owner(measure: dict[str, Any]) -> str:
    """``files``, ``api`` or ``external``: which check command emits the record of *measure*."""
    measure_id = str(measure.get("id"))
    if measure_id in OWNER_OVERRIDES:
        return OWNER_OVERRIDES[measure_id]
    kinds = measure.get("check_kind") or []
    return KIND_OWNER.get(str(kinds[0]), "external") if kinds else "external"


# --------------------------------------------------------------------------
# Saved reads
# --------------------------------------------------------------------------


def save_name(op: str, *args: str) -> str:
    """The ``--save`` name of a read: ``<op>.json`` or ``<op>-<arg>.json``.

    Characters a save name cannot hold (``/`` in a branch name) become ``_``.
    """
    stem = "-".join((op, *args))
    return _SAVE_UNSAFE.sub("_", stem) + ".json"


class Missing(Exception):
    """Reads a check needs are not saved yet."""


class Unreadable(Exception):
    """A read the check needs failed."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


@dataclass(frozen=True)
class Need:
    op: str
    args: tuple[str, ...]

    @property
    def save(self) -> str:
        return save_name(self.op, *self.args)

    def as_dict(self) -> dict[str, Any]:
        return {"op": self.op, "args": list(self.args), "save": self.save}


def json_values(text: str) -> list[Any]:
    """Every JSON value in *text*: one document, JSON lines, or pages printed one after another."""
    decoder = json.JSONDecoder()
    values: list[Any] = []
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return values
        value, pos = decoder.raw_decode(text, pos)
        values.append(value)


class Reads:
    """The saved reads of one run, and the ones a check asked for but did not find."""

    def __init__(self, directory: Path | None, failed: Iterable[str] = ()) -> None:
        self.directory = directory
        self.failed = {name if name.endswith(".json") else name + ".json" for name in failed}
        self.needs: dict[str, Need] = {}
        self.used: set[str] = set()

    def _path(self, need: Need) -> Path | None:
        return None if self.directory is None else self.directory / need.save

    def state(self, op: str, *args: str) -> str:
        """``saved``, ``failed`` or ``missing``."""
        need = Need(op, tuple(args))
        if need.save in self.failed:
            return "failed"
        path = self._path(need)
        return "saved" if path is not None and path.is_file() else "missing"

    def want(self, *reads: tuple[str, ...]) -> bool:
        """Record every read of *reads* that is neither saved nor failed; ``True`` when one is."""
        missing = False
        for op, *args in reads:
            if self.state(op, *args) == "missing":
                need = Need(op, tuple(args))
                self.needs.setdefault(need.save, need)
                missing = True
        return missing

    def need(self, *reads: tuple[str, ...]) -> None:
        """Like :meth:`want`, and raise :class:`Missing` when a read is not there yet."""
        if self.want(*reads):
            raise Missing

    def text(self, op: str, *args: str) -> str:
        """The saved text of a read; :class:`Unreadable` when it failed."""
        self.need((op, *args))
        if self.state(op, *args) == "failed":
            raise Unreadable(save_name(op, *args))
        path = self._path(Need(op, tuple(args)))
        if path is None:
            raise Unreadable(save_name(op, *args))
        self.used.add(op)
        try:
            return path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            raise Unreadable(save_name(op, *args)) from None

    def values(self, op: str, *args: str) -> list[Any]:
        """The JSON values of a saved read; a list response is flattened into its items."""
        try:
            raw = json_values(self.text(op, *args))
        except json.JSONDecodeError:
            raise Unreadable(save_name(op, *args)) from None
        items: list[Any] = []
        for value in raw:
            items.extend(value if isinstance(value, list) else [value])
        return items

    def object(self, op: str, *args: str) -> dict[str, Any]:
        values = self.values(op, *args)
        if len(values) != 1 or not isinstance(values[0], dict):
            raise Unreadable(save_name(op, *args))
        return values[0]

    def names(self, op: str, *args: str) -> list[str]:
        """A names-only read: one name per line."""
        return [line.strip() for line in self.text(op, *args).splitlines() if line.strip()]


# --------------------------------------------------------------------------
# Context: the profile, the viewer and the repository state assembled from reads
# --------------------------------------------------------------------------


@dataclass
class BranchRules:
    """The rules that apply to one branch, from active rulesets and classic protection."""

    branch: str
    sources: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    approvals: int = 0
    dismiss_stale: bool = False
    last_push: bool = False
    code_owner: bool = False
    non_fast_forward: bool = False
    deletion: bool = False
    signatures: bool = False
    status_checks: set[str] = field(default_factory=set)
    bypass: list[str] = field(default_factory=list)


@dataclass
class Context:
    reads: Reads
    profile: str
    repo: Path | None = None
    _admin: bool | None = None
    _admin_known: bool = False

    @property
    def admin(self) -> bool | None:
        """Whether the viewer is an admin.

        ``self-admin`` means yes and ``delegated`` means no or unknown.  Under
        ``asf`` the selection makes no admin check, so a saved
        ``repo-viewer-permissions`` read answers it.
        """
        if self._admin_known:
            return self._admin
        self._admin_known = True
        if self.profile == "self-admin":
            self._admin = True
        elif self.profile == "asf" and self.reads.state("repo-viewer-permissions") == "saved":
            try:
                permissions = self.reads.object("repo-viewer-permissions")
            except Unreadable:
                permissions = {}
            if isinstance(permissions.get("permissions"), dict):
                permissions = permissions["permissions"]
            admin = permissions.get("admin")
            self._admin = admin if isinstance(admin, bool) else None
        return self._admin

    def settings(self) -> dict[str, Any]:
        return self.reads.object("repo-settings")

    def default_branch(self) -> str:
        branch = self.settings().get("default_branch")
        if not isinstance(branch, str) or not branch:
            raise Unreadable(save_name("repo-settings"))
        return branch

    def rulesets(self, target: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Active rulesets of *target* (``branch`` or ``tag``) with their rules, and the reads that failed."""
        summaries = self.reads.values("ruleset-list")
        active = [
            r
            for r in summaries
            if isinstance(r, dict)
            and r.get("target") == target
            and r.get("enforcement") == "active"
            and "id" in r
        ]
        self.reads.need(*(("ruleset-get", str(r["id"])) for r in active))
        full: list[dict[str, Any]] = []
        failed: list[str] = []
        for summary in active:
            try:
                full.append(self.reads.object("ruleset-get", str(summary["id"])))
            except Unreadable as exc:
                failed.append(exc.name)
        return full, failed

    def branch_rules(self, branch: str) -> BranchRules:
        """Everything that protects *branch*: matching active rulesets and classic branch protection.

        *branch* may be a pattern (``release/*``) from a deployment branch
        policy; classic protection is then not read, since its read takes a
        branch name.
        """
        default = self.default_branch()
        rules = BranchRules(branch)
        classic = "*" not in branch
        self.reads.need(("ruleset-list",), *((("branch-protection-get", branch),) if classic else ()))
        try:
            rulesets, failed = self.rulesets("branch")
            rules.unknown.extend(failed)
        except Unreadable as exc:
            rulesets = []
            rules.unknown.append(exc.name)
        for ruleset in rulesets:
            if ref_matches(ruleset.get("conditions"), f"refs/heads/{branch}", default_branch=default):
                _apply_ruleset(rules, ruleset)
        state = self.reads.state("branch-protection-get", branch) if classic else "skipped"
        if state == "skipped":
            pass
        elif state == "failed":
            if self.admin is not True:
                rules.unknown.append(save_name("branch-protection-get", branch))
        else:
            try:
                _apply_classic(rules, self.reads.object("branch-protection-get", branch))
            except Unreadable as exc:
                rules.unknown.append(exc.name)
        return rules

    def environments(self) -> list[dict[str, Any]]:
        return [e for e in self.reads.values("environment-list") if isinstance(e, dict) and e.get("name")]


def _normalise_ref(pattern: str, prefix: str) -> str:
    if pattern.startswith(("~", "refs/")):
        return pattern
    return prefix + pattern


def ref_matches(conditions: object, ref: str, *, default_branch: str) -> bool:
    """Whether a ruleset's ``conditions.ref_name`` covers *ref* (``refs/heads/x`` or ``refs/tags/x``)."""
    if not isinstance(conditions, dict):
        return False
    ref_name = conditions.get("ref_name")
    if not isinstance(ref_name, dict):
        return False
    prefix = "refs/tags/" if ref.startswith("refs/tags/") else "refs/heads/"
    default_ref = f"refs/heads/{default_branch}"

    def hit(pattern: object) -> bool:
        if not isinstance(pattern, str):
            return False
        if pattern == "~ALL":
            return True
        if pattern == "~DEFAULT_BRANCH":
            return ref == default_ref
        return fnmatch.fnmatchcase(ref, _normalise_ref(pattern, prefix))

    include = ref_name.get("include") or []
    exclude = ref_name.get("exclude") or []
    return any(hit(p) for p in include) and not any(hit(p) for p in exclude)


def _apply_ruleset(rules: BranchRules, ruleset: dict[str, Any]) -> None:
    name = str(ruleset.get("name") or ruleset.get("id"))
    rules.sources.append(f"ruleset {name!r}")
    for actor in ruleset.get("bypass_actors") or []:
        if isinstance(actor, dict):
            rules.bypass.append(
                f"{actor.get('actor_type')} {actor.get('actor_id')} ({actor.get('bypass_mode')})"
            )
    for rule in ruleset.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        kind = rule.get("type")
        params = rule.get("parameters") or {}
        if kind == "pull_request":
            count = params.get("required_approving_review_count")
            rules.approvals = max(rules.approvals, count if isinstance(count, int) else 0)
            rules.dismiss_stale |= params.get("dismiss_stale_reviews_on_push") is True
            rules.last_push |= params.get("require_last_push_approval") is True
            rules.code_owner |= params.get("require_code_owner_review") is True
        elif kind == "non_fast_forward":
            rules.non_fast_forward = True
        elif kind == "deletion":
            rules.deletion = True
        elif kind == "required_signatures":
            rules.signatures = True
        elif kind == "required_status_checks":
            for check in params.get("required_status_checks") or []:
                if isinstance(check, dict) and check.get("context"):
                    rules.status_checks.add(str(check["context"]))


def _enabled(value: object) -> bool:
    return isinstance(value, dict) and value.get("enabled") is True


def _apply_classic(rules: BranchRules, protection: dict[str, Any]) -> None:
    rules.sources.append("branch protection")
    reviews = protection.get("required_pull_request_reviews")
    if isinstance(reviews, dict):
        count = reviews.get("required_approving_review_count")
        rules.approvals = max(rules.approvals, count if isinstance(count, int) else 0)
        rules.dismiss_stale |= reviews.get("dismiss_stale_reviews") is True
        rules.last_push |= reviews.get("require_last_push_approval") is True
        rules.code_owner |= reviews.get("require_code_owner_reviews") is True
    # Classic protection blocks force pushes and deletion unless they are allowed.
    allow_force = protection.get("allow_force_pushes")
    allow_delete = protection.get("allow_deletions")
    rules.non_fast_forward |= not _enabled(allow_force)
    rules.deletion |= not _enabled(allow_delete)
    rules.signatures |= _enabled(protection.get("required_signatures"))
    checks = protection.get("required_status_checks")
    if isinstance(checks, dict):
        rules.status_checks.update(str(c) for c in checks.get("contexts") or [] if c)
        for check in checks.get("checks") or []:
            if isinstance(check, dict) and check.get("context"):
                rules.status_checks.add(str(check["context"]))


def _protection_rules(environment: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(rule.get("type")): rule
        for rule in environment.get("protection_rules") or []
        if isinstance(rule, dict) and rule.get("type")
    }


def _wait_timer(environment: dict[str, Any]) -> int:
    timer = _protection_rules(environment).get("wait_timer", {}).get("wait_timer")
    return timer if isinstance(timer, int) else 0


def _reviewers(environment: dict[str, Any]) -> tuple[list[str], bool | None]:
    """Reviewer logins or team slugs, and ``prevent_self_review`` (``None`` without reviewers)."""
    rule = _protection_rules(environment).get("required_reviewers")
    if rule is None:
        return [], None
    names: list[str] = []
    for entry in rule.get("reviewers") or []:
        reviewer = entry.get("reviewer") if isinstance(entry, dict) else None
        if isinstance(reviewer, dict):
            names.append(
                str(
                    reviewer.get("login")
                    or reviewer.get("slug")
                    or reviewer.get("name")
                    or reviewer.get("id")
                )
            )
    return names, rule.get("prevent_self_review") is True


def _short(items: Iterable[str], limit: int = 4) -> str:
    items = list(items)
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _unknown(measure_id: str, reads: Iterable[str], what: str) -> Result:
    names = _short(sorted(set(reads)))
    return Result(measure_id, "UNKNOWN", f"{what}: the read {names} failed (missing permission or not found)")


# --------------------------------------------------------------------------
# Checks, one per measure
# --------------------------------------------------------------------------


def check_br_01(ctx: Context) -> Result:
    branch = ctx.default_branch()
    rules = ctx.branch_rules(branch)
    missing = []
    if rules.approvals < 1:
        missing.append("at least one approval")
    if not rules.dismiss_stale:
        missing.append("dismissing stale approvals")
    if not rules.last_push:
        missing.append("approval of the last push")
    where = (
        f"{branch!r} by {_short(rules.sources)}" if rules.sources else f"{branch!r}: no ruleset or protection"
    )
    bypass = f"; bypass: {_short(rules.bypass)}" if rules.bypass else ""
    if not missing:
        return Result(
            "H-BR-01",
            "PASS",
            f"{where} requires a PR with {rules.approvals} approval(s), stale approvals dismissed, last push approved{bypass}",
        )
    if rules.unknown:
        return _unknown("H-BR-01", rules.unknown, f"{where} lacks {', '.join(missing)} so far")
    return Result("H-BR-01", "GAP", f"{where} lacks {', '.join(missing)}{bypass}")


def check_br_02(ctx: Context) -> Result:
    default = ctx.default_branch()
    environments = ctx.environments()
    if not environments:
        return Result("H-BR-02", "PASS", "no deployment environments")
    custom = [
        e for e in environments if (e.get("deployment_branch_policy") or {}).get("custom_branch_policies")
    ]
    waiting = ctx.reads.want(*(("environment-branch-policies", str(e["name"])) for e in custom))
    default_rules = ctx.branch_rules(default)
    if waiting:
        raise Missing
    open_envs = [str(e["name"]) for e in environments if e.get("deployment_branch_policy") is None]
    weaker: list[str] = []
    unknown: list[str] = list(default_rules.unknown)
    for env in custom:
        try:
            policies = ctx.reads.values("environment-branch-policies", str(env["name"]))
        except Unreadable as exc:
            unknown.append(exc.name)
            continue
        for policy in policies:
            if not isinstance(policy, dict) or policy.get("type", "branch") != "branch":
                continue
            pattern = str(policy.get("name"))
            if pattern == default:
                continue
            rules = ctx.branch_rules(pattern)
            unknown.extend(rules.unknown)
            if rules.approvals < max(default_rules.approvals, 1):
                weaker.append(f"{env['name']}:{pattern}")
    problems = []
    if open_envs:
        problems.append(f"any branch may deploy to {_short(open_envs)}")
    if weaker:
        problems.append(f"branch patterns with fewer required approvals than {default!r}: {_short(weaker)}")
    if problems:
        return Result("H-BR-02", "GAP", "; ".join(problems))
    if unknown:
        return _unknown("H-BR-02", unknown, "environment branch policies only partly read")
    return Result(
        "H-BR-02",
        "PASS",
        f"every environment deploys only from branches reviewed like {default!r} or from protected branches",
    )


def check_br_03(ctx: Context) -> Result:
    branch = ctx.default_branch()
    rules = ctx.branch_rules(branch)
    missing = [
        label
        for label, on in (("force push", rules.non_fast_forward), ("deletion", rules.deletion))
        if not on
    ]
    if not rules.sources:
        missing = ["force push", "deletion"]
    if not missing:
        return Result(
            "H-BR-03", "PASS", f"force push and deletion blocked on {branch!r} by {_short(rules.sources)}"
        )
    if rules.unknown:
        return _unknown(
            "H-BR-03", rules.unknown, f"{_short(missing)} not blocked on {branch!r} by the rules read"
        )
    return Result("H-BR-03", "GAP", f"{_short(missing)} not blocked on {branch!r}")


def check_br_04(ctx: Context) -> Result:
    branch = ctx.default_branch()
    rules = ctx.branch_rules(branch)
    auto_merge = ctx.settings().get("allow_auto_merge")
    if rules.status_checks:
        return Result(
            "H-BR-04",
            "PASS",
            f"required checks on {branch!r}: {_short(sorted(rules.status_checks))}; allow_auto_merge={auto_merge}",
        )
    if rules.unknown:
        return _unknown("H-BR-04", rules.unknown, f"no required checks on {branch!r} in the rules read")
    extra = (
        " and auto-merge is on, so a PR merges on approval before CI finishes" if auto_merge is True else ""
    )
    return Result("H-BR-04", "GAP", f"no required status checks on {branch!r}{extra}")


def check_br_07(ctx: Context) -> Result:
    ctx.reads.need(("ruleset-list",))
    rulesets, failed = ctx.rulesets("tag")
    covering = []
    for ruleset in rulesets:
        kinds = {r.get("type") for r in ruleset.get("rules") or [] if isinstance(r, dict)}
        if {"update", "deletion"} <= kinds:
            include = ((ruleset.get("conditions") or {}).get("ref_name") or {}).get("include") or []
            covering.append(f"{ruleset.get('name')!r} ({_short(str(p) for p in include)})")
    if covering:
        return Result("H-BR-07", "PASS", f"tag rulesets blocking update and deletion: {_short(covering)}")
    if failed:
        return _unknown(
            "H-BR-07", failed, "no active tag ruleset blocking update and deletion among those read"
        )
    return Result("H-BR-07", "GAP", "no active tag ruleset blocks both update and deletion")


def check_br_08(ctx: Context) -> Result:
    branch = ctx.default_branch()
    rules = ctx.branch_rules(branch)
    if rules.signatures:
        return Result("H-BR-08", "PASS", f"signed commits required on {branch!r}")
    if rules.unknown:
        return _unknown(
            "H-BR-08", rules.unknown, f"signed commits not required on {branch!r} by the rules read"
        )
    return Result("H-BR-08", "GAP", f"signed commits not required on {branch!r}")


def check_br_09(ctx: Context) -> Result:
    default = ctx.default_branch()
    ctx.reads.need(("ruleset-list",))
    rulesets, _failed = ctx.rulesets("branch")
    restricted = []
    for ruleset in rulesets:
        kinds = {r.get("type") for r in ruleset.get("rules") or [] if isinstance(r, dict)}
        actors = [a for a in ruleset.get("bypass_actors") or [] if isinstance(a, dict)]
        if (
            "update" in kinds
            and actors
            and all(a.get("actor_type") in ("DeployKey", "Integration") for a in actors)
            and not ref_matches(ruleset.get("conditions"), f"refs/heads/{default}", default_branch=default)
        ):
            restricted.append(str(ruleset.get("name")))
    if restricted:
        return Result(
            "H-BR-09", "PASS", f"branches updated only by a deploy key or app: rulesets {_short(restricted)}"
        )
    return Result(
        "H-BR-09",
        "UNKNOWN",
        "no ruleset restricts updates of a branch to a deploy key or app; which branches publish on push is not in the API",
    )


def check_br_10(_ctx: Context) -> Result:
    return Result("H-BR-10", "UNKNOWN", "the audit has no read of collaborators and teams")


def check_wf_14(ctx: Context) -> Result:
    perms = ctx.reads.object("actions-workflow-permissions")
    approve = perms.get("can_approve_pull_request_reviews")
    default = perms.get("default_workflow_permissions")
    if approve is False:
        return Result(
            "H-WF-14", "PASS", f"workflows cannot approve PRs; default token permission {default!r}"
        )
    if approve is True:
        return Result(
            "H-WF-14", "GAP", f"workflows can create and approve PRs; default token permission {default!r}"
        )
    return Result("H-WF-14", "UNKNOWN", "can_approve_pull_request_reviews missing from the read")


def check_sc_01(ctx: Context) -> Result:
    names = ctx.reads.names("secret-names")
    if not names:
        return Result("H-SC-01", "PASS", "no repository-level secrets")
    return Result(
        "H-SC-01",
        "GAP",
        f"repository-level secrets: {_short(sorted(names))}; move the ones workflows use into environments",
    )


def check_sc_02(ctx: Context) -> Result:
    environments = ctx.environments()
    ctx.reads.need(*(("environment-secret-names", str(e["name"])) for e in environments))
    problems: list[str] = []
    unknown: list[str] = []
    checked = 0
    for env in environments:
        name = str(env["name"])
        try:
            secrets = ctx.reads.names("environment-secret-names", name)
        except Unreadable as exc:
            unknown.append(exc.name)
            continue
        if not secrets:
            continue
        checked += 1
        reviewers, prevent_self = _reviewers(env)
        if env.get("deployment_branch_policy") is None:
            problems.append(f"{name}: any branch may deploy")
        if _wait_timer(env) != 0:
            problems.append(f"{name}: wait_timer {_wait_timer(env)}")
        if not reviewers:
            problems.append(f"{name}: no required reviewers")
        elif prevent_self is not True:
            problems.append(f"{name}: self-review allowed")
    if problems:
        return Result("H-SC-02", "GAP", "; ".join(problems))
    if unknown:
        return _unknown("H-SC-02", unknown, "environment secrets only partly read")
    if not checked:
        return Result("H-SC-02", "PASS", "no environment holds secrets")
    return Result(
        "H-SC-02",
        "PASS",
        f"{checked} environment(s) with secrets limit branches, wait 0 and need a reviewer other than the deployer",
    )


def _workflow_secret_refs(repo: Path) -> tuple[set[str], bool]:
    """Secret names the workflows and local actions reference, and whether one passes all secrets."""
    refs: set[str] = set()
    everything = False
    files: list[Path] = []
    for pattern in (
        ".github/workflows/*.yml",
        ".github/workflows/*.yaml",
        ".github/actions/**/*.yml",
        ".github/actions/**/*.yaml",
    ):
        files.extend(repo.glob(pattern))
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            continue
        refs.update(_SECRET_REF.findall(text))
        refs.update(_SECRET_INDEX.findall(text))
        everything |= bool(_ALL_SECRETS.search(text))
    return refs, everything


def check_sc_04(ctx: Context) -> Result:
    stored, unknown = _stored_secrets(ctx)
    if not any(stored.values()):
        if unknown:
            return _unknown("H-SC-04", unknown, "no secrets among those read")
        return Result("H-SC-04", "PASS", "no repository or environment secrets")
    if ctx.repo is None:
        return Result(
            "H-SC-04", "UNKNOWN", "secrets read, but no checkout given (--repo) to compare with the workflows"
        )
    refs, everything = _workflow_secret_refs(ctx.repo)
    if everything:
        return Result(
            "H-SC-04",
            "UNKNOWN",
            "a workflow passes every secret (toJSON(secrets)), so use cannot be told from the files",
        )
    unused = [f"{name} ({scope})" for scope, names in stored.items() for name in names if name not in refs]
    if unused:
        return Result("H-SC-04", "GAP", f"secrets no workflow references: {_short(unused)}")
    if unknown:
        return _unknown("H-SC-04", unknown, "every secret read is referenced")
    return Result("H-SC-04", "PASS", "every repository and environment secret is referenced by a workflow")


def _stored_secrets(ctx: Context) -> tuple[dict[str, list[str]], list[str]]:
    """Secret names per scope (``repository``, ``environment <name>``), and the reads that failed."""
    environments = ctx.environments()
    ctx.reads.need(("secret-names",), *(("environment-secret-names", str(e["name"])) for e in environments))
    stored: dict[str, list[str]] = {"repository": ctx.reads.names("secret-names")}
    unknown: list[str] = []
    for env in environments:
        try:
            stored[f"environment {env['name']}"] = ctx.reads.names(
                "environment-secret-names", str(env["name"])
            )
        except Unreadable as exc:
            unknown.append(exc.name)
    return stored, unknown


def check_sc_05(ctx: Context) -> Result:
    stored, unknown = _stored_secrets(ctx)
    count = sum(len(names) for names in stored.values())
    if not count:
        if unknown:
            return _unknown("H-SC-05", unknown, "no secrets among those read")
        return Result("H-SC-05", "PASS", "no repository or environment secrets")
    return Result(
        "H-SC-05",
        "UNKNOWN",
        f"{count} stored secret(s); the scope of a credential is not visible through the API",
    )


def check_sc_06(_ctx: Context) -> Result:
    return Result("H-SC-06", "UNKNOWN", "the audit has no read of deploy keys")


def check_sc_08(ctx: Context) -> Result:
    environments = ctx.environments()
    if not environments:
        return Result("H-SC-08", "PASS", "no deployment environments")
    bypass = [str(e["name"]) for e in environments if e.get("can_admins_bypass") is True]
    unread = [str(e["name"]) for e in environments if "can_admins_bypass" not in e]
    if bypass:
        return Result("H-SC-08", "GAP", f"admins can bypass the rules of {_short(bypass)}")
    if unread:
        return Result("H-SC-08", "UNKNOWN", f"can_admins_bypass not returned for {_short(unread)}")
    return Result(
        "H-SC-08",
        "PASS",
        f"admins cannot bypass the rules of {_short([str(e['name']) for e in environments])}",
    )


def check_cl_08(_ctx: Context) -> Result:
    return Result("H-CL-08", "UNKNOWN", "the audit has no read of the OIDC subject format")


def check_dp_04(ctx: Context) -> Result:
    state = ctx.reads.state("dependabot-alerts-status")
    if state == "missing":
        ctx.reads.need(("dependabot-alerts-status",))
    if state == "saved":
        ctx.reads.used.add("dependabot-alerts-status")
        return Result("H-DP-04", "PASS", "Dependabot alerts are on")
    if ctx.admin is True:
        return Result("H-DP-04", "GAP", "Dependabot alerts are off")
    return _unknown("H-DP-04", [save_name("dependabot-alerts-status")], "off, or not visible without admin")


def check_rl_05(ctx: Context) -> Result:
    data = ctx.reads.object("immutable-releases")
    enabled = data.get("enabled")
    if enabled is True:
        return Result("H-RL-05", "PASS", "immutable releases are on")
    if enabled is False:
        return Result("H-RL-05", "GAP", "immutable releases are off")
    return Result("H-RL-05", "UNKNOWN", "enabled missing from the immutable-releases read")


def _uploads(ctx: Context) -> list[tuple[Any, list[tuple[str, Any]]]] | None:
    """The workflows with registry upload jobs, from the checkout; ``None`` without ``--repo``."""
    if ctx.repo is None:
        return None
    return checks_files.registry_uploads(checks_files.Context.load(ctx.repo, ctx.profile))


def _environment_name(job: Any) -> str | None:
    """The environment a job deploys to, when the file names it without an expression."""
    value = job.get("environment")
    if isinstance(value, dict):
        value = value.get("name")
    if not isinstance(value, str) or not value or "${{" in value:
        return None
    return value


def _tag_sample(pattern: str) -> str:
    """A tag name the deployment pattern *pattern* matches, to test the rulesets against."""
    sample = re.sub(r"\[[^\]]*\]", "1", pattern)
    return "refs/tags/" + sample.replace("**", "1").replace("*", "1")


def check_rl_08(ctx: Context) -> Result:
    uploads = _uploads(ctx)
    if uploads is None:
        return Result("H-RL-08", "UNKNOWN", "no checkout given (--repo), so the upload jobs were not found")
    if not uploads:
        return Result("H-RL-08", "PASS", "no workflow uploads to a package registry")
    gaps: list[str] = []
    names: set[str] = set()
    for workflow, jobs in uploads:
        gaps.extend(checks_files.upload_trigger_gaps(workflow))
        for job_id, job in jobs:
            name = _environment_name(job)
            if name is None:
                gaps.append(f"{workflow.path} job {job_id}: uploads without a named environment")
            else:
                names.add(name)
    environments = {str(e["name"]): e for e in ctx.environments()}
    custom = sorted(
        n
        for n in names
        if n in environments
        and (environments[n].get("deployment_branch_policy") or {}).get("custom_branch_policies")
    )
    ctx.reads.need(("ruleset-list",), *(("environment-branch-policies", n) for n in custom))
    unknown: list[str] = []
    patterns: list[str] = []
    for name in sorted(names):
        if name not in environments:
            gaps.append(f"environment {name!r} does not exist")
            continue
        if name not in custom:
            gaps.append(f"environment {name!r} does not limit deployments to tags")
            continue
        try:
            policies = [
                p for p in ctx.reads.values("environment-branch-policies", name) if isinstance(p, dict)
            ]
        except Unreadable as exc:
            unknown.append(exc.name)
            continue
        branches = [str(p.get("name")) for p in policies if p.get("type", "branch") != "tag"]
        tags = [str(p.get("name")) for p in policies if p.get("type") == "tag"]
        if branches or not tags:
            gaps.append(
                f"environment {name!r} deploys from branches {_short(branches)}"
                if branches
                else f"environment {name!r} allows no tag"
            )
        patterns.extend(tags)
    try:
        rulesets, failed = ctx.rulesets("tag")
        unknown.extend(failed)
    except Unreadable as exc:
        rulesets = []
        unknown.append(exc.name)
    default = ctx.default_branch()
    for pattern in sorted(set(patterns)):
        ref = _tag_sample(pattern)
        locked = created = False
        for ruleset in rulesets:
            if not ref_matches(ruleset.get("conditions"), ref, default_branch=default):
                continue
            kinds = {r.get("type") for r in ruleset.get("rules") or [] if isinstance(r, dict)}
            actors = [a for a in ruleset.get("bypass_actors") or [] if isinstance(a, dict)]
            if {"update", "deletion"} <= kinds and not actors:
                locked = True
            if "creation" in kinds and actors and all(a.get("actor_type") == "Team" for a in actors):
                created = True
        if not locked:
            gaps.append(f"tags {pattern!r}: no ruleset without bypass blocks updating and deleting them")
        if not created:
            gaps.append(f"tags {pattern!r}: no ruleset lets only a release-managers team create them")
    if gaps:
        return Result("H-RL-08", "GAP", "; ".join(gaps))
    if unknown:
        return _unknown("H-RL-08", unknown, "upload environments and tag rulesets only partly read")
    return Result(
        "H-RL-08",
        "PASS",
        f"uploads run only from tags {_short(sorted(set(patterns)))} that only a release-managers team creates "
        "and no one moves or deletes",
    )


def check_rl_11(ctx: Context) -> Result:
    uploads = _uploads(ctx)
    if uploads is None:
        return Result("H-RL-11", "UNKNOWN", "no checkout given (--repo), so the upload jobs were not found")
    if not uploads:
        return Result("H-RL-11", "PASS", "no workflow uploads to a package registry")
    environments = {str(e["name"]): e for e in ctx.environments()}
    gaps: list[str] = []
    for workflow, jobs in uploads:
        for job_id, job in jobs:
            where = f"{workflow.path} job {job_id}"
            if not any(
                checks_files.APPROVALS_READ.search(checks_files.run_of(step))
                for step in checks_files.steps_of(job)
            ):
                gaps.append(f"{where}: does not refuse an approval by whoever started the upload")
            name = _environment_name(job)
            env = environments.get(name) if name else None
            if env is None:
                gaps.append(f"{where}: no environment with reviewers")
                continue
            reviewers, prevent_self = _reviewers(env)
            if not reviewers:
                gaps.append(f"environment {name!r}: no required reviewers")
            elif prevent_self is not True:
                gaps.append(f"environment {name!r}: self-review allowed")
    if gaps:
        return Result("H-RL-11", "GAP", "; ".join(dict.fromkeys(gaps)))
    return Result(
        "H-RL-11",
        "PASS",
        "every upload waits for a reviewer other than the deployer and refuses the starter's approval",
    )


def check_cc_02(_ctx: Context) -> Result:
    return Result("H-CC-02", "UNKNOWN", "the audit has no read of the private advisory intake setting")


def check_mn_01(ctx: Context) -> Result:
    analysis = ctx.settings().get("security_and_analysis")
    if not isinstance(analysis, dict):
        return Result("H-MN-01", "UNKNOWN", "security_and_analysis is not returned without admin permission")
    states = {
        label: (analysis.get(key) or {}).get("status")
        for label, key in (
            ("secret scanning", "secret_scanning"),
            ("push protection", "secret_scanning_push_protection"),
        )
    }
    off = [label for label, status in states.items() if status != "enabled"]
    if not off:
        return Result("H-MN-01", "PASS", "secret scanning and push protection are enabled")
    if all(states[label] is None for label in off):
        return Result("H-MN-01", "UNKNOWN", f"{_short(off)} not returned by the read")
    return Result("H-MN-01", "GAP", f"{_short(off)} not enabled")


def _workflow_texts(repo: Path) -> list[str]:
    texts: list[str] = []
    for pattern in (".github/workflows/*.yml", ".github/workflows/*.yaml"):
        for path in sorted(repo.glob(pattern)):
            try:
                texts.append(path.read_text(encoding="utf-8"))
            except OSError, UnicodeDecodeError:
                continue
    return texts


_CODE_SCANNING = re.compile(r"github/codeql-action/(?:analyze|upload-sarif)@")


def check_mn_02(ctx: Context) -> Result:
    if ctx.repo is not None and any(_CODE_SCANNING.search(t) for t in _workflow_texts(ctx.repo)):
        return Result("H-MN-02", "PASS", "a workflow uploads code scanning results")
    where = (
        "no workflow uploads code scanning results" if ctx.repo is not None else "no checkout given (--repo)"
    )
    return Result("H-MN-02", "UNKNOWN", f"{where}; the code scanning default setup has no read in the audit")


def check_mn_04(ctx: Context) -> Result:
    used = sorted(ctx.reads.used)
    if not used:
        return Result("H-MN-04", "UNKNOWN", "no setting was read back from the API in this run")
    return Result("H-MN-04", "PASS", f"settings read back from the API in this run: {_short(used, 6)}")


# --- H-ASF-03: .asf.yaml declared state against the live settings -----------

#: `.asf.yaml` key under `enabled_merge_buttons` -> `repo-settings` field.
_MERGE_BUTTONS = {
    "merge": "allow_merge_commit",
    "squash": "allow_squash_merge",
    "rebase": "allow_rebase_merge",
}
#: `.asf.yaml` key under `pull_requests` -> `repo-settings` field.
_PR_OPTIONS = {
    "allow_auto_merge": "allow_auto_merge",
    "allow_update_branch": "allow_update_branch",
    "del_branch_on_merge": "delete_branch_on_merge",
}
#: `.asf.yaml` boolean under a protected branch -> branch protection field holding `enabled`.
_BRANCH_FLAGS = ("required_signatures", "required_linear_history", "required_conversation_resolution")
_REVIEW_FIELDS = (
    "dismiss_stale_reviews",
    "require_last_push_approval",
    "require_code_owner_reviews",
    "required_approving_review_count",
)


@dataclass
class _Comparison:
    compared: int = 0
    differ: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    def check(self, path: str, declared: object, live: object) -> None:
        self.compared += 1
        if declared != live:
            self.differ.append(f"{path} declared {_show(declared)}, live {_show(live)}")


def _show(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "unset"
    if isinstance(value, (list, set, tuple)):
        return "[" + ", ".join(sorted(str(v) for v in value)) + "]"
    return str(value)


def _contexts(spec: dict[str, Any]) -> set[str]:
    contexts = {str(c) for c in spec.get("contexts") or [] if c}
    for check in spec.get("checks") or []:
        if isinstance(check, dict) and check.get("context"):
            contexts.add(str(check["context"]))
    return contexts


def _compare_branch(ctx: Context, cmp: _Comparison, branch: str, spec: object) -> None:
    prefix = f"protected_branches.{branch}"
    state = ctx.reads.state("branch-protection-get", branch)
    if state == "failed":
        if ctx.admin is not True:
            cmp.unknown.append(save_name("branch-protection-get", branch))
            return
        live: dict[str, Any] = {}
        if spec is not None:
            cmp.compared += 1
            cmp.differ.append(f"{prefix} declared, live has no branch protection")
            return
    else:
        try:
            live = ctx.reads.object("branch-protection-get", branch)
        except Unreadable as exc:
            cmp.unknown.append(exc.name)
            return
    if not isinstance(spec, dict):
        return
    for flag in _BRANCH_FLAGS:
        if flag in spec:
            cmp.check(f"{prefix}.{flag}", spec[flag] is True, _enabled(live.get(flag)))
    reviews = spec.get("required_pull_request_reviews")
    if isinstance(reviews, dict):
        live_reviews = live.get("required_pull_request_reviews") or {}
        for key in _REVIEW_FIELDS:
            if key in reviews:
                cmp.check(
                    f"{prefix}.required_pull_request_reviews.{key}", reviews[key], live_reviews.get(key)
                )
    checks = spec.get("required_status_checks")
    if isinstance(checks, dict):
        live_checks = live.get("required_status_checks") or {}
        if "strict" in checks:
            cmp.check(f"{prefix}.required_status_checks.strict", checks["strict"], live_checks.get("strict"))
        if "contexts" in checks or "checks" in checks:
            cmp.check(f"{prefix}.required_status_checks.contexts", _contexts(checks), _contexts(live_checks))


def _compare_environment(
    ctx: Context, cmp: _Comparison, name: str, spec: object, live_envs: dict[str, dict[str, Any]]
) -> None:
    prefix = f"environments.{name}"
    live = live_envs.get(name)
    if live is None:
        cmp.compared += 1
        cmp.differ.append(f"{prefix} declared, no such environment live")
        return
    if not isinstance(spec, dict):
        return
    if "wait_timer" in spec:
        cmp.check(f"{prefix}.wait_timer", spec["wait_timer"], _wait_timer(live))
    reviewers, prevent_self = _reviewers(live)
    if "prevent_self_review" in spec:
        cmp.check(f"{prefix}.prevent_self_review", spec["prevent_self_review"] is True, prevent_self is True)
    if "required_reviewers" in spec:
        declared = {
            str(r.get("id") if isinstance(r, dict) else r).lower()
            for r in spec.get("required_reviewers") or []
        }
        cmp.check(f"{prefix}.required_reviewers", declared, {r.lower() for r in reviewers})
    policy = spec.get("deployment_branch_policy")
    if isinstance(policy, dict):
        live_policy = live.get("deployment_branch_policy") or {}
        if "protected_branches" in policy:
            cmp.check(
                f"{prefix}.deployment_branch_policy.protected_branches",
                policy["protected_branches"] is True,
                live_policy.get("protected_branches") is True,
            )
        if "policies" in policy:
            declared = {
                str(p.get("name") if isinstance(p, dict) else p) for p in policy.get("policies") or []
            }
            if not live_policy.get("custom_branch_policies"):
                cmp.check(f"{prefix}.deployment_branch_policy.policies", declared, set())
                return
            try:
                live_policies = ctx.reads.values("environment-branch-policies", name)
            except Unreadable as exc:
                cmp.unknown.append(exc.name)
                return
            cmp.check(
                f"{prefix}.deployment_branch_policy.policies",
                declared,
                {str(p.get("name")) for p in live_policies if isinstance(p, dict)},
            )


def compare_declared(ctx: Context, declared: dict[str, Any]) -> _Comparison:
    """Compare the declared ``github`` keys with the saved reads."""
    cmp = _Comparison()
    reads = ctx.reads
    branches = declared.get("protected_branches")
    branches = branches if isinstance(branches, dict) else {}
    environments = declared.get("environments")
    environments = environments if isinstance(environments, dict) else {}
    needed: list[tuple[str, ...]] = [("branch-protection-get", str(b)) for b in branches]
    if declared.get("enabled_merge_buttons") is not None or declared.get("pull_requests") is not None:
        needed.append(("repo-settings",))
    if declared.get("rulesets") is not None:
        needed.append(("ruleset-list",))
    if environments:
        needed.append(("environment-list",))
    if "dependabot_alerts" in declared:
        needed.append(("dependabot-alerts-status",))
    reads.need(*needed)

    for group, mapping in (("enabled_merge_buttons", _MERGE_BUTTONS), ("pull_requests", _PR_OPTIONS)):
        spec = declared.get(group)
        if not isinstance(spec, dict):
            continue
        try:
            settings = ctx.settings()
        except Unreadable as exc:
            cmp.unknown.append(exc.name)
            continue
        for key, live_key in mapping.items():
            if key in spec:
                cmp.check(f"{group}.{key}", spec[key] is True, settings.get(live_key) is True)

    if "dependabot_alerts" in declared:
        state = reads.state("dependabot-alerts-status")
        if state == "saved":
            reads.used.add("dependabot-alerts-status")
            cmp.check("dependabot_alerts", declared["dependabot_alerts"] is True, True)
        elif ctx.admin is True:
            cmp.check("dependabot_alerts", declared["dependabot_alerts"] is True, False)
        else:
            cmp.unknown.append(save_name("dependabot-alerts-status"))

    for branch, spec in branches.items():
        _compare_branch(ctx, cmp, str(branch), spec)

    rulesets = declared.get("rulesets")
    if isinstance(rulesets, list):
        try:
            live_names = {str(r.get("name")) for r in reads.values("ruleset-list") if isinstance(r, dict)}
        except Unreadable as exc:
            cmp.unknown.append(exc.name)
        else:
            for entry in rulesets:
                if isinstance(entry, dict) and entry.get("name"):
                    cmp.compared += 1
                    if str(entry["name"]) not in live_names:
                        cmp.differ.append(f"rulesets.{entry['name']} declared, no ruleset of that name live")

    if environments:
        try:
            live_envs = {str(e["name"]): e for e in ctx.environments()}
        except Unreadable as exc:
            cmp.unknown.append(exc.name)
        else:
            custom = [
                str(name)
                for name, spec in environments.items()
                if isinstance(spec, dict)
                and isinstance(spec.get("deployment_branch_policy"), dict)
                and "policies" in spec["deployment_branch_policy"]
                and ((live_envs.get(str(name)) or {}).get("deployment_branch_policy") or {}).get(
                    "custom_branch_policies"
                )
            ]
            reads.need(*(("environment-branch-policies", name) for name in custom))
            for name, spec in environments.items():
                _compare_environment(ctx, cmp, str(name), spec, live_envs)
    return cmp


#: The ``github`` keys of ``.asf.yaml`` the declared-versus-live comparison reads.
COMPARED_KEYS = (
    "protected_branches",
    "rulesets",
    "environments",
    "pull_requests",
    "enabled_merge_buttons",
    "dependabot_alerts",
)


def declared_github(text: str) -> dict[str, Any]:
    """The compared ``github`` keys of an ``.asf.yaml`` document; other keys are dropped.

    Parsed as ``.asf.yaml`` is read: YAML 1.1 booleans, and anchors, aliases,
    tags or a second document raise :class:`yaml_subset.YamlError`.
    """
    document = yaml_subset.loads(text, yaml11=True, strict=True)
    if document is None:
        return {}
    if not isinstance(document, dict):
        raise ValueError("the document is not a mapping")
    github = document.get("github")
    if github is None:
        return {}
    if not isinstance(github, dict):
        raise ValueError("`github` is not a mapping")
    return {key: github[key] for key in COMPARED_KEYS if key in github}


def check_asf_03(ctx: Context) -> Result:
    if ctx.repo is None:
        return Result("H-ASF-03", "UNKNOWN", "no checkout given (--repo), so .asf.yaml was not compared")
    path = ctx.repo / ".asf.yaml"
    if not path.is_file():
        return Result("H-ASF-03", "PASS", "no .asf.yaml in the checkout, so nothing is declared")
    try:
        declared = declared_github(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return Result("H-ASF-03", "UNKNOWN", f".asf.yaml could not be read: {exc}")
    cmp = compare_declared(ctx, declared)
    if cmp.differ:
        return Result(
            "H-ASF-03",
            "GAP",
            f"{len(cmp.differ)} of {cmp.compared} declared settings differ from the live state: {_short(cmp.differ, 3)}",
        )
    if cmp.unknown:
        return _unknown(
            "H-ASF-03", cmp.unknown, f"{cmp.compared} declared settings match, some could not be read"
        )
    if not cmp.compared:
        return Result("H-ASF-03", "PASS", ".asf.yaml declares none of the compared settings")
    return Result("H-ASF-03", "PASS", f"all {cmp.compared} compared .asf.yaml settings match the live state")


#: Measure ID -> its check.
CHECKS: dict[str, Callable[[Context], Result]] = {
    "H-BR-01": check_br_01,
    "H-BR-02": check_br_02,
    "H-BR-03": check_br_03,
    "H-BR-04": check_br_04,
    "H-BR-07": check_br_07,
    "H-BR-08": check_br_08,
    "H-BR-09": check_br_09,
    "H-BR-10": check_br_10,
    "H-WF-14": check_wf_14,
    "H-SC-01": check_sc_01,
    "H-SC-02": check_sc_02,
    "H-SC-04": check_sc_04,
    "H-SC-05": check_sc_05,
    "H-SC-06": check_sc_06,
    "H-SC-08": check_sc_08,
    "H-CL-08": check_cl_08,
    "H-DP-04": check_dp_04,
    "H-RL-05": check_rl_05,
    "H-RL-08": check_rl_08,
    "H-RL-11": check_rl_11,
    "H-CC-02": check_cc_02,
    "H-MN-01": check_mn_01,
    "H-MN-02": check_mn_02,
    "H-MN-04": check_mn_04,
    "H-ASF-03": check_asf_03,
}

#: The reads each check needs before any other read, asked for together so a
#: run needs at most one round per level of dependent reads.
FIRST_READS: dict[str, tuple[str, ...]] = {
    "H-BR-01": ("repo-settings", "ruleset-list"),
    "H-BR-02": ("repo-settings", "ruleset-list", "environment-list"),
    "H-BR-03": ("repo-settings", "ruleset-list"),
    "H-BR-04": ("repo-settings", "ruleset-list"),
    "H-BR-07": ("ruleset-list",),
    "H-BR-08": ("repo-settings", "ruleset-list"),
    "H-BR-09": ("repo-settings", "ruleset-list"),
    "H-WF-14": ("actions-workflow-permissions",),
    "H-SC-01": ("secret-names",),
    "H-SC-02": ("environment-list",),
    "H-SC-04": ("secret-names", "environment-list"),
    "H-SC-05": ("secret-names", "environment-list"),
    "H-SC-08": ("environment-list",),
    "H-DP-04": ("dependabot-alerts-status",),
    "H-RL-05": ("immutable-releases",),
    "H-RL-08": ("repo-settings", "ruleset-list", "environment-list"),
    "H-RL-11": ("environment-list",),
    "H-MN-01": ("repo-settings",),
}

#: Checks that summarise the others; they run last.
_LAST = ("H-MN-04",)


def run_checks(measures: list[dict[str, Any]], ctx: Context) -> tuple[list[Result], list[Need]]:
    """Results for the API-owned *measures* in their order, and the reads still needed."""
    owned = [m for m in measures if owner(m) == SOURCE]
    first = [(op,) for m in owned for op in FIRST_READS.get(str(m.get("id")), ())]
    if ctx.profile == "asf" and owned:
        # The admin check is not part of the asf selection; it tells a 404 for "off" from "not visible".
        first.append(("repo-viewer-permissions",))
    ctx.reads.want(*first)
    results: dict[str, Result] = {}
    order = [m for m in owned if m.get("id") not in _LAST] + [m for m in owned if m.get("id") in _LAST]
    for measure in order:
        measure_id = str(measure["id"])
        check = CHECKS.get(measure_id)
        if check is None:
            results[measure_id] = Result(
                measure_id, "UNKNOWN", "no API check for this measure yet", str(measure.get("detect") or "")
            )
            continue
        try:
            results[measure_id] = check(ctx)
        except Missing:
            continue
        except Unreadable as exc:
            results[measure_id] = _unknown(measure_id, [exc.name], "a read the check needs is unavailable")
    ordered = [results[str(m["id"])] for m in owned if str(m["id"]) in results]
    return ordered, list(ctx.reads.needs.values())


# --------------------------------------------------------------------------
# Command
# --------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-check-api",
        description="Check the hardening measures that read the GitHub API, from saved vetted reads.",
    )
    parser.add_argument(
        "--selection", type=Path, required=True, help="the --out file of repo-hardening-select"
    )
    parser.add_argument("--reads", type=Path, help="directory of reads saved with vetted-op-read --save")
    parser.add_argument(
        "--failed",
        action="append",
        default=[],
        metavar="NAME",
        help="save name of a read that failed (vetted-op-read saved nothing); repeatable",
    )
    parser.add_argument(
        "--repo", type=Path, help="checkout of the repository (workflows; .asf.yaml under asf)"
    )
    parser.add_argument("--out", type=Path, help="write the result records to this JSON file")
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    """The document printed by :func:`main`, and the exit code."""
    args = _parser().parse_args(argv)
    try:
        selection = json.loads(args.selection.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read the selection: {exc}"}, 1
    profile = selection.get("profile") if isinstance(selection, dict) else None
    measures = selection.get("measures") if isinstance(selection, dict) else None
    if not isinstance(profile, str) or not isinstance(measures, list):
        return {"ok": False, "error": "the selection has no profile or measures"}, 1
    if args.reads is not None and not args.reads.is_dir():
        return {"ok": False, "error": f"--reads {args.reads} is not a directory"}, 1
    # `.asf.yaml` is never read outside the asf profile; the checkout is still used for workflows.
    ctx = Context(Reads(args.reads, args.failed), profile, args.repo)
    results, needs = run_checks(measures, ctx)
    if needs:
        return {
            "ok": False,
            "needs": [n.as_dict() for n in needs],
            "hint": "save each read with vetted-op-read --caller repo-hardening-audit --save <save> <op> <args>, "
            "pass failed ones with --failed <save>, and run again",
        }, EXIT_NEEDS_READS
    document = {
        "schema": SCHEMA,
        "profile": profile,
        "source": SOURCE,
        "results": [r.as_dict() for r in results],
    }
    if args.out is not None:
        args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    counts: dict[str, int] = {}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return {
        "ok": True,
        "profile": profile,
        "source": SOURCE,
        "counts": counts,
        "out": str(args.out) if args.out else None,
    }, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-check-api``."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
