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

"""Read verbs of ``contract:change-request`` for Gerrit."""

import base64
import binascii
import re
import urllib.parse
from datetime import datetime
from typing import Any

from .client import GerritClient, GerritError

MAX_INLINE_DIFF = 200_000
VOTE_RE = re.compile(r"\b(Code-Review|Verified)([+-][12])\b")

READ_OPTIONS = (
    "CURRENT_REVISION",
    "CURRENT_COMMIT",
    "DETAILED_LABELS",
    "DETAILED_ACCOUNTS",
    "SUBMITTABLE",
    "MESSAGES",
)


def iso_timestamp(value: str) -> str:
    """Normalise Gerrit's ``YYYY-MM-DD HH:MM:SS.nnnnnnnnn`` to ISO 8601 UTC."""
    if not value:
        return ""
    try:
        parsed = datetime.strptime(value.split(".", 1)[0], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return value
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def account_name(account: dict[str, Any] | None) -> str:
    """Return the most specific identity Gerrit gives for an account."""
    account = account or {}
    return (
        account.get("username")
        or account.get("name")
        or account.get("email")
        or str(account.get("_account_id", "unknown"))
    )


def state_of(change: dict[str, Any]) -> str:
    """Map a Gerrit change onto a generic lifecycle verb."""
    native = change.get("status", "NEW")
    if native == "MERGED":
        return "landed"
    if native == "ABANDONED":
        return "rejected"
    review = (change.get("labels") or {}).get("Code-Review") or {}
    if review.get("rejected") or review.get("disliked"):
        return "changes-requested"
    if review.get("approved"):
        return "approved"
    if change.get("messages") or change.get("has_review_started"):
        return "under-review"
    return "open"


def checks_of(change: dict[str, Any]) -> str:
    """Map the Verified label (the usual Gerrit CI gate) onto ``checks``."""
    verified = (change.get("labels") or {}).get("Verified")
    if not verified:
        return "none"
    if verified.get("rejected") or verified.get("disliked"):
        return "failing"
    if verified.get("approved"):
        return "passing"
    return "pending"


def mergeable_of(change: dict[str, Any]) -> str:
    """Map Gerrit's mergeable/submittable booleans onto the contract tri-state."""
    if change.get("mergeable") is True or change.get("submittable") is True:
        return "clean"
    if change.get("mergeable") is False:
        return "conflicting"
    return "unknown"


def change_summary(client: GerritClient, change: dict[str, Any]) -> dict[str, Any]:
    """Build the contract's ``proposal_summary`` from a Gerrit ChangeInfo."""
    return {
        "id": str(change.get("_number", "")),
        "title": change.get("subject", ""),
        "author": account_name(change.get("owner")),
        "created": iso_timestamp(change.get("created", "")),
        "updated": iso_timestamp(change.get("updated", "")),
        "state": state_of(change),
        "labels": sorted((change.get("labels") or {}).keys()),
        "permalink": (
            f"{client.config.base_url}/c/{change.get('project', '')}/+/{change.get('_number', '')}"
        ),
        "project": change.get("project", ""),
        "branch": change.get("branch", ""),
        "change_id": change.get("change_id", ""),
    }


def list_open(
    client: GerritClient,
    *,
    author: str | None = None,
    label: str | None = None,
    age: str | None = None,
    review_for_me: bool = False,
    stale: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Enumerate open changes matching the contract's filter narrowers."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    query = ["status:open"]
    if author:
        query.append(f"owner:{author}")
    if label:
        query.append(f"label:{label}")
    if age:
        query.append(f"age:{age}")
    if stale:
        query.append(f"age:{stale}")
    if review_for_me:
        query.append("reviewer:self")
    changes = (
        client.get_json(
            "/changes/",
            {"q": " ".join(query), "n": str(limit), "o": list(READ_OPTIONS)},
        )
        or []
    )
    return [change_summary(client, change) for change in changes]


def strip_mail_preamble(patch: str) -> str:
    """Drop the git-format-patch mail header, keeping the unified diff."""
    marker = "\n---\n"
    if marker in patch:
        return patch.split(marker, 1)[1].lstrip("\n")
    return patch


def _diff_for(client: GerritClient, quoted: str) -> tuple[str | None, str | None]:
    url = f"{client.config.base_url}/changes/{quoted}/revisions/current/patch"
    try:
        encoded = client.get_text(f"/changes/{quoted}/revisions/current/patch").strip()
        patch = base64.b64decode(encoded, validate=True).decode("utf-8", "replace")
    except GerritError, binascii.Error, ValueError:
        return None, url
    diff = strip_mail_preamble(patch)
    if len(diff) > MAX_INLINE_DIFF:
        return None, url
    return diff, None


def get_proposal(client: GerritClient, change_id: str) -> dict[str, Any] | None:
    """Fetch one change's metadata, current patchset diff and gate status."""
    quoted = urllib.parse.quote(change_id, safe="")
    try:
        change = client.get_json(f"/changes/{quoted}", {"o": list(READ_OPTIONS)})
    except GerritError as exc:
        if exc.status == 404:
            return None
        raise
    if change is None:
        return None
    proposal = change_summary(client, change)
    revision = change.get("current_revision")
    commits = []
    if revision:
        commit = ((change.get("revisions") or {}).get(revision) or {}).get("commit") or {}
        commits = [{"sha": revision, "message": commit.get("message", "")}]
    diff, diff_url = _diff_for(client, quoted)
    proposal.update(
        {
            "diff": diff,
            "diff_url": diff_url,
            "base": change.get("branch", ""),
            "commits": commits,
            "mergeable": mergeable_of(change),
            "checks": checks_of(change),
        }
    )
    return proposal


def message_kind(message: dict[str, Any]) -> str:
    """Classify a Gerrit change message against the contract's comment kinds.

    Votes appear in the first line after ``Patch Set N:``; the body may quote
    outdated votes (``Outdated Votes: Verified-1``) and must not be read as a
    current verdict. Patch-upload messages are plain comments for this purpose.
    Verified is the CI gate and is reported through ``checks``, not here.
    """
    if message.get("tag") == "autogenerated:gerrit:newPatchSet":
        return "comment"
    first_line = message.get("message", "").split("\n", 1)[0]
    _, _, prefix = first_line.partition(":")
    votes = dict(VOTE_RE.findall(prefix))
    review = votes.get("Code-Review")
    if review:
        return "approval" if review.startswith("+") else "change-request"
    return "comment"


def get_discussion(client: GerritClient, change_id: str) -> dict[str, Any]:
    """Read change messages and inline comments as the contract's discussion."""
    quoted = urllib.parse.quote(change_id, safe="")
    try:
        inline = client.get_json(f"/changes/{quoted}/comments") or {}
        detail = (
            client.get_json(
                f"/changes/{quoted}/detail",
                {"o": ["DETAILED_ACCOUNTS", "SUBMITTABLE"]},
            )
            or {}
        )
    except GerritError as exc:
        if exc.status == 404:
            return {"comments": [], "participants": [], "unresolved_count": 0}
        raise
    comments: list[dict[str, Any]] = []
    for message in detail.get("messages") or []:
        comments.append(
            {
                "author": account_name(message.get("author")),
                "date": iso_timestamp(message.get("date", "")),
                "body": message.get("message", ""),
                "kind": message_kind(message),
            }
        )
    unresolved = detail.get("unresolved_comment_count")
    if unresolved is None:
        unresolved = 0
        for path_comments in inline.values():
            for comment in path_comments:
                if comment.get("unresolved"):
                    unresolved += 1
    for path_comments in inline.values():
        for comment in path_comments:
            comments.append(
                {
                    "author": account_name(comment.get("author")),
                    "date": iso_timestamp(comment.get("updated", "")),
                    "body": comment.get("message", ""),
                    "kind": "comment",
                }
            )
    participants = sorted({comment["author"] for comment in comments})
    return {
        "comments": comments,
        "participants": participants,
        "unresolved_count": unresolved,
    }


def get_status(client: GerritClient, change_id: str) -> dict[str, Any]:
    """Read the change's lifecycle state, CI gate and mergeability."""
    quoted = urllib.parse.quote(change_id, safe="")
    try:
        change = client.get_json(
            f"/changes/{quoted}",
            {"o": ["DETAILED_LABELS", "SUBMITTABLE", "MESSAGES"]},
        )
    except GerritError as exc:
        if exc.status == 404:
            return {"state": "unknown", "checks": "none", "mergeable": "unknown"}
        raise
    change = change or {}
    return {
        "state": state_of(change),
        "checks": checks_of(change),
        "mergeable": mergeable_of(change),
    }
