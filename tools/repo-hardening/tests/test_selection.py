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

"""Tests for the profile and measure selection of a hardening audit run."""

import json
from pathlib import Path

import pytest

from repo_hardening import measures
from repo_hardening.selection import (
    EXIT_NEEDS_PERMISSIONS,
    Organization,
    admin_from_permissions,
    applicable,
    by_category,
    main,
    organization_in,
    read_organization,
    run,
    select_profile,
)

ASF_ORG = Organization("ASF", ".apache-magpie-overrides/project.md")
OTHER_ORG = Organization("independent", ".apache-magpie-overrides/project.md")
NO_ORG = Organization(None, None)

# Words that name ASF-only systems; none may reach a non-ASF selection.
ASF_TERMS = ("asf.yaml", "INFRA", "ATR", "Boxer", "Apache", "ASF", "apache.org", "commits@", "private@")


def _adopted_repo(tmp_path: Path, project_md: str | None) -> Path:
    """A repository that has adopted Magpie, with an optional committed project.md."""
    (tmp_path / ".git").mkdir()
    (tmp_path / ".apache-magpie.lock").write_text("", encoding="utf-8")
    if project_md is not None:
        overrides = tmp_path / ".apache-magpie-overrides"
        overrides.mkdir()
        (overrides / "project.md").write_text(project_md, encoding="utf-8")
    return tmp_path


# --- organization ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("| Key | Value |\n|---|---|\n| organization | ASF |\n", "ASF"),
        ("| `organization` | `ASF` |\n", "ASF"),
        ("| `organization` | `ASF` (derived: apache/ GitHub org) |\n", "ASF"),
        ("| organization | ASF (derived: apache/ GitHub org) |\n", "ASF"),
        ("| organization | independent (not `ASF`) |\n", "independent"),
        ("| organization | TODO (e.g. `ASF`) |\n", None),
        ("| organization | (e.g. `ASF`) |\n", None),
        ("organization: ASF\n", "ASF"),
        ("- organization: `asf`\n", "asf"),
        ("| organization | independent |\n", "independent"),
        ("| organization | TODO: the organization whose defaults this project inherits |\n", None),
        ("| organization | <org> |\n", None),
        ("nothing here\n", None),
        ("| organization | TODO |\norganization: ASF\n", "ASF"),
    ],
)
def test_organization_in(text: str, expected: str | None) -> None:
    assert organization_in(text) == expected


def test_prose_mentioning_organization_is_not_a_declaration() -> None:
    text = "Projects with `organization: ASF` get these defaults.\n"
    assert organization_in(text) is None


def test_read_organization_from_the_committed_layer(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | ASF |\n")
    found = read_organization(root)
    assert found.is_asf
    assert found.source == str(root / ".apache-magpie-overrides" / "project.md")


def test_read_organization_prefers_the_personal_layer(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | ASF |\n")
    local = root / ".apache-magpie-local"
    local.mkdir()
    (local / "project.md").write_text("| organization | independent |\n", encoding="utf-8")
    found = read_organization(root)
    assert found.value == "independent"
    assert not found.is_asf


def test_read_organization_without_project_md(tmp_path: Path) -> None:
    assert read_organization(_adopted_repo(tmp_path, None)) == NO_ORG


def test_asf_yaml_alone_does_not_make_an_asf_repository(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | independent |\n")
    (root / ".asf.yaml").write_text("github:\n  description: x\n", encoding="utf-8")
    assert not read_organization(root).is_asf


# --- profile ---------------------------------------------------------------------


@pytest.mark.parametrize("admin", [True, False, None])
def test_asf_declaration_selects_asf_whatever_the_permissions(admin: bool | None) -> None:
    profile = select_profile(ASF_ORG, admin)
    assert profile.name == "asf"
    assert profile.admin_check == "not-needed"


@pytest.mark.parametrize("org", [OTHER_ORG, NO_ORG])
def test_admin_selects_self_admin(org: Organization) -> None:
    assert select_profile(org, True).name == "self-admin"


@pytest.mark.parametrize("org", [OTHER_ORG, NO_ORG])
def test_no_admin_selects_delegated(org: Organization) -> None:
    profile = select_profile(org, False)
    assert (profile.name, profile.admin_check) == ("delegated", "not-admin")


def test_unreadable_permissions_select_delegated() -> None:
    profile = select_profile(OTHER_ORG, None)
    assert (profile.name, profile.admin_check) == ("delegated", "unreadable")


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"admin": True, "push": True}, True),
        ({"admin": False, "push": True}, False),
        ({"permissions": {"admin": True}}, True),
        ({"push": True}, None),
        ({"admin": "yes"}, None),
        ([], None),
        (None, None),
    ],
)
def test_admin_from_permissions(data: object, expected: bool | None) -> None:
    assert admin_from_permissions(data) is expected


# --- catalogue filtering ---------------------------------------------------------


def test_non_asf_profiles_drop_every_asf_measure() -> None:
    entries = measures()
    asf_ids = {e["id"] for e in entries if e["applies_to"] == "asf"}
    assert asf_ids
    for profile in ("self-admin", "delegated"):
        kept = applicable(entries, profile)
        assert not asf_ids & {m["id"] for m in kept}
        assert len(kept) == len(entries) - len(asf_ids)


def test_asf_profile_keeps_every_measure() -> None:
    entries = measures()
    kept = applicable(entries, "asf")
    assert [m["id"] for m in kept] == [e["id"] for e in entries]


@pytest.mark.parametrize("profile", ["asf", "self-admin", "delegated"])
def test_each_measure_carries_only_its_profile_route(profile: str) -> None:
    entries = {e["id"]: e for e in measures()}
    for measure in applicable(list(entries.values()), profile):
        assert "routes" not in measure
        assert measure["route"] == entries[measure["id"]]["routes"][profile]


@pytest.mark.parametrize("profile", ["self-admin", "delegated"])
def test_non_asf_selection_carries_no_asf_wording(profile: str) -> None:
    text = json.dumps(applicable(measures(), profile))
    for term in ASF_TERMS:
        assert term not in text, term


def test_applicable_does_not_change_the_catalogue() -> None:
    entries = measures()
    before = json.dumps(entries, sort_keys=True)
    applicable(entries, "delegated")
    assert json.dumps(entries, sort_keys=True) == before


def test_unknown_profile_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown profile"):
        applicable(measures(), "owner")


def test_by_category_follows_catalogue_order() -> None:
    grouped = by_category(applicable(measures(), "delegated"))
    assert next(iter(grouped)) == "BR"
    assert "ASF" not in grouped
    assert "ASF" in by_category(applicable(measures(), "asf"))


# --- the command -----------------------------------------------------------------


def test_cli_asf_needs_no_permissions(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | ASF |\n")
    out = tmp_path / "selection.json"
    summary, code = run(["--project-root", str(root), "--out", str(out)])
    assert code == 0
    assert summary["profile"] == "asf"
    assert summary["admin_check"] == "not-needed"
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["profile"] == "asf"
    assert len(payload["measures"]) == len(measures())


def test_cli_asks_for_the_admin_check(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | independent |\n")
    summary, code = run(["--project-root", str(root)])
    assert code == EXIT_NEEDS_PERMISSIONS
    assert summary == {
        "ok": False,
        "needs": "repo-viewer-permissions",
        "organization": "independent",
        "organization_source": str(root / ".apache-magpie-overrides" / "project.md"),
    }


@pytest.mark.parametrize(("admin", "expected"), [(True, "self-admin"), (False, "delegated")])
def test_cli_admin_check(tmp_path: Path, admin: bool, expected: str) -> None:
    root = _adopted_repo(tmp_path, None)
    perms = tmp_path / "permissions.json"
    perms.write_text(json.dumps({"admin": admin, "push": True}), encoding="utf-8")
    out = tmp_path / "selection.json"
    summary, code = run(["--project-root", str(root), "--permissions", str(perms), "--out", str(out)])
    assert code == 0
    assert summary["profile"] == expected
    assert "ASF" not in summary["by_category"]
    assert "ASF" not in out.read_text(encoding="utf-8")


def test_cli_unreadable_permissions(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, None)
    summary, code = run(["--project-root", str(root), "--permissions-unreadable"])
    assert (code, summary["profile"], summary["admin_check"]) == (0, "delegated", "unreadable")


def test_cli_permissions_file_that_does_not_parse_counts_as_unreadable(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, None)
    perms = tmp_path / "permissions.json"
    perms.write_text("not json", encoding="utf-8")
    summary, code = run(["--project-root", str(root), "--permissions", str(perms)])
    assert (code, summary["profile"], summary["admin_check"]) == (0, "delegated", "unreadable")


def test_cli_flags_a_change_from_the_recorded_model(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, None)
    perms = tmp_path / "permissions.json"
    perms.write_text('{"admin": false}', encoding="utf-8")
    summary, _ = run(["--project-root", str(root), "--permissions", str(perms), "--recorded", "self-admin"])
    assert summary["differs_from_recorded"] is True
    summary, _ = run(["--project-root", str(root), "--permissions", str(perms), "--recorded", "delegated"])
    assert summary["differs_from_recorded"] is False


def test_cli_recorded_asf_without_declaration_does_not_select_asf(tmp_path: Path) -> None:
    root = _adopted_repo(tmp_path, "| organization | independent |\n")
    perms = tmp_path / "permissions.json"
    perms.write_text('{"admin": true}', encoding="utf-8")
    summary, _ = run(["--project-root", str(root), "--permissions", str(perms), "--recorded", "asf"])
    assert (summary["profile"], summary["differs_from_recorded"]) == ("self-admin", True)


def test_cli_refuses_an_invalid_catalogue(tmp_path: Path) -> None:
    bad = tmp_path / "catalogue.toml"
    bad.write_text("version = 2\n", encoding="utf-8")
    summary, code = run(
        ["--project-root", str(tmp_path), "--permissions-unreadable", "--catalogue", str(bad)]
    )
    assert code == 1
    assert summary["ok"] is False
    assert summary["errors"]


def test_main_prints_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _adopted_repo(tmp_path, "| organization | ASF |\n")
    assert main(["--project-root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "asf"


def test_release_branches_stored(tmp_path, capsys):
    out = tmp_path / "sel.json"
    code = main(
        [
            "--project-root",
            str(tmp_path),
            "--permissions-unreadable",
            "--release-branch",
            "v1-x",
            "--release-branch",
            "release/2.x",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["release_branches"] == ["v1-x", "release/2.x"]
    assert json.loads(capsys.readouterr().out)["release_branches"] == ["v1-x", "release/2.x"]
    assert json.loads(out.read_text(encoding="utf-8"))["release_branches_confirmed"] is True


def test_branches_confirmed_only_when_said(tmp_path, capsys):
    out = tmp_path / "sel.json"
    base = ["--project-root", str(tmp_path), "--permissions-unreadable", "--out", str(out)]
    assert main(base) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["release_branches_confirmed"] is False
    assert main([*base, "--branches-confirmed"]) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert (saved["release_branches"], saved["release_branches_confirmed"]) == ([], True)
