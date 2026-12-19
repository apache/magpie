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

"""The `vetted-git-redirect` guard: a plain branch-moving `git` command that
the harness would run inside its sandbox is asked about, naming the
`vetted-op-git` operation that does the same outside it. Claude Code is the
harness that answers whether a line runs sandboxed."""

import json
import os
from pathlib import Path

import pytest

import agent_guard
import agent_guard.policy_source
import agent_guard.vetted_git
from agent_guard.harnesses import claude

REAL_POLICY_PATH = agent_guard.policy_source.DEFAULT_RELATIVE_PATH
REAL_PERSONAL_POLICY_PATH = agent_guard.policy_source.PERSONAL_RELATIVE_PATH
BRANCHES = {"main", "feature", "upstream/main", "HEAD~1", "abc1234"}
POLICY = '[repos]\nupstream = "apache/example"\n'
GIT_TABLE = '\n[git]\ncheckouts = ["/x"]\n'


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    # The secure sandbox denies every write to a vetted-ops policy path, so
    # the tests read the policy from a stand-in; one test puts the real ones back.
    monkeypatch.setattr(
        agent_guard.policy_source, "DEFAULT_RELATIVE_PATH", Path(".policy-under-test", "config.toml")
    )
    monkeypatch.setattr(
        agent_guard.policy_source, "PERSONAL_RELATIVE_PATH", Path("policy-under-test", "config.toml")
    )
    for name in ("MAGPIE_GUARD_OFF", "MAGPIE_ALLOW_SANDBOXED_GIT", "CLAUDE_PROJECT_DIR", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)

    def fake_run(args, cwd=None):
        # `git rev-parse --verify --quiet <word>^{commit}`: only known refs resolve.
        if args[:2] == ["git", "rev-parse"]:
            word = args[-1].removesuffix("^{commit}")
            return "0" * 40 if word in BRANCHES else None
        return None

    monkeypatch.setattr(agent_guard.vetted_git, "_run", fake_run)


def _project(tmp_path, *, policy=POLICY + GIT_TABLE, sandbox=None, approve=True):
    """A checkout with a vetted-ops policy and Claude Code settings, and a home holding
    its approved copy (``approve``: True for the policy itself, a string for other bytes)."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    if policy is not None:
        path = root / agent_guard.policy_source.DEFAULT_RELATIVE_PATH
        path.parent.mkdir(parents=True)
        path.write_text(policy)
    settings = {"sandbox": {"enabled": True}} if sandbox is None else sandbox
    (root / ".claude").mkdir()
    (root / ".claude" / "settings.json").write_text(json.dumps(settings))
    home = tmp_path / "home"
    approved = agent_guard.policy_source.approved_dir(home)
    approved.mkdir(parents=True)
    copy = (policy or POLICY + GIT_TABLE) if approve is True else approve
    if copy:
        ps = agent_guard.policy_source
        (approved / ps.approved_copy_name(Path(os.path.realpath(root)))).write_text(copy)
    return root, home


def ask(root, home, command, tool_input=None, cwd=None, managed_dirs=()):
    """The engine's vetted-git check, with Claude Code's sandbox answer for this project."""
    cwd = str(cwd or root)
    sandbox = claude.claude_sandbox(
        tool_input or {"command": command},
        cwd,
        home=str(home),
        project_dir=str(root),
        managed_dirs=managed_dirs,
    )
    return agent_guard.vetted_git.vetted_git_ask(command, cwd, sandbox, home=str(home))


@pytest.mark.parametrize(
    "command, op",
    [
        ("git rebase upstream/main", "git-rebase"),
        ("git rebase -i HEAD~3", "git-rebase"),
        ("git merge --ff-only upstream/main", "git-merge-upstream"),
        ("git merge feature", "git-merge-upstream"),
        ("git pull", "git-worktree-sync"),
        ("git pull --rebase upstream main", "git-fetch"),
        ("git switch feature", "git-switch "),
        ("git switch -", "git-switch "),
        ("git switch --detach abc1234", "git-switch "),
        ("git switch -c topic", "git-switch-create"),
        ("git switch --create topic upstream/main", "git-switch-create"),
        ("git checkout feature", "git-switch "),
        ("git checkout -", "git-switch "),
        ("git checkout --detach", "git-switch "),
        ("git checkout -b topic", "git-switch-create"),
        ("git checkout -B topic upstream/main", "git-switch-create"),
        ("git checkout --orphan fresh", "git-switch-create"),
        # a redirection is no file to restore
        ("git checkout feature 2>/dev/null", "git-switch "),
        ("git checkout --detach feature >/dev/null 2>&1", "git-switch "),
    ],
)
def test_branch_moving_commands_are_asked_about(tmp_path, command, op):
    root, home = _project(tmp_path)
    reason = ask(root, home, command)
    assert reason and "agent-guard[vetted-git-redirect]" in reason
    assert op in reason
    assert "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller <skill>" in reason
    assert "read-only" in reason and "MAGPIE_ALLOW_SANDBOXED_GIT=1" in reason


@pytest.mark.parametrize(
    "command",
    [
        "git checkout -- README.md",
        "git checkout main -- README.md",
        "git checkout HEAD~1 -- a b",
        "git checkout README.md",  # one word that is not a ref: a path
        "git checkout main README.md",  # `<tree-ish> <path>`: a file restore
        "git checkout -p",
        "git checkout --pathspec-from-file=list.txt",
        "git checkout",
        "git switch",
        "git rebase --abort",
        "git rebase --continue",
        "git rebase --skip",
        "git rebase --quit",
        "git merge --abort",
        "git merge --continue",
        "git merge-base HEAD upstream/main",
        "git rebase --help",
        "git status",
        "git log --oneline upstream/main..HEAD",
        "git diff upstream/main",
        "git fetch upstream main",
        "git restore README.md",
        "git commit -m x",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller x git-rebase /wt "
        + "a" * 40
        + " "
        + "b" * 40,
        "echo git rebase upstream/main",
        "MAGPIE_ALLOW_SANDBOXED_GIT=1 git rebase upstream/main",
    ],
)
def test_other_commands_are_left_alone(tmp_path, command):
    root, home = _project(tmp_path)
    assert ask(root, home, command) is None


@pytest.mark.parametrize(
    "command",
    [
        "git -C ../other rebase upstream/main",
        "git -c rebase.autoStash=true rebase upstream/main",
        "git --no-pager -c core.editor=true merge upstream/main",
        "GIT_EDITOR=true git rebase upstream/main",
        "env GIT_EDITOR=true git rebase upstream/main",
        "/usr/bin/git switch feature",
        "git status && git rebase upstream/main",
        "git fetch upstream main; git pull",
        "cd sub && git checkout feature",
        "echo $(git switch feature)",
        "bash -c 'git rebase upstream/main'",
    ],
)
def test_globals_wrappers_and_compound_lines_are_seen_through(tmp_path, command):
    root, home = _project(tmp_path)
    (tmp_path / "other" / ".git").mkdir(parents=True)
    policy = tmp_path / "other" / agent_guard.policy_source.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    policy.write_text(POLICY + GIT_TABLE)
    ps = agent_guard.policy_source
    other = Path(os.path.realpath(tmp_path / "other"))
    (ps.approved_dir(home) / ps.approved_copy_name(other)).write_text(POLICY + GIT_TABLE)
    assert ask(root, home, command)


def test_an_approval_for_another_checkout_does_not_cover_the_target(tmp_path):
    """The same bytes approved for ``repo`` do not approve ``other``: each checkout approves its own."""
    root, home = _project(tmp_path)
    (tmp_path / "other" / ".git").mkdir(parents=True)
    policy = tmp_path / "other" / agent_guard.policy_source.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    policy.write_text(POLICY + GIT_TABLE)
    assert ask(root, home, "git -C ../other rebase upstream/main") is None


def test_git_C_reads_the_policy_of_the_repository_it_targets(tmp_path):
    root, home = _project(tmp_path)
    (tmp_path / "bare" / ".git").mkdir(parents=True)  # no policy there
    assert ask(root, home, "git -C ../bare rebase upstream/main") is None


def test_a_cd_reads_the_policy_of_the_repository_it_moves_to(tmp_path):
    # `cd ../bare && git rebase` rebases bare, which configures no vetted git:
    # the policy of the directory the line starts in does not apply to it.
    root, home = _project(tmp_path)
    (tmp_path / "bare" / ".git").mkdir(parents=True)
    assert ask(root, home, "cd ../bare && git rebase upstream/main") is None
    # with that directory unknown, the check asks about the line's own
    assert ask(root, home, 'cd "$D" && git rebase upstream/main')


def test_no_sandbox_is_not_asked_about(tmp_path):
    root, home = _project(tmp_path, sandbox={"sandbox": {"enabled": False}})
    assert ask(root, home, "git rebase upstream/main") is None
    root2, home2 = _project(tmp_path / "b", sandbox={})
    assert ask(root2, home2, "git rebase upstream/main") is None


def test_sandbox_enabled_in_user_settings_counts(tmp_path):
    root, home = _project(tmp_path, sandbox={})
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
    assert ask(root, home, "git rebase upstream/main")
    # The project's local settings override the user's.
    (root / ".claude" / "settings.local.json").write_text(json.dumps({"sandbox": {"enabled": False}}))
    assert ask(root, home, "git rebase upstream/main") is None


def test_managed_settings_take_precedence(tmp_path):
    root, home = _project(tmp_path)
    managed = tmp_path / "managed"
    managed.mkdir()
    (managed / "managed-settings.json").write_text(json.dumps({"sandbox": {"enabled": False}}))
    assert ask(root, home, "git rebase upstream/main", managed_dirs=(managed,)) is None


def test_an_unsandboxed_call_is_not_asked_about_unless_the_settings_forbid_it(tmp_path):
    root, home = _project(tmp_path)
    command = "git rebase upstream/main"
    bypass = {"command": command, "dangerouslyDisableSandbox": True}
    assert ask(root, home, command, bypass) is None
    root2, home2 = _project(
        tmp_path / "b", sandbox={"sandbox": {"enabled": True, "allowUnsandboxedCommands": False}}
    )
    assert ask(root2, home2, command, bypass)


def test_an_excluded_command_is_not_asked_about(tmp_path):
    root, home = _project(
        tmp_path, sandbox={"sandbox": {"enabled": True, "excludedCommands": ["git rebase *"]}}
    )
    assert ask(root, home, "git rebase upstream/main") is None
    assert ask(root, home, "cd sub && git rebase upstream/main") is None
    # Chained with anything else, or redirected, the line runs sandboxed again.
    assert ask(root, home, "git status && git rebase upstream/main")
    assert ask(root, home, "git rebase upstream/main > log.txt")
    assert ask(root, home, "git pull")


def test_a_project_without_vetted_git_is_not_asked_about(tmp_path):
    root, home = _project(tmp_path, policy=POLICY)  # a policy, but no [git] table
    assert ask(root, home, "git rebase upstream/main") is None
    root2, home2 = _project(tmp_path / "b", policy=None)  # no policy at all
    assert ask(root2, home2, "git rebase upstream/main") is None
    root3, home3 = _project(tmp_path / "c", policy="not = [valid")
    assert ask(root3, home3, "git rebase upstream/main") is None


def test_the_operators_own_git_table_counts(tmp_path):
    root, home = _project(tmp_path, policy=POLICY)
    operator = agent_guard.policy_source.approved_dir(home) / "operator-git.toml"
    operator.write_text('["apache/other"]\ncheckouts = ["/x"]\n')
    assert ask(root, home, "git rebase upstream/main") is None
    operator.write_text('["apache/example"]\ncheckouts = ["/x"]\n')
    assert ask(root, home, "git rebase upstream/main")


def test_a_policy_in_the_protected_personal_layer_counts(tmp_path):
    root, home = _project(tmp_path, policy=None)
    personal = root / ".git" / "apache-magpie" / agent_guard.policy_source.PERSONAL_RELATIVE_PATH
    personal.parent.mkdir(parents=True)
    personal.write_text(POLICY + GIT_TABLE)
    assert ask(root, home, "git rebase upstream/main")


def test_the_committed_policy_at_its_real_path(tmp_path, monkeypatch):
    # The guard discovers the policy with the dispatcher's own resolver and paths.
    monkeypatch.setattr(agent_guard.policy_source, "DEFAULT_RELATIVE_PATH", REAL_POLICY_PATH)
    monkeypatch.setattr(agent_guard.policy_source, "PERSONAL_RELATIVE_PATH", REAL_PERSONAL_POLICY_PATH)
    assert REAL_POLICY_PATH == Path(".apache-magpie-overrides/tools/vetted-ops/config.toml")
    try:
        root, home = _project(tmp_path)
    except PermissionError:
        pytest.skip("the sandbox denies writes to vetted-ops policy paths; CI runs this test")
    else:
        assert ask(root, home, "git rebase upstream/main")


def test_an_unapproved_policy_is_not_asked_about(tmp_path):
    """Every vetted operation refuses an unapproved policy, so naming one would not help."""
    root, home = _project(tmp_path, approve=False)
    assert ask(root, home, "git rebase upstream/main") is None
    # A stale approval (the policy changed since it was copied) is no approval either.
    root2, home2 = _project(tmp_path / "b", approve=POLICY + GIT_TABLE + "# older\n")
    assert ask(root2, home2, "git rebase upstream/main") is None
    # The operator's own table is never taken for an approved policy.
    root3, home3 = _project(tmp_path / "c", approve=False)
    (agent_guard.policy_source.approved_dir(home3) / "operator-git.toml").write_text(POLICY + GIT_TABLE)
    assert ask(root3, home3, "git rebase upstream/main") is None


def test_an_approved_copy_that_is_a_symlink_does_not_count(tmp_path):
    root, home = _project(tmp_path, approve=False)
    elsewhere = tmp_path / "elsewhere.toml"
    elsewhere.write_text(POLICY + GIT_TABLE)
    ps = agent_guard.policy_source
    own = ps.approved_dir(home) / ps.approved_copy_name(Path(os.path.realpath(root)))
    try:
        own.symlink_to(elsewhere)  # under the checkout's own name, so only the symlink refusal stops it
    except OSError as exc:
        pytest.skip(f"symlinks not supported on this platform: {exc}")
    assert ask(root, home, "git rebase upstream/main") is None
    own.unlink()
    own.write_text(POLICY + GIT_TABLE)
    assert ask(root, home, "git rebase upstream/main")  # the same bytes as a regular file do count


def test_without_the_shared_resolver_it_never_fires(tmp_path, monkeypatch):
    root, home = _project(tmp_path)
    monkeypatch.setattr(agent_guard.vetted_git, "policy_source", None)
    assert ask(root, home, "git rebase upstream/main") is None


def test_the_global_off_switch_and_hook_env_override(tmp_path, monkeypatch):
    root, home = _project(tmp_path)
    monkeypatch.setenv("MAGPIE_ALLOW_SANDBOXED_GIT", "1")
    assert ask(root, home, "git rebase upstream/main") is None
    monkeypatch.delenv("MAGPIE_ALLOW_SANDBOXED_GIT")
    monkeypatch.setenv("MAGPIE_GUARD_OFF", "1")
    assert ask(root, home, "git rebase upstream/main") is None


class _Stdin:
    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text


def _hook(monkeypatch, capsys, root, home, command, harness_main=None):
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setattr(claude, "CLAUDE_MANAGED_DIRS", ())
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root)}
    monkeypatch.setattr("sys.stdin", _Stdin(json.dumps(event)))
    assert (harness_main or agent_guard.main)() == 0
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"] if out else None


def test_the_claude_code_hook_asks(monkeypatch, capsys, tmp_path):
    root, home = _project(tmp_path)
    decision = _hook(monkeypatch, capsys, root, home, "git rebase upstream/main")
    assert decision["permissionDecision"] == "ask"
    assert "vetted-git-redirect" in decision["permissionDecisionReason"]
    assert _hook(monkeypatch, capsys, root, home, "git status") is None


def test_the_codex_hook_never_redirects(monkeypatch, capsys, tmp_path):
    root, home = _project(tmp_path)
    assert _hook(monkeypatch, capsys, root, home, "git rebase upstream/main", agent_guard.codex_main) is None


def test_dispatch_never_denies_it(tmp_path):
    """The guard only asks: the deny-only adapters (`--check`, `--exec`, the others) let it through."""
    root, _home = _project(tmp_path)
    assert agent_guard.dispatch("git rebase upstream/main", cwd=str(root)) is None


def test_evaluate_asks_only_with_a_sandbox_answer_and_a_hook_that_can_ask(tmp_path, monkeypatch):
    root, home = _project(tmp_path)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    command = "git rebase upstream/main"
    verdict = agent_guard.evaluate(
        command, str(root), can_ask=True, sandbox=agent_guard.Sandbox(lambda _c: True, "the test files")
    )
    assert verdict and verdict.decision == "ask" and "vetted-git-redirect" in verdict.reason
    assert (
        agent_guard.evaluate(
            command, str(root), can_ask=True, sandbox=agent_guard.Sandbox(lambda _c: False, "the test files")
        )
        is None
    )
    assert agent_guard.evaluate(command, str(root), can_ask=True) is None
    # The check only advises: a hook that cannot ask never takes a sandbox answer.
    with pytest.raises(ValueError, match="can_ask=True"):
        agent_guard.evaluate(
            command, str(root), can_ask=False, sandbox=agent_guard.Sandbox(lambda _c: True, "the test files")
        )


def test_the_sandbox_is_consulted_only_for_a_branch_moving_git_command(tmp_path):
    root, home = _project(tmp_path)
    seen = []

    def runs_inside(command):
        seen.append(command)
        return True

    sandbox = agent_guard.Sandbox(runs_inside, "the test files")
    assert (
        agent_guard.vetted_git.vetted_git_ask("git status && ls", str(root), sandbox, home=str(home)) is None
    )
    assert seen == []
    reason = agent_guard.vetted_git.vetted_git_ask(
        "git rebase upstream/main", str(root), sandbox, home=str(home)
    )
    assert seen == ["git rebase upstream/main"]
    # What the sandbox keeps read-only is the adapter's to say.
    assert reason and "which keeps the test files read-only" in reason


def test_a_failing_sandbox_answer_never_breaks_the_shell(tmp_path, monkeypatch):
    root, home = _project(tmp_path)
    monkeypatch.setenv("HOME", str(home))

    def broken(_command):
        raise RuntimeError("settings unreadable")

    assert (
        agent_guard.evaluate(
            "git rebase upstream/main",
            str(root),
            can_ask=True,
            sandbox=agent_guard.Sandbox(broken, "the test files"),
        )
        is None
    )
