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

"""Tests for the API checks, on saved reads built from recorded GitHub responses.

The responses come from ``tools/vetted-ops/tests/recorded/repo-settings.json``,
the file the vetted-ops tests replay.  :func:`_save_reads` writes them the way
``vetted-op-read --save`` would: after the operation's ``--jq`` projection, one
file per read, nothing for a read that failed.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from repo_hardening import measures
from repo_hardening.checks_api import (
    CHECKS,
    EXIT_NEEDS_READS,
    OWNER_OVERRIDES,
    Context,
    Reads,
    declared_github,
    json_values,
    main,
    owner,
    ref_matches,
    run,
    run_checks,
    save_name,
)
from repo_hardening.selection import applicable

RECORDED_PATH = (
    Path(__file__).resolve().parents[2] / "vetted-ops" / "tests" / "recorded" / "repo-settings.json"
)
RECORDED: dict[str, Any] = json.loads(RECORDED_PATH.read_text(encoding="utf-8"))
REPO = "repos/acme/product"

ASF_TERMS = ("asf.yaml", "INFRA", "ATR", "Boxer", "Apache", "ASF", "apache.org", "commits@", "private@")

# The fields `repo-settings` keeps (REPO_SETTINGS_JQ in ops_repo_settings.py).
REPO_SETTINGS_FIELDS = (
    "default_branch",
    "visibility",
    "allow_merge_commit",
    "allow_squash_merge",
    "allow_rebase_merge",
    "allow_auto_merge",
    "allow_update_branch",
    "delete_branch_on_merge",
    "web_commit_signoff_required",
    "security_and_analysis",
)


def _recorded() -> dict[str, Any]:
    return copy.deepcopy(RECORDED)


def _json(value: Any) -> str:
    return json.dumps(value) + "\n"


def _lines(values: list[Any]) -> str:
    return "".join(json.dumps(v) + "\n" for v in values)


def _save_reads(directory: Path, api: dict[str, Any]) -> Path:
    """Write every read of the repo-hardening-audit grant as vetted-op-read --save would."""
    directory.mkdir(parents=True, exist_ok=True)

    def put(name: str, text: str) -> None:
        (directory / name).write_text(text, encoding="utf-8")

    repo = api[REPO]
    put("ruleset-list.json", _json(api[f"{REPO}/rulesets"]))
    for summary in api[f"{REPO}/rulesets"]:
        key = f"{REPO}/rulesets/{summary['id']}"
        if key in api:
            put(save_name("ruleset-get", str(summary["id"])), _json(api[key]))
    protection = f"{REPO}/branches/{repo['default_branch']}/protection"
    if protection in api:
        put(save_name("branch-protection-get", repo["default_branch"]), _json(api[protection]))
    environments = api[f"{REPO}/environments"]["environments"]
    put("environment-list.json", _lines(environments))
    for env in environments:
        name = env["name"]
        policies = api.get(f"{REPO}/environments/{name}/deployment-branch-policies")
        if policies is not None:
            put(save_name("environment-branch-policies", name), _lines(policies["branch_policies"]))
        secrets = api.get(f"{REPO}/environments/{name}/secrets", {"secrets": []})
        put(
            save_name("environment-secret-names", name), "".join(s["name"] + "\n" for s in secrets["secrets"])
        )
    put("secret-names.json", "".join(s["name"] + "\n" for s in api[f"{REPO}/actions/secrets"]["secrets"]))
    put("actions-workflow-permissions.json", _json(api[f"{REPO}/actions/permissions/workflow"]))
    put("repo-settings.json", _json({k: repo.get(k) for k in REPO_SETTINGS_FIELDS}))
    put("immutable-releases.json", _json(api[f"{REPO}/immutable-releases"]))
    # 204 No Content: gh prints nothing, and the saved file is empty.
    put("dependabot-alerts-status.json", "")
    put("repo-viewer-permissions.json", _json(repo["permissions"]))
    return directory


def _selection(tmp_path: Path, profile: str) -> Path:
    path = tmp_path / "selection.json"
    path.write_text(
        json.dumps(
            {"profile": profile, "catalogue_version": "1", "measures": applicable(measures(), profile)}
        ),
        encoding="utf-8",
    )
    return path


def _results(tmp_path: Path, profile: str, api: dict[str, Any] | None = None, *extra: str) -> dict[str, dict]:
    reads = _save_reads(tmp_path / "saved", api if api is not None else _recorded())
    out = tmp_path / "api.json"
    summary, code = run(
        ["--selection", str(_selection(tmp_path, profile)), "--reads", str(reads), "--out", str(out), *extra]
    )
    assert code == 0, summary
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["schema"] == 1
    assert document["source"] == "api"
    assert document["profile"] == profile
    return {r["id"]: r for r in document["results"]}


# --- ownership ---------------------------------------------------------------------


def test_owner_follows_the_first_check_kind() -> None:
    assert owner({"id": "H-BR-01", "check_kind": ["A"]}) == "api"
    assert owner({"id": "H-BR-02", "check_kind": ["A", "R"]}) == "api"
    assert owner({"id": "H-BR-06", "check_kind": ["R", "A"]}) == "files"
    assert owner({"id": "H-SC-07", "check_kind": ["E", "A"]}) == "external"
    assert owner({"id": "H-ASF-03", "check_kind": ["R", "A"]}) == "api"


def test_every_api_owned_catalogue_measure_has_a_check() -> None:
    owned = {m["id"] for m in measures() if owner(m) == "api"}
    assert owned == set(CHECKS)
    assert set(OWNER_OVERRIDES) <= owned


def test_measures_owned_elsewhere_get_no_record(tmp_path: Path) -> None:
    results = _results(tmp_path, "self-admin")
    files_owned = {m["id"] for m in measures() if owner(m) != "api"}
    assert not files_owned & set(results)


# --- saved reads ---------------------------------------------------------------------


def test_save_name_replaces_characters_a_save_name_cannot_hold() -> None:
    assert save_name("ruleset-list") == "ruleset-list.json"
    assert save_name("ruleset-get", "42") == "ruleset-get-42.json"
    assert save_name("branch-protection-get", "release/2.x") == "branch-protection-get-release_2.x.json"


def test_json_values_reads_pages_and_json_lines() -> None:
    assert json_values("[1, 2][3]\n") == [[1, 2], [3]]
    assert json_values('{"a": 1}\n{"a": 2}\n') == [{"a": 1}, {"a": 2}]
    assert json_values("") == []


def test_ref_matches_default_branch_patterns_and_excludes() -> None:
    cond = {
        "ref_name": {
            "include": ["~DEFAULT_BRANCH", "refs/heads/release/*"],
            "exclude": ["refs/heads/release/old"],
        }
    }
    assert ref_matches(cond, "refs/heads/main", default_branch="main")
    assert ref_matches(cond, "refs/heads/release/2.x", default_branch="main")
    assert not ref_matches(cond, "refs/heads/release/old", default_branch="main")
    assert not ref_matches(cond, "refs/heads/feature", default_branch="main")
    assert ref_matches({"ref_name": {"include": ["~ALL"]}}, "refs/tags/v1", default_branch="main")
    assert not ref_matches(None, "refs/heads/main", default_branch="main")


# --- needs ---------------------------------------------------------------------------


def test_empty_reads_directory_asks_for_the_first_reads_together(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reads = tmp_path / "saved"
    reads.mkdir()
    code = main(["--selection", str(_selection(tmp_path, "self-admin")), "--reads", str(reads)])
    assert code == EXIT_NEEDS_READS
    out = json.loads(capsys.readouterr().out)
    ops = {n["op"] for n in out["needs"]}
    assert ops >= {
        "repo-settings",
        "ruleset-list",
        "environment-list",
        "secret-names",
        "actions-workflow-permissions",
        "immutable-releases",
        "dependabot-alerts-status",
    }
    # Dependent reads wait for the read they depend on.
    assert "ruleset-get" not in ops
    assert all(n["save"] == save_name(n["op"], *n["args"]) for n in out["needs"])


def test_dependent_reads_are_asked_for_once_their_list_is_saved(tmp_path: Path) -> None:
    reads = _save_reads(tmp_path / "saved", _recorded())
    (reads / "ruleset-get-42.json").unlink()
    (reads / "environment-branch-policies-production.json").unlink()
    summary, code = run(["--selection", str(_selection(tmp_path, "self-admin")), "--reads", str(reads)])
    assert code == EXIT_NEEDS_READS
    needs = {(n["op"], tuple(n["args"])) for n in summary["needs"]}
    # Ruleset 7 is a tag ruleset in `evaluate` mode, so it enforces nothing and is not read.
    assert needs == {("ruleset-get", ("42",)), ("environment-branch-policies", ("production",))}


def test_nothing_is_written_while_reads_are_missing(tmp_path: Path) -> None:
    reads = tmp_path / "saved"
    reads.mkdir()
    out = tmp_path / "api.json"
    _, code = run(
        ["--selection", str(_selection(tmp_path, "self-admin")), "--reads", str(reads), "--out", str(out)]
    )
    assert code == EXIT_NEEDS_READS
    assert not out.exists()


# --- results on the recorded responses -------------------------------------------------


def test_recorded_repository_results(tmp_path: Path) -> None:
    results = _results(tmp_path, "self-admin", None, "--repo", str(tmp_path / "missing-checkout"))
    status = {k: v["status"] for k, v in results.items()}
    assert status["H-BR-01"] == "PASS"  # ruleset 42: 1 approval, stale dismissed, last push approved
    assert status["H-BR-03"] == "PASS"
    assert status["H-BR-04"] == "PASS"  # classic protection requires `ci`
    assert status["H-BR-07"] == "GAP"  # the only tag ruleset is in evaluate mode
    assert status["H-BR-08"] == "GAP"
    assert status["H-BR-02"] == "GAP"  # staging has no deployment branch policy
    assert status["H-WF-14"] == "PASS"
    assert status["H-SC-01"] == "GAP"
    assert "PYPI_TOKEN" in results["H-SC-01"]["evidence"]
    assert status["H-SC-02"] == "GAP"  # production waits 30 minutes
    assert "wait_timer 30" in results["H-SC-02"]["evidence"]
    assert status["H-SC-08"] == "GAP"  # staging lets admins bypass
    assert status["H-DP-04"] == "PASS"
    assert status["H-RL-05"] == "PASS"
    assert status["H-MN-01"] == "PASS"
    assert status["H-MN-04"] == "PASS"
    for measure_id in ("H-BR-10", "H-SC-06", "H-CL-08", "H-CC-02"):
        assert status[measure_id] == "UNKNOWN"
        assert results[measure_id]["confirm"]
    for record in results.values():
        assert ("confirm" in record) == (record["status"] == "UNKNOWN")
        assert "\n" not in record["evidence"]


def test_results_follow_catalogue_order(tmp_path: Path) -> None:
    results = _results(tmp_path, "self-admin")
    catalogue_order = [m["id"] for m in measures() if m["id"] in results]
    assert list(results) == catalogue_order


def test_variable_values_never_reach_the_results(tmp_path: Path) -> None:
    results = _results(tmp_path, "self-admin")
    text = json.dumps(results)
    assert "sample-variable-value" not in text


def test_fixed_repository_passes(tmp_path: Path) -> None:
    api = _recorded()
    api[f"{REPO}/rulesets/42"]["rules"].append({"type": "required_signatures"})
    api[f"{REPO}/rulesets"][1]["enforcement"] = "active"
    api[f"{REPO}/rulesets/7"] = {
        "id": 7,
        "name": "org tag rules",
        "target": "tag",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "rules": [{"type": "update"}, {"type": "deletion"}],
    }
    envs = api[f"{REPO}/environments"]["environments"]
    envs[0]["protection_rules"] = [r for r in envs[0]["protection_rules"] if r["type"] != "wait_timer"]
    envs[1]["can_admins_bypass"] = False
    envs[1]["deployment_branch_policy"] = {"protected_branches": True, "custom_branch_policies": False}
    api[f"{REPO}/actions/secrets"]["secrets"] = []
    results = _results(tmp_path, "self-admin", api)
    for measure_id in (
        "H-BR-01",
        "H-BR-02",
        "H-BR-03",
        "H-BR-07",
        "H-BR-08",
        "H-SC-01",
        "H-SC-02",
        "H-SC-08",
    ):
        assert results[measure_id]["status"] == "PASS", results[measure_id]


def test_auto_merge_without_required_check_is_a_gap(tmp_path: Path) -> None:
    api = _recorded()
    api[f"{REPO}/branches/main/protection"]["required_status_checks"] = None
    api[REPO]["allow_auto_merge"] = True
    results = _results(tmp_path, "self-admin", api)
    assert results["H-BR-04"]["status"] == "GAP"
    assert "auto-merge" in results["H-BR-04"]["evidence"]


def test_workflows_may_approve_prs_is_a_gap(tmp_path: Path) -> None:
    api = _recorded()
    api[f"{REPO}/actions/permissions/workflow"]["can_approve_pull_request_reviews"] = True
    assert _results(tmp_path, "self-admin", api)["H-WF-14"]["status"] == "GAP"


def test_immutable_releases_off_and_scanning_off_are_gaps(tmp_path: Path) -> None:
    api = _recorded()
    api[f"{REPO}/immutable-releases"]["enabled"] = False
    api[REPO]["security_and_analysis"]["secret_scanning_push_protection"]["status"] = "disabled"
    results = _results(tmp_path, "self-admin", api)
    assert results["H-RL-05"]["status"] == "GAP"
    assert results["H-MN-01"]["status"] == "GAP"
    assert "push protection" in results["H-MN-01"]["evidence"]


def test_unused_secrets_are_compared_with_the_workflows(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".github" / "workflows").mkdir(parents=True)
    (checkout / ".github" / "workflows" / "release.yml").write_text(
        "jobs:\n  publish:\n    steps:\n      - run: upload\n        env:\n          TOKEN: ${{ secrets.PYPI_TOKEN }}\n"
        "          KEY: ${{ secrets['DEPLOY_KEY'] }}\n",
        encoding="utf-8",
    )
    results = _results(tmp_path, "self-admin", None, "--repo", str(checkout))
    assert results["H-SC-04"]["status"] == "GAP"
    assert "SLACK_WEBHOOK (repository)" in results["H-SC-04"]["evidence"]
    assert "PYPI_TOKEN" not in results["H-SC-04"]["evidence"]


def test_unused_secrets_without_a_checkout_is_unknown(tmp_path: Path) -> None:
    results = _results(tmp_path, "self-admin")
    assert results["H-SC-04"]["status"] == "UNKNOWN"


# --- failed reads ----------------------------------------------------------------------


def _drop(reads: Path, *names: str) -> list[str]:
    flags: list[str] = []
    for name in names:
        (reads / name).unlink(missing_ok=True)
        flags += ["--failed", name.removesuffix(".json")]
    return flags


def test_a_failed_read_yields_unknown_with_the_setting_to_confirm(tmp_path: Path) -> None:
    reads = _save_reads(tmp_path / "saved", _recorded())
    flags = _drop(reads, "actions-workflow-permissions.json", "secret-names.json", "immutable-releases.json")
    summary, code = run(
        [
            "--selection",
            str(_selection(tmp_path, "delegated")),
            "--reads",
            str(reads),
            "--out",
            str(tmp_path / "o.json"),
            *flags,
        ]
    )
    assert code == 0, summary
    results = {r["id"]: r for r in json.loads((tmp_path / "o.json").read_text())["results"]}
    for measure_id, setting in (
        ("H-WF-14", "Allow GitHub Actions"),
        ("H-SC-01", "Actions secrets"),
        ("H-RL-05", "Immutable releases"),
    ):
        assert results[measure_id]["status"] == "UNKNOWN"
        assert setting in results[measure_id]["confirm"]


def test_failed_branch_protection_is_off_for_an_admin_and_unknown_otherwise(tmp_path: Path) -> None:
    api = _recorded()
    del api[f"{REPO}/branches/main/protection"]
    for profile, expected in (("self-admin", "GAP"), ("delegated", "UNKNOWN")):
        base = tmp_path / profile
        base.mkdir()
        reads = _save_reads(base / "saved", api)
        args = [
            "--selection",
            str(_selection(base, profile)),
            "--reads",
            str(reads),
            "--out",
            str(base / "o.json"),
        ]
        _, code = run([*args, "--failed", "branch-protection-get-main"])
        assert code == 0
        results = {r["id"]: r for r in json.loads((base / "o.json").read_text())["results"]}
        # Without the classic protection, no rule requires a status check.
        assert results["H-BR-04"]["status"] == expected
        # Ruleset 42 alone satisfies H-BR-01 whatever the classic protection says.
        assert results["H-BR-01"]["status"] == "PASS"


def test_dependabot_404_is_off_for_an_admin_and_unknown_otherwise(tmp_path: Path) -> None:
    for profile, expected in (("self-admin", "GAP"), ("delegated", "UNKNOWN")):
        base = tmp_path / profile
        base.mkdir()
        reads = _save_reads(base / "saved", _recorded())
        flags = _drop(reads, "dependabot-alerts-status.json")
        args = [
            "--selection",
            str(_selection(base, profile)),
            "--reads",
            str(reads),
            "--out",
            str(base / "o.json"),
        ]
        _, code = run([*args, *flags])
        assert code == 0
        results = {r["id"]: r for r in json.loads((base / "o.json").read_text())["results"]}
        assert results["H-DP-04"]["status"] == expected


def test_security_and_analysis_hidden_without_admin_is_unknown(tmp_path: Path) -> None:
    api = _recorded()
    api[REPO]["security_and_analysis"] = None
    result = _results(tmp_path, "delegated", api)["H-MN-01"]
    assert result["status"] == "UNKNOWN"
    assert "Secret scanning" in result["confirm"]


def test_a_failed_ruleset_get_is_unknown_not_gap(tmp_path: Path) -> None:
    api = _recorded()
    api[f"{REPO}/branches/main/protection"]["required_signatures"] = {"enabled": False}
    reads = _save_reads(tmp_path / "saved", api)
    flags = _drop(reads, "ruleset-get-42.json")
    _, code = run(
        [
            "--selection",
            str(_selection(tmp_path, "delegated")),
            "--reads",
            str(reads),
            "--out",
            str(tmp_path / "o.json"),
            *flags,
        ]
    )
    assert code == 0
    results = {r["id"]: r for r in json.loads((tmp_path / "o.json").read_text())["results"]}
    assert results["H-BR-08"]["status"] == "UNKNOWN"
    assert "ruleset-get-42.json" in results["H-BR-08"]["evidence"]


# --- profiles and .asf.yaml ---------------------------------------------------------------

ASF_YAML_MATCHING = """\
# Declared repository settings.
github:
  description: "Example"
  enabled_merge_buttons:
    merge: false
    squash: true
    rebase: true
  pull_requests:
    allow_auto_merge: false
    del_branch_on_merge: true
  dependabot_alerts: true
  protected_branches:
    main:
      required_linear_history: true
      required_conversation_resolution: true
      required_pull_request_reviews:
        dismiss_stale_reviews: true
        required_approving_review_count: 1
      required_status_checks:
        strict: true
        contexts: [ci]
  rulesets:
    - name: main protection
      type: branch
  environments:
    production:
      prevent_self_review: true
      required_reviewers:
        - id: alice
          type: User
      deployment_branch_policy:
        policies:
          - main
          - v*
notifications:
  commits: commits@example.org
"""


def _asf_checkout(tmp_path: Path, text: str) -> Path:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / ".asf.yaml").write_text(text, encoding="utf-8")
    return checkout


def _asf_api() -> dict[str, Any]:
    api = _recorded()
    # The list entry carries the reviewers; the declared wait timer is left unset.
    return api


def test_asf_declared_state_matching_live_passes(tmp_path: Path) -> None:
    checkout = _asf_checkout(tmp_path, ASF_YAML_MATCHING)
    result = _results(tmp_path, "asf", _asf_api(), "--repo", str(checkout))["H-ASF-03"]
    assert result["status"] == "PASS", result


def test_asf_mismatches_are_gaps_with_evidence(tmp_path: Path) -> None:
    text = (
        ASF_YAML_MATCHING.replace("    merge: false", "    merge: true")
        .replace("required_approving_review_count: 1", "required_approving_review_count: 2")
        .replace("contexts: [ci]", "contexts: [ci, lint]")
        .replace("- name: main protection", "- name: release protection")
        .replace("required_reviewers:\n        - id: alice", "required_reviewers:\n        - id: bob")
    )
    checkout = _asf_checkout(tmp_path, text)
    result = _results(tmp_path, "asf", _asf_api(), "--repo", str(checkout))["H-ASF-03"]
    assert result["status"] == "GAP"
    assert result["evidence"].startswith("5 of ")
    assert "enabled_merge_buttons.merge declared true, live false" in result["evidence"]


def test_asf_environment_missing_live_is_a_gap(tmp_path: Path) -> None:
    checkout = _asf_checkout(tmp_path, "github:\n  environments:\n    pypi:\n      wait_timer: 0\n")
    result = _results(tmp_path, "asf", _asf_api(), "--repo", str(checkout))["H-ASF-03"]
    assert result["status"] == "GAP"
    assert "environments.pypi declared, no such environment live" in result["evidence"]


def test_asf_without_checkout_is_unknown(tmp_path: Path) -> None:
    result = _results(tmp_path, "asf")["H-ASF-03"]
    assert result["status"] == "UNKNOWN"
    assert ".asf.yaml" in result["confirm"]


def test_asf_branch_protection_read_failure_is_unknown_without_admin(tmp_path: Path) -> None:
    api = _recorded()
    api[REPO]["permissions"]["admin"] = False
    del api[f"{REPO}/branches/main/protection"]
    checkout = _asf_checkout(
        tmp_path, "github:\n  protected_branches:\n    main:\n      required_signatures: true\n"
    )
    result = _results(
        tmp_path, "asf", api, "--repo", str(checkout), "--failed", "branch-protection-get-main"
    )["H-ASF-03"]
    assert result["status"] == "UNKNOWN"


def test_asf_branch_protection_absent_for_admin_is_a_gap(tmp_path: Path) -> None:
    api = _recorded()
    del api[f"{REPO}/branches/main/protection"]
    checkout = _asf_checkout(
        tmp_path, "github:\n  protected_branches:\n    main:\n      required_signatures: true\n"
    )
    result = _results(
        tmp_path, "asf", api, "--repo", str(checkout), "--failed", "branch-protection-get-main"
    )["H-ASF-03"]
    assert result["status"] == "GAP"
    assert "no branch protection" in result["evidence"]


def test_asf_profile_asks_for_the_admin_check(tmp_path: Path) -> None:
    reads = _save_reads(tmp_path / "saved", _recorded())
    (reads / "repo-viewer-permissions.json").unlink()
    summary, code = run(["--selection", str(_selection(tmp_path, "asf")), "--reads", str(reads)])
    assert code == EXIT_NEEDS_READS
    assert [n["op"] for n in summary["needs"]] == ["repo-viewer-permissions"]


def test_asf_declared_extra_branch_needs_its_protection_read(tmp_path: Path) -> None:
    checkout = _asf_checkout(
        tmp_path, "github:\n  protected_branches:\n    release/2.x:\n      required_signatures: true\n"
    )
    reads = _save_reads(tmp_path / "saved", _recorded())
    summary, code = run(
        ["--selection", str(_selection(tmp_path, "asf")), "--reads", str(reads), "--repo", str(checkout)]
    )
    assert code == EXIT_NEEDS_READS
    assert summary["needs"] == [
        {
            "op": "branch-protection-get",
            "args": ["release/2.x"],
            "save": "branch-protection-get-release_2.x.json",
        }
    ]


def test_declared_github_keeps_only_compared_keys() -> None:
    text = "github:\n  description: x\n  dependabot_alerts: yes\n  environments:\n    pypi:\n      wait_timer: 0\nnotifications:\n  commits: c@example.org\n"
    assert declared_github(text) == {"dependabot_alerts": True, "environments": {"pypi": {"wait_timer": 0}}}
    assert declared_github("") == {}
    assert declared_github("notifications:\n  commits: x\n") == {}


@pytest.mark.parametrize("text", ["github: [1]\n", "- github\n", "github:\n  a: &x 1\n"])
def test_declared_github_refuses_what_it_cannot_compare(text: str) -> None:
    with pytest.raises(ValueError):
        declared_github(text)


def test_generic_profile_never_reads_asf_yaml(tmp_path: Path) -> None:
    # A broken .asf.yaml would make the comparison UNKNOWN; outside asf it is not opened at all.
    checkout = _asf_checkout(tmp_path, "github: [unterminated\n")
    for profile in ("self-admin", "delegated"):
        base = tmp_path / profile
        base.mkdir()
        results = _results(base, profile, None, "--repo", str(checkout))
        assert "H-ASF-03" not in results
        text = json.dumps(results)
        for term in ASF_TERMS:
            assert term not in text, (profile, term)


def test_checks_take_a_context_without_network(tmp_path: Path) -> None:
    # run_checks works on a Reads object alone: no reads directory means every read is missing.
    ctx = Context(Reads(None), "self-admin")
    results, needs = run_checks(applicable(measures(), "self-admin"), ctx)
    assert needs
    # Measures with no read are still UNKNOWN.
    assert {r.id for r in results} >= {"H-BR-10", "H-SC-06", "H-CL-08", "H-CC-02", "H-MN-02"}


def test_stored_credentials_scope_is_unknown_and_code_scanning_workflow_passes(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".github" / "workflows").mkdir(parents=True)
    (checkout / ".github" / "workflows" / "codeql.yml").write_text(
        "jobs:\n  analyze:\n    steps:\n      - uses: github/codeql-action/analyze@0123456789abcdef0123456789abcdef01234567\n",
        encoding="utf-8",
    )
    results = _results(tmp_path, "self-admin", None, "--repo", str(checkout))
    assert results["H-SC-05"]["status"] == "UNKNOWN"
    assert "scope" in results["H-SC-05"]["confirm"]
    assert results["H-MN-02"]["status"] == "PASS"
