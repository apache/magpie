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
"""Lifecycle and dispatch through a local fixture. No credentials or external services."""

import argparse
import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.request import HTTPRedirectHandler, Request

import pytest

from vetted_ops import agent_identity as identity
from vetted_ops import cli, identity_cli, identity_http, ops

AUDIENCE = "https://internal.example:443"
OP = "osv-get-vuln"
REPLY = {"ok": True, "principal_id": "person-1", "instance_id": "session-1"}
CREDENTIAL = {"token": "fixture.assertion", "audience": AUDIENCE, "operation": OP, "expires_at": 1100}


@pytest.fixture(autouse=True)
def no_context(monkeypatch):
    monkeypatch.delenv(identity.INSTANCE, raising=False)


def test_default_and_dry_run_do_not_contact_an_adapter(monkeypatch):
    monkeypatch.setattr(identity, "_endpoint", lambda: pytest.fail("contacted adapter"))
    assert identity.bind("dispatch", "list-ops") is None
    monkeypatch.setenv(identity.INSTANCE, "session-1")
    args = argparse.Namespace(dry_run=True, save=None)
    assert cli._dispatch(ops.resolve(OP), {"url": "https://internal.example"}, {}, None, args, Mock()) == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Unix-domain adapter")
def test_register_and_link_instances(monkeypatch, capsys):
    import pwd

    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=tmp))
        monkeypatch.setenv("HOME", "/ignored")
        root = Path(tmp) / ".config/apache-magpie/agent-identity"
        root.mkdir(mode=0o700, parents=True)
        with socket.socket(socket.AF_UNIX) as server, ThreadPoolExecutor(1) as pool:
            server.bind(str(root / "adapter.sock"))
            server.listen()
            server.settimeout(3)

            def answer(reply):
                conn, _ = server.accept()
                with conn, conn.makefile("rb") as stream:
                    request = json.loads(stream.readline())
                    conn.sendall(json.dumps(reply).encode() + b"\n")
                    return request

            parent = None
            for kind, instance in (("session", "root"), ("subagent", "child"), ("worktree", "leaf")):
                result = pool.submit(answer, dict(REPLY, parent_id=parent, instance_id=instance))
                assert identity_cli.main([kind]) == 0
                assert capsys.readouterr().out == instance + "\n"
                assert result.result() == {"version": 1, "event": kind, "parent_id": parent}
                monkeypatch.setenv(identity.INSTANCE, instance)
                parent = instance
            result = pool.submit(answer, {"ok": False, "error": "private detail"})
            assert identity_cli.main(["session"]) != 0
            assert "private detail" not in capsys.readouterr().err
            result.result()
            root.chmod(0o755)
            with pytest.raises(identity.IdentityError):
                identity.issue("session")


@pytest.mark.parametrize("parent", [None, "", "a/b", "fake\n"])
def test_child_needs_parent(monkeypatch, parent):
    if parent is not None:
        monkeypatch.setenv(identity.INSTANCE, parent)
    monkeypatch.setattr(identity, "_endpoint", lambda: pytest.fail("contacted adapter"))
    with pytest.raises(identity.IdentityError):
        identity.issue("subagent")


@pytest.mark.parametrize(
    "fields", [{"parent_id": "wrong"}, {"instance_id": "root"}, {"credential": CREDENTIAL}]
)
def test_child_cannot_change_parent_reuse_id_or_receive_credentials(monkeypatch, fields):
    monkeypatch.setenv(identity.INSTANCE, "root")
    monkeypatch.setattr(identity, "_exchange", lambda **kw: {**REPLY, "parent_id": "root", **fields})
    with pytest.raises(identity.IdentityError):
        identity.issue("worktree")


def test_dispatch_sends_only_operation_and_instance(monkeypatch):
    monkeypatch.setenv(identity.INSTANCE, REPLY["instance_id"])
    events = []
    monkeypatch.setattr(identity, "_exchange", lambda **kw: events.append(kw) or REPLY)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b""))
    op = ops.Op(name="example", params=(), build=lambda: [])
    args = argparse.Namespace(dry_run=False, save=None)
    assert cli._dispatch(op, ["gh", "private"], {}, b"private", args, Mock()) == 0
    assert events == [
        {"event": "dispatch", "operation": "example", "instance_id": "session-1", "audience": None}
    ]


def test_identity_refusal_prevents_dispatch(monkeypatch, capsys):
    monkeypatch.setenv(identity.INSTANCE, "other")
    monkeypatch.setattr(identity, "_exchange", lambda **kw: REPLY)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **kw: pytest.fail("dispatched"))
    args = argparse.Namespace(dry_run=False, save=None)
    op = ops.Op(name="example", params=(), build=lambda: [])
    assert cli._dispatch(op, ["gh"], {}, None, args, Mock()) == cli.EXIT_POLICY
    assert "other" not in capsys.readouterr().err


def test_credential_only_reaches_the_original_https_request(monkeypatch, capsys):
    monkeypatch.setenv(identity.INSTANCE, "session-1")
    monkeypatch.setattr(identity_http.time, "time", lambda: 1000)
    events = []
    monkeypatch.setattr(
        identity, "_exchange", lambda **kw: events.append(kw) or dict(REPLY, credential=CREDENTIAL)
    )

    def open_request(req, timeout):
        assert req.get_header("X-magpie-identity") == "fixture.assertion"
        assert req.get_header("Authorization") == "existing"
        redirected = HTTPRedirectHandler().redirect_request(
            req, Mock(), 302, "", Mock(), "https://another.example/"
        )
        assert redirected is not None
        assert not redirected.has_header("X-magpie-identity")
        return BytesIO(b"ok")

    monkeypatch.setattr(cli.urllib.request, "urlopen", open_request)
    args = argparse.Namespace(dry_run=False, save=None)
    desc = {"url": "https://internal.example/path?private", "headers": {"Authorization": "existing"}}
    assert cli._dispatch(ops.resolve(OP), desc, {}, None, args, Mock()) == 0
    assert events == [
        {"event": "dispatch", "operation": OP, "audience": AUDIENCE, "instance_id": "session-1"}
    ]
    assert capsys.readouterr().out == "ok"
    assert "fixture.assertion" not in repr(desc) + repr(os.environ)


@pytest.mark.parametrize(
    "bad",
    [
        {"audience": "https://other.example:443"},
        {"operation": "another"},
        {"expires_at": 1000},
        {"expires_at": 1301},
        {"token": "bad\r\nheader"},
        {"token": ""},
    ],
)
def test_refuse_unscoped_or_expired_credentials(monkeypatch, bad):
    monkeypatch.setenv(identity.INSTANCE, "session-1")
    monkeypatch.setattr(identity_http.time, "time", lambda: 1000)
    monkeypatch.setattr(identity, "_exchange", lambda **kw: dict(REPLY, credential=CREDENTIAL | bad))
    req = Request(AUDIENCE)
    with pytest.raises(identity.IdentityError):
        identity_http.attach(req, OP)
    assert not req.has_header("X-magpie-identity")


@pytest.mark.parametrize(
    "url", ["https://person@internal.example", "https://internal.example:0", "http://internal.example"]
)
def test_refuse_ambiguous_audience_before_contacting_adapter(monkeypatch, url):
    monkeypatch.setenv(identity.INSTANCE, "session-1")
    monkeypatch.setattr(identity, "_endpoint", lambda: pytest.fail("contacted adapter"))
    with pytest.raises(identity.IdentityError):
        identity_http.attach(Request(url), OP)


@pytest.mark.parametrize("error", ["http", "url", "timeout", None])
def test_echoed_assertion_is_not_returned_to_the_agent(monkeypatch, capsys, error):
    monkeypatch.setenv(identity.INSTANCE, "session-1")
    monkeypatch.setattr(identity_http.time, "time", lambda: 1000)
    monkeypatch.setattr(identity, "_exchange", lambda **kw: dict(REPLY, credential=CREDENTIAL))

    def echo(req, timeout):
        token = req.get_header("X-magpie-identity")
        if error == "url":
            raise cli.urllib.error.URLError(token)
        if error == "timeout":
            raise TimeoutError(token)
        if error == "http":
            raise cli.urllib.error.HTTPError(req.full_url, 401, token, Mock(), BytesIO())
        return BytesIO(token.encode())

    monkeypatch.setattr(cli.urllib.request, "urlopen", echo)
    sink = bytearray()
    assert cli._run_http({"url": AUDIENCE}, operation=OP, body=None, sink=sink) == cli.EXIT_COMMAND
    assert not sink
    assert "fixture.assertion" not in str(capsys.readouterr())
