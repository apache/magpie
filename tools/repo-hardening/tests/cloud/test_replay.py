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

"""Replaying saved ``vetted-op-cloud batch`` rounds into the cloud adapters."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from repo_hardening.cloud import aws, azure, gcp
from repo_hardening.cloud.contract import UNKNOWN, Unknown
from repo_hardening.cloud.replay import NOT_READ, ReplayRunner, SavedReads

SCOPES = {"aws": "123456789012", "gcp": "acme-widget", "azure": "00000000-0000-0000-0000-000000000000"}


def _save(tmp_path: Path, name: str, provider: str, reads: list[dict[str, Any]], **overrides: Any) -> Path:
    document = {"version": 1, "provider": provider, "scope": SCOPES[provider], "reads": reads, **overrides}
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _ok(op: str, output: object, **params: str) -> dict[str, Any]:
    return {"op": op, "params": params, "ok": True, "output": output}


def _failed(op: str, exit: int, code: str | None, stderr: str, **params: str) -> dict[str, Any]:
    return {"op": op, "params": params, "ok": False, "exit": exit, "code": code, "stderr": stderr}


def _runner(tmp_path: Path, provider: str, *rounds: list[dict[str, Any]]) -> ReplayRunner:
    paths = [
        _save(tmp_path, f"cloud-{provider}-r{n}.json", provider, reads) for n, reads in enumerate(rounds, 1)
    ]
    return ReplayRunner(SavedReads.load(paths, provider, SCOPES[provider]), provider)


READS = {
    "aws": ("aws-iam-get-role", {"role": "publish"}, {"Role": {"RoleName": "publish"}}),
    "gcp": ("gcp-service-accounts-list", {}, [{"email": "ci@acme-widget.iam.gserviceaccount.com"}]),
    "azure": ("az-ad-app-credential-list", {"app_id": "app-1"}, {"appId": "app-1"}),
}


@pytest.mark.parametrize("provider", sorted(READS))
def test_replay_returns_saved_outputs(tmp_path: Path, provider: str) -> None:
    op, params, output = READS[provider]
    runner = _runner(tmp_path, provider, [_ok(op, output, **params)])
    if provider == "azure":
        assert runner.azure()(op, params, scope=SCOPES[provider]) == output
    else:
        assert runner(op, params) == output
    assert runner.missing == []


def test_later_rounds_win(tmp_path: Path) -> None:
    first = [
        _failed("aws-iam-get-role", 254, "Throttling", "An error occurred (Throttling)", role="publish"),
        _ok("aws-iam-list-roles", {"Roles": []}),
    ]
    second = [_ok("aws-iam-get-role", {"Role": {"RoleName": "publish"}}, role="publish")]
    runner = _runner(tmp_path, "aws", first, second)
    assert runner("aws-iam-get-role", {"role": "publish"}) == {"Role": {"RoleName": "publish"}}
    # A read only an earlier round holds is still replayed.
    assert runner("aws-iam-list-roles", {}) == {"Roles": []}


def test_saved_reads_refuse_another_provider_or_scope(tmp_path: Path) -> None:
    path = _save(tmp_path, "cloud-aws-r1.json", "aws", [])
    with pytest.raises(ValueError, match="provider"):
        SavedReads.load([path], "gcp", SCOPES["aws"])
    with pytest.raises(ValueError, match="scope"):
        SavedReads.load([path], "aws", "210987654321")
    wrong_version = _save(tmp_path, "cloud-aws-r2.json", "aws", [], version=2)
    with pytest.raises(ValueError, match="version"):
        SavedReads.load([wrong_version], "aws", SCOPES["aws"])


def test_a_missing_read_is_recorded_once(tmp_path: Path) -> None:
    runner = _runner(tmp_path, "aws", [])
    for _ in range(2):
        with pytest.raises(aws.NotRead) as raised:
            runner("aws-s3api-get-bucket-policy", {"bucket": "acme-audit-logs"})
        assert aws._error_code(raised.value) == "notread"
    with pytest.raises(aws.NotRead):
        runner("aws-iam-list-roles", {})
    assert runner.missing == [
        ("aws-s3api-get-bucket-policy", {"bucket": "acme-audit-logs"}),
        ("aws-iam-list-roles", {}),
    ]
    reason = aws.AwsAdapter(runner)._read("aws-iam-list-roles")
    assert reason == Unknown(f"{NOT_READ}: aws-iam-list-roles")


def test_a_missing_read_names_the_operation_on_every_provider(tmp_path: Path) -> None:
    gcp_runner = _runner(tmp_path, "gcp", [])
    adapter = gcp.GcpAdapter("acme-widget", gcp_runner)
    assert adapter._read("gcp-service-accounts-list") == Unknown(f"{NOT_READ}: gcp-service-accounts-list")
    with pytest.raises(gcp.GcpReadError) as gcp_raised:
        gcp_runner("gcp-service-accounts-list", {})
    assert gcp_raised.value.kind == "not_read"

    azure_runner = _runner(tmp_path, "azure", [])
    with pytest.raises(azure.AzureCommandError) as azure_raised:
        azure_runner.azure()("az-ad-app-credential-list", {"app_id": "app-1"}, scope=None)
    assert azure_raised.value.kind == "not_read"
    assert str(azure_raised.value) == f"{NOT_READ}: az-ad-app-credential-list"
    adapter_reason = azure.AzureAdapter(runner=azure_runner.azure())._call(
        "az-ad-app-credential-list", {"app_id": "app-1"}
    )
    assert adapter_reason == Unknown(f"{NOT_READ}: az-ad-app-credential-list")
    # The Azure callable shares the runner's list of missing reads.
    assert azure_runner.missing == [("az-ad-app-credential-list", {"app_id": "app-1"})]


# ---- failures replay as the live runner reports them --------------------------

GCP_FAILURES = [
    (3, "vetted-op-cloud: refused: caller 'repo-hardening-audit' is not permitted"),
    (2, "usage"),
    (4, "ERROR: (gcloud.iam.service-accounts.list) PERMISSION_DENIED: denied"),
    (4, "ERROR: HTTPError 403: caller does not have iam.serviceAccounts.list"),
    (4, "ERROR: NOT_FOUND: Requested entity was not found."),
    (4, "ERROR: the network is unreachable"),
    (4, ""),
    (1, "crashed"),
]


@pytest.mark.parametrize(("exit", "stderr"), GCP_FAILURES)
def test_replayed_failures_match_the_live_runner_gcp(exit: int, stderr: str) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, exit, "", stderr)

    with pytest.raises(gcp.GcpReadError) as live:
        gcp.VettedOpCloudRunner("acme-widget", run=run)("gcp-service-accounts-list", {})
    replayed = gcp.classify_failure(exit, None, stderr)
    assert (replayed.kind, str(replayed)) == (live.value.kind, str(live.value))


def test_replayed_gcp_failure_uses_the_saved_code_when_stderr_was_cut() -> None:
    assert gcp.classify_failure(4, "PERMISSION_DENIED", "ERROR: (gcloud.iam) [cut]").kind == "permission"
    assert gcp.classify_failure(4, "NOT_FOUND", "ERROR: (gcloud.iam) [cut]").kind == "not_found"


def test_replayed_unparsable_output_matches_the_live_runner_gcp(tmp_path: Path) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "not json", "")

    with pytest.raises(gcp.GcpReadError) as live:
        gcp.VettedOpCloudRunner("acme-widget", run=run)("gcp-service-accounts-list", {})
    runner = _runner(
        tmp_path,
        "gcp",
        [_failed("gcp-service-accounts-list", 0, None, "vetted-op-cloud: output is not JSON\n")],
    )
    with pytest.raises(gcp.GcpReadError) as replayed:
        runner("gcp-service-accounts-list", {})
    assert replayed.value.kind == live.value.kind == "unparsable"
    adapter = gcp.GcpAdapter("acme-widget", runner)
    assert adapter._read("gcp-service-accounts-list") == Unknown(
        "gcp-service-accounts-list output could not be parsed"
    )


AZURE_FAILURES = [
    (3, "vetted-op-cloud: refused: pick one with --scope"),
    (2, "usage error"),
    (4, "ERROR: Authorization_RequestDenied"),
    (4, "ERROR: (AuthorizationFailed) The client does not have authorization"),
    (4, "ERROR: (ResourceNotFound) The Resource was not found"),
    (4, "ERROR: network unreachable"),
    # Starts with "403": the live runner matches " 403" only after a space, so this stays failed.
    (4, "403 upstream refused"),
    (1, "crashed"),
]


@pytest.mark.parametrize(("exit", "stderr"), AZURE_FAILURES)
def test_replayed_failures_match_the_live_runner_azure(
    monkeypatch: pytest.MonkeyPatch, exit: int, stderr: str
) -> None:
    def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, exit, "", stderr)

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    with pytest.raises(azure.AzureCommandError) as live:
        azure.default_azure_runner("az-ad-app-credential-list", {"app_id": "app-1"})
    replayed = azure.classify_failure(exit, None, stderr)
    assert (replayed.kind, replayed.permission_denied, str(replayed)) == (
        live.value.kind,
        live.value.permission_denied,
        str(live.value),
    )


def test_replayed_azure_failure_uses_the_saved_code_when_stderr_was_cut() -> None:
    assert azure.classify_failure(4, "AuthorizationFailed", "ERROR: [cut]").kind == "permission"
    assert azure.classify_failure(4, "ResourceNotFound", "ERROR: [cut]").kind == "not_found"


def test_replayed_unparsable_output_matches_the_live_runner_azure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, "not-json", "")

    monkeypatch.setattr("repo_hardening.cloud.azure.subprocess.run", fake_run)
    with pytest.raises(azure.AzureCommandError) as live:
        azure.default_azure_runner("az-ad-app-credential-list", {"app_id": "app-1"})
    replayed = azure.classify_failure(0, None, "vetted-op-cloud: output is not JSON\n")
    assert replayed.kind == live.value.kind == "unparsable"


class _LiveAwsError(Exception):
    """What ``AwsAdapter._read`` expects a live AWS runner to raise: the provider's code on ``code``.

    This package has no live AWS runner (the runner is injected), so parity is
    checked against ``_read``'s expectations rather than a runner's output.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


AWS_FAILURES = [
    ("AccessDenied", "An error occurred (AccessDenied) when calling the GetRole operation: denied"),
    ("NoSuchEntity", "An error occurred (NoSuchEntity) when calling the GetRole operation: none"),
    ("NoSuchLifecycleConfiguration", "An error occurred (NoSuchLifecycleConfiguration) when calling"),
    ("NoSuchBucketPolicy", "An error occurred (NoSuchBucketPolicy) when calling the GetBucketPolicy"),
    ("Throttling", "An error occurred (Throttling) when calling the GetRole operation: slow down"),
]


@pytest.mark.parametrize(("code", "stderr"), AWS_FAILURES)
def test_replayed_failures_match_the_live_runner_aws(code: str, stderr: str) -> None:
    def live(_operation: str, _params: Any) -> object:
        raise _LiveAwsError(code, stderr)

    def replayed(_operation: str, _params: Any) -> object:
        raise aws.classify_failure(254, code, stderr)

    def cut(_operation: str, _params: Any) -> object:
        # Redaction may cut the text; the saved code still carries the classification.
        raise aws.classify_failure(254, code, "An error occurred ([cut]")

    expected = aws.AwsAdapter(live)._read("aws-iam-get-role", role="publish")
    assert aws.AwsAdapter(replayed)._read("aws-iam-get-role", role="publish") == expected
    assert aws.AwsAdapter(cut)._read("aws-iam-get-role", role="publish") == expected


def test_replayed_aws_failure_without_a_code_reads_the_stderr() -> None:
    def replayed(_operation: str, _params: Any) -> object:
        raise aws.classify_failure(254, None, "An error occurred (AccessDenied) when calling GetRole")

    assert aws.AwsAdapter(replayed)._read("aws-iam-get-role", role="publish") == UNKNOWN


def test_replayed_aws_refusal_and_unparsable_output_are_unknown(tmp_path: Path) -> None:
    runner = _runner(
        tmp_path,
        "aws",
        [
            _failed("aws-iam-list-roles", 0, None, "vetted-op-cloud: output is not JSON\n"),
            _failed("aws-iam-get-role", 3, None, "vetted-op-cloud: refused: bucket not listed\n", role="x"),
        ],
    )
    adapter = aws.AwsAdapter(runner)
    unparsable = adapter._read("aws-iam-list-roles")
    refused = adapter._read("aws-iam-get-role", role="x")
    assert isinstance(unparsable, Unknown) and "could not be parsed" in unparsable.reason
    assert isinstance(refused, Unknown) and "refused" in refused.reason


@pytest.mark.parametrize(
    "document",
    [
        "{not json",
        json.dumps({"version": 1, "provider": "aws", "scope": SCOPES["aws"], "reads": {}}),
        json.dumps(
            {
                "version": 1,
                "provider": "aws",
                "scope": SCOPES["aws"],
                "reads": [{"op": "aws-iam-get-role", "params": {"role": 7}, "ok": True, "output": {}}],
            }
        ),
        json.dumps(
            {
                "version": 1,
                "provider": "aws",
                "scope": SCOPES["aws"],
                "reads": [
                    {
                        "op": "aws-iam-list-roles",
                        "params": {},
                        "ok": False,
                        "exit": True,
                        "code": None,
                        "stderr": "",
                    }
                ],
            }
        ),
        json.dumps(
            {
                "version": 1,
                "provider": "aws",
                "scope": SCOPES["aws"],
                "reads": [{"op": "aws-iam-list-roles", "params": {}, "ok": False, "exit": 254, "code": None}],
            }
        ),
    ],
    ids=["not-json", "reads-not-a-list", "non-string-param", "bool-exit", "missing-stderr"],
)
def test_saved_reads_reject_a_malformed_round(tmp_path: Path, document: str) -> None:
    path = tmp_path / "cloud-aws-r1.json"
    path.write_text(document, encoding="utf-8")
    with pytest.raises(ValueError):
        SavedReads.load([path], "aws", SCOPES["aws"])


def test_azure_replay_refuses_another_scope(tmp_path: Path) -> None:
    op, params, output = READS["azure"]
    runner = _runner(tmp_path, "azure", [_ok(op, output, **params)]).azure()
    assert runner(op, params) == output
    assert runner(op, params, scope=SCOPES["azure"]) == output
    with pytest.raises(ValueError, match="scope"):
        runner(op, params, scope="11111111-1111-1111-1111-111111111111")


def test_azure_classification_without_a_code_reads_the_message_alone() -> None:
    # The live runner never prefixed a space: a message starting with "403" is not " 403".
    assert azure.classify_failure(4, None, "403 upstream refused").kind == "failed"
    # A saved code is read with the message.
    assert azure.classify_failure(4, "Forbidden", "403 upstream refused").kind == "permission"
