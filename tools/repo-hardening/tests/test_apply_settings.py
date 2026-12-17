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

"""Tests for the settings plan, its command lines, and the verification of each step.

The module under test starts no process; the saved reads `verify` compares
are written by the tests.
"""

import json
import os
import re
import tomllib
from pathlib import Path

import pytest

from repo_hardening import apply_settings, measures
from repo_hardening.apply_settings import (
    APPLY_READS,
    APPLY_WRITES,
    CALLER,
    EXIT_INPUT,
    EXIT_MISMATCH,
    EXIT_OK,
    EXIT_READ_MISSING,
    NO_OPERATION,
    RECIPES,
    Inputs,
    group_of,
    plan_asf,
    plan_requests,
    plan_self_admin,
    run,
)
from repo_hardening.results import has_asf_wording

REPO_ROOT = Path(__file__).resolve().parents[3]
VETTED_OPS_README = REPO_ROOT / "tools" / "vetted-ops" / "README.md"

CATALOGUE = {m["id"]: m for m in measures()}

PLAN_ID = "0a1b2c3d"


@pytest.fixture(autouse=True)
def fixed_plan_id(monkeypatch):
    """Every plan in these tests gets the same id, so the save names can be spelled out."""
    monkeypatch.setattr(apply_settings, "new_plan_id", lambda: PLAN_ID)


def row(measure_id: str, status: str, profile: str, **extra: str) -> dict:
    entry = CATALOGUE[measure_id]
    return {
        "id": measure_id,
        "category": entry["category"],
        "title": entry["title"],
        "status": status,
        "checked_status": status,
        "evidence": "",
        "confirm": extra.get("confirm", ""),
        "source": "api",
        "route": entry["routes"].get(profile),
        "priority": entry["default_priority"],
        "opt_out": None,
    }


def summary(profile: str, rows: list[dict]) -> dict:
    return {"ok": True, "schema": 1, "profile": profile, "catalogue_version": "1", "results": rows}


def write_summary(tmp_path: Path, profile: str, rows: list[dict]) -> Path:
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary(profile, rows)), encoding="utf-8")
    return path


# --- plan: self-admin ------------------------------------------------------------------


def test_steps_follow_the_summary_order_and_lists_a_shared_step_once():
    rows = [
        row("H-MN-01", "GAP", "self-admin"),
        row("H-WF-14", "GAP", "self-admin"),
        row("H-BR-01", "GAP", "self-admin"),
        row("H-WF-01", "GAP", "self-admin"),
        row("H-DP-04", "GAP", "self-admin"),
        row("H-WF-04", "GAP", "self-admin"),  # a workflow change, not a setting
    ]
    plan = plan_self_admin(summary("self-admin", rows), Inputs())
    assert [(s.op, s.params) for s in plan.steps] == [
        ("repo-enable-security-feature", ["secret_scanning"]),
        ("repo-enable-security-feature", ["secret_scanning_push_protection"]),
        ("actions-restrict-workflow-permissions", []),
        ("ruleset-create", []),
        ("repo-enable-security-feature", ["dependabot_alerts"]),
    ]
    assert plan.steps[2].measures == ["H-WF-14", "H-WF-01"]
    assert plan.by_hand == []


def test_pass_and_unknown_measures_get_no_step():
    rows = [row("H-MN-01", "PASS", "self-admin"), row("H-DP-04", "UNKNOWN", "self-admin")]
    assert plan_self_admin(summary("self-admin", rows), Inputs()).steps == []


def test_only_operations_of_the_grant_are_emitted():
    inputs = Inputs(release_branches=("v*-stable",), release_tags=("v*",), required_checks=("ci",))
    rows = [row(mid, "GAP", "self-admin") for mid, m in CATALOGUE.items() if m["applies_to"] == "all"]
    rows.append(row("H-BR-04", "PASS", "self-admin"))
    plan = plan_self_admin(summary("self-admin", rows), inputs)
    assert plan.steps
    assert {s.op for s in plan.steps} <= APPLY_WRITES
    assert "environment-put" not in {s.op for s in plan.steps}
    for step in plan.steps:
        assert step.read["op"] in APPLY_READS
        if step.before is not None:
            assert step.before["op"] in APPLY_READS


def test_rulesets_name_no_team_or_user_and_are_active():
    inputs = Inputs(release_branches=("release/*",), release_tags=("v*",), required_checks=("ci",))
    rows = [
        row(mid, "GAP", "self-admin")
        for mid in ("H-BR-01", "H-BR-03", "H-BR-04", "H-BR-06", "H-BR-07", "H-BR-08")
    ]
    plan = plan_self_admin(summary("self-admin", rows), inputs)
    documents = [s.document for s in plan.steps if s.document is not None]
    assert len(documents) == 6
    for document in documents:
        assert document["enforcement"] == "active"
        assert document["bypass_actors"] == []
        assert "Team" not in json.dumps(document)
    assert documents[1]["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH", "refs/heads/release/*"]
    assert documents[4]["target"] == "tag"


def test_the_write_grant_matches_the_vetted_ops_readme():
    text = VETTED_OPS_README.read_text(encoding="utf-8")
    match = re.search(r'^"repo-hardening-apply"\s*=\s*(\[.*?\])', text, re.MULTILINE | re.DOTALL)
    assert match, "the repo-hardening-apply grant is no longer in the vetted-ops README"
    granted = set(tomllib.loads("grant = " + re.sub(r"#[^\n]*", "", match.group(1)))["grant"])
    # The git-* steps belong to the file changes (vetted-git-publish), not to the settings plan.
    assert {op for op in granted if not op.startswith("git-")} == APPLY_WRITES | APPLY_READS


def test_measures_without_an_operation_or_an_input_are_made_by_hand():
    rows = [
        row("H-SC-02", "GAP", "self-admin"),
        row("H-RL-05", "GAP", "self-admin"),
        row("H-BR-07", "GAP", "self-admin"),
        row("H-BR-04", "GAP", "self-admin"),
        row("H-RL-06", "GAP", "self-admin"),
        row("H-BR-10", "GAP", "self-admin"),
    ]
    plan = plan_self_admin(summary("self-admin", rows), Inputs())
    assert plan.steps == []
    reasons = {item["id"]: item["reason"] for item in plan.by_hand}
    assert reasons["H-SC-02"] == NO_OPERATION
    assert reasons["H-RL-05"] == NO_OPERATION
    assert "--release-tag" in reasons["H-BR-07"]
    assert "--required-check" in reasons["H-BR-04"]
    assert "H-BR-04" in reasons["H-RL-06"]
    assert "organisation admins" in reasons["H-BR-10"]


def test_auto_merge_is_planned_once_required_checks_pass():
    rows = [row("H-BR-04", "PASS", "self-admin"), row("H-RL-06", "GAP", "self-admin")]
    plan = plan_self_admin(summary("self-admin", rows), Inputs())
    assert [(s.op, s.params) for s in plan.steps] == [("repo-set-pr-option", ["allow_auto_merge", "true"])]


def test_every_recipe_names_a_measure_of_the_catalogue():
    assert set(RECIPES) <= set(CATALOGUE)


def test_bad_patterns_are_refused(tmp_path):
    path = write_summary(tmp_path, "self-admin", [row("H-BR-07", "GAP", "self-admin")])
    for bad in ("*", "../x", "v* x", "-v", "v*\n"):
        _, payload, code = run(
            [
                "plan",
                "--summary",
                str(path),
                "--workspace",
                str(tmp_path / "ws"),
                "--out",
                str(tmp_path / "p.json"),
                f"--release-tag={bad}",
            ]
        )
        assert code == EXIT_INPUT, bad
        assert "pattern" in payload["error"]


def test_self_admin_needs_a_workspace(tmp_path):
    path = write_summary(tmp_path, "self-admin", [row("H-MN-01", "GAP", "self-admin")])
    _, payload, code = run(["plan", "--summary", str(path)])
    assert code == EXIT_INPUT
    assert "--workspace" in payload["error"]


# --- plan command lines and verify -------------------------------------------------------


def planned(tmp_path: Path, rows: list[dict], *extra: str) -> tuple[Path, dict, str]:
    path = write_summary(tmp_path, "self-admin", rows)
    out = tmp_path / "plan.json"
    text, payload, code = run(
        ["plan", "--summary", str(path), "--workspace", str(tmp_path / "ws"), "--out", str(out), *extra]
    )
    assert code == EXIT_OK, payload
    return out, json.loads(out.read_text(encoding="utf-8")), text


PREFIX = "~/.claude/magpie/vetted-ops/launcher/vetted-op"


def test_plan_emits_the_exact_command_lines(tmp_path):
    _, plan, text = planned(
        tmp_path,
        [
            row("H-MN-01", "GAP", "self-admin"),
            row("H-WF-14", "GAP", "self-admin"),
            row("H-BR-08", "GAP", "self-admin"),
        ],
    )
    steps = plan["steps"]
    document = str(tmp_path / "ws" / "hardening-settings" / "ruleset-0a1b2c3d-04-H-BR-08.json")
    assert [s["write"] for s in steps] == [
        f"{PREFIX} vetted-op --caller repo-hardening-apply repo-enable-security-feature secret_scanning",
        f"{PREFIX} vetted-op --caller repo-hardening-apply repo-enable-security-feature secret_scanning_push_protection",
        f"{PREFIX} vetted-op --caller repo-hardening-apply actions-restrict-workflow-permissions",
        f"{PREFIX} vetted-op --caller repo-hardening-apply ruleset-create {document}",
    ]
    assert [s["read"]["command"] for s in steps] == [
        f"{PREFIX} vetted-op-read --caller repo-hardening-apply --save hardening-0a1b2c3d-step-01-after.json repo-settings",
        f"{PREFIX} vetted-op-read --caller repo-hardening-apply --save hardening-0a1b2c3d-step-02-after.json repo-settings",
        (
            f"{PREFIX} vetted-op-read --caller repo-hardening-apply --save hardening-0a1b2c3d-step-03-after.json "
            "actions-workflow-permissions"
        ),
        (
            f"{PREFIX} vetted-op-read --caller repo-hardening-apply --save hardening-0a1b2c3d-step-04-after.json "
            "ruleset-get <created-id>"
        ),
    ]
    assert steps[0]["before"]["command"].endswith(
        "--save hardening-0a1b2c3d-step-01-before.json repo-settings"
    )
    assert steps[3]["before"] is None
    assert steps[0]["expect"] == {
        "kind": "fields",
        "fields": {"security_and_analysis.secret_scanning.status": "enabled"},
    }
    for step in steps:
        assert step["write"] in text
        assert step["read"]["command"] in text
    assert '"required_signatures"' in text


def test_every_command_line_names_only_the_grant(tmp_path):
    inputs = ("--release-branch=release/*", "--release-tag=v*", "--required-check=ci")
    rows = [row(mid, "GAP", "self-admin") for mid, m in CATALOGUE.items() if m["applies_to"] == "all"]
    rows.append(row("H-BR-04", "PASS", "self-admin"))
    _, plan, _ = planned(tmp_path, rows, *inputs)
    write = re.compile(rf"^{re.escape(PREFIX)} vetted-op --caller {CALLER} (\S+)")
    read = re.compile(rf"^{re.escape(PREFIX)} vetted-op-read --caller {CALLER} --save \S+ (\S+)")
    for step in plan["steps"]:
        written = write.match(step["write"])
        assert written is not None
        assert written.group(1) in APPLY_WRITES
        assert "environment-put" not in step["write"]
        for entry in (step["before"], step["read"]):
            if entry is not None:
                found = read.match(entry["command"])
                assert found is not None
                assert found.group(1) in APPLY_READS


def test_ruleset_documents_are_written_into_the_workspace(tmp_path):
    _, plan, _ = planned(tmp_path, [row("H-BR-01", "GAP", "self-admin")])
    step = plan["steps"][0]
    path = Path(step["document_path"])
    assert path.parent == tmp_path / "ws" / "hardening-settings"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == step["document"]
    assert on_disk["enforcement"] == "active"
    assert on_disk["bypass_actors"] == []
    assert on_disk["rules"][0]["type"] == "pull_request"


def test_the_module_starts_no_process():
    source = Path(apply_settings.__file__).read_text(encoding="utf-8")
    for word in ("subprocess", "os.system", "os.popen", "Popen", "os.exec", "os.spawn", "urllib", "socket"):
        assert word not in source, word


def save(reads: Path, name: str, data: object) -> None:
    reads.mkdir(exist_ok=True)
    (reads / name).write_text(json.dumps(data), encoding="utf-8")


def security(**status: str) -> dict:
    features = {
        "secret_scanning": {"status": "disabled"},
        "secret_scanning_push_protection": {"status": "disabled"},
    }
    for name, value in status.items():
        features[name] = {"status": value}
    return {"allow_auto_merge": False, "security_and_analysis": features}


def verify(plan: Path, step: int, reads: Path, *extra: str) -> tuple[str, dict, int]:
    return run(["verify", "--plan", str(plan), "--step", str(step), "--reads", str(reads), *extra])


def test_verify_matches_a_field(tmp_path):
    plan, _, _ = planned(tmp_path, [row("H-MN-01", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    save(reads, "hardening-0a1b2c3d-step-01-before.json", security())
    save(reads, "hardening-0a1b2c3d-step-01-after.json", security(secret_scanning="enabled"))
    text, payload, code = verify(plan, 1, reads)
    assert code == EXIT_OK
    assert payload["status"] == "match"
    assert payload["before"] == {"security_and_analysis.secret_scanning.status": "disabled"}
    assert payload["actual"] == {"security_and_analysis.secret_scanning.status": "enabled"}
    assert "Step 1 (H-MN-01): match" in text


def test_verify_shows_a_field_mismatch(tmp_path):
    plan, _, _ = planned(tmp_path, [row("H-WF-14", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    wrong = {"default_workflow_permissions": "write", "can_approve_pull_request_reviews": False}
    save(reads, "hardening-0a1b2c3d-step-01-before.json", wrong)
    save(reads, "hardening-0a1b2c3d-step-01-after.json", wrong)
    text, payload, code = verify(plan, 1, reads)
    assert code == EXIT_MISMATCH
    assert payload["differences"] == ["default_workflow_permissions: 'write', expected 'read'"]
    assert "- Before: " in text
    assert '- Expected: default_workflow_permissions = "read"' in text
    assert "- Actual: " in text


def test_verify_without_the_saved_read(tmp_path):
    plan, _, _ = planned(tmp_path, [row("H-MN-01", "GAP", "self-admin")])
    _, payload, code = verify(plan, 1, tmp_path / "saved")
    assert code == EXIT_READ_MISSING
    assert payload["status"] == "read missing"


def test_verify_dependabot_alerts_by_the_saved_read(tmp_path):
    plan, _, _ = planned(tmp_path, [row("H-DP-04", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    reads.mkdir()
    # The before read failed (alerts off), so vetted-op-read saved nothing.
    assert verify(plan, 1, reads)[2] == EXIT_READ_MISSING
    (reads / "hardening-0a1b2c3d-step-01-after.json").write_bytes(b"")
    _, payload, code = verify(plan, 1, reads)
    assert code == EXIT_OK
    assert (payload["before"], payload["actual"]) == ("off or unreadable", "on")


def live_ruleset(plan: dict, ruleset_id: int, **changes: object) -> dict:
    document = dict(plan["steps"][0]["document"])
    return {"id": ruleset_id, **document, **changes}


def test_verify_a_ruleset_by_the_created_id(tmp_path):
    plan_path, plan, _ = planned(tmp_path, [row("H-BR-01", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    save(reads, "hardening-0a1b2c3d-step-01-after.json", live_ruleset(plan, 42))
    _, payload, code = verify(plan_path, 1, reads, "--created-id", "42")
    assert code == EXIT_OK, payload
    assert payload["before"] == "none (new ruleset)"
    assert payload["actual"]["rules"] == ["pull_request"]


def test_verify_a_ruleset_with_other_parameters_or_id(tmp_path):
    plan_path, plan, _ = planned(tmp_path, [row("H-BR-01", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    weaker = [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}]
    save(
        reads,
        "hardening-0a1b2c3d-step-01-after.json",
        live_ruleset(plan, 7, rules=weaker, enforcement="evaluate"),
    )
    _, payload, code = verify(plan_path, 1, reads, "--created-id", "42")
    assert code == EXIT_MISMATCH
    assert "id: 7, expected 42" in payload["differences"]
    assert "enforcement: 'evaluate', expected 'active'" in payload["differences"]
    assert any(d.startswith("rule pull_request") for d in payload["differences"])


AFTER = f"hardening-{PLAN_ID}-step-01-after.json"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            {"bypass_actors": [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}]},
            "bypass_actors",
        ),
        (
            {"conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": ["refs/heads/hotfix"]}}},
            "ref_name exclude",
        ),
        (
            {"conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH", "~ALL"], "exclude": []}}},
            "ref_name include",
        ),
        ("extra-rule", "rule types"),
    ],
)
def test_verify_a_ruleset_is_exact_on_bypass_conditions_and_rules(tmp_path, change, expected):
    plan_path, plan, _ = planned(tmp_path, [row("H-BR-01", "GAP", "self-admin")])
    if change == "extra-rule":
        change = {"rules": [*plan["steps"][0]["document"]["rules"], {"type": "creation"}]}
    reads = tmp_path / "saved"
    save(reads, AFTER, live_ruleset(plan, 42, **change))
    _, payload, code = verify(plan_path, 1, reads, "--created-id", "42")
    assert code == EXIT_MISMATCH
    assert any(d.startswith(expected) for d in payload["differences"]), payload["differences"]


def test_an_edited_ruleset_document_is_refused(tmp_path):
    plan_path, plan, _ = planned(tmp_path, [row("H-BR-08", "GAP", "self-admin")])
    step = plan["steps"][0]
    assert step["document_sha256"]
    _, payload, code = verify(plan_path, 1, tmp_path / "saved", "--before-write")
    assert code == EXIT_OK, payload
    document = Path(step["document_path"])
    edited = json.loads(document.read_text(encoding="utf-8"))
    edited["bypass_actors"] = [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}]
    document.write_text(json.dumps(edited), encoding="utf-8")
    text, payload, code = verify(plan_path, 1, tmp_path / "saved", "--before-write")
    assert code == EXIT_MISMATCH
    assert "document changed after plan" in text
    reads = tmp_path / "saved"
    save(reads, AFTER, live_ruleset(plan, 42))
    _, payload, code = verify(plan_path, 1, reads, "--created-id", "42")
    assert code == EXIT_MISMATCH
    assert payload["differences"][0].startswith("document changed after plan")


def test_a_document_removed_by_the_write_is_checked_by_the_read_back(tmp_path):
    plan_path, plan, _ = planned(tmp_path, [row("H-BR-08", "GAP", "self-admin")])
    Path(plan["steps"][0]["document_path"]).unlink()
    reads = tmp_path / "saved"
    save(reads, AFTER, live_ruleset(plan, 42))
    assert verify(plan_path, 1, reads, "--created-id", "42")[2] == EXIT_OK
    assert verify(plan_path, 1, reads, "--before-write")[2] == EXIT_MISMATCH


def test_a_save_of_another_plan_is_missing(tmp_path):
    plan_path, _, _ = planned(tmp_path, [row("H-MN-01", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    save(reads, "hardening-ffffffff-step-01-after.json", security(secret_scanning="enabled"))
    _, payload, code = verify(plan_path, 1, reads)
    assert code == EXIT_READ_MISSING
    assert payload["status"] == "read missing"


def test_a_save_older_than_the_plan_is_rejected(tmp_path):
    plan_path, _, _ = planned(tmp_path, [row("H-MN-01", "GAP", "self-admin")])
    reads = tmp_path / "saved"
    save(reads, AFTER, security(secret_scanning="enabled"))
    planned_at = plan_path.stat().st_mtime
    os.utime(reads / AFTER, (planned_at - 60, planned_at - 60))
    _, payload, code = verify(plan_path, 1, reads)
    assert code == EXIT_READ_MISSING
    assert "written after the plan" in payload["differences"][0]


def test_each_plan_gets_its_own_id(tmp_path, monkeypatch):
    monkeypatch.undo()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, first, _ = planned(tmp_path / "a", [row("H-MN-01", "GAP", "self-admin")])
    _, second, _ = planned(tmp_path / "b", [row("H-MN-01", "GAP", "self-admin")])
    assert re.fullmatch(r"[0-9a-f]{8}", first["plan_id"])
    assert first["plan_id"] != second["plan_id"]
    assert f"hardening-{first['plan_id']}-step-01-after.json" == first["steps"][0]["read"]["save"]


def test_verify_a_ruleset_needs_the_created_id(tmp_path):
    plan_path, _, _ = planned(tmp_path, [row("H-BR-08", "GAP", "self-admin")])
    _, payload, code = verify(plan_path, 1, tmp_path / "saved")
    assert code == EXIT_INPUT
    assert "--created-id" in payload["error"]


def test_verify_an_unknown_step_or_plan(tmp_path):
    plan_path, _, _ = planned(tmp_path, [row("H-MN-01", "GAP", "self-admin")])
    assert verify(plan_path, 9, tmp_path)[2] == EXIT_INPUT
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"schema": 1}), encoding="utf-8")
    assert verify(other, 1, tmp_path)[2] == EXIT_INPUT


# --- asf and delegated texts ------------------------------------------------------------


def test_asf_renders_one_ticket_per_group_for_infra_routes():
    rows = [
        row("H-WF-14", "GAP", "asf"),
        row("H-MN-01", "GAP", "asf"),
        row("H-WF-01", "GAP", "asf"),
        row("H-RL-05", "UNKNOWN", "asf", confirm="Immutable releases (Settings, General, Releases)"),
        row("H-BR-01", "GAP", "asf"),  # an .asf.yaml change: not a ticket
    ]
    plan = plan_asf(summary("asf", rows), "example/project")
    assert [(t["group"], t["measures"]) for t in plan.texts] == [
        ("actions", ["H-WF-14", "H-WF-01"]),
        ("features", ["H-MN-01"]),
        ("releases", ["H-RL-05"]),
    ]
    actions = plan.texts[0]
    assert actions["summary"] == "example/project: change GitHub Actions settings"
    assert "INFRA" in actions["description"]
    assert "- H-WF-14:" in actions["description"]
    releases = plan.texts[2]["description"]
    assert "Please also confirm" in releases
    assert "- H-RL-05: Immutable releases" in releases
    assert "<!--" not in actions["description"]


def test_delegated_requests_group_by_recipient_and_carry_no_asf_wording():
    rows = [
        row("H-WF-14", "GAP", "delegated"),
        row("H-MN-01", "GAP", "delegated"),
        row("H-BR-10", "GAP", "delegated"),
        row("H-DP-04", "UNKNOWN", "delegated", confirm="Dependabot alerts"),
        row("H-WF-04", "GAP", "delegated"),  # a workflow change: no request
    ]
    plan = plan_requests(summary("delegated", rows), "example/project")
    assert [(t["recipient"], t["group"], t["measures"]) for t in plan.texts] == [
        ("the repository admins", "actions", ["H-WF-14"]),
        ("the repository admins", "features", ["H-MN-01", "H-DP-04"]),
        ("the organisation admins", "branches", ["H-BR-10"]),
    ]
    for text in plan.texts:
        assert not has_asf_wording(text["subject"] + "\n" + text["body"])
    assert plan.texts[0]["body"].startswith("Hello repository admins,")


def test_delegated_command_names_the_channel(tmp_path):
    path = write_summary(tmp_path, "delegated", [row("H-MN-01", "GAP", "delegated")])
    markdown, payload, code = run(
        ["plan", "--summary", str(path), "--repository", "example/project", "--admin-contact", "#platform"]
    )
    assert code == EXIT_OK
    assert "Send to: #platform." in markdown
    assert "Subject: example/project: please change the repository features" in markdown
    assert not has_asf_wording(markdown)
    assert payload["texts"][0]["measures"] == ["H-MN-01"]


def test_texts_need_the_repository(tmp_path):
    path = write_summary(tmp_path, "asf", [row("H-MN-01", "GAP", "asf")])
    _, payload, code = run(["plan", "--summary", str(path)])
    assert code == EXIT_INPUT
    assert "--repository" in payload["error"]


def test_the_change_texts_carry_no_asf_wording():
    from repo_hardening.apply_settings import CHANGE

    for measure_id, text in CHANGE.items():
        assert not has_asf_wording(text), measure_id


@pytest.mark.parametrize(
    ("measure_id", "group"), [("H-BR-01", "branches"), ("H-CL-01", "other"), ("bad", "other")]
)
def test_groups(measure_id, group):
    assert group_of(measure_id)[0] == group


def test_a_summary_of_another_shape_is_refused(tmp_path):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps({"schema": 1, "profile": "self-admin"}), encoding="utf-8")
    _, payload, code = run(
        ["plan", "--summary", str(path), "--workspace", str(tmp_path), "--out", str(tmp_path / "p.json")]
    )
    assert code == EXIT_INPUT
    assert "results" in payload["error"]
