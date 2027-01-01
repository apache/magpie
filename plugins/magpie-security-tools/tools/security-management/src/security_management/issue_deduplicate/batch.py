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
"""Step 5: every confirmed merge as one checked manifest.

When the approved vetted-ops policy batches private-tracker writes
(`approval` is `batch` or `none`), items 1 to 5 of one or more confirmed
merges, and the comments that carry a duplicate's material over, run as one
manifest under one prompt. Under `each` this answers `mode: single` and every
merge goes through `apply-plan`.

The order is the single plan's. Per kept tracker its merged body comes first:
one body holds every duplicate merged into it. Then per duplicate: its
material on the kept tracker, the two rollup entries (each side's legacy
folds first), the label, and the close last. The runner stops at the first
failure, so a duplicate is never closed before its content has landed, and a
stopped batch resumes without repeating a write.

Item 7 is in the manifest when it keeps the duplicate's CVE ID for the next
issue (three tracker writes, before the close); `kept_files` carries the text
of its files. Item 6 (the CVE JSON), which needs the merged body on the
tracker, and an item 7 that retracts, which has its own gate, never are:
`after` lists them, one entry per kept tracker for item 6.
"""

import posixpath
import re
from collections.abc import Mapping
from typing import Any

from security_management.issue_deduplicate.apply import keep_unused
from security_management.issue_deduplicate.gate import DUPLICATE
from security_management.issue_deduplicate.render import keeps, labels
from security_management.shell import w

CALLER = "security-issue-deduplicate"
APPROVALS = ("each", "batch", "none")
MAX_ENTRIES = 200
ITEMS = frozenset(range(1, 8))
TRACKER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"
# A Jira or local-files tracker ID (`SEC-0012`); a GitHub issue is a positive number.
_BACKEND_ID = re.compile(r"[A-Za-z][A-Za-z0-9._-]*-[0-9]+")


class _Refused(Exception):
    pass


def _tracker(side: Any, name: str) -> str:
    value = side.get("number") if isinstance(side, Mapping) else None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return str(value)
    if isinstance(value, str):
        text = value.strip().removeprefix("#")
        if re.fullmatch(r"[0-9]+", text) and int(text) > 0:
            return str(int(text))
        if _BACKEND_ID.fullmatch(text):
            return text
    raise _Refused(f"{name}: {value!r} is not a tracker number or ID")


def _items(merge: Mapping[str, Any], drop: str) -> set[int]:
    raw = merge.get("items")
    if (
        not isinstance(raw, list)
        or not raw
        or any(isinstance(n, bool) or not isinstance(n, int) or n not in ITEMS for n in raw)
    ):
        raise _Refused(f"the merge of {drop} needs its confirmed items, a list of numbers from 1 to 7")
    return set(raw)


def _material(merge: Mapping[str, Any], drop: str, workspace: str) -> list[str]:
    raw = merge.get("material") or []
    if not isinstance(raw, list):
        raise _Refused(f"material of {drop} must be a list of comment files")
    files = []
    for value in raw:
        path = posixpath.normpath(str(value))
        if "\n" in path or posixpath.dirname(path) != workspace:
            raise _Refused(f"{value!r} is not a file in the workspace {workspace}")
        files.append(path)
    return files


def _folds(side: Mapping[str, Any], number: str) -> list[dict[str, Any]]:
    folds = side.get("legacy_comments") or []
    try:
        return [
            {"op": "rollup-fold", "params": [number, str(int(fold["comment_id"])), str(fold["action"])]}
            for fold in folds
        ]
    except KeyError, TypeError, ValueError:
        raise _Refused(f"legacy_comments of {number} needs a comment_id and an action each") from None


def plan(data: Mapping[str, Any]) -> dict[str, Any]:
    try:
        return _plan(data)
    except _Refused as refused:
        return {"ok": False, "refused": str(refused)}


def _plan(data: Mapping[str, Any]) -> dict[str, Any]:
    approval = str(data.get("approval") or "each").strip().lower()
    if approval not in APPROVALS:
        raise _Refused(f"approval {approval!r} is not one of {', '.join(APPROVALS)}")
    workspace = str(data.get("workspace") or "").strip()
    if not workspace.startswith("/"):
        raise _Refused("workspace is empty or relative: pass the policy's vetted-ops workspace")
    workspace = posixpath.normpath(workspace)
    merges = data.get("merges")
    if not isinstance(merges, list) or not merges or not all(isinstance(m, Mapping) for m in merges):
        raise _Refused("merges must be a list of the confirmed merges")
    duplicate = str(data.get("duplicate_label") or DUPLICATE)

    groups: dict[str, list[tuple[str, set[int], Mapping[str, Any]]]] = {}
    dropped: set[str] = set()
    for merge in merges:
        keep, drop = _tracker(merge.get("keep"), "keep"), _tracker(merge.get("drop"), "drop")
        if merge.get("blockers"):
            raise _Refused(f"the merge of {drop} into {keep} has an open blocker: resolve it or leave it out")
        if keep == drop:
            raise _Refused(f"{keep} is both the kept and the dropped tracker")
        if drop in dropped:
            raise _Refused(f"{drop} is dropped twice: a tracker has one kept side")
        dropped.add(drop)
        groups.setdefault(keep, []).append((drop, _items(merge, drop), merge))
    for keep in groups:
        if keep in dropped:
            raise _Refused(
                f"{keep} is kept by one merge and dropped by another: run them one after the other"
            )

    if approval == "each":
        return {"ok": True, "mode": "single", "then": "run apply-plan for each merge"}

    ops: list[dict[str, Any]] = []
    files: list[str] = []
    after: list[dict[str, Any]] = []
    kept_files: list[dict[str, str]] = []

    def write(op: str, *params: str, file: str) -> None:
        files.append(file)
        ops.append({"op": op, "params": [*params, file]})

    for keep, members in groups.items():
        if len({1 in items for _, items, _ in members}) > 1:
            raise _Refused(f"item 1 of {keep} is confirmed for some merges only: one body holds all of them")
        if 1 in members[0][1]:
            write("issue-edit-body", keep, file=f"{workspace}/dedupe-{keep}-body.md")
        for drop, items, merge in members:
            for path in _material(merge, drop, workspace):
                write("issue-comment", keep, file=path)
            kept_label, dropped_label = labels(merge)
            if 2 in items:
                ops += _folds(merge["keep"], keep)
                write("rollup-append", keep, kept_label, file=f"{workspace}/dedupe-{drop}-kept.md")
            if 3 in items:
                ops += _folds(merge["drop"], drop)
                write("rollup-append", drop, dropped_label, file=f"{workspace}/dedupe-{drop}-dropped.md")
            if 4 in items:
                ops.append({"op": "issue-add-label", "params": [drop, duplicate]})
            if 7 in items and keeps(merge):
                if not data.get("tracker"):
                    raise _Refused(
                        f"tracker is required to keep the CVE ID of {drop}: the record links to it"
                    )
                kept = keep_unused(
                    {**merge, "tracker": data["tracker"], "platform": data.get("platform")}, workspace
                )
                if kept["ok"] is False:
                    raise _Refused(f"item 7 of {drop}: {kept['refused']}")
                ops += kept["ops"]
                kept_files += kept["files"]
                files += [f["path"] for f in kept["files"]]
            elif 7 in items:
                after.append({"item": 7, "keep": keep, "drop": drop})
            if 5 in items:
                ops.append({"op": "issue-close", "params": [drop, "not planned"]})
        if any(6 in items for _, items, _ in members):
            after.append({"item": 6, "keep": keep})

    if len(set(files)) != len(files):
        raise _Refused("a file is used twice: each write has its own file")
    if len(ops) > MAX_ENTRIES:
        raise _Refused(f"{len(ops)} writes exceed one batch of {MAX_ENTRIES}: split it between kept trackers")
    after.sort(key=lambda step: step["item"])
    if not ops:
        return {"ok": True, "mode": "none", "after": after}
    manifest_path = f"{workspace}/batch-dedupe.json"
    entry = "vetted-op-tracker-batch-unprompted" if approval == "none" else "vetted-op-tracker-batch"
    return {
        "ok": True,
        "mode": "batch",
        "files": files,
        "kept_files": kept_files,
        "manifest_path": manifest_path,
        "manifest": {"version": 1, "ops": ops},
        "check": f"{READ} --caller {CALLER} batch-check {w(manifest_path)}",
        "run": f"{TRACKER} {entry} --caller {CALLER} --expect <digest> {w(manifest_path)}",
        "closes": [drop for members in groups.values() for drop, items, _ in members if 5 in items],
        "stays_open": list(groups),
        "after": after,
    }
