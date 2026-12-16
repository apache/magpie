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
        "git diff -- --stat",
        "uv run --project ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage --save pr.json pr-view 12",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage --dry-run list-ops",
    ],
)
def test_read_only_commands_are_allowed(command: str) -> None:
    assert copilot.copilot_read_only(command)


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
        "git -C /tmp status",
        "git log -- *",
        "gh pr view [1]",
    ],
)
def test_other_commands_are_not_allowed(command: str) -> None:
    assert not copilot.copilot_read_only(command)


_VETTED_READ = "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read"


@pytest.mark.parametrize(
    "command",
    [
        # the old check looked only for the program name among the first words
        "uv run --project ~/.claude/magpie/vetted-ops vetted-op-read x",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read",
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
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op --caller pr-triage pr-view 12",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-git --caller pr-triage git-push-branch",
        "/usr/bin/uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller pr-triage pr-view 12",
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


def test_script_entry_point_runs() -> None:
    event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}})
    proc = subprocess.run(
        [sys.executable, "-m", "agent_guard", "--copilot"],
        input=event,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["permissionDecision"] == "allow"
