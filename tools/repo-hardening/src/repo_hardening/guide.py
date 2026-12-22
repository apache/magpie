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

"""Plan, reconcile and recap of a guided hardening session.

Pure functions over the ``guide`` block of ``repo-health-state.json`` and the
``--out`` summary of ``repo-hardening-report``, and the ``repo-hardening-guide``
command (:func:`main`) that stores the block.  The functions read and write
nothing: only the command does I/O, and it saves a block only after
``record_guide`` has validated it.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from repo_hardening import measures as catalogue_measures
from repo_hardening.results import InputError, preflight_dir, state_module

CATEGORY_ORDER = ("BR", "WF", "SC", "CL", "DP", "RL", "CC", "MN", "ASF")
_OPEN = ("GAP", "UNKNOWN")
_STATUS_ORDER = ("pending", "in_progress", "applied", "verified", "skipped", "opt-out-proposed")


def _stamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _category_index(category: object) -> int:
    return CATEGORY_ORDER.index(category) if category in CATEGORY_ORDER else len(CATEGORY_ORDER)


def _sort_key(row: Mapping[str, Any]) -> tuple[int, int, str]:
    return (row["priority"], _category_index(row.get("category")), row["id"])


def _target(summary: Mapping[str, Any]) -> int | None:
    return (summary.get("target") or {}).get("priority")


def _open_rows(summary: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return sorted((r for r in summary.get("results", []) if r.get("status") in _OPEN), key=_sort_key)


def _within(row: Mapping[str, Any], target: int | None) -> bool:
    return target is None or row["priority"] <= target


def build_plan(summary: Mapping[str, Any]) -> tuple[list[dict], list[str]]:
    """Plan items for GAP and UNKNOWN measures within the target, and the IDs beyond it."""
    target = _target(summary)
    rows = _open_rows(summary)
    plan = [{"id": r["id"], "level": r["priority"], "status": "pending"} for r in rows if _within(r, target)]
    later = [r["id"] for r in rows if not _within(r, target)]
    return plan, later


def new_session(
    summary: Mapping[str, Any] | None,
    depth: str,
    known_terms: list[str],
    now: datetime,
    pointer: str = "unasked",
) -> dict:
    """A fresh, active session block for *summary*.

    Without a summary (a session saved before the first audit, so that a pause
    in the early steps keeps the learning choice) the plan is empty and the
    audit fields are null; a later ``reconcile`` fills them in.
    """
    stamp = _stamp(now)
    block: dict[str, Any] = {
        "status": "active",
        "started_at": stamp,
        "updated_at": stamp,
        "learning": {"depth": depth, "known_terms": list(known_terms)},
        "pointer": pointer,
        "profile": None,
        "project_type": None,
        "target_level": None,
        "review_policy": None,
        "audit_checked_at": None,
        "plan": [],
        "later": [],
        "deferred": [],
    }
    if summary is None:
        return block
    plan, later = build_plan(summary)
    target = summary.get("target") or {}
    block.update(
        {
            "profile": summary.get("profile"),
            "project_type": target.get("project_type"),
            "target_level": target.get("priority"),
            "review_policy": summary.get("review_policy"),
            "audit_checked_at": stamp,
            "plan": plan,
            "later": later,
        }
    )
    return block


def _plan_key(item: Mapping[str, Any]) -> tuple[int, int, str]:
    parts = str(item["id"]).split("-")
    return (item["level"], _category_index(parts[1] if len(parts) > 1 else None), item["id"])


#: The plan statuses ``defer`` moves to later: work not started, or skipped.
DEFERRABLE = ("pending", "skipped")


def defer(session: Mapping[str, Any], measure: str, now: datetime) -> dict:
    """Move *measure* from the plan to ``later`` and remember the choice.

    ``KeyError`` when it is not planned; ``ValueError`` when its status is not
    ``pending`` or ``skipped`` (work in flight or done stays in the plan).
    """
    block = copy.deepcopy(dict(session))
    plan = block.get("plan", [])
    item = next((entry for entry in plan if entry["id"] == measure), None)
    if item is None:
        raise KeyError(measure)
    if item["status"] not in DEFERRABLE:
        raise ValueError(
            f"{measure} is {item['status']}; only {' or '.join(DEFERRABLE)} measures can be moved to later"
        )
    block["plan"] = [item for item in plan if item["id"] != measure]
    later = [m for m in block.get("later", []) if m != measure]
    block["later"] = [*later, measure]
    deferred = [m for m in block.get("deferred", []) if m != measure]
    block["deferred"] = [*deferred, measure]
    block["updated_at"] = _stamp(now)
    return block


def pull(session: Mapping[str, Any], measure: str, level: int, now: datetime) -> dict:
    """Move *measure* from ``later`` into the plan as a pinned pending item; ``KeyError`` when not in later."""
    block = copy.deepcopy(dict(session))
    if measure not in block.get("later", []):
        raise KeyError(measure)
    stamp = _stamp(now)
    block["later"] = [m for m in block["later"] if m != measure]
    block["deferred"] = [m for m in block.get("deferred", []) if m != measure]
    item = {"id": measure, "level": level, "status": "pending", "pinned": True, "at": stamp}
    block["plan"] = sorted([*block.get("plan", []), item], key=_plan_key)
    block["updated_at"] = stamp
    return block


def reconcile(
    session: Mapping[str, Any], summary: Mapping[str, Any], now: datetime
) -> tuple[dict, list[str]]:
    """Bring *session* in line with a fresh audit; returns the new block and the changes, one per line."""
    block = copy.deepcopy(dict(session))
    stamp = _stamp(now)
    by_id = {r["id"]: r for r in summary.get("results", [])}
    changes: list[str] = []
    plan: list[dict] = []
    target = _target(summary)
    for item in block.get("plan", []):
        measure = item["id"]
        current = by_id.get(measure)
        if current is None:
            changes.append(f"{measure} is no longer in the catalogue results; dropped from the plan.")
            continue
        result = current["status"]
        if result == "OPTED-OUT":
            changes.append(f"{measure} is now opted out; dropped from the plan.")
            continue
        if result == "PASS":
            if item["status"] != "verified":
                changes.append(f"{measure} now passes; marked verified.")
                item["status"] = "verified"
                item["at"] = stamp
        elif item["status"] == "verified":
            changes.append(f"{measure} passed before but is {result} again; back to pending.")
            item["status"] = "pending"
            item["note"] = f"Was verified, {result} again on the audit of {stamp}."
            item["at"] = stamp
        elif not item.get("pinned") and not _within(current, target) and item["status"] in DEFERRABLE:
            changes.append(f"{measure} is beyond the new target; moved to later.")
            continue
        elif not item.get("pinned") and not _within(current, target) and item["status"] == "in_progress":
            changes.append(
                f"{measure} is beyond the new target but in progress; kept in the plan with its note."
            )
        elif item["status"] == "applied":
            changes.append(
                f"{measure} was applied but is still {result}; kept as applied (change not merged yet?)."
            )
        item["level"] = current["priority"]
        plan.append(item)
    planned = {item["id"] for item in session.get("plan", [])}
    open_ids = {r["id"] for r in _open_rows(summary)}
    was_deferred = list(block.get("deferred", []))
    for measure in was_deferred:
        if measure not in open_ids:
            changes.append(f"{measure} was moved to later and is no longer open; dropped from later.")
    deferred = [m for m in was_deferred if m in open_ids]
    later: list[str] = []
    for row in _open_rows(summary):
        if row["id"] in deferred:
            later.append(row["id"])
        elif _within(row, target):
            if row["id"] not in planned:
                plan.append({"id": row["id"], "level": row["priority"], "status": "pending", "new": True})
                changes.append(
                    f"{row['id']} is a new {row['status']} within the target; appended to the plan."
                )
        elif row["id"] not in {i["id"] for i in plan}:
            later.append(row["id"])
    plan.sort(key=_plan_key)
    block["plan"] = plan
    block["later"] = later
    block["deferred"] = deferred
    target_info = summary.get("target") or {}
    block["profile"] = summary.get("profile")
    block["target_level"] = target_info.get("priority")
    block["project_type"] = target_info.get("project_type")
    block["review_policy"] = summary.get("review_policy")
    block["audit_checked_at"] = stamp
    block["updated_at"] = stamp
    return block, changes


def mark(session: Mapping[str, Any], measure: str, status: str, note: str | None, now: datetime) -> dict:
    """A copy of *session* with *measure* set to *status*; ``KeyError`` when it is not in the plan."""
    block = copy.deepcopy(dict(session))
    for item in block["plan"]:
        if item["id"] == measure:
            stamp = _stamp(now)
            item["status"] = status
            item["at"] = stamp
            if note is not None:
                item["note"] = note
            block["updated_at"] = stamp
            return block
    raise KeyError(measure)


def next_item(session: Mapping[str, Any]) -> dict | None:
    """The first plan item still ``pending`` or ``in_progress``."""
    for item in session.get("plan", []):
        if item["status"] in ("pending", "in_progress"):
            return item
    return None


def recap(session: Mapping[str, Any]) -> str:
    """A short resume summary: learning depth, profile, type, target, counts and the next measure."""
    plan = session.get("plan", [])
    counts = ", ".join(
        f"{name}: {sum(1 for i in plan if i['status'] == name)}"
        for name in _STATUS_ORDER
        if any(i["status"] == name for i in plan)
    )
    depth = (session.get("learning") or {}).get("depth", "unset")
    target = session.get("target_level")
    nxt = next_item(session)
    lines = [
        f"Learning depth: {depth}",
        f"Profile: {session.get('profile') or 'unknown'}",
        f"Project type: {session.get('project_type') or 'unknown'}",
        f"Target level: {target if target is not None else 'none (everything)'}",
        f"Plan: {counts or 'empty'}",
        f"Next measure: {nxt['id'] if nxt else 'nothing left in the plan'}",
    ]
    if session.get("audit_checked_at") is None:
        lines[-2:] = ["Plan: not built yet (no audit run in this session)"]
    if session.get("step") is not None:
        lines.append(f"Paused at step: {session['step']}")
    if session.get("later"):
        lines.append(f"Later: {len(session['later'])} measure(s)")
    return "\n".join(lines)


# --- command --------------------------------------------------------------------

MAX_NOTE = 120
MAX_STEP = 7
MAX_TERM = 40
#: A known term is a glossary slug: lowercase words joined by single hyphens.
TERM_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
#: ``verified`` is never marked by hand: only ``reconcile`` sets it, from a PASS.
UNMARKABLE = frozenset({"verified"})
#: What the command needs from the state module; an older pre-flight lacks some.
_STATE_API = (
    "DEPTHS",
    "ITEM_STATUSES",
    "GUIDE_KEY",
    "guide",
    "record_guide",
    "clear_guide",
    "validate_guide",
)
OLD_CHECKER = "the installed checker predates the guide; run setup update"


class GuideError(Exception):
    """A request the command refuses; the state file is left as it is."""


def _common() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--project-root", type=Path, default=Path(), help="repository (default: cwd)")
    parent.add_argument("--preflight-dir", type=Path, help="directory holding setup_preflight")
    parent.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    return parent


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-guide",
        description="Plan, pause and resume a guided hardening session stored in repo-health-state.json.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    common = _common()
    start = sub.add_parser(
        "start", parents=[common], help="begin a session, from a report summary or before one"
    )
    start.add_argument(
        "--summary", type=Path, help="the repo-hardening-report --out file; without it the plan starts empty"
    )
    start.add_argument("--depth", required=True, help="full, targeted or brief")
    start.add_argument("--known-term", action="append", default=[], help="a term the user knows (repeatable)")
    start.add_argument("--replace", action="store_true", help="replace an active or paused session")
    sub.add_parser("show", parents=[common], help="print the session and its recap")
    reconcile_cmd = sub.add_parser(
        "reconcile", parents=[common], help="bring the plan in line with a fresh audit"
    )
    reconcile_cmd.add_argument("--summary", type=Path, required=True)
    marker = sub.add_parser("mark", parents=[common], help="set the status of one plan item")
    marker.add_argument("--measure", required=True)
    marker.add_argument("--status", required=True)
    marker.add_argument("--note")
    learning = sub.add_parser("set-learning", parents=[common], help="change the learning depth")
    learning.add_argument("--depth", required=True)
    learning.add_argument("--known-term", action="append", default=[])
    pointer = sub.add_parser("set-pointer", parents=[common], help="record whether a memory reminder is kept")
    pointer.add_argument("value", choices=("memory", "none"))
    deferrer = sub.add_parser("defer", parents=[common], help="move a planned measure to later")
    deferrer.add_argument("--measure", required=True)
    puller = sub.add_parser("pull", parents=[common], help="move a later measure into the plan")
    puller.add_argument("--measure", required=True)
    puller.add_argument(
        "--summary",
        type=Path,
        help="the latest report summary, for the measure's level (default: the catalogue's)",
    )
    pauser = sub.add_parser("pause", parents=[common], help="pause the session")
    pauser.add_argument("--step", type=int, help="the guide step (1 to 7) to pick up from on resume")
    for name, text in (
        ("resume", "resume a paused session"),
        ("finish", "mark the session finished"),
        ("discard", "remove the session; the hardening results stay"),
    ):
        sub.add_parser(name, parents=[common], help=text)
    return parser


def _read_summary(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GuideError(f"{path}: cannot read the summary: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise GuideError(f"{path}: not a repo-hardening-report --out summary (no `results` list)")
    for position, row in enumerate(data["results"]):
        if not (
            isinstance(row, dict)
            and isinstance(row.get("id"), str)
            and isinstance(row.get("status"), str)
            and isinstance(row.get("priority"), int)
            and not isinstance(row.get("priority"), bool)
        ):
            raise GuideError(
                f"{path}: results[{position}] needs a string `id` and `status` and an integer `priority`"
            )
    return data


def _check_terms(terms: list[str]) -> None:
    for term in terms:
        if len(term) > MAX_TERM or not TERM_PATTERN.match(term):
            raise GuideError(
                f"known term {term!r}: expected a glossary slug (lowercase words joined by hyphens, "
                f"at most {MAX_TERM} characters)"
            )


def _level_of(measure: str, summary_path: Path | None) -> int:
    """The measure's level: from the summary when given, else the catalogue's base priority."""
    if summary_path is not None:
        for row in _read_summary(summary_path)["results"]:
            if row.get("id") == measure and isinstance(row.get("priority"), int):
                return row["priority"]
        raise GuideError(f"{measure} is not in the summary {summary_path}")
    for entry in catalogue_measures():
        if entry.get("id") == measure:
            return int(entry["priority"])
    raise GuideError(f"{measure} is not a catalogue measure")


def _need_session(rhs: Any, state: Mapping[str, Any]) -> dict[str, Any]:
    try:
        block = rhs.guide(state)
    except rhs.StateError as exc:
        raise GuideError(
            f"the recorded session cannot be read ({exc}); run discard, or start --replace to start over"
        ) from None
    if block is None:
        raise GuideError("no guided session is recorded; run `repo-hardening-guide start` first")
    return block


def _check_choice(value: str, allowed: frozenset[str], what: str) -> None:
    if value not in allowed:
        raise GuideError(f"{what} {value!r}; expected one of {', '.join(sorted(allowed))}")


def _apply(
    args: argparse.Namespace, rhs: Any, state: Mapping[str, Any], now: datetime
) -> tuple[dict, list[str] | None]:
    """The new state (or the unchanged one for ``show``) and the changes ``reconcile`` made."""
    command = args.command
    if command == "start":
        _check_choice(args.depth, rhs.DEPTHS, "depth")
        _check_terms(args.known_term)
        try:
            existing = rhs.guide(state)
        except rhs.StateError as exc:
            if not args.replace:
                raise GuideError(
                    f"the recorded session cannot be read ({exc}); pass --replace to start over, or run discard"
                ) from None
            existing = None
        if existing is not None and existing.get("status") != "finished" and not args.replace:
            raise GuideError(
                f"a {existing.get('status')} session exists; resume it, or pass --replace to start over"
            )
        summary = _read_summary(args.summary) if args.summary is not None else None
        pointer = existing.get("pointer", "unasked") if existing is not None else "unasked"
        block = new_session(summary, args.depth, args.known_term, now, pointer=pointer)
        return rhs.record_guide(state, block, now), None
    if command == "discard":
        # Not `_need_session`: a block this version cannot read is discarded too.
        if rhs.GUIDE_KEY not in state:
            raise GuideError("no guided session is recorded; nothing to discard")
        return rhs.clear_guide(state), None
    session = _need_session(rhs, state)
    if command == "show":
        return dict(state), None
    changes = None
    if command == "reconcile":
        block, changes = reconcile(session, _read_summary(args.summary), now)
    elif command == "mark":
        if args.status in UNMARKABLE:
            raise GuideError(
                "status 'verified' is never marked by hand; reconcile sets it when an audit reads PASS"
            )
        _check_choice(args.status, frozenset(rhs.ITEM_STATUSES) - UNMARKABLE, "status")
        if args.note is not None and len(args.note) > MAX_NOTE:
            raise GuideError(f"the note is {len(args.note)} characters; at most {MAX_NOTE}")
        try:
            block = mark(session, args.measure, args.status, args.note, now)
        except KeyError:
            raise GuideError(f"{args.measure} is not in the plan") from None
    elif command == "set-learning":
        _check_choice(args.depth, rhs.DEPTHS, "depth")
        _check_terms(args.known_term)
        block = {**session, "learning": {"depth": args.depth, "known_terms": list(args.known_term)}}
    elif command == "set-pointer":
        block = {**session, "pointer": args.value}
    elif command == "defer":
        try:
            block = defer(session, args.measure, now)
        except KeyError:
            raise GuideError(f"{args.measure} is not in the plan") from None
        except ValueError as exc:
            raise GuideError(str(exc)) from None
    elif command == "pull":
        level = _level_of(args.measure, args.summary)
        try:
            block = pull(session, args.measure, level, now)
        except KeyError:
            raise GuideError(f"{args.measure} is not in later") from None
    elif command == "pause":
        if args.step is not None and not 1 <= args.step <= MAX_STEP:
            raise GuideError(f"step {args.step}; expected 1 to {MAX_STEP}")
        block = {key: value for key, value in session.items() if key != "step"}
        block["status"] = "paused"
        if args.step is not None:
            block["step"] = args.step
    elif command == "resume":
        block = {key: value for key, value in session.items() if key != "step"}
        block["status"] = "active"
    else:
        block = {**session, "status": "finished"}
    return rhs.record_guide(state, block, now), changes


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    """The JSON result and the exit code."""
    args = _parser().parse_args(argv)
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    root = args.project_root.resolve()
    try:
        rhs = state_module(preflight_dir(args.preflight_dir, root))
    except (InputError, ImportError) as exc:
        return {"ok": False, "error": str(exc)}, 1
    if not all(hasattr(rhs, name) for name in _STATE_API):
        return {"ok": False, "error": OLD_CHECKER}, 1
    try:
        state = rhs.load(root)
        new_state, changes = _apply(args, rhs, state, now)
        if args.command not in ("show",):
            rhs.save(root, new_state)
        session = rhs.guide(new_state)
    except GuideError as exc:
        return {"ok": False, "error": str(exc)}, 1
    except (rhs.StateError, OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}, 1
    except AttributeError:
        return {"ok": False, "error": OLD_CHECKER}, 1
    except (KeyError, IndexError, TypeError) as exc:
        return {"ok": False, "error": f"the summary or the session has an unexpected shape: {exc!r}"}, 1
    result: dict[str, Any] = {"ok": True, "session": session, "recap": recap(session) if session else None}
    if changes is not None:
        result["changes"] = changes
    return result, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-guide``: JSON on stdout, errors as JSON on stderr."""
    result, code = run(argv)
    json.dump(result, sys.stdout if code == 0 else sys.stderr, indent=2, ensure_ascii=False)
    (sys.stdout if code == 0 else sys.stderr).write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
