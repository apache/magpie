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
"""Read what the vetted board reads saved (every page, as one JSON list)."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class SavedError(ValueError):
    """A saved read is missing, partial or not the expected shape."""


@dataclass(frozen=True)
class Option:
    id: str
    name: str
    color: str
    description: str


@dataclass(frozen=True)
class Field:
    id: str
    options: tuple[Option, ...]

    def option(self, name: str) -> Option | None:
        return next((option for option in self.options if option.name == name), None)


@dataclass(frozen=True)
class Item:
    """One issue or pull request, on a board or a candidate for one."""

    #: The board item's id, or the issue's own id for a candidate.
    id: str
    repository: str
    number: int
    title: str
    is_pr: bool
    state: str
    draft: bool = False
    labels: tuple[str, ...] = ()
    milestone: str | None = None
    values: dict[str, str] = field(default_factory=dict)
    #: Pull requests that close the issue: number -> OPEN, MERGED or CLOSED.
    closing: dict[int, str] = field(default_factory=dict)
    #: Open pull requests that only mention the issue.
    mentioned_by: tuple[int, ...] = ()
    sub_total: int = 0
    sub_done: int = 0
    #: Board number -> archived there; filled for candidates only.
    boards: dict[int, bool] = field(default_factory=dict)

    @property
    def closed(self) -> bool:
        return self.state != "OPEN"


@dataclass(frozen=True)
class SavedBoard:
    id: str
    number: int
    title: str
    fields: dict[str, Field]
    items: tuple[Item, ...]
    #: Draft cards, and items the token may not read.
    unread: int = 0


def _pages(path: Path) -> list[dict[str, Any]]:
    try:
        pages = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SavedError(f"cannot read {path}: {error}") from error
    if not isinstance(pages, list) or not pages:
        raise SavedError(f"{path.name} holds no pages")
    if any(not isinstance(page, dict) or page.get("errors") or not page.get("data") for page in pages):
        raise SavedError(f"{path.name} holds an error answer; read it again")
    return pages


def _require_last_page(path: Path, connection: dict[str, Any]) -> None:
    """A partial read would look like items that are missing from the board."""
    if connection["pageInfo"]["hasNextPage"]:
        raise SavedError(f"{path.name} stops before the last page; read it again")


def _nodes(connection: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [node for node in (connection or {}).get("nodes") or [] if node]


def _content(node: dict[str, Any], item_id: str, values: dict[str, str]) -> Item:
    sub_issues = node.get("subIssuesSummary") or {}
    closing = {pr["number"]: pr["state"] for pr in _nodes(node.get("closedByPullRequestsReferences"))}
    mentions = [event.get("source") or {} for event in _nodes(node.get("timelineItems"))]
    return Item(
        id=item_id,
        repository=node["repository"]["nameWithOwner"],
        number=node["number"],
        title=node["title"],
        is_pr=node["__typename"] == "PullRequest",
        state=node["state"],
        draft=bool(node.get("isDraft")),
        labels=tuple(label["name"] for label in _nodes(node.get("labels"))),
        milestone=(node.get("milestone") or {}).get("title"),
        values=values,
        closing=closing,
        mentioned_by=tuple(sorted({pr["number"] for pr in mentions if pr.get("state") == "OPEN"} - set(closing))),
        sub_total=sub_issues.get("total", 0),
        sub_done=sub_issues.get("completed", 0),
        boards={entry["project"]["number"]: entry["isArchived"] for entry in _nodes(node.get("projectItems")) if entry.get("project")},
    )


def load_board(path: Path) -> SavedBoard:
    """The board one `gql-board-items` read saved."""
    try:
        projects = [page["data"]["repositoryOwner"]["projectV2"] for page in _pages(path)]
        _require_last_page(path, projects[-1]["items"])
        first = projects[0]
        fields = {
            node["name"]: Field(node["id"], tuple(Option(o["id"], o["name"], o["color"], o["description"]) for o in node["options"]))
            for node in _nodes(first["fields"])
            if "options" in node
        }
        items: list[Item] = []
        unread = 0
        for node in (node for project in projects for node in _nodes(project["items"])):
            if node["isArchived"]:
                continue
            content = node.get("content") or {}
            if content.get("__typename") not in ("Issue", "PullRequest"):
                unread += 1
                continue
            values = {value["field"]["name"]: value["name"] for value in _nodes(node["fieldValues"]) if "field" in value}
            items.append(_content(content, node["id"], values))
        return SavedBoard(first["id"], first["number"], first["title"], fields, tuple(items), unread)
    except (KeyError, TypeError, AttributeError) as error:
        raise SavedError(f"{path.name} is not a saved board read ({error!r})") from error


def load_open(path: Path) -> tuple[Item, ...]:
    """The open issues or pull requests one `gql-board-open-*` read saved."""
    try:
        connections = [page["data"]["repository"]["open"] for page in _pages(path)]
        _require_last_page(path, connections[-1])
        return tuple(_content(node, node["id"], {}) for connection in connections for node in _nodes(connection))
    except (KeyError, TypeError, AttributeError) as error:
        raise SavedError(f"{path.name} is not a saved read of open items ({error!r})") from error
