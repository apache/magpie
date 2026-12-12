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
"""`vetted-op-cloud` session checks: single sign-on or impersonation only, key-based logins refused."""

import json
import subprocess
from pathlib import Path

import pytest

from vetted_ops import cloud
from vetted_ops.config import Config

# Placeholder credential values, assembled at run time so that no literal in this file
# has the shape of a real key.
FAKE_KEY_ID = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_SECRET = "wJalrXUtnFEMI/" + "K7MDENG/" + "bPxRfiCY" + "EXAMPLEKEY"
MASKED = "****************" + "MNOP"

ACCOUNT = "123456789012"
OTHER_ACCOUNT = "210987654321"
PROJECT = "example-project"
SA = "magpie-audit@example-project.iam.gserviceaccount.com"
TENANT = "11111111-1111-1111-1111-111111111111"
SUB = "22222222-2222-2222-2222-222222222222"
APP = "44444444-4444-4444-4444-444444444444"

CLOUD_TABLE = {
    "aws": {"accounts": {ACCOUNT: "magpie-audit"}},
    "gcp": {"projects": [PROJECT], "impersonate": SA},
    "azure": {"tenant": TENANT, "subscriptions": [SUB]},
}

AUDIT = ["--caller", "repo-hardening-audit"]
AWS_OP = [*AUDIT, "aws-iam-list-roles"]
GCP_OP = [*AUDIT, "gcp-service-accounts-list"]
AZ_OP = [*AUDIT, "az-ad-app-credential-list", f"app_id={APP}"]


def configure_list(kind: str, value: str = MASKED) -> str:
    """A recorded `aws configure list` table whose credentials come from ``kind``."""
    return (
        "      Name                    Value             Type    Location\n"
        "      ----                    -----             ----    --------\n"
        "   profile             magpie-audit           manual    --profile\n"
        f"access_key     {value}    {kind}    \n"
        f"secret_key     {value}    {kind}    \n"
        "    region                us-east-1      config-file    ~/.config/apache-magpie/cloud/aws/config\n"
    )


NOT_SET = (
    "      Name                    Value             Type    Location\n"
    "      ----                    -----             ----    --------\n"
    "   profile             magpie-audit           manual    --profile\n"
    "access_key                <not set>             None    None\n"
    "secret_key                <not set>             None    None\n"
)


def sso_identity(account: str = ACCOUNT) -> dict[str, str]:
    return {
        "UserId": "AROAEXAMPLEID:me@example.org",
        "Account": account,
        "Arn": f"arn:aws:sts::{account}:assumed-role/AWSReservedSSO_MagpieAudit_0123456789abcdef/me@example.org",
    }


def az_account(kind: str = "user") -> dict[str, object]:
    return {"id": SUB, "tenantId": TENANT, "name": "ci", "user": {"name": "me@example.org", "type": kind}}


#: Subcommand -> the recorded answer used unless a test overrides it.
SIGNED_IN: dict[tuple[str, ...], tuple[int, object]] = {
    cloud.AWS_CONFIGURE_LIST: (0, configure_list("sso")),
    cloud.AWS_CALLER_IDENTITY[:2]: (0, sso_identity()),
    cloud.GCLOUD_AUTH_LIST[:2]: (0, [{"account": "me@example.org", "status": "ACTIVE"}]),
    cloud.GCLOUD_CONFIG_LIST[:2]: (0, {"core": {"account": "me@example.org", "project": PROJECT}}),
    cloud.AZ_ACCOUNT_SHOW[:2]: (0, az_account()),
}


class FakeCli:
    """A `subprocess.run` stand-in: recorded answers for the session reads, ``main`` for the operation."""

    def __init__(self, main: object, overrides: dict[tuple[str, ...], tuple[int, object]]) -> None:
        self.answers = {**SIGNED_IN, **overrides}
        self.main = main
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def key(self, argv: list[str]) -> tuple[str, ...] | None:
        """The recorded read ``argv`` runs: one whose words appear in it in a row."""
        for key in self.answers:
            if any(tuple(argv[i : i + len(key)]) == key for i in range(1, len(argv))):
                return key
        return None

    def __call__(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        key = self.key(argv)
        rc, answer = self.answers[key] if key is not None else (0, self.main)
        out = answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()
        return subprocess.CompletedProcess(argv, rc, out, b"")

    def ran_operation(self) -> bool:
        return any(self.key(argv) is None for argv, _ in self.calls)


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture()
def cli(tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch):
    """Install the policy, the CLI location and a `FakeCli` answering with ``overrides``."""

    def config(**_: object) -> Config:
        return Config(
            tracker_repo=None,
            upstream_repo="example/repo",
            workspace=tmp_path,
            values={},
            endpoints={},
            callers={"repo-hardening-audit": frozenset(cloud.OPS)},
            cloud=CLOUD_TABLE,
            approved=True,
        )

    monkeypatch.setattr(cloud, "load", config)
    monkeypatch.setattr(cloud, "account_home", lambda: home)
    monkeypatch.setattr(cloud, "resolve_cli", lambda name, path, cli=None, forbidden=(): f"/opt/cli/{name}")

    def install(main: object = None, **overrides: tuple[int, object]) -> FakeCli:
        keys = {
            "configure": cloud.AWS_CONFIGURE_LIST,
            "identity": cloud.AWS_CALLER_IDENTITY[:2],
            "auth": cloud.GCLOUD_AUTH_LIST[:2],
            "config": cloud.GCLOUD_CONFIG_LIST[:2],
            "account": cloud.AZ_ACCOUNT_SHOW[:2],
        }
        fake = FakeCli([] if main is None else main, {keys[k]: v for k, v in overrides.items()})
        monkeypatch.setattr(cloud.subprocess, "run", fake)
        return fake

    return install


def _aws_dir(home: Path) -> Path:
    return cloud.provider_dir("aws", home)


# --------------------------------------------------------------------------- #
# The checks are registered and run only fixed reads
# --------------------------------------------------------------------------- #


def test_every_provider_has_a_session_check() -> None:
    assert set(cloud.SESSION_CHECKS) == set(cloud.PROVIDERS)


@pytest.mark.parametrize(
    "template",
    [cloud.AWS_CONFIGURE_LIST, cloud.AWS_CALLER_IDENTITY, cloud.GCLOUD_AUTH_LIST, cloud.GCLOUD_CONFIG_LIST],
)
def test_session_reads_are_not_writes(template: tuple[str, ...]) -> None:
    words = [w for token in template if not token.startswith("-") for w in token.split("-")]
    assert words
    assert not set(words) & cloud.WRITE_VERBS


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("aws", "aws sso login --profile magpie-audit"),
        ("gcp", "gcloud auth login"),
        ("azure", f"az login --tenant {TENANT}"),
    ],
)
def test_login_command_points_at_the_dedicated_folder(provider: str, expected: str, home: Path) -> None:
    scope = cloud.select_scope(cloud.cloud_policy(CLOUD_TABLE), provider, None)
    env = cloud.cloud_env(provider, {"PATH": "/usr/bin"}, home=home)
    command = cloud.login_command(scope, env)
    assert command.endswith(expected)
    assert str(cloud.provider_dir(provider, home)) in command


# --------------------------------------------------------------------------- #
# AWS: IAM Identity Center only
# --------------------------------------------------------------------------- #


def test_aws_sso_profile_runs_the_call(cli, home: Path) -> None:
    fake = cli({"Roles": []})
    assert cloud.main(AWS_OP) == cloud.EXIT_OK
    argvs = [argv for argv, _ in fake.calls]
    assert argvs[0] == ["/opt/cli/aws", "--profile", "magpie-audit", *cloud.AWS_CONFIGURE_LIST]
    assert argvs[1] == [
        "/opt/cli/aws",
        "--profile",
        "magpie-audit",
        "--region",
        "us-east-1",
        *cloud.AWS_CALLER_IDENTITY,
    ]
    assert argvs[2][5:7] == ["iam", "list-roles"]
    for _, kwargs in fake.calls:
        assert kwargs["shell"] is False
        env = kwargs["env"]
        assert isinstance(env, dict)
        assert env["AWS_CONFIG_FILE"] == str(_aws_dir(home) / "config")


@pytest.mark.parametrize("kind", sorted(cloud.AWS_KEY_TYPES))
def test_aws_key_based_profile_is_refused(cli, kind: str, capsys: pytest.CaptureFixture[str]) -> None:
    fake = cli({"Roles": []}, configure=(0, configure_list(kind)))
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert "stored access key" in err
    assert "aws configure sso" in err
    assert MASKED not in err
    assert "MNOP" not in err
    assert not fake.ran_operation()


@pytest.mark.parametrize(
    "table", [configure_list("assume-role"), configure_list("custom-process"), NOT_SET, ""]
)
def test_aws_profile_without_single_sign_on_is_refused(cli, table: str) -> None:
    fake = cli({"Roles": []}, configure=(0, table))
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    assert not fake.ran_operation()


def test_aws_unknown_profile_is_refused(cli, capsys: pytest.CaptureFixture[str]) -> None:
    fake = cli({"Roles": []}, configure=(255, ""))
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    assert "aws configure sso" in capsys.readouterr().err
    assert not fake.ran_operation()


def test_aws_credentials_file_with_content_is_refused_unread(
    cli, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _aws_dir(home)
    folder.mkdir(parents=True)
    (folder / "credentials").write_text(
        f"[magpie-audit]\naws_access_key_id = {FAKE_KEY_ID}\naws_secret_access_key = {FAKE_SECRET}\n",
        encoding="utf-8",
    )
    fake = cli({"Roles": []})
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert "stored access keys" in err
    assert FAKE_KEY_ID not in err
    assert FAKE_SECRET not in err
    assert fake.calls == []


def test_aws_empty_credentials_file_is_accepted(cli, home: Path) -> None:
    folder = _aws_dir(home)
    folder.mkdir(parents=True)
    (folder / "credentials").write_text("", encoding="utf-8")
    cli({"Roles": []})
    assert cloud.main(AWS_OP) == cloud.EXIT_OK


def test_aws_expired_session_names_the_login(cli, capsys: pytest.CaptureFixture[str]) -> None:
    fake = cli({"Roles": []}, identity=(255, ""))
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert "not active" in err
    assert "aws sso login --profile magpie-audit" in err
    assert not fake.ran_operation()


@pytest.mark.parametrize(
    "identity",
    [
        {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:user/ci-user"},
        {"Account": ACCOUNT, "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/admin/session"},
        sso_identity(OTHER_ACCOUNT),
        {**sso_identity(), "Account": OTHER_ACCOUNT},
        ["not", "an", "identity"],
    ],
)
def test_aws_session_that_is_not_identity_center_or_another_account_is_refused(cli, identity: object) -> None:
    fake = cli({"Roles": []}, identity=(0, identity))
    assert cloud.main(AWS_OP) == cloud.EXIT_POLICY
    assert not fake.ran_operation()


def test_aws_credential_type_reads_only_the_type_column() -> None:
    assert cloud._aws_credential_type(configure_list("sso")) == "sso"
    assert cloud._aws_credential_type(NOT_SET) == "None"
    assert cloud._aws_credential_type("access_key\n") == "None"


# --------------------------------------------------------------------------- #
# Google Cloud: a person's login, through impersonation
# --------------------------------------------------------------------------- #


def test_gcp_personal_login_runs_the_impersonated_call(cli) -> None:
    fake = cli([])
    assert cloud.main(GCP_OP) == cloud.EXIT_OK
    argvs = [argv for argv, _ in fake.calls]
    assert argvs[0] == ["/opt/cli/gcloud", *cloud.GCLOUD_AUTH_LIST]
    assert argvs[1] == ["/opt/cli/gcloud", *cloud.GCLOUD_CONFIG_LIST]
    assert f"--impersonate-service-account={SA}" in argvs[2]


def test_gcp_workforce_identity_login_is_accepted(cli) -> None:
    principal = "principal://iam.googleapis.com/locations/global/workforcePools/asf/subject/me"
    cli([], auth=(0, [{"account": principal, "status": "ACTIVE"}]))
    assert cloud.main(GCP_OP) == cloud.EXIT_OK


@pytest.mark.parametrize("status", ["ACTIVE", ""])
def test_gcp_service_account_key_login_is_refused(
    cli, status: str, capsys: pytest.CaptureFixture[str]
) -> None:
    accounts = [{"account": SA, "status": status}]
    if not status:
        accounts.insert(0, {"account": "me@example.org", "status": "ACTIVE"})
    fake = cli([], auth=(0, accounts))
    assert cloud.main(GCP_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert f"gcloud auth revoke {SA}" in err
    assert not fake.ran_operation()


@pytest.mark.parametrize(
    "answer",
    [(0, []), (0, [{"account": "me@example.org", "status": ""}]), (1, ""), (0, {"not": "a list"})],
)
def test_gcp_without_an_active_login_is_refused(cli, answer: tuple[int, object]) -> None:
    fake = cli([], auth=answer)
    assert cloud.main(GCP_OP) == cloud.EXIT_POLICY
    assert not fake.ran_operation()


@pytest.mark.parametrize("name", cloud.GCLOUD_KEY_PROPERTIES)
def test_gcp_key_file_property_is_refused(cli, name: str, capsys: pytest.CaptureFixture[str]) -> None:
    path = "/home/me/keys/sa-key.json"
    fake = cli([], config=(0, {"auth": {name: path}, "core": {"account": "me@example.org"}}))
    assert cloud.main(GCP_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert f"gcloud config unset auth/{name}" in err
    assert path not in err
    assert not fake.ran_operation()


# --------------------------------------------------------------------------- #
# Azure: a person's Entra ID login
# --------------------------------------------------------------------------- #


def test_azure_user_login_runs_the_call(cli) -> None:
    fake = cli([])
    assert cloud.main(AZ_OP) == cloud.EXIT_OK
    assert fake.calls[-1][0][1:5] == ["ad", "app", "credential", "list"]


@pytest.mark.parametrize("kind", ["servicePrincipal", None])
def test_azure_service_principal_login_is_refused(
    cli, kind: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = cli([], account=(0, az_account(kind) if kind else {"id": SUB, "tenantId": TENANT}))
    assert cloud.main(AZ_OP) == cloud.EXIT_POLICY
    assert "az logout" in capsys.readouterr().err
    assert not fake.ran_operation()


@pytest.mark.parametrize("name", cloud.AZURE_SERVICE_PRINCIPAL_FILES)
def test_azure_stored_service_principal_is_refused_unread(
    cli, home: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = cloud.provider_dir("azure", home)
    folder.mkdir(parents=True)
    (folder / name).write_text(json.dumps([{"client_secret": FAKE_SECRET}]), encoding="utf-8")
    fake = cli([])
    assert cloud.main(AZ_OP) == cloud.EXIT_POLICY
    err = capsys.readouterr().err
    assert FAKE_SECRET not in err
    assert fake.calls == []


# --------------------------------------------------------------------------- #
# A failed call names the login command
# --------------------------------------------------------------------------- #


def test_failed_call_names_the_login_command(
    cli, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cli([])
    monkeypatch.setattr(cloud, "SESSION_CHECKS", {})

    def failing(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, 1, b"", b"ERROR: Reauthentication required.\n")

    monkeypatch.setattr(cloud.subprocess, "run", failing)
    assert cloud.main(GCP_OP) == cloud.EXIT_COMMAND
    err = capsys.readouterr().err
    assert "Reauthentication required" in err
    assert "gcloud auth login" in err
