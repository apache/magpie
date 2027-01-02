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

"""Data Center `pr decline` and `pr reject`."""

import json
from pathlib import Path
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


OPEN = {"id": 9, "state": "OPEN", "version": 4}
DECLINED = {"id": 9, "state": "DECLINED", "version": 5}
COMMENT = {"id": 301, "text": "Out of scope.", "author": {"displayName": "Alice"}}
BASE = "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9"
WRITE = "magpie_bitbucket.datacenter.write_request_with_metadata"


def answer(body: Any, status: int = 200) -> WriteResponse:
    return WriteResponse(status=status, location=None, body=body)


def test_decline_pins_the_version_it_read() -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch(WRITE, return_value=answer(DECLINED)) as write,
    ):
        result = datacenter.decline_pull_request(load_config(), "9")

    assert result == {"pull_request_id": "9", "pull_request": DECLINED}
    write.assert_called_once()
    assert write.call_args.args[0] == f"{BASE}/decline?version=4"
    # The body stays JSON, even when empty, so the request carries a JSON content type.
    assert write.call_args.kwargs == {"method": "POST", "payload": {}}


@pytest.mark.parametrize(
    ("pull_request", "message"),
    [
        ({**OPEN, "state": "MERGED"}, "is MERGED, not OPEN"),
        ({**OPEN, "state": "DECLINED"}, "is DECLINED, not OPEN"),
        ({"id": 9}, "is unknown, not OPEN"),
        ({"id": 9, "state": "OPEN"}, "valid nonnegative version"),
        ({**OPEN, "version": True}, "valid nonnegative version"),
    ],
)
def test_decline_and_reject_write_nothing_when_the_pull_request_is_not_ready(
    pull_request: dict[str, Any], message: str
) -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=pull_request),
        patch(WRITE) as write,
        patch("magpie_bitbucket.datacenter.post_json") as post,
    ):
        with pytest.raises(BitbucketError, match=message):
            datacenter.decline_pull_request(load_config(), "9")
        with pytest.raises(BitbucketError, match=message):
            datacenter.reject_pull_request(load_config(), "9", "Out of scope.")

    write.assert_not_called()
    post.assert_not_called()


def _decline_failure(error: BitbucketError | None, body: Any = None) -> BitbucketError:
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch(WRITE, side_effect=error, return_value=answer(body)),
        pytest.raises(BitbucketError) as exc,
    ):
        datacenter.decline_pull_request(load_config(), "9")
    return exc.value


def _decline_error(error: BitbucketError | None) -> str:
    return str(_decline_failure(error))


def test_decline_reports_a_stale_version_as_a_refusal() -> None:
    assert _decline_error(BitbucketError("HTTP 409: out of date", status=409)) == "HTTP 409: out of date"


@pytest.mark.parametrize(
    "error",
    [
        BitbucketError("Timed out"),
        BitbucketError("HTTP 408", status=408),
        BitbucketError("HTTP 502", status=502),
        None,
    ],
)
def test_decline_reports_an_ambiguous_failure_as_unknown(error: BitbucketError | None) -> None:
    message = _decline_error(error)

    assert "outcome unknown" in message
    assert "`pr get 9` before retrying" in message


@pytest.mark.parametrize("status", [None, 408, 502, 503])
def test_decline_keeps_the_http_status_of_an_ambiguous_failure(status: int | None) -> None:
    failure = _decline_failure(BitbucketError("failed", status=status))

    assert "outcome unknown" in str(failure)
    assert failure.status == status


@pytest.mark.parametrize("body", [[], "declined", 9])
def test_decline_reports_a_non_object_answer_as_unknown(body: Any) -> None:
    message = str(_decline_failure(None, body))

    assert "outcome unknown" in message
    assert "not a pull request" in message


def test_decline_quotes_the_action_in_the_url() -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch(WRITE, return_value=answer(DECLINED)) as write,
    ):
        datacenter._post_pull_request_transition(load_config(), "9", "decline/../merge", 4, {})

    assert write.call_args.args[0] == f"{BASE}/decline%2F..%2Fmerge?version=4"


def test_reject_posts_the_reason_before_declining() -> None:
    calls = MagicMock()
    calls.comment.return_value = {"pull_request_id": "9", "comment": COMMENT}
    calls.decline.return_value = answer(DECLINED)
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch("magpie_bitbucket.datacenter.create_pull_request_comment", calls.comment),
        patch(WRITE, calls.decline),
    ):
        result = datacenter.reject_pull_request(load_config(), "9", "Out of scope.")

    assert [call[0] for call in calls.mock_calls] == ["comment", "decline"]
    assert result["comment"] == COMMENT
    assert result["pull_request"] == DECLINED


def test_reject_reports_a_posted_reason_when_the_decline_fails() -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch(
            "magpie_bitbucket.datacenter.create_pull_request_comment",
            return_value={"pull_request_id": "9", "comment": COMMENT},
        ) as comment,
        patch(WRITE, side_effect=BitbucketError("HTTP 409: out of date", status=409)),
        pytest.raises(BitbucketError, match="reason was posted") as exc,
    ):
        datacenter.reject_pull_request(load_config(), "9", "Out of scope.")

    comment.assert_called_once()
    assert "before retrying" in str(exc.value)
    assert "HTTP 409: out of date" in str(exc.value)


def test_reject_refuses_an_empty_reason_before_any_request() -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_json") as get,
        pytest.raises(BitbucketError, match="must not be empty"),
    ):
        datacenter.reject_pull_request(load_config(), "9", "  ")

    get.assert_not_called()


def test_cli_reject_and_decline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    reason_file = tmp_path / "reason.md"
    reason_file.write_text("Out of scope.", encoding="utf-8")
    with (
        patch("magpie_bitbucket.datacenter.get_json", return_value=OPEN),
        patch(
            "magpie_bitbucket.datacenter.create_pull_request_comment",
            return_value={"pull_request_id": "9", "comment": COMMENT},
        ),
        patch(WRITE, return_value=answer(DECLINED)),
    ):
        assert main(["pr", "reject", "9", "--reason-file", str(reason_file)]) == 0
        rejected = json.loads(capsys.readouterr().out)
        assert main(["pr", "decline", "9"]) == 0
        declined = json.loads(capsys.readouterr().out)

    assert rejected["ok"] is True
    assert rejected["backend"] == "bitbucket-datacenter"
    assert rejected["comment"]["body"] == "Out of scope."
    assert rejected["pull_request"]["state"] == "DECLINED"
    assert declined["ok"] is True
    assert declined["pull_request"]["state"] == "DECLINED"
