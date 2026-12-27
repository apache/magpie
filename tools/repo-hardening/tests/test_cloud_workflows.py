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
import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest

from repo_hardening.cloud.contract import CiIdentity, Unknown
from repo_hardening.cloud_workflows import (
    PROVIDERS,
    CloudLogin,
    cloud_logins,
    contradiction,
    evaluation_parameters,
)
from repo_hardening.project_type import CLOUD_ACTIONS
from repo_hardening.repo_files import Repo

FIXTURES = Path(__file__).parent / "fixtures" / "cloud_workflows"
ROLE_ARN = "arn:aws:iam::123456789012:role/ci"
SA = "ci@proj.iam.gserviceaccount.com"
CLIENT = "11111111-2222-3333-4444-555555555555"


def _repo(tmp_path: Path, *names: str) -> Repo:
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    for name in names:
        shutil.copy(FIXTURES / f"{name}.yml", folder / f"{name}.yml")
    return Repo(tmp_path)


def _entry(mapping, key):
    assert isinstance(mapping, Mapping)
    return mapping[key]


def _identity(provider: str, identity_id: str, name: str | None = None) -> CiIdentity:
    return CiIdentity(provider, identity_id, name or identity_id, "account")


def test_logins_by_provider(tmp_path):
    logins = {login.provider: login for login in cloud_logins(_repo(tmp_path, "aws", "gcp", "azure"))}
    assert set(logins) == {"aws", "gcp", "azure"}
    assert logins["aws"] == CloudLogin("aws", ".github/workflows/aws.yml:13", ROLE_ARN, "production", 15)
    assert (logins["gcp"].identity, logins["gcp"].environment, logins["gcp"].timeout_minutes) == (
        SA,
        "staging",
        30,
    )
    assert (logins["azure"].identity, logins["azure"].environment, logins["azure"].timeout_minutes) == (
        CLIENT,
        None,
        None,
    )


def test_a_conditional_login_still_counts(tmp_path):
    [login] = cloud_logins(_repo(tmp_path, "conditional"))
    assert login.provider == "aws"
    assert login.identity is None


def test_contradiction_for_none(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "aws", "gcp"))
    found = contradiction("none", [], logins)
    assert len(found) == 2
    assert any(
        text.startswith("the configuration says no cloud, but .github/workflows/aws.yml:")
        and text.endswith("logs in to aws")
        for text in found
    )


def test_contradiction_for_an_unlisted_provider(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "aws", "gcp"))
    found = contradiction("providers", ["aws"], logins)
    assert len(found) == 1
    assert found[0].endswith("logs in to gcp, which the configuration does not list")
    assert contradiction("providers", ["aws", "gcp"], logins) == []
    assert contradiction("unknown", [], logins) == []


@pytest.mark.parametrize("role", [ROLE_ARN, "ci"])
def test_evaluation_parameters_from_logins(tmp_path, role):
    logins = cloud_logins(_repo(tmp_path, "aws", "gcp"))
    cloud_role = _identity("aws", ROLE_ARN, role)
    gcp = _identity("gcp", SA)
    other = _identity("azure", CLIENT)
    unknown = CiIdentity("aws", Unknown("denied"), "x", "account")
    params = evaluation_parameters(logins, [cloud_role, gcp, other, unknown], "apache/example")
    assert params.referenced_by_workflows == {ROLE_ARN: True, SA: True, CLIENT: False}
    assert params.expected_subjects == {
        ROLE_ARN: ("repo:apache/example:environment:production",),
        SA: ("repo:apache/example:environment:staging",),
    }
    assert params.longest_job_seconds == {ROLE_ARN: 900, SA: 1800}


def test_a_login_without_a_timeout_defaults_to_six_hours(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "azure"))
    params = evaluation_parameters(logins, [_identity("azure", CLIENT)], "apache/example")
    assert params.longest_job_seconds == {CLIENT: 21600}
    assert isinstance(_entry(params.expected_subjects, CLIENT), Unknown)
    assert params.referenced_by_workflows == {CLIENT: True}


def test_a_login_of_another_provider_does_not_match_a_same_named_identity(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "aws"))
    same_name = CiIdentity("gcp", "projects/p/sa", ROLE_ARN, "project")
    params = evaluation_parameters(logins, [same_name], "apache/example")
    assert params.referenced_by_workflows == {"projects/p/sa": False}
    assert params.expected_subjects == {}
    assert params.longest_job_seconds == {}


def test_an_unreferenced_identity_is_unknown_when_a_login_of_its_provider_uses_an_expression(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "conditional"))
    params = evaluation_parameters(logins, [_identity("aws", ROLE_ARN)], "apache/example")
    assert isinstance(_entry(params.referenced_by_workflows, ROLE_ARN), Unknown)
    assert (
        "aws login names its identity with an expression"
        in _entry(params.referenced_by_workflows, ROLE_ARN).reason
    )
    # Another provider's expression login does not blur this one's answer.
    gcp = evaluation_parameters(logins, [_identity("gcp", SA)], "apache/example")
    assert gcp.referenced_by_workflows == {SA: False}


def test_subjects_are_unknown_when_any_naming_login_has_no_environment(tmp_path):
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "aws.yml").write_text((FIXTURES / "aws.yml").read_text())
    (folder / "plain.yml").write_text(
        "on: push\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - uses: aws-actions/configure-aws-credentials@v4\n"
        f"        with:\n          role-to-assume: {ROLE_ARN}\n"
    )
    params = evaluation_parameters(
        cloud_logins(Repo(tmp_path)), [_identity("aws", ROLE_ARN)], "apache/example"
    )
    assert isinstance(_entry(params.expected_subjects, ROLE_ARN), Unknown)
    assert "branch or tag subject" in _entry(params.expected_subjects, ROLE_ARN).reason


def test_two_logins_naming_one_identity_take_the_longest_timeout_and_sorted_subjects(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "aws", "aws_second"))
    params = evaluation_parameters(logins, [_identity("aws", ROLE_ARN)], "apache/example")
    assert params.longest_job_seconds == {ROLE_ARN: 45 * 60}
    assert params.expected_subjects == {
        ROLE_ARN: ("repo:apache/example:environment:canary", "repo:apache/example:environment:production")
    }


def test_an_expression_timeout_is_unknown(tmp_path):
    logins = cloud_logins(_repo(tmp_path, "aws_expr_timeout"))
    params = evaluation_parameters(logins, [_identity("aws", ROLE_ARN)], "apache/example")
    value = _entry(params.longest_job_seconds, ROLE_ARN)
    assert isinstance(value, Unknown)
    assert "expression" in value.reason


def test_a_composite_action_login_has_an_unknown_timeout(tmp_path):
    action = tmp_path / ".github" / "actions" / "login"
    action.mkdir(parents=True)
    (action / "action.yml").write_text(
        "name: login\nruns:\n  using: composite\n  steps:\n"
        "    - uses: aws-actions/configure-aws-credentials@v4\n"
        f"      with:\n        role-to-assume: {ROLE_ARN}\n"
    )
    logins = cloud_logins(Repo(tmp_path))
    assert [login.provider for login in logins] == ["aws"]
    params = evaluation_parameters(logins, [_identity("aws", ROLE_ARN)], "apache/example")
    value = _entry(params.longest_job_seconds, ROLE_ARN)
    assert isinstance(value, Unknown)
    assert "composite action" in value.reason


def test_providers_cover_exactly_the_cloud_actions():
    assert set(PROVIDERS) == set(CLOUD_ACTIONS)


def _with_expression_login(tmp_path, provider_step):
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "expr.yml").write_text(
        "on: push\njobs:\n  j:\n    runs-on: ubuntu-latest\n    environment: x\n    steps:\n"
        f"      - uses: {provider_step}\n        with:\n          {{key}}: ${{{{ vars.ID }}}}\n".replace(
            "{key}", "role-to-assume" if "aws" in provider_step else "service_account"
        )
    )


def test_an_expression_login_of_the_same_provider_makes_the_derived_values_unknown(tmp_path):
    _repo(tmp_path, "aws")
    _with_expression_login(tmp_path, "aws-actions/configure-aws-credentials@v4")
    logins = cloud_logins(Repo(tmp_path))
    params = evaluation_parameters(logins, [_identity("aws", ROLE_ARN)], "apache/example")
    assert _entry(params.referenced_by_workflows, ROLE_ARN) is True
    assert isinstance(_entry(params.expected_subjects, ROLE_ARN), Unknown)
    assert isinstance(_entry(params.longest_job_seconds, ROLE_ARN), Unknown)


def test_an_expression_login_of_another_provider_leaves_the_values_definite(tmp_path):
    _repo(tmp_path, "aws")
    _with_expression_login(tmp_path, "google-github-actions/auth@v2")
    params = evaluation_parameters(
        cloud_logins(Repo(tmp_path)), [_identity("aws", ROLE_ARN)], "apache/example"
    )
    assert _entry(params.referenced_by_workflows, ROLE_ARN) is True
    assert _entry(params.expected_subjects, ROLE_ARN) == ("repo:apache/example:environment:production",)
    assert _entry(params.longest_job_seconds, ROLE_ARN) == 900


def test_an_identity_with_an_unknown_provider_is_unknown_when_any_login_uses_an_expression(tmp_path):
    _with_expression_login(tmp_path, "aws-actions/configure-aws-credentials@v4")
    logins = cloud_logins(Repo(tmp_path))
    identity = CiIdentity(Unknown("denied"), "some-id", "some-id", "account")
    params = evaluation_parameters(logins, [identity], "apache/example")
    for mapping in (params.referenced_by_workflows, params.expected_subjects, params.longest_job_seconds):
        assert isinstance(_entry(mapping, "some-id"), Unknown)
    clean = evaluation_parameters(cloud_logins(_repo(tmp_path / "c", "aws")), [identity], "apache/example")
    assert _entry(clean.referenced_by_workflows, "some-id") is False
