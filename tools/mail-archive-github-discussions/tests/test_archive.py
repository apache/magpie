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

"""Offline contract tests at the gh process boundary; no token or network needed."""

import copy
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from typing import override
from urllib.parse import parse_qs, urlsplit

import pytest

from magpie_github_discussions import ArchiveError, GitHubDiscussions, queries
from magpie_github_discussions.cli import main

CHANNEL = "https://github.com/example/project/discussions"
CATEGORY_CHANNEL = CHANNEL + "/categories/security-announcements"
CATEGORY = {"id": "CAT", "slug": "security-announcements", "name": "Security Announcements"}
PUBLIC = {"nameWithOwner": "example/project", "isPrivate": False, "hasDiscussionsEnabled": True}


def connection(nodes=(), *, total=None, cursor=None):
    return {
        "nodes": list(nodes),
        "totalCount": len(nodes) if total is None else total,
        "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor},
    }


def repository(**fields):
    return {"repository": {**PUBLIC, **fields}}


def message(id, date="2026-10-01T12:00:00Z", *, author="alice", parent=None, replies=0):
    return {
        "id": id,
        "createdAt": date,
        "body": f"Markdown **{id}**\n\nKeep this body verbatim.",
        "author": {"login": author} if author else None,
        "replyTo": {"id": parent} if parent else None,
        "replies": {"totalCount": replies},
    }


def discussion(number=1, *, title="A discussion", comments=None, **fields):
    return {
        **message(f"D{number}", "2026-01-01T00:00:00Z"),
        "number": number,
        "title": title,
        "url": f"{CHANNEL}/{number}",
        "category": CATEGORY,
        "comments": connection() if comments is None else comments,
        **fields,
    }


def replies(parent, nodes, *, total=None, cursor=None, **fields):
    return {
        "node": {
            "id": parent,
            "discussion": {"id": "D1", "number": 1, "category": CATEGORY, "repository": PUBLIC},
            "replies": connection(nodes, total=total, cursor=cursor),
            **fields,
        }
    }


@pytest.fixture(autouse=True)
def gh(monkeypatch):
    pending = []
    calls = []
    environments = []

    class Replay:
        def __init__(self):
            self.calls = calls
            self.environments = environments

        def __call__(self, document, data=None, *, errors=None, code=0, raw=None):
            pending.append((document, data, errors, code, raw))

    def run(command, *, input, env, text, capture_output, timeout, check, encoding="latin-1"):
        assert command == [
            "gh",
            "api",
            "graphql",
            "--hostname",
            "github.com",
            "--method",
            "POST",
            "--input",
            "-",
        ]
        assert text and capture_output and timeout == 30 and check is False
        assert env["GH_PROMPT_DISABLED"] == "1"
        assert env["GH_NO_UPDATE_NOTIFIER"] == "1"
        assert env["GH_TELEMETRY"] == "false"
        assert "GH_DEBUG" not in env and "DEBUG" not in env
        environments.append(env)
        request = json.loads(input)
        calls.append(request)
        assert pending, "Unexpected gh invocation (tests must never use a live API)"
        document, data, errors, code, raw = pending.pop(0)
        assert request["query"] == document
        assert "mutation" not in document
        if isinstance(raw, Exception):
            raise raw
        body = {"data": data}
        if errors is not None:
            body["errors"] = errors
        # Simulate gh's UTF-8 output on a host where subprocess defaults to Latin-1.
        stdout = (raw if raw is not None else json.dumps(body, ensure_ascii=False)).encode("utf-8")
        return subprocess.CompletedProcess(command, code, stdout.decode(encoding), "PRIVATE stderr")

    monkeypatch.setattr(subprocess, "run", run)
    yield Replay()
    assert not pending, "Expected API page was not consumed"


def prepare(gh, category=False):
    gh(queries.REPOSITORY, repository())
    if category:
        gh(queries.CATEGORIES, repository(discussionCategories=connection([CATEGORY])))


def test_gh_environment_preserves_auth_without_prompts_or_debugging(gh, monkeypatch):
    inherited = {
        "GH_TOKEN": "test-env-credential",
        "GITHUB_TOKEN": "test-fallback-credential",
        "GH_CONFIG_DIR": "/operator/config/gh",
        "GH_HOST": "enterprise.example",
        "GH_DEBUG": "api",
        "DEBUG": "1",
        "GH_TELEMETRY": "log",
        "GH_PROMPT_DISABLED": "",
        "GH_NO_UPDATE_NOTIFIER": "",
    }
    for key, value in inherited.items():
        monkeypatch.setenv(key, value)
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion()))

    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1") is not None
    for env in gh.environments:
        for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR", "GH_HOST"):
            assert env[key] == inherited[key]
    # Only the child's environment changes; the operator's settings stay intact.
    assert all(os.environ[key] == value for key, value in inherited.items())


def test_url_operations_and_leap_month(gh):
    adapter = GitHubDiscussions(CHANNEL + "/")
    url = adapter.search_thread_url(2024, 2, 'CVE-2024-1234 in:title "hello world"')
    assert urlsplit(url).path == "/example/project/discussions"
    assert parse_qs(urlsplit(url).query) == {
        "discussions_q": ['CVE-2024-1234 in:title "hello world" created:2024-02-01..2024-02-29']
    }
    assert adapter.publication_signal_url() == CHANNEL
    assert not gh.calls


def test_category_search_uses_display_name_and_pages_categories(gh):
    gh(queries.REPOSITORY, repository())
    gh(
        queries.CATEGORIES,
        repository(
            discussionCategories=connection([{"id": "OTHER", "slug": "general"}], total=2, cursor="C1")
        ),
    )
    gh(queries.CATEGORIES, repository(discussionCategories=connection([CATEGORY], total=2)))
    adapter = GitHubDiscussions(CATEGORY_CHANNEL)
    url = adapter.search_thread_url(2026, 12, "something & 한글")
    assert parse_qs(urlsplit(url).query)["discussions_q"] == [
        'something & 한글 created:2026-12-01..2026-12-31 category:"Security Announcements"'
    ]
    assert gh.calls[-1]["variables"]["cursor"] == "C1"
    assert adapter.publication_signal_url() == CATEGORY_CHANNEL


@pytest.mark.parametrize(
    "channel",
    [
        "https://evil.example/owner/repo/discussions",
        "https://github.com.evil/owner/repo/discussions",
        "https://github.com@evil/owner/repo/discussions",
        "http://github.com/o/r/discussions",
        "https://github.com/o/../discussions",
        CHANNEL + "?q=hello",
        CHANNEL + "/1",
    ],
)
def test_invalid_channel(channel):
    with pytest.raises(ValueError):
        GitHubDiscussions(channel)


@pytest.mark.parametrize("suffix", ["/0", "/-1", "/2147483648", "/1?foo=bar", "/1#other", "/../1", "/%31"])
def test_invalid_thread_url_is_null_without_network(gh, suffix):
    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + suffix) is None
    assert not gh.calls


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/another/project/discussions/1",
        "https://github.com/example/elsewhere/discussions/1",
        "https://github.com.evil/example/project/discussions/1",
        "https://github.com@example.invalid/example/project/discussions/1",
    ],
)
def test_cross_repository_and_offsite_urls_are_not_requested(gh, url):
    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(url) is None
    assert not gh.calls


def test_complete_thread_paginates_comments_and_replies_and_preserves_parents(gh):
    prepare(gh, category=True)
    first = message("C1", "2026-10-01T01:00:00+02:00", replies=2)
    second = message("C2", "2026-10-01T02:00:00Z", author=None)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([first], total=2, cursor="C"))))
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([second], total=2))))
    # Reply-to-reply IDs may differ from the top-level comment ID.
    gh(
        queries.REPLIES,
        replies(
            "C1", [message("R1", "2026-10-01T03:00:00Z", parent="C1", author="bob")], total=2, cursor="R"
        ),
    )
    gh(queries.REPLIES, replies("C1", [message("R2", "2026-10-01T04:00:00Z", parent="R1")], total=2))
    result = GitHubDiscussions(CATEGORY_CHANNEL).fetch_thread_by_url(CHANNEL + "/1#discussioncomment-123")
    assert result is not None
    assert result["thread_id"] == "D1"
    assert result["list"] == CATEGORY_CHANNEL
    assert result["subject"] == "A discussion"
    assert result["participant_handles"] == ["@alice", "@bob"]
    assert [m["message_id"] for m in result["messages"]] == ["D1", "C1", "C2", "R1", "R2"]
    assert [m["in_reply_to"] for m in result["messages"]] == [None, "D1", "D1", "C1", "R1"]
    assert result["messages"][1]["date"] == "2026-09-30T23:00:00Z"
    assert result["messages"][1]["body"] == first["body"]
    assert result["messages"][2]["from"] is None
    assert gh.calls[3]["variables"]["cursor"] == "C"
    assert gh.calls[-1]["variables"] == {"id": "C1", "cursor": "R"}


def test_recent_threads_filter_and_sort_by_messages_not_edits(gh):
    prepare(gh)
    # Very old root, new reply; recently edited root without a new message;
    # and a second active thread whose latest message is a little older.
    one = discussion(1, updatedAt="2026-12-06T00:00:00Z", comments=connection([message("C", replies=1)]))
    two = discussion(2, updatedAt="2026-12-06T23:59:59Z")
    three = discussion(3, comments=connection([message("X", "2026-12-04T00:00:00Z")]))
    gh(queries.DISCUSSIONS, repository(discussions=connection([one, two], total=3, cursor="D")))
    gh(queries.THREAD, repository(discussion=one))
    gh(queries.REPLIES, replies("C", [message("R", "2026-12-05T00:00:00Z", parent="C")]))
    gh(queries.THREAD, repository(discussion=two))
    gh(queries.DISCUSSIONS, repository(discussions=connection([three], total=3)))
    gh(queries.THREAD, repository(discussion=three))
    result = GitHubDiscussions(CHANNEL).list_recent_threads("2026-12-04")
    assert result == [
        {
            "thread_id": "D1",
            "subject": "A discussion",
            "first_message_date": "2026-01-01T00:00:00Z",
            "last_message_date": "2026-12-05T00:00:00Z",
            "message_count": 3,
            "permalink": CHANNEL + "/1",
        },
        {
            "thread_id": "D3",
            "subject": "A discussion",
            "first_message_date": "2026-01-01T00:00:00Z",
            "last_message_date": "2026-12-04T00:00:00Z",
            "message_count": 2,
            "permalink": CHANNEL + "/3",
        },
    ]


@pytest.mark.parametrize(
    "fields", [{"isPrivate": True}, {"hasDiscussionsEnabled": False}, {"nameWithOwner": "other/repo"}]
)
@pytest.mark.parametrize("operation,expected", [("fetch", None), ("list", []), ("advisory", None)])
def test_unavailable_public_channel(gh, fields, operation, expected):
    gh(queries.REPOSITORY, repository(**fields))
    adapter = GitHubDiscussions(CHANNEL)
    if operation == "fetch":
        result = adapter.fetch_thread_by_url(CHANNEL + "/1")
    elif operation == "list":
        result = adapter.list_recent_threads("2026-01-01")
    else:
        result = adapter.resolve_advisory_announcement_url("CVE-2026-1234")
    assert result == expected
    assert len(gh.calls) == 1  # No private body request, even with a privileged gh token.


def test_deleted_thread(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=None))
    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1") is None


def test_missing_category_search(gh):
    gh(queries.REPOSITORY, repository())
    gh(queries.CATEGORIES, repository(discussionCategories=connection()))
    assert GitHubDiscussions(CATEGORY_CHANNEL).search_thread_url(2026, 1, "query") == ""


def test_thread_outside_configured_category(gh):
    prepare(gh, category=True)
    gh(queries.THREAD, repository(discussion=discussion(category={"id": "OTHER", "slug": "general"})))
    assert GitHubDiscussions(CATEGORY_CHANNEL).fetch_thread_by_url(CHANNEL + "/1") is None


def test_visibility_rechecked_on_reply_page(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([message("C", replies=1)]))))
    changed = {"id": "D1", "number": 1, "category": CATEGORY, "repository": {**PUBLIC, "isPrivate": True}}
    gh(queries.REPLIES, replies("C", [message("R", parent="C")], discussion=changed))
    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1") is None


@pytest.mark.parametrize("identifier", ["CVE-2026-1234", "GHSA-cfgh-jmpq-rvwx"])
def test_advisory_only_matches_root_title_in_configured_channel(gh, identifier):
    prepare(gh, category=True)
    titles = [
        f"Question about {identifier}",
        f"Re: {identifier}: details",
        f"Fwd: {identifier}: details",
        f"{identifier}5: other ID",
        f"{identifier}: ",
        f"{identifier}: Release details",
    ]
    nodes = [discussion(i + 1, title=title, body=identifier) for i, title in enumerate(titles)]
    gh(queries.DISCUSSIONS, repository(discussions=connection(nodes[:3], total=6, cursor="D")))
    gh(queries.DISCUSSIONS, repository(discussions=connection(nodes[3:], total=6)))
    assert GitHubDiscussions(CATEGORY_CHANNEL).resolve_advisory_announcement_url(identifier) == CHANNEL + "/6"
    assert gh.calls[-1]["variables"]["category"] == "CAT"


@pytest.mark.parametrize(
    "titles,expected", [([], None), (["Mention CVE-2026-1234", "Re: CVE-2026-1234: description"], None)]
)
def test_advisory_no_announcement(gh, titles, expected):
    prepare(gh)
    gh(
        queries.DISCUSSIONS,
        repository(discussions=connection([discussion(i + 1, title=t) for i, t in enumerate(titles)])),
    )
    assert GitHubDiscussions(CHANNEL).resolve_advisory_announcement_url("CVE-2026-1234") == expected


def test_ambiguous_advisory_fails(gh):
    prepare(gh)
    gh(
        queries.DISCUSSIONS,
        repository(
            discussions=connection(
                [discussion(1, title="CVE-2026-1234: first"), discussion(2, title="CVE-2026-1234: second")]
            )
        ),
    )
    with pytest.raises(ArchiveError, match="Multiple advisory"):
        GitHubDiscussions(CHANNEL).resolve_advisory_announcement_url("CVE-2026-1234")


@pytest.mark.parametrize("error_type", ["NOT_FOUND", "FORBIDDEN", "UNAUTHORIZED"])
def test_unavailable_graphql_resource(gh, error_type):
    gh(queries.REPOSITORY, errors=[{"type": error_type, "message": "SECRET"}], code=1)
    assert GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1") is None


@pytest.mark.parametrize(
    "response",
    [
        {"errors": [{"type": "RATE_LIMITED", "message": "SECRET"}]},
        {"raw": "SECRET invalid JSON", "code": 1},
        {"data": repository(), "code": 1},
        {"raw": subprocess.TimeoutExpired("gh", 30)},
        {"raw": FileNotFoundError("gh")},
        {"data": repository(isPrivate=None)},
        {"raw": "[]"},
    ],
)
def test_errors_are_sanitized_and_cli_stdout_is_empty(gh, capsys, response):
    gh(queries.REPOSITORY, **response)
    assert main(["--list", CHANNEL, "fetch-thread-by-url", CHANNEL + "/1"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "SECRET" not in captured.err and "PRIVATE" not in captured.err
    assert "GitHub Discussions:" in captured.err


@pytest.mark.parametrize(
    "bad_connection",
    [
        connection([message("C")], total=2),
        connection([message("C"), message("C")]),
        connection([None]),
        {"nodes": [], "totalCount": 0, "pageInfo": {}},
        connection([], total=1, cursor="stuck"),
    ],
)
def test_incomplete_connections_fail(gh, bad_connection):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=bad_connection)))
    with pytest.raises(ArchiveError):
        GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1")


@pytest.mark.parametrize(
    "second",
    [
        connection([message("C2")], total=3, cursor="same"),
        connection([message("C2")], total=4),
    ],
)
def test_stuck_cursor_or_changed_count_fails(gh, second):
    prepare(gh)
    gh(
        queries.THREAD,
        repository(discussion=discussion(comments=connection([message("C1")], total=3, cursor="same"))),
    )
    gh(queries.THREAD, repository(discussion=discussion(comments=second)))
    with pytest.raises(ArchiveError):
        GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1")


def test_partial_graphql_page_never_returns_success(gh, capsys):
    prepare(gh)
    gh(
        queries.THREAD,
        repository(discussion=discussion(comments=connection([message("C1")], total=2, cursor="C"))),
    )
    gh(
        queries.THREAD,
        repository(discussion=discussion()),
        errors=[{"type": "INTERNAL", "message": "PRIVATE body"}],
    )
    assert main(["--list", CHANNEL, "fetch-thread-by-url", CHANNEL + "/1"]) == 1
    assert capsys.readouterr().out == ""


def test_request_budget_applies_across_nested_pages(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([message("C", replies=1)]))))
    with pytest.raises(ArchiveError, match="Request budget"):
        GitHubDiscussions(CHANNEL, max_requests=2).fetch_thread_by_url(CHANNEL + "/1")


def test_message_budget_is_not_truncation(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([message("C")]))))
    with pytest.raises(ArchiveError, match="Message budget"):
        GitHubDiscussions(CHANNEL, max_messages=1).fetch_thread_by_url(CHANNEL + "/1")


def test_unknown_reply_parent_fails(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([message("C", replies=1)]))))
    gh(queries.REPLIES, replies("C", [message("R", parent="not-returned")]))
    with pytest.raises(ArchiveError, match="missing reply parents"):
        GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1")


def test_malformed_response_url_fails(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(url="https://evil.example/discussions/1")))
    with pytest.raises(ArchiveError, match="unexpected discussion URL"):
        GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1")


def test_nested_reply_response_must_belong_to_thread(gh):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(comments=connection([message("C", replies=1)]))))
    bad = copy.deepcopy(replies("C", [message("R", parent="C")]))
    bad["node"]["discussion"]["id"] = "different"
    gh(queries.REPLIES, bad)
    with pytest.raises(ArchiveError, match="wrong discussion"):
        GitHubDiscussions(CHANNEL).fetch_thread_by_url(CHANNEL + "/1")


@pytest.mark.parametrize(
    "since", ["last week", "2026-01-01T00:00:00", "2026-02-30", "0001-01-01T00:00:00+01:00"]
)
def test_invalid_since_is_rejected_before_network(since):
    with pytest.raises(ValueError, match="ISO-8601"):
        GitHubDiscussions(CHANNEL).list_recent_threads(since)


@pytest.mark.parametrize("duration,days", [("24h", 1), ("7d", 7), ("2w", 14)])
def test_relative_since_cli_has_one_inclusive_utc_cutoff(gh, monkeypatch, capsys, duration, days):
    now = datetime(2026, 12, 8, 12, 34, 56, tzinfo=UTC)
    calls = []

    class Clock(datetime):
        @classmethod
        @override
        def now(cls, tz=None):
            calls.append(tz)
            return now

    monkeypatch.setattr("magpie_github_discussions.datetime", Clock)
    cutoff = now - timedelta(days=days)
    threads = [
        discussion(i, comments=connection([message(f"C{i}", (cutoff + delta).isoformat())]))
        for i, delta in enumerate((timedelta(microseconds=-1), timedelta(), timedelta(seconds=1)), 1)
    ]
    prepare(gh)
    gh(queries.DISCUSSIONS, repository(discussions=connection(threads)))
    for thread in threads:
        gh(queries.THREAD, repository(discussion=thread))
    assert main(["--list", CHANNEL, "list-recent-threads", "--since", duration]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [thread["thread_id"] for thread in result] == ["D3", "D2"]
    assert calls == [UTC]


@pytest.mark.parametrize(
    "since", ["0d", "-7d", "1.5h", "1h30m", "1mo", "1y", "7D", "007d", " 7d", "1000000h", "999999w"]
)
def test_invalid_relative_since_is_rejected_before_network(since):
    with pytest.raises(ValueError):
        GitHubDiscussions(CHANNEL).list_recent_threads(since)


@pytest.mark.parametrize("year,month", [(2026, 0), (2026, 13), (99, 1), (True, 1)])
def test_invalid_search_dates(year, month):
    with pytest.raises(ValueError):
        GitHubDiscussions(CHANNEL).search_thread_url(year, month, "x")


def test_cli_json_null_string_and_usage_error(capsys):
    assert main(["--list", CHANNEL, "fetch-thread-by-url", "bad"]) == 0
    assert json.loads(capsys.readouterr().out) is None
    assert main(["--list", CHANNEL, "publication-signal-url"]) == 0
    assert json.loads(capsys.readouterr().out) == CHANNEL
    with pytest.raises(SystemExit) as error:
        main(["--list", CHANNEL, "--max-requests", "0", "publication-signal-url"])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "max_requests must be between 1 and 10000" in captured.err


def test_disappearing_thread_does_not_erase_other_scan_results(gh, capsys):
    prepare(gh)
    first = discussion(1, createdAt="2026-12-01T00:00:00Z")
    gh(queries.DISCUSSIONS, repository(discussions=connection([first, discussion(2)])))
    gh(queries.THREAD, repository(discussion=first))
    gh(queries.THREAD, repository(discussion=None))
    assert main(["--list", CHANNEL, "list-recent-threads", "--since", "2026-12-01"]) == 1
    assert capsys.readouterr().out == ""


def test_recent_scan_has_one_shared_message_budget(gh):
    prepare(gh)
    gh(queries.DISCUSSIONS, repository(discussions=connection([discussion(1), discussion(2)])))
    gh(queries.THREAD, repository(discussion=discussion(1)))
    gh(queries.THREAD, repository(discussion=discussion(2)))
    with pytest.raises(ArchiveError, match="Message budget"):
        GitHubDiscussions(CHANNEL, max_messages=1).list_recent_threads("2026-01-01")


def test_empty_body_and_offset_cutoff(gh):
    prepare(gh)
    root = discussion(createdAt="2026-12-01T00:00:00Z", body="")
    gh(queries.DISCUSSIONS, repository(discussions=connection([root])))
    gh(queries.THREAD, repository(discussion=root))
    result = GitHubDiscussions(CHANNEL).list_recent_threads("2026-12-01T01:00:00+01:00")
    assert len(result) == 1
    assert result[0]["message_count"] == 1


def test_cli_structured_thread_result_preserves_utf8(gh, capsys):
    prepare(gh)
    gh(queries.THREAD, repository(discussion=discussion(title="Café", body="한글 본문")))
    assert main(["--list", CHANNEL, "fetch-thread-by-url", CHANNEL + "/1"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["thread_id"] == "D1"
    assert result["subject"] == "Café"
    assert len(result["messages"]) == 1
    assert result["messages"][0]["body"] == "한글 본문"


def test_advisory_scan_budget_exhaustion_is_not_no_match(gh):
    prepare(gh)
    with pytest.raises(ArchiveError, match="Request budget"):
        GitHubDiscussions(CHANNEL, max_requests=1).resolve_advisory_announcement_url("CVE-2026-1234")


def test_empty_channel(gh):
    prepare(gh)
    gh(queries.DISCUSSIONS, repository(discussions=connection()))
    assert GitHubDiscussions(CHANNEL).list_recent_threads("2026-12-01") == []


@pytest.mark.parametrize(
    "identifier", ["CVE-2026-123", "GHSA-aaaa-bbbb-cccc", "CVE-2026-1234 in:title", "CVE-٢٠٢٦-١٢٣٤"]
)
def test_invalid_advisory_identifiers(identifier):
    with pytest.raises(ValueError, match="CVE or GHSA"):
        GitHubDiscussions(CHANNEL).resolve_advisory_announcement_url(identifier)
