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

"""Which harness is running, and which plugin versions it has installed.

Both the pre-flight (`cli`) and `upgrade gather` read the installed plugin
map; it lives here so neither has to import the other.
"""

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from .harness import session_detection

# A confirmed session may still have no versioned, machine-readable listing.
HARNESS_LISTINGS = {
    "codex": ["codex", "plugin", "list", "--json"],
    "antigravity": ["agy", "plugin", "list", "--json"],
    "claude": ["claude", "plugin", "list", "--json"],
}


def _parse_listing(text: str, harness: str | None = None) -> dict[str, str] | None:
    """One harness listing, parsed into the shared `{name: version}` map.

    Shared by every harness's listing command: `None` for unknown (the
    output did not parse, or an empty parsed listing leaves the sandbox
    read-denial ambiguity standing), never an empty map.
    """
    try:
        listing = json.loads(text)
    except json.JSONDecodeError:
        return None
    # Codex 0.149.1 separates installed plugins from available catalogue
    # entries. Only the former describe what this session can run.
    if harness == "codex" and isinstance(listing, dict):
        listing = listing.get("installed")
    if not isinstance(listing, list):
        return None
    out: dict[str, str] = {}
    for item in listing:
        if not isinstance(item, dict):
            return None
        version = item.get("version")
        # Antigravity 1.3.6 lists plugins without a manifest version (e.g.
        # Google's own) with no `version` key; they cannot be Magpie's.
        if harness == "antigravity" and "version" not in item:
            continue
        if not isinstance(item.get("name"), str) or not isinstance(version, str):
            return None
        out[item["name"]] = version
    # An empty listing may reflect sandbox read denial.
    return out or None


def read_installed(
    explicit: str | None, env: Mapping[str, str] | None = None
) -> tuple[str | None, dict[str, str] | None]:
    """Return the listing client and installed versions, or (None, None) if unknown.

    Only a confirmed session selects a client-specific command and parser.
    A supplied `--plugin-list` array can stand alone without a client unless
    the session evidence conflicts. Never probe another client's listing.
    """
    detected = session_detection(os.environ if env is None else env, require_session=True)
    harness = detected.name if detected.name in HARNESS_LISTINGS else None
    if explicit is not None:
        text = sys.stdin.read() if explicit == "-" else Path(explicit).read_text(encoding="utf-8")
        if detected.source == "ambiguous":
            return None, None
        parsed = _parse_listing(text, harness)
        return (harness if parsed is not None else None), parsed
    if harness is None:
        return None, None
    try:
        completed = subprocess.run(
            HARNESS_LISTINGS[harness],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except OSError, subprocess.SubprocessError:
        # The listing cannot be produced: the binary is missing from the
        # harness it belongs to, it times out, or the sandbox refuses to
        # execute it.  Unknown — never another harness's answer.
        return None, None
    if completed.returncode != 0:
        return None, None
    parsed = _parse_listing(completed.stdout, harness)
    if parsed is None:
        return None, None
    return harness, parsed
