# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""Tests for the `jira-bridge` read subcommands, run against a local mock Jira."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests._mock_jira import TOKEN, MockJira
from tests.conftest import BridgeRunner


def test_search_shapes_issues_and_encodes_jql(
    jira: MockJira, bridge: BridgeRunner
) -> None:
    jira.on(
        "GET /rest/api/2/search",
        200,
        {
            "total": 7,
            "issues": [
                {
                    "key": "FOO-1",
                    "fields": {
                        "summary": "Broken thing",
                        "status": {"name": "Open"},
                        "resolution": None,
                        "components": [{"name": "core"}],
                        "fixVersions": [],
                        "priority": {"name": "Major"},
                    },
                }
            ],
        },
    )
    result = bridge(
        "search", "project = FOO AND status = Open", "--limit", "5", token=""
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert (out["total"], out["returned"]) == (7, 1)
    issue = out["issues"][0]
    assert issue["title"] == "Broken thing"
    assert issue["status"] == "Open"
    assert issue["resolution"] is None
    assert issue["components"] == ["core"]
    assert issue["priority"] == "Major"
    assert issue["url"] == f"{jira.url}/browse/FOO-1"
    request = jira.requests[-1]
    query = parse_qs(urlparse(request["path"]).query)
    assert query["jql"] == ["project = FOO AND status = Open"]
    assert query["maxResults"] == ["5"]
    assert "Authorization" not in request["headers"]


def test_search_requires_jql(bridge: BridgeRunner) -> None:
    result = bridge("search")
    assert result.returncode == 2
    assert "JQL" in result.stderr


def test_search_rejects_non_integer_limit(bridge: BridgeRunner) -> None:
    result = bridge("search", "project = FOO", "--limit", "many")
    assert result.returncode == 2
    assert "--limit" in result.stderr


def test_issue_includes_comments(jira: MockJira, bridge: BridgeRunner) -> None:
    jira.on(
        "GET /rest/api/2/issue/FOO-9",
        200,
        {
            "key": "FOO-9",
            "fields": {
                "summary": "s",
                "reporter": {"displayName": "Reporter"},
                "assignee": None,
                "comment": {
                    "comments": [
                        {"author": {"displayName": "A"}, "body": "hi", "created": "t"}
                    ]
                },
            },
        },
    )
    result = bridge("issue", "FOO-9")
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["reporter"] == "Reporter"
    assert out["assignee"] is None
    assert out["comments"] == [{"author": "A", "body": "hi", "created": "t"}]
    assert parse_qs(urlparse(jira.requests[-1]["path"]).query)["fields"] == ["*all"]


def test_projects(jira: MockJira, bridge: BridgeRunner) -> None:
    jira.on(
        "GET /rest/api/2/project",
        200,
        [{"key": "FOO", "name": "Foo", "id": "1", "extra": 2}],
    )
    result = bridge("projects")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "count": 1,
        "projects": [{"key": "FOO", "name": "Foo", "id": "1"}],
    }


def test_projects_reads_token_from_isolated_home(
    jira: MockJira, bridge: BridgeRunner, tmp_path: Path
) -> None:
    token_file = tmp_path / ".config" / "apache-magpie" / "jira-token"
    token_file.parent.mkdir(parents=True)
    token_file.write_text(f"token={TOKEN}\nhost=127.0.0.1\n")
    jira.on("GET /rest/api/2/project", 200, [])

    result = bridge("projects", token="", token_host="")
    assert result.returncode == 0, result.stderr
    assert jira.requests[-1]["headers"]["Authorization"] == f"Basic {TOKEN}"


def test_http_error_exits_3(jira: MockJira, bridge: BridgeRunner) -> None:
    jira.on("GET /rest/api/2/issue/FOO-404", 404, {"errorMessages": ["nope"]})
    result = bridge("issue", "FOO-404")
    assert result.returncode == 3
    assert "HTTP 404" in result.stderr
    assert "nope" in result.stderr


def test_missing_tracker_url_exits_2(jira: MockJira, bridge: BridgeRunner) -> None:
    result = bridge("projects", env_extra={"ISSUE_TRACKER_URL": ""})
    assert result.returncode == 2
    assert "ISSUE_TRACKER_URL" in result.stderr
    assert jira.requests == []
