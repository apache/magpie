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
"""Tests for ``add-license-headers.py``: Markdown and YAML stamping."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[1] / "add-license-headers.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("add_license_headers", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mod = _load()

YAML_HEADER = "# SPDX-License-Identifier: Apache-2.0\n# https://www.apache.org/licenses/LICENSE-2.0\n"


def test_plain_markdown_gets_html_comment(tmp_path: Path) -> None:
    f = tmp_path / "doc.md"
    f.write_text("# Title\n", encoding="utf-8")
    assert mod.stamp(f)
    assert f.read_text(encoding="utf-8").startswith("<!-- SPDX-License-Identifier: Apache-2.0\n")


def test_markdown_front_matter_keeps_first_line(tmp_path: Path) -> None:
    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: demo\n---\nbody\n", encoding="utf-8")
    assert mod.stamp(f)
    assert f.read_text(encoding="utf-8").startswith("---\n" + YAML_HEADER + "name: demo\n")


def test_yaml_gets_comment_header_first(tmp_path: Path) -> None:
    f = tmp_path / "actions.yml"
    f.write_text("owner/action:\n  '*':\n    keep: true\n", encoding="utf-8")
    assert mod.stamp(f)
    assert f.read_text(encoding="utf-8") == YAML_HEADER + "owner/action:\n  '*':\n    keep: true\n"


def test_yaml_document_marker_stays_after_header(tmp_path: Path) -> None:
    f = tmp_path / "config.yaml"
    f.write_text("---\nkey: value\n", encoding="utf-8")
    assert mod.stamp(f)
    assert f.read_text(encoding="utf-8") == YAML_HEADER + "---\nkey: value\n"


def test_already_stamped_yaml_untouched(tmp_path: Path) -> None:
    f = tmp_path / "workflow.yml"
    original = "# Licensed to the Apache Software Foundation (ASF) under one\n# SPDX-License-Identifier: Apache-2.0\non: push\n"
    f.write_text(original, encoding="utf-8")
    assert not mod.stamp(f)
    assert f.read_text(encoding="utf-8") == original


def test_asf_header_without_spdx_untouched(tmp_path: Path) -> None:
    f = tmp_path / "workflow.yml"
    original = "# Licensed to the Apache Software Foundation (ASF) under one\non: push\n"
    f.write_text(original, encoding="utf-8")
    assert not mod.stamp(f)


def test_main_stamps_yaml_arguments_and_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.yaml").write_text("k: v\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("plain\n", encoding="utf-8")
    assert mod.main(["add-license-headers.py", "a.yaml", "b.txt"]) == 1
    assert (tmp_path / "a.yaml").read_text(encoding="utf-8").startswith(YAML_HEADER)
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "plain\n"
