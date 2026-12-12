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
"""
The repository settings operations (`ops_repo_settings`).

Each operation runs through the dispatcher's own validation, build and
dispatch steps against a stand-in for `gh` that answers from recorded GitHub
REST responses (`recorded/repo-settings.json`) and applies the operation's
`--jq` filter with `jq`, as `gh` would. The refusal tests check that no
parameter can re-aim, widen or reshape a call, and that a ruleset or
environment document outside its allowed shape never reaches the API.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, ops, ops_repo_settings

RECORDED: dict[str, Any] = json.loads((Path(__file__).parent / "recorded" / "repo-settings.json").read_text())

#: The real `subprocess.run`, kept before any test patches it: the stand-in runs `jq` with it.
_REAL_RUN = subprocess.run

READS = (
    "ruleset-list",
    "ruleset-get",
    "branch-protection-get",
    "environment-list",
    "environment-get",
    "environment-branch-policies",
    "secret-names",
    "environment-secret-names",
    "variable-names",
    "environment-variable-names",
    "actions-permissions",
    "actions-selected-actions",
    "actions-workflow-permissions",
    "actions-fork-pr-approval",
    "repo-settings",
    "immutable-releases",
    "dependabot-alerts-status",
    "repo-viewer-permissions",
)
WRITES = (
    "ruleset-create",
    "environment-put",
    "environment-branch-policy-add",
    "repo-set-pr-option",
    "actions-restrict-workflow-permissions",
    "repo-enable-security-feature",
)

POLICY = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[callers]
"repo-hardening-audit" = {reads}
"repo-hardening-apply" = {writes}
"""

RULESET = {
    "name": "release tags",
    "target": "tag",
    "enforcement": "active",
    "bypass_actors": [{"actor_id": 4, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
    "rules": [{"type": "deletion"}, {"type": "update"}],
}
ENVIRONMENT = {
    "wait_timer": 30,
    "prevent_self_review": True,
    "reviewers": [{"type": "User", "id": 1001}],
    "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
}


@pytest.fixture()
def cfg_path(tmp_path: Path) -> Path:
    ws = tmp_path / "scratch"
    ws.mkdir(mode=0o700)
    path = tmp_path / "config.toml"
    path.write_text(
        POLICY.format(workspace=ws, reads=json.dumps(list(READS)), writes=json.dumps(list(WRITES)))
    )
    return path


@pytest.fixture()
def policy(cfg_path: Path) -> config.Config:
    return config.load(cfg_path)


class FakeGh:
    """Stands in for `gh api`: answers from the recorded responses, applying `--jq` with `jq`."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], bytes | None]] = []

    def __call__(self, command: list[str], check: bool = False, input: bytes | None = None, **kw: Any) -> Any:
        self.calls.append((list(command), input))
        assert command[:2] == ["gh", "api"], command
        method, path, jq = "GET", None, None
        rest = iter(command[2:])
        for arg in rest:
            if arg == "--method":
                method = next(rest)
            elif arg == "--jq":
                jq = next(rest)
            elif arg in ("-f", "-F", "--input"):
                next(rest)
            elif arg == "--paginate":
                continue
            elif path is None:
                path = arg.split("?", 1)[0]
        key = path if method == "GET" else f"{method} {path}"
        if key not in RECORDED:
            # gh prints the API error and exits 1, as for a 404.
            sys.stderr.write(f"gh: Not Found (HTTP 404) {key}\n")
            return subprocess.CompletedProcess(command, 1, stdout=b"")
        response = RECORDED[key]
        out = b"" if response is None else json.dumps(response).encode()
        if jq is not None and response is not None:
            out = _REAL_RUN(["jq", "-r", "-c", jq], input=out, capture_output=True, check=True).stdout
        if kw.get("stdout") == subprocess.PIPE:
            return subprocess.CompletedProcess(command, 0, stdout=out)
        sys.stdout.write(out.decode())
        return subprocess.CompletedProcess(command, 0)


@pytest.fixture()
def gh(monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    if shutil.which("jq") is None:  # pragma: no cover - jq ships on every CI runner
        pytest.skip("jq is needed to apply the recorded responses' --jq filters")
    fake = FakeGh()
    monkeypatch.setattr(cli.subprocess, "run", fake)
    return fake


def _run(policy: config.Config, name: str, *values: str, save: str | None = None) -> int:
    """Validate, build and dispatch one operation, as `cli.main` does once the policy is approved."""
    op = ops.resolve(name)
    params, body = cli._validate_params(op, list(values), policy)
    command = cli.build_argv(op, params, policy)
    return cli._dispatch(op, command, params, body, argparse.Namespace(dry_run=False, save=save), policy)


def _argv(policy: config.Config, name: str, *values: str) -> list[str]:
    op = ops.resolve(name)
    params, _ = cli._validate_params(op, list(values), policy)
    built = cli.build_argv(op, params, policy)
    assert isinstance(built, list)
    return built


def _document(policy: config.Config, name: str, content: object) -> str:
    path = policy.workspace / name
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return str(path)


# --- the catalogue ------------------------------------------------------------


def test_the_module_registers_every_operation_with_the_right_kind() -> None:
    for name in READS:
        assert name in ops.OPS and not ops.OPS[name].writes, name
    for name in WRITES:
        assert name in ops.OPS and ops.OPS[name].writes, name


def test_no_operation_takes_a_repository(policy: config.Config) -> None:
    for name in READS + WRITES:
        assert not {"repo", "owner", "repository"} & set(ops.OPS[name].params), name


SAMPLE = {
    "ruleset_id": "42",
    "branch": "main",
    "environment": "production",
    "pattern": "release/*",
    "pattern_type": "branch",
    "setting": "allow_auto_merge",
    "enabled": "true",
    "feature": "secret_scanning",
}


def test_every_operation_addresses_the_policy_upstream_only(policy: config.Config) -> None:
    ruleset = _document(policy, "ruleset.json", RULESET)
    environment = _document(policy, "environment.json", ENVIRONMENT)
    for name in READS + WRITES:
        op = ops.OPS[name]
        body = ruleset if name.startswith("ruleset") else environment
        values = [body if p in op.body_files else SAMPLE[p] for p in op.params]
        argv = _argv(policy, name, *values)
        paths = [a for a in argv if a.startswith("repos/")]
        assert len(paths) == 1, (name, argv)
        assert paths[0] == "repos/acme/product" or paths[0].startswith("repos/acme/product/"), (name, argv)


# --- reads, against recorded responses -----------------------------------------


@pytest.mark.parametrize(
    ("name", "values", "expected"),
    [
        ("ruleset-list", (), RECORDED["repos/acme/product/rulesets"]),
        ("ruleset-get", ("42",), RECORDED["repos/acme/product/rulesets/42"]),
        ("branch-protection-get", ("main",), RECORDED["repos/acme/product/branches/main/protection"]),
        ("environment-get", ("production",), RECORDED["repos/acme/product/environments/production"]),
        ("actions-permissions", (), RECORDED["repos/acme/product/actions/permissions"]),
        (
            "actions-selected-actions",
            (),
            RECORDED["repos/acme/product/actions/permissions/selected-actions"],
        ),
        (
            "actions-workflow-permissions",
            (),
            {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False},
        ),
        ("actions-fork-pr-approval", (), {"approval_policy": "all_external_contributors"}),
        ("immutable-releases", (), {"enabled": True, "enforced_by_owner": False}),
        (
            "repo-viewer-permissions",
            (),
            {"admin": True, "maintain": True, "push": True, "triage": True, "pull": True},
        ),
    ],
)
def test_object_reads_print_the_api_answer(
    policy: config.Config,
    gh: FakeGh,
    capsys: pytest.CaptureFixture[str],
    name: str,
    values: tuple[str, ...],
    expected: object,
) -> None:
    assert _run(policy, name, *values) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out) == expected
    ((argv, stdin),) = gh.calls
    assert "--method" not in argv and stdin is None


def test_repo_settings_projects_merge_options_and_security_features(
    policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(policy, "repo-settings") == cli.EXIT_OK
    settings = json.loads(capsys.readouterr().out)
    assert set(settings) == {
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
    }
    assert settings["allow_merge_commit"] is False
    assert settings["delete_branch_on_merge"] is True
    assert settings["security_and_analysis"]["secret_scanning_push_protection"] == {"status": "enabled"}


def test_environment_reads_print_one_json_line_each(
    policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(policy, "environment-list") == cli.EXIT_OK
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [env["name"] for env in lines] == ["production", "staging"]
    assert lines[0]["deployment_branch_policy"] == {
        "protected_branches": False,
        "custom_branch_policies": True,
    }

    assert _run(policy, "environment-branch-policies", "production") == cli.EXIT_OK
    policies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(p["name"], p["type"]) for p in policies] == [("main", "branch"), ("v*", "tag")]


@pytest.mark.parametrize(
    ("name", "values", "names"),
    [
        ("secret-names", (), ["PYPI_TOKEN", "SLACK_WEBHOOK"]),
        ("environment-secret-names", ("production",), ["DEPLOY_KEY"]),
        ("variable-names", (), ["BUILD_IMAGE", "REGION"]),
        ("environment-variable-names", ("production",), ["TARGET_URL"]),
    ],
)
def test_name_reads_print_names_and_never_a_value(
    policy: config.Config,
    gh: FakeGh,
    capsys: pytest.CaptureFixture[str],
    name: str,
    values: tuple[str, ...],
    names: list[str],
) -> None:
    assert _run(policy, name, *values) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.splitlines() == names
    assert "sample-variable-value" not in out and "created_at" not in out
    ((argv, _),) = gh.calls
    assert "--paginate" in argv


def test_dependabot_alerts_status_is_its_exit_code(
    policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(policy, "dependabot-alerts-status") == cli.EXIT_OK
    assert capsys.readouterr().out == ""
    monkeypatch.delitem(RECORDED, "repos/acme/product/vulnerability-alerts")
    assert _run(policy, "dependabot-alerts-status") == cli.EXIT_COMMAND


def test_a_branch_without_protection_fails_the_read(policy: config.Config, gh: FakeGh) -> None:
    assert _run(policy, "branch-protection-get", "develop") == cli.EXIT_COMMAND


def test_a_read_can_be_saved(policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    saved = policy.workspace / "saved"
    saved.mkdir(mode=0o700)
    (saved / ops.SAVE_MARKER).touch()
    assert _run(policy, "ruleset-get", "42", save="ruleset-42.json") == cli.EXIT_OK
    assert json.loads((saved / "ruleset-42.json").read_text()) == RECORDED["repos/acme/product/rulesets/42"]
    assert json.loads(capsys.readouterr().out)["saved"].endswith("ruleset-42.json")


# --- writes, against recorded responses ----------------------------------------


def test_ruleset_create_sends_the_checked_document_on_stdin(
    policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    body = _document(policy, "ruleset.json", RULESET)
    sent = Path(body).read_bytes()
    assert _run(policy, "ruleset-create", body) == cli.EXIT_OK
    ((argv, stdin),) = gh.calls
    assert argv == ["gh", "api", "--method", "POST", "repos/acme/product/rulesets", "--input", "-"]
    assert stdin == sent
    assert json.loads(capsys.readouterr().out)["id"] == 43


def test_environment_put_sends_the_checked_document_on_stdin(policy: config.Config, gh: FakeGh) -> None:
    body = _document(policy, "environment.json", ENVIRONMENT)
    assert _run(policy, "environment-put", "production", body) == cli.EXIT_OK
    ((argv, stdin),) = gh.calls
    assert argv == [
        "gh",
        "api",
        "--method",
        "PUT",
        "repos/acme/product/environments/production",
        "--input",
        "-",
    ]
    assert json.loads(stdin or b"") == ENVIRONMENT


def test_an_environment_limited_to_protected_branches_is_accepted() -> None:
    document = {
        **ENVIRONMENT,
        "deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": False},
    }
    ops_repo_settings.check_environment(json.dumps(document).encode())


@pytest.mark.parametrize("pattern", ["main", "release/*", "v*-stable", "v*", "release-1.2.x", "2026*"])
def test_branch_policy_add_takes_a_pattern_with_a_literal_prefix(
    policy: config.Config, gh: FakeGh, capsys: pytest.CaptureFixture[str], pattern: str
) -> None:
    assert _run(policy, "environment-branch-policy-add", "production", pattern, "branch") == cli.EXIT_OK
    ((argv, _),) = gh.calls
    assert argv == [
        "gh",
        "api",
        "--method",
        "POST",
        "repos/acme/product/environments/production/deployment-branch-policies",
        "-f",
        f"name={pattern}",
        "-f",
        "type=branch",
    ]
    assert json.loads(capsys.readouterr().out)["type"] == "branch"


ALLOWED_PR_OPTIONS = [
    ("allow_auto_merge", "true"),
    ("allow_auto_merge", "false"),
    ("allow_merge_commit", "true"),
    ("allow_merge_commit", "false"),
    ("allow_squash_merge", "true"),
    ("allow_squash_merge", "false"),
    ("allow_rebase_merge", "true"),
    ("allow_rebase_merge", "false"),
    ("allow_update_branch", "true"),
    ("delete_branch_on_merge", "true"),
]


@pytest.mark.parametrize(("setting", "value"), ALLOWED_PR_OPTIONS)
def test_pr_options_send_one_allowed_boolean(
    policy: config.Config, gh: FakeGh, setting: str, value: str
) -> None:
    assert _run(policy, "repo-set-pr-option", setting, value) == cli.EXIT_OK
    ((argv, _),) = gh.calls
    assert argv == ["gh", "api", "--method", "PATCH", "repos/acme/product", "-F", f"{setting}={value}"]


def test_the_allowed_pr_options_are_exactly_the_table() -> None:
    table = {(key, value) for key, values in ops_repo_settings.PR_OPTIONS.items() for value in values}
    assert table == set(ALLOWED_PR_OPTIONS)


def test_restrict_workflow_permissions_takes_no_parameter(policy: config.Config, gh: FakeGh) -> None:
    assert ops.OPS["actions-restrict-workflow-permissions"].params == ()
    assert _run(policy, "actions-restrict-workflow-permissions") == cli.EXIT_OK
    ((argv, _),) = gh.calls
    assert argv == [
        "gh",
        "api",
        "--method",
        "PUT",
        "repos/acme/product/actions/permissions/workflow",
        "-f",
        "default_workflow_permissions=read",
        "-F",
        "can_approve_pull_request_reviews=false",
    ]


@pytest.mark.parametrize(
    ("feature", "expected"),
    [
        (
            "secret_scanning",
            [
                "--method",
                "PATCH",
                "repos/acme/product",
                "-f",
                "security_and_analysis[secret_scanning][status]=enabled",
            ],
        ),
        (
            "secret_scanning_push_protection",
            [
                "--method",
                "PATCH",
                "repos/acme/product",
                "-f",
                "security_and_analysis[secret_scanning_push_protection][status]=enabled",
            ],
        ),
        ("dependabot_alerts", ["--method", "PUT", "repos/acme/product/vulnerability-alerts"]),
    ],
)
def test_security_features_are_only_turned_on(
    policy: config.Config, gh: FakeGh, feature: str, expected: list[str]
) -> None:
    assert _run(policy, "repo-enable-security-feature", feature) == cli.EXIT_OK
    ((argv, _),) = gh.calls
    assert argv == ["gh", "api", *expected]


# --- no write can loosen the repository ----------------------------------------


def test_no_write_updates_or_deletes_and_none_sends_a_disabled_status(policy: config.Config) -> None:
    """The writes only add or tighten: no ruleset update, no DELETE, no `disabled` status."""
    assert "ruleset-update" not in ops.OPS
    assert "repo-set-security-feature" not in ops.OPS
    assert "actions-set-workflow-permissions" not in ops.OPS
    ruleset = _document(policy, "ruleset.json", RULESET)
    environment = _document(policy, "environment.json", ENVIRONMENT)
    for name in WRITES:
        op = ops.OPS[name]
        validators = op.validators
        choices: list[list[str]] = []
        for p in op.params:
            if p in op.body_files:
                choices.append([ruleset if name.startswith("ruleset") else environment])
            elif p == "setting":
                choices.append(list(ops_repo_settings.PR_OPTIONS))
            elif p == "enabled":
                choices.append(["true", "false"])
            elif p == "feature":
                choices.append(list(ops_repo_settings.SECURITY_FEATURES))
            else:
                choices.append([SAMPLE[p]])
            assert p in validators or p in op.body_files, (name, p)
        combos: list[list[str]] = [[]]
        for options in choices:
            combos = [[*c, o] for c in combos for o in options]
        for values in combos:
            try:
                argv = _argv(policy, name, *values)
            except ops.ParamError:
                continue
            assert "DELETE" not in argv, (name, argv)
            assert not any(a.endswith("=disabled") for a in argv), (name, argv)
            assert "default_workflow_permissions=write" not in argv, (name, argv)


@pytest.mark.parametrize(
    ("setting", "value"),
    [("allow_update_branch", "false"), ("delete_branch_on_merge", "false")],
)
def test_pr_options_refuse_every_loosening_value(policy: config.Config, setting: str, value: str) -> None:
    with pytest.raises(ops.ParamError, match="refused"):
        _argv(policy, "repo-set-pr-option", setting, value)


@pytest.mark.parametrize(
    "values",
    [
        ("secret_scanning", "disabled"),
        ("dependabot_alerts", "disabled"),
        ("secret_scanning_push_protection",),
    ],
)
def test_security_features_refuse_a_status_parameter(policy: config.Config, values: tuple[str, ...]) -> None:
    if len(values) == 1:
        # The one-parameter form is the valid call; a status is never a second parameter.
        assert _argv(policy, "repo-enable-security-feature", *values)
        return
    with pytest.raises(ops.ParamError, match="takes 1 parameter"):
        _argv(policy, "repo-enable-security-feature", *values)


@pytest.mark.parametrize("values", [("write", "false"), ("read", "true"), ("write",)])
def test_workflow_permissions_take_no_value_that_could_widen_them(
    policy: config.Config, values: tuple[str, ...]
) -> None:
    with pytest.raises(ops.ParamError, match="takes 0 parameter"):
        _argv(policy, "actions-restrict-workflow-permissions", *values)


@pytest.mark.parametrize("enforcement", ["disabled", "evaluate"])
def test_a_ruleset_that_is_not_active_is_refused(policy: config.Config, gh: FakeGh, enforcement: str) -> None:
    body = _document(policy, "ruleset.json", {**RULESET, "enforcement": enforcement})
    with pytest.raises(ops.ParamError, match="must be 'active'"):
        _run(policy, "ruleset-create", body)
    assert gh.calls == []


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"prevent_self_review": False}, "prevent_self_review must be true"),
        ({"prevent_self_review": None}, "prevent_self_review must be true"),
        ({"reviewers": []}, "1 to 6"),
        ({"reviewers": None}, "1 to 6"),
        ({"deployment_branch_policy": None}, "null would let any branch deploy"),
        (
            {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": False}},
            "exactly one",
        ),
    ],
)
def test_environment_documents_that_loosen_protection_are_refused(
    policy: config.Config, gh: FakeGh, change: dict[str, object], match: str
) -> None:
    body = _document(policy, "environment.json", {**ENVIRONMENT, **change})
    with pytest.raises(ops.ParamError, match=match):
        _run(policy, "environment-put", "production", body)
    assert gh.calls == []


@pytest.mark.parametrize("key", sorted(ops_repo_settings.ENVIRONMENT_KEYS))
def test_an_environment_document_missing_any_key_is_refused(
    policy: config.Config, gh: FakeGh, key: str
) -> None:
    body = _document(policy, "environment.json", {k: v for k, v in ENVIRONMENT.items() if k != key})
    with pytest.raises(ops.ParamError, match="every key is required"):
        _run(policy, "environment-put", "production", body)
    assert gh.calls == []


@pytest.mark.parametrize("pattern", ["*", "**", "*/*", "*-release", "**/main", "*main"])
def test_branch_patterns_starting_with_a_wildcard_are_refused(policy: config.Config, pattern: str) -> None:
    with pytest.raises(ops.ParamError, match="literal letter or digit"):
        _argv(policy, "environment-branch-policy-add", "production", pattern, "branch")


# --- refusals: entry points and grants ----------------------------------------


@pytest.mark.parametrize("name", WRITES)
def test_the_read_entry_point_refuses_every_write(
    cfg_path: Path, policy: config.Config, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    op = ops.OPS[name]
    values = [_document(policy, "doc.json", RULESET) if p in op.body_files else SAMPLE[p] for p in op.params]
    argv = ["--caller", "repo-hardening-apply", "--config", str(cfg_path), "--dry-run", name, *values]
    assert cli.main(argv, read_only=True) == cli.EXIT_POLICY
    assert "read-only dispatcher" in capsys.readouterr().err


@pytest.mark.parametrize("name", WRITES)
def test_the_procedure_entry_point_refuses_every_write(
    cfg_path: Path, policy: config.Config, name: str
) -> None:
    op = ops.OPS[name]
    values = [_document(policy, "doc.json", RULESET) if p in op.body_files else SAMPLE[p] for p in op.params]
    argv = ["--caller", "repo-hardening-apply", "--config", str(cfg_path), "--dry-run", name, *values]
    assert cli.main(argv, tracker_only=True) == cli.EXIT_POLICY


def test_a_caller_without_the_grant_is_refused(cfg_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--caller", "repo-hardening-audit", "--config", str(cfg_path), "--dry-run"]
    assert cli.main([*argv, "repo-set-pr-option", "allow_auto_merge", "true"]) == cli.EXIT_POLICY
    assert "not permitted" in capsys.readouterr().err
    argv = ["--caller", "repo-hardening-apply", "--config", str(cfg_path), "--dry-run"]
    assert cli.main([*argv, "secret-names"], read_only=True) == cli.EXIT_POLICY


def test_a_dry_run_prints_the_argv_and_sends_nothing(
    cfg_path: Path, gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--caller", "repo-hardening-apply", "--config", str(cfg_path), "--dry-run"]
    assert cli.main([*argv, "repo-set-pr-option", "delete_branch_on_merge", "true"]) == cli.EXIT_OK
    assert capsys.readouterr().out.strip() == (
        "gh api --method PATCH repos/acme/product -F delete_branch_on_merge=true"
    )
    assert gh.calls == []


def test_a_dry_run_of_a_loosening_value_is_refused_too(
    cfg_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--caller", "repo-hardening-apply", "--config", str(cfg_path), "--dry-run"]
    assert cli.main([*argv, "repo-set-pr-option", "delete_branch_on_merge", "false"]) == cli.EXIT_POLICY
    assert "refused" in capsys.readouterr().err


# --- refusals: parameters ------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("ruleset-get", ("42/../../other",)),
        ("ruleset-get", ("abc",)),
        ("ruleset-get", ("-1",)),
        ("branch-protection-get", ("main/../../x",)),
        ("branch-protection-get", ("--paginate",)),
        ("environment-get", ("..",)),
        ("environment-get", ("prod/../../x",)),
        ("environment-get", ("prod uction",)),
        ("environment-get", ("prod/x",)),
        ("environment-get", ("-production",)),
        ("environment-get", ("",)),
        ("environment-secret-names", ("a" * 101,)),
        ("environment-branch-policy-add", ("production", "release/../x", "branch")),
        ("environment-branch-policy-add", ("production", "release//x", "branch")),
        ("environment-branch-policy-add", ("production", "re lease", "branch")),
        ("environment-branch-policy-add", ("production", "main", "commit")),
        ("repo-set-pr-option", ("private", "true")),
        ("repo-set-pr-option", ("archived", "true")),
        ("repo-set-pr-option", ("name", "true")),
        ("repo-set-pr-option", ("allow_auto_merge", "yes")),
        ("repo-set-pr-option", ("allow_auto_merge", "True")),
        ("repo-enable-security-feature", ("advanced_security",)),
        ("repo-enable-security-feature", ("dependabot_security_updates",)),
        ("ruleset-list", ("extra",)),
        ("repo-settings", ("acme/other",)),
    ],
)
def test_malformed_parameters_are_refused(policy: config.Config, name: str, values: tuple[str, ...]) -> None:
    with pytest.raises(ops.ParamError):
        _argv(policy, name, *values)


def test_a_document_outside_the_workspace_is_refused(policy: config.Config, tmp_path: Path) -> None:
    outside = tmp_path / "ruleset.json"
    outside.write_text(json.dumps(RULESET))
    with pytest.raises(ops.ParamError, match="workspace"):
        _argv(policy, "ruleset-create", str(outside))


def _without(key: str) -> dict[str, object]:
    return {k: v for k, v in RULESET.items() if k != key}


@pytest.mark.parametrize(
    ("document", "match"),
    [
        ("not json", "not valid UTF-8 JSON"),
        ("[]", "JSON object"),
        ('"a string"', "JSON object"),
        (_without("name"), "required keys"),
        (_without("target"), "required keys"),
        (_without("enforcement"), "required keys"),
        (_without("rules"), "required keys"),
        ({**RULESET, "id": 42}, "does not take"),
        ({**RULESET, "source": "other/repo"}, "does not take"),
        ({**RULESET, "name": ""}, "name"),
        ({**RULESET, "name": "two\nlines"}, "name"),
        ({**RULESET, "target": "repository"}, "target"),
        ({**RULESET, "enforcement": "on"}, "enforcement"),
        ({**RULESET, "rules": {"type": "deletion"}}, "rules"),
        ({**RULESET, "rules": [{"parameters": {}}]}, "rules"),
        ({**RULESET, "conditions": []}, "conditions"),
        ({**RULESET, "bypass_actors": {}}, "bypass_actors"),
        ({**RULESET, "bypass_actors": ["RepositoryRole"]}, "bypass_actors"),
        (
            {**RULESET, "bypass_actors": [{"actor_id": 9, "actor_type": "Team", "bypass_mode": "always"}]},
            "Team",
        ),
        (
            {**RULESET, "bypass_actors": [{"actor_id": 9, "actor_type": "User", "bypass_mode": "always"}]},
            "User",
        ),
        ({**RULESET, "bypass_actors": [{"actor_id": 9, "bypass_mode": "always"}]}, "None"),
        (
            {**RULESET, "bypass_actors": [{"actor_id": "4", "actor_type": "RepositoryRole"}]},
            "actor_id",
        ),
        (
            {**RULESET, "bypass_actors": [{"actor_id": True, "actor_type": "RepositoryRole"}]},
            "actor_id",
        ),
        (
            {
                **RULESET,
                "bypass_actors": [{"actor_id": 4, "actor_type": "RepositoryRole", "bypass_mode": "never"}],
            },
            "bypass_mode",
        ),
        (
            {**RULESET, "bypass_actors": [{"actor_id": 4, "actor_type": "RepositoryRole", "login": "alice"}]},
            "unexpected keys",
        ),
    ],
)
def test_ruleset_documents_outside_the_shape_are_refused(
    policy: config.Config, gh: FakeGh, document: object, match: str
) -> None:
    body = _document(policy, "ruleset.json", document)
    with pytest.raises(ops.ParamError, match=match):
        _run(policy, "ruleset-create", body)
    assert gh.calls == []


def test_every_allowed_bypass_actor_type_passes() -> None:
    for actor_type in sorted(ops_repo_settings.BYPASS_ACTOR_TYPES):
        actors = [{"actor_id": None if actor_type == "OrganizationAdmin" else 1, "actor_type": actor_type}]
        ops_repo_settings.check_ruleset(json.dumps({**RULESET, "bypass_actors": actors}).encode())


def test_an_oversized_document_is_refused() -> None:
    padded = {**RULESET, "rules": [{"type": "deletion", "parameters": {"x": "a" * 300_000}}]}
    with pytest.raises(ops.ParamError, match="larger than"):
        ops_repo_settings.check_ruleset(json.dumps(padded).encode())


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"name": "other"}, "does not take"),
        ({"can_admins_bypass": True}, "does not take"),
        ({"wait_timer": 43201}, "wait_timer"),
        ({"wait_timer": -1}, "wait_timer"),
        ({"wait_timer": True}, "wait_timer"),
        ({"wait_timer": "30"}, "wait_timer"),
        ({"wait_timer": None}, "wait_timer"),
        ({"prevent_self_review": "true"}, "prevent_self_review"),
        ({"reviewers": [{"type": "User", "id": n} for n in range(1, 8)]}, "1 to 6"),
        ({"reviewers": {"type": "User", "id": 1}}, "reviewers"),
        ({"reviewers": [{"type": "Organization", "id": 1}]}, "reviewers"),
        ({"reviewers": [{"type": "User", "id": "1001"}]}, "reviewers"),
        ({"reviewers": [{"type": "User", "id": 0}]}, "reviewers"),
        ({"reviewers": [{"type": "User", "id": 1, "login": "alice"}]}, "reviewers"),
        ({"deployment_branch_policy": {"protected_branches": True}}, "deployment_branch_policy"),
        (
            {"deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": True}},
            "exactly one",
        ),
        (
            {"deployment_branch_policy": {"protected_branches": "yes", "custom_branch_policies": False}},
            "deployment_branch_policy",
        ),
    ],
)
def test_environment_documents_outside_the_shape_are_refused(
    policy: config.Config, gh: FakeGh, change: dict[str, object], match: str
) -> None:
    body = _document(policy, "environment.json", {**ENVIRONMENT, **change})
    with pytest.raises(ops.ParamError, match=match):
        _run(policy, "environment-put", "production", body)
    assert gh.calls == []


def test_a_non_object_environment_document_is_refused(policy: config.Config) -> None:
    with pytest.raises(ops.ParamError, match="JSON object"):
        _run(policy, "environment-put", "production", _document(policy, "environment.json", "[]"))
