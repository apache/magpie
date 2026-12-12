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

"""The setup improvised-code guard: imperative phrases, not quotations."""

import importlib.util
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[1] / "check-setup-no-improvised-code.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_setup_no_improvised_code", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()


def test_flags_an_imperative_write() -> None:
    findings = mod.findings_in("step.md", "Write the file yourself when the CLI is missing.\n")
    assert findings and "write the file yourself" in findings[0].lower()


def test_allows_a_prohibition() -> None:
    assert mod.findings_in("step.md", "Never write the file yourself; run the shipped command.\n") == []
    assert mod.findings_in("step.md", "Do not compose a script for this step.\n") == []
    assert mod.findings_in("step.md", "Use the command instead of writing a script.\n") == []


def test_flags_compose_and_hand_write() -> None:
    assert mod.findings_in("step.md", "Compose a script to merge the settings.\n")
    assert mod.findings_in("step.md", "Hand-write the lock file.\n")


def test_a_negator_elsewhere_does_not_exempt_the_imperative() -> None:
    assert mod.findings_in(
        "step.md", "If the harness CLI is not installed, write the file yourself to the same rules.\n"
    )
    assert mod.findings_in("step.md", "Compose a script that does not touch the lock.\n")


def test_a_negator_in_an_earlier_clause_does_not_exempt_the_imperative() -> None:
    assert mod.findings_in("step.md", "If you don't have the CLI, write the file yourself.\n")
    assert mod.findings_in("step.md", "When you must not use the network, compose a script to fetch it.\n")
    assert mod.findings_in("step.md", "If it fails, do not compose a script.\n") == []


def test_an_inline_code_span_is_a_quotation() -> None:
    assert mod.findings_in("step.md", "The old text said `write the file yourself`.\n") == []


def test_a_fenced_block_is_a_quotation() -> None:
    text = "```text\nwrite the file yourself\n```\n"
    assert mod.findings_in("step.md", text) == []


def test_main_returns_one_for_a_finding(tmp_path, capsys) -> None:
    path = tmp_path / "step.md"
    path.write_text("Write the file yourself.\n", encoding="utf-8")
    assert mod.main([str(path)]) == 1
    assert "compose code" in capsys.readouterr().out


def test_main_returns_zero_for_clean_text(tmp_path) -> None:
    path = tmp_path / "step.md"
    path.write_text("Run the shipped command.\n", encoding="utf-8")
    assert mod.main([str(path)]) == 0
