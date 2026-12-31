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

import copy
import json
import os
import re
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from repo_hardening.cloud.azure import (
    CATALOGUE_OPERATIONS,
    AzureAdapter,
    AzureCommandError,
    AzureIdentitySpec,
    default_azure_runner,
)
from repo_hardening.cloud.contract import (
    GITHUB_ACTIONS_ISSUER,
    NOT_CONFIGURED,
    AuditLogging,
    CiIdentity,
    Permissions,
    Unknown,
    collect_snapshot,
    evaluate_cloud,
    evaluate_measure,
)

from .conformance.harness import assert_adapter_conforms
from .conformance.scenario import load_scenario, scenario_names

FIXTURES = Path(__file__).with_name("fixtures") / "azure"
CATALOGUE = Path(__file__).parents[3] / "vetted-ops" / "src" / "vetted_ops" / "cloud.py"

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


def _key(operation: str, params: Mapping[str, str]) -> tuple[str, tuple[tuple[str, str], ...]]:
    return operation, tuple(sorted(params.items()))


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class RecordedRunner:
    """Answers each catalogue read from the baseline fixture with the scenario's responses on top."""

    def __init__(self, scenario_name: str = "pinned_trust") -> None:
        self.baseline = _fixture("_baseline")
        self.scenario = _fixture(scenario_name)
        self.responses: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, Any]] = {}
        for document in (self.baseline, self.scenario):
            for response in document["responses"]:
                self.responses[_key(response["operation"], response["params"])] = response
        self.inputs = {**self.baseline["inputs"], **self.scenario.get("inputs", {})}
        self.calls: list[tuple[str, dict[str, str], str | None]] = []

    def __call__(self, op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        self.calls.append((op, dict(params), scope))
        response = self.responses[_key(op, params)]
        if error := response.get("error"):
            raise AzureCommandError(
                error["message"],
                permission_denied=error.get("kind") == "permission",
                kind=error.get("kind", "failed"),
            )
        return copy.deepcopy(response["result"])

    def set(self, operation: str, result: object, **params: str) -> None:
        self.responses[_key(operation, params)] = {"result": result}

    def fail(self, operation: str, kind: str, **params: str) -> None:
        self.responses[_key(operation, params)] = {"error": {"kind": kind, "message": f"recorded {kind}"}}

    def result(self, operation: str, **params: str) -> Any:
        return self.responses[_key(operation, params)]["result"]


def _adapter(runner: RecordedRunner, **overrides: Any) -> AzureAdapter:
    inputs = {**copy.deepcopy(runner.inputs), **overrides}
    # An entry with an `id` is a spec as passed; one naming a `client_id` or `name` is read by the adapter.
    specs = [AzureIdentitySpec(**item) if "id" in item else item for item in inputs.pop("identities")]
    return AzureAdapter(identities=specs, runner=runner, **inputs)


def _scenario(name: str) -> Any:
    return load_scenario(name, _fixture("_baseline")["records"], _fixture(name)["records"])


def _recorded_runner(responses: Mapping[str, Any]) -> Any:
    def run(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        key = f"{op}:{params.get('app_id') or params.get('identity') or params.get('assignee') or params.get('storage_account') or ''}"
        value = responses.get(key, responses.get(op))
        if isinstance(value, Exception):
            raise value
        return value

    return run


# ---- conformance -----------------------------------------------------------


def test_every_shared_scenario_has_an_azure_fixture() -> None:
    names = set(scenario_names())
    assert names
    # ``audit_*`` fixtures are Azure-only audit-logging scenarios and ``read_*`` fixtures are shared
    # scenarios whose adapter inputs the adapter reads itself; the tests below use both.
    shared = {
        path.stem for path in FIXTURES.glob("*.json") if not path.name.startswith(("_", "audit_", "read_"))
    }
    assert shared == names


def test_azure_adapter_passes_every_shared_scenario() -> None:
    for name in scenario_names():
        runner = RecordedRunner(name)
        assert_adapter_conforms(lambda _, runner=runner: _adapter(runner), _scenario(name))
        assert runner.calls


def _read_fixtures() -> list[str]:
    return sorted(path.stem for path in FIXTURES.glob("read_*.json"))


@pytest.mark.parametrize("name", _read_fixtures())
def test_azure_adapter_conforms_when_it_reads_its_own_inputs(name: str) -> None:
    fixture = _fixture(name)
    runner = RecordedRunner(name)
    scenario = load_scenario(fixture["scenario"], _fixture("_baseline")["records"], fixture["records"])
    assert_adapter_conforms(lambda _: _adapter(runner), scenario)
    reads = {"identities": "az-ad-app-show", "storage_resource_groups": "az-storage-account-show"}
    (read_input,) = (key for key in fixture["inputs"] if key in reads)
    assert any(call[0] == reads[read_input] for call in runner.calls)


def test_read_fixtures_cover_a_gap_and_a_pass_for_each_input() -> None:
    found = {name.removeprefix("read_") for name in _read_fixtures()}
    # An unreadable read leaves no identity or protection record to compare: tested below.
    assert found == {"identity_app_ok", "identity_app_gap", "storage_rg_ok", "storage_rg_gap"}


def test_unreadable_identity_read_leaves_every_identity_measure_unknown() -> None:
    runner = RecordedRunner()
    runner.fail("az-ad-app-show", "permission", client_id=APP_ID)
    adapter = _adapter(runner, identities=[{"client_id": APP_ID, "kind": "app"}])
    snapshot = collect_snapshot(adapter, "acme/widget", ("acmewidgetlive",))
    assert isinstance(snapshot.identities, Unknown)
    statuses = {
        result["id"]: result["status"]
        for result in evaluate_cloud(snapshot, _scenario("pinned_trust").parameters)
    }
    assert {statuses[measure] for measure in ("H-CL-01", "H-CL-03", "H-CL-05", "H-CL-06")} == {"UNKNOWN"}


def test_unreadable_storage_account_leaves_the_storage_measures_unknown() -> None:
    runner = RecordedRunner()
    runner.fail("az-storage-account-show", "permission", storage_account="acmewidgetlive")
    adapter = _adapter(runner, storage_resource_groups=None)
    snapshot = collect_snapshot(adapter, "acme/widget", ("acmewidgetlive",))
    assert isinstance(snapshot.storage[0].protection, Unknown)
    assert "az-storage-account-show" in snapshot.storage[0].protection.reason


def test_runner_uses_only_azure_operations_of_the_vetted_catalogue() -> None:
    catalogue = set(re.findall(r'"(az-[a-z-]+)"', CATALOGUE.read_text(encoding="utf-8")))
    assert catalogue
    used: set[str] = set()
    for name in scenario_names():
        runner = RecordedRunner(name)
        collect_snapshot(_adapter(runner), "acme/widget", ("acmewidgetlive",))
        used |= {operation for operation, _, _ in runner.calls}
    assert used <= catalogue
    assert used <= CATALOGUE_OPERATIONS


# ---- discovery & trust -----------------------------------------------------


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
    assert trust.repository_id_pinned is False
    assert trust.owner_id_pinned is False


def test_customized_subject_claims_for_discovery_and_pins() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        repository_id="123",
        repository_owner_id="456",
        runner=_recorded_runner(
            {
                f"az-ad-app-federated-credential-list:{APP_SPEC.id}": [
                    {
                        "name": "reordered-claims",
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "environment:prod:repo:acme/widget:repository_id:123:repository_owner_id:456",
                        "audiences": ["api://AzureADTokenExchange"],
                    }
                ]
            }
        ),
    )

    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert len(identities) == 1
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.environment_pinned is True
    assert trust.repository_id_pinned is True
    assert trust.owner_id_pinned is True


def test_empty_or_wildcard_environment_and_mismatched_numeric_pin_are_false() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        repository_id="999",
        runner=_recorded_runner(
            {
                f"az-ad-app-federated-credential-list:{APP_SPEC.id}": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod*:repository_id:123",
                        "audiences": ["api://AzureADTokenExchange"],
                    }
                ]
            }
        ),
    )
    ident = CiIdentity(
        provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
    )
    trust = adapter.get_trust(ident)
    assert not isinstance(trust, Unknown)
    assert trust.environment_pinned is False
    assert trust.repository_id_pinned is False


def test_missing_issuer_or_subject_and_non_list_federated_creds_fail_closed() -> None:
    no_issuer = AzureIdentitySpec(
        id="app-no-issuer",
        display_name="no-issuer",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="sp-1",
    )
    bad_shape = AzureIdentitySpec(
        id="app-bad-shape",
        display_name="bad-shape",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="sp-2",
    )
    mi_missing_rg = AzureIdentitySpec(
        id="mi-no-rg",
        display_name="mi-no-rg",
        scope="/subscriptions/sub-1",
        kind="managed-identity",
        resource_group="",
        assignee="sp-3",
    )
    adapter = AzureAdapter(
        identities=[no_issuer, bad_shape, mi_missing_rg],
        runner=_recorded_runner(
            {
                "az-ad-app-federated-credential-list:app-no-issuer": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod",
                        "audiences": ["api://AzureADTokenExchange"],
                    },
                    {
                        "subject": "repo:acme/widget:environment:stage",
                        "audiences": ["api://AzureADTokenExchange"],
                    },
                ],
                "az-ad-app-federated-credential-list:app-bad-shape": {"unexpected": "dict"},
            }
        ),
    )

    assert isinstance(
        adapter.get_trust(
            CiIdentity(
                provider="azure",
                id="app-no-issuer",
                display_name="no-issuer",
                scope="/subscriptions/sub-1",
            )
        ),
        Unknown,
    )
    assert isinstance(
        adapter.get_trust(
            CiIdentity(
                provider="azure",
                id="app-bad-shape",
                display_name="bad-shape",
                scope="/subscriptions/sub-1",
            )
        ),
        Unknown,
    )
    assert isinstance(adapter.discover_ci_identities("acme/widget"), Unknown)


@pytest.mark.parametrize("audiences", ["api://AzureADTokenExchange", 5, {"aud": "x"}])
def test_malformed_audiences_fail_closed(audiences: object) -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        runner=_recorded_runner(
            {
                f"az-ad-app-federated-credential-list:{APP_SPEC.id}": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod",
                        "audiences": audiences,
                    }
                ]
            }
        ),
    )
    trust = adapter.get_trust(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert isinstance(trust, Unknown)
    assert "audiences" in trust.reason


# ---- static credentials ----------------------------------------------------


def test_static_credentials_for_app_and_managed_identity_and_fail_closed() -> None:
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

    unknown_identity = CiIdentity(
        provider="azure", id="missing", display_name="missing", scope="/subscriptions/sub-1"
    )
    assert adapter.get_static_credentials(unknown_identity) == NOT_CONFIGURED

    bad_adapter = AzureAdapter(
        identities=[APP_SPEC],
        runner=_recorded_runner(
            {
                f"az-ad-app-credential-list:{APP_SPEC.id}": {},
                f"az-ad-app-certificate-list:{APP_SPEC.id}": [],
            }
        ),
    )
    assert isinstance(bad_adapter.get_static_credentials(app_identity), Unknown)


def test_expired_static_credentials_are_skipped() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        runner=_recorded_runner(
            {
                f"az-ad-app-credential-list:{APP_SPEC.id}": [
                    {"keyId": "pw-expired", "endDateTime": "2020-01-01T00:00:00Z"},
                    {"keyId": "pw-live", "endDateTime": "2999-01-01T00:00:00Z"},
                    {"keyId": "pw-no-end"},
                    {"keyId": "pw-bad-end", "endDateTime": "not-a-date"},
                ],
                f"az-ad-app-certificate-list:{APP_SPEC.id}": [
                    {"keyId": "cert-expired", "endDateTime": "2021-06-01T00:00:00Z"},
                ],
            }
        ),
    )
    creds = adapter.get_static_credentials(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert not isinstance(creds, Unknown)
    assert [cred.id for cred in creds] == ["pw-live", "pw-no-end", "pw-bad-end"]


# ---- permissions -----------------------------------------------------------


def test_permissions_wildcard_write_scoped_write_and_fail_closed() -> None:
    reader_spec = AzureIdentitySpec(
        id="app-reader",
        display_name="reader-app",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="sp-reader",
    )
    custom_spec = AzureIdentitySpec(
        id="app-custom",
        display_name="custom-app",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="sp-custom",
    )
    bad_spec = AzureIdentitySpec(
        id="app-bad",
        display_name="bad-app",
        scope="/subscriptions/sub-1",
        kind="app",
        assignee="sp-bad",
    )
    adapter = AzureAdapter(
        identities=[APP_SPEC, MI_SPEC, reader_spec, custom_spec, bad_spec],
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
                "az-role-assignment-list:sp-reader": [
                    {
                        "roleDefinitionName": "Reader",
                        "scope": "/subscriptions/sub-1",
                    }
                ],
                "az-role-assignment-list:sp-custom": [
                    {
                        "roleDefinitionName": "CustomDeployRole",
                        "scope": "/subscriptions/sub-1",
                    }
                ],
                "az-role-assignment-list:sp-bad": {},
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

    reader_perms = adapter.get_permissions(
        CiIdentity(provider="azure", id="app-reader", display_name="reader-app", scope="/subscriptions/sub-1")
    )
    assert not isinstance(reader_perms, Unknown)
    assert reader_perms.wildcard_write is False

    custom_perms = adapter.get_permissions(
        CiIdentity(provider="azure", id="app-custom", display_name="custom-app", scope="/subscriptions/sub-1")
    )
    assert not isinstance(custom_perms, Unknown)
    assert isinstance(custom_perms.wildcard_write, Unknown)

    assert isinstance(
        adapter.get_permissions(
            CiIdentity(provider="azure", id="app-bad", display_name="bad-app", scope="/subscriptions/sub-1")
        ),
        Unknown,
    )


@pytest.mark.parametrize(
    "assignment",
    [
        {"scope": "/subscriptions/sub-1"},
        {"roleDefinitionName": "", "scope": "/subscriptions/sub-1"},
        {"roleDefinitionName": "Owner"},
        {"roleDefinitionName": "Owner", "scope": ""},
    ],
)
def test_role_assignment_missing_role_or_scope_fails_closed(assignment: dict[str, str]) -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        runner=_recorded_runner(
            {
                f"az-role-assignment-list:{APP_SPEC.assignee}": [
                    {"roleDefinitionName": "Reader", "scope": "/subscriptions/sub-1"},
                    assignment,
                ]
            }
        ),
    )
    perms = adapter.get_permissions(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert isinstance(perms, Unknown)


# ---- inputs the adapter reads itself ---------------------------------------

APP_ID = "11111111-1111-1111-1111-111111111111"


def _calls_runner(responses: Mapping[str, Any], calls: list[tuple[str, dict[str, str]]]) -> Any:
    inner = _recorded_runner(responses)

    def run(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
        calls.append((op, dict(params)))
        return inner(op, params, scope=scope)

    return run


def test_identity_spec_from_app_show() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    adapter = AzureAdapter(
        identities=[{"client_id": APP_ID, "kind": "app"}],
        scope="sub-1",
        runner=_calls_runner(
            {
                "az-ad-app-show": {"id": "obj-1", "appId": APP_ID, "displayName": "Widget publisher"},
                f"az-ad-app-federated-credential-list:{APP_ID}": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:environment:prod",
                        "audiences": [],
                    }
                ],
                "az-role-assignment-list": [
                    {"roleDefinitionName": "Reader", "scope": "/subscriptions/sub-1"}
                ],
            },
            calls,
        ),
    )
    found = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(found, Unknown)
    assert found == (
        CiIdentity(
            provider="azure", id=APP_ID, display_name="Widget publisher", scope="/subscriptions/sub-1"
        ),
    )
    assert ("az-ad-app-show", {"client_id": APP_ID}) in calls
    # The application ID is what `az role assignment list --assignee` accepts; the app object ID is not a principal.
    assert adapter.get_permissions(found[0]) is not None
    assert ("az-role-assignment-list", {"assignee": APP_ID}) in calls


def test_identity_spec_from_identity_show() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    resource_id = "/subscriptions/sub-1/resourceGroups/rg-ci/providers/Microsoft.ManagedIdentity/userAssignedIdentities/ci-mi"
    adapter = AzureAdapter(
        identities=[{"name": "ci-mi", "kind": "managed-identity", "resource_group": "rg-ci"}],
        scope="sub-1",
        runner=_calls_runner(
            {
                "az-identity-show": {
                    "id": resource_id,
                    "name": "ci-mi",
                    "resourceGroup": "rg-ci",
                    "clientId": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                    "principalId": "pppppppp-pppp-pppp-pppp-pppppppppppp",
                },
                "az-identity-federated-credential-list": [
                    {
                        "issuer": GITHUB_ACTIONS_ISSUER,
                        "subject": "repo:acme/widget:ref:refs/heads/main",
                        "audiences": [],
                    }
                ],
                "az-role-assignment-list": [],
            },
            calls,
        ),
    )
    found = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(found, Unknown)
    assert found == (
        CiIdentity(
            provider="azure",
            id=resource_id,
            display_name="ci-mi",
            scope="/subscriptions/sub-1/resourceGroups/rg-ci",
        ),
    )
    assert ("az-identity-show", {"identity": "ci-mi", "resource_group": "rg-ci"}) in calls
    adapter.get_permissions(found[0])
    # A managed identity's role assignments are keyed by its principal ID.
    assert ("az-role-assignment-list", {"assignee": "pppppppp-pppp-pppp-pppp-pppppppppppp"}) in calls


def test_unreadable_or_unparsable_identity_reads_are_unknown_never_dropped() -> None:
    entry = {"client_id": APP_ID, "kind": "app"}
    for response in (
        AzureCommandError("denied", permission_denied=True, kind="permission"),
        ["not", "a", "mapping"],
        {"id": "obj-1", "displayName": "no app id"},
        {"id": "obj-1", "appId": "22222222-2222-2222-2222-222222222222", "displayName": "other app"},
    ):
        adapter = AzureAdapter(
            identities=[entry], scope="sub-1", runner=_recorded_runner({"az-ad-app-show": response})
        )
        found = adapter.discover_ci_identities("acme/widget")
        assert isinstance(found, Unknown), response
    adapter = AzureAdapter(
        identities=[{"name": "ci-mi", "kind": "managed-identity", "resource_group": "rg-ci"}],
        scope="sub-1",
        runner=_recorded_runner({"az-identity-show": {"id": "x", "name": "ci-mi"}}),
    )
    assert isinstance(adapter.discover_ci_identities("acme/widget"), Unknown)
    adapter = AzureAdapter(identities=[{"kind": "app"}], scope="sub-1", runner=_recorded_runner({}))
    assert isinstance(adapter.discover_ci_identities("acme/widget"), Unknown)


def test_passed_specs_suppress_the_identity_reads() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        runner=_calls_runner({f"az-ad-app-federated-credential-list:{APP_SPEC.id}": []}, calls),
    )
    adapter.discover_ci_identities("acme/widget")
    assert {op for op, _ in calls} == {"az-ad-app-federated-credential-list"}


def test_storage_resource_group_is_read() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        scope="sub-1",
        storage_resource_groups=None,
        runner=_calls_runner(
            {
                "az-storage-account-show": {"name": "versionedacct", "resourceGroup": "rg-state"},
                "az-storage-blob-service-properties-show": {
                    "isVersioningEnabled": True,
                    "deleteRetentionPolicy": {"enabled": True, "days": 30},
                },
            },
            calls,
        ),
    )
    protection = adapter.get_storage_protection("versionedacct")
    assert not isinstance(protection, Unknown) and protection.versioning is True
    assert ("az-storage-account-show", {"storage_account": "versionedacct"}) in calls
    assert (
        "az-storage-blob-service-properties-show",
        {"storage_account": "versionedacct", "resource_group": "rg-state"},
    ) in calls


def test_unreadable_storage_resource_group_is_unknown_and_passed_groups_win() -> None:
    adapter = AzureAdapter(
        scope="sub-1",
        storage_resource_groups=None,
        runner=_recorded_runner(
            {
                "az-storage-account-show": AzureCommandError(
                    "denied", permission_denied=True, kind="permission"
                )
            }
        ),
    )
    assert isinstance(adapter.get_storage_protection("acct"), Unknown)
    adapter = AzureAdapter(
        scope="sub-1",
        storage_resource_groups=None,
        runner=_recorded_runner({"az-storage-account-show": {"name": "acct"}}),
    )
    assert isinstance(adapter.get_storage_protection("acct"), Unknown)
    calls: list[tuple[str, dict[str, str]]] = []
    passed = AzureAdapter(
        scope="sub-1",
        storage_resource_groups={"acct": "rg-state"},
        runner=_calls_runner(
            {"az-storage-blob-service-properties-show": {"isVersioningEnabled": False}}, calls
        ),
    )
    passed.get_storage_protection("acct")
    assert "az-storage-account-show" not in {op for op, _ in calls}


def test_every_unresolvable_mapping_identity_is_named_in_the_unknown() -> None:
    adapter = AzureAdapter(
        identities=[{"client_id": APP_ID, "kind": "app"}, {"kind": "managed-identity", "name": "x"}],
        scope="sub-1",
        runner=_recorded_runner({"az-ad-app-show": {"id": "o", "displayName": "no app id"}}),
    )
    found = adapter.discover_ci_identities("acme/widget")
    assert isinstance(found, Unknown)
    assert APP_ID in found.reason and "managed identity" in found.reason


def test_storage_target_must_be_an_account_name_or_blob_url() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    adapter = AzureAdapter(
        scope="sub-1",
        runner=_calls_runner(
            {
                "az-storage-account-show": {"resourceGroup": "rg-state"},
                "az-storage-blob-service-properties-show": {"isVersioningEnabled": True},
            },
            calls,
        ),
    )
    bad = adapter.get_storage_protection("https://evil.example/x")
    assert bad == Unknown("https://evil.example/x is not a <account>.blob.core.windows.net URL")
    assert not calls
    ok = adapter.get_storage_protection("https://AcmeLive.blob.core.windows.net/c")
    assert not isinstance(ok, Unknown)
    assert ("az-storage-account-show", {"storage_account": "acmelive"}) in calls


def test_new_reads_are_in_the_catalogue_operations() -> None:
    assert {"az-ad-app-show", "az-identity-show"} <= CATALOGUE_OPERATIONS


# ---- storage protection & session limit ------------------------------------


def test_storage_protection_versioned_unversioned_and_edge_cases() -> None:
    adapter = AzureAdapter(
        identities=[APP_SPEC],
        storage_resource_groups={
            "versionedacct": "rg-state",
            "softdeleteon": "rg-state",
            "softdeleteoff": "rg-state",
            "missingenabled": "rg-state",
            "noversioningacct": "rg-state",
            "booldays": "rg-state",
        },
        runner=_recorded_runner(
            {
                "az-storage-blob-service-properties-show:versionedacct": {
                    "isVersioningEnabled": True,
                    "deleteRetentionPolicy": {"enabled": True, "days": 30},
                },
                "az-storage-blob-service-properties-show:softdeleteon": {
                    "isVersioningEnabled": False,
                    "deleteRetentionPolicy": {"enabled": True, "days": 14},
                },
                "az-storage-blob-service-properties-show:softdeleteoff": {
                    "isVersioningEnabled": False,
                    "deleteRetentionPolicy": {"enabled": False},
                },
                "az-storage-blob-service-properties-show:missingenabled": {
                    "isVersioningEnabled": False,
                    "deleteRetentionPolicy": {},
                },
                "az-storage-blob-service-properties-show:noversioningacct": {
                    "deleteRetentionPolicy": {"enabled": True, "days": 9},
                },
                "az-storage-blob-service-properties-show:booldays": {
                    "isVersioningEnabled": False,
                    "deleteRetentionPolicy": {"enabled": True, "days": True},
                },
            }
        ),
    )

    versioned = adapter.get_storage_protection("versionedacct")
    assert not isinstance(versioned, Unknown)
    assert versioned.versioning is True
    assert versioned.delete_protection is True
    assert isinstance(versioned.retention_days, Unknown)
    assert versioned.retention_days.reason == "lifecycle management and immutability rules are not read"

    unversioned_on = adapter.get_storage_protection("softdeleteon")
    assert not isinstance(unversioned_on, Unknown)
    assert unversioned_on.versioning is False
    assert unversioned_on.delete_protection is True
    assert unversioned_on.retention_days == 14

    unversioned_off = adapter.get_storage_protection("softdeleteoff")
    assert not isinstance(unversioned_off, Unknown)
    assert unversioned_off.versioning is False
    assert unversioned_off.delete_protection is False
    assert unversioned_off.retention_days == 0

    missing_enabled = adapter.get_storage_protection("missingenabled")
    assert not isinstance(missing_enabled, Unknown)
    assert missing_enabled.delete_protection is None
    assert missing_enabled.retention_days is None

    missing_versioning = adapter.get_storage_protection("noversioningacct")
    assert not isinstance(missing_versioning, Unknown)
    assert missing_versioning.versioning is None
    assert missing_versioning.delete_protection is True
    assert missing_versioning.retention_days == Unknown("storage versioning is not reported")

    bool_days = adapter.get_storage_protection("booldays")
    assert not isinstance(bool_days, Unknown)
    assert bool_days.retention_days is None

    assert adapter.get_storage_protection("unknownacct") == NOT_CONFIGURED
    session = adapter.get_session_limit(
        CiIdentity(
            provider="azure", id=APP_SPEC.id, display_name="magpie-ci-app", scope="/subscriptions/sub-1"
        )
    )
    assert not isinstance(session, Unknown)
    assert isinstance(session.max_seconds, Unknown)


# ---- default runner & error handling ---------------------------------------


def test_default_azure_runner_builds_vetted_op_cloud_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[list[str], dict[str, Any]]] = []

    class FakeProc:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(cmd: list[str], **kwargs: Any) -> FakeProc:
        captured.append((cmd, kwargs))
        return FakeProc()

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    result = default_azure_runner(
        "az-ad-app-federated-credential-list",
        {"app_id": "1111"},
        scope="sub-1",
    )
    assert result == []
    assert len(captured) == 1
    cmd, kwargs = captured[0]
    assert cmd == [
        os.path.expanduser("~/.claude/magpie/vetted-ops/launcher/vetted-op"),
        "vetted-op-cloud",
        "--caller",
        "repo-hardening-audit",
        "--scope",
        "sub-1",
        "az-ad-app-federated-credential-list",
        "app_id=1111",
    ]
    assert kwargs["shell"] is False
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["check"] is False


def test_default_azure_runner_without_scope_uses_protected_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "{}", "")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    result = default_azure_runner("az-storage-account-show", {"name": "acct"})
    assert result == {}
    expected_launcher = os.path.expanduser("~/.claude/magpie/vetted-ops/launcher/vetted-op")
    assert expected_launcher.startswith(str(tmp_path))
    assert captured == [
        [
            expected_launcher,
            "vetted-op-cloud",
            "--caller",
            "repo-hardening-audit",
            "az-storage-account-show",
            "name=acct",
        ]
    ]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected_fragment"),
    [
        (3, "", "vetted-op-cloud: refused: pick one with --scope", "pick one with --scope"),
        (2, "", "usage error", "usage error"),
        (4, "", "ERROR: Authorization_RequestDenied", "Authorization_RequestDenied"),
        (4, "", "ERROR: network unreachable", "network unreachable"),
        (0, "", "", "output could not be parsed"),
        (0, "not-json", "", "output could not be parsed"),
    ],
)
def test_default_azure_runner_failures_become_unknown(
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    stderr: str,
    expected_fragment: str,
) -> None:
    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    adapter = AzureAdapter(identities=[APP_SPEC])
    result = adapter.discover_ci_identities("acme/widget")
    assert isinstance(result, Unknown)
    assert expected_fragment in result.reason


def test_default_azure_runner_missing_launcher_becomes_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(_cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(
            2,
            "No such file or directory",
            os.path.expanduser("~/.claude/magpie/vetted-ops/launcher/vetted-op"),
        )

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    adapter = AzureAdapter(identities=[APP_SPEC])
    result = adapter.discover_ci_identities("acme/widget")
    assert isinstance(result, Unknown)
    assert "could not start vetted-op-cloud" in result.reason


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
                f"az-ad-app-credential-list:{APP_SPEC.id}": AzureCommandError(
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
    assert isinstance(adapter.get_static_credentials(identity), Unknown)
    assert isinstance(adapter.get_permissions(identity), Unknown)
    assert isinstance(adapter.get_storage_protection("tfstateacct"), Unknown)


# ---- audit logging -----------------------------------------------------------

REPO = "acme/widget"
SUBSCRIPTION_SETTINGS = "az-monitor-diagnostic-settings-subscription-list"
RESOURCE_SETTINGS = "az-monitor-diagnostic-settings-list"
ACCOUNT_SHOW = "az-storage-account-show"
CONTAINER_POLICY = "az-storage-container-immutability-policy-show"
ROLE_ASSIGNMENTS = "az-role-assignment-list"
ASSIGNEE = "22222222-2222-2222-2222-222222222222"
SUB = "/subscriptions/00000000-0000-0000-0000-000000000001"
VAULT = f"{SUB}/resourceGroups/rg-security/providers/Microsoft.KeyVault/vaults/acme-widget-kv"
BLOB_SERVICE = f"{SUB}/resourceGroups/rg-state/providers/Microsoft.Storage/storageAccounts/acmewidgetlive/blobServices/default"
AUDIT_ACCOUNT = f"{SUB}/resourceGroups/rg-audit/providers/Microsoft.Storage/storageAccounts/acmewidgetaudit"
AUDIT_MEASURES = ("H-CL-13", "H-CL-14", "H-CL-15")
PUBLISHING = ("acmewidgetlive",)
DIAGNOSTIC_ACTIONS = (
    "Microsoft.Insights/diagnosticSettings/write",
    "Microsoft.Insights/diagnosticSettings/delete",
)
IMMUTABILITY = "Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies"
DESTINATION_ACTIONS = (
    f"{IMMUTABILITY}/write",
    f"{IMMUTABILITY}/delete",
    f"{IMMUTABILITY}/extend/action",
    f"{IMMUTABILITY}/lock/action",
    "Microsoft.Storage/storageAccounts/write",
)
ROLE_ASSIGNMENT_WRITE = "Microsoft.Authorization/roleAssignments/write"


def _audit(runner: RecordedRunner, targets: tuple[str, ...] = PUBLISHING, **overrides: Any) -> AuditLogging:
    adapter = _adapter(runner, **overrides)
    adapter.discover_ci_identities(REPO)
    logging = adapter.get_audit_logging(targets)
    assert isinstance(logging, AuditLogging), logging
    return logging


def _audit_results(runner: RecordedRunner, **overrides: Any) -> dict[str, dict[str, str]]:
    snapshot = collect_snapshot(_adapter(runner, **overrides), REPO, PUBLISHING)
    return {measure: evaluate_measure(measure, snapshot) for measure in AUDIT_MEASURES}


def _audit_statuses(runner: RecordedRunner, **overrides: Any) -> dict[str, str]:
    return {measure: result["status"] for measure, result in _audit_results(runner, **overrides).items()}


def _grant(*assignments: tuple[str, str]) -> list[dict[str, str]]:
    return [{"roleDefinitionName": role, "scope": scope} for role, scope in assignments]


def _activity_logs(runner: RecordedRunner) -> list[dict[str, Any]]:
    return runner.result(SUBSCRIPTION_SETTINGS)["value"][0]["logs"]


def test_azure_account_level_immutability_passes() -> None:
    runner = RecordedRunner()
    logging = _audit(runner)
    assert logging == _scenario("pinned_trust").snapshot.audit_logging
    assert logging.log_validation is None
    assert logging.retention_days == 365
    assert logging.owner_outside_scope is None
    assert _audit_statuses(RecordedRunner()) == dict.fromkeys(AUDIT_MEASURES, "PASS")
    operations = {operation for operation, _, _ in runner.calls}
    assert {SUBSCRIPTION_SETTINGS, RESOURCE_SETTINGS, ACCOUNT_SHOW} <= operations
    # Locked account-level immutability covers every container: none is read.
    assert CONTAINER_POLICY not in operations

    # An Unlocked account policy is immutable but not locked, and its containers are read.
    runner = RecordedRunner("audit_container_absent")
    runner.result(ACCOUNT_SHOW, storage_account="acmewidgetaudit")["immutableStorageWithVersioning"][
        "immutabilityPolicy"
    ]["state"] = "Unlocked"
    logging = _audit(runner)
    assert logging.destination_immutable is not False
    assert logging.retention_locked is False
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


def test_azure_locked_policy_without_append_writes_gaps() -> None:
    runner = RecordedRunner("audit_locked_without_append_writes")
    logging = _audit(runner)
    assert logging.destination_immutable is False
    assert logging.retention_locked is True
    assert logging.retention_days == 365
    results = _audit_results(runner)
    assert results["H-CL-13"]["status"] == "PASS"
    assert results["H-CL-14"]["status"] == "PASS"
    assert results["H-CL-15"]["status"] == "GAP"
    assert "not immutable" in results["H-CL-15"]["evidence"]

    # Protected append writes on the activity container make the locked policy qualify.
    runner = RecordedRunner("audit_locked_without_append_writes")
    runner.result(CONTAINER_POLICY, storage_account="acmewidgetaudit", container="insights-activity-logs")[
        "allowProtectedAppendWrites"
    ] = True
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "PASS")

    # An Unlocked policy with append writes is immutable but not locked.
    runner = RecordedRunner("audit_locked_without_append_writes")
    policy = runner.result(
        CONTAINER_POLICY, storage_account="acmewidgetaudit", container="insights-activity-logs"
    )
    policy["allowProtectedAppendWrites"] = True
    policy["state"] = "Unlocked"
    logging = _audit(runner)
    assert logging.retention_locked is False
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


def test_azure_container_absent_with_account_immutability_ok() -> None:
    runner = RecordedRunner("audit_container_absent")
    logging = _audit(runner)
    assert logging.destination_immutable is True
    assert logging.retention_locked is True
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "PASS")

    # Without account-level immutability, an absent container has no policy: a GAP.
    runner = RecordedRunner("audit_container_absent")
    runner.result(ACCOUNT_SHOW, storage_account="acmewidgetaudit")["immutableStorageWithVersioning"] = {
        "enabled": False,
        "immutabilityPolicy": None,
    }
    logging = _audit(runner)
    assert logging.destination_immutable is False
    assert isinstance(logging.retention_days, Unknown)
    assert "has no immutability policy" in logging.retention_days.reason
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


def test_azure_account_level_lock_without_append_writes_gaps() -> None:
    # Azure Monitor writes append blobs: a Locked account policy without append writes
    # is locked but stops the logs from landing, even when the container does not exist yet.
    runner = RecordedRunner("audit_container_absent")
    policy = runner.result(ACCOUNT_SHOW, storage_account="acmewidgetaudit")["immutableStorageWithVersioning"][
        "immutabilityPolicy"
    ]
    policy["allowProtectedAppendWrites"] = False
    logging = _audit(runner)
    assert logging.destination_immutable is False
    assert logging.retention_locked is True
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"

    policy["allowProtectedAppendWritesAll"] = True
    runner.set(
        ACCOUNT_SHOW,
        runner.result(ACCOUNT_SHOW, storage_account="acmewidgetaudit"),
        storage_account="acmewidgetaudit",
    )
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"


def test_azure_activity_category_groups() -> None:
    # allLogs at subscription scope covers every activity-log category.
    runner = RecordedRunner()
    runner.result(SUBSCRIPTION_SETTINGS)["value"][0]["logs"] = [
        {"category": None, "categoryGroup": "allLogs", "enabled": True}
    ]
    logging = _audit(runner)
    assert logging.management_all_regions is True
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "PASS")

    # A group the adapter does not know may cover the missing categories: UNKNOWN, never GAP.
    runner = RecordedRunner()
    logs = _activity_logs(runner)
    del logs[1:]
    logs.append({"category": None, "categoryGroup": "someFutureGroup", "enabled": True})
    logging = _audit(runner)
    assert isinstance(logging.management_all_regions, Unknown)
    assert "someFutureGroup" in logging.management_all_regions.reason
    assert _audit_statuses(runner)["H-CL-13"] == "UNKNOWN"

    # Disabled, the unknown group cannot carry anything: the missing categories are a GAP.
    logs[-1]["enabled"] = False
    assert _audit_statuses(runner)["H-CL-13"] == "GAP"


def test_azure_contributor_at_subscription_is_wildcard_write_and_disables_logging() -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant(("Contributor", SUB)), assignee=ASSIGNEE)
    snapshot = collect_snapshot(_adapter(runner), REPO, PUBLISHING)
    assert not isinstance(snapshot.identities, Unknown)
    permissions = snapshot.identities[0].permissions
    assert not isinstance(permissions, Unknown)
    assert permissions.wildcard_write is True
    assert evaluate_measure("H-CL-03", snapshot)["status"] == "GAP"
    assert evaluate_measure("H-CL-15", snapshot)["status"] == "GAP"


def test_azure_destination_other_subscription_is_unknown_naming_owner() -> None:
    # Only the log store is elsewhere: the subscription's own facts stay decidable here,
    # so owner_outside_scope stays None and only the destination facts name the owner.
    runner = RecordedRunner("audit_destination_other_subscription")
    logging = _audit(runner)
    assert logging.owner_outside_scope is None
    assert logging.management_all_regions is True
    for fact in (logging.destination_immutable, logging.retention_locked, logging.retention_days):
        assert isinstance(fact, Unknown)
        assert "subscriptions/00000000-0000-0000-0000-000000000099" in fact.reason
    results = _audit_results(runner)
    assert results["H-CL-13"]["status"] == "PASS"
    assert results["H-CL-14"]["status"] == "PASS"
    assert results["H-CL-15"]["status"] == "UNKNOWN"
    assert "subscriptions/00000000-0000-0000-0000-000000000099" in results["H-CL-15"]["evidence"]
    # No read is made of the other subscription's account.
    assert all(params.get("storage_account") != "acmecentralaudit" for _, params, _ in runner.calls)

    # A readable in-scope gap stays a GAP: a missing category fails H-CL-13.
    runner = RecordedRunner("audit_destination_other_subscription")
    _activity_logs(runner).pop()
    assert _audit_statuses(runner)["H-CL-13"] == "GAP"

    # In-scope CI permissions still fail H-CL-15.
    runner = RecordedRunner("audit_destination_other_subscription")
    runner.set(ROLE_ASSIGNMENTS, _grant(("Monitoring Contributor", SUB)), assignee=ASSIGNEE)
    result = _audit_results(runner)["H-CL-15"]
    assert result["status"] == "GAP"
    assert "Microsoft.Insights/diagnosticSettings/write" in result["evidence"]


def test_azure_truncated_settings_list_is_unknown() -> None:
    runner = RecordedRunner("audit_truncated")
    logging = _adapter(runner).get_audit_logging(PUBLISHING)
    assert isinstance(logging, Unknown)
    assert "paginated" in logging.reason
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "UNKNOWN")


@pytest.mark.parametrize(
    ("operation", "params", "result"),
    [
        (SUBSCRIPTION_SETTINGS, {}, {"value": {"name": "not-a-list"}}),
        (SUBSCRIPTION_SETTINGS, {}, ["not-a-setting"]),
        (SUBSCRIPTION_SETTINGS, {}, {"value": [{"name": "x", "logs": {"category": "Administrative"}}]}),
        (RESOURCE_SETTINGS, {"resource": VAULT}, [{"name": "x", "storageAccountId": 42}]),
        (RESOURCE_SETTINGS, {"resource": BLOB_SERVICE}, "not json"),
    ],
)
def test_malformed_audit_reads_make_the_record_unknown(
    operation: str, params: dict[str, str], result: object
) -> None:
    runner = RecordedRunner()
    runner.set(operation, result, **params)
    logging = _adapter(runner).get_audit_logging(PUBLISHING)
    assert logging == Unknown(f"{operation} output could not be parsed")


def test_denied_audit_reads_are_field_unknown() -> None:
    runner = RecordedRunner()
    runner.fail(SUBSCRIPTION_SETTINGS, "permission")
    logging = _audit(runner)
    assert logging.management_all_regions == Unknown(f"{SUBSCRIPTION_SETTINGS}: recorded permission")
    assert isinstance(logging.destination_immutable, Unknown)
    assert logging.secret_and_key_reads_logged is True
    assert _audit_statuses(runner) == {"H-CL-13": "UNKNOWN", "H-CL-14": "PASS", "H-CL-15": "UNKNOWN"}

    runner = RecordedRunner()
    runner.fail(ACCOUNT_SHOW, "permission", storage_account="acmewidgetaudit")
    logging = _audit(runner)
    assert logging.management_all_regions is True
    assert isinstance(logging.destination_immutable, Unknown)
    assert _audit_statuses(runner) == {"H-CL-13": "PASS", "H-CL-14": "PASS", "H-CL-15": "UNKNOWN"}


def test_azure_missing_activity_category_or_storage_destination_gaps_hcl13() -> None:
    runner = RecordedRunner()
    _activity_logs(runner)[1]["enabled"] = False
    logging = _audit(runner)
    assert logging.management_all_regions is False
    assert _audit_statuses(runner)["H-CL-13"] == "GAP"

    # Sent to a Log Analytics workspace only, the activity log has no storage copy.
    runner = RecordedRunner()
    setting = runner.result(SUBSCRIPTION_SETTINGS)["value"][0]
    setting["storageAccountId"] = None
    setting["workspaceId"] = (
        f"{SUB}/resourceGroups/rg-audit/providers/Microsoft.OperationalInsights/workspaces/logs"
    )
    logging = _audit(runner)
    assert logging.management_all_regions is False
    assert logging.destination_immutable is False
    assert _audit_statuses(runner) == {"H-CL-13": "GAP", "H-CL-14": "PASS", "H-CL-15": "GAP"}


def test_azure_management_group_categories_alone_are_unknown_not_gap() -> None:
    # Administrative and Policy may have a locked copy from a management-group setting.
    runner = RecordedRunner("audit_locked_without_append_writes")
    runner.result(CONTAINER_POLICY, storage_account="acmewidgetaudit", container="insights-activity-logs")[
        "allowProtectedAppendWrites"
    ] = True
    runner.result(SUBSCRIPTION_SETTINGS)["value"].append(
        {
            "name": "admin-to-mutable",
            "storageAccountId": f"{SUB}/resourceGroups/rg-audit/providers/Microsoft.Storage/storageAccounts/acmemutable",
            "logs": [{"category": "Administrative", "enabled": True}],
        }
    )
    runner.set(ACCOUNT_SHOW, {"name": "acmemutable"}, storage_account="acmemutable")
    runner.fail(
        CONTAINER_POLICY, "not_found", storage_account="acmemutable", container="insights-activity-logs"
    )
    # One locked copy of a class suffices; the extra mutable copy does not weaken it.
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"

    runner.result(SUBSCRIPTION_SETTINGS)["value"][0]["logs"][0]["enabled"] = False
    logging = _audit(runner)
    assert isinstance(logging.destination_immutable, Unknown)
    assert "management-group" in logging.destination_immutable.reason
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"


def test_azure_key_vault_without_audit_event_gaps_hcl14() -> None:
    runner = RecordedRunner()
    runner.result(RESOURCE_SETTINGS, resource=VAULT)[0]["logs"] = [
        {"category": None, "categoryGroup": "allLogs", "enabled": False}
    ]
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is False
    assert logging.secret_and_key_writes_logged is False
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"

    # The AuditEvent category, to a workspace only, is logged but has no immutable copy.
    runner = RecordedRunner()
    setting = runner.result(RESOURCE_SETTINGS, resource=VAULT)[0]
    setting["logs"] = [{"category": "AuditEvent", "categoryGroup": None, "enabled": True}]
    setting["storageAccountId"] = None
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is True
    assert logging.destination_immutable is False


def test_azure_no_key_vault_configured_is_unknown() -> None:
    runner = RecordedRunner()
    logging = _audit(runner, key_vaults=[])
    assert isinstance(logging.secret_and_key_reads_logged, Unknown)
    assert "key_vaults" in logging.secret_and_key_reads_logged.reason
    assert _audit_statuses(runner, key_vaults=[])["H-CL-14"] == "UNKNOWN"

    # A vault outside the selected subscription is not read.
    other = VAULT.replace("00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000099")
    runner = RecordedRunner()
    logging = _audit(runner, key_vaults=[other])
    assert isinstance(logging.secret_and_key_reads_logged, Unknown)
    assert all(params.get("resource") != other for _, params, _ in runner.calls)


def test_azure_publishing_blob_writes_off_gaps_hcl14() -> None:
    runner = RecordedRunner()
    runner.result(RESOURCE_SETTINGS, resource=BLOB_SERVICE)[0]["logs"][1]["enabled"] = False
    assert _audit(runner).publishing_writes_logged is False
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"

    publishing = _audit(RecordedRunner(), ("unlistedaccount",)).publishing_writes_logged
    assert isinstance(publishing, Unknown)
    assert "resource group" in publishing.reason


@pytest.mark.parametrize(
    ("role", "scope", "expected"),
    [
        ("Owner", SUB, (*DIAGNOSTIC_ACTIONS, *DESTINATION_ACTIONS, ROLE_ASSIGNMENT_WRITE)),
        ("Contributor", SUB, (*DIAGNOSTIC_ACTIONS, *DESTINATION_ACTIONS)),
        ("Monitoring Contributor", SUB, DIAGNOSTIC_ACTIONS),
        ("Log Analytics Contributor", VAULT, DIAGNOSTIC_ACTIONS),
        ("Storage Account Contributor", AUDIT_ACCOUNT, DESTINATION_ACTIONS),
        (
            "Storage Account Contributor",
            BLOB_SERVICE.removesuffix("/blobServices/default"),
            DIAGNOSTIC_ACTIONS,
        ),
        (
            "User Access Administrator",
            "/providers/Microsoft.Management/managementGroups/mg-1",
            (ROLE_ASSIGNMENT_WRITE,),
        ),
        ("Contributor", f"{SUB}/resourceGroups/rg-apps", ()),
        # Its blobServices/containers/* actions include the containers' immutability policies.
        ("Storage Blob Data Owner", AUDIT_ACCOUNT, DESTINATION_ACTIONS[:4]),
        ("Storage Blob Data Contributor", AUDIT_ACCOUNT, ()),
        ("Reader", SUB, ()),
        ("Key Vault Administrator", SUB, ()),
        ("Key Vault Crypto Officer", VAULT, ()),
    ],
)
def test_azure_roles_expand_to_log_disabling_permissions(
    role: str, scope: str, expected: tuple[str, ...]
) -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant((role, scope)), assignee=ASSIGNEE)
    assert _audit(runner).ci_disabling_permissions == expected


def test_azure_management_group_role_assignment_gaps_hcl15() -> None:
    # az role assignment list --include-inherited returns assignments made at a
    # management group above the subscription; they cover its logging too.
    runner = RecordedRunner()
    runner.set(
        ROLE_ASSIGNMENTS,
        _grant(("Monitoring Contributor", "/providers/Microsoft.Management/managementGroups/mg-1")),
        assignee=ASSIGNEE,
    )
    assert _audit(runner).ci_disabling_permissions == DIAGNOSTIC_ACTIONS
    result = _audit_results(runner)["H-CL-15"]
    assert result["status"] == "GAP"
    assert "Microsoft.Insights/diagnosticSettings/write" in result["evidence"]


def test_azure_custom_role_or_unread_assignments_are_unknown() -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant(("Log Tamer", SUB)), assignee=ASSIGNEE)
    permissions = _audit(runner).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert "Log Tamer" in permissions.reason
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"

    # A custom role on an unrelated resource group does not touch the logging.
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant(("Log Tamer", f"{SUB}/resourceGroups/rg-apps")), assignee=ASSIGNEE)
    assert _audit(runner).ci_disabling_permissions == ()

    runner = RecordedRunner()
    runner.fail(ROLE_ASSIGNMENTS, "permission", assignee=ASSIGNEE)
    assert isinstance(_audit(runner).ci_disabling_permissions, Unknown)

    # Without discovery, the CI identities are not known.
    logging = _adapter(RecordedRunner()).get_audit_logging(PUBLISHING)
    assert isinstance(logging, AuditLogging)
    assert logging.ci_disabling_permissions == Unknown("identity discovery has not run")


@pytest.mark.parametrize("role", ["Release Reader", "Log Viewer", "Release Auditor", "Viewer", "Auditor"])
def test_azure_custom_role_with_a_read_only_name_is_unknown(role: str) -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant((role, SUB)), assignee=ASSIGNEE)
    permissions = _audit(runner).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert role in permissions.reason
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("Release Reader", None),
        ("Log Viewer", None),
        ("Release Auditor", None),
        ("Reader", False),
        ("AcrPull", False),
        ("Storage Blob Data Reader", False),
        ("Security Reader", False),
        ("Release Writer", True),
        ("Contributor", True),
    ],
)
def test_azure_broad_role_is_read_only_by_exact_built_in_name(role: str, expected: bool | None) -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant((role, SUB)), assignee=ASSIGNEE)
    snapshot = collect_snapshot(_adapter(runner), REPO, PUBLISHING)
    assert isinstance(snapshot.identities, tuple)
    permissions = snapshot.identities[0].permissions
    assert isinstance(permissions, Permissions)
    wildcard = permissions.wildcard_write
    if expected is None:
        assert isinstance(wildcard, Unknown)
        assert role in wildcard.reason
    else:
        assert wildcard is expected


@pytest.mark.parametrize(
    "role",
    ["Reader", "reader ", "AcrPull", "Key Vault Reader", "Monitoring Reader", "Log Analytics Reader"],
)
def test_azure_built_in_read_only_roles_hold_no_logging_permission(role: str) -> None:
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant((role, SUB)), assignee=ASSIGNEE)
    assert _audit(runner).ci_disabling_permissions == ()


def test_configured_azure_identity_without_federated_credential_does_not_pass_hcl15() -> None:
    extra = {"id": "app-secret-only", "display_name": "ci-secret", "scope": SUB, "assignee": "sp-secret"}
    runner = RecordedRunner()
    known = runner.inputs["identities"]
    runner.set("az-ad-app-federated-credential-list", [], app_id="app-secret-only")
    runner.set("az-ad-app-credential-list", [{"keyId": "k"}], app_id="app-secret-only")
    for identities in ((*known, extra), (extra,)):
        result = _audit_results(runner, identities=identities)["H-CL-15"]
        assert result["status"] == "UNKNOWN"
        assert "ci-secret" in result["evidence"]
    # No identity configured at all: nothing was looked at.
    assert _audit_statuses(RecordedRunner(), identities=())["H-CL-15"] == "UNKNOWN"


def test_azure_no_subscription_selected_is_unknown() -> None:
    logging = _audit(RecordedRunner(), scope=None)
    assert isinstance(logging.publishing_writes_logged, Unknown)
    assert isinstance(logging.destination_immutable, Unknown)
    assert isinstance(logging.ci_disabling_permissions, Unknown)


@pytest.mark.parametrize(
    ("role", "scope", "expected"),
    [
        ("Managed Identity Contributor", f"{SUB}/resourceGroups/rg-apps", "UNKNOWN"),
        ("Managed Identity Operator", f"{SUB}/resourceGroups/rg-apps", "UNKNOWN"),
        ("Azure Red Hat OpenShift Federated Credential", f"{SUB}/resourceGroups/rg-apps", "UNKNOWN"),
        ("Azure Red Hat OpenShift Machine API Operator", f"{SUB}/resourceGroups/rg-apps", "UNKNOWN"),
        ("Contributor", "OTHER", "UNKNOWN"),
        ("Identity Tamer", "OTHER", "UNKNOWN"),
        ("Reader", "OTHER", "PASS"),
        ("Contributor", f"{SUB}/resourceGroups/rg-apps", "PASS"),
    ],
)
def test_azure_role_on_another_managed_identity_is_unknown(role: str, scope: str, expected: str) -> None:
    other = f"{SUB}/resourceGroups/rg-apps/providers/Microsoft.ManagedIdentity/userAssignedIdentities/admin"
    runner = RecordedRunner()
    runner.set(ROLE_ASSIGNMENTS, _grant((role, other if scope == "OTHER" else scope)), assignee=ASSIGNEE)
    assert _audit_statuses(runner)["H-CL-15"] == expected


def test_configured_azure_app_without_federated_credential_does_not_pass_hcl01() -> None:
    extra = {"id": "app-secret-only", "display_name": "ci-secret", "scope": SUB, "assignee": "sp-secret"}
    runner = RecordedRunner()
    runner.set("az-ad-app-federated-credential-list", [], app_id="app-secret-only")
    snapshot = collect_snapshot(
        _adapter(runner, identities=(*runner.inputs["identities"], extra)), REPO, PUBLISHING
    )
    result = evaluate_measure("H-CL-01", snapshot)
    assert result["status"] == "UNKNOWN"
    assert "ci-secret" in result["evidence"]
