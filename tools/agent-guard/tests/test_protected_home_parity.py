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
"""Every shipped harness profile keeps the shared protected home paths from the agent.

``agent_guard.protected_home`` is the one list. The Junie guard reads it; the
profiles that must stay literal (JSON settings, a shell script's inline check,
documentation) are compared with it here, so a path added to the list fails this
test until every profile carries it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agent_guard.harnesses import junie
from agent_guard.protected_home import PROTECTED_HOME_DIRS, PROTECTED_HOME_FILES

REPO_ROOT = Path(__file__).resolve().parents[3]
PATHS = [*PROTECTED_HOME_DIRS, *PROTECTED_HOME_FILES]


def _claude_read_rule(path: str) -> str:
    return f"Read(~/{path}/**)" if path in PROTECTED_HOME_DIRS else f"Read(~/{path})"


def test_the_list_has_no_duplicates() -> None:
    assert len(PATHS) == len(set(PATHS))


@pytest.mark.parametrize("path", PATHS)
def test_the_junie_guard_refuses_it(path: str) -> None:
    assert path in junie._JUNIE_SENSITIVE_HOME_DIRS or path in junie._JUNIE_SENSITIVE_HOME_FILES


@pytest.mark.parametrize("path", PATHS)
def test_junie_iso_requires_it(path: str) -> None:
    script = (REPO_ROOT / "tools/agent-isolation/agent-iso.sh").read_text()
    block = script.split("required_reads = [", 1)[1].split("required_writes", 1)[0]
    assert f'"{path}",' in block


@pytest.mark.parametrize("path", PATHS)
def test_the_junie_sandbox_example_denies_it(path: str) -> None:
    doc = (REPO_ROOT / "docs/adapters/harnesses/junie.md").read_text()
    lines = [line for line in doc.splitlines() if line.endswith("in `filesystem.denyRead`.")]
    assert any(f"`~/{path}`" in line for line in lines)


@pytest.mark.parametrize("path", PATHS)
def test_grok_iso_requires_it(path: str) -> None:
    script = (REPO_ROOT / "tools/agent-isolation/agent-iso.sh").read_text()
    block = script.split("required_deny = [", 1)[1].split("]", 1)[0]
    assert f'"{path}",' in block


@pytest.mark.parametrize("path", PATHS)
def test_the_grok_sandbox_example_denies_it(path: str) -> None:
    doc = (REPO_ROOT / "docs/adapters/harnesses/grok.md").read_text()
    lines = [line for line in doc.splitlines() if line.endswith("in `deny`.")]
    assert any(f"`~/{path}`" in line for line in lines)
    assert f'"~/{path}",' in doc


@pytest.mark.parametrize("path", PATHS)
def test_antigravity_denies_it(path: str) -> None:
    settings = json.loads((REPO_ROOT / "tools/agent-isolation/antigravity/settings.json").read_text())
    assert f"read_file(~/{path})" in settings["permissions"]["deny"]


@pytest.mark.parametrize("path", PATHS)
def test_the_claude_code_baseline_denies_it(path: str) -> None:
    # Pi and Goose build their read denies from these Claude Code settings.
    expected = json.loads((REPO_ROOT / "tools/sandbox-lint/expected.json").read_text())
    assert _claude_read_rule(path) in expected["permissions"]["deny"]


@pytest.mark.parametrize("path", PATHS)
def test_sandbox_lint_requires_it(path: str) -> None:
    source = (REPO_ROOT / "tools/sandbox-lint/src/sandbox_lint/__init__.py").read_text()
    block = source.split("REQUIRED_PERMISSIONS_DENY = {", 1)[1].split("\n}\n", 1)[0]
    assert f'"{_claude_read_rule(path)}"' in block


@pytest.mark.parametrize("path", PATHS)
def test_the_documented_claude_settings_deny_it(path: str) -> None:
    doc = (REPO_ROOT / "docs/setup/secure-agent-setup.md").read_text()
    assert re.search(re.escape(f'"{_claude_read_rule(path)}"'), doc)
