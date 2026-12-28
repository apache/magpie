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

"""AWS adapter tests over recorded ``aws --output json`` response shapes."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import repo_hardening.cloud.aws as aws_module
from repo_hardening.cloud.contract import (
    NEVER_USED,
    UNBOUNDED,
    UNKNOWN,
    CiIdentity,
    CloudSnapshot,
    EvaluationParameters,
    IdentityRecords,
    Unknown,
    collect_snapshot,
    evaluate_cloud,
    evaluate_measure,
)

from .conformance.scenario import Scenario, load_scenario, scenario_names

FIXTURES = Path(__file__).with_name("fixtures") / "aws"
ALLOWED_OPERATIONS = frozenset(
    {
        "aws-iam-list-oidc-providers",
        "aws-iam-get-oidc-provider",
        "aws-iam-list-roles",
        "aws-iam-get-role",
        "aws-iam-list-attached-role-policies",
        "aws-iam-list-role-policies",
        "aws-iam-get-role-policy",
        "aws-iam-get-policy",
        "aws-iam-get-policy-version",
        "aws-iam-list-access-keys",
        "aws-iam-get-access-key-last-used",
        "aws-s3api-get-bucket-versioning",
        "aws-s3api-get-bucket-lifecycle-configuration",
        "aws-s3api-get-object-lock-configuration",
        "aws-s3api-get-bucket-policy",
        "aws-cloudtrail-describe-trails",
        "aws-cloudtrail-get-trail-status",
        "aws-cloudtrail-get-event-selectors",
    }
)


# The AWS recording scopes the version-delete grant to the publishing bucket, so it
# does not also reach the CloudTrail bucket (which would fail H-CL-15 as well).
AWS_SCENARIO_OVERLAYS: dict[str, dict[str, Any]] = {
    "ci_can_delete_versions": {
        "set": {"records.identities.0.permissions.grants.1.resources": ["arn:aws:s3:::acme-widget-live/*"]}
    },
    "static_key": {
        "set": {
            "records.audit_logging.ci_disabling_permissions": {
                "unknown": "the policies of the IAM users publish signs in with (publish) have no catalogue read"
            }
        },
        "unknown": {"H-CL-15": "IAM user policies have no catalogue read"},
    },
}


class RecordedError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RecordedRunner:
    def __init__(self, scenario_name: str = "pinned_trust") -> None:
        self.paths = (FIXTURES / "_baseline.json", FIXTURES / f"{scenario_name}.json")
        self.read_paths: list[Path] = []
        responses: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, Any]] = {}
        for path in self.paths:
            document = json.loads(path.read_text(encoding="utf-8"))
            self.read_paths.append(path)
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


def _identity() -> CiIdentity:
    return CiIdentity("aws", "publish", "Widget publisher", "123456789012")


def _adapter(runner: RecordedRunner, **kwargs: Any) -> aws_module.AwsAdapter:
    return aws_module.AwsAdapter(runner, iam_users_by_identity={"publish": ("publish",)}, **kwargs)


def _response(runner: RecordedRunner, operation: str, **params: str) -> dict[str, Any]:
    return runner.responses[_key(operation, params)]["result"]


def _assert_aws_adapter_conforms(adapter: aws_module.AwsAdapter, scenario: Scenario) -> None:
    actual = collect_snapshot(adapter, scenario.repo, scenario.storage_targets)
    # The shared baseline is decisive for adapters that can read resource policies.
    # AWS cannot prove these capabilities false until bucket-policy reads join the catalogue.
    storage = tuple(
        replace(
            state,
            protection=replace(
                state.protection,
                ci_can_delete_versions=(
                    Unknown("bucket policy not read")
                    if state.protection.ci_can_delete_versions is False
                    else state.protection.ci_can_delete_versions
                ),
                ci_can_change_protection=(
                    Unknown("bucket policy not read")
                    if state.protection.ci_can_change_protection is False
                    else state.protection.ci_can_change_protection
                ),
            ),
        )
        for state in scenario.snapshot.storage
    )
    assert actual == replace(scenario.snapshot, storage=storage)
    results = evaluate_cloud(actual, scenario.parameters)
    expected_results = dict(scenario.expected_results)
    if expected_results["H-CL-06"] == "PASS":
        expected_results["H-CL-06"] = "UNKNOWN"
    assert {result["id"]: result["status"] for result in results} == expected_results


def test_fixture_directory_exists_and_each_conformance_fixture_is_read() -> None:
    assert FIXTURES.is_dir()
    read: set[Path] = set()
    for name in scenario_names():
        runner = RecordedRunner(name)
        read.update(runner.read_paths)
    expected = {FIXTURES / "_baseline.json", *(FIXTURES / f"{name}.json" for name in scenario_names())}
    assert read == expected
    assert read


def test_aws_adapter_passes_every_shared_scenario() -> None:
    # This is deliberately a runtime loop: fixture paths are not read during collection.
    for name in scenario_names():
        scenario = load_scenario(name, provider_scenario=AWS_SCENARIO_OVERLAYS.get(name))
        _assert_aws_adapter_conforms(_adapter(RecordedRunner(name)), scenario)


def test_runner_uses_only_closed_catalogue_operations() -> None:
    runner = RecordedRunner()
    scenario = load_scenario("pinned_trust")
    _assert_aws_adapter_conforms(_adapter(runner), scenario)
    assert {operation for operation, _ in runner.calls} <= ALLOWED_OPERATIONS
    assert runner.calls


def test_denied_permission_reads_are_unknown_per_affected_field() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "publish"})] = {
        "error": {"code": "AccessDenied", "message": "not authorized"}
    }
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert isinstance(permissions.grants, Unknown)
    assert isinstance(permissions.denies, Unknown)
    assert isinstance(permissions.wildcard_write, Unknown)


def test_removing_permission_code_guard_breaks_the_denied_read_case(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "publish"})] = {
        "error": {"code": "AccessDenied", "message": "not authorized"}
    }
    monkeypatch.setattr(aws_module, "_PERMISSION_CODES", frozenset())
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert isinstance(permissions.grants, Unknown)
    assert permissions.grants.reason == "AWS error accessdenied"


def test_denied_role_read_makes_role_operations_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-get-role", {"role": "publish"})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    adapter = _adapter(runner)
    assert isinstance(adapter.get_trust(_identity()), Unknown)
    assert isinstance(adapter.get_session_limit(_identity()), Unknown)
    assert isinstance(adapter.last_used(_identity()), Unknown)


def test_denied_access_key_reads_are_unknown_at_the_credential_field() -> None:
    runner = RecordedRunner("static_key")
    runner.responses[_key("aws-iam-get-access-key-last-used", {"access_key_id": "AKIA...EXAMPLE"})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    credentials = _adapter(runner).get_static_credentials(_identity())
    assert not isinstance(credentials, Unknown)
    assert isinstance(credentials[0].last_used, Unknown)

    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-access-keys", {"user": "publish"})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    assert isinstance(_adapter(runner).get_static_credentials(_identity()), Unknown)


def test_s3_not_configured_errors_are_readable_absence() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-bucket-lifecycle-configuration", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "NoSuchLifecycleConfiguration", "message": "not configured"}
    }
    runner.responses[_key("aws-s3api-get-object-lock-configuration", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "ObjectLockConfigurationNotFoundError", "message": "not configured"}
    }
    adapter = _adapter(runner)
    adapter.get_permissions(_identity())
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.retention_days == UNBOUNDED
    assert protection.delete_protection is False
    assert protection.lifecycle_owner_hint is None


def test_denied_s3_reads_are_unknown_only_for_their_fields() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-bucket-lifecycle-configuration", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    runner.responses[_key("aws-s3api-get-object-lock-configuration", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    adapter = _adapter(runner)
    adapter.get_permissions(_identity())
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.versioning is True
    assert isinstance(protection.retention_days, Unknown)
    assert isinstance(protection.lifecycle_owner_hint, Unknown)
    assert isinstance(protection.delete_protection, Unknown)


def test_access_key_na_result_is_never_used() -> None:
    runner = RecordedRunner("static_key")
    response = _response(runner, "aws-iam-get-access-key-last-used", access_key_id="AKIA...EXAMPLE")
    response["AccessKeyLastUsed"] = {"ServiceName": "N/A", "Region": "N/A"}
    credentials = _adapter(runner).get_static_credentials(_identity())
    assert not isinstance(credentials, Unknown)
    assert credentials[0].last_used is NEVER_USED


def test_string_and_list_conditions_with_for_any_value_are_normalized() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        statement = role["AssumeRolePolicyDocument"]["Statement"][0]
        statement["Condition"] = {
            "StringEquals": {
                "token.actions.githubusercontent.com:aud": ["sts.amazonaws.com"],
                "token.actions.githubusercontent.com:repository_id": "123456789",
                "token.actions.githubusercontent.com:repository_owner_id": "987654",
            },
            "ForAnyValue:StringLike": {
                "token.actions.githubusercontent.com:sub": ["repo:acme/widget:environment:release"]
            },
        }
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    identity = identities[0]
    trust = adapter.get_trust(identity)
    assert not isinstance(trust, Unknown)
    assert trust.audiences == ("sts.amazonaws.com",)
    assert trust.subjects == ("repo:acme/widget:environment:release",)
    assert trust.repository_id_pinned is True


@pytest.mark.parametrize(
    ("operator", "suffix"),
    [
        ("StringEqualsIgnoreCase", "sub"),
        ("ArnLike", "aud"),
        ("StringNotEquals", "sub"),
    ],
)
def test_unsupported_subject_or_audience_operator_is_unknown(operator: str, suffix: str) -> None:
    runner = RecordedRunner()
    key = f"token.actions.githubusercontent.com:{suffix}"
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        condition = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        condition["StringEquals"].pop(key)
        condition[operator] = {key: "repo:acme/widget:environment:release"}
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    value = trust.subjects if suffix == "sub" else trust.audiences
    assert value == Unknown(f"unsupported condition operator {operator}")


@pytest.mark.parametrize(
    ("url", "discovered"),
    [
        ("token.actions.githubusercontent.com/acme", True),
        ("https://token.actions.githubusercontent.com/acme/extra", False),
    ],
)
def test_provider_uses_contract_github_enterprise_issuer_rule(url: str, discovered: bool) -> None:
    runner = RecordedRunner()
    arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    _response(runner, "aws-iam-get-oidc-provider", oidc_provider_arn=arn)["Url"] = url
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert bool(identities) is discovered


def test_missing_oidc_provider_discovers_no_identity() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-oidc-providers")["OpenIDConnectProviderList"] = []
    assert _adapter(runner).discover_ci_identities("acme/widget") == ()


def test_oidc_provider_deleted_between_list_and_get_is_not_unknown() -> None:
    runner = RecordedRunner()
    arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    runner.responses[_key("aws-iam-get-oidc-provider", {"oidc_provider_arn": arn})] = {
        "error": {"code": "NoSuchEntity", "message": "provider does not exist"}
    }
    assert _adapter(runner).discover_ci_identities("acme/widget") == ()


def test_denied_oidc_provider_read_makes_discovery_unknown() -> None:
    runner = RecordedRunner()
    arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    runner.responses[_key("aws-iam-get-oidc-provider", {"oidc_provider_arn": arn})] = {
        "error": {"code": "AccessDenied", "message": "Access Denied"}
    }
    assert isinstance(_adapter(runner).discover_ci_identities("acme/widget"), Unknown)


def test_multiple_roles_are_discovered_with_paths_ignored() -> None:
    runner = RecordedRunner()
    roles = _response(runner, "aws-iam-list-roles")["Roles"]
    second = copy.deepcopy(roles[0])
    second.update(
        {
            "Path": "/teams/release/",
            "RoleName": "publish-backup",
            "Arn": "arn:aws:iam::123456789012:role/teams/release/publish-backup",
            "Description": "Backup publisher",
        }
    )
    roles.append(second)
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert [identity.id for identity in identities] == ["publish", "publish-backup"]
    assert [identity.display_name for identity in identities] == ["Widget publisher", "Backup publisher"]


def test_duplicate_provider_urls_follow_the_roles_exact_principal_arn() -> None:
    runner = RecordedRunner()
    providers = _response(runner, "aws-iam-list-oidc-providers")["OpenIDConnectProviderList"]
    duplicate_arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com/enterprise"
    providers.append({"Arn": duplicate_arn})
    original = _response(
        runner,
        "aws-iam-get-oidc-provider",
        oidc_provider_arn="arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com",
    )
    runner.responses[_key("aws-iam-get-oidc-provider", {"oidc_provider_arn": duplicate_arn})] = {
        "result": copy.deepcopy(original)
    }
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert len(identities) == 1


def test_truncated_roles_are_unknown_instead_of_silently_incomplete() -> None:
    runner = RecordedRunner()
    result = _response(runner, "aws-iam-list-roles")
    result.update({"IsTruncated": True, "Marker": "next-page"})
    assert isinstance(_adapter(runner).discover_ci_identities("acme/widget"), Unknown)


def test_url_encoded_inline_policy_document_is_decoded_as_json() -> None:
    runner = RecordedRunner()
    response = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")
    response["PolicyDocument"] = (
        "%7B%22Version%22%3A%222012-10-17%22%2C%22Statement%22%3A%5B%7B%22Effect%22%3A%22Deny%22%2C"
        "%22Action%22%3A%22ec2%3A%2A%22%2C%22Resource%22%3A%22%2A%22%7D%5D%7D"
    )
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert not isinstance(permissions.denies, Unknown)
    assert permissions.denies[0].action_or_role == "ec2:*"


@pytest.mark.parametrize("document", ["{not-json", ["not", "an", "object"]])
def test_unparsable_policy_document_makes_permissions_unknown(document: object) -> None:
    runner = RecordedRunner()
    response = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")
    response["PolicyDocument"] = document
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert permissions.grants == Unknown("policy document could not be parsed")
    assert permissions.denies == Unknown("policy document could not be parsed")
    assert permissions.wildcard_write == Unknown("policy document could not be parsed")


@pytest.mark.parametrize("document", ["{not-json", ["not", "an", "object"]])
def test_unparsable_trust_document_is_unknown_after_principal_discovery(document: object) -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    _response(runner, "aws-iam-get-role", role="publish")["Role"]["AssumeRolePolicyDocument"] = document
    assert adapter.get_trust(identities[0]) == Unknown("policy document could not be parsed")


def test_unparsable_listed_role_trust_makes_discovery_unknown() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-roles")["Roles"][0]["AssumeRolePolicyDocument"] = "{not-json"
    assert _adapter(runner).discover_ci_identities("acme/widget") == Unknown(
        "trust document could not be parsed for role publish"
    )


def test_identity_deny_without_effective_allow_leaves_delete_capability_unknown() -> None:
    runner = RecordedRunner("ci_can_delete_versions")
    response = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")
    response["PolicyDocument"]["Statement"].append(
        {"Effect": "Deny", "Action": "s3:DeleteObjectVersion", "Resource": "arn:aws:s3:::acme-widget-live/*"}
    )
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    adapter.get_permissions(_identity())
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions == Unknown("bucket policy not read")


def test_deny_trust_statement_creates_nothing_but_missing_sub_is_discovered() -> None:
    runner = RecordedRunner()
    role = _response(runner, "aws-iam-list-roles")["Roles"][0]
    role["AssumeRolePolicyDocument"]["Statement"] = [
        {
            "Effect": "Deny",
            "Principal": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com",
        },
        {
            "Effect": "Allow",
            "Principal": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com",
        },
    ]
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert [identity.id for identity in identities] == ["publish"]


def test_any_relevant_allow_without_subject_or_audience_prevents_pooled_pins() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        statement = copy.deepcopy(role["AssumeRolePolicyDocument"]["Statement"][0])
        statement.pop("Condition")
        role["AssumeRolePolicyDocument"]["Statement"].append(statement)
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.subjects == ()
    assert trust.audiences == ()


def test_wildcard_subject_is_retained_but_not_pinned() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        condition = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        condition["StringEquals"].pop("token.actions.githubusercontent.com:sub")
        condition["StringLike"] = {
            "token.actions.githubusercontent.com:sub": "repo:acme/widget:environment:*"
        }
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    identity = identities[0]
    trust = adapter.get_trust(identity)
    assert not isinstance(trust, Unknown)
    assert trust.subjects == ("repo:acme/widget:environment:*",)
    assert trust.environment_pinned is False
    assert trust.repository_id_pinned is True


@pytest.mark.parametrize(
    "subject",
    [
        "repo:acme/*:pull_request",
        "repo:acme/*:ref:refs/tags/*",
        "repo:acme/*:environment:prod",
        "repo:acme/widget",
        "*",
    ],
)
def test_iam_glob_subject_that_can_name_repo_is_discovered(subject: str) -> None:
    runner = RecordedRunner()
    role = _response(runner, "aws-iam-list-roles")["Roles"][0]
    role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"] = {
        "StringLike": {"token.actions.githubusercontent.com:sub": subject}
    }
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert [identity.id for identity in identities] == ["publish"]


def test_iam_glob_subject_for_another_owner_is_not_discovered() -> None:
    runner = RecordedRunner()
    role = _response(runner, "aws-iam-list-roles")["Roles"][0]
    role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"] = {
        "StringLike": {"token.actions.githubusercontent.com:sub": "repo:other/*"}
    }
    assert _adapter(runner).discover_ci_identities("acme/widget") == ()


@pytest.mark.parametrize(
    ("subject", "kwargs"),
    [
        ("environment:prod:repo:acme/widget", {}),
        ("repository_owner_id:1:repo:acme/widget:environment:prod", {"repository_owner_id": "1"}),
        ("repository_owner_id:1:*", {}),
    ],
)
def test_discovery_includes_repo_claims_anywhere_and_undecidable_numeric_patterns(
    subject: str, kwargs: dict[str, str]
) -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"] = {
            "StringLike": {"token.actions.githubusercontent.com:sub": subject}
        }
    adapter = _adapter(runner, **kwargs)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert [identity.id for identity in identities] == ["publish"]
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.subjects == (subject,)


def test_exact_stringlike_repo_subject_does_not_supply_numeric_pin() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        condition = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        subject = condition["StringEquals"].pop("token.actions.githubusercontent.com:sub")
        condition["StringEquals"].pop("token.actions.githubusercontent.com:repository_id")
        condition["StringLike"] = {"token.actions.githubusercontent.com:sub": subject}
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is False


def test_static_credentials_require_explicit_iam_user_mapping() -> None:
    result = aws_module.AwsAdapter(RecordedRunner()).get_static_credentials(_identity())
    assert isinstance(result, Unknown)
    assert result.reason == "IAM users that CI signs in with are not configured"


def test_configured_missing_iam_user_is_unknown_and_names_user() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-access-keys", {"user": "ci-publisher"})] = {
        "error": {"code": "NoSuchEntity", "message": "missing"}
    }
    result = aws_module.AwsAdapter(
        runner, iam_users_by_identity={"publish": ("ci-publisher",)}
    ).get_static_credentials(_identity())
    assert isinstance(result, Unknown)
    assert "ci-publisher" in result.reason


def test_allow_notresource_is_a_conservative_wildcard_grant() -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append(
        {"Effect": "Allow", "Action": "s3:DeleteObjectVersion", "NotResource": "arn:aws:s3:::logs/*"}
    )
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert not isinstance(permissions.grants, Unknown)
    assert permissions.grants[-1].resources == ("*",)
    assert permissions.wildcard_write is True


def test_read_only_allow_notresource_is_not_a_wildcard_write() -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append(
        {"Effect": "Allow", "Action": "s3:GetObject", "NotResource": "arn:aws:s3:::private/*"}
    )
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert permissions.wildcard_write is False


def test_allow_notaction_records_wildcard_grant_for_h_cl_04_overlap() -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append(
        {"Effect": "Allow", "NotAction": "iam:*", "Resource": "arn:aws:s3:::acme-widget-live/*"}
    )
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert not isinstance(permissions.grants, Unknown)
    assert permissions.grants[-1].action_or_role == "*"
    snapshot = CloudSnapshot(
        "acme/widget",
        (IdentityRecords(_identity(), UNKNOWN, (), permissions, UNKNOWN, None),),
        (),
        UNKNOWN,
    )
    result = evaluate_measure(
        "H-CL-04",
        snapshot,
        EvaluationParameters(
            supports_denies={"publish": False},
            unneeded_actions={"publish": ("s3:DeleteObjectVersion",)},
        ),
    )
    assert result["status"] == "GAP"


@pytest.mark.parametrize(
    "extra",
    [
        {"Condition": {"StringEquals": {"aws:PrincipalTag/team": "release"}}},
        {"NotResource": "arn:aws:s3:::logs/*"},
    ],
)
def test_conditional_and_notresource_denies_are_not_normalized_as_reliable_denies(
    extra: dict[str, Any],
) -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    statement = {"Effect": "Deny", "Action": "s3:DeleteObjectVersion", **extra}
    if "NotResource" not in extra:
        statement["Resource"] = "*"
    document["Statement"].append(statement)
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert not isinstance(permissions.denies, Unknown)
    assert all(deny.action_or_role != "s3:DeleteObjectVersion" for deny in permissions.denies)


@pytest.mark.parametrize(
    ("action", "resource"),
    [
        ("S3:Delete*Version", "arn:aws:s3:::*/*"),
        ("s3:*", "arn:aws:s3:::acme-*/*"),
    ],
)
def test_iam_action_and_s3_resource_globs_report_delete_capability(action: str, resource: str) -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append({"Effect": "Allow", "Action": action, "Resource": resource})
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions is True


@pytest.mark.parametrize(
    ("resource", "bucket"),
    [("arn:aws:s3:::acme*", "acme-live"), ("arn:*:s3:::acme-live/*", "acme-live")],
)
def test_whole_object_glob_and_wildcard_partition_cover_delete_target(resource: str, bucket: str) -> None:
    assert aws_module._allow_resource_covers_target((resource,), bucket, "s3:DeleteObjectVersion")


@pytest.mark.parametrize(
    ("action", "field", "resource"),
    [
        (
            "s3:DeleteObjectVersion",
            "ci_can_delete_versions",
            "arn:aws:s3:::acme-widget-live/releases/*",
        ),
        (
            "s3:BypassGovernanceRetention",
            "ci_can_change_protection",
            "arn:aws:s3:::acme-*/releases/*",
        ),
        (
            "s3:PutObjectRetention",
            "ci_can_change_protection",
            "arn:aws:s3:::acme-widget-live/releases/*",
        ),
    ],
)
def test_any_object_path_allow_reports_object_level_capability(
    action: str, field: str, resource: str
) -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append({"Effect": "Allow", "Action": action, "Resource": resource})
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert getattr(protection, field) is True


@pytest.mark.parametrize(
    "deny",
    [
        {
            "Effect": "Deny",
            "Action": "s3:DeleteObjectVersion",
            "Resource": "arn:aws:s3:::acme-widget-live/*",
            "Condition": {"StringEquals": {"aws:PrincipalTag/team": "other"}},
        },
        {
            "Effect": "Deny",
            "Action": "s3:DeleteObjectVersion",
            "Resource": "arn:aws:s3:::acme-widget-live/protected/*",
        },
        {
            "Effect": "Deny",
            "Action": "s3:DeleteObjectVersion",
            "NotResource": "arn:aws:s3:::logs/*",
        },
    ],
)
def test_non_whole_target_deny_does_not_cancel_capability(deny: dict[str, Any]) -> None:
    runner = RecordedRunner("ci_can_delete_versions")
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append(deny)
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions is True


@pytest.mark.parametrize(
    "action",
    [
        "s3:PutLifecycleConfiguration",
        "s3:PutBucketObjectLockConfiguration",
        "s3:PutBucketVersioning",
        "s3:BypassGovernanceRetention",
        "s3:PutObjectRetention",
    ],
)
def test_service_authorization_action_names_report_change_protection(action: str) -> None:
    runner = RecordedRunner()
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append({"Effect": "Allow", "Action": action, "Resource": "*"})
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_change_protection is True


def test_custom_subject_numeric_ids_are_discovered_and_pinned() -> None:
    runner = RecordedRunner()
    subject = "repository_owner_id:101:repository_id:202:environment:release"
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]["StringEquals"][
            "token.actions.githubusercontent.com:sub"
        ] = subject
    adapter = _adapter(runner, repository_id="202", repository_owner_id="101")
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is True
    assert trust.owner_id_pinned is True


def test_custom_numeric_subject_without_ids_or_repo_is_conservatively_discovered() -> None:
    runner = RecordedRunner()
    role = _response(runner, "aws-iam-list-roles")["Roles"][0]
    role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]["StringEquals"][
        "token.actions.githubusercontent.com:sub"
    ] = "repository_owner_id:101:repository_id:202:environment:release"
    identities = _adapter(runner).discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert [identity.id for identity in identities] == ["publish"]


@pytest.mark.parametrize(
    ("subject", "repository_id", "repository_owner_id", "discovered"),
    [
        ("repository_owner_id:101:repository_id:999:environment:release", "202", "101", False),
        ("repository_owner_id:101:repository_id:999:environment:release", None, "101", True),
        ("repo:acme/widget:repository_id:999:environment:release", "202", "101", False),
    ],
)
def test_every_configured_numeric_claim_must_match(
    subject: str, repository_id: str | None, repository_owner_id: str | None, discovered: bool
) -> None:
    runner = RecordedRunner()
    role = _response(runner, "aws-iam-list-roles")["Roles"][0]
    role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]["StringEquals"][
        "token.actions.githubusercontent.com:sub"
    ] = subject
    adapter = _adapter(
        runner,
        repository_id=repository_id,
        repository_owner_id=repository_owner_id,
    )
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    assert bool(identities) is discovered


def test_mismatching_configured_numeric_ids_unpin_exact_key_conditions() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, repository_id="202", repository_owner_id="101")
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is False
    assert trust.owner_id_pinned is False


def test_numeric_key_conditions_pin_and_are_not_other_conditions() -> None:
    runner = RecordedRunner()
    adapter = _adapter(runner, repository_id="123456789", repository_owner_id="987654")
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is True
    assert trust.owner_id_pinned is True
    assert trust.other_conditions == ("repository_visibility:public",)


def test_exact_stringlike_set_operator_numeric_key_pins() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        condition = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        value = condition["StringEquals"].pop("token.actions.githubusercontent.com:repository_id")
        condition["ForAnyValue:StringLike"] = {"token.actions.githubusercontent.com:repository_id": value}
    adapter = _adapter(runner, repository_id="123456789")
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is True


def test_numeric_pin_must_be_present_on_every_federated_allow_statement() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        statement = copy.deepcopy(role["AssumeRolePolicyDocument"]["Statement"][0])
        statement["Condition"]["StringEquals"].pop("token.actions.githubusercontent.com:repository_id")
        role["AssumeRolePolicyDocument"]["Statement"].append(statement)
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned is False
    assert trust.owner_id_pinned is True


def test_unsupported_numeric_pin_operator_is_unknown() -> None:
    runner = RecordedRunner()
    for operation, params in (
        ("aws-iam-list-roles", {}),
        ("aws-iam-get-role", {"role": "publish"}),
    ):
        result = _response(runner, operation, **params)
        role = result["Roles"][0] if "Roles" in result else result["Role"]
        condition = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        value = condition["StringEquals"].pop("token.actions.githubusercontent.com:repository_id")
        condition["StringNotEquals"] = {"token.actions.githubusercontent.com:repository_id": value}
    adapter = _adapter(runner)
    identities = adapter.discover_ci_identities("acme/widget")
    assert not isinstance(identities, Unknown)
    trust = adapter.get_trust(identities[0])
    assert not isinstance(trust, Unknown)
    assert trust.repository_id_pinned == Unknown("unsupported condition operator StringNotEquals")


def test_empty_versioning_response_means_never_enabled() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-bucket-versioning", {"bucket": "acme-widget-live"})]["result"] = None
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.versioning is False


def test_unrecognized_storage_error_is_field_unknown_with_code() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-bucket-versioning", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "NoSuchBucket", "message": "gone"}
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert isinstance(protection.versioning, Unknown)
    assert "nosuchbucket" in protection.versioning.reason


def test_unrecognized_identity_error_is_unknown_with_code() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "publish"})] = {
        "error": {"code": "ServiceFailure", "message": "failed"}
    }
    permissions = _adapter(runner).get_permissions(_identity())
    assert not isinstance(permissions, Unknown)
    assert isinstance(permissions.grants, Unknown)
    assert "servicefailure" in permissions.grants.reason


def test_only_enabled_lifecycle_rules_count_and_lock_years_use_365_days() -> None:
    runner = RecordedRunner()
    lifecycle = _response(runner, "aws-s3api-get-bucket-lifecycle-configuration", bucket="acme-widget-live")
    lifecycle["Rules"].append({"ID": "disabled.tf", "Status": "Disabled", "Expiration": {"Days": 1}})
    lock = _response(runner, "aws-s3api-get-object-lock-configuration", bucket="acme-widget-live")
    lock["ObjectLockConfiguration"]["Rule"]["DefaultRetention"] = {
        "Mode": "GOVERNANCE",
        "Years": 2,
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.retention_days == 730
    assert protection.lifecycle_owner_hint != "disabled.tf"


def test_current_object_expiration_does_not_shorten_noncurrent_retention() -> None:
    runner = RecordedRunner()
    lifecycle = _response(runner, "aws-s3api-get-bucket-lifecycle-configuration", bucket="acme-widget-live")
    lifecycle["Rules"] = [
        {
            "ID": "cloud/workload/storage.tf",
            "Status": "Enabled",
            "Expiration": {"Days": 2},
            "NoncurrentVersionExpiration": {"NoncurrentDays": 40},
        }
    ]
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.retention_days == 40


def test_versioned_bucket_without_noncurrent_expiry_is_unbounded() -> None:
    runner = RecordedRunner()
    lifecycle = _response(runner, "aws-s3api-get-bucket-lifecycle-configuration", bucket="acme-widget-live")
    lifecycle["Rules"] = [{"ID": "cloud/workload/storage.tf", "Status": "Enabled", "Expiration": {"Days": 7}}]
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.delete_protection is True
    assert protection.retention_days == UNBOUNDED


def test_versioning_off_has_zero_retention_without_object_lock() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-s3api-get-bucket-versioning", bucket="acme-widget-live")["Status"] = "Suspended"
    runner.responses[_key("aws-s3api-get-object-lock-configuration", {"bucket": "acme-widget-live"})] = {
        "error": {"code": "ObjectLockConfigurationNotFoundError", "message": "not configured"}
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.versioning is False
    assert protection.delete_protection is False
    assert protection.retention_days == 0


def test_object_lock_floor_applies_with_versioning_off() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-s3api-get-bucket-versioning", bucket="acme-widget-live")["Status"] = "Suspended"
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.versioning is False
    assert protection.delete_protection is True
    assert protection.retention_days == 30


def test_newer_noncurrent_versions_rule_is_unknown() -> None:
    runner = RecordedRunner()
    lifecycle = _response(runner, "aws-s3api-get-bucket-lifecycle-configuration", bucket="acme-widget-live")
    lifecycle["Rules"] = [
        {
            "ID": "cloud/workload/storage.tf",
            "Status": "Enabled",
            "NoncurrentVersionExpiration": {"NewerNoncurrentVersions": 3},
        }
    ]
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert isinstance(protection.retention_days, Unknown)
    assert "NewerNoncurrentVersions" in protection.retention_days.reason


@pytest.mark.parametrize(
    "default_retention",
    [{}, {"Mode": "GOVERNANCE"}, {"Days": 30}, {"Mode": "GOVERNANCE", "Days": True}],
)
def test_object_lock_enabled_without_complete_default_retention_is_not_delete_protection(
    default_retention: dict[str, Any],
) -> None:
    runner = RecordedRunner()
    configuration = _response(runner, "aws-s3api-get-object-lock-configuration", bucket="acme-widget-live")[
        "ObjectLockConfiguration"
    ]
    configuration["Rule"] = {"DefaultRetention": default_retention}
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.delete_protection is False


def test_storage_capability_preserves_discovery_unknown_reason() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-roles", {})] = {
        "error": {"code": "AccessDenied", "message": "denied"}
    }
    adapter = _adapter(runner)
    discovery = adapter.discover_ci_identities("acme/widget")
    assert isinstance(discovery, Unknown)
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions == discovery


def test_storage_capability_preserves_permission_unknown_reason() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "publish"})] = {
        "error": {"code": "ServiceFailure", "message": "failed"}
    }
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions == Unknown("AWS error servicefailure")


def test_storage_capabilities_are_unknown_without_identity_grants() -> None:
    scenario = load_scenario("pinned_trust")
    snapshot = collect_snapshot(_adapter(RecordedRunner()), scenario.repo, scenario.storage_targets)
    protection = snapshot.storage[0].protection
    assert not isinstance(protection, Unknown)
    expected = Unknown("bucket policy not read")
    assert protection.ci_can_delete_versions == expected
    assert protection.ci_can_change_protection == expected
    result = evaluate_measure("H-CL-06", snapshot, scenario.parameters)
    assert result["status"] == "UNKNOWN"
    assert "bucket policy not read" in result["evidence"]


def test_storage_capability_prefers_readable_allow_over_an_unreadable_role() -> None:
    runner = RecordedRunner()
    roles = _response(runner, "aws-iam-list-roles")["Roles"]
    unreadable = copy.deepcopy(roles[0])
    unreadable.update(
        {
            "RoleName": "unreadable",
            "Arn": "arn:aws:iam::123456789012:role/github/unreadable",
            "Description": "Unreadable publisher",
        }
    )
    roles.insert(0, unreadable)
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "unreadable"})] = {
        "error": {"code": "AccessDenied", "message": "denied"}
    }
    runner.responses[_key("aws-iam-list-role-policies", {"role": "unreadable"})] = {
        "result": {"PolicyNames": [], "IsTruncated": False}
    }
    document = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")[
        "PolicyDocument"
    ]
    document["Statement"].append(
        {
            "Effect": "Allow",
            "Action": "s3:DeleteObjectVersion",
            "Resource": "arn:aws:s3:::acme-widget-live/*",
        }
    )
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert protection.ci_can_delete_versions is True


def test_storage_capability_is_unknown_for_successful_empty_discovery() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-roles")["Roles"] = []
    adapter = _adapter(runner)
    assert adapter.discover_ci_identities("acme/widget") == ()
    protection = adapter.get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    # CI may still sign in with a long-lived credential that discovery does not see.
    assert protection.ci_can_delete_versions == Unknown("no CI identities were discovered")
    assert protection.ci_can_change_protection == Unknown("no CI identities were discovered")


def test_storage_before_discovery_is_unknown_not_none() -> None:
    protection = _adapter(RecordedRunner()).get_storage_protection("s3://acme-widget-live")
    assert not isinstance(protection, Unknown)
    assert isinstance(protection.ci_can_delete_versions, Unknown)


# ---- audit logging (H-CL-13..15) -------------------------------------------------

TRAIL_ARN = "arn:aws:cloudtrail:us-west-2:123456789012:trail/acme-audit"
PUBLISHING = ("s3://acme-widget-live",)


def _audit_adapter(runner: RecordedRunner) -> aws_module.AwsAdapter:
    adapter = _adapter(runner)
    adapter.discover_ci_identities("acme/widget")
    return adapter


def _audit_logging(runner: RecordedRunner, targets: tuple[str, ...] = PUBLISHING) -> Any:
    return _audit_adapter(runner).get_audit_logging(targets)


def _audit_statuses(runner: RecordedRunner) -> dict[str, str]:
    scenario = load_scenario("pinned_trust")
    snapshot = collect_snapshot(_adapter(runner), scenario.repo, scenario.storage_targets)
    return {
        measure: evaluate_measure(measure, snapshot, scenario.parameters)["status"]
        for measure in ("H-CL-13", "H-CL-14", "H-CL-15")
    }


def _selectors(runner: RecordedRunner) -> dict[str, Any]:
    return _response(runner, "aws-cloudtrail-get-event-selectors", trail=TRAIL_ARN)


def _trail(runner: RecordedRunner) -> dict[str, Any]:
    return _response(runner, "aws-cloudtrail-describe-trails")["trailList"][0]


def test_aws_audit_logging_pass() -> None:
    runner = RecordedRunner()
    assert _audit_logging(runner) == load_scenario("pinned_trust").snapshot.audit_logging
    assert _audit_statuses(RecordedRunner()) == {"H-CL-13": "PASS", "H-CL-14": "PASS", "H-CL-15": "PASS"}
    # The multi-region trail is read by its ARN, which names any region's shadow copy.
    assert ("aws-cloudtrail-get-trail-status", {"trail": TRAIL_ARN}) in runner.calls
    assert ("aws-s3api-get-object-lock-configuration", {"bucket": "acme-audit-logs"}) in runner.calls


def test_aws_kms_excluded_fails_hcl13() -> None:
    logging = _audit_logging(RecordedRunner("audit_kms_excluded"))
    assert logging.management_all_regions is False
    assert logging.secret_and_key_reads_logged is False
    statuses = _audit_statuses(RecordedRunner("audit_kms_excluded"))
    assert statuses["H-CL-13"] == "GAP"
    assert statuses["H-CL-14"] == "GAP"


def test_aws_single_region_trail_fails_hcl13() -> None:
    logging = _audit_logging(RecordedRunner("audit_single_region"))
    assert logging.management_all_regions is False
    # Writes to a bucket in another region would escape a single-region trail.
    assert logging.publishing_writes_logged is False
    assert _audit_statuses(RecordedRunner("audit_single_region"))["H-CL-13"] == "GAP"


def test_aws_trail_not_logging_fails_hcl13_and_hcl14() -> None:
    logging = _audit_logging(RecordedRunner("audit_not_logging"))
    assert logging.management_all_regions is False
    assert logging.publishing_writes_logged is False
    statuses = _audit_statuses(RecordedRunner("audit_not_logging"))
    assert statuses["H-CL-13"] == "GAP"
    assert statuses["H-CL-14"] == "GAP"


def test_aws_log_validation_off_fails_hcl13() -> None:
    runner = RecordedRunner()
    _trail(runner)["LogFileValidationEnabled"] = False
    logging = _audit_logging(runner)
    assert logging.management_all_regions is True
    assert logging.log_validation is False


def test_aws_governance_mode_is_not_immutable() -> None:
    logging = _audit_logging(RecordedRunner("audit_governance_lock"))
    assert logging.destination_immutable is False
    assert logging.retention_locked is False
    assert logging.retention_days == 365
    assert _audit_statuses(RecordedRunner("audit_governance_lock"))["H-CL-15"] == "GAP"


def test_aws_log_bucket_without_object_lock_is_not_immutable() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-object-lock-configuration", {"bucket": "acme-audit-logs"})] = {
        "error": {
            "code": "ObjectLockConfigurationNotFoundError",
            "message": "Object Lock configuration does not exist for this bucket",
        }
    }
    logging = _audit_logging(runner)
    assert logging.destination_immutable is False
    assert logging.retention_locked is False
    assert isinstance(logging.retention_days, Unknown)


def test_aws_put_event_selectors_fails_hcl15() -> None:
    logging = _audit_logging(RecordedRunner("audit_put_event_selectors"))
    assert logging.ci_disabling_permissions == ("cloudtrail:PutEventSelectors",)
    assert _audit_statuses(RecordedRunner("audit_put_event_selectors"))["H-CL-15"] == "GAP"


def test_aws_permissions_scoped_elsewhere_or_denied_do_not_fail_hcl15() -> None:
    runner = RecordedRunner("audit_put_event_selectors")
    document = _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]
    document["Statement"][1]["Resource"] = "arn:aws:cloudtrail:us-west-2:123456789012:trail/other"
    assert _audit_logging(runner).ci_disabling_permissions == ()

    runner = RecordedRunner("audit_put_event_selectors")
    inline = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")
    inline["PolicyDocument"]["Statement"].append(
        {"Effect": "Deny", "Action": "cloudtrail:*", "Resource": "*"}
    )
    assert _audit_logging(runner).ci_disabling_permissions == ()


def test_aws_wildcard_bucket_grant_lists_log_bucket_actions() -> None:
    runner = RecordedRunner("audit_put_event_selectors")
    document = _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]
    document["Statement"][1] = {"Effect": "Allow", "Action": "s3:*", "Resource": "arn:aws:s3:::acme-audit-*"}
    assert _audit_logging(runner).ci_disabling_permissions == (
        "s3:Delete*",
        "s3:PutBucket*",
        "s3:PutLifecycleConfiguration",
    )


def test_aws_unreadable_ci_permissions_are_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-iam-list-attached-role-policies", {"role": "publish"})] = {
        "error": {"code": "AccessDenied", "message": "not authorized"}
    }
    assert isinstance(_audit_logging(runner).ci_disabling_permissions, Unknown)


def test_aws_org_trail_from_member_is_owner_outside_scope() -> None:
    runner = RecordedRunner("audit_org_trail_member")
    logging = _audit_logging(runner)
    assert logging.owner_outside_scope == "210987654321"
    assert logging.ci_disabling_permissions == ()
    # The vetted operation refuses another account's trail ARN, and the bucket is not ours.
    operations = {operation for operation, _ in runner.calls}
    assert "aws-cloudtrail-get-trail-status" not in operations
    assert "aws-cloudtrail-get-event-selectors" not in operations
    assert ("aws-s3api-get-object-lock-configuration", {"bucket": "org-audit-archive"}) not in runner.calls
    assert _audit_statuses(RecordedRunner("audit_org_trail_member")) == {
        "H-CL-13": "UNKNOWN",
        "H-CL-14": "UNKNOWN",
        "H-CL-15": "UNKNOWN",
    }


def test_aws_in_scope_trail_makes_org_trail_irrelevant() -> None:
    runner = RecordedRunner()
    org = json.loads((FIXTURES / "audit_org_trail_member.json").read_text(encoding="utf-8"))
    org_trail = org["responses"][0]["result"]["trailList"][0]
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"].append(org_trail)
    assert _audit_logging(runner) == load_scenario("pinned_trust").snapshot.audit_logging


def _with_org_trail(runner: RecordedRunner) -> RecordedRunner:
    org = json.loads((FIXTURES / "audit_org_trail_member.json").read_text(encoding="utf-8"))
    org_trail = org["responses"][0]["result"]["trailList"][0]
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"].append(org_trail)
    return runner


def _audit_results(runner: RecordedRunner) -> dict[str, dict[str, str]]:
    scenario = load_scenario("pinned_trust")
    snapshot = collect_snapshot(_adapter(runner), scenario.repo, scenario.storage_targets)
    return {
        measure: evaluate_measure(measure, snapshot, scenario.parameters)
        for measure in ("H-CL-13", "H-CL-14", "H-CL-15")
    }


def test_org_trail_may_record_what_the_local_trail_misses() -> None:
    def runner_without_local_data(scenario: str = "pinned_trust") -> RecordedRunner:
        runner = _with_org_trail(RecordedRunner(scenario))
        _selectors(runner)["EventSelectors"][0]["DataResources"] = []
        return runner

    logging = _audit_logging(runner_without_local_data())
    assert logging.owner_outside_scope is None
    assert logging.management_all_regions is True
    central = Unknown("may be recorded by the organization trail of 210987654321")
    assert logging.publishing_writes_logged == central
    assert logging.destination_immutable == central
    assert logging.retention_locked == central
    assert logging.retention_days == central

    results = _audit_results(runner_without_local_data())
    assert results["H-CL-13"]["status"] == "PASS"
    assert results["H-CL-14"]["status"] == "UNKNOWN"
    assert "210987654321" in results["H-CL-14"]["evidence"]
    assert results["H-CL-15"]["status"] == "UNKNOWN"
    assert "210987654321" in results["H-CL-15"]["evidence"]
    # A CI permission on the local trail still fails H-CL-15.
    results = _audit_results(runner_without_local_data("audit_put_event_selectors"))
    assert results["H-CL-15"]["status"] == "GAP"
    assert "cloudtrail:PutEventSelectors" in results["H-CL-15"]["evidence"]


def test_central_logging_without_a_local_contributor_has_no_local_destination() -> None:
    runner = _with_org_trail(RecordedRunner("audit_put_event_selectors"))
    _response(runner, "aws-cloudtrail-get-trail-status", trail=TRAIL_ARN)["IsLogging"] = False
    logging = _audit_logging(runner)
    assert logging.owner_outside_scope == "210987654321"
    assert logging.ci_disabling_permissions == ()
    assert ("aws-s3api-get-object-lock-configuration", {"bucket": "acme-audit-logs"}) not in runner.calls


def test_external_trail_without_an_account_names_no_owner() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"] = [
        dict(_trail(runner), TrailARN="arn:aws:cloudtrail:us-east-1::trail/org-audit")
    ]
    assert _audit_logging(runner).owner_outside_scope == ""
    results = _audit_results(runner)
    assert results["H-CL-13"]["status"] == "UNKNOWN"
    assert results["H-CL-13"]["evidence"] == "central owner not identified"


def test_trail_that_does_not_log_publishing_writes_is_not_a_destination() -> None:
    runner = RecordedRunner()
    stale_arn = "arn:aws:cloudtrail:us-west-2:123456789012:trail/acme-stale"
    stale = dict(_trail(runner), Name="acme-stale", S3BucketName="acme-stale-logs", TrailARN=stale_arn)
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"].append(stale)
    runner.responses[_key("aws-cloudtrail-get-trail-status", {"trail": stale_arn})] = {
        "result": {"IsLogging": False}
    }
    stale_selectors = copy.deepcopy(_selectors(runner))
    stale_selectors["TrailARN"] = stale_arn
    stale_selectors["EventSelectors"][0]["IncludeManagementEvents"] = False
    runner.responses[_key("aws-cloudtrail-get-event-selectors", {"trail": stale_arn})] = {
        "result": stale_selectors
    }
    assert _audit_logging(runner) == load_scenario("pinned_trust").snapshot.audit_logging
    assert ("aws-s3api-get-object-lock-configuration", {"bucket": "acme-stale-logs"}) not in runner.calls


def test_mutable_local_destination_with_an_org_trail_is_unknown_naming_its_owner() -> None:
    results = _audit_results(_with_org_trail(RecordedRunner("audit_governance_lock")))
    assert results["H-CL-14"]["status"] == "PASS"
    assert results["H-CL-15"]["status"] == "UNKNOWN"
    assert "210987654321" in results["H-CL-15"]["evidence"]
    # Without the org trail, the same mutable local bucket is a GAP.
    assert _audit_results(RecordedRunner("audit_governance_lock"))["H-CL-15"]["status"] == "GAP"


def test_unscoped_delete_object_version_grant_fails_hcl15() -> None:
    runner = RecordedRunner("ci_can_delete_versions")
    document = _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]
    document["Statement"][1]["Resource"] = "*"
    assert _audit_logging(runner).ci_disabling_permissions == ("s3:Delete*",)
    runner = RecordedRunner("ci_can_delete_versions")
    _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]["Statement"][1]["Resource"] = "*"
    result = _audit_results(runner)["H-CL-15"]
    assert result["status"] == "GAP"
    assert "s3:Delete*" in result["evidence"]


def test_trail_list_without_trail_list_is_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-cloudtrail-describe-trails", {})] = {"result": {}}
    assert _audit_logging(runner) == Unknown("cloudtrail.trails: response has no trailList")


def test_truncated_trail_list_is_unknown() -> None:
    logging = _audit_logging(RecordedRunner("audit_truncated"))
    assert logging == Unknown("paginated AWS response was incomplete")
    assert _audit_statuses(RecordedRunner("audit_truncated"))["H-CL-13"] == "UNKNOWN"


def test_denied_trail_reads_are_unknown() -> None:
    runner = RecordedRunner()
    runner.responses[_key("aws-cloudtrail-describe-trails", {})] = {
        "error": {"code": "AccessDeniedException", "message": "not authorized"}
    }
    assert _audit_logging(runner) == Unknown("cloudtrail.trails permission denied")

    runner = RecordedRunner()
    runner.responses[_key("aws-cloudtrail-get-event-selectors", {"trail": TRAIL_ARN})] = {
        "error": {"code": "AccessDeniedException", "message": "not authorized"}
    }
    logging = _audit_logging(runner)
    assert isinstance(logging.management_all_regions, Unknown)
    assert isinstance(logging.publishing_writes_logged, Unknown)
    assert _audit_statuses(runner)["H-CL-13"] == "UNKNOWN"


def test_no_trail_fails_every_audit_measure() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"] = []
    logging = _audit_logging(runner)
    assert logging.management_all_regions is False
    assert logging.publishing_writes_logged is False
    assert logging.destination_immutable is False
    assert set(_audit_statuses(runner).values()) == {"GAP"}


def test_publishing_bucket_needs_a_write_data_selector() -> None:
    runner = RecordedRunner()
    selector = _selectors(runner)["EventSelectors"][0]
    selector["DataResources"] = [
        {"Type": "AWS::S3::Object", "Values": ["arn:aws:s3:::acme-widget-live/docs/"]}
    ]
    assert _audit_logging(runner).publishing_writes_logged is False

    runner = RecordedRunner()
    _selectors(runner)["EventSelectors"][0]["DataResources"] = [
        {"Type": "AWS::S3::Object", "Values": ["arn:aws:s3"]}
    ]
    assert _audit_logging(runner).publishing_writes_logged is True


def test_blank_publishing_targets_are_ignored() -> None:
    runner = RecordedRunner()
    _selectors(runner)["EventSelectors"][0]["DataResources"] = []
    assert _audit_logging(runner, ("", "  ")).publishing_writes_logged is True
    assert _audit_logging(RecordedRunner(), ("", "s3://acme-widget-live")).publishing_writes_logged is True


def test_advanced_event_selectors_are_read() -> None:
    advanced: list[dict[str, Any]] = [
        {
            "Name": "Management events",
            "FieldSelectors": [{"Field": "eventCategory", "Equals": ["Management"]}],
        },
        {
            "Name": "Publishing writes",
            "FieldSelectors": [
                {"Field": "eventCategory", "Equals": ["Data"]},
                {"Field": "resources.type", "Equals": ["AWS::S3::Object"]},
                {"Field": "readOnly", "Equals": ["false"]},
                {"Field": "resources.ARN", "StartsWith": ["arn:aws:s3:::acme-widget-live/"]},
            ],
        },
    ]
    runner = RecordedRunner()
    _selectors(runner).pop("EventSelectors")
    _selectors(runner)["AdvancedEventSelectors"] = copy.deepcopy(advanced)
    assert _audit_logging(runner) == load_scenario("pinned_trust").snapshot.audit_logging

    # Excluding KMS from management events, or logging only reads, is not full coverage.
    runner = RecordedRunner()
    _selectors(runner).pop("EventSelectors")
    narrowed = copy.deepcopy(advanced)
    narrowed[0]["FieldSelectors"].append({"Field": "eventSource", "NotEquals": ["kms.amazonaws.com"]})
    narrowed[1]["FieldSelectors"][2] = {"Field": "readOnly", "Equals": ["true"]}
    _selectors(runner)["AdvancedEventSelectors"] = narrowed
    logging = _audit_logging(runner)
    assert logging.management_all_regions is False
    assert logging.publishing_writes_logged is False


def test_separate_data_trail_destination_must_also_be_immutable() -> None:
    runner = RecordedRunner()
    data_arn = "arn:aws:cloudtrail:us-west-2:123456789012:trail/acme-data"
    management_selector = _selectors(runner)["EventSelectors"][0]
    management_selector["DataResources"] = []
    data_trail = dict(_trail(runner), Name="acme-data", S3BucketName="acme-data-logs", TrailARN=data_arn)
    _response(runner, "aws-cloudtrail-describe-trails")["trailList"].append(data_trail)
    runner.responses[_key("aws-cloudtrail-get-trail-status", {"trail": data_arn})] = {
        "result": {"IsLogging": True}
    }
    runner.responses[_key("aws-cloudtrail-get-event-selectors", {"trail": data_arn})] = {
        "result": {
            "TrailARN": data_arn,
            "EventSelectors": [
                {
                    "ReadWriteType": "WriteOnly",
                    "IncludeManagementEvents": False,
                    "DataResources": [
                        {"Type": "AWS::S3::Object", "Values": ["arn:aws:s3:::acme-widget-live/"]}
                    ],
                    "ExcludeManagementEventSources": [],
                }
            ],
        }
    }
    runner.responses[_key("aws-s3api-get-object-lock-configuration", {"bucket": "acme-data-logs"})] = {
        "error": {"code": "ObjectLockConfigurationNotFoundError", "message": "not configured"}
    }
    runner.responses[_key("aws-s3api-get-bucket-versioning", {"bucket": "acme-data-logs"})] = {
        "result": {"Status": "Enabled"}
    }
    runner.responses[_key("aws-s3api-get-bucket-policy", {"bucket": "acme-data-logs"})] = {
        "error": {"code": "NoSuchBucketPolicy", "message": "The bucket policy does not exist"}
    }
    logging = _audit_logging(runner)
    assert logging.publishing_writes_logged is True
    assert logging.management_all_regions is True
    assert logging.destination_immutable is False


def test_audit_logging_needs_the_selected_account() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-roles")["Roles"] = []
    assert _audit_logging(runner) == Unknown("the selected AWS account is not known")
    adapter = _adapter(RecordedRunner(), account_id="123456789012")
    adapter.discover_ci_identities("acme/widget")
    assert adapter.get_audit_logging(PUBLISHING) == load_scenario("pinned_trust").snapshot.audit_logging


# ---- bucket policies of the log and publishing buckets (H-CL-15) ----------------

ROLE_ARN = "arn:aws:iam::123456789012:role/github/publish"


def _bucket_policy(*statements: dict[str, Any]) -> dict[str, Any]:
    return {"result": {"Policy": json.dumps({"Version": "2012-10-17", "Statement": list(statements)})}}


def _grant(
    action: Any, principal: Any = None, bucket: str = "acme-audit-logs", **extra: Any
) -> dict[str, Any]:
    return {
        "Effect": "Allow",
        "Principal": {"AWS": ROLE_ARN} if principal is None else principal,
        "Action": action,
        "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
        **extra,
    }


def _with_bucket_policy(bucket: str, response: dict[str, Any]) -> RecordedRunner:
    runner = RecordedRunner()
    runner.responses[_key("aws-s3api-get-bucket-policy", {"bucket": bucket})] = response
    return runner


def _replayed_policy_logging(replay: Any) -> Any:
    """Audit logging with the bucket-policy reads replayed and every other read recorded."""
    recorded = RecordedRunner()

    def runner(operation: str, params: Mapping[str, str]) -> object:
        if operation == "aws-s3api-get-bucket-policy":
            return replay(operation, params)
        return recorded(operation, params)

    adapter = aws_module.AwsAdapter(runner, iam_users_by_identity={"publish": ("publish",)})
    adapter.discover_ci_identities("acme/widget")
    return adapter.get_audit_logging(PUBLISHING)


def test_replayed_no_such_bucket_policy_is_no_extra_grant(tmp_path: Path) -> None:
    from repo_hardening.cloud.replay import ReplayRunner, SavedReads

    # The batch saved the code before redaction cut the stderr.
    reads = [
        {
            "op": "aws-s3api-get-bucket-policy",
            "params": {"bucket": bucket},
            "ok": False,
            "exit": 254,
            "code": "NoSuchBucketPolicy",
            "stderr": "An error occurred ([redacted]\n",
        }
        for bucket in ("acme-audit-logs",)
    ]
    path = tmp_path / "cloud-aws-123456789012-r1.json"
    path.write_text(
        json.dumps({"version": 1, "provider": "aws", "scope": "123456789012", "reads": reads}),
        encoding="utf-8",
    )
    replay = ReplayRunner(SavedReads.load([path], "aws", "123456789012"), "aws")
    logging = _replayed_policy_logging(replay)
    assert logging.ci_disabling_permissions == ()
    assert logging == load_scenario("pinned_trust").snapshot.audit_logging
    assert replay.missing == []


@pytest.mark.parametrize(
    ("bucket", "statement", "listed"),
    [
        ("acme-audit-logs", _grant("s3:DeleteObject"), "s3:DeleteObject"),
        ("acme-audit-logs", _grant("s3:PutBucketPolicy"), "s3:PutBucketPolicy"),
        (
            "acme-audit-logs",
            _grant(["s3:GetObject", "s3:PutLifecycleConfiguration"]),
            "s3:PutLifecycleConfiguration",
        ),
        ("acme-audit-logs", _grant("s3:*"), "s3:DeleteObject"),
        ("acme-audit-logs", _grant("*"), "s3:PutBucketPolicy"),
        ("acme-audit-logs", _grant("s3:Delete*"), "s3:DeleteObject"),
        ("acme-audit-logs", _grant("s3:Put*"), "s3:PutLifecycleConfiguration"),
        ("acme-audit-logs", _grant("s3:DeleteObject", "*"), "s3:DeleteObject"),
        ("acme-audit-logs", _grant("s3:DeleteObject", {"AWS": "*"}), "s3:DeleteObject"),
        ("acme-audit-logs", _grant("s3:DeleteObject", {"AWS": ["AROAXAMPLEPUBLISH"]}), "s3:DeleteObject"),
        (
            "acme-audit-logs",
            _grant("s3:DeleteObject", {"AWS": "arn:aws:sts::123456789012:assumed-role/publish/gha-run"}),
            "s3:DeleteObject",
        ),
        # A condition may narrow the grant, but the audit cannot tell when it holds.
        (
            "acme-audit-logs",
            _grant("s3:DeleteObject", Condition={"StringEquals": {"aws:SourceVpc": "vpc-1"}}),
            "s3:DeleteObject",
        ),
        (
            "acme-audit-logs",
            {
                "Effect": "Allow",
                "Principal": "*",
                "Action": "s3:DeleteObject",
                "Resource": "arn:aws:s3:::acme-audit-logs/AWSLogs/*",
            },
            "s3:DeleteObject",
        ),
    ],
)
def test_bucket_policy_granting_delete_to_ci_is_a_gap(
    bucket: str, statement: dict[str, Any], listed: str
) -> None:
    runner = _with_bucket_policy(bucket, _bucket_policy(statement))
    permissions = _audit_logging(runner).ci_disabling_permissions
    assert isinstance(permissions, tuple)
    assert any(permission.startswith(listed) and bucket in permission for permission in permissions)
    assert _audit_statuses(_with_bucket_policy(bucket, _bucket_policy(statement)))["H-CL-15"] == "GAP"


@pytest.mark.parametrize(
    "statement",
    [
        # Another principal, a read-only grant, or a grant on another bucket.
        _grant("s3:DeleteObject", {"AWS": "arn:aws:iam::123456789012:role/auditor"}),
        _grant("s3:DeleteObject", {"Service": "cloudtrail.amazonaws.com"}),
        # The account principal delegates to identity policies, which are judged separately.
        _grant("s3:DeleteObject", {"AWS": "123456789012"}),
        _grant("s3:DeleteObject", {"AWS": "arn:aws:iam::123456789012:root"}),
        _grant(["s3:GetObject", "s3:PutObject"]),
        _grant("s3:DeleteObject", bucket="acme-other"),
        # A Deny never grants.
        {**_grant("s3:DeleteObject"), "Effect": "Deny"},
    ],
)
def test_bucket_policy_without_a_ci_grant_adds_nothing(statement: dict[str, Any]) -> None:
    runner = _with_bucket_policy("acme-audit-logs", _bucket_policy(statement))
    assert _audit_logging(runner).ci_disabling_permissions == ()


def test_unconditional_deny_cancels_a_bucket_policy_grant() -> None:
    deny = {**_grant("s3:DeleteObject", "*"), "Effect": "Deny"}
    runner = _with_bucket_policy("acme-audit-logs", _bucket_policy(_grant("s3:DeleteObject"), deny))
    assert _audit_logging(runner).ci_disabling_permissions == ()
    # A conditional Deny may not apply: the grant stands.
    conditional = {**deny, "Condition": {"Bool": {"aws:SecureTransport": "false"}}}
    runner = _with_bucket_policy("acme-audit-logs", _bucket_policy(_grant("s3:DeleteObject"), conditional))
    assert _audit_logging(runner).ci_disabling_permissions != ()


@pytest.mark.parametrize(
    "response",
    [
        {"error": {"code": "AccessDenied", "message": "Access Denied"}},
        {"error": {"code": "Throttling", "message": "Rate exceeded"}},
        {"result": {"Policy": "{not json"}},
        {"result": {}},
    ],
)
def test_unreadable_bucket_policy_is_unknown(response: dict[str, Any]) -> None:
    runner = _with_bucket_policy("acme-audit-logs", response)
    permissions = _audit_logging(runner).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert "acme-audit-logs" in permissions.reason
    assert _audit_statuses(_with_bucket_policy("acme-audit-logs", response))["H-CL-15"] == "UNKNOWN"


def test_unread_bucket_policy_is_unknown_naming_the_read(tmp_path: Path) -> None:
    from repo_hardening.cloud.replay import NOT_READ, ReplayRunner, SavedReads

    path = tmp_path / "cloud-aws-123456789012-r1.json"
    path.write_text(json.dumps({"version": 1, "provider": "aws", "scope": "123456789012", "reads": []}))
    replay = ReplayRunner(SavedReads.load([path], "aws", "123456789012"), "aws")
    permissions = _replayed_policy_logging(replay).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert f"{NOT_READ}: aws-s3api-get-bucket-policy" in permissions.reason
    assert ("aws-s3api-get-bucket-policy", {"bucket": "acme-audit-logs"}) in replay.missing


def test_a_listed_permission_outweighs_an_unreadable_one() -> None:
    unread = Unknown("the bucket policy of acme-audit-logs permission denied")
    assert aws_module._merge_permissions((), ("s3:DeleteObject on acme-audit-logs (bucket policy)",)) == (
        "s3:DeleteObject on acme-audit-logs (bucket policy)",
    )
    assert aws_module._merge_permissions(("s3:Delete*",), unread) == ("s3:Delete*",)
    assert aws_module._merge_permissions((), unread) == unread
    assert aws_module._merge_permissions((), ()) == ()


def test_publishing_bucket_policy_is_not_judged_or_read() -> None:
    # CI deploys to the publishing bucket and may legitimately delete objects there.
    runner = _with_bucket_policy(
        "acme-widget-live", _bucket_policy(_grant("s3:DeleteObject", bucket="acme-widget-live"))
    )
    assert _audit_logging(runner).ci_disabling_permissions == ()
    assert ("aws-s3api-get-bucket-policy", {"bucket": "acme-widget-live"}) not in runner.calls
    assert ("aws-s3api-get-bucket-policy", {"bucket": "acme-audit-logs"}) in runner.calls
    runner = _with_bucket_policy(
        "acme-widget-live", _bucket_policy(_grant("s3:DeleteObject", bucket="acme-widget-live"))
    )
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"


def test_identity_policy_lifecycle_grant_on_the_log_bucket_fails_hcl15() -> None:
    runner = RecordedRunner()
    document = _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]
    document["Statement"].append(
        {
            "Effect": "Allow",
            "Action": "s3:PutLifecycleConfiguration",
            "Resource": "arn:aws:s3:::acme-audit-logs",
        }
    )
    assert _audit_logging(runner).ci_disabling_permissions == ("s3:PutLifecycleConfiguration",)
    runner = RecordedRunner()
    _response(
        runner,
        "aws-iam-get-policy-version",
        policy_arn="arn:aws:iam::123456789012:policy/widget-publish",
        version="v3",
    )["PolicyVersion"]["Document"]["Statement"].append(
        {
            "Effect": "Allow",
            "Action": "s3:PutLifecycleConfiguration",
            "Resource": "arn:aws:s3:::acme-audit-logs",
        }
    )
    assert _audit_statuses(runner)["H-CL-15"] == "GAP"


def _replayed_null(tmp_path: Path, op: str) -> aws_module.AwsAdapter:
    """An adapter whose ``op`` read replays a saved ``output: null``; every other read is recorded."""
    from repo_hardening.cloud.replay import ReplayRunner, SavedReads

    path = tmp_path / "cloud-aws-123456789012-r1.json"
    reads = [{"op": op, "params": {}, "ok": True, "output": None}]
    path.write_text(json.dumps({"version": 1, "provider": "aws", "scope": "123456789012", "reads": reads}))
    replay = ReplayRunner(SavedReads.load([path], "aws", "123456789012"), "aws")
    recorded = RecordedRunner()

    def runner(operation: str, params: Mapping[str, str]) -> object:
        if operation == op:
            return replay(operation, params)
        return recorded(operation, params)

    return aws_module.AwsAdapter(runner, iam_users_by_identity={"publish": ("publish",)})


def test_replayed_null_role_list_is_unknown_naming_the_read(tmp_path: Path) -> None:
    adapter = _replayed_null(tmp_path, "aws-iam-list-roles")
    assert adapter.discover_ci_identities("acme/widget") == Unknown(
        "aws-iam-list-roles returned no JSON object"
    )


def test_replayed_null_trail_list_is_unknown_naming_the_read(tmp_path: Path) -> None:
    adapter = _replayed_null(tmp_path, "aws-cloudtrail-describe-trails")
    adapter.discover_ci_identities("acme/widget")
    logging = adapter.get_audit_logging(PUBLISHING)
    assert isinstance(logging, Unknown)
    assert "aws-cloudtrail-describe-trails returned no JSON object" in logging.reason


def _not_principal(effect: str) -> dict[str, Any]:
    statement = {**_grant("s3:DeleteObject"), "Effect": effect, "NotPrincipal": {"AWS": ROLE_ARN}}
    del statement["Principal"]
    return statement


def test_allow_with_not_principal_covers_the_ci_identity() -> None:
    # AWS matches NotPrincipal against the session ARN, so naming the role excludes nothing.
    runner = _with_bucket_policy("acme-audit-logs", _bucket_policy(_not_principal("Allow")))
    assert _audit_logging(runner).ci_disabling_permissions == (
        "s3:DeleteObject on acme-audit-logs (bucket policy)",
    )


def test_deny_with_not_principal_never_cancels_a_grant() -> None:
    other = {**_not_principal("Deny"), "NotPrincipal": {"AWS": "arn:aws:iam::123456789012:role/auditor"}}
    runner = _with_bucket_policy("acme-audit-logs", _bucket_policy(_grant("s3:DeleteObject"), other))
    assert _audit_logging(runner).ci_disabling_permissions == (
        "s3:DeleteObject on acme-audit-logs (bucket policy)",
    )


def test_session_principal_uses_the_role_partition() -> None:
    gov_arn = "arn:aws-us-gov:iam::123456789012:role/github/publish"
    session = "arn:aws-us-gov:sts::123456789012:assumed-role/publish/gha-run"
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-roles")["Roles"][0]["Arn"] = gov_arn
    adapter = _adapter(runner)
    discovered = adapter.discover_ci_identities("acme/widget")
    assert isinstance(discovered, tuple)
    (identity,) = discovered
    principals = adapter._ci_principals(identity)
    assert principals.named_by(session)
    assert not principals.named_by("arn:aws:sts::123456789012:assumed-role/publish/gha-run")


def test_catalogue_operations_pin_what_the_adapter_calls() -> None:
    called: set[str] = set()
    for name in scenario_names():
        runner = RecordedRunner(name)
        _assert_aws_adapter_conforms(
            _adapter(runner), load_scenario(name, provider_scenario=AWS_SCENARIO_OVERLAYS.get(name))
        )
        called.update(operation for operation, _ in runner.calls)
    assert called <= aws_module.CATALOGUE_OPERATIONS
    assert called == aws_module.CATALOGUE_OPERATIONS


def test_every_provider_catalogue_entry_is_a_vetted_operation() -> None:
    cloud = pytest.importorskip("vetted_ops.cloud")
    from repo_hardening.cloud import azure, gcp

    for module in (aws_module, gcp, azure):
        assert module.CATALOGUE_OPERATIONS <= set(cloud.OPS)


def _hcl15(adapter: aws_module.AwsAdapter) -> dict[str, str]:
    return evaluate_measure("H-CL-15", collect_snapshot(adapter, "acme/widget", PUBLISHING))


def test_iam_user_only_ci_does_not_pass_hcl15() -> None:
    runner = RecordedRunner()
    _response(runner, "aws-iam-list-roles")["Roles"] = []
    result = _hcl15(
        aws_module.AwsAdapter(
            runner, iam_users_by_identity={"release": ("ci-user",)}, account_id="123456789012"
        )
    )
    assert result["status"] == "UNKNOWN"
    assert "release" in result["evidence"]


def test_configured_aws_identity_missing_from_discovery_does_not_pass_hcl15() -> None:
    def result(**kwargs: Any) -> dict[str, str]:
        return _hcl15(aws_module.AwsAdapter(RecordedRunner(), account_id="123456789012", **kwargs))

    assert result()["status"] == "PASS"
    for kwargs in (
        {"iam_users_by_identity": {"release": ("ci-user",)}},
        {"ci_identities": ("release",)},
        {"ci_identities": ("arn:aws:iam::123456789012:role/ci/release",)},
        # An IAM user is no role, whatever its name, and an account outside the audit has no own run.
        {"ci_identities": ("arn:aws:iam::123456789012:user/publish-release",)},
        {"ci_identities": ("arn:aws:iam::123456789012:user/release/publish",)},
        {"ci_identities": ("arn:aws:iam::210987654321:role/release",)},
        {"iam_users_by_identity": {"arn:aws:iam::210987654321:role/release": ("ci-user",)}},
    ):
        outcome = result(**kwargs)
        assert outcome["status"] == "UNKNOWN"
        assert "release" in outcome["evidence"]
    # The discovered role, by name or ARN, and another audited account's role leave nothing out.
    for name in (
        "publish",
        "arn:aws:iam::123456789012:role/publish",
        "arn:aws:iam::123456789012:role/github/publish",
        "arn:aws:sts::123456789012:assumed-role/publish/gha",
        "arn:aws:iam::210987654321:role/release",
    ):
        audited = ("123456789012", "210987654321")
        assert result(ci_identities=(name,), audited_accounts=audited)["status"] == "PASS"


def test_iam_user_with_an_access_key_does_not_pass_hcl15() -> None:
    # The user's own policies have no catalogue read, so what its key can do is not known.
    permissions = _audit_logging(RecordedRunner("static_key")).ci_disabling_permissions
    assert isinstance(permissions, Unknown)
    assert "publish" in permissions.reason
    assert _audit_statuses(RecordedRunner("static_key"))["H-CL-15"] == "UNKNOWN"


@pytest.mark.parametrize(
    "key", ["publish", " publish ", "arn:aws:iam::123456789012:role/github/publish"], ids=str.strip
)
def test_iam_users_are_found_under_the_role_name_or_arn(key: str) -> None:
    adapter = aws_module.AwsAdapter(
        RecordedRunner("static_key"), iam_users_by_identity={key: ("publish",)}, account_id="123456789012"
    )
    snapshot = collect_snapshot(adapter, "acme/widget", PUBLISHING)
    assert evaluate_measure("H-CL-01", snapshot)["status"] == "GAP"
    assert evaluate_measure("H-CL-15", snapshot)["status"] == "UNKNOWN"


def test_iam_users_of_a_same_named_role_elsewhere_are_not_this_roles() -> None:
    adapter = aws_module.AwsAdapter(
        RecordedRunner("static_key"),
        iam_users_by_identity={"arn:aws:iam::210987654321:role/publish": ("publish",)},
        account_id="123456789012",
        audited_accounts=("123456789012", "210987654321"),
    )
    adapter.discover_ci_identities("acme/widget")
    assert isinstance(adapter.get_static_credentials(_identity()), Unknown)
    assert adapter.undiscovered_identities() == ()


OWN_ROLE = "arn:aws:iam::123456789012:role/github/publish"
OTHER_ROLE = "arn:aws:iam::123456789012:role/deploy"
LOG_DENY = [
    {
        "Effect": "Deny",
        "Action": ["s3:Delete*", "s3:PutBucket*", "s3:PutLifecycleConfiguration"],
        "Resource": ["arn:aws:s3:::acme-audit-logs", "arn:aws:s3:::acme-audit-logs/*"],
    },
    {
        "Effect": "Deny",
        "Action": [
            "cloudtrail:StopLogging",
            "cloudtrail:DeleteTrail",
            "cloudtrail:UpdateTrail",
            "cloudtrail:PutEventSelectors",
        ],
        "Resource": "*",
    },
]
OWN_DENY = {
    "Effect": "Deny",
    "Action": [
        "iam:AttachRolePolicy",
        "iam:DeleteRolePolicy",
        "iam:DetachRolePolicy",
        "iam:PutRolePolicy",
    ],
    "Resource": [OWN_ROLE],
}


def _allow(action: str | list[str], resource: str | list[str] = "*", **extra: Any) -> dict[str, Any]:
    return {"Effect": "Allow", "Action": action, "Resource": resource, **extra}


def _with_statements(*statements: Any) -> RecordedRunner:
    runner = RecordedRunner()
    inline = _response(runner, "aws-iam-get-role-policy", role="publish", policy="deny-unused-services")
    inline["PolicyDocument"]["Statement"].extend(statements)
    return runner


def _add_role(runner: RecordedRunner, name: str, *statements: Any) -> None:
    for operation, params, result in (
        ("aws-iam-list-attached-role-policies", {}, {"AttachedPolicies": []}),
        ("aws-iam-list-role-policies", {}, {"PolicyNames": ["own"]}),
        ("aws-iam-get-role-policy", {"policy": "own"}, {"PolicyDocument": {"Statement": list(statements)}}),
        ("aws-iam-get-role", {}, {"Role": {"Arn": f"arn:aws:iam::123456789012:role/{name}"}}),
    ):
        runner.responses[_key(operation, {"role": name, **params})] = {"result": result}


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        (_allow("iam:*"), "GAP"),
        (_allow("iam:PutRolePolicy"), "GAP"),
        (_allow("iam:Attach*", OWN_ROLE), "GAP"),
        (_allow("iam:PutRolePolicy", "arn:aws:iam::${aws:PrincipalAccount}:role/github/publish"), "GAP"),
        (_allow("iam:CreatePolicyVersion", "arn:aws:iam::123456789012:policy/widget-publish"), "GAP"),
        ({"Effect": "Allow", "NotAction": "ec2:*", "Resource": OWN_ROLE}, "GAP"),
        # What another identity is and may do decides these.
        (_allow("iam:PutRolePolicy", OWN_ROLE, Condition={"StringEquals": {"aws:x": "y"}}), "UNKNOWN"),
        (_allow("iam:PutRolePolicy", "arn:aws:iam::123456789012:role/app-*"), "UNKNOWN"),
        (_allow("iam:UpdateAssumeRolePolicy", OTHER_ROLE), "UNKNOWN"),
        (_allow("iam:SetDefaultPolicyVersion"), "UNKNOWN"),
        (_allow("iam:CreateAccessKey"), "UNKNOWN"),
        (_allow("iam:AddUserToGroup"), "UNKNOWN"),
        (_allow("sts:AssumeRole"), "UNKNOWN"),
        (_allow("sts:*"), "UNKNOWN"),
        (_allow("sts:AssumeRole", "arn:aws:iam::123456789012:role/cdk-*"), "UNKNOWN"),
        (_allow("sts:AssumeRole", "arn:aws:iam::210987654321:role/deploy"), "UNKNOWN"),
        (_allow("iam:PassRole"), "UNKNOWN"),
        # Reads, other resources and other services reach nothing.
        (_allow(["iam:Get*", "iam:List*", "sts:GetCallerIdentity", "sts:TagSession"]), "PASS"),
        (_allow("iam:UpdateAssumeRolePolicy", OWN_ROLE), "PASS"),
        (_allow("iam:DeleteRolePolicy", OWN_ROLE), "PASS"),
        (_allow("iam:PutRolePolicy", "arn:aws:iam::210987654321:role/publish"), "PASS"),
        (_allow("iam:PassRole", "arn:aws:iam::210987654321:role/deploy"), "PASS"),
        (_allow("ecr:*"), "PASS"),
    ],
)
def test_iam_and_sts_grants_decide_hcl15(statement: dict[str, Any], expected: str) -> None:
    assert _audit_statuses(_with_statements(statement))["H-CL-15"] == expected


def test_a_named_role_ci_may_use_is_judged_by_its_own_policies() -> None:
    harmless = _allow("lambda:UpdateFunctionCode", "arn:aws:lambda:us-west-2:123456789012:function:widget")
    stops = _allow("cloudtrail:StopLogging")

    def status(action: str, *statements: Any) -> str:
        runner = _with_statements(_allow(action, OTHER_ROLE))
        _add_role(runner, "deploy", *statements)
        _add_role(runner, "admin", stops)
        _add_role(runner, "loop", _allow("sts:AssumeRole", OTHER_ROLE))
        return _audit_statuses(runner)["H-CL-15"]

    account = "arn:aws:iam::123456789012:role"
    for action in ("sts:AssumeRole", "iam:PassRole"):
        assert status(action, harmless) == "PASS"
        assert status(action, stops) == "UNKNOWN"
        assert status(action, stops, *LOG_DENY) == "PASS"
        assert status(action, _allow("iam:PutRolePolicy", OTHER_ROLE)) == "UNKNOWN"
        # One role further, and a circle of roles.
        assert status(action, _allow("sts:AssumeRole", f"{account}/admin")) == "UNKNOWN"
        assert status(action, _allow("sts:AssumeRole", f"{account}/loop")) == "PASS"
        # A role whose policies cannot be read.
        assert status(action, _allow("sts:AssumeRole", f"{account}/unread")) == "UNKNOWN"


def test_an_explicit_deny_counts_only_while_ci_cannot_remove_it() -> None:
    broad = _allow(["s3:*", "cloudtrail:*"])

    def status(*statements: Any) -> str:
        return _audit_statuses(_with_statements(*statements))["H-CL-15"]

    assert status(broad, *LOG_DENY) == "PASS"
    assert status(broad, *LOG_DENY, _allow("iam:DeleteRolePolicy", OWN_ROLE)) == "UNKNOWN"
    assert status(broad, *LOG_DENY, _allow("iam:PutRolePolicy", OWN_ROLE)) == "UNKNOWN"
    every = ["iam:DeleteRolePolicy", "iam:DetachRolePolicy", "iam:PutRolePolicy", "iam:AttachRolePolicy"]
    assert status(broad, *LOG_DENY, _allow(every, OWN_ROLE), OWN_DENY) == "PASS"


def test_a_permissions_boundary_leaves_own_policy_changes_unknown() -> None:
    runner = _with_statements(_allow("iam:PutRolePolicy", OWN_ROLE))
    role = _response(runner, "aws-iam-get-role", role="publish")["Role"]
    role["PermissionsBoundary"] = {"PermissionsBoundaryArn": "arn:aws:iam::123456789012:policy/ci"}
    assert _audit_statuses(runner)["H-CL-15"] == "UNKNOWN"


CI_SESSION = "arn:aws:sts::123456789012:assumed-role/publish/gha"
STOPS_LOGGING = _allow("cloudtrail:StopLogging")
CONDITION = {"StringEquals": {"sts:ExternalId": "x"}}


def _trust(
    principal: Any, effect: str = "Allow", action: str = "sts:AssumeRole", **extra: Any
) -> dict[str, Any]:
    return {"Effect": effect, "Principal": principal, "Action": action, **extra}


def _add_trusting_role(runner: RecordedRunner, name: str, trust: list[dict[str, Any]], *own: Any) -> None:
    """A role of the account, as the role list and its own reads give it."""
    _add_role(runner, name, *own)
    _response(runner, "aws-iam-list-roles")["Roles"].append(
        {
            "RoleName": name,
            "Arn": f"arn:aws:iam::123456789012:role/{name}",
            "AssumeRolePolicyDocument": {"Statement": trust},
        }
    )


@pytest.mark.parametrize(
    ("trust", "expected"),
    [
        ([_trust({"AWS": OWN_ROLE})], "GAP"),
        ([_trust({"AWS": ["arn:aws:iam::123456789012:root", CI_SESSION]})], "GAP"),
        ([_trust({"AWS": "*"})], "GAP"),
        ([_trust("*", action="sts:*")], "GAP"),
        ([_trust({"AWS": OWN_ROLE}, Condition=CONDITION)], "UNKNOWN"),
        ([_trust({"AWS": OWN_ROLE}), _trust("*", "Deny", Condition=CONDITION)], "GAP"),
        ([_trust({"AWS": OWN_ROLE}), _trust({"AWS": CI_SESSION}, "Deny")], "GAP"),
        ([{"Effect": "Allow", "Principal": {"AWS": OWN_ROLE}, "NotAction": "sts:TagSession"}], "GAP"),
        # The account itself needs a grant to CI, and these name somebody else or let nobody in.
        ([_trust({"AWS": "arn:aws:iam::123456789012:root"})], "PASS"),
        ([_trust({"AWS": "123456789012"})], "PASS"),
        ([_trust({"AWS": "arn:aws:iam::123456789012:role/github/publish-docs"})], "PASS"),
        ([_trust({"Service": "ecs-tasks.amazonaws.com"})], "PASS"),
        ([_trust({"AWS": OWN_ROLE}, action="sts:TagSession")], "PASS"),
        ([_trust({"AWS": OWN_ROLE}), _trust({"AWS": OWN_ROLE}, "Deny")], "PASS"),
        # A Deny for the account covers its roles.
        ([_trust({"AWS": OWN_ROLE}), _trust({"AWS": "arn:aws:iam::123456789012:root"}, "Deny")], "PASS"),
        ([_trust({"AWS": OWN_ROLE}), _trust({"AWS": "123456789012"}, "Deny")], "PASS"),
        ([_trust({"AWS": OWN_ROLE}), _trust({"AWS": "210987654321"}, "Deny")], "GAP"),
    ],
)
def test_a_role_whose_trust_names_ci_needs_no_grant(trust: list[dict[str, Any]], expected: str) -> None:
    runner = RecordedRunner()
    _add_trusting_role(runner, "admin", trust, STOPS_LOGGING)
    assert _audit_statuses(runner)["H-CL-15"] == expected
    # A role that cannot change the logging may trust CI.
    runner = RecordedRunner()
    _add_trusting_role(runner, "deploy", trust, _allow("ecs:UpdateService"))
    assert _audit_statuses(runner)["H-CL-15"] == "PASS"


def test_a_trusting_role_is_followed_and_an_sts_deny_on_ci_counts() -> None:
    def status(*statements: Any, boundary: bool = False) -> str:
        runner = _with_statements(*statements)
        if boundary:
            role = _response(runner, "aws-iam-get-role", role="publish")["Role"]
            role["PermissionsBoundary"] = {"PermissionsBoundaryArn": "arn:aws:iam::123456789012:policy/ci"}
        _add_trusting_role(runner, "deploy", [_trust({"AWS": OWN_ROLE})], _allow("ecs:UpdateService"))
        _add_trusting_role(runner, "admin", [_trust({"AWS": OTHER_ROLE})], STOPS_LOGGING)
        return _audit_statuses(runner)["H-CL-15"]

    deny = {"Effect": "Deny", "Action": "sts:AssumeRole", "Resource": OTHER_ROLE}
    assert status() == "GAP"
    assert status(boundary=True) == "UNKNOWN"
    assert status(deny) == "PASS"
    assert status({**deny, "Resource": "*"}) == "PASS"
    assert status({**deny, "Condition": CONDITION}) == "GAP"
    # A doubt elsewhere does not hide it.
    assert status(_allow("iam:CreateAccessKey")) == "GAP"


@pytest.mark.parametrize("action", ["iam:DeleteRolePolicy", "iam:DetachRolePolicy"])
def test_a_deny_on_a_role_ci_may_use_counts_only_while_ci_cannot_remove_it(action: str) -> None:
    def status(*statements: Any) -> str:
        runner = _with_statements(_allow("sts:AssumeRole", OTHER_ROLE), *statements)
        _add_role(runner, "deploy", _allow(["s3:*", "cloudtrail:*"]), *LOG_DENY)
        return _audit_statuses(runner)["H-CL-15"]

    assert status() == "PASS"
    assert status(_allow(action, OTHER_ROLE)) == "UNKNOWN"
    assert (
        status(_allow(action, OTHER_ROLE), {"Effect": "Deny", "Action": "iam:*", "Resource": OTHER_ROLE})
        == "PASS"
    )


ODD_NAMES = ("{{env}}-deploy", "-x", "a..b", "my role", "x" * 65)


@pytest.mark.parametrize("name", ODD_NAMES)
def test_a_role_name_no_read_accepts_is_unknown_and_never_read(name: str) -> None:
    runner = _with_statements(_allow("sts:AssumeRole", f"arn:aws:iam::123456789012:role/{name}"))
    result = _hcl15(_adapter(runner))
    assert result["status"] == "UNKNOWN"
    assert name in result["evidence"]
    assert not any(name in params.values() for _, params in _calls(runner))


def _calls(runner: RecordedRunner) -> list[tuple[str, dict[str, str]]]:
    return [(operation, dict(params)) for operation, params in runner.calls]


@pytest.mark.parametrize("name", [*ODD_NAMES, "x" * 64, "a.b", "A+=,.@_-", "deploy", "", "x\n"])
def test_the_name_check_agrees_with_the_read_catalogue(name: str) -> None:
    cloud = pytest.importorskip("vetted_ops.cloud")

    def accepted(param: str) -> bool:
        try:
            cloud.validate_param(param, name)
        except Exception:
            return False
        return True

    for param in ("role", "policy"):
        assert aws_module._readable_name(param, name) == accepted(param)


def test_a_deny_for_an_arn_in_another_case_does_not_count() -> None:
    grant = _allow("iam:PutRolePolicy", OWN_ROLE)
    deny = {"Effect": "Deny", "Action": "IAM:*", "Resource": OWN_ROLE}
    assert _audit_statuses(_with_statements(grant, deny))["H-CL-15"] == "PASS"
    deny["Resource"] = OWN_ROLE.replace("publish", "Publish")
    assert _audit_statuses(_with_statements(grant, deny))["H-CL-15"] == "GAP"


@pytest.mark.parametrize("partition", ["aws", "aws-us-gov", "aws-cn"])
def test_log_bucket_grants_are_judged_in_the_identitys_partition(partition: str) -> None:
    def permissions(*statements: Any) -> Any:
        runner = _with_statements(*statements)
        recorded = json.dumps([[*key, value] for key, value in runner.responses.items()])
        runner.responses = {
            (operation, tuple((key, value) for key, value in params)): response
            for operation, params, response in json.loads(recorded.replace("arn:aws:", f"arn:{partition}:"))
        }
        return _audit_logging(runner).ci_disabling_permissions

    assert "s3:Delete*" in permissions(_allow("s3:DeleteObject", "arn:aws:s3:::acme-audit-logs/*"))
    assert permissions(_allow("s3:DeleteObject", "arn:aws:s3:::acme-other/*")) == ()


@pytest.mark.parametrize("partition", ["aws", "aws-us-gov", "aws-cn"])
def test_a_log_bucket_policy_is_judged_in_every_partition(partition: str) -> None:
    def permissions(*effects: str) -> Any:
        runner = RecordedRunner()
        resource = "arn:aws:s3:::acme-audit-logs/*"
        policy = [
            {
                "Effect": effect,
                "Principal": {"AWS": OWN_ROLE},
                "Action": "s3:DeleteObject",
                "Resource": resource,
            }
            for effect in effects
        ]
        runner.responses[_key("aws-s3api-get-bucket-policy", {"bucket": "acme-audit-logs"})] = {
            "result": {"Policy": json.dumps({"Statement": policy})}
        }
        recorded = json.dumps([[*key, value] for key, value in runner.responses.items()])
        runner.responses = {
            (operation, tuple((key, value) for key, value in params)): response
            for operation, params, response in json.loads(recorded.replace("arn:aws:", f"arn:{partition}:"))
        }
        return _audit_logging(runner).ci_disabling_permissions

    assert permissions("Allow") == ("s3:DeleteObject on acme-audit-logs (bucket policy)",)
    assert permissions("Allow", "Deny") == ()
