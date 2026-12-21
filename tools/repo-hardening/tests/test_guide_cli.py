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

"""Tests for the ``repo-hardening-guide`` command: start, show, mark, pause, resume, discard."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from repo_hardening import guide
from repo_hardening import results as results_module
from repo_hardening.results import preflight_dir, state_module

NOW = "2026-12-21T10:00:00+00:00"
LATER = "2026-12-22T09:30:00+00:00"


def _row(measure: str, priority: int, status: str = "GAP") -> dict:
    return {
        "id": measure,
        "category": measure.split("-")[1],
        "status": status,
        "priority": priority,
        "route": "apply",
    }


def _summary(*rows: dict, target: int | None = 3) -> dict:
    return {
        "profile": "self-admin",
        "target": {"priority": target, "level": None, "project_type": "library", "source": "flag"},
        "review_policy": "rtc",
        "results": list(rows),
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    return root


@pytest.fixture
def summary_file(tmp_path: Path) -> Path:
    path = tmp_path / "summary.json"
    data = _summary(_row("H-BR-01", 1), _row("H-WF-02", 1), _row("H-DP-01", 3))
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _run(project: Path, capsys: pytest.CaptureFixture[str], *args: str, now: str = NOW) -> tuple[int, dict]:
    code = guide.main([args[0], "--project-root", str(project), "--now", now, *args[1:]])
    captured = capsys.readouterr()
    text = captured.out or captured.err
    return code, json.loads(text)


def _state_file(project: Path) -> Path:
    rhs = state_module(preflight_dir(None, project))
    return rhs.state_path(project)


def _start(project: Path, capsys: pytest.CaptureFixture[str], summary_file: Path, *extra: str) -> dict:
    code, out = _run(project, capsys, "start", "--summary", str(summary_file), "--depth", "full", *extra)
    assert code == 0, out
    return out


def test_start_then_show(project, capsys, summary_file):
    out = _start(project, capsys, summary_file, "--known-term", "CODEOWNERS")
    assert out["ok"] is True
    assert out["session"]["status"] == "active"
    assert out["session"]["learning"] == {"depth": "full", "known_terms": ["CODEOWNERS"]}
    assert [i["id"] for i in out["session"]["plan"]] == ["H-BR-01", "H-WF-02", "H-DP-01"]
    assert "Next measure: H-BR-01" in out["recap"]
    code, shown = _run(project, capsys, "show")
    assert code == 0
    assert shown["session"] == out["session"]


def test_start_refuses_existing_without_replace(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "start", "--summary", str(summary_file), "--depth", "brief")
    assert code == 1
    assert out["ok"] is False
    assert _state_file(project).read_bytes() == before
    code, out = _run(
        project, capsys, "start", "--summary", str(summary_file), "--depth", "brief", "--replace"
    )
    assert code == 0
    assert out["session"]["learning"]["depth"] == "brief"


def test_pause_without_session_errors(project, capsys):
    code, out = _run(project, capsys, "pause")
    assert code == 1
    assert out["ok"] is False
    assert not _state_file(project).exists()


def test_mark_unknown_id_errors(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "mark", "--measure", "H-XX-99", "--status", "applied")
    assert code == 1
    assert out["ok"] is False
    assert _state_file(project).read_bytes() == before


def test_mark_rejects_bad_status_and_long_note(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "mark", "--measure", "H-BR-01", "--status", "done")
    assert (code, out["ok"]) == (1, False)
    code, out = _run(
        project, capsys, "mark", "--measure", "H-BR-01", "--status", "applied", "--note", "x" * 121
    )
    assert (code, out["ok"]) == (1, False)
    assert _state_file(project).read_bytes() == before


def test_mark_records_status_and_note(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(
        project, capsys, "mark", "--measure", "H-BR-01", "--status", "applied", "--note", "PR 12"
    )
    assert code == 0
    item = out["session"]["plan"][0]
    assert (item["status"], item["note"]) == ("applied", "PR 12")
    assert "Next measure: H-WF-02" in out["recap"]


def test_pause_resume_finish_and_pointer(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "pause", now=LATER)
    assert (code, out["session"]["status"]) == (0, "paused")
    assert out["session"]["updated_at"] == "2026-12-22T09:30:00Z"
    code, out = _run(project, capsys, "set-pointer", "memory")
    assert (code, out["session"]["pointer"]) == (0, "memory")
    code, out = _run(project, capsys, "resume")
    assert (code, out["session"]["status"]) == (0, "active")
    code, out = _run(project, capsys, "finish")
    assert (code, out["session"]["status"]) == (0, "finished")


def test_set_learning(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(
        project, capsys, "set-learning", "--depth", "targeted", "--known-term", "SHA", "--known-term", "OIDC"
    )
    assert code == 0
    assert out["session"]["learning"] == {"depth": "targeted", "known_terms": ["SHA", "OIDC"]}


def test_reconcile_reports_changes(project, capsys, summary_file, tmp_path):
    _start(project, capsys, summary_file)
    fresh = tmp_path / "fresh.json"
    fresh.write_text(
        json.dumps(_summary(_row("H-BR-01", 1, "PASS"), _row("H-WF-02", 1), _row("H-DP-01", 3))),
        encoding="utf-8",
    )
    code, out = _run(project, capsys, "reconcile", "--summary", str(fresh))
    assert code == 0
    assert any("H-BR-01" in change for change in out["changes"])
    assert out["session"]["plan"][0]["status"] == "verified"


def test_corrupt_state_never_overwritten(project, capsys, summary_file):
    path = _state_file(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")
    before = path.read_bytes()
    code, out = _run(project, capsys, "start", "--summary", str(summary_file), "--depth", "full")
    assert (code, out["ok"]) == (1, False)
    code, out = _run(project, capsys, "show")
    assert (code, out["ok"]) == (1, False)
    assert path.read_bytes() == before


def test_discard_removes_block_keeps_hardening(project, capsys, summary_file):
    rhs = state_module(preflight_dir(None, project))
    state = rhs.record_check(
        rhs.load(project), {"H-BR-01": "GAP"}, "1", "abc", datetime(2026, 12, 20, tzinfo=UTC)
    )
    rhs.save(project, state)
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "discard")
    assert (code, out["ok"]) == (0, True)
    after = rhs.load(project)
    assert rhs.guide(after) is None
    assert after["hardening"]["results"] == {"H-BR-01": "GAP"}
    code, out = _run(project, capsys, "show")
    assert (code, out["ok"]) == (1, False)


def test_report_after_guide_keeps_guide(project, capsys, summary_file):
    out = _start(project, capsys, summary_file)
    rhs = state_module(preflight_dir(None, project))
    outcome = results_module.Outcome(
        profile="self-admin", catalogue_version="1", today=datetime(2026, 12, 21).date(), rows=[]
    )
    results_module.record_state(
        outcome, project, datetime(2026, 12, 21, 11, tzinfo=UTC), preflight_dir(None, project)
    )
    assert rhs.guide(rhs.load(project))["plan"] == out["session"]["plan"]
