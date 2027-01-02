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
import json
import subprocess
import sys
from pathlib import Path

import pytest

from permission_audit.cli import main

_POSIX_FLOCK_ONLY = pytest.mark.skipif(
    sys.platform == "win32", reason="permission-audit edit requires POSIX fcntl.flock"
)


@pytest.fixture(autouse=True)
def _home(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))


def _write_settings(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def test_audit_clean_file_exits_zero(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(lychee *)"]}})
    rc = main(["audit", str(p), "--families", ""])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 0
    assert out["forbidden"] == []
    # missing_recommended scoped to "" family — only lychee, which is present
    assert out["missing_recommended"] == []


def test_audit_release_management_family_flags_missing_auth(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(lychee *)"]}})
    rc = main(["audit", str(p), "--families", "release-management"])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 0
    assert out["forbidden"] == []
    missing_patterns = {m["pattern"] for m in out["missing_recommended"]}
    assert "mcp__gmail-plaintext__check_auth" in missing_patterns


def test_audit_release_management_family_passes_when_present(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(
        p,
        {
            "permissions": {
                "allow": [
                    "Bash(lychee *)",
                    "mcp__gmail-plaintext__check_auth",
                ]
            }
        },
    )
    rc = main(["audit", str(p), "--families", "release-management"])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 0
    assert out["forbidden"] == []
    assert out["missing_recommended"] == []


def test_audit_release_management_asf_organization_flags_ponymail(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(
        p,
        {
            "permissions": {
                "allow": [
                    "Bash(lychee *)",
                    "mcp__gmail-plaintext__check_auth",
                ]
            }
        },
    )
    rc = main(["audit", str(p), "--families", "release-management", "--organization", "ASF"])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 0
    missing_patterns = {m["pattern"] for m in out["missing_recommended"]}
    assert "mcp__ponymail__auth_status" in missing_patterns
    assert "mcp__ponymail__get_thread" in missing_patterns


def test_audit_forbidden_exits_nonzero(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(uv run *)"]}})
    rc = main(["audit", str(p)])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 1
    assert len(out["forbidden"]) == 1
    assert out["forbidden"][0]["pattern"] == "Bash(uv run *)"
    assert out["forbidden"][0]["json_pointer"] == ".permissions.allow[0]"


@pytest.mark.parametrize("create_if_missing", [False, True])
def test_apply_refuses_without_fcntl(tmp_path, monkeypatch, create_if_missing):
    from permission_audit import edit as edit_mod

    p = tmp_path / "project" / "settings.local.json"
    if not create_if_missing:
        p.parent.mkdir()
        _write_settings(p, {"permissions": {"allow": ["Bash(git status *)"]}})
    before = p.read_bytes() if p.exists() else None
    monkeypatch.setattr(edit_mod, "fcntl", None)
    with pytest.raises(ValueError, match=r"requires POSIX fcntl\.flock"):
        edit_mod.apply_changes(
            p, additions=["Bash(lychee *)"], removals=[], create_if_missing=create_if_missing
        )
    if create_if_missing:
        assert not p.exists()
        assert not p.parent.exists()
    else:
        assert p.read_bytes() == before


@_POSIX_FLOCK_ONLY
def test_apply_add_and_remove(tmp_path, capsys):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": ["Bash(uv run *)"]}})
    rc = main(
        [
            "apply",
            str(p),
            "--add",
            "Bash(lychee *)",
            "--remove",
            "Bash(uv run *)",
        ]
    )
    assert rc == 0
    final = json.loads(p.read_text())["permissions"]["allow"]
    assert final == ["Bash(lychee *)"]


@_POSIX_FLOCK_ONLY
def test_apply_reports_a_home_that_cannot_be_written(tmp_path, capsys, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude").write_text("")
    monkeypatch.setenv("HOME", str(home))
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    assert main(["apply", str(p), "--add", "Bash(lychee *)"]) == 2
    assert ".claude" in capsys.readouterr().err
    assert json.loads(p.read_text()) == {"permissions": {"allow": []}}


@_POSIX_FLOCK_ONLY
@pytest.mark.parametrize("linked", ["file", "directory"])
def test_apply_refuses_a_link(tmp_path, capsys, linked):
    real = tmp_path / "real"
    real.mkdir()
    target = real / "settings.local.json"
    _write_settings(target, {"permissions": {"allow": []}})
    if linked == "file":
        p = tmp_path / "settings.local.json"
        p.symlink_to(target)
    else:
        (tmp_path / "link").symlink_to(real)
        p = tmp_path / "link" / "settings.local.json"
    assert main(["apply", str(p), "--add", "Bash(lychee *)"]) == 2
    assert "symbolic link" in capsys.readouterr().err
    assert json.loads(target.read_text()) == {"permissions": {"allow": []}}


def test_apply_with_no_changes_returns_2(tmp_path):
    p = tmp_path / "settings.local.json"
    _write_settings(p, {"permissions": {"allow": []}})
    rc = main(["apply", str(p)])
    assert rc == 2


def test_list_known_dumps_canonical_lists(capsys):
    rc = main(["list-known"])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert rc == 0
    assert "Bash(uv run *)" in out["forbidden_patterns"]
    assert "Bash(python3 *)" in out["forbidden_patterns"]
    assert "Bash(lychee *)" in out["recommended_by_family"][""]
    security_recs = out["recommended_by_family"]["security"]
    assert "mcp__claude_ai_Gmail__get_thread" in security_recs
    assert "mcp__claude_ai_Gmail__get_message" in security_recs
    assert "mcp__claude_ai_Gmail__list_drafts" in security_recs
    assert "mcp__claude_ai_Gmail__get_draft" in security_recs
    assert "mcp__gmail-plaintext__check_auth" in security_recs
    assert "mcp__claude_ai_Gmail__list_labels" not in security_recs
    assert out["recommended_by_family"]["release-management"] == ["mcp__gmail-plaintext__check_auth"]


def test_no_args_exits_with_error_code(capsys):
    with pytest.raises(SystemExit) as e:
        main([])
    # argparse uses exit code 2 for missing required subcommand
    assert e.value.code == 2


def test_runs_as_a_module():
    """The setup skill prints this form for the operator's own terminal."""
    src = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-P", "-m", "permission_audit", "list-known"],
        env={"PYTHONPATH": str(src)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert result.stderr == ""
    assert "Bash(bash *)" in json.loads(result.stdout)["forbidden_patterns"]
