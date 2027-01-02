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

import json
import urllib.request

import pytest

from magpie_gitlab.client import DEFAULT_MAX_PAGES, GitLabError, load_config
from magpie_gitlab.commits import list_authored_commits

from .conftest import build_mock_response


def graphql_response(nodes, *, has_next=False, end_cursor=None):
    return build_mock_response(
        {
            "data": {
                "project": {
                    "repository": {
                        "commits": {
                            "nodes": nodes,
                            "pageInfo": {"hasNextPage": has_next, "endCursor": end_cursor},
                        }
                    }
                }
            }
        }
    )


def commit(username, sha, message="subject"):
    return {
        "sha": sha,
        "author": {"username": username},
        "authorName": "Alice Example" if username == "alice" else "Other Author",
        "authorEmail": "alice@example.com" if username == "alice" else "other@example.com",
        "message": message,
        "webUrl": f"https://gitlab.example.com/group/project/-/commit/{sha}",
    }


def test_lists_matching_user_on_default_branch_and_checks_matching_signoff(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        graphql_response(
            [
                commit(
                    "alice",
                    "a1",
                    "subject\n\nSigned-off-by: Alice Example <alice@example.com>",
                ),
                commit("bob", "b1", "subject\n\nSigned-off-by: Bob <bob@example.com>"),
                commit("alice", "a2", "subject\n\nSigned-off-by: Other <other@example.com>"),
            ]
        ),
    ]

    result = list_authored_commits("group/project", "alice", load_config(), limit=30)

    assert result["capped"] is False
    assert result["items"] == [
        {
            "sha": "a1",
            "change_id": None,
            "author_name": "Alice Example",
            "author_email": "alice@example.com",
            "signed_off_by": True,
        },
        {
            "sha": "a2",
            "change_id": None,
            "author_name": "Alice Example",
            "author_email": "alice@example.com",
            "signed_off_by": False,
        },
    ]
    assert mock_urlopen.call_count == 2
    repository_request = mock_urlopen.call_args_list[0].args[0]
    commits_request = mock_urlopen.call_args_list[1].args[0]
    assert repository_request.full_url == "https://gitlab.example.com/api/graphql"
    assert commits_request.full_url == "https://gitlab.example.com/api/graphql"
    commits_payload = json.loads(commits_request.data)
    assert commits_payload["variables"] == {
        "project": "group/project",
        "ref": "main",
        "after": None,
        "first": 100,
    }
    assert commits_request.get_header("Content-type") == "application/json"


def test_matches_the_full_username_case_insensitively(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        graphql_response([commit("Alice2", "other"), commit("Alice", "a1")]),
    ]

    result = list_authored_commits("group/project", "ALICE", load_config())

    assert [item["sha"] for item in result["items"]] == ["a1"]


def test_paginates_until_limit_and_skips_unlinked_authors(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "trunk"}}}}),
        graphql_response(
            [commit("bob", "b1"), commit("alice", "a1")],
            has_next=True,
            end_cursor="cursor-1",
        ),
        graphql_response(
            [commit("alice", "a2"), commit("alice", "a3")], has_next=True, end_cursor="cursor-2"
        ),
    ]

    result = list_authored_commits("42", "alice", load_config(), limit=2)

    assert result["capped"] is False
    assert [item["sha"] for item in result["items"]] == ["a1", "a2"]
    assert mock_urlopen.call_count == 3
    commits_payload = json.loads(mock_urlopen.call_args_list[2].args[0].data)
    assert commits_payload["variables"]["after"] == "cursor-1"


@pytest.mark.parametrize(
    ("has_next", "limit", "capped"),
    [(True, 2, True), (False, 2, False), (True, 1, False)],
)
def test_last_allowed_page_preserves_matches_and_reports_truncation(
    mock_env, mock_urlopen, has_next, limit, capped
):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        *(
            graphql_response([commit("bob", f"b{i}")], has_next=True, end_cursor=f"cursor-{i}")
            for i in range(1, DEFAULT_MAX_PAGES)
        ),
        graphql_response([commit("alice", "a1")], has_next=has_next, end_cursor="last"),
    ]

    result = list_authored_commits("group/project", "alice", load_config(), limit=limit)

    assert mock_urlopen.call_count == 1 + DEFAULT_MAX_PAGES
    assert [item["sha"] for item in result["items"]] == ["a1"]
    assert result["capped"] is capped


def test_empty_repository_does_not_query_commits(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response(
        {"data": {"project": {"repository": {"empty": True, "rootRef": None}}}}
    )

    assert list_authored_commits("group/empty", "alice", load_config()) == {"items": [], "capped": False}
    mock_urlopen.assert_called_once()


def test_null_author_is_skipped(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        graphql_response([commit(None, "unknown")]),
    ]

    assert list_authored_commits("group/project", "alice", load_config()) == {"items": [], "capped": False}


def test_only_tail_trailers_count_and_name_email_must_match(mock_env, mock_urlopen):
    message = (
        "Signed-off-by: Alice Example <alice@example.com>\n"
        "\n"
        "subject\n\n"
        "Co-authored-by: Alice Example <alice@example.com>\n"
        "Signed-off-by: Alice Example <ALICE@example.com>"
    )
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        graphql_response([commit("alice", "a1", message)]),
    ]

    result = list_authored_commits("group/project", "alice", load_config())

    assert result["items"][0]["signed_off_by"] is True


@pytest.mark.parametrize(
    ("person", "limit"),
    [("", 30), ("alice", 0), ("alice", -1)],
)
def test_rejects_invalid_arguments(mock_env, person, limit):
    with pytest.raises(ValueError):
        list_authored_commits("group/project", person, load_config(), limit=limit)


def test_graphql_errors_are_reported_without_returning_partial_data(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response({"errors": [{"message": "Repository is unavailable"}]})

    with pytest.raises(GitLabError, match="GraphQL query failed: Repository is unavailable"):
        list_authored_commits("group/project", "alice", load_config())


def test_graphql_refuses_same_origin_post_redirect(mock_env, monkeypatch):
    redirect = build_mock_response({})
    redirect.code = 302
    redirect.msg = "Found"
    redirect.info.return_value = {"location": "/api/graphql/"}
    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", lambda self, req: redirect)

    with pytest.raises(GitLabError, match=r"Redirect refused for POST request \(HTTP 302\)"):
        list_authored_commits("group/project", "alice", load_config())
