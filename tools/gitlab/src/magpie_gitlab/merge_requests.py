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

from . import client
from .client import GitLabConfig, get_json, get_paged_json, quote_path
from .mr_status import status_for_mr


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
    *,
    unidiff: bool = False,
    max_pages: int | None = client.DEFAULT_MAX_PAGES,
) -> list[Any]:
    """Fetch MR diff hunks using the paginated /diffs endpoint (GitLab 15.7+)."""
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests/{quote_path(str(mr_iid))}/diffs"
    if unidiff:
        url += "?unidiff=true"
    return get_paged_json(url, config, limit=limit, max_pages=max_pages)


def get_mr_commits(
    project: str,
    mr_iid: int | str,
    config: GitLabConfig,
    limit: int | None = None,
    *,
    max_pages: int | None = client.DEFAULT_MAX_PAGES,
) -> list[Any]:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/merge_requests/{quote_path(str(mr_iid))}/commits"
    return get_paged_json(url, config, limit=limit, max_pages=max_pages)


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
