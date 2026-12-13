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
* orders the measures by ``priority_overrides`` (1 first), then the
  catalogue's ``default_priority``, then catalogue order;
* renders the summary: counts per category, then the GAP and UNKNOWN rows
  with their evidence and what to confirm, the opted-out measures, and the
  requests section (measures whose route under the selected profile is a
  request to someone else, grouped by recipient);
* records the run in ``repo-health-state.json`` through
  ``setup_preflight.repo_health_state``, so the pre-flight suggestion reads
  the date, the results and the inputs fingerprint of this run.

The result file every check command writes::

    {"schema": 1, "profile": "self-admin", "source": "files" | "api",
     "results": [{"id": "H-BR-01", "status": "PASS" | "GAP" | "UNKNOWN",
                  "evidence": "...", "confirm": "..."}]}

Standard library only.  The state module is loaded from the framework's
``plugins/magpie-setup/skills/setup`` directory (or ``--preflight-dir``).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from repo_hardening import ASF_WORDING, CATEGORIES

RESULT_SCHEMA = 1
SOURCES = ("files", "api")
CHECK_STATUSES = ("PASS", "GAP", "UNKNOWN")
OPTED_OUT = "OPTED-OUT"
STATUSES = (*CHECK_STATUSES, OPTED_OUT)
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

#: When two result files carry the same measure, the less favourable status wins.
_SEVERITY = {"PASS": 0, "UNKNOWN": 1, "GAP": 2}

#: Longest evidence or confirm text kept in the rendered summary.
MAX_TEXT = 300

NOT_CHECKED = "no check in this run covered this measure"
CHECKED_OUTSIDE = "checked outside the repository and its settings; confirm it with whoever runs it"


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
    priority: str
    status: str
    checked_status: str
    evidence: str = ""
    confirm: str = ""
    source: str | None = None
    opt_out: dict[str, Any] | None = None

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
            "opt_out": self.opt_out,
        }


@dataclass
class Outcome:
    """Everything one run produced, before rendering."""

    profile: str
    catalogue_version: str
    today: date
    rows: list[Row]
    expired: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def counts(self, category: str | None = None) -> dict[str, int]:
        rows = [r for r in self.rows if category is None or r.category == category]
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


def sort_key(
    row: Row, overrides: Mapping[str, Any], position: Mapping[str, int]
) -> tuple[int, int, int, int]:
    """Listing order: ``priority_overrides`` first (1 first), then default priority, then catalogue order."""
    override = overrides.get(row.id)
    if isinstance(override, int) and not isinstance(override, bool):
        first: tuple[int, int] = (0, override)
    else:
        first = (1, 0)
    return (*first, PRIORITY_RANK.get(row.priority, len(PRIORITY_RANK)), position.get(row.id, 0))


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
) -> Outcome:
    """One row per selected measure, opt-outs applied, in listing order."""
    measures = list(selection["measures"])
    position = {str(m["id"]): index for index, m in enumerate(measures)}
    warnings: list[str] = []
    merged = _merge(records, set(position), warnings)
    rows: list[Row] = []
    expired: list[dict[str, Any]] = []
    for measure in measures:
        measure_id = str(measure["id"])
        record = merged.get(measure_id)
        if record is None:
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
        rows.append(
            Row(
                id=measure_id,
                category=str(measure.get("category") or _category_of(measure_id)),
                title=str(measure.get("title") or ""),
                route=measure.get("route"),
                priority=str(measure.get("default_priority") or "medium"),
                status=OPTED_OUT if holding else checked,
                checked_status=checked,
                evidence=evidence,
                confirm=confirm,
                source=source,
                opt_out=holding,
            )
        )
    overrides = config.get("priority_overrides") or {}
    rows.sort(key=lambda row: sort_key(row, overrides, position))
    return Outcome(
        profile=str(selection["profile"]),
        catalogue_version=str(selection.get("catalogue_version")),
        today=today,
        rows=rows,
        expired=expired,
        warnings=warnings,
    )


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
    """GAP and UNKNOWN rows whose route is a request, grouped by recipient, in listing order."""
    grouped: dict[str, list[Row]] = {}
    for row in outcome.rows:
        if row.status not in ("GAP", "UNKNOWN"):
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
        open_rows = [r for r in rows if r.status in ("GAP", "UNKNOWN")]
        opted = [r for r in rows if r.status == OPTED_OUT]
        if not open_rows and not opted:
            continue
        lines += ["", f"## H-{category}"]
        if open_rows:
            lines += [
                "",
                "| ID | Status | What it does | Evidence | Confirm | Route |",
                "|---|---|---|---|---|---|",
            ]
            lines += [
                f"| {r.id} | {r.status} | {cell(r.title)} | {cell(r.evidence)} | {cell(r.confirm)} | {cell(r.route)} |"
                for r in open_rows
            ]
        if opted:
            lines += [
                "",
                "Opted out: " + "; ".join(f"{r.id} ({_opt_out_note(r.opt_out or {})})" for r in opted) + ".",
            ]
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
        "counts": outcome.counts(),
        "by_category": {
            c: outcome.counts(c) for c in CATEGORIES if any(r.category == c for r in outcome.rows)
        },
        "results": [row.as_dict() for row in outcome.rows],
        "expired_opt_outs": outcome.expired,
        "requests": {who: [r.id for r in rows] for who, rows in requests(outcome).items()},
        "warnings": outcome.warnings,
        "state": dict(state),
    }


# --- state ----------------------------------------------------------------------


def preflight_dir(explicit: Path | None = None) -> Path:
    """The directory that holds the ``setup_preflight`` package."""
    if explicit is not None:
        candidates = [explicit]
    else:
        here = Path(__file__).resolve()
        candidates = [here.parents[up] / rel for up, rel in _PREFLIGHT_CANDIDATES if len(here.parents) > up]
    for candidate in candidates:
        if (candidate / "setup_preflight" / "repo_health_state.py").is_file():
            return candidate
    raise InputError(
        "setup_preflight/repo_health_state.py not found; pass --preflight-dir "
        "<framework>/plugins/magpie-setup/skills/setup"
    )


def state_module(directory: Path) -> ModuleType:
    """``setup_preflight.repo_health_state``, imported from *directory*."""
    path = str(directory)
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("setup_preflight.repo_health_state")


def record_state(outcome: Outcome, root: Path, now: datetime, directory: Path) -> dict[str, Any]:
    """Write this run to ``repo-health-state.json``; returns where, the GAP count, or why it was not written."""
    rhs = state_module(directory)
    try:
        state = rhs.load(root)
        updated = rhs.record_check(
            state, outcome.results_map(), outcome.catalogue_version, rhs.inputs_fingerprint(root), now
        )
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
        "--project-root",
        type=Path,
        default=Path(),
        help="repository the state is recorded for (default: cwd)",
    )
    parser.add_argument("--out", type=Path, help="also write the summary as JSON to this file")
    parser.add_argument(
        "--today", type=date.fromisoformat, help="date opt-out expiry is judged on (default: today, UTC)"
    )
    parser.add_argument(
        "--preflight-dir", type=Path, help="directory holding setup_preflight (default: found)"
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
        directory = preflight_dir(args.preflight_dir)
    except InputError as exc:
        return "", {"ok": False, "errors": [str(exc)]}, 1
    outcome = combine(selection, records, config, today)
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
