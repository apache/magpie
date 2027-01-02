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
"""`vetted-op-cloud`: closed read catalogue, named parameters, scope from policy, filtered output."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import agent_identity, cloud
from vetted_ops.config import Config, ConfigError

# Placeholder credential values, assembled at run time so that no literal in this file
# has the shape of a real key.
FAKE_KEY_ID = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_SESSION_KEY_ID = "ASIA" + "ABCDEFGHIJKLMNOP"
FAKE_SECRET = "wJalrXUtnFEMI/" + "K7MDENG/" + "bPxRfiCY" + "EXAMPLEKEY"

ACCOUNT = "123456789012"
OTHER_ACCOUNT = "210987654321"
PROJECT = "example-project"
SA = "magpie-audit@example-project.iam.gserviceaccount.com"
TENANT = "11111111-1111-1111-1111-111111111111"
SUB = "22222222-2222-2222-2222-222222222222"
SUB2 = "33333333-3333-3333-3333-333333333333"
APP = "44444444-4444-4444-4444-444444444444"

KEY_VAULT = f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.KeyVault/vaults/ci-vault"

CLOUD_TABLE = {
    "aws": {"accounts": {ACCOUNT: "magpie-audit"}, "buckets": ["example-docs-live"]},
    "gcp": {"projects": [PROJECT], "impersonate": SA, "buckets": ["example-docs-live"]},
    "azure": {
        "tenant": TENANT,
        "subscriptions": [SUB, SUB2],
        "storage_accounts": ["exampledocs"],
        "key_vaults": [KEY_VAULT, KEY_VAULT.replace(SUB, SUB2)],
    },
}

#: One valid value per parameter, used to build every operation.
SAMPLE = {
    "role": "ci-publish",
    "user": "ci-user",
    "policy": "inline-publish",
    "access_key_id": FAKE_KEY_ID,
    "policy_arn": f"arn:aws:iam::{ACCOUNT}:policy/ci/publish",
    "version": "v3",
    "oidc_provider_arn": f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com",
    "bucket": "example-docs-live",
    "pool": "github-pool",
    "provider": "github-provider",
    "service_account": SA,
    "gcs_bucket": "example-docs-live",
    "resource_group": "rg-ci",
    "identity": "ci-identity",
    "app_id": APP,
    "assignee": APP,
    "client_id": APP,
    "storage_account": "exampledocs",
    "trail": "org-audit-trail",
    "container": "insights-activity-logs",
    "resource": KEY_VAULT,
}

ALL_OPS = sorted(cloud.OPS)


def _policy() -> dict[str, dict[str, object]]:
    return cloud.cloud_policy(CLOUD_TABLE)


def _scope(op: cloud.CloudOp) -> cloud.Scope:
    requested = SUB if op.provider == "azure" else None
    return cloud.select_scope(_policy(), op.provider, requested)


def _config(
    tmp_path: Path, *, callers: dict[str, frozenset[str]] | None = None, table: object = None
) -> Config:
    return Config(
        tracker_repo=None,
        upstream_repo="example/repo",
        workspace=tmp_path,
        values={},
        endpoints={},
        callers=callers if callers is not None else {"repo-hardening-audit": frozenset(cloud.OPS)},
        cloud=CLOUD_TABLE if table is None else table,
        approved=True,
    )


@pytest.fixture(autouse=True)
def no_session_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests cover the call itself; `test_cloud_session.py` covers the session checks."""
    monkeypatch.setattr(cloud, "SESSION_CHECKS", {})


@pytest.fixture()
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Stand in for the discovered, approved policy; records each `approved_only` asked for."""
    asked: list[bool] = []

    def fake_load(*, approved_only: bool = False) -> Config:
        asked.append(approved_only)
        return _config(tmp_path)

    monkeypatch.setattr(cloud, "load", fake_load)
    return asked


def _account(subscription: str = SUB, tenant: str = TENANT) -> dict[str, object]:
    """A recorded `az account show` answer."""
    return {"id": subscription, "tenantId": tenant, "name": "ci", "user": {"name": "me@example.org"}}


class Recorder:
    """A `subprocess.run` stand-in that returns one recorded CLI output.

    `az account show` gets its own recorded answers: ``active`` without
    ``--subscription``, ``selected`` with it (default: the subscription asked
    for, in the policy's tenant).
    """

    def __init__(
        self,
        stdout: object = "",
        returncode: int = 0,
        stderr: bytes = b"",
        active: object = None,
        selected: object = None,
        account_rc: int = 0,
    ) -> None:
        self.stdout = stdout if isinstance(stdout, bytes) else json.dumps(stdout).encode()
        self.returncode = returncode
        self.stderr = stderr
        self.active = _account() if active is None else active
        self.selected = selected
        self.account_rc = account_rc
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        if argv[1:5] == list(cloud.AZ_ACCOUNT_SHOW):
            if "--subscription" in argv:
                asked = argv[argv.index("--subscription") + 1]
                answer = _account(asked) if self.selected is None else self.selected
            else:
                answer = self.active
            return subprocess.CompletedProcess(argv, self.account_rc, json.dumps(answer).encode(), b"")
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, self.stderr)

    def main_calls(self) -> list[tuple[list[str], dict[str, object]]]:
        return [c for c in self.calls if c[0][1:5] != list(cloud.AZ_ACCOUNT_SHOW)]


@pytest.fixture()
def recorder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def install(stdout: object = "", returncode: int = 0, stderr: bytes = b"", **accounts: Any) -> Recorder:
        rec = Recorder(stdout, returncode, stderr, **accounts)
        monkeypatch.setattr(cloud.subprocess, "run", rec)
        monkeypatch.setattr(
            cloud, "resolve_cli", lambda name, path, cli=None, forbidden=(): f"/opt/cli/{name}"
        )
        monkeypatch.setattr(cloud, "account_home", lambda: tmp_path / "home")
        return rec

    return install


# --------------------------------------------------------------------------- #
# The catalogue
# --------------------------------------------------------------------------- #


def test_the_azure_account_read_is_not_a_write() -> None:
    words = [w for token in cloud.AZ_ACCOUNT_SHOW if not token.startswith("-") for w in token.split("-")]
    assert words == ["account", "show", "json"]
    assert not set(words) & cloud.WRITE_VERBS


@pytest.mark.parametrize("name", ALL_OPS)
def test_no_write_verb_in_any_template(name: str) -> None:
    words = cloud.command_words(cloud.OPS[name])
    assert words, name
    assert not set(words) & cloud.WRITE_VERBS, (name, words)


def test_write_verb_scan_catches_a_write_template() -> None:
    bad = cloud.CloudOp("x", "aws", "x", ("aws", "iam", "update-assume-role-policy", "--role-name", "{role}"))
    assert set(cloud.command_words(bad)) & cloud.WRITE_VERBS == {"update"}


def test_the_catalogue_covers_every_provider() -> None:
    assert {op.provider for op in cloud.OPS.values()} == set(cloud.PROVIDERS)


@pytest.mark.parametrize("name", ALL_OPS)
def test_every_template_builds_with_json_output(name: str) -> None:
    op = cloud.OPS[name]
    assert op.command[0] == cloud.BINARIES[op.provider]
    assert all(p in cloud.PARAMS for p in op.params)
    params = {p: SAMPLE[p] for p in op.params}
    argv = cloud.build_argv(op, params, _scope(op))
    assert tuple(argv[-len(cloud.JSON_FLAGS[op.provider]) :]) == cloud.JSON_FLAGS[op.provider]
    assert not any("{" in token for token in argv), argv
    for value in params.values():
        assert any(value in token for token in argv)


@pytest.mark.parametrize("name", ALL_OPS)
def test_every_placeholder_is_a_parameter_or_a_scope_value(name: str) -> None:
    op = cloud.OPS[name]
    scope_keys = set(_scope(op).values)
    for token in op.command:
        for at, key in re.findall(r"\{(@?)([a-z_]+)\}", token):
            assert key in (scope_keys if at else set(op.params)), (name, token)


def test_scope_comes_from_policy() -> None:
    aws = cloud.build_argv(cloud.OPS["aws-iam-list-roles"], {}, _scope(cloud.OPS["aws-iam-list-roles"]))
    assert aws == [
        "aws",
        "--profile",
        "magpie-audit",
        "--region",
        "us-east-1",
        "iam",
        "list-roles",
        "--output",
        "json",
    ]
    op = cloud.OPS["gcp-project-get-iam-policy"]
    assert cloud.build_argv(op, {}, _scope(op)) == [
        "gcloud",
        "projects",
        "get-iam-policy",
        PROJECT,
        f"--impersonate-service-account={SA}",
        "--format=json",
    ]


def test_unknown_operation_is_refused() -> None:
    with pytest.raises(cloud.CloudError, match="unknown operation"):
        cloud.resolve("aws-iam-delete-role")


# --------------------------------------------------------------------------- #
# Parameters
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "value",
    [
        "-x",
        "--profile=other",
        "a..b",
        "../etc",
        "a;b",
        "$(id)",
        "`id`",
        "a b",
        "a\nb",
        "a|b",
        "a&b",
        "a>b",
        "a\x00b",
        "a/b",
        "",
    ],
)
def test_hostile_parameter_is_refused(value: str) -> None:
    with pytest.raises(cloud.CloudError):
        cloud.validate_param("role", value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("access_key_id", "AKIA123"),
        ("bucket", "Example_Bucket"),
        ("app_id", "not-a-guid"),
        ("service_account", "someone@example.com"),
        ("policy_arn", "arn:aws:iam::123456789012:role/ci"),
        ("pool", "a"),
        ("storage_account", "Has-Dashes"),
        ("gcs_bucket", "gs://bucket"),
    ],
)
def test_malformed_parameter_is_refused(name: str, value: str) -> None:
    with pytest.raises(cloud.CloudError, match=r"not a valid value|not allowed|may not"):
        cloud.validate_param(name, value)


def test_parameters_are_named_and_complete() -> None:
    op = cloud.OPS["aws-iam-get-role-policy"]
    assert cloud.parse_params(op, ["role=ci", "policy=p"]) == {"role": "ci", "policy": "p"}
    with pytest.raises(cloud.CloudError, match="named"):
        cloud.parse_params(op, ["ci", "p"])
    with pytest.raises(cloud.CloudError, match="needs policy"):
        cloud.parse_params(op, ["role=ci"])
    with pytest.raises(cloud.CloudError, match="more than once"):
        cloud.parse_params(op, ["role=ci", "role=other", "policy=p"])


@pytest.mark.parametrize("name", ["profile", "region", "project", "subscription", "tenant", "account"])
def test_scope_cannot_be_passed_as_a_parameter(name: str) -> None:
    with pytest.raises(cloud.CloudError, match="takes"):
        cloud.parse_params(cloud.OPS["aws-iam-get-role"], ["role=ci", f"{name}=x"])


def test_arn_of_another_account_is_refused() -> None:
    op = cloud.OPS["aws-iam-get-policy"]
    with pytest.raises(cloud.CloudError, match="names account"):
        cloud.build_argv(op, {"policy_arn": f"arn:aws:iam::{OTHER_ACCOUNT}:policy/p"}, _scope(op))
    managed = {"policy_arn": "arn:aws:iam::aws:policy/ReadOnlyAccess"}
    assert "arn:aws:iam::aws:policy/ReadOnlyAccess" in cloud.build_argv(op, managed, _scope(op))


# --------------------------------------------------------------------------- #
# Policy
# --------------------------------------------------------------------------- #


def test_scope_selection() -> None:
    policy = _policy()
    assert cloud.select_scope(policy, "aws", None).values["profile"] == "magpie-audit"
    with pytest.raises(cloud.CloudError, match="several"):
        cloud.select_scope(policy, "azure", None)
    assert cloud.select_scope(policy, "azure", SUB2).values["subscription"] == SUB2
    with pytest.raises(cloud.CloudError, match="not listed"):
        cloud.select_scope(policy, "azure", "55555555-5555-5555-5555-555555555555")
    with pytest.raises(cloud.CloudError, match="does not configure"):
        cloud.select_scope(cloud.cloud_policy({"aws": CLOUD_TABLE["aws"]}), "gcp", None)


@pytest.mark.parametrize(
    "table",
    [
        {"oracle": {}},
        {"aws": {"accounts": {"12345": "p"}}},
        {"aws": {"accounts": {ACCOUNT: "--profile"}}},
        {"aws": {"accounts": {}}},
        {"aws": {"accounts": {ACCOUNT: "p"}, "access_key": "x"}},
        {"aws": {"accounts": {ACCOUNT: "p"}, "region": "us-east-1; id"}},
        {"gcp": {"projects": [PROJECT]}},
        {"gcp": {"projects": ["-x"], "impersonate": SA}},
        {"azure": {"tenant": "x", "subscriptions": [SUB]}},
        {"azure": {"tenant": TENANT, "subscriptions": []}},
        "not a table",
    ],
)
def test_malformed_cloud_policy_is_refused(table: object) -> None:
    with pytest.raises(ConfigError):
        cloud.cloud_policy(table)


def test_no_cloud_table_configures_nothing() -> None:
    assert cloud.cloud_policy(None) == {}


# --------------------------------------------------------------------------- #
# Output filtering, on recorded CLI output
# --------------------------------------------------------------------------- #

AWS_ACCESS_KEYS = {
    "AccessKeyMetadata": [
        {
            "UserName": "ci-user",
            "AccessKeyId": FAKE_KEY_ID,
            "Status": "Active",
            "CreateDate": "2024-01-02T03:04:05+00:00",
            "SecretAccessKey": FAKE_SECRET,
        }
    ],
    "IsTruncated": False,
}

GCP_KEYS = [
    {
        "name": f"projects/{PROJECT}/serviceAccounts/{SA}/keys/0123abcd",
        "keyAlgorithm": "KEY_ALG_RSA_2048",
        "keyOrigin": "GOOGLE_PROVIDED",
        "keyType": "USER_MANAGED",
        "validAfterTime": "2024-01-02T03:04:05Z",
        "validBeforeTime": "9999-12-31T23:59:59Z",
        "privateKeyData": "ewogICJ0eXBlIjogInNlcnZpY2VfYWNjb3VudCIK",
        "publicKeyData": "LS0tLS1CRUdJTi",
    }
]

AZ_PASSWORDS = [
    {
        "customKeyIdentifier": None,
        "displayName": "ci",
        "endDateTime": "2026-01-02T03:04:05Z",
        "hint": "abc",
        "keyId": "55555555-5555-5555-5555-555555555555",
        "secretText": "abc~not-a-real-value",
        "startDateTime": "2025-01-02T03:04:05Z",
    }
]

AWS_ROLE = {
    "Role": {
        "RoleName": "ci-publish",
        "Arn": f"arn:aws:iam::{ACCOUNT}:role/ci-publish",
        "MaxSessionDuration": 3600,
        "AssumeRolePolicyDocument": {
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": "sts:AssumeRoleWithWebIdentity",
                    "Condition": {
                        "StringEquals": {
                            "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                            "token.actions.githubusercontent.com:sub": "repo:example/repo:environment:docs",
                        }
                    },
                }
            ]
        },
        "RoleLastUsed": {"LastUsedDate": "2025-05-06T07:08:09+00:00", "Region": "us-east-1"},
    }
}


def _filtered(name: str, recorded: object) -> Any:
    return json.loads(cloud.filter_output(cloud.OPS[name], json.dumps(recorded).encode()))


def test_access_keys_keep_id_status_and_dates_only() -> None:
    out = _filtered("aws-iam-list-access-keys", AWS_ACCESS_KEYS)
    assert out == {
        "AccessKeyMetadata": [
            {
                "UserName": "ci-user",
                "AccessKeyId": FAKE_KEY_ID,
                "Status": "Active",
                "CreateDate": "2024-01-02T03:04:05+00:00",
            }
        ],
        "IsTruncated": False,
    }


def test_service_account_keys_drop_key_material() -> None:
    (key,) = _filtered("gcp-service-account-keys-list", GCP_KEYS)
    assert "privateKeyData" not in key
    assert "publicKeyData" not in key
    assert key["validAfterTime"] == "2024-01-02T03:04:05Z"
    assert key["name"].endswith("/keys/0123abcd")


@pytest.mark.parametrize("name", ["az-ad-app-credential-list", "az-ad-app-certificate-list"])
def test_app_credentials_drop_secret_text_and_hint(name: str) -> None:
    (cred,) = _filtered(name, AZ_PASSWORDS)
    assert cred == {
        "displayName": "ci",
        "endDateTime": "2026-01-02T03:04:05Z",
        "keyId": "55555555-5555-5555-5555-555555555555",
        "startDateTime": "2025-01-02T03:04:05Z",
    }


def test_read_without_credentials_passes_through() -> None:
    assert _filtered("aws-iam-get-role", AWS_ROLE) == AWS_ROLE


def test_credential_fields_are_stripped_from_any_operation() -> None:
    recorded = {
        "Credentials": {"AccessKeyId": FAKE_SESSION_KEY_ID, "SessionToken": "x", "SecretAccessKey": "y"},
        "nested": [{"client_secret": "z", "password": "p", "accessToken": "t", "Name": "kept"}],
        "keyCredentials": [{"keyId": "k", "key": "MIIB", "value": "v", "endDateTime": "2026"}],
    }
    assert _filtered("aws-iam-list-roles", recorded) == {
        "Credentials": {"AccessKeyId": FAKE_SESSION_KEY_ID},
        "nested": [{"Name": "kept"}],
        "keyCredentials": [{"keyId": "k", "endDateTime": "2026"}],
    }


def test_non_json_output_is_not_shown() -> None:
    with pytest.raises(cloud.CloudError, match="did not print JSON"):
        cloud.filter_output(cloud.OPS["aws-iam-list-roles"], b"SecretAccessKey = abc")


def test_empty_output_prints_nothing() -> None:
    assert cloud.filter_output(cloud.OPS["aws-s3api-get-bucket-versioning"], b"\n") == ""


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

CALLER_ENV = {
    "PATH": "/usr/bin:.:bin:/nonexistent/cli",
    "HOME": "/tmp/elsewhere",
    "AWS_ACCESS_KEY_ID": FAKE_KEY_ID,
    "AWS_SECRET_ACCESS_KEY": "x",
    "AWS_PROFILE": "admin",
    "AWS_CONFIG_FILE": "/tmp/other",
    "GOOGLE_APPLICATION_CREDENTIALS": "/tmp/key.json",
    "CLOUDSDK_CONFIG": "/tmp/gcloud",
    "AZURE_CLIENT_SECRET": "x",
    "AZURE_CONFIG_DIR": "/tmp/azure",
    "HTTPS_PROXY": "http://127.0.0.1:3128",
}


@pytest.mark.parametrize(
    ("provider", "variables"),
    [
        ("aws", {"AWS_CONFIG_FILE": "aws/config", "AWS_SHARED_CREDENTIALS_FILE": "aws/credentials"}),
        ("gcp", {"CLOUDSDK_CONFIG": "gcloud"}),
        ("azure", {"AZURE_CONFIG_DIR": "azure"}),
    ],
)
def test_environment_is_minimal_and_points_at_the_dedicated_folder(
    provider: str, variables: dict[str, str], tmp_path: Path
) -> None:
    env = cloud.cloud_env(provider, CALLER_ENV, home=tmp_path)
    base = tmp_path / ".config" / "apache-magpie" / "cloud"
    for key, relative in variables.items():
        assert env[key] == str(base / relative)
    assert env["HOME"] == str(tmp_path)
    assert env["PATH"] == os.path.realpath("/usr/bin")
    assert "HTTPS_PROXY" not in env
    for absent in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_PROFILE",
        "GOOGLE_APPLICATION_CREDENTIALS",
    ):
        assert absent not in env
    assert "AZURE_CLIENT_SECRET" not in env
    allowed = {"HOME", "PATH", "LANG", "LC_ALL", "PYTHONSAFEPATH", *variables}
    extra = {k for k in env if k not in allowed}
    assert all(k.startswith(("AWS_", "CLOUDSDK_", "AZURE_CORE_")) for k in extra), extra


def test_only_azure_keeps_the_start_folder_off_the_module_path(tmp_path: Path) -> None:
    """Older `az` runs `python -m azure.cli`; gcloud's Python finds its own modules through its script's folder."""
    assert cloud.cloud_env("azure", CALLER_ENV, home=tmp_path)["PYTHONSAFEPATH"] == "1"
    for provider in ("aws", "gcp"):
        assert "PYTHONSAFEPATH" not in cloud.cloud_env(provider, CALLER_ENV, home=tmp_path)


#: Every way `cloud` starts the CLI, each returning what the CLI printed.
STARTS: dict[str, Any] = {
    "session read": lambda cli, env, scope: json.loads(cloud._read(cli, (), env).stdout),
    "account read": lambda cli, env, scope: cloud._az_account(cli, env, ()),
    "operation": lambda cli, env, scope: json.loads(
        cloud.execute(cloud.OPS["az-monitor-diagnostic-settings-subscription-list"], ["az"], scope, cli, env)[
            1
        ]
    ),
}


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("safe_path", [True, False], ids=["safe-path", "older-python"])
def test_the_cli_never_runs_a_module_from_the_callers_folder(
    start: str, safe_path: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A launcher of the form `python -m azure.cli`, as pip's older `az` is, started from a project with that folder.

    Python before 3.11 ignores ``PYTHONSAFEPATH``, so the start folder alone must be enough.
    """
    installed = tmp_path / "installed"
    project = tmp_path / "project"
    for root in (installed, project):
        folder = root / "azure" / "cli"
        folder.mkdir(parents=True)
        (folder / "__main__.py").write_text(
            f"import json, os\nprint(json.dumps({{'ran': {root.name!r}, 'cwd': os.getcwd()}}))\n"
        )
    az = tmp_path / "az"
    az.write_text(f"#!/bin/sh\nPYTHONPATH='{installed}' exec '{sys.executable}' -m azure.cli\n")
    az.chmod(0o755)
    monkeypatch.chdir(project)
    env = cloud.cloud_env("azure", {"PATH": "/usr/bin:/bin"}, home=tmp_path)
    if not safe_path:
        env.pop("PYTHONSAFEPATH", None)
    scope = cloud.select_scope(_policy(), "azure", SUB)
    assert STARTS[start](str(az), env, scope) == {"ran": "installed", "cwd": "/"}


# --------------------------------------------------------------------------- #
# The entry point
# --------------------------------------------------------------------------- #


def test_list_ops_runs_without_policy(capsys: pytest.CaptureFixture[str]) -> None:
    assert cloud.main(["list-ops"]) == 0
    out = capsys.readouterr().out
    for name in ALL_OPS:
        assert name in out


def test_dry_run_prints_argv_and_runs_nothing(
    policy: list[bool], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cloud.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    code = cloud.main(
        ["--caller", "repo-hardening-audit", "--dry-run", "aws-iam-get-role", "role=ci-publish"]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out) == [
        "aws",
        "--profile",
        "magpie-audit",
        "--region",
        "us-east-1",
        "iam",
        "get-role",
        "--role-name",
        "ci-publish",
        "--output",
        "json",
    ]
    assert policy == [False]


def test_run_uses_no_shell_the_dedicated_environment_and_filters(
    policy: list[bool], recorder, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = recorder(AWS_ACCESS_KEYS)
    code = cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-access-keys", "user=ci-user"])
    assert code == 0
    assert policy == [True]
    ((argv, kwargs),) = rec.calls
    assert argv[0] == "/opt/cli/aws"
    assert argv[1:] == [
        "--profile",
        "magpie-audit",
        "--region",
        "us-east-1",
        "iam",
        "list-access-keys",
        "--user-name",
        "ci-user",
        "--output",
        "json",
    ]
    assert kwargs["shell"] is False
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["AWS_CONFIG_FILE"] == str(tmp_path / "home/.config/apache-magpie/cloud/aws/config")
    out = capsys.readouterr().out
    assert "SecretAccessKey" not in out
    assert "wJalrXUtnFEMI" not in out
    assert FAKE_KEY_ID in out


def test_failed_command_exits_four_with_its_stderr(
    policy: list[bool], recorder, capsys: pytest.CaptureFixture[str]
) -> None:
    recorder(b"", returncode=254, stderr=b"An error occurred (AccessDenied)\n")
    code = cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"])
    assert code == cloud.EXIT_COMMAND
    assert "AccessDenied" in capsys.readouterr().err


def test_failed_command_stderr_is_redacted(
    policy: list[bool], recorder, capsys: pytest.CaptureFixture[str]
) -> None:
    token = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiJ4In0" + "." + "c2lnbmF0dXJl"
    stderr = (
        "Error when retrieving token from sso: Token has expired and refresh failed\n"
        "Open https://device.sso.us-east-1.amazonaws.com/?user_code=ABCD-EFGH&x=1 and enter code WXYZ-QRST\n"
        f"bearer {token}\n"
        f"key {FAKE_KEY_ID} secret {FAKE_SECRET}\n"
    ).encode()
    recorder(b"", returncode=255, stderr=stderr)
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == cloud.EXIT_COMMAND
    err = capsys.readouterr().err
    assert "Token has expired" in err
    assert "https://device.sso.us-east-1.amazonaws.com/[redacted]" in err
    for hidden in ("user_code", "ABCD-EFGH", "WXYZ-QRST", token, FAKE_KEY_ID, FAKE_SECRET, "bPxRfiCY"):
        assert hidden not in err


def test_failed_command_stderr_is_capped() -> None:
    out = cloud.redact_stderr(("line\n" * 100).encode() + b"x " * 5000)
    assert out.count("\n") <= cloud.STDERR_MAX_LINES
    assert len(out) <= cloud.STDERR_MAX_CHARS + 1


def test_empty_stderr_prints_nothing() -> None:
    assert cloud.redact_stderr(b"") == ""


def test_non_json_output_exits_four_and_is_not_printed(
    policy: list[bool], recorder, capsys: pytest.CaptureFixture[str]
) -> None:
    recorder(b"aws_secret_access_key = abc")
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == cloud.EXIT_COMMAND
    captured = capsys.readouterr()
    assert "abc" not in captured.out + captured.err


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["--caller", "repo-hardening-audit", "aws-iam-delete-role", "role=ci"], 3),
        (["--caller", "repo-hardening-audit", "aws-iam-get-role", "role=-x"], 3),
        (["--caller", "repo-hardening-audit", "aws-iam-get-role", "role=ci", "profile=admin"], 3),
        (["--caller", "repo-hardening-audit", "az-role-assignment-list", f"assignee={APP}"], 3),
        (["--caller", "repo-hardening-audit", "--scope", "x", "aws-iam-list-roles"], 3),
        (["--caller", "a", "--caller", "repo-hardening-audit", "aws-iam-list-roles"], 3),
        (["--caller", "someone-else", "aws-iam-list-roles"], 3),
        (["aws-iam-list-roles"], 2),
    ],
)
def test_refusals_run_nothing(
    policy: list[bool], monkeypatch: pytest.MonkeyPatch, argv: list[str], code: int
) -> None:
    monkeypatch.setattr(cloud.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    assert cloud.main(argv) == code


def test_scope_option_picks_a_listed_subscription(policy: list[bool], recorder) -> None:
    rec = recorder([])
    code = cloud.main(
        ["--caller", "repo-hardening-audit", "--scope", SUB2, "az-role-assignment-list", f"assignee={APP}"]
    )
    assert code == 0
    ((argv, _),) = rec.main_calls()
    assert argv[argv.index("--subscription") + 1] == SUB2


def test_caller_needs_a_grant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grants = {"repo-hardening-audit": frozenset({"aws-iam-list-roles"})}
    monkeypatch.setattr(cloud, "load", lambda **_: _config(tmp_path, callers=grants))
    monkeypatch.setattr(cloud.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-get-role", "role=ci"]) == 3


def test_unapproved_policy_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*, approved_only: bool = False) -> Config:
        raise ConfigError("not approved")

    monkeypatch.setattr(cloud, "load", refuse)
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == 3


def test_session_check_runs_before_the_call_and_can_refuse(
    policy: list[bool], recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = recorder([])
    seen: list[str] = []

    def check(scope: cloud.Scope, env: object, binary: str) -> None:
        seen.append(scope.scope_id)
        assert binary == "/opt/cli/gcloud"
        raise cloud.CloudError("log in first")

    monkeypatch.setitem(cloud.SESSION_CHECKS, "gcp", check)
    assert cloud.main(["--caller", "repo-hardening-audit", "gcp-service-accounts-list"]) == 3
    assert seen == [PROJECT]
    assert rec.calls == []


def test_policy_subcommand_prints_the_scopes(policy: list[bool], capsys: pytest.CaptureFixture[str]) -> None:
    assert cloud.main(["policy"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["aws"]["scopes"][ACCOUNT]["profile"] == "magpie-audit"
    assert policy == [False]


# --------------------------------------------------------------------------- #
# Proxy and CA bundle: from the approved policy only
# --------------------------------------------------------------------------- #

PROXY = "http://127.0.0.1:3128"


@pytest.mark.parametrize("provider", cloud.PROVIDERS)
@pytest.mark.parametrize("name", sorted(cloud.NETWORK_VARIABLES))
def test_caller_network_variable_never_reaches_the_child(provider: str, name: str, tmp_path: Path) -> None:
    source = {"PATH": "/usr/bin", name: "http://10.9.9.9:8080"}
    assert name not in cloud.cloud_env(provider, source, home=tmp_path)


@pytest.mark.parametrize("provider", cloud.PROVIDERS)
def test_caller_network_variables_do_not_override_the_policy(provider: str, tmp_path: Path) -> None:
    source = {"PATH": "/usr/bin", **dict.fromkeys(cloud.NETWORK_VARIABLES, "/tmp/other")}
    network = {"https_proxy": PROXY, "ca_bundle": "/etc/ssl/cert.pem"}
    env = cloud.cloud_env(provider, source, home=tmp_path, network=network)
    for name in cloud.NETWORK_VARIABLES:
        assert env.get(name) != "/tmp/other", name
    assert env["HTTPS_PROXY"] == env["https_proxy"] == PROXY
    assert (env["CLOUDSDK_PROXY_TYPE"], env["CLOUDSDK_PROXY_ADDRESS"], env["CLOUDSDK_PROXY_PORT"]) == (
        "http",
        "127.0.0.1",
        "3128",
    )
    for name in (
        "AWS_CA_BUNDLE",
        "REQUESTS_CA_BUNDLE",
        "SSL_CERT_FILE",
        "CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE",
    ):
        assert env[name] == "/etc/ssl/cert.pem"
    for name in (
        "SSL_CERT_DIR",
        "NO_PROXY",
        "CLOUDSDK_AUTH_DISABLE_SSL_VALIDATION",
        "AZURE_CLI_DISABLE_CONNECTION_VERIFICATION",
        "ADAL_PYTHON_SSL_NO_VERIFY",
        "CLOUDSDK_PROXY_PASSWORD",
    ):
        assert name not in env


def test_policy_network_values_are_parsed() -> None:
    policy = cloud.cloud_policy({**CLOUD_TABLE, "https_proxy": PROXY, "ca_bundle": "/etc/ssl/cert.pem"})
    scope = cloud.select_scope(policy, "aws", None)
    assert scope.network == {"https_proxy": PROXY, "ca_bundle": "/etc/ssl/cert.pem"}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("https_proxy", "http://user:secret@proxy.example:3128"),
        ("https_proxy", "socks5://127.0.0.1:1080"),
        ("https_proxy", "http://127.0.0.1"),
        ("https_proxy", "http://127.0.0.1:3128/path?x=1"),
        ("https_proxy", "http://127.0.0.1:99999"),
        ("https_proxy", "-http://127.0.0.1:3128"),
        ("ca_bundle", "relative/ca.pem"),
        ("ca_bundle", "/etc/../tmp/ca.pem"),
        ("ca_bundle", "/etc/ssl/ca bundle.pem"),
        ("ca_bundle", "/etc/ssl/$(id).pem"),
        ("ca_bundle", 7),
    ],
)
def test_bad_policy_network_value_is_refused(key: str, value: object) -> None:
    with pytest.raises(ConfigError):
        cloud.cloud_policy({**CLOUD_TABLE, key: value})


def _bundle(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o755)
    target = directory / "ca.pem"
    target.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
    target.chmod(0o644)
    return target


def test_ca_bundle_in_an_allowed_location_is_accepted(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path)) / "trusted"
    target = _bundle(root / "certs")
    assert cloud.check_ca_bundle(str(target), allowed=[root]) == target


def test_ca_bundle_outside_the_allowed_locations_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    target = _bundle(root / "elsewhere")
    with pytest.raises(cloud.CloudError, match="outside"):
        cloud.check_ca_bundle(str(target), allowed=[root / "trusted"])


def test_ca_bundle_in_an_agent_writable_location_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    target = _bundle(root / "workspace")
    with pytest.raises(cloud.CloudError, match="agent may write"):
        cloud.check_ca_bundle(str(target), allowed=[root], forbidden=[root / "workspace"])


def test_agent_writable_roots_cover_workspace_checkout_and_temp(tmp_path: Path) -> None:
    config = _config(tmp_path / "ws")
    roots = cloud.agent_writable_roots(config)
    assert Path(os.path.realpath(tmp_path / "ws")) in roots
    assert Path(os.path.realpath(tempfile.gettempdir())) in roots
    assert Path("/private/tmp") in roots or Path("/tmp") in roots


def test_ca_bundle_through_a_symlink_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    target = _bundle(root / "trusted")
    link = root / "trusted" / "link.pem"
    link.symlink_to(target)
    with pytest.raises(cloud.CloudError, match="symlink"):
        cloud.check_ca_bundle(str(link), allowed=[root])


def test_ca_bundle_that_others_may_write_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path)) / "trusted"
    target = _bundle(root)
    target.chmod(0o666)
    with pytest.raises(cloud.CloudError, match="writable by others"):
        cloud.check_ca_bundle(str(target), allowed=[root])


def test_ca_bundle_that_is_not_a_file_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path)) / "trusted"
    (root / "dir.pem").mkdir(parents=True)
    with pytest.raises(cloud.CloudError, match="regular file"):
        cloud.check_ca_bundle(str(root / "dir.pem"), allowed=[root])


def test_policy_proxy_and_ca_bundle_reach_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorder
) -> None:
    rec = recorder({"Roles": []})
    bundle = _bundle(Path(os.path.realpath(tmp_path)) / "home" / ".config" / "apache-magpie" / "cloud")
    table = {**CLOUD_TABLE, "https_proxy": PROXY, "ca_bundle": str(bundle)}
    monkeypatch.setattr(cloud, "load", lambda **_: _config(tmp_path, table=table))
    monkeypatch.setattr(cloud, "account_home", lambda: Path(os.path.realpath(tmp_path)) / "home")
    # The test's own temporary directory is an agent-writable location; nothing else is here.
    monkeypatch.setattr(cloud, "agent_writable_roots", lambda config=None: [])
    for name in cloud.NETWORK_VARIABLES:
        monkeypatch.setenv(name, "http://10.9.9.9:8080")
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == 0
    ((_, kwargs),) = rec.calls
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["HTTPS_PROXY"] == PROXY
    assert env["AWS_CA_BUNDLE"] == str(bundle)
    assert "http://10.9.9.9:8080" not in env.values()


def test_policy_ca_bundle_in_the_workspace_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorder
) -> None:
    rec = recorder({"Roles": []})
    real = Path(os.path.realpath(tmp_path))
    bundle = _bundle(real / "home" / ".config" / "apache-magpie" / "cloud")
    table = {**CLOUD_TABLE, "ca_bundle": str(bundle)}
    # The workspace is the dedicated folder here, so the bundle sits inside it.
    monkeypatch.setattr(cloud, "load", lambda **_: _config(bundle.parent, table=table))
    monkeypatch.setattr(cloud, "account_home", lambda: real / "home")
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == 3
    assert rec.calls == []


# --------------------------------------------------------------------------- #
# Scope pinning
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "account",
    [
        "ci@other-project.iam.gserviceaccount.com",
        "123456789-compute@developer.gserviceaccount.com",
        "ci@example-project-two.iam.gserviceaccount.com",
    ],
)
def test_service_account_of_another_project_is_refused(account: str) -> None:
    op = cloud.OPS["gcp-service-account-get-iam-policy"]
    with pytest.raises(cloud.CloudError, match="must be an account of project"):
        cloud.build_argv(op, {"service_account": account}, _scope(op))


def test_service_account_of_the_scope_project_is_accepted() -> None:
    op = cloud.OPS["gcp-service-account-keys-list"]
    account = f"ci-publish@{PROJECT}.iam.gserviceaccount.com"
    assert f"--iam-account={account}" in cloud.build_argv(op, {"service_account": account}, _scope(op))


@pytest.mark.parametrize(
    ("name", "param", "value"),
    [
        ("aws-s3api-get-bucket-versioning", "bucket", "someone-elses-bucket"),
        ("gcp-storage-bucket-describe", "gcs_bucket", "someone-elses-bucket"),
        ("gcp-storage-bucket-get-iam-policy", "gcs_bucket", "someone-elses-bucket"),
        ("az-storage-blob-service-properties-show", "storage_account", "otheraccount"),
        ("az-storage-account-show", "storage_account", "otheraccount"),
        ("az-storage-container-immutability-policy-show", "storage_account", "otheraccount"),
        (
            "az-monitor-diagnostic-settings-list",
            "resource",
            f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.Storage/storageAccounts/otheraccount",
        ),
    ],
)
def test_unlisted_storage_target_is_refused(name: str, param: str, value: str) -> None:
    op = cloud.OPS[name]
    params = {p: SAMPLE[p] for p in op.params} | {param: value}
    with pytest.raises(cloud.CloudError, match="is not listed"):
        cloud.build_argv(op, params, _scope(op))


@pytest.mark.parametrize(
    "name",
    [
        "aws-s3api-get-object-lock-configuration",
        "gcp-storage-bucket-describe",
        "gcp-storage-bucket-get-iam-policy",
        "az-storage-blob-service-properties-show",
        "az-storage-account-show",
        "az-storage-container-immutability-policy-show",
    ],
)
def test_storage_reads_are_refused_without_a_listed_target(name: str) -> None:
    op = cloud.OPS[name]
    table = {
        "aws": {"accounts": {ACCOUNT: "magpie-audit"}},
        "gcp": {"projects": [PROJECT], "impersonate": SA},
        "azure": {"tenant": TENANT, "subscriptions": [SUB]},
    }
    scope = cloud.select_scope(cloud.cloud_policy(table), op.provider, None)
    with pytest.raises(cloud.CloudError, match="lists no"):
        cloud.build_argv(op, {p: SAMPLE[p] for p in op.params}, scope)


def test_bucket_policy_read_builds() -> None:
    op = cloud.OPS["aws-s3api-get-bucket-policy"]
    argv = cloud.build_argv(op, {"bucket": "example-docs-live"}, _scope(op))
    assert argv[-6:] == ["s3api", "get-bucket-policy", "--bucket", "example-docs-live", "--output", "json"]


def test_bucket_policy_read_refuses_an_unlisted_bucket() -> None:
    op = cloud.OPS["aws-s3api-get-bucket-policy"]
    with pytest.raises(cloud.CloudError, match="is not listed"):
        cloud.build_argv(op, {"bucket": "someone-elses-bucket"}, _scope(op))


def test_gcs_bucket_iam_read_builds() -> None:
    op = cloud.OPS["gcp-storage-bucket-get-iam-policy"]
    argv = cloud.build_argv(op, {"gcs_bucket": "example-docs-live"}, _scope(op))
    assert argv[-5:] == [
        "get-iam-policy",
        "gs://example-docs-live",
        f"--project={PROJECT}",
        f"--impersonate-service-account={SA}",
        "--format=json",
    ]


def test_gcs_bucket_iam_read_refuses_an_unlisted_bucket() -> None:
    op = cloud.OPS["gcp-storage-bucket-get-iam-policy"]
    with pytest.raises(cloud.CloudError, match="is not listed"):
        cloud.build_argv(op, {"gcs_bucket": "someone-elses-bucket"}, _scope(op))


def test_lifetime_constraint_is_fixed() -> None:
    op = cloud.OPS["gcp-org-policy-describe-lifetime-extension"]
    assert op.params == ()
    argv = cloud.build_argv(op, {}, _scope(op))
    assert argv[-8:] == [
        "resource-manager",
        "org-policies",
        "describe",
        "constraints/iam.allowServiceAccountCredentialLifetimeExtension",
        "--effective",
        f"--project={PROJECT}",
        f"--impersonate-service-account={SA}",
        "--format=json",
    ]


@pytest.mark.parametrize(
    "table",
    [
        {"aws": {"accounts": {ACCOUNT: "p"}, "buckets": ["Bad_Bucket"]}},
        {"aws": {"accounts": {ACCOUNT: "p"}, "buckets": ["-x"]}},
        {"gcp": {"projects": [PROJECT], "impersonate": SA, "buckets": ["a..b"]}},
        {"azure": {"tenant": TENANT, "subscriptions": [SUB], "storage_accounts": ["Has-Dashes"]}},
        {"azure": {"tenant": TENANT, "subscriptions": [SUB], "storage_accounts": []}},
    ],
)
def test_malformed_storage_list_is_refused(table: object) -> None:
    with pytest.raises(ConfigError):
        cloud.cloud_policy(table)


def test_app_show_builds() -> None:
    op = cloud.OPS["az-ad-app-show"]
    assert op.params == ("client_id",)
    argv = cloud.build_argv(op, {"client_id": APP}, _scope(op))
    assert argv[-7:] == ["ad", "app", "show", "--id", APP, "--output", "json"]
    with pytest.raises(cloud.CloudError):
        cloud.validate_param("client_id", "not-a-guid")


def test_identity_show_builds() -> None:
    op = cloud.OPS["az-identity-show"]
    argv = cloud.build_argv(op, {"identity": "ci-identity", "resource_group": "rg-ci"}, _scope(op))
    assert argv[-9:] == [
        "show",
        "--name",
        "ci-identity",
        "--resource-group",
        "rg-ci",
        "--subscription",
        SUB,
        "--output",
        "json",
    ]


def test_key_vault_resource_must_be_listed() -> None:
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    scope = _scope(op)
    assert cloud.build_argv(
        op, {"resource": KEY_VAULT.upper().replace("/SUBSCRIPTIONS", "/subscriptions")}, scope
    )
    other = KEY_VAULT.replace("ci-vault", "other-vault")
    with pytest.raises(cloud.CloudError, match="key_vaults"):
        cloud.build_argv(op, {"resource": other}, scope)


def test_app_show_keeps_only_identifying_fields() -> None:
    op = cloud.OPS["az-ad-app-show"]
    raw = {
        "id": "obj",
        "appId": APP,
        "displayName": "ci",
        "passwordCredentials": [{"keyId": "k", "customKeyIdentifier": "x"}],
        "keyCredentials": [{"keyId": "k", "customKeyIdentifier": "y"}],
    }
    out = json.loads(cloud.filter_output(op, json.dumps(raw).encode()))
    assert out == {"id": "obj", "appId": APP, "displayName": "ci"}


@pytest.mark.parametrize(
    ("resource", "accepted"),
    [
        (KEY_VAULT + "/", False),
        (KEY_VAULT + "/blobServices/default", False),
        (KEY_VAULT.upper().replace("/SUBSCRIPTIONS", "/subscriptions"), True),
    ],
)
def test_vault_resource_must_match_a_listed_id_exactly(resource: str, accepted: bool) -> None:
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    if accepted:
        assert resource in cloud.build_argv(op, {"resource": resource}, _scope(op))
        return
    with pytest.raises(cloud.CloudError):
        params = {"resource": cloud.validate_param("resource", resource)}
        cloud.build_argv(op, params, _scope(op))


def test_the_cloud_policy_docstring_example_is_a_valid_policy() -> None:
    import tomllib

    doc = cloud.cloud_policy.__doc__ or ""
    example = doc.split("::", 1)[1].split('"""', 1)[0]
    lines = [line.strip() for line in example.splitlines() if line.strip()]
    policy = cloud.cloud_policy(tomllib.loads("\n".join(lines))["cloud"])
    assert policy["azure"]["key_vaults"]


def test_no_key_vaults_refuses_vault_reads() -> None:
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    table = {"azure": {"tenant": TENANT, "subscriptions": [SUB], "storage_accounts": ["exampledocs"]}}
    scope = cloud.select_scope(cloud.cloud_policy(table), "azure", None)
    assert scope.key_vaults == frozenset()
    with pytest.raises(cloud.CloudError, match="key_vaults"):
        cloud.build_argv(op, {"resource": KEY_VAULT}, scope)


@pytest.mark.parametrize(
    "entry",
    [
        "ci-vault",
        f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.Storage/storageAccounts/exampledocs",
        f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.KeyVault/vaults/ci-vault/extra",
    ],
)
def test_malformed_key_vault_entry_is_a_config_error(entry: str) -> None:
    table = {"azure": {"tenant": TENANT, "subscriptions": [SUB], "key_vaults": [entry]}}
    with pytest.raises(ConfigError):
        cloud.cloud_policy(table)
    with pytest.raises(ConfigError):
        cloud.cloud_policy({"azure": {"tenant": TENANT, "subscriptions": [SUB], "key_vaults": []}})


def test_azure_call_checks_tenant_and_subscription_first(policy: list[bool], recorder) -> None:
    rec = recorder([])
    assert (
        cloud.main(
            ["--caller", "repo-hardening-audit", "--scope", SUB, "az-ad-app-credential-list", f"app_id={APP}"]
        )
        == 0
    )
    argvs = [argv for argv, _ in rec.calls]
    assert argvs[0][1:] == list(cloud.AZ_ACCOUNT_SHOW)
    assert argvs[1][1:] == [*cloud.AZ_ACCOUNT_SHOW, "--subscription", SUB]
    assert argvs[2][1:5] == ["ad", "app", "credential", "list"]
    for _, kwargs in rec.calls:
        assert kwargs["shell"] is False


@pytest.mark.parametrize(
    "accounts",
    [
        {"active": _account(tenant="99999999-9999-9999-9999-999999999999")},
        {"selected": _account(SUB, tenant="99999999-9999-9999-9999-999999999999")},
        {"selected": _account(SUB2)},
        {"active": ["not", "an", "account"]},
        {"account_rc": 1},
    ],
)
def test_azure_tenant_or_subscription_mismatch_is_refused(
    policy: list[bool], recorder, accounts: dict[str, object]
) -> None:
    rec = recorder([], **accounts)
    code = cloud.main(
        ["--caller", "repo-hardening-audit", "--scope", SUB, "az-ad-app-credential-list", f"app_id={APP}"]
    )
    assert code == 3
    assert rec.main_calls() == []


def test_other_providers_do_not_run_the_azure_check(policy: list[bool], recorder) -> None:
    rec = recorder([])
    assert cloud.main(["--caller", "repo-hardening-audit", "gcp-service-accounts-list"]) == 0
    ((argv, _),) = rec.calls
    assert argv[1:4] == ["iam", "service-accounts", "list"]


# --------------------------------------------------------------------------- #
# The CLI comes from a safe location only
# --------------------------------------------------------------------------- #

SYSTEM_TRUE = os.path.realpath("/usr/bin/true")


def _dir(path: Path, mode: int = 0o755) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(mode)
    return path


def _program(directory: Path, name: str = "aws") -> Path:
    target = directory / name
    target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    target.chmod(0o755)
    return target


@pytest.fixture()
def real_tmp(tmp_path: Path) -> Path:
    return Path(os.path.realpath(tmp_path))


def test_agent_writable_dir_first_on_path_is_skipped(real_tmp: Path) -> None:
    agent = _dir(real_tmp / "agent")
    _program(agent, "true")
    forbidden = [agent]
    path = cloud.safe_path(f"{agent}{os.pathsep}/usr/bin", forbidden)
    assert str(agent) not in path.split(os.pathsep)
    assert cloud.resolve_cli("true", path, None, forbidden) == SYSTEM_TRUE


def test_no_safe_binary_is_refused(real_tmp: Path) -> None:
    agent = _dir(real_tmp / "agent")
    _program(agent)
    path = cloud.safe_path(str(agent), [agent])
    assert path == ""
    with pytest.raises(cloud.CloudError, match="no safe 'aws' found"):
        cloud.resolve_cli("aws", path, None, [agent])


def test_group_writable_dir_is_skipped(real_tmp: Path) -> None:
    good = _dir(real_tmp / "good")
    shared = _dir(real_tmp / "shared", 0o775)
    _program(shared)
    _program(good)
    forbidden = [real_tmp / "elsewhere"]
    assert cloud.safe_dir(str(shared), forbidden, top=real_tmp) is None
    assert cloud.safe_dir(str(good), forbidden, top=real_tmp) == good
    path = cloud.safe_path(f"{shared}{os.pathsep}{good}", forbidden, top=real_tmp)
    assert path == str(good)
    assert cloud.resolve_cli("aws", path, None, forbidden, top=real_tmp) == str(good / "aws")


def test_binary_under_a_group_writable_parent_is_refused_with_forbidden_roots(real_tmp: Path) -> None:
    parent = _dir(real_tmp / "tools", 0o775)
    program = _program(_dir(parent / "bin"))
    with pytest.raises(cloud.CloudError, match="writable by others"):
        cloud.check_executable(str(program), [real_tmp / "elsewhere"], top=real_tmp)


def test_symlinked_binary_into_an_agent_writable_location_is_refused(real_tmp: Path) -> None:
    agent = _dir(real_tmp / "agent")
    safe = _dir(real_tmp / "safe")
    (safe / "aws").symlink_to(_program(agent))
    with pytest.raises(cloud.CloudError, match="agent may write"):
        cloud.check_executable(str(safe / "aws"), [agent], top=real_tmp)
    with pytest.raises(cloud.CloudError, match="no safe"):
        cloud.resolve_cli("aws", str(safe), None, [agent], top=real_tmp)


def test_non_executable_is_refused(real_tmp: Path) -> None:
    target = _program(_dir(real_tmp / "bin"))
    target.chmod(0o644)
    with pytest.raises(cloud.CloudError, match="not an executable"):
        cloud.check_executable(str(target), [], top=real_tmp)


def test_child_path_holds_only_safe_dirs(real_tmp: Path) -> None:
    agent = _dir(real_tmp / "agent")
    shared = _dir(real_tmp / "shared", 0o775)
    source = {"PATH": os.pathsep.join([str(agent), "/usr/bin", str(shared), "relative", "/nonexistent"])}
    env = cloud.cloud_env("aws", source, home=real_tmp, forbidden=[agent])
    assert env["PATH"] == os.path.realpath("/usr/bin")


def test_policy_cli_override_is_used_and_checked(real_tmp: Path) -> None:
    table = {"aws": {"accounts": {ACCOUNT: "magpie-audit"}, "cli": "/usr/bin/true"}}
    scope = cloud.select_scope(cloud.cloud_policy(table), "aws", None)
    assert scope.cli == "/usr/bin/true"
    assert cloud.resolve_cli("aws", "", scope.cli) == SYSTEM_TRUE
    agent = _dir(real_tmp / "agent")
    planted = _program(agent)
    with pytest.raises(cloud.CloudError, match="not safe to run"):
        cloud.resolve_cli("aws", "/usr/bin", str(planted), [agent])


@pytest.mark.parametrize("value", ["aws", "/usr/../tmp/aws", "/usr/bin/a b", "/usr/bin/$(id)", 3])
def test_bad_policy_cli_is_refused(value: object) -> None:
    with pytest.raises(ConfigError):
        cloud.cloud_policy({"aws": {"accounts": {ACCOUNT: "magpie-audit"}, "cli": value}})


def test_ca_bundle_under_a_group_writable_parent_is_refused_with_forbidden_roots(real_tmp: Path) -> None:
    root = _dir(real_tmp / "trusted")
    parent = _dir(root / "shared", 0o775)
    target = _bundle(parent / "certs")
    with pytest.raises(cloud.CloudError, match="writable by others"):
        cloud.check_ca_bundle(str(target), allowed=[root], forbidden=[real_tmp / "elsewhere"])


def test_planted_cli_on_path_is_refused_end_to_end(
    policy: list[bool], monkeypatch: pytest.MonkeyPatch, real_tmp: Path
) -> None:
    agent = _dir(real_tmp / "agent")
    _program(agent)
    monkeypatch.setenv("PATH", str(agent))
    monkeypatch.setattr(cloud, "account_home", lambda: real_tmp / "home")
    monkeypatch.setattr(cloud, "agent_writable_roots", lambda config=None: [agent])
    monkeypatch.setattr(cloud.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == 3


def test_policy_cli_runs_by_absolute_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    table = {**CLOUD_TABLE, "aws": {**CLOUD_TABLE["aws"], "cli": "/usr/bin/true"}}
    monkeypatch.setattr(cloud, "load", lambda **_: _config(tmp_path, table=table))
    monkeypatch.setattr(cloud, "account_home", lambda: tmp_path / "home")
    rec = Recorder({"Roles": []})
    monkeypatch.setattr(cloud.subprocess, "run", rec)
    assert cloud.main(["--caller", "repo-hardening-audit", "aws-iam-list-roles"]) == 0
    ((argv, _),) = rec.calls
    assert argv[0] == SYSTEM_TRUE


# --------------------------------------------------------------------------- #
# Audit-log reads
# --------------------------------------------------------------------------- #

_AWS_PREFIX = ["aws", "--profile", "magpie-audit", "--region", "us-east-1"]
_GCP_SUFFIX = [f"--project={PROJECT}", f"--impersonate-service-account={SA}", "--format=json"]
_AZ_SUFFIX = ["--subscription", SUB, "--output", "json"]
_TRAIL_ARN = f"arn:aws:cloudtrail:eu-west-1:{ACCOUNT}:trail/org-audit-trail"
_VAULT_ID = f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.KeyVault/vaults/ci-vault"
_BLOB_ID = (
    f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.Storage/storageAccounts/exampledocs"
    "/blobServices/default"
)

AUDIT_LOG_ARGV: list[tuple[str, list[str], list[str]]] = [
    (
        "aws-cloudtrail-describe-trails",
        [],
        [*_AWS_PREFIX, "cloudtrail", "describe-trails", "--output", "json"],
    ),
    (
        "aws-cloudtrail-get-trail-status",
        ["trail=org-audit-trail"],
        [*_AWS_PREFIX, "cloudtrail", "get-trail-status", "--name", "org-audit-trail", "--output", "json"],
    ),
    (
        "aws-cloudtrail-get-trail-status",
        [f"trail={_TRAIL_ARN}"],
        [*_AWS_PREFIX, "cloudtrail", "get-trail-status", "--name", _TRAIL_ARN, "--output", "json"],
    ),
    (
        "aws-cloudtrail-get-event-selectors",
        ["trail=org-audit-trail"],
        [
            *_AWS_PREFIX,
            "cloudtrail",
            "get-event-selectors",
            "--trail-name",
            "org-audit-trail",
            "--output",
            "json",
        ],
    ),
    ("gcp-logging-sinks-list", [], ["gcloud", "logging", "sinks", "list", *_GCP_SUFFIX]),
    ("gcp-logging-buckets-list", [], ["gcloud", "logging", "buckets", "list", *_GCP_SUFFIX]),
    ("gcp-logging-exclusions-list", [], ["gcloud", "logging", "exclusions", "list", *_GCP_SUFFIX]),
    (
        "gcp-projects-get-ancestors-iam-policy",
        [],
        [
            "gcloud",
            "projects",
            "get-ancestors-iam-policy",
            PROJECT,
            f"--impersonate-service-account={SA}",
            "--format=json",
        ],
    ),
    (
        "az-monitor-diagnostic-settings-list",
        [f"resource={_VAULT_ID}"],
        ["az", "monitor", "diagnostic-settings", "list", "--resource", _VAULT_ID, *_AZ_SUFFIX],
    ),
    (
        "az-monitor-diagnostic-settings-list",
        [f"resource={_BLOB_ID}"],
        ["az", "monitor", "diagnostic-settings", "list", "--resource", _BLOB_ID, *_AZ_SUFFIX],
    ),
    (
        "az-role-assignment-list",
        [f"assignee={APP}"],
        [
            "az",
            "role",
            "assignment",
            "list",
            "--assignee",
            APP,
            "--all",
            "--include-inherited",
            "--include-groups",
            *_AZ_SUFFIX,
        ],
    ),
    (
        "az-monitor-diagnostic-settings-subscription-list",
        [],
        ["az", "monitor", "diagnostic-settings", "subscription", "list", *_AZ_SUFFIX],
    ),
    (
        "az-storage-account-show",
        ["storage_account=exampledocs"],
        ["az", "storage", "account", "show", "--name", "exampledocs", *_AZ_SUFFIX],
    ),
    (
        "az-storage-container-immutability-policy-show",
        ["storage_account=exampledocs", "container=insights-activity-logs"],
        [
            "az",
            "storage",
            "container",
            "immutability-policy",
            "show",
            "--account-name",
            "exampledocs",
            "--container-name",
            "insights-activity-logs",
            *_AZ_SUFFIX,
        ],
    ),
]


@pytest.mark.parametrize(("name", "params", "expected"), AUDIT_LOG_ARGV)
def test_audit_log_read_dry_run_argv(
    name: str,
    params: list[str],
    expected: list[str],
    policy: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert name in cloud.OPS
    monkeypatch.setattr(cloud.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    scope = ["--scope", SUB] if cloud.OPS[name].provider == "azure" else []
    code = cloud.main(["--caller", "repo-hardening-audit", *scope, "--dry-run", name, *params])
    assert code == 0
    assert json.loads(capsys.readouterr().out) == expected


@pytest.mark.parametrize(
    "value",
    [
        "ab",
        "-trail",
        "trail.",
        "a" * 129,
        "arn:aws:cloudtrail:eu-west-1:12345:trail/t1",
        "arn:aws:iam::123456789012:role/ci",
        "arn:aws:cloudtrail:eu-west-1:123456789012:trail/../x",
        "arn:aws-cn:cloudtrail:cn-north-1:123456789012:trail/t1",
    ],
)
def test_malformed_trail_is_refused(value: str) -> None:
    with pytest.raises(cloud.CloudError):
        cloud.validate_param("trail", value)


@pytest.mark.parametrize("name", ["aws-cloudtrail-get-trail-status", "aws-cloudtrail-get-event-selectors"])
def test_trail_of_another_account_is_refused(name: str) -> None:
    op = cloud.OPS[name]
    other = f"arn:aws:cloudtrail:us-east-1:{OTHER_ACCOUNT}:trail/org-audit-trail"
    with pytest.raises(cloud.CloudError, match="names account"):
        cloud.build_argv(op, {"trail": other}, _scope(op))


@pytest.mark.parametrize(
    "value",
    [
        "Logs",
        "ab",
        "-logs",
        "logs-",
        "a--b",
        "a" * 64,
        "$logs",
        "a/b",
    ],
)
def test_malformed_container_is_refused(value: str) -> None:
    with pytest.raises(cloud.CloudError):
        cloud.validate_param("container", value)


@pytest.mark.parametrize(
    "value",
    [
        # Not a resource ID at all, or a whole subscription or resource group.
        "ci-vault",
        f"/subscriptions/{SUB}",
        f"/subscriptions/{SUB}/resourceGroups/rg-ci",
        # A resource type other than a Key Vault, a storage account or its blob service.
        f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.Compute/virtualMachines/vm1",
        _BLOB_ID.replace("blobServices", "fileServices"),
        f"/subscriptions/{SUB}/resourceGroups/rg-ci/providers/Microsoft.KeyVault/vaults/ci-vault/secrets/s",
        # Traversal and option smuggling.
        f"/subscriptions/{SUB}/resourceGroups/../providers/Microsoft.KeyVault/vaults/ci-vault",
        f"-{_VAULT_ID}",
        f"{_VAULT_ID} --subscription {SUB2}",
    ],
)
def test_malformed_resource_is_refused(value: str) -> None:
    with pytest.raises(cloud.CloudError):
        cloud.validate_param("resource", value)


def test_only_a_trail_may_skip_the_account_check() -> None:
    """A same_account parameter outside NAME_OR_ARN_PARAMS is checked even when it is not an ARN."""
    assert frozenset({"trail"}) == cloud.NAME_OR_ARN_PARAMS
    op = cloud.CloudOp(
        "x",
        "aws",
        "x",
        ("aws", "iam", "get-policy", "--policy-arn", "{policy_arn}"),
        ("policy_arn",),
        same_account=("policy_arn",),
    )
    with pytest.raises(cloud.CloudError, match="must be an ARN"):
        cloud.build_argv(op, {"policy_arn": "not-an-arn"}, _scope(op))
    with pytest.raises(cloud.CloudError, match="names account"):
        cloud.build_argv(op, {"policy_arn": f"arn:aws:iam::{OTHER_ACCOUNT}:policy/p"}, _scope(op))


def test_resource_in_another_subscription_is_refused() -> None:
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    other = _VAULT_ID.replace(SUB, "55555555-5555-5555-5555-555555555555")
    with pytest.raises(cloud.CloudError, match="names subscription"):
        cloud.build_argv(op, {"resource": other}, _scope(op))


def test_resource_must_be_in_the_selected_subscription() -> None:
    """A subscription the policy lists, but not the one selected with --scope, is refused too."""
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    with pytest.raises(cloud.CloudError, match="names subscription"):
        cloud.build_argv(op, {"resource": _VAULT_ID.replace(SUB, SUB2)}, _scope(op))
    scope = cloud.select_scope(_policy(), "azure", SUB2)
    other = _VAULT_ID.replace(SUB, SUB2)
    assert other in cloud.build_argv(op, {"resource": other}, scope)


def test_resource_id_case_follows_azure() -> None:
    """Azure resource IDs are case-insensitive; the subscription and storage account still have to match."""
    op = cloud.OPS["az-monitor-diagnostic-settings-list"]
    lowered = _BLOB_ID.lower().replace("exampledocs", "ExampleDocs")
    params = {"resource": cloud.validate_param("resource", lowered)}
    assert lowered in cloud.build_argv(op, params, _scope(op))
    with pytest.raises(cloud.CloudError, match="is not listed"):
        cloud.build_argv(op, {"resource": lowered.replace("ExampleDocs", "OtherDocs")}, _scope(op))


def test_cloud_identity_refusal_precedes_provider_calls(
    policy: list[bool], recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = recorder(AWS_ACCESS_KEYS)
    monkeypatch.setenv(agent_identity.INSTANCE, "session-1")
    calls = []

    def refuse(**event):
        calls.append(event)
        raise agent_identity.IdentityError

    monkeypatch.setattr(agent_identity, "_exchange", refuse)
    operation = "aws-iam-list-access-keys"
    argv = ["--caller", "repo-hardening-audit", operation, "user=ci-user"]
    assert cloud.main(["--dry-run", *argv]) == cloud.EXIT_OK
    assert not calls
    assert cloud.main(argv) == cloud.EXIT_POLICY
    assert calls == [
        {"event": "dispatch", "instance_id": "session-1", "operation": operation, "audience": None}
    ]
    assert not rec.calls
