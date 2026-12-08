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


def test_keep_script_edits_record_is_silent(tmp_path: Path) -> None:
    framework, home = _setup_tree(tmp_path, b"new-version\n", b"old-shipped-version\n")
    isolated.record(framework, "keep_script_edits")
    assert isolated.stale_script_copies(framework, home=home) == []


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
