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
from urllib.parse import parse_qs, urlsplit

import pytest

from magpie_gitlab.client import GitLabError, load_config
from magpie_gitlab.merge_requests import (
    get_mr,
    get_mr_commits,
    get_mr_diff,
    get_mr_discussions,
    land_mr,
    list_mrs,
    post_review,
    reject_mr,
)

from .conftest import build_mock_response


def test_list_mrs(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": 1, "title": "MR 1"}])
    cfg = load_config()
    res = list_mrs("group/project", cfg)
    assert len(res) == 1
    req = mock_urlopen.call_args[0][0]
    endpoint, _, query = req.full_url.partition("?")
    assert endpoint == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests"
    assert parse_qs(query, keep_blank_values=True) == {
        "state": ["opened"],
        "order_by": ["updated_at"],
        "sort": ["desc"],
        "per_page": ["100"],
    }


def test_list_mrs_preserves_filters_and_order_across_pages(mock_urlopen, mock_env):
    first = {"iid": 9, "labels": ["C++", "docs & tests"]}
    second = {"iid": 4, "author": {"username": "alice"}}
    mock_urlopen.side_effect = [
        build_mock_response([first], headers={"X-Next-Page": "2"}),
        build_mock_response([second, {"iid": 5}], headers={"X-Next-Page": "3"}),
    ]
    res = list_mrs(
        "group/project",
        load_config(),
        state="all",
        limit=2,
        author="alice",
        labels="C++,docs & tests",
        reviewer="bob",
        created_before="2026-02-01T12:00:00Z",
        updated_before="2026-03-01T12:00:00+05:30",
    )
    assert res == [first, second]
    queries = [parse_qs(urlsplit(call.args[0].full_url).query) for call in mock_urlopen.call_args_list]
    expected = {
        "state": ["all"],
        "order_by": ["updated_at"],
        "sort": ["desc"],
        "author_username": ["alice"],
        "labels": ["C++,docs & tests"],
        "reviewer_username": ["bob"],
        "created_before": ["2026-02-01T12:00:00Z"],
        "updated_before": ["2026-03-01T12:00:00+05:30"],
        "per_page": ["100"],
    }
    assert queries == [expected, {**expected, "page": ["2"]}]


def test_get_mr(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"id": 1})
    cfg = load_config()
    res = get_mr("group/project", 1, cfg)
    assert res["id"] == 1
    req = mock_urlopen.call_args[0][0]
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/1"


def test_get_mr_diff(mock_urlopen, mock_env):
    """MR diff must use the paginated /diffs endpoint."""
    mock_urlopen.return_value = build_mock_response([{"diff": "@@ -1 +1 @@\n-a\n+b", "new_path": "foo.py"}])
    cfg = load_config()
    res = get_mr_diff("group/project", 1, cfg)
    assert len(res) == 1
    assert res[0]["new_path"] == "foo.py"
    req = mock_urlopen.call_args[0][0]
    assert (
        req.full_url
        == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/1/diffs?per_page=100"
    )


def test_get_mr_diff_limit(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"diff": "chunk 1"}, {"diff": "chunk 2"}])
    cfg = load_config()
    res = get_mr_diff("group/project", 1, cfg, limit=2)
    assert len(res) == 2


def test_get_mr_commits(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": "abc"}])
    cfg = load_config()
    res = get_mr_commits("group/project", 1, cfg)
    assert len(res) == 1
    req = mock_urlopen.call_args[0][0]
    assert (
        req.full_url
        == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/1/commits?per_page=100"
    )


def test_get_mr_discussions(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": "d1", "notes": [{"body": "looks good"}]}])
    cfg = load_config()
    res = get_mr_discussions("group/project", 1, cfg)
    assert len(res) == 1
    assert res[0]["id"] == "d1"
    req = mock_urlopen.call_args[0][0]
    assert (
        req.full_url
        == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/1/discussions?per_page=100"
    )


def test_get_mr_discussions_limit(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": "d1"}, {"id": "d2"}, {"id": "d3"}])
    cfg = load_config()
    res = get_mr_discussions("group/project", 1, cfg, limit=2)
    assert len(res) == 2
    assert [d["id"] for d in res] == ["d1", "d2"]


def test_post_review_comment(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"id": 10, "body": "LGTM note"})
    cfg = load_config()
    res = post_review("group/project", 4, "comment", "LGTM note", cfg)
    assert res == {"verdict": "comment", "note": {"id": 10, "body": "LGTM note"}}
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/4/notes"
    assert json.loads(req.data.decode("utf-8")) == {"body": "LGTM note"}


def test_post_review_approve_posts_note_then_approves_with_sha(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response({"id": 11}),
        build_mock_response({"approved": True}),
    ]
    cfg = load_config()
    res = post_review("group/project", 4, "approve", "Looks solid", cfg, expected_sha="deadbeef")
    assert res == {"verdict": "approve", "note": {"id": 11}, "approval": {"approved": True}}
    assert mock_urlopen.call_count == 2
    note_req = mock_urlopen.call_args_list[0][0][0]
    approve_req = mock_urlopen.call_args_list[1][0][0]
    assert note_req.full_url.endswith("/merge_requests/4/notes")
    assert approve_req.full_url.endswith("/merge_requests/4/approve")
    assert json.loads(approve_req.data.decode("utf-8")) == {"sha": "deadbeef"}


def test_post_review_request_changes_creates_discussion(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"id": "disc-1"})
    cfg = load_config()
    res = post_review("group/project", 4, "request-changes", "Please add tests", cfg)
    assert res == {"verdict": "request-changes", "discussion": {"id": "disc-1"}}
    req = mock_urlopen.call_args[0][0]
    assert req.full_url.endswith("/merge_requests/4/discussions")
    assert json.loads(req.data.decode("utf-8")) == {"body": "Changes requested:\n\nPlease add tests"}


def test_post_review_validation(mock_urlopen, mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="Unsupported review verdict"):
        post_review("group/project", 4, "ship-it", "body", cfg)
    with pytest.raises(GitLabError, match="Review body must not be empty"):
        post_review("group/project", 4, "comment", "   \n", cfg)
    with pytest.raises(GitLabError, match="only supported when verdict is 'approve'"):
        post_review("group/project", 4, "comment", "note", cfg, expected_sha="abc")
    with pytest.raises(GitLabError, match="Expected commit SHA must not be empty"):
        post_review("group/project", 4, "approve", "note", cfg, expected_sha="  ")
    mock_urlopen.assert_not_called()


def test_post_review_approve_failure_reports_partial_outcome(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response({"id": 42}),
        GitLabError("HTTP 409: Conflict"),
    ]
    cfg = load_config()
    with pytest.raises(GitLabError, match=r"Review note was posted \(id=42\), but /approve failed: HTTP 409"):
        post_review("group/project", 4, "approve", "Looks solid", cfg, expected_sha="deadbeef")


def test_land_mr_merge_and_squash_and_sha(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response(
        {"state": "merged", "squash": True, "squash_commit_sha": "aaa111"}
    )
    cfg = load_config()
    res = land_mr("group/project", 7, cfg, strategy="squash", expected_sha="bbb222")
    assert res["strategy_requested"] == "squash"
    assert res["strategy_used"] == "squash"
    assert res["landed_ref"] == "aaa111"
    assert res["merge"]["state"] == "merged"
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "PUT"
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/7/merge"
    assert json.loads(req.data.decode("utf-8")) == {"squash": True, "sha": "bbb222"}


def test_land_mr_derives_strategy_and_landed_ref_from_response(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response(
        {"state": "merged", "squash": True, "squash_commit_sha": "sq999"}
    )
    cfg = load_config()
    res = land_mr("group/project", 7, cfg, strategy="merge", expected_sha="bbb222")
    assert res["strategy_requested"] == "merge"
    assert res["strategy_used"] == "squash"
    assert res["landed_ref"] == "sq999"


def test_land_mr_rebase_falls_back_to_merge(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"state": "merged", "merge_commit_sha": "mc123"})
    cfg = load_config()
    res = land_mr("group/project", 7, cfg, strategy="rebase", expected_sha="bbb222")
    assert res["strategy_requested"] == "rebase"
    assert res["strategy_used"] == "merge"
    assert res["landed_ref"] == "mc123"
    assert "does not perform an inline rebase" in res["note"]
    req = mock_urlopen.call_args[0][0]
    assert json.loads(req.data.decode("utf-8")) == {"sha": "bbb222"}


def test_land_mr_fast_forward_reports_fast_forward_strategy(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"state": "merged", "squash": False, "sha": "bbb222"})
    cfg = load_config()
    res = land_mr("group/project", 7, cfg, strategy="merge", expected_sha="bbb222")
    assert res["strategy_requested"] == "merge"
    assert res["strategy_used"] == "fast-forward"
    assert res["landed_ref"] == "bbb222"


def test_land_mr_validation(mock_urlopen, mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="Unsupported land strategy"):
        land_mr("group/project", 7, cfg, strategy="fast-forward", expected_sha="abc")
    with pytest.raises(GitLabError, match="--expected-sha is required"):
        land_mr("group/project", 7, cfg, expected_sha=None)
    with pytest.raises(GitLabError, match="--expected-sha is required"):
        land_mr("group/project", 7, cfg, expected_sha=" ")
    mock_urlopen.assert_not_called()


def test_reject_mr_posts_note_before_closing(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response({"id": 21}),
        build_mock_response({"state": "closed"}),
    ]
    cfg = load_config()
    res = reject_mr("group/project", 9, "Superseded by !12", cfg)
    assert res == {"note": {"id": 21}, "merge_request": {"state": "closed"}}
    note_req = mock_urlopen.call_args_list[0][0][0]
    close_req = mock_urlopen.call_args_list[1][0][0]
    assert note_req.get_method() == "POST"
    assert note_req.full_url.endswith("/merge_requests/9/notes")
    assert json.loads(note_req.data.decode("utf-8")) == {"body": "Superseded by !12"}
    assert close_req.get_method() == "PUT"
    assert close_req.full_url.endswith("/merge_requests/9")
    assert json.loads(close_req.data.decode("utf-8")) == {"state_event": "close"}


def test_reject_mr_aborts_close_if_note_fails(mock_urlopen, mock_env):
    mock_urlopen.side_effect = GitLabError("HTTP 500: Server Error")
    cfg = load_config()
    with pytest.raises(GitLabError, match="HTTP 500"):
        reject_mr("group/project", 9, "Duplicate", cfg)
    assert mock_urlopen.call_count == 1


def test_reject_mr_close_failure_reports_partial_outcome(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response({"id": 77}),
        GitLabError("HTTP 409: Conflict"),
    ]
    cfg = load_config()
    with pytest.raises(
        GitLabError,
        match=r"Rejection note was posted \(id=77\), but closing the MR failed: HTTP 409",
    ):
        reject_mr("group/project", 9, "Duplicate", cfg)


def test_reject_mr_blank_reason(mock_urlopen, mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="Rejection reason must not be empty"):
        reject_mr("group/project", 9, "  ", cfg)
    mock_urlopen.assert_not_called()
