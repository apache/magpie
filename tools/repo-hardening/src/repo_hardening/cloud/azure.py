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
import re
import subprocess
from collections.abc import Iterable, Mapping, Sequence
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

#: The vetted-ops caller whose grant the repo-hardening audit's cloud reads use.
CALLER = "repo-hardening-audit"
#: The vetted-ops launcher, which runs the dispatchers on the protected uv cache.
VETTED_OPS_LAUNCHER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
DISPATCHER = (VETTED_OPS_LAUNCHER, "vetted-op-cloud")

CATALOGUE_OPERATIONS = frozenset(
    {
        "az-identity-federated-credential-list",
        "az-ad-app-federated-credential-list",
        "az-ad-app-credential-list",
        "az-ad-app-certificate-list",
        "az-role-assignment-list",
        "az-storage-blob-service-properties-show",
        "az-monitor-diagnostic-settings-subscription-list",
        "az-monitor-diagnostic-settings-list",
        "az-storage-account-show",
        "az-storage-container-immutability-policy-show",
        "az-ad-app-show",
        "az-identity-show",
    }
)

_SUBSCRIPTION_SETTINGS = "az-monitor-diagnostic-settings-subscription-list"
_RESOURCE_SETTINGS = "az-monitor-diagnostic-settings-list"
_ACCOUNT_SHOW = "az-storage-account-show"
_APP_SHOW = "az-ad-app-show"
_IDENTITY_SHOW = "az-identity-show"
_CONTAINER_POLICY = "az-storage-container-immutability-policy-show"

# Every activity-log category; H-CL-13 needs each one sent to a storage account.
_ACTIVITY_LOG_CATEGORIES = (
    "Administrative",
    "Security",
    "ServiceHealth",
    "Alert",
    "Recommendation",
    "Policy",
    "Autoscale",
    "ResourceHealth",
)
# A management-group diagnostic setting exports only these categories of its subscriptions.
_MANAGEMENT_GROUP_CATEGORIES = frozenset({"Administrative", "Policy"})
# Azure Monitor writes activity logs to this container, and resource logs to insights-logs-<category>.
_ACTIVITY_LOG_CONTAINER = "insights-activity-logs"
_KEY_VAULT_CATEGORY = "AuditEvent"
_STORAGE_WRITE_CATEGORY = "StorageWrite"
# Category groups that include a resource's audit categories (AuditEvent, StorageWrite).
_AUDIT_CATEGORY_GROUPS = frozenset({"audit", "alllogs"})
# The one category group that covers every activity-log category.
_ACTIVITY_CATEGORY_GROUPS = frozenset({"alllogs"})

_DIAGNOSTIC_ACTIONS = (
    "Microsoft.Insights/diagnosticSettings/write",
    "Microsoft.Insights/diagnosticSettings/delete",
)
_CONTAINER_POLICY_ACTIONS = tuple(
    f"Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies/{action}"
    for action in ("write", "delete", "extend/action", "lock/action")
)
_DESTINATION_ACTIONS = (
    *_CONTAINER_POLICY_ACTIONS,
    # Account-level (version-level) immutability is a storage-account property.
    "Microsoft.Storage/storageAccounts/write",
)
_ROLE_ASSIGNMENT_WRITE = "Microsoft.Authorization/roleAssignments/write"
_LOG_DISABLING_PERMISSIONS = (*_DIAGNOSTIC_ACTIONS, *_DESTINATION_ACTIONS, _ROLE_ASSIGNMENT_WRITE)
# Built-in roles, by lowercased name, and the log-disabling actions each grants.
_LOG_DISABLING_ROLES: dict[str, tuple[str, ...]] = {
    "owner": _LOG_DISABLING_PERMISSIONS,
    "contributor": (*_DIAGNOSTIC_ACTIONS, *_DESTINATION_ACTIONS),
    "storage account contributor": (*_DIAGNOSTIC_ACTIONS, *_DESTINATION_ACTIONS),
    "monitoring contributor": _DIAGNOSTIC_ACTIONS,
    "log analytics contributor": _DIAGNOSTIC_ACTIONS,
    # Its blobServices/containers/* actions include the containers' immutability policies.
    "storage blob data owner": _CONTAINER_POLICY_ACTIONS,
    "user access administrator": (_ROLE_ASSIGNMENT_WRITE,),
    "role based access control administrator": (_ROLE_ASSIGNMENT_WRITE,),
}
# Built-in read-only roles, by exact lowercased name: a custom role may be called "Release Reader".
_READ_ONLY_ROLES = frozenset(
    {
        "reader",
        "acrpull",
        "billing reader",
        "cost management reader",
        "key vault reader",
        "log analytics reader",
        "monitoring reader",
        "security reader",
        "storage blob data reader",
        "storage queue data reader",
        "storage table data reader",
    }
)
# Built-in roles, by exact lowercased name, that grant none of those actions.
_NO_LOGGING_ROLES = _READ_ONLY_ROLES | frozenset(
    {
        "storage blob data contributor",
        "storage blob delegator",
        "key vault secrets user",
        "key vault secrets officer",
        "key vault crypto user",
        "key vault certificates officer",
        "key vault administrator",
        "key vault crypto officer",
        "acrpush",
    }
)
# Built-in roles, by exact lowercased name, that let their holder act as a managed identity:
# add a federated credential to it, or attach it to a resource the holder runs code on.
_ACT_AS_ROLES = frozenset(
    {
        "managed identity contributor",
        "managed identity operator",
        "azure red hat openshift federated credential",
        "azure red hat openshift machine api operator",
    }
)
_MANAGED_IDENTITY = "/providers/microsoft.managedidentity/userassignedidentities/"
_STORAGE_ACCOUNT_ID = re.compile(
    r"/subscriptions/(?P<subscription>[^/]+)/resourceGroups/[^/]+"
    r"/providers/Microsoft\.Storage/storageAccounts/(?P<account>[^/]+)",
    re.IGNORECASE,
)
_RESOURCE_SUBSCRIPTION = re.compile(r"/subscriptions/(?P<subscription>[^/]+)/", re.IGNORECASE)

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


def classify_failure(exit: int, code: str | None, stderr: str) -> AzureCommandError:
    """The error a failed ``vetted-op-cloud`` read raises, live or replayed from a saved round.

    ``code`` is the ``Code`` of ``ERROR: (Code)`` the batch saved before
    redacting the stderr; it is read with the stderr, so a cut stderr still
    classifies. Exit 0 is a saved read whose output was not JSON.
    """
    message = stderr.strip() or f"vetted-op-cloud exited {exit}"
    if exit == 0:
        detail = stderr.strip()
        return AzureCommandError(
            f"output could not be parsed: {detail}" if detail else "output could not be parsed",
            kind="unparsable",
        )
    if exit in (_EXIT_USAGE, _EXIT_POLICY):
        return AzureCommandError(message, kind="refused")
    # Without a saved code, classify the message alone, exactly as the live runner always has.
    lowered = (f"{code} {message}" if code else message).lower()
    if any(token in lowered for token in _PERMISSION_TOKENS) or " 403" in lowered:
        return AzureCommandError(message, permission_denied=True, kind="permission")
    if any(token in lowered for token in _NOT_FOUND_TOKENS):
        return AzureCommandError(message, kind="not_found")
    return AzureCommandError(message, kind="failed")


def default_azure_runner(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
    """Invoke ``vetted-op-cloud`` through the protected-cache launcher for one Azure read operation."""
    cmd = [
        *(os.path.expanduser(word) if word.startswith("~/") else word for word in DISPATCHER),
        "--caller",
        CALLER,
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
        raise classify_failure(proc.returncode, None, stderr)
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
    return role_name.strip().lower() in _READ_ONLY_ROLES


_BLOB_URL = re.compile(r"https://([a-z0-9]{3,24})\.blob\.core\.windows\.net(?:/\S*)?", re.ASCII)


def storage_account_of(target: str) -> str | Unknown:
    """The storage account a target names: a bare name, or the account of a `https://<account>.blob.core.windows.net` URL.

    The URL's scheme and host are matched ignoring case; any other URL is Unknown.
    """
    target = target.strip()
    if "://" not in target:
        return target
    scheme, rest = target.split("://", 1)
    host, slash, path = rest.partition("/")
    match = _BLOB_URL.fullmatch(f"{scheme.lower()}://{host.lower()}{slash}{path}")
    if match is None:
        return Unknown(f"{target} is not a <account>.blob.core.windows.net URL")
    return match.group(1)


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
        identities: Sequence[AzureIdentitySpec | Mapping[str, str]] = (),
        storage_resource_groups: Mapping[str, str] | None = None,
        scope: str | None = None,
        runner: AzureRunner | None = None,
        repository_id: str | None = None,
        repository_owner_id: str | None = None,
        key_vaults: Sequence[str] = (),
    ) -> None:
        # A spec is used as passed; a mapping entry (`client_id` / `name`) is resolved by a read on first use.
        self._entries = tuple(identities)
        self._resolved: tuple[dict[str, AzureIdentitySpec], list[Unknown]] | None = None
        # `None` means the groups are not passed: each is read from the storage account.
        self._storage_rgs = None if storage_resource_groups is None else dict(storage_resource_groups)
        self._scope = scope
        self._runner = runner or default_azure_runner
        self._repository_id = repository_id
        self._repository_owner_id = repository_owner_id
        # No catalogue read lists Key Vaults, so the vaults CI uses are configured by resource ID.
        self._key_vaults = tuple(vault.strip() for vault in key_vaults if vault.strip())
        self._discovered: tuple[CiIdentity, ...] | Unknown | None = None
        self._audit_reads: dict[tuple[str, tuple[tuple[str, str], ...]], Any] = {}

    @property
    def _identities(self) -> dict[str, AzureIdentitySpec]:
        return self._resolve()[0]

    def _resolve(self) -> tuple[dict[str, AzureIdentitySpec], list[Unknown]]:
        if self._resolved is None:
            specs: dict[str, AzureIdentitySpec] = {}
            failures: list[Unknown] = []
            for entry in self._entries:
                spec = entry if isinstance(entry, AzureIdentitySpec) else self._spec_from_entry(entry)
                if isinstance(spec, Unknown):
                    failures.append(spec)
                else:
                    specs[spec.id] = spec
            self._resolved = (specs, failures)
        return self._resolved

    def _spec_from_entry(self, entry: Mapping[str, str]) -> AzureIdentitySpec | Unknown:
        """The identity a configured `client_id` or `name` entry names, from a catalogue read; never a guessed ID."""
        if not self._scope or not self._scope.strip():
            return Unknown("no subscription is selected to resolve the configured Azure identities")
        subscription = f"/subscriptions/{self._scope.strip().strip('/').removeprefix('subscriptions/')}"
        kind = entry.get("kind")
        if kind == "app" and entry.get("client_id"):
            client_id = str(entry["client_id"])
            raw = self._call(_APP_SHOW, {"client_id": client_id})
            if isinstance(raw, Unknown):
                return Unknown(f"{_APP_SHOW} {client_id}: {raw.reason}")
            app_id = raw.get("appId") if isinstance(raw, Mapping) else None
            if not isinstance(app_id, str) or app_id.lower() != client_id.lower():
                return Unknown(
                    f"{_APP_SHOW} {client_id}: output could not be parsed or names another application"
                )
            name = raw.get("displayName")
            # `az role assignment list --assignee` takes the application ID, so the app object ID is not needed.
            return AzureIdentitySpec(
                id=app_id,
                display_name=name if isinstance(name, str) and name else app_id,
                scope=subscription,
                kind="app",
                assignee=app_id,
            )
        if kind == "managed-identity" and entry.get("name") and entry.get("resource_group"):
            name, group = str(entry["name"]), str(entry["resource_group"])
            raw = self._call(_IDENTITY_SHOW, {"identity": name, "resource_group": group})
            if isinstance(raw, Unknown):
                return Unknown(f"{_IDENTITY_SHOW} {name}: {raw.reason}")
            if not isinstance(raw, Mapping):
                return Unknown(f"{_IDENTITY_SHOW} {name}: output could not be parsed")
            resource_id, principal = raw.get("id"), raw.get("principalId")
            if not (
                isinstance(resource_id, str) and resource_id and isinstance(principal, str) and principal
            ):
                return Unknown(f"{_IDENTITY_SHOW} {name}: output has no resource ID or principal ID")
            return AzureIdentitySpec(
                id=resource_id,
                display_name=name,
                scope=f"{subscription}/resourceGroups/{group}",
                kind="managed-identity",
                resource_group=group,
                assignee=principal,
            )
        return Unknown(
            f"the configured Azure identity {dict(entry)!r} is neither an app (client_id) nor a managed identity (name, resource_group)"
        )

    def _storage_group(self, target: str) -> str | Unknown:
        """The resource group of storage account *target*: the passed one, else the account's own `resourceGroup`."""
        if self._storage_rgs is not None:
            return self._storage_rgs.get(target, "")
        raw = self._audit_read(_ACCOUNT_SHOW, storage_account=target)
        if isinstance(raw, AzureCommandError):
            return Unknown(f"{_ACCOUNT_SHOW} {target}: {raw}")
        group = raw.get("resourceGroup") if isinstance(raw, Mapping) else None
        if not isinstance(group, str) or not group:
            return Unknown(f"{_ACCOUNT_SHOW} {target}: output has no resourceGroup")
        return group

    def _call(self, op: str, params: Mapping[str, str]) -> Any | Unknown:
        if op not in CATALOGUE_OPERATIONS:
            raise ValueError(f"{op} is not a catalogue read this adapter uses")
        try:
            return self._runner(op, params, scope=self._scope)
        except AzureCommandError as exc:
            return Unknown(str(exc))

    def _audit_read(self, op: str, **params: str) -> Any | AzureCommandError:
        """One audit read, cached for the run, returning the failure so its kind stays visible."""
        if op not in CATALOGUE_OPERATIONS:
            raise ValueError(f"{op} is not a catalogue read this adapter uses")
        key = (op, tuple(sorted(params.items())))
        if key not in self._audit_reads:
            try:
                self._audit_reads[key] = self._runner(op, params, scope=self._scope)
            except AzureCommandError as exc:
                self._audit_reads[key] = exc
        return self._audit_reads[key]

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
        result = self._discover(repo)
        self._discovered = result
        return result

    def _discover(self, repo: str) -> tuple[CiIdentity, ...] | Unknown:
        specs, failures = self._resolve()
        if failures:
            return failures[0] if len(failures) == 1 else Unknown("; ".join(f.reason for f in failures))
        discovered: list[CiIdentity] = []
        for spec in specs.values():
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

    def undiscovered_identities(self) -> Sequence[str]:
        """Configured identities with no federated credential for the repository, by display name."""
        if not isinstance(self._discovered, tuple):
            return ()
        discovered = {identity.id for identity in self._discovered}
        return tuple(spec.display_name for spec in self._identities.values() if spec.id not in discovered)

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
        account = storage_account_of(target)
        if isinstance(account, Unknown):
            return account
        target = account
        resource_group = self._storage_group(target)
        if isinstance(resource_group, Unknown):
            return resource_group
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

    # ---- audit logging ---------------------------------------------------

    def get_audit_logging(self, publishing_targets: Sequence[str]) -> MaybeUnknown[AuditLogging]:
        """Normalize the subscription's diagnostic settings and their log storage.

        H-CL-13: a subscription diagnostic setting sends every activity-log
        category to a storage account (several settings may share them). The
        activity log is global, and Azure has no log-integrity feature, so
        ``log_validation`` is ``None``.
        H-CL-14: each configured Key Vault sends ``AuditEvent`` (or the
        ``audit`` / ``allLogs`` group), which covers secret and key reads and
        writes, and each publishing storage account's blob service sends
        ``StorageWrite`` (or those groups), to any destination.
        H-CL-15: every log class (each activity category, each vault's and
        each publishing account's logs) needs one storage copy that is
        immutable under a locked retention: account-level version immutability
        with a ``Locked`` policy, or a ``Locked`` time-based policy with
        protected append writes on the class's ``insights-*`` container. A
        storage account in another subscription makes only the destination
        facts Unknown naming that subscription; ``owner_outside_scope`` stays
        None, so the subscription's own facts are still decided here.
        CI permissions on the diagnostic settings or the destination's
        immutability, inside the selected subscription, are always listed.
        """
        self._audit_reads = {}
        subscription = self._subscription()
        try:
            activity = self._settings(_SUBSCRIPTION_SETTINGS)
            vaults = [self._resource_settings(vault, subscription) for vault in self._key_vaults]
            targets = [
                target.strip() for target in publishing_targets if isinstance(target, str) and target.strip()
            ]
            blob_services = [self._blob_service(target, subscription) for target in targets]
            publishing = [
                service if isinstance(service, Unknown) else self._resource_settings(service, subscription)
                for service in blob_services
            ]
        except _BadResponse as exc:
            return Unknown(str(exc))

        classes: list[_LogClass] = []
        if isinstance(activity, Unknown):
            management: bool | Unknown = activity
            classes.append(_LogClass("activity", _ACTIVITY_LOG_CONTAINER, activity))
        else:
            carried = {
                category: [
                    setting
                    for setting in activity
                    if _carries(setting, category, _ACTIVITY_CATEGORY_GROUPS) and _storage(setting)
                ]
                for category in _ACTIVITY_LOG_CATEGORIES
            }
            unread_groups = sorted(
                {
                    str(log.get("categoryGroup"))
                    for setting in activity
                    if _storage(setting)
                    for log in setting.get("logs") or ()
                    if log.get("enabled") is True
                    and log.get("categoryGroup")
                    and str(log.get("categoryGroup")).lower() not in _ACTIVITY_CATEGORY_GROUPS
                }
            )
            # H-CL-13 requires the subscription's own diagnostic setting, so a missing local
            # category stays a GAP; only H-CL-15 defers the log store to a management group.
            management = (
                True
                if all(carried.values())
                else Unknown(f"activity-log category groups are not read: {', '.join(unread_groups)}")
                if unread_groups
                else False
            )
            classes.extend(
                _LogClass(category, _ACTIVITY_LOG_CONTAINER, settings)
                for category, settings in carried.items()
            )

        vault_logged: list[bool | Unknown] = []
        for vault, settings in zip(self._key_vaults, vaults, strict=True):
            vault_logged.append(self._resource_class(classes, vault, settings, _KEY_VAULT_CATEGORY))
        secrets_logged: bool | Unknown = (
            _all_of(vault_logged)
            if vault_logged
            else Unknown("no Key Vault is configured; list the vaults CI uses in key_vaults")
        )
        publishing_logged = _all_of(
            self._resource_class(classes, target, settings, _STORAGE_WRITE_CATEGORY)
            for target, settings in zip(targets, publishing, strict=True)
        )

        immutable, locked, retention = self._combine(classes, subscription)
        diagnostic_scopes = [
            *(() if isinstance(subscription, Unknown) else (f"/subscriptions/{subscription}",)),
            *self._key_vaults,
            *(service for service in blob_services if isinstance(service, str)),
        ]
        return AuditLogging(
            management_all_regions=management,
            log_validation=None,
            secret_and_key_reads_logged=secrets_logged,
            secret_and_key_writes_logged=secrets_logged,
            publishing_writes_logged=publishing_logged,
            destination_immutable=immutable,
            retention_days=retention,
            retention_locked=locked,
            ci_disabling_permissions=self._ci_logging_permissions(
                subscription, diagnostic_scopes, self._destination_accounts(classes, subscription)
            ),
            owner_outside_scope=None,
        )

    def _subscription(self) -> str | Unknown:
        if not self._scope or not self._scope.strip():
            return Unknown("no subscription is selected for the audit-log reads")
        return self._scope.strip().strip("/").removeprefix("subscriptions/").lower()

    def _settings(self, op: str, **params: str) -> list[Mapping[str, Any]] | Unknown:
        """Diagnostic settings from ``op``; a failed read is Unknown, a bad response raises."""
        raw = self._audit_read(op, **params)
        if isinstance(raw, AzureCommandError):
            return Unknown(f"{op}: {raw}")
        if isinstance(raw, Mapping):
            if raw.get("nextLink"):
                raise _BadResponse(f"{op}: paginated Azure response was incomplete")
            raw = raw.get("value")
        if not isinstance(raw, list) or not all(_setting_parses(setting) for setting in raw):
            raise _BadResponse(f"{op} output could not be parsed")
        return raw

    def _resource_settings(
        self, resource: str, subscription: str | Unknown
    ) -> list[Mapping[str, Any]] | Unknown:
        match = _RESOURCE_SUBSCRIPTION.match(resource)
        if match is None:
            return Unknown(f"{resource} is not an Azure resource ID")
        if isinstance(subscription, Unknown):
            return subscription
        if match["subscription"].lower() != subscription:
            return Unknown(f"{resource} is outside the selected subscription")
        return self._settings(_RESOURCE_SETTINGS, resource=resource)

    def _blob_service(self, target: str, subscription: str | Unknown) -> str | Unknown:
        account = storage_account_of(target)
        if isinstance(account, Unknown):
            return account
        target = account
        resource_group = self._storage_group(target)
        if isinstance(resource_group, Unknown):
            return resource_group
        if not resource_group:
            return Unknown(f"publishing target {target!r} has no storage resource group configured")
        if isinstance(subscription, Unknown):
            return subscription
        return (
            f"/subscriptions/{subscription}/resourceGroups/{resource_group}"
            f"/providers/Microsoft.Storage/storageAccounts/{target}/blobServices/default"
        )

    def _resource_class(
        self,
        classes: list[_LogClass],
        resource: str,
        settings: list[Mapping[str, Any]] | Unknown,
        category: str,
    ) -> bool | Unknown:
        """Record ``resource``'s log class and return whether ``category`` is logged anywhere."""
        container = f"insights-logs-{category.lower()}"
        if isinstance(settings, Unknown):
            classes.append(_LogClass(resource, container, settings))
            return settings
        carrying = [setting for setting in settings if _carries(setting, category, _AUDIT_CATEGORY_GROUPS)]
        classes.append(_LogClass(resource, container, [setting for setting in carrying if _storage(setting)]))
        return bool(carrying)

    def _combine(
        self, classes: Sequence[_LogClass], subscription: str | Unknown
    ) -> tuple[bool | Unknown, bool | Unknown, int | Unknown]:
        """All-of across log classes, any-of across the storage copies of one class."""
        results: list[_Destination] = []
        for log_class in classes:
            if isinstance(log_class.settings, Unknown):
                results.append(_Destination(log_class.settings, log_class.settings, log_class.settings))
                continue
            copies = [
                self._destination(_storage(setting), log_class.container, subscription)
                for setting in log_class.settings
            ]
            result = _best_copy(copies, log_class.name)
            if log_class.name in _MANAGEMENT_GROUP_CATEGORIES:
                # A management-group setting may keep a locked copy of these categories,
                # which no catalogue read shows; the other categories still decide locally.
                elsewhere = Unknown(
                    f"{log_class.name} activity logs may be exported by a management-group diagnostic "
                    "setting, which is not read; confirm with its owner, or a locked copy from a "
                    "subscription setting settles it locally"
                )
                result = _Destination(
                    elsewhere if result.immutable is False else result.immutable,
                    elsewhere if result.locked is False else result.locked,
                    result.retention,
                )
            results.append(result)
        immutable = _all_of(result.immutable for result in results)
        locked = _all_of(result.locked for result in results)
        retentions = [result.retention for result in results]
        retention: int | Unknown = next(
            (value for value in retentions if isinstance(value, Unknown)),
            Unknown("no log class has a storage destination"),
        )
        if retentions and all(isinstance(value, int) for value in retentions):
            retention = min(value for value in retentions if isinstance(value, int))
        return immutable, locked, retention

    def _destination(self, account_id: str, container: str, subscription: str | Unknown) -> _Destination:
        """Whether one storage copy is immutable, under a locked retention, in this subscription."""
        match = _STORAGE_ACCOUNT_ID.fullmatch(account_id)
        if match is None:
            unread = Unknown(f"the log destination {account_id} is not a storage account ID")
            return _Destination(unread, unread, unread)
        if isinstance(subscription, Unknown):
            return _Destination(subscription, subscription, subscription)
        account = match["account"].lower()
        if match["subscription"].lower() != subscription:
            owner = f"subscriptions/{match['subscription']}"
            elsewhere = Unknown(f"the log storage account {account} is in {owner}; confirm with its owner")
            return _Destination(elsewhere, elsewhere, elsewhere)
        account_policy = self._account_policy(account)
        if isinstance(account_policy, Unknown):
            return _Destination(account_policy, account_policy, account_policy)
        account_days = _period(account_policy) if account_policy is not None else None
        account_appends = account_policy is not None and _appends(account_policy)
        if account_policy is not None and account_days and account_policy.get("state") == "Locked":
            # Version-level immutability covers every container, including ones not created yet;
            # without protected append writes Azure Monitor cannot write its append blobs.
            return _Destination(account_appends, True, account_days)
        raw = self._audit_read(_CONTAINER_POLICY, storage_account=account, container=container)
        if isinstance(raw, AzureCommandError):
            if raw.kind != "not_found":
                unread = Unknown(f"{_CONTAINER_POLICY} {account}/{container}: {raw}")
                return _Destination(unread, unread, unread)
            policy: Mapping[str, Any] = {}
        elif isinstance(raw, Mapping):
            policy = raw
        else:
            unread = Unknown(f"{_CONTAINER_POLICY} output could not be parsed")
            return _Destination(unread, unread, unread)
        days = _period(policy)
        state = policy.get("state")
        if days and state in ("Locked", "Unlocked"):
            # Azure Monitor appends to the blobs it writes: without protected append writes
            # a time-based policy stops the logs from landing at all.
            return _Destination(_appends(policy), state == "Locked", days)
        if account_policy is not None and account_days and account_policy.get("state") == "Unlocked":
            return _Destination(account_appends, False, account_days)
        return _Destination(
            False, False, Unknown(f"the container {container} of {account} has no immutability policy")
        )

    def _account_policy(self, account: str) -> Mapping[str, Any] | Unknown | None:
        """The account-level immutability policy, ``{}`` when enabled without one, None when off."""
        raw = self._audit_read(_ACCOUNT_SHOW, storage_account=account)
        if isinstance(raw, AzureCommandError):
            return Unknown(f"{_ACCOUNT_SHOW} {account}: {raw}")
        if not isinstance(raw, Mapping):
            return Unknown(f"{_ACCOUNT_SHOW} output could not be parsed")
        immutability = raw.get("immutableStorageWithVersioning")
        if immutability is None:
            return None
        if not isinstance(immutability, Mapping):
            return Unknown(f"{_ACCOUNT_SHOW} output could not be parsed")
        if immutability.get("enabled") is not True:
            return None
        policy = immutability.get("immutabilityPolicy")
        return policy if isinstance(policy, Mapping) else {}

    def _destination_accounts(self, classes: Sequence[_LogClass], subscription: str | Unknown) -> list[str]:
        """The storage accounts in this subscription that receive a log class."""
        if isinstance(subscription, Unknown):
            return []
        accounts: list[str] = []
        for log_class in classes:
            if isinstance(log_class.settings, Unknown):
                continue
            for setting in log_class.settings:
                match = _STORAGE_ACCOUNT_ID.fullmatch(_storage(setting))
                if match and match["subscription"].lower() == subscription:
                    accounts.append(_storage(setting))
        return list(dict.fromkeys(accounts))

    def _ci_logging_permissions(
        self, subscription: str | Unknown, diagnostic_scopes: Sequence[str], destinations: Sequence[str]
    ) -> tuple[str, ...] | Unknown:
        """Permissions CI identities hold, inside the subscription, to disable or redirect its logging."""
        if self._discovered is None:
            return Unknown("identity discovery has not run")
        if isinstance(self._discovered, Unknown):
            return self._discovered
        if isinstance(subscription, Unknown):
            return subscription
        targets = {
            **dict.fromkeys(_DIAGNOSTIC_ACTIONS, tuple(diagnostic_scopes)),
            **dict.fromkeys(_DESTINATION_ACTIONS, tuple(destinations)),
            _ROLE_ASSIGNMENT_WRITE: (*diagnostic_scopes, *destinations),
        }
        everything = (*diagnostic_scopes, *destinations)
        found: set[str] = set()
        unknown: Unknown | None = None
        for identity in self._discovered:
            spec = self._identities.get(identity.id) if isinstance(identity.id, str) else None
            if spec is None or not spec.assignee:
                unknown = unknown or Unknown("missing principal assignee object ID")
                continue
            raw = self._call("az-role-assignment-list", {"assignee": spec.assignee})
            if isinstance(raw, Unknown):
                unknown = unknown or raw
                continue
            if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
                unknown = unknown or Unknown("az-role-assignment-list output could not be parsed")
                continue
            for item in raw:
                role = str(item.get("roleDefinitionName") or "")
                scope = str(item.get("scope") or "")
                if not role or not scope:
                    unknown = unknown or Unknown("az-role-assignment-list output could not be parsed")
                    continue
                if self._reaches_another_identity(role, scope):
                    unknown = unknown or Unknown(
                        f"{role} on {scope} may let CI act as another managed identity, whose roles are not read"
                    )
                actions = _LOG_DISABLING_ROLES.get(role.strip().lower())
                if actions is None:
                    if role.strip().lower() in _NO_LOGGING_ROLES:
                        continue
                    if any(_scope_covers(scope, target) for target in everything):
                        unknown = unknown or Unknown(f"role permissions are not readable: {role}")
                    continue
                found.update(
                    action
                    for action in actions
                    if any(_scope_covers(scope, target) for target in targets[action])
                )
        if found:
            return tuple(permission for permission in _LOG_DISABLING_PERMISSIONS if permission in found)
        return unknown or ()

    def _reaches_another_identity(self, role: str, scope: str) -> bool:
        """Whether an assignment may let CI act as a managed identity that is no discovered CI identity.

        A write role on a resource group is not reported, although the group may
        hold an identity: no catalogue read lists the identities of a group.
        """
        name, lowered = role.strip().lower(), scope.strip().rstrip("/").lower()
        if _MANAGED_IDENTITY not in f"{lowered}/":
            return name in _ACT_AS_ROLES
        discovered = self._discovered if isinstance(self._discovered, tuple) else ()
        if any(isinstance(ci.id, str) and lowered == ci.id.lower() for ci in discovered):
            return False
        return name not in _NO_LOGGING_ROLES


class _BadResponse(Exception):
    """An audit-log list that was truncated or could not be parsed."""


@dataclass(frozen=True)
class _LogClass:
    """One class of logs and the diagnostic settings that send it to storage."""

    name: str
    container: str
    settings: list[Mapping[str, Any]] | Unknown


@dataclass(frozen=True)
class _Destination:
    immutable: bool | Unknown
    locked: bool | Unknown
    retention: int | Unknown


def _setting_parses(setting: object) -> bool:
    if not isinstance(setting, Mapping):
        return False
    logs = setting.get("logs")
    if logs is not None and (not isinstance(logs, list) or not all(isinstance(log, Mapping) for log in logs)):
        return False
    destination = setting.get("storageAccountId")
    return destination is None or isinstance(destination, str)


def _carries(setting: Mapping[str, Any], category: str, groups: frozenset[str]) -> bool:
    """Whether a diagnostic setting has ``category`` (or one of ``groups``) enabled."""
    for log in setting.get("logs") or ():
        if log.get("enabled") is not True:
            continue
        if str(log.get("category") or "").lower() == category.lower():
            return True
        if str(log.get("categoryGroup") or "").lower() in groups:
            return True
    return False


def _storage(setting: Mapping[str, Any]) -> str:
    destination = setting.get("storageAccountId")
    return destination.strip() if isinstance(destination, str) else ""


def _appends(policy: Mapping[str, Any]) -> bool:
    """Whether an immutability policy allows the append writes Azure Monitor makes."""
    return (
        policy.get("allowProtectedAppendWrites") is True
        or policy.get("allowProtectedAppendWritesAll") is True
    )


def _period(policy: Mapping[str, Any]) -> int | None:
    days = policy.get("immutabilityPeriodSinceCreationInDays")
    return days if type(days) is int and days > 0 else None


def _best_copy(copies: Sequence[_Destination], name: str) -> _Destination:
    """One immutable, locked copy of a log class suffices; other copies may be mutable."""
    if not copies:
        return _Destination(False, False, Unknown(f"no storage account receives the {name} logs"))
    qualifying = [
        copy.retention
        for copy in copies
        if copy.immutable is True and copy.locked is True and isinstance(copy.retention, int)
    ]
    if qualifying:
        return _Destination(True, True, max(qualifying))
    days = [copy.retention for copy in copies if isinstance(copy.retention, int)]
    retention: int | Unknown = (
        max(days) if days else next(copy.retention for copy in copies if isinstance(copy.retention, Unknown))
    )
    return _Destination(
        _any_of(copy.immutable for copy in copies), _any_of(copy.locked for copy in copies), retention
    )


def _scope_covers(scope: str, resource: str) -> bool:
    """Whether a role assignment at ``scope`` applies to ``resource``."""
    lowered = scope.strip().rstrip("/").lower()
    if not lowered or lowered.startswith("/providers/microsoft.management/managementgroups/"):
        # The root scope and management groups cover every subscription beneath them.
        return True
    target = resource.lower()
    return target == lowered or target.startswith(f"{lowered}/")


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
