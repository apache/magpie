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
"""Decide which authors on a planning issue are committers on the repository.

A committer has `write`, `maintain` or `admin` permission on the repository.
GitHub reports `COLLABORATOR` for triage- and read-role collaborators too, and
`MEMBER` for every organization member, so `author_association` never accepts an
author: it only saves the permission read of one who has no role at all.
Whoever is not known to be a committer does not count, and the output never
carries a comment's text, only who wrote it and where it is.
"""

import json
import re
from typing import Any

COMMITTER_PERMISSIONS = frozenset({"write", "maintain", "admin"})
#: Authors with no role on the repository; any other value needs a permission read.
#: `CONTRIBUTOR` is not here: a committer whose organization membership the
#: reader cannot see shows as one.
OUTSIDE_ASSOCIATIONS = frozenset({"NONE", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "MANNEQUIN"})

LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
ISSUE_URL = re.compile(r"https://[A-Za-z0-9.:-]+/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/issues/[0-9]+")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class InputError(ValueError):
    """A saved read that does not have the documented shape."""


def parse_objects(text: str, what: str) -> list[dict[str, Any]]:
    """The JSON objects in a file, one after another, as `gh api --jq` prints them."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    rest = text.strip()
    while rest:
        try:
            value, end = decoder.raw_decode(rest)
        except json.JSONDecodeError as exc:
            raise InputError(f"{what} is not JSON: {exc.msg}") from exc
        if not isinstance(value, dict):
            raise InputError(f"{what} must hold JSON objects, one per line")
        found.append(value)
        rest = rest[end:].lstrip()
    return found


def permissions(entries: list[dict[str, Any]]) -> dict[str, str]:
    """Lowercase login to permission; a login saved twice must say the same both times."""
    found: dict[str, str] = {}
    for entry in entries:
        login, permission = entry.get("login"), entry.get("permission")
        if not isinstance(login, str) or not LOGIN.fullmatch(login) or not isinstance(permission, str):
            raise InputError(
                "every permissions entry needs a login and a permission; leave out a read that failed"
            )
        if found.setdefault(login.lower(), permission) != permission:
            raise InputError(f"the permissions file holds two different permissions for {login}")
    return found


def _author(entry: dict[str, Any], what: str, known: dict[str, str]) -> tuple[str | None, str | None, bool]:
    """(login, why it does not count, or None when it does, whether a permission read would settle it)."""
    if "login" not in entry:
        raise InputError(f"{what} has no login field")
    login = entry["login"]
    if login is None or login == "":
        return None, "the author's account no longer exists", False
    if not isinstance(login, str):
        raise InputError(f"{what} has a login that is not a string")
    if login.endswith("[bot]") and LOGIN.fullmatch(login.removesuffix("[bot]")):
        return login, "the author is an app, not a person", False
    if not LOGIN.fullmatch(login):
        return None, "the author's login is not a GitHub login", False
    permission = known.get(login.lower())
    if permission is not None:
        if permission in COMMITTER_PERMISSIONS:
            return login, None, False
        return login, "the author has no write, maintain or admin permission on the repository", False
    association = entry.get("association")
    if isinstance(association, str) and association in OUTSIDE_ASSOCIATIONS:
        return login, "the author has no role on the repository", False
    return login, "the author's permission has not been read", True


def decide(
    issue_entries: list[dict[str, Any]],
    comment_entries: list[dict[str, Any]],
    permission_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Whether the opener counts, which comments do, and whose permission is still to be read."""
    if len(issue_entries) != 1:
        raise InputError("the issue file must hold exactly one JSON object")
    issue = issue_entries[0]
    issue_url = issue.get("url")
    if not isinstance(issue_url, str) or not ISSUE_URL.fullmatch(issue_url):
        raise InputError("the issue file has no issue url")
    known = permissions(permission_entries)
    needed: dict[str, str] = {}

    def judge(entry: dict[str, Any], what: str) -> tuple[str | None, str | None]:
        login, reason, unread = _author(entry, what, known)
        if unread and login is not None:
            needed.setdefault(login.lower(), login)
        return login, reason

    login, reason = judge(issue, "the issue")
    opener = {"login": login, "url": issue_url, "counts": reason is None, "reason": reason}

    counted: list[dict[str, Any]] = []
    listed: list[dict[str, Any]] = []
    for comment in comment_entries:
        number, url, created = comment.get("id"), comment.get("url"), comment.get("created_at")
        if type(number) is not int or url != f"{issue_url}#issuecomment-{number}":
            raise InputError(f"a comment's id and url do not name a comment on {issue_url}")
        if not isinstance(created, str) or not TIMESTAMP.fullmatch(created):
            raise InputError(f"comment {number} has no created_at time")
        login, reason = judge(comment, f"comment {number}")
        if reason is None:
            counted.append({"id": number, "login": login, "url": url, "created_at": created})
        else:
            listed.append({"login": login, "url": url, "reason": reason})
    counted.sort(key=lambda entry: (entry["created_at"], entry["id"]))
    return {
        "ok": True,
        "opener": opener,
        "comments_counted": counted,
        "comments_listed": listed,
        "permissions_needed": list(needed.values()),
    }
