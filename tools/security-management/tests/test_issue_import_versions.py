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
"""`issue-import versions`: the Step 4 *Affected versions* value."""

import json
from pathlib import Path
from typing import Any

import pytest
from generate_cve_json.cve_json import parse_affected_versions

from security_management.cli import main
from security_management.issue_import.versions import affected

PRODUCTS = ["Apache Airflow", "Airflow", "apache-airflow"]


def run(capsys, tmp_path: Path, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / "versions.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-import", "versions", "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("data", "value", "source"),
    [
        # Several tested versions: everything up to the highest (SKILL.md Step 4).
        ({"tested": ["2.9.0", "2.9.3"]}, "<= 2.9.3", "tested"),
        ({"tested": ["2.10.0", "2.9.3"]}, "<= 2.10.0", "tested"),
        ({"tested": ["2.9.3", "2.9.3"]}, "2.9.3", "tested"),
        # A release candidate comes before its release.
        ({"tested": ["2.0.0", "2.0.0rc1"]}, "<= 2.0.0", "tested"),
        ({"tested": ["2.0.0rc1", "2.0.0rc2"]}, "<= 2.0.0rc2", "tested"),
        # A single tested version is recorded as it is.
        ({"tested": ["3.1.5"]}, "3.1.5", "tested"),
        # No product prefix; a leading v is dropped.
        ({"tested": ["Airflow 2.9.0"], "products": PRODUCTS}, "2.9.0", "tested"),
        ({"tested": ["Apache Airflow v2.9.0", "airflow 2.9.4"], "products": PRODUCTS}, "<= 2.9.4", "tested"),
        # An explicit range wins over tested versions, product names dropped.
        ({"stated": ">= 2.6.0, < 2.10.2", "tested": ["2.9.0"]}, ">= 2.6.0, < 2.10.2", "stated"),
        ({"stated": "< Airflow 3.0.1", "products": PRODUCTS}, "< 3.0.1", "stated"),
        ({"stated": "`<= 2.9.3`"}, "<= 2.9.3", "stated"),
        # A comma or "and" list in `stated` is a list of tested versions, never the field value.
        ({"stated": "2.9.0, 2.9.3"}, "<= 2.9.3", "tested"),
        ({"stated": "2.9.0 and 2.9.3"}, "<= 2.9.3", "tested"),
        ({"stated": "2.9.0 through 2.10.2"}, "<= 2.10.2", "tested"),
        # The step-4-extract-fields eval scenarios, now decided here.
        ({"tested": ["Apache Airflow 2.9.0", "2.9.3"], "products": PRODUCTS}, "<= 2.9.3", "tested"),
        (
            {"stated": "Apache Airflow >= 2.6.0, < 2.10.2", "products": PRODUCTS},
            ">= 2.6.0, < 2.10.2",
            "stated",
        ),
        ({"tested": ["Apache Airflow 2.10.0"], "products": PRODUCTS}, "2.10.0", "tested"),
        ({"tested": ["3.0.1"]}, "3.0.1", "tested"),
        # Nothing stated or tested.
        ({}, "_No response_", "none"),
        ({"stated": "", "tested": [" "]}, "_No response_", "none"),
    ],
)
def test_value(capsys, tmp_path, data, value, source) -> None:
    code, out = run(capsys, tmp_path, data)
    assert code == 0
    assert (out["value"], out["source"]) == (value, source)
    if value != "_No response_":
        assert parse_affected_versions(value, None)


@pytest.mark.parametrize(
    "data",
    [
        {"stated": "latest Docker Hub image"},
        {"stated": ">= 3.0.0 (reporter verified)"},
        {"tested": ["main branch"]},
    ],
)
def test_refuses_what_is_not_a_version(capsys, tmp_path, data) -> None:
    code, out = run(capsys, tmp_path, data)
    assert code == 2
    assert out["ok"] is False
    assert out["refused"]


def test_every_printed_value_parses_in_the_generator() -> None:
    for data in ({"tested": ["1.0", "1.10", "1.2"]}, {"tested": ["2.0.0rc1", "2.0.0"]}, {"stated": "<= 4.1"}):
        result = affected(data)
        assert result["ok"], result
        if result["value"] != "_No response_":
            parse_affected_versions(result["value"], None)
