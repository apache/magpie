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

import pytest

from magpie_gitlab.cli import main
from magpie_gitlab.client import get_paged_json, load_config
from magpie_gitlab.discussions import normalize_mr_discussions

from .conftest import build_mock_response


def test_comments_and_replies_count_as_one_unresolved_thread():
    created = "2026-03-01T12:00:00Z"
    reply_time = "2026-03-01T13:00:00Z"
    note = {
        "author": {"username": "zoe"},
        "created_at": created,
        "body": "Check this line",
        "type": "DiffNote",
        "resolvable": True,
        "resolved": False,
    }
    reply = {**note, "author": {"username": "alex"}, "created_at": reply_time, "body": "On it"}
    discussions = [
        {"id": "a", "individual_note": False, "notes": [note, reply]},
        {"id": "b", "individual_note": True, "notes": [{**note, "type": None, "body": "One more thing"}]},
    ]

    assert normalize_mr_discussions(discussions) == {
        "comments": [
            {"author": "zoe", "date": created, "body": "Check this line", "kind": "comment"},
            {"author": "alex", "date": reply_time, "body": "On it", "kind": "comment"},
            {"author": "zoe", "date": created, "body": "One more thing", "kind": "comment"},
        ],
        "participants": ["alex", "zoe"],
        "unresolved_count": 1,
    }


def test_missing_fields_do_not_invent_participants_or_resolution_state():
    notes = [
        {"author": None, "body": "Still here", "resolvable": True},
        {"author": {}, "resolved": False},
        {"body": "", "resolvable": False, "resolved": False},
    ]
    assert normalize_mr_discussions([{"notes": notes}]) == {
        "comments": [
            {"author": None, "date": None, "body": "Still here", "kind": "comment"},
            {"author": None, "date": None, "body": None, "kind": "comment"},
            {"author": None, "date": None, "body": "", "kind": "comment"},
        ],
        "participants": [],
        "unresolved_count": 0,
    }


def test_empty_and_system_only_discussions():
    system = {"system": True, "author": {"username": "bot"}, "resolvable": True, "resolved": False}
    empty = {"comments": [], "participants": [], "unresolved_count": 0}
    assert normalize_mr_discussions([]) == empty
    assert normalize_mr_discussions([{"notes": []}, {"notes": [system]}]) == empty


def test_only_review_system_notes_are_verdicts():
    approval = "approved this merge request"
    reviewer = {"system": True, "author": {"username": "alex"}, "resolvable": True, "resolved": False}
    notes = [
        {**reviewer, "body": approval},
        {"system": True, "body": "unapproved this merge request", "author": {"username": "sam"}},
        {**reviewer, "body": "requested changes"},
        {"system": False, "body": approval, "author": {"username": "zoe"}},
    ]
    assert normalize_mr_discussions([{"notes": notes}]) == {
        "comments": [
            {"author": "alex", "date": None, "body": approval, "kind": "approval"},
            {"author": "alex", "date": None, "body": "requested changes", "kind": "change-request"},
            {"author": "zoe", "date": None, "body": approval, "kind": "comment"},
        ],
        "participants": ["alex", "zoe"],
        "unresolved_count": 0,
    }


def test_unresolved_reply_and_threads_without_ids():
    pending = {"resolvable": True, "resolved": False}
    discussions = [
        {"id": "a", "notes": [{"resolved": True, "resolvable": True}, pending]},
        {"notes": [pending, pending]},
        {"notes": [pending]},
    ]
    assert normalize_mr_discussions(discussions)["unresolved_count"] == 3


def test_cli_normalizes_by_id_after_pagination_and_limit(mock_urlopen, mock_env, monkeypatch, capsys):
    comment = {"author": {"username": "zoe"}, "body": "Looks good"}
    approval = {"system": True, "author": {"username": "alex"}, "body": "approved this merge request"}
    mock_urlopen.side_effect = [
        build_mock_response([{"notes": [comment]}], headers={"X-Next-Page": "2"}),
        build_mock_response([{"notes": [approval]}, {"notes": [comment]}]),
    ]
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "mr", "discussions", "group/project", "5", "--normalized", "--limit", "2"],
    )
    code = main()
    assert code == 0
    assert mock_urlopen.call_count == 2
    url = mock_urlopen.call_args.args[0].full_url
    assert "/projects/group%2Fproject/merge_requests/5/discussions?" in url
    assert json.loads(capsys.readouterr().out) == normalize_mr_discussions(
        [{"notes": [comment]}, {"notes": [approval]}]
    )


def test_cli_normalizes_paginated_results_offline(mock_urlopen, mock_env, monkeypatch, capsys):
    note = {"author": {"username": "alex"}, "type": "DiscussionNote", "resolvable": True, "resolved": False}
    mock_urlopen.side_effect = [
        build_mock_response([{"id": "a", "notes": [note]}], headers={"X-Next-Page": "2"}),
        build_mock_response(
            [
                {"id": "a", "notes": [{**note, "body": "Another reply"}]},
                {"id": "b", "notes": [{**note, "resolved": True}]},
                {"id": "c", "notes": [note]},
            ]
        ),
    ]
    raw = get_paged_json("https://gitlab.example.com/discussions", load_config())
    assert mock_urlopen.call_count == 2
    mock_urlopen.reset_mock()
    monkeypatch.delenv("GITLAB_INSTANCE_URL")  # Loading config with the fixture's token would fail.
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "normalize-discussions"])
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(raw)))

    code = main()
    assert code == 0
    mock_urlopen.assert_not_called()
    result = json.loads(capsys.readouterr().out)
    assert len(result["comments"]) == 4
    assert result["participants"] == ["alex"]
    assert result["unresolved_count"] == 2


@pytest.mark.parametrize("payload", ["", "{}", "[null]", '[{"notes": {}}]', '[{"notes": [null]}]'])
def test_cli_rejects_invalid_input(payload, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "normalize-discussions"])
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    code = main()
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Error:" in captured.err
