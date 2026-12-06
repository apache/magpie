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
"""Was the affected code ever in a final release? The release check, as a pure decision.

The agent lists the release tags (a vetted `tags` or `release-list` read) and
checks each one in the local `<upstream>` clone: `git cat-file -e <tag>:<path>`
for each affected path, `git merge-base --is-ancestor <commit> <tag>` for the
introducing commit. It writes what it found as evidence; this module only
decides. Code that never shipped is hardening to fix before the first release
that would contain it, not a CVE, so the verdict feeds triage (Step 3),
scan bucketing (Step C) and the CVE allocation gate (Step 1).

Only `never-released` changes a class, and only on complete evidence: every
final release checked, and none holding the path or the commit. A missing or
`null` check, or no final release at all, is `unknown`: a project that has not
released yet cannot be told apart from a listing that failed.
"""

import re
from collections.abc import Mapping
from typing import Any

#: Final releases only: `1.2`, `1.2.3`, `v1.2.3`. Release candidates and other
#: pre-release tags (`1.2.3rc1`, `v1.2.3-beta`) do not match, so they never count.
DEFAULT_PATTERN = r"^v?\d+(\.\d+){1,2}$"
NEVER = "never-released"
RELEASED = "released"
UNKNOWN = "unknown"
VERDICTS = (NEVER, RELEASED, UNKNOWN)

RATIONALE = {
    NEVER: (
        "The affected code is in no final release: it never shipped, so this is hardening "
        "to fix before the first release that would contain it, not a CVE."
    ),
    RELEASED: "The affected code is in at least one final release: the release check does not rule out a CVE.",
}
UNKNOWN_RATIONALE = {
    "no-releases": (
        "No tag matched the final-release pattern: a project with no release yet cannot be told apart "
        "from a failed listing, so the release check was not done."
    ),
    "nothing-to-check": (
        "No affected path or introducing commit was named, so the release check was not done."
    ),
    "incomplete": (
        "Not every final release could be checked for the affected code, so the release check was not done."
    ),
    "capped": (
        "The release list may have been cut off at its limit, so an older release can be missing "
        "from it; the release check was not done."
    ),
}
_KEYS = ("path_present", "commit_contained")


def _tag(value: Any) -> str:
    text = value.get("tag") if isinstance(value, Mapping) else value
    text = str(text or "").strip()
    return text.removeprefix("refs/tags/")


def _strings(data: Mapping[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    return [str(v).strip() for v in value if str(v).strip()]


def _refused(why: str) -> dict[str, Any]:
    return {"ok": False, "refused": why}


def decide(data: Mapping[str, Any]) -> dict[str, Any]:
    """The verdict on `{releases, release_tag_pattern, evidence, affected_paths, introducing_commit}`."""
    raw = data.get("releases")
    if not isinstance(raw, list):
        return _refused("releases must be a list of release tags (an empty list when none were found)")
    pattern_text = str(data.get("release_tag_pattern") or DEFAULT_PATTERN)
    try:
        pattern = re.compile(pattern_text)
    except re.error as exc:
        return _refused(f"release_tag_pattern {pattern_text!r} is not a valid regular expression: {exc}")
    try:
        paths = _strings(data, "affected_paths")
    except ValueError as exc:
        return _refused(str(exc))
    capped = data.get("releases_capped", False)
    if not isinstance(capped, bool):
        return _refused("releases_capped must be true or false")
    commit = str(data.get("introducing_commit") or "").strip()
    applies = {"path_present": bool(paths), "commit_contained": bool(commit)}

    tags: list[str] = []
    for item in raw:
        tag = _tag(item)
        if tag and tag not in tags:
            tags.append(tag)
    releases = [t for t in tags if pattern.search(t)]
    ignored = [t for t in tags if t not in releases]

    evidence: dict[str, dict[str, bool | None]] = {}
    for entry in data.get("evidence") or []:
        if not isinstance(entry, Mapping) or not _tag(entry):
            return _refused("every evidence entry is an object with a tag")
        tag = _tag(entry)
        if tag in evidence:
            return _refused(f"more than one evidence entry for {tag!r}")
        checks: dict[str, bool | None] = {}
        for key in _KEYS:
            value = entry.get(key)
            if value is not None and not isinstance(value, bool):
                return _refused(f"{tag}: {key} must be true, false or null")
            if value is not None and not applies[key]:
                need = "affected_paths" if key == "path_present" else "introducing_commit"
                return _refused(f"{tag}: {key} is set but no {need} was given")
            checks[key] = value
        evidence[tag] = checks

    def found(tag: str) -> list[bool | None]:
        checks = evidence.get(tag, {})
        return [checks.get(key) for key in _KEYS if applies[key]]

    affected = [t for t in releases if True in found(t)]
    checked = [t for t in releases if found(t) and None not in found(t)]
    unchecked = [t for t in releases if t not in checked and t not in affected]

    def out(verdict: str, rationale: str) -> dict[str, Any]:
        return {
            "verdict": verdict,
            "affected_releases": affected,
            "checked_releases": checked,
            "unchecked_releases": unchecked,
            "ignored_tags": ignored,
            "release_tag_pattern": pattern_text,
            "rationale": rationale,
        }

    if affected:
        return out(RELEASED, RATIONALE[RELEASED])
    if not releases:
        return out(UNKNOWN, UNKNOWN_RATIONALE["no-releases"])
    if not any(applies.values()):
        return out(UNKNOWN, UNKNOWN_RATIONALE["nothing-to-check"])
    if unchecked:
        return out(UNKNOWN, UNKNOWN_RATIONALE["incomplete"])
    if capped:
        return out(UNKNOWN, UNKNOWN_RATIONALE["capped"])
    return out(NEVER, RATIONALE[NEVER])


def verdict_of(value: Any) -> dict[str, Any] | None:
    """A `decide` output passed on to another command, checked; `None` when absent.

    Raises `ValueError` for anything that is not a verdict object, so a
    hand-written `"released": "no"` is refused instead of read as absent.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping) or value.get("verdict") not in VERDICTS:
        raise ValueError(
            f"released must be the issue-triage released output, with a verdict of {', '.join(VERDICTS)}"
        )
    return dict(value)
