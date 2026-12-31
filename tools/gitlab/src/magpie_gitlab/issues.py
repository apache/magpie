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


def list_issues(
    project: str,
    config: GitLabConfig,
    state: str = "opened",
    limit: int | None = None,
) -> list[Any]:
    query = urllib.parse.urlencode({"state": state})
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues?{query}"
    return get_paged_json(url, config, limit=limit)


def get_issue(project: str, issue_iid: int | str, config: GitLabConfig) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}"
    return get_json(url, config)


def create_issue(
    project: str,
    config: GitLabConfig,
    title: str,
    description: str | None = None,
    labels: list[str] | None = None,
) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues"
    payload: dict[str, Any] = {"title": title}
    if description is not None:
        payload["description"] = description
    if labels:
        payload["labels"] = ",".join(labels)
    return post_json(url, config, payload)


def edit_issue(
    project: str,
    issue_iid: int | str,
    config: GitLabConfig,
    title: str | None = None,
    description: str | None = None,
) -> Any:
    payload: dict[str, Any] = {}
    if title is not None:
        payload["title"] = title
    if description is not None:
        payload["description"] = description
    if not payload:
        raise GitLabError("edit_issue requires at least one of title or description")
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}"
    return put_json(url, config, payload)


def label_issue(
    project: str,
    issue_iid: int | str,
    config: GitLabConfig,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
) -> Any:
    payload: dict[str, Any] = {}
    if add_labels:
        payload["add_labels"] = ",".join(add_labels)
    if remove_labels:
        payload["remove_labels"] = ",".join(remove_labels)
    if not payload:
        raise GitLabError("label_issue requires at least one of add_labels or remove_labels")
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}"
    return put_json(url, config, payload)


def comment_issue(
    project: str,
    issue_iid: int | str,
    config: GitLabConfig,
    body: str,
) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}/notes"
    return post_json(url, config, {"body": body})


def close_issue(project: str, issue_iid: int | str, config: GitLabConfig) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}/issues/{quote_path(str(issue_iid))}"
    return put_json(url, config, {"state_event": "close"})
