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

"""Draft cloud changes for each H-CL GAP against the recorded conformance scenarios."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from repo_hardening import apply_cloud
from repo_hardening.apply_cloud import (
    EXIT_INPUT,
    EXIT_OK,
    FORMATS,
    LAYERS,
    MEASURE_IDS,
    PROVIDERS,
    TOOLS,
    InputError,
    load_recipes,
    plan_cloud_drafts,
    run,
)

from .conformance.scenario import load_scenario, scenario_names


def summary_from_results(results: dict[str, str], *, include_all: bool = False) -> dict:
    rows = []
    for measure_id in MEASURE_IDS:
        status = results[measure_id] if measure_id in results else "UNKNOWN"
        rows.append(
            {
                "id": measure_id,
                "category": "CL",
                "title": measure_id,
                "status": status,
                "checked_status": status,
                "route": "Infrastructure code",
            }
        )
    return {"ok": True, "schema": 1, "profile": "self-admin", "catalogue_version": "1", "results": rows}


def write_summary(tmp_path: Path, results: dict[str, str]) -> Path:
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary_from_results(results)), encoding="utf-8")
    return path


@pytest.mark.parametrize("provider", PROVIDERS)
def test_every_provider_has_a_recipe_for_each_cloud_measure(provider):
    recipes = load_recipes(provider)
    assert set(MEASURE_IDS) <= set(recipes)
    for measure_id, entries in recipes.items():
        assert entries, measure_id
        for recipe in entries:
            assert recipe.layer in LAYERS
            assert recipe.format in FORMATS
            assert recipe.title
            assert recipe.notes
            assert recipe.code.strip()
            assert not recipe.target.startswith("/")
            assert ".." not in recipe.target.split("/")
    assert {recipe.layer for recipe in recipes["H-CL-06"]} == set(LAYERS)
    assert {recipe.layer for recipe in recipes["H-CL-09"]} == set(LAYERS)


def test_measure_ids_cover_every_cloud_measure_of_the_catalogue():
    from repo_hardening import measures

    assert MEASURE_IDS == tuple(m["id"] for m in measures() if m["category"] == "CL")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_recipe_targets_are_unique_within_a_provider(provider):
    targets = [recipe.target for entries in load_recipes(provider).values() for recipe in entries]
    assert len(targets) == len(set(targets))


@pytest.mark.parametrize("scenario_name", scenario_names())
@pytest.mark.parametrize("provider", PROVIDERS)
def test_conformance_gaps_get_drafts_in_layer_order(scenario_name, provider):
    scenario = load_scenario(scenario_name)
    plan = plan_cloud_drafts(summary_from_results(scenario.expected_results), provider, tool="opentofu")
    gaps = {measure_id for measure_id, status in scenario.expected_results.items() if status == "GAP"}
    assert {draft.measure for draft in plan.drafts} == gaps
    assert [draft.order for draft in plan.drafts] == list(range(1, len(plan.drafts) + 1))
    layers = [draft.layer for draft in plan.drafts]
    assert layers == sorted(layers, key=LAYERS.index)
    for draft in plan.drafts:
        assert draft.provider == provider
        assert draft.content.startswith("# Licensed to the Apache Software Foundation")
        assert draft.notes
        assert draft.source == f"{provider}.md"
        assert "sha256" in draft.to_dict()
    assert [group["step"] for group in plan.apply_order] == list(range(1, len(plan.apply_order) + 1))
    assert [group["layer"] for group in plan.apply_order] == list(dict.fromkeys(layers))


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    ("scenario_name", "measure_id"),
    [
        ("static_key", "H-CL-01"),
        ("unpinned_trust", "H-CL-02"),
        ("wildcard_write", "H-CL-03"),
        ("versioning_off", "H-CL-06"),
        ("ci_can_delete_versions", "H-CL-06"),
        ("session_too_short", "H-CL-05"),
        ("unused_identity", "H-CL-07"),
    ],
)
def test_each_conformance_gap_gets_its_draft_and_notes(provider, scenario_name, measure_id):
    scenario = load_scenario(scenario_name)
    plan = plan_cloud_drafts(summary_from_results(scenario.expected_results), provider)
    drafts = [draft for draft in plan.drafts if draft.measure == measure_id]
    assert drafts, f"{provider} produced no draft for {scenario_name}/{measure_id}"
    if measure_id == "H-CL-06":
        assert [draft.layer for draft in drafts] == ["access", "workload"]
        assert drafts[0].order < drafts[1].order
        assert any(
            word in (drafts[0].notes + drafts[0].content).lower()
            for word in ("delete", "protection", "retention")
        )
        assert any(
            word in (drafts[1].notes + drafts[1].content).lower()
            for word in ("versioning", "version_enabled", "soft_delete", "retention")
        )
    if measure_id == "H-CL-01":
        assert "retire" in plan.drafts[0].notes.lower() or "static" in plan.drafts[0].notes.lower()
    if measure_id == "H-CL-07":
        assert "removed" in drafts[0].content


@pytest.mark.parametrize("provider", PROVIDERS)
def test_pinned_trust_and_permission_error_produce_no_drafts(provider):
    for scenario_name in ("pinned_trust", "permission_error"):
        scenario = load_scenario(scenario_name)
        plan = plan_cloud_drafts(summary_from_results(scenario.expected_results), provider)
        assert plan.drafts == ()
        assert plan.apply_order == ()


@pytest.mark.parametrize("provider", PROVIDERS)
def test_all_cloud_measures_are_covered(provider):
    results = dict.fromkeys(MEASURE_IDS, "GAP")
    plan = plan_cloud_drafts(summary_from_results(results, include_all=True), provider)
    assert {draft.measure for draft in plan.drafts} == set(MEASURE_IDS)
    assert {draft.layer for draft in plan.drafts} == set(LAYERS)


def test_access_drafts_precede_workload_drafts_and_paths_are_configurable():
    summary = summary_from_results({"H-CL-12": "GAP", "H-CL-06": "GAP", "H-CL-11": "GAP"})
    plan = plan_cloud_drafts(
        summary,
        "aws",
        access_path="infra/aws/access",
        workload_path="infra/aws/workload",
    )
    assert [(draft.measure, draft.layer) for draft in plan.drafts] == [
        ("H-CL-06", "access"),
        ("H-CL-11", "access"),
        ("H-CL-06", "workload"),
        ("H-CL-12", "workload"),
    ]
    assert plan.drafts[0].target == "infra/aws/access/h-cl-06-ci-grants.tf"
    assert plan.drafts[2].target == "infra/aws/workload/h-cl-06-storage.tf"
    assert plan.drafts[3].target == ".github/workflows/h-cl-12-drift.yml"
    assert [group["layer"] for group in plan.apply_order] == ["access", "workload"]
    assert plan.apply_order[0]["measures"] == ["H-CL-06", "H-CL-11"]
    assert plan.apply_order[1]["measures"] == ["H-CL-06", "H-CL-12"]
    assert "single sign-on" in plan.apply_order[0]["instruction"]
    assert "approval" in plan.apply_order[1]["instruction"]


def test_measure_filter_selects_only_named_measures():
    summary = summary_from_results({"H-CL-01": "GAP", "H-CL-02": "GAP"})
    plan = plan_cloud_drafts(summary, "gcp", measures=["H-CL-02"])
    assert [draft.measure for draft in plan.drafts] == ["H-CL-02"]


def test_unknown_and_pass_rows_are_not_drafted():
    summary = summary_from_results({"H-CL-01": "PASS", "H-CL-02": "UNKNOWN"})
    assert plan_cloud_drafts(summary, "azure").drafts == ()


@pytest.mark.parametrize("tool", TOOLS)
def test_tool_choice_is_recorded_and_does_not_change_draft_content(tool):
    summary = summary_from_results({"H-CL-01": "GAP"})
    plan = plan_cloud_drafts(summary, "aws", tool=tool)
    assert plan.tool == tool
    assert plan.to_dict()["tool"] == tool
    other = plan_cloud_drafts(summary, "aws", tool="terraform" if tool == "opentofu" else "opentofu")
    assert [draft.content for draft in plan.drafts] == [draft.content for draft in other.drafts]


def test_bad_inputs_are_refused():
    summary = summary_from_results({"H-CL-01": "GAP"})
    with pytest.raises(InputError, match="provider"):
        load_recipes("digitalocean")
    with pytest.raises(InputError, match="tool"):
        plan_cloud_drafts(summary, "aws", tool="pulumi")
    with pytest.raises(InputError, match="access path"):
        plan_cloud_drafts(summary, "aws", access_path="../outside")
    with pytest.raises(InputError, match="workload path"):
        plan_cloud_drafts(summary, "aws", workload_path="/absolute")
    with pytest.raises(InputError, match="results"):
        plan_cloud_drafts({"results": "nope"}, "aws")


def test_cli_writes_drafts_review_notes_and_plan(tmp_path):
    summary = write_summary(tmp_path, {"H-CL-06": "GAP", "H-CL-01": "GAP"})
    drafts_dir = tmp_path / "drafts"
    out = tmp_path / "plan.json"
    payload, code = run(
        [
            "plan",
            "--summary",
            str(summary),
            "--provider",
            "aws",
            "--tool",
            "terraform",
            "--drafts-dir",
            str(drafts_dir),
            "--out",
            str(out),
        ]
    )
    assert code == EXIT_OK
    assert payload["ok"] is True
    assert payload["count"] == 3
    assert [draft["measure"] for draft in payload["drafts"]] == ["H-CL-01", "H-CL-06", "H-CL-06"]
    assert [draft["layer"] for draft in payload["drafts"]] == ["access", "access", "workload"]
    for draft in payload["drafts"]:
        written = drafts_dir / draft["target"]
        assert written.is_file()
        assert written.read_text(encoding="utf-8").startswith("# Licensed to the Apache Software Foundation")
    assert (drafts_dir / "paths.txt").read_text(encoding="utf-8").splitlines() == [
        "cloud/access/h-cl-01-federation.tf",
        "cloud/access/h-cl-06-ci-grants.tf",
        "cloud/workload/h-cl-06-storage.tf",
    ]
    pr_body = (drafts_dir / "pr-body.md").read_text(encoding="utf-8")
    assert "did not run plan or apply" in pr_body
    assert "terraform" in pr_body
    commit_message = (drafts_dir / "commit-message.txt").read_text(encoding="utf-8")
    assert "H-CL-06" in commit_message
    plan = json.loads(out.read_text(encoding="utf-8"))
    assert plan["ok"] is True
    assert plan["schema"] == 1
    assert plan["kind"] == "repo-hardening-cloud-drafts"
    assert plan["tool"] == "terraform"
    assert plan["provider"] == "aws"
    assert plan["drafts"] == payload["drafts"]
    assert plan["apply_order"] == payload["apply_order"]


def test_cli_refuses_empty_selection_and_bad_summary(tmp_path, capsys):
    summary = write_summary(tmp_path, {"H-CL-01": "PASS"})
    payload, code = run(
        [
            "plan",
            "--summary",
            str(summary),
            "--provider",
            "aws",
            "--drafts-dir",
            str(tmp_path / "drafts"),
        ]
    )
    assert code == EXIT_INPUT
    assert "no H-CL GAP measures" in payload["error"]
    payload, code = run(
        [
            "plan",
            "--summary",
            str(tmp_path / "missing.json"),
            "--provider",
            "aws",
            "--drafts-dir",
            str(tmp_path / "drafts"),
        ]
    )
    assert code == EXIT_INPUT
    assert "cannot read the summary" in payload["error"]
    payload, code = run(
        [
            "plan",
            "--summary",
            str(summary),
            "--provider",
            "aws",
            "--drafts-dir",
            str(tmp_path / "drafts"),
            "--access-path",
            "../escape",
        ]
    )
    assert code == EXIT_INPUT
    assert "access path" in payload["error"]


def test_module_starts_no_process():
    source = Path(apply_cloud.__file__).read_text(encoding="utf-8")
    assert "import subprocess" not in source
    assert "subprocess." not in source
    assert "os.system" not in source
    assert "Popen" not in source
