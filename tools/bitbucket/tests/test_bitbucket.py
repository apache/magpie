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

import io
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from magpie_bitbucket import cloud, datacenter
from magpie_bitbucket import main as package_main
from magpie_bitbucket.cli import main
from magpie_bitbucket.client import (
    BitbucketError,
    NoAuthRedirectHandler,
    SameHostRedirectHandler,
    _require_https,
    get_json_with_header,
    load_config,
    make_auth_header,
    write_request_with_metadata,
)
from magpie_bitbucket.normalize import (
    created_issue_comment,
    created_pull_request,
    created_pull_request_comment,
    declined_pull_request,
    issue,
    issue_attachments,
    issue_comments,
    issue_list,
    merged_pull_request,
    pipeline,
    posted_pull_request_review,
    pull_request,
    pull_request_approval,
    pull_request_change_request,
    pull_request_commits,
    pull_request_diff,
    pull_request_discussion,
    pull_request_list,
    pull_request_merge_checks,
    pull_request_reviews,
    pull_request_status,
    pull_request_task,
    pull_request_tasks,
    rejected_pull_request,
    repository,
    repository_restrictions,
)


@pytest.fixture
def cloud_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BITBUCKET_KIND", "cloud")
    monkeypatch.setenv("BITBUCKET_CLOUD_USER", "alice@example.test")
    monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
    monkeypatch.setenv("BITBUCKET_WORKSPACE", "apache")
    monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")


@pytest.fixture
def datacenter_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BITBUCKET_KIND", "datacenter")
    monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
    monkeypatch.setenv("BITBUCKET_BASE_URL", "https://bitbucket.example.test/")
    monkeypatch.setenv("BITBUCKET_PROJECT_KEY", "MAGPIE")
    monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")


def make_mock_response(
    body: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> MagicMock:
    response = MagicMock()
    response.status = 200
    response.headers.get.side_effect = lambda name, default=None: (headers or {}).get(name, default)
    response.read.return_value = json.dumps(body).encode()
    return response


def make_mock_text_response(
    body: str,
    content_type: str = "text/x-diff",
    url: str = "https://bitbucket.example.test/diff",
) -> MagicMock:
    response = MagicMock()
    response.read.return_value = body.encode()
    response.headers.get_content_charset.return_value = "utf-8"
    response.headers.get.return_value = content_type
    response.geturl.return_value = url
    return response


def mock_opener(mock_build_opener: MagicMock, *bodies: dict[str, Any]) -> MagicMock:
    opener = MagicMock()
    opener.open.side_effect = [
        MagicMock(
            __enter__=MagicMock(return_value=make_mock_response(body)), __exit__=MagicMock(return_value=None)
        )
        for body in bodies
    ]
    mock_build_opener.return_value = opener
    return opener


def urllib_request(url: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={"Authorization": "Bearer token-123"},
        method="GET",
    )


def test_no_auth_redirect_handler_rejects_all_redirects() -> None:
    handler = NoAuthRedirectHandler()
    request = urllib_request("https://bitbucket.example.test/rest/api/1.0/foo")

    with pytest.raises(BitbucketError, match="refusing to forward credentials"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://bitbucket.example.test/rest/api/1.0/bar",
        )


def test_no_auth_redirect_handler_rejects_cross_origin_redirect() -> None:
    handler = NoAuthRedirectHandler()
    request = urllib_request("https://api.bitbucket.org/2.0/repositories/apache/magpie")

    with pytest.raises(BitbucketError, match="refusing to forward credentials"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://evil.example.test/redirect-target",
        )


def test_require_https_rejects_http() -> None:
    with pytest.raises(BitbucketError, match="Bitbucket API URLs must use HTTPS"):
        _require_https("http://bitbucket.example.test/rest/api/1.0/foo")


def test_same_host_redirect_handler_allows_same_origin() -> None:
    handler = SameHostRedirectHandler()
    request = urllib_request("https://bitbucket.example.test/rest/api/1.0/foo")

    redirected = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        "https://bitbucket.example.test/rest/api/1.0/bar",
    )

    assert redirected is not None
    assert redirected.full_url == "https://bitbucket.example.test/rest/api/1.0/bar"


def test_same_host_redirect_handler_rejects_different_host() -> None:
    handler = SameHostRedirectHandler()
    request = urllib_request("https://bitbucket.example.test/rest/api/1.0/foo")

    with pytest.raises(BitbucketError, match="refusing to forward credentials"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://evil.example.test/rest/api/1.0/bar",
        )


def test_same_host_redirect_handler_rejects_different_port() -> None:
    handler = SameHostRedirectHandler()
    request = urllib_request("https://bitbucket.example.test:8443/rest/api/1.0/foo")

    with pytest.raises(BitbucketError, match="refusing to forward credentials"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://bitbucket.example.test:9443/rest/api/1.0/bar",
        )


def test_same_host_redirect_handler_rejects_scheme_downgrade() -> None:
    handler = SameHostRedirectHandler()
    request = urllib_request("https://bitbucket.example.test/rest/api/1.0/foo")

    with pytest.raises(BitbucketError, match="refusing to forward credentials"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "http://bitbucket.example.test/rest/api/1.0/bar",
        )


def test_load_config_defaults_to_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BITBUCKET_KIND", raising=False)
    config = load_config()
    assert config.kind == "cloud"
    assert config.auth_scheme == "Basic"


def test_load_config_rejects_unknown_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BITBUCKET_KIND", "server")
    with pytest.raises(BitbucketError, match="BITBUCKET_KIND must be 'cloud' or 'datacenter'"):
        load_config()


def test_make_auth_header_basic(cloud_env: None) -> None:
    config = load_config()
    assert make_auth_header(config).startswith("Basic ")


def test_make_auth_header_rejects_unknown_scheme(cloud_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BITBUCKET_AUTH_SCHEME", "Digest")
    config = load_config()

    with pytest.raises(BitbucketError, match="BITBUCKET_AUTH_SCHEME must be 'Basic' or 'Bearer'"):
        make_auth_header(config)


def test_make_auth_header_bearer(datacenter_env: None) -> None:
    config = load_config()
    assert make_auth_header(config) == "Bearer token-123"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_get_json_with_header_returns_json_and_requested_header(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    body = {"values": [], "isLastPage": True}

    response = make_mock_response(
        body,
        headers={"X-AUSERNAME": "alice"},
    )
    context = MagicMock(
        __enter__=MagicMock(return_value=response),
        __exit__=MagicMock(return_value=None),
    )
    mock_build_opener.return_value.open.return_value = context

    parsed, username = get_json_with_header(
        "https://bitbucket.example.test/rest/api/1.0/users",
        load_config(),
        "X-AUSERNAME",
    )

    assert parsed == body
    assert username == "alice"

    request = mock_build_opener.return_value.open.call_args.args[0]
    assert request.full_url == "https://bitbucket.example.test/rest/api/1.0/users"
    assert request.get_method() == "GET"


@patch("urllib.request.build_opener")
def test_cloud_get_repository_url(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(mock_build_opener, {"name": "Magpie", "slug": "magpie"})
    result = cloud.get_repository(load_config())

    request = opener.open.call_args.args[0]
    assert request.full_url == "https://api.bitbucket.org/2.0/repositories/apache/magpie"
    assert opener.open.call_args.kwargs["timeout"] == 30
    assert result["name"] == "Magpie"


PIPELINE_UUID = "82f06422-bd5d-4cde-8ab3-a682e0c52350"


@patch("urllib.request.build_opener")
@pytest.mark.parametrize("uuid", [PIPELINE_UUID, f"{{{PIPELINE_UUID.upper()}}}"])
def test_cli_pipeline_get_cloud(
    mock_build_opener: MagicMock,
    uuid: str,
    cloud_env: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("BITBUCKET_WORKSPACE", "a/b")
    monkeypatch.setenv("BITBUCKET_REPO_SLUG", "repo #1")
    opener = mock_opener(
        mock_build_opener,
        {
            "uuid": f"{{{PIPELINE_UUID}}}",
            "build_number": 42,
            "target": {"commit": {"hash": "abc123def456"}},
            "state": {"name": "COMPLETED", "result": {"name": "FAILED"}},
            "links": {"self": {"href": "https://api.bitbucket.org/2.0/unused"}},
            "variables": [{"key": "INTERNAL", "value": "private"}],
        },
    )

    assert package_main(["pipeline", "get", uuid]) == 0
    opener.open.assert_called_once()
    request = opener.open.call_args.args[0]
    assert request.get_method() == "GET"
    assert request.full_url == (
        f"https://api.bitbucket.org/2.0/repositories/a%2Fb/repo%20%231/pipelines/%7B{PIPELINE_UUID}%7D"
    )
    assert json.loads(capsys.readouterr().out) == {
        "backend": "bitbucket-cloud",
        "coverage": "partial-read-only",
        "uuid": f"{{{PIPELINE_UUID}}}",
        "build_number": 42,
        "commit": "abc123def456",
        "state": "COMPLETED",
        "result": "FAILED",
        "status": "failure",
        "url": "https://bitbucket.org/a%2Fb/repo%20%231/pipelines/results/42",
    }


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"name": "PENDING"}, "pending"),
        ({"name": "IN_PROGRESS", "stage": {"name": "RUNNING"}}, "pending"),
        ({"name": "COMPLETED", "result": {"name": "SUCCESSFUL"}}, "success"),
        ({"name": "COMPLETED", "result": {"name": "ERROR"}}, "failure"),
        ({"name": "COMPLETED", "result": {"name": "STOPPED"}}, "cancelled"),
        ({"name": "COMPLETED", "result": {"name": "EXPIRED"}}, "cancelled"),
        ({"name": "COMPLETED", "result": None}, "unknown"),
        (None, "unknown"),
    ],
)
def test_pipeline_status(state, expected: str) -> None:
    url = "https://bitbucket.org/team/repo/pipelines/results/7"
    run = {"state": state, "target": None, "links": {"html": {"href": url}}}
    summary = pipeline({"pipeline": run})
    assert summary["status"] == expected
    assert summary["commit"] is None
    assert summary["url"] == url


@patch("urllib.request.build_opener")
@pytest.mark.parametrize("uuid", ["", "42", "../steps", PIPELINE_UUID + "?q=1", "{" + PIPELINE_UUID])
def test_pipeline_get_rejects_invalid_uuid(mock_build_opener: MagicMock, uuid: str, cloud_env: None) -> None:
    with pytest.raises(BitbucketError, match="pipeline UUID"):
        main(["pipeline", "get", uuid])
    mock_build_opener.assert_not_called()


@patch("urllib.request.build_opener")
def test_pipeline_get_rejects_datacenter(
    mock_build_opener: MagicMock, datacenter_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert package_main(["pipeline", "get", PIPELINE_UUID]) == 1
    assert "Data Center does not support pipeline get" in capsys.readouterr().err
    mock_build_opener.assert_not_called()


@patch("urllib.request.build_opener")
def test_cloud_list_open_pull_requests_follows_next(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 1, "title": "One"}],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests?page=2",
        },
        {"values": [{"id": 2, "title": "Two"}]},
    )
    result = cloud.list_open_pull_requests(load_config())

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests?state=OPEN"
    )
    assert (
        second_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests?page=2"
    )
    assert [item["id"] for item in result["values"]] == [1, 2]


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_url(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(mock_build_opener, {"id": 7, "title": "Fix docs"})
    result = cloud.get_pull_request(load_config(), "7")

    request = opener.open.call_args.args[0]
    assert request.full_url == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7"
    assert result["title"] == "Fix docs"


@patch("urllib.request.build_opener")
def test_datacenter_get_repository_url(mock_build_opener: MagicMock, datacenter_env: None) -> None:
    opener = mock_opener(mock_build_opener, {"name": "Magpie", "slug": "magpie"})
    result = datacenter.get_repository(load_config())

    request = opener.open.call_args.args[0]
    assert request.full_url == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie"
    assert result["slug"] == "magpie"


@patch("urllib.request.build_opener")
def test_datacenter_list_open_pull_requests_follows_next_page_start(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"values": [{"id": 1, "title": "One"}], "isLastPage": False, "nextPageStart": 25},
        {"values": [{"id": 2, "title": "Two"}], "isLastPage": True},
    )
    result = datacenter.list_open_pull_requests(load_config())

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests?state=OPEN&start=0"
    )
    assert (
        second_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests?state=OPEN&start=25"
    )
    assert [item["id"] for item in result["values"]] == [1, 2]


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_url(mock_build_opener: MagicMock, datacenter_env: None) -> None:
    opener = mock_opener(mock_build_opener, {"id": 9, "title": "Fix tests"})
    result = datacenter.get_pull_request(load_config(), "9")

    request = opener.open.call_args.args[0]
    assert (
        request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9"
    )
    assert result["title"] == "Fix tests"


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_status_follows_next(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 7, "state": "OPEN", "source": {"commit": {"hash": "abc123"}}},
        {
            "values": [{"key": "build", "state": "SUCCESSFUL"}],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/statuses?page=2",
        },
        {"values": [{"key": "lint", "state": "INPROGRESS"}]},
    )

    result = cloud.get_pull_request_status(load_config(), "7")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    third_request = opener.open.call_args_list[2].args[0]
    assert first_request.full_url == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7"
    assert (
        second_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/statuses"
    )
    assert (
        third_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/statuses?page=2"
    )
    assert result["pull_request_id"] == "7"
    assert [item["key"] for item in result["values"]] == ["build", "lint"]


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_status_uses_latest_commit_and_paginates(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 9, "fromRef": {"latestCommit": "def456"}},
        {"values": [{"key": "build", "state": "SUCCESSFUL"}], "isLastPage": False, "nextPageStart": 25},
        {"values": [{"key": "lint", "state": "FAILED"}], "isLastPage": True},
    )

    result = datacenter.get_pull_request_status(load_config(), "9")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    third_request = opener.open.call_args_list[2].args[0]
    assert (
        first_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9"
    )
    assert (
        second_request.full_url
        == "https://bitbucket.example.test/rest/build-status/1.0/commits/def456?start=0"
    )
    assert (
        third_request.full_url
        == "https://bitbucket.example.test/rest/build-status/1.0/commits/def456?start=25"
    )
    assert result["commit"] == "def456"
    assert [item["key"] for item in result["values"]] == ["build", "lint"]


def test_normalize_cloud_pull_request_status() -> None:
    raw = {
        "pull_request_id": "7",
        "commit": "abc123",
        "values": [
            {
                "key": "build",
                "name": "Build",
                "state": "SUCCESSFUL",
                "url": "https://ci.example.test/build/1",
                "description": "Build passed",
                "created_on": "2026-07-09T10:00:00+00:00",
                "updated_on": "2026-07-09T10:02:00+00:00",
            }
        ],
    }

    result = pull_request_status("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["coverage"] == "partial-read-only"
    assert result["pull_request_id"] == "7"
    assert result["commit"] == "abc123"
    assert result["state"] == "unknown"
    assert result["checks"] == "passing"
    assert result["mergeable"] == "unknown"
    assert result["check_details"][0]["key"] == "build"
    assert result["check_details"][0]["state"] == "success"
    assert result["check_details"][0]["url"] == "https://ci.example.test/build/1"


def test_normalize_datacenter_pull_request_status_failure() -> None:
    raw = {
        "pull_request_id": "9",
        "commit": "def456",
        "values": [
            {
                "key": "build",
                "name": "Build",
                "state": "FAILED",
                "url": "https://ci.example.test/build/2",
                "description": "Build failed",
                "dateAdded": 1783428000000,
                "dateUpdated": 1783428300000,
            }
        ],
    }

    result = pull_request_status("datacenter", raw)

    assert result["backend"] == "bitbucket-datacenter"
    assert result["pull_request_id"] == "9"
    assert result["commit"] == "def456"
    assert result["state"] == "unknown"
    assert result["checks"] == "failing"
    assert result["mergeable"] == "unknown"
    assert result["check_details"][0]["state"] == "failure"
    assert result["check_details"][0]["created"] == "2026-07-07T12:40:00Z"
    assert result["check_details"][0]["updated"] == "2026-07-07T12:45:00Z"


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_reviews_url(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 7, "reviewers": [{"display_name": "Reviewer One"}]},
        {
            "values": [
                {
                    "approval": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-01T00:00:00+00:00",
                    }
                }
            ]
        },
    )

    result = cloud.get_pull_request_reviews(load_config(), "7")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert first_request.full_url == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7"
    assert (
        second_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/activity"
    )
    assert result["pull_request"]["id"] == 7
    assert result["values"][0]["approval"]["user"]["display_name"] == "Reviewer One"


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_reviews_url(mock_build_opener: MagicMock, datacenter_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "id": 9,
            "reviewers": [
                {
                    "user": {"displayName": "Reviewer One"},
                    "approved": True,
                    "status": "APPROVED",
                }
            ],
        },
        {
            "values": [
                {
                    "action": "APPROVED",
                    "user": {"displayName": "Reviewer One"},
                    "createdDate": 1710000000000,
                }
            ],
            "isLastPage": True,
        },
    )

    result = datacenter.get_pull_request_reviews(load_config(), "9")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9"
    )
    assert (
        second_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/activities?start=0"
    )
    assert result["pull_request"]["reviewers"][0]["user"]["displayName"] == "Reviewer One"
    assert result["values"][0]["action"] == "APPROVED"


def test_normalize_pull_request_reviews_cloud() -> None:
    normalized = pull_request_reviews(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {"reviewers": [{"display_name": "Reviewer One"}]},
            "values": [
                {
                    "approval": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-01T00:00:00+00:00",
                    }
                },
                {
                    "changes_requested": {
                        "user": {"display_name": "Reviewer Two"},
                        "date": "2026-07-02T00:00:00+00:00",
                    }
                },
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["review_decision"] == "changes_requested"
    assert normalized["reviewers"][0]["user"] == "Reviewer One"
    assert normalized["approvals"][0]["author"] == "Reviewer One"
    assert normalized["changes_requested"][0]["author"] == "Reviewer Two"


def test_normalize_pull_request_reviews_datacenter() -> None:
    normalized = pull_request_reviews(
        "datacenter",
        {
            "pull_request_id": "9",
            "pull_request": {
                "reviewers": [
                    {
                        "user": {"displayName": "Reviewer One"},
                        "approved": True,
                        "status": "APPROVED",
                    }
                ]
            },
            "values": [
                {
                    "action": "APPROVED",
                    "user": {"displayName": "Reviewer One"},
                    "createdDate": 1710000000000,
                }
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-datacenter"
    assert normalized["review_decision"] == "approved"
    assert normalized["reviewers"][0]["user"] == "Reviewer One"
    assert normalized["approvals"][0]["author"] == "Reviewer One"


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_reviews_follows_next(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 7, "reviewers": [{"display_name": "Reviewer One"}]},
        {
            "values": [
                {"approval": {"user": {"display_name": "Reviewer One"}, "date": "2026-07-01T00:00:00+00:00"}}
            ],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/activity?page=2",
        },
        {
            "values": [
                {
                    "changes_requested": {
                        "user": {"display_name": "Reviewer Two"},
                        "date": "2026-07-02T00:00:00+00:00",
                    }
                }
            ]
        },
    )

    result = cloud.get_pull_request_reviews(load_config(), "7")

    third_request = opener.open.call_args_list[2].args[0]
    assert (
        third_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/activity?page=2"
    )
    assert len(result["values"]) == 2


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_reviews_paginates(
    mock_build_opener: MagicMock, datacenter_env: None
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 9, "reviewers": []},
        {
            "values": [
                {"action": "APPROVED", "user": {"displayName": "Reviewer One"}, "createdDate": 1710000000000}
            ],
            "isLastPage": False,
            "nextPageStart": 25,
        },
        {
            "values": [
                {
                    "action": "NEEDS_WORK",
                    "user": {"displayName": "Reviewer Two"},
                    "createdDate": 1710000100000,
                }
            ],
            "isLastPage": True,
        },
    )

    result = datacenter.get_pull_request_reviews(load_config(), "9")

    third_request = opener.open.call_args_list[2].args[0]
    assert (
        third_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/activities?start=25"
    )
    assert len(result["values"]) == 2


def test_normalize_pull_request_reviews_prefers_current_approval_over_old_changes_requested() -> None:
    normalized = pull_request_reviews(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {
                "reviewers": [
                    {
                        "display_name": "Reviewer One",
                        "approved": True,
                    }
                ]
            },
            "values": [
                {
                    "changes_requested": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-01T00:00:00+00:00",
                    }
                }
            ],
        },
    )

    assert normalized["review_decision"] == "approved"
    assert normalized["approvals"][0]["author"] == "Reviewer One"
    assert normalized["changes_requested"] == []


def test_normalize_pull_request_reviews_datacenter_needs_work_is_not_pending_request() -> None:
    normalized = pull_request_reviews(
        "datacenter",
        {
            "pull_request_id": "9",
            "pull_request": {
                "reviewers": [
                    {
                        "user": {"displayName": "Reviewer One"},
                        "status": "NEEDS_WORK",
                    }
                ]
            },
            "values": [],
        },
    )

    assert normalized["review_decision"] == "changes_requested"
    assert normalized["changes_requested"][0]["author"] == "Reviewer One"
    assert normalized["review_requests"] == []


def test_normalize_pull_request_reviews_cloud_pending_reviewer_survives_participant_merge() -> None:
    # A requested reviewer who has not acted appears in BOTH reviewers[] (pending)
    # and participants[] (approved:false, state:null → "unknown"). The participant
    # merge must not downgrade the pending request to "unknown", or the reviewer
    # drops out of review_requests and review_decision collapses to "unknown".
    normalized = pull_request_reviews(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {
                "reviewers": [{"display_name": "Reviewer One"}],
                "participants": [
                    {
                        "user": {"display_name": "Reviewer One"},
                        "role": "REVIEWER",
                        "approved": False,
                        "state": None,
                    }
                ],
            },
            "values": [],
        },
    )

    assert normalized["review_decision"] == "review_required"
    assert [r["user"] for r in normalized["review_requests"]] == ["Reviewer One"]
    assert [r["review_state"] for r in normalized["reviewers"]] == ["pending"]


def test_normalize_pull_request_reviews_cloud_participant_approval_refines_pending() -> None:
    # The complement of the case above: when the participant carries a definite
    # signal (approved), it SHOULD refine the pending request to approved.
    normalized = pull_request_reviews(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {
                "reviewers": [{"display_name": "Reviewer One"}],
                "participants": [
                    {"user": {"display_name": "Reviewer One"}, "role": "REVIEWER", "approved": True}
                ],
            },
            "values": [],
        },
    )

    assert normalized["review_decision"] == "approved"
    assert normalized["approvals"][0]["author"] == "Reviewer One"
    assert normalized["review_requests"] == []


def test_normalize_pull_request_reviews_latest_event_overrides_old_request_changes() -> None:
    normalized = pull_request_reviews(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {},
            "values": [
                {
                    "changes_requested": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-01T00:00:00+00:00",
                    }
                },
                {
                    "approval": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-02T00:00:00+00:00",
                    }
                },
            ],
        },
    )

    assert normalized["review_decision"] == "approved"
    assert normalized["approvals"][0]["author"] == "Reviewer One"
    assert normalized["changes_requested"] == []


def test_normalize_pull_request_reviews_approval_removed_clears_fallback_approval() -> None:
    normalized = pull_request_reviews(
        "datacenter",
        {
            "pull_request_id": "9",
            "pull_request": {},
            "values": [
                {
                    "action": "APPROVED",
                    "user": {"displayName": "Reviewer One"},
                    "createdDate": 1710000000000,
                },
                {
                    "action": "UNAPPROVED",
                    "user": {"displayName": "Reviewer One"},
                    "createdDate": 1710000100000,
                },
            ],
        },
    )

    assert normalized["review_decision"] == "review_required"
    assert normalized["approvals"] == []
    assert normalized["changes_requested"] == []


def test_cli_pr_reviews_cloud(cloud_env: None, capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "magpie_bitbucket.cloud.get_pull_request_reviews",
        return_value={
            "pull_request_id": "7",
            "pull_request": {"reviewers": [{"display_name": "Reviewer One"}]},
            "values": [
                {
                    "approval": {
                        "user": {"display_name": "Reviewer One"},
                        "date": "2026-07-01T00:00:00+00:00",
                    }
                }
            ],
        },
    ) as get_reviews:
        assert main(["pr", "reviews", "7"]) == 0

    get_reviews.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-cloud"
    assert output["review_decision"] == "approved"


def test_cli_pr_reviews_datacenter(datacenter_env: None, capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "magpie_bitbucket.datacenter.get_pull_request_reviews",
        return_value={
            "pull_request_id": "9",
            "pull_request": {
                "reviewers": [
                    {
                        "user": {"displayName": "Reviewer One"},
                        "approved": True,
                    }
                ]
            },
            "values": [
                {
                    "action": "APPROVED",
                    "user": {"displayName": "Reviewer One"},
                    "createdDate": 1710000000000,
                }
            ],
        },
    ) as get_reviews:
        assert main(["pr", "reviews", "9"]) == 0

    get_reviews.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["review_decision"] == "approved"


@patch("urllib.request.build_opener")
@pytest.mark.parametrize(
    ("cloud_state", "expected_state"),
    [("OPEN", "open"), ("MERGED", "merged"), ("DECLINED", "declined")],
)
def test_cli_pr_status_cloud(
    mock_build_opener: MagicMock,
    cloud_state: str,
    expected_state: str,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "type": "pullrequest",
            "id": 7,
            "title": "Fix docs",
            "state": cloud_state,
            "source": {"branch": {"name": "fix-docs"}, "commit": {"type": "commit", "hash": "abc123def456"}},
            "destination": {"branch": {"name": "main"}, "commit": {"type": "commit", "hash": "0f1e2d3c4b5a"}},
        },
        {
            "values": [
                {"type": "build", "key": "build", "name": "Build", "state": "SUCCESSFUL"},
                {"type": "build", "key": "lint", "name": "Lint", "state": "FAILED"},
            ],
        },
    )

    exit_code = main(["pr", "status", "7"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["pull_request_id"] == "7"
    assert output["state"] == expected_state
    assert output["commit"] == "abc123def456"
    assert output["checks"] == "failing"
    assert [check["key"] for check in output["check_details"]] == ["build", "lint"]


def test_normalize_pull_request_status_aggregate_values() -> None:
    assert pull_request_status("cloud", {"values": []})["checks"] == "none"
    assert pull_request_status("cloud", {"values": [{"state": "SUCCESSFUL"}]})["checks"] == "passing"
    assert pull_request_status("cloud", {"values": [{"state": "FAILED"}]})["checks"] == "failing"
    assert pull_request_status("cloud", {"values": [{"state": "INPROGRESS"}]})["checks"] == "pending"


@patch("magpie_bitbucket.datacenter.get_pull_request_status")
def test_cli_pr_status_datacenter(
    mock_get_pull_request_status: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_status.return_value = {
        "pull_request_id": "9",
        "commit": "def456",
        "values": [{"key": "build", "state": "SUCCESSFUL"}],
    }

    exit_code = main(["pr", "status", "9"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["backend"] == "bitbucket-datacenter"
    assert output["pull_request_id"] == "9"
    assert output["checks"] == "passing"
    assert output["check_details"][0]["key"] == "build"


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_status_requires_latest_commit(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    mock_opener(mock_build_opener, {"id": 9, "fromRef": {}})

    with pytest.raises(BitbucketError, match=r"fromRef\.latestCommit"):
        datacenter.get_pull_request_status(load_config(), "9")


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_commits_follows_next(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"hash": "abc123", "message": "First commit"}],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/commits?page=2",
        },
        {"values": [{"hash": "def456", "message": "Second commit"}]},
    )

    result = cloud.get_pull_request_commits(load_config(), "7")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/commits"
    )
    assert (
        second_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/commits?page=2"
    )
    assert result["pull_request_id"] == "7"
    assert [item["hash"] for item in result["values"]] == ["abc123", "def456"]


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_commits_rejects_repeated_next_url(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    repeated_url = "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/commits?page=2"
    mock_opener(
        mock_build_opener,
        {
            "values": [],
            "next": repeated_url,
        },
        {
            "values": [],
            "next": repeated_url,
        },
    )

    with pytest.raises(BitbucketError, match="pagination returned a repeated URL"):
        cloud.get_pull_request_commits(load_config(), "7")


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_commits_follows_next_page_start(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"values": [{"id": "abc123", "message": "First commit"}], "isLastPage": False, "nextPageStart": 25},
        {"values": [{"id": "def456", "message": "Second commit"}], "isLastPage": True},
    )

    result = datacenter.get_pull_request_commits(load_config(), "9")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/commits?start=0"
    )
    assert (
        second_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/commits?start=25"
    )
    assert result["pull_request_id"] == "9"
    assert [item["id"] for item in result["values"]] == ["abc123", "def456"]


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_commits_stops_on_non_advancing_next_page_start(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": "abc123", "message": "First commit"}],
            "isLastPage": False,
            "nextPageStart": 0,
        },
    )

    result = datacenter.get_pull_request_commits(load_config(), "9")

    assert len(opener.open.call_args_list) == 1
    assert result["pull_request_id"] == "9"
    assert [item["id"] for item in result["values"]] == ["abc123"]


_DATACENTER_PR_PAGE = {"id": 9, "fromRef": {"latestCommit": "def456"}}


@patch("urllib.request.build_opener")
@pytest.mark.parametrize(
    ("paginate", "leading_pages"),
    [
        pytest.param(
            datacenter.get_repository_restrictions,
            (),
            id="repository_restrictions",
        ),
        pytest.param(
            datacenter.list_open_pull_requests,
            (),
            id="open_pull_requests",
        ),
        pytest.param(
            lambda config: datacenter.get_pull_request_commits(config, "9"),
            (),
            id="pull_request_commits",
        ),
        pytest.param(
            lambda config: datacenter.get_pull_request_status(config, "9"),
            (_DATACENTER_PR_PAGE,),
            id="pull_request_status",
        ),
        pytest.param(
            lambda config: datacenter.get_pull_request_reviews(config, "9"),
            (_DATACENTER_PR_PAGE,),
            id="pull_request_reviews",
        ),
        pytest.param(
            lambda config: datacenter.get_pull_request_discussion(config, "9"),
            (),
            id="pull_request_discussion",
        ),
    ],
)
def test_datacenter_paginators_stop_on_non_advancing_next_page_start(
    mock_build_opener: MagicMock,
    paginate: Any,
    leading_pages: tuple[dict[str, Any], ...],
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        *leading_pages,
        {"values": [{"id": "abc123"}], "isLastPage": False, "nextPageStart": 0},
    )

    result = paginate(load_config())

    assert len(opener.open.call_args_list) == len(leading_pages) + 1
    assert [item["id"] for item in result["values"]] == ["abc123"]


@pytest.mark.parametrize(
    ("page", "start", "expected"),
    [
        pytest.param({"isLastPage": True, "nextPageStart": 25}, 0, None, id="last_page"),
        pytest.param({"isLastPage": False}, 0, None, id="missing_next_page_start"),
        pytest.param({"isLastPage": False, "nextPageStart": "25"}, 0, None, id="non_int_next_page_start"),
        pytest.param({"isLastPage": False, "nextPageStart": 0}, 0, None, id="repeated_next_page_start"),
        pytest.param({"isLastPage": False, "nextPageStart": 5}, 10, None, id="backwards_next_page_start"),
        pytest.param({"isLastPage": False, "nextPageStart": 25}, 0, 25, id="advancing_next_page_start"),
    ],
)
def test_datacenter_next_page_start(page: dict[str, Any], start: int, expected: int | None) -> None:
    assert datacenter._next_page_start(page, start) == expected


def test_normalize_cloud_pull_request_commits() -> None:
    raw = {
        "pull_request_id": "7",
        "values": [
            {
                "hash": "abc123",
                "message": "Fix docs",
                "author": {"raw": "Alice <alice@example.test>", "user": {"display_name": "Alice"}},
                "date": "2026-07-09T10:00:00+00:00",
                "links": {"html": {"href": "https://bitbucket.org/apache/magpie/commits/abc123"}},
            }
        ],
    }

    result = pull_request_commits("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["coverage"] == "partial-read-only"
    assert result["pull_request_id"] == "7"
    assert result["commits"][0]["hash"] == "abc123"
    assert result["commits"][0]["message"] == "Fix docs"
    assert result["commits"][0]["author"] == "Alice"
    assert result["commits"][0]["date"] == "2026-07-09T10:00:00+00:00"
    assert result["commits"][0]["links"]["html"] == "https://bitbucket.org/apache/magpie/commits/abc123"


def test_normalize_datacenter_pull_request_commits() -> None:
    raw = {
        "pull_request_id": "9",
        "values": [
            {
                "id": "def456789",
                "displayId": "def4567",
                "message": "Fix tests",
                "author": {"displayName": "Bob"},
                "authorTimestamp": 1783428000000,
                "links": {"self": [{"href": "https://bitbucket.example.test/commits/def456789"}]},
            }
        ],
    }

    result = pull_request_commits("datacenter", raw)

    assert result["backend"] == "bitbucket-datacenter"
    assert result["pull_request_id"] == "9"
    assert result["commits"][0]["hash"] == "def456789"
    assert result["commits"][0]["display_hash"] == "def4567"
    assert result["commits"][0]["message"] == "Fix tests"
    assert result["commits"][0]["author"] == "Bob"
    assert result["commits"][0]["date"] == "2026-07-07T12:40:00Z"
    assert result["commits"][0]["links"]["self"] == "https://bitbucket.example.test/commits/def456789"


@patch("magpie_bitbucket.cloud.get_pull_request_commits")
def test_cli_pr_commits_cloud(
    mock_get_pull_request_commits: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_commits.return_value = {
        "pull_request_id": "7",
        "values": [{"hash": "abc123", "message": "Fix docs"}],
    }

    exit_code = main(["pr", "commits", "7"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["backend"] == "bitbucket-cloud"
    assert output["pull_request_id"] == "7"
    assert output["commits"][0]["hash"] == "abc123"


@patch("magpie_bitbucket.datacenter.get_pull_request_commits")
def test_cli_pr_commits_datacenter(
    mock_get_pull_request_commits: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_commits.return_value = {
        "pull_request_id": "9",
        "values": [{"id": "def456789", "message": "Fix tests"}],
    }

    exit_code = main(["pr", "commits", "9"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["backend"] == "bitbucket-datacenter"
    assert output["pull_request_id"] == "9"
    assert output["commits"][0]["hash"] == "def456789"


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_diff_url(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    response = make_mock_text_response(
        "diff --git a/a.txt b/a.txt\n",
        url="https://api.bitbucket.org/2.0/repositories/apache/magpie/diff/source..dest",
    )
    opener = MagicMock()
    opener.open.return_value.__enter__.return_value = response
    mock_build_opener.return_value = opener

    result = cloud.get_pull_request_diff(load_config(), "7")

    request = opener.open.call_args.args[0]
    assert request.full_url == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/diff"
    assert request.headers["Accept"] == "text/x-diff"
    assert result["pull_request_id"] == "7"
    assert result["body"] == "diff --git a/a.txt b/a.txt\n"
    assert result["content_type"] == "text/x-diff"


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_diff_url(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    response = make_mock_text_response(
        "diff --git a/a.txt b/a.txt\n",
        url="https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/diff",
    )
    opener = MagicMock()
    opener.open.return_value.__enter__.return_value = response
    mock_build_opener.return_value = opener

    result = datacenter.get_pull_request_diff(load_config(), "9")

    request = opener.open.call_args.args[0]
    assert (
        request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/diff"
    )
    assert request.headers["Accept"] == "text/plain"
    assert result["pull_request_id"] == "9"
    assert result["body"] == "diff --git a/a.txt b/a.txt\n"
    assert result["content_type"] == "text/x-diff"


def test_normalize_pull_request_diff() -> None:
    raw = {
        "pull_request_id": "7",
        "body": "diff --git a/a.txt b/a.txt\n",
        "content_type": "text/x-diff",
        "url": "https://api.bitbucket.org/example",
    }

    result = pull_request_diff("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["coverage"] == "partial-read-only"
    assert result["pull_request_id"] == "7"
    assert result["diff"] == "diff --git a/a.txt b/a.txt\n"
    assert result["content_type"] == "text/x-diff"
    assert result["url"] == "https://api.bitbucket.org/example"


@patch("magpie_bitbucket.cloud.get_pull_request_diff")
def test_cli_pr_diff_cloud(
    mock_get_pull_request_diff: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_diff.return_value = {
        "pull_request_id": "7",
        "body": "diff --git a/a.txt b/a.txt\n",
        "content_type": "text/x-diff",
        "url": "https://api.bitbucket.org/example",
    }

    exit_code = main(["pr", "diff", "7"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["backend"] == "bitbucket-cloud"
    assert output["pull_request_id"] == "7"
    assert output["diff"] == "diff --git a/a.txt b/a.txt\n"


@patch("magpie_bitbucket.datacenter.get_pull_request_diff")
def test_cli_pr_diff_datacenter(
    mock_get_pull_request_diff: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_diff.return_value = {
        "pull_request_id": "9",
        "body": "diff --git a/a.txt b/a.txt\n",
        "content_type": "text/x-diff",
        "url": "https://bitbucket.example.test/example",
    }

    exit_code = main(["pr", "diff", "9"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["backend"] == "bitbucket-datacenter"
    assert output["pull_request_id"] == "9"
    assert output["diff"] == "diff --git a/a.txt b/a.txt\n"


def test_normalize_cloud_repository() -> None:
    raw = {
        "uuid": "{abc}",
        "name": "Magpie",
        "slug": "magpie",
        "description": "Agent-assisted maintainership",
        "is_private": False,
        "mainbranch": {"name": "main"},
        "links": {"html": {"href": "https://bitbucket.org/apache/magpie"}},
    }

    result = repository("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["id"] == "{abc}"
    assert result["main_branch"] == "main"
    assert result["links"]["html"] == "https://bitbucket.org/apache/magpie"
    assert result["capabilities"]["issues"] == "not_implemented"


def test_normalize_datacenter_repository_accepts_string_default_branch() -> None:
    raw = {
        "id": 101,
        "name": "Magpie",
        "slug": "magpie",
        "public": False,
        "defaultBranch": "refs/heads/main",
        "links": {"self": [{"href": "https://bitbucket.example.test/projects/MAGPIE/repos/magpie"}]},
    }

    result = repository("datacenter", raw)

    assert result["backend"] == "bitbucket-datacenter"
    assert result["id"] == "101"
    assert result["is_private"] is True
    assert result["main_branch"] == "refs/heads/main"


def test_normalize_cloud_pull_request() -> None:
    raw = {
        "id": 12,
        "title": "Fix docs",
        "state": "OPEN",
        "created_on": "2026-07-01T00:00:00Z",
        "updated_on": "2026-07-02T00:00:00Z",
        "author": {"display_name": "Alice"},
        "source": {"branch": {"name": "fix-docs"}},
        "destination": {"branch": {"name": "main"}},
        "links": {"html": {"href": "https://bitbucket.org/apache/magpie/pull-requests/12"}},
        "description": "Updates docs.",
    }

    result = pull_request("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["id"] == "12"
    assert result["state"] == "open"
    assert result["author"] == "Alice"
    assert result["source"] == "fix-docs"
    assert result["target"] == "main"
    assert result["mergeable"] == "unknown"
    assert result["checks"] is None
    assert result["diff"] is None
    assert result["commits"] is None
    assert result["labels"] == ["bitbucket", "read-only", "partial-change-request"]


def test_normalize_datacenter_pull_request_timestamp() -> None:
    raw = {
        "id": 13,
        "title": "Fix tests",
        "state": "OPEN",
        "createdDate": 1780000000000,
        "updatedDate": 1780000001000,
        "author": {"user": {"displayName": "Bob"}},
        "fromRef": {"displayId": "fix-tests"},
        "toRef": {"displayId": "main"},
        "links": {
            "self": [{"href": "https://bitbucket.example.test/projects/MAGPIE/repos/magpie/pull-requests/13"}]
        },
        "description": "Updates tests.",
    }

    result = pull_request("datacenter", raw)

    assert result["backend"] == "bitbucket-datacenter"
    assert result["id"] == "13"
    assert result["state"] == "open"
    assert result["author"] == "Bob"
    assert result["source"] == "fix-tests"
    assert result["target"] == "main"
    assert result["created"] == "2026-05-28T20:26:40Z"
    assert result["updated"] == "2026-05-28T20:26:41Z"


def test_normalize_pull_request_list() -> None:
    raw = {
        "values": [
            {"id": 1, "title": "One", "state": "OPEN"},
            {"id": 2, "title": "Two", "state": "MERGED"},
        ]
    }

    result = pull_request_list("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["coverage"] == "read-only-partial-change-request"
    assert [item["id"] for item in result["pull_requests"]] == ["1", "2"]
    assert [item["state"] for item in result["pull_requests"]] == ["open", "merged"]


@patch("magpie_bitbucket.cloud.get_repository")
def test_cli_auth_check_cloud(
    mock_get_repository: MagicMock, cloud_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_get_repository.return_value = {
        "uuid": "{abc}",
        "name": "Magpie",
        "slug": "magpie",
    }

    exit_code = main(["auth-check"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["ok"] is True
    assert output["backend"] == "bitbucket-cloud"
    assert output["repository"]["name"] == "Magpie"


@patch("magpie_bitbucket.cloud.list_open_pull_requests")
def test_cli_pr_list_open_cloud(
    mock_list_open_pull_requests: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_list_open_pull_requests.return_value = {"values": [{"id": 1, "title": "One", "state": "OPEN"}]}

    exit_code = main(["pr", "list-open"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["pull_requests"][0]["id"] == "1"
    assert output["pull_requests"][0]["state"] == "open"


@patch("urllib.request.build_opener")
def test_cli_pr_list_open_cloud_filters_across_pages(
    mock_build_opener: MagicMock, cloud_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    pr = {
        "author": {"nickname": "alice", "display_name": "Alice Smith"},
        "created_on": "2026-07-08T12:00:00Z",
        "updated_on": "2026-07-15T12:00:00Z",
    }
    first = {
        "values": [
            {**pr, "id": 1, "updated_on": "2026-07-15T13:00:00+02:00"},
            {**pr, "id": 2, "author": {"nickname": "bob", "display_name": "alice"}},
            {**pr, "id": 3, "created_on": "2026-07-08T12:00:00.001Z"},
        ],
        "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests?page=2",
    }
    second = {"values": [{**pr, "id": 4}, {**pr, "id": 5, "updated_on": "2026-07-15T12:00:00.001Z"}]}
    mock_opener(mock_build_opener, first, second)

    with patch("magpie_bitbucket.normalize.datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2026, 7, 22, 12, tzinfo=UTC)
        assert main(["pr", "list-open", "--author", "Alice", "--age-days", "14", "--stale-days", "7"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert [item["id"] for item in output["pull_requests"]] == ["4", "1"]
    assert output["pull_requests"][0]["author"] == "Alice Smith"
    assert output["raw"] == {
        "paginated": True,
        "pages": [first, second],
        "values": first["values"] + second["values"],
    }


@patch("urllib.request.build_opener")
def test_cli_pr_list_open_datacenter_filters_across_pages(
    mock_build_opener: MagicMock, datacenter_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    now_ms = 1_780_172_800_000
    day_ms = 86_400_000
    created = now_ms - 2 * day_ms
    updated = now_ms - day_ms
    pr = {
        "author": {"user": {"name": "alice", "displayName": "Alice Smith"}},
        "createdDate": created,
        "updatedDate": updated,
    }
    first = {
        "values": [{**pr, "id": 1, "updatedDate": updated - 1}, {**pr, "id": 2, "author": None}],
        "isLastPage": False,
        "nextPageStart": 25,
    }
    second = {
        "values": [
            {**pr, "id": 3},
            {**pr, "id": 4, "createdDate": created + 1},
            {**pr, "id": 5, "updatedDate": updated + 1},
        ],
        "isLastPage": True,
    }
    mock_opener(mock_build_opener, first, second)

    with patch("magpie_bitbucket.normalize.datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime.fromtimestamp(now_ms / 1000, UTC)
        assert main(["pr", "list-open", "--author", "alice", "--age-days", "2", "--stale-days", "1"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert [item["id"] for item in output["pull_requests"]] == ["3", "1"]
    assert output["pull_requests"][0]["author"] == "Alice Smith"
    assert output["raw"]["pages"] == [first, second]
    assert output["raw"]["values"] == first["values"] + second["values"]


@pytest.mark.parametrize(
    ("kind", "account", "login"),
    [
        ("cloud", {"username": "alice"}, "ALICE"),
        ("cloud", {"uuid": "{abc}"}, "{abc}"),
        ("cloud", {"account_id": "123:abc"}, "123:abc"),
        ("datacenter", {"slug": "alice"}, "alice"),
        ("datacenter", {"user": {"name": "42"}}, "42"),
    ],
)
def test_pr_list_matches_account_identity(kind: str, account: dict[str, Any], login: str) -> None:
    other = {"user": {"name": "bob", "id": 42}}
    raw = {"values": [{"id": 1, "author": account}, {"id": 2, "author": other}]}
    assert [pr["id"] for pr in pull_request_list(kind, raw, author=login)["pull_requests"]] == ["1"]


def test_pr_list_orders_ties_and_unknown_times_stably() -> None:
    raw = {
        "values": [
            {"id": 1, "updated_on": "unknown"},
            {"id": 2, "updated_on": "2026-01-01T00:00:00Z"},
            {"id": 3, "created_on": "2026-01-01T00:00:00Z"},
            {"id": 4, "updated_on": "2026-01-01T01:00:00+01:00"},
            {"id": 5, "updated_on": "2026-01-02T00:00:00Z"},
        ]
    }
    with patch("magpie_bitbucket.normalize.datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2026, 1, 2, tzinfo=UTC)
        result = pull_request_list("cloud", raw)
        by_age = pull_request_list("cloud", raw, age_days=0)
        by_idle = pull_request_list("cloud", raw, stale_days=0)
    assert [pr["id"] for pr in result["pull_requests"]] == ["5", "2", "4", "1", "3"]
    assert [pr["id"] for pr in by_age["pull_requests"]] == ["3"]
    assert [pr["id"] for pr in by_idle["pull_requests"]] == ["5", "2", "4"]


def test_pr_list_datacenter_skips_invalid_times_only_when_filtered() -> None:
    raw = {"values": [{"id": 1, "createdDate": False, "updatedDate": 10**20}]}
    assert len(pull_request_list("datacenter", raw)["pull_requests"]) == 1
    assert pull_request_list("datacenter", raw, age_days=1)["pull_requests"] == []
    assert pull_request_list("datacenter", raw, stale_days=1)["pull_requests"] == []


@pytest.mark.parametrize(
    ("flag", "value"), [("--author", " "), ("--age-days", "-1"), ("--stale-days", "1.5")]
)
@patch("urllib.request.build_opener")
def test_cli_pr_list_open_rejects_invalid_filters_before_request(
    mock_build_opener: MagicMock, cloud_env: None, flag: str, value: str
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["pr", "list-open", flag, value])
    assert exc.value.code == 2
    mock_build_opener.assert_not_called()


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_discussion_follows_next(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 101, "content": {"raw": "First comment"}}],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/comments?page=2",
        },
        {"values": [{"id": 102, "content": {"raw": "Second comment"}}]},
    )

    result = cloud.get_pull_request_discussion(load_config(), "7")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/comments"
    )
    assert (
        second_request.full_url
        == "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/comments?page=2"
    )
    assert result["pull_request_id"] == "7"
    assert [item["id"] for item in result["values"]] == [101, 102]


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_discussion_follows_next_page_start(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"values": [{"id": 201, "comment": {"text": "First"}}], "isLastPage": False, "nextPageStart": 25},
        {"values": [{"id": 202, "comment": {"text": "Second"}}], "isLastPage": True},
    )

    result = datacenter.get_pull_request_discussion(load_config(), "9")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert (
        first_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/activities?start=0"
    )
    assert (
        second_request.full_url
        == "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/activities?start=25"
    )
    assert result["pull_request_id"] == "9"
    assert [item["id"] for item in result["values"]] == [201, 202]


def test_normalize_cloud_pull_request_discussion() -> None:
    raw = {
        "pull_request_id": "7",
        "values": [
            {
                "id": 101,
                "content": {"raw": "Looks good."},
                "user": {"display_name": "Alice"},
                "created_on": "2026-07-01T00:00:00Z",
                "updated_on": "2026-07-01T01:00:00Z",
                "state": "active",
                "deleted": False,
                "inline": {"path": "README.md", "to": 10},
            }
        ],
    }

    result = pull_request_discussion("cloud", raw)

    assert result["backend"] == "bitbucket-cloud"
    assert result["coverage"] == "partial-read-only"
    assert result["pull_request_id"] == "7"
    assert result["comments"][0]["id"] == "101"
    assert result["comments"][0]["author"] == "Alice"
    assert result["comments"][0]["body"] == "Looks good."
    assert result["comments"][0]["date"] == "2026-07-01T00:00:00Z"
    assert result["comments"][0]["kind"] == "comment"
    assert result["comments"][0]["deleted"] is False
    assert result["comments"][0]["inline"] == {"path": "README.md", "to_line": 10}
    assert result["participants"] == ["Alice"]
    assert result["unresolved_count"] == 1


def test_normalize_datacenter_pull_request_discussion() -> None:
    raw = {
        "pull_request_id": "9",
        "values": [
            {
                "id": 201,
                "action": "COMMENTED",
                "createdDate": 1780000000000,
                "user": {"displayName": "Bob"},
                "comment": {
                    "id": 301,
                    "text": "Please update tests.",
                    "author": {"displayName": "Bob"},
                    "createdDate": 1780000000000,
                    "updatedDate": 1780000001000,
                    "anchor": {"path": "tests/test_bitbucket.py", "line": 42},
                    "deleted": False,
                },
            }
        ],
    }

    result = pull_request_discussion("datacenter", raw)

    assert result["backend"] == "bitbucket-datacenter"
    assert result["coverage"] == "partial-read-only"
    assert result["pull_request_id"] == "9"
    assert result["comments"][0]["id"] == "301"
    assert result["comments"][0]["author"] == "Bob"
    assert result["comments"][0]["body"] == "Please update tests."
    assert result["comments"][0]["created"] == "2026-05-28T20:26:40Z"
    assert result["comments"][0]["updated"] == "2026-05-28T20:26:41Z"
    assert result["comments"][0]["date"] == "2026-05-28T20:26:40Z"
    assert result["comments"][0]["kind"] == "comment"
    assert result["comments"][0]["deleted"] is False
    assert result["comments"][0]["inline"] == {"path": "tests/test_bitbucket.py", "to_line": 42}
    assert result["participants"] == ["Bob"]
    assert result["unresolved_count"] is None


def _cloud_thread(comment_id: int, **extra: Any) -> dict[str, Any]:
    return {"id": comment_id, "content": {"raw": "x"}, "inline": {"path": "a.py", "to": 1}, **extra}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], 0),
        ([_cloud_thread(1)], 1),
        ([_cloud_thread(1, resolution={"type": "comment_resolution"})], 0),
        ([_cloud_thread(1), _cloud_thread(2, parent={"id": 1}), _cloud_thread(3, parent={"id": 2})], 1),
        ([_cloud_thread(1, resolution={}), _cloud_thread(2, parent={"id": 1})], 0),
        ([{"id": 1, "content": {"raw": "LGTM"}}], 0),
        ([_cloud_thread(1, deleted=True)], 0),
        ([_cloud_thread(1, deleted=True), _cloud_thread(2, parent={"id": 1})], 1),
        ([_cloud_thread(1, pending=True)], 0),
        ([_cloud_thread(1, parent={"id": 2}), _cloud_thread(2, parent={"id": 1})], 2),
    ],
)
def test_cloud_unresolved_count(values: list[dict[str, Any]], expected: int) -> None:
    result = pull_request_discussion("cloud", {"pull_request_id": "7", "values": values})

    assert result["unresolved_count"] == expected


def _datacenter_thread(comment_id: int, **extra: Any) -> dict[str, Any]:
    return {
        "action": "COMMENTED",
        "comment": {"id": comment_id, "text": "x", **extra},
        "commentAnchor": {"path": "a.py", "line": 1},
    }


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], 0),
        ([_datacenter_thread(1, threadResolved=False)], 1),
        ([_datacenter_thread(1, threadResolved=True)], 0),
        ([_datacenter_thread(1, threadResolved=False, state="PENDING")], 0),
        ([_datacenter_thread(1, threadResolved=False, comments=[{"id": 2, "text": "reply"}])], 1),
        ([_datacenter_thread(1, threadResolved=False), _datacenter_thread(1, threadResolved=False)], 1),
        ([{"action": "COMMENTED", "comment": {"id": 1, "text": "LGTM", "threadResolved": False}}], 0),
        # A server that does not report thread state must not read as "0 unresolved".
        ([_datacenter_thread(1)], None),
    ],
)
def test_datacenter_unresolved_count(values: list[dict[str, Any]], expected: int | None) -> None:
    result = pull_request_discussion("datacenter", {"pull_request_id": "9", "values": values})

    assert result["unresolved_count"] == expected


def test_datacenter_comment_uses_the_activity_anchor() -> None:
    result = pull_request_discussion(
        "datacenter", {"values": [_datacenter_thread(1, comments=[{"id": 2, "text": "reply"}])]}
    )

    assert result["comments"][0]["inline"] == {"path": "a.py", "to_line": 1}
    assert result["comments"][1]["inline"] is None


@pytest.mark.parametrize(
    ("merge", "expected"),
    [
        ({"canMerge": True, "conflicted": False}, "clean"),
        ({"canMerge": False, "conflicted": True}, "conflicting"),
        ({"canMerge": False, "conflicted": False}, "unknown"),
    ],
)
@patch("urllib.request.build_opener")
def test_datacenter_status_reports_mergeable_for_an_open_pull_request(
    mock_build_opener: MagicMock,
    merge: dict[str, Any],
    expected: str,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 9, "state": "OPEN", "fromRef": {"latestCommit": "def456"}},
        {"values": [], "isLastPage": True},
        merge,
    )

    result = pull_request_status("datacenter", datacenter.get_pull_request_status(load_config(), "9"))

    assert opener.open.call_args.args[0].full_url.endswith("/pull-requests/9/merge")
    assert result["mergeable"] == expected


def test_datacenter_status_keeps_checks_when_the_merge_test_fails(datacenter_env: None) -> None:
    pages = [
        {"id": 9, "state": "OPEN", "fromRef": {"latestCommit": "def456"}},
        {"values": [{"key": "build", "state": "SUCCESSFUL"}], "isLastPage": True},
    ]
    with (
        patch("magpie_bitbucket.datacenter.get_json", side_effect=pages),
        patch(
            "magpie_bitbucket.datacenter.get_pull_request_merge_status",
            side_effect=BitbucketError("HTTP 409"),
        ),
    ):
        result = pull_request_status("datacenter", datacenter.get_pull_request_status(load_config(), "9"))

    assert result["checks"] == "passing"
    assert result["mergeable"] == "unknown"
    assert result["raw"]["merge_error"] == "HTTP 409"


def test_datacenter_merge_checks_reuse_the_merge_test_from_status(datacenter_env: None) -> None:
    merge = {"canMerge": True, "conflicted": False}
    with (
        patch("magpie_bitbucket.datacenter.get_pull_request_merge_status") as get_merge,
        patch(
            "magpie_bitbucket.datacenter.get_pull_request_status",
            return_value={"pull_request": {"id": 9}, "values": [], "merge": merge},
        ),
        patch("magpie_bitbucket.datacenter.get_pull_request_reviews", return_value={"values": []}),
    ):
        result = datacenter.get_pull_request_merge_checks(load_config(), "9")

    get_merge.assert_not_called()
    assert result["merge"] == merge


@patch("magpie_bitbucket.cloud.get_pull_request_discussion")
def test_cli_pr_discussion_cloud(
    mock_get_pull_request_discussion: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_discussion.return_value = {
        "pull_request_id": "7",
        "values": [{"id": 101, "content": {"raw": "Looks good."}}],
    }

    exit_code = main(["pr", "discussion", "7"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert exit_code == 0
    assert output["pull_request_id"] == "7"
    assert output["comments"][0]["id"] == "101"
    assert output["comments"][0]["body"] == "Looks good."


@patch("magpie_bitbucket.cli.load_config")
def test_cli_pr_discussion_datacenter(
    mock_load_config: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = load_config()
    mock_load_config.return_value = config

    with patch.object(datacenter, "get_pull_request_discussion") as mock_discussion:
        mock_discussion.return_value = {
            "pull_request_id": "9",
            "values": [
                {
                    "action": "COMMENTED",
                    "comment": {
                        "id": 1,
                        "text": "Looks good",
                        "author": {"displayName": "Asha"},
                    },
                }
            ],
        }

        exit_code = main(["pr", "discussion", "9"])

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    mock_discussion.assert_called_once_with(config, "9")
    assert exit_code == 0
    assert output["backend"] == "bitbucket-datacenter"
    assert output["comments"][0]["body"] == "Looks good"


def test_normalize_datacenter_discussion_includes_threaded_replies() -> None:
    raw = {
        "pull_request_id": "9",
        "values": [
            {
                "action": "COMMENTED",
                "comment": {
                    "id": 1,
                    "text": "Parent comment",
                    "author": {"displayName": "Asha"},
                    "createdDate": 1783428000000,
                    "comments": [
                        {
                            "id": 2,
                            "text": "Reply comment",
                            "author": {"displayName": "Ravi"},
                            "createdDate": 1783428300000,
                        }
                    ],
                },
            }
        ],
    }

    result = pull_request_discussion("datacenter", raw)

    assert [comment["body"] for comment in result["comments"]] == [
        "Parent comment",
        "Reply comment",
    ]
    assert result["comments"][1]["parent_id"] == "1"
    assert result["participants"] == ["Asha", "Ravi"]


def test_normalize_datacenter_discussion_allows_null_threaded_replies() -> None:
    raw = {
        "pull_request_id": "9",
        "values": [
            {
                "action": "COMMENTED",
                "comment": {
                    "id": 1,
                    "text": "Parent comment",
                    "author": {"displayName": "Asha"},
                    "createdDate": 1783428000000,
                    "comments": None,
                },
            }
        ],
    }

    result = pull_request_discussion("datacenter", raw)

    assert len(result["comments"]) == 1
    assert result["comments"][0]["body"] == "Parent comment"
    assert result["comments"][0]["parent_id"] is None
    assert result["participants"] == ["Asha"]


def test_normalize_datacenter_discussion_filters_non_comment_activities() -> None:
    raw = {
        "pull_request_id": "9",
        "values": [
            {"id": 1, "action": "APPROVED", "user": {"displayName": "Reviewer"}},
            {
                "id": 2,
                "action": "COMMENTED",
                "comment": {
                    "id": 302,
                    "text": "Real comment.",
                    "author": {"displayName": "Alice"},
                    "createdDate": 1780000000000,
                },
            },
        ],
    }

    result = pull_request_discussion("datacenter", raw)

    assert len(result["comments"]) == 1
    assert result["comments"][0]["id"] == "302"
    assert result["comments"][0]["body"] == "Real comment."
    assert result["participants"] == ["Alice"]


def test_normalize_cloud_discussion_preserves_empty_raw_body() -> None:
    raw = {
        "pull_request_id": "7",
        "values": [
            {
                "id": 101,
                "content": {"raw": "", "markup": "markdown fallback", "html": "<p>fallback</p>"},
                "user": {"display_name": "Alice"},
            }
        ],
    }

    result = pull_request_discussion("cloud", raw)

    assert result["comments"][0]["body"] == ""


@patch("urllib.request.build_opener")
def test_cloud_discussion_rejects_next_url_host_change(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "values": [],
            "next": "https://evil.example.test/steal-token",
        },
    )

    with pytest.raises(BitbucketError, match="pagination URL changed scheme or host"):
        cloud.get_pull_request_discussion(load_config(), "7")


@patch("urllib.request.build_opener")
def test_cloud_discussion_rejects_repeated_next_url(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    repeated_url = "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/comments?page=2"
    mock_opener(
        mock_build_opener,
        {
            "values": [],
            "next": repeated_url,
        },
        {
            "values": [],
            "next": repeated_url,
        },
    )

    with pytest.raises(BitbucketError, match="pagination returned a repeated URL"):
        cloud.get_pull_request_discussion(load_config(), "7")


@patch("urllib.request.build_opener")
def test_datacenter_discussion_stops_on_non_advancing_next_page_start(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 201, "comment": {"text": "First"}}],
            "isLastPage": False,
            "nextPageStart": 0,
        },
    )

    result = datacenter.get_pull_request_discussion(load_config(), "9")

    assert opener.open.call_count == 1
    assert result["values"][0]["id"] == 201


def test_cloud_get_pull_request_merge_checks_composes_status_and_reviews(cloud_env: None) -> None:
    with (
        patch("magpie_bitbucket.cloud.get_pull_request_status") as get_status,
        patch("magpie_bitbucket.cloud.get_pull_request_reviews") as get_reviews,
    ):
        get_status.return_value = {
            "pull_request_id": "7",
            "pull_request": {"id": 7, "state": "OPEN"},
            "values": [],
        }
        get_reviews.return_value = {
            "pull_request_id": "7",
            "pull_request": {"id": 7, "state": "OPEN"},
            "values": [],
        }

        result = cloud.get_pull_request_merge_checks(load_config(), "7")

    get_status.assert_called_once()
    get_reviews.assert_called_once()
    assert result["pull_request_id"] == "7"
    assert result["pull_request"]["id"] == 7


def test_datacenter_get_pull_request_merge_checks_composes_status_and_reviews(
    datacenter_env: None,
) -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_pull_request_merge_status") as get_merge,
        patch("magpie_bitbucket.datacenter.get_pull_request_status") as get_status,
        patch("magpie_bitbucket.datacenter.get_pull_request_reviews") as get_reviews,
    ):
        get_merge.return_value = {"canMerge": True, "conflicted": False, "vetoes": []}
        get_status.return_value = {
            "pull_request_id": "9",
            "pull_request": {"id": 9, "state": "OPEN"},
            "values": [],
        }
        get_reviews.return_value = {
            "pull_request_id": "9",
            "pull_request": {"id": 9, "state": "OPEN"},
            "values": [],
        }

        result = datacenter.get_pull_request_merge_checks(load_config(), "9")

    get_merge.assert_called_once()
    get_status.assert_called_once()
    get_reviews.assert_called_once()
    assert result["pull_request_id"] == "9"
    assert result["pull_request"]["id"] == 9
    assert result["merge"]["canMerge"] is True


def test_normalize_pull_request_merge_checks_blocks_on_known_signals() -> None:
    normalized = pull_request_merge_checks(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {
                "state": "OPEN",
                "mergeable": False,
                "conflicted": True,
            },
            "status": {
                "pull_request_id": "7",
                "pull_request": {"state": "OPEN"},
                "values": [{"state": "FAILED"}],
            },
            "reviews": {
                "pull_request_id": "7",
                "pull_request": {},
                "values": [
                    {
                        "changes_requested": {
                            "user": {"display_name": "Reviewer One"},
                            "date": "2026-07-01T00:00:00+00:00",
                        }
                    }
                ],
            },
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["merge_check_state"] == "blocked"
    assert normalized["has_known_blockers"] is True
    assert normalized["mergeable"] == "conflicting"
    assert normalized["can_merge"] is False
    assert normalized["conflicted"] is True
    assert normalized["checks"] == "failing"
    assert normalized["review_decision"] == "changes_requested"
    assert {blocker["kind"] for blocker in normalized["blockers"]} == {
        "mergeability",
        "merge_conflict",
        "status_checks",
        "reviews",
    }


def test_normalize_pull_request_merge_checks_unknown_without_backend_signal() -> None:
    normalized = pull_request_merge_checks(
        "datacenter",
        {
            "pull_request_id": "9",
            "pull_request": {"state": "OPEN"},
            "status": {"pull_request_id": "9", "values": []},
            "reviews": {"pull_request_id": "9", "pull_request": {}, "values": []},
        },
    )

    assert normalized["backend"] == "bitbucket-datacenter"
    assert normalized["merge_check_state"] == "unknown"
    assert normalized["has_known_blockers"] is False
    assert normalized["mergeable"] == "unknown"
    assert normalized["can_merge"] is None
    assert normalized["conflicted"] is None
    assert normalized["blockers"] == []


def test_cli_pr_merge_checks_cloud(cloud_env: None, capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "magpie_bitbucket.cloud.get_pull_request_merge_checks",
        return_value={
            "pull_request_id": "7",
            "pull_request": {"state": "OPEN", "mergeable": False},
            "status": {"pull_request_id": "7", "values": [{"state": "FAILED"}]},
            "reviews": {"pull_request_id": "7", "pull_request": {}, "values": []},
        },
    ) as get_merge_checks:
        assert main(["pr", "merge-checks", "7"]) == 0

    get_merge_checks.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-cloud"
    assert output["merge_check_state"] == "blocked"
    assert output["has_known_blockers"] is True


@patch("urllib.request.build_opener")
def test_datacenter_get_pull_request_merge_status_url(
    mock_build_opener: MagicMock, datacenter_env: None
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"canMerge": False, "conflicted": True, "vetoes": []},
    )

    result = datacenter.get_pull_request_merge_status(load_config(), "9")

    request = opener.open.call_args.args[0]
    assert request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/merge"
    )
    assert request.get_method() == "GET"
    assert result["canMerge"] is False


def test_datacenter_get_pull_request_merge_checks_includes_merge_status(
    datacenter_env: None,
) -> None:
    with (
        patch("magpie_bitbucket.datacenter.get_pull_request_merge_status") as get_merge,
        patch("magpie_bitbucket.datacenter.get_pull_request_status") as get_status,
        patch("magpie_bitbucket.datacenter.get_pull_request_reviews") as get_reviews,
    ):
        get_merge.return_value = {
            "canMerge": False,
            "conflicted": True,
            "vetoes": [{"summaryMessage": "Needs one more approval"}],
        }
        get_status.return_value = {
            "pull_request_id": "9",
            "pull_request": {"id": 9, "state": "OPEN"},
            "values": [],
        }
        get_reviews.return_value = {
            "pull_request_id": "9",
            "pull_request": {"id": 9, "state": "OPEN"},
            "values": [],
        }

        result = datacenter.get_pull_request_merge_checks(load_config(), "9")

    get_merge.assert_called_once()
    get_status.assert_called_once()
    get_reviews.assert_called_once()
    assert result["merge"]["canMerge"] is False
    assert result["merge"]["conflicted"] is True


def test_normalize_pull_request_merge_checks_datacenter_vetoes() -> None:
    normalized = pull_request_merge_checks(
        "datacenter",
        {
            "pull_request_id": "9",
            "pull_request": {"state": "OPEN"},
            "merge": {
                "canMerge": False,
                "conflicted": False,
                "outcome": "VETOED",
                "vetoes": [
                    {
                        "summaryMessage": "Needs one more approval",
                        "detailedMessage": "Project policy requires another reviewer.",
                    }
                ],
            },
            "status": {"pull_request_id": "9", "values": []},
            "reviews": {"pull_request_id": "9", "pull_request": {}, "values": []},
        },
    )

    assert normalized["merge_check_state"] == "blocked"
    assert normalized["has_known_blockers"] is True
    assert normalized["mergeable"] == "unknown"
    assert normalized["can_merge"] is False
    assert normalized["conflicted"] is False
    assert any(blocker["kind"] == "merge_veto" for blocker in normalized["blockers"])


def test_cli_pr_merge_checks_datacenter(datacenter_env: None, capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "magpie_bitbucket.datacenter.get_pull_request_merge_checks",
        return_value={
            "pull_request_id": "9",
            "pull_request": {"state": "OPEN"},
            "merge": {"canMerge": True, "conflicted": False, "vetoes": []},
            "status": {"pull_request_id": "9", "values": []},
            "reviews": {"pull_request_id": "9", "pull_request": {}, "values": []},
        },
    ) as get_merge_checks:
        assert main(["pr", "merge-checks", "9"]) == 0

    get_merge_checks.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["merge_check_state"] == "passing"
    assert output["mergeable"] == "clean"


@patch("urllib.request.build_opener")
def test_cloud_get_repository_restrictions_follows_next(
    mock_build_opener: MagicMock, cloud_env: None
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 1, "kind": "push", "pattern": "main"}],
            "next": "https://api.bitbucket.org/2.0/repositories/apache/magpie/branch-restrictions?page=2",
        },
        {"values": [{"id": 2, "kind": "force", "pattern": "release/*"}]},
    )

    result = cloud.get_repository_restrictions(load_config())

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert first_request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/branch-restrictions"
    )
    assert second_request.full_url.endswith("branch-restrictions?page=2")
    assert result["values"] == [
        {"id": 1, "kind": "push", "pattern": "main"},
        {"id": 2, "kind": "force", "pattern": "release/*"},
    ]


@patch("urllib.request.build_opener")
def test_datacenter_get_repository_restrictions_paginates(
    mock_build_opener: MagicMock, datacenter_env: None
) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 1, "type": "read-only"}],
            "isLastPage": False,
            "nextPageStart": 25,
        },
        {"values": [{"id": 2, "type": "pull-request-only"}], "isLastPage": True},
    )

    result = datacenter.get_repository_restrictions(load_config())

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert first_request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/"
        "branch-permissions/search?start=0"
    )
    assert second_request.full_url.endswith("branch-permissions/search?start=25")
    assert result["permission_required"] == "REPO_ADMIN"
    assert result["values"] == [
        {"id": 1, "type": "read-only"},
        {"id": 2, "type": "pull-request-only"},
    ]


def test_normalize_cloud_repository_restrictions() -> None:
    normalized = repository_restrictions(
        "cloud",
        {
            "values": [
                {
                    "id": 1,
                    "kind": "push",
                    "pattern": "main",
                    "users": [{"display_name": "Reviewer One"}],
                    "groups": [{"name": "admins"}],
                }
            ]
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["coverage"] == "partial-read-only"
    assert normalized["restrictions"][0]["kind"] == "push"
    assert normalized["restrictions"][0]["pattern"] == "main"
    assert normalized["restrictions"][0]["users"] == ["Reviewer One"]
    assert normalized["restrictions"][0]["groups"] == ["admins"]


def test_normalize_datacenter_repository_restrictions() -> None:
    normalized = repository_restrictions(
        "datacenter",
        {
            "permission_required": "REPO_ADMIN",
            "values": [
                {
                    "id": 9,
                    "type": "pull-request-only",
                    "matcher": {
                        "id": "refs/heads/main",
                        "displayId": "main",
                        "type": {"id": "BRANCH", "name": "Branch"},
                    },
                    "users": [{"displayName": "Reviewer One"}],
                    "groups": [{"name": "admins"}],
                    "accessKeys": [{"key": "deploy-key"}],
                }
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-datacenter"
    assert normalized["permission_required"] == "REPO_ADMIN"
    restriction = normalized["restrictions"][0]
    assert restriction["kind"] == "pull-request-only"
    assert restriction["pattern"] == "main"
    assert restriction["branch_match_kind"] == "BRANCH"
    assert restriction["branch_type"] == "refs/heads/main"
    assert restriction["users"] == ["Reviewer One"]
    assert restriction["groups"] == ["admins"]
    assert restriction["access_keys"] == ["deploy-key"]


@patch("magpie_bitbucket.cloud.get_repository_restrictions")
def test_cli_repo_restrictions_cloud(
    mock_get_repository_restrictions: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_repository_restrictions.return_value = {"values": [{"id": 1, "kind": "push", "pattern": "main"}]}

    exit_code = main(["repo", "restrictions"])

    assert exit_code == 0
    mock_get_repository_restrictions.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-cloud"
    assert output["restrictions"][0]["pattern"] == "main"


@patch("magpie_bitbucket.datacenter.get_repository_restrictions")
def test_cli_repo_restrictions_datacenter(
    mock_get_repository_restrictions: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_repository_restrictions.return_value = {
        "permission_required": "REPO_ADMIN",
        "values": [{"id": 9, "type": "read-only"}],
    }

    exit_code = main(["repo", "restrictions"])

    assert exit_code == 0
    mock_get_repository_restrictions.assert_called_once()
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["permission_required"] == "REPO_ADMIN"


@patch("urllib.request.build_opener")
def test_cloud_list_open_issues_removed_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="native issue tracker API was removed by Atlassian on 2026-08-20",
    ):
        cloud.list_open_issues(load_config())

    mock_build_opener.assert_not_called()


@patch("urllib.request.build_opener")
def test_cloud_get_issue_removed_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="native issue tracker API was removed by Atlassian on 2026-08-20",
    ):
        cloud.get_issue(load_config(), "7")

    mock_build_opener.assert_not_called()


def test_datacenter_list_open_issues_unsupported(datacenter_env: None) -> None:
    with pytest.raises(BitbucketError, match="Data Center native issue reads are not supported"):
        datacenter.list_open_issues(load_config())


def test_datacenter_get_issue_unsupported(datacenter_env: None) -> None:
    with pytest.raises(BitbucketError, match="Data Center native issue reads are not supported"):
        datacenter.get_issue(load_config(), "7")


def test_normalize_cloud_issue() -> None:
    normalized = issue(
        "cloud",
        {
            "id": 7,
            "title": "Fix docs",
            "state": "new",
            "kind": "bug",
            "priority": "major",
            "reporter": {"display_name": "Reporter One"},
            "assignee": {"display_name": "Assignee One"},
            "created_on": "2026-07-01T12:00:00+00:00",
            "updated_on": "2026-07-02T12:00:00+00:00",
            "content": {"raw": "Issue body"},
            "links": {"html": {"href": "https://bitbucket.org/apache/magpie/issues/7"}},
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["id"] == "7"
    assert normalized["title"] == "Fix docs"
    assert normalized["state"] == "open"
    assert normalized["kind"] == "bug"
    assert normalized["priority"] == "major"
    assert normalized["reporter"] == "Reporter One"
    assert normalized["assignee"] == "Assignee One"
    assert normalized["description"] == "Issue body"
    assert normalized["permalink"] == "https://bitbucket.org/apache/magpie/issues/7"
    assert "partial-tracker" in normalized["labels"]


def test_normalize_cloud_issue_list() -> None:
    normalized = issue_list(
        "cloud",
        {
            "values": [
                {"id": 1, "title": "First issue", "state": "new"},
                {"id": 2, "title": "Second issue", "state": "resolved"},
            ]
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["coverage"] == "partial-read-only"
    assert [item["state"] for item in normalized["issues"]] == ["open", "closed"]


@patch("urllib.request.build_opener")
def test_cloud_get_issue_comments_removed_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="native issue tracker API was removed by Atlassian on 2026-08-20",
    ):
        cloud.get_issue_comments(load_config(), "7")

    mock_build_opener.assert_not_called()


def test_datacenter_get_issue_comments_unsupported(datacenter_env: None) -> None:
    with pytest.raises(BitbucketError, match="Data Center native issue comments are not supported"):
        datacenter.get_issue_comments(load_config(), "7")


def test_normalize_cloud_issue_comments() -> None:
    normalized = issue_comments(
        "cloud",
        {
            "issue_id": "7",
            "values": [
                {
                    "id": 101,
                    "user": {"display_name": "Alice"},
                    "content": {"raw": "Looks good."},
                    "created_on": "2026-07-01T00:00:00Z",
                    "updated_on": "2026-07-01T01:00:00Z",
                    "deleted": False,
                    "links": {"html": {"href": "https://bitbucket.org/apache/magpie/issues/7#comment-101"}},
                }
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["coverage"] == "partial-read-only"
    assert normalized["issue_id"] == "7"
    assert normalized["participants"] == ["Alice"]
    assert normalized["comments"][0]["id"] == "101"
    assert normalized["comments"][0]["author"] == "Alice"
    assert normalized["comments"][0]["body"] == "Looks good."
    assert normalized["comments"][0]["date"] == "2026-07-01T00:00:00Z"
    assert normalized["comments"][0]["kind"] == "comment"
    assert normalized["comments"][0]["deleted"] is False

    deleted_normalized = issue_comments(
        "cloud",
        {"issue_id": "7", "values": [{"id": 102, "deleted": True}]},
    )
    assert deleted_normalized["comments"][0]["deleted"] is True


@patch("urllib.request.build_opener")
def test_cloud_get_issue_attachments_removed_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="native issue tracker API was removed by Atlassian on 2026-08-20",
    ):
        cloud.get_issue_attachments(load_config(), "7")

    mock_build_opener.assert_not_called()


def test_datacenter_get_issue_attachments_unsupported(datacenter_env: None) -> None:
    with pytest.raises(BitbucketError, match="Data Center native issue attachments are not supported"):
        datacenter.get_issue_attachments(load_config(), "7")


def test_normalize_cloud_issue_attachments() -> None:
    normalized = issue_attachments(
        "cloud",
        {
            "issue_id": "7",
            "values": [
                {
                    "id": 201,
                    "name": "screenshot.png",
                    "filename": "screenshot.png",
                    "size": 12345,
                    "user": {"display_name": "Alice"},
                    "created_on": "2026-07-01T00:00:00Z",
                    "updated_on": "2026-07-01T01:00:00Z",
                    "links": {
                        "self": {
                            "href": "https://api.bitbucket.org/2.0/repositories/apache/magpie/issues/7/attachments/201"
                        },
                        "html": {"href": "https://bitbucket.org/apache/magpie/issues/7/attachments/201"},
                    },
                }
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["coverage"] == "partial-read-only"
    assert normalized["issue_id"] == "7"
    assert normalized["attachments"][0]["id"] == "201"
    assert normalized["attachments"][0]["name"] == "screenshot.png"
    assert normalized["attachments"][0]["filename"] == "screenshot.png"
    assert normalized["attachments"][0]["size"] == 12345
    assert normalized["attachments"][0]["user"] == "Alice"
    assert normalized["attachments"][0]["created"] == "2026-07-01T00:00:00Z"
    assert normalized["attachments"][0]["download_url"].endswith("/attachments/201")

    documented_payload = issue_attachments(
        "cloud",
        {
            "issue_id": "7",
            "values": [
                {
                    "name": "documented.txt",
                    "links": {
                        "self": {
                            "href": "https://api.bitbucket.org/2.0/repositories/apache/magpie/issues/7/attachments/documented.txt"
                        }
                    },
                }
            ],
        },
    )
    assert documented_payload["attachments"][0]["id"] == "documented.txt"
    assert documented_payload["attachments"][0]["name"] == "documented.txt"
    assert documented_payload["attachments"][0]["filename"] == "documented.txt"
    assert documented_payload["attachments"][0]["size"] is None
    assert documented_payload["attachments"][0]["download_url"].endswith("/attachments/documented.txt")


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_tasks_follows_next(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {
            "values": [{"id": 11, "state": "UNRESOLVED", "pending": True}],
            "next": ("https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/tasks?page=2"),
        },
        {"values": [{"id": 12, "state": "RESOLVED", "pending": False}]},
    )

    result = cloud.get_pull_request_tasks(load_config(), "7")

    first_request = opener.open.call_args_list[0].args[0]
    second_request = opener.open.call_args_list[1].args[0]
    assert first_request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/tasks"
    )
    assert second_request.full_url.endswith("/pullrequests/7/tasks?page=2")
    assert result["pull_request_id"] == "7"
    assert [task["id"] for task in result["values"]] == [11, 12]


@patch("urllib.request.build_opener")
def test_cloud_get_pull_request_task_url(mock_build_opener: MagicMock, cloud_env: None) -> None:
    opener = mock_opener(
        mock_build_opener,
        {"id": 11, "state": "UNRESOLVED", "pending": True},
    )

    result = cloud.get_pull_request_task(load_config(), "7", "11")

    request = opener.open.call_args.args[0]
    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/tasks/11"
    )
    assert result["pull_request_id"] == "7"
    assert result["task"]["id"] == 11


def test_datacenter_pull_request_tasks_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Cloud-compatible task API",
    ):
        datacenter.get_pull_request_tasks(load_config(), "9")


def test_datacenter_pull_request_task_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Cloud-compatible task API",
    ):
        datacenter.get_pull_request_task(load_config(), "9", "11")


def test_normalize_cloud_pull_request_tasks() -> None:
    normalized = pull_request_tasks(
        "cloud",
        {
            "pull_request_id": "7",
            "values": [
                {
                    "id": 11,
                    "state": "UNRESOLVED",
                    "pending": True,
                    "content": {"raw": "Add regression coverage."},
                    "creator": {"display_name": "Alice"},
                    "created_on": "2026-07-01T00:00:00Z",
                    "updated_on": "2026-07-01T01:00:00Z",
                    "comment": {"id": 101},
                    "links": {
                        "self": {"href": "https://api.bitbucket.org/task/11"},
                        "html": {"href": "https://bitbucket.org/task/11"},
                    },
                },
                {
                    "id": 12,
                    "state": "RESOLVED",
                    "pending": False,
                    "content": {"raw": "Update documentation."},
                    "creator": {"display_name": "Bob"},
                    "resolved_on": "2026-07-02T00:00:00Z",
                    "resolved_by": {"display_name": "Carol"},
                },
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["pull_request_id"] == "7"
    assert normalized["pending_count"] == 1
    assert normalized["resolved_count"] == 1
    assert normalized["tasks"][0]["id"] == "11"
    assert normalized["tasks"][0]["state"] == "unresolved"
    assert normalized["tasks"][0]["pending"] is True
    assert normalized["tasks"][0]["content"] == "Add regression coverage."
    assert normalized["tasks"][0]["creator"] == "Alice"
    assert normalized["tasks"][0]["comment_id"] == "101"
    assert normalized["tasks"][1]["resolved_by"] == "Carol"


def test_normalize_cloud_pull_request_task() -> None:
    normalized = pull_request_task(
        "cloud",
        {
            "pull_request_id": "7",
            "task": {
                "id": 11,
                "state": "RESOLVED",
                "pending": False,
                "content": {"raw": "Done."},
                "resolved_on": "2026-07-02T00:00:00Z",
            },
        },
    )

    assert normalized["pull_request_id"] == "7"
    assert normalized["task"]["id"] == "11"
    assert normalized["task"]["state"] == "resolved"
    assert normalized["task"]["pending"] is False
    assert normalized["task"]["content"] == "Done."


@patch("magpie_bitbucket.cloud.get_pull_request_tasks")
def test_cli_pr_tasks_cloud(
    mock_get_pull_request_tasks: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_tasks.return_value = {
        "pull_request_id": "7",
        "values": [{"id": 11, "state": "UNRESOLVED", "pending": True}],
    }

    exit_code = main(["pr", "tasks", "7"])

    assert exit_code == 0
    mock_get_pull_request_tasks.assert_called_once_with(load_config(), "7")
    output = json.loads(capsys.readouterr().out)
    assert output["pull_request_id"] == "7"
    assert output["tasks"][0]["id"] == "11"


@patch("magpie_bitbucket.cloud.get_pull_request_task")
def test_cli_pr_task_cloud(
    mock_get_pull_request_task: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_pull_request_task.return_value = {
        "pull_request_id": "7",
        "task": {"id": 11, "state": "RESOLVED", "pending": False},
    }

    exit_code = main(["pr", "task", "7", "11"])

    assert exit_code == 0
    mock_get_pull_request_task.assert_called_once_with(load_config(), "7", "11")
    output = json.loads(capsys.readouterr().out)
    assert output["pull_request_id"] == "7"
    assert output["task"]["id"] == "11"


@patch("urllib.request.build_opener")
def test_cloud_create_issue_comment_removed_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="native issue tracker API was removed by Atlassian on 2026-08-20",
    ):
        cloud.create_issue_comment(
            load_config(),
            "7",
            "Confirmed comment.",
        )

    mock_build_opener.assert_not_called()


@pytest.mark.parametrize(
    "argv",
    [
        ["issue", "list-open"],
        ["issue", "get", "7"],
        ["issue", "comments", "7"],
        ["issue", "attachments", "7"],
        ["issue", "comment", "7", "--body-file", "comment.txt"],
    ],
)
@patch("urllib.request.build_opener")
def test_cli_issue_commands_fail_closed_on_cloud(
    mock_build_opener: MagicMock,
    argv: list[str],
    cloud_env: None,
    tmp_path: Path,
) -> None:
    (tmp_path / "comment.txt").write_text("Confirmed comment.", encoding="utf-8")
    argv = [str(tmp_path / a) if a == "comment.txt" else a for a in argv]

    with pytest.raises(BitbucketError, match="removed by Atlassian on 2026-08-20"):
        main(argv)

    mock_build_opener.assert_not_called()


@patch("urllib.request.build_opener")
def test_cli_issue_comment_reports_removal_before_reading_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    with pytest.raises(BitbucketError, match="removed by Atlassian on 2026-08-20"):
        main(["issue", "comment", "7", "--body-file", str(tmp_path / "missing.txt")])

    mock_build_opener.assert_not_called()


def test_datacenter_create_issue_comment_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Data Center native issue comment writes are not supported",
    ):
        datacenter.create_issue_comment(
            load_config(),
            "7",
            "Confirmed comment.",
        )


def test_normalize_created_cloud_issue_comment() -> None:
    normalized = created_issue_comment(
        "cloud",
        {
            "issue_id": "7",
            "comment": {
                "id": 501,
                "content": {"raw": "Confirmed comment."},
                "user": {"display_name": "Alice"},
                "created_on": "2026-08-10T00:00:00Z",
                "deleted": False,
                "links": {"html": {"href": ("https://bitbucket.org/apache/magpie/issues/7#comment-501")}},
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "issue-comment-create"
    assert normalized["issue_id"] == "7"
    assert normalized["comment"]["id"] == "501"
    assert normalized["comment"]["author"] == "Alice"
    assert normalized["comment"]["body"] == "Confirmed comment."


def _datacenter_edit_fixture() -> dict[str, Any]:
    return {
        "id": 42,
        "version": 3,
        "state": "OPEN",
        "title": "Original title",
        "description": "Original description",
        "draft": False,
        "fromRef": {"id": "refs/heads/feature/example"},
        "toRef": {
            "id": "refs/heads/main",
            "repository": {
                "slug": "magpie",
                "project": {"key": "MAGPIE"},
            },
        },
        "reviewers": [
            {"user": {"name": "alice"}, "approved": True},
            {"user": {"name": "bob"}, "status": "NEEDS_WORK"},
        ],
    }


@pytest.mark.parametrize(
    ("title", "description", "expected_title", "expected_description"),
    [
        ("Updated title", None, "Updated title", "Original description"),
        (None, "Updated description", "Original title", "Updated description"),
        (None, "", "Original title", ""),
        ("Updated title", "Updated description", "Updated title", "Updated description"),
    ],
)
def test_datacenter_edit_pull_request_preserves_metadata(
    datacenter_env: None,
    title: str | None,
    description: str | None,
    expected_title: str,
    expected_description: str,
) -> None:
    original = _datacenter_edit_fixture()
    updated = {
        **original,
        "version": 4,
        "title": expected_title,
        "description": expected_description,
    }

    response = MagicMock()
    response.status = 200
    response.body = updated

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ) as mock_get,
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=response,
        ) as mock_put,
    ):
        result = datacenter.edit_pull_request(load_config(), "42", title, description, 3)

    mock_get.assert_called_once_with(load_config(), "42")
    mock_put.assert_called_once()

    args, kwargs = mock_put.call_args
    assert args[0] == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/42"
    )
    assert kwargs["method"] == "PUT"

    payload = kwargs["payload"]
    assert payload == {
        "version": 3,
        "title": expected_title,
        "description": expected_description,
        "reviewers": [
            {"user": {"name": "alice"}},
            {"user": {"name": "bob"}},
        ],
        "toRef": {
            "id": "refs/heads/main",
            "repository": {
                "slug": "magpie",
                "project": {"key": "MAGPIE"},
            },
        },
        "draft": False,
    }

    assert "fromRef" not in payload
    assert "participants" not in payload
    assert "author" not in payload
    assert result == updated


@pytest.mark.parametrize(
    "version",
    [None, -1, "3", True, 3.5],
)
def test_datacenter_edit_rejects_invalid_version_before_write(
    datacenter_env: None,
    version: Any,
) -> None:
    original = _datacenter_edit_fixture()
    original["version"] = version

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch("magpie_bitbucket.datacenter.write_request_with_metadata") as mock_put,
        pytest.raises(BitbucketError, match="valid nonnegative version"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_put.assert_not_called()


def test_datacenter_edit_accepts_version_zero(
    datacenter_env: None,
) -> None:
    original = _datacenter_edit_fixture()
    original["version"] = 0

    response = MagicMock()
    response.status = 200
    response.body = {
        **original,
        "title": "Updated title",
        "version": 1,
    }

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=response,
        ) as mock_put,
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 0)

    assert mock_put.call_args.kwargs["payload"]["version"] == 0


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("id", 99, "unexpected ID"),
        ("state", "MERGED", "Only OPEN"),
        ("reviewers", None, "reviewers list"),
        ("reviewers", [{}], "valid user"),
        ("reviewers", [{"user": {}}], "valid username"),
        ("toRef", None, "valid destination"),
        ("draft", "false", "invalid draft"),
    ],
)
def test_datacenter_edit_bad_preflight_never_writes(
    datacenter_env: None,
    field: str,
    value: Any,
    error: str,
) -> None:
    original = _datacenter_edit_fixture()
    original[field] = value

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch("magpie_bitbucket.datacenter.write_request_with_metadata") as mock_put,
        pytest.raises(BitbucketError, match=error),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_put.assert_not_called()


def test_datacenter_edit_no_change_never_writes(
    datacenter_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=_datacenter_edit_fixture(),
        ),
        patch("magpie_bitbucket.datacenter.write_request_with_metadata") as mock_put,
        pytest.raises(BitbucketError, match="would not change"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Original title", None, 3)

    mock_put.assert_not_called()


def test_datacenter_edit_conflict_does_not_retry(
    datacenter_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=_datacenter_edit_fixture(),
        ) as mock_get,
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            side_effect=BitbucketError("Bitbucket request failed with HTTP 409: conflict", status=409),
        ) as mock_put,
        pytest.raises(BitbucketError, match="HTTP 409"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_get.assert_called_once()
    mock_put.assert_called_once()


@pytest.mark.parametrize("status", [201, 204])
def test_datacenter_edit_unexpected_status_reports_unknown_outcome(
    datacenter_env: None,
    status: int,
) -> None:
    response = MagicMock()
    response.status = status
    response.body = None

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=_datacenter_edit_fixture(),
        ),
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=response,
        ),
        pytest.raises(BitbucketError, match="outcome unknown"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)


@pytest.mark.parametrize(
    ("error", "status", "expected"),
    [
        ("Bitbucket request failed with HTTP 409: conflict", 409, "HTTP 409"),
        ("Bitbucket request failed with HTTP 400: bad request", 400, "HTTP 400"),
        ("Bitbucket request failed with HTTP 403: forbidden", 403, "HTTP 403"),
        ("Bitbucket request failed with HTTP 500: server error", 500, "outcome unknown"),
        ("Bitbucket request failed with HTTP 503: unavailable", 503, "outcome unknown"),
        ("Bitbucket request failed with HTTP 408: timeout", 408, "outcome unknown"),
        ("Timed out while connecting to Bitbucket", None, "outcome unknown"),
        ("Failed to connect to Bitbucket: connection reset", None, "outcome unknown"),
        ("Failed to parse JSON response from URL", None, "outcome unknown"),
        ("Expected JSON object from URL", None, "outcome unknown"),
        # Classification follows the status, never the wording of the message.
        ("Some reworded rejection text", 409, "reworded"),
        ("Bitbucket request failed with HTTP 409: conflict", None, "outcome unknown"),
    ],
)
def test_datacenter_edit_put_errors_do_not_retry(
    datacenter_env: None,
    error: str,
    status: int | None,
    expected: str,
) -> None:
    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=_datacenter_edit_fixture(),
        ) as mock_get,
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            side_effect=BitbucketError(error, status=status),
        ) as mock_put,
        pytest.raises(BitbucketError, match=expected) as exc,
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_get.assert_called_once()
    mock_put.assert_called_once()

    if expected == "outcome unknown":
        assert "pr get 42" in str(exc.value)
        assert "before retrying" in str(exc.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reviewers", []),
        ("reviewers", [{"user": {"name": "charlie"}}]),
        ("reviewers", None),
        ("toRef", {"id": "refs/heads/other", "repository": {}}),
        ("draft", True),
    ],
)
def test_datacenter_edit_rejects_unverified_preservation(
    datacenter_env: None,
    field: str,
    value: Any,
) -> None:
    original = _datacenter_edit_fixture()
    updated = {
        **original,
        "title": "Updated title",
        "version": 4,
    }
    updated[field] = value

    response = MagicMock()
    response.status = 200
    response.body = updated

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=response,
        ) as mock_put,
        pytest.raises(BitbucketError, match="outcome unknown"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_put.assert_called_once()


def test_cloud_edit_fails_before_any_request(
    cloud_env: None,
) -> None:
    with (
        patch("magpie_bitbucket.client.urllib.request.build_opener") as mock_opener,
        pytest.raises(BitbucketError, match="not supported"),
    ):
        cloud.edit_pull_request(load_config(), "42", "Updated title", None, 3)

    mock_opener.assert_not_called()


@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_title_only(
    mock_edit: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_edit.return_value = {
        **_datacenter_edit_fixture(),
        "title": "Updated title",
    }

    result = main(
        [
            "pr",
            "edit",
            "42",
            "--title",
            "Updated title",
            "--expected-version",
            "3",
        ]
    )

    assert result == 0
    mock_edit.assert_called_once_with(load_config(), "42", "Updated title", None, 3)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-edit"
    assert output["ok"] is True
    assert output["pull_request_id"] == "42"


@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_empty_file_clears_description(
    mock_edit: MagicMock,
    datacenter_env: None,
    tmp_path: Path,
) -> None:
    body_file = tmp_path / "empty.md"
    body_file.write_bytes(b"")

    mock_edit.return_value = {
        **_datacenter_edit_fixture(),
        "description": "",
    }

    assert (
        main(
            [
                "pr",
                "edit",
                "42",
                "--body-file",
                str(body_file),
                "--expected-version",
                "3",
            ]
        )
        == 0
    )

    mock_edit.assert_called_once_with(load_config(), "42", None, "", 3)


@pytest.mark.parametrize(
    "argv",
    [
        ["pr", "edit", "0", "--title", "New", "--expected-version", "3"],
        ["pr", "edit", "-1", "--title", "New", "--expected-version", "3"],
        ["pr", "edit", "abc", "--title", "New", "--expected-version", "3"],
        ["pr", "edit", "42", "--expected-version", "3"],
        ["pr", "edit", "42", "--title", "   ", "--expected-version", "3"],
    ],
)
@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_rejects_invalid_arguments_before_write(
    mock_edit: MagicMock,
    datacenter_env: None,
    argv: list[str],
) -> None:
    with pytest.raises(BitbucketError):
        main(argv)

    mock_edit.assert_not_called()


def test_datacenter_edit_refuses_a_version_changed_since_preview(
    datacenter_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=_datacenter_edit_fixture(),
        ),
        patch("magpie_bitbucket.datacenter.write_request_with_metadata") as mock_put,
        pytest.raises(BitbucketError, match=r"changed since it was previewed \(version 3, expected 2\)"),
    ):
        datacenter.edit_pull_request(load_config(), "42", "Updated title", None, 2)

    mock_put.assert_not_called()


@pytest.mark.parametrize("returned", [{}, {"description": None}, {"description": ""}])
def test_datacenter_edit_clear_succeeds_when_the_response_omits_the_description(
    datacenter_env: None,
    returned: dict[str, Any],
) -> None:
    original = _datacenter_edit_fixture()
    updated = {key: value for key, value in original.items() if key != "description"}
    updated.update(returned, version=4)

    response = MagicMock()
    response.status = 200
    response.body = updated

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch(
            "magpie_bitbucket.datacenter.write_request_with_metadata",
            return_value=response,
        ) as mock_put,
    ):
        result = datacenter.edit_pull_request(load_config(), "42", None, "", 3)

    assert mock_put.call_args.kwargs["payload"]["description"] == ""
    assert result == updated


def test_datacenter_edit_clearing_an_absent_description_is_no_change(
    datacenter_env: None,
) -> None:
    original = _datacenter_edit_fixture()
    del original["description"]

    with (
        patch(
            "magpie_bitbucket.datacenter.get_pull_request",
            return_value=original,
        ),
        patch("magpie_bitbucket.datacenter.write_request_with_metadata") as mock_put,
        pytest.raises(BitbucketError, match="would not change"),
    ):
        datacenter.edit_pull_request(load_config(), "42", None, "", 3)

    mock_put.assert_not_called()


@pytest.mark.parametrize("content", [b"\n", b"  \n\t\n", b"\r\n"])
@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_whitespace_only_file_clears_description(
    mock_edit: MagicMock,
    datacenter_env: None,
    tmp_path: Path,
    content: bytes,
) -> None:
    body_file = tmp_path / "blank.md"
    body_file.write_bytes(content)
    mock_edit.return_value = {**_datacenter_edit_fixture(), "description": ""}

    assert main(["pr", "edit", "42", "--body-file", str(body_file), "--expected-version", "3"]) == 0

    mock_edit.assert_called_once_with(load_config(), "42", None, "", 3)


@pytest.mark.parametrize("value", ["-1", "abc", "1.5", "\u0663"])
@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_rejects_a_bad_expected_version(
    mock_edit: MagicMock,
    datacenter_env: None,
    value: str,
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["pr", "edit", "42", "--title", "New", "--expected-version", value])

    assert exc.value.code == 2
    mock_edit.assert_not_called()


@patch("magpie_bitbucket.datacenter.edit_pull_request")
def test_cli_pr_edit_requires_expected_version(
    mock_edit: MagicMock,
    datacenter_env: None,
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["pr", "edit", "42", "--title", "New"])

    assert exc.value.code == 2
    mock_edit.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_edit_on_cloud_refuses_before_reading_the_body_file(
    mock_build_opener: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    missing = tmp_path / "does-not-exist.md"

    with pytest.raises(BitbucketError, match="Cloud PR editing is not supported"):
        main(["pr", "edit", "42", "--body-file", str(missing), "--expected-version", "3"])

    mock_build_opener.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_write_request_error_carries_the_http_status(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    url = "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/42"
    opener = MagicMock()
    opener.open.side_effect = urllib.error.HTTPError(
        url, 409, "Conflict", Message(), io.BytesIO(b'{"errors":[{"message":"stale version"}]}')
    )
    mock_build_opener.return_value = opener

    with pytest.raises(BitbucketError) as exc:
        write_request_with_metadata(url, load_config(), method="PUT", payload={})

    assert exc.value.status == 409


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_create_pull_request_posts_json(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 42,
            "title": "Add feature",
            "description": "Reviewed body",
            "state": "OPEN",
            "source": {"branch": {"name": "feature/example"}},
            "destination": {"branch": {"name": "main"}},
            "author": {"display_name": "Alice"},
            "links": {"html": {"href": "https://bitbucket.org/apache/magpie/pull-requests/42"}},
        },
    )

    result = cloud.create_pull_request(
        load_config(),
        "feature/example",
        "main",
        "Add feature",
        "Reviewed body",
    )

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == ("https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests")
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data.decode("utf-8")) == {
        "title": "Add feature",
        "source": {"branch": {"name": "feature/example"}},
        "destination": {"branch": {"name": "main"}},
        "description": "Reviewed body",
    }
    assert result["id"] == 42


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_create_pull_request_posts_json(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 43,
            "title": "Add feature",
            "description": "Reviewed body",
            "state": "OPEN",
            "fromRef": {"id": "refs/heads/feature/example"},
            "toRef": {"id": "refs/heads/main"},
            "author": {"displayName": "Alice"},
        },
    )

    result = datacenter.create_pull_request(
        load_config(),
        "feature/example",
        "main",
        "Add feature",
        "Reviewed body",
    )

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests"
    )
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"

    payload = json.loads(request.data.decode("utf-8"))

    assert payload == {
        "title": "Add feature",
        "description": "Reviewed body",
        "fromRef": {
            "id": "refs/heads/feature/example",
            "repository": {
                "slug": "magpie",
                "project": {"key": "MAGPIE"},
            },
        },
        "toRef": {
            "id": "refs/heads/main",
            "repository": {
                "slug": "magpie",
                "project": {"key": "MAGPIE"},
            },
        },
    }
    assert result["id"] == 43


@pytest.mark.parametrize(
    ("kind", "raw", "expected_id"),
    [
        (
            "cloud",
            {
                "id": 42,
                "title": "Add feature",
                "description": "Reviewed body",
                "state": "OPEN",
                "source": {"branch": {"name": "feature/example"}},
                "destination": {"branch": {"name": "main"}},
                "author": {"display_name": "Alice"},
            },
            "42",
        ),
        (
            "datacenter",
            {
                "id": 43,
                "title": "Add feature",
                "description": "Reviewed body",
                "state": "OPEN",
                "fromRef": {"id": "refs/heads/feature/example"},
                "toRef": {"id": "refs/heads/main"},
                "author": {"displayName": "Alice"},
            },
            "43",
        ),
    ],
)
def test_normalize_created_pull_request(
    kind: str,
    raw: dict[str, Any],
    expected_id: str,
) -> None:
    normalized = created_pull_request(kind, raw)

    assert normalized["ok"] is True
    assert normalized["operation"] == "pull-request-create"
    assert normalized["pull_request_id"] == expected_id
    assert "read-only" not in normalized["pull_request"]["labels"]

    if kind == "cloud":
        assert normalized["pull_request"]["source"] == "feature/example"
        assert normalized["pull_request"]["target"] == "main"
    else:
        assert normalized["pull_request"]["source"] == "refs/heads/feature/example"
        assert normalized["pull_request"]["target"] == "refs/heads/main"


def test_normalize_created_pull_request_missing_id_is_not_success() -> None:
    normalized = created_pull_request(
        "cloud",
        {
            "title": "Add feature",
            "state": "OPEN",
            "source": {"branch": {"name": "feature/example"}},
            "destination": {"branch": {"name": "main"}},
        },
    )

    assert normalized["ok"] is False
    assert normalized["pull_request_id"] is None


@pytest.mark.parametrize(
    ("kind", "backend_path", "expected_id"),
    [
        ("cloud", "magpie_bitbucket.cloud.create_pull_request", 42),
        ("datacenter", "magpie_bitbucket.datacenter.create_pull_request", 43),
    ],
)
def test_cli_pr_create(
    kind: str,
    backend_path: str,
    expected_id: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if kind == "cloud":
        monkeypatch.setenv("BITBUCKET_KIND", "cloud")
        monkeypatch.setenv("BITBUCKET_CLOUD_USER", "alice@example.test")
        monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
        monkeypatch.setenv("BITBUCKET_WORKSPACE", "apache")
        monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")
        raw = {
            "id": expected_id,
            "title": "Add feature",
            "state": "OPEN",
            "source": {"branch": {"name": "feature/example"}},
            "destination": {"branch": {"name": "main"}},
        }
    else:
        monkeypatch.setenv("BITBUCKET_KIND", "datacenter")
        monkeypatch.setenv("BITBUCKET_TOKEN", "token-123")
        monkeypatch.setenv("BITBUCKET_BASE_URL", "https://bitbucket.example.test/")
        monkeypatch.setenv("BITBUCKET_PROJECT_KEY", "MAGPIE")
        monkeypatch.setenv("BITBUCKET_REPO_SLUG", "magpie")
        raw = {
            "id": expected_id,
            "title": "Add feature",
            "state": "OPEN",
            "fromRef": {"id": "refs/heads/feature/example"},
            "toRef": {"id": "refs/heads/main"},
        }

    body_file = tmp_path / "pr.md"
    body_file.write_text("Reviewed body", encoding="utf-8")

    with patch(backend_path, return_value=raw) as mock_create:
        exit_code = main(
            [
                "pr",
                "create",
                "--source",
                "feature/example",
                "--target",
                "main",
                "--title",
                "Add feature",
                "--body-file",
                str(body_file),
            ]
        )

    assert exit_code == 0
    mock_create.assert_called_once()
    args = mock_create.call_args.args
    assert args[1:] == (
        "feature/example",
        "main",
        "Add feature",
        "Reviewed body",
    )

    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is True
    assert output["operation"] == "pull-request-create"
    assert output["pull_request_id"] == str(expected_id)


@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_without_body_file(
    mock_create: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_create.return_value = {
        "id": 42,
        "title": "Add feature",
        "state": "OPEN",
        "source": {"branch": {"name": "feature/example"}},
        "destination": {"branch": {"name": "main"}},
    }

    exit_code = main(
        [
            "pr",
            "create",
            "--source",
            "feature/example",
            "--target",
            "main",
            "--title",
            "Add feature",
        ]
    )

    assert exit_code == 0
    mock_create.assert_called_once()
    assert mock_create.call_args.args[1:] == (
        "feature/example",
        "main",
        "Add feature",
        None,
    )

    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is True


@pytest.mark.parametrize(
    ("flag", "value", "match"),
    [
        ("--source", "   ", "source branch must not be empty"),
        ("--target", "   ", "target branch must not be empty"),
        ("--title", "   ", "title must not be empty"),
        ("--source", "refs/heads/feature/example", "short branch name"),
        ("--target", "refs/heads/main", "short branch name"),
    ],
)
@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_rejects_invalid_fields_before_write(
    mock_create: MagicMock,
    cloud_env: None,
    flag: str,
    value: str,
    match: str,
) -> None:
    argv = [
        "pr",
        "create",
        "--source",
        "feature/example",
        "--target",
        "main",
        "--title",
        "Add feature",
    ]

    index = argv.index(flag)
    argv[index + 1] = value

    with pytest.raises(BitbucketError, match=match):
        main(argv)

    mock_create.assert_not_called()


@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_rejects_same_source_and_target_before_write(
    mock_create: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="source and target branches must be different",
    ):
        main(
            [
                "pr",
                "create",
                "--source",
                "main",
                "--target",
                "main",
                "--title",
                "Add feature",
            ]
        )

    mock_create.assert_not_called()


@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_empty_body_file_argument_fails_before_write(
    mock_create: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Failed to read body file",
    ):
        main(
            [
                "pr",
                "create",
                "--source",
                "feature/example",
                "--target",
                "main",
                "--title",
                "Add feature",
                "--body-file",
                "",
            ]
        )

    mock_create.assert_not_called()


@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_invalid_utf8_body_fails_before_write(
    mock_create: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    body_file = tmp_path / "invalid.md"
    body_file.write_bytes(b"\xff\xfe")

    with pytest.raises(
        BitbucketError,
        match="Failed to read body file",
    ):
        main(
            [
                "pr",
                "create",
                "--source",
                "feature/example",
                "--target",
                "main",
                "--title",
                "Add feature",
                "--body-file",
                str(body_file),
            ]
        )

    mock_create.assert_not_called()


@patch("magpie_bitbucket.cloud.create_pull_request")
def test_cli_pr_create_rejects_empty_body_before_write(
    mock_create: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    body_file = tmp_path / "empty.md"
    body_file.write_text("   ", encoding="utf-8")

    with pytest.raises(BitbucketError, match="Pull request body file must not be empty"):
        main(
            [
                "pr",
                "create",
                "--source",
                "feature/example",
                "--target",
                "main",
                "--title",
                "Add feature",
                "--body-file",
                str(body_file),
            ]
        )

    mock_create.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_create_pull_request_comment_posts_json(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 601,
            "content": {"raw": "Confirmed PR comment."},
            "user": {"display_name": "Alice"},
            "deleted": False,
        },
    )

    result = cloud.create_pull_request_comment(
        load_config(),
        "7",
        "Confirmed PR comment.",
    )

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/comments"
    )
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data.decode("utf-8")) == {"content": {"raw": "Confirmed PR comment."}}
    assert result["pull_request_id"] == "7"
    assert result["comment"]["id"] == 601


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_create_pull_request_comment_posts_json(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 701,
            "text": "Confirmed PR comment.",
            "author": {"displayName": "Alice"},
            "createdDate": 1788230400000,
            "updatedDate": 1788230401000,
            "state": "OPEN",
        },
    )

    result = datacenter.create_pull_request_comment(
        load_config(),
        "9",
        "Confirmed PR comment.",
    )

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/pull-requests/9/comments"
    )
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data.decode("utf-8")) == {"text": "Confirmed PR comment."}
    assert result["pull_request_id"] == "9"
    assert result["comment"]["id"] == 701


def test_normalize_created_datacenter_pull_request_comment() -> None:
    normalized = created_pull_request_comment(
        "datacenter",
        {
            "pull_request_id": "9",
            "comment": {
                "id": 701,
                "text": "Confirmed PR comment.",
                "author": {"displayName": "Alice"},
                "createdDate": 1788230400000,
                "updatedDate": 1788230401000,
                "state": "OPEN",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-datacenter"
    assert normalized["operation"] == "pull-request-comment-create"
    assert normalized["pull_request_id"] == "9"
    assert normalized["comment"]["id"] == "701"
    assert normalized["comment"]["author"] == "Alice"
    assert normalized["comment"]["body"] == "Confirmed PR comment."


def test_normalize_created_cloud_pull_request_comment() -> None:
    normalized = created_pull_request_comment(
        "cloud",
        {
            "pull_request_id": "7",
            "comment": {
                "id": 601,
                "content": {"raw": "Confirmed PR comment."},
                "user": {"display_name": "Alice"},
                "created_on": "2026-09-01T00:00:00Z",
                "updated_on": "2026-09-01T00:00:01Z",
                "deleted": False,
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-comment-create"
    assert normalized["pull_request_id"] == "7"
    assert normalized["comment"]["id"] == "601"
    assert normalized["comment"]["author"] == "Alice"
    assert normalized["comment"]["body"] == "Confirmed PR comment."


@patch("magpie_bitbucket.cloud.create_pull_request_comment")
def test_cli_pr_comment_cloud(
    mock_create_pull_request_comment: MagicMock,
    cloud_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body_file = tmp_path / "comment.txt"
    body_file.write_text("Confirmed PR comment.", encoding="utf-8")

    mock_create_pull_request_comment.return_value = {
        "pull_request_id": "7",
        "comment": {
            "id": 601,
            "content": {"raw": "Confirmed PR comment."},
            "user": {"display_name": "Alice"},
            "deleted": False,
        },
    }

    exit_code = main(
        [
            "pr",
            "comment",
            "7",
            "--body-file",
            str(body_file),
        ]
    )

    assert exit_code == 0

    mock_create_pull_request_comment.assert_called_once()
    args = mock_create_pull_request_comment.call_args.args
    assert args[1:] == ("7", "Confirmed PR comment.")

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-comment-create"
    assert output["comment"]["id"] == "601"


@patch("magpie_bitbucket.datacenter.create_pull_request_comment")
def test_cli_pr_comment_datacenter(
    mock_create_pull_request_comment: MagicMock,
    datacenter_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body_file = tmp_path / "comment.txt"
    body_file.write_text("Confirmed PR comment.", encoding="utf-8")

    mock_create_pull_request_comment.return_value = {
        "pull_request_id": "9",
        "comment": {
            "id": 701,
            "text": "Confirmed PR comment.",
            "author": {"displayName": "Alice"},
            "createdDate": 1788230400000,
            "updatedDate": 1788230401000,
            "state": "OPEN",
        },
    }

    exit_code = main(
        [
            "pr",
            "comment",
            "9",
            "--body-file",
            str(body_file),
        ]
    )

    assert exit_code == 0

    mock_create_pull_request_comment.assert_called_once()
    args = mock_create_pull_request_comment.call_args.args
    assert args[1:] == ("9", "Confirmed PR comment.")

    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["operation"] == "pull-request-comment-create"
    assert output["pull_request_id"] == "9"
    assert output["comment"]["id"] == "701"
    assert output["comment"]["author"] == "Alice"
    assert output["comment"]["body"] == "Confirmed PR comment."


@pytest.mark.parametrize("backend", ["cloud", "datacenter"])
def test_cli_pr_comment_rejects_empty_body_before_write(
    backend: str,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    request.getfixturevalue(f"{backend}_env")
    body_file = tmp_path / "comment.txt"
    body_file.write_text("   ", encoding="utf-8")

    with (
        patch(f"magpie_bitbucket.{backend}.create_pull_request_comment") as mock_create_pull_request_comment,
        pytest.raises(
            BitbucketError,
            match="Comment body file must not be empty",
        ),
    ):
        main(
            [
                "pr",
                "comment",
                "7",
                "--body-file",
                str(body_file),
            ]
        )

    mock_create_pull_request_comment.assert_not_called()


@pytest.mark.parametrize("backend", ["cloud", "datacenter"])
def test_cli_pr_comment_missing_body_file_before_write(
    backend: str,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    request.getfixturevalue(f"{backend}_env")
    body_file = tmp_path / "missing-comment.txt"

    with (
        patch(f"magpie_bitbucket.{backend}.create_pull_request_comment") as mock_create_pull_request_comment,
        pytest.raises(
            BitbucketError,
            match="Body file not found",
        ),
    ):
        main(
            [
                "pr",
                "comment",
                "7",
                "--body-file",
                str(body_file),
            ]
        )

    mock_create_pull_request_comment.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_approve_pull_request_posts_without_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "user": {"display_name": "Alice"},
            "role": "PARTICIPANT",
            "approved": True,
            "state": None,
        },
    )

    result = cloud.approve_pull_request(load_config(), "7")

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/approve"
    )
    assert request.get_method() == "POST"
    assert request.data is None
    assert result["pull_request_id"] == "7"
    assert result["participant"]["approved"] is True


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_unapprove_pull_request_deletes_without_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = b""
    mock_build_opener.return_value.open.return_value = response

    result = cloud.unapprove_pull_request(load_config(), "7")

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/approve"
    )
    assert request.get_method() == "DELETE"
    assert request.data is None
    assert result == {"pull_request_id": "7"}


@pytest.mark.parametrize(
    ("operation", "expected_status"),
    [
        (datacenter.approve_pull_request, "APPROVED"),
        (datacenter.unapprove_pull_request, "UNAPPROVED"),
    ],
)
@patch("magpie_bitbucket.datacenter._current_user_slug", return_value="alice")
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_pull_request_approval_status(
    mock_build_opener: MagicMock,
    mock_current_user_slug: MagicMock,
    operation: Any,
    expected_status: str,
    datacenter_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "user": {
                "slug": "alice",
                "displayName": "Alice",
                "name": "alice",
            },
            "role": "REVIEWER",
            "approved": expected_status == "APPROVED",
            "status": expected_status,
        },
    )

    result = operation(load_config(), "9")

    mock_current_user_slug.assert_called_once()

    requests = mock_build_opener.return_value.open.call_args_list
    assert len(requests) == 1

    status_request = requests[0].args[0]

    assert status_request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/"
        "pull-requests/9/participants/alice"
    )
    assert status_request.get_method() == "PUT"
    assert json.loads(status_request.data.decode("utf-8")) == {"status": expected_status}

    assert result["pull_request_id"] == "9"
    assert result["participant"]["status"] == expected_status


@patch("magpie_bitbucket.datacenter.get_json")
@patch("magpie_bitbucket.datacenter.get_json_with_header")
def test_datacenter_current_user_slug_from_paged_user_search(
    mock_get_json_with_header: MagicMock,
    mock_get_json: MagicMock,
    datacenter_env: None,
) -> None:
    mock_get_json_with_header.return_value = (
        {"values": [], "isLastPage": True},
        "alice",
    )
    mock_get_json.side_effect = [
        {
            "size": 1,
            "limit": 25,
            "isLastPage": False,
            "nextPageStart": 25,
            "values": [
                {
                    "name": "alicia",
                    "displayName": "Alicia",
                    "slug": "alicia",
                }
            ],
            "start": 0,
        },
        {
            "size": 1,
            "limit": 25,
            "isLastPage": True,
            "values": [
                {
                    "name": "alice",
                    "displayName": "Alice",
                    "slug": "alice",
                }
            ],
            "start": 25,
        },
    ]

    result = datacenter._current_user_slug(load_config())

    assert result == "alice"
    mock_get_json_with_header.assert_called_once_with(
        "https://bitbucket.example.test/rest/api/1.0/users",
        load_config(),
        "X-AUSERNAME",
    )

    assert [call.args[0] for call in mock_get_json.call_args_list] == [
        "https://bitbucket.example.test/rest/api/1.0/users?filter=alice",
        "https://bitbucket.example.test/rest/api/1.0/users?filter=alice&start=25",
    ]


@patch("magpie_bitbucket.datacenter.get_json")
@patch("magpie_bitbucket.datacenter.get_json_with_header")
def test_datacenter_current_user_slug_rejects_no_match(
    mock_get_json_with_header: MagicMock,
    mock_get_json: MagicMock,
    datacenter_env: None,
) -> None:
    mock_get_json_with_header.return_value = (
        {"values": [], "isLastPage": True},
        "alice",
    )
    mock_get_json.return_value = {
        "size": 0,
        "limit": 25,
        "isLastPage": True,
        "values": [],
        "start": 0,
    }

    with pytest.raises(
        BitbucketError,
        match="could not resolve authenticated user",
    ):
        datacenter._current_user_slug(load_config())


@patch("magpie_bitbucket.datacenter.get_json")
@patch("magpie_bitbucket.datacenter.get_json_with_header")
def test_datacenter_current_user_slug_rejects_multiple_matches(
    mock_get_json_with_header: MagicMock,
    mock_get_json: MagicMock,
    datacenter_env: None,
) -> None:
    mock_get_json_with_header.return_value = (
        {"values": [], "isLastPage": True},
        "alice",
    )
    mock_get_json.return_value = {
        "size": 2,
        "limit": 25,
        "isLastPage": True,
        "values": [
            {"name": "alice", "slug": "alice"},
            {"name": "alice", "slug": "alice-duplicate"},
        ],
        "start": 0,
    }

    with pytest.raises(
        BitbucketError,
        match="returned multiple matches",
    ):
        datacenter._current_user_slug(load_config())


@patch("magpie_bitbucket.datacenter.get_json_with_header")
def test_datacenter_current_user_slug_requires_authenticated_username(
    mock_get_json_with_header: MagicMock,
    datacenter_env: None,
) -> None:
    mock_get_json_with_header.return_value = (
        {"values": [], "isLastPage": True},
        None,
    )

    with pytest.raises(
        BitbucketError,
        match="did not include the authenticated user in X-AUSERNAME",
    ):
        datacenter._current_user_slug(load_config())


@patch("magpie_bitbucket.datacenter.get_json")
@patch("magpie_bitbucket.datacenter.get_json_with_header")
def test_datacenter_current_user_slug_requires_slug(
    mock_get_json_with_header: MagicMock,
    mock_get_json: MagicMock,
    datacenter_env: None,
) -> None:
    mock_get_json_with_header.return_value = (
        {"values": [], "isLastPage": True},
        "alice",
    )
    mock_get_json.return_value = {
        "size": 1,
        "limit": 25,
        "isLastPage": True,
        "values": [
            {
                "name": "alice",
                "displayName": "Alice",
            }
        ],
        "start": 0,
    }

    with pytest.raises(
        BitbucketError,
        match="authenticated user did not include a user slug",
    ):
        datacenter._current_user_slug(load_config())


@pytest.mark.parametrize(
    "operation",
    [
        datacenter.approve_pull_request,
        datacenter.unapprove_pull_request,
        datacenter.request_pull_request_changes,
        datacenter.remove_pull_request_changes_request,
    ],
)
@patch("magpie_bitbucket.datacenter.write_request")
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_participant_status_lookup_failure_does_not_write(
    mock_build_opener: MagicMock,
    mock_write_request: MagicMock,
    operation: Any,
    datacenter_env: None,
) -> None:
    username_response = make_mock_response(
        {"values": [], "isLastPage": True},
        headers={"X-AUSERNAME": "alice"},
    )
    search_response = make_mock_response(
        {
            "size": 0,
            "limit": 25,
            "isLastPage": True,
            "values": [],
            "start": 0,
        }
    )

    opener = MagicMock()
    opener.open.side_effect = [
        MagicMock(
            __enter__=MagicMock(return_value=username_response),
            __exit__=MagicMock(return_value=None),
        ),
        MagicMock(
            __enter__=MagicMock(return_value=search_response),
            __exit__=MagicMock(return_value=None),
        ),
    ]
    mock_build_opener.return_value = opener

    with pytest.raises(
        BitbucketError,
        match="could not resolve authenticated user",
    ):
        operation(load_config(), "9")

    mock_write_request.assert_not_called()

    requests = [call.args[0] for call in opener.open.call_args_list]

    assert [request.full_url for request in requests] == [
        "https://bitbucket.example.test/rest/api/1.0/users",
        "https://bitbucket.example.test/rest/api/1.0/users?filter=alice",
    ]
    assert [request.get_method() for request in requests] == ["GET", "GET"]


def test_normalize_pull_request_approval_approved() -> None:
    normalized = pull_request_approval(
        "cloud",
        {
            "pull_request_id": "7",
            "participant": {
                "user": {"display_name": "Alice"},
                "approved": True,
            },
        },
        approved=True,
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-approve"
    assert normalized["pull_request_id"] == "7"
    assert normalized["approved"] is True
    assert normalized["participant"]["approved"] is True


def test_normalize_pull_request_approval_unapproved() -> None:
    normalized = pull_request_approval(
        "cloud",
        {
            "pull_request_id": "7",
        },
        approved=False,
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-unapprove"
    assert normalized["pull_request_id"] == "7"
    assert normalized["approved"] is False
    assert normalized["participant"] is None


@patch("magpie_bitbucket.cloud.approve_pull_request")
def test_cli_pr_approve_cloud(
    mock_approve_pull_request: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_approve_pull_request.return_value = {
        "pull_request_id": "7",
        "participant": {
            "user": {"display_name": "Alice"},
            "approved": True,
        },
    }

    exit_code = main(["pr", "approve", "7"])

    assert exit_code == 0
    mock_approve_pull_request.assert_called_once()
    args = mock_approve_pull_request.call_args.args
    assert args[1:] == ("7",)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-approve"
    assert output["approved"] is True


@patch("magpie_bitbucket.cloud.unapprove_pull_request")
def test_cli_pr_unapprove_cloud(
    mock_unapprove_pull_request: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_unapprove_pull_request.return_value = {
        "pull_request_id": "7",
    }

    exit_code = main(["pr", "unapprove", "7"])

    assert exit_code == 0
    mock_unapprove_pull_request.assert_called_once()
    args = mock_unapprove_pull_request.call_args.args
    assert args[1:] == ("7",)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-unapprove"
    assert output["approved"] is False


@pytest.mark.parametrize(
    ("action", "function_name", "approved", "participant_status"),
    [
        ("approve", "approve_pull_request", True, "APPROVED"),
        ("unapprove", "unapprove_pull_request", False, "UNAPPROVED"),
    ],
)
def test_cli_pr_approval_datacenter(
    action: str,
    function_name: str,
    approved: bool,
    participant_status: str,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with patch(f"magpie_bitbucket.datacenter.{function_name}") as mock_operation:
        mock_operation.return_value = {
            "pull_request_id": "9",
            "participant": {
                "user": {
                    "slug": "alice",
                    "displayName": "Alice",
                },
                "role": "REVIEWER",
                "approved": approved,
                "status": participant_status,
            },
        }

        exit_code = main(["pr", action, "9"])

    assert exit_code == 0
    mock_operation.assert_called_once()
    args = mock_operation.call_args.args
    assert args[1:] == ("9",)

    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["operation"] == f"pull-request-{action}"
    assert output["pull_request_id"] == "9"
    assert output["approved"] is approved


def test_write_request_rejects_redirect_for_delete(
    cloud_env: None,
) -> None:
    handler = NoAuthRedirectHandler()
    request = urllib_request(
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/approve"
    )

    with pytest.raises(
        BitbucketError,
        match="refusing to forward credentials",
    ):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://evil.example.test/redirect-target",
        )


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_request_pull_request_changes_posts_without_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "user": {"display_name": "Alice"},
            "role": "PARTICIPANT",
            "approved": False,
            "state": "changes_requested",
        },
    )

    result = cloud.request_pull_request_changes(load_config(), "7")

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/request-changes"
    )
    assert request.get_method() == "POST"
    assert request.data is None
    assert result["pull_request_id"] == "7"
    assert result["participant"]["state"] == "changes_requested"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_remove_pull_request_changes_request_deletes_without_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = b""
    mock_build_opener.return_value.open.return_value = response

    result = cloud.remove_pull_request_changes_request(load_config(), "7")

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/request-changes"
    )
    assert request.get_method() == "DELETE"
    assert request.data is None
    assert result == {"pull_request_id": "7"}


@pytest.mark.parametrize(
    ("operation", "expected_status"),
    [
        (datacenter.request_pull_request_changes, "NEEDS_WORK"),
        (datacenter.remove_pull_request_changes_request, "UNAPPROVED"),
    ],
)
@patch("magpie_bitbucket.datacenter._current_user_slug", return_value="alice")
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_pull_request_change_request_status(
    mock_build_opener: MagicMock,
    mock_current_user_slug: MagicMock,
    operation: Any,
    expected_status: str,
    datacenter_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "user": {
                "slug": "alice",
                "displayName": "Alice",
                "name": "alice",
            },
            "role": "REVIEWER",
            "approved": False,
            "status": expected_status,
        },
    )

    result = operation(load_config(), "9")

    mock_current_user_slug.assert_called_once()

    requests = mock_build_opener.return_value.open.call_args_list
    assert len(requests) == 1

    status_request = requests[0].args[0]
    assert status_request.full_url == (
        "https://bitbucket.example.test/rest/api/1.0/projects/MAGPIE/repos/magpie/"
        "pull-requests/9/participants/alice"
    )
    assert status_request.get_method() == "PUT"
    assert json.loads(status_request.data.decode("utf-8")) == {"status": expected_status}

    assert result["pull_request_id"] == "9"
    assert result["participant"]["status"] == expected_status


@pytest.mark.parametrize(
    ("action", "function_name", "requested", "participant_status"),
    [
        (
            "request-changes",
            "request_pull_request_changes",
            True,
            "NEEDS_WORK",
        ),
        (
            "remove-request-changes",
            "remove_pull_request_changes_request",
            False,
            "UNAPPROVED",
        ),
    ],
)
def test_cli_pr_change_request_datacenter(
    action: str,
    function_name: str,
    requested: bool,
    participant_status: str,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with patch(f"magpie_bitbucket.datacenter.{function_name}") as mock_operation:
        mock_operation.return_value = {
            "pull_request_id": "9",
            "participant": {
                "user": {
                    "slug": "alice",
                    "displayName": "Alice",
                },
                "role": "REVIEWER",
                "approved": False,
                "status": participant_status,
            },
        }

        exit_code = main(["pr", action, "9"])

    assert exit_code == 0
    mock_operation.assert_called_once()
    args = mock_operation.call_args.args
    assert args[1:] == ("9",)

    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "bitbucket-datacenter"
    assert output["operation"] == f"pull-request-{action}"
    assert output["pull_request_id"] == "9"
    assert output["changes_requested"] is requested


def test_normalize_pull_request_change_request_requested() -> None:
    normalized = pull_request_change_request(
        "cloud",
        {
            "pull_request_id": "7",
            "participant": {
                "user": {"display_name": "Alice"},
                "state": "changes_requested",
            },
        },
        requested=True,
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-request-changes"
    assert normalized["pull_request_id"] == "7"
    assert normalized["changes_requested"] is True
    assert normalized["participant"]["state"] == "changes_requested"


def test_normalize_pull_request_change_request_removed() -> None:
    normalized = pull_request_change_request(
        "cloud",
        {
            "pull_request_id": "7",
        },
        requested=False,
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-remove-request-changes"
    assert normalized["pull_request_id"] == "7"
    assert normalized["changes_requested"] is False
    assert normalized["participant"] is None


@patch("magpie_bitbucket.cloud.request_pull_request_changes")
def test_cli_pr_request_changes_cloud(
    mock_request_pull_request_changes: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_request_pull_request_changes.return_value = {
        "pull_request_id": "7",
        "participant": {
            "user": {"display_name": "Alice"},
            "state": "changes_requested",
        },
    }

    exit_code = main(["pr", "request-changes", "7"])

    assert exit_code == 0
    mock_request_pull_request_changes.assert_called_once()
    args = mock_request_pull_request_changes.call_args.args
    assert args[1:] == ("7",)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-request-changes"
    assert output["changes_requested"] is True


@patch("magpie_bitbucket.cloud.remove_pull_request_changes_request")
def test_cli_pr_remove_request_changes_cloud(
    mock_remove_pull_request_changes_request: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_remove_pull_request_changes_request.return_value = {
        "pull_request_id": "7",
    }

    exit_code = main(["pr", "remove-request-changes", "7"])

    assert exit_code == 0
    mock_remove_pull_request_changes_request.assert_called_once()
    args = mock_remove_pull_request_changes_request.call_args.args
    assert args[1:] == ("7",)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-remove-request-changes"
    assert output["changes_requested"] is False


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_decline_pull_request_posts_without_body(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 7,
            "state": "DECLINED",
            "title": "Example PR",
        },
    )

    result = cloud.decline_pull_request(load_config(), "7")

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/decline"
    )
    assert request.get_method() == "POST"
    assert request.data is None
    assert result["pull_request_id"] == "7"
    assert result["pull_request"]["state"] == "DECLINED"


def test_datacenter_decline_pull_request_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Data Center pull request decline writes are not supported",
    ):
        datacenter.decline_pull_request(load_config(), "9")


def test_normalize_declined_pull_request() -> None:
    normalized = declined_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "pull_request": {
                "id": 7,
                "state": "DECLINED",
                "title": "Example PR",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-decline"
    assert normalized["pull_request_id"] == "7"
    assert normalized["pull_request"]["state"] == "DECLINED"


@patch("magpie_bitbucket.cloud.decline_pull_request")
def test_cli_pr_decline_cloud(
    mock_decline_pull_request: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_decline_pull_request.return_value = {
        "pull_request_id": "7",
        "pull_request": {
            "id": 7,
            "state": "DECLINED",
            "title": "Example PR",
        },
    }

    exit_code = main(["pr", "decline", "7"])

    assert exit_code == 0
    mock_decline_pull_request.assert_called_once()
    args = mock_decline_pull_request.call_args.args
    assert args[1:] == ("7",)

    output = json.loads(capsys.readouterr().out)
    assert output["operation"] == "pull-request-decline"
    assert output["pull_request"]["state"] == "DECLINED"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_posts_merge_payload(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        },
        {
            "id": 7,
            "state": "MERGED",
            "title": "Example PR",
        },
    )

    result = cloud.merge_pull_request(
        load_config(),
        "7",
        "merge",
        "abc123d",
    )

    requests = mock_build_opener.return_value.open.call_args_list
    assert len(requests) == 2

    get_request = requests[0].args[0]
    merge_request = requests[1].args[0]

    assert get_request.get_method() == "GET"
    assert merge_request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/merge"
    )
    assert merge_request.get_method() == "POST"
    assert json.loads(merge_request.data.decode("utf-8")) == {
        "type": "pullrequest",
        "merge_strategy": "merge_commit",
    }

    assert result["pull_request_id"] == "7"
    assert result["source_commit"] == "abc123def456"
    assert result["result"]["state"] == "MERGED"


def test_datacenter_merge_pull_request_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Data Center pull request merge writes are not supported",
    ):
        datacenter.merge_pull_request(load_config(), "9", "merge", "abc123")


def test_normalize_merged_pull_request_completed() -> None:
    normalized = merged_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "strategy": "squash",
            "result": {
                "id": 7,
                "state": "MERGED",
                "merge_commit": {
                    "hash": "abc123def456",
                },
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-merge"
    assert normalized["pull_request_id"] == "7"
    assert normalized["merge_status"] == "merged"
    assert normalized["strategy"] == "squash"
    assert normalized["landed_ref"] == "abc123def456"
    assert normalized["result"]["state"] == "MERGED"


def test_normalize_merged_pull_request_queued() -> None:
    normalized = merged_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "result": {
                "task_status": "PENDING",
                "task_id": "merge-123",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["operation"] == "pull-request-merge"
    assert normalized["pull_request_id"] == "7"
    assert normalized["merge_status"] == "submitted"
    assert normalized["task_status"] == "PENDING"
    assert normalized["landed_ref"] is None
    assert normalized["result"]["task_id"] == "merge-123"


def test_normalize_merged_pull_request_failed_task() -> None:
    normalized = merged_pull_request(
        "cloud",
        {"pull_request_id": "7", "http_status": 200, "result": {"task_status": "FAILED"}},
    )

    assert normalized["merge_status"] == "failed"
    assert normalized["task_status"] == "FAILED"


def test_normalize_merged_pull_request_submitted_when_state_unknown() -> None:
    normalized = merged_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "result": {
                "id": 7,
                "state": "OPEN",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["merge_status"] == "submitted"


@patch("magpie_bitbucket.cloud.merge_pull_request")
def test_cli_pr_merge_cloud(
    mock_merge_pull_request: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_merge_pull_request.return_value = {
        "pull_request_id": "7",
        "strategy": "squash",
        "result": {
            "id": 7,
            "state": "MERGED",
        },
    }

    exit_code = main(
        [
            "pr",
            "merge",
            "7",
            "--strategy",
            "squash",
            "--expected-source-commit",
            "abc123d",
        ]
    )

    assert exit_code == 0
    mock_merge_pull_request.assert_called_once()

    args = mock_merge_pull_request.call_args.args
    assert args[1:] == ("7", "squash", "abc123d")

    output = json.loads(capsys.readouterr().out)

    assert output["operation"] == "pull-request-merge"
    assert output["merge_status"] == "merged"


@pytest.mark.parametrize(
    ("strategy", "bitbucket_strategy"),
    [
        ("merge", "merge_commit"),
        ("squash", "squash"),
        ("rebase", "rebase_fast_forward"),
    ],
)
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_maps_strategy(
    mock_build_opener: MagicMock,
    cloud_env: None,
    strategy: str,
    bitbucket_strategy: str,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        },
        {
            "id": 7,
            "state": "MERGED",
            "merge_commit": {"hash": "abc123"},
        },
    )

    result = cloud.merge_pull_request(
        load_config(),
        "7",
        strategy,
        "abc123d",
    )

    merge_request = mock_build_opener.return_value.open.call_args_list[1].args[0]

    assert json.loads(merge_request.data.decode("utf-8")) == {
        "type": "pullrequest",
        "merge_strategy": bitbucket_strategy,
    }
    assert result["strategy"] == strategy


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_accepts_empty_202_with_location(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    task_url = (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/merge/task-status/task-123"
    )

    pull_request_response = make_mock_response(
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        }
    )

    merge_response = MagicMock()
    merge_response.status = 202
    merge_response.read.return_value = b""
    merge_response.headers.get.side_effect = lambda name: task_url if name == "Location" else None

    opener = MagicMock()
    opener.open.side_effect = [
        MagicMock(
            __enter__=MagicMock(return_value=pull_request_response),
            __exit__=MagicMock(return_value=None),
        ),
        MagicMock(
            __enter__=MagicMock(return_value=merge_response),
            __exit__=MagicMock(return_value=None),
        ),
    ]
    mock_build_opener.return_value = opener

    result = cloud.merge_pull_request(
        load_config(),
        "7",
        "squash",
        "abc123d",
    )

    assert opener.open.call_count == 2
    assert result["http_status"] == 202
    assert result["source_commit"] == "abc123def456"
    assert result["task_url"] == task_url
    assert result["result"] is None

    normalized = merged_pull_request("cloud", result)

    assert normalized["merge_status"] == "submitted"
    assert normalized["landed_ref"] is None
    assert normalized["http_status"] == 202
    assert normalized["task_url"] == task_url


def test_normalize_merged_pull_request_completed_async_task() -> None:
    normalized = merged_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "strategy": "squash",
            "http_status": 202,
            "task_url": (
                "https://api.bitbucket.org/2.0/repositories/apache/magpie/"
                "pullrequests/7/merge/task-status/task-123"
            ),
            "result": {
                "task_status": "SUCCESS",
                "merge_result": {
                    "id": 7,
                    "state": "MERGED",
                    "merge_commit": {
                        "hash": "abc123def456",
                    },
                },
            },
        },
    )

    assert normalized["merge_status"] == "merged"
    assert normalized["landed_ref"] == "abc123def456"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_rejects_changed_source_commit_before_post(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "newcommit987654",
                },
            },
        },
    )

    with pytest.raises(
        BitbucketError,
        match="source commit changed",
    ):
        cloud.merge_pull_request(
            load_config(),
            "7",
            "merge",
            "abc123d",
        )

    opener = mock_build_opener.return_value

    assert opener.open.call_count == 1
    request = opener.open.call_args.args[0]
    assert request.get_method() == "GET"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_accepts_source_commit_prefix(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        },
        {
            "id": 7,
            "state": "MERGED",
            "merge_commit": {
                "hash": "merged123",
            },
        },
    )

    result = cloud.merge_pull_request(
        load_config(),
        "7",
        "merge",
        "abc123d",
    )

    assert result["source_commit"] == "abc123def456"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_http_409_returns_nonzero_cli_exit(
    mock_build_opener: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pull_request_response = make_mock_response(
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        }
    )

    merge_url = "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/merge"
    error = urllib.error.HTTPError(
        merge_url,
        409,
        "Conflict",
        Message(),
        io.BytesIO(b'{"error":{"message":"Pull request cannot be merged"}}'),
    )

    opener = MagicMock()
    opener.open.side_effect = [
        MagicMock(
            __enter__=MagicMock(return_value=pull_request_response),
            __exit__=MagicMock(return_value=None),
        ),
        error,
    ]
    mock_build_opener.return_value = opener

    exit_code = package_main(
        [
            "pr",
            "merge",
            "7",
            "--strategy",
            "merge",
            "--expected-source-commit",
            "abc123d",
        ]
    )

    assert exit_code == 1
    assert opener.open.call_count == 2

    stderr = capsys.readouterr().err
    assert "HTTP 409" in stderr
    assert "Pull request cannot be merged" in stderr


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_empty_non_202_response_fails(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    pull_request_response = make_mock_response(
        {
            "id": 7,
            "source": {
                "commit": {
                    "hash": "abc123def456",
                },
            },
        }
    )

    merge_response = MagicMock()
    merge_response.status = 200
    merge_response.read.return_value = b""
    merge_response.headers.get.return_value = None

    opener = MagicMock()
    opener.open.side_effect = [
        MagicMock(
            __enter__=MagicMock(return_value=pull_request_response),
            __exit__=MagicMock(return_value=None),
        ),
        MagicMock(
            __enter__=MagicMock(return_value=merge_response),
            __exit__=MagicMock(return_value=None),
        ),
    ]
    mock_build_opener.return_value = opener

    with pytest.raises(
        BitbucketError,
        match="merge response did not contain result data",
    ):
        cloud.merge_pull_request(
            load_config(),
            "7",
            "merge",
            "abc123d",
        )


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_merge_rejects_missing_strategy_before_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "pr",
                "merge",
                "7",
                "--expected-source-commit",
                "abc123d",
            ]
        )

    assert exc.value.code == 2
    mock_build_opener.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_merge_rejects_invalid_strategy_before_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "pr",
                "merge",
                "7",
                "--strategy",
                "octopus",
                "--expected-source-commit",
                "abc123d",
            ]
        )

    assert exc.value.code == 2
    mock_build_opener.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_merge_datacenter_fails_without_request(
    mock_build_opener: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = package_main(
        [
            "pr",
            "merge",
            "9",
            "--strategy",
            "merge",
            "--expected-source-commit",
            "abc123d",
        ]
    )

    assert exit_code == 1
    mock_build_opener.assert_not_called()

    stderr = capsys.readouterr().err
    assert "Data Center pull request merge writes are not supported" in stderr


@pytest.mark.parametrize(
    "expected", ["a", "abc123", "abc12345z", " ", "0123456789abcdef0123456789abcdef012345678"]
)
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_rejects_weak_source_commit_pin_before_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
    expected: str,
) -> None:
    with pytest.raises(BitbucketError, match="7 to 40 hexadecimal characters"):
        cloud.merge_pull_request(load_config(), "7", "merge", expected)

    mock_build_opener.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_requires_a_source_commit_hash(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(mock_build_opener, {"id": 7, "source": {"branch": {"name": "feature"}}})

    with pytest.raises(BitbucketError, match="did not contain a source commit hash"):
        cloud.merge_pull_request(load_config(), "7", "merge", "abc123d")

    opener = mock_build_opener.return_value
    assert opener.open.call_count == 1
    assert opener.open.call_args.args[0].get_method() == "GET"


@pytest.mark.parametrize(
    "cause",
    [TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))],
)
def test_cloud_merge_pull_request_timeout_says_outcome_unknown(cloud_env: None, cause: Exception) -> None:
    timeout = BitbucketError("Timed out while connecting to Bitbucket after 30s")
    timeout.__cause__ = cause
    with (
        patch(
            "magpie_bitbucket.cloud.get_pull_request",
            return_value={"source": {"commit": {"hash": "abc123def456"}}},
        ),
        patch("magpie_bitbucket.cloud.write_request_with_metadata", side_effect=timeout),
        pytest.raises(BitbucketError, match="may still have been submitted") as exc,
    ):
        cloud.merge_pull_request(load_config(), "7", "squash", "abc123d")

    assert "pr get 7" in str(exc.value)


def test_cloud_merge_pull_request_other_errors_pass_through(cloud_env: None) -> None:
    conflict = BitbucketError("Bitbucket request failed with HTTP 409: conflict")
    with (
        patch(
            "magpie_bitbucket.cloud.get_pull_request",
            return_value={"source": {"commit": {"hash": "abc123def456"}}},
        ),
        patch("magpie_bitbucket.cloud.write_request_with_metadata", side_effect=conflict),
        pytest.raises(BitbucketError, match="HTTP 409"),
    ):
        cloud.merge_pull_request(load_config(), "7", "merge", "abc123d")


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_merge_pull_request_reports_backend_strategy(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {"id": 7, "source": {"commit": {"hash": "abc123def456"}}},
        {"state": "MERGED", "merge_commit": {"hash": "merged123"}},
    )

    result = cloud.merge_pull_request(load_config(), "7", "rebase", "abc123d")

    assert (result["strategy"], result["backend_strategy"]) == ("rebase", "rebase_fast_forward")
    assert merged_pull_request("cloud", result)["backend_strategy"] == "rebase_fast_forward"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_get_pull_request_merge_task_status_pending(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "task_status": "PENDING",
            "links": {
                "self": {
                    "href": (
                        "https://api.bitbucket.org/2.0/repositories/apache/magpie/"
                        "pullrequests/7/merge/task-status/task-123"
                    ),
                },
            },
        },
    )

    result = cloud.get_pull_request_merge_task_status(
        load_config(),
        "7",
        "task-123",
    )

    request = mock_build_opener.return_value.open.call_args.args[0]

    assert request.get_method() == "GET"
    assert request.full_url == (
        "https://api.bitbucket.org/2.0/repositories/apache/magpie/pullrequests/7/merge/task-status/task-123"
    )
    assert result["pull_request_id"] == "7"
    assert result["task_id"] == "task-123"
    assert result["result"]["task_status"] == "PENDING"

    normalized = merged_pull_request("cloud", result)

    assert normalized["merge_status"] == "submitted"
    assert normalized["task_status"] == "PENDING"
    assert normalized["landed_ref"] is None


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_get_pull_request_merge_task_status_success(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    mock_opener(
        mock_build_opener,
        {
            "task_status": "SUCCESS",
            "merge_result": {
                "id": 7,
                "state": "MERGED",
                "merge_commit": {
                    "hash": "abc123def456",
                },
            },
        },
    )

    result = cloud.get_pull_request_merge_task_status(
        load_config(),
        "7",
        "task-123",
    )

    normalized = merged_pull_request("cloud", result)

    assert normalized["merge_status"] == "merged"
    assert normalized["task_status"] == "SUCCESS"
    assert normalized["landed_ref"] == "abc123def456"


@pytest.mark.parametrize("task_status", ["FAILED", "ERROR"])
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_get_pull_request_merge_task_status_failed(
    mock_build_opener: MagicMock,
    cloud_env: None,
    task_status: str,
) -> None:
    mock_opener(mock_build_opener, {"task_status": task_status})

    result = cloud.get_pull_request_merge_task_status(
        load_config(),
        "7",
        "task-123",
    )

    normalized = merged_pull_request("cloud", result)

    assert normalized["merge_status"] == "failed"
    assert normalized["task_status"] == task_status
    assert normalized["landed_ref"] is None


def test_datacenter_get_pull_request_merge_task_status_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="merge task-status reads are not supported",
    ):
        datacenter.get_pull_request_merge_task_status(
            load_config(),
            "9",
            "task-123",
        )


@patch("magpie_bitbucket.cloud.get_pull_request_merge_task_status")
def test_cli_pr_merge_task_status_cloud(
    mock_get_merge_task_status: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_merge_task_status.return_value = {
        "pull_request_id": "7",
        "task_id": "task-123",
        "task_url": (
            "https://api.bitbucket.org/2.0/repositories/apache/magpie/"
            "pullrequests/7/merge/task-status/task-123"
        ),
        "result": {
            "task_status": "SUCCESS",
            "merge_result": {
                "id": 7,
                "state": "MERGED",
                "merge_commit": {
                    "hash": "abc123def456",
                },
            },
        },
    }

    exit_code = main(
        [
            "pr",
            "merge-task-status",
            "7",
            "task-123",
        ]
    )

    assert exit_code == 0
    mock_get_merge_task_status.assert_called_once()

    args = mock_get_merge_task_status.call_args.args
    assert args[1:] == ("7", "task-123")

    output = json.loads(capsys.readouterr().out)

    assert output["operation"] == "pull-request-merge-task-status"
    assert output["merge_status"] == "merged"
    assert output["task_status"] == "SUCCESS"
    assert output["landed_ref"] == "abc123def456"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_merge_task_status_datacenter_fails_without_request(
    mock_build_opener: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = package_main(
        [
            "pr",
            "merge-task-status",
            "9",
            "task-123",
        ]
    )

    assert exit_code == 1
    mock_build_opener.assert_not_called()

    stderr = capsys.readouterr().err
    assert "merge task-status reads are not supported" in stderr


def test_cloud_post_pull_request_review_comment_only(
    cloud_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            return_value={
                "pull_request_id": "7",
                "comment": {
                    "id": 601,
                    "content": {"raw": "Review body."},
                    "deleted": False,
                },
            },
        ) as mock_comment,
        patch("magpie_bitbucket.cloud.approve_pull_request") as mock_approve,
        patch("magpie_bitbucket.cloud.request_pull_request_changes") as mock_request_changes,
    ):
        result = cloud.post_pull_request_review(
            load_config(),
            "7",
            "comment",
            "Review body.",
        )

    mock_comment.assert_called_once_with(
        load_config(),
        "7",
        "Review body.",
    )
    mock_approve.assert_not_called()
    mock_request_changes.assert_not_called()

    assert result["verdict"] == "comment"
    assert result["comment"]["id"] == 601
    assert result["participant"] is None


def test_cloud_post_pull_request_review_approve_posts_body_before_verdict(
    cloud_env: None,
) -> None:
    order: list[str] = []

    def create_comment(*args: Any) -> dict[str, Any]:
        order.append("comment")
        return {
            "pull_request_id": "7",
            "comment": {
                "id": 601,
                "content": {"raw": "LGTM."},
                "deleted": False,
            },
        }

    def approve(*args: Any) -> dict[str, Any]:
        order.append("approve")
        return {
            "pull_request_id": "7",
            "participant": {
                "approved": True,
                "state": "approved",
            },
        }

    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            side_effect=create_comment,
        ),
        patch(
            "magpie_bitbucket.cloud.approve_pull_request",
            side_effect=approve,
        ),
    ):
        result = cloud.post_pull_request_review(
            load_config(),
            "7",
            "approve",
            "LGTM.",
        )

    assert order == ["comment", "approve"]
    assert result["verdict"] == "approve"
    assert result["participant"]["approved"] is True


def test_cloud_post_pull_request_review_request_changes(
    cloud_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            return_value={
                "pull_request_id": "7",
                "comment": {
                    "id": 601,
                    "content": {"raw": "Please fix this."},
                    "deleted": False,
                },
            },
        ),
        patch(
            "magpie_bitbucket.cloud.request_pull_request_changes",
            return_value={
                "pull_request_id": "7",
                "participant": {
                    "approved": False,
                    "state": "changes_requested",
                },
            },
        ) as mock_request_changes,
    ):
        result = cloud.post_pull_request_review(
            load_config(),
            "7",
            "request-changes",
            "Please fix this.",
        )

    mock_request_changes.assert_called_once()
    assert result["verdict"] == "request-changes"
    assert result["participant"]["state"] == "changes_requested"


def test_cloud_post_pull_request_review_rejects_invalid_verdict_before_write(
    cloud_env: None,
) -> None:
    with (
        patch("magpie_bitbucket.cloud.create_pull_request_comment") as mock_comment,
        patch("magpie_bitbucket.cloud.approve_pull_request") as mock_approve,
    ):
        with pytest.raises(
            BitbucketError,
            match="Unsupported pull request review verdict",
        ):
            cloud.post_pull_request_review(
                load_config(),
                "7",
                "dismiss",
                "Review body.",
            )

    mock_comment.assert_not_called()
    mock_approve.assert_not_called()


def test_cloud_post_pull_request_review_reports_partial_failure(
    cloud_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            return_value={
                "pull_request_id": "7",
                "comment": {
                    "id": 601,
                    "content": {"raw": "LGTM."},
                    "deleted": False,
                },
            },
        ),
        patch(
            "magpie_bitbucket.cloud.approve_pull_request",
            side_effect=BitbucketError("approve failed"),
        ),
        pytest.raises(
            BitbucketError,
            match="review body was posted",
        ) as exc,
    ):
        cloud.post_pull_request_review(
            load_config(),
            "7",
            "approve",
            "LGTM.",
        )

    assert "before retrying" in str(exc.value)


def test_datacenter_post_pull_request_review_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Data Center pull request post-review writes are not supported",
    ):
        datacenter.post_pull_request_review(
            load_config(),
            "9",
            "approve",
            "LGTM.",
        )


def test_normalize_posted_pull_request_review() -> None:
    normalized = posted_pull_request_review(
        "cloud",
        {
            "pull_request_id": "7",
            "verdict": "approve",
            "comment": {
                "id": 601,
                "content": {"raw": "LGTM."},
                "user": {"display_name": "Alice"},
                "deleted": False,
            },
            "participant": {
                "approved": True,
                "state": "approved",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-review"
    assert normalized["pull_request_id"] == "7"
    assert normalized["verdict"] == "approve"
    assert normalized["comment"]["body"] == "LGTM."
    assert normalized["participant"]["approved"] is True


@patch("magpie_bitbucket.cloud.post_pull_request_review")
def test_cli_pr_review_cloud(
    mock_post_review: MagicMock,
    cloud_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body_file = tmp_path / "review.md"
    body_file.write_text("LGTM.", encoding="utf-8")

    mock_post_review.return_value = {
        "pull_request_id": "7",
        "verdict": "approve",
        "comment": {
            "id": 601,
            "content": {"raw": "LGTM."},
            "user": {"display_name": "Alice"},
            "deleted": False,
        },
        "participant": {
            "approved": True,
            "state": "approved",
        },
    }

    exit_code = main(
        [
            "pr",
            "review",
            "7",
            "--verdict",
            "approve",
            "--body-file",
            str(body_file),
        ]
    )

    assert exit_code == 0

    mock_post_review.assert_called_once_with(
        load_config(),
        "7",
        "approve",
        "LGTM.",
    )

    output = json.loads(capsys.readouterr().out)

    assert output["ok"] is True
    assert output["operation"] == "pull-request-review"
    assert output["verdict"] == "approve"
    assert output["comment"]["body"] == "LGTM."
    assert output["participant"]["approved"] is True


@patch("magpie_bitbucket.cloud.post_pull_request_review")
def test_cli_pr_review_rejects_empty_body_before_write(
    mock_post_review: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    body_file = tmp_path / "empty-review.md"
    body_file.write_text("   ", encoding="utf-8")

    with pytest.raises(
        BitbucketError,
        match="Comment body file must not be empty",
    ):
        main(
            [
                "pr",
                "review",
                "7",
                "--verdict",
                "approve",
                "--body-file",
                str(body_file),
            ]
        )

    mock_post_review.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_review_datacenter_fails_without_request(
    mock_build_opener: MagicMock,
    datacenter_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body_file = tmp_path / "review.md"
    body_file.write_text("LGTM.", encoding="utf-8")

    exit_code = package_main(
        [
            "pr",
            "review",
            "9",
            "--verdict",
            "approve",
            "--body-file",
            str(body_file),
        ]
    )

    assert exit_code == 1
    mock_build_opener.assert_not_called()

    stderr = capsys.readouterr().err
    assert "post-review writes are not supported" in stderr


@patch("magpie_bitbucket.cloud.post_pull_request_review")
def test_cli_pr_review_rejects_invalid_verdict_before_write(
    mock_post_review: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    body_file = tmp_path / "review.md"
    body_file.write_text("Review body.", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        main(
            [
                "pr",
                "review",
                "7",
                "--verdict",
                "dismiss",
                "--body-file",
                str(body_file),
            ]
        )

    assert exc.value.code == 2
    mock_post_review.assert_not_called()


def test_cloud_reject_pull_request_posts_reason_before_decline(
    cloud_env: None,
) -> None:
    order: list[str] = []

    def create_comment(*args: Any) -> dict[str, Any]:
        order.append("comment")
        return {
            "pull_request_id": "7",
            "comment": {
                "id": 601,
                "content": {"raw": "Superseded by #8."},
                "deleted": False,
            },
        }

    def decline(*args: Any) -> dict[str, Any]:
        order.append("decline")
        return {
            "pull_request_id": "7",
            "pull_request": {
                "id": 7,
                "state": "DECLINED",
                "title": "Example PR",
            },
        }

    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            side_effect=create_comment,
        ),
        patch(
            "magpie_bitbucket.cloud.decline_pull_request",
            side_effect=decline,
        ),
    ):
        result = cloud.reject_pull_request(
            load_config(),
            "7",
            "Superseded by #8.",
        )

    assert order == ["comment", "decline"]
    assert result["pull_request_id"] == "7"
    assert result["reason"] == "Superseded by #8."
    assert result["comment"]["id"] == 601
    assert result["pull_request"]["state"] == "DECLINED"


def test_cloud_reject_pull_request_rejects_empty_reason_before_write(
    cloud_env: None,
) -> None:
    with (
        patch("magpie_bitbucket.cloud.create_pull_request_comment") as mock_comment,
        patch("magpie_bitbucket.cloud.decline_pull_request") as mock_decline,
    ):
        with pytest.raises(
            BitbucketError,
            match="rejection reason must not be empty",
        ):
            cloud.reject_pull_request(
                load_config(),
                "7",
                "   ",
            )

    mock_comment.assert_not_called()
    mock_decline.assert_not_called()


def test_cloud_reject_pull_request_reports_partial_failure(
    cloud_env: None,
) -> None:
    with (
        patch(
            "magpie_bitbucket.cloud.create_pull_request_comment",
            return_value={
                "pull_request_id": "7",
                "comment": {
                    "id": 601,
                    "content": {"raw": "Out of scope."},
                    "deleted": False,
                },
            },
        ),
        patch(
            "magpie_bitbucket.cloud.decline_pull_request",
            side_effect=BitbucketError("decline failed"),
        ),
        pytest.raises(
            BitbucketError,
            match="rejection reason was posted",
        ) as exc,
    ):
        cloud.reject_pull_request(
            load_config(),
            "7",
            "Out of scope.",
        )

    assert "before retrying" in str(exc.value)
    assert "pr discussion 7" in str(exc.value)
    assert "pr get 7" in str(exc.value)


def test_datacenter_reject_pull_request_unsupported(
    datacenter_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="Data Center pull request reject writes are not supported",
    ):
        datacenter.reject_pull_request(
            load_config(),
            "9",
            "Out of scope.",
        )


def test_normalize_rejected_pull_request() -> None:
    normalized = rejected_pull_request(
        "cloud",
        {
            "pull_request_id": "7",
            "reason": "Superseded by #8.",
            "comment": {
                "id": 601,
                "content": {"raw": "Superseded by #8."},
                "user": {"display_name": "Alice"},
                "deleted": False,
            },
            "pull_request": {
                "id": 7,
                "state": "DECLINED",
                "title": "Example PR",
            },
        },
    )

    assert normalized["ok"] is True
    assert normalized["backend"] == "bitbucket-cloud"
    assert normalized["operation"] == "pull-request-reject"
    assert normalized["pull_request_id"] == "7"
    assert normalized["reason"] == "Superseded by #8."
    assert normalized["comment"]["body"] == "Superseded by #8."
    assert normalized["pull_request"]["state"] == "DECLINED"


@patch("magpie_bitbucket.cloud.reject_pull_request")
def test_cli_pr_reject_cloud(
    mock_reject_pull_request: MagicMock,
    cloud_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reason_file = tmp_path / "reason.md"
    reason_file.write_text("Superseded by #8.", encoding="utf-8")

    mock_reject_pull_request.return_value = {
        "pull_request_id": "7",
        "reason": "Superseded by #8.",
        "comment": {
            "id": 601,
            "content": {"raw": "Superseded by #8."},
            "user": {"display_name": "Alice"},
            "deleted": False,
        },
        "pull_request": {
            "id": 7,
            "state": "DECLINED",
            "title": "Example PR",
        },
    }

    exit_code = main(
        [
            "pr",
            "reject",
            "7",
            "--reason-file",
            str(reason_file),
        ]
    )

    assert exit_code == 0

    mock_reject_pull_request.assert_called_once_with(
        load_config(),
        "7",
        "Superseded by #8.",
    )

    output = json.loads(capsys.readouterr().out)

    assert output["ok"] is True
    assert output["operation"] == "pull-request-reject"
    assert output["reason"] == "Superseded by #8."
    assert output["comment"]["body"] == "Superseded by #8."
    assert output["pull_request"]["state"] == "DECLINED"


@patch("magpie_bitbucket.cloud.reject_pull_request")
def test_cli_pr_reject_rejects_empty_reason_before_write(
    mock_reject_pull_request: MagicMock,
    cloud_env: None,
    tmp_path: Path,
) -> None:
    reason_file = tmp_path / "empty-reason.md"
    reason_file.write_text("   ", encoding="utf-8")

    with pytest.raises(
        BitbucketError,
        match="Comment body file must not be empty",
    ):
        main(
            [
                "pr",
                "reject",
                "7",
                "--reason-file",
                str(reason_file),
            ]
        )

    mock_reject_pull_request.assert_not_called()


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_reject_datacenter_fails_without_request(
    mock_build_opener: MagicMock,
    datacenter_env: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reason_file = tmp_path / "reason.md"
    reason_file.write_text("Out of scope.", encoding="utf-8")

    exit_code = package_main(
        [
            "pr",
            "reject",
            "9",
            "--reason-file",
            str(reason_file),
        ]
    )

    assert exit_code == 1
    mock_build_opener.assert_not_called()

    stderr = capsys.readouterr().err
    assert "reject writes are not supported" in stderr


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_get_pull_request_jira_issues(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    expected_url = (
        "https://bitbucket.example.test/rest/jira/latest/projects/MAGPIE/repos/magpie/pull-requests/7/issues"
    )

    response = make_mock_text_response(
        json.dumps(
            [
                {"key": "MAGPIE-101"},
                {"key": "MAGPIE-102"},
            ]
        ),
        content_type="application/json",
        url=expected_url,
    )

    opener = MagicMock()
    opener.open.return_value = MagicMock(
        __enter__=MagicMock(return_value=response),
        __exit__=MagicMock(return_value=None),
    )
    mock_build_opener.return_value = opener

    result = datacenter.get_pull_request_jira_issues(
        load_config(),
        "7",
    )

    request = opener.open.call_args.args[0]

    assert request.get_method() == "GET"
    assert request.full_url == expected_url
    assert request.get_header("Accept") == "application/json"

    assert result == {
        "pull_request_id": "7",
        "values": [
            {"key": "MAGPIE-101"},
            {"key": "MAGPIE-102"},
        ],
    }


def _jira_issues_with_body(mock_build_opener: MagicMock, body: str) -> dict[str, Any]:
    response = make_mock_text_response(body, content_type="application/json")
    opener = MagicMock()
    opener.open.return_value = MagicMock(
        __enter__=MagicMock(return_value=response),
        __exit__=MagicMock(return_value=None),
    )
    mock_build_opener.return_value = opener
    return datacenter.get_pull_request_jira_issues(load_config(), "7")


@pytest.mark.parametrize(
    ("body", "match"),
    [
        ("<html><body>Log in</body></html>", "Failed to parse Jira integration JSON"),
        ('{"key": "MAGPIE-101"}', "Expected JSON array"),
    ],
)
@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_get_pull_request_jira_issues_fails_closed_on_unexpected_body(
    mock_build_opener: MagicMock,
    datacenter_env: None,
    body: str,
    match: str,
) -> None:
    with pytest.raises(BitbucketError, match=match):
        _jira_issues_with_body(mock_build_opener, body)


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_datacenter_get_pull_request_jira_issues_drops_non_object_items(
    mock_build_opener: MagicMock,
    datacenter_env: None,
) -> None:
    result = _jira_issues_with_body(mock_build_opener, json.dumps([{"key": "MAGPIE-101"}, "junk", 3, None]))

    assert result["values"] == [{"key": "MAGPIE-101"}]


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cloud_get_pull_request_jira_issues_fails_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
) -> None:
    with pytest.raises(
        BitbucketError,
        match="supported only for Data Center",
    ):
        cloud.get_pull_request_jira_issues(
            load_config(),
            "7",
        )

    mock_build_opener.assert_not_called()


def test_normalize_pull_request_jira_issues() -> None:
    from magpie_bitbucket.normalize import pull_request_jira_issues

    normalized = pull_request_jira_issues(
        "datacenter",
        {
            "pull_request_id": "7",
            "values": [
                {"key": " magpie-101 "},
                {"key": "MAGPIE-102"},
                {"key": "MAGPIE-101"},
                {"key": " magpie-102 "},
                {"issueKey": "MAGPIE-999"},
                {},
            ],
        },
    )

    assert normalized["backend"] == "bitbucket-datacenter"
    assert normalized["coverage"] == "partial-read-only"
    assert normalized["pull_request_id"] == "7"
    assert normalized["jira_issue_keys"] == [
        "MAGPIE-101",
        "MAGPIE-102",
    ]
    assert normalized["handoff_tool"] == "tools/jira"


@patch("magpie_bitbucket.datacenter.get_pull_request_jira_issues")
def test_cli_pr_jira_issues_datacenter(
    mock_get_jira_issues: MagicMock,
    datacenter_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get_jira_issues.return_value = {
        "pull_request_id": "7",
        "values": [
            {"key": "MAGPIE-101"},
            {"key": "MAGPIE-102"},
        ],
    }

    exit_code = main(
        [
            "pr",
            "jira-issues",
            "7",
        ]
    )

    assert exit_code == 0

    mock_get_jira_issues.assert_called_once_with(
        load_config(),
        "7",
    )

    output = json.loads(capsys.readouterr().out)

    assert output["backend"] == "bitbucket-datacenter"
    assert output["pull_request_id"] == "7"
    assert output["jira_issue_keys"] == [
        "MAGPIE-101",
        "MAGPIE-102",
    ]
    assert output["handoff_tool"] == "tools/jira"


@patch("magpie_bitbucket.client.urllib.request.build_opener")
def test_cli_pr_jira_issues_cloud_fails_without_request(
    mock_build_opener: MagicMock,
    cloud_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = package_main(
        [
            "pr",
            "jira-issues",
            "7",
        ]
    )

    assert exit_code == 1
    mock_build_opener.assert_not_called()

    stderr = capsys.readouterr().err
    assert "supported only for Data Center" in stderr
    assert "tools/jira" in stderr
