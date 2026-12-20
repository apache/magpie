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
"""Steps 5a, 5c and 6: the label change, the board queries and the ordered apply commands.

Labels: add the close reason's labels (`invalid` by default; `reason_labels`,
from `invalidate.reason_labels` in project.md, overrides them per reason);
remove `needs triage`, the scope label and `pr created` / `pr merged` when set;
`security issue` always stays. `keep_labels` (from
`invalidate.keep_labels` in project.md) spares labels from removal: `scope`
keeps whichever scope label is set, `pr` keeps `pr created` / `pr merged`, and
any other entry is a literal label name. `needs triage` is never kept.

A `defense-in-depth` request has an `outcome` (`reasons.outcome`): `close`
as above; `fix`, which adds the reason's labels without `wontfix`, removes
only `needs triage` (and a stray `wontfix`), and leaves the tracker open and
on the board; `landed` (mode `close` on a tracker with `pr merged` and a
recorded `fix_pr`), which adds the labels without `wontfix`, keeps
`pr merged`, and closes as `completed`.

The board read is written as a query file and run with `-F query=@<file>`;
the archive is the vetted `board-archive-item` operation (never
`deleteProjectV2Item`). The apply plan is the 6a-6f order for one tracker:
rollup first (its URL feeds the closing comment), then the vetted comment,
label, close and archive operations, and the draft-id amend; a `fix` outcome
skips the close and the archive.
"""

import posixpath
from collections.abc import Mapping, Sequence
from typing import Any

from security_management.issue_invalidate import reasons
from security_management.shell import dq, w

KEEP = "security issue"
PR_LABELS = ("pr created", "pr merged")
# The rollup procedures (6a, the 6f amend) run through the tracker dispatcher; it refuses every
# gh-backed operation, so the comment, label, close and board writes go through `vetted-op`.
VETTED = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-invalidate"
VETTED_OP = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate"

BOARD_READ = """query($n: Int!) {
  repository(owner: "{owner}", name: "{name}") {
    issue(number: $n) {
      projectItems(first: 5) {
        nodes { id isArchived project { number } }
      }
    }
  }
}
"""


def _names(value: Any) -> list[str]:
    if isinstance(value, Mapping):
        value = value.get("nodes") or []
    return [str(v.get("name") if isinstance(v, Mapping) else v) for v in value or []]


def _kept(keep_labels: Any, scopes: Sequence[str], needs_triage: str) -> tuple[set[str], list[str]]:
    """Expand `keep_labels` into label names; `needs triage` is dropped with a warning."""
    kept: set[str] = set()
    warnings: list[str] = []
    if isinstance(keep_labels, str):
        keep_labels = [keep_labels]
    for entry in [str(k).strip() for k in keep_labels or []]:
        if entry == "scope":
            kept.update(scopes)
        elif entry == "pr":
            kept.update(PR_LABELS)
        elif entry == needs_triage:
            warnings.append(
                f"keep_labels lists `{needs_triage}`: ignored, it is always removed on invalidate"
            )
        elif entry:
            kept.add(entry)
    return kept, warnings


def labels(data: Mapping[str, Any]) -> dict[str, Any]:
    current = _names(data.get("labels"))
    scopes = [str(s) for s in data.get("scope_labels") or []]
    needs_triage = str(data.get("needs_triage_label") or "needs triage")
    reason = reasons.normalise(data.get("reason"))
    did_mode = reasons.mode(reason, data.get("did_mode"), data.get("defense_in_depth_default"))
    result = reasons.outcome(reason, did_mode, current, data.get("fix_pr"))
    add = reasons.labels_for(reason, data.get("reason_labels"))
    kept, warnings = _kept(data.get("keep_labels"), scopes, needs_triage)
    if result != reasons.CLOSE:
        add = [lbl for lbl in add if lbl != reasons.WONTFIX]
        if not add:
            raise ValueError(
                f"invalidate.reason_labels.{reason} names only `{reasons.WONTFIX}`: "
                "a defense-in-depth tracker kept open or landed needs another label"
            )
    remove = [lbl for lbl in current if lbl == needs_triage]
    if result == reasons.FIX:
        kept |= set(scopes) | set(PR_LABELS)
    elif result == reasons.LANDED:
        kept.add(reasons.PR_MERGED)
    if result != reasons.CLOSE:
        remove += [lbl for lbl in current if lbl == reasons.WONTFIX and lbl not in add]
    remove += [lbl for lbl in current if lbl in scopes and lbl not in kept and lbl not in add]
    remove += [lbl for lbl in current if lbl in PR_LABELS and lbl not in kept and lbl not in add]
    if (
        reason == reasons.DEFENSE_IN_DEPTH
        and result == reasons.CLOSE
        and reasons.PR_MERGED in current
        and not str(data.get("fix_pr") or "").strip()
    ):
        warnings.append(
            "`pr merged` is set but no fix PR is recorded: this closes as `not planned`; "
            "record the PR (security-issue-sync) for the landed close"
        )
    if (
        reason == reasons.DEFENSE_IN_DEPTH
        and result == reasons.CLOSE
        and reasons.PR_MERGED not in current
        and str(data.get("fix_pr") or "").strip()
    ):
        warnings.append(
            f"a fix PR is recorded ({str(data['fix_pr']).strip()}) but `pr merged` is not set: this closes as "
            "`not planned` with `wontfix`; if that PR has merged, sync the tracker (security-issue-sync) or "
            "add `pr merged` first for the landed close (`completed`)"
        )
    out: dict[str, Any] = {
        "reason": reason,
        "did_mode": did_mode,
        "outcome": result,
        "closes": result != reasons.FIX,
        "close_reason": None
        if result == reasons.FIX
        else "completed"
        if result == reasons.LANDED
        else "not planned",
        "archive": result != reasons.FIX,
        "labels_to_add": add,
        "labels_to_remove": remove,
        "security_issue_stays": True,
    }
    spared = [lbl for lbl in current if lbl in kept and (lbl in scopes or lbl in PR_LABELS)]
    if spared:
        out["labels_kept"] = spared
    if warnings:
        out["warnings"] = warnings
    if data.get("number") and data.get("tracker"):
        number = int(data["number"])
        out["commands"] = [f"{VETTED_OP} issue-add-label {number} {dq(lbl)}" for lbl in add] + [
            f"{VETTED_OP} issue-remove-label {number} {dq(lbl)}" for lbl in remove
        ]
    return out


def board(data: Mapping[str, Any]) -> dict[str, Any]:
    owner, _, name = str(data["tracker"]).partition("/")
    number = int(data["number"])
    scratch = str(data["scratch"]).rstrip("/")
    read_file = f"{scratch}/invalidate-{number}-board.graphql"
    out: dict[str, Any] = {
        "read": {
            "file": read_file,
            "query": BOARD_READ.replace("{owner}", owner).replace("{name}", name),
            "command": f"gh api graphql -F query=@{w(read_file)} -F n={number}",
            "select": f"the node whose project.number is {int(data['project_number'])}",
        }
    }
    items = data.get("items")
    if items is not None:
        match = [
            i for i in items if int((i.get("project") or {}).get("number", -1)) == int(data["project_number"])
        ]
        if not match:
            out["archive"] = None
            out["note"] = "not on the board: skip the archive and say so in the rollup"
        elif match[0].get("isArchived"):
            out["archive"] = None
            out["note"] = f"item {match[0]['id']} is already archived"
            out["item_id"] = match[0]["id"]
        else:
            item = str(match[0]["id"])
            out["item_id"] = item
            out["archive"] = {"command": f"{VETTED_OP} board-archive-item {w(item)}"}
    return out


def plan(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    number = int(data["number"])
    scratch = str(data["scratch"]).rstrip("/")
    # rollup-append reads its body file only from the vetted-ops workspace,
    # by an absolute path, so the rollup body goes there and not to scratch.
    workspace = str(data.get("workspace") or "").strip()
    if not workspace.startswith("/"):
        return {
            "ok": False,
            "refused": "workspace is empty or relative: pass the policy's vetted-ops workspace",
        }
    workspace = posixpath.normpath(workspace)
    rollup_file = f"{workspace}/invalidate-{number}-rollup.md"
    close_file = f"{workspace}/invalidate-{number}-close.md"
    label_plan = labels({**data, "tracker": tracker, "number": number})
    result = label_plan["outcome"]
    action = dq(reasons.action_label(label_plan["reason"], result))
    steps: list[dict[str, Any]] = [
        {
            "step": "6a",
            "write": rollup_file,
            "command": f"{VETTED} rollup-append {number} {action} {w(rollup_file)}",
        },
        {
            "step": "6b",
            "write": close_file,
            "command": f"{VETTED_OP} issue-comment {number} {w(close_file)}",
        },
        {"step": "6c", "commands": label_plan["commands"]},
        {
            "step": "6d",
            "command": f"{VETTED_OP} issue-close {number} {dq(str(label_plan['close_reason']))}",
        },
        {
            "step": "6e",
            "command": (
                (board(data).get("archive") or {}).get("command")
                or "the board archive from `board` (skip when not on the board)"
            )
            if "project_number" in data
            else "the board archive from `board` (skip when not on the board)",
        },
        {
            "step": "6f",
            "command": "create the draft (Step 5d plan) when one is owed",
            "draft": bool(data.get("draft_owed")),
        },
        {
            "step": "6f-amend",
            "command": f"{VETTED} rollup-amend-latest {number} {action} {w(rollup_file)}",
            "when": "6a ran with the `<pending>` draft id",
        },
        {
            "step": "6g",
            "command": f"delete {scratch}/invalidate-{number}-* and {workspace}/invalidate-{number}-*",
        },
    ]
    skipped: list[dict[str, str]] = []
    if result == reasons.FIX:
        why = "fix mode: the tracker stays open, on the board, as no-CVE hardening work"
        skipped = [{"step": s["step"], "why": why} for s in steps if s["step"] in ("6d", "6e")]
        steps = [s for s in steps if s["step"] not in ("6d", "6e")]
    return {
        "tracker": tracker,
        "number": number,
        "outcome": result,
        "steps": steps,
        "skipped": skipped,
        "labels": label_plan,
    }
