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

"""Azure cloud adapter implementing :class:`repo_hardening.cloud.contract.CloudAdapter`."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from repo_hardening.cloud.contract import (
    NOT_CONFIGURED,
    UNKNOWN,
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
    Unknown,
    _subject_claims,
)

CATALOGUE_OPERATIONS = frozenset(
    {
        "az-identity-federated-credential-list",
        "az-ad-app-federated-credential-list",
        "az-ad-app-credential-list",
        "az-ad-app-certificate-list",
        "az-role-assignment-list",
        "az-storage-blob-service-properties-show",
    }
)

_EXIT_USAGE = 2
_EXIT_POLICY = 3

_PERMISSION_TOKENS = (
    "authorizationfailed",
    "authorization_requestdenied",
    "forbidden",
    "permission",
    "insufficient privileges",
    "access denied",
    "unauthorized",
)
_NOT_FOUND_TOKENS = ("resourcenotfound", "notfound", "not found")
_WRITE_ROLE_KEYWORDS = ("contributor", "owner", "administrator", "admin", "write", "editor")
_READ_ONLY_ROLES = frozenset({"acrpull"})
_READ_ONLY_SUFFIXES = ("reader", "viewer", "auditor")


class AzureRunner(Protocol):
    """Callable contract for ``vetted-op-cloud`` Azure reads."""

    def __call__(self, op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        pass


class AzureCommandError(RuntimeError):
    """Raised when a ``vetted-op-cloud`` Azure call fails."""

    def __init__(self, message: str, *, permission_denied: bool = False, kind: str = "failed") -> None:
        super().__init__(message)
        self.permission_denied = permission_denied
        self.kind = "permission" if permission_denied and kind == "failed" else kind


def default_azure_runner(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
    """Invoke ``vetted-op-cloud`` for one Azure read operation."""
    project_dir = os.path.expanduser("~/.claude/magpie/vetted-ops")
    cmd = [
        "uv",
        "run",
        "--project",
        project_dir,
        "vetted-op-cloud",
        "--caller",
        "repo-hardening-audit",
        *(("--scope", scope) if scope else ()),
        op,
        *(f"{key}={value}" for key, value in params.items()),
    ]
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise AzureCommandError(f"could not start vetted-op-cloud: {exc}", kind="failed") from None
    if proc.returncode != 0:
        stderr = (
            proc.stderr.strip() or proc.stdout.strip() or f"vetted-op-cloud {op} exited {proc.returncode}"
        )
        if proc.returncode in (_EXIT_USAGE, _EXIT_POLICY):
            raise AzureCommandError(stderr, kind="refused")
        lowered = stderr.lower()
        if any(token in lowered for token in _PERMISSION_TOKENS) or " 403" in lowered:
            raise AzureCommandError(stderr, permission_denied=True, kind="permission")
        if any(token in lowered for token in _NOT_FOUND_TOKENS):
            raise AzureCommandError(stderr, kind="not_found")
        raise AzureCommandError(stderr, kind="failed")
    if not proc.stdout.strip():
        raise AzureCommandError(f"{op} output could not be parsed", kind="unparsable")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise AzureCommandError(f"{op} output could not be parsed", kind="unparsable") from None


def _parse_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _is_github_repo_subject(
    subject: str,
    repo: str,
    repository_id: str | None = None,
) -> bool:
    claims = _subject_claims(subject)
    if claims is not None:
        if "repo" in claims:
            return claims["repo"] == repo
        if "repository_id" in claims:
            return repository_id is None or claims["repository_id"] == repository_id
        if "job_workflow_ref" in claims:
            return claims["job_workflow_ref"].startswith(f"{repo}/")
        if "repository_owner" in claims:
            return claims["repository_owner"] == repo.partition("/")[0]
        return False
    return subject.startswith(f"repo:{repo}:") or subject == f"repo:{repo}"


def _subject_pins_environment(subject: str) -> bool:
    claims = _subject_claims(subject)
    return claims is not None and bool(claims.get("environment"))


def _claims_pin_numeric(subjects: Sequence[str], claim: str, expected: str | None = None) -> bool:
    if not subjects:
        return False
    for subject in subjects:
        claims = _subject_claims(subject)
        value = claims.get(claim) if claims is not None else None
        if not value or not value.isdigit():
            return False
        if expected is not None and value != expected:
            return False
    return True


def _is_broad_scope(scope: str) -> bool:
    lowered = scope.lower()
    return (
        scope == "/"
        or lowered.startswith("/providers/microsoft.management/managementgroups/")
        or (lowered.startswith("/subscriptions/") and "/resourcegroups/" not in lowered)
    )


def _is_known_read_only_role(role_name: str) -> bool:
    lowered = role_name.strip().lower()
    if lowered in _READ_ONLY_ROLES:
        return True
    return any(lowered == suffix or lowered.endswith(f" {suffix}") for suffix in _READ_ONLY_SUFFIXES)


@dataclass(frozen=True)
class AzureIdentitySpec:
    """Known Azure identity metadata passed into :class:`AzureAdapter`."""

    id: str
    display_name: str
    scope: str
    kind: str = "app"  # "app" (Entra app registration) or "managed-identity"
    resource_group: str = ""
    assignee: str = ""


class AzureAdapter:
    """Read-only Azure adapter backed by ``vetted-op-cloud``."""

    def __init__(
        self,
        *,
        identities: Sequence[AzureIdentitySpec] = (),
        storage_resource_groups: Mapping[str, str] | None = None,
        scope: str | None = None,
        runner: AzureRunner | None = None,
        repository_id: str | None = None,
        repository_owner_id: str | None = None,
    ) -> None:
        self._identities = {spec.id: spec for spec in identities}
        self._storage_rgs = dict(storage_resource_groups or {})
        self._scope = scope
        self._runner = runner or default_azure_runner
        self._repository_id = repository_id
        self._repository_owner_id = repository_owner_id

    def _call(self, op: str, params: Mapping[str, str]) -> Any | Unknown:
        if op not in CATALOGUE_OPERATIONS:
            raise ValueError(f"{op} is not a catalogue read this adapter uses")
        try:
            return self._runner(op, params, scope=self._scope)
        except AzureCommandError as exc:
            return Unknown(str(exc))

    def _federated_credentials(self, spec: AzureIdentitySpec) -> list[dict[str, Any]] | Unknown:
        if spec.kind == "managed-identity":
            if not spec.resource_group:
                return Unknown(f"managed identity {spec.display_name!r} is missing resource_group")
            op = "az-identity-federated-credential-list"
            raw = self._call(op, {"identity": spec.display_name, "resource_group": spec.resource_group})
        else:
            op = "az-ad-app-federated-credential-list"
            raw = self._call(op, {"app_id": spec.id})
        if isinstance(raw, Unknown):
            return raw
        if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
            return Unknown(f"{op} output could not be parsed")
        return raw

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]:
        discovered: list[CiIdentity] = []
        for spec in self._identities.values():
            creds = self._federated_credentials(spec)
            if isinstance(creds, Unknown):
                return creds
            if any(
                isinstance(cred.get("subject"), str)
                and _is_github_repo_subject(cred["subject"], repo, self._repository_id)
                for cred in creds
            ):
                discovered.append(
                    CiIdentity(
                        provider="azure",
                        id=spec.id,
                        display_name=spec.display_name,
                        scope=spec.scope,
                    )
                )
        return tuple(discovered)

    def get_trust(self, identity: CiIdentity) -> MaybeUnknown[Trust]:
        if isinstance(identity.id, Unknown):
            return UNKNOWN
        spec = self._identities.get(identity.id)
        if spec is None:
            return NOT_CONFIGURED
        creds = self._federated_credentials(spec)
        if isinstance(creds, Unknown):
            return creds
        if not creds:
            return NOT_CONFIGURED
        raw_issuers = [cred.get("issuer") for cred in creds]
        if any(not isinstance(iss, str) or not iss.strip() for iss in raw_issuers):
            return Unknown("a federated credential is missing its issuer")
        if any(not isinstance(cred.get("subject"), str) or not cred["subject"] for cred in creds):
            return Unknown("a federated credential is missing its subject")
        if any(not isinstance(cred.get("audiences"), list | None) for cred in creds):
            return Unknown("a federated credential has malformed audiences")
        issuers = {str(iss) for iss in raw_issuers}
        if len(issuers) > 1:
            return Unknown(f"multiple federated credential issuers: {', '.join(sorted(issuers))}")
        issuer = next(iter(issuers))
        audiences: list[str] = []
        subjects: list[str] = []
        for cred in creds:
            for aud in cred.get("audiences") or ():
                if isinstance(aud, str) and aud not in audiences:
                    audiences.append(aud)
            subj = cred.get("subject")
            if isinstance(subj, str) and subj not in subjects:
                subjects.append(subj)
        env_pinned = bool(subjects) and all(_subject_pins_environment(s) for s in subjects)
        repo_id_pinned = _claims_pin_numeric(subjects, "repository_id", self._repository_id)
        owner_id_pinned = _claims_pin_numeric(subjects, "repository_owner_id", self._repository_owner_id)
        return Trust(
            issuer=issuer,
            audiences=tuple(audiences),
            subjects=tuple(subjects),
            environment_pinned=env_pinned,
            repository_id_pinned=repo_id_pinned,
            owner_id_pinned=owner_id_pinned,
            other_conditions=(),
        )

    def get_static_credentials(self, identity: CiIdentity) -> MaybeUnknown[Sequence[StaticCredential]]:
        if isinstance(identity.id, Unknown):
            return UNKNOWN
        spec = self._identities.get(identity.id)
        if spec is None:
            return NOT_CONFIGURED
        if spec.kind == "managed-identity":
            return ()
        passwords = self._call("az-ad-app-credential-list", {"app_id": spec.id})
        if isinstance(passwords, Unknown):
            return passwords
        if not isinstance(passwords, list) or not all(isinstance(item, dict) for item in passwords):
            return Unknown("az-ad-app-credential-list output could not be parsed")
        certs = self._call("az-ad-app-certificate-list", {"app_id": spec.id})
        if isinstance(certs, Unknown):
            return certs
        if not isinstance(certs, list) or not all(isinstance(item, dict) for item in certs):
            return Unknown("az-ad-app-certificate-list output could not be parsed")
        now = datetime.now(UTC)
        records: list[StaticCredential] = []
        for kind, items in (("password", passwords), ("certificate", certs)):
            for item in items:
                expires = _parse_datetime(item.get("endDateTime"))
                if expires is not None and expires <= now:
                    continue
                key_id = str(item.get("keyId") or "")
                records.append(
                    StaticCredential(
                        kind=kind,
                        id=key_id,
                        created=_parse_datetime(item.get("startDateTime")),
                        last_used=None,
                    )
                )
        return tuple(records)

    def get_permissions(self, identity: CiIdentity) -> MaybeUnknown[Permissions]:
        if isinstance(identity.id, Unknown):
            return UNKNOWN
        spec = self._identities.get(identity.id)
        if spec is None or not spec.assignee:
            return Unknown("missing principal assignee object ID")
        raw = self._call("az-role-assignment-list", {"assignee": spec.assignee})
        if isinstance(raw, Unknown):
            return raw
        if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
            return Unknown("az-role-assignment-list output could not be parsed")
        grants: list[Grant] = []
        wildcard_write = False
        unrecognized_broad_roles: list[str] = []
        for item in raw:
            role_name = str(item.get("roleDefinitionName") or "")
            scope = str(item.get("scope") or "")
            if not role_name or not scope:
                return Unknown("az-role-assignment-list output could not be parsed")
            grants.append(
                Grant(action_or_role=role_name, resources=(scope,) if scope else (), effect="allow")
            )
            if not _is_broad_scope(scope):
                continue
            lowered = role_name.lower()
            if any(word in lowered for word in _WRITE_ROLE_KEYWORDS):
                wildcard_write = True
            elif role_name and not _is_known_read_only_role(role_name):
                unrecognized_broad_roles.append(role_name)
        wildcard_result: MaybeUnknown[bool]
        if wildcard_write:
            wildcard_result = True
        elif unrecognized_broad_roles:
            wildcard_result = Unknown(
                f"role permissions at broad scope are not readable: {', '.join(unrecognized_broad_roles)}"
            )
        else:
            wildcard_result = False
        return Permissions(
            grants=tuple(grants),
            denies=Unknown("deny assignments are not read"),
            wildcard_write=wildcard_result,
        )

    def get_session_limit(self, identity: CiIdentity) -> MaybeUnknown[SessionLimit]:
        return SessionLimit(
            max_seconds=Unknown("Entra ID token lifetime policy not readable via vetted-op-cloud"),
            source="entra-id",
        )

    def get_storage_protection(self, target: str) -> MaybeUnknown[StorageProtection]:
        resource_group = self._storage_rgs.get(target, "")
        if not resource_group:
            return NOT_CONFIGURED
        raw = self._call(
            "az-storage-blob-service-properties-show",
            {"storage_account": target, "resource_group": resource_group},
        )
        if isinstance(raw, Unknown):
            return raw
        if not isinstance(raw, dict):
            return Unknown("az-storage-blob-service-properties-show output could not be parsed")
        versioning = raw.get("isVersioningEnabled")
        versioning_enabled = versioning if isinstance(versioning, bool) else None
        retention = raw.get("deleteRetentionPolicy")
        soft_delete_days: int | None = None
        delete_protection: bool | None = None
        if isinstance(retention, dict):
            enabled = retention.get("enabled")
            if isinstance(enabled, bool):
                delete_protection = enabled
            days = retention.get("days")
            if isinstance(days, int) and not isinstance(days, bool):
                soft_delete_days = days
        retention_days: ProviderOptional[int]
        if versioning_enabled is True:
            retention_days = Unknown("lifecycle management and immutability rules are not read")
        elif versioning_enabled is False:
            retention_days = 0 if delete_protection is False else soft_delete_days
        else:
            retention_days = Unknown("storage versioning is not reported")
        return StorageProtection(
            versioning=versioning_enabled,
            retention_days=retention_days,
            delete_protection=delete_protection,
            # Derived from RBAC / IaC in T20b rather than blob-service-properties.
            ci_can_delete_versions=None,
            ci_can_change_protection=None,
            lifecycle_owner_hint=None,
        )

    def last_used(self, identity: CiIdentity) -> ProviderOptional[datetime]:
        return None

    def get_audit_logging(self, publishing_targets: Sequence[str]) -> MaybeUnknown[AuditLogging]:
        return Unknown("not implemented")
