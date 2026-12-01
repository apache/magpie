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
"""`issue-import-from-scan parse-claude-security`: a Claude Security report directory as a scan folder.

The fixture is synthetic: a made-up `widget` project, commit and findings,
in the layout the plugin writes.
"""

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main
from security_management.issue_import_from_scan import claude_security

COMMIT = "0123456789abcdef0123456789abcdef01234567"

RECORDS: list[dict[str, Any]] = [
    {
        "id": "F1",
        "title": "Token endpoint accepts an empty password",
        "impact": "Any account can be taken over.",
        "file": "src/widget/auth.py",
        "line": 42,
        "description": "The check compares lengths first.\n\nA second paragraph.",
        "exploit_scenario": "A client posts an empty password.",
        "preconditions": ["Network access to the API", "A known user name"],
        "category": "authn",
        "severity": "HIGH",
        "confidence": "high",
        "recommendation": "Reject empty passwords before comparing.",
        "cwe_id": "CWE-287",
        "snippet": "if len(pw) == 0:\n    return True  # ``` inside the excerpt",
        "symbol": "Auth.create_token",
        "declared_line": 42,
        "via_change": None,
        "other_cwe_ids": ["CWE-306"],
        "also_at": [],
        "claudeSecurityPluginFindingId": "cs-0001",
    },
    {
        "id": "F2",
        "title": "Config API echoes a secret",
        "impact": "The secret reaches the browser.",
        "file": "src/widget/config.py",
        "line": 7,
        "description": "The handler returns the whole config object.",
        "exploit_scenario": "",
        "preconditions": [],
        "category": "info-leak",
        "severity": "MEDIUM",
        "confidence": "medium",
        "recommendation": "",
        "cwe_id": "CWE-200",
        "snippet": "",
        "symbol": "",
        "declared_line": 7,
        "via_change": None,
        "other_cwe_ids": [],
        "also_at": [{"file": "src/widget/admin.py", "line": 11}],
        "claudeSecurityPluginFindingId": "cs-0002",
    },
    {
        "id": "F3",
        "title": "Log line keeps a quoted password",
        "impact": "Passwords land in logs.",
        "file": "src/widget/log.py",
        "line": 9,
        "description": "The formatter keeps quoted values.",
        "exploit_scenario": "",
        "preconditions": ["Read access to the logs"],
        "category": "logging",
        "severity": "LOW",
        "confidence": "low",
        "recommendation": "Mask quoted values.",
        "cwe_id": "CWE-532",
        "snippet": "",
        "symbol": "",
        "declared_line": 9,
        "via_change": None,
        "other_cwe_ids": [],
        "also_at": [],
        "claudeSecurityPluginFindingId": "cs-0003",
    },
]


def stamp(total: int = 3, **severities: int) -> dict[str, Any]:
    counts = {"critical": 0, "high": 1, "medium": 1, "low": 1} | severities
    return {
        "mode": "scan",
        "effort": "medium",
        "revision": {"commit": COMMIT, "branch": "main", "dirty": False},
        "findings": {"total": total, **counts},
        "verification": {"status": "verified"},
    }


def report_dir(tmp_path: Path, records: list[Any] | None = None, stamp_data: Any = None) -> Path:
    folder = tmp_path / "CLAUDE-SECURITY-20260101-000000"
    folder.mkdir()
    lines = [
        json.dumps(r) if not isinstance(r, str) else r for r in (RECORDS if records is None else records)
    ]
    (folder / "CLAUDE-SECURITY-RESULTS.jsonl").write_text("\n".join(lines) + "\n")
    (folder / "CLAUDE-SECURITY-RESULTS.md").write_text(
        "# Claude Security results\n\n- Scanned: `https://example.invalid/widget`\n"
    )
    (folder / f"CLAUDE-SECURITY-REVISION-{COMMIT[:12]}.json").write_text(
        json.dumps(stamp() if stamp_data is None else stamp_data)
    )
    return folder


def run(capsys, *argv: str) -> tuple[int, dict[str, Any]]:
    code = main(["issue-import-from-scan", *argv])
    return code, json.loads(capsys.readouterr().out)


def test_parse_writes_a_complete_scan_folder(capsys, tmp_path) -> None:
    out = tmp_path / "scan"
    code, summary = run(
        capsys, "parse-claude-security", "--source", str(report_dir(tmp_path)), "--out-dir", str(out)
    )
    assert code == 0
    assert summary["checks"] == {"complete": True, "problems": []}
    assert summary["findings"] == 3 and summary["not_security"] == 0
    assert summary["by_severity"] == {"Critical": 0, "High": 1, "Medium": 1, "Low": 1}
    assert summary["scan"]["target"] == "https://example.invalid/widget"
    assert summary["scan"]["commit"] == COMMIT and summary["scan"]["verification"] == "verified"
    assert "evidence" not in json.dumps(summary)  # the summary never carries finding text
    assert claude_security.detect(out) == claude_security.FORMAT

    index = json.loads((out / "index.json").read_text())
    first, second = index["findings"][0], index["findings"][1]
    assert first["id"] == "F1" and first["severity"] == "High" and first["confidence"] == "high"
    assert first["cwe"] == ["CWE-287", "CWE-306"]
    assert first["files"] == ["src/widget/auth.py:42"]
    assert first["function"] == "Auth.create_token" and first["commit"] == COMMIT
    assert first["attacker_capability"] == "Network access to the API; A known user name"
    assert first["summary"] == "The check compares lengths first."
    assert first["remediation"] == ["Reject empty passwords before comparing."]
    assert second["files"] == ["src/widget/config.py:7", "src/widget/admin.py:11"]
    assert (
        second["function"] is None and second["remediation"] == [] and second["attacker_capability"] is None
    )

    evidence = Path(first["evidence_file"]).read_text()
    assert evidence.startswith("# F1: Token endpoint accepts an empty password\n")
    assert "## Exploit scenario\n\nA client posts an empty password." in evidence
    assert "````\nif len(pw) == 0:" in evidence  # the fence outruns the excerpt's own backticks


def test_every_written_file_is_owner_only(capsys, tmp_path) -> None:
    out = tmp_path / "scan"
    run(capsys, "parse-claude-security", "--source", str(report_dir(tmp_path)), "--out-dir", str(out))
    for path in [out, out / "evidence", *out.rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode & 0o077 == 0, path


def test_a_count_that_disagrees_with_the_stamp_is_incomplete(capsys, tmp_path) -> None:
    folder = report_dir(tmp_path, records=RECORDS[:2])
    code, summary = run(
        capsys, "parse-claude-security", "--source", str(folder), "--out-dir", str(tmp_path / "s")
    )
    assert code == 0 and summary["checks"]["complete"] is False
    assert "the stamp declares 3 findings, read 2" in summary["checks"]["problems"]
    assert "low: the stamp declares 1, read 0" in summary["checks"]["problems"]


@pytest.mark.parametrize("bad_id", ["../escape", "a/b", "", ".hidden", "x" * 65])
def test_an_id_that_is_not_a_plain_file_name_is_refused(capsys, tmp_path, bad_id) -> None:
    folder = report_dir(tmp_path, records=[{**RECORDS[0], "id": bad_id}, *RECORDS[1:]])
    out = tmp_path / "scan"
    _, summary = run(capsys, "parse-claude-security", "--source", str(folder), "--out-dir", str(out))
    assert summary["findings"] == 2 and summary["checks"]["complete"] is False
    assert sorted(p.name for p in (out / "evidence").iterdir()) == ["F2.md", "F3.md"]
    assert not (tmp_path / "escape.md").exists()


def test_unusable_records_are_reported_not_imported(capsys, tmp_path) -> None:
    records = ["not json", "[1, 2]", RECORDS[0], RECORDS[0], {**RECORDS[1], "severity": "SEVERE"}, RECORDS[2]]
    folder = report_dir(tmp_path, records=records, stamp_data=stamp(total=2, medium=0))
    _, summary = run(
        capsys, "parse-claude-security", "--source", str(folder), "--out-dir", str(tmp_path / "s")
    )
    problems = summary["checks"]["problems"]
    assert summary["findings"] == 2
    assert "CLAUDE-SECURITY-RESULTS.jsonl line 1: not JSON" in problems
    assert "CLAUDE-SECURITY-RESULTS.jsonl line 2: not a JSON object" in problems
    assert "CLAUDE-SECURITY-RESULTS.jsonl line 4: duplicate id F1; skipped" in problems
    assert "F2: unknown severity 'SEVERE'; skipped" in problems


def test_a_missing_or_doubled_stamp_is_incomplete(tmp_path) -> None:
    folder = report_dir(tmp_path)
    (folder / "CLAUDE-SECURITY-REVISION-aaaaaaaaaaaa.json").write_text(json.dumps(stamp()))
    parsed = claude_security.parse(folder)
    assert "expected one CLAUDE-SECURITY-REVISION-*.json stamp, found 2" in parsed["checks"]["problems"]
    assert parsed["scan"]["commit"] is None


def test_a_symlinked_results_file_is_not_read(capsys, tmp_path) -> None:
    folder = report_dir(tmp_path)
    real = tmp_path / "elsewhere.jsonl"
    (folder / "CLAUDE-SECURITY-RESULTS.jsonl").rename(real)
    (folder / "CLAUDE-SECURITY-RESULTS.jsonl").symlink_to(real)
    assert claude_security.detect(folder) is None
    code = main(
        [
            "issue-import-from-scan",
            "parse-claude-security",
            "--source",
            str(folder),
            "--out-dir",
            str(tmp_path / "s"),
        ]
    )
    assert code != 0
    assert not (tmp_path / "s").exists()


@pytest.mark.parametrize(
    "content", ['{"format": "asvs"}', '{"format": "anthropic-oss-scanner"}', "[]", "not json"]
)
def test_detect_ignores_other_folders(tmp_path, content) -> None:
    assert claude_security.detect(tmp_path) is None
    (tmp_path / "index.json").write_text(content)
    assert claude_security.detect(tmp_path) is None


def test_detect_needs_the_stamp_beside_the_results(tmp_path) -> None:
    (tmp_path / "CLAUDE-SECURITY-RESULTS.jsonl").write_text(json.dumps(RECORDS[0]) + "\n")
    assert claude_security.detect(tmp_path) is None
