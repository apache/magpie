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
    AuditLogging,
    CiIdentity,
    Permissions,
    StorageProtection,
    Trust,
    Unknown,
    collect_snapshot,
    evaluate_cloud,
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
    # ``audit_*`` fixtures are GCP-only audit-logging scenarios and ``read_*`` fixtures are shared
    # scenarios whose adapter inputs the adapter reads itself; the tests below use both.
    shared = {
        path.stem for path in FIXTURES.glob("*.json") if not path.name.startswith(("_", "audit_", "read_"))
    }
    assert shared == names


def test_gcp_adapter_passes_every_shared_scenario() -> None:
    # A runtime loop, so the fixtures are read in the test rather than at collection.
    for name in scenario_names():
        runner = RecordedRunner(name)
        assert_adapter_conforms(lambda _, runner=runner: _adapter(runner), _scenario(name))
        assert runner.calls


def _read_fixtures() -> list[str]:
    return sorted(path.stem for path in FIXTURES.glob("read_*.json"))


@pytest.mark.parametrize("name", _read_fixtures())
def test_gcp_adapter_conforms_when_it_reads_its_own_inputs(name: str) -> None:
    fixture = _fixture(name)
    runner = RecordedRunner(name)
    scenario = load_scenario(fixture["scenario"], _fixture("_baseline")["records"], fixture["records"])
    assert_adapter_conforms(lambda _: _adapter(runner), scenario)
    inputs = {
        "ancestor_policies": ANCESTORS_OP,
        "bucket_policies": BUCKET_OP,
        "lifetime_extension": LIFETIME_OP,
    }
    (read_input,) = (key for key, value in fixture["inputs"].items() if value is None)
    assert any(call[0] == inputs[read_input] for call in runner.calls)


def test_read_fixtures_cover_a_gap_a_pass_and_an_unknown_for_each_input() -> None:
    names = _read_fixtures()
    expected = {
        "ancestors": {"gap", "ok"},  # unreadable ancestors leave no identities to record: tested below
        "bucket_policy": {"gap", "ok", "unreadable"},
        "lifetime": {"gap", "ok", "unreadable"},
    }
    for prefix, kinds in expected.items():
        found = {name.removeprefix(f"read_{prefix}_") for name in names if name.startswith(f"read_{prefix}_")}
        assert found == kinds


def test_unreadable_ancestors_leave_every_identity_measure_unknown() -> None:
    runner = RecordedRunner()
    runner.fail(ANCESTORS_OP, "permission")
    adapter = _adapter(runner, ancestor_policies=None)
    snapshot = collect_snapshot(adapter, REPO, ("gs://acme-widget-live",))
    assert isinstance(snapshot.identities, Unknown)
    statuses = {
        result["id"]: result["status"]
        for result in evaluate_cloud(snapshot, _scenario("pinned_trust").parameters)
    }
    assert {statuses[measure] for measure in ("H-CL-01", "H-CL-03", "H-CL-05", "H-CL-06")} == {"UNKNOWN"}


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
    runner.fail("gcp-projects-get-ancestors-iam-policy", "permission")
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


def test_storage_capabilities_are_unknown_until_the_bucket_policy_is_known() -> None:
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


def test_lifetime_is_unknown_when_the_organization_policy_cannot_be_read() -> None:
    runner = RecordedRunner()
    runner.fail("gcp-org-policy-describe-lifetime-extension", "permission")
    adapter = _adapter(runner, lifetime_extension=None)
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


# ---- inputs the adapter reads itself -----------------------------------------

ANCESTORS_OP = "gcp-projects-get-ancestors-iam-policy"
BUCKET_OP = "gcp-storage-bucket-get-iam-policy"
LIFETIME_OP = "gcp-org-policy-describe-lifetime-extension"
LIFETIME_CONSTRAINT = "constraints/iam.allowServiceAccountCredentialLifetimeExtension"


def _called(runner: RecordedRunner, operation: str) -> list[dict[str, str]]:
    return [params for name, params in runner.calls if name == operation]


def test_ancestors_are_read_when_not_given() -> None:
    given = _adapter(RecordedRunner())
    read = _adapter(RecordedRunner(), ancestor_policies=None)
    assert _discovered(read) == _discovered(given)
    read_policies, given_policies = read._ancestors, given._ancestors
    assert read_policies is not None
    assert given_policies is not None
    # The project's own item is not an ancestor.
    org = "organizations/111111111111"
    assert list(read_policies) == list(given_policies) == [org]
    assert read_policies[org]["bindings"] == given_policies[org]["bindings"]


def test_ancestors_are_read_once_and_shared_with_audit_logging() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, ancestor_policies=None)
    _discovered(adapter)
    assert not isinstance(adapter.get_audit_logging(PUBLISHING), Unknown)
    assert len(_called(runner, ANCESTORS_OP)) == 1


def test_inherited_binding_from_a_read_ancestor_counts() -> None:
    runner = RecordedRunner()
    runner.result(ANCESTORS_OP)[1]["policy"]["bindings"].append(
        {"role": "roles/storage.objectAdmin", "members": [f"serviceAccount:{PUBLISH}"]}
    )
    adapter = _adapter(runner, ancestor_policies=None)
    _discovered(adapter)
    assert _protection(adapter).ci_can_delete_versions is True


@pytest.mark.parametrize(
    "response",
    [{"not": "a list"}, [{"id": "1", "type": "organization"}], [{"id": "1", "type": "folder", "policy": []}]],
)
def test_unparsable_ancestors_make_discovery_unknown(response: object) -> None:
    runner = RecordedRunner()
    runner.set(ANCESTORS_OP, response)
    result = _adapter(runner, ancestor_policies=None).discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert "organization and folder IAM policies" in result.reason
    assert "could not be parsed" in result.reason


def test_bucket_iam_is_read_per_target() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    assert _called(runner, BUCKET_OP) == []
    protection = _protection(adapter)
    assert protection.ci_can_delete_versions is False
    assert protection.ci_can_change_protection is False
    assert _called(runner, BUCKET_OP) == [{"gcs_bucket": "acme-widget-live"}]
    _protection(adapter)
    assert len(_called(runner, BUCKET_OP)) == 1


def test_a_read_bucket_policy_can_grant_delete() -> None:
    runner = RecordedRunner()
    runner.result(BUCKET_OP, gcs_bucket="acme-widget-live")["bindings"].append(
        {"role": "roles/storage.objectAdmin", "members": [f"serviceAccount:{PUBLISH}"]}
    )
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    assert _protection(adapter).ci_can_delete_versions is True


@pytest.mark.parametrize("kind", ["permission", "not_found", "refused"])
def test_unreadable_bucket_iam_is_unknown_naming_the_bucket(kind: str) -> None:
    runner = RecordedRunner()
    runner.fail(BUCKET_OP, kind, gcs_bucket="acme-widget-live")
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    protection = _protection(adapter)
    assert isinstance(protection.ci_can_delete_versions, Unknown)
    assert "bucket acme-widget-live" in protection.ci_can_delete_versions.reason


def test_unparsable_bucket_iam_is_unknown() -> None:
    runner = RecordedRunner()
    runner.set(BUCKET_OP, ["not", "a", "policy"], gcs_bucket="acme-widget-live")
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    assert isinstance(_protection(adapter).ci_can_change_protection, Unknown)


_LIFETIME_CASES = [
    pytest.param({"allowedValues": [PUBLISH]}, True, id="lists-the-account"),
    pytest.param({"allowedValues": [f"serviceAccount:{PUBLISH}"]}, True, id="prefixed-member"),
    pytest.param({"allValues": "ALLOW"}, True, id="all-values-allowed"),
    pytest.param({"allowedValues": [DEPLOYER]}, False, id="lists-another-account"),
    pytest.param({"allValues": "DENY"}, False, id="all-values-denied"),
    pytest.param({"allowedValues": [PUBLISH], "deniedValues": [PUBLISH]}, False, id="denied-wins"),
]


@pytest.mark.parametrize(("listing", "extended"), _LIFETIME_CASES)
def test_lifetime_extension_from_the_constraint(listing: dict[str, Any], extended: bool) -> None:
    runner = RecordedRunner()
    runner.set(LIFETIME_OP, {"constraint": LIFETIME_CONSTRAINT, "listPolicy": listing})
    adapter = _adapter(runner, lifetime_extension=None)
    limit = adapter.get_session_limit(_publish(adapter))
    assert not isinstance(limit, Unknown), limit
    assert limit.max_seconds == (43200 if extended else 3600)
    assert _called(runner, LIFETIME_OP) == [{}]


@pytest.mark.parametrize(
    "response",
    [{"constraint": LIFETIME_CONSTRAINT}, {"constraint": LIFETIME_CONSTRAINT, "restoreDefault": {}}],
)
def test_an_unset_constraint_defaults_to_no_extension(response: dict[str, Any]) -> None:
    runner = RecordedRunner()
    runner.set(LIFETIME_OP, response)
    adapter = _adapter(runner, lifetime_extension=None)
    limit = adapter.get_session_limit(_publish(adapter))
    assert not isinstance(limit, Unknown), limit
    assert limit.max_seconds == 3600


@pytest.mark.parametrize(
    "response",
    [
        {},
        [],
        "enforced",
        {"constraint": LIFETIME_CONSTRAINT, "booleanPolicy": {"enforced": True}},
        {
            "constraint": "constraints/iam.disableServiceAccountKeyCreation",
            "listPolicy": {"allValues": "ALLOW"},
        },
        {"constraint": LIFETIME_CONSTRAINT, "listPolicy": {}},
        {"constraint": LIFETIME_CONSTRAINT, "listPolicy": {"allowedValues": "x@y"}},
        {"constraint": LIFETIME_CONSTRAINT, "listPolicy": {"allValues": "MAYBE"}},
        {"constraint": LIFETIME_CONSTRAINT, "listPolicy": {"deniedValues": [DEPLOYER]}},
        {"name": "projects/p/policies/x", "spec": {"rules": [{"allowAll": True}]}},
    ],
)
def test_unrecognised_constraint_shapes_are_unknown(response: object) -> None:
    runner = RecordedRunner()
    runner.set(LIFETIME_OP, response)
    adapter = _adapter(runner, lifetime_extension=None)
    limit = adapter.get_session_limit(_publish(adapter))
    assert isinstance(limit, Unknown)
    assert LIFETIME_CONSTRAINT in limit.reason


@pytest.mark.parametrize("kind", ["permission", "not_found", "refused"])
def test_unreadable_constraint_is_unknown(kind: str) -> None:
    runner = RecordedRunner()
    runner.fail(LIFETIME_OP, kind)
    adapter = _adapter(runner, lifetime_extension=None)
    limit = adapter.get_session_limit(_publish(adapter))
    assert isinstance(limit, Unknown)
    assert PUBLISH in limit.reason


def test_the_constraint_is_read_once_for_every_account() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, lifetime_extension=None)
    for identity in _discovered(adapter):
        adapter.get_session_limit(identity)
    assert len(_called(runner, LIFETIME_OP)) == 1


def test_given_inputs_win() -> None:
    runner = RecordedRunner()
    runner.responses = {
        key: value
        for key, value in runner.responses.items()
        if key[0] not in (ANCESTORS_OP, BUCKET_OP, LIFETIME_OP)
    }
    adapter = _adapter(runner)
    identity = _publish(adapter)
    assert _protection(adapter).ci_can_delete_versions is False
    limit = adapter.get_session_limit(identity)
    assert not isinstance(limit, Unknown)
    assert limit.max_seconds == 3600
    assert not any(name in (ANCESTORS_OP, BUCKET_OP, LIFETIME_OP) for name, _ in runner.calls)


def test_a_replay_with_the_new_reads_unanswered_lists_them_as_missing() -> None:
    from repo_hardening.cloud.replay import ReplayRunner, SavedReads

    recorded = RecordedRunner()
    replay = ReplayRunner(SavedReads(provider="gcp", scope="acme-widget", reads={}), "gcp")
    new_reads = (BUCKET_OP, LIFETIME_OP)

    def runner(operation: str, params: Mapping[str, str]) -> object:
        if operation in new_reads:
            return replay(operation, params)
        if params.get("gcs_bucket") == "acme-widget-staging":
            raise gcp.GcpReadError("permission", "recorded permission")
        return recorded(operation, params)

    adapter = gcp.GcpAdapter("acme-widget", runner, ancestor_policies=recorded.inputs["ancestor_policies"])
    identity = _publish(adapter)
    adapter.get_session_limit(identity)
    adapter.get_storage_protection("gs://acme-widget-live")
    adapter.get_storage_protection("gs://acme-widget-staging")
    assert replay.missing == [
        (LIFETIME_OP, {}),
        (BUCKET_OP, {"gcs_bucket": "acme-widget-live"}),
        (BUCKET_OP, {"gcs_bucket": "acme-widget-staging"}),
    ]


# ---- permissions of read bucket policies -----------------------------------


def test_permissions_are_unknown_when_bucket_bindings_can_be_neither_passed_nor_read() -> None:
    adapter = _adapter(RecordedRunner(), bucket_policies=None)
    _discovered(adapter)
    permissions = adapter.get_permissions(_publish(adapter))
    assert not isinstance(permissions, Unknown)
    assert isinstance(permissions.grants, Unknown)
    assert isinstance(permissions.wildcard_write, Unknown)
    assert "bucket-level bindings" in permissions.grants.reason


def test_permissions_read_the_bucket_bindings_of_the_storage_targets() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, bucket_policies=None, storage_targets=("gs://acme-widget-live",))
    grants = _permissions(adapter, _publish(adapter)).grants
    assert not isinstance(grants, Unknown)
    assert any(grant.action_or_role == "roles/storage.objectCreator" for grant in grants)
    assert _called(runner, BUCKET_OP) == [{"gcs_bucket": "acme-widget-live"}]


def test_permissions_read_the_bucket_of_a_path_style_target() -> None:
    runner = RecordedRunner()
    runner.result(BUCKET_OP, gcs_bucket="acme-widget-live")["bindings"].append(
        {"role": "roles/storage.admin", "members": [f"serviceAccount:{PUBLISH}"]}
    )
    adapter = _adapter(
        runner,
        bucket_policies=None,
        storage_targets=("gs://acme-widget-live/releases/", "gs://acme-widget-live"),
    )
    permissions = _permissions(adapter, _publish(adapter))
    assert not isinstance(permissions.grants, Unknown)
    assert any(grant.action_or_role == "roles/storage.admin" for grant in permissions.grants)
    assert permissions.wildcard_write is True
    assert _called(runner, BUCKET_OP) == [{"gcs_bucket": "acme-widget-live"}]


def test_a_gs_target_without_a_bucket_makes_permissions_unknown() -> None:
    adapter = _adapter(RecordedRunner(), bucket_policies=None, storage_targets=("gs://",))
    permissions = _permissions(adapter, _publish(adapter))
    assert isinstance(permissions.grants, Unknown)
    assert "names no bucket" in permissions.grants.reason


@pytest.mark.parametrize(
    "item", [{"id": "1", "type": "team", "policy": {}}, {"id": "1", "policy": {}}, {"id": "1", "type": None}]
)
def test_an_ancestor_of_another_or_missing_type_is_unparsable(item: dict[str, Any]) -> None:
    runner = RecordedRunner()
    runner.set(ANCESTORS_OP, [item])
    result = _adapter(runner, ancestor_policies=None).discover_ci_identities(REPO)
    assert isinstance(result, Unknown)
    assert "could not be parsed" in result.reason


def test_an_unreadable_bucket_does_not_unknown_another_buckets_capabilities() -> None:
    runner = RecordedRunner()
    runner.fail(BUCKET_OP, "permission", gcs_bucket="acme-widget-other")
    runner.set(
        "gcp-storage-bucket-describe",
        runner.result("gcp-storage-bucket-describe", gcs_bucket="acme-widget-live"),
        gcs_bucket="acme-widget-other",
    )
    adapter = _adapter(runner, bucket_policies=None)
    _discovered(adapter)
    assert _protection(adapter).ci_can_delete_versions is False
    other = _protection(adapter, "gs://acme-widget-other")
    assert isinstance(other.ci_can_delete_versions, Unknown)
    assert "acme-widget-other" in other.ci_can_delete_versions.reason
    assert _protection(adapter).ci_can_change_protection is False


def test_ci_logging_permissions_do_not_depend_on_bucket_reads() -> None:
    runner = RecordedRunner()
    runner.fail(BUCKET_OP, "permission", gcs_bucket="acme-widget-live")
    adapter = _adapter(runner, bucket_policies=None, storage_targets=("gs://acme-widget-live",))
    _discovered(adapter)
    assert adapter._ci_logging_permissions() == ()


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


# ---- audit logging -----------------------------------------------------------

SINKS = "gcp-logging-sinks-list"
BUCKETS = "gcp-logging-buckets-list"
EXCLUSIONS = "gcp-logging-exclusions-list"
ANCESTORS = "gcp-projects-get-ancestors-iam-policy"
AUDIT_MEASURES = ("H-CL-13", "H-CL-14", "H-CL-15")
PUBLISHING = ("gs://acme-widget-live",)
THIS_PROJECT = frozenset({"acme-widget", "123456789012"})


def _audit(runner: RecordedRunner, targets: tuple[str, ...] = PUBLISHING) -> AuditLogging:
    adapter = _adapter(runner)
    adapter.discover_ci_identities(REPO)
    logging = adapter.get_audit_logging(targets)
    assert isinstance(logging, AuditLogging), logging
    return logging


def _audit_results(runner: RecordedRunner) -> dict[str, dict[str, str]]:
    snapshot = collect_snapshot(_adapter(runner), REPO, PUBLISHING)
    return {measure: evaluate_measure(measure, snapshot) for measure in AUDIT_MEASURES}


def _audit_statuses(runner: RecordedRunner) -> dict[str, str]:
    return {measure: result["status"] for measure, result in _audit_results(runner).items()}


def _project_audit_configs(runner: RecordedRunner) -> list[dict[str, Any]]:
    return runner.result(ANCESTORS)[0]["policy"]["auditConfigs"]


def test_gcp_audit_logging_pass() -> None:
    runner = RecordedRunner()
    assert _audit(runner) == _scenario("pinned_trust").snapshot.audit_logging
    assert _audit_statuses(RecordedRunner()) == dict.fromkeys(AUDIT_MEASURES, "PASS")
    assert {operation for operation, _ in runner.calls} >= {SINKS, BUCKETS, EXCLUSIONS, ANCESTORS}


def test_gcp_required_bucket_counts_for_hcl13() -> None:
    # No sink of the project's own routes the admin logs: the _Required sink does.
    runner = RecordedRunner()
    logging = _audit(runner)
    assert logging.management_all_regions is True
    assert logging.log_validation is None
    assert _audit_statuses(runner)["H-CL-13"] == "PASS"

    # The _Required bucket's fixed 400 days bound the combined retention.
    runner.result(BUCKETS)[2]["retentionDays"] = 3650
    assert _audit(runner).retention_days == 400

    # Legacy project exclusions apply only to _Default, never to _Required.
    runner = RecordedRunner()
    drop_admin = {
        "name": "drop-admin",
        "filter": 'logName:"cloudaudit.googleapis.com%2Factivity"',
        "disabled": False,
    }
    runner.set(EXCLUSIONS, [drop_admin])
    assert _audit(runner).management_all_regions is True
    assert _audit_statuses(runner)["H-CL-13"] == "PASS"

    # An exclusion on the _Required sink itself that names the Admin Activity log drops it.
    runner = RecordedRunner()
    runner.result(SINKS)[1]["exclusions"] = [drop_admin]
    assert _audit(runner).management_all_regions is False
    result = _audit_results(runner)["H-CL-13"]
    assert result["status"] == "GAP"
    assert "not logged in every region" in result["evidence"]

    # A disabled exclusion drops nothing.
    runner.result(SINKS)[1]["exclusions"] = [{**drop_admin, "disabled": True}]
    assert _audit(runner).management_all_regions is True

    # A sink list without _Required is not proof of anything.
    runner = RecordedRunner()
    runner.set(SINKS, [sink for sink in runner.result(SINKS) if sink["name"] != "_Required"])
    assert isinstance(_audit(runner).management_all_regions, Unknown)
    assert _audit_statuses(runner)["H-CL-13"] == "UNKNOWN"


def test_gcp_inherited_audit_config_counts() -> None:
    # Cloud KMS Data Access logging is set only on the organization.
    logging = _audit(RecordedRunner())
    assert logging.secret_and_key_reads_logged is True
    assert logging.secret_and_key_writes_logged is True

    runner = RecordedRunner()
    runner.result(ANCESTORS)[1]["policy"]["auditConfigs"] = []
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is False
    assert logging.secret_and_key_writes_logged is False
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"

    # allServices on an ancestor counts for every service.
    runner.result(ANCESTORS)[1]["policy"]["auditConfigs"] = [
        {"service": "allServices", "auditLogConfigs": [{"logType": "DATA_READ"}, {"logType": "DATA_WRITE"}]}
    ]
    runner.result(ANCESTORS)[0]["policy"]["auditConfigs"] = []
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is True
    assert logging.publishing_writes_logged is True


def test_gcp_secret_manager_data_read_off_gaps_hcl14() -> None:
    runner = RecordedRunner("audit_data_access_off")
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is False
    assert logging.secret_and_key_writes_logged is True
    result = _audit_results(runner)["H-CL-14"]
    assert result["status"] == "GAP"
    assert "reads of secrets and keys are not logged" in result["evidence"]


def test_gcp_storage_data_write_off_gaps_publishing() -> None:
    runner = RecordedRunner()
    _project_audit_configs(runner).pop()
    assert _audit(runner).publishing_writes_logged is False
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"


def test_gcp_ci_exempted_member_gaps_hcl14() -> None:
    runner = RecordedRunner("audit_ci_exempted")
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is False
    assert logging.secret_and_key_writes_logged is True
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"

    # A human exempted from the logs is not a CI identity.
    runner = RecordedRunner("audit_ci_exempted")
    log_config = runner.result(ANCESTORS)[1]["policy"]["auditConfigs"][0]["auditLogConfigs"][0]
    log_config["exemptedMembers"] = ["user:oncall@example.org"]
    assert _audit(runner).secret_and_key_reads_logged is True

    # A group may hold the CI service account, and its members are not readable.
    log_config["exemptedMembers"] = ["group:release-bots@example.org"]
    assert isinstance(_audit(runner).secret_and_key_reads_logged, Unknown)
    assert _audit_statuses(runner)["H-CL-14"] == "UNKNOWN"


def test_gcp_unlocked_bucket_without_ancestors_gaps_hcl15() -> None:
    runner = RecordedRunner("audit_bucket_not_locked")
    logging = _audit(runner)
    assert logging.destination_immutable is False
    assert logging.retention_locked is False
    assert logging.owner_outside_scope is None
    statuses = _audit_statuses(runner)
    assert statuses == {"H-CL-13": "PASS", "H-CL-14": "PASS", "H-CL-15": "GAP"}


def test_gcp_ancestor_aggregated_sink_possible_is_unknown_naming_the_ancestor() -> None:
    runner = RecordedRunner("audit_ancestor_sink_possible")
    logging = _audit(runner)
    assert isinstance(logging.destination_immutable, Unknown)
    assert "organizations/111111111111" in logging.destination_immutable.reason
    assert "a locked log bucket fed by a project sink" in logging.destination_immutable.reason
    assert logging.owner_outside_scope is None
    results = _audit_results(runner)
    assert results["H-CL-13"]["status"] == "PASS"
    assert results["H-CL-14"]["status"] == "PASS"
    assert results["H-CL-15"]["status"] == "UNKNOWN"
    assert "organizations/111111111111" in results["H-CL-15"]["evidence"]

    # A CI permission acting inside the project still fails H-CL-15.
    runner.set(
        "gcp-project-get-iam-policy",
        {
            "bindings": [
                {"role": "roles/logging.configWriter", "members": [f"serviceAccount:{PUBLISH}"]},
            ]
        },
    )
    assert _audit_results(runner)["H-CL-15"]["status"] == "GAP"


def test_gcp_set_iam_policy_fails_hcl15() -> None:
    runner = RecordedRunner("audit_set_iam_policy")
    logging = _audit(runner)
    assert logging.ci_disabling_permissions == ("resourcemanager.projects.setIamPolicy",)
    result = _audit_results(runner)["H-CL-15"]
    assert result["status"] == "GAP"
    assert "resourcemanager.projects.setIamPolicy" in result["evidence"]


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (
            "roles/owner",
            ("logging.sinks.*", "logging.buckets.*", "logging.exclusions.*", gcp._SET_IAM_POLICY),
        ),
        ("roles/editor", ("logging.sinks.*", "logging.buckets.*", "logging.exclusions.*")),
        ("roles/logging.admin", ("logging.sinks.*", "logging.buckets.*", "logging.exclusions.*")),
        ("roles/logging.configWriter", ("logging.sinks.*", "logging.buckets.*", "logging.exclusions.*")),
        ("roles/iam.securityAdmin", (gcp._SET_IAM_POLICY,)),
        ("roles/logging.viewer", ()),
        ("roles/storage.objectAdmin", ()),
        ("roles/artifactregistry.writer", ()),
    ],
)
def test_gcp_logging_roles_expand_to_disabling_permissions(role: str, expected: tuple[str, ...]) -> None:
    runner = RecordedRunner()
    runner.set(
        "gcp-project-get-iam-policy", {"bindings": [{"role": role, "members": [f"serviceAccount:{PUBLISH}"]}]}
    )
    assert _audit(runner).ci_disabling_permissions == expected


def test_gcp_logging_role_on_an_ancestor_counts_and_custom_role_is_unknown() -> None:
    runner = RecordedRunner()
    policy = {"bindings": [{"role": "roles/logging.admin", "members": [f"serviceAccount:{PUBLISH}"]}]}
    adapter = _adapter(runner, ancestor_policies={"folders/222": policy})
    adapter.discover_ci_identities(REPO)
    logging = adapter.get_audit_logging(PUBLISHING)
    assert isinstance(logging, AuditLogging)
    assert logging.ci_disabling_permissions == (
        "logging.sinks.*",
        "logging.buckets.*",
        "logging.exclusions.*",
    )

    runner = RecordedRunner()
    runner.set(
        "gcp-project-get-iam-policy",
        {
            "bindings": [
                {"role": "projects/acme-widget/roles/logTamer", "members": [f"serviceAccount:{PUBLISH}"]}
            ]
        },
    )
    permissions = _audit(runner).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert "projects/acme-widget/roles/logTamer" in permissions.reason
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"


@pytest.mark.parametrize(
    "role",
    [
        "roles/resourcemanager.folderAdmin",
        "roles/made.upAdmin",
        # Project-wide, these let CI act as another service account, whose roles are not judged.
        "roles/iam.serviceAccountTokenCreator",
        "roles/iam.serviceAccountUser",
    ],
)
def test_gcp_unlisted_predefined_role_is_unknown(role: str) -> None:
    runner = RecordedRunner()
    bindings = runner.result("gcp-project-get-iam-policy")["bindings"]
    bindings.append({"role": role, "members": [f"serviceAccount:{PUBLISH}"]})
    permissions = _audit(runner).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert role in permissions.reason
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"

    # A role known to disable the logging still decides.
    bindings.append({"role": "roles/logging.admin", "members": [f"serviceAccount:{PUBLISH}"]})
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


def test_gcp_key_only_service_account_does_not_pass_hcl15() -> None:
    runner = RecordedRunner()
    runner.set("gcp-wif-pools-list", [])
    for (operation, _), response in runner.responses.items():
        if operation == "gcp-service-account-get-iam-policy":
            response["result"] = {"etag": "x", "version": 1}
    runner.result("gcp-project-get-iam-policy")["bindings"].append(
        {"role": "roles/owner", "members": [f"serviceAccount:{PUBLISH}"]}
    )
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"

    # An exempted member may be the CI identity nobody discovered.
    assert _audit_statuses(runner)["H-CL-14"] == "PASS"
    config = runner.result(ANCESTORS)[0]["policy"]["auditConfigs"][0]
    for log_config in config["auditLogConfigs"]:
        log_config["exemptedMembers"] = [f"serviceAccount:{PUBLISH}"]
    assert _audit_statuses(runner)["H-CL-14"] == "UNKNOWN"


def test_gcp_storage_capability_is_unknown_for_successful_empty_discovery() -> None:
    runner = RecordedRunner()
    runner.set("gcp-service-accounts-list", [])
    adapter = _adapter(runner)
    assert adapter.discover_ci_identities(REPO) == ()
    protection = _protection(adapter)
    assert protection.ci_can_delete_versions == Unknown("no CI identities were discovered")
    assert protection.ci_can_change_protection == Unknown("no CI identities were discovered")


def test_configured_gcp_identity_missing_from_discovery_does_not_pass_hcl15() -> None:
    def result(name: str) -> dict[str, str]:
        adapter = _adapter(RecordedRunner(), ci_identities=(name,))
        return evaluate_measure("H-CL-15", collect_snapshot(adapter, REPO, PUBLISHING))

    assert result(PUBLISH)["status"] == result("publish")["status"] == "PASS"
    outcome = result("release@acme-widget.iam.gserviceaccount.com")
    assert outcome["status"] == "UNKNOWN"
    assert "release@acme-widget" in outcome["evidence"]


@pytest.mark.parametrize(
    "query",
    ['logName:"acme-widget"', 'logName:"projects/acme-wid"', 'logName:"DATA_ACCESS"', 'logName:"projects/9"'],
)
def test_gcp_substring_exclusion_on_every_sink_does_not_pass(query: str) -> None:
    runner = RecordedRunner()
    for sink in runner.result(SINKS):
        if sink["name"] != "_Required":
            sink["exclusions"] = [{"name": "x", "filter": query}]
    statuses = _audit_statuses(runner)
    assert statuses["H-CL-14"] != "PASS"
    assert statuses["H-CL-15"] != "PASS"


def test_gcp_sink_to_other_project_defers_only_the_destination() -> None:
    runner = RecordedRunner("audit_sink_other_project")
    logging = _audit(runner)
    # The project's own facts stay decidable: only the destination defers to the other project.
    assert logging.owner_outside_scope is None
    for fact in (logging.destination_immutable, logging.retention_locked, logging.retention_days):
        assert isinstance(fact, Unknown)
        assert "projects/acme-security" in fact.reason
    results = _audit_results(runner)
    assert results["H-CL-13"]["status"] == "PASS"
    assert results["H-CL-14"]["status"] == "PASS"
    assert results["H-CL-15"]["status"] == "UNKNOWN"
    assert "projects/acme-security" in results["H-CL-15"]["evidence"]

    # H-CL-14 is still decided locally: Data Access off is a GAP.
    runner = RecordedRunner("audit_sink_other_project")
    runner.set(ANCESTORS, RecordedRunner("audit_data_access_off").result(ANCESTORS))
    assert _audit_statuses(runner)["H-CL-14"] == "GAP"

    # In-scope CI permissions still fail H-CL-15.
    runner = RecordedRunner("audit_sink_other_project")
    runner.set(
        "gcp-project-get-iam-policy",
        {"bindings": [{"role": "roles/logging.configWriter", "members": [f"serviceAccount:{PUBLISH}"]}]},
    )
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"

    # A locked local copy makes the other project's copy irrelevant.
    runner = RecordedRunner("audit_sink_other_project")
    baseline = RecordedRunner()
    runner.set(SINKS, [*runner.result(SINKS), baseline.result(SINKS)[2]])
    runner.set(BUCKETS, baseline.result(BUCKETS))
    logging = _audit(runner)
    assert logging.owner_outside_scope is None
    assert logging.destination_immutable is True


def test_gcp_only_a_bigquery_destination_is_known_to_have_no_lock() -> None:
    runner = RecordedRunner("audit_bucket_not_locked")
    runner.result(SINKS)[2]["destination"] = "bigquery.googleapis.com/projects/acme-widget/datasets/audit"
    logging = _audit(runner)
    assert logging.destination_immutable is False
    assert isinstance(logging.retention_days, Unknown)
    assert "BigQuery" in logging.retention_days.reason

    # The host has to lead the destination: anywhere else it says nothing about the lock.
    runner = RecordedRunner("audit_bucket_not_locked")
    runner.result(SINKS)[2]["destination"] = "storage.googleapis.com/bigquery.googleapis.com/audit"
    assert isinstance(_audit(runner).destination_immutable, Unknown)


def test_destination_naming_this_project_by_number_is_this_project() -> None:
    runner = RecordedRunner()
    runner.result(SINKS)[2]["destination"] = (
        "logging.googleapis.com/projects/123456789012/locations/global/buckets/audit-locked"
    )
    logging = _audit(runner)
    assert logging.destination_immutable is True
    assert logging.retention_days == 365

    # A number the adapter does not know is never credited, and never named as another owner.
    runner = RecordedRunner("audit_bucket_not_locked")
    runner.result(SINKS)[2]["destination"] = (
        "logging.googleapis.com/projects/999999999999/locations/global/buckets/audit-locked"
    )
    logging = _audit(runner)
    assert isinstance(logging.destination_immutable, Unknown)
    assert "is not listed" in logging.destination_immutable.reason
    assert "routed to" not in logging.destination_immutable.reason


def test_gcp_truncated_sink_list_is_unknown() -> None:
    runner = RecordedRunner("audit_truncated")
    logging = _adapter(runner).get_audit_logging(PUBLISHING)
    assert isinstance(logging, Unknown)
    assert "paginated" in logging.reason
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "UNKNOWN")


@pytest.mark.parametrize(
    ("operation", "result"),
    [
        (SINKS, [{"name": "_Required"}]),
        (SINKS, {"sinks": []}),
        (BUCKETS, [{"retentionDays": 30}]),
        (EXCLUSIONS, [{"name": "no-filter"}]),
        (ANCESTORS, [{"id": "111111111111", "type": "organization", "policy": {"bindings": []}}]),
        (ANCESTORS, [{"id": "acme-widget", "type": "project", "policy": {"auditConfigs": {}}}]),
    ],
)
def test_malformed_audit_reads_make_the_record_unknown(operation: str, result: object) -> None:
    runner = RecordedRunner()
    runner.set(operation, result)
    logging = _adapter(runner).get_audit_logging(PUBLISHING)
    assert logging == Unknown(f"{operation} output could not be parsed")


def test_denied_audit_reads_are_field_unknown() -> None:
    runner = RecordedRunner()
    runner.fail(ANCESTORS, "permission")
    logging = _audit(runner)
    assert logging.management_all_regions is True
    assert logging.destination_immutable is True
    assert logging.secret_and_key_reads_logged == Unknown(f"{ANCESTORS}: permission denied")
    assert _audit_statuses(runner) == {"H-CL-13": "PASS", "H-CL-14": "UNKNOWN", "H-CL-15": "PASS"}

    runner = RecordedRunner()
    runner.fail(BUCKETS, "permission")
    logging = _audit(runner)
    assert logging.management_all_regions == Unknown(f"{BUCKETS}: permission denied")
    assert isinstance(logging.destination_immutable, Unknown)
    assert isinstance(logging.secret_and_key_reads_logged, Unknown)
    assert _audit_statuses(runner) == dict.fromkeys(AUDIT_MEASURES, "UNKNOWN")


def test_data_access_excluded_from_every_sink_is_not_routed() -> None:
    runner = RecordedRunner("audit_bucket_not_locked")
    sinks = runner.result(SINKS)
    sinks[2]["exclusions"] = [
        {"name": "no-data", "filter": 'LOG_ID("cloudaudit.googleapis.com/data_access")'}
    ]
    runner.set(
        EXCLUSIONS, [{"name": "legacy", "filter": 'logName:"cloudaudit.googleapis.com%2Fdata_access"'}]
    )
    logging = _audit(runner)
    assert logging.secret_and_key_reads_logged is False
    assert logging.destination_immutable is False
    assert isinstance(logging.retention_days, Unknown)


def test_a_disabled_sink_routes_nothing() -> None:
    runner = RecordedRunner()
    runner.result(SINKS)[2]["disabled"] = True
    logging = _audit(runner)
    # The organization may still route the logs to a locked bucket.
    assert isinstance(logging.destination_immutable, Unknown)
    assert logging.secret_and_key_reads_logged is True


def test_non_gcs_publishing_target_is_unknown_and_blank_ones_are_ignored() -> None:
    assert _audit(RecordedRunner(), ("gs://acme-widget-live", " ")).publishing_writes_logged is True
    publishing = _audit(RecordedRunner(), ("s3://acme-widget-live",)).publishing_writes_logged
    assert isinstance(publishing, Unknown)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", True),
        ('LOG_ID("cloudaudit.googleapis.com/data_access")', True),
        (
            'LOG_ID("cloudaudit.googleapis.com/activity") OR LOG_ID("cloudaudit.googleapis.com/data_access")',
            True,
        ),
        ('logName="projects/acme-widget/logs/cloudaudit.googleapis.com%2Fdata_access"', True),
        ('logName:"cloudaudit.googleapis.com"', True),
        (
            'NOT LOG_ID("cloudaudit.googleapis.com/activity") AND NOT LOG_ID("cloudaudit.googleapis.com/system_event")',
            True,
        ),
        ('LOG_ID("cloudaudit.googleapis.com/activity")', False),
        ('NOT LOG_ID("cloudaudit.googleapis.com/data_access")', False),
        ('-logName:"data_access"', False),
        ('resource.type="gcs_bucket"', None),
        ('LOG_ID("cloudaudit.googleapis.com/data_access") AND severity>=ERROR', None),
        ('LOG_ID("a") OR NOT LOG_ID("b")', None),
        # Another project's log selects nothing here; an unknown project number may be this project.
        ('logName="projects/acme-security/logs/cloudaudit.googleapis.com%2Fdata_access"', False),
        ('logName="projects/123456789012/logs/cloudaudit.googleapis.com%2Fdata_access"', True),
        ('logName="projects/999999999999/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('logName:"acme-widget"', True),
        ('logName:"projects/acme-wid"', True),
        ('logName:"DATA_ACCESS"', True),
        ('logName:"googleapis.com%2fdata"', True),
        ('logName="projects/ACME-widget/logs/cloudaudit.googleapis.com%2FData_Access"', True),
        ('LOG_ID("cloudaudit.googleapis.com/DATA_access")', True),
        ('logName:"stdout"', False),
        ('logName:"acme-security"', False),
        # logName holds the URL-encoded log ID, and the project may be named by a number.
        ('logName:"cloudaudit.googleapis.com/data_access"', None),
        ('LOG_ID("cloudaudit.googleapis.com%2Fdata_access")', None),
        ('logName:"123456789012"', None),
        ('logName:"projects/99"', None),
        ('logName:"999999999999/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        # An exact comparison needs the whole name, and an escape is not evaluated.
        ('logName="/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('logName="folders/222/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('logName="cloudaudit.googleapis.com%2Fdata_access"', False),
        ('logName:"data\\x5Faccess"', None),
    ],
)
def test_sink_filters_that_select_data_access_logs(query: str, expected: bool | None) -> None:
    result = gcp._admits_data_access(query, THIS_PROJECT)
    if expected is None:
        assert isinstance(result, Unknown)
    else:
        assert result is expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ('LOG_ID("cloudaudit.googleapis.com/data_access")', True),
        ('logName:"cloudaudit.googleapis.com"', True),
        ('LOG_ID("cloudaudit.googleapis.com/activity")', False),
        ('LOG_ID("stdout") OR LOG_ID("stderr")', False),
        ('LOG_ID("stdout") AND NOT LOG_ID("cloudaudit.googleapis.com/data_access")', False),
        ('logName="projects/acme-security/logs/cloudaudit.googleapis.com%2Fdata_access"', False),
        # Narrowed by other conditions, it drops only some of them: not decided either way.
        ('LOG_ID("cloudaudit.googleapis.com/data_access") AND resource.type="gcs_bucket"', None),
        ('logName="projects/999999999999/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('resource.type="k8s_container"', None),
        ("severity<WARNING", None),
        ('logName:"acme-widget"', True),
        ('logName:"projects/acme-wid"', True),
        ('logName:"DATA_ACCESS"', True),
        ('logName:"googleapis.com%2fdata"', True),
        ('logName="projects/ACME-widget/logs/cloudaudit.googleapis.com%2FData_Access"', True),
        ('LOG_ID("cloudaudit.googleapis.com/DATA_access")', True),
        ('logName:"stdout"', False),
        ('logName:"acme-security"', False),
        # logName holds the URL-encoded log ID, and the project may be named by a number.
        ('logName:"cloudaudit.googleapis.com/data_access"', None),
        ('LOG_ID("cloudaudit.googleapis.com%2Fdata_access")', None),
        ('logName:"123456789012"', None),
        ('logName:"projects/99"', None),
        ('logName:"999999999999/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        # An exact comparison needs the whole name, and an escape is not evaluated.
        ('logName="/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('logName="folders/222/logs/cloudaudit.googleapis.com%2Fdata_access"', None),
        ('logName="cloudaudit.googleapis.com%2Fdata_access"', False),
        ('logName:"data\\x5Faccess"', None),
    ],
)
def test_exclusion_filters_that_drop_data_access_logs(query: str, expected: bool | None) -> None:
    result = gcp._exclusion_drops_data_access(query, THIS_PROJECT)
    if expected is None:
        assert isinstance(result, Unknown)
    else:
        assert result is expected


# ---- what CI holds indirectly -------------------------------------------------

PROJECT_POLICY = "gcp-project-get-iam-policy"
ACCOUNT_POLICY = "gcp-service-account-get-iam-policy"
BUILDER = "builder@acme-widget.iam.gserviceaccount.com"
REPO_SET = f"principalSet://iam.googleapis.com/{POOL}/attribute.repository/{REPO}"
CENTRAL = "principalSet://iam.googleapis.com/projects/999/locations/global/workloadIdentityPools/central"
RESOURCE_SETS = "principalSet://cloudresourcemanager.googleapis.com"
LOG_WRITES = ("logging.sinks.*", "logging.buckets.*", "logging.exclusions.*")


def _bind(runner: RecordedRunner, role: str, member: str, account: str | None = None) -> None:
    policy = (
        runner.result(PROJECT_POLICY)
        if account is None
        else runner.result(ACCOUNT_POLICY, service_account=account)
    )
    policy["bindings"].append({"role": role, "members": [member]})


def _add_account(runner: RecordedRunner, email: str) -> None:
    runner.result("gcp-service-accounts-list").append({"email": email, "uniqueId": "9"})
    runner.set(ACCOUNT_POLICY, {"bindings": []}, service_account=email)
    runner.set("gcp-service-account-keys-list", [], service_account=email)


@pytest.mark.parametrize(
    ("acting", "held", "expected"),
    [
        ("roles/iam.serviceAccountTokenCreator", "roles/logging.admin", "GAP"),
        ("roles/iam.workloadIdentityUser", "roles/logging.admin", "GAP"),
        ("roles/iam.serviceAccountKeyAdmin", "roles/logging.admin", "GAP"),
        ("roles/iam.serviceAccountAdmin", "roles/iam.securityAdmin", "GAP"),
        # Attaching the account needs a second permission; a custom role is not readable.
        ("roles/iam.serviceAccountUser", "roles/logging.admin", "UNKNOWN"),
        ("projects/acme-widget/roles/actor", "roles/logging.admin", "UNKNOWN"),
        ("roles/iam.serviceAccountTokenCreator", "projects/acme-widget/roles/x", "UNKNOWN"),
        # A runtime account with an ordinary role is what a deploy uses, and a view reaches nothing.
        ("roles/iam.serviceAccountTokenCreator", "roles/secretmanager.secretAccessor", "PASS"),
        ("roles/iam.serviceAccountUser", "roles/secretmanager.secretAccessor", "PASS"),
        ("roles/iam.serviceAccountViewer", "roles/logging.admin", "PASS"),
    ],
)
def test_gcp_account_ci_can_act_as_is_judged_by_its_roles(acting: str, held: str, expected: str) -> None:
    runner = RecordedRunner()
    _bind(runner, acting, f"serviceAccount:{PUBLISH}", DEPLOYER)
    _bind(runner, held, f"serviceAccount:{DEPLOYER}")
    assert _audit_statuses(runner)["H-CL-15"] == expected


def test_gcp_impersonation_is_followed_through_accounts_and_circles() -> None:
    def runner(first: str) -> RecordedRunner:
        recorded = RecordedRunner()
        _add_account(recorded, BUILDER)
        _bind(recorded, first, f"serviceAccount:{PUBLISH}", DEPLOYER)
        _bind(recorded, "roles/iam.serviceAccountTokenCreator", f"serviceAccount:{DEPLOYER}", BUILDER)
        _bind(recorded, "roles/iam.serviceAccountTokenCreator", f"serviceAccount:{BUILDER}", DEPLOYER)
        return recorded

    assert _audit_statuses(runner("roles/iam.serviceAccountTokenCreator"))["H-CL-15"] == "PASS"
    for first, expected in (
        ("roles/iam.serviceAccountTokenCreator", "GAP"),
        ("roles/iam.serviceAccountUser", "UNKNOWN"),
    ):
        recorded = runner(first)
        _bind(recorded, "roles/logging.admin", f"serviceAccount:{BUILDER}")
        result = _audit_results(recorded)["H-CL-15"]
        assert result["status"] == expected
    recorded = runner("roles/iam.serviceAccountTokenCreator")
    _bind(recorded, "roles/logging.admin", f"serviceAccount:{BUILDER}")
    assert _audit(recorded).ci_disabling_permissions == (*LOG_WRITES, f"acting as {BUILDER}")


def test_gcp_token_creator_on_the_project_reaches_every_account() -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.serviceAccountTokenCreator", f"serviceAccount:{PUBLISH}")
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"
    _bind(runner, "roles/logging.admin", f"serviceAccount:{DEPLOYER}")
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


@pytest.mark.parametrize(
    ("role", "expected"),
    [("projects/acme-widget/roles/logEditor", "UNKNOWN"), ("roles/owner", "GAP")],
)
def test_gcp_role_granted_to_the_pool_itself_counts(role: str, expected: str) -> None:
    runner = RecordedRunner()
    _bind(runner, role, REPO_SET)
    assert _audit_statuses(runner)["H-CL-15"] == expected
    adapter = _adapter(runner)
    permissions = _permissions(adapter, _publish(adapter))
    assert permissions.wildcard_write is not False


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (f"{CENTRAL}/attribute.repository/{REPO}", "GAP"),
        (f"{CENTRAL}/attribute.repository_owner/acme", "GAP"),
        (f"{CENTRAL}/*", "UNKNOWN"),
        (f"{CENTRAL}/attribute.repository_id/700000001", "GAP"),
        (f"{CENTRAL}/attribute.repository_id/700000002", "PASS"),
        (f"{CENTRAL}/attribute.repository/other/project", "PASS"),
        (f"{CENTRAL.replace('central', 'acme.svc.id.goog')}/namespace/web", "PASS"),
        # Not in the project's list of pools, so deleted.
        (f"principalSet://iam.googleapis.com/{POOL}-old/attribute.repository/{REPO}", "PASS"),
    ],
)
def test_gcp_pool_of_another_project_may_be_ci(member: str, expected: str) -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.workloadIdentityUser", member, DEPLOYER)
    # An account that cannot change the logging leaves the measure alone.
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"
    _bind(runner, "roles/logging.admin", f"serviceAccount:{DEPLOYER}")
    assert _audit_statuses(runner)["H-CL-15"] == expected


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (f"{RESOURCE_SETS}/projects/123456789012/type/ServiceAccount", "GAP"),
        (f"{RESOURCE_SETS}/organizations/111111111111/type/ServiceAccount", "GAP"),
        ("principalSet://iam.googleapis.com/projects/123456789012/type/ServiceAccount", "GAP"),
        ("allUsers", "GAP"),
        ("allAuthenticatedUsers", "GAP"),
        ("domain:example.org", "UNKNOWN"),
        ("principalSet://iam.googleapis.com/something/new", "UNKNOWN"),
        (f"{RESOURCE_SETS}/projects/999/type/ServiceAccount", "PASS"),
        (f"{RESOURCE_SETS}/folders/999/type/ServiceAccount", "PASS"),
        (f"{RESOURCE_SETS}/projects/123456789012/type/ServiceAgent", "PASS"),
        ("principalSet://iam.googleapis.com/locations/global/workforcePools/staff/group/ops", "PASS"),
        ("user:owner@example.org", "PASS"),
    ],
)
def test_gcp_members_that_include_every_service_account(member: str, expected: str) -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/logging.admin", member)
    assert _audit_statuses(runner)["H-CL-15"] == expected
    # The same member may be let in to an account that holds the role.
    runner = RecordedRunner()
    _bind(runner, "roles/iam.serviceAccountTokenCreator", member, DEPLOYER)
    _bind(runner, "roles/logging.admin", f"serviceAccount:{DEPLOYER}")
    assert _audit_statuses(runner)["H-CL-15"] == expected


def test_gcp_default_domain_grants_of_an_organization_change_nothing() -> None:
    runner = RecordedRunner()
    for role in ("roles/resourcemanager.projectCreator", "roles/billing.creator", "roles/viewer"):
        _bind(runner, role, "domain:example.org")
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"
    adapter = _adapter(runner)
    assert _permissions(adapter, _publish(adapter)).wildcard_write is False


@pytest.mark.parametrize(
    ("role", "member", "expected"),
    [
        ("roles/storage.admin", REPO_SET, True),
        ("roles/storage.admin", f"{RESOURCE_SETS}/projects/123456789012/type/ServiceAccount", True),
        ("roles/storage.admin", f"serviceAccount:{DEPLOYER}", True),
        ("roles/storage.admin", f"{CENTRAL}/*", None),
        ("projects/acme-widget/roles/bucketTamer", REPO_SET, None),
        ("roles/storage.objectCreator", REPO_SET, False),
        (
            "roles/storage.admin",
            f"principalSet://iam.googleapis.com/{POOL}/attribute.repository/other/project",
            False,
        ),
    ],
)
def test_gcp_storage_capability_counts_every_way_in(role: str, member: str, expected: bool | None) -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.serviceAccountTokenCreator", f"serviceAccount:{PUBLISH}", DEPLOYER)
    buckets = copy.deepcopy(runner.inputs["bucket_policies"])
    buckets["acme-widget-live"]["bindings"].append({"role": role, "members": [member]})
    adapter = _adapter(runner, bucket_policies=buckets)
    _discovered(adapter)
    protection = _protection(adapter)
    for capability in (protection.ci_can_delete_versions, protection.ci_can_change_protection):
        if expected is None:
            assert isinstance(capability, Unknown)
        else:
            assert capability is expected


def test_gcp_storage_capability_is_not_false_when_ci_can_grant_itself_roles() -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.securityAdmin", f"serviceAccount:{PUBLISH}")
    adapter = _adapter(runner)
    _discovered(adapter)
    assert isinstance(_protection(adapter).ci_can_delete_versions, Unknown)


def test_configured_gcp_identity_of_an_audited_project_is_left_to_its_own_run() -> None:
    def left_out(**kwargs: Any) -> tuple[str, ...]:
        name = "release@acme-other.iam.gserviceaccount.com"
        adapter = _adapter(RecordedRunner(), ci_identities=(name,), **kwargs)
        _discovered(adapter)
        return tuple(adapter.undiscovered_identities())

    assert left_out() == ("release@acme-other.iam.gserviceaccount.com",)
    assert left_out(audited_projects=("acme-widget", "acme-other")) == ()


def test_configured_gcp_identity_with_a_key_does_not_pass_hcl01() -> None:
    runner = RecordedRunner()
    runner.set("gcp-service-account-keys-list", [{"name": "x/keys/abc"}], service_account=DEPLOYER)
    snapshot = collect_snapshot(_adapter(runner, ci_identities=(DEPLOYER,)), REPO, PUBLISHING)
    result = evaluate_measure("H-CL-01", snapshot)
    assert result["status"] == "UNKNOWN"
    assert DEPLOYER in result["evidence"]


@pytest.mark.parametrize(
    ("role", "member", "held", "expected"),
    [
        ("roles/iam.serviceAccountAdmin", None, "roles/logging.admin", "GAP"),
        ("roles/iam.securityAdmin", None, "roles/logging.admin", "GAP"),
        ("projects/acme-widget/roles/enabler", None, "roles/logging.admin", "UNKNOWN"),
        ("roles/editor", None, "roles/logging.admin", "GAP"),
        ("roles/iam.admin", None, "roles/logging.admin", "GAP"),
        ("roles/iam.editor", None, "roles/logging.admin", "GAP"),
        ("roles/admin", None, "roles/logging.admin", "GAP"),
        ("roles/writer", None, "roles/logging.admin", "GAP"),
        ("roles/iam.devOps", None, "roles/logging.admin", "GAP"),
        ("roles/earthengine.appsPublisher", None, "roles/logging.admin", "GAP"),
        # A role the audit does not know may enable it.
        ("roles/something.new", None, "roles/logging.admin", "UNKNOWN"),
        ("roles/something.new", None, "roles/viewer", "PASS"),
        ("roles/iam.serviceAccountViewer", None, "roles/logging.admin", "PASS"),
        ("roles/iam.serviceAccountAdmin", "group:ops@example.org", "roles/logging.admin", "UNKNOWN"),
        # These need an account somebody else enables, and an ordinary account changes nothing.
        ("roles/iam.serviceAccountTokenCreator", None, "roles/logging.admin", "PASS"),
        ("roles/iam.serviceAccountUser", None, "roles/logging.admin", "PASS"),
        ("roles/iam.serviceAccountAdmin", None, "roles/secretmanager.secretAccessor", "PASS"),
        ("roles/iam.serviceAccountAdmin", "group:ops@example.org", "roles/viewer", "PASS"),
    ],
)
def test_gcp_disabled_account_counts_when_ci_can_enable_it(
    role: str, member: str | None, held: str, expected: str
) -> None:
    runner = RecordedRunner()
    _bind(runner, role, member or f"serviceAccount:{PUBLISH}", DEPLOYER)
    _bind(runner, held, f"serviceAccount:{DEPLOYER}")
    (deployer,) = (a for a in runner.result("gcp-service-accounts-list") if a["email"] == DEPLOYER)
    deployer["disabled"] = True
    assert _audit_statuses(runner)["H-CL-15"] == expected


def test_gcp_disabled_account_is_no_ci_identity() -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.workloadIdentityUser", REPO_SET, DEPLOYER)
    (deployer,) = (a for a in runner.result("gcp-service-accounts-list") if a["email"] == DEPLOYER)
    deployer["disabled"] = True
    adapter = _adapter(runner)
    assert [identity.id for identity in _discovered(adapter)] == ["publish"]


def test_gcp_asks_for_every_account_policy_at_once() -> None:
    runner = RecordedRunner()
    emails = [f"app-{number}@acme-widget.iam.gserviceaccount.com" for number in range(12)]
    for email in emails:
        _add_account(runner, email)
    runner.result("gcp-service-accounts-list")[-1]["disabled"] = True
    asked: list[str] = []

    def unread(operation: str, params: Mapping[str, str]) -> Any:
        if operation == ACCOUNT_POLICY:
            asked.append(params["service_account"])
            raise gcp.GcpReadError("not_read", "not read")
        return runner(operation, params)

    adapter = gcp.GcpAdapter("acme-widget", runner=unread)
    assert isinstance(adapter.discover_ci_identities(REPO), Unknown)
    assert set(emails) <= set(asked)


def test_gcp_unlisted_role_evidence_says_what_to_check() -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/iam.serviceAccountUser", f"serviceAccount:{PUBLISH}", DEPLOYER)
    _bind(runner, "roles/cloudsql.client", f"serviceAccount:{DEPLOYER}")
    _bind(runner, "projects/acme-widget/roles/mailer", f"serviceAccount:{DEPLOYER}")
    result = _audit_results(runner)["H-CL-15"]
    assert result["status"] == "UNKNOWN"
    for part in (
        DEPLOYER,
        "roles/cloudsql.client",
        "projects/acme-widget/roles/mailer",
        *LOG_WRITES,
        "resourcemanager.projects.setIamPolicy",
    ):
        assert part in result["evidence"]


def test_gcp_unknown_role_on_a_disabled_account_names_both() -> None:
    runner = RecordedRunner()
    _bind(runner, "roles/something.new", f"serviceAccount:{PUBLISH}", DEPLOYER)
    _bind(runner, "roles/logging.admin", f"serviceAccount:{DEPLOYER}")
    (deployer,) = (a for a in runner.result("gcp-service-accounts-list") if a["email"] == DEPLOYER)
    deployer["disabled"] = True
    evidence = _audit_results(runner)["H-CL-15"]["evidence"]
    assert "roles/something.new" in evidence
    assert DEPLOYER in evidence


@pytest.mark.parametrize("email", [DEPLOYER, "123456789012-compute@developer.gserviceaccount.com"])
def test_gcp_disabled_account_with_an_unreadable_policy_is_a_doubt_about_it_alone(email: str) -> None:
    def results(held: str, *project: str) -> dict[str, str]:
        runner = RecordedRunner()
        if email != DEPLOYER:
            runner.result("gcp-service-accounts-list").append({"email": email, "uniqueId": "9"})
        (account,) = (a for a in runner.result("gcp-service-accounts-list") if a["email"] == email)
        account["disabled"] = True
        runner.fail(ACCOUNT_POLICY, "not_found", service_account=email)
        _bind(runner, held, f"serviceAccount:{email}")
        for role in project:
            _bind(runner, role, f"serviceAccount:{PUBLISH}")
        assert isinstance(_adapter(runner).discover_ci_identities(REPO), tuple)
        # The catalogue refuses an account outside the project's own domain, so it is never asked for.
        asked = any(params.get("service_account") == email for _, params in runner.calls)
        assert asked is (email == DEPLOYER)
        return _audit_results(runner)["H-CL-15"]

    assert results("roles/viewer")["status"] == "PASS"
    doubt = results("roles/logging.admin")
    assert doubt["status"] == "UNKNOWN"
    assert email in doubt["evidence"]
    assert results("roles/logging.admin", "roles/iam.serviceAccountAdmin")["status"] == "GAP"
