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
"""`security-management issue-sync release-plan-add`: the plan block with one more tracker."""

import json
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main
from security_management.issue_sync.release_plan import add

PLAN = {"cut_date": "2026-12-15", "release_manager": "some-login", "trackers": [12, 15]}
MARKER = "LEAK_MARKER 9f3"  # valid as no field, so every field refuses it


def run(capsys, tmp_path: Path, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / "release-plan-add.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-sync", "release-plan-add", "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


def refused(capsys, tmp_path: Path, data: dict[str, Any]) -> str:
    code, out = run(capsys, tmp_path, data)
    assert code == 2, out
    assert out["ok"] is False
    return out["refused"]


def test_add_a_new_tracker(capsys, tmp_path):
    code, out = run(capsys, tmp_path, {"plan": PLAN, "tracker": 30})
    assert code == 0
    assert out == {
        "ok": True,
        "changed": True,
        "trackers": [12, 15, 30],
        "block": "```release-plan\ncut_date: 2026-12-15\nrelease_manager: some-login\ntrackers: 12, 15, 30\n```\n",
    }


def test_extra_keys_of_release_plan_get_are_ignored(capsys, tmp_path):
    plan = {
        **PLAN,
        "plan": "3.0.0",
        "url": "https://example.invalid/wiki/page",
        "block_hash": "a" * 64,
    }
    _, out = run(capsys, tmp_path, {"plan": plan, "tracker": 30})
    assert out["block"].count("\n") == 5
    assert "example.invalid" not in out["block"]


def test_already_listed(capsys, tmp_path):
    code, out = run(capsys, tmp_path, {"plan": PLAN, "tracker": 15})
    assert code == 0
    assert out == {"ok": True, "changed": False, "trackers": [12, 15]}


def test_empty_trackers_gets_one(capsys, tmp_path):
    _, out = run(capsys, tmp_path, {"plan": {**PLAN, "trackers": []}, "tracker": 7})
    assert out["changed"] is True
    assert out["trackers"] == [7]
    assert out["block"].splitlines()[3] == "trackers: 7"


def test_unsorted_and_duplicated_trackers_come_out_sorted_and_unique(capsys, tmp_path):
    _, out = run(capsys, tmp_path, {"plan": {**PLAN, "trackers": [30, 12, 30, 15]}, "tracker": 20})
    assert out["trackers"] == [12, 15, 20, 30]
    assert "trackers: 12, 15, 20, 30\n" in out["block"]
    _, same = run(capsys, tmp_path, {"plan": {**PLAN, "trackers": [30, 12, 30]}, "tracker": 12})
    assert same == {"ok": True, "changed": False, "trackers": [12, 30]}


@pytest.mark.parametrize("field", ["cut_date", "release_manager", "trackers"])
@pytest.mark.parametrize("how", ["missing", "empty-string"])
def test_missing_field_is_refused_and_named(capsys, tmp_path, field, how):
    plan = {k: v for k, v in PLAN.items() if k != field}
    if how == "empty-string":
        plan[field] = ""
    assert field in refused(capsys, tmp_path, {"plan": plan, "tracker": 30})


@pytest.mark.parametrize("plan", [None, [], "text", 3])
def test_plan_not_an_object_is_refused(capsys, tmp_path, plan):
    assert "plan" in refused(capsys, tmp_path, {"plan": plan, "tracker": 30})
    assert "plan" in refused(capsys, tmp_path, {"tracker": 30})


@pytest.mark.parametrize(
    "cut_date",
    [
        "2026-02-30",
        "2026-1-5",
        "2026-12-15T00:00",
        "\u0662\u0660\u0662\u0666-\u0661\u0662-\u0661\u0665",
        "2026-12-15\n",
        20261215,
        None,
    ],
)
def test_invalid_cut_date_is_refused(capsys, tmp_path, cut_date):
    assert "cut_date" in refused(capsys, tmp_path, {"plan": {**PLAN, "cut_date": cut_date}, "tracker": 30})


@pytest.mark.parametrize("login", ["-lead", "a b", "a" * 40, "lead\nx", "léa", "a/b", 7, None])
def test_invalid_login_is_refused(capsys, tmp_path, login):
    assert "release_manager" in refused(
        capsys, tmp_path, {"plan": {**PLAN, "release_manager": login}, "tracker": 30}
    )


@pytest.mark.parametrize(
    "trackers",
    [[0], [-3], ["12"], [True], [1.5], [None], [1_000_000_000], "12, 15", {"12": 1}, 12, None],
)
def test_invalid_trackers_are_refused(capsys, tmp_path, trackers):
    assert "trackers" in refused(capsys, tmp_path, {"plan": {**PLAN, "trackers": trackers}, "tracker": 30})


@pytest.mark.parametrize("tracker", [0, -1, "30", True, 2.5, None, [30], 1_000_000_000])
def test_invalid_tracker_is_refused(capsys, tmp_path, tracker):
    assert refused(capsys, tmp_path, {"plan": PLAN, "tracker": tracker}).startswith("tracker ")
    assert refused(capsys, tmp_path, {"plan": PLAN}).startswith("tracker ")


def test_a_refusal_never_echoes_the_offending_value(capsys, tmp_path):
    bad_plans: list[Any] = [MARKER, *({**PLAN, field: MARKER} for field in ("cut_date", "release_manager"))]
    bad_plans.append({**PLAN, "trackers": [MARKER]})
    for plan in bad_plans:
        assert MARKER not in refused(capsys, tmp_path, {"plan": plan, "tracker": 30})
    assert MARKER not in refused(capsys, tmp_path, {"plan": PLAN, "tracker": MARKER})


def test_the_block_round_trips_through_the_store_parser(capsys, tmp_path):
    release_plan = pytest.importorskip("vetted_ops.release_plan")
    _, out = run(capsys, tmp_path, {"plan": PLAN, "tracker": 30})
    assert release_plan.parse(out["block"]) == {**PLAN, "trackers": [12, 15, 30]}


def test_a_stale_block_drops_a_tracker_added_meanwhile_and_a_fresh_one_keeps_it():
    release_plan = pytest.importorskip("vetted_ops.release_plan")
    page = f"Notes by people.\n\n{_block([12, 15, 40])}\nMore notes.\n"
    stale = add({"plan": {**PLAN, "trackers": [12, 15]}, "tracker": 30})["block"]
    assert release_plan.parse(release_plan.splice(page, stale))["trackers"] == [12, 15, 30]  # 40 is lost
    fresh = add({"plan": release_plan.parse(page), "tracker": 30})
    written = release_plan.splice(page, fresh["block"])
    assert release_plan.parse(written)["trackers"] == [12, 15, 30, 40]
    assert written.startswith("Notes by people.\n") and written.endswith("More notes.\n")
    listed = add({"plan": release_plan.parse(written), "tracker": 30})
    assert listed["changed"] is False  # nothing to write


def _block(trackers: list[int]) -> str:
    listed = ", ".join(map(str, trackers))
    return f"```release-plan\ncut_date: 2026-12-15\nrelease_manager: some-login\ntrackers: {listed}\n```\n"
