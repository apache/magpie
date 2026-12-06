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

"""Gerrit REST transport for the change-request adapter."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, override

DEFAULT_TIMEOUT_SECONDS = 30
XSSI_PREFIX = ")]}'"


class GerritError(Exception):
    """Raised when a Gerrit request fails."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class GerritConfig:
    """Connection settings for one Gerrit host."""

    base_url: str
    timeout: int = DEFAULT_TIMEOUT_SECONDS


def validate_base_url(url: str) -> None:
    """Reject non-HTTPS hosts, except localhost for local development."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return
    raise GerritError(f"Insecure base URL scheme '{parsed.scheme}': HTTPS is required")


def load_config(base_url: str | None = None) -> GerritConfig:
    """Build a config from ``--base`` or ``GERRIT_BASE_URL``."""
    resolved = (base_url or os.environ.get("GERRIT_BASE_URL", "")).strip()
    if not resolved:
        raise GerritError("No Gerrit host configured: pass --base or set GERRIT_BASE_URL")
    validate_base_url(resolved)
    return GerritConfig(base_url=resolved.rstrip("/"))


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
        original = urllib.parse.urlparse(req.full_url)
        destination_url = urllib.parse.urljoin(req.full_url, newurl)
        destination = urllib.parse.urlparse(destination_url)
        if original.scheme == "https" and destination.scheme != "https":
            raise GerritError("Redirect blocked: HTTPS-to-HTTP downgrade is forbidden")
        if (original.scheme, original.hostname, original.port) != (
            destination.scheme,
            destination.hostname,
            destination.port,
        ):
            raise GerritError("Redirect blocked: cross-origin redirect is forbidden")
        return super().redirect_request(req, fp, code, msg, headers, destination_url)


class GerritClient:
    """Minimal anonymous-read Gerrit REST client."""

    def __init__(self, config: GerritConfig) -> None:
        self.config = config
        self._opener = urllib.request.build_opener(_SafeRedirectHandler)

    def _url(self, path: str, params: dict[str, Any] | None = None) -> str:
        url = f"{self.config.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params, doseq=True)}"
        return url

    def _open(self, url: str, accept: str) -> Any:
        request = urllib.request.Request(url, headers={"Accept": accept})
        try:
            return self._opener.open(request, timeout=self.config.timeout)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise GerritError(f"HTTP {exc.code} for {url}: {detail}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise GerritError(f"connection failed for {url}: {exc.reason}") from exc

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Fetch a JSON document, stripping Gerrit's XSSI guard prefix."""
        with self._open(self._url(path, params), "application/json") as response:
            body = response.read().decode("utf-8", "replace")
        if body.startswith(XSSI_PREFIX):
            body = body[len(XSSI_PREFIX) :].lstrip("\r\n")
        return json.loads(body) if body.strip() else None

    def get_text(self, path: str, params: dict[str, Any] | None = None) -> str:
        """Fetch a plain-text document."""
        with self._open(self._url(path, params), "text/plain") as response:
            return response.read().decode("utf-8", "replace")
