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

"""Approvals and change requests in `pr discussion`."""

from typing import Any

import pytest

from magpie_bitbucket.normalize import pull_request_discussion

DAY = 86_400_000
START = 1_780_000_000_000


def _cloud_event(kind: str, author: str, day: int) -> dict[str, Any]:
    key = {"approval": "approval", "change-request": "changes_requested", "withdrawn": "approval_removed"}[
        kind
    ]
    return {key: {"user": {"display_name": author}, "date": f"2026-06-{day:02d}T00:00:00+00:00"}}


def _datacenter_event(kind: str, author: str, day: int) -> dict[str, Any]:
    action = {"approval": "APPROVED", "change-request": "REVIEWED", "withdrawn": "UNAPPROVED"}[kind]
    return {"action": action, "user": {"displayName": author}, "createdDate": START + day * DAY}


def _discussion(kind: str, *events: tuple[str, str, int]) -> dict[str, Any]:
    """Normalize a discussion with one comment by Alice and the given review events."""
    if kind == "cloud":
        comment: dict[str, Any] = {"id": 1, "content": {"raw": "Hello"}, "user": {"display_name": "Alice"}}
        activity = [{"comment": comment}, *(_cloud_event(*event) for event in events)]
        raw: dict[str, Any] = {"values": [comment], "activity": {"values": activity}}
    else:
        comment = {"id": 1, "text": "Hello", "author": {"displayName": "Alice"}}
        raw = {
            "values": [
                {"action": "COMMENTED", "comment": comment},
                *(_datacenter_event(*event) for event in events),
            ]
        }
    return pull_request_discussion(kind, raw)


def _entries(discussion: dict[str, Any]) -> list[tuple[str, str]]:
    return [(entry["kind"], entry["author"]) for entry in discussion["comments"]]


@pytest.fixture(params=["cloud", "datacenter"])
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def test_verdicts_follow_the_comments_oldest_first(kind: str) -> None:
    result = _discussion(kind, ("approval", "Bob", 9), ("change-request", "Carol", 2))

    assert _entries(result) == [("comment", "Alice"), ("change-request", "Carol"), ("approval", "Bob")]
    assert result["participants"] == ["Alice", "Bob", "Carol"]


def test_verdict_entry_has_the_contract_fields(kind: str) -> None:
    entry = _discussion(kind, ("approval", "Bob", 9))["comments"][-1]

    assert entry["date"].startswith("2026-06-")
    assert entry["body"] is None
    assert entry["id"] is None


def test_a_withdrawn_verdict_is_left_out(kind: str) -> None:
    result = _discussion(kind, ("withdrawn", "Bob", 5), ("approval", "Bob", 3), ("approval", "Carol", 4))

    assert _entries(result) == [("comment", "Alice"), ("approval", "Carol")]


def test_a_verdict_given_again_is_kept(kind: str) -> None:
    result = _discussion(kind, ("approval", "Bob", 3), ("withdrawn", "Bob", 5), ("approval", "Bob", 6))

    assert _entries(result) == [("comment", "Alice"), ("approval", "Bob")]


def test_a_changed_verdict_keeps_its_history(kind: str) -> None:
    result = _discussion(kind, ("approval", "Bob", 6), ("change-request", "Bob", 3))

    assert _entries(result)[1:] == [("change-request", "Bob"), ("approval", "Bob")]


def test_a_withdrawn_approval_keeps_an_earlier_change_request(kind: str) -> None:
    result = _discussion(kind, ("change-request", "Bob", 3), ("approval", "Bob", 4), ("withdrawn", "Bob", 5))

    assert _entries(result)[1:] == [("change-request", "Bob")]


def test_a_withdrawal_without_an_author_removes_nothing() -> None:
    raw = {
        "values": [
            {"action": "APPROVED", "user": None, "createdDate": START + 3 * DAY},
            {"action": "UNAPPROVED", "user": None, "createdDate": START + 4 * DAY},
        ]
    }

    assert [entry["kind"] for entry in pull_request_discussion("datacenter", raw)["comments"]] == ["approval"]


def test_cloud_verdicts_sort_by_instant_across_offsets() -> None:
    activity = [
        # 01:00 at +02:00 is 23:00 UTC the day before, so it came first.
        {"approval": {"user": {"display_name": "Bob"}, "date": "2026-06-04T01:00:00+02:00"}},
        {"changes_requested": {"user": {"display_name": "Carol"}, "date": "2026-06-03T23:30:00Z"}},
    ]
    result = pull_request_discussion("cloud", {"values": [], "activity": {"values": activity}})

    assert _entries(result) == [("approval", "Bob"), ("change-request", "Carol")]


def test_cloud_without_activity_has_no_verdicts() -> None:
    result = pull_request_discussion("cloud", {"values": []})

    assert result["comments"] == []
