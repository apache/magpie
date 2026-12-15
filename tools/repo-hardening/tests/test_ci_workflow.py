# SPDX-License-Identifier: Apache-2.0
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

"""Check the installed weekly workflow and the decision on both check outputs."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from repo_hardening import measures
from repo_hardening.checks_files import run_checks
from repo_hardening.selection import applicable
from repo_hardening.yaml_subset import loads

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "plugins/magpie-setup/templates/workflows/repo-hardening.yml"
ACTION = ROOT / "tools/repo-hardening/action.yml"


def test_installed_workflow(fixture_repo):
    repo = fixture_repo("hardened")
    sha = "a" * 40
    workflow = TEMPLATE.read_text(encoding="utf-8").replace("<MAGPIE_COMMIT_SHA>", sha)
    (repo / ".github/workflows/repo-hardening.yml").write_text(workflow, encoding="utf-8")
    data = loads(workflow)
    assert set(data["on"]) == {"schedule", "workflow_dispatch"}
    (schedule,) = data["on"]["schedule"]
    assert re.fullmatch(r"\d+ \d+ \* \* [0-6]", schedule["cron"])
    assert data["permissions"] == {"contents": "read"}
    job = data["jobs"]["audit"]
    assert job["timeout-minutes"] == 15
    assert "permissions" not in job
    checkout, audit = job["steps"]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["persist-credentials"] is False
    assert audit["uses"] == f"apache/magpie/tools/repo-hardening@{sha}"

    selection = {"profile": "delegated", "measures": applicable(measures(), "delegated")}
    results = run_checks(selection, repo)["results"]
    assert not [row for row in results if row["status"] == "GAP"]


@pytest.mark.parametrize(
    ("opt_out", "findings", "active", "failure"),
    [
        (False, [], 0, None),
        (True, [], 0, None),
        (True, [["H-WF-04"]], 0, None),
        (True, [["H-WF-04", "H-WF-01"]], 1, None),
        (True, [[]], 1, None),
        (True, [], None, "scan"),
        (True, [], None, "summary"),
    ],
)
def test_weekly_gate(tmp_path, fixture_repo, opt_out, findings, active, failure):
    if not shutil.which("jq") or not shutil.which("bash"):
        if os.environ.get("CI"):
            pytest.fail("The weekly workflow requires bash and jq")
        pytest.skip("bash or jq unavailable")
    repo = fixture_repo("hardened")
    (repo / "SECURITY.md").unlink()
    if opt_out:
        config = repo / ".apache-magpie-overrides" / "repo-health-config.md"
        config.parent.mkdir(exist_ok=True)
        config.write_text(
            "```yaml\nrepo_health:\n  hardening:\n    opt_out:\n      H-CC-01: {reason: external policy}\n```\n",
            encoding="utf-8",
        )
    # Run the file checks and report. Supply the independent zizmor command's output at its boundary.
    scan = {"ok": True, "opted_out": {"H-WF-04": {}}, "findings": [{"measure_ids": ids} for ids in findings]}
    stub = 'repo-hardening-zizmor() { echo "$SCAN"; return "$SCAN_EXIT"; }\n'
    script = loads(ACTION.read_text(encoding="utf-8"))["runs"]["steps"][-1]["run"]
    summary = (tmp_path / "missing" if failure == "summary" else tmp_path) / "step-summary"
    result = subprocess.run(
        ["bash", "-c", stub + script],
        cwd=repo,
        env={
            "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
            "GITHUB_STEP_SUMMARY": str(summary),
            "TMPDIR": str(tmp_path),
            "RUNNER_TEMP": str(tmp_path),
            "SCAN": json.dumps(scan),
            "SCAN_EXIT": "1" if failure == "scan" else "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert json.dumps(scan) in result.stdout, result.stderr
    assert not list(repo.rglob("repo-health-state.json"))
    if failure:
        assert result.returncode == 2
        assert "::error::" in result.stdout
        assert not summary.exists()
        return
    gaps = int(not opt_out)
    assert result.returncode == int(bool(gaps or active))
    report = summary.read_text()
    assert f"| File gaps | {gaps} |" in report
    assert f"| zizmor findings | {active} |" in report
    assert ("::error::" in result.stdout) == bool(gaps or active)
