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

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "check-script-inventory.py"
_SPEC = importlib.util.spec_from_file_location("check_script_inventory", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


@pytest.mark.repo_docs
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
    inv.write_text(
        "## Plain content diffs\n\n## The four that are not a plain content diff\n",
        encoding="utf-8",
    )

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
    inv.write_text(
        "## Plain content diffs\n\n## The four that are not a plain content diff\n",
        encoding="utf-8",
    )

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
    inv.write_text(
        "## Plain content diffs\n\n## The four that are not a plain content diff\n",
        encoding="utf-8",
    )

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
        "## Plain content diffs\n\n| `~/.claude/scripts/container-gateway-hook.sh` | x |\n"
        "## The four that are not a plain content diff\n",
        encoding="utf-8",
    )

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert len(errors) == 1
    assert "~/.claude/scripts/container-gateway" in errors[0]


def _write_inventory(tmp_path: Path, body: str) -> None:
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True, exist_ok=True)
    inv.write_text(
        "## Plain content diffs\n\n" + body + "\n## The four that are not a plain content diff\n",
        encoding="utf-8",
    )


def _write_install_step(tmp_path: Path, text: str) -> None:
    install_dir = tmp_path / mod.INSTALL_DIR_REL
    install_dir.mkdir(parents=True, exist_ok=True)
    (install_dir / "step-x.md").write_text(text, encoding="utf-8")


def test_files_copied_into_a_directory_are_checked(tmp_path: Path) -> None:
    _write_install_step(
        tmp_path,
        "```bash\ncp tools/agent-isolation/a.sh tools/agent-isolation/b.py \\\n   ~/.claude/scripts/\n```\n"
        "Then `install -m 0755 c.sh -t ~/.claude/scripts` and `mkdir -p ~/.claude/agents && cp d.md ~/.claude/agents/`.\n",
    )
    _write_inventory(tmp_path, "| `~/.claude/scripts/a.sh` | x |\n| `~/.claude/agents/d.md` | x |\n")

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert len(errors) == 2
    assert "~/.claude/scripts/b.py" in errors[0]
    assert "~/.claude/scripts/c.sh" in errors[1]


def test_copies_that_land_no_named_file_are_ignored(tmp_path: Path) -> None:
    _write_install_step(
        tmp_path,
        '`install -d ~/.claude/scripts/` and `cp "$f" ~/.claude/scripts/`.\n',
    )
    _write_inventory(tmp_path, "")

    assert mod.find_missing_inventory_entries(tmp_path) == []


def test_a_renamed_section_heading_fails_instead_of_reading_the_whole_file(tmp_path: Path) -> None:
    _write_install_step(tmp_path, "Install `~/.claude/scripts/a.sh`.\n")
    inv = tmp_path / mod.INVENTORY_REL
    inv.parent.mkdir(parents=True)
    inv.write_text(
        "## Plain content diffs (renamed)\n\n| `~/.claude/scripts/a.sh` | x |\n## Something else\n",
        encoding="utf-8",
    )

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert errors == [
        f"{mod.INVENTORY_REL.as_posix()}: missing section '## Plain content diffs'",
        f"{mod.INVENTORY_REL.as_posix()}: missing section '## The four that are not a plain content diff'",
    ]


@pytest.mark.parametrize(
    ("line", "missing"),
    [
        # `-d` keeps links for cp; only `install -d` copies nothing.
        ("`cp -d a.sh ~/.claude/scripts/`", "~/.claude/scripts/a.sh"),
        # `-t` makes a subdirectory without a trailing slash a destination directory.
        ("`install -m 0755 a.sh -t ~/.claude/scripts/shims`", "~/.claude/scripts/shims/a.sh"),
        # Several sources make the last word a directory.
        ("`cp a.py b.py ~/.claude/scripts/guards.d`", "~/.claude/scripts/guards.d/a.py"),
        # A redirection is not the destination.
        ("`cp a.sh ~/.claude/scripts/ 2>/dev/null`", "~/.claude/scripts/a.sh"),
        ("`cp a.sh ~/.claude/scripts/ > /dev/null 2>&1`", "~/.claude/scripts/a.sh"),
        # A `<placeholder>` path is one source.
        ("`cp <magpie>/tools/agent-isolation/a.sh ~/.claude/scripts/`", "~/.claude/scripts/a.sh"),
        # Inside a fence the whole line counts, even with a backtick in its comment.
        ("```bash\ncp a.sh ~/.claude/scripts/  # then `chmod +x`\n```", "~/.claude/scripts/a.sh"),
    ],
)
def test_copy_command_forms_name_the_copied_file(tmp_path: Path, line: str, missing: str) -> None:
    _write_install_step(tmp_path, line + "\n")
    _write_inventory(tmp_path, "")

    errors = mod.find_missing_inventory_entries(tmp_path)
    assert any(repr(missing) in e for e in errors), errors
    assert not any("'<'" in e or "magpie'" in e or "/dev/null" in e for e in errors), errors
