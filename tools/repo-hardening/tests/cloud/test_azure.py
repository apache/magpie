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
    CiIdentity,
    Unknown,
    collect_snapshot,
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


def _adapter(runner: RecordedRunner, **overrides: Any) -> AzureAdapter:
    inputs = {**copy.deepcopy(runner.inputs), **overrides}
    specs = [AzureIdentitySpec(**item) for item in inputs.pop("identities")]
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
    assert {path.stem for path in FIXTURES.glob("*.json") if not path.name.startswith("_")} == names


def test_azure_adapter_passes_every_shared_scenario() -> None:
    for name in scenario_names():
        runner = RecordedRunner(name)
        assert_adapter_conforms(lambda _, runner=runner: _adapter(runner), _scenario(name))
        assert runner.calls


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
        raise FileNotFoundError(2, "No such file or directory", "uv")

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
