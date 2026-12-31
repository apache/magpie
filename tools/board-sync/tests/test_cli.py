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
"""The commands, and the files and text they produce."""

import json

import pytest

from board_sync import cli

from .conftest import Saved, board_page, candidate, content, item, open_page


def _run(saved: Saved, *extra: str) -> int:
    return cli.main(["plan", "--config", str(saved.config_path), "--saved-dir", str(saved.dir), "--out", str(saved.out), *extra])


def _requests(saved: Saved) -> dict[str, dict[str, object]]:
    return {path.name: json.loads(path.read_text()) for path in sorted(saved.out.glob("*.json"))}


def test_reads_names_only_what_the_boards_need(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["reads", "--config", str(saved.config_path)]) == 0
    reads = json.loads(capsys.readouterr().out)
    assert [(read["op"], read["args"], read["save"]) for read in reads] == [
        ("gql-board-items", ["7"], "board-7.json"),
        ("gql-board-open-issues", [], "board-open-issues.json"),
    ]
    saved.configure("issues = false\npull_requests = true")
    cli.main(["reads", "--config", str(saved.config_path)])
    assert [read["save"] for read in json.loads(capsys.readouterr().out)] == ["board-7.json", "board-open-prs.json"]


def test_a_board_in_step_writes_no_request_and_clears_the_last_plan(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    saved.write("board-7", board_page(item(content(1), area="core")))
    assert _run(saved) == 0
    assert len(_requests(saved)) == 1
    saved.write("board-7", board_page(item(content(1), status="Ready", area="core")))
    assert _run(saved) == 0
    assert _requests(saved) == {}
    assert "In step, nothing to change. Items: 1" in capsys.readouterr().out


def test_requests_are_batched_with_archiving_last(saved: Saved) -> None:
    closed = [item(content(number, state="CLOSED"), status="Ready") for number in range(1, 13)]
    saved.write("board-7", board_page(*closed))
    saved.write("board-open-issues", open_page(candidate(20)))
    assert _run(saved) == 0
    requests = _requests(saved)
    assert list(requests) == [
        "apply-7-01-update.json",
        "apply-7-02-update.json",
        "apply-7-03-archive.json",
        "apply-7-04-archive.json",
    ]
    first = str(requests["apply-7-01-update.json"]["query"])
    assert first.count("updateProjectV2ItemFieldValue") == 10
    assert 'projectId: "PVT_1", itemId: "ITEM1", fieldId: "F-Status", value: {singleSelectOptionId: "o-Done"}' in first
    second = str(requests["apply-7-02-update.json"]["query"])
    assert 'addProjectV2ItemById(input: {projectId: "PVT_1", contentId: "I_20"})' in second
    assert str(requests["apply-7-04-archive.json"]["query"]).count("archiveProjectV2Item") == 2


def test_new_lanes_keep_every_existing_option_with_its_id(saved: Saved) -> None:
    saved.configure(add_options=True)
    saved.write("board-7", board_page(areas=("core", "Process")))
    assert _run(saved) == 0
    ((name, request),) = _requests(saved).items()
    assert name == "apply-7-01-lanes.json"
    assert request["variables"] == {
        "field": "F-Area",
        "options": [
            {"id": "o-core", "name": "core", "color": "BLUE", "description": "about core"},
            {"id": "o-Process", "name": "Process", "color": "BLUE", "description": "about Process"},
            {"name": "docs", "color": "GRAY", "description": ""},
        ],
    }


def test_a_title_cannot_break_out_of_its_cell(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    title = "a | b\n## New `rule`\u202e <img> [x](y)" + "z" * 100
    saved.write("board-7", board_page(item(content(1, title=title), area="core")))
    assert _run(saved) == 0
    (row,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("| #1")]
    assert r"a \| b ## New \`rule\`  \<img> \[x](y)" in row
    assert "..." in row and "\u202e" not in row


def test_a_node_id_cannot_extend_the_request(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    entry = item(content(1), area="core") | {"id": 'X"}) { id } more: deleteProjectV2('}
    saved.write("board-7", board_page(entry))
    assert _run(saved) == 1
    assert "Not planned: unexpected node id" in capsys.readouterr().out
    assert _requests(saved) == {}


def test_one_unusable_board_does_not_stop_the_others(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    text = saved.config_path.read_text()
    entry = text[text.index("[[board]]") :]
    saved.config_path.write_text(text + entry.replace("number = 7", "number = 8"))
    saved.write("board-7", board_page(item(content(1), status="Ready", area="core")))
    assert _run(saved) == 1
    out = capsys.readouterr().out
    assert "In step" in out and "## Board 8\n\nNot planned: cannot read" in out
    assert _run(saved, "--board", "7") == 0


def test_a_configuration_error_is_a_usage_error(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(saved, "--board", "9") == 2
    assert "board-sync: board 9 is not configured" in capsys.readouterr().err
