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

"""Every skill family has a spec the spec-loop update beat refreshes.

The update beat re-reads only the specs ``spec-scope`` maps the changed paths
to, so a family whose plugin, docs or eval suites map to no spec silently
drifts. These tests pin the mapping on fixtures and on the real tree.
"""

from pathlib import Path

import pytest

from spec_inventory import (
    FAMILY_DOCS_DIR_OVERRIDES,
    coverage_main,
    family_coverage,
    find_repo_root,
    load_specs,
    scope_map,
    skill_dir_aliases,
)

REPO_ROOT = find_repo_root(Path(__file__))
SPECS = REPO_ROOT / "tools" / "spec-loop" / "specs"

# The family spec each plugin's changes must reach, by plugin family name.
FAMILY_SPECS = {
    "setup": "adoption-and-setup.md",
    "security": "security-issue-lifecycle.md",
    "pr-management": "pr-management-family.md",
    "issue": "issue-management-family.md",
    "repo-health": "repo-health-family.md",
    "release-management": "release-management-lifecycle.md",
    "mentoring": "mentoring-mode.md",
    "contributor-growth": "contributor-growth.md",
    "pairing": "pairing-mode.md",
    "utilities": "utilities-family.md",
}


def _spec_text(where_bullets: str) -> str:
    return (
        "\n---\ntitle: Test Spec\nstatus: experimental\nkind: feature\n"
        "mode: infra\nsource: tests\n---\n\n## Where it lives\n\n" + where_bullets + "\n"
    )


def _family_repo(tmp_path: Path, where: str) -> Path:
    """A repo with one family, `widget`, its docs, one skill and its eval suite."""
    specs = tmp_path / "tools" / "spec-loop" / "specs"
    specs.mkdir(parents=True)
    (specs / "widget-family.md").write_text(_spec_text(where))
    skill = tmp_path / "plugins" / "magpie-widget" / "skills" / "spin"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: spin\nfamily: widget\n---\n")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "widget-spin").symlink_to(
        Path("..") / "plugins" / "magpie-widget" / "skills" / "spin"
    )
    (tmp_path / "docs" / "widget").mkdir(parents=True)
    (tmp_path / "docs" / "widget" / "README.md").write_text("# Widget\n")
    (tmp_path / "tools" / "skill-evals" / "evals" / "widget-spin").mkdir(parents=True)
    return tmp_path


FULL_WHERE = "- Plugin: `plugins/magpie-widget/`, with its docs in `docs/widget/`.\n"


def test_eval_suite_maps_to_the_skills_plugin_directory(tmp_path: Path) -> None:
    root = _family_repo(tmp_path, FULL_WHERE)
    assert scope_map(["tools/skill-evals/evals/widget-spin/case-1/expected.json"], root) == [
        "tools/spec-loop/specs/widget-family.md"
    ]


def test_eval_suite_maps_through_a_skill_bullet(tmp_path: Path) -> None:
    root = _family_repo(tmp_path, "- Skill: `widget-spin` — spins.\n")
    assert scope_map(["tools/skill-evals/evals/widget-spin/README.md"], root) == [
        "tools/spec-loop/specs/widget-family.md"
    ]


def test_family_coverage_passes_when_one_spec_maps_plugin_docs_and_evals(tmp_path: Path) -> None:
    assert family_coverage(_family_repo(tmp_path, FULL_WHERE)) == []


def test_family_coverage_fails_for_an_unmapped_family(tmp_path: Path) -> None:
    root = _family_repo(tmp_path, "- Docs: `docs/other/`.\n")
    problems = family_coverage(root)
    assert problems == ["widget: no spec's 'Where it lives' maps plugins/magpie-widget/"]
    assert coverage_main(["--repo-root", str(root)]) == 1


def test_family_coverage_fails_when_the_docs_are_unmapped(tmp_path: Path) -> None:
    root = _family_repo(tmp_path, "- Plugin: `plugins/magpie-widget/`.\n")
    problems = family_coverage(root)
    assert len(problems) == 1
    assert "docs/widget/" in problems[0]


def test_family_coverage_ignores_a_plugin_without_skills(tmp_path: Path) -> None:
    root = _family_repo(tmp_path, FULL_WHERE)
    (root / "plugins" / "magpie-tools-only" / "hooks").mkdir(parents=True)
    assert family_coverage(root) == []


# --- the real tree -----------------------------------------------------------


def test_every_real_family_is_covered() -> None:
    assert family_coverage(REPO_ROOT) == []


def test_every_family_with_skills_is_listed_here() -> None:
    families = {
        p.name[len("magpie-") :]
        for p in (REPO_ROOT / "plugins").glob("magpie-*")
        if any((p / "skills").glob("*/SKILL.md"))
    }
    assert families == set(FAMILY_SPECS), "add the new family and its spec to FAMILY_SPECS"


@pytest.mark.parametrize(("family", "spec"), sorted(FAMILY_SPECS.items()))
def test_family_changes_reach_the_family_spec(family: str, spec: str) -> None:
    expected = f"tools/spec-loop/specs/{spec}"
    plugin = REPO_ROOT / "plugins" / f"magpie-{family}"
    skill = sorted((plugin / "skills").glob("*/SKILL.md"))[0]
    probes = [
        f"plugins/magpie-{family}/README.md",
        skill.relative_to(REPO_ROOT).as_posix(),
    ]
    docs = Path("docs") / FAMILY_DOCS_DIR_OVERRIDES.get(family, family)
    if (REPO_ROOT / docs).is_dir():
        probes.append(f"{docs.as_posix()}/README.md")
    aliases = skill_dir_aliases(REPO_ROOT)
    for skill_md in (plugin / "skills").glob("*/SKILL.md"):
        name = aliases.get(skill_md.parent.relative_to(REPO_ROOT).as_posix())
        if name and (REPO_ROOT / "tools" / "skill-evals" / "evals" / name).is_dir():
            probes.append(f"tools/skill-evals/evals/{name}/README.md")
    for probe in probes:
        assert expected in scope_map([probe], REPO_ROOT), f"{probe} does not reach {spec}"


@pytest.mark.parametrize("spec", ["mentoring-mode.md", "release-management-skills.md", "utilities-family.md"])
def test_moved_and_new_family_specs_are_in_the_inventory(spec: str) -> None:
    files = {s.file for s in load_specs(REPO_ROOT, max_where=50, max_validation=5, max_gaps=5)}
    assert f"tools/spec-loop/specs/{spec}" in files
    assert (SPECS / spec).is_file()


def test_no_family_spec_is_left_under_docs() -> None:
    assert not list((REPO_ROOT / "docs").glob("*/spec.md")), "family specs live in tools/spec-loop/specs/"
