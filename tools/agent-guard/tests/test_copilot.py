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
def test_other_commands_are_not_allowed(command: str) -> None:
    assert not copilot.copilot_read_only(command)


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
    [("core.fsmonitor", "true"), ("diff.external", "x"), ("diff.x.textconv", "cat")],
)
@pytest.mark.parametrize("command", ["git status", "git diff"])
def test_a_repository_config_naming_a_program_prompts(command: str, key: str, value: str, repo: Path) -> None:
    _git_config(repo, key, value)
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    ("key", "value"),
    [("core.fsmonitor", "true"), ("diff.external", "x"), ("diff.x.textconv", "cat")],
)
@pytest.mark.parametrize("command", ["git status", "git diff"])
def test_a_key_from_an_included_file_prompts(
    command: str, key: str, value: str, repo: Path, tmp_path: Path
) -> None:
    included = tmp_path / "included.gitconfig"
    subprocess.run(["git", "config", "--file", str(included), key, value], check=True)
    _git_config(repo, "include.path", str(included))
    assert not copilot.copilot_read_only(command, str(repo))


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


@pytest.mark.parametrize("cwd", [None, "relative/dir", "/no/such/directory"])
def test_a_git_read_without_a_usable_cwd_prompts(cwd: str | None) -> None:
    assert not copilot.copilot_read_only("git status", cwd)


def test_a_failing_config_read_prompts(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> object:
        raise subprocess.TimeoutExpired("git", 2.0)

    monkeypatch.setattr(copilot.subprocess, "run", fail)
    assert not copilot.copilot_read_only("git status", str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "./gh pr view 1",
        "docs/gh pr view 1",
        "/usr/local/bin/gh pr view 1",
        "~/bin/gh pr view 1",
        "GH pr view 1",
        "gh.exe pr view 1",
        "GH_HOST=example.com gh pr view 1",
        "./git status",
        "docs/git status",
        "/usr/bin/git status",
        "docs/vetted-op vetted-op-read --caller pr-triage pr-view 12",
        "./vetted-op-read --caller pr-triage pr-view 12",
    ],
)
def test_only_the_bare_command_name_skips_the_prompt(command: str, repo: Path) -> None:
    assert not copilot.copilot_read_only(command, str(repo))


@pytest.mark.parametrize(
    "command",
    [
        "gh -t search pr merge 5 --squash",
        "gh -R apache/magpie pr view 1",
        "gh --repo apache/magpie pr view 1",
        "gh pr -R apache/magpie view 1",
        "gh --help pr view",
        "gh -X api repos/a/b",
        "gh pr",
        "gh search",
        "gh search foo",
        "gh search --limit 5 issues foo",
        "gh pr merge 5 --squash",
    ],
)
def test_the_gh_subcommand_words_come_first(command: str) -> None:
    assert not copilot.copilot_read_only(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh api -iXDELETE repos/a/b/issues/1/labels/x",
        "gh api repos/a/b/issues/1/comments -if body=x",
        "gh api repos/a/b/issues/1/comments -iFbody=x",
        "gh api repos/a/b -XDELETE",
        "gh api repos/a/b -XGET",
        "gh api repos/a/b -X=GET",
        "gh api repos/a/b -X get",
        "gh api repos/a/b -X",
        "gh api repos/a/b --method DELETE",
        "gh api repos/a/b --method=PATCH",
        "gh api repos/a/b --method GET --method DELETE",
        "gh api repos/a/b --meth GET",
        "gh api repos/a/b -fbody=x",
        "gh api repos/a/b --field body=x",
        "gh api repos/a/b --raw-field=body=x",
        "gh api repos/a/b --method GET -f body=x",
        "gh api repos/a/b --input body.json",
        "gh api repos/a/b -H X-HTTP-Method-Override:DELETE",
        "gh api repos/a/b -i",
        "gh api repos/a/b --verbose",
        "gh api repos/a/b --hostname example.com",
        "gh api repos/a/b -q.name",
        "gh api --paginate graphql",
        "gh api /graphql",
        "gh api GraphQL",
        "gh api -- graphql",
        "gh api https://example.com/repos/a/b",
        "gh api http://api.github.com/user",
        "gh api //example.com/user",
        "gh api repos/a/b repos/c/d",
        "gh api --paginate",
        "gh api",
    ],
)
def test_gh_api_allows_only_the_listed_read_options(command: str) -> None:
    assert not copilot.copilot_read_only(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh auth status",
        "gh auth status --show-token",
        "gh auth status -t",
        "gh auth status -at",
        "gh auth status --hostname github.com",
    ],
)
def test_gh_auth_status_prompts_with_any_arguments(command: str) -> None:
    assert not copilot.copilot_read_only(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view 1 --web",
        "gh pr view 1 --web=true",
        "gh pr view 1 -w",
        "gh pr view 1 -cw",
        "gh issue list -w",
        "gh search issues foo --web",
        "gh run view 1 -w",
        "gh pr view 1 --js title",
        "gh pr view 1 --unknown",
        "gh pr view 1 --comments=x",
        "gh pr view 1 --json",
        "gh pr view 1 --json --web",
        "gh pr list -L5",
        "gh pr list --author",
        "gh pr view 1 --author x",
        "gh pr view 1 -R=apache/magpie",
        "gh pr view 1 -Rapache/magpie",
        "gh pr diff 1 --allow-escape-sequences",
    ],
)
def test_a_gh_option_that_is_not_listed_prompts(command: str) -> None:
    assert not copilot.copilot_read_only(command)


@pytest.mark.parametrize("flag", ["--jq", "-q"])
@pytest.mark.parametrize("expression", ["env", "env.HOME", ".title, env", ".title,env.HOME"])
def test_a_jq_expression_that_reads_the_environment_prompts(flag: str, expression: str) -> None:
    assert not copilot.copilot_read_only(f'gh api user {flag} "{expression}"')
    assert not copilot.copilot_read_only(f'gh pr view 1 --json title {flag} "{expression}"')


def test_a_jq_expression_with_a_longer_name_skips_the_prompt() -> None:
    assert copilot.copilot_read_only("gh api repos/a/b/environments --jq .environments")
    assert copilot.copilot_read_only("gh api repos/a/b --jq=.my_env")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view 1 --repo example.com/a/b",
        "gh pr view 1 --repo=example.com/a/b",
        "gh pr view 1 -R example.com/a/b",
        "gh pr view 1 -R https://example.com/a/b",
        "gh pr view 1 -R git@example.com:a/b",
        "gh pr view 1 -R github.com.example.com/a/b",
        "gh pr view 1 -R a/b -R example.com/a/b",
        "gh issue list -R https://github.com@example.com/a/b",
        "gh pr view https://example.com/a/b/pull/1",
        "gh pr view HTTPS://example.com/a/b/pull/1",
        "gh pr view https://github.com@example.com/a/b/pull/1",
        "gh pr view https://github.com:x@example.com/a/b/pull/1",
        "gh pr view -- https://example.com/a/b/pull/1",
        "gh issue view http://github.com/a/b/issues/1",
        "gh repo view example.com/a/b",
        "gh repo view https://example.com/a/b",
        "gh repo view git@example.com:a/b",
    ],
)
def test_a_gh_read_naming_another_host_prompts(command: str) -> None:
    assert not copilot.copilot_read_only(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view",
        "gh pr view 12 --repo apache/magpie --json title,body --jq .title",
        "gh pr view 12 -R github.com/apache/magpie -c",
        "gh pr view https://github.com/apache/magpie/pull/12 --comments",
        "gh pr view 12 --repo https://github.com/apache/magpie",
        "gh pr list --state open --limit 50 --author @me --label bug",
        'gh pr list --search "review:required draft:false"',
        "gh pr list --search=-is:draft",
        "gh pr diff 12 --name-only",
        "gh pr checks 12 --required",
        "gh issue view 12 --comments",
        "gh issue list -R apache/magpie -s all -L 5",
        "gh repo view",
        "gh repo view apache/magpie --json name",
        "gh repo view magpie",
        "gh repo view https://github.com/apache/magpie",
        "gh repo list apache --limit 5 --no-archived",
        "gh run view 123 --log-failed",
        "gh run view --job 456 --log",
        "gh run list -w tests.yml -b main",
        "gh workflow view tests.yml --yaml",
        "gh workflow list --all",
        "gh release view v1.0",
        "gh release list --exclude-drafts",
        "gh label list --search bug",
        "gh cache list --key k",
        "gh search issues foo --repo apache/magpie --state open",
        "gh search issues foo -- -label:bug",
        "gh search prs --author @me --draft=false",
        "gh search code foo --match path",
        "gh search repos magpie --owner apache",
        "gh search commits foo --author-date 2026-01-01",
        "gh api user",
        "gh api /user",
        "gh api --paginate --slurp repos/apache/magpie/pulls",
        "gh api repos/apache/magpie --jq .name",
        "gh api repos/apache/magpie -q .name",
        "gh api repos/apache/magpie --cache 1h --template x",
        "gh api repos/apache/magpie -X GET",
        "gh api --method GET repos/apache/magpie",
        "gh api --method=GET repos/apache/magpie",
        "gh api repos/graphql/graphql-spec",
    ],
)
def test_ordinary_gh_reads_skip_the_prompt(command: str) -> None:
    assert copilot.copilot_read_only(command)
