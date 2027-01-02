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

"""Bitbucket Data Center API operations."""

import json
from typing import Any
from urllib.parse import urlencode

from magpie_bitbucket.client import (
    BitbucketConfig,
    BitbucketError,
    get_json,
    get_json_with_header,
    get_text,
    post_json,
    quote_path,
    require,
    write_request,
    write_request_with_metadata,
)
from magpie_bitbucket.cloud import (
    parse_source_commit_pin,
    require_source_commit,
    source_commit_matches,
)


def _api_base(config: BitbucketConfig) -> str:
    """Return the normalized Bitbucket Data Center REST API base URL."""
    base_url = require(config.base_url, "BITBUCKET_BASE_URL").rstrip("/")
    return f"{base_url}/rest/api/1.0"


def _jira_api_base(config: BitbucketConfig) -> str:
    """Return the Bitbucket Data Center Jira-integration API base URL."""
    base_url = require(config.base_url, "BITBUCKET_BASE_URL").rstrip("/")
    return f"{base_url}/rest/jira/latest"


def _next_page_start(page: dict[str, Any], start: int) -> int | None:
    """Return the validated next page offset, or None when pagination must stop.

    A server that reports a missing, malformed, or non-advancing
    ``nextPageStart`` would otherwise keep the caller requesting the same
    page forever; every Data Center paginator routes through this guard.
    """
    if page.get("isLastPage") is True:
        return None

    next_start = page.get("nextPageStart")
    if not isinstance(next_start, int):
        return None

    if next_start <= start:
        return None

    return next_start


def get_repository(config: BitbucketConfig) -> dict[str, Any]:
    """Fetch repository metadata from Bitbucket Data Center."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}"
    return get_json(url, config)


def get_repository_restrictions(config: BitbucketConfig) -> dict[str, Any]:
    """Fetch branch restrictions from a Bitbucket Data Center repository."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    # Bitbucket Data Center Branch Permissions REST API:
    # search repository branch restrictions using the branch-permissions resource.
    # Atlassian documents this as REPO_ADMIN-gated even though this bridge only
    # performs a read-only GET.
    base_url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/branch-permissions/search"

    start = 0
    combined: dict[str, Any] = {
        "values": [],
        "paginated": True,
        "pages": [],
        "permission_required": "REPO_ADMIN",
    }

    while True:
        page = get_json(f"{base_url}?start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined


def get_pipeline(config: BitbucketConfig, pipeline_uuid: str) -> dict[str, Any]:
    """Reject Cloud pipeline lookups on Data Center before any request."""
    _ = (config, pipeline_uuid)
    raise BitbucketError(
        "Bitbucket Data Center does not support pipeline get. Use pr status for build checks."
    )


def list_open_issues(config: BitbucketConfig) -> dict[str, Any]:
    """Reject native Bitbucket issue listing for Data Center."""
    _ = config
    msg = "Bitbucket Data Center native issue reads are not supported; use linked Jira coverage instead."
    raise BitbucketError(msg)


def get_issue(config: BitbucketConfig, issue_id: str) -> dict[str, Any]:
    """Reject native Bitbucket issue fetch for Data Center."""
    _ = (config, issue_id)
    msg = "Bitbucket Data Center native issue reads are not supported; use linked Jira coverage instead."
    raise BitbucketError(msg)


def create_issue_comment(
    config: BitbucketConfig,
    issue_id: str,
    body: str,
) -> dict[str, Any]:
    """Reject native Bitbucket issue comment creation for Data Center."""
    _ = (config, issue_id, body)
    msg = (
        "Bitbucket Data Center native issue comment writes are not supported; "
        "use linked Jira coverage instead."
    )
    raise BitbucketError(msg)


def get_issue_comments(config: BitbucketConfig, issue_id: str) -> dict[str, Any]:
    """Reject native Bitbucket issue comment fetch for Data Center."""
    _ = (config, issue_id)
    msg = "Bitbucket Data Center native issue comments are not supported; use linked Jira coverage instead."
    raise BitbucketError(msg)


def get_issue_attachments(config: BitbucketConfig, issue_id: str) -> dict[str, Any]:
    """Reject native Bitbucket issue attachment fetch for Data Center."""
    _ = (config, issue_id)
    msg = (
        "Bitbucket Data Center native issue attachments are not supported; use linked Jira coverage instead."
    )
    raise BitbucketError(msg)


def list_open_pull_requests(config: BitbucketConfig) -> dict[str, Any]:
    """List all open pull requests from Bitbucket Data Center."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    base_url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests"

    start = 0
    combined: dict[str, Any] = {
        "values": [],
        "paginated": True,
        "pages": [],
    }

    while True:
        page = get_json(f"{base_url}?state=OPEN&start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined


def create_pull_request(
    config: BitbucketConfig,
    source: str,
    target: str,
    title: str,
    body: str | None,
) -> dict[str, Any]:
    """Create a same-repository pull request on Bitbucket Data Center."""
    raw_project_key = require(config.project_key, "BITBUCKET_PROJECT_KEY")
    raw_repo_slug = require(config.repo_slug, "BITBUCKET_REPO_SLUG")
    project_key = quote_path(raw_project_key)
    repo_slug = quote_path(raw_repo_slug)

    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests"

    repository = {
        "slug": raw_repo_slug,
        "project": {"key": raw_project_key},
    }
    payload: dict[str, Any] = {
        "title": title,
        "fromRef": {
            "id": f"refs/heads/{source}",
            "repository": repository,
        },
        "toRef": {
            "id": f"refs/heads/{target}",
            "repository": repository,
        },
    }
    if body is not None:
        payload["description"] = body

    return post_json(url, config, payload)


def edit_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
    title: str | None,
    description: str | None,
    expected_version: int,
) -> dict[str, Any]:
    """Edit Data Center PR metadata using its optimistic version check.

    ``expected_version`` is the version the caller read with ``pr get`` when it
    built the confirmed preview. A pull request changed since then is refused
    before the PUT, so the edit never overwrites a change the maintainer did
    not see.
    """
    if not pull_request_id.isascii() or not pull_request_id.isdecimal() or int(pull_request_id) <= 0:
        raise BitbucketError("Pull request ID must be a positive decimal integer")

    if title is None and description is None:
        raise BitbucketError("Pull request edit requires title and/or description")
    if title is not None and not title.strip():
        raise BitbucketError("Pull request title must not be empty")

    raw = get_pull_request(config, pull_request_id)

    if type(raw.get("id")) is not int or raw["id"] != int(pull_request_id):
        raise BitbucketError("Data Center PR preflight returned an unexpected ID")

    if raw.get("state") != "OPEN":
        raise BitbucketError("Only OPEN Data Center pull requests can be edited")

    version = raw.get("version")
    if type(version) is not int or version < 0:
        raise BitbucketError("Data Center PR requires a valid nonnegative version")
    if version != expected_version:
        raise BitbucketError(
            f"Data Center PR changed since it was previewed (version {version}, "
            f"expected {expected_version}); re-read it with `pr get {pull_request_id}` "
            "and confirm the edit again"
        )

    old_title = raw.get("title")
    if not isinstance(old_title, str) or not old_title.strip():
        raise BitbucketError("Data Center PR preflight has no valid title")

    old_description = raw.get("description")
    if old_description is not None and not isinstance(old_description, str):
        raise BitbucketError("Data Center PR preflight has invalid description")

    reviewers = raw.get("reviewers")
    if not isinstance(reviewers, list):
        raise BitbucketError("Data Center PR preflight has no valid reviewers list")

    preserved_reviewers: list[dict[str, Any]] = []
    for reviewer in reviewers:
        if not isinstance(reviewer, dict):
            raise BitbucketError("Data Center PR has malformed reviewer metadata")
        user = reviewer.get("user")
        if not isinstance(user, dict):
            raise BitbucketError("Data Center PR reviewer has no valid user")
        username = user.get("name")
        if not isinstance(username, str) or not username.strip():
            raise BitbucketError("Data Center PR reviewer has no valid username")
        preserved_reviewers.append({"user": {"name": username}})

    destination = raw.get("toRef")
    if not isinstance(destination, dict):
        raise BitbucketError("Data Center PR has no valid destination")

    destination_id = destination.get("id")
    repository = destination.get("repository")
    if not isinstance(destination_id, str) or not destination_id.startswith("refs/heads/"):
        raise BitbucketError("Data Center PR destination has no valid branch ref")
    if not isinstance(repository, dict):
        raise BitbucketError("Data Center PR destination has no valid repository")

    repo_slug = repository.get("slug")
    project = repository.get("project")
    if not isinstance(repo_slug, str) or not repo_slug.strip():
        raise BitbucketError("Data Center PR destination has no repository slug")
    if not isinstance(project, dict):
        raise BitbucketError("Data Center PR destination has no project")
    project_key = project.get("key")
    if not isinstance(project_key, str) or not project_key.strip():
        raise BitbucketError("Data Center PR destination has no project key")

    new_title = title.strip() if title is not None else old_title
    new_description = description if description is not None else old_description

    # Data Center may leave out an empty description, so None and "" are the same.
    if new_title == old_title and (new_description or "") == (old_description or ""):
        raise BitbucketError("Pull request edit would not change any metadata")

    payload: dict[str, Any] = {
        "version": version,
        "title": new_title,
        "description": new_description,
        "reviewers": preserved_reviewers,
        "toRef": {
            "id": destination_id,
            "repository": {
                "slug": repo_slug,
                "project": {"key": project_key},
            },
        },
    }

    draft = raw.get("draft")
    if "draft" in raw:
        if type(draft) is not bool:
            raise BitbucketError("Data Center PR has invalid draft metadata")
        payload["draft"] = draft

    configured_project = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    configured_repo = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = f"{_api_base(config)}/projects/{configured_project}/repos/{configured_repo}/pull-requests/{pr_id}"

    try:
        response = write_request_with_metadata(
            url,
            config,
            method="PUT",
            payload=payload,
        )
    except BitbucketError as exc:
        message = str(exc)
        if exc.status is not None and 400 <= exc.status < 500 and exc.status != 408:
            # Definite client-side rejection, including version 409.
            raise

        # Timeout, transport failure, malformed response, or server error:
        # the PUT may already have been applied. Never retry automatically.
        raise BitbucketError(
            "Data Center PR edit outcome unknown; inspect "
            f"`pr get {pull_request_id}` before retrying: {message}"
        ) from exc

    updated = response.body

    if response.status != 200 or updated is None:
        raise BitbucketError(
            "Data Center PR edit outcome unknown: unexpected or empty response; "
            f"inspect `pr get {pull_request_id}` before retrying"
        )

    if (
        type(updated.get("id")) is not int
        or updated["id"] != int(pull_request_id)
        or updated.get("title") != new_title
        or (updated.get("description") or "") != (new_description or "")
    ):
        raise BitbucketError(
            "Data Center PR edit outcome unknown: response does not match "
            f"the requested change; inspect `pr get {pull_request_id}` before retrying"
        )

    returned_reviewers = updated.get("reviewers")
    if not isinstance(returned_reviewers, list):
        raise BitbucketError(
            "Data Center PR edit outcome unknown: response lacks reviewer metadata; "
            f"inspect `pr get {pull_request_id}` before retrying"
        )

    returned_names: list[str] = []
    for reviewer in returned_reviewers:
        if not isinstance(reviewer, dict):
            break
        user = reviewer.get("user")
        if not isinstance(user, dict):
            break
        name = user.get("name")
        if not isinstance(name, str) or not name.strip():
            break
        returned_names.append(name)
    else:
        if sorted(returned_names) == sorted(reviewer["user"]["name"] for reviewer in preserved_reviewers):
            returned_destination = updated.get("toRef")
            if (
                isinstance(returned_destination, dict)
                and returned_destination.get("id") == destination_id
                and returned_destination.get("repository") is not None
                and ("draft" not in raw or updated.get("draft") == raw["draft"])
            ):
                return updated

    raise BitbucketError(
        "Data Center PR edit outcome unknown: returned reviewer, destination, "
        "or draft metadata could not be verified as preserved; "
        f"inspect `pr get {pull_request_id}` before retrying"
    )


def get_pull_request(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch one pull request from Bitbucket Data Center."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}"
    return get_json(url, config)


def get_pull_request_jira_issues(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Fetch Jira issues associated with commits in a Data Center pull request."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)

    url = f"{_jira_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/issues"

    # This endpoint answers with a JSON array, which get_json rejects (it
    # requires an object), so the body is read as text and parsed here.
    response = get_text(
        url,
        config,
        accept="application/json",
    )

    try:
        parsed = json.loads(response["body"])
    except json.JSONDecodeError as exc:
        raise BitbucketError(f"Failed to parse Jira integration JSON response from {url}") from exc

    if not isinstance(parsed, list):
        raise BitbucketError(f"Expected JSON array from Jira integration endpoint {url}")

    return {
        "pull_request_id": pull_request_id,
        "values": [item for item in parsed if isinstance(item, dict)],
    }


def get_pull_request_commits(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch commits from a Bitbucket Data Center pull request."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    base_url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/commits"

    start = 0
    combined: dict[str, Any] = {
        "pull_request_id": pull_request_id,
        "values": [],
        "paginated": True,
        "pages": [],
    }

    while True:
        page = get_json(f"{base_url}?start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined


def get_pull_request_diff(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch the unified diff for a Bitbucket Data Center pull request."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/diff"
    response = get_text(url, config, accept="text/plain")

    return {
        "pull_request_id": pull_request_id,
        "body": response["body"],
        "content_type": response["content_type"],
        "url": response["url"],
    }


def get_pull_request_merge_status(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Test whether a Bitbucket Data Center pull request can be merged."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/merge"
    return get_json(url, config)


def get_pull_request_tasks(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Reject Cloud-style pull request task listing for Data Center."""
    _ = (config, pull_request_id)
    msg = (
        "Bitbucket Data Center pull request tasks are not exposed through the "
        "Cloud-compatible task API; use blocker-comment coverage instead."
    )
    raise BitbucketError(msg)


def get_pull_request_task(config: BitbucketConfig, pull_request_id: str, task_id: str) -> dict[str, Any]:
    """Reject Cloud-style pull request task fetch for Data Center."""
    _ = (config, pull_request_id, task_id)
    msg = (
        "Bitbucket Data Center pull request tasks are not exposed through the "
        "Cloud-compatible task API; use blocker-comment coverage instead."
    )
    raise BitbucketError(msg)


def get_pull_request_merge_checks(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch read-only merge-check context for a Bitbucket Data Center pull request."""
    merge_status = get_pull_request_merge_status(config, pull_request_id)
    status = get_pull_request_status(config, pull_request_id)
    reviews = get_pull_request_reviews(config, pull_request_id)

    pull_request = status.get("pull_request")
    if not isinstance(pull_request, dict):
        pull_request = reviews.get("pull_request")
    if not isinstance(pull_request, dict):
        pull_request = {}

    return {
        "pull_request_id": pull_request_id,
        "pull_request": pull_request,
        "merge": merge_status,
        "status": status,
        "reviews": reviews,
    }


def get_pull_request_status(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch build statuses for the source commit of a Bitbucket Data Center pull request."""
    pull_request = get_pull_request(config, pull_request_id)
    commit = _pull_request_source_commit(pull_request)
    commit_id = quote_path(commit)

    base_url = f"{require(config.base_url, 'BITBUCKET_BASE_URL').rstrip('/')}/rest/build-status/1.0/commits/{commit_id}"

    start = 0
    combined: dict[str, Any] = {
        "pull_request_id": pull_request_id,
        "commit": commit,
        "values": [],
        "paginated": True,
        "pages": [],
        "pull_request": pull_request,
    }

    while True:
        page = get_json(f"{base_url}?start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined


def _open_pull_request(config: BitbucketConfig, pull_request_id: str) -> tuple[dict[str, Any], int]:
    """Fetch an OPEN Data Center pull request and the version a write must pin."""
    pull_request = get_pull_request(config, pull_request_id)

    state = pull_request.get("state")
    if state != "OPEN":
        raise BitbucketError(f"Data Center pull request {pull_request_id} is {state or 'unknown'}, not OPEN")

    version = pull_request.get("version")
    if type(version) is not int or version < 0:
        raise BitbucketError("Data Center PR requires a valid nonnegative version")

    return pull_request, version


def _post_pull_request_transition(
    config: BitbucketConfig,
    pull_request_id: str,
    action: str,
    version: int,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    """POST one lifecycle action; the server refuses it when the version is stale.

    Returns the pull request Bitbucket answered with and the HTTP status it used.
    """
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = (
        f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/"
        f"pull-requests/{pr_id}/{quote_path(action)}?version={version}"
    )
    unknown = f"Data Center PR {action} outcome unknown; inspect `pr get {pull_request_id}` before retrying"

    try:
        response = write_request_with_metadata(url, config, method="POST", payload=payload)
    except BitbucketError as exc:
        if exc.status is not None and 400 <= exc.status < 500 and exc.status != 408:
            # A definite refusal, such as 409 for a stale version or a merge veto.
            raise
        # A timeout, a transport failure or a server error can hide a success.
        # Keep the status, so a caller can still tell a 503 from a dropped connection.
        raise BitbucketError(f"{unknown}: {exc}", status=exc.status) from exc

    pull_request = response.body
    if pull_request is None:
        raise BitbucketError(f"{unknown}: the response was empty")
    if not isinstance(pull_request, dict):
        raise BitbucketError(f"{unknown}: the response was not a pull request")

    return pull_request, response.status


def _current_user_slug(config: BitbucketConfig) -> str:
    """Return the authenticated Bitbucket Data Center user's URL-safe slug."""
    users_url = f"{_api_base(config)}/users"

    _, username = get_json_with_header(users_url, config, "X-AUSERNAME")

    if not isinstance(username, str) or not username.strip():
        raise BitbucketError(
            "Bitbucket Data Center response did not include the authenticated user in X-AUSERNAME"
        )

    username = username.strip()
    start = 0
    matches: list[dict[str, Any]] = []

    while True:
        params: dict[str, str | int] = {"filter": username}
        if start:
            params["start"] = start

        page = get_json(f"{users_url}?{urlencode(params)}", config)

        values = page.get("values")
        if not isinstance(values, list):
            raise BitbucketError("Bitbucket Data Center user search response did not include values")

        matches.extend(user for user in values if isinstance(user, dict) and user.get("name") == username)

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    if not matches:
        raise BitbucketError(f"Bitbucket Data Center could not resolve authenticated user {username!r}")

    if len(matches) > 1:
        raise BitbucketError(
            f"Bitbucket Data Center returned multiple matches for authenticated user {username!r}"
        )

    slug = matches[0].get("slug")

    if not isinstance(slug, str) or not slug.strip():
        raise BitbucketError("Bitbucket Data Center authenticated user did not include a user slug")

    return quote_path(slug)


def _set_pull_request_participant_status(
    config: BitbucketConfig,
    pull_request_id: str,
    status: str,
) -> dict[str, Any]:
    """Set the authenticated user's pull-request participant status."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    user_slug = _current_user_slug(config)

    url = (
        f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/"
        f"pull-requests/{pr_id}/participants/{user_slug}"
    )

    participant = write_request(
        url,
        config,
        method="PUT",
        payload={"status": status},
    )

    if participant is None:
        raise BitbucketError(
            "Bitbucket Data Center participant-status response did not include a participant"
        )

    return {
        "pull_request_id": pull_request_id,
        "participant": participant,
    }


def approve_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Approve one Bitbucket Data Center pull request as the authenticated user."""
    return _set_pull_request_participant_status(
        config,
        pull_request_id,
        "APPROVED",
    )


def unapprove_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Remove the authenticated user's approval from a Data Center pull request."""
    return _set_pull_request_participant_status(
        config,
        pull_request_id,
        "UNAPPROVED",
    )


def request_pull_request_changes(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Request changes on a Data Center pull request as the authenticated user."""
    return _set_pull_request_participant_status(
        config,
        pull_request_id,
        "NEEDS_WORK",
    )


def remove_pull_request_changes_request(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Remove the authenticated user's Data Center change request."""
    return _set_pull_request_participant_status(
        config,
        pull_request_id,
        "UNAPPROVED",
    )


def decline_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
) -> dict[str, Any]:
    """Decline one open Data Center pull request."""
    _, version = _open_pull_request(config, pull_request_id)
    declined, _ = _post_pull_request_transition(config, pull_request_id, "decline", version, {})
    return {
        "pull_request_id": pull_request_id,
        "pull_request": declined,
    }


# Data Center strategy IDs for each contract strategy, in order of preference.
# An administrator chooses which of them a repository allows.
_MERGE_STRATEGIES: dict[str, tuple[str, ...]] = {
    "merge": ("no-ff",),
    "squash": ("squash", "squash-ff-only"),
    "rebase": ("rebase-ff-only", "rebase-no-ff"),
}


def _enabled_merge_strategy(config: BitbucketConfig, strategy: str) -> str:
    """Return the enabled Data Center strategy that serves a contract strategy."""
    if strategy not in _MERGE_STRATEGIES:
        raise BitbucketError(f"Unsupported pull request merge strategy: {strategy}")

    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    settings = get_json(
        f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/settings/pull-requests", config
    )
    merge_config = settings.get("mergeConfig")
    strategies = merge_config.get("strategies") if isinstance(merge_config, dict) else None
    if not isinstance(strategies, list):
        raise BitbucketError("Bitbucket Data Center did not report the repository's merge strategies")

    enabled = [str(item.get("id")) for item in strategies if isinstance(item, dict) and item.get("enabled")]
    for strategy_id in _MERGE_STRATEGIES[strategy]:
        if strategy_id in enabled:
            return strategy_id

    raise BitbucketError(
        f"This repository does not allow the {strategy} strategy; it allows: {', '.join(enabled) or 'none'}"
    )


def merge_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
    strategy: str,
    expected_source_commit: str,
) -> dict[str, Any]:
    """Merge one open Data Center pull request at the source commit the caller confirmed."""
    expected = parse_source_commit_pin(expected_source_commit)
    backend_strategy = _enabled_merge_strategy(config, strategy)

    pull_request, version = _open_pull_request(config, pull_request_id)
    source_commit = _pull_request_source_commit(pull_request)
    require_source_commit(expected, source_commit)

    merged, http_status = _post_pull_request_transition(
        config, pull_request_id, "merge", version, {"strategyId": backend_strategy}
    )

    # The version pin should refuse a merge after a push. Confirm it from the
    # response, so a server that let one through is reported, not trusted.
    from_ref = merged.get("fromRef")
    merged_commit = str(from_ref.get("latestCommit") or "") if isinstance(from_ref, dict) else ""
    if (
        merged.get("state") != "MERGED"
        or not merged_commit
        or not source_commit_matches(expected, merged_commit)
    ):
        raise BitbucketError(
            f"Data Center answered the merge with state {merged.get('state')} at {merged_commit or 'an unknown commit'}, "
            f"not MERGED at {source_commit}; inspect `pr get {pull_request_id}` before doing anything else"
        )

    return {
        "pull_request_id": pull_request_id,
        "strategy": strategy,
        "backend_strategy": backend_strategy,
        "source_commit": source_commit,
        "http_status": http_status,
        "task_url": None,
        "result": merged,
    }


def get_pull_request_merge_task_status(
    config: BitbucketConfig,
    pull_request_id: str,
    task_id: str,
) -> dict[str, Any]:
    """Reject Cloud merge-task status reads for Bitbucket Data Center."""
    _ = (config, pull_request_id, task_id)
    raise BitbucketError("Bitbucket Data Center pull request merge task-status reads are not supported")


def get_pull_request_reviews(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch review-state activity for a Bitbucket Data Center pull request."""
    pull_request = get_pull_request(config, pull_request_id)

    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    base_url = (
        f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/activities"
    )

    start = 0
    combined: dict[str, Any] = {
        "pull_request_id": pull_request_id,
        "pull_request": pull_request,
        "values": [],
        "paginated": True,
        "pages": [],
    }

    while True:
        page = get_json(f"{base_url}?start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined


def _pull_request_source_commit(raw: dict[str, Any]) -> str:
    """Return the Bitbucket Data Center source commit hash for a pull request."""
    from_ref = raw.get("fromRef")
    if isinstance(from_ref, dict):
        latest_commit = from_ref.get("latestCommit")
        if isinstance(latest_commit, str) and latest_commit:
            return latest_commit

    msg = "Bitbucket Data Center pull request response did not include fromRef.latestCommit"
    raise BitbucketError(msg)


def create_pull_request_comment(
    config: BitbucketConfig,
    pull_request_id: str,
    body: str,
) -> dict[str, Any]:
    """Create one top-level comment on a Bitbucket Data Center pull request."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    url = f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/comments"

    comment = post_json(
        url,
        config,
        {"text": body},
    )
    return {
        "pull_request_id": pull_request_id,
        "comment": comment,
    }


def post_pull_request_review(
    config: BitbucketConfig,
    pull_request_id: str,
    verdict: str,
    body: str,
) -> dict[str, Any]:
    """Reject post-review writes for Bitbucket Data Center for now."""
    _ = (config, pull_request_id, verdict, body)
    raise BitbucketError(
        "Bitbucket Data Center pull request post-review writes are not supported by this command yet"
    )


def reject_pull_request(
    config: BitbucketConfig,
    pull_request_id: str,
    reason: str,
) -> dict[str, Any]:
    """Post a confirmed reason on a Data Center pull request, then decline it."""
    if not reason.strip():
        raise BitbucketError("Pull request rejection reason must not be empty")

    # Refuse a merged or declined pull request before the reason is posted on it.
    _open_pull_request(config, pull_request_id)
    comment = create_pull_request_comment(config, pull_request_id, reason).get("comment")

    try:
        decline_result = decline_pull_request(config, pull_request_id)
    except BitbucketError as exc:
        raise BitbucketError(
            "Bitbucket pull request rejection reason was posted, but the "
            f"decline failed. Inspect `pr discussion {pull_request_id}` and "
            f"`pr get {pull_request_id}` before retrying to avoid duplicating "
            f"the rejection comment. Cause: {exc}"
        ) from exc

    return {
        "pull_request_id": pull_request_id,
        "reason": reason,
        "comment": comment,
        "pull_request": decline_result["pull_request"],
    }


# Bitbucket Data Center exposes PR comments through the broader activities feed.
# We fetch the paginated feed here and filter comment-bearing activities during
# normalization so review/merge/rescope lifecycle events are not exposed as
# discussion comments.
def get_pull_request_discussion(config: BitbucketConfig, pull_request_id: str) -> dict[str, Any]:
    """Fetch pull request activities from Bitbucket Data Center."""
    project_key = quote_path(require(config.project_key, "BITBUCKET_PROJECT_KEY"))
    repo_slug = quote_path(require(config.repo_slug, "BITBUCKET_REPO_SLUG"))
    pr_id = quote_path(pull_request_id)
    base_url = (
        f"{_api_base(config)}/projects/{project_key}/repos/{repo_slug}/pull-requests/{pr_id}/activities"
    )

    start = 0
    combined: dict[str, Any] = {
        "pull_request_id": pull_request_id,
        "values": [],
        "paginated": True,
        "pages": [],
    }

    while True:
        page = get_json(f"{base_url}?start={start}", config)
        combined["pages"].append(page)

        values = page.get("values")
        if isinstance(values, list):
            combined["values"].extend(item for item in values if isinstance(item, dict))

        next_start = _next_page_start(page, start)
        if next_start is None:
            break

        start = next_start

    return combined
