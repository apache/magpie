# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

from __future__ import annotations

from pathlib import Path

import pytest

from repo_hardening.checks_files import Context, check_state_backend


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def test_hcl11_no_infra_code_passes(tmp_path: Path) -> None:
    _write(tmp_path, {"README.md": "hello\n"})
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert outcome.passed == "no infrastructure code"
    assert not outcome.gaps


def test_hcl11_missing_backend_is_gap(tmp_path: Path) -> None:
    _write(tmp_path, {"infra/main.tf": 'resource "null_resource" "x" {}\n'})
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert outcome.gaps == ["infra: no remote state backend configured in infrastructure code"]


def test_hcl11_local_backend_is_gap(tmp_path: Path) -> None:
    _write(tmp_path, {"infra/main.tf": 'terraform {\n  backend "local" {}\n}\n'})
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert outcome.gaps == ["infra: infrastructure state uses a local backend instead of a remote backend"]


def test_hcl11_remote_backend_passes_with_confirm(tmp_path: Path) -> None:
    _write(tmp_path, {"infra/main.tf": 'terraform {\n  backend "s3" {\n    bucket = "state"\n  }\n}\n'})
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert not outcome.gaps
    assert outcome.passed is not None and "s3" in outcome.passed
    assert outcome.confirm is not None and "locking, versioning and encryption" in outcome.confirm


@pytest.mark.parametrize(
    ("files", "passed"),
    [
        ({}, "no infrastructure code"),
        ({"infra/main.tf": 'terraform {\n  backend "s3" {}\n}\n'}, "remote state backend (s3) configured"),
    ],
)
def test_hcl11_ignores_a_workflow_it_does_not_read(
    tmp_path: Path, files: dict[str, str], passed: str
) -> None:
    # H-CL-11 reads only the infrastructure code, so a workflow that does not parse
    # must not turn its answer into "could not read".
    _write(tmp_path, {".github/workflows/broken.yml": "on: [push\n", **files})
    ctx = Context.load(tmp_path, "self-admin")
    assert ctx.unreadable(include_actions=False)
    outcome = check_state_backend(ctx)
    assert not outcome.unreadable
    assert not outcome.gaps
    assert outcome.passed == passed


@pytest.mark.parametrize(
    "commented",
    [
        'terraform {\n  # backend "s3" {}\n}\n',
        'terraform {\n  // backend "s3" {}\n}\n',
        'terraform {\n  /*\n  backend "s3" {}\n  */\n}\n',
    ],
)
def test_hcl11_commented_backend_is_gap(tmp_path: Path, commented: str) -> None:
    _write(tmp_path, {"infra/backend.tf": commented})
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert outcome.gaps == ["infra: no remote state backend configured in infrastructure code"]


def test_hcl11_two_roots_one_missing_backend_is_gap(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "access/backend.tf": 'terraform {\n  backend "s3" {}\n}\n',
            "workload/main.tf": 'resource "null_resource" "x" {}\n',
        },
    )
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert outcome.gaps == ["workload: no remote state backend configured in infrastructure code"]


def test_hcl11_child_module_is_skipped(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "access/main.tf": 'terraform {\n  backend "s3" {}\n}\nmodule "child" {\n  source = "../modules/child"\n}\n',
            "modules/child/main.tf": 'terraform {\n  required_providers {\n    aws = {\n      source = "hashicorp/aws"\n    }\n  }\n}\n',
        },
    )
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert not outcome.gaps
    assert outcome.passed is not None and "s3" in outcome.passed


def test_hcl11_child_module_with_map_before_source_is_skipped(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "access/main.tf": (
                'terraform {\n  backend "s3" {}\n}\n'
                'module "vpc" {\n'
                "  providers = { aws = aws.east }\n"
                '  source    = "../modules/vpc"\n'
                "}\n"
            ),
            "modules/vpc/main.tf": 'resource "null_resource" "vpc" {}\n',
        },
    )
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert not outcome.gaps
    assert outcome.passed is not None and "s3" in outcome.passed


def test_hcl11_hcp_cloud_block_passes_with_confirm(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "infra/main.tf": 'terraform {\n  cloud {\n    organization = "acme"\n  }\n}\n',
        },
    )
    outcome = check_state_backend(Context.load(tmp_path, "self-admin"))
    assert not outcome.gaps
    assert outcome.passed is not None and "cloud" in outcome.passed
    assert outcome.confirm is not None and "locking, versioning and encryption" in outcome.confirm
