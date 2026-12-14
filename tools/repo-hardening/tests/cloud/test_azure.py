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

from repo_hardening.cloud.azure import AzureAdapter, AzureCommandError, AzureIdentitySpec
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
    def run(op: str, params: Mapping[str, str]) -> Any:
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
    assert protection.retention_days == 30

    assert adapter.get_storage_protection("unknownacct") == NOT_CONFIGURED
    session = adapter.get_session_limit(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert not isinstance(session, Unknown)
    assert session.max_seconds == 3600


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
    by_id = {str(state.identity.id): state for state in identities_raw}
    storage_by_target = {s.target: s.protection for s in scenario.snapshot.storage}

    adapter = AzureAdapter(
        identities=specs,
        storage_resource_groups=dict.fromkeys(scenario.storage_targets, "rg-state"),
        runner=_recorded_runner({}),
    )
    adapter.discover_ci_identities = lambda repo: tuple(  # type: ignore[method-assign]
        CiIdentity(
            provider="azure", id=s.identity.id, display_name=s.identity.display_name, scope=s.identity.scope
        )
        for s in identities_raw
    )
    adapter.get_trust = lambda identity: by_id[str(identity.id)].trust  # type: ignore[method-assign]
    adapter.get_static_credentials = lambda identity: by_id[str(identity.id)].static_credentials  # type: ignore[method-assign]
    adapter.get_permissions = lambda identity: by_id[str(identity.id)].permissions  # type: ignore[method-assign]
    adapter.get_session_limit = lambda identity: by_id[str(identity.id)].session_limit  # type: ignore[method-assign]
    adapter.get_storage_protection = lambda target: storage_by_target[target]  # type: ignore[method-assign]
    adapter.last_used = lambda identity: by_id[str(identity.id)].last_used  # type: ignore[method-assign]

    mins = dict(scenario.parameters.provider_minimum_session_seconds)
    if "aws" in mins and "azure" not in mins:
        mins["azure"] = mins["aws"]
    params = replace(scenario.parameters, provider_minimum_session_seconds=mins)

    snapshot = collect_snapshot(adapter, scenario.repo, scenario.storage_targets)
    results = evaluate_cloud(snapshot, params)
    assert {result["id"]: result["status"] for result in results} == scenario.expected_results
