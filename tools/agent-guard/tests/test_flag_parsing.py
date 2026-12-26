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

"""The guards read `gh` and `git` arguments the way those tools do.

Each test pairs the canonical spelling of a command with a variant the tool
reads the same way, and asserts the guards reach the same decision for both.
"""

import json
from pathlib import Path

import pytest

import agent_guard
from agent_guard.harnesses import claude

REPO_ROOT = Path(__file__).resolve().parents[3]
TRIAGE_GUARDS = REPO_ROOT / "plugins" / "magpie-pr-management" / "skills" / "pr-triage" / "guards"
TRIAGE = "<!-- pr-triage -->"
TRAILER = "Co-Authored-By: someone <someone@example.com>"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in (
        "MAGPIE_GUARD_OFF",
        "MAGPIE_ALLOW_COAUTHOR",
        "MAGPIE_ALLOW_EMPTY_PUSH",
        "MAGPIE_ALLOW_MENTIONS",
        "CLAUDE_CONFIG_DIR",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(TRIAGE_GUARDS))


def _author_of_5(monkeypatch):
    """`gh pr view 5` is authored by alice; any other target cannot be resolved."""

    def _stub(args, cwd=None):
        if "api" in args and "user" in args:
            return "operator-bot"
        if "view" in args:
            return "alice" if "5" in args else None
        return None

    monkeypatch.setattr(agent_guard, "_run", _stub)


def _decisions(commands, cwd=None):
    return [agent_guard.dispatch(command, cwd=cwd) is None for command in commands]


# --------------------------------------------------------------------------- #
# A repeated --body / --title: the last occurrence wins; attached short forms
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "variant",
    [
        f"gh pr comment 5 --body '{TRIAGE} clean' --body '{TRIAGE} @bob ping'",
        f"gh pr comment 5 -b '{TRIAGE} clean' -b '{TRIAGE} @bob ping'",
        f"gh pr comment 5 '-b{TRIAGE} @bob ping'",
        f"gh pr comment 5 '-b={TRIAGE} @bob ping'",
    ],
)
def test_last_or_attached_body_is_the_body_read(monkeypatch, variant):
    _author_of_5(monkeypatch)
    canonical = f"gh pr comment 5 --body '{TRIAGE} @bob ping'"
    assert _decisions([canonical, variant]) == [False, False]


def test_an_earlier_body_gh_replaces_is_not_read(monkeypatch):
    _author_of_5(monkeypatch)
    canonical = f"gh pr comment 5 --body '{TRIAGE} clean'"
    variant = f"gh pr comment 5 --body '{TRIAGE} @bob ping' --body '{TRIAGE} clean'"
    assert _decisions([canonical, variant]) == [True, True]


def test_attached_title_and_body_read_as_separate_ones():
    canonical = ["gh", "pr", "create", "-t", "TITLE", "-b", "BODY"]
    variant = ["gh", "pr", "create", "-tTITLE", "-bBODY"]
    read = [
        agent_guard.gh_body_text(argv, include_title=True, read_files=False, cwd=None)
        for argv in (canonical, variant)
    ]
    assert read == ["BODY\nTITLE", "BODY\nTITLE"]


# --------------------------------------------------------------------------- #
# Value-taking flags before the subcommand; `-c alias.<name>=` defines it
# --------------------------------------------------------------------------- #


def test_gh_value_flag_before_the_subcommand(monkeypatch):
    _author_of_5(monkeypatch)
    canonical = f"gh pr comment 5 --body '{TRIAGE} @bob ping'"
    variant = f"gh pr --body '{TRIAGE} @bob ping' comment 5"
    assert _decisions([canonical, variant]) == [False, False]
    assert agent_guard.gh_subcommand(["gh", "pr", "--body", "x", "comment", "5"]) == ("pr", "comment")


@pytest.mark.parametrize("flag", ["--attr-source", "--shallow-file"])
def test_git_value_flag_before_the_subcommand(tmp_path, flag):
    canonical = f"git commit -m 'subject\n\n{TRAILER}'"
    variant = f"git {flag} HEAD commit -m 'subject\n\n{TRAILER}'"
    assert _decisions([canonical, variant], cwd=str(tmp_path)) == [False, False]


@pytest.mark.parametrize(
    "variant",
    [
        f"git -c alias.ci=commit ci -m 'subject\n\n{TRAILER}'",
        f"git -c Alias.CI=commit CI -m 'subject\n\n{TRAILER}'",
        f"git -c 'alias.ci=!git commit' ci -m 'subject\n\n{TRAILER}'",
        # git runs its built-in command, never an alias of the same name
        f"git -c alias.commit=status commit -m 'subject\n\n{TRAILER}'",
    ],
)
def test_git_alias_defines_the_command(tmp_path, variant):
    canonical = f"git commit -m 'subject\n\n{TRAILER}'"
    assert _decisions([canonical, variant], cwd=str(tmp_path)) == [False, False]


def test_git_alias_from_the_environment_is_refused(tmp_path):
    reason = agent_guard.dispatch("git --config-env alias.ci=SOME_VAR ci -m x", cwd=str(tmp_path))
    assert reason and "agent-guard[wrapper]" in reason
    assert agent_guard.dispatch("git -c alias.ci=commit status", cwd=str(tmp_path)) is None


# --------------------------------------------------------------------------- #
# The PR / issue a command targets: only known value flags take the next word
# --------------------------------------------------------------------------- #


def test_bool_flag_before_the_target_does_not_consume_it(monkeypatch):
    _author_of_5(monkeypatch)
    canonical = f"gh pr comment 5 --body '{TRIAGE} @alice thanks'"
    variant = f"gh pr comment --edit-last 5 --body '{TRIAGE} @alice thanks'"
    assert _decisions([canonical, variant]) == [True, True]


# --------------------------------------------------------------------------- #
# More prefix wrappers
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "wrapper",
    [
        "nice",
        "nice -n 5",
        "nice -10",
        "nice --adjustment=5",
        "timeout 10",
        "timeout -s KILL -k 1 10",
        "timeout --signal=TERM --preserve-status 10",
        "xargs",
        "xargs -0 -n 1",
        "xargs -I {}",
        "stdbuf -oL",
        "stdbuf -o L -e 0",
        "setsid",
        "setsid -f",
        "builtin",
        "nice -n 5 timeout 10 setsid",
    ],
)
def test_wrapper_runs_the_command_it_names(tmp_path, wrapper):
    canonical = f"git commit -m 'subject\n\n{TRAILER}'"
    variant = f"{wrapper} git commit -m 'subject\n\n{TRAILER}'"
    assert _decisions([canonical, variant], cwd=str(tmp_path)) == [False, False]


@pytest.mark.parametrize(
    "wrapper", ["nice -z", "timeout --bogus 10", "xargs -Z", "stdbuf -x", "setsid -q", "builtin -x"]
)
def test_wrapper_with_an_unknown_option_is_refused(tmp_path, wrapper):
    reason = agent_guard.dispatch(f"{wrapper} git status", cwd=str(tmp_path))
    assert reason and "agent-guard[wrapper]" in reason


# --------------------------------------------------------------------------- #
# A line that cannot be split is one opaque command, not an empty line
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("variant", ["printf done \\", "printf 'done"])
def test_unsplittable_line_is_one_opaque_segment(tmp_path, variant):
    segments = agent_guard.split_segments(variant)
    assert len(segments) == 1 and segments[0].argv == [] and not segments[0].untokenised
    project = tmp_path / "project"
    (project / ".claude").mkdir(parents=True)
    settings = {"sandbox": {"enabled": True, "excludedCommands": ["~/.claude/scripts/tool.sh"]}}
    (project / ".claude" / "settings.json").write_text(json.dumps(settings))
    sandboxed = [
        claude.claude_sandboxed(command, {}, project, tmp_path / "home", managed_dirs=())
        for command in ("printf done", variant)
    ]
    assert sandboxed == [True, True]


# --------------------------------------------------------------------------- #
# Combined short flags of `git push`
# --------------------------------------------------------------------------- #


def _empty_branch(args, cwd=None):
    if args[:3] == ["git", "rev-parse", "--abbrev-ref"]:
        return "origin/main"
    if args[:2] == ["git", "merge-base"]:
        return "base1234"
    if args[:3] == ["git", "rev-list", "--count"]:
        return "0"
    return "sha"


@pytest.mark.parametrize(
    "variant", ["git push -uf origin b:b", "git push -fu origin b:b", "git push -qfv origin b:b"]
)
def test_combined_force_flag_is_read_per_letter(monkeypatch, variant):
    monkeypatch.setattr(agent_guard, "_run", _empty_branch)
    assert _decisions(["git push -u -f origin b:b", variant]) == [False, False]


def test_push_option_value_is_not_read_as_flags(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", _empty_branch)
    assert _decisions(["git push -u origin b:b", "git push -uoforce origin b:b"]) == [True, True]
