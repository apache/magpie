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

"""Combine the check results of one audit run into its summary, and record the run.

``repo-hardening-report`` reads the selection written by
``repo-hardening-select --out``, one or more result files of the check
commands, and the loaded ``repo_health.hardening`` configuration
(``repo-health-config hardening``), then:

* gives every selected measure one status: the check's ``PASS``, ``GAP`` or
  ``UNKNOWN``, ``UNKNOWN`` when no check covered it (measures whose first
  ``check_kind`` is ``E`` are marked as checked outside), or ``OPTED-OUT`` when an
  opt-out (per measure or per category) holds today.  An opt-out holds
  through its ``until`` day; after it the check's status applies again and
  the opt-out is listed as expired.  Opt-outs from the personal layer are
  marked as personal;
* turns an ``UNKNOWN`` row into ``PASS`` (confirmed) when the committed
  ``confirm`` map holds an owner's confirmation of it that has not lapsed
  (``until``, by default one year after ``date``) and the catalogue marks the
  measure ``confirmable``.  A confirmation never overrides a check's ``PASS``
  or ``GAP``, and an opt-out wins over it.  A personal-layer, expired,
  unconfirmable or unattributed confirmation is not applied and is listed
  with why;
* gives the measures that need GitHub Enterprise Cloud (``ENTERPRISE_MEASURES``)
  the "nothing to check" ``PASS`` when the config records
  ``github_enterprise: false`` or ``owner_type: user``;
* gives every measure its priority level (1 critical to 5 exemplary): the
  catalogue's ``priority``; under the asf profile its ``asf_priority``, and its
  ``ctr_priority`` when the project records ``review_policy: ctr``; or the project's
  ``priority_overrides`` entry; and orders the measures by it, then by
  catalogue order;
* settles the target level: an explicit ``target_level``, else the one the
  recorded ``project_type`` suggests, else the one the inferred type
  (``repo-hardening-project-type --out``) suggests.  Measures above the
  target are still checked, but listed apart and left out of the requests;
* renders the summary: the project type and target level with what they
  mean, the priority levels, counts per level and per category, then the
  GAP and UNKNOWN rows within the target with their evidence and what to
  confirm, the opted-out measures, the open measures beyond the target, and
  the requests section (measures whose route under the selected profile is
  a request to someone else, grouped by recipient);
* records the run in ``repo-health-state.json`` through
  ``setup_preflight.repo_health_state``, so the pre-flight suggestion reads
  the date, the results and the inputs fingerprint of this run.

The result file every check command writes::

    {"schema": 1, "profile": "self-admin", "source": "files" | "api",
     "results": [{"id": "H-BR-01", "status": "PASS" | "GAP" | "UNKNOWN",
                  "evidence": "...", "confirm": "..."}]}

Standard library only.  The state module is loaded from the framework's
``plugins/magpie-setup/skills/setup`` directory, else from the per-user
``~/.cache/apache-magpie/preflight``: this project's own copy under
``projects/<key>/`` when it was installed for this very tree, else the shared
one (or ``--preflight-dir``).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

from repo_hardening import ASF_WORDING, CATEGORIES, LEVEL_MEANING, LEVELS, level_name, parse_level
from repo_hardening.project_type import TARGET_LEVEL, TYPE_MEANING

RESULT_SCHEMA = 1
SOURCES = ("files", "api", "cloud")
CHECK_STATUSES = ("PASS", "GAP", "UNKNOWN")
OPTED_OUT = "OPTED-OUT"
STATUSES = (*CHECK_STATUSES, OPTED_OUT)
#: The level a measure without a valid ``priority`` is given.
DEFAULT_PRIORITY = 3

#: When two result files carry the same measure, the less favourable status wins.
_SEVERITY = {"PASS": 0, "UNKNOWN": 1, "GAP": 2}

#: Longest evidence or confirm text kept in the rendered summary.
MAX_TEXT = 300

NOT_CHECKED = "no check in this run covered this measure"
CHECKED_OUTSIDE = "checked outside the repository and its settings; confirm it with whoever runs it"

#: How long a confirmation without ``until`` holds, from its ``date``.
CONFIRMATION_DAYS = 365
#: Why a confirmation is not applied, as ``active_confirmation`` names it, and what the summary says.
CONFIRMATION_PROBLEMS = {
    "personal": "from the personal layer; a confirmation counts only from the committed, reviewed config",
    "expired": "expired; confirm it again with the owner and update `until`",
    "not confirmable": "this measure cannot be confirmed by hand; its check decides",
    "missing by": "names no one; record who confirmed it in `by` (a role or handle)",
}
#: The evidence of a measure with nothing to check here: the evaluators' not-applicable PASS.
NOTHING_TO_CHECK = "nothing to check: "
#: Measures on the audit log of a GitHub Enterprise Cloud organization.
ENTERPRISE_MEASURES = ("H-MN-06", "H-MN-07")
NO_ENTERPRISE = (
    "the organization is not on GitHub Enterprise Cloud (`github_enterprise: false`), "
    "which audit log streaming needs"
)
USER_OWNED = "the repository is owned by a user account, which has no organization audit log to stream"


def owner(measure: Mapping[str, Any]) -> str:
    """Which check owns a measure: the first ``check_kind`` entry, R → files, A → api, E → external."""
    kinds = measure.get("check_kind") or []
    first = kinds[0] if isinstance(kinds, list) and kinds else None
    return {"R": "files", "A": "api"}.get(str(first), "external")


#: Where the framework keeps `setup_preflight`, relative to this file: the
#: framework checkout (`tools/repo-hardening/src/repo_hardening/`) and the
#: `magpie-security-tools` plugin copy (`plugins/<plugin>/tools/...`).
_PREFLIGHT_CANDIDATES = (
    (4, "plugins/magpie-setup/skills/setup"),
    (5, "magpie-setup/skills/setup"),
)
#: Where the pre-flight installs the checker for a marketplace install, relative to home.
_USER_PREFLIGHT = ".cache/apache-magpie/preflight"

# A route that hands the change to someone else: INFRA (asf), or a request to /
# a review with the repository, organisation or registry owners.
_INFRA = re.compile(r"\bINFRA\b")
_RECIPIENT = re.compile(r"\b(?:request to|with)\s+(the [\w -]*?(?:admins|owners))\b")


class InputError(Exception):
    """An input file is missing, unreadable or not of the documented shape."""


@dataclass
class Row:
    """One selected measure with its outcome for this run."""

    id: str
    category: str
    title: str
    route: str | None
    priority: int
    status: str
    checked_status: str
    evidence: str = ""
    confirm: str = ""
    source: str | None = None
    opt_out: dict[str, Any] | None = None
    #: Where ``priority`` came from: ``catalogue``, ``ctr`` (review_policy: ctr) or ``override``.
    priority_source: str = "catalogue"
    #: The owner's confirmation that turned this UNKNOWN row into PASS: ``by``, ``date``, ``until``.
    confirmation: dict[str, Any] | None = None

    @property
    def level(self) -> str:
        return level_name(self.priority)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "title": self.title,
            "status": self.status,
            "checked_status": self.checked_status,
            "evidence": self.evidence,
            "confirm": self.confirm,
            "source": self.source,
            "route": self.route,
            "priority": self.priority,
            "level": self.level,
            "priority_source": self.priority_source,
            "opt_out": self.opt_out,
            "confirmation": self.confirmation,
        }


@dataclass(frozen=True)
class Target:
    """The level the project aims for: every applicable measure at this priority or more important."""

    priority: int | None
    project_type: str | None = None
    #: ``target_level`` (set explicitly), ``recorded`` (from project_type), ``inferred`` or ``none``.
    source: str = "none"

    def covers(self, row: Row) -> bool:
        return self.priority is None or row.priority <= self.priority

    def as_dict(self) -> dict[str, Any]:
        return {
            "priority": self.priority,
            "level": level_name(self.priority) if self.priority else None,
            "project_type": self.project_type,
            "source": self.source,
        }


@dataclass
class Outcome:
    """Everything one run produced, before rendering."""

    profile: str
    catalogue_version: str
    today: date
    rows: list[Row]
    expired: list[dict[str, Any]] = field(default_factory=list)
    #: Confirmations not applied: ``id``, ``by``, ``date``, ``until``, ``reason`` and the row's ``status``.
    unconfirmed: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    target: Target = field(default_factory=lambda: Target(None))
    review_policy: str | None = None
    #: True when ``review_policy`` was answered during this run rather than recorded.
    review_policy_answered: bool = False
    #: Measures whose priority depends on the review policy: id to (priority, ctr_priority).
    ctr_measures: dict[str, tuple[int, int]] = field(default_factory=dict)
    #: The live release branches the maintainer confirmed, from the selection.
    release_branches: list[str] = field(default_factory=list)
    #: True when the branches were confirmed in this run (``release_branches_confirmed``); only then are they recorded.
    release_branches_confirmed: bool = False

    def counts(self, category: str | None = None, priority: int | None = None) -> dict[str, int]:
        rows = [
            r
            for r in self.rows
            if (category is None or r.category == category) and (priority is None or r.priority == priority)
        ]
        return {status: sum(1 for r in rows if r.status == status) for status in STATUSES}

    def results_map(self) -> dict[str, str]:
        return {row.id: row.status for row in self.rows}


# --- inputs -------------------------------------------------------------------


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"{path}: cannot read the {what}: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"{path}: the {what} is not valid JSON: {exc}") from exc


def load_selection(path: Path) -> dict[str, Any]:
    """The ``repo-hardening-select --out`` file, checked for the keys this module reads."""
    data = _read_json(path, "selection")
    if not isinstance(data, dict) or not isinstance(data.get("measures"), list):
        raise InputError(f"{path}: not a selection file (no `measures` list)")
    if not isinstance(data.get("profile"), str):
        raise InputError(f"{path}: the selection names no `profile`")
    for index, measure in enumerate(data["measures"]):
        if not isinstance(measure, dict) or not isinstance(measure.get("id"), str):
            raise InputError(f"{path}: measures[{index}] has no `id`")
    return data


def load_results(path: Path, profile: str) -> list[dict[str, Any]]:
    """The records of one check result file, each with its ``source`` added."""
    data = _read_json(path, "result file")
    if not isinstance(data, dict):
        raise InputError(f"{path}: a result file is a JSON object")
    if data.get("schema") != RESULT_SCHEMA:
        raise InputError(f"{path}: schema {data.get('schema')!r}; this version reads {RESULT_SCHEMA}")
    if data.get("profile") != profile:
        raise InputError(f"{path}: written for profile {data.get('profile')!r}, the selection is {profile!r}")
    source = data.get("source")
    if source not in SOURCES:
        raise InputError(f"{path}: source {source!r}; expected one of {', '.join(SOURCES)}")
    records = data.get("results")
    if not isinstance(records, list):
        raise InputError(f"{path}: `results` is not a list")
    loaded: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        where = f"{path}: results[{index}]"
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            raise InputError(f"{where} has no `id`")
        status = record.get("status")
        if status not in CHECK_STATUSES:
            raise InputError(
                f"{where} ({record['id']}): status {status!r}; a check writes PASS, GAP or UNKNOWN"
            )
        for key in ("evidence", "confirm"):
            if key in record and not isinstance(record[key], str):
                raise InputError(f"{where} ({record['id']}): `{key}` is not a string")
        loaded.append({**record, "source": source})
    return loaded


def load_config(path: Path) -> dict[str, Any]:
    """The ``config`` object of ``repo-health-config hardening`` output (or a bare config object)."""
    data = _read_json(path, "configuration")
    if isinstance(data, dict) and data.get("ok") is False:
        raise InputError(f"{path}: the configuration has errors; fix repo-health-config.md first")
    config = data.get("config", data) if isinstance(data, dict) else None
    if not isinstance(config, dict):
        raise InputError(f"{path}: no `config` object")
    return config


# --- opt-outs and order -------------------------------------------------------


def _until(value: object) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _category_of(measure_id: str) -> str:
    match = re.match(r"^H-([A-Z]+)-", measure_id)
    return match.group(1) if match else ""


def active_opt_out(
    measure_id: str, config: Mapping[str, Any], today: date
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(holding, expired)`` for one measure: the opt-out that holds today, or the one that expired.

    A per-measure opt-out holds through its ``until`` day; a category opt-out
    has no end date.  Each returned dict carries ``reason``, ``until``,
    ``personal`` and ``scope`` (``measure`` or ``category``).
    """
    entry = (config.get("opt_out") or {}).get(measure_id)
    if isinstance(entry, dict):
        until = _until(entry.get("until"))
        found = {
            "scope": "measure",
            "reason": str(entry.get("reason") or ""),
            "until": until.isoformat() if until else None,
            "personal": bool(entry.get("personal")),
        }
        if until is None or today <= until:
            return found, None
        expired = found
    else:
        expired = None
    prefix = f"H-{_category_of(measure_id)}"
    for item in config.get("opt_out_categories") or []:
        if isinstance(item, dict) and item.get("category") == prefix:
            holding = {
                "scope": "category",
                "reason": f"the {prefix} category is opted out",
                "until": None,
                "personal": bool(item.get("personal")),
            }
            return holding, expired
    return None, expired


def active_confirmation(
    measure_id: str, config: Mapping[str, Any], catalogue_entry: Mapping[str, Any], today: date
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(holding, problem)`` for one measure's entry in the ``confirm`` map.

    ``holding`` is ``{by, date, until}`` when the confirmation counts today;
    ``problem`` is the same with a ``reason`` (a key of ``CONFIRMATION_PROBLEMS``)
    when it does not: from the personal layer, of a measure the catalogue does
    not mark ``confirmable``, naming no one in ``by``, or past its ``until``
    (by default ``CONFIRMATION_DAYS`` after ``date``; it holds through that day).
    A confirmation with neither a valid ``until`` nor a valid ``date`` is expired.
    Whether the row is UNKNOWN is the caller's concern.
    """
    entry = (config.get("confirm") or {}).get(measure_id)
    if not isinstance(entry, dict):
        return None, None
    confirmed = _until(entry.get("date"))
    until = _until(entry.get("until"))
    if until is None and confirmed is not None:
        until = confirmed + timedelta(days=CONFIRMATION_DAYS)
    by = entry.get("by")
    found = {
        "by": by.strip() if isinstance(by, str) and by.strip() else None,
        "date": confirmed.isoformat() if confirmed else None,
        "until": until.isoformat() if until else None,
    }
    if entry.get("personal"):
        reason = "personal"
    elif catalogue_entry.get("confirmable") is not True:
        reason = "not confirmable"
    elif found["by"] is None:
        reason = "missing by"
    elif until is None or today > until:
        reason = "expired"
    else:
        return found, None
    return None, {**found, "reason": reason}


def not_applicable(measure_id: str, config: Mapping[str, Any]) -> str | None:
    """Why *measure_id* has nothing to check in this repository, or ``None`` when it may apply.

    The audit log streaming measures need an organization on GitHub
    Enterprise Cloud; the config says when there is none.
    """
    if measure_id not in ENTERPRISE_MEASURES:
        return None
    if config.get("owner_type") == "user":
        return USER_OWNED
    if config.get("github_enterprise") is False:
        return NO_ENTERPRISE
    return None


def effective_priority(
    measure: Mapping[str, Any], config: Mapping[str, Any], profile: str
) -> tuple[int, str]:
    """``(priority, source)`` of one measure for this project.

    The catalogue's ``priority``; under the asf profile, its ``asf_priority``,
    and its ``ctr_priority`` when the project records ``review_policy: ctr``;
    and above all of them, the project's ``priority_overrides`` entry.
    """
    priority, source = parse_level(measure.get("priority")) or DEFAULT_PRIORITY, "catalogue"
    if profile == "asf":
        asf = parse_level(measure.get("asf_priority"))
        if asf is not None:
            priority, source = asf, "asf"
        ctr = parse_level(measure.get("ctr_priority"))
        if config.get("review_policy") == "ctr" and ctr is not None:
            priority, source = ctr, "ctr"
    override = parse_level((config.get("priority_overrides") or {}).get(str(measure.get("id"))))
    if override is not None:
        priority, source = override, "override"
    return priority, source


def resolve_target(config: Mapping[str, Any], inferred: Mapping[str, Any] | None) -> Target:
    """The target level: explicit ``target_level``, else the recorded type's, else the inferred type's."""
    recorded = config.get("project_type")
    recorded = recorded if recorded in TARGET_LEVEL else None
    explicit = parse_level(config.get("target_level"))
    if explicit is not None:
        return Target(explicit, recorded, "target_level")
    if recorded is not None:
        return Target(TARGET_LEVEL[recorded], recorded, "recorded")
    guess = (inferred or {}).get("project_type")
    if guess in TARGET_LEVEL:
        return Target(TARGET_LEVEL[guess], guess, "inferred")
    return Target(None)


def _merge(
    records: Iterable[dict[str, Any]], selected: set[str], warnings: list[str]
) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for record in records:
        measure = record["id"]
        if measure not in selected:
            warnings.append(f"{measure}: a check returned a measure this run did not select; ignored")
            continue
        previous = merged.get(measure)
        if previous is None:
            merged[measure] = record
            continue
        warnings.append(f"{measure}: returned by more than one check; the less favourable status is kept")
        if _SEVERITY[record["status"]] > _SEVERITY[previous["status"]]:
            merged[measure] = record
    return merged


def combine(
    selection: Mapping[str, Any],
    records: Iterable[dict[str, Any]],
    config: Mapping[str, Any],
    today: date,
    inferred: Mapping[str, Any] | None = None,
) -> Outcome:
    """One row per selected measure, opt-outs and confirmations applied, in listing order."""
    measures = list(selection["measures"])
    profile = str(selection["profile"])
    position = {str(m["id"]): index for index, m in enumerate(measures)}
    warnings: list[str] = []
    merged = _merge(records, set(position), warnings)
    rows: list[Row] = []
    expired: list[dict[str, Any]] = []
    unconfirmed: list[dict[str, Any]] = []
    for measure in measures:
        measure_id = str(measure["id"])
        record = merged.get(measure_id)
        nothing = not_applicable(measure_id, config)
        if record is None and nothing is not None:
            checked, evidence, confirm, source = "PASS", NOTHING_TO_CHECK + nothing, "", None
        elif record is None:
            checked, evidence, confirm, source = (
                "UNKNOWN",
                CHECKED_OUTSIDE if owner(measure) == "external" else NOT_CHECKED,
                str(measure.get("detect") or ""),
                None,
            )
        else:
            checked = record["status"]
            evidence = str(record.get("evidence") or "")
            confirm = str(record.get("confirm") or "") if checked == "UNKNOWN" else ""
            source = record["source"]
        holding, lapsed = active_opt_out(measure_id, config, today)
        if lapsed is not None:
            expired.append({"id": measure_id, **lapsed, "status": checked})
        confirmed, problem = active_confirmation(measure_id, config, measure, today)
        if problem is not None:
            unconfirmed.append({"id": measure_id, **problem, "status": checked})
        status = checked
        if confirmed is not None and checked != "UNKNOWN":
            warnings.append(
                f"{measure_id}: confirmed by {confirmed['by']}, but the check reported {checked}; the check's status is kept"
            )
            confirmed = None
        if confirmed is not None and not holding:
            status, confirm = "PASS", ""
            evidence = f"confirmed by {confirmed['by']} on {confirmed['date']}, until {confirmed['until']}"
        else:
            confirmed = None
        priority, priority_source = effective_priority(measure, config, profile)
        rows.append(
            Row(
                id=measure_id,
                category=str(measure.get("category") or _category_of(measure_id)),
                title=str(measure.get("title") or ""),
                route=measure.get("route"),
                priority=priority,
                priority_source=priority_source,
                status=OPTED_OUT if holding else status,
                checked_status=checked,
                evidence=evidence,
                confirm=confirm,
                source=source,
                opt_out=holding,
                confirmation=confirmed,
            )
        )
    rows.sort(key=lambda row: (row.priority, position.get(row.id, 0)))
    ctr_measures = {
        str(m["id"]): (parse_level(m.get("priority")) or DEFAULT_PRIORITY, ctr)
        for m in measures
        if (ctr := parse_level(m.get("ctr_priority"))) is not None
    }
    policy = config.get("review_policy")
    return Outcome(
        profile=profile,
        catalogue_version=str(selection.get("catalogue_version")),
        today=today,
        rows=rows,
        expired=expired,
        unconfirmed=unconfirmed,
        warnings=warnings,
        target=resolve_target(config, inferred),
        review_policy=policy if isinstance(policy, str) else None,
        ctr_measures=ctr_measures if profile == "asf" else {},
        release_branches=selected_release_branches(selection),
        release_branches_confirmed=selection.get("release_branches_confirmed") is True,
    )


def selected_release_branches(selection: Mapping[str, Any]) -> list[str]:
    """The selection's ``release_branches``, the names only; ``[]`` when absent."""
    branches = selection.get("release_branches")
    if not isinstance(branches, list):
        return []
    return [b for b in branches if isinstance(b, str) and b]


# --- requests -----------------------------------------------------------------


def request_recipient(route: str | None) -> str | None:
    """Who the route asks to make the change, or ``None`` when the project makes it itself."""
    if not route:
        return None
    if _INFRA.search(route):
        return "INFRA"
    match = _RECIPIENT.search(route)
    return match.group(1) if match else None


def requests(outcome: Outcome) -> dict[str, list[Row]]:
    """GAP and UNKNOWN rows within the target level whose route is a request, grouped by recipient."""
    grouped: dict[str, list[Row]] = {}
    for row in outcome.rows:
        if row.status not in ("GAP", "UNKNOWN") or not outcome.target.covers(row):
            continue
        recipient = request_recipient(row.route)
        if recipient is not None:
            grouped.setdefault(recipient, []).append(row)
    return grouped


def has_asf_wording(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in ASF_WORDING)


# --- rendering ----------------------------------------------------------------


def cell(text: str | None) -> str:
    """*text* as one Markdown table cell: one line, pipes escaped, at most ``MAX_TEXT`` characters."""
    flat = " ".join((text or "").split())
    if len(flat) > MAX_TEXT:
        flat = flat[: MAX_TEXT - 1] + "…"
    return flat.replace("\\", "\\\\").replace("|", "\\|")


def _opt_out_note(opt_out: Mapping[str, Any]) -> str:
    parts = [cell(str(opt_out.get("reason") or ""))]
    if opt_out.get("until"):
        parts.append(f"until {opt_out['until']}")
    if opt_out.get("personal"):
        parts.append("personal")
    return "; ".join(p for p in parts if p)


def _confirmation_note(confirmation: Mapping[str, Any]) -> str:
    parts = [f"by {cell(str(confirmation.get('by') or 'no one'))}"]
    if confirmation.get("date"):
        parts.append(f"on {confirmation['date']}")
    if confirmation.get("until"):
        parts.append(f"until {confirmation['until']}")
    return " ".join(parts)


def _level_label(priority: int) -> str:
    return f"{priority} {level_name(priority)}"


def _target_lines(outcome: Outcome) -> list[str]:
    """What the project is, the level it aims for and why: the guidance at the top of the summary."""
    target = outcome.target
    if target.priority is None:
        return [
            "No project type is recorded or inferred, so every measure is treated as in scope.",
            "Record `project_type` in `repo-health-config.md` (run `repo-hardening-project-type` for a suggestion).",
        ]
    levels = ", ".join(LEVELS[: target.priority])
    scope = f"Target level: **{level_name(target.priority)}** (priorities 1 to {target.priority}: {levels})"
    if target.source == "target_level":
        why = "set with `target_level`"
        if target.project_type:
            suggested = TARGET_LEVEL[target.project_type]
            why += f"; the recorded project type `{target.project_type}` suggests {level_name(suggested)}"
        lines = [f"{scope}, {why}."]
    else:
        kind = target.project_type or ""
        how = (
            "recorded in `repo-health-config.md`"
            if target.source == "recorded"
            else "inferred from the repository, not recorded yet: confirm it as `project_type` in `repo-health-config.md`"
        )
        lines = [f"Project type: **{kind}** ({TYPE_MEANING[kind]}), {how}.", f"{scope}."]
    lines.append(
        "Measures above the target are still checked; their open rows are listed apart at the end and left out of the requests."
    )
    return lines


def _review_policy_lines(outcome: Outcome) -> list[str]:
    """Under asf only: how the review policy sets the priority of the measures that depend on it."""
    if outcome.profile != "asf" or not outcome.ctr_measures:
        return []
    ids = ", ".join(sorted(outcome.ctr_measures))
    record = (
        [
            f"Answered in this run, not recorded: add `review_policy: {outcome.review_policy}` to `repo-health-config.md`."
        ]
        if outcome.review_policy_answered
        else []
    )
    if outcome.review_policy == "ctr":
        moved = "; ".join(f"{m} is {level_name(ctr)}" for m, (_, ctr) in sorted(outcome.ctr_measures.items()))
        return [f"Review policy: commit-then-review (`review_policy: ctr`), so {moved}.", *record]
    if outcome.review_policy == "rtc":
        return [
            f"Review policy: review-then-commit (`review_policy: rtc`); {ids} keep their catalogue priority.",
            *record,
        ]
    shown = "; ".join(
        f"{m} is shown as {level_name(base)}, and would be {level_name(ctr)} under commit-then-review"
        for m, (base, ctr) in sorted(outcome.ctr_measures.items())
    )
    return [
        "Review policy not recorded: the project's own rules decide whether changes are reviewed before or after they land.",
        f"{shown}.",
        "Record `review_policy: rtc` (review-then-commit) or `review_policy: ctr` (commit-then-review) in `repo-health-config.md`.",
    ]


def render(outcome: Outcome, admin_contact: str | None = None) -> str:
    """The summary as Markdown."""
    total = outcome.counts()
    lines = [
        f"# Repository hardening: {outcome.profile}",
        "",
        f"Profile `{outcome.profile}`, catalogue version {outcome.catalogue_version}, checked on {outcome.today}: "
        + ", ".join(f"{total[s]} {s}" for s in STATUSES)
        + ".",
        "",
        *_target_lines(outcome),
    ]
    policy = _review_policy_lines(outcome)
    if policy:
        lines += ["", *policy]
    lines += [
        "",
        "Priority levels, most important first; each names who should handle it:",
        "",
        *[f"{n}. **{name}**: {LEVEL_MEANING[name]}" for n, name in enumerate(LEVELS, start=1)],
        "",
        "| Priority | In target | PASS | GAP | UNKNOWN | OPTED-OUT |",
        "|---|---|---|---|---|---|",
    ]
    for priority in range(1, len(LEVELS) + 1):
        counts = outcome.counts(priority=priority)
        if not any(counts.values()):
            continue
        covered = outcome.target.priority is None or priority <= outcome.target.priority
        lines.append(
            f"| {_level_label(priority)} | {'yes' if covered else 'no'} | "
            + " | ".join(str(counts[s]) for s in STATUSES)
            + " |"
        )
    lines += [
        "",
        "| Category | PASS | GAP | UNKNOWN | OPTED-OUT |",
        "|---|---|---|---|---|",
    ]
    categories = [c for c in CATEGORIES if any(r.category == c for r in outcome.rows)]
    for category in categories:
        counts = outcome.counts(category)
        lines.append(f"| H-{category} | " + " | ".join(str(counts[s]) for s in STATUSES) + " |")
    lines.append("| Total | " + " | ".join(str(total[s]) for s in STATUSES) + " |")
    for category in categories:
        rows = [r for r in outcome.rows if r.category == category]
        open_rows = [r for r in rows if r.status in ("GAP", "UNKNOWN") and outcome.target.covers(r)]
        opted = [r for r in rows if r.status == OPTED_OUT]
        confirmed = [r for r in rows if r.confirmation is not None]
        if not open_rows and not opted and not confirmed:
            continue
        lines += ["", f"## H-{category}"]
        if open_rows:
            lines += [
                "",
                "| ID | Priority | Status | What it does | Evidence | Confirm | Route |",
                "|---|---|---|---|---|---|---|",
            ]
            lines += [
                f"| {r.id} | {_level_label(r.priority)}{' (overridden)' if r.priority_source == 'override' else ''} "
                f"| {r.status} | {cell(r.title)} | {cell(r.evidence)} | {cell(r.confirm)} | {cell(r.route)} |"
                for r in open_rows
            ]
        if opted:
            lines += [
                "",
                "Opted out: " + "; ".join(f"{r.id} ({_opt_out_note(r.opt_out or {})})" for r in opted) + ".",
            ]
        if confirmed:
            lines += [
                "",
                "PASS (confirmed): "
                + "; ".join(f"{r.id} ({_confirmation_note(r.confirmation or {})})" for r in confirmed)
                + ".",
            ]
    beyond = [r for r in outcome.rows if r.status in ("GAP", "UNKNOWN") and not outcome.target.covers(r)]
    if beyond:
        lines += [
            "",
            "## Beyond the target level",
            "",
            "Open, but above the target level: worth doing once everything within the target passes.",
            "",
        ]
        lines += [f"- {r.id} ({_level_label(r.priority)}, {r.status}): {cell(r.title)}" for r in beyond]
    if outcome.expired:
        lines += [
            "",
            "## Expired opt-outs",
            "",
            "These no longer apply; the check's status is shown instead.",
            "",
        ]
        lines += [
            f"- {e['id']}: {e['status']}, opt-out ended {e['until']} ({_opt_out_note({**e, 'until': None})})"
            for e in outcome.expired
        ]
    if outcome.unconfirmed:
        lines += [
            "",
            "## Confirmations not applied",
            "",
            "These confirmations were not counted; the check's status is shown instead.",
            "",
        ]
        lines += [
            f"- {u['id']}: {u['status']}, confirmation {_confirmation_note(u)}: {CONFIRMATION_PROBLEMS[u['reason']]}"
            for u in outcome.unconfirmed
        ]
    lines += _render_requests(outcome, admin_contact)
    if outcome.warnings:
        lines += ["", "## Warnings", ""] + [f"- {cell(w)}" for w in outcome.warnings]
    return "\n".join(lines) + "\n"


def _render_requests(outcome: Outcome, admin_contact: str | None) -> list[str]:
    grouped = requests(outcome)
    if not grouped:
        return []
    lines = ["", "## Requests", ""]
    if admin_contact and (outcome.profile == "asf" or not has_asf_wording(admin_contact)):
        lines += [f"Channel: {cell(admin_contact)}.", ""]
    for recipient, rows in grouped.items():
        lines.append(f"### To {recipient}")
        lines.append("")
        for row in rows:
            if row.status == "GAP":
                lines.append(f"- {row.id}: {cell(row.title)} Route: {cell(row.route)}.")
            else:
                ask = row.confirm or row.title
                lines.append(f"- {row.id}: please confirm {cell(ask)}")
        lines.append("")
    return lines[:-1]


def as_json(outcome: Outcome, state: Mapping[str, Any]) -> dict[str, Any]:
    """The machine-readable summary written by ``--out``."""
    return {
        "schema": RESULT_SCHEMA,
        "profile": outcome.profile,
        "catalogue_version": outcome.catalogue_version,
        "today": outcome.today.isoformat(),
        "target": outcome.target.as_dict(),
        "review_policy": outcome.review_policy,
        "review_policy_answered": outcome.review_policy_answered,
        "by_priority": {level_name(n): outcome.counts(priority=n) for n in range(1, len(LEVELS) + 1)},
        "counts": outcome.counts(),
        "by_category": {
            c: outcome.counts(c) for c in CATEGORIES if any(r.category == c for r in outcome.rows)
        },
        "release_branches": list(outcome.release_branches),
        "results": [row.as_dict() for row in outcome.rows],
        "expired_opt_outs": outcome.expired,
        "unapplied_confirmations": outcome.unconfirmed,
        "requests": {who: [r.id for r in rows] for who, rows in requests(outcome).items()},
        "warnings": outcome.warnings,
        "state": dict(state),
    }


# --- state ----------------------------------------------------------------------


def _project_preflight(project_root: Path, user_dir: Path) -> Path | None:
    """The checker installed for exactly this tree under *user_dir*, or None.

    Mirrors ``setup_preflight.layers.import_dir``: the copy lives in
    ``projects/<sha256 of the resolved root, 16 hex digits>/`` and counts only
    while its ``root-id`` still names this root's device and inode, so a new tree
    at an old path does not pick up an old install.
    """
    try:
        real = os.path.realpath(project_root)
        info = os.stat(real)
        recorded = (user_dir / "projects" / _project_key(real) / "root-id").read_text(encoding="utf-8")
    except OSError, ValueError:  # a missing, unreadable or non-UTF-8 root-id is not this tree's install
        return None
    if recorded.split() != [str(info.st_dev), str(info.st_ino)]:
        return None
    return user_dir / "projects" / _project_key(real)


def _project_key(real_root: str) -> str:
    """The key ``setup_preflight.layers.project_key`` gives *real_root*.

    Repeated here because this tool is standard library only and has to find
    the checker before it can import ``layers``; the tests compare the two.
    """
    return hashlib.sha256(real_root.encode()).hexdigest()[:16]


def preflight_dir(explicit: Path | None = None, project_root: Path | None = None) -> Path:
    """The directory that holds the ``setup_preflight`` package.

    An explicit directory is the only place looked at.  Otherwise the framework
    candidates come first, then the per-user checker of a marketplace install:
    the copy installed for *project_root*, then the shared one.
    """
    if explicit is not None:
        candidates = [explicit]
    else:
        here = Path(__file__).resolve()
        candidates = [here.parents[up] / rel for up, rel in _PREFLIGHT_CANDIDATES if len(here.parents) > up]
        # A marketplace install has no framework checkout; the pre-flight installs the checker here.
        # With no resolvable home, only the framework candidates apply.
        with contextlib.suppress(RuntimeError):
            user_dir = Path.home() / _USER_PREFLIGHT
            own = _project_preflight(project_root, user_dir) if project_root is not None else None
            if own is not None:
                candidates.append(own)
            candidates.append(user_dir)
    for candidate in candidates:
        if (candidate / "setup_preflight" / "repo_health_state.py").is_file():
            return candidate
    where = (
        str(explicit)
        if explicit is not None
        else f"the framework's plugins/magpie-setup/skills/setup or ~/{_USER_PREFLIGHT}"
    )
    raise InputError(
        f"setup_preflight/repo_health_state.py not found in {where}; pass --preflight-dir "
        "<framework>/plugins/magpie-setup/skills/setup or ~/.cache/apache-magpie/preflight"
    )


def state_module(directory: Path) -> ModuleType:
    """``setup_preflight.repo_health_state``, imported from *directory*."""
    path = str(directory)
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("setup_preflight.repo_health_state")


#: The block of ``repo-health-state.json`` that keeps the confirmed release branches for the next audit.
BRANCHES_KEY = "hardening_branches"


def recorded_release_branches(state: Mapping[str, Any]) -> list[str]:
    """The release branches the last audit recorded in *state*; ``[]`` when none were."""
    block = state.get(BRANCHES_KEY)
    return selected_release_branches(block) if isinstance(block, Mapping) else []


def record_state(outcome: Outcome, root: Path, now: datetime, directory: Path) -> dict[str, Any]:
    """Write this run to ``repo-health-state.json``; returns where, the GAP count, or why it was not written."""
    rhs = state_module(directory)
    try:
        state = rhs.load(root)
        updated = rhs.record_check(
            state, outcome.results_map(), outcome.catalogue_version, rhs.inputs_fingerprint(root), now
        )
        # A top-level block of its own: the state module keeps blocks it does not know as they are,
        # so a pre-flight checker that predates it still reads the file.  A run that did not confirm
        # the branches keeps the recorded list as it is.
        if outcome.release_branches_confirmed:
            updated[BRANCHES_KEY] = {"release_branches": list(outcome.release_branches)}
        path = rhs.save(root, updated)
    except (rhs.StateError, OSError, ValueError) as exc:
        return {"written": None, "error": str(exc)}
    return {
        "written": str(path),
        "last_checked_at": updated["hardening"]["last_checked_at"],
        "inputs_fingerprint": updated["hardening"]["inputs_fingerprint"],
        "gap_count": outcome.counts()["GAP"],
    }


# --- command --------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-report",
        description="Apply opt-outs to the check results of one hardening audit run, print the summary and record the run.",
    )
    parser.add_argument("--selection", type=Path, required=True, help="the repo-hardening-select --out file")
    parser.add_argument(
        "--results",
        type=Path,
        nargs="+",
        default=[],
        help="result files of repo-hardening-check-files / -check-api",
    )
    parser.add_argument("--config", type=Path, help="saved output of `repo-health-config hardening`")
    parser.add_argument(
        "--review-policy",
        choices=("rtc", "ctr"),
        help="asf only: the review policy the maintainer answered in this run; used when none is recorded",
    )
    parser.add_argument(
        "--project-type",
        type=Path,
        help="the repo-hardening-project-type --out file; its type sets the target level when none is recorded",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path(),
        help="repository the state is recorded for (default: cwd)",
    )
    parser.add_argument("--out", type=Path, help="also write the summary as JSON to this file")
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        help="date opt-out and confirmation expiry is judged on (default: today, UTC)",
    )
    parser.add_argument(
        "--preflight-dir",
        type=Path,
        help=(
            "directory holding setup_preflight (default: the framework's plugins/magpie-setup/skills/setup, "
            "else ~/.cache/apache-magpie/preflight: this project's copy under projects/<key>/, else the shared one)"
        ),
    )
    parser.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    return parser


def run(argv: list[str] | None = None) -> tuple[str, dict[str, Any], int]:
    """The Markdown summary, the JSON summary and the exit code."""
    args = _parser().parse_args(argv)
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    today = args.today or now.astimezone(UTC).date()
    try:
        selection = load_selection(args.selection)
        records = [r for path in args.results for r in load_results(path, str(selection["profile"]))]
        config = load_config(args.config) if args.config is not None else {}
        inferred = _read_json(args.project_type, "project type") if args.project_type is not None else None
        directory = preflight_dir(args.preflight_dir, args.project_root)
    except InputError as exc:
        return "", {"ok": False, "errors": [str(exc)]}, 1
    answered = bool(args.review_policy) and not config.get("review_policy")
    if answered:
        config = {**config, "review_policy": args.review_policy}
    outcome = combine(selection, records, config, today, inferred if isinstance(inferred, dict) else None)
    outcome.review_policy_answered = answered and outcome.profile == "asf"
    state = record_state(outcome, args.project_root.resolve(), now, directory)
    if state.get("error"):
        outcome.warnings.append(f"the state was not recorded: {state['error']}")
    summary = {"ok": True, **as_json(outcome, state)}
    if args.out is not None:
        args.out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    admin_contact = config.get("admin_contact")
    return render(outcome, admin_contact if isinstance(admin_contact, str) else None), summary, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-report``: Markdown on stdout, errors as JSON on stderr."""
    markdown, summary, code = run(argv)
    if code:
        json.dump(summary, sys.stderr, indent=2, ensure_ascii=False)
        sys.stderr.write("\n")
        return code
    sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
