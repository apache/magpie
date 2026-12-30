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

import http.client
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from email.message import Message
from pathlib import Path
from types import TracebackType
from typing import Any, override

import pytest

from magpie_chat_matrix import client, messages, rooms, users
from magpie_chat_matrix import main as package_main
from magpie_chat_matrix.client import (
    MatrixConfig,
    MatrixError,
    MatrixNotFoundError,
    NoRedirectHandler,
    load_config,
)

BASE = "https://matrix.example.test"
CONFIG = MatrixConfig(base_url=BASE, access_token="secret-token")
ME = "@octocat:example.test"
DAY = date(2026, 10, 5)
NOON = 1791201600000  # 2026-10-05T12:00:00Z in milliseconds


class FakeResponse(io.BytesIO):
    @override
    def __enter__(self) -> FakeResponse:
        return self

    @override
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()


def http_error(code: int, body: Any = None, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    payload = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode("utf-8")
    message = Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(BASE, code, "error", message, io.BytesIO(payload))


NOT_FOUND = {"errcode": "M_NOT_FOUND", "error": "Event not found."}


class FakeHomeserver:
    """Serve canned JSON by decoded API path and record every request; an unknown path is a 404."""

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
        self.requests.append(request)
        path = urllib.parse.unquote(urllib.parse.urlsplit(request.full_url).path)
        reply = self.routes.get(path.removeprefix(client.API_PREFIX), http_error(404, NOT_FOUND))
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, bytes):
            return FakeResponse(reply)
        return FakeResponse(json.dumps(reply).encode("utf-8"))

    def paths(self) -> list[str]:
        return [urllib.parse.unquote(urllib.parse.urlsplit(r.full_url).path) for r in self.requests]


def serve(monkeypatch: pytest.MonkeyPatch, routes: dict[str, Any]) -> FakeHomeserver:
    server = FakeHomeserver(routes)
    monkeypatch.setattr(client, "_urlopen", server)
    return server


def room_routes(room_id: str, **state: Any) -> dict[str, Any]:
    return {f"/rooms/{room_id}/state/{event_type}/": content for event_type, content in state.items()}


PUBLIC = {"m.room.join_rules": {"join_rule": "public"}}


def message(event_id: str, body: Any, stamp: int = NOON, sender: str = ME, **content: Any) -> dict[str, Any]:
    return {
        "type": "m.room.message",
        "event_id": event_id,
        "sender": sender,
        "origin_server_ts": stamp,
        "content": {"msgtype": "m.text", "body": body, **content},
    }


def reply_to(event_id: str) -> dict[str, Any]:
    return {"m.relates_to": {"m.in_reply_to": {"event_id": event_id}}}


CHANNEL = {"id": "!room", "name": "General", "is_private": False}


def search(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, Any], **kwargs: Any
) -> tuple[dict[str, Any], FakeHomeserver]:
    server = serve(monkeypatch, routes)
    found = messages.search_messages(CONFIG, ME, DAY, DAY, [CHANNEL], **kwargs)
    return found, server


# --- configuration


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://matrix.example.test", "https://matrix.example.test"),
        ("https://matrix.example.test:8448/", "https://matrix.example.test:8448"),
        ("http://localhost:8008", "http://localhost:8008"),
        ("http://127.0.0.1:8008", "http://127.0.0.1:8008"),
        ("http://[::1]:8008", "http://[::1]:8008"),
    ],
)
def test_load_config_accepts_https_and_loopback_http(
    monkeypatch: pytest.MonkeyPatch, url: str, expected: str
) -> None:
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", url)
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", " tok \n")

    assert load_config() == MatrixConfig(base_url=expected, access_token="tok")


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("", "is required"),
        ("http://matrix.example.test", "https://"),
        ("http://localhost.example.test", "https://"),
        ("ftp://matrix.example.test", "https://"),
        ("https://", "must name a host"),
        ("https://user:pw@matrix.example.test", "credentials"),
        ("https://matrix.example.test?x=1", "credentials"),
        ("https://matrix.example.test#x", "credentials"),
        ("https://matrix.example.test/_matrix", "without a path"),
        ("https://matrix.example.test:port", "host and port"),
        ("http://[::1", "host and port"),
    ],
)
def test_load_config_rejects_unsafe_homeserver_urls(
    monkeypatch: pytest.MonkeyPatch, url: str, reason: str
) -> None:
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", url)
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", "tok")

    with pytest.raises(MatrixError, match=reason):
        load_config()


def test_load_config_reads_the_token_file_under_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", BASE)
    monkeypatch.delenv("MATRIX_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    token_file = tmp_path / client.TOKEN_FILE
    token_file.parent.mkdir(parents=True)
    token_file.write_text("from-file\n", encoding="utf-8")

    assert load_config().access_token == "from-file"


@pytest.mark.parametrize("token", ["", "two words", "töken"])
def test_load_config_rejects_a_missing_or_malformed_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, token: str
) -> None:
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", BASE)
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", token)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    with pytest.raises(MatrixError, match="access token"):
        load_config()


# --- HTTP client


def test_get_json_sends_the_token_and_encodes_each_path_segment(monkeypatch: pytest.MonkeyPatch) -> None:
    server = serve(monkeypatch, {"/rooms/!a/../b:x/event/$e/1": {"ok": True}})

    assert client.get_json(CONFIG, ["rooms", "!a/../b:x", "event", "$e/1"]) == {"ok": True}
    request = server.requests[0]
    assert request.full_url == f"{BASE}/_matrix/client/v3/rooms/%21a%2F..%2Fb%3Ax/event/%24e%2F1"
    assert request.get_header("Authorization") == "Bearer secret-token"
    assert request.get_method() == "GET"


def test_only_get_requests_are_sent() -> None:
    request = urllib.request.Request(f"{BASE}/_matrix/client/v3/joined_rooms", data=b"{}", method="POST")

    with pytest.raises(MatrixError, match="Only GET"):
        client._urlopen(request, 1)


def test_requests_ask_the_server_to_leave_the_connection_open(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, str] = {}

    def record(
        self: Any, method: str, url: str, body: Any = None, headers: Any = None, **kwargs: Any
    ) -> None:
        sent.update(headers)

    monkeypatch.setattr(http.client.HTTPSConnection, "request", record)
    connection = client._KeepAliveConnection("matrix.example.test")
    # urllib always asks for "close"; the header must be replaced, and the others kept.
    connection.request("GET", "/", headers={"Connection": "close", "Accept": "application/json"})

    assert sent == {"Connection": "keep-alive", "Accept": "application/json"}


def test_redirects_are_refused() -> None:
    request = urllib.request.Request(f"{BASE}/_matrix/client/v3/joined_rooms")

    with pytest.raises(MatrixError, match="redirect"):
        NoRedirectHandler().redirect_request(
            request, None, 302, "Found", Message(), "https://evil.example.test/"
        )


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            http_error(401, {"errcode": "M_UNKNOWN_TOKEN", "error": "Invalid access token"}),
            "access token is missing",
        ),
        (
            http_error(403, {"errcode": "M_FORBIDDEN", "error": "Not in room"}),
            "HTTP 403: M_FORBIDDEN: Not in room",
        ),
        (http_error(429, {"errcode": "M_LIMIT_EXCEEDED", "retry_after_ms": 2500}), "retry after 3 seconds"),
        (http_error(429, {"errcode": "M_LIMIT_EXCEEDED", "retry_after_ms": 200}), r"retry after 1 second\)"),
        (http_error(429, {"errcode": "M_LIMIT_EXCEEDED"}, {"Retry-After": "7"}), "retry after 7 seconds"),
        (
            http_error(429, {"errcode": "M_LIMIT_EXCEEDED", "retry_after_ms": 2500}, {"Retry-After": "7"}),
            "retry after 7 seconds",
        ),
        (http_error(429, b"<html>busy</html>", {"Retry-After": "7"}), "retry after 7 seconds"),
        (
            http_error(429, {"retry_after_ms": 2500}, {"Retry-After": "Wed, 30 Dec 2026 07:28:00 GMT"}),
            "retry after 3 seconds",
        ),
        (http_error(429, {"errcode": "M_LIMIT_EXCEEDED"}), "retry after a while"),
        (http_error(429, b"<html>busy</html>"), "retry after a while"),
        (http_error(429, {"retry_after_ms": True}), "retry after a while"),
        (http_error(500), "HTTP 500"),
        (http_error(502, ["not", "an", "object"]), "HTTP 502"),
        (urllib.error.URLError("refused"), "Failed to connect"),
        (TimeoutError(), "Timed out"),
        (b"<html>", "not JSON"),
        (b"[1, 2]", "Expected a JSON object"),
        (ConnectionResetError("reset"), "Failed to read"),
    ],
)
def test_get_json_reports_failures_as_matrix_errors(
    monkeypatch: pytest.MonkeyPatch, reply: Any, expected: str
) -> None:
    serve(monkeypatch, {"/joined_rooms": reply})

    with pytest.raises(MatrixError, match=expected):
        client.get_json(CONFIG, ["joined_rooms"])


def test_get_json_marks_a_404_as_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, {})

    with pytest.raises(MatrixNotFoundError, match="M_NOT_FOUND"):
        client.get_json(CONFIG, ["rooms", "!room", "state", "m.room.name", ""])


# --- list_channels


def test_list_channels_keeps_only_public_readable_rooms(monkeypatch: pytest.MonkeyPatch) -> None:
    routes: dict[str, Any] = {
        "/joined_rooms": {
            "joined_rooms": [
                "!space",
                "!named",
                "!invite",
                "!norule",
                "!knock",
                "!aliased",
                "!bare",
                "!encrypted",
                7,
            ]
        },
        **room_routes("!named", **PUBLIC, **{"m.room.name": {"name": "General"}}),
        **room_routes("!aliased", **PUBLIC, **{"m.room.canonical_alias": {"alias": "#dev:example.test"}}),
        **room_routes("!bare", **PUBLIC, **{"m.room.name": {"name": ""}, "m.room.canonical_alias": {}}),
        **room_routes(
            "!invite", **{"m.room.join_rules": {"join_rule": "invite"}, "m.room.name": {"name": "Secret"}}
        ),
        **room_routes("!knock", **{"m.room.join_rules": {"join_rule": "knock"}}),
        **room_routes("!norule", **{"m.room.name": {"name": "No join rule"}}),
        **room_routes("!space", **PUBLIC, **{"m.room.create": {"type": "m.space"}}),
        **room_routes("!encrypted", **PUBLIC, **{"m.room.encryption": {"algorithm": "m.megolm.v1.aes-sha2"}}),
    }
    server = serve(monkeypatch, routes)

    assert rooms.list_channels(CONFIG) == [
        {"id": "!aliased", "name": "#dev:example.test", "is_private": False},
        {"id": "!bare", "name": "!bare", "is_private": False},
        {"id": "!named", "name": "General", "is_private": False},
    ]
    # A private room is dropped on its join rule alone: nothing else about it is read.
    assert [path for path in server.paths() if "!invite" in path] == [
        "/_matrix/client/v3/rooms/!invite/state/m.room.join_rules/"
    ]


@pytest.mark.parametrize("wanted", ["!named", "#general:example.test", "General"])
def test_list_channels_filters_by_id_alias_or_name(monkeypatch: pytest.MonkeyPatch, wanted: str) -> None:
    serve(
        monkeypatch,
        {
            "/joined_rooms": {"joined_rooms": ["!named", "!other"]},
            **room_routes(
                "!named",
                **PUBLIC,
                **{
                    "m.room.name": {"name": "General"},
                    "m.room.canonical_alias": {"alias": "#general:example.test"},
                },
            ),
            **room_routes("!other", **PUBLIC, **{"m.room.name": {"name": "Other"}}),
        },
    )

    assert [room["id"] for room in rooms.list_channels(CONFIG, [wanted])] == ["!named"]


def test_list_channels_refuses_a_configured_room_that_is_not_public(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(
        monkeypatch,
        {
            "/joined_rooms": {"joined_rooms": ["!named", "!invite"]},
            **room_routes("!named", **PUBLIC, **{"m.room.name": {"name": "General"}}),
            **room_routes(
                "!invite", **{"m.room.join_rules": {"join_rule": "invite"}, "m.room.name": {"name": "Secret"}}
            ),
        },
    )

    with pytest.raises(MatrixError, match="Not a public room the account has joined: !invite, Secret, typo"):
        rooms.list_channels(CONFIG, ["General", "Secret", "!invite", "typo"])


def test_list_channels_rejects_an_answer_without_a_room_list(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, {"/joined_rooms": {}})

    with pytest.raises(MatrixError, match="no room list"):
        rooms.list_channels(CONFIG)


# --- resolve_user


def members(monkeypatch: pytest.MonkeyPatch, joined: Any) -> None:
    serve(monkeypatch, {"/rooms/!room/joined_members": {"joined": joined}})


def test_resolve_user_prefers_a_user_id_match_and_lists_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    members(
        monkeypatch,
        {
            "@dave:example.test": {"display_name": "OctoCat"},
            "@octocat:other.test": {"display_name": None},
            "@Octocat:example.test": None,
            "@octocat2:example.test": {"display_name": "octocat 2"},
            "@bob:example.test": {"display_name": "Bob"},
        },
    )

    assert users.resolve_user(CONFIG, "octocat", [CHANNEL]) == {
        "chat_user_id": "@Octocat:example.test",
        "confirmed_by": None,
        "other_candidates": ["@octocat:other.test", "@dave:example.test"],
    }


def test_resolve_user_returns_none_without_a_match(monkeypatch: pytest.MonkeyPatch) -> None:
    members(monkeypatch, {"@bob:example.test": {"display_name": "Bob"}})

    assert users.resolve_user(CONFIG, "octocat", [CHANNEL]) is None
    assert users.resolve_user(CONFIG, "octocat", []) is None


@pytest.mark.parametrize("handle", ["", "-lead", "has space", "../x", "a" * 40, "@octocat:example.test"])
def test_resolve_user_rejects_what_is_not_a_github_handle(
    monkeypatch: pytest.MonkeyPatch, handle: str
) -> None:
    server = serve(monkeypatch, {})

    with pytest.raises(MatrixError, match="Not a GitHub handle"):
        users.resolve_user(CONFIG, handle, [CHANNEL])
    assert server.requests == []


# --- search_messages


def test_search_messages_keeps_the_users_text_messages_inside_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    day = 24 * 60 * 60 * 1000
    start = NOON - day // 2
    chunk = [
        message("$late", "after the window", start + day),
        message("$last", "last millisecond", start + day - 1),
        message("$first", "first millisecond", start),
        message("$early", "before the window", start - 1),
        message("$other", "someone else", sender="@bob:example.test"),
        message("$image", "shot.png", msgtype="m.image"),
        message("$emote", "waves", msgtype="m.emote"),
        message("$empty", "  "),
        message("$number", 12345),
        message("$edit", "* fixed", **{"m.relates_to": {"rel_type": "m.replace", "event_id": "$first"}}),
        {
            "type": "m.room.message",
            "event_id": "$redacted",
            "sender": ME,
            "origin_server_ts": NOON,
            "content": {},
        },
        {
            "type": "m.sticker",
            "event_id": "$sticker",
            "sender": ME,
            "origin_server_ts": NOON,
            "content": {"body": "x"},
        },
        "not an event",
        {
            "type": "m.room.message",
            "event_id": "$nots",
            "sender": ME,
            "content": {"msgtype": "m.text", "body": "x"},
        },
    ]
    found, server = search(monkeypatch, {"/rooms/!room/messages": {"chunk": chunk}})

    assert [(m["text"], m["ts"]) for m in found["messages"]] == [
        ("first millisecond", "2026-10-05T00:00:00.000+00:00"),
        ("waves", "2026-10-05T12:00:00.000+00:00"),
        ("last millisecond", "2026-10-05T23:59:59.999+00:00"),
    ]
    assert found["messages"][0] == {
        "url": "https://matrix.to/#/!room/$first?via=example.test",
        "channel": "General",
        "ts": "2026-10-05T00:00:00.000+00:00",
        "text": "first millisecond",
        "is_reply": False,
        "answers_question": False,
    }
    assert found["truncated_channels"] == []
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(server.requests[0].full_url).query)
    assert query["dir"] == ["b"]
    assert json.loads(query["filter"][0]) == {"types": ["m.room.message"], "senders": [ME]}


def test_search_messages_reads_replies_and_whether_they_answer_a_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bob = "@bob:example.test"
    chunk = [
        message("$a", "> <@bob:example.test> How?\n> second line\n\nLike this.", **reply_to("$question")),
        message("$b", "Thanks.", **reply_to("$statement")),
        message("$c", "Never mind.", **reply_to("$mine")),
        message("$d", "Gone.", **reply_to("$missing")),
        message("$e", "Seen.", **reply_to("$picture")),
        message(
            "$f", "In the thread.", **{"m.relates_to": {"rel_type": "m.thread", "event_id": "$question"}}
        ),
        message("$g", "> only a quote\n> no reply text", **reply_to("$question")),
        message("$h", "> quoted docs\nnot a reply"),
        message("$i", "odd relation", **{"m.relates_to": "nope"}),
        message("$j", "no target", **{"m.relates_to": {"m.in_reply_to": {}}}),
    ]
    found, server = search(
        monkeypatch,
        {
            "/rooms/!room/messages": {"chunk": chunk},
            "/rooms/!room/event/$question": message("$question", "How?", sender=bob),
            "/rooms/!room/event/$statement": message("$statement", "Done.", sender=bob),
            "/rooms/!room/event/$mine": message("$mine", "Who owns this?"),
            "/rooms/!room/event/$picture": message("$picture", "what?.png", sender=bob, msgtype="m.image"),
        },
    )

    assert [(m["text"], m["is_reply"], m["answers_question"]) for m in found["messages"]] == [
        ("Like this.", True, True),
        ("Thanks.", True, False),
        ("Never mind.", True, False),
        ("Gone.", True, False),
        ("Seen.", True, False),
        ("In the thread.", True, True),
        ("> only a quote\n> no reply text", True, True),
        ("> quoted docs\nnot a reply", False, False),
        ("odd relation", False, False),
        ("no target", False, False),
    ]
    # The question is replied to three times and fetched once.
    assert server.paths().count("/_matrix/client/v3/rooms/!room/event/$question") == 1


def page_router(pages: dict[str | None, dict[str, Any]]) -> Any:
    def route(request: urllib.request.Request) -> dict[str, Any]:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
        return pages[query.get("from", [None])[0]]

    return route


def test_search_messages_reads_past_pages_that_are_older_than_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    year = 365 * 24 * 60 * 60 * 1000
    pages = {
        # Imported history: dated years back, but placed after the newer messages.
        None: {"chunk": [message("$i2", "imported 2", NOON - 6 * year)], "end": "t1"},
        "t1": {"chunk": [message("$i1", "imported 1", NOON - 6 * year)], "end": "t2"},
        "t2": {"chunk": [message("$2", "in the window")], "end": "t3"},
        "t3": {"chunk": [message("$1", "also in the window", NOON - 1)]},
    }
    found, server = search(monkeypatch, {"/rooms/!room/messages": page_router(pages)})

    assert [m["text"] for m in found["messages"]] == ["also in the window", "in the window"]
    assert found["truncated_channels"] == []
    assert len(server.requests) == 4


def test_search_messages_stops_when_the_server_gives_no_next_page(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {None: {"chunk": [message("$1", "one")], "end": "t1"}, "t1": {"chunk": [], "end": "t1"}}
    found, server = search(monkeypatch, {"/rooms/!room/messages": page_router(pages)})

    assert [m["text"] for m in found["messages"]] == ["one"]
    assert found["truncated_channels"] == []
    assert len(server.requests) == 2


def test_search_messages_names_a_room_cut_short_at_max_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        None: {"chunk": [message("$1", "one")], "end": "t1"},
        "t1": {"chunk": [message("$2", "two")], "end": "t2"},
        "t2": {"chunk": [message("$3", "three")], "end": "t3"},
    }
    found, server = search(monkeypatch, {"/rooms/!room/messages": page_router(pages)}, max_pages=2)

    assert [m["text"] for m in found["messages"]] == ["one", "two"]
    assert found["truncated_channels"] == ["General"]
    assert len(server.requests) == 2


def test_search_messages_sorts_across_rooms(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(
        monkeypatch,
        {
            "/rooms/!a/messages": {"chunk": [message("$2", "second", NOON + 2)]},
            "/rooms/!b/messages": {
                "chunk": [message("$3", "third", NOON + 3), message("$1", "first", NOON + 1)]
            },
        },
    )
    channels = [{"id": "!a", "name": "A"}, {"id": "!b", "name": "B"}]

    found = messages.search_messages(CONFIG, ME, DAY, DAY, channels)

    assert [(m["channel"], m["text"]) for m in found["messages"]] == [
        ("B", "first"),
        ("A", "second"),
        ("B", "third"),
    ]


@pytest.mark.parametrize(
    ("user", "since", "until", "max_pages", "reason"),
    [
        ("octocat", DAY, DAY, 1, "Not a Matrix user ID"),
        ("@octocat", DAY, DAY, 1, "Not a Matrix user ID"),
        (ME, DAY, date(2026, 10, 4), 1, "--until must not be before --since"),
        (ME, DAY, DAY, 0, "--max-pages"),
    ],
)
def test_search_messages_rejects_bad_arguments(
    monkeypatch: pytest.MonkeyPatch, user: str, since: date, until: date, max_pages: int, reason: str
) -> None:
    server = serve(monkeypatch, {})

    with pytest.raises(MatrixError, match=reason):
        messages.search_messages(CONFIG, user, since, until, [CHANNEL], max_pages=max_pages)
    assert server.requests == []


# --- command line


def cli_routes() -> dict[str, Any]:
    return {
        "/joined_rooms": {"joined_rooms": ["!room", "!invite"]},
        **room_routes("!room", **PUBLIC, **{"m.room.name": {"name": "General"}}),
        **room_routes("!invite", **{"m.room.join_rules": {"join_rule": "invite"}}),
        "/rooms/!room/joined_members": {"joined": {ME: {"display_name": "The Octocat"}}},
        "/rooms/!room/messages": {"chunk": [message("$1", "hello")]},
        "/rooms/!invite/joined_members": {"joined": {"@octocat:private.test": {}}},
        "/rooms/!invite/messages": {"chunk": [message("$leak", "private")]},
    }


@pytest.fixture
def cli_server(monkeypatch: pytest.MonkeyPatch) -> FakeHomeserver:
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", BASE)
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", "secret-token")
    return serve(monkeypatch, cli_routes())


def test_cli_runs_the_three_verbs_and_never_reads_a_private_room(
    cli_server: FakeHomeserver, capsys: pytest.CaptureFixture[str]
) -> None:
    assert package_main(["list-channels"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": "!room", "name": "General", "is_private": False}]

    assert package_main(["resolve-user", "octocat"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "chat_user_id": ME,
        "confirmed_by": None,
        "other_candidates": [],
    }

    assert package_main(["resolve-user", "nobody"]) == 0
    assert json.loads(capsys.readouterr().out) is None

    assert (
        package_main(["search-messages", "--user", ME, "--since", "2026-10-05", "--until", "2026-10-05"]) == 0
    )
    assert [m["text"] for m in json.loads(capsys.readouterr().out)["messages"]] == ["hello"]

    assert [path for path in cli_server.paths() if "!invite" in path and "join_rules" not in path] == []


def test_cli_reports_an_error_on_stderr_with_exit_code_1(
    cli_server: FakeHomeserver, capsys: pytest.CaptureFixture[str]
) -> None:
    assert package_main(["list-channels", "--channel", "!invite"]) == 1
    captured = capsys.readouterr()

    assert captured.out == ""
    assert captured.err == "magpie-chat-matrix error: Not a public room the account has joined: !invite\n"


def test_cli_rejects_a_date_that_is_not_a_date(cli_server: FakeHomeserver) -> None:
    with pytest.raises(SystemExit):
        package_main(["search-messages", "--user", ME, "--since", "2026-13-01", "--until", "2026-10-05"])
    assert cli_server.requests == []
