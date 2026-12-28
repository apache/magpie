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

"""`search_messages`: one user's messages in public rooms over a date window."""

import json
import re
import urllib.parse
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from magpie_chat_matrix.client import MatrixConfig, MatrixError, MatrixNotFoundError, get_json

PAGE_SIZE = 100
DEFAULT_MAX_PAGES = 200
_TEXT_TYPES = {"m.text", "m.notice", "m.emote"}
_USER_ID = re.compile(r"@[^:\s]+:\S+")


def _reply_target(content: dict[str, Any]) -> str | None:
    """Return the event this message replies to: a quoted reply, or the root of its thread."""
    relates = content.get("m.relates_to")
    if not isinstance(relates, dict):
        return None
    in_reply_to = relates.get("m.in_reply_to")
    if isinstance(in_reply_to, dict) and isinstance(in_reply_to.get("event_id"), str):
        return in_reply_to["event_id"]
    if relates.get("rel_type") == "m.thread" and isinstance(relates.get("event_id"), str):
        return relates["event_id"]
    return None


def _is_edit(content: dict[str, Any]) -> bool:
    relates = content.get("m.relates_to")
    return isinstance(relates, dict) and relates.get("rel_type") == "m.replace"


def _text(content: dict[str, Any]) -> str | None:
    """Return a text message's body without the quoted copy older clients put before a reply."""
    body = content.get("body")
    if content.get("msgtype") not in _TEXT_TYPES or not isinstance(body, str):
        return None
    if _reply_target(content) and body.startswith("> "):
        # The quoted copy is a run of "> " lines closed by an empty line; anything else is the author's own text.
        lines = body.split("\n")
        quoted = next((index for index, line in enumerate(lines) if not line.startswith(">")), len(lines))
        if quoted < len(lines) and not lines[quoted]:
            body = "\n".join(lines[quoted + 1 :])
    return body if body.strip() else None


class _Questions:
    """Decide whether a replied-to event is someone else's question, fetching each event once."""

    def __init__(self, config: MatrixConfig, user_id: str) -> None:
        self._config = config
        self._user_id = user_id
        self._known: dict[tuple[str, str], bool] = {}

    def is_question(self, room_id: str, event_id: str) -> bool:
        key = (room_id, event_id)
        if key not in self._known:
            self._known[key] = self._fetch(room_id, event_id)
        return self._known[key]

    def _fetch(self, room_id: str, event_id: str) -> bool:
        try:
            event = get_json(self._config, ["rooms", room_id, "event", event_id])
        except MatrixNotFoundError:
            return False
        content = event.get("content")
        if event.get("sender") == self._user_id or not isinstance(content, dict):
            return False
        text = _text(content)
        return text is not None and "?" in text


def _room_messages(
    config: MatrixConfig,
    channel: dict[str, Any],
    user_id: str,
    start_ms: int,
    end_ms: int,
    max_pages: int,
    questions: _Questions,
) -> tuple[list[dict[str, Any]], bool]:
    """Walk all of the user's messages in one room, newest first; return those in the window and whether the walk was cut short."""
    room_id = channel["id"]
    event_filter = json.dumps({"types": ["m.room.message"], "senders": [user_id]}, separators=(",", ":"))
    via = urllib.parse.quote(user_id.partition(":")[2], safe="")
    messages: list[dict[str, Any]] = []
    token: str | None = None
    for _ in range(max_pages):
        params: dict[str, str | int] = {"dir": "b", "limit": PAGE_SIZE, "filter": event_filter}
        if token is not None:
            params["from"] = token
        page = get_json(config, ["rooms", room_id, "messages"], params)
        chunk = page.get("chunk")
        events = [event for event in chunk if isinstance(event, dict)] if isinstance(chunk, list) else []
        for event in events:
            stamp, content, event_id = (
                event.get("origin_server_ts"),
                event.get("content"),
                event.get("event_id"),
            )
            if not isinstance(stamp, int) or not isinstance(content, dict) or not isinstance(event_id, str):
                continue
            if event.get("type") != "m.room.message" or event.get("sender") != user_id:
                continue
            if not start_ms <= stamp < end_ms or _is_edit(content):
                continue
            text = _text(content)
            if text is None:
                continue
            target = _reply_target(content)
            messages.append(
                {
                    "url": f"https://matrix.to/#/{room_id}/{event_id}?via={via}",
                    "channel": channel["name"],
                    "ts": datetime.fromtimestamp(stamp / 1000, UTC).isoformat(timespec="milliseconds"),
                    "text": text,
                    "is_reply": target is not None,
                    "answers_question": target is not None and questions.is_question(room_id, target),
                }
            )
        next_token = page.get("end")
        # The walk does not stop at the first message older than the window: history imported
        # into a room keeps its old dates but sits after newer messages.
        if not isinstance(next_token, str) or next_token == token:
            return messages, False
        token = next_token
    return messages, True


def search_messages(
    config: MatrixConfig,
    user_id: str,
    since: date,
    until: date,
    channels: Sequence[dict[str, Any]],
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> dict[str, Any]:
    """Return `{messages, truncated_channels}` for one user between two dates, both inclusive, in UTC."""
    if not _USER_ID.fullmatch(user_id):
        raise MatrixError(f"Not a Matrix user ID (@name:server): {user_id!r}")
    if until < since:
        raise MatrixError("--until must not be before --since")
    if max_pages < 1:
        raise MatrixError("--max-pages must be at least 1")
    start_ms = int(datetime.combine(since, time.min, UTC).timestamp() * 1000)
    end_ms = int(datetime.combine(until + timedelta(days=1), time.min, UTC).timestamp() * 1000)
    questions = _Questions(config, user_id)
    messages: list[dict[str, Any]] = []
    truncated = []
    for channel in channels:
        found, cut_short = _room_messages(config, channel, user_id, start_ms, end_ms, max_pages, questions)
        messages += found
        if cut_short:
            truncated.append(channel["name"])
    messages.sort(key=lambda message: message["ts"])
    return {"messages": messages, "truncated_channels": truncated}
