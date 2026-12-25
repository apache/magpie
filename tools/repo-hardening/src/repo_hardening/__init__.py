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

"""Repository-hardening catalogue: the measures as data, and their validator.

The catalogue (``catalogue.toml`` next to this module) holds one entry per
measure of the repository-hardening design.  :func:`load_catalogue` reads it,
:func:`validate` checks it, and :func:`main` is the
``repo-hardening-catalogue-validate`` command.  Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override

CATALOGUE_PATH = Path(__file__).with_name("catalogue.toml")

CATEGORIES = ("BR", "WF", "SC", "CL", "DP", "RL", "CC", "MN", "ASF")
ID_RE = re.compile(r"^H-(BR|WF|SC|CL|DP|RL|CC|MN|ASF)-\d{2}$")

CHECK_KINDS = frozenset({"R", "A", "E"})
APPLIES_TO = frozenset({"all", "asf"})
ROUTE_KEYS = ("asf", "self-admin", "delegated")

# The priority levels, most important first: priority N is LEVELS[N - 1].
# Each name says who should handle the level; docs/repo-health/hardening-levels.md
# explains them for maintainers.
LEVELS = ("critical", "essential", "standard", "advanced", "exemplary")
LEVEL_MEANING = {
    "critical": "every repository, now",
    "essential": "every project, before its next release",
    "standard": "every active project",
    "advanced": "projects that publish from CI or run their own cloud or runners",
    "exemplary": "nice to have",
}
# Optional catalogue fields, both read under the asf profile only:
# ``asf_priority`` replaces ``priority`` where ASF-wide rules change what the
# measure is worth, and ``ctr_priority`` replaces both when the project works
# commit-then-review.
OPTIONAL_FIELDS = ("asf_priority", "ctr_priority")


def level_name(priority: int) -> str:
    """The name of priority *priority* (1 to 5)."""
    return LEVELS[priority - 1]


def parse_level(value: object) -> int | None:
    """A priority from 1 to 5, given as that number or as a level name; ``None`` when it is neither."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= len(LEVELS) else None
    if isinstance(value, str) and value.strip().lower() in LEVELS:
        return LEVELS.index(value.strip().lower()) + 1
    return None


# zizmor audits the catalogue may name.  Adding an audit to an entry means
# adding it here in the same change, so a typo cannot slip through.
ZIZMOR_AUDITS = frozenset(
    {
        "adhoc-packages",
        "artipacked",
        "cache-poisoning",
        "dangerous-triggers",
        "dependabot-cooldown",
        "dependabot-execution",
        "excessive-permissions",
        "impostor-commit",
        "template-injection",
        "unpinned-images",
        "unpinned-uses",
    }
)

REQUIRED_FIELDS = (
    "id",
    "category",
    "title",
    "check_kind",
    "needs_admin",
    "applies_to",
    "priority",
    "detect",
    "zizmor_audits",
    "routes",
    "origin",
)

# Wording that only belongs to ASF repositories.  Entries that apply to every
# repository may use it only in ``routes.asf``.  "Apache" is matched as the
# capitalised proper noun, so a lowercase ``apache/<repo>`` issue reference
# in ``origin`` is allowed.
ASF_WORDING: tuple[tuple[str, re.Pattern[str]], ...] = (
    (".asf.yaml", re.compile(r"asf\.yaml", re.IGNORECASE)),
    ("INFRA", re.compile(r"\bINFRA\b")),
    ("ATR", re.compile(r"\bATR\b")),
    ("Boxer", re.compile(r"\bBoxer\b", re.IGNORECASE)),
    ("Apache", re.compile(r"\bApache\b")),
    ("ASF", re.compile(r"\bASF\b")),
    ("apache.org", re.compile(r"apache\.org", re.IGNORECASE)),
    ("commits@", re.compile(r"\bcommits@", re.IGNORECASE)),
    ("private@", re.compile(r"\bprivate@", re.IGNORECASE)),
)


@dataclass(frozen=True)
class Problem:
    """One rule the catalogue breaks."""

    measure: str
    message: str

    @override
    def __str__(self) -> str:
        return f"{self.measure}: {self.message}"


def load_catalogue(path: Path = CATALOGUE_PATH) -> dict[str, Any]:
    """Parse a catalogue file and return the raw TOML document."""
    with path.open("rb") as fh:
        return tomllib.load(fh)


def measures(path: Path = CATALOGUE_PATH) -> list[dict[str, Any]]:
    """Return the measures of a catalogue file, in file order."""
    return list(load_catalogue(path).get("measure", []))


def _is_str_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _check_fields(label: str, entry: dict[str, Any]) -> list[Problem]:
    problems = [Problem(label, f"missing required field '{f}'") for f in REQUIRED_FIELDS if f not in entry]
    known = set(REQUIRED_FIELDS) | set(OPTIONAL_FIELDS) | {"confirmable"}
    problems += [Problem(label, f"unknown field '{f}'") for f in sorted(set(entry) - known)]
    for field in ("id", "category", "title", "detect", "origin", "applies_to"):
        if field in entry and (not isinstance(entry[field], str) or not entry[field].strip()):
            problems.append(Problem(label, f"'{field}' must be a non-empty string"))
    if "needs_admin" in entry and not isinstance(entry["needs_admin"], bool):
        problems.append(Problem(label, "'needs_admin' must be true or false"))
    if "confirmable" in entry:
        if not isinstance(entry["confirmable"], bool):
            problems.append(Problem(label, "'confirmable' must be true or false"))
        elif entry["confirmable"]:
            kinds = entry.get("check_kind")
            if not _is_str_list(kinds) or not kinds or kinds[0] != "E":
                problems.append(
                    Problem(label, "'confirmable' fits only a measure whose first check_kind is E")
                )
    return problems


def _check_values(label: str, entry: dict[str, Any]) -> list[Problem]:
    problems: list[Problem] = []
    kinds = entry.get("check_kind")
    if kinds is not None:
        if not _is_str_list(kinds) or not kinds:
            problems.append(Problem(label, "'check_kind' must be a non-empty list of R, A or E"))
        else:
            problems += [Problem(label, f"unknown check_kind '{k}'") for k in kinds if k not in CHECK_KINDS]
            if len(set(kinds)) != len(kinds):
                problems.append(Problem(label, "'check_kind' repeats a value"))
    applies = entry.get("applies_to")
    if isinstance(applies, str) and applies not in APPLIES_TO:
        problems.append(Problem(label, f"unknown applies_to '{applies}' (expected all or asf)"))
    for field in ("priority", *OPTIONAL_FIELDS):
        if field not in entry:
            continue
        value = entry[field]
        if isinstance(value, bool) or not isinstance(value, int) or parse_level(value) is None:
            problems.append(
                Problem(
                    label,
                    f"'{field}' must be a whole number from 1 (critical) to 5 (exemplary), got {value!r}",
                )
            )
    if "ctr_priority" in entry and entry.get("category") != "BR":
        problems.append(Problem(label, "'ctr_priority' only fits a branch measure (H-BR-*)"))
    audits = entry.get("zizmor_audits")
    if audits is not None:
        if not _is_str_list(audits):
            problems.append(Problem(label, "'zizmor_audits' must be a list of audit names"))
        else:
            problems += [
                Problem(label, f"unknown zizmor audit '{a}'") for a in audits if a not in ZIZMOR_AUDITS
            ]
    return problems


def _check_id(label: str, entry: dict[str, Any]) -> list[Problem]:
    ident = entry.get("id")
    if not isinstance(ident, str):
        return []
    match = ID_RE.match(ident)
    if not match:
        return [Problem(label, f"id '{ident}' does not match {ID_RE.pattern}")]
    problems: list[Problem] = []
    prefix = match.group(1)
    category = entry.get("category")
    if isinstance(category, str) and category != prefix:
        problems.append(Problem(label, f"category '{category}' does not match the id prefix '{prefix}'"))
    applies = entry.get("applies_to")
    if prefix == "ASF" and applies == "all":
        problems.append(Problem(label, "H-ASF-* measures must have applies_to = asf"))
    if prefix != "ASF" and applies == "asf":
        problems.append(Problem(label, "only H-ASF-* measures may have applies_to = asf"))
    return problems


def _check_routes(label: str, entry: dict[str, Any]) -> list[Problem]:
    routes = entry.get("routes")
    if routes is None:
        return []
    if not isinstance(routes, dict):
        return [Problem(label, "'routes' must be a table")]
    problems = [Problem(label, f"unknown route '{k}'") for k in sorted(set(routes) - set(ROUTE_KEYS))]
    wanted = ROUTE_KEYS if entry.get("applies_to") != "asf" else ("asf",)
    for key in wanted:
        value = routes.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.append(Problem(label, f"missing route '{key}'"))
    if entry.get("applies_to") == "asf":
        problems += [
            Problem(label, f"route '{k}' is not used by an asf-only measure")
            for k in ROUTE_KEYS[1:]
            if k in routes
        ]
    return problems


def _asf_wording(entry: dict[str, Any]) -> list[tuple[str, str]]:
    """Return (field, term) pairs where ASF wording appears outside routes.asf."""
    texts: list[tuple[str, str]] = [
        (f, entry[f]) for f in ("title", "detect", "origin") if isinstance(entry.get(f), str)
    ]
    routes = entry.get("routes")
    if isinstance(routes, dict):
        texts += [(f"routes.{k}", v) for k, v in routes.items() if k != "asf" and isinstance(v, str)]
    hits: list[tuple[str, str]] = []
    for field, text in texts:
        hits += [(field, term) for term, pattern in ASF_WORDING if pattern.search(text)]
    return hits


def _check_wording(label: str, entry: dict[str, Any]) -> list[Problem]:
    if entry.get("applies_to") != "all":
        return []
    return [
        Problem(label, f"ASF wording '{term}' in '{field}' of a measure that applies to all repositories")
        for field, term in _asf_wording(entry)
    ]


# The optional "Why it matters" section of a measure page, which the hardening
# guide shows at three depths: its four parts, in this order, each a paragraph
# opening with its bold label and a whole sentence on the same line (the guide
# shows that first sentence alone at the shorter depths).
WHY_HEADING = "## Why it matters"
WHY_LABELS = ("What it is.", "What it protects.", "If you skip it.", "Before you turn it on.")
_LABEL_RE = re.compile(r"^\*\*([^*]+)\*\*(.*)$")
_SENTENCE_END_RE = re.compile(r"[.!?][)\"'`*_]*$")
_COMMENT_OPEN = "<!--"
_COMMENT_CLOSE = "-->"


def _why_paragraphs(text: str) -> list[list[str]] | None:
    """The paragraphs of the page's "Why it matters" section; ``None`` when there is none.

    HTML comments (such as the ``<!-- asf-only -->`` markers), on one line or several, are left out,
    and a fenced code block, blank lines included, stays inside the paragraph it opens in.
    """
    lines = [line.strip() for line in text.splitlines()]
    if WHY_HEADING not in lines:
        return None
    paragraphs: list[list[str]] = []
    current: list[str] = []
    in_fence = False
    in_comment = False
    for line in lines[lines.index(WHY_HEADING) + 1 :]:
        if in_comment:
            # Inside an HTML comment that opened on an earlier line: skip up to its close.
            in_comment = _COMMENT_CLOSE not in line
            continue
        if line.startswith(("```", "~~~")):
            in_fence = not in_fence
            current.append(line)
            continue
        if in_fence:
            # A '#' line in a code block is not a heading; the block belongs to the paragraph it is in.
            current.append(line)
            continue
        if line.startswith("#"):
            break
        if line.startswith(_COMMENT_OPEN):
            # A comment line, such as an asf-only marker; one that does not close here runs on.
            in_comment = _COMMENT_CLOSE not in line[len(_COMMENT_OPEN) :]
            continue
        if line:
            current.append(line)
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def _check_why_section(label: str, page: Path) -> list[Problem]:
    paragraphs = _why_paragraphs(page.read_text(encoding="utf-8"))
    if paragraphs is None:
        return []
    found: list[tuple[str, str]] = []
    for index, paragraph in enumerate(paragraphs):
        match = _LABEL_RE.match(paragraph[0])
        if match:
            found.append((match.group(1), match.group(2).strip()))
        elif index == 0:
            found.append(("(text before the first part)", ""))
    expected = ", ".join(f"**{part}**" for part in WHY_LABELS)
    if [part for part, _ in found] != list(WHY_LABELS):
        got = ", ".join(f"**{part}**" for part, _ in found) or "none"
        return [
            Problem(
                label,
                f"{page}: '{WHY_HEADING}' must hold exactly the parts {expected}, in that order; found {got}",
            )
        ]
    return [
        Problem(
            label,
            f"{page}: in '{WHY_HEADING}', **{part}** must open with a whole sentence on its own line",
        )
        for part, rest in found
        if not rest or not _SENTENCE_END_RE.search(rest)
    ]


def validate_document(doc: dict[str, Any], pages_dir: Path | None = None) -> list[Problem]:
    """Validate a parsed catalogue; return every problem found, empty when valid.

    With *pages_dir*, also require ``<pages_dir>/<ID>.md`` for every measure,
    and check the format of each page's ``## Why it matters`` section where it has one.
    """
    problems: list[Problem] = []
    if doc.get("version") != 1:
        problems.append(Problem("catalogue", "'version' must be 1"))
    entries = doc.get("measure")
    if not isinstance(entries, list) or not entries:
        problems.append(Problem("catalogue", "no [[measure]] entries"))
        return problems
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        ident = entry.get("id") if isinstance(entry, dict) else None
        label = ident if isinstance(ident, str) and ident else f"measure #{index}"
        if not isinstance(entry, dict):
            problems.append(Problem(label, "entry must be a table"))
            continue
        if isinstance(ident, str):
            if ident in seen:
                problems.append(Problem(label, "duplicate id"))
            seen.add(ident)
        for check in (_check_fields, _check_id, _check_values, _check_routes, _check_wording):
            problems += check(label, entry)
        if pages_dir is not None and isinstance(ident, str):
            page = pages_dir / f"{ident}.md"
            if page.is_file():
                problems += _check_why_section(label, page)
            else:
                problems.append(Problem(label, f"missing page {page}"))
    return problems


def validate(path: Path = CATALOGUE_PATH, pages_dir: Path | None = None) -> list[Problem]:
    """Validate a catalogue file; return every problem found, empty when valid."""
    try:
        doc = load_catalogue(path)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [Problem(str(path), f"cannot read catalogue: {exc}")]
    return validate_document(doc, pages_dir)


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-catalogue-validate``."""
    parser = argparse.ArgumentParser(description="Validate the repository-hardening catalogue.")
    parser.add_argument(
        "catalogue",
        nargs="?",
        type=Path,
        default=CATALOGUE_PATH,
        help="catalogue file (default: the catalogue shipped with this package)",
    )
    parser.add_argument(
        "--pages-dir",
        type=Path,
        default=None,
        help="also require a page <ID>.md in this directory for every measure (off by default)",
    )
    args = parser.parse_args(argv)
    problems = validate(args.catalogue, args.pages_dir)
    if not problems:
        print(f"repo-hardening-catalogue-validate: OK ({args.catalogue})")
        return 0
    for problem in problems:
        print(problem, file=sys.stderr)
    print(
        f"repo-hardening-catalogue-validate: {len(problems)} problem(s) in {args.catalogue}", file=sys.stderr
    )
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
