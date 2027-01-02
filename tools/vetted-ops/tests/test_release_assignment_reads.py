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

"""Tests for the read-only release-assignment operations in vetted-ops (#3772)."""

from pathlib import Path

import pytest

from vetted_ops import cli, config, ops


@pytest.fixture
def policy(tmp_path: Path) -> config.Config:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    return config.Config(
        tracker_repo="acme/tracker",
        upstream_repo="acme/product",
        workspace=workspace,
        values={"pr_states": ["open", "closed", "merged", "all"]},
        endpoints={},
        callers={},
        policy_path=tmp_path / "config.toml",
        base=tmp_path,
        approved=False,
    )


def test_repo_milestone_list_reads_all_upstream_milestones(policy: config.Config) -> None:
    op = ops.resolve("repo-milestone-list")
    assert op.writes is False
    params, _ = cli._validate_params(op, [], policy)
    assert cli.build_argv(op, params, policy) == [
        "gh",
        "api",
        "repos/acme/product/milestones?state=all",
        "--paginate",
    ]


def test_repo_issue_list_unassigned_filters_no_milestone(policy: config.Config) -> None:
    op = ops.resolve("repo-issue-list-unassigned")
    assert op.writes is False
    params, _ = cli._validate_params(op, [], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:7] == ["gh", "issue", "list", "--repo", "acme/product", "--state", "open"]
    assert argv[7:9] == ["--search", "no:milestone"]
    assert "--json" in argv


@pytest.mark.parametrize("state", ["open", "merged"])
def test_repo_pr_list_unassigned_filters_no_milestone(policy: config.Config, state: str) -> None:
    op = ops.resolve("repo-pr-list-unassigned")
    assert op.writes is False
    params, _ = cli._validate_params(op, [state], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:7] == ["gh", "pr", "list", "--repo", "acme/product", "--state", state]
    assert argv[7:9] == ["--search", "no:milestone"]
    json_fields = argv[argv.index("--json") + 1]
    assert "closingIssuesReferences" in json_fields
    assert "mergedAt" in json_fields


def test_repo_pr_list_unassigned_rejects_invalid_state(policy: config.Config) -> None:
    op = ops.resolve("repo-pr-list-unassigned")
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["invalid-state"], policy)
