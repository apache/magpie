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

import base64
import io
import urllib.error
from email.message import Message

import pytest

from magpie_gerrit.changes import (
    MAX_INLINE_DIFF,
    account_name,
    change_summary,
    checks_of,
    get_discussion,
    get_proposal,
    get_status,
    iso_timestamp,
    list_open,
    mergeable_of,
    state_of,
    strip_mail_preamble,
)
from magpie_gerrit.client import GerritClient, GerritConfig

from .conftest import MockResponse, gerrit_json

CHANGE = {
    "_number": 1253110,
    "project": "demo/project",
    "branch": "master",
    "subject": "builder: fix the thing",
    "owner": {"username": "alice"},
    "created": "2026-10-03 07:19:21.000000000",
    "updated": "2026-11-29 22:17:34.000000000",
    "labels": {"Code-Review": {"approved": {"_account_id": 1}}, "Verified": {}},
    "status": "NEW",
}

PATCH = """From abc Mon Sep 17 00:00:00 2001
From: Alice <alice@example.com>
Subject: [PATCH] demo

Body text
---
diff --git a/demo.c b/demo.c
--- a/demo.c
+++ b/demo.c
@@ -1 +1 @@
-old
+new
"""


@pytest.fixture
def client(opener):
    return GerritClient(GerritConfig("https://gerrit.example.com"))


def test_iso_timestamp():
    assert iso_timestamp("2026-11-29 19:27:27.000000000") == "2026-11-29T19:27:27Z"


def test_iso_timestamp_passthrough():
    assert iso_timestamp("") == ""
    assert iso_timestamp("not a date") == "not a date"


def test_account_name_prefers_username():
    assert account_name({"_account_id": 7, "name": "Alice", "username": "alice"}) == "alice"
    assert account_name({"_account_id": 7, "name": "Alice"}) == "Alice"
    assert account_name({"_account_id": 7}) == "7"
    assert account_name(None) == "unknown"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"status": "MERGED"}, "landed"),
        ({"status": "ABANDONED"}, "rejected"),
        ({"status": "NEW"}, "open"),
        ({"status": "NEW", "labels": {"Code-Review": {"approved": {"_account_id": 1}}}}, "approved"),
        ({"status": "NEW", "labels": {"Code-Review": {"disliked": {"_account_id": 1}}}}, "changes-requested"),
        ({"status": "NEW", "labels": {"Code-Review": {"rejected": {"_account_id": 1}}}}, "changes-requested"),
        ({"status": "NEW", "messages": [{"message": "hello"}]}, "under-review"),
    ],
)
def test_state_of(change, expected):
    assert state_of(change) == expected


def test_state_of_uses_has_review_started():
    assert state_of({"status": "NEW", "has_review_started": True}) == "under-review"


@pytest.mark.parametrize(
    ("verified", "expected"),
    [
        (None, "none"),
        ({"value": 0}, "pending"),
        ({"approved": {"_account_id": 1}}, "passing"),
        ({"disliked": {"_account_id": 1}}, "failing"),
        ({"rejected": {"_account_id": 1}}, "failing"),
    ],
)
def test_checks_of(verified, expected):
    change = {} if verified is None else {"labels": {"Verified": verified}}
    assert checks_of(change) == expected


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"mergeable": True}, "clean"),
        ({"submittable": True}, "clean"),
        ({"mergeable": False}, "conflicting"),
        ({}, "unknown"),
    ],
)
def test_mergeable_of(change, expected):
    assert mergeable_of(change) == expected


def test_change_summary(client):
    summary = change_summary(client, CHANGE)
    assert summary["id"] == "1253110"
    assert summary["state"] == "approved"
    assert summary["created"] == "2026-10-03T07:19:21Z"
    assert summary["permalink"] == "https://gerrit.example.com/c/demo/project/+/1253110"
    assert summary["labels"] == ["Code-Review", "Verified"]


def test_list_open_builds_query(client, opener):
    opener.open.return_value = MockResponse(gerrit_json([CHANGE]))
    rows = list_open(
        client,
        author="alice",
        label="Code-Review+1",
        age="7d",
        stale="30d",
        limit=5,
    )
    assert len(rows) == 1
    url = opener.open.call_args.args[0].full_url
    assert "owner%3Aalice" in url
    assert "label%3ACode-Review%2B1" in url
    assert "age%3A7d" in url
    assert "age%3A30d" in url
    assert "n=5" in url


def test_list_open_review_for_me(client, opener):
    opener.open.return_value = MockResponse(gerrit_json([]))
    assert list_open(client, review_for_me=True) == []
    assert "reviewer%3Aself" in opener.open.call_args.args[0].full_url


def test_list_open_rejects_bad_limit(client):
    with pytest.raises(ValueError):
        list_open(client, limit=0)


def test_strip_mail_preamble():
    assert strip_mail_preamble(PATCH).startswith("diff --git")
    assert strip_mail_preamble("no preamble") == "no preamble"


def test_get_proposal_returns_none_on_404(client, opener):
    opener.open.side_effect = urllib.error.HTTPError(
        "https://gerrit.example.com/changes/123",
        404,
        "Not Found",
        Message(),
        io.BytesIO(b"missing"),
    )
    assert get_proposal(client, "123") is None


def test_get_proposal_strips_patch_preamble(client, opener):
    change = dict(CHANGE, current_revision="abc", revisions={"abc": {"commit": {"message": "msg"}}})
    encoded = base64.b64encode(PATCH.encode("utf-8")).decode("ascii")
    opener.open.side_effect = [
        MockResponse(gerrit_json(change)),
        MockResponse(encoded),
    ]
    proposal = get_proposal(client, "1253110")
    assert proposal is not None
    assert proposal["diff"].startswith("diff --git")
    assert proposal["diff_url"] is None
    assert proposal["base"] == "master"
    assert proposal["commits"] == [{"sha": "abc", "message": "msg"}]


def test_get_proposal_large_diff_returns_url(client, opener):
    change = dict(CHANGE, current_revision="abc", revisions={"abc": {"commit": {"message": "msg"}}})
    big_patch = "diff --git a/demo b/demo\n" + "x" * (MAX_INLINE_DIFF + 1)
    encoded = base64.b64encode(big_patch.encode("utf-8")).decode("ascii")
    opener.open.side_effect = [
        MockResponse(gerrit_json(change)),
        MockResponse(encoded),
    ]
    proposal = get_proposal(client, "1253110")
    assert proposal is not None
    assert proposal["diff"] is None
    assert proposal["diff_url"].endswith("/changes/1253110/revisions/current/patch")


def test_get_discussion_kinds(client, opener):
    detail = {
        "messages": [
            {
                "author": {"username": "alice"},
                "date": "2026-11-01 10:00:00.000000000",
                "tag": "autogenerated:gerrit:newPatchSet",
                "message": "Uploaded patch set 3.\n\nOutdated Votes:\n* Verified-1",
            },
            {
                "author": {"username": "bob"},
                "date": "2026-11-01 10:01:00.000000000",
                "message": "Patch Set 3: Code-Review+1",
            },
            {
                "author": {"username": "carol"},
                "date": "2026-11-01 10:02:00.000000000",
                "message": "Patch Set 2: Verified-1",
            },
            {
                "author": {"username": "dave"},
                "date": "2026-11-01 10:03:00.000000000",
                "message": "Patch Set 2: Code-Review-2\n\nneeds work",
            },
        ],
        "unresolved_comment_count": 2,
    }
    opener.open.side_effect = [
        MockResponse(gerrit_json({})),
        MockResponse(gerrit_json(detail)),
    ]
    discussion = get_discussion(client, "1")
    assert [comment["kind"] for comment in discussion["comments"]] == [
        "comment",
        "approval",
        "comment",
        "change-request",
    ]
    assert discussion["unresolved_count"] == 2
    assert discussion["participants"] == ["alice", "bob", "carol", "dave"]


def test_get_discussion_inline_comments_fallback(client, opener):
    inline = {
        "demo.c": [
            {
                "author": {"username": "erin"},
                "updated": "2026-11-01 10:04:00.000000000",
                "message": "nit",
                "unresolved": True,
            }
        ]
    }
    opener.open.side_effect = [
        MockResponse(gerrit_json(inline)),
        MockResponse(gerrit_json({"messages": []})),
    ]
    discussion = get_discussion(client, "1")
    assert discussion["unresolved_count"] == 1
    assert discussion["comments"][0]["kind"] == "comment"


def test_get_status(client, opener):
    change = {
        "status": "NEW",
        "mergeable": True,
        "labels": {"Verified": {"approved": {"_account_id": 1}}},
    }
    opener.open.return_value = MockResponse(gerrit_json(change))
    assert get_status(client, "1") == {
        "state": "open",
        "checks": "passing",
        "mergeable": "clean",
    }


def test_get_status_unknown_on_404(client, opener):
    opener.open.side_effect = urllib.error.HTTPError(
        "https://gerrit.example.com/changes/1",
        404,
        "Not Found",
        Message(),
        io.BytesIO(b"missing"),
    )
    assert get_status(client, "1") == {
        "state": "unknown",
        "checks": "none",
        "mergeable": "unknown",
    }
