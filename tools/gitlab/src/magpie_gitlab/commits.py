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

import json
import re
import urllib.error
import urllib.request
from typing import Any

from .client import (
    DEFAULT_MAX_PAGES,
    DEFAULT_TIMEOUT_SECONDS,
    GitLabConfig,
    GitLabError,
    _auth_headers,
    _build_write_opener,
)

DEFAULT_COMMIT_LIMIT = 30
GRAPHQL_PAGE_SIZE = 100

_REPOSITORY_QUERY = """
query Repository($project: ID!) {
  project(fullPath: $project) {
    repository {
      empty
      rootRef
    }
  }
}
"""

_COMMITS_QUERY = """
query Commits($project: ID!, $ref: String!, $after: String, $first: Int!) {
  project(fullPath: $project) {
    repository {
      commits(ref: $ref, after: $after, first: $first) {
        nodes {
          sha
          author {
            username
          }
          authorName
          authorEmail
          message
          webUrl
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

_TRAILER_LINE = re.compile(r"^[A-Za-z0-9-]+:\s*")
_SIGNED_OFF_BY = re.compile(r"^Signed-off-by:\s*(.*?)\s*<([^>]+)>\s*$", re.IGNORECASE)


def _graphql(config: GitLabConfig, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    url = f"{config.instance_url}/api/graphql"
    headers = _auth_headers(config)
    headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url,
        data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with _build_write_opener().open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise GitLabError(f"HTTP {exc.code}: {exc.reason}") from exc
    except GitLabError:
        raise
    except Exception as exc:
        raise GitLabError(f"Request failed: {exc}") from exc

    errors = payload.get("errors") if isinstance(payload, dict) else None
    if errors:
        messages = [str(error.get("message", error)) for error in errors]
        raise GitLabError(f"GraphQL query failed: {'; '.join(messages)}")
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise GitLabError("GraphQL response did not contain data")
    return payload["data"]


def _repository(config: GitLabConfig, project: str) -> dict[str, Any]:
    data = _graphql(config, _REPOSITORY_QUERY, {"project": project})
    project_data = data.get("project")
    if not isinstance(project_data, dict):
        raise GitLabError(f"Project not found: {project}")
    repository = project_data.get("repository")
    if not isinstance(repository, dict):
        raise GitLabError(f"Repository not found: {project}")
    return repository


def _trailer_lines(message: str) -> list[str]:
    lines = message.rstrip().splitlines()
    trailers: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            if trailers:
                break
            continue
        if not _TRAILER_LINE.match(line):
            break
        trailers.append(line)
    return list(reversed(trailers))


def _has_author_sign_off(message: str | None, author_name: str | None, author_email: str | None) -> bool:
    if not message or not author_name or not author_email:
        return False
    expected_name = author_name.strip().casefold()
    expected_email = author_email.strip().casefold()
    for line in _trailer_lines(message):
        match = _SIGNED_OFF_BY.match(line)
        if (
            match
            and match.group(1).strip().casefold() == expected_name
            and match.group(2).strip().casefold() == expected_email
        ):
            return True
    return False


def _commit_ref(commit: dict[str, Any]) -> dict[str, Any]:
    author_name = commit.get("authorName")
    author_email = commit.get("authorEmail")
    message = commit.get("message")
    return {
        "sha": commit.get("sha"),
        # GitLab's Commit GraphQL type has no merge-request association.
        "change_id": None,
        "author_name": author_name,
        "author_email": author_email,
        "signed_off_by": _has_author_sign_off(message, author_name, author_email),
    }


def list_authored_commits(
    project: str,
    person: str,
    config: GitLabConfig,
    limit: int = DEFAULT_COMMIT_LIMIT,
) -> dict[str, Any]:
    """Return matching default-branch commits and whether the page cap cut the search short."""
    if not person.strip():
        raise ValueError("person must be a GitLab username")
    if limit < 1:
        raise ValueError("limit must be at least 1")

    repository = _repository(config, project)
    root_ref = repository.get("rootRef")
    if repository.get("empty") or not isinstance(root_ref, str) or not root_ref:
        return {"items": [], "capped": False}

    expected_username = person.casefold()
    results: list[dict[str, Any]] = []
    after: str | None = None
    for _ in range(DEFAULT_MAX_PAGES):
        data = _graphql(
            config,
            _COMMITS_QUERY,
            {
                "project": project,
                "ref": root_ref,
                "after": after,
                "first": GRAPHQL_PAGE_SIZE,
            },
        )
        project_data = data.get("project")
        repository_data = project_data.get("repository") if isinstance(project_data, dict) else None
        commits = repository_data.get("commits") if isinstance(repository_data, dict) else None
        if not isinstance(commits, dict):
            raise GitLabError(f"Commits are unavailable for repository: {project}")

        nodes = commits.get("nodes")
        if not isinstance(nodes, list):
            raise GitLabError("GraphQL commits response did not contain nodes")
        for commit in nodes:
            if not isinstance(commit, dict):
                continue
            author = commit.get("author")
            username = author.get("username") if isinstance(author, dict) else None
            if not isinstance(username, str) or username.casefold() != expected_username:
                continue
            results.append(_commit_ref(commit))
            if len(results) == limit:
                return {"items": results, "capped": False}

        page_info = commits.get("pageInfo")
        if not isinstance(page_info, dict) or not page_info.get("hasNextPage"):
            return {"items": results, "capped": False}
        next_cursor = page_info.get("endCursor")
        if not isinstance(next_cursor, str) or not next_cursor:
            raise GitLabError("GraphQL commits response advertised a page without a cursor")
        after = next_cursor

    return {"items": results, "capped": True}
