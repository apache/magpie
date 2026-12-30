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
"""Match merged PRs against the release branch's log; what is left is to pick."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

_SUBJECT_NUMBER = re.compile(r"\(#(\d+)\)")
_TRAILER = re.compile(r"\(cherry picked from commit ([0-9a-fA-F]{7,40})\)")


@dataclass(frozen=True)
class MergedPr:
    number: int
    title: str
    merge_sha: str
    merged_at: str


@dataclass(frozen=True)
class BranchCommit:
    sha: str
    subject: str
    body: str


@dataclass(frozen=True)
class SyncPlan:
    to_pick: tuple[MergedPr, ...]
    already: tuple[tuple[int, str], ...]


def _own_subject(subject: str) -> str:
    """The subject without the quoted subject a `Revert "…"` commit names.

    A revert's subject carries the reverted change's `(#N)`, which must not
    mark that change as on the branch; the revert PR's own trailing `(#R)` stays.
    """
    prefix = 'Revert "'
    if subject.startswith(prefix):
        end = subject.rfind('"')
        if end >= len(prefix):
            return subject[end + 1 :]
    return subject


def on_branch(pr: MergedPr, commits: Sequence[BranchCommit]) -> str | None:
    """Why the PR is already on the branch, or `None` when it is not."""
    merge_sha = pr.merge_sha.lower()
    for c in commits:
        if any(int(n) == pr.number for n in _SUBJECT_NUMBER.findall(_own_subject(c.subject))):
            return f"subject (#{pr.number}) in {c.sha[:7]}"
        if merge_sha and any(merge_sha.startswith(t.lower()) for t in _TRAILER.findall(c.body)):
            return f"cherry-picked as {c.sha[:7]}"
    return None


def plan(prs: Sequence[MergedPr], commits: Sequence[BranchCommit]) -> SyncPlan:
    to_pick: list[MergedPr] = []
    already: list[tuple[int, str]] = []
    for pr in sorted(prs, key=lambda p: (p.merged_at, p.number)):
        reason = on_branch(pr, commits)
        if reason is None:
            to_pick.append(pr)
        else:
            already.append((pr.number, reason))
    return SyncPlan(to_pick=tuple(to_pick), already=tuple(already))
