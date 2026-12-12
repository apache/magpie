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
"""Which licence rules apply, and how a development-only package is weighed."""

from pathlib import Path
from typing import Any

import pytest

from pr_management.code_review import licence_policy, lockdiff

from .test_lockdiff import OPENED, npm

CUSTOM = """# Review criteria

## Dependency licence policy

| Key | Value |
|---|---|
| `policy` | `custom` |
| `allowed` | `MIT`, `BSD`, `Apache-2.0`, `ISC` |
| `restricted` | `MPL` |
| `prohibited` | `GPL`, `AGPL`, `SSPL` |
| `dev_dependencies` | `relaxed` |
| `reference` | <https://example.org/licensing> |

## Something else
"""


def run(lockfiles: dict[str, tuple[str, str]], policy: licence_policy.LicencePolicy) -> dict[str, Any]:
    return lockdiff.assess(
        lockfiles, title="Bump lodash from 4.17.20 to 4.17.21", body="", opened=OPENED, policy=policy
    )


def severities(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [(f["package"], f["severity"]) for f in result["findings"]]


def gpl_pair(**extra: Any) -> tuple[str, str]:
    old = npm(("lodash", "4.17.20", {}))
    new = npm(("lodash", "4.17.21", {}), ("helper", "1.0.0", {"license": "GPL-3.0-only", **extra}))
    return old, new


# --- resolution ----------------------------------------------------------------------------


def write(root: Path, name: str, text: str) -> None:
    (root / ".apache-magpie-overrides").mkdir(exist_ok=True)
    (root / ".apache-magpie-overrides" / name).write_text(text, encoding="utf-8")


def test_nothing_configured_means_no_policy(tmp_path: Path) -> None:
    policy = licence_policy.resolve(tmp_path, None)
    assert not policy.known and policy.name == "none"


def test_asf_organization_brings_the_asf_policy(tmp_path: Path) -> None:
    write(tmp_path, "project.md", "| Key | Value |\n|---|---|\n| `organization` | `ASF` |\n")
    policy = licence_policy.resolve(tmp_path, None)
    assert policy.name == "asf" and policy.dev_relaxed and "organization" in policy.source


def test_configured_policy_wins_over_the_organization(tmp_path: Path) -> None:
    write(tmp_path, "project.md", "| Key | Value |\n|---|---|\n| `organization` | `ASF` |\n")
    write(tmp_path, licence_policy.CRITERIA_FILE, CUSTOM)
    policy = licence_policy.resolve(tmp_path, None)
    assert policy.name == "custom"
    assert policy.prohibited == ("GPL", "AGPL", "SSPL") and policy.restricted == ("MPL",)
    assert policy.reference == "https://example.org/licensing"
    assert policy.classify("SSPL-1.0") == "prohibited" and policy.classify("EPL-2.0") is None


def test_unfilled_template_row_is_not_a_policy(tmp_path: Path) -> None:
    write(
        tmp_path, licence_policy.CRITERIA_FILE, "## Dependency licence policy\n\n| `policy` | TODO: `asf` |\n"
    )
    assert licence_policy.resolve(tmp_path, None).name == "none"


def test_session_answer_overrides_everything(tmp_path: Path) -> None:
    write(tmp_path, licence_policy.CRITERIA_FILE, CUSTOM)
    answer = tmp_path / "answer.md"
    answer.write_text("| `policy` | `asf` |\n| `dev_dependencies` | `same` |\n", encoding="utf-8")
    policy = licence_policy.resolve(tmp_path, None, str(answer))
    assert policy.name == "asf" and not policy.dev_relaxed
    assert licence_policy.resolve(tmp_path, None, "none").name == "none"


def test_answer_without_a_policy_row_is_refused(tmp_path: Path) -> None:
    answer = tmp_path / "answer.md"
    answer.write_text("nothing here\n", encoding="utf-8")
    with pytest.raises(ValueError):
        licence_policy.resolve(tmp_path, None, str(answer))


# --- judging under a policy ---------------------------------------------------------------


def test_no_policy_lists_licences_and_judges_none() -> None:
    result = run({"package-lock.json": gpl_pair()}, licence_policy.NONE)
    assert severities(result) == [] and result["ask_licence_policy"]
    assert {
        "package": "helper",
        "version": "1.0.0",
        "licence": "GPL-3.0-only",
        "class": None,
        "dev_only": False,
    } in (result["licences"])


def test_custom_policy_uses_its_own_lists() -> None:
    policy = licence_policy.parse(CUSTOM, "test")
    assert policy is not None
    assert ("helper", "blocking") in severities(run({"package-lock.json": gpl_pair()}, policy))
    old = npm(("lodash", "4.17.20", {}))
    new = npm(("lodash", "4.17.21", {}), ("helper", "1.0.0", {"license": "EPL-2.0"}))
    result = run({"package-lock.json": (old, new)}, policy)
    assert any("not listed by the licence policy" in f["reason"] for f in result["findings"])
    assert any("example.org/licensing" in f["reason"] for f in result["findings"])


# --- development-only packages ------------------------------------------------------------


def test_npm_dev_package_under_relaxed_policy_is_minor() -> None:
    result = run({"package-lock.json": gpl_pair(dev=True)}, licence_policy.ASF)
    assert severities(result) == [("helper", "minor")]
    assert "confirm no release artefact bundles it" in result["findings"][0]["reason"]
    assert result["changes"][-1]["dev_only"] or any(c["dev_only"] for c in result["changes"])


def test_npm_dev_restricted_licence_raises_nothing_under_relaxed_policy() -> None:
    old = npm(("lodash", "4.17.20", {}))
    new = npm(("lodash", "4.17.21", {}), ("helper", "1.0.0", {"license": "MPL-2.0", "dev": True}))
    assert severities(run({"package-lock.json": (old, new)}, licence_policy.ASF)) == []


def test_npm_dev_package_next_to_a_bundler_gets_no_relief() -> None:
    old = npm(("lodash", "4.17.20", {}), ("vite", "7.0.0", {"dev": True}))
    new = npm(
        ("lodash", "4.17.21", {}),
        ("vite", "7.0.0", {"dev": True}),
        ("helper", "1.0.0", {"license": "GPL-3.0-only", "dev": True}),
    )
    result = run({"package-lock.json": (old, new)}, licence_policy.ASF)
    assert severities(result) == [("helper", "blocking")]
    assert "vite in the lockfile can bundle dev packages" in result["findings"][0]["reason"]
    assert [c["bundler"] for c in result["changes"] if c["package"] == "helper"] == ["vite"]


def test_dev_package_stays_blocking_when_the_policy_says_same() -> None:
    strict = licence_policy.parse("| `policy` | `asf` |\n| `dev_dependencies` | `same` |\n", "test")
    assert strict is not None
    assert severities(run({"package-lock.json": gpl_pair(dev=True)}, strict)) == [("helper", "blocking")]


UV_ROOT = """version = 1

[[package]]
name = "app"
version = "0.1.0"
source = { virtual = "." }
dependencies = [{ name = "requests" }]

[package.dev-dependencies]
dev = [{ name = "pytest" }]

[[package]]
name = "requests"
version = "2.32.4"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "urllib3" }]

[[package]]
name = "urllib3"
version = "2.2.3"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "pytest"
version = "8.4.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "pluggy" }]

[[package]]
name = "pluggy"
version = "1.6.0"
source = { registry = "https://pypi.org/simple" }
"""


def test_uv_dev_scope_follows_dependency_groups() -> None:
    pkgs = lockdiff.parse_uv(UV_ROOT)
    dev = {name for (name, _), p in pkgs.items() if p.dev}
    assert dev == {"pytest", "pluggy"}


def test_uv_package_reached_from_runtime_and_dev_is_runtime() -> None:
    both = UV_ROOT.replace(
        'dependencies = [{ name = "urllib3" }]', 'dependencies = [{ name = "urllib3" }, { name = "pluggy" }]'
    )
    pkgs = lockdiff.parse_uv(both)
    assert not pkgs[("pluggy", "1.6.0")].dev and pkgs[("pytest", "8.4.0")].dev


def test_workspace_member_used_only_as_a_dev_group_is_no_root() -> None:
    tooling = UV_ROOT.replace('dev = [{ name = "pytest" }]', 'dev = [{ name = "tooling" }]') + (
        """
[[package]]
name = "tooling"
version = "0.0.0"
source = { editable = "tools/dev" }
dependencies = [{ name = "pytest" }]
"""
    )
    pkgs = lockdiff.parse_uv(tooling)
    assert pkgs[("pytest", "8.4.0")].dev and pkgs[("pluggy", "1.6.0")].dev
    assert not pkgs[("requests", "2.32.4")].dev and not pkgs[("tooling", "0.0.0")].dev
