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
"""backport-sync candidates: which merged PRs the release branch still lacks."""

import json
from pathlib import Path

import pytest

from release_management.backport_sync.candidates import BranchCommit, MergedPr, on_branch, plan
from release_management.cli import main

SHA = "781f07c" + "0" * 33


def pr(number: int, merged_at: str = "2026-01-01T00:00:00Z", sha: str = SHA) -> MergedPr:
    return MergedPr(number=number, title=f"t{number}", merge_sha=sha, merged_at=merged_at)


def commit(subject: str, body: str = "", sha: str = "a" * 40) -> BranchCommit:
    return BranchCommit(sha=sha, subject=subject, body=body)


def test_subject_number_marks_a_pr_on_the_branch() -> None:
    assert on_branch(pr(3549), [commit("fix x (#3549)")]) is not None


def test_backport_subject_with_two_numbers_counts_the_original() -> None:
    assert on_branch(pr(3549), [commit("fix x (#3549) (#3578)")]) is not None


def test_number_prefix_is_not_a_match() -> None:
    commits = [commit("fix x (#3549)")]
    assert on_branch(pr(35), commits) is None
    assert on_branch(pr(354), commits) is None


def test_cherry_pick_trailer_with_a_short_sha_matches() -> None:
    body = "text\n\n(cherry picked from commit 781f07c)\n"
    assert on_branch(pr(1), [commit("unrelated", body)]) is not None
    assert on_branch(pr(1, sha="9" * 40), [commit("unrelated", body)]) is None


def test_plan_keeps_merge_order() -> None:
    prs = [pr(3, "2026-01-03T00:00:00Z", "3" * 40), pr(1, "2026-01-01T00:00:00Z", "1" * 40)]
    result = plan(prs, [commit("x (#2)")])
    assert [p.number for p in result.to_pick] == [1, 3]


def test_cli_prints_the_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    prs = tmp_path / "prs.json"
    prs.write_text(
        json.dumps(
            [
                {
                    "number": 7,
                    "title": "late",
                    "mergeCommit": {"oid": "7" * 40},
                    "mergedAt": "2026-02-02T00:00:00Z",
                    "labels": [],
                },
                {
                    "number": 3549,
                    "title": "done",
                    "mergeCommit": {"oid": "5" * 40},
                    "mergedAt": "2026-02-01T00:00:00Z",
                    "labels": [],
                },
            ]
        )
    )
    log = tmp_path / "log.txt"
    log.write_text(f"{'b' * 40}\x00fix x (#3549)\x00body\x1e\n\n")
    assert main(["backport-sync", "candidates", "--prs", str(prs), "--branch-log", str(log)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["to_pick"] == [
        {"number": 7, "title": "late", "merge_sha": "7" * 40, "merged_at": "2026-02-02T00:00:00Z"}
    ]
    assert out["already"] == [{"number": 3549, "reason": "subject (#3549) in bbbbbbb"}]


def test_full_uppercase_trailer_sha_matches() -> None:
    body = f"(cherry picked from commit {SHA.upper()})\n"
    assert on_branch(pr(1), [commit("unrelated", body)]) is not None


def test_a_revert_does_not_mark_the_reverted_pr() -> None:
    commits = [commit('Revert "fix x (#3549)" (#3600)')]
    assert on_branch(pr(3549), commits) is None
    assert on_branch(pr(3600), commits) is not None
