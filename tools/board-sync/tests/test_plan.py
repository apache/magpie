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
"""The rules that decide which changes a board needs."""

from typing import Any

import pytest

from board_sync.plan import Plan, PlanError, plan_board
from board_sync.saved import SavedError, load_board, load_open

from .conftest import Saved, board_page, candidate, content, item, nodes, open_page


def _plan(saved: Saved, *items: dict[str, Any], pages: tuple[dict[str, Any], ...] = ()) -> Plan:
    path = saved.write("board-7", *(pages or (board_page(*items),)))
    board = saved.config.board(7)
    candidates = load_open(saved.dir / "board-open-issues.json")
    if board.pull_requests:
        candidates += load_open(saved.dir / "board-open-prs.json")
    return plan_board(saved.config, board, load_board(path), candidates)


def _steps(plan: Plan) -> list[tuple[str, int, str]]:
    return [(change.kind, change.item.number, change.to) for change in plan.changes]


def _pr(number: int, state: str) -> dict[str, Any]:
    return {"number": number, "state": state}


def _closing(state: str) -> dict[str, Any]:
    return content(1, closedByPullRequestsReferences=nodes(_pr(5, state)))


@pytest.mark.parametrize(
    ("body", "now", "steps"),
    [
        (content(1), "Backlog", []),
        (content(1), "In progress", []),
        (content(1), "", [("status", 1, "Backlog")]),
        (content(1), "Done", [("status", 1, "Backlog")]),
        (_closing("OPEN"), "Ready", [("status", 1, "In progress")]),
        (_closing("OPEN"), "In review", []),
        (_closing("OPEN"), "Blocked", []),
        (_closing("MERGED"), "Ready", []),
        (content(1, subIssuesSummary={"total": 3, "completed": 1}), "Backlog", [("status", 1, "In progress")]),
        (content(1, subIssuesSummary={"total": 3, "completed": 0}), "Backlog", []),
        (content(1, state="CLOSED"), "Blocked", [("status", 1, "Done"), ("archive", 1, "")]),
        (content(1, state="CLOSED"), "Done", [("archive", 1, "")]),
        (content(1, pr=True, state="MERGED"), "In review", [("status", 1, "Done"), ("archive", 1, "")]),
        (content(1, pr=True, isDraft=True), "In review", [("status", 1, "In progress")]),
        (content(1, pr=True), "Backlog", [("status", 1, "In review")]),
        (content(1, pr=True), "Blocked", []),
    ],
)
def test_the_column_follows_the_state(saved: Saved, body: dict[str, Any], now: str, steps: list[tuple[str, int, str]]) -> None:
    assert _steps(_plan(saved, item(body, status=now, area="core"))) == steps


def test_closed_items_stay_when_archiving_is_off(saved: Saved) -> None:
    saved.configure("archive_closed = false")
    assert _steps(_plan(saved, item(content(1, state="CLOSED"), status="Ready"))) == [("status", 1, "Done")]


@pytest.mark.parametrize(
    ("labels", "now", "steps", "notes"),
    [
        (("area:docs", "area:core"), "", [("swimlane", 1, "core")], []),
        (("bug",), "", [], ["no lane: no area:* label"]),
        (("area:web",), "", [], ["no lane: `order` does not list web"]),
        (("area:docs",), "docs", [], []),
        (("area:docs",), "core", [], ["in lane core, but labelled docs"]),
        (("area:docs",), "Process", [], []),
    ],
)
def test_the_lane_follows_the_labels(saved: Saved, labels: tuple[str, ...], now: str, steps: list[tuple[str, int, str]], notes: list[str]) -> None:
    plan = _plan(saved, item(content(1, labels=labels), status="Ready", area=now))
    assert _steps(plan) == steps
    assert [check.note for check in plan.checks] == notes


def test_a_missing_lane_is_only_added_when_the_configuration_says_so(saved: Saved) -> None:
    page = board_page(item(content(1, labels=("area:docs",)), status="Ready"), areas=("core",))
    plan = _plan(saved, pages=(page,))
    assert (plan.new_options, _steps(plan)) == ([], [])
    assert [check.note for check in plan.checks] == ["no lane: the board has no docs"]
    saved.configure(add_options=True)
    plan = _plan(saved, pages=(page,))
    assert (plan.new_options, _steps(plan)) == (["docs"], [])
    assert "next pass" in plan.checks[0].note


def test_hints_never_become_changes(saved: Saved) -> None:
    mentions = nodes({}, {"source": {}}, {"source": _pr(9, "OPEN")}, {"source": _pr(8, "MERGED")})
    plan = _plan(
        saved,
        item(_closing("MERGED"), status="Ready", area="core"),
        item(content(2, subIssuesSummary={"total": 2, "completed": 2}), status="Ready", area="core"),
        item(content(3, timelineItems=mentions), status="Ready", area="core"),
    )
    assert plan.changes == []
    assert [check.note for check in plan.checks] == [
        "still open, but #5 merged",
        "still open, but every sub-issue is done",
        "mentioned by open pull request #9: has work started?",
    ]


def test_open_items_the_board_lacks_are_added(saved: Saved) -> None:
    saved.write(
        "board-open-issues",
        open_page(candidate(1, on={7: False}), more=True),
        open_page(candidate(3, on={9: False}), candidate(4, on={7: True})),
    )
    plan = _plan(saved, item(content(1), status="Ready", area="core"))
    assert _steps(plan) == [("add", 3, "")]
    assert [(check.item.number, check.note) for check in plan.checks] == [(4, "open, but archived on the board")]


def test_a_milestone_board_takes_only_that_milestone(saved: Saved) -> None:
    saved.configure('pull_requests = true\nmilestone = "1.0"')
    saved.write("board-open-issues", open_page(candidate(2), candidate(3, milestone={"title": "1.0"})))
    saved.write("board-open-prs", open_page(candidate(4, pr=True, milestone={"title": "1.0"})))
    plan = _plan(saved, item(content(1), status="Ready", area="core"))
    assert _steps(plan) == [("add", 3, ""), ("add", 4, "")]
    assert [(check.item.number, check.note) for check in plan.checks] == [(1, "outside the scope configured for this board")]


def test_archived_and_draft_cards_are_left_alone(saved: Saved) -> None:
    archived = item(content(1, state="CLOSED"), status="Ready", archived=True)
    plan = _plan(saved, archived, item(None), item({"__typename": "DraftIssue", "number": 2}))
    assert (plan.changes, plan.saved.unread) == ([], 2)


def test_a_board_with_a_foreign_item_is_refused_without_naming_it(saved: Saved) -> None:
    foreign = content(9, repository={"nameWithOwner": "acme/private-tracker"})
    with pytest.raises(PlanError) as error:
        _plan(saved, item(content(1), status="Ready", area="core"), item(foreign, status="Ready"))
    assert "1 item(s)" in str(error.value)
    assert "private-tracker" not in str(error.value) and "Title" not in str(error.value)


def test_a_missing_column_stops_the_plan(saved: Saved) -> None:
    page = board_page()
    page["data"]["repositoryOwner"]["projectV2"]["fields"]["nodes"][1]["options"].pop()
    with pytest.raises(PlanError, match="no column 'Done'"):
        _plan(saved, pages=(page,))


def test_a_read_of_another_board_is_refused(saved: Saved) -> None:
    page = board_page()
    page["data"]["repositoryOwner"]["projectV2"]["number"] = 8
    with pytest.raises(PlanError, match="board 8"):
        _plan(saved, pages=(page,))


@pytest.mark.parametrize(
    "pages",
    [
        (),
        (board_page(more=True),),
        ({"errors": [{}], "data": None},),
        ({"data": {"repositoryOwner": {}}},),
        ({"data": {"repositoryOwner": {"projectV2": None}}},),
    ],
)
def test_a_partial_or_failed_read_is_refused(saved: Saved, pages: tuple[dict[str, Any], ...]) -> None:
    with pytest.raises(SavedError):
        load_board(saved.write("board-7", *pages))


def test_every_page_is_read(saved: Saved) -> None:
    first, second = (item(content(number), status="Ready", area="core") for number in (1, 2))
    assert _plan(saved, pages=(board_page(first, more=True), board_page(second))).unchanged == 2
