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
"""The rules: which changes bring one board in line with its issues and pull requests."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from .config import Board, Config, Status, Swimlane
from .saved import Item, SavedBoard


class PlanError(ValueError):
    """The board cannot be planned; the message says why."""


@dataclass(frozen=True)
class Change:
    """One change to one item: `status`, `swimlane`, `archive` or `add`."""

    kind: str
    item: Item
    why: str
    to: str = ""
    before: str = ""


@dataclass(frozen=True)
class Check:
    """Something a person decides; never a change."""

    item: Item
    note: str


@dataclass
class Plan:
    board: Board
    saved: SavedBoard
    changes: list[Change] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    #: Lanes the board does not have yet.
    new_options: list[str] = field(default_factory=list)
    unchanged: int = 0


def _refs(numbers: Iterable[int]) -> str:
    return ", ".join(f"#{number}" for number in sorted(numbers))


def _started(item: Item) -> str:
    """Why work on an open issue has started, or an empty string."""
    open_prs = [number for number, state in item.closing.items() if state == "OPEN"]
    if open_prs:
        return f"open pull request {_refs(open_prs)}"
    if 0 < item.sub_done < item.sub_total:
        return f"{item.sub_done} of {item.sub_total} sub-issues are done"
    return ""


def _finished(item: Item) -> str:
    """Why an open issue may be done, or an empty string."""
    if item.closing and set(item.closing.values()) == {"MERGED"}:
        return f"still open, but {_refs(item.closing)} merged"
    if item.sub_total and item.sub_done == item.sub_total:
        return "still open, but every sub-issue is done"
    return ""


def column(item: Item, status: Status) -> tuple[str, str]:
    """The column `item` belongs in and why; its current column when nothing calls for a move."""
    now = item.values.get(status.field, "")
    if item.closed:
        return status.done, item.state.lower()
    if now in status.keep:
        return now, ""
    if item.is_pr:
        return (status.in_progress, "draft pull request") if item.draft else (status.in_review, "open pull request")
    movable = not now or now == status.done or now in status.waiting
    if movable and (started := _started(item)):
        return status.in_progress, started
    if not now:
        return status.waiting[0], "no column yet"
    if now == status.done:
        return status.waiting[0], "open again"
    return now, ""


def lane(item: Item, swimlane: Swimlane) -> tuple[str, str]:
    """The lane to set on `item`, and a note when a person has to look.

    A lane that is already set is never replaced: somebody may have chosen it.
    One that no label stands for was chosen by hand, so it is not questioned either.
    """
    names = [label.removeprefix(swimlane.label_prefix) for label in item.labels if label.startswith(swimlane.label_prefix)]
    options = [swimlane.option(name) for name in names]
    now = item.values.get(swimlane.field, "")
    if now:
        questioned = options and now not in options and now in map(swimlane.option, swimlane.order)
        return "", f"in lane {now}, but labelled {', '.join(options)}" if questioned else ""
    for name in swimlane.order:
        if name in names:
            return swimlane.option(name), ""
    if names:
        return "", f"no lane: `order` does not list {', '.join(names)}"
    return "", f"no lane: no {swimlane.label_prefix}* label"


def _in_scope(item: Item, board: Board) -> bool:
    wanted = board.pull_requests if item.is_pr else board.issues
    return wanted and (board.milestone is None or item.milestone == board.milestone)


def _require_fields(board: Board, saved: SavedBoard) -> None:
    status = saved.fields.get(board.status.field)
    if status is None:
        raise PlanError(f"no single-select field {board.status.field!r} on the board")
    missing = sorted(board.status.columns() - {option.name for option in status.options})
    if missing:
        raise PlanError(f"no column {', '.join(map(repr, missing))} in {board.status.field!r}")
    if board.swimlane and board.swimlane.field not in saved.fields:
        raise PlanError(f"no single-select field {board.swimlane.field!r} on the board")


def _plan_lane(plan: Plan, item: Item, swimlane: Swimlane) -> None:
    name, note = lane(item, swimlane)
    if name:
        if plan.saved.fields[swimlane.field].option(name):
            plan.changes.append(Change("swimlane", item, "from its label", name))
        elif name in plan.new_options:
            plan.checks.append(Check(item, f"goes to lane {name} in the next pass, once the lane exists"))
        else:
            note = f"no lane: the board has no {name}"
    if note:
        plan.checks.append(Check(item, note))


def _plan_item(plan: Plan, item: Item) -> None:
    board = plan.board
    target, why = column(item, board.status)
    now = item.values.get(board.status.field, "")
    if target != now:
        plan.changes.append(Change("status", item, why, target, now))
    if item.closed:
        if board.archive_closed:
            plan.changes.append(Change("archive", item, item.state.lower()))
        return
    if board.swimlane:
        _plan_lane(plan, item, board.swimlane)
    if not _in_scope(item, board):
        plan.checks.append(Check(item, "outside the scope configured for this board"))
    if finished := _finished(item):
        plan.checks.append(Check(item, finished))
    elif item.mentioned_by and target in board.status.waiting:
        plan.checks.append(Check(item, f"mentioned by open pull request {_refs(item.mentioned_by)}: has work started?"))


def plan_board(config: Config, board: Board, saved: SavedBoard, candidates: tuple[Item, ...]) -> Plan:
    """Every change `board` needs, and what a person should look at."""
    if saved.number != board.number:
        raise PlanError(f"the saved read is of board {saved.number}")
    foreign = sum(item.repository not in config.repositories for item in saved.items)
    if foreign:
        # It may be a private tracker's board, so the message names neither repository nor item.
        raise PlanError(f"{foreign} item(s) come from a repository that `repositories` does not list")
    _require_fields(board, saved)
    plan = Plan(board, saved)
    if board.swimlane and board.swimlane.add_options:
        existing = saved.fields[board.swimlane.field]
        plan.new_options = [name for name in map(board.swimlane.option, board.swimlane.order) if not existing.option(name)]
    for item in sorted(saved.items, key=lambda item: (item.repository, item.number)):
        before = len(plan.changes)
        _plan_item(plan, item)
        plan.unchanged += len(plan.changes) == before
    on_board = {(item.repository, item.number) for item in saved.items}
    for item in sorted(candidates, key=lambda item: item.number):
        if item.repository not in config.repositories or not _in_scope(item, board) or (item.repository, item.number) in on_board:
            continue
        if item.boards.get(board.number):
            plan.checks.append(Check(item, "open, but archived on the board"))
        else:
            plan.changes.append(Change("add", item, "open and not on the board"))
    return plan
