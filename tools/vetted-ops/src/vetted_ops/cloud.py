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
`vetted-op-cloud`: fixed describe, list and get calls to the AWS, Google Cloud and Azure CLIs.

``vetted-op-cloud list-ops``
``vetted-op-cloud policy``
``vetted-op-cloud --caller <name> [--scope <id>] [--dry-run] <operation> [name=value …]``
``vetted-op-cloud --caller <name> [--scope <id>] batch <plan.json> --save <name>``

The catalogue is closed: every operation is a fixed argv template for `aws`,
`gcloud` or `az`, executed without a shell. It holds read calls only, so there
is no write to refuse; an operation the catalogue does not name is refused.

- A parameter is named (``role=ci-publish``), validated against a strict
  pattern, and refused when it starts with ``-``, contains ``..``, or holds a
  shell metacharacter, whitespace or a control character.
- The account, project, subscription and tenant come from the policy's
  ``[cloud]`` table, never from the caller. With several listed, ``--scope``
  picks one of them, and nothing else. ARNs, service accounts and storage
  targets must belong to that scope, and every ``az`` call first confirms the
  active account's tenant and the subscription.
- Every call asks for JSON output. Credential material (secret values, key
  material, tokens, passwords) is removed from what is printed, and the
  operations that list credentials keep only their kind, identifier and dates.
- The child process starts in ``/``, never in the caller's folder, with a minimal
  environment whose provider configuration points at a dedicated folder under
  ``~/.config/apache-magpie/cloud/``. Proxy
  and CA-bundle settings come from the policy only, never from the caller.
- Before the call, a session check confirms that the active login comes from
  single sign-on (IAM Identity Center, a person's gcloud login used through
  service-account impersonation, an Entra ID login) and refuses stored keys,
  key files and client secrets, naming the login command instead.
- ``batch`` runs a plan of such calls, each checked as a single call would be,
  and saves their filtered outputs to one file (`cloud_batch`).
"""

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import agent_identity
from .config import Config, ConfigError, checkout_root, load
from .home import account_home
from .ops import ParamError
from .policy_source import symlink_free

PROG = "vetted-op-cloud"

#: A runner for the `batch` operation: plan path, save name, config, caller, scope id.
BatchRunner = Callable[[str, str, Config, str, "str | None"], int]

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_POLICY = 3
EXIT_COMMAND = 4

#: The operation name that runs a plan of reads (`cloud_batch`) instead of one read.
BATCH = "batch"

PROVIDERS = ("aws", "gcp", "azure")
#: The CLI each provider's operations run.
BINARIES = {"aws": "aws", "gcp": "gcloud", "azure": "az"}
#: The output flag appended to every call of a provider.
JSON_FLAGS: dict[str, tuple[str, ...]] = {
    "aws": ("--output", "json"),
    "gcp": ("--format=json",),
    "azure": ("--output", "json"),
}

#: Where each provider's configuration lives, relative to the account's home.
CLOUD_CONFIG_DIR = Path(".config/apache-magpie/cloud")

#: Words that would make a command change something; none may be a command word of a template.
WRITE_VERBS = frozenset(
    {
        "add",
        "apply",
        "assign",
        "attach",
        "create",
        "delete",
        "deploy",
        "detach",
        "disable",
        "enable",
        "import",
        "login",
        "logout",
        "patch",
        "put",
        "remove",
        "replace",
        "reset",
        "restore",
        "rotate",
        "set",
        "tag",
        "undelete",
        "untag",
        "update",
        "upload",
        "write",
    }
)


class CloudError(Exception):
    """A refusal: bad parameter, unknown operation, or a policy that does not allow the call."""


# --------------------------------------------------------------------------- #
# Parameters
# --------------------------------------------------------------------------- #

#: Characters no parameter may contain, whatever its pattern says.
_FORBIDDEN = re.compile(r"[\s;&|$`<>(){}\[\]*?!~'\"\\#%^]|[\x00-\x1f\x7f]")

_AWS_NAME = r"[A-Za-z0-9+=,.@_-]"
_GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
#: A CloudTrail trail name: 3 to 128 characters, starting and ending with a letter or digit.
_TRAIL_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{1,126}[A-Za-z0-9]"
_AZ_RESOURCE_GROUP = r"[A-Za-z0-9_.-]{0,89}[A-Za-z0-9_-]"
#: The Azure resources whose diagnostic settings may be read: a Key Vault, a storage
#: account, or a storage account's blob service. Groups: subscription, vault, storage account.
_AZ_DIAGNOSTIC_RESOURCE = re.compile(
    rf"/subscriptions/({_GUID})/resourceGroups/{_AZ_RESOURCE_GROUP}/providers/"
    r"(?:Microsoft\.KeyVault/vaults/([A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9])"
    r"|Microsoft\.Storage/storageAccounts/([a-z0-9]{3,24})(?:/blobServices/default)?)",
    re.IGNORECASE,
)
#: The Key Vault branch of `_AZ_DIAGNOSTIC_RESOURCE` alone, for the policy's ``key_vaults`` entries.
_AZ_KEY_VAULT = re.compile(
    rf"/subscriptions/{_GUID}/resourceGroups/{_AZ_RESOURCE_GROUP}/providers/"
    r"Microsoft\.KeyVault/vaults/[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]",
    re.IGNORECASE,
)

#: Parameter name -> the pattern its value must match in full.
PARAMS: dict[str, re.Pattern[str]] = {
    # AWS
    "role": re.compile(rf"{_AWS_NAME}{{1,64}}"),
    "user": re.compile(rf"{_AWS_NAME}{{1,64}}"),
    "policy": re.compile(rf"{_AWS_NAME}{{1,128}}"),
    "access_key_id": re.compile(r"(?:AKIA|ASIA)[A-Z0-9]{16}"),
    "policy_arn": re.compile(rf"arn:aws:iam::(?:\d{{12}}|aws):policy/(?:{_AWS_NAME}+/)*{_AWS_NAME}{{1,128}}"),
    "version": re.compile(r"v[0-9]{1,5}"),
    "oidc_provider_arn": re.compile(r"arn:aws:iam::\d{12}:oidc-provider/[A-Za-z0-9.-]+(?:/[A-Za-z0-9._-]+)*"),
    "bucket": re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]"),
    # A trail name, or the ARN of a trail in the scope's own account (checked in `build_argv`).
    "trail": re.compile(
        rf"{_TRAIL_NAME}|arn:aws:cloudtrail:[a-z]{{2}}(?:-[a-z]+)+-\d:\d{{12}}:trail/{_TRAIL_NAME}"
    ),
    # Google Cloud
    "pool": re.compile(r"[a-z0-9][a-z0-9-]{2,30}[a-z0-9]"),
    "provider": re.compile(r"[a-z0-9][a-z0-9-]{2,30}[a-z0-9]"),
    "service_account": re.compile(
        r"[a-z0-9][a-z0-9._-]{0,62}@[a-z0-9][a-z0-9.-]{0,252}\.gserviceaccount\.com"
    ),
    "gcs_bucket": re.compile(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]"),
    # Azure
    "resource_group": re.compile(_AZ_RESOURCE_GROUP),
    "identity": re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,127}"),
    "app_id": re.compile(_GUID),
    "assignee": re.compile(_GUID),
    "client_id": re.compile(_GUID),
    "storage_account": re.compile(r"[a-z0-9]{3,24}"),
    # A blob container: 3 to 63 lowercase letters, digits and single hyphens.
    "container": re.compile(r"[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){2,62}"),
    # A resource ID in the scope's subscription (checked in `build_argv`).
    "resource": _AZ_DIAGNOSTIC_RESOURCE,
}


def validate_param(name: str, value: str) -> str:
    """``value`` when it is a well-formed ``name``; raises `CloudError` otherwise."""
    pattern = PARAMS.get(name)
    if pattern is None:
        raise CloudError(f"unknown parameter {name!r}")
    if value.startswith("-"):
        raise CloudError(f"parameter {name!r} may not start with '-'")
    if ".." in value:
        raise CloudError(f"parameter {name!r} may not contain '..'")
    if _FORBIDDEN.search(value):
        raise CloudError(f"parameter {name!r} holds a character that is not allowed")
    if not pattern.fullmatch(value):
        raise CloudError(f"parameter {name!r} is not a valid value ({pattern.pattern})")
    return value


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CloudOp:
    """One read call: a fixed argv template and the named parameters it takes.

    In ``command``, ``{name}`` stands for a caller parameter (listed in
    ``params``) and ``{@key}`` for a value from the policy scope. Each token is
    filled in on its own, so a value can never split into two arguments.
    """

    name: str
    provider: str
    summary: str
    command: tuple[str, ...]
    params: tuple[str, ...] = ()
    #: For an operation that lists credentials: the only fields its output keeps.
    keep_only: frozenset[str] | None = None
    #: Parameters checked against the scope's own account (AWS ARNs).
    same_account: tuple[str, ...] = field(default=())


_AWS = ("aws", "--profile", "{@profile}", "--region", "{@region}")
_GCP_SCOPE = ("--project={@project}", "--impersonate-service-account={@impersonate}")
_AZ_SUB = ("--subscription", "{@subscription}")

_ACCESS_KEY_FIELDS = frozenset(
    {"AccessKeyMetadata", "UserName", "AccessKeyId", "Status", "CreateDate", "IsTruncated", "Marker"}
)
_KEY_LAST_USED_FIELDS = frozenset({"UserName", "AccessKeyLastUsed", "LastUsedDate", "ServiceName", "Region"})
_GCP_KEY_FIELDS = frozenset(
    {"name", "keyAlgorithm", "keyOrigin", "keyType", "validAfterTime", "validBeforeTime", "disabled"}
)
_AZ_CREDENTIAL_FIELDS = frozenset({"keyId", "displayName", "startDateTime", "endDateTime", "type", "usage"})

_CATALOGUE: tuple[CloudOp, ...] = (
    # ---- AWS -------------------------------------------------------------
    CloudOp(
        "aws-iam-list-oidc-providers",
        "aws",
        "IAM OIDC identity providers of the account",
        (*_AWS, "iam", "list-open-id-connect-providers"),
    ),
    CloudOp(
        "aws-iam-get-oidc-provider",
        "aws",
        "one IAM OIDC identity provider: URL, audiences, thumbprints",
        (
            *_AWS,
            "iam",
            "get-open-id-connect-provider",
            "--open-id-connect-provider-arn",
            "{oidc_provider_arn}",
        ),
        ("oidc_provider_arn",),
        same_account=("oidc_provider_arn",),
    ),
    CloudOp(
        "aws-iam-list-roles", "aws", "IAM roles with their trust documents", (*_AWS, "iam", "list-roles")
    ),
    CloudOp(
        "aws-iam-get-role",
        "aws",
        "one IAM role: trust, session limit, boundary, last use",
        (*_AWS, "iam", "get-role", "--role-name", "{role}"),
        ("role",),
    ),
    CloudOp(
        "aws-iam-list-attached-role-policies",
        "aws",
        "managed policies attached to a role",
        (*_AWS, "iam", "list-attached-role-policies", "--role-name", "{role}"),
        ("role",),
    ),
    CloudOp(
        "aws-iam-list-role-policies",
        "aws",
        "names of a role's inline policies",
        (*_AWS, "iam", "list-role-policies", "--role-name", "{role}"),
        ("role",),
    ),
    CloudOp(
        "aws-iam-get-role-policy",
        "aws",
        "one inline policy document of a role",
        (*_AWS, "iam", "get-role-policy", "--role-name", "{role}", "--policy-name", "{policy}"),
        ("role", "policy"),
    ),
    CloudOp(
        "aws-iam-get-policy",
        "aws",
        "a managed policy's metadata, including its default version",
        (*_AWS, "iam", "get-policy", "--policy-arn", "{policy_arn}"),
        ("policy_arn",),
        same_account=("policy_arn",),
    ),
    CloudOp(
        "aws-iam-get-policy-version",
        "aws",
        "one version of a managed policy's document",
        (*_AWS, "iam", "get-policy-version", "--policy-arn", "{policy_arn}", "--version-id", "{version}"),
        ("policy_arn", "version"),
        same_account=("policy_arn",),
    ),
    CloudOp(
        "aws-iam-list-access-keys",
        "aws",
        "access key IDs, status and creation dates of an IAM user",
        (*_AWS, "iam", "list-access-keys", "--user-name", "{user}"),
        ("user",),
        keep_only=_ACCESS_KEY_FIELDS,
    ),
    CloudOp(
        "aws-iam-get-access-key-last-used",
        "aws",
        "when and where an access key was last used",
        (*_AWS, "iam", "get-access-key-last-used", "--access-key-id", "{access_key_id}"),
        ("access_key_id",),
        keep_only=_KEY_LAST_USED_FIELDS,
    ),
    CloudOp(
        "aws-s3api-get-bucket-versioning",
        "aws",
        "versioning and MFA delete state of a bucket",
        (*_AWS, "s3api", "get-bucket-versioning", "--bucket", "{bucket}"),
        ("bucket",),
    ),
    CloudOp(
        "aws-s3api-get-bucket-lifecycle-configuration",
        "aws",
        "lifecycle rules of a bucket",
        (*_AWS, "s3api", "get-bucket-lifecycle-configuration", "--bucket", "{bucket}"),
        ("bucket",),
    ),
    CloudOp(
        "aws-s3api-get-object-lock-configuration",
        "aws",
        "Object Lock configuration of a bucket",
        (*_AWS, "s3api", "get-object-lock-configuration", "--bucket", "{bucket}"),
        ("bucket",),
    ),
    CloudOp(
        "aws-s3api-get-bucket-policy",
        "aws",
        "resource policy of a bucket",
        (*_AWS, "s3api", "get-bucket-policy", "--bucket", "{bucket}"),
        ("bucket",),
    ),
    CloudOp(
        "aws-cloudtrail-describe-trails",
        "aws",
        "CloudTrail trails visible in the region, organization and multi-region trails included",
        (*_AWS, "cloudtrail", "describe-trails"),
    ),
    CloudOp(
        "aws-cloudtrail-get-trail-status",
        "aws",
        "whether a trail is logging, and its last delivery and digest times and errors",
        (*_AWS, "cloudtrail", "get-trail-status", "--name", "{trail}"),
        ("trail",),
        same_account=("trail",),
    ),
    CloudOp(
        "aws-cloudtrail-get-event-selectors",
        "aws",
        "the event selectors of a trail: which management and data events it records",
        (*_AWS, "cloudtrail", "get-event-selectors", "--trail-name", "{trail}"),
        ("trail",),
        same_account=("trail",),
    ),
    # ---- Google Cloud ----------------------------------------------------
    CloudOp(
        "gcp-wif-pools-list",
        "gcp",
        "Workload Identity Federation pools of the project",
        ("gcloud", "iam", "workload-identity-pools", "list", "--location=global", *_GCP_SCOPE),
    ),
    CloudOp(
        "gcp-wif-providers-list",
        "gcp",
        "providers of one pool",
        (
            "gcloud",
            "iam",
            "workload-identity-pools",
            "providers",
            "list",
            "--workload-identity-pool={pool}",
            "--location=global",
            *_GCP_SCOPE,
        ),
        ("pool",),
    ),
    CloudOp(
        "gcp-wif-provider-describe",
        "gcp",
        "one provider: issuer, attribute mapping and condition, audiences",
        (
            "gcloud",
            "iam",
            "workload-identity-pools",
            "providers",
            "describe",
            "{provider}",
            "--workload-identity-pool={pool}",
            "--location=global",
            *_GCP_SCOPE,
        ),
        ("pool", "provider"),
    ),
    CloudOp(
        "gcp-service-accounts-list",
        "gcp",
        "service accounts of the project",
        ("gcloud", "iam", "service-accounts", "list", *_GCP_SCOPE),
    ),
    CloudOp(
        "gcp-service-account-get-iam-policy",
        "gcp",
        "who may impersonate or use a service account",
        ("gcloud", "iam", "service-accounts", "get-iam-policy", "{service_account}", *_GCP_SCOPE),
        ("service_account",),
    ),
    CloudOp(
        "gcp-service-account-keys-list",
        "gcp",
        "user-managed keys of a service account: ID, algorithm, validity",
        (
            "gcloud",
            "iam",
            "service-accounts",
            "keys",
            "list",
            "--iam-account={service_account}",
            "--managed-by=user",
            *_GCP_SCOPE,
        ),
        ("service_account",),
        keep_only=_GCP_KEY_FIELDS,
    ),
    CloudOp(
        "gcp-project-get-iam-policy",
        "gcp",
        "IAM bindings of the project",
        (
            "gcloud",
            "projects",
            "get-iam-policy",
            "{@project}",
            "--impersonate-service-account={@impersonate}",
        ),
    ),
    CloudOp(
        "gcp-storage-bucket-describe",
        "gcp",
        "a bucket's versioning, soft delete, retention and lifecycle",
        ("gcloud", "storage", "buckets", "describe", "gs://{gcs_bucket}", *_GCP_SCOPE),
        ("gcs_bucket",),
    ),
    CloudOp(
        "gcp-storage-bucket-get-iam-policy",
        "gcp",
        "a bucket's IAM bindings, conditions included",
        ("gcloud", "storage", "buckets", "get-iam-policy", "gs://{gcs_bucket}", *_GCP_SCOPE),
        ("gcs_bucket",),
    ),
    CloudOp(
        "gcp-logging-sinks-list",
        "gcp",
        "log sinks of the project: destination, filter, exclusions, writer identity",
        ("gcloud", "logging", "sinks", "list", *_GCP_SCOPE),
    ),
    CloudOp(
        "gcp-logging-buckets-list",
        "gcp",
        "log buckets of the project in every location: retention and lock state",
        ("gcloud", "logging", "buckets", "list", *_GCP_SCOPE),
    ),
    CloudOp(
        "gcp-logging-exclusions-list",
        "gcp",
        "the project's log exclusions",
        ("gcloud", "logging", "exclusions", "list", *_GCP_SCOPE),
    ),
    CloudOp(
        "gcp-projects-get-ancestors-iam-policy",
        "gcp",
        "IAM policies, audit configs included, of the project and its folders and organization",
        (
            "gcloud",
            "projects",
            "get-ancestors-iam-policy",
            "{@project}",
            "--impersonate-service-account={@impersonate}",
        ),
    ),
    CloudOp(
        "gcp-org-policy-describe-lifetime-extension",
        "gcp",
        "the effective value of the service account credential lifetime extension constraint",
        (
            "gcloud",
            "resource-manager",
            "org-policies",
            "describe",
            "constraints/iam.allowServiceAccountCredentialLifetimeExtension",
            "--effective",
            *_GCP_SCOPE,
        ),
    ),
    # ---- Azure -----------------------------------------------------------
    CloudOp(
        "az-identity-federated-credential-list",
        "azure",
        "federated credentials of a user-assigned managed identity",
        (
            "az",
            "identity",
            "federated-credential",
            "list",
            "--identity-name",
            "{identity}",
            "--resource-group",
            "{resource_group}",
            *_AZ_SUB,
        ),
        ("identity", "resource_group"),
    ),
    CloudOp(
        "az-ad-app-federated-credential-list",
        "azure",
        "federated credentials of an app registration",
        ("az", "ad", "app", "federated-credential", "list", "--id", "{app_id}"),
        ("app_id",),
    ),
    CloudOp(
        "az-ad-app-credential-list",
        "azure",
        "password credentials of an app registration: ID, name, validity",
        ("az", "ad", "app", "credential", "list", "--id", "{app_id}"),
        ("app_id",),
        keep_only=_AZ_CREDENTIAL_FIELDS,
    ),
    CloudOp(
        "az-ad-app-certificate-list",
        "azure",
        "certificate credentials of an app registration: ID, name, validity",
        ("az", "ad", "app", "credential", "list", "--id", "{app_id}", "--cert"),
        ("app_id",),
        keep_only=_AZ_CREDENTIAL_FIELDS,
    ),
    CloudOp(
        "az-role-assignment-list",
        "azure",
        "role assignments of a principal in the subscription, with those inherited from management groups "
        "and those of the groups it is a member of",
        (
            "az",
            "role",
            "assignment",
            "list",
            "--assignee",
            "{assignee}",
            "--all",
            "--include-inherited",
            # Without it, roles held through a group are left out; the CLI turns the assignee into the
            # object ID its assignedTo() filter needs, which covers service principals too.
            "--include-groups",
            *_AZ_SUB,
        ),
        ("assignee",),
    ),
    CloudOp(
        "az-storage-blob-service-properties-show",
        "azure",
        "blob versioning, soft delete and change feed of a storage account",
        (
            "az",
            "storage",
            "account",
            "blob-service-properties",
            "show",
            "--account-name",
            "{storage_account}",
            "--resource-group",
            "{resource_group}",
            *_AZ_SUB,
        ),
        ("storage_account", "resource_group"),
    ),
    CloudOp(
        "az-monitor-diagnostic-settings-list",
        "azure",
        "diagnostic settings of a Key Vault, a storage account or its blob service in the subscription",
        ("az", "monitor", "diagnostic-settings", "list", "--resource", "{resource}", *_AZ_SUB),
        ("resource",),
    ),
    CloudOp(
        "az-monitor-diagnostic-settings-subscription-list",
        "azure",
        "diagnostic settings of the subscription's activity log",
        ("az", "monitor", "diagnostic-settings", "subscription", "list", *_AZ_SUB),
    ),
    CloudOp(
        "az-ad-app-show",
        "azure",
        "an app registration's object ID, application ID and display name",
        ("az", "ad", "app", "show", "--id", "{client_id}"),
        ("client_id",),
        keep_only=frozenset({"id", "appId", "displayName"}),
    ),
    CloudOp(
        "az-identity-show",
        "azure",
        "a user-assigned managed identity: its client ID, principal ID and tenant",
        ("az", "identity", "show", "--name", "{identity}", "--resource-group", "{resource_group}", *_AZ_SUB),
        ("identity", "resource_group"),
    ),
    CloudOp(
        "az-storage-account-show",
        "azure",
        "a storage account's properties, account-level immutability (immutableStorageWithVersioning) included",
        ("az", "storage", "account", "show", "--name", "{storage_account}", *_AZ_SUB),
        ("storage_account",),
    ),
    CloudOp(
        "az-storage-container-immutability-policy-show",
        "azure",
        "the time-based immutability policy of a blob container: state, retention, append writes",
        (
            "az",
            "storage",
            "container",
            "immutability-policy",
            "show",
            "--account-name",
            "{storage_account}",
            "--container-name",
            "{container}",
            *_AZ_SUB,
        ),
        ("storage_account", "container"),
    ),
)

OPS: dict[str, CloudOp] = {op.name: op for op in _CATALOGUE}


def resolve(name: str) -> CloudOp:
    try:
        return OPS[name]
    except KeyError:
        raise CloudError(f"unknown operation {name!r}; `{PROG} list-ops` lists the catalogue") from None


def command_words(op: CloudOp) -> list[str]:
    """The template's literal words that are not flags or placeholders, split on ``-``."""
    words: list[str] = []
    for token in op.command[1:]:
        if token.startswith("-") or "{" in token:
            continue
        words.extend(token.split("-"))
    return words


# --------------------------------------------------------------------------- #
# Policy scope
# --------------------------------------------------------------------------- #

_ACCOUNT = re.compile(r"\d{12}")
_PROFILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_REGION = re.compile(r"[a-z]{2}(?:-[a-z]+)+-\d")
_PROJECT = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
_SA_EMAIL = PARAMS["service_account"]
_GUID_RE = re.compile(_GUID)
DEFAULT_AWS_REGION = "us-east-1"


#: ``same_account`` parameters that may also be a plain name, which resolves in the profile's own
#: account. Every other ``same_account`` parameter must be an ARN, and its account is always checked.
NAME_OR_ARN_PARAMS = frozenset({"trail"})
#: Parameters that name a storage target; each must be listed in the policy.
STORAGE_PARAMS = ("bucket", "gcs_bucket", "storage_account")
#: Provider -> the policy key that lists its storage targets, and the parameter pattern its entries match.
_STORAGE_KEYS = {
    "aws": ("buckets", "bucket"),
    "gcp": ("buckets", "gcs_bucket"),
    "azure": ("storage_accounts", "storage_account"),
}
#: An HTTP(S) proxy: scheme, host and port, nothing else (no credentials, path or query).
_PROXY = re.compile(r"https?://(?:[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}/?")
#: An absolute path of plain characters.
_ABS_PATH = re.compile(r"/[A-Za-z0-9._/+@-]+")


@dataclass(frozen=True)
class Scope:
    """The policy values one call runs under: its provider, the selected scope ID, and the template values."""

    provider: str
    scope_id: str
    values: Mapping[str, str]
    #: The storage targets the policy lists for this provider; empty refuses every storage operation.
    storage: frozenset[str] = frozenset()
    #: The Key Vault resource IDs (lower-cased) the policy lists; empty refuses every vault read.
    key_vaults: frozenset[str] = frozenset()
    #: ``https_proxy`` and ``ca_bundle`` from the policy, when it sets them.
    network: Mapping[str, str] = field(default_factory=dict)
    #: ``[cloud.<provider>] cli``: the CLI's absolute path, used instead of the ``PATH`` lookup.
    cli: str | None = None


def _table(raw: object, where: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table")
    return raw


def _string(raw: dict[str, object], key: str, pattern: re.Pattern[str], where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ConfigError(f"{where}.{key} must match {pattern.pattern}, got {value!r}")
    return value


def _strings(raw: dict[str, object], key: str, pattern: re.Pattern[str], where: str) -> list[str]:
    value = raw.get(key)
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{where}.{key} must be a non-empty list")
    for item in value:
        if not isinstance(item, str) or not pattern.fullmatch(item):
            raise ConfigError(f"{where}.{key} entries must match {pattern.pattern}, got {item!r}")
    return list(value)


_KNOWN_KEYS = {
    "aws": {"accounts", "region", "buckets", "cli"},
    "gcp": {"projects", "impersonate", "buckets", "cli"},
    "azure": {"subscriptions", "tenant", "storage_accounts", "key_vaults", "cli"},
}
#: Keys of ``[cloud]`` itself, beside the provider tables.
NETWORK_KEYS = ("https_proxy", "ca_bundle")


def _network(table: dict[str, object]) -> dict[str, str]:
    """``https_proxy`` and ``ca_bundle`` from ``[cloud]``, syntax checked; the file itself is checked at run time."""
    network: dict[str, str] = {}
    if "https_proxy" in table:
        proxy = _string(table, "https_proxy", _PROXY, "[cloud]")
        try:
            port = urllib.parse.urlsplit(proxy).port
        except ValueError:
            port = None
        if port is None or not 0 < port < 65536:
            raise ConfigError(f"[cloud].https_proxy needs a port between 1 and 65535, got {proxy!r}")
        network["https_proxy"] = proxy
    if "ca_bundle" in table:
        path = _string(table, "ca_bundle", _ABS_PATH, "[cloud]")
        if ".." in path.split("/"):
            raise ConfigError(f"[cloud].ca_bundle may not contain '..', got {path!r}")
        network["ca_bundle"] = path
    return network


def cloud_policy(raw: object) -> dict[str, dict[str, object]]:
    """Validate the policy's ``[cloud]`` table; returns provider -> {scope IDs -> template values, tenant…}.

    Shape (every value is checked against a strict pattern)::

        [cloud]
        https_proxy = "http://127.0.0.1:3128"   # optional
        ca_bundle = "/Users/me/.config/apache-magpie/cloud/ca.pem"   # optional

        [cloud.aws]
        region = "us-east-1"                  # optional
        buckets = ["example-docs-live"]       # optional; without it, storage reads are refused
        [cloud.aws.accounts]
        "123456789012" = "magpie-audit"       # account ID -> single sign-on profile

        [cloud.gcp]
        projects = ["example-project"]
        impersonate = "magpie-audit@example-project.iam.gserviceaccount.com"
        buckets = ["example-docs-live"]

        [cloud.azure]
        tenant = "00000000-0000-0000-0000-000000000000"
        subscriptions = ["00000000-0000-0000-0000-000000000000"]
        storage_accounts = ["exampledocs"]
        key_vaults = [
          "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/example",
        ]
    """
    if raw is None:
        return {}
    table = _table(raw, "[cloud]")
    unknown = sorted(set(table) - set(PROVIDERS) - set(NETWORK_KEYS))
    if unknown:
        raise ConfigError(
            f"[cloud] knows only {', '.join(PROVIDERS + NETWORK_KEYS)}; got {', '.join(unknown)}"
        )
    result: dict[str, dict[str, object]] = {}
    network = _network(table)
    if network:
        result["network"] = dict(network)
    for provider, body in table.items():
        if provider in NETWORK_KEYS:
            continue
        where = f"[cloud.{provider}]"
        section = _table(body, where)
        extra = sorted(set(section) - _KNOWN_KEYS[provider])
        if extra:
            raise ConfigError(
                f"{where} takes only {', '.join(sorted(_KNOWN_KEYS[provider]))}; got {', '.join(extra)}"
            )
        scopes: dict[str, dict[str, str]] = {}
        if provider == "aws":
            region = DEFAULT_AWS_REGION
            if "region" in section:
                region = _string(section, "region", _REGION, where)
            accounts = _table(section.get("accounts"), "[cloud.aws.accounts]")
            if not accounts:
                raise ConfigError("[cloud.aws.accounts] must name at least one account")
            for account, profile in accounts.items():
                if not _ACCOUNT.fullmatch(account):
                    raise ConfigError(f"[cloud.aws.accounts]: {account!r} is not a 12-digit account ID")
                if not isinstance(profile, str) or not _PROFILE.fullmatch(profile):
                    raise ConfigError(
                        f"[cloud.aws.accounts].{account} must be a profile name, got {profile!r}"
                    )
                scopes[account] = {"account": account, "profile": profile, "region": region}
            result[provider] = {"scopes": scopes}
        elif provider == "gcp":
            impersonate = _string(section, "impersonate", _SA_EMAIL, where)
            for project in _strings(section, "projects", _PROJECT, where):
                scopes[project] = {"project": project, "impersonate": impersonate}
            result[provider] = {"scopes": scopes}
        else:
            tenant = _string(section, "tenant", _GUID_RE, where)
            for subscription in _strings(section, "subscriptions", _GUID_RE, where):
                scopes[subscription] = {"subscription": subscription, "tenant": tenant}
            result[provider] = {"scopes": scopes, "tenant": tenant}
        key, param = _STORAGE_KEYS[provider]
        storage: list[str] = []
        if key in section:
            storage = _strings(section, key, PARAMS[param], where)
            for item in storage:
                try:
                    validate_param(param, item)
                except CloudError as exc:
                    raise ConfigError(f"{where}.{key}: {exc}") from None
        result[provider]["storage"] = sorted(set(storage))
        if provider == "azure" and "key_vaults" in section:
            vaults = _strings(section, "key_vaults", _AZ_KEY_VAULT, where)
            result[provider]["key_vaults"] = sorted({vault.lower() for vault in vaults})
        if "cli" in section:
            cli = _string(section, "cli", _ABS_PATH, where)
            if ".." in cli.split("/"):
                raise ConfigError(f"{where}.cli may not contain '..', got {cli!r}")
            result[provider]["cli"] = cli
    return result


def select_scope(policy: dict[str, dict[str, object]], provider: str, requested: str | None) -> Scope:
    """The scope a call runs under: the only one the policy lists, or the listed one ``--scope`` names."""
    section = policy.get(provider)
    if section is None:
        raise CloudError(f"the policy's [cloud] table does not configure {provider!r}")
    scopes = section["scopes"]
    assert isinstance(scopes, dict)
    if requested is None:
        if len(scopes) != 1:
            raise CloudError(
                f"the policy lists several {provider} scopes; pick one with --scope ({', '.join(sorted(scopes))})"
            )
        (scope_id,) = scopes
    elif requested in scopes:
        scope_id = requested
    else:
        raise CloudError(f"--scope {requested!r} is not listed under [cloud.{provider}]")
    storage = section.get("storage", [])
    network = policy.get("network", {})
    cli = section.get("cli")
    key_vaults = section.get("key_vaults", [])
    assert isinstance(storage, list)
    assert isinstance(key_vaults, list)
    return Scope(
        provider,
        scope_id,
        dict(scopes[scope_id]),
        storage=frozenset(storage),
        key_vaults=frozenset(key_vaults),
        network={k: str(v) for k, v in network.items()},
        cli=str(cli) if cli is not None else None,
    )


# --------------------------------------------------------------------------- #
# Building the argv
# --------------------------------------------------------------------------- #

_PLACEHOLDER = re.compile(r"\{(@?)([a-z_]+)\}")


def parse_params(op: CloudOp, raw: list[str]) -> dict[str, str]:
    """``name=value`` arguments, each named by ``op`` exactly once, each value validated."""
    params: dict[str, str] = {}
    for item in raw:
        name, sep, value = item.partition("=")
        if not sep:
            raise CloudError(f"parameters are named: pass name=value, got {item!r}")
        if name not in op.params:
            raise CloudError(f"{op.name!r} takes {', '.join(op.params) or 'no parameters'}; got {name!r}")
        if name in params:
            raise CloudError(f"parameter {name!r} given more than once")
        params[name] = validate_param(name, value)
    missing = [name for name in op.params if name not in params]
    if missing:
        raise CloudError(f"{op.name!r} needs {', '.join(missing)}")
    return params


def build_argv(op: CloudOp, params: Mapping[str, str], scope: Scope) -> list[str]:
    """The argv for ``op``: each template token filled in on its own, then the provider's JSON flag."""
    if scope.provider != op.provider:
        raise CloudError(f"{op.name!r} is a {op.provider} operation, not {scope.provider}")
    for name in op.same_account:
        if not params[name].startswith("arn:"):
            if name in NAME_OR_ARN_PARAMS:
                # A plain name (a trail) resolves in the profile's own account.
                continue
            raise CloudError(f"parameter {name!r} must be an ARN in the policy's account {scope.scope_id}")
        account = params[name].split(":")[4]
        if account not in ("aws", scope.values["account"]):
            raise CloudError(f"parameter {name!r} names account {account}, not the policy's {scope.scope_id}")
    if "service_account" in params:
        domain = f"{scope.values['project']}.iam.gserviceaccount.com"
        if params["service_account"].rpartition("@")[2] != domain:
            raise CloudError(
                f"parameter 'service_account' must be an account of project {scope.scope_id} (@{domain})"
            )
    checked = dict(params)
    if "resource" in params:
        match = _AZ_DIAGNOSTIC_RESOURCE.fullmatch(params["resource"])
        if match is None:
            raise CloudError("parameter 'resource' is not a Key Vault or storage account resource ID")
        subscription, vault, storage_account = match.groups()
        if subscription.lower() != scope.values["subscription"].lower():
            raise CloudError(
                f"parameter 'resource' names subscription {subscription}, not the selected {scope.scope_id}"
            )
        if vault is not None and params["resource"].lower() not in scope.key_vaults:
            if not scope.key_vaults:
                raise CloudError(
                    "the policy lists no Key Vaults ([cloud.azure] key_vaults), so Key Vault reads are refused"
                )
            raise CloudError(
                f"parameter 'resource': {params['resource']!r} is not listed in [cloud.azure] key_vaults"
            )
        if storage_account is not None:
            # A storage account must be a listed storage target, like the `storage_account` parameter.
            checked["storage_account"] = storage_account.lower()
    for name in STORAGE_PARAMS:
        if name not in checked:
            continue
        if not scope.storage:
            raise CloudError(
                f"the policy lists no {scope.provider} storage targets "
                f"([cloud.{scope.provider}] {_STORAGE_KEYS[scope.provider][0]}), so storage reads are refused"
            )
        if checked[name] not in scope.storage:
            raise CloudError(
                f"parameter {name!r}: {checked[name]!r} is not listed in "
                f"[cloud.{scope.provider}] {_STORAGE_KEYS[scope.provider][0]}"
            )

    def fill(match: re.Match[str]) -> str:
        source = scope.values if match.group(1) else params
        return source[match.group(2)]

    argv = [_PLACEHOLDER.sub(fill, token) for token in op.command]
    return [*argv, *JSON_FLAGS[op.provider]]


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

#: Proxy, CA-bundle and TLS-verification variables of the three CLIs and the
#: libraries under them. None is ever taken from the caller's environment: the
#: child gets only those the dispatcher sets from the approved policy.
NETWORK_VARIABLES = frozenset(
    {
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "https_proxy",
        "http_proxy",
        "all_proxy",
        "no_proxy",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "AWS_CA_BUNDLE",
        "CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE",
        "CLOUDSDK_AUTH_DISABLE_SSL_VALIDATION",
        "CLOUDSDK_PROXY_TYPE",
        "CLOUDSDK_PROXY_ADDRESS",
        "CLOUDSDK_PROXY_PORT",
        "CLOUDSDK_PROXY_USERNAME",
        "CLOUDSDK_PROXY_PASSWORD",
        "CLOUDSDK_PROXY_RDNS",
        "AZURE_CLI_DISABLE_CONNECTION_VERIFICATION",
        "ADAL_PYTHON_SSL_NO_VERIFY",
        "PYTHONHTTPSVERIFY",
    }
)

#: Where a policy's CA bundle may live: system locations and the dedicated cloud folder.
CA_BUNDLE_ROOTS: tuple[Path, ...] = (
    Path("/private/etc"),
    Path("/usr"),
    Path("/opt"),
    Path("/Library"),
    Path("/System"),
    Path("/etc"),
)


def _proxy_variables(proxy: str) -> dict[str, str]:
    """The variables that send each CLI's traffic through ``proxy``, gcloud's own settings included."""
    split = urllib.parse.urlsplit(proxy)
    host = (split.hostname or "").strip("[]")
    return {
        "HTTPS_PROXY": proxy,
        "https_proxy": proxy,
        "HTTP_PROXY": proxy,
        "http_proxy": proxy,
        "CLOUDSDK_PROXY_TYPE": "http",
        "CLOUDSDK_PROXY_ADDRESS": host,
        "CLOUDSDK_PROXY_PORT": str(split.port),
    }


def _ca_variables(path: str) -> dict[str, str]:
    """The variables that make each CLI trust ``path``."""
    return {
        "AWS_CA_BUNDLE": path,
        "REQUESTS_CA_BUNDLE": path,
        "SSL_CERT_FILE": path,
        "CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE": path,
    }


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def agent_writable_roots(config: Config | None = None) -> list[Path]:
    """Locations an agent may write to, as far as the dispatcher can tell: never a CA bundle's home."""
    home = account_home()
    roots = [
        Path("/tmp"),
        Path("/private/tmp"),
        Path("/var/tmp"),
        Path("/private/var/tmp"),
        Path("/var/folders"),
        Path("/private/var/folders"),
        Path(tempfile.gettempdir()),
        home / ".cache",
        home / ".claude",
    ]
    if config is not None:
        roots.append(config.workspace)
        if config.base is not None:
            roots += [config.base, checkout_root(config.base)]
    return [Path(os.path.realpath(r)) for r in roots]


def check_ca_bundle(
    path: str, *, allowed: Iterable[Path] | None = None, forbidden: Iterable[Path] = ()
) -> Path:
    """``path`` when it is a CA bundle the dispatcher may hand to a CLI; raises `CloudError` otherwise.

    It must be absolute with no symlink on it, a regular file owned by you or
    root that neither it nor any directory above it lets others write, under a
    system location or ``~/.config/apache-magpie/cloud/``, and outside every
    location in ``forbidden`` (the workspace, the checkout, temporary and cache
    directories).
    """
    target = Path(path)
    if not target.is_absolute() or not symlink_free(target):
        raise CloudError(
            f"ca_bundle {path!r} must be absolute with no symlink on it (name its real location)"
        )
    roots = list(allowed) if allowed is not None else [*CA_BUNDLE_ROOTS, account_home() / CLOUD_CONFIG_DIR]
    real_roots = [Path(os.path.realpath(r)) for r in roots]
    allowed_root = next((r for r in real_roots if _under(target, r)), None)
    if allowed_root is None:
        raise CloudError(f"ca_bundle {path!r} is outside the locations a CA bundle may live in")
    try:
        st = os.lstat(target)
    except OSError:
        raise CloudError(f"ca_bundle {path!r} cannot be read") from None
    if not stat.S_ISREG(st.st_mode):
        raise CloudError(f"ca_bundle {path!r} is not a regular file")
    # The file and each directory from it up to the allowed root it sits in.
    reason = _unsafe(target, forbidden, allowed_root)
    if reason is not None:
        raise CloudError(f"ca_bundle {path!r}: {reason}")
    return target


def provider_dir(provider: str, home: Path | None = None) -> Path:
    """The dedicated configuration folder of ``provider``."""
    folder = {"aws": "aws", "gcp": "gcloud", "azure": "azure"}[provider]
    return (home or account_home()) / CLOUD_CONFIG_DIR / folder


# --------------------------------------------------------------------------- #
# Where the CLI comes from
# --------------------------------------------------------------------------- #


def _unsafe(real: Path, forbidden: Iterable[Path], top: Path) -> str | None:
    """Why the real path ``real`` cannot be trusted, or None.

    It and every directory above it up to ``top`` (``/`` outside tests) must be
    owned by root or this account and writable by neither group nor others,
    and it may not lie under a location in ``forbidden``.
    """
    for bad in forbidden:
        if _under(real, bad):
            return f"{str(real)!r} is inside {str(bad)!r}, which an agent may write to"
    for item in (real, *(p for p in real.parents if _under(p, top))):
        try:
            info = os.lstat(item)
        except OSError:
            return f"{str(item)!r} cannot be read"
        if info.st_uid not in (0, os.getuid()):
            return f"{str(item)!r} is owned by another account"
        if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return f"{str(item)!r} is writable by others"
    return None


def safe_dir(entry: str, forbidden: Iterable[Path] = (), *, top: Path = Path("/")) -> Path | None:
    """The real path of the ``PATH`` entry ``entry`` when it is safe to run programs from, else None."""
    if not os.path.isabs(entry):
        return None
    real = Path(os.path.realpath(entry))
    if not real.is_dir() or _unsafe(real, forbidden, top) is not None:
        return None
    return real


def safe_path(raw: str, forbidden: Iterable[Path] = (), *, top: Path = Path("/")) -> str:
    """``raw`` (a ``PATH`` value) with only the safe directories kept, by real path, each once."""
    forbidden = list(forbidden)
    kept: list[str] = []
    for entry in raw.split(os.pathsep):
        real = safe_dir(entry, forbidden, top=top)
        if real is not None and str(real) not in kept:
            kept.append(str(real))
    return os.pathsep.join(kept)


def check_executable(path: str, forbidden: Iterable[Path] = (), *, top: Path = Path("/")) -> str:
    """The real path of the executable ``path`` when it is safe to run; raises `CloudError` otherwise."""
    if not os.path.isabs(path):
        raise CloudError(f"{path!r} is not an absolute path")
    real = Path(os.path.realpath(path))
    try:
        info = os.stat(real)
    except OSError:
        raise CloudError(f"{path!r} does not exist") from None
    if not stat.S_ISREG(info.st_mode) or not os.access(real, os.X_OK):
        raise CloudError(f"{path!r} is not an executable file")
    reason = _unsafe(real, forbidden, top)
    if reason is not None:
        raise CloudError(f"{path!r} is not safe to run: {reason}")
    return str(real)


def resolve_cli(
    name: str, path: str, cli: str | None = None, forbidden: Iterable[Path] = (), *, top: Path = Path("/")
) -> str:
    """The absolute path of the CLI ``name``: the policy's ``cli`` when set, else the first safe one on ``path``.

    ``path`` is already reduced to safe directories (`safe_path`); the file
    found is checked again, since it may itself be a link elsewhere.
    """
    forbidden = list(forbidden)
    if cli is not None:
        return check_executable(cli, forbidden, top=top)
    for entry in path.split(os.pathsep):
        if not entry:
            continue
        found = shutil.which(name, path=entry)
        if found is None:
            continue
        try:
            return check_executable(found, forbidden, top=top)
        except CloudError:
            continue
    raise CloudError(
        f"no safe {name!r} found: PATH keeps only directories owned by root or you that no one else may write, "
        "outside the workspace, the checkout, temporary and cache directories; "
        "set [cloud.<provider>] cli to its absolute path in the policy"
    )


def cloud_env(
    provider: str,
    source: Mapping[str, str] | None = None,
    home: Path | None = None,
    network: Mapping[str, str] | None = None,
    forbidden: Iterable[Path] = (),
) -> dict[str, str]:
    """A minimal environment for ``provider``'s CLI, its configuration in the dedicated folder.

    Nothing else is inherited: no provider credential variable (``AWS_ACCESS_KEY_ID``,
    ``GOOGLE_APPLICATION_CREDENTIALS``, ``AZURE_CLIENT_SECRET`` …), no profile
    selection, no other configuration path, and no proxy, CA-bundle or
    TLS-verification variable (`NETWORK_VARIABLES`). Those come only from
    ``network``, the policy's ``https_proxy`` and ``ca_bundle``. ``PATH`` keeps
    only the safe directories (`safe_path`), so neither the CLI nor anything it
    runs through ``PATH`` (gcloud's and az's Python) comes from a location an
    agent may write.
    """
    source = os.environ if source is None else source
    home = home or account_home()
    path = safe_path(source.get("PATH", os.defpath), forbidden)
    env = {"HOME": str(home), "PATH": path, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    from_policy: dict[str, str] = {}
    if network and "https_proxy" in network:
        from_policy.update(_proxy_variables(network["https_proxy"]))
    if network and "ca_bundle" in network:
        from_policy.update(_ca_variables(network["ca_bundle"]))
    for name in NETWORK_VARIABLES:
        env.pop(name, None)
    env.update(from_policy)
    folder = provider_dir(provider, home)
    if provider == "aws":
        env.update(
            {
                "AWS_CONFIG_FILE": str(folder / "config"),
                "AWS_SHARED_CREDENTIALS_FILE": str(folder / "credentials"),
                "AWS_PAGER": "",
                "AWS_CLI_AUTO_PROMPT": "off",
                "AWS_EC2_METADATA_DISABLED": "true",
            }
        )
    elif provider == "gcp":
        env.update({"CLOUDSDK_CONFIG": str(folder), "CLOUDSDK_CORE_DISABLE_PROMPTS": "1"})
    else:
        env.update(
            {
                "AZURE_CONFIG_DIR": str(folder),
                "AZURE_CORE_NO_COLOR": "true",
                "AZURE_CORE_COLLECT_TELEMETRY": "false",
                # Older pip-installed `az` is `python -m azure.cli` without `-P`: keep the folder
                # it starts in off the module path (Python 3.11 and later). Not for gcloud, whose
                # `lib/gcloud.py` imports its own modules from the script's folder, which this
                # also takes off.
                "PYTHONSAFEPATH": "1",
            }
        )
    return env


# --------------------------------------------------------------------------- #
# The session check: single sign-on or impersonation, never a stored key
# --------------------------------------------------------------------------- #

#: Fixed reads the session checks run, after the CLI and before the operation.
#: Each prints the kind of the active login, never a credential value.
AWS_CONFIGURE_LIST = ("configure", "list")
AWS_CALLER_IDENTITY = ("sts", "get-caller-identity", "--output", "json")
GCLOUD_AUTH_LIST = ("auth", "list", "--format=json")
GCLOUD_CONFIG_LIST = ("config", "list", "--format=json")

#: The ``Type`` `aws configure list` shows for an IAM Identity Center profile.
AWS_SSO_TYPE = "sso"
#: ``Type`` values of `aws configure list` whose credentials are a stored access key.
AWS_KEY_TYPES = frozenset({"shared-credentials-file", "config-file", "env", "explicit"})
#: The role an IAM Identity Center permission set gives a session.
_AWS_SSO_ARN = re.compile(
    r"arn:aws[a-z-]*:sts::(\d{12}):assumed-role/AWSReservedSSO_[A-Za-z0-9+=,.@_-]+/[^/\s]+"
)
#: gcloud properties that make it use a key file or a stored token instead of the login.
GCLOUD_KEY_PROPERTIES = ("credential_file_override", "access_token_file")
#: Files in the Azure configuration folder that hold a service principal's secret or certificate.
AZURE_SERVICE_PRINCIPAL_FILES = ("service_principal_entries.json", "service_principal_entries.bin")


def login_command(scope: Scope, env: Mapping[str, str]) -> str:
    """The command that logs in to ``scope`` through single sign-on, for the maintainer's own terminal."""
    if scope.provider == "aws":
        return (
            f"AWS_CONFIG_FILE={env.get('AWS_CONFIG_FILE')} aws sso login --profile {scope.values['profile']}"
        )
    if scope.provider == "gcp":
        return f"CLOUDSDK_CONFIG={env.get('CLOUDSDK_CONFIG')} gcloud auth login"
    return f"AZURE_CONFIG_DIR={env.get('AZURE_CONFIG_DIR')} az login --tenant {scope.values['tenant']}"


#: The folder every CLI starts in. A launcher of the form ``python -m azure.cli`` looks for
#: that module in the folder it starts in first, so that is never the caller's.
START_FOLDER = "/"


def _read(binary: str, args: Iterable[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[bytes]:
    """Run the CLI at ``binary``, without a shell, from `START_FOLDER`."""
    return subprocess.run(
        [binary, *args],
        shell=False,
        cwd=START_FOLDER,
        env=dict(env),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )


def _json(done: subprocess.CompletedProcess[bytes], what: str) -> object:
    try:
        return json.loads(done.stdout.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        raise CloudError(f"{what} did not print JSON") from None


def _no_stored_secret(path: Path, what: str, remedy: str) -> None:
    """Refuse when ``path`` exists and is not an empty file. Only its metadata is read, never its content."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError:
        raise CloudError(f"{path} cannot be checked") from None
    if not stat.S_ISREG(info.st_mode) or info.st_size > 0:
        raise CloudError(f"{path} holds {what}; single sign-on stores none: {remedy}")


#: The ``access_key`` row of `aws configure list`: name, masked value (or ``<not set>``), type.
_AWS_ACCESS_KEY_ROW = re.compile(r"access_key\s+(?:<not set>|\S+)\s+(\S+)")


def _aws_credential_type(table: str) -> str:
    """The ``Type`` column of the ``access_key`` row of `aws configure list`; the value column is ignored."""
    for line in table.splitlines():
        match = _AWS_ACCESS_KEY_ROW.match(line.strip())
        if match is not None:
            return match.group(1)
    return "None"


def check_aws_session(scope: Scope, env: Mapping[str, str], binary: str) -> None:
    """Refuse unless the policy's AWS profile is an IAM Identity Center profile with an active session.

    The dedicated ``credentials`` file must be absent or empty (single sign-on
    writes none), `aws configure list` must show the profile's credentials as
    coming from single sign-on, and `aws sts get-caller-identity` must name the
    policy's account through an IAM Identity Center role.
    """
    profile = scope.values["profile"]
    login = login_command(scope, env)
    _no_stored_secret(
        Path(env["AWS_SHARED_CREDENTIALS_FILE"]),
        "stored access keys",
        "remove it and log in through IAM Identity Center",
    )
    done = _read(binary, ("--profile", profile, *AWS_CONFIGURE_LIST), env)
    if done.returncode != 0:
        raise CloudError(
            f"profile {profile!r} is not configured in the dedicated folder; "
            f"set it up with `aws configure sso`, then log in in your own terminal: {login}"
        )
    kind = _aws_credential_type(done.stdout.decode("utf-8", errors="replace"))
    if kind in AWS_KEY_TYPES:
        raise CloudError(
            f"profile {profile!r} uses a stored access key ({kind}); only IAM Identity Center profiles "
            f"are accepted: set it up with `aws configure sso`, then log in in your own terminal: {login}"
        )
    if kind != AWS_SSO_TYPE:
        raise CloudError(
            f"profile {profile!r} gets its credentials from {kind!r}, not IAM Identity Center; "
            f"set it up with `aws configure sso`, then log in in your own terminal: {login}"
        )
    done = _read(
        binary, ("--profile", profile, "--region", scope.values["region"], *AWS_CALLER_IDENTITY), env
    )
    if done.returncode != 0:
        raise CloudError(f"the single sign-on session of profile {profile!r} is not active; log in: {login}")
    identity = _json(done, "aws sts get-caller-identity")
    if not isinstance(identity, dict):
        raise CloudError("aws sts get-caller-identity did not print an identity")
    match = _AWS_SSO_ARN.fullmatch(str(identity.get("Arn", "")))
    if match is None:
        raise CloudError(
            f"profile {profile!r} is not signed in through an IAM Identity Center role; log in: {login}"
        )
    if match.group(1) != scope.values["account"] or identity.get("Account") != scope.values["account"]:
        raise CloudError(
            f"profile {profile!r} is signed in to account {match.group(1)}, not the policy's {scope.scope_id}"
        )


def check_gcp_session(scope: Scope, env: Mapping[str, str], binary: str) -> None:
    """Refuse unless gcloud's active login is a person's single sign-on login, with no key in use.

    `gcloud auth list` must show an active account and no service account
    (one appears there only after logging in with its key file), and `gcloud
    config list` must set no key file or token file. Every call of the
    catalogue then impersonates the policy's service account.
    """
    login = login_command(scope, env)
    done = _read(binary, GCLOUD_AUTH_LIST, env)
    if done.returncode != 0:
        raise CloudError(f"gcloud auth list exited {done.returncode}; log in in your own terminal: {login}")
    accounts = _json(done, "gcloud auth list")
    if not isinstance(accounts, list):
        raise CloudError("gcloud auth list did not print a list of accounts")
    for entry in accounts:
        account = str(entry.get("account", "")) if isinstance(entry, dict) else ""
        if account.endswith(".gserviceaccount.com"):
            raise CloudError(
                f"service account {account} is logged in with a key in the dedicated folder; only a "
                f"person's single sign-on login is accepted: run `gcloud auth revoke {account}` "
                f"with the same CLOUDSDK_CONFIG, then log in: {login}"
            )
    if not any(isinstance(e, dict) and e.get("status") == "ACTIVE" for e in accounts):
        raise CloudError(f"no gcloud account is logged in; log in in your own terminal: {login}")
    done = _read(binary, GCLOUD_CONFIG_LIST, env)
    if done.returncode != 0:
        raise CloudError(f"gcloud config list exited {done.returncode}")
    properties = _json(done, "gcloud config list")
    auth = properties.get("auth", {}) if isinstance(properties, dict) else {}
    for name in GCLOUD_KEY_PROPERTIES:
        if isinstance(auth, dict) and auth.get(name):
            raise CloudError(
                f"gcloud property auth/{name} is set, so calls would use a stored key or token; "
                f"run `gcloud config unset auth/{name}` with the same CLOUDSDK_CONFIG"
            )


def check_azure_session(scope: Scope, env: Mapping[str, str], binary: str) -> None:
    """Refuse unless the Azure CLI's active account is a person logged in through Entra ID.

    No service principal entry (a client secret or certificate) may sit in the
    dedicated folder, and `az account show` must name an account of type
    ``user``, not a service principal or a managed identity.
    """
    login = login_command(scope, env)
    folder = Path(env["AZURE_CONFIG_DIR"])
    for name in AZURE_SERVICE_PRINCIPAL_FILES:
        _no_stored_secret(
            folder / name,
            "a service principal's secret or certificate",
            f"run `az logout` with the same AZURE_CONFIG_DIR, then log in: {login}",
        )
    account = _az_account(binary, env, ())
    user = account.get("user")
    kind = user.get("type") if isinstance(user, dict) else None
    if kind != "user":
        raise CloudError(
            f"the active Azure account is of type {kind!r}, not a person's Entra ID login; "
            f"run `az logout` with the same AZURE_CONFIG_DIR, then log in: {login}"
        )


#: Provider -> the check that the active login is single sign-on or impersonation,
#: run after the CLI is found and before the first call. A check refuses by
#: raising `CloudError`.
SESSION_CHECKS: dict[str, Callable[[Scope, Mapping[str, str], str], None]] = {
    "aws": check_aws_session,
    "gcp": check_gcp_session,
    "azure": check_azure_session,
}


def confirm_session(scope: Scope, env: Mapping[str, str], binary: str) -> None:
    """Run the session check for ``scope``'s provider with the CLI at ``binary``; raises `CloudError` to refuse."""
    check = SESSION_CHECKS.get(scope.provider)
    if check is not None:
        check(scope, env, binary)


# --------------------------------------------------------------------------- #
# Output filtering
# --------------------------------------------------------------------------- #

#: Field names (lowercased, punctuation removed) that hold credential material.
_SECRET_NAMES = frozenset(
    {
        "secretaccesskey",
        "sessiontoken",
        "privatekeydata",
        "privatekey",
        "secrettext",
        "password",
        "clientsecret",
        "secret",
        "secretvalue",
        "hint",
        "token",
        "accesstoken",
        "refreshtoken",
        "idtoken",
    }
)
_SECRET_SUFFIXES = ("secret", "token", "password", "privatekey", "privatekeydata", "secretaccesskey")
#: Inside a list of credentials, these hold the credential itself.
_CREDENTIAL_VALUE_NAMES = frozenset({"value", "key"})


def _normal(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _secret_field(name: str) -> bool:
    normal = _normal(name)
    return normal in _SECRET_NAMES or normal.endswith(_SECRET_SUFFIXES)


def strip_credentials(data: object, *, in_credentials: bool = False) -> object:
    """``data`` without any field that holds credential material, at any depth."""
    if isinstance(data, dict):
        kept: dict[str, object] = {}
        for key, value in data.items():
            if _secret_field(key):
                continue
            if in_credentials and _normal(key) in _CREDENTIAL_VALUE_NAMES:
                continue
            kept[key] = strip_credentials(value, in_credentials="credential" in _normal(key))
        return kept
    if isinstance(data, list):
        return [strip_credentials(item, in_credentials=in_credentials) for item in data]
    return data


def keep_fields(data: object, allowed: frozenset[str]) -> object:
    """``data`` with only the ``allowed`` field names kept, at any depth."""
    if isinstance(data, dict):
        return {k: keep_fields(v, allowed) for k, v in data.items() if k in allowed}
    if isinstance(data, list):
        return [keep_fields(item, allowed) for item in data]
    return data


def filter_output(op: CloudOp, stdout: bytes) -> str:
    """The JSON ``stdout`` of ``op`` with credential material removed; raises `CloudError` on non-JSON."""
    text = stdout.decode("utf-8", errors="strict").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise CloudError(f"{op.name!r} did not print JSON; its output is not shown") from None
    data = strip_credentials(data)
    if op.keep_only is not None:
        data = keep_fields(data, op.keep_only)
    return json.dumps(data, indent=2, sort_keys=True)


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #


#: The fixed read that names the Azure CLI's active account; `confirm_azure_scope` runs it twice.
AZ_ACCOUNT_SHOW = ("account", "show", "--output", "json")


def _az_account(binary: str, env: Mapping[str, str], extra: tuple[str, ...]) -> dict[str, object]:
    done = _read(binary, (*AZ_ACCOUNT_SHOW, *extra), env)
    if done.returncode != 0:
        raise CloudError(
            f"az account show exited {done.returncode}; log in with the policy's tenant in your own terminal "
            f"(AZURE_CONFIG_DIR={env.get('AZURE_CONFIG_DIR')} az login --tenant <tenant>)"
        )
    try:
        account = json.loads(done.stdout.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        raise CloudError("az account show did not print JSON") from None
    if not isinstance(account, dict):
        raise CloudError("az account show did not print an account")
    return account


def confirm_azure_scope(scope: Scope, env: Mapping[str, str], binary: str) -> None:
    """Refuse unless the active Azure account is in the policy's tenant, and so is the selected subscription.

    `az ad` commands take neither ``--tenant`` nor ``--subscription``: they act
    in the active account's tenant. So that account's ``tenantId`` must be the
    policy's tenant, and ``az account show --subscription <id>`` must name the
    selected subscription in that same tenant.
    """
    tenant = scope.values["tenant"]
    active = _az_account(binary, env, ())
    if str(active.get("tenantId", "")).lower() != tenant.lower():
        raise CloudError(
            f"the active Azure account is in tenant {active.get('tenantId')!r}, not the policy's {tenant}"
        )
    selected = _az_account(binary, env, ("--subscription", scope.values["subscription"]))
    if str(selected.get("id", "")).lower() != scope.values["subscription"].lower():
        raise CloudError(f"az account show named subscription {selected.get('id')!r}, not {scope.scope_id}")
    if str(selected.get("tenantId", "")).lower() != tenant.lower():
        raise CloudError(
            f"subscription {scope.scope_id} is in tenant {selected.get('tenantId')!r}, not {tenant}"
        )


#: The most of a failed CLI's error output that is shown, after redaction.
STDERR_MAX_LINES = 20
STDERR_MAX_CHARS = 2000
_REDACTED = "[redacted]"
_URL = re.compile(r"\b(https?)://([^/\s?#]+)[^\s]*")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
_KEY_ID = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_DEVICE_CODE = re.compile(r"(?i)\b(code)(\s*[:=]?\s*)[A-Z0-9]{4,}(?:-[A-Z0-9]{4,})*")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/=_-]{24,}")


def redact_stderr(raw: bytes) -> str:
    """A failed CLI's error output, cut down to something safe to show.

    URLs keep only scheme and host, and anything shaped like a token, a key,
    a key ID or a device code is replaced, so sign-in links, one-time codes
    and credential material never reach the caller. The result is capped in
    lines and characters.
    """
    text = raw.decode("utf-8", errors="replace")
    text = _URL.sub(lambda m: f"{m.group(1)}://{m.group(2)}/{_REDACTED}", text)
    text = _JWT.sub(_REDACTED, text)
    text = _KEY_ID.sub(_REDACTED, text)
    text = _DEVICE_CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}{_REDACTED}", text)
    text = _LONG_RUN.sub(_REDACTED, text)
    lines = text.splitlines()[:STDERR_MAX_LINES]
    out = "\n".join(lines)[:STDERR_MAX_CHARS]
    return out + "\n" if out else ""


#: One read's result: its exit status, its filtered output (empty on failure), and its raw error output.
ReadOutcome = tuple[int, str, bytes]


def open_session(scope: Scope, forbidden: Iterable[Path] = ()) -> tuple[dict[str, str], str]:
    """The environment and the CLI's absolute path for ``scope``, after its session and scope checks.

    Builds the minimal environment (`cloud_env`), finds a safe CLI (`resolve_cli`),
    confirms the login (`confirm_session`) and, for Azure, the tenant and
    subscription (`confirm_azure_scope`). Raises `CloudError` to refuse.
    """
    forbidden = list(forbidden)
    env = cloud_env(scope.provider, network=scope.network, forbidden=forbidden)
    binary = resolve_cli(BINARIES[scope.provider], env["PATH"], scope.cli, forbidden)
    confirm_session(scope, env, binary)
    if scope.provider == "azure":
        confirm_azure_scope(scope, env, binary)
    return env, binary


def execute(op: CloudOp, argv: list[str], scope: Scope, binary: str, env: Mapping[str, str]) -> ReadOutcome:
    """Run the built ``argv`` with the CLI at ``binary``, without a shell, in ``env``.

    The session must already be confirmed (`open_session`). A zero exit returns
    the filtered output (`filter_output`), and output that is not JSON raises
    `CloudError` without quoting it; a failure returns its status and raw stderr,
    which only `redact_stderr` may turn into text for the caller.
    """
    if op.provider != scope.provider:
        raise CloudError(f"{op.name!r} is a {op.provider} operation, not {scope.provider}")
    done = _read(binary, argv[1:], env)
    if done.returncode != 0:
        return done.returncode, "", done.stderr
    try:
        out = filter_output(op, done.stdout)
    except UnicodeDecodeError:
        raise CloudError(f"{op.name!r} did not print UTF-8; its output is not shown") from None
    return EXIT_OK, out, done.stderr


def bind_identity(op: CloudOp) -> None:
    """Bind a validated read before any contact with the provider."""
    try:
        agent_identity.bind("dispatch", op.name)
    except agent_identity.IdentityError:
        raise CloudError("identity adapter refused dispatch") from None


def run(op: CloudOp, argv: list[str], scope: Scope, forbidden: Iterable[Path] = ()) -> int:
    """Run ``argv`` without a shell in the provider's environment and print the filtered output.

    The CLI runs by the absolute path `resolve_cli` found, never by its bare name.
    """
    env, binary = open_session(scope, forbidden)
    try:
        status, out, stderr = execute(op, argv, scope, binary, env)
    except CloudError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_COMMAND
    if status != 0:
        sys.stderr.write(redact_stderr(stderr))
        print(f"{PROG}: {argv[0]} exited {status}", file=sys.stderr)
        print(
            f"{PROG}: if the session has expired, log in again in your own terminal: {login_command(scope, env)}",
            file=sys.stderr,
        )
        return EXIT_COMMAND
    if out:
        print(out)
    return EXIT_OK


def _list_ops() -> None:
    for name, op in sorted(OPS.items()):
        params = " ".join(f"{p}=…" for p in op.params)
        print(f"{op.provider:<6} {name:<46} {params}\n       {op.summary}")


def main(argv: list[str] | None = None, *, batch: BatchRunner | None = None) -> int:
    """Run one operation; the ``batch`` operation goes to the given runner (see `cloud_cli`)."""
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Run one fixed describe, list or get call to the aws, gcloud or az CLI. "
        "No pass-through arguments.",
        allow_abbrev=False,
    )
    parser.add_argument("--caller", help="the skill invoking this operation")
    parser.add_argument(
        "--scope", help="the account, project or subscription to use, when the policy lists several"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the argv that would run, then exit")
    parser.add_argument(
        "--save", metavar="NAME", help="with batch only: the file under <workspace>/saved/ the reads go to"
    )
    parser.add_argument("operation", nargs="?", help="operation name, or 'list-ops' / 'policy' / 'batch'")
    parser.add_argument("params", nargs="*", help="operation parameters, as name=value; for batch, the plan")
    args = parser.parse_args(raw)
    is_batch = args.operation == BATCH

    if args.operation in (None, "list-ops"):
        _list_ops()
        return EXIT_OK

    if is_batch and (args.dry_run or args.save is None or len(args.params) != 1):
        print(
            f"{PROG}: usage: {PROG} --caller <name> [--scope <id>] {BATCH} <plan.json> --save <name>",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if not is_batch and args.save is not None:
        print(f"{PROG}: --save is accepted only with {BATCH}", file=sys.stderr)
        return EXIT_USAGE

    for option in ("--caller", "--scope", "--save"):
        if sum(1 for a in raw if a == option or a.startswith(f"{option}=")) > 1:
            print(f"{PROG}: refused: {option} given more than once", file=sys.stderr)
            return EXIT_POLICY

    try:
        # Discovery only, no explicit path: the policy of the current checkout.
        # A dry run and `policy` run nothing and accept a policy not yet approved.
        config: Config = load(approved_only=not args.dry_run and args.operation != "policy")
        policy = cloud_policy(config.cloud)
    except ConfigError as exc:
        print(f"{PROG}: config error: {exc}", file=sys.stderr)
        return EXIT_POLICY

    if args.operation == "policy":
        print(json.dumps(policy, indent=2, sort_keys=True))
        return EXIT_OK

    if not args.caller:
        print(f"{PROG}: --caller is required for any operation", file=sys.stderr)
        return EXIT_USAGE

    if is_batch:
        if batch is None:
            print(f"{PROG}: batch is not available here", file=sys.stderr)
            return EXIT_USAGE
        try:
            return batch(args.params[0], args.save, config, args.caller, args.scope)
        except (CloudError, ConfigError, ParamError) as exc:
            print(f"{PROG}: refused: {exc}", file=sys.stderr)
            return EXIT_POLICY

    try:
        op = resolve(args.operation)
        permitted = config.ops_for(args.caller)
        if op.name not in permitted:
            raise CloudError(
                f"caller {args.caller!r} is not permitted to run {op.name!r}; "
                f"permitted: {', '.join(sorted(permitted)) or '(none)'}"
            )
        params = parse_params(op, list(args.params))
        scope = select_scope(policy, op.provider, args.scope)
        command = build_argv(op, params, scope)
        if args.dry_run:
            print(json.dumps(command))
            return EXIT_OK
        forbidden = agent_writable_roots(config)
        if "ca_bundle" in scope.network:
            check_ca_bundle(scope.network["ca_bundle"], forbidden=forbidden)
        bind_identity(op)
        return run(op, command, scope, forbidden)
    except (CloudError, ConfigError) as exc:
        print(f"{PROG}: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
