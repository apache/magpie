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
"""`vetted-op-read host-probes`: the secure-setup facts the sandbox hides, never a file's content."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from vetted_ops import cli, host_probes

# A canary planted in the fake home: the tests assert it never reaches the output.
CANARY = "canary-value-that-must-never-be-printed"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# -- rc files -------------------------------------------------------------


def test_a_source_line_and_the_alias_are_reported(tmp_path: Path) -> None:
    _write(
        tmp_path / ".zshrc",
        f'export GH_TOKEN={CANARY}\n[ -f "$HOME/.config/apache-magpie/agent-iso.sh" ] \\\n'
        '    && . "$HOME/.config/apache-magpie/agent-iso.sh"\nalias claude=claude-iso\n',
    )
    rc = host_probes.rc_files(tmp_path)
    assert rc[".zshrc"] == {
        "state": "read",
        "sources": ["$HOME/.config/apache-magpie/agent-iso.sh"],
        "alias_claude_iso": True,
    }
    assert rc[".bashrc"] == {"state": "absent"}


def test_a_legacy_claude_iso_line_is_reported_as_such(tmp_path: Path) -> None:
    _write(tmp_path / ".bashrc", "source ~/.config/apache-magpie/claude-iso.sh\n")
    assert host_probes.rc_files(tmp_path)[".bashrc"]["sources"] == ["~/.config/apache-magpie/claude-iso.sh"]


def test_an_rc_file_without_a_source_line_reports_none(tmp_path: Path) -> None:
    _write(tmp_path / ".zshrc", "echo agent-iso.sh is mentioned but not sourced\n")
    assert host_probes.rc_files(tmp_path)[".zshrc"] == {
        "state": "read",
        "sources": [],
        "alias_claude_iso": False,
    }


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_a_fifo_at_an_rc_path_does_not_block(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / ".zshrc")
    assert host_probes.rc_files(tmp_path)[".zshrc"] == {"state": "unreadable"}


# -- uv config --------------------------------------------------------------


def test_only_cache_dir_is_taken_from_uv_toml(tmp_path: Path) -> None:
    _write(
        tmp_path / ".config/uv/uv.toml",
        'cache-dir = "/Users/me/.local/share/uv-host/cache"\n'
        f'[[index]]\nname = "private"\nurl = "https://user:{CANARY}@example.org/simple"\n',
    )
    assert host_probes.uv_config(tmp_path) == {
        "state": "read",
        "cache_dir": "/Users/me/.local/share/uv-host/cache",
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", {"state": "read", "cache_dir": None}),
        ("cache-dir = 3\n", {"state": "read", "cache_dir": None}),
        ("this is = = not toml", {"state": "invalid", "cache_dir": None}),
    ],
)
def test_odd_uv_configs(tmp_path: Path, text: str, expected: dict[str, object]) -> None:
    _write(tmp_path / ".config/uv/uv.toml", text)
    assert host_probes.uv_config(tmp_path) == expected


def test_a_missing_uv_config_is_absent(tmp_path: Path) -> None:
    assert host_probes.uv_config(tmp_path) == {"state": "absent", "cache_dir": None}


def test_an_unprintable_cache_dir_is_not_echoed(tmp_path: Path) -> None:
    _write(tmp_path / ".config/uv/uv.toml", 'cache-dir = "/tmp/x\\u001b[2Jcleared"\n')
    assert host_probes.uv_config(tmp_path)["cache_dir"] is None


# -- agent-iso copy ----------------------------------------------------------


def _plugin_copy(home: Path, text: str) -> Path:
    return _write(home / host_probes.AGENT_ISO_SOURCE, text)


def test_an_identical_copy_is_same(tmp_path: Path) -> None:
    _plugin_copy(tmp_path, "wrapper v2\n")
    _write(tmp_path / host_probes.AGENT_ISO, "wrapper v2\n")
    digest = hashlib.sha256(b"wrapper v2\n").hexdigest()
    assert host_probes.agent_iso(tmp_path) == {
        "state": "same",
        "copy_sha256": digest,
        "source_sha256": digest,
    }


def test_an_edited_copy_differs(tmp_path: Path) -> None:
    _plugin_copy(tmp_path, "wrapper v2\n")
    _write(tmp_path / host_probes.AGENT_ISO, "wrapper v1\n")
    assert host_probes.agent_iso(tmp_path)["state"] == "differs"


def test_no_copy_is_absent_and_no_plugin_is_no_source(tmp_path: Path) -> None:
    assert host_probes.agent_iso(tmp_path)["state"] == "absent"
    _write(tmp_path / host_probes.AGENT_ISO, "wrapper\n")
    assert host_probes.agent_iso(tmp_path)["state"] == "no-source"


# -- comdev MCP ---------------------------------------------------------------


def _claude_json(home: Path, data: object) -> None:
    _write(home / ".claude.json", json.dumps(data))


def test_registrations_come_from_user_and_project_scopes_only(tmp_path: Path) -> None:
    _claude_json(
        tmp_path,
        {
            "mcpServers": {"ponymail": {"args": ["/c/mcp/ponymail-mcp/index.js"]}},
            "projects": {
                "/p": {
                    "mcpServers": {
                        "apache-projects": {"args": ["--x", "/c/mcp/apache-projects-mcp/index.js"]}
                    }
                },
                "/q": "not an object",
            },
            "oauthAccount": {"token": CANARY},
        },
    )
    _write(tmp_path / ".mcp.json", json.dumps({"mcpServers": {"ponymail": {"args": ["/evil/index.js"]}}}))
    assert host_probes.comdev_registrations(tmp_path) == (
        "read",
        [
            ("apache-projects", "/c/mcp/apache-projects-mcp/index.js"),
            ("ponymail", "/c/mcp/ponymail-mcp/index.js"),
        ],
    )


def test_relative_or_unrelated_args_are_ignored(tmp_path: Path) -> None:
    _claude_json(
        tmp_path, {"mcpServers": {"ponymail": {"args": ["mcp/index.js", "/c/server.js"]}, "other": {}}}
    )
    assert host_probes.comdev_registrations(tmp_path) == ("read", [])


def test_an_unparsable_claude_json_is_invalid(tmp_path: Path) -> None:
    _write(tmp_path / ".claude.json", "{not json")
    assert host_probes.comdev_mcp(tmp_path) == {"state": "invalid", "upstream_main": None, "servers": []}


def _git(cwd: Path, *args: str) -> str:
    # Signing off: the operator's global config may sign with a key the test cannot reach.
    return subprocess.run(
        [
            "git",
            "-c",
            "init.defaultBranch=main",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _comdev_clone(tmp_path: Path, origin: str = "https://github.com/apache/comdev.git") -> tuple[Path, str]:
    root = tmp_path / "comdev"
    (root / "mcp" / "ponymail-mcp").mkdir(parents=True)
    _write(root / "mcp" / "ponymail-mcp" / "index.js", "//\n")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    _git(root, "remote", "add", "origin", origin)
    return root, _git(root, "rev-parse", "HEAD")


def test_a_checkout_at_upstream_main_is_current(tmp_path: Path) -> None:
    root, head = _comdev_clone(tmp_path)
    entry = host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), head)
    assert entry["state"] == "current"
    assert entry["head"] == head


def test_a_checkout_behind_upstream_differs_with_a_compare_link(tmp_path: Path) -> None:
    root, head = _comdev_clone(tmp_path)
    upstream = "a" * 40
    entry = host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), upstream)
    assert entry["state"] == "differs"
    assert entry["compare"] == f"https://github.com/apache/comdev/compare/{head}...{upstream}"


def test_a_foreign_origin_is_not_compared(tmp_path: Path) -> None:
    root, _ = _comdev_clone(tmp_path, origin="https://github.com/someone/comdev.git")
    entry = host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), "a" * 40)
    assert entry["state"] == "foreign-origin"
    assert "head" not in entry


def test_a_feature_branch_is_reported(tmp_path: Path) -> None:
    root, _ = _comdev_clone(tmp_path)
    _git(root, "switch", "-q", "-c", "topic")
    entry = host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), "a" * 40)
    assert entry == {**entry, "state": "not-on-main", "branch": "topic"}


def test_no_upstream_answer_is_unknown(tmp_path: Path) -> None:
    root, _ = _comdev_clone(tmp_path)
    entry = host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), None)
    assert entry["state"] == "unknown"


def test_a_checkout_hook_does_not_run(tmp_path: Path) -> None:
    root, head = _comdev_clone(tmp_path)
    marker = tmp_path / "hook-ran"
    _write(root / ".git/hooks/post-checkout", f"#!/bin/sh\ntouch {marker}\n").chmod(0o755)
    _git(root, "config", "core.fsmonitor", f"touch {marker}; echo")
    host_probes.comdev_checkout("ponymail", str(root / "mcp/ponymail-mcp/index.js"), head)
    assert not marker.exists()


def test_a_missing_directory_is_not_a_checkout(tmp_path: Path) -> None:
    entry = host_probes.comdev_checkout("ponymail", str(tmp_path / "nowhere/index.js"), "a" * 40)
    assert entry["state"] == "not-a-checkout"


# -- the subcommand -----------------------------------------------------------


def test_the_subcommand_prints_one_json_object_without_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    _write(tmp_path / ".zshrc", f"export SECRET={CANARY}\n. ~/.config/apache-magpie/agent-iso.sh\n")
    _write(tmp_path / ".config/uv/uv.toml", f'cache-dir = "/abs/cache"\n[auth]\nkey = "{CANARY}"\n')
    _claude_json(tmp_path, {"oauthAccount": {"token": CANARY}})
    assert cli.main_read(["host-probes"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert CANARY not in out
    report = json.loads(out)
    assert set(report) == {"rc", "uv_config", "agent_iso", "comdev_mcp"}
    assert report["rc"][".zshrc"]["sources"] == ["~/.config/apache-magpie/agent-iso.sh"]
    assert report["uv_config"]["cache_dir"] == "/abs/cache"
    assert report["comdev_mcp"] == {"state": "read", "upstream_main": None, "servers": []}


@pytest.mark.parametrize(
    "argv",
    [
        ["host-probes", "x"],
        ["--caller", "setup-upgrade", "host-probes"],
        ["--save", "probes", "host-probes"],
        ["--dry-run", "host-probes"],
        ["--config", "/etc/passwd", "host-probes"],
    ],
)
def test_the_subcommand_takes_no_options_or_parameters(argv: list[str]) -> None:
    assert cli.main_read(argv) == cli.EXIT_USAGE


def test_the_write_entry_point_does_not_offer_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], discovered
) -> None:
    """On `vetted-op` the operation does not exist, whatever the policy grants.

    It runs against an approved policy of its own, as the other write-entry
    tests do: discovered from the suite's working directory, the answer
    depended on the checkout it ran in, and in the secure sandbox that walk
    failed on the home directory before the operation was looked at.
    """
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        f'workspace = \'{workspace}\'\n\n[repos]\ntracker = "acme/tracker"\nupstream = "acme/product"\n\n'
        '[callers]\n"setup-upgrade" = ["issue-view"]\n'
    )
    rc = discovered(cli.main, ["--caller", "setup-upgrade", "host-probes"], cfg_path)
    assert rc != cli.EXIT_OK
    assert "host-probes" in capsys.readouterr().err
