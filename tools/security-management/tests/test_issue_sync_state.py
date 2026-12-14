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
"""`security-management issue-sync` Step 1 observations: disclosure window, staleness, 1g and 1h."""

import json
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main

NOW = "2026-10-19T12:00:00Z"


def ok(capsys, tmp_path: Path, command: str, data: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / f"{command}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-sync", command, "--input", str(path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    return out


# --- 1a: the disclosure window -----------------------------------------------


@pytest.mark.parametrize(
    ("created", "labels", "extra", "expected"),
    [
        (
            "2026-09-01T00:00:00Z",
            ["airflow"],
            {},
            {"overdue_for_disclosure": False, "approaching_window_end": False},
        ),
        (
            "2026-08-01T00:00:00Z",
            ["airflow"],
            {},
            {"overdue_for_disclosure": False, "approaching_window_end": True},
        ),
        (
            "2026-07-01T00:00:00Z",
            ["airflow"],
            {},
            {"overdue_for_disclosure": True, "grace_period_expired": False},
        ),
        (
            "2026-06-01T00:00:00Z",
            ["airflow", "pr merged"],
            {},
            {"overdue_for_disclosure": True, "grace_period_expired": True},
        ),
        (
            "2026-06-01T00:00:00Z",
            ["airflow", "fix released", "announced"],
            {},
            {"overdue_for_disclosure": False, "grace_period_expired": False},
        ),
        (
            "2026-09-01T00:00:00Z",
            ["airflow", "pr merged"],
            {"pre_announce_distributors": True},
            {"distributor_notify_pending": True},
        ),
        (
            "2026-09-01T00:00:00Z",
            ["airflow"],
            {"pre_announce_distributors": True},
            {"distributor_notify_pending": False},
        ),
        ("2026-08-01T00:00:00Z", ["airflow"], {"window_days": 60}, {"overdue_for_disclosure": True}),
    ],
)
def test_disclosure_flags(capsys, tmp_path, created, labels, extra, expected):
    out = ok(capsys, tmp_path, "disclosure", {"now": NOW, "created_at": created, "labels": labels, **extra})
    for key, value in expected.items():
        assert out[key] is value, key


def test_disclosure_age_and_expected_date(capsys, tmp_path):
    out = ok(capsys, tmp_path, "disclosure", {"now": NOW, "created_at": "2026-07-21T23:59:00Z", "labels": []})
    assert out["issue_age_days"] == 90
    assert out["overdue_for_disclosure"] is False
    assert out["expected_disclosure_by"] == "2026-11-02"


@pytest.mark.parametrize(
    ("extra", "deadline", "expired"),
    [
        ({}, "2026-04-15", False),
        ({"grace_period_days": None}, "2026-04-15", False),
        ({"grace_period_days": 0}, "2026-04-01", True),
        ({"grace_period_days": "0"}, "2026-04-01", True),
        ({"grace_period_days": 1}, "2026-04-02", True),
        ({"grace_period_days": 14}, "2026-04-15", False),
        ({"window_days": None}, "2026-04-15", False),
        ({"window_days": 0}, "2026-04-15", False),
        ({"window_days": "0"}, "2026-04-15", False),
        ({"window_days": -1}, "2026-04-15", False),
        ({"window_days": 1}, "2026-01-16", True),
        ({"window_days": 90}, "2026-04-15", False),
    ],
)
def test_disclosure_configured_days(capsys, tmp_path, extra, deadline, expired):
    out = ok(
        capsys,
        tmp_path,
        "disclosure",
        {
            "now": "2026-04-05T12:00:00Z",
            "created_at": "2026-01-01T09:00:00Z",
            "labels": ["pr merged"],
            **extra,
        },
    )
    assert out["expected_disclosure_by"] == deadline
    assert out["overdue_for_disclosure"] is True
    assert out["grace_period_expired"] is expired


@pytest.mark.parametrize("shipping", ["pr merged", "fix released"])
@pytest.mark.parametrize(
    ("window", "now", "expired"),
    [
        (90, "2026-04-01T12:00:00Z", False),
        (90, "2026-04-02T12:00:00Z", True),
        (1, "2026-01-02T12:00:00Z", False),
        (1, "2026-01-03T12:00:00Z", True),
    ],
)
def test_zero_grace_period_preserves_day_boundary(capsys, tmp_path, shipping, window, now, expired):
    out = ok(
        capsys,
        tmp_path,
        "disclosure",
        {
            "now": now,
            "created_at": "2026-01-01T09:00:00Z",
            "labels": [shipping],
            "window_days": window,
            "grace_period_days": 0,
        },
    )
    assert out["overdue_for_disclosure"] is expired
    assert out["grace_period_expired"] is expired


@pytest.mark.parametrize(
    ("labels", "overdue"),
    [
        ([], True),
        (["pr merged", "announced"], False),
        (["fix released", "announced - emails sent"], False),
    ],
)
def test_zero_grace_period_preserves_label_guards(capsys, tmp_path, labels, overdue):
    out = ok(
        capsys,
        tmp_path,
        "disclosure",
        {
            "now": "2026-04-05T12:00:00Z",
            "created_at": "2026-01-01T09:00:00Z",
            "labels": labels,
            "grace_period_days": 0,
            "pre_announce_distributors": True,
        },
    )
    assert out["overdue_for_disclosure"] is overdue
    assert out["grace_period_expired"] is False
    assert out["distributor_notify_pending"] is False


# --- 1c: reporter staleness --------------------------------------------------


@pytest.mark.parametrize(
    ("messages", "stale", "days"),
    [
        (
            [
                {"from_team": False, "at": "2026-09-01T00:00:00Z"},
                {"from_team": True, "at": "2026-10-01T00:00:00Z"},
            ],
            True,
            18,
        ),
        ([{"from_team": True, "at": "2026-10-10T00:00:00Z"}], False, 9),
        (
            [
                {"from_team": True, "at": "2026-09-01T00:00:00Z"},
                {"from_team": False, "at": "2026-09-05T00:00:00Z"},
            ],
            False,
            None,
        ),
        ([], False, None),
    ],
)
def test_staleness(capsys, tmp_path, messages, stale, days):
    out = ok(capsys, tmp_path, "staleness", {"now": NOW, "messages": messages})
    assert (out["stale"], out["days"]) == (stale, days)


@pytest.mark.parametrize(
    ("extra", "stale"),
    [
        ({}, False),
        ({"timeout_days": None}, False),
        ({"timeout_days": 0}, True),
        ({"timeout_days": "0"}, True),
        ({"timeout_days": 1}, False),
        ({"timeout_days": 14}, False),
    ],
)
def test_staleness_configured_timeout(capsys, tmp_path, extra, stale):
    out = ok(
        capsys,
        tmp_path,
        "staleness",
        {
            "now": "2026-04-05T12:00:00Z",
            "messages": [{"from_team": True, "at": "2026-04-04T23:59:00Z"}],
            **extra,
        },
    )
    assert (out["stale"], out["days"]) == (stale, 1)


@pytest.mark.parametrize(
    ("timeout", "now", "stale"),
    [
        (0, "2026-04-04T23:59:00Z", False),
        (0, "2026-04-05T00:00:00Z", True),
        (1, "2026-04-05T23:59:00Z", False),
        (1, "2026-04-06T00:00:00Z", True),
    ],
)
def test_staleness_timeout_day_boundary(capsys, tmp_path, timeout, now, stale):
    out = ok(
        capsys,
        tmp_path,
        "staleness",
        {
            "now": now,
            "messages": [{"from_team": True, "at": "2026-04-04T12:00:00Z"}],
            "timeout_days": timeout,
        },
    )
    assert out["stale"] is stale


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [
            {"from_team": True, "at": "2026-04-01T00:00:00Z"},
            {"from_team": False, "at": "2026-04-02T00:00:00Z"},
        ],
    ],
)
def test_zero_timeout_preserves_reporter_turn(capsys, tmp_path, messages):
    out = ok(capsys, tmp_path, "staleness", {"now": NOW, "messages": messages, "timeout_days": 0})
    assert (out["stale"], out["days"]) == (False, None)


# --- day setting coercion ---------------------------------------------------


@pytest.fixture(params=["window_days", "grace_period_days", "timeout_days"])
def day_setting(request):
    field = request.param
    data: dict[str, Any] = {"now": "2026-04-05T12:00:00Z"}
    if field == "timeout_days":
        data["messages"] = [{"from_team": True, "at": "2026-04-04T12:00:00Z"}]
        return "staleness", field, data
    data.update(created_at="2026-01-01T09:00:00Z", labels=["pr merged"])
    return "disclosure", field, data


@pytest.mark.parametrize("value", ["", [], {}], ids=["empty-string", "empty-list", "empty-object"])
def test_issue_sync_refuses_empty_day_inputs(capsys, tmp_path, day_setting, value):
    command, field, data = day_setting
    path = tmp_path / "input.json"
    path.write_text(json.dumps({**data, field: value}), encoding="utf-8")
    code = main(["issue-sync", command, "--input", str(path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 2
    assert out["ok"] is False
    assert isinstance(out["refused"], str) and out["refused"]


# --- 1g: closed announced trackers -------------------------------------------


def closed(**data):
    return {"cve_id": "CVE-2026-1", "cve_org_state": "PUBLISHED", "body": "", "comments": [], **data}


def team(body, association="COLLABORATOR", login="maya"):
    return {"body": body, "authorAssociation": association, "author": {"login": login}}


@pytest.mark.parametrize(
    ("data", "move"),
    [
        (closed(), "notify"),
        (
            closed(
                comments=[team("Sync 2026-10-01 — CVE-published reporter notification drafted")],
                notification_sent_on_thread=True,
            ),
            "already_notified",
        ),
        (closed(cve_org_state="RESERVED"), "wait"),
        (closed(cve_org_state="REJECTED"), "blocker"),
        (closed(lookup_failed=True), "retry"),
        (closed(cve_id=""), "skip"),
    ],
)
def test_cve_org_state(capsys, tmp_path, data, move):
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["cve_org"] == move
    assert bool(out["blockers"]) is (move == "blocker")


@pytest.mark.parametrize(
    ("data", "pending"),
    [
        (closed(public_advisory_url="https://lists.apache.org/thread/x"), True),
        (closed(public_advisory_url=""), False),
        (
            closed(
                public_advisory_url="u",
                comments=[team("- [x] <!-- apache-magpie: security-pages-checklist v1 --> pages")],
            ),
            False,
        ),
        (
            closed(
                public_advisory_url="u",
                comments=[team("- [ ] <!-- apache-magpie: security-pages-checklist v1 --> pages")],
            ),
            True,
        ),
        (
            closed(
                public_advisory_url="u",
                comments=[team("<!-- apache-magpie: security-pages-reminder v1 -->\nplease")],
            ),
            False,
        ),
    ],
)
def test_security_pages_reminder(capsys, tmp_path, data, pending):
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["security_pages_reminder_pending"] is pending
    assert out["advisory_records"] == "not_configured"


def test_no_reminder_without_a_security_page(capsys, tmp_path):
    out = ok(
        capsys,
        tmp_path,
        "closed-announced",
        closed(public_advisory_url="https://lists.apache.org/thread/x", security_pages_configured=False),
    )
    assert out["security_pages_reminder_pending"] is False
    assert out["security_pages"] == "not_configured"


def test_reminder_kept_when_the_page_flag_is_absent_or_true(capsys, tmp_path):
    for flag in ({}, {"security_pages_configured": True}):
        out = ok(capsys, tmp_path, "closed-announced", closed(public_advisory_url="u", **flag))
        assert out["security_pages_reminder_pending"] is True
        assert "security_pages" not in out


@pytest.mark.parametrize(
    ("data", "step"),
    [
        (closed(advisory_records_configured=True), "run_planner"),
        (closed(advisory_records_configured=True, cve_org_state="RESERVED"), "waiting_for_cve_org"),
        (
            closed(
                advisory_records_configured=True,
                comments=[team("<!-- apache-magpie: advisory-records v1 -->")],
            ),
            "recheck",
        ),
        (
            closed(
                advisory_records_configured=True,
                cve_org_state="RESERVED",
                comments=[team("<!-- apache-magpie: advisory-records v1 -->")],
            ),
            "done",
        ),
        (closed(advisory_records_configured=True, planner_exit=0, planner_result="proposed"), "pending"),
        (
            closed(advisory_records_configured=True, planner_exit=0, planner_result="unchanged"),
            "already_recorded",
        ),
        (closed(advisory_records_configured=True, planner_exit=4), "pending_checkout"),
        (
            closed(advisory_records_configured=True, planner_exit=3, planner_reason="page cannot be parsed"),
            "refused",
        ),
        (closed(advisory_records_configured=True, planner_exit=2), "config_error"),
    ],
)
def test_advisory_records(capsys, tmp_path, data, step):
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == step
    assert out["security_pages_reminder_pending"] is False


_PR = "https://github.com/example/server-site/pull/12"
_RECORDED = (
    f"<!-- apache-magpie: advisory-records v1 -->\nOpened {_PR} to add `security/CVE-2026-00001.json`."
)


def pr_mode(**kw):
    return closed(advisory_records_configured=True, advisory_records_publish="pull-request", **kw)


@pytest.mark.parametrize(
    ("data", "step", "pr_url"),
    [
        # No comment yet: look for a pull request opened earlier, then run the planner.
        (pr_mode(), "find_pr", None),
        (pr_mode(cve_org_state="RESERVED"), "waiting_for_cve_org", None),
        (pr_mode(records_pr_state="NONE"), "run_planner", None),
        (pr_mode(records_pr_state="NONE", planner_exit=0, planner_result="proposed"), "pending", None),
        (pr_mode(records_pr_lookup_failed=True), "retry_pr_lookup", None),
        # Found by its branch but never recorded: record it, propose no second one.
        (pr_mode(records_pr_state="OPEN", records_pr_url=_PR), "record_pr", _PR),
        (pr_mode(records_pr_state="merged", records_pr_url=_PR), "record_pr", _PR),
        # Only a closed one and no comment (the team removed it to try again): the planner decides.
        (pr_mode(records_pr_state="CLOSED", records_pr_url=_PR), "run_planner", None),
        # Recorded: follow the pull request until it merges.
        (pr_mode(comments=[team(_RECORDED)]), "check_pr", _PR),
        (pr_mode(comments=[team(_RECORDED)], records_pr_state="OPEN"), "pr_open", _PR),
        (pr_mode(comments=[team(_RECORDED)], records_pr_state="MERGED"), "pr_merged", _PR),
        (pr_mode(comments=[team(_RECORDED)], records_pr_state="CLOSED"), "pr_closed", _PR),
        (pr_mode(comments=[team(_RECORDED)], records_pr_lookup_failed=True), "retry_pr_lookup", _PR),
        (
            pr_mode(
                comments=[team(_RECORDED), team("<!-- apache-magpie: advisory-records-merged v1 -->\ndone")]
            ),
            "recheck",
            None,
        ),
        # Recorded at announcement, merged before cve.org lists it: nothing to check yet.
        (
            pr_mode(
                cve_org_state="RESERVED",
                comments=[team(_RECORDED), team("<!-- apache-magpie: advisory-records-merged v1 -->\ndone")],
            ),
            "done",
            None,
        ),
        # Recorded at announcement, pull request still open while cve.org has not caught up.
        (
            pr_mode(cve_org_state="RESERVED", comments=[team(_RECORDED)], records_pr_state="OPEN"),
            "pr_open",
            _PR,
        ),
        # A direct-mode comment (no pull request in it) still means done after a switch to pull requests.
        (
            pr_mode(comments=[team("<!-- apache-magpie: advisory-records v1 -->\nCommitted.")]),
            "recheck",
            None,
        ),
    ],
)
def test_advisory_records_pull_request(capsys, tmp_path, data, step, pr_url):
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == step
    assert out.get("records_pr_url") == pr_url
    assert out["security_pages_reminder_pending"] is False
    assert bool(out["blockers"]) is (step == "pr_closed")


_MERGED = team("<!-- apache-magpie: advisory-records-merged v1 -->\ndone")


@pytest.mark.parametrize(
    ("extra", "step", "noted"),
    [
        ({"site_recheck": "unchanged"}, "recheck_unchanged", "matches"),
        ({"site_recheck": "differs"}, "refresh", None),
        ({"site_recheck": "failed"}, "retry_recheck", "could not be read"),
    ],
)
def test_the_site_record_is_checked_once_cve_org_publishes(capsys, tmp_path, extra, step, noted):
    data = pr_mode(**{"comments": [team(_RECORDED), _MERGED], **extra})
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == step
    if noted:
        assert noted in out["note"]


def test_the_recheck_marker_ends_the_check(capsys, tmp_path):
    """Once the unchanged result is recorded, the site is never read again."""
    recorded = team("<!-- apache-magpie: advisory-records-recheck v1 -->\nunchanged")
    data = pr_mode(comments=[team(_RECORDED), _MERGED, recorded])
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == "done"
    outsider = team(
        "<!-- apache-magpie: advisory-records-recheck v1 -->", association="NONE", login="reporter"
    )
    data = pr_mode(comments=[team(_RECORDED), _MERGED, outsider])
    assert ok(capsys, tmp_path, "closed-announced", data)["advisory_records"] == "recheck"


def test_an_entry_the_check_cannot_compare_is_never_unchanged(capsys, tmp_path):
    data = pr_mode(comments=[team(_RECORDED), _MERGED], site_recheck="unverified")
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == "recheck_unverified"
    assert any("compare it by hand" in b for b in out["blockers"])


_REFRESH_PR = "https://github.com/example/server-site/pull/31"
_REFRESHED = team(f"<!-- apache-magpie: advisory-records-refresh v1 -->\nOpened {_REFRESH_PR}.")


@pytest.mark.parametrize(
    ("extra", "step", "url_key"),
    [
        ({}, "check_refresh_pr", "refresh_pr_url"),
        ({"refresh_pr_state": "OPEN"}, "refresh_pr_open", "refresh_pr_url"),
        ({"refresh_pr_state": "merged"}, "refresh_pr_merged", "refresh_pr_url"),
        ({"refresh_pr_state": "CLOSED"}, "refresh", "refresh_pr_closed_url"),
        ({"refresh_pr_lookup_failed": True}, "retry_refresh_lookup", "refresh_pr_url"),
    ],
)
def test_a_refresh_pull_request_is_followed_until_it_merges(capsys, tmp_path, extra, step, url_key):
    data = pr_mode(comments=[team(_RECORDED), _MERGED, _REFRESHED], **extra)
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == step
    assert out[url_key] == _REFRESH_PR
    if step == "refresh":
        assert out["refresh_attempt"] == 2


def test_the_refresh_merged_marker_or_a_direct_refresh_ends_the_check(capsys, tmp_path):
    merged = team("<!-- apache-magpie: advisory-records-refresh-merged v1 -->\ndone")
    data = pr_mode(comments=[team(_RECORDED), _MERGED, _REFRESHED, merged], refresh_pr_state="OPEN")
    assert ok(capsys, tmp_path, "closed-announced", data)["advisory_records"] == "done"
    direct = team("<!-- apache-magpie: advisory-records-refresh v1 -->\nCommitted.")
    data = closed(
        advisory_records_configured=True,
        comments=[team("<!-- apache-magpie: advisory-records v1 -->"), direct],
    )
    assert ok(capsys, tmp_path, "closed-announced", data)["advisory_records"] == "done"


def test_the_latest_refresh_is_the_one_followed(capsys, tmp_path):
    second = "https://github.com/example/server-site/pull/32"
    again = team(f"<!-- apache-magpie: advisory-records-refresh v1 -->\nOpened {second}.")
    data = pr_mode(comments=[team(_RECORDED), _MERGED, _REFRESHED, again], refresh_pr_state="CLOSED")
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["refresh_pr_closed_url"] == second
    assert out["refresh_attempt"] == 3


def test_an_unknown_refresh_state_is_refused(capsys, tmp_path):
    path = tmp_path / "in.json"
    data = pr_mode(comments=[team(_RECORDED), _MERGED, _REFRESHED], refresh_pr_state="DRAFT")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["issue-sync", "closed-announced", "--input", str(path)]) == 2
    assert "refresh_pr_state" in json.loads(capsys.readouterr().out)["refused"]


def test_an_unknown_recheck_result_is_refused(capsys, tmp_path):
    path = tmp_path / "in.json"
    path.write_text(
        json.dumps(pr_mode(comments=[team(_RECORDED), _MERGED], site_recheck="maybe")), encoding="utf-8"
    )
    assert main(["issue-sync", "closed-announced", "--input", str(path)]) == 2
    assert "site_recheck" in json.loads(capsys.readouterr().out)["refused"]


def test_a_closed_unrecorded_pull_request_is_named(capsys, tmp_path):
    data = pr_mode(records_pr_state="CLOSED", records_pr_url=_PR, planner_exit=0, planner_result="proposed")
    out = ok(capsys, tmp_path, "closed-announced", data)
    assert out["advisory_records"] == "pending"
    assert out["records_pr_closed_url"] == _PR
    assert "records_pr_state" not in out


_BATCH_PR = "https://github.com/example/server-site/pull/18"


@pytest.mark.parametrize("pr_state", ["OPEN", "MERGED", "CLOSED"])
def test_trackers_recorded_by_one_batch_pull_request_each_follow_it(capsys, tmp_path, pr_state):
    """A batch adds several records in one pull request, and each tracker's comment names it.

    Every tracker follows the shared pull request on its own: none of them
    waits for another, and each gets its own merged comment once it merges.
    """
    step = {"OPEN": "pr_open", "MERGED": "pr_merged", "CLOSED": "pr_closed"}[pr_state]
    for record_id in ("CVE-2026-00001", "CVE-2026-00004"):
        comment = (
            "<!-- apache-magpie: advisory-records v1 -->\n"
            f"Opened {_BATCH_PR} to add `security/{record_id}.json`, with the other records announced the same day."
        )
        out = ok(
            capsys, tmp_path, "closed-announced", pr_mode(comments=[team(comment)], records_pr_state=pr_state)
        )
        assert out["advisory_records"] == step
        assert out["records_pr_url"] == _BATCH_PR


def test_a_recorded_pull_request_is_followed_in_direct_mode_too(capsys, tmp_path):
    data = closed(advisory_records_configured=True, comments=[team(_RECORDED)], records_pr_state="MERGED")
    assert ok(capsys, tmp_path, "closed-announced", data)["advisory_records"] == "pr_merged"


def test_direct_mode_never_looks_for_a_pull_request(capsys, tmp_path):
    data = closed(advisory_records_configured=True, records_pr_state="OPEN", records_pr_url=_PR)
    assert ok(capsys, tmp_path, "closed-announced", data)["advisory_records"] == "run_planner"


@pytest.mark.parametrize(
    "data",
    [
        pr_mode(records_pr_state="DRAFT", records_pr_url=_PR),
        pr_mode(records_pr_state="OPEN", records_pr_url="https://example.org/x"),
        pr_mode(records_pr_state="OPEN"),
        pr_mode(comments=[team(_RECORDED)], records_pr_state="NONE"),
    ],
)
def test_advisory_records_pull_request_refusals(capsys, tmp_path, data):
    path = tmp_path / "in.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-sync", "closed-announced", "--input", str(path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 2
    assert out["ok"] is False and out["refused"]


def test_pull_request_markers_count_only_from_the_team(capsys, tmp_path):
    outsider = team(_RECORDED, association="NONE", login="reporter")
    merged = team("<!-- apache-magpie: advisory-records-merged v1 -->", association="NONE", login="reporter")
    out = ok(capsys, tmp_path, "closed-announced", pr_mode(comments=[outsider, merged]))
    assert out["advisory_records"] == "find_pr"


# Report text lands in the body; the state markers are only ever written in comments.
_BODY_MARKERS = (
    "<!-- apache-magpie: advisory-records v1 -->\n"
    "\\<!-- apache-magpie: advisory-records v1 -->\n"
    "see <!-- apache-magpie: advisory-records v1 --> here\n"
    "- [x] <!-- apache-magpie: security-pages-checklist v1 --> pages\n"
    "Sync 2026-10-01 — CVE-published reporter notification drafted\n"
)


def test_markers_in_the_body_never_count(capsys, tmp_path):
    records = ok(
        capsys, tmp_path, "closed-announced", closed(body=_BODY_MARKERS, advisory_records_configured=True)
    )
    assert records["advisory_records"] == "run_planner"
    reminder = ok(capsys, tmp_path, "closed-announced", closed(body=_BODY_MARKERS, public_advisory_url="u"))
    assert reminder["security_pages_reminder_pending"] is True
    notified = ok(
        capsys, tmp_path, "closed-announced", closed(body=_BODY_MARKERS, notification_sent_on_thread=True)
    )
    assert notified["cve_org"] == "notify"


def test_the_records_marker_counts_only_as_a_comment_s_first_line(capsys, tmp_path):
    later = closed(
        advisory_records_configured=True,
        comments=[team("quoting: <!-- apache-magpie: advisory-records v1 -->")],
    )
    assert ok(capsys, tmp_path, "closed-announced", later)["advisory_records"] == "run_planner"


_NOTIFIED = "Sync 2026-10-01 — CVE-published reporter notification drafted"


@pytest.mark.parametrize(
    "comment",
    [
        team(_NOTIFIED, association="NONE", login="reporter"),
        team(_NOTIFIED, association="CONTRIBUTOR", login="reporter"),
        team(_NOTIFIED, association="MEMBER", login="org-member"),
        {"body": _NOTIFIED},
        _NOTIFIED,
    ],
)
def test_markers_from_outside_the_team_never_count(capsys, tmp_path, comment):
    data = closed(comments=[comment], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "notify"
    records = closed(
        advisory_records_configured=True,
        comments=[{**comment, "body": "<!-- apache-magpie: advisory-records v1 -->"}]
        if isinstance(comment, dict)
        else ["<!-- apache-magpie: advisory-records v1 -->"],
    )
    assert ok(capsys, tmp_path, "closed-announced", records)["advisory_records"] == "run_planner"


@pytest.mark.parametrize("association", ["OWNER", "COLLABORATOR"])
def test_a_team_association_counts(capsys, tmp_path, association):
    data = closed(comments=[team(_NOTIFIED, association=association)], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "already_notified"


@pytest.mark.parametrize(
    ("comment", "collaborators"),
    [
        ({"body": _NOTIFIED, "author_association": "COLLABORATOR", "user": {"login": "x"}}, []),
        ({"body": _NOTIFIED, "author_association": "MEMBER", "user": {"login": "maya"}}, ["maya"]),
        ({"id": 0, "author": "", "body": _NOTIFIED, "kind": "rollup"}, []),
    ],
)
def test_rest_comments_and_the_local_rollup_count(capsys, tmp_path, comment, collaborators):
    data = closed(comments=[comment], collaborators=collaborators, notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "already_notified"


def test_a_rest_comment_from_outside_the_team_does_not_count(capsys, tmp_path):
    comment = {"body": _NOTIFIED, "author_association": "NONE", "user": {"login": "reporter"}}
    data = closed(comments=[comment], collaborators=["maya"], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "notify"


def test_a_member_counts_when_listed_as_a_collaborator(capsys, tmp_path):
    comment = team(_NOTIFIED, association="MEMBER", login="maya")
    data = closed(comments=[comment], collaborators=["maya"], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "already_notified"


@pytest.mark.parametrize("author", ["maya", "@Maya"])
def test_a_plain_author_name_counts_when_listed(capsys, tmp_path, author):
    """Jira and local-files trackers give the author as a plain name."""
    comment = {"body": _NOTIFIED, "author": author}
    data = closed(comments=[comment], collaborators=["maya"], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "already_notified"


def test_a_listed_collaborator_counts_without_an_association(capsys, tmp_path):
    comment = {"body": _NOTIFIED, "author": {"login": "Maya"}}
    data = closed(comments=[comment], collaborators=["maya"], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", data)["cve_org"] == "already_notified"
    other = closed(comments=[comment], collaborators=["someone"], notification_sent_on_thread=True)
    assert ok(capsys, tmp_path, "closed-announced", other)["cve_org"] == "notify"


# --- 1h: release votes -------------------------------------------------------

VOTE = "[VOTE] Release Apache Airflow 3.2.3 from 3.2.3rc1"


def vote(messages, labels=("airflow", "pr merged"), milestone="Airflow 3.2.3", gating=True):
    return {"gating": gating, "labels": list(labels), "fix_milestone": milestone, "messages": messages}


@pytest.mark.parametrize(
    ("data", "in_progress"),
    [
        (vote([{"subject": VOTE, "url": "https://lists/t1"}]), True),
        (vote([{"subject": VOTE, "url": "https://lists/t1"}, {"subject": "[RESULT]" + VOTE}]), False),
        (vote([{"subject": "[VOTE] Release Apache Airflow 3.2.4 from 3.2.4rc1"}]), False),
        (vote([{"subject": VOTE}], labels=("airflow", "pr merged", "fix released")), False),
        (vote([{"subject": VOTE}], labels=("airflow", "cve allocated")), False),
        (vote([{"subject": VOTE}], gating=False), False),
        (vote([{"subject": VOTE}], milestone="Providers 2026-04-21"), False),
    ],
)
def test_release_vote(capsys, tmp_path, data, in_progress):
    out = ok(capsys, tmp_path, "release-vote", data)
    assert out["release_vote_in_progress"] is in_progress
    if in_progress:
        assert out["release_vote_thread_url"] == "https://lists/t1"


# --- 1d: the advisory archive URL gate ----------------------------------------

SUBJECT = "CVE-2026-12345: Apache Foo: path handling in the log viewer"
ADVISORY: dict[str, Any] = {
    "cve_id": "CVE-2026-12345",
    "advisory_list": "users@foo.apache.org",
    "mail_archive_url": "https://lists.apache.org",
    "url": "https://lists.apache.org/thread/abc123",
    "authorized_senders": ["rm@apache.org", "Sec Member <sec@apache.org>"],
    "thread": {
        "list": "<users.foo.apache.org>",
        "subject": SUBJECT,
        "from": "Release Manager <RM@apache.org>",
    },
}


def test_advisory_archive_accepts_the_advisory_thread(capsys, tmp_path) -> None:
    out = ok(capsys, tmp_path, "advisory-archive", ADVISORY)
    assert (out["accepted"], out["reasons"], out["requires_confirmation"]) == (True, [], True)
    assert out["list"] == "users@foo.apache.org"
    tagged = {
        **ADVISORY,
        "thread": {
            "list": "users@foo.apache.org",
            "subject": "[ANNOUNCE] CVE-2026-12345: Foo",
            "from": "sec@apache.org",
        },
    }
    assert ok(capsys, tmp_path, "advisory-archive", tagged)["accepted"] is True


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"thread": {"list": "dev@foo.apache.org", "subject": SUBJECT}}, "not on the public"),
        (
            {"thread": {"list": "<users.foo.apache.org>", "subject": "Re: CVE-2026-12345: Apache Foo"}},
            "advisory subject",
        ),
        (
            {"thread": {"list": "<users.foo.apache.org>", "subject": "Question about CVE-2026-12345"}},
            "advisory subject",
        ),
        (
            {"thread": {"list": "<users.foo.apache.org>", "subject": "CVE-2026-99999: Apache Foo"}},
            "advisory subject",
        ),
        ({"url": "https://example.org/thread/abc123"}, "configured archive"),
        ({"thread": {}}, "fetch the thread first"),
        ({"mail_archive_url": None}, "mail_archive_url is not configured"),
        (
            {
                "thread": {
                    "list": "<users.foo.apache.org>",
                    "subject": SUBJECT,
                    "from": '"rm@apache.org" <x@example.org>',
                }
            },
            "not from a release manager",
        ),
        (
            {
                "thread": {
                    "list": "<users.foo.apache.org>",
                    "subject": SUBJECT,
                    "from": "rm@apache.org, x@example.org",
                }
            },
            "who sent the root message",
        ),
        ({"authorized_senders": []}, "no authorized_senders"),
        (
            {"thread": {"list": "<users.foo.apache.org>", "subject": SUBJECT, "from": "someone@example.org"}},
            "not from a release manager",
        ),
        ({"thread": {"list": "<users.foo.apache.org>", "subject": SUBJECT}}, "who sent the root message"),
    ],
)
def test_advisory_archive_rejects_other_posts(capsys, tmp_path, change, reason) -> None:
    out = ok(capsys, tmp_path, "advisory-archive", {**ADVISORY, **change})
    assert out["accepted"] is False
    assert any(reason in r for r in out["reasons"]), out["reasons"]


def test_advisory_archive_refuses_without_a_list(capsys, tmp_path) -> None:
    path = tmp_path / "a.json"
    path.write_text(json.dumps({**ADVISORY, "advisory_list": ""}), encoding="utf-8")
    assert main(["issue-sync", "advisory-archive", "--input", str(path)]) != 0


# --- Step 1f: an open defense-in-depth tracker is no-CVE hardening work -------------------

HARDENING_PR = "https://github.com/apache/airflow/pull/65703"


def run(capsys, tmp_path: Path, command: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / f"{command}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-sync", command, "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


def hardening(capsys, tmp_path, labels, pr_state=None, **extra):
    data = {"number": 312, "state": "OPEN", "labels": labels, **extra}
    if pr_state:
        data["fix_pr"] = {"state": pr_state, "url": HARDENING_PR}
    return run(capsys, tmp_path, "hardening", data)


def test_hardening_pr_open_proposes_pr_created_and_no_cve_step(capsys, tmp_path):
    code, out = hardening(capsys, tmp_path, ["defense-in-depth", "airflow"], "OPEN")
    assert code == 0 and out["defense_in_depth"] is True
    assert (out["label_add"], out["label_remove"], out["pr_with_fix"]) == (["pr created"], [], HARDENING_PR)
    assert out["six_field_check"] is False
    assert "security-cve-allocate" in out["forbidden_steps"]
    assert any("release-manager" in step for step in out["forbidden_steps"])
    assert any("release gate" in step for step in out["forbidden_steps"])
    assert any("CVE JSON" in step for step in out["forbidden_steps"])
    assert "invalidate" not in out["next_step"]


def test_hardening_pr_merged_swaps_labels_and_proposes_the_landed_close(capsys, tmp_path):
    code, out = hardening(capsys, tmp_path, ["defense-in-depth", "pr created"], "MERGED")
    assert code == 0
    assert (out["label_add"], out["label_remove"]) == (["pr merged"], ["pr created"])
    assert out["six_field_check"] is False
    assert "`security-issue-invalidate 312 as defense-in-depth close`" in out["next_step"]
    # already swapped: nothing left but the close
    _, out = hardening(
        capsys, tmp_path, {"nodes": [{"name": "defense-in-depth"}, {"name": "pr merged"}]}, "MERGED"
    )
    assert (out["label_add"], out["label_remove"]) == ([], [])


def test_hardening_without_a_pr_points_at_the_fix_skill(capsys, tmp_path):
    _, out = hardening(capsys, tmp_path, ["defense-in-depth"])
    assert out["label_add"] == [] and "`security-issue-fix 312`" in out["next_step"]
    _, out = hardening(capsys, tmp_path, ["defense-in-depth", "pr created"], "CLOSED")
    assert out["label_add"] == [] and "another PR" in out["next_step"]
    assert out["label_remove"] == ["pr created"]
    _, out = hardening(capsys, tmp_path, ["defense-in-depth"], "CLOSED")
    assert out["label_remove"] == []


def test_hardening_is_off_for_a_closed_or_unlabelled_tracker(capsys, tmp_path):
    _, out = hardening(capsys, tmp_path, ["defense-in-depth", "pr merged"], "MERGED", state="CLOSED")
    assert out["defense_in_depth"] is False and out["forbidden_steps"] == []
    _, out = hardening(capsys, tmp_path, ["cve allocated", "pr created"], "MERGED")
    assert out["defense_in_depth"] is False
    code, out = hardening(capsys, tmp_path, ["defense-in-depth"], "DRAFT")
    assert code == 2 and "fix_pr.state" in out["refused"]
