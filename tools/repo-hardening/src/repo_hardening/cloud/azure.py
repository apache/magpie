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


class AzureRunner(Protocol):
    """Callable contract for ``vetted-op-cloud`` Azure reads."""

    def __call__(self, op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any: ...


_WRITE_ROLE_KEYWORDS = ("contributor", "owner", "administrator", "admin", "write", "editor")


class AzureCommandError(RuntimeError):
    """Raised when a ``vetted-op-cloud`` Azure call fails."""

    def __init__(self, message: str, *, permission_denied: bool = False) -> None:
        super().__init__(message)
        self.permission_denied = permission_denied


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
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip() or f"vetted-op-cloud {op} failed"
        lowered = stderr.lower()
        denied = any(
            token in lowered
            for token in (
                "authorizationfailed",
                "forbidden",
                "permission",
                "insufficient privileges",
                "access denied",
            )
        )
        raise AzureCommandError(stderr, permission_denied=denied)
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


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


def _is_github_repo_subject(subject: str, repo: str) -> bool:
    return subject.startswith(f"repo:{repo}:")


def _subject_pins_environment(subject: str) -> bool:
    return ":environment:" in subject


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
    ) -> None:
        self._identities = {spec.id: spec for spec in identities}
        self._storage_rgs = dict(storage_resource_groups or {})
        self._scope = scope
        self._runner = runner or default_azure_runner

    def _call(self, op: str, params: Mapping[str, str]) -> Any | Unknown:
        try:
            return self._runner(op, params, scope=self._scope)
        except AzureCommandError as exc:
            if exc.permission_denied:
                return Unknown(str(exc))
            raise

    def _federated_credentials(self, spec: AzureIdentitySpec) -> list[dict[str, Any]] | Unknown:
        if spec.kind == "managed-identity":
            raw = self._call(
                "az-identity-federated-credential-list",
                {"identity": spec.display_name, "resource_group": spec.resource_group},
            )
        else:
            raw = self._call("az-ad-app-federated-credential-list", {"app_id": spec.id})
        if isinstance(raw, Unknown):
            return raw
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict)]

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]:
        discovered: list[CiIdentity] = []
        for spec in self._identities.values():
            creds = self._federated_credentials(spec)
            if isinstance(creds, Unknown):
                return creds
            if any(
                isinstance(cred.get("subject"), str) and _is_github_repo_subject(cred["subject"], repo)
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
        issuers = {str(c["issuer"]) for c in creds if isinstance(c.get("issuer"), str)}
        if len(issuers) > 1:
            return Unknown(f"multiple federated credential issuers: {', '.join(sorted(issuers))}")
        issuer = next(iter(issuers), "")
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
        repo_id_pinned = bool(subjects) and all(
            "repository_id" in (_subject_claims(s) or {}) for s in subjects
        )
        owner_id_pinned = bool(subjects) and all(
            "repository_owner_id" in (_subject_claims(s) or {}) for s in subjects
        )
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
        if spec is None or spec.kind == "managed-identity":
            return ()
        passwords = self._call("az-ad-app-credential-list", {"app_id": spec.id})
        if isinstance(passwords, Unknown):
            return passwords
        certs = self._call("az-ad-app-certificate-list", {"app_id": spec.id})
        if isinstance(certs, Unknown):
            return certs
        records: list[StaticCredential] = []
        for kind, items in (("password", passwords), ("certificate", certs)):
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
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
        if not isinstance(raw, list):
            return Permissions(
                grants=(), denies=Unknown("deny assignments are not read"), wildcard_write=False
            )
        grants: list[Grant] = []
        wildcard_write = False
        for item in raw:
            if not isinstance(item, dict):
                continue
            role_name = str(item.get("roleDefinitionName") or "")
            scope = str(item.get("scope") or "")
            grants.append(
                Grant(action_or_role=role_name, resources=(scope,) if scope else (), effect="allow")
            )
            lowered = role_name.lower()
            lowered_scope = scope.lower()
            if any(word in lowered for word in _WRITE_ROLE_KEYWORDS) and (
                scope == "/"
                or lowered_scope.startswith("/providers/microsoft.management/managementgroups/")
                or (lowered_scope.startswith("/subscriptions/") and "/resourcegroups/" not in lowered_scope)
            ):
                wildcard_write = True
        return Permissions(
            grants=tuple(grants),
            denies=Unknown("deny assignments are not read"),
            wildcard_write=wildcard_write,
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
            return UNKNOWN
        versioning = raw.get("isVersioningEnabled")
        versioning_enabled = bool(versioning) if versioning is not None else None
        retention = raw.get("deleteRetentionPolicy")
        soft_delete_days: int | None = None
        delete_protection: bool | None = None
        if isinstance(retention, dict):
            delete_protection = bool(retention.get("enabled"))
            days = retention.get("days")
            if isinstance(days, int):
                soft_delete_days = days
        retention_days: ProviderOptional[int]
        if versioning_enabled:
            retention_days = Unknown("lifecycle management and immutability rules are not read")
        elif delete_protection is False:
            retention_days = 0
        else:
            retention_days = soft_delete_days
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
