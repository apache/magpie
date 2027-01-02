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

"""Tests for the user-scope Antigravity profile checks of sandbox-lint."""

import copy
import json
from pathlib import Path

import pytest

from sandbox_lint import main
from sandbox_lint.antigravity import (
    GH_API_MUTATION,
    check_antigravity_hooks,
    check_antigravity_settings,
    required_rules,
)

TOOL_ROOT = Path(__file__).resolve().parents[1]
PROFILE = TOOL_ROOT.parent / "agent-isolation" / "antigravity"
BASELINE = json.loads((TOOL_ROOT / "expected.json").read_text())
SETTINGS = json.loads((PROFILE / "settings.json").read_text())
HOOKS = json.loads((PROFILE / "hooks.json").read_text())


def test_shipped_profile_passes() -> None:
    assert check_antigravity_settings(SETTINGS, BASELINE) == []
    assert check_antigravity_hooks(HOOKS) == []


def test_cli_lints_shipped_profile_directory(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--antigravity", str(PROFILE)]) == 0
    assert "sandbox-lint: OK" in capsys.readouterr().out


def test_cli_reads_hooks_from_a_separate_file(tmp_path: Path) -> None:
    # The user's live profile keeps hooks in ~/.gemini/config, not beside settings.json.
    # The install merge writes absolute home paths, which is what a live profile must hold.
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps(SETTINGS).replace("(~/", f"({Path.home()}/"))
    hooks = tmp_path / "config" / "hooks.json"
    hooks.parent.mkdir()
    hooks.write_text(json.dumps(HOOKS))
    assert main(["--antigravity", str(settings), "--antigravity-hooks", str(hooks)]) == 0


def test_a_live_profile_with_tilde_rules_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Whether Antigravity expands ~ in path rules is unverified, so a live ~/ deny may enforce nothing.
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps(SETTINGS))
    (tmp_path / "hooks.json").write_text(json.dumps(HOOKS))
    assert main(["--antigravity", str(settings)]) == 1
    assert "read_file(~/.ssh) uses ~/" in capsys.readouterr().err


def test_live_check_reports_each_tilde_rule() -> None:
    errors = check_antigravity_settings(SETTINGS, BASELINE, home="/home/maintainer", live=True)
    assert any("(/home/maintainer/.ssh)" in e for e in errors)


def test_required_rules_follow_the_claude_baseline() -> None:
    deny, ask = required_rules(BASELINE)
    assert "read_file(~/.ssh)" in deny
    assert "command(gh auth token)" in deny
    assert "write_file(.agents/hooks.json)" in deny
    for path in (".aws", ".config/gcloud", ".azure", ".config/apache-magpie/cloud"):
        assert f"write_file(~/{path})" in deny
    assert "command(git push)" in ask
    assert "command(gh pr create)" in ask
    assert ask.count(GH_API_MUTATION) == 1
    assert [rule for rule in deny + ask if "~/.claude" in rule] == ["read_file(~/.claude/.credentials.json)"]


def _allow_errors(rule: str, *deny: str) -> list[str]:
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["allow"].append(rule)
    settings["permissions"]["deny"] += deny
    return check_antigravity_settings(settings, BASELINE, home="/home/maintainer")


@pytest.mark.parametrize(
    ("allow", "denied"),
    [
        ("write_file(~/.cache)", "Edit(~/.cache/prek/**)"),
        ("write_file(~/.cache/)", "Edit(~/.cache/p10k-*)"),
        ("write_file(~/.cache/*)", "Edit(~/.cache/gitstatus/**)"),
        ("write_file(/home/maintainer/.cache)", "Edit(~/.cache/pre-commit/**)"),
        ("write_file(~/.cache/prek)", "Edit(~/.cache/prek/**)"),
        ("write_file(~/.cache/prek/hooks)", "Edit(~/.cache/prek/**)"),
        ("write_file(~/.cache/p10k-me/x)", "Edit(~/.cache/p10k-*/**)"),
        ("write_file(~)", "Edit(~/.claude/scripts/**)"),
        ("write_file(/home/maintainer)", "Edit(~/.claude/scripts/**)"),
        ("write_file(/)", "Edit(~/.claude/scripts/**)"),
    ],
)
def test_a_write_allow_that_covers_a_baseline_edit_deny_is_reported(allow: str, denied: str) -> None:
    assert any(denied in e and "covers a path" in e for e in _allow_errors(allow))


@pytest.mark.parametrize(
    "allow", ["write_file(~/.cache/prek-other)", "write_file(~/.cache/uv/x)", "write_file(/tmp/build-output)"]
)
def test_a_write_allow_beside_the_baseline_denies_passes(allow: str) -> None:
    assert _allow_errors(allow) == []


def test_a_deny_rule_keeps_a_covered_path_closed() -> None:
    rule = "write_file(~/.cache/prek)"
    assert _allow_errors(rule) != []
    assert _allow_errors(rule, "write_file(~/.cache/prek)") == []
    assert not any(
        "cache/prek/" in e for e in _allow_errors("write_file(~/.cache)", "write_file(~/.cache/prek)")
    )


def test_absolute_home_paths_match_the_shipped_form() -> None:
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["deny"] = [
        rule.replace("(~/", "(/home/maintainer/") for rule in settings["permissions"]["deny"]
    ]
    assert check_antigravity_settings(settings, BASELINE, home="/home/maintainer") == []


@pytest.mark.parametrize(
    "key, value, message",
    [
        ("enableTerminalSandbox", False, "enableTerminalSandbox must be true"),
        ("toolPermission", "always-proceed", "toolPermission must be one of"),
        ("allowNonWorkspaceAccess", True, "allowNonWorkspaceAccess must be false"),
        ("agentMode", "auto", "agentMode must be"),
        ("agentMode", "accept-edits", "agentMode must be"),
        ("agentMode", "default", "agentMode must be"),
    ],
)
def test_weakened_setting_is_reported(key: str, value: object, message: str) -> None:
    settings = {**SETTINGS, key: value}
    assert any(message in e for e in check_antigravity_settings(settings, BASELINE))


def test_unset_agent_mode_is_reported() -> None:
    # agy 1.5.7 made Auto the default for a settings file with no agentMode.
    settings = {k: v for k, v in SETTINGS.items() if k != "agentMode"}
    assert any("unset agentMode starts in Auto" in e for e in check_antigravity_settings(settings, BASELINE))


@pytest.mark.parametrize("key", ["deny", "ask"])
def test_missing_required_rule_is_reported(key: str) -> None:
    settings = copy.deepcopy(SETTINGS)
    removed = settings["permissions"][key].pop(0)
    errors = check_antigravity_settings(settings, BASELINE)
    assert f"settings.json: permissions.{key} is missing {removed}" in errors


@pytest.mark.parametrize("rule", ["command(*)", "write_file(*)", "unsandboxed(git push)"])
def test_broad_allow_is_reported(rule: str) -> None:
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["allow"].append(rule)
    assert any(rule in e for e in check_antigravity_settings(settings, BASELINE))


@pytest.mark.parametrize("rule", ["command(gh auth status)", "command(gh auth)"])
def test_gh_auth_allow_is_reported(rule: str) -> None:
    # Command rules match as a literal prefix: an allow for gh auth status
    # also runs gh auth status --show-token without a prompt.
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["allow"].append(rule)
    assert any(f"must not grant {rule}" in e for e in check_antigravity_settings(settings, BASELINE))


@pytest.mark.parametrize("rule", ["command(gh)", "command(gh auth status --show-token)"])
def test_shorter_gh_allow_without_the_ask_is_reported(rule: str) -> None:
    # A shorter prefix such as gh also matches gh auth status --show-token; only the
    # gh auth status ask keeps it from running without a prompt.
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["ask"].remove("command(gh auth status)")
    settings["permissions"]["allow"].append("command(gh)")
    if rule != "command(gh)":
        settings["permissions"]["ask"].append(rule)
    errors = check_antigravity_settings(settings, BASELINE)
    assert any("must not grant command(gh)" in e for e in errors)


def test_shorter_gh_allow_under_the_ask_is_not_reported() -> None:
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["allow"].append("command(gh)")
    errors = check_antigravity_settings(settings, BASELINE)
    assert not any("must not grant command(gh)" in e for e in errors)


def test_missing_gh_auth_status_ask_is_reported() -> None:
    settings = copy.deepcopy(SETTINGS)
    settings["permissions"]["ask"].remove("command(gh auth status)")
    errors = check_antigravity_settings(settings, BASELINE)
    assert "settings.json: permissions.ask is missing command(gh auth status)" in errors


def test_shipped_profile_does_not_allow_gh_browse() -> None:
    assert "command(gh browse)" not in SETTINGS["permissions"]["allow"]


def test_shipped_profile_asks_for_gh_auth_status() -> None:
    permissions = SETTINGS["permissions"]
    assert not [rule for rule in permissions["allow"] if rule.startswith("command(gh auth")]
    assert "command(gh auth status)" in permissions["ask"]


def _guard(command: str, matcher: str = "run_command", **extra: object) -> dict:
    return {
        "magpie-agent-guard": {
            **extra,
            "PreToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": command}]}],
        }
    }


#: The shipped guard command, and one pointed at a framework checkout instead.
SHIPPED = HOOKS["magpie-agent-guard"]["PreToolUse"][0]["hooks"][0]["command"]
ENGINE = "${HOME}/.gemini/config/plugins/magpie/tools/agent-guard/src"
CHECKOUT = SHIPPED.replace(ENGINE, "/opt/magpie/tools/agent-guard/src")
LAUNCHER = '"$HOME/.local/bin/magpie-python"'
GUARD = 'PYTHONPATH="' + ENGINE + '" ' + LAUNCHER + " -m agent_guard --antigravity"
ENGINE_CHECK = '[ -f "' + ENGINE + '/agent_guard/__init__.py" ]'
DENY = '"decision": "deny"'


def _nth_deny_as(command: str, n: int, decision: str) -> str:
    """Rewrite the ``n``-th fallback's decision."""
    at = -1
    for _ in range(n + 1):
        at = command.index(DENY, at + 1)
    return command[:at] + DENY.replace("deny", decision) + command[at + len(DENY) :]


def test_the_shipped_command_has_the_engine_path_the_tests_replace() -> None:
    assert SHIPPED.count(ENGINE) == 2
    assert ENGINE_CHECK in SHIPPED
    assert GUARD in SHIPPED
    assert SHIPPED.count(DENY) == 3


@pytest.mark.parametrize(
    "hooks, ok",
    [
        (_guard(SHIPPED), True),
        (_guard(CHECKOUT), True),
        (_guard(SHIPPED, matcher="*"), True),
        (_guard(SHIPPED, matcher="run_command|view_file"), True),
        (_guard(SHIPPED, matcher="view_file"), False),
        (_guard(SHIPPED, enabled=False), False),
        ({**_guard(SHIPPED), "second": _guard(SHIPPED)["magpie-agent-guard"]}, False),
        ({}, False),
    ],
)
def test_guard_registration(hooks: dict, ok: bool) -> None:
    assert (check_antigravity_hooks(hooks) == []) is ok


@pytest.mark.parametrize(
    "command",
    [
        # Retired forms: on a python3 older than 3.14 they exit 1, a non-blocking hook error.
        'python3 "/opt/magpie/tools/agent-guard/src/agent_guard/__init__.py" --antigravity',
        'magpie-python "/opt/magpie/tools/agent-guard/src/agent_guard/__init__.py" --antigravity',
        SHIPPED.replace(LAUNCHER + " -m", "python3 -m"),
        # The guard without its fallbacks: a missing launcher or engine, or a failing
        # guard, exits non-zero, which Antigravity ignores.
        GUARD,
        'PYTHONPATH="/opt/src" exec magpie-python -m agent_guard --antigravity',
        SHIPPED.rsplit(" || printf", 1)[0],
        SHIPPED.replace(ENGINE_CHECK + " || ", "true || ", 1),
        # A preflight or fallback that exits non-zero or allows.
        SHIPPED.replace("exit 0;", "exit 2;", 1),
        SHIPPED.replace("exit 0;", "exit 2;").replace("exit 2;", "exit 0;", 1),
        _nth_deny_as(SHIPPED, 0, "allow"),
        _nth_deny_as(SHIPPED, 1, "allow"),
        _nth_deny_as(SHIPPED, 2, "allow"),
        # A fallback whose reason breaks the JSON or the shell quoting.
        SHIPPED.replace("blocked, the guard did not start", 'blocked, the "guard" did not start'),
        SHIPPED.replace("blocked, the guard did not start", "blocked, the guard didn't start"),
        SHIPPED.replace("blocked, the guard did not start", "blocked, the guard\\ did not start"),
        SHIPPED.replace("blocked, the guard did not start", "blocked, the guard\ndid not start"),
        # The engine checked is not the engine run.
        SHIPPED.replace('PYTHONPATH="' + ENGINE, 'PYTHONPATH="/tmp/other/src'),
        # Never reached, switched off, or its decision discarded.
        "exit 0; " + SHIPPED,
        "printf '%s\\n' '{\"decision\": \"allow\"}'; exit 0; " + SHIPPED,
        "false && " + SHIPPED,
        "export MAGPIE_GUARD_OFF=1; " + SHIPPED,
        "MAGPIE_GUARD_OFF=1 " + SHIPPED,
        "exec >/dev/null; " + SHIPPED,
        SHIPPED + " >/dev/null",
        SHIPPED.replace(LAUNCHER + " -m", LAUNCHER + " -I -m"),
        SHIPPED.replace(LAUNCHER + " -m", "/tmp/x/magpie-python -m"),
        # The launcher looked up on PATH.
        SHIPPED.replace(LAUNCHER + " -m", "magpie-python -m"),
        SHIPPED.replace("[ -x " + LAUNCHER + " ]", "command -v magpie-python >/dev/null 2>&1"),
        SHIPPED.replace("--antigravity", "--gemini"),
        SHIPPED.replace(ENGINE, ""),
        SHIPPED.replace(ENGINE, "$(evil)"),
    ],
)
def test_any_other_guard_command_is_refused(command: str) -> None:
    assert command != SHIPPED
    assert check_antigravity_hooks(_guard(command)) != []


def test_the_error_names_another_agent_guard_entry() -> None:
    (error,) = check_antigravity_hooks(_guard('python3 "/opt/agent_guard/__init__.py" --antigravity'))
    assert "tools/agent-isolation/antigravity/hooks.json" in error
    assert "another form" in error
    (error,) = check_antigravity_hooks({})
    assert "another form" not in error


def test_default_antigravity_profile_has_no_asf_network_grants() -> None:
    """User-scope defaults must not grant ASF-only network access."""
    asf_hosts = (
        "lists.apache.org",
        "dist.apache.org",
        "repository.apache.org",
        "downloads.apache.org",
        "archive.apache.org",
        "cveprocess.apache.org",
    )

    allows = SETTINGS["permissions"]["allow"]

    for host in asf_hosts:
        assert f"read_url({host})" not in allows

    # General-purpose public services remain available.
    assert "read_url(github.com)" in allows
    assert "read_url(pypi.org)" in allows
    assert "read_url(cve.org)" in allows
