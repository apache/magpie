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

import pytest

from magpie_gerrit import cli


def test_main_requires_base(monkeypatch, capsys):
    monkeypatch.delenv("GERRIT_BASE_URL", raising=False)
    assert cli.main(["change", "list"]) == 1
    assert "No Gerrit host configured" in capsys.readouterr().err


def test_main_list_prints_json(monkeypatch, capsys):
    monkeypatch.setattr(cli, "list_open", lambda client, **kwargs: [{"id": "1"}])
    assert cli.main(["--base", "https://gerrit.example.com", "change", "list"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": "1"}]


def test_main_rejects_bad_limit():
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--base", "https://gerrit.example.com", "change", "list", "--limit", "0"])
    assert excinfo.value.code == 2
