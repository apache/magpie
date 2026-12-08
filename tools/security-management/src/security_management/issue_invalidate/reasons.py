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
"""The close reasons: `invalid` (the default), `defense-in-depth` and `info-only`.

`security-issue-triage` proposes six classes; three of them end in a close this
skill applies, each with its own reason. The reason picks the labels added
(`invalidate.reason_labels` in project.md overrides the defaults per reason),
the closing comment's wording, the rollup action label `Closed as <reason>`,
the default canned response and the next step. The close state is
`not planned` for every reason.

`defense-in-depth` has two modes. `fix` (the default, unless
`invalidate.defense_in_depth_default` says `close`) keeps the tracker open
as no-CVE hardening work: it adds the reason's labels without `wontfix`,
keeps the scope and `pr created` / `pr merged` labels, and hands over to
`security-issue-fix`. `close` is the not-planned close above, except on a
tracker that already carries `pr merged` with a recorded fix PR: that is the
*landed* close, `completed`, labels ending as `defense-in-depth` +
`pr merged`. `outcome` names which of the three applies.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any

INVALID = "invalid"
DEFENSE_IN_DEPTH = "defense-in-depth"
INFO_ONLY = "info-only"
REASONS = (INVALID, DEFENSE_IN_DEPTH, INFO_ONLY)
DEFAULT_LABELS: Mapping[str, tuple[str, ...]] = {
    INVALID: ("invalid",),
    DEFENSE_IN_DEPTH: ("defense-in-depth", "wontfix"),
    INFO_ONLY: ("info-only",),
}
FROM_CLASS = {"INVALID": INVALID, "DEFENSE-IN-DEPTH": DEFENSE_IN_DEPTH, "INFO-ONLY": INFO_ONLY}
CANNED_DEFAULT = {
    INVALID: "the project's generic negative-assessment section, the team's reasoning filling its placeholder",
    DEFENSE_IN_DEPTH: (
        "the project's generic negative-assessment section, augmented to say the hardening is welcome "
        "as a public PR and is not a CVE"
    ),
    INFO_ONLY: "the canned-response heading the triage proposal named, verbatim",
}
TERMINAL = "none — terminal disposition."
NEXT = {
    INVALID: TERMINAL,
    DEFENSE_IN_DEPTH: "file the public hardening PR (normal-process work, no CVE).",
    INFO_ONLY: TERMINAL,
}

# The two defense-in-depth modes, and the three outcomes a close request can have.
FIX = "fix"
CLOSE = "close"
MODES = (FIX, CLOSE)
DEFAULT_MODE = FIX
LANDED = "landed"
OUTCOMES = (CLOSE, FIX, LANDED)
WONTFIX = "wontfix"
PR_MERGED = "pr merged"
FIX_ACTION = "Defense-in-depth: hardening in progress (no CVE)"
LANDED_ACTION = "Closed as defense-in-depth (hardening landed)"
FIX_NEXT = "`security-issue-fix {number}` writes the public hardening PR (no CVE, no advisory)."
DID_CANNED = {
    FIX: (
        "the project's generic negative-assessment section, augmented to say the report is hardening "
        "that will be fixed in a public change, with no CVE"
    ),
    LANDED: (
        "the project's generic negative-assessment section, augmented to say the hardening landed in "
        "the public change, with no CVE"
    ),
}
_MODE_SUFFIX = re.compile(r"^(.*?)[\s_-]+(fix|close)$", re.IGNORECASE)


def normalise(value: object) -> str:
    """`value` as one of the three reasons (`DEFENSE-IN-DEPTH`, `defense in depth` → `defense-in-depth`).

    Empty means the default, `invalid`; anything else raises `ValueError`.
    """
    text = re.sub(r"[\s_]+", "-", str(value or "").strip().lower()).strip(".`")
    if not text:
        return INVALID
    if text not in REASONS:
        raise ValueError(f"{value!r} is not a close reason: one of {', '.join(REASONS)}")
    return text


def split_mode(value: object) -> tuple[str, str | None]:
    """`value` as `(reason, mode)`: `defense-in-depth fix` → (`defense-in-depth`, `fix`).

    A mode is only valid after `defense-in-depth`; anything else raises `ValueError`.
    """
    text = str(value or "").strip()
    match = _MODE_SUFFIX.match(text)
    if not match:
        return normalise(text), None
    reason = normalise(match.group(1))
    if reason != DEFENSE_IN_DEPTH:
        raise ValueError(f"`{match.group(2).lower()}` follows only `defense-in-depth`, not `{reason}`")
    return reason, match.group(2).lower()


def mode(reason: str, value: object = None, default: object = None) -> str | None:
    """The defense-in-depth mode: `value`, else the project's `default`, else `fix`; `None` for other reasons."""
    if reason != DEFENSE_IN_DEPTH:
        return None
    for candidate in (value, default):
        text = str(candidate or "").strip().lower()
        if text:
            if text not in MODES:
                raise ValueError(f"{candidate!r} is not a defense-in-depth mode: one of {', '.join(MODES)}")
            return text
    return DEFAULT_MODE


def outcome(reason: str, did_mode: str | None, labels: Iterable[object], fix_pr: object) -> str:
    """`fix` (stays open), `landed` (close as completed) or `close` (the not-planned close)."""
    if reason != DEFENSE_IN_DEPTH:
        return CLOSE
    if did_mode == FIX:
        return FIX
    names = {str(x).strip().lower() for x in labels or []}
    return LANDED if PR_MERGED in names and str(fix_pr or "").strip() else CLOSE


def checked_outcome(reason: str, value: object) -> str:
    """The `outcome` a render command was given, refused when it does not fit `reason`."""
    text = str(value or CLOSE).strip().lower()
    if text not in OUTCOMES:
        raise ValueError(f"{value!r} is not an outcome: one of {', '.join(OUTCOMES)}")
    if text != CLOSE and reason != DEFENSE_IN_DEPTH:
        raise ValueError(f"outcome `{text}` applies only to a `defense-in-depth` close")
    return text


def labels_for(reason: str, reason_labels: Any) -> list[str]:
    """The labels a close with `reason` adds: the `reason_labels` entry, else the default."""
    configured = reason_labels.get(reason) if isinstance(reason_labels, Mapping) else None
    if configured is None:
        return list(DEFAULT_LABELS[reason])
    if isinstance(configured, str):
        configured = [configured]
    names = [str(x).strip() for x in configured if str(x).strip()]
    if not names:
        raise ValueError(f"invalidate.reason_labels.{reason} is empty: a close must add at least one label")
    return names


def action_label(reason: str, result: str = CLOSE) -> str:
    if result == FIX:
        return FIX_ACTION
    if result == LANDED:
        return LANDED_ACTION
    return f"Closed as {reason}"


def next_step(reason: str, result: str = CLOSE, number: object = None) -> str:
    if result == FIX:
        return FIX_NEXT.format(number=number or "<N>")
    if result == LANDED:
        return TERMINAL
    return NEXT[reason]
