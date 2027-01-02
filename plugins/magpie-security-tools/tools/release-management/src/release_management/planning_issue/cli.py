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
"""`release-management planning-issue authors`: prints JSON, reads saved files, runs nothing."""

import argparse
from pathlib import Path
from typing import Any

from release_management.cli import emit
from release_management.planning_issue import authors

FAMILY = "planning-issue"


def _read(path: str | None, what: str) -> list[dict[str, Any]]:
    if path is None:
        return []
    return authors.parse_objects(Path(path).read_text(encoding="utf-8"), what)


def add_parsers(sub: Any) -> None:
    parser = sub.add_parser(FAMILY, help="which authors on a planning issue are committers on the repository")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("authors", help="whether the opener counts, and which comments do")
    check.add_argument("--issue", required=True, help="the saved issue: {url, login, association}")
    check.add_argument(
        "--comments", help="the saved comments, one per line: {id, url, created_at, login, association}"
    )
    check.add_argument("--permissions", help="the saved permission reads, one per line: {login, permission}")


def dispatch(args: argparse.Namespace) -> int:
    try:
        out = authors.decide(
            _read(args.issue, "the issue file"),
            _read(args.comments, "the comments file"),
            _read(args.permissions, "the permissions file"),
        )
    except (authors.InputError, OSError, UnicodeDecodeError) as exc:
        emit({"ok": False, "refused": str(exc)})
        return 2
    emit(out)
    return 0
