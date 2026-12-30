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
from email.message import Message
from urllib.error import HTTPError

import pytest

from magpie_gitlab.cli import main
from magpie_gitlab.client import GitLabError, load_config
from magpie_gitlab.proposal import get_mr_proposal

from .conftest import build_mock_response

API = "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/5"
WEB_URL = "https://gitlab.example.com/group/project/-/merge_requests/5"
MR = {
    "id": 42,
    "iid": 5,
    "web_url": WEB_URL,
    "title": "Update the guide",
    "created_at": "2026-03-01T12:00:00Z",
    "updated_at": "2026-03-02T12:00:00Z",
    "target_branch": "main",
    "state": "opened",
    "sha": "abc",
    "diff_refs": {"base_sha": "def", "head_sha": "abc", "start_sha": "def"},
    "changes_count": "1",
}
PATCH = "--- a/guide\n+++ b/guide\n@@ -1 +1 @@\n-old\n+new"


def test_cli_raw_mr_get_is_one_request(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response(MR)
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "get", "group/project", "5"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == MR
    mock_urlopen.assert_called_once()


def test_cli_proposal_follows_both_collections(mock_urlopen, mock_env, monkeypatch, capsys):
    mr = {**MR, "changes_count": "2", "author": {"username": "alice"}, "labels": ["docs"]}
    latest = {
        **mr,
        "user_notes_count": 1,
        "head_pipeline": {"status": "running"},
        "pipeline": {"status": "failed"},
        "detailed_merge_status": "mergeable",
    }
    new_file = "--- /dev/null\n+++ b/notes\n@@ -0,0 +1 @@\n+notes\n"
    commits = [{"id": "abc", "title": "Add notes"}, {"id": "123", "title": "Edit guide"}]
    mock_urlopen.side_effect = [
        build_mock_response(mr),
        build_mock_response([{"diff": PATCH}], headers={"X-Next-Page": "2"}),
        build_mock_response([{"diff": new_file}]),
        build_mock_response(commits[:1], headers={"X-Next-Page": "2"}),
        build_mock_response(commits[1:]),
        build_mock_response(latest),
        build_mock_response({"approved": True, "approved_by": [{"user": {"id": 7}}]}),
    ]
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "get", "--proposal", "group/project", "5"])

    assert main() == 0
    assert json.loads(capsys.readouterr().out) == {
        "id": 5,
        "title": MR["title"],
        "author": "alice",
        "created": MR["created_at"],
        "updated": MR["updated_at"],
        "state": "approved",
        "labels": ["docs"],
        "permalink": MR["web_url"],
        "diff": PATCH + "\n" + new_file,
        "base": "main",
        "commits": commits,
        "mergeable": "clean",
        "checks": "pending",
    }
    assert [call.args[0].full_url for call in mock_urlopen.call_args_list] == [
        API,
        API + "/diffs?unidiff=true&per_page=100",
        API + "/diffs?unidiff=true&per_page=100&page=2",
        API + "/commits?per_page=100",
        API + "/commits?per_page=100&page=2",
        API,
        API + "/approvals",
    ]


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (
            {"detailed_merge_status": "requested_changes", "user_notes_count": 2},
            ("changes-requested", "unknown", "none"),
        ),
        ({"state": "merged", "pipeline": {"status": "success"}}, ("landed", "unknown", "passing")),
        (
            {
                "state": "closed",
                "has_conflicts": True,
                "changes_count": None,
                "prepared_at": MR["created_at"],
            },
            ("rejected", "unknown", "none"),
        ),
        (
            {"has_conflicts": True, "head_pipeline": {"status": "canceled"}},
            ("open", "conflicting", "failing"),
        ),
        ({"head_pipeline": None, "pipeline": {"status": "success"}}, ("open", "unknown", "none")),
        ({"user_notes_count": 1}, ("under-review", "unknown", "none")),
        ({"detailed_merge_status": "checking", "merge_status": "can_be_merged"}, ("open", "unknown", "none")),
    ],
)
def test_empty_diff_and_status(mock_urlopen, mock_env, fields, expected):
    mr = {**MR, "changes_count": "0", **fields}
    mock_urlopen.side_effect = [build_mock_response(data) for data in (mr, [], [], mr, {"approved": False})]
    proposal = get_mr_proposal("group/project", 5, load_config())
    assert proposal is not None
    assert proposal["author"] is None and proposal["labels"] == []
    assert proposal["diff"] == "" and proposal["commits"] == []
    assert (proposal["state"], proposal["mergeable"], proposal["checks"]) == expected


@pytest.mark.parametrize(
    "files",
    [
        [],
        [{"collapsed": True, "diff": PATCH}],
        [{"too_large": True}],
        [{"diff": ""}],
        [{"diff": "@@ -1 +1 @@\n-old\n+new"}],
        [{"a_mode": "100644", "b_mode": "100755", "diff": PATCH}],
    ],
)
def test_incomplete_diff_uses_download(mock_urlopen, mock_env, files):
    responses = (MR, files, [{"id": "abc"}], MR, {"approved": False})
    mock_urlopen.side_effect = [build_mock_response(data) for data in responses]
    proposal = get_mr_proposal("group/project", 5, load_config())
    assert proposal is not None
    assert proposal["diff"] == WEB_URL + ".diff"


@pytest.mark.parametrize("count", ["1000+", "500+"])
def test_capped_change_count_skips_diff_and_keeps_all_commit_pages(mock_urlopen, mock_env, count):
    mr = {**MR, "changes_count": count}
    pages = [build_mock_response([{"id": str(n)}], headers={"X-Next-Page": str(n + 1)}) for n in range(1, 11)]
    mock_urlopen.side_effect = [
        build_mock_response(mr),
        *pages,
        build_mock_response([{"id": "abc"}]),
        build_mock_response(mr),
        build_mock_response({"approved": False}),
    ]
    proposal = get_mr_proposal("group/project", 5, load_config())
    assert proposal is not None
    assert proposal["diff"] == WEB_URL + ".diff"
    assert len(proposal["commits"]) == 11


def test_missing_mr_is_json_null(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.side_effect = HTTPError(API, 404, "Not Found", Message(), None)
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "get", "group/project", "5", "--proposal"])
    assert main() == 0
    assert capsys.readouterr().out == "null\n"
    mock_urlopen.assert_called_once()


def test_missing_diffs_endpoint_is_an_error(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response(MR),
        HTTPError(API + "/diffs", 404, "Not Found", Message(), None),
    ]
    with pytest.raises(GitLabError, match="HTTP 404"):
        get_mr_proposal("group/project", 5, load_config())


@pytest.mark.parametrize("fields", [{"diff_refs": None}, {"changes_count": ""}, {"sha": "new"}])
def test_unprepared_diff(mock_urlopen, mock_env, fields):
    mock_urlopen.return_value = build_mock_response({**MR, **fields})
    with pytest.raises(GitLabError, match="still preparing"):
        get_mr_proposal("group/project", 5, load_config())
    mock_urlopen.assert_called_once()


@pytest.mark.parametrize(
    "changed",
    [{"sha": "new"}, {"target_branch": "other"}, {"diff_refs": {"head_sha": "abc", "base_sha": "other"}}],
)
def test_version_changed_during_pagination(mock_urlopen, mock_env, changed):
    responses = (MR, [{"diff": PATCH}], [{"id": "abc"}], {**MR, **changed})
    mock_urlopen.side_effect = [build_mock_response(data) for data in responses]
    with pytest.raises(GitLabError, match="changed during"):
        get_mr_proposal("group/project", 5, load_config())


def test_commits_belong_to_diff_head(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response(data) for data in (MR, [{"diff": PATCH}], [{"id": "old"}], MR)
    ]
    with pytest.raises(GitLabError, match="diff head"):
        get_mr_proposal("group/project", 5, load_config())
