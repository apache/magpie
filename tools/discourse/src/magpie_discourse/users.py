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

"""Read a Discourse profile and the user's own recent discussion posts."""

import unicodedata
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote

from magpie_discourse.client import DiscourseConfig, DiscourseError, get_json
from magpie_discourse.listing import parse_timestamp

DEFAULT_LIMIT = 30
_MAX_PAGE_SIZE = 100
_NEW_TOPIC = 4
_REPLY = 5
_REGULAR_POST = 1


def _profile(config: DiscourseConfig, handle: str) -> dict[str, Any]:
    username = handle.removeprefix("@")
    # Discourse strips a trailing .json even from the username query parameter.
    if (
        not username.strip(".")
        or username.lower().endswith(".json")
        or any(not (c.isalnum() or c in "._-" or unicodedata.category(c).startswith("M")) for c in username)
    ):
        raise DiscourseError("Expected a Discourse username with an optional leading @")

    user = get_json(config, f"/u/{quote(username, safe='')}.json", {"skip_track_visit": "true"}).get("user")
    if not isinstance(user, dict):
        raise DiscourseError("Discourse returned an invalid user profile")
    for flag in ("profile_hidden", "inactive"):
        if not isinstance(user.get(flag, False), bool):
            raise DiscourseError(f"Discourse returned an invalid user {flag} flag")
        if user.get(flag):
            raise DiscourseError("Discourse user profile is hidden or inactive")
    canonical = user.get("username")
    if (
        not isinstance(canonical, str)
        or canonical.lower() != username.lower()
        or type(user.get("id")) is not int
        or not user["id"]
        or not isinstance(user.get("name"), str | None)
    ):
        raise DiscourseError("Discourse returned an invalid or mismatched user profile")
    parse_timestamp(user.get("created_at"), "user created_at")
    return {
        "user_id": user["id"],
        "handle": f"@{canonical}",
        "name": user.get("name"),
        "created_at": user["created_at"],
        "profile_url": f"{config.base_url}/u/{quote(canonical, safe='')}",
    }


def _validate_action(row: dict[str, Any]) -> None:
    """Check the fields used to identify and filter a post."""
    if (
        type(row.get("user_id")) is not int
        or type(row.get("action_type")) is not int
        or row["action_type"] not in (_NEW_TOPIC, _REPLY)
        or any(type(row.get(key)) is not int or row[key] < 1 for key in ("topic_id", "post_number"))
        # Splitting a topic can move a reply to post number one.
        or (row["action_type"] == _NEW_TOPIC and row["post_number"] != 1)
    ):
        raise DiscourseError("Discourse returned an invalid user action")
    # A topic action can lack a joined post, so post_type and hidden can be null.
    post_type = row.get("post_type")
    if (row["action_type"] == _REPLY or post_type is not None) and (
        type(post_type) is not int or post_type < 1
    ):
        raise DiscourseError("Discourse returned an invalid user action post_type")
    if not isinstance(row.get("hidden"), bool | None) or not isinstance(row.get("deleted", False), bool):
        raise DiscourseError("Discourse returned invalid user action visibility flags")


def fetch_user(
    config: DiscourseConfig, handle: str, *, since: str | None = None, limit: int = DEFAULT_LIMIT
) -> dict[str, Any]:
    """Return a profile and distinct posts in descending Discourse activity order."""
    if type(limit) is not int or limit < 1:
        raise DiscourseError("limit must be at least 1")
    cutoff = parse_timestamp(since, "since", allow_date=True) if since is not None else None
    profile = _profile(config, handle)
    page_size = min(limit + 1, _MAX_PAGE_SIZE)
    offset = 0
    seen: set[tuple[int, int]] = set()
    stalled_pages = 0
    truncated = False
    posts: dict[tuple[int, int], dict[str, Any]] = {}
    while True:
        params = {
            "username": profile["handle"][1:],
            "filter": f"{_NEW_TOPIC},{_REPLY}",
            "offset": offset,
            "limit": page_size,
        }
        try:
            payload = get_json(config, "/user_actions.json", params)
        except DiscourseError as exc:
            if isinstance(exc.__cause__, HTTPError) and exc.__cause__.code == 404:
                raise DiscourseError(
                    f"User activity may be hidden or unavailable to this viewer. {exc}"
                ) from exc
            raise
        rows = payload.get("user_actions")
        if not isinstance(rows, list):
            raise DiscourseError("Discourse returned an invalid user_actions collection")
        # A mixed stream invalidates the page even if we only need its first few rows.
        if any(
            not isinstance(row, dict)
            or type(row.get("target_user_id")) is not int
            or row["target_user_id"] != profile["user_id"]
            for row in rows
        ):
            raise DiscourseError("Discourse returned activity with an invalid or mismatched target_user_id")
        seen_before = len(seen)
        past_cutoff = False
        for row in rows:
            date = parse_timestamp(row.get("created_at"), "user action created_at")
            # Discourse orders activity newest first.
            if cutoff is not None and date < cutoff:
                past_cutoff = True
                break
            _validate_action(row)
            # NEW_TOPIC often has no post_id. The native post URL identifies either kind.
            key = row["topic_id"], row["post_number"]
            seen.add(key)
            # A transfer can leave the original actor. A merge can change the topic author.
            if row["user_id"] != profile["user_id"] or key in posts:
                continue
            if row.get("deleted") or row.get("hidden"):
                continue
            if row.get("post_type") not in (None, _REGULAR_POST):
                continue
            if len(posts) == limit:
                truncated = True
                break
            if not isinstance(row.get("title"), str) or not isinstance(row.get("excerpt"), str | None):
                raise DiscourseError("Discourse returned an invalid activity title or excerpt")
            topic_id, number = key
            posts[key] = {
                "kind": "topic" if row["action_type"] == _NEW_TOPIC else "reply",
                "thread_id": str(topic_id),
                "subject": row["title"],
                "post_number": number,
                "from": profile["handle"],
                "date": row["created_at"],
                "excerpt": row.get("excerpt"),
                "url": f"{config.base_url}/t/{topic_id}/{number}",
            }
        if truncated or len(rows) < page_size or past_cutoff:
            break
        # Allow one full page of overlap in a moving stream. Filtered rows still advance it.
        stalled_pages = stalled_pages + 1 if len(seen) == seen_before else 0
        if stalled_pages == 2:
            raise DiscourseError("Cannot continue Discourse user activity: two full pages with no new posts")
        offset += len(rows)
        page_size = _MAX_PAGE_SIZE

    return {
        **profile,
        "authenticated": bool(config.api_key),
        "since": cutoff.isoformat().replace("+00:00", "Z") if cutoff is not None else None,
        "recent_activity": list(posts.values()),
        "truncated": truncated,
    }
