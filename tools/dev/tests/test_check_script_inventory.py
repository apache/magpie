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
"""Tests for tools/dev/check-script-inventory.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "check-script-inventory.py"
_SPEC = importlib.util.spec_from_file_location("check_script_inventory", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def test_real_repository_inventory_is_complete() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    assert mod.find_missing_inventory_entries(repo_root) == []


def test_missing_inventory_entry_is_reported(tmp_path: Path) -> None:
    install_dir = tmp_path / mod.INSTALL_DIR_REL
    install_dir.mkdir(parents=True)
    (install_dir / "step-x.md").write_text(
        "Install `~/.claude/scripts/new-helper.sh` with mode `0755`.\n",
        encoding="utf-8",
    )
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True)
    inv.write_text("# What to diff against what\n", encoding="utf-8")

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert len(errors) == 1
    assert "~/.claude/scripts/new-helper.sh" in errors[0]


def test_non_copy_globs_and_settings_are_ignored(tmp_path: Path) -> None:
    install_dir = tmp_path / mod.INSTALL_DIR_REL
    install_dir.mkdir(parents=True)
    (install_dir / "step-x.md").write_text(
        "Deny `Edit(~/.claude/scripts/**)` and check `~/.claude/settings.json` "
        "and `~/.config/apache-magpie/claude-iso.sh`.\n",
        encoding="utf-8",
    )
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True)
    inv.write_text("# What to diff against what\n", encoding="utf-8")

    assert mod.find_missing_inventory_entries(tmp_path) == []


def test_prose_only_mention_and_home_var_are_caught(tmp_path: Path) -> None:
    install_dir = tmp_path / mod.INSTALL_DIR_REL
    install_dir.mkdir(parents=True)
    (install_dir / "step-x.md").write_text(
        "Install `$HOME/.claude/scripts/helper.sh`.\n",
        encoding="utf-8",
    )
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True)
    inv.write_text("# What to diff against what\n", encoding="utf-8")

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert len(errors) == 1
    assert "~/.claude/scripts/helper.sh" in errors[0]


def test_secure_setup_doc_and_prefix_boundary_are_enforced(tmp_path: Path) -> None:
    doc = tmp_path / mod.SECURE_SETUP_DOC_REL
    doc.parent.mkdir(parents=True)
    doc.write_text("Copy `~/.claude/scripts/container-gateway`.\n", encoding="utf-8")
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True)
    inv.write_text(
        "## Plain content diffs\n\n| `~/.claude/scripts/container-gateway-hook.sh` | x |\n",
        encoding="utf-8",
    )

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert len(errors) == 1
    assert "~/.claude/scripts/container-gateway" in errors[0]
