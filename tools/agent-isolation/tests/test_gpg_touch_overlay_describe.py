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

"""Tests for gpg-touch-overlay-describe.py: the sentence the window shows.

The window names what a touch is for -- the commit, the push and where it
goes -- and never the command that led there.
"""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "gpg-touch-overlay-describe.py"
_spec = importlib.util.spec_from_file_location("gpg_touch_overlay_describe", SCRIPT)
assert _spec is not None and _spec.loader is not None
describer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(describer)


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`magpie`, on branch `fix/tally`, with `origin` at a GitHub ssh URL."""
    for key, value in _git_env().items():
        monkeypatch.setenv(key, value)
    for key in [k for k in os.environ if k.startswith("GIT_") and k not in _git_env()]:
        monkeypatch.delenv(key)
    path = tmp_path / "magpie"
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True)  # noqa: E731
    path.mkdir()
    run("init", "-q", "-b", "fix/tally")
    run("remote", "add", "origin", "git@github.com:potiuk/magpie.git")
    run("remote", "add", "upstream", "https://user:s3cret@github.com/apache/magpie.git")
    return path


@pytest.mark.parametrize(
    ("command", "sentence"),
    [
        ('git commit -m "Fix the tally"', "Sign commit \u201cFix the tally\u201d on fix/tally in magpie"),
        ("git commit --amend --no-edit", "Sign the amended commit on fix/tally in magpie"),
        ("git push", "Push fix/tally to origin (github.com:potiuk/magpie)"),
        ("git push --force-with-lease origin HEAD:refs/heads/x", "Force-push HEAD as x to origin (github.com:potiuk/magpie)"),
        ("git push origin :old", "Delete old on origin (github.com:potiuk/magpie)"),
        ("git fetch upstream", "Fetch from upstream (github.com:apache/magpie)"),
        ("git pull", "Pull into fix/tally from origin (github.com:potiuk/magpie)"),
        ("git rebase upstream/main", "Sign the commits git rebase writes on fix/tally in magpie"),
        ("git tag -s v0.9.0 -m Release", "Sign tag v0.9.0 in magpie"),
    ],
)
def test_git_operations_are_named_in_words(repo: Path, command: str, sentence: str) -> None:
    assert describer.describe(command, str(repo)) == sentence


def test_the_command_around_the_git_call_is_not_shown(repo: Path) -> None:
    command = f"cd {repo} && git push origin fix/tally 2>&1 | tail -5"
    sentence = describer.describe(command, "/")
    assert sentence == "Push fix/tally to origin (github.com:potiuk/magpie)"
    for fragment in ("cd ", "&&", "2>&1", "tail"):
        assert fragment not in sentence


def test_a_commit_message_file_gives_the_subject(repo: Path) -> None:
    (repo / "msg.txt").write_text("\nAdd the describer\n\nBody.\n")
    assert describer.describe("git commit -F msg.txt", str(repo)) == (
        "Sign commit \u201cAdd the describer\u201d on fix/tally in magpie"
    )


def test_a_url_password_never_reaches_the_window(repo: Path) -> None:
    sentence = describer.describe("git push upstream", str(repo))
    assert "s3cret" not in sentence
    assert sentence == "Push fix/tally to upstream (github.com:apache/magpie)"
    assert describer.remote_label("https://user:tok@host.example/a/b.git") == "host.example:a/b"


def test_a_worktree_is_named_by_its_repository(repo: Path, tmp_path: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "x"],
        check=True,
    )
    worktree = tmp_path / "scratch-fixup-3068"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "w", str(worktree)], check=True)
    assert describer.describe("git commit -m y", str(worktree)) == "Sign commit \u201cy\u201d on w in magpie"


@pytest.mark.parametrize(
    ("command", "sentence"),
    [
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c --policy-from /p "
            "git-push-pr-head /wt rebase/v2 3062 potiuk/magpie feat/x 0123abc",
            "Push rebase/v2 to pull request #3062 (potiuk/magpie:feat/x)",
        ),
        (
            "uvx --from ~/.claude/magpie/vetted-ops vetted-op-git --caller c git-push-branch /wt fix/a fork fix/a new",
            "Push fix/a to fork/fix/a",
        ),
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c "
            "git-worktree-add /src/magpie /wt/x fix/a 0123abc",
            "Check upstream before adding a worktree in magpie",
        ),
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c "
            "git-switch-create /src/magpie fix/a",
            "Check upstream before creating a branch in magpie",
        ),
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c "
            "git-backport-pick /src/wt 0123abc 4567def",
            "Sign the commits backport-pick writes in wt",
        ),
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c "
            "git-fast-forward-pr /src/magpie 3062 0123abc",
            "Push pull request #3062 to its release test branch on upstream",
        ),
        (
            "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller c git-switch /src/magpie fix/a",
            "Check upstream before switching branch in magpie",
        ),
        ("gh pr checkout 3062", "Fetch pull request #3062"),
        ("gh repo clone apache/magpie", "Clone apache/magpie"),
        ("ssh -p 22 git@github.com", "Log in to github.com over ssh"),
        ("rsync -a -e ssh dist/ people.apache.org:public_html/", "Copy files over ssh with people.apache.org"),
        ("git clone git@github.com:apache/magpie.git", "Clone github.com:apache/magpie"),
    ],
)
def test_other_operations_are_named_in_words(command: str, sentence: str) -> None:
    assert describer.describe(command, "") == sentence


@pytest.mark.parametrize(
    ("signed", "sentence"),
    [
        ("commit\tFix the tally", "Sign commit \u201cFix the tally\u201d"),
        ("tag\tv0.9.0", "Sign tag v0.9.0"),
        ("push\t", "Sign the push certificate"),
    ],
)
def test_the_signed_object_names_what_is_signed(signed: str, sentence: str) -> None:
    assert describer.describe("", "", signed) == sentence


def test_the_signed_object_wins_over_a_rebase_that_names_no_commit(repo: Path) -> None:
    assert describer.describe("git rebase main", str(repo), "commit\tReplayed one") == (
        "Sign commit \u201cReplayed one\u201d (git rebase) on fix/tally in magpie"
    )


@pytest.mark.parametrize("command", ["", "ls -la", "make release", "echo 'git push'"])
def test_an_unrecognised_command_gets_the_generic_sentence(command: str) -> None:
    assert describer.describe(command, "") == describer.GENERIC


def test_a_missing_directory_costs_only_detail() -> None:
    assert describer.describe("git push", "/nonexistent/dir") == "Push the current branch to origin"


def test_a_long_subject_is_cut() -> None:
    sentence = describer.describe("", "", "commit\t" + "x" * 200)
    assert len(sentence) < 100 and sentence.endswith("\u2026\u201d")


def test_runs_on_its_own(repo: Path) -> None:
    out = subprocess.run(
        ["python3", "-I", str(SCRIPT), "git push", str(repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "Push fix/tally to origin (github.com:potiuk/magpie)"


def test_every_operation_in_a_chain_is_named(repo: Path) -> None:
    # The window is a consent prompt: a push after a commit must not hide
    # behind the commit's sentence.
    sentence = describer.describe('git commit -m "Fix it" && git push upstream', str(repo))
    assert sentence == (
        "2 operations: Sign commit \u201cFix it\u201d on fix/tally in magpie; "
        "then Push fix/tally to upstream (github.com:apache/magpie)"
    )


def test_the_signed_object_does_not_hide_a_push(repo: Path) -> None:
    sentence = describer.describe("git commit --amend --no-edit; git push -f", str(repo), "commit\tReal subject")
    assert sentence.startswith("2 operations: Sign commit \u201cReal subject\u201d on fix/tally in magpie; then Force-push")


@pytest.mark.parametrize(
    "command",
    [
        "echo vetted-op-git --caller c git-push-pr-head /wt b 1 o/r x 0abc",
        "printf %s vetted-op-git git-push-pr-head /wt b 1 o/r x 0abc",
    ],
)
def test_vetted_op_git_counts_only_as_the_program(command: str) -> None:
    assert describer.describe(command, "") == describer.GENERIC


def test_control_and_bidi_characters_are_removed() -> None:
    sentence = describer.describe("", "", "commit\tFix \u202ereversed\u202c and \x1b[31mred")
    assert "\u202e" not in sentence and "\x1b" not in sentence
    assert sentence == "Sign commit \u201cFix reversed and [31mred\u201d"
