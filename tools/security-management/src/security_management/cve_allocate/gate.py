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
"""Inputs, Step 0 item 5, Step 1, and the CVE ID that comes back.

- `selector`: one tracker (`242`, `#242`, `<tracker>#242`, the issue URL, or
  a backend ID) and an optional `CVE-YYYY-NNNNN` override; a token that
  looks like a CVE ID but is malformed is refused, never repaired. Several
  GitHub trackers, with no override, are one batch (`batch.md`).
- `blockers`: the Step 1 checks as a function of state, labels and the *CVE
  tool link* value `body-field-get` printed. The `needs triage` warning
  only fires when no hard blocker did, and so do the release-check ones:
  `never-released` needs the user to confirm that a CVE is still wanted,
  `unknown` is a soft warning that the check was not done. The release
  check never blocks.
- `preflight`: the two `cve-tool check` exits as the Step 3 path.
- `cve`: the one `CVE-YYYY-NNNNN` in text the user pasted back.
- `cves`: the batch paste-back, one `<N>: CVE-YYYY-NNNNN` per line.
- `allocate_result`: what a `cve-tool allocate` exit means next. The
  allocation is never re-run automatically.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from security_management.shared import cve_tool, released, selectors
from security_management.shared.rollup import one_line
from security_management.shell import dq, w

CVE_FIELD = "CVE tool link"
CVE_ALLOCATED = "cve allocated"
DUPLICATE = "duplicate"
NEEDS_TRIAGE = "needs triage"
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-cve-allocate"
# One batch is one proposal a human reads in full, so it stays short enough to read.
MAX_BATCH = 20

_CVE_IN_FIELD = re.compile(r"CVE-\d{4}-\d+")
_CVE_LIKE = re.compile(r"(?<![\w-])CVE-[\w-]*", re.IGNORECASE)
_SKILL = re.compile(r"^/?(?:magpie-security:)?(?:security-)?cve-allocate$", re.IGNORECASE)
_BACKEND_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _names(value: Any) -> list[str]:
    if isinstance(value, Mapping):
        value = value.get("nodes") or []
    return [str(v.get("name") if isinstance(v, Mapping) else v) for v in value or []]


def _cve_tokens(text: str) -> tuple[list[str], list[str]]:
    """`(valid, malformed)` CVE-like tokens in `text`, valid ones upper-cased and de-duplicated."""
    valid: list[str] = []
    malformed: list[str] = []
    for match in _CVE_LIKE.finditer(text):
        token = match.group(0).rstrip(".,;:-_")
        upper = token.upper()
        if selectors.CVE.match(upper):
            if upper not in valid:
                valid.append(upper)
        else:
            malformed.append(token)
    return valid, malformed


def _github_reads(issue: int, tracker: str, field: str) -> list[str]:
    return [
        f"gh issue view {issue} --repo {w(tracker)} --json number,title,state,labels,milestone,assignees,author",
        f"{READ} body-field-get {issue} {dq(field)}",
    ]


def selector(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    platform = str(data.get("platform") or "github")
    field = str(data.get("cve_field") or CVE_FIELD)
    words = str(data.get("invocation") or "").split()
    if words and _SKILL.match(words[0]):
        words = words[1:]
    valid, malformed = _cve_tokens(" ".join(words))
    if malformed:
        return {
            "ok": False,
            "refused": f"{malformed[0]!r} is not a CVE ID of the form CVE-YYYY-NNNNN: ask for the correct one",
        }
    if len(valid) > 1:
        return {"ok": False, "refused": f"more than one CVE ID given ({', '.join(valid)}): name one"}
    rest = " ".join(word for word in words if not _CVE_LIKE.fullmatch(word.rstrip(".,;:")))
    if not rest.strip():
        return {"ok": False, "refused": "no tracker given: ask for the issue number first"}
    if platform == "github":
        try:
            numbers = selectors.issue_numbers(rest, tracker)
        except ValueError as exc:
            return {"ok": False, "refused": str(exc)}
        if len(numbers) > 1:
            if valid:
                return {
                    "ok": False,
                    "refused": "a CVE ID override names one CVE for one tracker: give one tracker with it",
                }
            if len(numbers) > MAX_BATCH:
                return {
                    "ok": False,
                    "refused": f"{len(numbers)} trackers is more than one batch of {MAX_BATCH}: split them",
                }
            return {
                "ok": True,
                "batch": True,
                "issues": [{"issue": n, "commands": _github_reads(n, tracker, field)} for n in numbers],
                "cve_override": None,
                "resume_step": 1,
            }
        issue: int | str = numbers[0]
        commands = _github_reads(issue, tracker, field)
    else:
        tokens = rest.split()
        if len(tokens) != 1 or not _BACKEND_ID.match(tokens[0]):
            return {"ok": False, "refused": f"{rest!r} is not one {platform} tracker ID"}
        issue = tokens[0]
        commands = [f"{READ} issue-view {w(issue)}", f"{READ} body-field-get {w(issue)} {dq(field)}"]
    override = valid[0] if valid else None
    return {
        "ok": True,
        "issue": issue,
        "cve_override": override,
        "resume_step": 4 if override else 1,
        "commands": commands,
    }


def _either(names: Sequence[str]) -> str:
    if len(names) <= 2:
        return " or ".join(names)
    return f"{', '.join(names[:-1])}, or {names[-1]}"


def blockers(data: Mapping[str, Any]) -> dict[str, Any]:
    labels = _names(data.get("labels"))
    scopes = [str(s) for s in data.get("scope_labels") or []]
    if not scopes:
        return {"ok": False, "refused": "scope_labels is empty: read the scope labels from project.md"}
    try:
        release_check = released.verdict_of(data.get("released"))
    except ValueError as exc:
        return {"ok": False, "refused": str(exc)}
    allocated = str(data.get("cve_allocated_label") or CVE_ALLOCATED)
    duplicate = str(data.get("duplicate_label") or DUPLICATE)
    needs_triage = str(data.get("needs_triage_label") or NEEDS_TRIAGE)
    override = one_line(data.get("cve_override")).upper() or None
    link = str(data.get("cve_tool_link") or "")
    existing = _CVE_IN_FIELD.findall(link)
    found: list[str] = []
    resumed = bool(override) and existing == [override]

    if str(data.get("state") or "").upper() != "OPEN":
        found.append(
            "Issue is closed — allocating a CVE for a closed tracker is almost always a mistake "
            "(closed as invalid, duplicate or already announced); ask the user what they intend"
        )
    if data.get("cve_tool_link_undecided"):
        found.append(
            "The CVE tool link field cannot be read unambiguously (a repeated or ambiguous heading) — "
            "fix the body before allocating"
        )
    elif existing and not resumed:
        found.append(f"CVE already allocated: {existing[0]} found in the CVE tool link body field")
    if allocated in labels and not resumed:
        found.append(f"`{allocated}` label already present")
    if duplicate in labels:
        found.append(
            "Tracker is marked duplicate — the canonical tracker already carries the CVE; "
            "allocating here would create a second CVE for the same root cause"
        )
    set_scopes = [s for s in scopes if s in labels]
    if not set_scopes:
        found.append(
            f"No scope label set ({_either(scopes)}) — scope is required to map the product/packageName "
            "in the CVE record; set the scope label before allocating"
        )
    elif len(set_scopes) > 1:
        found.append(
            f"More than one scope label set ({', '.join(set_scopes)}) — the CVE record names one product; "
            "keep one scope label before allocating"
        )
    warnings = []
    soft_warnings = []
    if not found and needs_triage in labels:
        warnings.append(
            f"{needs_triage} label is still set — confirm the valid/invalid decision has landed before allocating"
        )
    release_check = release_check or {}
    verdict = release_check.get("verdict")
    if not found and verdict == released.NEVER:
        checked = ", ".join(str(t) for t in release_check.get("checked_releases") or []) or "none listed"
        warnings.append(
            f"The affected code is in no final release (checked: {checked}) — this is hardening to fix "
            "before the first release that would contain it, not a CVE; allocate only if the user "
            "explicitly confirms a CVE is still wanted"
        )
    if not found and verdict == released.UNKNOWN:
        soft_warnings.append(
            "Release check not done — whether the affected code was ever in a final release is unconfirmed"
        )
    return {
        "verdict": "blocked" if found else "proceed",
        "blockers": found,
        "warnings": warnings,
        "soft_warnings": soft_warnings,
        "explicit_confirmation": verdict == released.NEVER and not found,
        "affected_releases": list(release_check.get("affected_releases") or []),
        "existing_cve": existing[0] if existing else None,
        "already_wired": resumed,
        "scope_label": set_scopes[0] if len(set_scopes) == 1 else None,
    }


def _check(scope: str, data: Mapping[str, Any]) -> str:
    if scope == "server":
        return cve_tool.command(data, "check", "--server", "--quiet")
    pmc = one_line(data.get("pmc"))
    # The PMC's own allocate token: without it, tokens for two PMCs make the check refuse.
    return cve_tool.command(data, "check", "--allocate", *(("--pmc", pmc) if pmc else ()))


def setup_handoff(data: Mapping[str, Any]) -> str:
    """The numbered steps the operator follows to approve a token: the agent never runs the setup.

    The approval carries the operator's own login and MFA, and the token file
    sits where the sandbox can neither read nor write, so the setup runs in the
    operator's own terminal and browser, and the agent resumes on their word.
    """
    pmc = one_line(data.get("pmc")) or "<pmc>"
    setup = cve_tool.command(data, "setup", "--pmc", pmc)
    check = _check("allocate", {**dict(data), "pmc": pmc})
    return "\n".join(
        [
            f"1. In your own terminal (not through the agent, and not as a `!` command), run: `{setup}`",
            "2. Your regular browser opens the tool's approval page; if it does not, open the URL the command prints.",
            f"3. Log in with your own account (MFA included) and approve the tokens offered for `{pmc}`; you may be asked to approve twice.",
            "4. The command stores the token itself: there is nothing to copy or paste into the session.",
            f"5. Check it: `{check}` should print `valid` and `allocate token for {pmc}`.",
            "6. Tell the agent the token is done; it re-runs the check and carries on.",
        ]
    )


_NO_TOOL = {
    20: "no `cve_authority.tool` declared anywhere; take the recipe path and say which key is missing",
    21: "the configured CVE tool has no adapter; take the recipe path",
    22: "the adapter does not implement the check operation; take the recipe path",
}


def preflight(data: Mapping[str, Any]) -> dict[str, Any]:
    pmc = one_line(data.get("pmc"))
    setup = cve_tool.command(data, "setup", "--pmc", pmc or "<pmc>")

    def out(
        path: str | None, why: str, *, offer_setup: bool = False, command: str | None = None
    ) -> dict[str, Any]:
        return {
            "path": path,
            "reason": why,
            "offer_setup": offer_setup,
            "setup_command": setup if offer_setup else None,
            "setup_handoff": setup_handoff(data) if offer_setup else None,
            "command": command,
        }

    if data.get("governance_member") is not True:
        return out("recipe", "API allocation is only for a governance-authorised user")
    if data.get("server_exit") is None:
        return out(None, "run the server check first", command=_check("server", data))
    server = int(data["server_exit"])
    if server == 4:
        return out(
            "recipe", "the server has neither browser-approved tokens nor JSON answers from /allocatecve"
        )
    if server == 3:
        return out("recipe", "network error on the server check; mention it")
    if server in _NO_TOOL:
        return out("recipe", _NO_TOOL[server])
    if server != 0:
        return out("recipe", f"unexpected server-check exit {server}")
    if data.get("allocate_exit") is None:
        return out(None, "the server supports it: check the allocate token", command=_check("allocate", data))
    code = int(data["allocate_exit"])
    if code == 0:
        lines = [one_line(line) for line in str(data.get("allocate_stdout") or "").splitlines()]
        if pmc and f"allocate token for {pmc}" in lines:
            return out("api", f"a live allocate token for {pmc}")
        return out(
            None,
            f"the live allocate token is not for {pmc or '<pmc>'}: hand the operator the setup steps for it",
            offer_setup=True,
        )
    if code in (1, 2):
        state = "expired" if code == 1 else "not-configured"
        return out(
            None,
            f"allocate token {state}: hand the operator the setup steps, then re-run the check",
            offer_setup=True,
        )
    if code == 4:
        return out("recipe", "unsupported: the server answers HTML")
    if code in _NO_TOOL:
        return out("recipe", _NO_TOOL[code])
    return out("recipe", f"allocate check failed (exit {code}); mention the error")


def cve(data: Mapping[str, Any]) -> dict[str, Any]:
    valid, malformed = _cve_tokens(str(data.get("text") or ""))
    if len(valid) > 1:
        return {
            "ok": False,
            "refused": f"more than one CVE ID ({', '.join(valid)}): ask which one was allocated",
        }
    if not valid:
        if malformed:
            return {
                "ok": False,
                "refused": f"{malformed[0]!r} is not of the form CVE-YYYY-NNNNN: ask for the correct ID",
            }
        return {"ok": False, "refused": "no CVE-YYYY-NNNNN in the reply: wait for the allocated ID"}
    out: dict[str, Any] = {"ok": True, "cve_id": valid[0], "ignored_malformed": malformed}
    template = one_line(data.get("record_url_template"))
    if template:
        out["record_url"] = record_url(template, valid[0])
    return out


_CVES_LINE = re.compile(r"^\s*[-*]?\s*#?(?P<issue>\d+)\s*[:=]\s*(?P<rest>.*)$")


def cves(data: Mapping[str, Any]) -> dict[str, Any]:
    """The batch paste-back: one `<tracker>: CVE-YYYY-NNNNN` per line, for the trackers of the batch.

    Refuses a malformed ID, a tracker outside the batch, a tracker named twice
    and one ID given to two trackers. A tracker without a line is `pending`:
    its ID is never guessed.
    """
    try:
        issues = [int(n) for n in data.get("issues") or []]
    except TypeError, ValueError:
        return {"ok": False, "refused": "issues must be the batch's issue numbers"}
    if not issues:
        return {"ok": False, "refused": "issues is empty: pass the batch's issue numbers"}
    allocated: dict[int, str] = {}
    owner: dict[str, int] = {}
    for line in str(data.get("text") or "").splitlines():
        match = _CVES_LINE.match(line)
        if match and int(match.group("issue")) in issues and not _CVE_LIKE.search(line):
            # `245: CVE 2026 1234` names a tracker of the batch but carries no CVE- token: refuse, never leave it pending.
            return {
                "ok": False,
                "refused": f"{line.strip()!r} names tracker {match.group('issue')} without a CVE-YYYY-NNNNN: ask again",
            }
        if not _CVE_LIKE.search(line):
            continue
        if not match:
            return {
                "ok": False,
                "refused": f"{line.strip()!r} does not say which tracker: ask for `<N>: CVE-…`",
            }
        issue = int(match.group("issue"))
        valid, malformed = _cve_tokens(match.group("rest"))
        if malformed:
            return {"ok": False, "refused": f"{malformed[0]!r} is not of the form CVE-YYYY-NNNNN: ask again"}
        if len(valid) != 1:
            return {"ok": False, "refused": f"tracker {issue} needs exactly one CVE ID on its line"}
        if issue not in issues:
            return {"ok": False, "refused": f"tracker {issue} is not in this batch"}
        if issue in allocated:
            return {"ok": False, "refused": f"tracker {issue} is named twice: ask which ID it got"}
        if valid[0] in owner:
            return {
                "ok": False,
                "refused": f"{valid[0]} is given to both {owner[valid[0]]} and {issue}: ask which one it belongs to",
            }
        allocated[issue] = valid[0]
        owner[valid[0]] = issue
    if not allocated:
        return {
            "ok": False,
            "refused": "no `<N>: CVE-YYYY-NNNNN` line in the reply: wait for the allocated IDs",
        }
    template = one_line(data.get("record_url_template"))
    return {
        "ok": True,
        "allocated": [
            {
                "issue": n,
                "cve_id": allocated[n],
                **({"record_url": record_url(template, allocated[n])} if template else {}),
            }
            for n in issues
            if n in allocated
        ],
        "pending": [n for n in issues if n not in allocated],
    }


def record_url(template: str, cve_id: str) -> str:
    if not selectors.CVE.match(cve_id):
        raise ValueError(f"{cve_id!r} is not a CVE ID")
    for token in ("<CVE-ID>", "{cve_id}", "<CVE-YYYY-NNNNN>", "{CVE-ID}"):
        if token in template:
            return template.replace(token, cve_id)
    raise ValueError(f"record_url_template {template!r} has no <CVE-ID> placeholder")


def allocate_result(data: Mapping[str, Any]) -> dict[str, Any]:
    code = int(data["exit"])
    first = next((one_line(line) for line in str(data.get("stdout") or "").splitlines() if line.strip()), "")
    stderr = str(data.get("stderr") or "")
    pmc = one_line(data.get("pmc")) or "<pmc>"
    check = f"ask the user to check {pmc}'s records in the CVE tool before anything else"

    def out(next_step: str, why: str, cve_id: str | None = None) -> dict[str, Any]:
        return {"next": next_step, "cve_id": cve_id, "message": why, "rerun_allocate": False}

    if code in (0, 6):
        if not selectors.CVE.match(first):
            return out(
                "check-records",
                f"exit {code} without a CVE ID on the first line: {check}; never re-run the allocation",
            )
        if code == 0:
            return out("step-4", "allocated; no paste-back needed", first)
        return out(
            "step-4",
            "the ID is reserved but the CVE tool did not save its record; the sync push creates it",
            first,
        )
    if code == 5:
        return out(
            "stop",
            "the PMC cannot allocate directly and the CVE tool mailed the security team: resume later with the ID as an override",
        )
    if code == 1:
        result = out(
            "setup",
            "the token expired and nothing was sent: hand the operator the setup steps, then allocate once more after a fresh yes",
        )
        result["rerun_allocate"] = True
        result["setup_handoff"] = setup_handoff(data)
        return result
    if code == 4:
        return out(
            "check-records",
            f"the CVE tool answered HTML with no ID: {check} (it may have allocated), then use the recipe",
        )
    if "may still have gone through" in stderr:
        return out("check-records", f"the request may still have gone through: {check}, then use the recipe")
    return out("recipe", "allocation failed: show stderr, then use the recipe")
