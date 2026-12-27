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
"""The `repo_health.hardening` block: schema, defaults, validation and layering.

The block lives in `repo-health-config.md`, in its fenced YAML.  The
committed copy (`.apache-magpie-overrides/repo-health-config.md`) holds
the project's decisions.  A personal-layer copy (the first personal
layer of `layers.personal_layers` that has the file) may only add
opt-outs, which are marked `personal`; it cannot remove a committed
opt-out or change any other key, and a different value for one is
ignored with a warning.  Confirmations it adds are kept, marked
`personal`, so the audit can report them as ignored: a confirmation
counts only from the committed copy.
"""

import re
import tomllib
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from repo_health_config.layers import OVERRIDES_DIR, personal_layers
from repo_health_config.yamlish import YamlError, loads, subtree, yaml_fences

CONFIG_FILE = "repo-health-config.md"
BLOCK_PATH = ("repo_health", "hardening")
KEY_PREFIX = "repo_health.hardening"

MANAGEMENT_MODELS = ("asf", "self-admin", "delegated")
#: Models whose changes go through someone else, reached on `admin_contact`.
CONTACT_MODELS = ("asf", "delegated")
#: Measure categories of the catalogue, in its order.
CATEGORIES = ("H-BR", "H-WF", "H-SC", "H-CL", "H-DP", "H-RL", "H-CC", "H-MN", "H-ASF")
IAC_TOOLS = ("terraform", "opentofu")
#: What the project is, as `repo-hardening-project-type` infers it; each suggests a target level.
PROJECT_TYPES = ("quiet", "active", "publishing", "infrastructure")
#: Priority levels, most important first: priority N is LEVELS[N - 1] (the catalogue's list).
LEVELS = ("critical", "essential", "standard", "advanced", "exemplary")
#: How an ASF project lands changes: review-then-commit or commit-then-review.
REVIEW_POLICIES = ("rtc", "ctr")
#: Who owns the repository on GitHub: a user account or an organization.
OWNER_TYPES = ("user", "organization")
DEFAULT_CHECK_INTERVAL_DAYS = 28

_MEASURE_ID = re.compile(r"^(H-[A-Z]+)-(\d{2,})$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_AWS_ACCOUNT = re.compile(r"^\d{12}$")
_GCP_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_TEAM = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
_ENVIRONMENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TAG_PATTERN = re.compile(r"^[A-Za-z0-9._*/+-]{1,100}$")
#: Registries `repo-hardening-apply-publish` has templates for.
PUBLISH_REGISTRIES = ("pypi",)
#: GitHub's limit on an environment's required reviewers.
MAX_PUBLISH_REVIEWERS = 6
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_STORAGE = {
    "aws": (re.compile(r"^s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/\S*)?$"), "s3://<bucket>[/<prefix>]"),
    "gcp": (re.compile(r"^gs://[a-z0-9][a-z0-9._-]{1,220}[a-z0-9](/\S*)?$"), "gs://<bucket>[/<prefix>]"),
    "azure": (re.compile(r"^https://[^\s/]+(/\S*)?$"), "https://<account>.blob.core.windows.net/<container>"),
}
#: A Key Vault's resource ID, the shape the vetted-ops policy's `[cloud.azure] key_vaults` accepts (it lower-cases them).
_AZ_KEY_VAULT = re.compile(
    r"^/subscriptions/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"/resourceGroups/[A-Za-z0-9_.-]{0,89}[A-Za-z0-9_-]/providers/"
    r"Microsoft\.KeyVault/vaults/[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]$",
    re.IGNORECASE,
)
#: The patterns vetted-ops applies to a managed identity's `identity` (name) and `resource_group` parameters.
_AZ_IDENTITY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,127}$")
_AZ_RESOURCE_GROUP = re.compile(r"^[A-Za-z0-9_.-]{0,89}[A-Za-z0-9_-]$")
_AZURE_IDENTITY_SHAPES: dict[str, tuple[re.Pattern[str], str]] = {
    "client_id": (_UUID, "a client ID (UUID)"),
    "name": (_AZ_IDENTITY_NAME, "a managed identity name (3 to 128 letters, digits, - or _)"),
    "resource_group": (_AZ_RESOURCE_GROUP, "a resource group name (letters, digits, . - or _, not ending in .)"),
}
_AZURE_IDENTITY_KEYS = {
    "app": ("client_id", "kind"),
    "managed-identity": ("name", "kind", "resource_group"),
}

TOP_KEYS = (
    "management_model",
    "admin_contact",
    "check_interval_days",
    "share_state",
    "opt_out",
    "opt_out_categories",
    "priority_overrides",
    "project_type",
    "target_level",
    "review_policy",
    "cloud",
    "cloud_answered",
    "publish",
    "confirm",
    "github_enterprise",
    "owner_type",
)
#: The only keys a personal-layer copy contributes; its `confirm` entries are kept only to be reported as ignored.
PERSONAL_KEYS = ("opt_out", "opt_out_categories", "confirm")


# --------------------------------------------------------------------------- the model


@dataclass(frozen=True)
class OptOut:
    """One measure opted out: why, until when (inclusive), and from which layer."""

    measure: str
    reason: str
    until: date | None = None
    personal: bool = False

    def expired(self, today: date) -> bool:
        """Whether `until` has passed: the opt-out still holds on the `until` day itself."""
        return self.until is not None and today > self.until

    def as_dict(self) -> dict[str, Any]:
        return {"reason": self.reason, "until": self.until.isoformat() if self.until else None, "personal": self.personal}


@dataclass(frozen=True)
class CategoryOptOut:
    category: str
    personal: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"category": self.category, "personal": self.personal}


@dataclass(frozen=True)
class Confirmation:
    """An owner's confirmation of a measure the audit cannot check: who, when, until when, from which layer.

    `by` is `None` when the entry names no one; the audit refuses such a
    confirmation and says so.  Whether the measure may be confirmed at all
    is the catalogue's `confirmable`, which the audit checks.
    """

    measure: str
    by: str | None
    date: date
    until: date | None = None
    personal: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "by": self.by,
            "date": self.date.isoformat(),
            "until": self.until.isoformat() if self.until else None,
            "personal": self.personal,
        }


@dataclass
class IacConfig:
    tool: str
    repository: str | None = None
    access_path: str | None = None
    workload_path: str | None = None
    environments: dict[str, str] | None = None


@dataclass
class AwsConfig:
    accounts: list[str] = field(default_factory=list)
    sso_profile: str | None = None
    identities: list[str] = field(default_factory=list)
    storage: list[str] = field(default_factory=list)
    #: CI identity -> the IAM user names it may be confused with (for the long-lived-key check).
    iam_users: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class GcpConfig:
    projects: list[str] = field(default_factory=list)
    impersonate: str | None = None
    identities: list[str] = field(default_factory=list)
    storage: list[str] = field(default_factory=list)


@dataclass
class AzureConfig:
    subscriptions: list[str] = field(default_factory=list)
    tenant: str | None = None
    #: A client ID string (an app registration), `{client_id, kind: app}` or `{name, kind: managed-identity, resource_group}`.
    identities: list[str | dict[str, str]] = field(default_factory=list)
    storage: list[str] = field(default_factory=list)
    #: Key Vault resource IDs, the vaults CI reads secrets and keys from.
    key_vaults: list[str] = field(default_factory=list)


@dataclass
class CloudConfig:
    """`None` for a provider means it is not configured: its checks become questions.

    `state` is `unanswered` (nobody has said whether CI uses a cloud), `none`
    (`cloud: none`: it does not) or `providers` (an AWS, Google Cloud or Azure
    provider is configured).  `answered` is the day the answer was recorded.
    """

    iac: IacConfig | None = None
    aws: AwsConfig | None = None
    gcp: GcpConfig | None = None
    azure: AzureConfig | None = None
    state: str = "unanswered"
    answered: date | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            name: (vars(value).copy() if value is not None else None)
            for name, value in (("iac", self.iac), ("aws", self.aws), ("gcp", self.gcp), ("azure", self.azure))
        }


@dataclass
class PublishConfig:
    """Trusted publishing from signed release tags (H-RL-08 to H-RL-13); `None` until configured."""

    registry: str = "pypi"
    reviewers: list[str] = field(default_factory=list)
    release_tags: list[str] = field(default_factory=list)
    tag_regex: str | None = None
    environment: str | None = None
    release_managers_team: str | None = None


@dataclass
class HardeningConfig:
    """The block with defaults applied; the defaults are what an absent block means."""

    management_model: str | None = None
    admin_contact: str | None = None
    check_interval_days: int = DEFAULT_CHECK_INTERVAL_DAYS
    share_state: bool = False
    opt_out: dict[str, OptOut] = field(default_factory=dict)
    opt_out_categories: list[CategoryOptOut] = field(default_factory=list)
    priority_overrides: dict[str, int] = field(default_factory=dict)
    project_type: str | None = None
    target_level: int | None = None
    review_policy: str | None = None
    cloud: CloudConfig = field(default_factory=CloudConfig)
    publish: PublishConfig | None = None
    confirm: dict[str, Confirmation] = field(default_factory=dict)
    #: Whether the organization is on GitHub Enterprise Cloud; `None` when not recorded.
    github_enterprise: bool | None = None
    #: `user` or `organization`; `None` when not recorded.
    owner_type: str | None = None

    @property
    def cloud_answered(self) -> date | None:
        """The day the `cloud` answer was recorded (`cloud_answered` in the block)."""
        return self.cloud.answered

    def expired_opt_outs(self, today: date) -> list[str]:
        """IDs of the opt-outs whose `until` is before `today`, sorted; those measures count as gaps again."""
        return sorted(measure for measure, entry in self.opt_out.items() if entry.expired(today))

    def as_dict(self) -> dict[str, Any]:
        return {
            "management_model": self.management_model,
            "admin_contact": self.admin_contact,
            "check_interval_days": self.check_interval_days,
            "share_state": self.share_state,
            "opt_out": {measure: entry.as_dict() for measure, entry in sorted(self.opt_out.items())},
            "opt_out_categories": [entry.as_dict() for entry in self.opt_out_categories],
            "priority_overrides": dict(sorted(self.priority_overrides.items())),
            "project_type": self.project_type,
            "target_level": self.target_level,
            "review_policy": self.review_policy,
            "cloud": self.cloud.as_dict(),
            "cloud_state": self.cloud.state,
            "cloud_answered": self.cloud.answered.isoformat() if self.cloud.answered else None,
            "publish": vars(self.publish).copy() if self.publish is not None else None,
            "confirm": {measure: entry.as_dict() for measure, entry in sorted(self.confirm.items())},
            "github_enterprise": self.github_enterprise,
            "owner_type": self.owner_type,
        }


# --------------------------------------------------------------------------- validation


class _Checker:
    """Collects one message per problem, each naming the key and the file."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.errors: list[str] = []

    def error(self, path: str, message: str) -> None:
        self.errors.append(f"{self.source}: {KEY_PREFIX}{'.' + path if path else ''}: {message}")

    def mapping(self, value: Any, path: str, allowed: tuple[str, ...] | None) -> dict[str, Any] | None:
        """`value` as a mapping (`{}` when unset); `allowed=None` accepts any key."""
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.error(path, f"must be a mapping, got {_kind(value)}")
            return None
        for key in value:
            if allowed is not None and key not in allowed:
                self.error(f"{path}.{key}" if path else key, f"unknown key; allowed: {', '.join(allowed)}")
        return value

    def text(self, value: Any, path: str, *, pattern: re.Pattern[str] | None = None, shape: str = "") -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            self.error(path, f"must be a non-empty string, got {_kind(value)}")
            return None
        value = value.strip()
        if pattern is not None and not pattern.match(value):
            self.error(path, f"'{value}' is not {shape}")
            return None
        return value

    def texts(self, value: Any, path: str, *, pattern: re.Pattern[str] | None = None, shape: str = "", digits: int = 0) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            self.error(path, f"must be a list, got {_kind(value)}")
            return []
        found: list[str] = []
        for index, item in enumerate(value):
            if digits and isinstance(item, int) and not isinstance(item, bool):
                item = str(item)
                if len(item) != digits:
                    self.error(f"{path}[{index}]", f"'{item}' is not {shape}; quote it so leading zeros are kept")
                    continue
            checked = self.text(item, f"{path}[{index}]", pattern=pattern, shape=shape)
            if checked is not None:
                if checked in found:
                    self.error(f"{path}[{index}]", f"'{checked}' is listed twice")
                    continue
                found.append(checked)
        return found

    def choice(self, value: Any, path: str, choices: tuple[str, ...]) -> str | None:
        if value is None:
            return None
        if value not in choices:
            self.error(path, f"must be one of {', '.join(choices)}, got {value!r}")
            return None
        return str(value)


def _kind(value: Any) -> str:
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return f"a boolean ({str(value).lower()})"
    if isinstance(value, int):
        return f"a number ({value})"
    if isinstance(value, str):
        return f"'{value}'" if value.strip() else "an empty string"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "a mapping"
    return type(value).__name__


def _relative_path(check: _Checker, value: Any, path: str) -> str | None:
    text = check.text(value, path)
    if text is None:
        return None
    parts = Path(text).parts
    if text.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", text) or ".." in parts:
        check.error(path, f"'{text}' must be a path relative to the repository root, without '..'")
        return None
    return text.rstrip("/")


def _validate_opt_out(check: _Checker, raw: Any) -> dict[str, OptOut]:
    entries = check.mapping(raw, "opt_out", None)
    if entries is None:
        return {}
    found: dict[str, OptOut] = {}
    for measure, body in entries.items():
        path = f"opt_out.{measure}"
        if not _measure_ok(check, measure, path):
            continue
        fields = check.mapping(body, path, ("reason", "until"))
        if fields is None:
            continue
        reason = fields.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            check.error(f"{path}.reason", "a reason is required: say why the project does not apply this measure")
            continue
        valid, until = _date(check, fields.get("until"), f"{path}.until")
        if not valid:
            continue
        found[measure] = OptOut(measure, reason.strip(), until)
    return found


def _validate_confirm(check: _Checker, raw: Any) -> dict[str, Confirmation]:
    """The `confirm` map: `date` is required; a missing `by` is left for the audit to refuse and report."""
    entries = check.mapping(raw, "confirm", None)
    if entries is None:
        return {}
    found: dict[str, Confirmation] = {}
    for measure, body in entries.items():
        path = f"confirm.{measure}"
        if not _measure_ok(check, measure, path):
            continue
        fields = check.mapping(body, path, ("by", "date", "until"))
        if fields is None:
            continue
        by = fields.get("by")
        if by is not None and not isinstance(by, str):
            check.error(f"{path}.by", f"must be the role or handle of whoever confirmed it, got {_kind(by)}")
            continue
        valid, confirmed = _date(check, fields.get("date"), f"{path}.date")
        if not valid:
            continue
        if confirmed is None:
            check.error(f"{path}.date", "a date is required: the day the owner confirmed the measure")
            continue
        valid, until = _date(check, fields.get("until"), f"{path}.until")
        if not valid:
            continue
        if until is not None and until < confirmed:
            check.error(f"{path}.until", f"{until.isoformat()} is before the confirmation date {confirmed.isoformat()}")
            continue
        found[measure] = Confirmation(measure, (by or "").strip() or None, confirmed, until)
    return found


def _measure_ok(check: _Checker, measure: str, path: str) -> bool:
    match = _MEASURE_ID.match(measure)
    if not match:
        check.error(path, "is not a measure ID; use the catalogue form H-<CATEGORY>-<NN>, for example H-BR-08")
        return False
    if match.group(1) not in CATEGORIES:
        check.error(path, f"unknown category {match.group(1)}; known: {', '.join(CATEGORIES)}")
        return False
    return True


def _date(check: _Checker, value: Any, path: str) -> tuple[bool, date | None]:
    """(valid, the parsed date or `None` when unset); an invalid value is recorded as an error."""
    if value is None:
        return True, None
    if isinstance(value, date):
        return True, value
    if not isinstance(value, str) or not _ISO_DATE.match(value.strip()):
        check.error(path, f"must be an ISO date (YYYY-MM-DD), got {_kind(value)}")
        return False, None
    try:
        return True, date.fromisoformat(value.strip())
    except ValueError:
        check.error(path, f"'{value}' is not a valid date")
        return False, None


def _validate_categories(check: _Checker, raw: Any) -> list[CategoryOptOut]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        check.error("opt_out_categories", f"must be a list of category prefixes such as H-BR, got {_kind(raw)}")
        return []
    found: list[CategoryOptOut] = []
    for index, item in enumerate(raw):
        path = f"opt_out_categories[{index}]"
        if item not in CATEGORIES:
            check.error(path, f"unknown category {item!r}; known: {', '.join(CATEGORIES)}")
            continue
        if any(entry.category == item for entry in found):
            check.error(path, f"{item} is listed twice")
            continue
        found.append(CategoryOptOut(item))
    return found


def _validate_priorities(check: _Checker, raw: Any) -> dict[str, int]:
    entries = check.mapping(raw, "priority_overrides", None)
    if entries is None:
        return {}
    found: dict[str, int] = {}
    for measure, value in entries.items():
        path = f"priority_overrides.{measure}"
        if not _measure_ok(check, measure, path):
            continue
        level = parse_level(value)
        if level is None:
            check.error(path, f"must be a priority level: 1 to 5 or {', '.join(LEVELS)}, got {_kind(value)}")
            continue
        found[measure] = level
    return found


def parse_level(value: Any) -> int | None:
    """A priority from 1 to 5, given as that number or as a level name; `None` when it is neither."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= len(LEVELS) else None
    if isinstance(value, str) and value.strip().lower() in LEVELS:
        return LEVELS.index(value.strip().lower()) + 1
    return None


def _validate_iac(check: _Checker, raw: Any) -> IacConfig | None:
    fields = check.mapping(raw, "cloud.iac", ("tool", "repository", "access_path", "workload_path", "environments"))
    if raw is None or fields is None:
        return None
    tool = check.choice(fields.get("tool"), "cloud.iac.tool", IAC_TOOLS)
    if "tool" not in fields or fields.get("tool") is None:
        check.error("cloud.iac.tool", f"is required when cloud.iac is set; one of {', '.join(IAC_TOOLS)}")
    repository = check.text(fields.get("repository"), "cloud.iac.repository", pattern=_REPOSITORY, shape="an owner/name repository")
    access = _relative_path(check, fields.get("access_path"), "cloud.iac.access_path")
    workload = _relative_path(check, fields.get("workload_path"), "cloud.iac.workload_path")
    if access is not None and access == workload:
        check.error("cloud.iac.workload_path", "must differ from access_path: the two layers are applied by different people")
    environments: dict[str, str] | None = None
    if fields.get("environments") is not None:
        envs = check.mapping(fields["environments"], "cloud.iac.environments", ("plan", "apply"))
        if envs is not None:
            plan = check.text(envs.get("plan"), "cloud.iac.environments.plan")
            apply = check.text(envs.get("apply"), "cloud.iac.environments.apply")
            for name, value in (("plan", plan), ("apply", apply)):
                if value is None and envs.get(name) is None:
                    check.error(f"cloud.iac.environments.{name}", "is required when environments is set")
            if plan is not None and plan == apply:
                check.error("cloud.iac.environments.apply", "must differ from plan: each identity trusts one environment")
            if plan is not None and apply is not None:
                environments = {"plan": plan, "apply": apply}
    if tool is None:
        return None
    return IacConfig(tool, repository, access, workload, environments)


def _validate_iam_users(check: _Checker, raw: Any) -> dict[str, list[str]]:
    entries = check.mapping(raw, "cloud.aws.iam_users", None)
    if not entries:
        return {}
    found: dict[str, list[str]] = {}
    for identity, users in entries.items():
        path = f"cloud.aws.iam_users.{identity}"
        if not isinstance(users, list) or not all(isinstance(user, str) and user.strip() for user in users):
            check.error(path, f"must be a list of IAM user names, got {_kind(users)}")
            continue
        found[str(identity)] = [user.strip() for user in users]
    return found


def _validate_aws(check: _Checker, raw: Any) -> AwsConfig | None:
    fields = check.mapping(raw, "cloud.aws", ("accounts", "sso_profile", "identities", "storage", "iam_users"))
    if raw is None or fields is None:
        return None
    pattern, shape = _STORAGE["aws"]
    return AwsConfig(
        accounts=check.texts(fields.get("accounts"), "cloud.aws.accounts", pattern=_AWS_ACCOUNT, shape="a 12-digit account ID", digits=12),
        sso_profile=check.text(fields.get("sso_profile"), "cloud.aws.sso_profile"),
        identities=check.texts(fields.get("identities"), "cloud.aws.identities"),
        storage=check.texts(fields.get("storage"), "cloud.aws.storage", pattern=pattern, shape=shape),
        iam_users=_validate_iam_users(check, fields.get("iam_users")),
    )


def _validate_gcp(check: _Checker, raw: Any) -> GcpConfig | None:
    fields = check.mapping(raw, "cloud.gcp", ("projects", "impersonate", "identities", "storage"))
    if raw is None or fields is None:
        return None
    pattern, shape = _STORAGE["gcp"]
    return GcpConfig(
        projects=check.texts(fields.get("projects"), "cloud.gcp.projects", pattern=_GCP_PROJECT, shape="a project ID"),
        impersonate=check.text(fields.get("impersonate"), "cloud.gcp.impersonate", pattern=_EMAIL, shape="a service account email"),
        identities=check.texts(fields.get("identities"), "cloud.gcp.identities"),
        storage=check.texts(fields.get("storage"), "cloud.gcp.storage", pattern=pattern, shape=shape),
    )


def _validate_azure_identities(check: _Checker, raw: Any) -> list[str | dict[str, str]]:
    """Azure identities: a string as for the other providers, or a mapping naming an app or a managed identity."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        check.error("cloud.azure.identities", f"must be a list, got {_kind(raw)}")
        return []
    found: list[str | dict[str, str]] = []
    for index, item in enumerate(raw):
        path = f"cloud.azure.identities[{index}]"
        if isinstance(item, dict):
            entry = _validate_azure_identity(check, item, path)
            if entry is not None and entry in found:
                check.error(path, "is listed twice")
            elif entry is not None:
                found.append(entry)
            continue
        if isinstance(item, str):
            text = check.text(item, path)
            if text is not None and text in found:
                check.error(path, f"'{text}' is listed twice")
            elif text is not None:
                found.append(text)
            continue
        check.error(path, f"must be a non-empty string or a mapping, got {_kind(item)}")
    return found


def _validate_azure_identity(check: _Checker, item: dict[str, Any], path: str) -> dict[str, str] | None:
    kinds = tuple(_AZURE_IDENTITY_KEYS)
    kind = item.get("kind")
    if kind not in kinds:
        check.error(f"{path}.kind", f"is required and must be one of {', '.join(kinds)}, got {_kind(kind)}")
        return None
    allowed = _AZURE_IDENTITY_KEYS[kind]
    before = len(check.errors)
    for key in item:
        if key not in allowed:
            check.error(f"{path}.{key}", f"unknown key for kind {kind}; allowed: {', '.join(allowed)}")
    entry: dict[str, str] = {}
    for key in allowed:
        if key == "kind":
            continue
        pattern, shape = _AZURE_IDENTITY_SHAPES[key]
        value = check.text(item.get(key), f"{path}.{key}", pattern=pattern, shape=shape)
        if value is None:
            if item.get(key) is None:
                check.error(f"{path}.{key}", f"is required for kind {kind}")
            continue
        entry[key] = value
    if len(check.errors) > before:
        return None
    return {"kind": kind, **entry}


def _validate_azure(check: _Checker, raw: Any) -> AzureConfig | None:
    fields = check.mapping(raw, "cloud.azure", ("subscriptions", "tenant", "identities", "storage", "key_vaults"))
    if raw is None or fields is None:
        return None
    pattern, shape = _STORAGE["azure"]
    return AzureConfig(
        subscriptions=check.texts(fields.get("subscriptions"), "cloud.azure.subscriptions", pattern=_UUID, shape="a subscription ID (UUID)"),
        tenant=check.text(fields.get("tenant"), "cloud.azure.tenant", pattern=_UUID, shape="a tenant ID (UUID)"),
        identities=_validate_azure_identities(check, fields.get("identities")),
        storage=check.texts(fields.get("storage"), "cloud.azure.storage", pattern=pattern, shape=shape),
        key_vaults=check.texts(fields.get("key_vaults"), "cloud.azure.key_vaults", pattern=_AZ_KEY_VAULT, shape="a Key Vault resource ID"),
    )


def _validate_cloud(check: _Checker, raw: Any, answered_raw: Any = None) -> CloudConfig:
    valid, answered = _date(check, answered_raw, "cloud_answered")
    answered = answered if valid else None
    if isinstance(raw, str) and raw.strip() == "none":
        return CloudConfig(state="none", answered=answered)
    if isinstance(raw, str):
        check.error("cloud", f"must be 'none' or a mapping of providers, got {_kind(raw)}")
        return CloudConfig(answered=answered)
    fields = check.mapping(raw, "cloud", ("iac", "aws", "gcp", "azure"))
    if not fields:
        return CloudConfig(answered=answered)
    cloud = CloudConfig(
        iac=_validate_iac(check, fields.get("iac")),
        aws=_validate_aws(check, fields.get("aws")),
        gcp=_validate_gcp(check, fields.get("gcp")),
        azure=_validate_azure(check, fields.get("azure")),
        answered=answered,
    )
    if cloud.aws or cloud.gcp or cloud.azure:
        cloud.state = "providers"
    return cloud


def _validate_publish(check: _Checker, raw: Any) -> PublishConfig | None:
    if raw is None:
        return None
    keys = ("registry", "reviewers", "release_tags", "tag_regex", "environment", "release_managers_team")
    fields = check.mapping(raw, "publish", keys)
    if fields is None:
        return None
    registry = check.choice(fields.get("registry", "pypi"), "publish.registry", PUBLISH_REGISTRIES) or "pypi"
    reviewers = check.texts(fields.get("reviewers"), "publish.reviewers", pattern=_LOGIN, shape="a GitHub login")
    if len(reviewers) > MAX_PUBLISH_REVIEWERS:
        check.error("publish.reviewers", f"lists {len(reviewers)} logins; an environment takes at most {MAX_PUBLISH_REVIEWERS}")
    elif len(reviewers) == 1:
        check.error("publish.reviewers", "lists one login; the release manager who starts a publish cannot approve it")
    tags = check.texts(fields.get("release_tags"), "publish.release_tags", pattern=_TAG_PATTERN, shape="a tag name pattern such as v*")
    tag_regex = check.text(fields.get("tag_regex"), "publish.tag_regex")
    if tag_regex is not None:
        try:
            re.compile(tag_regex)
        except re.error as exc:
            check.error("publish.tag_regex", f"is not a regular expression: {exc}")
            tag_regex = None
    return PublishConfig(
        registry=registry,
        reviewers=reviewers,
        release_tags=tags,
        tag_regex=tag_regex,
        environment=check.text(fields.get("environment"), "publish.environment", pattern=_ENVIRONMENT, shape="an environment name"),
        release_managers_team=check.text(fields.get("release_managers_team"), "publish.release_managers_team", pattern=_TEAM, shape="a team slug"),
    )


def validate(raw: Any, source: str = CONFIG_FILE) -> tuple[HardeningConfig, list[str]]:
    """Check a parsed block and apply defaults.

    Returns the config and the error messages.  A key with an invalid
    value keeps its default, so a caller that goes on despite errors
    still gets a usable config; callers that must not should stop on any
    error.
    """
    check = _Checker(source)
    fields = check.mapping(raw, "", TOP_KEYS)
    config = HardeningConfig()
    if not fields:
        return config, check.errors
    model = check.choice(fields.get("management_model"), "management_model", MANAGEMENT_MODELS)
    config.management_model = model
    config.admin_contact = check.text(fields.get("admin_contact"), "admin_contact")
    interval = fields.get("check_interval_days", DEFAULT_CHECK_INTERVAL_DAYS)
    if interval is None:
        interval = DEFAULT_CHECK_INTERVAL_DAYS
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 0:
        check.error("check_interval_days", f"must be a whole number of days, 0 to turn the suggestion off, got {_kind(interval)}")
    else:
        config.check_interval_days = interval
    share = fields.get("share_state", False)
    if share is None:
        share = False
    if not isinstance(share, bool):
        check.error("share_state", f"must be true or false, got {_kind(share)}")
    else:
        config.share_state = share
    config.opt_out = _validate_opt_out(check, fields.get("opt_out"))
    config.opt_out_categories = _validate_categories(check, fields.get("opt_out_categories"))
    config.priority_overrides = _validate_priorities(check, fields.get("priority_overrides"))
    config.project_type = check.choice(fields.get("project_type"), "project_type", PROJECT_TYPES)
    target = fields.get("target_level")
    if target is not None:
        config.target_level = parse_level(target)
        if config.target_level is None:
            check.error("target_level", f"must be a priority level: 1 to 5 or {', '.join(LEVELS)}, got {_kind(target)}")
    config.review_policy = check.choice(fields.get("review_policy"), "review_policy", REVIEW_POLICIES)
    config.cloud = _validate_cloud(check, fields.get("cloud"), fields.get("cloud_answered"))
    config.publish = _validate_publish(check, fields.get("publish"))
    config.confirm = _validate_confirm(check, fields.get("confirm"))
    enterprise = fields.get("github_enterprise")
    if enterprise is not None and not isinstance(enterprise, bool):
        check.error("github_enterprise", f"must be true or false, got {_kind(enterprise)}")
    else:
        config.github_enterprise = enterprise
    config.owner_type = check.choice(fields.get("owner_type"), "owner_type", OWNER_TYPES)
    return config, check.errors


def _bucket_name(url: str) -> str:
    """The bucket or storage-account name in a storage URL (`s3://b/p`, `gs://b`, `https://acct.blob...`)."""
    rest = url.split("://", 1)[-1]
    host = rest.split("/", 1)[0]
    return host.split(".", 1)[0] if url.startswith("http") else host


def policy_drift_warnings(cloud: CloudConfig, policy_path: Path) -> list[str]:
    """One warning per key where the project's `cloud` block and the vetted-ops policy at `policy_path` differ.

    Only configured providers are compared; a provider the policy has no
    table for is one warning.  Storage targets and Key Vaults are a subset
    check: a configured one the policy lacks is a warning (the audit's reads
    of it are refused), while the policy may list more, such as the trail's
    log bucket, which belongs in the policy only.  The policy shape is `cloud_policy`'s in
    vetted-ops: `[cloud.aws.accounts]` maps account ID -> SSO profile, and
    `buckets` / `storage_accounts` hold bare names.
    """
    configured = {"aws": cloud.aws, "gcp": cloud.gcp, "azure": cloud.azure}
    if not any(configured.values()):
        return []
    name = policy_path.name
    try:
        policy = tomllib.loads(policy_path.read_text(encoding="utf-8")).get("cloud", {})
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return [f"{name}: cannot be read to compare with {CONFIG_FILE}: {exc}"]
    if not isinstance(policy, dict):
        return [f"{name}: cloud must be a table; the audit cannot compare it with {CONFIG_FILE}"]
    warnings: list[str] = []

    def differ(provider: str, key: str, ours: set[str], theirs: set[str]) -> None:
        if ours != theirs:
            warnings.append(
                f"{CONFIG_FILE} cloud.{provider}.{key} ({', '.join(sorted(ours))}) differs from "
                f"{name} [cloud.{provider}] ({', '.join(sorted(theirs)) or 'unset'}); bring the two files in step"
            )

    def lacks(provider: str, key: str, policy_key: str, ours: set[str], theirs: set[str]) -> None:
        """Warn about the configured targets the policy does not list; a policy that lists more is fine."""
        absent = ours - theirs
        if absent:
            unset = " (unset)" if not theirs else ""
            warnings.append(
                f"{CONFIG_FILE} cloud.{provider}.{key} lists {', '.join(sorted(absent))}, which "
                f"{name} [cloud.{provider}] {policy_key} lacks{unset}; the audit cannot read it until the operator adds it"
            )

    def names_of(table: dict[str, Any], provider: str, key: str) -> set[str] | None:
        """The policy's list of strings at `key`; `None` (after one warning) when it is not one."""
        value = table.get(key, [])
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return set(value)
        warnings.append(f"{name} [cloud.{provider}] {key} must be a list of strings; the audit cannot compare it with {CONFIG_FILE}")
        return None

    def compare(table: dict[str, Any], provider: str, key: str, ours: set[str]) -> None:
        theirs = names_of(table, provider, key)
        if theirs is None:
            return
        if key in ("buckets", "storage_accounts"):
            # The policy may list more storage (a trail's log bucket the audit reads), never less.
            lacks(provider, "storage", key, ours, theirs)
        else:
            differ(provider, key, ours, theirs)

    def single(table: dict[str, Any], provider: str, key: str, ours: str) -> None:
        value = table.get(key)
        if value is not None and not isinstance(value, str):
            warnings.append(f"{name} [cloud.{provider}] {key} must be a string; the audit cannot compare it with {CONFIG_FILE}")
            return
        differ(provider, key, {ours}, {value} if value else set())

    for provider, config in configured.items():
        if config is None:
            continue
        table = policy.get(provider)
        if table is None:
            warnings.append(f"{CONFIG_FILE} configures cloud.{provider} but {name} has no [cloud.{provider}] table; the audit cannot read it")
            continue
        if not isinstance(table, dict):
            warnings.append(f"{name} cloud.{provider} must be a table; the audit cannot compare it with {CONFIG_FILE}")
            continue
        names = {_bucket_name(url) for url in config.storage}
        if isinstance(config, AwsConfig):
            raw_accounts = table.get("accounts", {})
            if isinstance(raw_accounts, dict):
                if config.accounts:
                    differ("aws", "accounts", set(config.accounts), set(raw_accounts))
                if config.sso_profile and config.sso_profile not in {str(v) for v in raw_accounts.values()}:
                    differ("aws", "sso_profile", {config.sso_profile}, {str(v) for v in raw_accounts.values()})
            else:
                warnings.append(f"{name} [cloud.aws] accounts must be a table of account ID to profile; the audit cannot compare it with {CONFIG_FILE}")
            if names:
                compare(table, "aws", "buckets", names)
        elif isinstance(config, GcpConfig):
            if config.projects:
                compare(table, "gcp", "projects", set(config.projects))
            if config.impersonate:
                single(table, "gcp", "impersonate", config.impersonate)
            if names:
                compare(table, "gcp", "buckets", names)
        else:
            if config.subscriptions:
                compare(table, "azure", "subscriptions", set(config.subscriptions))
            if config.tenant:
                single(table, "azure", "tenant", config.tenant)
            if names:
                compare(table, "azure", "storage_accounts", names)
            if config.key_vaults:
                # The policy lower-cases the resource IDs, so the comparison ignores case.
                theirs = names_of(table, "azure", "key_vaults")
                if theirs is not None:
                    # A vault only the policy lists is harmless; one only the configuration lists is refused.
                    lacks("azure", "key_vaults", "key_vaults", {vault.lower() for vault in config.key_vaults}, {v.lower() for v in theirs})
    return warnings


def contact_warnings(config: HardeningConfig, source: str) -> list[str]:
    if config.management_model in CONTACT_MODELS and not config.admin_contact:
        return [
            (
                f"{source}: {KEY_PREFIX}.admin_contact: unset while management_model is {config.management_model}; "
                "requests for settings changes need the channel of whoever manages the repository"
            )
        ]
    return []


# --------------------------------------------------------------------------- reading files


@dataclass
class Block:
    """The raw block read from one file: `present` is false when the file has none."""

    path: Path
    present: bool
    raw: Any
    errors: list[str]


def read_block(path: Path, display: str | None = None) -> Block:
    """Find and parse `repo_health.hardening` in the markdown file at `path`."""
    name = display or str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Block(path, False, None, [f"{name}: cannot be read: {exc}"])
    for fence in yaml_fences(text):
        part = subtree(fence, BLOCK_PATH)
        if part is None:
            continue
        try:
            parsed = loads(part.body, part.first_line)
        except YamlError as exc:
            return Block(path, True, None, [f"{name}: {KEY_PREFIX}: {exc}"])
        raw = parsed.get("hardening") if isinstance(parsed, dict) else None
        return Block(path, True, raw, [])
    return Block(path, False, None, [])


@dataclass
class Loaded:
    """The effective config, with where it came from and what is wrong with it."""

    config: HardeningConfig
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    committed: str | None = None
    personal: str | None = None

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self, today: date | None = None) -> dict[str, Any]:
        found: dict[str, Any] = {
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "sources": {"committed": self.committed, "personal": self.personal},
            "config": self.config.as_dict(),
        }
        if today is not None:
            found["today"] = today.isoformat()
            found["expired_opt_outs"] = self.config.expired_opt_outs(today)
        return found


def merge_personal(committed: HardeningConfig, personal_raw: Any, personal: HardeningConfig, source: str) -> tuple[HardeningConfig, list[str]]:
    """`committed` plus the opt-outs `personal` adds, and a warning for everything it cannot change.

    The committed config is never modified; the result is a new object.
    """
    warnings: list[str] = []
    merged = replace(
        committed,
        opt_out=dict(committed.opt_out),
        opt_out_categories=list(committed.opt_out_categories),
        priority_overrides=dict(committed.priority_overrides),
        confirm=dict(committed.confirm),
    )
    keys = personal_raw if isinstance(personal_raw, dict) else {}
    for key in TOP_KEYS:
        if key in PERSONAL_KEYS or key not in keys:
            continue
        if getattr(personal, key) != getattr(committed, key):
            warnings.append(f"{source}: {KEY_PREFIX}.{key}: ignored; a personal copy may only add opt-outs, so {key} comes from the committed config")
    for measure, entry in sorted(personal.opt_out.items()):
        if measure in merged.opt_out:
            if (entry.reason, entry.until) != (merged.opt_out[measure].reason, merged.opt_out[measure].until):
                warnings.append(f"{source}: {KEY_PREFIX}.opt_out.{measure}: ignored; the committed config already opts it out")
            continue
        merged.opt_out[measure] = OptOut(measure, entry.reason, entry.until, personal=True)
    committed_categories = {entry.category for entry in merged.opt_out_categories}
    for entry in personal.opt_out_categories:
        if entry.category not in committed_categories:
            merged.opt_out_categories.append(CategoryOptOut(entry.category, personal=True))
    for measure, confirmation in sorted(personal.confirm.items()):
        if measure in merged.confirm:
            if confirmation != merged.confirm[measure]:
                warnings.append(f"{source}: {KEY_PREFIX}.confirm.{measure}: ignored; the committed config already confirms it")
            continue
        # Kept, marked personal, so the audit reports it as ignored rather than dropping it unseen.
        merged.confirm[measure] = replace(confirmation, personal=True)
    return merged, warnings


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def personal_file(project_root: Path) -> Path | None:
    """The personal-layer `repo-health-config.md` the merge reads, first layer that has one."""
    for layer in personal_layers(project_root):
        candidate = layer / CONFIG_FILE
        if candidate.is_file():
            return candidate
    return None


def load_files(committed_path: Path | None, personal_path: Path | None, root: Path | None = None) -> Loaded:
    """Read, validate and layer the two copies; either may be `None` (absent)."""
    loaded = Loaded(HardeningConfig())
    committed_cfg = HardeningConfig()
    if committed_path is not None:
        name = _display(committed_path, root) if root else str(committed_path)
        loaded.committed = name
        block = read_block(committed_path, name)
        loaded.errors.extend(block.errors)
        if block.present and not block.errors:
            committed_cfg, errors = validate(block.raw, name)
            loaded.errors.extend(errors)
            loaded.warnings.extend(contact_warnings(committed_cfg, name))
    loaded.config = committed_cfg
    if personal_path is not None:
        name = _display(personal_path, root) if root else str(personal_path)
        loaded.personal = name
        block = read_block(personal_path, name)
        loaded.errors.extend(block.errors)
        if block.present and not block.errors:
            personal_cfg, errors = validate(block.raw, name)
            loaded.errors.extend(errors)
            if not errors:
                loaded.config, warnings = merge_personal(committed_cfg, block.raw, personal_cfg, name)
                loaded.warnings.extend(warnings)
    return loaded


def load(project_root: Path) -> Loaded:
    """The effective `repo_health.hardening` config of the project at `project_root`."""
    committed = project_root / OVERRIDES_DIR / CONFIG_FILE
    return load_files(committed if committed.is_file() else None, personal_file(project_root), project_root)
