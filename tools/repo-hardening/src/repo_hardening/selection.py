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

"""Pick the management profile for one audit run, and the measures it covers.

The profile decides who makes a change and which measures apply:

* ``asf`` only when ``project.md`` declares ``organization: ASF``.  Nothing
  else selects it: an ``apache/`` remote or an ``.asf.yaml`` file does not.
* Otherwise the GitHub API decides, on every run: ``self-admin`` when the
  viewer's permissions on the repository include ``admin: true``, else
  ``delegated`` (also when the permissions could not be read).

The catalogue is then filtered by ``applies_to`` before any check runs:
``applies_to = "asf"`` measures are kept only under ``asf``, so for other
repositories they are neither checked nor listed.  Each kept measure carries
the route of the selected profile only.

:func:`main` is the ``repo-hardening-select`` command.  Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_hardening import CATALOGUE_PATH, CATEGORIES, load_catalogue, validate
from repo_hardening.layers import config_layers

PROFILES = ("asf", "self-admin", "delegated")
PROJECT_FILE = "project.md"

#: Exit code when the profile needs the admin check and no permissions were given.
EXIT_NEEDS_PERMISSIONS = 3

# `| organization | ASF |` in the project table, backticks optional.
# A note in parentheses may follow the value: `ASF` (derived: apache/ GitHub org).
_TABLE_ROW = re.compile(
    r"^\s*\|\s*`?organization`?\s*\|\s*`?([^|`(\n]*?)`?\s*(?:\([^|\n]*\)\s*)?\|", re.MULTILINE
)
# `organization: ASF` as a plain key line, backticks optional.
_KEY_LINE = re.compile(r"^\s*-?\s*`?organization`?\s*:\s*`?([A-Za-z][\w-]*)`?\s*$", re.MULTILINE)
# A value the template has not filled in yet.
_PLACEHOLDER = re.compile(r"^(TODO|<.*>)", re.IGNORECASE)


@dataclass(frozen=True)
class Organization:
    """What ``project.md`` declares as the organization, and where it was read."""

    value: str | None
    source: str | None

    @property
    def is_asf(self) -> bool:
        return (self.value or "").upper() == "ASF"


@dataclass(frozen=True)
class Profile:
    """The selected profile and the one-line reason for it."""

    name: str
    reason: str
    admin_check: str  # "not-needed", "admin", "not-admin" or "unreadable"


def organization_in(text: str) -> str | None:
    """The ``organization`` value declared in ``project.md`` text, or ``None``.

    The project table row wins over a plain ``organization:`` line; a value
    still holding a template placeholder counts as not declared.
    """
    for pattern in (_TABLE_ROW, _KEY_LINE):
        for match in pattern.finditer(text):
            value = match.group(1).strip()
            if value and not _PLACEHOLDER.match(value):
                return value
    return None


def read_organization(project_root: Path) -> Organization:
    """``organization`` from the first config layer that has a ``project.md``."""
    for layer in config_layers(project_root):
        path = layer / PROJECT_FILE
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue
            return Organization(organization_in(text), str(path))
    return Organization(None, None)


def admin_from_permissions(data: object) -> bool | None:
    """``permissions.admin`` from a ``repo-viewer-permissions`` read, or ``None`` when absent.

    Accepts the projected object (``{"admin": true, ...}``) or a whole
    repository document that holds it under ``permissions``.
    """
    if isinstance(data, dict) and isinstance(data.get("permissions"), dict):
        data = data["permissions"]
    if not isinstance(data, dict):
        return None
    admin = data.get("admin")
    return admin if isinstance(admin, bool) else None


def select_profile(organization: Organization, admin: bool | None) -> Profile:
    """The profile for this run.

    *admin* is the result of the API admin check: ``True``, ``False``, or
    ``None`` when the permissions could not be read.  It is ignored under
    ``asf``.
    """
    if organization.is_asf:
        return Profile("asf", f"{organization.source} declares organization: ASF", "not-needed")
    if admin is True:
        return Profile("self-admin", "the GitHub API shows admin permission on the repository", "admin")
    if admin is False:
        return Profile("delegated", "the GitHub API shows no admin permission on the repository", "not-admin")
    return Profile(
        "delegated",
        "the repository permissions could not be read, so changes go through its admins",
        "unreadable",
    )


def applicable(entries: list[dict[str, Any]], profile: str) -> list[dict[str, Any]]:
    """The measures that apply under *profile*, in catalogue order, each with its route.

    ``applies_to = "asf"`` measures are dropped unless *profile* is ``asf``.
    Each kept entry is a copy whose ``routes`` table is replaced by the
    single ``route`` of *profile*.
    """
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; expected one of {', '.join(PROFILES)}")
    kept: list[dict[str, Any]] = []
    for entry in entries:
        if entry.get("applies_to") == "asf" and profile != "asf":
            continue
        measure = {key: value for key, value in entry.items() if key != "routes"}
        measure["route"] = entry.get("routes", {}).get(profile)
        kept.append(measure)
    return kept


def by_category(entries: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Measure IDs per category, in catalogue category order; empty categories left out."""
    grouped: dict[str, list[str]] = {}
    for category in CATEGORIES:
        ids = [str(e["id"]) for e in entries if e.get("category") == category]
        if ids:
            grouped[category] = ids
    return grouped


def _load_permissions(path: Path) -> bool | None:
    try:
        return admin_from_permissions(json.loads(path.read_text(encoding="utf-8")))
    except OSError, UnicodeDecodeError, json.JSONDecodeError:
        return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-select",
        description="Pick the management profile and the catalogue measures for one hardening audit run.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path(),
        help="repository whose config layers are read (default: cwd)",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--permissions",
        type=Path,
        help="saved output of the repo-viewer-permissions read (the admin check)",
    )
    group.add_argument(
        "--permissions-unreadable",
        action="store_true",
        help="the repo-viewer-permissions read failed; select delegated",
    )
    parser.add_argument(
        "--recorded",
        choices=PROFILES,
        help="the management_model recorded in repo-health-config.md, to flag a change",
    )
    parser.add_argument(
        "--out", type=Path, help="write the selected measures, with their routes, to this JSON file"
    )
    parser.add_argument(
        "--release-branch",
        action="append",
        default=[],
        metavar="B",
        help="a confirmed live release branch to audit besides the default one; repeatable",
    )
    parser.add_argument(
        "--branches-confirmed",
        action="store_true",
        help="the maintainer confirmed the release branches in this run (implied by --release-branch); "
        "only then does the report record the list for the next audit",
    )
    parser.add_argument("--catalogue", type=Path, default=CATALOGUE_PATH, help=argparse.SUPPRESS)
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    """The summary printed by :func:`main`, and the exit code."""
    args = _parser().parse_args(argv)
    problems = validate(args.catalogue)
    if problems:
        return {"ok": False, "errors": [str(p) for p in problems]}, 1
    organization = read_organization(args.project_root.resolve())
    if organization.is_asf:
        admin: bool | None = None
    elif args.permissions is not None:
        admin = _load_permissions(args.permissions)
    elif args.permissions_unreadable:
        admin = None
    else:
        return {
            "ok": False,
            "needs": "repo-viewer-permissions",
            "organization": organization.value,
            "organization_source": organization.source,
        }, EXIT_NEEDS_PERMISSIONS
    profile = select_profile(organization, admin)
    doc = load_catalogue(args.catalogue)
    selected = applicable(list(doc.get("measure", [])), profile.name)
    confirmed = bool(args.branches_confirmed or args.release_branch)
    if args.out is not None:
        payload = {
            "profile": profile.name,
            "catalogue_version": str(doc.get("version")),
            "measures": selected,
            "release_branches": list(args.release_branch),
            "release_branches_confirmed": confirmed,
        }
        args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary: dict[str, Any] = {
        "ok": True,
        "profile": profile.name,
        "reason": profile.reason,
        "admin_check": profile.admin_check,
        "organization": organization.value,
        "organization_source": organization.source,
        "recorded": args.recorded,
        "differs_from_recorded": args.recorded is not None and args.recorded != profile.name,
        "catalogue_version": str(doc.get("version")),
        "release_branches": list(args.release_branch),
        "release_branches_confirmed": confirmed,
        "measure_count": len(selected),
        "by_category": by_category(selected),
        "out": str(args.out) if args.out is not None else None,
    }
    return summary, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-select``."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
