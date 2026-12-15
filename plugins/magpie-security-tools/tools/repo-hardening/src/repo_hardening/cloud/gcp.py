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

"""Normalize recorded ``vetted-op-cloud`` Google Cloud reads into the cloud contract."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .contract import (
    UNKNOWN,
    CiIdentity,
    Grant,
    MaybeUnknown,
    Permissions,
    ProviderOptional,
    SessionLimit,
    StaticCredential,
    StorageProtection,
    Trust,
    Unknown,
    _is_github_actions_issuer,
    _subject_claims,
)

type OperationRunner = Callable[[str, Mapping[str, str]], object]

_PERMISSION_CODES = frozenset(
    {
        "401",
        "403",
        "accessdenied",
        "forbidden",
        "permission_denied",
        "permissiondenied",
        "unauthenticated",
    }
)
_NOT_FOUND_CODES = frozenset({"404", "not_found", "notfound"})
_CLAUSE = re.compile(r"^\s*assertion\.([A-Za-z0-9_]+)\s*==\s*(['\"])(.*?)\2\s*$")
_REPOSITORY_ATTRIBUTE = re.compile(r"/attribute\.repository/([^/]+/[^/]+)$")
_DELETE_VERSION_ROLES = frozenset(
    {
        "roles/owner",
        "roles/editor",
        "roles/storage.admin",
        "roles/storage.objectadmin",
        "roles/storage.objectuser",
    }
)
_CHANGE_PROTECTION_ROLES = frozenset({"roles/owner", "roles/editor", "roles/storage.admin"})
_WILDCARD_ROLES = frozenset({"roles/owner", "roles/editor"})
_SESSION_LIMIT_SOURCE = "service account token lifetime"


@dataclass(frozen=True)
class _IdentityInfo:
    identity: CiIdentity
    provider: Mapping[str, Any]
    subjects: tuple[str, ...] | Unknown
    pool_id: str


class GcpAdapter:
    """Google Cloud implementation of the read-only cloud contract.

    ``runner`` is the production boundary: callers invoke ``vetted-op-cloud``
    there, while tests supply recorded JSON responses. It receives only a
    closed-catalogue operation name and its named parameters.

    ``token_lifetime_seconds`` is the access-token lifetime configured for the
    audit service account. The closed catalogue has no operation that reads
    the organization policy that extends it, so the default one-hour lifetime
    is the adapter's configuration boundary.
    """

    def __init__(
        self,
        runner: OperationRunner,
        *,
        token_lifetime_seconds: int = 3600,
    ) -> None:
        if not isinstance(token_lifetime_seconds, int) or token_lifetime_seconds <= 0:
            raise ValueError("token_lifetime_seconds must be a positive integer")
        self._runner = runner
        self._token_lifetime_seconds = token_lifetime_seconds
        self._discovered: MaybeUnknown[tuple[CiIdentity, ...]] | None = None
        self._identity_info: dict[str, _IdentityInfo] = {}
        self._permissions: dict[str, Permissions | Unknown] = {}

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]:
        if self._discovered is not None:
            return self._discovered
        pools = self._read("gcp-wif-pools-list")
        if isinstance(pools, Unknown):
            self._discovered = pools
            return pools
        github_pools: dict[str, tuple[Mapping[str, Any], tuple[str, ...]]] = {}
        for pool in _items(pools):
            pool_id = _last_segment(pool.get("name"))
            if not pool_id:
                continue
            providers = self._read("gcp-wif-providers-list", pool=pool_id)
            if isinstance(providers, Unknown):
                if providers.reason == "not found":
                    continue
                self._discovered = providers
                return providers
            for listed in _items(providers):
                provider_id = _last_segment(listed.get("name"))
                if not provider_id:
                    continue
                detail = self._read("gcp-wif-provider-describe", pool=pool_id, provider=provider_id)
                if isinstance(detail, Unknown):
                    if detail.reason == "not found":
                        continue
                    self._discovered = detail
                    return detail
                if _is_github_provider(detail):
                    github_pools[pool_id] = (detail, _provider_audiences(detail))
        if not github_pools:
            self._discovered = ()
            return self._discovered

        accounts = self._read("gcp-service-accounts-list")
        if isinstance(accounts, Unknown):
            self._discovered = accounts
            return accounts
        identities: list[CiIdentity] = []
        for account in _items(accounts):
            email = _text(account.get("email"))
            if not email:
                continue
            policy = self._read("gcp-service-account-get-iam-policy", service_account=email)
            if isinstance(policy, Unknown):
                if policy.reason == "not found":
                    continue
                self._discovered = policy
                return policy
            matching = _matching_bindings(policy, repo, github_pools)
            if not matching:
                continue
            pool_id, subjects = matching[0]
            provider = github_pools[pool_id][0]
            project = _text(account.get("projectId")) or _service_account_project(email)
            identity = CiIdentity(
                provider="gcp",
                id=email,
                display_name=_text(account.get("displayName")) or email,
                scope=project if project else UNKNOWN,
            )
            self._identity_info[email] = _IdentityInfo(
                identity=identity,
                provider=provider,
                subjects=tuple(dict.fromkeys(subjects)),
                pool_id=pool_id,
            )
            identities.append(identity)
        self._discovered = tuple(identities)
        return self._discovered

    def get_trust(self, identity: CiIdentity) -> MaybeUnknown[Trust]:
        info = self._info(identity)
        if info is None:
            return Unknown("identity was not discovered")
        oidc = info.provider.get("oidc")
        if not isinstance(oidc, Mapping):
            return Unknown("provider has no OIDC configuration")
        issuer = _text(oidc.get("issuerUri")) or UNKNOWN
        audiences = _texts(oidc.get("allowedAudiences"))
        if not audiences:
            audiences = Unknown("provider does not record allowed audiences")
        exact, extra = _parse_condition(info.provider.get("attributeCondition"))
        subjects = info.subjects
        subject_list = () if isinstance(subjects, Unknown) else subjects
        subject_claims = [_subject_claims(subject) for subject in subject_list]
        environment_from_subjects = bool(subject_list) and all(
            claims is not None and claims.get("environment") for claims in subject_claims
        )
        environment_pinned: MaybeUnknown[bool] = (
            True
            if environment_from_subjects or "environment" in exact
            else _pin_from_condition(info.provider.get("attributeCondition"), "environment", subject_claims)
        )
        repository_id_pinned = _pin_from_condition(
            info.provider.get("attributeCondition"),
            "repository_id",
            subject_claims,
            exact_value=exact.get("repository_id"),
        )
        owner_id_pinned = _pin_from_condition(
            info.provider.get("attributeCondition"),
            "repository_owner_id",
            subject_claims,
            exact_value=exact.get("repository_owner_id"),
        )
        if isinstance(subjects, Unknown):
            environment_pinned = Unknown(subjects.reason)
        other = [
            f"{key}:{value}"
            for key, value in exact.items()
            if key not in {"environment", "repository_id", "repository_owner_id"}
        ]
        other.extend(extra)
        return Trust(
            issuer=issuer,
            audiences=audiences,
            subjects=subjects,
            environment_pinned=environment_pinned,
            repository_id_pinned=repository_id_pinned,
            owner_id_pinned=owner_id_pinned,
            other_conditions=tuple(dict.fromkeys(other)),
        )

    def get_static_credentials(self, identity: CiIdentity) -> MaybeUnknown[Sequence[StaticCredential]]:
        email = _identity_email(identity)
        if email is None:
            return Unknown("identity ID is unreadable")
        response = self._read("gcp-service-account-keys-list", service_account=email)
        if isinstance(response, Unknown):
            return response
        credentials: list[StaticCredential] = []
        for key in _items(response):
            key_id = _text(key.get("keyId")) or _last_segment(key.get("name"))
            if not key_id:
                continue
            created = _parse_timestamp(key.get("validAfterTime"))
            credentials.append(
                StaticCredential(
                    kind="service account key",
                    id=key_id,
                    created=created,
                    last_used=None,
                )
            )
        return tuple(credentials)

    def get_permissions(self, identity: CiIdentity) -> MaybeUnknown[Permissions]:
        email = _identity_email(identity)
        if email is None:
            return Unknown("identity ID is unreadable")
        cached = self._permissions.get(email)
        if cached is not None:
            return cached
        response = self._read("gcp-project-get-iam-policy")
        if isinstance(response, Unknown):
            self._permissions[email] = response
            return response
        member = f"serviceAccount:{email}"
        project = identity.scope if isinstance(identity.scope, str) else ""
        resources = (f"projects/{project}",) if project else ("*",)
        grants: list[Grant] = []
        for binding in _bindings(response):
            role = _text(binding.get("role"))
            members = binding.get("members")
            if not role or not isinstance(members, list) or member not in members:
                continue
            grants.append(Grant(action_or_role=role, resources=resources, effect="Allow"))
        permissions = Permissions(
            grants=tuple(grants),
            denies=(),
            wildcard_write=any(
                _is_wildcard_role(role) for grant in grants if isinstance((role := grant.action_or_role), str)
            ),
        )
        self._permissions[email] = permissions
        return permissions

    def get_session_limit(self, identity: CiIdentity) -> MaybeUnknown[SessionLimit]:
        source = (
            _SESSION_LIMIT_SOURCE
            if self._token_lifetime_seconds == 3600
            else "configured service account token lifetime"
        )
        return SessionLimit(max_seconds=self._token_lifetime_seconds, source=source)

    def get_storage_protection(self, target: str) -> MaybeUnknown[StorageProtection]:
        if not target.startswith("gs://") or len(target) == len("gs://"):
            return Unknown(f"storage target {target!r} is not a Cloud Storage bucket")
        bucket_name = target.removeprefix("gs://").split("/", 1)[0]
        if not bucket_name:
            return Unknown(f"storage target {target!r} is not a Cloud Storage bucket")
        response = self._read("gcp-storage-bucket-describe", gcs_bucket=bucket_name)
        if isinstance(response, Unknown):
            return response
        if not isinstance(response, Mapping):
            return Unknown("Cloud Storage bucket response is not an object")
        versioning_data = response.get("versioning")
        if isinstance(versioning_data, Mapping):
            versioning: MaybeUnknown[bool] = bool(versioning_data.get("enabled"))
        elif versioning_data is None:
            versioning = False
        else:
            versioning = Unknown("bucket versioning response is not an object")
        retention = response.get("retentionPolicy")
        soft_delete = response.get("softDeletePolicy")
        retention_seconds = (
            _positive_seconds(retention.get("retentionPeriod")) if isinstance(retention, Mapping) else 0
        )
        soft_delete_seconds = (
            _positive_seconds(soft_delete.get("retentionDurationSeconds"))
            if isinstance(soft_delete, Mapping)
            else 0
        )
        seconds = retention_seconds or soft_delete_seconds
        retention_days = max(1, seconds // 86400) if seconds > 0 else 0
        delete_protection = bool(
            (isinstance(retention, Mapping) and retention.get("isLocked")) or soft_delete_seconds > 0
        )
        lifecycle = response.get("lifecycle")
        rules = lifecycle.get("rule") if isinstance(lifecycle, Mapping) else None
        owner_hint = "bucket lifecycle configuration" if isinstance(rules, list) and rules else None
        delete_versions = self._ci_capability(_DELETE_VERSION_ROLES, "objects.delete")
        change_protection = self._ci_capability(_CHANGE_PROTECTION_ROLES, "buckets.update")
        return StorageProtection(
            versioning=versioning,
            retention_days=retention_days,
            delete_protection=delete_protection,
            ci_can_delete_versions=delete_versions,
            ci_can_change_protection=change_protection,
            lifecycle_owner_hint=owner_hint,
        )

    def last_used(self, identity: CiIdentity) -> ProviderOptional[datetime]:
        return None

    def _info(self, identity: CiIdentity) -> _IdentityInfo | None:
        return self._identity_info.get(identity.id if isinstance(identity.id, str) else "")

    def _ci_capability(
        self,
        roles: frozenset[str],
        action_fragment: str,
    ) -> MaybeUnknown[bool]:
        if not self._identity_info:
            return Unknown("CI identities were not discovered")
        for email in self._identity_info:
            identity = self._identity_info[email].identity
            permissions = self.get_permissions(identity)
            if isinstance(permissions, Unknown):
                return Unknown(f"permissions for {email} are unreadable: {permissions.reason}")
            grants = permissions.grants
            if isinstance(grants, Unknown):
                return Unknown(f"grants for {email} are unreadable: {grants.reason}")
            for grant in grants:
                role = grant.action_or_role
                if not isinstance(role, str):
                    return Unknown(f"grant role for {email} is unreadable")
                normalized = role.casefold()
                if normalized in roles or normalized in {"*", "roles/*"}:
                    return True
                if action_fragment in normalized:
                    return True
        return False

    def _read(self, operation: str, **params: str) -> Any:
        try:
            return self._runner(operation, params)
        except Exception as exc:
            code = _error_code(exc)
            normalized = code.casefold()
            if normalized in _PERMISSION_CODES:
                return Unknown(f"{operation} permission denied")
            if normalized in _NOT_FOUND_CODES:
                return Unknown("not found")
            return Unknown(f"GCP error {code}")


def _error_code(exc: Exception) -> str:
    for attribute in ("code", "status", "reason"):
        value = getattr(exc, attribute, None)
        if value is None or value == "":
            continue
        if isinstance(value, (str, int)):
            return str(value)
    return type(exc).__name__


def _items(value: object) -> tuple[Mapping[str, Any], ...]:
    if isinstance(value, Mapping):
        value = [value]
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, Mapping))


def _bindings(value: object) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(value, Mapping):
        return ()
    bindings = value.get("bindings")
    return tuple(item for item in bindings if isinstance(item, Mapping)) if isinstance(bindings, list) else ()


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _last_segment(value: object) -> str | None:
    text = _text(value)
    return text.rsplit("/", 1)[-1] if text else None


def _identity_email(identity: CiIdentity) -> str | None:
    return identity.id if isinstance(identity.id, str) and identity.id else None


def _service_account_project(email: str) -> str | None:
    domain = email.rsplit("@", 1)[-1]
    return (
        domain.removesuffix(".iam.gserviceaccount.com")
        if domain.endswith(".iam.gserviceaccount.com")
        else None
    )


def _is_github_provider(detail: Mapping[str, Any]) -> bool:
    oidc = detail.get("oidc")
    if not isinstance(oidc, Mapping):
        return False
    issuer = _text(oidc.get("issuerUri"))
    return bool(issuer and _is_github_actions_issuer(issuer))


def _provider_audiences(detail: Mapping[str, Any]) -> tuple[str, ...]:
    oidc = detail.get("oidc")
    return _texts(oidc.get("allowedAudiences")) if isinstance(oidc, Mapping) else ()


def _texts(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(text for item in value if (text := _text(item)))


def _matching_bindings(
    policy: object,
    repo: str,
    github_pools: Mapping[str, tuple[Mapping[str, Any], tuple[str, ...]]],
) -> list[tuple[str, list[str]]]:
    matches: list[tuple[str, list[str]]] = []
    for binding in _bindings(policy):
        if binding.get("role") != "roles/iam.workloadIdentityUser":
            continue
        members = binding.get("members")
        if not isinstance(members, list):
            continue
        for member in members:
            member_text = _text(member)
            if not member_text:
                continue
            pool_id = _member_pool(member_text)
            if pool_id is None or pool_id not in github_pools:
                continue
            if _member_matches_repo(member_text, repo):
                subjects = [
                    subject
                    for other in members
                    if (subject := _subject_from_member(_text(other) or "")) is not None
                    and _subject_matches_repo(subject, repo)
                ]
                matches.append((pool_id, subjects))
                break
    return matches


def _member_pool(member: str) -> str | None:
    if "://iam.googleapis.com/" not in member:
        return None
    path = member.split("://iam.googleapis.com/", 1)[1]
    marker = "/workloadIdentityPools/"
    if marker not in path:
        return None
    return path.split(marker, 1)[1].split("/", 1)[0]


def _member_matches_repo(member: str, repo: str) -> bool:
    if match := _REPOSITORY_ATTRIBUTE.search(member):
        return match.group(1) == repo
    subject = _subject_from_member(member)
    return subject is not None and _subject_matches_repo(subject, repo)


def _subject_from_member(member: str) -> str | None:
    marker = "/subject/"
    return member.split(marker, 1)[1] if "://iam.googleapis.com/" in member and marker in member else None


def _subject_matches_repo(subject: str, repo: str) -> bool:
    claims = _subject_claims(subject)
    return bool(claims and claims.get("repo") == repo)


def _parse_condition(value: object) -> tuple[dict[str, str], list[str]]:
    text = _text(value)
    if not text:
        return {}, []
    exact: dict[str, str] = {}
    extra: list[str] = []
    for clause in text.split("&&"):
        clause = clause.strip()
        match = _CLAUSE.match(clause)
        if match:
            exact[match.group(1)] = match.group(3)
        elif clause:
            extra.append(clause)
    return exact, extra


def _pin_from_condition(
    raw_condition: object,
    claim: str,
    subject_claims: Sequence[Mapping[str, str] | None],
    *,
    exact_value: str | None = None,
) -> MaybeUnknown[bool]:
    if exact_value is not None:
        return bool(exact_value)
    text = _text(raw_condition) or ""
    if re.search(rf"assertion\.{claim}\b", text):
        if re.search(rf"assertion\.{claim}\s*==", text):
            return False
        return Unknown(f"trust condition for {claim} is not an exact equality")
    return bool(subject_claims and all(claims is not None and claims.get(claim) for claims in subject_claims))


def _parse_timestamp(value: object) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _positive_seconds(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return 0


def _is_wildcard_role(role: str) -> bool:
    normalized = role.casefold()
    return "*" in normalized or normalized in _WILDCARD_ROLES
