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
"""The organization community health read."""

import tomllib
from pathlib import Path

import pytest

from vetted_ops import cli, config, ops

POLICY = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[callers]
"repo-hardening-audit" = ["org-community-health"]
"""


@pytest.fixture()
def policy(tmp_path: Path) -> config.Config:
    ws = tmp_path / "scratch"
    ws.mkdir()
    ws.chmod(0o700)
    path = tmp_path / "config.toml"
    path.write_text(POLICY.format(workspace=ws))
    return config.load(path)


def _argv(policy: config.Config, name: str, *values: str) -> list[str]:
    op = ops.resolve(name)
    params, _ = cli._validate_params(op, list(values), policy)
    built = cli.build_argv(op, params, policy)
    assert isinstance(built, list)
    return built


def test_the_operation_is_a_read_with_no_parameters() -> None:
    op = ops.OPS["org-community-health"]
    assert op.params == ()
    assert not op.writes


def test_the_query_reads_the_organization_github_repository_from_policy(policy: config.Config) -> None:
    argv = _argv(policy, "org-community-health")
    assert argv[:3] == ["gh", "api", "graphql"]
    assert "owner=acme" in argv
    query = next(arg.removeprefix("query=") for arg in argv if arg.startswith("query="))
    assert 'repository(owner:$owner,name:".github")' in query
    assert 'expression:"HEAD:SECURITY.md"' in query
    assert 'expression:"HEAD:.github/SECURITY.md"' in query
    assert 'expression:"HEAD:docs/SECURITY.md"' in query


def test_the_operation_is_granted_to_repo_hardening_audit() -> None:
    grants = tomllib.loads((Path(cli.__file__).parent / "caller_grants.toml").read_text(encoding="utf-8"))[
        "callers"
    ]
    assert "org-community-health" in grants["repo-hardening-audit"]
