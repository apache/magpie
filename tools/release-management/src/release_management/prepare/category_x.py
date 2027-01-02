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
"""Scan manifest and lock files for Category-X dependency identifiers.

Usage::

    release-management prepare category-x --deny <identifier> [--deny ...] <file> [<file> ...]

Each ``<file>`` is a local copy of a ``version_manifest_files`` entry or a
configured dependency-lock file; pass it as ``<repo-path>=<local-copy>`` to
report the repository path. A ``<word>`` part of the local copy is any name
within that path segment, and every match is scanned. An identifier matches as a whole token,
case-insensitively, treating ``-``, ``_`` and ``.`` as equivalent (package
names are normalised that way). A Maven-style ``group:artifact`` identifier
also matches its bare ``artifact`` part, since Python and other manifests
name only the artifact.

Prints the Step 2b hard-stop JSON when anything matches, otherwise
``{"category_x_hit": false, ...}``. Exit 0 on success, 2 on bad input
(formerly a script beside the skill; now a `release-management prepare` command).
"""

import re
from pathlib import Path
from typing import Any

HANDOFF = "Category-X dependency found. Remove before preparing the release."
SEPARATORS = r"[-_.]"
TOKEN_CHARS = r"A-Za-z0-9_.\-"


def pattern_for(term: str) -> re.Pattern[str]:
    pieces = re.split(SEPARATORS, term)
    body = SEPARATORS.join(re.escape(p) for p in pieces)
    # A full coordinate can be followed by :version or :type:version.
    suffix_chars = r"A-Za-z0-9_\-" if ":" in term else r"A-Za-z0-9_\-:"
    return re.compile(rf"(?<![{TOKEN_CHARS}:/]){body}(?![{suffix_chars}]|\.[A-Za-z0-9])", re.IGNORECASE)


def terms(identifier: str) -> list[str]:
    found = [identifier]
    if ":" in identifier:
        artifact = identifier.split(":")[1]
        if artifact and artifact not in found:
            found.append(artifact)
    return found


def scan(deny: list[str], files: list[tuple[str, str]]) -> dict[str, Any]:
    violations: list[dict[str, str]] = []
    lines_hit: list[dict[str, Any]] = []
    for identifier in deny:
        patterns = [pattern_for(t) for t in terms(identifier)]
        for shown, local in files:
            lines = Path(local).read_text(encoding="utf-8", errors="replace").splitlines()
            for number, line in enumerate(lines, start=1):
                if any(p.search(line) for p in patterns):
                    violations.append({"identifier": identifier, "found_in": shown})
                    lines_hit.append({"identifier": identifier, "found_in": shown, "line": number})
                    break
    if violations:
        return {
            "category_x_hit": True,
            "category_x_violations": violations,
            "handoff_reason": HANDOFF,
            "first_match_lines": lines_hit,
        }
    return {"category_x_hit": False, "category_x_violations": [], "files_scanned": [s for s, _ in files]}
