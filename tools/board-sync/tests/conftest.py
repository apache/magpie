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
"""Saved reads, as the vetted board reads write them, and a configuration for them."""

import json
from pathlib import Path
from typing import Any

import pytest

from board_sync.config import Config, load

CONFIG = """
repositories = ["acme/product"]

[[board]]
number = 7
{board}
[board.status]
waiting = ["Backlog", "Ready"]
in_progress = "In progress"
in_review = "In review"
done = "Done"
keep = ["Blocked"]

[board.swimlane]
field = "Area"
label_prefix = "area:"
add_options = {add_options}
order = ["core", "docs"]
"""


def nodes(*entries: Any) -> dict[str, Any]:
    return {"nodes": list(entries)}


def content(number: int, *, pr: bool = False, state: str = "OPEN", labels: tuple[str, ...] = ("area:core",), **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "__typename": "PullRequest" if pr else "Issue",
        "number": number,
        "title": f"Title {number}",
        "state": state,
        "repository": {"nameWithOwner": "acme/product"},
        "milestone": None,
        "labels": nodes(*({"name": name} for name in labels)),
    }
    return base | extra


def item(body: dict[str, Any] | None, *, status: str = "", area: str = "", archived: bool = False) -> dict[str, Any]:
    # Fields of other types come back as empty objects.
    values = [{}] + [{"name": name, "field": {"name": field}} for field, name in (("Status", status), ("Area", area)) if name]
    number = body["number"] if body else 0
    return {"id": f"ITEM{number}", "isArchived": archived, "fieldValues": nodes(*values), "content": body}


def field(name: str, *options: str) -> dict[str, Any]:
    return {
        "id": f"F-{name}",
        "name": name,
        "options": [{"id": f"o-{option.replace(' ', '-')}", "name": option, "color": "BLUE", "description": f"about {option}"} for option in options],
    }


def board_page(*items: dict[str, Any], more: bool = False, areas: tuple[str, ...] = ("core", "docs", "Process")) -> dict[str, Any]:
    status = field("Status", "Backlog", "Ready", "In progress", "In review", "Blocked", "Done")
    project = {
        "id": "PVT_1",
        "number": 7,
        "title": "Work",
        "fields": nodes({}, status, field("Area", *areas)),
        "items": {"pageInfo": {"hasNextPage": more, "endCursor": "c"}, **nodes(*items)},
    }
    return {"data": {"repositoryOwner": {"projectV2": project}}}


def open_page(*entries: dict[str, Any], more: bool = False) -> dict[str, Any]:
    return {"data": {"repository": {"open": {"pageInfo": {"hasNextPage": more, "endCursor": "c"}, **nodes(*entries)}}}}


def candidate(number: int, *, on: dict[int, bool] | None = None, **extra: Any) -> dict[str, Any]:
    boards = nodes(*({"isArchived": archived, "project": {"number": board}} for board, archived in (on or {}).items()))
    return content(number, **extra) | {"id": f"I_{number}", "projectItems": boards}


class Saved:
    """A directory of saved reads and the configuration they belong to."""

    def __init__(self, root: Path) -> None:
        self.dir = root / "saved"
        self.dir.mkdir()
        self.out = root / "out"
        self.config_path = root / "board-sync.toml"
        self.configure()
        self.write("board-open-issues", open_page())
        self.write("board-open-prs", open_page())

    def configure(self, board: str = "", *, add_options: bool = False) -> None:
        self.config_path.write_text(CONFIG.format(board=board, add_options=str(add_options).lower()))

    @property
    def config(self) -> Config:
        return load(self.config_path)

    def write(self, name: str, *pages: dict[str, Any]) -> Path:
        path = self.dir / f"{name}.json"
        path.write_text(json.dumps(list(pages)))
        return path


@pytest.fixture()
def saved(tmp_path: Path) -> Saved:
    return Saved(tmp_path)
