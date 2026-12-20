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

"""Tests for the registry-upload measures H-RL-08 to H-RL-13.

The file checks run on small checkouts written here; the API checks H-RL-08
and H-RL-11 read the ``hardened`` and ``weak`` fixture workflows through
``--repo`` and saved reads written here.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from repo_hardening import checks_api, checks_files
from repo_hardening.checks_api import Context, Reads, save_name

HEADER = "# SPDX-License-Identifier: Apache-2.0\n"


def _checkout(tmp_path: Path, workflows: dict[str, str]) -> Path:
    root = tmp_path / "repo"
    directory = root / ".github" / "workflows"
    directory.mkdir(parents=True)
    for name, text in workflows.items():
        (directory / name).write_text(HEADER + text, encoding="utf-8")
    return root


def _file_status(root: Path, measure_id: str) -> tuple[str, str]:
    outcome = checks_files.CHECKS[measure_id](checks_files.Context.load(root, "self-admin"))
    result = checks_files.finish({"id": measure_id, "detect": ""}, outcome)
    return result["status"], result["evidence"]


ONE_JOB_UPLOAD = """\
name: Release
on:
  push:
    branches: [main]
permissions:
  id-token: write
jobs:
  release:
    runs-on: ubuntu-24.04
    steps:
      - run: uv build
      - run: uv publish
"""

DOCS_ONLY = """\
name: Docs
on:
  push:
    tags: ["v*"]
permissions: {}
jobs:
  deploy:
    runs-on: ubuntu-24.04
    steps:
      - run: aws s3 sync site s3://example-docs
"""


@pytest.mark.parametrize("measure_id", ["H-RL-09", "H-RL-10", "H-RL-12", "H-RL-13"])
def test_no_registry_upload_passes(tmp_path: Path, measure_id: str) -> None:
    status, evidence = _file_status(_checkout(tmp_path, {"docs.yml": DOCS_ONLY}), measure_id)
    assert status == "PASS"
    assert evidence == "no workflow uploads to a package registry"


@pytest.mark.parametrize(
    ("measure_id", "expected"),
    [
        ("H-RL-09", "does not verify the release tag's signature"),
        ("H-RL-10", "no start workflow dispatches it"),
        ("H-RL-12", "id-token: write at workflow level"),
        ("H-RL-13", "byte-for-byte comparison"),
    ],
)
def test_a_one_job_upload_is_a_gap(tmp_path: Path, measure_id: str, expected: str) -> None:
    status, evidence = _file_status(_checkout(tmp_path, {"release.yml": ONE_JOB_UPLOAD}), measure_id)
    assert status == "GAP"
    assert expected in evidence


def test_a_build_in_the_upload_job_is_a_gap(tmp_path: Path) -> None:
    _status, evidence = _file_status(_checkout(tmp_path, {"release.yml": ONE_JOB_UPLOAD}), "H-RL-12")
    assert "release.yml" in evidence and "builds in the upload job" in evidence


def test_id_token_on_a_job_that_does_not_upload_is_a_gap(tmp_path: Path) -> None:
    workflow = """\
name: Release
on:
  push:
    tags: ["v*"]
permissions: {}
jobs:
  build:
    runs-on: ubuntu-24.04
    permissions:
      id-token: write
    steps:
      - run: uv build
  publish:
    needs: build
    runs-on: ubuntu-24.04
    permissions:
      id-token: write
    steps:
      - uses: pypa/gh-action-pypi-publish@76f52bc884231f62b9a034ebfe128415bbaabdfc
"""
    status, evidence = _file_status(_checkout(tmp_path, {"release.yml": workflow}), "H-RL-12")
    assert status == "GAP"
    assert "job build" in evidence or "build" in evidence
    assert "does not upload" in evidence


def test_a_start_workflow_that_names_another_file_does_not_count(tmp_path: Path) -> None:
    starter = """\
name: Start
on: workflow_dispatch
permissions: {}
jobs:
  start:
    runs-on: ubuntu-24.04
    steps:
      - run: gh workflow run other.yml
"""
    root = _checkout(tmp_path, {"release.yml": ONE_JOB_UPLOAD, "start.yml": starter})
    status, evidence = _file_status(root, "H-RL-10")
    assert status == "GAP"
    assert "no start workflow dispatches it" in evidence


def test_upload_triggers_other_than_a_tag_are_named(tmp_path: Path) -> None:
    text = ONE_JOB_UPLOAD.replace(
        "    branches: [main]\n", "    branches: [main]\n  schedule:\n    - cron: '0 0 * * *'\n"
    )
    root = _checkout(tmp_path, {"release.yml": text})
    (workflow,) = checks_files.Context.load(root, "self-admin").readable
    gaps = checks_files.upload_trigger_gaps(workflow)
    assert any("schedule" in g for g in gaps)
    assert any("branch pushes" in g for g in gaps)


# --- the API checks ----------------------------------------------------------------------


def _environment(name: str, *, reviewers: bool = True, prevent_self: bool = True) -> dict[str, Any]:
    rules: list[dict[str, Any]] = []
    if reviewers:
        rules.append(
            {
                "type": "required_reviewers",
                "prevent_self_review": prevent_self,
                "reviewers": [{"type": "User", "reviewer": {"login": "rm-one"}}],
            }
        )
    return {
        "name": name,
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
        "protection_rules": rules,
    }


def _ruleset(ruleset_id: int, rules: list[str], actors: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": ruleset_id,
        "name": f"tags {ruleset_id}",
        "target": "tag",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "bypass_actors": actors,
        "rules": [{"type": kind} for kind in rules],
    }


TEAM = {"actor_id": 42, "actor_type": "Team", "bypass_mode": "always"}
WRITE_ROLE = {"actor_id": 4, "actor_type": "RepositoryRole", "bypass_mode": "always"}


def _reads(
    tmp_path: Path,
    *,
    environments: list[dict[str, Any]],
    policies: dict[str, list[dict[str, str]]],
    rulesets: list[dict[str, Any]],
) -> Path:
    directory = tmp_path / "saved"
    directory.mkdir()

    def put(name: str, value: Any, lines: bool = False) -> None:
        text = "".join(json.dumps(v) + "\n" for v in value) if lines else json.dumps(value) + "\n"
        (directory / name).write_text(text, encoding="utf-8")

    put("repo-settings.json", {"default_branch": "main"})
    put("environment-list.json", environments, lines=True)
    for name, items in policies.items():
        put(save_name("environment-branch-policies", name), items, lines=True)
    put("ruleset-list.json", [{k: r[k] for k in ("id", "name", "target", "enforcement")} for r in rulesets])
    for ruleset in rulesets:
        put(save_name("ruleset-get", str(ruleset["id"])), ruleset)
    return directory


GOOD_RULESETS = [_ruleset(1, ["update", "deletion"], []), _ruleset(2, ["creation"], [TEAM])]


def _api(tmp_path: Path, shared_repo, repo: str = "hardened", **reads: Any) -> Context:
    defaults: dict[str, Any] = {
        "environments": [_environment("pypi")],
        "policies": {"pypi": [{"name": "v*", "type": "tag"}]},
        "rulesets": GOOD_RULESETS,
    }
    defaults.update(reads)
    return Context(Reads(_reads(tmp_path, **defaults)), "self-admin", shared_repo(repo))


def test_rl_08_passes_for_protected_release_tags(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo))
    assert result.status == "PASS", result
    assert "tags v*" in result.evidence


def test_rl_08_needs_creation_limited_to_a_team(tmp_path: Path, shared_repo) -> None:
    rulesets = [_ruleset(1, ["update", "deletion"], []), _ruleset(2, ["creation"], [WRITE_ROLE])]
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo, rulesets=rulesets))
    assert result.status == "GAP"
    assert "release-managers team create them" in result.evidence


def test_rl_08_a_bypass_on_update_and_deletion_is_a_gap(tmp_path: Path, shared_repo) -> None:
    rulesets = [_ruleset(1, ["update", "deletion"], [TEAM]), _ruleset(2, ["creation"], [TEAM])]
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo, rulesets=rulesets))
    assert result.status == "GAP"
    assert "blocks updating and deleting" in result.evidence


def test_rl_08_branch_deployments_are_a_gap(tmp_path: Path, shared_repo) -> None:
    policies = {"pypi": [{"name": "v*", "type": "tag"}, {"name": "main", "type": "branch"}]}
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo, policies=policies))
    assert result.status == "GAP"
    assert "deploys from branches main" in result.evidence


def test_rl_08_a_missing_environment_is_a_gap(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo, environments=[], policies={}))
    assert result.status == "GAP"
    assert "'pypi' does not exist" in result.evidence


def test_rl_08_weak_upload_has_no_environment_and_runs_from_a_branch(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_08(_api(tmp_path, shared_repo, repo="weak"))
    assert result.status == "GAP"
    assert "uploads without a named environment" in result.evidence


@pytest.mark.parametrize("check", [checks_api.check_rl_08, checks_api.check_rl_11])
def test_without_a_checkout_the_api_checks_are_unknown(tmp_path: Path, check) -> None:
    ctx = Context(Reads(_reads(tmp_path, environments=[], policies={}, rulesets=[])), "self-admin", None)
    result = check(ctx)
    assert result.status == "UNKNOWN"
    assert "--repo" in result.evidence


def test_rl_11_passes_with_reviewers_and_the_approval_check(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_11(_api(tmp_path, shared_repo))
    assert result.status == "PASS", result


def test_rl_11_self_review_allowed_is_a_gap(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_11(
        _api(tmp_path, shared_repo, environments=[_environment("pypi", prevent_self=False)])
    )
    assert result.status == "GAP"
    assert "self-review allowed" in result.evidence


def test_rl_11_weak_upload_has_neither_reviewers_nor_the_check(tmp_path: Path, shared_repo) -> None:
    result = checks_api.check_rl_11(_api(tmp_path, shared_repo, repo="weak"))
    assert result.status == "GAP"
    assert "does not refuse an approval" in result.evidence
    assert "no environment with reviewers" in result.evidence
