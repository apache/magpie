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

"""Data Center `pr merge`."""

import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from magpie_bitbucket import datacenter
from magpie_bitbucket.cli import main
from magpie_bitbucket.client import BitbucketError, WriteResponse, load_config


@pytest.fixture(autouse=True)
def datacenter_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BITBUCKET_KIND", "datacenter")
    monkeypatch.setenv("BITBUCKET_BASE_URL", "https://bitbucket.example.test")
    monkeypatch.setenv("BITBUCKET_PROJECT_KEY", "MAGPIE")
    monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")
    monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
    monkeypatch.delenv("BITBUCKET_AUTH_SCHEME", raising=False)


HEAD = "abc123def4567890abc123def4567890abc123de"
OTHER = "fff123def4567890abc123def4567890abc123de"
BASE = "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie"
OPEN = {"id": 9, "state": "OPEN", "version": 4, "fromRef": {"latestCommit": HEAD}}
MERGED = {
    "id": 9,
    "state": "MERGED",
    "version": 5,
    "fromRef": {"latestCommit": HEAD},
    "properties": {"mergeCommit": {"id": "9999999", "displayId": "9999999"}},
}


def _settings(*enabled: str) -> dict[str, Any]:
    known = ("no-ff", "ff", "ff-only", "rebase-no-ff", "rebase-ff-only", "squash", "squash-ff-only")
    return {"mergeConfig": {"strategies": [{"id": item, "enabled": item in enabled} for item in known]}}


def _merge(
    *,
    strategy: str = "squash",
    pin: str = HEAD,
    settings: dict[str, Any] | None = None,
    pull_request: dict[str, Any] = OPEN,
    answer: Any = MERGED,
    status: int = 200,
) -> tuple[dict[str, Any] | BitbucketError, MagicMock, MagicMock]:
    """Run one merge against canned answers; return its result or error, and both mocks."""
    reads = [settings or _settings("no-ff", "squash", "rebase-ff-only"), pull_request]
    response = answer if isinstance(answer, BitbucketError) else WriteResponse(status, None, answer)
    with (
        patch("magpie_bitbucket.datacenter.get_json", side_effect=reads) as get,
        patch("magpie_bitbucket.datacenter.write_request_with_metadata", side_effect=[response]) as write,
    ):
        try:
            return datacenter.merge_pull_request(load_config(), "9", strategy, pin), get, write
        except BitbucketError as exc:
            return exc, get, write


@pytest.mark.parametrize(
    ("strategy", "enabled", "expected"),
    [
        ("merge", ("no-ff",), "no-ff"),
        ("squash", ("no-ff", "squash", "squash-ff-only"), "squash"),
        ("squash", ("squash-ff-only",), "squash-ff-only"),
        ("rebase", ("rebase-no-ff", "rebase-ff-only"), "rebase-ff-only"),
        ("rebase", ("rebase-no-ff",), "rebase-no-ff"),
    ],
)
def test_merge_uses_an_enabled_strategy_and_pins_the_version(
    strategy: str, enabled: tuple[str, ...], expected: str
) -> None:
    result, get, write = _merge(strategy=strategy, settings=_settings(*enabled))

    assert isinstance(result, dict)
    assert result["backend_strategy"] == expected
    assert result["source_commit"] == HEAD
    assert [call.args[0] for call in get.call_args_list] == [
        f"{BASE}/settings/pull-requests",
        f"{BASE}/pull-requests/9",
    ]
    write.assert_called_once()
    assert write.call_args.args[0] == f"{BASE}/pull-requests/9/merge?version=4"
    assert write.call_args.kwargs == {"method": "POST", "payload": {"strategyId": expected}}


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ({"strategy": "squash", "settings": _settings("no-ff", "ff")}, "it allows: no-ff, ff"),
        ({"settings": _settings()}, "it allows: none"),
        ({"settings": {"requiredAllApprovers": True}}, "did not report the repository's merge strategies"),
        ({"strategy": "octopus"}, "Unsupported pull request merge strategy"),
        ({"pin": "abc"}, "7 to 40 hexadecimal characters"),
        ({"pin": OTHER}, "source commit changed"),
        ({"pull_request": {**OPEN, "state": "MERGED"}}, "is MERGED, not OPEN"),
        ({"pull_request": {**OPEN, "version": None}}, "valid nonnegative version"),
        ({"pull_request": {"id": 9, "state": "OPEN", "version": 4}}, "fromRef.latestCommit"),
    ],
)
def test_merge_refuses_before_writing(case: dict[str, Any], message: str) -> None:
    result, _, write = _merge(**case)

    assert isinstance(result, BitbucketError)
    assert message in str(result)
    write.assert_not_called()


def test_merge_accepts_a_short_pin() -> None:
    result, _, _ = _merge(pin=HEAD[:7].upper())

    assert isinstance(result, dict)
    assert result["source_commit"] == HEAD


def test_merge_reports_a_veto_or_stale_version_as_a_refusal() -> None:
    result, _, _ = _merge(answer=BitbucketError("HTTP 409: merge vetoed", status=409))

    assert str(result) == "HTTP 409: merge vetoed"


@pytest.mark.parametrize(
    "answer", [BitbucketError("Timed out"), BitbucketError("HTTP 503", status=503), None]
)
def test_merge_reports_an_ambiguous_failure_as_unknown(answer: BitbucketError | None) -> None:
    result, _, write = _merge(answer=answer)

    assert isinstance(result, BitbucketError)
    assert "outcome unknown" in str(result)
    write.assert_called_once()


@pytest.mark.parametrize("status", [None, 502, 503])
def test_merge_keeps_the_http_status_of_an_ambiguous_failure(status: int | None) -> None:
    result, _, _ = _merge(answer=BitbucketError("failed", status=status))

    assert isinstance(result, BitbucketError)
    assert "outcome unknown" in str(result)
    assert result.status == status


@pytest.mark.parametrize("answer", [[], "merged", 9])
def test_merge_reports_a_non_object_answer_as_unknown(answer: Any) -> None:
    result, _, _ = _merge(answer=answer)

    assert isinstance(result, BitbucketError)
    assert "not a pull request" in str(result)


@pytest.mark.parametrize("status", [200, 201])
def test_merge_reports_the_status_bitbucket_answered_with(status: int) -> None:
    result, _, _ = _merge(status=status)

    assert isinstance(result, dict)
    assert result["http_status"] == status


@pytest.mark.parametrize(
    "answer",
    [{**MERGED, "state": "OPEN"}, {**MERGED, "fromRef": {"latestCommit": OTHER}}, {"state": "MERGED"}],
)
def test_merge_never_reports_an_unconfirmed_merge_as_done(answer: dict[str, Any]) -> None:
    result, _, _ = _merge(answer=answer)

    assert isinstance(result, BitbucketError)
    assert "before doing anything else" in str(result)


@pytest.mark.parametrize(
    ("answer", "landed_ref"),
    [(MERGED, "9999999"), ({key: MERGED[key] for key in MERGED if key != "properties"}, None)],
)
def test_cli_merge(
    answer: dict[str, Any], landed_ref: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json", side_effect=[_settings("squash"), OPEN]),
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=WriteResponse(200, None, answer),
        ),
    ):
        code = main(["pr", "merge", "9", "--strategy", "squash", "--expected-source-commit", HEAD])

    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["backend"] == "bitbucket-datacenter"
    assert output["merge_status"] == "merged"
    assert output["landed_ref"] == landed_ref
    assert output["backend_strategy"] == "squash"
