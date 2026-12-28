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

"""The provider-neutral cloud contract and its H-CL evaluator.

Adapters translate provider responses into the frozen records in this module.
They use :class:`Unknown` for a field that a permission error kept them from
reading; ``None`` means that the provider does not record or support that
field.
Static credential adapters use :class:`NeverUsed` only when the provider
explicitly reports that the credential has never been used.

The evaluator decides H-CL-01 through H-CL-08 and the audit-logging measures
H-CL-13 through H-CL-15 from normalized records.
H-CL-09 through H-CL-12 inspect configuration as code, workflows, environments,
state backends, and drift jobs and therefore belong to plan task T20b.
Provider adapters must not add their own pass rules.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from repo_hardening import measures
from repo_hardening.results import CHECK_STATUSES, NOTHING_TO_CHECK

GITHUB_ACTIONS_ISSUER = "https://token.actions.githubusercontent.com"
DECIDABLE_MEASURES = tuple(f"H-CL-{number:02d}" for number in (*range(1, 9), *range(13, 16)))
#: Why the audit-logging measures have nothing to check when no cloud is configured.
NO_CLOUD_REASON = "no cloud account, project or subscription is configured"


@dataclass(frozen=True)
class Unknown:
    """A value the evaluator cannot establish, with a field-specific reason."""

    reason: str = "permission denied"


@dataclass(frozen=True)
class NeverUsed:
    """A provider explicitly reported that a static credential was never used."""


@dataclass(frozen=True)
class Unbounded:
    """Earlier versions are retained with no expiry."""


@dataclass(frozen=True)
class NoCloud:
    """No cloud account, project or subscription is configured: nothing to check."""


UNKNOWN = Unknown()
NOT_CONFIGURED = Unknown("not configured")
NO_CLOUD = NoCloud()
NEVER_USED = NeverUsed()
UNBOUNDED = Unbounded()

type MaybeUnknown[T] = T | Unknown
type ProviderOptional[T] = T | Unknown | None
type CredentialLastUsed = datetime | Unknown | NeverUsed | None


@dataclass(frozen=True)
class CiIdentity:
    provider: MaybeUnknown[str]
    id: MaybeUnknown[str]
    display_name: MaybeUnknown[str]
    scope: MaybeUnknown[str]


@dataclass(frozen=True)
class Trust:
    issuer: MaybeUnknown[str]
    audiences: MaybeUnknown[tuple[str, ...]]
    subjects: MaybeUnknown[tuple[str, ...]]
    environment_pinned: MaybeUnknown[bool]
    repository_id_pinned: ProviderOptional[bool]
    owner_id_pinned: ProviderOptional[bool]
    other_conditions: MaybeUnknown[tuple[str, ...]]


@dataclass(frozen=True)
class StaticCredential:
    """Credential metadata only; adapters must never return credential values."""

    kind: MaybeUnknown[str]
    id: MaybeUnknown[str]
    created: ProviderOptional[datetime]
    last_used: CredentialLastUsed


@dataclass(frozen=True)
class Grant:
    """A normalized policy entry.

    For a deny, an empty ``resources`` tuple means the provider expresses no
    resource scope; an exact ``*`` entry is the other normalized unscoped form.
    Other resource patterns remain resource-scoped.
    """

    action_or_role: MaybeUnknown[str]
    resources: MaybeUnknown[tuple[str, ...]]
    effect: MaybeUnknown[str]


@dataclass(frozen=True)
class Permissions:
    grants: MaybeUnknown[tuple[Grant, ...]]
    denies: MaybeUnknown[tuple[Grant, ...]]
    wildcard_write: MaybeUnknown[bool]


@dataclass(frozen=True)
class SessionLimit:
    max_seconds: MaybeUnknown[int]
    source: MaybeUnknown[str]


@dataclass(frozen=True)
class StorageProtection:
    """Protection for one target; the owner hint names its one lifecycle owner.

    ``retention_days`` is how long an earlier version of an object stays
    recoverable. With versioning on, it is the age at which a lifecycle rule
    deletes noncurrent versions, or ``UNBOUNDED`` when no rule expires them.
    A rule limited to live objects (``isLive: true``) does not shorten it.
    With versioning off, it is the soft-delete period. A locked retention
    policy is a floor in both cases. ``None`` means the provider does not
    record the value.

    An adapter that finds lifecycle configuration in more than one place (rules
    set both in infrastructure-as-code and in the console, say) reports
    ``lifecycle_owner_hint`` as ``Unknown`` with a reason naming the sources,
    so H-CL-06 cannot pass on a target whose owner is in doubt.

    ``ci_can_delete_versions`` and ``ci_can_change_protection`` are ``False``
    only for identities discovery found; with none found they are ``Unknown``.
    """

    versioning: ProviderOptional[bool]
    retention_days: ProviderOptional[int | Unbounded]
    delete_protection: ProviderOptional[bool]
    ci_can_delete_versions: ProviderOptional[bool]
    ci_can_change_protection: ProviderOptional[bool]
    lifecycle_owner_hint: ProviderOptional[str]


@dataclass(frozen=True)
class AuditLogging:
    """The audit logging of the account, project or subscription CI uses.

    ``management_all_regions`` is true when administrative, write and identity
    operations are recorded in every region (H-CL-13).
    ``log_validation`` is ``None`` where the provider has no log-integrity
    feature; any other value but ``True`` (``False`` or a non-boolean) fails
    H-CL-13.
    The ``secret_and_key_*`` fields record whether reads and writes of secrets
    and keys are logged, and ``publishing_writes_logged`` whether writes to the
    publishing targets are (H-CL-14). Reads of publishing storage are not
    required, so the record has no field for them.
    Any ``None`` other than ``log_validation`` means the provider does not
    record the field.
    ``destination_immutable``, ``retention_days`` and ``retention_locked``
    describe where the logs land (H-CL-15).
    ``ci_disabling_permissions`` lists only the permissions held by CI
    identities that can disable, narrow or redirect the logging, or change
    its destination; a non-empty list fails H-CL-15, and an empty one counts
    only when discovery found every configured CI identity and at least one.
    When a provider has several destinations (Google Cloud's ``_Required``
    bucket and a locked log bucket, an AWS data-event trail beside the
    management trail), the adapter combines them all-of across log classes
    and any-of across copies of one class: what matters is that an intact
    copy of each log class exists, so one immutable, locked copy of a class
    suffices and other copies of the same class may be mutable. An adapter
    may be stricter where it cannot tell which copy holds a class; the AWS
    adapter requires every contributing trail's bucket to hold every field.
    ``owner_outside_scope`` names the central owner when the logging is
    managed outside the selected scope (an organization trail or sink, a
    platform team); the evaluator then reports UNKNOWN naming that owner,
    never GAP, except that permissions acting inside the selected scope still
    fail H-CL-15. When logging is central, ``ci_disabling_permissions`` lists
    only permissions that act inside the selected scope.
    """

    management_all_regions: ProviderOptional[bool]
    log_validation: ProviderOptional[bool | None]
    secret_and_key_reads_logged: ProviderOptional[bool]
    secret_and_key_writes_logged: ProviderOptional[bool]
    publishing_writes_logged: ProviderOptional[bool]
    destination_immutable: ProviderOptional[bool]
    retention_days: ProviderOptional[int | Unbounded]
    retention_locked: ProviderOptional[bool]
    ci_disabling_permissions: ProviderOptional[tuple[str, ...]]
    owner_outside_scope: ProviderOptional[str | None]


class CloudAdapter(Protocol):
    """Read-only operations every AWS, Google Cloud, and Azure adapter implements."""

    def discover_ci_identities(self, repo: str) -> MaybeUnknown[Sequence[CiIdentity]]: ...

    def undiscovered_identities(self) -> Sequence[str]:
        """The explicitly configured CI identities the last discovery did not return; empty when it failed."""

    def get_trust(self, identity: CiIdentity) -> MaybeUnknown[Trust]: ...

    def get_static_credentials(self, identity: CiIdentity) -> MaybeUnknown[Sequence[StaticCredential]]: ...

    def get_permissions(self, identity: CiIdentity) -> MaybeUnknown[Permissions]: ...

    def get_session_limit(self, identity: CiIdentity) -> MaybeUnknown[SessionLimit]: ...

    def get_storage_protection(self, target: str) -> MaybeUnknown[StorageProtection]: ...

    def last_used(self, identity: CiIdentity) -> ProviderOptional[datetime]: ...

    def get_audit_logging(self, publishing_targets: Sequence[str]) -> MaybeUnknown[AuditLogging]:
        """Read how the account logs operations, and whether a CI identity can stop or erase that."""


@dataclass(frozen=True)
class IdentityRecords:
    """All normalized operation results for one discovered identity."""

    identity: CiIdentity
    trust: MaybeUnknown[Trust]
    static_credentials: MaybeUnknown[tuple[StaticCredential, ...]]
    permissions: MaybeUnknown[Permissions]
    session_limit: MaybeUnknown[SessionLimit]
    last_used: ProviderOptional[datetime]


@dataclass(frozen=True)
class StorageRecords:
    target: str
    protection: MaybeUnknown[StorageProtection]


@dataclass(frozen=True)
class CloudSnapshot:
    """Normalized records from one adapter run, without provider response data.

    ``audit_logging`` is required: :data:`NO_CLOUD` says explicitly that no
    cloud is configured, so the audit-logging measures have nothing to check.
    ``publishing_targets`` is the storage that receives published content,
    whose writes H-CL-14 requires to be logged; empty means none was supplied.
    ``undiscovered_identities`` names the configured CI identities discovery did
    not return, such as one that signs in with a long-lived credential; nothing
    in ``identities`` or ``audit_logging`` covers them.
    """

    repo: str
    identities: MaybeUnknown[tuple[IdentityRecords, ...]]
    storage: tuple[StorageRecords, ...]
    audit_logging: MaybeUnknown[AuditLogging] | NoCloud
    publishing_targets: tuple[str, ...] = ()
    undiscovered_identities: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationParameters:
    """Workflow facts the cloud operation contract cannot discover.

    Mapping keys are normalized identity IDs.
    ``purpose_by_identity`` lets H-CL-03 enforce one identity per purpose.
    ``supports_denies`` and ``unneeded_actions`` let H-CL-04 distinguish an
    explicit deny from an action that must not be granted.
    ``longest_job_seconds`` is the required lifetime for H-CL-05, while
    ``applied_before_workflow`` records that the cloud change preceded the
    workflow that relies on it and ``provider_minimum_session_seconds`` records
    unavoidable provider floors.
    ``referenced_by_workflows`` records whether a current workflow logs in as
    each identity for H-CL-07, and ``unused_before`` is its static-credential
    last-use cutoff.
    ``expected_subjects`` supplies the repository's default or immutable OIDC
    subject strings for H-CL-08.
    ``expected_repository_ids`` and ``expected_owner_ids`` optionally let
    H-CL-02 verify numeric IDs in a customized subject template.
    A missing mapping, missing key, or :class:`Unknown` value is undecidable and
    produces UNKNOWN rather than GAP.
    """

    purpose_by_identity: MaybeUnknown[Mapping[str, str | Unknown]] = NOT_CONFIGURED
    supports_denies: MaybeUnknown[Mapping[str, bool | Unknown]] = NOT_CONFIGURED
    unneeded_actions: MaybeUnknown[Mapping[str, tuple[str, ...] | Unknown]] = NOT_CONFIGURED
    longest_job_seconds: MaybeUnknown[Mapping[str, int | Unknown]] = NOT_CONFIGURED
    applied_before_workflow: MaybeUnknown[Mapping[str, bool | Unknown]] = field(default_factory=dict)
    # AWS IAM role MaxSessionDuration has a documented 3600-second minimum:
    # https://docs.aws.amazon.com/IAM/latest/APIReference/API_UpdateRole.html
    provider_minimum_session_seconds: MaybeUnknown[Mapping[str, int]] = field(
        default_factory=lambda: {"aws": 3600}
    )
    referenced_by_workflows: MaybeUnknown[Mapping[str, bool | Unknown]] = field(default_factory=dict)
    unused_before: MaybeUnknown[datetime] = NOT_CONFIGURED
    expected_subjects: MaybeUnknown[Mapping[str, tuple[str, ...] | Unknown]] = NOT_CONFIGURED
    expected_repository_ids: Mapping[str, str | Unknown] | None = None
    expected_owner_ids: Mapping[str, str | Unknown] | None = None


def collect_snapshot(
    adapter: CloudAdapter,
    repo: str,
    storage_targets: Sequence[str] = (),
    publishing_targets: Sequence[str] | None = None,
) -> CloudSnapshot:
    """Call the read-only contract and return only normalized records.

    ``publishing_targets`` is the storage that receives published content,
    whose writes H-CL-14 requires to be logged; it defaults to
    ``storage_targets``, the published storage H-CL-06 protects.
    """
    identities = adapter.discover_ci_identities(repo)
    if isinstance(identities, Unknown):
        normalized_identities: MaybeUnknown[tuple[IdentityRecords, ...]] = identities
    else:
        normalized_identities = tuple(
            IdentityRecords(
                identity=identity,
                trust=adapter.get_trust(identity),
                static_credentials=_as_tuple(adapter.get_static_credentials(identity)),
                permissions=adapter.get_permissions(identity),
                session_limit=adapter.get_session_limit(identity),
                last_used=adapter.last_used(identity),
            )
            for identity in identities
        )
    storage = tuple(
        StorageRecords(target, adapter.get_storage_protection(target)) for target in storage_targets
    )
    targets = tuple(storage_targets if publishing_targets is None else publishing_targets)
    return CloudSnapshot(
        repo,
        normalized_identities,
        storage,
        adapter.get_audit_logging(targets),
        targets,
        tuple(adapter.undiscovered_identities()),
    )


def _as_tuple[T](value: MaybeUnknown[Sequence[T]]) -> MaybeUnknown[tuple[T, ...]]:
    return value if isinstance(value, Unknown) else tuple(value)


@dataclass
class _Findings:
    gaps: list[str]
    unknown: list[str]
    confirmations: list[str]

    @classmethod
    def make(cls) -> _Findings:
        return cls([], [], [])

    def field(self, value: object, label: str) -> bool:
        if isinstance(value, Unknown):
            self.unknown.append(f"{label} ({value.reason})")
            return False
        return True


def _identity_states(snapshot: CloudSnapshot, findings: _Findings) -> tuple[IdentityRecords, ...]:
    """The discovered identities, recording UNKNOWN for those nobody looked at.

    Discovery finds federated identities only, so an empty result or a
    configured identity it left out may mean a long-lived credential: a
    statement about every CI identity never rests on the rest of them.
    """
    if isinstance(snapshot.identities, Unknown):
        findings.unknown.append(f"CI identities ({snapshot.identities.reason})")
    elif not snapshot.identities:
        findings.unknown.append("no CI identities were discovered")
    if snapshot.undiscovered_identities:
        findings.unknown.append(
            "the configured CI identities discovery did not find ("
            + ", ".join(snapshot.undiscovered_identities)
            + ")"
        )
    if snapshot.undiscovered_identities or snapshot.identities == ():
        findings.confirmations.append(
            "find the identity CI signs in with, such as one using a long-lived credential, "
            "and check its credentials, trust and permissions by hand"
        )
    return () if isinstance(snapshot.identities, Unknown) else snapshot.identities


def _identity_id(state: IdentityRecords, findings: _Findings) -> str | None:
    identity_id = state.identity.id
    if isinstance(identity_id, Unknown):
        findings.unknown.append(f"identity ID ({identity_id.reason})")
        return None
    if not isinstance(identity_id, str) or not identity_id:
        findings.unknown.append("identity ID is missing")
        return None
    return identity_id


def _parameter[T](
    values: MaybeUnknown[Mapping[str, T | Unknown]],
    identity_id: str | None,
    label: str,
    findings: _Findings,
) -> T | None:
    if identity_id is None:
        return None
    if isinstance(values, Unknown):
        findings.unknown.append(f"{label} ({values.reason})")
        return None
    value = values.get(identity_id, NOT_CONFIGURED)
    if isinstance(value, Unknown):
        findings.unknown.append(f"{label} for {identity_id} ({value.reason})")
        return None
    return value


def _finish(measure_id: str, findings: _Findings, passed: str) -> dict[str, str]:
    if findings.gaps:
        evidence = "; ".join(dict.fromkeys(findings.gaps))
        if findings.unknown:
            evidence += "; unreadable fields to confirm: " + "; ".join(dict.fromkeys(findings.unknown))
        return _record(measure_id, "GAP", evidence)
    if findings.unknown:
        evidence = "; ".join(dict.fromkeys(findings.unknown))
        confirm = "; ".join(dict.fromkeys(findings.confirmations))
        return _record(
            measure_id,
            "UNKNOWN",
            evidence,
            confirm or "read the unavailable cloud fields and rerun",
        )
    return _record(measure_id, "PASS", passed)


def _record(measure_id: str, status: str, evidence: str, confirm: str | None = None) -> dict[str, str]:
    """Build the same result record consumed by :mod:`repo_hardening.results`."""
    if status not in CHECK_STATUSES:
        raise ValueError(f"unknown cloud result status {status!r}")
    result = {"id": measure_id, "status": status, "evidence": evidence}
    if status == "UNKNOWN":
        result["confirm"] = confirm or "check this measure by hand"
    return result


def _h_cl_01(snapshot: CloudSnapshot, _parameters: EvaluationParameters) -> dict[str, str]:
    """Use trust issuer and static-credential metadata."""
    findings = _Findings.make()
    for state in _identity_states(snapshot, findings):
        if isinstance(state.trust, Unknown):
            findings.unknown.append(f"trust ({state.trust.reason})")
        elif findings.field(state.trust.issuer, "trust issuer") and not _is_github_actions_issuer(
            state.trust.issuer
        ):
            findings.gaps.append("an identity does not federate through the GitHub Actions issuer")
        credentials = state.static_credentials
        if isinstance(credentials, Unknown):
            findings.unknown.append(f"static credentials ({credentials.reason})")
        elif credentials:
            findings.gaps.append("an identity has a static credential")
    return _finish("H-CL-01", findings, "all CI identities use GitHub OIDC and have no static credentials")


def _is_github_actions_issuer(value: object) -> bool:
    if not isinstance(value, str) or any(character in value for character in "*?[]"):
        return False
    normalized = value.removesuffix("/")
    if normalized == GITHUB_ACTIONS_ISSUER:
        return True
    prefix = f"{GITHUB_ACTIONS_ISSUER}/"
    enterprise = normalized.removeprefix(prefix)
    return normalized.startswith(prefix) and bool(enterprise) and "/" not in enterprise


def _subject_claims(subject: object) -> dict[str, str] | None:
    """Parse a default or customized GitHub subject into exact key:value claims."""
    if not isinstance(subject, str) or any(character in subject for character in "*?[]"):
        return None
    parts = subject.split(":")
    if not parts or len(parts) % 2:
        return None
    claims: dict[str, str] = {}
    for index in range(0, len(parts), 2):
        key, value = parts[index : index + 2]
        if not key or not value or key in claims:
            return None
        claims[key] = value
    return claims


def _subject_validation_error(subject: object, repo: str) -> str | None:
    """Validate the default or customized repository/environment subject shape."""
    claims = _subject_claims(subject)
    if claims is None or not claims.get("environment"):
        return "subject is wildcarded, malformed, or does not name an environment"
    if "repo" in claims and claims["repo"] != repo:
        return "a subject names a different repository"
    if "repo" not in claims and "repository_id" not in claims:
        return "a subject does not name this repository"
    return None


def _expected_numeric_id(
    values: Mapping[str, str | Unknown] | None,
    identity_id: str | None,
    label: str,
    findings: _Findings,
) -> str | None:
    """Return an explicitly configured numeric ID; absent optional mappings skip the check."""
    if values is None or identity_id is None or identity_id not in values:
        return None
    value = values[identity_id]
    if isinstance(value, Unknown):
        findings.unknown.append(f"{label} for {identity_id} ({value.reason})")
        return None
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        findings.unknown.append(f"{label} for {identity_id} is invalid")
        return None
    return value


def _h_cl_02(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Use issuer, audiences, subjects, and the four normalized pinning fields."""
    findings = _Findings.make()
    for state in _identity_states(snapshot, findings):
        trust = state.trust
        if isinstance(trust, Unknown):
            findings.unknown.append(f"trust ({trust.reason})")
            continue
        identity_id = _identity_id(state, findings)
        if findings.field(trust.issuer, "trust issuer") and not _is_github_actions_issuer(trust.issuer):
            findings.gaps.append("issuer is not pinned to GitHub Actions")
        audiences = trust.audiences
        if isinstance(audiences, Unknown):
            findings.field(audiences, "trust audiences")
        elif not audiences or any(
            not audience or any(c in audience for c in "*?[]") for audience in audiences
        ):
            findings.gaps.append("audience is empty or not exact")
        subjects = trust.subjects
        if isinstance(subjects, Unknown):
            findings.field(subjects, "trust subjects")
        else:
            if not subjects:
                findings.gaps.append("subject is empty")
            for subject in subjects:
                claims = _subject_claims(subject)
                if problem := _subject_validation_error(subject, snapshot.repo):
                    findings.gaps.append(problem)
                    continue
                assert claims is not None
                if "repository_id" in claims:
                    repository_id_configured = (
                        parameters.expected_repository_ids is not None
                        and identity_id is not None
                        and identity_id in parameters.expected_repository_ids
                    )
                    expected_repository_id = _expected_numeric_id(
                        parameters.expected_repository_ids,
                        identity_id,
                        "expected repository ID",
                        findings,
                    )
                    if (
                        expected_repository_id is not None
                        and claims.get("repository_id") != expected_repository_id
                    ):
                        findings.gaps.append("a subject does not name the expected repository ID")
                    elif "repo" not in claims and not repository_id_configured:
                        findings.unknown.append(
                            "a customized subject names a repository ID whose repository is not configured"
                        )
                        findings.confirmations.append(f"confirm the repository ID belongs to {snapshot.repo}")
                if "repository_owner_id" in claims:
                    expected_owner_id = _expected_numeric_id(
                        parameters.expected_owner_ids, identity_id, "expected owner ID", findings
                    )
                    if (
                        expected_owner_id is not None
                        and claims.get("repository_owner_id") != expected_owner_id
                    ):
                        findings.gaps.append("a subject does not name the expected owner ID")
        for value, label in (
            (trust.environment_pinned, "environment pin"),
            (trust.repository_id_pinned, "repository ID pin"),
            (trust.owner_id_pinned, "owner ID pin"),
        ):
            if value is None:
                continue
            if findings.field(value, label) and value is not True:
                findings.gaps.append(f"{label} is absent")
    return _finish(
        "H-CL-02", findings, "every trust pins issuer, audience, environment, and supported numeric IDs"
    )


def _h_cl_03(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Check purpose and wildcard actions, without inferring writes from resource ``*``.

    The contract has no read/write marker, so a resource wildcard alone is not
    enough to reject actions that providers require to use ``*``.
    """
    findings = _Findings.make()
    purposes: list[str] = []
    for state in _identity_states(snapshot, findings):
        identity_id = _identity_id(state, findings)
        purpose = _parameter(parameters.purpose_by_identity, identity_id, "identity purpose", findings)
        if purpose is not None:
            if not isinstance(purpose, str) or not purpose.strip():
                findings.gaps.append("an identity has no purpose")
            else:
                purposes.append(purpose)
        permissions = state.permissions
        if isinstance(permissions, Unknown):
            findings.unknown.append(f"permissions ({permissions.reason})")
            continue
        if (
            findings.field(permissions.wildcard_write, "wildcard write")
            and permissions.wildcard_write is True
        ):
            findings.gaps.append("an identity has a wildcard write permission")
        grants = permissions.grants
        if isinstance(grants, Unknown):
            findings.unknown.append(f"grants ({grants.reason})")
            continue
        for grant in grants:
            action_readable = findings.field(grant.action_or_role, "grant action")
            effect_readable = findings.field(grant.effect, "grant effect")
            if action_readable and (not isinstance(grant.action_or_role, str) or not grant.action_or_role):
                findings.gaps.append("a grant has no action or role")
            if effect_readable and str(grant.effect).lower() != "allow":
                findings.gaps.append("the grants list contains a non-Allow entry")
            if action_readable and effect_readable and str(grant.effect).lower() == "allow":
                wildcard_risk = _wildcard_action_risk(grant.action_or_role)
                if wildcard_risk == "write":
                    findings.gaps.append("an Allow grant has a wildcard action or role that can cover writes")
                elif wildcard_risk == "unknown":
                    findings.unknown.append(
                        "an Allow grant has a wildcard action or role whose write reach is unknown"
                    )
                    findings.confirmations.append("confirm the wildcard action is read-only")
            resources = grant.resources
            if isinstance(resources, Unknown):
                findings.field(resources, "grant resources")
            elif not resources:
                findings.gaps.append("a grant has no resource scope")
    if len(purposes) != len(set(purposes)):
        findings.gaps.append("more than one identity has the same purpose")
    return _finish("H-CL-03", findings, "each purpose has one identity and every write is resource-scoped")


def _wildcard_action_risk(action: object) -> str | None:
    """Classify only normalized wildcard shapes that definitely cover writes."""
    if not isinstance(action, str) or not any(character in action for character in "*?"):
        return None
    normalized = action.casefold()
    if normalized in {"*", "*:*", "roles/*", "role/*"}:
        return "write"
    service, separator, operation = normalized.partition(":")
    if separator and service and not any(character in service for character in "*?") and operation == "*":
        return "write"
    if normalized.endswith(":role/*") or normalized.endswith("/roledefinitions/*"):
        return "write"
    return "unknown"


def _actions_overlap(first: str, second: str) -> bool:
    """Return whether two case-insensitive provider action globs intersect.

    Provider globs use ``*`` for any run (including empty) and ``?`` for one
    character. Brackets are literals, intentionally narrowing the old
    ``fnmatchcase`` behavior because provider action patterns do not define
    bracket classes.
    """
    normalized_first = first.casefold()
    normalized_second = second.casefold()
    pending = [(0, 0)]
    seen: set[tuple[int, int]] = set()
    while pending:
        first_index, second_index = pending.pop()
        if (first_index, second_index) in seen:
            continue
        seen.add((first_index, second_index))
        if first_index == len(normalized_first) and second_index == len(normalized_second):
            return True
        if first_index < len(normalized_first) and normalized_first[first_index] == "*":
            pending.append((first_index + 1, second_index))
            if second_index < len(normalized_second):
                pending.append((first_index, second_index + 1))
            continue
        if second_index < len(normalized_second) and normalized_second[second_index] == "*":
            pending.append((first_index, second_index + 1))
            if first_index < len(normalized_first):
                pending.append((first_index + 1, second_index))
            continue
        if first_index == len(normalized_first) or second_index == len(normalized_second):
            continue
        if (
            normalized_first[first_index] == "?"
            or normalized_second[second_index] == "?"
            or normalized_first[first_index] == normalized_second[second_index]
        ):
            pending.append((first_index + 1, second_index + 1))
    return False


def _deny_covers(action: str, denied: str, *, case_sensitive: bool = False) -> bool:
    """Return whether a deny pattern covers every action the action pattern matches.

    Actions compare without case; pass ``case_sensitive`` for resource names, which do not.
    Both are provider globs with the semantics of :func:`_actions_overlap`:
    ``*`` is any run, ``?`` one character, brackets are literals. A ``*`` in
    the action pattern is covered only by a ``*`` in the deny, and a ``?`` only
    by a ``?`` or a ``*``, so a narrower deny (``ec2:?`` against ``ec2:*``)
    never counts as covering a wider pattern. The check errs towards "not
    covered": a GAP, never a false PASS.
    """
    normalized_action = action if case_sensitive else action.casefold()
    normalized_denied = denied if case_sensitive else denied.casefold()
    pending = [(0, 0)]
    seen: set[tuple[int, int]] = set()
    while pending:
        action_index, denied_index = pending.pop()
        if (action_index, denied_index) in seen:
            continue
        seen.add((action_index, denied_index))
        if action_index == len(normalized_action) and denied_index == len(normalized_denied):
            return True
        if denied_index < len(normalized_denied) and normalized_denied[denied_index] == "*":
            pending.append((action_index, denied_index + 1))
            if action_index < len(normalized_action):
                pending.append((action_index + 1, denied_index))
            continue
        if action_index == len(normalized_action) or denied_index == len(normalized_denied):
            continue
        token = normalized_action[action_index]
        if token == "*":
            continue
        if normalized_denied[denied_index] == "?" or normalized_denied[denied_index] == token:
            pending.append((action_index + 1, denied_index + 1))
    return False


def _deny_is_unscoped(resources: tuple[str, ...]) -> bool:
    """Treat an empty resource list or an exact ``*`` entry as an unscoped deny."""
    return not resources or "*" in resources


def _h_cl_04(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Match actions case-insensitively against provider wildcards.

    A no-deny provider fails only on an overlapping Allow grant. A provider
    with denies receives coverage only from a Deny with an empty resource list
    or an exact ``*`` resource. Predefined roles cannot be expanded from this
    contract; adapters or audit configuration must provide their effective
    actions when that distinction is required.
    """
    findings = _Findings.make()
    for state in _identity_states(snapshot, findings):
        identity_id = _identity_id(state, findings)
        supports_denies = _parameter(parameters.supports_denies, identity_id, "deny support", findings)
        unneeded = _parameter(parameters.unneeded_actions, identity_id, "unneeded actions", findings)
        permissions = state.permissions
        if isinstance(permissions, Unknown):
            findings.unknown.append(f"permissions ({permissions.reason})")
            continue
        if supports_denies is None or unneeded is None:
            continue
        if not isinstance(supports_denies, bool) or not isinstance(unneeded, tuple):
            findings.unknown.append(f"deny inputs for {identity_id} are invalid")
            continue
        collection = permissions.denies if supports_denies else permissions.grants
        label = "denies" if supports_denies else "grants"
        if isinstance(collection, Unknown):
            findings.unknown.append(f"{label} ({collection.reason})")
            continue
        if supports_denies:
            covered: set[str] = set()
            uncertain: set[str] = set()
            for grant in collection:
                action_readable = findings.field(grant.action_or_role, "denies action")
                if action_readable and not isinstance(grant.action_or_role, str):
                    findings.unknown.append("deny action is invalid")
                    action_readable = False
                possible_actions = (
                    {
                        action
                        for action in unneeded
                        if isinstance(grant.action_or_role, str)
                        and _deny_covers(action, grant.action_or_role)
                    }
                    if action_readable
                    else set(unneeded)
                )
                if not possible_actions:
                    continue
                effect_readable = findings.field(grant.effect, "deny effect")
                if effect_readable and str(grant.effect).lower() != "deny":
                    findings.gaps.append("the denies list contains a non-Deny entry")
                    continue
                if not action_readable or not effect_readable:
                    uncertain.update(possible_actions)
                    continue
                resources = grant.resources
                if isinstance(resources, Unknown):
                    findings.unknown.append(f"deny resources ({resources.reason})")
                    uncertain.update(possible_actions)
                elif not isinstance(resources, tuple) or any(
                    not isinstance(resource, str) for resource in resources
                ):
                    findings.unknown.append("deny resources are invalid")
                    uncertain.update(possible_actions)
                elif _deny_is_unscoped(resources):
                    covered.update(possible_actions)
            missing = set(unneeded) - covered - uncertain
            if missing:
                findings.gaps.append("unneeded actions are not explicitly denied at unscoped resources")
        else:
            for grant in collection:
                action = grant.action_or_role
                if isinstance(action, Unknown):
                    findings.unknown.append(f"grants action ({action.reason})")
                    continue
                if not isinstance(action, str):
                    findings.unknown.append("grant action is invalid")
                    continue
                if not any(_actions_overlap(unneeded_action, action) for unneeded_action in unneeded):
                    continue
                effect = grant.effect
                if isinstance(effect, Unknown):
                    findings.unknown.append(f"grant effect ({effect.reason})")
                elif str(effect).lower() == "allow":
                    findings.gaps.append("an unneeded action overlaps an Allow grant")
    return _finish("H-CL-04", findings, "unneeded services are denied or not granted")


def _h_cl_05(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Check change ordering and bound duration by job and provider minimums."""
    findings = _Findings.make()
    minimums = parameters.provider_minimum_session_seconds
    if isinstance(minimums, Unknown):
        minimum_values: Mapping[str, int] | None = None
        minimum_problem = f"provider session minimums ({minimums.reason})"
    elif not isinstance(minimums, Mapping) or any(
        not isinstance(provider, str) or not provider or not isinstance(seconds, int) or seconds <= 0
        for provider, seconds in minimums.items()
    ):
        minimum_values = None
        minimum_problem = "provider session minimums are invalid"
    else:
        minimum_values = minimums
        minimum_problem = ""
    for state in _identity_states(snapshot, findings):
        identity_id = _identity_id(state, findings)
        longest = _parameter(parameters.longest_job_seconds, identity_id, "longest job duration", findings)
        applied_before = _parameter(
            parameters.applied_before_workflow,
            identity_id,
            "cloud change ordering",
            findings,
        )
        if applied_before is None:
            findings.confirmations.append(
                "confirm the cloud change is applied before the workflow that relies on it"
            )
        elif not isinstance(applied_before, bool):
            findings.unknown.append(f"cloud change ordering for {identity_id} is invalid")
            findings.confirmations.append(
                "confirm the cloud change is applied before the workflow that relies on it"
            )
        elif not applied_before:
            findings.gaps.append("the cloud change was not applied before the workflow that relies on it")
        limit = state.session_limit
        if isinstance(limit, Unknown):
            findings.unknown.append(f"session limit ({limit.reason})")
            continue
        if not findings.field(limit.max_seconds, "session maximum"):
            continue
        if not isinstance(limit.max_seconds, int) or limit.max_seconds <= 0:
            findings.gaps.append("session maximum is not a positive duration")
            continue
        if longest is None:
            continue
        if not isinstance(longest, int) or longest <= 0:
            findings.unknown.append(f"longest job duration for {identity_id} is invalid")
            continue
        if limit.max_seconds < longest:
            findings.gaps.append("session maximum is shorter than the longest job")
            continue
        if limit.max_seconds == longest:
            continue
        if minimum_values is None:
            findings.unknown.append(minimum_problem)
            continue
        provider = state.identity.provider
        if isinstance(provider, Unknown):
            findings.unknown.append(f"identity provider ({provider.reason})")
            continue
        if not isinstance(provider, str) or not provider:
            findings.unknown.append("identity provider is missing")
            continue
        minimum_by_provider = {name.casefold(): seconds for name, seconds in minimum_values.items()}
        provider_minimum = minimum_by_provider.get(provider.casefold())
        if provider_minimum is None:
            findings.unknown.append(f"{provider}: provider session minimum is not configured")
            findings.confirmations.append(f"confirm whether {provider} lets the lifetime go lower")
        elif limit.max_seconds > max(longest, provider_minimum):
            findings.gaps.append("session maximum exceeds the longest job and configured provider floor")
    return _finish(
        "H-CL-05",
        findings,
        "each cloud change precedes its workflow and each session maximum fits its job/provider bound",
    )


def _h_cl_06(snapshot: CloudSnapshot, _parameters: EvaluationParameters) -> dict[str, str]:
    """Use all six protection fields and enforce one lifecycle owner per target."""
    findings = _Findings.make()
    if not snapshot.storage:
        findings.unknown.append("no published storage target was supplied")
    owners_by_target: dict[str, set[str]] = {}
    for state in snapshot.storage:
        protection = state.protection
        if isinstance(protection, Unknown):
            findings.unknown.append(f"storage protection for {state.target} ({protection.reason})")
            continue
        checks = (
            (protection.versioning, True, "versioning is off"),
            (protection.delete_protection, True, "delete protection is off"),
            (protection.ci_can_delete_versions, False, "CI can delete versions"),
            (protection.ci_can_change_protection, False, "CI can change storage protection"),
        )
        for value, expected, gap in checks:
            if value is None:
                findings.unknown.append(f"{state.target}: provider does not record {gap.split(' is ')[0]}")
            elif findings.field(value, f"{state.target}: {gap}") and value is not expected:
                findings.gaps.append(f"{state.target}: {gap}")
        if False in (protection.ci_can_delete_versions, protection.ci_can_change_protection):
            _identity_states(snapshot, findings)
        retention = protection.retention_days
        if retention is None:
            findings.unknown.append(f"{state.target}: provider does not record retention")
        elif (
            findings.field(retention, f"{state.target}: retention")
            and not isinstance(retention, Unbounded)
            and (not isinstance(retention, int) or isinstance(retention, bool) or retention <= 0)
        ):
            findings.gaps.append(f"{state.target}: retention is not positive")
        owner = protection.lifecycle_owner_hint
        if owner is None:
            findings.unknown.append(f"{state.target}: provider does not record lifecycle owner")
        elif findings.field(owner, f"{state.target}: lifecycle owner"):
            if not isinstance(owner, str) or not owner.strip():
                findings.gaps.append(f"{state.target}: lifecycle owner is not identified")
            else:
                owners_by_target.setdefault(state.target, set()).add(owner)
    for target, owners in owners_by_target.items():
        if len(owners) > 1:
            findings.gaps.append(f"{target}: more than one place owns lifecycle configuration")
    return _finish(
        "H-CL-06", findings, "published storage preserves protected versions under one lifecycle owner"
    )


def _timestamp_is_before(value: datetime, cutoff: datetime) -> bool | None:
    if value.tzinfo is None or cutoff.tzinfo is None:
        return None
    return value < cutoff


def _h_cl_07(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Compare identities with workflow logins and apply the time rule to credentials."""
    findings = _Findings.make()
    identity_evidence: list[str] = []
    cutoff = parameters.unused_before
    if isinstance(cutoff, Unknown):
        cutoff_value: datetime | None = None
        cutoff_problem = f"unused threshold ({cutoff.reason})"
    elif not isinstance(cutoff, datetime) or cutoff.tzinfo is None:
        cutoff_value = None
        cutoff_problem = "unused threshold is missing or has no timezone"
    else:
        cutoff_value = cutoff
        cutoff_problem = None
    for state in _identity_states(snapshot, findings):
        identity_id = _identity_id(state, findings)
        if identity_id is not None:
            identity_evidence.append(_identity_last_used_evidence(identity_id, state.last_used, cutoff_value))
        referenced = _parameter(
            parameters.referenced_by_workflows,
            identity_id,
            "workflow reference",
            findings,
        )
        if referenced is None:
            if identity_id is not None:
                findings.confirmations.append(f"confirm a workflow still logs in as {identity_id}")
        elif not isinstance(referenced, bool):
            findings.unknown.append(f"workflow reference for {identity_id} is invalid")
            findings.confirmations.append(f"confirm a workflow still logs in as {identity_id}")
        elif not referenced:
            findings.gaps.append(f"{identity_id}: no workflow uses this identity any more")
        credentials = state.static_credentials
        if isinstance(credentials, Unknown):
            findings.unknown.append(f"static credentials ({credentials.reason})")
        else:
            if credentials and cutoff_problem is not None:
                findings.unknown.append(cutoff_problem)
            for credential in credentials:
                label = f"credential {credential.id}"
                if isinstance(credential.last_used, NeverUsed):
                    _check_never_used_credential(label, credential.created, cutoff_value, findings)
                elif credential.last_used is None:
                    findings.unknown.append(f"provider does not record last use of {label}")
                else:
                    _check_last_used(label, credential.last_used, cutoff_value, findings)
    result = _finish(
        "H-CL-07",
        findings,
        "every identity is used by a current workflow and every credential satisfies the cutoff",
    )
    if identity_evidence:
        result["evidence"] += "; supporting identity last-use evidence: " + "; ".join(identity_evidence)
    return result


def _identity_last_used_evidence(
    label: str, value: ProviderOptional[datetime], cutoff: datetime | None
) -> str:
    """Render identity last use as evidence without letting it decide H-CL-07."""
    if isinstance(value, Unknown):
        return f"last use of {label} is unreadable ({value.reason})"
    if value is None:
        return f"provider does not record last use of {label}"
    if not isinstance(value, datetime):
        return f"last use of {label} is invalid"
    if value.tzinfo is None:
        return f"last use of {label} has no timezone"
    if cutoff is not None and value < cutoff:
        return f"last use of {label} was before the cutoff at {value.isoformat()}"
    return f"last use of {label} was {value.isoformat()}"


def _check_last_used(
    label: str,
    value: MaybeUnknown[datetime],
    cutoff: datetime | None,
    findings: _Findings,
) -> None:
    if isinstance(value, Unknown):
        findings.unknown.append(f"last use of {label} ({value.reason})")
    elif not isinstance(value, datetime):
        findings.unknown.append(f"last use of {label} is invalid")
    elif cutoff is not None:
        before = _timestamp_is_before(value, cutoff)
        if before is None:
            findings.unknown.append(f"last use of {label} has no timezone")
        elif before:
            findings.gaps.append(f"{label} has not been used since the cutoff")


def _check_never_used_credential(
    label: str,
    created: ProviderOptional[datetime],
    cutoff: datetime | None,
    findings: _Findings,
) -> None:
    if isinstance(created, Unknown):
        findings.unknown.append(f"creation time of {label} ({created.reason})")
    elif created is None:
        findings.unknown.append(f"provider does not record creation time of {label}")
    elif not isinstance(created, datetime):
        findings.unknown.append(f"creation time of {label} is invalid")
    elif cutoff is not None:
        before = _timestamp_is_before(created, cutoff)
        if before is None:
            findings.unknown.append(f"creation time of {label} has no timezone")
        elif before:
            findings.gaps.append(f"{label} was never used and was created before the cutoff")


def _h_cl_08(snapshot: CloudSnapshot, parameters: EvaluationParameters) -> dict[str, str]:
    """Compare trust subjects with explicit default or immutable repository subjects."""
    findings = _Findings.make()
    for state in _identity_states(snapshot, findings):
        identity_id = _identity_id(state, findings)
        expected = _parameter(parameters.expected_subjects, identity_id, "expected OIDC subjects", findings)
        trust = state.trust
        if isinstance(trust, Unknown):
            findings.unknown.append(f"trust ({trust.reason})")
            continue
        subjects = trust.subjects
        if isinstance(subjects, Unknown):
            findings.field(subjects, "trust subjects")
            continue
        if expected is None:
            continue
        subjects_valid = isinstance(subjects, tuple) and bool(subjects)
        if not subjects_valid:
            findings.gaps.append("trust subjects are empty or invalid")
        else:
            for subject in subjects:
                if problem := _subject_validation_error(subject, snapshot.repo):
                    findings.gaps.append(problem)
                    subjects_valid = False
        expected_valid = isinstance(expected, tuple) and bool(expected)
        if not expected_valid:
            findings.unknown.append(f"expected OIDC subjects for {identity_id} are invalid")
        else:
            for subject in expected:
                if problem := _subject_validation_error(subject, snapshot.repo):
                    findings.gaps.append(problem)
                    expected_valid = False
        if subjects_valid and expected_valid and set(subjects) != set(expected):
            findings.gaps.append("trust subjects do not match the repository OIDC subject format")
    return _finish("H-CL-08", findings, "trust subjects exactly match the repository OIDC subject format")


def _audit_measure(
    measure_id: str,
    snapshot: CloudSnapshot,
    decide: Callable[[AuditLogging, _Findings], str],
) -> dict[str, str]:
    """Apply the shared not-applicable and unreadable rules, then ``decide``.

    ``decide`` adds the measure's own gaps and unknowns, including the
    central-owner rule it applies, and returns its PASS evidence.
    """
    logging = snapshot.audit_logging
    if isinstance(logging, NoCloud):
        return _record(measure_id, "PASS", NOTHING_TO_CHECK + NO_CLOUD_REASON)
    findings = _Findings.make()
    if isinstance(logging, Unknown):
        findings.unknown.append(f"audit logging ({logging.reason})")
        return _finish(measure_id, findings, "")
    if not isinstance(logging, AuditLogging):
        findings.unknown.append("audit logging record is invalid")
        return _finish(measure_id, findings, "")
    passed = decide(logging, findings)
    return _finish(measure_id, findings, passed)


def _managed_elsewhere(logging: AuditLogging, findings: _Findings) -> bool:
    """Record UNKNOWN for logging managed (or possibly managed) outside the selected scope."""
    owner = logging.owner_outside_scope
    if owner is None:
        return False
    if isinstance(owner, Unknown):
        findings.unknown.append(f"audit logging owner ({owner.reason})")
    elif not isinstance(owner, str) or not owner.strip():
        findings.unknown.append("central owner not identified")
        findings.confirmations.append("find who manages the audit logging and confirm with them")
    else:
        findings.unknown.append(f"managed by {owner}; confirm with them")
        findings.confirmations.append(
            f"confirm with {owner} that the audit logging meets this measure, then record the confirmation"
        )
    return True


def _audit_flag(value: object, expected: bool, gap: str, label: str, findings: _Findings) -> None:
    """Record a GAP when a readable boolean differs from ``expected``; ``None`` is unrecorded."""
    if value is None:
        findings.unknown.append(f"the provider does not record {label}")
    elif findings.field(value, label) and value is not expected:
        findings.gaps.append(gap)


def _h_cl_13(snapshot: CloudSnapshot, _parameters: EvaluationParameters) -> dict[str, str]:
    """Management operations are logged in every region, with log validation where offered."""

    def decide(logging: AuditLogging, findings: _Findings) -> str:
        if _managed_elsewhere(logging, findings):
            return ""
        _audit_flag(
            logging.management_all_regions,
            True,
            "management operations are not logged in every region",
            "management-event coverage",
            findings,
        )
        # None means the provider has no log-integrity feature; anything else but True,
        # including a value that is not a bool, is treated as validation being off.
        validation = logging.log_validation
        if validation is not None and findings.field(validation, "log validation") and validation is not True:
            findings.gaps.append("log file validation is off")
        return "administrative, write and identity operations are logged in every region"

    return _audit_measure("H-CL-13", snapshot, decide)


def _h_cl_14(snapshot: CloudSnapshot, _parameters: EvaluationParameters) -> dict[str, str]:
    """Secret and key reads and writes, and publishing-storage writes, are logged."""

    def decide(logging: AuditLogging, findings: _Findings) -> str:
        if _managed_elsewhere(logging, findings):
            return ""
        _audit_flag(
            logging.secret_and_key_reads_logged,
            True,
            "reads of secrets and keys are not logged",
            "secret and key read logging",
            findings,
        )
        _audit_flag(
            logging.secret_and_key_writes_logged,
            True,
            "writes of secrets and keys are not logged",
            "secret and key write logging",
            findings,
        )
        targets = [
            target for target in snapshot.publishing_targets if isinstance(target, str) and target.strip()
        ]
        if not targets:
            findings.unknown.append("no publishing storage target was supplied")
        else:
            _audit_flag(
                logging.publishing_writes_logged,
                True,
                "writes to publishing storage are not logged",
                "publishing write logging",
                findings,
            )
        return "reads and writes of secrets and keys, and writes to publishing storage, are logged"

    return _audit_measure("H-CL-14", snapshot, decide)


def _h_cl_15(snapshot: CloudSnapshot, _parameters: EvaluationParameters) -> dict[str, str]:
    """The logs land in immutable storage under a locked retention that CI cannot change."""

    def decide(logging: AuditLogging, findings: _Findings) -> str:
        # Permissions acting inside the selected scope fail the measure even when the
        # destination is managed elsewhere; only the destination facts defer to its owner.
        permissions = logging.ci_disabling_permissions
        label = "CI permissions that can disable or redirect the audit log"
        if permissions is None:
            findings.unknown.append(f"the provider does not record {label}")
        elif findings.field(permissions, label):
            if not isinstance(permissions, tuple) or any(
                not isinstance(permission, str) for permission in permissions
            ):
                findings.unknown.append(f"{label} are invalid")
            elif permissions:
                findings.gaps.append(
                    "a CI identity can disable or redirect the audit log (" + ", ".join(permissions) + ")"
                )
            else:
                _identity_states(snapshot, findings)
        retention = logging.retention_days
        if _managed_elsewhere(logging, findings):
            return ""
        _audit_flag(
            logging.destination_immutable,
            True,
            "the audit log destination is not immutable",
            "audit log destination immutability",
            findings,
        )
        _audit_flag(
            logging.retention_locked,
            True,
            "the audit log retention is not locked",
            "audit log retention lock",
            findings,
        )
        if retention is None:
            findings.unknown.append("the provider does not record audit log retention")
        elif (
            findings.field(retention, "audit log retention")
            and not isinstance(retention, Unbounded)
            and (not isinstance(retention, int) or isinstance(retention, bool) or retention <= 0)
        ):
            findings.gaps.append("the audit log retention is not positive")
        kept = "with no expiry" if isinstance(retention, Unbounded) else f"for {retention} days"
        return (
            f"the audit logs land in immutable storage, kept {kept} under a locked retention, "
            "and no CI identity can disable or redirect them (not judged: identities of other accounts or "
            "projects, SAML provider changes, and identities in a resource group CI can change)"
        )

    return _audit_measure("H-CL-15", snapshot, decide)


_EVALUATORS = {
    "H-CL-01": _h_cl_01,
    "H-CL-02": _h_cl_02,
    "H-CL-03": _h_cl_03,
    "H-CL-04": _h_cl_04,
    "H-CL-05": _h_cl_05,
    "H-CL-06": _h_cl_06,
    "H-CL-07": _h_cl_07,
    "H-CL-08": _h_cl_08,
    "H-CL-13": _h_cl_13,
    "H-CL-14": _h_cl_14,
    "H-CL-15": _h_cl_15,
}


def evaluate_measure(
    measure_id: str, snapshot: CloudSnapshot, parameters: EvaluationParameters = EvaluationParameters()
) -> dict[str, str]:
    """Evaluate one decidable H-CL measure from normalized records only."""
    try:
        evaluator = _EVALUATORS[measure_id]
    except KeyError:
        raise ValueError(f"{measure_id} is not a normalized cloud-contract measure") from None
    return evaluator(snapshot, parameters)


def evaluate_cloud(
    snapshot: CloudSnapshot, parameters: EvaluationParameters = EvaluationParameters()
) -> list[dict[str, str]]:
    """Evaluate catalogue H-CL-01..08 and H-CL-13..15 in catalogue order; H-CL-09..12 are T20b."""
    catalogue_ids = [str(measure["id"]) for measure in measures()]
    missing = set(DECIDABLE_MEASURES) - set(catalogue_ids)
    if missing:
        raise RuntimeError(f"catalogue is missing cloud measures: {', '.join(sorted(missing))}")
    return [
        evaluate_measure(measure_id, snapshot, parameters)
        for measure_id in catalogue_ids
        if measure_id in _EVALUATORS
    ]
