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

"""``plan`` and ``evaluate`` bounded by the vetted-ops policy, and bound to one audit run."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

import pytest

from repo_hardening import cloud_audit
from repo_hardening.cloud import aws, azure, read_policy
from test_cloud_audit import (
    ACCOUNT,
    AZ_SUB,
    AZ_VAULT,
    _answer,
    _aws,
    _azure_config,
    _config,
    _converge,
    _evaluate,
    _plan,
    _responses,
    _rows,
    _saved,
    _write,
)

LOG_BUCKET = "acme-audit-logs"


def _policy_toml(
    *,
    granted: frozenset[str] = aws.CATALOGUE_OPERATIONS,
    buckets: tuple[str, ...] = ("acme-widget-live",),
    accounts: tuple[str, ...] = (ACCOUNT,),
) -> str:
    ops = ", ".join(json.dumps(op) for op in sorted(granted))
    lines = [
        "workspace = '/tmp/ws'",
        "[repos]",
        "upstream = 'acme/widget'",
        "[callers]",
        f"repo-hardening-audit = [{ops}]",
        "[cloud.aws]",
        f"buckets = [{', '.join(json.dumps(b) for b in buckets)}]",
        "[cloud.aws.accounts]",
        *(f'"{account}" = "audit"' for account in accounts),
    ]
    return "\n".join(lines) + "\n"


def _policy(tmp_path: Path, text: str) -> tuple[Path, tuple[str, ...]]:
    path = tmp_path / "policy.toml"
    path.write_text(text, encoding="utf-8")
    return path, ("--vetted-ops-policy", str(path))


def _planned_reads(tmp_path: Path, config: Path, extra: tuple[str, ...]) -> list[tuple[str, dict[str, str]]]:
    """Every read any round of a converging loop planned."""
    responses = _responses()
    planned: list[tuple[str, dict[str, str]]] = []
    for _ in range(cloud_audit.MAX_ROUNDS + 1):
        summary, code, plan = _plan(tmp_path, config, extra=extra)
        if code != cloud_audit.EXIT_READS_NEEDED:
            return planned
        document = json.loads(plan.read_text(encoding="utf-8"))
        planned.extend((read["op"], read["params"]) for read in document["reads"])
        _answer(plan, _saved(tmp_path), summary["save"], responses)
    raise AssertionError("the plan never stopped")


# --- I1: the policy bounds the plan ----------------------------------------------


def test_without_a_policy_the_log_bucket_is_planned(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    planned = _planned_reads(tmp_path, config, ())
    assert any(params.get("bucket") == LOG_BUCKET for _, params in planned)


def test_an_unlisted_log_bucket_is_never_planned_and_is_unknown_naming_the_policy_line(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    _, extra = _policy(tmp_path, _policy_toml())
    planned = _planned_reads(tmp_path, config, extra)
    assert planned
    assert all(params.get("bucket") != LOG_BUCKET for _, params in planned)
    summary, code, out = _evaluate(tmp_path, config, extra=extra)
    assert code == 0, summary
    rows = _rows(out)
    reason = f"{LOG_BUCKET}: not listed in [cloud.aws] buckets"
    unknown = [row for row in rows.values() if reason in row["evidence"]]
    assert unknown and all(row["status"] == "UNKNOWN" for row in unknown)
    assert all("not read: " not in row["evidence"] for row in rows.values())


def test_an_ungranted_operation_is_never_planned_is_unknown_and_warned(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    granted = aws.CATALOGUE_OPERATIONS - {"aws-iam-get-role"}
    _, extra = _policy(tmp_path, _policy_toml(granted=granted, buckets=("acme-widget-live", LOG_BUCKET)))
    summary, code, _ = _plan(tmp_path, config, extra=extra)
    assert code == cloud_audit.EXIT_READS_NEEDED
    warning = "[callers] repo-hardening-audit is not granted aws-iam-get-role"
    assert any(warning in line for line in summary["warnings"])
    planned = _planned_reads(tmp_path, config, extra)
    assert "aws-iam-get-role" not in {op for op, _ in planned}
    summary, code, out = _evaluate(tmp_path, config, extra=extra)
    assert code == 0
    assert any(warning in line for line in summary["warnings"])
    reason = "aws-iam-get-role: not granted to repo-hardening-audit in [callers]"
    assert any(reason in row["evidence"] and row["status"] == "UNKNOWN" for row in _rows(out).values())


def test_a_scope_the_policy_does_not_list_plans_nothing(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    _, extra = _policy(tmp_path, _policy_toml(accounts=("210987654321",)))
    summary, code, plan = _plan(tmp_path, config, extra=extra)
    assert code == 0 and summary["complete"] is True and not plan.exists()
    _, code, out = _evaluate(tmp_path, config, extra=extra)
    assert code == 0
    reason = f"{ACCOUNT}: not listed in [cloud.aws.accounts]"
    assert all(row["status"] == "UNKNOWN" and reason in row["evidence"] for row in _rows(out).values())


def test_an_unreadable_policy_is_an_error(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    _, extra = _policy(tmp_path, "this is [not toml")
    summary, code, _ = _plan(tmp_path, config, extra=extra)
    assert code == 1 and "--vetted-ops-policy" in summary["error"]
    summary, code, _ = _evaluate(tmp_path, config, extra=extra)
    assert code == 1 and "--vetted-ops-policy" in summary["error"]


def test_the_policy_refuses_azure_vaults_and_accounts_it_does_not_list():
    policy = read_policy.ReadPolicy(
        "azure",
        True,
        frozenset(azure.CATALOGUE_OPERATIONS),
        frozenset({AZ_SUB}),
        frozenset({"acmelive"}),
        frozenset({AZ_VAULT.lower()}),
    )
    other_vault = AZ_VAULT.replace("Acme-Widget-KV", "Other-KV")
    account = f"/subscriptions/{AZ_SUB}/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/"
    op = "az-monitor-diagnostic-settings-list"
    assert policy.refusal(op, {"resource": AZ_VAULT}, AZ_SUB) is None
    assert policy.refusal(op, {"resource": other_vault}, AZ_SUB) == (
        f"{op} {other_vault}: not listed in [cloud.azure] key_vaults"
    )
    assert policy.refusal(op, {"resource": account + "acmelive"}, AZ_SUB) is None
    assert policy.refusal(op, {"resource": account + "logsacct/blobServices/default"}, AZ_SUB) == (
        f"{op} logsacct: not listed in [cloud.azure] storage_accounts"
    )
    assert policy.refusal("az-storage-account-show", {"storage_account": "logsacct"}, AZ_SUB) == (
        "az-storage-account-show logsacct: not listed in [cloud.azure] storage_accounts"
    )


def test_azure_plan_leaves_out_an_unlisted_storage_account(tmp_path):
    config = _azure_config(
        tmp_path, {"identities": [], "storage": ["https://acmelive.blob.core.windows.net/x"]}
    )
    _, extra = _policy(
        tmp_path,
        "[callers]\n"
        f"repo-hardening-audit = [{', '.join(json.dumps(op) for op in sorted(azure.CATALOGUE_OPERATIONS))}]\n"
        f'[cloud.azure]\ntenant = "{AZ_SUB}"\nsubscriptions = ["{AZ_SUB}"]\nstorage_accounts = ["other"]\n',
    )
    out = tmp_path / "plan.json"
    argv = [
        "plan", "--provider", "azure", "--scope", AZ_SUB, "--config", str(config),
        "--saved-dir", str(_saved(tmp_path)), "--repo", "acme/widget", "--out", str(out), *extra,
    ]  # fmt: skip
    summary, code = cloud_audit.run(argv)
    assert code == cloud_audit.EXIT_READS_NEEDED, summary
    reads = json.loads(out.read_text(encoding="utf-8"))["reads"]
    assert all(read["params"].get("storage_account") != "acmelive" for read in reads)


# --- I1: the planner's plan passes the dispatcher's own checks --------------------


def _vetted_config(policy: Path, tmp_path: Path) -> Any:
    config_module = pytest.importorskip("vetted_ops.config")
    raw = tomllib.loads(policy.read_text(encoding="utf-8"))
    callers = {name: frozenset(ops) for name, ops in raw["callers"].items()}
    return config_module.Config(
        tracker_repo=None,
        upstream_repo="acme/widget",
        workspace=tmp_path,
        values={},
        endpoints={},
        callers=callers,
        cloud=raw["cloud"],
        approved=True,
    )


@pytest.mark.parametrize("ungranted", [frozenset(), frozenset({"aws-iam-get-role"})])
def test_check_plan_accepts_every_plan_the_policy_bounded_planner_writes(tmp_path, ungranted):
    cloud_batch = pytest.importorskip("vetted_ops.cloud_batch")
    cloud = pytest.importorskip("vetted_ops.cloud")
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    policy, extra = _policy(tmp_path, _policy_toml(granted=aws.CATALOGUE_OPERATIONS - ungranted))
    vetted = _vetted_config(policy, tmp_path)
    responses = _responses()
    rounds = 0
    for _ in range(cloud_audit.MAX_ROUNDS + 1):
        summary, code, plan = _plan(tmp_path, config, extra=extra)
        if code != cloud_audit.EXIT_READS_NEEDED:
            break
        loaded = cloud_batch.load_plan(plan)
        cloud_batch.check_plan(loaded, vetted, read_policy.CALLER, ACCOUNT)  # raises on any refusal
        assert all(params.get("bucket") != LOG_BUCKET for _, params in loaded.reads)
        _answer(plan, _saved(tmp_path), summary["save"], responses)
        rounds += 1
    assert code == 0 and rounds > 1
    # The same loop without the policy writes a plan the dispatcher refuses whole.
    unbounded = tmp_path / "unbounded"
    unbounded.mkdir()
    refused = False
    for _ in range(cloud_audit.MAX_ROUNDS + 1):
        summary, code, plan = _plan(unbounded, config)
        if code != cloud_audit.EXIT_READS_NEEDED:
            break
        try:
            cloud_batch.check_plan(cloud_batch.load_plan(plan), vetted, read_policy.CALLER, ACCOUNT)
        except cloud.CloudError:
            refused = True
            break
        _answer(plan, _saved(unbounded), summary["save"], responses)
    assert refused
    _, code, out = _evaluate(tmp_path, config, extra=extra)
    assert code == 0
    rows = _rows(out)
    assert any(f"{LOG_BUCKET}: not listed in [cloud.aws] buckets" in row["evidence"] for row in rows.values())
    for op in ungranted:
        reason = f"{op}: not granted to repo-hardening-audit in [callers]"
        assert any(reason in row["evidence"] and row["status"] == "UNKNOWN" for row in rows.values())


# --- I2: rounds are bound to one audit run ---------------------------------------


def _age(path: Path, seconds: int) -> None:
    stat = path.stat()
    os.utime(path, (stat.st_atime - seconds, stat.st_mtime - seconds))


def test_rounds_older_than_not_before_are_ignored(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    assert _converge(tmp_path, config, ACCOUNT, "pinned_trust") == 0
    for path in cloud_audit.round_files(_saved(tmp_path), "aws", ACCOUNT):
        _age(path, 3600)
    summary, code, _ = _plan(tmp_path, config)
    assert code == 0  # without the flag, the old rounds still count
    start = ("--not-before", _iso(-60))
    summary, code, _ = _plan(tmp_path, config, extra=start)
    assert code == cloud_audit.EXIT_READS_NEEDED
    assert summary["round"] == 1
    _, code, out = _evaluate(tmp_path, config, extra=start)
    assert code == 0
    assert all(row["status"] == "UNKNOWN" for row in _rows(out).values())
    # Rounds of this run count again.
    assert _converge(tmp_path, config, ACCOUNT, "pinned_trust", extra=start) == 0
    _, code, out = _evaluate(tmp_path, config, extra=start)
    assert code == 0
    assert all("not read: " not in row["evidence"] for row in _rows(out).values())


def _iso(offset_seconds: int) -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(seconds=offset_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("value", ["yesterday", "2026-12-24T10:00:00"])
def test_not_before_must_be_an_iso_time_with_an_offset(tmp_path, value):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, _ = _plan(tmp_path, config, extra=("--not-before", value))
    assert code == 1 and "--not-before" in summary["error"]


# --- Minor 4: a loop that stopped says so -----------------------------------------


def test_a_stopped_loop_reads_not_converged(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, _ = _plan(tmp_path, config)
    assert code == 10
    _write(
        _saved(tmp_path) / summary["save"], {"version": 1, "provider": "aws", "scope": ACCOUNT, "reads": []}
    )
    _, code, _ = _plan(tmp_path, config)
    assert code == cloud_audit.EXIT_NOT_CONVERGED
    _, code, out = _evaluate(tmp_path, config)
    assert code == 0
    rows = _rows(out)
    assert all("not read: the read plan did not converge (" in row["evidence"] for row in rows.values())


def test_a_loop_still_running_reads_not_read(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, plan = _plan(tmp_path, config)
    _answer(plan, _saved(tmp_path), summary["save"], _responses(), limit=1)
    _, code, out = _evaluate(tmp_path, config)
    assert code == 0
    evidence = json.dumps(_rows(out))
    assert "not read: aws-" in evidence and "did not converge" not in evidence


# --- Minor 6: what the plan reads -------------------------------------------------


def test_plan_counts_its_reads_per_operation(tmp_path):
    summary, code, plan = _plan(tmp_path, _config(tmp_path, aws=_aws(ACCOUNT)))
    assert code == 10
    reads = json.loads(plan.read_text(encoding="utf-8"))["reads"]
    expected: dict[str, int] = {}
    for read in reads:
        expected[read["op"]] = expected.get(read["op"], 0) + 1
    assert summary["operations"] == dict(sorted(expected.items()))
    assert sum(summary["operations"].values()) == summary["reads"]


# --- I1.3: the suggested policy table says where the log bucket goes --------------


def test_suggest_aws_says_the_log_bucket_goes_in_the_policy_only(tmp_path):
    root = tmp_path / "project" / ".github" / "workflows"
    root.mkdir(parents=True)
    config = _config(tmp_path, state="unanswered", answered=None)
    summary, code = cloud_audit.run(
        ["suggest", "--provider", "aws", "--config", str(config), "--project-root", str(root.parent.parent)]
    )
    assert code == 0
    marker = next(line for line in summary["policy_table"].splitlines() if line.startswith("# buckets"))
    assert "repo-health-config.md" in marker and "log bucket" in marker and "policy only" in marker


# --- Follow-up 1: the policy is found where vetted-ops finds it -------------------

COMMITTED = ".apache-magpie-overrides/tools/vetted-ops/config.toml"
#: The secure sandbox denies every write to a vetted-ops policy path, even under a test's
#: temporary directory, so the stand-in variant reads stand-in names; the `real` variant
#: keeps the real ones and runs wherever that write is allowed (CI, a terminal).
STAND_IN = Path(".policy-under-test", "config.toml")
STAND_IN_PERSONAL = Path("policy-under-test", "config.toml")


@pytest.fixture(params=["stand-in", "real"])
def layout(request, monkeypatch) -> tuple[Path, Path]:
    """The committed and personal policy paths, relative to the checkout and the personal layer."""
    if request.param == "real":
        return read_policy.DEFAULT_RELATIVE_PATH, read_policy.PERSONAL_RELATIVE_PATH
    monkeypatch.setattr(read_policy, "DEFAULT_RELATIVE_PATH", STAND_IN)
    monkeypatch.setattr(read_policy, "PERSONAL_RELATIVE_PATH", STAND_IN_PERSONAL)
    return STAND_IN, STAND_IN_PERSONAL


def _put(path: Path, text: str) -> Path:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except PermissionError:
        pytest.skip("the sandbox denies writes to a vetted-ops policy path; CI runs this variant")
    return path


def _adopted_root(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".apache-magpie.lock").write_text("", encoding="utf-8")
    return root


def test_a_policy_only_in_the_personal_layer_is_found(tmp_path, monkeypatch, layout):
    _, personal = layout
    root = _adopted_root(tmp_path)
    _put(root / ".apache-magpie-local" / personal, _policy_toml())
    monkeypatch.chdir(root)
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    extra = ("--vetted-ops-policy", COMMITTED)
    planned = _planned_reads(tmp_path, config, extra)
    assert planned
    assert all(params.get("bucket") != LOG_BUCKET for _, params in planned)
    summary, code, out = _evaluate(tmp_path, config, extra=extra)
    assert code == 0, summary
    assert summary["warnings"] == []
    reason = f"{LOG_BUCKET}: not listed in [cloud.aws] buckets"
    assert any(reason in row["evidence"] for row in _rows(out).values())


def test_the_committed_policy_wins_over_the_personal_one(tmp_path, layout):
    committed, personal = layout
    root = _adopted_root(tmp_path)
    found = _put(root / committed, _policy_toml(accounts=("210987654321",)))
    _put(root / ".apache-magpie-local" / personal, _policy_toml())
    assert read_policy.resolve(root / "missing.toml", root) == found.resolve()
    named = _put(tmp_path / "named.toml", _policy_toml())
    assert read_policy.resolve(named, root) == named


def test_no_policy_anywhere_runs_unfiltered_with_a_warning(tmp_path, monkeypatch, layout):
    root = _adopted_root(tmp_path)
    monkeypatch.chdir(root)
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    extra = ("--vetted-ops-policy", COMMITTED)
    summary, code, _ = _plan(tmp_path, config, extra=extra)
    assert code == cloud_audit.EXIT_READS_NEEDED
    assert any("no vetted-ops policy" in line and "not filtered" in line for line in summary["warnings"])
    planned = _planned_reads(tmp_path, config, extra)
    assert any(params.get("bucket") == LOG_BUCKET for _, params in planned)
    summary, code, _ = _evaluate(tmp_path, config, extra=extra)
    assert code == 0
    assert [line for line in summary["warnings"] if "no vetted-ops policy" in line]


# --- Follow-up 2: a start time in the future would ignore every round -------------


def test_not_before_in_the_future_is_refused(tmp_path):
    config = _config(tmp_path, aws=_aws(ACCOUNT))
    summary, code, _ = _plan(tmp_path, config, extra=("--not-before", _iso(3600)))
    assert code == 1 and "in the future" in summary["error"]
    summary, code, _ = _plan(tmp_path, config, extra=("--not-before", _iso(-5)))
    assert code == cloud_audit.EXIT_READS_NEEDED
