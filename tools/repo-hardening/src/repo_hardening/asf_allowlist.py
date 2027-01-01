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

"""The ASF actions allowlist (``actions.yml`` of apache/infrastructure-actions) as H-ASF-06 reads it.

The file maps an action key (``owner/repo`` or ``owner/repo/sub/path``, each its
own key) to a mapping whose keys are full commit SHAs or the literal ``*``; each
SHA carries an optional ``tag``, ``expires_at`` (``YYYY-MM-DD``) and ``keep``.
A use that is not pinned to a listed commit relies on ``*`` when the entry has one.

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal

from repo_hardening.yaml_subset import Map, loads

#: Action key prefixes the allowlist does not gate.
UNGATED = ("apache/", "actions/", "github/")
#: A listed commit expiring within this many days is reported as expiring.
EXPIRING_DAYS = 90
MARKER_PREFIX = "<!-- magpie-h-asf-06: "

Kind = Literal["ungated", "listed", "expiring", "relies-on-star", "awaiting-infra", "not-allowed"]

_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass
class Commit:
    sha: str
    tag: str | None = None
    expires_at: date | None = None
    keep: bool = False


@dataclass
class Entry:
    key: str
    wildcard: bool = False
    commits: dict[str, Commit] = field(default_factory=dict)


@dataclass
class ReportRow:
    action: str
    sha: str
    version: str
    branches: list[str]


_EXPIRED = date.min


def _date(value: Any) -> date:
    """The day of an ``expires_at``; anything unreadable counts as already expired (fail safe)."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return _EXPIRED


def load_allowlist(text: str) -> dict[str, Entry]:
    """The entries of ``actions.yml``; keys are lower case.  Raises ``ValueError`` on a file it cannot read."""
    data = loads(text)
    if data is None:
        return {}
    if not isinstance(data, Map):
        raise ValueError("the allowlist is not a mapping of actions")
    allow: dict[str, Entry] = {}
    for key, value in data.items():
        entry = Entry(key=str(key).lower())
        if isinstance(value, Map):
            for ref, detail in value.items():
                if ref == "*":
                    entry.wildcard = True
                    continue
                detail = detail if isinstance(detail, Map) else Map()
                tag = detail.get("tag")
                entry.commits[str(ref).lower()] = Commit(
                    sha=str(ref).lower(),
                    tag=str(tag) if tag is not None else None,
                    expires_at=_date(detail.get("expires_at")) if "expires_at" in detail else None,
                    keep=detail.get("keep") is True,
                )
        allow[entry.key] = entry
    return allow


def action_key(uses: str) -> str:
    """``owner/repo[/sub]`` of a ``uses:`` value, without the ref, lower case."""
    return uses.split("@", 1)[0].strip().lower()


def ref_of(uses: str) -> str:
    return uses.split("@", 1)[1].strip().lower() if "@" in uses else ""


def classify(uses: str, allow: dict[str, Entry], today: date) -> Kind:
    key = action_key(uses)
    if key.startswith(UNGATED):
        return "ungated"
    entry = allow.get(key)
    if entry is None:
        return "not-allowed"
    ref = ref_of(uses)
    commit = entry.commits.get(ref)
    if commit is not None:
        if commit.expires_at is not None and commit.expires_at <= today + timedelta(days=EXPIRING_DAYS):
            return "expiring"
        return "listed"
    if not entry.wildcard:
        return "not-allowed"
    return "awaiting-infra" if _FULL_SHA.match(ref) else "relies-on-star"


def _version(tag: str | None) -> tuple[tuple[int, ...], int]:
    """Sort key: the numbers, then 0 for a pre-release (a hyphen suffix) and 1 for the release."""
    text = tag or ""
    release = re.match(r"^[^\d]*(\d+(?:\.\d+)*)(.*)$", text)
    if not release:
        return (), 1
    numbers = tuple(int(n) for n in release.group(1).split("."))
    return numbers, 0 if release.group(2).startswith("-") else 1


def pin_target(entry: Entry, newest_tag: tuple[str, str] | None) -> tuple[str, str, bool]:
    """``(sha, version comment, needs_infra)``: the newest listed commit without an expiry, else the newest listed.

    With no listed commit the target is ``newest_tag`` (``(sha, tag)``) and Infra has to add it.
    """
    listed = sorted(entry.commits.values(), key=lambda c: _version(c.tag))
    open_ended = [c for c in listed if c.expires_at is None]
    chosen = open_ended or listed
    if chosen:
        best = chosen[-1]
        return best.sha, best.tag or "", False
    if newest_tag is None:
        raise ValueError(f"{entry.key} lists no commit and no release tag was given")
    return newest_tag[0], newest_tag[1], True


def sub_issues_for(key: str, issues: list[dict[str, Any]]) -> list[int]:
    """Numbers of the sub-issues whose body names the action in backticks."""
    needle = f"`{key.lower()}`"
    return [
        int(issue["number"])
        for issue in issues
        if needle in str(issue.get("body") or "").lower() and isinstance(issue.get("number"), int)
    ]


def marker(repository: str) -> str:
    return f"{MARKER_PREFIX}{repository} -->"


def reported(issue: dict[str, Any], repository: str) -> bool:
    """Whether a comment already carries Magpie's marker for this repository."""
    line = marker(repository)
    for comment in issue.get("comments") or []:
        if isinstance(comment, dict) and line in str(comment.get("body") or ""):
            return True
    return False


def report_body(
    repository: str, rows: list[ReportRow], branches: list[str], awaiting: list[ReportRow]
) -> str:
    lines = [
        marker(repository),
        f"`{repository}` no longer relies on `*` for the actions below, on {', '.join(branches)}.",
    ]
    if rows:
        lines += ["", "| Action | Commit | Version | Branches |", "|---|---|---|---|"]
        lines += [f"| `{r.action}` | `{r.sha}` | {r.version} | {', '.join(r.branches)} |" for r in rows]
    if awaiting:
        lines += ["", "These commits are not in the allowlist yet, for Infra to add:", ""]
        lines += [
            f"- `{r.action}` at `{r.sha}` ({r.version or 'no version comment'}), on {', '.join(r.branches)}"
            for r in awaiting
        ]
    return "\n".join(lines) + "\n"
