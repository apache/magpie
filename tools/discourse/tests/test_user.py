# SPDX-License-Identifier: Apache-2.0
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

"""Exercise user profiles and activity through the CLI with an offline forum."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from email.message import Message
from typing import Any

import pytest

from magpie_discourse import client, topics
from magpie_discourse import main as package_main

BASE = "https://forum.example.test/community"
DATE = "2026-10-20T12:34:56Z"
PROFILE = {"user": {"id": 7, "username": "Alice", "created_at": "2020-01-02T00:00:00Z"}}


def action(topic: int, number: int = 1, **fields: Any) -> dict[str, Any]:
    return {
        "action_type": 4 if number == 1 else 5,
        "target_user_id": 7,
        "acting_user_id": 7,
        "user_id": 7,
        "topic_id": topic,
        "post_number": number,
        "post_id": None if number == 1 else 123,
        "post_type": None if number == 1 else 1,
        "title": "Release testing",
        "created_at": DATE,
        "excerpt": "An <em>example</em> 🐦",
        "hidden": None if number == 1 else False,
        "deleted": False,
        **fields,
    }


def page(*rows: Any) -> dict[str, Any]:
    return {"user_actions": list(rows)}


def serve(monkeypatch: pytest.MonkeyPatch, *responses: Any) -> list[urllib.request.Request]:
    monkeypatch.setenv("DISCOURSE_URL", BASE)
    monkeypatch.delenv("DISCOURSE_API_KEY", raising=False)
    monkeypatch.delenv("DISCOURSE_API_USERNAME", raising=False)
    requests = []

    def open_request(request: urllib.request.Request, timeout: float, *, base_url: str) -> io.BytesIO:
        assert request.get_method() == "GET"
        assert base_url == BASE
        client.SameOriginRedirectHandler(BASE).check_request(request)
        requests.append(request)
        response = responses[len(requests) - 1]
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(response if isinstance(response, bytes) else json.dumps(response).encode())

    monkeypatch.setattr(client, "_urlopen", open_request)
    return requests


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = package_main(["user", *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_profile_and_distinct_posts_use_the_forum_identity_and_subpath(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    user = {**PROFILE["user"], "name": "Alice 👋", "email": "private@example.org", "api_key": "secret"}
    requests = serve(
        monkeypatch,
        {"user": user},
        page(action(42, 3, edit_reason="private"), action(42), action(23)),
    )
    code, out, err = run(capsys, "@alice")
    assert (code, err) == (0, "")
    assert out.isascii()
    assert [req.full_url for req in requests] == [
        f"{BASE}/u/alice.json?skip_track_visit=true",
        f"{BASE}/user_actions.json?username=Alice&filter=4%2C5&offset=0&limit=31",
    ]
    assert all(not req.has_header("Api-key") for req in requests)
    result = json.loads(out)
    reply = {
        "kind": "reply",
        "thread_id": "42",
        "subject": "Release testing",
        "post_number": 3,
        "from": "@Alice",
        "date": DATE,
        "excerpt": "An <em>example</em> 🐦",
        "url": f"{BASE}/t/42/3",
    }
    first = {**reply, "kind": "topic", "post_number": 1, "url": f"{BASE}/t/42/1"}
    assert result == {
        "user_id": 7,
        "handle": "@Alice",
        "name": "Alice 👋",
        "created_at": user["created_at"],
        "profile_url": f"{BASE}/u/Alice",
        "authenticated": False,
        "since": None,
        "recent_activity": [reply, first, {**first, "thread_id": "23", "url": f"{BASE}/t/23/1"}],
        "truncated": False,
    }
    for item in result["recent_activity"]:
        assert topics.parse_topic_ref(item["url"], client.load_config()) == int(item["thread_id"])


def test_unicode_handle_is_separate_from_the_api_username(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    profile = {"user": {**PROFILE["user"], "username": "甲.乙"}}
    requests = serve(monkeypatch, profile, page())
    monkeypatch.setenv("DISCOURSE_API_KEY", "test-key")
    monkeypatch.setenv("DISCOURSE_API_USERNAME", "reader")
    code, out, err = run(capsys, "甲.乙")
    assert (code, err, len(requests)) == (0, "", 2)
    assert requests[0].full_url == f"{BASE}/u/%E7%94%B2.%E4%B9%99.json?skip_track_visit=true"
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(requests[1].full_url).query)["username"] == ["甲.乙"]
    assert all(
        r.get_header("Api-username") == "reader" and r.get_header("Api-key") == "test-key" for r in requests
    )
    result = json.loads(out)
    assert result["profile_url"] == f"{BASE}/u/%E7%94%B2.%E4%B9%99"
    assert result["handle"] == "@甲.乙"
    assert result["name"] is None
    assert result["authenticated"] is True
    assert "test-key" not in out and "reader" not in out
    assert result["recent_activity"] == []
    assert result["truncated"] is False


def test_api_username_alone_is_anonymous(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    requests = serve(monkeypatch, PROFILE, page())
    monkeypatch.setenv("DISCOURSE_API_USERNAME", "reader")
    code, out, err = run(capsys, "alice")
    assert (code, err) == (0, "")
    assert all(not r.has_header("Api-key") and not r.has_header("Api-username") for r in requests)
    assert json.loads(out)["authenticated"] is False


def test_authenticated_read_only_filters_explicit_visibility_markers(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    # Staff can receive a full profile without an inactive flag and a null hidden marker on a topic.
    serve(monkeypatch, PROFILE, page(action(1, hidden=True), action(2, deleted=True), action(3, hidden=None)))
    monkeypatch.setenv("DISCOURSE_API_KEY", "test-key")
    monkeypatch.setenv("DISCOURSE_API_USERNAME", "reader")
    code, out, err = run(capsys, "alice")
    assert (code, err) == (0, "")
    result = json.loads(out)
    assert result["authenticated"] is True
    assert [item["thread_id"] for item in result["recent_activity"]] == ["3"]


def test_split_reply_keeps_its_kind_at_post_one(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    moved = action(50, 1, action_type=5, post_type=1, post_id=999, hidden=False)
    serve(monkeypatch, PROFILE, page(moved, action(42)))
    code, out, err = run(capsys, "alice")
    assert (code, err) == (0, "")
    reply, topic = json.loads(out)["recent_activity"]
    assert (reply["kind"], reply["url"]) == ("reply", f"{BASE}/t/50/1")
    assert topics.parse_topic_ref(reply["url"], client.load_config()) == 50
    assert topic["kind"] == "topic"


def test_reassigned_posts_follow_the_current_author(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    # A transfer keeps the old actor. A chronological merge can change the author of an old topic action.
    serve(monkeypatch, PROFILE, page(action(42, 3, acting_user_id=99), action(43, user_id=99)), page())
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert (code, err) == (0, "")
    result = json.loads(out)
    assert [(p["from"], p["url"]) for p in result["recent_activity"]] == [("@Alice", f"{BASE}/t/42/3")]
    assert result["truncated"] is False


def test_merge_without_a_replacement_action_does_not_imply_truncation(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    requests = serve(monkeypatch, PROFILE, page(action(42, user_id=99)))
    code, out, err = run(capsys, "alice")
    assert (code, err, len(requests)) == (0, "", 2)
    result = json.loads(out)
    assert result["recent_activity"] == []
    assert result["truncated"] is False


@pytest.mark.parametrize(
    "args",
    [
        [handle]
        for handle in (
            "",
            "@",
            "@@alice",
            "a b",
            "a\nb",
            ".",
            "..",
            "a/b",
            "a\\b",
            "a%2fb",
            "%2541",
            "alice.json",
            "https://other.test",
            "a?b",
            "a#b",
        )
    ]
    + [
        ["alice", "--limit", "0"],
        ["alice", "--limit", "-1"],
        ["alice", "--since", "2026-02-30"],
        ["alice", "--since", "2026-10-20T12:00:00"],
        ["alice", "--since", "2026-10-20T12:00:00.1234567Z"],
    ],
)
def test_invalid_inputs_make_no_request(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, args: list[str]
) -> None:
    requests = serve(monkeypatch)
    code, out, err = run(capsys, *args)
    assert (code, out, requests) == (1, "", [])
    assert "magpie-discourse error:" in err


@pytest.mark.parametrize("args", [[], ["alice", "--limit", "xyz"]])
def test_usage_errors(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    requests = serve(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        package_main(["user", *args])
    assert exc.value.code == 2 and not requests


@pytest.mark.parametrize("extra", [False, True])
def test_limit_counts_only_distinct_eligible_posts_across_overlapping_pages(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, extra: bool
) -> None:
    last = [action(12)] if extra else []
    requests = serve(
        monkeypatch,
        PROFILE,
        page(action(8), action(8, 2, post_type=3), action(9, 3, hidden=True)),
        page(
            action(9, 3, hidden=True),
            action(10, 2, post_type=2),
            action(10, 3, post_type=4),
            action(8),
            action(8, 4),
            action(11, deleted=True),
            *last,
        ),
    )
    code, out, err = run(capsys, "alice", "--limit", "2")
    assert (code, err) == (0, "")
    assert [r.full_url for r in requests[1:]] == [
        f"{BASE}/user_actions.json?username=Alice&filter=4%2C5&offset=0&limit=3",
        f"{BASE}/user_actions.json?username=Alice&filter=4%2C5&offset=3&limit=100",
    ]
    result = json.loads(out)
    assert result["truncated"] is extra
    assert [p["url"] for p in result["recent_activity"]] == [f"{BASE}/t/8/1", f"{BASE}/t/8/4"]


@pytest.mark.parametrize("since", ["2026-10-20", "2026-10-20T08:00:00+08:00"])
def test_inclusive_cutoff_stops_on_older_activity(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, since: str
) -> None:
    requests = serve(
        monkeypatch,
        PROFILE,
        page(
            action(2),
            action(3, created_at="2026-10-19T20:00:00-04:00", excerpt=None),
            action(4, 3, post_type=None, created_at="2026-10-19T23:59:59.999999Z"),
        ),
    )
    code, out, err = run(capsys, "alice", "--since", since, "--limit", "2")
    assert (code, err, len(requests)) == (0, "", 2)
    result = json.loads(out)
    assert result["since"] == "2026-10-20T00:00:00Z"
    assert [p["thread_id"] for p in result["recent_activity"]] == ["2", "3"]
    assert result["recent_activity"][1]["excerpt"] is None
    assert result["truncated"] is False


def test_cutoff_stops_selection_on_a_later_page(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    first = page(action(1), action(1))
    older = {"target_user_id": 7, "created_at": "2025-12-31T23:59:59Z"}
    last = page(older, {"target_user_id": 7})
    requests = serve(monkeypatch, PROFILE, first, last)
    code, out, err = run(capsys, "alice", "--since", "2026-01-01", "--limit", "1")
    assert (code, err, len(requests)) == (0, "", 3)
    result = json.loads(out)
    assert [p["thread_id"] for p in result["recent_activity"]] == ["1"]
    assert result["truncated"] is False


@pytest.mark.parametrize(
    "rows",
    [
        page(action(1), action(2, created_at=None)),
        page(action(1), action(2, 3, created_at="2026-01-01T00:00:00Z", post_type=None)),
        page(action(1), action(2, created_at="2025-12-31T23:59:59Z"), {"target_user_id": 8}),
    ],
)
def test_cutoff_preserves_time_selection_and_ownership_checks(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, rows: dict[str, Any]
) -> None:
    serve(monkeypatch, PROFILE, rows)
    code, out, err = run(capsys, "alice", "--since", "2026-01-01")
    assert (code, out) == (1, "")
    assert "magpie-discourse error:" in err


def test_activity_page_size_is_capped_independently_of_the_output_limit(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    first = page(*(action(n) for n in range(1, 101)))
    requests = serve(monkeypatch, PROFILE, first, page(action(101), action(102), action(103, user_id=99)))
    code, out, err = run(capsys, "alice", "--limit", "101")
    assert (code, err) == (0, "")
    assert [r.full_url.split("&offset=")[1] for r in requests[1:]] == ["0&limit=100", "100&limit=100"]
    result = json.loads(out)
    assert len(result["recent_activity"]) == 101
    assert result["truncated"] is True


def test_filtered_stream_uses_full_sized_continuations(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    rows = [action(n, 2, post_type=3) for n in range(1, 311)]
    pages = [page(*rows[:31]), *(page(*rows[i : i + 100]) for i in range(31, len(rows), 100))]
    requests = serve(monkeypatch, PROFILE, *pages)
    code, out, err = run(capsys, "alice")
    assert (code, err, len(requests)) == (0, "", 5)
    assert [req.full_url.split("&offset=")[1] for req in requests[1:]] == [
        "0&limit=31",
        "31&limit=100",
        "131&limit=100",
        "231&limit=100",
    ]
    result = json.loads(out)
    assert result["recent_activity"] == [] and not result["truncated"]


def test_no_search_window_on_filtered_activity(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    pages = [page(action(1, 2, post_type=3), action(1, 3, hidden=True))]
    pages.extend(page(*(action(n, i, post_type=3) for i in range(2, 102))) for n in range(2, 11))
    requests = serve(monkeypatch, PROFILE, *pages, page(action(11), action(12)))
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert (code, err, len(requests)) == (0, "", 12)
    result = json.loads(out)
    assert result["truncated"] is True
    assert [p["thread_id"] for p in result["recent_activity"]] == ["11"]


@pytest.mark.parametrize(
    "fields",
    [
        {"profile_hidden": True},
        {"inactive": True},
        {"profile_hidden": "false"},
        {"id": True},
        {"id": None},
        {"username": "Another"},
        {"name": {}},
        {"created_at": "yesterday"},
    ],
)
def test_unavailable_or_invalid_profile_stops_before_activity(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, fields: dict[str, Any]
) -> None:
    requests = serve(monkeypatch, {"user": {**PROFILE["user"], **fields}})
    code, out, err = run(capsys, "alice")
    assert (code, out, len(requests)) == (1, "", 1)
    assert "magpie-discourse error:" in err


def test_historical_actor_is_optional(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    first = action(1)
    del first["acting_user_id"]
    serve(monkeypatch, PROFILE, page(first, action(2, acting_user_id=None), action(3, acting_user_id="old")))
    code, out, err = run(capsys, "alice")
    assert (code, err) == (0, "")
    assert [p["thread_id"] for p in json.loads(out)["recent_activity"]] == ["1", "2", "3"]


def test_filtered_rows_need_no_title_or_excerpt(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    rows = page(
        action(1),
        action(2, deleted=True, title=None),
        action(3, hidden=True, excerpt=[]),
        action(4, 2, post_type=3, title=None),
        action(5, user_id=99, excerpt=[]),
        action(1, title=None),
        action(6),
        action(7, created_at="2025-12-31T23:59:59Z", title=None),
    )
    serve(monkeypatch, PROFILE, rows)
    code, out, err = run(capsys, "alice", "--since", "2026-01-01")
    assert (code, err) == (0, "")
    result = json.loads(out)
    assert [p["thread_id"] for p in result["recent_activity"]] == ["1", "6"]
    assert result["truncated"] is False


@pytest.mark.parametrize(
    "last",
    [
        None,
        action(1, action_type=6),
        action(1, 2, action_type=4),
        action(1, target_user_id=8),
        action(1, user_id=7.0),
        action(1, 2, post_type=None),
        action(1, 2, post_type=True),
        action(0),
        action(1, True),
        action(1, created_at="2026-01-01"),
        action(1, title=None),
        action(1, excerpt=[]),
        action(1, hidden="true"),
        action(1, deleted=0),
    ],
)
def test_invalid_selection_or_output_data_fails_without_partial_results(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, last: Any
) -> None:
    serve(monkeypatch, PROFILE, page(action(7), last))
    code, out, err = run(capsys, "alice")
    assert code == 1 and out == "" and "magpie-discourse error:" in err


def test_lookahead_only_needs_eligibility_and_tail_only_needs_ownership(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    first = page(action(7), action(7))
    last = page(action(8, title=None, excerpt=[]), {"target_user_id": 7})
    requests = serve(monkeypatch, PROFILE, first, last)
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert (code, err, len(requests)) == (0, "", 3)
    result = json.loads(out)
    assert [p["thread_id"] for p in result["recent_activity"]] == ["7"]
    assert result["truncated"] is True


@pytest.mark.parametrize("last", [None, {}, {"target_user_id": 7.0}, action(9, target_user_id=8)])
def test_stream_ownership_is_checked_even_after_truncation(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, last: Any
) -> None:
    serve(monkeypatch, PROFILE, page(action(7), action(7)), page(action(8), last))
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert code == 1 and out == "" and "magpie-discourse error:" in err


def test_repeated_short_last_page_is_a_valid_end(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    rows = page(action(1), action(2, 3, post_type=3))
    requests = serve(monkeypatch, PROFILE, rows, rows)
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert (code, err, len(requests)) == (0, "", 3)
    assert json.loads(out)["truncated"] is False


def test_full_page_overlap_recovers_after_new_filtered_rows(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    first = page(*(action(n) for n in range(1, 101)))
    filtered = page(*(action(n, 2, post_type=3) for n in range(1, 101)))
    requests = serve(monkeypatch, PROFILE, first, first, filtered, filtered, page(action(101)))
    code, out, err = run(capsys, "alice", "--limit", "100")
    assert (code, err, len(requests)) == (0, "", 6)
    assert requests[-1].full_url.endswith("offset=400&limit=100")
    result = json.loads(out)
    assert len(result["recent_activity"]) == 100 and result["truncated"]


def test_two_full_pages_without_new_raw_posts_fail_even_if_reordered(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    rows = [action(n) for n in range(1, 101)]
    requests = serve(monkeypatch, PROFILE, page(*rows), page(*reversed(rows)), page(*rows))
    code, out, err = run(capsys, "alice", "--limit", "100")
    assert (code, out, len(requests)) == (1, "", 4)
    assert "no new posts" in err


@pytest.mark.parametrize("error", [{}, {"user_actions": None}, b"not json", TimeoutError()])
def test_bad_activity_response(monkeypatch: pytest.MonkeyPatch, capsys: Any, error: Any) -> None:
    serve(monkeypatch, PROFILE, error)
    code, out, err = run(capsys, "alice")
    assert code == 1 and out == "" and "magpie-discourse error:" in err


@pytest.mark.parametrize("status", [403, 404, 429])
@pytest.mark.parametrize("stage", ["profile", "first", "lookahead"])
def test_failed_reads_stop_without_retry_or_partial_output(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, status: int, stage: str
) -> None:
    headers = Message()
    headers["Retry-After"] = "17"
    message = "The requested URL or resource could not be found."
    body = json.dumps({"errors": [message]}).encode() if status == 404 else b""
    failure = urllib.error.HTTPError(BASE, status, "error", headers, io.BytesIO(body))
    before = {"profile": [], "first": [PROFILE], "lookahead": [PROFILE, page(action(1), action(1))]}
    requests = serve(monkeypatch, *before[stage], failure)
    code, out, err = run(capsys, "alice", "--limit", "1")
    assert (code, out, len(requests)) == (1, "", len(before[stage]) + 1)
    assert f"HTTP {status}" in err
    assert ("activity" in err.lower()) == (status == 404 and stage != "profile")
    if status == 404:
        assert err.rstrip().endswith(message)
    if status == 429:
        assert "retry after 17 seconds" in err
