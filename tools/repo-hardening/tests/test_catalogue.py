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

"""Tests for the repository-hardening catalogue and its validator."""

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from repo_hardening import (
    ASF_WORDING,
    CATALOGUE_PATH,
    CATEGORIES,
    ZIZMOR_AUDITS,
    main,
    measures,
    validate,
    validate_document,
)

ROOT = Path(__file__).resolve().parents[3]
PAGES = ROOT / "plugins/magpie-repo-health/skills/hardening-audit/checks"
DESIGN = ROOT / "docs" / "designs" / "2026-12-12-repo-hardening.md"
FIRST_PRIORITY = {"H-WF-04", "H-SC-01", "H-SC-02", "H-CL-01", "H-CL-02", "H-BR-01", "H-RL-01"}


def _entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "H-WF-99",
        "category": "WF",
        "title": "Does one thing",
        "check_kind": ["R"],
        "needs_admin": False,
        "applies_to": "all",
        "priority": 5,
        "detect": "Workflow files",
        "zizmor_audits": [],
        "routes": {"asf": "Workflow PR", "self-admin": "Workflow PR", "delegated": "Workflow PR"},
        "origin": "new",
    }
    entry.update(overrides)
    return entry


def _doc(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "measure": list(entries)}


def _messages(doc: dict[str, Any], **kwargs: Any) -> list[str]:
    return [str(p) for p in validate_document(doc, **kwargs)]


# --- the shipped catalogue ----------------------------------------------------


def test_shipped_catalogue_validates() -> None:
    assert validate() == []


def test_cli_passes_on_shipped_catalogue(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "OK" in capsys.readouterr().out


def test_shipped_pages_match_catalogue() -> None:
    assert main(["--pages-dir", str(PAGES)]) == 0
    assert {p.stem for p in PAGES.glob("*.md")} == {m["id"] for m in measures()}


@pytest.mark.parametrize("measure", measures(), ids=lambda m: m["id"])
def test_measure_page(measure: dict[str, Any]) -> None:
    page = (PAGES / f"{measure['id']}.md").read_text(encoding="utf-8")
    assert re.search(rf"^# {measure['id']} ", page, re.MULTILINE)

    def has_label(label: str) -> bool:
        return any(line.lstrip().startswith((f"- {label} ", f"- **{label}** ")) for line in page.splitlines())

    sources = {"R": "Files", "A": "GitHub API", "E": "External"}
    assert {key for key, label in sources.items() if has_label(label)} == set(measure["check_kind"])
    for audit in measure["zizmor_audits"]:
        assert f"`{audit}`" in page

    routes = measure["routes"]
    profiles = re.findall(r"^- `([\w-]+)` ", page, re.MULTILINE)
    if has_label("All profiles"):
        assert not profiles
        assert measure["applies_to"] == "all" and len(set(routes.values())) == 1
    else:
        assert sorted(profiles) == sorted(routes)
    if measure["applies_to"] == "all":
        # ASF wording may appear only in the `asf` route and between asf-only markers.
        body = re.sub(
            r"<!-- asf-only -->.*?<!-- /asf-only -->", "", page.split("-->", 1)[-1], flags=re.DOTALL
        )
        for line in body.splitlines():
            if not line.startswith("- `asf` "):
                assert not any(pattern.search(line) for _, pattern in ASF_WORDING), line


def test_catalogue_matches_design_ids() -> None:
    if not DESIGN.is_file():
        pytest.skip("design document not in this checkout")
    # The catalogue lists each measure as "- [ID](link to its check page) title".
    entries = re.findall(
        r"^- \[(H-[A-Z]+-\d{2})\]\(([^)]+)\) \S", DESIGN.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert {m["id"] for m in measures()} == {measure_id for measure_id, _ in entries}
    for measure_id, link in entries:
        assert (DESIGN.parent / link).resolve() == (PAGES / f"{measure_id}.md").resolve(), measure_id


def test_audit_log_measures_present() -> None:
    by_id = {m["id"]: m for m in measures()}
    expected = {"H-CL-13": 3, "H-CL-14": 4, "H-CL-15": 3, "H-MN-06": 4, "H-MN-07": 5}
    github_routes = {
        "asf": "Ask ASF Infra",
        "self-admin": "Enterprise settings (enterprise owner)",
        "delegated": "Ask the enterprise owner",
    }
    for ident, priority in expected.items():
        measure = by_id[ident]
        assert measure["priority"] == priority, ident
        assert measure["check_kind"] == ["E"], ident
        assert measure["applies_to"] == "all", ident
        assert measure["confirmable"] is True, ident
        if ident.startswith("H-CL"):
            assert set(measure["routes"].values()) == {"Infrastructure code"}, ident
        else:
            assert measure["routes"] == github_routes, ident


def test_confirmable_must_be_bool() -> None:
    assert any("'confirmable' must be true or false" in m for m in _messages(_doc(_entry(confirmable="yes"))))


def test_confirmable_only_on_e_measures() -> None:
    assert any("first check_kind is E" in m for m in _messages(_doc(_entry(confirmable=True))))
    assert _messages(_doc(_entry(check_kind=["E", "R"], confirmable=True))) == []
    assert _messages(_doc(_entry(confirmable=False))) == []


def test_design_first_set_is_critical() -> None:
    critical = {m["id"] for m in measures() if m["priority"] == 1}
    assert FIRST_PRIORITY <= critical


def test_every_level_is_used() -> None:
    assert {m["priority"] for m in measures()} == {1, 2, 3, 4, 5}


def test_only_the_pull_request_rule_measures_depend_on_the_review_policy() -> None:
    # H-BR-06's code-owner review is a parameter of H-BR-01's pull request rule,
    # so the two move together.
    ctr = {m["id"]: (m["priority"], m["ctr_priority"]) for m in measures() if "ctr_priority" in m}
    assert ctr == {"H-BR-01": (1, 4), "H-BR-06": (2, 4)}


def test_asf_priorities() -> None:
    # ASF reports go to the private security lists; another intake needs security@apache.org.
    asf = {m["id"]: (m["priority"], m["asf_priority"]) for m in measures() if "asf_priority" in m}
    assert asf == {"H-CC-02": (3, 5)}


def test_minimal_entry_is_valid() -> None:
    assert _messages(_doc(_entry())) == []


# --- one failing fixture per rule ---------------------------------------------


def test_refuses_duplicate_id() -> None:
    assert "H-WF-99: duplicate id" in _messages(_doc(_entry(), _entry()))


@pytest.mark.parametrize("bad_id", ["H-XX-01", "H-WF-1", "H-WF-001", "WF-01", "h-wf-01"])
def test_refuses_malformed_id(bad_id: str) -> None:
    assert any("does not match" in m for m in _messages(_doc(_entry(id=bad_id))))


def test_refuses_category_not_matching_prefix() -> None:
    assert any("category 'BR' does not match" in m for m in _messages(_doc(_entry(category="BR"))))


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "category",
        "title",
        "check_kind",
        "needs_admin",
        "applies_to",
        "priority",
        "detect",
        "zizmor_audits",
        "routes",
        "origin",
    ],
)
def test_refuses_missing_field(field: str) -> None:
    entry = _entry()
    del entry[field]
    assert any(f"missing required field '{field}'" in m for m in _messages(_doc(entry)))


def test_refuses_unknown_field() -> None:
    assert any("unknown field 'colour'" in m for m in _messages(_doc(_entry(colour="red"))))


def test_refuses_unknown_check_kind() -> None:
    assert any("unknown check_kind 'X'" in m for m in _messages(_doc(_entry(check_kind=["R", "X"]))))


def test_refuses_empty_check_kind() -> None:
    assert any("'check_kind' must be" in m for m in _messages(_doc(_entry(check_kind=[]))))


def test_refuses_unknown_applies_to() -> None:
    assert any("unknown applies_to 'some'" in m for m in _messages(_doc(_entry(applies_to="some"))))


@pytest.mark.parametrize("value", [0, 6, "urgent", "critical", True, 2.0])
def test_refuses_priority_outside_one_to_five(value: object) -> None:
    assert any(
        "'priority' must be a whole number from 1" in m for m in _messages(_doc(_entry(priority=value)))
    )


def test_ctr_priority_is_valid_on_a_branch_measure() -> None:
    entry = _entry(id="H-BR-99", category="BR", ctr_priority=4)
    assert _messages(_doc(entry)) == []


def test_refuses_ctr_priority_outside_the_branch_category() -> None:
    assert any("'ctr_priority' only fits" in m for m in _messages(_doc(_entry(ctr_priority=4))))


def test_asf_priority_is_valid_on_any_measure() -> None:
    assert _messages(_doc(_entry(asf_priority=5))) == []


def test_refuses_asf_priority_outside_one_to_five() -> None:
    assert any("'asf_priority' must be a whole number" in m for m in _messages(_doc(_entry(asf_priority=0))))


def test_refuses_ctr_priority_outside_one_to_five() -> None:
    entry = _entry(id="H-BR-99", category="BR", ctr_priority=9)
    assert any("'ctr_priority' must be a whole number" in m for m in _messages(_doc(entry)))


def test_refuses_non_bool_needs_admin() -> None:
    assert any("'needs_admin' must be" in m for m in _messages(_doc(_entry(needs_admin="yes"))))


def test_refuses_unknown_zizmor_audit() -> None:
    assert any(
        "unknown zizmor audit 'unpinned-use'" in m
        for m in _messages(_doc(_entry(zizmor_audits=["unpinned-use"])))
    )


def test_known_zizmor_audits_are_accepted() -> None:
    assert _messages(_doc(_entry(zizmor_audits=sorted(ZIZMOR_AUDITS)))) == []


def test_refuses_asf_scope_on_non_asf_id() -> None:
    entry = _entry(applies_to="asf", routes={"asf": "`.asf.yaml` PR"})
    assert any("only H-ASF-* measures may have applies_to = asf" in m for m in _messages(_doc(entry)))


def test_refuses_all_scope_on_asf_id() -> None:
    entry = _entry(id="H-ASF-99", category="ASF")
    assert any("H-ASF-* measures must have applies_to = asf" in m for m in _messages(_doc(entry)))


def test_refuses_missing_route() -> None:
    entry = _entry(routes={"asf": "PR", "self-admin": "PR"})
    assert any("missing route 'delegated'" in m for m in _messages(_doc(entry)))


def test_refuses_extra_route_on_asf_measure() -> None:
    entry = _entry(id="H-ASF-99", category="ASF", applies_to="asf", routes={"asf": "PR", "delegated": "PR"})
    assert any("route 'delegated' is not used" in m for m in _messages(_doc(entry)))


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("title", "Set it in .asf.yaml"),
        ("detect", "Ask INFRA"),
        ("title", "Register in ATR"),
        ("detect", "Boxer membership"),
        ("title", "Follow Apache policy"),
        ("origin", "ASF release policy"),
        ("detect", "Files on dist.apache.org"),
        ("detect", "Mail to commits@ list"),
        ("title", "Write to private@ list"),
    ],
)
def test_refuses_asf_wording_in_all_entry(field: str, text: str) -> None:
    assert any("ASF wording" in m for m in _messages(_doc(_entry(**{field: text}))))


@pytest.mark.parametrize("route", ["self-admin", "delegated"])
def test_refuses_asf_wording_in_non_asf_route(route: str) -> None:
    entry = _entry()
    entry["routes"] = {**entry["routes"], route: "INFRA ticket"}
    assert any(f"ASF wording 'INFRA' in 'routes.{route}'" in m for m in _messages(_doc(entry)))


def test_allows_asf_wording_in_asf_route() -> None:
    entry = _entry()
    entry["routes"] = {**entry["routes"], "asf": "`.asf.yaml` PR; INFRA ticket"}
    assert _messages(_doc(entry)) == []


def test_allows_asf_wording_in_asf_only_measure() -> None:
    entry = _entry(
        id="H-ASF-99",
        category="ASF",
        applies_to="asf",
        title=".asf.yaml names no teams",
        routes={"asf": "`.asf.yaml` PR"},
    )
    assert _messages(_doc(entry)) == []


def test_refuses_wrong_version() -> None:
    doc = _doc(_entry())
    doc["version"] = 2
    assert "catalogue: 'version' must be 1" in _messages(doc)


def test_refuses_empty_catalogue() -> None:
    assert "catalogue: no [[measure]] entries" in _messages({"version": 1})


# --- optional per-measure pages -----------------------------------------------


def test_pages_not_required_by_default() -> None:
    assert _messages(_doc(_entry())) == []


def test_pages_flag_requires_page_per_measure(tmp_path: Path) -> None:
    assert any("missing page" in m for m in _messages(_doc(_entry()), pages_dir=tmp_path))
    (tmp_path / "H-WF-99.md").write_text("# H-WF-99\n", encoding="utf-8")
    assert _messages(_doc(_entry()), pages_dir=tmp_path) == []


# --- the "Why it matters" section of a page -------------------------------------

WHY_PARTS = (
    "**What it is.** A one-sentence answer.\nMore detail on a second line.\n",
    "**What it protects.** The default branch.\n",
    "**If you skip it.** An attacker pushes code nobody reviewed.\n",
    "**Before you turn it on.** Bots that push directly stop working.\n",
)


def _page(tmp_path: Path, body: str) -> Path:
    (tmp_path / "H-WF-99.md").write_text(
        f"# H-WF-99 · Does one thing\n\nSummary.\n\n{body}", encoding="utf-8"
    )
    return tmp_path


def _why(*parts: str) -> str:
    return "## Why it matters\n\n" + "\n".join(parts) + "\n## Change routes\n\n- **All profiles** PR.\n"


def test_why_section_absent_is_fine(tmp_path: Path) -> None:
    assert _messages(_doc(_entry()), pages_dir=_page(tmp_path, "## Change routes\n")) == []


def test_why_section_with_four_parts_is_valid(tmp_path: Path) -> None:
    assert _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*WHY_PARTS))) == []


def test_why_section_may_hold_asf_only_markers(tmp_path: Path) -> None:
    parts = (*WHY_PARTS[:3], "<!-- asf-only -->\n" + WHY_PARTS[3] + "<!-- /asf-only -->\n")
    assert _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts))) == []


def test_why_section_skips_a_comment_over_several_lines(tmp_path: Path) -> None:
    # A comment that spans lines, even one holding a '#' or a bold label, is not part of the section.
    comment = "<!-- a note for editors,\n# not a heading\n**What it is.** not a part either\n-->\n"
    parts = (WHY_PARTS[0], comment + WHY_PARTS[1], *WHY_PARTS[2:])
    assert _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts))) == []


def test_why_section_reads_past_a_hash_line_in_a_code_fence(tmp_path: Path) -> None:
    # A '#' comment inside a fenced block is not a heading; the parts after it still count.
    fenced = WHY_PARTS[1] + "\n```yaml\n# a comment, not a heading\nkey: value\n```\n"
    parts = (WHY_PARTS[0], fenced, WHY_PARTS[2])
    messages = _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts)))
    assert any("**Before you turn it on.**" in m for m in messages), messages
    full = (WHY_PARTS[0], fenced, *WHY_PARTS[2:])
    assert _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*full))) == []


def test_why_section_needs_four_parts_in_order(tmp_path: Path) -> None:
    pages = _page(tmp_path, _why(*WHY_PARTS[:3]))
    messages = _messages(_doc(_entry()), pages_dir=pages)
    assert any("H-WF-99.md" in m and "**Before you turn it on.**" in m for m in messages), messages


def test_why_section_refuses_parts_out_of_order(tmp_path: Path) -> None:
    parts = (WHY_PARTS[1], WHY_PARTS[0], *WHY_PARTS[2:])
    assert any(
        "Why it matters" in m for m in _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts)))
    )


def test_why_section_refuses_a_repeated_part(tmp_path: Path) -> None:
    parts = (*WHY_PARTS, WHY_PARTS[2])
    assert any(
        "Why it matters" in m for m in _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts)))
    )


def test_why_section_refuses_text_before_the_first_part(tmp_path: Path) -> None:
    parts = ("An introduction.\n", *WHY_PARTS)
    assert any(
        "Why it matters" in m for m in _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts)))
    )


@pytest.mark.parametrize(
    "first_line",
    [
        "**If you skip it.**\nThe sentence starts on the next line.\n",
        "**If you skip it.** An attacker pushes code nobody reviewed, and\n",
    ],
)
def test_why_section_part_opens_with_a_whole_sentence(tmp_path: Path, first_line: str) -> None:
    parts = (*WHY_PARTS[:2], first_line, WHY_PARTS[3])
    messages = _messages(_doc(_entry()), pages_dir=_page(tmp_path, _why(*parts)))
    assert any("**If you skip it.**" in m and "sentence" in m for m in messages), messages


def test_real_pages_validate() -> None:
    assert validate(pages_dir=PAGES) == []


# --- the hardening guide's teaching content -------------------------------------

LEARN = ROOT / "plugins/magpie-repo-health/skills/hardening-guide/learn"
ASF_BLOCK_RE = re.compile(r"<!-- asf-only -->.*?<!-- /asf-only -->", re.DOTALL)


def test_a_concept_page_per_category() -> None:
    assert {p.stem for p in (LEARN / "categories").glob("*.md")} == set(CATEGORIES)


def test_glossary_entries_and_step_one_subset() -> None:
    text = (LEARN / "glossary.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    slugs = []
    for index, line in enumerate(lines):
        if line.startswith("### "):
            match = re.fullmatch(r"<!-- id: ([a-z0-9-]+) -->", lines[index + 1])
            assert match, f"{line}: the next line must be <!-- id: <slug> -->"
            assert lines[index + 2].strip(), f"{line}: a one-sentence definition must follow the id"
            slugs.append(match.group(1))
    assert len(slugs) == len(set(slugs))
    asked = re.findall(
        r"^- `([a-z0-9-]+)`$", text.split("## Asked in step 1", 1)[1].split("\n## ", 1)[0], re.M
    )
    assert asked and len(asked) <= 8
    assert set(asked) <= set(slugs)


@pytest.mark.parametrize("page", sorted(LEARN.rglob("*.md")), ids=lambda p: str(p.relative_to(LEARN)))
def test_learn_page_keeps_asf_wording_inside_markers(page: Path) -> None:
    text = page.read_text(encoding="utf-8").split("-->", 1)[-1]
    assert text.count("<!-- asf-only -->") == text.count("<!-- /asf-only -->")
    outside = ASF_BLOCK_RE.sub("", text)
    if page.name == "ASF.md":
        assert not outside.strip(), "ASF.md must be one asf-only block"
    for line in outside.splitlines():
        assert not any(pattern.search(line) for _, pattern in ASF_WORDING), line


# --- CLI ------------------------------------------------------------------------


def test_cli_fails_on_bad_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "catalogue.toml"
    text = CATALOGUE_PATH.read_text(encoding="utf-8").replace('id = "H-BR-02"', 'id = "H-BR-01"', 1)
    bad.write_text(text, encoding="utf-8")
    assert main([str(bad)]) == 1
    assert "H-BR-01: duplicate id" in capsys.readouterr().err


def test_cli_pages_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--pages-dir", str(tmp_path)]) == 1
    assert "missing page" in capsys.readouterr().err


def test_cli_unreadable_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "broken.toml"
    bad.write_text("version = [\n", encoding="utf-8")
    assert main([str(bad)]) == 1
    assert "cannot read catalogue" in capsys.readouterr().err


def test_validate_document_does_not_mutate_input() -> None:
    doc = _doc(_entry())
    before = copy.deepcopy(doc)
    validate_document(doc)
    assert doc == before
