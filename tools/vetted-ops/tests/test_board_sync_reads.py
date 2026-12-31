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
"""The issue-board-sync reads."""

from pathlib import Path

import pytest

from vetted_ops import cli, config, ops

READS = ("gql-board-items", "gql-board-open-issues", "gql-board-open-prs")

POLICY = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[callers]
"issue-board-sync" = ["gql-board-items", "gql-board-open-issues", "gql-board-open-prs"]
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


def test_the_board_owner_comes_from_the_policy(policy: config.Config) -> None:
    argv = _argv(policy, "gql-board-items", "627")
    assert "owner=acme" in argv and "number=627" in argv
    assert "--paginate" in argv and "--slurp" in argv


@pytest.mark.parametrize("number", ["-1", "1 2", "other/7", "7\n"])
def test_a_board_is_a_plain_number(policy: config.Config, number: str) -> None:
    with pytest.raises(ops.ParamError):
        _argv(policy, "gql-board-items", number)


@pytest.mark.parametrize("name", READS[1:])
def test_the_open_reads_are_pinned_to_the_policy_repository(policy: config.Config, name: str) -> None:
    argv = _argv(policy, name)
    assert "owner=acme" in argv and "repo=product" in argv
    assert "--paginate" in argv and "--slurp" in argv


@pytest.mark.parametrize("name", READS)
def test_they_are_reads(name: str) -> None:
    assert not ops.OPS[name].writes
    text = (ops.QUERIES_DIR / f"{name.removeprefix('gql-')}.graphql").read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert code.lstrip().startswith("query(")
    # `gh --paginate` follows the only pageInfo there is.
    assert code.count("pageInfo") == 1 and "$endCursor" in code
