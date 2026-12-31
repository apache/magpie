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

"""The mail-archive contract, bound to one public GitHub Discussions channel."""

from __future__ import annotations

import calendar
import json
import os
import re
import subprocess
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from . import queries

__all__ = ["ArchiveError", "GitHubDiscussions"]

_CHANNEL = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9-]+)/(?P<name>[A-Za-z0-9_.-]+)/discussions"
    r"(?:/categories/(?P<category>[a-z0-9-]+))?/?"
)
_THREAD_URL = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9-]+)/(?P<name>[A-Za-z0-9_.-]+)/discussions/"
    r"(?P<number>[1-9][0-9]*)(?:#discussion(?:comment)?-[0-9]+)?"
)


class ArchiveError(Exception):
    """A read failed or could not be completed; never return partial results."""


class _Unavailable(ArchiveError):
    """A missing, inaccessible or out-of-scope public channel/thread."""


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ArchiveError("GitHub returned an invalid object")
    return value


def _string(value: Any) -> str:
    if not isinstance(value, str):
        raise ArchiveError("GitHub returned an invalid string")
    return value


def _identifier(value: Any) -> str:
    result = _string(value)
    if not result:
        raise ArchiveError("GitHub returned an empty identifier")
    return result


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ArchiveError("GitHub returned an invalid count")
    return value


def _time(value: str) -> datetime:
    """Dates mean UTC midnight; timestamps must include an explicit offset."""
    try:
        parsed = datetime.fromisoformat(value)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            parsed = parsed.replace(tzinfo=UTC)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(UTC)
    except ValueError, OverflowError:
        raise ArchiveError("Expected an ISO-8601 date or timestamp with a timezone") from None


def _since(value: str) -> datetime:
    """Resolve positive whole hours/days/weeks once, before starting the scan."""
    relative = re.fullmatch(r"([1-9][0-9]{0,5})([hdw])", value)
    if relative is None:
        return _time(value)
    seconds = int(relative[1]) * {"h": 3600, "d": 86400, "w": 604800}[relative[2]]
    try:
        return datetime.now(UTC) - timedelta(seconds=seconds)
    except OverflowError:
        raise ArchiveError("Relative duration is outside the supported date range") from None


def _pages(fetch: Callable[[str | None], dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Drain a connection, rejecting gaps, duplicate nodes and stuck cursors."""
    cursor = None
    cursors: set[str] = set()
    seen: set[str] = set()
    total = None
    while True:
        connection = fetch(cursor)
        count = _count(connection.get("totalCount"))
        if total is not None and total != count:
            raise ArchiveError("GitHub connection changed during pagination; retry the read")
        total = count
        nodes = connection.get("nodes")
        if not isinstance(nodes, list):
            raise ArchiveError("GitHub returned an invalid connection")
        for value in nodes:
            node = _object(value)
            identifier = _identifier(node.get("id"))
            if identifier in seen:
                raise ArchiveError("GitHub returned duplicate nodes during pagination")
            seen.add(identifier)
            if len(seen) > total:
                raise ArchiveError("GitHub returned an inconsistent connection count")
            yield node
        page = _object(connection.get("pageInfo"))
        has_next = page.get("hasNextPage")
        if type(has_next) is not bool:
            raise ArchiveError("GitHub returned invalid pagination metadata")
        if not has_next:
            if len(seen) != total:
                raise ArchiveError("GitHub returned an incomplete connection")
            return
        cursor = _identifier(page.get("endCursor"))
        if not nodes or cursor in cursors:
            raise ArchiveError("GitHub pagination did not advance")
        cursors.add(cursor)


class GitHubDiscussions:
    """Bind the contract's `list` argument to a repository or category URL.

    Every operation has its own request and message budgets. No responses or
    credentials are persisted. Reads are public-only even with a privileged gh login.
    """

    def __init__(self, list: str, *, max_requests: int = 200, max_messages: int = 10_000) -> None:
        match = _CHANNEL.fullmatch(list)
        if not match or match["name"] in {".", ".."}:
            raise ValueError("list must be a github.com repository Discussions or category URL")
        if type(max_requests) is not int or not 1 <= max_requests <= 10_000:
            raise ValueError("max_requests must be between 1 and 10000")
        if type(max_messages) is not int or not 1 <= max_messages <= 1_000_000:
            raise ValueError("max_messages must be between 1 and 1000000")
        self.list = list.rstrip("/")
        self.owner, self.name, self.category = match["owner"], match["name"], match["category"]
        self.repository = f"{self.owner}/{self.name}"
        self.base_url = f"https://github.com/{self.repository}/discussions"
        self.max_requests = max_requests
        self.max_messages = max_messages

    def _number(self, url: str) -> int | None:
        match = _THREAD_URL.fullmatch(url)
        if not match or f"{match['owner']}/{match['name']}".casefold() != self.repository.casefold():
            return None
        # GraphQL Int is signed 32-bit; reject absurd URLs before calling gh.
        digits = match["number"]
        if len(digits) > 10 or int(digits) > 2_147_483_647:
            return None
        return int(digits)

    def search_thread_url(self, year: int, month: int, query: str) -> str:
        """Build a scoped browser search; category names are resolved through gh."""
        if type(year) is not int or not 1000 <= year <= 9999:
            raise ValueError("year must be a four-digit Gregorian year")
        if type(month) is not int or not 1 <= month <= 12:
            raise ValueError("month must be between 1 and 12")
        last_day = calendar.monthrange(year, month)[1]
        terms = [query, f"created:{year:04}-{month:02}-01..{year:04}-{month:02}-{last_day:02}"]
        if self.category:
            try:
                reader = _Reader(self)
                reader.prepare()
            except _Unavailable:
                return ""
            # The search qualifier takes the display name, not the URL slug.
            terms.append(f"category:{json.dumps(reader.category_name, ensure_ascii=False)}")
        return f"{self.base_url}?{urlencode({'discussions_q': ' '.join(terms).strip()})}"

    def fetch_thread_by_url(self, url: str) -> dict[str, Any] | None:
        number = self._number(url)
        if number is None:
            return None
        reader = _Reader(self)
        try:
            reader.prepare()
            return reader.thread(number)
        except _Unavailable:
            return None

    def list_recent_threads(self, since: str) -> list[dict[str, Any]]:
        try:
            cutoff = _since(since)
        except ArchiveError as error:
            raise ValueError(str(error)) from None
        reader = _Reader(self)
        result = []
        try:
            reader.prepare()
        except _Unavailable:
            return []
        try:
            for header in reader.headers():
                number = reader.number(header)
                thread = reader.thread(number)
                if thread["thread_id"] != header["id"]:
                    raise ArchiveError("Discussion changed identity during the read")
                messages = thread["messages"]
                first, last = messages[0]["date"], messages[-1]["date"]
                if _time(last) >= cutoff:
                    result.append(
                        {
                            "thread_id": thread["thread_id"],
                            "subject": thread["subject"],
                            "first_message_date": first,
                            "last_message_date": last,
                            "message_count": len(messages),
                            "permalink": f"{self.base_url}/{number}",
                        }
                    )
        except _Unavailable:
            raise ArchiveError(
                "Channel or discussion became unavailable during the scan; retry the read"
            ) from None
        return sorted(
            result, key=lambda item: (_time(item["last_message_date"]), item["thread_id"]), reverse=True
        )

    def resolve_advisory_announcement_url(self, advisory_id: str) -> str | None:
        """Find an exact root announcement title in this configured channel."""
        if not re.fullmatch(
            r"(?:CVE-[0-9]{4}-[0-9]{4,}|GHSA-[23456789cfghjmpqrvwx]{4}(?:-[23456789cfghjmpqrvwx]{4}){2})",
            advisory_id,
        ):
            raise ValueError("advisory_id must be a CVE or GHSA identifier")
        subject = re.compile(rf"{re.escape(advisory_id)}: \S[^\r\n]*")
        reader = _Reader(self)
        matches = []
        try:
            reader.prepare()
            for header in reader.headers():
                number = reader.number(header)
                if subject.fullmatch(_string(header.get("title"))):
                    matches.append(f"{self.base_url}/{number}")
        except _Unavailable:
            return None
        if len(matches) > 1:
            raise ArchiveError("Multiple advisory announcement candidates; human selection is required")
        return matches[0] if matches else None

    def publication_signal_url(self) -> str:
        """The repository's or category's public activity page; no API call."""
        return self.list


class _Reader:
    def __init__(self, adapter: GitHubDiscussions) -> None:
        self.adapter = adapter
        self.requests = 0
        self.messages = 0
        self.category_id: str | None = None
        self.category_name: str | None = None

    def query(self, document: str, **variables: Any) -> dict[str, Any]:
        if self.requests >= self.adapter.max_requests:
            raise ArchiveError("Request budget exhausted; no complete result is available")
        self.requests += 1
        # Keep gh's credential selection, without prompts or unrelated traffic.
        env = os.environ.copy()
        env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", GH_TELEMETRY="false")
        for key in ("GH_DEBUG", "DEBUG"):
            env.pop(key, None)
        try:
            response = subprocess.run(
                ["gh", "api", "graphql", "--hostname", "github.com", "--method", "POST", "--input", "-"],
                input=json.dumps({"query": document, "variables": variables}),
                env=env,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=30,
                check=False,
            )
        except OSError, UnicodeError, subprocess.TimeoutExpired:
            raise ArchiveError("Could not run gh or the GitHub request timed out") from None
        try:
            payload = _object(json.loads(response.stdout))
        except ValueError, ArchiveError:
            raise ArchiveError(
                "gh failed or returned invalid JSON; check GitHub authentication and connectivity"
            ) from None
        errors = payload.get("errors")
        if errors:
            if isinstance(errors, list) and all(
                isinstance(error, dict) and error.get("type") in {"NOT_FOUND", "FORBIDDEN", "UNAUTHORIZED"}
                for error in errors
            ):
                raise _Unavailable("GitHub resource is unavailable")
            # Never echo a raw server error, stderr or partial data containing bodies.
            raise ArchiveError("GitHub GraphQL failed; no complete result is available")
        if response.returncode:
            raise ArchiveError("gh request failed; check GitHub authentication, connectivity and rate limits")
        return _object(payload.get("data"))

    def public_repository(self, value: Any) -> dict[str, Any]:
        if value is None:
            raise _Unavailable("Repository is unavailable")
        repository = _object(value)
        if repository.get("isPrivate") is True or repository.get("hasDiscussionsEnabled") is False:
            raise _Unavailable("Public Discussions are unavailable")
        if repository.get("isPrivate") is not False or repository.get("hasDiscussionsEnabled") is not True:
            raise ArchiveError("GitHub omitted repository visibility or Discussions availability")
        if _string(repository.get("nameWithOwner")).casefold() != self.adapter.repository.casefold():
            raise _Unavailable("Repository was renamed or redirected outside the configured channel")
        return repository

    def repository(self, document: str, **variables: Any) -> dict[str, Any]:
        data = self.query(document, owner=self.adapter.owner, name=self.adapter.name, **variables)
        return self.public_repository(data.get("repository"))

    def prepare(self) -> None:
        # Check public visibility before requesting any discussion content.
        self.repository(queries.REPOSITORY)
        if self.adapter.category:
            for category in _pages(
                lambda cursor: _object(
                    self.repository(queries.CATEGORIES, cursor=cursor).get("discussionCategories")
                )
            ):
                if _string(category.get("slug")) == self.adapter.category:
                    self.category_id = _identifier(category.get("id"))
                    self.category_name = _string(category.get("name"))
            if self.category_id is None:
                raise _Unavailable("Discussion category is unavailable")

    def check_category(self, discussion: dict[str, Any]) -> None:
        category = _object(discussion.get("category"))
        _identifier(category.get("id"))
        _string(category.get("slug"))
        if self.adapter.category and (
            category["id"] != self.category_id or category["slug"] != self.adapter.category
        ):
            raise _Unavailable("Discussion is outside the configured category")

    def number(self, discussion: dict[str, Any]) -> int:
        self.check_category(discussion)
        number = _count(discussion.get("number"))
        if not number or self.adapter._number(_string(discussion.get("url"))) != number:
            raise ArchiveError("GitHub returned an unexpected discussion URL")
        _identifier(discussion.get("id"))
        return number

    def headers(self) -> Iterator[dict[str, Any]]:
        return _pages(
            lambda cursor: _object(
                self.repository(queries.DISCUSSIONS, category=self.category_id, cursor=cursor).get(
                    "discussions"
                )
            )
        )

    def message(self, node: dict[str, Any], parent: str | None) -> dict[str, Any]:
        if self.messages >= self.adapter.max_messages:
            raise ArchiveError("Message budget exhausted; no complete result is available")
        self.messages += 1
        author = node.get("author")
        handle = f"@{_identifier(_object(author).get('login'))}" if author is not None else None
        return {
            "message_id": _identifier(node.get("id")),
            "from": handle,
            "date": _time(_string(node.get("createdAt"))).isoformat().replace("+00:00", "Z"),
            "body": _string(node.get("body")),
            "in_reply_to": parent,
        }

    def thread(self, number: int) -> dict[str, Any]:
        root: dict[str, Any] = {}

        def comments_page(cursor: str | None) -> dict[str, Any]:
            value = self.repository(queries.THREAD, number=number, cursor=cursor).get("discussion")
            if value is None:
                raise _Unavailable("Discussion is unavailable")
            discussion = _object(value)
            if self.number(discussion) != number:
                raise ArchiveError("GitHub returned the wrong discussion")
            if root and discussion.get("id") != root["id"]:
                raise ArchiveError("Discussion changed identity during pagination")
            if not root:
                root.update(discussion)
            return _object(discussion.get("comments"))

        comments = list(_pages(comments_page))
        messages = [self.message(root, None)]
        for comment in comments:
            if comment.get("replyTo") is not None:
                raise ArchiveError("GitHub returned a reply as a top-level comment")
            messages.append(self.message(comment, root["id"]))
            expected = _count(_object(comment.get("replies")).get("totalCount"))
            if not expected:
                continue

            def replies_page(
                cursor: str | None, parent: dict[str, Any] = comment, reply_count: int = expected
            ) -> dict[str, Any]:
                value = self.query(queries.REPLIES, id=parent["id"], cursor=cursor).get("node")
                node = _object(value)
                discussion = _object(node.get("discussion"))
                self.public_repository(discussion.get("repository"))
                self.check_category(discussion)
                if node.get("id") != parent["id"] or discussion.get("id") != root["id"]:
                    raise ArchiveError("GitHub returned replies for the wrong discussion or comment")
                connection = _object(node.get("replies"))
                if connection.get("totalCount") != reply_count:
                    raise ArchiveError("Replies changed during pagination; retry the read")
                return connection

            for reply in _pages(replies_page):
                parent_id = _identifier(_object(reply.get("replyTo")).get("id"))
                messages.append(self.message(reply, parent_id))
        ids = {message["message_id"] for message in messages}
        if len(ids) != len(messages) or any(
            message["in_reply_to"] is not None
            and (message["in_reply_to"] not in ids or message["in_reply_to"] == message["message_id"])
            for message in messages
        ):
            raise ArchiveError("GitHub returned duplicate messages or missing reply parents")
        messages.sort(key=lambda message: (_time(message["date"]), message["message_id"]))
        result = {
            "thread_id": root["id"],
            "list": self.adapter.list,
            "subject": _string(root.get("title")),
            "messages": messages,
            "participant_handles": sorted({message["from"] for message in messages if message["from"]}),
        }
        return result
