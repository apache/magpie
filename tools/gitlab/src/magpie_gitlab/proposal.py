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

from .client import GitLabConfig, GitLabError
from .merge_requests import get_mr, get_mr_commits, get_mr_diff
from .mr_status import status_for_mr


def _read_mr(project: str, mr_iid: int | str, config: GitLabConfig) -> dict[str, Any] | None:
    try:
        return get_mr(project, mr_iid, config)
    except GitLabError as exc:
        # Only a missing MR means null. A missing /diffs or /commits endpoint is an error.
        if isinstance(exc.__cause__, HTTPError) and exc.__cause__.code == 404:
            return None
        raise


def _diff(mr: dict[str, Any], project: str, config: GitLabConfig) -> str:
    download = mr["web_url"] + ".diff"
    # A prepared MR with no commits can have a null file count.
    count = mr.get("changes_count") or 0
    if str(count).endswith("+"):
        return download

    files = get_mr_diff(project, mr["iid"], config, unidiff=True, max_pages=None)
    if len(files) != int(count):
        return download

    patches = []
    for file in files:
        patch = file.get("diff") or ""
        if file.get("collapsed") or file.get("too_large") or not patch.startswith("--- "):
            return download
        # GitLab's unified file headers omit mode changes on existing files.
        mode_changed = file.get("a_mode") != file.get("b_mode")
        if mode_changed and not (file.get("new_file") or file.get("deleted_file")):
            return download
        patches.append(patch if patch.endswith("\n") else patch + "\n")
    return "".join(patches)


def get_mr_proposal(project: str, mr_iid: int | str, config: GitLabConfig) -> dict[str, Any] | None:
    """Read one change-request proposal, including all pages of the MR's diff and commits."""
    mr = _read_mr(project, mr_iid, config)
    if mr is None:
        return None

    head = (mr.get("diff_refs") or {}).get("head_sha")
    preparing = mr.get("changes_count") in (None, "") and not mr.get("prepared_at")
    if preparing or not head or (mr.get("sha") and mr["sha"] != head):
        raise GitLabError("GitLab is still preparing the merge request diff. Retry shortly.")

    diff = _diff(mr, project, config)
    commits = get_mr_commits(project, mr_iid, config, max_pages=None)

    # Both collections follow the current version. A push or retarget can race pagination.
    current = _read_mr(project, mr_iid, config)
    if current is None:
        return None
    version_fields = ("sha", "diff_refs", "target_branch", "changes_count")
    if any(current.get(key) != mr.get(key) for key in version_fields):
        raise GitLabError("Merge request changed during the read. Retry to fetch the new version.")
    if (commits or diff) and not any(commit["id"] == head for commit in commits):
        raise GitLabError("Merge request commits do not include the diff head. Retry shortly.")

    return {
        "id": current["iid"],
        "title": current["title"],
        "author": (current.get("author") or {}).get("username"),
        "created": current["created_at"],
        "updated": current["updated_at"],
        "labels": current.get("labels") or [],
        "permalink": current["web_url"],
        "base": current["target_branch"],
        "diff": diff,
        "commits": commits,
        **status_for_mr(current, project, mr_iid, config),
    }
