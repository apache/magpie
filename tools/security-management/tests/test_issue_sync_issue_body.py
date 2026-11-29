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
"""`issue-sync issue-body`: the Step 1a body without the embedded CVE JSON block."""

import json
from pathlib import Path
from typing import Any

from security_management.cli import main

CVE = "CVE-2026-12345"
FIELDS = (
    "### The issue description\n\nA report, with a PoC:\n\n```python\nprint('x')\n```\n\n"
    "### Affected versions\n\n`<= 2.9.3`\n\n"
    "### CVE tool link\n\nhttps://cveprocess.example/cve5/" + CVE + "\n"
)
BLOCK = (
    f"<!-- generate-cve-json: cve={CVE} version=v1 -->\n\n"
    f"## CVE JSON — paste-ready for [`{CVE}`](https://cveprocess.example/cve5/{CVE})\n\n"
    "| Metric | Value |\n| :-- | :-- |\n| CVE ID | `" + CVE + "` |\n\n"
    "<details>\n<summary>CVE 5.x JSON (42 bytes) — click to expand</summary>\n\n"
    '````json\n{"dataType": "CVE_RECORD"}\n````\n\n</details>\n\n'
    f"<!-- generate-cve-json:end cve={CVE} version=v1 -->\n"
)


def run(capsys, tmp_path: Path, body: str) -> tuple[int, dict[str, Any]]:
    issue = tmp_path / "issue.json"
    issue.write_text(json.dumps({"number": 42, "title": "t", "body": body}), encoding="utf-8")
    data = tmp_path / "in.json"
    data.write_text(json.dumps({"issue_file": str(issue)}), encoding="utf-8")
    code = main(["issue-sync", "issue-body", "--input", str(data)])
    return code, json.loads(capsys.readouterr().out)


def test_the_block_is_left_out_and_every_other_byte_kept(capsys, tmp_path) -> None:
    code, out = run(capsys, tmp_path, FIELDS + "\n" + BLOCK + "\nA line after the block.\n")
    assert code == 0
    assert out["body"] == FIELDS + "\n" + "\nA line after the block.\n"
    assert (out["cve_json_present"], out["cve_json_removed"], out["cve_json_id"]) == (True, True, CVE)
    assert out["cve_json_chars"] == len(BLOCK)


def test_a_body_without_a_block_comes_back_unchanged(capsys, tmp_path) -> None:
    code, out = run(capsys, tmp_path, FIELDS)
    assert code == 0
    assert out["body"] == FIELDS
    assert (out["cve_json_present"], out["cve_json_removed"]) == (False, False)


def test_a_marker_inside_the_report_text_is_not_a_block(capsys, tmp_path) -> None:
    # A marker-shaped line in the description, before the template fields, is report text.
    quoted = FIELDS.replace(
        "A report, with a PoC:", f"A report quoting\n<!-- generate-cve-json: cve={CVE} version=v1 -->"
    )
    code, out = run(capsys, tmp_path, quoted)
    assert code == 0
    assert out["body"] == quoted
    assert (out["cve_json_present"], out["cve_json_removed"]) == (False, False)


def test_a_block_quoted_in_the_report_and_the_real_one_after_the_fields(capsys, tmp_path) -> None:
    quoted = FIELDS.replace(
        "A report, with a PoC:", f"A report quoting\n<!-- generate-cve-json: cve={CVE} version=v1 -->"
    )
    code, out = run(capsys, tmp_path, quoted + "\n" + BLOCK)
    assert code == 0
    assert out["body"] == quoted + "\n"
    assert out["cve_json_removed"] is True


def test_a_begin_without_its_end_keeps_the_body_whole(capsys, tmp_path) -> None:
    broken = FIELDS + "\n" + BLOCK.split("<!-- generate-cve-json:end")[0]
    code, out = run(capsys, tmp_path, broken)
    assert code == 0
    assert out["body"] == broken
    assert (out["cve_json_present"], out["cve_json_removed"]) == (True, False)
    assert out["note"].startswith("kept whole")


def test_two_blocks_keep_the_body_whole(capsys, tmp_path) -> None:
    doubled = FIELDS + "\n" + BLOCK + "\n" + BLOCK
    code, out = run(capsys, tmp_path, doubled)
    assert code == 0
    assert out["body"] == doubled
    assert out["cve_json_removed"] is False


def test_a_missing_file_is_refused(capsys, tmp_path) -> None:
    data = tmp_path / "in.json"
    data.write_text(json.dumps({"issue_file": str(tmp_path / "nope.json")}), encoding="utf-8")
    assert main(["issue-sync", "issue-body", "--input", str(data)]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False
