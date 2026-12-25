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
import types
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
    out = _start(project, capsys, summary_file, "--known-term", "code-owners")
    assert out["ok"] is True
    assert out["session"]["status"] == "active"
    assert out["session"]["learning"] == {"depth": "full", "known_terms": ["code-owners"]}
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
        project,
        capsys,
        "set-learning",
        "--depth",
        "targeted",
        "--known-term",
        "sha-pinning",
        "--known-term",
        "oidc",
    )
    assert code == 0
    assert out["session"]["learning"] == {"depth": "targeted", "known_terms": ["sha-pinning", "oidc"]}


@pytest.mark.parametrize("term", ["CODEOWNERS", "SHA pinning", "a--b", "a-", "x" * 41, ""])
def test_known_terms_must_be_slugs(project, capsys, summary_file, term):
    code, out = _run(
        project, capsys, "start", "--summary", str(summary_file), "--depth", "full", "--known-term", term
    )
    assert (code, out["ok"]) == (1, False)
    assert "known term" in out["error"]
    assert not _state_file(project).exists()
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "set-learning", "--depth", "brief", "--known-term", term)
    assert (code, out["ok"]) == (1, False)
    assert _state_file(project).read_bytes() == before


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


def test_start_without_summary_then_pause_with_step(project, capsys):
    code, out = _run(project, capsys, "start", "--depth", "targeted", "--known-term", "oidc")
    assert code == 0, out
    assert out["session"]["plan"] == [] and out["session"]["audit_checked_at"] is None
    code, out = _run(project, capsys, "pause", "--step", "3", now=LATER)
    assert (code, out["session"]["status"], out["session"]["step"]) == (0, "paused", 3)
    assert "Paused at step: 3" in out["recap"]
    code, out = _run(project, capsys, "pause")
    assert code == 0 and "step" not in out["session"]


def test_resume_clears_the_step(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "pause", "--step", "5")
    assert (code, out["session"]["step"]) == (0, 5)
    code, out = _run(project, capsys, "resume")
    assert (code, out["session"]["status"]) == (0, "active")
    assert "step" not in out["session"]
    assert "Paused at step" not in out["recap"]


def test_pause_rejects_a_bad_step(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "pause", "--step", "9")
    assert (code, out["ok"]) == (1, False)
    assert "step" in out["error"]


def test_start_replace_keeps_the_pointer(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    _run(project, capsys, "set-pointer", "memory")
    out = _start(project, capsys, summary_file, "--replace")
    assert out["session"]["pointer"] == "memory"


def test_defer_and_pull(project, capsys, summary_file, tmp_path):
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "defer", "--measure", "H-BR-01")
    assert code == 0, out
    assert out["session"]["later"] == ["H-BR-01"] and out["session"]["deferred"] == ["H-BR-01"]
    code, out = _run(project, capsys, "pull", "--measure", "H-BR-01", "--summary", str(summary_file))
    assert code == 0, out
    pulled = next(i for i in out["session"]["plan"] if i["id"] == "H-BR-01")
    assert (pulled["level"], pulled["pinned"]) == (1, True)
    assert out["session"]["later"] == [] and out["session"]["deferred"] == []


def test_pull_without_summary_uses_catalogue_level(project, capsys, tmp_path):
    path = tmp_path / "beyond.json"
    path.write_text(json.dumps(_summary(_row("H-BR-01", 1), _row("H-BR-08", 5))), encoding="utf-8")
    _start(project, capsys, path)
    code, out = _run(project, capsys, "pull", "--measure", "H-BR-08")
    assert code == 0, out
    assert out["session"]["plan"][-1] == {
        "id": "H-BR-08",
        "level": 5,
        "status": "pending",
        "pinned": True,
        "at": "2026-12-21T10:00:00Z",
    }


def test_defer_and_pull_refuse_unknown(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    code, out = _run(project, capsys, "defer", "--measure", "H-BR-08")
    assert (code, out["ok"]) == (1, False)
    code, out = _run(project, capsys, "pull", "--measure", "H-BR-01")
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


# --- refusals and malformed input -----------------------------------------------


def _write_guide_block(project: Path, block: dict) -> Path:
    rhs = state_module(preflight_dir(None, project))
    state = rhs.record_check(
        rhs.empty_state(), {"H-BR-01": "GAP"}, "1", "abc", datetime(2026, 12, 20, tzinfo=UTC)
    )
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({**state, rhs.GUIDE_KEY: block, "other_family": {"kept": True}}), encoding="utf-8"
    )
    return path


MALFORMED = {"status": "paused", "updated_at": "2026-12-20T00:00:00Z", "plan": [], "future_key": 1}


@pytest.mark.parametrize("command", ["show", "resume", "pause", "finish"])
def test_a_malformed_session_is_a_clear_error(project, capsys, command):
    path = _write_guide_block(project, MALFORMED)
    before = path.read_bytes()
    code, out = _run(project, capsys, command)
    assert (code, out["ok"]) == (1, False)
    assert "cannot be read" in out["error"] and "future_key" in out["error"]
    assert path.read_bytes() == before


def test_start_refuses_a_malformed_session_unless_replaced(project, capsys, summary_file):
    _write_guide_block(project, MALFORMED)
    code, out = _run(project, capsys, "start", "--summary", str(summary_file), "--depth", "full")
    assert (code, out["ok"]) == (1, False)
    assert "--replace" in out["error"]
    out = _start(project, capsys, summary_file, "--replace")
    assert out["session"]["status"] == "active"


def test_discard_clears_a_malformed_session_and_keeps_the_rest(project, capsys):
    path = _write_guide_block(project, MALFORMED)
    code, out = _run(project, capsys, "discard")
    assert (code, out["ok"]) == (0, True), out
    after = json.loads(path.read_text(encoding="utf-8"))
    assert "hardening_guide" not in after
    assert after["hardening"]["results"] == {"H-BR-01": "GAP"}
    assert after["other_family"] == {"kept": True}


def test_discard_without_a_session_errors(project, capsys):
    code, out = _run(project, capsys, "discard")
    assert (code, out["ok"]) == (1, False)


def test_mark_refuses_verified(project, capsys, summary_file):
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "mark", "--measure", "H-BR-01", "--status", "verified")
    assert (code, out["ok"]) == (1, False)
    assert "reconcile" in out["error"]
    assert _state_file(project).read_bytes() == before


@pytest.mark.parametrize("status", ["in_progress", "applied", "opt-out-proposed"])
def test_defer_refuses_a_measure_not_pending_or_skipped(project, capsys, summary_file, status):
    _start(project, capsys, summary_file)
    _run(project, capsys, "mark", "--measure", "H-BR-01", "--status", status)
    before = _state_file(project).read_bytes()
    code, out = _run(project, capsys, "defer", "--measure", "H-BR-01")
    assert (code, out["ok"]) == (1, False)
    assert status in out["error"]
    assert _state_file(project).read_bytes() == before


@pytest.mark.parametrize("missing", ["priority", "status", "id"])
def test_a_summary_row_missing_a_field_is_refused(project, capsys, tmp_path, missing):
    row = _row("H-BR-01", 1)
    del row[missing]
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(_summary(row)), encoding="utf-8")
    code, out = _run(project, capsys, "start", "--summary", str(path), "--depth", "full")
    assert (code, out["ok"]) == (1, False)
    assert "results[0]" in out["error"]
    assert not _state_file(project).exists()


def test_a_measure_id_without_a_category_does_not_crash(project, capsys, summary_file, tmp_path):
    _start(project, capsys, summary_file)
    fresh = tmp_path / "fresh.json"
    fresh.write_text(
        json.dumps(_summary(_row("H-BR-01", 1), {**_row("H-BR-01", 1), "id": "BOGUS"})), encoding="utf-8"
    )
    code, out = _run(project, capsys, "reconcile", "--summary", str(fresh))
    assert code == 0, out
    assert "BOGUS" in [i["id"] for i in out["session"]["plan"]]


@pytest.mark.parametrize("error", [KeyError("priority"), IndexError("list index out of range")])
def test_unexpected_shapes_become_a_json_error(project, capsys, summary_file, monkeypatch, error):
    _start(project, capsys, summary_file)
    before = _state_file(project).read_bytes()

    def broken(*_args):
        raise error

    monkeypatch.setattr(guide, "reconcile", broken)
    code, out = _run(project, capsys, "reconcile", "--summary", str(summary_file))
    assert (code, out["ok"]) == (1, False)
    assert "unexpected shape" in out["error"]
    assert _state_file(project).read_bytes() == before


@pytest.mark.parametrize("missing", ["DEPTHS", "guide"])
def test_an_older_checker_is_named(project, capsys, monkeypatch, missing):
    real = state_module(preflight_dir(None, project))
    old = types.SimpleNamespace(**{name: getattr(real, name) for name in dir(real) if name != missing})
    monkeypatch.setattr(guide, "state_module", lambda _directory: old)
    code, out = _run(project, capsys, "show")
    assert (code, out["ok"]) == (1, False)
    assert out["error"] == "the installed checker predates the guide; run setup update"
