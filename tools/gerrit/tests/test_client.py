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

import io
import urllib.error
from email.message import Message
from unittest import mock

import pytest

from magpie_gerrit.client import (
    GerritClient,
    GerritConfig,
    GerritError,
    _SafeRedirectHandler,
    load_config,
    validate_base_url,
)

from .conftest import MockResponse


def test_load_config_from_env(monkeypatch):
    monkeypatch.setenv("GERRIT_BASE_URL", "https://gerrit.example.com/")
    assert load_config().base_url == "https://gerrit.example.com"


def test_load_config_explicit_wins(monkeypatch):
    monkeypatch.setenv("GERRIT_BASE_URL", "https://env.example.com")
    assert load_config("https://flag.example.com").base_url == "https://flag.example.com"


def test_load_config_missing(monkeypatch):
    monkeypatch.delenv("GERRIT_BASE_URL", raising=False)
    with pytest.raises(GerritError):
        load_config()


def test_validate_base_url_accepts_https_and_localhost():
    validate_base_url("https://gerrit.example.com")
    validate_base_url("http://localhost:8080")


def test_validate_base_url_rejects_plain_http():
    with pytest.raises(GerritError):
        validate_base_url("http://gerrit.example.com")


def test_get_json_strips_xssi(opener):
    opener.open.return_value = MockResponse(')]}\'\n[{"_number": 1}]')
    client = GerritClient(GerritConfig("https://gerrit.example.com"))
    assert client.get_json("/changes/") == [{"_number": 1}]


def test_get_json_empty_body_returns_none(opener):
    opener.open.return_value = MockResponse(")]}'\n")
    client = GerritClient(GerritConfig("https://gerrit.example.com"))
    assert client.get_json("/changes/") is None


def test_http_error_carries_status(opener):
    opener.open.side_effect = urllib.error.HTTPError(
        "https://gerrit.example.com/changes/1",
        404,
        "Not Found",
        Message(),
        io.BytesIO(b"missing"),
    )
    client = GerritClient(GerritConfig("https://gerrit.example.com"))
    with pytest.raises(GerritError) as excinfo:
        client.get_json("/changes/1")
    assert excinfo.value.status == 404


def test_redirect_blocks_https_to_http_downgrade():
    handler = _SafeRedirectHandler()
    request = mock.Mock(full_url="https://gerrit.example.com/c/1")
    with pytest.raises(GerritError):
        handler.redirect_request(request, None, 302, "", {}, "http://gerrit.example.com/c/1")


def test_redirect_blocks_cross_origin():
    handler = _SafeRedirectHandler()
    request = mock.Mock(full_url="https://gerrit.example.com/c/1")
    with pytest.raises(GerritError):
        handler.redirect_request(request, None, 302, "", {}, "https://evil.example.net/c/1")
