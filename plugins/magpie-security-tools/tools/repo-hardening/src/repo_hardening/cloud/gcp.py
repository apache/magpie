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

"""Normalize ``vetted-op-cloud`` Google Cloud reads into the cloud contract.

A CI identity is a service account of the project that a GitHub Actions
workload identity pool principal may impersonate.
Every read goes through the closed ``vetted-op-cloud`` catalogue; data the
catalogue cannot read, and the adapter's inputs do not supply, is
:class:`~repo_hardening.cloud.contract.Unknown` with a reason, never a value
that could pass a measure.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .contract import (
    UNBOUNDED,
    AuditLogging,
    CiIdentity,
    Grant,
    MaybeUnknown,
    Permissions,
    ProviderOptional,
    SessionLimit,
    StaticCredential,
    StorageProtection,
    Trust,
    Unbounded,
    Unknown,
    _is_github_actions_issuer,
    _subject_claims,
)

type OperationRunner = Callable[[str, Mapping[str, str]], object]
type IamPolicy = Mapping[str, Any]

PROVIDER = "gcp"
#: The vetted-ops caller whose grant the repo-hardening audit's cloud reads use.
CALLER = "repo-hardening-audit"
#: The vetted-ops launcher, which runs the dispatchers on the protected uv cache.
VETTED_OPS_LAUNCHER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
DISPATCHER = (VETTED_OPS_LAUNCHER, "vetted-op-cloud")
#: The ``vetted-op-cloud`` catalogue reads this adapter calls, and no others.
CATALOGUE_OPERATIONS = frozenset(
    {
        "gcp-wif-pools-list",
        "gcp-wif-providers-list",
        "gcp-project-get-iam-policy",
        "gcp-service-accounts-list",
        "gcp-service-account-get-iam-policy",
        "gcp-service-account-keys-list",
        "gcp-storage-bucket-describe",
        "gcp-logging-sinks-list",
        "gcp-logging-buckets-list",
        "gcp-logging-exclusions-list",
        "gcp-projects-get-ancestors-iam-policy",
        "gcp-storage-bucket-get-iam-policy",
        "gcp-org-policy-describe-lifetime-extension",
    }
)
#: The audit-logging reads, each a JSON list.
_AUDIT_READS = (
    "gcp-logging-sinks-list",
    "gcp-logging-buckets-list",
    "gcp-logging-exclusions-list",
    "gcp-projects-get-ancestors-iam-policy",
)

#: ``vetted-op-cloud`` exit codes (tools/vetted-ops/README.md, cloud reads).
_EXIT_USAGE = 2
_EXIT_POLICY = 3
_EXIT_COMMAND = 4

# Service-account OAuth access tokens last at most one hour unless the
# constraints/iam.allowServiceAccountCredentialLifetimeExtension organization
# policy lists the account, which raises the cap to twelve hours:
# https://cloud.google.com/iam/docs/create-short-lived-credentials-direct#sa-credentials-oauth
# Both caps are fixed by Google; only whether the extension applies is an
# administrator's choice, which this adapter reads through the vetted catalogue
# unless it is told.
DEFAULT_TOKEN_LIFETIME_SECONDS = 3600
EXTENDED_TOKEN_LIFETIME_SECONDS = 43200
#: The lowest maximum the provider lets an administrator set, for ``provider_minimum_session_seconds``.
PROVIDER_MINIMUM_SESSION_SECONDS = DEFAULT_TOKEN_LIFETIME_SECONDS
_LIFETIME_CONSTRAINT = "constraints/iam.allowServiceAccountCredentialLifetimeExtension"

#: Predefined roles that hold ``iam.serviceAccounts.getAccessToken`` on a service account.
_IMPERSONATION_ROLES = frozenset(
    {"roles/iam.workloadIdentityUser", "roles/iam.serviceAccountTokenCreator", "roles/owner"}
)
#: Predefined roles that let their holder act as a service account at once: a token, a key,
#: or the account's own IAM policy.
_ACT_AS_ROLES = _IMPERSONATION_ROLES | frozenset(
    {"roles/iam.serviceAccountAdmin", "roles/iam.serviceAccountKeyAdmin", "roles/iam.securityAdmin"}
)
#: Predefined roles that hold ``iam.serviceAccounts.enable``, or (securityAdmin) can grant it:
#: https://docs.cloud.google.com/iam/docs/roles-permissions/iam
_ENABLE_ROLES = frozenset(
    {
        "roles/admin",
        "roles/earthengine.appsPublisher",
        "roles/editor",
        "roles/iam.admin",
        "roles/iam.devOps",
        "roles/iam.editor",
        "roles/iam.securityAdmin",
        "roles/iam.serviceAccountAdmin",
        "roles/owner",
        "roles/writer",
    }
)
#: Predefined roles on a service account that cannot enable it; with the harmless roles, the only
#: ones ignored on a disabled account.
_NOT_ENABLING_ROLES = frozenset(
    {
        "roles/iam.serviceAccountKeyAdmin",
        "roles/iam.serviceAccountOpenIdTokenCreator",
        "roles/iam.serviceAccountTokenCreator",
        "roles/iam.serviceAccountUser",
        "roles/iam.workloadIdentityUser",
    }
)
#: Basic roles, which grant writes across nearly every service.
_BASIC_WRITE_ROLES = frozenset({"roles/owner", "roles/editor"})
#: Predefined roles holding ``storage.objects.delete``, which removes noncurrent versions.
_DELETE_VERSION_ROLES = frozenset(
    {
        "roles/owner",
        "roles/editor",
        "roles/storage.admin",
        "roles/storage.objectAdmin",
        "roles/storage.objectUser",
        "roles/storage.legacyBucketOwner",
        "roles/storage.legacyBucketWriter",
    }
)
#: Predefined roles holding ``storage.buckets.update`` (versioning, soft delete, retention, lifecycle).
_CHANGE_PROTECTION_ROLES = frozenset(
    {"roles/owner", "roles/editor", "roles/storage.admin", "roles/storage.legacyBucketOwner"}
)
_ADMIN_ROLE = re.compile(r"roles/[a-z0-9]+\.admin")

_POOL_MEMBER = re.compile(
    r"(?P<kind>principal|principalSet)://iam\.googleapis\.com/projects/(?P<number>[^/]+)"
    r"/locations/global/workloadIdentityPools/(?P<pool>[^/]+)/(?P<rest>.+)"
)
#: Every principal, or every service account, of a project, folder or organization.
_RESOURCE_SET = re.compile(
    r"principalSet://(?:cloudresourcemanager|iam)\.googleapis\.com"
    r"/(?P<kind>projects|folders|organizations)/(?P<id>[^/]+)(?:/type/(?P<type>[^/]+))?"
)
#: The pool Google creates for a project's GKE clusters, which takes no other identity provider.
_GKE_POOL_SUFFIX = ".svc.id.goog"
_EVERYONE = ("allUsers", "allAuthenticatedUsers")
_POOL_NAME = re.compile(r"projects/(?P<number>[^/]+)/locations/global/workloadIdentityPools/(?P<pool>[^/]+)")
_SIMPLE_EQUALITY = re.compile(
    r"(?P<source>assertion|attribute)\.(?P<claim>[a-z_]+)\s*==\s*(?P<q>['\"])(?P<value>[^'\"]*)(?P=q)"
)
_ASSERTION = re.compile(r"assertion\.(?P<claim>[a-z_]+)")
_NUMERIC_CLAIMS = {"repository_id": "repository_id_pinned", "repository_owner_id": "owner_id_pinned"}

# Admin Activity and System Event audit logs are always written and routed by the
# _Required sink to the _Required bucket, whose 400-day retention nobody can change
# and which nobody can delete; the sink takes no exclusions:
# https://cloud.google.com/logging/docs/routing/overview#required-bucket
_REQUIRED_SINK = "_Required"
_REQUIRED_RETENTION_DAYS = 400
_ADMIN_LOGS = (
    "cloudaudit.googleapis.com/activity",
    "cloudaudit.googleapis.com/system_event",
    "externalaudit.googleapis.com/activity",
    "externalaudit.googleapis.com/system_event",
)
_DATA_ACCESS_LOG = "cloudaudit.googleapis.com/data_access"
#: Legacy project-level exclusions apply only to the _Default sink.
_DEFAULT_SINK = "_Default"
_SECRET_AND_KEY_SERVICES = ("secretmanager.googleapis.com", "cloudkms.googleapis.com")
_STORAGE_SERVICE = "storage.googleapis.com"
_ALL_SERVICES = "allServices"

#: Permissions that disable, narrow or redirect the project's logging, or its audit configuration.
_LOG_SINKS = "logging.sinks.*"
_LOG_BUCKETS = "logging.buckets.*"
_LOG_EXCLUSIONS = "logging.exclusions.*"
_SET_IAM_POLICY = "resourcemanager.projects.setIamPolicy"
_LOG_DISABLING_PERMISSIONS = (_LOG_SINKS, _LOG_BUCKETS, _LOG_EXCLUSIONS, _SET_IAM_POLICY)
_LOG_CONFIG_WRITES = (_LOG_SINKS, _LOG_BUCKETS, _LOG_EXCLUSIONS)
#: Predefined roles holding sink, bucket or exclusion writes, or the project's setIamPolicy.
_LOG_DISABLING_ROLES: Mapping[str, tuple[str, ...]] = {
    "roles/owner": _LOG_DISABLING_PERMISSIONS,
    "roles/editor": _LOG_CONFIG_WRITES,
    "roles/logging.admin": _LOG_CONFIG_WRITES,
    "roles/logging.configWriter": _LOG_CONFIG_WRITES,
    "roles/resourcemanager.projectIamAdmin": (_SET_IAM_POLICY,),
    "roles/iam.securityAdmin": (_SET_IAM_POLICY,),
    "roles/resourcemanager.organizationAdmin": (_SET_IAM_POLICY,),
}
#: Predefined roles that hold none of those permissions; any role in neither list is Unknown.
#: Roles that let CI act as another service account (``roles/iam.serviceAccountUser``,
#: ``roles/iam.serviceAccountTokenCreator``) are left out: held on the project they reach every
#: account in it, those created later included.
_NO_LOGGING_ROLES = frozenset(
    {
        "roles/viewer",
        "roles/browser",
        "roles/artifactregistry.reader",
        "roles/artifactregistry.writer",
        "roles/artifactregistry.repoAdmin",
        # An organization grants this one and projectCreator to its whole domain by default.
        "roles/billing.creator",
        "roles/cloudkms.cryptoKeyDecrypter",
        "roles/cloudkms.cryptoKeyEncrypter",
        "roles/cloudkms.cryptoKeyEncrypterDecrypter",
        "roles/cloudkms.publicKeyViewer",
        "roles/cloudkms.signer",
        "roles/cloudkms.signerVerifier",
        "roles/cloudkms.viewer",
        "roles/iam.securityReviewer",
        "roles/iam.serviceAccountViewer",
        "roles/logging.logWriter",
        "roles/logging.privateLogViewer",
        "roles/logging.viewer",
        "roles/monitoring.metricWriter",
        "roles/monitoring.viewer",
        "roles/pubsub.admin",
        "roles/pubsub.publisher",
        "roles/pubsub.subscriber",
        "roles/pubsub.viewer",
        "roles/resourcemanager.projectCreator",
        "roles/secretmanager.secretAccessor",
        "roles/secretmanager.viewer",
        "roles/storage.admin",
        "roles/storage.objectAdmin",
        "roles/storage.objectCreator",
        "roles/storage.objectUser",
        "roles/storage.objectViewer",
    }
)

#: One log reference in a logging query: ``LOG_ID("x")`` or ``logName = / : "x"``, maybe negated.
_LOG_REF = re.compile(
    r'(?P<neg>NOT\s+|-)?(?:LOG_ID\(\s*"(?P<log_id>[^"]+)"\s*\)|logName\s*(?P<op>[:=])\s*"?(?P<name>[^"\s()]+)"?)'
)
_LOG_BUCKET_DESTINATION = re.compile(
    r"logging\.googleapis\.com/(?P<bucket>projects/(?P<project>[^/]+)/locations/[^/]+/buckets/[^/]+)"
)
_PROJECT_DESTINATION = re.compile(r"logging\.googleapis\.com/projects/(?P<project>[^/]+)")
_BIGQUERY_DESTINATION = re.compile(r"bigquery\.googleapis\.com/.+")

_UNREAD_ANCESTORS = (
    "organization and folder IAM policies were not supplied in ancestor_policies and could not be "
    "read through gcp-projects-get-ancestors-iam-policy; the CI-permission check takes inherited "
    "bindings only from them, so those bindings could grant more"
)
_UNREAD_DENIES = "IAM deny policies: no vetted-op-cloud operation reads them"
_UNREAD_KEY_USE = "service account key last use needs Policy Intelligence activity, which no vetted-op-cloud operation reads"
_UNREAD_SA_USE = "service account last authentication needs Policy Intelligence activity, which no vetted-op-cloud operation reads"


class GcpReadError(Exception):
    """A read that did not return JSON.

    ``kind`` is permission, not_found, refused, failed or unparsable, or
    not_read for a read the saved rounds do not hold.
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def _classify_failure(stderr: str) -> str:
    if re.search(
        r"PERMISSION_DENIED|\b403\b|does not have [\w.]+ permission|permission denied", stderr, re.I
    ):
        return "permission"
    if re.search(r"NOT_FOUND|\b404\b|not found", stderr, re.I):
        return "not_found"
    return "failed"


def classify_failure(exit: int, code: str | None, stderr: str) -> GcpReadError:
    """The error a failed ``vetted-op-cloud`` read raises, live or replayed from a saved round.

    ``code`` is the status word the batch saved before redacting the stderr
    (``PERMISSION_DENIED``, ``NOT_FOUND``); it is read with the stderr, so a
    cut stderr still classifies. Exit 0 is a saved read whose output was not JSON.
    """
    message = stderr.strip()
    if exit in (_EXIT_USAGE, _EXIT_POLICY):
        return GcpReadError("refused", message or f"vetted-op-cloud exited {exit}")
    if exit == _EXIT_COMMAND:
        return GcpReadError(
            _classify_failure(f"{code or ''}\n{message}"), message or "the gcloud call failed"
        )
    if exit == 0:
        return GcpReadError("unparsable", message or "vetted-op-cloud printed no JSON")
    return GcpReadError("failed", message or f"vetted-op-cloud exited {exit}")


@dataclass
class VettedOpCloudRunner:
    """The production runner: one ``vetted-op-cloud`` launch per read, never a shell.

    ``project`` selects the policy scope with ``--scope``; leave it out when the
    policy lists one Google Cloud project.
    """

    project: str | None = None
    caller: str = CALLER
    dispatcher: Sequence[str] = DISPATCHER
    #: Replaces `subprocess.run` (tests); `None` looks `subprocess.run` up at call time.
    run: Callable[..., subprocess.CompletedProcess[str]] | None = None

    def argv(self, operation: str, params: Mapping[str, str]) -> list[str]:
        argv = [os.path.expanduser(word) if word.startswith("~/") else word for word in self.dispatcher]
        argv += ["--caller", self.caller]
        if self.project is not None:
            argv += ["--scope", self.project]
        argv.append(operation)
        argv += [f"{name}={value}" for name, value in params.items()]
        return argv

    def __call__(self, operation: str, params: Mapping[str, str]) -> object:
        try:
            done = (self.run or subprocess.run)(
                self.argv(operation, params),
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as error:
            # A launcher that is missing or cannot be executed reads nothing:
            # report it as a failed read, so the field is Unknown, not a crash.
            raise GcpReadError("failed", f"could not start vetted-op-cloud: {error}") from None
        if done.returncode != 0:
            raise classify_failure(done.returncode, None, done.stderr or "")
        try:
            return json.loads(done.stdout)
        except TypeError, ValueError:
            raise GcpReadError("unparsable", "vetted-op-cloud printed no JSON") from None


@dataclass(frozen=True)
class _PoolMember:
    """A workload identity pool principal named in an IAM binding."""

    member: str
    number: str
    pool: str
    rest: str
    binding_scope: str


@dataclass
class _Account:
    email: str
    unique_id: str
    display_name: str
    members: list[_PoolMember] = field(default_factory=list)


@dataclass(frozen=True)
class _Binding:
    """A role on a resource that reaches CI; ``doubt`` says why that is not certain."""

    role: str
    resource: str
    doubt: str = ""


@dataclass(frozen=True)
class _Actor:
    """A service account CI can act as, or with no account the pool principals of CI themselves."""

    account: _Account | None
    doubt: str = ""


class GcpAdapter:
    """Google Cloud implementation of the provider-neutral read-only cloud contract.

    ``runner`` receives a closed-catalogue operation name and its named
    parameters; :class:`VettedOpCloudRunner` is the production runner, tests
    supply recorded responses.
    Three inputs may be passed; a value passed always wins and is then not
    read. When absent the adapter reads it through the catalogue, and any
    read that fails or has an unrecognised shape is Unknown, never a pass:

    - ``ancestor_policies``: the IAM policies of every organization and folder
      above the project, keyed ``organizations/<id>`` or ``folders/<id>``
      (``{}`` when the project has no parent); read from
      ``gcp-projects-get-ancestors-iam-policy``;
    - ``bucket_policies``: the IAM policies of the storage targets, keyed by
      bucket name; read per target from ``gcp-storage-bucket-get-iam-policy``;
    - ``lifetime_extension``: per service account email, whether
      ``constraints/iam.allowServiceAccountCredentialLifetimeExtension`` lists it;
      read from ``gcp-org-policy-describe-lifetime-extension``.

    ``storage_targets`` names the targets the audit will ask about. When
    ``bucket_policies`` is not passed, the bucket-level bindings of those
    targets are read before permissions are reported, since permissions are
    reported before any target is; without it, permissions are Unknown.

    ``ci_identities`` names the service accounts configured as CI identities, by
    email or account ID, so that one discovery does not find is reported.
    An account of another project is left to that project's own run only when
    ``audited_projects`` lists the project.
    """

    def __init__(
        self,
        project: str,
        runner: OperationRunner | None = None,
        *,
        ancestor_policies: Mapping[str, IamPolicy] | None = None,
        bucket_policies: Mapping[str, IamPolicy] | None = None,
        lifetime_extension: Mapping[str, bool] | None = None,
        storage_targets: Sequence[str] | None = None,
        repository_id: str | None = None,
        repository_owner_id: str | None = None,
        ci_identities: Sequence[str] = (),
        audited_projects: Sequence[str] = (),
    ) -> None:
        self._audited_projects = frozenset(audited_projects)
        self._runner = runner if runner is not None else VettedOpCloudRunner(project)
        self._project = project
        self._given_ancestors = ancestor_policies
        self._buckets = bucket_policies
        self._lifetime_extension = lifetime_extension
        self._storage_targets = storage_targets
        self._configured_identities = tuple(name.strip() for name in ci_identities if name.strip())
        self._ancestors_response: Any = _NOT_READ
        self._read_ancestors: Mapping[str, IamPolicy] | Unknown | None = None
        self._read_buckets: dict[str, IamPolicy | Unknown] = {}
        self._lifetime_policy: _LifetimePolicy | Unknown | None = None
        self._repository_id = repository_id
        self._repository_owner_id = repository_owner_id
        self._discovery: tuple[CiIdentity, ...] | Unknown | None = None
        self._accounts: dict[str, _Account] = {}
        # Every enabled service account of the project, by email.
        self._all_accounts: dict[str, _Account] = {}
        # The IAM policy of each disabled account, by email: no CI identity, unless CI can enable it.
        self._disabled_policies: dict[str, IamPolicy | Unknown] = {}
        # Accounts only a pool of another project may let CI into, by email, with the reason.
        self._doubtful_accounts: dict[str, str] = {}
        # This project's number, from the names of the pools it holds, active or not.
        self._numbers: set[str] = set()
        self._repo = ""
        self._providers: dict[tuple[str, str], tuple[Mapping[str, Any], ...]] = {}
        self._project_policy: IamPolicy | Unknown = Unknown("identity discovery has not run")
        self._account_policies: dict[str, IamPolicy] = {}

    # ---- reads -----------------------------------------------------------

    def _read(self, operation: str, **params: str) -> Any:
        if operation not in CATALOGUE_OPERATIONS:
            raise ValueError(f"{operation} is not a catalogue read this adapter uses")
        try:
            return self._runner(operation, params)
        except GcpReadError as error:
            if error.kind == "permission":
                return Unknown("permission denied")
            if error.kind == "not_found":
                return Unknown("not found")
            if error.kind == "refused":
                return Unknown(f"vetted-op-cloud refused {operation}: {error}")
            if error.kind == "unparsable":
                return Unknown(f"{operation} output could not be parsed")
            if error.kind == "not_read":
                return Unknown(str(error))
            return Unknown(f"{operation} failed: {error}")

    def _read_list(self, operation: str, **params: str) -> list[Mapping[str, Any]] | Unknown:
        response = self._read(operation, **params)
        if isinstance(response, Unknown):
            return response
        if not isinstance(response, list) or not all(isinstance(item, Mapping) for item in response):
            return Unknown(f"{operation} output could not be parsed")
        return response

    def _read_policy(self, operation: str, **params: str) -> IamPolicy | Unknown:
        response = self._read(operation, **params)
        if isinstance(response, Unknown):
            return response
        if not _is_policy(response):
            return Unknown(f"{operation} output could not be parsed")
        return response

    def _read_ancestors_response(self) -> Any:
        """The ancestors read, made once and shared by the CI-permission and audit-logging checks."""
        if self._ancestors_response is _NOT_READ:
            self._ancestors_response = self._read("gcp-projects-get-ancestors-iam-policy")
        return self._ancestors_response

    @property
    def _ancestors(self) -> Mapping[str, IamPolicy] | None:
        """The organization and folder policies: passed, else read; None when neither is established."""
        if self._given_ancestors is not None:
            return self._given_ancestors
        if self._read_ancestors is None:
            self._read_ancestors = _ancestor_policies(self._read_ancestors_response())
        return None if isinstance(self._read_ancestors, Unknown) else self._read_ancestors

    def _unread_ancestors(self) -> str:
        if isinstance(self._read_ancestors, Unknown):
            return f"{_UNREAD_ANCESTORS} ({self._read_ancestors.reason})"
        return _UNREAD_ANCESTORS

    def _bucket_read(self, bucket: str) -> IamPolicy | Unknown:
        if bucket not in self._read_buckets:
            self._read_buckets[bucket] = self._read_policy(
                "gcp-storage-bucket-get-iam-policy", gcs_bucket=bucket
            )
        return self._read_buckets[bucket]

    def _target_buckets(self) -> list[str] | Unknown:
        """The buckets of the storage targets, however the target names a path inside them."""
        buckets: list[str] = []
        for target in self._storage_targets or ():
            target = target.strip()
            if not target.startswith("gs://"):
                continue
            bucket = target.removeprefix("gs://").split("/", 1)[0]
            if not bucket:
                return Unknown(f"storage target {target} names no bucket")
            buckets.append(bucket)
        return list(dict.fromkeys(buckets))

    def _bucket_policies(
        self, only: str | None = None, include: bool = True
    ) -> Mapping[str, IamPolicy] | Unknown:
        """The bucket policies in hand: those passed, else those read.

        ``include=False`` leaves buckets out; ``only`` limits them to that one bucket;
        otherwise the buckets are those of every storage target.
        """
        if not include:
            return {}
        if only is not None:
            if self._buckets is not None:
                return {only: self._buckets[only]} if only in self._buckets else {}
            policy = self._bucket_read(only)
            if isinstance(policy, Unknown):
                return Unknown(f"IAM policy of bucket {only} could not be read: {policy.reason}")
            return {only: policy}
        if self._buckets is not None:
            return self._buckets
        if self._storage_targets is None:
            return Unknown(
                "bucket IAM policies were not supplied in bucket_policies and the storage targets to read "
                "them for are not known, so bucket-level bindings could grant more"
            )
        names = self._target_buckets()
        if isinstance(names, Unknown):
            return names
        policies: dict[str, IamPolicy] = {}
        for bucket in names:
            policy = self._bucket_read(bucket)
            if isinstance(policy, Unknown):
                return Unknown(f"IAM policy of bucket {bucket} could not be read: {policy.reason}")
            policies[bucket] = policy
        return policies

    def _lifetime_extended(self, email: str) -> bool | Unknown:
        """Whether the lifetime-extension constraint lists ``email``: passed, else read."""
        if self._lifetime_extension is not None:
            known = self._lifetime_extension.get(email)
            if known is not None:
                return known
            return Unknown(
                f"whether {_LIFETIME_CONSTRAINT} lists {email} was not supplied in lifetime_extension"
            )
        if self._lifetime_policy is None:
            response = self._read("gcp-org-policy-describe-lifetime-extension")
            self._lifetime_policy = response if isinstance(response, Unknown) else _lifetime_policy(response)
        if isinstance(self._lifetime_policy, Unknown):
            return Unknown(f"whether {_LIFETIME_CONSTRAINT} lists {email}: {self._lifetime_policy.reason}")
        return self._lifetime_policy.extends(email)

    # ---- discovery -------------------------------------------------------

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]:
        self._repo = repo
        self._discovery = self._discover(repo)
        return self._discovery

    def _discover(self, repo: str) -> tuple[CiIdentity, ...] | Unknown:
        ancestors = self._ancestors
        if ancestors is None:
            return Unknown(f"CI identities: {self._unread_ancestors()}")
        malformed = sorted(name for name, policy in ancestors.items() if not _is_policy(policy))
        if malformed:
            return Unknown(f"supplied IAM policies could not be parsed: {', '.join(malformed)}")
        pools = self._read_list("gcp-wif-pools-list")
        if isinstance(pools, Unknown):
            return pools
        for pool in pools:
            match = _POOL_NAME.fullmatch(_text(pool.get("name")))
            if not match:
                return Unknown("gcp-wif-pools-list output could not be parsed")
            self._numbers.add(match["number"])
            if not _active(pool):
                continue
            providers = self._read_list("gcp-wif-providers-list", pool=match["pool"])
            if isinstance(providers, Unknown):
                return Unknown(f"providers of pool {match['pool']}: {providers.reason}")
            self._providers[(match["number"], match["pool"])] = tuple(p for p in providers if _active(p))

        project_policy = self._read_policy("gcp-project-get-iam-policy")
        if isinstance(project_policy, Unknown):
            return Unknown(f"project IAM policy: {project_policy.reason}")
        self._project_policy = project_policy

        accounts = self._read_list("gcp-service-accounts-list")
        if isinstance(accounts, Unknown):
            return accounts
        domain = f"@{self._project}.iam.gserviceaccount.com"
        inherited: list[_PoolMember] = []
        for scope, policy in self._hierarchy_policies():
            direct = _direct_pool_grants(policy)
            if direct:
                return Unknown(
                    f"{scope} grants roles directly to workload identity principals: {', '.join(direct)}"
                )
            inherited.extend(_impersonators(policy, scope))
        # Asked for before any is judged, so that a plan of reads holds them all in one round.
        policies = {
            email: self._read_policy("gcp-service-account-get-iam-policy", service_account=email)
            for item in accounts
            if (email := _text(item.get("email"))).endswith(domain)
        }
        for item in accounts:
            email = _text(item.get("email"))
            if not email:
                return Unknown("gcp-service-accounts-list output could not be parsed")
            disabled = item.get("disabled") is True
            account = _Account(email, _text(item.get("uniqueId")), _text(item.get("displayName")))
            if disabled:
                self._all_accounts[email] = account
                self._disabled_policies[email] = policies.get(
                    email, Unknown("vetted-op-cloud reads only the project's own accounts")
                )
                continue
            if not email.endswith(domain):
                return Unknown(
                    f"service account {email} is outside {domain[1:]}, "
                    "and vetted-op-cloud reads only the project's own accounts"
                )
            policy = policies[email]
            if isinstance(policy, Unknown):
                return Unknown(f"IAM policy of {email}: {policy.reason}")
            self._account_policies[email] = policy
            account.members = [*_impersonators(policy, f"service account {email}"), *inherited]
            self._all_accounts[email] = account
            verdicts = [self._member_may_be_ci(member, repo) for member in account.members]
            doubts = [verdict.reason for verdict in verdicts if isinstance(verdict, Unknown)]
            if True in verdicts:
                self._accounts[email.partition("@")[0]] = account
            elif doubts:
                self._doubtful_accounts[email] = doubts[0]
        return tuple(
            CiIdentity(PROVIDER, account_id, account.display_name or account.email, self._project)
            for account_id, account in sorted(self._accounts.items())
        )

    def undiscovered_identities(self) -> Sequence[str]:
        """Configured service accounts no GitHub Actions principal was found to impersonate."""
        if not isinstance(self._discovery, tuple):
            return ()
        discovered = {*self._accounts, *(account.email for account in self._accounts.values())}
        return _unique(
            name
            for name in self._configured_identities
            if name not in discovered and not self._judged_elsewhere(name)
        )

    def _judged_elsewhere(self, name: str) -> bool:
        """Whether a configured service account belongs to another project this audit also covers."""
        project = name.partition("@")[2].removesuffix(".iam.gserviceaccount.com")
        return project != self._project and project in self._audited_projects

    def _hierarchy_policies(self) -> list[tuple[str, IamPolicy]]:
        ancestors = self._ancestors
        assert ancestors is not None and not isinstance(self._project_policy, Unknown)
        return [(f"project {self._project}", self._project_policy), *sorted(ancestors.items())]

    def _member_may_be_ci(self, member: _PoolMember, repo: str) -> bool | Unknown:
        """Whether a pool principal can be a workflow of ``repo``.

        It is Unknown for a pool of another project, whose providers no catalogue read
        returns, when the principal does not itself say which repository it is.
        """
        if member.pool.endswith(_GKE_POOL_SUFFIX):
            return False
        providers = self._providers.get((member.number, member.pool))
        if providers is not None and not any(_is_github_actions_issuer(_issuer(p)) for p in providers):
            return False
        if providers is None and member.number in self._numbers and not member.rest.startswith("subject/"):
            # A disabled or deleted pool of this project lets nobody in.
            return False
        kind, _, value = member.rest.partition("/")
        if kind == "subject" or kind == "attribute.sub":
            claims = _subject_claims(value)
            return claims is None or claims.get("repo", repo) == repo
        if kind == "attribute.repository":
            return value == repo
        if kind == "attribute.repository_owner":
            return value == repo.partition("/")[0]
        if providers is None:
            if kind == "attribute.repository_id" and self._repository_id is not None:
                return value == self._repository_id
            return Unknown(
                f"whether {member.member} covers this repository is not readable: "
                f"its pool is outside project {self._project}"
            )
        # Pool-wide sets, groups and other attributes may cover this repository.
        return True

    def _account(self, identity: CiIdentity) -> _Account | Unknown:
        if isinstance(self._discovery, Unknown):
            return self._discovery
        if self._discovery is None:
            return Unknown("identity discovery has not run")
        account = self._accounts.get(identity.id) if isinstance(identity.id, str) else None
        return account if account is not None else Unknown("identity was not discovered")

    # ---- trust -----------------------------------------------------------

    def get_trust(self, identity: CiIdentity) -> MaybeUnknown[Trust]:
        account = self._account(identity)
        if isinstance(account, Unknown):
            return account
        pools = sorted({(member.number, member.pool) for member in account.members})
        foreign = [
            f"projects/{number}/pools/{pool}"
            for number, pool in pools
            if (number, pool) not in self._providers
        ]
        if foreign:
            return Unknown(f"workload identity pools outside project {self._project}: {', '.join(foreign)}")
        providers = [provider for pool in pools for provider in self._providers[pool]]
        if not providers:
            return Unknown("no active provider in the impersonating workload identity pools")

        issuers = sorted({_issuer(provider) for provider in providers})
        issuer: MaybeUnknown[str] = (
            issuers[0]
            if len(issuers) == 1
            else Unknown(f"multiple issuers on one identity: {', '.join(issuers)}")
        )
        audiences = tuple(sorted({audience for provider in providers for audience in _audiences(provider)}))
        shapes = {
            (
                json.dumps(provider.get("attributeMapping", {}), sort_keys=True),
                _text(provider.get("attributeCondition")),
            )
            for provider in providers
        }
        if len(shapes) > 1:
            names = ", ".join(
                sorted(_text(provider.get("name")).rpartition("/")[2] for provider in providers)
            )
            differing = Unknown(
                f"multiple providers with different attribute mappings or conditions: {names}"
            )
            return Trust(issuer, audiences, differing, differing, differing, differing, differing)
        mapping = _mapping(providers[0].get("attributeMapping"))
        condition = _text(providers[0].get("attributeCondition"))

        subjects = _subjects(account.members, mapping)
        conjuncts = _conjuncts(condition)
        if isinstance(conjuncts, Unknown):
            pins: dict[str, MaybeUnknown[bool]] = dict.fromkeys(_NUMERIC_CLAIMS.values(), conjuncts)
            other: MaybeUnknown[tuple[str, ...]] = conjuncts
        else:
            pins, other = self._condition_pins(conjuncts, mapping, subjects)
        environment_pinned: MaybeUnknown[bool]
        if isinstance(subjects, Unknown):
            environment_pinned = subjects
        else:
            environment_pinned = bool(subjects) and all(
                (claims := _subject_claims(subject)) is not None and bool(claims.get("environment"))
                for subject in subjects
            )
        return Trust(
            issuer,
            audiences,
            subjects,
            environment_pinned,
            pins["repository_id_pinned"],
            pins["owner_id_pinned"],
            other,
        )

    def _condition_pins(
        self, conjuncts: Sequence[str], mapping: Mapping[str, Any], subjects: MaybeUnknown[tuple[str, ...]]
    ) -> tuple[dict[str, MaybeUnknown[bool]], tuple[str, ...]]:
        expected = {"repository_id": self._repository_id, "repository_owner_id": self._repository_owner_id}
        pins: dict[str, MaybeUnknown[bool]] = dict.fromkeys(_NUMERIC_CLAIMS.values(), False)
        other: list[str] = []
        for conjunct in conjuncts:
            match = _SIMPLE_EQUALITY.fullmatch(conjunct)
            claim = _claim_of(match, mapping) if match else None
            if match and claim in _NUMERIC_CLAIMS:
                value = match["value"]
                wanted = expected[claim]
                pins[_NUMERIC_CLAIMS[claim]] = value.isdigit() and (wanted is None or value == wanted)
            elif match and claim:
                other.append(f"{claim}:{match['value']}")
            else:
                other.append(conjunct)
        if not isinstance(subjects, Unknown) and subjects:
            for claim, pin in _NUMERIC_CLAIMS.items():
                values = [(_subject_claims(subject) or {}).get(claim) for subject in subjects]
                wanted = expected[claim]
                if all(value and value.isdigit() and (wanted is None or value == wanted) for value in values):
                    pins[pin] = True
        return pins, tuple(other)

    # ---- credentials -----------------------------------------------------

    def get_static_credentials(self, identity: CiIdentity) -> MaybeUnknown[Sequence[StaticCredential]]:
        account = self._account(identity)
        if isinstance(account, Unknown):
            return account
        keys = self._read_list("gcp-service-account-keys-list", service_account=account.email)
        if isinstance(keys, Unknown):
            return keys
        credentials: list[StaticCredential] = []
        for key in keys:
            key_id = _text(key.get("name")).rpartition("/")[2]
            if not key_id:
                return Unknown("gcp-service-account-keys-list output could not be parsed")
            credentials.append(
                StaticCredential(
                    "service account key",
                    key_id,
                    _datetime(key.get("validAfterTime")),
                    Unknown(_UNREAD_KEY_USE),
                )
            )
        return tuple(credentials)

    # ---- permissions -----------------------------------------------------

    def _hierarchy_resources(self) -> frozenset[str]:
        """The project's resource name and those of the supplied folders and organization."""
        return frozenset(
            {
                f"//cloudresourcemanager.googleapis.com/projects/{self._project}",
                *(f"//cloudresourcemanager.googleapis.com/{name}" for name in self._ancestors or {}),
            }
        )

    def _member_covers(self, member: str, account: _Account | None) -> bool | Unknown:
        """Whether a binding member includes ``account``, or with none CI's own pool principals."""
        if account is None:
            pool = _pool_member(member, "")
            return member in _EVERYONE or (pool is not None and self._member_may_be_ci(pool, self._repo))
        if _member_is(member, account):
            return True
        if member.startswith("domain:"):
            return Unknown(f"whether {member} includes {account.email} is not readable")
        if match := _RESOURCE_SET.fullmatch(member):
            if match["type"] not in (None, "ServiceAccount"):
                return False
            if match["kind"] != "projects":
                return f"{match['kind']}/{match['id']}" in (self._ancestors or {})
            if match["id"] == self._project or match["id"] in self._numbers:
                return True
            if match["id"].isdigit() and not self._numbers:
                return Unknown(f"whether {member} names project {self._project} is not known")
            return False
        if member.startswith(("principal://", "principalSet://")) and not (
            "/workloadIdentityPools/" in member or "/workforcePools/" in member
        ):
            return Unknown(f"whether {member} includes {account.email} is not known")
        return False

    def _bindings_for(
        self, account: _Account | None, bucket: str | None = None, *, include_buckets: bool = True
    ) -> list[_Binding] | Unknown:
        """Every read binding that names ``account``, or with none CI's own pool principals.

        Bucket policies are those of every storage target, only ``bucket``'s when given,
        or none with ``include_buckets=False``.
        """
        ancestors = self._ancestors
        if ancestors is None:
            return Unknown(self._unread_ancestors())
        if isinstance(self._project_policy, Unknown):
            return self._project_policy
        buckets = self._bucket_policies(bucket, include_buckets)
        if isinstance(buckets, Unknown):
            return buckets
        malformed = sorted(name for name, policy in buckets.items() if not _is_policy(policy))
        if malformed:
            return Unknown(f"supplied bucket IAM policies could not be parsed: {', '.join(malformed)}")
        sources: list[tuple[str, IamPolicy]] = [
            (f"//cloudresourcemanager.googleapis.com/projects/{self._project}", self._project_policy),
            *(
                (f"//cloudresourcemanager.googleapis.com/{name}", policy)
                for name, policy in sorted(ancestors.items())
            ),
            *(
                (f"//iam.googleapis.com/projects/{self._project}/serviceAccounts/{email}", policy)
                for email, policy in sorted(self._account_policies.items())
            ),
            *(
                (f"//storage.googleapis.com/projects/_/buckets/{bucket}", policy)
                for bucket, policy in sorted(buckets.items())
            ),
        ]
        found: list[_Binding] = []
        groups: list[str] = []
        for resource, policy in sources:
            for binding in _bindings(policy):
                role = _text(binding.get("role"))
                for member in _members(binding):
                    covers = self._member_covers(member, account)
                    if covers is True:
                        found.append(_Binding(role, resource))
                    elif isinstance(covers, Unknown):
                        found.append(_Binding(role, resource, covers.reason))
                    elif account is not None and member.startswith("group:"):
                        groups.append(member)
        if groups:
            return Unknown(
                f"group membership is not readable, and {', '.join(sorted(set(groups)))} hold roles"
            )
        return found

    def _actors(self) -> list[_Actor]:
        """CI's pool principals and every service account they can act as, directly or through another.

        A role on a service account that gives its token, a key or its IAM policy lets the
        holder act as it. Any other role there (``roles/iam.serviceAccountUser``, which needs
        a second permission, or a custom role) only may, and so may whatever is reached from there.
        The first kind, held on the project or above, reaches every account of the project.
        A disabled account is reached only by a role that can enable it.
        """
        actors = {"": _Actor(None)}
        actors.update({account.email: _Actor(account) for account in self._accounts.values()})
        for email, doubt in self._doubtful_accounts.items():
            actors[email] = _Actor(self._all_accounts[email], doubt)
        hierarchy = [policy for _, policy in self._hierarchy_policies()]
        pending = list(actors.values())
        while pending:
            actor = pending.pop(0)
            for email, target in self._all_accounts.items():
                known = actors.get(email)
                if known is not None and not known.doubt:
                    continue
                doubt = self._acts_as(actor, email, hierarchy)
                if doubt is None or (known is not None and doubt):
                    continue
                actors[email] = _Actor(target, doubt)
                pending.append(actors[email])
        return list(actors.values())

    def _acts_as(self, actor: _Actor, email: str, hierarchy: Sequence[IamPolicy]) -> str | None:
        """An empty string when ``actor`` can act as ``email``, a doubt when it may, None when not."""
        possible: str | None = None
        disabled = email in self._disabled_policies
        own = self._disabled_policies[email] if disabled else self._account_policies[email]
        act_as = _ENABLE_ROLES if disabled else _ACT_AS_ROLES
        harmless = _NO_LOGGING_ROLES | _NOT_ENABLING_ROLES if disabled else _NO_LOGGING_ROLES
        if isinstance(own, Unknown):
            possible = f"whether CI can enable {email} is not known, its IAM policy: {own.reason}"
            own = {}
        for policy in (own, *hierarchy):
            for binding in _bindings(policy):
                role = _text(binding.get("role"))
                if role not in act_as and (policy is not own or role in harmless):
                    continue
                for member in _members(binding):
                    covers = self._member_covers(member, actor.account)
                    if disabled and policy is own and member.startswith("group:"):
                        covers = Unknown(
                            f"group membership is not readable, and {member} holds {role} on {email}"
                        )
                    if covers is False:
                        continue
                    if isinstance(covers, Unknown):
                        possible = possible or covers.reason
                    elif actor.doubt:
                        possible = possible or actor.doubt
                    elif role in act_as:
                        return ""
                    else:
                        possible = possible or f"{role} on {email} may let CI act as it"
        return possible

    def get_permissions(self, identity: CiIdentity) -> MaybeUnknown[Permissions]:
        account = self._account(identity)
        if isinstance(account, Unknown):
            return account
        bindings = self._bindings_for(account)
        if isinstance(bindings, Unknown):
            return Permissions(bindings, Unknown(_UNREAD_DENIES), bindings)
        # What the pool principals hold themselves is CI's too, whichever account a job uses.
        direct = self._bindings_for(None)
        if not isinstance(direct, Unknown):
            bindings += [b for b in direct if b.role not in _IMPERSONATION_ROLES or b.role == "roles/owner"]
        certain = [binding for binding in bindings if not binding.doubt]
        doubts = [
            binding.doubt
            for binding in bindings
            if binding.doubt
            and (
                binding.role in _BASIC_WRITE_ROLES
                or _ADMIN_ROLE.fullmatch(binding.role)
                or not binding.role.startswith("roles/")
            )
        ]
        grants = tuple(dict.fromkeys(Grant(b.role, (b.resource,), "Allow") for b in certain))
        roles = {binding.role for binding in certain}
        wildcard_write: MaybeUnknown[bool]
        if any(role in _BASIC_WRITE_ROLES or _ADMIN_ROLE.fullmatch(role) for role in roles):
            wildcard_write = True
        elif custom := sorted(role for role in roles if not role.startswith("roles/")):
            wildcard_write = Unknown(f"custom role permissions are not readable: {', '.join(custom)}")
        elif doubts:
            wildcard_write = Unknown(doubts[0])
        else:
            wildcard_write = False
        return Permissions(grants, Unknown(_UNREAD_DENIES), wildcard_write)

    # ---- session ---------------------------------------------------------

    def get_session_limit(self, identity: CiIdentity) -> MaybeUnknown[SessionLimit]:
        account = self._account(identity)
        if isinstance(account, Unknown):
            return account
        extended = self._lifetime_extended(account.email)
        if isinstance(extended, Unknown):
            return extended
        if extended:
            return SessionLimit(EXTENDED_TOKEN_LIFETIME_SECONDS, f"{_LIFETIME_CONSTRAINT} lists the account")
        return SessionLimit(
            DEFAULT_TOKEN_LIFETIME_SECONDS,
            f"default access token cap; {_LIFETIME_CONSTRAINT} does not list the account",
        )

    def last_used(self, identity: CiIdentity) -> ProviderOptional[datetime]:
        account = self._account(identity)
        if isinstance(account, Unknown):
            return account
        return Unknown(_UNREAD_SA_USE)

    # ---- audit logging ---------------------------------------------------

    def get_audit_logging(self, publishing_targets: Sequence[str]) -> MaybeUnknown[AuditLogging]:
        """Normalize the project's log routing and its effective audit configuration.

        H-CL-13: Admin Activity and System Event logs always reach the
        ``_Required`` bucket; they fail only when the ``_Required`` sink is
        disabled or an exclusion names them. Google Cloud has no log-integrity
        feature, so ``log_validation`` is ``None``.
        H-CL-14: ``DATA_READ`` and ``DATA_WRITE`` for Secret Manager and Cloud
        KMS, and ``DATA_WRITE`` for Cloud Storage, from the ``auditConfigs`` of
        the project and every ancestor (``allServices`` counts); a CI identity
        among the ``exemptedMembers`` fails the field. The logs must also reach
        a sink.
        H-CL-15: a sink routes every Data Access log to a locked log bucket with
        a retention; the ``_Required`` bucket's fixed retention bounds the
        combined retention. Destinations combine all-of across log classes and
        any-of across copies of one class. When no local bucket qualifies, a
        sink delivering to another project makes the destination facts Unknown
        naming that project; ``owner_outside_scope`` stays None, so the
        project's own facts are still decided here.
        Folder and organization sinks are invisible from the project, so with
        an ancestor a destination fact that is not true locally is Unknown
        naming the ancestors, never false.
        CI permissions on the project's sinks, buckets, exclusions or IAM policy
        act inside the selected scope and are always listed.
        """
        reads: dict[str, list[Mapping[str, Any]] | Unknown] = {}
        for operation in _AUDIT_READS:
            if operation == "gcp-projects-get-ancestors-iam-policy":
                response = self._read_ancestors_response()
            else:
                response = self._read(operation)
            if isinstance(response, Mapping) and response.get("nextPageToken"):
                # gcloud pages through every list itself; a page token means the list is partial.
                return Unknown(f"{operation}: paginated Google Cloud response was incomplete")
            if isinstance(response, Unknown):
                reads[operation] = Unknown(f"{operation}: {response.reason}")
                continue
            if not _audit_list_parses(operation, response):
                return Unknown(f"{operation} output could not be parsed")
            reads[operation] = response

        sinks = reads["gcp-logging-sinks-list"]
        buckets = reads["gcp-logging-buckets-list"]
        legacy = reads["gcp-logging-exclusions-list"]
        hierarchy = reads["gcp-projects-get-ancestors-iam-policy"]
        ancestors: MaybeUnknown[tuple[str, ...]] = (
            hierarchy
            if isinstance(hierarchy, Unknown)
            else tuple(
                f"{_text(item.get('type'))}s/{_text(item.get('id'))}"
                for item in hierarchy
                if item.get("type") in ("folder", "organization")
            )
        )
        if isinstance(sinks, Unknown):
            routing = _Routing.unreadable(sinks)
        elif isinstance(buckets, Unknown):
            routing = _Routing.unreadable(buckets)
        elif isinstance(legacy, Unknown):
            routing = _Routing.unreadable(legacy)
        else:
            routing = self._routing(sinks, buckets, legacy, ancestors)

        ci_members = self._ci_members()

        def logged(service: str, log_type: str) -> bool | Unknown:
            if isinstance(hierarchy, Unknown):
                return hierarchy
            policies = [_mapping(item.get("policy")) for item in hierarchy]
            return _audit_config(policies, service, log_type, ci_members)

        reads_logged = _all_of(
            (*(logged(service, "DATA_READ") for service in _SECRET_AND_KEY_SERVICES), routing.routed)
        )
        writes_logged = _all_of(
            (*(logged(service, "DATA_WRITE") for service in _SECRET_AND_KEY_SERVICES), routing.routed)
        )
        targets = [
            target.strip() for target in publishing_targets if isinstance(target, str) and target.strip()
        ]
        foreign = [target for target in targets if not target.startswith("gs://")]
        publishing: bool | Unknown = (
            Unknown(f"publishing targets outside Cloud Storage: {', '.join(foreign)}")
            if foreign
            else _all_of((logged(_STORAGE_SERVICE, "DATA_WRITE"), routing.routed))
        )
        return AuditLogging(
            management_all_regions=routing.management,
            log_validation=None,
            secret_and_key_reads_logged=reads_logged,
            secret_and_key_writes_logged=writes_logged,
            publishing_writes_logged=publishing,
            destination_immutable=routing.immutable,
            retention_days=routing.retention,
            retention_locked=routing.locked,
            ci_disabling_permissions=self._ci_logging_permissions(),
            owner_outside_scope=routing.owner,
        )

    def _routing(
        self,
        sinks: Sequence[Mapping[str, Any]],
        buckets: Sequence[Mapping[str, Any]],
        legacy: Sequence[Mapping[str, Any]],
        ancestors: MaybeUnknown[tuple[str, ...]],
    ) -> _Routing:
        projects = self._project_names()
        management = _admin_logs_kept(sinks, projects)
        by_name = {_text(bucket.get("name")): bucket for bucket in buckets}
        carried: list[tuple[bool | Unknown, _Destination]] = []
        for sink in sinks:
            if sink.get("disabled") is True:
                continue
            exclusions = list(_items(sink, "exclusions"))
            if _text(sink.get("name")) == _DEFAULT_SINK:
                # Legacy project-level exclusions apply only to the _Default sink.
                exclusions += legacy
            carry = _all_of(
                (
                    _admits_data_access(_text(sink.get("filter")), projects),
                    *(
                        _not(_exclusion_drops_data_access(_text(exclusion.get("filter")), projects))
                        for exclusion in exclusions
                        if exclusion.get("disabled") is not True
                    ),
                )
            )
            if carry is not False:
                carried.append((carry, self._destination(_text(sink.get("destination")), by_name)))
        routed = _any_of(carry for carry, _ in carried)

        # Destinations combine all-of across log classes (the _Required bucket for the
        # admin logs, a locked bucket for the Data Access logs) and any-of across copies
        # of one class: one locked copy of the Data Access logs suffices, because the
        # _Default sink always keeps a second, mutable copy that does not weaken it.
        qualifying = [
            destination
            for carry, destination in carried
            if _all_of((carry, destination.qualifies)) is True and isinstance(destination.retention, int)
        ]
        if qualifying:
            days = max(
                destination.retention for destination in qualifying if isinstance(destination.retention, int)
            )
            return _Routing(management, routed, True, True, min(days, _REQUIRED_RETENTION_DAYS), None)
        data = _any_of(_all_of((carry, destination.qualifies)) for carry, destination in carried)

        # A copy in another project is managed there, but the project's own facts
        # (H-CL-13, H-CL-14, in-scope CI permissions) stay decidable here, so only the
        # destination facts defer to that owner; owner_outside_scope stays None.
        owners = _unique(destination.owner for _, destination in carried if destination.owner)
        if owners:
            central = Unknown(f"Data Access logs are routed to {', '.join(owners)}; confirm with its owner")
            return _Routing(management, routed, central, central, central, None)
        if isinstance(ancestors, Unknown) or ancestors:
            # Folder and organization sinks are not in the project's sink list. Even a
            # readable False (an unlocked local bucket) becomes this Unknown: an
            # aggregated sink may keep a locked copy, which these reads cannot see.
            # An aggregated sink with interceptChildren can also stop logs reaching the
            # project's own sinks at all; these reads cannot see that either.
            settle = "a locked log bucket fed by a project sink that carries the Data Access logs settles it locally"
            central = Unknown(
                f"Data Access logs may be routed by a folder or organization sink ({ancestors.reason}); {settle}"
                if isinstance(ancestors, Unknown)
                else f"Data Access logs may be routed by an aggregated sink of {', '.join(ancestors)}; "
                f"confirm with its owner, or {settle}"
            )
            return _Routing(
                management, routed if routed is True else central, central, central, central, None
            )
        if not carried:
            return _Routing(
                management, routed, False, False, Unknown("no sink routes the Data Access logs"), None
            )
        retentions = [destination.retention for carry, destination in carried if carry is True]
        retention: int | Unknown = next(
            (value for value in retentions if isinstance(value, Unknown)),
            Unknown("no sink is known to route the Data Access logs"),
        )
        if retentions and all(isinstance(value, int) for value in retentions):
            retention = min(
                min(value for value in retentions if isinstance(value, int)), _REQUIRED_RETENTION_DAYS
            )
        return _Routing(management, routed, data, data, retention, None)

    def _destination(self, destination: str, buckets: Mapping[str, Mapping[str, Any]]) -> _Destination:
        """Whether a sink destination is a locked log bucket with a retention, in this project."""
        projects = self._project_names()
        if match := _LOG_BUCKET_DESTINATION.fullmatch(destination):
            project = match["project"]
            # A destination may name this project by its number; the bucket list names it by ID.
            local_name = f"projects/{self._project}" + match["bucket"].removeprefix(f"projects/{project}")
            bucket = buckets.get(match["bucket"]) or (
                buckets.get(local_name) if project in projects else None
            )
            if bucket is None:
                if project not in projects and not project.isdigit():
                    owner = f"projects/{project}"
                    elsewhere = Unknown(f"the log bucket {match['bucket']} is in {owner}")
                    return _Destination(elsewhere, elsewhere, owner)
                missing = Unknown(f"the log bucket {match['bucket']} is not listed")
                return _Destination(missing, missing)
            days = bucket.get("retentionDays")
            retention: int | Unknown = (
                days
                if type(days) is int and days > 0
                else Unknown(f"the log bucket {match['bucket']} reports no retention")
            )
            locked = (
                bucket.get("locked") is True
                and bucket.get("lifecycleState", "ACTIVE") == "ACTIVE"
                and isinstance(retention, int)
            )
            return _Destination(locked, retention)
        if (
            (match := _PROJECT_DESTINATION.fullmatch(destination))
            and match["project"] not in projects
            and not match["project"].isdigit()
        ):
            owner = f"projects/{match['project']}"
            elsewhere = Unknown(f"the sink routes to {owner}")
            return _Destination(elsewhere, elsewhere, owner)
        if _BIGQUERY_DESTINATION.fullmatch(destination):
            return _Destination(
                False, Unknown(f"the BigQuery destination {destination} has no locked retention")
            )
        unread = Unknown(f"the sink destination {destination} is not a log bucket, and its lock is not read")
        return _Destination(unread, unread)

    def _project_names(self) -> frozenset[str]:
        """This project's ID, and its number as named by the workload identity pools it holds."""
        return frozenset({self._project, *(number for number, _ in self._providers)})

    def _ci_members(self) -> frozenset[str] | Unknown:
        if self._discovery is None:
            return Unknown("identity discovery has not run")
        if isinstance(self._discovery, Unknown):
            return self._discovery
        if not self._accounts:
            return Unknown("no CI identities were discovered")
        return frozenset(
            f"serviceAccount:{email}"
            for email in (
                *(account.email for account in self._accounts.values()),
                *(
                    name if "@" in name else f"{name}@{self._project}.iam.gserviceaccount.com"
                    for name in self._configured_identities
                ),
            )
        )

    def _ci_logging_permissions(self) -> tuple[str, ...] | Unknown:
        """Permissions to disable, narrow or redirect the project's logging that CI holds or can take."""
        if self._discovery is None:
            return Unknown("identity discovery has not run")
        if isinstance(self._discovery, Unknown):
            return self._discovery
        hierarchy = self._hierarchy_resources()
        found: set[str] = set()
        through: list[str] = []
        unlisted: list[str] = []
        unknown: Unknown | None = None
        discovered = [account.email for account in self._accounts.values()]
        for actor in self._actors():
            # Bucket bindings grant nothing on the project's logging, so they are not read.
            bindings = self._bindings_for(actor.account, include_buckets=False)
            if isinstance(bindings, Unknown):
                unknown = unknown or bindings
                continue
            for binding in bindings:
                role, doubt = binding.role, actor.doubt or binding.doubt
                # A role on a service account counts through the account it lets CI act as.
                if binding.resource not in hierarchy or role in _NO_LOGGING_ROLES:
                    continue
                if role in _LOG_DISABLING_ROLES and not doubt:
                    found.update(_LOG_DISABLING_ROLES[role])
                    if actor.account is not None and actor.account.email not in discovered:
                        through.append(f"acting as {actor.account.email}")
                elif role in _LOG_DISABLING_ROLES:
                    unknown = unknown or Unknown(
                        f"{role} can change the logging, and CI may hold it: {doubt}"
                    )
                elif actor.account is not None or role not in _IMPERSONATION_ROLES:
                    # A pool principal that may impersonate on the project makes every account
                    # a CI identity, judged by its own roles.
                    holder = actor.account.email if actor.account is not None else "the identity pool"
                    resource = binding.resource.partition(".googleapis.com/")[2]
                    unlisted.append(f"{role}, which {holder} holds on {resource}")
        if found:
            listed = (permission for permission in _LOG_DISABLING_PERMISSIONS if permission in found)
            return (*listed, *_unique(through))
        if unlisted and unknown is None:
            return Unknown(
                f"CI holds or may act as an account with a role this audit does not know: "
                f"{'; '.join(_unique(unlisted))}. Check that none of these roles includes a create, update "
                f"or delete permission of {', '.join(_LOG_CONFIG_WRITES)}, or {_SET_IAM_POLICY}"
            )
        return unknown or ()

    # ---- storage ---------------------------------------------------------

    def get_storage_protection(self, target: str) -> MaybeUnknown[StorageProtection]:
        if not target.startswith("gs://"):
            return Unknown(f"{target} is not a Cloud Storage target")
        bucket = target.removeprefix("gs://").split("/", 1)[0]
        response = self._read("gcp-storage-bucket-describe", gcs_bucket=bucket)
        if not isinstance(response, (Mapping, Unknown)):
            response = Unknown("gcp-storage-bucket-describe output could not be parsed")
        versioning: ProviderOptional[bool]
        retention_days: ProviderOptional[int | Unbounded]
        delete_protection: ProviderOptional[bool]
        if isinstance(response, Unknown):
            versioning = _field_unknown("storage.versioning", response)
            retention_days = _field_unknown("storage.retention", response)
            delete_protection = _field_unknown("storage.delete_protection", response)
        else:
            versioning = _versioning(response)
            lock_days = _seconds_to_days(_retention_policy(response).get("retentionPeriod"))
            soft_delete_days = _seconds_to_days(_soft_delete(response).get("retentionDurationSeconds"))
            delete_protection = bool(lock_days) or bool(soft_delete_days)
            if versioning is True:
                noncurrent_days = _lifecycle_noncurrent_delete_days(response)
                retention_days = UNBOUNDED if noncurrent_days is None else noncurrent_days
            elif versioning is False:
                retention_days = soft_delete_days
            else:
                retention_days = Unknown("storage versioning is not reported")
            if lock_days and isinstance(retention_days, int):
                retention_days = max(retention_days, lock_days)
        can_delete = self._capability(bucket, _DELETE_VERSION_ROLES)
        can_change = self._capability(bucket, _CHANGE_PROTECTION_ROLES)
        # Cloud Storage lifecycle rules carry no name or ID that could name their owner.
        return StorageProtection(versioning, retention_days, delete_protection, can_delete, can_change, None)

    def _capability(self, bucket: str, roles: frozenset[str]) -> MaybeUnknown[bool]:
        """True on any read grant; False only when every policy that could grant was read."""
        if self._discovery is None:
            return Unknown("identity discovery has not run")
        if isinstance(self._discovery, Unknown):
            return self._discovery
        read_gap: Unknown | None = None
        if self._buckets is None:
            read = self._bucket_read(bucket)
            read_gap = read if isinstance(read, Unknown) else None
        bucket_resource = f"//storage.googleapis.com/projects/_/buckets/{bucket}"
        hierarchy = self._hierarchy_resources()
        gaps: list[str] = []
        for actor in self._actors():
            bindings = self._bindings_for(actor.account, bucket)
            if isinstance(bindings, Unknown):
                gaps.append(bindings.reason)
                continue
            for binding in bindings:
                role, doubt = binding.role, actor.doubt or binding.doubt
                # Project, folder and organization grants reach every bucket below them.
                if binding.resource != bucket_resource and binding.resource not in hierarchy:
                    continue
                if role in roles and not doubt:
                    return True
                if role in roles:
                    gaps.append(doubt)
                elif not role.startswith("roles/"):
                    gaps.append(f"custom role {role} is not readable")
                elif _SET_IAM_POLICY in _LOG_DISABLING_ROLES.get(role, ()):
                    gaps.append(f"{role} lets CI grant itself other roles")
        if not self._accounts:
            return Unknown("no CI identities were discovered")
        if read_gap is not None:
            gaps.append(f"IAM policy of bucket {bucket} could not be read: {read_gap.reason}")
        elif self._buckets is not None and bucket not in self._buckets:
            gaps.append(f"the IAM policy of bucket {bucket} was not supplied in bucket_policies")
        if gaps:
            return Unknown("; ".join(dict.fromkeys(gaps)))
        return False


# ---- audit logging helpers -----------------------------------------------


@dataclass(frozen=True)
class _Destination:
    """One sink destination: whether it is a locked log bucket with a retention, and its outside owner."""

    qualifies: bool | Unknown
    retention: int | Unknown
    owner: str | None = None


@dataclass(frozen=True)
class _Routing:
    """What the project's sinks show for H-CL-13 and the H-CL-15 destination."""

    management: bool | Unknown
    routed: bool | Unknown
    immutable: bool | Unknown
    locked: bool | Unknown
    retention: int | Unknown
    owner: str | None

    @classmethod
    def unreadable(cls, reason: Unknown) -> _Routing:
        return cls(reason, reason, reason, reason, reason, None)


def _all_of(values: Iterable[bool | Unknown]) -> bool | Unknown:
    """False if any value is False, else the first Unknown, else True."""
    unknown: Unknown | None = None
    for value in values:
        if value is False:
            return False
        if isinstance(value, Unknown):
            unknown = unknown or value
    return unknown or True


def _any_of(values: Iterable[bool | Unknown]) -> bool | Unknown:
    """True if any value is True, else the first Unknown, else False."""
    unknown: Unknown | None = None
    for value in values:
        if value is True:
            return True
        if isinstance(value, Unknown):
            unknown = unknown or value
    return unknown or False


def _not(value: bool | Unknown) -> bool | Unknown:
    return value if isinstance(value, Unknown) else not value


def _items(value: Mapping[str, Any], key: str) -> tuple[Mapping[str, Any], ...]:
    items = value.get(key)
    return tuple(item for item in items if isinstance(item, Mapping)) if isinstance(items, list) else ()


def _strings(value: object) -> tuple[str, ...]:
    return tuple(item for item in value if isinstance(item, str)) if isinstance(value, list) else ()


def _unique(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value))


def _audit_list_parses(operation: str, response: object) -> bool:
    """A list of the documented resources, each with the fields the adapter relies on."""
    if not isinstance(response, list) or not all(isinstance(item, Mapping) for item in response):
        return False
    items: list[Mapping[str, Any]] = [item for item in response if isinstance(item, Mapping)]
    if operation == "gcp-logging-sinks-list":
        return all(
            _text(item.get("name"))
            and _text(item.get("destination"))
            and isinstance(item.get("exclusions", []), list)
            for item in items
        )
    if operation == "gcp-logging-buckets-list":
        return all(_text(item.get("name")) for item in items)
    if operation == "gcp-logging-exclusions-list":
        return all(_text(item.get("filter")) for item in items)
    # The ancestors read starts with the project itself; without it its own audit config is missing.
    return any(item.get("type") == "project" for item in items) and all(
        _text(item.get("id"))
        and _text(item.get("type"))
        and _is_policy(item.get("policy"))
        and isinstance(_mapping(item.get("policy")).get("auditConfigs", []), list)
        for item in items
    )


def _names_log(reference: re.Match[str], log: str, projects: frozenset[str]) -> bool | Unknown:
    """Whether one log reference selects this project's log ``log``.

    Comparisons ignore case, ``:`` is a substring match on the full log name,
    and a ``logName`` holds the URL-encoded log ID while ``LOG_ID`` takes the
    plain one: https://cloud.google.com/logging/docs/view/logging-query-language
    ``LOG_ID`` names the log in the project the filter runs in. A ``logName``
    that names another project by ID selects nothing here. The answer serves
    both sink filters, where a match keeps the logs, and exclusions, where it
    drops them, so whatever is not certain is Unknown: the other encoding, an
    escape, a project number the comparison rests on, an incomplete name.
    """
    plain = log.casefold()
    encoded = plain.replace("/", "%2f")
    value = (reference["log_id"] or reference["name"]).casefold()
    if "\\" in value:
        return Unknown(f"escapes in {value} are not evaluated")
    decoded = value.replace("%2f", "/")
    if reference["log_id"] is not None:
        if value != plain and decoded == plain:
            return Unknown(f"LOG_ID takes a log ID that is not URL-encoded, not {value}")
        return value == plain
    known = {project.casefold() for project in projects}
    if reference["op"] == ":":
        # The log name spells the project by its ID; a match that needs a number is not certain.
        if any(value in f"projects/{name}/logs/{encoded}" for name in known if not name.isdigit()):
            return True
        if any(decoded in f"projects/{name}/logs/{plain}" for name in known):
            return Unknown(f"logName:{value} may name the {log} log of this project")
        number = re.fullmatch(r"(?P<before>\D*)\d+(?P<after>.*)", decoded)
        if number and "projects/".endswith(number["before"]) and f"/logs/{plain}".startswith(number["after"]):
            return Unknown(f"the number in logName:{value} may be this project's number")
        return False
    qualified = re.fullmatch(r"projects/(?P<project>[^/]+)(?P<rest>/.*)", value)
    if not qualified:
        # An exact comparison needs the full name.
        if decoded.endswith(f"/logs/{plain}"):
            return Unknown(f"logName={value} does not name a project's log")
        return False
    if qualified["rest"].replace("%2f", "/") != f"/logs/{plain}":
        return False
    if qualified["project"] not in known:
        if qualified["project"].isdigit():
            return Unknown(f"projects/{qualified['project']} may be this project's number")
        return False
    if qualified["rest"] != f"/logs/{encoded}":
        return Unknown(f"logName={value} is not URL-encoded")
    return True


def _references(query: str) -> list[re.Match[str]] | None:
    """The log references of a query that only joins them with one kind of AND or OR."""
    parts = re.split(r"\s+(AND|OR)\s+", query.strip())
    if len(set(parts[1::2])) > 1:
        return None
    references = [_LOG_REF.fullmatch(part.strip()) for part in parts[0::2]]
    if any(reference is None for reference in references):
        return None
    return [reference for reference in references if reference is not None]


def _joined_by(query: str, operator: str) -> bool:
    return all(part == operator for part in re.split(r"\s+(AND|OR)\s+", query.strip())[1::2])


def _admits_data_access(query: str, projects: frozenset[str]) -> bool | Unknown:
    """Whether a sink filter selects every Data Access audit log of this project."""
    if not query.strip():
        return True
    references = _references(query)
    if references is not None:
        names = [_names_log(reference, _DATA_ACCESS_LOG, projects) for reference in references]
        if _joined_by(query, "OR") and not any(reference["neg"] for reference in references):
            return _any_of(names)
        if _joined_by(query, "AND") and all(reference["neg"] for reference in references):
            return _not(_any_of(names))
    return Unknown(f"the sink filter {query!r} is not one the adapter evaluates")


def _exclusion_drops_data_access(query: str, projects: frozenset[str]) -> bool | Unknown:
    """Whether an exclusion filter drops Data Access audit logs of this project.

    Only a bare OR of positive log references is decided either way; a
    conjunction that requires another log drops none of them. Anything else,
    including a Data Access reference narrowed by other conditions, is Unknown.
    """
    if not query.strip():
        return True
    references = _references(query)
    if references is not None:
        names = [_names_log(reference, _DATA_ACCESS_LOG, projects) for reference in references]
        if _joined_by(query, "OR") and not any(reference["neg"] for reference in references):
            return _any_of(names)
        if _joined_by(query, "AND") and any(
            not reference["neg"] and name is False for reference, name in zip(references, names, strict=True)
        ):
            return False
    return Unknown(f"the exclusion filter {query!r} may drop Data Access logs")


def _admin_logs_kept(sinks: Sequence[Mapping[str, Any]], projects: frozenset[str]) -> bool | Unknown:
    """The _Required sink is listed and enabled, and none of its own exclusions names the admin logs.

    Legacy project-level exclusions apply only to the _Default sink, never to _Required.
    """
    required = next((sink for sink in sinks if _text(sink.get("name")) == _REQUIRED_SINK), None)
    if required is None:
        return Unknown("the _Required sink is not listed")
    if required.get("disabled") is True:
        return False
    return _not(
        _any_of(
            _names_log(reference, log, projects)
            for exclusion in _items(required, "exclusions")
            if exclusion.get("disabled") is not True
            for reference in _LOG_REF.finditer(_text(exclusion.get("filter")))
            if not reference["neg"]
            for log in _ADMIN_LOGS
        )
    )


def _audit_config(
    policies: Sequence[Mapping[str, Any]], service: str, log_type: str, ci_members: frozenset[str] | Unknown
) -> bool | Unknown:
    """Whether the effective audit configuration logs ``log_type`` for ``service`` and exempts no CI identity."""
    enabled = False
    unknown: Unknown | None = None
    for policy in policies:
        for config in _items(policy, "auditConfigs"):
            if _text(config.get("service")) not in (service, _ALL_SERVICES):
                continue
            for log_config in _items(config, "auditLogConfigs"):
                if _text(log_config.get("logType")) != log_type:
                    continue
                enabled = True
                for member in _strings(log_config.get("exemptedMembers")):
                    if isinstance(ci_members, Unknown):
                        unknown = unknown or Unknown(
                            f"exemptions from {log_type} logging of {service} cannot be checked: {ci_members.reason}"
                        )
                    elif member in ci_members:
                        return False
                    elif member.startswith(("group:", "principal://", "principalSet://")):
                        unknown = unknown or Unknown(
                            f"{member} is exempted from {log_type} logging of {service}, "
                            "and whether it covers a CI identity is not readable"
                        )
    if not enabled:
        return False
    return unknown or True


# ---- helpers -------------------------------------------------------------


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _active(resource: Mapping[str, Any]) -> bool:
    return resource.get("state", "ACTIVE") == "ACTIVE" and resource.get("disabled") is not True


def _issuer(provider: Mapping[str, Any]) -> str:
    if oidc := _mapping(provider.get("oidc")):
        return _text(oidc.get("issuerUri")) or "an OIDC provider without an issuer"
    if aws := _mapping(provider.get("aws")):
        return f"aws:{_text(aws.get('accountId'))}"
    if provider.get("saml"):
        return "saml"
    return "an unrecognized provider type"


def _audiences(provider: Mapping[str, Any]) -> tuple[str, ...]:
    """The allowed audiences; when empty, Google accepts the provider's full resource name."""
    allowed = _mapping(provider.get("oidc")).get("allowedAudiences")
    if isinstance(allowed, list) and allowed:
        return tuple(_text(audience) for audience in allowed)
    name = _text(provider.get("name"))
    return (f"//iam.googleapis.com/{name}", f"https://iam.googleapis.com/{name}")


_NOT_READ: Any = object()


def _ancestor_policies(response: object) -> Mapping[str, IamPolicy] | Unknown:
    """The folder and organization policies of ``get-ancestors-iam-policy``, keyed ``folders/<id>`` / ``organizations/<id>``."""
    operation = "gcp-projects-get-ancestors-iam-policy"
    if isinstance(response, Unknown):
        return Unknown(f"{operation}: {response.reason}")
    if not isinstance(response, list) or not all(isinstance(item, Mapping) for item in response):
        return Unknown(f"{operation} output could not be parsed")
    policies: dict[str, IamPolicy] = {}
    for item in response:
        kind, identifier = item.get("type"), item.get("id")
        if kind == "project":
            continue
        if kind not in ("folder", "organization"):
            return Unknown(f"{operation} output could not be parsed")
        policy = item.get("policy")
        if not isinstance(identifier, str) or not identifier or not _is_policy(policy):
            return Unknown(f"{operation} output could not be parsed")
        policies[f"{kind}s/{identifier}"] = policy  # type: ignore[assignment]
    return policies


@dataclass(frozen=True)
class _LifetimePolicy:
    """The effective list policy of the lifetime-extension constraint, which names service account emails.

    A deny-only list policy and an empty ``listPolicy: {}`` are Unknown, not False or True:
    what they leave allowed is ambiguous, so they are never guessed.
    """

    allow_all: bool = False
    allowed: frozenset[str] = frozenset()
    denied: frozenset[str] = frozenset()

    def extends(self, email: str) -> bool | Unknown:
        if email in self.denied:
            return False
        if self.allow_all or email in self.allowed:
            return True
        if self.denied and not self.allowed:
            # A deny list alone does not say what is allowed otherwise.
            return Unknown(
                f"{_LIFETIME_CONSTRAINT} only denies other accounts, which does not say whether it lists {email}"
            )
        return False


def _lifetime_policy(response: object) -> _LifetimePolicy | Unknown:
    """Parse the legacy ``resource-manager org-policies describe --effective`` output.

    Recognised: a list policy (``allowedValues`` / ``deniedValues`` of service
    account emails, ``allValues`` ``ALLOW`` or ``DENY``) and an unset policy
    (no ``listPolicy`` / ``booleanPolicy``, or ``restoreDefault``), whose
    default is no extension. Anything else, a boolean policy or an empty list
    policy included, is Unknown.
    """
    operation = "gcp-org-policy-describe-lifetime-extension"
    unrecognised = Unknown(f"{operation} output has a shape this adapter does not recognise")
    if not isinstance(response, Mapping):
        return Unknown(f"{operation} output could not be parsed")
    constraint = response.get("constraint")
    if constraint is not None and constraint != _LIFETIME_CONSTRAINT:
        return unrecognised
    if "booleanPolicy" in response:
        return unrecognised
    listing = response.get("listPolicy")
    if listing is None:
        if constraint is None and not response:
            return unrecognised
        if "restoreDefault" in response or constraint is not None:
            return _LifetimePolicy()
        return unrecognised
    if not isinstance(listing, Mapping):
        return unrecognised
    all_values = listing.get("allValues")
    values: dict[str, frozenset[str]] = {}
    for key in ("allowedValues", "deniedValues"):
        raw = listing.get(key, [])
        if not isinstance(raw, list) or not all(isinstance(entry, str) for entry in raw):
            return unrecognised
        values[key] = frozenset(entry.removeprefix("serviceAccount:") for entry in raw)
    if all_values == "ALLOW":
        return _LifetimePolicy(allow_all=True)
    if all_values == "DENY":
        return _LifetimePolicy()
    if all_values not in (None, "ALL_VALUES_UNSPECIFIED"):
        return unrecognised
    if not values["allowedValues"] and not values["deniedValues"]:
        return unrecognised
    return _LifetimePolicy(allowed=values["allowedValues"], denied=values["deniedValues"])


def _is_policy(value: object) -> bool:
    return isinstance(value, Mapping) and isinstance(value.get("bindings", []), list)


def _bindings(policy: IamPolicy) -> Iterable[Mapping[str, Any]]:
    return (binding for binding in policy.get("bindings", []) if isinstance(binding, Mapping))


def _members(binding: Mapping[str, Any]) -> Iterable[str]:
    members = binding.get("members")
    return (member for member in members if isinstance(member, str)) if isinstance(members, list) else ()


def _member_is(member: str, account: _Account) -> bool:
    """Match a binding member to an account by email, or by unique ID for a ``deleted:`` entry."""
    if member in _EVERYONE:
        return True
    if member == f"serviceAccount:{account.email}":
        return True
    prefix = f"deleted:serviceAccount:{account.email}?uid="
    return bool(account.unique_id) and member == f"{prefix}{account.unique_id}"


def _pool_member(member: str, scope: str) -> _PoolMember | None:
    match = _POOL_MEMBER.fullmatch(member)
    if not match:
        return None
    rest = match["rest"]
    if match["kind"] == "principal" and not rest.startswith("subject/"):
        return None
    return _PoolMember(member, match["number"], match["pool"], rest, scope)


def _impersonators(policy: IamPolicy, scope: str) -> list[_PoolMember]:
    """Pool principals bound to a role that can impersonate (custom roles conservatively included)."""
    found: list[_PoolMember] = []
    for binding in _bindings(policy):
        role = _text(binding.get("role"))
        if role not in _IMPERSONATION_ROLES and role.startswith("roles/"):
            continue
        found.extend(member for item in _members(binding) if (member := _pool_member(item, scope)))
    return found


def _direct_pool_grants(policy: IamPolicy) -> list[str]:
    """Roles granted to pool principals other than impersonation (direct resource access)."""
    found: list[str] = []
    for binding in _bindings(policy):
        role = _text(binding.get("role"))
        if role in _IMPERSONATION_ROLES or not role.startswith("roles/"):
            continue
        found.extend(f"{role} to {item}" for item in _members(binding) if _pool_member(item, ""))
    return found


def _claim_of(match: re.Match[str], mapping: Mapping[str, Any]) -> str | None:
    """The GitHub claim an ``assertion.x`` or mapped ``attribute.x`` comparison reads."""
    if match["source"] == "assertion":
        return match["claim"]
    source = _ASSERTION.fullmatch(_text(mapping.get(f"attribute.{match['claim']}")).strip())
    return source["claim"] if source else None


def _subjects(members: Sequence[_PoolMember], mapping: Mapping[str, Any]) -> MaybeUnknown[tuple[str, ...]]:
    """GitHub ``sub`` values the members accept; broader sets become wildcard subjects."""
    subjects: list[str] = []
    for member in members:
        kind, _, value = member.rest.partition("/")
        if kind == "subject":
            source = _text(mapping.get("google.subject")).strip()
            if source != "assertion.sub":
                return Unknown(f"google.subject maps from {source or 'nothing'}, not assertion.sub")
            subjects.append(value)
        elif kind.startswith("attribute."):
            source = _ASSERTION.fullmatch(_text(mapping.get(kind)).strip())
            if not source:
                return Unknown(f"{kind} is not mapped from a single GitHub claim")
            claim = source["claim"]
            subjects.append(value if claim == "sub" else f"{claim}:{value}:*")
        elif kind == "group":
            subjects.append(f"group:{value}:*")
        else:
            subjects.append("*")
    return tuple(dict.fromkeys(subjects))


def _conjuncts(condition: str) -> MaybeUnknown[tuple[str, ...]]:
    """Split a CEL condition joined only by ``&&``; anything else is not evaluated."""
    condition = condition.strip()
    if not condition:
        return ()
    if re.search(r"\|\||![^=]|\?|\bin\b", condition):
        return Unknown("attribute condition uses operators the adapter does not evaluate")
    parts = [part.strip() for part in condition.split("&&")]
    parts = [part[1:-1].strip() if part.startswith("(") and part.endswith(")") else part for part in parts]
    if any(not part or "(" in part or ")" in part for part in parts):
        return Unknown("attribute condition uses operators the adapter does not evaluate")
    return tuple(parts)


def _field_unknown(name: str, unknown: Unknown) -> Unknown:
    return Unknown(f"{name} {unknown.reason}")


def _versioning(bucket: Mapping[str, Any]) -> bool | None:
    if "versioning_enabled" in bucket:
        value = bucket["versioning_enabled"]
    else:
        value = _mapping(bucket.get("versioning")).get("enabled")
    return value if isinstance(value, bool) else None


def _retention_policy(bucket: Mapping[str, Any]) -> Mapping[str, Any]:
    return _mapping(bucket.get("retention_policy") or bucket.get("retentionPolicy"))


def _soft_delete(bucket: Mapping[str, Any]) -> Mapping[str, Any]:
    return _mapping(bucket.get("soft_delete_policy") or bucket.get("softDeletePolicy"))


def _seconds_to_days(value: object) -> int:
    try:
        seconds = int(str(value))
    except ValueError:
        return 0
    return seconds // 86400 if seconds > 0 else 0


def _noncurrent_delete_condition(condition: Mapping[str, Any]) -> str | None:
    """Name a condition on a Delete rule that can remove noncurrent versions."""
    if condition.get("isLive") is True:
        return None
    if condition.get("numNewerVersions") is not None:
        return "numNewerVersions"
    if condition.get("noncurrentTimeBefore") is not None:
        return "noncurrentTimeBefore"
    others = [key for key, value in condition.items() if key != "isLive" and value is not None]
    if condition.get("isLive") is False:
        if others:
            return f"isLive=false with {', '.join(sorted(others))}"
        return "isLive=false"
    if others:
        return ", ".join(sorted(others))
    return "an empty condition"


def _lifecycle_noncurrent_delete_days(bucket: Mapping[str, Any]) -> int | Unknown | None:
    lifecycle = _mapping(bucket.get("lifecycle_config") or bucket.get("lifecycle"))
    days: list[int] = []
    reasons: list[str] = []
    for rule in lifecycle.get("rule", []) if isinstance(lifecycle.get("rule"), list) else []:
        rule = _mapping(rule)
        if _mapping(rule.get("action")).get("type") != "Delete":
            continue
        condition = _mapping(rule.get("condition"))
        if "daysSinceNoncurrentTime" in condition and condition["daysSinceNoncurrentTime"] is not None:
            value = condition["daysSinceNoncurrentTime"]
            if isinstance(value, int) and not isinstance(value, bool):
                days.append(value)
            else:
                reasons.append("lifecycle Delete rule has unreadable daysSinceNoncurrentTime")
            continue
        if condition_name := _noncurrent_delete_condition(condition):
            reasons.append(f"lifecycle Delete rule uses {condition_name} rather than daysSinceNoncurrentTime")
    if days and min(days) <= 0:
        return min(days)
    if reasons:
        return Unknown("; ".join(dict.fromkeys(reasons)))
    return min(days) if days else None


def _datetime(value: object) -> datetime | Unknown:
    if not isinstance(value, str):
        return Unknown("creation time is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return Unknown("creation time could not be parsed")
    return parsed
