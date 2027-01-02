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
"""Apply the archive retention rule to a distribution listing.

Inputs:

- ``--listing``: a text file, one entry per line, as the backend lists it
  (``svn list`` directory names with or without the trailing ``/``, release
  tags, key prefixes). Entries that do not start with a digit (``KEYS``,
  ``README.html``, sub-directories) are reported as ``non_version_entries``.
- ``--trains``: a JSON list of the *supported* trains from
  ``release-trains.md``, each ``{"label": "2.x", "pattern": "2.x"}`` and an
  optional ``"keep": N`` (default 1). A strict pattern is a dotted numeric
  prefix ending in ``.x`` (``2.x``, ``2.11.x``). Any other pattern is loose:
  pass ``"versions": [...]`` for it instead, or its candidates come back
  ``unmapped`` for the model to place. A version listed under the
  ``"versions"`` of several trains is ``unmapped`` too.

Rule: per train, the newest ``keep`` versions stay and every earlier version
is past retention. ``keep`` below 1 would archive the latest release of a
supported train: that is a ``retention-rule-error`` — ``past_retention`` is
emptied and nothing may be archived. Versions mapped to no train are orphans
and are never archived. All lists are in ascending version order.
The leading ``YYYY-MM-DD`` shape is the release part for date versions, which
need explicit train membership via ``versions``. When a train has both date and
dotted final releases, they are ``unmapped``: nothing orders one against the
other.

Moved from ``archive-sweep/scripts/retention.py``; it now runs as
``release-management archive-sweep retention``.
"""

import re
from typing import Any

VERSION_RE = re.compile(r"^v?(\d{4}-\d{2}-\d{2}(?!\d)|\d+(?:\.\d+)*)(.*)$")
STRICT_PATTERN_RE = re.compile(r"^(\d+(?:\.\d+)*)\.x$")
INCUBATING_RE = re.compile(r"-incubating(?=$|[.-])", re.IGNORECASE)


class InputError(Exception):
    pass


def version_key(version: str) -> tuple[Any, ...]:
    match = VERSION_RE.match(version)
    if not match:
        raise InputError(f"not a version: {version!r}")
    release = [int(p) for p in re.split(r"[.-]", match.group(1))]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    # An ASF podling's `-incubating` is a release qualifier, not a pre-release marker:
    # `1.3.0-incubating` is final, `1.3.0-rc1-incubating` / `1.3.0-incubating-rc1` are not.
    suffix = INCUBATING_RE.sub("", match.group(2), count=1)
    post = re.fullmatch(r"[.-]?post(\d+)", suffix)
    if not suffix:
        tail: tuple[Any, ...] = (1, 0, "")
    elif post:
        tail = (2, int(post.group(1)), "")
    else:  # pre-release (rc, beta, -M1, ...) sorts before the final release
        parts = re.findall(r"\d+|[A-Za-z]+", suffix)
        tail = (0, 0, tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in parts))
    return (tuple(release), tail)


def is_prerelease(version: str) -> bool:
    return version_key(version)[1][0] == 0


def is_date_version(version: str) -> bool:
    match = VERSION_RE.match(version)
    return bool(match and "-" in match.group(1))


def release_parts(version: str) -> list[int]:
    """Numeric parts eligible for strict dotted train matching."""
    match = VERSION_RE.match(version)
    assert match
    return [] if is_date_version(version) else [int(p) for p in match.group(1).split(".")]


def parse_listing(text: str, prefix: str = "", suffix: str = "") -> tuple[list[str], list[str]]:
    """The versions in a listing, and every other entry.

    `prefix` / `suffix` are the literal text around `<version>` in the entry
    name (`v<version>`): an entry carrying both yields the version between
    them, an entry without them is not a version entry.
    """
    versions: list[str] = []
    other: list[str] = []
    for raw in text.splitlines():
        entry = raw.strip().rstrip("/")
        if not entry:
            continue
        inner = entry
        if len(entry) > len(prefix) + len(suffix) and entry.startswith(prefix) and entry.endswith(suffix):
            inner = entry[len(prefix) : len(entry) - len(suffix)]
        elif prefix or suffix:
            inner = ""
        if inner and VERSION_RE.match(inner):
            versions.append(inner)
        else:
            other.append(entry)
    return versions, other


def sweep(listing: list[str], trains: list[dict[str, Any]]) -> dict[str, Any]:
    found = sorted(set(listing), key=version_key)
    members: dict[str, list[str]] = {}
    keeps: dict[str, int] = {}
    strict: list[tuple[str, list[int]]] = []
    explicit: dict[str, list[str]] = {}
    loose: list[str] = []
    for train in trains:
        label = train.get("label")
        if not label:
            raise InputError("every train needs a 'label'")
        if label in members:
            raise InputError(f"duplicate train label {label!r}")
        members[label] = []
        keep = train.get("keep", 1)
        if not isinstance(keep, int) or isinstance(keep, bool):
            raise InputError(f"train {label!r}: 'keep' must be an integer")
        keeps[label] = keep
        if "versions" in train:
            for v in train["versions"]:
                labels = explicit.setdefault(str(v).strip().rstrip("/"), [])
                if label not in labels:
                    labels.append(label)
            continue
        match = STRICT_PATTERN_RE.match(str(train.get("pattern", "")).strip())
        if match:
            strict.append((label, [int(p) for p in match.group(1).split(".")]))
        else:
            loose.append(label)

    orphans, unmapped = [], []
    for version in found:
        if version in explicit:
            labels = explicit[version]
            if len(labels) == 1:
                members[labels[0]].append(version)
            else:
                unmapped.append(
                    {
                        "version": version,
                        "reason": f'listed under "versions" of several trains: {", ".join(labels)}; '
                        'keep it in one train\'s "versions" only',
                    }
                )
            continue
        parts = release_parts(version)
        hits = [label for label, prefix in strict if parts[: len(prefix)] == prefix]
        if len(hits) == 1:
            members[hits[0]].append(version)
        elif len(hits) > 1:
            unmapped.append({"version": version, "reason": f"matches several trains: {', '.join(hits)}"})
        elif loose:
            unmapped.append(
                {"version": version, "reason": f"may belong to loose train(s): {', '.join(loose)}"}
            )
        else:
            orphans.append(version)

    # A pre-release in the release area must never count as a train's latest release:
    # it would keep the RC and propose archiving the real latest release.
    prereleases: list[str] = []
    for label in members:
        finals = [v for v in members[label] if not is_prerelease(v)]
        prereleases += [v for v in members[label] if is_prerelease(v)]
        if len({is_date_version(v) for v in finals}) > 1:
            # No order between the two: the newest release cannot be told by version.
            unmapped += [
                {
                    "version": v,
                    "reason": f"train {label!r} mixes date and dotted versions; list them in separate trains",
                }
                for v in finals
            ]
            finals = []
        members[label] = finals
    prereleases.sort(key=version_key)
    unmapped.sort(key=lambda entry: version_key(entry["version"]))
    latest = {label: vs[-1] for label, vs in members.items() if vs}
    rule_errors = [
        f"train {label!r} keeps {keeps[label]} version(s); the latest of every supported train must stay"
        for label in members
        if keeps[label] < 1 and members[label]
    ]
    past: list[str] = []
    if not rule_errors:
        for label, vs in members.items():
            past.extend(vs[: max(len(vs) - keeps[label], 0)])
    past.sort(key=version_key)

    reasons = []
    if rule_errors:
        reasons += [f"retention-rule-error: {e}" for e in rule_errors]
    reasons += [
        f"{v} is not listed in release-trains.md and is an orphan; no archival command will be "
        "proposed for it — the RM must decide whether to archive, keep, or reconcile it into a known train"
        for v in orphans
    ]
    reasons += [
        f"{v} is a pre-release in the release area; it is not counted for retention and no archival "
        "command will be proposed for it — the RM must decide whether it belongs there"
        for v in prereleases
    ]
    return {
        "releases_found": found,
        "past_retention": [] if rule_errors else past,
        "orphans": orphans,
        "prereleases": prereleases,
        "unmapped": unmapped,
        "latest_of_each_line": latest,
        "trains_without_releases": [label for label, vs in members.items() if not vs],
        "mapping_complete": not unmapped,
        "retention_rule_error": bool(rule_errors),
        "handoff_required": bool(rule_errors or orphans or prereleases),
        "handoff_reasons": reasons,
    }
