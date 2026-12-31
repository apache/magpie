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

"""Plan the repository settings changes of the hardening apply step, and verify each one.

``repo-hardening-apply-settings`` starts from the summary JSON that
``repo-hardening-report --out`` writes.  It never starts a process and makes
no network call: the skill runs every write and read itself, one command line
at a time, so the user's permission prompt confirms each write.

``plan``
    Picks the GAP measures (and, for requests, the UNKNOWN ones) whose route
    under the summary's profile is a settings change, and prints the plan as
    Markdown.

    * Under ``self-admin`` it lists the ordered steps and writes them as JSON
      (``--out``).  Each step holds the exact ``vetted-op`` write command line,
      limited to the writes of the ``repo-hardening-apply`` grant
      (:data:`APPLY_WRITES`), and the ``vetted-op-read --save`` command lines
      that read the setting before and after the write, with the values the
      read-back must show.  Ruleset documents are written into the vetted-ops
      workspace.  A measure whose change has no write in the grant, or needs an
      input the command was not given, is listed as a change to make by hand.
    * Under ``asf`` it renders one INFRA ticket (Jira summary and
      description) per measure group from ``templates/infra-ticket.tmpl``.
    * Under ``delegated`` it renders one request per recipient and measure
      group from ``templates/admin-request.tmpl``; nothing in it names an ASF
      system.

``verify``
    Compares the saved read-back of one step with the step's expected values:
    exit 0 when they match, 1 when they differ (before, expected and actual
    are printed), 3 when the read is missing.  Every save name carries the
    plan's random id, and a save older than the plan file counts as missing.
    A ruleset is checked against the id the create command printed
    (``--created-id``): no bypass actor, the same branch conditions, the same
    rules.  ``--before-write`` checks only that the ruleset document still has
    the hash the plan recorded; run it just before the write.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import string
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from repo_hardening.checks_api import CONFIRM
from repo_hardening.results import cell, request_recipient

SCHEMA = 1
PLAN_KIND = "repo-hardening-settings-plan"

#: The vetted-ops caller whose grant every command line names.
CALLER = "repo-hardening-apply"

#: The writes of the ``repo-hardening-apply`` grant (tools/vetted-ops/README.md,
#: "Configuration"); ``environment-put`` is left out of the grant on purpose.
APPLY_WRITES = frozenset(
    {
        "ruleset-create",
        "environment-branch-policy-add",
        "repo-set-pr-option",
        "actions-restrict-workflow-permissions",
        "repo-enable-security-feature",
    }
)

#: The reads of the same grant, used before and after each write.
APPLY_READS = frozenset(
    {
        "ruleset-get",
        "environment-get",
        "environment-branch-policies",
        "actions-workflow-permissions",
        "repo-settings",
        "dependabot-alerts-status",
        "repo-viewer-permissions",
        "asf-allowlist",
        "asf-allowlist-issues",
    }
)

#: The vetted-ops launcher, which runs the dispatchers on the protected uv cache.
VETTED_OPS_LAUNCHER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"

#: Where the ruleset documents go, under the vetted-ops workspace.
DOCUMENT_DIR = "hardening-settings"

#: Stands for the id the ruleset create command printed, in a read-back command line.
CREATED_ID = "<created-id>"

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_INPUT = 2
EXIT_READ_MISSING = 3

#: A branch or tag pattern as a ruleset condition takes it after ``refs/heads/`` or
#: ``refs/tags/``: a literal first character, then letters, digits, ``.``, ``_``,
#: ``-``, ``/`` and ``*``.
_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/*-]{0,199}$")
#: A status check name as the checks API shows it.
_CHECK_NAME = re.compile(r"^[^\x00-\x1f]{1,200}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

#: A route under ``self-admin`` that the skill makes through the GitHub API.
_API_ROUTE = re.compile(r"\bAPI\b")


class InputError(Exception):
    """An input is missing, unreadable or not of the documented shape."""


# --- what each measure changes ----------------------------------------------------


#: The setting each measure asks for, in words that fit both the INFRA ticket and
#: the request to the admins (no ASF wording).
CHANGE = {
    "H-BR-01": "Require a pull request with at least one approval before merging into the default branch, "
    "dismiss stale approvals when new commits are pushed, and require approval of the most recent push.",
    "H-BR-02": "Give every branch that can publish (every branch an environment with credentials accepts) "
    "review rules at least as strict as the default branch.",
    "H-BR-03": "Block force pushes and deletion on the default branch and the release branches.",
    "H-BR-04": "Require the CI status checks on the default branch, and allow auto-merge only together "
    "with required checks.",
    "H-BR-06": "Require review from code owners on the default branch.",
    "H-BR-07": "Add a tag ruleset that blocks updating and deleting release tags.",
    "H-BR-08": "Require signed commits on the default branch.",
    "H-BR-09": "Let only the publish job (the GitHub Actions app or a deploy key held in a protected "
    "environment) update the branches whose push publishes.",
    "H-BR-10": "Review the people with admin or maintain permission and remove those who no longer need it.",
    "H-WF-01": "Set the default GITHUB_TOKEN permission to read-only (Settings, Actions, General, "
    "Workflow permissions).",
    "H-WF-05": "Require approval before workflows run for all outside contributors (Settings, Actions, "
    "General, Approval for running fork pull request workflows).",
    "H-WF-11": "Make the workflow linter job a required status check on the default branch.",
    "H-WF-12": "Delete the secrets of services the workflows no longer use.",
    "H-WF-14": 'Turn off "Allow GitHub Actions to create and approve pull requests" (Settings, Actions, '
    "General, Workflow permissions).",
    "H-SC-01": "Move every secret a workflow uses into the environment that uses it (set the environment "
    "copy first, then delete the repository copy), and stop sharing organisation secrets the repository "
    "no longer uses.",
    "H-SC-02": "For each environment with secrets: allow only reviewed branches, set the wait timer to 0, "
    "add required reviewers and turn on prevent self-review.",
    "H-SC-04": "Delete the secrets no workflow uses.",
    "H-SC-05": "Replace the credentials of jobs that only read with read-only ones, such as a pull-only "
    "registry token.",
    "H-SC-06": "Hold write deploy keys only in environments that branches with direct pushes cannot use.",
    "H-SC-08": "Turn off administrator bypass of the environment protection rules (can_admins_bypass: false).",
    "H-DP-04": "Turn on Dependabot alerts.",
    "H-RL-01": "Publish packages through trusted publishing and remove long-lived registry tokens.",
    "H-RL-05": "Turn on immutable releases (Settings, General, Releases).",
    "H-RL-08": "Add tag rulesets for the release tags the upload environment deploys from: one that blocks "
    "updating and deleting them with no bypass, and one that blocks creating them for everyone but a team of "
    "release managers; limit the upload environment's deployments to those tags.",
    "H-RL-11": "Give the upload environment the release managers as required reviewers and turn on prevent "
    "self-review.",
    "H-RL-06": "Allow auto-merge, so bot pull requests merge once a maintainer approves them and the "
    "required checks pass.",
    "H-MN-01": "Turn on secret scanning and push protection.",
    "H-MN-02": "Turn on code scanning default setup, or accept a workflow that uploads results on pull "
    "requests and the default branch.",
}

#: The measure groups one ticket or request covers, by catalogue category.
GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("branches", "branch and tag rules", ("BR",)),
    ("actions", "Actions settings", ("WF",)),
    ("secrets", "secrets, environments and deploy keys", ("SC",)),
    ("features", "repository features", ("DP", "MN", "CC")),
    ("releases", "release settings", ("RL",)),
)
OTHER_GROUP = ("other", "other settings")


def group_of(measure_id: str) -> tuple[str, str]:
    """``(key, title)`` of the group a measure's ticket or request belongs to."""
    category = measure_id.split("-")[1] if measure_id.count("-") >= 2 else ""
    for key, title, categories in GROUPS:
        if category in categories:
            return key, title
    return OTHER_GROUP


# --- inputs -----------------------------------------------------------------------


@dataclass(frozen=True)
class Inputs:
    """The values a recipe may need that the summary does not hold."""

    release_branches: tuple[str, ...] = ()
    release_tags: tuple[str, ...] = ()
    required_checks: tuple[str, ...] = ()


def _checked_patterns(values: Iterable[str], what: str) -> tuple[str, ...]:
    out = []
    for value in values:
        if ".." in value or "//" in value or value.endswith("/") or not _PATTERN.fullmatch(value):
            raise InputError(
                f"{what} {value!r}: a pattern starts with a letter or digit and holds letters, "
                "digits, '.', '_', '-', '/' and '*'"
            )
        out.append(value)
    return tuple(out)


def _checked_checks(values: Iterable[str]) -> tuple[str, ...]:
    out = []
    for value in values:
        if not _CHECK_NAME.fullmatch(value) or value != value.strip():
            raise InputError(f"required check {value!r}: one line of at most 200 characters")
        out.append(value)
    return tuple(out)


def load_summary(path: Path) -> dict[str, Any]:
    """The ``repo-hardening-report --out`` file, checked for the keys this module reads."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"{path}: cannot read the summary: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"{path}: the summary is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise InputError(f"{path}: not a schema {SCHEMA} summary of repo-hardening-report --out")
    if data.get("profile") not in ("asf", "self-admin", "delegated"):
        raise InputError(f"{path}: profile {data.get('profile')!r} is not asf, self-admin or delegated")
    rows = data.get("results")
    if not isinstance(rows, list):
        raise InputError(f"{path}: `results` is not a list")
    for index, row in enumerate(rows):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not isinstance(row.get("status"), str)
        ):
            raise InputError(f"{path}: results[{index}] has no `id` or `status`")
        if row.get("route") is not None and not isinstance(row["route"], str):
            raise InputError(f"{path}: results[{index}] ({row['id']}): `route` is not a string")
    return data


# --- self-admin: the steps ----------------------------------------------------------


def _document_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _ruleset(
    measure_id: str, name: str, target: str, include: list[str], rules: list[dict[str, Any]]
) -> dict[str, Any]:
    """An active ruleset document with no bypass actor, as ``check_ruleset`` takes it."""
    return {
        "name": f"{name} ({measure_id})",
        "target": target,
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": include, "exclude": []}},
        "rules": rules,
    }


def _pull_request_rule(*, code_owners: bool) -> dict[str, Any]:
    return {
        "type": "pull_request",
        "parameters": {
            "required_approving_review_count": 1,
            "dismiss_stale_reviews_on_push": not code_owners,
            "require_code_owner_review": code_owners,
            "require_last_push_approval": not code_owners,
            "required_review_thread_resolution": False,
        },
    }


@dataclass
class Step:
    """One write of the plan, with the reads around it."""

    measures: list[str]
    title: str
    op: str
    params: list[str]
    before: dict[str, Any] | None
    read: dict[str, Any]
    expect: dict[str, Any]
    document: dict[str, Any] | None = None

    def key(self) -> tuple[str, ...]:
        return (self.op, *self.params) if self.document is None else (self.op, self.document["name"])


#: A step recipe: ``(steps, None)`` or ``([], reason to make it by hand)``.
Recipe = Callable[[str, Inputs, Mapping[str, str]], tuple[list[Step], str | None]]


def _fields_step(
    measure_id: str, title: str, op: str, params: list[str], read_op: str, fields: dict[str, Any]
) -> Step:
    read = {"op": read_op, "params": []}
    return Step([measure_id], title, op, params, dict(read), read, {"kind": "fields", "fields": fields})


def _ruleset_step(measure_id: str, title: str, document: dict[str, Any]) -> Step:
    return Step(
        [measure_id],
        title,
        "ruleset-create",
        [],
        None,
        {"op": "ruleset-get", "params": [], "id_from_write": True},
        {"kind": "ruleset"},
        document,
    )


def _restrict_token(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    step = _fields_step(
        measure_id,
        "Default GITHUB_TOKEN read-only; workflows cannot approve pull requests",
        "actions-restrict-workflow-permissions",
        [],
        "actions-workflow-permissions",
        {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False},
    )
    return [step], None


def _secret_scanning(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    steps = [
        _fields_step(
            measure_id,
            f"Turn on {label}",
            "repo-enable-security-feature",
            [feature],
            "repo-settings",
            {f"security_and_analysis.{feature}.status": "enabled"},
        )
        for feature, label in (
            ("secret_scanning", "secret scanning"),
            ("secret_scanning_push_protection", "push protection"),
        )
    ]
    return steps, None


def _dependabot_alerts(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    read = {"op": "dependabot-alerts-status", "params": []}
    step = Step(
        [measure_id],
        "Turn on Dependabot alerts",
        "repo-enable-security-feature",
        ["dependabot_alerts"],
        dict(read),
        read,
        {"kind": "exit-zero"},
    )
    return [step], None


def _auto_merge(
    measure_id: str, _inputs: Inputs, statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    if statuses.get("H-BR-04") != "PASS":
        return [], "allow auto-merge only once the default branch has required status checks (H-BR-04)"
    step = _fields_step(
        measure_id,
        "Allow auto-merge",
        "repo-set-pr-option",
        ["allow_auto_merge", "true"],
        "repo-settings",
        {"allow_auto_merge": True},
    )
    return [step], None


def _default_review(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    document = _ruleset(
        measure_id,
        "Default branch review",
        "branch",
        ["~DEFAULT_BRANCH"],
        [_pull_request_rule(code_owners=False)],
    )
    return [_ruleset_step(measure_id, "Ruleset: approved pull request on the default branch", document)], None


def _code_owners(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    document = _ruleset(
        measure_id, "Code owner review", "branch", ["~DEFAULT_BRANCH"], [_pull_request_rule(code_owners=True)]
    )
    return [_ruleset_step(measure_id, "Ruleset: code owner review on the default branch", document)], None


def _signatures(
    measure_id: str, _inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    document = _ruleset(
        measure_id, "Signed commits", "branch", ["~DEFAULT_BRANCH"], [{"type": "required_signatures"}]
    )
    return [_ruleset_step(measure_id, "Ruleset: signed commits on the default branch", document)], None


def _no_force_push(
    measure_id: str, inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    include = ["~DEFAULT_BRANCH", *(f"refs/heads/{p}" for p in inputs.release_branches)]
    document = _ruleset(
        measure_id,
        "No force push or deletion",
        "branch",
        include,
        [{"type": "deletion"}, {"type": "non_fast_forward"}],
    )
    title = "Ruleset: no force push or deletion on the default branch"
    if inputs.release_branches:
        title += " and " + ", ".join(inputs.release_branches)
    return [_ruleset_step(measure_id, title, document)], None


def _release_tags(
    measure_id: str, inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    if not inputs.release_tags:
        return [], "name the release tag patterns with --release-tag (for example v*)"
    document = _ruleset(
        measure_id,
        "Release tags",
        "tag",
        [f"refs/tags/{p}" for p in inputs.release_tags],
        [{"type": "deletion"}, {"type": "update"}],
    )
    title = "Tag ruleset: no update or deletion of " + ", ".join(inputs.release_tags)
    return [_ruleset_step(measure_id, title, document)], None


def _required_checks(
    measure_id: str, inputs: Inputs, _statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    if not inputs.required_checks:
        return [], "name the CI status checks to require with --required-check"
    document = _ruleset(
        measure_id,
        "Required status checks",
        "branch",
        ["~DEFAULT_BRANCH"],
        [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": name} for name in inputs.required_checks],
                },
            }
        ],
    )
    title = "Ruleset: required status checks " + ", ".join(inputs.required_checks)
    return [_ruleset_step(measure_id, title, document)], None


def _upload_tags(
    measure_id: str, inputs: Inputs, statuses: Mapping[str, str]
) -> tuple[list[Step], str | None]:
    """H-RL-08's no-bypass part: the release-tag ruleset of H-BR-07, so the two share one write."""
    steps, reason = _release_tags("H-BR-07", inputs, statuses)
    for step in steps:
        step.measures = [measure_id]
    return steps, reason


#: The measures the plan can change, each with its recipe.  Every other measure
#: whose route goes through the API is made by hand: the grant has no operation
#: for it (secrets, environments, deploy keys, the fork approval policy,
#: immutable releases, the private advisory intake, code scanning).
RECIPES: dict[str, Recipe] = {
    "H-BR-01": _default_review,
    "H-BR-03": _no_force_push,
    "H-BR-04": _required_checks,
    "H-BR-06": _code_owners,
    "H-BR-07": _release_tags,
    "H-RL-08": _upload_tags,
    "H-BR-08": _signatures,
    "H-WF-01": _restrict_token,
    "H-WF-14": _restrict_token,
    "H-DP-04": _dependabot_alerts,
    "H-RL-06": _auto_merge,
    "H-MN-01": _secret_scanning,
}

NO_OPERATION = "no operation of the repo-hardening-apply grant changes this setting; change it by hand"

#: What stays by hand for a measure whose recipe covers only part of it.
PARTLY_BY_HAND = {
    "H-RL-08": (
        "the upload environment, the release-managers team and the tag-creation ruleset with that team "
        "as its only bypass actor: repo-hardening-apply-publish writes the exact settings"
    ),
}


@dataclass
class Plan:
    """What ``plan`` decided for one summary."""

    profile: str
    steps: list[Step] = field(default_factory=list)
    by_hand: list[dict[str, str]] = field(default_factory=list)
    texts: list[dict[str, Any]] = field(default_factory=list)


def _open_rows(
    summary: Mapping[str, Any], measures: set[str] | None, statuses: tuple[str, ...]
) -> list[dict[str, Any]]:
    rows = [r for r in summary["results"] if r["status"] in statuses]
    if measures is not None:
        rows = [r for r in rows if r["id"] in measures]
    return rows


def plan_self_admin(summary: Mapping[str, Any], inputs: Inputs, measures: set[str] | None = None) -> Plan:
    """The ordered steps for the GAP measures whose route is the API, in the summary's listing order.

    A step two measures share (the token setting of H-WF-01 and H-WF-14) is
    listed once, under both.
    """
    statuses = {str(r["id"]): str(r["status"]) for r in summary["results"]}
    plan = Plan(profile="self-admin")
    seen: dict[tuple[str, ...], Step] = {}
    for row in _open_rows(summary, measures, ("GAP",)):
        measure_id = row["id"]
        route = row.get("route") or ""
        if not _API_ROUTE.search(route):
            # A review with someone else (the admin list): listed, never written.
            if request_recipient(route) is not None:
                plan.by_hand.append({"id": measure_id, "reason": route, "where": CONFIRM.get(measure_id, "")})
            continue
        recipe = RECIPES.get(measure_id)
        if recipe is None:
            plan.by_hand.append(
                {"id": measure_id, "reason": NO_OPERATION, "where": CONFIRM.get(measure_id, "")}
            )
            continue
        steps, reason = recipe(measure_id, inputs, statuses)
        if reason is not None:
            plan.by_hand.append({"id": measure_id, "reason": reason, "where": CONFIRM.get(measure_id, "")})
            continue
        if measure_id in PARTLY_BY_HAND:
            plan.by_hand.append(
                {"id": measure_id, "reason": PARTLY_BY_HAND[measure_id], "where": CONFIRM.get(measure_id, "")}
            )
        for step in steps:
            if step.op not in APPLY_WRITES:  # pragma: no cover - a recipe bug, kept as a guard
                raise AssertionError(f"{measure_id}: {step.op} is not in the {CALLER} grant")
            earlier = seen.get(step.key())
            if earlier is not None:
                earlier.measures.append(measure_id)
                continue
            seen[step.key()] = step
            plan.steps.append(step)
    return plan


def _quote(value: str) -> str:
    return value if re.fullmatch(r"[A-Za-z0-9_./~:<>-]+", value) else "'" + value.replace("'", "'\\''") + "'"


def write_command(op: str, params: Sequence[str]) -> str:
    """The ``vetted-op`` command line of one write; only writes of the grant."""
    if op not in APPLY_WRITES:
        raise ValueError(f"{op} is not a write of the {CALLER} grant")
    args = "".join(f" {_quote(p)}" for p in params)
    return f"{VETTED_OPS_LAUNCHER} vetted-op --caller {CALLER} {op}{args}"


def read_command(op: str, params: Sequence[str], save: str) -> str:
    """The ``vetted-op-read --save`` command line of one read; only reads of the grant."""
    if op not in APPLY_READS:
        raise ValueError(f"{op} is not a read of the {CALLER} grant")
    args = "".join(f" {_quote(p)}" for p in params)
    return f"{VETTED_OPS_LAUNCHER} vetted-op-read --caller {CALLER} --save {save} {op}{args}"


def _read_entry(read: Mapping[str, Any], save: str) -> dict[str, Any]:
    params = [CREATED_ID] if read.get("id_from_write") else list(read["params"])
    return {
        "op": read["op"],
        "params": params,
        "save": save,
        "command": read_command(read["op"], params, save),
    }


def new_plan_id() -> str:
    """A random id for one plan; every save name and document name of the plan carries it."""
    return secrets.token_hex(4)


def plan_document(
    plan: Plan, directory: Path, repository: str | None, plan_id: str
) -> tuple[dict[str, Any], dict[Path, bytes]]:
    """The plan JSON and the ruleset documents to write into the workspace, by path.

    Every save name is ``hardening-<plan id>-step-NN-{before,after}.json``, so a
    read saved for another plan is never taken for this one.
    """
    if not re.fullmatch(r"[0-9a-f]{8}", plan_id):
        raise ValueError(f"plan id {plan_id!r}: eight hexadecimal digits")
    files: dict[Path, bytes] = {}
    steps = []
    for index, step in enumerate(plan.steps, start=1):
        params = list(step.params)
        document_path = None
        document_sha256 = None
        if step.document is not None:
            path = directory / f"ruleset-{plan_id}-{index:02d}-{step.measures[0]}.json"
            data = _document_bytes(step.document)
            files[path] = data
            document_path = str(path)
            document_sha256 = hashlib.sha256(data).hexdigest()
            params = [document_path]
        prefix = f"hardening-{plan_id}-step-{index:02d}"
        steps.append(
            {
                "index": index,
                "measures": list(step.measures),
                "title": step.title,
                "op": step.op,
                "params": params,
                "write": write_command(step.op, params),
                "before": None if step.before is None else _read_entry(step.before, f"{prefix}-before.json"),
                "read": _read_entry(step.read, f"{prefix}-after.json"),
                "expect": step.expect,
                "document": step.document,
                "document_path": document_path,
                "document_sha256": document_sha256,
            }
        )
    document = {
        "schema": SCHEMA,
        "kind": PLAN_KIND,
        "plan_id": plan_id,
        "caller": CALLER,
        "repository": repository,
        "steps": steps,
        "by_hand": plan.by_hand,
    }
    return document, files


def _expected_text(entry: Mapping[str, Any]) -> list[str]:
    expect = entry["expect"]
    if expect["kind"] == "fields":
        return [f"{name} = {json.dumps(value)}" for name, value in expect["fields"].items()]
    if expect["kind"] == "exit-zero":
        return ["the read succeeds (the feature is on)"]
    return [f"ruleset {CREATED_ID} is active, with the rules and branches of the document above"]


def render_plan(document: Mapping[str, Any], plan_path: Path | None) -> str:
    steps = document["steps"]
    lines = ["# Repository settings: self-admin", ""]
    if steps:
        lines += [
            f"{len(steps)} settings writes, in this order.",
            "Each write is its own command, read back and verified before the next one.",
            "The run stops at the first write that fails, read-back that fails or value that differs.",
            "",
            "| # | Measures | Change | Operation |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {e['index']} | {', '.join(e['measures'])} | {cell(e['title'])} | `{e['op']}` |" for e in steps
        ]
        for entry in steps:
            lines += ["", f"## Step {entry['index']}: {entry['title']}", "", "```text"]
            if entry["before"] is not None:
                lines.append(f"before: {entry['before']['command']}")
            lines.append(f"write:  {entry['write']}")
            lines.append(f"read:   {entry['read']['command']}")
            lines += [f"expect: {text}" for text in _expected_text(entry)]
            lines.append("```")
            if entry["document"] is not None:
                lines += [
                    "",
                    f"`{entry['document_path']}`:",
                    "",
                    "```json",
                    json.dumps(entry["document"], indent=2, sort_keys=True),
                    "```",
                ]
        if plan_path is not None:
            lines += ["", f"Plan: `{plan_path}`"]
    else:
        lines.append("No settings write applies to the selected GAP measures.")
    if document["by_hand"]:
        lines += ["", "## By hand", ""]
        for item in document["by_hand"]:
            where = f" Where: {cell(item['where'])}." if item.get("where") else ""
            lines.append(f"- {item['id']}: {cell(item['reason'])}.{where}")
    return "\n".join(lines) + "\n"


# --- asf and delegated: ticket and request texts -------------------------------------


def _template(name: str) -> string.Template:
    """A template of ``templates/``, without its leading licence comment."""
    text = (resources.files("repo_hardening") / "templates" / name).read_text(encoding="utf-8")
    if text.startswith("<!--"):
        text = text.split("-->", 1)[1].lstrip("\n")
    return string.Template(text)


def _item(row: Mapping[str, Any]) -> str:
    text = CHANGE.get(row["id"]) or str(row.get("title") or "")
    return f"- {row['id']}: {cell(text)}"


def _confirm(row: Mapping[str, Any]) -> str:
    what = row.get("confirm") or CONFIRM.get(row["id"]) or row.get("title") or ""
    return f"- {row['id']}: {cell(str(what))}"


def _blocks(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    gaps = [_item(r) for r in rows if r["status"] == "GAP"]
    unknown = [_confirm(r) for r in rows if r["status"] == "UNKNOWN"]
    items = "\n".join(gaps) if gaps else "- None to change; only the values below to confirm."
    confirm = ""
    if unknown:
        confirm = (
            "Please also confirm the current value of these settings, which we could not read:\n\n"
            + "\n".join(unknown)
            + "\n\n"
        )
    return items, confirm


def _grouped(
    rows: list[dict[str, Any]], key: Callable[[dict[str, Any]], tuple[str, ...]]
) -> dict[tuple[str, ...], list[dict[str, Any]]]:
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(key(row), []).append(row)
    return grouped


def _split_template(text: str) -> tuple[str, str]:
    """The first line's value (``Summary:`` or ``Subject:``) and the rest, the body."""
    first, _, rest = text.partition("\n")
    return first.partition(":")[2].strip(), rest.lstrip("\n")


def plan_asf(summary: Mapping[str, Any], repository: str, measures: set[str] | None = None) -> Plan:
    """One INFRA ticket per measure group, for the GAP and UNKNOWN measures routed to INFRA."""
    plan = Plan(profile="asf")
    rows = [
        r
        for r in _open_rows(summary, measures, ("GAP", "UNKNOWN"))
        if request_recipient(r.get("route")) == "INFRA"
    ]
    template = _template("infra-ticket.tmpl")
    for (group_key, group_title), group_rows in _grouped(rows, lambda r: group_of(r["id"])).items():
        items, confirm = _blocks(group_rows)
        summary_line, description = _split_template(
            template.substitute(repository=repository, group=group_title, items=items, confirm=confirm)
        )
        plan.texts.append(
            {
                "recipient": "INFRA",
                "group": group_key,
                "measures": [r["id"] for r in group_rows],
                "summary": summary_line,
                "description": description.rstrip() + "\n",
            }
        )
    return plan


def plan_requests(
    summary: Mapping[str, Any], repository: str, measures: set[str] | None = None, profile: str = "delegated"
) -> Plan:
    """One request per recipient and measure group, for the GAP and UNKNOWN measures routed to someone else."""
    plan = Plan(profile=profile)
    rows = []
    for row in _open_rows(summary, measures, ("GAP", "UNKNOWN")):
        recipient = request_recipient(row.get("route"))
        if recipient is not None and recipient != "INFRA":
            rows.append({**row, "_recipient": recipient})
    template = _template("admin-request.tmpl")
    for (recipient, group_key, group_title), group_rows in _grouped(
        rows, lambda r: (r["_recipient"], *group_of(r["id"]))
    ).items():
        items, confirm = _blocks(group_rows)
        subject, body = _split_template(
            template.substitute(
                repository=repository,
                group=group_title,
                recipient=recipient.removeprefix("the "),
                items=items,
                confirm=confirm,
            )
        )
        plan.texts.append(
            {
                "recipient": recipient,
                "group": group_key,
                "measures": [r["id"] for r in group_rows],
                "subject": subject,
                "body": body.rstrip() + "\n",
            }
        )
    return plan


def render_texts(plan: Plan, admin_contact: str | None) -> str:
    if plan.profile == "asf":
        lines = ["# Repository settings: INFRA tickets", ""]
        if not plan.texts:
            return "\n".join([*lines, "No measure needs an INFRA ticket."]) + "\n"
        if admin_contact:
            lines += [f"File in: {cell(admin_contact)}.", ""]
        for text in plan.texts:
            lines += [
                f"## {text['summary']}",
                "",
                f"Measures: {', '.join(text['measures'])}.",
                "",
                "Summary:",
                "",
                "```text",
                text["summary"],
                "```",
                "",
                "Description:",
                "",
                "```text",
                text["description"].rstrip(),
                "```",
                "",
            ]
        return "\n".join(lines).rstrip() + "\n"
    lines = ["# Repository settings: requests", ""]
    if not plan.texts:
        return "\n".join([*lines, "No measure needs a request."]) + "\n"
    if admin_contact:
        lines += [f"Send to: {cell(admin_contact)}.", ""]
    for text in plan.texts:
        lines += [
            f"## To {text['recipient']}: {text['subject']}",
            "",
            f"Measures: {', '.join(text['measures'])}.",
            "",
            "```text",
            f"Subject: {text['subject']}",
            "",
            text["body"].rstrip(),
            "```",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


# --- verify --------------------------------------------------------------------------


def load_plan(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"{path}: cannot read the plan: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"{path}: the plan is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or data.get("kind") != PLAN_KIND:
        raise InputError(f"{path}: not a {PLAN_KIND} written by `plan --out`")
    if not isinstance(data.get("steps"), list):
        raise InputError(f"{path}: the plan has no `steps` list")
    return data


def _path(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def _ruleset_differences(document: Mapping[str, Any], live: Any, created_id: int) -> list[str]:
    """What differs between the live ruleset and the document the plan sent.

    Exact on what protects: the id, name, target and enforcement; no bypass
    actor; the same ``ref_name`` include and exclude sets; the same set of rule
    types, each with every parameter the document sets.  Parameters the API
    adds on its own (a rule's newer defaults) are not compared.
    """
    if not isinstance(live, dict):
        return ["the ruleset read back is not a JSON object"]
    problems = []
    if live.get("id") != created_id:
        problems.append(f"id: {live.get('id')!r}, expected {created_id}")
    problems += [
        f"{key}: {live.get(key)!r}, expected {document[key]!r}"
        for key in ("name", "target", "enforcement")
        if live.get(key) != document[key]
    ]
    if live.get("bypass_actors"):
        problems.append(f"bypass_actors: {live['bypass_actors']!r}, expected none")
    for part in ("include", "exclude"):
        wanted = set(document["conditions"]["ref_name"][part])
        got = _path(live, f"conditions.ref_name.{part}")
        got_set = set(got) if isinstance(got, list) else set()
        if got_set != wanted:
            problems.append(f"ref_name {part}: {sorted(got_set)}, expected {sorted(wanted)}")
    live_rules = [r for r in live.get("rules") or [] if isinstance(r, dict)]
    live_types = sorted(str(r.get("type")) for r in live_rules)
    wanted_types = sorted(rule["type"] for rule in document["rules"])
    if live_types != wanted_types:
        problems.append(f"rule types: {live_types}, expected {wanted_types}")
    for rule in document["rules"]:
        wanted = rule.get("parameters") or {}
        same_type = [lr for lr in live_rules if lr.get("type") == rule["type"]]
        if same_type and not any(
            all((lr.get("parameters") or {}).get(k) == v for k, v in wanted.items()) for lr in same_type
        ):
            problems.append(f"rule {rule['type']}: other parameters than the document")
    return problems


def _value(entry: Mapping[str, Any], raw: bytes | None) -> Any:
    """What a saved read shows for the step's check; ``None`` text when it is not JSON."""
    expect = entry["expect"]
    if expect["kind"] == "exit-zero":
        return "on" if raw is not None else "off or unreadable"
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        return "not JSON"
    if expect["kind"] == "fields":
        return {name: _path(data, name) for name in expect["fields"]}
    return data


def _shown(entry: Mapping[str, Any], value: Any) -> Any:
    """A ruleset read shows its id and the compared keys, not the whole document."""
    if entry["expect"]["kind"] != "ruleset" or not isinstance(value, dict):
        return value
    return {
        "id": value.get("id"),
        "name": value.get("name"),
        "enforcement": value.get("enforcement"),
        "rules": [r.get("type") for r in value.get("rules") or [] if isinstance(r, dict)],
    }


def _saved(directory: Path, name: str, not_before: float) -> bytes | None:
    """A saved read, or ``None`` when it is absent, not a regular file, or older than the plan."""
    path = directory / name
    if path.is_symlink() or not path.is_file():
        return None
    if path.stat().st_mtime < not_before:
        return None
    return path.read_bytes()


def _document_changed(entry: Mapping[str, Any]) -> str | None:
    """Why the step's ruleset document no longer matches the plan, or ``None``.

    A successful ``ruleset-create`` removes the document from the workspace, so
    an absent file after the write is expected; the read-back is then compared
    with the document the plan holds.
    """
    path = entry.get("document_path")
    if not path:
        return None
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"cannot read {path}: {exc}"
    if hashlib.sha256(data).hexdigest() != entry.get("document_sha256"):
        return f"document changed after plan: {path}"
    return None


def verify_step(
    plan: Mapping[str, Any],
    index: int,
    reads: Path,
    created_id: int | None,
    *,
    not_before: float = 0.0,
    before_write: bool = False,
) -> tuple[str, dict[str, Any], int]:
    """Compare one step's saved read-back with its expected values.

    Saved reads older than *not_before* (the plan file's modification time)
    count as missing.  With *before_write*, only the step's ruleset document is
    checked against the hash in the plan.
    """
    entries = [e for e in plan["steps"] if isinstance(e, dict) and e.get("index") == index]
    if not entries:
        raise InputError(f"the plan has no step {index}")
    entry = entries[0]
    expect = entry["expect"]
    changed = _document_changed(entry)
    if before_write:
        if entry.get("document_path") and not Path(entry["document_path"]).is_file():
            changed = f"the document {entry['document_path']} is missing; plan again"
        status = "document changed" if changed else "document as planned"
        text = f"Step {index}: {changed or 'the document is the one the plan showed'}\n"
        return text, {"index": index, "status": status}, EXIT_MISMATCH if changed else EXIT_OK
    if expect["kind"] == "ruleset" and created_id is None:
        raise InputError(f"step {index} created a ruleset: pass --created-id with the id the write printed")
    before = None
    if entry["before"] is not None:
        before = _shown(entry, _value(entry, _saved(reads, entry["before"]["save"], not_before)))
    elif expect["kind"] == "ruleset":
        before = "none (new ruleset)"
    raw = _saved(reads, entry["read"]["save"], not_before)
    payload: dict[str, Any] = {
        "index": index,
        "measures": entry["measures"],
        "title": entry["title"],
        "before": before,
        "expected": _expected_text(entry),
        "actual": None,
        "status": "read missing",
        "differences": [],
    }
    if changed is not None:
        payload["status"] = "mismatch"
        payload["differences"] = [changed]
        return _render_verify(payload), payload, EXIT_MISMATCH
    if raw is None:
        payload["differences"] = [f"no saved read {entry['read']['save']} in {reads} written after the plan"]
        return _render_verify(payload), payload, EXIT_READ_MISSING
    actual = _value(entry, raw)
    payload["actual"] = _shown(entry, actual)
    if expect["kind"] == "fields":
        differences = [
            f"{name}: {actual.get(name)!r}, expected {wanted!r}" if isinstance(actual, dict) else "not JSON"
            for name, wanted in expect["fields"].items()
            if not isinstance(actual, dict) or actual.get(name) != wanted
        ]
    elif expect["kind"] == "exit-zero":
        differences = []
    else:
        differences = _ruleset_differences(entry["document"], actual, int(created_id or 0))
    payload["differences"] = differences
    payload["status"] = "mismatch" if differences else "match"
    return _render_verify(payload), payload, EXIT_MISMATCH if differences else EXIT_OK


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _render_verify(payload: Mapping[str, Any]) -> str:
    lines = [
        f"Step {payload['index']} ({', '.join(payload['measures'])}): {payload['status']}",
        f"- Change: {payload['title']}",
        f"- Before: {_as_text(payload['before'])}",
        f"- Expected: {'; '.join(payload['expected'])}",
        f"- Actual: {_as_text(payload['actual'])}",
    ]
    lines += [f"- Differs: {d}" for d in payload["differences"]]
    return "\n".join(lines) + "\n"


# --- command -------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-apply-settings",
        description="Plan the repository settings changes of the hardening apply step, and verify each one.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser(
        "plan", help="the steps (self-admin), the INFRA tickets (asf) or the requests (delegated)"
    )
    plan.add_argument("--summary", type=Path, required=True, help="the repo-hardening-report --out file")
    plan.add_argument("--repository", help="owner/name of the repository, for the ticket and request texts")
    plan.add_argument(
        "--workspace", type=Path, help="the vetted-ops workspace (self-admin): ruleset documents go there"
    )
    plan.add_argument("--measure", action="append", default=None, help="limit to this measure; repeatable")
    plan.add_argument(
        "--release-branch", action="append", default=[], help="release branch pattern (H-BR-03)"
    )
    plan.add_argument("--release-tag", action="append", default=[], help="release tag pattern (H-BR-07)")
    plan.add_argument(
        "--required-check", action="append", default=[], help="status check to require (H-BR-04)"
    )
    plan.add_argument("--admin-contact", help="the channel for tickets or requests (admin_contact)")
    plan.add_argument("--out", type=Path, help="write the plan as JSON (required under self-admin)")

    verify = sub.add_parser("verify", help="compare one step's saved read-back with its expected values")
    verify.add_argument("--plan", type=Path, required=True, help="the plan --out file")
    verify.add_argument("--step", type=int, required=True, help="the step number")
    verify.add_argument("--reads", type=Path, required=True, help="the directory vetted-op-read --save wrote")
    verify.add_argument("--created-id", type=int, help="the ruleset id the create command printed")
    verify.add_argument(
        "--before-write",
        action="store_true",
        help="check only that the step's ruleset document is the one the plan showed (run before the write)",
    )
    return parser


def _plan_command(args: argparse.Namespace) -> tuple[str, dict[str, Any], int]:
    summary = load_summary(args.summary)
    profile = summary["profile"]
    measures = set(args.measure) if args.measure else None
    if args.repository is not None and not _REPOSITORY.fullmatch(args.repository):
        raise InputError(f"--repository {args.repository!r}: expected owner/name")
    if profile == "self-admin":
        if args.workspace is None or args.out is None:
            raise InputError(
                "--workspace and --out are required under self-admin: the ruleset documents go into the "
                "workspace and `verify` reads the plan from --out"
            )
        inputs = Inputs(
            release_branches=_checked_patterns(args.release_branch, "release branch"),
            release_tags=_checked_patterns(args.release_tag, "release tag"),
            required_checks=_checked_checks(args.required_check),
        )
        plan = plan_self_admin(summary, inputs, measures)
        directory = Path(os.path.abspath(args.workspace)) / DOCUMENT_DIR
        document, files = plan_document(plan, directory, args.repository, new_plan_id())
        if files:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        for path, data in files.items():
            path.write_bytes(data)
        return render_plan(document, args.out), {"ok": True, "profile": profile, **document}, EXIT_OK
    if args.repository is None:
        raise InputError(f"--repository is required under {profile}: the texts name the repository")
    plan = (
        plan_asf(summary, args.repository, measures)
        if profile == "asf"
        else plan_requests(summary, args.repository, measures)
    )
    payload = {"ok": True, "profile": profile, "channel": args.admin_contact, "texts": plan.texts}
    return render_texts(plan, args.admin_contact), payload, EXIT_OK


def run(argv: list[str] | None = None) -> tuple[str, dict[str, Any], int]:
    """The text output, the JSON payload and the exit code of one command."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "plan":
            text, payload, code = _plan_command(args)
            if args.out is not None:
                args.out.write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
            return text, payload, code
        plan = load_plan(args.plan)
        return verify_step(
            plan,
            args.step,
            args.reads,
            args.created_id,
            not_before=args.plan.stat().st_mtime,
            before_write=args.before_write,
        )
    except InputError as exc:
        return "", {"ok": False, "error": str(exc)}, EXIT_INPUT


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-apply-settings``: text on stdout, input errors as JSON on stderr."""
    text, payload, code = run(argv)
    if not text:
        json.dump(payload, sys.stderr, indent=2, ensure_ascii=False)
        sys.stderr.write("\n")
        return code
    sys.stdout.write(text)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
