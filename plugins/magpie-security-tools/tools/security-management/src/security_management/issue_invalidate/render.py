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
"""Steps 5b, 5e and 7: the closing comment, the rollup entry and the recap.

Each takes the close `reason` (`invalid` by default, `defense-in-depth`,
`info-only`): it names the reason in the closing comment, the rollup action
label `Closed as <reason>` and the recap, and a `defense-in-depth` close ends
on the next step *file the public hardening PR* instead of a terminal one.
A `defense-in-depth` request also takes its `outcome` (from `labels` /
`apply-plan`): `fix` records the disposition on a tracker that stays open
(rollup label *Defense-in-depth: hardening in progress (no CVE)*, next step
`security-issue-fix <N>`, no terminal hand-off), and `landed` closes it as
`completed`, naming the fix PR (`fix_pr`) the hardening landed in.

The closing comment is brief and process-shaped: it links the deciding
comment (with `fast_tracked: true`, a triage fast-track decision rather
than a team consensus) and the rollup, and says where the reporter reply is (never the
reasoning). The rollup entry carries at most 5 verbatim quotes, the canned
section, exactly one *Reporter notification* line (refused when no case
applies, or when a GHSA case lacks the advisory id or, for `ghsa_comment`,
the posted comment's URL, rather than rendering a placeholder in their place;
a quote missing its `author`, `quote` or `comment` is refused too), the board state and the terminal next step, every line at column
0. The recap links every permalink and ends with the hand-off line.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from security_management.issue_invalidate import reasons
from security_management.shared import body, refs, rollup
from security_management.shared.rollup import code, one_line
from security_management.shell import dq

LABEL = reasons.action_label(reasons.INVALID)
MAX_QUOTES = 5
POLICY = (
    "[Reporter credit policy](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/"
    "issue-import-from-pr/SKILL.md#reporter-credit-policy-for-public-pr-imports)"
)
HANDOFF = (
    "> Terminal disposition. No further skill runs are expected on\n"
    "> `{tracker}#{number}`. If the team later changes its mind, re-open\n"
    "> the tracker manually and re-run the discussion at Step 5;\n"
    "> there is no `un-invalidate` skill (and there should not be —\n"
    "> reversing {close} is a deliberate team action that\n"
    "> deserves a fresh discussion)."
)
HARDENING = "The hardening is welcome as a public PR; it is not a CVE."
FIX_FIRST = (
    "Recording as `defense-in-depth` {basis}. "
    "The hardening goes in through a public PR, with no CVE and no advisory; "
    "this tracker stays open until that PR lands."
)
LANDED_FIRST = (
    "Closing as `defense-in-depth` {basis}. The hardening landed in {pr}; there is no CVE and no advisory."
)
FIX_HANDOFF = (
    "> Kept open as no-CVE hardening work. `security-issue-fix {number}` writes the\n"
    "> public PR, `security-issue-sync {number}` follows it, and once it merges\n"
    "> sync proposes `security-issue-invalidate {number} as defense-in-depth close`."
)
_PULL = re.compile(r"^https://github\.com/([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)/pull/(\d+)/?$")


def _close_phrase(reason: str) -> str:
    return "an invalid close" if reason == reasons.INVALID else f"a `{reason}` close"


_COMMENT_ID = re.compile(r"(?:#issuecomment-)?(\d+)$")


def comment_id(value: object) -> str:
    match = _COMMENT_ID.search(one_line(value))
    if not match:
        raise ValueError(f"{value!r} is not a comment URL or id")
    return match.group(1)


def pr_link(value: object) -> str:
    """The recorded fix PR as a link: `[owner/repo#N](url)` for a GitHub PR, else the URL as given."""
    url = one_line(value)
    if not url.startswith("https://"):
        raise ValueError(f"{value!r} is not a fix PR URL")
    match = _PULL.match(url)
    return f"[{match.group(1)}#{match.group(2)}]({url})" if match else url


def _outcome(data: Mapping[str, Any], reason: str) -> str:
    result = reasons.checked_outcome(reason, data.get("outcome"))
    if result == reasons.LANDED and not one_line(data.get("fix_pr")):
        raise ValueError("a landed close names the fix PR it landed in: pass `fix_pr`")
    return result


def _where(backend: object) -> str:
    return "the Maildir drafts" if str(backend or "") == "maildir" else "Gmail"


def close_comment(data: Mapping[str, Any]) -> dict[str, Any]:
    decided = comment_id(data["decision_comment"])
    rollup_id = comment_id(data["rollup_comment"])
    case = str(data.get("notification_case") or "")
    reason = reasons.normalise(data.get("reason"))
    if data.get("fast_tracked") is True:
        # The deciding comment is triage's `--fast-track` decision, not a team consensus.
        basis = f"per the fast-tracked triage decision in [this comment](#issuecomment-{decided}); reply there to object"
    else:
        basis = f"per team consensus in [this discussion](#issuecomment-{decided})"
    result = _outcome(data, reason)
    if result == reasons.FIX:
        first = FIX_FIRST.format(basis=basis)
    elif result == reasons.LANDED:
        first = LANDED_FIRST.format(basis=basis, pr=pr_link(data["fix_pr"]))
    else:
        first = f"Closing as `{reason}` {basis}."
        if reason == reasons.DEFENSE_IN_DEPTH:
            first += f" {HARDENING}"
    summary = f"Reasoning summary in the [status rollup](#issuecomment-{rollup_id})"
    if case.startswith(("direct", "via_forwarder", "ghsa_forwarder")):
        who = "the reporter" if case.startswith("direct") else "the forwarder"
        second = f"{summary}; a draft reply to {who} is in {_where(data.get('backend'))} awaiting review."
    elif case == "pr_imported":
        second = f"{summary}; no reporter notification (PR-imported tracker — see the import-from-pr skill's {POLICY})."
    elif case == "ghsa_comment":
        second = f"{summary}; the closure is communicated on the GHSA advisory."
    elif case == "internal_audit":
        second = f"{summary}; no reporter notification (internal audit finding)."
    else:
        second = f"{summary}."
    return {"ok": True, "reason": reason, "outcome": result, "text": f"{first}\n\n{second}\n"}


def _anchor(heading: str) -> str:
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


def _notification(n: Mapping[str, Any], upstream: str) -> str | None:
    case = str(n.get("case") or "")
    draft = code(n.get("draft_id") or "<pending>")
    thread = code(n.get("thread_id"))
    contact = code(n.get("forwarder_contact"))
    ghsa = code(n.get("ghsa_id") or "GHSA-XXXX-XXXX-XXXX")
    kind = "Maildir draft" if str(n.get("backend") or "") == "maildir" else "Gmail draft"
    lines = {
        "direct": (
            f"{kind} {draft} created on thread {thread} anchored at message {code(n.get('message_id'))} — "
            "awaiting user review."
        ),
        "via_forwarder": (
            f"Forwarder-relay draft {draft} to {contact} on thread {thread} per the matching adapter's "
            "`reporter_addressing_block` convention (clickable URL + paste-ready reporter-voice block) — "
            "awaiting user review."
        ),
        "internal_audit": (
            "No reporter notification owed — internal audit finding, no inbound `security@` thread"
            f" (imported from {code(n.get('source_markdown') or 'a project-internal markdown audit')})."
        ),
        "ghsa_comment": (
            f"GHSA-relay-only reporter channel ({ghsa}) — closure communicated as GHSA comment "
            f"{one_line(n.get('ghsa_comment_url') or '<URL>')} / advisory state set to "
            f"`{one_line(n.get('ghsa_state') or 'withdrawn')}`; no Gmail reply needed."
        ),
        "ghsa_forwarder": (
            f"GHSA-relay-only reporter channel ({ghsa}); operator lacks GHSA-write access on `{upstream}`. "
            f"Forwarder-relay draft {draft} queued to {contact} requesting they post the closure comment on "
            "the GHSA on our behalf — awaiting user review."
        ),
        "pr_imported": f"none (no reporter; per {POLICY}).",
        "indeterminate": "none (flag from Step 2 surfaced; user explicitly chose silent close).",
        "silent": f"none — `silent` close chosen: {one_line(n.get('reason') or 'reporter unreachable')}.",
    }
    base = case.removesuffix("_duplicate")
    if base not in lines or (case.endswith("_duplicate") and base not in ("direct", "via_forwarder")):
        return None
    line = lines[base]
    if case.endswith("_duplicate"):
        line += f" The draft names the canonical {code(n.get('canonical_cve') or '<CVE-ID>')}."
    return line


_QUOTE_KEYS = ("author", "quote", "comment")


def _incomplete_ghsa(n: Mapping[str, Any]) -> str | None:
    """Why a GHSA notification would render a placeholder in its place, or None when it is complete."""
    case = str(n.get("case") or "")
    if case not in ("ghsa_comment", "ghsa_forwarder"):
        return None
    if not one_line(n.get("ghsa_id")):
        return f"the `{case}` notification needs `notification.ghsa_id`, the advisory the reporter wrote on"
    if case == "ghsa_comment" and not one_line(n.get("ghsa_comment_url")):
        return (
            "the `ghsa_comment` notification needs `notification.ghsa_comment_url`: post the closing comment "
            "on the advisory first, then render the rollup entry with its URL"
        )
    if case == "ghsa_comment" and not one_line(n.get("ghsa_state")):
        return (
            "the `ghsa_comment` notification needs `notification.ghsa_state`, the advisory's state after the "
            "close (`withdrawn`, or as it was left), rather than a recorded state change that did not happen"
        )
    if case == "ghsa_forwarder" and not one_line(n.get("forwarder_contact")):
        return "the `ghsa_forwarder` notification needs `notification.forwarder_contact`, who the relay draft goes to"
    return None


def _incomplete_quote(quotes: Sequence[Mapping[str, Any]]) -> str | None:
    for index, quote in enumerate(quotes, start=1):
        missing = [key for key in _QUOTE_KEYS if not one_line(quote.get(key))]
        if missing:
            return (
                f"quote {index} lacks {', '.join(f'`{key}`' for key in missing)}: each quote is "
                "`{author, quote, comment}`, with `comment` the source comment's URL or id"
            )
    return None


def rollup_entry(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    reason = reasons.normalise(data.get("reason"))
    result = _outcome(data, reason)
    label = reasons.action_label(reason, result)
    notification_in = data.get("notification") or {}
    if why := _incomplete_ghsa(notification_in):
        return {"ok": False, "refused": why}
    note = _notification(notification_in, str(data.get("upstream") or "<upstream>"))
    if note is None:
        return {
            "ok": False,
            "refused": "no Reporter notification case applies: surface it as a blocker before closing",
        }
    quotes: Sequence[Mapping[str, Any]] = data.get("quotes") or []
    if not quotes:
        return {
            "ok": False,
            "refused": "no reasoning quote: mine the discussion (Step 3) or record the user's reason",
        }
    if why := _incomplete_quote(quotes):
        return {"ok": False, "refused": why}
    canned = one_line(data.get("canned_section"))
    if not canned:
        return {"ok": False, "refused": "the canned response selected in Step 4 is required"}
    branch = one_line(data.get("tracker_default_branch") or "main")
    config = one_line(data.get("project_config") or ".apache-magpie-overrides").strip("/")
    canned_url = f"https://github.com/{tracker}/blob/{branch}/{config}/canned-responses.md#{_anchor(canned)}"
    decided = f"(decided in [comment](#issuecomment-{comment_id(data['decision_comment'])}))."
    if result == reasons.FIX:
        headline = f"**{reasons.FIX_ACTION} on {one_line(data['date'])}** {decided}"
    elif result == reasons.LANDED:
        headline = (
            f"**Closed as `{reason}` on {one_line(data['date'])}: the hardening landed in "
            f"{pr_link(data['fix_pr'])}** {decided}"
        )
    else:
        headline = f"**Closed as `{reason}` on {one_line(data['date'])}** {decided}"
    lines = [
        headline,
        "",
        "**Reasoning** (verbatim from the team's discussion, capped at ~5 quotes):",
        "",
    ]
    for quote in quotes[:MAX_QUOTES]:
        text = body.short_field(one_line(quote["quote"]))
        lines.append(
            f"- @{one_line(quote['author']).lstrip('@')}: > {text} "
            f"([source](#issuecomment-{comment_id(quote['comment'])}))"
        )
    board = data.get("board") or {}
    if result == reasons.FIX:
        board_line = "stays on the board: the tracker is open until the hardening lands."
    elif board.get("archived") and board.get("item_id"):
        board_line = f"archived (item {code(board['item_id'])})."
    else:
        board_line = "not on the board (already removed or never added) — nothing archived."
    lines += [
        "",
        f"**Canned response selected:** *{canned}* in [`canned-responses.md`]({canned_url}).",
        "",
        f"**Reporter notification:** {note}",
        "",
        f"**Project board:** {board_line}",
        "",
        f"**Next:** {reasons.next_step(reason, result, data.get('number'))}",
    ]
    text = rollup.column_zero(refs.linkify("\n".join(lines), tracker)) + "\n"
    notification = data.get("notification") or {}
    return {
        "ok": True,
        "reason": reason,
        "outcome": result,
        "label": label,
        "label_shell": dq(label),
        "text": text,
        "quotes_dropped": max(0, len(quotes) - MAX_QUOTES),
        "needs_amend": "<pending>" in text
        and bool(notification.get("case", "").startswith(("direct", "via", "ghsa_f"))),
        "bare_refs": refs.bare_refs(text),
    }


def recap(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    lines: list[str] = []
    for item in data.get("closed") or []:
        number = int(item["number"])
        reason = reasons.normalise(item.get("reason") or data.get("reason"))
        result = reasons.checked_outcome(reason, item.get("outcome"))
        added = item.get("labels_added") or [
            lbl for lbl in reasons.DEFAULT_LABELS[reason] if result == reasons.CLOSE or lbl != reasons.WONTFIX
        ]
        board = item.get("board") or {}
        draft = item.get("draft") or {}
        link = refs.tracker_link(tracker, number)
        if result == reasons.FIX:
            head = f"**Kept open as {reason}:** {link} — state stays `open`; hardening in progress (no CVE)."
            board_line = "- Project board: stays on the board (open)"
        else:
            state = "closed - completed" if result == reasons.LANDED else "closed - not planned"
            head = f"**Closed as {reason}:** {link} — new state `{state}`."
            board_line = "- Project board: " + (
                f"archived (item {code(board['item_id'])})" if board.get("archived") else "not on board"
            )
        lines += [
            head,
            (
                f"- Labels: added {', '.join(code(x) for x in added)}; "
                f"removed {', '.join(code(x) for x in item.get('labels_removed') or []) or 'none'}."
            ),
            f"- Rollup entry: [permalink]({one_line(item['rollup_url'])})",
            f"- {'Tracker' if result == reasons.FIX else 'Closing'} comment: [permalink]({one_line(item['close_url'])})",
            board_line,
            "- Reporter draft: "
            + (
                f"{code(draft['id'])}" + (f" — {one_line(draft['url'])}" if draft.get("url") else "")
                if draft.get("id")
                else f"none — {one_line(draft.get('reason') or 'no draft owed')}"
            ),
        ]
        following = reasons.next_step(reason, result, number)
        if following != reasons.TERMINAL:
            lines.append(f"- Next: {following}")
        if result == reasons.FIX:
            lines += ["", FIX_HANDOFF.format(number=number), ""]
        else:
            lines += ["", HANDOFF.format(tracker=tracker, number=number, close=_close_phrase(reason)), ""]
    for item in data.get("awaiting") or []:
        lines.append(f"- {refs.tracker_link(tracker, item['number'])}: awaiting consensus — skipped.")
    failed = data.get("failed")
    if failed:
        lines += [
            "",
            (
                f"**Stopped at** {refs.tracker_link(tracker, failed['number'])}, sub-step {one_line(failed.get('substep'))}: "
                f"{one_line(failed.get('error'))}."
            ),
        ]
        remaining = [int(n) for n in data.get("remaining") or []]
        if remaining:
            lines.append(f"Not started: {', '.join(refs.tracker_link(tracker, n) for n in remaining)}.")
    text = "\n".join(lines).rstrip("\n") + "\n"
    return {"text": text, "bare_refs": refs.bare_refs(text)}
