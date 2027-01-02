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

from typing import Any
from urllib.error import HTTPError

from .client import GitLabConfig, GitLabError, get_json, quote_path


def _is_approved(project: str, mr_iid: int | str, config: GitLabConfig) -> bool:
    url = (
        f"{config.instance_url}/api/v4/projects/{quote_path(project)}"
        f"/merge_requests/{quote_path(str(mr_iid))}/approvals"
    )
    try:
        approvals = get_json(url, config)
    except GitLabError as exc:
        # Public MRs and job tokens can have more limited access to approvals.
        if isinstance(exc.__cause__, HTTPError) and exc.__cause__.code in (401, 403, 404):
            return False
        raise
    # With no required rules, GitLab can set approved before anyone has reviewed the MR.
    return approvals.get("approved") is True and bool(approvals.get("approved_by"))


def _mr_state(mr: dict[str, Any], project: str, mr_iid: int | str, config: GitLabConfig) -> str:
    state = mr.get("state")
    if state == "merged":
        return "landed"
    if state == "closed":
        return "rejected"
    if state != "opened":
        return "unknown"

    detail = mr.get("detailed_merge_status")
    if detail == "requested_changes":
        return "changes-requested"
    if _is_approved(project, mr_iid, config):
        return "approved"
    if detail == "discussions_not_resolved" or mr.get("user_notes_count"):
        return "under-review"
    return "open"


def _pipeline_checks(pipeline: object) -> str:
    if not isinstance(pipeline, dict):
        return "none"
    status = pipeline.get("status")
    if status == "success":
        return "passing"
    if status in ("failed", "canceled"):
        return "failing"
    if status in (
        "created",
        "waiting_for_resource",
        "preparing",
        "waiting_for_callback",
        "pending",
        "running",
        "canceling",
        "manual",
        "scheduled",
    ):
        return "pending"
    return "none"


def _mr_mergeable(mr: dict[str, Any]) -> str:
    if mr.get("state") != "opened":
        return "unknown"
    detail = mr.get("detailed_merge_status")
    # GitLab also returns has_conflicts=false while the asynchronous check is running.
    if mr.get("has_conflicts") is True or detail == "conflict":
        return "conflicting"
    if detail == "mergeable" or (detail is None and mr.get("merge_status") == "can_be_merged"):
        return "clean"
    return "unknown"


def status_for_mr(
    mr: dict[str, Any], project: str, mr_iid: int | str, config: GitLabConfig
) -> dict[str, str]:
    """Compute the change-request status without fetching the MR again."""
    return {
        "state": _mr_state(mr, project, mr_iid, config),
        "checks": _pipeline_checks(mr.get("head_pipeline", mr.get("pipeline"))),
        "mergeable": _mr_mergeable(mr),
    }
