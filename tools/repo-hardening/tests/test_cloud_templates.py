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

"""Static checks for the cloud configuration templates and both plan/apply workflows."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from repo_hardening.yaml_subset import loads

TEMPLATES = (
    Path(__file__).resolve().parents[3]
    / "plugins"
    / "magpie-repo-health"
    / "skills"
    / "hardening-apply"
    / "templates"
    / "cloud"
)
PROVIDERS = ("aws", "gcp", "azure")
WORKFLOWS = ("cloud-terraform.yml", "cloud-opentofu.yml")
PLACEHOLDERS = {
    "access-path",
    "apply-environment",
    "apply-identity-name",
    "apply-policy-name",
    "apply-role-name",
    "apply-service-account",
    "apply-service-account-id",
    "apply-client-id",
    "apply-workload-identity-provider",
    "aws-account-id",
    "aws-auth-sha",
    "aws-region",
    "azure-login-sha",
    "azure-region",
    "checkout-sha",
    "download-artifact-sha",
    "gcp-auth-sha",
    "gcp-region",
    "identity-resource-group",
    "owner",
    "owner-id",
    "plan-client-id",
    "plan-environment",
    "plan-identity-name",
    "plan-role-name",
    "plan-service-account",
    "plan-service-account-id",
    "plan-workload-identity-provider",
    "placeholder",
    "project-id",
    "project-number",
    "publish-client-id",
    "publish-identity-name",
    "publish-policy-name",
    "publish-role-name",
    "publish-service-account",
    "publish-service-account-id",
    "published-bucket",
    "published-container",
    "published-storage-account",
    "repo",
    "repository-id",
    "repository-owner-id",
    "state-bucket",
    "state-container",
    "state-kms-key",
    "state-location",
    "state-resource-group",
    "state-storage-account",
    "subscription-id",
    "tenant-id",
    "terraform-setup-sha",
    "terraform-version",
    "tofu-setup-sha",
    "tofu-version",
    "upload-artifact-sha",
    "workload-bucket",
    "workload-identity-pool-id",
    "workload-identity-provider-id",
    "workload-location",
    "workload-path",
    "workload-resource-group",
}
SUBSTITUTIONS = {
    "access-path": "cloud/access",
    "apply-client-id": "00000000-0000-0000-0000-000000000001",
    "apply-environment": "cloud-apply",
    "apply-service-account": "apply@example-project.iam.gserviceaccount.com",
    "apply-workload-identity-provider": "projects/123456789012/locations/global/workloadIdentityPools/github/providers/github",
    "aws-auth-sha": "c" * 40,
    "aws-region": "us-east-1",
    "azure-login-sha": "e" * 40,
    "checkout-sha": "a" * 40,
    "download-artifact-sha": "1" * 40,
    "gcp-auth-sha": "d" * 40,
    "plan-client-id": "00000000-0000-0000-0000-000000000002",
    "plan-environment": "cloud-plan",
    "plan-service-account": "plan@example-project.iam.gserviceaccount.com",
    "plan-workload-identity-provider": "projects/123456789012/locations/global/workloadIdentityPools/github/providers/github",
    "terraform-setup-sha": "b" * 40,
    "terraform-version": "1.13.0",
    "tofu-setup-sha": "b" * 40,
    "tofu-version": "1.10.0",
    "upload-artifact-sha": "f" * 40,
    "workload-path": "cloud/workload",
}


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _normalized_workflow(name: str) -> str:
    text = _text(TEMPLATES / "workflows" / name)
    return re.sub(r"<([a-z0-9-]+)>", lambda match: SUBSTITUTIONS.get(match.group(1), match.group(0)), text)


def test_template_layout_has_both_layers_per_provider_and_both_workflows() -> None:
    assert TEMPLATES.is_dir()
    assert (TEMPLATES / "README.md").is_file()
    expected = {
        *(
            TEMPLATES / provider / layer / "main.tf"
            for provider in PROVIDERS
            for layer in ("access", "workload")
        ),
        *(TEMPLATES / "workflows" / name for name in WORKFLOWS),
    }
    found = {path for path in TEMPLATES.rglob("*") if path.is_file()}
    assert found == expected | {TEMPLATES / "README.md"}


def test_every_template_placeholder_is_documented() -> None:
    readme = _text(TEMPLATES / "README.md")
    for path in sorted(TEMPLATES.rglob("*.tf")) + sorted((TEMPLATES / "workflows").glob("*.yml")):
        tokens = set(re.findall(r"<([a-z0-9-]+)>", _text(path)))
        unknown = tokens - PLACEHOLDERS
        assert not unknown, f"{path}: undocumented placeholders {sorted(unknown)}"
        for token in tokens:
            assert f"<{token}>" in readme, f"{path}: <{token}> is missing from the README"


@pytest.mark.parametrize(
    "path", sorted(TEMPLATES.rglob("*.tf")), ids=lambda p: f"{p.parent.parent.name}/{p.parent.name}"
)
def test_hcl_braces_and_brackets_are_balanced(path: Path) -> None:
    text = _text(path)
    stripped = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    assert stripped.count("{") == stripped.count("}")
    assert stripped.count("[") == stripped.count("]")
    assert stripped.count("(") == stripped.count(")")
    assert text.startswith("# Licensed to the Apache Software Foundation")


def test_aws_access_layer_pins_trust_and_protects_state() -> None:
    text = _text(TEMPLATES / "aws" / "access" / "main.tf")
    for needle in (
        'backend "s3"',
        "use_lockfile = true",
        "encrypt      = true",
        "https://token.actions.githubusercontent.com",
        'resource "aws_iam_role" "plan"',
        'resource "aws_iam_role" "apply"',
        "token.actions.githubusercontent.com:repository_id",
        "token.actions.githubusercontent.com:repository_owner_id",
        "<repository-id>",
        "<repository-owner-id>",
        "<plan-environment>",
        "<apply-environment>",
        'resource "aws_s3_bucket_versioning" "state"',
        'resource "aws_s3_bucket_server_side_encryption_configuration" "state"',
        'resource "aws_s3_bucket_public_access_block" "state"',
    ):
        assert needle in text


def test_aws_workload_layer_publishes_without_owning_trust_provider() -> None:
    text = _text(TEMPLATES / "aws" / "workload" / "main.tf")
    for needle in (
        'backend "s3"',
        "<apply-environment>",
        "<repository-id>",
        "<repository-owner-id>",
        'resource "aws_s3_bucket_versioning" "published"',
        'resource "aws_s3_bucket_lifecycle_configuration" "published"',
        'resource "aws_s3_bucket_public_access_block" "published"',
    ):
        assert needle in text
    assert "aws_iam_openid_connect_provider" not in text


def test_gcp_access_layer_pins_workload_identity_and_protects_state() -> None:
    text = _text(TEMPLATES / "gcp" / "access" / "main.tf")
    for needle in (
        'backend "gcs"',
        'resource "google_iam_workload_identity_pool" "ci"',
        'resource "google_iam_workload_identity_pool_provider" "github"',
        "https://token.actions.githubusercontent.com",
        "assertion.repository_id == '${local.repository_id}'",
        "assertion.repository_owner_id == '${local.owner_id}'",
        'resource "google_service_account" "plan"',
        'resource "google_service_account" "apply"',
        "roles/iam.workloadIdentityUser",
        "environment:${local.plan_environment}",
        "environment:${local.apply_environment}",
        'resource "google_storage_bucket" "state"',
        "enabled = true",
        "default_kms_key_name",
    ):
        assert needle in text


def test_gcp_workload_layer_protects_published_bucket() -> None:
    text = _text(TEMPLATES / "gcp" / "workload" / "main.tf")
    for needle in (
        'backend "gcs"',
        "environment:${local.apply_environment}",
        'resource "google_storage_bucket" "published"',
        "is_locked        = true",
        "soft_delete_policy",
        "lifecycle_rule",
        'public_access_prevention    = "enforced"',
    ):
        assert needle in text
    assert "google_iam_workload_identity_pool" not in text


def test_azure_access_layer_pins_federated_identities_and_protects_state() -> None:
    text = _text(TEMPLATES / "azure" / "access" / "main.tf")
    for needle in (
        'backend "azurerm"',
        "use_azuread_auth     = true",
        'resource "azurerm_user_assigned_identity" "plan"',
        'resource "azurerm_user_assigned_identity" "apply"',
        'resource "azurerm_federated_identity_credential" "plan"',
        'resource "azurerm_federated_identity_credential" "apply"',
        "https://token.actions.githubusercontent.com",
        "environment:${local.plan_environment}",
        "environment:${local.apply_environment}",
        'role_definition_name = "Reader"',
        'role_definition_name = "Contributor"',
        "versioning_enabled  = true",
        "infrastructure_encryption_enabled = true",
    ):
        assert needle in text


def test_azure_workload_layer_protects_published_storage() -> None:
    text = _text(TEMPLATES / "azure" / "workload" / "main.tf")
    for needle in (
        'backend "azurerm"',
        "environment:${local.apply_environment}",
        'resource "azurerm_storage_account" "published"',
        "versioning_enabled  = true",
        "restore_policy",
        "azurerm_storage_container_immutability_policy",
        'container_access_type = "private"',
    ):
        assert needle in text
    assert 'resource "azurerm_federated_identity_credential" "plan"' not in text


@pytest.mark.parametrize("name", WORKFLOWS)
def test_workflow_template_is_valid_yaml_with_expected_jobs(name: str) -> None:
    text = _normalized_workflow(name)
    parsed = loads(text)
    assert isinstance(parsed, dict)
    assert set(parsed["jobs"]) == {"check", "plan", "apply"}
    assert parsed["permissions"] == {}
    assert parsed["jobs"]["check"]["permissions"] == {"contents": "read"}
    assert parsed["jobs"]["plan"]["permissions"] == {"contents": "read", "id-token": "write"}
    assert parsed["jobs"]["apply"]["permissions"] == {"contents": "read", "id-token": "write"}
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "<" not in re.sub(r"\$\{\{[^}]*\}\}", "", body)


@pytest.mark.parametrize("name", WORKFLOWS)
def test_workflow_template_has_fork_guard_plan_and_scheduled_drift(name: str) -> None:
    text = _normalized_workflow(name)
    job_check, rest = text.split("\n  plan:", 1)
    assert "github.event.pull_request.head.repo.full_name == github.repository" in job_check
    assert "github.event.pull_request.head.repo.full_name == github.repository" in rest
    assert "environment: cloud-plan" in rest
    assert "environment: cloud-apply" in rest
    assert "schedule:" in text and "cron:" in text
    assert "-detailed-exitcode" in text
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in text
    assert "pull_request_target" not in text
    assert "workflow_run" not in text


@pytest.mark.parametrize("name", WORKFLOWS)
def test_workflow_actions_are_pinned_and_checkout_drops_credentials(name: str) -> None:
    text = _normalized_workflow(name)
    uses = re.findall(r"uses:\s+(\S+)", text)
    assert uses
    for reference in uses:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", reference), reference
    checkouts = text.count("actions/checkout@")
    assert checkouts == 3
    assert text.count("persist-credentials: false") == checkouts


def test_terraform_and_opentofu_workflows_differ_only_in_tool() -> None:
    terraform = _normalized_workflow("cloud-terraform.yml")
    opentofu = _normalized_workflow("cloud-opentofu.yml")
    assert "hashicorp/setup-terraform@" in terraform
    assert "terraform fmt -check -recursive && terraform init" in terraform
    assert "opentofu/setup-opentofu@" in opentofu
    assert "tofu fmt -check -recursive && tofu init" in opentofu
    assert "hashicorp/setup-terraform@" not in opentofu
    assert "terraform " not in opentofu
    assert "tofu " not in terraform
    assert len(terraform.splitlines()) == len(opentofu.splitlines())


@pytest.mark.parametrize("name", WORKFLOWS)
def test_workflow_passes_zizmor(name: str, tmp_path: Path) -> None:
    binary = shutil.which("zizmor")
    if binary is None:
        pytest.skip("zizmor is not installed")
    workflow = tmp_path / ".github" / "workflows" / "cloud.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(_normalized_workflow(name), encoding="utf-8")
    result = subprocess.run(
        [binary, "--offline", "--no-config", "--no-progress", "--format=plain", str(workflow)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
