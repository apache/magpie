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
import urllib.request
from typing import Any
from unittest import mock

import pytest


class MockResponse:
    """Minimal stand-in for the object ``urllib`` returns from ``open``."""

    def __init__(self, body: str, status: int = 200) -> None:
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> MockResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


@pytest.fixture
def opener(monkeypatch):
    """Patch ``build_opener`` so every client talks to a mock."""
    fake = mock.MagicMock()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args, **kwargs: fake)
    return fake


def gerrit_json(payload: Any) -> str:
    """Render a payload as Gerrit does: JSON behind the XSSI guard."""
    return ")]}'\n" + json.dumps(payload)
