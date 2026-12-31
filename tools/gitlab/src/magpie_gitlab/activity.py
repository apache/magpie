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
from datetime import UTC, datetime
from typing import Any

from .client import (
    DEFAULT_MAX_PAGES,
    GitLabConfig,
    GitLabError,
    fetch_paged_json,
    get_json,
    get_paged_json,
    quote_path,
)


def _parse_ts(value: str, *, is_end: bool = False) -> datetime:
    if len(value) == 10 and value[4] == "-" and value[7] == "-":
        suffix = "T23:59:59.999999+00:00" if is_end else "T00:00:00+00:00"
        return datetime.fromisoformat(value + suffix)
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _bound_param(value: str, *, is_end: bool = False) -> str:
    if len(value) == 10 and value[4] == "-" and value[7] == "-":
        return f"{value}T23:59:59.999999Z" if is_end else f"{value}T00:00:00Z"
    return value


def _in_window(timestamp: str | None, since: str, end: str) -> bool:
    if not timestamp:
        return False
    return _parse_ts(since) <= _parse_ts(timestamp) <= _parse_ts(end, is_end=True)


def _is_bot(author: dict[str, Any] | None) -> bool:
    if not author:
        return False
    if author.get("bot") is True:
        return True
    username = str(author.get("username", "")).lower()
    return username.endswith("-bot") or username.endswith("[bot]")


def _note_url(issue_url: str, note_id: Any) -> str:
    if not issue_url or note_id is None:
        return issue_url
    return f"{issue_url}#note_{note_id}"


def _find_pushback(
    notes: list[dict[str, Any]],
    issue_url: str,
    pushback_phrases: list[str] | None,
    maintainers: set[str] | None,
) -> str | None:
    if not pushback_phrases or not maintainers:
        return None
    needles = [p.lower() for p in pushback_phrases if p]
    if not needles:
        return None
    for note in notes:
        if note.get("system"):
            continue
        author = note.get("author") or {}
        username = author.get("username")
        if username not in maintainers:
            continue
        body = str(note.get("body") or "").lower()
        if any(needle in body for needle in needles):
            return _note_url(issue_url, note.get("id"))
    return None


def _scan_issue_activity(
    project: str,
    person: str,
    since: str,
    end: str,
    config: GitLabConfig,
    *,
    include_system: bool,
    other_authors_only: bool,
    pushback_phrases: list[str] | None = None,
    maintainers: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "state": "all",
            "scope": "all",
            "updated_after": since,
        }
    )
    issues_url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues?{query}"
    issues = get_paged_json(issues_url, config, limit=limit)
    maintainer_set = set(maintainers) if maintainers else None
    results: list[dict[str, Any]] = []

    for issue in issues:
        issue_author = (issue.get("author") or {}).get("username")
        if other_authors_only and issue_author == person:
            continue
        iid = issue.get("iid")
        if iid is None:
            continue
        notes_url = (
            f"{config.instance_url}/api/v4/projects/{quote_path(project)}"
            f"/issues/{quote_path(str(iid))}/notes?sort=asc&order_by=created_at"
        )
        notes = get_paged_json(notes_url, config)
        matching_times = [
            str(n.get("created_at"))
            for n in notes
            if (include_system or not n.get("system"))
            and (n.get("author") or {}).get("username") == person
            and _in_window(n.get("created_at"), since, end)
        ]
        if not matching_times:
            continue
        permalink = str(issue.get("web_url") or "")
        results.append(
            {
                "id": str(iid),
                "permalink": permalink,
                "first_activity": min(matching_times),
                "labels": list(issue.get("labels") or []),
                "pushback_candidate": _find_pushback(notes, permalink, pushback_phrases, maintainer_set),
            }
        )
    return results


def list_filed(
    project: str,
    person: str,
    since: str,
    end: str,
    config: GitLabConfig,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "state": "all",
            "scope": "all",
            "author_username": person,
            "created_after": _bound_param(since),
            "created_before": _bound_param(end, is_end=True),
        }
    )
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues?{query}"
    issues = get_paged_json(url, config, limit=limit)
    return [
        {
            "id": str(issue.get("iid", issue.get("id", ""))),
            "permalink": str(issue.get("web_url") or ""),
            "created": issue.get("created_at"),
            "closed": issue.get("closed_at"),
            "labels": list(issue.get("labels") or []),
        }
        for issue in issues
    ]


def list_triaged(
    project: str,
    person: str,
    since: str,
    end: str,
    config: GitLabConfig,
    *,
    pushback_phrases: list[str] | None = None,
    maintainers: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    return _scan_issue_activity(
        project,
        person,
        since,
        end,
        config,
        include_system=False,
        other_authors_only=True,
        pushback_phrases=pushback_phrases,
        maintainers=maintainers,
        limit=limit,
    )


def list_commented(
    project: str,
    person: str,
    since: str,
    end: str,
    config: GitLabConfig,
    *,
    pushback_phrases: list[str] | None = None,
    maintainers: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    return _scan_issue_activity(
        project,
        person,
        since,
        end,
        config,
        include_system=False,
        other_authors_only=False,
        pushback_phrases=pushback_phrases,
        maintainers=maintainers,
        limit=limit,
    )


def list_created(
    project: str,
    since: str,
    until: str,
    config: GitLabConfig,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "state": "all",
            "scope": "all",
            "created_after": _bound_param(since),
            "created_before": _bound_param(until, is_end=True),
        }
    )
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues?{query}"
    issues = get_paged_json(url, config, limit=limit)
    return [
        {
            "id": str(issue.get("iid", issue.get("id", ""))),
            "permalink": str(issue.get("web_url") or ""),
            "kind": "issue",
            "created": issue.get("created_at"),
            "author": (issue.get("author") or {}).get("username"),
            "author_first_time": None,
        }
        for issue in issues
    ]


def first_reply(
    project: str,
    issue_iid: int | str,
    config: GitLabConfig,
    *,
    maintainers: list[str] | None = None,
) -> dict[str, Any] | None:
    if not maintainers:
        raise GitLabError("first_reply requires at least one --maintainer username")
    issue_api_url = (
        f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}"
    )
    issue = get_json(issue_api_url, config)
    permalink = str(issue.get("web_url") or "")
    issue_author = (issue.get("author") or {}).get("username")
    notes_url = f"{issue_api_url}/notes?sort=asc&order_by=created_at"
    notes, truncated = fetch_paged_json(notes_url, config, warn_on_truncate=False)
    maintainer_set = set(maintainers)

    for note in notes:
        if note.get("system"):
            continue
        author = note.get("author") or {}
        if _is_bot(author):
            continue
        username = author.get("username")
        if username == issue_author or username not in maintainer_set:
            continue
        return {
            "author": username,
            "created": note.get("created_at"),
            "url": _note_url(permalink, note.get("id")),
            "body": note.get("body"),
        }
    if truncated:
        raise GitLabError(
            f"first_reply stopped at {DEFAULT_MAX_PAGES} pages ({len(notes)} notes) "
            "before finding a maintainer reply"
        )
    return None
