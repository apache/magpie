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
"""Bulk mode: collapse many team nudges into one state-summary email to the private security list.

`nudge_summary` reads the subagent reports of a bulk run, plus a minimal
report for every open tracker pre-flight skipped (`preflight_trackers`: the
pre-flight GraphQL nodes of the `skip-noop` trackers, read for number,
state, title, labels and milestone only, never a comment body).

**Preview** (`stage: preview`, the default, Step 4b). A tracker is a *nudge
candidate* when its `pending_team_question` (a triage proposal or a question
put to named team members, unanswered by them) has waited at least
`nudge_after_days` (default 7) and carries no nudge for it yet (`nudged`).
At or above `nudge_summary_threshold` (default 5; `off` never collapses) the
nudges collapse: none is proposed (`collapsed`) and one plain-text summary is
rendered for `security_list`, the project's private list, as a new thread.
Below the threshold the candidates come back as `per_tracker_nudges`.

**Final** (`stage: final`, Step 6, after the apply loop and the sweep). The
collapse Step 4b decided stands: `collapsed` (its list) is required, the
threshold is not recounted, and only applied state is read (`current_*`
values; every `proposed_*` value is ignored). The preview reads a report's
`proposed_label_add` / `proposed_label_remove` over its `current_labels`.

The body has six groups, every open tracker in at most one of the first
five, terminal state checked first (a closing disposition such as
`invalid` / `duplicate` / `wontfix` / `not CVE worthy`, or an `announced`
label, lists nowhere):

1. *Needs a decision* — a pending team question, or an untriaged tracker:
   `needs triage` with no settled state (no agreed `disposition`, no fix PR
   open or merged, no `pr created` / `pr merged` / `cve allocated` /
   `fix released` label); an agreed closing disposition lists nowhere;
2. *Fix work needed* — past triage, no fix PR (target release, cut date);
3. *In flight* — fix PR open or merged, `fix released` not set and the
   release not shipped (release train, its date);
4. *Waiting on the release manager* — `fix released`, or a shipped release,
   with the advisory not sent (the release manager, days since the release);
5. *Hardening in progress* — open and labelled `defense-in-depth`: no-CVE
   hardening kept open until its public PR lands (the PR's state); a closed
   one lists nowhere;
6. *Upcoming deadlines* — disclosure-window ends and, for groups 2 and 3,
   release dates, within `deadline_horizon_days` (default 14) or overdue.

A pending question may carry a `deadline` (ISO date-time, UTC when no
offset is given) and a `default` (the action taken if nobody objects by
then); both or neither, else the command refuses. Above the groups, a
*Decisions needed by <deadline>* block per deadline lists each such question
with its default and says the default is applied if nobody objects on the
tracker by then; a deadline already passed is listed as such, its default
proposed by this sync.

Given `fix_pr_reviews` (`[{pr, tracker, outcome, note}]`: the open fix PRs
others authored that the bulk chain reviewed before the final render), a
seventh group, *Fix PRs reviewed*, lists each under its tracker with the PR's
URL, the review `outcome` (`approved`, `changes requested`, `commented` or
`not reviewed`) and an optional one-line `note`, scrubbed like a question.
Without the key the group is left out; an empty list renders *None.* A
`pr` that is not a GitHub pull-request URL, a `tracker` that is not an
issue number or an unknown `outcome` is refused.

Given `fast_tracked` (`[{tracker, class, basis, precedents}]`: the trackers
the bulk chain's triage stage decided by fast-track, without a team round),
a *Decided by fast-track in this run* block follows the opening lines and
precedes everything else, so the team sees each decision taken without
them: the tracker, the class (one of `DEFENSE-IN-DEPTH`, `INFO-ONLY`,
`INVALID`, `PROBABLE-DUP`), the one-line `basis` scrubbed like a question,
each precedent's URL, and how to object (reply on the tracker: it is
reopened and re-triaged). An empty list or no key leaves the block out; an
unknown class, a `tracker` or precedent that is not an issue number, or an
empty basis is refused.

Each tracker appears as its title over its full URL. A `issue_url` is used
only when it is this tracker's own (`https://github.com/<tracker>/issues/<N>`,
or `<issue_url_prefix><N>` / `<issue_url_prefix><KEY>-<N>` for a non-GitHub tracker); anything else gets
the canonical URL. Titles and questions are scrubbed before rendering: CVE
and GHSA IDs, bare `#NNN` / `owner/repo#NNN` references and every
`do_not_ping` handle and name are removed, and an `@handle` loses its `@`
(defaults likewise).
People are named without `@`. A login in the operator's `do_not_ping`
(`user`: the `security_issue_sync` block of the resolved personal `user.md`,
`{"do_not_ping": [...]}`; never committed config) is never named, and
nothing shows that anyone was left out. The Guardrails `check` runs over the
body as an `email` surface (with `own_names`, `own_packages` and `own_integration_names`), plus a residue check for `@`, CVE IDs and bare
references; `draft.clean` must be true before the draft is created.

Given `draft` (`{id, url}`) after the draft was created, it also returns
the recap line.
"""

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

from security_management.issue_sync import render
from security_management.issue_sync.select import _time
from security_management.shared import dispositions, refs
from security_management.shared.recipients import configured
from security_management.shared.rollup import code, one_line

DEFAULT_THRESHOLD = 5
DEFAULT_AFTER_DAYS = 7
DEFAULT_HORIZON_DAYS = 14
QUESTION_CHARS = 160
_ADDRESS = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")
_OFF = frozenset({"off", "never", "false", "none"})
CLOSING = frozenset({"invalid", "duplicate", "wontfix", "not cve worthy"})
# Agreed dispositions that end in closing the tracker rather than fixing it.
CLOSING_DISPOSITIONS = frozenset(
    {"invalid", "defense-in-depth", "info-only", "duplicate", "probable-dup", "wontfix", "not-cve-worthy"}
)
# Labels a tracker carries only once the team has moved it past triage.
SETTLED_LABELS = frozenset({"pr created", "pr merged", "cve allocated", "fix released"})
# An open tracker with this label is no-CVE hardening kept open until its PR lands.
HARDENING = "defense-in-depth"
ANNOUNCED = frozenset({"announced", "announced - emails sent"})
_RECORD_ID = re.compile(r"\b(?:CVE-\d{4}-\d{4,7}|GHSA(?:-[0-9a-z]{4}){3})\b", re.IGNORECASE)
_REF = re.compile(r"(?<![\w/])(?:[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)?#\d{1,7}\b")
_MENTION = re.compile(r"(?<![\w.@])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\b")
_RESIDUE = (
    ("an @-mention", re.compile(r"(?<![\w.])@[A-Za-z0-9]")),
    ("a CVE or GHSA ID", _RECORD_ID),
)
STAGES = ("preview", "final")
REVIEW_OUTCOMES = ("approved", "changes requested", "commented", "not reviewed")
_PR_URL = re.compile(r"^https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+/pull/\d{1,7}$")


def _threshold(value: object) -> int | None:
    """The configured threshold: a positive integer, or `None` for `off`; a bad value raises."""
    if value is None:
        return DEFAULT_THRESHOLD
    if isinstance(value, bool):
        raise ValueError("nudge_summary_threshold must be a positive integer or `off`")
    text = str(value).strip().lower()
    if text in _OFF:
        return None
    if not text.isdigit():
        raise ValueError(f"nudge_summary_threshold {value!r} is not a positive integer or `off`")
    return int(text)


def _days_setting(data: Mapping[str, Any], key: str, default: int) -> int:
    value = data.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not str(value).strip().isdigit():
        raise ValueError(f"{key} {value!r} is not a non-negative integer")
    return int(str(value).strip())


def _date(value: object) -> date | None:
    text = one_line(value)
    if not text:
        return None
    try:
        return _time(text if "T" in text else text + "T00:00:00+00:00").date()
    except ValueError:
        return None


def _labels(report: Mapping[str, Any], final: bool = True) -> set[str]:
    """The tracker's labels; in the preview, with its proposed label changes applied."""
    labels = {one_line(x).lower() for x in report.get("current_labels") or []}
    if not final:
        labels -= {one_line(x).lower() for x in report.get("proposed_label_remove") or []}
        labels |= {one_line(x).lower() for x in report.get("proposed_label_add") or []}
    return labels


def _disposition(report: Mapping[str, Any]) -> str:
    """The disposition the team agreed, lower-cased with `_` / spaces as `-`; empty when none is recorded."""
    text = re.sub(r"[\s_]+", "-", one_line(report.get("disposition")).lower())
    return "" if text in {"", "none", "null", "unknown", "needs-triage"} else text


def _pr_state(report: Mapping[str, Any]) -> str:
    pr = report.get("fix_pr") or {}
    return one_line(pr.get("state")).lower() if isinstance(pr, Mapping) else ""


def _untriaged(report: Mapping[str, Any], labels: set[str]) -> bool:
    """`needs triage` with nothing showing the team already settled it (a stale label is not a decision)."""
    if "needs triage" not in labels:
        return False
    settled = _disposition(report) or _pr_state(report) in {"open", "merged"} or labels & SETTLED_LABELS
    return not settled


def _deadline(pending: Mapping[str, Any]) -> datetime | None:
    """The question's `deadline` in UTC; a value without an offset is read as UTC. A bad value raises."""
    text = one_line(pending.get("deadline"))
    if not text:
        return None
    try:
        when = _time(text)
    except ValueError:
        raise ValueError(f"deadline {text!r} is not an ISO date-time") from None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%d %H:%M UTC")


def _do_not_ping(data: Mapping[str, Any]) -> list[str]:
    """`do_not_ping` of the `user` input: the `security_issue_sync` block of the personal `user.md`.

    The documented shape is the block itself, `{"do_not_ping": [...]}`; the whole
    `user.md` (`{"security_issue_sync": {"do_not_ping": [...]}}`) is read too, so
    either shape excludes. A `do_not_ping` anywhere else in the input is ignored.
    """
    user = data.get("user")
    if not isinstance(user, Mapping):
        return []
    handles = user.get("do_not_ping")
    nested = user.get("security_issue_sync")
    if handles is None and isinstance(nested, Mapping):
        handles = nested.get("do_not_ping")
    if isinstance(handles, str):
        handles = [handles]
    return [str(h) for h in handles] if isinstance(handles, list) else []


class _Names:
    def __init__(self, people: Mapping[str, Any], excluded: Sequence[str]) -> None:
        self.people = {str(k).lstrip("@").lower(): one_line(v) for k, v in people.items()}
        self.excluded = {str(x).lstrip("@").strip().lower() for x in excluded if str(x).strip()}

    def name(self, login: object) -> str | None:
        handle = one_line(login).lstrip("@")
        if not handle or handle.lower() in self.excluded:
            return None
        full = self.people.get(handle.lower())
        return f"{full} ({handle})" if full and full.lower() != handle.lower() else handle

    def names(self, logins: Sequence[object], fallback: str) -> str:
        named = [n for n in (self.name(x) for x in logins) if n]
        return ", ".join(named) if named else fallback

    def scrub(self, text: str) -> str:
        """`text` without record IDs, bare references or excluded people, and with no `@`."""
        text = _RECORD_ID.sub("", text)
        text = _REF.sub("", text)
        hidden = set(self.excluded)
        hidden |= {self.people[h].lower() for h in self.excluded if self.people.get(h)}
        for word in sorted(hidden, key=len, reverse=True):
            text = re.sub(rf"(?<![\w-])@?{re.escape(word)}(?![\w-])", "", text, flags=re.IGNORECASE)
        text = _MENTION.sub(r"\1", text)
        text = re.sub(r"\(\s*[,;]?\s*\)", "", text)
        text = re.sub(r"\s+([,;:.?!)])", r"\1", text)
        text = re.sub(r"([,;])(\s*[,;])+", r"\1", text)
        text = re.sub(r"(^|[(\s])[,;]\s*", r"\1", text)
        return re.sub(r"\s{2,}", " ", text).strip(" ,;")


def _url(report: Mapping[str, Any], tracker: str, prefix: str) -> str:
    """The tracker's own URL: a reported `issue_url` only when it points at this tracker and issue."""
    number = int(report["issue"])
    canonical = f"https://github.com/{tracker}/issues/{number}"
    given = one_line(report.get("issue_url"))
    if given == canonical:
        return given
    if (
        prefix
        and given.startswith(prefix)
        and re.fullmatch(rf"(?:[A-Z][A-Z0-9]*-)?{number}", given[len(prefix) :])
    ):
        return given
    return canonical


def _closed(report: Mapping[str, Any]) -> bool:
    return one_line(report.get("state")).lower() == "closed"


def _question(report: Mapping[str, Any]) -> Mapping[str, Any] | None:
    pending = report.get("pending_team_question")
    return pending if isinstance(pending, Mapping) and _date(pending.get("since")) else None


def _release(report: Mapping[str, Any], final: bool) -> tuple[str, date | None]:
    title = one_line(report.get("current_milestone"))
    if not final:
        title = one_line(report.get("proposed_milestone")) or title
    title = re.sub(r"\s*\(create\)\s*$", "", title)
    return title, _date(report.get("milestone_due_on"))


def _when(day: date | None) -> str:
    return day.isoformat() if day else "date not set"


def _group(report: Mapping[str, Any], final: bool = True) -> str | None:
    labels = _labels(report, final)
    if _closed(report) or labels & CLOSING or labels & ANNOUNCED or report.get("advisory_shipped") is True:
        return None
    if _question(report):
        return "decision"
    if HARDENING in labels:
        return "hardening"
    if _disposition(report) in CLOSING_DISPOSITIONS:
        return None
    if _untriaged(report, labels):
        return "decision"
    if "fix released" in labels or report.get("release_shipped") is True:
        return "release_manager"
    if _pr_state(report) in {"open", "merged"} or labels & {"pr created", "pr merged"}:
        return "in_flight"
    return "fix_work"


def _node_report(node: Mapping[str, Any]) -> dict[str, Any] | None:
    """A minimal report from a pre-flight GraphQL node: number, state, title, labels, milestone."""
    if not isinstance(node, Mapping) or not node.get("number"):
        return None
    labels = node.get("labels") or []
    if isinstance(labels, Mapping):
        labels = labels.get("nodes") or []
    names = [one_line(x.get("name") if isinstance(x, Mapping) else x) for x in labels]
    raw = node.get("milestone")
    milestone: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    return {
        "issue": int(node["number"]),
        "state": one_line(node.get("state")).lower(),
        "title": one_line(node.get("title")),
        "current_labels": [n for n in names if n],
        "current_milestone": one_line(milestone.get("title")) or None,
        "milestone_due_on": one_line(milestone.get("dueOn")) or None,
    }


def _reports(data: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The subagent reports, then a minimal one for each pre-flight-skipped tracker without a report."""
    reports = [r for r in data.get("reports") or [] if isinstance(r, Mapping) and r.get("issue")]
    seen = {int(r["issue"]) for r in reports}
    for node in data.get("preflight_trackers") or []:
        report = _node_report(node)
        if report and report["issue"] not in seen:
            reports.append(report)
            seen.add(report["issue"])
    return reports


def _fix_pr_reviews(data: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The reviewed fix PRs, validated and sorted; `None` without `fix_pr_reviews`; a bad entry raises."""
    raw = data.get("fix_pr_reviews")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("fix_pr_reviews must be a list of {pr, tracker, outcome}")
    reviews: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise ValueError("each fix_pr_reviews entry must be an object with pr, tracker and outcome")
        pr = one_line(entry.get("pr"))
        if not _PR_URL.match(pr):
            raise ValueError(f"fix_pr_reviews pr {pr!r} is not a GitHub pull-request URL")
        tracker = entry.get("tracker")
        if isinstance(tracker, bool) or not str(tracker).strip().isdigit():
            raise ValueError(f"fix_pr_reviews tracker {tracker!r} is not an issue number")
        outcome = one_line(entry.get("outcome")).lower()
        if outcome not in REVIEW_OUTCOMES:
            raise ValueError(f"fix_pr_reviews outcome {outcome!r} is not one of {', '.join(REVIEW_OUTCOMES)}")
        reviews.append(
            {
                "pr": pr,
                "tracker": int(str(tracker).strip()),
                "outcome": outcome,
                "note": one_line(entry.get("note")),
            }
        )
    return sorted(reviews, key=lambda r: (r["tracker"], r["pr"]))


def _issue_number(value: object, what: str) -> int:
    if isinstance(value, bool) or not str(value).strip().isdigit():
        raise ValueError(f"{what} {value!r} is not an issue number")
    return int(str(value).strip())


def _fast_tracked(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The fast-tracked decisions, validated and sorted by tracker; a bad entry raises."""
    raw = data.get("fast_tracked")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("fast_tracked must be a list of {tracker, class, basis}")
    decided: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise ValueError("each fast_tracked entry must be an object with tracker, class and basis")
        tracker = _issue_number(entry.get("tracker"), "fast_tracked tracker")
        klass = dispositions.normalise_class(entry.get("class"))
        if klass not in dispositions.FAST_TRACK_CLASSES:
            raise ValueError(
                f"fast_tracked class {one_line(entry.get('class'))!r} is not one of "
                f"{', '.join(dispositions.FAST_TRACK_CLASSES)}"
            )
        basis = one_line(entry.get("basis"))
        if not basis:
            raise ValueError(f"fast_tracked tracker {tracker} needs its one-line basis")
        precedents = [_issue_number(p, "fast_tracked precedent") for p in entry.get("precedents") or []]
        decided.append({"tracker": tracker, "class": klass, "basis": basis, "precedents": precedents})
    return sorted(decided, key=lambda d: d["tracker"])


def _render(
    data: Mapping[str, Any],
    reports: list[Mapping[str, Any]],
    now: datetime,
    collapsed: list[int],
    horizon: int,
    final: bool,
    reviews: list[dict[str, Any]] | None = None,
    fast_tracked: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, str]:
    today = now.date()
    tracker = str(data["tracker"])
    prefix = one_line(data.get("issue_url_prefix"))
    names = _Names(data.get("people") or {}, _do_not_ping(data))
    project = one_line(data.get("project_name"))
    groups: dict[str, list[tuple[Mapping[str, Any], str]]] = {
        "decision": [],
        "release_manager": [],
        "in_flight": [],
        "fix_work": [],
        "hardening": [],
    }
    deadlines: list[tuple[date, int, str]] = []
    decide_by: dict[datetime, list[tuple[Mapping[str, Any], str, str]]] = {}
    unlisted = 0
    open_count = 0

    def heading(report: Mapping[str, Any], lead: str = "") -> list[str]:
        title = names.scrub(one_line(report.get("title")))
        url = _url(report, tracker, prefix)
        if title:
            return [f"- {lead}{title}", f"  {url}"]
        return [f"- {lead.rstrip(': ')}", f"  {url}"] if lead else [f"- {url}"]

    for report in sorted(reports, key=lambda r: int(r["issue"])):
        if _closed(report):
            continue
        open_count += 1
        group = _group(report, final)
        release, due = _release(report, final)
        if group == "decision":
            pending = _question(report)
            if pending:
                since = _date(pending.get("since"))
                waited = (today - since).days if since else 0
                question = names.scrub(one_line(pending.get("question")))[:QUESTION_CHARS]
                asked = names.names(pending.get("asked") or [], "the security team")
                due_at = _deadline(pending)
                by = f"; decide by {_stamp(due_at)}" if due_at else ""
                line = (
                    f"  Question: {question or 'decision pending'}\n"
                    f"  Asked: {asked}; waiting {waited} days{by}"
                )
                groups[group].append((report, line))
                if due_at:
                    default = names.scrub(one_line(pending.get("default")))[:QUESTION_CHARS]
                    decide_by.setdefault(due_at, []).append((report, question or "decision pending", default))
            else:
                groups[group].append((report, "  Not triaged yet; no proposal on the tracker"))
        elif group == "release_manager":
            rm = names.name(report.get("release_manager"))
            released = _date(report.get("released_on"))
            shipped = f"{release} shipped" if release else "the release"
            held = (
                f"{(today - released).days} days since {shipped}"
                if released
                else f"since {shipped}, date unknown"
            )
            line = f"  Release manager: {rm}; waiting {held}" if rm else f"  Waiting {held}"
            groups[group].append((report, line))
        elif group == "in_flight":
            state = _pr_state(report)
            labels = _labels(report, final)
            if not state:
                state = "merged" if "pr merged" in labels else "open" if "pr created" in labels else ""
            pr_state = {"open": "fix PR open", "merged": "fix PR merged"}.get(state, "fix PR in progress")
            train = f"release {release}, {_when(due)}" if release else "no release train set"
            groups[group].append((report, f"  {pr_state}; {train}"))
        elif group == "fix_work":
            target = f"target {release}, cut {_when(due)}" if release else "no target release set"
            groups[group].append((report, f"  {target}"))
        elif group == "hardening":
            state = _pr_state(report)
            labels = _labels(report, final)
            if not state:
                state = "merged" if "pr merged" in labels else "open" if "pr created" in labels else ""
            line = {
                "open": "hardening PR open; no CVE",
                "merged": "hardening PR merged; ready for the landed close",
            }.get(state, "no hardening PR yet; no CVE")
            groups[group].append((report, f"  {line}"))
        else:
            unlisted += 1
            continue
        if group in {"in_flight", "fix_work"} and release and due and (due - today).days <= horizon:
            deadlines.append((due, int(report["issue"]), f"release {release} cut"))
        disclosure = _date(report.get("expected_disclosure_by"))
        if disclosure and (disclosure - today).days <= horizon:
            deadlines.append((disclosure, int(report["issue"]), "disclosure window ends"))

    # Longest-waiting question first; untriaged trackers (no question) after them.
    groups["decision"].sort(key=lambda pair: _date((_question(pair[0]) or {}).get("since")) or today)
    subject = (
        f"{project} security tracker state, {today.isoformat()}"
        if project
        else f"Security tracker state, {today.isoformat()}"
    )
    lines = [
        "Hello security team,",
        "",
        f"This is the state of the {open_count} open trackers in {tracker} after today's sync.",
        f"It replaces {len(collapsed)} separate reminder comments on the trackers.",
        "Please answer on each tracker, so every decision stays with its own case.",
        "",
    ]
    if fast_tracked:
        by_number = {int(r["issue"]): r for r in reports}
        lines += [
            f"Decided by fast-track in this run: {len(fast_tracked)}",
            "The operator decided these without a team round, on the basis shown.",
            "If you disagree with one, reply on its tracker: it is reopened and re-triaged.",
            "",
        ]
        for entry in fast_tracked:
            report = by_number.get(entry["tracker"]) or {"issue": entry["tracker"]}
            basis = names.scrub(entry["basis"])[:QUESTION_CHARS]
            lines += [*heading(report), f"  Decided: {entry['class']}; basis: {basis}"]
            lines += [f"  Precedent: {_url({'issue': n}, tracker, prefix)}" for n in entry["precedents"]]
            lines.append("")
    for due_at in sorted(decide_by):
        if due_at <= now:
            lines += [
                f"Decisions past their deadline of {_stamp(due_at)}",
                "Nobody objected on the tracker by the deadline, so this sync proposes the default shown.",
                "",
            ]
        else:
            lines += [
                f"Decisions needed by {_stamp(due_at)}",
                "If nobody objects on the tracker by then, the default shown is applied.",
                "",
            ]
        for report, question, default in decide_by[due_at]:
            lines += [*heading(report), f"  Question: {question}", f"  Default: {default}", ""]
    headings = (
        ("decision", "Needs a decision"),
        ("fix_work", "Fix work needed (valid, no fix PR yet)"),
        ("in_flight", "In flight (fix PR open or merged, awaiting release)"),
        ("release_manager", "Waiting on the release manager (released, advisory not sent)"),
        ("hardening", "Hardening in progress (defense-in-depth, no CVE)"),
    )
    for index, (key, label) in enumerate(headings, start=1):
        entries = groups[key]
        lines += [f"{index}. {label}: {len(entries)}", ""]
        if not entries:
            lines += ["None.", ""]
        for report, detail in entries:
            lines += [*heading(report), detail, ""]
    lines += [f"{len(headings) + 1}. Upcoming deadlines (next {horizon} days, and overdue)", ""]
    if not deadlines:
        lines += ["None.", ""]
    by_issue = {int(r["issue"]): r for r in reports}
    for due, issue, what in sorted(deadlines):
        late = (today - due).days
        flag = f" (OVERDUE by {late} days)" if late > 0 else ""
        lines += [*heading(by_issue[issue], f"{due.isoformat()}: {what}{flag}: "), ""]
    if reviews is not None:
        lines += [f"{len(headings) + 2}. Fix PRs reviewed in this run: {len(reviews)}", ""]
        if not reviews:
            lines += ["None.", ""]
        for review in reviews:
            report = by_issue.get(review["tracker"]) or {"issue": review["tracker"]}
            note = names.scrub(review["note"])[:QUESTION_CHARS]
            outcome = f"Review: {review['outcome']}" + (f"; {note}" if note else "")
            lines += [*heading(report), f"  Fix PR: {review['pr']}", f"  {outcome}", ""]
    if unlisted:
        lines += [f"{unlisted} other open trackers need nothing from the team right now.", ""]
    lines.append("Drafted by the security-issue-sync skill and reviewed before sending.")
    return subject, "\n".join(lines) + "\n"


def _residue(body: str) -> list[dict[str, str]]:
    """What the scrub must have removed: an @-mention, a record ID or a bare reference, line by line."""
    found: list[dict[str, str]] = []
    for line in body.splitlines():
        for what, pattern in _RESIDUE:
            if pattern.search(line):
                found.append({"surface": "email", "guardrail": f"Summary carries {what}", "evidence": line})
        if refs.bare_refs(line):
            found.append(
                {"surface": "email", "guardrail": "Summary carries a bare reference", "evidence": line}
            )
    return found


def _guardrail_check(data: Mapping[str, Any], surfaces: list[dict[str, str]]) -> dict[str, Any]:
    return render.check(
        {
            "surfaces": surfaces,
            "organization": data.get("organization"),
            "own_names": data.get("own_names") or [],
            "own_packages": data.get("own_packages") or [],
            "own_integration_names": data.get("own_integration_names"),
            "cve_tool_url": data.get("cve_tool_url"),
        }
    )


def nudge_summary(data: Mapping[str, Any]) -> dict[str, Any]:
    stage = one_line(data.get("stage")) or "preview"
    if stage not in STAGES:
        return {"ok": False, "refused": f"stage {stage!r} is not one of {', '.join(STAGES)}"}
    final = stage == "final"
    configuration = _guardrail_check(data, [])
    if configuration.get("ok") is False:
        return configuration
    try:
        threshold = _threshold(data.get("nudge_summary_threshold"))
        after = _days_setting(data, "nudge_after_days", DEFAULT_AFTER_DAYS)
        horizon = _days_setting(data, "deadline_horizon_days", DEFAULT_HORIZON_DAYS)
        reviews = _fix_pr_reviews(data)
        fast_tracked = _fast_tracked(data)
    except ValueError as exc:
        return {"ok": False, "refused": str(exc)}
    if threshold is not None and threshold < 1:
        return {"ok": False, "refused": "nudge_summary_threshold must be at least 1, or `off`"}
    now = _time(data["now"])
    now = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    today = now.date()
    reports = _reports(data)
    for report in reports:
        pending = report.get("pending_team_question")
        if not isinstance(pending, Mapping):
            continue
        try:
            due_at = _deadline(pending)
        except ValueError as exc:
            return {"ok": False, "refused": f"tracker {report['issue']}: {exc}"}
        if bool(due_at) != bool(one_line(pending.get("default"))):
            return {
                "ok": False,
                "refused": f"tracker {report['issue']}: a pending decision needs both "
                "`deadline` and `default`, or neither",
            }
    candidates: list[int] = []
    for report in reports:
        pending = _question(report)
        since = _date(pending.get("since")) if pending else None
        nudged = bool(pending.get("nudged")) if pending else False
        if since and not nudged and not _closed(report) and (today - since).days >= after:
            candidates.append(int(report["issue"]))
    candidates.sort()
    if final:
        kept = sorted({int(n) for n in data.get("collapsed") or []})
        if not kept:
            return {
                "ok": False,
                "refused": "stage final needs `collapsed`, the nudges Step 4b replaced; without it there is no summary",
            }
        collapse, collapsed = True, kept
    else:
        collapse = threshold is not None and len(candidates) >= threshold
        collapsed = candidates if collapse else []
    result: dict[str, Any] = {
        "ok": True,
        "stage": stage,
        "threshold": threshold if threshold is not None else "off",
        "nudge_after_days": after,
        "nudge_candidates": candidates,
        "collapse": collapse,
        "collapsed": collapsed,
        "per_tracker_nudges": [] if collapse else candidates,
        "draft": None,
    }
    if not collapse:
        return result
    address = configured(data.get("security_list"))
    if not address or not _ADDRESS.match(address):
        return {
            "ok": False,
            "refused": "security_list is not configured: the summary goes only to the private list",
        }
    public = {str(a).strip().lower() for a in data.get("public_lists") or [] if a}
    if address.lower() in public:
        return {
            "ok": False,
            "refused": f"{address} is a public list; the summary goes only to the private security list",
        }
    subject, body = _render(data, reports, now, collapsed, horizon, final, reviews, fast_tracked)
    checked = _guardrail_check(data, [{"kind": "email", "text": body}])
    violations = list(checked["violations"]) + _residue(body)
    result["draft"] = {
        "to": address,
        "subject": subject,
        "body": body,
        "new_thread": True,
        "clean": not violations,
        "violations": violations,
    }
    made = data.get("draft")
    if isinstance(made, Mapping) and one_line(made.get("id")):
        where = one_line(made.get("url"))
        label = f"[{code(made['id'])}]({where})" if where else code(made["id"])
        result["recap_line"] = (
            f"- {len(collapsed)} nudges replaced by summary email draft {label} to {address}: review and send it."
        )
    return result
