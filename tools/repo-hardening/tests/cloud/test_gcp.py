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

"""Google Cloud adapter tests over recorded ``vetted-op-cloud`` gcloud JSON output."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

import repo_hardening.cloud.gcp as gcp
from repo_hardening.cloud.contract import (
    CiIdentity,
    Permissions,
    StorageProtection,
    Trust,
    Unknown,
    collect_snapshot,
    evaluate_measure,
)

from .conformance.harness import assert_adapter_conforms
from .conformance.scenario import load_scenario, scenario_names

FIXTURES = Path(__file__).with_name("fixtures") / "gcp"
CATALOGUE = Path(__file__).parents[3] / "vetted-ops" / "src" / "vetted_ops" / "cloud.py"
REPO = "acme/widget"
PUBLISH = "publish@acme-widget.iam.gserviceaccount.com"
DEPLOYER = "deployer@acme-widget.iam.gserviceaccount.com"
POOL = "projects/123456789012/locations/global/workloadIdentityPools/github"
GITHUB = "https://token.actions.githubusercontent.com"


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
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, operation: str, params: Mapping[str, str]) -> object:
        self.calls.append((operation, dict(params)))
        response = self.responses[_key(operation, params)]
        if error := response.get("error"):
            raise gcp.GcpReadError(error["kind"], error["message"])
        return copy.deepcopy(response["result"])

    def set(self, operation: str, result: object, **params: str) -> None:
        self.responses[_key(operation, params)] = {"result": result}

    def fail(self, operation: str, kind: str, **params: str) -> None:
        self.responses[_key(operation, params)] = {"error": {"kind": kind, "message": f"recorded {kind}"}}

    def result(self, operation: str, **params: str) -> Any:
        return self.responses[_key(operation, params)]["result"]


def _adapter(runner: RecordedRunner, **overrides: Any) -> gcp.GcpAdapter:
    inputs = {**copy.deepcopy(runner.inputs), **overrides}
    project = inputs.pop("project")
    return gcp.GcpAdapter(project, runner, **inputs)


def _discovered(adapter: gcp.GcpAdapter) -> tuple[CiIdentity, ...]:
    identities = adapter.discover_ci_identities(REPO)
    assert not isinstance(identities, Unknown), identities
    return tuple(identities)


def _publish(adapter: gcp.GcpAdapter) -> CiIdentity:
    (identity,) = (identity for identity in _discovered(adapter) if identity.id == "publish")
    return identity


def _trust(adapter: gcp.GcpAdapter, identity: CiIdentity) -> Trust:
    trust = adapter.get_trust(identity)
    assert not isinstance(trust, Unknown), trust
    return trust


def _permissions(adapter: gcp.GcpAdapter, identity: CiIdentity) -> Permissions:
    permissions = adapter.get_permissions(identity)
    assert not isinstance(permissions, Unknown), permissions
    return permissions


def _protection(adapter: gcp.GcpAdapter, target: str = "gs://acme-widget-live") -> StorageProtection:
    protection = adapter.get_storage_protection(target)
    assert not isinstance(protection, Unknown), protection
    return protection


def _provider(condition: str, mapping: Mapping[str, str] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "name": f"{POOL}/providers/github-actions",
        "state": "ACTIVE",
        "attributeMapping": dict(mapping or {"google.subject": "assertion.sub"}),
        "attributeCondition": condition,
        "oidc": {"issuerUri": GITHUB},
        **extra,
    }


def _scenario(name: str) -> Any:
    return load_scenario(name, _fixture("_baseline")["records"], _fixture(name)["records"])


# ---- conformance -----------------------------------------------------------


def test_every_shared_scenario_has_a_gcp_fixture() -> None:
    names = set(scenario_names())
    assert names
    assert {path.stem for path in FIXTURES.glob("*.json") if not path.name.startswith("_")} == names


def test_gcp_adapter_passes_every_shared_scenario() -> None:
    # A runtime loop, so the fixtures are read in the test rather than at collection.
    for name in scenario_names():
        runner = RecordedRunner(name)
        assert_adapter_conforms(lambda _, runner=runner: _adapter(runner), _scenario(name))
        assert runner.calls


def test_runner_uses_only_gcp_operations_of_the_vetted_catalogue() -> None:
    catalogue = set(re.findall(r'"(gcp-[a-z-]+)"', CATALOGUE.read_text(encoding="utf-8")))
    assert catalogue
    used: set[str] = set()
    for name in scenario_names():
        runner = RecordedRunner(name)
        collect_snapshot(_adapter(runner), REPO, ("gs://acme-widget-live",))
        used |= {operation for operation, _ in runner.calls}
    assert used <= catalogue
    assert used <= gcp.CATALOGUE_OPERATIONS


@pytest.mark.parametrize(
    "overlay",
    [
        {"set": {"expected_results.H-CL-06": "PASS"}},
        {"unknown": {"H-CL-06": ""}},
        {"unknown": {"H-CL-99": "no such measure"}},
        {"pass": {"H-CL-06": "PASS"}},
    ],
)
def test_provider_overlay_cannot_make_a_measure_pass(overlay: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        load_scenario("versioning_off", overlay)


# ---- the production runner -------------------------------------------------


class FakeSubprocess:
    """Stands in for ``subprocess.run``: records each argv and answers from the fixtures."""

    def __init__(self, runner: RecordedRunner) -> None:
        self.runner = runner
        self.argvs: list[list[str]] = []
        self.kwargs: list[dict[str, Any]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.argvs.append(argv)
        self.kwargs.append(kwargs)
        index = argv.index("--caller") + 4
        operation = argv[index]
        params = dict(item.split("=", 1) for item in argv[index + 1 :])
        try:
            result = self.runner(operation, params)
        except gcp.GcpReadError as error:
            return subprocess.CompletedProcess(argv, 4, "", f"ERROR: {error} PERMISSION_DENIED")
        return subprocess.CompletedProcess(argv, 0, json.dumps(result), "")


def test_default_runner_launches_the_dispatcher_with_its_real_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = RecordedRunner()
    fake = FakeSubprocess(recorded)
    monkeypatch.setattr(gcp.subprocess, "run", fake)
    inputs = {key: value for key, value in recorded.inputs.items() if key != "project"}
    adapter = gcp.GcpAdapter("acme-widget", **inputs)

    assert_adapter_conforms(lambda _: adapter, _scenario("pinned_trust"))

    prefix = [os.path.expanduser("~/.claude/magpie/vetted-ops/launcher/vetted-op"), "vetted-op-cloud"]
    prefix += ["--caller", "repo-hardening-audit", "--scope", "acme-widget"]
    assert all(argv[: len(prefix)] == prefix for argv in fake.argvs)
    assert [*prefix, "gcp-wif-providers-list", "pool=github"] in fake.argvs
    assert [*prefix, "gcp-service-account-get-iam-policy", f"service_account={PUBLISH}"] in fake.argvs
    assert [*prefix, "gcp-storage-bucket-describe", "gcs_bucket=acme-widget-live"] in fake.argvs
    assert all(kwargs["shell"] is False and kwargs["check"] is False for kwargs in fake.kwargs)


def test_runner_without_project_lets_the_policy_pick_its_only_scope() -> None:
    argv = gcp.VettedOpCloudRunner().argv("gcp-wif-pools-list", {})
    assert argv[2:] == ["--caller", "repo-hardening-audit", "gcp-wif-pools-list"]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "reason"),
    [
        (
            3,
            "",
            "vetted-op-cloud: refused: caller 'repo-hardening-audit' is not permitted",
            "vetted-op-cloud refused",
        ),
        (2, "", "usage", "vetted-op-cloud refused"),
        (4, "", "ERROR: (gcloud.iam.service-accounts.list) PERMISSION_DENIED: denied", "permission denied"),
        (4, "", "ERROR: HTTPError 403: caller does not have iam.serviceAccounts.list", "permission denied"),
        (4, "", "ERROR: NOT_FOUND: Requested entity was not found.", "not found"),
        (4, "", "ERROR: the network is unreachable", "gcp-service-accounts-list failed"),
        (0, "not json", "", "output could not be parsed"),
        (0, "", "", "output could not be parsed"),
        (1, "", "crashed", "gcp-service-accounts-list failed"),
    ],
)
def test_dispatcher_failures_become_unknown(returncode: int, stdout: str, stderr: str, reason: str) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, returncode, stdout, stderr)

    adapter = gcp.GcpAdapter("acme-widget", gcp.VettedOpCloudRunner("acme-widget", run=run))
    result = adapter._read_list("gcp-service-accounts-list")
    assert isinstance(result, Unknown)
    assert reason in result.reason


@pytest.mark.parametrize(
    "error",
    [FileNotFoundError(2, "No such file or directory", "uvx"), PermissionError(13, "Permission denied")],
)
def test_a_dispatcher_that_cannot_start_becomes_unknown(error: OSError) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise error

    adapter = gcp.GcpAdapter("acme-widget", gcp.VettedOpCloudRunner("acme-widget", run=run))
    result = adapter._read_list("gcp-service-accounts-list")
    assert isinstance(result, Unknown)
    assert "gcp-service-accounts-list failed" in result.reason
    assert "could not start vetted-op-cloud" in result.reason


# ---- fail closed -----------------------------------------------------------


def test_unsupplied_ancestor_policies_make_discovery_unknown() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, ancestor_policies=None)
    result = adapter.discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert "organization and folder IAM policies" in result.reason
    identity = CiIdentity("gcp", "publish", "Widget publisher", "acme-widget")
    assert isinstance(adapter.get_permissions(identity), Unknown)
    assert isinstance(_protection(adapter).ci_can_delete_versions, Unknown)


@pytest.mark.parametrize(
    ("operation", "params", "reason"),
    [
        ("gcp-wif-pools-list", {}, "permission denied"),
        ("gcp-wif-providers-list", {"pool": "github"}, "providers of pool github: permission denied"),
        ("gcp-project-get-iam-policy", {}, "project IAM policy: permission denied"),
        ("gcp-service-accounts-list", {}, "permission denied"),
        ("gcp-service-account-get-iam-policy", {"service_account": DEPLOYER}, f"IAM policy of {DEPLOYER}"),
    ],
)
def test_unreadable_discovery_inputs_make_discovery_unknown(
    operation: str, params: dict[str, str], reason: str
) -> None:
    runner = RecordedRunner()
    runner.fail(operation, "permission", **params)
    result = _adapter(runner).discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert reason in result.reason


def test_unreadable_keys_are_unknown_not_empty() -> None:
    runner = RecordedRunner()
    runner.fail("gcp-service-account-keys-list", "permission", service_account=PUBLISH)
    adapter = _adapter(runner)
    assert adapter.get_static_credentials(_publish(adapter)) == Unknown("permission denied")


def test_storage_capabilities_are_unknown_until_the_bucket_policy_is_supplied() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, bucket_policies={})
    _discovered(adapter)
    protection = _protection(adapter)
    assert isinstance(protection.ci_can_delete_versions, Unknown)
    assert "IAM policy of bucket acme-widget-live" in protection.ci_can_delete_versions.reason
    assert isinstance(protection.ci_can_change_protection, Unknown)
    results = evaluate_measure("H-CL-06", collect_snapshot(adapter, REPO, ("gs://acme-widget-live",)))
    assert results["status"] == "UNKNOWN"


def test_a_read_grant_proves_capability_even_with_unread_policies() -> None:
    runner = RecordedRunner()
    policy = runner.result("gcp-project-get-iam-policy")
    policy["bindings"].append({"role": "roles/editor", "members": [f"serviceAccount:{PUBLISH}"]})
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    protection = _protection(adapter)
    assert protection.ci_can_delete_versions is True
    assert protection.ci_can_change_protection is True


def test_group_bindings_make_grants_unknown() -> None:
    runner = RecordedRunner()
    runner.result("gcp-project-get-iam-policy")["bindings"].append(
        {"role": "roles/storage.admin", "members": ["group:ci-robots@example.org"]}
    )
    adapter = _adapter(runner)
    permissions = _permissions(adapter, _publish(adapter))
    assert isinstance(permissions.grants, Unknown)
    assert "group:ci-robots@example.org" in permissions.grants.reason
    assert isinstance(_protection(adapter).ci_can_delete_versions, Unknown)


def test_custom_roles_make_wildcard_write_unknown() -> None:
    runner = RecordedRunner()
    runner.result("gcp-project-get-iam-policy")["bindings"].append(
        {"role": "projects/acme-widget/roles/publisher", "members": [f"serviceAccount:{PUBLISH}"]}
    )
    adapter = _adapter(runner)
    permissions = _permissions(adapter, _publish(adapter))
    assert isinstance(permissions.wildcard_write, Unknown)
    assert "projects/acme-widget/roles/publisher" in permissions.wildcard_write.reason
    assert isinstance(_protection(adapter).ci_can_change_protection, Unknown)


def test_deny_policies_are_never_reported_as_empty() -> None:
    adapter = _adapter(RecordedRunner())
    denies = _permissions(adapter, _publish(adapter)).denies
    assert isinstance(denies, Unknown)


def test_service_account_outside_the_project_makes_discovery_unknown() -> None:
    runner = RecordedRunner()
    runner.result("gcp-service-accounts-list").append(
        {"email": "123456789012-compute@developer.gserviceaccount.com", "uniqueId": "1"}
    )
    result = _adapter(runner).discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert "123456789012-compute@developer.gserviceaccount.com" in result.reason


def test_direct_workload_identity_grants_make_discovery_unknown() -> None:
    runner = RecordedRunner()
    runner.result("gcp-project-get-iam-policy")["bindings"].append(
        {"role": "roles/storage.objectAdmin", "members": [f"principalSet://iam.googleapis.com/{POOL}/*"]}
    )
    result = _adapter(runner).discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert "directly to workload identity principals" in result.reason


def test_unparsable_responses_are_unknown() -> None:
    runner = RecordedRunner()
    runner.set("gcp-wif-pools-list", {"not": "a list"})
    assert _adapter(runner).discover_ci_identities(REPO) == Unknown(
        "gcp-wif-pools-list output could not be parsed"
    )


def test_storage_read_errors_are_field_unknown_with_the_field_named() -> None:
    runner = RecordedRunner("permission_error")
    adapter = _adapter(runner)
    _discovered(adapter)
    protection = _protection(adapter)
    assert protection.versioning == Unknown("storage.versioning permission denied")
    assert protection.retention_days == Unknown("storage.retention permission denied")
    assert protection.ci_can_delete_versions is False


def test_non_gcs_target_is_unknown() -> None:
    assert isinstance(_adapter(RecordedRunner()).get_storage_protection("s3://acme-widget-live"), Unknown)


def _bucket_fixture(**overrides: Any) -> dict[str, Any]:
    bucket = copy.deepcopy(
        RecordedRunner().result(
            "gcp-storage-bucket-describe",
            gcs_bucket="acme-widget-live",
        )
    )
    bucket.update(overrides)
    return bucket


def test_versioned_bucket_without_noncurrent_expiry_is_unbounded() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={
            "rule": [
                {
                    "action": {"type": "Delete"},
                    "condition": {"isLive": True, "age": 7},
                }
            ]
        }
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == gcp.UNBOUNDED


def test_current_object_age_delete_does_not_shorten_noncurrent_retention() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={
            "rule": [
                {"action": {"type": "Delete"}, "condition": {"daysSinceNoncurrentTime": 30}},
                {"action": {"type": "Delete"}, "condition": {"isLive": True, "age": 2}},
            ]
        }
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 30


def test_locked_retention_policy_is_a_floor_for_versioned_lifecycle_retention() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(retention_policy={"retentionPeriod": str(40 * 86400), "isLocked": True})
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 40


def test_unbounded_retention_is_not_capped_by_a_retention_policy_floor() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={
            "rule": [
                {
                    "action": {"type": "Delete"},
                    "condition": {"isLive": True, "age": 7},
                }
            ]
        },
        retention_policy={"retentionPeriod": str(40 * 86400), "isLocked": True},
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == gcp.UNBOUNDED


def test_versioning_off_uses_soft_delete_and_retention_policy_floor() -> None:
    runner = RecordedRunner("versioning_off")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 7
    runner = RecordedRunner("versioning_off")
    bucket = copy.deepcopy(runner.result("gcp-storage-bucket-describe", gcs_bucket="acme-widget-live"))
    bucket["retention_policy"] = {"retentionPeriod": str(30 * 86400), "isLocked": True}
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 30


def test_versioning_off_without_soft_delete_has_zero_retention() -> None:
    runner = RecordedRunner("versioning_off")
    bucket = copy.deepcopy(runner.result("gcp-storage-bucket-describe", gcs_bucket="acme-widget-live"))
    bucket.pop("soft_delete_policy", None)
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 0


def test_missing_versioning_is_none_and_retention_is_unknown() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture()
    bucket.pop("versioning_enabled")
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    protection = _protection(adapter)
    assert protection.versioning is None
    assert protection.retention_days == Unknown("storage versioning is not reported")


def test_num_newer_versions_delete_rule_is_unknown() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={"rule": [{"action": {"type": "Delete"}, "condition": {"numNewerVersions": 3}}]}
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    retention = _protection(adapter).retention_days
    assert isinstance(retention, Unknown)
    assert "numNewerVersions" in retention.reason
    result = evaluate_measure("H-CL-06", collect_snapshot(adapter, REPO, ("gs://acme-widget-live",)))
    assert result["status"] == "UNKNOWN"
    assert "numNewerVersions" in result["evidence"]


def test_noncurrent_age_delete_rule_with_is_live_false_is_unknown() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={"rule": [{"action": {"type": "Delete"}, "condition": {"isLive": False, "age": 7}}]}
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    retention = _protection(adapter).retention_days
    assert isinstance(retention, Unknown)
    assert "isLive=false" in retention.reason
    assert "age" in retention.reason
    result = evaluate_measure("H-CL-06", collect_snapshot(adapter, REPO, ("gs://acme-widget-live",)))
    assert result["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("rules", "expected_fragment"),
    [
        (
            [{"action": {"type": "Delete"}, "condition": {"noncurrentTimeBefore": "2026-01-01"}}],
            "noncurrentTimeBefore",
        ),
        (
            [{"action": {"type": "Delete"}, "condition": {"isLive": False}}],
            "isLive=false",
        ),
        (
            [{"action": {"type": "Delete"}, "condition": {"daysSinceNoncurrentTime": True}}],
            "daysSinceNoncurrentTime",
        ),
        (
            [
                {"action": {"type": "Delete"}, "condition": {"daysSinceNoncurrentTime": 30}},
                {"action": {"type": "Delete"}, "condition": {"numNewerVersions": 3}},
            ],
            "numNewerVersions",
        ),
        (
            [{"action": {"type": "Delete"}, "condition": {"age": 7}}],
            "age",
        ),
        (
            [{"action": {"type": "Delete"}, "condition": {"createdBefore": "2026-01-01"}}],
            "createdBefore",
        ),
    ],
)
def test_other_noncurrent_delete_conditions_and_unreadable_days_are_unknown(
    rules: list[dict[str, Any]], expected_fragment: str
) -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={"rule": rules},
        retention_policy={"retentionPeriod": str(40 * 86400), "isLocked": True},
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    retention = _protection(adapter).retention_days
    assert isinstance(retention, Unknown)
    assert expected_fragment in retention.reason


def test_days_since_noncurrent_time_with_is_live_false_sets_retention() -> None:
    runner = RecordedRunner()
    bucket = _bucket_fixture(
        lifecycle_config={
            "rule": [
                {
                    "action": {"type": "Delete"},
                    "condition": {"isLive": False, "daysSinceNoncurrentTime": 30},
                }
            ]
        }
    )
    runner.set("gcp-storage-bucket-describe", bucket, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert _protection(adapter).retention_days == 30


# ---- session lifetime ------------------------------------------------------


def test_lifetime_is_unknown_when_the_organization_policy_was_not_supplied() -> None:
    adapter = _adapter(RecordedRunner(), lifetime_extension=None)
    limit = adapter.get_session_limit(_publish(adapter))
    assert isinstance(limit, Unknown)
    assert "constraints/iam.allowServiceAccountCredentialLifetimeExtension" in limit.reason


def test_lifetime_extension_raises_the_cap_to_twelve_hours() -> None:
    adapter = _adapter(RecordedRunner(), lifetime_extension={PUBLISH: True})
    limit = adapter.get_session_limit(_publish(adapter))
    assert not isinstance(limit, Unknown)
    assert limit.max_seconds == 43200


def test_lifetime_extension_is_keyed_by_email_not_account_id() -> None:
    adapter = _adapter(RecordedRunner(), lifetime_extension={"publish": True})
    assert isinstance(adapter.get_session_limit(_publish(adapter)), Unknown)


# ---- several issuers and providers -----------------------------------------


def test_providers_with_different_issuers_are_not_collapsed() -> None:
    runner = RecordedRunner()
    providers = runner.result("gcp-wif-providers-list", pool="github")
    providers.append(_provider("", name=f"{POOL}/providers/gitlab", oidc={"issuerUri": "https://gitlab.com"}))
    adapter = _adapter(runner)
    trust = _trust(adapter, _publish(adapter))
    assert not isinstance(trust, Unknown)
    assert trust.issuer == Unknown(f"multiple issuers on one identity: https://gitlab.com, {GITHUB}")
    assert isinstance(trust.subjects, Unknown)
    assert evaluate_measure("H-CL-01", collect_snapshot(adapter, REPO))["status"] != "PASS"


def test_pools_with_different_issuers_on_one_account_are_not_collapsed() -> None:
    runner = RecordedRunner()
    runner.result("gcp-wif-pools-list").append(
        {"name": "projects/123456789012/locations/global/workloadIdentityPools/other", "state": "ACTIVE"}
    )
    runner.set(
        "gcp-wif-providers-list",
        [{"name": "x/providers/aws", "state": "ACTIVE", "aws": {"accountId": "111122223333"}}],
        pool="other",
    )
    runner.result("gcp-service-account-get-iam-policy", service_account=PUBLISH)["bindings"][0][
        "members"
    ].append(
        "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/other/subject/arn"
    )
    adapter = _adapter(runner)
    trust = _trust(adapter, _publish(adapter))
    assert trust.issuer == Unknown(f"multiple issuers on one identity: aws:111122223333, {GITHUB}")


def test_disabled_providers_do_not_count() -> None:
    runner = RecordedRunner()
    runner.result("gcp-wif-providers-list", pool="github").append(
        _provider("", name=f"{POOL}/providers/old", disabled=True, oidc={"issuerUri": "https://gitlab.com"})
    )
    adapter = _adapter(runner)
    assert _trust(adapter, _publish(adapter)).issuer == GITHUB


def test_member_in_a_pool_of_another_project_makes_trust_unknown() -> None:
    runner = RecordedRunner()
    runner.result("gcp-service-account-get-iam-policy", service_account=DEPLOYER)["bindings"].append(
        {
            "role": "roles/iam.workloadIdentityUser",
            "members": [
                "principal://iam.googleapis.com/projects/999/locations/global/workloadIdentityPools/gh/subject/repo:acme/widget:environment:release",
            ],
        }
    )
    adapter = _adapter(runner)
    deployer = next(identity for identity in _discovered(adapter) if identity.id == "deployer")
    trust = adapter.get_trust(deployer)
    assert isinstance(trust, Unknown)
    assert "outside project acme-widget" in trust.reason


# ---- scope breadth ---------------------------------------------------------


def test_organization_and_folder_bindings_count_and_name_their_scope() -> None:
    runner = RecordedRunner()
    ancestors = copy.deepcopy(runner.inputs["ancestor_policies"])
    ancestors["folders/222"] = {
        "bindings": [{"role": "roles/storage.admin", "members": [f"serviceAccount:{PUBLISH}"]}]
    }
    adapter = _adapter(runner, ancestor_policies=ancestors)
    permissions = _permissions(adapter, _publish(adapter))
    assert not isinstance(permissions.grants, Unknown)
    assert any(
        grant.resources == ("//cloudresourcemanager.googleapis.com/folders/222",)
        for grant in permissions.grants
    )
    assert permissions.wildcard_write is True
    protection = _protection(adapter)
    assert protection.ci_can_change_protection is True
    assert protection.ci_can_delete_versions is True


def test_inherited_impersonation_reaches_every_account_of_the_project() -> None:
    runner = RecordedRunner()
    ancestors = copy.deepcopy(runner.inputs["ancestor_policies"])
    ancestors["organizations/111111111111"]["bindings"].append(
        {"role": "roles/iam.workloadIdentityUser", "members": [f"principalSet://iam.googleapis.com/{POOL}/*"]}
    )
    adapter = _adapter(runner, ancestor_policies=ancestors)
    identities = _discovered(adapter)
    assert {identity.id for identity in identities} == {"deployer", "publish"}
    trust = _trust(adapter, _publish(adapter))
    assert trust.subjects == ("repo:acme/widget:environment:release", "*")
    assert evaluate_measure("H-CL-02", collect_snapshot(adapter, REPO))["status"] == "GAP"


def test_project_level_impersonation_reaches_every_account() -> None:
    runner = RecordedRunner()
    runner.result("gcp-project-get-iam-policy")["bindings"].append(
        {
            "role": "roles/iam.workloadIdentityUser",
            "members": [f"principalSet://iam.googleapis.com/{POOL}/attribute.repository/acme/widget"],
        }
    )
    mapping = {"google.subject": "assertion.sub", "attribute.repository": "assertion.repository"}
    runner.set("gcp-wif-providers-list", [_provider("", mapping)], pool="github")
    adapter = _adapter(runner)
    assert {identity.id for identity in _discovered(adapter)} == {"deployer", "publish"}
    deployer = next(identity for identity in _discovered(adapter) if identity.id == "deployer")
    assert _trust(adapter, deployer).subjects == ("repository:acme/widget:*",)


# ---- principal identifiers -------------------------------------------------


def test_bindings_match_the_member_string_of_the_email_only() -> None:
    runner = RecordedRunner()
    runner.result("gcp-project-get-iam-policy")["bindings"] += [
        {"role": "roles/editor", "members": ["serviceAccount:104000000000000000001"]},
        {"role": "roles/editor", "members": [f"deleted:serviceAccount:{PUBLISH}?uid=104999999999999999999"]},
        {"role": "roles/editor", "members": ["serviceAccount:publish@other-project.iam.gserviceaccount.com"]},
    ]
    adapter = _adapter(runner)
    permissions = _permissions(adapter, _publish(adapter))
    assert permissions.wildcard_write is False


def test_identity_id_is_the_account_id_and_reads_use_the_email() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner)
    identity = _publish(adapter)
    assert identity == CiIdentity("gcp", "publish", "Widget publisher", "acme-widget")
    adapter.get_static_credentials(identity)
    assert ("gcp-service-account-keys-list", {"service_account": PUBLISH}) in runner.calls


# ---- trust parsing ---------------------------------------------------------


def test_accounts_for_another_repository_are_not_discovered() -> None:
    runner = RecordedRunner()
    members = runner.result("gcp-service-account-get-iam-policy", service_account=PUBLISH)["bindings"][0][
        "members"
    ]
    members[0] = members[0].replace("repo:acme/widget:", "repo:acme/other:")
    assert _discovered(_adapter(runner)) == ()


def test_wildcard_principal_sets_become_wildcard_subjects() -> None:
    runner = RecordedRunner()
    runner.result("gcp-service-account-get-iam-policy", service_account=PUBLISH)["bindings"][0]["members"] = [
        f"principalSet://iam.googleapis.com/{POOL}/*"
    ]
    adapter = _adapter(runner)
    trust = _trust(adapter, _publish(adapter))
    assert trust.subjects == ("*",)
    assert trust.environment_pinned is False


def test_subject_principal_needs_google_subject_mapped_from_sub() -> None:
    runner = RecordedRunner()
    runner.set(
        "gcp-wif-providers-list",
        [_provider("", {"google.subject": "assertion.repository"})],
        pool="github",
    )
    adapter = _adapter(runner)
    trust = _trust(adapter, _publish(adapter))
    assert isinstance(trust.subjects, Unknown)
    assert isinstance(trust.environment_pinned, Unknown)


def test_condition_with_or_makes_pins_unknown() -> None:
    runner = RecordedRunner()
    runner.set(
        "gcp-wif-providers-list",
        [_provider("assertion.repository_id == '700000001' || assertion.repository_owner_id == '800000001'")],
        pool="github",
    )
    adapter = _adapter(runner)
    trust = _trust(adapter, _publish(adapter))
    assert isinstance(trust.repository_id_pinned, Unknown)
    assert isinstance(trust.owner_id_pinned, Unknown)
    assert isinstance(trust.other_conditions, Unknown)


def test_numeric_pin_must_match_the_configured_ids() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, repository_id="700000009")
    trust = _trust(adapter, _publish(adapter))
    assert trust.repository_id_pinned is False
    assert trust.owner_id_pinned is True


def test_empty_allowed_audiences_use_the_provider_resource_name() -> None:
    adapter = _adapter(RecordedRunner())
    audiences = _trust(adapter, _publish(adapter)).audiences
    assert audiences == (
        f"//iam.googleapis.com/{POOL}/providers/github-actions",
        f"https://iam.googleapis.com/{POOL}/providers/github-actions",
    )


def test_operations_before_discovery_are_unknown() -> None:
    adapter = _adapter(RecordedRunner())
    identity = CiIdentity("gcp", "publish", "Widget publisher", "acme-widget")
    assert adapter.get_trust(identity) == Unknown("identity discovery has not run")
    assert isinstance(_protection(adapter).ci_can_delete_versions, Unknown)
