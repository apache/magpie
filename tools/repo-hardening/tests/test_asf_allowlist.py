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

"""Tests for the ASF allowlist reader and the H-ASF-06 file check."""

import json
from datetime import date
from pathlib import Path

import pytest

from repo_hardening import measures
from repo_hardening.asf_allowlist import (
    Commit,
    Entry,
    ReportRow,
    action_key,
    classify,
    load_allowlist,
    pin_target,
    report_body,
    reported,
    sub_issues_for,
)
from repo_hardening.checks_files import main, run_checks
from repo_hardening.selection import applicable

FIXTURES = Path(__file__).parent / "fixtures" / "asf-allowlist"
ALLOW_TEXT = (FIXTURES / "actions.yml").read_text(encoding="utf-8")
ISSUES = json.loads((FIXTURES / "issues.json").read_text(encoding="utf-8"))
ALLOW = load_allowlist(ALLOW_TEXT)
TODAY = date(2026, 12, 30)
C1, C2, C3, C4 = ("1" * 40, "2" * 40, "3" * 40, "4" * 40)
UNLISTED = "9" * 40


def test_load_allowlist_shape():
    assert ALLOW["star/only-action"].wildcard
    assert not ALLOW["star/only-action"].commits
    plus = ALLOW["star/plus-commits"]
    assert plus.wildcard and set(plus.commits) == {C1, C2}
    assert plus.commits[C2].expires_at == date(2027, 1, 15)
    assert not ALLOW["expiring/action"].wildcard


def test_action_key_drops_ref():
    assert action_key("Sub/Repo/Path@v1") == "sub/repo/path"


@pytest.mark.parametrize(
    ("uses", "expected"),
    [
        ("actions/checkout@v4", "ungated"),
        ("apache/some-action@v1", "ungated"),
        (f"star/plus-commits@{C1}", "listed"),
        (f"expiring/action@{C3}", "expiring"),
        ("star/plus-commits@v1", "relies-on-star"),
        ("star/only-action@main", "relies-on-star"),
        (f"star/only-action@{UNLISTED}", "awaiting-infra"),
        ("nobody/nothing@v1", "not-allowed"),
        (f"sub/repo@{C1}", "not-allowed"),
    ],
)
def test_classify(uses, expected):
    assert classify(uses, ALLOW, TODAY) == expected


def test_sub_path_key_is_separate_from_parent():
    assert classify("sub/repo/path@v1", ALLOW, TODAY) == "relies-on-star"
    assert classify("sub/repo@v1", ALLOW, TODAY) == "not-allowed"
    assert classify(f"sub/repo/path@{C4}", ALLOW, TODAY) == "listed"


def test_pin_target_prefers_open_ended_commit():
    assert pin_target(ALLOW["star/plus-commits"], None) == (C1, "v1.2.0", False)


def test_pin_target_falls_back_to_newest_listed():
    assert pin_target(ALLOW["expiring/action"], None) == (C3, "v2.0.0", False)


def test_pin_target_uses_release_tag_when_nothing_listed():
    assert pin_target(ALLOW["star/only-action"], (UNLISTED, "v5.0.0")) == (UNLISTED, "v5.0.0", True)


def test_sub_issues_for_action_in_two_bodies():
    assert sub_issues_for("star/plus-commits", ISSUES) == [701, 702, 703]
    assert sub_issues_for("star/only-action", ISSUES) == [701]
    assert sub_issues_for("sub/repo", ISSUES) == []


def test_reported():
    assert not reported(ISSUES[0], "apache/demo")
    assert reported(ISSUES[1], "apache/demo")
    assert not reported(ISSUES[1], "apache/other")


def test_report_body_first_line_is_marker():
    rows = [ReportRow("star/plus-commits", C1, "v1.2.0", ["the default branch", "v1-test"])]
    body = report_body("apache/demo", rows, ["the default branch", "v1-test"], [])
    assert body.splitlines()[0] == "<!-- magpie-h-asf-06: apache/demo -->"
    assert "| `star/plus-commits` |" in body
    assert "not in the allowlist" not in body
    waiting = [ReportRow("star/only-action", UNLISTED, "v5", ["v1-test"])]
    assert "not in the allowlist" in report_body("apache/demo", rows, ["v1-test"], waiting)


# -- the check ----------------------------------------------------------------------------


def _workflow(*uses: str) -> str:
    steps = "".join(f"      - uses: {u}\n" for u in uses)
    return f"on: push\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n{steps}"


def _write(root: Path, text: str) -> None:
    path = root / ".github/workflows/ci.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _run(tmp_path, default, release=None, *, allow=ALLOW_TEXT, issues=ISSUES, profile="asf"):
    root = tmp_path / "default"
    _write(root, default)
    roots = {}
    if release is not None:
        roots["v1-test"] = tmp_path / "release"
        _write(roots["v1-test"], release)
    selection = {"profile": profile, "measures": applicable(measures(), profile)}
    document = run_checks(
        selection,
        root,
        roots,
        allowlist_text=allow,
        allowlist_issues=issues,
        repository="apache/demo",
        today=TODAY,
    )
    return {r["id"]: r for r in document["results"]}["H-ASF-06"]


def test_check_fails_on_star(tmp_path):
    result = _run(tmp_path, _workflow(f"star/plus-commits@{C1} # v1.2.0"), _workflow("star/plus-commits@v1"))
    assert result["status"] == "GAP"
    assert "v1-test: .github/workflows/ci.yml:" in result["evidence"]
    assert "relies on '*'" in result["evidence"]
    assert "(see #701)" in result["evidence"]
    assert "asf_report" not in result


def test_check_ignores_local_and_docker(tmp_path):
    result = _run(tmp_path, _workflow("./local", "docker://alpine:3", f"star/plus-commits@{C1}"))
    assert result["status"] == "PASS", result


def test_check_passes_and_drafts_one_report_per_sub_issue(tmp_path):
    result = _run(tmp_path, _workflow(f"star/plus-commits@{C1}"), _workflow(f"star/plus-commits@{C1}"))
    assert result["status"] == "PASS", result
    reports = result["asf_report"]
    # #702 has the marker; #703 comments are incomplete (noted, nothing drafted)
    assert [r["issue"] for r in reports] == ["701"]
    assert reports[0]["body"].splitlines()[0] == "<!-- magpie-h-asf-06: apache/demo -->"
    assert "v1-test" in reports[0]["body"]
    assert "#703" in result["evidence"]


def test_check_notes_expiring_and_awaiting(tmp_path):
    result = _run(tmp_path, _workflow(f"expiring/action@{C3}", f"star/only-action@{UNLISTED}"))
    assert result["status"] == "PASS"
    assert "expiring" in result["evidence"]
    assert "awaiting Infra" in result["evidence"]


def test_check_without_issues_drafts_nothing(tmp_path):
    result = _run(tmp_path, _workflow(f"star/plus-commits@{C1}"), issues=None)
    assert result["status"] == "PASS"
    assert result["asf_report"] == []
    assert "--allowlist-issues" in result["evidence"]


def test_check_unknown_without_allowlist(tmp_path):
    result = _run(tmp_path, _workflow("star/plus-commits@v1"), allow=None)
    assert result["status"] == "UNKNOWN"


def test_check_skipped_outside_asf(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow("x/y@v1"))
    selection = {"profile": "self-admin", "measures": applicable(measures(), "self-admin")}
    document = run_checks(selection, root, allowlist_text=ALLOW_TEXT)
    assert "H-ASF-06" not in {r["id"] for r in document["results"]}


def test_cli_reads_allowlist_files(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow(f"star/plus-commits@{C1}"))
    selection = tmp_path / "sel.json"
    selection.write_text(
        json.dumps({"profile": "asf", "measures": applicable(measures(), "asf")}), encoding="utf-8"
    )
    out = tmp_path / "out.json"
    code = main(
        [
            "--selection", str(selection), "--repo", str(root), "--out", str(out),
            "--allowlist", str(FIXTURES / "actions.yml"),
            "--allowlist-issues", str(FIXTURES / "issues.json"),
            "--repository", "apache/demo",
        ]
    )  # fmt: skip
    assert code == 0
    results = {r["id"]: r for r in json.loads(out.read_text(encoding="utf-8"))["results"]}
    assert results["H-ASF-06"]["status"] == "PASS"
    assert results["H-ASF-06"]["asf_report"][0]["issue"] == "701"


def test_unreadable_branch_file_gives_unknown_and_no_report(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow(f"star/plus-commits@{C1}"))
    release = tmp_path / "release"
    _write(release, _workflow(f"star/plus-commits@{C1}"))
    (release / ".github/workflows/bad.yml").write_text("a: [unclosed\n  - : :\n", encoding="utf-8")
    selection = {"profile": "asf", "measures": applicable(measures(), "asf")}
    document = run_checks(
        selection,
        root,
        {"v1-test": release},
        allowlist_text=ALLOW_TEXT,
        allowlist_issues=ISSUES,
        repository="apache/demo",
        today=TODAY,
    )
    result = {r["id"]: r for r in document["results"]}["H-ASF-06"]
    assert result["status"] == "UNKNOWN", result
    assert "asf_report" not in result


def test_awaiting_row_keeps_version_and_branches(tmp_path):
    result = _run(
        tmp_path,
        _workflow(f"star/only-action@{UNLISTED} # v5"),
        _workflow(f"star/only-action@{UNLISTED}"),
    )
    body = result["asf_report"][0]["body"]
    assert f"- `star/only-action` at `{UNLISTED}` (v5), on the default branch, v1-test" in body


def test_awaiting_row_without_comment_says_so():
    awaiting = [ReportRow("a/b", UNLISTED, "", ["v1-test"])]
    assert "(no version comment), on v1-test" in report_body("apache/demo", [], ["v1-test"], awaiting)


def test_report_body_omits_empty_table():
    awaiting = [ReportRow("a/b", UNLISTED, "v1", ["v1-test"])]
    body = report_body("apache/demo", [], ["v1-test"], awaiting)
    assert "| Action" not in body
    assert "not in the allowlist" in body


@pytest.mark.parametrize("value", ["2027-01-01T00:00:00", "2027-01-01", "junk", "", "2027-13-45"])
def test_expires_at_formats_count_as_expiring_when_near_or_unreadable(value):
    text = f"x/y:\n  {C1}:\n    tag: v1\n    expires_at: '{value}'\n"
    allow = load_allowlist(text)
    near = value.startswith("2027-01-01") or value in ("junk", "", "2027-13-45")
    assert (classify(f"x/y@{C1}", allow, date(2026, 12, 30)) == "expiring") is near


def test_expires_at_far_datetime_is_listed():
    text = f"x/y:\n  {C1}:\n    tag: v1\n    expires_at: '2030-01-01T00:00:00'\n"
    assert classify(f"x/y@{C1}", load_allowlist(text), TODAY) == "listed"


def test_tag_ordering():
    entry = Entry("x/y", False, {c: Commit(c, t, None, False) for c, t in [(C1, "v1.9"), (C2, "v1.10")]})
    assert pin_target(entry, None)[0] == C2
    entry = Entry(
        "x/y", False, {c: Commit(c, t, None, False) for c, t in [(C1, "v1.2.0"), (C2, "v1.2.0-rc1")]}
    )
    assert pin_target(entry, None)[0] == C1


@pytest.mark.parametrize("bad", ["demo", "a/b/c", "a b/c", "a/", "/b", "a/b;rm"])
def test_repository_flag_is_validated(tmp_path, bad):
    with pytest.raises(SystemExit) as exc:
        main(["--selection", "s", "--repo", str(tmp_path), "--out", "o", "--repository", bad])
    assert exc.value.code == 2


def test_confirmed_branch_never_read_gives_unknown_and_no_report(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow(f"star/plus-commits@{C1} # v1"))
    selection = {"profile": "asf", "measures": applicable(measures(), "asf")}
    document = run_checks(
        selection,
        root,
        allowlist_text=ALLOW_TEXT,
        allowlist_issues=ISSUES,
        repository="apache/demo",
        today=TODAY,
        release_branches=["v1-test"],
    )
    results = {r["id"]: r for r in document["results"]}
    asf = results["H-ASF-06"]
    assert asf["status"] == "UNKNOWN", asf
    assert "v1-test" in asf["evidence"]
    assert "asf_report" not in asf
    assert results["H-WF-02"]["status"] != "PASS"
    assert "v1-test" in results["H-WF-02"]["evidence"]


def test_selection_release_branches_count_as_confirmed(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow(f"star/plus-commits@{C1} # v1"))
    selection = {
        "profile": "asf",
        "measures": applicable(measures(), "asf"),
        "release_branches": ["v1-test"],
    }
    document = run_checks(
        selection,
        root,
        allowlist_text=ALLOW_TEXT,
        allowlist_issues=ISSUES,
        repository="apache/demo",
        today=TODAY,
    )
    asf = {r["id"]: r for r in document["results"]}["H-ASF-06"]
    assert asf["status"] == "UNKNOWN"
    assert "asf_report" not in asf


def test_cli_release_branch_without_root_is_unknown(tmp_path):
    root = tmp_path / "default"
    _write(root, _workflow(f"star/plus-commits@{C1} # v1"))
    selection = tmp_path / "sel.json"
    selection.write_text(
        json.dumps({"profile": "asf", "measures": applicable(measures(), "asf")}), encoding="utf-8"
    )
    out = tmp_path / "out.json"
    code = main(
        [
            "--selection", str(selection), "--repo", str(root), "--out", str(out),
            "--allowlist", str(FIXTURES / "actions.yml"),
            "--allowlist-issues", str(FIXTURES / "issues.json"),
            "--repository", "apache/demo", "--release-branch", "release/1.x",
        ]
    )  # fmt: skip
    assert code == 0
    results = {r["id"]: r for r in json.loads(out.read_text(encoding="utf-8"))["results"]}
    assert results["H-ASF-06"]["status"] == "UNKNOWN"
    assert "release/1.x" in results["H-ASF-06"]["evidence"]
    assert "asf_report" not in results["H-ASF-06"]
