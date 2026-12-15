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

"""Google Cloud adapter tests over recorded ``gcloud --format=json`` response shapes."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from repo_hardening.cloud.contract import (
    CiIdentity,
    Grant,
    Permissions,
    SessionLimit,
    StaticCredential,
    StorageProtection,
    StorageRecords,
    Unknown,
)
from repo_hardening.cloud.gcp import GcpAdapter

from .conformance.harness import assert_adapter_conforms
from .conformance.scenario import Scenario, load_scenario, scenario_names

FIXTURES = Path(__file__).with_name("fixtures") / "gcp"
EMAIL = "publish@acme-project.iam.gserviceaccount.com"
AUDIENCE = "https://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github"
IDENTITY = CiIdentity("gcp", EMAIL, "Widget publisher", "acme-project")
TARGET = "gs://acme-widget-live"
ALLOWED_OPERATIONS = frozenset(
    {
        "gcp-wif-pools-list",
        "gcp-wif-providers-list",
        "gcp-wif-provider-describe",
        "gcp-service-accounts-list",
        "gcp-service-account-get-iam-policy",
        "gcp-service-account-keys-list",
        "gcp-project-get-iam-policy",
        "gcp-storage-bucket-describe",
    }
)


class RecordedError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RecordedRunner:
    def __init__(self, scenario_name: str = "pinned_trust") -> None:
        self.paths = (FIXTURES / "_baseline.json", FIXTURES / f"{scenario_name}.json")
        self.read_paths: list[Path] = []
        responses: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, Any]] = {}
        self.adapter_config: dict[str, Any] = {}
        for path in self.paths:
            document = json.loads(path.read_text(encoding="utf-8"))
            self.read_paths.append(path)
            self.adapter_config.update(document.get("adapter", {}))
            for response in document["responses"]:
                responses[_key(response["operation"], response["params"])] = response
        self.responses = responses
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, operation: str, params: Mapping[str, str]) -> object:
        assert operation in ALLOWED_OPERATIONS
        self.calls.append((operation, dict(params)))
        response = self.responses[_key(operation, params)]
        if error := response.get("error"):
            raise RecordedError(error["code"], error["message"])
        return copy.deepcopy(response["result"])


def _key(operation: str, params: Mapping[str, str]) -> tuple[str, tuple[tuple[str, str], ...]]:
    return operation, tuple(sorted(params.items()))


def _adapter(runner: RecordedRunner) -> GcpAdapter:
    return GcpAdapter(runner, **runner.adapter_config)


def _response(runner: RecordedRunner, operation: str, **params: str) -> dict[str, Any]:
    return runner.responses[_key(operation, params)]["result"]


def _gcp_scenario(scenario: Scenario, name: str) -> Scenario:
    """Adapt the shared provider-neutral scenario to Google Cloud's recorded shape."""
    state = scenario.snapshot.identities[0]
    grants = [Grant("roles/storage.objectCreator", ("projects/acme-project",), "Allow")]
    if name == "ci_can_delete_versions":
        grants.append(Grant("roles/storage.objectAdmin", ("projects/acme-project",), "Allow"))
    elif name == "wildcard_write":
        grants.append(Grant("roles/iam.*", ("projects/acme-project",), "Allow"))
    wildcard_write = name == "wildcard_write"
    credentials = state.static_credentials
    if name == "static_key":
        credentials = (
            StaticCredential(
                kind="service account key",
                id="key-123",
                created=datetime(2026, 12, 1, tzinfo=UTC),
                last_used=None,
            ),
        )
    identity = replace(
        state,
        identity=IDENTITY,
        trust=replace(state.trust, audiences=(AUDIENCE,)),
        static_credentials=credentials,
        permissions=Permissions(
            grants=tuple(grants),
            denies=(),
            wildcard_write=wildcard_write,
        ),
        session_limit=SessionLimit(
            max_seconds=900 if name == "session_too_short" else 3600,
            source=(
                "configured service account token lifetime"
                if name == "session_too_short"
                else "service account token lifetime"
            ),
        ),
        last_used=None,
    )
    storage_protection: StorageProtection | Unknown
    if name == "permission_error":
        storage_protection = Unknown("gcp-storage-bucket-describe permission denied")
    else:
        storage_protection = replace(
            scenario.snapshot.storage[0].protection,
            versioning=scenario.snapshot.storage[0].protection.versioning,
            retention_days=30,
            delete_protection=True,
            ci_can_delete_versions=name == "ci_can_delete_versions",
            ci_can_change_protection=False,
            lifecycle_owner_hint="bucket lifecycle configuration",
        )
    parameters = replace(
        scenario.parameters,
        purpose_by_identity={EMAIL: "release-publish"},
        supports_denies={EMAIL: False},
        unneeded_actions={EMAIL: ("ec2:*",)},
        longest_job_seconds={EMAIL: 1800},
        applied_before_workflow={EMAIL: True},
        provider_minimum_session_seconds={"gcp": 3600},
        referenced_by_workflows={EMAIL: name != "unused_identity"},
        expected_subjects={EMAIL: ("repo:acme/widget:environment:release",)},
    )
    expected = dict(scenario.expected_results)
    if name == "static_key":
        expected["H-CL-07"] = "UNKNOWN"
    return Scenario(
        name=name,
        repo=scenario.repo,
        storage_targets=(TARGET,),
        snapshot=replace(
            scenario.snapshot,
            identities=(identity,),
            storage=(StorageRecords(TARGET, storage_protection),),
        ),
        parameters=parameters,
        expected_results=expected,
    )


def test_fixture_directory_exists_and_each_conformance_fixture_is_read() -> None:
    assert FIXTURES.is_dir()
    read: set[Path] = set()
    for name in scenario_names():
        runner = RecordedRunner(name)
        read.update(runner.read_paths)
    expected = {FIXTURES / "_baseline.json", *(FIXTURES / f"{name}.json" for name in scenario_names())}
    assert read == expected
    assert read


def test_gcp_adapter_passes_every_shared_scenario() -> None:
    for name in scenario_names():
        scenario = _gcp_scenario(load_scenario(name), name)
        assert_adapter_conforms(lambda _scenario, n=name: _adapter(RecordedRunner(n)), scenario)


def test_runner_uses_only_closed_catalogue_operations() -> None:
    runner = RecordedRunner()
    scenario = _gcp_scenario(load_scenario("pinned_trust"), "pinned_trust")
    assert_adapter_conforms(lambda _: _adapter(runner), scenario)
    assert {operation for operation, _ in runner.calls} <= ALLOWED_OPERATIONS
    assert runner.calls


def test_discovery_ignores_providers_with_another_issuer() -> None:
    runner = RecordedRunner()
    provider = copy.deepcopy(
        _response(runner, "gcp-wif-provider-describe", pool="github", provider="github-oidc")
    )
    provider["oidc"]["issuerUri"] = "https://gitlab.com"
    runner.responses[_key("gcp-wif-provider-describe", {"pool": "github", "provider": "github-oidc"})][
        "result"
    ] = provider
    assert _adapter(runner).discover_ci_identities("acme/widget") == ()


def test_discovery_ignores_repositories_without_a_matching_binding() -> None:
    runner = RecordedRunner()
    assert _adapter(runner).discover_ci_identities("acme/other") == ()


def test_permission_error_on_pools_makes_discovery_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("gcp-wif-pools-list", {})] = {
        "error": {"code": "PERMISSION_DENIED", "message": "Permission denied"}
    }
    adapter = _adapter(runner)
    discovered = adapter.discover_ci_identities("acme/widget")
    assert isinstance(discovered, Unknown)
    assert "gcp-wif-pools-list" in discovered.reason


def test_permission_error_on_service_account_policy_makes_discovery_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("gcp-service-account-get-iam-policy", {"service_account": EMAIL})] = {
        "error": {"code": "PERMISSION_DENIED", "message": "Permission denied"}
    }
    discovered = _adapter(runner).discover_ci_identities("acme/widget")
    assert isinstance(discovered, Unknown)
    assert "gcp-service-account-get-iam-policy" in discovered.reason


def test_transient_error_code_is_not_treated_as_permission_denied() -> None:
    runner = RecordedRunner()
    runner.responses[_key("gcp-service-account-keys-list", {"service_account": EMAIL})] = {
        "error": {"code": "INTERNAL", "message": "backend error"}
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    credentials = adapter.get_static_credentials(IDENTITY)
    assert isinstance(credentials, Unknown)
    assert "INTERNAL" in credentials.reason


def test_trust_pins_repository_and_owner_ids_and_keeps_other_conditions() -> None:
    adapter = _adapter(RecordedRunner())
    adapter.discover_ci_identities("acme/widget")
    trust = adapter.get_trust(IDENTITY)
    assert not isinstance(trust, Unknown)
    assert trust.issuer == "https://token.actions.githubusercontent.com"
    assert trust.audiences == (AUDIENCE,)
    assert trust.subjects == ("repo:acme/widget:environment:release",)
    assert trust.repository_id_pinned is True
    assert trust.owner_id_pinned is True
    assert trust.environment_pinned is True
    assert trust.other_conditions == ("repository_visibility:public",)


def test_trust_reports_missing_repository_id_pin() -> None:
    adapter = _adapter(RecordedRunner("unpinned_trust"))
    adapter.discover_ci_identities("acme/widget")
    trust = adapter.get_trust(IDENTITY)
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is False
    assert trust.owner_id_pinned is True


def test_unsupported_condition_operator_is_not_reported_as_a_pin() -> None:
    runner = RecordedRunner()
    provider = copy.deepcopy(
        _response(runner, "gcp-wif-provider-describe", pool="github", provider="github-oidc")
    )
    provider["attributeCondition"] = "assertion.repository_id.startsWith('123')"
    runner.responses[_key("gcp-wif-provider-describe", {"pool": "github", "provider": "github-oidc"})][
        "result"
    ] = provider
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    trust = adapter.get_trust(IDENTITY)
    assert not isinstance(trust, Unknown)
    assert isinstance(trust.repository_id_pinned, Unknown)


def test_permissions_unknown_when_project_policy_is_denied() -> None:
    runner = RecordedRunner()
    runner.responses[_key("gcp-project-get-iam-policy", {})] = {
        "error": {"code": "PERMISSION_DENIED", "message": "Permission denied"}
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    permissions = adapter.get_permissions(IDENTITY)
    assert isinstance(permissions, Unknown)
    assert "gcp-project-get-iam-policy" in permissions.reason


def test_project_roles_normalize_to_grants_with_wildcard_detection() -> None:
    adapter = _adapter(RecordedRunner("wildcard_write"))
    adapter.discover_ci_identities("acme/widget")
    permissions = adapter.get_permissions(IDENTITY)
    assert not isinstance(permissions, Unknown)
    assert not isinstance(permissions.grants, Unknown)
    assert [grant.action_or_role for grant in permissions.grants] == [
        "roles/storage.objectCreator",
        "roles/iam.*",
    ]
    assert permissions.wildcard_write is True
    assert permissions.denies == ()


def test_static_credentials_map_to_key_metadata_without_last_use() -> None:
    adapter = _adapter(RecordedRunner("static_key"))
    adapter.discover_ci_identities("acme/widget")
    credentials = adapter.get_static_credentials(IDENTITY)
    assert not isinstance(credentials, Unknown)
    assert len(credentials) == 1
    credential = credentials[0]
    assert credential.kind == "service account key"
    assert credential.id == "key-123"
    assert credential.created == datetime(2026, 12, 1, tzinfo=UTC)
    assert credential.last_used is None


def test_bucket_protection_reads_versioning_retention_and_lifecycle() -> None:
    adapter = _adapter(RecordedRunner())
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection(TARGET)
    assert not isinstance(protection, Unknown)
    assert protection.versioning is True
    assert protection.retention_days == 30
    assert protection.delete_protection is True
    assert protection.ci_can_delete_versions is False
    assert protection.ci_can_change_protection is False
    assert protection.lifecycle_owner_hint == "bucket lifecycle configuration"


def test_bucket_protection_reports_versioning_off() -> None:
    adapter = _adapter(RecordedRunner("versioning_off"))
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection(TARGET)
    assert not isinstance(protection, Unknown)
    assert protection.versioning is False


def test_bucket_protection_reports_ci_delete_capability_from_storage_admin_role() -> None:
    adapter = _adapter(RecordedRunner("ci_can_delete_versions"))
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection(TARGET)
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions is True
    assert protection.ci_can_change_protection is False


def test_bucket_protection_refuses_a_non_cloud_storage_target() -> None:
    adapter = _adapter(RecordedRunner())
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert isinstance(protection, Unknown)
    assert "Cloud Storage bucket" in protection.reason


def test_session_limit_defaults_to_one_hour_and_accepts_configured_lifetime() -> None:
    adapter = _adapter(RecordedRunner())
    assert adapter.get_session_limit(IDENTITY) == SessionLimit(3600, "service account token lifetime")
    short = _adapter(RecordedRunner("session_too_short"))
    assert short.get_session_limit(IDENTITY) == SessionLimit(900, "configured service account token lifetime")
    with pytest.raises(ValueError):
        GcpAdapter(RecordedRunner(), token_lifetime_seconds=0)


def test_last_used_is_not_recorded_by_the_closed_catalogue() -> None:
    assert _adapter(RecordedRunner()).last_used(IDENTITY) is None
