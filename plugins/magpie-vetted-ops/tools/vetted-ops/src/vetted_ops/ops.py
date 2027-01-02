#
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
"""
The fixed operation catalogue.

Every operation is a *closed* shape: a name, a list of typed parameters, and a
builder that returns an **argv list**. No operation accepts pass-through
arguments, and no builder ever produces a shell string — the argv list is handed
to ``subprocess.run`` without a shell, so no amount of hostile content in a
parameter can become a command.

Adding an operation here is the only way to widen the surface, and doing so is a
reviewed code change rather than a runtime decision.
"""

import contextlib
import fnmatch
import json
import os
import re
import stat as stat_mod
import subprocess
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

from . import cve_tool, procedures
from .procedures import Plan
from .safe_read import TamperedPath, read_regular_file, symlink_free
from .wiki_plan import REPORT_NAME, WikiPlan, is_plan_name

# --------------------------------------------------------------------------
# Parameter types
# --------------------------------------------------------------------------

#: Issue / PR numbers, and database ids (runs, comments); see `procedures`.
_NUMBER = procedures.NUMBER
_DATABASE_ID = procedures.DATABASE_ID

#: A git ref or tag name. Deliberately narrow: no whitespace, no shell
#: metacharacters, no leading dash.
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,200}$")

#: A repo-relative path used for content probes: `/`-separated segments of
#: `[A-Za-z0-9._-]`. A segment may start with a dot (`.github`, `.asf.yaml`);
#: `repo_path` refuses an empty segment and one made only of dots (`.`, `..`),
#: so the path is never absolute and never walks out of the repository.
_REPO_PATH = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]{0,300}$")
_DOTS_ONLY = re.compile(r"\.+")

#: A GitHub login.
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")

#: A GitHub team *slug*, without its organisation. The org half is never a
#: parameter — it is read from the policy-pinned upstream repo — so a team
#: search cannot be aimed at another organisation.
_TEAM = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})$")

#: A GHSA identifier.
_GHSA = re.compile(r"^GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}$")

#: A ProjectV2 node id, as returned by the GraphQL API.
_NODE_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")

#: A named GraphQL query. Narrow by construction: the name is only ever used to
#: look up a file that ships *inside this package*, so it can address nothing
#: else even before the containment check below.
_QUERY_NAME = re.compile(r"^[a-z][a-z0-9-]{0,60}$")

#: An OSV vulnerability ID or similar identifier (CVE, GHSA, etc).
_VULN_ID = re.compile(r"^[A-Za-z0-9][-A-Za-z0-9:]{2,60}$")

#: An ecosystem package name. Supports scoped npm packages (@scope/name).
_PACKAGE_NAME = re.compile(r"^[A-Za-z0-9@][A-Za-z0-9._@/:-]{0,200}$")

#: A package version string.
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~-]{0,100}$")

#: A full or short git commit hash.
_COMMIT_HASH = re.compile(r"^[0-9a-f]{7,64}$")
_FULL_COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: A mailing-list archive thread id (lists.apache.org).
_MAIL_THREAD = re.compile(r"^[a-z0-9]{32}$")

#: A strict CVE identifier.
_CVE_ID = re.compile(r"^CVE-[0-9]{4}-[0-9]{4,}$")

#: Where the allowlisted GraphQL documents live. Shipping them as files inside
#: the package — rather than accepting query text as a parameter — is what keeps
#: the GraphQL surface closed: a caller selects a query, it never supplies one.
QUERIES_DIR = Path(__file__).parent / "queries"


class ParamError(ValueError):
    """Raised when a parameter fails validation."""


#: The ``refused`` value of the JSON line an unlisted-value refusal prints.
UNLISTED_VALUE = "unlisted-value"


class UnlistedValue(ParamError):
    """
    A well-formed value that the policy's ``[values]`` allowlist does not list.

    It is the one refusal a skill can recover from with the user: the value is
    not malformed, the policy just never approved it. The dispatchers report it
    with an exit code of its own and one JSON line per value (see `records`),
    naming the ``[values]`` key a reviewed policy change would add it to. The
    allowlist itself is unchanged: the value never reaches ``gh``, and only the
    user can widen the policy (edit it, then re-approve the copy).
    """

    def __init__(
        self, *, operation: str, parameter: str, key: str, values: Sequence[str], detail: str
    ) -> None:
        self.operation = operation
        self.parameter = parameter
        self.key = key
        self.values = tuple(values)
        shown = ", ".join(repr(v) for v in self.values)
        noun, verb = ("value", "is") if len(self.values) == 1 else ("values", "are")
        super().__init__(
            f"{noun} {shown} {verb} not in [values] {key} "
            f"(parameter {parameter!r} of {operation!r}): {detail}"
        )

    def records(
        self,
        *,
        caller: str | None,
        policy: str | None,
        approved_copy: str | None,
        entry: int | None = None,
    ) -> list[dict[str, object]]:
        """One JSON-ready object per refused value, in the order given."""
        out: list[dict[str, object]] = []
        for value in self.values:
            record: dict[str, object] = {
                "refused": UNLISTED_VALUE,
                "operation": self.operation,
                "caller": caller,
                "parameter": self.parameter,
                "value": value,
                "key": self.key,
                "policy": policy,
                "approved_copy": approved_copy,
            }
            if entry is not None:
                record["entry"] = entry
            out.append(record)
        return out


def _check(pattern: re.Pattern[str], value: str, what: str) -> str:
    # fullmatch, not match: ``$`` also matches before a trailing newline, so
    # ``match`` would let ``"123\n"`` through every anchored pattern in this module.
    if not pattern.fullmatch(value):
        raise ParamError(f"invalid {what}: {value!r}")
    return value


def number(value: str) -> str:
    return _check(_NUMBER, value, "number")


def database_id(value: str) -> str:
    return _check(_DATABASE_ID, value, "id")


def ref(value: str) -> str:
    # Refs are interpolated into API paths (`compare`, `repo-file`, `tags`,
    # `repo-tree`), so a ref containing `..` could walk out of the
    # policy-pinned repository once a client normalises the URL — defeating
    # "the repo is not addressable". Git itself forbids `..` in ref names, so
    # refusing it here costs nothing legitimate.
    if ".." in value:
        raise ParamError(f"path traversal in git ref: {value!r}")
    return _check(_REF, value, "git ref")


#: A `branch-heads` glob: the branch-name rule `[git] pr_base` uses
#: (`git_ops._BRANCH`, so `/` as in `release/1.x`) with `*` allowed anywhere, the
#: first character included (`*-stable`). Never whitespace, `:` or a leading dash.
_BRANCH_GLOB = re.compile(r"^[A-Za-z0-9*][A-Za-z0-9._/+*-]{0,199}$")


def branch_pattern(value: str) -> str:
    """A `branch-heads` glob, matched client-side; it never reaches a URL, and still refuses `..`."""
    if ".." in value:
        raise ParamError(f"path traversal in branch pattern: {value!r}")
    checked = _check(_BRANCH_GLOB, value, "branch pattern")
    if checked.endswith(("/", ".", ".lock")) or "//" in checked:
        raise ParamError(f"invalid branch pattern: {value!r}")
    return checked


def repo_path(value: str) -> str:
    # The path is interpolated into API paths (`contents/<path>`) and query
    # fields, so a `.` or `..` segment could walk out of the policy-pinned
    # repository once a client normalises the URL. Dots inside a name are
    # legitimate (`.github/CODEOWNERS`, `docs/a.b/c`) and stay allowed.
    if any(_DOTS_ONLY.fullmatch(segment) for segment in value.split("/")):
        raise ParamError(f"path traversal in repo path: {value!r}")
    checked = _check(_REPO_PATH, value, "repo path")
    if "" in checked.split("/"):
        raise ParamError(f"empty segment in repo path: {value!r}")
    return checked


def login(value: str) -> str:
    return _check(_LOGIN, value, "login")


def report_name(value: str) -> str:
    """A report-store name: a plain slug (`wiki_plan.REPORT_NAME`)."""
    return _check(REPORT_NAME, value, "report name (a slug of [a-z0-9-], 1 to 80 characters)")


def plan_name(value: str) -> str:
    """A release-plan name: a version or provider wave (`wiki_plan.is_plan_name`)."""
    if not is_plan_name(value):
        raise ParamError(
            "invalid release plan name (lowercase letters, digits, '.' and '-', starting and ending "
            f"with a letter or digit, no '..', 1 to 80 characters): {value!r}"
        )
    return value


def team(value: str) -> str:
    """
    Validate a team *slug*. Only the slug: the organisation is supplied by the
    builder from the pinned upstream repo, so ``--team-review-requested`` can
    never be pointed at a team outside it.
    """
    if "/" in value:
        raise ParamError(f"team must be a slug without its organisation (that comes from policy): {value!r}")
    return _check(_TEAM, value, "team slug")


def mail_thread(value: str) -> str:
    return _check(_MAIL_THREAD, value, "mail thread id")


def title(value: str) -> str:
    """
    Validate an issue title: one non-empty line, within GitHub's 256-character
    cap.

    Titles are free text — a reviewer may legitimately ask for quotes, colons
    or backticks — so this deliberately does not pattern-match the content. It
    rides in argv and never reaches a shell, so punctuation is inert. What it
    does refuse is the shape that is never a title: embedded newlines, which
    would silently turn the tail into an invisible second line, and the empty
    string, which would blank the title rather than change it.
    """
    stripped = value.strip()
    if not stripped:
        raise ParamError("title may not be empty or whitespace-only")
    if "\n" in value or "\r" in value:
        raise ParamError(f"title must be a single line, with no newline: {value!r}")
    if len(stripped) > 256:
        raise ParamError(f"title is {len(stripped)} characters; GitHub caps a title at 256")
    return stripped


def ghsa(value: str) -> str:
    return _check(_GHSA, value, "GHSA id")


def node_id(value: str) -> str:
    return _check(_NODE_ID, value, "node id")


def query_name(value: str) -> str:
    """
    Resolve a named GraphQL query to the document shipped with this package.

    ``gh api graphql`` normally takes the query as text, which is precisely the
    unbounded surface this catalogue exists to remove. Instead the caller names
    one of the documents in :data:`QUERIES_DIR` and the dispatcher supplies the
    text. Adding a query is a reviewed change to this package, exactly like
    adding an operation.
    """
    _check(_QUERY_NAME, value, "query name")
    path = (QUERIES_DIR / f"{value}.graphql").resolve()
    # Belt and braces: the name pattern already forbids separators and dots, so
    # this cannot trigger — but the containment check is cheap and the cost of
    # being wrong here is reading an arbitrary file.
    if QUERIES_DIR.resolve() not in path.parents:
        raise ParamError(f"query {value!r} resolves outside the query directory")
    if not path.is_file():
        known = ", ".join(sorted(q.stem for q in QUERIES_DIR.glob("*.graphql"))) or "(none)"
        raise ParamError(f"unknown query: {value!r}; available: {known}")
    return str(path)


def vuln_id(value: str) -> str:
    return _check(_VULN_ID, value, "vuln id")


def package_name(value: str) -> str:
    if ".." in value:
        raise ParamError(f"path traversal in package name: {value!r}")
    return _check(_PACKAGE_NAME, value, "package name")


def version(value: str) -> str:
    if ".." in value:
        raise ParamError(f"path traversal in version: {value!r}")
    return _check(_VERSION, value, "version")


def _ghsa_packages(value: str) -> str:
    """Validate each name@version in a GitHub advisory package query."""
    entries = value.split(",", 100)
    if len(entries) > 100:
        raise ParamError("at most 100 package versions are allowed per query")
    for entry in entries:
        name, separator, release = entry.rpartition("@")
        if not separator or not name or not release:
            raise ParamError("each package entry must have a name and version (name@version)")
        package_name(name)
        version(release)
    return value


def _ghsa_advisory_type(value: str) -> str:
    if value not in ("reviewed", "malware"):
        raise ParamError("advisory_type must be 'reviewed' or 'malware'")
    return value


def commit_hash(value: str) -> str:
    return _check(_COMMIT_HASH, value, "commit hash")


def full_commit(value: str) -> str:
    """A commit's full hash, never an abbreviation."""
    return _check(_FULL_COMMIT, value, "full commit hash")


def sha256(value: str) -> str:
    """A full lowercase SHA-256 digest."""
    return _check(_SHA256, value, "SHA-256")


def cve_id(value: str) -> str:
    return _check(_CVE_ID, value, "CVE id")


#: A Vulnogram PMC / committee id (`airflow`, `incubator-foo`): lowercase, no path or flag.
_PMC = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


def pmc(value: str) -> str:
    return _check(_PMC, value, "PMC")


#: Top-level keys a CVE record pushed through `cve-record-update` may not carry:
#: Vulnogram reads `go` as a request envelope rather than record content.
_CVE_RECORD_FORBIDDEN_KEYS = frozenset({"go"})


def check_cve_record(body: bytes, expected_id: str) -> None:
    """
    Refuse a CVE record whose own id is not the one it is pushed to.

    The client posts the document to the `--cve-id` it is given, whatever the
    document says; a record written for one id must never land on another.
    A refusal never quotes the document, only what is wrong with it.
    """
    try:
        document = json.loads(body.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        raise ParamError("the CVE record is not UTF-8 JSON") from None
    if not isinstance(document, dict):
        raise ParamError("the CVE record is not a JSON object")
    forbidden = sorted(_CVE_RECORD_FORBIDDEN_KEYS & document.keys())
    if forbidden:
        raise ParamError(f"the CVE record carries top-level key(s) {forbidden}, which are not record content")
    meta = document.get("cveMetadata")
    record_id = meta.get("cveId") if isinstance(meta, dict) else None
    if not isinstance(record_id, str):
        raise ParamError("the CVE record has no cveMetadata.cveId to check against the target id")
    # Exact match, no normalisation: Vulnogram can act on the document's own id
    # (the rename case), so " cve-…" must not pass for "CVE-…".
    if record_id != expected_id:
        raise ParamError(f"the CVE record is for {record_id!r}, not the target {expected_id!r}")


#: A calendar date, strictly YYYY-MM-DD: it is written into a search string.
_DATE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")

#: A GraphQL connection cursor (opaque base64), or `start` for the first page.
_CURSOR = re.compile(r"^(start|[A-Za-z0-9+/]{1,400}={0,2})$")


def date(value: str) -> str:
    return _check(_DATE, value, "date (YYYY-MM-DD)")


def year(value: str) -> str:
    return _check(re.compile(r"[1-9][0-9]{3}"), value, "four-digit year")


def month(value: str) -> str:
    return _check(re.compile(r"(?:0?[1-9]|1[0-2])"), value, "month (1-12)")


def since(value: str) -> str:
    try:
        if len(value) > 64 or not value.isprintable():
            raise ValueError
        relative = re.fullmatch(r"([1-9][0-9]{0,5})([hdw])", value)
        if relative is not None:
            seconds = int(relative[1]) * {"h": 3600, "d": 86400, "w": 604800}[relative[2]]
            datetime.now(UTC) - timedelta(seconds=seconds)
            return value
        parsed = datetime.fromisoformat(value)
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            parsed = parsed.replace(tzinfo=UTC)
        if parsed.tzinfo is None:
            raise ValueError
        parsed.astimezone(UTC)
    except ValueError, OverflowError:
        raise ParamError(
            "since must be an ISO-8601 date, timezone-qualified timestamp, or duration such as 24h, 7d or 2w"
        ) from None
    return value


def cursor(value: str) -> str:
    return _check(_CURSOR, value, "connection cursor")


#: One literal identifier a tracker scan looks for: a mail thread or message id,
#: a CVE id (a GHSA id is matched by `_GHSA`). 8 to 200 characters of letters,
#: digits and `._@+=-`, starting with a letter or digit, with at least one
#: digit, so a plain word ("deserialization") is never one. No quote,
#: backslash, comma or whitespace.
_LITERAL_ID = re.compile(r"^(?=[^0-9]*[0-9])[A-Za-z0-9][A-Za-z0-9._@+=-]{7,199}$")

#: How many identifiers one scan takes.
_LITERAL_IDS_MAX = 50


def literal_ids(value: str) -> str:
    """
    A comma-separated list of 1 to 50 literal identifiers, each matching
    ``_LITERAL_ID``; returned de-duplicated, in the order given.

    The tracker scans (`ops_tracker_scans`) embed the list in a `--jq` filter
    as a JSON array of strings, and compare each issue body or comment against
    it with a literal ``contains``: the pattern leaves no character that could
    end the string or become an operator, and one parameter keeps the
    operation's arity fixed.
    """
    parts = value.split(",")
    if not 1 <= len(parts) <= _LITERAL_IDS_MAX:
        raise ParamError(f"ids takes 1 to {_LITERAL_IDS_MAX} comma-separated identifiers, got {len(parts)}")
    for part in parts:
        # A GHSA id's segments may hold no digit at all, so it has its own shape.
        if not _GHSA.fullmatch(part):
            _check(_LITERAL_ID, part, "id (a GHSA id, or 8-200 of [A-Za-z0-9._@+=-] with a digit)")
    return ",".join(dict.fromkeys(parts))


def _label_text(value: str, what: str, forbidden: str) -> str:
    """One printable line of 1-80 characters, with no surrounding whitespace."""
    if not value or len(value) > 80:
        raise ParamError(f"{what} must be 1-80 characters: {value!r}")
    if not value.isprintable():
        raise ParamError(f"{what} must be a single printable line: {value!r}")
    if value != value.strip():
        raise ParamError(f"{what} may not start or end with whitespace: {value!r}")
    if value.startswith("-"):
        raise ParamError(f"{what} may not start with '-': {value!r}")
    bad = sorted({c for c in value if c in forbidden})
    if bad:
        raise ParamError(f"{what} may not contain {''.join(bad)!r}: {value!r}")
    return value


_TRACKER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")


def tracker_id(value: str) -> str:
    """An issue ID on a non-GitHub security tracker: ``SEC-0012``, ``FOOSEC-12``,
    ``2024-007-xss-in-login``, or a bare number. Letters, digits, ``-`` and ``_``
    only — no ``.`` or ``/``, so it can never name a path outside the tracker."""
    return _check(_TRACKER_ID, value, "tracker issue id")


_ATTACHMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def attachment_name(value: str) -> str:
    """A plain attachment file name (``CVE-2026-1234.json``): no path, no ``..``."""
    if ".." in value:
        raise ParamError(f"attachment name may not contain '..': {value!r}")
    return _check(_ATTACHMENT, value, "attachment name")


_QUERY_MAX = 200
#: GitHub search operators. Only the uppercase whole word is one: GitHub searches
#: a lowercase `or` / `and` / `not` as a plain word, so those stay allowed.
_QUERY_OPERATORS = frozenset({"OR", "AND", "NOT"})


def query(value: str) -> str:
    """
    A tracker search query: one line of plain words.

    ``gh search issues`` reads qualifiers such as ``repo:`` or ``org:`` out of
    the query itself, and one of those would re-aim the search at another
    repository — the one thing a policy-pinned operation must never do. So a
    colon is refused outright, as are newlines and the empty query; what is
    left is free text that can only narrow a search of the pinned tracker.
    """
    stripped = value.strip()
    if not stripped or len(stripped) > _QUERY_MAX:
        raise ParamError(f"query must be 1-{_QUERY_MAX} characters, got {len(stripped)}")
    if "\n" in value or "\r" in value:
        raise ParamError("query must be a single line")
    if ":" in value:
        raise ParamError(f"query may not contain ':' (search qualifiers would re-target it): {value!r}")
    # The dispatcher refuses a raw leading dash, but stripping can expose one
    # (" --repo=x"); refuse it here too, after the strip, so it can never
    # become a flag.
    if stripped.startswith("-"):
        raise ParamError(f"query may not start with '-': {value!r}")
    # `gh` appends the pinned `repo:` qualifier after the words, so a boolean
    # operator or a group in the words could set a clause apart from it and
    # search beyond the pinned repository. Plain words cannot.
    if "(" in value or ")" in value:
        raise ParamError(f"query may not contain '(' or ')' (search grouping): {value!r}")
    operators = {word for word in stripped.split() if word in _QUERY_OPERATORS}
    if operators:
        raise ParamError(f"query may not use the search operators {sorted(operators)}: {value!r}")
    return stripped


def action(value: str) -> str:
    """
    A status-rollup action label — the right-hand field of an entry's
    ``<summary>`` line. ``<`` / ``>`` would let it close the ``<summary>`` or
    ``<details>`` tag it sits in, and ``·`` is the field separator the parser
    splits on, so an action containing one could never be matched again.
    """
    return _label_text(value, "action", "<>\u00b7")


def field_name(value: str) -> str:
    """
    A ``### <Field>`` heading name. ``#`` is refused so the name cannot be read
    as a heading of another level.
    """
    return _label_text(value, "field", "#")


def checked_workspace(workspace: Path) -> Path:
    """
    The workspace, refused unless it is a directory owned by this user
    and closed to group and world.

    Body files are read from it and saved reads are written to it, so a
    directory anyone can write is one anyone can pre-seed: with a body that
    gets published, or with a "saved" page that a later classification trusts.

    The path must not run through a symlink: resolving one would check, and
    then read from, wherever the link points — a private directory such as
    ~/.ssh is owned by this user and closed to others, so it would pass.
    """
    root = Path(os.path.abspath(workspace))
    if not symlink_free(root):
        raise ParamError(f"workspace {str(root)!r} has a symlink on its path — name its real location")
    try:
        root_st = os.lstat(root)
    except OSError as exc:
        raise ParamError(f"workspace {str(root)!r} is unusable: {exc}") from None
    if not stat_mod.S_ISDIR(root_st.st_mode):
        raise ParamError(f"workspace {str(root)!r} is not a directory")
    if os.name != "nt":
        if root_st.st_uid != os.getuid():
            raise ParamError(
                f"workspace {str(root)!r} is owned by uid {root_st.st_uid}, not by you "
                f"(uid {os.getuid()}) — refusing to publish a body from it"
            )
        if root_st.st_mode & 0o022:
            raise ParamError(
                f"workspace {str(root)!r} is group- or world-writable (mode "
                f"{root_st.st_mode & 0o777:04o}) — anyone who can write it can choose "
                f"what gets posted; chmod 700 it"
            )
    return root


#: Where `--save` writes, under the workspace. One directory, created 0700.
SAVED_DIR = "saved"

#: A saved-output file name: one path component, no leading dot.
_SAVE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


#: The marker that makes a `saved/` directory a `--save` target. See `save_output`.
SAVE_MARKER = ".vetted-ops-save"

#: How long a saved read is kept by default; `[values] saved_retention_days` overrides it.
DEFAULT_SAVED_RETENTION_DAYS = 7


def saved_retention_days(value: object) -> int:
    """The policy's `saved_retention_days`, or the default; a whole number of days, at least 1."""
    if value is None:
        return DEFAULT_SAVED_RETENTION_DAYS
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ParamError(f"saved_retention_days must be a whole number of days, at least 1, not {value!r}")
    return value


def _prune_saved(dir_fd: int, *, keep: str, max_age_days: int) -> None:
    """Remove saved reads older than ``max_age_days`` from the open ``saved/`` directory.

    Saved reads carry tracker and pull-request text, and the workspace outlives
    the session, so they are not left to accumulate. Everything here is relative
    to ``dir_fd`` and never follows a link: only a regular file or a symlink this
    user owns is removed (a symlink is unlinked, its target untouched), and the
    marker, dot-files (another save's temporary file), subdirectories and the
    file just written are kept. Any error leaves the entry alone.
    """
    cutoff = time.time() - max_age_days * 86400
    for entry in os.listdir(dir_fd):
        if entry == keep or entry.startswith("."):
            continue
        try:
            st = os.stat(entry, dir_fd=dir_fd, follow_symlinks=False)
            if not (stat_mod.S_ISREG(st.st_mode) or stat_mod.S_ISLNK(st.st_mode)):
                continue
            if st.st_uid != os.getuid() or st.st_mtime >= cutoff:
                continue
            os.unlink(entry, dir_fd=dir_fd)
        except OSError:
            continue


def _open_save_target(name: str, workspace: Path) -> tuple[Path, int]:
    """The checked workspace and a descriptor for its marked ``saved/`` directory; see `save_output`."""
    _check(_SAVE_NAME, name, "save name")
    root = checked_workspace(workspace)
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            dir_fd = os.open(SAVED_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        except OSError as exc:
            raise ParamError(
                f"{SAVED_DIR!r} under the workspace {str(root)!r} is unusable ({exc.strerror}); create it, "
                f"with an empty {SAVE_MARKER} file inside, to allow --save there"
            ) from None
    finally:
        os.close(root_fd)
    try:
        st = os.fstat(dir_fd)
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            raise ParamError(f"{SAVED_DIR!r} under the workspace must be yours and closed to group and world")
        try:
            marker = os.stat(SAVE_MARKER, dir_fd=dir_fd, follow_symlinks=False)
        except OSError:
            raise ParamError(
                f"{SAVED_DIR!r} under the workspace {str(root)!r} holds no {SAVE_MARKER} file — --save writes "
                f"only into a directory marked for it"
            ) from None
        if not stat_mod.S_ISREG(marker.st_mode) or marker.st_uid != os.getuid():
            raise ParamError(f"{SAVE_MARKER} must be a regular file you own")
    except BaseException:
        os.close(dir_fd)
        raise
    return root, dir_fd


def check_save_target(name: str, *, workspace: Path) -> None:
    """Refuse, as `save_output` would, unless ``name`` could be saved under the workspace; writes nothing.

    For a caller that must know a save will be accepted before it does work
    whose result it saves; `save_output` still checks everything again.
    """
    _root, dir_fd = _open_save_target(name, workspace)
    os.close(dir_fd)


def save_output(
    name: str, data: bytes, *, workspace: Path, retention_days: int = DEFAULT_SAVED_RETENTION_DAYS
) -> Path:
    """
    Write a read operation's output to ``<workspace>/saved/<name>``.

    A sweep's pages run to hundreds of kilobytes. Printing them puts every
    byte into the caller's context, so ``--save`` writes them where a
    deterministic tool can read them and prints one line instead.

    **This runs outside the sandbox, so it must not let the sandbox grow.** The
    workspace comes from the policy, and ``--config`` can name a policy the
    agent wrote, so the workspace alone proves nothing about who may write
    there. Two rules keep ``--save`` from writing anywhere the caller could not
    already write:

    * The ``saved/`` directory must already exist and hold a regular file
      named :data:`SAVE_MARKER`. Nothing here creates either. Whoever made
      them — the user, or a sandboxed agent inside its own writable roots —
      could already write to that directory, so a write there grants nothing
      new; a policy aimed at any other directory is refused.
    * The output goes to an exclusively created temporary file that is then
      renamed over ``<name>``. A rename replaces the directory entry, so a
      symlink or a hard link planted under that name is replaced, never
      written through.

    The name is one path component, and every path is resolved with
    ``O_NOFOLLOW`` relative to a descriptor for the checked workspace.

    After the write, saved reads older than ``retention_days`` are pruned from
    the same directory (`_prune_saved`).
    """
    root, dir_fd = _open_save_target(name, workspace)
    try:
        temp = f".{name}.{os.getpid()}.tmp"
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
        except OSError as exc:
            raise ParamError(f"cannot write saved output {name!r} ({exc.strerror})") from None
        try:
            with os.fdopen(fd, "wb", closefd=True) as handle:
                handle.write(data)
            os.rename(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temp, dir_fd=dir_fd)
            raise
        _prune_saved(dir_fd, keep=name, max_age_days=retention_days)
    finally:
        os.close(dir_fd)
    return root / SAVED_DIR / name


def read_title(value: str, *, workspace: Path) -> str:
    """
    Read a title from a workspace file, under the same checks as an inline one.

    A refusal never quotes the file: a dry run accepts any `--config`, so its
    workspace can be one the agent chose, and this runs outside the sandbox.
    """
    data = read_body(value, workspace=workspace, what="title file")
    try:
        return title(data.decode("utf-8").strip())
    except UnicodeDecodeError, ParamError:
        raise ParamError(f"title file must hold one UTF-8 line of 1 to 256 characters: {value!r}") from None


def read_body(value: str, *, workspace: Path, what: str = "body file") -> bytes:
    """
    Validate and read body text, returning its **content**.

    Content is never interpolated into a command, so a body may contain
    anything at all — backticks, ``$(…)``, newlines. Two things are constrained:
    *which* file may be read, and *when*.

    The "when" is the part that is easy to get wrong. Returning a path for ``gh``
    to open later leaves a window between validation and use: the file that was
    checked and the file that gets published need not be the same one. So this
    reads the content itself, from a descriptor it opened, and the caller pipes
    those bytes to ``gh`` on stdin. There is exactly one open, and it is ours.

    ``O_NOFOLLOW`` refuses a symlink as the final component, and the realpath
    check refuses one anywhere above it, so no body can resolve out of the
    workspace. The workspace itself must be owned by this user and closed to
    group and world: a directory anyone can write is a directory anyone can
    pre-seed, and these bodies become public comments.

    ``what`` names the parameter in a refusal (``"title file"`` for a title
    read from a file), so the caller learns which argument to fix.
    """
    root = checked_workspace(workspace)

    # Lexically under the workspace, and read with no symlink followed anywhere
    # on the path, from the descriptor that was checked: a directory swapped for
    # a link after the check is refused, not followed.
    candidate = Path(os.path.abspath(Path(value).expanduser()))
    if root not in candidate.parents:
        inline = what == "title file" and not value.startswith(("/", "~"))
        raise ParamError(
            f"{what} must live under the workspace {str(root)!r}: {value!r}; "
            + (
                "this parameter is the path of a file holding the title, not the title itself: "
                f"write the title to {str(root / 'title.txt')!r} with the file-writing tool and pass that path"
                if inline
                else f"write it there with the file-writing tool (for example {str(root / Path(value).name)!r}) "
                "and pass that path"
            )
        )
    try:
        data = read_regular_file(candidate)
    except TamperedPath as exc:
        raise ParamError(f"{what} refused: {exc}") from None
    except OSError as exc:
        raise ParamError(f"{what} cannot be read ({exc.strerror}): {value!r}") from None
    if data is None:
        raise ParamError(f"{what} does not exist: {value!r}")
    return data


#: Characters a pattern-matched value may never hold, whatever the pattern
#: says: `,` splits `gh`'s list flags, `"` and `\` break out of a quoted search
#: qualifier.
_PATTERN_VALUE_FORBIDDEN = frozenset(',"\\')


def plain_value(value: str) -> bool:
    """Whether an unlisted value is a plain name, so a refusal may offer it for the policy."""
    return _pattern_value_ok(value)


def _pattern_value_ok(value: str) -> bool:
    """
    True when a caller-supplied value is safe to admit through a pattern.

    A listed value is trusted as the policy author wrote it; a pattern-matched
    one came from the caller, so it must also be a plain name: 1 to 100
    characters, no leading or trailing space, the plain space as the only
    whitespace, no separator or quote character, and no Unicode control,
    format, surrogate or private-use character (category ``C*``) — which also
    rules out line and paragraph separators and zero-width characters.
    """
    if not 1 <= len(value) <= 100 or value != value.strip(" "):
        return False
    for ch in value:
        if ch in _PATTERN_VALUE_FORBIDDEN:
            return False
        category = unicodedata.category(ch)
        if category.startswith("C") or category in {"Zl", "Zp"}:
            return False
        if category == "Zs" and ch != " ":
            return False
    return True


def enum(allowed: Sequence[str], patterns: Sequence[re.Pattern[str]] = ()) -> Callable[[str], str]:
    """
    Build a validator accepting one of ``allowed``, or a value matching a pattern.

    ``patterns`` come from ``values.<key>_patterns`` and must match the whole
    value (``fullmatch``); a partial match never widens the gate.
    """
    permitted = tuple(allowed)
    shapes = tuple(patterns)

    def _validate(value: str) -> str:
        if value in permitted:
            return value
        if shapes and _pattern_value_ok(value) and any(p.fullmatch(value) for p in shapes):
            return value
        if shapes:
            raise ParamError(
                f"value {value!r} is not one of the configured values {list(permitted)} "
                f"and matches none of the configured patterns {[p.pattern for p in shapes]}"
            )
        raise ParamError(f"value {value!r} is not one of the configured values: {list(permitted)}")

    return _validate


def upstream_label(
    allowed: Sequence[str],
    patterns: Sequence[re.Pattern[str]] = (),
    guards: Sequence[re.Pattern[str]] = (),
    repo_labels: Callable[[], Sequence[str]] | None = None,
) -> Callable[[str], str]:
    """
    Build the validator for an upstream label.

    An exact entry of ``upstream_labels`` is always admitted. Otherwise the
    value must be a plain name and must not match a guard (a label that makes
    the forge act: CI, merge, release); then a pattern match admits it, and,
    when ``repo_labels`` is given, so does a label the repository already
    defines, spelled exactly as there. The list is
    read only when nothing cheaper decided, so a listed or patterned label
    costs no call.
    """
    permitted = tuple(allowed)
    shapes = tuple(patterns)
    guarded = tuple(guards)

    def _validate(value: str) -> str:
        if value in permitted:
            return value
        if not (shapes or repo_labels is not None) or not _pattern_value_ok(value):
            raise ParamError(f"label {value!r} is not one of the configured values: {list(permitted)}")
        for guard in guarded:
            if guard.search(value):
                raise ParamError(
                    f"label {value!r} matches the guarded pattern {guard.pattern!r} (a label that can start "
                    "CI, merge or release); only an exact upstream_labels entry admits it"
                )
        if any(p.fullmatch(value) for p in shapes):
            return value
        if repo_labels is not None:
            # Exact match only: the value the guard and the plain-name check saw
            # is the value that reaches gh, never a respelling from the forge.
            if value in repo_labels():
                return value
            raise ParamError(
                f"label {value!r} is neither configured, nor matched by a configured pattern, "
                "nor defined on the upstream repository"
            )
        raise ParamError(
            f"label {value!r} is not one of the configured values {list(permitted)} "
            f"and matches none of the configured patterns {[p.pattern for p in shapes]}"
        )

    return _validate


# --------------------------------------------------------------------------
# Operation catalogue
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Op:
    """One fixed operation."""

    name: str
    #: Parameter names, in positional order.
    params: tuple[str, ...]
    #: Builds the argv or request descriptor. Receives resolved config plus validated parameters.
    build: Callable[..., list[str] | dict[str, object] | Plan | WikiPlan]
    #: Execution backend. "gh" returns an argv list; "http-read" returns a request
    #: descriptor dict; "procedure" returns a :class:`~vetted_ops.procedures.Plan`
    #: the dispatcher executes through the restricted tracker-only runner;
    #: "tracker-cli" exists only on a non-GitHub security tracker, where the
    #: dispatcher translates it (tracker_backends.py) — on GitHub its builder refuses;
    #: "wiki" returns a :class:`~vetted_ops.wiki_plan.WikiPlan` run through the
    #: wiki-only runner (report pages on the tracker's wiki, ops_report_store.py).
    #: "discussions" runs the shipped public mail-archive CLI, with a fixed argv.
    backend: str = "gh"
    #: True when the operation changes state visible outside the machine.
    writes: bool = False
    #: Human-readable one-liner for `list-ops`.
    summary: str = ""
    #: Parameters that must be one of a configured enum, mapped to the config key
    #: holding the permitted values (e.g. "labels", "milestones").
    enums: dict[str, str] = field(default_factory=dict)
    #: Parameters holding a path to body content.
    body_files: tuple[str, ...] = ()
    #: Parameters holding a path to a title, for one too untrusted to write on a
    #: command line: the agent saves it verbatim, and the dispatcher reads it.
    title_files: tuple[str, ...] = ()
    #: Admitted on `vetted-op-tracker` although not a `procedure` — a tracker
    #: write that must run outside the sandbox (the local tracker's push).
    tracker_entry: bool = False
    #: Validators for parameters the operation's own module defines, keyed by
    #: parameter name (fixed choices, environment names, branch patterns). Each
    #: returns the value or raises `ParamError`, like the shared validators.
    validators: dict[str, Callable[[str], str]] = field(default_factory=dict)
    #: Checks the body bytes before anything runs (a JSON document's shape, for
    #: one); receives the body and the other validated parameters, with the
    #: policy's ``upstream_repo`` added under that key, and raises `ParamError`
    #: to refuse.
    check_body: Callable[[bytes, dict[str, str]], None] | None = None
    #: For a ``gh`` read: turns the command's output into what the caller sees,
    #: so a field the caller must not receive (an issue body) never reaches it.
    #: Receives the output and the validated parameters, and raises
    #: `OutputRefused` to refuse.
    render: Callable[[bytes, dict[str, str]], bytes] | None = None


class OutputRefused(Exception):
    """A read's ``render`` refused what the command returned; the message is safe to print."""


def _tracker(cfg: dict[str, str]) -> str:
    """
    The tracker repo, or a refusal.

    `tracker` is optional in the policy — see `Config.tracker_repo`. Everything
    that reaches here addresses the tracker, so an unset value fails closed: the
    operation is refused by name, at build time, before any argv exists. The
    alternative failure mode is the dangerous one, since a tracker operation
    silently retargeted at the *upstream* repo would publish embargoed content
    to a public one.
    """
    repo = cfg.get("tracker_repo")
    if not repo:
        raise ParamError(
            "this operation addresses the tracker, which the policy does not configure. "
            "Declare `tracker` under [repos] to enable it; upstream-only operations are "
            "unaffected."
        )
    return repo


def _upstream(cfg: dict[str, str]) -> str:
    return cfg["upstream_repo"]


def _board(cfg: dict[str, str]) -> str:
    """The project board's node id, or a refusal naming what the policy lacks."""
    board = cfg.get("board_project_id")
    if not board:
        raise ParamError(
            "this operation addresses the project board, which the policy does not configure. "
            "Declare `board_project_id`, `board_status_field_id` and `[values.board_columns]` "
            "to enable it (setup's board step fills them in)."
        )
    return board


#: The board's optional single-select fields beside `Status`, each opt-in:
#: field name -> (the policy key of its field id, its [values] option table).
#: A project turns on either, or both; the board view groups by one of them.
BOARD_LANE_FIELDS: dict[str, tuple[str, str]] = {
    "area": ("board_area_field_id", "board_areas"),
    "product": ("board_product_field_id", "board_products"),
}
#: Every board field `board-clear-field` may clear, mapped to its field-id key.
BOARD_FIELDS: dict[str, str] = {
    "status": "board_status_field_id",
    **{name: key for name, (key, _) in BOARD_LANE_FIELDS.items()},
}


def board_field(value: str) -> str:
    """One of the board fields the catalogue knows; the policy still has to configure it."""
    if value not in BOARD_FIELDS:
        raise ParamError(f"board field must be one of {', '.join(sorted(BOARD_FIELDS))}, got {value!r}")
    return value


def _board_field_id(cfg: dict[str, str], name: str) -> str:
    """The id of a configured board field, or a refusal: Area and Product are opt-in."""
    key = BOARD_FIELDS[name]
    field_id = cfg.get(key)
    if not field_id:
        options = BOARD_LANE_FIELDS.get(name, (key, "board_columns"))[1]
        raise ParamError(
            f"this operation addresses the board's {name.capitalize()} field, which the policy does not configure. "
            f"Declare `{key}` and `[values.{options}]` to enable it "
            "(setup's board step fills them in when the project turns the field on)."
        )
    return field_id


#: The item's single-select values with their field ids, read only when the
#: policy configures an Area or Product field, so the default output shape is unchanged.
_LANE_VALUES = (
    "fieldValues(first:30){nodes{... on ProjectV2ItemFieldSingleSelectValue{"
    "name field{... on ProjectV2SingleSelectField{id}}}}} "
)


def _lane_query_part(cfg: dict[str, str]) -> str:
    return _LANE_VALUES if any(cfg.get(key) for key, _ in BOARD_LANE_FIELDS.values()) else ""


def _lane_jq(cfg: dict[str, str]) -> str:
    """`, area: <name or null>` / `, product: …` for each configured lane field, or nothing."""
    parts = []
    for name, (key, _) in BOARD_LANE_FIELDS.items():
        field_id = cfg.get(key)
        if field_id:
            parts.append(
                f', {name}: ([.fieldValues.nodes[]? | select(.field.id == "{field_id}") | .name] | first // null)'
            )
    return "".join(parts)


#: The GraphQL a board field write sends, one string each (CodeQL reads an
#: implicitly joined literal inside an argv list as a missing comma).
_SET_SINGLE_SELECT_QUERY = (
    "query=mutation($project:ID!,$item:ID!,$field:ID!,$option:String!)"
    "{updateProjectV2ItemFieldValue(input:{projectId:$project,itemId:$item,"
    "fieldId:$field,value:{singleSelectOptionId:$option}}){projectV2Item{id}}}"
)
_CLEAR_FIELD_QUERY = (
    "query=mutation($project:ID!,$item:ID!,$field:ID!)"
    "{clearProjectV2ItemFieldValue(input:{projectId:$project,itemId:$item,fieldId:$field})"
    "{projectV2Item{id}}}"
)


def _set_lane_argv(cfg: dict[str, str], field: str, item_id: str, value: str) -> list[str]:
    """Set a lane field (Area or Product) to a configured option, by name."""
    options = cast("dict[str, str]", cfg[BOARD_LANE_FIELDS[field][1]])
    return [
        "gh",
        "api",
        "graphql",
        "-F",
        f"project={_board(cfg)}",
        "-F",
        f"item={item_id}",
        "-F",
        f"field={_board_field_id(cfg, field)}",
        "-F",
        f"option={options[value]}",
        "-f",
        _SET_SINGLE_SELECT_QUERY,
    ]


def _owner_name(repo: str) -> tuple[str, str]:
    """Split ``owner/name``. The value comes from policy, validated on load."""
    owner, _, name = repo.partition("/")
    return owner, name


# ---- reads ----------------------------------------------------------------

OPS: dict[str, Op] = {}


def _register(op: Op) -> None:
    if op.backend in {"http-read", "discussions"} and op.writes:
        raise ValueError(
            f"operation {op.name!r} has backend={op.backend!r} but writes=True; this backend must be read-only"
        )
    if op.render is not None and (op.writes or op.backend != "gh"):
        # The dispatcher applies `render` to gh reads only; anywhere else it would be ignored silently.
        raise ValueError(f"operation {op.name!r} has a render step, which only a gh read can have")
    OPS[op.name] = op


_register(
    Op(
        name="issue-view",
        params=("number",),
        summary="Read one tracker issue as JSON.",
        build=lambda cfg, number: [
            "gh",
            "issue",
            "view",
            number,
            "--repo",
            _tracker(cfg),
            "--json",
            "number,title,state,body,labels,milestone,assignees,author,url,createdAt,closedAt",
        ],
    )
)

_register(
    Op(
        name="issue-list",
        params=("state",),
        summary="List tracker issues in a given state.",
        enums={"state": "issue_states"},
        build=lambda cfg, state: [
            "gh",
            "issue",
            "list",
            "--repo",
            _tracker(cfg),
            "--state",
            state,
            "--limit",
            "1000",
            "--json",
            "number,title,state,labels,milestone,assignees,updatedAt,closedAt",
        ],
    )
)

_register(
    Op(
        name="issue-list-with-bodies",
        params=(),
        summary="Read up to 1000 tracker issues with bodies for authorized import deduplication.",
        build=lambda cfg: [
            "gh",
            "issue",
            "list",
            "--repo",
            _tracker(cfg),
            "--state",
            "all",
            "--limit",
            "1000",
            "--json",
            "number,title,state,url,body",
        ],
    )
)

_register(
    Op(
        name="issue-list-label",
        params=("state", "label"),
        summary="List tracker issues in a given state that carry one configured label.",
        enums={"state": "issue_states", "label": "labels"},
        build=lambda cfg, state, label: [
            "gh",
            "issue",
            "list",
            "--repo",
            _tracker(cfg),
            "--state",
            state,
            "--label",
            label,
            "--limit",
            "1000",
            "--json",
            "number,title,state,labels,milestone,assignees,updatedAt,closedAt",
        ],
    )
)

_register(
    Op(
        name="issue-comments",
        params=("number",),
        summary="Read every comment on one tracker issue.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_tracker(cfg)}/issues/{number}/comments",
            "--paginate",
        ],
    )
)

#: Upper bound for the label reads. `gh label list` stops at its `--limit`
#: without saying so, and a list cut short makes a missing label look absent
#: (a repository with about 330 labels lost every one past the 200th). `gh`
#: pages through the labels a hundred at a time and stops at the last one,
#: so a bound far above any real repository costs nothing on a small one.
_LABEL_LIMIT = "1000"

_register(
    Op(
        name="label-list",
        params=(),
        summary="List the tracker's labels, each with its colour.",
        build=lambda cfg: [
            "gh",
            "label",
            "list",
            "--repo",
            _tracker(cfg),
            "--limit",
            _LABEL_LIMIT,
            "--json",
            "name,color",
        ],
    )
)

_register(
    Op(
        name="upstream-label-list",
        params=(),
        summary="List the upstream repository's labels.",
        build=lambda cfg: [
            "gh",
            "label",
            "list",
            "--repo",
            _upstream(cfg),
            "--limit",
            _LABEL_LIMIT,
            "--json",
            "name",
        ],
    )
)

_register(
    Op(
        name="milestone-list",
        params=(),
        summary="List the tracker's milestones.",
        build=lambda cfg: ["gh", "api", f"repos/{_tracker(cfg)}/milestones", "--paginate"],
    )
)

_register(
    Op(
        name="collaborators",
        params=(),
        summary="List tracker collaborators (the security-team roster).",
        build=lambda cfg: [
            "gh",
            "api",
            f"repos/{_tracker(cfg)}/collaborators",
            "--paginate",
            "--jq",
            ".[].login",
        ],
    )
)

_register(
    Op(
        name="pr-view",
        params=("number",),
        summary="Read one upstream PR as JSON.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            (
                "number,title,state,isDraft,mergedAt,mergeCommit,baseRefName,headRefName,"
                "author,url,files,labels,milestone,reviewDecision,mergeable,mergeStateStatus"
            ),
        ],
    )
)

_register(
    Op(
        name="pr-view-with-body",
        params=("number",),
        summary="Read one upstream PR as JSON, including its description.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            (
                "number,title,body,state,isDraft,mergedAt,mergeCommit,baseRefName,headRefName,"
                "author,url,files,labels,milestone"
            ),
        ],
    )
)

_register(
    Op(
        name="pr-triage-recovery-state",
        params=("number",),
        summary="Read the complete upstream PR state needed to journal and recover triage operations.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            "number,url,headRefOid,state,isDraft,mergedAt,labels,assignees,body,mergeable,mergeStateStatus,updatedAt",
        ],
    )
)

_register(
    Op(
        name="pr-triage-comment-receipt",
        params=("comment_id",),
        summary="Read one upstream triage comment by its exact REST ID, including its actor and update time.",
        build=lambda cfg, comment_id: ["gh", "api", f"repos/{_upstream(cfg)}/issues/comments/{comment_id}"],
    )
)

_register(
    Op(
        name="pr-checks",
        params=("number",),
        summary="Read the CI rollup for one upstream PR.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            "statusCheckRollup",
        ],
    )
)

_register(
    Op(
        name="repo-file",
        params=("path", "ref"),
        summary="Fetch one upstream file at a ref (the content probe).",
        build=lambda cfg, path, ref: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/contents/{path}",
            # `gh api` switches to POST as soon as any -f/-F field is present,
            # so a read that passes one must say GET explicitly or the request
            # is sent to a route that does not exist and comes back 404.
            "-X",
            "GET",
            "-f",
            f"ref={ref}",
            "--jq",
            # The contents API answers a directory with a list, which has no
            # `.content`, and a file too large to encode with an empty one:
            # refuse both by name rather than fail with a raw jq error or
            # print an empty string. `repo-tree` lists a directory.
            'if type == "object" and .type == "file" and .encoding == "base64" then .content '
            + 'else error("repo-file: not a file the contents API returns base64-encoded '
            + '(a directory? list it with repo-tree)") end',
        ],
    )
)

_register(
    Op(
        name="repo-file-text",
        params=("path", "ref"),
        summary="Fetch one upstream text file at a ref, decoded (repo-file returns it base64-encoded).",
        build=lambda cfg, path, ref: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/contents/{path}",
            "-X",
            "GET",
            "-f",
            f"ref={ref}",
            "--jq",
            # A directory answers with a list, which has no `.content`: refuse
            # it by name rather than print an empty string.
            # The API wraps the base64 every 60 characters; strip the newlines
            # first, as not every jq's @base64d skips them.
            'if type == "object" and .encoding == "base64" then .content | gsub("\\n"; "") | @base64d '
            + 'else error("repo-file-text: not a file the contents API returns base64-encoded") end',
        ],
    )
)

_register(
    Op(
        name="compare",
        params=("base", "head"),
        summary="Compare two upstream refs (ancestry check).",
        build=lambda cfg, base, head: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/compare/{base}...{head}",
            "--jq",
            ".status",
        ],
    )
)

_register(
    Op(
        name="tags",
        params=("prefix",),
        summary="List upstream tags under a prefix (release detection).",
        build=lambda cfg, prefix: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/git/matching-refs/tags/{prefix}",
            "--jq",
            ".[].ref",
        ],
    )
)

# ---- release branches and the ASF actions allowlist -----------------------
#
# `branch-heads` serves the repo-hardening audit's live-release-branch list;
# the `asf-allowlist*` ops serve H-ASF-06 (docs/designs/2026-12-30-pin-release-branches.md).
# The allowlist ops address one fixed repository and issue: no parameter steers them.

#: Every upstream branch with its head commit, one page of the `refs` connection
#: at a time (`gh --paginate` fills `$endCursor`).
_BRANCH_HEADS_QUERY = (
    "query($owner:String!,$name:String!,$endCursor:String){repository(owner:$owner,name:$name){"
    'refs(refPrefix:"refs/heads/",first:100,after:$endCursor){pageInfo{hasNextPage endCursor} '
    "nodes{name target{... on Commit{oid committedDate}}}}}}"
)


def _branch_heads_argv(cfg: dict[str, str], pattern: str) -> list[str]:
    owner, name = _owner_name(_upstream(cfg))
    return [
        "gh",
        "api",
        "graphql",
        "--paginate",
        "-F",
        f"owner={owner}",
        "-F",
        f"name={name}",
        "-f",
        f"query={_BRANCH_HEADS_QUERY}",
        "--jq",
        # One compact JSON object per line; `render` keeps the matching names.
        ".data.repository.refs.nodes[] | {name, sha: .target.oid, committed: .target.committedDate} | tojson",
    ]


def _branch_heads_render(output: bytes, params: dict[str, str]) -> bytes:
    """Keep the branches whose name matches the glob (`fnmatchcase`: `*` crosses `/`)."""
    pattern = params["pattern"]
    kept: list[str] = []
    for line in output.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        try:
            head = json.loads(line)
        except ValueError:
            raise OutputRefused(
                "branch-heads: the refs read did not return one JSON object per line"
            ) from None
        if not isinstance(head, dict) or not isinstance(head.get("name"), str):
            raise OutputRefused("branch-heads: a ref without a name came back")
        if fnmatch.fnmatchcase(head["name"], pattern):
            kept.append(json.dumps({k: head.get(k) for k in ("name", "sha", "committed")}))
    return "".join(f"{line}\n" for line in kept).encode()


_register(
    Op(
        name="branch-heads",
        params=("pattern",),
        summary="List upstream branches matching a glob, with head SHA and commit date (release-branch liveness).",
        validators={"pattern": branch_pattern},
        build=_branch_heads_argv,
        render=_branch_heads_render,
    )
)

#: The repository holding the ASF GitHub Actions allowlist, and its tracking issue.
ASF_ALLOWLIST_REPO = "apache/infrastructure-actions"
ASF_ALLOWLIST_ISSUE = "666"
#: The first line of every Magpie comment on a sub-issue starts so, before the repository it reports.
ASF_REPORT_MARKER = "<!-- magpie-h-asf-06:"

_register(
    Op(
        name="asf-allowlist",
        params=(),
        summary="Fetch the ASF GitHub Actions allowlist (actions.yml of apache/infrastructure-actions), raw.",
        build=lambda cfg: [
            "gh",
            "api",
            f"repos/{ASF_ALLOWLIST_REPO}/contents/actions.yml",
            "-H",
            "Accept: application/vnd.github.raw",
        ],
    )
)

#: The sub-issues of the allowlist's tracking issue, each with its last 100
#: comments. Owner, name and number are fixed in the text, never variables.
_ASF_SUB_ISSUES_QUERY = (
    'query{repository(owner:"apache",name:"infrastructure-actions"){'
    f"issue(number:{ASF_ALLOWLIST_ISSUE}){{subIssues(first:100){{pageInfo{{hasNextPage}} "
    "nodes{number title body state comments(last:100){totalCount nodes{author{login} body}}}}}}}"
)


_register(
    Op(
        name="asf-allowlist-issues",
        params=(),
        summary=(
            "List the sub-issues of apache/infrastructure-actions#666, with only the comments "
            "carrying Magpie's H-ASF-06 marker."
        ),
        build=lambda cfg: [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={_ASF_SUB_ISSUES_QUERY}",
            "--jq",
            # Fail loudly rather than answer with part of the list: a missing
            # sub-issue hides an action. A sub-issue with more comments than the
            # read returns says so in `comments_complete`, since an older marker
            # comment may be among those left out.
            (
                ".data.repository.issue.subIssues as $s"
                ' | if $s.pageInfo.hasNextPage then error("asf-allowlist-issues: more than 100 sub-issues; '
                'the list would be incomplete") else'
                " [$s.nodes[] | {number, title, body, state, comments: [.comments.nodes[]"
                f' | select(.body | split("\\n")[0] | startswith("{ASF_REPORT_MARKER}"))'
                " | {author: (.author.login // null), body}],"
                " comments_complete: (.comments.totalCount <= 100)}] end"
            ),
        ],
    )
)

_register(
    Op(
        name="advisory-view",
        params=("ghsa",),
        summary="Read one upstream GitHub Security Advisory.",
        build=lambda cfg, ghsa: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/security-advisories/{ghsa}",
        ],
    )
)

_register(
    Op(
        name="advisory-comments",
        params=("ghsa",),
        summary="Read every comment on one upstream GitHub Security Advisory (no confidential ones).",
        build=lambda cfg, ghsa: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/security-advisories/{ghsa}/comments",
            "--paginate",
        ],
    )
)

# ---- writes ---------------------------------------------------------------

_register(
    Op(
        name="issue-add-label",
        params=("number", "label"),
        writes=True,
        summary="Add one configured label to a tracker issue.",
        enums={"label": "labels"},
        build=lambda cfg, number, label: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--add-label",
            label,
        ],
    )
)

_register(
    Op(
        name="issue-remove-label",
        params=("number", "label"),
        writes=True,
        summary="Remove one configured label from a tracker issue.",
        enums={"label": "labels"},
        build=lambda cfg, number, label: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--remove-label",
            label,
        ],
    )
)

_register(
    Op(
        name="issue-set-milestone",
        params=("number", "milestone"),
        writes=True,
        summary="Assign a configured milestone to a tracker issue.",
        enums={"milestone": "milestones"},
        build=lambda cfg, number, milestone: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--milestone",
            milestone,
        ],
    )
)

_register(
    Op(
        name="issue-add-assignee",
        params=("number", "login"),
        writes=True,
        summary="Assign a tracker issue to a roster member.",
        enums={"login": "assignees"},
        build=lambda cfg, number, login: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--add-assignee",
            login,
        ],
    )
)

_register(
    Op(
        name="issue-remove-assignee",
        params=("number", "login"),
        writes=True,
        summary="Unassign a roster member from a tracker issue.",
        enums={"login": "assignees"},
        build=lambda cfg, number, login: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--remove-assignee",
            login,
        ],
    )
)

_register(
    Op(
        name="issue-comment",
        params=("number", "body"),
        writes=True,
        summary="Post a comment on a tracker issue from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "issue",
            "comment",
            number,
            "--repo",
            _tracker(cfg),
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="advisory-comment",
        params=("ghsa", "body"),
        writes=True,
        summary="Post a regular comment, which the reporter sees, on an upstream GitHub Security Advisory.",
        body_files=("body",),
        build=lambda cfg, ghsa, body: [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{_upstream(cfg)}/security-advisories/{ghsa}/comments",
            "-F",
            f"body=@{body}",
        ],
    )
)

_register(
    Op(
        name="issue-edit-body",
        params=("number", "body"),
        writes=True,
        summary="Replace a tracker issue's body from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="issue-edit-title",
        params=("number", "title"),
        writes=True,
        summary="Replace a tracker issue's title.",
        build=lambda cfg, number, title: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _tracker(cfg),
            "--title",
            title,
        ],
    )
)

_register(
    Op(
        name="milestone-create",
        params=("milestone",),
        writes=True,
        summary="Create a configured milestone on the tracker.",
        enums={"milestone": "milestones"},
        build=lambda cfg, milestone: [
            "gh",
            "api",
            f"repos/{_tracker(cfg)}/milestones",
            "-f",
            f"title={milestone}",
        ],
    )
)

_register(
    Op(
        name="issue-close",
        params=("number", "reason"),
        writes=True,
        summary="Close a tracker issue with a configured reason.",
        enums={"reason": "close_reasons"},
        build=lambda cfg, number, reason: [
            "gh",
            "issue",
            "close",
            number,
            "--repo",
            _tracker(cfg),
            "--reason",
            reason,
        ],
    )
)

_register(
    Op(
        name="issue-reopen",
        params=("number",),
        writes=True,
        summary="Reopen a tracker issue.",
        build=lambda cfg, number: ["gh", "issue", "reopen", number, "--repo", _tracker(cfg)],
    )
)


def _issue_create_labeled(cfg: dict[str, str], title: str, body: str, labels: str) -> list[str]:
    """Create a tracker with policy-approved labels in the same API request."""
    tracker = _tracker(cfg)
    allowed = cast(object, cfg.get("labels"))
    if not isinstance(allowed, (list, dict)):
        raise ParamError("issue-create-labeled requires configured labels")

    try:
        selected = json.loads(labels)
    except (ValueError, TypeError) as exc:
        raise ParamError("labels must be a JSON array") from exc

    if (
        not isinstance(selected, list)
        or not 1 <= len(selected) <= 20
        or any(not isinstance(label, str) for label in selected)
    ):
        raise ParamError("labels must be a non-empty JSON array of up to 20 strings")

    if len(selected) != len(set(selected)):
        raise ParamError("duplicate labels are not allowed")

    # Every offending label at once, so the user decides about all of them in one ask.
    unlisted = [label for label in selected if label not in allowed]
    if unlisted and not all(plain_value(label) for label in unlisted):
        raise ParamError("labels contain a value not approved by policy, and not a plain name")
    if unlisted:
        raise UnlistedValue(
            operation="issue-create-labeled",
            parameter="labels",
            key="labels",
            values=unlisted,
            detail="labels contain a value not approved by policy",
        )

    argv = [
        "gh",
        "api",
        f"repos/{tracker}/issues",
        "--method",
        "POST",
        "-f",
        f"title={title}",
        "-F",
        "body=@-",
    ]
    for label in selected:
        argv.extend(["-f", f"labels[]={label}"])

    argv.extend(
        [
            "--jq",
            "{number: .number, node_id: .node_id, url: .html_url}",
        ]
    )
    return argv


_register(
    Op(
        name="issue-create",
        params=("title", "body"),
        writes=True,
        summary="Create a tracker issue; title as one validated line, body on stdin.",
        body_files=("body",),
        # `gh issue create` has no --title-file, so the title rides in argv as one
        # validated `-f` value — never a shell word, so its punctuation is inert —
        # and `-F body=@-` takes the body from stdin. `gh api` also skips the issue
        # form, so required form fields do not block an import.
        build=lambda cfg, title, body: [
            "gh",
            "api",
            f"repos/{_tracker(cfg)}/issues",
            "--method",
            "POST",
            "-f",
            f"title={title}",
            "-F",
            "body=@-",
            "--jq",
            "{number: .number, url: .html_url}",
        ],
    )
)

_register(
    Op(
        name="issue-create-labeled",
        params=("title", "body", "labels"),
        writes=True,
        summary="Create a GitHub tracker with policy-approved labels atomically.",
        body_files=("body",),
        title_files=("title",),
        build=_issue_create_labeled,
    )
)


_register(
    Op(
        name="issue-search",
        params=("query",),
        summary="Search tracker issues (open and closed) for plain words.",
        build=lambda cfg, query: [
            "gh",
            "search",
            "issues",
            "--repo",
            _tracker(cfg),
            "--limit",
            "100",
            "--json",
            "number,title,state,labels,updatedAt,url",
            # End of options: every word is a positional, whatever it looks like.
            # One word per argv element: `gh` quotes an element that holds a
            # space, which would turn "a b" into an exact-phrase search and
            # miss a title that has both words apart. `query()` has already
            # refused `:`, so no word can be a qualifier.
            "--",
            *query.split(),
        ],
    )
)


def _not_on_github(op: str, reason: str) -> Callable[..., list[str]]:
    def _build(cfg: dict[str, str], **_params: str) -> list[str]:
        _tracker(cfg)
        raise ParamError(f"{op!r} is not applicable on the github tracker: {reason}")

    return _build


_register(
    Op(
        name="issue-body",
        params=("number",),
        backend="tracker-cli",
        summary="Print a non-GitHub tracker issue's body as markdown sections (for generate-cve-json --stdin).",
        build=_not_on_github("issue-body", "generate-cve-json reads the GitHub issue itself"),
    )
)

_register(
    Op(
        name="issue-attach",
        params=("number", "file", "attachment"),
        backend="tracker-cli",
        writes=True,
        summary="Attach a workspace file to a non-GitHub tracker issue under a plain name.",
        body_files=("file",),
        build=_not_on_github("issue-attach", "use generate-cve-json --attach"),
    )
)

_register(
    Op(
        name="issue-add-link",
        params=("number", "thread", "title"),
        backend="tracker-cli",
        writes=True,
        summary="Add a web link to a mailing-list thread on lists.apache.org to a tracker issue (Jira only).",
        build=_not_on_github(
            "issue-add-link", "GitHub issues have no web-link field; mention the URL in a comment"
        ),
    )
)

_register(
    Op(
        name="issue-list-fix-version",
        params=("state", "milestone"),
        backend="tracker-cli",
        summary="List tracker issues in a given state that carry one configured fix version (Jira only).",
        enums={"state": "issue_states", "milestone": "milestones"},
        build=_not_on_github(
            "issue-list-fix-version", "GitHub issues have one milestone; use issue-list and filter"
        ),
    )
)

_register(
    Op(
        name="tracker-doctor",
        params=(),
        backend="tracker-cli",
        summary="Check the non-GitHub security tracker's setup (local-files or jira).",
        build=_not_on_github(
            "tracker-doctor", "check it with `gh api repos/<tracker> --jq .name` and the collaborator roster"
        ),
    )
)

_register(
    Op(
        name="tracker-pending",
        backend="tracker-cli",
        params=(),
        summary="List tracker changes not yet committed (local-files tracker only).",
        build=_not_on_github("tracker-pending", "its writes are visible as soon as they return"),
    )
)

_register(
    Op(
        name="tracker-publish",
        backend="tracker-cli",
        params=("message",),
        writes=True,
        tracker_entry=True,
        summary="Commit the tracker folder and push (local-files tracker only); message on stdin.",
        body_files=("message",),
        build=_not_on_github("tracker-publish", "its writes are visible as soon as they return"),
    )
)

_register(
    Op(
        name="comment-update",
        params=("comment_id", "body"),
        writes=True,
        summary="Rewrite one existing tracker comment (the rollup upsert).",
        body_files=("body",),
        build=lambda cfg, comment_id, body: [
            "gh",
            "api",
            "-X",
            "PATCH",
            f"repos/{_tracker(cfg)}/issues/comments/{comment_id}",
            "-F",
            f"body=@{body}",
        ],
    )
)

#: The tracker issue's node id and its items on any project, archived included;
#: the jq filter below keeps only the configured board's item. `{area}` is
#: empty unless the policy configures an Area or Product field.
_BOARD_ITEM_QUERY = (
    "query($owner:String!,$name:String!,$n:Int!){{repository(owner:$owner,name:$name){{"
    "issue(number:$n){{id projectItems(first:20,includeArchived:true){{nodes{{"
    "id isArchived project{{id}} {area}"
    'fieldValueByName(name:"Status"){{... on ProjectV2ItemFieldSingleSelectValue{{name}}}}}}}}}}}}}}'
)


def _board_item_argv(cfg: dict[str, str], number: str) -> list[str]:
    owner, name = _tracker(cfg).split("/", 1)
    board = _board(cfg)
    jq = (
        ".data.repository.issue as $i | {node_id: $i.id, item: ("
        f'[$i.projectItems.nodes[] | select(.project.id == "{board}") '
        "| {item_id: .id, status: (.fieldValueByName.name // null), archived: .isArchived"
        f"{_lane_jq(cfg)}}}]"
        " | first // null)}"
    )
    return [
        "gh",
        "api",
        "graphql",
        "-F",
        f"owner={owner}",
        "-F",
        f"name={name}",
        "-F",
        f"n={number}",
        "-f",
        f"query={_BOARD_ITEM_QUERY.format(area=_lane_query_part(cfg))}",
        "--jq",
        jq,
    ]


_register(
    Op(
        name="board-item",
        params=("number",),
        summary="One tracker issue's node id and its item on the project board (id, Status column, archived), or null.",
        build=_board_item_argv,
    )
)

#: Every item on the board, every page: what it is and where it comes from,
#: so a sweep can archive anything that is not a security tracker.
_BOARD_ITEMS_QUERY = (
    "query($board:ID!,$endCursor:String){{node(id:$board){{... on ProjectV2{{"
    "items(first:100,after:$endCursor){{pageInfo{{hasNextPage endCursor}} nodes{{"
    "id isArchived type {area}content{{"
    "... on Issue{{number state repository{{nameWithOwner}} labels(first:30){{nodes{{name}}}}}} "
    "... on PullRequest{{number state repository{{nameWithOwner}}}}}} "
    'fieldValueByName(name:"Status"){{... on ProjectV2ItemFieldSingleSelectValue{{name}}}}}}}}}}}}}}'
)


def _board_items_jq(cfg: dict[str, str]) -> str:
    return (
        ".data.node.items.nodes[] | select(.isArchived | not) | "
        "{item_id: .id, type: .type, repo: (.content.repository.nameWithOwner // null), "
        "number: (.content.number // null), state: (.content.state // null), "
        "labels: [.content.labels.nodes[]?.name], status: (.fieldValueByName.name // null)"
        f"{_lane_jq(cfg)}}}"
    )


_register(
    Op(
        name="board-items",
        params=(),
        summary="Every item on the project board, one JSON line each: type, repository, number, state, labels, column.",
        build=lambda cfg: [
            "gh",
            "api",
            "graphql",
            "--paginate",
            "-F",
            f"board={_board(cfg)}",
            "-f",
            f"query={_BOARD_ITEMS_QUERY.format(area=_lane_query_part(cfg))}",
            "--jq",
            _board_items_jq(cfg),
        ],
    )
)

_register(
    Op(
        name="board-add-item",
        params=("content_id",),
        writes=True,
        summary="Add an issue or PR to the project board, returning its item id.",
        build=lambda cfg, content_id: [
            "gh",
            "api",
            "graphql",
            "-F",
            f"project={_board(cfg)}",
            "-F",
            f"content={content_id}",
            "-f",
            (
                "query=mutation($project:ID!,$content:ID!)"
                "{addProjectV2ItemById(input:{projectId:$project,contentId:$content})"
                "{item{id}}}"
            ),
        ],
    )
)

_register(
    Op(
        name="board-archive-item",
        params=("item_id",),
        writes=True,
        summary="Archive a project-board item, removing it from the board view.",
        build=lambda cfg, item_id: [
            "gh",
            "api",
            "graphql",
            "-F",
            f"project={_board(cfg)}",
            "-F",
            f"item={item_id}",
            "-f",
            (
                "query=mutation($project:ID!,$item:ID!)"
                "{archiveProjectV2Item(input:{projectId:$project,itemId:$item})"
                "{item{id}}}"
            ),
        ],
    )
)

_register(
    Op(
        name="milestone-close",
        params=("number",),
        writes=True,
        summary="Close a tracker milestone by number.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_tracker(cfg)}/milestones/{number}",
            "-X",
            "PATCH",
            "-f",
            "state=closed",
        ],
    )
)

_register(
    Op(
        name="board-set-status",
        params=("item_id", "column"),
        writes=True,
        summary="Move a project-board item to a configured column.",
        enums={"column": "board_columns"},
        build=lambda cfg, item_id, column: [
            "gh",
            "api",
            "graphql",
            "-F",
            f"project={_board(cfg)}",
            "-F",
            f"item={item_id}",
            "-F",
            f"field={cfg['board_status_field_id']}",
            "-F",
            f"option={cfg['board_columns'][column]}",
            "-f",
            (
                "query=mutation($project:ID!,$item:ID!,$field:ID!,$option:String!)"
                "{updateProjectV2ItemFieldValue(input:{projectId:$project,itemId:$item,"
                "fieldId:$field,value:{singleSelectOptionId:$option}}){projectV2Item{id}}}"
            ),
        ],
    )
)

_register(
    Op(
        name="board-set-area",
        params=("item_id", "area"),
        writes=True,
        summary="Set a project-board item's Area to a configured area.",
        enums={"area": "board_areas"},
        build=lambda cfg, item_id, area: _set_lane_argv(cfg, "area", item_id, area),
    )
)

_register(
    Op(
        name="board-set-product",
        params=("item_id", "product"),
        writes=True,
        summary="Set a project-board item's Product to a configured product.",
        enums={"product": "board_products"},
        build=lambda cfg, item_id, product: _set_lane_argv(cfg, "product", item_id, product),
    )
)

_register(
    Op(
        name="board-clear-field",
        params=("item_id", "board_field"),
        writes=True,
        summary="Clear a project-board item's Status, Area or Product (a field the policy configures).",
        build=lambda cfg, item_id, board_field: [
            "gh",
            "api",
            "graphql",
            "-F",
            f"project={_board(cfg)}",
            "-F",
            f"item={item_id}",
            "-F",
            f"field={_board_field_id(cfg, board_field)}",
            "-f",
            _CLEAR_FIELD_QUERY,
        ],
    )
)


# ---- pull-request family ---------------------------------------------------
#
# The catalogue above is issue-shaped because the security lifecycle is where
# the sweep volume first showed up. PR management makes the same shape of many
# small forge writes, so it gets the same treatment.
#
# One operation is deliberately absent: there is no `pr-merge`. Merging is the
# framework's deliberately-deferred Agentic Autonomous mode — `quick-merge`
# prints a merge command for the maintainer to run rather than merging itself —
# and adding a vetted merge op would quietly hand the agent the one capability
# the surrounding design withholds. Widening the catalogue must not widen the
# posture.

_register(
    Op(
        name="pr-list",
        params=("state",),
        summary="List upstream PRs in a given state.",
        enums={"state": "pr_states"},
        build=lambda cfg, state: [
            "gh",
            "pr",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            state,
            "--limit",
            "1000",
            "--json",
            (
                "number,title,state,isDraft,author,labels,milestone,updatedAt,"
                "createdAt,reviewDecision,mergeable,headRefName,baseRefName"
            ),
        ],
    )
)

_register(
    Op(
        name="pr-list-milestone",
        params=("milestone", "base"),
        summary="List upstream PRs merged into a base branch under a configured milestone, oldest merge first.",
        enums={"milestone": "milestones"},
        build=lambda cfg, milestone, base: [
            "gh",
            "pr",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            "merged",
            "--base",
            base,
            "--search",
            f'milestone:"{milestone}"',
            "--limit",
            "1000",
            "--json",
            "number,title,mergeCommit,mergedAt,labels",
            "--jq",
            "sort_by(.mergedAt)",
        ],
    )
)

_register(
    Op(
        name="repo-milestone-list",
        params=(),
        summary="List the upstream repository's milestones (open and closed).",
        build=lambda cfg: ["gh", "api", f"repos/{_upstream(cfg)}/milestones?state=all", "--paginate"],
    )
)

_register(
    Op(
        name="repo-issue-list-unassigned",
        params=(),
        summary="List open upstream issues with no milestone assigned.",
        build=lambda cfg: [
            "gh",
            "issue",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            "open",
            "--search",
            "no:milestone",
            "--limit",
            "1000",
            "--json",
            "number,title,state,labels,milestone,updatedAt,author,url",
        ],
    )
)

_register(
    Op(
        name="repo-pr-list-unassigned",
        params=("state",),
        summary="List upstream PRs in the requested state with no milestone assigned.",
        enums={"state": "pr_states"},
        build=lambda cfg, state: [
            "gh",
            "pr",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            state,
            "--search",
            "no:milestone",
            "--limit",
            "1000",
            "--json",
            (
                "number,title,state,isDraft,author,labels,milestone,mergedAt,"
                "updatedAt,url,headRefName,baseRefName,closingIssuesReferences"
            ),
        ],
    )
)

_register(
    Op(
        name="pr-diff",
        params=("number",),
        summary="Read one upstream PR's diff.",
        build=lambda cfg, number: ["gh", "pr", "diff", number, "--repo", _upstream(cfg)],
    )
)

_register(
    Op(
        name="pr-comments",
        params=("number",),
        summary="Read every issue-level comment on one upstream PR.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/issues/{number}/comments",
            "--paginate",
        ],
    )
)

_register(
    Op(
        name="pr-reviews",
        params=("number",),
        summary="Read the submitted reviews on one upstream PR.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/pulls/{number}/reviews",
            "--paginate",
        ],
    )
)

# ---- code-review reads -----------------------------------------------------
#
# What `pr-management-code-review` needs before it can draft anything. Every
# operation here is a read; the three review *submissions* it ends with
# (`pr-review-approve` / `-request-changes` / `-comment`) are writes and stay
# behind `vetted-op`'s confirmation, below.
#
# The searches are the interesting case. Free-text `gh search prs` stays out of
# the catalogue for the reason given at the foot of this file — a query with no
# fixed shape is the surface this dispatcher exists to remove. These three are
# not that: the qualifier is baked into the builder, the repository comes from
# policy, and the only parameter is a login or a team slug. A caller chooses
# *whose* queue to read, never *what* to ask.

_register(
    Op(
        name="viewer",
        params=(),
        summary="Read the authenticated login (whose review queue to resolve).",
        build=lambda cfg: ["gh", "api", "user", "--jq", ".login"],
    )
)

_register(
    Op(
        name="upstream-permission",
        params=("login",),
        summary="Read one user's permission level on the upstream repo.",
        build=lambda cfg, login: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/collaborators/{login}/permission",
            "--jq",
            ".permission",
        ],
    )
)

_register(
    Op(
        name="pr-review-context",
        params=("number",),
        summary="Read everything the review pass needs about one upstream PR, as JSON.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            (
                "number,title,url,state,isDraft,body,author,createdAt,updatedAt,"
                "baseRefName,headRefName,headRefOid,labels,milestone,files,commits,"
                "additions,deletions,changedFiles,reviewDecision,reviewRequests,"
                "reviews,comments,mergeable,mergeStateStatus,statusCheckRollup"
            ),
        ],
    )
)

_register(
    Op(
        name="pr-files",
        params=("number",),
        summary="List the paths one upstream PR touches (the touching-mine intersection).",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            "files",
            "--jq",
            ".files[].path",
        ],
    )
)

_register(
    Op(
        name="pr-list-label",
        params=("label",),
        summary="List open upstream PRs carrying one configured label (the `ready` queue).",
        enums={"label": "upstream_labels"},
        build=lambda cfg, label: [
            "gh",
            "pr",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            "open",
            "--label",
            label,
            "--limit",
            "100",
            "--json",
            (
                "number,title,state,isDraft,author,labels,updatedAt,createdAt,"
                "reviewDecision,reviewRequests,baseRefName"
            ),
        ],
    )
)

#: Search qualifier -> the summary for the operation built around it. The
#: qualifier is fixed per operation; only its value is a parameter.
_PR_SEARCHES: dict[str, tuple[str, str]] = {
    "review-requested": (
        "pr-search-review-requested",
        "Open upstream PRs with a review requested from one user.",
    ),
    "mentions": (
        "pr-search-mentions",
        "Open upstream PRs mentioning one user.",
    ),
    "reviewed-by": (
        "pr-search-reviewed-by",
        "Open upstream PRs one user has already reviewed.",
    ),
}

_SEARCH_FIELDS = "number,title,author,authorAssociation,labels,url,updatedAt,createdAt,isDraft,state"


def _pr_search_builder(qualifier: str) -> Callable[..., list[str]]:
    def build(cfg: dict[str, str], login: str) -> list[str]:
        return [
            "gh",
            "search",
            "prs",
            "--repo",
            _upstream(cfg),
            "--state",
            "open",
            f"--{qualifier}",
            login,
            "--sort",
            "updated",
            "--order",
            "desc",
            "--limit",
            "50",
            "--json",
            _SEARCH_FIELDS,
        ]

    return build


for _qualifier, (_op_name, _summary) in _PR_SEARCHES.items():
    _register(
        Op(
            name=_op_name,
            params=("login",),
            summary=_summary,
            build=_pr_search_builder(_qualifier),
        )
    )

_register(
    Op(
        name="pr-search-team-review-requested",
        params=("team",),
        summary="Open upstream PRs with a review requested from one team in the upstream org.",
        build=lambda cfg, team: [
            "gh",
            "search",
            "prs",
            "--repo",
            _upstream(cfg),
            "--state",
            "open",
            # `gh search prs` has no --team-review-requested; --review-requested
            # accepts a user *or* an "<org>/<team>" slug.
            "--review-requested",
            f"{_owner_name(_upstream(cfg))[0]}/{team}",
            "--sort",
            "updated",
            "--order",
            "desc",
            "--limit",
            "50",
            "--json",
            _SEARCH_FIELDS,
        ],
    )
)

_register(
    Op(
        name="commits-by-path",
        params=("path",),
        summary="Read the recent commit authors for one upstream path (reviewer suggestions).",
        build=lambda cfg, path: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/commits",
            "-X",
            "GET",
            "-F",
            f"path={path}",
            "-F",
            "per_page=30",
            "--jq",
            ".[].author.login",
        ],
    )
)


_register(
    Op(
        name="pr-comment",
        params=("number", "body"),
        writes=True,
        summary="Post a comment on an upstream PR from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "pr",
            "comment",
            number,
            "--repo",
            _upstream(cfg),
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="pr-add-label",
        params=("number", "label"),
        writes=True,
        summary="Add a configured label to an upstream PR.",
        enums={"label": "upstream_labels"},
        build=lambda cfg, number, label: [
            "gh",
            "pr",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--add-label",
            label,
        ],
    )
)

_register(
    Op(
        name="pr-remove-label",
        params=("number", "label"),
        writes=True,
        summary="Remove a configured label from an upstream PR.",
        enums={"label": "upstream_labels"},
        build=lambda cfg, number, label: [
            "gh",
            "pr",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--remove-label",
            label,
        ],
    )
)

_register(
    Op(
        name="pr-set-milestone",
        params=("number", "milestone"),
        writes=True,
        summary="Set a configured milestone on an upstream PR.",
        enums={"milestone": "milestones"},
        build=lambda cfg, number, milestone: [
            "gh",
            "pr",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--milestone",
            milestone,
        ],
    )
)

_register(
    Op(
        name="pr-add-assignee",
        params=("number", "login"),
        writes=True,
        summary="Assign a configured user to an upstream PR.",
        enums={"login": "assignees"},
        build=lambda cfg, number, login: [
            "gh",
            "pr",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--add-assignee",
            login,
        ],
    )
)

_register(
    Op(
        name="pr-request-reviewer",
        params=("number", "login"),
        writes=True,
        summary="Request a review from a configured user on an upstream PR.",
        enums={"login": "assignees"},
        build=lambda cfg, number, login: [
            "gh",
            "pr",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--add-reviewer",
            login,
        ],
    )
)

_register(
    Op(
        name="pr-review-approve",
        params=("number", "head_sha", "body"),
        validators={"head_sha": full_commit},
        writes=True,
        summary="Submit an approving review of one commit of an upstream PR from a body file.",
        body_files=("body",),
        # The reviews endpoint, because `gh pr review` cannot name the commit
        # and approves whatever the head is by then.
        build=lambda cfg, number, head_sha, body: [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{_upstream(cfg)}/pulls/{number}/reviews",
            "-f",
            "event=APPROVE",
            "-f",
            f"commit_id={head_sha}",
            "-F",
            f"body=@{body}",
            "--jq",
            ".html_url",
        ],
    )
)

_register(
    Op(
        name="pr-review-request-changes",
        params=("number", "body"),
        writes=True,
        summary="Submit a request-changes review on an upstream PR from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "pr",
            "review",
            number,
            "--repo",
            _upstream(cfg),
            "--request-changes",
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="pr-review-comment",
        params=("number", "body"),
        writes=True,
        summary="Submit a non-blocking review comment on an upstream PR from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "pr",
            "review",
            number,
            "--repo",
            _upstream(cfg),
            "--comment",
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="pr-ready",
        params=("number",),
        writes=True,
        summary="Mark an upstream PR ready for review.",
        build=lambda cfg, number: ["gh", "pr", "ready", number, "--repo", _upstream(cfg)],
    )
)

_register(
    Op(
        name="pr-draft",
        params=("number",),
        writes=True,
        summary="Convert an upstream PR back to draft (triage's 'not ready' disposition).",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "ready",
            number,
            "--repo",
            _upstream(cfg),
            "--undo",
        ],
    )
)

_register(
    Op(
        name="pr-close",
        params=("number",),
        writes=True,
        summary="Close an upstream PR without merging.",
        build=lambda cfg, number: ["gh", "pr", "close", number, "--repo", _upstream(cfg)],
    )
)

_register(
    Op(
        name="pr-reopen",
        params=("number",),
        writes=True,
        summary="Reopen a closed upstream PR.",
        build=lambda cfg, number: ["gh", "pr", "reopen", number, "--repo", _upstream(cfg)],
    )
)

_register(
    Op(
        name="pr-update-branch",
        params=("number",),
        writes=True,
        summary="Update an upstream PR's branch from its base.",
        build=lambda cfg, number: [
            "gh",
            "pr",
            "update-branch",
            number,
            "--repo",
            _upstream(cfg),
        ],
    )
)

_register(
    Op(
        name="run-rerun-failed",
        params=("run_id",),
        writes=True,
        summary="Re-run the failed jobs of one upstream workflow run.",
        build=lambda cfg, run_id: [
            "gh",
            "run",
            "rerun",
            run_id,
            "--repo",
            _upstream(cfg),
            "--failed",
        ],
    )
)

_register(
    Op(
        name="run-rerun",
        params=("run_id",),
        writes=True,
        summary=(
            "Re-run every job of one upstream workflow run — for a run held in "
            "action_required that is not waiting for first-time-contributor approval, "
            "or a run PR triage cancelled to re-run from scratch."
        ),
        build=lambda cfg, run_id: [
            "gh",
            "run",
            "rerun",
            run_id,
            "--repo",
            _upstream(cfg),
        ],
    )
)

_register(
    Op(
        name="workflow-approve",
        params=("run_id",),
        writes=True,
        summary="Approve a pending first-time-contributor workflow run.",
        build=lambda cfg, run_id: [
            "gh",
            "api",
            "-X",
            "POST",
            f"repos/{_upstream(cfg)}/actions/runs/{run_id}/approve",
        ],
    )
)


# ---- upstream-issue family -------------------------------------------------
#
# The `issue-*` operations above address the *tracker* — the private repository
# the security lifecycle runs in. The issue family works on the project's own
# public issues, which is a different repository and therefore a different set
# of operations: `repo-` here means upstream, matching `repo-file`.
#
# Two shapes the family uses are deliberately absent:
#
#   * `gh search issues` — the search query is free text with no fixed shape, so
#     wrapping it would re-introduce the unbounded surface the catalogue exists
#     to remove.
#   * `gh issue create` / `gh pr create` — `gh` has `--body-file` but no
#     `--title-file`, so a title could only arrive as a free-text parameter.
#     Creation is also a genuinely novel action, which the spec's non-goals
#     already say keeps its confirmation.
#
# Both keep their `ask` rule. The catalogue covers the sweep, not everything.

_register(
    Op(
        name="repo-thread-view",
        params=("number",),
        summary="Read an upstream issue or PR's opening post and author association.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/issues/{number}",
            "--jq",
            (
                'if has("body") then {isPR:has("pull_request"),author:.user.login,authorType:.user.type,'
                'authorAssociation:.author_association,title,body,state} else error("missing body") end'
            ),
        ],
    )
)

_register(
    Op(
        name="repo-first-thread-by-author",
        params=("login",),
        summary="Read the author's earliest visible upstream issue or PR, open or closed.",
        build=lambda cfg, login: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/issues?creator={login}&state=all&sort=created&direction=asc&per_page=1",
            "--jq",
            (
                'if type == "array" and length == 1 then map({number,author:.user.login}) '
                'else error("invalid creator response") end'
            ),
        ],
    )
)

_register(
    Op(
        name="repo-issue-view",
        params=("number",),
        summary="Read one upstream issue as JSON.",
        build=lambda cfg, number: [
            "gh",
            "issue",
            "view",
            number,
            "--repo",
            _upstream(cfg),
            "--json",
            (
                "number,title,state,body,labels,milestone,assignees,author,url,"
                "createdAt,updatedAt,closedAt,comments"
            ),
        ],
    )
)

_register(
    Op(
        name="repo-issue-list",
        params=("state",),
        summary="List upstream issues in a given state.",
        enums={"state": "issue_states"},
        build=lambda cfg, state: [
            "gh",
            "issue",
            "list",
            "--repo",
            _upstream(cfg),
            "--state",
            state,
            "--limit",
            "1000",
            "--json",
            "number,title,state,labels,milestone,assignees,author,createdAt,updatedAt,closedAt",
        ],
    )
)

_register(
    Op(
        name="repo-issue-comments",
        params=("number",),
        summary="Read every comment on one upstream issue.",
        build=lambda cfg, number: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/issues/{number}/comments",
            "--paginate",
        ],
    )
)

_register(
    Op(
        name="repo-issue-comment",
        params=("number", "body"),
        writes=True,
        summary="Post a comment on an upstream issue from a body file.",
        body_files=("body",),
        build=lambda cfg, number, body: [
            "gh",
            "issue",
            "comment",
            number,
            "--repo",
            _upstream(cfg),
            "--body-file",
            body,
        ],
    )
)


def run_gh(
    argv: list[str], *, stdin: bytes | None = None, capture: bool = False, quiet: bool = False
) -> subprocess.CompletedProcess[bytes]:
    """
    Run one ``gh`` command the way the dispatcher runs a ``gh`` operation.

    No shell, the body (if any) on stdin, and the dispatcher's own environment, whose
    ``PATH`` ``programs.restrict_path`` has already reduced. A check an operation makes
    before it runs goes through here too, so it reaches the same host as the operation.
    """
    if argv[:1] != ["gh"]:
        raise ParamError(f"run_gh runs gh only, not {argv[:1]!r}")
    kwargs: dict[str, Any] = {"check": False, "input": stdin}
    if capture:
        kwargs["stdout"] = subprocess.PIPE
    if quiet:
        kwargs["stderr"] = subprocess.DEVNULL
    return subprocess.run(argv, **kwargs)


def _asf_sub_issue_numbers() -> set[str]:
    """
    The current sub-issues of the allowlist's tracking issue, read through ``gh``.

    Any failure to read or parse refuses: an unknown list never admits an issue.
    """
    argv = [
        "gh",
        "api",
        f"repos/{ASF_ALLOWLIST_REPO}/issues/{ASF_ALLOWLIST_ISSUE}/sub_issues",
        "--paginate",
        "--jq",
        ".[].number",
    ]
    done = run_gh(argv, capture=True, quiet=True)
    if done.returncode != 0:
        raise ParamError(f"could not list the sub-issues of {ASF_ALLOWLIST_REPO}#{ASF_ALLOWLIST_ISSUE}")
    return {line.strip() for line in done.stdout.decode("utf-8", "replace").splitlines() if line.strip()}


def asf_sub_issue(value: str) -> str:
    """An issue number that is a current sub-issue of apache/infrastructure-actions#666."""
    checked = number(value)
    if checked not in _asf_sub_issue_numbers():
        raise ParamError(
            f"issue {checked} is not a current sub-issue of {ASF_ALLOWLIST_REPO}#{ASF_ALLOWLIST_ISSUE}"
        )
    return checked


def _check_asf_report_body(body: bytes, params: dict[str, str]) -> None:
    """The body's first line has to be the marker for the repository this policy serves."""
    expected = f"{ASF_REPORT_MARKER} {_upstream(params)} -->"
    first = body.split(b"\n", 1)[0].removesuffix(b"\r").decode("utf-8", "replace")
    if first != expected:
        raise ParamError(f"the comment's first line must be exactly {expected!r}, got {first[:120]!r}")


_register(
    Op(
        name="asf-allowlist-report",
        params=("sub_issue", "body"),
        writes=True,
        summary=(
            "Post Magpie's H-ASF-06 report on a sub-issue of apache/infrastructure-actions#666 "
            "from a body file whose first line names the upstream repo."
        ),
        validators={"sub_issue": asf_sub_issue},
        body_files=("body",),
        check_body=_check_asf_report_body,
        build=lambda cfg, sub_issue, body: [
            "gh",
            "issue",
            "comment",
            sub_issue,
            "--repo",
            ASF_ALLOWLIST_REPO,
            "--body-file",
            body,
        ],
    )
)

_register(
    Op(
        name="repo-issue-add-label",
        params=("number", "label"),
        writes=True,
        summary="Add a configured label to an upstream issue.",
        enums={"label": "upstream_labels"},
        build=lambda cfg, number, label: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--add-label",
            label,
        ],
    )
)

_register(
    Op(
        name="repo-issue-remove-label",
        params=("number", "label"),
        writes=True,
        summary="Remove a configured label from an upstream issue.",
        enums={"label": "upstream_labels"},
        build=lambda cfg, number, label: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--remove-label",
            label,
        ],
    )
)

_register(
    Op(
        name="repo-issue-set-milestone",
        params=("number", "milestone"),
        writes=True,
        summary="Set a configured milestone on an upstream issue.",
        enums={"milestone": "milestones"},
        build=lambda cfg, number, milestone: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--milestone",
            milestone,
        ],
    )
)

_register(
    Op(
        name="repo-issue-add-assignee",
        params=("number", "login"),
        writes=True,
        summary="Assign a configured user to an upstream issue.",
        enums={"login": "assignees"},
        build=lambda cfg, number, login: [
            "gh",
            "issue",
            "edit",
            number,
            "--repo",
            _upstream(cfg),
            "--add-assignee",
            login,
        ],
    )
)

_register(
    Op(
        name="repo-issue-close",
        params=("number", "reason"),
        writes=True,
        summary="Close an upstream issue with a configured reason.",
        enums={"reason": "close_reasons"},
        build=lambda cfg, number, reason: [
            "gh",
            "issue",
            "close",
            number,
            "--repo",
            _upstream(cfg),
            "--reason",
            reason,
        ],
    )
)

_register(
    Op(
        name="repo-issue-reopen",
        params=("number",),
        writes=True,
        summary="Reopen an upstream issue (the stale-sweep reversal).",
        build=lambda cfg, number: [
            "gh",
            "issue",
            "reopen",
            number,
            "--repo",
            _upstream(cfg),
        ],
    )
)


# ---- repo health, releases, and people -------------------------------------
#
# The remaining families are overwhelmingly *read* surfaces: a licence audit
# walks the tree, a release check reads what is published, a contributor
# assessment reads a public profile.
#
# What is deliberately absent here is larger than what is present:
#
#   * `gh release create` / `upload` / `edit` / `delete` — publishing and
#     deleting releases. Releases are vote-gated and maintainer-driven in this
#     framework; a vetted delete would hand the agent an irreversible action the
#     surrounding process deliberately keeps in human hands. Same reasoning as
#     the absent `pr-merge`.
#   * *Free-text* `gh search issues` / `prs`, and the GraphQL `search(...)`
#     connection that contributor-growth leans on — a query with no fixed shape
#     is exactly the surface this dispatcher exists to remove. The four
#     `pr-search-*` operations above are not an exception to that: each one
#     hard-codes its qualifier in the builder and takes a single validated
#     login or team slug, so a caller picks *whose* queue to read and never
#     what to ask.
#
#     `issue-search`, `repo-pr-search`, `repo-issue-search` and
#     `repo-code-search` are the bounded exceptions. Each pins its repository
#     from policy and takes one `query`
#     that the `query()` validator reduces to plain words: one line, at most
#     200 characters, no `:` (so no `repo:` / `org:` / `is:` qualifier can
#     re-aim or reshape it), no `(` `)` or uppercase `OR` / `AND` / `NOT` (so no
#     clause can be set apart from the pinned `repo:`), no leading `-`, and
#     passed after `--` so it is never read as a flag. Such a query can only narrow a search of the pinned
#     repository. They exist so a read-only gatherer can answer "was this
#     already fixed upstream?" without falling back to a raw `gh search`
#     outside the dispatcher.
#   * `gh run download` — writes artifacts to local disk rather than to the
#     forge. That is a different risk class (filesystem paths, archive
#     extraction) and does not belong behind a forge dispatcher.
#   * `gh repo clone` / `fork` / `create` — novel actions, which the spec's
#     non-goals already say keep their confirmation.

_register(
    Op(
        name="repo-view",
        params=(),
        summary="Read upstream repository metadata.",
        build=lambda cfg: [
            "gh",
            "repo",
            "view",
            _upstream(cfg),
            "--json",
            (
                "name,owner,description,defaultBranchRef,licenseInfo,isArchived,"
                "visibility,pushedAt,repositoryTopics"
            ),
        ],
    )
)

_register(
    Op(
        name="repo-tree",
        params=("ref",),
        summary="List every upstream path at a ref (the licence/compliance walk).",
        build=lambda cfg, ref: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/git/trees/{ref}",
            # See the note on `repo-file`: fields without an explicit -X make
            # `gh api` POST.
            "-X",
            "GET",
            "-f",
            "recursive=1",
            "--jq",
            # A recursive tree over a large repository comes back with
            # `truncated: true` and a partial `tree`. Projecting straight to
            # paths drops that flag, so a caller cannot tell a complete listing
            # from a partial one and reads the gap as "those paths do not
            # exist". Fail loudly instead of answering with half a tree.
            (
                'if .truncated then error("repo-tree: the GitHub API truncated '
                "this tree; the listing is incomplete. Walk the tree level by "
                'level instead of relying on recursive=1.") else .tree[].path end'
            ),
        ],
    )
)

_register(
    Op(
        name="repo-pr-search",
        params=("query",),
        summary="Search upstream pull requests (open and closed) for plain words.",
        build=lambda cfg, query: [
            "gh",
            "search",
            "prs",
            "--repo",
            _upstream(cfg),
            "--limit",
            "100",
            "--json",
            "number,title,state,author,closedAt,updatedAt,url",
            # End of options: every word is a positional, whatever it looks like.
            # One word per argv element: `gh` quotes an element that holds a
            # space, which would turn "a b" into an exact-phrase search and
            # miss a title that has both words apart. `query()` has already
            # refused `:`, so no word can be a qualifier.
            "--",
            *query.split(),
        ],
    )
)

_register(
    Op(
        name="repo-issue-search",
        params=("query",),
        summary="Search upstream issues (open and closed, no pull requests) for plain words.",
        build=lambda cfg, query: [
            "gh",
            "search",
            "issues",
            "--repo",
            _upstream(cfg),
            "--limit",
            "100",
            "--json",
            "number,title,state,author,closedAt,updatedAt,url",
            # As `repo-pr-search`: options end here and each word is its own
            # positional. `gh search issues` leaves pull requests out unless
            # `--include-prs` is passed, which no word can become.
            "--",
            *query.split(),
        ],
    )
)

_register(
    Op(
        name="repo-code-search",
        params=("query",),
        summary="Search upstream code on the default branch for plain words (paths only).",
        build=lambda cfg, query: [
            "gh",
            "search",
            "code",
            "--repo",
            _upstream(cfg),
            "--limit",
            "100",
            "--json",
            "path,url",
            # End of options: every word is a positional, whatever it looks like.
            # One word per argv element: `gh` quotes an element that holds a
            # space, which would turn "a b" into an exact-phrase search and
            # miss a title that has both words apart. `query()` has already
            # refused `:`, so no word can be a qualifier.
            "--",
            *query.split(),
        ],
    )
)

_register(
    Op(
        name="run-list",
        params=(),
        summary="List recent upstream workflow runs.",
        build=lambda cfg: [
            "gh",
            "run",
            "list",
            "--repo",
            _upstream(cfg),
            "--limit",
            "100",
            "--json",
            "databaseId,workflowName,headBranch,event,status,conclusion,createdAt",
        ],
    )
)

_register(
    Op(
        name="run-view",
        params=("run_id",),
        summary="Read one upstream workflow run, with its jobs.",
        build=lambda cfg, run_id: [
            "gh",
            "run",
            "view",
            run_id,
            "--repo",
            _upstream(cfg),
            "--json",
            "databaseId,workflowName,headSha,status,conclusion,createdAt,jobs",
        ],
    )
)

_register(
    Op(
        name="release-list",
        params=(),
        summary="List upstream releases.",
        build=lambda cfg: [
            "gh",
            "release",
            "list",
            "--repo",
            _upstream(cfg),
            "--limit",
            "100",
            "--json",
            "tagName,name,isDraft,isPrerelease,publishedAt",
        ],
    )
)

_register(
    Op(
        name="release-view",
        params=("ref",),
        summary="Read one upstream release by tag.",
        build=lambda cfg, ref: [
            "gh",
            "release",
            "view",
            ref,
            "--repo",
            _upstream(cfg),
            "--json",
            "tagName,name,body,isDraft,isPrerelease,publishedAt,assets",
        ],
    )
)

_register(
    Op(
        name="user-profile",
        params=("login",),
        summary="Read one public GitHub profile (contributor assessment).",
        build=lambda cfg, login: ["gh", "api", f"users/{login}"],
    )
)


# ---- allowlisted GraphQL ---------------------------------------------------
#
# `gh api graphql` is the widest surface `gh` offers, and the two calls the PR
# skills actually make are narrow and repeated. Rather than exposing a generic
# escape hatch, each document in QUERIES_DIR is registered as its own operation
# taking only the variables it needs. The query text is never a parameter, and
# owner/name come from policy, so a named query cannot be re-aimed.

#: Query name -> the parameters it accepts, beyond the policy-supplied owner/repo.
GRAPHQL_QUERIES: dict[str, tuple[str, ...]] = {
    "pr-liveness": ("number",),
    "pr-review-threads": ("number",),
    "pr-triage-one": ("number",),
    "main-recent-failures": (),
    "pr-triage-preflight": (),
}

#: Documents whose single top-level connection is paginated with `--paginate --slurp`.
PAGINATED_QUERIES: frozenset[str] = frozenset({"pr-triage-preflight"})

#: Documents registered by their own builders rather than through
#: GRAPHQL_QUERIES, because they take no upstream owner/repo variables (a
#: search string, or the tracker's owner/repo: `ops_tracker_scans`), or because
#: their raw output must not reach the caller (`release-plan-issue`, which
#: `ops_report_store` renders to the plan's fields).
SEARCH_DOCUMENTS: frozenset[str] = frozenset(
    {
        "pr-triage-search",
        "pr-stats-open",
        "pr-stats-closed-page",
        "pr-stats-closed-search",
        "release-plan-issue",
    }
)


def _graphql_builder(query: str) -> Callable[..., list[str]]:
    def build(cfg: dict[str, str], **params: str) -> list[str]:
        owner, name = _owner_name(_upstream(cfg))
        argv = [
            "gh",
            "api",
            "graphql",
            "-F",
            f"owner={owner}",
            "-F",
            f"repo={name}",
            "-F",
            f"query=@{query_name(query)}",
        ]
        for key, value in params.items():
            argv += ["-F", f"{key}={value}"]
        if query in PAGINATED_QUERIES:
            argv[3:3] = ["--paginate", "--slurp"]
        return argv

    return build


for _query, _params in GRAPHQL_QUERIES.items():
    _register(
        Op(
            name=f"gql-{_query}",
            params=_params,
            summary=f"Run the allowlisted GraphQL query {_query!r} against the upstream repo.",
            build=_graphql_builder(_query),
        )
    )


# ---- pr-management-triage fetch --------------------------------------------
#
# The triage sweep reads every open PR, and the pages are large: they go to a
# file through `--save`, never into the caller's context. Each selector is its
# own operation. The search string is assembled here, `repo:` from policy
# first, so a parameter can narrow the sweep but never re-aim it.

#: Selector -> (operation name, summary, search qualifier or None).
_TRIAGE_SEARCHES: dict[str, tuple[str, str, str | None]] = {
    "": ("gql-pr-triage-open", "Every open upstream PR, in triage shape (all pages).", None),
    "label": (
        "gql-pr-triage-label",
        "Open upstream PRs carrying one configured label, in triage shape (all pages).",
        "label",
    ),
    "login": (
        "gql-pr-triage-author",
        "Open upstream PRs by one author, in triage shape (all pages).",
        "author",
    ),
}


def _triage_search_builder(qualifier: str | None) -> Callable[..., list[str]]:
    def build(cfg: dict[str, str], **params: str) -> list[str]:
        search = f"repo:{_upstream(cfg)} is:pr is:open sort:updated-asc"
        if qualifier is not None:
            (value,) = params.values()
            # A label may contain spaces; quote it. The value is a policy
            # enum or a validated login, so it carries no quote of its own.
            search += f' {qualifier}:"{value}"' if qualifier == "label" else f" {qualifier}:{value}"
        return [
            "gh",
            "api",
            "graphql",
            "--paginate",
            "--slurp",
            "-f",
            f"searchQuery={search}",
            "-F",
            f"query=@{query_name('pr-triage-search')}",
        ]

    return build


for _param, (_op_name, _summary, _triage_qualifier) in _TRIAGE_SEARCHES.items():
    _register(
        Op(
            name=_op_name,
            params=(_param,) if _param else (),
            summary=_summary,
            enums={"label": "upstream_labels"} if _param == "label" else {},
            build=_triage_search_builder(_triage_qualifier),
        )
    )

_register(
    Op(
        name="gql-pr-triage-review-requested",
        params=("login",),
        summary="Open upstream PRs with a review requested from one user, in triage shape (all pages).",
        build=lambda cfg, login: _triage_search_builder("review-requested")(cfg, login=login),
    )
)

_register(
    Op(
        name="runs-action-required",
        params=(),
        summary="Every upstream workflow run awaiting approval (all pages).",
        build=lambda cfg: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/actions/runs?status=action_required&per_page=100",
            "--paginate",
            "--slurp",
        ],
    )
)

_register(
    Op(
        name="runs-at-head",
        params=("commit_hash",),
        summary="Every workflow run on one upstream head commit (all pages): the pre-mutation guards' read.",
        build=lambda cfg, commit_hash: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/actions/runs?head_sha={commit_hash}&per_page=100",
            "--paginate",
            "--slurp",
        ],
    )
)

_register(
    Op(
        name="check-runs",
        params=("commit_hash",),
        summary="Every check run on one upstream commit (all pages).",
        build=lambda cfg, commit_hash: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/commits/{commit_hash}/check-runs?per_page=100",
            "--paginate",
            "--slurp",
        ],
    )
)

_register(
    Op(
        name="compare-behind",
        params=("base", "head"),
        summary="How many commits one upstream ref is behind another.",
        build=lambda cfg, base, head: [
            "gh",
            "api",
            f"repos/{_upstream(cfg)}/compare/{base}...{head}",
            "--jq",
            "{base: .base_commit.sha, behind_by: .behind_by, ahead_by: .ahead_by}",
        ],
    )
)

_register(
    Op(
        name="team-members",
        params=("team",),
        summary="The logins in one team of the upstream organisation (all pages).",
        build=lambda cfg, team: [
            "gh",
            "api",
            f"orgs/{_owner_name(_upstream(cfg))[0]}/teams/{team}/members?per_page=100",
            "--paginate",
            "--jq",
            ".[].login",
        ],
    )
)

# ---- pr-management-stats fetch ----------------------------------------------
#
# The dashboard's reads, saved with `--save` like the triage sweep. The open
# sweep and the `fast-closed` search build `repo:<upstream>` from policy into
# the search string; the default closed path pages the repository's own
# pull-request connection one page per call, because only the caller (the
# `pr-management stats build` loop) knows when a page predates the cutoff.


def _stats_search(document: str, search: str) -> list[str]:
    return [
        "gh",
        "api",
        "graphql",
        "--paginate",
        "--slurp",
        "-f",
        f"searchQuery={search}",
        "-F",
        f"query=@{query_name(document)}",
    ]


_register(
    Op(
        name="gql-pr-stats-open",
        params=(),
        summary="Every open upstream PR in the pr-management-stats shape (all pages).",
        build=lambda cfg: _stats_search(
            "pr-stats-open", f"repo:{_upstream(cfg)} is:pr is:open sort:created-asc"
        ),
    )
)

_register(
    Op(
        name="gql-pr-stats-closed-search",
        params=("date",),
        summary="Closed/merged upstream PRs since a date, via the search index (all pages; fast-closed).",
        build=lambda cfg, date: _stats_search(
            "pr-stats-closed-search",
            f"repo:{_upstream(cfg)} is:pr -is:open closed:>={date} sort:updated-desc",
        ),
    )
)


def _stats_closed_page(cfg: dict[str, str], cursor: str) -> list[str]:
    owner, name = _owner_name(_upstream(cfg))
    argv = [
        "gh",
        "api",
        "graphql",
        "-F",
        f"owner={owner}",
        "-F",
        f"repo={name}",
        "-F",
        f"query=@{query_name('pr-stats-closed-page')}",
    ]
    if cursor != "start":
        argv += ["-f", f"cursor={cursor}"]
    return argv


_register(
    Op(
        name="gql-pr-stats-closed-page",
        params=("cursor",),
        summary="One page of closed/merged upstream PRs, newest update first (`start` for the first).",
        build=_stats_closed_page,
    )
)

# ---- http reads -----------------------------------------------------------

_register(
    Op(
        name="osv-get-vuln",
        params=("vuln_id",),
        backend="http-read",
        summary="Read one vulnerability record from OSV by ID.",
        build=lambda cfg, vuln_id: {
            "url": f"{cfg['osv_api']}/vulns/{vuln_id}",
            "method": "GET",
        },
    )
)

_register(
    Op(
        name="osv-query-package",
        params=("package_name", "ecosystem", "version"),
        backend="http-read",
        summary="Query OSV for vulnerabilities affecting a package version.",
        enums={"ecosystem": "ecosystems"},
        build=lambda cfg, package_name, ecosystem, version: {
            "url": f"{cfg['osv_api']}/query",
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {"package": {"name": package_name, "ecosystem": ecosystem}, "version": version}
            ),
        },
    )
)

_register(
    Op(
        name="osv-query-commit",
        params=("commit_hash",),
        backend="http-read",
        summary="Query OSV for vulnerabilities affecting a commit hash.",
        build=lambda cfg, commit_hash: {
            "url": f"{cfg['osv_api']}/query",
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"commit": commit_hash}),
        },
    )
)

_register(
    Op(
        name="osv-query-batch",
        params=("body",),
        backend="http-read",
        summary="Batch query OSV for vulnerabilities affecting multiple packages or commits.",
        body_files=("body",),
        build=lambda cfg, body: {
            "url": f"{cfg['osv_api']}/querybatch",
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
        },
    )
)

_register(
    Op(
        name="cve-check-published",
        params=("cve_id",),
        backend="http-read",
        summary="Fetch CVE publication state and record from CVE.org services API.",
        build=lambda cfg, cve_id: {
            "url": f"{cfg['cve_services_api']}/cve/{cve_id}",
            "method": "GET",
        },
    )
)

# ---- GitHub Advisory Database reads ---------------------------------------

_GHSA_API_GET = ("gh", "api", "--hostname", "github.com", "--method", "GET")
#: OSV's ecosystem name -> GitHub's name, the release form GitHub matches there, and an example.
#: For the other forms GitHub can leave advisories out, often all of them, with no error. That reads
#: like "not affected", so the package reads refuse them. Checked against the live API.
_GHSA_ECOSYSTEMS = {
    "PyPI": ("pip", r"v?[0-9][^+]*", "requests@2.31.0"),
    "Maven": ("maven", r".+", "org.example:lib@1.2.0"),
    "npm": ("npm", r"v?[0-9]+\.[0-9]+\.[0-9]+(?:[-+].+)?", "@scope/name@1.2.0"),
    "Go": ("go", r"v?[0-9]+\.[0-9]+\.[0-9]+(?:[-+].+)?", "golang.org/x/net@v0.17.0"),
    "crates.io": ("rust", r"[0-9].*", "tokio@1.2.0"),
    "NuGet": ("nuget", r"[0-9].*", "Newtonsoft.Json@13.0.1"),
    "RubyGems": ("rubygems", r"[0-9][^-]*", "nokogiri@1.13.0"),
    "Packagist": ("composer", r"[0-9][^+]*", "laravel/framework@8.0.0"),
    "Hex": ("erlang", r"[0-9].*", "phoenix@1.7.0"),
    "Pub": ("pub", r"[0-9].*", "http@0.13.3"),
    "GitHub Actions": ("actions", r"v?[0-9]+\.[0-9]+\.[0-9]+(?:-.+)?", "actions/checkout@v4.2.0"),
    "SwiftURL": ("swift", r"[0-9].*", "github.com/vapor/vapor@4.0.0"),
}

#: GitHub answers a longer request URL with HTTP 414. The list is sent in it.
_GHSA_AFFECTS_LIMIT = 7000


def _ghsa_known_name(name: str, gh_ecosystem: str) -> bool:
    """Whether GitHub can have advisories under this form of a name."""
    if gh_ecosystem == "actions":
        # Advisories are for the repository, not for an action in one of its folders.
        return name.count("/") == 1
    if gh_ecosystem == "swift":
        return "://" not in name and not name.endswith(".git")
    return True


def _ghsa_package_argv(
    packages: str, ecosystem: str, advisory_type: str, *, with_versions: bool
) -> list[str]:
    if ecosystem not in _GHSA_ECOSYSTEMS:
        supported = ", ".join(_GHSA_ECOSYSTEMS)
        raise ParamError(
            f"GitHub Advisory Database does not support ecosystem {ecosystem!r}. Supported: {supported}"
        )
    gh_ecosystem, release_form, example = _GHSA_ECOSYSTEMS[ecosystem]
    for entry in packages.split(","):
        name, _, release = entry.rpartition("@") if with_versions else (entry, "", "")
        if not _ghsa_known_name(name, gh_ecosystem) or (
            with_versions and not re.fullmatch(release_form, release)
        ):
            raise ParamError(
                f"GitHub can miss advisories for {entry!r}; "
                f"for {ecosystem} write the package and its release like {example!r}"
            )
    affects = packages
    if gh_ecosystem == "pip" and not with_versions:
        # PyPI treats `-`, `_` and `.` as equal and GitHub does not, so ask for each of them.
        variants = [re.sub(r"[-_.]+", separator, packages) for separator in "-_."]
        affects = ",".join(dict.fromkeys([packages, *variants]))
    if len(quote(affects, safe="")) > _GHSA_AFFECTS_LIMIT:
        raise ParamError("the package list is too long for one request; split it into several queries")
    # gh encodes field values, including '+' in a version, and follows every page.
    return [
        *_GHSA_API_GET,
        "advisories",
        "-f",
        f"ecosystem={gh_ecosystem}",
        "-f",
        f"affects={affects}",
        "-f",
        f"type={advisory_type}",
        "-F",
        "is_withdrawn=false",
        "-F",
        "per_page=100",
        "--paginate",
        "--slurp",
    ]


_register(
    Op(
        name="ghsa-get",
        params=("ghsa",),
        summary="Read one published GitHub advisory by GHSA ID.",
        build=lambda cfg, ghsa: [*_GHSA_API_GET, f"advisories/{ghsa}"],
    )
)

_register(
    Op(
        name="ghsa-find-cve",
        params=("cve_id",),
        summary="Find GitHub advisories for a published CVE ID.",
        build=lambda cfg, cve_id: [
            *_GHSA_API_GET,
            "advisories",
            "-f",
            f"cve_id={cve_id}",
            "-F",
            "per_page=100",
            "--paginate",
            "--slurp",
        ],
    )
)

_register(
    Op(
        name="ghsa-list-package",
        params=("package_name", "ecosystem", "advisory_type"),
        summary="List reviewed or malware GitHub advisories that affect a package at any version.",
        enums={"ecosystem": "ecosystems"},
        validators={"advisory_type": _ghsa_advisory_type},
        build=lambda cfg, package_name, ecosystem, advisory_type: _ghsa_package_argv(
            package_name, ecosystem, advisory_type, with_versions=False
        ),
    )
)

_register(
    Op(
        name="ghsa-query-packages",
        params=("packages", "ecosystem", "advisory_type"),
        summary="Query reviewed or malware GitHub advisories for one or more package versions.",
        enums={"ecosystem": "ecosystems"},
        validators={"packages": _ghsa_packages, "advisory_type": _ghsa_advisory_type},
        build=lambda cfg, packages, ecosystem, advisory_type: _ghsa_package_argv(
            packages, ecosystem, advisory_type, with_versions=True
        ),
    )
)

# ---- the Vulnogram CVE tool -------------------------------------------------
#
# The `vulnogram-api-*` client reads an OAuth session the sandbox denies, so
# these run it outside, with a fixed argv: the shipped client, the caller's CVE
# id / record / title, and no override flag. See cve_tool.py.

_register(
    Op(
        name="cve-record-fetch",
        params=("pmc", "cve_id"),
        backend="cve-tool",
        summary="Read one record from the Vulnogram CVE tool.",
        # `--pmc` picks that PMC's record token, so a user who holds tokens for
        # several PMCs reads with the one the user approved, never a guess. The
        # policy's `[values] pmcs` lists the PMCs this project may use at all.
        enums={"pmc": "pmcs"},
        build=lambda cfg, pmc, cve_id: cve_tool.argv(
            "vulnogram-api-record-fetch", "--pmc", pmc, "--cve-id", cve_id
        ),
    )
)

_register(
    Op(
        name="cve-record-update",
        params=("pmc", "cve_id", "body"),
        backend="cve-tool",
        writes=True,
        summary="Push a CVE JSON record to the Vulnogram CVE tool (merge-mode guards on).",
        enums={"pmc": "pmcs"},
        body_files=("body",),
        build=lambda cfg, pmc, cve_id, body: cve_tool.argv(
            "vulnogram-api-record-update",
            "--pmc",
            pmc,
            "--cve-id",
            cve_id,
            "--json-file",
            body,
            "--no-promote-to-public",
        ),
    )
)

_register(
    Op(
        name="cve-allocate",
        params=("pmc", "title"),
        backend="cve-tool",
        writes=True,
        summary="Allocate a CVE id for a title through the Vulnogram CVE tool.",
        enums={"pmc": "pmcs"},
        title_files=("title",),
        # `--pmc` lets the client refuse a token held for any other PMC, so the
        # id is reserved for the PMC the user approved, whatever session is current.
        build=lambda cfg, pmc, title: cve_tool.argv("vulnogram-api-allocate", "--pmc", pmc, "--title", title),
    )
)

# ---- procedures: read-modify-write on the tracker -------------------------
#
# These cannot be a single argv: the write depends on what a read returned (the
# rollup comment to append to, the issue body whose field to replace). The
# builder binds the validated parameters to a fixed procedure in procedures.py;
# the dispatcher runs it through a Runner that permits only `gh` calls on the
# policy-pinned tracker. The rollup and the issue body stay in this process —
# only a one-line summary reaches the caller.


def _plan(op: str, run: Callable[..., int]) -> Callable[..., Plan]:
    def _build(cfg: dict[str, str], **params: str) -> Plan:
        # Bodies arrive through Plan.execute, not as a parameter.
        bound = {k: v for k, v in params.items() if k not in {"body", "value"}}
        return Plan(op=op, tracker=_tracker(cfg), run=run, params=bound)

    return _build


_register(
    Op(
        name="rollup-append",
        params=("number", "action", "body"),
        backend="procedure",
        writes=True,
        summary="Append an entry to a tracker issue's status rollup, creating the rollup if absent.",
        body_files=("body",),
        build=_plan("rollup-append", procedures.rollup_append),
    )
)

_register(
    Op(
        name="rollup-amend-latest",
        params=("number", "action", "body"),
        backend="procedure",
        writes=True,
        summary="Replace the latest rollup entry's body; refused unless its action matches.",
        body_files=("body",),
        build=_plan("rollup-amend-latest", procedures.rollup_amend_latest),
    )
)

_register(
    Op(
        name="rollup-fold",
        params=("number", "comment_id", "action"),
        backend="procedure",
        writes=True,
        summary="Fold a legacy tracker comment into the rollup, then delete it.",
        build=_plan("rollup-fold", procedures.rollup_fold),
    )
)

_register(
    Op(
        name="body-field-set",
        params=("number", "field", "value"),
        backend="procedure",
        writes=True,
        summary="Replace one ### field's value in a tracker issue body; no write when unchanged.",
        body_files=("value",),
        build=_plan("body-field-set", procedures.body_field_set),
    )
)

_register(
    Op(
        name="body-field-get",
        params=("number", "field"),
        backend="procedure",
        summary="Print one ### field's value from a tracker issue body.",
        build=_plan("body-field-get", procedures.body_field_get),
    )
)


# ---- per-skill catalogue extensions ----------------------------------------
#
# A skill family's operations may live in their own `ops_<family>.py` module in
# this package, which registers through `_register` like everything above. The
# catalogue stays closed: only modules shipped inside the package are loaded,
# so adding one is the same reviewed change as adding an operation here.


def _load_extensions() -> None:
    import importlib
    import pkgutil

    for info in pkgutil.iter_modules([str(Path(__file__).parent)]):
        if info.name.startswith("ops_"):
            importlib.import_module(f"{__package__}.{info.name}")


_load_extensions()


def resolve(name: str) -> Op:
    try:
        return OPS[name]
    except KeyError:
        raise ParamError(f"unknown operation: {name!r}") from None
