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

"""``repo-hardening-cloud plan`` and ``evaluate`` over saved read rounds."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from repo_hardening import cloud_audit, results
from repo_hardening.cloud.contract import DECIDABLE_MEASURES, Unknown

AWS_FIXTURES = Path(__file__).parent / "cloud" / "fixtures" / "aws"
WORKFLOWS = Path(__file__).parent / "fixtures" / "cloud_workflows"
ACCOUNT = "123456789012"
OTHER_ACCOUNT = "210987654321"
REPO = "acme/widget"
PROFILE = "self-admin"
LISTING_READS = {"aws-iam-list-oidc-providers", "aws-iam-list-roles", "aws-cloudtrail-describe-trails"}

type _Key = tuple[str, tuple[tuple[str, str], ...]]


def _write(path: Path, document: Any) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _aws(*accounts: str) -> dict[str, Any]:
    return {
        "accounts": list(accounts),
        "sso_profile": "audit",
        "identities": [],
        "storage": ["s3://acme-widget-live"],
        "iam_users": {"publish": ["publish"]},
    }


def _config(
    tmp_path: Path,
    state: str = "providers",
    aws: dict[str, Any] | None = None,
    answered: str | None = "2026-12-01",
) -> Path:
    cloud = {"iac": None, "aws": aws, "gcp": None, "azure": None}
    config = {"cloud": cloud, "cloud_state": state, "cloud_answered": answered}
    return _write(tmp_path / "config.json", {"ok": True, "config": config, "errors": [], "warnings": []})


def _selection(tmp_path: Path) -> Path:
    measures = [{"id": "H-WF-04"}, *({"id": measure} for measure in DECIDABLE_MEASURES)]
    return _write(tmp_path / "selection.json", {"profile": PROFILE, "measures": measures})


def _saved(tmp_path: Path) -> Path:
    saved = tmp_path / "saved"
    saved.mkdir(parents=True, exist_ok=True)
    return saved


def _project(tmp_path: Path, *workflows: str) -> Path:
    root = tmp_path / "project"
    folder = root / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    for name in workflows:
        shutil.copy(WORKFLOWS / f"{name}.yml", folder / f"{name}.yml")
    return root


def _responses(scenario: str = "pinned_trust") -> dict[_Key, dict[str, Any]]:
    responses: dict[_Key, dict[str, Any]] = {}
    for name in ("_baseline", scenario):
        document = json.loads((AWS_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
        for response in document["responses"]:
            responses[response["operation"], tuple(sorted(response["params"].items()))] = response
    return responses


def _entry(op: str, params: dict[str, str], response: dict[str, Any]) -> dict[str, Any]:
    if error := response.get("error"):
        stderr = f"An error occurred ({error['code']}) when calling the operation: {error['message']}"
        return {"op": op, "params": params, "ok": False, "exit": 4, "code": error["code"], "stderr": stderr}
    return {"op": op, "params": params, "ok": True, "output": response["result"]}


def _answer(
    plan: Path, saved: Path, name: str, responses: dict[_Key, dict[str, Any]], *, limit: int | None = None
) -> None:
    """Save the reads of *plan* from the recorded responses, as ``vetted-op-cloud batch`` would."""
    document = json.loads(plan.read_text(encoding="utf-8"))
    reads = document["reads"][:limit]
    entries = [
        _entry(read["op"], read["params"], responses[read["op"], tuple(sorted(read["params"].items()))])
        for read in reads
    ]
    _write(
        saved / name,
        {"version": 1, "provider": document["provider"], "scope": document["scope"], "reads": entries},
    )


def _plan(
    tmp_path: Path, config: Path, scope: str = ACCOUNT, extra: tuple[str, ...] = ()
) -> tuple[dict[str, Any], int, Path]:
    out = tmp_path / f"plan-{scope}.json"
    argv = [
        "plan", "--provider", "aws", "--scope", scope, "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO, "--out", str(out), *extra,
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    return summary, code, out


def _converge(tmp_path: Path, config: Path, scope: str, scenario: str, extra: tuple[str, ...] = ()) -> int:
    responses = _responses(scenario)
    for _ in range(cloud_audit.MAX_ROUNDS + 1):
        summary, code, plan = _plan(tmp_path, config, scope, extra)
        if code != cloud_audit.EXIT_READS_NEEDED:
            return code
        _answer(plan, _saved(tmp_path), summary["save"], responses)
    raise AssertionError("the plan never stopped")


def _evaluate(
    tmp_path: Path, config: Path, project: Path | None = None, extra: tuple[str, ...] = ()
) -> tuple[dict[str, Any], int, Path]:
    out = tmp_path / "cloud-result.json"
    argv = [
        "evaluate", "--selection", str(_selection(tmp_path)), "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO,
        "--project-root", str(project or _project(tmp_path)), "--out", str(out), *extra,
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    return summary, code, out


def _rows(out: Path) -> dict[str, dict[str, Any]]:
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["schema"] == 1
    assert document["profile"] == PROFILE
    assert document["source"] == "cloud"
    return {row["id"]: row for row in document["results"]}


# --- plan -------------------------------------------------------------------------


def test_round_files_are_this_provider_and_scope_in_round_order(tmp_path):
    saved = _saved(tmp_path)
    for name in (
        f"cloud-aws-{ACCOUNT}-r10.json",
        f"cloud-aws-{ACCOUNT}-r2.json",
        f"cloud-aws-{ACCOUNT}-r1.json",
        f"cloud-aws-{OTHER_ACCOUNT}-r1.json",
        f"cloud-gcp-{ACCOUNT}-r1.json",
        f"cloud-aws-{ACCOUNT}-rx.json",
        "other.json",
    ):
        (saved / name).write_text("{}", encoding="utf-8")
    names = [path.name for path in cloud_audit.round_files(saved, "aws", ACCOUNT)]
    assert names == [
        f"cloud-aws-{ACCOUNT}-r1.json",
        f"cloud-aws-{ACCOUNT}-r2.json",
        f"cloud-aws-{ACCOUNT}-r10.json",
    ]


def test_first_round_plans_the_listing_reads(tmp_path):
    summary, code, plan = _plan(tmp_path, _config(tmp_path, aws=_aws(ACCOUNT)))
    assert code == cloud_audit.EXIT_READS_NEEDED == 10
    assert summary["complete"] is False
    assert summary["round"] == 1
    assert summary["save"] == f"cloud-aws-{ACCOUNT}-r1.json"
    document = json.loads(plan.read_text(encoding="utf-8"))
    assert set(document) == {"version", "provider", "scope", "reads"}
    assert document["version"] == 1
    assert document["provider"] == "aws"
    assert document["scope"] == ACCOUNT
    ops = {read["op"] for read in document["reads"]}
    assert LISTING_READS <= ops
    assert summary["reads"] == len(document["reads"])
    for read in document["reads"]:
        assert set(read) == {"op", "params"}


def test_rounds_converge(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    assert _converge(tmp_path, config, ACCOUNT, "pinned_trust") == 0
    summary, code, plan = _plan(tmp_path, config)
    assert code == 0
    assert summary["complete"] is True
    assert summary["reads"] == 0
    rounds = cloud_audit.round_files(_saved(tmp_path), "aws", ACCOUNT)
    assert 1 < len(rounds) <= cloud_audit.MAX_ROUNDS
    assert summary["round"] == len(rounds) + 1
    assert not plan.exists()


def _managed_policy(
    responses: dict[_Key, dict[str, Any]], role: str, name: str, statement: dict[str, Any]
) -> None:
    """Attach the customer managed policy *name*, holding *statement*, to *role*."""
    arn = f"arn:aws:iam::{ACCOUNT}:policy/{name}"

    def record(operation: str, params: dict[str, str], result: dict[str, Any]) -> None:
        responses[operation, tuple(sorted(params.items()))] = {"result": result}

    record("aws-iam-get-role", {"role": role}, {"Role": {"Arn": f"arn:aws:iam::{ACCOUNT}:role/{role}"}})
    record("aws-iam-list-role-policies", {"role": role}, {"PolicyNames": []})
    record("aws-iam-list-attached-role-policies", {"role": role}, {"AttachedPolicies": [{"PolicyArn": arn}]})
    record("aws-iam-get-policy", {"policy_arn": arn}, {"Policy": {"DefaultVersionId": "v1"}})
    record(
        "aws-iam-get-policy-version",
        {"policy_arn": arn, "version": "v1"},
        {"PolicyVersion": {"Document": {"Statement": [statement]}}},
    )


@pytest.mark.parametrize(
    ("last_action", "expected"), [("ecs:UpdateService", "PASS"), ("cloudtrail:StopLogging", "UNKNOWN")]
)
def test_rounds_converge_on_the_named_roles_ci_may_assume(tmp_path, monkeypatch, last_action, expected):
    responses = _responses()
    role_arn = f"arn:aws:iam::{ACCOUNT}:role"
    attached = responses["aws-iam-list-attached-role-policies", (("role", "publish"),)]["result"]
    ci_policy = attached["AttachedPolicies"][0]["PolicyArn"]
    version = next(
        response["result"]
        for (operation, params), response in responses.items()
        if operation == "aws-iam-get-policy-version" and ("policy_arn", ci_policy) in params
    )
    roles = [f"deploy-{number}" for number in range(6)]
    version["PolicyVersion"]["Document"]["Statement"].append(
        {"Effect": "Allow", "Action": "sts:AssumeRole", "Resource": [f"{role_arn}/{role}" for role in roles]}
    )
    for role in roles:
        nested = {"Effect": "Allow", "Action": "sts:AssumeRole", "Resource": f"{role_arn}/{role}-task"}
        _managed_policy(responses, role, role, nested)
        last = {"Effect": "Allow", "Action": last_action, "Resource": "*"}
        _managed_policy(responses, f"{role}-task", f"{role}-task", last)
    monkeypatch.setattr(sys.modules[__name__], "_responses", lambda scenario="": responses)
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    assert _converge(tmp_path, config, ACCOUNT, "") == 0
    _, _, out = _evaluate(tmp_path, config)
    row = _rows(out)["H-CL-15"]
    assert row["status"] == expected, row["evidence"]
    assert "not read" not in row["evidence"]


def test_a_round_that_adds_nothing_is_the_last(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, _ = _plan(tmp_path, config)
    assert code == 10
    # The batch ran, but its file holds none of the reads the plan asked for.
    _write(
        _saved(tmp_path) / summary["save"], {"version": 1, "provider": "aws", "scope": ACCOUNT, "reads": []}
    )
    summary, code, plan = _plan(tmp_path, config)
    assert code == cloud_audit.EXIT_NOT_CONVERGED == 11
    assert summary["converged"] is False
    assert summary["complete"] is False
    assert summary["reads"] > 0
    assert not plan.exists()


def test_a_round_that_answers_some_reads_goes_on(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, _, plan = _plan(tmp_path, config)
    _answer(plan, _saved(tmp_path), summary["save"], _responses(), limit=1)
    summary, code, _ = _plan(tmp_path, config)
    assert code == 10
    assert summary["round"] == 2


def test_round_limit_reports_not_converged(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud_audit, "MAX_ROUNDS", 6)
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    responses = _responses()
    for _ in range(cloud_audit.MAX_ROUNDS):
        summary, code, plan = _plan(tmp_path, config)
        assert code == 10
        _answer(plan, _saved(tmp_path), summary["save"], responses, limit=1)
    summary, code, _ = _plan(tmp_path, config)
    assert code == 11
    assert summary["converged"] is False
    assert summary["round"] == cloud_audit.MAX_ROUNDS + 1

    summary, code, out = _evaluate(tmp_path, config)
    assert code == 0
    rows = _rows(out)
    # Six rounds of one read each never reach the trail or the bucket reads.
    assert rows["H-CL-13"]["status"] == "UNKNOWN"
    assert (
        "not read: the read plan did not converge (aws-cloudtrail-describe-trails)"
        in rows["H-CL-13"]["evidence"]
    )
    assert rows["H-CL-06"]["status"] == "UNKNOWN"
    assert (
        "not read: the read plan did not converge (aws-s3api-get-bucket-versioning)"
        in rows["H-CL-06"]["evidence"]
    )


def test_plan_refuses_a_scope_the_configuration_does_not_list(tmp_path):
    summary, code, _ = _plan(tmp_path, _config(tmp_path, aws=_aws(ACCOUNT)), scope=OTHER_ACCOUNT)
    assert code == 1
    assert OTHER_ACCOUNT in summary["error"]


@pytest.mark.parametrize("scope", ["acme_prod", "../x"])
def test_plan_refuses_a_scope_batch_would_refuse(tmp_path, scope):
    # Even when the configuration lists it: batch accepts only [A-Za-z0-9][A-Za-z0-9-]{0,63}.
    config = _config(tmp_path, aws=_aws(ACCOUNT, scope))
    out = tmp_path / "plan.json"
    argv = [
        "plan", "--provider", "aws", "--scope", scope, "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO, "--out", str(out),
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    assert code == 1
    assert "is not an account, project or subscription ID" in summary["error"]
    assert not out.exists()


def test_a_stale_plan_is_removed_even_when_planning_fails(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, plan = _plan(tmp_path, config)
    assert code == 10
    assert plan.exists()
    (_saved(tmp_path) / summary["save"]).write_text("not json", encoding="utf-8")
    summary, code, plan = _plan(tmp_path, config)
    assert code == 1
    assert "cannot read the saved round" in summary["error"]
    assert not plan.exists()


def test_the_written_plan_is_one_batch_accepts(tmp_path):
    cloud_batch = pytest.importorskip("vetted_ops.cloud_batch")
    _, code, plan = _plan(tmp_path, _config(tmp_path, aws=_aws(ACCOUNT)))
    assert code == 10
    loaded = cloud_batch.load_plan(plan)
    assert (loaded.provider, loaded.scope) == ("aws", ACCOUNT)
    assert LISTING_READS <= {op for op, _ in loaded.reads}


# --- evaluate ---------------------------------------------------------------------


def test_evaluate_writes_one_row_per_selected_cloud_measure(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    assert _converge(tmp_path, config, ACCOUNT, "pinned_trust") == 0
    summary, code, out = _evaluate(tmp_path, config)
    assert code == 0
    assert summary["ok"] is True
    rows = _rows(out)
    assert set(rows) == set(DECIDABLE_MEASURES)
    for row in rows.values():
        assert row["status"] in results.CHECK_STATUSES
        assert ACCOUNT in row["evidence"]
        assert "not read: " not in row["evidence"]


def test_two_scopes_merge_worst_first(tmp_path):
    single: dict[str, dict[str, dict[str, Any]]] = {}
    for scope, scenario in ((ACCOUNT, "pinned_trust"), (OTHER_ACCOUNT, "unpinned_trust")):
        folder = tmp_path / scope
        folder.mkdir()
        config = _config(folder, aws=_aws(scope))
        assert _converge(folder, config, scope, scenario) == 0
        _, code, out = _evaluate(folder, config)
        assert code == 0
        single[scope] = _rows(out)
    both = tmp_path / "both"
    saved = _saved(both)
    for scope in (ACCOUNT, OTHER_ACCOUNT):
        for path in cloud_audit.round_files(_saved(tmp_path / scope), "aws", scope):
            shutil.copy(path, saved / path.name)
    _, code, out = _evaluate(both, _config(both, aws=_aws(ACCOUNT, OTHER_ACCOUNT)))
    assert code == 0
    merged = _rows(out)
    severity = {"PASS": 0, "UNKNOWN": 1, "GAP": 2}
    for measure, row in merged.items():
        first, second = single[ACCOUNT][measure], single[OTHER_ACCOUNT][measure]
        worst = max(first["status"], second["status"], key=severity.__getitem__)
        assert row["status"] == worst, measure
        for scope, scoped in ((ACCOUNT, first), (OTHER_ACCOUNT, second)):
            if scoped["status"] == worst:
                assert scope in row["evidence"], measure
    assert merged["H-CL-02"]["status"] == "GAP"
    assert single[ACCOUNT]["H-CL-02"]["status"] == "PASS"
    assert OTHER_ACCOUNT in merged["H-CL-02"]["evidence"]


def test_a_provider_without_scopes_is_unknown(tmp_path):
    _, code, out = _evaluate(tmp_path, _config(tmp_path, aws=_aws()))
    assert code == 0
    rows = _rows(out)
    assert {row["status"] for row in rows.values()} == {"UNKNOWN"}


def test_a_scope_with_no_rounds_is_unknown(tmp_path):
    _, code, out = _evaluate(tmp_path, _config(tmp_path, aws=_aws(ACCOUNT)))
    assert code == 0
    rows = _rows(out)
    assert set(rows) == set(DECIDABLE_MEASURES)
    for row in rows.values():
        assert row["status"] == "UNKNOWN", row
        assert ACCOUNT in row["evidence"]


def test_a_measure_selected_twice_has_one_row(tmp_path):
    selection = _write(
        tmp_path / "selection.json",
        {"profile": PROFILE, "measures": [{"id": "H-CL-01"}, {"id": "H-CL-13"}, {"id": "H-CL-01"}]},
    )
    out = tmp_path / "cloud-result.json"
    argv = [
        "evaluate", "--selection", str(selection), "--config", str(_config(tmp_path, state="none")),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO,
        "--project-root", str(_project(tmp_path)), "--out", str(out),
    ]  # fmt: skip
    _, code = cloud_audit.run(argv)
    assert code == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert [row["id"] for row in document["results"]] == ["H-CL-01", "H-CL-13"]


def test_none_is_nothing_to_check(tmp_path):
    _, code, out = _evaluate(tmp_path, _config(tmp_path, state="none"))
    assert code == 0
    rows = _rows(out)
    assert set(rows) == set(DECIDABLE_MEASURES)
    for row in rows.values():
        assert row["status"] == "PASS"
        assert row["evidence"] == "nothing to check: no cloud provider (answered 2026-12-01)"


def test_none_contradicted_is_unknown(tmp_path):
    project = _project(tmp_path, "aws")
    summary, code, out = _evaluate(tmp_path, _config(tmp_path, state="none"), project)
    assert code == 0
    rows = _rows(out)
    for row in rows.values():
        assert row["status"] == "UNKNOWN"
        assert "the configuration says no cloud, but .github/workflows/aws.yml:" in row["evidence"]
        assert "logs in to aws" in row["evidence"]
        assert row["confirm"]
    assert summary["notes"] == [rows["H-CL-01"]["evidence"]]


def test_an_unlisted_provider_login_is_a_note_and_leaves_the_rows_alone(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    assert _converge(tmp_path, config, ACCOUNT, "pinned_trust") == 0
    _, code, out = _evaluate(tmp_path, config, _project(tmp_path))
    assert code == 0
    without = _rows(out)
    gcp_project = _project(tmp_path / "with-gcp", "gcp")
    summary, code, out = _evaluate(tmp_path, config, gcp_project)
    assert code == 0
    assert _rows(out) == without
    [note] = summary["notes"]
    assert note.startswith(".github/workflows/gcp.yml:")
    assert note.endswith("logs in to gcp, which the configuration does not list")
    assert all("gcp" not in row["evidence"] for row in _rows(out).values())


def test_unanswered_needs_an_answer(tmp_path):
    summary, code, out = _evaluate(tmp_path, _config(tmp_path, state="unanswered", answered=None))
    assert code == cloud_audit.EXIT_NEEDS_ANSWER == 12
    assert summary["needs"] == "cloud-answer"
    assert not out.exists()


def test_main_prints_json_and_returns_the_exit_code(tmp_path, capsys):
    config = _config(tmp_path, state="unanswered", answered=None)
    argv = [
        "evaluate", "--selection", str(_selection(tmp_path)), "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO, "--out", str(tmp_path / "out.json"),
    ]  # fmt: skip
    assert cloud_audit.main(argv) == 12
    assert json.loads(capsys.readouterr().out)["needs"] == "cloud-answer"


# --- the report -------------------------------------------------------------------


@pytest.fixture
def git_project(tmp_path: Path) -> Path:
    root = _project(tmp_path)
    (root / ".git").mkdir()
    return root


def test_the_report_reads_a_cloud_result_file(tmp_path, git_project):
    config = _config(tmp_path, state="none")
    _, code, out = _evaluate(tmp_path, config, git_project)
    assert code == 0
    markdown, summary, code = results.run(
        [
            "--selection", str(_selection(tmp_path)),
            "--results", str(out),
            "--config", str(config),
            "--project-root", str(git_project),
            "--today", "2026-12-23",
        ]
    )  # fmt: skip
    assert code == 0, summary
    assert markdown
    rows = {row["id"]: row for row in summary["results"]}
    assert rows["H-CL-01"]["status"] == "PASS"
    assert rows["H-CL-01"]["source"] == "cloud"


SCOPES = {
    "aws": ("accounts", ACCOUNT),
    "gcp": ("projects", "acme-widget"),
    "azure": ("subscriptions", "00000000-0000-0000-0000-000000000000"),
}


@pytest.mark.parametrize("provider", sorted(SCOPES))
def test_every_provider_plans_a_first_round_for_its_scope(tmp_path, provider):
    key, scope = SCOPES[provider]
    block = {
        key: [scope],
        "identities": ["11111111-2222-3333-4444-555555555555"] if provider == "azure" else [],
    }
    cloud = {"iac": None, "aws": None, "gcp": None, "azure": None, provider: {**block, "storage": []}}
    config = _write(
        tmp_path / "config.json",
        {"ok": True, "config": {"cloud": cloud, "cloud_state": "providers", "cloud_answered": None}},
    )
    out = tmp_path / "plan.json"
    argv = [
        "plan", "--provider", provider, "--scope", scope, "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO, "--out", str(out),
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    assert code == 10, summary
    assert summary["save"] == f"cloud-{provider}-{scope}-r1.json"
    document = json.loads(out.read_text(encoding="utf-8"))
    assert (document["provider"], document["scope"]) == (provider, scope)
    assert document["reads"]


# --- suggest ----------------------------------------------------------------------

AWS_WORKFLOW = """\
on: push
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/release/ci-release
          aws-region: eu-west-1
"""


def _workflow_project(tmp_path: Path, text: str) -> Path:
    root = tmp_path / "project"
    folder = root / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ci.yml").write_text(text, encoding="utf-8")
    return root


def _suggest(tmp_path: Path, provider: str, text: str) -> tuple[dict[str, Any], int]:
    root = _workflow_project(tmp_path, text)
    config = _config(tmp_path, state="unanswered", answered=None)
    return cloud_audit.run(
        ["suggest", "--provider", provider, "--config", str(config), "--project-root", str(root)]
    )


def test_suggest_aws_from_role_arn(tmp_path):
    import tomllib

    summary, code = _suggest(tmp_path, "aws", AWS_WORKFLOW)
    assert code == 0
    assert summary["config_block"] == {"accounts": ["123456789012"], "identities": ["ci-release"]}
    policy = tomllib.loads(summary["policy_table"])
    assert policy["cloud"]["aws"]["region"] == "eu-west-1"
    assert policy["cloud"]["aws"]["accounts"] == {}
    assert "SSO PROFILE" in summary["policy_table"]
    assert "cloud.aws.sso_profile" in summary["missing"]
    assert "cloud.aws.storage" in summary["missing"]
    assert "cloud.aws.iam_users" in summary["missing"]
    assert summary["grant"] == sorted(cloud_audit.aws.CATALOGUE_OPERATIONS)


def test_suggest_aws_names_roles_by_arn_across_accounts(tmp_path):
    other = AWS_WORKFLOW.replace("123456789012", "210987654321")
    (tmp_path / "project/.github/workflows").mkdir(parents=True)
    (tmp_path / "project/.github/workflows/other.yml").write_text(other, encoding="utf-8")
    summary, _ = _suggest(tmp_path, "aws", AWS_WORKFLOW)
    identities = summary["config_block"]["identities"]
    assert len(identities) == 2
    assert all(name.startswith("arn:aws:iam::") and name.endswith("ci-release") for name in identities)


def test_suggest_leaves_secret_expressions_missing(tmp_path):
    import tomllib

    text = """\
on: push
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: azure/login@v2
        with:
          client-id: ${{ secrets.AZURE_CLIENT_ID }}
          tenant-id: ${{ secrets.AZURE_TENANT_ID }}
          subscription-id: 22222222-2222-2222-2222-222222222222
"""
    summary, code = _suggest(tmp_path, "azure", text)
    assert code == 0
    assert summary["config_block"] == {"subscriptions": ["22222222-2222-2222-2222-222222222222"]}
    assert "cloud.azure.identities" in summary["missing"]
    assert "cloud.azure.tenant" in summary["missing"]
    assert "secrets" not in json.dumps(summary["config_block"])
    policy = tomllib.loads(summary["policy_table"])
    assert "tenant" not in policy["cloud"]["azure"]
    assert policy["cloud"]["azure"]["subscriptions"] == ["22222222-2222-2222-2222-222222222222"]


def test_suggest_gcp_and_azure_literals(tmp_path):
    import tomllib

    gcp = """\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: projects/my-project-123/locations/global/workloadIdentityPools/p/providers/g
          service_account: ci@my-project-123.iam.gserviceaccount.com
"""
    summary, _ = _suggest(tmp_path, "gcp", gcp)
    assert summary["config_block"] == {
        "projects": ["my-project-123"],
        "identities": ["ci@my-project-123.iam.gserviceaccount.com"],
    }
    assert "cloud.gcp.impersonate" in summary["missing"]
    assert tomllib.loads(summary["policy_table"])["cloud"]["gcp"]["projects"] == ["my-project-123"]
    assert summary["grant"] == sorted(cloud_audit.gcp.CATALOGUE_OPERATIONS)

    azure = """\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: azure/login@v2
        with:
          client-id: 11111111-2222-3333-4444-555555555555
          tenant-id: 33333333-2222-3333-4444-555555555555
          subscription-id: 22222222-2222-3333-4444-555555555555
"""
    summary, _ = _suggest(tmp_path, "azure", azure)
    assert summary["config_block"] == {
        "subscriptions": ["22222222-2222-3333-4444-555555555555"],
        "tenant": "33333333-2222-3333-4444-555555555555",
        "identities": ["11111111-2222-3333-4444-555555555555"],
    }
    assert tomllib.loads(summary["policy_table"])["cloud"]["azure"]["tenant"].startswith("33333333")


def test_suggest_gcp_project_number_is_missing_not_a_project(tmp_path):
    text = """\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: projects/123456789/locations/global/workloadIdentityPools/p/providers/g
"""
    summary, _ = _suggest(tmp_path, "gcp", text)
    assert "projects" not in summary["config_block"]
    assert "cloud.gcp.projects" in summary["missing"]


def test_suggest_treats_workflow_values_as_data(tmp_path):
    text = """\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: "arn:aws:iam::12345:role/x\\"]\\n[evil]"
          aws-region: "us-east-1\\"\\n[evil]"
"""
    summary, _ = _suggest(tmp_path, "aws", text)
    assert summary["config_block"] == {}
    assert "[evil]" not in summary["policy_table"]
    assert "cloud.aws.accounts" in summary["missing"]
    assert "cloud.aws.identities" in summary["missing"]


def test_suggest_policy_table_always_parses(tmp_path):
    import tomllib

    for provider in cloud_audit.PROVIDERS:
        summary, code = _suggest(tmp_path, provider, "on: push\njobs: {}\n")
        assert code == 0
        tomllib.loads(summary["policy_table"])
        assert summary["missing"]


def test_suggest_refuses_a_missing_config(tmp_path):
    root = _workflow_project(tmp_path, AWS_WORKFLOW)
    summary, code = cloud_audit.run(
        ["suggest", "--provider", "aws", "--config", str(tmp_path / "nope.json"), "--project-root", str(root)]
    )
    assert code == 1
    assert summary["ok"] is False


def test_suggest_accepts_ascii_digits_only(tmp_path):
    arabic = "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660\u0661\u0662"
    text = AWS_WORKFLOW.replace("123456789012", arabic)
    summary, _ = _suggest(tmp_path, "aws", text)
    assert "accounts" not in summary["config_block"]
    assert "cloud.aws.accounts" in summary["missing"]
    assert arabic not in summary["policy_table"]


def test_toml_string_escapes_and_refuses_control_characters():
    import tomllib

    for value in ("plain", 'a"b', "a\\b", 'x" = "y', "ünï"):
        assert tomllib.loads(f"k = {cloud_audit.toml_string(value)}")["k"] == value
    for value in ("a\nb", "a\x00b", "a\x7fb", "a\tb"):
        with pytest.raises(cloud_audit.CloudAuditError):
            cloud_audit.toml_string(value)


def test_suggest_gcp_project_from_a_service_account_email_alone_is_a_hint(tmp_path):
    import tomllib

    text = """\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: google-github-actions/auth@v2
        with:
          service_account: ci@my-project-123.iam.gserviceaccount.com
"""
    summary, _ = _suggest(tmp_path, "gcp", text)
    assert "projects" not in summary["config_block"]
    assert "cloud.gcp.projects" in summary["missing"]
    assert "projects" not in tomllib.loads(summary["policy_table"])["cloud"]["gcp"]
    assert "my-project-123" in summary["policy_table"]


def test_cloud_logins_differing_only_in_inputs_are_equal_and_hash_equal():
    from repo_hardening.cloud_workflows import CloudLogin

    one = CloudLogin("aws", "a.yml:1", None, None, None, inputs={"role-to-assume": "x"})
    two = CloudLogin("aws", "a.yml:1", None, None, None, inputs={"role-to-assume": "y"})
    assert one == two
    assert hash(one) == hash(two)


# --- Azure identities and Key Vaults from the configuration -----------------------

AZ_SUB = "00000000-0000-0000-0000-000000000000"
AZ_APP = "11111111-2222-3333-4444-555555555555"
AZ_VAULT = (
    f"/subscriptions/{AZ_SUB}/resourceGroups/rg-security/providers/Microsoft.KeyVault/vaults/Acme-Widget-KV"
)


def _azure_config(tmp_path: Path, block: dict[str, Any]) -> Path:
    cloud = {
        "iac": None,
        "aws": None,
        "gcp": None,
        "azure": {"subscriptions": [AZ_SUB], "storage": [], **block},
    }
    config = {"cloud": cloud, "cloud_state": "providers", "cloud_answered": None}
    return _write(
        tmp_path / "azure-config.json", {"ok": True, "config": config, "errors": [], "warnings": []}
    )


def test_azure_mapping_identities_are_resolved_through_catalogue_reads(tmp_path):
    identities = [
        {"client_id": AZ_APP, "kind": "app"},
        {"name": "ci-mi", "kind": "managed-identity", "resource_group": "rg-ci"},
    ]
    config = _azure_config(
        tmp_path, {"identities": identities, "storage": ["https://acmelive.blob.core.windows.net/x"]}
    )
    out = tmp_path / "plan.json"
    argv = [
        "plan", "--provider", "azure", "--scope", AZ_SUB, "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", REPO, "--out", str(out),
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    assert code == cloud_audit.EXIT_READS_NEEDED, summary
    reads = json.loads(out.read_text(encoding="utf-8"))["reads"]
    asked = {(read["op"], tuple(sorted(read["params"].items()))) for read in reads}
    assert ("az-ad-app-show", (("client_id", AZ_APP),)) in asked
    assert ("az-identity-show", (("identity", "ci-mi"), ("resource_group", "rg-ci"))) in asked
    assert ("az-storage-account-show", (("storage_account", "acmelive"),)) in asked


@pytest.mark.parametrize(
    ("provider", "scope", "reads"),
    [
        (
            "aws",
            "123456789012",
            {
                "aws-iam-list-oidc-providers": {"OpenIDConnectProviderList": []},
                "aws-iam-list-roles": {"Roles": []},
            },
        ),
        (
            "gcp",
            "acme-widget",
            {
                "gcp-projects-get-ancestors-iam-policy": [
                    {"id": "acme-widget", "type": "project", "policy": {"bindings": []}}
                ],
                "gcp-wif-pools-list": [],
                "gcp-project-get-iam-policy": {"bindings": []},
                "gcp-service-accounts-list": [],
            },
        ),
    ],
)
def test_configured_identities_reach_the_adapter(provider, scope, reads):
    runner = cast(Any, lambda op, params: reads[op])
    adapter = cloud_audit.build_adapter(
        provider, scope, {"cloud": {provider: {"identities": ["ci-release"]}}}, runner
    )
    assert adapter.discover_ci_identities(REPO) == ()
    assert adapter.undiscovered_identities() == ("ci-release",)


@pytest.mark.parametrize(
    ("provider", "scopes_key", "listed", "identity", "reads"),
    [
        (
            "aws",
            "accounts",
            ["123456789012", "210987654321"],
            "arn:aws:iam::210987654321:role/release",
            {
                "aws-iam-list-oidc-providers": {"OpenIDConnectProviderList": []},
                "aws-iam-list-roles": {"Roles": []},
            },
        ),
        (
            "gcp",
            "projects",
            ["acme-widget", "acme-other"],
            "release@acme-other.iam.gserviceaccount.com",
            {
                "gcp-projects-get-ancestors-iam-policy": [],
                "gcp-wif-pools-list": [],
                "gcp-project-get-iam-policy": {"bindings": []},
                "gcp-service-accounts-list": [],
            },
        ),
    ],
)
def test_an_identity_of_another_scope_needs_that_scope_configured(
    provider, scopes_key, listed, identity, reads
):
    runner = cast(Any, lambda op, params: reads[op])

    def left_out(audited):
        block = {scopes_key: audited, "identities": [identity]}
        adapter = cloud_audit.build_adapter(provider, listed[0], {"cloud": {provider: block}}, runner)
        adapter.discover_ci_identities(REPO)
        return adapter.undiscovered_identities()

    assert left_out(listed) == ()
    assert left_out(listed[:1]) == (identity,)


def test_azure_string_identities_keep_their_meaning(tmp_path):
    config_data = {"cloud": {"azure": {"identities": [AZ_APP]}}}
    runner = cloud_audit.ReplayRunner(cloud_audit.SavedReads.load([], "azure", AZ_SUB), "azure")
    adapter = cloud_audit.build_adapter("azure", AZ_SUB, config_data, runner)
    found = adapter.discover_ci_identities(REPO)
    # No mapping entry, so no identity read: only the federated-credential read is asked.
    assert {op for op, _ in runner.missing} == {"az-ad-app-federated-credential-list"}
    assert isinstance(found, Unknown)  # the federated credentials were not saved
    assert isinstance(adapter, cloud_audit.AzureAdapter)
    spec = adapter._identities[AZ_APP]
    assert (spec.id, spec.display_name, spec.kind, spec.assignee) == (AZ_APP, AZ_APP, "app", "")


def test_suggest_azure_asks_for_key_vault_resource_ids_and_grants_the_new_reads(tmp_path):
    azure_workflow = f"""\
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: azure/login@v2
        with:
          client-id: {AZ_APP}
          tenant-id: 33333333-2222-3333-4444-555555555555
          subscription-id: 22222222-2222-3333-4444-555555555555
"""
    summary, _ = _suggest(tmp_path, "azure", azure_workflow)
    assert "cloud.azure.key_vaults" in summary["missing"]
    assert "Key Vault resource IDs" in summary["policy_table"]
    assert {"az-ad-app-show", "az-identity-show"} <= set(summary["grant"])


def test_suggest_azure_drafts_configured_key_vaults_into_the_policy(tmp_path):
    import tomllib

    root = _workflow_project(tmp_path, "on: push\njobs: {}\n")
    config = _azure_config(tmp_path, {"key_vaults": [AZ_VAULT]})
    summary, code = cloud_audit.run(
        ["suggest", "--provider", "azure", "--config", str(config), "--project-root", str(root)]
    )
    assert code == 0
    assert "cloud.azure.key_vaults" not in summary["missing"]
    assert tomllib.loads(summary["policy_table"])["cloud"]["azure"]["key_vaults"] == [AZ_VAULT.lower()]


def test_suggest_azure_emits_every_configured_vault_lower_cased(tmp_path):
    import tomllib

    lowered = AZ_VAULT.replace("resourceGroups", "resourcegroups").replace(
        "Microsoft.KeyVault", "microsoft.keyvault"
    )
    second = AZ_VAULT.replace("Acme-Widget-KV", "Other-KV")
    root = _workflow_project(tmp_path, "on: push\njobs: {}\n")
    config = _azure_config(tmp_path, {"key_vaults": [lowered, second]})
    summary, _ = cloud_audit.run(
        ["suggest", "--provider", "azure", "--config", str(config), "--project-root", str(root)]
    )
    assert "cloud.azure.key_vaults" not in summary["missing"]
    assert tomllib.loads(summary["policy_table"])["cloud"]["azure"]["key_vaults"] == [
        lowered.lower(),
        second.lower(),
    ]


def test_azure_storage_targets_are_account_names_lower_cased_and_unique():
    block = {
        "storage": [
            "https://AcmeLive.blob.core.windows.net/a",
            "https://acmelive.blob.core.windows.net/b",
            "https://other.example/x",
        ]
    }
    assert cloud_audit._storage_targets("azure", block) == ("acmelive", "https://other.example/x")


def test_suggest_azure_storage_accounts_agree_with_the_adapter(tmp_path):
    import tomllib

    root = _workflow_project(tmp_path, "on: push\njobs: {}\n")
    storage = [
        "https://AcmeLive.blob.core.windows.net/a",
        "https://ACMELIVE.blob.core.windows.net/b",
        "https://other.example/x",
    ]
    config = _azure_config(tmp_path, {"storage": storage})
    summary, _ = cloud_audit.run(
        ["suggest", "--provider", "azure", "--config", str(config), "--project-root", str(root)]
    )
    assert tomllib.loads(summary["policy_table"])["cloud"]["azure"]["storage_accounts"] == ["acmelive"]
    only_bad = _azure_config(tmp_path, {"storage": ["https://other.example/x"]})
    summary, _ = cloud_audit.run(
        ["suggest", "--provider", "azure", "--config", str(only_bad), "--project-root", str(root)]
    )
    assert "# storage_accounts = SUPPLY THIS" in summary["policy_table"]
