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

"""Tests for the scheduled suggestion to run `repo-hardening-audit`."""

import json
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from setup_preflight import cli, core, sections
from setup_preflight import repo_hardening as rh
from setup_preflight import repo_health_state as rhs

from .conftest import personal

NOW = datetime(2026, 12, 12, 15, 40, tzinfo=UTC)
TEMPLATE = (
    Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup" / "templates" / "repo-health-config.md"
)


def _config(body: str) -> str:
    return "# Repo health\n\n```yaml\n" + textwrap.dedent(body).strip("\n") + "\n```\n"


def _commit_config(root: Path, body: str) -> None:
    overrides = root / ".apache-magpie-overrides"
    overrides.mkdir(exist_ok=True)
    (overrides / "repo-health-config.md").write_text(_config(body), encoding="utf-8")


HARDENING = """
repo_health:
  ci_runner_audit:
    retired_labels: []
  hardening:
    management_model: self-admin   # a comment
    check_interval_days: {days}
"""


# --- reading the interval -------------------------------------------------------


def test_no_config_means_nothing_to_suggest(project: Path) -> None:
    assert rh.interval_days(project) is None
    assert rh.due(project, NOW) is None


def test_a_config_without_a_hardening_block_means_nothing_to_suggest(project: Path) -> None:
    _commit_config(project, "repo_health:\n  ci_runner_audit:\n    retired_labels: []\n")
    assert rh.interval_days(project) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("14", 14),
        ("0", 0),
        ("null", 28),
        ("~", 28),
        ("-3", 28),
        ("2.5", 28),
        ("true", 28),
        ('"7"', 28),
        ("", 28),
    ],
)
def test_interval_from_the_committed_block(project: Path, value: str, expected: int) -> None:
    _commit_config(project, HARDENING.format(days=value))
    assert rh.interval_days(project) == expected


def test_absent_interval_takes_the_default(project: Path) -> None:
    _commit_config(project, "repo_health:\n  hardening:\n    share_state: false\n")
    assert rh.interval_days(project) == rh.DEFAULT_CHECK_INTERVAL_DAYS


def test_an_interval_nested_deeper_is_not_the_block_s_own(project: Path) -> None:
    _commit_config(
        project,
        """
        repo_health:
          hardening:
            cloud:
              check_interval_days: 3
        """,
    )
    assert rh.interval_days(project) == rh.DEFAULT_CHECK_INTERVAL_DAYS


def test_a_hardening_key_outside_repo_health_is_not_the_block(project: Path) -> None:
    _commit_config(project, "other:\n  hardening:\n    check_interval_days: 3\n")
    assert rh.interval_days(project) is None


def test_commented_out_and_unfenced_blocks_are_ignored(project: Path) -> None:
    overrides = project / ".apache-magpie-overrides"
    overrides.mkdir()
    text = (
        "repo_health:\n  hardening:\n    check_interval_days: 3\n\n"
        "<!--\n```yaml\nrepo_health:\n  hardening:\n    check_interval_days: 3\n```\n-->\n"
    )
    (overrides / "repo-health-config.md").write_text(text, encoding="utf-8")
    assert rh.interval_days(project) is None


def test_the_template_block_reads_as_the_default(project: Path) -> None:
    overrides = project / ".apache-magpie-overrides"
    overrides.mkdir()
    (overrides / "repo-health-config.md").write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    assert rh.interval_days(project) == 28


def test_a_personal_copy_enables_the_suggestion_but_not_its_interval(project: Path) -> None:
    layer = personal(project)
    layer.mkdir(parents=True)
    (layer / "repo-health-config.md").write_text(_config(HARDENING.format(days=3)), encoding="utf-8")
    assert rh.interval_days(project) == rh.DEFAULT_CHECK_INTERVAL_DAYS


def test_the_committed_interval_wins_over_a_personal_copy(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=10))
    layer = personal(project)
    layer.mkdir(parents=True)
    (layer / "repo-health-config.md").write_text(_config(HARDENING.format(days=3)), encoding="utf-8")
    assert rh.interval_days(project) == 10


# --- the suggestion -------------------------------------------------------------


def test_never_checked_is_due_with_no_gap_count(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    facts = rh.due(project, NOW)
    assert facts == {
        "skill": "repo-hardening-audit",
        "reason": rhs.DUE_NEVER_CHECKED,
        "interval_days": 28,
        "gap_count": None,
        "last_checked_at": None,
    }


def test_elapsed_interval_carries_the_last_gap_count(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    checked = rhs.record_check(
        rhs.empty_state(),
        {"H-BR-01": "PASS", "H-CL-02": "GAP", "H-WF-01": "GAP", "H-MN-01": "UNKNOWN"},
        "1",
        rhs.inputs_fingerprint(project),
        NOW - timedelta(days=30),
    )
    rhs.save(project, checked)
    facts = rh.due(project, NOW)
    assert facts is not None
    assert facts["reason"] == rhs.DUE_INTERVAL_ELAPSED
    assert facts["gap_count"] == 2
    assert facts["last_checked_at"] == rhs.format_timestamp(NOW - timedelta(days=30))


def test_within_the_interval_nothing_is_due(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    rhs.save(project, rhs.record_check(rhs.empty_state(), {}, "1", rhs.inputs_fingerprint(project), NOW))
    assert rh.due(project, NOW + timedelta(days=1)) is None


def test_a_changed_input_is_due_even_with_the_timer_off(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=0))
    rhs.save(project, rhs.record_check(rhs.empty_state(), {}, "1", rhs.inputs_fingerprint(project), NOW))
    assert rh.due(project, NOW + timedelta(days=400)) is None
    (project / "SECURITY.md").write_text("contact\n", encoding="utf-8")
    facts = rh.due(project, NOW + timedelta(days=1))
    assert facts is not None
    assert facts["reason"] == rhs.DUE_INPUTS_CHANGED
    assert facts["gap_count"] == 0


def test_an_unreadable_state_is_returned_not_raised(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    facts = rh.due(project, NOW)
    assert facts is not None
    assert facts["reason"] == rh.DUE_STATE_UNREADABLE
    assert "not valid JSON" in str(facts["error"])


# --- recording ------------------------------------------------------------------


def test_recording_restarts_the_timer(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    rh.record_suggestion(project, NOW)
    state = rhs.load(project)
    assert state["hardening"]["last_suggested_at"] == rhs.format_timestamp(NOW)
    assert rh.due(project, NOW + timedelta(days=27)) is None
    assert rh.due(project, NOW + timedelta(days=28)) is not None


def test_recording_stops_a_suggested_change_from_repeating(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    rhs.save(
        project,
        rhs.record_check(rhs.empty_state(), {"H-BR-01": "GAP"}, "1", rhs.inputs_fingerprint(project), NOW),
    )
    workflows = project / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("on: push\n", encoding="utf-8")
    assert rh.due(project, NOW + timedelta(hours=1)) is not None
    rh.record_suggestion(project, NOW + timedelta(hours=1))
    assert rh.due(project, NOW + timedelta(hours=2)) is None
    state = rhs.load(project)
    assert state["hardening"]["results"] == {"H-BR-01": "GAP"}
    assert state["hardening"]["last_checked_at"] == rhs.format_timestamp(NOW)
    (workflows / "ci.yml").write_text("on: pull_request\n", encoding="utf-8")
    assert rh.due(project, NOW + timedelta(hours=3)) is not None


def test_record_suggestion_without_a_fingerprint_keeps_the_stored_one() -> None:
    fingerprint = "sha256:" + "1" * 64
    state = rhs.record_check(rhs.empty_state(), {}, "1", fingerprint, NOW)
    assert (
        rhs.record_suggestion(state, NOW + timedelta(days=1))["hardening"]["inputs_fingerprint"]
        == fingerprint
    )


def test_recording_refuses_to_replace_an_unreadable_state(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = rhs.state_path(project)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert rh.main(["record-suggestion", "--project-root", str(project)]) == 1
    assert path.read_text(encoding="utf-8") == "{not json"
    assert "left as it is" in capsys.readouterr().out


def test_record_suggestion_command_writes_the_state(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert rh.main(["record-suggestion", "--project-root", str(project)]) == 0
    assert json.loads(capsys.readouterr().out) == {"recorded": str(rhs.state_path(project))}
    state = rhs.load(project)
    assert state["hardening"]["inputs_fingerprint"] == rhs.inputs_fingerprint(project)
    assert "last_suggested_at" in state["hardening"]


def test_due_command_prints_the_facts(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert rh.main(["due", "--project-root", str(project)]) == 0
    assert json.loads(capsys.readouterr().out) == {"due": None}


# --- the pre-flight ---------------------------------------------------------------


def test_core_wraps_the_facts_in_an_end_of_run_item(project: Path) -> None:
    _commit_config(project, HARDENING.format(days=28))
    [item] = core.repo_hardening_suggestions(project, NOW)
    assert (item.scope, item.code, item.section) == ("end-of-run", "repo-hardening-due", "repo-hardening")
    assert item.facts["reason"] == rhs.DUE_NEVER_CHECKED
    assert core.repo_hardening_suggestions(project / "elsewhere", NOW) == []


def test_the_section_ships_and_names_the_record_command() -> None:
    assert "repo-hardening" in sections.available()
    text = sections.for_findings(["repo-hardening"])["repo-hardening"]
    assert "record-suggestion" in text
    assert "repo-hardening-audit" in text


def _preflight(project: Path, *extra: str, capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    listing = project.parent / "plugins.json"
    listing.write_text("[]", encoding="utf-8")
    argv = [
        "--skill",
        "issue-triage",
        "--project-root",
        str(project),
        "--plugin-list",
        str(listing),
        "--no-cache",
        "--no-welcome",
        "--no-oversize",
        "--verify-interval-days",
        "0",
        "--isolated-setup-interval-days",
        "0",
        *extra,
    ]
    assert cli.main(argv) == 0
    return json.loads(capsys.readouterr().out)


def _codes(verdict: dict[str, object]) -> list[str]:
    items = verdict.get("findings", [])
    assert isinstance(items, list)
    return [entry["code"] for entry in items]


def test_the_preflight_suggests_and_can_be_told_not_to(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _commit_config(project, HARDENING.format(days=28))
    assert "repo-hardening-due" in _codes(_preflight(project, capsys=capsys))
    assert "repo-hardening-due" not in _codes(_preflight(project, "--no-repo-hardening", capsys=capsys))


def test_the_preflight_is_silent_without_the_block(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "repo-hardening-due" not in _codes(_preflight(project, capsys=capsys))
