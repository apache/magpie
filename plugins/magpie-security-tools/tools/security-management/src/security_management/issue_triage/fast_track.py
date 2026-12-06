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
"""Step 6 fast-track: the `**Triage decision (fast-tracked)**` comment.

`render` lays out the comment the operator confirmed with `N:fast-track`:
the header and `**Decided disposition: <CLASS>.**` line (markers a proposal
reader never matches, so the pre-flight skip and `invalidate proposed` do
not mistake it for a proposal awaiting the team), the reason, the basis,
why it was not held for discussion, the sibling skill that runs next, and
how to object.

It refuses a comment whose eligibility it can check:

- a class outside `FAST_TRACK_CLASSES` (never VALID, FIX-ALREADY-PUBLIC
  or UNCERTAIN);
- a basis that is not a decided one: a `precedent` basis needs at least one
  STRONG precedent closed as the same class and the `precedent-signal`
  result, which must be `lowers_to_invalid` (never `raises_to_valid`,
  `neutral` or `trust_boundary_load_bearing`) and must cite every precedent
  the basis names; a `standing_decision` basis needs its
  quote found verbatim in the Security Model copy (`model_file`) or in
  `canned-responses.md` (`canned_file`, under a heading in
  `canned_headings`); PROBABLE-DUP takes only a `dedup_match` basis with the
  kept tracker, and a `dedup_match` basis only PROBABLE-DUP;
- any eligibility affirmation in `checks` that is not `true`;
- the `@`-mentions `render-proposal` would refuse, and a Security Model
  quote in `reason` the model does not contain.

Whether the precedent is STRONG, the facts covered and the safeguards
checked in code stays the agent's judgement, affirmed in `checks`; the
operator's `N:fast-track` is the decision.
"""

from collections.abc import Mapping
from typing import Any

from security_management.issue_triage import proposal
from security_management.shared import dispositions, refs
from security_management.shared.rollup import one_line

BASIS_KINDS = ("precedent", "standing_decision", "dedup_match")
STANDING_SOURCES = ("security-model", "canned-responses")
#: Each eligibility affirmation, and the line it renders under "Not held for team discussion".
CHECKS = {
    "facts_covered": "the report adds no mechanism, entry point or affected version that the basis does not cover",
    "safeguards_checked_in_code": "every safeguard the decision relies on was checked in the code, "
    "not taken from the report or the basis",
    "no_open_discussion": "no security-team member has commented with a different view, "
    "and no reporter message is waiting for an answer",
    "no_cve": "no CVE is allocated and no advisory is tied to the tracker",
}
SIBLING = {
    "INVALID": "security-issue-invalidate {n}",
    "DEFENSE-IN-DEPTH": "security-issue-invalidate {n} as defense-in-depth",
    "INFO-ONLY": "security-issue-invalidate {n} as info-only",
    "PROBABLE-DUP": "security-issue-deduplicate {kept} {n}",
}
OBJECT_LINE = (
    "FYI, decided without a team round. If you disagree, reply here: the tracker is reopened and re-triaged."
)


def _refuse(why: str) -> dict[str, Any]:
    return {"ok": False, "refused": why}


def _precedent_basis(tracker: str, klass: str, basis: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    precedents = [p for p in basis.get("precedents") or [] if isinstance(p, Mapping)]
    if not precedents:
        return "a precedent basis names at least one STRONG precedent", []
    signal = basis.get("precedent_signal")
    if not isinstance(signal, Mapping):
        return "a precedent basis carries the `precedent-signal` result as `precedent_signal`", []
    if signal.get("trust_boundary_load_bearing"):
        return "STRONG precedents point both ways (`trust_boundary_load_bearing`): propose instead", []
    # Every fast-tracked class is a non-VALID disposition, so the STRONG precedents must all
    # point away from VALID: `raises_to_valid` or `neutral` (no STRONG rejection) is refused.
    if signal.get("disposition_signal") != "lowers_to_invalid":
        return "a precedent fast-track needs the precedent signal `lowers_to_invalid`: propose instead", []
    citations = [str(c) for c in signal.get("citations") or []]
    lines = []
    for p in precedents:
        if str(p.get("match_strength") or "").upper() != "STRONG":
            return (
                f"precedent {p.get('number')} is not STRONG: only a STRONG precedent is a decided basis",
                [],
            )
        # The basis must be a precedent the signal was computed from, not one added afterwards.
        link = refs.tracker_link(tracker, p.get("number"))
        if not any(link in c for c in citations):
            return (
                f"precedent {p.get('number')} is not among the STRONG precedents `precedent-signal` cited",
                [],
            )
        closed_as = dispositions.normalise_class(p.get("closed_as") or "INVALID")
        if closed_as != klass:
            return f"precedent {p.get('number')} was closed as {closed_as}, not {klass}", []
        closed_at = one_line(p.get("closed_at"))[:10]
        shape = one_line(p.get("one_line_shape"))
        if not closed_at or not shape:
            return f"precedent {p.get('number')} needs `closed_at` and `one_line_shape`", []
        lines.append(
            f"- Direct precedent: {refs.tracker_link(tracker, p['number'])} "
            f"(closed {closed_at} as {klass}, same shape: {shape}); its latest disposition still stands."
        )
    return None, lines


def _standing_basis(data: Mapping[str, Any], basis: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    source = one_line(basis.get("source"))
    quote = str(basis.get("quote") or "").strip()
    if source not in STANDING_SOURCES:
        return f"a standing decision's `source` is one of {', '.join(STANDING_SOURCES)}", []
    if len(quote) < 20:
        return "a standing decision quotes the recorded decision verbatim (`quote`)", []
    if source == "security-model":
        url = one_line(data.get("model_url"))
        path = one_line(data.get("model_file"))
        where = f"the [Security Model]({one_line(basis.get('anchor_url')) or url})"
        if not url or not path:
            return "a Security Model standing decision needs `model_url` and `model_file`", []
    else:
        heading = one_line(basis.get("canned_heading"))
        headings = [one_line(h) for h in data.get("canned_headings") or []]
        if not heading or heading not in headings:
            return "a canned-response standing decision names an exact heading of canned-responses.md", []
        path = one_line(data.get("canned_file"))
        if not path:
            return "a canned-response standing decision needs `canned_file`, the canned-responses.md read", []
        where = f"the canned response *{heading}*"
    try:
        document = proposal.read_prose(path)
    except OSError as exc:
        return f"cannot read {path!r}: {exc.strerror}", []
    missing = proposal.missing_fragment(document, quote)
    if missing is not None:
        return f"standing-decision quote not found verbatim in {source}: {missing!r}", []
    quoted = "\n".join(f"> {line}" if line else ">" for line in quote.splitlines())
    return None, [f"- Standing decision recorded in {where}:", "", quoted]


def render(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    number = int(data["number"])
    klass = dispositions.normalise_class(data.get("class"))
    if klass not in dispositions.FAST_TRACK_CLASSES:
        return _refuse(
            f"a fast-track decides only {', '.join(dispositions.FAST_TRACK_CLASSES)}; "
            f"{one_line(data.get('class')) or 'no class'} gets an ordinary proposal"
        )
    reason = str(data.get("reason") or "").strip()
    if not reason:
        return _refuse("reason is required: one paragraph in the triager's own words")
    quote_problem, verified = proposal.check_model_quotes(reason, data)
    if quote_problem:
        return _refuse(quote_problem)
    handle_problem, handles = proposal.check_handles(data)
    if handle_problem:
        return _refuse(handle_problem)
    checks = data.get("checks") or {}
    unmet = [key for key in CHECKS if checks.get(key) is not True]
    if unmet:
        return _refuse(f"not eligible, propose instead: {', '.join(unmet)} not affirmed")
    basis = data.get("basis") or {}
    kind = one_line(basis.get("kind"))
    if kind not in BASIS_KINDS:
        return _refuse(f"basis.kind must be one of {', '.join(BASIS_KINDS)}")
    if (klass == "PROBABLE-DUP") != (kind == "dedup_match"):
        return _refuse(
            "PROBABLE-DUP is fast-tracked on a STRONG dedup match, and a dedup match only as PROBABLE-DUP"
        )
    kept = basis.get("kept_tracker") if kind == "dedup_match" else None
    extra: list[str] = []
    if kind == "precedent":
        problem, basis_lines = _precedent_basis(tracker, klass, basis)
        decided = "a STRONG precedent closed the same way, with no STRONG precedent pointing the other way"
    elif kind == "standing_decision":
        problem, basis_lines = _standing_basis(data, basis)
        decided = "a standing decision the project recorded for this exact shape"
    else:
        match = one_line(basis.get("match"))
        problem = None if kept and match else "a dedup_match basis needs `kept_tracker` and `match`"
        basis_lines = (
            [f"- STRONG duplicate match with {refs.tracker_link(tracker, kept)}: {match}."] if kept else []
        )
        decided = "a STRONG duplicate match"
    if problem:
        return _refuse(problem)
    if klass == "INFO-ONLY":
        canned = one_line(data.get("canned_heading"))
        headings = [one_line(h) for h in data.get("canned_headings") or []]
        if not canned or canned not in headings:
            return _refuse("INFO-ONLY names an exact heading from canned-responses.md (`canned_heading`)")
        extra.append(f"Canned response: *{canned}*.")
    sibling = SIBLING[klass].format(n=number, kept=int(kept) if kept else 0)
    held = [
        f"- the class is {klass}: allocating a CVE and rating severity stay with the team, so VALID is never fast-tracked;",
        f"- the basis is {decided};",
        *(f"- {CHECKS[key]};" for key in CHECKS),
    ]
    held[-1] = held[-1].rstrip(";") + "."
    parts = [
        dispositions.FAST_TRACK_HEADER,
        "",
        f"{dispositions.DECIDED_PREFIX}{klass}.**",
        "",
        reason,
        "",
        "Basis:",
        "",
        *basis_lines,
    ]
    for block in extra:
        parts += ["", block]
    parts += [
        "",
        "Not held for team discussion because:",
        "",
        *held,
        "",
        f"Next: `{sibling}`, with its own confirmations.",
        "",
        f"{' '.join('@' + h for h in handles)} — {OBJECT_LINE}",
    ]
    text = "\n".join(parts) + "\n"
    scrubbed = proposal.scrub(text, data.get("names") or {}, tracker)
    text = scrubbed["text"]
    path, command = proposal.comment_target(data, number)
    return {
        "ok": True,
        "text": text,
        "class": klass,
        "basis_kind": kind,
        "sibling": sibling,
        "handles": [f"@{h}" for h in handles],
        "replacements_made": scrubbed["replacements_made"],
        "linked_refs": scrubbed["linked_refs"],
        "unlinked_cves": proposal.unlinked_cves(text),
        "model_quotes_verified": verified,
        "file": path,
        "command": command,
    }
