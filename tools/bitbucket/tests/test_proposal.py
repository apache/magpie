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

"""`pr get --proposal` on Cloud and Data Center."""

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from magpie_bitbucket.cli import main
from magpie_bitbucket.client import BitbucketError

CLOUD_PR = {
    "id": 7,
    "title": "Fix parser",
    "description": "Details",
    "state": "OPEN",
    "source": {"branch": {"name": "fix/parser"}, "commit": {"hash": "abc123def456"}},
    "destination": {"branch": {"name": "main"}},
}
DATACENTER_PR = {
    "id": 7,
    "title": "Fix parser",
    "description": "Details",
    "state": "OPEN",
    "fromRef": {"displayId": "fix/parser", "latestCommit": "abc123def456"},
    "toRef": {"displayId": "main"},
}
PULL_REQUESTS: dict[str, dict[str, Any]] = {"cloud": CLOUD_PR, "datacenter": DATACENTER_PR}
PUSHED: dict[str, dict[str, Any]] = {
    "cloud": {**CLOUD_PR, "source": {"branch": {"name": "fix/parser"}, "commit": {"hash": "fff123def456"}}},
    "datacenter": {**DATACENTER_PR, "fromRef": {"displayId": "fix/parser", "latestCommit": "fff123def456"}},
}
RETARGETED: dict[str, dict[str, Any]] = {
    "cloud": {**CLOUD_PR, "destination": {"branch": {"name": "release"}}},
    "datacenter": {**DATACENTER_PR, "toRef": {"displayId": "release"}},
}


@pytest.fixture(params=["cloud", "datacenter"])
def kind(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("BITBUCKET_KIND", request.param)
    monkeypatch.setenv("BITBUCKET_BASE_URL", "https://bitbucket.example.test")
    monkeypatch.setenv("BITBUCKET_PROJECT_KEY", "MAGPIE")
    monkeypatch.setenv("BITBUCKET_WORKSPACE", "apache")
    monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")
    monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
    monkeypatch.delenv("BITBUCKET_AUTH_SCHEME", raising=False)
    return str(request.param)


@pytest.fixture
def backend(kind: str) -> Iterator[MagicMock]:
    """Replace every read of the selected backend with a canned answer."""
    build = {"state": "SUCCESSFUL", "name": "ci", "key": "ci"}
    reads = MagicMock()
    reads.get_pull_request.return_value = PULL_REQUESTS[kind]
    reads.get_pull_request_diff.return_value = {"pull_request_id": "7", "body": "diff --git a/x b/x\n"}
    reads.get_pull_request_commits.return_value = {
        "pull_request_id": "7",
        "values": [{"hash": "abc123def456", "id": "abc123def456", "message": "Fix parser"}],
    }
    reads.get_pull_request_status.return_value = {
        "pull_request_id": "7",
        "pull_request": PULL_REQUESTS[kind],
        "values": [build],
    }
    with patch("magpie_bitbucket.cli._backend", return_value=reads):
        yield reads


def test_proposal_holds_every_part(kind: str, backend: MagicMock, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["pr", "get", "7", "--proposal"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == f"bitbucket-{kind}"
    assert output["id"] == "7"
    assert output["description"] == "Details"
    assert output["base"] == output["target"] == "main"
    assert output["diff"] == "diff --git a/x b/x\n"
    assert len(output["commits"]) == 1
    assert output["checks"] == "passing"
    assert output["mergeable"] == "unknown"
    assert "raw" not in output


def test_proposal_is_null_for_a_missing_pull_request(
    backend: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    backend.get_pull_request.side_effect = BitbucketError("HTTP 404", status=404)

    assert main(["pr", "get", "7", "--proposal"]) == 0

    assert json.loads(capsys.readouterr().out) is None
    backend.get_repository.assert_called_once()


def test_proposal_fails_when_the_repository_is_not_readable(backend: MagicMock) -> None:
    backend.get_pull_request.side_effect = BitbucketError("HTTP 404 pull request", status=404)
    backend.get_repository.side_effect = BitbucketError("HTTP 404 repository", status=404)

    with pytest.raises(BitbucketError, match="repository"):
        main(["pr", "get", "7", "--proposal"])


@pytest.mark.parametrize("status", [401, 403, 500, None])
def test_proposal_keeps_other_errors(status: int | None, backend: MagicMock) -> None:
    backend.get_pull_request.side_effect = BitbucketError("no answer", status=status)

    with pytest.raises(BitbucketError, match="no answer"):
        main(["pr", "get", "7", "--proposal"])


def test_a_missing_part_is_an_error_and_not_null(backend: MagicMock) -> None:
    backend.get_pull_request_diff.side_effect = BitbucketError("HTTP 404 diff", status=404)

    with pytest.raises(BitbucketError, match="404 diff"):
        main(["pr", "get", "7", "--proposal"])


@pytest.mark.parametrize("change", ["pushed", "retargeted", "merged"])
def test_proposal_refuses_mixed_revisions(change: str, kind: str, backend: MagicMock) -> None:
    after = {
        "pushed": PUSHED[kind],
        "retargeted": RETARGETED[kind],
        "merged": {**PULL_REQUESTS[kind], "state": "MERGED"},
    }[change]
    backend.get_pull_request.side_effect = [PULL_REQUESTS[kind], after]

    with pytest.raises(BitbucketError, match="changed while it was being read"):
        main(["pr", "get", "7", "--proposal"])


def test_proposal_needs_the_source_commit(backend: MagicMock) -> None:
    backend.get_pull_request.return_value = {"id": 7, "state": "OPEN"}

    with pytest.raises(BitbucketError, match="did not report the pull request's source commit"):
        main(["pr", "get", "7", "--proposal"])

    # It fails on the first answer, before the diff, commits and checks are read.
    backend.get_pull_request_diff.assert_not_called()
    backend.get_pull_request_commits.assert_not_called()
    backend.get_pull_request_status.assert_not_called()


def test_get_without_the_flag_reads_only_the_pull_request(
    backend: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["pr", "get", "7"]) == 0

    assert json.loads(capsys.readouterr().out)["diff"] is None
    backend.get_pull_request.assert_called_once()
    backend.get_pull_request_diff.assert_not_called()
