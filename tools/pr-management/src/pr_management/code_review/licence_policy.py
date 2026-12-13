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
"""Which licence rules a dependency update is checked against.

Licence rules differ between organisations, so nothing is assumed. In order, first match wins:

1. `--licence-policy`: `asf`, `none`, or a file holding the maintainer's answer this session;
2. `pr-management-code-review-criteria.md § Dependency licence policy` in `<project-config>`;
3. `project.md`'s `organization: ASF`, which brings the ASF third-party licensing policy;
4. nothing: the policy is `none`, every licence is reported uncategorised, and the skill
   asks the maintainer which rules apply.

A policy sorts an SPDX identifier into `allowed`, `restricted` or `prohibited` by prefix
(case-insensitive); anything else is unrecognised. `dev_dependencies: relaxed` says a package
used only in development or CI is not distributed, so its licence weighs less.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from .. import mdconfig
from .scans import CATEGORY_A, CATEGORY_B, CATEGORY_X

CRITERIA_FILE = "pr-management-code-review-criteria.md"
SECTION = "Dependency licence policy"
ASF_REFERENCE = "https://www.apache.org/legal/resolved.html"
CLASSES = ("allowed", "restricted", "prohibited")


@dataclass(frozen=True)
class LicencePolicy:
    name: str  # "asf" | "custom" | "none"
    source: str
    allowed: tuple[str, ...] = ()
    restricted: tuple[str, ...] = ()
    prohibited: tuple[str, ...] = ()
    dev_relaxed: bool = False
    reference: str | None = None

    @property
    def known(self) -> bool:
        return self.name != "none"

    def classify(self, identifier: str) -> str | None:
        """`allowed`, `restricted`, `prohibited`, or None when the policy does not list it."""
        upper = identifier.upper()
        if self.name == "asf" and "GPL" in upper:
            return "prohibited"
        for cls in ("prohibited", "restricted", "allowed"):
            if upper.startswith(tuple(p.upper() for p in getattr(self, cls))):
                return cls
        return None

    def label(self, cls: str) -> str:
        if self.name == "asf":
            return {
                "allowed": "ASF Category A",
                "restricted": "ASF Category B",
                "prohibited": "ASF Category X",
            }[cls]
        return f"{cls} under the project's licence policy"

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "source": self.source,
            "dev_dependencies": "relaxed" if self.dev_relaxed else "same",
            "reference": self.reference,
        }


ASF = LicencePolicy(
    name="asf",
    source="",
    allowed=CATEGORY_A,
    restricted=CATEGORY_B,
    prohibited=CATEGORY_X,
    dev_relaxed=True,
    reference=ASF_REFERENCE,
)
NONE = LicencePolicy(name="none", source="no licence policy is configured")


def _list(cell: str | None) -> tuple[str, ...]:
    """Backticked identifiers when the cell has any, else its comma-separated words."""
    if not cell:
        return ()
    found = mdconfig.tokens(cell)
    if not found and not cell.upper().startswith("TODO"):
        found = [t.strip() for t in cell.replace(";", ",").split(",")]
    return tuple(t for t in found if t)


def _value(cell: str | None) -> str:
    return (mdconfig.first_token(cell or "") or "").strip().lower()


def parse(text: str | None, source: str) -> LicencePolicy | None:
    """A policy from a `Dependency licence policy` section (or a whole file holding one), else None."""
    body = mdconfig.section(text, SECTION) or text
    rows: dict[str, str] = {}
    for cells in mdconfig.table_rows(body):
        if len(cells) >= 2 and cells[0].startswith("`") and cells[0].endswith("`"):
            rows.setdefault(cells[0].strip("`"), cells[1].strip())
    policy = _value(rows.get("policy"))
    if policy not in ("asf", "custom", "none"):
        return None
    dev = _value(rows.get("dev_dependencies"))
    reference = mdconfig.first_token(rows.get("reference") or "")
    reference = reference.strip("<>") if reference and not reference.upper().startswith("TODO") else None
    if policy == "asf":
        return replace(ASF, source=source, dev_relaxed=dev != "same")
    if policy == "none":
        return LicencePolicy(name="none", source=source)
    return LicencePolicy(
        name="custom",
        source=source,
        allowed=_list(rows.get("allowed")),
        restricted=_list(rows.get("restricted")),
        prohibited=_list(rows.get("prohibited")),
        dev_relaxed=dev == "relaxed",
        reference=reference,
    )


def resolve(project_root: Path, config_dir: Path | None, override: str | None = None) -> LicencePolicy:
    """The licence policy in force, from the most specific source that sets one."""
    if override:
        if override.lower() == "asf":
            return replace(ASF, source="--licence-policy asf")
        if override.lower() == "none":
            return LicencePolicy(name="none", source="--licence-policy none")
        path = Path(override)
        found = parse(path.read_text(encoding="utf-8"), f"--licence-policy {path}")
        if found is None:
            raise ValueError(f"{path} sets no `policy` row: see {SECTION} in {CRITERIA_FILE}")
        return found
    resolver = mdconfig.Resolver(project_root, config_dir)
    configured = parse(resolver.read(CRITERIA_FILE), f"{CRITERIA_FILE} § {SECTION}")
    if configured is not None:
        return configured
    organization = (mdconfig.key_values(resolver.read("project.md")).get("organization") or "").strip("`")
    if organization.upper() == "ASF":
        return replace(ASF, source="project.md organization: ASF")
    return NONE
