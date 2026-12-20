# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""A local HTTP server posing as Jira, and a runner for the `jira-bridge` CLI.

The bridge runs as a subprocess against the server, so the tests cover the real
network path through `jira_bridge.rest.JiraRest`: URL checks, the confirmed-host
token rule, and redirect refusal.
"""

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, override

SRC = Path(__file__).resolve().parent.parent / "src"
TOKEN = "dGVzdDp0b2tlbg=="  # base64 "test:token", sent as-is under Basic


@dataclass
class MockJira:
    url: str = ""
    requests: list[dict[str, Any]] = field(default_factory=list)
    responses: dict[str, tuple[int, Any]] = field(default_factory=dict)
    headers: dict[str, dict[str, str]] = field(default_factory=dict)

    def on(
        self,
        route: str,
        status: int,
        payload: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Answer `"<METHOD> <path>"` with `status` and a JSON `payload`."""
        self.responses[route] = (status, payload)
        if headers:
            self.headers[route] = headers

    def reset(self) -> None:
        self.requests.clear()
        self.responses.clear()
        self.headers.clear()


def _handler(mock: MockJira) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else b""
            entry: dict[str, Any] = {
                "method": self.command,
                "path": self.path,
                "headers": dict(self.headers),
            }
            if body:
                if "application/json" in self.headers.get("Content-Type", ""):
                    entry["body"] = json.loads(body)
                else:
                    entry["body_raw"] = body
            mock.requests.append(entry)
            route = f"{self.command} {self.path.split('?')[0]}"
            status, payload = mock.responses.get(route, (200, {}))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for name, value in mock.headers.get(route, {}).items():
                self.send_header(name, value)
            self.end_headers()
            if status != 204 and payload is not None:
                self.wfile.write(json.dumps(payload).encode())

        do_GET = do_POST = do_PUT = _handle

        @override
        def log_message(self, format: str, *args: Any) -> None:
            pass

    return Handler


def serve() -> Iterator[MockJira]:
    mock = MockJira()
    server = HTTPServer(("127.0.0.1", 0), _handler(mock))
    mock.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield mock
    finally:
        server.shutdown()


def run_bridge(
    url: str,
    args: list[str],
    *,
    home: Path,
    token: str = TOKEN,
    token_host: str = "127.0.0.1",
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `jira-bridge` with a clean environment; `home` keeps the real token file out."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "PYTHONPATH": str(SRC),
        "ISSUE_TRACKER_URL": url,
    }
    if os.name == "nt":
        # Path.home() uses USERPROFILE, and SSL initialization needs SystemRoot.
        env["USERPROFILE"] = str(home)
        env["SystemRoot"] = os.environ["SystemRoot"]
    if token:
        env["JIRA_API_TOKEN"] = token
    if token_host:
        env["JIRA_API_HOST"] = token_host
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, "-m", "jira_bridge.bridge", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
