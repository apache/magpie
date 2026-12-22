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

"""Tests for `repo-health-state.json`: location, load, atomic save, fingerprint and schedule."""

import json
import os
import stat
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from setup_preflight import layers
from setup_preflight import repo_hardening as rh
from setup_preflight import repo_health_state as rhs

NOW = datetime(2026, 12, 12, 15, 40, tzinfo=UTC)
FP = "sha256:" + "0" * 64


def _state(**hardening: object) -> rhs.State:
    return {"schema_version": 1, "hardening": dict(hardening)}


# --- location -------------------------------------------------------------------


def test_unadopted_state_lives_in_the_git_common_dir(project: Path) -> None:
    assert rhs.state_path(project) == project / ".git" / "apache-magpie" / "repo-health-state.json"


def test_state_sits_next_to_the_stamp(project: Path) -> None:
    assert rhs.state_path(project).parent == layers.stamp_dir(project)


def test_adopted_state_lives_in_the_local_layer(project: Path) -> None:
    (project / ".apache-magpie.lock").write_text("", encoding="utf-8")
    assert rhs.state_path(project) == project / ".apache-magpie-local" / "repo-health-state.json"


def test_linked_worktree_shares_the_unadopted_state(tmp_path: Path) -> None:
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n", encoding="utf-8")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    assert rhs.state_path(wt) == rhs.state_path(main)


def test_adopted_worktree_reads_the_main_checkout_state(tmp_path: Path) -> None:
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n", encoding="utf-8")
    (main / ".apache-magpie.lock").write_text("", encoding="utf-8")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    (wt / ".apache-magpie.lock").write_text("", encoding="utf-8")
    rhs.save(main, rhs.record_suggestion(rhs.empty_state(), NOW))
    assert rhs.load(wt)["hardening"] == {"last_suggested_at": "2026-12-12T15:40:00Z"}
    # The worktree writes its own layer, never the main checkout's.
    assert rhs.save(wt, rhs.empty_state()) == wt / ".apache-magpie-local" / "repo-health-state.json"
    assert rhs.load(main)["hardening"] == {"last_suggested_at": "2026-12-12T15:40:00Z"}


def test_legacy_in_tree_state_is_not_read(project: Path) -> None:
    legacy = project / ".apache-magpie-local"
    legacy.mkdir()
    (legacy / "repo-health-state.json").write_text(
        json.dumps(_state(last_checked_at="2026-01-01T00:00:00Z")), encoding="utf-8"
    )
    assert rhs.load(project) == rhs.empty_state()


# --- load -----------------------------------------------------------------------


def test_missing_file_is_the_empty_state(project: Path) -> None:
    assert rhs.load(project) == {"schema_version": 1, "hardening": {}}
    assert not rhs.state_path(project).parent.exists(), "a read never creates the layer"


def test_round_trip(project: Path) -> None:
    state = rhs.record_check(rhs.empty_state(), {"H-BR-01": "PASS", "H-CL-02": "GAP"}, "1", FP, NOW)
    state["hardening"]["external_answers"] = {"H-RL-01": {"answer": "yes", "at": "2026-12-12"}}
    rhs.save(project, state)
    assert rhs.load(project) == state


def test_full_design_example_loads(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text(
        json.dumps(
            _state(
                last_checked_at="2026-12-12T15:40:00Z",
                last_suggested_at="2026-12-12T15:40:00Z",
                catalogue_version="1",
                inputs_fingerprint=FP,
                results={"H-BR-01": "PASS", "H-CL-02": "GAP", "H-MN-01": "UNKNOWN", "H-BR-08": "OPTED-OUT"},
                external_answers={"H-RL-01": {"answer": "yes", "at": "2026-12-12"}},
            )
        ),
        encoding="utf-8",
    )
    assert rhs.load_file(path)["hardening"]["results"]["H-BR-08"] == "OPTED-OUT"


def test_other_top_level_blocks_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    state = {"schema_version": 1, "hardening": {}, "other": {"x": 1}}
    rhs.save_file(path, state)
    assert rhs.load_file(path)["other"] == {"x": 1}


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        json.dumps({"hardening": {}}),
        json.dumps({"schema_version": 2, "hardening": {}}),
        json.dumps({"schema_version": "1", "hardening": {}}),
        json.dumps({"schema_version": True, "hardening": {}}),
        json.dumps({"schema_version": 1, "hardening": []}),
        json.dumps(_state(results={"H-BR-01": "MAYBE"})),
        json.dumps(_state(results={"H-BR-01": ["PASS"]})),
        json.dumps(_state(results=[])),
        json.dumps(_state(last_checked_at="yesterday")),
        json.dumps(_state(last_checked_at="2026-12-12T15:40:00")),
        json.dumps(_state(last_suggested_at=5)),
        json.dumps(_state(catalogue_version=1)),
        json.dumps(_state(external_answers={"H-RL-01": "yes"})),
        json.dumps(_state(external_answers={"H-RL-01": {"answer": "yes"}})),
        json.dumps(_state(external_answers={"H-RL-01": {"answer": True, "at": "2026-12-12"}})),
        json.dumps(_state(surprise=1)),
    ],
)
def test_unusable_file_is_a_clear_error(tmp_path: Path, content: str) -> None:
    path = tmp_path / "repo-health-state.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(rhs.StateError, match=str(path)):
        rhs.load_file(path)


def test_undecodable_file_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "repo-health-state.json"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(rhs.StateError, match="cannot read"):
        rhs.load_file(path)


def test_corrupt_file_is_never_overwritten(project: Path) -> None:
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True)
    path.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(rhs.StateError):
        rhs.load(project)
    with pytest.raises(rhs.StateError):
        rhs.save(project, rhs.empty_state())
    assert path.read_text(encoding="utf-8") == "{corrupt"


def test_unknown_schema_version_is_never_overwritten(project: Path) -> None:
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema_version": 9}), encoding="utf-8")
    with pytest.raises(rhs.StateError, match="schema_version"):
        rhs.save(project, rhs.empty_state())
    assert json.loads(path.read_text(encoding="utf-8")) == {"schema_version": 9}


# --- save -----------------------------------------------------------------------


def test_save_creates_the_layer_and_sets_modes(project: Path) -> None:
    path = rhs.save(project, rhs.empty_state())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) & 0o077 == 0


def test_save_tightens_the_mode_of_an_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "repo-health-state.json"
    path.write_text(json.dumps(rhs.empty_state()), encoding="utf-8")
    path.chmod(0o644)
    rhs.save_file(path, rhs.empty_state())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_save_ignores_the_umask(tmp_path: Path) -> None:
    old = os.umask(0)
    try:
        rhs.save_file(tmp_path / "repo-health-state.json", rhs.empty_state())
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "repo-health-state.json").stat().st_mode) == 0o600


def test_save_refuses_an_invalid_state(tmp_path: Path) -> None:
    path = tmp_path / "repo-health-state.json"
    with pytest.raises(rhs.StateError):
        rhs.save_file(path, _state(results={"H-BR-01": "NOPE"}))
    assert list(tmp_path.iterdir()) == []


def test_failed_write_leaves_the_old_file_and_no_temporary(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "repo-health-state.json"
    old = rhs.record_suggestion(rhs.empty_state(), NOW)
    rhs.save_file(path, old)
    before = path.read_bytes()

    def boom(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(rhs.os, "fsync", boom)
    with pytest.raises(OSError, match="disk full"):
        rhs.save_file(path, rhs.record_suggestion(old, NOW + timedelta(days=1)))
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["repo-health-state.json"]


def test_failed_replace_leaves_no_partial_file(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "repo-health-state.json"

    def boom(src: str, dst: object) -> None:
        raise OSError("rename failed")

    monkeypatch.setattr(rhs.os, "replace", boom)
    with pytest.raises(OSError, match="rename failed"):
        rhs.save_file(path, rhs.empty_state())
    assert list(tmp_path.iterdir()) == []


def test_interrupted_serialisation_writes_nothing(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "repo-health-state.json"
    rhs.save_file(path, rhs.empty_state())
    before = path.read_bytes()

    def boom(*args: object, **kwargs: object) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(rhs.json, "dumps", boom)
    with pytest.raises(KeyboardInterrupt):
        rhs.save_file(path, rhs.empty_state())
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["repo-health-state.json"]


def test_save_writes_through_a_fresh_file_not_a_planted_link(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.txt"
    elsewhere.write_text("keep", encoding="utf-8")
    layer = tmp_path / "layer"
    layer.mkdir()
    (layer / ".repo-health-state.json.tmp").symlink_to(elsewhere)
    rhs.save_file(layer / "repo-health-state.json", rhs.empty_state())
    assert elsewhere.read_text(encoding="utf-8") == "keep"


def test_saved_file_is_sorted_json(tmp_path: Path) -> None:
    path = tmp_path / "repo-health-state.json"
    rhs.save_file(path, rhs.record_check(rhs.empty_state(), {"B": "GAP", "A": "PASS"}, "1", FP, NOW))
    text = path.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert text.index('"A"') < text.index('"B"')


# --- updates --------------------------------------------------------------------


def test_record_check_replaces_results_and_keeps_the_rest() -> None:
    state = _state(
        last_suggested_at="2026-12-01T00:00:00Z",
        results={"H-OLD-01": "GAP"},
        external_answers={"H-RL-01": {"answer": "yes", "at": "2026-12-01"}},
    )
    updated = rhs.record_check(state, {"H-BR-01": "PASS"}, "2", FP, NOW)
    assert updated["hardening"] == {
        "last_checked_at": "2026-12-12T15:40:00Z",
        "last_suggested_at": "2026-12-01T00:00:00Z",
        "catalogue_version": "2",
        "inputs_fingerprint": FP,
        "results": {"H-BR-01": "PASS"},
        "external_answers": {"H-RL-01": {"answer": "yes", "at": "2026-12-01"}},
    }
    assert state["hardening"]["results"] == {"H-OLD-01": "GAP"}, "the input is not modified"


def test_record_check_refuses_an_unknown_result() -> None:
    with pytest.raises(rhs.StateError):
        rhs.record_check(rhs.empty_state(), {"H-BR-01": "FAIL"}, "1", FP, NOW)


def test_record_suggestion_sets_only_its_timestamp() -> None:
    state = rhs.record_check(rhs.empty_state(), {"H-BR-01": "PASS"}, "1", FP, NOW)
    later = rhs.record_suggestion(state, NOW + timedelta(days=30))
    assert later["hardening"]["last_suggested_at"] == "2027-01-11T15:40:00Z"
    assert later["hardening"]["last_checked_at"] == state["hardening"]["last_checked_at"]


def test_timestamps_are_stored_in_utc() -> None:
    plus_two = timezone(timedelta(hours=2))
    state = rhs.record_suggestion(rhs.empty_state(), datetime(2026, 12, 12, 17, 40, 12, 999, tzinfo=plus_two))
    assert state["hardening"]["last_suggested_at"] == "2026-12-12T15:40:12Z"


def test_naive_timestamps_are_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        rhs.record_suggestion(rhs.empty_state(), datetime(2026, 12, 12))


# --- inputs fingerprint ---------------------------------------------------------


def _hardening_tree(root: Path) -> None:
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("on: push\n", encoding="utf-8")
    (root / ".github" / "actions" / "setup").mkdir(parents=True)
    (root / ".github" / "actions" / "setup" / "action.yml").write_text("runs: {}\n", encoding="utf-8")
    (root / ".asf.yaml").write_text("github: {}\n", encoding="utf-8")
    (root / ".github" / "dependabot.yml").write_text("version: 2\n", encoding="utf-8")
    (root / "CODEOWNERS").write_text("* @someone\n", encoding="utf-8")
    (root / "SECURITY.md").write_text("# Policy\n", encoding="utf-8")


def test_fingerprint_format(tmp_path: Path) -> None:
    value = rhs.inputs_fingerprint(tmp_path)
    assert value.startswith("sha256:")
    assert len(value) == len("sha256:") + 64


def test_fingerprint_is_stable(tmp_path: Path) -> None:
    _hardening_tree(tmp_path)
    assert rhs.inputs_fingerprint(tmp_path) == rhs.inputs_fingerprint(tmp_path)


def test_fingerprint_does_not_depend_on_location_or_mtime(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    _hardening_tree(one)
    _hardening_tree(two)
    os.utime(two / ".asf.yaml", (0, 0))
    assert rhs.inputs_fingerprint(one) == rhs.inputs_fingerprint(two)


def test_empty_tree_fingerprint_is_stable(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert rhs.inputs_fingerprint(tmp_path / "a") == rhs.inputs_fingerprint(tmp_path / "b")


@pytest.mark.parametrize(
    "change",
    [
        lambda r: (r / ".asf.yaml").write_text("github: {x: 1}\n", encoding="utf-8"),
        lambda r: (r / ".asf.yaml").unlink(),
        lambda r: (r / ".github" / "workflows" / "ci.yml").write_text("on: pull_request\n", encoding="utf-8"),
        lambda r: (r / ".github" / "workflows" / "new.yml").write_text("on: push\n", encoding="utf-8"),
        lambda r: (r / ".github" / "workflows" / "ci.yml").rename(r / ".github" / "workflows" / "ci2.yml"),
        lambda r: (r / ".github" / "actions" / "setup" / "action.yml").write_text("x\n", encoding="utf-8"),
        lambda r: (r / ".github" / "dependabot.yml").write_text("version: 3\n", encoding="utf-8"),
        lambda r: (r / ".github" / "dependabot.yaml").write_text("version: 2\n", encoding="utf-8"),
        lambda r: (r / "docs").mkdir() or (r / "docs" / "CODEOWNERS").write_text("*\n", encoding="utf-8"),
        lambda r: (r / ".github" / "CODEOWNERS").write_text("*\n", encoding="utf-8"),
        lambda r: (r / "CODEOWNERS").write_text("* @other\n", encoding="utf-8"),
        lambda r: (r / "SECURITY.md").unlink(),
        lambda r: (r / ".github" / "SECURITY.md").write_text("# Policy\n", encoding="utf-8"),
        lambda r: (r / ".github" / "workflows" / "ci.yml").unlink(),
    ],
)
def test_fingerprint_moves_when_an_input_changes(tmp_path: Path, change) -> None:
    _hardening_tree(tmp_path)
    before = rhs.inputs_fingerprint(tmp_path)
    change(tmp_path)
    assert rhs.inputs_fingerprint(tmp_path) != before


@pytest.mark.parametrize(
    "change",
    [
        lambda r: (r / "README.md").write_text("hello\n", encoding="utf-8"),
        lambda r: (r / ".github" / "ISSUE_TEMPLATE.md").write_text("x\n", encoding="utf-8"),
        lambda r: (r / "src").mkdir() or (r / "src" / "SECURITY.md").write_text("x\n", encoding="utf-8"),
        lambda r: (r / ".git").mkdir() or (r / ".git" / "HEAD").write_text("ref\n", encoding="utf-8"),
    ],
)
def test_fingerprint_ignores_other_files(tmp_path: Path, change) -> None:
    _hardening_tree(tmp_path)
    before = rhs.inputs_fingerprint(tmp_path)
    change(tmp_path)
    assert rhs.inputs_fingerprint(tmp_path) == before


def test_missing_and_empty_inputs_are_distinct(tmp_path: Path) -> None:
    missing = rhs.inputs_fingerprint(tmp_path)
    (tmp_path / ".asf.yaml").write_text("", encoding="utf-8")
    empty_file = rhs.inputs_fingerprint(tmp_path)
    (tmp_path / ".asf.yaml").unlink()
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    empty_dir = rhs.inputs_fingerprint(tmp_path)
    assert len({missing, empty_file, empty_dir}) == 3


def test_moving_content_between_files_changes_the_fingerprint(tmp_path: Path) -> None:
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "a.yml").write_text("ab", encoding="utf-8")
    (wf / "b.yml").write_text("c", encoding="utf-8")
    before = rhs.inputs_fingerprint(tmp_path)
    (wf / "a.yml").write_text("a", encoding="utf-8")
    (wf / "b.yml").write_text("bc", encoding="utf-8")
    assert rhs.inputs_fingerprint(tmp_path) != before


def test_links_are_recorded_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.yml").write_text("one\n", encoding="utf-8")
    repo = tmp_path / "repo"
    wf = repo / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "linked.yml").symlink_to(outside / "x.yml")
    (wf / "dir").symlink_to(outside, target_is_directory=True)
    before = rhs.inputs_fingerprint(repo)
    (outside / "x.yml").write_text("two\n", encoding="utf-8")
    (outside / "y.yml").write_text("new\n", encoding="utf-8")
    assert rhs.inputs_fingerprint(repo) == before
    (wf / "linked.yml").unlink()
    (wf / "linked.yml").symlink_to(outside / "y.yml")
    assert rhs.inputs_fingerprint(repo) != before


# --- schedule -------------------------------------------------------------------


def _checked(at: str, fingerprint: str = FP, suggested: str | None = None) -> dict[str, object]:
    block: dict[str, object] = {"last_checked_at": at, "inputs_fingerprint": fingerprint}
    if suggested is not None:
        block["last_suggested_at"] = suggested
    return {"schema_version": 1, "hardening": block}


def test_never_checked_is_due() -> None:
    assert rhs.is_due(rhs.empty_state(), 28, FP, NOW) == (True, rhs.DUE_NEVER_CHECKED)


def test_within_the_interval_is_not_due() -> None:
    state = _checked("2026-12-01T00:00:00Z")
    assert rhs.is_due(state, 28, FP, NOW) == (False, rhs.NOT_DUE)


def test_interval_elapsed_is_due() -> None:
    state = _checked("2026-11-01T00:00:00Z")
    assert rhs.is_due(state, 28, FP, NOW) == (True, rhs.DUE_INTERVAL_ELAPSED)


def test_interval_boundary_is_due() -> None:
    state = _checked(rhs.format_timestamp(NOW - timedelta(days=28)))
    assert rhs.is_due(state, 28, FP, NOW) == (True, rhs.DUE_INTERVAL_ELAPSED)
    state = _checked(rhs.format_timestamp(NOW - timedelta(days=28) + timedelta(seconds=1)))
    assert rhs.is_due(state, 28, FP, NOW) == (False, rhs.NOT_DUE)


def test_a_later_suggestion_restarts_the_timer() -> None:
    state = _checked("2026-10-01T00:00:00Z", suggested="2026-12-10T00:00:00Z")
    assert rhs.is_due(state, 28, FP, NOW) == (False, rhs.NOT_DUE)


def test_a_suggestion_alone_starts_the_timer() -> None:
    state = rhs.record_suggestion(rhs.empty_state(), NOW - timedelta(days=1))
    assert rhs.is_due(state, 28, FP, NOW) == (False, rhs.NOT_DUE)
    assert rhs.is_due(state, 28, FP, NOW + timedelta(days=28)) == (True, rhs.DUE_INTERVAL_ELAPSED)


def test_changed_fingerprint_is_due_even_inside_the_interval() -> None:
    state = _checked("2026-12-12T00:00:00Z")
    assert rhs.is_due(state, 28, "sha256:" + "1" * 64, NOW) == (True, rhs.DUE_INPUTS_CHANGED)


def test_interval_zero_is_never_due_by_time() -> None:
    assert rhs.is_due(_checked("2020-01-01T00:00:00Z"), 0, FP, NOW) == (False, rhs.NOT_DUE_INTERVAL_OFF)
    assert rhs.is_due(rhs.empty_state(), 0, FP, NOW) == (False, rhs.NOT_DUE_INTERVAL_OFF)


def test_interval_zero_still_notices_a_changed_fingerprint() -> None:
    state = _checked("2026-12-12T00:00:00Z")
    assert rhs.is_due(state, 0, "sha256:" + "1" * 64, NOW) == (True, rhs.DUE_INPUTS_CHANGED)


def test_is_due_refuses_bad_arguments() -> None:
    with pytest.raises(ValueError, match="negative"):
        rhs.is_due(rhs.empty_state(), -1, FP, NOW)
    with pytest.raises(ValueError, match="timezone"):
        rhs.is_due(rhs.empty_state(), 28, FP, datetime(2026, 12, 12))


def test_schedule_end_to_end(project: Path) -> None:
    _hardening_tree(project)
    fingerprint = rhs.inputs_fingerprint(project)
    assert rhs.is_due(rhs.load(project), 28, fingerprint, NOW)[0]
    rhs.save(project, rhs.record_check(rhs.load(project), {"H-BR-01": "GAP"}, "1", fingerprint, NOW))
    later = NOW + timedelta(days=3)
    assert rhs.is_due(rhs.load(project), 28, rhs.inputs_fingerprint(project), later) == (False, rhs.NOT_DUE)
    (project / ".github" / "workflows" / "ci.yml").write_text("on: pull_request\n", encoding="utf-8")
    assert rhs.is_due(rhs.load(project), 28, rhs.inputs_fingerprint(project), later) == (
        True,
        rhs.DUE_INPUTS_CHANGED,
    )


# --- the hardening guide block ----------------------------------------------------


def _guide_block(**overrides: object) -> dict:
    block: dict = {
        "status": "paused",
        "started_at": "2026-12-12T15:00:00Z",
        "learning": {"depth": "targeted", "known_terms": ["sha-pinning"]},
        "pointer": "memory",
        "profile": "asf",
        "project_type": "library",
        "target_level": 3,
        "review_policy": "rtc",
        "audit_checked_at": "2026-12-12T15:30:00Z",
        "plan": [
            {"id": "H-BR-01", "level": 1, "status": "applied", "note": "done", "at": "2026-12-12T15:35:00Z"},
            {"id": "H-CL-02", "level": 2, "status": "pending", "new": True},
        ],
        "later": ["H-RL-01"],
    }
    block.update(overrides)
    return block


def test_guide_absent_reads_none() -> None:
    assert rhs.guide(rhs.empty_state()) is None


def test_record_guide_roundtrip(tmp_path: Path) -> None:
    state = rhs.record_guide(rhs.empty_state(), _guide_block(), NOW)
    path = tmp_path / "state.json"
    rhs.save_file(path, state)
    loaded = rhs.guide(rhs.load_file(path))
    assert loaded == {**_guide_block(), "updated_at": "2026-12-12T15:40:00Z"}


def test_guide_rejects_unknown_status() -> None:
    with pytest.raises(rhs.StateError, match=r"hardening_guide\.status"):
        rhs.record_guide(rhs.empty_state(), _guide_block(status="dormant"), NOW)


def test_guide_rejects_bad_item_status() -> None:
    plan = [{"id": "H-BR-01", "level": 1, "status": "done"}]
    with pytest.raises(rhs.StateError, match=r"hardening_guide\.plan"):
        rhs.record_guide(rhs.empty_state(), _guide_block(plan=plan), NOW)


def test_guide_rejects_unknown_key() -> None:
    with pytest.raises(rhs.StateError, match="bogus"):
        rhs.record_guide(rhs.empty_state(), _guide_block(bogus=1), NOW)


@pytest.mark.parametrize(
    "overrides",
    [
        {"learning": {"depth": "deep", "known_terms": []}},
        {"learning": {"depth": "full", "known_terms": "x"}},
        {"pointer": "cloud"},
        {"target_level": 6},
        {"target_level": True},
        {"review_policy": "other"},
        {"later": "H-RL-01"},
        {"plan": [{"id": "H-X", "level": 9, "status": "pending"}]},
        {"plan": [{"id": "H-X", "level": 1, "status": "pending", "new": "yes"}]},
        {"plan": [{"id": "H-X", "level": 1, "status": "pending", "extra": 1}]},
        {"plan": [{"id": "H-X", "level": 1, "status": "pending", "pinned": "yes"}]},
        {"deferred": "H-RL-01"},
        {"deferred": [1]},
        {"step": 0},
        {"step": 8},
        {"step": True},
        {"step": "3"},
    ],
)
def test_guide_rejects_bad_values(overrides: dict) -> None:
    with pytest.raises(rhs.StateError, match="hardening_guide"):
        rhs.record_guide(rhs.empty_state(), _guide_block(**overrides), NOW)


def test_guide_accepts_deferred_step_and_pinned() -> None:
    plan = [{"id": "H-BR-08", "level": 5, "status": "pending", "pinned": True}]
    block = _guide_block(plan=plan, deferred=["H-RL-01"], step=6)
    state = rhs.record_guide(rhs.empty_state(), block, NOW)
    assert rhs.guide(state) == {**block, "updated_at": "2026-12-12T15:40:00Z"}


def test_guide_accepts_a_session_saved_before_the_audit() -> None:
    block = _guide_block(
        profile=None,
        project_type=None,
        target_level=None,
        review_policy=None,
        audit_checked_at=None,
        plan=[],
        later=[],
        deferred=[],
        pointer="unasked",
        step=3,
    )
    state = rhs.record_guide(rhs.empty_state(), block, NOW)
    saved = rhs.guide(state)
    assert saved is not None
    assert saved["plan"] == []


def test_record_check_keeps_guide() -> None:
    state = rhs.record_guide(rhs.empty_state(), _guide_block(), NOW)
    updated = rhs.record_check(state, {"H-BR-01": "PASS"}, "2", FP, NOW)
    assert rhs.guide(updated) == rhs.guide(state)


def test_clear_guide_removes_block() -> None:
    state = rhs.record_guide(rhs.empty_state(), _guide_block(), NOW)
    cleared = rhs.clear_guide(state)
    assert rhs.guide(cleared) is None
    assert "hardening_guide" not in cleared
    assert rhs.guide(state) is not None, "the input is not modified"


def test_legacy_state_file_has_no_guide(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    rhs.save_file(path, _state(results={"H-BR-01": "PASS"}))
    loaded = rhs.load_file(path)
    assert rhs.guide(loaded) is None
    rhs.save_file(path, loaded)
    assert rhs.GUIDE_KEY not in rhs.load_file(path)


@pytest.mark.parametrize("missing", ["plan", "status"])
def test_guide_missing_required_key_is_an_error(missing: str) -> None:
    block = _guide_block()
    del block[missing]
    state = {**rhs.empty_state(), "hardening_guide": block}
    with pytest.raises(rhs.StateError, match=missing):
        rhs.validate_guide(block)
    with pytest.raises(rhs.StateError, match=missing):
        rhs.guide(state)


def _future_guide_file(project: Path) -> Path:
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    block = _guide_block(future_key=1, plan=[{"id": "H-BR-01", "level": 1, "status": "pending", "later": 2}])
    state = {**_state(results={"H-BR-01": "GAP"}), "hardening_guide": block}
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def test_an_unknown_guide_key_does_not_stop_load_record_check_or_save(project: Path) -> None:
    _future_guide_file(project)
    state = rhs.load(project)
    updated = rhs.record_check(state, {"H-BR-01": "PASS"}, "2", FP, NOW)
    rhs.save(project, updated)
    reloaded = rhs.load(project)
    assert reloaded["hardening"]["results"] == {"H-BR-01": "PASS"}
    assert reloaded["hardening_guide"]["future_key"] == 1, "the guide block is kept as it was"
    with pytest.raises(rhs.StateError, match="future_key"):
        rhs.guide(reloaded)


def test_an_unknown_guide_key_does_not_make_the_check_unreadable_when_due(project: Path) -> None:
    overrides = project / ".apache-magpie-overrides"
    overrides.mkdir(exist_ok=True)
    (overrides / "repo-health-config.md").write_text(
        "# Repo health\n\n```yaml\nrepo_health:\n  hardening:\n    check_interval_days: 28\n```\n",
        encoding="utf-8",
    )
    _future_guide_file(project)
    facts = rh.due(project, NOW)
    assert facts is not None
    assert facts["reason"] != rh.DUE_STATE_UNREADABLE


def test_clear_guide_drops_a_malformed_block() -> None:
    state = {**rhs.empty_state(), "hardening_guide": {"status": "dormant"}, "other": {"kept": True}}
    cleared = rhs.clear_guide(rhs.validate(state))
    assert "hardening_guide" not in cleared and cleared["other"] == {"kept": True}


def test_a_guide_block_that_is_not_an_object_still_fails_load() -> None:
    with pytest.raises(rhs.StateError, match="not an object"):
        rhs.validate({**rhs.empty_state(), "hardening_guide": []})
