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

"""The scheduled suggestion to run `repo-hardening-audit`.

The pre-flight suggests the audit, in one line with the GAP count of the
last run, when the project has a `repo_health.hardening` block and either
the check interval has passed or the hardening inputs changed
(`repo_health_state.is_due`).  It never runs the audit: the audit makes API
calls, and the pre-flight of an unrelated skill must stay cheap and local.

Where the configuration comes from:

* The block is looked up in `.apache-magpie-overrides/repo-health-config.md`
  and in the first personal layer's `repo-health-config.md`.  With neither,
  the project has not set up the hardening audit and nothing is suggested.
* `check_interval_days` comes from the committed copy only, as in
  `tools/repo-health-config` (a personal copy may add opt-outs and nothing
  else).  Absent, `null` or not a whole number of days ≥ 0, it is the
  default of 28; `repo-health-config` is what flags an invalid value.

The block is found with a small line reader rather than a YAML parser: the
pre-flight is stdlib only and runs before anything else is known to work.
It follows the same rules as `repo_health_config.yamlish` for the parts it
reads: top-level ```yaml fences outside HTML comments, keys found by
indentation, `#` comments stripped.

`record-suggestion` writes `last_suggested_at`, and the current inputs
fingerprint, once the suggestion was shown, whether or not the user took
it: that restarts the timer, and a change the user was already told about
is not suggested again until the inputs change once more.
"""

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from setup_preflight import repo_health_state as rhs
from setup_preflight.layers import OVERRIDES_DIR, personal_layers

CONFIG_FILE = "repo-health-config.md"
DEFAULT_CHECK_INTERVAL_DAYS = 28
SKILL = "repo-hardening-audit"

#: Why a suggestion is made when the state file cannot be read.
DUE_STATE_UNREADABLE = "state-unreadable"

_FENCE_OPEN = re.compile(r"^(```|~~~)\s*(yaml|yml)\s*$", re.IGNORECASE)
_INTEGER = re.compile(r"^[0-9]+$")


# --- reading the configuration --------------------------------------------------


def _yaml_fences(text: str) -> list[list[str]]:
    """The body lines of every top-level ```yaml fence; HTML-commented ones are skipped."""
    fences: list[list[str]] = []
    lines = text.splitlines()
    in_comment = False
    index = 0
    while index < len(lines):
        line = lines[index]
        if in_comment:
            in_comment = "-->" not in line
            index += 1
            continue
        if "<!--" in line and "-->" not in line.split("<!--", 1)[1]:
            in_comment = True
            index += 1
            continue
        match = _FENCE_OPEN.match(line)
        index += 1
        if not match:
            continue
        marker = match.group(1)
        body: list[str] = []
        while index < len(lines) and lines[index].strip() != marker:
            body.append(lines[index])
            index += 1
        fences.append(body)
        index += 1
    return fences


def _strip_comment(line: str) -> str:
    """`line` without a trailing ` # comment` outside quotes."""
    quote = ""
    for position, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "#" and (position == 0 or line[position - 1].isspace()):
            return line[:position].rstrip()
    return line.rstrip()


def _key_line(line: str, key: str) -> tuple[int, str] | None:
    """`(indent, value text)` when `line` sets `key`, plain or quoted; `None` otherwise."""
    match = re.match(
        rf"^(\s*)(?:{re.escape(key)}|\"{re.escape(key)}\"|'{re.escape(key)}'):(?:\s+(.*))?$", line
    )
    if not match:
        return None
    return len(match.group(1)), (match.group(2) or "").strip()


def _children(lines: list[str], key: str, indent: int) -> list[str] | None:
    """The lines nested under the first `key:` at exactly `indent`; `None` when it is absent."""
    for start, raw in enumerate(lines):
        line = _strip_comment(raw)
        found = _key_line(line, key)
        if found is None or found[0] != indent:
            continue
        body: list[str] = []
        for following in lines[start + 1 :]:
            text = _strip_comment(following)
            if text.strip() and len(text) - len(text.lstrip()) <= indent:
                break
            body.append(text)
        return body
    return None


def _child_indent(lines: list[str]) -> int | None:
    """The indentation of the first non-blank line, the level of the direct children."""
    for line in lines:
        if line.strip():
            return len(line) - len(line.lstrip())
    return None


def hardening_block(text: str) -> list[str] | None:
    """The lines under `repo_health:` → `hardening:` in the markdown `text`; `None` without one."""
    for fence in _yaml_fences(text):
        family = _children(fence, "repo_health", 0)
        if family is None:
            continue
        indent = _child_indent(family)
        if indent is None:
            continue
        block = _children(family, "hardening", indent)
        if block is not None:
            return block
    return None


def _interval_from(block: list[str]) -> int:
    """`check_interval_days` among the direct children of the block, or the default."""
    indent = _child_indent(block)
    if indent is None:
        return DEFAULT_CHECK_INTERVAL_DAYS
    for line in block:
        found = _key_line(line, "check_interval_days")
        if found is None or found[0] != indent:
            continue
        value = found[1]
        return int(value) if _INTEGER.match(value) else DEFAULT_CHECK_INTERVAL_DAYS
    return DEFAULT_CHECK_INTERVAL_DAYS


def _read(path: Path) -> list[str] | None:
    try:
        return hardening_block(path.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError:
        return None


def interval_days(root: Path) -> int | None:
    """The check interval in days; `None` when the project has no `repo_health.hardening` block.

    `0` turns the timed suggestion off; a change of the inputs is still
    suggested.
    """
    committed = _read(Path(root) / OVERRIDES_DIR / CONFIG_FILE)
    if committed is not None:
        return _interval_from(committed)
    for layer in personal_layers(Path(root)):
        candidate = layer / CONFIG_FILE
        if candidate.is_file():
            return DEFAULT_CHECK_INTERVAL_DAYS if _read(candidate) is not None else None
    return None


# --- the suggestion -------------------------------------------------------------


def gap_count(state: rhs.State) -> int | None:
    """How many measures the last check left as GAP; `None` when no check was recorded."""
    block = state.get("hardening", {})
    if not isinstance(block, dict) or "last_checked_at" not in block:
        return None
    results = block.get("results", {})
    return sum(1 for result in results.values() if result == "GAP") if isinstance(results, dict) else 0


def due(root: Path, now: datetime | None = None) -> dict[str, object] | None:
    """The facts of a due suggestion, or `None` when there is nothing to suggest.

    Reads local files only: the configuration, the state and the inputs the
    fingerprint covers.
    """
    interval = interval_days(root)
    if interval is None:
        return None
    try:
        state = rhs.load(Path(root))
    except rhs.StateError as exc:
        return {"skill": SKILL, "reason": DUE_STATE_UNREADABLE, "error": str(exc), "interval_days": interval}
    moment = now or datetime.now(UTC)
    is_due, reason = rhs.is_due(state, interval, rhs.inputs_fingerprint(Path(root)), moment)
    if not is_due:
        return None
    block = state.get("hardening", {})
    return {
        "skill": SKILL,
        "reason": reason,
        "interval_days": interval,
        "gap_count": gap_count(state),
        "last_checked_at": block.get("last_checked_at") if isinstance(block, dict) else None,
    }


def record_suggestion(root: Path, now: datetime | None = None) -> Path:
    """Record that the suggestion was shown: `last_suggested_at` and the current inputs fingerprint."""
    root = Path(root)
    state = rhs.load(root)
    updated = rhs.record_suggestion(state, now or datetime.now(UTC), rhs.inputs_fingerprint(root))
    return rhs.save(root, updated)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="setup_preflight.repo_hardening", description=__doc__.split("\n")[0]
    )
    parser.add_argument("action", choices=["due", "record-suggestion"])
    parser.add_argument("--project-root", default=".", type=Path)
    args = parser.parse_args(argv)
    root: Path = args.project_root
    if args.action == "due":
        print(json.dumps({"due": due(root)}, indent=2, sort_keys=True))
        return 0
    try:
        path = record_suggestion(root)
    except rhs.StateError as exc:
        print(f"setup_preflight.repo_hardening: {exc}; the file was left as it is")
        return 1
    print(json.dumps({"recorded": str(path)}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
