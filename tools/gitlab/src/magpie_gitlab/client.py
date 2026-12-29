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
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, override

DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_MAX_PAGES = 10


class GitLabError(Exception):
    pass


@dataclass
class GitLabConfig:
    token: str | None
    instance_url: str
    token_type: str = field(default="bearer")
    auth_scheme: str = field(default="")


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------


def validate_instance_url(url: str) -> None:
    """Reject non-HTTPS URLs unless they target localhost for local dev."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return
    raise GitLabError(f"Insecure instance URL scheme '{parsed.scheme}': HTTPS is required")


# ---------------------------------------------------------------------------
# Safe redirect handler -- prevents token leak on cross-origin or
# HTTPS->HTTP redirects (CWE-200 / CWE-319).
# ---------------------------------------------------------------------------


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block redirects that would leak credentials to another origin."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        orig = urllib.parse.urlparse(req.full_url)
        resolved_dest = urllib.parse.urljoin(req.full_url, newurl)
        dest = urllib.parse.urlparse(resolved_dest)

        # Deny transport downgrade (HTTPS -> HTTP)
        if orig.scheme == "https" and dest.scheme != "https":
            raise GitLabError("Redirect blocked: HTTPS-to-HTTP downgrade is forbidden")

        # Deny cross-origin redirect (scheme, hostname, port)
        orig_origin = (orig.scheme, orig.hostname, orig.port)
        dest_origin = (dest.scheme, dest.hostname, dest.port)
        if orig_origin != dest_origin:
            raise GitLabError(
                f"Redirect blocked: cross-origin redirect from {orig_origin} to {dest_origin} is forbidden"
            )

        return super().redirect_request(req, fp, code, msg, headers, resolved_dest)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect on write requests so a POST cannot silently become a GET."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved_dest = urllib.parse.urljoin(req.full_url, newurl)
        raise GitLabError(
            f"Redirect refused for {req.get_method()} request (HTTP {code}): Location={resolved_dest}"
        )


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeRedirectHandler)


def _build_write_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler)


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


def load_config() -> GitLabConfig:
    """Build a ``GitLabConfig`` from environment variables.

    Prefers ``GITLAB_TOKEN`` (Personal Access Token, sent as ``PRIVATE-TOKEN:``
    when starting with ``glpat-`` or ``Authorization: Bearer`` otherwise).
    Falls back to ``CI_JOB_TOKEN`` (sent as ``JOB-TOKEN:``).
    Tokens are optional for unauthenticated reads on public projects.

    ``GITLAB_INSTANCE_URL`` names the instance and is required with
    ``GITLAB_TOKEN``. Without it, a ``CI_JOB_TOKEN`` is used with
    ``CI_SERVER_URL``, the instance that runs the job, and requests without a
    token go to ``https://gitlab.com``.
    """
    gitlab_token = os.environ.get("GITLAB_TOKEN")
    ci_job_token = os.environ.get("CI_JOB_TOKEN")
    auth_scheme = os.environ.get("GITLAB_AUTH_SCHEME", "")

    if gitlab_token:
        token = gitlab_token
        token_type = "private-token" if token.startswith("glpat-") else "bearer"
    elif ci_job_token:
        token = ci_job_token
        token_type = "job_token"
    else:
        token = None
        token_type = "bearer"

    instance_url = os.environ.get("GITLAB_INSTANCE_URL")
    if instance_url is None and gitlab_token:
        raise GitLabError(
            "GITLAB_TOKEN is set without GITLAB_INSTANCE_URL: set GITLAB_INSTANCE_URL to the instance "
            "the token belongs to, for example https://gitlab.com"
        )
    if instance_url is None and token_type == "job_token":
        instance_url = os.environ.get("CI_SERVER_URL")
        if not instance_url:
            raise GitLabError("CI_JOB_TOKEN is set without CI_SERVER_URL: set GITLAB_INSTANCE_URL")
    instance_url = (instance_url if instance_url is not None else "https://gitlab.com").rstrip("/")
    validate_instance_url(instance_url)
    return GitLabConfig(
        token=token,
        instance_url=instance_url,
        token_type=token_type,
        auth_scheme=auth_scheme,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def quote_path(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _auth_headers(config: GitLabConfig) -> dict[str, str]:
    """Return the correct authentication header for the token type, or none if unauthenticated."""
    headers: dict[str, str] = {"Accept": "application/json"}
    if not config.token:
        return headers

    if config.auth_scheme:
        scheme = config.auth_scheme.strip().lower()
        if scheme in ("private-token", "privatetoken"):
            headers["PRIVATE-TOKEN"] = config.token
        elif scheme == "bearer":
            headers["Authorization"] = f"Bearer {config.token}"
        elif scheme in ("job-token", "job_token", "jobtoken"):
            headers["JOB-TOKEN"] = config.token
        else:
            raise GitLabError(f"Unsupported GITLAB_AUTH_SCHEME: '{config.auth_scheme}'")
    else:
        if config.token_type == "job_token":
            headers["JOB-TOKEN"] = config.token
        elif config.token.startswith("glpat-"):
            headers["PRIVATE-TOKEN"] = config.token
        else:
            headers["Authorization"] = f"Bearer {config.token}"

    return headers


# ---------------------------------------------------------------------------
# Core HTTP helpers
# ---------------------------------------------------------------------------


def get_json(url: str, config: GitLabConfig) -> Any:
    """Fetch a single JSON resource (no pagination)."""
    validate_instance_url(url)
    headers = _auth_headers(config)
    request = urllib.request.Request(url, headers=headers, method="GET")
    opener = _build_opener()
    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise GitLabError(f"HTTP {exc.code}: {exc.reason}") from exc
    except GitLabError:
        raise
    except Exception as exc:
        raise GitLabError(f"Request failed: {exc}") from exc


def require_confirmation(confirmed: bool, action: str) -> None:
    """Fail closed unless the caller explicitly confirmed a mutating operation."""
    if not confirmed:
        raise GitLabError(
            f"Refusing to {action} without explicit confirmation. Re-run with --yes after reviewing."
        )


def _write_json(
    method: str,
    url: str,
    config: GitLabConfig,
    payload: dict[str, Any],
) -> Any:
    """Send an authenticated JSON write request (POST/PUT) using safe redirect handling."""
    if not config.token:
        raise GitLabError(
            f"Refusing to send {method} request without authentication: set GITLAB_TOKEN or CI_JOB_TOKEN"
        )
    validate_instance_url(url)
    headers = _auth_headers(config)
    headers["Content-Type"] = "application/json"
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = _build_write_opener()
    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raise GitLabError(f"HTTP {exc.code}: {exc.reason}") from exc
    except GitLabError:
        raise
    except Exception as exc:
        raise GitLabError(f"Request failed: {exc}") from exc


def post_json(url: str, config: GitLabConfig, payload: dict[str, Any]) -> Any:
    """Send an authenticated JSON POST request."""
    return _write_json("POST", url, config, payload)


def put_json(url: str, config: GitLabConfig, payload: dict[str, Any]) -> Any:
    """Send an authenticated JSON PUT request."""
    return _write_json("PUT", url, config, payload)


def iter_json_pages(url: str, config: GitLabConfig) -> Iterator[tuple[Any, bool]]:
    """Yield each response and whether GitLab advertises another page."""
    validate_instance_url(url)
    headers = _auth_headers(config)
    separator = "&" if "?" in url else "?"
    current_url = f"{url}{separator}per_page=100" if "per_page=" not in url else url

    opener = _build_opener()
    while True:
        request = urllib.request.Request(current_url, headers=headers, method="GET")
        try:
            with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
                data = json.loads(response.read().decode("utf-8"))
                next_page = response.headers.get("X-Next-Page", "").strip()
        except urllib.error.HTTPError as exc:
            raise GitLabError(f"HTTP {exc.code}: {exc.reason}") from exc
        except GitLabError:
            raise
        except Exception as exc:
            raise GitLabError(f"Request failed: {exc}") from exc

        yield data, bool(next_page)
        if not next_page:
            return
        parsed = urllib.parse.urlparse(current_url)
        query = urllib.parse.parse_qs(parsed.query)
        query["page"] = [next_page]
        new_query = urllib.parse.urlencode(query, doseq=True)
        current_url = urllib.parse.urlunparse(parsed._replace(query=new_query))


def fetch_paged_json(
    url: str,
    config: GitLabConfig,
    limit: int | None = None,
    max_pages: int | None = DEFAULT_MAX_PAGES,
    *,
    warn_on_truncate: bool = True,
) -> tuple[list[Any], bool]:
    """Fetch a paginated JSON collection and report whether more pages remained at the cap."""
    validate_instance_url(url)
    headers = _auth_headers(config)
    items: list[Any] = []
    truncated = False
    separator = "&" if "?" in url else "?"
    current_url: str | None = f"{url}{separator}per_page=100" if "per_page=" not in url else url
    pages_fetched = 0

    opener = _build_opener()
    while current_url:
        request = urllib.request.Request(current_url, headers=headers, method="GET")
        try:
            with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
                data = json.loads(response.read().decode("utf-8"))
                if isinstance(data, list):
                    items.extend(data)
                else:
                    if not items:
                        return [data], False
                    raise GitLabError("Unexpected non-list response during pagination")

                pages_fetched += 1
                next_page = response.headers.get("X-Next-Page")
                has_more = isinstance(next_page, str) and bool(next_page.strip())

                if limit is not None and len(items) >= limit:
                    items = items[:limit]
                    truncated = has_more
                    break

                if limit is None and max_pages is not None and pages_fetched >= max_pages:
                    if has_more:
                        truncated = True
                        if warn_on_truncate:
                            print(
                                f"[magpie-gitlab] Note: Results capped at {len(items)} items ({pages_fetched} pages); use --limit to fetch more.",
                                file=sys.stderr,
                            )
                    break

                if not data:
                    break

                if has_more and isinstance(next_page, str):
                    parsed = urllib.parse.urlparse(current_url)
                    query = urllib.parse.parse_qs(parsed.query)
                    query["page"] = [next_page.strip()]
                    new_query = urllib.parse.urlencode(query, doseq=True)
                    current_url = urllib.parse.urlunparse(parsed._replace(query=new_query))
                else:
                    current_url = None
        except urllib.error.HTTPError as exc:
            raise GitLabError(f"HTTP {exc.code}: {exc.reason}") from exc
        except GitLabError:
            raise
        except Exception as exc:
            raise GitLabError(f"Request failed: {exc}") from exc

    return items, truncated


def get_paged_json(
    url: str,
    config: GitLabConfig,
    limit: int | None = None,
    max_pages: int | None = DEFAULT_MAX_PAGES,
) -> list[Any]:
    """Fetch a paginated JSON collection, following ``X-Next-Page`` up to ``limit`` or ``max_pages``."""
    items, _ = fetch_paged_json(url, config, limit=limit, max_pages=max_pages)
    return items


# ---------------------------------------------------------------------------
# High-level resource helpers
# ---------------------------------------------------------------------------


def get_project(project: str, config: GitLabConfig) -> Any:
    url = f"{config.instance_url}/api/v4/projects/{quote_path(project)}"
    return get_json(url, config)
