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

"""The option readers the guards share, and the PR text guard that reads through them:
redirections, option values, relative paths, unreadable files and ``gh api``."""

import json
import os
from pathlib import Path

import pytest

import agent_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
BAD = "a security fix"
GOOD = "a tidy change"


@pytest.fixture(autouse=True)
def _wire_guards(monkeypatch):
    for name in [name for name in os.environ if name.startswith("MAGPIE_")]:
        monkeypatch.delenv(name)
    plugins = REPO_ROOT / "plugins"
    monkeypatch.setenv(
        "MAGPIE_GUARD_DIRS",
        os.pathsep.join(
            str(plugins / where / "guards")
            for where in ("magpie-security/skills/issue-fix", "magpie-pr-management/skills/pr-triage")
        ),
    )
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None: None)


@pytest.fixture
def work(tmp_path):
    """A working directory with a clean and a flagged body, and the reverse in ``sub``."""
    for directory, bad, good in ((tmp_path, "bad", "good"), (tmp_path / "sub", "good", "bad")):
        directory.mkdir(exist_ok=True)
        (directory / f"{bad}.md").write_text(BAD, encoding="utf-8")
        (directory / f"{good}.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "sub" / "only.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "bad.json").write_text(json.dumps({"title": "x", "body": BAD}), encoding="utf-8")
    (tmp_path / "good.json").write_text(json.dumps({"title": "x", "body": GOOD}), encoding="utf-8")
    return tmp_path


def refused(command, cwd):
    reason = agent_guard.dispatch(command, cwd=str(cwd))
    assert reason is None or "agent-guard[security-language]" in reason, reason
    return reason is not None


@pytest.mark.parametrize(
    "command",
    [
        # a redirection between an option and its value, or in front of one
        f"gh pr create --title 2>/dev/null '{BAD}' --body x",
        f"gh pr edit 5 --body > out.log '{BAD}'",
        f"gh pr create -t x -b 2>&1 '{BAD}'",
        # an option's value that looks like an option, or like the end of them
        f"gh pr create -H -- --title '{BAD}' --body x",
        f"gh pr create -B --title --title '{BAD}' --body x",
        f"gh pr create -dH --body --title '{BAD}' --body x",
        f"gh pr edit 5 -m -- -b '{BAD}'",
        f"gh pr create --attach -- --title '{BAD}' --body x",
        "gh pr create -H -- --fill",
    ],
)
def test_the_value_the_command_gets_is_read(work, command):
    assert refused(command, work)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title x --body-file bad.md",
        "cd sub && gh pr create --title x --body-file good.md",
        "cd sub; gh pr create --title x --body-file good.md",
        "cd sub || exit 1; gh pr create --title x --body-file good.md",
        "git fetch && cd sub && gh pr create --title x --body-file good.md",
        "pushd sub && gh pr create --title x --body-file good.md",
        "env -C sub gh pr create --title x --body-file good.md",
        "(cd sub && gh pr create --title x --body-file good.md)",
        "bash -c 'cd sub && gh pr create --title x --body-file good.md'",
        "cd sub && bash -c 'gh pr create --title x --body-file good.md'",
        "(cd sub); gh pr create --title x --body-file bad.md",
        # the change may not happen, so the body in either directory counts
        "if test -d x; then cd sub; fi; gh pr create --title x --body-file good.md",
        "if test -d x; then cd sub; fi; gh pr create --title x --body-file bad.md",
        "test -d x && cd sub; gh pr create --title x --body-file bad.md",
        # a directory that cannot be read from the line
        'cd "$there" && gh pr create --title x --body-file good.md',
        "cd - && gh pr create --title x --body-file good.md",
        "cd missing && gh pr create --title x --body-file good.md",
    ],
)
def test_a_relative_body_file_is_read_where_the_command_runs(work, command):
    assert refused(command, work)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title x --body-file missing.md",
        "gh pr create --title x --body-file sub",
        "gh pr create --title x --body-file 'a\\nb.md'",
        "gh pr create --title x --body-file /dev/fd/3",
        "gh pr edit 5 --body-file ''$'\\x01'missing",
        "gh pr create --title x --body-file " + "n" * 5000,
    ],
)
def test_a_body_file_that_cannot_be_read_is_refused(work, command):
    assert refused(command, work)


def test_a_path_that_cannot_be_encoded_is_unreadable(work):
    for path in ("a\x00b.md", "a\ud800b.md"):
        assert agent_guard._posted_file_text(path, [str(work)]) is None


@pytest.mark.parametrize(
    "command",
    [
        f"gh api repos/o/r/pulls -f title=x -f body='{BAD}'",
        f"gh api repos/o/r/pulls -f title='{BAD}' -f head=b -f base=main",
        f"gh api -X PATCH repos/o/r/pulls/5 -f body='{BAD}'",
        f"gh api --method=PATCH /repos/o/r/pulls/5 --raw-field=body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -if body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -q -X -f body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -f 2>/dev/null body='{BAD}'",
        f"gh api -X PATCH \"repos/$repo/pulls/$n\" -f body='{BAD}'",
        f'gh api "repos/o/r/$KIND" -f title=x -f body="{BAD}"',
        f'gh api "https://api.github.com/repos/o/r/$KIND" -f title=x -f body="{BAD}"',
        f'gh api "repos/o/$rest" -f title=x -f body="{BAD}"',
        f"gh api -X PATCH repos/{{owner}}/{{repo}}/pulls/5 -f body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pull%73/5 -f body='{BAD}'",
        f"gh api -X PATCH https://api.github.com/repos/o/r/pulls/5 -f body='{BAD}'",
        # GitHub edits a pull request through the issue endpoint too
        f"gh api -X PATCH repos/o/r/issues/5 -f body='{BAD}'",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@bad.md",
        "cd sub && gh api -X PATCH repos/o/r/pulls/5 -F body=@good.md",
        "gh api repos/o/r/pulls --input bad.json",
        f"gh api graphql -f query='mutation {{ createPullRequest(input: {{title: \"{BAD}\"}}) {{ id }} }}'",
        (
            "gh api graphql -f query='mutation($b: String!) { updatePullRequest(input: {body: $b}) { id } }'"
            f" -f b='{BAD}'"
        ),
        # text that cannot be read
        "gh api repos/o/r/pulls --input missing.json",
        "gh api repos/o/r/pulls --input good.md",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@missing.md",
    ],
)
def test_a_pull_request_written_through_gh_api_is_read(work, command):
    reason = agent_guard.dispatch(command, cwd=str(work))
    # text no guard can read is refused by whichever guard sees it first
    assert reason and ("security-language" in reason or "cannot be inspected" in reason)


def test_unreadable_api_text_is_refused_by_the_pr_text_guard(work, monkeypatch):
    monkeypatch.setenv("MAGPIE_ALLOW_MENTIONS", "1")
    for command in (
        "gh api repos/o/r/pulls --input -",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@-",
        "gh api graphql --input missing.json",
    ):
        assert refused(command, work), command


def test_an_issue_endpoint_passes_when_it_is_an_issue(work, monkeypatch):
    answers = {"repos/o/r/issues/5": "false", "repos/o/r/issues/6": "true"}
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None: answers.get(args[2]))
    assert not refused(f"gh api -X PATCH repos/o/r/issues/5 -f body='{BAD}'", work)
    assert refused(f"gh api -X PATCH repos/o/r/issues/6 -f body='{BAD}'", work)


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr create --title x --body '{GOOD}'",
        f"gh pr create --title x --body '{GOOD}' 2>&1 | tail -3",
        "gh pr create --title x --body-file good.md",
        "gh pr create --title x --body-file good.md > out.log",
        "gh pr edit 5 --body-file good.md",
        "gh pr edit 5 --add-label bug",
        "cd sub && gh pr create --title x --body-file only.md",
        "cd sub && ls; cd .. ; gh pr create --title x --body-file good.md",
        "(cd sub && ls); gh pr create --title x --body-file good.md",
        "cd sub | cat; gh pr create --title x --body-file good.md",
        "gh pr create --title '--fill' --body '--title'",
        f"gh api repos/o/r/pulls -f title=x -f body='{GOOD}'",
        "gh api repos/o/r/pulls --input good.json",
        f'gh api "repos/o/r/$KIND" -f body="{GOOD}"',
        f'gh api "repos/o/r/git/refs/$ref" -f note="{BAD}"',
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@good.md",
        f"gh api -X PATCH repos/o/r/issues/5 -f body='{GOOD}'",
        "gh api repos/o/r/pulls/5",
        "gh api repos/o/r/pulls/5 --jq .body",
        # not a pull request's text
        f"gh api repos/o/r/issues/5/comments -f body='{BAD}'",
        f"gh api repos/o/r/pulls/5/comments -f body='{BAD}'",
        f"gh api repos/o/r/issues -f title='{BAD}'",
        f"gh api graphql -f query='query {{ search(query: \"{BAD}\") {{ issueCount }} }}'",
        f"MAGPIE_ALLOW_SECURITY_LANG=1 gh api repos/o/r/pulls -f title=x -f body='{BAD}'",
    ],
)
def test_plain_forms_pass(work, command):
    assert agent_guard.dispatch(command, cwd=str(work)) is None


def test_an_absolute_body_file_needs_no_directory(work):
    command = f'cd "$there" && gh pr create --title x --body-file {work / "good.md"}'
    assert not refused(command, work)
    assert refused(command.replace("good.md", "bad.md"), work)


def test_a_commit_message_file_is_found_past_other_options(work):
    (work / "msg").write_text("x\n\nCo-Authored-By: Claude <x>\n", encoding="utf-8")
    for command in (
        "git commit -F 2>/dev/null msg",
        "git commit -C -- -F msg",
        "git commit -am x -F msg",
    ):
        reason = agent_guard.dispatch(command, cwd=str(work))
        assert reason and "commit-trailer" in reason, command


# --- a contributed guard that raises ---------------------------------------- #


@pytest.fixture
def raising_guard(tmp_path, monkeypatch):
    directory = tmp_path / "guards"
    directory.mkdir()
    (directory / "touchy.py").write_text(
        'TRIGGERS = ["gh:pr"]\n\n\ndef guard(ctx):\n    raise KeyError("x")\n', encoding="utf-8"
    )
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(directory))


def test_a_contributed_guard_that_raises_refuses_the_command(raising_guard):
    reason = agent_guard.dispatch("gh pr view 5")
    assert reason and "agent-guard[guard-error]" in reason
    assert "`touchy`" in reason and "KeyError" in reason


def test_a_raising_guard_leaves_other_commands_and_the_off_switch_alone(raising_guard, monkeypatch):
    assert agent_guard.dispatch("gh issue view 5") is None
    assert agent_guard.dispatch("MAGPIE_GUARD_OFF=1 gh pr view 5") is not None
    monkeypatch.setenv("MAGPIE_GUARD_OFF", "1")
    assert agent_guard.dispatch("gh pr view 5") is None
