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

import pytest

from magpie_gitlab.client import GitLabError, load_config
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

    assert result == [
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


def test_paginates_until_limit_and_skips_unlinked_authors(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "trunk"}}}}),
        graphql_response(
            [commit("bob", "b1"), commit("alice", "a1")],
            has_next=True,
            end_cursor="cursor-1",
        ),
        graphql_response([commit("alice", "a2")]),
    ]

    result = list_authored_commits("42", "alice", load_config(), limit=2)

    assert [item["sha"] for item in result] == ["a1", "a2"]
    commits_payload = json.loads(mock_urlopen.call_args_list[2].args[0].data)
    assert commits_payload["variables"]["after"] == "cursor-1"


def test_empty_repository_does_not_query_commits(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response(
        {"data": {"project": {"repository": {"empty": True, "rootRef": None}}}}
    )

    assert list_authored_commits("group/empty", "alice", load_config()) == []
    mock_urlopen.assert_called_once()


def test_null_author_is_skipped(mock_env, mock_urlopen):
    mock_urlopen.side_effect = [
        build_mock_response({"data": {"project": {"repository": {"empty": False, "rootRef": "main"}}}}),
        graphql_response([commit(None, "unknown")]),
    ]

    assert list_authored_commits("group/project", "alice", load_config()) == []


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

    assert result[0]["signed_off_by"] is True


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
