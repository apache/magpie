#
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
"""Gateway identity hooks on real proxy.py request objects."""

from argparse import Namespace
from pathlib import Path
from unittest.mock import Mock

import pytest
from proxy.http.exception import HttpRequestRejected
from proxy.http.parser import HttpParser, httpParserTypes

from egress_gateway import agent_identity as identity
from egress_gateway.allowlist import EgressAllowlistPlugin

REPLY = {"ok": True, "principal_id": "person-1", "instance_id": "agent-1"}


def test_client_matches_vetted_ops():
    source = Path(__file__).resolve().parents[2] / "vetted-ops/src/vetted_ops/agent_identity.py"
    if source.is_file():
        assert source.read_bytes() == Path(identity.__file__).read_bytes()


def request(target=b"GET http://127.0.0.1:9123/path", host=b"127.0.0.1:9123"):
    parsed = HttpParser(httpParserTypes.REQUEST_PARSER)
    parsed.parse(memoryview(target + b" HTTP/1.1\r\nHost: " + host + b"\r\nX-Magpie-Instance: spoof\r\n\r\n"))
    return parsed


@pytest.fixture
def plugin(monkeypatch):
    monkeypatch.setenv(identity.INSTANCE, "agent-1")
    monkeypatch.delenv("EGRESS_ALLOW_EXTRA", raising=False)
    return EgressAllowlistPlugin("test", Namespace(), Mock(), Mock())


def test_no_adapter_leaves_requests_alone(monkeypatch, plugin):
    monkeypatch.delenv(identity.INSTANCE)
    monkeypatch.setattr(identity, "_endpoint", lambda: pytest.fail("unexpected adapter"))
    req = request()
    plugin.handle_client_request(plugin.before_upstream_connection(req))
    assert req.header(b"X-Magpie-Instance") == b"spoof"


def test_denied_host_never_reaches_adapter(monkeypatch, plugin):
    monkeypatch.setattr(identity, "_endpoint", lambda: pytest.fail("unexpected adapter"))
    with pytest.raises(HttpRequestRejected):
        plugin.before_upstream_connection(request(b"CONNECT forbidden.invalid:443"))


def test_secure_tunnel_only_binds_host_and_port(monkeypatch, plugin):
    calls = []
    monkeypatch.setattr(identity, "_exchange", lambda **kw: calls.append(kw) or REPLY)
    req = request(b"CONNECT api.github.com:443")
    plugin.handle_client_request(plugin.before_upstream_connection(req))
    assert calls == [
        {
            "event": "egress",
            "operation": "connect",
            "instance_id": "agent-1",
            "audience": "connect://api.github.com:443",
        }
    ]
    assert not req.has_header(b"X-Magpie-Principal")
    assert not req.has_header(b"X-Magpie-Instance")


def test_only_an_explicit_local_relay_gets_headers(monkeypatch, plugin):
    monkeypatch.setattr(identity, "_exchange", lambda **kw: dict(REPLY, relay="http://127.0.0.1:9123"))
    req = request()
    req.add_header(b"X-Magpie-Identity", b"spoof")
    plugin.handle_client_request(plugin.before_upstream_connection(req))
    assert not req.has_header(b"X-Magpie-Identity")
    assert req.header(b"X-Magpie-Instance") == b"agent-1"
    assert req.header(b"X-Magpie-Principal") == b"person-1"
    with pytest.raises(HttpRequestRejected):
        plugin.handle_client_request(request(host=b"another.example"))
    with pytest.raises(HttpRequestRejected):
        plugin.handle_client_request(request(b"GET http://another.example:9123/path"))


@pytest.mark.parametrize(
    ("target", "fields"),
    [
        (b"GET http://127.0.0.1:9123/a", {"relay": "http://127.0.0.1:9124"}),
        (b"GET http://api.github.com:80/a", {"relay": "http://api.github.com:80"}),
        (b"CONNECT api.github.com:443", {"relay": "connect://api.github.com:443"}),
        (b"CONNECT api.github.com:443", {"credential": "never"}),
    ],
)
def test_reject_unsafe_gateway_delivery(monkeypatch, plugin, target, fields):
    monkeypatch.setattr(identity, "_exchange", lambda **kw: REPLY | fields)
    with pytest.raises(HttpRequestRejected):
        plugin.before_upstream_connection(request(target))
