"""Plan, reconcile and recap of a guided hardening session.

Pure functions over the ``guide`` block of ``repo-health-state.json`` and the
``--out`` summary of ``repo-hardening-report``.  Nothing here reads or writes
state: the caller does the I/O and validates the block it stores.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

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


def new_session(summary: Mapping[str, Any], depth: str, known_terms: list[str], now: datetime) -> dict:
    """A fresh, active session block for *summary*."""
    plan, later = build_plan(summary)
    stamp = _stamp(now)
    target = summary.get("target") or {}
    return {
        "status": "active",
        "started_at": stamp,
        "updated_at": stamp,
        "learning": {"depth": depth, "known_terms": list(known_terms)},
        "pointer": "unasked",
        "profile": summary.get("profile"),
        "project_type": target.get("project_type"),
        "target_level": target.get("priority"),
        "review_policy": summary.get("review_policy"),
        "audit_checked_at": stamp,
        "plan": plan,
        "later": later,
    }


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
        elif not _within(current, target) and item["status"] in ("pending", "in_progress", "skipped"):
            changes.append(f"{measure} is beyond the new target; moved to later.")
            continue
        elif item["status"] == "applied":
            changes.append(
                f"{measure} was applied but is still {result}; kept as applied (change not merged yet?)."
            )
        item["level"] = current["priority"]
        plan.append(item)
    planned = {item["id"] for item in session.get("plan", [])}
    later: list[str] = []
    for row in _open_rows(summary):
        if _within(row, target):
            if row["id"] not in planned:
                plan.append({"id": row["id"], "level": row["priority"], "status": "pending", "new": True})
                changes.append(
                    f"{row['id']} is a new {row['status']} within the target; appended to the plan."
                )
        elif row["id"] not in {i["id"] for i in plan}:
            later.append(row["id"])
    plan.sort(key=lambda i: (i["level"], _category_index(i["id"].split("-")[1]), i["id"]))
    block["plan"] = plan
    block["later"] = later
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
    return "\n".join(lines)
