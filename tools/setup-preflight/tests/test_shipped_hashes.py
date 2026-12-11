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
"""Tests for stale user-scope script-copy detection via shipped-hashes.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from setup_preflight import isolated


def _setup_tree(tmp_path: Path, current_bytes: bytes, copy_bytes: bytes) -> tuple[Path, Path]:
    framework = tmp_path / "framework"
    (framework / "tools" / "agent-isolation").mkdir(parents=True)
    (framework / "plugins" / "magpie-setup" / "launcher").mkdir(parents=True)
    (framework / "plugins" / "magpie-setup" / "launcher" / "magpie-python").write_text("#!/bin/sh\n")

    script_rel = Path("tools/agent-isolation/claude-term-bg.sh")
    (framework / script_rel).write_bytes(current_bytes)

    old_sha = hashlib.sha256(b"old-shipped-version\n").hexdigest()
    manifest = {
        "releases": ["0.1.0"],
        "sources": {
            "tools/agent-isolation/claude-term-bg.sh": [
                {"sha256": old_sha, "releases": ["0.1.0"]},
            ]
        },
    }
    (framework / "tools" / "agent-isolation" / "shipped-hashes.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    home = tmp_path / "home"
    copy_path = home / ".claude" / "scripts" / "claude-term-bg.sh"
    copy_path.parent.mkdir(parents=True)
    copy_path.write_bytes(copy_bytes)
    return framework, home


def _deny_reads(monkeypatch, denied: set[Path]) -> None:
    real_read_bytes = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self in denied:
            raise PermissionError(1, "Operation not permitted", str(self))
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


def test_old_shipped_hash_raises_upgrade_finding(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    findings = isolated.stale_script_copies(framework, home=home)
    assert len(findings) == 1
    assert findings[0]["copy"] == ".claude/scripts/claude-term-bg.sh"
    assert findings[0]["propose"] == "/magpie-setup:upgrade"


def test_current_hash_is_silent(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    assert isolated.stale_script_copies(framework, home=home) == []


def test_unknown_hash_local_edits_is_silent(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"local-user-edits\n")
    assert isolated.stale_script_copies(framework, home=home) == []


def test_keep_script_edits_record_is_silent_and_scoped(tmp_path: Path, monkeypatch) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    assert isolated.main(["record-keep-script-edits", "--project-root", str(framework)]) == 0
    assert isolated.stale_script_copies(framework, home=home) == []
    stamp = isolated._load_stamp(framework)[isolated.BLOCK]
    assert isinstance(stamp, dict)
    assert "acknowledged" not in stamp


def test_symlinked_copy_is_followed(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    target = tmp_path / "synced-repo" / "claude-term-bg.sh"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old-shipped-version\n")
    link = home / ".claude" / "scripts" / "claude-term-bg.sh"
    link.unlink()
    link.symlink_to(target)
    findings = isolated.stale_script_copies(framework, home=home)
    assert len(findings) == 1
    assert findings[0]["copy"] == ".claude/scripts/claude-term-bg.sh"


def test_denied_copy_is_reported_unreadable(tmp_path: Path, monkeypatch) -> None:
    """A copy the sandbox denies (EPERM on stat and read) lands in `unreadable`, not skipped."""
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    denied = home / ".claude" / "scripts" / "claude-term-bg.sh"
    real_is_file = Path.is_file

    def is_file(self: Path, *, follow_symlinks: bool = True) -> bool:
        return False if self == denied else real_is_file(self, follow_symlinks=follow_symlinks)

    _deny_reads(monkeypatch, {denied})
    monkeypatch.setattr(Path, "is_file", is_file)
    stale, unreadable = isolated.stale_script_copies_status(framework, home=home)
    assert stale == []
    assert unreadable == [".claude/scripts/claude-term-bg.sh"]


def test_core_unreadable_copy_without_stale_copy_is_gated_by_reminder(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    denied = home / ".claude" / "scripts" / "claude-term-bg.sh"
    _deny_reads(monkeypatch, {denied})
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    [finding] = core.isolated_setup_findings(framework)
    assert finding.code == "isolated-setup-stale-scripts"
    assert finding.facts == {
        "copies": [],
        "unreadable": [".claude/scripts/claude-term-bg.sh"],
    }

    isolated.record(framework, "reminder", today=date(2026, 12, 10))
    assert core.isolated_setup_findings(framework) == []


def test_core_changed_unreadable_set_re_raises(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    first = home / ".claude" / "scripts" / "claude-term-bg.sh"
    second = home / ".claude" / "scripts" / "sandbox-status-line.sh"
    second.write_bytes(b"current-version\n")
    denied = {first}
    _deny_reads(monkeypatch, denied)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    assert len(core.isolated_setup_findings(framework)) == 1
    isolated.record(framework, "reminder", today=date(2026, 12, 10))
    assert core.isolated_setup_findings(framework) == []

    denied.add(second)
    [finding] = core.isolated_setup_findings(framework)
    assert finding.facts["copies"] == []
    assert finding.facts["unreadable"] == [
        ".claude/scripts/sandbox-status-line.sh",
        ".claude/scripts/claude-term-bg.sh",
    ]


def test_core_unreadable_set_cleared_then_reappearing_re_raises(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    denied_copy = home / ".claude" / "scripts" / "claude-term-bg.sh"
    denied = {denied_copy}
    _deny_reads(monkeypatch, denied)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    assert len(core.isolated_setup_findings(framework)) == 1
    isolated.record(framework, "reminder", today=date(2026, 12, 10))
    assert core.isolated_setup_findings(framework) == []

    denied.clear()
    block = isolated.record(framework, "reminder", today=date(2026, 12, 10))
    assert "acknowledged_unreadable_copies" not in block

    denied.add(denied_copy)
    [finding] = core.isolated_setup_findings(framework)
    assert finding.facts == {
        "copies": [],
        "unreadable": [".claude/scripts/claude-term-bg.sh"],
    }


def test_record_update_acknowledges_current_unreadable_set(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    denied = home / ".claude" / "scripts" / "claude-term-bg.sh"
    _deny_reads(monkeypatch, {denied})
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    isolated.record(framework, "reminder", today=date(2026, 12, 10))
    block = isolated.record(framework, "update", today=date(2026, 12, 10))

    assert block["acknowledged_unreadable_copies"] == [".claude/scripts/claude-term-bg.sh"]
    assert core.isolated_setup_findings(framework) == []


def test_record_update_clears_acknowledged_unreadable_set_when_empty(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    framework, home = _setup_tree(tmp_path, b"current-version\n", b"current-version\n")
    denied = {home / ".claude" / "scripts" / "claude-term-bg.sh"}
    _deny_reads(monkeypatch, denied)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    seeded = isolated.record(framework, "reminder", today=date(2026, 12, 10))
    assert seeded["acknowledged_unreadable_copies"] == [".claude/scripts/claude-term-bg.sh"]

    denied.clear()
    block = isolated.record(framework, "update", today=date(2026, 12, 10))

    assert "acknowledged_unreadable_copies" not in block


def test_changed_unreadable_set_does_not_relist_acknowledged_stale_copies(
    tmp_path: Path, monkeypatch
) -> None:
    from datetime import date

    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    first = home / ".claude" / "scripts" / "sandbox-status-line.sh"
    second = home / ".claude" / "scripts" / "sandbox-bypass-warn.sh"
    first.write_bytes(b"old-shipped-version\n")
    second.write_bytes(b"old-shipped-version\n")
    denied = {first}
    _deny_reads(monkeypatch, denied)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    isolated.record(framework, "reminder", today=date(2026, 12, 10))
    denied.add(second)

    [finding] = core.isolated_setup_findings(framework)
    assert finding.facts["copies"] == []
    assert finding.facts["unreadable"] == [
        ".claude/scripts/sandbox-bypass-warn.sh",
        ".claude/scripts/sandbox-status-line.sh",
    ]


def test_core_stale_and_unreadable_copies_keep_combined_finding(tmp_path: Path, monkeypatch) -> None:
    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    denied = home / ".claude" / "scripts" / "sandbox-status-line.sh"
    denied.write_bytes(b"old-shipped-version\n")
    _deny_reads(monkeypatch, {denied})
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)

    [finding] = core.isolated_setup_findings(framework)
    copies = finding.facts["copies"]
    assert isinstance(copies, list)
    assert copies[0]["copy"] == ".claude/scripts/claude-term-bg.sh"
    assert finding.facts["unreadable"] == [".claude/scripts/sandbox-status-line.sh"]


def test_malformed_manifest_is_silent(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    (framework / "tools" / "agent-isolation" / "shipped-hashes.json").write_bytes(b"\xff\xfe[bad")
    assert isolated.stale_script_copies(framework, home=home) == []


def test_upgrade_isolated_summary_counts_stale_copies_towards_attention(tmp_path: Path, monkeypatch) -> None:
    from datetime import date

    from setup_preflight import upgrade

    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: "fp-1")
    isolated.record(framework, "update", today=date(2026, 12, 8))

    summary = upgrade.isolated_summary(framework, today=date(2026, 12, 8), home=home)
    assert summary["state"] == "in-use"
    assert summary["changed"] is False
    assert summary["due"] is False
    assert summary["attention"] is True
    stale = summary["stale_copies"]
    assert isinstance(stale, list) and len(stale) == 1


def test_core_isolated_setup_findings_surfaces_stale_scripts(tmp_path: Path, monkeypatch) -> None:
    from setup_preflight import core

    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(isolated, "installed", lambda root, home=None: True)
    monkeypatch.setattr(isolated, "current", lambda root, home=None: None)
    findings = core.isolated_setup_findings(framework)
    assert len(findings) == 1
    assert findings[0].code == "isolated-setup-stale-scripts"
    copies = findings[0].facts["copies"]
    assert isinstance(copies, list)
    assert copies[0]["propose"] == "/magpie-setup:upgrade"
