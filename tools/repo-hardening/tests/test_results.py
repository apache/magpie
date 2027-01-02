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

"""Tests for opt-outs, ordering, the summary, the requests section and the state write."""

import importlib
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from repo_hardening import measures
from repo_hardening import results as results_module
from repo_hardening.results import (
    CHECKED_OUTSIDE,
    NOT_CHECKED,
    InputError,
    active_confirmation,
    active_opt_out,
    cell,
    combine,
    effective_priority,
    load_results,
    main,
    preflight_dir,
    render,
    request_recipient,
    requests,
    resolve_target,
    run,
    state_module,
)
from repo_hardening.selection import applicable

TODAY = date(2026, 12, 12)
NOW = "2026-12-12T15:40:00+00:00"
ASF_TERMS = ("asf.yaml", "INFRA", "ATR", "Boxer", "Apache", "ASF", "apache.org", "commits@", "private@")


def _selection(profile: str) -> dict:
    """What `repo-hardening-select --out` writes for *profile*, from the real catalogue."""
    return {"profile": profile, "catalogue_version": "1", "measures": applicable(measures(), profile)}


def _result_file(profile: str, source: str, results: list[dict]) -> dict:
    """A check result file in the shared format of the check commands."""
    return {"schema": 1, "profile": profile, "source": source, "results": results}


def _write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _config(**overrides) -> dict:
    base = {
        "management_model": None,
        "admin_contact": None,
        "check_interval_days": 28,
        "share_state": False,
        "opt_out": {},
        "opt_out_categories": [],
        "priority_overrides": {},
    }
    base.update(overrides)
    return base


def _records(source: str, results: list[dict]) -> list[dict]:
    return [{**r, "source": source} for r in results]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A repository that has not adopted Magpie: the state goes under `.git/apache-magpie/`."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("on: push\n", encoding="utf-8")
    return root


# --- opt-outs ---------------------------------------------------------------------


def test_opt_out_holds_through_its_until_day():
    config = _config(opt_out={"H-BR-08": {"reason": "web merges", "until": "2026-12-12", "personal": False}})
    holding, expired = active_opt_out("H-BR-08", config, TODAY)
    assert holding is not None
    assert holding["reason"] == "web merges"
    assert expired is None


def test_opt_out_expires_the_day_after_until():
    config = _config(opt_out={"H-BR-08": {"reason": "web merges", "until": "2026-12-11", "personal": False}})
    holding, expired = active_opt_out("H-BR-08", config, TODAY)
    assert holding is None
    assert expired is not None
    assert expired["until"] == "2026-12-11"


def test_opt_out_without_until_never_expires():
    config = _config(opt_out={"H-BR-08": {"reason": "kept", "until": None, "personal": False}})
    holding, expired = active_opt_out("H-BR-08", config, date(2099, 1, 1))
    assert holding is not None
    assert expired is None


def test_category_opt_out_covers_every_measure_of_the_category():
    config = _config(opt_out_categories=[{"category": "H-MN", "personal": True}])
    holding, _ = active_opt_out("H-MN-02", config, TODAY)
    assert holding is not None
    assert holding["scope"] == "category"
    assert holding["personal"] is True
    assert active_opt_out("H-BR-01", config, TODAY) == (None, None)


def test_opted_out_measure_keeps_its_checked_status_and_is_marked_personal():
    config = _config(opt_out={"H-BR-08": {"reason": "local runs only", "until": None, "personal": True}})
    records = _records("api", [{"id": "H-BR-08", "status": "GAP", "evidence": "no rule"}])
    outcome = combine(_selection("self-admin"), records, config, TODAY)
    row = next(r for r in outcome.rows if r.id == "H-BR-08")
    assert row.status == "OPTED-OUT"
    assert row.checked_status == "GAP"
    text = render(outcome)
    assert "Opted out: H-BR-08 (local runs only; personal)" in text


def test_expired_opt_out_no_longer_applies_and_is_listed():
    config = _config(opt_out={"H-BR-08": {"reason": "revisit", "until": "2026-06-30", "personal": False}})
    records = _records("api", [{"id": "H-BR-08", "status": "GAP", "evidence": "no rule"}])
    outcome = combine(_selection("self-admin"), records, config, TODAY)
    row = next(r for r in outcome.rows if r.id == "H-BR-08")
    assert row.status == "GAP"
    assert outcome.expired == [
        {
            "id": "H-BR-08",
            "scope": "measure",
            "reason": "revisit",
            "until": "2026-06-30",
            "personal": False,
            "status": "GAP",
        }
    ]
    text = render(outcome)
    assert "## Expired opt-outs" in text
    assert "- H-BR-08: GAP, opt-out ended 2026-06-30 (revisit)" in text


# --- confirmations ------------------------------------------------------------------


def _confirm(by: str | None = "enterprise owner (@octo-owner)", day: str = "2026-06-01", **extra) -> dict:
    entry = {"by": by, "date": day, "until": None, "personal": False}
    entry.update(extra)
    return entry


def _row(outcome, measure_id: str):
    return next(r for r in outcome.rows if r.id == measure_id)


def test_confirmation_turns_unknown_into_pass():
    config = _config(confirm={"H-MN-06": _confirm()})
    outcome = combine(_selection("self-admin"), [], config, TODAY)
    row = _row(outcome, "H-MN-06")
    assert row.checked_status == "UNKNOWN"
    assert row.status == "PASS"
    assert row.confirm == ""
    assert row.as_dict()["confirmation"] == {
        "by": "enterprise owner (@octo-owner)",
        "date": "2026-06-01",
        "until": "2027-06-01",
    }
    assert outcome.unconfirmed == []
    assert "H-MN-06" not in [r.id for rows in requests(outcome).values() for r in rows]
    text = render(outcome)
    assert (
        "PASS (confirmed): H-MN-06 (by enterprise owner (@octo-owner) on 2026-06-01 until 2027-06-01)."
        in text
    )


def test_confirmation_never_overrides_gap_or_pass_from_a_check():
    config = _config(confirm={"H-MN-06": _confirm(), "H-MN-07": _confirm()})
    records = _records(
        "api",
        [
            {"id": "H-MN-06", "status": "GAP", "evidence": "no stream"},
            {"id": "H-MN-07", "status": "PASS", "evidence": "all categories"},
        ],
    )
    outcome = combine(_selection("self-admin"), records, config, TODAY)
    gap, passed = _row(outcome, "H-MN-06"), _row(outcome, "H-MN-07")
    assert (gap.status, gap.confirmation, gap.evidence) == ("GAP", None, "no stream")
    assert (passed.status, passed.confirmation, passed.evidence) == ("PASS", None, "all categories")
    assert any("H-MN-06" in w and "GAP" in w for w in outcome.warnings)


def test_opt_out_wins_over_a_confirmation():
    config = _config(
        confirm={"H-MN-06": _confirm()},
        opt_out={"H-MN-06": {"reason": "no enterprise plan yet", "until": None, "personal": False}},
    )
    row = _row(combine(_selection("self-admin"), [], config, TODAY), "H-MN-06")
    assert row.status == "OPTED-OUT"
    assert row.confirmation is None


def test_personal_confirmation_ignored_and_noted():
    config = _config(confirm={"H-MN-06": _confirm(personal=True)})
    holding, problem = active_confirmation("H-MN-06", config, {"confirmable": True}, TODAY)
    assert holding is None
    assert problem is not None and problem["reason"] == "personal"
    outcome = combine(_selection("self-admin"), [], config, TODAY)
    assert _row(outcome, "H-MN-06").status == "UNKNOWN"
    assert [(u["id"], u["reason"], u["status"]) for u in outcome.unconfirmed] == [
        ("H-MN-06", "personal", "UNKNOWN")
    ]
    text = render(outcome)
    assert "## Confirmations not applied" in text
    assert (
        "- H-MN-06: UNKNOWN, confirmation by enterprise owner (@octo-owner) on 2026-06-01 until 2027-06-01: from the personal layer"
        in text
    )


def test_expired_confirmation_lists_expired():
    config = _config(confirm={"H-MN-07": _confirm(day="2025-01-01", until="2026-12-11")})
    outcome = combine(_selection("self-admin"), [], config, TODAY)
    assert _row(outcome, "H-MN-07").status == "UNKNOWN"
    assert outcome.unconfirmed == [
        {
            "id": "H-MN-07",
            "by": "enterprise owner (@octo-owner)",
            "date": "2025-01-01",
            "until": "2026-12-11",
            "reason": "expired",
            "status": "UNKNOWN",
        }
    ]
    assert "expired; confirm it again" in render(outcome)
    # It still holds on its `until` day.
    holding, _ = active_confirmation("H-MN-07", config, {"confirmable": True}, date(2026, 12, 11))
    assert holding is not None


def test_confirmation_of_non_confirmable_measure_refused():
    config = _config(confirm={"H-BR-01": _confirm()})
    outcome = combine(_selection("self-admin"), [], config, TODAY)
    row = _row(outcome, "H-BR-01")
    assert (row.status, row.confirmation) == ("UNKNOWN", None)
    assert [(u["id"], u["reason"]) for u in outcome.unconfirmed] == [("H-BR-01", "not confirmable")]
    assert "cannot be confirmed by hand" in render(outcome)


def test_confirmation_without_by_refused():
    for by in (None, "  "):
        config = _config(confirm={"H-MN-06": _confirm(by=by)})
        outcome = combine(_selection("self-admin"), [], config, TODAY)
        assert _row(outcome, "H-MN-06").status == "UNKNOWN"
        assert [(u["id"], u["reason"], u["by"]) for u in outcome.unconfirmed] == [
            ("H-MN-06", "missing by", None)
        ]


def test_until_defaults_to_one_year():
    config = _config(confirm={"H-MN-06": _confirm(day="2025-12-12")})
    holding, problem = active_confirmation("H-MN-06", config, {"confirmable": True}, TODAY)
    assert problem is None
    assert holding == {"by": "enterprise owner (@octo-owner)", "date": "2025-12-12", "until": "2026-12-12"}
    holding, problem = active_confirmation("H-MN-06", config, {"confirmable": True}, date(2026, 12, 13))
    assert holding is None and problem is not None and problem["reason"] == "expired"


@pytest.mark.parametrize(
    ("setting", "reason"),
    [
        ({"github_enterprise": False}, "not on GitHub Enterprise Cloud"),
        ({"owner_type": "user"}, "owned by a user account"),
        ({"owner_type": "user", "github_enterprise": True}, "owned by a user account"),
    ],
)
def test_github_measures_not_applicable_without_enterprise(setting, reason):
    outcome = combine(_selection("self-admin"), [], _config(**setting), TODAY)
    for measure_id in ("H-MN-06", "H-MN-07"):
        row = _row(outcome, measure_id)
        assert row.status == "PASS"
        assert row.evidence.startswith("nothing to check: ")
        assert reason in row.evidence
    assert _row(outcome, "H-MN-01").status == "UNKNOWN"


@pytest.mark.parametrize("setting", [{}, {"github_enterprise": True}, {"owner_type": "organization"}])
def test_github_measures_stay_unknown_when_enterprise_may_apply(setting):
    outcome = combine(_selection("self-admin"), [], _config(**setting), TODAY)
    assert {_row(outcome, m).status for m in ("H-MN-06", "H-MN-07")} == {"UNKNOWN"}


# --- statuses and order -------------------------------------------------------------


def test_measure_no_check_covered_is_unknown_with_what_to_confirm():
    outcome = combine(_selection("self-admin"), [], _config(), TODAY)
    assert {r.status for r in outcome.rows} == {"UNKNOWN"}
    first = outcome.rows[0]
    assert first.evidence == NOT_CHECKED
    assert first.confirm  # the catalogue's `detect` text


def test_external_measure_no_check_covered_is_marked_as_checked_outside():
    selection = _selection("self-admin")
    external = [m["id"] for m in selection["measures"] if m["check_kind"][0] == "E"]
    assert external
    outcome = combine(selection, [], _config(), TODAY)
    by_id = {r.id: r for r in outcome.rows}
    assert {by_id[i].evidence for i in external} == {CHECKED_OUTSIDE}
    assert by_id["H-BR-01"].evidence == NOT_CHECKED


def test_rows_follow_the_priority_level_then_catalogue_order():
    outcome = combine(_selection("self-admin"), [], _config(), TODAY)
    priorities = [r.priority for r in outcome.rows]
    assert priorities == sorted(priorities)
    assert outcome.rows[0].id == "H-BR-01"
    critical = [r.id for r in outcome.rows if r.priority == 1]
    assert critical == [m["id"] for m in _selection("self-admin")["measures"] if m["priority"] == 1]


def test_priority_override_moves_a_measure_to_another_level():
    config = _config(priority_overrides={"H-BR-08": 3, "H-MN-05": "essential"})
    outcome = combine(_selection("self-admin"), [], config, TODAY)
    rows = {r.id: r for r in outcome.rows}
    assert (rows["H-BR-08"].priority, rows["H-BR-08"].priority_source) == (3, "override")
    assert (rows["H-MN-05"].priority, rows["H-MN-05"].level) == (2, "essential")


def test_commit_then_review_lowers_the_pr_review_measure_under_asf_only():
    br01 = next(m for m in measures() if m["id"] == "H-BR-01")
    ctr = _config(review_policy="ctr")
    assert effective_priority(br01, ctr, "asf") == (4, "ctr")
    assert effective_priority(br01, ctr, "self-admin") == (1, "catalogue")
    assert effective_priority(br01, _config(review_policy="rtc"), "asf") == (1, "catalogue")
    assert effective_priority(br01, _config(), "asf") == (1, "catalogue")


def test_commit_then_review_also_lowers_code_owner_review():
    br06 = next(m for m in measures() if m["id"] == "H-BR-06")
    assert effective_priority(br06, _config(review_policy="ctr"), "asf") == (4, "ctr")
    assert effective_priority(br06, _config(review_policy="rtc"), "asf") == (2, "catalogue")


def test_asf_priority_applies_under_asf_only():
    cc02 = next(m for m in measures() if m["id"] == "H-CC-02")
    assert effective_priority(cc02, _config(), "asf") == (5, "asf")
    assert effective_priority(cc02, _config(), "self-admin") == (3, "catalogue")
    assert effective_priority(cc02, _config(priority_overrides={"H-CC-02": 2}), "asf") == (2, "override")


def test_override_wins_over_the_review_policy():
    br01 = next(m for m in measures() if m["id"] == "H-BR-01")
    config = _config(review_policy="ctr", priority_overrides={"H-BR-01": 2})
    assert effective_priority(br01, config, "asf") == (2, "override")


@pytest.mark.parametrize(
    ("config", "inferred", "expected"),
    [
        ({}, None, (None, None, "none")),
        ({}, {"project_type": "publishing"}, (4, "publishing", "inferred")),
        ({"project_type": "quiet"}, {"project_type": "publishing"}, (2, "quiet", "recorded")),
        ({"project_type": "active", "target_level": 5}, None, (5, "active", "target_level")),
        ({"target_level": "essential"}, {"project_type": "infrastructure"}, (2, None, "target_level")),
    ],
)
def test_target_level_resolution(config, inferred, expected):
    target = resolve_target(_config(**config), inferred)
    assert (target.priority, target.project_type, target.source) == expected


def test_measures_beyond_the_target_are_listed_apart_and_requested_from_no_one():
    gaps = [{"id": "H-BR-01", "status": "GAP"}, {"id": "H-BR-08", "status": "GAP"}]
    outcome = combine(_selection("delegated"), _records("api", gaps), _config(project_type="active"), TODAY)
    text = render(outcome)
    head, beyond = text.split("## Beyond the target level")
    assert "| H-BR-01 | 1 critical | GAP |" in head
    assert "H-BR-08 (5 exemplary, GAP)" in beyond
    asked = {r.id for rows in requests(outcome).values() for r in rows}
    assert "H-BR-01" in asked and "H-BR-08" not in asked


def test_summary_explains_the_project_type_and_the_levels():
    outcome = combine(_selection("self-admin"), [], _config(), TODAY, {"project_type": "publishing"})
    text = render(outcome)
    assert "Project type: **publishing**" in text
    assert "not recorded yet" in text
    assert "Target level: **advanced** (priorities 1 to 4" in text
    for name in ("critical", "essential", "standard", "advanced", "exemplary"):
        assert f"**{name}**:" in text


def test_summary_without_a_type_keeps_everything_in_scope():
    outcome = combine(_selection("self-admin"), [], _config(), TODAY)
    text = render(outcome)
    assert "every measure is treated as in scope" in text
    assert "## Beyond the target level" not in text


def test_asf_summary_asks_for_the_review_policy_until_it_is_recorded():
    unrecorded = render(combine(_selection("asf"), [], _config(), TODAY))
    assert "Review policy not recorded" in unrecorded
    assert "H-BR-01 is shown as critical, and would be advanced under commit-then-review" in unrecorded
    ctr = render(combine(_selection("asf"), [], _config(review_policy="ctr"), TODAY))
    assert "commit-then-review (`review_policy: ctr`), so H-BR-01 is advanced; H-BR-06 is advanced" in ctr
    other = render(combine(_selection("self-admin"), [], _config(review_policy="ctr"), TODAY))
    assert "Review policy" not in other


def test_same_measure_from_two_checks_keeps_the_less_favourable_status():
    records = _records("files", [{"id": "H-BR-01", "status": "PASS", "evidence": "a"}]) + _records(
        "api", [{"id": "H-BR-01", "status": "GAP", "evidence": "b"}]
    )
    outcome = combine(_selection("self-admin"), records, _config(), TODAY)
    row = next(r for r in outcome.rows if r.id == "H-BR-01")
    assert (row.status, row.evidence, row.source) == ("GAP", "b", "api")
    assert any("more than one check" in w for w in outcome.warnings)


def test_measure_outside_the_selection_is_ignored_with_a_warning():
    records = _records("files", [{"id": "H-ASF-01", "status": "GAP"}])
    outcome = combine(_selection("self-admin"), records, _config(), TODAY)
    assert all(r.id != "H-ASF-01" for r in outcome.rows)
    assert any("H-ASF-01" in w for w in outcome.warnings)


def test_confirm_is_kept_only_for_unknown():
    records = _records(
        "api",
        [
            {"id": "H-BR-01", "status": "GAP", "evidence": "x", "confirm": "ignored"},
            {"id": "H-BR-02", "status": "UNKNOWN", "evidence": "403", "confirm": "the ruleset bypass list"},
        ],
    )
    outcome = combine(_selection("self-admin"), records, _config(), TODAY)
    by_id = {r.id: r for r in outcome.rows}
    assert by_id["H-BR-01"].confirm == ""
    assert by_id["H-BR-02"].confirm == "the ruleset bypass list"


# --- result files -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"schema": 2, "profile": "self-admin", "source": "api", "results": []}, "schema"),
        ({"schema": 1, "profile": "delegated", "source": "api", "results": []}, "profile"),
        ({"schema": 1, "profile": "self-admin", "source": "web", "results": []}, "source"),
        ({"schema": 1, "profile": "self-admin", "source": "api", "results": {}}, "not a list"),
        (
            {
                "schema": 1,
                "profile": "self-admin",
                "source": "api",
                "results": [{"id": "H-BR-01", "status": "OPTED-OUT"}],
            },
            "PASS, GAP or UNKNOWN",
        ),
        ({"schema": 1, "profile": "self-admin", "source": "api", "results": [{"status": "PASS"}]}, "no `id`"),
    ],
)
def test_result_file_is_refused_when_not_of_the_shared_shape(tmp_path, data, message):
    path = _write(tmp_path / "r.json", data)
    with pytest.raises(InputError, match=message):
        load_results(path, "self-admin")


def test_result_file_records_carry_their_source(tmp_path):
    path = _write(
        tmp_path / "r.json", _result_file("self-admin", "files", [{"id": "H-WF-04", "status": "PASS"}])
    )
    assert load_results(path, "self-admin") == [{"id": "H-WF-04", "status": "PASS", "source": "files"}]


# --- requests -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("route", "recipient"),
    [
        ("INFRA ticket", "INFRA"),
        ("Workflow PR; secret removal through an INFRA ticket", "INFRA"),
        ("Draft a request to the repository admins for the ruleset", "the repository admins"),
        ("Draft a request to the registry package owners", "the registry package owners"),
        ("Review the admin list with the organisation admins", "the organisation admins"),
        ("Workflow PR", None),
        ("Ruleset through the API", None),
        (None, None),
    ],
)
def test_request_recipient(route, recipient):
    assert request_recipient(route) == recipient


def test_requests_under_delegated_go_to_the_repository_admins():
    records = _records(
        "api",
        [
            {"id": "H-BR-01", "status": "GAP", "evidence": "no ruleset"},
            {
                "id": "H-WF-14",
                "status": "UNKNOWN",
                "evidence": "403",
                "confirm": "Actions may not approve PRs",
            },
            {"id": "H-WF-04", "status": "GAP", "evidence": "workflow"},
        ],
    )
    outcome = combine(_selection("delegated"), records, _config(), TODAY)
    grouped = requests(outcome)
    admins = [r.id for r in grouped["the repository admins"]]
    assert admins[0] == "H-BR-01"
    assert "H-WF-14" in admins
    assert all(r.id != "H-WF-04" for rows in grouped.values() for r in rows)
    text = render(outcome, admin_contact="#platform-team")
    assert "### To the repository admins" in text
    assert "- H-WF-14: please confirm Actions may not approve PRs" in text
    assert "Channel: #platform-team." in text


def test_requests_under_asf_go_to_infra():
    records = _records("api", [{"id": "H-WF-14", "status": "GAP", "evidence": "on"}])
    outcome = combine(_selection("asf"), records, _config(), TODAY)
    assert set(requests(outcome)) == {"INFRA"}
    assert "H-WF-14" in [r.id for r in requests(outcome)["INFRA"]]
    assert "### To INFRA" in render(outcome, admin_contact="INFRA Jira")


def test_passing_and_opted_out_measures_need_no_request():
    records = _records("api", [{"id": "H-BR-01", "status": "PASS"}, {"id": "H-WF-14", "status": "GAP"}])
    config = _config(opt_out={"H-WF-14": {"reason": "not used", "until": None, "personal": False}})
    outcome = combine(_selection("delegated"), records, config, TODAY)
    ids = [r.id for rows in requests(outcome).values() for r in rows]
    assert "H-BR-01" not in ids
    assert "H-WF-14" not in ids


@pytest.mark.parametrize("profile", ["self-admin", "delegated"])
def test_summary_outside_asf_names_no_asf_system(profile):
    outcome = combine(_selection(profile), [], _config(), TODAY)
    text = render(outcome, admin_contact="INFRA Jira")
    for term in ASF_TERMS:
        assert term not in text, f"{term} in the {profile} summary"


# --- rendering ----------------------------------------------------------------------


def test_summary_table_counts_per_category():
    records = _records(
        "files",
        [{"id": "H-WF-04", "status": "PASS"}, {"id": "H-WF-01", "status": "GAP", "evidence": "ci.yml:3"}],
    )
    config = _config(opt_out={"H-WF-02": {"reason": "r", "until": None, "personal": False}})
    outcome = combine(_selection("self-admin"), records, config, TODAY)
    wf = outcome.counts("WF")
    assert (wf["PASS"], wf["GAP"], wf["OPTED-OUT"]) == (1, 1, 1)
    text = render(outcome)
    total = sum(outcome.counts().values())
    assert total == len(outcome.rows)
    assert f"| H-WF | 1 | 1 | {wf['UNKNOWN']} | 1 |" in text
    assert "| H-WF-01 | 1 critical | GAP |" in text
    assert "| H-WF-04 | PASS" not in text


def test_cell_keeps_one_line_and_escapes_pipes():
    assert cell("a | b\nc") == "a \\| b c"
    assert len(cell("x" * 1000)) == 300


# --- command and state --------------------------------------------------------------


def _inputs(tmp_path: Path, profile: str = "self-admin") -> list[str]:
    selection = _write(tmp_path / "selection.json", _selection(profile))
    files = _write(
        tmp_path / "files.json",
        _result_file(profile, "files", [{"id": "H-WF-04", "status": "PASS", "evidence": "no trigger"}]),
    )
    api = _write(
        tmp_path / "api.json",
        _result_file(profile, "api", [{"id": "H-BR-01", "status": "GAP", "evidence": "no ruleset"}]),
    )
    config = _write(
        tmp_path / "config.json",
        {
            "ok": True,
            "config": _config(opt_out={"H-BR-08": {"reason": "r", "until": None, "personal": False}}),
        },
    )
    return [
        "--selection", str(selection),
        "--results", str(files), str(api),
        "--config", str(config),
        "--today", "2026-12-12",
        "--now", NOW,
    ]  # fmt: skip


def test_command_records_the_state_the_preflight_reads(tmp_path, project, capsys):
    out = tmp_path / "summary.json"
    code = main([*_inputs(tmp_path), "--project-root", str(project), "--out", str(out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert printed.startswith("# Repository hardening: self-admin")
    summary = json.loads(out.read_text(encoding="utf-8"))
    state_path = Path(summary["state"]["written"])
    assert state_path == project / ".git" / "apache-magpie" / "repo-health-state.json"

    rhs = state_module(preflight_dir())
    state = rhs.load(project)
    block = state["hardening"]
    assert block["last_checked_at"] == "2026-12-12T15:40:00Z"
    assert block["catalogue_version"] == "1"
    assert block["inputs_fingerprint"] == rhs.inputs_fingerprint(project)
    assert block["results"]["H-BR-01"] == "GAP"
    assert block["results"]["H-WF-04"] == "PASS"
    assert block["results"]["H-BR-08"] == "OPTED-OUT"
    assert len(block["results"]) == len(summary["results"])

    from setup_preflight.repo_hardening import gap_count

    assert gap_count(state) == summary["counts"]["GAP"] == summary["state"]["gap_count"] == 1
    due, _ = rhs.is_due(state, 28, rhs.inputs_fingerprint(project), datetime(2026, 12, 13, tzinfo=UTC))
    assert due is False


def test_command_keeps_the_suggestion_time_of_an_earlier_state(tmp_path, project):
    rhs = state_module(preflight_dir())
    rhs.save(project, rhs.record_suggestion(rhs.empty_state(), datetime(2026, 12, 1, tzinfo=UTC)))
    assert main([*_inputs(tmp_path), "--project-root", str(project)]) == 0
    block = rhs.load(project)["hardening"]
    assert block["last_suggested_at"] == "2026-12-01T00:00:00Z"
    assert block["last_checked_at"] == "2026-12-12T15:40:00Z"


def test_unusable_state_file_is_left_alone_and_named(tmp_path, project):
    path = project / ".git" / "apache-magpie" / "repo-health-state.json"
    path.parent.mkdir(parents=True)
    path.write_text("not json", encoding="utf-8")
    markdown, summary, code = run([*_inputs(tmp_path), "--project-root", str(project)])
    assert code == 0
    assert summary["state"]["written"] is None
    assert "not valid JSON" in summary["state"]["error"]
    assert "the state was not recorded" in markdown
    assert path.read_text(encoding="utf-8") == "not json"


def test_config_with_errors_stops_the_command(tmp_path, project, capsys):
    args = _inputs(tmp_path)
    _write(tmp_path / "config.json", {"ok": False, "errors": ["x"], "config": {}})
    assert main([*args, "--project-root", str(project)]) == 1
    assert "has errors" in capsys.readouterr().err
    assert not (project / ".git" / "apache-magpie").exists()


def test_missing_preflight_dir_is_an_input_error(tmp_path, project):
    _, summary, code = run(
        [*_inputs(tmp_path), "--project-root", str(project), "--preflight-dir", str(tmp_path)]
    )
    assert code == 1
    assert "--preflight-dir" in summary["errors"][0]


def _user_preflight(home: Path) -> Path:
    """A per-user checker directory under *home*, as the pre-flight installs it."""
    directory = home / ".cache" / "apache-magpie" / "preflight"
    module = directory / "setup_preflight" / "repo_health_state.py"
    module.parent.mkdir(parents=True)
    module.write_text("", encoding="utf-8")
    return directory


def test_preflight_dir_falls_back_to_the_per_user_checker(tmp_path, monkeypatch):
    # A marketplace install has no plugins/magpie-setup/skills/setup beside the tool.
    monkeypatch.setattr(results_module, "_PREFLIGHT_CANDIDATES", ())
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    expected = _user_preflight(tmp_path)
    assert preflight_dir() == expected


def test_preflight_dir_names_both_places_when_nothing_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(results_module, "_PREFLIGHT_CANDIDATES", ())
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with pytest.raises(InputError) as error:
        preflight_dir()
    assert "plugins/magpie-setup/skills/setup" in str(error.value)
    assert "~/.cache/apache-magpie/preflight" in str(error.value)


def test_preflight_dir_without_a_resolvable_home_is_an_input_error(monkeypatch):
    def no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(results_module, "_PREFLIGHT_CANDIDATES", ())
    monkeypatch.setattr(Path, "home", no_home)
    with pytest.raises(InputError):
        preflight_dir()


def _framework_preflight(tmp_path: Path, monkeypatch) -> Path:
    """A framework layout beside a fake tool file, found through the first candidate."""
    root = tmp_path / "framework"
    module = root / "setup" / "setup_preflight" / "repo_health_state.py"
    module.parent.mkdir(parents=True)
    module.write_text("", encoding="utf-8")
    monkeypatch.setattr(results_module, "__file__", str(root / "tool" / "results.py"))
    monkeypatch.setattr(results_module, "_PREFLIGHT_CANDIDATES", ((1, "setup"),))
    return (root / "setup").resolve()


def test_framework_checker_wins_over_the_per_user_checker(tmp_path, monkeypatch):
    framework = _framework_preflight(tmp_path, monkeypatch)
    home = tmp_path / "home"
    _user_preflight(home)
    monkeypatch.setattr(Path, "home", lambda: home)
    assert preflight_dir() == framework


def test_framework_checker_is_found_when_home_cannot_be_resolved(tmp_path, monkeypatch):
    framework = _framework_preflight(tmp_path, monkeypatch)

    def no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", no_home)
    assert preflight_dir() == framework


def _layers():
    """The real ``setup_preflight.layers``, so the tool's lookup is checked against the installer's own."""
    if "setup_preflight.layers" not in sys.modules:
        state_module(preflight_dir())  # puts the framework's setup_preflight on sys.path
    return importlib.import_module("setup_preflight.layers")


def _project_install(root: Path) -> Path:
    """A checker installed for *root* the way ``setup config`` does: ``projects/<key>/`` with its ``root-id``."""
    layers = _layers()
    layers.record_root_identity(root)
    own = layers.project_checker_home(root)
    module = own / "setup_preflight" / "repo_health_state.py"
    module.parent.mkdir(parents=True)
    module.write_text("", encoding="utf-8")
    return own


@pytest.fixture()
def marketplace(tmp_path, monkeypatch):
    """No framework candidates, a fake home, and a project root; returns (home, root)."""
    home = tmp_path / "home"
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    _layers()  # before the framework candidates are emptied
    monkeypatch.setattr(results_module, "_PREFLIGHT_CANDIDATES", ())
    return home, root


def test_per_project_checker_is_found_when_there_is_no_shared_copy(marketplace):
    _, root = marketplace
    own = _project_install(root)
    assert preflight_dir(project_root=root) == own


def test_per_project_checker_wins_over_the_shared_one(marketplace):
    home, root = marketplace
    _user_preflight(home)
    own = _project_install(root)
    assert preflight_dir(project_root=root) == own
    assert preflight_dir() == home / ".cache" / "apache-magpie" / "preflight"


def test_per_project_checker_of_another_tree_at_the_same_path_is_ignored(marketplace):
    home, root = marketplace
    shared = _user_preflight(home)
    own = _project_install(root)
    (own / "root-id").write_text("1 2\n", encoding="utf-8")
    assert preflight_dir(project_root=root) == shared


def test_per_project_checker_without_a_root_id_is_ignored(marketplace):
    home, root = marketplace
    shared = _user_preflight(home)
    own = _project_install(root)
    (own / "root-id").unlink()
    assert preflight_dir(project_root=root) == shared


def test_per_project_checker_with_an_unreadable_root_id_is_ignored(marketplace):
    home, root = marketplace
    shared = _user_preflight(home)
    own = _project_install(root)
    (own / "root-id").write_bytes(b"\xff\xfe not utf-8")
    assert preflight_dir(project_root=root) == shared


def test_per_project_install_without_the_module_falls_through_to_the_shared_one(marketplace):
    home, root = marketplace
    shared = _user_preflight(home)
    own = _project_install(root)
    (own / "setup_preflight" / "repo_health_state.py").unlink()
    assert preflight_dir(project_root=root) == shared


def test_a_project_root_that_does_not_exist_uses_the_shared_checker(marketplace, tmp_path):
    home, _ = marketplace
    shared = _user_preflight(home)
    assert preflight_dir(project_root=tmp_path / "missing") == shared


def test_explicit_preflight_dir_is_not_replaced_by_the_per_project_checker(marketplace, tmp_path):
    _, root = marketplace
    _project_install(root)
    with pytest.raises(InputError):
        preflight_dir(tmp_path / "typo", root)


def test_explicit_preflight_dir_is_never_replaced_by_the_per_user_checker(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _user_preflight(home)
    monkeypatch.setattr(Path, "home", lambda: home)
    typo = tmp_path / "typo"
    with pytest.raises(InputError) as error:
        preflight_dir(typo)
    assert str(typo) in str(error.value)
    assert ".cache" not in str(error.value).split("; pass")[0]


def test_review_policy_answered_in_the_run_applies_and_asks_to_record_it(tmp_path, project):
    selection = _write(tmp_path / "selection.json", _selection("asf"))
    config = _write(tmp_path / "config.json", {"ok": True, "config": _config()})
    markdown, summary, code = run(
        [
            "--selection",
            str(selection),
            "--config",
            str(config),
            "--review-policy",
            "ctr",
            "--project-root",
            str(project),
            "--preflight-dir",
            str(preflight_dir()),
            "--now",
            NOW,
        ]
    )
    assert code == 0
    assert summary["review_policy"] == "ctr" and summary["review_policy_answered"] is True
    assert next(r for r in summary["results"] if r["id"] == "H-BR-01")["level"] == "advanced"
    assert "add `review_policy: ctr` to `repo-health-config.md`" in markdown


def test_recorded_review_policy_wins_over_an_answer(tmp_path, project):
    selection = _write(tmp_path / "selection.json", _selection("asf"))
    config = _write(tmp_path / "config.json", {"ok": True, "config": _config(review_policy="rtc")})
    _, summary, _ = run(
        [
            "--selection",
            str(selection),
            "--config",
            str(config),
            "--review-policy",
            "ctr",
            "--project-root",
            str(project),
            "--preflight-dir",
            str(preflight_dir()),
            "--now",
            NOW,
        ]
    )
    assert (summary["review_policy"], summary["review_policy_answered"]) == ("rtc", False)


def test_summary_and_state_carry_the_confirmed_release_branches(tmp_path, project):
    argv = _inputs(tmp_path)
    selection = {
        **_selection("self-admin"),
        "release_branches": ["v2-1-test", "release/1.x"],
        "release_branches_confirmed": True,
    }
    argv[argv.index("--selection") + 1] = str(_write(tmp_path / "selection.json", selection))
    out = tmp_path / "summary.json"
    assert main([*argv, "--project-root", str(project), "--out", str(out)]) == 0
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["release_branches"] == ["v2-1-test", "release/1.x"]
    state = state_module(preflight_dir()).load(project)
    assert results_module.recorded_release_branches(state) == ["v2-1-test", "release/1.x"]
    assert "hardening_branches" not in state["hardening"]


def test_summary_without_release_branches_is_an_empty_list(tmp_path, project):
    out = tmp_path / "summary.json"
    assert main([*_inputs(tmp_path), "--project-root", str(project), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["release_branches"] == []


def test_unconfirmed_run_keeps_the_recorded_release_branches(tmp_path, project):
    rhs = state_module(preflight_dir())
    rhs.save(project, {**rhs.empty_state(), results_module.BRANCHES_KEY: {"release_branches": ["v2-1-test"]}})
    assert main([*_inputs(tmp_path), "--project-root", str(project)]) == 0
    assert results_module.recorded_release_branches(rhs.load(project)) == ["v2-1-test"]


def test_confirmed_none_replaces_the_recorded_release_branches(tmp_path, project):
    rhs = state_module(preflight_dir())
    rhs.save(project, {**rhs.empty_state(), results_module.BRANCHES_KEY: {"release_branches": ["v2-1-test"]}})
    argv = _inputs(tmp_path)
    selection = {**_selection("self-admin"), "release_branches": [], "release_branches_confirmed": True}
    argv[argv.index("--selection") + 1] = str(_write(tmp_path / "selection.json", selection))
    assert main([*argv, "--project-root", str(project)]) == 0
    state = rhs.load(project)
    assert results_module.BRANCHES_KEY in state
    assert results_module.recorded_release_branches(state) == []
