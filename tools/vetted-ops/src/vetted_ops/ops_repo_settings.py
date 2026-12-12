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
Repository settings: reads and writes of the upstream repository's configuration.

Every operation addresses the policy's upstream repository; none takes a
repository parameter. The reads cover rulesets, classic branch protection,
environments and their deployment branch policies, secret and variable *names*,
the Actions permissions, the fork pull request approval policy, the merge and
security settings, immutable releases and the viewer's own permissions.

The writes only add or tighten protection. Each changes one setting, and every
value it sends is either a fixed choice declared here or a JSON document whose
shape is checked before anything runs (`check_ruleset`, `check_environment`);
a value that would loosen the repository is refused.

Secret reads never print a value: the API does not return one, and the `--jq`
projection keeps only the names. Variable reads project to names as well,
although the API does return their values.
"""

import json
import re
from collections.abc import Callable
from typing import TypeIs

from . import ops as _ops
from .ops import Op, ParamError, _register, _upstream

# --------------------------------------------------------------------------
# Parameter validators
# --------------------------------------------------------------------------

#: An environment name as it may appear in an API path: letters, digits, `.`,
#: `_` and `-`, starting with a letter or digit, at most 100 characters.
_ENVIRONMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

#: A deployment branch policy pattern (GitHub matches it like `File.fnmatch`):
#: letters, digits, `.`, `_`, `-`, `/` and `*`.
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9*][A-Za-z0-9._/*-]{0,199}$")


def environment(value: str) -> str:
    """An environment name; it is interpolated into an API path, so `..` is refused."""
    if ".." in value:
        raise ParamError(f"path traversal in environment name: {value!r}")
    return _ops._check(_ENVIRONMENT, value, "environment name")


def branch_pattern(value: str) -> str:
    """
    A deployment branch policy pattern with a literal prefix: `main`, `v*-stable`, `release/*`.

    Adding a pattern widens which branches or tags may deploy to the
    environment, so a pattern that starts with a wildcard (`*`, `**`,
    `*-release`) is refused: it would let a branch of almost any name deploy.
    A pattern must start with a letter or digit, which also rules out a
    pattern made only of wildcards.
    """
    if ".." in value or "//" in value or value.endswith("/"):
        raise ParamError(f"invalid branch pattern: {value!r}")
    if not value[:1].isascii() or not value[:1].isalnum():
        raise ParamError(
            f"branch pattern must start with a literal letter or digit, not a wildcard: {value!r}"
        )
    return _ops._check(_BRANCH_PATTERN, value, "branch pattern")


def choice(*allowed: str) -> Callable[[str], str]:
    """A validator accepting exactly one of a fixed set of values, declared in code."""

    def _validate(value: str) -> str:
        if value not in allowed:
            raise ParamError(f"value {value!r} is not one of: {', '.join(allowed)}")
        return value

    return _validate


#: The repository fields `repo-set-pr-option` may change, each mapped to the
#: values it may be set to. None of them is a review requirement: the merge
#: buttons choose which merge methods exist and auto-merge only merges once
#: every required check and review has passed, so both directions are allowed.
#: Deleting head branches after merge and offering branch updates are only
#: ever turned on.
PR_OPTIONS: dict[str, tuple[str, ...]] = {
    "allow_auto_merge": ("true", "false"),
    "allow_merge_commit": ("true", "false"),
    "allow_squash_merge": ("true", "false"),
    "allow_rebase_merge": ("true", "false"),
    "allow_update_branch": ("true",),
    "delete_branch_on_merge": ("true",),
}

#: The features `repo-enable-security-feature` may turn on (never off).
SECURITY_FEATURES = ("secret_scanning", "secret_scanning_push_protection", "dependabot_alerts")

# --------------------------------------------------------------------------
# Body checks
# --------------------------------------------------------------------------

#: The largest JSON document a write accepts; a ruleset is a few kilobytes.
MAX_DOCUMENT_BYTES = 256 * 1024

#: The keys a ruleset document may carry (the create and update request bodies).
RULESET_KEYS = frozenset({"name", "target", "enforcement", "bypass_actors", "conditions", "rules"})
RULESET_REQUIRED = ("name", "target", "enforcement", "rules")
RULESET_TARGETS = frozenset({"branch", "tag", "push"})
#: Only `active`: a ruleset created `disabled` or `evaluate` protects nothing.
RULESET_ENFORCEMENTS = frozenset({"active"})
#: Bypass actors a ruleset may name. A role, a deploy key, an app and the
#: organisation's admins; never a team or a single user.
BYPASS_ACTOR_TYPES = frozenset({"RepositoryRole", "DeployKey", "Integration", "OrganizationAdmin"})
BYPASS_ACTOR_KEYS = frozenset({"actor_id", "actor_type", "bypass_mode"})
BYPASS_MODES = frozenset({"always", "pull_request", "exempt"})

#: The keys an environment document may carry (the create-or-update request body).
ENVIRONMENT_KEYS = frozenset({"wait_timer", "prevent_self_review", "reviewers", "deployment_branch_policy"})
#: GitHub's limits: a wait timer of at most 30 days, in minutes, and six reviewers.
MAX_WAIT_TIMER = 43200
MAX_REVIEWERS = 6
REVIEWER_TYPES = frozenset({"User", "Team"})
BRANCH_POLICY_KEYS = frozenset({"protected_branches", "custom_branch_policies"})


def _document(body: bytes, what: str) -> dict[str, object]:
    """Parse a write's body as one JSON object, or refuse."""
    if len(body) > MAX_DOCUMENT_BYTES:
        raise ParamError(f"{what} is larger than {MAX_DOCUMENT_BYTES} bytes")
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParamError(f"{what} is not valid UTF-8 JSON: {exc}") from None
    if not isinstance(document, dict):
        raise ParamError(f"{what} must be a JSON object")
    return document


def _is_int(value: object) -> TypeIs[int]:
    # `bool` is a subclass of `int`; `true` is never an id or a timer.
    return isinstance(value, int) and not isinstance(value, bool)


def check_ruleset(body: bytes, _params: dict[str, str] | None = None) -> None:
    """
    Refuse a ruleset document that is not an active ruleset GitHub's create endpoint takes.

    It must be a JSON object holding `name`, `target`, `enforcement` (`active`)
    and `rules`, and no key outside `RULESET_KEYS`. Every bypass actor must be one
    of `BYPASS_ACTOR_TYPES`: a ruleset that a named team or user could bypass
    is refused here, before it reaches the API.
    """
    document = _document(body, "ruleset document")
    unknown = sorted(set(document) - RULESET_KEYS)
    if unknown:
        raise ParamError(f"ruleset document has keys the ruleset API does not take: {unknown}")
    missing = [key for key in RULESET_REQUIRED if key not in document]
    if missing:
        raise ParamError(f"ruleset document lacks required keys: {missing}")
    name = document["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 100 or "\n" in name:
        raise ParamError("ruleset name must be one non-empty line of at most 100 characters")
    if document["target"] not in RULESET_TARGETS:
        raise ParamError(f"ruleset target must be one of {sorted(RULESET_TARGETS)}")
    if document["enforcement"] not in RULESET_ENFORCEMENTS:
        raise ParamError("ruleset enforcement must be 'active'; 'disabled' and 'evaluate' enforce nothing")
    rules = document["rules"]
    if not isinstance(rules, list) or not all(
        isinstance(rule, dict) and isinstance(rule.get("type"), str) for rule in rules
    ):
        raise ParamError("ruleset rules must be a list of objects, each with a string `type`")
    if "conditions" in document and not isinstance(document["conditions"], dict):
        raise ParamError("ruleset conditions must be a JSON object")
    actors = document.get("bypass_actors", [])
    if not isinstance(actors, list):
        raise ParamError("ruleset bypass_actors must be a list")
    for index, actor in enumerate(actors):
        if not isinstance(actor, dict):
            raise ParamError(f"bypass_actors[{index}] must be a JSON object")
        extra = sorted(set(actor) - BYPASS_ACTOR_KEYS)
        if extra:
            raise ParamError(f"bypass_actors[{index}] has unexpected keys: {extra}")
        if actor.get("actor_type") not in BYPASS_ACTOR_TYPES:
            raise ParamError(
                f"bypass_actors[{index}] actor_type {actor.get('actor_type')!r} is refused; "
                f"allowed: {', '.join(sorted(BYPASS_ACTOR_TYPES))}"
            )
        if "actor_id" in actor and actor["actor_id"] is not None and not _is_int(actor["actor_id"]):
            raise ParamError(f"bypass_actors[{index}] actor_id must be an integer or null")
        if "bypass_mode" in actor and actor["bypass_mode"] not in BYPASS_MODES:
            raise ParamError(f"bypass_actors[{index}] bypass_mode must be one of {sorted(BYPASS_MODES)}")


def check_environment(body: bytes, _params: dict[str, str] | None = None) -> None:
    """
    Refuse an environment document that is malformed or would leave the environment unprotected.

    Every key of `ENVIRONMENT_KEYS` must be present, and no other. GitHub's
    reference does not say what the create-or-update call does with a key it
    omits, so a document never relies on that: it states the whole protection.

    - `wait_timer`: minutes, 0 to 43200.
    - `prevent_self_review`: `true`; a deployer may never approve their own run.
    - `reviewers`: one to six entries, each a `User` or `Team` with a numeric id;
      no document clears the reviewers.
    - `deployment_branch_policy`: both booleans, exactly one of them `true`;
      `null` (any branch may deploy) is refused.
    """
    document = _document(body, "environment document")
    unknown = sorted(set(document) - ENVIRONMENT_KEYS)
    if unknown:
        raise ParamError(f"environment document has keys the environment API does not take: {unknown}")
    missing = sorted(ENVIRONMENT_KEYS - set(document))
    if missing:
        raise ParamError(
            f"environment document lacks {missing}: every key is required, so the call never "
            "depends on what GitHub does with an omitted one"
        )
    timer = document["wait_timer"]
    if not _is_int(timer) or not 0 <= timer <= MAX_WAIT_TIMER:
        raise ParamError(f"wait_timer must be a whole number of minutes from 0 to {MAX_WAIT_TIMER}")
    if document["prevent_self_review"] is not True:
        raise ParamError("prevent_self_review must be true")
    reviewers = document["reviewers"]
    if not isinstance(reviewers, list) or not 1 <= len(reviewers) <= MAX_REVIEWERS:
        raise ParamError(f"reviewers must be a list of 1 to {MAX_REVIEWERS} entries")
    for index, reviewer in enumerate(reviewers):
        if (
            not isinstance(reviewer, dict)
            or set(reviewer) != {"type", "id"}
            or reviewer["type"] not in REVIEWER_TYPES
            or not _is_int(reviewer["id"])
            or reviewer["id"] <= 0
        ):
            raise ParamError(
                f"reviewers[{index}] must be {{'type': 'User' or 'Team', 'id': <positive integer>}}"
            )
    policy = document["deployment_branch_policy"]
    if (
        not isinstance(policy, dict)
        or set(policy) != BRANCH_POLICY_KEYS
        or not all(isinstance(policy[key], bool) for key in BRANCH_POLICY_KEYS)
    ):
        raise ParamError(
            "deployment_branch_policy must be {'protected_branches': bool, 'custom_branch_policies': bool}; "
            "null would let any branch deploy"
        )
    if policy["protected_branches"] == policy["custom_branch_policies"]:
        raise ParamError("deployment_branch_policy must set exactly one of its two booleans to true")


# --------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------


def _get(path: str, *, paginate: bool = False, jq: str | None = None) -> Callable[..., list[str]]:
    """A builder for one GET under the upstream repository."""

    def build(cfg: dict[str, str], **params: str) -> list[str]:
        argv = ["gh", "api", f"repos/{_upstream(cfg)}{path.format(**params)}"]
        if paginate:
            argv.append("--paginate")
        if jq is not None:
            argv += ["--jq", jq]
        return argv

    return build


_ENV = {"environment": environment}

#: The repository fields `repo-settings` returns: merge buttons and the branch
#: options beside them, and the security features.
REPO_SETTINGS_JQ = (
    "{default_branch: .default_branch, visibility: .visibility, "
    "allow_merge_commit: .allow_merge_commit, allow_squash_merge: .allow_squash_merge, "
    "allow_rebase_merge: .allow_rebase_merge, allow_auto_merge: .allow_auto_merge, "
    "allow_update_branch: .allow_update_branch, delete_branch_on_merge: .delete_branch_on_merge, "
    "web_commit_signoff_required: .web_commit_signoff_required, "
    "security_and_analysis: .security_and_analysis}"
)

_READS: tuple[Op, ...] = (
    Op(
        name="ruleset-list",
        params=(),
        summary="List the upstream repository's rulesets, those inherited from the organisation included.",
        build=_get("/rulesets?includes_parents=true&per_page=100", paginate=True),
    ),
    Op(
        name="ruleset-get",
        params=("ruleset_id",),
        summary="Read one upstream ruleset by id, with its conditions, rules and bypass actors.",
        validators={"ruleset_id": _ops.database_id},
        build=_get("/rulesets/{ruleset_id}"),
    ),
    Op(
        name="branch-protection-get",
        params=("branch",),
        summary="Read the classic branch protection of one upstream branch (fails when there is none).",
        validators={"branch": _ops.ref},
        build=_get("/branches/{branch}/protection"),
    ),
    Op(
        name="environment-list",
        params=(),
        summary="List the upstream repository's environments, one JSON line each.",
        build=_get("/environments?per_page=100", paginate=True, jq=".environments[]"),
    ),
    Op(
        name="environment-get",
        params=("environment",),
        summary="Read one upstream environment: protection rules, reviewers, deployment branch policy.",
        validators=_ENV,
        build=_get("/environments/{environment}"),
    ),
    Op(
        name="environment-branch-policies",
        params=("environment",),
        summary="List one environment's custom deployment branch and tag policies, one JSON line each.",
        validators=_ENV,
        build=_get(
            "/environments/{environment}/deployment-branch-policies?per_page=100",
            paginate=True,
            jq=".branch_policies[]",
        ),
    ),
    Op(
        name="secret-names",
        params=(),
        summary="List the names of the upstream repository's Actions secrets, one per line.",
        build=_get("/actions/secrets?per_page=100", paginate=True, jq=".secrets[].name"),
    ),
    Op(
        name="environment-secret-names",
        params=("environment",),
        summary="List the names of one environment's secrets, one per line.",
        validators=_ENV,
        build=_get("/environments/{environment}/secrets?per_page=100", paginate=True, jq=".secrets[].name"),
    ),
    Op(
        name="variable-names",
        params=(),
        summary="List the names of the upstream repository's Actions variables, one per line (never a value).",
        build=_get("/actions/variables?per_page=30", paginate=True, jq=".variables[].name"),
    ),
    Op(
        name="environment-variable-names",
        params=("environment",),
        summary="List the names of one environment's variables, one per line (never a value).",
        validators=_ENV,
        build=_get(
            "/environments/{environment}/variables?per_page=30", paginate=True, jq=".variables[].name"
        ),
    ),
    Op(
        name="actions-permissions",
        params=(),
        summary="Read whether Actions is enabled on the upstream repository and which actions it allows.",
        build=_get("/actions/permissions"),
    ),
    Op(
        name="actions-selected-actions",
        params=(),
        summary="Read the allowed-actions list, when the repository allows selected actions only.",
        build=_get("/actions/permissions/selected-actions"),
    ),
    Op(
        name="actions-workflow-permissions",
        params=(),
        summary="Read the default GITHUB_TOKEN permissions and whether workflows may approve pull requests.",
        build=_get("/actions/permissions/workflow"),
    ),
    Op(
        name="actions-fork-pr-approval",
        params=(),
        summary="Read which fork pull request contributors need approval before their workflows run.",
        build=_get("/actions/permissions/fork-pr-contributor-approval"),
    ),
    Op(
        name="repo-settings",
        params=(),
        summary="Read the upstream repository's merge options and security features.",
        build=_get("", jq=REPO_SETTINGS_JQ),
    ),
    Op(
        name="immutable-releases",
        params=(),
        summary="Read whether immutable releases are on for the upstream repository.",
        build=_get("/immutable-releases"),
    ),
    Op(
        name="dependabot-alerts-status",
        params=(),
        summary="Exit 0 when Dependabot alerts are on for the upstream repository; the API answers 404 when off.",
        build=_get("/vulnerability-alerts"),
    ),
    Op(
        name="repo-viewer-permissions",
        params=(),
        summary="Read the authenticated user's permissions on the upstream repository (admin, maintain, push…).",
        build=_get("", jq=".permissions"),
    ),
)

for _op in _READS:
    _register(_op)

# --------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------
#
# Every write adds or tightens protection; none can loosen it. There is no
# ruleset update or delete (a new active ruleset layers on the existing ones),
# no way to turn a security feature off, no wider token permission, and the
# environment and branch-policy checks below refuse what would widen who can
# deploy.


def _ruleset_create(cfg: dict[str, str], body: str) -> list[str]:
    return ["gh", "api", "--method", "POST", f"repos/{_upstream(cfg)}/rulesets", "--input", body]


def _environment_put(cfg: dict[str, str], environment: str, body: str) -> list[str]:
    return [
        "gh",
        "api",
        "--method",
        "PUT",
        f"repos/{_upstream(cfg)}/environments/{environment}",
        "--input",
        body,
    ]


def _branch_policy_add(cfg: dict[str, str], environment: str, pattern: str, pattern_type: str) -> list[str]:
    return [
        "gh",
        "api",
        "--method",
        "POST",
        f"repos/{_upstream(cfg)}/environments/{environment}/deployment-branch-policies",
        "-f",
        f"name={pattern}",
        "-f",
        f"type={pattern_type}",
    ]


def _pr_option(cfg: dict[str, str], setting: str, enabled: str) -> list[str]:
    allowed = PR_OPTIONS[setting]
    if enabled not in allowed:
        raise ParamError(
            f"{setting}={enabled} is refused: only {' or '.join(allowed)} is allowed for {setting}, "
            "so the operation never loosens the repository"
        )
    # `-F` sends `true` / `false` as JSON booleans; the setting is a fixed name.
    return ["gh", "api", "--method", "PATCH", f"repos/{_upstream(cfg)}", "-F", f"{setting}={enabled}"]


def _restrict_workflow_permissions(cfg: dict[str, str]) -> list[str]:
    return [
        "gh",
        "api",
        "--method",
        "PUT",
        f"repos/{_upstream(cfg)}/actions/permissions/workflow",
        "-f",
        "default_workflow_permissions=read",
        "-F",
        "can_approve_pull_request_reviews=false",
    ]


def _enable_security_feature(cfg: dict[str, str], feature: str) -> list[str]:
    repo = f"repos/{_upstream(cfg)}"
    if feature == "dependabot_alerts":
        # Its own endpoint: PUT turns the alerts on. There is no operation that turns them off.
        return ["gh", "api", "--method", "PUT", f"{repo}/vulnerability-alerts"]
    return [
        "gh",
        "api",
        "--method",
        "PATCH",
        repo,
        "-f",
        f"security_and_analysis[{feature}][status]=enabled",
    ]


_WRITES: tuple[Op, ...] = (
    Op(
        name="ruleset-create",
        params=("body",),
        writes=True,
        summary="Create an active upstream ruleset from a checked JSON document in the workspace.",
        body_files=("body",),
        check_body=check_ruleset,
        build=_ruleset_create,
    ),
    Op(
        name="environment-put",
        params=("environment", "body"),
        writes=True,
        summary="Create or update an upstream environment with reviewers, self-review blocked and a branch policy.",
        body_files=("body",),
        validators=_ENV,
        check_body=check_environment,
        build=_environment_put,
    ),
    Op(
        name="environment-branch-policy-add",
        params=("environment", "pattern", "pattern_type"),
        writes=True,
        summary="Add a branch or tag pattern with a literal prefix to an environment's deployment policies.",
        validators={**_ENV, "pattern": branch_pattern, "pattern_type": choice("branch", "tag")},
        build=_branch_policy_add,
    ),
    # Named for pull requests rather than merges: it changes which merge methods
    # the repository offers, and the catalogue keeps no operation that merges
    # (`test_the_catalogue_offers_no_merge_operation`).
    Op(
        name="repo-set-pr-option",
        params=("setting", "enabled"),
        writes=True,
        summary="Set one upstream pull request option to a value that cannot loosen the repository (see PR_OPTIONS).",
        validators={"setting": choice(*PR_OPTIONS), "enabled": choice("true", "false")},
        build=_pr_option,
    ),
    Op(
        name="actions-restrict-workflow-permissions",
        params=(),
        writes=True,
        summary="Set the default GITHUB_TOKEN to read-only and stop workflows approving pull requests.",
        build=_restrict_workflow_permissions,
    ),
    Op(
        name="repo-enable-security-feature",
        params=("feature",),
        writes=True,
        summary="Turn on secret scanning, push protection or Dependabot alerts for the upstream repository.",
        validators={"feature": choice(*SECURITY_FEATURES)},
        build=_enable_security_feature,
    ),
)

for _op in _WRITES:
    _register(_op)
