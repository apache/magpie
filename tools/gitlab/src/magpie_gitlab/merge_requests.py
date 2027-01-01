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
from typing import Any

from .client import GitLabConfig, GitLabError, get_json, get_paged_json, post_json, put_json, quote_path
from .mr_status import status_for_mr

VALID_REVIEW_VERDICTS = ("comment", "approve", "request-changes")
VALID_LAND_STRATEGIES = ("merge", "squash", "rebase")


def _mr_url(project: str, mr_iid: int | str, config: GitLabConfig) -> str:
    return f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests/{quote_path(str(mr_iid))}"


def list_mrs(
    project: str,
    config: GitLabConfig,
    state: str = "opened",
    limit: int | None = None,
    *,
    author: str | None = None,
    labels: str | None = None,
    reviewer: str | None = None,
    created_before: str | None = None,
    updated_before: str | None = None,
) -> list[Any]:
    """List matching MRs by most recent update, with comma-separated labels and inclusive ISO 8601 cutoffs."""
    params = {
        "state": state,
        "order_by": "updated_at",
        "sort": "desc",
        "author_username": author,
        "labels": labels,
        "reviewer_username": reviewer,
        "created_before": created_before,
        "updated_before": updated_before,
    }
    query = urllib.parse.urlencode({key: value for key, value in params.items() if value is not None})
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests?{query}"
    return get_paged_json(url, config, limit=limit)


def get_mr(project: str, mr_iid: int | str, config: GitLabConfig) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests/{quote_path(str(mr_iid))}"
    return get_json(url, config)


def get_mr_status(project: str, mr_iid: int | str, config: GitLabConfig) -> dict[str, str]:
    mr = get_mr(project, mr_iid, config)
    return status_for_mr(mr, project, mr_iid, config)


def get_mr_diff(
    project: str,
    mr_iid: int | str,
    config: GitLabConfig,
    limit: int | None = None,
) -> list[Any]:
    """Fetch MR diff hunks using the paginated /diffs endpoint (GitLab 15.7+)."""
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests/{quote_path(str(mr_iid))}/diffs"
    return get_paged_json(url, config, limit=limit)


def get_mr_commits(
    project: str,
    mr_iid: int | str,
    config: GitLabConfig,
    limit: int | None = None,
) -> list[Any]:
    url = f"{_mr_url(project, mr_iid, config)}/commits"
    return get_paged_json(url, config, limit=limit)


def get_mr_discussions(
    project: str,
    mr_iid: int | str,
    config: GitLabConfig,
    limit: int | None = None,
) -> list[Any]:
    url = (
        f"{config.instance_url}/api/v4/projects/{quote_path(project)}"
        f"/merge_requests/{quote_path(str(mr_iid))}/discussions"
    )
    return get_paged_json(url, config, limit=limit)


def post_review(
    project: str,
    mr_iid: int | str,
    verdict: str,
    body: str,
    config: GitLabConfig,
    expected_sha: str | None = None,
) -> dict[str, Any]:
    """Post a review verdict and body on a merge request.

    Maps ``contract:change-request`` ``post_review`` to GitLab REST API v4:
    - ``comment`` posts an MR note.
    - ``approve`` posts the review note first, then approves the MR (optionally
      pinned to ``expected_sha`` to guard against stale-head races).
    - ``request-changes`` opens a resolvable discussion thread because GitLab
      REST API v4 does not provide a native change-request verdict endpoint.
    """
    if verdict not in VALID_REVIEW_VERDICTS:
        raise GitLabError(
            f"Unsupported review verdict {verdict!r}; expected one of {', '.join(VALID_REVIEW_VERDICTS)}"
        )
    if not body.strip():
        raise GitLabError("Review body must not be empty")
    sha: str | None = None
    if expected_sha is not None:
        if verdict != "approve":
            raise GitLabError("--expected-sha is only supported when verdict is 'approve'")
        sha = expected_sha.strip()
        if not sha:
            raise GitLabError("Expected commit SHA must not be empty")

    base = _mr_url(project, mr_iid, config)
    if verdict == "comment":
        note = post_json(f"{base}/notes", config, {"body": body})
        return {"verdict": verdict, "note": note}
    if verdict == "approve":
        note = post_json(f"{base}/notes", config, {"body": body})
        approve_payload: dict[str, Any] = {"sha": sha} if sha else {}
        try:
            approval = post_json(f"{base}/approve", config, approve_payload)
        except GitLabError as exc:
            note_id = note.get("id") if isinstance(note, dict) else None
            raise GitLabError(f"Review note was posted (id={note_id}), but /approve failed: {exc}") from exc
        return {"verdict": verdict, "note": note, "approval": approval}

    discussion = post_json(
        f"{base}/discussions",
        config,
        {"body": f"Changes requested:\n\n{body}"},
    )
    return {"verdict": verdict, "discussion": discussion}


def land_mr(
    project: str,
    mr_iid: int | str,
    config: GitLabConfig,
    strategy: str = "merge",
    expected_sha: str | None = None,
) -> dict[str, Any]:
    """Merge a merge request via GitLab REST API v4.

    GitLab's ``/merge`` endpoint supports ``squash`` directly, but does not
    perform an inline rebase before merging; when ``rebase`` is requested this
    falls back to ``merge`` and reports both strategies per the
    ``contract:change-request`` ``land`` contract.
    """
    if strategy not in VALID_LAND_STRATEGIES:
        raise GitLabError(
            f"Unsupported land strategy {strategy!r}; expected one of {', '.join(VALID_LAND_STRATEGIES)}"
        )
    if expected_sha is None or not expected_sha.strip():
        raise GitLabError("--expected-sha is required for mr land")
    sha = expected_sha.strip()
    payload: dict[str, Any] = {"sha": sha}
    if strategy == "squash":
        payload["squash"] = True

    result = put_json(f"{_mr_url(project, mr_iid, config)}/merge", config, payload)
    landed_ref = (
        next(
            (
                result[k]
                for k in ("merge_commit_sha", "squash_commit_sha", "sha")
                if isinstance(result.get(k), str) and result[k]
            ),
            None,
        )
        if isinstance(result, dict)
        else None
    )
    if isinstance(result, dict) and result.get("squash") is True:
        strategy_used = "squash"
    elif (
        isinstance(result, dict)
        and isinstance(result.get("merge_commit_sha"), str)
        and result["merge_commit_sha"]
    ):
        strategy_used = "merge"
    elif landed_ref == sha:
        strategy_used = "fast-forward"
    else:
        strategy_used = "merge" if strategy == "rebase" else strategy
    response: dict[str, Any] = {
        "strategy_requested": strategy,
        "strategy_used": strategy_used,
        "landed_ref": landed_ref,
        "merge": result,
    }
    if strategy == "rebase":
        response["note"] = (
            "GitLab /merge does not perform an inline rebase; fell back to 'merge' "
            "(rebase the MR first or configure fast-forward/rebase merge on the project)."
        )
    return response


def reject_mr(
    project: str,
    mr_iid: int | str,
    reason: str,
    config: GitLabConfig,
) -> dict[str, Any]:
    """Close a merge request with a recorded reason note.

    Posts the rationale note before closing the MR so a failed note call does
    not silently close the merge request without explanation.
    """
    if not reason.strip():
        raise GitLabError("Rejection reason must not be empty")
    base = _mr_url(project, mr_iid, config)
    note = post_json(f"{base}/notes", config, {"body": reason})
    try:
        mr = put_json(base, config, {"state_event": "close"})
    except GitLabError as exc:
        note_id = note.get("id") if isinstance(note, dict) else None
        raise GitLabError(
            f"Rejection note was posted (id={note_id}), but closing the MR failed: {exc}"
        ) from exc
    return {"note": note, "merge_request": mr}
