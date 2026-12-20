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

"""Public Discussions stay on the policy's channel and use only the shipped CLI."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from vetted_ops import cli, config, discussions, ops

CHANNEL = "https://github.com/acme/product/discussions/categories/general"
CASES = [
    (
        "discussions-search-thread-url",
        ["2026", "12", "release"],
        ["search-thread-url", "--year", "2026", "--month", "12", "--query", "release"],
    ),
    (
        "discussions-fetch-thread",
        ["123"],
        ["fetch-thread-by-url", "https://github.com/acme/product/discussions/123"],
    ),
    (
        "discussions-list-recent-threads",
        ["2026-12-01T01:00:00+01:00"],
        ["list-recent-threads", "--since", "2026-12-01T01:00:00+01:00"],
    ),
    (
        "discussions-resolve-advisory-announcement-url",
        ["GHSA-7rjr-3q55-vv33"],
        ["resolve-advisory-announcement-url", "GHSA-7rjr-3q55-vv33"],
    ),
    ("discussions-publication-signal-url", [], ["publication-signal-url"]),
]


@pytest.fixture(autouse=True)
def binaries(monkeypatch):
    monkeypatch.setattr(discussions, "executable", lambda name: f"/trusted/bin/{name}")


@pytest.fixture
def policy(tmp_path):
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    path = tmp_path / "config.toml"
    operations = json.dumps([name for name, _, _ in CASES])
    path.write_text(
        f"workspace = '{workspace}'\n"
        '[repos]\nupstream = "acme/product"\n'
        '[values]\ndiscussions_category = "general"\n'
        f"[callers]\narchive = {operations}\n"
    )
    return path


@pytest.fixture
def invoke(policy, discovered):
    def run(*args):
        return discovered(cli.main_read, ["--caller", "archive", *args], policy)

    return run


@pytest.mark.parametrize("name,args,tail", CASES)
def test_all_reads_are_scoped_and_dry_run_has_no_child(policy, invoke, name, args, tail, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("dry run must not launch a child")

    monkeypatch.setattr(subprocess, "run", forbidden)
    cfg = config.load(policy)
    operation = ops.resolve(name)
    assert operation.writes is False
    params, body = cli._validate_params(operation, args, cfg)
    assert body is None
    command = cli.build_argv(operation, params, cfg)
    assert isinstance(command, list)
    assert command[:8] == [
        "/trusted/bin/uv",
        "run",
        "--quiet",
        "--directory",
        str(discussions.tool_dir()),
        "magpie-github-discussions",
        "--list",
        CHANNEL,
    ]
    assert command[8:] == tail
    assert invoke("--dry-run", name, *args) == cli.EXIT_OK
    assert CHANNEL in capsys.readouterr().out


@pytest.mark.parametrize("name,args,tail", CASES)
def test_dispatch_preserves_adapter_json(invoke, name, args, tail, monkeypatch, capsys):
    def child(command, **kwargs):
        assert command[8:] == tail
        assert kwargs["input"] == b"" and kwargs["check"] is False
        assert kwargs["env"]["PATH"] == "/trusted/bin:/usr/bin:/bin"
        assert "PYTHONPATH" not in kwargs["env"]
        print(json.dumps({"read": name}))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", child)
    assert invoke(name, *args) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out) == {"read": name}


@pytest.mark.parametrize(
    "args",
    [
        ["discussions-fetch-thread", "https://github.com/other/private/discussions/1"],
        ["discussions-fetch-thread", "1;echo bad"],
        ["discussions-fetch-thread", "2147483648"],
        ["discussions-fetch-thread", "--", "--help"],
        ["discussions-fetch-thread", "1", "--list", "https://github.com/other/repo/discussions"],
        ["discussions-search-thread-url", "2026", "13", "x"],
        ["discussions-search-thread-url", "999", "1", "x"],
        ["discussions-search-thread-url", "2026", "1", "repo:other/private"],
        ["discussions-list-recent-threads", "2026-12-01T01:00:00"],
        ["discussions-list-recent-threads", "2026-02-30"],
        ["discussions-list-recent-threads", "0001-01-01T00:00:00+01:00"],
        ["discussions-resolve-advisory-announcement-url", "OSV-2020-111"],
        ["discussions-resolve-advisory-announcement-url", "GHSA-aaaa-bbbb-cccc"],
    ],
)
def test_invalid_inputs_refused_before_execution(invoke, args, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("must refuse before execution"))
    try:
        assert invoke(*args) != cli.EXIT_OK
    except SystemExit as error:
        assert error.code == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "number",
    ["", "abc", "1_0", "+5", " 7", "7\n", "0", "01", "-1", "\u0661", "2147483648", "12345678901"],
)
def test_invalid_discussion_number_is_parameter_error(policy, invoke, number, monkeypatch, capsys):
    operation = ops.resolve("discussions-fetch-thread")
    with pytest.raises(ops.ParamError, match="discussion number"):
        cli.build_argv(operation, {"number": number}, config.load(policy))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("must refuse before execution"))
    assert invoke("discussions-fetch-thread", number) == cli.EXIT_POLICY
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "vetted-op: refused:" in captured.err


@pytest.mark.parametrize("number", ["1", "2147483647"])
def test_discussion_number_boundaries(policy, number):
    command = cli.build_argv(ops.resolve("discussions-fetch-thread"), {"number": number}, config.load(policy))
    assert isinstance(command, list)
    assert command[-1] == f"https://github.com/acme/product/discussions/{number}"


@pytest.mark.parametrize("duration", ["24h", "7d", "2w"])
def test_relative_duration_reaches_fixed_adapter(invoke, duration, monkeypatch, capsys):
    def child(command, **kwargs):
        assert command[8:] == ["list-recent-threads", "--since", duration]
        print("[]")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", child)
    assert invoke("discussions-list-recent-threads", duration) == cli.EXIT_OK
    assert capsys.readouterr().out == "[]\n"


@pytest.mark.parametrize(
    "duration", ["0d", "-7d", "1.5h", "1h30m", "1mo", "1y", "7D", "007d", " 7d", "1000000h", "999999w"]
)
def test_invalid_duration_refused_before_child(invoke, duration, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("must refuse before execution"))
    assert invoke("discussions-list-recent-threads", duration) == cli.EXIT_POLICY
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("category", ['"../private"', '"general?repo=other"', '""', "42", '["general"]'])
def test_invalid_policy_category_refused(policy, invoke, category, capsys):
    policy.write_text(policy.read_text().replace('"general"', category))
    assert invoke("--dry-run", "discussions-publication-signal-url") == cli.EXIT_POLICY
    assert capsys.readouterr().out == ""


def test_repository_channel_and_missing_grant(policy, invoke, capsys):
    policy.write_text(policy.read_text().replace('discussions_category = "general"\n', ""))
    assert invoke("--dry-run", "discussions-publication-signal-url") == cli.EXIT_OK
    assert (
        "--list https://github.com/acme/product/discussions publication-signal-url" in capsys.readouterr().out
    )
    policy.write_text(policy.read_text().replace('"discussions-publication-signal-url"', '"issue-view"'))
    assert invoke("--dry-run", "discussions-publication-signal-url") == cli.EXIT_POLICY
    assert capsys.readouterr().out == ""


def test_operational_config_override_is_refused(policy, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("must refuse before execution"))
    assert (
        cli.main_read(["--config", str(policy), "--caller", "archive", "discussions-publication-signal-url"])
        == cli.EXIT_POLICY
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--config is not accepted" in captured.err


@pytest.mark.parametrize("approval_state", ["missing", "changed"])
def test_discovered_policy_requires_matching_approval(policy, approved, approval_state, monkeypatch, capsys):
    root = policy.parent
    discovered = root / config.DEFAULT_RELATIVE_PATH
    discovered.parent.mkdir(parents=True, exist_ok=True)
    discovered.write_bytes(policy.read_bytes())
    if approval_state == "changed":
        (approved / config.approved_copy_name(root)).write_bytes(policy.read_bytes())
        discovered.write_text(discovered.read_text().replace('"general"', '"announcements"'))
    monkeypatch.chdir(root)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("must refuse before execution"))
    assert cli.main_read(["--caller", "archive", "discussions-publication-signal-url"]) == cli.EXIT_POLICY
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "approved" in captured.err


def test_backend_cannot_register_a_write():
    with pytest.raises(ValueError, match="read-only"):
        ops._register(ops.Op(name="bad", params=(), build=lambda cfg: [], backend="discussions", writes=True))


def test_malformed_command_is_refused(policy):
    for command in (
        ["sh", "-c", "anything"],
        [*discussions.argv(CHANNEL, "publication-signal-url")[:8], "write"],
    ):
        operation = ops.Op(name="bad", params=(), backend="discussions", build=lambda cfg: command)
        with pytest.raises(ops.ParamError, match="malformed Discussions argv"):
            cli.build_argv(operation, {}, config.load(policy))


def test_environment_keeps_auth_but_drops_code_and_config_overrides(monkeypatch):
    hostile = {
        "PYTHONPATH": "/untrusted",
        "PYTHONHOME": "/untrusted",
        "UV_PROJECT": "/untrusted",
        "UV_CONFIG_FILE": "/untrusted/uv.toml",
        "UV_PYTHON": "/untrusted/python",
        "VIRTUAL_ENV": "/untrusted",
        "DYLD_INSERT_LIBRARIES": "/untrusted/library",
        "GH_CONFIG_DIR": "/untrusted/gh",
        "XDG_CONFIG_HOME": "/untrusted",
        "HOME": "/untrusted",
        "GH_HOST": "other.example",
        "GH_DEBUG": "api",
        "TMPDIR": "/untrusted",
    }
    for key, value in hostile.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_TOKEN", "test-fallback")
    monkeypatch.setenv("UV_CACHE_DIR", "/protected/uv-cache/current")
    monkeypatch.setattr(discussions, "account_home", lambda: Path("/operator"))
    env = discussions.child_env()
    assert env["HOME"] == "/operator"
    assert env["GH_TOKEN"] == "test-token" and env["GITHUB_TOKEN"] == "test-fallback"
    assert env["UV_CACHE_DIR"] == "/protected/uv-cache/current"
    assert not (set(hostile) - {"HOME"}) & env.keys()
    assert all(os.environ[key] == value for key, value in hostile.items())


def test_save_writes_only_successful_complete_json(policy, invoke, monkeypatch, capsys):
    cfg = config.load(policy)
    saved = cfg.workspace / "saved"
    saved.mkdir(mode=0o700)
    # The marker is required by the dispatcher's existing --save gate.
    (saved / ops.SAVE_MARKER).touch()
    code = 1

    def child(command, **kwargs):
        assert kwargs["stdout"] == subprocess.PIPE
        return subprocess.CompletedProcess(command, code, b'{"complete": true}\n')

    monkeypatch.setattr(subprocess, "run", child)
    assert invoke("--save", "discussion.json", "discussions-fetch-thread", "1") == cli.EXIT_COMMAND
    assert not (saved / "discussion.json").exists()
    assert capsys.readouterr().out == ""
    code = 0
    assert invoke("--save", "discussion.json", "discussions-fetch-thread", "1") == cli.EXIT_OK
    assert json.loads((saved / "discussion.json").read_text()) == {"complete": True}


def test_tool_directory_from_source_and_wheel(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[2] / "mail-archive-github-discussions"
    assert discussions.tool_dir() == source
    stable = tmp_path / "installed" / "tools" / "vetted-ops"
    monkeypatch.setattr(
        discussions, "__file__", str(tmp_path / "cache/site-packages/vetted_ops/discussions.py")
    )
    monkeypatch.setattr(discussions, "STABLE_LINK", stable)
    assert discussions.tool_dir() == stable.parent / discussions.TOOL_SUBDIR
