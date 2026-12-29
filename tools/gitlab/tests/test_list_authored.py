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

from magpie_gitlab.cli import main
from magpie_gitlab.client import DEFAULT_MAX_PAGES, GitLabError, load_config
from magpie_gitlab.proposal_activity import list_authored

from .conftest import build_mock_response


def mr(iid, **fields):
    return {
        "iid": iid,
        "id": 9000 + iid,
        "web_url": f"https://gitlab.example.com/group/project/-/merge_requests/{iid}",
        "author": {"username": "alice"},
        "state": "opened",
        "created_at": "2026-12-01T00:00:00Z",
        "merged_at": None,
        "labels": ["docs"],
        "description": "Body text",
        **fields,
    }


def test_creation_window_and_change_refs(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response(
        [
            mr(1, created_at="2026-12-01T00:30:00+01:00"),
            mr(2, state="merged", merged_at="2026-12-31T23:59:59.999999Z"),
            mr(3, state="merged", merged_at="2027-01-01T00:00:00Z"),
            mr(4, state="closed", author={"username": "bob"}),
            mr(5, state="locked", author=None, labels=None),
            mr(6, created_at="2026-12-31T19:00:00-05:00"),
        ]
    )
    result = list_authored("group/project", load_config(), since="2026-12-01", end="2026-12-31")
    url = urlsplit(mock_urlopen.call_args.args[0].full_url)
    assert url.path == "/api/v4/projects/group%2Fproject/merge_requests"
    assert parse_qs(url.query) == {
        "state": ["all"],
        "created_after": ["2026-12-01T00:00:00+00:00"],
        "created_before": ["2026-12-31T23:59:59.999999+00:00"],
        "per_page": ["100"],
    }
    assert result["total"] == 4
    assert result["capped"] is False
    landed, later, closed, locked = result["items"]
    assert landed == {
        "id": 2,
        "permalink": "https://gitlab.example.com/group/project/-/merge_requests/2",
        "author": "alice",
        "state": "landed",
        "created": "2026-12-01T00:00:00Z",
        "landed_at": "2026-12-31T23:59:59.999999Z",
        "labels": ["docs"],
        "author_first_time": None,
    }
    assert later["state"] == "open" and later["landed_at"] is None
    assert closed["state"] == "rejected" and closed["author"] == "bob"
    assert locked["state"] == "unknown" and locked["author"] is None and locked["labels"] == []


def test_closed_state_at_inclusive_cutoff(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response(
        [
            mr(1, state="closed", closed_at="2026-12-31T12:00:00Z"),
            mr(2, state="closed", closed_at="2026-12-31T07:00:00.001-05:00"),
        ]
    )
    result = list_authored("42", load_config(), since="2026-12-01", end="2026-12-31T13:00:00+01:00")
    at_cutoff, later = result["items"]
    assert at_cutoff["state"] == "rejected"
    assert later["state"] == "open" and later["landed_at"] is None


def test_landed_uses_merge_instant_across_short_pages(mock_env, mock_urlopen):
    earlier = mr(1, state="merged", created_at="2026-11-02T00:00:00Z", updated_at="2027-01-01T00:00:00Z")
    mock_urlopen.side_effect = [
        build_mock_response(
            [dict(earlier, merged_at="2026-11-30T23:59:59Z"), mr(2, state="merged")],
            headers={"X-Next-Page": "2"},
        ),
        build_mock_response(
            [
                dict(earlier, merged_at="2026-11-30T19:00:00-05:00"),
                mr(3, state="merged", merged_at="2026-12-01T02:00:00Z"),
                mr(4, state="merged", merged_at="2026-12-01T02:00:00.001Z"),
            ]
        ),
    ]
    result = list_authored(
        "42",
        load_config(),
        since="2026-12-01T01:00:00+01:00",
        end="2026-12-01T03:00:00+01:00",
        state="landed",
        person="Alice",
        limit=2,
    )
    assert [item["id"] for item in result["items"]] == [1, 3]
    assert result["capped"] is False
    for page, call in enumerate(mock_urlopen.call_args_list, start=1):
        query = parse_qs(urlsplit(call.args[0].full_url).query)
        requested_page = query.pop("page", ["1"])
        assert requested_page == [str(page)]
        assert query == {
            "state": ["merged"],
            "merged_after": ["2026-12-01T00:00:00+00:00"],
            "merged_before": ["2026-12-01T02:00:00+00:00"],
            "author_username": ["Alice"],
            "per_page": ["100"],
        }


@pytest.mark.parametrize("next_page", ["", "11"])
def test_count_only_reports_page_cap_only_when_more_pages_exist(mock_env, mock_urlopen, next_page):
    mock_urlopen.side_effect = [
        build_mock_response(
            [mr(page)], headers={"X-Next-Page": str(page + 1) if page < DEFAULT_MAX_PAGES else next_page}
        )
        for page in range(1, DEFAULT_MAX_PAGES + 1)
    ]
    result = list_authored("42", load_config(), count_only=True, since="2026-12-01", end="2026-12-31")
    assert result == {"total": DEFAULT_MAX_PAGES, "capped": bool(next_page)}


def test_limit_with_unread_page(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response([mr(1)], headers={"X-Next-Page": "2"})
    result = list_authored("42", load_config(), limit=1, since="2026-12-01", end="2026-12-31")
    assert result["total"] == len(result["items"]) == 1
    assert result["capped"] is True
    mock_urlopen.assert_called_once()


def test_landed_count_excludes_unmerged_and_out_of_window_rows(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response(
        [
            mr(1, state="closed", merged_at="2026-12-02T00:00:00Z"),
            mr(2, state="merged", merged_at="2027-01-01T00:00:00Z"),
            mr(3, state="merged", merged_at="2026-12-31T23:59:59Z"),
        ]
    )
    result = list_authored(
        "42", load_config(), state="landed", count_only=True, since="2026-12-01", end="2026-12-31"
    )
    assert result == {"total": 1, "capped": False}


def test_cli_count_only_applies_limit_to_matching_authors(mock_env, mock_urlopen, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([mr(1, author=None), mr(2), mr(3)])
    monkeypatch.setattr(
        "sys.argv",
        "magpie-gitlab mr list-authored 42 --since 2026-12-01 --end 2026-12-31 "
        "--person alice --count-only --limit 1".split(),
    )
    exit_code = main()
    assert exit_code == 0
    assert json.loads(capsys.readouterr().out) == {"total": 1, "capped": True}


@pytest.mark.parametrize(
    "invalid",
    [
        {"since": "2027-01-01"},
        {"end": "2026-12-31T12:00:00"},
        {"state": "merged"},
        {"limit": 0},
        {"person": ""},
    ],
)
def test_invalid_parameters_fail_before_request(mock_env, mock_urlopen, invalid):
    with pytest.raises(ValueError):
        list_authored("42", load_config(), **({"since": "2026-12-01", "end": "2026-12-31"} | invalid))
    mock_urlopen.assert_not_called()


def test_unexpected_page_is_not_an_empty_result(mock_env, mock_urlopen):
    mock_urlopen.return_value = build_mock_response({"message": "error"})
    with pytest.raises(GitLabError, match="list of merge requests"):
        list_authored("42", load_config(), since="2026-12-01", end="2026-12-31")
