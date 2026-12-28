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

"""Tests for the Copilot CLI PreToolUse adapter and its read-only allow list."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import agent_guard
from agent_guard.harnesses import copilot


def _run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], event: object
) -> tuple[int, dict | None]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    rc = agent_guard.cli(["--copilot"])
    out = capsys.readouterr().out.strip()
    return rc, (json.loads(out) if out else None)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A fresh repository whose own config names no program."""
    path = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def _git_config(repo: Path, key: str, value: str) -> None:
    subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view 12 --json title",
        "gh issue list --repo apache/magpie",
        "gh search issues foo",
        "gh api repos/apache/magpie/pulls/1",
        "gh api /repos/apache/magpie/pulls --paginate --jq .number",
        "gh api repos/apache/magpie --header 'Accept: application/vnd.github+json'",
        "gh auth status",
        "gh auth status --active",
        "gh pr view https://github.com/apache/magpie/pull/12 --comments",
        "gh pr view 12 -R apache/magpie --json=title,body -q .title",
        "gh pr list --repo github.com/apache/magpie -L5 --search 'is:open label:x'",
        "gh pr list -H some-branch",
        "gh repo view apache/magpie",
        "gh repo view magpie",
        "gh run view 12 --log-failed",
        "gh search prs --repo apache/magpie --merged -- -label:x",
        "git status",
        "git log --oneline -5",
        "git log --oneline -n 5",
        "git log -n5 --format=%H",
        "git diff --stat",
        "git show HEAD",
        "git cat-file -p HEAD",
        "git blame -L10,20 README.md",
        "git blame -L10,+5 README.md",
        "git diff -U3",
        "git diff -- --stat",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-triage pr-view 12",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-triage pr-view 12",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-triage --save pr.json pr-view 12",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-triage --dry-run list-ops",
    ],
)
def test_read_only_commands_are_allowed(command: str, repo: Path) -> None:
    assert copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title t",
        "gh pr view 1; rm -rf /",
        "gh pr view 1 | sh",
        "gh pr view $(whoami)",
        "gh api repos/a/b/issues -f title=x",
        "gh api repos/a/b/issues -X POST",
        "gh api graphql -f query=x",
        "gh auth token",
        # an option that is not on the subcommand's list
        "gh auth status --show-token",
        "gh auth status -t",
        "gh auth status -at",
        "gh auth status --active=true",
        "gh auth status --hostname example.com",
        "gh pr view 1 --web",
        "gh pr view 1 -cw",
        "gh api repos/a/b --hostname example.com",
        "gh api repos/a/b --method GET",
        "gh api -iXPOST repos/a/b/issues",
        "gh api -ifbody=x repos/a/b/issues",
        "gh api repos/a/b --header 'X-Other: x'",
        # the subcommand is the leading words
        "gh pr -b view close 123",
        "gh pr -b view merge 123 --admin",
        "gh --repo a/b pr view 1",
        "gh pr",
        "gh api",
        # an option in the place of a value, or a missing value
        "gh pr view 1 --json --web",
        "gh pr view 1 --json",
        "gh pr view 1 -R=a/b",
        # another host
        "gh api https://example.com/repos/a/b",
        "gh api //example.com/repos/a/b",
        "gh api /graphql",
        "gh api repos/a/b repos/a/c",
        "gh pr view 1 --repo example.com/a/b",
        "gh pr view https://example.com/a/b/pull/1",
        "gh repo view example.com/a/b",
        "gh repo view git@example.com:a/b",
        # a filter that reads the environment
        "gh pr view 1 --json title --jq env.HOME",
        "gh api repos/a/b --jq=env",
        # a program named by path
        "./gh pr view 1",
        "tools/gh pr view 1",
        "git push origin main",
        "git -c core.pager=evil log",
        "git diff --output=/tmp/x",
        "git branch -D x",
        "curl https://example.com",
        "gh pr view 1 > out.txt",
        "git diff ??output=out.txt",
        "git ls-remote --upload-pack=x .",
        "git ls-remote --upload=x .",
        "git ls-remote origin",
        "git cat-file --filters HEAD:f",
        "git cat-file --batch",
        "git diff --ext",
        "git diff --ext-diff",
        "git log --textc",
        "git log --textconv",
        "git diff --no-index a b",
        "git diff --stat --output=/tmp/x",
        "git blame --contents /etc/passwd f",
        "git status -n5",
        "git log -nfoo",
        "git diff -Ux",
        "git blame -L:main README.md",
        "git blame -L10,x README.md",
        "git -C /tmp status",
        "git log -- *",
        "gh pr view [1]",
    ],
)
def test_other_commands_are_not_allowed(command: str, repo: Path) -> None:
    assert not copilot.copilot_read_only(command, str(repo))


# The options of the listed git reads that take the next word as their value.
_GIT_REVISION_VALUES = [
    "--max-count", "--skip", "--since", "--until", "--after", "--before", "--author", "--grep",
]  # fmt: skip
_GIT_SEPARATE_VALUES = {
    "diff": ["--diff-filter"],
    "log": [*_GIT_REVISION_VALUES, "-n", "--committer", "--date", "--diff-filter"],
    "show": ["--date", "--diff-filter"],
    "blame": ["-L", "--date"],
    "describe": ["--match", "--exclude"],
    "rev-list": [*_GIT_REVISION_VALUES, "-n", "--committer"],
    "shortlog": [*_GIT_REVISION_VALUES, "--group"],
}


@pytest.mark.parametrize("tail", ["", " --", " -- --output=out.txt", " -s"])
@pytest.mark.parametrize(
    ("subcommand", "option"),
    [(subcommand, option) for subcommand, options in _GIT_SEPARATE_VALUES.items() for option in options],
)
def test_a_git_option_without_a_plain_value_prompts(
    subcommand: str, option: str, tail: str, repo: Path
) -> None:
    assert not copilot.copilot_read_only(f"git {subcommand} {option}{tail}", str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "git log --grep fix --author me -n 5 -- README.md",
        "git log --grep=-- --since 2.weeks",
        "git log main..feature --date short",
        "git log -- ../README.md",
        "git show HEAD~1:../README.md",
        "git blame -L 10,20 --date short README.md",
        "git describe --tags --match v1",
        # for shortlog these are flags
        "git shortlog -n -s HEAD",
        "git shortlog --committer -s HEAD",
        "git shortlog --group author --grep fix HEAD -- README.md",
    ],
)
def test_git_reads_with_option_values_are_allowed(command: str, repo: Path) -> None:
    assert copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "git diff ~/a ~/b",
        "git diff ~someone/a b",
        "git diff /dev/null ~/a",
        "git diff /a /b",
        "git diff README.md ../a",
        "git diff a/../../b c",
        "git diff a ..",
        "git diff --stat -- /a /b",
        "git diff --diff-filter /a ../b",
        "git diff =a =b",
        "git diff C:/a C:/b",
    ],
)
def test_git_diff_of_a_path_outside_the_directory_prompts(command: str, repo: Path) -> None:
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "git diff main..feature",
        "git diff ..feature",
        "git diff main...feature -- docs/a.md docs/b.md",
        "git diff HEAD~2 HEAD~1",
        "git diff HEAD:a.md b.md",
        "git diff --diff-filter AM HEAD",
    ],
)
def test_git_diff_inside_the_repository_is_allowed(command: str, repo: Path) -> None:
    assert copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize("command", ["git diff a b", "git status"])
def test_a_git_read_outside_a_repository_prompts(command: str, tmp_path: Path) -> None:
    assert not copilot.copilot_read_only(command, str(tmp_path))


_VETTED_READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"


@pytest.mark.parametrize(
    "command",
    [
        # the old check looked only for the program name among the first words
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read x",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read",
        f"{_VETTED_READ} --caller",
        f"{_VETTED_READ} --caller pr-triage",
        f"{_VETTED_READ} pr-view 12",
        f"{_VETTED_READ} --caller=pr-triage pr-view 12",
        # an extra word before, inside or after the launch prefix
        f"uvx --with other {_VETTED_READ[4:]} --caller pr-triage pr-view 12",
        "uvx --from ~/.claude/magpie/vetted-ops --refresh vetted-op-read --caller pr-triage pr-view 12",
        "uv run --with other --project ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "uv run --project ~/.claude/magpie/vetted-ops other vetted-op-read --caller pr-triage pr-view 12",
        f"{_VETTED_READ} vetted-op-read --caller pr-triage pr-view 12",
        f"{_VETTED_READ} --caller pr-triage pr-view 12 --config policy.toml",
        f"{_VETTED_READ} --caller pr-triage --config policy.toml pr-view 12",
        f"{_VETTED_READ} --caller pr-triage --policy-from /work pr-view 12",
        f"{_VETTED_READ} --caller pr-triage --save ../x pr-view 12",
        f"{_VETTED_READ} --caller pr-triage --save a.json --save b.json pr-view 12",
        f"{_VETTED_READ} --caller pr-triage --dry-run",
        # chaining, redirection, substitution
        f"{_VETTED_READ} --caller pr-triage pr-view 12; git push",
        f"{_VETTED_READ} --caller pr-triage pr-view 12 && git push",
        f"{_VETTED_READ} --caller pr-triage pr-view 12 > out.json",
        f"{_VETTED_READ} --caller pr-triage pr-view $(id)",
        # a glob character, which the shell could expand into another word
        f"{_VETTED_READ} --caller pr-triage pr-view 12 ??config=policy.toml",
        f"{_VETTED_READ} --caller pr-triage pr-view 12 *",
        f"{_VETTED_READ} --caller pr-triage pr-view 12 [-]-config=policy.toml",
        f"{_VETTED_READ} --caller pr-triage --save x?.json pr-view 12",
        # a quoted or escaped launch path, which the shell does not expand,
        # also with the bare spelling inside a later argument
        (
            'uv run --project "~/.claude/magpie/vetted-ops" vetted-op-read --caller pr-triage pr-view '
            '"x --project ~/.claude/magpie/vetted-ops "'
        ),
        (
            "uv run --project '~/.claude/magpie/vetted-ops' vetted-op-read --caller pr-triage pr-view "
            "'x --project ~/.claude/magpie/vetted-ops '"
        ),
        "uv run --project \\~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        'uvx --from "~/.claude/magpie/vetted-ops" vetted-op-read --caller pr-triage pr-view 12',
        "uvx --from '~/.claude/magpie/vetted-ops' vetted-op-read --caller pr-triage pr-view 12",
        'uvx --from ~"/.claude/magpie/vetted-ops" vetted-op-read --caller pr-triage pr-view 12',
        '"uvx" --from ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12',
        # a --save name longer than the dispatcher accepts
        f"{_VETTED_READ} --caller pr-triage --save {'a' * 101} pr-view 12",
        # a different launch path or program
        "uvx --from tools/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "uvx --from /home/me/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "uv run --project tools/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-triage pr-view 12",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller pr-triage git-push-branch",
        "/usr/bin/~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-triage pr-view 12",
        "pipx run --spec ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
    ],
)
def test_vetted_read_matches_only_the_exact_launch_forms(command: str) -> None:
    assert not copilot.copilot_read_only(command)


def test_vetted_read_accepts_a_quoted_parameter_and_the_longest_save_name() -> None:
    assert copilot.copilot_read_only(f'{_VETTED_READ} --caller pr-triage pr-search "is:open label:x"')
    assert copilot.copilot_read_only(f"{_VETTED_READ} --caller pr-triage --save {'a' * 100} pr-view 12")


def test_vetted_read_save_name_matches_the_dispatcher() -> None:
    ops = Path(__file__).resolve().parents[2] / "vetted-ops" / "src" / "vetted_ops" / "ops.py"
    if not ops.is_file():
        pytest.skip("vetted-ops is not beside agent-guard in this tree")
    (line,) = [x for x in ops.read_text(encoding="utf-8").splitlines() if x.startswith("_SAVE_NAME = ")]
    assert line == f'_SAVE_NAME = re.compile(r"{copilot._COPILOT_VETTED_SAVE.pattern}")'


@pytest.mark.parametrize(
    "event",
    [
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "gh pr view 3"}},
        {"toolName": "bash", "toolArgs": json.dumps({"command": "gh pr view 3"})},
    ],
)
def test_both_payload_shapes_allow_reads(monkeypatch, capsys, event) -> None:
    rc, out = _run(monkeypatch, capsys, event)
    assert rc == 0
    assert out is not None
    assert out["permissionDecision"] == "allow"
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_unknown_command_is_silent(monkeypatch, capsys) -> None:
    rc, out = _run(monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": "make build"}})
    assert (rc, out) == (0, None)


def test_non_shell_and_malformed_are_silent(monkeypatch, capsys) -> None:
    assert _run(monkeypatch, capsys, {"tool_name": "view", "tool_input": {"path": "x"}}) == (0, None)
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert agent_guard.cli(["--copilot"]) == 0
    assert capsys.readouterr().out == ""


def test_guard_hit_denies_and_beats_allow(monkeypatch, capsys) -> None:
    monkeypatch.setattr(agent_guard, "dispatch", lambda command, cwd=None, *_, **__: "blocked by test")
    rc, out = _run(monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": "gh pr view 1"}})
    assert rc == 0
    assert out is not None
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == "blocked by test"


def test_script_entry_point_runs(repo: Path) -> None:
    event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": str(repo)})
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--copilot"],
        input=event,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["permissionDecision"] == "allow"


@pytest.mark.parametrize("command", ["git status", "git diff", "git log --oneline -n 5"])
def test_git_reads_in_a_clean_repository_are_allowed(command: str, repo: Path) -> None:
    assert copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("core.fsmonitor", "true"),
        ("diff.external", "x"),
        ("diff.x.textconv", "cat"),
        ("diff..textconv", "cat"),
        ("diff..command", "x"),
        ("filter..clean", "cat"),
    ],
)
@pytest.mark.parametrize("command", ["git status", "git diff"])
def test_a_repository_config_naming_a_program_prompts(command: str, key: str, value: str, repo: Path) -> None:
    _git_config(repo, key, value)
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("core.fsmonitor", "true"),
        ("diff.external", "x"),
        ("diff.x.textconv", "cat"),
        ("diff..textconv", "cat"),
        ("diff..command", "x"),
        ("filter..clean", "cat"),
    ],
)
@pytest.mark.parametrize("command", ["git status", "git diff"])
def test_a_key_from_an_included_file_prompts(
    command: str, key: str, value: str, repo: Path, tmp_path: Path
) -> None:
    included = tmp_path / "included.gitconfig"
    subprocess.run(["git", "config", "--file", str(included), key, value], check=True)
    _git_config(repo, "include.path", str(included))
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("core.hooksPath", "hooks"),
        ("hook.x.command", "x"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.promisor", "true"),
        ("remote.origin.partialCloneFilter", "blob:none"),
        ("diff.submodule", "log"),
        ("status.submoduleSummary", "true"),
    ],
)
@pytest.mark.parametrize("command", ["git status", "git show HEAD"])
def test_a_repository_config_that_leads_to_a_program_prompts(
    command: str, key: str, value: str, repo: Path
) -> None:
    """A hook, a fetch of a missing object, or a git started in a submodule."""
    _git_config(repo, key, value)
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize("command", ["git status", "git diff", "git describe --dirty"])
def test_a_repository_with_an_index_hook_prompts(
    command: str, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """git runs `post-index-change` when it writes the refreshed index."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # a personal core.hooksPath would replace the folder
    (repo / "sub").mkdir()
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-commit").write_text("#!/bin/sh\n")
    assert copilot.copilot_read_only(command, str(repo))
    (hooks / "post-index-change").symlink_to("missing")
    assert not copilot.copilot_read_only(command, str(repo))
    assert not copilot.copilot_read_only(command, str(repo / "sub"))


@pytest.mark.parametrize(
    ("command", "allowed"),
    [
        ("git status", False),
        ("git diff", False),
        ("git describe --dirty", False),
        ("git ls-files -m", False),
        ("git log --oneline -n 5", True),
        ("git rev-parse HEAD", True),
    ],
)
def test_a_read_that_enters_submodules_prompts(command: str, allowed: bool, repo: Path) -> None:
    """git reads a submodule with that repository's own config and hooks."""
    link = "160000,1111111111111111111111111111111111111111,module"
    subprocess.run(["git", "-C", str(repo), "update-index", "--add", "--cacheinfo", link], check=True)
    (repo / "sub").mkdir()
    for cwd in (repo, repo / "sub"):
        assert copilot.copilot_read_only(command, str(cwd)) is allowed


def test_log_show_signature_prompts_for_git_log(repo: Path) -> None:
    _git_config(repo, "log.showSignature", "true")
    assert not copilot.copilot_read_only("git log --oneline -n 5", str(repo))


def test_a_config_from_the_environment_prompts(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.pager")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "less")
    assert not copilot.copilot_read_only("git status", str(repo))


def test_the_users_own_global_config_does_not_prompt(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    personal = tmp_path / "global.gitconfig"
    subprocess.run(["git", "config", "--file", str(personal), "core.pager", "less"], check=True)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(personal))
    assert copilot.copilot_read_only("git status", str(repo))


@pytest.mark.parametrize("command", ["./git status", "tools/git status", "/usr/bin/git status"])
def test_git_named_by_a_path_prompts(command: str, repo: Path) -> None:
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize("cwd", [None, "relative/dir", "/no/such/directory"])
def test_a_git_read_without_a_usable_cwd_prompts(cwd: str | None) -> None:
    assert not copilot.copilot_read_only("git status", cwd)


def test_a_failing_config_read_prompts(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> object:
        raise subprocess.TimeoutExpired("git", 2.0)

    monkeypatch.setattr(copilot.subprocess, "run", fail)
    assert not copilot.copilot_read_only("git status", str(repo))
