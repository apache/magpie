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
"""Step 5b: whether the regenerated CVE JSON is pushed, and what the run says about it.

The decision flow of `apply-and-push.md`, in order, each call fed what the
previous one printed (`next` names the command to run and pass back):

1. no regeneration (no CVE) — `skip`;
2. the eight pre-push gates, first failure — `block`. Four are checked
   here on the JSON: the title through the cve-allocate strip cascade, the
   title's length (the record generator's `title_length` report entries
   when `report_json` names its `--report-json` file, plus the bare and
   posted length of the JSON's own title; an `error` blocks, a `warning`
   over 100 characters is returned in `warnings` on every answer), an
   upgrade-target version in the summary, the `CWE-NNN: <Title>` long form.
   While the fix is unreleased no version exists to name, so the `NEXT VERSION`
   placeholder passes with a warning on a JSON whose state is still `allocated`,
   outside a `fix released` transition; every later state needs the number.
   Four need judgement and come in as the model's verdicts (`judged`):
   trigger conditions, the incomplete-fix clause, the private-finder
   anonymisation, the conservative affected range. A verdict not given is
   asked for, never assumed;
   a record that is `public` in the CVE tool while the regenerated JSON
   carries a lower state is a `block` too (`public_state_kept`): the CNA
   published it, the tracker is behind, and the push would walk it back;
3. the session probe — `expired` / `not-configured` is a manual-paste
   `hand-off`, with a recap blocker only when a `fix released` transition
   leaves the record `allocated`;
4. the push — a non-zero exit is a manual-paste `hand-off` with the error
   as a blocker, never retried this run;
5. the verify — a push carrying `review-ready` onto an `allocated` record is
   confirmed with `fetch_current_state`; `allocated` after it is a blocker
   that fires the fill-fields comment, and a fetch that failed or came back
   `unknown` is a blocker that posts nothing about the hand-off this run.

Every `cve-tool` command it names carries `--pmc <pmc>` when `pmc` is given
(`cna_private_owner` from project.md), so a user holding Vulnogram tokens for
several PMCs uses this project's; without it the flag is left out, which still
works for a user with tokens for one PMC only.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from security_management.cve_allocate.title import TRACKER_PREFIXES, strip
from security_management.shared import cve_tool, selectors
from security_management.shared.rollup import one_line
from security_management.shared.titles import TITLE_WARN_CHARS, length_check, title_product_prefix

GATES = (
    "title_strip_cascade",
    "title_length",
    "upgrade_target_version",
    "trigger_conditions",
    "incomplete_fix_clause",
    "cwe_long_form",
    "anonymise_private_finder",
    "conservative_affected_range",
)
JUDGED = (
    "trigger_conditions",
    "incomplete_fix_clause",
    "anonymise_private_finder",
    "conservative_affected_range",
)
# The regenerated JSON is Vulnogram-shaped (generate-cve-json), so its
# CNA_private.state is native; `cve-tool fetch --state-only` already prints the
# generic state. `_state` reads either.
NATIVE = {"DRAFT": "allocated", "REVIEW": "review-ready", "READY": "publish-ready", "PUBLIC": "public"}
LATER = ("review-ready", "publish-ready", "public")
_UPGRADE = re.compile(r"upgrade[^.\n]{0,80}?\b[A-Za-z][\w.-]{0,60} v?\d+\.\d+(?:\.\d+)?\b", re.IGNORECASE)
# The project's sentinel for "the release that will carry the fix", bare or in angle brackets.
_UPGRADE_PLACEHOLDER = re.compile(r"\bupgrad(?:e|ing)\b[^.\n]{0,80}?\bNEXT VERSION\b", re.IGNORECASE)
_CWE_LONG = re.compile(r"^CWE-\d+: \S")


def _cna(record: Mapping[str, Any]) -> Mapping[str, Any]:
    return (record.get("containers") or {}).get("cna") or {}


def mechanical(record: Mapping[str, Any], names: list[str], short: list[str]) -> dict[str, bool]:
    cna = _cna(record)
    title = one_line(cna.get("title"))
    summary = " ".join(str(d.get("value") or "") for d in cna.get("descriptions") or [])
    problem = (((cna.get("problemTypes") or [{}])[0].get("descriptions") or [{}])[0]).get("description") or ""
    return {
        "title_strip_cascade": bool(title) and strip(title, names, short, TRACKER_PREFIXES) == title,
        "upgrade_target_version": bool(_UPGRADE.search(summary)),
        "cwe_long_form": bool(_CWE_LONG.match(str(problem))),
    }


def _budget(value: object) -> int | None:
    """A report's `max_title_chars`: an int, or None when absent or not a number."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def title_length(data: Mapping[str, Any], record: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """Why the record title does not fit (None when it does), and the length warnings to surface.

    Two sources, both counted in characters on the strings exactly as posted
    (no whitespace folding): the record generator's report (`report_json`,
    its `title_length` entries), and the JSON's own title checked here, with
    the product prefix when `title_product_prefix` says so (explicit, else the
    report's resolved value, else the configuration chain).
    """
    findings: list[Mapping[str, Any]] = []
    report: Mapping[str, Any] | None = None
    path = one_line(data.get("report_json"))
    if path:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(loaded, Mapping):
            raise ValueError(f"{path} is not a JSON object")
        report = loaded
        findings = [f for f in report.get("title_length") or [] if isinstance(f, Mapping)]
    cna = _cna(record)
    title = str(cna.get("title") or "")
    products = [
        str(a["product"]) for a in cna.get("affected") or [] if isinstance(a, Mapping) and a.get("product")
    ]
    prefix = bool(products) and title_product_prefix(data, report)
    own = length_check(title, products, prefix)
    too_long = bool(own["products_too_long"]) or any(
        f.get("kind") == "product-prefix-over-limit" and f.get("severity") == "error" for f in findings
    )
    budgets = [
        b
        for b in (_budget(own["max_title_chars"]), *(_budget(f.get("max_title_chars")) for f in findings))
        if b is not None
    ]
    budget = min(budgets) if budgets else TITLE_WARN_CHARS
    length = int(own["title_chars"] or 0)
    shorten = (
        f"propose a shorter record title of at most {budget} characters through the title row of "
        "Step 1d (the title, not a body field; never add the product name or the word Apache to it), "
        "re-regenerate and re-scan; do not push"
    )
    blocked = None
    if too_long and (own["over_limit"] or any(f.get("severity") == "error" for f in findings)):
        blocked = (
            f"the affected product names alone take {own['prefix_chars']} characters of the posted title, "
            "leaving no room within the record's 256: a products problem (too many or too long product names), "
            "so merge or shorten the affected product entries first; do not push"
        )
    elif own["over_limit"] or any(f.get("severity") == "error" for f in findings):
        posted = int(own["posted_chars"] or 0)
        blocked = (
            f"the record title is {length} characters"
            + (f", {posted} as the CVE tool posts it with the product names" if posted > length else "")
            + f", over the record's 256: {shorten}"
        )
    warnings = []
    longest = max(
        [length, *(int(f["title_chars"]) for f in findings if _budget(f.get("title_chars")) is not None)]
    )
    if longest > TITLE_WARN_CHARS:
        warnings.append(
            f"the record title is {longest} characters, over {TITLE_WARN_CHARS}: it is reused in the "
            f"announcement mail subject, so propose a shorter title of at most {budget} characters "
            "(shorten it; never add the product name or the word Apache to it)"
        )
    return blocked, warnings


def _state(value: object) -> str | None:
    text = one_line(value)
    return NATIVE.get(text.upper(), text.lower() or None) if text else None


def _awaits_release(data: Mapping[str, Any], record: Mapping[str, Any]) -> bool:
    """Whether the summary may still say `NEXT VERSION`: an `allocated` record whose fix is not released."""
    summary = " ".join(str(d.get("value") or "") for d in _cna(record).get("descriptions") or [])
    return (
        _state((record.get("CNA_private") or {}).get("state")) == "allocated"
        and not data.get("fix_released_transition")
        and bool(_UPGRADE_PLACEHOLDER.search(summary))
    )


def _pmc_args(data: Mapping[str, Any]) -> tuple[str, ...]:
    """`--pmc <pmc>` for the CVE-tool commands, or nothing when no PMC is given."""
    pmc = one_line(data.get("pmc"))
    return ("--pmc", pmc) if pmc else ()


def decide(data: Mapping[str, Any]) -> dict[str, Any]:
    cve_id = one_line(data.get("cve_id"))
    pmc = _pmc_args(data)

    warnings: list[str] = []

    def out(action: str, why: str, **extra: Any) -> dict[str, Any]:
        return {
            "warnings": warnings,
            "ok": True,
            "action": action,
            "gate_failed": extra.pop("gate_failed", None),
            "handoff_variant": extra.pop("handoff_variant", None),
            "state_advance": extra.pop("state_advance", None),
            "recap_blocker": extra.pop("recap_blocker", False),
            "next": extra.pop("next", None),
            "reason": why,
            **extra,
        }

    if not data.get("regenerated") or not cve_id:
        return out(
            "skip", "Step 5a did not regenerate the JSON (no CVE allocated): there is no record to push"
        )
    cve_id = cve_id.upper()
    if not selectors.CVE.match(cve_id):
        return {"ok": False, "refused": f"cve_id {cve_id!r} is not CVE-YYYY-NNNNN"}
    names = [one_line(n) for n in data.get("project_names") or [] if one_line(n)]
    if not names:
        return {"ok": False, "refused": "project_names is empty: read them from title-normalization.md"}
    checks = mechanical(data.get("record") or {}, names, [one_line(n) for n in data.get("short_names") or []])
    try:
        title_blocked, found = title_length(data, data.get("record") or {})
    except (OSError, ValueError) as exc:
        return {"ok": False, "refused": f"report_json could not be read: {exc}"}
    checks["title_length"] = title_blocked is None
    warnings.extend(found)
    if not checks["upgrade_target_version"] and _awaits_release(data, data.get("record") or {}):
        checks["upgrade_target_version"] = True
        warnings.append(
            "the summary still says NEXT VERSION: name the release that carries the fix once it is known; "
            "a record past the allocated state is not pushed without it"
        )
    judged = data.get("judged") or {}
    for gate in GATES:
        if gate in checks:
            passed = checks[gate]
        else:
            if gate not in judged:
                return out(
                    "pending",
                    f"judge the {gate} gate on the regenerated JSON and pass it in judged",
                    next=gate,
                )
            passed = bool(judged[gate])
        if not passed:
            return out(
                "block",
                f"the {gate} gate fails: {title_blocked}"
                if gate == "title_length"
                else f"the {gate} gate fails: fix the body field, re-regenerate and re-scan; do not push",
                gate_failed=gate,
            )
    before = _state(data.get("record_state"))
    pushed = _state(((data.get("record") or {}).get("CNA_private") or {}).get("state"))
    if before == "public" and pushed != "public":
        # The CNA published the record (possibly by hand, after this sync's gather):
        # a push carrying a lower state would walk it back. The tracker is behind,
        # not the record.
        return out(
            "block",
            f"the record is public in the CVE tool but the regenerated JSON carries {pushed or 'no state'}: "
            "set CNA_private.state to PUBLIC in the JSON before pushing, never pass the tool's downgrade "
            "override, propose capturing the Public advisory URL on the tracker, and ask the CNA to re-push "
            "the update to cve.org",
            gate_failed="public_state_kept",
        )
    transition = bool(data.get("fix_released_transition"))
    stuck = transition and before == "allocated"
    probe = one_line(data.get("session")).lower() or None
    if probe is None:
        return out("pending", "probe the CVE tool session", next=cve_tool.command(data, "check", *pmc))
    if probe in ("expired", "not-configured"):
        why = (
            "the session expired: remind the operator to re-run cve-tool setup --pmc <project>; manual-paste hand-off this run"
            if probe == "expired"
            else "no session is configured: manual-paste hand-off through the source tab"
        )
        if stuck:
            why += "; the record is still allocated on a fix released transition, so the recap carries the deferral blocker"
        return out("hand-off", why, handoff_variant="manual-paste", recap_blocker=stuck)
    if probe != "valid":
        return {"ok": False, "refused": f"session {probe!r} is none of valid, expired, not-configured"}
    if data.get("push_exit") is None:
        json_file = one_line(data.get("json_file")) or f"<scratch>/cve-{cve_id}.json"
        return out(
            "pending",
            "push the regenerated JSON",
            next=cve_tool.command(data, "push", "--cve-id", cve_id, "--json-file", json_file, *pmc),
        )
    if int(data["push_exit"]) != 0:
        return out(
            "hand-off",
            "the push failed: surface the error verbatim, use the manual-paste hand-off, and retry on the next sync (not now)",
            handoff_variant="manual-paste",
            recap_blocker=True,
        )
    if before == "allocated" and pushed == "review-ready":
        fetched = _state(data.get("fetched_state"))
        if fetched is None:
            return out(
                "pending",
                "verify the state advance",
                next=cve_tool.command(data, "fetch", "--cve-id", cve_id, "--state-only", *pmc),
            )
        if fetched in LATER:
            return out(
                "push",
                "pushed, and the record moved allocated -> review-ready",
                handoff_variant="oauth-pushed",
                state_advance="allocated->review-ready",
            )
        if fetched == "allocated":
            return out(
                "push",
                "pushed, but the record is still allocated: do not post the RM hand-off; fire the fill-fields comment",
                handoff_variant="oauth-pushed",
                recap_blocker=True,
            )
        return out(
            "push",
            f"pushed, but the state fetch returned {fetched}: surface it as a blocker, post nothing on the RM hand-off front, and retry the verification on the next sync",
            recap_blocker=True,
        )
    return out("push", "pushed; the record's state did not change", handoff_variant="oauth-pushed")
