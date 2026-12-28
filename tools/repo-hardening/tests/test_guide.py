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

"""Tests for ``repo_hardening.guide``: plan, reconcile and recap of a guided session."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from repo_hardening import guide
from repo_hardening.results import preflight_dir, state_module

NOW = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 22, 9, 30, 0, tzinfo=UTC)


def row(measure: str, priority: int, status: str = "GAP") -> dict:
    return {
        "id": measure,
        "category": measure.split("-")[1],
        "status": status,
        "priority": priority,
        "route": "apply",
    }


def summary(*rows: dict, target: int | None = 3) -> dict:
    return {
        "profile": "self-admin",
        "target": {"priority": target, "level": None, "project_type": "library", "source": "flag"},
        "review_policy": "rtc",
        "results": list(rows),
    }


def test_plan_orders_by_priority_category_id():
    plan, later = guide.build_plan(
        summary(row("H-WF-02", 1), row("H-BR-01", 1), row("H-DP-01", 3), row("H-SC-01", 1))
    )
    assert [item["id"] for item in plan] == ["H-BR-01", "H-WF-02", "H-SC-01", "H-DP-01"]
    assert plan[0] == {"id": "H-BR-01", "level": 1, "status": "pending"}
    assert later == []


def test_plan_excludes_pass_and_opted_out():
    plan, later = guide.build_plan(
        summary(row("H-BR-01", 1, "PASS"), row("H-BR-02", 1, "OPTED-OUT"), row("H-BR-03", 1, "UNKNOWN"))
    )
    assert [item["id"] for item in plan] == ["H-BR-03"]
    assert later == []


def test_beyond_target_goes_to_later():
    plan, later = guide.build_plan(summary(row("H-BR-01", 1), row("H-BR-08", 5)))
    assert [item["id"] for item in plan] == ["H-BR-01"]
    assert later == ["H-BR-08"]


def test_no_target_puts_everything_in_plan():
    plan, later = guide.build_plan(summary(row("H-BR-01", 1), row("H-BR-08", 5), target=None))
    assert [item["id"] for item in plan] == ["H-BR-01", "H-BR-08"]
    assert later == []


def test_new_session_block_is_valid_state():
    block = guide.new_session(summary(row("H-BR-01", 1), row("H-BR-08", 5)), "targeted", ["sha-pinning"], NOW)
    assert block["status"] == "active"
    assert block["pointer"] == "unasked"
    assert block["learning"] == {"depth": "targeted", "known_terms": ["sha-pinning"]}
    assert block["target_level"] == 3
    assert block["started_at"] == block["updated_at"] == "2026-12-21T10:00:00Z"
    rhs = state_module(preflight_dir())
    rhs.validate_guide(block)


def session(*rows: dict, target: int | None = 3) -> dict:
    return guide.new_session(summary(*rows, target=target), "brief", [], NOW)


def status_of(block: dict, measure: str) -> str:
    return next(item["status"] for item in block["plan"] if item["id"] == measure)


def test_reconcile_pass_becomes_verified():
    block = session(row("H-BR-01", 1))
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1, "PASS")), LATER)
    assert status_of(new, "H-BR-01") == "verified"
    assert any("H-BR-01" in line for line in changes)
    assert new["updated_at"] == "2026-12-22T09:30:00Z"


def test_reconcile_verified_gap_returns_pending():
    block = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", "verified", None, NOW)
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1)), LATER)
    item = new["plan"][0]
    assert item["status"] == "pending"
    assert item["note"]
    assert any("H-BR-01" in line for line in changes)


def test_reconcile_appends_new_gap_flagged_new():
    block = session(row("H-BR-01", 1))
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1), row("H-WF-02", 2)), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "H-WF-02"]
    assert new["plan"][1]["new"] is True
    assert any("H-WF-02" in line for line in changes)


def test_reconcile_drops_missing_measure_with_note():
    block = session(row("H-BR-01", 1), row("H-BR-02", 1))
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1)), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01"]
    assert any("H-BR-02" in line for line in changes)


def test_reconcile_drops_newly_opted_out_measure():
    block = session(row("H-BR-01", 1))
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1, "OPTED-OUT")), LATER)
    assert new["plan"] == []
    assert any("H-BR-01" in line for line in changes)


def test_reconcile_applied_still_gap_stays_applied():
    block = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", "applied", "PR 12", NOW)
    new, _ = guide.reconcile(block, summary(row("H-BR-01", 1)), LATER)
    assert status_of(new, "H-BR-01") == "applied"


def test_reconcile_keeps_skipped_and_opt_out_proposed():
    block = session(row("H-BR-01", 1), row("H-BR-02", 1))
    block = guide.mark(block, "H-BR-01", "skipped", None, NOW)
    block = guide.mark(block, "H-BR-02", "opt-out-proposed", None, NOW)
    new, _ = guide.reconcile(block, summary(row("H-BR-01", 1), row("H-BR-02", 1)), LATER)
    assert status_of(new, "H-BR-01") == "skipped"
    assert status_of(new, "H-BR-02") == "opt-out-proposed"


def test_reconcile_refreshes_summary_fields_and_stays_valid():
    block = session(row("H-BR-01", 1))
    fresh = summary(row("H-BR-01", 1), target=2)
    fresh["profile"] = "contributor"
    new, _ = guide.reconcile(block, fresh, LATER)
    assert new["profile"] == "contributor"
    assert new["target_level"] == 2
    assert new["audit_checked_at"] == "2026-12-22T09:30:00Z"
    state_module(preflight_dir()).validate_guide(new)


def test_reconcile_does_not_mutate_input():
    block = session(row("H-BR-01", 1))
    guide.reconcile(block, summary(row("H-BR-01", 1, "PASS")), LATER)
    assert status_of(block, "H-BR-01") == "pending"


def test_mark_sets_status_note_and_time():
    new = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", "applied", "PR 12", LATER)
    assert new["plan"][0]["status"] == "applied"
    assert new["plan"][0]["note"] == "PR 12"
    assert new["plan"][0]["at"] == "2026-12-22T09:30:00Z"
    assert new["updated_at"] == "2026-12-22T09:30:00Z"


def test_mark_unknown_id_raises():
    with pytest.raises(KeyError):
        guide.mark(session(row("H-BR-01", 1)), "H-BR-99", "applied", None, NOW)


def test_next_item_skips_done():
    block = session(row("H-BR-01", 1), row("H-BR-02", 1), row("H-BR-03", 1))
    block = guide.mark(block, "H-BR-01", "verified", None, NOW)
    block = guide.mark(block, "H-BR-02", "skipped", None, NOW)
    item = guide.next_item(block)
    assert item is not None
    assert item["id"] == "H-BR-03"
    block = guide.mark(block, "H-BR-03", "in_progress", None, NOW)
    item = guide.next_item(block)
    assert item is not None
    assert item["id"] == "H-BR-03"
    block = guide.mark(block, "H-BR-03", "applied", None, NOW)
    assert guide.next_item(block) is None


def test_recap_names_next_measure():
    block = session(row("H-BR-01", 1), row("H-BR-02", 1))
    block = guide.mark(block, "H-BR-01", "verified", None, NOW)
    text = guide.recap(block)
    assert "H-BR-02" in text
    assert "brief" in text
    assert "self-admin" in text
    assert "library" in text
    assert "verified: 1" in text
    assert "pending: 1" in text


def test_recap_when_nothing_left():
    block = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", "verified", None, NOW)
    assert "H-BR-01" not in guide.recap(block).split("Next")[-1]


def test_reconcile_lowered_target_moves_pending_and_skipped_to_later():
    block = session(row("H-BR-02", 3), row("H-BR-03", 3), row("H-BR-04", 1))
    block = guide.mark(block, "H-BR-02", "skipped", None, NOW)
    new, changes = guide.reconcile(
        block,
        summary(row("H-BR-02", 3), row("H-BR-03", 3), row("H-BR-04", 1), target=1),
        LATER,
    )
    assert [i["id"] for i in new["plan"]] == ["H-BR-04"]
    assert new["later"] == ["H-BR-02", "H-BR-03"]
    assert any("H-BR-02" in line and "later" in line for line in changes)


def test_reconcile_lowered_target_keeps_in_progress_with_its_note():
    block = session(row("H-BR-01", 3), row("H-BR-04", 1))
    block = guide.mark(block, "H-BR-01", "in_progress", "Branch pushed, PR not opened.", NOW)
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 3), row("H-BR-04", 1), target=1), LATER)
    kept = next(i for i in new["plan"] if i["id"] == "H-BR-01")
    assert (kept["status"], kept["note"]) == ("in_progress", "Branch pushed, PR not opened.")
    assert "H-BR-01" not in new["later"]
    assert any("H-BR-01" in line and "kept" in line for line in changes)
    state_module(preflight_dir()).validate_guide(new)


@pytest.mark.parametrize("status", ["in_progress", "applied", "verified", "opt-out-proposed"])
def test_defer_refuses_work_in_flight_or_done(status):
    block = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", status, None, NOW)
    with pytest.raises(ValueError, match=status):
        guide.defer(block, "H-BR-01", LATER)


def test_defer_accepts_skipped():
    block = guide.mark(session(row("H-BR-01", 1)), "H-BR-01", "skipped", None, NOW)
    assert guide.defer(block, "H-BR-01", LATER)["later"] == ["H-BR-01"]


def test_plan_order_tolerates_an_id_without_a_category():
    bogus = {**row("H-BR-01", 1), "id": "BOGUS", "category": None}
    new, _ = guide.reconcile(session(row("H-BR-01", 1)), summary(row("H-BR-01", 1), bogus), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "BOGUS"]


def test_reconcile_lowered_target_keeps_applied_and_opt_out_proposed():
    block = session(row("H-BR-01", 3), row("H-BR-02", 3))
    block = guide.mark(block, "H-BR-01", "applied", None, NOW)
    block = guide.mark(block, "H-BR-02", "opt-out-proposed", None, NOW)
    new, _ = guide.reconcile(block, summary(row("H-BR-01", 3), row("H-BR-02", 3), target=1), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "H-BR-02"]
    assert set(new["later"]).isdisjoint(i["id"] for i in new["plan"])


def test_reconcile_raised_target_joins_later_measure_in_order():
    block = session(row("H-BR-01", 1), row("H-WF-01", 3), target=1)
    assert block["later"] == ["H-WF-01"]
    new, _ = guide.reconcile(block, summary(row("H-BR-01", 1), row("H-WF-01", 3), target=3), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "H-WF-01"]
    assert new["plan"][1]["new"] is True
    assert new["later"] == []


def test_reconcile_refreshes_level_and_resorts():
    block = session(row("H-BR-01", 3), row("H-WF-01", 2))
    new, _ = guide.reconcile(block, summary(row("H-BR-01", 1), row("H-WF-01", 2)), LATER)
    assert [(i["id"], i["level"]) for i in new["plan"]] == [("H-BR-01", 1), ("H-WF-01", 2)]
    state_module(preflight_dir()).validate_guide(new)


# --- sessions saved before the audit, defer and pull ------------------------------


def test_new_session_without_summary_is_valid_and_empty():
    block = guide.new_session(None, "full", ["branch-ruleset"], NOW)
    assert block["plan"] == [] and block["later"] == [] and block["deferred"] == []
    for key in ("profile", "project_type", "target_level", "review_policy", "audit_checked_at"):
        assert block[key] is None
    assert block["learning"] == {"depth": "full", "known_terms": ["branch-ruleset"]}
    state_module(preflight_dir()).validate_guide(block)
    assert "not built yet" in guide.recap(block)


def test_new_session_keeps_the_given_pointer():
    assert guide.new_session(None, "brief", [], NOW, pointer="memory")["pointer"] == "memory"


def test_reconcile_on_an_empty_plan_appends_every_open_measure_within_target():
    block = guide.new_session(None, "brief", [], NOW)
    new, changes = guide.reconcile(
        block,
        summary(row("H-WF-02", 1), row("H-BR-01", 1), row("H-BR-08", 5), row("H-SC-01", 1, "PASS")),
        LATER,
    )
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "H-WF-02"]
    assert all(i["new"] for i in new["plan"])
    assert new["later"] == ["H-BR-08"]
    assert new["target_level"] == 3 and new["profile"] == "self-admin"
    assert len(changes) == 2
    state_module(preflight_dir()).validate_guide(new)


def test_defer_moves_item_to_later_and_records_it():
    block = guide.defer(session(row("H-BR-01", 1), row("H-WF-02", 1)), "H-BR-01", LATER)
    assert [i["id"] for i in block["plan"]] == ["H-WF-02"]
    assert block["later"] == ["H-BR-01"]
    assert block["deferred"] == ["H-BR-01"]
    state_module(preflight_dir()).validate_guide(block)


def test_defer_unknown_raises():
    with pytest.raises(KeyError):
        guide.defer(session(row("H-BR-01", 1)), "H-WF-02", LATER)


def test_pull_moves_later_into_plan_pinned_in_order():
    block = session(row("H-BR-01", 1), row("H-WF-02", 1), row("H-BR-08", 5))
    block = guide.pull(block, "H-BR-08", 5, LATER)
    assert [i["id"] for i in block["plan"]] == ["H-BR-01", "H-WF-02", "H-BR-08"]
    assert block["plan"][2]["pinned"] is True and block["plan"][2]["status"] == "pending"
    assert block["later"] == []
    state_module(preflight_dir()).validate_guide(block)


def test_pull_of_a_deferred_measure_clears_deferred():
    block = guide.defer(session(row("H-BR-01", 1)), "H-BR-01", NOW)
    block = guide.pull(block, "H-BR-01", 1, LATER)
    assert block["deferred"] == [] and block["later"] == []
    assert [i["id"] for i in block["plan"]] == ["H-BR-01"]


def test_pull_unknown_raises():
    with pytest.raises(KeyError):
        guide.pull(session(row("H-BR-01", 1)), "H-BR-08", 5, LATER)


def test_reconcile_keeps_pinned_item_beyond_target():
    rows = (row("H-BR-01", 1), row("H-BR-08", 5))
    block = guide.pull(session(*rows), "H-BR-08", 5, NOW)
    new, _ = guide.reconcile(block, summary(*rows), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-BR-01", "H-BR-08"]
    assert new["later"] == []


def test_reconcile_never_reappends_a_deferred_measure():
    rows = (row("H-BR-01", 1), row("H-WF-02", 1))
    block = guide.defer(session(*rows), "H-BR-01", NOW)
    new, changes = guide.reconcile(block, summary(*rows), LATER)
    assert [i["id"] for i in new["plan"]] == ["H-WF-02"]
    assert new["later"] == ["H-BR-01"]
    assert new["deferred"] == ["H-BR-01"]
    assert not any("H-BR-01" in line for line in changes)


def test_reconcile_drops_a_deferred_measure_that_passes():
    block = guide.defer(session(row("H-BR-01", 1), row("H-WF-02", 1)), "H-BR-01", NOW)
    new, changes = guide.reconcile(block, summary(row("H-BR-01", 1, "PASS"), row("H-WF-02", 1)), LATER)
    assert new["later"] == [] and new["deferred"] == []
    assert any("H-BR-01" in line for line in changes)
