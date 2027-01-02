#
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
"""`vetted-op-cloud batch`: a checked plan of cloud reads, run in one call and saved to one file."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from test_cloud import ACCOUNT, APP, AWS_ACCESS_KEYS, FAKE_SECRET, OTHER_ACCOUNT, SUB, SUB2, _config
from vetted_ops import agent_identity, cloud, cloud_batch, cloud_cli, ops

CALLER = "repo-hardening-audit"
SAVE_NAME = f"cloud-aws-{ACCOUNT}-r1.json"


def _plan(
    tmp_path: Path, reads: list[dict[str, object]], provider: str = "aws", scope: str = ACCOUNT
) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"version": 1, "provider": provider, "scope": scope, "reads": reads}))
    return path


def _read(op: str, **params: str) -> dict[str, object]:
    return {"op": op, "params": params}


class Script:
    """A `subprocess.run` stand-in that answers each call with the next scripted result."""

    def __init__(self, results: list[tuple[int, bytes, bytes]]) -> None:
        self.results = list(results)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(argv)
        assert kwargs["shell"] is False
        code, out, err = self.results.pop(0) if self.results else (0, b"{}", b"")
        return subprocess.CompletedProcess(argv, code, out, err)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    """A workspace with its `saved/` directory marked for saves."""
    saved = tmp_path / ops.SAVED_DIR
    saved.mkdir(mode=0o700)
    (saved / ops.SAVE_MARKER).write_bytes(b"")
    return tmp_path


@pytest.fixture()
def sessions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand in for the session check; records the scope of each check."""
    seen: list[str] = []
    monkeypatch.setattr(cloud, "confirm_session", lambda scope, env, binary: seen.append(scope.scope_id))
    return seen


@pytest.fixture()
def script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sessions: list[str]):
    def install(
        *results: tuple[int, bytes, bytes], callers: dict[str, frozenset[str]] | None = None
    ) -> Script:
        rec = Script(list(results))
        monkeypatch.setattr(cloud.subprocess, "run", rec)
        monkeypatch.setattr(
            cloud, "resolve_cli", lambda name, path, cli=None, forbidden=(): f"/opt/cli/{name}"
        )
        monkeypatch.setattr(cloud, "account_home", lambda: tmp_path / "home")
        monkeypatch.setattr(cloud, "load", lambda **_: _config(tmp_path, callers=callers))
        return rec

    return install


def _batch(plan: Path, *extra: str) -> int:
    return cloud_cli.main(["--caller", CALLER, *extra, "batch", str(plan), "--save", SAVE_NAME])


def _saved(workspace: Path) -> dict[str, Any]:
    return json.loads((workspace / ops.SAVED_DIR / SAVE_NAME).read_text())


def test_identity_refusal_on_second_read_prevents_the_whole_batch(
    workspace: Path, script, sessions: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-access-keys", user="ci-user"), _read("aws-iam-list-roles")])
    seen = []

    def bind(event: str, operation: str) -> None:
        seen.append((event, operation))
        if operation == "aws-iam-list-roles":
            raise agent_identity.IdentityError

    monkeypatch.setattr(agent_identity, "bind", bind)
    assert _batch(plan) == cloud.EXIT_POLICY
    assert seen == [("dispatch", "aws-iam-list-access-keys"), ("dispatch", "aws-iam-list-roles")]
    assert not sessions and not rec.calls
    assert not (workspace / ops.SAVED_DIR / SAVE_NAME).exists()


def test_batch_runs_every_read_and_saves_one_file(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = script(
        (0, json.dumps(AWS_ACCESS_KEYS).encode(), b""),
        (0, json.dumps({"Roles": [{"RoleName": "ci-publish"}]}).encode(), b""),
    )
    plan = _plan(workspace, [_read("aws-iam-list-access-keys", user="ci-user"), _read("aws-iam-list-roles")])
    assert _batch(plan) == cloud.EXIT_OK
    assert len(rec.calls) == 2
    assert rec.calls[0][0] == "/opt/cli/aws"

    saved_files = sorted(p.name for p in (workspace / ops.SAVED_DIR).iterdir() if not p.name.startswith("."))
    assert saved_files == [SAVE_NAME]
    raw = (workspace / ops.SAVED_DIR / SAVE_NAME).read_text()
    assert "SecretAccessKey" not in raw
    assert FAKE_SECRET not in raw
    saved = _saved(workspace)
    assert saved["version"] == 1
    assert saved["provider"] == "aws"
    assert saved["scope"] == ACCOUNT
    first, second = saved["reads"]
    assert first["op"] == "aws-iam-list-access-keys"
    assert first["params"] == {"user": "ci-user"}
    assert first["ok"] is True
    assert first["output"]["AccessKeyMetadata"][0]["UserName"] == "ci-user"
    assert second == {
        "op": "aws-iam-list-roles",
        "params": {},
        "ok": True,
        "output": {"Roles": [{"RoleName": "ci-publish"}]},
    }

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[:2] == [
        {"op": "aws-iam-list-access-keys", "ok": True, "code": None},
        {"op": "aws-iam-list-roles", "ok": True, "code": None},
    ]
    assert lines[2] == {"saved": str(workspace / ops.SAVED_DIR / SAVE_NAME), "reads": 2, "failed": 0}
    out = json.dumps(lines)
    assert "AccessKeyMetadata" not in out
    assert "RoleName" not in out


_EXPIRED = (
    b"An error occurred (ExpiredToken) when calling the ListRoles operation: "
    b"The security token included in the request is expired"
)


def test_batch_with_an_expired_session_prints_the_login_hint(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    script((254, b"", _EXPIRED), (0, json.dumps({"Roles": []}).encode(), b""))
    plan = _plan(workspace, [_read("aws-iam-list-roles"), _read("aws-iam-get-role", role="ci")])
    assert _batch(plan) == cloud.EXIT_OK
    err = capsys.readouterr().err
    assert "1 of 2 reads failed" in err
    assert "log in again in your own terminal" in err
    assert "aws sso login --profile" in err


def test_batch_with_an_other_failure_prints_no_login_hint(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    script((254, b"", b"An error occurred (AccessDenied) when calling the GetRole operation: denied"))
    plan = _plan(workspace, [_read("aws-iam-get-role", role="ci")])
    assert _batch(plan) == cloud.EXIT_OK
    err = capsys.readouterr().err
    assert "1 of 1 reads failed" in err
    assert "log in" not in err


@pytest.mark.parametrize(
    ("provider", "code", "stderr", "expired"),
    [
        ("aws", "ExpiredTokenException", "", True),
        ("aws", None, "Error when retrieving token from sso: Token has expired and refresh failed", True),
        ("aws", "AccessDenied", "An error occurred (AccessDenied)", False),
        ("gcp", "UNAUTHENTICATED", "", True),
        ("gcp", None, "Reauthentication failed. Please run:\n  $ gcloud auth login", True),
        ("gcp", "PERMISSION_DENIED", "ERROR: (gcloud.x) PERMISSION_DENIED: denied", False),
        ("azure", None, "AADSTS700082: The refresh token has expired due to inactivity.", True),
        ("azure", None, "ERROR: Please run 'az login' to setup account.", True),
        ("azure", "AuthorizationFailed", "ERROR: (AuthorizationFailed) no access", False),
    ],
)
def test_session_expired_reads_the_provider_code_and_text(
    provider: str, code: str | None, stderr: str, expired: bool
) -> None:
    assert cloud_batch.session_expired(provider, code, stderr) is expired


@pytest.mark.parametrize(
    ("read", "callers"),
    [
        (_read("aws-iam-delete-role", role="ci"), None),
        (_read("aws-iam-get-role", role="ci"), {CALLER: frozenset({"aws-iam-list-roles"})}),
        (_read("aws-s3api-get-bucket-versioning", bucket="not-listed-bucket"), None),
        (_read("aws-iam-get-policy", policy_arn=f"arn:aws:iam::{OTHER_ACCOUNT}:policy/ci/publish"), None),
        (_read("aws-iam-get-role", role="-x"), None),
        (_read("aws-iam-get-role", role="ci", profile="admin"), None),
    ],
    ids=["unknown-op", "ungranted-op", "unlisted-bucket", "other-account-arn", "flag-value", "extra-param"],
)
def test_batch_refuses_an_entry_a_single_call_would_refuse(
    workspace: Path,
    script,
    capsys: pytest.CaptureFixture[str],
    read: dict[str, object],
    callers: dict[str, frozenset[str]] | None,
) -> None:
    rec = script(callers=callers)
    plan = _plan(workspace, [read])
    assert _batch(plan) == cloud.EXIT_POLICY
    assert "entry 1" in capsys.readouterr().err
    assert rec.calls == []
    assert not (workspace / ops.SAVED_DIR / SAVE_NAME).exists()


def test_batch_refuses_a_bad_entry_after_good_ones(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles"), _read("aws-iam-get-role", role="-x")])
    assert _batch(plan) == cloud.EXIT_POLICY
    assert "entry 2" in capsys.readouterr().err
    assert rec.calls == []


def test_batch_refuses_a_mixed_plan(workspace: Path, script, capsys: pytest.CaptureFixture[str]) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles"), _read("az-role-assignment-list", assignee=APP)])
    assert _batch(plan) == cloud.EXIT_POLICY
    assert "entry 2" in capsys.readouterr().err
    assert rec.calls == []


def test_batch_refuses_a_plan_for_another_scope(
    workspace: Path, script, sessions: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")], scope=OTHER_ACCOUNT)
    assert _batch(plan) == cloud.EXIT_POLICY
    assert "scope" in capsys.readouterr().err
    assert rec.calls == []
    assert sessions == []
    assert not (workspace / ops.SAVED_DIR / SAVE_NAME).exists()


def test_batch_refuses_a_plan_for_a_scope_other_than_the_scope_option(
    workspace: Path, script, sessions: list[str]
) -> None:
    rec = script()
    plan = _plan(workspace, [_read("az-role-assignment-list", assignee=APP)], provider="azure", scope=SUB)
    code = cloud_cli.main(["--caller", CALLER, "--scope", SUB2, "batch", str(plan), "--save", SAVE_NAME])
    assert code == cloud.EXIT_POLICY
    assert rec.calls == []
    assert sessions == []


def test_batch_refuses_a_plan_without_a_scope(workspace: Path, script, sessions: list[str]) -> None:
    rec = script()
    plan = workspace / "plan.json"
    plan.write_text(json.dumps({"version": 1, "provider": "aws", "reads": [_read("aws-iam-list-roles")]}))
    assert _batch(plan) == cloud.EXIT_POLICY
    assert rec.calls == []
    assert sessions == []


def test_batch_refuses_more_than_max_reads(workspace: Path, script) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")] * (cloud_batch.MAX_READS + 1))
    assert _batch(plan) == cloud.EXIT_POLICY
    assert rec.calls == []


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        json.dumps([]),
        json.dumps(
            {"scope": ACCOUNT, "version": 2, "provider": "aws", "reads": [_read("aws-iam-list-roles")]}
        ),
        json.dumps(
            {"scope": ACCOUNT, "version": 1, "provider": "nimbus", "reads": [_read("aws-iam-list-roles")]}
        ),
        json.dumps({"scope": ACCOUNT, "version": 1, "provider": "aws", "reads": []}),
        json.dumps(
            {"scope": ACCOUNT, "version": 1, "provider": "aws", "reads": [{"op": "aws-iam-list-roles"}]}
        ),
        json.dumps(
            {
                "scope": ACCOUNT,
                "version": 1,
                "provider": "aws",
                "reads": [{"op": "aws-iam-get-role", "params": {"role": 1}}],
            }
        ),
        json.dumps(
            {
                "scope": "not json; nimbus",
                "version": 1,
                "provider": "aws",
                "reads": [_read("aws-iam-list-roles")],
            }
        ),
        json.dumps({"scope": ACCOUNT, "version": 1, "provider": "aws", "reads": [], "extra": True}),
    ],
)
def test_batch_refuses_a_malformed_plan_without_quoting_it(
    workspace: Path, script, capsys: pytest.CaptureFixture[str], body: str
) -> None:
    rec = script()
    plan = workspace / "plan.json"
    plan.write_text(body)
    assert _batch(plan) == cloud.EXIT_POLICY
    assert rec.calls == []
    err = capsys.readouterr().err
    assert "nimbus" not in err
    assert "not json" not in err


def test_batch_keeps_going_after_a_failed_read(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = script(
        (254, b"", b"An error occurred (AccessDenied) when calling the ListRoles operation\n"),
        (0, json.dumps({"Role": {"RoleName": "ci"}}).encode(), b""),
    )
    plan = _plan(workspace, [_read("aws-iam-list-roles"), _read("aws-iam-get-role", role="ci")])
    assert _batch(plan) == cloud.EXIT_OK
    assert len(rec.calls) == 2
    first, second = _saved(workspace)["reads"]
    assert first["ok"] is False
    assert first["exit"] == 254
    assert first["code"] == "AccessDenied"
    assert "AccessDenied" in first["stderr"]
    assert "output" not in first
    assert second["ok"] is True
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == {"op": "aws-iam-list-roles", "ok": False, "code": "AccessDenied"}
    assert lines[-1]["failed"] == 1
    assert lines[-1]["reads"] == 2


def test_batch_saves_a_non_json_output_as_a_failure(workspace: Path, script) -> None:
    script((0, b"aws_secret_access_key = abc", b""))
    plan = _plan(workspace, [_read("aws-iam-list-roles")])
    assert _batch(plan) == cloud.EXIT_OK
    raw = (workspace / ops.SAVED_DIR / SAVE_NAME).read_text()
    assert "abc" not in raw
    (entry,) = _saved(workspace)["reads"]
    assert entry["ok"] is False
    assert entry["exit"] == 0
    assert entry["code"] is None


def test_batch_saves_the_provider_error_code_before_redaction(workspace: Path, script) -> None:
    padding = b"".join(b"warning: line %d\n" % i for i in range(cloud.STDERR_MAX_LINES + 5))
    stderr = (
        padding
        + b"An error occurred (NoSuchBucketPolicy) when calling the GetBucketPolicy operation: "
        + b"The bucket policy does not exist\n"
    )
    assert "NoSuchBucketPolicy" not in cloud.redact_stderr(stderr)
    script((254, b"", stderr))
    plan = _plan(workspace, [_read("aws-s3api-get-bucket-versioning", bucket="example-docs-live")])
    assert _batch(plan) == cloud.EXIT_OK
    (entry,) = _saved(workspace)["reads"]
    assert entry["code"] == "NoSuchBucketPolicy"
    assert entry["stderr"] == cloud.redact_stderr(stderr)


def test_batch_confirms_the_session_once(workspace: Path, script, sessions: list[str]) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")] * 3)
    assert _batch(plan) == cloud.EXIT_OK
    assert sessions == [ACCOUNT]
    assert len(rec.calls) == 3


def test_batch_save_needs_the_marked_saved_dir(workspace: Path, script, sessions: list[str]) -> None:
    (workspace / ops.SAVED_DIR / ops.SAVE_MARKER).unlink()
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")])
    assert _batch(plan) == cloud.EXIT_POLICY
    assert rec.calls == []
    assert sessions == []


def test_batch_refuses_a_bad_save_name_before_running(workspace: Path, script) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")])
    code = cloud_cli.main(["--caller", CALLER, "batch", str(plan), "--save", "../escape.json"])
    assert code == cloud.EXIT_POLICY
    assert rec.calls == []


@pytest.mark.parametrize(
    "argv",
    [
        ["--caller", CALLER, "batch", "PLAN"],
        ["--caller", CALLER, "batch", "--save", SAVE_NAME],
        ["--caller", CALLER, "batch", "PLAN", "extra", "--save", SAVE_NAME],
        ["--caller", CALLER, "--dry-run", "batch", "PLAN", "--save", SAVE_NAME],
        ["--caller", CALLER, "aws-iam-list-roles", "--save", SAVE_NAME],
        ["batch", "PLAN", "--save", SAVE_NAME],
    ],
)
def test_batch_usage_errors_run_nothing(workspace: Path, script, argv: list[str]) -> None:
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")])
    argv = [str(plan) if a == "PLAN" else a for a in argv]
    assert cloud_cli.main(argv) == cloud.EXIT_USAGE
    assert rec.calls == []


def test_batch_runs_under_the_scope_option(
    workspace: Path, script, sessions: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = script()
    confirmed: list[str] = []
    monkeypatch.setattr(
        cloud, "confirm_azure_scope", lambda scope, env, binary: confirmed.append(scope.scope_id)
    )
    plan = _plan(workspace, [_read("az-role-assignment-list", assignee=APP)], provider="azure", scope=SUB2)
    code = cloud_cli.main(["--caller", CALLER, "--scope", SUB2, "batch", str(plan), "--save", SAVE_NAME])
    assert code == cloud.EXIT_OK
    (argv,) = rec.calls
    assert argv[argv.index("--subscription") + 1] == SUB2
    assert sessions == confirmed == [SUB2]
    assert _saved(workspace)["scope"] == SUB2


@pytest.mark.parametrize(
    ("provider", "stderr", "code"),
    [
        (
            "aws",
            "An error occurred (NoSuchLifecycleConfiguration) when calling",
            "NoSuchLifecycleConfiguration",
        ),
        (
            "gcp",
            "ERROR: (gcloud.iam.service-accounts.list) PERMISSION_DENIED: Permission denied",
            "PERMISSION_DENIED",
        ),
        (
            "gcp",
            "ERROR: (gcloud.storage.buckets.describe) HTTPError 404: not found\n  status: NOT_FOUND",
            "NOT_FOUND",
        ),
        ("gcp", "ERROR: something\n  reason: IAM_PERMISSION_DENIED\n", "IAM_PERMISSION_DENIED"),
        (
            "azure",
            "ERROR: (AuthorizationFailed) The client does not have authorization",
            "AuthorizationFailed",
        ),
        ("gcp", "ERROR: something failed; the status: NOT_FOUND was not a line start", None),
        ("gcp", "ERROR: something\n  status: AKIA" + "ABCDEFGHIJKLMNOP\n", None),
        ("gcp", "ERROR: something\n  reason: abc123def456ghi789jkl012mno\n", None),
        ("aws", "Could not connect to the endpoint URL", None),
        ("azure", "ERROR: something went wrong", None),
    ],
)
def test_error_code(provider: str, stderr: str, code: str | None) -> None:
    assert cloud_batch.error_code(provider, stderr) == code


def test_batch_never_saves_or_prints_a_code_that_looks_like_a_key(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_cloud import PROJECT

    key_id = "AKIA" + "ABCDEFGHIJKLMNOP"
    script((1, b"", f"ERROR: (gcloud.iam.service-accounts.list) failed\n  status: {key_id}\n".encode()))
    plan = _plan(workspace, [_read("gcp-service-accounts-list")], provider="gcp", scope=PROJECT)
    assert _batch(plan) == cloud.EXIT_OK
    (entry,) = _saved(workspace)["reads"]
    assert entry["code"] is None
    raw = (workspace / ops.SAVED_DIR / SAVE_NAME).read_text()
    assert key_id not in raw
    out = capsys.readouterr().out
    assert key_id not in out
    assert json.loads(out.splitlines()[0]) == {"op": "gcp-service-accounts-list", "ok": False, "code": None}


def test_batch_without_a_runner_is_a_usage_error(
    workspace: Path, script, capsys: pytest.CaptureFixture[str]
) -> None:
    # `cloud.main` alone has no batch runner: nothing runs, and it says so.
    rec = script()
    plan = _plan(workspace, [_read("aws-iam-list-roles")])
    code = cloud.main(["--caller", CALLER, "batch", str(plan), "--save", SAVE_NAME])
    assert rec.calls == []
    assert code == cloud.EXIT_USAGE
    assert "batch is not available here" in capsys.readouterr().err


def test_cloud_does_not_import_cloud_batch() -> None:
    import ast

    source = Path(cloud.__file__).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            assert "cloud_batch" not in (node.module or "")
            assert all(alias.name != "cloud_batch" for alias in node.names)
        elif isinstance(node, ast.Import):
            assert all("cloud_batch" not in alias.name for alias in node.names)
