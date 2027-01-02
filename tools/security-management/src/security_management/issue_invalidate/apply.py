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

A tracker whose CVE ID is kept for the next issue (`keep_cve`, the
`shared.unused_cve` fields the hard stop decided on) gives the ID up first:
its field, its `cve allocated` label, then the ledger record.

The board read is written as a query file and run with `-F query=@<file>`;
the archive is the vetted `board-archive-item` operation (never
`deleteProjectV2Item`). The apply plan is the 6a-6f order for one tracker:
rollup first (its URL feeds the closing comment), then the vetted comment,
label, close and archive operations, and the draft-id amend; a `fix` outcome
skips the close and the archive.

The bulk batch plan groups two or more confirmed trackers into two checked
manifests when the approved policy batches private-tracker writes: every
tracker's rollup entry first, so the closing comments can link the permalinks
the first batch prints, then every tracker's closing comment, label change,
close and board archive in the confirmed order.
"""

import posixpath
from collections.abc import Mapping, Sequence
from typing import Any

from security_management.issue_invalidate import reasons
from security_management.shared import unused_cve
from security_management.shell import dq, w

KEEP = "security issue"
PR_LABELS = ("pr created", "pr merged")
# The rollup procedures (6a, the 6f amend) run through the tracker dispatcher; it refuses every
# gh-backed operation, so the comment, label, close and board writes go through `vetted-op`.
VETTED = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-invalidate"
VETTED_OP = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate"
CALLER = "security-issue-invalidate"
APPROVALS = ("each", "batch", "none")
MAX_ENTRIES = 200
BATCH = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"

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


def _keep_cve(data: Mapping[str, Any], number: int, workspace: str) -> dict[str, Any] | None:
    """The writes that free this tracker's CVE ID, when the user chose to keep it; a refusal raises."""
    given = data.get("keep_cve")
    if not given:
        return None
    if not isinstance(given, Mapping):
        raise ValueError("keep_cve is an object: cve_id, state, shared, ledger, unused_ids, date")
    kept = unused_cve.keep_plan(
        {
            **given,
            "tracker": data["tracker"],
            "platform": data.get("platform"),
            "number": number,
            "labels": data.get("labels"),
            "workspace": workspace,
            "caller": CALLER,
        }
    )
    if kept["ok"] is False:
        raise ValueError(str(kept["refused"]))
    return kept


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
    kept = _keep_cve(data, number, workspace)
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
    if kept:
        steps.insert(
            0,
            {
                "step": "6-cve",
                "files": kept["files"],
                "commands": kept["commands"],
                "on_failure": kept["on_failure"],
            },
        )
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


def _tracker_number(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise ValueError(f"{value!r} is not an issue number")
    text = str(value).strip().lstrip("#")
    if not text.isdigit() or int(text) < 1:
        raise ValueError(f"{value!r} is not an issue number")
    return int(text)


def _batch(
    phase: str,
    manifest_name: str,
    ops: list[dict[str, Any]],
    workspace: str,
    approval: str,
) -> dict[str, Any]:
    if len(ops) > MAX_ENTRIES:
        return {
            "ok": False,
            "refused": f"{len(ops)} entries in the {phase} batch exceed one batch of {MAX_ENTRIES}: split them",
        }
    manifest_path = f"{workspace}/{manifest_name}"
    entry = "vetted-op-tracker-batch-unprompted" if approval == "none" else "vetted-op-tracker-batch"
    return {
        "manifest_path": manifest_path,
        "manifest": {"version": 1, "ops": ops},
        "check": f"{READ} --caller {CALLER} batch-check {w(manifest_path)}",
        "run": f"{BATCH} {entry} --caller {CALLER} --expect <digest> {w(manifest_path)}",
    }


def batch_plan(data: Mapping[str, Any]) -> dict[str, Any]:
    approval = str(data.get("approval") or "each").strip().lower()
    if approval not in APPROVALS:
        return {"ok": False, "refused": f"approval {approval!r} is not one of {', '.join(APPROVALS)}"}
    tracker = str(data["tracker"])
    workspace = str(data.get("workspace") or "").strip()
    if not workspace.startswith("/"):
        return {
            "ok": False,
            "refused": "workspace is empty or relative: pass the policy's vetted-ops workspace",
        }
    workspace = posixpath.normpath(workspace)
    raw = data.get("trackers")
    if raw is not None and not isinstance(raw, list):
        return {"ok": False, "refused": "trackers must be a list of confirmed trackers"}
    items: list[tuple[int, dict[str, Any]]] = []
    seen: set[int] = set()
    for value in raw or []:
        if not isinstance(value, Mapping):
            return {"ok": False, "refused": "each tracker is an object of apply-plan fields"}
        try:
            number = _tracker_number(value.get("number"))
        except ValueError as exc:
            return {"ok": False, "refused": str(exc)}
        if number in seen:
            return {"ok": False, "refused": f"tracker {number} is listed twice: one apply plan per tracker"}
        seen.add(number)
        items.append((number, dict(value)))
    if not items:
        return {"ok": False, "refused": "trackers is empty: nothing was confirmed"}
    scratch = str(data.get("scratch") or "").rstrip("/")
    if approval == "each" or len(items) == 1:
        plans = []
        for number, item in items:
            result = plan(
                {
                    **item,
                    "tracker": tracker,
                    "number": number,
                    "workspace": workspace,
                    "scratch": item.get("scratch") or scratch,
                }
            )
            if result.get("ok") is False:
                return result
            plans.append(result)
        return {"ok": True, "mode": "single", "plans": plans}
    rollup_ops: list[dict[str, Any]] = []
    write_ops: list[dict[str, Any]] = []
    trackers_out: list[dict[str, Any]] = []
    for number, item in items:
        merged = {
            **item,
            "tracker": tracker,
            "number": number,
            "workspace": workspace,
            "scratch": item.get("scratch") or scratch,
        }
        label_plan = labels(merged)
        outcome = label_plan["outcome"]
        reason = label_plan["reason"]
        action = reasons.action_label(reason, outcome)
        rollup_file = f"{workspace}/invalidate-{number}-rollup.md"
        close_file = f"{workspace}/invalidate-{number}-close.md"
        rollup_ops.append({"op": "rollup-append", "params": [str(number), action, rollup_file]})
        kept = _keep_cve(merged, number, workspace)
        if kept:
            write_ops += kept["ops"]
        write_ops.append({"op": "issue-comment", "params": [str(number), close_file]})
        for label in label_plan["labels_to_add"]:
            write_ops.append({"op": "issue-add-label", "params": [str(number), label]})
        for label in label_plan["labels_to_remove"]:
            write_ops.append({"op": "issue-remove-label", "params": [str(number), label]})
        record: dict[str, Any] = {
            "number": number,
            "reason": reason,
            "outcome": outcome,
            "action_label": action,
            "rollup_file": rollup_file,
            "close_file": close_file,
            "labels_to_add": list(label_plan["labels_to_add"]),
            "labels_to_remove": list(label_plan["labels_to_remove"]),
        }
        if kept:
            record["kept_cve"] = {"cve_id": kept["cve_id"], "files": kept["files"]}
        if "labels_kept" in label_plan:
            record["labels_kept"] = label_plan["labels_kept"]
        if "warnings" in label_plan:
            record["warnings"] = label_plan["warnings"]
        if outcome != reasons.FIX:
            archive_item = None
            if "project_number" in item:
                if "items" not in item:
                    return {
                        "ok": False,
                        "refused": (
                            f"tracker {number} has no board items: run board and pass items, even [] when it is not "
                            "on the board"
                        ),
                    }
                board_out = board(merged)
                if board_out.get("archive"):
                    archive_item = str(board_out.get("item_id") or "")
                    if not archive_item:
                        return {
                            "ok": False,
                            "refused": f"tracker {number} board archive has no item_id: rerun board",
                        }
                else:
                    record["board_note"] = board_out.get("note") or "not on the board: nothing archived"
            else:
                record["board_note"] = "no project board configured: nothing archived"
            write_ops.append({"op": "issue-close", "params": [str(number), str(label_plan["close_reason"])]})
            if archive_item:
                write_ops.append({"op": "board-archive-item", "params": [archive_item]})
                record["archive_item_id"] = archive_item
        trackers_out.append(record)
    rollups = _batch("rollups", "batch-invalidate-rollups.json", rollup_ops, workspace, approval)
    if rollups.get("ok") is False:
        return rollups
    writes = _batch("writes", "batch-invalidate-writes.json", write_ops, workspace, approval)
    if writes.get("ok") is False:
        return writes
    return {
        "ok": True,
        "mode": "batch",
        "approval": approval,
        "trackers": trackers_out,
        "rollups": rollups,
        "writes": writes,
    }
