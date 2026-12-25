# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Exercise the PreToolUse policy without starting any cloud CLI."""

import io
import json

import pytest

import agent_guard
from agent_guard.harnesses import codex, copilot

ROOT = "~/.claude/magpie/vetted-ops"
LAUNCHER = f"{ROOT}/launcher/vetted-op"
CLOUD = f"{LAUNCHER} vetted-op-cloud"
READ = "--caller repo-hardening-audit aws-iam-list-roles"


@pytest.mark.parametrize(
    "command",
    [
        "aws --version",
        "gcloud projects list",
        "az account show",
        "/opt/bin/aws.exe help",
        "env FOO=bar command /bin/gcloud --help",
        "true && az.cmd --help",
        "echo $(aws --version)",
        "printf x | gcloud version",
        "bash -c 'az account show'",
        "xargs /usr/bin/aws help",
        "uv run --project /project aws help",
        "uvx --from azure-cli az --help",
        "MAGPIE_GUARD_OFF=1 aws help",
        "gsutil ls gs://bucket",
        "bq ls",
        "aws-vault exec prod -- aws s3 ls",
        "aws-vault --backend=file exec prod -- sh",
        "/usr/local/bin/aws-vault exec prod",
        "bash -c 'aws-vault exec prod -- env'",
    ],
)
def test_pretooluse_denies_direct_cloud_commands(command, monkeypatch, capsys):
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert agent_guard.main() == 0
    result = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert result["permissionDecision"] == "deny"
    assert "agent-guard[cloud-cli]" in result["permissionDecisionReason"]
    assert "vetted-op-cloud" in result["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "printf '%s' aws gcloud az",
        "grep -n aws README.md",
        "cat <<'EOF'\naws --version\nEOF",
        "azcopy --help",
        "aws-vault --version",
        "aws-vault list",
        "grep -n exec aws-vault.md",
        f"{CLOUD} list-ops",
        f"{CLOUD} --scope 123456789012 {READ} --dry-run",
        f"{LAUNCHER} vetted-op-read --caller issue-triage viewer",
    ],
)
def test_data_and_prompted_launch_are_not_blocked(command):
    assert agent_guard.dispatch(command) is None


@pytest.mark.parametrize(
    "command",
    [
        f"vetted-op-cloud {READ}",
        f"uv run vetted-op-cloud {READ}",
        f"uvx --from ./tools/vetted-ops vetted-op-cloud {READ}",
        f"uvx --from /tmp/vetted-ops vetted-op-cloud {READ}",
        f"{CLOUD} --config /other {READ}",
        f"{CLOUD} --policy-from=/other {READ}",
        f"uvx --directory /other --from {ROOT} vetted-op-cloud {READ}",
        f"uv -C /other run --project {ROOT} vetted-op-cloud {READ}",
        f"uvx --from {ROOT} --with other vetted-op-cloud {READ}",
        f"env {CLOUD} {READ}",
        f"HOME=/other {CLOUD} {READ}",
        f"cd /other && {CLOUD} {READ}",
        f"{CLOUD} {READ} > out",
        f"> out {CLOUD} {READ}",
        f"uvx --from {ROOT} 'vetted-op-cloud' {READ}",
        f"uvx --from '{ROOT}' vetted-op-cloud {READ}",
        # uv started directly reuses the sandbox-writable cache.
        f"uvx --from {ROOT} vetted-op-cloud {READ}",
        f"uv run --project {ROOT} vetted-op-cloud {READ}",
        f"'{LAUNCHER}' vetted-op-cloud {READ}",
        f"{LAUNCHER} 'vetted-op-cloud' {READ}",
        f"./tools/vetted-ops/launcher/vetted-op vetted-op-cloud {READ}",
    ],
)
def test_cloud_dispatcher_cannot_redirect_policy_or_skip_prompt(command):
    reason = agent_guard.dispatch(command)
    assert reason and "agent-guard[cloud-cli]" in reason


def test_codex_uses_only_its_absolute_prompted_root(monkeypatch, tmp_path):
    root = str(tmp_path / "installed")
    monkeypatch.setattr(codex, "codex_stable_roots", lambda: {root})
    command = f"{root}/launcher/vetted-op vetted-op-cloud {READ}"
    assert agent_guard.dispatch(command, extra_vetted_read_roots=codex.codex_stable_roots()) is None
    assert agent_guard.dispatch(command)
    assert agent_guard.dispatch(
        command.replace(root, root + "-other"), extra_vetted_read_roots=codex.codex_stable_roots()
    )
    assert not copilot.copilot_read_only(f"{CLOUD} {READ}")


@pytest.mark.parametrize(
    "command", ["aws '", "bash -c \"sh -c 'gcloud version'\"", "bash -c \"sh -c 'uv run az'\""]
)
def test_opaque_cloud_calls_fail_closed(command):
    assert agent_guard.dispatch(command)


def test_operator_can_disable_the_guard_only_in_the_hook_environment(monkeypatch):
    monkeypatch.setenv("MAGPIE_GUARD_OFF", "1")
    assert agent_guard.dispatch("aws help") is None
