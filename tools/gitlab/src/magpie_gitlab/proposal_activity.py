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

from datetime import UTC, date, datetime, time
from typing import Any
from urllib.parse import urlencode

from .client import DEFAULT_MAX_PAGES, GitLabConfig, GitLabError, iter_json_pages, quote_path


def _instant(value: str, *, end_of_day: bool = False) -> datetime:
    """Dates cover whole UTC days. Timestamps specify an exact instant."""
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time.max if end_of_day else time.min, UTC)
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("Use YYYY-MM-DD or an ISO 8601 timestamp with a time zone")
    return instant.astimezone(UTC)


def _change_ref(mr: dict[str, Any], end: datetime) -> dict[str, Any]:
    landed_at = None
    state = {"opened": "open", "closed": "rejected"}.get(mr["state"], "unknown")
    if mr["state"] == "closed" and mr.get("closed_at") and _instant(mr["closed_at"]) > end:
        state = "open"
    elif mr["state"] == "merged" and mr.get("merged_at"):
        if _instant(mr["merged_at"]) <= end:
            state = "landed"
            landed_at = mr["merged_at"]
        else:
            state = "open"
    return {
        "id": mr["iid"],
        "permalink": mr["web_url"],
        "author": (mr.get("author") or {}).get("username"),
        "state": state,
        "created": mr["created_at"],
        "landed_at": landed_at,
        "labels": mr.get("labels") or [],
        "author_first_time": None,
    }


def list_authored(
    project: str,
    config: GitLabConfig,
    *,
    since: str,
    end: str,
    person: str | None = None,
    state: str = "any",
    count_only: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    """List or count merge requests created or landed in an inclusive window."""
    start, stop = _instant(since), _instant(end, end_of_day=True)
    if start > stop:
        raise ValueError("since must be on or before end")
    if state not in {"any", "landed"}:
        raise ValueError("state must be any or landed")
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    if person is not None and not person.strip():
        raise ValueError("person must be a GitLab username")

    event = "merged" if state == "landed" else "created"
    params = {
        "state": "merged" if state == "landed" else "all",
        f"{event}_after": start.isoformat(),
        f"{event}_before": stop.isoformat(),
    }
    if person is not None:
        params["author_username"] = person
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests?{urlencode(params)}"

    items = []
    total = 0
    capped = False
    for page, (data, has_more) in enumerate(iter_json_pages(url, config), start=1):
        if not isinstance(data, list):
            raise GitLabError("Expected a list of merge requests")
        for mr in data:
            if state == "landed" and mr["state"] != "merged":
                continue
            if person is not None:
                author = (mr.get("author") or {}).get("username")
                if not author or author.casefold() != person.casefold():
                    continue
            # Older instances may ignore the merge date filters.
            timestamp = mr.get(f"{event}_at")
            if not timestamp or not start <= _instant(timestamp) <= stop:
                continue
            if total == limit:
                capped = True
                break
            total += 1
            if not count_only:
                items.append(_change_ref(mr, stop))
        if total == limit or (limit is None and page >= DEFAULT_MAX_PAGES):
            capped = capped or has_more
            break

    result: dict[str, Any] = {"total": total, "capped": capped}
    if not count_only:
        result["items"] = items
    return result
