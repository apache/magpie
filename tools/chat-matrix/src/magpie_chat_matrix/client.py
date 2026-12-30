# SPDX-License-Identifier: Apache-2.0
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

"""Matrix client configuration and read-only HTTP helpers."""

import http.client
import ipaddress
import json
import math
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override

DEFAULT_TIMEOUT_SECONDS = 30
API_PREFIX = "/_matrix/client/v3"
TOKEN_FILE = Path(".config") / "apache-magpie" / "matrix-token"


class MatrixError(Exception):
    """Raised when the Matrix adapter cannot complete a request."""


class MatrixNotFoundError(MatrixError):
    """The homeserver answered 404: the room state or event does not exist."""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so the access token never leaves the configured homeserver."""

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
        raise MatrixError(
            f"The homeserver answered with a redirect (HTTP {code}); refusing to forward the access token"
        )


@dataclass(frozen=True)
class MatrixConfig:
    """Environment-derived Matrix adapter configuration."""

    base_url: str
    access_token: str


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _load_base_url() -> str:
    raw_url = os.environ.get("MATRIX_HOMESERVER_URL", "").strip()
    if not raw_url:
        raise MatrixError("MATRIX_HOMESERVER_URL is required (the homeserver's https:// base URL)")
    try:
        parsed = urllib.parse.urlsplit(raw_url)
        host = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise MatrixError("Invalid MATRIX_HOMESERVER_URL: check its host and port") from exc
    if not host:
        raise MatrixError("MATRIX_HOMESERVER_URL must name a host")
    # Plain http would send the access token in clear text; it is allowed only to this machine.
    if parsed.scheme != "https" and not (parsed.scheme == "http" and _is_loopback(host)):
        raise MatrixError("MATRIX_HOMESERVER_URL must be an https:// URL")
    if parsed.username is not None or parsed.query or parsed.fragment or "?" in raw_url or "#" in raw_url:
        raise MatrixError("MATRIX_HOMESERVER_URL must not carry credentials, a query or a fragment")
    if parsed.path.strip("/"):
        raise MatrixError("MATRIX_HOMESERVER_URL must be the homeserver's base URL, without a path")
    return f"{parsed.scheme}://{parsed.netloc}"


def _load_access_token() -> str:
    token = os.environ.get("MATRIX_ACCESS_TOKEN", "").strip()
    if not token:
        token_file = Path.home() / TOKEN_FILE
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            token = ""
        except (OSError, UnicodeDecodeError) as exc:
            raise MatrixError(f"Cannot read the Matrix access token from {token_file}: {exc}") from exc
    if not token:
        raise MatrixError(
            f"A Matrix access token is required: set MATRIX_ACCESS_TOKEN or write it to ~/{TOKEN_FILE}"
        )
    if not token.isascii() or any(char.isspace() for char in token):
        raise MatrixError("The Matrix access token must be ASCII without whitespace")
    return token


def load_config() -> MatrixConfig:
    """Load the adapter configuration from the environment and the token file."""
    return MatrixConfig(base_url=_load_base_url(), access_token=_load_access_token())


def api_url(
    config: MatrixConfig, segments: Sequence[str], params: Mapping[str, str | int] | None = None
) -> str:
    """Build a client-server API URL; every path segment is percent-encoded whole."""
    path = "/".join(urllib.parse.quote(segment, safe="") for segment in segments)
    url = f"{config.base_url}{API_PREFIX}/{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return url


class _KeepAliveConnection(http.client.HTTPSConnection):
    """Ask the homeserver to leave closing the connection to this side.

    urllib sends ``Connection: close`` on every request, so the server closes first. The proxy
    of the agent sandbox then drops what it has not yet passed on, and a response larger than
    a few kilobytes arrives cut short. The response is still closed here once it has been read.
    """

    @override
    def request(self, method: str, url: str, body: Any = None, headers: Any = None, **kwargs: Any) -> None:
        super().request(
            method, url, body=body, headers={**(headers or {}), "Connection": "keep-alive"}, **kwargs
        )


class _KeepAliveHandler(urllib.request.HTTPSHandler):
    @override
    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_KeepAliveConnection, req, context=ssl.create_default_context())


def _urlopen(request: urllib.request.Request, timeout: float) -> Any:
    """Open a GET without following redirects (patched in tests)."""
    if request.get_method() != "GET":
        raise MatrixError("Only GET requests are supported by the read-only Matrix adapter")
    opener = urllib.request.build_opener(NoRedirectHandler(), _KeepAliveHandler())
    return opener.open(request, timeout=timeout)


def get_json(
    config: MatrixConfig, segments: Sequence[str], params: Mapping[str, str | int] | None = None
) -> dict[str, Any]:
    """GET a client-server API path and parse the JSON object it returns."""
    url = api_url(config, segments, params)
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {config.access_token}"},
        method="GET",
    )
    try:
        with _urlopen(request, DEFAULT_TIMEOUT_SECONDS) as response:
            parsed = json.loads(response.read().decode("utf-8"))
    except MatrixError:
        raise
    except urllib.error.HTTPError as exc:
        message = _http_error_message(exc)
        if exc.code == 404:
            raise MatrixNotFoundError(message) from exc
        raise MatrixError(message) from exc
    except urllib.error.URLError as exc:
        raise MatrixError(f"Failed to connect to the Matrix homeserver: {exc.reason}") from exc
    except TimeoutError as exc:
        raise MatrixError(
            f"Timed out talking to the Matrix homeserver after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MatrixError(f"The Matrix homeserver returned a response that is not JSON: {url}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise MatrixError(f"Failed to read the Matrix homeserver response: {exc}") from exc
    if not isinstance(parsed, dict):
        raise MatrixError(f"Expected a JSON object from {url}")
    return parsed


def _seconds(count: int) -> str:
    return "1 second" if count == 1 else f"{count} seconds"


def _retry_hint(exc: urllib.error.HTTPError, body: object) -> str:
    """Say how long to wait after a 429, rounded up so the hint never suggests retrying early."""
    header = (exc.headers.get("Retry-After") or "").strip() if exc.headers else ""
    if header.isascii() and header.isdigit():
        return _seconds(int(header))
    retry_ms = body.get("retry_after_ms") if isinstance(body, dict) else None
    if isinstance(retry_ms, int | float) and not isinstance(retry_ms, bool) and 0 <= retry_ms < float("inf"):
        return _seconds(math.ceil(retry_ms / 1000))
    return "a while"


def _http_error_message(exc: urllib.error.HTTPError) -> str:
    """Describe an HTTP error, keeping the homeserver's own error code and text when it sends them."""
    message = f"Matrix request failed with HTTP {exc.code}"
    try:
        body = json.loads(exc.read().decode("utf-8"))
    except OSError, http.client.HTTPException, UnicodeDecodeError, json.JSONDecodeError:
        body = None
    if exc.code == 429:
        # Matrix 1.10 moved the wait to the Retry-After header; older servers send it in the body.
        return f"{message} (rate limited; retry after {_retry_hint(exc, body)})"
    if not isinstance(body, dict):
        return message
    errcode, error = body.get("errcode"), body.get("error")
    if exc.code == 401:
        return f"{message} ({errcode}): the access token is missing, wrong or expired"
    details = ": ".join(str(part) for part in (errcode, error) if part)
    return f"{message}: {details}" if details else message
