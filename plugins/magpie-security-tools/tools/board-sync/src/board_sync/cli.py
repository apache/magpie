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
"""List the reads a run needs, then plan the changes from what they saved. Never calls GitHub."""

import argparse
import json
import sys
from pathlib import Path

from .config import Board, Config, ConfigError, load
from .plan import PlanError, plan_board
from .render import text, write_requests
from .saved import Item, SavedError, load_board, load_open

ISSUES = "board-open-issues.json"
PULL_REQUESTS = "board-open-prs.json"


def _reads(boards: tuple[Board, ...]) -> list[dict[str, object]]:
    """The vetted reads the boards need, each with the name to save it under."""
    reads: list[dict[str, object]] = [{"op": "gql-board-items", "args": [str(board.number)], "save": f"board-{board.number}.json"} for board in boards]
    if any(board.issues for board in boards):
        reads.append({"op": "gql-board-open-issues", "args": [], "save": ISSUES})
    if any(board.pull_requests for board in boards):
        reads.append({"op": "gql-board-open-prs", "args": [], "save": PULL_REQUESTS})
    return reads


def _candidates(board: Board, saved: Path) -> tuple[Item, ...]:
    issues = load_open(saved / ISSUES) if board.issues else ()
    return issues + (load_open(saved / PULL_REQUESTS) if board.pull_requests else ())


def _plan(config: Config, boards: tuple[Board, ...], saved: Path, out: Path) -> int:
    failed = False
    for board in boards:
        try:
            plan = plan_board(config, board, load_board(saved / f"board-{board.number}.json"), _candidates(board, saved))
            print(text(plan, write_requests(plan, out)))
        except (PlanError, SavedError) as error:
            failed = True
            print(f"## Board {board.number}\n\nNot planned: {error}\n")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="board-sync", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    reads = commands.add_parser("reads", help="list the vetted reads to run first, as JSON")
    plan = commands.add_parser("plan", help="plan the changes from the saved reads")
    for command in (reads, plan):
        command.add_argument("--config", type=Path, required=True, help="the project's board-sync.toml")
        command.add_argument("--board", type=int, action="append", help="only this board (repeatable)")
    plan.add_argument("--saved-dir", type=Path, required=True, help="where the reads were saved")
    plan.add_argument("--out", type=Path, required=True, help="directory for the request files")
    args = parser.parse_args(argv)
    try:
        config = load(args.config)
        boards = tuple(config.board(number) for number in dict.fromkeys(args.board)) if args.board else config.boards
    except ConfigError as error:
        print(f"board-sync: {error}", file=sys.stderr)
        return 2
    if args.command == "reads":
        print(json.dumps(_reads(boards), indent=2))
        return 0
    return _plan(config, boards, args.saved_dir, args.out)


if __name__ == "__main__":
    sys.exit(main())
