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

"""Two-step pull-request review shared by Bitbucket Cloud and Data Center."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from magpie_bitbucket.client import BitbucketError

VERDICTS = frozenset({"comment", "approve", "request-changes"})


def require_verdict(verdict: str) -> None:
    """Refuse an unknown verdict before anything is written."""
    if verdict not in VERDICTS:
        raise BitbucketError(f"Unsupported pull request review verdict: {verdict}")


def post_review(
    pull_request_id: str,
    verdict: str,
    *,
    post_body: Callable[[], dict[str, Any]],
    approve: Callable[[], dict[str, Any]],
    request_changes: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Post the review body, then apply the verdict.

    The two writes are separate requests, so a failed verdict leaves the body
    behind. That outcome is reported, never retried.
    """
    require_verdict(verdict)
    comment = post_body().get("comment")
    participant = None

    if verdict != "comment":
        apply_verdict = approve if verdict == "approve" else request_changes
        try:
            participant = apply_verdict().get("participant")
        except BitbucketError as exc:
            raise BitbucketError(
                "Bitbucket pull request review body was posted, but the "
                f"{verdict} verdict failed. Inspect `pr discussion {pull_request_id}` "
                f"and `pr reviews {pull_request_id}` before retrying to avoid "
                "duplicating the review comment."
            ) from exc

    return {
        "pull_request_id": pull_request_id,
        "verdict": verdict,
        "comment": comment,
        "participant": participant,
    }
