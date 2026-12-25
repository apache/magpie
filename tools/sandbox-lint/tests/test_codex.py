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

"""Tests for the Codex project-profile invariants of sandbox-lint."""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from sandbox_lint import main
from sandbox_lint.codex import _parse_rules, check_codex_invariants

SAFE_CONFIG = {
    "sandbox_mode": "workspace-write",
    "approval_policy": "on-request",
    "sandbox_workspace_write": {"network_access": False},
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "^Bash$",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 tools/agent-guard/src/agent_guard/__init__.py --codex",
                    }
                ],
            }
        ]
    },
}
SAFE_RULES = """
prefix_rule(pattern = ["git", "push"], decision = "prompt")
prefix_rule(pattern = ["gh", "pr", "create"], decision = "prompt")
prefix_rule(pattern = ["gh", "issue", "create"], decision = "prompt")
prefix_rule(pattern = [["aws", "gcloud", "az", "gsutil", "bq", "aws-vault"]], decision = "forbidden")
prefix_rule(pattern = ["gh", "auth", ["token", "refresh"]], decision = "forbidden")
prefix_rule(pattern = ["gh", "api"], decision = "prompt")
"""


def test_repository_codex_profile_is_clean(
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = Path(__file__).resolve().parents[3]
    assert main(["--codex", str(repo / ".codex")]) == 0
    assert "OK" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("key", "value", "needle"),
    [
        ("sandbox_mode", "danger-full-access", "sandbox_mode"),
        ("approval_policy", "never", "approval_policy"),
    ],
)
def test_unsafe_top_level_config_is_flagged(key: str, value: str, needle: str) -> None:
    config = dict(SAFE_CONFIG)
    config[key] = value
    errors = check_codex_invariants(config, SAFE_RULES)
    assert any(needle in error for error in errors)


def test_network_access_must_be_false() -> None:
    config = dict(SAFE_CONFIG)
    config["sandbox_workspace_write"] = {"network_access": True}
    errors = check_codex_invariants(config, SAFE_RULES)
    assert any("network_access" in error for error in errors)


def test_required_hitl_rules_are_checked() -> None:
    errors = check_codex_invariants(SAFE_CONFIG, "")
    assert any("prefix_rule" in error for error in errors)


def test_release_download_cannot_be_unconditionally_allowed() -> None:
    rules = SAFE_RULES + ('\nprefix_rule(pattern = ["gh", "release", "download"], decision = "allow")\n')
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("release download" in error for error in errors)


def test_commented_out_rule_does_not_satisfy_invariants() -> None:
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["git", "push"], decision = "prompt")',
        '# prefix_rule(pattern = ["git", "push"], decision = "prompt")',
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("git push" in error for error in errors)


def test_indented_and_multiline_comments_are_ignored() -> None:
    # Indented comments and a fully commented-out multiline declaration
    # must not satisfy the git-push invariant.
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["git", "push"], decision = "prompt")',
        '    # prefix_rule(pattern = ["git", "push"], decision = "prompt")\n'
        "# prefix_rule(\n"
        '#     pattern = ["git", "push"],\n'
        '#     decision = "prompt",\n'
        "# )",
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("git push" in error for error in errors)


def test_multiline_rule_declaration_is_recognized() -> None:
    # The committed magpie.rules uses one-argument-per-line declarations;
    # the block parser must see them exactly like single-line rules.
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["git", "push"], decision = "prompt")',
        'prefix_rule(\n    pattern = ["git", "push"],\n    decision = "prompt",\n)',
    )
    assert check_codex_invariants(SAFE_CONFIG, rules) == []


def test_allow_rule_ending_in_mutation_verb_is_flagged() -> None:
    # Codex most-specific matching means a later allow can silently
    # override a committed prompt rule; the linter must reject it.
    rules = SAFE_RULES + ('\nprefix_rule(pattern = ["gh", "pr", "merge"], decision = "allow")\n')
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("mutation" in error and "merge" in error for error in errors)


def test_allow_rule_with_inner_run_noun_is_clean() -> None:
    # "run" as an inner token is the workflow-run noun, not a verb; only
    # the final element is checked against the mutation-verb set.
    rules = SAFE_RULES + (
        '\nprefix_rule(pattern = ["gh", "run", ["view", "list", "watch"]], decision = "allow")\n'
        'prefix_rule(pattern = ["gh"], decision = "prompt")\n'
    )
    assert check_codex_invariants(SAFE_CONFIG, rules) == []


@pytest.mark.parametrize("cli", ["aws", "gcloud", "az", "gsutil", "bq", "aws-vault"])
def test_cloud_cli_denial_must_cover_every_subcommand(cli: str) -> None:
    rules = SAFE_RULES.replace('"' + cli + '"', '"other-cli"')
    rules += f'\nprefix_rule(pattern = ["{cli}", "login"], decision = "forbidden")\n'
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any(f"direct {cli} commands" in error for error in errors)


def test_gh_auth_refresh_must_be_forbidden() -> None:
    # Forbidding only the token half of the credential surface is not
    # enough; refresh rotates the credential and must stay forbidden too.
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["gh", "auth", ["token", "refresh"]], decision = "forbidden")',
        'prefix_rule(pattern = ["gh", "auth", "token"], decision = "forbidden")',
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("gh auth refresh" in error for error in errors)


def test_ungoverned_gh_api_is_flagged() -> None:
    # The raw API passthrough can express any mutation; without a rule of
    # its own it skips the descriptive per-action prompt that every other
    # gh mutation gets.
    rules = SAFE_RULES.replace('prefix_rule(pattern = ["gh", "api"], decision = "prompt")\n', "")
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("gh api" in error for error in errors)


def test_justification_wording_cannot_trip_a_check() -> None:
    # A quoted "download" inside a justification string must not trigger
    # the release-download invariant; only pattern tokens count.
    rules = SAFE_RULES + (
        '\nprefix_rule(pattern = ["gh", "release", "list"], decision = "allow",'
        " justification = 'listing releases, excludes \"download\" artifacts')\n"
        'prefix_rule(pattern = ["gh"], decision = "prompt")\n'
    )
    assert check_codex_invariants(SAFE_CONFIG, rules) == []


def test_justification_wording_cannot_satisfy_a_check() -> None:
    # Quoted "git" / "push" tokens inside a justification string must not
    # satisfy the git-push prompt invariant on behalf of a missing rule.
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["git", "push"], decision = "prompt")',
        'prefix_rule(pattern = ["gh", "repo", "view"], decision = "prompt",'
        ' justification = \'see the "git" "push" rule in the framework profile\')',
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("git push" in error for error in errors)


def test_parenthesis_in_justification_does_not_truncate_blocks() -> None:
    # A ')' inside a justification string must not end the rule block early
    # and hide the decision from the invariant checks.
    rules = SAFE_RULES.replace(
        'prefix_rule(pattern = ["git", "push"], decision = "prompt")',
        'prefix_rule(pattern = ["git", "push"], justification = "remote (see docs) mutation", decision = "prompt")',
    )
    assert check_codex_invariants(SAFE_CONFIG, rules) == []


@pytest.mark.parametrize("hooks", [{}, {"PreToolUse": [{"matcher": "Read", "hooks": []}]}])
def test_native_guard_is_required(hooks: dict[str, Any]) -> None:
    config = {**SAFE_CONFIG, "hooks": hooks}
    assert any("PreToolUse" in e for e in check_codex_invariants(config, SAFE_RULES))


@pytest.mark.parametrize("feature", ["hooks", "codex_hooks"])
def test_disabled_hooks_are_flagged(feature: str) -> None:
    config = {**SAFE_CONFIG, "features": {feature: False}}
    assert any(f"features.{feature}" in e for e in check_codex_invariants(config, SAFE_RULES))


def test_background_hook_cannot_enforce_a_denial() -> None:
    config = {
        **SAFE_CONFIG,
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 agent_guard/__init__.py --codex",
                            "async": True,
                        }
                    ],
                }
            ]
        },
    }
    assert any("synchronous" in e for e in check_codex_invariants(config, SAFE_RULES))


@pytest.mark.parametrize(
    "hooks",
    [
        {"PreToolUse": None},
        {"PreToolUse": [{"matcher": "Bash", "hooks": None}]},
        {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": None}]}]},
    ],
)
def test_malformed_hook_registration_reports_violation(hooks: dict[str, Any]) -> None:
    assert any("PreToolUse" in e for e in check_codex_invariants({**SAFE_CONFIG, "hooks": hooks}, SAFE_RULES))


def test_missing_registered_engine_is_a_failure(tmp_path: Path) -> None:
    config = _launched(f'python3 "{tmp_path}/gone/agent_guard/__init__.py" --codex')
    errors = check_codex_invariants(config, SAFE_RULES, repo_root=tmp_path / "project")
    assert any("engine is missing" in e for e in errors)


@pytest.mark.parametrize(
    "command",
    [
        'python3 "$(git rev-parse --show-toplevel)/tools/agent-guard/src/agent_guard/__init__.py" --codex',
        'PYTHONPATH="$root/tools/agent-guard/src" exec magpie-python -m agent_guard --codex',
        "PYTHONPATH=tools/agent-guard/src exec magpie-python -m agent_guard --codex",
        "PYTHONPATH={repo}/tools/agent-guard/src exec magpie-python -m agent_guard --codex",
        "PYTHONPATH={repo}/elsewhere/../tools/agent-guard/src exec magpie-python -m agent_guard --codex",
    ],
)
def test_an_engine_in_the_project_tree_is_flagged(command: str, tmp_path: Path) -> None:
    engine = tmp_path / "tools/agent-guard/src/agent_guard/__init__.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("# checkout engine\n")
    config = _launched(command.replace("{repo}", str(tmp_path)))
    errors = check_codex_invariants(config, SAFE_RULES, repo_root=tmp_path)
    assert any("must not load agent-guard from the project tree" in e for e in errors)


@pytest.mark.parametrize("stage", [False, True])
def test_checkout_registration_loads_the_staged_engine(
    stage: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check reads the committed profile only, so it gives one answer on every machine and in CI."""
    import tomllib

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    if stage:
        _stage(home, "1.2.3")
    config = tomllib.loads((REPO_ROOT / ".codex/config.toml").read_text())
    assert check_codex_invariants(config, SAFE_RULES, repo_root=REPO_ROOT) == []
    (group,) = config["hooks"]["PreToolUse"]
    assert "agent-guard/$version/tools/agent-guard/src" in group["hooks"][0]["command"]


REPO_ROOT = Path(__file__).resolve().parents[3]


def _snapshot_root(tmp_path: Path, version: str = "1.2.3") -> Path:
    """An adopter root whose snapshot is ``version`` and also carries an engine."""
    root = tmp_path / "adopter"
    engine = root / ".apache-magpie/tools/agent-guard/src/agent_guard/__init__.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("# snapshot engine\n")
    (root / ".apache-magpie/pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    return root


def _snapshot_template_config() -> dict[str, Any]:
    template = json.loads(
        (REPO_ROOT / "plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json").read_text()
    )
    return {**SAFE_CONFIG, "hooks": {"PreToolUse": [template["codex"]]}}


def _stage(home: Path, version: str, *, current: bool = True) -> Path:
    base = home / ".local/share/apache-magpie/codex/agent-guard"
    engine = base / version / "tools/agent-guard/src/agent_guard"
    engine.mkdir(parents=True)
    (engine / "__init__.py").write_text("# staged engine\n")
    for d in [base / version, *(base / version).rglob("*")]:
        d.chmod(0o755 if d.is_dir() else 0o444)
    if current:
        (base / "current").write_text(f"{version}\n")
    return engine / "__init__.py"


def test_snapshot_install_loads_the_staged_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    _stage(home, "1.2.3")
    root = _snapshot_root(tmp_path)
    assert check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root) == []


@pytest.mark.parametrize("staged", [None, "1.2.2"])
def test_snapshot_install_without_the_staged_version_fails(
    staged: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    if staged:
        _stage(home, staged)
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root)
    assert any("no readable staged agent-guard engine for snapshot version 1.2.3" in e for e in errors)


def test_snapshot_install_needs_its_version_to_be_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    _stage(home, "1.2.2")
    _stage(home, "1.2.3", current=False)
    (home / ".local/share/apache-magpie/codex/agent-guard/current").write_text("1.2.2\n")
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root)
    assert any(
        "current staged agent-guard engine is 1.2.2, not the snapshot version 1.2.3" in e for e in errors
    )


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="POSIX permissions, not root")
def test_snapshot_install_reports_an_unreadable_staged_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    _stage(home, "1.2.3").chmod(0o000)
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root)
    assert any("no readable staged agent-guard engine" in e for e in errors)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
@pytest.mark.parametrize("mode", [0o464, 0o446, 0o775])
def test_snapshot_install_reports_a_writable_staged_file(
    mode: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    engine = _stage(home, "1.2.3")
    target = engine.parent if mode == 0o775 else engine
    target.chmod(mode)
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root)
    assert any(f"{target} is group- or world-writable" in e for e in errors)


@pytest.mark.skipif(os.name == "nt", reason="POSIX ownership")
def test_snapshot_install_reports_a_staged_file_owned_by_another_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    engine = _stage(home, "1.2.3")
    monkeypatch.setattr(os, "getuid", lambda: os.stat(engine).st_uid + 1)
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_snapshot_template_config(), SAFE_RULES, repo_root=root)
    assert any("is not owned by the current user" in e for e in errors)


@pytest.mark.parametrize(
    "command",
    [
        'PYTHONPATH="$root/.apache-magpie/tools/agent-guard/src" exec magpie-python -m agent_guard --codex',
        'PYTHONPATH="$root/tools/agent-guard/src" exec magpie-python -m agent_guard --codex',
    ],
)
def test_snapshot_install_never_loads_an_engine_from_the_project(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    _stage(home, "1.2.3")
    root = _snapshot_root(tmp_path)
    errors = check_codex_invariants(_launched(command), SAFE_RULES, repo_root=root)
    assert any("must load agent-guard from the user-staged copy" in e for e in errors)


def test_framework_profile_is_not_a_snapshot_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tomllib

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    _stage(home, "1.2.3")
    config = tomllib.loads((REPO_ROOT / ".codex/config.toml").read_text())
    errors = check_codex_invariants(config, SAFE_RULES, repo_root=_snapshot_root(tmp_path))
    assert any("must load agent-guard from the user-staged copy" in e for e in errors)


def test_plugin_mode_avoids_duplicate_registration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = tmp_path / ".codex"
    (profile / "rules").mkdir(parents=True)
    (profile / "rules/magpie.rules").write_text(SAFE_RULES)
    (profile / "config.toml").write_text(
        'sandbox_mode = "workspace-write"\napproval_policy = "on-request"\n'
        "[sandbox_workspace_write]\nnetwork_access = false\n"
    )
    assert main(["--codex", str(profile), "--guard-from-plugin"]) == 0
    assert "plugin guard not inspected" in capsys.readouterr().out
    assert main(["--codex", str(profile)]) == 1


def test_plugin_mode_rejects_duplicate_project_guard() -> None:
    errors = check_codex_invariants(SAFE_CONFIG, SAFE_RULES, guard_from_plugin=True)
    assert any("remove the duplicate project agent-guard hook" in e for e in errors)


@pytest.mark.parametrize("feature", ["hooks", "codex_hooks", "plugin_hooks"])
def test_plugin_mode_does_not_allow_disabled_hooks(feature: str) -> None:
    config = {**SAFE_CONFIG, "features": {feature: False}}
    assert any(
        f"features.{feature}" in e for e in check_codex_invariants(config, SAFE_RULES, guard_from_plugin=True)
    )


def test_disabled_plugin_hooks_do_not_disable_project_guard() -> None:
    config = {**SAFE_CONFIG, "features": {"plugin_hooks": False}}
    assert check_codex_invariants(config, SAFE_RULES) == []


def test_absolute_user_scope_engine_is_accepted(tmp_path: Path) -> None:
    engine = tmp_path / "installed guard/agent_guard/__init__.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("# installed engine\n")
    config = {
        **SAFE_CONFIG,
        "hooks": {
            "PreToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": f'python3 "{engine}" --codex'}]}
            ]
        },
    }
    assert check_codex_invariants(config, SAFE_RULES, repo_root=tmp_path / "project") == []


def test_unrecognized_path_does_not_claim_engine_is_missing(tmp_path: Path) -> None:
    errors = check_codex_invariants(SAFE_CONFIG, SAFE_RULES, repo_root=tmp_path)
    assert any("unrecognized" in e for e in errors)
    assert not any("engine is missing" in e for e in errors)


def _launched(command: str) -> dict[str, Any]:
    return {
        **SAFE_CONFIG,
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]},
    }


def test_launcher_form_with_an_absolute_engine_source_is_accepted(tmp_path: Path) -> None:
    source = tmp_path / "installed-guard" / "src"
    (source / "agent_guard").mkdir(parents=True)
    (source / "agent_guard" / "__init__.py").write_text("# installed engine\n")
    config = _launched(f"PYTHONPATH={source} exec magpie-python -m agent_guard --codex")
    assert check_codex_invariants(config, SAFE_RULES, repo_root=tmp_path / "project") == []


def test_launcher_form_for_another_harness_is_not_the_codex_guard(tmp_path: Path) -> None:
    config = _launched('PYTHONPATH="$root/tools/agent-guard/src" exec magpie-python -m agent_guard --grok')
    errors = check_codex_invariants(config, SAFE_RULES, repo_root=tmp_path)
    assert any("register a synchronous Bash PreToolUse agent-guard --codex hook" in e for e in errors)


@pytest.mark.parametrize(
    "pattern",
    [
        '["gh", "auth", "status"]',
        '["gh", "auth", ["status", "switch"]]',
        '["gh", "auth"]',
        '["gh"]',
        '["gh", "auth", "status", "--hostname"]',
    ],
)
def test_gh_auth_status_allow_rule_is_flagged(pattern: str) -> None:
    # A prefix rule matches every argument list, so allowing gh auth status
    # also runs gh auth status --show-token, which prints the credential.
    rules = SAFE_RULES + f'\nprefix_rule(pattern = {pattern}, decision = "allow")\n'
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("gh auth status must not be allowed" in error for error in errors)


def test_repository_rules_prompt_for_gh_auth_status() -> None:
    repo = Path(__file__).resolve().parents[3]
    rules = _parse_rules((repo / ".codex" / "rules" / "magpie.rules").read_text())
    decisions = {rule.decision for rule in rules if rule.has("gh", "auth", "status")}
    assert decisions == {"prompt"}


@pytest.mark.parametrize(
    "pattern",
    ['["gh", "pr", "view"]', '["gh", ["pr", "issue"], "list"]', '["gh", "search"]', '["gh"]'],
)
def test_a_gh_read_allow_rule_is_flagged(pattern: str) -> None:
    # A prefix rule matches any further arguments, so an allow for gh pr view
    # also runs gh pr view 1 -R <host>/<owner>/<repo>.
    rules = SAFE_RULES + f'\nprefix_rule(pattern = {pattern}, decision = "allow")\n'
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("direct gh commands must not be allowed" in error for error in errors)


def test_a_gh_allow_under_a_prompt_for_every_gh_command_is_not_flagged() -> None:
    rules = (
        SAFE_RULES
        + '\nprefix_rule(pattern = ["gh", "pr", "view"], decision = "allow")\n'
        + 'prefix_rule(pattern = ["gh"], decision = "prompt")\n'
    )
    assert check_codex_invariants(SAFE_CONFIG, rules) == []


@pytest.mark.parametrize(
    "words",
    [
        ("gh", "pr", "view", "1"),
        ("gh", "search", "issues", "x"),
        ("gh", "-R", "example.com/a/b", "pr", "view"),
    ],
)
def test_repository_rules_prompt_for_gh_reads(words: tuple[str, ...]) -> None:
    repo = Path(__file__).resolve().parents[3]
    rules = _parse_rules((repo / ".codex" / "rules" / "magpie.rules").read_text())
    assert {rule.decision for rule in rules if rule.matches(*words)} == {"prompt"}


def test_gh_auth_status_allow_under_a_stricter_rule_is_not_flagged() -> None:
    # Codex applies the strictest matching decision, so a broad gh auth allow is
    # harmless while a gh auth status prompt rule covers every argument list.
    rules = (
        SAFE_RULES
        + '\nprefix_rule(pattern = ["gh", "auth"], decision = "allow")\n'
        + 'prefix_rule(pattern = ["gh", "auth", "status"], decision = "prompt")\n'
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert not any("gh auth status must not be allowed" in error for error in errors)


def test_a_prompt_for_one_gh_auth_status_flag_does_not_cover_the_allow() -> None:
    # gh auth status -t is the short form of --show-token: a prompt for one argument
    # list leaves the others allowed.
    rules = (
        SAFE_RULES
        + '\nprefix_rule(pattern = ["gh", "auth", "status"], decision = "allow")\n'
        + 'prefix_rule(pattern = ["gh", "auth", "status", "--show-token"], decision = "prompt")\n'
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("gh auth status must not be allowed" in error for error in errors)


@pytest.mark.parametrize(
    "pattern",
    ['["git", "fetch"]', '["git", "fetch", "origin"]', '["git", ["fetch", "pull"]]', '["git"]'],
)
def test_git_fetch_allow_rule_is_flagged(pattern: str) -> None:
    # A prefix rule matches any further arguments, so an allow for git fetch
    # (or git fetch origin) also runs git fetch origin --upload-pack=<command>.
    rules = SAFE_RULES + f'\nprefix_rule(pattern = {pattern}, decision = "allow")\n'
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert any("git fetch must not be allowed" in error for error in errors)


def test_git_fetch_allow_under_a_prompt_rule_is_not_flagged() -> None:
    rules = (
        SAFE_RULES
        + '\nprefix_rule(pattern = ["git", "fetch", "origin"], decision = "allow")\n'
        + 'prefix_rule(pattern = ["git", "fetch"], decision = "prompt")\n'
    )
    errors = check_codex_invariants(SAFE_CONFIG, rules)
    assert not any("git fetch must not be allowed" in error for error in errors)


def test_repository_rules_prompt_for_git_fetch() -> None:
    repo = Path(__file__).resolve().parents[3]
    rules = _parse_rules((repo / ".codex" / "rules" / "magpie.rules").read_text())
    fetch = [rule for rule in rules if rule.matches("git", "fetch")]
    assert {rule.decision for rule in fetch} == {"prompt"}
