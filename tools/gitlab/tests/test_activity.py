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

import urllib.parse

import pytest

from magpie_gitlab.activity import (
    _in_window,
    first_reply,
    list_commented,
    list_created,
    list_filed,
    list_triaged,
)
from magpie_gitlab.client import GitLabError, load_config

from .conftest import build_mock_response


def test_list_filed(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response(
        [
            {
                "iid": 12,
                "web_url": "https://gitlab.example.com/group/project/-/issues/12",
                "created_at": "2026-01-10T00:00:00Z",
                "closed_at": None,
                "labels": ["bug"],
            }
        ]
    )
    cfg = load_config()
    res = list_filed("group/project", "alice", "2026-01-01T00:00:00Z", "2026-01-31T00:00:00Z", cfg)
    assert res == [
        {
            "id": "12",
            "permalink": "https://gitlab.example.com/group/project/-/issues/12",
            "created": "2026-01-10T00:00:00Z",
            "closed": None,
            "labels": ["bug"],
        }
    ]
    req = mock_urlopen.call_args[0][0]
    assert "author_username=alice" in req.full_url


def test_list_created(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response(
        [
            {
                "iid": 5,
                "web_url": "https://gitlab.example.com/group/project/-/issues/5",
                "created_at": "2026-01-05T12:00:00Z",
                "author": {"username": "newcomer"},
            }
        ]
    )
    cfg = load_config()
    res = list_created("group/project", "2026-01-01T00:00:00Z", "2026-01-31T00:00:00Z", cfg)
    assert res == [
        {
            "id": "5",
            "permalink": "https://gitlab.example.com/group/project/-/issues/5",
            "kind": "issue",
            "created": "2026-01-05T12:00:00Z",
            "author": "newcomer",
            "author_first_time": None,
        }
    ]


def test_list_triaged_skips_own_issues_and_system_notes(mock_urlopen, mock_env):
    issues = [
        {
            "iid": 1,
            "author": {"username": "alice"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/1",
            "labels": [],
        },
        {
            "iid": 2,
            "author": {"username": "bob"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/2",
            "labels": ["triage"],
        },
        {
            "iid": 3,
            "author": {"username": "bob"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/3",
            "labels": [],
        },
        {
            "iid": 4,
            "author": {"username": "bob"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/4",
            "labels": [],
        },
    ]
    notes_2 = [
        {
            "id": 200,
            "system": True,
            "author": {"username": "alice"},
            "created_at": "2026-01-12T00:00:00Z",
            "body": "added ~triage label",
        }
    ]
    notes_3 = [
        {
            "id": 300,
            "system": True,
            "author": {"username": "alice"},
            "created_at": "2026-01-13T00:00:00Z",
            "body": "mentioned in merge request !1",
        }
    ]
    notes_4 = [
        {
            "id": 400,
            "system": False,
            "author": {"username": "alice"},
            "created_at": "2026-01-14T00:00:00Z",
            "body": "Can you share steps to reproduce?",
        }
    ]
    mock_urlopen.side_effect = [
        build_mock_response(issues),
        build_mock_response(notes_2),
        build_mock_response(notes_3),
        build_mock_response(notes_4),
    ]
    cfg = load_config()
    res = list_triaged("group/project", "alice", "2026-01-01T00:00:00Z", "2026-01-31T00:00:00Z", cfg)
    assert res == [
        {
            "id": "4",
            "permalink": "https://gitlab.example.com/group/project/-/issues/4",
            "first_activity": "2026-01-14T00:00:00Z",
            "labels": [],
            "pushback_candidate": None,
        }
    ]


def test_list_commented_skips_system_notes_and_flags_pushback(mock_urlopen, mock_env):
    issues = [
        {
            "iid": 3,
            "author": {"username": "bob"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/3",
            "labels": [],
        }
    ]
    notes_3 = [
        {
            "id": 300,
            "system": True,
            "author": {"username": "alice"},
            "created_at": "2026-01-10T00:00:00Z",
            "body": "changed title",
        },
        {
            "id": 301,
            "system": False,
            "author": {"username": "alice"},
            "created_at": "2026-01-15T00:00:00Z",
            "body": "This is out of scope for now.",
        },
    ]
    mock_urlopen.side_effect = [build_mock_response(issues), build_mock_response(notes_3)]
    cfg = load_config()
    res = list_commented(
        "group/project",
        "alice",
        "2026-01-01T00:00:00Z",
        "2026-01-31T00:00:00Z",
        cfg,
        pushback_phrases=["out of scope"],
        maintainers=["alice"],
    )
    assert len(res) == 1
    assert res[0]["first_activity"] == "2026-01-15T00:00:00Z"
    assert res[0]["pushback_candidate"] == "https://gitlab.example.com/group/project/-/issues/3#note_301"


def test_first_reply_skips_system_and_bots(mock_urlopen, mock_env):
    notes = [
        {
            "id": 1,
            "system": True,
            "author": {"username": "maint"},
            "created_at": "2026-01-01T00:00:00Z",
            "body": "sys",
        },
        {
            "id": 2,
            "system": False,
            "author": {"username": "ci-bot", "bot": True},
            "created_at": "2026-01-01T01:00:00Z",
            "body": "hi",
        },
        {
            "id": 3,
            "system": False,
            "author": {"username": "maint"},
            "created_at": "2026-01-01T02:00:00Z",
            "body": "Welcome!",
        },
    ]
    mock_urlopen.side_effect = [
        build_mock_response({"iid": 9, "web_url": "https://gitlab.example.com/group/project/-/issues/9"}),
        build_mock_response(notes),
    ]
    cfg = load_config()
    res = first_reply("group/project", 9, cfg, maintainers=["maint"])
    assert res == {
        "author": "maint",
        "created": "2026-01-01T02:00:00Z",
        "url": "https://gitlab.example.com/group/project/-/issues/9#note_3",
        "body": "Welcome!",
    }


def test_first_reply_returns_none_when_no_maintainer_replied(mock_urlopen, mock_env):
    notes = [
        {
            "id": 1,
            "system": False,
            "author": {"username": "stranger"},
            "created_at": "2026-01-01T02:00:00Z",
            "body": "me too",
        }
    ]
    mock_urlopen.side_effect = [
        build_mock_response({"iid": 9, "web_url": "https://gitlab.example.com/group/project/-/issues/9"}),
        build_mock_response(notes),
    ]
    cfg = load_config()
    assert first_reply("group/project", 9, cfg, maintainers=["maint"]) is None


def test_in_window_accepts_date_only_bounds():
    assert _in_window("2026-01-31T23:59:59Z", "2026-01-01", "2026-01-31") is True
    assert _in_window("2026-02-01T00:00:00Z", "2026-01-01", "2026-01-31") is False


def test_list_created_date_only_end_param(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([])
    cfg = load_config()
    list_created("group/project", "2026-01-01", "2026-01-31", cfg)
    req = mock_urlopen.call_args[0][0]
    params = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
    assert params["created_after"] == ["2026-01-01T00:00:00Z"]
    assert params["created_before"] == ["2026-01-31T23:59:59.999999Z"]


def test_first_reply_raises_when_truncated_without_reply(mock_urlopen, mock_env):
    issue = {
        "iid": 9,
        "author": {"username": "reporter"},
        "web_url": "https://gitlab.example.com/group/project/-/issues/9",
    }
    pages = [build_mock_response(issue)]
    for page_num in range(1, 11):
        pages.append(
            build_mock_response(
                [
                    {
                        "id": page_num,
                        "system": False,
                        "author": {"username": "stranger"},
                        "created_at": "2026-01-01T00:00:00Z",
                        "body": "comment",
                    }
                ],
                headers={"X-Next-Page": str(page_num + 1)},
            )
        )
    mock_urlopen.side_effect = pages
    cfg = load_config()
    with pytest.raises(GitLabError, match="stopped at 10 pages"):
        first_reply("group/project", 9, cfg, maintainers=["maint"])


def test_first_reply_succeeds_when_found_before_cap(mock_urlopen, mock_env):
    issue = {
        "iid": 9,
        "author": {"username": "reporter"},
        "web_url": "https://gitlab.example.com/group/project/-/issues/9",
    }
    pages = [
        build_mock_response(issue),
        build_mock_response(
            [
                {
                    "id": 5,
                    "system": False,
                    "author": {"username": "maint"},
                    "created_at": "2026-01-01T01:00:00Z",
                    "body": "On it!",
                }
            ],
            headers={"X-Next-Page": "2"},
        ),
    ]
    for page_num in range(2, 11):
        pages.append(
            build_mock_response(
                [
                    {
                        "id": page_num * 100,
                        "system": False,
                        "author": {"username": "stranger"},
                        "created_at": "2026-01-01T02:00:00Z",
                        "body": "later comment",
                    }
                ],
                headers={"X-Next-Page": str(page_num + 1)},
            )
        )
    mock_urlopen.side_effect = pages
    cfg = load_config()
    res = first_reply("group/project", 9, cfg, maintainers=["maint"])
    assert res is not None
    assert res["author"] == "maint"
    assert res["url"] == "https://gitlab.example.com/group/project/-/issues/9#note_5"


def test_list_commented_pushback_without_roster_returns_none(mock_urlopen, mock_env):
    issues = [
        {
            "iid": 3,
            "author": {"username": "bob"},
            "web_url": "https://gitlab.example.com/group/project/-/issues/3",
            "labels": [],
        }
    ]
    notes_3 = [
        {
            "id": 301,
            "system": False,
            "author": {"username": "alice"},
            "created_at": "2026-01-15T00:00:00Z",
            "body": "This is out of scope for now.",
        }
    ]
    mock_urlopen.side_effect = [build_mock_response(issues), build_mock_response(notes_3)]
    cfg = load_config()
    res = list_commented(
        "group/project",
        "alice",
        "2026-01-01T00:00:00Z",
        "2026-01-31T00:00:00Z",
        cfg,
        pushback_phrases=["out of scope"],
        maintainers=None,
    )
    assert len(res) == 1
    assert res[0]["pushback_candidate"] is None


def test_first_reply_requires_roster_and_skips_author(mock_urlopen, mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="requires at least one --maintainer"):
        first_reply("group/project", 9, cfg, maintainers=None)

    mock_urlopen.side_effect = [
        build_mock_response(
            {
                "iid": 9,
                "author": {"username": "maint"},
                "web_url": "https://gitlab.example.com/group/project/-/issues/9",
            }
        ),
        build_mock_response(
            [
                {
                    "id": 1,
                    "system": False,
                    "author": {"username": "maint"},
                    "created_at": "2026-01-01T02:00:00Z",
                    "body": "Author self-reply",
                }
            ]
        ),
    ]
    assert first_reply("group/project", 9, cfg, maintainers=["maint"]) is None
