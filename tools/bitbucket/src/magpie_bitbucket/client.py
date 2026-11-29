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

"""Shared Bitbucket client configuration and HTTP helpers."""

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, override

DEFAULT_TIMEOUT_SECONDS = 30
_ALLOWED_AUTH_SCHEMES = {"basic", "bearer"}


class BitbucketError(Exception):
    """Raised when the Bitbucket bridge cannot complete a request.

    ``status`` carries the HTTP status code when Bitbucket answered with an
    error response, so callers can classify it without parsing the message.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class NoAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects so Authorization is not forwarded to another host."""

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
        raise BitbucketError(f"Bitbucket request redirected to {newurl}; refusing to forward credentials")


class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only when the redirect stays on the same HTTPS origin."""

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
        old = urllib.parse.urlparse(req.full_url)
        target = urllib.parse.urljoin(req.full_url, newurl)
        new = urllib.parse.urlparse(target)

        if _origin(new) != _origin(old):
            raise BitbucketError(f"Bitbucket request redirected to {target}; refusing to forward credentials")

        return urllib.request.Request(
            target,
            headers=dict(req.header_items()),
            method=req.get_method(),
        )


def _origin(parsed: urllib.parse.ParseResult) -> tuple[str, str | None, int | None]:
    """Return the effective HTTPS origin for redirect comparisons."""
    return (parsed.scheme, parsed.hostname, _effective_port(parsed))


def _effective_port(parsed: urllib.parse.ParseResult) -> int | None:
    """Return the explicit or default port for an HTTPS URL."""
    if parsed.port is not None:
        return parsed.port
    if parsed.scheme == "https":
        return 443
    return None


@dataclass(frozen=True)
class WriteResponse:
    """Metadata and optional JSON body from one guarded write request."""

    status: int
    location: str | None
    body: dict[str, Any] | None


@dataclass(frozen=True)
class BitbucketConfig:
    """Environment-derived Bitbucket bridge configuration."""

    kind: str
    token: str | None
    auth_scheme: str
    username: str | None
    workspace: str | None
    repo_slug: str | None
    base_url: str | None
    project_key: str | None


def load_config() -> BitbucketConfig:
    """Load Bitbucket bridge configuration from environment variables."""
    kind = os.environ.get("BITBUCKET_KIND", "cloud").strip().lower()
    if kind not in {"cloud", "datacenter"}:
        raise BitbucketError("BITBUCKET_KIND must be 'cloud' or 'datacenter'")

    default_auth_scheme = "Basic" if kind == "cloud" else "Bearer"

    return BitbucketConfig(
        kind=kind,
        token=os.environ.get("BITBUCKET_TOKEN"),
        auth_scheme=os.environ.get("BITBUCKET_AUTH_SCHEME", default_auth_scheme),
        username=os.environ.get("BITBUCKET_CLOUD_USER"),
        workspace=os.environ.get("BITBUCKET_WORKSPACE"),
        repo_slug=os.environ.get("BITBUCKET_REPO_SLUG"),
        base_url=os.environ.get("BITBUCKET_BASE_URL"),
        project_key=os.environ.get("BITBUCKET_PROJECT_KEY"),
    )


def require(value: str | None, name: str) -> str:
    """Return a required config value or raise a readable bridge error."""
    if not value:
        raise BitbucketError(f"{name} is required")
    return value


def quote_path(value: str) -> str:
    """Quote one URL path segment."""
    return urllib.parse.quote(value, safe="")


def make_auth_header(config: BitbucketConfig) -> str:
    """Build the Authorization header for the selected Bitbucket backend."""
    token = require(config.token, "BITBUCKET_TOKEN")
    scheme = config.auth_scheme.strip()

    if scheme.lower() not in _ALLOWED_AUTH_SCHEMES:
        raise BitbucketError("BITBUCKET_AUTH_SCHEME must be 'Basic' or 'Bearer'")

    if scheme.lower() == "basic":
        username = require(config.username, "BITBUCKET_CLOUD_USER")
        raw = f"{username}:{token}".encode()
        return f"Basic {base64.b64encode(raw).decode('ascii')}"

    return f"Bearer {token}"


def get_json(url: str, config: BitbucketConfig) -> dict[str, Any]:
    """GET a Bitbucket API URL and parse the JSON response."""
    _require_https(url)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": make_auth_header(config),
        },
        method="GET",
    )

    opener = urllib.request.build_opener(NoAuthRedirectHandler)

    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body)
            if not isinstance(parsed, dict):
                raise BitbucketError(f"Expected JSON object from {url}")
            return parsed
    except BitbucketError:
        raise
    except urllib.error.HTTPError as exc:
        message = _read_http_error(exc)
        raise BitbucketError(
            f"Bitbucket request failed with HTTP {exc.code}: {message}", status=exc.code
        ) from exc
    except urllib.error.URLError as exc:
        raise BitbucketError(f"Failed to connect to Bitbucket: {exc.reason}") from exc
    except TimeoutError as exc:
        raise BitbucketError(
            f"Timed out while connecting to Bitbucket after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc
    except json.JSONDecodeError as exc:
        raise BitbucketError(f"Failed to parse JSON response from {url}") from exc


def get_json_with_header(
    url: str,
    config: BitbucketConfig,
    header: str,
) -> tuple[dict[str, Any], str | None]:
    """GET a Bitbucket API URL and return JSON plus one response header."""
    _require_https(url)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": make_auth_header(config),
        },
        method="GET",
    )

    opener = urllib.request.build_opener(NoAuthRedirectHandler)

    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body)

            if not isinstance(parsed, dict):
                raise BitbucketError(f"Expected JSON object from {url}")

            return parsed, response.headers.get(header)

    except BitbucketError:
        raise
    except urllib.error.HTTPError as exc:
        message = _read_http_error(exc)
        raise BitbucketError(
            f"Bitbucket request failed with HTTP {exc.code}: {message}", status=exc.code
        ) from exc
    except urllib.error.URLError as exc:
        raise BitbucketError(f"Failed to connect to Bitbucket: {exc.reason}") from exc
    except TimeoutError as exc:
        raise BitbucketError(
            f"Timed out while connecting to Bitbucket after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc
    except json.JSONDecodeError as exc:
        raise BitbucketError(f"Failed to parse JSON response from {url}") from exc


def write_request_with_metadata(
    url: str,
    config: BitbucketConfig,
    *,
    method: str,
    payload: dict[str, Any] | None = None,
) -> WriteResponse:
    """Execute one guarded Bitbucket mutation and retain response metadata."""
    _require_https(url)

    data = None
    headers = {
        "Accept": "application/json",
        "Authorization": make_auth_header(config),
    }

    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method,
    )

    # Writes never follow redirects: repeating a mutation at a redirected
    # location is less safe than failing and requiring the caller to retry.
    opener = urllib.request.build_opener(NoAuthRedirectHandler)

    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8")
            parsed: dict[str, Any] | None = None

            if body.strip():
                decoded = json.loads(body)
                if not isinstance(decoded, dict):
                    raise BitbucketError(f"Expected JSON object from {url}")
                parsed = decoded

            return WriteResponse(
                status=response.status,
                location=response.headers.get("Location"),
                body=parsed,
            )
    except BitbucketError:
        raise
    except urllib.error.HTTPError as exc:
        message = _read_http_error(exc)
        raise BitbucketError(
            f"Bitbucket request failed with HTTP {exc.code}: {message}", status=exc.code
        ) from exc
    except urllib.error.URLError as exc:
        raise BitbucketError(f"Failed to connect to Bitbucket: {exc.reason}") from exc
    except TimeoutError as exc:
        raise BitbucketError(
            f"Timed out while connecting to Bitbucket after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc
    except json.JSONDecodeError as exc:
        raise BitbucketError(f"Failed to parse JSON response from {url}") from exc


def write_request(
    url: str,
    config: BitbucketConfig,
    *,
    method: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Execute one guarded Bitbucket mutation and parse an optional JSON response."""
    return write_request_with_metadata(
        url,
        config,
        method=method,
        payload=payload,
    ).body


def post_json(
    url: str,
    config: BitbucketConfig,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """POST JSON to a Bitbucket API URL and parse the JSON response."""
    result = write_request(
        url,
        config,
        method="POST",
        payload=payload,
    )
    if result is None:
        raise BitbucketError(f"Expected JSON object from {url}")
    return result


def get_text(url: str, config: BitbucketConfig, accept: str = "text/plain") -> dict[str, Any]:
    """GET a Bitbucket API URL and return a text response with metadata."""
    _require_https(url)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "Authorization": make_auth_header(config),
        },
        method="GET",
    )

    opener = urllib.request.build_opener(SameHostRedirectHandler)

    try:
        with opener.open(request, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
            charset = response.headers.get_content_charset("utf-8")
            body = response.read().decode(charset, errors="replace")
            return {
                "body": body,
                "content_type": response.headers.get("Content-Type"),
                "url": response.geturl(),
            }
    except BitbucketError:
        raise
    except urllib.error.HTTPError as exc:
        message = _read_http_error(exc)
        raise BitbucketError(
            f"Bitbucket request failed with HTTP {exc.code}: {message}", status=exc.code
        ) from exc
    except urllib.error.URLError as exc:
        raise BitbucketError(f"Failed to connect to Bitbucket: {exc.reason}") from exc
    except TimeoutError as exc:
        raise BitbucketError(
            f"Timed out while connecting to Bitbucket after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc


def _require_https(url: str) -> None:
    """Require HTTPS for Bitbucket API URLs."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise BitbucketError("Bitbucket API URLs must use HTTPS")


def _read_http_error(exc: urllib.error.HTTPError) -> str:
    """Read the response body from an HTTPError when available."""
    try:
        body = exc.read().decode("utf-8")
    except Exception:
        return exc.reason

    if not body:
        return exc.reason

    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return body

    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if parsed.get("message"):
            return str(parsed["message"])
        if parsed.get("errors"):
            return str(parsed["errors"])

    return body
