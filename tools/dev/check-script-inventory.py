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
"""Verify every user-scope copy named by isolated-setup-install is in script-inventory.md."""

from __future__ import annotations

import re
import sys
from pathlib import Path

INSTALL_DIR_REL = Path("plugins/magpie-setup/skills/isolated-setup-install")
INVENTORY_REL = Path("plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md")

# Concrete user-scope copy targets under ~/.claude/ or ~/.config/apache-magpie/ (or $HOME/...).
_COPY_TARGET_RE = re.compile(
    r"(?:~|\$HOME)/(?:\.claude/(?:scripts|agents|bin|git-hooks)|\.config/apache-magpie)/"
    r"(?:<tool>|[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)"
)

# Pre-rename legacy name explicitly documented under Rename migration, not an active install target.
_IGNORED_TARGETS = frozenset(
    {
        "~/.config/apache-magpie/claude-iso.sh",
        "~/.config/apache-magpie/vetted-ops",
        "~/.claude/scripts/shims",
        "~/.claude/scripts/container-gateway/python",
        "~/.claude/scripts/gpg-touch-wrap-ssh-keygen",
        "~/.claude/git-hooks/post-checkout",
    }
)

_INVENTORY_SECTIONS = (
    "## Plain content diffs",
    "## The four that are not a plain content diff",
)


def extract_install_copy_targets(install_dir: Path) -> set[str]:
    """Return every concrete user-scope copy target named in ``install_dir/*.md``."""
    targets: set[str] = set()
    if not install_dir.is_dir():
        return targets
    for md_file in sorted(install_dir.glob("*.md")):
        text = md_file.read_text(encoding="utf-8")
        for match in _COPY_TARGET_RE.findall(text):
            normalized = "~/" + match.removeprefix("~/").removeprefix("$HOME/")
            if normalized in _IGNORED_TARGETS or normalized.endswith((".json", ".toml")):
                continue
            targets.add(normalized)
    return targets


def _inventory_body(inventory_text: str) -> str:
    """Return only the active inventory sections of ``script-inventory.md``."""
    lines: list[str] = []
    in_section = False
    for line in inventory_text.splitlines():
        if line.startswith("## "):
            in_section = any(line.startswith(h) for h in _INVENTORY_SECTIONS)
        if in_section:
            lines.append(line)
    return "\n".join(lines) if lines else inventory_text


def find_missing_inventory_entries(repo_root: Path) -> list[str]:
    """Return sorted error strings for install copy targets absent from ``script-inventory.md``."""
    install_dir = repo_root / INSTALL_DIR_REL
    inventory_path = repo_root / INVENTORY_REL
    if not inventory_path.is_file():
        return [f"{INVENTORY_REL.as_posix()}: missing"]
    inventory_body = _inventory_body(inventory_path.read_text(encoding="utf-8"))
    has_bin_wildcard = "~/.claude/bin/<tool>" in inventory_body
    errors: list[str] = []
    for target in sorted(extract_install_copy_targets(install_dir)):
        if target.startswith("~/.claude/bin/") and has_bin_wildcard:
            continue
        if target not in inventory_body:
            errors.append(
                f"{INVENTORY_REL.as_posix()}: missing user-scope copy {target!r} "
                f"(referenced in {INSTALL_DIR_REL.as_posix()})"
            )
    return errors


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    errors = find_missing_inventory_entries(repo_root)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
