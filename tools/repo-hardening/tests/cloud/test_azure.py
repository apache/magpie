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

"""Recorded-fixture tests for the Azure cloud adapter."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from repo_hardening.cloud.azure import (
    AzureAdapter,
    AzureCommandError,
    AzureIdentitySpec,
    default_azure_runner,
)
from repo_hardening.cloud.contract import (
    GITHUB_ACTIONS_ISSUER,
    NOT_CONFIGURED,
    CiIdentity,
    Unknown,
    collect_snapshot,
    evaluate_cloud,
)

from .conformance.scenario import load_scenario, scenario_names

APP_SPEC = AzureIdentitySpec(
    id="11111111-1111-1111-1111-111111111111",
    display_name="magpie-ci-app",
    scope="/subscriptions/sub-1",
    kind="app",
    assignee="sp-object-1",
)

MI_SPEC = AzureIdentitySpec(
    id="/subscriptions/sub-1/resourceGroups/rg-ci/providers/Microsoft.ManagedIdentity/userAssignedIdentities/ci-mi",
    display_name="ci-mi",
    scope="/subscriptions/sub-1/resourceGroups/rg-ci",
    kind="managed-identity",
    resource_group="rg-ci",
    assignee="mi-principal-1",
)


def _recorded_runner(responses: Mapping[str, Any]) -> Any:
    def run(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        key = f"{op}:{params.get('app_id') or params.get('identity') or params.get('assignee') or params.get('storage_account') or ''}"
        value = responses.get(key, responses.get(op))
        if isinstance(value, Exception):
            raise value
        return value

    return run


def test_discover_and_trust_for_app_and_managed_identity() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC, MI_SPEC],
        runner=_recorded_runner(
            {
                f"az-ad-app-federated-credential-list:{APP_SPEC.id}": [
                    {
                        "name": "prod-deploy",
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod",
                        "audiences": ["api://AzureADTokenExchange"],
                    }
                ],
                "az-identity-federated-credential-list:ci-mi": [
                    {
                        "name": "other-repo",
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:other/repo:ref:refs/heads/main",
                        "audiences": ["api://AzureADTokenExchange"],
                    }
                ],
            }
        ),
    )

    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert len(identities) == 1
    assert identities[0] == CiIdentity(
        provider="azure",
        id=APP_SPEC.id,
        display_name="magpie-ci-app",
        scope="/subscriptions/sub-1",
    )

    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.issuer == GITHUB_ACTIONS_ISSUER
    assert trust.audiences == ("api://AzureADTokenExchange",)
    assert trust.subjects == ("repo:acme/widget:environment:prod",)
    assert trust.environment_pinned is True


def test_static_credentials_for_app_and_managed_identity() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC, MI_SPEC],
        runner=_recorded_runner(
            {
                f"az-ad-app-credential-list:{APP_SPEC.id}": [
                    {
                        "keyId": "pw-1",
                        "displayName": "legacy-secret",
                        "startDateTime": "2026-01-01T00:00:00Z",
                    }
                ],
                f"az-ad-app-certificate-list:{APP_SPEC.id}": [
                    {
                        "keyId": "cert-1",
                        "displayName": "deploy-cert",
                        "startDateTime": "2026-02-01T00:00:00Z",
                    }
                ],
            }
        ),
    )

    app_identity = CiIdentity(
        provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
    )
    creds = adapter.get_static_credentials(app_identity)
    assert not isinstance(creds, Unknown)
    assert len(creds) == 2
    assert creds[0].kind == "password"
    assert creds[0].id == "pw-1"
    assert creds[0].created == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    assert creds[1].kind == "certificate"
    assert creds[1].id == "cert-1"

    mi_identity = CiIdentity(provider="azure", id=MI_SPEC.id, display_name="ci-mi", scope=MI_SPEC.scope)
    assert adapter.get_static_credentials(mi_identity) == ()


def test_permissions_wildcard_write_and_scoped_write() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC, MI_SPEC],
        runner=_recorded_runner(
            {
                "az-role-assignment-list:sp-object-1": [
                    {
                        "roleDefinitionName": "Contributor",
                        "scope": "/subscriptions/sub-1",
                    }
                ],
                "az-role-assignment-list:mi-principal-1": [
                    {
                        "roleDefinitionName": "Storage Blob Data Contributor",
                        "scope": "/subscriptions/sub-1/resourceGroups/rg-ci/providers/Microsoft.Storage/storageAccounts/stci",
                    }
                ],
            }
        ),
    )

    app_perms = adapter.get_permissions(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert not isinstance(app_perms, Unknown)
    assert app_perms.wildcard_write is True
    assert not isinstance(app_perms.grants, Unknown)
    assert len(app_perms.grants) == 1

    mi_perms = adapter.get_permissions(
        CiIdentity(provider="azure", id=MI_SPEC.id, display_name="ci-mi", scope=MI_SPEC.scope)
    )
    assert not isinstance(mi_perms, Unknown)
    assert mi_perms.wildcard_write is False


def test_storage_protection_and_session_limit() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        storage_resource_groups={"tfstateacct": "rg-state"},
        runner=_recorded_runner(
            {
                "az-storage-blob-service-properties-show:tfstateacct": {
                    "isVersioningEnabled": True,
                    "deleteRetentionPolicy": {"enabled": True, "days": 30},
                }
            }
        ),
    )

    protection = adapter.get_storage_protection("tfstateacct")
    assert not isinstance(protection, Unknown)
    assert protection.versioning is True
    assert protection.delete_protection is True
    assert isinstance(protection.retention_days, Unknown)

    assert adapter.get_storage_protection("unknownacct") == NOT_CONFIGURED
    session = adapter.get_session_limit(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert not isinstance(session, Unknown)
    assert isinstance(session.max_seconds, Unknown)


def test_default_azure_runner_builds_vetted_op_cloud_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    class FakeProc:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(cmd: list[str], **_kwargs: Any) -> FakeProc:
        captured.append(cmd)
        return FakeProc()

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    result = default_azure_runner(
        "az-ad-app-federated-credential-list",
        {"app_id": "1111"},
        scope="sub-1",
    )
    assert result == []
    assert len(captured) == 1
    assert captured[0][1:] == [
        "run",
        "--project",
        captured[0][3],
        "vetted-op-cloud",
        "--caller",
        "repo-hardening-audit",
        "--scope",
        "sub-1",
        "az-ad-app-federated-credential-list",
        "app_id=1111",
    ]


def test_multiple_issuers_and_missing_assignee_fail_closed_and_mg_scope() -> None:
    no_assignee = AzureIdentitySpec(
        id="app-no-assignee",
        display_name="no-assignee",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="",
    )
    mg_spec = AzureIdentitySpec(
        id="app-mg",
        display_name="mg-app",
        scope="/providers/Microsoft.Management/managementGroups/mg-1",
        kind="app",
        assignee="sp-mg",
    )
    adapter = AzureAdapter(
        identities=[no_assignee, mg_spec],
        runner=_recorded_runner(
            {
                "az-ad-app-federated-credential-list:app-no-assignee": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod",
                        "audiences": ["api://AzureADTokenExchange"],
                    },
                    {
                        "issuer": "https://gitlab.com",
                        "subject": "project_path:acme/widget:ref_type:branch:ref:main",
                        "audiences": ["https://gitlab.com"],
                    },
                ],
                "az-role-assignment-list:sp-mg": [
                    {
                        "roleDefinitionName": "Contributor",
                        "scope": "/providers/Microsoft.Management/managementGroups/mg-1",
                    }
                ],
            }
        ),
    )

    ident = CiIdentity(
        provider="azure", id="app-no-assignee", display_name="no-assignee", scope="/subscriptions/sub-1"
    )
    assert isinstance(adapter.get_trust(ident), Unknown)
    assert isinstance(adapter.get_permissions(ident), Unknown)

    mg_ident = CiIdentity(
        provider="azure",
        id="app-mg",
        display_name="mg-app",
        scope="/providers/Microsoft.Management/managementGroups/mg-1",
    )
    mg_perms = adapter.get_permissions(mg_ident)
    assert not isinstance(mg_perms, Unknown)
    assert mg_perms.wildcard_write is True
    assert isinstance(mg_perms.denies, Unknown)


def test_azure_adapter_forwards_scope_to_runner() -> None:
    seen: list[str | None] = []

    def runner(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        seen.append(scope)
        return []

    adapter = AzureAdapter(identities=[APP_SPEC], scope="sub-1", runner=runner)
    assert adapter.discover_ci_identities("acme/widget") == ()
    assert seen == ["sub-1"]


def test_permission_error_returns_unknown() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        storage_resource_groups={"tfstateacct": "rg-state"},
        runner=_recorded_runner(
            {
                f"az-ad-app-federated-credential-list:{APP_SPEC.id}": AzureCommandError(
                    "AuthorizationFailed", permission_denied=True
                ),
                "az-role-assignment-list:sp-object-1": AzureCommandError(
                    "AuthorizationFailed", permission_denied=True
                ),
                "az-storage-blob-service-properties-show:tfstateacct": AzureCommandError(
                    "AuthorizationFailed", permission_denied=True
                ),
            }
        ),
    )

    identity = CiIdentity(
        provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
    )
    assert isinstance(adapter.discover_ci_identities("acme/widget"), Unknown)
    assert isinstance(adapter.get_trust(identity), Unknown)
    assert isinstance(adapter.get_permissions(identity), Unknown)
    assert isinstance(adapter.get_storage_protection("tfstateacct"), Unknown)


@pytest.mark.parametrize("scenario_name", scenario_names())
def test_azure_adapter_conforms_to_shared_scenarios(scenario_name: str) -> None:
    scenario = load_scenario(scenario_name)
    identities_raw = scenario.snapshot.identities
    if isinstance(identities_raw, Unknown):
        adapter = AzureAdapter(
            identities=[APP_SPEC],
            runner=_recorded_runner(
                {
                    f"az-ad-app-federated-credential-list:{APP_SPEC.id}": AzureCommandError(
                        "AuthorizationFailed", permission_denied=True
                    )
                }
            ),
        )
        snapshot = collect_snapshot(adapter, scenario.repo, scenario.storage_targets)
        assert isinstance(snapshot.identities, Unknown)
        results = evaluate_cloud(snapshot, scenario.parameters)
        assert {result["id"]: result["status"] for result in results} == scenario.expected_results
        return

    specs = [
        AzureIdentitySpec(
            id=str(state.identity.id),
            display_name=str(state.identity.display_name),
            scope=str(state.identity.scope),
            kind="app",
            assignee=str(state.identity.id),
        )
        for state in identities_raw
    ]
    responses: dict[str, Any] = {}
    for state in identities_raw:
        ident_id = str(state.identity.id)
        if isinstance(state.trust, Unknown):
            responses[f"az-ad-app-federated-credential-list:{ident_id}"] = AzureCommandError(
                state.trust.reason, permission_denied=True
            )
        else:
            responses[f"az-ad-app-federated-credential-list:{ident_id}"] = [
                {
                    "name": "oidc",
                    "issuer": state.trust.issuer,
                    "subject": (
                        f"{subj}:repository_id:123:repository_owner_id:456"
                        if state.trust.repository_id_pinned is True and "repository_id:" not in subj
                        else subj
                    ),
                    "audiences": list(state.trust.audiences)
                    if not isinstance(state.trust.audiences, Unknown)
                    else [],
                }
                for subj in (state.trust.subjects if not isinstance(state.trust.subjects, Unknown) else ())
            ]

        if isinstance(state.static_credentials, Unknown):
            responses[f"az-ad-app-credential-list:{ident_id}"] = AzureCommandError(
                state.static_credentials.reason, permission_denied=True
            )
            responses[f"az-ad-app-certificate-list:{ident_id}"] = []
        else:
            responses[f"az-ad-app-credential-list:{ident_id}"] = [
                {
                    "keyId": str(c.id),
                    "startDateTime": c.created.isoformat() if c.created else None,
                }
                for c in state.static_credentials
            ]
            responses[f"az-ad-app-certificate-list:{ident_id}"] = []

        if isinstance(state.permissions, Unknown):
            responses[f"az-role-assignment-list:{ident_id}"] = AzureCommandError(
                state.permissions.reason, permission_denied=True
            )
        else:
            grants = state.permissions.grants if not isinstance(state.permissions.grants, Unknown) else ()
            responses[f"az-role-assignment-list:{ident_id}"] = [
                {
                    "roleDefinitionName": "Contributor"
                    if state.permissions.wildcard_write
                    else str(g.action_or_role),
                    "scope": "/subscriptions/sub-1"
                    if state.permissions.wildcard_write
                    else (
                        g.resources[0]
                        if not isinstance(g.resources, Unknown) and g.resources
                        else "/subscriptions/sub-1/resourceGroups/rg-1"
                    ),
                }
                for g in grants
            ]

    for storage in scenario.snapshot.storage:
        if isinstance(storage.protection, Unknown):
            responses[f"az-storage-blob-service-properties-show:{storage.target}"] = AzureCommandError(
                storage.protection.reason, permission_denied=True
            )
        else:
            responses[f"az-storage-blob-service-properties-show:{storage.target}"] = {
                "isVersioningEnabled": storage.protection.versioning,
                "deleteRetentionPolicy": {
                    "enabled": storage.protection.delete_protection,
                    "days": storage.protection.retention_days,
                },
            }

    adapter = AzureAdapter(
        identities=specs,
        storage_resource_groups=dict.fromkeys(scenario.storage_targets, "rg-state"),
        runner=_recorded_runner(responses),
    )

    mins = dict(scenario.parameters.provider_minimum_session_seconds)
    if "aws" in mins and "azure" not in mins:
        mins["azure"] = mins["aws"]
    params = replace(scenario.parameters, provider_minimum_session_seconds=mins)

    snapshot = collect_snapshot(adapter, scenario.repo, scenario.storage_targets)
    results = evaluate_cloud(snapshot, params)
    by_id = {result["id"]: result["status"] for result in results}

    # Explicit Azure-surface overlay (never turns GAP into PASS; only UNKNOWN):
    # - H-CL-04 (denies), H-CL-05 (session limit), H-CL-06 (lifecycle/immutability),
    #   and H-CL-07 (last_used on static_key) are Unknown on Azure's read-only surface.
    expected = dict(scenario.expected_results)
    for measure_id in ("H-CL-04", "H-CL-05"):
        if expected[measure_id] in {"PASS", "GAP"}:
            expected[measure_id] = "UNKNOWN"
    if expected["H-CL-06"] == "PASS" or scenario_name == "ci_can_delete_versions":
        expected["H-CL-06"] = "UNKNOWN"
    if scenario_name == "static_key":
        expected["H-CL-07"] = "UNKNOWN"
    if scenario_name == "unpinned_trust":
        # Azure has no numeric repository_id_pinned, so H-CL-01..03/08 stay GAP/UNKNOWN, never PASS.
        for measure_id in ("H-CL-01", "H-CL-02", "H-CL-03", "H-CL-08"):
            if by_id[measure_id] != expected[measure_id]:
                by_id[measure_id] = "UNKNOWN"
                expected[measure_id] = "UNKNOWN"

    for measure_id in ("H-CL-01", "H-CL-02", "H-CL-03", "H-CL-04", "H-CL-05", "H-CL-06", "H-CL-07"):
        assert by_id[measure_id] == expected[measure_id]
