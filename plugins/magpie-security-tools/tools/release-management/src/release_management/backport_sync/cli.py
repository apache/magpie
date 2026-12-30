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
"""`release-management backport-sync candidates` — prints the plan as JSON, runs nothing.

`--prs` is the JSON a vetted read `pr-list-milestone` printed; `--branch-log` is
the release branch's log in the `%H%x00%s%x00%b%x1e` format, both saved to files.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from release_management.backport_sync.candidates import BranchCommit, MergedPr, plan
from release_management.cli import emit

FAMILY = "backport-sync"


def add_parsers(sub: Any) -> None:
    parser = sub.add_parser(FAMILY, help="backport-sync: which merged PRs the release branch still lacks")
    commands = parser.add_subparsers(dest="command", required=True)
    c = commands.add_parser("candidates", help="the PRs still to pick onto the release branch")
    c.add_argument("--prs", required=True, help="file holding the `pr-list-milestone` JSON")
    c.add_argument("--branch-log", required=True, help="file holding the release branch's log")


def _prs(path: str) -> list[MergedPr]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        MergedPr(
            number=int(item["number"]),
            title=str(item.get("title", "")),
            merge_sha=str((item.get("mergeCommit") or {}).get("oid", "")),
            merged_at=str(item.get("mergedAt", "")),
        )
        for item in data
    ]


def _commits(path: str) -> list[BranchCommit]:
    commits: list[BranchCommit] = []
    for record in Path(path).read_text(encoding="utf-8").split("\x1e"):
        if not record.strip():
            continue
        sha, _, rest = record.strip().partition("\x00")
        subject, _, body = rest.partition("\x00")
        commits.append(BranchCommit(sha=sha, subject=subject, body=body))
    return commits


def dispatch(args: argparse.Namespace) -> int:
    try:
        prs = _prs(args.prs)
        commits = _commits(args.branch_log)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        emit({"ok": False, "refused": f"unreadable input: {exc!r}"})
        return 2
    result = plan(prs, commits)
    emit(
        {
            "to_pick": [
                {"number": p.number, "title": p.title, "merge_sha": p.merge_sha, "merged_at": p.merged_at}
                for p in result.to_pick
            ],
            "already": [{"number": n, "reason": r} for n, r in result.already],
        }
    )
    return 0
