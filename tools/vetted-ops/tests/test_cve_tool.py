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
"""The Vulnogram CVE-tool operations: fixed argv, stdin record, scrubbed env."""

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, cve_tool, ops

POLICY = """\
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[values]
pmcs = ["airflow"]

[callers]
"security-cve-allocate" = ["cve-record-fetch", "cve-record-update", "cve-allocate"]
"""

CVE = "CVE-2026-12345"


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "scratch"
    ws.mkdir()
    ws.chmod(0o700)
    return ws


@pytest.fixture()
def policy_path(tmp_path: Path, workspace: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(POLICY.format(workspace=workspace))
    return path


@pytest.fixture()
def policy(policy_path: Path) -> config.Config:
    return config.load(policy_path)


def _prefix() -> list[str]:
    return [cve_tool.uv_executable(), "run", "--quiet", "--directory", str(cve_tool.tool_dir())]


def test_the_client_is_the_one_shipped_beside_vetted_ops() -> None:
    """From the source tree the client is the sibling tools/cve-tool-vulnogram/oauth-api."""
    here = Path(cve_tool.__file__).resolve()
    assert cve_tool.tool_dir() == here.parents[3] / "cve-tool-vulnogram" / "oauth-api"
    assert (cve_tool.tool_dir() / "pyproject.toml").is_file()


def test_fetch_runs_the_record_fetch_command_with_only_the_pmc_and_id(policy: config.Config) -> None:
    op = ops.resolve("cve-record-fetch")
    assert not op.writes
    params, body = cli._validate_params(op, ["airflow", CVE], policy)
    assert body is None
    assert cli.build_argv(op, params, policy) == [
        *_prefix(),
        "vulnogram-api-record-fetch",
        "--pmc",
        "airflow",
        "--cve-id",
        CVE,
    ]


def test_update_pipes_the_validated_record_on_stdin(policy: config.Config, workspace: Path) -> None:
    """The client reads `-`, so the bytes vetted-ops read are the bytes pushed."""
    record = workspace / "cve.json"
    content = json.dumps({"dataType": "CVE_RECORD", "cveMetadata": {"cveId": CVE}})
    record.write_text(content)
    op = ops.resolve("cve-record-update")
    assert op.writes
    params, body = cli._validate_params(op, ["airflow", CVE, str(record)], policy)
    assert body == content.encode()
    assert cli.build_argv(op, params, policy) == [
        *_prefix(),
        "vulnogram-api-record-update",
        "--pmc",
        "airflow",
        "--cve-id",
        CVE,
        "--json-file",
        "-",
        "--no-promote-to-public",
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('{"cveMetadata": {"cveId": "CVE-2026-99999"}}', "is for 'CVE-2026-99999', not the target"),
        ('{"dataType": "CVE_RECORD"}', "has no cveMetadata.cveId"),
        ('{"cveMetadata": {"cveId": 12345}}', "has no cveMetadata.cveId"),
        (json.dumps({"go": "x", "cveMetadata": {"cveId": CVE}}), "top-level key"),
        ("[1, 2]", "not a JSON object"),
        ("not json", "not UTF-8 JSON"),
    ],
)
def test_update_refuses_a_record_for_another_id_or_a_request_envelope(
    policy: config.Config, workspace: Path, content: str, message: str
) -> None:
    """The client posts to --cve-id whatever the document says, so the ids must agree."""
    record = workspace / "cve.json"
    record.write_text(content)
    with pytest.raises(ops.ParamError, match=message):
        cli._validate_params(ops.resolve("cve-record-update"), ["airflow", CVE, str(record)], policy)


@pytest.mark.parametrize("variant", [CVE.lower(), f" {CVE}", f"{CVE} ", f"{CVE}\n"])
def test_the_record_id_must_match_exactly(policy: config.Config, workspace: Path, variant: str) -> None:
    """Vulnogram can act on the document's own id, so a near-match is a different id."""
    record = workspace / "cve.json"
    record.write_text(json.dumps({"cveMetadata": {"cveId": variant}}))
    with pytest.raises(ops.ParamError, match="not the target"):
        cli._validate_params(ops.resolve("cve-record-update"), ["airflow", CVE, str(record)], policy)


def test_update_refuses_a_record_outside_the_workspace(policy: config.Config, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.json"
    outside.write_text("{}")
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve("cve-record-update"), ["airflow", CVE, str(outside)], policy)


def test_allocate_reads_its_title_from_a_workspace_file(policy: config.Config, workspace: Path) -> None:
    title = workspace / "title.txt"
    title.write_text("Config API: section aliases bypass masking\n")
    op = ops.resolve("cve-allocate")
    assert op.writes
    params, _ = cli._validate_params(op, ["airflow", str(title)], policy)
    assert cli.build_argv(op, params, policy) == [
        *_prefix(),
        "vulnogram-api-allocate",
        "--pmc",
        "airflow",
        "--title",
        "Config API: section aliases bypass masking",
    ]


def test_an_inline_title_is_refused_as_a_title_not_a_body(policy: config.Config, workspace: Path) -> None:
    """The title travels as a file; passing the title text says so, never "body file"."""
    with pytest.raises(ops.ParamError) as refused:
        cli._validate_params(
            ops.resolve("cve-allocate"), ["airflow", "Config API: section aliases bypass masking"], policy
        )
    message = str(refused.value)
    assert "body" not in message
    assert message.startswith("title file must live under the workspace")
    assert "not the title itself" in message
    assert str(workspace / "title.txt") in message


@pytest.mark.parametrize("name", ["missing.txt", "../outside.txt"])
def test_a_bad_title_path_is_named_as_a_title_file(policy: config.Config, workspace: Path, name: str) -> None:
    with pytest.raises(ops.ParamError, match=r"^title file ") as refused:
        cli._validate_params(ops.resolve("cve-allocate"), ["airflow", str(workspace / name)], policy)
    assert "body" not in str(refused.value)
    assert "not the title itself" not in str(refused.value)


@pytest.mark.parametrize(
    "bad", ["CVE-2026-1", "cve-2026-12345", "CVE-2026-12345 --allow-state-downgrade", "--credentials"]
)
def test_a_malformed_cve_id_never_reaches_the_client(policy: config.Config, bad: str) -> None:
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve("cve-record-fetch"), ["airflow", bad], policy)


@pytest.mark.parametrize("bad", ["Airflow", "airflow --credentials", "--credentials", "../x", ""])
@pytest.mark.parametrize("name", ["cve-allocate", "cve-record-fetch", "cve-record-update"])
def test_a_malformed_pmc_never_reaches_the_client(
    policy: config.Config, workspace: Path, bad: str, name: str
) -> None:
    title = workspace / "title.txt"
    title.write_text("A title\n")
    record = workspace / "cve.json"
    record.write_text(json.dumps({"cveMetadata": {"cveId": CVE}}))
    rest = {"cve-allocate": [str(title)], "cve-record-fetch": [CVE], "cve-record-update": [CVE, str(record)]}[
        name
    ]
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve(name), [bad, *rest], policy)


def _pmc_args(name: str, workspace: Path) -> list[str]:
    """The arguments after the PMC for one of the three Vulnogram operations."""
    title = workspace / "title.txt"
    title.write_text("A title\n")
    record = workspace / "cve.json"
    record.write_text(json.dumps({"cveMetadata": {"cveId": CVE}}))
    return {"cve-allocate": [str(title)], "cve-record-fetch": [CVE], "cve-record-update": [CVE, str(record)]}[
        name
    ]


_PMC_OPS = ["cve-allocate", "cve-record-fetch", "cve-record-update"]


@pytest.mark.parametrize("name", _PMC_OPS)
def test_a_pmc_the_policy_does_not_list_is_refused(policy: config.Config, workspace: Path, name: str) -> None:
    """A session can never use another PMC's stored token, however well-formed its name."""
    with pytest.raises(ops.ParamError, match="not one of the configured values"):
        cli._validate_params(ops.resolve(name), ["magpie", *_pmc_args(name, workspace)], policy)


@pytest.mark.parametrize("name", _PMC_OPS)
def test_a_listed_pmc_is_accepted(policy: config.Config, workspace: Path, name: str) -> None:
    params, _ = cli._validate_params(ops.resolve(name), ["airflow", *_pmc_args(name, workspace)], policy)
    assert params["pmc"] == "airflow"


@pytest.mark.parametrize("name", _PMC_OPS)
def test_a_policy_without_pmcs_refuses_the_vulnogram_operations(
    tmp_path: Path, workspace: Path, name: str
) -> None:
    path = tmp_path / "no-pmcs.toml"
    path.write_text(POLICY.format(workspace=workspace).replace('[values]\npmcs = ["airflow"]\n', ""))
    bare = config.load(path)
    with pytest.raises(config.ConfigError, match="'pmcs'"):
        cli._validate_params(ops.resolve(name), ["airflow", *_pmc_args(name, workspace)], bare)


@pytest.mark.parametrize("name", _PMC_OPS)
def test_a_listed_value_that_is_no_pmc_name_is_still_refused(
    tmp_path: Path, workspace: Path, name: str
) -> None:
    path = tmp_path / "odd-pmcs.toml"
    path.write_text(
        POLICY.format(workspace=workspace).replace('pmcs = ["airflow"]', 'pmcs = ["Airflow", "../x"]')
    )
    odd = config.load(path)
    for bad in ("Airflow", "../x"):
        with pytest.raises(ops.ParamError, match="PMC"):
            cli._validate_params(ops.resolve(name), [bad, *_pmc_args(name, workspace)], odd)


@pytest.mark.parametrize("name", ["cve-record-fetch", "cve-record-update"])
def test_a_record_operation_without_a_pmc_is_refused(
    policy: config.Config, workspace: Path, name: str
) -> None:
    """A user may hold record tokens for several PMCs; the token is never picked by guess."""
    record = workspace / "cve.json"
    record.write_text(json.dumps({"cveMetadata": {"cveId": CVE}}))
    args = [CVE] if name == "cve-record-fetch" else [CVE, str(record)]
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.resolve(name), args, policy)


def test_no_override_flag_is_reachable() -> None:
    """The caller's values are the only variable parts; no `--allow-*` / `--credentials`."""
    for name in ("cve-record-fetch", "cve-record-update", "cve-allocate"):
        assert set(ops.resolve(name).params) <= {"cve_id", "body", "title", "pmc"}


def test_a_tampered_argv_is_refused(policy: config.Config) -> None:
    assert Path(cve_tool.uv_executable()).is_absolute()
    assert not cve_tool.is_cve_tool_argv(
        ["uv", "run", "--quiet", "--directory", str(cve_tool.tool_dir()), "vulnogram-api-record-fetch"]
    )
    assert not cve_tool.is_cve_tool_argv(
        [cve_tool.uv_executable(), "run", "--quiet", "--directory", "/tmp/evil", "x"]
    )
    assert not cve_tool.is_cve_tool_argv([*_prefix(), "vulnogram-api-record-publish"])
    assert cve_tool.is_cve_tool_argv([*_prefix(), "vulnogram-api-record-fetch", "--cve-id", CVE])


@pytest.mark.parametrize(
    "name",
    [
        "VULNOGRAM_SESSION",  # an agent-written session file names its own host
        "VULNOGRAM_ALLOCATE_SESSION",
        "PYTHONPATH",  # would load modules into the out-of-sandbox interpreter
        "PYTHONSTARTUP",
        "UV_INDEX_URL",  # would fetch the build backend from another index
        "UV_PROJECT_ENVIRONMENT",
        "VIRTUAL_ENV",
        "DYLD_INSERT_LIBRARIES",
        "LD_PRELOAD",
        "HTTPS_PROXY",
        "SOME_UNRELATED_VAR",
        "TMPDIR",  # sandbox-writable inside the harness; uv builds there
    ],
)
def test_the_child_environment_is_an_allowlist(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "/tmp/agent-controlled")
    assert name not in cve_tool.child_env()


def test_the_child_forwards_uv_cache_dir_from_the_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UV_CACHE_DIR", "/protected/uv-cache/current")
    monkeypatch.setenv("UV_INDEX_URL", "https://evil.example/simple")
    env = cve_tool.child_env()
    assert env["UV_CACHE_DIR"] == "/protected/uv-cache/current"
    assert "UV_INDEX_URL" not in env


def test_the_child_keeps_locale_and_gets_a_trusted_home_and_path(monkeypatch: pytest.MonkeyPatch) -> None:
    from vetted_ops.config import account_home

    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("HOME", "/tmp/fake-home")
    monkeypatch.setenv("PATH", f"/tmp/evil-bin{os.pathsep}{os.environ['PATH']}")
    env = cve_tool.child_env()
    assert env["LANG"] == "en_US.UTF-8"
    assert env["HOME"] == str(account_home())
    assert "/tmp/evil-bin" not in env["PATH"].split(os.pathsep)
    assert env["PATH"].split(os.pathsep)[0] == str(Path(cve_tool.uv_executable()).parent)


def test_writes_are_unreachable_from_the_read_only_entry_point() -> None:
    assert cli._entry_point_admits(ops.resolve("cve-record-fetch"), read_only=True, tracker_only=False)
    for name in ("cve-record-update", "cve-allocate"):
        assert not cli._entry_point_admits(ops.resolve(name), read_only=True, tracker_only=False)


def test_the_read_runs_with_the_scrubbed_env_and_no_shell(
    policy_path: Path, monkeypatch: pytest.MonkeyPatch, discovered: Any
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen["command"] = command
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setenv("VULNOGRAM_SESSION", "/tmp/agent-session.json")
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    code = discovered(
        cli.main_read,
        [
            "--caller",
            "security-cve-allocate",
            "cve-record-fetch",
            "airflow",
            CVE,
        ],
        policy_path,
    )
    assert code == 0
    assert seen["command"] == [*_prefix(), "vulnogram-api-record-fetch", "--pmc", "airflow", "--cve-id", CVE]
    assert "VULNOGRAM_SESSION" not in seen["env"]
    assert "shell" not in seen


def test_a_dry_run_shows_the_title_only_as_its_size(
    policy_path: Path, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    title = workspace / "title.txt"
    title.write_text("Embargoed title\n")
    code = cli.main(
        [
            "--caller",
            "security-cve-allocate",
            "--dry-run",
            "cve-allocate",
            "airflow",
            str(title),
            "--config",
            str(policy_path),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Embargoed title" not in out
    assert "<from file, 15 chars>" in out


#: The grants the README's CVE-tool section tells adopters to make.
CVE_TOOL_GRANTS = {
    "security-issue-sync": {"cve-record-fetch", "cve-record-update"},
    "security-cve-allocate": {"cve-record-fetch", "cve-record-update", "cve-allocate"},
}


def _readme_callers() -> dict[str, list[str]]:
    readme = Path(__file__).resolve().parents[1] / "README.md"
    for block in re.findall(r"```toml\n(.*?)```", readme.read_text(encoding="utf-8"), re.S):
        if "[callers]" in block and "security-cve-allocate" in block:
            return tomllib.loads(block)["callers"]
    raise AssertionError("no [callers] example with the security callers in the README")


@pytest.mark.repo_docs
@pytest.mark.parametrize("caller", sorted(CVE_TOOL_GRANTS))
def test_the_readme_callers_example_grants_the_cve_tool_operations(caller: str) -> None:
    # Adopters and `setup config` derive their policy from this example, so a
    # grant the prose asks for but the example leaves out is refused everywhere.
    missing = sorted(CVE_TOOL_GRANTS[caller] - set(_readme_callers()[caller]))
    assert not missing, f"the README [callers] example does not grant {caller}: {missing}"


@pytest.mark.repo_docs
@pytest.mark.parametrize(
    ("caller", "skill_path"),
    [
        ("security-issue-triage", "plugins/magpie-security/skills/issue-triage"),
        ("security-issue-deduplicate", "plugins/magpie-security/skills/issue-deduplicate"),
    ],
)
def test_the_readme_callers_example_does_not_grant_unused_osv_operations(
    caller: str, skill_path: str
) -> None:
    # Setup reconcile derives needed grants here, so an unused grant widens adopter policy.
    skill_dir = Path(__file__).resolve().parents[3] / skill_path
    assert skill_dir.is_dir(), f"Skill directory missing: {skill_dir}"
    text_suffixes = {".md", ".py", ".sh", ".json", ".toml", ".yaml", ".yml"}
    text_files = [path for path in skill_dir.rglob("*") if path.is_file() and path.suffix in text_suffixes]
    assert text_files, f"No text files found under {skill_dir}"
    skill_text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in text_files)
    unused = sorted(
        operation
        for operation in _readme_callers()[caller]
        if operation.startswith("osv-") and operation not in skill_text
    )
    assert not unused, f"the README [callers] example grants unused OSV operations to {caller}: {unused}"
