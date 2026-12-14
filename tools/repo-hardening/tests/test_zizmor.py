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
"""Offline workflow evidence, from the CLI to the zizmor process boundary."""

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest
from repo_health_config.hardening import validate

from repo_hardening import load_catalogue
from repo_hardening import zizmor as tool


def config(root, body, *, personal=False):
    layer = root / (".apache-magpie-local" if personal else ".apache-magpie-overrides")
    layer.mkdir(exist_ok=True)
    (layer / "repo-health-config.md").write_text(f"```yaml\nrepo_health:\n{body}\n```\n", encoding="utf-8")


def finding(root, audit, trigger=None):
    symbolic = {
        "key": {"Local": {"verbatim_path": str(root / ".github/workflows/test.yml")}},
        "kind": "Primary",
        "annotation": f"{trigger} is almost always used insecurely",
    }
    concrete = {"location": {"start_point": {"row": 3}}, "feature": "private source"}
    return {
        "ident": audit,
        "determinations": {"severity": "High"},
        "locations": [{"symbolic": {"kind": "Hidden"}}, {"symbolic": symbolic, "concrete": concrete}],
    }


@pytest.fixture
def scanner(tmp_path, monkeypatch):
    """Record the generated config while it exists and replay the subprocess results in order."""
    results = []
    calls = []

    def run(cmd, **kwargs):
        assert cmd[0] == "zizmor" and "--offline" in cmd and "--no-ignores" in cmd
        assert cmd[-2:] == ["--", str(tmp_path)]
        assert "--fix" not in cmd
        if "--config" in cmd:
            path = Path(cmd[cmd.index("--config") + 1])
            assert path.parent.parent == tmp_path
            calls.append(json.loads(path.read_text())["rules"])
        else:
            assert "--no-config" in cmd
            calls.append(None)
        response = results.pop(0)
        if isinstance(response, Exception):
            raise response
        code, rows, stderr = response
        return subprocess.CompletedProcess(
            cmd, code, rows if isinstance(rows, bytes) else json.dumps(rows), stderr
        )

    monkeypatch.setattr(tool.subprocess, "run", run)
    return results, calls


def invoke(root, capsys, *args, code=0):
    assert tool.main([str(root), "--project-root", str(root), "--scratch", str(root), *args]) == code
    output = capsys.readouterr()
    assert "private source" not in output.out
    assert not list(root.glob("*/zizmor.yml"))
    report = json.loads(output.out)
    assert report["ok"] is (code == 0)
    return report, output.err


@pytest.mark.parametrize("code", range(11, 15))
def test_evidence_and_unmapped_diagnostics(tmp_path, capsys, scanner, code):
    results, calls = scanner
    audits = ["excessive-permissions", "unpinned-images", "unpinned-uses", "dependabot-cooldown", "other"]
    results.append((code, [finding(tmp_path, a) for a in audits], b""))
    report, _ = invoke(tmp_path, capsys)
    assert calls == [{}]
    assert report["source"] == "zizmor"
    assert [f["measure_ids"] for f in report["findings"]] == [
        ["H-WF-01"],
        ["H-WF-02"],
        ["H-WF-02"],
        ["H-DP-01"],
        [],
    ]
    assert report["findings"][-1] == {
        "audit": "other",
        "severity": "High",
        "path": ".github/workflows/test.yml",
        "line": 4,
        "measure_ids": [],
    }
    assert "results" not in report and "checks" not in report


def test_rule_filter_and_personal_opt_out_keep_required_trigger(tmp_path, capsys, scanner):
    results, calls = scanner
    config(tmp_path, "  hardening:\n    opt_out:\n      H-WF-02: {reason: migration, until: 2001-01-01}")
    config(
        tmp_path,
        """  workflow_security_audit:
    enabled_rules: [injection, unpinned-actions]
  hardening:
    opt_out:
      H-WF-04: {reason: reviewed}
    opt_out_categories: [H-DP]""",
        personal=True,
    )
    results.extend(
        [
            (0, [], b""),
            (
                14,
                [finding(tmp_path, "dangerous-triggers", t) for t in ["workflow_run", "pull_request_target"]],
                b"",
            ),
        ]
    )
    report, _ = invoke(tmp_path, capsys)
    disabled = {"excessive-permissions", "template-injection", "dangerous-triggers", "dependabot-cooldown"}
    assert calls == [{a: {"disable": True} for a in disabled}, None]
    assert report["trigger_pass"]
    assert [f["trigger"] for f in report["findings"]] == ["pull_request_target"]
    assert report["findings"][0]["measure_ids"] == ["H-WF-04"]
    assert report["opted_out"] == {"H-WF-04": {"personal": True}, "H-DP-01": {"personal": True}}


def test_until_inclusive():
    cfg, errors = validate({"opt_out": {"H-WF-01": {"reason": "test", "until": "2028-02-29"}}})
    assert not errors
    assert tool.opt_outs({"H-WF-01"}, cfg, date(2028, 2, 29)) == {"H-WF-01": False}
    assert tool.opt_outs({"H-WF-01"}, cfg, date(2028, 3, 1)) == {}


def test_shared_audit_stays_enabled_for_active_measure(monkeypatch, tmp_path, capsys, scanner):
    catalogue = load_catalogue()
    other = next(m for m in catalogue["measure"] if m["id"] == "H-WF-03")
    other["zizmor_audits"].append("unpinned-uses")
    monkeypatch.setattr(tool, "load_catalogue", lambda: catalogue)
    config(tmp_path, "  hardening:\n    opt_out:\n      H-WF-02: {reason: migration}")
    results, calls = scanner
    results.append((13, [finding(tmp_path, "unpinned-uses")], b""))
    report, _ = invoke(tmp_path, capsys)
    assert set(calls[0]) == {"unpinned-images", "impostor-commit"}
    assert report["opted_out"] == {"H-WF-02": {"personal": False}}
    assert report["findings"][0]["measure_ids"] == ["H-WF-02", "H-WF-03"]


@pytest.mark.parametrize(
    "block",
    [
        "  hardening:\n    opt_out:\n      H-WF-02: {reason: ''}",
        "  workflow_security_audit:\n    enabled_rules: [other]",
        "  workflow_security_audit:\n    enabled_rules: injection",
    ],
)
def test_invalid_config_stops_before_scan(tmp_path, capsys, scanner, block):
    config(tmp_path, block)
    report, _ = invoke(tmp_path, capsys, code=1)
    assert report["errors"] and not scanner[1]


@pytest.mark.parametrize(
    "response",
    [
        (1, [], b"access denied"),
        (10, [], b""),
        (15, [], b""),
        (0, b"{", b""),
        (14, [], b""),
        (0, {}, b""),
        (0, [], b"collection warning"),
        PermissionError("denied"),
        subprocess.TimeoutExpired("zizmor", 300),
    ],
)
def test_incomplete_scan_is_not_clean(tmp_path, capsys, scanner, response):
    scanner[0].append(response)
    report, stderr = invoke(tmp_path, capsys, code=1)
    assert report["errors"]
    if isinstance(response, tuple) and response[2]:
        assert response[2].decode() in stderr


@pytest.mark.parametrize("personal", [False, True])
def test_inline_parent_cannot_silently_drop_filters(tmp_path, capsys, scanner, personal):
    path = tmp_path / ".apache-magpie-overrides/repo-health-config.md"
    path.parent.mkdir()
    inline = (
        "hardening: {opt_out_categories: [H-WF]}"
        if personal
        else "workflow_security_audit: {enabled_rules: [injection]}"
    )
    path.write_text(f"```yaml\nrepo_health: {{{inline}}}\n```")
    if personal:
        config(tmp_path, "  workflow_security_audit: {enabled_rules: [injection]}", personal=True)
    report, _ = invoke(tmp_path, capsys, code=1)
    assert "repo_health: on its own line" in report["errors"][0] and not scanner[1]


def test_blank_severity_is_not_a_valid_finding(tmp_path, capsys, scanner):
    row = finding(tmp_path, "unpinned-uses")
    row["determinations"]["severity"] = " "
    scanner[0].append((14, [row], b""))
    report, _ = invoke(tmp_path, capsys, code=1)
    assert not report["findings"] and "invalid diagnostic" in report["errors"][0]


def test_partial_and_failed_mandatory_pass(tmp_path, capsys, scanner):
    scanner[0].extend(
        [
            (14, [finding(tmp_path, "artipacked"), {}], b"collection warning"),
            (1, [finding(tmp_path, "dangerous-triggers", "pull_request_target")], b"trigger scan failed"),
        ]
    )
    report, stderr = invoke(tmp_path, capsys, "--enabled-rules", "injection", code=1)
    assert "collection warning" in stderr and "trigger scan failed" in stderr
    assert report["trigger_pass"] and len(report["findings"]) == 2
    assert report["findings"][1]["trigger"] == "pull_request_target"
    assert any("invalid diagnostic" in e for e in report["errors"])


def test_timeout_preserves_stderr_and_complete_diagnostics(tmp_path, capsys, scanner):
    output = json.dumps([finding(tmp_path, "dangerous-triggers", "pull_request_target")]).encode()
    scanner[0].append(subprocess.TimeoutExpired("zizmor", 300, output=output, stderr=b"incomplete scan"))
    report, stderr = invoke(tmp_path, capsys, code=1)
    assert "incomplete scan" in stderr
    assert "zizmor: timed out" in report["errors"]
    assert report["findings"][0]["trigger"] == "pull_request_target"


def test_missing_scanner_skips_trigger_pass_until_retry(tmp_path, capsys, scanner):
    scanner[0].extend([FileNotFoundError("missing"), (0, [], b""), (0, [], b"")])
    args = ("--enabled-rules", "injection")
    report, _ = invoke(tmp_path, capsys, *args, code=1)
    assert report["errors"] and not report["trigger_pass"]
    clean, _ = invoke(tmp_path, capsys, *args)
    assert clean["trigger_pass"] and not clean["findings"]


@pytest.mark.parametrize(
    "name", ["action.yml", ".github/workflows/ci.yaml", "dependabot.yml", ".pre-commit-config.yaml"]
)
def test_symlinked_input_is_refused_before_scan(tmp_path, capsys, scanner, name):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(tmp_path.parent / "outside.yml")
    report, _ = invoke(tmp_path, capsys, "--enabled-rules", "injection", code=1)
    assert not scanner[1] and not report["trigger_pass"]


def test_anchor_warning_is_visible_and_does_not_mask_a_collection_error(tmp_path, capsys, scanner):
    warning = b" WARN zizmor: one or more inputs contains YAML anchors; see documentation"
    scanner[0].extend([(0, [], warning), (0, [], warning + b"\n WARN failed to parse input")])
    report, stderr = invoke(tmp_path, capsys)
    assert "YAML anchors" in stderr and not report["errors"]
    report, _ = invoke(tmp_path, capsys, code=1)
    assert report["errors"]


def test_real_offline_scan(tmp_path, capsys, monkeypatch):
    """Progress must not fail a run, nor a log filter hide a collection warning."""
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir(parents=True)
    workflow = workflows / "test.yml"
    clean = """name: Test
on: push
permissions: {}
concurrency:
  group: test
  cancel-in-progress: true
jobs:
  test:
    name: Test
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""
    workflow.write_text(clean)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/example.yml").symlink_to(tmp_path / "missing.yml")
    monkeypatch.delenv("RUST_LOG", raising=False)
    report, stderr = invoke(tmp_path, capsys)
    assert not report["findings"] and not stderr
    assert "results" not in report and "checks" not in report

    workflow.write_text(clean.replace("{}", "write-all").replace("push", "workflow_run"))
    report, _ = invoke(tmp_path, capsys)
    assert any(f["measure_ids"] == ["H-WF-01"] for f in report["findings"])
    assert any(f.get("trigger") == "workflow_run" for f in report["findings"])

    config(tmp_path, "  hardening:\n    opt_out_categories: [H-WF]")
    workflow.write_text(
        clean.replace("push", "[pull_request_target, workflow_run] # zizmor: ignore[dangerous-triggers]")
    )
    report, _ = invoke(tmp_path, capsys)
    assert "H-WF-04" in report["opted_out"]
    assert [f.get("trigger") for f in report["findings"] if "trigger" in f] == ["pull_request_target"]

    monkeypatch.setenv("RUST_LOG", "error")
    (workflows / "broken.yml").write_text("broken: {")
    report, stderr = invoke(tmp_path, capsys, code=1)
    assert stderr and report["errors"]
    assert any(f.get("trigger") == "pull_request_target" for f in report["findings"])


def test_enabled_rules_flag_needs_at_least_one_class(tmp_path):
    # An empty `--enabled-rules` would silently narrow the scan to no rule class.
    with pytest.raises(SystemExit) as exit_info:
        tool.main([str(tmp_path), "--enabled-rules"])
    assert exit_info.value.code == 2
