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
"""Write a plan as text for a person, and as GraphQL request files to send after they confirm."""

import json
import re
from collections.abc import Iterator
from pathlib import Path

from .plan import Change, Plan, PlanError
from .saved import Item

#: Larger batches run into GitHub's limits on writes.
BATCH = 10
_NODE_ID = re.compile(r"[A-Za-z0-9_=+/-]+")
#: Control characters, and the invisible ones that reorder or hide text.
_HIDDEN = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")


def _id(value: str) -> str:
    if not _NODE_ID.fullmatch(value):
        raise PlanError(f"unexpected node id {value!r}")
    return f'"{value}"'


def _set_field(plan: Plan, change: Change, field_name: str) -> str:
    field = plan.saved.fields[field_name]
    option = field.option(change.to)
    if option is None:
        raise PlanError(f"{field_name} has no option {change.to!r}")
    return (
        f"updateProjectV2ItemFieldValue(input: {{projectId: {_id(plan.saved.id)}, itemId: {_id(change.item.id)}, "
        f"fieldId: {_id(field.id)}, value: {{singleSelectOptionId: {_id(option.id)}}}}}) {{ projectV2Item {{ id }} }}"
    )


def _mutation(plan: Plan, change: Change) -> str:
    project, item = _id(plan.saved.id), _id(change.item.id)
    if change.kind == "status":
        return _set_field(plan, change, plan.board.status.field)
    if change.kind == "swimlane" and plan.board.swimlane:
        return _set_field(plan, change, plan.board.swimlane.field)
    if change.kind == "archive":
        return f"archiveProjectV2Item(input: {{projectId: {project}, itemId: {item}}}) {{ item {{ isArchived }} }}"
    if change.kind == "add":
        return f"addProjectV2ItemById(input: {{projectId: {project}, contentId: {item}}}) {{ item {{ id }} }}"
    raise PlanError(f"unknown change {change.kind!r}")


def _options_request(plan: Plan, field_name: str) -> dict[str, object]:
    """Add lanes. Each existing option goes back with its id, or GitHub clears it from every item."""
    field = plan.saved.fields[field_name]
    options = [{"id": o.id, "name": o.name, "color": o.color, "description": o.description} for o in field.options]
    options += [{"name": name, "color": "GRAY", "description": ""} for name in plan.new_options]
    return {
        "query": (
            "mutation($field: ID!, $options: [ProjectV2SingleSelectFieldOptionInput!]) { "
            "updateProjectV2Field(input: {fieldId: $field, singleSelectOptions: $options}) "
            "{ projectV2Field { ... on ProjectV2SingleSelectField { options { id name } } } } }"
        ),
        "variables": {"field": field.id, "options": options},
    }


def requests(plan: Plan) -> Iterator[tuple[str, dict[str, object]]]:
    """Each request with its kind, in the order to send them: archiving comes last."""
    if plan.new_options and plan.board.swimlane:
        yield "lanes", _options_request(plan, plan.board.swimlane.field)
    updates = [change for change in plan.changes if change.kind != "archive"]
    archives = [change for change in plan.changes if change.kind == "archive"]
    for kind, changes in (("update", updates), ("archive", archives)):
        for start in range(0, len(changes), BATCH):
            batch = changes[start : start + BATCH]
            body = " ".join(f"c{index}: {_mutation(plan, change)}" for index, change in enumerate(batch))
            yield kind, {"query": f"mutation {{ {body} }}"}


def write_requests(plan: Plan, out: Path) -> list[Path]:
    """Write the request files, replacing those of an earlier plan for the same board."""
    pending = list(requests(plan))
    out.mkdir(parents=True, exist_ok=True)
    prefix = f"apply-{plan.board.number}"
    for old in out.glob(f"{prefix}-*.json"):
        old.unlink()
    paths = []
    for index, (kind, request) in enumerate(pending, 1):
        path = out / f"{prefix}-{index:02}-{kind}.json"
        path.write_text(json.dumps(request), encoding="utf-8")
        paths.append(path)
    return paths


def _outside(text: str) -> str:
    """Text somebody else wrote, as one plain table cell."""
    clean = _HIDDEN.sub(" ", text)
    clean = clean[:77] + "..." if len(clean) > 80 else clean
    for char in "\\|`<[*_":
        clean = clean.replace(char, "\\" + char)
    return clean


def _step(change: Change) -> str:
    if change.kind == "archive":
        return "archive"
    if change.kind == "add":
        return "add to the board"
    return f"{change.kind}: {change.before or 'none'} → {change.to}"


def text(plan: Plan, paths: list[Path]) -> str:
    """The plan as markdown."""
    several = len({item.repository for item in plan.saved.items}) > 1

    def ref(item: Item) -> str:
        return f"{item.repository if several else ''}#{item.number}"

    lines = [f"## Board {plan.board.number}: {_outside(plan.saved.title)}", ""]
    if plan.new_options and plan.board.swimlane:
        lines += [f"New lanes in {plan.board.swimlane.field}: {', '.join(plan.new_options)}", ""]
    if plan.changes:
        lines += ["| Item | Title | Change | Why |", "|---|---|---|---|"]
        lines += [f"| {ref(c.item)} | {_outside(c.item.title)} | {_step(c)} | {c.why} |" for c in plan.changes]
        lines += ["", f"Items that need no change: {plan.unchanged}"]
    elif not plan.new_options:
        lines.append(f"In step, nothing to change. Items: {plan.unchanged}")
    if plan.checks:
        lines += ["", "To decide (not changed by this plan):", ""]
        lines += [f"- {ref(check.item)} {_outside(check.item.title)}: {_HIDDEN.sub(' ', check.note)}" for check in plan.checks]
    if plan.saved.unread:
        lines += ["", f"Draft or unreadable cards skipped: {plan.saved.unread}"]
    if paths:
        lines += ["", "Requests, in the order to send them:", "", *(f"- {path}" for path in paths)]
    return "\n".join(lines) + "\n"
