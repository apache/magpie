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

"""Tests for the generic `agent-iso` entry point of agent-iso.sh.

The generic entry point accepts any harness CLI as its first positional
argument:
  - Sourced: ``agent-iso <cli> [cli-args]``
  - Direct exec: ``bash agent-iso.sh agent-iso <cli> [cli-args]``

Strategy: put a fake arbitrary CLI (named ``my-harness``) on $PATH that
prints ARG: lines for its argv then its env.  Invoke via both paths.
Verify:
  - credential-shaped env vars are stripped (same posture as claude-iso /
    opencode-iso);
  - the Claude-only ``--settings`` sandbox grant is NOT injected;
  - the banner identifies the harness name correctly;
  - missing CLI exits 127 with a helpful message;
  - empty first-arg (no CLI given) exits 1 with a usage hint.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from .iso_testbed import SCRIPT, fake_bin, fake_home

BASH = shutil.which("bash") or "/bin/bash"

_FAKE_CLI = "my-harness"


def _make_fake_cli(tmp_path: Path, name: str = _FAKE_CLI) -> Path:
    """A fake CLI that prints ARG: lines for its argv, then its env."""
    fake = fake_bin(tmp_path) / name
    fake.write_text('#!/bin/sh\nfor a in "$@"; do echo "ARG:$a"; done\nprintenv\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return fake_bin(tmp_path)


def _run_direct(
    tmp_path: Path,
    cli_name: str = _FAKE_CLI,
    extra_env: dict | None = None,
    extra_cli_args: list | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    """Invoke via direct exec: bash agent-iso.sh agent-iso <cli> [args]."""
    _make_fake_cli(tmp_path, cli_name)
    env: dict[str, str] = {
        "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(fake_home(tmp_path)),
        "USER": "testuser",
        "SHELL": "/bin/sh",
        "TERM": "xterm",
        "LANG": "en_US.UTF-8",
    }
    if extra_env:
        env.update(extra_env)
    # The generic direct-exec path: first arg selects "agent-iso" mode, second
    # is the harness CLI name, rest are CLI args.
    cmd = [BASH, str(SCRIPT), "agent-iso", cli_name] + (extra_cli_args or [])
    return subprocess.run(
        cmd,
        check=False,
        env=env,
        cwd=str(cwd or tmp_path),
        capture_output=True,
        text=True,
    )


def _parse_env(stdout: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in stdout.splitlines():
        if line.startswith("ARG:"):
            continue
        if "=" in line:
            key, _, val = line.partition("=")
            result[key] = val
    return result


def _argv(stdout: str) -> list[str]:
    return [line[len("ARG:") :] for line in stdout.splitlines() if line.startswith("ARG:")]


def _junie_policy(project: Path, network: dict) -> dict:
    return {
        "filesystem": {
            "denyRead": [
                "~/.aws",
                "~/.ssh",
                "~/.docker",
                "~/.kube",
                "~/.config/gh",
                "~/.config/apache-magpie",
                "~/.config/gcloud",
                "~/.azure",
                "~/.gnupg/private-keys-v1.d",
                "~/.gnupg/openpgp-revocs.d",
                "~/.gnupg/secring.gpg",
                "~/.local/share/uv/credentials",
                "~/.ponymail-mcp",
                "~/.subversion/auth",
                "~/.netrc",
                "~/.git-credentials",
                "~/.config/git/credentials",
                "~/.cache/huggingface/token",
                "~/.cache/huggingface/stored_tokens",
                "~/.npmrc",
                "~/.pypirc",
                "~/.codex/auth.json",
                "~/.claude/.credentials.json",
                "~/.config/goose/secrets.yaml",
                "~/.gemini/antigravity-cli/antigravity-oauth-token-unified",
                "~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session",
                "~/.config/uv/uv.toml",
                "~/.junie",
            ],
            "denyWrite": [
                "~/.junie",
                "~/.config/apache-magpie",
                "~/.aws",
                "~/.config/gcloud",
                "~/.azure",
                "~/.local/share/apache-magpie/junie/agent-guard",
                str(project / ".junie"),
            ],
        },
        "network": network,
    }


def _grok_sandbox(
    *,
    extends: str | None = "workspace",
    restrict_network: bool | None = True,
    read_write: list[str] | None = None,
    deny: list[str] | None = None,
) -> str:
    deny_entries = (
        deny
        if deny is not None
        else [
            "~/.aws",
            "~/.ssh",
            "~/.docker",
            "~/.kube",
            "~/.config/gh",
            "~/.config/apache-magpie",
            "~/.config/gcloud",
            "~/.azure",
            "~/.gnupg/private-keys-v1.d",
            "~/.gnupg/secring.gpg",
            "~/.gnupg/openpgp-revocs.d",
            "~/.local/share/uv/credentials",
            "~/.ponymail-mcp",
            "~/.subversion/auth",
            "~/.netrc",
            "~/.git-credentials",
            "~/.config/git/credentials",
            "~/.cache/huggingface/token",
            "~/.cache/huggingface/stored_tokens",
            "~/.npmrc",
            "~/.pypirc",
            "~/.codex/auth.json",
            "~/.claude/.credentials.json",
            "~/.gemini/antigravity-cli/antigravity-oauth-token-unified",
            "~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session",
            "~/.config/goose/secrets.yaml",
            "~/.config/uv/uv.toml",
            "**/.env",
            "**/.env.local",
            "**/.env.*.local",
        ]
    )
    lines = ["[profiles.magpie]"]
    if extends is not None:
        lines.append(f"extends = {json.dumps(extends)}")
    if restrict_network is not None:
        lines.append(f"restrict_network = {'true' if restrict_network else 'false'}")
    lines.append(f"read_write = {json.dumps(read_write if read_write is not None else ['~/.cache'])}")
    lines.append(f"deny = {json.dumps(deny_entries)}")
    return "\n".join(lines) + "\n"


def _write_grok_sandbox(home: Path, text: str) -> Path:
    path = home / ".grok" / "sandbox.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.mark.parametrize("entry", ["direct", "sourced"])
@pytest.mark.parametrize(
    "allowed",
    [
        "",
        "DBUS_SESSION_BUS_ADDRESS",
    ],
)
def test_antigravity_keyring_environment_is_explicit(tmp_path: Path, entry: str, allowed: str) -> None:
    # Antigravity keeps its session token in the OS keyring; the only variable
    # its adapter passes through is the Linux keyring's bus address.
    values = {
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        "GOOGLE_API_KEY": "synthetic-google-key",
        "GH_TOKEN": "synthetic-unrelated-token",
        "AWS_SECRET_ACCESS_KEY": "synthetic-unrelated-secret",
    }
    launch = _run_direct if entry == "direct" else TestGenericIsoSourced()._run_sourced
    result = launch(tmp_path, cli_name="agy", extra_env={**values, "AGENT_ISO_ALLOW": allowed})
    assert result.returncode == 0, result.stderr
    actual = _parse_env(result.stdout)
    for name, value in values.items():
        if name in allowed.split():
            assert actual[name] == value
        else:
            assert name not in actual
        assert value not in result.stderr
    assert "AGENT_ISO_ALLOW" not in actual


@pytest.mark.parametrize("neutral", [None, "", "SYNTHETIC_RUNTIME_KEY"])
def test_environment_allow_alias_precedence(tmp_path: Path, neutral: str | None) -> None:
    env = {
        "CLAUDE_ISO_ALLOW": "GH_TOKEN",
        "GH_TOKEN": "legacy-key",
        "SYNTHETIC_RUNTIME_KEY": "runtime-key",
    }
    if neutral is not None:
        env["AGENT_ISO_ALLOW"] = neutral
    result = _run_direct(tmp_path, extra_env=env)
    assert result.returncode == 0, result.stderr
    actual = _parse_env(result.stdout)
    assert ("GH_TOKEN" in actual) == (neutral is None)
    assert ("SYNTHETIC_RUNTIME_KEY" in actual) == (neutral == "SYNTHETIC_RUNTIME_KEY")


def test_environment_allow_rejects_invalid_names(tmp_path: Path) -> None:
    result = _run_direct(tmp_path, extra_env={"AGENT_ISO_ALLOW": "INVALID-NAME"})
    assert result.returncode == 2
    assert "invalid variable name" in result.stderr
    assert not result.stdout


class TestGenericIsoDirectExec:
    def test_launches_generic_cli(self, tmp_path: Path) -> None:
        res = _run_direct(tmp_path)
        assert res.returncode == 0, res.stderr
        assert f"[{_FAKE_CLI}-iso] running in isolated env" in res.stderr

    def test_credentials_stripped(self, tmp_path: Path) -> None:
        res = _run_direct(
            tmp_path,
            extra_env={"GH_TOKEN": "ghp_secret", "ANTHROPIC_API_KEY": "sk-ant-secret"},
        )
        assert res.returncode == 0, res.stderr
        env = _parse_env(res.stdout)
        assert "GH_TOKEN" not in env
        assert "ANTHROPIC_API_KEY" not in env

    def test_passthrough_preserved(self, tmp_path: Path) -> None:
        res = _run_direct(tmp_path)
        assert res.returncode == 0, res.stderr
        assert _parse_env(res.stdout).get("HOME") == str(fake_home(tmp_path))

    def test_no_settings_injection(self, tmp_path: Path) -> None:
        # The Claude-only --settings sandbox grant must NOT appear for generic CLIs.
        res = _run_direct(tmp_path, extra_cli_args=["run", "hello"])
        assert res.returncode == 0, res.stderr
        argv = _argv(res.stdout)
        assert "--settings" not in argv
        assert argv == ["run", "hello"]

    def test_cli_args_forwarded(self, tmp_path: Path) -> None:
        res = _run_direct(tmp_path, extra_cli_args=["--flag", "value", "positional"])
        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--flag", "value", "positional"]

    def test_codex_disables_login_shells(self, tmp_path: Path) -> None:
        res = _run_direct(
            tmp_path,
            cli_name="codex",
            extra_cli_args=["exec", "check the environment"],
        )
        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == [
            "-c",
            "allow_login_shell=false",
            "exec",
            "check the environment",
        ]

    @pytest.mark.parametrize(
        "override",
        [
            ["-c", "allow_login_shell=true"],
            ["--config", "allow_login_shell=true"],
            ["--config=allow_login_shell=true"],
            ["-c=allow_login_shell=true"],
            ["-callow_login_shell=true"],
        ],
    )
    @pytest.mark.parametrize("position", ["before", "after"])
    def test_agent_iso_codex_rejects_login_shell_override(
        self,
        tmp_path: Path,
        override: list[str],
        position: str,
    ) -> None:
        args = [*override, "exec"] if position == "before" else ["exec", *override]
        res = _run_direct(tmp_path, cli_name="codex", extra_cli_args=args)

        assert res.returncode == 2
        assert "do not override the required allow_login_shell=false setting" in res.stderr
        assert not res.stdout

    def test_agent_iso_codex_stops_config_scan_at_separator(self, tmp_path: Path) -> None:
        res = _run_direct(
            tmp_path,
            cli_name="codex",
            extra_cli_args=["exec", "--", "--config=allow_login_shell=true"],
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == [
            "-c",
            "allow_login_shell=false",
            "exec",
            "--",
            "--config=allow_login_shell=true",
        ]

    def test_junie_requires_restricted_policy_and_enables_sandbox(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        sandbox.write_text(
            json.dumps(
                _junie_policy(
                    tmp_path,
                    {"unrestricted": False, "allowedDomains": ["api.example.test"]},
                )
            )
        )

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home), "GH_TOKEN": "secret"},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "--help"]
        env = _parse_env(res.stdout)
        assert env["HOME"] == str(home)
        assert "GH_TOKEN" not in env

    @pytest.mark.parametrize("exception", ["~/.aws", "~/.aws/credentials", "~"])
    def test_junie_refuses_read_exceptions_overlapping_credentials(
        self, tmp_path: Path, exception: str
    ) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        policy = _junie_policy(tmp_path, {"unrestricted": False, "allowedDomains": ["api.example.test"]})
        policy["filesystem"]["allowRead"] = [exception]
        sandbox.write_text(json.dumps(policy))

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 2
        assert not res.stdout

    @pytest.mark.parametrize("protected", ["checkout", "elsewhere"])
    def test_junie_project_root_is_the_checkout_whatever_git_reports(
        self, tmp_path: Path, protected: str
    ) -> None:
        """`core.worktree` names another directory: the policy must still cover the checkout."""
        checkout, elsewhere = tmp_path / "checkout", tmp_path / "elsewhere"
        subdir = checkout / "sub"
        subdir.mkdir(parents=True)
        elsewhere.mkdir()
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(["git", "-C", str(checkout), "config", "core.worktree", str(elsewhere)], check=True)
        sandbox = fake_home(tmp_path) / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        policy = _junie_policy(
            tmp_path / protected, {"unrestricted": False, "allowedDomains": ["api.example.test"]}
        )
        sandbox.write_text(json.dumps(policy))

        res = _run_direct(tmp_path, cli_name="junie", extra_cli_args=["--help"], cwd=subdir)

        assert res.returncode == (0 if protected == "checkout" else 2), res.stderr

    def test_junie_in_a_repository_at_home_uses_the_launch_directory(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        project = home / "project"
        project.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(home)], check=True)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        for protected, code in ((project, 0), (tmp_path / "other", 2)):
            policy = _junie_policy(protected, {"unrestricted": False, "allowedDomains": ["api.example.test"]})
            sandbox.write_text(json.dumps(policy))
            res = _run_direct(tmp_path, cli_name="junie", extra_cli_args=["--help"], cwd=project)
            assert res.returncode == code, res.stderr

    def test_junie_allows_unrelated_read_exception(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        policy = _junie_policy(tmp_path, {"unrestricted": False, "allowedDomains": ["api.example.test"]})
        policy["filesystem"]["allowRead"] = [str(tmp_path / "project")]
        sandbox.write_text(json.dumps(policy))

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "--help"]

    @pytest.mark.parametrize("exceptions", [None, "~/.aws", ["~/.aws/*"]])
    def test_junie_refuses_invalid_read_exceptions(self, tmp_path: Path, exceptions: object) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        policy = _junie_policy(tmp_path, {"unrestricted": False, "allowedDomains": ["api.example.test"]})
        policy["filesystem"]["allowRead"] = exceptions
        sandbox.write_text(json.dumps(policy))

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 2
        assert not res.stdout

    def test_junie_prepends_sandbox_before_user_arguments(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        sandbox.write_text(
            json.dumps(
                _junie_policy(
                    tmp_path,
                    {"unrestricted": False, "allowedDomains": ["api.example.test"]},
                )
            )
        )

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--config-location", "--sandbox"],
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "--config-location", "--sandbox"]

    def test_junie_requires_denywrite_for_git_root_config(self, tmp_path: Path) -> None:
        project = tmp_path / "project"
        nested = project / "src"
        nested.mkdir(parents=True)
        initialized = subprocess.run(
            ["git", "init", "-q", str(project)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert initialized.returncode == 0, initialized.stderr
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        sandbox.write_text(
            json.dumps(
                _junie_policy(
                    project,
                    {"unrestricted": False, "allowedDomains": ["api.example.test"]},
                )
            )
        )

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
            cwd=nested,
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "--help"]

    @pytest.mark.parametrize("override", ["--no-sandbox", "--sandbox=false"])
    def test_junie_refuses_sandbox_overrides(self, tmp_path: Path, override: str) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        sandbox.write_text(
            json.dumps(
                _junie_policy(
                    tmp_path,
                    {"unrestricted": False, "allowedDomains": ["api.example.test"]},
                )
            )
        )

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=[override],
        )

        assert res.returncode == 2
        assert "do not override the required --sandbox" in res.stderr
        assert not res.stdout

    @pytest.mark.parametrize(
        "policy",
        [
            None,
            {"unrestricted": True, "allowedDomains": ["api.example.test"]},
            {"unrestricted": False, "allowedDomains": ["*"]},
            {"unrestricted": False, "allowedDomains": ["*.example.test"]},
        ],
    )
    def test_junie_refuses_missing_or_unrestricted_policy(self, tmp_path: Path, policy: dict | None) -> None:
        home = fake_home(tmp_path)
        if policy is not None:
            sandbox = home / ".junie" / "sandbox.json"
            sandbox.parent.mkdir(parents=True)
            sandbox.write_text(json.dumps(_junie_policy(tmp_path, policy)))

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 2
        assert "network.unrestricted=false" in res.stderr
        assert not res.stdout

    @pytest.mark.parametrize(
        "entry",
        [
            ("denyRead", "~/.aws"),
            ("denyRead", "~/.junie"),
            ("denyWrite", "~/.local/share/apache-magpie/junie/agent-guard"),
            ("denyWrite", "~/.aws"),
            ("denyWrite", "~/.config/gcloud"),
            ("denyWrite", "~/.azure"),
            ("denyWrite", "~/.config/apache-magpie"),
            ("denyWrite", "project"),
        ],
    )
    def test_junie_refuses_policy_missing_required_path_denial(
        self, tmp_path: Path, entry: tuple[str, str]
    ) -> None:
        home = fake_home(tmp_path)
        sandbox = home / ".junie" / "sandbox.json"
        sandbox.parent.mkdir(parents=True)
        policy = _junie_policy(
            tmp_path,
            {"unrestricted": False, "allowedDomains": ["api.example.test"]},
        )
        missing_path = str(tmp_path / ".junie") if entry[1] == "project" else entry[1]
        policy["filesystem"][entry[0]].remove(missing_path)
        sandbox.write_text(json.dumps(policy))

        res = _run_direct(
            tmp_path,
            cli_name="junie",
            extra_env={"HOME": str(home)},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 2
        assert "credential denyRead paths" in res.stderr
        assert not res.stdout

    def test_grok_requires_sandbox_profile_and_forces_sandbox(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        _write_grok_sandbox(home, _grok_sandbox())

        res = _run_direct(
            tmp_path,
            cli_name="grok",
            extra_env={"HOME": str(home), "GH_TOKEN": "secret"},
            extra_cli_args=["--help"],
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "magpie", "--help"]
        env = _parse_env(res.stdout)
        assert env["HOME"] == str(home)
        assert "GH_TOKEN" not in env

    @pytest.mark.parametrize("extends", ["workspace", "strict"])
    def test_grok_accepts_supported_base_profiles(self, tmp_path: Path, extends: str) -> None:
        home = fake_home(tmp_path)
        _write_grok_sandbox(home, _grok_sandbox(extends=extends))

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "magpie", "--help"]

    @pytest.mark.parametrize("extends", [None, "devbox", "read-only", "off", "custom"])
    def test_grok_refuses_missing_or_other_base_profiles(self, tmp_path: Path, extends: str | None) -> None:
        home = fake_home(tmp_path)
        _write_grok_sandbox(home, _grok_sandbox(extends=extends))

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert not res.stdout

    @pytest.mark.parametrize(
        "policy",
        [
            None,
            "",
            "not toml",
            '[sandbox]\nprofile = "magpie"\n',
            "[profiles.other]\nextends = \"workspace\"\n",
            "[profiles.magpie]\nextends = \"workspace\"\nrestrict_network = true\ndeny = []\n",
        ],
    )
    def test_grok_refuses_missing_or_unusable_sandbox(self, tmp_path: Path, policy: str | None) -> None:
        home = fake_home(tmp_path)
        if policy is not None:
            _write_grok_sandbox(home, policy)

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert "[profiles.magpie]" in res.stderr
        assert not res.stdout

    @pytest.mark.parametrize("restrict_network", [False, None])
    def test_grok_refuses_unrestricted_network(self, tmp_path: Path, restrict_network: bool | None) -> None:
        home = fake_home(tmp_path)
        _write_grok_sandbox(home, _grok_sandbox(restrict_network=restrict_network))

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert not res.stdout

    @pytest.mark.parametrize(
        "entry",
        [
            "~/.aws",
            "~/.ssh",
            "~/.config/apache-magpie",
            "~/.local/share/uv/credentials",
            "~/.codex/auth.json",
            "~/.config/uv/uv.toml",
            "**/.env",
            "**/.env.*.local",
        ],
    )
    def test_grok_refuses_deny_list_missing_required_path(self, tmp_path: Path, entry: str) -> None:
        home = fake_home(tmp_path)
        deny = [item for item in json.loads(_grok_sandbox().split("deny = ", 1)[1]) if item != entry]
        _write_grok_sandbox(home, _grok_sandbox(deny=deny))

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert not res.stdout

    @pytest.mark.parametrize(
        "read_write",
        [
            None,
            [],
            ["~"],
            ["~/"],
            ["/"],
            ["~/.cache*"],
            ["~/.cache/../.."],
            ["~/.cache", "~/.local/share"],
            ["~/.cache", "~/.local/share/apache-magpie/grok"],
        ],
    )
    def test_grok_refuses_missing_or_writable_home_cache(self, tmp_path: Path, read_write: list[str] | None) -> None:
        home = fake_home(tmp_path)
        text = _grok_sandbox()
        if read_write is None:
            text = "\n".join(line for line in text.splitlines() if not line.startswith("read_write = ")) + "\n"
        else:
            text = _grok_sandbox(read_write=read_write)
        _write_grok_sandbox(home, text)

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert not res.stdout

    def test_grok_accepts_extra_grants_and_an_ancestor_deny(self, tmp_path: Path) -> None:
        home = fake_home(tmp_path)
        deny = [
            item
            for item in json.loads(_grok_sandbox().split("deny = ", 1)[1])
            if item
            not in (
                "~/.config/gh",
                "~/.config/apache-magpie",
                "~/.config/gcloud",
                "~/.config/uv/uv.toml",
            )
        ]
        deny += ["~/.config", "/srv/shared-secrets"]
        _write_grok_sandbox(
            home,
            _grok_sandbox(deny=deny, read_write=["~/.cache", "/tmp/scratch"]),
        )

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == ["--sandbox", "magpie", "--help"]

    @pytest.mark.parametrize("override", ["--sandbox", "--sandbox=workspace", "--sandbox=magpie"])
    def test_grok_refuses_sandbox_overrides(self, tmp_path: Path, override: str) -> None:
        home = fake_home(tmp_path)
        _write_grok_sandbox(home, _grok_sandbox())

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=[override])

        assert res.returncode == 2
        assert "do not override the required --sandbox" in res.stderr
        assert not res.stdout

    @pytest.mark.parametrize("target", ["home", "file"])
    def test_grok_refuses_symlinked_sandbox(self, tmp_path: Path, target: str) -> None:
        home = fake_home(tmp_path)
        real = tmp_path / "real"
        real.mkdir()
        if target == "home":
            (home / ".grok").symlink_to(real)
            (real / "sandbox.toml").write_text(_grok_sandbox())
        else:
            (home / ".grok").mkdir()
            (real / "sandbox.toml").write_text(_grok_sandbox())
            (home / ".grok" / "sandbox.toml").symlink_to(real / "sandbox.toml")

        res = _run_direct(tmp_path, cli_name="grok", extra_cli_args=["--help"])

        assert res.returncode == 2
        assert not res.stdout

    def test_worktree_flag_stripped_for_generic_cli(self, tmp_path: Path) -> None:
        # -w / --worktree is a Claude-only control flag; it must not leak into a
        # generic CLI's argv where it could be misparsed as a native flag.
        res = _run_direct(tmp_path, extra_cli_args=["-w", "run"])
        assert res.returncode == 0, res.stderr
        argv = _argv(res.stdout)
        assert "-w" not in argv
        assert "--worktree" not in argv
        assert argv == ["run"]

    def test_ssh_auth_sock_passed_through_for_generic_cli(self, tmp_path: Path) -> None:
        # SSH_AUTH_SOCK is a fixed member of the Layer 0 passthrough (RFC-AI-0002
        # § Layer 0) and must reach every harness identically, generic ones
        # included. Gating git push is a separate Layer 3 concern.
        res = _run_direct(tmp_path, extra_env={"SSH_AUTH_SOCK": "/tmp/agent.sock"})
        assert res.returncode == 0, res.stderr
        assert _parse_env(res.stdout).get("SSH_AUTH_SOCK") == "/tmp/agent.sock"

    def test_missing_cli_exits_127(self, tmp_path: Path) -> None:
        # No fake binary in tmp_path — should exit 127.
        env = {
            "PATH": str(tmp_path),
            "HOME": "/tmp",
            "USER": "testuser",
            "SHELL": "/bin/sh",
        }
        res = subprocess.run(
            [BASH, str(SCRIPT), "agent-iso", "nonexistent-cli"],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 127
        assert "not found" in res.stderr

    def test_no_cli_arg_exits_nonzero(self, tmp_path: Path) -> None:
        # Invoke as: bash agent-iso.sh agent-iso   (no CLI name given)
        env = {
            "PATH": str(tmp_path),
            "HOME": "/tmp",
            "USER": "testuser",
            "SHELL": "/bin/sh",
        }
        res = subprocess.run(
            [BASH, str(SCRIPT), "agent-iso"],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode != 0
        assert "Usage" in res.stderr


class TestGenericIsoSourced:
    """Test the ``agent-iso()`` shell function exposed when the script is sourced."""

    @pytest.fixture(autouse=True)
    def _fake_codex(self, tmp_path: Path) -> None:
        """Keep sourced Codex tests independent of the host installation."""
        _make_fake_cli(tmp_path, "codex")

    def _run_sourced(
        self,
        tmp_path: Path,
        cli_name: str = _FAKE_CLI,
        extra_env: dict | None = None,
        extra_cli_args: list | None = None,
    ) -> subprocess.CompletedProcess:
        _make_fake_cli(tmp_path, cli_name)
        env: dict[str, str] = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }
        if extra_env:
            env.update(extra_env)
        cli_args_str = " ".join(f'"{a}"' for a in (extra_cli_args or []))
        script_body = f'source "{SCRIPT}"\nagent-iso {cli_name} {cli_args_str}\n'
        return subprocess.run(
            [BASH, "-c", script_body],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )

    def test_sourced_launches_generic_cli(self, tmp_path: Path) -> None:
        res = self._run_sourced(tmp_path)
        assert res.returncode == 0, res.stderr
        assert f"[{_FAKE_CLI}-iso] running in isolated env" in res.stderr

    def test_sourced_credentials_stripped(self, tmp_path: Path) -> None:
        res = self._run_sourced(
            tmp_path,
            extra_env={"GH_TOKEN": "ghp_secret", "ANTHROPIC_API_KEY": "sk-ant-secret"},
        )
        assert res.returncode == 0, res.stderr
        env = _parse_env(res.stdout)
        assert "GH_TOKEN" not in env
        assert "ANTHROPIC_API_KEY" not in env

    def test_sourced_no_settings_injection(self, tmp_path: Path) -> None:
        res = self._run_sourced(tmp_path, extra_cli_args=["run", "hello"])
        assert res.returncode == 0, res.stderr
        argv = _argv(res.stdout)
        assert "--settings" not in argv
        assert argv == ["run", "hello"]

    def test_codex_iso_disables_login_shells(self, tmp_path: Path) -> None:
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }
        script_body = f'source "{SCRIPT}"\ncodex-iso exec "check the environment"\n'
        res = subprocess.run(
            [BASH, "-c", script_body],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == [
            "-c",
            "allow_login_shell=false",
            "exec",
            "check the environment",
        ]

    @pytest.mark.parametrize(
        "override",
        [
            ["-c", "allow_login_shell=true"],
            ["--config", "allow_login_shell=true"],
            ["--config=allow_login_shell=true"],
            ["-c=allow_login_shell=true"],
            ["-callow_login_shell=true"],
        ],
    )
    @pytest.mark.parametrize("position", ["before", "after"])
    def test_codex_iso_rejects_login_shell_override(
        self,
        tmp_path: Path,
        override: list[str],
        position: str,
    ) -> None:
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }
        args = [*override, "exec"] if position == "before" else ["exec", *override]
        res = subprocess.run(
            [
                BASH,
                "-c",
                'source "$1"; shift; codex-iso "$@"',
                "bash",
                str(SCRIPT),
                *args,
            ],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )

        assert res.returncode == 2
        assert "do not override the required allow_login_shell=false setting" in res.stderr
        assert not res.stdout

    def test_codex_iso_stops_config_scan_at_separator(self, tmp_path: Path) -> None:
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }
        res = subprocess.run(
            [
                BASH,
                "-c",
                'source "$1"; shift; codex-iso "$@"',
                "bash",
                str(SCRIPT),
                "exec",
                "--",
                "--config=allow_login_shell=true",
            ],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )

        assert res.returncode == 0, res.stderr
        assert _argv(res.stdout) == [
            "-c",
            "allow_login_shell=false",
            "exec",
            "--",
            "--config=allow_login_shell=true",
        ]

    def test_sourced_different_cli_names(self, tmp_path: Path) -> None:
        for cli in ("codex", "cursor", "agy"):
            _make_fake_cli(tmp_path, cli)
            env: dict[str, str] = {
                "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(fake_home(tmp_path)),
                "USER": "testuser",
                "SHELL": "/bin/sh",
                "TERM": "xterm",
                "LANG": "en_US.UTF-8",
            }
            script_body = f'source "{SCRIPT}"\nagent-iso {cli}\n'
            res = subprocess.run(
                [BASH, "-c", script_body],
                check=False,
                env=env,
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
            )
            assert res.returncode == 0, f"CLI {cli!r} failed: {res.stderr}"
            assert f"[{cli}-iso] running in isolated env" in res.stderr

    def test_sourced_copilot_alias_launches_isolated_cli(self, tmp_path: Path) -> None:
        _make_fake_cli(tmp_path, "copilot")
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/bash",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
            "GH_TOKEN": "ghp_secret",
        }
        res = subprocess.run(
            [BASH, "--noprofile", "--norc", "-ic", f'source "{SCRIPT}"\ncopilot\n'],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert "[copilot-iso] running in isolated env" in res.stderr
        env = _parse_env(res.stdout)
        assert "GH_TOKEN" not in env
        assert env["COPILOT_DISABLE_LOGIN_SHELL_ENV"] == "1"

    def test_copilot_disables_login_shell_environment_read(self, tmp_path: Path) -> None:
        res = _run_direct(
            tmp_path,
            "copilot",
            extra_env={
                "COPILOT_DISABLE_LOGIN_SHELL_ENV": "0",
                "AGENT_ISO_ALLOW": "COPILOT_DISABLE_LOGIN_SHELL_ENV",
                "MAGPIE_LOGIN_PROBE": "leaked",
            },
        )
        assert res.returncode == 0, res.stderr
        env = _parse_env(res.stdout)
        assert env["COPILOT_DISABLE_LOGIN_SHELL_ENV"] == "1"
        assert "MAGPIE_LOGIN_PROBE" not in env

    def test_sourced_supported_aliases_are_all_defined(self, tmp_path: Path) -> None:
        aliases = {
            "claude": "claude-iso",
            "opencode": "opencode-iso",
            "grok": "grok-iso",
            "kiro-cli": "kiro-iso",
            "junie": "junie-iso",
            "codex": "codex-iso",
            "cursor-agent": "cursor-agent-iso",
            "agy": "agy-iso",
            "pi": "pi-iso",
            "goose": "goose-iso",
            "aider": "aider-iso",
            "copilot": "copilot-iso",
        }
        alias_checks = "; ".join(f"alias {name}" for name in aliases)
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/bash",
        }
        res = subprocess.run(
            [BASH, "--noprofile", "--norc", "-ic", f'source "{SCRIPT}"\n{alias_checks}\n'],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        for name, target in aliases.items():
            assert f"alias {name}='{target}'" in res.stdout

    def test_sourced_aliases_can_be_excluded(self, tmp_path: Path) -> None:
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/bash",
            "AGENT_ISO_EXCLUDE": "claude,codex",
            "AGENT_ISO_DISABLE_COPILOT": "1",
        }
        res = subprocess.run(
            [
                BASH,
                "--noprofile",
                "--norc",
                "-ic",
                (
                    f'source "{SCRIPT}"\n'
                    "printf 'claude=%s\\n' \"$(alias claude 2>/dev/null || true)\"\n"
                    "printf 'codex=%s\\n' \"$(alias codex 2>/dev/null || true)\"\n"
                    "printf 'grok=%s\\n' \"$(alias grok 2>/dev/null || true)\"\n"
                    "printf 'copilot=%s\\n' \"$(alias copilot 2>/dev/null || true)\"\n"
                    "type agent-iso\n"
                ),
            ],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert "claude=" in res.stdout and "claude-iso" not in res.stdout
        assert "codex=" in res.stdout and "codex-iso" not in res.stdout
        assert "grok='grok-iso'" in res.stdout
        assert "copilot=" in res.stdout and "copilot-iso" not in res.stdout
        assert "agent-iso is a function" in res.stdout

    @pytest.mark.parametrize("shell", ["bash", "zsh"])
    @pytest.mark.parametrize(
        ("exclude", "aliased"),
        [("kiro-cli", False), ("kiro", False), ("claude,kiro-cli", False), ("", True)],
    )
    def test_kiro_alias_is_excluded_by_its_alias_name_or_harness_name(
        self, tmp_path: Path, shell: str, exclude: str, aliased: bool
    ) -> None:
        # The alias is `kiro-cli` while the harness is `kiro`, so either name must drop it.
        shell_bin = shutil.which(shell)
        if shell_bin is None:
            pytest.skip(f"{shell} not installed")
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": shell_bin,
            "AGENT_ISO_EXCLUDE": exclude,
        }
        startup_flags = ["--noprofile", "--norc"] if shell == "bash" else ["-f"]
        res = subprocess.run(
            [shell_bin, *startup_flags, "-ic", f'source "{SCRIPT}"\nprintf \'kiro=%s\\n\' "$(alias kiro-cli 2>/dev/null || true)"\n'],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert ("kiro-iso" in res.stdout) is aliased, res.stdout

    @pytest.mark.parametrize(
        ("alias_name", "cli_name"),
        [
            ("codex", "codex"),
            ("cursor-agent", "cursor-agent"),
            ("agy", "agy"),
            ("grok", "grok"),
            ("pi", "pi"),
            ("aider", "aider"),
        ],
    )
    def test_sourced_supported_alias_launches_isolated_cli(
        self, tmp_path: Path, alias_name: str, cli_name: str
    ) -> None:
        _make_fake_cli(tmp_path, cli_name)
        if cli_name == "grok":
            _write_grok_sandbox(fake_home(tmp_path), _grok_sandbox())
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/bash",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }
        res = subprocess.run(
            [BASH, "--noprofile", "--norc", "-ic", f'source "{SCRIPT}"\n{alias_name}\n'],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert f"[{cli_name}-iso] running in isolated env" in res.stderr

    def test_sourced_no_cli_arg_exits_nonzero(self, tmp_path: Path) -> None:
        # Sourced `agent-iso` with no CLI must match the direct-exec path: a
        # usage hint and a non-zero exit, not a confusing "'' not found".
        env = {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
        }
        res = subprocess.run(
            [BASH, "-c", f'source "{SCRIPT}"\nagent-iso\n'],
            check=False,
            env=env,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode != 0
        assert "Usage" in res.stderr


class TestGenericIsoSymlink:
    """The direct-exec ``case "agent-iso")`` branch: a symlink named exactly
    ``agent-iso`` takes its first positional arg as the harness CLI name."""

    @staticmethod
    def _env(tmp_path: Path) -> dict:
        return {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }

    def test_symlink_named_agent_iso_launches_cli(self, tmp_path: Path) -> None:
        _make_fake_cli(tmp_path)
        link = tmp_path / "agent-iso"
        link.symlink_to(SCRIPT)
        res = subprocess.run(
            [BASH, str(link), _FAKE_CLI, "run", "hello"],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr
        assert f"[{_FAKE_CLI}-iso] running in isolated env" in res.stderr
        assert _argv(res.stdout) == ["run", "hello"]

    def test_symlink_named_agent_iso_no_cli_arg_exits_nonzero(self, tmp_path: Path) -> None:
        link = tmp_path / "agent-iso"
        link.symlink_to(SCRIPT)
        res = subprocess.run(
            [BASH, str(link)],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode != 0
        assert "Usage" in res.stderr


class TestSourcedDoesNotReplaceTheShell:
    """Sourced mode must not `exec` — the current process is the user's shell.

    When the script is sourced from an rc file, ``agent-iso`` / ``claude-iso``
    are shell functions running *in* the interactive shell. `exec`ing the
    agent there replaces that shell: quitting the agent closes the terminal,
    and an exec that fails (lost permission bit, bad interpreter, binary
    swapped mid-upgrade) takes the shell down with it. Sourced mode runs the
    agent as a child and returns its status; direct exec still `exec`s.
    """

    @staticmethod
    def _env(tmp_path: Path) -> dict:
        return {
            "PATH": f"{fake_bin(tmp_path)}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(fake_home(tmp_path)),
            "USER": "testuser",
            "SHELL": "/bin/sh",
            "TERM": "xterm",
            "LANG": "en_US.UTF-8",
        }

    @staticmethod
    def _fake_cli_exiting(tmp_path: Path, name: str, code: int) -> None:
        fake = fake_bin(tmp_path) / name
        fake.write_text(f'#!/bin/sh\necho "AGENT RAN"\nexit {code}\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    def test_sourced_shell_survives_the_agent(self, tmp_path: Path) -> None:
        # The line after the launcher must still run: proof the shell was not
        # replaced by the agent process.
        self._fake_cli_exiting(tmp_path, _FAKE_CLI, 0)
        res = subprocess.run(
            [
                BASH,
                "-c",
                f'source "{SCRIPT}"\nagent-iso {_FAKE_CLI}\necho AFTER_AGENT\n',
            ],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert "AGENT RAN" in res.stdout, res.stderr
        assert "AFTER_AGENT" in res.stdout, "sourced launcher exec'd and replaced the shell"

    def test_sourced_returns_the_agent_exit_status(self, tmp_path: Path) -> None:
        self._fake_cli_exiting(tmp_path, _FAKE_CLI, 3)
        res = subprocess.run(
            [BASH, "-c", f'source "{SCRIPT}"\nagent-iso {_FAKE_CLI}\necho "RC=$?"\n'],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert "RC=3" in res.stdout, res.stderr

    def test_sourced_shell_survives_a_failed_launch(self, tmp_path: Path) -> None:
        # On PATH, exec-bit set, but the shebang names an interpreter that does
        # not exist — the "binary swapped mid-upgrade" case. `exec` would abort
        # the shell here; a child process just reports the failure.
        broken = fake_bin(tmp_path) / "broken-cli"
        broken.write_text("#!/nonexistent/interpreter\n")
        broken.chmod(broken.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        res = subprocess.run(
            [
                BASH,
                "-c",
                f'source "{SCRIPT}"\nagent-iso broken-cli\necho "SURVIVED RC=$?"\n',
            ],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        # The shell reaching the next line at all is the assertion. The exact
        # status is left to the platform: a failed launch is 126 or 127
        # depending on how the kernel and shell classify the unrunnable file.
        assert "SURVIVED RC=" in res.stdout, res.stderr
        rc = int(res.stdout.split("SURVIVED RC=")[1].split()[0])
        assert rc != 0, f"expected a non-zero status for a failed launch, got {rc}"

    def test_sourced_claude_iso_shell_survives(self, tmp_path: Path) -> None:
        # Same contract for the named per-agent launchers, not just `agent-iso`.
        self._fake_cli_exiting(tmp_path, "claude", 0)
        res = subprocess.run(
            [BASH, "-c", f'source "{SCRIPT}"\nclaude-iso\necho AFTER_AGENT\n'],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert "AFTER_AGENT" in res.stdout, "claude-iso exec'd and replaced the shell"

    @pytest.mark.parametrize("shell", ["bash", "zsh"])
    @pytest.mark.parametrize("entry", ["claude-iso", f"agent-iso {_FAKE_CLI}"])
    def test_snapshot_replayed_launcher_survives(self, tmp_path: Path, shell: str, entry: str) -> None:
        # Claude Code's Bash tool does not source the rc file: it replays a
        # snapshot of the user's functions and aliases (`typeset -f`), which
        # carries no plain variables. The launcher must still run the agent as
        # a child there, so the command after it keeps running.
        shell_bin = shutil.which(shell)
        if shell_bin is None:
            pytest.skip(f"{shell} not installed")
        self._fake_cli_exiting(tmp_path, "claude", 0)
        self._fake_cli_exiting(tmp_path, _FAKE_CLI, 0)
        snapshot = tmp_path / "snapshot.sh"
        dump = subprocess.run(
            [shell_bin, "-c", f'source "{SCRIPT}"\ntypeset -f > "{snapshot}"\n'],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert dump.returncode == 0, dump.stderr
        res = subprocess.run(
            [
                shell_bin,
                "-c",
                "\n".join(
                    [
                        f'source "{snapshot}"',
                        'echo "FLAG=[${_AGENT_ISO_SOURCED-unset}]"',
                        entry,
                        "echo AFTER_AGENT",
                        "",
                    ]
                ),
            ],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        # Precondition: the replay really dropped the global, as a snapshot does.
        assert "FLAG=[unset]" in res.stdout, res.stdout
        assert "AGENT RAN" in res.stdout, res.stderr
        assert "AFTER_AGENT" in res.stdout, f"{entry} exec'd and replaced the snapshot shell"

    def test_direct_exec_still_execs(self, tmp_path: Path) -> None:
        # The direct-exec path exists only to become the agent, so it must
        # keep `exec`ing — the agent replaces this process, not a child of it.
        self._fake_cli_exiting(tmp_path, _FAKE_CLI, 3)
        res = subprocess.run(
            [BASH, str(SCRIPT), "agent-iso", _FAKE_CLI],
            check=False,
            env=self._env(tmp_path),
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 3, res.stderr
