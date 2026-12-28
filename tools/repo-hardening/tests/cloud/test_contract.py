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

"""Branch and adversarial tests for normalized cloud evaluation."""

from __future__ import annotations

import importlib
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime

import pytest

from .conformance.scenario import load_scenario


@pytest.fixture
def contract():
    return importlib.import_module("repo_hardening.cloud.contract")


@pytest.fixture
def baseline():
    return load_scenario("pinned_trust")


def _status(contract, scenario, measure: str) -> str:
    return contract.evaluate_measure(measure, scenario.snapshot, scenario.parameters)["status"]


def _identity_snapshot(contract, scenario, **changes):
    state = scenario.snapshot.identities[0]
    changed = replace(state, **changes)
    return replace(scenario.snapshot, identities=(changed,))


def _storage_snapshot(scenario, **changes):
    state = scenario.snapshot.storage[0]
    protection = replace(state.protection, **changes)
    return replace(scenario.snapshot, storage=(replace(state, protection=protection),))


def _trust_snapshot(contract, scenario, **changes):
    state = scenario.snapshot.identities[0]
    return _identity_snapshot(contract, scenario, trust=replace(state.trust, **changes))


def _permission_snapshot(contract, scenario, **changes):
    state = scenario.snapshot.identities[0]
    return _identity_snapshot(contract, scenario, permissions=replace(state.permissions, **changes))


def test_contract_records_are_frozen_and_use_immutable_collections(contract, baseline) -> None:
    identity = baseline.snapshot.identities[0].identity
    with pytest.raises(FrozenInstanceError):
        identity.id = "changed"
    assert isinstance(baseline.snapshot.identities, tuple)
    assert isinstance(baseline.snapshot.identities[0].trust.subjects, tuple)
    assert isinstance(baseline.snapshot.identities[0].permissions.grants, tuple)


def test_unknown_provider_null_and_never_used_are_distinct(contract) -> None:
    assert contract.UNKNOWN != None  # noqa: E711
    assert contract.NEVER_USED != None  # noqa: E711
    assert contract.NEVER_USED != contract.UNKNOWN
    assert contract.NEVER_USED == contract.NeverUsed()
    assert contract.Unknown("forbidden") != contract.Unknown("not authorized")


def test_every_decidable_rule_passes_the_hardened_baseline(contract, baseline) -> None:
    assert baseline.parameters.applied_before_workflow == {"publish": True}
    assert baseline.parameters.provider_minimum_session_seconds == {"aws": 3600}
    assert baseline.parameters.referenced_by_workflows == {"publish": True}
    assert contract.EvaluationParameters().referenced_by_workflows == {}
    results = contract.evaluate_cloud(baseline.snapshot, baseline.parameters)
    assert [result["id"] for result in results] == list(contract.DECIDABLE_MEASURES)
    assert {result["status"] for result in results} == {"PASS"}


@pytest.mark.parametrize(
    ("scenario_name", "measure"),
    [
        ("static_key", "H-CL-01"),
        ("unpinned_trust", "H-CL-02"),
        ("wildcard_write", "H-CL-03"),
        ("session_too_short", "H-CL-05"),
        ("versioning_off", "H-CL-06"),
        ("unused_identity", "H-CL-07"),
    ],
)
def test_named_scenarios_cover_gap_paths(contract, scenario_name: str, measure: str) -> None:
    scenario = load_scenario(scenario_name)
    assert _status(contract, scenario, measure) == "GAP"


def test_h_cl_01_bad_issuer_and_static_key_are_gaps(contract, baseline) -> None:
    snapshot = _trust_snapshot(contract, baseline, issuer="https://issuer.example")
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "GAP"
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "GAP"
    assert _status(contract, load_scenario("static_key"), "H-CL-01") == "GAP"


def test_h_cl_01_visible_gap_wins_over_permission_error(contract, baseline) -> None:
    snapshot = _identity_snapshot(
        contract,
        baseline,
        trust=replace(baseline.snapshot.identities[0].trust, issuer="https://issuer.example"),
        static_credentials=contract.Unknown("keys forbidden"),
    )
    result = contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)
    assert result["status"] == "GAP"
    assert "keys forbidden" in result["evidence"]


def test_h_cl_01_unreadable_whole_trust_is_unknown(contract, baseline) -> None:
    snapshot = _identity_snapshot(contract, baseline, trust=contract.Unknown("trust forbidden"))
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    "issuer",
    [
        "https://token.actions.githubusercontent.com/",
        "https://token.actions.githubusercontent.com/acme-enterprise",
    ],
)
def test_h_cl_01_and_02_accept_supported_github_issuers(contract, baseline, issuer: str) -> None:
    snapshot = _trust_snapshot(contract, baseline, issuer=issuer)
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "PASS"
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "PASS"


@pytest.mark.parametrize(
    "subjects",
    [(), ("repo:acme/widget:environment:*",), ("repo:acme/widget:ref:refs/heads/main",)],
    ids=["empty-subjects", "StringLike-wildcard", "subject-without-environment"],
)
def test_h_cl_02_rejects_unpinned_subject_shapes(contract, baseline, subjects) -> None:
    snapshot = _trust_snapshot(contract, baseline, subjects=subjects)
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "GAP"


def test_h_cl_02_rejects_empty_audiences_and_allows_unsupported_numeric_claims(contract, baseline) -> None:
    empty = _trust_snapshot(contract, baseline, audiences=())
    assert contract.evaluate_measure("H-CL-02", empty, baseline.parameters)["status"] == "GAP"
    unsupported = _trust_snapshot(contract, baseline, repository_id_pinned=None, owner_id_pinned=None)
    assert contract.evaluate_measure("H-CL-02", unsupported, baseline.parameters)["status"] == "PASS"


def test_h_cl_02_unknown_required_field_is_unknown(contract, baseline) -> None:
    snapshot = _trust_snapshot(contract, baseline, issuer=contract.Unknown("trust forbidden"))
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "UNKNOWN"

    whole_trust = _identity_snapshot(contract, baseline, trust=contract.Unknown("trust hidden"))
    assert contract.evaluate_measure("H-CL-02", whole_trust, baseline.parameters)["status"] == "UNKNOWN"

    unknown_audience = _trust_snapshot(contract, baseline, audiences=contract.Unknown("audience hidden"))
    assert contract.evaluate_measure("H-CL-02", unknown_audience, baseline.parameters)["status"] == "UNKNOWN"

    unknown_subject = _trust_snapshot(contract, baseline, subjects=contract.Unknown("subject hidden"))
    assert contract.evaluate_measure("H-CL-02", unknown_subject, baseline.parameters)["status"] == "UNKNOWN"

    unknown_pin = _trust_snapshot(
        contract, baseline, environment_pinned=contract.Unknown("environment pin hidden")
    )
    assert contract.evaluate_measure("H-CL-02", unknown_pin, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_02_accepts_custom_subjects_and_checks_explicit_numeric_ids(contract, baseline) -> None:
    subject = "repository_owner_id:123:repository_id:456:environment:release"
    snapshot = _trust_snapshot(contract, baseline, subjects=(subject,))
    unconfigured = contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)
    assert unconfigured["status"] == "UNKNOWN"
    assert unconfigured["confirm"] == "confirm the repository ID belongs to acme/widget"

    exact = replace(
        baseline.parameters,
        expected_repository_ids={"publish": "456"},
        expected_owner_ids={"publish": "123"},
    )
    assert contract.evaluate_measure("H-CL-02", snapshot, exact)["status"] == "PASS"

    wrong = replace(exact, expected_repository_ids={"publish": "999"})
    assert contract.evaluate_measure("H-CL-02", snapshot, wrong)["status"] == "GAP"

    wrong_owner = replace(exact, expected_owner_ids={"publish": "999"})
    assert contract.evaluate_measure("H-CL-02", snapshot, wrong_owner)["status"] == "GAP"

    unknown = replace(
        exact,
        expected_repository_ids={"publish": contract.Unknown("repository ID hidden")},
    )
    result = contract.evaluate_measure("H-CL-02", snapshot, unknown)
    assert result["status"] == "UNKNOWN"
    assert "repository ID hidden" in result["evidence"]


def test_h_cl_02_ignores_unknown_and_invalid_expected_ids_for_default_subject(contract, baseline) -> None:
    for value in (contract.Unknown("ID hidden"), "", "not-numeric"):
        parameters = replace(
            baseline.parameters,
            expected_repository_ids={"publish": value},
            expected_owner_ids={"publish": value},
        )
        result = contract.evaluate_measure("H-CL-02", baseline.snapshot, parameters)
        assert result["status"] == "PASS"


@pytest.mark.parametrize("mapping_name", ["expected_repository_ids", "expected_owner_ids"])
@pytest.mark.parametrize(
    "value",
    ["", "not-numeric", pytest.param("unknown", id="permission-unknown")],
    ids=["empty", "malformed", None],
)
def test_h_cl_02_guards_invalid_expected_numeric_ids_on_claim_subjects(
    contract, baseline, mapping_name: str, value: str
) -> None:
    subject = "repository_owner_id:123:repository_id:456:environment:release"
    snapshot = _trust_snapshot(contract, baseline, subjects=(subject,))
    parameters = replace(
        baseline.parameters,
        expected_repository_ids={"publish": "456"},
        expected_owner_ids={"publish": "123"},
    )
    guarded_value = contract.Unknown("ID hidden") if value == "unknown" else value
    parameters = replace(parameters, **{mapping_name: {"publish": guarded_value}})
    result = contract.evaluate_measure("H-CL-02", snapshot, parameters)
    assert result["status"] == "UNKNOWN"
    assert "expected" in result["evidence"]


def test_h_cl_02_requires_every_subject_to_name_the_snapshot_repository(contract, baseline) -> None:
    other_repo = _trust_snapshot(contract, baseline, subjects=("repo:other/widget:environment:release",))
    assert contract.evaluate_measure("H-CL-02", other_repo, baseline.parameters)["status"] == "GAP"

    unnamed = _trust_snapshot(contract, baseline, subjects=("environment:release:ref_type:branch",))
    assert contract.evaluate_measure("H-CL-02", unnamed, baseline.parameters)["status"] == "GAP"


@pytest.mark.parametrize(
    "subject",
    [
        "repo:acme/widget:environment",
        "repo:acme/widget:repo:acme/widget:environment:release",
        ":acme/widget:environment:release",
    ],
    ids=["odd-parts", "duplicate-key", "empty-key"],
)
def test_h_cl_02_rejects_malformed_subject_claim_pairs(contract, baseline, subject: str) -> None:
    snapshot = _trust_snapshot(contract, baseline, subjects=(subject,))
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "GAP"


@pytest.mark.parametrize("issuer", [None, "https://token.actions.githubusercontent.com/*"])
def test_h_cl_01_and_02_reject_non_exact_issuers(contract, baseline, issuer) -> None:
    snapshot = _trust_snapshot(contract, baseline, issuer=issuer)
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "GAP"
    assert contract.evaluate_measure("H-CL-02", snapshot, baseline.parameters)["status"] == "GAP"


def test_h_cl_03_checks_unique_purpose_and_scoped_allow_grants(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    bad_grant = contract.Grant("", (), "Deny")
    bad_permissions = replace(state.permissions, grants=(bad_grant,))
    duplicate = replace(
        state, identity=replace(state.identity, id="publish-copy"), permissions=bad_permissions
    )
    snapshot = replace(baseline.snapshot, identities=(replace(state, permissions=bad_permissions), duplicate))
    parameters = replace(
        baseline.parameters,
        purpose_by_identity={"publish": "release-publish", "publish-copy": "release-publish"},
    )
    assert contract.evaluate_measure("H-CL-03", snapshot, parameters)["status"] == "GAP"


def test_h_cl_03_visible_wildcard_gap_wins_over_unknown_grants(contract, baseline) -> None:
    snapshot = _permission_snapshot(
        contract, baseline, grants=contract.Unknown("policies forbidden"), wildcard_write=True
    )
    result = contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)
    assert result["status"] == "GAP"
    assert "policies forbidden" in result["evidence"]


def test_h_cl_03_detects_wildcard_actions_but_not_resource_wildcards(contract, baseline) -> None:
    wildcard_action = contract.Grant("s3:*", ("arn:aws:s3:::acme-widget-live/*",), "Allow")
    gap = _permission_snapshot(contract, baseline, grants=(wildcard_action,), wildcard_write=False)
    assert contract.evaluate_measure("H-CL-03", gap, baseline.parameters)["status"] == "GAP"

    resource_only = contract.Grant("sts:GetCallerIdentity", ("*",), "Allow")
    passed = _permission_snapshot(contract, baseline, grants=(resource_only,), wildcard_write=False)
    assert contract.evaluate_measure("H-CL-03", passed, baseline.parameters)["status"] == "PASS"

    unreadable = contract.Grant(contract.Unknown("action hidden"), ("*",), "Allow")
    unknown = _permission_snapshot(contract, baseline, grants=(unreadable,), wildcard_write=False)
    assert contract.evaluate_measure("H-CL-03", unknown, baseline.parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize("action", ["*", "S3:*", "*:*", "roles/*"])
def test_h_cl_03_definite_write_wildcards_are_gaps(contract, baseline, action: str) -> None:
    grant = contract.Grant(action, ("arn:example",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(grant,), wildcard_write=False)
    assert contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)["status"] == "GAP"


@pytest.mark.parametrize("action", ["s3:Get*", "s3:List?", "*/read"])
def test_h_cl_03_other_wildcards_require_read_only_confirmation(contract, baseline, action: str) -> None:
    grant = contract.Grant(action, ("arn:example",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(grant,), wildcard_write=False)
    result = contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert result["confirm"] == "confirm the wildcard action is read-only"

    definite = _permission_snapshot(contract, baseline, grants=(grant,), wildcard_write=True)
    assert contract.evaluate_measure("H-CL-03", definite, baseline.parameters)["status"] == "GAP"


def test_h_cl_03_guards_identity_id_purpose_and_whole_permissions(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    snapshot = replace(
        baseline.snapshot,
        identities=(
            replace(
                state,
                identity=replace(state.identity, id=contract.Unknown("identity hidden")),
                permissions=contract.Unknown("policies hidden"),
            ),
        ),
    )
    assert contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)["status"] == "UNKNOWN"
    no_purpose = replace(baseline.parameters, purpose_by_identity={})
    assert contract.evaluate_measure("H-CL-03", baseline.snapshot, no_purpose)["status"] == "UNKNOWN"

    missing_id = _identity_snapshot(
        contract,
        baseline,
        identity=replace(baseline.snapshot.identities[0].identity, id=""),
    )
    assert contract.evaluate_measure("H-CL-03", missing_id, baseline.parameters)["status"] == "UNKNOWN"

    invalid_purpose = replace(baseline.parameters, purpose_by_identity={"publish": ""})
    assert contract.evaluate_measure("H-CL-03", baseline.snapshot, invalid_purpose)["status"] == "GAP"


def test_h_cl_03_guards_unreadable_permission_fields(contract, baseline) -> None:
    unknown_wildcard = _permission_snapshot(
        contract, baseline, wildcard_write=contract.Unknown("wildcard classification hidden")
    )
    assert contract.evaluate_measure("H-CL-03", unknown_wildcard, baseline.parameters)["status"] == "UNKNOWN"

    unknown_resources = contract.Grant("s3:PutObject", contract.Unknown("resource scope hidden"), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(unknown_resources,))
    assert contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)["status"] == "UNKNOWN"

    unknown_effect = contract.Grant("s3:PutObject", ("arn:example",), contract.Unknown("effect hidden"))
    snapshot = _permission_snapshot(contract, baseline, grants=(unknown_effect,))
    assert contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize("action", ["iam:role/*", "azure/roleDefinitions/*"])
def test_h_cl_03_provider_role_wildcards_are_gaps(contract, baseline, action: str) -> None:
    grant = contract.Grant(action, ("arn:example",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(grant,), wildcard_write=False)
    assert contract.evaluate_measure("H-CL-03", snapshot, baseline.parameters)["status"] == "GAP"


def test_h_cl_04_supports_explicit_deny_and_no_deny_providers(contract, baseline) -> None:
    no_denies = _permission_snapshot(contract, baseline, denies=())
    assert contract.evaluate_measure("H-CL-04", no_denies, baseline.parameters)["status"] == "GAP"

    no_support = replace(
        baseline.parameters,
        supports_denies={"publish": False},
        unneeded_actions={"publish": ("s3:PutObject",)},
    )
    assert contract.evaluate_measure("H-CL-04", baseline.snapshot, no_support)["status"] == "GAP"
    no_unneeded = replace(no_support, unneeded_actions={"publish": ()})
    assert contract.evaluate_measure("H-CL-04", baseline.snapshot, no_unneeded)["status"] == "PASS"


def test_h_cl_04_wrong_deny_effect_is_gap_and_missing_inputs_are_unknown(contract, baseline) -> None:
    allow = contract.Grant("ec2:*", ("*",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, denies=(allow,))
    assert contract.evaluate_measure("H-CL-04", snapshot, baseline.parameters)["status"] == "GAP"
    parameters = replace(baseline.parameters, supports_denies=contract.UNKNOWN)
    assert contract.evaluate_measure("H-CL-04", baseline.snapshot, parameters)["status"] == "UNKNOWN"


def test_h_cl_04_guards_invalid_inputs_and_unreadable_policy_collections(contract, baseline) -> None:
    invalid = replace(baseline.parameters, supports_denies={"publish": "yes"})
    assert contract.evaluate_measure("H-CL-04", baseline.snapshot, invalid)["status"] == "UNKNOWN"
    unreadable = _permission_snapshot(contract, baseline, denies=contract.Unknown("denies hidden"))
    assert contract.evaluate_measure("H-CL-04", unreadable, baseline.parameters)["status"] == "UNKNOWN"
    whole = _identity_snapshot(contract, baseline, permissions=contract.Unknown("policies hidden"))
    assert contract.evaluate_measure("H-CL-04", whole, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_04_matches_provider_wildcards_for_denies_and_grants(contract, baseline) -> None:
    concrete = replace(
        baseline.parameters,
        unneeded_actions={"publish": ("ec2:RunInstances",)},
    )
    assert contract.evaluate_measure("H-CL-04", baseline.snapshot, concrete)["status"] == "PASS"

    no_denies = replace(concrete, supports_denies={"publish": False})
    wildcard_allow = contract.Grant("ec2:*", ("*",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(wildcard_allow,))
    assert contract.evaluate_measure("H-CL-04", snapshot, no_denies)["status"] == "GAP"

    unreadable = _permission_snapshot(contract, baseline, denies=contract.Unknown("denies hidden"))
    assert contract.evaluate_measure("H-CL-04", unreadable, concrete)["status"] == "UNKNOWN"


def test_h_cl_04_no_deny_overlap_is_bidirectional_case_insensitive_and_allow_only(contract, baseline) -> None:
    parameters = replace(
        baseline.parameters,
        supports_denies={"publish": False},
        unneeded_actions={"publish": ("s3:Put*",)},
    )
    concrete_allow = contract.Grant("S3:PUTOBJECT", ("arn:example",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(concrete_allow,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "GAP"

    concrete_unneeded = replace(parameters, unneeded_actions={"publish": ("s3:putobject",)})
    wildcard_allow = contract.Grant("S3:PUT*", ("arn:example",), "ALLOW")
    snapshot = _permission_snapshot(contract, baseline, grants=(wildcard_allow,))
    assert contract.evaluate_measure("H-CL-04", snapshot, concrete_unneeded)["status"] == "GAP"

    deny_in_grants = contract.Grant("S3:PUT*", ("arn:example",), "Deny")
    snapshot = _permission_snapshot(contract, baseline, grants=(deny_in_grants,))
    assert contract.evaluate_measure("H-CL-04", snapshot, concrete_unneeded)["status"] == "PASS"


def test_h_cl_04_no_deny_detects_intersecting_wildcard_patterns(contract, baseline) -> None:
    parameters = replace(
        baseline.parameters,
        supports_denies={"publish": False},
        unneeded_actions={"publish": ("Microsoft.Storage/*/delete",)},
    )
    grant = contract.Grant("Microsoft.Storage/storageAccounts/*", ("*",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(grant,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "GAP"


def test_h_cl_04_no_deny_keeps_disjoint_wildcard_patterns(contract, baseline) -> None:
    parameters = replace(
        baseline.parameters,
        supports_denies={"publish": False},
        unneeded_actions={"publish": ("Microsoft.Storage/*/delete",)},
    )
    grant = contract.Grant("Microsoft.Compute/*", ("*",), "Allow")
    snapshot = _permission_snapshot(contract, baseline, grants=(grant,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "PASS"


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("", "", True),
        ("", "*", True),
        ("*", "", True),
        ("a", "", False),
        ("", "a", False),
        ("Microsoft.Storage/read", "microsoft.storage/READ", True),
        ("a", "b", False),
        ("?", "x", True),
        ("x", "?", True),
        ("?", "", False),
        ("*/delete", "storageAccounts/*", True),
        ("storageAccounts/*", "*/delete", True),
        ("*a", "*a", True),
        ("read*", "read", True),
        ("read?", "read", False),
        ("[ab]", "a", False),
        ("[ab]", "[AB]", True),
    ],
)
def test_actions_overlap_provider_glob_edges(contract, first: str, second: str, expected: bool) -> None:
    assert contract._actions_overlap(first, second) is expected


@pytest.mark.parametrize(
    ("action", "denied", "expected"),
    [
        ("ec2:RunInstances", "ec2:*", True),
        ("EC2:RunInstances", "ec2:runinstances", True),
        ("ec2:*", "ec2:*", True),
        ("ec2:*", "*", True),
        ("ec2:Run*", "ec2:*", True),
        ("ec2:a?", "ec2:a*", True),
        ("ec2:a?", "ec2:a?", True),
        ("ec2:*", "ec2:?", False),
        ("ec2:*", "ec2:[*]", False),
        ("ec2:*", "ec2:Run*", False),
        ("service:a*", "service:a?", False),
        ("ec2:a?", "ec2:ab", False),
        ("ec2:[ab]", "ec2:[ab]", True),
        ("ec2:a", "ec2:[ab]", False),
        ("ec2:RunInstances", "s3:*", False),
    ],
)
def test_deny_covers_needs_the_deny_to_contain_the_action_pattern(
    contract, action: str, denied: str, expected: bool
) -> None:
    assert contract._deny_covers(action, denied) is expected


def test_h_cl_04_a_narrower_deny_does_not_cover_a_wider_action(contract, baseline) -> None:
    parameters = replace(baseline.parameters, unneeded_actions={"publish": ("ec2:*",)})
    for narrower in ("ec2:?", "ec2:[*]", "ec2:Run*"):
        snapshot = _permission_snapshot(
            contract, baseline, denies=(contract.Grant(narrower, ("*",), "Deny"),)
        )
        assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "GAP", narrower
    snapshot = _permission_snapshot(contract, baseline, denies=(contract.Grant("EC2:*", ("*",), "Deny"),))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "PASS"


def test_h_cl_04_only_unscoped_denies_cover_a_service(contract, baseline) -> None:
    parameters = replace(
        baseline.parameters,
        unneeded_actions={"publish": ("EC2:RunInstances",)},
    )
    scoped = contract.Grant("ec2:*", ("arn:aws:ec2:region:account:instance/*",), "Deny")
    snapshot = _permission_snapshot(contract, baseline, denies=(scoped,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "GAP"

    empty_resources = replace(scoped, resources=())
    snapshot = _permission_snapshot(contract, baseline, denies=(empty_resources,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "PASS"

    unreadable_resources = replace(scoped, resources=contract.Unknown("scope hidden"))
    snapshot = _permission_snapshot(contract, baseline, denies=(unreadable_resources,))
    assert contract.evaluate_measure("H-CL-04", snapshot, parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("grant", "expected_status", "evidence"),
    [
        pytest.param(
            lambda c: c.Grant(c.Unknown("deny action hidden"), ("*",), "Deny"),
            "UNKNOWN",
            "deny action hidden",
            id="unknown-deny-action",
        ),
        pytest.param(
            lambda c: c.Grant(123, ("*",), "Deny"),
            "UNKNOWN",
            "deny action is invalid",
            id="invalid-deny-action",
        ),
        pytest.param(
            lambda c: c.Grant("ec2:*", ("*",), c.Unknown("deny effect hidden")),
            "UNKNOWN",
            "deny effect hidden",
            id="unknown-deny-effect",
        ),
        pytest.param(
            lambda c: c.Grant("s3:*", ("*",), "Deny"),
            "GAP",
            "not explicitly denied",
            id="non-overlap",
        ),
        pytest.param(
            lambda c: c.Grant("ec2:*", ["*"], "Deny"),
            "UNKNOWN",
            "deny resources are invalid",
            id="invalid-resources",
        ),
    ],
)
def test_h_cl_04_guards_each_deny_field(
    contract, baseline, grant, expected_status: str, evidence: str
) -> None:
    snapshot = _permission_snapshot(contract, baseline, denies=(grant(contract),))
    result = contract.evaluate_measure("H-CL-04", snapshot, baseline.parameters)
    assert result["status"] == expected_status
    assert evidence in result["evidence"]


@pytest.mark.parametrize(
    ("grant", "expected_status", "evidence"),
    [
        pytest.param(
            lambda c: c.Grant(c.Unknown("grant action hidden"), ("*",), "Allow"),
            "UNKNOWN",
            "grant action hidden",
            id="unknown-grant-action",
        ),
        pytest.param(
            lambda c: c.Grant(123, ("*",), "Allow"),
            "UNKNOWN",
            "grant action is invalid",
            id="invalid-grant-action",
        ),
        pytest.param(
            lambda c: c.Grant("ec2:*", ("*",), c.Unknown("grant effect hidden")),
            "UNKNOWN",
            "grant effect hidden",
            id="unknown-grant-effect",
        ),
    ],
)
def test_h_cl_04_guards_each_grant_field(
    contract, baseline, grant, expected_status: str, evidence: str
) -> None:
    parameters = replace(baseline.parameters, supports_denies={"publish": False})
    snapshot = _permission_snapshot(contract, baseline, grants=(grant(contract),))
    result = contract.evaluate_measure("H-CL-04", snapshot, parameters)
    assert result["status"] == expected_status
    assert evidence in result["evidence"]


def test_h_cl_05_applies_provider_floor_and_duration_bounds(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, baseline.parameters)["status"] == "PASS"

    inside_floor = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=2400)
    )
    assert contract.evaluate_measure("H-CL-05", inside_floor, baseline.parameters)["status"] == "PASS"

    too_long = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=3601)
    )
    assert contract.evaluate_measure("H-CL-05", too_long, baseline.parameters)["status"] == "GAP"
    invalid = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=0)
    )
    assert contract.evaluate_measure("H-CL-05", invalid, baseline.parameters)["status"] == "GAP"
    no_duration = replace(baseline.parameters, longest_job_seconds=contract.UNKNOWN)
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, no_duration)["status"] == "UNKNOWN"


def test_h_cl_05_requires_cloud_change_before_relying_workflow(contract, baseline) -> None:
    not_applied = replace(
        baseline.parameters,
        applied_before_workflow={"publish": False},
    )
    result = contract.evaluate_measure("H-CL-05", baseline.snapshot, not_applied)
    assert result["status"] == "GAP"
    assert "not applied before" in result["evidence"]

    for ordering in (
        {},
        contract.Unknown("ordering map hidden"),
        {"publish": contract.Unknown("ordering hidden")},
        {"publish": "yes"},
    ):
        parameters = replace(baseline.parameters, applied_before_workflow=ordering)
        result = contract.evaluate_measure("H-CL-05", baseline.snapshot, parameters)
        assert result["status"] == "UNKNOWN"
        assert result["confirm"] == (
            "confirm the cloud change is applied before the workflow that relies on it"
        )


def test_h_cl_05_duration_gap_wins_over_unknown_change_ordering(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    too_short = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=900)
    )
    parameters = replace(
        baseline.parameters,
        applied_before_workflow={"publish": contract.Unknown("ordering hidden")},
    )
    result = contract.evaluate_measure("H-CL-05", too_short, parameters)
    assert result["status"] == "GAP"
    assert "shorter than the longest job" in result["evidence"]
    assert "ordering hidden" in result["evidence"]


def test_h_cl_05_guards_unreadable_limits_and_invalid_job_duration(contract, baseline) -> None:
    unreadable = _identity_snapshot(contract, baseline, session_limit=contract.Unknown("limit hidden"))
    assert contract.evaluate_measure("H-CL-05", unreadable, baseline.parameters)["status"] == "UNKNOWN"
    invalid = replace(baseline.parameters, longest_job_seconds={"publish": 0})
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, invalid)["status"] == "UNKNOWN"
    state = baseline.snapshot.identities[0]
    unknown_max = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=contract.UNKNOWN)
    )
    assert contract.evaluate_measure("H-CL-05", unknown_max, baseline.parameters)["status"] == "UNKNOWN"
    bad_floor = replace(baseline.parameters, provider_minimum_session_seconds={"aws": 0})
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, bad_floor)["status"] == "UNKNOWN"


@pytest.mark.parametrize("provider", ["", pytest.param("unknown", id="permission-unknown")])
def test_h_cl_05_guards_missing_and_unknown_identity_provider(contract, baseline, provider: str) -> None:
    state = baseline.snapshot.identities[0]
    guarded_provider = contract.Unknown("provider hidden") if provider == "unknown" else provider
    snapshot = replace(
        baseline.snapshot,
        identities=(replace(state, identity=replace(state.identity, provider=guarded_provider)),),
    )
    result = contract.evaluate_measure("H-CL-05", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "provider" in result["evidence"]


def test_h_cl_05_guards_invalid_provider_minimum_keys_and_shapes(contract, baseline) -> None:
    invalid_provider = replace(
        baseline.parameters,
        provider_minimum_session_seconds={"": 3600},
    )
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, invalid_provider)["status"] == "UNKNOWN"
    invalid_minimums = replace(baseline.parameters, provider_minimum_session_seconds=3600)
    assert contract.evaluate_measure("H-CL-05", baseline.snapshot, invalid_minimums)["status"] == "UNKNOWN"


def test_h_cl_05_lower_bound_gaps_win_over_missing_provider_floor(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    parameters = replace(
        baseline.parameters,
        provider_minimum_session_seconds=contract.Unknown("floors hidden"),
    )
    too_short = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=900)
    )
    result = contract.evaluate_measure("H-CL-05", too_short, parameters)
    assert result["status"] == "GAP"
    assert "shorter than the longest job" in result["evidence"]

    non_positive = _identity_snapshot(
        contract, baseline, session_limit=replace(state.session_limit, max_seconds=0)
    )
    assert contract.evaluate_measure("H-CL-05", non_positive, parameters)["status"] == "GAP"


def test_h_cl_05_missing_provider_floor_requires_confirmation_only_above_longest(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]
    gcp_state = replace(state, identity=replace(state.identity, provider="GCP"))
    snapshot = replace(baseline.snapshot, identities=(gcp_state,))
    result = contract.evaluate_measure("H-CL-05", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert result["confirm"] == "confirm whether GCP lets the lifetime go lower"

    exact = replace(gcp_state, session_limit=replace(state.session_limit, max_seconds=1800))
    snapshot = replace(baseline.snapshot, identities=(exact,))
    assert contract.evaluate_measure("H-CL-05", snapshot, baseline.parameters)["status"] == "PASS"


def test_h_cl_06_retention_zero_and_other_unprotected_fields_are_gaps(contract, baseline) -> None:
    snapshot = _storage_snapshot(
        baseline,
        retention_days=0,
        delete_protection=False,
        ci_can_delete_versions=True,
        ci_can_change_protection=True,
        lifecycle_owner_hint="",
    )
    assert contract.evaluate_measure("H-CL-06", snapshot, baseline.parameters)["status"] == "GAP"


def test_h_cl_06_unbounded_retention_passes_and_boolean_retention_is_a_gap(contract, baseline) -> None:
    cloud = importlib.import_module("repo_hardening.cloud")
    assert cloud.UNBOUNDED is contract.UNBOUNDED
    assert cloud.Unbounded is contract.Unbounded
    unbounded = _storage_snapshot(baseline, retention_days=contract.UNBOUNDED)
    assert contract.evaluate_measure("H-CL-06", unbounded, baseline.parameters)["status"] == "PASS"
    boolean = _storage_snapshot(baseline, retention_days=True)
    assert contract.evaluate_measure("H-CL-06", boolean, baseline.parameters)["status"] == "GAP"


@pytest.mark.parametrize("versioning", [None, pytest.param("unknown", id="permission-unknown")])
def test_h_cl_06_versioning_none_or_unknown_is_unknown(contract, baseline, versioning) -> None:
    value = contract.Unknown("versioning forbidden") if versioning == "unknown" else None
    snapshot = _storage_snapshot(baseline, versioning=value)
    assert contract.evaluate_measure("H-CL-06", snapshot, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_06_needs_storage_and_one_lifecycle_owner_per_target(contract, baseline) -> None:
    assert (
        contract.evaluate_measure("H-CL-06", replace(baseline.snapshot, storage=()), baseline.parameters)[
            "status"
        ]
        == "UNKNOWN"
    )
    first = baseline.snapshot.storage[0]
    second = replace(
        first,
        target="s3://other",
        protection=replace(first.protection, lifecycle_owner_hint="other/storage.tf"),
    )
    snapshot = replace(baseline.snapshot, storage=(first, second))
    assert contract.evaluate_measure("H-CL-06", snapshot, baseline.parameters)["status"] == "PASS"

    duplicate_target = replace(second, target=first.target)
    snapshot = replace(baseline.snapshot, storage=(first, duplicate_target))
    assert contract.evaluate_measure("H-CL-06", snapshot, baseline.parameters)["status"] == "GAP"

    no_owner_field = _storage_snapshot(baseline, lifecycle_owner_hint=None)
    result = contract.evaluate_measure("H-CL-06", no_owner_field, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "does not record lifecycle owner" in result["evidence"]


def test_h_cl_06_guards_unreadable_protection_and_provider_optional_fields(contract, baseline) -> None:
    state = baseline.snapshot.storage[0]
    unreadable = replace(
        baseline.snapshot,
        storage=(replace(state, protection=contract.Unknown("bucket hidden")),),
    )
    assert contract.evaluate_measure("H-CL-06", unreadable, baseline.parameters)["status"] == "UNKNOWN"
    optional = _storage_snapshot(
        baseline,
        retention_days=None,
        delete_protection=None,
        ci_can_delete_versions=None,
        ci_can_change_protection=None,
        lifecycle_owner_hint=contract.Unknown("owner hidden"),
    )
    assert contract.evaluate_measure("H-CL-06", optional, baseline.parameters)["status"] == "UNKNOWN"

    unknown_retention = _storage_snapshot(baseline, retention_days=contract.Unknown("retention hidden"))
    assert contract.evaluate_measure("H-CL-06", unknown_retention, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_07_identity_last_use_is_supporting_evidence_only(contract, baseline) -> None:
    none_snapshot = _identity_snapshot(contract, baseline, last_used=None)
    none_result = contract.evaluate_measure("H-CL-07", none_snapshot, baseline.parameters)
    unknown_snapshot = _identity_snapshot(contract, baseline, last_used=contract.Unknown("logs forbidden"))
    unknown_result = contract.evaluate_measure("H-CL-07", unknown_snapshot, baseline.parameters)
    assert none_result["status"] == unknown_result["status"] == "PASS"
    assert "does not record" in none_result["evidence"]
    assert "logs forbidden" in unknown_result["evidence"]

    stale = _identity_snapshot(contract, baseline, last_used=datetime(2025, 1, 1, tzinfo=UTC))
    stale_result = contract.evaluate_measure("H-CL-07", stale, baseline.parameters)
    assert stale_result["status"] == "PASS"
    assert "before the cutoff" in stale_result["evidence"]


def test_h_cl_07_workflow_reference_decides_identity_status(contract, baseline) -> None:
    scenario = load_scenario("unused_identity")
    result = contract.evaluate_measure("H-CL-07", scenario.snapshot, scenario.parameters)
    assert result["status"] == "GAP"
    assert "no workflow uses this identity any more" in result["evidence"]
    assert "2026-01-01T00:00:00+00:00" in result["evidence"]

    for references in (
        {},
        contract.Unknown("workflow scan hidden"),
        {"publish": contract.Unknown("workflow reference hidden")},
        {"publish": "yes"},
    ):
        parameters = replace(baseline.parameters, referenced_by_workflows=references)
        result = contract.evaluate_measure("H-CL-07", baseline.snapshot, parameters)
        assert result["status"] == "UNKNOWN"
        assert result["confirm"] == "confirm a workflow still logs in as publish"

    missing_id = _identity_snapshot(
        contract,
        baseline,
        identity=replace(baseline.snapshot.identities[0].identity, id=""),
    )
    result = contract.evaluate_measure("H-CL-07", missing_id, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "identity ID is missing" in result["evidence"]

    no_identities = replace(baseline.snapshot, identities=())
    result = contract.evaluate_measure("H-CL-07", no_identities, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "supporting identity last-use evidence" not in result["evidence"]


def test_h_cl_07_definite_identity_or_credential_gap_wins(contract, baseline) -> None:
    no_reference = replace(baseline.parameters, referenced_by_workflows={"publish": False})
    unreadable_credentials = _identity_snapshot(
        contract, baseline, static_credentials=contract.Unknown("credentials hidden")
    )
    result = contract.evaluate_measure("H-CL-07", unreadable_credentials, no_reference)
    assert result["status"] == "GAP"
    assert "credentials hidden" in result["evidence"]

    old = contract.StaticCredential(
        "key", "old", datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)
    )
    stale_credential = _identity_snapshot(contract, baseline, static_credentials=(old,))
    missing_reference = replace(baseline.parameters, referenced_by_workflows={})
    result = contract.evaluate_measure("H-CL-07", stale_credential, missing_reference)
    assert result["status"] == "GAP"
    assert "not configured" in result["evidence"]


def test_h_cl_07_checks_credentials_and_timezone_guards(contract, baseline) -> None:
    old = contract.StaticCredential(
        "key", "old", datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)
    )
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(old,))
    assert contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)["status"] == "GAP"

    recent = replace(old, id="recent", last_used=datetime(2026, 12, 10, tzinfo=UTC))
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(recent,))
    assert contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)["status"] == "PASS"

    naive = _identity_snapshot(contract, baseline, last_used=datetime(2026, 12, 10))
    result = contract.evaluate_measure("H-CL-07", naive, baseline.parameters)
    assert result["status"] == "PASS"
    assert "has no timezone" in result["evidence"]


@pytest.mark.parametrize(
    ("last_used", "evidence"),
    [
        (None, "provider does not record last use"),
        ("yesterday", "last use of credential guarded is invalid"),
        (datetime(2025, 1, 2), "last use of credential guarded has no timezone"),
        pytest.param("unknown", "last use hidden", id="permission-unknown"),
    ],
    ids=["provider-does-not-record", "invalid", "timezone-less", None],
)
def test_h_cl_07_guards_static_credential_last_use(contract, baseline, last_used, evidence: str) -> None:
    guarded = contract.Unknown("last use hidden") if last_used == "unknown" else last_used
    credential = contract.StaticCredential("key", "guarded", datetime(2025, 1, 1, tzinfo=UTC), guarded)
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(credential,))
    result = contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert evidence in result["evidence"]


def test_h_cl_07_uses_created_when_a_static_credential_was_never_used(contract, baseline) -> None:
    old = contract.StaticCredential("key", "old", datetime(2025, 1, 1, tzinfo=UTC), contract.NEVER_USED)
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(old,))
    result = contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)
    assert result["status"] == "GAP"
    assert "never used" in result["evidence"]

    new = replace(old, id="new", created=datetime(2026, 12, 1, tzinfo=UTC))
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(new,))
    assert contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)["status"] == "PASS"

    missing = replace(old, id="missing", created=None)
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(missing,))
    result = contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "provider does not record creation time of credential missing" in result["evidence"]

    hidden = replace(old, id="hidden", created=contract.Unknown("creation hidden"))
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(hidden,))
    result = contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "creation hidden" in result["evidence"]


@pytest.mark.parametrize(
    ("created", "evidence"),
    [
        ("yesterday", "creation time of credential invalid is invalid"),
        (datetime(2025, 1, 1), "creation time of credential invalid has no timezone"),
    ],
    ids=["invalid-created-value", "timezone-less-created"],
)
def test_h_cl_07_guards_invalid_never_used_credential_creation(
    contract, baseline, created, evidence: str
) -> None:
    credential = contract.StaticCredential("key", "invalid", created, contract.NEVER_USED)
    snapshot = _identity_snapshot(contract, baseline, static_credentials=(credential,))
    result = contract.evaluate_measure("H-CL-07", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert evidence in result["evidence"]


def test_h_cl_07_guards_cutoff_and_unreadable_or_invalid_last_use(contract, baseline) -> None:
    credential = contract.StaticCredential(
        "key", "recent", datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC)
    )
    with_credential = _identity_snapshot(contract, baseline, static_credentials=(credential,))
    no_cutoff = replace(baseline.parameters, unused_before=contract.Unknown("cutoff unknown"))
    assert contract.evaluate_measure("H-CL-07", with_credential, no_cutoff)["status"] == "UNKNOWN"
    naive_cutoff = replace(baseline.parameters, unused_before=datetime(2026, 11, 12))
    assert contract.evaluate_measure("H-CL-07", with_credential, naive_cutoff)["status"] == "UNKNOWN"

    never_used = replace(credential, last_used=contract.NEVER_USED)
    never_used_snapshot = _identity_snapshot(contract, baseline, static_credentials=(never_used,))
    assert contract.evaluate_measure("H-CL-07", never_used_snapshot, no_cutoff)["status"] == "UNKNOWN"

    assert contract.evaluate_measure("H-CL-07", baseline.snapshot, no_cutoff)["status"] == "PASS"
    credentials = _identity_snapshot(
        contract, baseline, static_credentials=contract.Unknown("keys hidden"), last_used="yesterday"
    )
    assert contract.evaluate_measure("H-CL-07", credentials, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_08_exact_subject_match_and_missing_format_guards(contract, baseline) -> None:
    mismatch = replace(
        baseline.parameters,
        expected_subjects={"publish": ("repo:acme/widget:environment:production",)},
    )
    assert contract.evaluate_measure("H-CL-08", baseline.snapshot, mismatch)["status"] == "GAP"
    empty = replace(baseline.parameters, expected_subjects={"publish": ()})
    assert contract.evaluate_measure("H-CL-08", baseline.snapshot, empty)["status"] == "UNKNOWN"
    unreadable = replace(baseline.parameters, expected_subjects=contract.UNKNOWN)
    assert contract.evaluate_measure("H-CL-08", baseline.snapshot, unreadable)["status"] == "UNKNOWN"


def test_h_cl_08_uses_expected_set_for_customized_immutable_subjects(contract, baseline) -> None:
    subject = "repository_owner_id:123:repository_id:456:environment:release"
    snapshot = _trust_snapshot(contract, baseline, subjects=(subject,))
    expected = replace(baseline.parameters, expected_subjects={"publish": (subject,)})
    assert contract.evaluate_measure("H-CL-08", snapshot, expected)["status"] == "PASS"

    mismatch = replace(expected, expected_subjects={"publish": (f"{subject}-other",)})
    assert contract.evaluate_measure("H-CL-08", snapshot, mismatch)["status"] == "GAP"

    unknown = _trust_snapshot(contract, baseline, subjects=contract.Unknown("subjects hidden"))
    assert contract.evaluate_measure("H-CL-08", unknown, expected)["status"] == "UNKNOWN"


def test_h_cl_08_guards_unreadable_trust_and_subjects(contract, baseline) -> None:
    trust = _identity_snapshot(contract, baseline, trust=contract.Unknown("trust hidden"))
    assert contract.evaluate_measure("H-CL-08", trust, baseline.parameters)["status"] == "UNKNOWN"
    subjects = _trust_snapshot(contract, baseline, subjects=contract.Unknown("subjects hidden"))
    assert contract.evaluate_measure("H-CL-08", subjects, baseline.parameters)["status"] == "UNKNOWN"


def test_h_cl_08_rejects_any_actual_set_that_differs_from_expected(contract, baseline) -> None:
    for subjects in ((), ("repo:acme/widget:environment:*",), ("repo:acme/widget:ref:main",)):
        snapshot = _trust_snapshot(contract, baseline, subjects=subjects)
        assert contract.evaluate_measure("H-CL-08", snapshot, baseline.parameters)["status"] == "GAP"


@pytest.mark.parametrize(
    "subjects",
    [
        (),
        ("repo:acme/widget:environment:*",),
        ("repo:acme/widget:ref:main",),
        ("repo:other/widget:environment:release",),
    ],
    ids=["empty", "wildcard", "missing-environment", "different-repository"],
)
def test_h_cl_08_rejects_equal_but_invalid_subject_sets(contract, baseline, subjects) -> None:
    snapshot = _trust_snapshot(contract, baseline, subjects=subjects)
    parameters = replace(baseline.parameters, expected_subjects={"publish": subjects})
    result = contract.evaluate_measure("H-CL-08", snapshot, parameters)
    assert result["status"] == "GAP"


def test_h_cl_08_rejects_non_tuple_subject_collection(contract, baseline) -> None:
    subject = "repo:acme/widget:environment:release"
    snapshot = _trust_snapshot(contract, baseline, subjects=subject)
    parameters = replace(baseline.parameters, expected_subjects={"publish": subject})
    assert contract.evaluate_measure("H-CL-08", snapshot, parameters)["status"] == "GAP"


def test_identity_with_zero_static_credentials_passes_h_cl_01(contract, baseline) -> None:
    assert baseline.snapshot.identities[0].static_credentials == ()
    assert _status(contract, baseline, "H-CL-01") == "PASS"


def test_wildcard_write_is_gap_even_when_an_explicit_deny_exists(contract) -> None:
    scenario = load_scenario("wildcard_write")
    assert scenario.snapshot.identities[0].permissions.denies
    assert _status(contract, scenario, "H-CL-03") == "GAP"


def test_collect_snapshot_preserves_discovery_permission_error(contract) -> None:
    class UnreadableAdapter:
        def discover_ci_identities(self, repo):
            return contract.Unknown("identity list forbidden")

        def get_storage_protection(self, target):
            return contract.Unknown("storage forbidden")

        def undiscovered_identities(self):
            return ()

        def get_audit_logging(self, publishing_targets):
            return contract.Unknown("trail list forbidden")

    snapshot = contract.collect_snapshot(UnreadableAdapter(), "acme/widget", ("s3://target",))
    assert snapshot.repo == "acme/widget"
    assert isinstance(snapshot.identities, contract.Unknown)
    assert isinstance(snapshot.storage[0].protection, contract.Unknown)
    assert snapshot.audit_logging == contract.Unknown("trail list forbidden")
    assert contract.evaluate_measure("H-CL-01", snapshot)["status"] == "UNKNOWN"


def test_collect_snapshot_preserves_static_credential_permission_error(contract, baseline) -> None:
    state = baseline.snapshot.identities[0]

    class CredentialUnreadableAdapter:
        def discover_ci_identities(self, repo):
            return (state.identity,)

        def get_trust(self, identity):
            return state.trust

        def get_static_credentials(self, identity):
            return contract.Unknown("credential list hidden")

        def get_permissions(self, identity):
            return state.permissions

        def get_session_limit(self, identity):
            return state.session_limit

        def get_storage_protection(self, target):
            return baseline.snapshot.storage[0].protection

        def last_used(self, identity):
            return state.last_used

        def undiscovered_identities(self):
            return ()

        def get_audit_logging(self, publishing_targets):
            return baseline.snapshot.audit_logging

    snapshot = contract.collect_snapshot(CredentialUnreadableAdapter(), baseline.repo)
    assert isinstance(snapshot.identities[0].static_credentials, contract.Unknown)


def test_empty_identity_discovery_is_unknown(contract, baseline) -> None:
    snapshot = replace(baseline.snapshot, identities=())
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "UNKNOWN"


def test_missing_evaluation_parameter_key_says_not_configured(contract, baseline) -> None:
    parameters = replace(baseline.parameters, purpose_by_identity={})
    result = contract.evaluate_measure("H-CL-03", baseline.snapshot, parameters)
    assert result["status"] == "UNKNOWN"
    assert "not configured" in result["evidence"]


def test_out_of_scope_and_unknown_measure_ids_are_refused(contract, baseline) -> None:
    for measure in ("H-CL-09", "H-XX-01"):
        with pytest.raises(ValueError, match="not a normalized cloud-contract measure"):
            contract.evaluate_measure(measure, baseline.snapshot, baseline.parameters)


def test_evaluate_cloud_guards_catalogue_drift(contract, baseline, monkeypatch) -> None:
    monkeypatch.setattr(contract, "measures", lambda: [{"id": "H-CL-01"}])
    with pytest.raises(RuntimeError, match="catalogue is missing cloud measures"):
        contract.evaluate_cloud(baseline.snapshot, baseline.parameters)


def test_result_record_rejects_a_status_outside_the_shared_model(contract) -> None:
    with pytest.raises(ValueError, match="unknown cloud result status"):
        contract._record("H-CL-01", "BROKEN", "not a shared status")


def test_unknown_result_record_supplies_default_confirmation(contract) -> None:
    result = contract._record("H-CL-01", "UNKNOWN", "missing evidence")
    assert result["confirm"] == "check this measure by hand"


# ---- audit logging (H-CL-13..15) -------------------------------------------------

AUDIT_MEASURES = ("H-CL-13", "H-CL-14", "H-CL-15")


def _audit(contract, **changes):
    logging = contract.AuditLogging(
        management_all_regions=True,
        log_validation=True,
        secret_and_key_reads_logged=True,
        secret_and_key_writes_logged=True,
        publishing_writes_logged=True,
        destination_immutable=True,
        retention_days=365,
        retention_locked=True,
        ci_disabling_permissions=(),
        owner_outside_scope=None,
    )
    return replace(logging, **changes)


def _audit_result(contract, baseline, measure, **changes):
    snapshot = replace(baseline.snapshot, audit_logging=_audit(contract, **changes))
    return contract.evaluate_measure(measure, snapshot, baseline.parameters)


def test_audit_logging_record_is_frozen(contract) -> None:
    logging = _audit(contract)
    with pytest.raises(FrozenInstanceError):
        logging.retention_locked = False  # type: ignore[misc]


def test_hcl13_pass(contract, baseline) -> None:
    assert _audit_result(contract, baseline, "H-CL-13")["status"] == "PASS"
    # A provider with no log-validation feature reports None, which does not fail H-CL-13.
    assert _audit_result(contract, baseline, "H-CL-13", log_validation=None)["status"] == "PASS"


def test_hcl13_gap_single_region(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-13", management_all_regions=False)
    assert result["status"] == "GAP"
    assert "every region" in result["evidence"]


def test_hcl13_gap_log_validation_off(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-13", log_validation=False)
    assert result["status"] == "GAP"
    assert "validation" in result["evidence"]


def test_hcl14_publishing_reads_not_required(contract, baseline) -> None:
    field_names = {name for name in contract.AuditLogging.__dataclass_fields__ if "publishing" in name}
    assert field_names == {"publishing_writes_logged"}
    assert baseline.snapshot.publishing_targets == ("s3://acme-widget-live",)
    assert _audit_result(contract, baseline, "H-CL-14")["status"] == "PASS"


def test_hcl14_publishing_write_logging_not_recorded_is_unknown(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-14", publishing_writes_logged=None)
    assert result["status"] == "UNKNOWN"
    assert result["evidence"] == "the provider does not record publishing write logging"


def test_hcl14_no_publishing_target_is_unknown(contract, baseline) -> None:
    snapshot = replace(baseline.snapshot, audit_logging=_audit(contract), publishing_targets=())
    result = contract.evaluate_measure("H-CL-14", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert result["evidence"] == "no publishing storage target was supplied"
    # The missing target list is not hidden by a None publishing field either.
    snapshot = replace(snapshot, audit_logging=_audit(contract, publishing_writes_logged=None))
    assert contract.evaluate_measure("H-CL-14", snapshot, baseline.parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize("validation", ["true", 1, 0, "", (), "False"])
def test_hcl13_non_bool_log_validation_does_not_pass(contract, baseline, validation) -> None:
    result = _audit_result(contract, baseline, "H-CL-13", log_validation=validation)
    assert result["status"] == "GAP"
    assert "validation" in result["evidence"]


@pytest.mark.parametrize("targets", [("",), ("   ",), ("\t\n", " ")])
def test_hcl14_blank_publishing_target_is_not_a_target(contract, baseline, targets) -> None:
    snapshot = replace(baseline.snapshot, audit_logging=_audit(contract), publishing_targets=targets)
    result = contract.evaluate_measure("H-CL-14", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert result["evidence"] == "no publishing storage target was supplied"
    # A blank entry beside a real target leaves the real one to decide.
    snapshot = replace(snapshot, publishing_targets=(*targets, "s3://acme-widget-live"))
    assert contract.evaluate_measure("H-CL-14", snapshot, baseline.parameters)["status"] == "PASS"


@pytest.mark.parametrize(
    "field_name",
    ["secret_and_key_reads_logged", "secret_and_key_writes_logged", "publishing_writes_logged"],
)
def test_hcl14_gap_per_required_field(contract, baseline, field_name) -> None:
    assert _audit_result(contract, baseline, "H-CL-14", **{field_name: False})["status"] == "GAP"


def test_hcl15_pass(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-15")
    assert result["status"] == "PASS"
    assert "365 days" in result["evidence"]
    unbounded = _audit_result(contract, baseline, "H-CL-15", retention_days=contract.UNBOUNDED)
    assert unbounded["status"] == "PASS"


def test_hcl15_gap_not_locked(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-15", retention_locked=False)
    assert result["status"] == "GAP"
    assert "not locked" in result["evidence"]


def test_hcl15_gap_destination_mutable(contract, baseline) -> None:
    result = _audit_result(contract, baseline, "H-CL-15", destination_immutable=False)
    assert result["status"] == "GAP"


@pytest.mark.parametrize("retention", [0, -30, True])
def test_hcl15_rejects_non_positive_retention(contract, baseline, retention) -> None:
    result = _audit_result(contract, baseline, "H-CL-15", retention_days=retention)
    assert result["status"] == "GAP"
    assert "retention is not positive" in result["evidence"]


def test_hcl15_retention_not_recorded_is_unknown(contract, baseline) -> None:
    assert _audit_result(contract, baseline, "H-CL-15", retention_days=None)["status"] == "UNKNOWN"


def test_put_event_selectors_fails_hcl15(contract, baseline) -> None:
    result = _audit_result(
        contract, baseline, "H-CL-15", ci_disabling_permissions=("cloudtrail:PutEventSelectors",)
    )
    assert result["status"] == "GAP"
    assert "cloudtrail:PutEventSelectors" in result["evidence"]


def test_hcl15_decides_from_the_permission_list(contract, baseline) -> None:
    assert "ci_can_disable_or_redirect" not in contract.AuditLogging.__dataclass_fields__
    result = _audit_result(
        contract, baseline, "H-CL-15", ci_disabling_permissions=("logging.sinks.update", "s3:PutBucketPolicy")
    )
    assert result["status"] == "GAP"
    assert "logging.sinks.update, s3:PutBucketPolicy" in result["evidence"]
    assert _audit_result(contract, baseline, "H-CL-15", ci_disabling_permissions=None)["status"] == "UNKNOWN"


def test_hcl15_without_a_known_ci_identity_is_unknown(contract, baseline) -> None:
    # An empty permission list proves nothing about identities nobody looked at.
    def status(identities, **changes):
        snapshot = replace(
            baseline.snapshot, identities=identities, audit_logging=_audit(contract, **changes)
        )
        return contract.evaluate_measure("H-CL-15", snapshot, baseline.parameters)

    result = status(())
    assert result["status"] == "UNKNOWN"
    assert "no CI identities were discovered" in result["evidence"]
    assert "long-lived credential" in result["confirm"]
    assert status(contract.Unknown("role list forbidden"))["status"] == "UNKNOWN"
    # A listed permission, or a destination that fails by itself, stays a GAP.
    assert status((), ci_disabling_permissions=("cloudtrail:StopLogging",))["status"] == "GAP"
    assert status((), destination_immutable=False)["status"] == "GAP"


def test_hcl15_with_a_configured_identity_left_out_of_discovery_is_unknown(contract, baseline) -> None:
    snapshot = replace(
        baseline.snapshot, audit_logging=_audit(contract), undiscovered_identities=("release", "ci-bot")
    )
    result = contract.evaluate_measure("H-CL-15", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "release, ci-bot" in result["evidence"]
    snapshot = replace(
        snapshot, audit_logging=_audit(contract, ci_disabling_permissions=("cloudtrail:StopLogging",))
    )
    assert contract.evaluate_measure("H-CL-15", snapshot, baseline.parameters)["status"] == "GAP"


def test_collect_snapshot_records_the_configured_identities_discovery_left_out(contract, baseline) -> None:
    class PartialAdapter:
        def discover_ci_identities(self, repo):
            return ()

        def undiscovered_identities(self):
            return ["release"]

        def get_audit_logging(self, publishing_targets):
            return _audit(contract)

    assert contract.collect_snapshot(PartialAdapter(), baseline.repo).undiscovered_identities == ("release",)


@pytest.mark.parametrize("undiscovered", [False, True])
def test_hcl06_without_every_ci_identity_known_is_unknown(contract, baseline, undiscovered) -> None:
    snapshot = (
        replace(baseline.snapshot, undiscovered_identities=("release",))
        if undiscovered
        else replace(baseline.snapshot, identities=())
    )
    assert contract.evaluate_measure("H-CL-06", baseline.snapshot, baseline.parameters)["status"] == "PASS"
    result = contract.evaluate_measure("H-CL-06", snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert ("release" if undiscovered else "no CI identities were discovered") in result["evidence"]

    # A gap in what was read stays a GAP.
    state = snapshot.storage[0]
    for change in ({"versioning": False}, {"ci_can_delete_versions": True}):
        storage = (replace(state, protection=replace(state.protection, **change)),)
        gap = contract.evaluate_measure("H-CL-06", replace(snapshot, storage=storage), baseline.parameters)
        assert gap["status"] == "GAP"


CENTRAL_OWNER = "the organization trail in account 210987654321"


@pytest.mark.parametrize("measure", ["H-CL-13", "H-CL-14"])
def test_central_trail_is_unknown_with_owner(contract, baseline, measure) -> None:
    # Even a field that would otherwise be a GAP must not decide a centrally managed log.
    result = _audit_result(
        contract,
        baseline,
        measure,
        owner_outside_scope=CENTRAL_OWNER,
        management_all_regions=False,
        secret_and_key_reads_logged=False,
    )
    assert result["status"] == "UNKNOWN"
    assert result["evidence"] == f"managed by {CENTRAL_OWNER}; confirm with them"
    assert "210987654321" in result["confirm"]


def test_central_trail_hcl15_destination_is_unknown_with_owner(contract, baseline) -> None:
    result = _audit_result(
        contract,
        baseline,
        "H-CL-15",
        owner_outside_scope=CENTRAL_OWNER,
        destination_immutable=False,
        retention_locked=False,
        retention_days=0,
    )
    assert result["status"] == "UNKNOWN"
    assert result["evidence"] == f"managed by {CENTRAL_OWNER}; confirm with them"
    assert "210987654321" in result["confirm"]


def test_central_trail_hcl15_in_scope_permission_is_gap(contract, baseline) -> None:
    result = _audit_result(
        contract,
        baseline,
        "H-CL-15",
        owner_outside_scope=CENTRAL_OWNER,
        ci_disabling_permissions=("cloudtrail:PutEventSelectors",),
    )
    assert result["status"] == "GAP"
    assert "cloudtrail:PutEventSelectors" in result["evidence"]
    assert f"managed by {CENTRAL_OWNER}" in result["evidence"]


@pytest.mark.parametrize("measure", AUDIT_MEASURES)
@pytest.mark.parametrize("owner", ["", "   "])
def test_blank_central_owner_is_unknown(contract, baseline, measure, owner) -> None:
    result = _audit_result(contract, baseline, measure, owner_outside_scope=owner)
    assert result["status"] == "UNKNOWN"
    assert "central owner not identified" in result["evidence"]


def test_no_cloud_nothing_to_check(contract, baseline) -> None:
    from repo_hardening.results import NOTHING_TO_CHECK

    snapshot = replace(baseline.snapshot, audit_logging=contract.NO_CLOUD)
    for measure in AUDIT_MEASURES:
        result = contract.evaluate_measure(measure, snapshot, baseline.parameters)
        assert result["status"] == "PASS"
        assert result["evidence"].startswith(NOTHING_TO_CHECK)
        assert len(result["evidence"]) > len(NOTHING_TO_CHECK)


def test_audit_logging_has_no_fail_open_default(contract, baseline) -> None:
    with pytest.raises(TypeError):
        contract.CloudSnapshot(baseline.repo, baseline.snapshot.identities, baseline.snapshot.storage)  # type: ignore[call-arg]
    # None no longer means "no cloud": it is not a valid record and cannot pass.
    snapshot = replace(baseline.snapshot, audit_logging=None)
    for measure in AUDIT_MEASURES:
        assert contract.evaluate_measure(measure, snapshot, baseline.parameters)["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("measure", "field_name"),
    [
        ("H-CL-13", "management_all_regions"),
        ("H-CL-13", "log_validation"),
        ("H-CL-14", "secret_and_key_reads_logged"),
        ("H-CL-14", "secret_and_key_writes_logged"),
        ("H-CL-14", "publishing_writes_logged"),
        ("H-CL-15", "destination_immutable"),
        ("H-CL-15", "retention_days"),
        ("H-CL-15", "retention_locked"),
        ("H-CL-15", "ci_disabling_permissions"),
        ("H-CL-13", "owner_outside_scope"),
        ("H-CL-14", "owner_outside_scope"),
        ("H-CL-15", "owner_outside_scope"),
    ],
)
def test_unknown_field_is_unknown(contract, baseline, measure, field_name) -> None:
    result = _audit_result(contract, baseline, measure, **{field_name: contract.Unknown("read denied")})
    assert result["status"] == "UNKNOWN"
    assert "read denied" in result["evidence"]


def test_unreadable_audit_logging_is_unknown(contract, baseline) -> None:
    snapshot = replace(baseline.snapshot, audit_logging=contract.Unknown("trail list forbidden"))
    for measure in AUDIT_MEASURES:
        result = contract.evaluate_measure(measure, snapshot, baseline.parameters)
        assert result["status"] == "UNKNOWN"
        assert "trail list forbidden" in result["evidence"]


def test_evaluate_cloud_includes_new_measures(contract, baseline) -> None:
    assert set(AUDIT_MEASURES) <= set(contract.DECIDABLE_MEASURES)
    results = contract.evaluate_cloud(baseline.snapshot, baseline.parameters)
    by_id = {result["id"]: result["status"] for result in results}
    assert {measure: by_id[measure] for measure in AUDIT_MEASURES} == dict.fromkeys(AUDIT_MEASURES, "PASS")
    ids = [result["id"] for result in results]
    assert ids.index("H-CL-08") < ids.index("H-CL-13") < ids.index("H-CL-15")


def test_collect_snapshot_passes_publishing_targets(contract, baseline) -> None:
    seen: list[tuple[str, ...]] = []

    class RecordingAdapter:
        def discover_ci_identities(self, repo):
            return ()

        def get_storage_protection(self, target):
            return baseline.snapshot.storage[0].protection

        def undiscovered_identities(self):
            return ()

        def get_audit_logging(self, publishing_targets):
            seen.append(tuple(publishing_targets))
            return _audit(contract)

    adapter = RecordingAdapter()
    default = contract.collect_snapshot(adapter, baseline.repo, ("s3://live",))
    explicit = contract.collect_snapshot(
        adapter, baseline.repo, ("s3://live",), publishing_targets=("s3://dist",)
    )
    assert seen == [("s3://live",), ("s3://dist",)]
    assert default.publishing_targets == ("s3://live",)
    assert explicit.publishing_targets == ("s3://dist",)


@pytest.mark.parametrize("measure", [f"H-CL-0{number}" for number in range(1, 9)])
def test_no_identity_measure_passes_with_a_configured_identity_left_out(contract, baseline, measure) -> None:
    assert contract.evaluate_measure(measure, baseline.snapshot, baseline.parameters)["status"] == "PASS"
    snapshot = replace(baseline.snapshot, undiscovered_identities=("release",))
    result = contract.evaluate_measure(measure, snapshot, baseline.parameters)
    assert result["status"] == "UNKNOWN"
    assert "release" in result["evidence"]
    assert "long-lived credential" in result["confirm"]


def test_a_static_credential_stays_a_gap_with_a_configured_identity_left_out(contract, baseline) -> None:
    (state,) = baseline.snapshot.identities
    credential = contract.StaticCredential("access key", "AKIA", None, None)
    snapshot = replace(
        baseline.snapshot,
        identities=(replace(state, static_credentials=(credential,)),),
        undiscovered_identities=("release",),
    )
    assert contract.evaluate_measure("H-CL-01", snapshot, baseline.parameters)["status"] == "GAP"


def test_hcl15_pass_names_what_it_does_not_judge(contract, baseline) -> None:
    snapshot = replace(baseline.snapshot, audit_logging=_audit(contract))
    result = contract.evaluate_measure("H-CL-15", snapshot, baseline.parameters)
    assert result["status"] == "PASS"
    assert "not judged" in result["evidence"]
