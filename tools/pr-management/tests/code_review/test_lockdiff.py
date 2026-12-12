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
"""A dependency update's changeset, licences and supply-chain flags."""

import datetime as dt
import json
from typing import Any

import pytest

from pr_management import config
from pr_management.code_review import diff as difflib
from pr_management.code_review import licence_policy, lockdiff, pypi_licences, selectors

from .builders import NOW, pr

OPENED = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)
OLD_UPLOAD = "2026-11-01T00:00:00Z"


def npm(*packages: tuple[str, str, dict[str, Any]]) -> str:
    entries: dict[str, Any] = {"": {"name": "root", "version": "1.0.0"}}
    for name, version, extra in packages:
        entry = {
            "version": version,
            "resolved": f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz",
            "integrity": f"sha512-{name}-{version}",
            "license": "MIT",
        }
        entry.update(extra)
        entries[f"node_modules/{name}"] = entry
    return json.dumps({"lockfileVersion": 3, "packages": entries})


def uv(*packages: tuple[str, str, dict[str, Any]]) -> str:
    out = ["version = 1", ""]
    for name, version, extra in packages:
        source = extra.get("source", '{ registry = "https://pypi.org/simple" }')
        upload = extra.get("upload", OLD_UPLOAD)
        digest = extra.get("hash", f"sha256:{name}{version}")
        out += [
            "[[package]]",
            f'name = "{name}"',
            f'version = "{version}"',
            f"source = {source}",
            (
                f'sdist = {{ url = "https://files.pythonhosted.org/{name}-{version}.tar.gz", '
                f'hash = "{digest}", upload-time = "{upload}" }}'
            ),
            "",
        ]
    return "\n".join(out)


def assess(lockfiles: dict[str, tuple[str, str]], **kw: Any) -> dict[str, Any]:
    kw.setdefault("title", "Bump lodash from 4.17.20 to 4.17.21")
    kw.setdefault("body", "")
    kw.setdefault("opened", OPENED)
    kw.setdefault("policy", licence_policy.ASF)
    return lockdiff.assess(lockfiles, **kw)


def reasons(result: dict[str, Any], severity: str | None = None) -> list[str]:
    return [f["reason"] for f in result["findings"] if severity in (None, f["severity"])]


# --- the changeset -------------------------------------------------------------------------


def test_named_bump_with_a_transitive_addition_is_split() -> None:
    old = npm(("lodash", "4.17.20", {}))
    new = npm(("lodash", "4.17.21", {}), ("tiny-helper", "1.0.0", {}))
    result = assess({"package-lock.json": (old, new)})
    kinds = {(c["package"], c["kind"], c["named"]) for c in result["changes"]}
    assert kinds == {("lodash", "upgraded", True), ("tiny-helper", "added", False)}
    assert result["summary"]["package-lock.json"] == {"named": 1, "transitive": {"added": 1}}
    assert result["findings"] == []


def test_group_body_names_every_updated_package() -> None:
    named = lockdiff.named_packages(
        "Bump the python-deps group with 2 updates",
        "Updates `ruff` from 0.17.5 to 0.17.6\nUpdates `Typing_Extensions` from 4.1 to 4.2",
    )
    assert {"ruff", "typing-extensions"} <= named


def test_removed_and_downgraded_packages() -> None:
    old = npm(("a-lib", "2.0.0", {}), ("gone-lib", "1.0.0", {}))
    new = npm(("a-lib", "1.9.0", {}))
    kinds = {(c["package"], c["kind"]) for c in assess({"package-lock.json": (old, new)})["changes"]}
    assert kinds == {("a-lib", "downgraded"), ("gone-lib", "removed")}


# --- licences ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("licence", "severity"),
    [
        ("GPL-3.0-only", "blocking"),
        ("AGPL-3.0", "blocking"),
        ("MPL-2.0", "major"),
        ("WTFPL", "major"),
        ("SEE LICENSE IN LICENSE.md", "major"),
    ],
)
def test_transitive_licence_outside_category_a(licence: str, severity: str) -> None:
    old = npm(("lodash", "4.17.20", {}))
    new = npm(("lodash", "4.17.21", {}), ("helper", "1.0.0", {"license": licence}))
    found = [f for f in assess({"package-lock.json": (old, new)})["findings"] if f["package"] == "helper"]
    assert [f["severity"] for f in found] == [severity]
    assert "transitive" in found[0]["reason"]


def test_missing_licence_is_major() -> None:
    old = npm()
    new = npm(("helper", "1.0.0", {"license": None}))
    assert reasons(assess({"package-lock.json": (old, new)}), "major")


def test_licence_change_between_versions() -> None:
    old = npm(("lodash", "4.17.20", {"license": "MIT"}))
    new = npm(("lodash", "4.17.21", {"license": "BUSL-1.1"}))
    result = reasons(assess({"package-lock.json": (old, new)}))
    assert any("Category X" in r for r in result)
    assert any("changed from MIT to BUSL-1.1" in r for r in result)


@pytest.mark.parametrize(
    ("expression", "category"),
    [
        ("MIT OR GPL-2.0", "A"),
        ("MIT AND GPL-2.0", "X"),
        ("Apache-2.0 OR BSD-2-Clause", "A"),
        ("(MIT OR Apache-2.0) AND MPL-2.0", "B"),
        ("LGPL-2.1-or-later", "X"),
    ],
)
def test_expression_category(expression: str, category: str) -> None:
    assert lockdiff.expression_category(expression) == category


def test_python_licences_come_back_as_needs_until_supplied() -> None:
    old = uv(("ruff", "0.17.5", {}))
    new = uv(("ruff", "0.17.6", {}))
    result = assess({"uv.lock": (old, new)}, title="Bump ruff from 0.17.5 to 0.17.6")
    assert result["needs_licences"] == [
        {"package": "ruff", "version": "0.17.6"},
        {"package": "ruff", "version": "0.17.5"},
    ]
    assert result["findings"] == []
    licences = {"ruff@0.17.5": "MIT", "ruff@0.17.6": "GPL-3.0"}
    result = assess({"uv.lock": (old, new)}, title="Bump ruff from 0.17.5 to 0.17.6", licences=licences)
    assert result["needs_licences"] == []
    assert reasons(result, "blocking")


def test_python_licence_none_from_the_index_is_major() -> None:
    result = assess({"uv.lock": (uv(), uv(("newpkg", "1.0", {})))}, licences={"newpkg@1.0": None})
    assert reasons(result, "major")


# --- supply-chain signals ------------------------------------------------------------------


def test_upload_inside_cooldown() -> None:
    new = uv(("ruff", "0.17.6", {"upload": "2026-12-08T00:00:00Z"}))
    result = assess(
        {"uv.lock": (uv(("ruff", "0.17.5", {})), new)}, licences={"ruff@0.17.5": "MIT", "ruff@0.17.6": "MIT"}
    )
    assert any("cooldown" in r for r in reasons(result, "major"))
    clean = assess(
        {"uv.lock": (uv(("ruff", "0.17.5", {})), new)},
        licences={"ruff@0.17.5": "MIT", "ruff@0.17.6": "MIT"},
        cooldown_days=1,
    )
    assert not any("cooldown" in r for r in reasons(clean))


def test_rehashed_release() -> None:
    old = uv(("ruff", "0.17.5", {"hash": "sha256:aaa"}))
    new = uv(("ruff", "0.17.5", {"hash": "sha256:bbb"}))
    result = assess({"uv.lock": (old, new)})
    assert any("new hashes" in r for r in reasons(result, "major"))


def test_non_default_python_source() -> None:
    new = uv(("ruff", "0.17.6", {"source": '{ registry = "https://mirror.example/simple" }'}))
    result = assess(
        {"uv.lock": (uv(("ruff", "0.17.5", {})), new)}, licences={"ruff@0.17.5": "MIT", "ruff@0.17.6": "MIT"}
    )
    assert any("mirror.example" in r for r in reasons(result, "major"))


def test_npm_non_registry_and_install_script() -> None:
    old = npm(("lodash", "4.17.20", {}))
    new = npm(
        ("lodash", "4.17.21", {"resolved": "https://evil.example/lodash.tgz", "hasInstallScript": True})
    )
    result = reasons(assess({"package-lock.json": (old, new)}), "major")
    assert any("evil.example" in r for r in result)
    assert any("install script" in r for r in result)


def test_install_script_kept_from_the_old_version_is_not_flagged() -> None:
    old = npm(("esbuild", "0.20.0", {"hasInstallScript": True}))
    new = npm(("esbuild", "0.20.1", {"hasInstallScript": True}))
    assert not any("install script" in r for r in reasons(assess({"package-lock.json": (old, new)})))


def test_typosquat_near_an_existing_name() -> None:
    old = npm(("lodash", "4.17.20", {}), ("chalk", "4.0.0", {}))
    new = npm(("lodash", "4.17.21", {}), ("chalk", "4.0.0", {}), ("chalks", "1.0.0", {}))
    assert any("typosquat" in r for r in reasons(assess({"package-lock.json": (old, new)})))


def test_local_workspace_packages_are_ignored() -> None:
    old = uv(("mytool", "0.1.0", {"source": '{ editable = "tools/mytool" }'}))
    new = uv(("mytool", "0.2.0", {"source": '{ editable = "tools/mytool" }'}))
    assert assess({"uv.lock": (old, new)})["changes"] == []


# --- GitHub Actions pins -------------------------------------------------------------------


def _workflow_diff(old: str, new: str) -> list[difflib.DiffFile]:
    text = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
        "@@ -1,1 +1,1 @@\n"
        f"-      - uses: {old}\n+      - uses: {new}\n"
    )
    return difflib.parse(text)


def test_action_leaves_a_sha_pin() -> None:
    sha = "a" * 40
    found = lockdiff.action_pin_findings(_workflow_diff(f"actions/checkout@{sha}", "actions/checkout@v5"))
    assert [f["severity"] for f in found] == ["major"]
    assert found[0]["line"] == 1


def test_action_changes_owner() -> None:
    sha, other = "a" * 40, "b" * 40
    found = lockdiff.action_pin_findings(
        _workflow_diff(f"actions/setup-node@{sha}", f"evil/setup-node@{other}")
    )
    assert found and "changes owner" in found[0]["reason"]


def test_sha_to_sha_bump_is_clean() -> None:
    assert (
        lockdiff.action_pin_findings(
            _workflow_diff(f"actions/checkout@{'a' * 40}", f"actions/checkout@{'b' * 40}")
        )
        == []
    )


# --- PyPI metadata ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("info", "licence"),
    [
        ({"license_expression": "MIT OR Apache-2.0", "license": "whatever"}, "MIT OR Apache-2.0"),
        ({"license": "BSD-3-Clause"}, "BSD-3-Clause"),
        (
            {"license": "", "classifiers": ["License :: OSI Approved :: Apache Software License"]},
            "Apache-2.0",
        ),
        ({"license": "Copyright x\n\nPermission is hereby granted, free of charge, to any person"}, "MIT"),
        ({"license": "UNKNOWN", "classifiers": []}, None),
    ],
)
def test_licence_from_pypi_info(info: dict[str, Any], licence: str | None) -> None:
    assert pypi_licences.licence_from_info(info) == licence


def test_fetch_rejects_odd_names_without_a_request() -> None:
    result = pypi_licences.fetch([{"package": "../etc", "version": "1"}])
    assert result["licences"] == {} and "../etc@1" in result["errors"]


# --- the deps selector --------------------------------------------------------------------


def test_deps_selector_queues_only_dependency_bots() -> None:
    sel = selectors.parse(["deps"])
    assert sel.mode == "deps"
    entries = selectors.queue(
        [pr(number=1, author="dependabot[bot]"), pr(number=2, author="renovate[bot]"), pr(number=3)],
        sel,
        config.Config(real_ci_patterns=["Tests"]),
        "alice",
        set(),
        [],
        set(),
        NOW,
    )
    assert [(e.pr.number, e.chips[0]) for e in entries] == [(1, "dependency-bot"), (2, "dependency-bot")] or [
        (e.pr.number, e.chips[0]) for e in entries
    ] == [(2, "dependency-bot"), (1, "dependency-bot")]
