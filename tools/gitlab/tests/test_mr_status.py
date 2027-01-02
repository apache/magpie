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
from magpie_gitlab.merge_requests import get_mr_status

from .conftest import build_mock_response


@pytest.mark.parametrize(
    ("pipeline", "expected"),
    [
        ({"status": "success"}, "passing"),
        ({"status": "failed"}, "failing"),
        ({"status": "canceled"}, "failing"),
        ({"status": "running"}, "pending"),
        ({"status": "waiting_for_resource"}, "pending"),
        ({"status": "manual"}, "pending"),
        ({"status": "skipped"}, "none"),
        ({"status": "unrecognized"}, "none"),
        ({}, "none"),
        (None, "none"),
    ],
)
def test_mr_status_head_pipeline(mock_urlopen, mock_env, pipeline, expected):
    mock_urlopen.side_effect = [
        build_mock_response({"state": "opened", "head_pipeline": pipeline}),
        build_mock_response({"approved": False}),
    ]
    assert get_mr_status("group/project", 1, load_config())["checks"] == expected


@pytest.mark.parametrize(
    ("fields", "state", "mergeable"),
    [
        ({"has_conflicts": True, "detailed_merge_status": "mergeable"}, "open", "conflicting"),
        ({"detailed_merge_status": "conflict"}, "open", "conflicting"),
        ({"detailed_merge_status": "checking", "merge_status": "can_be_merged"}, "open", "unknown"),
        ({"detailed_merge_status": "not_approved"}, "open", "unknown"),
        (
            {"detailed_merge_status": "requested_changes", "user_notes_count": 3},
            "changes-requested",
            "unknown",
        ),
        ({"detailed_merge_status": "discussions_not_resolved"}, "under-review", "unknown"),
        ({"user_notes_count": 1, "detailed_merge_status": "mergeable"}, "under-review", "clean"),
        ({"merge_status": "can_be_merged"}, "open", "clean"),
        ({"state": "merged", "detailed_merge_status": "mergeable"}, "landed", "unknown"),
        ({"state": "closed", "merge_status": "can_be_merged"}, "rejected", "unknown"),
        ({"state": "locked"}, "unknown", "unknown"),
    ],
)
def test_mr_status_lifecycle_and_mergeability(mock_urlopen, mock_env, fields, state, mergeable):
    mr = {"state": "opened", "has_conflicts": False, "pipeline": {"status": "success"}, **fields}
    mock_urlopen.side_effect = [build_mock_response(mr), build_mock_response({"approved": False})]
    assert get_mr_status("group/project", 1, load_config()) == {
        "state": state,
        "checks": "passing",
        "mergeable": mergeable,
    }
    if mr["state"] != "opened" or mr.get("detailed_merge_status") == "requested_changes":
        mock_urlopen.assert_called_once()


@pytest.mark.parametrize(
    ("approved", "reviewers", "expected"),
    [
        (True, [{"user": {"id": 1}}], "approved"),
        (True, [], "under-review"),
        (False, [{"user": {"id": 1}}], "under-review"),
    ],
)
def test_approval_requires_a_reviewer_and_satisfied_rules(
    mock_urlopen, mock_env, approved, reviewers, expected
):
    mock_urlopen.side_effect = [
        build_mock_response({"state": "opened", "user_notes_count": 3}),
        build_mock_response({"approved": approved, "approved_by": reviewers}),
    ]
    status = get_mr_status("group/project", 1, load_config())
    assert status["state"] == expected


@pytest.mark.parametrize("code", [401, 403, 404])
def test_inaccessible_approvals_keep_mr_status(mock_urlopen, mock_env, code):
    mock_urlopen.side_effect = [
        build_mock_response({"state": "opened", "user_notes_count": 1}),
        HTTPError("url", code, "Unavailable", Message(), None),
    ]
    status = get_mr_status("group/project", 1, load_config())
    assert status["state"] == "under-review"


def test_approvals_server_error_propagates(mock_urlopen, mock_env):
    mock_urlopen.side_effect = [
        build_mock_response({"state": "opened"}),
        HTTPError("url", 503, "Unavailable", Message(), None),
    ]
    with pytest.raises(GitLabError, match="HTTP 503"):
        get_mr_status("group/project", 1, load_config())


def test_mr_status_missing_fields(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({})
    assert get_mr_status("group/project", 1, load_config()) == {
        "state": "unknown",
        "checks": "none",
        "mergeable": "unknown",
    }


def test_cli_mr_status(mock_urlopen, mock_env, monkeypatch, capsys):
    mr = build_mock_response(
        {
            "iid": 5,
            "state": "opened",
            "head_pipeline": {"status": "running"},
            "pipeline": {"status": "success"},
            "detailed_merge_status": "mergeable",
        }
    )
    mock_urlopen.side_effect = [
        mr,
        build_mock_response({"approved": True, "approved_by": [{"user": {"id": 7}}]}),
    ]
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "status", "group/project", "5"])

    assert main() == 0
    assert json.loads(capsys.readouterr().out) == {
        "state": "approved",
        "checks": "pending",
        "mergeable": "clean",
    }
    url = "https://gitlab.example.com/api/v4/projects/group%2Fproject/merge_requests/5"
    assert [(call.args[0].get_method(), call.args[0].full_url) for call in mock_urlopen.call_args_list] == [
        ("GET", url),
        ("GET", url + "/approvals"),
    ]
