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

"""Normalize recorded ``vetted-op-cloud`` AWS reads into the cloud contract."""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatchcase
from typing import Any

from .contract import (
    NEVER_USED,
    UNBOUNDED,
    UNKNOWN,
    AuditLogging,
    CiIdentity,
    CredentialLastUsed,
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
    _actions_overlap,
    _deny_covers,
    _deny_is_unscoped,
    _is_github_actions_issuer,
)

type OperationRunner = Callable[[str, Mapping[str, str]], object]


class AwsReadError(Exception):
    """A saved AWS read that failed: ``code`` is the provider's error code, when the batch kept one.

    ``kind`` is ``refused`` when vetted-op-cloud refused the read, ``unparsable``
    when it exited 0 with output that is not JSON, and ``failed`` otherwise.
    """

    def __init__(self, message: str, *, code: str | None, kind: str = "failed") -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind


class NotRead(Exception):
    """A read the saved rounds do not hold; the message names the operation."""

    code = "notread"


def classify_failure(exit: int, code: str | None, stderr: str) -> Exception:
    """The exception a saved AWS failure replays as, read by :meth:`AwsAdapter._read`.

    The saved ``code`` (``NoSuchBucketPolicy``, ``AccessDenied``) survives a
    redaction that cut the stderr, so it decides; without one the adapter
    reads the stderr text, as it does a live runner's exception.
    There is no live AWS runner in this package (the runner is injected), so
    replay parity is checked against what ``_read`` expects of a live runner's
    exception: the provider's code on ``code``, else the code in its text.
    """
    message = stderr.strip()
    if exit == 0:
        # The batch saves an exit-0 read whose output was not JSON as a failure.
        return AwsReadError(message or "output could not be parsed", code=code, kind="unparsable")
    if exit in (_EXIT_USAGE, _EXIT_POLICY):
        return AwsReadError(message or f"vetted-op-cloud exited {exit}", code=code, kind="refused")
    return AwsReadError(message or f"vetted-op-cloud exited {exit}", code=code)


#: Every catalogue read (``vetted-op-cloud`` operation) this adapter calls; the audit's
#: guided setup grants these in the vetted-ops policy. The bucket-policy read is for the
#: trail's log bucket only.
CATALOGUE_OPERATIONS = frozenset(
    {
        "aws-iam-list-oidc-providers",
        "aws-iam-get-oidc-provider",
        "aws-iam-list-roles",
        "aws-iam-get-role",
        "aws-iam-list-attached-role-policies",
        "aws-iam-list-role-policies",
        "aws-iam-get-role-policy",
        "aws-iam-get-policy",
        "aws-iam-get-policy-version",
        "aws-iam-list-access-keys",
        "aws-iam-get-access-key-last-used",
        "aws-s3api-get-bucket-versioning",
        "aws-s3api-get-bucket-lifecycle-configuration",
        "aws-s3api-get-object-lock-configuration",
        "aws-s3api-get-bucket-policy",
        "aws-cloudtrail-describe-trails",
        "aws-cloudtrail-get-trail-status",
        "aws-cloudtrail-get-event-selectors",
    }
)

_PERMISSION_CODES = frozenset(
    {
        "accessdenied",
        "accessdeniedexception",
        "allaccessdisabled",
        "authorizationerror",
        "unauthorizedoperation",
    }
)
_MISSING_CODES = frozenset({"nosuchentity", "resourcenotfoundexception"})
_NO_LIFECYCLE_CODES = frozenset({"nosuchlifecycleconfiguration"})
_NO_OBJECT_LOCK_CODES = frozenset({"objectlockconfigurationnotfounderror"})
_NO_BUCKET_POLICY_CODES = frozenset({"nosuchbucketpolicy"})
#: A bucket with no resource policy grants nothing beyond the identity policies.
_NO_BUCKET_POLICY = Unknown("no bucket policy")
#: vetted-op-cloud refused the read (usage or policy), as its exit status says.
_EXIT_USAGE = 2
_EXIT_POLICY = 3
# AWS Service Authorization Reference action names (not S3 API operation names):
# https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazons3.html
_DELETE_VERSION_ACTIONS = ("s3:DeleteObjectVersion",)
_CHANGE_PROTECTION_ACTIONS = (
    "s3:PutLifecycleConfiguration",
    "s3:PutBucketObjectLockConfiguration",
    "s3:PutBucketVersioning",
    "s3:BypassGovernanceRetention",
    "s3:PutObjectRetention",
)
# Object-level actions: their target is the bucket's objects, not the bucket itself.
_OBJECT_ACTIONS = frozenset(
    {"s3:deleteobject", "s3:deleteobjectversion", "s3:bypassgovernanceretention", "s3:putobjectretention"}
)
# What a bucket policy may not allow a CI identity on the audit log bucket:
# deleting objects, rewriting the policy, or expiring objects through lifecycle rules.
_BUCKET_POLICY_ACTIONS = ("s3:DeleteObject", "s3:PutBucketPolicy", "s3:PutLifecycleConfiguration")
# Permissions that disable, narrow or redirect CloudTrail logging or change its
# bucket (H-CL-15), matched against the trails and buckets in use.
_LOG_DISABLING_ACTIONS = (
    "s3:Delete*",
    "s3:PutBucket*",
    # Not matched by s3:PutBucket*: a lifecycle rule can expire the log objects.
    "s3:PutLifecycleConfiguration",
    "cloudtrail:StopLogging",
    "cloudtrail:DeleteTrail",
    "cloudtrail:UpdateTrail",
    "cloudtrail:PutEventSelectors",
)
# IAM actions that let a role widen its own policies (H-CL-15): on the role itself, and
# on a customer managed policy attached to it (a new version can be made the default at once).
_OWN_ROLE_ACTIONS = ("iam:PutRolePolicy", "iam:AttachRolePolicy")
_OWN_POLICY_ACTION = "iam:CreatePolicyVersion"
# Actions that take away a Deny the role's own policies hold.
_OWN_DENY_REMOVALS = ("iam:DeleteRolePolicy", "iam:DetachRolePolicy")
# IAM actions on other roles, policies, users and groups, by the resource type they take:
# whether they reach the logging depends on what their target is and may do.
_OTHER_IDENTITY_ACTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Taking a policy away counts too: it may hold the Deny that keeps the role from the logging.
    ("role", (*_OWN_ROLE_ACTIONS, *_OWN_DENY_REMOVALS, "iam:UpdateAssumeRolePolicy")),
    ("policy", (_OWN_POLICY_ACTION, "iam:SetDefaultPolicyVersion")),
    (
        "user",
        (
            "iam:CreateAccessKey",
            "iam:CreateLoginProfile",
            "iam:UpdateLoginProfile",
            "iam:AttachUserPolicy",
            "iam:PutUserPolicy",
        ),
    ),
    ("group", ("iam:AddUserToGroup", "iam:AttachGroupPolicy", "iam:PutGroupPolicy")),
)
# Actions that use another role as it is: a named one is judged by its own policies.
_USE_ROLE_ACTIONS = ("sts:AssumeRole", "iam:PassRole")
_ROLE_ARN = re.compile(
    r"arn:[^:]+:(?:iam::(?P<account>\d{12}):role/(?:.*/)?(?P<name>[^/]+)"
    r"|sts::(?P<session_account>\d{12}):assumed-role/(?P<session_name>[^/]+)(?:/.*)?)"
)
# The role and policy names ``vetted-op-cloud`` accepts. It refuses a whole batch for one
# other name, and a name taken from a policy's Resource can be any text.
_READABLE_NAMES = {
    "role": re.compile(r"[A-Za-z0-9+=,.@_-]{1,64}"),
    "policy": re.compile(r"[A-Za-z0-9+=,.@_-]{1,128}"),
}
_POLICY_VARIABLE = re.compile(r"\$\{[^}]*\}")


class AwsAdapter:
    """AWS implementation of the provider-neutral read-only cloud contract.

    ``runner`` is the production boundary: callers invoke ``vetted-op-cloud``
    there, while tests supply recorded JSON responses. It receives only a
    closed-catalogue operation name and its named parameters.

    ``ci_identities`` and the keys of ``iam_users_by_identity`` are role names
    or role ARNs. An ARN of another account is left to that account's own run
    only when ``audited_accounts`` lists the account.
    """

    def __init__(
        self,
        runner: OperationRunner,
        iam_users_by_identity: Mapping[str, Sequence[str]] | None = None,
        repository_id: str | None = None,
        repository_owner_id: str | None = None,
        account_id: str | None = None,
        ci_identities: Sequence[str] = (),
        audited_accounts: Sequence[str] = (),
    ) -> None:
        self._audited_accounts = frozenset(audited_accounts)
        self._runner = runner
        # Role names or ARNs configured as CI identities, whether or not discovery finds them.
        self._configured_identities = tuple(ci_identities)
        self._account_id = account_id
        self._iam_users_by_identity = iam_users_by_identity or {}
        self._repository_id = repository_id
        self._repository_owner_id = repository_owner_id
        self._roles: dict[str, Mapping[str, Any]] = {}
        # Every role of the account by name, CI identity or not, with its trust policy.
        self._listed_roles: dict[str, Mapping[str, Any]] = {}
        self._role_reads: dict[str, Mapping[str, Any] | Unknown] = {}
        self._providers: dict[str, Mapping[str, Any] | Unknown] = {}
        self._permissions: dict[str, Permissions] = {}
        self._policy_documents: dict[str, tuple[Mapping[str, Any], ...]] = {}
        self._attached_policies: dict[str, tuple[str, ...]] = {}
        self._static_credentials: dict[str, tuple[StaticCredential, ...] | Unknown] = {}
        self._discovery: tuple[CiIdentity, ...] | Unknown | None = None

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]:
        providers = self._read("aws-iam-list-oidc-providers")
        roles = self._read("aws-iam-list-roles")
        if isinstance(providers, Unknown):
            self._discovery = providers
            return providers
        if isinstance(roles, Unknown):
            self._discovery = roles
            return roles
        if _truncated(providers) or _truncated(roles):
            self._discovery = Unknown("paginated AWS response was incomplete")
            return self._discovery

        for item in _items(providers, "OpenIDConnectProviderList"):
            arn = _text(item.get("Arn"))
            if not arn:
                continue
            response = self._read("aws-iam-get-oidc-provider", oidc_provider_arn=arn)
            self._providers[arn] = response

        self._listed_roles = {_text(role.get("RoleName")): role for role in _items(roles, "Roles")}
        identities: list[CiIdentity] = []
        for role in _items(roles, "Roles"):
            name = _text(role.get("RoleName"))
            arn = _text(role.get("Arn"))
            if not name or not arn:
                continue
            trust = _document(role.get("AssumeRolePolicyDocument"))
            if isinstance(trust, Unknown):
                self._discovery = Unknown(f"trust document could not be parsed for role {name}")
                return self._discovery
            provider_arns = _federated_provider_arns(trust)
            provider_reads = (self._providers.get(provider_arn) for provider_arn in provider_arns)
            unreadable = [
                response
                for response in provider_reads
                if isinstance(response, Unknown) and response.reason != "not found"
            ]
            if unreadable:
                self._discovery = unreadable[0]
                return self._discovery
            if not any(self._provider_is_github(provider_arn) for provider_arn in provider_arns):
                continue
            subjects = _trust_values(trust, "sub", provider_arns)
            if (
                not isinstance(subjects, Unknown)
                and subjects
                and not any(
                    _subject_matches_discovery(
                        operator,
                        subject,
                        repo,
                        self._repository_id,
                        self._repository_owner_id,
                    )
                    for operator, subject in subjects
                )
            ):
                continue
            self._roles[name] = role
            identities.append(
                CiIdentity(
                    provider="aws",
                    id=name,
                    display_name=_text(role.get("Description")) or name,
                    scope=_account_id(arn),
                )
            )
        self._discovery = tuple(identities)
        return self._discovery

    def undiscovered_identities(self) -> Sequence[str]:
        """Configured roles, and identities with IAM users, that are no discovered role of this account."""
        if not isinstance(self._discovery, tuple):
            return ()
        discovered = {_identity_id(identity) for identity in self._discovery}
        missing: list[str] = []
        for configured in (*self._configured_identities, *self._iam_users_by_identity):
            account, name = _role_of(configured)
            if self._is_other_account(account):
                # Another account's role is judged in that account's own run, when there is one.
                if account not in self._audited_accounts:
                    missing.append(configured.strip())
            elif name and name not in discovered:
                missing.append(configured.strip())
        return _unique(missing)

    def _is_other_account(self, account: str) -> bool:
        """Whether ``account``, empty for a plain role name, is known not to be the selected one."""
        selected = self._selected_account()
        return bool(account) and isinstance(selected, str) and account != selected

    def _iam_users(self, name: str) -> tuple[str, ...] | None:
        """The IAM users configured for role ``name``, under its name or its ARN; None when it has no entry."""
        entries = [
            users
            for configured, users in self._iam_users_by_identity.items()
            if (role := _role_of(configured))[1] == name and not self._is_other_account(role[0])
        ]
        return _unique(user for users in entries for user in users) if entries else None

    def get_trust(self, identity: CiIdentity) -> MaybeUnknown[Trust]:
        role = self._get_role(identity)
        if isinstance(role, Unknown):
            return role
        document = _document(role.get("AssumeRolePolicyDocument"))
        if isinstance(document, Unknown):
            return document
        provider_arns = _federated_provider_arns(document)
        github_arns = tuple(arn for arn in provider_arns if self._provider_is_github(arn))
        if not github_arns:
            return Trust(UNKNOWN, (), (), False, False, False, ())

        readable = [self._providers.get(arn, UNKNOWN) for arn in github_arns]
        issuer: str | Unknown = UNKNOWN
        for response in readable:
            if isinstance(response, Unknown):
                continue
            url = _text(response.get("Url"))
            if url:
                issuer = url if url.startswith("https://") else f"https://{url}"

        subject_pairs = _trust_values(document, "sub", github_arns)
        audience_pairs = _trust_values(document, "aud", github_arns)
        audiences: tuple[str, ...] | Unknown
        if isinstance(audience_pairs, Unknown):
            audiences = audience_pairs
        else:
            audiences = _unique(value for _, value in audience_pairs)
        subjects: tuple[str, ...] | Unknown
        if isinstance(subject_pairs, Unknown):
            subjects = subject_pairs
            environment_pinned: bool | Unknown = subject_pairs
        else:
            subjects = _unique(value for _, value in subject_pairs)
            environment_pinned = (
                bool(subjects)
                and all("environment" in _subject_claims(value) for value in subjects)
                and all("*" not in value and "?" not in value for value in subjects)
            )
        repository_pinned = _numeric_pin(document, "repository_id", self._repository_id, github_arns)
        owner_pinned = _numeric_pin(document, "repository_owner_id", self._repository_owner_id, github_arns)
        other = _other_conditions(document, github_arns)
        return Trust(
            issuer=issuer,
            audiences=audiences,
            subjects=subjects,
            environment_pinned=environment_pinned,
            repository_id_pinned=repository_pinned,
            owner_id_pinned=owner_pinned,
            other_conditions=other,
        )

    def get_static_credentials(self, identity: CiIdentity) -> MaybeUnknown[Sequence[StaticCredential]]:
        name = _identity_id(identity)
        if name not in self._static_credentials:
            self._static_credentials[name] = self._read_static_credentials(name)
        return self._static_credentials[name]

    def _read_static_credentials(self, name: str) -> tuple[StaticCredential, ...] | Unknown:
        users = self._iam_users(name)
        if users is None:
            return Unknown("IAM users that CI signs in with are not configured")
        credentials: list[StaticCredential] = []
        for user in users:
            response = self._read("aws-iam-list-access-keys", user=user)
            if isinstance(response, Unknown):
                if response.reason == "not found":
                    return Unknown(f"configured IAM user {user!r} was not found")
                return response
            if _truncated(response):
                return Unknown("paginated AWS response was incomplete")
            for key in _items(response, "AccessKeyMetadata"):
                key_id = _text(key.get("AccessKeyId"))
                if not key_id:
                    continue
                last = self._read("aws-iam-get-access-key-last-used", access_key_id=key_id)
                if isinstance(last, Unknown):
                    last_used: CredentialLastUsed = last
                else:
                    usage = _mapping(last.get("AccessKeyLastUsed"))
                    last_date = _datetime(usage.get("LastUsedDate"))
                    service = _text(usage.get("ServiceName"))
                    last_used = NEVER_USED if last_date is None and service == "N/A" else last_date
                credentials.append(
                    StaticCredential(
                        kind="access key",
                        id=key_id,
                        created=_datetime(key.get("CreateDate")),
                        last_used=last_used,
                    )
                )
        return tuple(credentials)

    def get_permissions(self, identity: CiIdentity) -> MaybeUnknown[Permissions]:
        name = _identity_id(identity)
        documents: list[Mapping[str, Any]] = []
        incomplete_reasons: list[str] = []

        attached_arns: list[str] = []
        attached = self._read("aws-iam-list-attached-role-policies", role=name)
        if isinstance(attached, Unknown):
            incomplete_reasons.append(attached.reason)
        elif _truncated(attached):
            incomplete_reasons.append("paginated AWS response was incomplete")
        else:
            for policy in _items(attached, "AttachedPolicies"):
                arn = _text(policy.get("PolicyArn"))
                if not arn:
                    continue
                attached_arns.append(arn)
                metadata = self._read("aws-iam-get-policy", policy_arn=arn)
                if isinstance(metadata, Unknown):
                    incomplete_reasons.append(metadata.reason)
                    continue
                version = _text(_mapping(metadata.get("Policy")).get("DefaultVersionId"))
                if not version:
                    incomplete_reasons.append("default policy version was missing")
                    continue
                result = self._read("aws-iam-get-policy-version", policy_arn=arn, version=version)
                if isinstance(result, Unknown):
                    incomplete_reasons.append(result.reason)
                    continue
                document = _document(_mapping(result.get("PolicyVersion")).get("Document"))
                if isinstance(document, Unknown):
                    incomplete_reasons.append(document.reason)
                else:
                    documents.append(document)

        inline = self._read("aws-iam-list-role-policies", role=name)
        if isinstance(inline, Unknown):
            incomplete_reasons.append(inline.reason)
        elif _truncated(inline):
            incomplete_reasons.append("paginated AWS response was incomplete")
        else:
            for policy_name in _strings(inline.get("PolicyNames")):
                result = self._read("aws-iam-get-role-policy", role=name, policy=policy_name)
                if isinstance(result, Unknown):
                    incomplete_reasons.append(result.reason)
                    continue
                document = _document(result.get("PolicyDocument"))
                if isinstance(document, Unknown):
                    incomplete_reasons.append(document.reason)
                else:
                    documents.append(document)

        grants, denies, wildcard_write = _policy_facts(documents)
        incomplete = Unknown("; ".join(dict.fromkeys(incomplete_reasons))) if incomplete_reasons else None
        permissions = Permissions(
            grants=incomplete or grants,
            denies=incomplete or denies,
            wildcard_write=incomplete or wildcard_write,
        )
        self._permissions[name] = permissions
        self._policy_documents[name] = tuple(documents)
        self._attached_policies[name] = tuple(attached_arns)
        return permissions

    def get_session_limit(self, identity: CiIdentity) -> MaybeUnknown[SessionLimit]:
        role = self._get_role(identity)
        if isinstance(role, Unknown):
            return role
        duration = role.get("MaxSessionDuration")
        if not isinstance(duration, int):
            return Unknown("role MaxSessionDuration was missing")
        return SessionLimit(duration, "role MaxSessionDuration")

    def get_storage_protection(self, target: str) -> MaybeUnknown[StorageProtection]:
        bucket = target.removeprefix("s3://").split("/", 1)[0]
        versioning_response = self._read("aws-s3api-get-bucket-versioning", bucket=bucket)
        lifecycle_response = self._read("aws-s3api-get-bucket-lifecycle-configuration", bucket=bucket)
        lock_response = self._read("aws-s3api-get-object-lock-configuration", bucket=bucket)

        versioning: bool | Unknown
        if isinstance(versioning_response, Unknown):
            versioning = _field_unknown("storage.versioning", versioning_response)
        else:
            versioning = versioning_response.get("Status") == "Enabled"

        lifecycle_retention: int | Unknown | None = None
        owner: str | Unknown | None = None
        if isinstance(lifecycle_response, Unknown):
            if lifecycle_response.reason != "not configured":
                lifecycle_retention = _field_unknown("storage.lifecycle", lifecycle_response)
                owner = _field_unknown("storage.lifecycle", lifecycle_response)
        else:
            rules = tuple(
                rule for rule in _items(lifecycle_response, "Rules") if rule.get("Status") == "Enabled"
            )
            lifecycle_retention = _noncurrent_delete_days(rules)
            owners = _unique(
                value
                for rule in rules
                if (value := _text(rule.get("ID"))) and ("/" in value or value.endswith(".tf"))
            )
            owner = (
                owners[0] if len(owners) == 1 else (Unknown("multiple lifecycle owners") if owners else None)
            )

        retention_days: int | Unbounded | Unknown | None
        if versioning is False:
            retention_days = 0
        elif isinstance(lifecycle_retention, Unknown):
            retention_days = lifecycle_retention
        elif lifecycle_retention is None:
            retention_days = (
                UNBOUNDED if versioning is True else Unknown("storage versioning is not reported")
            )
        else:
            retention_days = lifecycle_retention

        delete_protection: bool | Unknown
        if isinstance(lock_response, Unknown):
            delete_protection = (
                False
                if lock_response.reason == "not configured"
                else _field_unknown("storage.object_lock", lock_response)
            )
        else:
            configuration = _mapping(lock_response.get("ObjectLockConfiguration"))
            default = _mapping(_mapping(configuration.get("Rule")).get("DefaultRetention"))
            mode = _text(default.get("Mode"))
            lock_days = default.get("Days")
            lock_years = default.get("Years")
            delete_protection = (
                configuration.get("ObjectLockEnabled") == "Enabled"
                and bool(mode)
                and (type(lock_days) is int or type(lock_years) is int)
            )
            if type(lock_years) is int:
                lock_days = lock_years * 365
            if delete_protection and type(lock_days) is int and isinstance(retention_days, int):
                retention_days = max(retention_days, lock_days)

        can_delete = self._cached_action_capability(bucket, _DELETE_VERSION_ACTIONS)
        can_change = self._cached_action_capability(bucket, _CHANGE_PROTECTION_ACTIONS)
        return StorageProtection(versioning, retention_days, delete_protection, can_delete, can_change, owner)

    def last_used(self, identity: CiIdentity) -> ProviderOptional[datetime]:
        role = self._get_role(identity)
        if isinstance(role, Unknown):
            return role
        return _datetime(_mapping(role.get("RoleLastUsed")).get("LastUsedDate"))

    def get_audit_logging(self, publishing_targets: Sequence[str]) -> MaybeUnknown[AuditLogging]:
        """Normalize the CloudTrail trails visible in the selected account.

        H-CL-13 needs one logging, multi-region trail with global service events
        that records every management event (reads and writes, KMS not
        excluded); its log file validation is taken from such a trail.
        Secret and key reads and writes are management events, so H-CL-14's
        secret and key fields follow that coverage. Writes to each publishing
        bucket must be recorded by a logging, multi-region trail's data-event
        selectors.
        The destination facts combine every trail that supplies that coverage
        (all in-scope trails when none does), so each holds for all of them.
        A trail owned by another account (an organization trail seen from a
        member account) is never read further: when the in-scope trails do not
        cover management events themselves, ``owner_outside_scope`` names the
        owning account.
        """
        account = self._selected_account()
        if isinstance(account, Unknown):
            return account
        listed = self._read("aws-cloudtrail-describe-trails")
        if isinstance(listed, Unknown):
            return _field_unknown("cloudtrail.trails", listed)
        if _truncated(listed) or listed.get("NextToken"):
            # DescribeTrails returns the whole list today; a paginated answer must not
            # be read as complete.
            return Unknown("paginated AWS response was incomplete")

        if not isinstance(listed.get("trailList"), list):
            return Unknown("cloudtrail.trails: response has no trailList")

        trails: dict[str, Mapping[str, Any]] = {}
        external: list[str] = []
        incomplete: Unknown | None = None
        for trail in _items(listed, "trailList"):
            arn = _text(trail.get("TrailARN"))
            if not arn or not _text(trail.get("S3BucketName")):
                incomplete = Unknown("a CloudTrail trail record has no ARN or S3 bucket")
                continue
            owner = _account_id(arn)
            if owner != account:
                # A blank owner reaches the evaluator as "central owner not identified".
                external.append(owner)
                continue
            trails.setdefault(arn, trail)

        facts = [self._trail_facts(arn, trail) for arn, trail in trails.items()]
        if incomplete is not None:
            facts.append(_TrailFacts.unreadable(incomplete))

        management = _any_of(fact.management for fact in facts)
        validation = _any_of(_all_of((fact.management, fact.validation)) for fact in facts)
        buckets = _unique(
            target.removeprefix("s3://").split("/", 1)[0].strip() for target in publishing_targets
        )
        publishing = _all_of(
            _any_of(_all_of((fact.data_trail, fact.data_writes(bucket))) for fact in facts)
            for bucket in buckets
        )

        contributing = [
            fact
            for fact in facts
            if fact.arn
            and (
                fact.management is True
                or any(_all_of((fact.data_trail, fact.data_writes(bucket))) is True for bucket in buckets)
            )
        ]
        # With central logging and no local trail contributing, no local trail or
        # bucket is a destination: CI permissions on them change nothing that is used.
        destinations = contributing or ([] if external else [fact for fact in facts if fact.arn])
        immutable, retention, locked = self._destination(destinations, facts)
        permissions = _merge_permissions(
            self._ci_disabling_permissions(destinations),
            # Only the log buckets: CI legitimately deletes objects in the buckets it publishes to.
            self._bucket_policy_grants(_unique(fact.bucket for fact in destinations)),
        )

        owner_outside: str | None = None
        if external:
            owners = ", ".join(_unique(external))
            if management is not True:
                owner_outside = owners
            else:
                # The local trails record management events, but what they do not show
                # may still be recorded by the other account's trail: never a GAP.
                central = Unknown(
                    f"may be recorded by the organization trail of {owners}"
                    if owners
                    else "may be recorded by a trail owned outside the selected account"
                )
                # Publishing writes the local trails miss may land in the other account's
                # bucket, so the destination facts cannot hold for every destination either.
                # Even a readable False (an unlocked or mutable local bucket) becomes this
                # Unknown: the other account's trail may keep an immutable copy of the same
                # events, which these reads cannot see. UNKNOWN naming the owner can be
                # confirmed with them; in-scope CI permissions still give a GAP.
                local_publishing = publishing is True
                if not local_publishing:
                    publishing = central
                if not local_publishing or immutable is not True:
                    immutable = central
                if not local_publishing or locked is not True:
                    locked = central
                if not local_publishing or isinstance(retention, Unknown):
                    retention = central
        return AuditLogging(
            management_all_regions=management,
            log_validation=validation,
            secret_and_key_reads_logged=management,
            secret_and_key_writes_logged=management,
            publishing_writes_logged=publishing,
            destination_immutable=immutable,
            retention_days=retention,
            retention_locked=locked,
            ci_disabling_permissions=permissions,
            owner_outside_scope=owner_outside,
        )

    def _selected_account(self) -> str | Unknown:
        if self._account_id:
            return self._account_id
        if isinstance(self._discovery, tuple):
            accounts = {identity.scope for identity in self._discovery}
            if len(accounts) == 1:
                (scope,) = accounts
                if isinstance(scope, str) and scope:
                    return scope
        return Unknown("the selected AWS account is not known")

    def _trail_facts(self, arn: str, trail: Mapping[str, Any]) -> _TrailFacts:
        # The ARN, not the name, names a multi-region trail from any region; the
        # vetted operation accepts it only in the selected account.
        status = self._read("aws-cloudtrail-get-trail-status", trail=arn)
        selectors = self._read("aws-cloudtrail-get-event-selectors", trail=arn)
        logging: bool | Unknown = (
            _field_unknown("cloudtrail.status", status)
            if isinstance(status, Unknown)
            else status.get("IsLogging") is True
        )
        all_regions = (
            trail.get("IsMultiRegionTrail") is True and trail.get("IncludeGlobalServiceEvents") is True
        )
        base = _all_of((logging, all_regions))
        selectors_unknown: Unknown | None = None
        basic: tuple[Mapping[str, Any], ...] = ()
        advanced: tuple[Mapping[str, Any], ...] = ()
        management: bool | Unknown
        if isinstance(selectors, Unknown):
            selectors_unknown = _field_unknown("cloudtrail.event_selectors", selectors)
            management = selectors_unknown
        else:
            basic = _items(selectors, "EventSelectors")
            advanced = _items(selectors, "AdvancedEventSelectors")
            management = any(_basic_records_all_management(selector) for selector in basic) or any(
                _advanced_records_all_management(selector) for selector in advanced
            )
        return _TrailFacts(
            arn=arn,
            bucket=_text(trail.get("S3BucketName")),
            management=_all_of((base, management)),
            data_trail=base,
            validation=trail.get("LogFileValidationEnabled") is True,
            basic=basic,
            advanced=advanced,
            selectors_unknown=selectors_unknown,
        )

    def _destination(
        self, destinations: Sequence[_TrailFacts], facts: Sequence[_TrailFacts]
    ) -> tuple[bool | Unknown, int | Unknown, bool | Unknown]:
        if not destinations:
            unreadable = next(
                (fact.management for fact in facts if isinstance(fact.management, Unknown)), None
            )
            if unreadable is not None:
                return unreadable, unreadable, unreadable
            none = Unknown("no CloudTrail trail delivers the audit log")
            return False, none, False
        immutable: list[bool | Unknown] = []
        locked: list[bool | Unknown] = []
        retention: list[int | Unknown] = []
        for bucket in _unique(fact.bucket for fact in destinations):
            bucket_immutable, bucket_retention, bucket_locked = self._log_bucket(bucket)
            immutable.append(bucket_immutable)
            locked.append(bucket_locked)
            retention.append(bucket_retention)
        unknown_retention = next((value for value in retention if isinstance(value, Unknown)), None)
        days: int | Unknown = (
            unknown_retention
            if unknown_retention is not None
            else min(value for value in retention if isinstance(value, int))
        )
        return _all_of(immutable), days, _all_of(locked)

    def _log_bucket(self, bucket: str) -> tuple[bool | Unknown, int | Unknown, bool | Unknown]:
        """Object Lock COMPLIANCE with a default retention, on a versioned bucket, is immutable."""
        lock_response = self._read("aws-s3api-get-object-lock-configuration", bucket=bucket)
        versioning_response = self._read("aws-s3api-get-bucket-versioning", bucket=bucket)
        versioning: bool | Unknown = (
            _field_unknown("audit_log.versioning", versioning_response)
            if isinstance(versioning_response, Unknown)
            else versioning_response.get("Status") == "Enabled"
        )
        if isinstance(lock_response, Unknown):
            if lock_response.reason != "not configured":
                unknown = _field_unknown("audit_log.object_lock", lock_response)
                return _all_of((unknown, versioning)), unknown, unknown
            return False, Unknown(f"the audit log bucket {bucket} has no Object Lock retention"), False
        configuration = _mapping(lock_response.get("ObjectLockConfiguration"))
        default = _mapping(_mapping(configuration.get("Rule")).get("DefaultRetention"))
        days = default.get("Days")
        years = default.get("Years")
        retention: int | Unknown
        if type(days) is int:
            retention = days
        elif type(years) is int:
            retention = years * 365
        else:
            retention = Unknown(f"the audit log bucket {bucket} has no Object Lock default retention")
        locked = (
            configuration.get("ObjectLockEnabled") == "Enabled"
            and default.get("Mode") == "COMPLIANCE"
            and not isinstance(retention, Unknown)
        )
        return _all_of((locked, versioning)), retention, locked

    def _ci_disabling_permissions(self, destinations: Sequence[_TrailFacts]) -> tuple[str, ...] | Unknown:
        """What a CI identity may do to an in-scope trail or its bucket, or do to be allowed to.

        An identity that may widen its own policies is listed; one that may use or
        change another identity is Unknown unless that is a named role whose own
        policies reach neither the logging nor a further identity.
        """
        if isinstance(self._discovery, Unknown):
            return self._discovery
        if self._discovery is None:
            return Unknown("CI identity discovery has not been read")
        if not destinations:
            return ()
        # The partition (aws, aws-us-gov, aws-cn) is the account's, so any of its roles names it.
        arns = (_text(role.get("Arn")).split(":") for role in self._listed_roles.values())
        partition = next((parts[1] for parts in arns if len(parts) > 1), "aws")
        targets = {
            "s3": tuple(
                arn
                for bucket in _unique(fact.bucket for fact in destinations)
                for arn in (f"arn:{partition}:s3:::{bucket}", f"arn:{partition}:s3:::{bucket}/*")
            ),
            "cloudtrail": tuple(fact.arn for fact in destinations),
        }
        found: list[str] = []
        unreadable: Unknown | None = None
        for identity in self._discovery:
            name = _identity_id(identity)
            if name not in self._permissions:
                self.get_permissions(identity)
            permissions = self._permissions[name]
            grants, denies = permissions.grants, permissions.denies
            if isinstance(grants, Unknown):
                unreadable = unreadable or grants
                continue
            if isinstance(denies, Unknown):
                unreadable = unreadable or denies
                continue
            if direct := _disabling_actions(targets, grants, denies):
                found.extend(direct)
            else:
                taken, doubt = self._indirect_permissions(identity, targets, {name})
                found.extend(taken)
                unreadable = unreadable or doubt
            if users := self._iam_users(name):
                credentials = self.get_static_credentials(identity)
                if isinstance(credentials, Unknown):
                    unreadable = unreadable or credentials
                elif credentials:
                    unreadable = unreadable or Unknown(
                        f"the policies of the IAM users {name} signs in with "
                        f"({', '.join(users)}) have no catalogue read"
                    )
        if found:
            return _unique(found)
        return unreadable or ()

    def _indirect_permissions(
        self, identity: CiIdentity, targets: Mapping[str, Sequence[str]], seen: set[str]
    ) -> tuple[tuple[str, ...], Unknown | None]:
        """IAM and STS actions through which a role whose policies do not reach the logging still could.

        The first value lists those that prove it, the second is the first that may.
        """
        name = _identity_id(identity)
        role = self._get_role(identity)
        documents, denies = self._policy_documents[name], self._permissions[name].denies
        grants = self._permissions[name].grants
        assert not isinstance(denies, Unknown) and not isinstance(grants, Unknown)
        own = "" if isinstance(role, Unknown) else _text(role.get("Arn"))
        own = own or _text(self._listed_roles.get(name, {}).get("Arn"))
        if not own:
            reads_iam = any(_reached(documents, denies, f"{service}:*", "*") for service in ("iam", "sts"))
            return (), Unknown(f"the ARN of role {name} is not known") if reads_iam else None
        partition, account = own.split(":")[1], _account_id(own)
        prefix = f"arn:{partition}:iam::{account}"

        own_reach = [(action, own) for action in _OWN_ROLE_ACTIONS]
        own_reach += [
            (_OWN_POLICY_ACTION, policy)
            for policy in self._attached_policies[name]
            if _account_id(policy) == account
        ]
        # Each action the role may use on its own policies, with whether a condition limits it.
        widening = [
            (f"{action} on its own policies", conditional)
            for action, target in own_reach
            for _, conditional in _reached(documents, denies, action, target)
        ]
        if widening:
            listed = ", ".join(_unique(label for label, _ in widening))
            if isinstance(role, Unknown) or role.get("PermissionsBoundary"):
                return (), Unknown(
                    f"{name} may use {listed}, and whether a permissions boundary "
                    "keeps it from the logging is not read"
                )
            if all(_denied(action, targets[_service(action)], denies) for action in _LOG_DISABLING_ACTIONS):
                return (), Unknown(f"{name} may use {listed}, which may replace its explicit Deny")
            if proven := _unique(label for label, conditional in widening if not conditional):
                return proven, None
            return (), Unknown(f"{name} may use {listed} under a condition that is not evaluated")

        found: list[str] = []
        doubts: list[Unknown | None] = []
        # A Deny decides only where an Allow reaches the logging too.
        if any(_granted(action, targets[_service(action)], grants) for action in _LOG_DISABLING_ACTIONS):
            for action in _OWN_DENY_REMOVALS:
                if _reached(documents, denies, action, own):
                    doubts.append(
                        Unknown(f"{name} may use {action} on itself, which can remove its explicit Deny")
                    )

        for kind, actions in _OTHER_IDENTITY_ACTIONS:
            for action in actions:
                for resource, _ in _reached(documents, denies, action, f"{prefix}:{kind}/*"):
                    if resource != own:
                        doubts.append(
                            Unknown(
                                f"{name} may use {action} on {resource}, "
                                "and what that identity can do is not judged"
                            )
                        )

        # Every role is looked at before the first doubt is returned, so that a plan of reads
        # asks for all of them at once: their number costs no further round, only their depth.
        # A role whose trust names this one lets it in without any grant; a boundary may not.
        bounded = isinstance(role, Unknown) or bool(role.get("PermissionsBoundary"))
        used = [
            ("sts:AssumeRole", arn, not (conditional or bounded))
            for arn, conditional in self._trusting_roles(identity)
            if not _denied("sts:AssumeRole", (arn,), denies)
        ]
        used += [
            (action, resource, False)
            for action in _USE_ROLE_ACTIONS
            for resource, _ in _reached(documents, denies, action, f"arn:{partition}:iam::*:role/*")
        ]
        for action, resource, certain in used:
            taken, doubt = self._used_role(name, action, resource, account, targets, seen, certain=certain)
            found.extend(taken)
            doubts.append(doubt)
        return _unique(found), next((doubt for doubt in doubts if doubt), None)

    def _trusting_roles(self, identity: CiIdentity) -> list[tuple[str, bool]]:
        """The ARNs of the roles whose trust names ``identity``, each with whether a condition limits it.

        A trust that names the account (its number or ``:root``) still needs a grant to the identity.
        """
        principals = self._ci_principals(identity)
        account = principals.user_arn_prefix.removesuffix("user/")
        denied = {"*", *principals.exact, f"{account}root", _account_id(account)}
        trusting: list[tuple[str, bool]] = []
        for listed in self._listed_roles.values():
            document = _document(listed.get("AssumeRolePolicyDocument"))
            if isinstance(document, Unknown):
                continue
            named = [
                statement
                for statement in _statements(document)
                if _statement_names(statement, principals)
                and any(_actions_overlap(p, "sts:AssumeRole") for p in _strings(statement.get("Action", "*")))
            ]
            # A Deny for one session name leaves the others, so only the role, its account or
            # everybody counts.
            if any(
                statement.get("Effect") == "Deny"
                and not {"Condition", "NotAction"} & set(statement)
                and denied & set(_principal_values(statement.get("Principal")))
                and any(_actions_overlap(p, "sts:AssumeRole") for p in _strings(statement.get("Action")))
                for statement in _statements(document)
            ):
                continue
            conditions = ["Condition" in item for item in named if item.get("Effect") == "Allow"]
            if conditions:
                trusting.append((_text(listed.get("Arn")), all(conditions)))
        return trusting

    def _used_role(
        self,
        name: str,
        action: str,
        resource: str,
        account: str,
        targets: Mapping[str, Sequence[str]],
        seen: set[str],
        *,
        certain: bool,
    ) -> tuple[tuple[str, ...], Unknown | None]:
        """What role ``name`` can reach by using ``resource``: the proven actions, else a doubt, else neither.

        ``certain`` says that the used role's trust lets ``name`` in. Without it
        that trust is not evaluated, so a role that reaches the logging is a doubt.
        """
        used_account, used = _role_of(resource)
        if "*" in resource or "?" in resource or not used_account:
            return (), Unknown(
                f"{name} may use {action} on {resource}, and which roles that reaches is not judged"
            )
        if used_account != account:
            if action == "iam:PassRole":
                return (), None  # A role can be passed only inside its own account.
            return (), Unknown(
                f"{name} may use {action} on {resource}, whose policies are in another account"
            )
        discovered = self._discovery if isinstance(self._discovery, tuple) else ()
        if used in seen or any(_identity_id(identity) == used for identity in discovered):
            return (), None
        seen.add(used)
        identity = CiIdentity("aws", used, used, used_account)
        self._get_role(identity)
        if used not in self._permissions:
            self.get_permissions(identity)
        grants, denies = self._permissions[used].grants, self._permissions[used].denies
        for value in (grants, denies):
            if isinstance(value, Unknown):
                return (), Unknown(
                    f"{name} may use {action} on {used}, whose policies are not read: {value.reason}"
                )
        assert not isinstance(grants, Unknown) and not isinstance(denies, Unknown)
        taken, doubt = _disabling_actions(targets, grants, denies), None
        if not taken:
            taken, doubt = self._indirect_permissions(identity, targets, seen)
        if taken and certain:
            return tuple(f"{item} as {used}" if " as " not in item else item for item in taken), None
        if taken:
            return (), Unknown(f"{name} may use {action} on {used}, which can use {', '.join(taken)}")
        return (), doubt

    def _bucket_policy_grants(self, buckets: Sequence[str]) -> tuple[str, ...] | Unknown:
        """What the audit log buckets' own policies allow a CI identity.

        ``s3:DeleteObject``, ``s3:PutBucketPolicy`` or ``s3:PutLifecycleConfiguration``
        allowed to a CI identity is listed (a GAP); no bucket policy grants nothing;
        an unreadable policy is Unknown.
        """
        if isinstance(self._discovery, Unknown):
            return self._discovery
        if self._discovery is None:
            return Unknown("CI identity discovery has not been read")
        if not self._discovery or not buckets:
            return ()
        principals = {_identity_id(identity): self._ci_principals(identity) for identity in self._discovery}
        found: list[str] = []
        unreadable: Unknown | None = None
        for bucket in buckets:
            response = self._read("aws-s3api-get-bucket-policy", bucket=bucket)
            if response is _NO_BUCKET_POLICY:
                continue
            if isinstance(response, Unknown):
                unreadable = unreadable or _field_unknown(f"the bucket policy of {bucket}", response)
                continue
            statements = _bucket_policy_statements(response)
            if isinstance(statements, Unknown):
                unreadable = unreadable or Unknown(f"the bucket policy of {bucket} could not be parsed")
                continue
            for action in _BUCKET_POLICY_ACTIONS:
                if any(
                    _bucket_policy_allows(statements, bucket, action, identity_principals)
                    for identity_principals in principals.values()
                ):
                    found.append(f"{action} on {bucket} (bucket policy)")
        if found:
            return tuple(found)
        return unreadable or ()

    def _ci_principals(self, identity: CiIdentity) -> _Principals:
        """The ARNs, role ID and session prefix a bucket policy may name a CI identity by."""
        name = _identity_id(identity)
        role = self._listed_roles.get(name, {})
        arn = _text(role.get("Arn"))
        account = _account_id(arn) or (identity.scope if isinstance(identity.scope, str) else "")
        # The partition (aws, aws-us-gov, aws-cn) comes from the role's own ARN.
        arn_parts = arn.split(":")
        partition = arn_parts[1] if len(arn_parts) > 1 and arn_parts[0] == "arn" and arn_parts[1] else "aws"
        exact = {value for value in (arn, _text(role.get("RoleId"))) if value}
        prefixes = {f"arn:{partition}:sts::{account}:assumed-role/{name}/"} if account else set()
        suffixes = {f"/{user}" for user in self._iam_users(name) or ()} if account else set()
        return _Principals(
            exact=frozenset(exact),
            prefixes=frozenset(prefixes),
            user_arn_prefix=f"arn:{partition}:iam::{account}:user/" if account else "",
            user_suffixes=frozenset(suffixes),
        )

    def _provider_is_github(self, arn: str) -> bool:
        response = self._providers.get(arn)
        if not isinstance(response, Mapping):
            return False
        url = _text(response.get("Url"))
        issuer = url if url.startswith("https://") else f"https://{url}"
        return _is_github_actions_issuer(issuer)

    def _get_role(self, identity: CiIdentity) -> Mapping[str, Any] | Unknown:
        name = _identity_id(identity)
        if name not in self._role_reads:
            response = self._read("aws-iam-get-role", role=name)
            self._role_reads[name] = (
                response if isinstance(response, Unknown) else _mapping(response.get("Role"))
            )
        return self._role_reads[name]

    def _cached_action_capability(self, bucket: str, actions: Sequence[str]) -> bool | Unknown:
        if isinstance(self._discovery, Unknown):
            return self._discovery
        if self._discovery == ():
            return Unknown("no CI identities were discovered")
        if self._discovery is None:
            return Unknown("CI identity discovery has not been read")
        for identity in self._discovery:
            name = _identity_id(identity)
            if name not in self._permissions:
                self.get_permissions(identity)
        unreadable: Unknown | None = None
        for identity in self._discovery:
            name = _identity_id(identity)
            permissions = self._permissions[name]
            if isinstance(permissions.grants, Unknown):
                unreadable = unreadable or permissions.grants
                continue
            if isinstance(permissions.denies, Unknown):
                unreadable = unreadable or permissions.denies
                continue
            if _documents_allow_action(self._policy_documents[name], bucket, actions):
                return True
        return unreadable or Unknown("bucket policy not read")

    def _read(self, operation: str, **params: str) -> Mapping[str, Any] | Unknown:
        for param, value in params.items():
            if not _readable_name(param, value):
                return Unknown(f"no read accepts the {param} name {value!r}, so check it by hand")
        try:
            response = self._runner(operation, params)
        except Exception as exc:  # the injected runner owns its concrete error type
            kind = getattr(exc, "kind", None)
            if kind == "refused":
                return Unknown(f"vetted-op-cloud refused {operation}: {exc}")
            if kind == "unparsable":
                return Unknown(f"{operation} output could not be parsed")
            code = _error_code(exc)
            if code == NotRead.code:
                return Unknown(str(exc))
            if code in _NO_BUCKET_POLICY_CODES:
                return _NO_BUCKET_POLICY
            if code in _MISSING_CODES:
                return Unknown("not found")
            if code in _NO_LIFECYCLE_CODES | _NO_OBJECT_LOCK_CODES:
                return Unknown("not configured")
            if code in _PERMISSION_CODES or "permission" in str(exc).lower() or "denied" in str(exc).lower():
                return UNKNOWN
            return Unknown(f"AWS error {code or type(exc).__name__}")
        if response is None and operation == "aws-s3api-get-bucket-versioning":
            return {}
        if not isinstance(response, Mapping):
            # A replayed `output: null` (or any non-object) reads nothing: Unknown, never a crash.
            return Unknown(f"{operation} returned no JSON object")
        return response


@dataclass(frozen=True)
class _Principals:
    """How a bucket policy can name one CI identity."""

    exact: frozenset[str]
    prefixes: frozenset[str]
    user_arn_prefix: str
    user_suffixes: frozenset[str]

    def named_by(self, value: str) -> bool:
        if value in self.exact or any(value.startswith(prefix) for prefix in self.prefixes):
            return True
        return bool(self.user_arn_prefix) and (
            value.startswith(self.user_arn_prefix) and any(value.endswith(s) for s in self.user_suffixes)
        )


def _merge_permissions(*parts: tuple[str, ...] | Unknown) -> tuple[str, ...] | Unknown:
    """Every listed permission; Unknown only when none is listed and a part could not be read."""
    found = _unique(permission for part in parts if isinstance(part, tuple) for permission in part)
    if found:
        return found
    return next((part for part in parts if isinstance(part, Unknown)), ())


def _bucket_policy_statements(response: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...] | Unknown:
    """The statements of a ``get-bucket-policy`` answer, whose ``Policy`` is a JSON string."""
    raw = response.get("Policy")
    if not isinstance(raw, str):
        return Unknown("no Policy")
    try:
        # The bucket is in the account's own partition, and its ARN is compared as an arn:aws one.
        document = json.loads(re.sub(r"arn:aws-[a-z-]+:s3:", "arn:aws:s3:", raw))
    except ValueError:
        return Unknown("not JSON")
    if not isinstance(document, Mapping) or not isinstance(document.get("Statement"), (list, Mapping)):
        return Unknown("no Statement")
    return _statements(document)


def _principal_values(value: object) -> tuple[str, ...]:
    """The AWS principals a ``Principal`` or ``NotPrincipal`` element names; ``*`` for everyone."""
    if value == "*":
        return ("*",)
    if isinstance(value, Mapping):
        return _strings(value.get("AWS"))
    return ()


def _statement_names(statement: Mapping[str, Any], principals: _Principals) -> bool:
    """Whether the statement's principal element covers the CI identity."""
    if "NotPrincipal" in statement:
        # Everyone but the listed principals. AWS matches NotPrincipal against the
        # assumed-role session ARN, which a listed role ARN does not exclude, so an
        # Allow with NotPrincipal is read as covering every CI identity (conservative).
        return True
    return any(
        value == "*" or principals.named_by(value) for value in _principal_values(statement.get("Principal"))
    )


def _bucket_policy_allows(
    statements: Sequence[Mapping[str, Any]], bucket: str, action: str, principals: _Principals
) -> bool:
    # Conservative on purpose: a Condition on an Allow is not evaluated, so the grant
    # stands (the audit cannot tell when the condition holds); only an unconditional
    # Deny removes it, and a conditional Deny may not apply.
    allowed = any(
        statement.get("Effect") == "Allow"
        and _statement_names(statement, principals)
        and _statement_covers(statement, bucket, action, allow_partial_object_resource=True)
        for statement in statements
    )
    denied = any(
        statement.get("Effect") == "Deny"
        and "Condition" not in statement
        and "NotPrincipal" not in statement
        and "NotResource" not in statement
        and _statement_names(statement, principals)
        and _statement_covers(statement, bucket, action)
        for statement in statements
    )
    return allowed and not denied


@dataclass(frozen=True)
class _TrailFacts:
    """What one in-scope trail records; ``arn`` is empty for an unreadable trail record."""

    arn: str
    bucket: str
    management: bool | Unknown
    data_trail: bool | Unknown
    validation: bool
    basic: tuple[Mapping[str, Any], ...] = ()
    advanced: tuple[Mapping[str, Any], ...] = ()
    selectors_unknown: Unknown | None = None

    @classmethod
    def unreadable(cls, reason: Unknown) -> _TrailFacts:
        return cls("", "", reason, reason, False, selectors_unknown=reason)

    def data_writes(self, bucket: str) -> bool | Unknown:
        """Whether the data-event selectors record every write to ``bucket``'s objects."""
        if self.selectors_unknown is not None:
            return self.selectors_unknown
        return any(_basic_records_writes(selector, bucket) for selector in self.basic) or any(
            _advanced_records_writes(selector, bucket) for selector in self.advanced
        )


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


def _basic_records_all_management(selector: Mapping[str, Any]) -> bool:
    return (
        selector.get("IncludeManagementEvents") is True
        and selector.get("ReadWriteType") == "All"
        and "kms.amazonaws.com" not in _strings(selector.get("ExcludeManagementEventSources"))
    )


def _field_selectors(selector: Mapping[str, Any]) -> dict[str, Mapping[str, Any]] | None:
    """Field selectors by field name, or None when a field repeats."""
    fields: dict[str, Mapping[str, Any]] = {}
    for item in _items(selector, "FieldSelectors"):
        name = _text(item.get("Field"))
        if not name or name in fields:
            return None
        fields[name] = item
    return fields


def _only_equals(item: Mapping[str, Any], values: Sequence[str]) -> bool:
    operators = set(item) - {"Field"}
    return operators == {"Equals"} and list(_strings(item.get("Equals"))) == list(values)


def _advanced_records_all_management(selector: Mapping[str, Any]) -> bool:
    """Only an unfiltered management selector records every management event, KMS included."""
    fields = _field_selectors(selector)
    return (
        fields is not None
        and set(fields) == {"eventCategory"}
        and _only_equals(fields["eventCategory"], ("Management",))
    )


def _covers_bucket(prefix: str, bucket: str) -> bool:
    """An S3 object ARN prefix that every object of ``bucket`` starts with."""
    return prefix.startswith("arn:aws:s3") and f"arn:aws:s3:::{bucket}/".startswith(prefix)


def _basic_records_writes(selector: Mapping[str, Any], bucket: str) -> bool:
    if selector.get("ReadWriteType") not in {"All", "WriteOnly"}:
        return False
    return any(
        resource.get("Type") == "AWS::S3::Object"
        and any(_covers_bucket(value, bucket) for value in _strings(resource.get("Values")))
        for resource in _items(selector, "DataResources")
    )


def _advanced_records_writes(selector: Mapping[str, Any], bucket: str) -> bool:
    """An S3 object data selector with no filter that could drop a write to ``bucket``."""
    fields = _field_selectors(selector)
    if fields is None or not set(fields) <= {"eventCategory", "resources.type", "readOnly", "resources.ARN"}:
        return False
    if "eventCategory" not in fields or not _only_equals(fields["eventCategory"], ("Data",)):
        return False
    if "resources.type" not in fields or not _only_equals(fields["resources.type"], ("AWS::S3::Object",)):
        return False
    if "readOnly" in fields and not _only_equals(fields["readOnly"], ("false",)):
        return False
    arn = fields.get("resources.ARN")
    if arn is None:
        return True
    return set(arn) - {"Field"} == {"StartsWith"} and any(
        _covers_bucket(value, bucket) for value in _strings(arn.get("StartsWith"))
    )


def _service(action: str) -> str:
    return action.split(":", 1)[0]


def _disabling_actions(
    targets: Mapping[str, Sequence[str]], grants: Sequence[Grant], denies: Sequence[Grant]
) -> tuple[str, ...]:
    """The log-disabling actions the grants allow on the trails and buckets in use."""
    return tuple(
        action
        for action in _LOG_DISABLING_ACTIONS
        if _granted(action, targets[_service(action)], grants)
        and not _denied(action, targets[_service(action)], denies)
    )


def _readable_name(param: str, value: str) -> bool:
    """Whether ``vetted-op-cloud`` takes ``value`` for a role or policy name; other parameters are not checked."""
    pattern = _READABLE_NAMES.get(param)
    return pattern is None or (
        pattern.fullmatch(value) is not None and not value.startswith("-") and ".." not in value
    )


def _role_of(configured: str) -> tuple[str, str]:
    """The account and name of a role given by name (no account) or ARN.

    Any other ARN, such as an IAM user's, stays whole, so it never names a role.
    """
    text = configured.strip()
    if match := _ROLE_ARN.fullmatch(text):
        return (
            match["account"] or match["session_account"],
            match["name"] or match["session_name"],
        )
    return (_account_id(text) if text.startswith("arn:") else "", text)


def _reached(
    documents: Sequence[Mapping[str, Any]], denies: Sequence[Grant], action: str, target: str
) -> list[tuple[str, bool]]:
    """The Allow resources that let ``action`` reach ``target``, each with whether a condition limits it.

    A resource is left out when an unconditional Deny covers it or the target.
    A policy variable in a resource may stand for anything.
    """
    found: list[tuple[str, bool]] = []
    for document in documents:
        for statement in _statements(document):
            if statement.get("Effect") != "Allow":
                continue
            if "NotAction" in statement:
                if any(_deny_covers(action, excluded) for excluded in _strings(statement["NotAction"])):
                    continue
            elif not any(_actions_overlap(pattern, action) for pattern in _strings(statement.get("Action"))):
                continue
            resources = _strings(statement.get("Resource"))
            if "NotResource" in statement:
                excluded_resources = _strings(statement["NotResource"])
                if any(_deny_covers(target, item, case_sensitive=True) for item in excluded_resources):
                    continue
                resources = ("*",)
            for raw in resources:
                resource = _POLICY_VARIABLE.sub("*", raw)
                if _actions_overlap(resource, target) and not (
                    _denied(action, (resource,), denies) or _denied(action, (target,), denies)
                ):
                    found.append((resource, "Condition" in statement))
    return found


def _granted(action: str, targets: Sequence[str], grants: Sequence[Grant]) -> bool:
    """An Allow whose action and resource globs reach ``action`` on any target; unreadable parts count."""
    for grant in grants:
        pattern = grant.action_or_role
        if grant.effect != "Allow" or not isinstance(pattern, str) or not _actions_overlap(pattern, action):
            continue
        resources = grant.resources
        if isinstance(resources, Unknown) or not resources:
            return True
        if any(_actions_overlap(resource, target) for resource in resources for target in targets):
            return True
    return False


def _denied(action: str, targets: Sequence[str], denies: Sequence[Grant]) -> bool:
    """An unconditional Deny that covers the whole action pattern on every target, whose names have case."""
    for deny in denies:
        pattern = deny.action_or_role
        resources = deny.resources
        if (
            deny.effect != "Deny"
            or not isinstance(pattern, str)
            or isinstance(resources, Unknown)
            or not _deny_covers(action, pattern)
        ):
            continue
        if _deny_is_unscoped(resources) or all(
            any(_deny_covers(target, resource, case_sensitive=True) for resource in resources)
            for target in targets
        ):
            return True
    return False


def _identity_id(identity: CiIdentity) -> str:
    if not isinstance(identity.id, str):
        raise TypeError("AWS identity ID is unavailable")
    return identity.id


def _field_unknown(label: str, unknown: Unknown) -> Unknown:
    separator = " " if unknown.reason == "permission denied" else ": "
    return Unknown(f"{label}{separator}{unknown.reason}")


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _items(value: Mapping[str, Any], key: str) -> tuple[Mapping[str, Any], ...]:
    raw = value.get(key)
    if not isinstance(raw, list):
        return ()
    return tuple(item for item in raw if isinstance(item, Mapping))


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(item for item in value if isinstance(item, str))
    return ()


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _unique(values: Any) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value))


def _datetime(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    return datetime.fromisoformat(value)


def _document(value: object) -> Mapping[str, Any] | Unknown:
    if isinstance(value, Mapping):
        return value
    if not isinstance(value, str):
        return Unknown("policy document could not be parsed")
    decoded = urllib.parse.unquote(value)
    try:
        document = json.loads(decoded)
    except json.JSONDecodeError:
        return Unknown("policy document could not be parsed")
    if not isinstance(document, Mapping):
        return Unknown("policy document could not be parsed")
    return document


def _statements(document: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    raw = document.get("Statement")
    if isinstance(raw, Mapping):
        return (raw,)
    if isinstance(raw, list):
        return tuple(item for item in raw if isinstance(item, Mapping))
    return ()


def _federated_provider_arns(document: Mapping[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    for statement in _statements(document):
        if statement.get("Effect") != "Allow":
            continue
        principal = statement.get("Principal")
        if isinstance(principal, str):
            values.extend(_strings(principal))
        else:
            values.extend(_strings(_mapping(principal).get("Federated")))
    return _unique(values)


def _condition_pairs(statement: Mapping[str, Any]) -> tuple[tuple[str, str, str], ...]:
    pairs: list[tuple[str, str, str]] = []
    for raw_operator, values in _mapping(statement.get("Condition")).items():
        operator = _text(raw_operator).split(":")[-1]
        if operator not in {"StringEquals", "StringLike"}:
            continue
        for key, raw in _mapping(values).items():
            for value in _strings(raw):
                pairs.append((operator, _text(key), value))
    return tuple(pairs)


def _statement_provider_arns(statement: Mapping[str, Any]) -> tuple[str, ...]:
    principal = statement.get("Principal")
    if isinstance(principal, str):
        return _strings(principal)
    return _strings(_mapping(principal).get("Federated"))


def _trust_values(
    document: Mapping[str, Any], suffix: str, provider_arns: Sequence[str]
) -> tuple[tuple[str, str], ...] | Unknown:
    found: list[tuple[str, str]] = []
    missing = False
    unsupported: str | None = None
    providers = set(provider_arns)
    for statement in _statements(document):
        if statement.get("Effect") != "Allow" or not set(_statement_provider_arns(statement)) & providers:
            continue
        statement_found = False
        for raw_operator, values in _mapping(statement.get("Condition")).items():
            operator = _text(raw_operator).split(":")[-1]
            for key, raw in _mapping(values).items():
                if not _text(key).endswith(f":{suffix}"):
                    continue
                statement_found = True
                if operator not in {"StringEquals", "StringLike"}:
                    unsupported = _text(raw_operator)
                    continue
                found.extend((operator, value) for value in _strings(raw))
        missing = missing or not statement_found
    if missing:
        return ()
    if unsupported is not None:
        return Unknown(f"unsupported condition operator {unsupported}")
    return tuple(found)


def _other_conditions(document: Mapping[str, Any], provider_arns: Sequence[str]) -> tuple[str, ...]:
    values: list[str] = []
    for statement in _statements(document):
        if statement.get("Effect") != "Allow" or not set(_statement_provider_arns(statement)) & set(
            provider_arns
        ):
            continue
        for _, key, value in _condition_pairs(statement):
            name = key.rsplit(":", 1)[-1]
            if name not in {"sub", "aud", "repository_id", "repository_owner_id"}:
                values.append(f"{name}:{value}")
    return _unique(values)


def _numeric_pin(
    document: Mapping[str, Any],
    claim: str,
    configured: str | None,
    provider_arns: Sequence[str],
) -> bool | Unknown:
    providers = set(provider_arns)
    relevant = tuple(
        statement
        for statement in _statements(document)
        if statement.get("Effect") == "Allow" and set(_statement_provider_arns(statement)) & providers
    )
    if not relevant:
        return False

    key = f"token.actions.githubusercontent.com:{claim}"
    for statement in relevant:
        key_values: list[str] = []
        subject_values: list[tuple[str, str]] = []
        unsupported_key_operator: str | None = None
        for raw_operator, values in _mapping(statement.get("Condition")).items():
            operator = _text(raw_operator).split(":")[-1]
            for condition_key, raw in _mapping(values).items():
                condition_key = _text(condition_key)
                if condition_key == key:
                    if operator not in {"StringEquals", "StringLike"}:
                        unsupported_key_operator = _text(raw_operator)
                    elif operator == "StringEquals" or all(
                        "*" not in value and "?" not in value for value in _strings(raw)
                    ):
                        key_values.extend(_strings(raw))
                elif condition_key.endswith(":sub") and operator in {
                    "StringEquals",
                    "StringLike",
                }:
                    subject_values.extend((operator, value) for value in _strings(raw))
        if unsupported_key_operator is not None:
            return Unknown(f"unsupported condition operator {unsupported_key_operator}")
        exact_key_values = bool(key_values) and all(_numeric_id(value) for value in key_values)
        if exact_key_values and (configured is None or all(value == configured for value in key_values)):
            continue
        exact_claim_values = bool(subject_values) and all(
            (operator == "StringEquals" or ("*" not in subject and "?" not in subject))
            and _numeric_id(_subject_claims(subject).get(claim, ""))
            and (configured is None or _subject_claims(subject).get(claim) == configured)
            for operator, subject in subject_values
        )
        if not exact_claim_values:
            return False
    return True


def _numeric_id(value: str) -> bool:
    return value.isascii() and value.isdigit()


def _subject_names_repo(subject: str, repo: str) -> bool:
    claims = _subject_claims(subject)
    return (claims.get("repo") or claims.get("repository")) == repo


def _subject_can_name_repo(subject: str, repo: str) -> bool:
    claim = _subject_claims(subject).get("repo") or _subject_claims(subject).get("repository")
    return claim is None or _iam_glob(claim, repo, case_sensitive=True)


def _subject_claims(subject: str) -> dict[str, str]:
    parts = subject.split(":")
    names = {"environment", "repo", "repository", "repository_id", "repository_owner_id"}
    return {
        parts[index]: parts[index + 1]
        for index in range(0, len(parts) - 1, 2)
        if parts[index] in names and parts[index + 1]
    }


def _subject_matches_discovery(
    _operator: str,
    subject: str,
    repo: str,
    repository_id: str | None,
    owner_id: str | None,
) -> bool:
    claims = _subject_claims(subject)
    if not _subject_can_name_repo(subject, repo):
        return False
    expected = {"repository_id": repository_id, "repository_owner_id": owner_id}
    return all(
        expected[key] is None or expected[key] == value for key, value in claims.items() if key in expected
    )


def _repo_from_subjects(subjects: Sequence[str]) -> str:
    repos = {
        repo
        for subject in subjects
        if (repo := _subject_claims(subject).get("repo") or _subject_claims(subject).get("repository"))
        and "*" not in repo
        and "?" not in repo
    }
    return repos.pop() if len(repos) == 1 else ""


def _account_id(arn: str) -> str:
    parts = arn.split(":", 5)
    return parts[4] if len(parts) > 4 else ""


def _truncated(response: Mapping[str, Any]) -> bool:
    return response.get("IsTruncated") is True or bool(response.get("Marker"))


def _policy_facts(
    documents: Sequence[Mapping[str, Any]],
) -> tuple[tuple[Grant, ...], tuple[Grant, ...], bool]:
    grants: list[Grant] = []
    denies: list[Grant] = []
    wildcard_write = False
    for document in documents:
        for statement in _statements(document):
            effect = _text(statement.get("Effect"))
            resources = _strings(statement.get("Resource"))
            actions = _strings(statement.get("Action"))
            if effect == "Allow" and "NotAction" in statement:
                actions = ("*",)
            if "NotResource" in statement and effect == "Allow":
                resources = ("*",)
            if effect == "Deny" and ("Condition" in statement or "NotResource" in statement):
                continue
            for action in actions:
                grant = Grant(action, resources, effect)
                (denies if effect == "Deny" else grants).append(grant)
                if effect == "Allow" and (
                    action == "*"
                    or action.endswith(":*")
                    or ("NotResource" in statement and _action_can_cover_writes(action))
                ):
                    wildcard_write = True
    return tuple(grants), tuple(denies), wildcard_write


def _action_can_cover_writes(action: str) -> bool:
    operation = action.partition(":")[2].casefold()
    return not operation.startswith(("describe", "get", "head", "list", "select"))


def _noncurrent_delete_days(rules: Sequence[Mapping[str, Any]]) -> int | Unknown | None:
    """Shortest age at which an enabled rule deletes noncurrent versions, if stated."""
    days: list[int] = []
    reasons: list[str] = []
    for rule in rules:
        raw = rule.get("NoncurrentVersionExpiration")
        if raw is None:
            continue
        if not isinstance(raw, Mapping):
            reasons.append("lifecycle rule has an unreadable NoncurrentVersionExpiration")
            continue
        if raw.get("NewerNoncurrentVersions") is not None:
            reasons.append("lifecycle rule uses NewerNoncurrentVersions rather than a NoncurrentDays age")
        elif type(raw.get("NoncurrentDays")) is int:
            days.append(raw["NoncurrentDays"])
        elif "NoncurrentDays" in raw:
            reasons.append("lifecycle rule has an unreadable NoncurrentDays")
        else:
            reasons.append("lifecycle rule has no NoncurrentDays")
    if days and min(days) <= 0:
        return min(days)
    if reasons:
        return Unknown("; ".join(dict.fromkeys(reasons)))
    return min(days) if days else None


def _action_covers(pattern: str, action: str) -> bool:
    return _iam_glob(pattern, action, case_sensitive=False)


def _iam_glob(pattern: str, value: str, *, case_sensitive: bool) -> bool:
    pattern = pattern.replace("[", "[[]")
    if not case_sensitive:
        pattern, value = pattern.lower(), value.lower()
    return fnmatchcase(value, pattern)


def _resource_covers_target(resources: Sequence[str], bucket: str, action: str) -> bool:
    target = f"arn:aws:s3:::{bucket}"
    if action.lower() in _OBJECT_ACTIONS:
        target += "/*"
    return any(_iam_glob(resource, target, case_sensitive=True) for resource in resources)


def _allow_resource_covers_target(resources: Sequence[str], bucket: str, action: str) -> bool:
    if _resource_covers_target(resources, bucket, action):
        return True
    if action.lower() not in _OBJECT_ACTIONS:
        return False
    for resource in resources:
        if resource == "*":
            return True
        parts = resource.split(":", 5)
        if (
            len(parts) != 6
            or parts[0] != "arn"
            or not _iam_glob(parts[1], "aws", case_sensitive=True)
            or parts[2:5] != ["s3", "", ""]
        ):
            continue
        bucket_pattern, separator, object_pattern = parts[5].partition("/")
        if separator and object_pattern and _iam_glob(bucket_pattern, bucket, case_sensitive=True):
            return True
    return False


def _documents_allow_action(
    documents: Sequence[Mapping[str, Any]], bucket: str, actions: Sequence[str]
) -> bool:
    statements = tuple(statement for document in documents for statement in _statements(document))
    for action in actions:
        allowed = any(
            statement.get("Effect") == "Allow"
            and _statement_covers(statement, bucket, action, allow_partial_object_resource=True)
            for statement in statements
        )
        denied = any(
            statement.get("Effect") == "Deny"
            and "Condition" not in statement
            and "NotResource" not in statement
            and _statement_covers(statement, bucket, action)
            for statement in statements
        )
        if allowed and not denied:
            return True
    return False


def _statement_covers(
    statement: Mapping[str, Any],
    bucket: str,
    action: str,
    *,
    allow_partial_object_resource: bool = False,
) -> bool:
    actions = _strings(statement.get("Action"))
    excluded_actions = _strings(statement.get("NotAction"))
    action_matches = any(_action_covers(pattern, action) for pattern in actions) or (
        bool(excluded_actions) and not any(_action_covers(pattern, action) for pattern in excluded_actions)
    )
    if not action_matches:
        return False
    resources = _strings(statement.get("Resource"))
    excluded_resources = _strings(statement.get("NotResource"))
    target = f"arn:aws:s3:::{bucket}"
    if action.lower() in _OBJECT_ACTIONS:
        target += "/*"
    resource_covers = (
        _allow_resource_covers_target(resources, bucket, action)
        if allow_partial_object_resource
        else _resource_covers_target(resources, bucket, action)
    )
    return resource_covers or (
        bool(excluded_resources)
        and not any(_iam_glob(excluded, target, case_sensitive=True) for excluded in excluded_resources)
    )


def _error_code(exc: Exception) -> str:
    for attribute in ("code", "error_code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, str):
            return value.lower()
    response = getattr(exc, "response", None)
    if isinstance(response, Mapping):
        error = _mapping(response.get("Error"))
        code = error.get("Code")
        if isinstance(code, str):
            return code.lower()
    text = str(exc).lower()
    return next(
        (
            code
            for code in _PERMISSION_CODES
            | _MISSING_CODES
            | _NO_LIFECYCLE_CODES
            | _NO_OBJECT_LOCK_CODES
            | _NO_BUCKET_POLICY_CODES
            if code in text
        ),
        "",
    )
