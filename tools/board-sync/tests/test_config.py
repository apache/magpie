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
"""The configuration file."""

from pathlib import Path

import pytest

from board_sync import config

TEMPLATE = Path(__file__).resolve().parents[3] / "plugins/magpie-setup/templates/board-sync.toml"

BOARD = """
repositories = ["acme/product"]
[[board]]
number = 7
[board.status]
waiting = ["Todo"]
in_progress = "Doing"
done = "Done"
"""


def _load(tmp_path: Path, text: str) -> config.Config:
    path = tmp_path / "board-sync.toml"
    path.write_text(text)
    return config.load(path)


def test_the_template_loads_once_its_repository_is_filled_in(tmp_path: Path) -> None:
    text = TEMPLATE.read_text()
    with pytest.raises(config.ConfigError, match="repositories"):
        _load(tmp_path, text)
    loaded = _load(tmp_path, text.replace("<owner>/<name>", "acme/product"))
    assert loaded.board(1).swimlane


def test_defaults(tmp_path: Path) -> None:
    board = _load(tmp_path, BOARD).board(7)
    assert (board.issues, board.pull_requests, board.milestone, board.archive_closed) == (True, False, None, True)
    assert board.status.field == "Status"
    assert board.status.in_review == "Doing"
    assert board.swimlane is None


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('done = "Done"', 'done = "Done"\ncolour = "red"', "board 7 status: unknown key `colour`"),
        ('done = "Done"', "", "board 7 status: `done` is missing"),
        ('waiting = ["Todo"]', "waiting = []", "at least one column"),
        ('waiting = ["Todo"]', 'waiting = "Todo"', "`waiting` must be"),
        ('waiting = ["Todo"]', 'waiting = ["Todo", "Todo"]', "distinct"),
        ("number = 7", "number = true", "`number` must be"),
        ("number = 7", 'number = 7\nmilestone = ""', "milestone title"),
        ('"acme/product"', '"product"', "owner/name"),
        ("[[board]]", "[[boards]]", "unknown key"),
        ("repositories", "repositories =", "cannot read"),
    ],
)
def test_a_mistake_is_named(tmp_path: Path, old: str, new: str, message: str) -> None:
    with pytest.raises(config.ConfigError, match=message):
        _load(tmp_path, BOARD.replace(old, new))


def test_a_board_may_be_listed_once(tmp_path: Path) -> None:
    entry = BOARD[BOARD.index("[[board]]") :]
    with pytest.raises(config.ConfigError, match="twice"):
        _load(tmp_path, BOARD + entry)


def test_an_unknown_board_is_refused(tmp_path: Path) -> None:
    with pytest.raises(config.ConfigError, match="board 8 is not configured"):
        _load(tmp_path, BOARD).board(8)
