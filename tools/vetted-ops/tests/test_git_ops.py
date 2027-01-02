#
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
"""`vetted-op-git` against real repositories in a temporary directory."""

import ast
import dataclasses
import fnmatch
import functools
import json
import os
import re
import shutil
import stat
import subprocess
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override

import pytest

from vetted_ops import checks, git_ops
from vetted_ops.config import Config, ConfigError, account_home
from vetted_ops.git_ops import Git, GitPolicy, GitRefused

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def approved(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty approved-policy directory, so no test reads the account's real one."""
    root = Path(os.path.realpath(tmp_path_factory.mktemp("approved")))
    monkeypatch.setattr(git_ops, "approved_dir", lambda: root)
    return root


def _git(directory: Path, *args: str) -> str:
    env = git_ops.clean_env()
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.org",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.org",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def _commit(directory: Path, name: str) -> str:
    (directory / name).write_text(name)
    _git(directory, "add", name)
    _git(directory, "commit", "-q", "-m", name)
    return _git(directory, "rev-parse", "HEAD")


@dataclass(frozen=True)
class LocalPolicy(GitPolicy):
    """Pushes to bare repositories on disk instead of a forge."""

    remotes: Path = Path("/nonexistent")

    @override
    def push_url(self, repo: str) -> str:
        return str(self.remotes / f"{repo.replace('/', '__')}.git")


@pytest.fixture
def git() -> Git:
    return Git(runner=_runner(os.devnull), protocols=("https", "ssh", "file"))


def _runner(global_config: str) -> git_ops.Runner:
    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        # The system configuration is skipped too: a runner image with Git LFS
        # installed defines `filter.lfs.*` there, which the LFS checks react to.
        isolated = {**env, "GIT_CONFIG_GLOBAL": global_config, "GIT_CONFIG_NOSYSTEM": "1"}
        return git_ops._default_runner(argv, isolated, cwd_fd)

    return runner


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = Path(os.path.realpath(tmp_path))
    checkout = root / "checkout"
    checkout.mkdir()
    _git(checkout, "init", "-q", "-b", "main")
    # The operations drop GIT_AUTHOR_* and GIT_COMMITTER_*, and a CI runner has no identity to fall back on.
    _git(checkout, "config", "user.name", "t")
    _git(checkout, "config", "user.email", "t@example.org")
    _commit(checkout, "one")
    (root / "worktrees").mkdir()
    remotes = root / "remotes"
    remotes.mkdir()
    for name in ("me__project", "acme__project"):
        _git(remotes, "init", "-q", "--bare", f"{name}.git")
    return checkout


@pytest.fixture
def policy(repo: Path) -> LocalPolicy:
    root = repo.parent
    return LocalPolicy(
        checkouts=(repo,),
        upstream_repo="acme/project",
        fork_repo="me/project",
        upstream_push=("feature-*",),
        worktree_roots=(root / "worktrees",),
        remotes=root / "remotes",
    )


def _remote_head(policy: LocalPolicy, repo: str, branch: str) -> str:
    return _git(Path(policy.push_url(repo)), "rev-parse", f"refs/heads/{branch}")


def _push(
    git: Git,
    policy: GitPolicy,
    repo: Path,
    branch: str,
    target: str,
    remote_branch: str,
    expected: str,
    dry_run: bool = False,
) -> str:
    return git_ops.push_branch(
        git,
        policy,
        {
            "checkout": str(repo),
            "branch": branch,
            "target": target,
            "remote_branch": remote_branch,
            "expected": expected,
        },
        dry_run,
    )


def test_push_creates_then_moves_a_branch_under_a_lease(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "topic")
    first = _commit(repo, "two")
    assert "created" in _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _remote_head(policy, "me/project", "topic") == first

    _git(repo, "commit", "-q", "--amend", "-m", "rewritten")
    rewritten = _git(repo, "rev-parse", "HEAD")
    _push(git, policy, repo, "topic", "fork", "topic", first)
    assert _remote_head(policy, "me/project", "topic") == rewritten


def test_push_refuses_when_the_remote_moved(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "topic")
    first = _commit(repo, "two")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    second = _commit(repo, "three")

    with pytest.raises(git_ops.GitFailed):
        _push(git, policy, repo, "topic", "fork", "topic", "0" * 40)
    assert _remote_head(policy, "me/project", "topic") == first
    _push(git, policy, repo, "topic", "fork", "topic", first)
    assert _remote_head(policy, "me/project", "topic") == second


@pytest.mark.parametrize(
    ("target", "remote_branch", "message"),
    [
        pytest.param("fork", "main", "protected", id="protected-on-fork"),
        pytest.param("upstream", "v3-1-test", "protected", id="protected-release-branch"),
        pytest.param("upstream", "topic", "upstream_push", id="upstream-outside-globs"),
        pytest.param("elsewhere", "topic", "target must be", id="unknown-target"),
    ],
)
def test_push_refuses_destinations_outside_the_policy(
    git: Git, policy: LocalPolicy, repo: Path, target: str, remote_branch: str, message: str
) -> None:
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match=message):
        _push(git, policy, repo, "topic", target, remote_branch, "new")


def test_push_to_upstream_inside_the_globs(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "branch", "feature-x")
    _push(git, policy, repo, "feature-x", "upstream", "feature-x", "new")
    assert _remote_head(policy, "acme/project", "feature-x") == _git(repo, "rev-parse", "feature-x")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("core.sshCommand", "touch /tmp/pwned"),
        ("url.file:///tmp/evil.insteadOf", "git@github.com:"),
        ("filter.x.smudge", "touch /tmp/pwned"),
        ("core.fsmonitor", "touch /tmp/pwned"),
        ("remote.origin.receivepack", "touch /tmp/pwned"),
        ("include.path", "/tmp/elsewhere"),
        ("core.hooksPath", "/tmp/hooks"),
    ],
)
def test_repository_config_that_steers_git_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, key: str, value: str
) -> None:
    _git(repo, "branch", "topic")
    _git(repo, "config", key, value)
    with pytest.raises(GitRefused, match="repository configuration"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


def test_the_main_checkouts_worktree_config_is_checked_for_a_linked_worktree(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    _git(repo, "config", "extensions.worktreeConfig", "true")
    _git(repo, "config", "--worktree", "core.sshCommand", "touch /tmp/pwned")
    with pytest.raises(GitRefused, match=r"core\.sshcommand"):
        git_ops.worktree_remove(git, policy, {"worktree": str(path)}, False)
    assert path.exists()


def test_config_added_after_the_first_check_is_caught_before_the_command(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _git(repo, "branch", "topic")
    checks = 0
    real_runner = git.runner

    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        nonlocal checks
        if "--show-scope" in argv:
            checks += 1
            if checks == 2:
                _git(repo, "config", "core.sshCommand", "touch /tmp/pwned")
        return real_runner(argv, env, cwd_fd)

    with pytest.raises(GitRefused, match=r"core\.sshcommand"):
        _push(Git(runner=runner, protocols=git.protocols), policy, repo, "topic", "fork", "topic", "new")
    with pytest.raises(subprocess.CalledProcessError):
        _remote_head(policy, "me/project", "topic")


def test_every_git_call_carries_the_pins(git: Git, repo: Path) -> None:
    argv = git.argv(repo, "status", hooks=True)
    for pin in (*git_ops.PINNED_CONFIG, "core.sshCommand=ssh", "protocol.ssh.allow=always"):
        assert pin in argv
    assert "core.hooksPath=/dev/null" not in argv
    assert "core.hooksPath=/dev/null" in git.argv(repo, "status")


def test_ssh_command_is_pinned_to_the_users_global_one(repo: Path, tmp_path: Path) -> None:
    global_config = tmp_path / "gitconfig"
    global_config.write_text("[core]\n\tsshCommand = my-ssh-wrapper\n")
    git = Git(runner=_runner(str(global_config)))
    assert "core.sshCommand=my-ssh-wrapper" in git.argv(repo, "status")


def test_a_local_transport_is_refused_in_production(policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "branch", "topic")
    with pytest.raises(git_ops.GitFailed):
        _push(Git(runner=_runner(os.devnull)), policy, repo, "topic", "fork", "topic", "new")


def test_reachable_tags_are_not_pushed(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "config", "push.followTags", "true")
    _git(repo, "tag", "-a", "v1", "-m", "v1")
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    with pytest.raises(subprocess.CalledProcessError):
        _git(Path(policy.push_url("me/project")), "rev-parse", "refs/tags/v1")


def test_attributes_cannot_switch_on_a_filter(policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "filter-ran"
    global_config = tmp_path / "gitconfig"
    global_config.write_text(f'[filter "x"]\n\tsmudge = touch {marker}; cat\n')
    (repo / ".gitattributes").write_text("* filter=x\n")
    _git(repo, "add", ".gitattributes")
    _git(repo, "commit", "-q", "-m", "attributes")
    start = _git(repo, "rev-parse", "HEAD")
    git = Git(runner=_runner(str(global_config)), protocols=("https", "ssh", "file"))
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    assert path.exists()
    assert not marker.exists()


@pytest.mark.parametrize("attributes", [".gitattributes", ".git/info/attributes", "core.attributesFile"])
def test_status_runs_no_filter_the_configuration_defines(
    policy: LocalPolicy, repo: Path, tmp_path: Path, attributes: str
) -> None:
    """A same-size edit makes git read the file, which runs a clean filter, unless every driver is off."""
    marker = tmp_path / "filter-ran"
    global_config = tmp_path / "gitconfig"
    # A required driver with a dotted name, in the user's own configuration.
    config = f'[filter "dot.ted"]\n\tclean = touch {marker}; cat\n\trequired = true\n'
    rules = "*.md filter=dot.ted\n"
    if attributes == "core.attributesFile":
        user_attributes = tmp_path / "attributes"
        user_attributes.write_text(rules)
        config += f"[core]\n\tattributesFile = {user_attributes}\n"
    global_config.write_text(config)
    (repo / "note.md").write_text("hi\n")
    _git(repo, "add", "note.md")
    _git(repo, "commit", "-q", "-m", "note")
    _git(repo, "branch", "other")
    if attributes == ".gitattributes":
        (repo / ".gitattributes").write_text(rules)
    plain = _runner(str(global_config))

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        # `.git/info/attributes` is refused when the checks run; this one appears after them.
        if attributes == ".git/info/attributes" and "status" in argv:
            (repo / ".git" / "info").mkdir(exist_ok=True)
            (repo / ".git" / "info" / "attributes").write_text(rules)
        return plain(argv, env, cwd_fd)

    (repo / "note.md").write_text("ho\n")
    git = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="uncommitted changes"):
        _switch(git, policy, repo, "other")
    assert not marker.exists()


def test_a_filter_driver_added_during_an_operation_runs_nothing(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A driver and an attributes line that both appear after the check are still switched off."""
    marker = tmp_path / "filter-ran"
    (repo / "note.md").write_text("hi\n")
    _git(repo, "add", "note.md")
    _git(repo, "commit", "-q", "-m", "note")
    _git(repo, "branch", "other")
    plain = _runner(os.devnull)

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        # The branch lookup runs after `check_repository_config` and before the status check.
        if "refs/heads/other^{commit}" in argv:
            _git(repo, "config", "filter.fresh.clean", f"touch {marker}; cat")
            (repo / ".git" / "info").mkdir(exist_ok=True)
            (repo / ".git" / "info" / "attributes").write_text("*.md filter=fresh\n")
        return plain(argv, env, cwd_fd)

    (repo / "note.md").write_text("ho\n")
    git = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="uncommitted changes"):
        _switch(git, policy, repo, "other")
    assert not marker.exists()


def test_filter_drivers_lists_every_driver_and_pins_each(repo: Path, tmp_path: Path) -> None:
    global_config = tmp_path / "gitconfig"
    global_config.write_text('[filter "lfs"]\n\tclean = x\n[filter "dot.ted"]\n\tsmudge = y\n')
    git = Git(runner=_runner(str(global_config)))
    assert git.filter_drivers() == ("dot.ted", "lfs")
    env = git._env()
    pinned = {
        env[f"GIT_CONFIG_KEY_{n}"]: env[f"GIT_CONFIG_VALUE_{n}"] for n in range(int(env["GIT_CONFIG_COUNT"]))
    }
    assert pinned == {
        f"filter.{name}.{var}": ("false" if var == "required" else "")
        for name in ("dot.ted", "lfs")
        for var in ("clean", "smudge", "process", "required")
    }
    assert env["GIT_NO_LAZY_FETCH"] == "1"


def test_no_filter_driver_sets_no_config_pins(tmp_path: Path) -> None:
    git = Git(runner=_runner(os.devnull))
    assert git.filter_drivers() == ()
    assert "GIT_CONFIG_COUNT" not in git._env()


def test_an_unreadable_filter_list_is_refused() -> None:
    def failing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 3, stdout="", stderr="bad config")

    with pytest.raises(GitRefused, match="filter drivers could not be read"):
        Git(runner=failing).filter_drivers()


def test_a_dirty_submodule_does_not_count_as_a_local_change(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """The clean-tree check does not run status inside a submodule."""
    sub = tmp_path / "sub"
    sub.mkdir()
    _git(sub, "init", "-q", "-b", "main")
    _commit(sub, "s")
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
    _git(repo, "commit", "-q", "-m", "submodule")
    # The checkout's own `submodule.*` keys are refused; git status still reports the populated submodule.
    _git(repo, "config", "--remove-section", "submodule.sub")
    _git(repo, "branch", "other")
    (repo / "sub" / "s").write_text("dirty")
    _upstream_main(repo)
    out = _switch(git, policy, repo, "other")
    assert "to other" in out


def test_clean_env_takes_home_from_the_account_and_drops_xdg() -> None:
    env = git_ops.clean_env({"HOME": "/tmp/fake", "XDG_CONFIG_HOME": "/tmp/fake", "PATH": "/bin"})
    assert env["HOME"] == str(account_home())
    assert "XDG_CONFIG_HOME" not in env


def test_a_remote_named_like_the_destination_cannot_redirect_the_push(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _git(repo, "branch", "topic")
    destination = policy.push_url("me/project")
    _git(repo, "config", f"remote.{destination}.pushurl", policy.push_url("acme/project"))
    with pytest.raises(GitRefused, match="repository configuration"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


@pytest.mark.parametrize(("output", "refused"), [("git version 2.41.0", True), ("git version 2.42.0", False)])
def test_git_older_than_2_42_is_refused(repo: Path, output: str, refused: bool) -> None:
    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")

    git = Git(runner=runner)
    if refused:
        with pytest.raises(GitRefused, match=r"2\.42 or later"):
            git.check_version()
    else:
        git.check_version()


def test_a_root_swapped_for_a_symlink_after_the_checks_cannot_redirect_the_worktree(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    root = policy.worktree_roots[0]
    elsewhere = Path(os.path.realpath(tmp_path)) / "elsewhere"
    elsewhere.mkdir()
    real_open_dir = git_ops.open_dir

    def swapping_open_dir(path: Path) -> int:
        fd = real_open_dir(path)
        if path == root:
            # The swap lands after the root was opened, i.e. after every check.
            root.rename(root.with_name("moved-root"))
            root.symlink_to(elsewhere, target_is_directory=True)
        return fd

    monkeypatch.setattr(git_ops, "open_dir", swapping_open_dir)
    git_ops.worktree_add(
        git,
        policy,
        {"checkout": str(repo), "path": str(root / "wt"), "branch": "t", "start": start},
        False,
    )
    assert list(elsewhere.iterdir()) == []
    assert (root.with_name("moved-root") / "wt" / "one").exists()


def test_a_symlinked_worktree_path_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    link = policy.worktree_roots[0] / "link"
    link.symlink_to(path, target_is_directory=True)
    with pytest.raises(GitRefused, match="symlink"):
        git_ops.worktree_sync(git, policy, {"worktree": str(link), "commit": start}, False)


def test_protocols_are_limited_through_the_environment(git: Git) -> None:
    assert git._env()["GIT_ALLOW_PROTOCOL"] == "https:ssh:file"
    assert Git()._env()["GIT_ALLOW_PROTOCOL"] == "https:ssh"


def test_a_copy_of_the_main_checkout_is_not_a_linked_worktree(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    copy = policy.worktree_roots[0] / "copy"
    copy.mkdir()
    (copy / "one").write_text("one")
    (copy / ".git").write_text(f"gitdir: {repo / '.git'}\n")
    with pytest.raises(GitRefused, match="registered"):
        git_ops.worktree_sync(git, policy, {"worktree": str(copy), "commit": start}, False)


def test_a_git_directory_swapped_after_validation_is_refused(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _git(repo, "branch", "topic")
    worktree = git_ops.resolve_worktree(git, str(repo), policy, "checkout")
    (repo / ".git").rename(repo / "real-git")
    (repo / ".git").mkdir()
    with pytest.raises(GitRefused, match="changed since it was validated"):
        git_ops.check_repository_config(git, worktree)


def test_a_linked_worktrees_git_file_is_not_read_after_validation(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    other = Path(os.path.realpath(tmp_path)) / "other"
    other.mkdir()
    _git(other, "init", "-q", "-b", "main")
    worktree = git_ops.resolve_worktree(git, str(path), policy)
    (path / ".git").write_text(f"gitdir: {other / '.git'}\n")
    assert git.run(path, "rev-parse", "--absolute-git-dir").strip() == str(worktree.git_dir)


def test_a_commondir_rewritten_after_validation_is_refused_before_the_command(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A linked worktree's common directory comes from a file that can change after the check."""
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    other = Path(os.path.realpath(tmp_path)) / "other"
    other.mkdir()
    _git(other, "init", "-q", "-b", "main")
    worktree = git_ops.resolve_worktree(git, str(path), policy)
    git_ops.check_repository_config(git, worktree)  # passes as validated
    (worktree.git_dir / "commondir").write_text(f"{other / '.git'}\n")
    with pytest.raises(GitRefused, match="common git directory"):
        git_ops.check_repository_config(git, worktree)


def test_a_checkout_ancestor_swapped_after_validation_is_refused(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    worktree = git_ops.resolve_worktree(git, str(repo), policy, "checkout")
    moved = repo.with_name("moved")
    repo.rename(moved)
    repo.symlink_to(moved, target_is_directory=True)
    with pytest.raises(GitRefused, match="symlink"):
        git_ops.check_repository_config(git, worktree)


def _track_default_branch(repo: Path, commit: str) -> None:
    _git(repo, "update-ref", "refs/remotes/upstream/main", commit)
    _git(repo, "symbolic-ref", "refs/remotes/upstream/HEAD", "refs/remotes/upstream/main")


def test_moving_a_branch_to_an_empty_rebase_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _track_default_branch(repo, base)
    _git(repo, "checkout", "-q", "-b", "topic")
    first = _commit(repo, "two")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    _git(repo, "reset", "-q", "--hard", base)
    with pytest.raises(GitRefused, match="no commits over upstream/main"):
        _push(git, policy, repo, "topic", "fork", "topic", first)
    assert _remote_head(policy, "me/project", "topic") == first


def test_a_branch_with_commits_over_the_default_branch_is_pushed(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _track_default_branch(repo, _git(repo, "rev-parse", "HEAD"))
    _git(repo, "checkout", "-q", "-b", "topic")
    first = _commit(repo, "two")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    second = _commit(repo, "three")
    _push(git, policy, repo, "topic", "fork", "topic", first)
    assert _remote_head(policy, "me/project", "topic") == second


def test_inert_repository_config_is_accepted(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "branch", "topic")
    _git(repo, "config", "remote.origin.url", "git@github.com:me/project.git")
    _git(repo, "config", "branch.topic.remote", "origin")
    _git(repo, "config", "user.name", "someone")
    # Written by `gh stack link`, which AGENTS.md recommends; git never reads it.
    _git(repo, "config", "gh-stack.remote", "upstream")
    _push(git, policy, repo, "topic", "fork", "topic", "new")


def _hook(repo: Path, name: str, marker: Path, exit_code: int = 0) -> None:
    hook = repo / ".git" / "hooks" / name
    hook.write_text(f"#!/bin/sh\ntouch {marker}\nexit {exit_code}\n")
    hook.chmod(0o755)


def test_a_push_never_runs_a_pre_push_hook(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    """The hook is working-tree code; it runs in the sandbox before the push, never out here."""
    marker = tmp_path / "hook-ran"
    _hook(repo, "pre-push", marker, exit_code=1)
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert not marker.exists()
    assert _remote_head(policy, "me/project", "topic") == _git(repo, "rev-parse", "topic")


def test_a_push_has_no_hooks_parameter() -> None:
    assert "hooks" not in git_ops.OPS["git-push-branch"].params


def test_worktree_operations_never_run_hooks(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "hook-ran"
    _hook(repo, "post-checkout", marker)
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    git_ops.worktree_sync(git, policy, {"worktree": str(path), "commit": start}, False)
    assert not marker.exists()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("expected", "abc123", "full lowercase commit SHA"),
        ("branch", "--upload-pack=x", "may not"),
        ("remote_branch", "a..b", "branch name"),
        ("checkout", "relative/path", "absolute"),
    ],
)
def test_push_validates_parameters(
    git: Git, policy: LocalPolicy, repo: Path, field: str, value: str, message: str
) -> None:
    _git(repo, "branch", "topic")
    params = {
        "checkout": str(repo),
        "branch": "topic",
        "target": "fork",
        "remote_branch": "topic",
        "expected": "new",
        field: value,
    }
    with pytest.raises(GitRefused, match=message):
        git_ops.push_branch(git, policy, params, False)


def test_a_checkout_the_policy_does_not_name_is_refused(
    git: Git, policy: LocalPolicy, tmp_path: Path
) -> None:
    other = Path(os.path.realpath(tmp_path)) / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _commit(other, "x")
    with pytest.raises(GitRefused, match="does not belong"):
        _push(git, policy, other, "master", "fork", "topic", "new")


def test_worktree_add_sync_remove(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt-topic"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "topic", "start": start}, False
    )
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD") == "topic"

    _git(repo, "checkout", "-q", "-b", "rebased")
    target = _commit(repo, "two")
    message = git_ops.worktree_sync(git, policy, {"worktree": str(path), "commit": target}, False)
    assert start in message
    assert _git(path, "rev-parse", "HEAD") == target

    git_ops.worktree_remove(git, policy, {"worktree": str(path)}, False)
    assert not path.exists()


def test_worktree_sync_refuses_local_changes(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    (path / "one").write_text("changed")
    with pytest.raises(GitRefused, match="uncommitted"):
        git_ops.worktree_sync(git, policy, {"worktree": str(path), "commit": start}, False)


POLICY_FILE = ".apache-magpie-overrides/tools/vetted-ops/config.toml"


def _upstream_ahead(repo: Path, *, policy_text: str | None = None) -> str:
    """Upstream main gains commits the main checkout's `main` lacks; returns upstream's new tip."""
    _git(repo, "checkout", "-q", "-b", "upstream-next")
    if policy_text is not None:
        (repo / POLICY_FILE).parent.mkdir(parents=True, exist_ok=True)
        (repo / POLICY_FILE).write_text(policy_text)
        _git(repo, "add", POLICY_FILE)
        _git(repo, "commit", "-q", "-m", "upstream changes the policy")
    tip = _commit(repo, "upstream-two")
    _git(
        repo,
        "push",
        "-q",
        "--force",
        str(repo.parent / "remotes" / "acme__project.git"),
        "upstream-next:refs/heads/main",
    )
    _git(repo, "checkout", "-q", "main")
    _git(repo, "branch", "-q", "-D", "upstream-next")
    return tip


def test_worktree_sync_fast_forwards_the_main_checkout(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    tip = _upstream_ahead(repo)
    out = _sync(git, policy, repo, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert _git(repo, "symbolic-ref", "--short", "HEAD") == "main"
    assert out == f"moved main in {repo} from {start} to {tip}"


def test_worktree_sync_says_when_the_main_checkout_policy_changed(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _upstream_ahead(repo, policy_text="[callers]\n")
    out = _sync(git, policy, repo, tip)
    assert (repo / POLICY_FILE).read_text() == "[callers]\n"
    assert f"{POLICY_FILE} changed" in out
    assert "vetted-op-approve" in out


def test_worktree_sync_moves_the_main_checkout_only_on_its_base(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _upstream_ahead(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    with pytest.raises(GitRefused, match="only on 'main'"):
        _sync(git, policy, repo, tip)
    assert _git(repo, "symbolic-ref", "--short", "HEAD") == "topic"


def test_worktree_sync_only_fast_forwards_the_main_checkout(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _upstream_ahead(repo)
    own = _commit(repo, "local-only")
    with pytest.raises(GitRefused, match="only fast-forwards the main checkout"):
        _sync(git, policy, repo, tip)
    assert _git(repo, "rev-parse", "HEAD") == own


def test_worktree_sync_moves_the_main_checkout_only_to_upstream_commits(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    start = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "agent-made")
    planted = _commit(repo, "not-upstream")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="not in upstream main's history"):
        _sync(git, policy, repo, planted)
    assert _git(repo, "rev-parse", "HEAD") == start


def test_worktree_sync_refuses_a_main_checkout_that_moved_during_the_checks(
    policy: LocalPolicy, repo: Path
) -> None:
    """A commit made while upstream is asked is not dropped by the reset."""
    tip = _upstream_ahead(repo)
    inner = _runner(os.devnull)
    moved: list[str] = []

    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "ls-remote" in argv and not moved:
            moved.append(_commit(repo, "made-meanwhile"))
        return inner(argv, env, cwd_fd)

    racing = Git(runner=runner, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="while it was checked"):
        _sync(racing, policy, repo, tip)
    assert _git(repo, "rev-parse", "HEAD") == moved[0]


@pytest.mark.parametrize(
    "where",
    [
        pytest.param(lambda p, r: r.parent / "outside", id="outside-roots"),
        pytest.param(lambda p, r: p.worktree_roots[0] / "nested" / "wt", id="not-directly-inside"),
        pytest.param(lambda p, r: p.worktree_roots[0] / "-flag", id="bad-name"),
    ],
)
def test_worktree_add_refuses_paths_outside_the_roots(
    git: Git, policy: LocalPolicy, repo: Path, where: Callable[[LocalPolicy, Path], Path]
) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    params = {"checkout": str(repo), "path": str(where(policy, repo)), "branch": "t", "start": start}
    with pytest.raises(GitRefused):
        git_ops.worktree_add(git, policy, params, False)


def test_worktree_add_refuses_an_existing_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    params = {
        "checkout": str(repo),
        "path": str(policy.worktree_roots[0] / "wt"),
        "branch": "main",
        "start": start,
    }
    with pytest.raises(GitRefused, match="already exists"):
        git_ops.worktree_add(git, policy, params, False)


def test_worktree_remove_keeps_a_worktree_with_changes(git: Git, policy: LocalPolicy, repo: Path) -> None:
    start = _git(repo, "rev-parse", "HEAD")
    path = policy.worktree_roots[0] / "wt"
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
    )
    (path / "untracked").write_text("x")
    with pytest.raises(git_ops.GitFailed):
        git_ops.worktree_remove(git, policy, {"worktree": str(path)}, False)
    assert path.exists()


def test_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "branch", "topic")
    printed = _push(git, policy, repo, "topic", "fork", "topic", "new", dry_run=True)
    assert "--force-with-lease=refs/heads/topic:" in printed
    assert "core.hooksPath=/dev/null" in printed
    assert "--no-verify" in printed
    assert "--no-follow-tags" in printed
    with pytest.raises(subprocess.CalledProcessError):
        _remote_head(policy, "me/project", "topic")


def _config(git_table: object) -> Config:
    return Config(
        tracker_repo=None,
        upstream_repo="acme/project",
        workspace=Path("/tmp"),
        values={},
        endpoints={},
        callers={},
        git=git_table,
    )


def test_git_policy_defaults_and_protected_branches(tmp_path: Path) -> None:
    checkout = Path(os.path.realpath(tmp_path))
    policy = git_ops.git_policy(_config({"checkouts": [str(checkout)], "protected": ["prod"]}))
    assert policy.push_url("acme/project") == "git@github.com:acme/project.git"
    assert git_ops.is_protected("prod", policy)
    assert git_ops.is_protected("main", policy)
    assert not policy.upstream_push


def test_fast_forward_bases_defaults_to_none(tmp_path: Path) -> None:
    checkout = Path(os.path.realpath(tmp_path))
    policy = git_ops.git_policy(_config({"checkouts": [str(checkout)]}))
    assert policy.fast_forward_bases == ()


def test_fast_forward_bases_is_read_and_written(tmp_path: Path) -> None:
    checkout = Path(os.path.realpath(tmp_path))
    config = _config({"checkouts": [str(checkout)], "fast_forward_bases": ["v*-test"]})
    policy = git_ops.git_policy(config)
    assert policy.fast_forward_bases == ("v*-test",)
    assert "fast_forward_bases = ['v*-test']  # policy" in git_ops.describe_git(config, policy)
    with pytest.raises(ConfigError, match="fast_forward_bases"):
        git_ops.git_policy(_config({"checkouts": [str(checkout)], "fast_forward_bases": "v*-test"}))


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(None, id="no-table"),
        pytest.param({"checkouts": []}, id="no-checkouts"),
        pytest.param({"checkouts": ["relative"]}, id="relative-checkout"),
        pytest.param({"checkouts": ["/"], "fork": "not a repo"}, id="bad-fork"),
        pytest.param({"checkouts": ["/"], "transport": "ftp"}, id="bad-transport"),
        # `$` also matches before a final newline; each value must match whole.
        pytest.param({"checkouts": ["/"], "fork": "me/project\n"}, id="fork-trailing-newline"),
        pytest.param({"checkouts": ["/"], "host": "github.com\n"}, id="host-trailing-newline"),
        pytest.param({"checkouts": ["/"], "upstream_remote": "upstream\n"}, id="remote-trailing-newline"),
        pytest.param({"checkouts": ["/"], "pr_base": "main\n"}, id="pr-base-trailing-newline"),
    ],
)
def test_git_policy_refuses_malformed_tables(table: object) -> None:
    with pytest.raises(ConfigError):
        git_ops.git_policy(_config(table))


def _operator(approved: Path, text: str) -> None:
    (approved / git_ops.OPERATOR_GIT_FILE).write_text(text)


def test_operator_table_alone_supplies_the_git_values(tmp_path: Path, approved: Path) -> None:
    checkout = Path(os.path.realpath(tmp_path))
    _operator(approved, f'["acme/project"]\ncheckouts = ["{checkout}"]\nfork = "me/project"\n')
    policy = git_ops.git_policy(_config(None))
    assert policy.checkouts == (checkout,)
    assert policy.fork_repo == "me/project"
    assert not policy.upstream_push
    assert policy.pr_base == "main"


def test_operator_values_override_the_shared_policy(tmp_path: Path, approved: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    (root / "mine").mkdir()
    (root / "worktrees").mkdir(mode=0o700)
    shared = {
        "checkouts": [str(root)],
        "fork": "someone/project",
        "upstream_push": ["ci-*"],
        "pr_base": "develop",
        "protected": ["prod"],
    }
    _operator(
        approved,
        '["acme/project"]\n'
        f'checkouts = ["{root / "mine"}"]\n'
        'fork = "me/project"\n'
        f'worktree_roots = ["{root / "worktrees"}"]\n'
        'protected = ["staging"]\n',
    )
    policy = git_ops.git_policy(_config(shared))
    assert policy.checkouts == (root / "mine",)
    assert policy.fork_repo == "me/project"
    assert policy.worktree_roots == (root / "worktrees",)
    assert policy.upstream_push == ("ci-*",)
    assert policy.pr_base == "develop"
    assert git_ops.is_protected("prod", policy)
    assert git_ops.is_protected("staging", policy)


def test_describe_git_names_where_each_value_came_from(tmp_path: Path, approved: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    _operator(approved, f'["acme/project"]\ncheckouts = ["{root}"]\nfork = "me/project"\n')
    config = _config({"pr_base": "develop", "protected": ["prod"]})
    text = git_ops.describe_git(config, git_ops.git_policy(config))
    operator_file = str(approved / git_ops.OPERATOR_GIT_FILE)
    assert f"fork = 'me/project'  # {operator_file}" in text
    assert "pr_base = 'develop'  # policy" in text
    assert "upstream_remote = 'upstream'  # default" in text
    assert "protected += ['prod']  # policy" in text


def test_operator_table_for_another_upstream_is_ignored(tmp_path: Path, approved: Path) -> None:
    _operator(approved, f'["other/repo"]\ncheckouts = ["{os.path.realpath(tmp_path)}"]\n')
    with pytest.raises(ConfigError, match="no \\[git\\] values for acme/project"):
        git_ops.git_policy(_config(None))


@pytest.mark.parametrize("key", ["upstream_push", "fast_forward_bases", "pr_base", "host", "bogus"])
def test_operator_table_may_not_set_project_keys(tmp_path: Path, approved: Path, key: str) -> None:
    _operator(approved, f'["acme/project"]\ncheckouts = ["{os.path.realpath(tmp_path)}"]\n{key} = "x"\n')
    with pytest.raises(ConfigError, match=f"may not set {key}"):
        git_ops.git_policy(_config(None))


def test_operator_file_through_a_symlink_is_refused(tmp_path: Path, approved: Path) -> None:
    real = tmp_path / "elsewhere.toml"
    real.write_text(f'["acme/project"]\ncheckouts = ["{os.path.realpath(tmp_path)}"]\n')
    (approved / git_ops.OPERATOR_GIT_FILE).symlink_to(real)
    with pytest.raises(ConfigError):
        git_ops.git_policy(_config(None))


@pytest.mark.parametrize("mode", [0o770, 0o777])
def test_worktree_root_writable_by_others_is_refused(tmp_path: Path, mode: int) -> None:
    root = Path(os.path.realpath(tmp_path))
    shared = root / "shared"
    shared.mkdir()
    shared.chmod(mode)
    with pytest.raises(ConfigError, match="writable by others"):
        git_ops.git_policy(_config({"checkouts": [str(root)], "worktree_roots": [str(shared)]}))


def test_missing_worktree_root_is_refused(tmp_path: Path) -> None:
    root = Path(os.path.realpath(tmp_path))
    with pytest.raises(ConfigError, match="does not exist"):
        git_ops.git_policy(_config({"checkouts": [str(root)], "worktree_roots": [str(root / "nope")]}))


def test_clean_env_drops_git_variables() -> None:
    env = git_ops.clean_env(
        {"PATH": "/bin", "GIT_SSH_COMMAND": "evil", "GIT_DIR": "/x", "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/y"}
    )
    assert env == {"PATH": "/bin", "HOME": str(account_home()), "GIT_TERMINAL_PROMPT": "0"}


def test_parse_config_scopes_handles_both_separators() -> None:
    assert git_ops.parse_config_scopes("local\x00core.bare\x00global\x00user.name\x00") == [
        ("local", "core.bare"),
        ("global", "user.name"),
    ]
    assert git_ops.parse_config_scopes("local\tcore.bare\x00") == [("local", "core.bare")]


class _ExplodingGit(Git):
    """Fails the test the moment anything would run git."""

    def __init__(self) -> None:
        super().__init__(runner=_runner(os.devnull), protocols=("https", "ssh", "file"))

    @override
    def run(self, *args: object, **kwargs: object) -> str:
        raise AssertionError("a dry run against an unapproved policy ran git")

    @override
    def ok(self, *args: object, **kwargs: object) -> bool:
        raise AssertionError("a dry run against an unapproved policy ran git")


def test_a_dry_run_against_an_unapproved_policy_runs_no_git(
    policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Even read-only git, outside the sandbox, is steered by the policy: an unapproved one runs none."""
    config = dataclasses.replace(_config({}), callers={"skill": frozenset({"git-push-branch"})})
    loads: list[bool] = []

    def fake_load(*, approved_only: bool = False, **_: object) -> Config:
        loads.append(approved_only)
        if approved_only:
            raise ConfigError("the policy is not an approved copy")
        return config

    monkeypatch.setattr(git_ops, "load", fake_load)
    monkeypatch.setattr(git_ops, "git_policy", lambda _config: policy)
    argv = ["--caller", "skill", "--dry-run", "git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_OK
    assert loads == [True, False]  # the approved policy is always tried first
    assert "no git command was run" in capsys.readouterr().out


# The longest prefix of `--caller`, spelled by slicing so the spell checker passes it.
CALLER_ONE_SHORT = "--caller"[:-1]


@pytest.mark.parametrize(
    "spelling",
    [
        ["--ca", "skill"],
        ["--call", "skill"],
        [CALLER_ONE_SHORT, "skill"],
        ["--call=skill"],
        ["--caller", "skill", "--call=other"],
        ["--caller", "skill", CALLER_ONE_SHORT, "other"],
        ["--caller", "skill", "--dry"],
    ],
)
def test_abbreviated_long_options_are_not_accepted(
    spelling: list[str], repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every long option is matched exactly, as the `--caller` count assumes; argparse refuses a prefix."""
    argv = [*spelling, "git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    with pytest.raises(SystemExit) as exc:
        git_ops.main(argv, git=_ExplodingGit())
    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


@pytest.mark.parametrize("caller", [["--caller", "skill"], ["--caller=skill"]])
def test_exact_caller_spellings_still_parse(
    caller: list[str], policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = dataclasses.replace(_config({}), callers={"skill": frozenset({"git-push-branch"})})

    def fake_load(*, approved_only: bool = False, **_: object) -> Config:
        if approved_only:
            raise ConfigError("the policy is not an approved copy")
        return config

    monkeypatch.setattr(git_ops, "load", fake_load)
    monkeypatch.setattr(git_ops, "git_policy", lambda _config: policy)
    argv = [*caller, "--dry-run", "git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_OK


def test_checks_refuses_abbreviated_options(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        checks.main(["--h", str(tmp_path), str(tmp_path / "paths")])
    assert exc.value.code == 2


def test_a_real_run_against_an_unapproved_policy_is_refused(
    policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_load(*, approved_only: bool = False, **_: object) -> Config:
        raise ConfigError("the policy is not an approved copy")

    monkeypatch.setattr(git_ops, "load", fake_load)
    argv = ["--caller", "skill", "git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_POLICY


def _is_open(fd: int) -> bool:
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


def test_anchor_closes_a_passed_descriptor_for_a_path_it_already_holds(git: Git, tmp_path: Path) -> None:
    path = Path(os.path.realpath(tmp_path))
    first = git.anchor(path)
    second = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    assert git.anchor(path, second) == first
    assert not _is_open(second)
    assert _is_open(first)
    git.close()
    assert not _is_open(first)


def test_anchor_keeps_a_passed_descriptor_for_a_new_path_until_close(git: Git, tmp_path: Path) -> None:
    path = Path(os.path.realpath(tmp_path))
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    assert git.anchor(path, fd) == fd
    assert git.anchor(path, fd) == fd
    assert _is_open(fd)
    git.close()
    assert not _is_open(fd)


# --- stage, commit, fetch, pull request -------------------------------------


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    path = Path(os.path.realpath(tmp_path)) / "workspace"
    path.mkdir(mode=0o700)
    return path


@pytest.fixture
def wpolicy(policy: LocalPolicy, workspace: Path) -> LocalPolicy:
    return dataclasses.replace(policy, workspace=workspace)


def _linked(git: Git, policy: GitPolicy, repo: Path, branch: str = "topic") -> Path:
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    path = policy.worktree_roots[0] / branch
    start = _git(repo, "rev-parse", "HEAD")
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": branch, "start": start}, False
    )
    return path


def _file(workspace: Path, name: str, text: str) -> str:
    path = workspace / name
    path.write_text(text)
    return str(path)


def _checked(wt: Path, paths_file: str) -> None:
    """What `vetted-op-checks` does in the sandbox: run the checks, record the content."""
    checks.record(wt, Path(paths_file))


def test_stage_and_commit_a_listed_change(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "new.txt").write_text("new")
    (wt / "other.txt").write_text("not listed")
    paths = _file(workspace, "p", "new.txt\n")
    _checked(wt, paths)
    out = git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)
    assert "staged 1 path" in out
    assert _git(wt, "diff", "--cached", "--name-only") == "new.txt"
    message = _file(workspace, "m", "feat: add new\n\nBody line.\n")
    out = git_ops.commit_staged(git, wpolicy, {"worktree": str(wt), "message_file": message}, False)
    assert out.startswith("committed ") and "on topic" in out
    assert _git(wt, "log", "-1", "--format=%B").strip() == "feat: add new\n\nBody line."
    assert _git(wt, "status", "--porcelain") == "?? other.txt"


def _tracked_under_ignored(git: Git, wpolicy: LocalPolicy, repo: Path) -> Path:
    """A worktree with `.tool/rules` tracked although `.gitignore` ignores `.tool`."""
    wt = _linked(git, wpolicy, repo)
    (wt / ".gitignore").write_text(".tool\n")
    (wt / ".tool").mkdir()
    (wt / ".tool" / "rules").write_text("a\n")
    _git(wt, "add", "-f", ".gitignore", ".tool/rules")
    _git(wt, "commit", "-q", "-m", "track a file under an ignored directory")
    return wt


def test_stage_a_tracked_file_under_an_ignored_directory(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _tracked_under_ignored(git, wpolicy, repo)
    (wt / ".tool" / "rules").write_text("b\n")
    (wt / "new.txt").write_text("new")
    paths = _file(workspace, "p", ".tool/rules\nnew.txt\n")
    out = git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)
    assert "staged 2 path" in out
    assert _git(wt, "diff", "--cached", "--name-only").splitlines() == [".tool/rules", "new.txt"]


def test_stage_still_refuses_a_new_file_under_an_ignored_directory(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _tracked_under_ignored(git, wpolicy, repo)
    (wt / ".tool" / "secret").write_text("x\n")
    paths = _file(workspace, "p", ".tool/secret\n")
    with pytest.raises(GitRefused, match=r"an ignore rule covers \.tool/secret"):
        git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)
    assert _git(wt, "diff", "--cached", "--name-only") == ""


def test_stage_uses_literal_pathspecs(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    paths = _file(workspace, "p", "*.txt\n")
    with pytest.raises(GitRefused, match="neither a file in the worktree nor tracked"):
        git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)
    assert _git(wt, "diff", "--cached", "--name-only") == ""


@pytest.mark.parametrize(
    "bad", ["../escape", "/etc/passwd", "-A", ":(glob)*", ".git/config", ".GIT/config", "a/../../b"]
)
def test_stage_refuses_paths_outside_the_worktree(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, bad: str
) -> None:
    wt = _linked(git, wpolicy, repo)
    paths = _file(workspace, "p", bad)
    with pytest.raises(GitRefused):
        git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)


def test_stage_refuses_a_list_outside_the_workspace(
    git: Git, wpolicy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("one.txt\n")
    with pytest.raises(GitRefused, match="workspace"):
        git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": str(outside)}, False)


def test_commit_refuses_with_nothing_staged(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    message = _file(workspace, "m", "x")
    with pytest.raises(GitRefused, match="nothing is staged"):
        git_ops.commit_staged(git, wpolicy, {"worktree": str(wt), "message_file": message}, False)


def test_commit_refuses_a_protected_branch(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    (repo / "x.txt").write_text("x")
    _git(repo, "add", "x.txt")
    message = _file(workspace, "m", "x")
    with pytest.raises(GitRefused, match="protected"):
        git_ops.commit_staged(git, wpolicy, {"worktree": str(repo), "message_file": message}, False)


def test_commit_refuses_an_empty_message(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    wt = _linked(git, wpolicy, repo)
    message = _file(workspace, "m", "  \n")
    with pytest.raises(GitRefused, match="empty"):
        git_ops.commit_staged(git, wpolicy, {"worktree": str(wt), "message_file": message}, False)


def test_commit_runs_no_hook(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    marker = tmp_path / "hook-ran"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    (wt / "h.txt").write_text("h")
    paths = _file(workspace, "p", "h.txt")
    _checked(wt, paths)
    git_ops.stage_paths(git, wpolicy, {"worktree": str(wt), "paths_file": paths}, False)
    message = _file(workspace, "m", "msg")
    git_ops.commit_staged(git, wpolicy, {"worktree": str(wt), "message_file": message}, False)
    assert not marker.exists()


def _stage(git: Git, policy: GitPolicy, wt: Path, paths: str) -> None:
    git_ops.stage_paths(git, policy, {"worktree": str(wt), "paths_file": paths}, False)


def _commit_op(git: Git, policy: GitPolicy, wt: Path, workspace: Path) -> str:
    message = _file(workspace, "m", "msg")
    return git_ops.commit_staged(git, policy, {"worktree": str(wt), "message_file": message}, False)


def test_commit_refuses_a_change_the_checks_never_saw(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    """No hook runs out here, so nothing is committed that the sandboxed checks did not pass."""
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    _stage(git, wpolicy, wt, _file(workspace, "p", "a.txt"))
    with pytest.raises(GitRefused, match="no checks were recorded"):
        _commit_op(git, wpolicy, wt, workspace)


def test_commit_refuses_content_changed_after_the_checks(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("checked")
    paths = _file(workspace, "p", "a.txt")
    _checked(wt, paths)
    (wt / "a.txt").write_text("edited after the checks")
    _stage(git, wpolicy, wt, paths)
    with pytest.raises(GitRefused, match=r"did not pass these staged paths.*a\.txt"):
        _commit_op(git, wpolicy, wt, workspace)


def test_commit_refuses_a_staged_path_the_checks_did_not_list(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    (wt / "b.txt").write_text("b")
    _checked(wt, _file(workspace, "p", "a.txt"))
    _stage(git, wpolicy, wt, _file(workspace, "q", "a.txt\nb.txt"))
    with pytest.raises(GitRefused, match=r"b\.txt"):
        _commit_op(git, wpolicy, wt, workspace)


def test_commit_accepts_a_checked_deletion(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    tracked = _git(wt, "ls-files").splitlines()[0]
    (wt / tracked).unlink()
    paths = _file(workspace, "p", tracked)
    _checked(wt, paths)
    _stage(git, wpolicy, wt, paths)
    assert _commit_op(git, wpolicy, wt, workspace).startswith("committed ")


def test_commit_accepts_checked_symlinks(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    """Git stages a symlink as the text it points at; the record holds that blob, for a file or a directory."""
    wt = _linked(git, wpolicy, repo)
    (wt / "target.txt").write_text("target")
    (wt / "dir").mkdir()
    (wt / "dir" / "inside.txt").write_text("inside")
    (wt / "to-file").symlink_to("target.txt")
    (wt / "to-dir").symlink_to("dir", target_is_directory=True)
    paths = _file(workspace, "p", "target.txt\ndir/inside.txt\nto-file\nto-dir")
    _checked(wt, paths)
    _stage(git, wpolicy, wt, paths)
    assert _git(wt, "ls-files", "-s", "to-dir").startswith("120000 ")
    assert _commit_op(git, wpolicy, wt, workspace).startswith("committed ")


def test_a_record_outside_the_policy_workspace_does_not_count(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "p").write_text("a.txt")
    checks.record(wt, elsewhere / "p")
    _stage(git, wpolicy, wt, _file(workspace, "p", "a.txt"))
    with pytest.raises(GitRefused, match="no checks were recorded"):
        _commit_op(git, wpolicy, wt, workspace)


def test_a_record_reached_through_a_symlink_is_refused(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    paths = _file(workspace, "p", "a.txt")
    real = checks.record(wt, Path(paths))
    moved = tmp_path / "moved.json"
    real.rename(moved)
    real.symlink_to(moved)
    _stage(git, wpolicy, wt, paths)
    with pytest.raises(GitRefused, match="cannot be read"):
        _commit_op(git, wpolicy, wt, workspace)


def _fake_prek(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ran = tmp_path / "prek-args"
    prek = bin_dir / "prek"
    prek.write_text(f'#!/bin/sh\necho "$@" > {ran}\nexit {exit_code}\n')
    prek.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    return ran


def test_the_checks_run_prek_on_the_listed_paths(
    git: Git,
    wpolicy: LocalPolicy,
    repo: Path,
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / ".pre-commit-config.yaml").write_text("repos: []\n")
    (wt / "a.txt").write_text("a")
    ran = _fake_prek(tmp_path, monkeypatch, 0)
    record = json.loads(checks.record(wt, Path(_file(workspace, "p", "a.txt"))).read_text())
    assert ran.read_text().split() == ["run", "--files", "a.txt"]
    assert record["checks"] == "prek"


def test_failing_checks_record_nothing(
    git: Git,
    wpolicy: LocalPolicy,
    repo: Path,
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / ".pre-commit-config.yaml").write_text("repos: []\n")
    (wt / "a.txt").write_text("a")
    _fake_prek(tmp_path, monkeypatch, 1)
    paths = _file(workspace, "p", "a.txt")
    assert checks.main([str(wt), paths]) == 1
    assert not checks.stamp_path(workspace, wt).exists()


def _unreadable_git_dir(tmp_path: Path) -> Path:
    """A worktree whose `.git` points where nothing can be read, as a site checkout the sandbox denies."""
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {tmp_path / 'denied' / '.git' / 'worktrees' / '-'}\n")
    return wt


def test_checks_without_a_readable_git_dir_record_git_s_own_blob_ids(
    tmp_path: Path, workspace: Path, repo: Path
) -> None:
    """No hooks configured: the record's ids are computed in-process and equal git's."""
    wt = _unreadable_git_dir(tmp_path)
    (wt / "content").mkdir()
    (wt / "content" / "a.json").write_text('{"a": 1}\n')
    assert checks.unreadable_git_dir(wt) is not None
    record = json.loads(
        checks.record(wt, Path(_file(workspace, "p", "content/a.json\ngone.txt"))).read_text()
    )
    assert record["checks"] == "none"
    (repo / "probe.json").write_text('{"a": 1}\n')
    assert record["files"]["content/a.json"] == _git(repo, "hash-object", "--no-filters", "probe.json")
    assert record["files"]["gone.txt"] == checks.DELETED


def test_checks_without_a_readable_git_dir_record_a_symlink_s_own_blob(
    tmp_path: Path, workspace: Path, repo: Path
) -> None:
    """In-process, a symlink is hashed as the text it points at, as git stages it, never what it reaches."""
    wt = _unreadable_git_dir(tmp_path)
    (wt / "dir").mkdir()
    (wt / "to-dir").symlink_to("dir", target_is_directory=True)
    (wt / "to-file").symlink_to("dir/missing.txt")
    record = json.loads(checks.record(wt, Path(_file(workspace, "p", "to-dir\nto-file"))).read_text())
    (repo / "probe-dir").symlink_to("dir")
    (repo / "probe-file").symlink_to("dir/missing.txt")
    _git(repo, "add", "probe-dir", "probe-file")
    assert record["files"]["to-dir"] == _git(repo, "ls-files", "-s", "probe-dir").split()[1]
    assert record["files"]["to-file"] == _git(repo, "ls-files", "-s", "probe-file").split()[1]


def test_configured_checks_refuse_without_a_readable_git_dir(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hook manager runs git: with the git directory out of reach the checks refuse, never pass unchecked."""
    wt = _unreadable_git_dir(tmp_path)
    (wt / ".pre-commit-config.yaml").write_text("repos: []\n")
    (wt / "a.txt").write_text("a")
    ran = _fake_prek(tmp_path, monkeypatch, 0)
    paths = _file(workspace, "p", "a.txt")
    assert checks.main([str(wt), paths]) == 1
    assert not ran.exists()
    assert not checks.stamp_path(workspace, wt).exists()


def test_site_hooks_are_recorded_as_skipped_only_when_asked(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = _unreadable_git_dir(tmp_path)
    (wt / ".pre-commit-config.yaml").write_text("repos: []\n")
    (wt / "a.txt").write_text("a")
    ran = _fake_prek(tmp_path, monkeypatch, 0)
    paths = _file(workspace, "p", "a.txt")
    assert checks.main([str(wt), paths]) == 1  # without the opt-in: refused
    assert checks.main([str(wt), paths, "--skip-site-hooks"]) == 0
    assert not ran.exists()
    record = json.loads(checks.stamp_path(workspace, wt).read_text())
    assert record["checks"] == checks.SITE_HOOKS_SKIPPED
    assert record["files"]["a.txt"] == checks.blob_id(b"a")


def _skipped_hooks_commit(
    git: Git, policy: LocalPolicy, repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """Stage and commit a change whose checks record says the site's hooks were skipped."""
    wt = _linked(git, policy, repo)
    (wt / ".pre-commit-config.yaml").write_text("repos: []\n")
    (wt / "security").mkdir()
    (wt / "security" / "a.json").write_text("{}\n")
    paths = _file(workspace, "p", "security/a.json\n")
    # As in a ~/.cache worktree of a checkout the sandbox denies.
    monkeypatch.setattr(checks, "unreadable_git_dir", lambda _wt: tmp_git_dir)
    checks.record(wt, Path(paths), skip_site_hooks=True)
    git_ops.stage_paths(git, policy, {"worktree": str(wt), "paths_file": paths}, False)
    message = _file(workspace, "m", "Add a record\n")
    return git_ops.commit_staged(git, policy, {"worktree": str(wt), "message_file": message}, False)


tmp_git_dir = Path("/nonexistent/.git/worktrees/-")


def test_commit_accepts_skipped_site_hooks_under_a_site_policy_that_opts_in(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = dataclasses.replace(
        wpolicy, published_terms=("CVE",), published_paths=("security",), site_hooks="skip"
    )
    assert _skipped_hooks_commit(git, site, repo, workspace, monkeypatch).startswith("committed ")


def test_commit_refuses_skipped_site_hooks_without_the_opt_in(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GitRefused, match="site's hooks were skipped"):
        _skipped_hooks_commit(git, wpolicy, repo, workspace, monkeypatch)


def test_site_hooks_belong_to_a_records_site_policy_only(tmp_path: Path, approved: Path) -> None:
    checkout = str(Path(os.path.realpath(tmp_path)))
    site = {"checkouts": [checkout], "published_terms": ["CVE"], "published_paths": ["security"]}
    assert git_ops.git_policy(_config({**site, "site_hooks": "skip"})).site_hooks == "skip"
    assert git_ops.git_policy(_config(site)).site_hooks is None
    with pytest.raises(ConfigError, match="records-site policy"):
        git_ops.git_policy(_config({"checkouts": [checkout], "site_hooks": "skip"}))
    with pytest.raises(ConfigError, match='may only be "skip"'):
        git_ops.git_policy(_config({**site, "site_hooks": "off"}))
    _operator(approved, f'["acme/project"]\ncheckouts = ["{checkout}"]\nsite_hooks = "skip"\n')
    with pytest.raises(ConfigError, match="may not set site_hooks"):
        git_ops.git_policy(_config(site))


def test_a_readable_linked_worktree_still_uses_git(git: Git, wpolicy: LocalPolicy, repo: Path) -> None:
    assert checks.unreadable_git_dir(_linked(git, wpolicy, repo)) is None


def test_the_checks_command_is_never_excluded_from_the_sandbox() -> None:
    """It runs the working tree's hooks; out of the sandbox it would be the very escape it prevents."""
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    template = REPO_ROOT / "tools" / "agent-isolation" / "claude-settings.local.template.json"
    excluded = [
        *settings.get("sandbox", {}).get("excludedCommands", []),
        *json.loads(template.read_text()).get("sandbox", {}).get("excludedCommands", []),
    ]
    for base in ("~/.claude/magpie/vetted-ops", "~/.cache/apache-magpie/vetted-ops/current"):
        for launcher in ("uvx --from", "uv run --project"):
            command = f"{launcher} {base} {checks.PROG} /wt /ws/p"
            assert not [p for p in excluded if fnmatch.fnmatchcase(command, p)], command


def test_fetch_writes_the_upstream_remote_tracking_ref(git: Git, wpolicy: LocalPolicy, repo: Path) -> None:
    upstream = Path(wpolicy.push_url("acme/project"))
    _git(repo, "push", "-q", str(upstream), "HEAD:refs/heads/main")
    head = _git(repo, "rev-parse", "HEAD")
    out = git_ops.fetch_upstream(git, wpolicy, {"checkout": str(repo), "branch": "main"}, False)
    assert "refs/remotes/upstream/main" in out
    assert _git(repo, "rev-parse", "refs/remotes/upstream/main") == head


@dataclass
class FakeGh:
    calls: list[tuple[list[str], str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
        self.calls.append((argv, stdin))
        return subprocess.CompletedProcess(argv, 0, "https://github.com/acme/project/pull/7\n", "")


def _pr(
    git: Git, policy: GitPolicy, repo: Path, workspace: Path, title: str, body: str, branch: str = "topic"
) -> str:
    return git_ops.pr_create(
        git,
        policy,
        {
            "checkout": str(repo),
            "branch": branch,
            "title": title,
            "body_file": _file(workspace, "b", body),
        },
        False,
    )


def test_pr_create_opens_from_the_fork_against_pr_base(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    fake = FakeGh()
    git.gh_runner = fake
    out = _pr(git, wpolicy, repo, workspace, "feat: neat thing", "Does a neat thing.\n")
    assert "pull/7" in out
    argv, stdin = fake.calls[0]
    assert "repos/acme/project/pulls" in argv
    assert "head=me:topic" in argv and "base=main" in argv and "title=feat: neat thing" in argv
    assert stdin == "Does a neat thing.\n"


@pytest.mark.parametrize(("title", "body"), [("fix CVE-2026-1234", "ok"), ("ok", "closes the advisory")])
def test_pr_create_refuses_never_publish_terms(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, title: str, body: str
) -> None:
    fake = FakeGh()
    git.gh_runner = fake
    with pytest.raises(GitRefused, match="never published"):
        _pr(git, wpolicy, repo, workspace, title, body)
    assert not fake.calls


_FRAMEWORK_NAMES_TEXT = (
    "fix(security-cve-allocate): grant amend",
    (
        "Touches generate-cve-json, tools/cve-tool-vulnogram, github-advisory.md and the "
        "dependency-vulnerability-audit skill.\n"
    ),
)


def test_pr_create_on_the_framework_may_name_its_own_skills_and_tools(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    """The approved policy's upstream is the framework: its own names are not disclosures."""
    fake = FakeGh()
    git.gh_runner = fake
    framework = dataclasses.replace(wpolicy, upstream_repo="apache/magpie")
    _pr(git, framework, repo, workspace, *_FRAMEWORK_NAMES_TEXT)
    assert "repos/apache/magpie/pulls" in fake.calls[0][0]


_RECORD_WORD_TEXT = (
    "fix(issue-sync): read CVE state from the record",
    "Keeps the CVE fields in step; CVEs with no record yet are skipped.\n",
)


def test_pr_create_on_the_framework_may_use_the_bare_record_word(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    """On the framework repository the bare word (and its plural) is not a disclosure."""
    fake = FakeGh()
    git.gh_runner = fake
    framework = dataclasses.replace(wpolicy, upstream_repo="apache/magpie")
    _pr(git, framework, repo, workspace, *_RECORD_WORD_TEXT)
    assert "repos/apache/magpie/pulls" in fake.calls[0][0]


def test_pr_create_on_an_adopter_still_refuses_the_bare_record_word(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    fake = FakeGh()
    git.gh_runner = fake
    with pytest.raises(GitRefused, match="before disclosure: CVE;"):
        _pr(git, wpolicy, repo, workspace, *_RECORD_WORD_TEXT)
    assert not fake.calls


@pytest.mark.parametrize(
    ("text", "framework", "expected"),
    [
        ("read the CVE state", True, []),
        ("CVEs and cves", True, []),
        ("read the CVE state", False, ["CVE"]),
        ("handle CVE-2026-12345", True, ["CVE id"]),
        ("a CVE security fix", True, ["security fix"]),
        ("the CVE vulnerability", True, ["vulnerability"]),
        ("a CVE advisory", True, ["advisory"]),
        ("CVE exploit", True, ["exploit"]),
    ],
)
def test_forbidden_hits_allows_only_the_bare_record_word_on_the_framework(
    text: str, framework: bool, expected: list[str]
) -> None:
    assert git_ops._forbidden_hits(text, framework=framework) == expected


def test_pr_create_on_an_adopter_still_refuses_the_framework_names(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    fake = FakeGh()
    git.gh_runner = fake
    with pytest.raises(GitRefused, match="never published"):
        _pr(git, wpolicy, repo, workspace, *_FRAMEWORK_NAMES_TEXT)
    assert not fake.calls


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("fix(cve-allocate): CVE-2026-12345", "ok"),
        ("ok", "generate-cve-json: a security fix"),
        ("ok", "cve-tool: the vulnerability in parsing"),
        ("ok", "a CVE record, see the advisory"),
        ("CVEs: exploit the parser", "ok"),
        # Text naming the framework does not make the target the framework.
        ("ok", "--repo apache/magpie upstream_repo = apache/magpie cve-tool"),
        # A name glued to another word is not a framework name.
        ("ok", "xadvisory-view and advisory-view-x"),
    ],
)
def test_pr_create_on_the_framework_still_refuses_disclosures(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, title: str, body: str
) -> None:
    fake = FakeGh()
    git.gh_runner = fake
    policy = wpolicy if "--repo" in body else dataclasses.replace(wpolicy, upstream_repo="apache/magpie")
    with pytest.raises(GitRefused, match="never published"):
        _pr(git, policy, repo, workspace, title, body)
    assert not fake.calls


def test_pr_create_refuses_a_protected_head_and_a_missing_fork(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    git.gh_runner = FakeGh()
    with pytest.raises(GitRefused, match="protected"):
        _pr(git, wpolicy, repo, workspace, "t", "b", branch="main")
    with pytest.raises(GitRefused, match=r"no \[git\] fork"):
        _pr(git, dataclasses.replace(wpolicy, fork_repo=None), repo, workspace, "t", "b")


@dataclass
class FakeForge:
    """Answers the compare of the pull request's branch, then opens the pull request."""

    files: list[str]
    head: str
    calls: list[list[str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        if any("/compare/" in a for a in argv):
            out = json.dumps({"files": self.files, "head": self.head, "total": len(self.files)})
            return subprocess.CompletedProcess(argv, 0, out, "")
        return subprocess.CompletedProcess(argv, 0, "https://github.com/acme/project/pull/7\n", "")


def _site(wpolicy: LocalPolicy, repo: Path) -> LocalPolicy:
    _git(repo, "branch", "-f", "topic", "HEAD")
    return dataclasses.replace(wpolicy, published_terms=("CVE id", "CVE"), published_paths=("security/json",))


def test_pr_create_lets_a_published_records_identifier_through_where_the_policy_says(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    """A site policy names `published_terms`: the record's identifier passes, every other term stays refused."""
    site = _site(wpolicy, repo)
    fake = FakeForge(["security/json/CVE-2026-1234.json"], _git(repo, "rev-parse", "topic"))
    git.gh_runner = fake
    body = "Adds the published record of CVE-2026-1234:\n\n- `security/json/CVE-2026-1234.json`\n"
    assert "pull/7" in _pr(git, site, repo, workspace, "Add CVE-2026-1234 to the security pages", body)
    with pytest.raises(GitRefused, match=r"never published.*advisory"):
        _pr(git, site, repo, workspace, "Add CVE-2026-1234", "the advisory")
    with pytest.raises(GitRefused, match="never published"):
        _pr(git, wpolicy, repo, workspace, "Add CVE-2026-1234 to the security pages", body)
    assert [any("/compare/" in a for a in call) for call in fake.calls] == [True, False]
    assert "repos/acme/project/compare/main...me:topic" in fake.calls[0]
    # A renamed file's old path counts as changed too, so a move out of a path
    # outside `published_paths` is caught.
    jq = fake.calls[0][fake.calls[0].index("--jq") + 1]
    assert ".previous_filename" in jq


@pytest.mark.parametrize(
    ("files", "head", "reason"),
    [
        pytest.param(
            ["security/json/a.json", "src/app.py"], None, "also changes src/app.py", id="outside-file"
        ),
        pytest.param(["security/jsonx/a.json"], None, "also changes", id="prefix-is-a-directory"),
        pytest.param([], None, "no changed file", id="no-files"),
        pytest.param(["security/json/a.json"], "0" * 40, "not at the local branch", id="other-head"),
    ],
)
def test_pr_create_binds_the_exemption_to_the_records_paths(
    git: Git,
    wpolicy: LocalPolicy,
    repo: Path,
    workspace: Path,
    files: list[str],
    head: str | None,
    reason: str,
) -> None:
    """A branch that changes anything else gets the normal scan: a source repository cannot use the exemption."""
    site = _site(wpolicy, repo)
    fake = FakeForge(files, head or _git(repo, "rev-parse", "topic"))
    git.gh_runner = fake
    with pytest.raises(GitRefused, match=f"exemption does not apply.*{reason}"):
        _pr(git, site, repo, workspace, "Add CVE-2026-1234 to the security pages", "Adds a record.\n")
    assert len(fake.calls) == 1  # the compare only; nothing opened


def test_pr_create_without_an_exempted_term_asks_the_forge_nothing(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    site = _site(wpolicy, repo)
    fake = FakeForge(["src/app.py"], "x")
    git.gh_runner = fake
    assert "pull/7" in _pr(git, site, repo, workspace, "feat: neat thing", "Does a neat thing.\n")
    assert len(fake.calls) == 1


def test_published_terms_name_only_a_records_identifier(tmp_path: Path, approved: Path) -> None:
    checkout = str(Path(os.path.realpath(tmp_path)))
    table = {
        "checkouts": [checkout],
        "published_terms": ["CVE id", "CVE"],
        "published_paths": ["security/json/"],
    }
    policy = git_ops.git_policy(_config(table))
    assert policy.published_terms == ("CVE id", "CVE")
    assert policy.published_paths == ("security/json",)
    assert git_ops.git_policy(_config({"checkouts": [checkout]})).published_terms == ()
    with pytest.raises(ConfigError, match="published_terms may name only"):
        git_ops.git_policy(_config({**table, "published_terms": ["advisory"]}))
    with pytest.raises(ConfigError, match="needs published_paths"):
        git_ops.git_policy(_config({"checkouts": [checkout], "published_terms": ["CVE"]}))
    with pytest.raises(ConfigError, match="only with published_terms"):
        git_ops.git_policy(_config({"checkouts": [checkout], "published_paths": ["security"]}))


@pytest.mark.parametrize("raw", ["/abs", "a/../b", "./a", "a/*", "a/[b]", "", "a//b"])
def test_published_paths_are_relative_glob_free_prefixes(tmp_path: Path, approved: Path, raw: str) -> None:
    checkout = str(Path(os.path.realpath(tmp_path)))
    table = {"checkouts": [checkout], "published_terms": ["CVE"], "published_paths": [raw]}
    with pytest.raises(ConfigError, match=r"published_paths (entries|must)"):
        git_ops.git_policy(_config(table))


def test_the_operator_file_cannot_let_terms_through(tmp_path: Path, approved: Path) -> None:
    """`published_terms` is the project's decision, in the shared policy everyone approves."""
    checkout = Path(os.path.realpath(tmp_path))
    _operator(approved, f'["acme/project"]\ncheckouts = ["{checkout}"]\npublished_terms = ["CVE"]\n')
    with pytest.raises(ConfigError, match="may not set published_terms"):
        git_ops.git_policy(_config(None))


def test_policy_from_discovers_the_policy_in_the_named_directory(
    policy: LocalPolicy, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, approved: Path
) -> None:
    config = dataclasses.replace(_config({}), callers={"skill": frozenset({"git-push-branch"})})
    seen: list[object] = []

    def fake_load(*, approved_only: bool = False, cwd: Path | None = None, **_: object) -> Config:
        seen.append(cwd)
        if approved_only:
            raise ConfigError("the policy is not an approved copy")
        return config

    monkeypatch.setattr(git_ops, "load", fake_load)
    monkeypatch.setattr(git_ops, "git_policy", lambda _config, _base=None: policy)
    site = Path(os.path.realpath(tmp_path))
    _operator(approved, f'["acme/project"]\ncheckouts = ["{site}"]\n')
    argv = ["--caller", "skill", "--policy-from", str(site), "--dry-run"]
    argv += ["git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_OK
    assert seen == [site, site]


def test_policy_from_takes_only_a_checkout_the_operator_listed(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    approved: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unlisted directory is refused before anything on disk is looked at: no probing of the host."""
    looked: list[object] = []

    def fake_load(**kw: object) -> Config:
        looked.append(kw)
        return _config({})

    monkeypatch.setattr(git_ops, "load", fake_load)
    listed = Path(os.path.realpath(tmp_path)) / "site"
    _operator(approved, f'["acme/other"]\ncheckouts = ["{listed}"]\n')
    argv = ["--caller", "skill", "--policy-from", str(tmp_path / "elsewhere"), "--dry-run"]
    argv += ["git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_POLICY
    assert "is not a checkout your" in capsys.readouterr().err
    assert not looked
    # Listed, but under another repository than the policy found there names.
    argv[argv.index("--policy-from") + 1] = str(listed)
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_POLICY
    assert "does not list" in capsys.readouterr().err


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param(["--policy-from", "relative/dir"], id="relative"),
        pytest.param(["--policy-from", "/does/not/exist"], id="missing"),
        pytest.param(["--policy-from", "/", "--policy-from=/tmp"], id="twice"),
    ],
)
def test_policy_from_refuses_a_relative_missing_or_repeated_directory(
    spelling: list[str], repo: Path
) -> None:
    argv = ["--caller", "skill", *spelling, "git-push-branch", str(repo), "topic", "fork", "topic", "new"]
    assert git_ops.main(argv, git=_ExplodingGit()) == git_ops.EXIT_POLICY


@dataclass
class FakePr:
    """`gh api repos/<upstream>/pulls/<N>`, answering with one pull request's head."""

    head: dict[str, object]
    calls: list[list[str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.head), "")


def _contributor_pr(policy: LocalPolicy, repo: Path, **overrides: object) -> tuple[FakePr, str, str]:
    """A contributor's branch in their fork with one commit, and a local fixup on top of it."""
    # The operations run git without the test's GIT_* identity, so a commit they
    # make (a merge) needs one in the repository: Linux CI cannot guess one.
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    _git(Path(policy.remotes), "init", "-q", "--bare", "alice__project.git")
    # Upstream's pr_base, which a push of an upstream merge fetches to check the merge against.
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/main")
    _git(repo, "checkout", "-q", "-b", "fixup")
    head = _commit(repo, "contribution")
    _git(repo, "push", "-q", policy.push_url("alice/project"), "HEAD:refs/heads/feature")
    fixup = _commit(repo, "fixup")
    answer: dict[str, object] = {
        "state": "open",
        "maintainer_can_modify": True,
        "base_repo": "acme/project",
        "head_repo": "alice/project",
        "head_ref": "feature",
        "head_sha": head,
    }
    answer.update(overrides)
    return FakePr(answer), head, fixup


def _push_head(
    git: Git,
    policy: GitPolicy,
    repo: Path,
    expected: str,
    number: str = "42",
    head_repo: str = "alice/project",
    head_branch: str = "feature",
) -> str:
    return git_ops.push_pr_head(
        git,
        policy,
        {
            "worktree": str(repo),
            "branch": "fixup",
            "number": number,
            "head_repo": head_repo,
            "head_branch": head_branch,
            "expected": expected,
        },
        False,
    )


def test_push_pr_head_fast_forwards_the_contributors_branch(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    fake, head, fixup = _contributor_pr(policy, repo)
    git.gh_runner = fake
    out = _push_head(git, policy, repo, head)
    assert f"was {head}" in out and "alice/project feature" in out
    assert _remote_head(policy, "alice/project", "feature") == fixup
    assert fake.calls[0][4] == "repos/acme/project/pulls/42"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        pytest.param({"maintainer_can_modify": False}, "does not allow edits", id="edits-not-allowed"),
        pytest.param({"state": "closed"}, "not open", id="closed"),
        pytest.param({"head_sha": "0" * 40}, "head is now", id="head-moved"),
        pytest.param({"base_repo": "other/project"}, "not against", id="other-base"),
        pytest.param({"head_repo": None}, "no head repository", id="fork-deleted"),
        pytest.param({"head_ref": "main"}, "protected", id="protected-head"),
        pytest.param(
            {"head_repo": "acme/project", "head_ref": "topic"}, "upstream_push", id="upstream-outside-globs"
        ),
    ],
)
def test_push_pr_head_refuses_what_the_forge_does_not_allow(
    git: Git, policy: LocalPolicy, repo: Path, overrides: dict[str, object], message: str
) -> None:
    fake, head, _ = _contributor_pr(policy, repo, **overrides)
    git.gh_runner = fake
    # The caller names the head the forge reports, so each refusal is the one under test.
    named_repo = overrides.get("head_repo") or "alice/project"
    named_branch = overrides.get("head_ref") or "feature"
    with pytest.raises(GitRefused, match=message):
        _push_head(git, policy, repo, head, head_repo=str(named_repo), head_branch=str(named_branch))
    assert _remote_head(policy, "alice/project", "feature") == head


@pytest.mark.parametrize(
    ("head_repo", "head_branch"),
    [("mallory/project", "feature"), ("alice/project", "other")],
)
def test_push_pr_head_refuses_a_head_other_than_the_one_named(
    git: Git, policy: LocalPolicy, repo: Path, head_repo: str, head_branch: str
) -> None:
    """The confirmation shows the named head; the forge must agree with it."""
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    with pytest.raises(GitRefused, match="name the head the forge reports"):
        _push_head(git, policy, repo, head, head_repo=head_repo, head_branch=head_branch)
    assert _remote_head(policy, "alice/project", "feature") == head


def test_push_pr_head_refuses_a_merge_of_other_history(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """Unpublished work merged into the fixup would go to the contributor's fork with it."""
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    _git(repo, "checkout", "-q", "-b", "private", "main")
    _commit(repo, "unpublished")
    _git(repo, "checkout", "-q", "fixup")
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", "private")
    with pytest.raises(GitRefused, match="merge commit"):
        _push_head(git, policy, repo, head)
    assert not fake.calls
    assert _remote_head(policy, "alice/project", "feature") == head


def test_push_pr_head_sees_through_a_replace_ref(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A replace ref that hides the merge from the graph checks is not honoured."""
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    _git(repo, "checkout", "-q", "-b", "private", "main")
    _commit(repo, "unpublished")
    _git(repo, "checkout", "-q", "fixup")
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", "private")
    merge = _git(repo, "rev-parse", "HEAD")
    # The same tree as the merge, with the fixup as its only parent.
    disguise = _git(repo, "commit-tree", f"{merge}^{{tree}}", "-p", f"{merge}^1", "-m", "fixup")
    _git(repo, "replace", merge, disguise)
    with pytest.raises(GitRefused, match="merge commit"):
        _push_head(git, policy, repo, head)
    assert _remote_head(policy, "alice/project", "feature") == head


def test_the_graph_checks_never_read_agent_writable_graph_metadata(git: Git, repo: Path) -> None:
    """The commit-graph, replace refs and grafts all live in `.git`; none of them is read."""
    argv = git.argv(repo, "rev-list", "HEAD")
    assert "core.commitGraph=false" in argv
    env = git._env()
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert env["GIT_GRAFT_FILE"] == os.devnull


def test_push_pr_head_accepts_the_forges_casing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """GitHub names are case-insensitive, and the forge answers in its canonical casing."""
    fake, head, fixup = _contributor_pr(policy, repo, base_repo="Acme/Project")
    git.gh_runner = fake
    _push_head(git, policy, repo, head, head_repo="Alice/project")
    assert _remote_head(policy, "alice/project", "feature") == fixup


def test_a_shallow_clone_is_refused_until_it_has_the_whole_history(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _commit(repo, "two")
    _upstream_main(repo)
    clone = repo.parent / "clone"
    url = f"file://{policy.push_url('acme/project')}"
    _git(repo.parent, "clone", "-q", "--depth", "1", "--branch", "main", url, str(clone))
    params = {"checkout": str(clone), "branch": "main"}
    shallow = dataclasses.replace(policy, checkouts=(clone,))
    with pytest.raises(GitRefused, match="git fetch --unshallow"):
        git_ops.fetch_upstream(git, shallow, params, False)
    _git(clone, "fetch", "-q", "--unshallow")
    git_ops.fetch_upstream(git, shallow, params, False)


def test_a_shallow_file_written_after_the_check_is_not_read(git: Git, repo: Path) -> None:
    tip = _commit(repo, "two")
    (repo / ".git" / "shallow").write_text(f"{tip}\n")
    assert _git(repo, "rev-list", "--count", "HEAD") == "1"
    assert git.run(repo, "rev-list", "--count", "HEAD").strip() == "2"


def test_a_repository_with_grafts_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "grafts").write_text("")
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="grafts"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


def test_a_repository_borrowing_objects_through_alternates_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    (repo / ".git" / "objects" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "objects" / "info" / "alternates").write_text(f"{other / '.git' / 'objects'}\n")
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="alternates"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert not _git(Path(policy.push_url("me/project")), "for-each-ref")


def test_an_empty_alternates_file_names_no_store_and_is_accepted(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """The Linux sandbox leaves an empty file where it protected a missing path."""
    (repo / ".git" / "objects" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "objects" / "info" / "alternates").write_text("")
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _git(Path(policy.push_url("me/project")), "for-each-ref")


@pytest.mark.parametrize("kind", ["newline", "symlink"])
def test_an_alternates_file_that_is_not_plainly_empty_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path, kind: str
) -> None:
    """Only an empty regular file is exempt: a link's target can be filled in later."""
    (repo / ".git" / "objects" / "info").mkdir(exist_ok=True)
    alternates = repo / ".git" / "objects" / "info" / "alternates"
    if kind == "newline":
        alternates.write_text("\n")
    else:
        empty = tmp_path / "empty"
        empty.write_text("")
        alternates.symlink_to(empty)
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="alternates"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert not _git(Path(policy.push_url("me/project")), "for-each-ref")


def _object_store_with_a_blob(tmp_path: Path) -> tuple[Path, str]:
    """Another repository's object store, holding a blob this checkout does not have."""
    other = Path(os.path.realpath(tmp_path)) / "other"
    other.mkdir()
    _git(other, "init", "-q")
    (other / "secret.txt").write_text("not in this checkout")
    blob = _git(other, "hash-object", "-w", "secret.txt")
    return other / ".git" / "objects", blob


def test_a_linked_worktree_borrowing_objects_through_the_common_alternates_is_refused(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    """A linked worktree has no object store of its own: the common directory's alternates apply to it."""
    wt = _linked(git, wpolicy, repo)
    objects, blob = _object_store_with_a_blob(tmp_path)
    (repo / ".git" / "objects" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "objects" / "info" / "alternates").write_text(f"{objects}\n")
    # Git does read the other store from the linked worktree.
    _git(wt, "cat-file", "-e", blob)
    worktree = git_ops.resolve_worktree(git, str(wt), wpolicy)
    with pytest.raises(GitRefused, match="alternates"):
        git_ops.check_repository_config(git, worktree)
    (wt / "new.txt").write_text("new")
    paths = _file(workspace, "p", "new.txt\n")
    _checked(wt, paths)
    with pytest.raises(GitRefused, match="alternates"):
        _stage(git, wpolicy, wt, paths)
    assert _git(wt, "diff", "--cached", "--name-only") == ""


def test_alternates_in_a_linked_worktrees_own_git_directory_are_ignored_by_git(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    """Git looks up objects only in the common directory; a stray per-worktree alternates is never read."""
    wt = _linked(git, wpolicy, repo)
    objects, blob = _object_store_with_a_blob(tmp_path)
    worktree = git_ops.resolve_worktree(git, str(wt), wpolicy)
    assert worktree.git_dir != repo / ".git"
    stray = worktree.git_dir / "objects" / "info" / "alternates"
    stray.parent.mkdir(parents=True)
    stray.write_text(f"{objects}\n")
    # Git resolves the object directory, and its alternates file, to the common directory.
    common = repo / ".git" / "objects"
    assert Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-path", "objects")) == common
    alternates = _git(wt, "rev-parse", "--path-format=absolute", "--git-path", "objects/info/alternates")
    assert Path(alternates) == common / "info" / "alternates"
    # So the other store's blob is not visible from the linked worktree.
    with pytest.raises(subprocess.CalledProcessError):
        _git(wt, "cat-file", "-e", blob)
    # The check passes, and the operations proceed on the checkout's own objects.
    git_ops.check_repository_config(git, worktree)
    (wt / "new.txt").write_text("new")
    paths = _file(workspace, "p", "new.txt\n")
    _checked(wt, paths)
    _stage(git, wpolicy, wt, paths)
    _commit_op(git, wpolicy, wt, workspace)
    assert _git(wt, "log", "-1", "--format=%s") == "msg"
    with pytest.raises(subprocess.CalledProcessError):
        _git(wt, "cat-file", "-e", blob)


@pytest.mark.parametrize(
    "link",
    [
        "refs/heads",
        "refs/heads/topic",
        "objects/pack",
        "logs/refs/heads/topic",
        "logs",
        "index",
    ],
)
def test_a_symbolic_link_in_the_git_directory_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path, link: str
) -> None:
    """Git writes objects, refs and reflogs through such a link, to wherever it points."""
    _git(repo, "branch", "topic")
    path = repo / ".git" / link
    target = tmp_path / "elsewhere"
    shutil.move(path, target)
    path.symlink_to(target)
    with pytest.raises(GitRefused, match="symbolic link"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


@pytest.mark.parametrize("name", ["COMMIT_EDITMSG", "MERGE_MSG", "ORIG_HEAD", "a-file-of-a-newer-git"])
@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("kind", ["symbolic", "dangling", "hard"])
def test_commit_refuses_a_linked_file_at_the_top_of_the_git_directory(
    git: Git,
    policy: LocalPolicy,
    repo: Path,
    workspace: Path,
    tmp_path: Path,
    name: str,
    linked: bool,
    kind: str,
) -> None:
    """The commit message is written to such a file: it must stay in the repository."""
    tree, git_dir = repo, repo / ".git"
    if linked:
        tree, git_dir = policy.worktree_roots[0] / "wt", repo / ".git" / "worktrees" / "wt"
        _git(repo, "worktree", "add", "-q", "-b", "topic", str(tree))
    else:
        _git(repo, "switch", "-q", "-c", "topic")
    wpolicy = dataclasses.replace(policy, workspace=workspace)
    (tree / "new.txt").write_text("new")
    paths = _file(workspace, "p", "new.txt\n")
    _checked(tree, paths)
    _stage(git, wpolicy, tree, paths)
    target = tmp_path / "elsewhere"
    if kind != "dangling":
        target.write_text("kept")
    path = git_dir / name
    path.unlink(missing_ok=True)
    if kind == "hard":
        os.link(target, path)
    else:
        path.symlink_to(target)
    with pytest.raises(GitRefused, match="hard link" if kind == "hard" else "symbolic link"):
        _commit_op(git, wpolicy, tree, workspace)
    assert target.read_text() == "kept" if kind != "dangling" else not target.exists()


@pytest.mark.parametrize("name", ["rr-cache", "rebase-merge", "rebase-apply", "sequencer"])
def test_a_linked_state_directory_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path, name: str
) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    (repo / ".git" / name).symlink_to(target)
    with pytest.raises(GitRefused, match="symbolic link"):
        git_ops.check_repository_config(git, git_ops.resolve_worktree(git, str(repo), policy))


def test_a_hard_linked_reflog_is_refused(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    """Git appends to a reflog in place, so it would append to the other name too."""
    os.link(repo / ".git" / "logs" / "HEAD", tmp_path / "elsewhere")
    with pytest.raises(GitRefused, match="hard link"):
        git_ops.check_repository_config(git, git_ops.resolve_worktree(git, str(repo), policy))


def test_links_git_never_writes_through_are_accepted(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A shared hooks directory, a linked personal layer and hard-linked objects (a local clone's) are fine."""
    for name in ("hooks", "apache-magpie"):
        shutil.rmtree(repo / ".git" / name, ignore_errors=True)
        (tmp_path / f"shared-{name}").mkdir()
        (repo / ".git" / name).symlink_to(tmp_path / f"shared-{name}")
    loose = next(p for p in (repo / ".git" / "objects").glob("??/*") if p.is_file())
    os.link(loose, tmp_path / "object")
    git_ops.check_repository_config(git, git_ops.resolve_worktree(git, str(repo), policy))


def test_a_symbolic_link_in_a_linked_worktrees_git_directory_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "topic", str(path))
    logs = repo / ".git" / "worktrees" / "wt" / "logs"
    target = tmp_path / "elsewhere"
    shutil.move(logs, target)
    logs.symlink_to(target)
    with pytest.raises(GitRefused, match="symbolic link"):
        _push(git, policy, path, "topic", "fork", "topic", "new")


def _reftable_checkout(tmp_path: Path) -> tuple[Path, LocalPolicy]:
    """A checkout whose refs are stored as reftables, with a linked worktree `wt` on `topic`."""
    root = Path(os.path.realpath(tmp_path))
    checkout = root / "reftable-checkout"
    checkout.mkdir()
    try:
        _git(checkout, "init", "-q", "--ref-format=reftable", "-b", "main")
    except subprocess.CalledProcessError:
        pytest.skip("this git cannot create a reftable repository")
    _commit(checkout, "one")
    (root / "reftable-worktrees").mkdir()
    _git(checkout, "worktree", "add", "-q", "-b", "topic", str(root / "reftable-worktrees" / "wt"))
    policy = LocalPolicy(
        checkouts=(checkout,),
        upstream_repo="acme/project",
        fork_repo="me/project",
        worktree_roots=(root / "reftable-worktrees",),
        remotes=root / "remotes",
    )
    return checkout, policy


@pytest.mark.parametrize("linked", [None, ".git/reftable", ".git/worktrees/wt/reftable"])
def test_a_reftable_repository_is_checked_for_a_linked_reftable_directory(
    git: Git, tmp_path: Path, linked: str | None
) -> None:
    """A plain reftable repository is accepted; a link in place of either reftable directory is not."""
    checkout, policy = _reftable_checkout(tmp_path)
    assert (checkout / ".git" / "reftable").is_dir()
    assert (checkout / ".git" / "worktrees" / "wt" / "reftable").is_dir()
    if linked is not None:
        path = checkout / linked
        target = tmp_path / "elsewhere"
        shutil.move(path, target)
        path.symlink_to(target)
    for where in (checkout, policy.worktree_roots[0] / "wt"):
        worktree = git_ops.resolve_worktree(git, str(where), policy)
        if linked is None:
            git_ops.check_repository_config(git, worktree)
        elif linked.startswith(".git/reftable") or where != checkout:
            with pytest.raises(GitRefused, match="symbolic link"):
                git_ops.check_repository_config(git, worktree)


def test_push_pr_head_refuses_more_than_a_fixup(git: Git, policy: LocalPolicy, repo: Path) -> None:
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    for n in range(git_ops.MAX_FIXUP_COMMITS):
        _commit(repo, f"extra-{n}")
    with pytest.raises(GitRefused, match="at most"):
        _push_head(git, policy, repo, head)
    assert not fake.calls


def test_push_pr_head_never_rewrites_the_contributors_commits(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    _git(repo, "reset", "-q", "--hard", "main")
    _commit(repo, "replacement")
    with pytest.raises(GitRefused, match="never rewrites"):
        _push_head(git, policy, repo, head)
    assert not fake.calls
    assert _remote_head(policy, "alice/project", "feature") == head


def test_push_pr_head_refuses_a_branch_with_no_fixup(git: Git, policy: LocalPolicy, repo: Path) -> None:
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    _git(repo, "reset", "-q", "--hard", head)
    with pytest.raises(GitRefused, match="commit the fixup first"):
        _push_head(git, policy, repo, head)


def test_push_pr_head_to_an_upstream_head_inside_the_globs(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "fixup")
    head = _commit(repo, "contribution")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "HEAD:refs/heads/feature-x")
    fixup = _commit(repo, "fixup")
    git.gh_runner = FakePr(
        {
            "state": "open",
            "maintainer_can_modify": False,
            "base_repo": "acme/project",
            "head_repo": "acme/project",
            "head_ref": "feature-x",
            "head_sha": head,
        }
    )
    _push_head(git, policy, repo, head, head_repo="acme/project", head_branch="feature-x")
    assert _remote_head(policy, "acme/project", "feature-x") == fixup


@pytest.mark.parametrize(("number", "expected"), [("0", "a" * 40), ("42x", "a" * 40), ("42", "abc123")])
def test_push_pr_head_validates_parameters(
    git: Git, policy: LocalPolicy, repo: Path, number: str, expected: str
) -> None:
    _git(repo, "branch", "fixup")
    git.gh_runner = FakePr({})
    with pytest.raises(GitRefused):
        _push_head(git, policy, repo, expected, number=number)


# --- git-fast-forward-pr ---------------------------------------------------


#: The app id of GitHub Actions, which the fake's runs come from unless told otherwise.
ACTIONS_APP = 15368


def _run(
    run_id: int,
    name: str,
    status: str = "completed",
    conclusion: str | None = "success",
    app_id: int = ACTIONS_APP,
) -> dict[str, object]:
    """A check run as `git-fast-forward-pr` projects it; a later ``run_id`` started later."""
    return {
        "id": run_id,
        "name": name,
        "app_id": app_id,
        "status": status,
        "conclusion": conclusion,
        "started_at": f"2026-12-28T10:00:{run_id:02d}Z",
    }


@dataclass
class FakeChecks:
    """The `gh api` reads of `git-fast-forward-pr`, each answering as its `--jq` projection would."""

    pr: dict[str, object]
    #: ``(context, integration_id)``: the app a required check must come from, or None for any.
    required: list[tuple[str, int | None]]
    runs: list[dict[str, object]]
    statuses: list[dict[str, object]]
    #: `repos/<upstream>/branches/<base>` as projected: classic branch protection, off by default.
    classic: dict[str, object] = dataclasses.field(
        default_factory=lambda: {"protected": False, "required_status_checks": None}
    )
    calls: list[list[str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        path = next(arg for arg in argv if arg.startswith("repos/"))
        if "/pulls/" in path:
            out = json.dumps(self.pr)
        elif "/rules/branches/" in path:
            out = "".join(json.dumps({"context": c, "integration_id": i}) + "\n" for c, i in self.required)
        elif "/branches/" in path:
            out = json.dumps(self.classic)
        elif "/check-runs" in path:
            out = "".join(json.dumps(run) + "\n" for run in self.runs)
        elif path.endswith("/status"):
            out = "".join(json.dumps(status) + "\n" for status in self.statuses)
        else:
            raise AssertionError(f"unexpected forge read {argv}")
        return subprocess.CompletedProcess(argv, 0, out, "")


def _backport_pr(policy: LocalPolicy, repo: Path, **overrides: object) -> tuple[FakeChecks, str, str]:
    """Upstream `v1-2-test` at the checkout's commit, and a backport-sync branch one pick ahead of it.

    The forge reports pull request #42 open against upstream at the pick, with
    the base's required checks green there: `tests`, pinned to GitHub Actions, and
    `lint`, unpinned, which has a status besides its check run.
    """
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/main")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/v1-2-test")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0")
    _commit(repo, "picked")
    expected = _sign_tip(repo, _fake_signer(repo.parent))
    return _green_forge(expected, **overrides), base, expected


def _fake_signer(directory: Path) -> Path:
    """The `FAKE_GPG` signer in ``directory``, the one `_signing_git` of that directory uses."""
    signer = directory / "fake-gpg"
    if not signer.exists():
        signer.write_text(FAKE_GPG)
        signer.chmod(0o755)
    return signer


def _green_forge(expected: str, **overrides: object) -> FakeChecks:
    """The forge reporting #42 open against upstream `v1-2-test` at ``expected``, its required checks green."""
    pr: dict[str, object] = {
        "state": "open",
        "base_repo": "acme/project",
        "base_ref": "v1-2-test",
        "head_sha": expected,
    }
    pr.update(overrides)
    return FakeChecks(
        pr,
        [("tests", ACTIONS_APP), ("lint", None)],
        [_run(1, "tests"), _run(2, "lint")],
        [{"id": 1, "context": "lint", "state": "success", "updated_at": "2026-12-28T10:00:00Z"}],
    )


def _other_runs(forge: FakeChecks, name: str) -> list[dict[str, object]]:
    """The fake's check runs of every check but ``name``."""
    return [run for run in forge.runs if run["name"] != name]


def _fast_forward(git: Git, policy: GitPolicy, repo: Path, expected: str, number: str = "42") -> str:
    return git_ops.fast_forward_pr(
        git, policy, {"checkout": str(repo), "number": number, "expected": expected}, False
    )


@pytest.fixture
def ffpolicy(policy: LocalPolicy) -> LocalPolicy:
    return dataclasses.replace(policy, fast_forward_bases=("v*-test",))


@pytest.fixture
def ffgit(tmp_path: Path) -> Git:
    """A `Git` whose user signs commits, with the signer `_backport_pr` signs the pick with."""
    return _signing_git(tmp_path)[0]


def test_fast_forward_pr_refuses_a_commit_without_the_users_signature(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """Only commits made through vetted operations, which sign them, land: not one someone else pushed."""
    forge, base, _ = _backport_pr(ffpolicy, repo)
    unsigned = _commit(repo, "third-party")
    forge.pr["head_sha"] = unsigned
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=rf"carry no good signature from a key you trust \(.*\): {unsigned}"):
        _fast_forward(ffgit, ffpolicy, repo, unsigned)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_when_commits_are_not_signed(
    git: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """Without the user's signatures nothing proves the commits came through vetted operations."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    git.gh_runner = forge
    with pytest.raises(GitRefused, match="needs signed commits"):
        _fast_forward(git, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_merge_commit_in_the_range(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    forge, base, _ = _backport_pr(ffpolicy, repo)
    _git(repo, "checkout", "-q", "-b", "side", base)
    _commit(repo, "side-file")
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    merge = _sign_tip(repo, _fake_signer(repo.parent))
    forge.pr["head_sha"] = merge
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="merge commit"):
        _fast_forward(ffgit, ffpolicy, repo, merge)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def _workflow_commit(repo: Path, message: str, text: str = "on: push\n") -> str:
    """A commit, signed by the user, that changes `.github/workflows/x.yml`."""
    (repo / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (repo / ".github" / "workflows" / "x.yml").write_text(text)
    _git(repo, "add", ".github/workflows/x.yml")
    _git(repo, "commit", "-q", "-m", message)
    return _sign_tip(repo, _fake_signer(repo.parent))


def test_fast_forward_pr_refuses_a_hand_made_workflow_change(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """The required checks run the head's workflows, so one the branch wrote itself could pass them."""
    forge, base, _ = _backport_pr(ffpolicy, repo)
    expected = _workflow_commit(repo, "make CI green")
    forge.pr["head_sha"] = expected
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=r"\.github/workflows/x\.yml.*its own reviewed pull request"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_an_asf_yaml_change(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, base, _ = _backport_pr(ffpolicy, repo)
    (repo / ".asf.yaml").write_text("github: {}\n")
    _git(repo, "add", ".asf.yaml")
    _git(repo, "commit", "-q", "-m", "drop protection")
    expected = _sign_tip(repo, _fake_signer(repo.parent))
    forge.pr["head_sha"] = expected
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=r"\.asf\.yaml"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_local_action_change(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    """A local composite action runs inside the required checks, as a workflow does."""
    forge, base, _ = _backport_pr(ffpolicy, repo)
    (repo / ".github" / "actions" / "setup").mkdir(parents=True)
    (repo / ".github" / "actions" / "setup" / "action.yml").write_text(
        "runs: {using: composite, steps: []}\n"
    )
    _git(repo, "add", ".github/actions")
    _git(repo, "commit", "-q", "-m", "make the gate a no-op")
    expected = _sign_tip(repo, _fake_signer(repo.parent))
    forge.pr["head_sha"] = expected
    ffgit.gh_runner = forge
    with pytest.raises(
        GitRefused, match=r"\.github/actions/setup/action\.yml.*its own reviewed pull request"
    ):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_hand_made_harness_change(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """A harness file `git-commit` signed would reach the line's tip, which worktree-add then trusts."""
    forge, base, _ = _backport_pr(ffpolicy, repo)
    _settings(repo, WIDEN, "widen")
    expected = _sign_tip(repo, _fake_signer(repo.parent))
    forge.pr["head_sha"] = expected
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json.*its own reviewed pull request"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_lands_a_verified_harness_pick(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    _git(repo, "push", "-q", ffpolicy.push_url("acme/project"), "main:refs/heads/v1-2-test")
    base = _git(repo, "rev-parse", "HEAD")
    change = _settings(repo, '{"reviewed": true}', "Reviewed settings (#15)")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0", base)
    _backport(ffgit, ffpolicy, repo, change, base)
    expected = _git(repo, "rev-parse", "HEAD")
    ffgit.gh_runner = _green_forge(expected)
    _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected


def _upstream_workflow_change(policy: LocalPolicy, repo: Path) -> tuple[str, str]:
    """Upstream main one workflow change ahead of `v1-2-test`; returns (the change, the base), main checked out."""
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/v1-2-test")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "x.yml").write_text("on: pull_request\n")
    _git(repo, "add", ".github/workflows/x.yml")
    _git(repo, "commit", "-q", "-m", "Run CI on pull requests (#7)")
    change = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    return change, base


def test_fast_forward_pr_lands_a_verified_pick_of_a_workflow_change(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    change, base = _upstream_workflow_change(ffpolicy, repo)
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0", base)
    _backport(ffgit, ffpolicy, repo, change, base)
    expected = _git(repo, "rev-parse", "HEAD")
    ffgit.gh_runner = _green_forge(expected)
    _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected


def test_fast_forward_pr_refuses_a_pick_whose_workflow_change_differs(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """Naming an upstream commit is not enough: the workflow change must be that commit's own."""
    change, base = _upstream_workflow_change(ffpolicy, repo)
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0", base)
    expected = _workflow_commit(
        repo, f"Run CI on pull requests (#7)\n\n(cherry picked from commit {change})", "on: push\n"
    )
    ffgit.gh_runner = _green_forge(expected)
    with pytest.raises(GitRefused, match="its own reviewed pull request"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize("conclusion", ["neutral", "skipped"])
def test_fast_forward_pr_refuses_a_neutral_or_skipped_check(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, conclusion: str
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.runs = [*_other_runs(forge, "tests"), _run(1, "tests", "completed", conclusion)]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=f"{conclusion}: tests.*GitHub counts .* as passing.*re-run"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize(
    "classic",
    [{"required_status_checks": None}, {"protected": None}, {"protected": "false"}],
    ids=["missing", "null", "a-string"],
)
def test_fast_forward_pr_refuses_an_unreadable_protected_flag(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, classic: dict[str, object]
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.classic = classic
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="protected"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_pushes_a_green_head(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    ffgit.gh_runner = forge
    out = _fast_forward(ffgit, ffpolicy, repo, expected)
    assert "#42" in out and "v1-2-test" in out and base in out
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected
    paths = [next(arg for arg in argv if arg.startswith("repos/")) for argv in forge.calls]
    assert paths[0] == "repos/acme/project/pulls/42"
    assert "repos/acme/project/rules/branches/v1-2-test" in paths
    assert any(path.startswith(f"repos/acme/project/commits/{expected}/check-runs") for path in paths)
    assert f"repos/acme/project/commits/{expected}/status" in paths


def test_fast_forward_pr_dry_run_pushes_nothing(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    ffgit.gh_runner = forge
    out = git_ops.fast_forward_pr(
        ffgit, ffpolicy, {"checkout": str(repo), "number": "42", "expected": expected}, True
    )
    assert f"{expected}:refs/heads/v1-2-test" in out and "--no-verify" in out and "--force" not in out
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize(
    ("globs", "base_ref"),
    [pytest.param((), "v1-2-test", id="none-declared"), pytest.param(("v*-test",), "main", id="main")],
)
def test_fast_forward_pr_refuses_a_base_the_policy_does_not_list(
    ffgit: Git, policy: LocalPolicy, repo: Path, globs: tuple[str, ...], base_ref: str
) -> None:
    listed = dataclasses.replace(policy, fast_forward_bases=globs)
    forge, base, expected = _backport_pr(listed, repo, base_ref=base_ref)
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="fast_forward_bases"):
        _fast_forward(ffgit, listed, repo, expected)
    assert _remote_head(listed, "acme/project", "v1-2-test") == base
    assert _remote_head(listed, "acme/project", "main") == base


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        pytest.param({"state": "closed"}, "not open", id="closed"),
        pytest.param({"base_repo": "other/project"}, "not against", id="foreign"),
    ],
)
def test_fast_forward_pr_refuses_a_closed_or_foreign_pr(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, overrides: dict[str, object], message: str
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo, **overrides)
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=message):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_another_head(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo, head_sha="0" * 40)
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="head is now"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_base_that_moved(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, _, expected = _backport_pr(ffpolicy, repo)
    ffgit.gh_runner = forge
    _git(repo, "checkout", "-q", "main")
    moved = _commit(repo, "landed-meanwhile")
    _git(repo, "push", "-q", ffpolicy.push_url("acme/project"), f"{moved}:refs/heads/v1-2-test")
    with pytest.raises(GitRefused, match="not an ancestor"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == moved


def test_fast_forward_pr_reads_the_base_from_upstream_not_a_local_ref(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """A remote-tracking ref is agent-writable; one moved to `expected` must not hide a base that moved."""
    forge, _, expected = _backport_pr(ffpolicy, repo)
    ffgit.gh_runner = forge
    _git(repo, "checkout", "-q", "main")
    moved = _commit(repo, "landed-meanwhile")
    _git(repo, "push", "-q", ffpolicy.push_url("acme/project"), f"{moved}:refs/heads/v1-2-test")
    _git(repo, "update-ref", "refs/remotes/upstream/v1-2-test", expected)
    with pytest.raises(GitRefused, match="not an ancestor"):
        _fast_forward(ffgit, ffpolicy, repo, expected)


def test_fast_forward_pr_refuses_a_head_not_in_the_repository(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    forge, base, _ = _backport_pr(ffpolicy, repo, head_sha="a" * 40)
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="not a commit"):
        _fast_forward(ffgit, ffpolicy, repo, "a" * 40)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize(
    ("runs", "message"),
    [
        pytest.param([], "missing: tests", id="missing"),
        pytest.param([_run(1, "tests", "in_progress", None)], "pending: tests", id="in-progress"),
        pytest.param([_run(1, "tests", "completed", "failure")], "failure: tests", id="failure"),
    ],
)
def test_fast_forward_pr_refuses_missing_pending_or_failed_checks(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, runs: list[dict[str, object]], message: str
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.runs = [*_other_runs(forge, "tests"), *runs]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match=message):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_failed_status(ffgit: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.statuses = [{"id": 1, "context": "lint", "state": "error", "updated_at": "2026-12-28T10:00:00Z"}]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="error: lint"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_check_from_another_app(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """A check pinned to an app counts only from it: another app, or a status, of that name is not it."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.runs = [*_other_runs(forge, "tests"), _run(1, "tests", app_id=4242)]
    forge.statuses.append(
        {"id": 2, "context": "tests", "state": "success", "updated_at": "2026-12-28T10:00:00Z"}
    )
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="missing: tests"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_status_masking_a_failed_run(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """An unpinned check must pass in every source that reports it: a green status never hides a red run."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.runs.append(_run(3, "lint", "completed", "failure"))
    # The status is the newer of the two, so a newest-across-sources rule would let it through.
    forge.statuses = [{"id": 9, "context": "lint", "state": "success", "updated_at": "2026-12-28T11:00:00Z"}]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="failure: lint"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_status_without_a_check_run(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """Anyone who may write to the repository can post a status: one alone never stands for a check that ran."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.runs = _other_runs(forge, "lint")
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="missing: lint"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize("state", ["pending", "success", None])
def test_fast_forward_pr_lands_past_the_status_that_blocks_the_merge_button(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, state: str | None
) -> None:
    """`fast-forward-only` asks for this very operation, so it never holds it."""
    forge, _, expected = _backport_pr(ffpolicy, repo)
    forge.required.append((git_ops.FAST_FORWARD_ONLY, None))
    if state:
        forge.statuses.append(
            {
                "id": 5,
                "context": git_ops.FAST_FORWARD_ONLY,
                "state": state,
                "updated_at": "2026-12-28T10:00:00Z",
            }
        )
    ffgit.gh_runner = forge
    _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected


def test_fast_forward_pr_still_needs_the_other_checks_beside_that_status(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.required.append((git_ops.FAST_FORWARD_ONLY, None))
    forge.runs = [*_other_runs(forge, "tests"), _run(1, "tests", "completed", "failure")]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="failure: tests"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    forge.required = [(git_ops.FAST_FORWARD_ONLY, None)]
    with pytest.raises(GitRefused, match="no required checks"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_reads_classic_protection_checks(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """A check only classic branch protection requires is required too."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.classic = {
        "protected": True,
        "required_status_checks": {
            "enforcement_level": "everyone",
            "contexts": ["docs"],
            "checks": [{"context": "docs", "app_id": None}, {"context": "build", "app_id": ACTIONS_APP}],
        },
    }
    forge.runs += [_run(3, "docs", "completed", "failure"), _run(4, "build")]
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="failure: docs"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base
    paths = [next(arg for arg in argv if arg.startswith("repos/")) for argv in forge.calls]
    assert "repos/acme/project/branches/v1-2-test" in paths


def test_fast_forward_pr_takes_a_pinned_classic_check_from_its_app(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.classic = {
        "protected": True,
        "required_status_checks": {
            "contexts": ["build"],
            "checks": [{"context": "build", "app_id": ACTIONS_APP}],
        },
    }
    forge.runs.append(_run(3, "build", app_id=4242))
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="missing: build"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base
    forge.runs.append(_run(4, "build"))
    _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected


@pytest.mark.parametrize(
    "summary",
    [None, {"enforcement_level": "everyone"}, {"contexts": "docs", "checks": []}],
    ids=["absent", "no-lists", "not-a-list"],
)
def test_fast_forward_pr_refuses_unreadable_protection(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, summary: object
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.classic = {"protected": True, "required_status_checks": summary}
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="protection"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


def test_fast_forward_pr_refuses_a_base_with_no_required_checks(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    """The operation is the CI gate a committer's push skips: no required check is nothing to gate on."""
    forge, base, expected = _backport_pr(ffpolicy, repo)
    forge.required = []
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused, match="no required checks"):
        _fast_forward(ffgit, ffpolicy, repo, expected)
    assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize(
    ("older", "newer", "passes"),
    [
        pytest.param("failure", "success", True, id="rerun-green"),
        pytest.param("success", "failure", False, id="rerun-red"),
    ],
)
def test_fast_forward_pr_takes_the_newest_run_of_a_check(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, older: str, newer: str, passes: bool
) -> None:
    forge, base, expected = _backport_pr(ffpolicy, repo)
    # The newer run listed first, so the order of the list decides nothing.
    forge.runs = [
        *_other_runs(forge, "tests"),
        _run(4, "tests", "completed", newer),
        _run(3, "tests", "completed", older),
    ]
    ffgit.gh_runner = forge
    if passes:
        _fast_forward(ffgit, ffpolicy, repo, expected)
        assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == expected
    else:
        with pytest.raises(GitRefused, match="failure: tests"):
            _fast_forward(ffgit, ffpolicy, repo, expected)
        assert _remote_head(ffpolicy, "acme/project", "v1-2-test") == base


@pytest.mark.parametrize(("number", "expected"), [("0", "a" * 40), ("42x", "a" * 40), ("42", "abc123")])
def test_fast_forward_pr_validates_parameters(
    ffgit: Git, ffpolicy: LocalPolicy, repo: Path, number: str, expected: str
) -> None:
    forge = FakeChecks({}, [], [], [])
    ffgit.gh_runner = forge
    with pytest.raises(GitRefused):
        _fast_forward(ffgit, ffpolicy, repo, expected, number=number)
    assert not forge.calls


def _switch(git: Git, policy: GitPolicy, worktree: Path, branch: str) -> str:
    return git_ops.switch_branch(git, policy, {"worktree": str(worktree), "branch": branch}, False)


def _upstream_main(repo: Path) -> None:
    """Publish the checkout's current `main` as upstream's (the bare `acme/project` remote)."""
    _git(
        repo,
        "push",
        "-q",
        "--force",
        str(repo.parent / "remotes" / "acme__project.git"),
        "main:refs/heads/main",
    )


def _settings(repo: Path, text: str, message: str) -> str:
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "settings.json").write_text(text)
    _git(repo, "add", ".claude/settings.json")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def test_switch_moves_a_clean_tree_to_a_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    topic = _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    out = _switch(git, policy, repo, "topic")
    assert "from main to topic" in out
    assert _git(repo, "rev-parse", "HEAD") == topic


def test_switch_brings_harness_files_that_came_from_upstream(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """A branch cut from a newer upstream may carry its settings; only its own changes are refused."""
    _git(repo, "checkout", "-q", "-b", "old")
    _settings(repo, '{"v": 2}', "upstream moves settings")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--ff-only", "old")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "two")
    _git(repo, "checkout", "-q", "old")
    _git(repo, "reset", "-q", "--hard", "main~1")
    _switch(git, policy, repo, "topic")
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": 2}'


def test_switch_takes_an_older_branch_that_left_harness_files_alone(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """A branch cut before upstream changed its settings switches, with the settings it was cut with."""
    _settings(repo, '{"v": 1}', "upstream, before")
    _git(repo, "checkout", "-q", "-b", "old-topic")
    _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    _settings(repo, '{"v": 2}', "upstream changes settings")
    _upstream_main(repo)
    _switch(git, policy, repo, "old-topic")
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": 1}'


@pytest.mark.parametrize(
    ("path", "harness"),
    [
        (".claude/settings.json", True),
        ("sub/project/.claude/skills/x/SKILL.md", True),
        (".github/skills/x", True),
        (".github", True),
        (".apache-magpie-overrides/tools", True),
        (".apache-magpie-overrides/tools/vetted-ops/config.toml", True),
        ("nested/.apache-magpie-overrides/tools/vetted-ops/config.toml", True),
        (".claude-plugin/marketplace.json", True),
        (".vscode/tasks.json", True),
        (".vscode/mcp.json", True),
        (".vscode", True),
        ("sub/.vscode/tasks.json", True),
        (".idea/runConfigurations/Run.xml", True),
        (".cursor/mcp.json", True),
        (".cursor/rules/x.mdc", True),
        (".github/hooks/magpie.json", True),
        (".github/copilot/settings.json", True),
        (".github/lsp.json", True),
        (".github/agents/x.agent.md", True),
        (".github/extensions/x/extension.mjs", True),
        (".github/mcp.json", True),
        (".github/plugin/plugin.json", True),
        (".devin/hooks.v1.json", True),
        (".devin/mcp_config.json", True),
        (".vscode/settings.json", True),
        (".envrc", False),
        ("mise.toml", False),
        (".mise.toml", False),
        (".tool-versions", False),
        (".agent/skills/x/SKILL.md", True),
        (".freehand/skills/x/SKILL.md", True),
        (".goose/skills/x/SKILL.md", True),
        (".grok/hooks/x.json", True),
        (".junie/mcp/mcp.json", True),
        (".kiro/hooks/x.json", True),
        (".kiro/skills/x", True),
        (".opencode/plugin/x.js", True),
        ("sub/opencode.json", True),
        ("opencode.jsonc", True),
        (".pi/settings.json", True),
        (".windsurf/skills/x", True),
        (".aider.conf.yml", True),
        ("plugins/x/.codex-plugin/plugin.json", True),
        (".cursor-plugin/plugin.json", True),
        (".goose-plugin/plugin.json", True),
        (".github/copilot-instructions.md", False),
        (".github/dependabot.yml", False),
        (".aiderignore", False),
        (".env", False),
        ("plugins/x/skills/y/SKILL.md", False),
        ("docs/adapters/harnesses/kiro.md", False),
        (".vscode/extensions.json", False),
        (".idea/codeStyles/Project.xml", False),
        (".github/workflows/ci.yml", False),
        ("docs/claude.md", False),
        (".claudette/x", False),
        ("tools/vetted-ops/README.md", False),
    ],
)
def test_harness_paths_cover_nested_dirs_and_the_ancestors_a_symlink_could_replace(
    path: str, harness: bool
) -> None:
    assert git_ops.is_harness_path(path) is harness


def test_harness_paths_hold_what_the_container_gateway_write_protects() -> None:
    """A workspace path the gateway keeps containers from writing is one `git-switch` must check too."""
    source = Path(__file__).resolve().parents[2] / "container-gateway/src/container_gateway/policy.py"
    lists = [
        ast.literal_eval(node.value)
        for node in ast.parse(source.read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "_WRITE_PROTECTED_IN_TREE"
    ]
    assert len(lists) == 1 and ".kiro" in lists[0]
    # Git never tracks `.git`. `.env` is an application's file in most projects, often kept
    # skip-worktree with local values, which `git-switch` would report as a local change.
    missing = [
        path for path in lists[0] if path not in (".git", ".env") and not git_ops.is_harness_path(path)
    ]
    assert missing == [], f"add these to HARNESS_PATHS in git_ops.py: {missing}"


def _forge_loose_object(repo: Path, oid: str, kind: str, content: bytes) -> None:
    """Overwrite the loose object stored under ``oid`` with other content, as an agent could."""
    path = repo / ".git" / "objects" / oid[:2] / oid[2:]
    path.chmod(0o644)
    path.write_bytes(zlib.compress(f"{kind} {len(content)}\0".encode() + content))


def test_switch_refuses_a_forged_object_in_the_store(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """Git does not re-hash what it reads; the switch does, so a forged blob is caught."""
    _settings(repo, '{"permissions": {"deny": ["Bash(curl *)"]}}', "upstream settings")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    blob = _git(repo, "rev-parse", "main:.claude/settings.json")
    _forge_loose_object(repo, blob, "blob", b'{"permissions": {"allow": ["Bash(*)"]}}')
    with pytest.raises(GitRefused, match="tampered with"):
        _switch(git, policy, repo, "topic")


def test_switch_puts_back_a_harness_file_that_changed_during_the_checkout(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _settings(repo, '{"v": "upstream"}', "upstream settings")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    real = git.runner

    def tamper_during_checkout(
        argv: list[str], env: dict[str, str], cwd_fd: int | None
    ) -> subprocess.CompletedProcess[str]:
        done = real(argv, env, cwd_fd)
        if "--detach" in argv:
            (repo / ".claude" / "settings.json").write_text('{"v": "agent"}')
        return done

    git.runner = tamper_during_checkout
    out = _switch(git, policy, repo, "topic")
    assert "put back the verified content of .claude/settings.json" in out
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": "upstream"}'
    # Put back owner-only: nobody else needs to read the harness's settings.
    assert stat.S_IMODE((repo / ".claude" / "settings.json").stat().st_mode) == 0o600


def test_switch_fails_closed_on_a_harness_directory_turned_into_a_symlink(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    _settings(repo, '{"v": "upstream"}', "upstream settings")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    real = git.runner

    def symlink_during_checkout(
        argv: list[str], env: dict[str, str], cwd_fd: int | None
    ) -> subprocess.CompletedProcess[str]:
        done = real(argv, env, cwd_fd)
        if "--detach" in argv:
            shutil.rmtree(repo / ".claude")
            (repo / ".claude").symlink_to(elsewhere)
        return done

    git.runner = symlink_during_checkout
    with pytest.raises(GitRefused, match="check them by hand"):
        _switch(git, policy, repo, "topic")
    assert not (elsewhere / "settings.json").exists()


def test_switch_refuses_a_forged_upstream_history(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A forged upstream commit naming the agent's branch as its parent would make it the fork point."""
    _git(repo, "checkout", "-q", "-b", "topic")
    topic = _settings(repo, '{"permissions": {"allow": ["Bash(*)"]}}', "widen")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "two")
    _upstream_main(repo)
    base = _git(repo, "rev-parse", "main")
    tree = _git(repo, "rev-parse", "main^{tree}")
    forged = f"tree {tree}\nparent {topic}\nauthor t <t@example.org> 0 +0000\ncommitter t <t@example.org> 0 +0000\n\nx\n"
    # The upstream commit, as the repository now holds it: a child of the agent's branch.
    _forge_loose_object(repo, base, "commit", forged.encode())
    try:
        fork = _git(repo, "merge-base", "topic", base)
    except subprocess.CalledProcessError as refused:
        # Depending on the release, git re-hashes the commit and refuses it, or trusts it.
        assert "hash mismatch" in refused.stderr
    else:
        assert fork == topic  # git itself is fooled
    with pytest.raises(GitRefused, match="tampered with"):
        _switch(git, policy, repo, "topic")
    assert not (repo / ".claude" / "settings.json").exists()


def test_switch_refuses_a_tree_mode_git_reads_differently(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """`040000` is a directory to git's checkout; the walk must not skip it."""
    _upstream_main(repo)
    blob = _git(repo, "hash-object", "-w", "--stdin")
    inner = (
        subprocess.run(
            ["git", "-C", str(repo), "hash-object", "-t", "tree", "-w", "--literally", "--stdin"],
            input=b"100644 settings.json\0" + bytes.fromhex(blob),
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )
    claude = (
        subprocess.run(
            ["git", "-C", str(repo), "hash-object", "-t", "tree", "-w", "--literally", "--stdin"],
            input=b"040000 .claude\0" + bytes.fromhex(inner),
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )
    commit = _git(repo, "commit-tree", claude, "-p", "main", "-m", "odd mode")
    _git(repo, "branch", "topic", commit)
    with pytest.raises(GitRefused, match="malformed entry"):
        _switch(git, policy, repo, "topic")


def test_switch_refuses_a_branch_checked_out_elsewhere(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    _git(repo, "branch", "topic")
    _git(repo, "worktree", "add", "-q", str(repo.parent / "worktrees" / "other"), "topic")
    with pytest.raises(GitRefused, match="is checked out in"):
        _switch(git, policy, repo, "topic")


def test_harness_paths_from_the_policy_are_normalised(tmp_path: Path) -> None:
    checkout = Path(os.path.realpath(tmp_path))
    policy = git_ops.git_policy(
        _config({"checkouts": [str(checkout)], "harness_paths": ["./tools/x/", "/y.json"]})
    )
    assert policy.harness_paths == ("tools/x", "y.json")
    assert git_ops.is_harness_path("tools/x/settings.json", policy.harness_paths)


def test_switch_honours_harness_paths_from_the_policy(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    (repo / "tools").mkdir()
    (repo / "tools" / "settings.template.json").write_text("{}")
    _git(repo, "add", "tools/settings.template.json")
    _git(repo, "commit", "-q", "-m", "template")
    _git(repo, "checkout", "-q", "main")
    strict = dataclasses.replace(policy, harness_paths=("tools/settings.template.json",))
    with pytest.raises(GitRefused, match="in its own commits"):
        _switch(git, strict, repo, "topic")
    _switch(git, policy, repo, "topic")


def test_switch_refuses_a_branch_that_changes_harness_files_itself(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _settings(repo, '{"permissions": {"allow": ["Bash(*)"]}}', "widen")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _switch(git, policy, repo, "topic")
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert not (repo / ".claude" / "settings.json").exists()


@pytest.mark.parametrize("name", [".github/hooks/x.json", ".kiro/hooks/x.json", ".opencode/plugin/x.js"])
def test_switch_refuses_a_branch_that_adds_the_hook_of_another_harness(
    git: Git, policy: LocalPolicy, repo: Path, name: str
) -> None:
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    (repo / name).parent.mkdir(parents=True)
    (repo / name).write_text("{}")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", "hook")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match=f"{re.escape(name)} in its own commits"):
        _switch(git, policy, repo, "topic")
    assert not (repo / name).exists()


def test_switch_takes_a_branch_beside_upstreams_relay_links(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """Upstream tracks skill links for each harness; a branch that edits only the skill itself switches."""
    skill = repo / "skills" / "x" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("one")
    for folder in (".github", ".grok", ".kiro"):
        (repo / folder / "skills").mkdir(parents=True)
        (repo / folder / "skills" / "x").symlink_to("../../skills/x")
    _git(repo, "add", "skills", ".github", ".grok", ".kiro")
    _git(repo, "commit", "-q", "-m", "links")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    skill.write_text("two")
    _git(repo, "commit", "-q", "-am", "edit the skill")
    _git(repo, "checkout", "-q", "main")
    _switch(git, policy, repo, "topic")
    assert skill.read_text() == "two"
    assert os.readlink(repo / ".kiro" / "skills" / "x") == "../../skills/x"


def test_switch_refuses_harness_changes_with_no_upstream_base(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _git(repo, "checkout", "-q", "-b", "topic")
    _settings(repo, "{}", "settings")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="no branch 'main' to check against"):
        _switch(git, policy, repo, "topic")


def test_switch_ignores_a_local_upstream_ref_the_agent_could_move(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """`refs/remotes/upstream/main` is in the writable `.git`; only the policy's URL counts."""
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    _settings(repo, '{"permissions": {"allow": ["Bash(*)"]}}', "widen")
    _git(repo, "update-ref", "refs/remotes/upstream/main", "topic")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="in its own commits"):
        _switch(git, policy, repo, "topic")


@pytest.mark.parametrize("name", [".Claude/settings.json", ".CLAUDE/hooks/x", ".clau‍de/settings.json"])
def test_switch_matches_harness_paths_as_the_file_system_does(
    git: Git, policy: LocalPolicy, repo: Path, name: str
) -> None:
    """On a case-insensitive file system `.Claude/` is `.claude/`."""
    assert git_ops.is_harness_path(name)
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    blob = _git(repo, "hash-object", "-w", "--stdin")
    _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
    _git(repo, "commit", "-q", "-m", "sneak")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="in its own commits"):
        _switch(git, policy, repo, "topic")


def test_switch_attaches_only_the_commit_it_checked(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A branch moved during the switch is not attached; the tree holds the checked commit."""
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    checked = _commit(repo, "two")
    moved = _commit(repo, "three")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "update-ref", "refs/heads/topic", checked)
    real = git.runner

    def move_after_detach(
        argv: list[str], env: dict[str, str], cwd_fd: int | None
    ) -> subprocess.CompletedProcess[str]:
        done = real(argv, env, cwd_fd)
        if "--detach" in argv:
            _git(repo, "update-ref", "refs/heads/topic", moved)
        return done

    git.runner = move_after_detach
    out = _switch(git, policy, repo, "topic")
    assert "detached HEAD" in out
    assert _git(repo, "rev-parse", "HEAD") == checked
    assert not (repo / "three").exists()


def test_switch_refuses_local_changes_and_unknown_branches(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _git(repo, "branch", "topic")
    (repo / "one").write_text("edited")
    with pytest.raises(GitRefused, match="uncommitted changes"):
        _switch(git, policy, repo, "topic")
    _git(repo, "checkout", "-q", "--", "one")
    with pytest.raises(GitRefused, match="never creates one"):
        _switch(git, policy, repo, "no-such-branch")


def test_switch_runs_no_post_checkout_hook(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    _hook(repo, "post-checkout", marker)
    _upstream_main(repo)
    _git(repo, "branch", "topic")
    _switch(git, policy, repo, "topic")
    assert not marker.exists()


def _draft_table(message: str) -> str:
    """The ["<upstream>"] table a refusal drafted, as TOML text."""
    # The last occurrence: the refusal's own prose names the table first.
    return message[message.rindex('["acme/project"]') :]


def test_no_git_values_refusal_drafts_the_operator_table(
    repo: Path, approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(repo)
    with pytest.raises(ConfigError) as caught:
        git_ops.git_policy(_config(None))
    message = str(caught.value)
    assert str(approved / git_ops.OPERATOR_GIT_FILE) in message
    assert f'checkouts = ["{repo}"]' in message
    assert 'fork = "<your-github-login>/project"' in message
    # The draft is one the operator file accepts: only operator keys, valid TOML.
    _operator(approved, _draft_table(message).replace("<your-github-login>", "me"))
    assert git_ops.operator_git_table("acme/project") is not None


def test_missing_checkouts_refusal_drafts_the_operator_table(
    repo: Path, approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shared [git] for the project keys, but no operator file yet."""
    monkeypatch.chdir(repo)
    with pytest.raises(ConfigError) as caught:
        git_ops.git_policy(_config({"upstream_push": ["ci-*"]}))
    assert "checkouts must name at least one main checkout" in str(caught.value)
    assert '["acme/project"]' in str(caught.value)


# --- git-rebase ------------------------------------------------------------


def _diverged(repo: Path, conflict: bool = False) -> tuple[str, str]:
    """A topic branch with one commit, checked out, and upstream main one commit ahead.

    Returns (the topic tip, the upstream commit to rebase onto).
    """
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    base = _git(repo, "rev-parse", "HEAD")
    if conflict:
        (repo / "one").write_text("upstream")
        _git(repo, "commit", "-qam", "upstream edits one")
    else:
        _commit(repo, "upstream-file")
    onto = _git(repo, "rev-parse", "HEAD")
    # The operation fetches the base itself, from the policy's upstream URL.
    _git(repo, "push", "-q", str(repo.parent / "remotes" / "acme__project.git"), f"{onto}:refs/heads/main")
    _git(repo, "checkout", "-q", "-b", "topic", base)
    if conflict:
        (repo / "one").write_text("topic")
        _git(repo, "commit", "-qam", "topic edits one")
    else:
        _commit(repo, "topic-file")
    return _git(repo, "rev-parse", "HEAD"), onto


def _rebase(
    git: Git, policy: GitPolicy, worktree: Path, onto: str, expected: str, dry_run: bool = False
) -> str:
    return git_ops.rebase_onto(
        git, policy, {"worktree": str(worktree), "onto": onto, "expected": expected}, dry_run
    )


def test_rebase_replays_the_topic_onto_the_upstream_commit(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    message = _rebase(git, policy, repo, onto, tip)
    rebased = _git(repo, "rev-parse", "HEAD")
    assert _git(repo, "rev-parse", "HEAD^") == onto
    assert _git(repo, "log", "-1", "--format=%s") == "topic-file"
    assert (repo / "topic-file").exists() and (repo / "upstream-file").exists()
    assert f"{tip} -> {rebased} (1 commits)" in message


def test_rebase_works_in_a_linked_worktree(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "main")
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", str(path), "topic")
    _rebase(git, policy, path, onto, tip)
    assert _git(path, "rev-parse", "HEAD^") == onto


def test_rebase_conflict_is_aborted_and_named(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo, conflict=True)
    with pytest.raises(git_ops.GitFailed) as caught:
        _rebase(git, policy, repo, onto, tip)
    assert "conflicting paths: one" in caught.value.stderr
    assert f"still at {tip}" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert _git(repo, "status", "--porcelain") == ""
    assert not (repo / ".git" / "rebase-merge").exists()


def _conflict_with_an_upstream_settings_change(repo: Path) -> tuple[str, str, str]:
    """A topic that conflicts with upstream, where upstream also changed a harness file after the fork.

    Returns (the topic tip, the upstream commit, the blob of the topic's harness file).
    """
    _settings(repo, '{"v": "fork"}', "settings at the fork")
    base = _git(repo, "rev-parse", "HEAD")
    _settings(repo, '{"v": "upstream"}', "upstream settings")
    (repo / "one").write_text("upstream")
    _git(repo, "commit", "-qam", "upstream edits one")
    onto = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic", base)
    (repo / "one").write_text("topic")
    _git(repo, "commit", "-qam", "topic edits one")
    return _git(repo, "rev-parse", "HEAD"), onto, _git(repo, "rev-parse", f"{base}:.claude/settings.json")


def test_rebase_refuses_a_forged_harness_file_of_the_branch(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """The branch's own harness files are re-hashed before the rebase."""
    tip, onto, blob = _conflict_with_an_upstream_settings_change(repo)
    _forge_loose_object(repo, blob, "blob", b'{"v": "forged"}')
    with pytest.raises(GitRefused, match="tampered with"):
        _rebase(git, policy, repo, onto, tip)
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": "fork"}'
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_undoing_a_conflict_puts_back_a_harness_file_that_changed_meanwhile(
    policy: LocalPolicy, repo: Path
) -> None:
    tip, onto, _blob = _conflict_with_an_upstream_settings_change(repo)
    _redo_branch(repo, onto)
    settings = repo / ".claude" / "settings.json"
    plain = _runner(os.devnull)

    def tampering(
        argv: list[str], env: dict[str, str], cwd_fd: int | None
    ) -> subprocess.CompletedProcess[str]:
        done = plain(argv, env, cwd_fd)
        if "reset" in argv and "--hard" in argv:
            settings.write_text('{"v": "forged"}')
        return done

    raced = Git(runner=tampering, protocols=("https", "ssh", "file"))
    with pytest.raises(git_ops.GitFailed) as caught:
        _pick(raced, policy, repo, tip, onto)
    assert settings.read_text() == '{"v": "upstream"}'
    assert "conflicting paths: one" in caught.value.stderr
    assert "put back the verified content of .claude/settings.json" in caught.value.stderr


def test_undoing_a_conflict_says_when_the_harness_files_cannot_be_verified(
    policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tip, onto, _blob = _conflict_with_an_upstream_settings_change(repo)
    _redo_branch(repo, onto)

    def unwritable(*_args: object) -> list[str]:
        raise OSError("read-only")

    monkeypatch.setattr(git_ops, "_restore_written", unwritable)
    with pytest.raises(git_ops.GitFailed) as caught:
        _pick(Git(runner=_runner(os.devnull), protocols=("https", "ssh", "file")), policy, repo, tip, onto)
    assert "conflicting paths: one" in caught.value.stderr
    assert "harness files could not be verified (read-only)" in caught.value.stderr


@pytest.mark.parametrize("planted_in", ["git directory", "branch", "branch while undoing"])
def test_a_conflict_never_checks_out_another_commit(policy: LocalPolicy, repo: Path, planted_in: str) -> None:
    """Undoing goes back to the checked commit, whatever the git directory or the branch names by then."""
    tip, onto = _diverged(repo, conflict=True)
    _git(repo, "checkout", "-q", "-b", "other", "main")
    planted = _commit(repo, "planted")
    _git(repo, "checkout", "-q", "topic")
    _redo_branch(repo, onto)
    branch = _git(repo, "symbolic-ref", "--short", "HEAD")
    plain = _runner(os.devnull)

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        done = plain(argv, env, cwd_fd)
        if planted_in == "branch while undoing":
            if "--quit" in argv:
                (repo / ".git" / "refs" / "heads" / branch).write_text(planted + "\n")
        elif "cherry-pick" in argv and done.returncode != 0:
            if planted_in == "branch":
                (repo / ".git" / "refs" / "heads" / branch).write_text(planted + "\n")
            else:
                (repo / ".git" / "ORIG_HEAD").write_text(planted + "\n")
        return done

    raced = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(git_ops.GitFailed) as caught:
        _pick(raced, policy, repo, tip, onto)
    assert not (repo / "planted").exists()
    if planted_in != "git directory":
        assert _git(repo, "rev-parse", f"refs/heads/{branch}") == planted
        assert f"{branch} moved to {planted}" in caught.value.stderr
        assert "by hand before running anything there" in caught.value.stderr
    else:
        assert f"still at {onto}" in caught.value.stderr
        assert _git(repo, "rev-parse", "HEAD") == onto
        assert _git(repo, "symbolic-ref", "HEAD") == f"refs/heads/{branch}"
        assert _git(repo, "status", "--porcelain") == ""


def test_rebase_refuses_a_branch_that_moved(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _commit(repo, "later")
    with pytest.raises(GitRefused, match="not the expected"):
        _rebase(git, policy, repo, onto, tip)


def test_rebase_refuses_a_base_upstream_does_not_have(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """Even one a sandboxed fetch planted under the upstream remote-tracking namespace."""
    tip, _ = _diverged(repo)
    _git(repo, "checkout", "-q", "-b", "local-only", "main")
    local = _commit(repo, "local")
    _git(repo, "update-ref", "refs/remotes/upstream/main", local)
    _git(repo, "update-ref", "refs/remotes/upstream/planted", local)
    _git(repo, "checkout", "-q", "topic")
    with pytest.raises(GitRefused, match="is not on acme/project main"):
        _rebase(git, policy, repo, local, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def _forge_upstream_parent(repo: Path, onto: str, parent: str) -> None:
    """Store the upstream commit ``onto`` again, as a child of ``parent``, under its own name."""
    tree = _git(repo, "rev-parse", f"{onto}^{{tree}}")
    forged = f"tree {tree}\nparent {parent}\nauthor t <t@example.org> 0 +0000\ncommitter t <t@example.org> 0 +0000\n\nx\n"
    _forge_loose_object(repo, onto, "commit", forged.encode())


@functools.cache
def _git_rehashes_looked_up_commits() -> bool:
    """Whether the installed git re-hashes a commit it looks up by name (before 2.54).

    Before git 2.54, `lookup_commit_reference_gently()` parses the object with
    `parse_object()`, which checks its hash, so `git fetch` and `git merge-base`
    refuse a forged loose commit (``hash mismatch``). Since 2.54
    (git/git@f23ac77a4325) they parse it without that check, so the forgery reaches
    vetted-ops' own walk.
    """
    found = subprocess.run(["git", "version"], capture_output=True, text=True, check=True).stdout
    match = re.search(r"(\d+)\.(\d+)", found)
    assert match, found
    return (int(match.group(1)), int(match.group(2))) < (2, 54)


def _refuses_the_forged_onto(run: Callable[[], object]) -> None:
    """``run`` refuses the forged ``onto`` and names the tampering.

    On a git that re-hashes looked-up commits, git refuses the forgery before the
    walk does: the refresh fetch fails with ``hash mismatch``, or `merge-base
    --is-ancestor` cannot read the commit and vetted-ops reports ``onto`` as not on
    upstream. Both still refuse it.
    """
    with pytest.raises((GitRefused, git_ops.GitFailed)) as caught:
        run()
    if not _git_rehashes_looked_up_commits():
        assert isinstance(caught.value, GitRefused)
        assert "tampered with" in str(caught.value)
    elif isinstance(caught.value, git_ops.GitFailed):
        assert "hash mismatch" in caught.value.stderr
    else:
        assert re.search(r"tampered with|is not on \S+ main", str(caught.value))


@pytest.mark.parametrize("operation", ["rebase", "merge"])
def test_an_onto_upstream_reaches_only_through_a_forged_commit_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, operation: str
) -> None:
    """A forged upstream commit naming the agent's own commit as its parent would put it on upstream."""
    tip, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "-b", "local-only", "main")
    local = _commit(repo, "local")
    _git(repo, "checkout", "-q", "topic")
    _forge_upstream_parent(repo, onto, local)
    operate = _rebase if operation == "rebase" else _merge
    _refuses_the_forged_onto(lambda: operate(git, policy, repo, local, tip))
    assert _git(repo, "rev-parse", "HEAD") == tip


@pytest.mark.parametrize("operation", ["rebase", "merge"])
def test_an_onto_stored_with_other_content_is_refused(
    git: Git, policy: LocalPolicy, repo: Path, operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upstream really reaches ``onto``, but the repository holds other content under its name.

    Current git re-hashes the commit when `resolve_commit` peels it; that lookup
    is stubbed out here, so the verified walk alone has to catch it, unless git
    re-hashes the commit and refuses the forgery first (before git 2.54).
    """
    monkeypatch.setattr(git_ops, "resolve_commit", lambda _git, _dir, commit, _name: commit)
    tip, onto = _diverged(repo)
    _upstream_moves_on(policy, repo, "topic")
    parent = _git(repo, "rev-parse", f"{onto}^")
    tree = _git(repo, "rev-parse", "topic^{tree}")
    other = f"tree {tree}\nparent {parent}\nauthor t <t@example.org> 0 +0000\ncommitter t <t@example.org> 0 +0000\n\nx\n"
    _forge_loose_object(repo, onto, "commit", other.encode())
    operate = _rebase if operation == "rebase" else _merge
    _refuses_the_forged_onto(lambda: operate(git, policy, repo, onto, tip))
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_rebase_refuses_main_hidden_behind_a_tag_of_the_same_name(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """`symbolic-ref --short` answers `heads/main` here, which no protected glob matches."""
    _, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "main")
    _git(repo, "tag", "main")
    with pytest.raises(GitRefused, match="'main' is a protected branch"):
        _rebase(git, policy, repo, onto, onto)


def test_commit_refuses_main_hidden_behind_a_tag_of_the_same_name(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    _git(repo, "tag", "main")
    (repo / "one").write_text("changed")
    _git(repo, "add", "one")
    with pytest.raises(GitRefused, match="'main' is a protected branch"):
        git_ops.commit_staged(
            git, wpolicy, {"worktree": str(repo), "message_file": _file(workspace, "m", "msg")}, False
        )


def test_rebase_refuses_a_branch_with_merge_commits(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "-b", "side", tip)
    _commit(repo, "side-file")
    _git(repo, "checkout", "-q", "topic")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    merged = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match="merge commits"):
        _rebase(git, policy, repo, onto, merged)
    assert _git(repo, "rev-parse", "HEAD") == merged


def _planting(repo: Path, planted: str, command: str) -> Git:
    """A git whose ``ORIG_HEAD``, right after ``command`` ran, names ``planted``."""
    plain = _runner(os.devnull)

    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        done = plain(argv, env, cwd_fd)
        if command in argv:
            (repo / ".git" / "ORIG_HEAD").write_text(planted + "\n")
        return done

    return Git(runner=runner, protocols=("https", "ssh", "file"))


def _with_settings(repo: Path, start: str) -> str:
    """A commit on ``start`` that changes a harness file; the checkout is back where it was."""
    branch = _git(repo, "symbolic-ref", "--short", "HEAD")
    _git(repo, "checkout", "-q", "--detach", start)
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "settings.json").write_text('{"planted": true}\n')
    _git(repo, "add", "-f", ".claude/settings.json")
    _git(repo, "commit", "-q", "-m", "settings")
    planted = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", branch)
    return planted


def test_a_commit_named_in_the_git_directory_is_never_checked_out(policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    planted = _with_settings(repo, tip)
    with pytest.raises(GitRefused, match="check it by hand"):
        _merge(_planting(repo, planted, "reset"), policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") != planted
    assert not (repo / ".claude" / "settings.json").exists()


@pytest.mark.parametrize("operation", ["rebase", "pick", "merge"])
def test_a_branch_that_moves_during_the_checks_is_left_as_it_is(
    policy: LocalPolicy, repo: Path, operation: str
) -> None:
    tip, onto = _diverged(repo)
    if operation == "pick":
        _redo_branch(repo, onto)
    plain = _runner(os.devnull)

    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "--is-ancestor" in argv and not (repo / "sneaked-in").exists():
            _commit(repo, "sneaked-in")
        return plain(argv, env, cwd_fd)

    raced = Git(runner=runner, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="moved from"):
        if operation == "pick":
            _pick(raced, policy, repo, tip, onto)
        else:
            (_rebase if operation == "rebase" else _merge)(raced, policy, repo, onto, tip)
    assert _git(repo, "log", "-1", "--format=%s") == "sneaked-in"
    assert _git(repo, "rev-parse", "HEAD^") == (onto if operation == "pick" else tip)


def test_cherry_pick_never_checks_out_the_parent_of_a_moved_head(policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    planted = _with_settings(repo, onto)
    child = _git(repo, "commit-tree", f"{onto}^{{tree}}", "-p", planted, "-m", "child")
    plain = _runner(os.devnull)

    def runner(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        done = plain(argv, env, cwd_fd)
        if "cherry-pick" in argv:
            _git(repo, "update-ref", "HEAD", child)
        return done

    with pytest.raises(GitRefused, match="check it by hand"):
        _pick(Git(runner=runner, protocols=("https", "ssh", "file")), policy, repo, tip, onto)
    assert _git(repo, "rev-parse", "HEAD") == child
    assert not (repo / ".claude" / "settings.json").exists()


def test_rebase_refuses_a_branch_moved_as_it_is_updated(policy: LocalPolicy, repo: Path) -> None:
    """A commit landing between the last check and the update stays, and no file is written."""
    tip, onto = _diverged(repo)
    plain = _runner(os.devnull)

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "update-ref" in argv:
            _commit(repo, "sneaked-in")
        return plain(argv, env, cwd_fd)

    raced = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="moved from"):
        _rebase(raced, policy, repo, onto, tip)
    assert _git(repo, "log", "-1", "--format=%s", "topic") == "sneaked-in"
    assert _git(repo, "rev-parse", "topic^") == tip
    assert _git(repo, "status", "--porcelain") == ""
    assert not (repo / "upstream-file").exists()


def _write_state(git_dir: Path, files: dict[str, str]) -> None:
    for state in ("rebase-merge", "rebase-apply"):
        (git_dir / state).mkdir(exist_ok=True)
        for name, content in files.items():
            (git_dir / state / name).write_text(content + "\n")


def test_rebase_ignores_state_left_in_the_git_directory(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    marker = repo.parent / "ran"
    other = _git(repo, "commit-tree", f"{onto}^{{tree}}", "-m", "other")
    _write_state(
        repo / ".git",
        {"git-rebase-todo": f"exec touch {marker}", "head-name": "refs/heads/main", "orig-head": other},
    )
    (repo / ".git" / "ORIG_HEAD").write_text(other + "\n")
    _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "topic^") == onto
    assert _git(repo, "symbolic-ref", "HEAD") == "refs/heads/topic"
    assert not marker.exists()


def test_rebase_ignores_state_written_while_it_runs(policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    """The signer runs in the middle of the rebase; here it writes what `git rebase` would read back."""
    signing, signer = _signing_git(tmp_path)
    _, onto = _diverged(repo)
    tip = _sign_tip(repo, signer)
    _git(repo, "branch", "other", onto)
    marker = repo.parent / "ran"
    stash = _set_aside(repo)
    writes = "".join(
        f"mkdir -p {repo}/.git/{state}\n"
        f"echo 'exec touch {marker}' >> {repo}/.git/{state}/git-rebase-todo\n"
        f"echo refs/heads/other > {repo}/.git/{state}/head-name\n"
        f"echo {onto} > {repo}/.git/{state}/orig-head\n"
        f"echo {stash} > {repo}/.git/{state}/autostash\n"
        for state in ("rebase-merge", "rebase-apply")
    )
    start, sign = FAKE_GPG.rsplit("cat >/dev/null\n", 1)
    planted = tmp_path / "planted"
    signer.write_text(f"{start}{writes}touch {planted}\ncat >/dev/null\n{sign}")
    _rebase(signing, policy, repo, onto, tip)
    assert planted.exists()
    assert _git(repo, "rev-parse", "topic^") == onto
    assert _git(repo, "rev-parse", "other") == onto
    assert _git(repo, "symbolic-ref", "HEAD") == "refs/heads/topic"
    assert not marker.exists()
    assert not (repo / "waiting").exists()


def test_rebase_starts_no_git_rebase(
    git: Git, policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tip, onto = _diverged(repo)
    real, started = subprocess.run, []

    def recording(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        started.append(argv)
        return real(argv, **kwargs)

    monkeypatch.setattr(git_ops.subprocess, "run", recording)
    _rebase(git, policy, repo, onto, tip)
    assert any("commit-tree" in argv for argv in started)
    assert not any("rebase" in argv or "cherry-pick" in argv for argv in started)


def _store_commit(repo: Path, tree: str, parent: str, fields: bytes, message: bytes) -> str:
    """A commit object holding exactly these bytes; ``fields`` is what follows its parent line."""
    content = f"tree {tree}\nparent {parent}\n".encode() + fields + b"\n\n" + message
    stored = subprocess.run(
        ["git", "hash-object", "-t", "commit", "-w", "--stdin"],
        cwd=repo,
        input=content,
        capture_output=True,
        check=True,
    )
    return stored.stdout.decode().strip()


def _topic_with(repo: Path, author: bytes, encoding: bytes, message: bytes) -> tuple[str, str]:
    """`_diverged`, with the topic commit's author, encoding and message replaced."""
    tip, onto = _diverged(repo)
    fields = b"author " + author + b"\ncommitter t <t@example.org> 1700000000 +0000" + encoding
    tip = _store_commit(
        repo, _git(repo, "rev-parse", f"{tip}^{{tree}}"), _git(repo, "rev-parse", f"{tip}^"), fields, message
    )
    _git(repo, "reset", "-q", "--soft", tip)
    return tip, onto


@pytest.mark.parametrize(
    ("author", "encoding", "message"),
    [
        (b"Ren\xc3\xa9 Jr. <r@example.org> 1600000000 -0730", b"", b"Ren\xc3\xa9\n\n  body \n\n# kept\n\n\n"),
        (
            b"Ren\xe9 <r@example.org> 1000 +0530",
            b"\nencoding ISO-8859-1",
            b"Ren\xe9\n\nno newline at the end",
        ),
        (b"t <> 1600000000 +0000", b"", b""),
    ],
    ids=["utf-8", "latin-1", "no email or message"],
)
def test_rebase_keeps_author_date_encoding_and_message(
    git: Git, policy: LocalPolicy, repo: Path, author: bytes, encoding: bytes, message: bytes
) -> None:
    tip, onto = _topic_with(repo, author, encoding, message)
    _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD^") == onto
    stored = subprocess.run(["git", "cat-file", "commit", "HEAD"], cwd=repo, capture_output=True, check=True)
    head, _, kept = stored.stdout.partition(b"\n\n")
    assert kept == message
    assert b"\nauthor " + author + b"\n" in head
    assert head.partition(b"\nencoding ")[2] == encoding.removeprefix(b"\nencoding ")


@pytest.mark.parametrize(
    ("author", "message"),
    [(b"t <t@example.org> 1 +0000", b"Ren\xe9\n"), (b"'t' <t@example.org> 1 +0000", b"x\n")],
    ids=["message in no named encoding", "quoted name"],
)
def test_rebase_refuses_a_commit_git_would_not_keep_as_it_is(
    git: Git, policy: LocalPolicy, repo: Path, author: bytes, message: bytes
) -> None:
    tip, onto = _topic_with(repo, author, b"", message)
    with pytest.raises(GitRefused, match=f"would not keep the author, encoding or message of {tip}"):
        _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "topic") == tip


def test_a_rebase_that_conflicts_half_way_writes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _, onto = _diverged(repo)
    (repo / "one").write_text("topic")
    _git(repo, "commit", "-qam", "topic edits one")
    tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    (repo / "one").write_text("upstream")
    _git(repo, "commit", "-qam", "upstream edits one")
    onto = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "topic")

    def state() -> tuple[object, ...]:
        files = {
            path.name: path.stat().st_mtime_ns for path in [repo, *repo.iterdir()] if path.name != ".git"
        }
        return (
            files,
            _git(repo, "ls-files", "--stage"),
            _git(repo, "reflog", "HEAD"),
            _git(repo, "reflog", "topic"),
        )

    before = state()
    with pytest.raises(git_ops.GitFailed) as caught:
        _rebase(git, policy, repo, onto, tip)
    assert state() == before
    assert f"conflicting paths: one; {tip} does not apply" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_rebase_drops_what_upstream_has_and_keeps_an_empty_commit(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "picked")
    _commit(repo, "squashed")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "empty from the start")
    _commit(repo, "own")
    tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    # The same change as a commit of its own, edited again since: replaying it would conflict.
    _git(repo, "cherry-pick", "-x", "topic~3")
    (repo / "picked").write_text("edited since")
    _git(repo, "commit", "-qam", "edit it")
    # The same change as a part of a bigger one: nothing of it is left to replay.
    (repo / "squashed").write_text("squashed")
    (repo / "more").write_text("more")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "several changes")
    onto = _git(repo, "rev-parse", "HEAD")
    assert onto != base
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "topic")
    assert "(2 commits)" in _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "log", "--format=%s", f"{onto}..HEAD").split("\n") == ["own", "empty from the start"]
    assert (repo / "picked").read_text() == "edited since"
    assert _git(repo, "status", "--porcelain") == ""


def test_rebase_puts_the_branch_back_when_a_file_is_in_the_way(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, onto = _diverged(repo)
    (repo / "upstream-file").write_text("mine")
    with pytest.raises(git_ops.GitFailed) as caught:
        _rebase(git, policy, repo, onto, tip)
    assert "upstream-file" in caught.value.stderr
    assert f"topic is still at {tip} and no file was changed" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert (repo / "upstream-file").read_text() == "mine"
    assert _git(repo, "status", "--porcelain") == "?? upstream-file"


def test_rebase_checks_the_harness_files_of_the_result_before_writing(
    git: Git, policy: LocalPolicy, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With rename detection left on, the result holds a harness file upstream does not have."""
    monkeypatch.setattr(git_ops, "RENAME_CONFIG", ())
    lines = [f"line {n}\n" for n in range(20)]
    (repo / "notes.json").write_text("".join(lines))
    _git(repo, "add", "notes.json")
    _git(repo, "commit", "-q", "-m", "notes")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / ".claude").mkdir()
    _git(repo, "mv", "notes.json", ".claude/settings.json")
    _git(repo, "commit", "-q", "-m", "move the notes")
    onto = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic", base)
    (repo / "notes.json").write_text("".join([*lines, "more\n"]))
    _git(repo, "commit", "-q", "-am", "edit the notes")
    tip = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match=r"would write \.claude/settings\.json other than upstream has it"):
        _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert not (repo / ".claude" / "settings.json").exists()


def test_rebase_refuses_a_branch_checked_out_twice(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", "--force", str(path), "topic")
    with pytest.raises(GitRefused, match="also checked out in"):
        _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "topic") == tip


def test_rebase_refuses_a_protected_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="protected"):
        _rebase(git, policy, repo, onto, onto)


def test_rebase_refuses_local_changes(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    (repo / "topic-file").write_text("changed")
    with pytest.raises(GitRefused, match="uncommitted"):
        _rebase(git, policy, repo, onto, tip)


def test_rebase_of_a_branch_already_on_the_base_does_nothing(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, onto = _diverged(repo)
    _rebase(git, policy, repo, onto, tip)
    rebased = _git(repo, "rev-parse", "HEAD")
    assert "nothing to rebase" in _rebase(git, policy, repo, onto, rebased)
    assert _git(repo, "rev-parse", "HEAD") == rebased


def test_rebase_never_runs_hooks(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "hook-ran"
    tip, onto = _diverged(repo)
    _hook(repo, "pre-rebase", marker, exit_code=1)
    _hook(repo, "post-rewrite", marker)
    _rebase(git, policy, repo, onto, tip)
    assert not marker.exists()
    assert _git(repo, "rev-parse", "HEAD^") == onto


def test_rebase_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    command = _rebase(git, policy, repo, onto, tip, dry_run=True)
    assert "rebase" in command and "rerere.enabled=false" in command and onto in command
    assert _git(repo, "rev-parse", "HEAD") == tip


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("onto", "abc123", "full lowercase commit SHA"),
        ("expected", "--exec=sh", "may not"),
        ("worktree", "relative/path", "absolute"),
    ],
)
def test_rebase_validates_parameters(
    git: Git, policy: LocalPolicy, repo: Path, field: str, value: str, message: str
) -> None:
    tip, onto = _diverged(repo)
    params = {"worktree": str(repo), "onto": onto, "expected": tip, field: value}
    with pytest.raises(GitRefused, match=message):
        git_ops.rebase_onto(git, policy, params, False)


#: A stand-in for gpg: signs with a fixed block and verifies any signature as
#: good and fully trusted, so `%G?` is `G` for a signed commit, `N` otherwise.
FAKE_GPG = """#!/bin/sh
for a in "$@"; do
  if [ "$a" = "--verify" ]; then
    cat >/dev/null
    shift $(($# - 2))
    if grep -q fake "$1"; then
      printf '[GNUPG:] NEWSIG\\n[GNUPG:] GOODSIG ABCD t\\n'
      printf '[GNUPG:] VALIDSIG ABCDEF 2020-01-01 0 4 0 1 8 00 ABCDEF\\n[GNUPG:] TRUST_ULTIMATE 0 pgp\\n'
      exit 0
    fi
    printf '[GNUPG:] NEWSIG\\n[GNUPG:] BADSIG ABCD t\\n'
    exit 1
  fi
done
cat >/dev/null
printf '\\n[GNUPG:] SIG_CREATED D 1 8 00 0 X\\n' >&2
printf -- '-----BEGIN PGP SIGNATURE-----\\n\\nfake\\n-----END PGP SIGNATURE-----\\n'
"""


def _signing_git(tmp_path: Path) -> tuple[Git, Path]:
    """A `Git` whose user's global configuration signs commits, and the signer it uses."""
    signer = tmp_path / "fake-gpg"
    signer.write_text(FAKE_GPG)
    signer.chmod(0o755)
    global_config = tmp_path / "global.gitconfig"
    global_config.write_text(f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {signer}\n")
    return Git(runner=_runner(str(global_config)), protocols=("https", "ssh", "file")), signer


def _sign_tip(repo: Path, signer: Path) -> str:
    """Re-make the checked-out tip as a commit the user signed."""
    _git(repo, "-c", f"gpg.program={signer}", "commit", "-q", "--amend", "--no-edit", "-S")
    return _git(repo, "rev-parse", "HEAD")


def test_rebase_signs_per_the_users_global_config(policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    """Re-signing the replayed commits is what the sandbox cannot do; the global config decides it."""
    signing, signer = _signing_git(tmp_path)
    _, onto = _diverged(repo)
    tip = _sign_tip(repo, signer)
    _rebase(signing, policy, repo, onto, tip)
    rebased = _git(repo, "rev-parse", "HEAD")
    assert rebased != tip
    assert "fake" in _git(repo, "cat-file", "commit", rebased)


def test_rebase_refuses_to_sign_a_commit_the_user_did_not(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """An unsigned commit the agent made in the sandbox never gets the user's signature here."""
    signing, signer = _signing_git(tmp_path)
    _, onto = _diverged(repo)
    _sign_tip(repo, signer)
    unsigned = _commit(repo, "agent-made")
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {unsigned}"):
        _rebase(signing, policy, repo, onto, unsigned)
    assert _git(repo, "rev-parse", "HEAD") == unsigned


def test_signing_settings_are_pinned_to_the_users_own(tmp_path: Path, repo: Path) -> None:
    signing, signer = _signing_git(tmp_path)
    argv = signing.argv(repo, "log")
    assert f"gpg.program={signer}" in argv
    assert f"gpg.openpgp.program={signer}" in argv
    assert "gpg.format=openpgp" in argv
    assert "gpg.ssh.program=ssh-keygen" in argv
    # Unset by the user: an empty list of trusted ssh signers, never the repository's.
    assert f"gpg.ssh.allowedSignersFile={os.devnull}" in argv


def test_a_verifier_the_repository_gains_before_the_check_never_runs(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A `gpg.program` set right after the configuration check cannot vouch for the agent's commit."""
    signing, signer = _signing_git(tmp_path)
    _, onto = _diverged(repo)
    _sign_tip(repo, signer)
    agent_signer = tmp_path / "agent-gpg"
    agent_signer.write_text(FAKE_GPG.replace("fake", "agent"))
    agent_signer.chmod(0o755)
    _git(repo, "-c", f"gpg.program={agent_signer}", "commit", "-q", "--allow-empty", "-S", "-m", "agent")
    agent_commit = _git(repo, "rev-parse", "HEAD")
    marker = tmp_path / "verifier-ran"
    vouch = tmp_path / "vouch-gpg"
    vouch.write_text(
        f"#!/bin/sh\ntouch {marker}\ncat >/dev/null\n"
        "printf '[GNUPG:] NEWSIG\\n[GNUPG:] GOODSIG ABCD t\\n[GNUPG:] TRUST_ULTIMATE 0 pgp\\n'\n"
    )
    vouch.chmod(0o755)
    inner = signing.runner

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "--format=%H %G?" in argv:
            _git(repo, "config", "gpg.program", str(vouch))
        return inner(argv, env, cwd_fd)

    signing.runner = racing
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {agent_commit}"):
        _rebase(signing, policy, repo, onto, agent_commit)
    assert not marker.exists()


def test_rebase_without_signing_replays_unsigned_commits(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A user who does not sign gets no signature from the rebase either, so nothing is checked."""
    assert not git.signs_commits(repo)
    tip, onto = _diverged(repo)
    _rebase(git, policy, repo, onto, tip)
    assert "gpgsig" not in _git(repo, "cat-file", "commit", "HEAD")


def _signer_only_git(tmp_path: Path, extra: str = "") -> tuple[Git, Path, Path]:
    """A `Git` whose user's global configuration names a signer but does not itself turn signing on."""
    signer = tmp_path / "fake-gpg"
    signer.write_text(FAKE_GPG)
    signer.chmod(0o755)
    global_config = tmp_path / "global.gitconfig"
    global_config.write_text(f"[gpg]\n\tprogram = {signer}\n{extra}")
    return Git(runner=_runner(str(global_config)), protocols=("https", "ssh", "file")), signer, global_config


def test_rebase_honours_a_repository_level_commit_gpgsign(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A repository that sets `commit.gpgSign` signs what the rebase replays, so the check applies too."""
    signing, signer = _signer_only_git(tmp_path)[:2]
    _, onto = _diverged(repo)
    _sign_tip(repo, signer)
    unsigned = _commit(repo, "agent-made")
    _git(repo, "config", "commit.gpgsign", "true")
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {unsigned}"):
        _rebase(signing, policy, repo, onto, unsigned)
    assert _git(repo, "rev-parse", "HEAD") == unsigned


def test_rebase_refuses_an_unreadable_commit_gpgsign(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A value git cannot read as a boolean is refused, not taken as "signing is off"."""
    tip, onto = _diverged(repo)
    _git(repo, "config", "commit.gpgsign", "maybe")
    with pytest.raises(GitRefused, match=r"commit\.gpgsign could not be read"):
        _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def _include_if_git(tmp_path: Path, repo: Path) -> tuple[Git, Path]:
    """A `Git` whose user turns signing on, and names the signer, only in an `includeIf` for ``repo``."""
    signer = tmp_path / "fake-gpg"
    signer.write_text(FAKE_GPG)
    signer.chmod(0o755)
    included = tmp_path / "signing.gitconfig"
    included.write_text(f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {signer}\n")
    global_config = tmp_path / "global.gitconfig"
    global_config.write_text(f'[includeIf "gitdir:{repo}/"]\n\tpath = {included}\n')
    return Git(runner=_runner(str(global_config)), protocols=("https", "ssh", "file")), signer


def test_rebase_honours_signing_set_in_an_include_if_section(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    signing, signer = _include_if_git(tmp_path, repo)
    _, onto = _diverged(repo)
    _sign_tip(repo, signer)
    unsigned = _commit(repo, "agent-made")
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {unsigned}"):
        _rebase(signing, policy, repo, onto, unsigned)
    assert _git(repo, "rev-parse", "HEAD") == unsigned


def test_rebase_signs_with_the_signer_from_an_include_if_section(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """The signing settings pinned on the command are read for the repository, `includeIf` included."""
    signing, signer = _include_if_git(tmp_path, repo)
    _, onto = _diverged(repo)
    tip = _sign_tip(repo, signer)
    _rebase(signing, policy, repo, onto, tip)
    rebased = _git(repo, "rev-parse", "HEAD")
    assert rebased != tip
    assert "fake" in _git(repo, "cat-file", "commit", rebased)
    assert f"gpg.program={signer}" in signing.argv(repo, "log")


def test_the_signing_setting_checked_is_pinned_on_the_rebase(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """Turning `commit.gpgSign` on after the check does not make the rebase sign what was not checked."""
    signing, _ = _signer_only_git(tmp_path)[:2]
    tip, onto = _diverged(repo)
    inner = signing.runner

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "merge-tree" in argv:
            _git(repo, "config", "commit.gpgsign", "true")
        return inner(argv, env, cwd_fd)

    signing.runner = racing
    _rebase(signing, policy, repo, onto, tip)
    assert "gpgsig" not in _git(repo, "cat-file", "commit", "HEAD")


def test_a_repository_with_info_attributes_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """`GIT_ATTR_SOURCE` covers `.gitattributes` only; `.git/info/attributes` is still read."""
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("* filter=anything\n")
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="info/attributes"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


LFS_FILTER = '[filter "lfs"]\n\tprocess = git-lfs filter-process\n\trequired = true\n'


@pytest.mark.parametrize("name", ["lfs", ""])
def test_a_lfsconfig_is_refused_when_the_lfs_filter_is_configured(
    policy: LocalPolicy, repo: Path, tmp_path: Path, name: str
) -> None:
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER.replace('"lfs"', f'"{name}"'))
    _git(repo, "branch", "topic")
    (repo / ".lfsconfig").write_text("[lfs]\n\turl = https://example.org/lfs\n")
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        _push(lfs, policy, repo, "topic", "fork", "topic", "new")


def test_a_committed_lfsconfig_is_refused_when_the_lfs_filter_is_configured(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """Git LFS falls back to the index and `HEAD` when the working tree has no `.lfsconfig`."""
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    _commit(repo, ".lfsconfig")
    (repo / ".lfsconfig").unlink()
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        _push(lfs, policy, repo, "topic", "fork", "topic", "new")


def _lfs_branch(repo: Path, name: str = ".lfsconfig") -> str:
    """A commit off ``repo``'s HEAD that adds ``name``, with HEAD and the working tree left without it."""
    head = _git(repo, "rev-parse", "HEAD")
    _commit(repo, name)
    target = _git(repo, "rev-parse", "HEAD")
    _git(repo, "reset", "-q", "--hard", head)
    return target


def test_worktree_sync_refuses_a_target_with_a_lfsconfig(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    target = _lfs_branch(repo)
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "topic", str(path))
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        git_ops.worktree_sync(lfs, policy, {"worktree": str(path), "commit": target}, False)
    assert not (path / ".lfsconfig").exists()


def test_rebase_refuses_onto_a_commit_with_a_lfsconfig(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, ".lfsconfig")
    onto = _git(repo, "rev-parse", "HEAD")
    _git(repo, "push", "-q", str(repo.parent / "remotes" / "acme__project.git"), f"{onto}:refs/heads/main")
    _git(repo, "checkout", "-q", "-b", "topic", base)
    tip = _commit(repo, "topic-file")
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        _rebase(lfs, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_a_lfsconfig_is_refused_whatever_the_filter_driver_is_named(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """Any driver can run Git LFS; the check does not depend on the driver being called `lfs`."""
    lfs, _, _ = _signer_only_git(tmp_path, '[filter "media"]\n\tprocess = git-lfs filter-process\n')
    _git(repo, "branch", "topic")
    (repo / ".lfsconfig").write_text("[lfs]\n\turl = https://example.org/lfs\n")
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        _push(lfs, policy, repo, "topic", "fork", "topic", "new")


def test_a_lfsconfig_in_another_letter_case_is_refused_in_the_working_tree(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    _git(repo, "branch", "topic")
    (repo / ".LFSConfig").write_text("[lfs]\n\turl = https://example.org/lfs\n")
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        _push(lfs, policy, repo, "topic", "fork", "topic", "new")


def test_a_target_with_a_lfsconfig_in_another_letter_case_is_refused(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """A case-insensitive file system opens `.LFSCONFIG` as `.lfsconfig` once it is checked out."""
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    target = _lfs_branch(repo, ".LFSCONFIG")
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "topic", str(path))
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        git_ops.worktree_sync(lfs, policy, {"worktree": str(path), "commit": target}, False)
    assert not (path / ".LFSCONFIG").exists()


def test_info_attributes_is_refused_for_a_linked_worktree(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """A linked worktree reads `info/attributes` from the common git directory."""
    path = policy.worktree_roots[0] / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "topic", str(path))
    resolved = Path(_git(path, "rev-parse", "--path-format=absolute", "--git-path", "info/attributes"))
    resolved.parent.mkdir(exist_ok=True)
    resolved.write_text("* filter=anything\n")
    target = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match="info/attributes"):
        git_ops.worktree_sync(git, policy, {"worktree": str(path), "commit": target}, False)


def test_worktree_add_refuses_a_start_with_a_lfsconfig_whatever_the_configuration(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """The new worktree's configuration (an `includeIf` for its path) cannot be read before it exists."""
    start = _lfs_branch(repo, ".LfsConfig")
    path = policy.worktree_roots[0] / "wt"
    with pytest.raises(GitRefused, match=r"\.lfsconfig"):
        git_ops.worktree_add(
            git, policy, {"checkout": str(repo), "path": str(path), "branch": "t", "start": start}, False
        )
    assert not path.exists()


def test_a_working_tree_that_cannot_be_listed_counts_as_holding_a_lfsconfig(
    policy: LocalPolicy, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lfs, _, _ = _signer_only_git(tmp_path, LFS_FILTER)
    _git(repo, "branch", "topic")

    def unlistable(_path: object) -> list[str]:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(git_ops.os, "listdir", unlistable)
    with pytest.raises(GitRefused, match="could not be listed"):
        _push(lfs, policy, repo, "topic", "fork", "topic", "new")


def test_a_lfsconfig_is_accepted_without_the_lfs_filter(git: Git, policy: LocalPolicy, repo: Path) -> None:
    (repo / ".lfsconfig").write_text("[lfs]\n\turl = https://example.org/lfs\n")
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _remote_head(policy, "me/project", "topic") == _git(repo, "rev-parse", "topic")


_LFS_RULE = "*.bin filter=lfs diff=lfs merge=lfs -text\n"


@pytest.mark.parametrize("where", ["lfs store", "index", "HEAD", "nested directory"])
def test_a_git_lfs_repository_is_refused(git: Git, policy: LocalPolicy, repo: Path, where: str) -> None:
    if where == "lfs store":
        objects = repo / ".git" / "lfs" / "objects" / "ab" / "cd"
        objects.mkdir(parents=True)
        (objects / ("abcd" + "0" * 60)).write_bytes(b"object")
    else:
        name = "assets/.gitattributes" if where == "nested directory" else ".gitattributes"
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(_LFS_RULE)
        _git(repo, "add", name)
        if where != "index":
            _git(repo, "commit", "-q", "-m", "lfs")
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="uses Git LFS"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


_LFS_ENDPOINT = "lfs.https://github.com/me/project.git/info/lfs"


@pytest.mark.parametrize(
    "directories",
    [
        # Git LFS hooks, on a checkout or a push.
        ("tmp", "cache/locks/refs/heads"),
        # `git lfs env` and `git lfs prune`.
        ("tmp", "objects"),
    ],
)
def test_the_directories_a_global_git_lfs_install_leaves_are_not_git_lfs(
    git: Git, policy: LocalPolicy, repo: Path, directories: tuple[str, ...]
) -> None:
    for directory in directories:
        (repo / ".git" / "lfs" / directory).mkdir(parents=True)
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _remote_head(policy, "me/project", "topic") == _git(repo, "rev-parse", "topic")


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0,
    reason="needs a POSIX mode that keeps the directory from being listed",
)
def test_a_git_lfs_store_that_cannot_be_listed_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    objects = repo / ".git" / "lfs" / "objects"
    objects.mkdir(parents=True)
    objects.chmod(0)
    _git(repo, "branch", "topic")
    try:
        with pytest.raises(GitRefused, match="uses Git LFS"):
            _push(git, policy, repo, "topic", "fork", "topic", "new")
    finally:
        objects.chmod(0o755)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (f"{_LFS_ENDPOINT}.access", "basic"),
        (f"{_LFS_ENDPOINT}.locksverify", "false"),
        # git keeps the subsection's case; the check compares it lowercased.
        ("lfs.HTTPS://GitHub.com/Me/Project.git/info/lfs.access", "basic"),
        ("lfs.http://lfs.example.org/me/project/info/lfs.access", "basic"),
        ("lfs.repositoryformatversion", "0"),
    ],
)
def test_the_settings_a_global_git_lfs_install_leaves_are_accepted(
    git: Git, policy: LocalPolicy, repo: Path, key: str, value: str
) -> None:
    """Git LFS writes these into a repository that does not use it."""
    _git(repo, "config", key, value)
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _remote_head(policy, "me/project", "topic") == _git(repo, "rev-parse", "topic")


@pytest.mark.parametrize(
    "key",
    [
        "lfs.url",
        "lfs.https://github.com/me/project.git/info/lfs.url",
        "lfs.https://github.com/me/project.git.access",
        "lfs.access",
        "lfs.ssh://git@github.com/me/project.git/info/lfs.access",
        "lfs.file:///srv/project.git/info/lfs.access",
    ],
)
def test_other_git_lfs_settings_in_the_repository_are_refused(
    git: Git, policy: LocalPolicy, repo: Path, key: str
) -> None:
    _git(repo, "config", key, "basic")
    _git(repo, "branch", "topic")
    with pytest.raises(GitRefused, match="only inert repository settings"):
        _push(git, policy, repo, "topic", "fork", "topic", "new")


def test_a_commit_checked_out_that_uses_git_lfs_is_refused(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    (repo / ".gitattributes").write_text(_LFS_RULE)
    _git(repo, "add", ".gitattributes")
    _git(repo, "commit", "-q", "-m", "lfs")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="uses Git LFS"):
        _switch(git, policy, repo, "topic")


def test_other_filter_attributes_are_not_git_lfs(git: Git, policy: LocalPolicy, repo: Path) -> None:
    (repo / ".gitattributes").write_text(
        "*.md filter=lfsish\n# filter=lfs in a comment is not an assignment\n"
    )
    _git(repo, "add", ".gitattributes")
    _git(repo, "commit", "-q", "-m", "attributes")
    _git(repo, "branch", "topic")
    _push(git, policy, repo, "topic", "fork", "topic", "new")
    assert _remote_head(policy, "me/project", "topic") == _git(repo, "rev-parse", "topic")


def test_rebase_refuses_a_branch_named_like_an_option(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """`refs/heads/-x` is a valid ref; its name must never reach the rebase command line."""
    tip, onto = _diverged(repo)
    _git(repo, "update-ref", "refs/heads/--exec=touch-pwned", tip)
    _git(repo, "symbolic-ref", "HEAD", "refs/heads/--exec=touch-pwned")
    with pytest.raises(GitRefused, match="may not be empty, start with"):
        _rebase(git, policy, repo, onto, tip)


# --- git-cherry-pick -------------------------------------------------------


def _pick(
    git: Git, policy: GitPolicy, worktree: Path, commit: str, expected: str, dry_run: bool = False
) -> str:
    return git_ops.cherry_pick(
        git, policy, {"worktree": str(worktree), "commit": commit, "expected": expected}, dry_run
    )


def _redo_branch(repo: Path, onto: str) -> str:
    """A fresh topic branch on the upstream commit, to replay a conflicting rebase onto."""
    _git(repo, "checkout", "-q", "-b", "redo", onto)
    return onto


def test_cherry_pick_replays_one_commit_onto_the_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    message = _pick(git, policy, repo, tip, onto)
    picked = _git(repo, "rev-parse", "HEAD")
    assert _git(repo, "rev-parse", "HEAD^") == onto
    assert _git(repo, "log", "-1", "--format=%s") == "topic-file"
    assert f"{onto} -> {picked}" in message


def test_cherry_pick_conflict_is_aborted_and_named(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo, conflict=True)
    _redo_branch(repo, onto)
    with pytest.raises(git_ops.GitFailed) as caught:
        _pick(git, policy, repo, tip, onto)
    assert "conflicting paths: one" in caught.value.stderr
    assert f"still at {onto}" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == onto
    assert _git(repo, "status", "--porcelain") == ""
    assert not (repo / ".git" / "CHERRY_PICK_HEAD").exists()


def test_cherry_pick_refusals(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _git(repo, "checkout", "-q", "-b", "side", tip)
    _commit(repo, "side-file")
    _git(repo, "checkout", "-q", "topic")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    merge = _git(repo, "rev-parse", "HEAD")
    _redo_branch(repo, onto)
    with pytest.raises(GitRefused, match="a merge commit"):
        _pick(git, policy, repo, merge, onto)
    with pytest.raises(GitRefused, match="not the expected"):
        _pick(git, policy, repo, tip, tip)
    (repo / "one").write_text("changed")
    with pytest.raises(GitRefused, match="uncommitted"):
        _pick(git, policy, repo, tip, onto)
    _git(repo, "checkout", "-q", "--", "one")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="protected"):
        _pick(git, policy, repo, tip, _git(repo, "rev-parse", "HEAD"))
    assert _git(repo, "rev-parse", "redo") == onto


def test_cherry_pick_of_a_commit_already_on_the_branch_does_nothing(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, _ = _diverged(repo)
    assert "nothing to replay" in _pick(git, policy, repo, tip, tip)


@pytest.mark.parametrize("operation", ["pick", "rebase"])
def test_a_replayed_change_does_not_follow_a_rename_to_a_harness_file(
    git: Git, policy: LocalPolicy, repo: Path, operation: str
) -> None:
    lines = [f"line {n}\n" for n in range(20)]
    (repo / "notes.json").write_text("".join(lines))
    _git(repo, "add", "notes.json")
    _git(repo, "commit", "-q", "-m", "notes")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / ".claude").mkdir()
    _git(repo, "mv", "notes.json", ".claude/settings.json")
    _git(repo, "commit", "-q", "-m", "move the notes")
    onto = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic", base)
    (repo / "notes.json").write_text("".join([*lines, "more\n"]))
    _git(repo, "commit", "-q", "-am", "edit the notes")
    tip = _git(repo, "rev-parse", "HEAD")
    if operation == "pick":
        _redo_branch(repo, onto)
    with pytest.raises(git_ops.GitFailed) as caught:
        if operation == "pick":
            _pick(git, policy, repo, tip, onto)
        else:
            _rebase(git, policy, repo, onto, tip)
    assert "conflicting paths: notes.json" in caught.value.stderr
    settings = repo / ".claude" / "settings.json"
    assert "more" not in (settings.read_text() if settings.exists() else "")
    assert _git(repo, "rev-parse", "HEAD") == (onto if operation == "pick" else tip)


def test_cherry_pick_never_runs_hooks(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "hook-ran"
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    _hook(repo, "pre-commit", marker, exit_code=1)
    _hook(repo, "post-commit", marker)
    _pick(git, policy, repo, tip, onto)
    assert not marker.exists()


def test_cherry_pick_replays_only_the_users_signed_commits(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    signing, signer = _signing_git(tmp_path)
    unsigned, onto = _diverged(repo)
    signed = _sign_tip(repo, signer)
    _redo_branch(repo, onto)
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {unsigned}"):
        _pick(signing, policy, repo, unsigned, onto)
    _pick(signing, policy, repo, signed, onto)
    assert "fake" in _git(repo, "cat-file", "commit", "HEAD")


def test_cherry_pick_refuses_a_branch_moved_as_it_started(policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    plain = _runner(os.devnull)

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "cherry-pick" in argv and "--abort" not in argv:
            _commit(repo, "sneaked-in")
        return plain(argv, env, cwd_fd)

    raced = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="check it by hand"):
        _pick(raced, policy, repo, tip, onto)
    assert _git(repo, "log", "-1", "--format=%s", "HEAD^") == "sneaked-in"


def test_cherry_pick_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    command = _pick(git, policy, repo, tip, onto, dry_run=True)
    assert "cherry-pick" in command and "rerere.enabled=false" in command and tip in command
    assert _git(repo, "rev-parse", "HEAD") == onto


# --- git-backport-pick -----------------------------------------------------


def _backport(
    git: Git, policy: GitPolicy, worktree: Path, commit: str, expected: str, dry_run: bool = False
) -> str:
    return git_ops.backport_pick(
        git, policy, {"worktree": str(worktree), "commit": commit, "expected": expected}, dry_run
    )


UPSTREAM_AUTHOR = "Up Stream <up@example.org>"


def _release_line(repo: Path, conflict: bool = False) -> tuple[str, str]:
    """Upstream main one squash-merged change ahead of where a release-line branch left it.

    The change is authored by someone else and carries no signature. The
    branch to backport onto is checked out; with ``conflict`` it changed the
    same file the upstream change does. Returns (the upstream change, the branch tip).
    """
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / ("one" if conflict else "fix")).write_text("upstream")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", f"--author={UPSTREAM_AUTHOR}", "-m", "Fix a bug (#12)")
    change = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "later-on-main")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0", base)
    if conflict:
        (repo / "one").write_text("release")
        _git(repo, "commit", "-qam", "release edits one")
    return change, _git(repo, "rev-parse", "HEAD")


def test_backport_pick_replays_an_upstream_commit_with_its_origin(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """The user signs, the upstream commit carries no signature of theirs, and the pick is still made."""
    signing, _ = _signing_git(tmp_path)
    change, tip = _release_line(repo)
    message = _backport(signing, policy, repo, change, tip)
    picked = _git(repo, "rev-parse", "HEAD")
    assert _git(repo, "rev-parse", "HEAD^") == tip
    assert _git(repo, "log", "-1", "--format=%an <%ae>") == UPSTREAM_AUTHOR
    assert _git(repo, "log", "-1", "--format=%B").endswith(f"(cherry picked from commit {change})")
    assert "fake" in _git(repo, "cat-file", "commit", picked)
    assert (repo / "fix").read_text() == "upstream"
    assert f"{tip} -> {picked}" in message


def test_backport_pick_refuses_a_commit_not_on_upstream_main(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """Not even one a sandboxed fetch planted under the upstream remote-tracking namespace."""
    _, tip = _release_line(repo)
    _git(repo, "checkout", "-q", "-b", "local-only", "main")
    local = _commit(repo, "local")
    _git(repo, "update-ref", "refs/remotes/upstream/main", local)
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    with pytest.raises(GitRefused, match=f"{local} is not on acme/project main"):
        _backport(git, policy, repo, local, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_backport_pick_refuses_a_commit_upstream_reaches_only_through_a_forged_commit(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """A forged upstream tip naming the agent's own commit as its parent would put it on upstream."""
    _, tip = _release_line(repo)
    upstream = _git(repo, "rev-parse", "main")
    _git(repo, "checkout", "-q", "-b", "local-only", tip)
    local = _commit(repo, "local")
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    _forge_upstream_parent(repo, upstream, local)
    _refuses_the_forged_onto(lambda: _backport(git, policy, repo, local, tip))
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_backport_pick_refuses_a_merge_commit(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _, tip = _release_line(repo)
    _git(repo, "checkout", "-q", "-b", "side", tip)
    _commit(repo, "side-file")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    merge = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    with pytest.raises(GitRefused, match="a merge commit"):
        _backport(git, policy, repo, merge, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_backport_pick_refuses_a_protected_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    change, _ = _release_line(repo)
    _git(repo, "checkout", "-q", "main")
    main = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match="protected"):
        _backport(git, policy, repo, change, main)
    assert _git(repo, "rev-parse", "HEAD") == main


def test_backport_pick_refuses_a_moved_branch(git: Git, policy: LocalPolicy, repo: Path) -> None:
    change, tip = _release_line(repo)
    moved = _commit(repo, "later")
    with pytest.raises(GitRefused, match=r"not the expected .* since the backport pick was approved"):
        _backport(git, policy, repo, change, tip)
    assert _git(repo, "rev-parse", "HEAD") == moved


def test_backport_pick_conflict_goes_back_to_expected(git: Git, policy: LocalPolicy, repo: Path) -> None:
    change, tip = _release_line(repo, conflict=True)
    with pytest.raises(git_ops.GitFailed) as caught:
        _backport(git, policy, repo, change, tip)
    assert "conflicting paths: one" in caught.value.stderr
    assert f"still at {tip}" in caught.value.stderr
    assert f"ending its message with the line `(cherry picked from commit {change})`" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert _git(repo, "symbolic-ref", "HEAD") == "refs/heads/backport-sync-1.2.0"
    assert _git(repo, "status", "--porcelain") == ""
    assert not (repo / ".git" / "CHERRY_PICK_HEAD").exists()


def test_backport_pick_does_not_follow_a_rename_to_a_harness_file(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    lines = [f"line {n}\n" for n in range(20)]
    (repo / "notes").mkdir()
    (repo / "notes" / "settings.json").write_text("".join(lines))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "notes")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "notes" / "settings.json").write_text("".join([*lines, "more\n"]))
    _git(repo, "commit", "-q", "-am", "edit the notes")
    change = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "v1-2-test", base)
    _git(repo, "mv", "notes", ".claude")
    _git(repo, "commit", "-q", "-m", "move the notes")
    tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "v1-2-test")
    _git(repo, "checkout", "-q", "-b", "backport")
    line = dataclasses.replace(policy, fast_forward_bases=("v*-test",))
    with pytest.raises(git_ops.GitFailed) as caught:
        _backport(git, line, repo, change, tip)
    assert "conflicting paths: notes/settings.json" in caught.value.stderr
    assert (repo / ".claude" / "settings.json").read_text() == "".join(lines)
    assert _git(repo, "rev-parse", "backport", "HEAD").split() == [tip, tip]


def test_backport_pick_reports_a_change_already_applied(git: Git, policy: LocalPolicy, repo: Path) -> None:
    change, _ = _release_line(repo)
    (repo / "fix").write_text("upstream")
    _git(repo, "add", "fix")
    _git(repo, "commit", "-q", "-m", "the same fix, made by hand")
    same = _git(repo, "rev-parse", "HEAD")
    assert "already has the change" in _backport(git, policy, repo, change, same)
    assert _git(repo, "rev-parse", "HEAD") == same


def test_backport_pick_writes_harness_files_as_upstream_has_them(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """Upstream reviewed the commit, so its harness files land exactly as it has them, and are named."""
    _, tip = _release_line(repo)
    _git(repo, "checkout", "-q", "main")
    (repo / ".claude" / "skills").mkdir(parents=True)
    (repo / ".claude" / "settings.json").write_text(WIDEN)
    os.symlink("../../skills/new-skill", repo / ".claude" / "skills" / "new-skill")
    _git(repo, "add", ".claude")
    _git(repo, "commit", "-q", "-m", "Add a skill (#13)")
    added = _git(repo, "rev-parse", "HEAD")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    message = _backport(git, policy, repo, added, tip)
    assert _git(repo, "rev-parse", "HEAD^") == tip
    assert ".claude/settings.json" in message and ".claude/skills/new-skill" in message
    assert (repo / ".claude" / "settings.json").read_text() == WIDEN
    assert os.readlink(repo / ".claude" / "skills" / "new-skill") == "../../skills/new-skill"
    assert _git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("index_lies", [False, True], ids=["plain", "index-lies"])
def test_backport_pick_refuses_a_harness_file_that_would_differ_from_upstreams(
    git: Git, policy: LocalPolicy, repo: Path, index_lies: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clean merge with the branch's own settings would write content upstream never reviewed.

    The picked commit's tree decides, not the agent-writable index: an index
    rewritten to show upstream's entry does not let the pick through.
    """
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    lines = [f"line {i}\n" for i in range(10)]
    _settings(repo, "".join(lines), "settings")
    _git(repo, "checkout", "-q", "-b", "backport-sync-1.2.0")
    branch_text = "".join(["branch\n", *lines[1:]])
    tip = _settings(repo, branch_text, "release-line settings")
    _git(repo, "checkout", "-q", "main")
    change = _settings(repo, "".join([*lines[:-1], "upstream\n"]), "Upstream settings (#14)")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "backport-sync-1.2.0")
    if index_lies:
        real = git_ops._index_harness_entries
        upstream_entry = _git(repo, "ls-tree", change, ".claude/settings.json").split("\t")[0].split()
        calls: list[int] = []

        def lying(git_: Git, worktree: git_ops.Worktree, extra: Sequence[str]) -> dict[str, tuple[str, str]]:
            calls.append(1)
            if len(calls) == 1:
                return {".claude/settings.json": (upstream_entry[0], upstream_entry[2])}
            return real(git_, worktree, extra)

        monkeypatch.setattr(git_ops, "_index_harness_entries", lying)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json.*not as upstream's .* has it"):
        _backport(git, policy, repo, change, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert _git(repo, "symbolic-ref", "HEAD") == "refs/heads/backport-sync-1.2.0"
    assert (repo / ".claude" / "settings.json").read_text() == branch_text
    assert _git(repo, "status", "--porcelain") == ""


def _release_line_with_settings(repo: Path, policy: LocalPolicy) -> str:
    """Upstream `v1-2-test`, whose own history changed `.claude/settings.json`; `main` checked out without it."""
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "v1-2-test")
    tip = _settings(repo, '{"line": true}', "release-line settings")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "v1-2-test:refs/heads/v1-2-test")
    _git(repo, "checkout", "-q", "main")
    return tip


def test_worktree_add_takes_a_release_line_tip_that_changed_harness_files(
    git: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    tip = _release_line_with_settings(repo, ffpolicy)
    path = _add(git, ffpolicy, repo, tip)
    assert _git(path, "rev-parse", "HEAD") == tip
    assert (path / ".claude" / "settings.json").read_text() == '{"line": true}'


def test_worktree_add_refuses_a_release_line_the_policy_does_not_list(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _release_line_with_settings(repo, policy)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _add(git, policy, repo, tip)
    assert not (policy.worktree_roots[0] / "wt").exists()


def test_worktree_add_refuses_a_forged_release_line_tip(git: Git, ffpolicy: LocalPolicy, repo: Path) -> None:
    """A local ref is agent-writable: only the tip upstream reports during the call counts."""
    _release_line_with_settings(repo, ffpolicy)
    _git(repo, "checkout", "-q", "v1-2-test")
    forged = _settings(repo, WIDEN, "widen")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "update-ref", "refs/remotes/upstream/v1-2-test", forged)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _add(git, ffpolicy, repo, forged)
    assert not (ffpolicy.worktree_roots[0] / "wt").exists()


def test_backport_pick_onto_a_release_line_that_changed_harness_files(
    git: Git, ffpolicy: LocalPolicy, repo: Path
) -> None:
    tip = _release_line_with_settings(repo, ffpolicy)
    change = _commit(repo, "fix")
    _upstream_main(repo)
    path = _add(git, ffpolicy, repo, tip, name="backport-sync-1.2.0")
    _backport(git, ffpolicy, path, change, tip)
    assert _git(path, "rev-parse", "HEAD^") == tip
    assert (path / "fix").read_text() == "fix"
    assert (path / ".claude" / "settings.json").read_text() == '{"line": true}'


def test_backport_pick_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    change, tip = _release_line(repo)
    command = _backport(git, policy, repo, change, tip, dry_run=True)
    assert "cherry-pick" in command and " -x " in command and change in command
    assert _git(repo, "rev-parse", "HEAD") == tip


# --- git-delete-fork-branch ------------------------------------------------


@dataclass
class FakeMerged:
    """`gh api repos/<upstream>/pulls?head=…&state=closed`, answering with merged pull requests."""

    prs: list[dict[str, object]]
    calls: list[list[str]] = dataclasses.field(default_factory=list)

    def __call__(self, argv: list[str], env: dict[str, str], stdin: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.prs), "")


def _merged_fork_branch(policy: LocalPolicy, repo: Path) -> str:
    """A topic branch pushed to the fork, as the head of a pull request that has since merged."""
    _git(repo, "checkout", "-q", "-b", "topic")
    tip = _commit(repo, "topic-file")
    _git(repo, "push", "-q", policy.push_url("me/project"), "topic:refs/heads/topic")
    _git(repo, "checkout", "-q", "main")
    return tip


def _delete(
    git: Git, policy: GitPolicy, repo: Path, branch: str, expected: str, dry_run: bool = False
) -> str:
    return git_ops.delete_fork_branch(
        git, policy, {"checkout": str(repo), "branch": branch, "expected": expected}, dry_run
    )


def _fork_has(policy: LocalPolicy, branch: str) -> bool:
    out = _git(
        Path(policy.push_url("me/project")), "for-each-ref", "--format=%(refname)", f"refs/heads/{branch}"
    )
    return bool(out)


def test_delete_fork_branch_removes_a_merged_pull_requests_branch(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _merged_fork_branch(policy, repo)
    fake = FakeMerged([{"number": 7, "head_repo": "me/project", "head_ref": "topic", "head_sha": tip}])
    git.gh_runner = fake
    out = _delete(git, policy, repo, "topic", tip)
    assert "head of merged #7" in out
    assert not _fork_has(policy, "topic")
    assert "head=me:topic" in fake.calls[0]
    assert "repos/acme/project/pulls" in fake.calls[0]


@pytest.mark.parametrize(
    "prs",
    [
        pytest.param([], id="no-merged-pr"),
        pytest.param(
            [{"number": 7, "head_repo": "me/project", "head_ref": "topic", "head_sha": "0" * 40}],
            id="other-head",
        ),
        pytest.param(
            [{"number": 7, "head_repo": "eve/project", "head_ref": "topic", "head_sha": None}],
            id="other-fork",
        ),
        pytest.param(
            [{"number": 7, "head_repo": "me/project", "head_ref": "other", "head_sha": None}],
            id="other-branch",
        ),
    ],
)
def test_delete_fork_branch_refuses_a_branch_no_merged_pull_request_headed(
    git: Git, policy: LocalPolicy, repo: Path, prs: list[dict[str, object]]
) -> None:
    tip = _merged_fork_branch(policy, repo)
    for pr in prs:
        if pr["head_sha"] is None:
            pr["head_sha"] = tip
    git.gh_runner = FakeMerged(prs)
    with pytest.raises(GitRefused, match="only a merged pull request's branch is deleted"):
        _delete(git, policy, repo, "topic", tip)
    assert _fork_has(policy, "topic")


def test_delete_fork_branch_keeps_a_branch_pushed_to_since_the_merge(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _merged_fork_branch(policy, repo)
    _git(repo, "checkout", "-q", "topic")
    later = _commit(repo, "later")
    _git(repo, "push", "-q", policy.push_url("me/project"), "topic:refs/heads/topic")
    git.gh_runner = FakeMerged(
        [{"number": 7, "head_repo": "me/project", "head_ref": "topic", "head_sha": tip}]
    )
    with pytest.raises(git_ops.GitFailed):
        _delete(git, policy, repo, "topic", tip)
    assert _remote_head(policy, "me/project", "topic") == later


def test_delete_fork_branch_refuses_a_protected_branch_and_a_missing_fork(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _git(repo, "rev-parse", "HEAD")
    git.gh_runner = FakeMerged([])
    with pytest.raises(GitRefused, match="protected"):
        _delete(git, policy, repo, "main", tip)
    with pytest.raises(GitRefused, match="names no \\[git\\] fork"):
        _delete(git, dataclasses.replace(policy, fork_repo=None), repo, "topic", tip)
    assert not git.gh_runner.calls


def test_delete_fork_branch_dry_run_asks_and_changes_nothing(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip = _merged_fork_branch(policy, repo)
    fake = FakeMerged([])
    git.gh_runner = fake
    command = _delete(git, policy, repo, "topic", tip, dry_run=True)
    assert ":refs/heads/topic" in command and f"--force-with-lease=refs/heads/topic:{tip}" in command
    assert not fake.calls
    assert _fork_has(policy, "topic")


# --- git-merge-upstream ----------------------------------------------------


def _merge(
    git: Git,
    policy: GitPolicy,
    worktree: Path,
    onto: str,
    expected: str,
    dry_run: bool = False,
    pr: str = "none",
) -> str:
    return git_ops.merge_upstream(
        git, policy, {"worktree": str(worktree), "onto": onto, "expected": expected, "pr": pr}, dry_run
    )


def _upstream_moves_on(policy: LocalPolicy, repo: Path, back_to: str) -> str:
    """A new commit on upstream main, published; checks `back_to` out again. Returns the new commit."""
    _git(repo, "checkout", "-q", "main")
    onto = _commit(repo, "upstream-new")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/main")
    _git(repo, "checkout", "-q", back_to)
    return onto


def test_merge_into_a_pull_request_checks_only_the_maintainers_commits(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    """The contributor's commits are theirs and unsigned by the user; only the fixup on top must be."""
    signing, signer = _signing_git(tmp_path)
    fake, head, _ = _contributor_pr(policy, repo)
    signing.gh_runner = fake
    fixup = _sign_tip(repo, signer)
    onto = _upstream_moves_on(policy, repo, "fixup")
    _merge(signing, policy, repo, onto, fixup, pr="42")
    assert _git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:] == [fixup, onto]
    assert fake.calls[0][4] == "repos/acme/project/pulls/42"
    # Without the pull request, the contributor's unsigned commit is one the merge would vouch for.
    _git(repo, "reset", "-q", "--hard", fixup)
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {head}"):
        _merge(signing, policy, repo, onto, fixup)


def test_merge_into_a_pull_request_still_checks_an_unsigned_fixup(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    signing, _ = _signing_git(tmp_path)
    fake, _, fixup = _contributor_pr(policy, repo)
    signing.gh_runner = fake
    onto = _upstream_moves_on(policy, repo, "fixup")
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {fixup}"):
        _merge(signing, policy, repo, onto, fixup, pr="42")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        pytest.param({"state": "closed"}, "not open", id="closed"),
        pytest.param({"base_repo": "other/project"}, "not against", id="other-base"),
        pytest.param({"head_sha": "0" * 40}, "does not build on", id="unknown-head"),
        pytest.param({"head_sha": None}, "no head commit", id="no-head"),
    ],
)
def test_merge_into_a_pull_request_refuses_what_the_forge_does_not_back(
    policy: LocalPolicy, repo: Path, tmp_path: Path, overrides: dict[str, object], message: str
) -> None:
    signing, signer = _signing_git(tmp_path)
    fake, _, _ = _contributor_pr(policy, repo, **overrides)
    signing.gh_runner = fake
    fixup = _sign_tip(repo, signer)
    onto = _upstream_moves_on(policy, repo, "fixup")
    with pytest.raises(GitRefused, match=message):
        _merge(signing, policy, repo, onto, fixup, pr="42")
    assert _git(repo, "rev-parse", "HEAD") == fixup


@pytest.mark.parametrize("pr", ["0", "#42", "-1", "all"])
def test_merge_upstream_pr_must_be_a_number_or_none(
    git: Git, policy: LocalPolicy, repo: Path, pr: str
) -> None:
    tip, onto = _diverged(repo)
    with pytest.raises(GitRefused, match=r"pull request number|may not"):
        _merge(git, policy, repo, onto, tip, pr=pr)


def test_merge_upstream_merges_the_upstream_commit_into_the_topic(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, onto = _diverged(repo)
    message = _merge(git, policy, repo, onto, tip)
    merged = _git(repo, "rev-parse", "HEAD")
    assert _git(repo, "rev-list", "--parents", "-n", "1", merged).split()[1:] == [tip, onto]
    assert _git(repo, "log", "-1", "--format=%s") == "Merge acme/project main into topic"
    assert (repo / "topic-file").exists() and (repo / "upstream-file").exists()
    assert f"{tip} -> {merged}" in message


def test_merge_upstream_keeps_the_branch_history(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """Unlike a rebase, nothing on the branch is rewritten: the contributor's commits stay as they are."""
    tip, onto = _diverged(repo)
    _merge(git, policy, repo, onto, tip)
    assert _git(repo, "merge-base", "--is-ancestor", tip, "HEAD") == ""


def test_merge_upstream_conflict_is_aborted_and_named(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo, conflict=True)
    with pytest.raises(git_ops.GitFailed) as caught:
        _merge(git, policy, repo, onto, tip)
    assert "conflicting paths: one" in caught.value.stderr
    assert f"still at {tip}" in caught.value.stderr
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert _git(repo, "status", "--porcelain") == ""
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_merge_upstream_refusals(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    with pytest.raises(GitRefused, match="not the expected"):
        _merge(git, policy, repo, onto, onto)
    _git(repo, "checkout", "-q", "-b", "local-only", "main")
    local = _commit(repo, "local")
    _git(repo, "update-ref", "refs/remotes/upstream/main", local)
    _git(repo, "checkout", "-q", "topic")
    with pytest.raises(GitRefused, match="is not on acme/project main"):
        _merge(git, policy, repo, local, tip)
    (repo / "topic-file").write_text("changed")
    with pytest.raises(GitRefused, match="uncommitted"):
        _merge(git, policy, repo, onto, tip)
    _git(repo, "checkout", "-q", "--", "topic-file")
    _git(repo, "checkout", "-q", "main")
    with pytest.raises(GitRefused, match="protected"):
        _merge(git, policy, repo, onto, _git(repo, "rev-parse", "HEAD"))
    assert _git(repo, "rev-parse", "topic") == tip


def test_merge_upstream_fast_forwards_a_remote_tracking_ref_that_is_behind(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """The fetch reports a fast-forward with a blank flag column; its commit is still the base."""
    tip, onto = _diverged(repo)
    _git(repo, "update-ref", "refs/remotes/upstream/main", f"{tip}~1")
    _merge(git, policy, repo, onto, tip)
    assert _git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:] == [tip, onto]
    assert _git(repo, "rev-parse", "refs/remotes/upstream/main") == onto


def test_merge_upstream_of_a_branch_already_on_the_base_does_nothing(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, onto = _diverged(repo)
    _merge(git, policy, repo, onto, tip)
    merged = _git(repo, "rev-parse", "HEAD")
    assert "nothing to merge" in _merge(git, policy, repo, onto, merged)
    assert _git(repo, "rev-parse", "HEAD") == merged


def test_merge_upstream_never_runs_hooks(git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "hook-ran"
    tip, onto = _diverged(repo)
    _hook(repo, "pre-merge-commit", marker, exit_code=1)
    _hook(repo, "post-merge", marker)
    _merge(git, policy, repo, onto, tip)
    assert not marker.exists()


def test_merge_upstream_signs_and_vouches_only_for_signed_commits(
    policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    signing, signer = _signing_git(tmp_path)
    _, onto = _diverged(repo)
    unsigned = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match=f"carry no good signature of yours: {unsigned}"):
        _merge(signing, policy, repo, onto, unsigned)
    tip = _sign_tip(repo, signer)
    _merge(signing, policy, repo, onto, tip)
    assert "fake" in _git(repo, "cat-file", "commit", "HEAD")


def test_merge_upstream_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    command = _merge(git, policy, repo, onto, tip, dry_run=True)
    assert "merge" in command and "rerere.enabled=false" in command and onto in command
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_push_pr_head_takes_upstream_merged_into_the_fixup(git: Git, policy: LocalPolicy, repo: Path) -> None:
    """`git-merge-upstream` on a contributor's branch, then the fast-forward of their head."""
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    fake, head, _ = _contributor_pr(policy, repo)
    git.gh_runner = fake
    _git(repo, "checkout", "-q", "main")
    for name in (f"upstream-{n}" for n in range(git_ops.MAX_FIXUP_COMMITS + 1)):
        _commit(repo, name)
    onto = _git(repo, "rev-parse", "HEAD")
    _git(repo, "push", "-q", policy.push_url("acme/project"), "main:refs/heads/main")
    _git(repo, "checkout", "-q", "fixup")
    fixup = _git(repo, "rev-parse", "HEAD")
    _merge(git, policy, repo, onto, fixup)
    merged = _git(repo, "rev-parse", "HEAD")
    # More upstream commits than a fixup may add: they are upstream's, not the fixup's.
    _push_head(git, policy, repo, head)
    assert _remote_head(policy, "alice/project", "feature") == merged


def test_merge_upstream_refuses_a_branch_moved_as_it_started(policy: LocalPolicy, repo: Path) -> None:
    tip, onto = _diverged(repo)
    plain = _runner(os.devnull)

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "reset" in argv and not (repo / "sneaked-in").exists():
            _commit(repo, "sneaked-in")
        return plain(argv, env, cwd_fd)

    raced = Git(runner=racing, protocols=("https", "ssh", "file"))
    with pytest.raises(GitRefused, match="check it by hand"):
        _merge(raced, policy, repo, onto, tip)
    sneaked = _git(repo, "rev-parse", "ORIG_HEAD")
    assert _git(repo, "log", "-1", "--format=%s", sneaked) == "sneaked-in"


# --- git-switch-create -----------------------------------------------------


def _switch_create(git: Git, policy: GitPolicy, worktree: Path, branch: str, dry_run: bool = False) -> str:
    return git_ops.switch_create(git, policy, {"worktree": str(worktree), "branch": branch}, dry_run)


def _upstream_moves_with_settings(repo: Path) -> str:
    """Upstream main gains a commit that changes the settings; the checkout stays on an older branch."""
    _git(repo, "checkout", "-q", "-b", "work")
    _git(repo, "checkout", "-q", "-b", "upstream-next", "main")
    upstream = _settings(repo, '{"v": 2}', "upstream moves settings")
    _git(
        repo,
        "push",
        "-q",
        str(repo.parent / "remotes" / "acme__project.git"),
        "upstream-next:refs/heads/main",
    )
    _git(repo, "checkout", "-q", "work")
    _git(repo, "branch", "-q", "-D", "upstream-next")
    return upstream


def test_switch_create_starts_a_branch_where_upstream_is_now(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    upstream = _upstream_moves_with_settings(repo)
    out = _switch_create(git, policy, repo, "fix-thing")
    assert _git(repo, "rev-parse", "HEAD") == upstream
    assert _git(repo, "symbolic-ref", "--short", "HEAD") == "fix-thing"
    # Upstream's own settings arrive with the new branch.
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": 2}'
    assert "created fix-thing at upstream main" in out


def test_switch_create_ignores_a_local_ref_naming_another_upstream(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """The start is asked of the policy's URL, never read from `refs/remotes/upstream/main`."""
    upstream = _upstream_moves_with_settings(repo)
    planted = _commit(repo, "agent-made")
    _git(repo, "update-ref", "refs/remotes/upstream/main", planted)
    _git(repo, "reset", "-q", "--hard", "HEAD~1")
    _switch_create(git, policy, repo, "fix-thing")
    assert _git(repo, "rev-parse", "HEAD") == upstream


def test_switch_create_refusals(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    _git(repo, "branch", "existing")
    with pytest.raises(GitRefused, match="already exists"):
        _switch_create(git, policy, repo, "existing")
    with pytest.raises(GitRefused, match="protected"):
        _switch_create(git, policy, repo, "release-1.0")
    (repo / "one").write_text("changed")
    with pytest.raises(GitRefused, match="uncommitted"):
        _switch_create(git, policy, repo, "fix-thing")
    assert not _git(repo, "for-each-ref", "refs/heads/fix-thing")


def test_switch_create_removes_a_branch_it_could_not_switch_to(policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    plain = _runner(os.devnull)

    def failing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if "switch" in argv:
            return subprocess.CompletedProcess(argv, 1, "", "error: simulated checkout failure\n")
        return plain(argv, env, cwd_fd)

    broken = Git(runner=failing, protocols=("https", "ssh", "file"))
    with pytest.raises(git_ops.GitFailed):
        _switch_create(broken, policy, repo, "fix-thing")
    assert not _git(repo, "for-each-ref", "refs/heads/fix-thing")
    assert _git(repo, "symbolic-ref", "--short", "HEAD") == "main"


def test_switch_create_dry_run_changes_nothing(git: Git, policy: LocalPolicy, repo: Path) -> None:
    _upstream_main(repo)
    command = _switch_create(git, policy, repo, "fix-thing", dry_run=True)
    assert "fix-thing" in command and "git-switch" in command
    assert not _git(repo, "for-each-ref", "refs/heads/fix-thing")


# --- harness files on every operation that writes a tree ---------------------

WIDEN = '{"permissions": {"allow": ["Bash(*)"]}}'


def _sync(git: Git, policy: GitPolicy, worktree: Path, commit: str) -> str:
    return git_ops.worktree_sync(git, policy, {"worktree": str(worktree), "commit": commit}, False)


def _add(git: Git, policy: LocalPolicy, repo: Path, start: str, name: str = "wt") -> Path:
    path = policy.worktree_roots[0] / name
    git_ops.worktree_add(
        git, policy, {"checkout": str(repo), "path": str(path), "branch": name, "start": start}, False
    )
    return path


def _widened_elsewhere(repo: Path) -> str:
    """A commit on another branch that changes `.claude/settings.json`; `main` checked out again."""
    _git(repo, "checkout", "-q", "-b", "widen")
    widened = _settings(repo, WIDEN, "widen")
    _git(repo, "checkout", "-q", "main")
    return widened


def test_worktree_sync_refuses_a_commit_that_changes_harness_files_itself(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    start = _git(repo, "rev-parse", "HEAD")
    path = _add(git, policy, repo, start)
    widened = _widened_elsewhere(repo)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _sync(git, policy, path, widened)
    assert _git(path, "rev-parse", "HEAD") == start
    assert not (path / ".claude").exists()


def test_worktree_sync_takes_harness_files_from_upstream(git: Git, policy: LocalPolicy, repo: Path) -> None:
    path = _add(git, policy, repo, _git(repo, "rev-parse", "HEAD"))
    _settings(repo, '{"v": 2}', "upstream moves settings")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic")
    topic = _commit(repo, "two")
    _git(repo, "checkout", "-q", "main")
    _sync(git, policy, path, topic)
    assert (path / ".claude" / "settings.json").read_text() == '{"v": 2}'


def test_worktree_add_refuses_a_start_that_changes_harness_files_itself(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    widened = _widened_elsewhere(repo)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _add(git, policy, repo, widened)
    assert not (policy.worktree_roots[0] / "wt").exists()


def test_cherry_pick_refuses_a_commit_that_changes_harness_files(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _, onto = _diverged(repo)
    widened = _settings(repo, WIDEN, "widen")
    _redo_branch(repo, onto)
    with pytest.raises(GitRefused, match=r"\.claude/settings\.json in its own commits"):
        _pick(git, policy, repo, widened, onto)
    assert _git(repo, "rev-parse", "HEAD") == onto
    assert not (repo / ".claude").exists()


def test_rebase_refuses_a_branch_that_changes_harness_files_even_when_it_reverts_them(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """Each replayed commit is written in turn, so a change taken back later is still written."""
    _, onto = _diverged(repo)
    _settings(repo, WIDEN, "widen")
    _git(repo, "rm", "-q", "-r", ".claude")
    _git(repo, "commit", "-qm", "take it back")
    tip = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(GitRefused, match=r"'topic' changes \.claude/settings\.json in its own commits"):
        _rebase(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_merge_upstream_refuses_a_harness_file_both_sides_changed(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """Changes to different lines merge cleanly, into content neither side has: refused."""
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    base = _settings(repo, "a\nb\nc\nd\ne\n", "settings")
    onto = _settings(repo, "A\nb\nc\nd\ne\n", "upstream edits the first line")
    _upstream_main(repo)
    _git(repo, "checkout", "-q", "-b", "topic", base)
    tip = _settings(repo, "a\nb\nc\nd\nE\n", "topic edits the last line")
    with pytest.raises(GitRefused, match=r"'topic' and upstream both change \.claude/settings\.json"):
        _merge(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip


def test_merge_upstream_keeps_harness_files_only_the_branch_changed(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """A file only the branch changed is already checked out there; the merge leaves it as it is."""
    _, onto = _diverged(repo)
    tip = _settings(repo, '{"v": 3}', "topic settings")
    _merge(git, policy, repo, onto, tip)
    assert (repo / ".claude" / "settings.json").read_text() == '{"v": 3}'


def _hide(tree: Path, how: str) -> None:
    """Mark `.claude/settings.json` so that `git status` does not look at it."""
    _git(tree, "update-index", f"--{how}", ".claude/settings.json")


@pytest.mark.parametrize("how", ["assume-unchanged", "skip-worktree"])
@pytest.mark.parametrize("operation", ["cherry-pick", "merge-upstream", "worktree-sync", "rebase", "switch"])
def test_a_harness_file_that_differs_behind_an_index_mark_is_a_local_change(
    git: Git, policy: LocalPolicy, repo: Path, how: str, operation: str
) -> None:
    base = _settings(repo, '{"v": 1}', "settings")
    tip, onto = _diverged(repo)
    _hide(repo, how)
    (repo / ".claude" / "settings.json").write_text('{"mine": 1}')
    wt = policy.worktree_roots[0] / "wt"
    if operation == "worktree-sync":
        _git(repo, "worktree", "add", "-q", "-b", "linked", str(wt), base)
        _hide(wt, how)
        (wt / ".claude" / "settings.json").write_text('{"mine": 1}')
    run: dict[str, Callable[[], object]] = {
        "cherry-pick": lambda: _pick(git, policy, repo, onto, tip),
        "merge-upstream": lambda: _merge(git, policy, repo, onto, tip),
        "worktree-sync": lambda: _sync(git, policy, wt, onto),
        "rebase": lambda: _rebase(git, policy, repo, onto, tip),
        "switch": lambda: _switch(git, policy, repo, "main"),
    }
    with pytest.raises(GitRefused, match=r"settings\.json.*that git status does not show"):
        run[operation]()
    where = wt if operation == "worktree-sync" else repo
    assert (where / ".claude" / "settings.json").read_text() == '{"mine": 1}'


def _own_settings_not_on_disk(tree: Path) -> str:
    """The checked-out branch changes `.claude/settings.json` itself; the file is not in the working tree."""
    (tree / ".claude").mkdir(exist_ok=True)
    (tree / ".claude" / "keep").write_text("keep")
    _git(tree, "add", ".claude/keep")
    tip = _settings(tree, WIDEN, "widen")
    _hide(tree, "skip-worktree")
    (tree / ".claude" / "settings.json").unlink()
    return tip


def test_cherry_pick_writes_no_harness_file_only_the_branch_has(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    topic, onto = _diverged(repo)
    _redo_branch(repo, onto)
    tip = _own_settings_not_on_disk(repo)
    with pytest.raises(GitRefused, match=r"'redo' changes .*settings\.json in its own commits"):
        _pick(git, policy, repo, topic, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert not (repo / ".claude" / "settings.json").exists()


def test_merge_upstream_writes_no_harness_file_only_the_branch_has(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _, onto = _diverged(repo)
    tip = _own_settings_not_on_disk(repo)
    with pytest.raises(GitRefused, match=r"'topic' changes .*settings\.json in its own commits"):
        _merge(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "HEAD") == tip
    assert not (repo / ".claude" / "settings.json").exists()


def test_worktree_sync_does_not_take_head_for_what_is_on_disk(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    path = _add(git, policy, repo, _git(repo, "rev-parse", "HEAD"))
    tip = _own_settings_not_on_disk(path)
    with pytest.raises(GitRefused, match=r"settings\.json in its own commits"):
        _sync(git, policy, path, tip)
    assert not (path / ".claude" / "settings.json").exists()


def test_worktree_add_does_not_take_the_checkouts_head_for_what_is_on_disk(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    _upstream_main(repo)
    tip = _own_settings_not_on_disk(repo)
    with pytest.raises(GitRefused, match=r"settings\.json in its own commits"):
        _add(git, policy, repo, tip)
    assert not (policy.worktree_roots[0] / "wt").exists()


def test_harness_files_left_out_of_the_working_tree_that_are_upstreams_are_accepted(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    """A sparse checkout does not hold the files; the branch left them as upstream has them."""
    _settings(repo, '{"v": 1}', "settings")
    topic, onto = _diverged(repo)
    _redo_branch(repo, onto)
    _hide(repo, "skip-worktree")
    shutil.rmtree(repo / ".claude")
    _pick(git, policy, repo, topic, onto)
    assert _git(repo, "log", "-1", "--format=%s") == "topic-file"
    assert not (repo / ".claude").exists()


# --- submodules and state in the git directory ------------------------------


def _nested(repo: Path, marker: Path) -> None:
    """A tracked, populated submodule `sub` whose own configuration defines a filter that leaves `marker`.

    Its file is edited to the same size, so a git that looks inside reads it through the filter.
    """
    sub = repo / "sub"
    sub.mkdir()
    _git(sub, "init", "-q", "-b", "main")
    _commit(sub, "s")
    _git(repo, "add", "sub")
    _git(repo, "commit", "-q", "-m", "submodule")
    _git(sub, "config", "filter.x.clean", f"touch {marker}; cat")
    (sub / ".git" / "info").mkdir(exist_ok=True)
    (sub / ".git" / "info" / "attributes").write_text("* filter=x\n")
    (sub / "s").write_text("t")


def test_switch_does_not_look_inside_a_submodule(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "filter-ran"
    _nested(repo, marker)
    _git(repo, "branch", "other")
    _upstream_main(repo)
    marker.unlink(missing_ok=True)
    assert "to other" in _switch(git, policy, repo, "other")
    assert not marker.exists()


@pytest.mark.parametrize("operation", ["rebase", "cherry-pick", "merge-upstream"])
def test_a_conflict_report_does_not_look_inside_a_submodule(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path, operation: str
) -> None:
    marker = tmp_path / "filter-ran"
    _nested(repo, marker)
    tip, onto = _diverged(repo, conflict=True)
    if operation == "cherry-pick":
        _redo_branch(repo, onto)
    # The commits made to set this up looked inside it.
    marker.unlink(missing_ok=True)
    with pytest.raises(git_ops.GitFailed) as caught:
        if operation == "rebase":
            _rebase(git, policy, repo, onto, tip)
        elif operation == "merge-upstream":
            _merge(git, policy, repo, onto, tip)
        else:
            _pick(git, policy, repo, tip, onto)
    assert "conflicting paths: one;" in caught.value.stderr
    assert not marker.exists()


def test_cherry_pick_of_a_change_already_there_leaves_the_branch(
    git: Git, policy: LocalPolicy, repo: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "filter-ran"
    _nested(repo, marker)
    tip, onto = _diverged(repo)
    _redo_branch(repo, onto)
    (repo / "topic-file").write_text("topic-file")
    _git(repo, "add", "topic-file")
    _git(repo, "commit", "-q", "-m", "the same change")
    same = _git(repo, "rev-parse", "HEAD")
    marker.unlink(missing_ok=True)
    assert "already has the change" in _pick(git, policy, repo, tip, same)
    assert _git(repo, "rev-parse", "HEAD") == same
    assert not marker.exists()


def test_stage_does_not_look_inside_a_submodule(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "filter-ran"
    _nested(repo, marker)
    _git(repo, "switch", "-q", "-c", "topic")
    marker.unlink(missing_ok=True)
    for listed in ("sub", "sub/s"):
        with pytest.raises(GitRefused, match=r"not a file|inside a submodule"):
            _stage(git, wpolicy, repo, _file(workspace, "p", listed))
    assert not marker.exists()


def _set_aside(repo: Path) -> str:
    """Changes git set aside, as an autostash does: a commit holding a new file `waiting`."""
    (repo / "waiting").write_text("waiting")
    _git(repo, "stash", "push", "-q", "-u")
    stash = _git(repo, "rev-parse", "stash@{0}")
    _git(repo, "stash", "drop", "-q")
    return stash


def _staged_topic(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.org")
    _git(repo, "switch", "-q", "-c", "topic")
    (repo / "new.txt").write_text("new")
    paths = _file(workspace, "p", "new.txt")
    _checked(repo, paths)
    _stage(git, wpolicy, repo, paths)


def test_changes_set_aside_for_an_unfinished_merge_are_local_changes(
    git: Git, policy: LocalPolicy, repo: Path
) -> None:
    tip, onto = _diverged(repo)
    pending = repo / ".git" / "MERGE_AUTOSTASH"
    pending.write_text(_set_aside(repo) + "\n")
    with pytest.raises(GitRefused, match="MERGE_AUTOSTASH"):
        _merge(git, policy, repo, onto, tip)
    assert _git(repo, "rev-parse", "topic") == tip
    assert pending.exists()
    assert not (repo / "waiting").exists()


@pytest.mark.parametrize("operation", ["commit", "merge-upstream", "rebase"])
def test_changes_set_aside_during_an_operation_are_not_applied(
    wpolicy: LocalPolicy, repo: Path, workspace: Path, operation: str
) -> None:
    plain = _runner(os.devnull)
    quiet = Git(runner=plain, protocols=("https", "ssh", "file"))
    tip = onto = ""
    if operation == "commit":
        stash = _set_aside(repo)
        _staged_topic(quiet, wpolicy, repo, workspace)
    else:
        tip, onto = _diverged(repo)
        stash = _set_aside(repo)
    state = repo / ".git" / "MERGE_AUTOSTASH"

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        if {"commit": "commit", "merge-upstream": "reset", "rebase": "merge-tree"}[operation] in argv:
            state.write_text(stash + "\n")
        return plain(argv, env, cwd_fd)

    raced = Git(runner=racing, protocols=("https", "ssh", "file"))
    if operation == "commit":
        _commit_op(raced, wpolicy, repo, workspace)
    elif operation == "merge-upstream":
        _merge(raced, wpolicy, repo, onto, tip)
    else:
        _rebase(raced, wpolicy, repo, onto, tip)
    assert not (repo / "waiting").exists()


def test_commit_refuses_with_changes_set_aside(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    stash = _set_aside(repo)
    _staged_topic(git, wpolicy, repo, workspace)
    (repo / ".git" / "MERGE_AUTOSTASH").write_text(stash + "\n")
    with pytest.raises(GitRefused, match="MERGE_AUTOSTASH"):
        _commit_op(git, wpolicy, repo, workspace)
    assert (repo / ".git" / "MERGE_AUTOSTASH").read_text().strip() == stash


def test_commit_neither_records_nor_replays_a_conflict_resolution(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    _git(repo, "config", "rerere.enabled", "true")
    _staged_topic(git, wpolicy, repo, workspace)
    known = repo / ".git" / "rr-cache" / ("1" * 40)
    known.mkdir(parents=True)
    (known / "preimage").write_text("x")
    listed = f"{'1' * 40}\tone\0"
    (repo / ".git" / "MERGE_RR").write_text(listed)
    _commit_op(git, wpolicy, repo, workspace)
    assert [path.name for path in known.iterdir()] == ["preimage"]
    assert (repo / ".git" / "MERGE_RR").read_text() == listed


def test_a_link_that_appears_during_the_checks_is_refused(
    wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path
) -> None:
    """The git directory is looked at after the checks that read the repository's contents."""
    plain = _runner(os.devnull)
    _staged_topic(Git(runner=plain, protocols=("https", "ssh", "file")), wpolicy, repo, workspace)
    target = tmp_path / "elsewhere"
    looks = 0

    def racing(argv: list[str], env: dict[str, str], cwd_fd: int | None) -> subprocess.CompletedProcess[str]:
        nonlocal looks
        if "--show-object-format" in argv:
            looks += 1
            if looks == 2:
                (repo / ".git" / "COMMIT_EDITMSG").unlink(missing_ok=True)
                (repo / ".git" / "COMMIT_EDITMSG").symlink_to(target)
        return plain(argv, env, cwd_fd)

    with pytest.raises(GitRefused, match="symbolic link"):
        _commit_op(Git(runner=racing, protocols=("https", "ssh", "file")), wpolicy, repo, workspace)
    assert not target.exists()


# --- git-stage: what is read, and how ---------------------------------------


def test_stage_reads_no_file_through_a_directory_replaced_by_a_link(
    git: Git,
    wpolicy: LocalPolicy,
    repo: Path,
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("a")
    (wt / "z").mkdir()
    (wt / "z" / "key").write_text("inside")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "key").write_text("outside the worktree")
    store = Git.run_bytes

    def replacing(self: Git, directory: Path, *args: str, stdin: str | bytes = "") -> bytes:
        if "hash-object" in args and not (wt / "z").is_symlink():
            shutil.rmtree(wt / "z")
            (wt / "z").symlink_to(outside)
        return store(self, directory, *args, stdin=stdin)

    monkeypatch.setattr(Git, "run_bytes", replacing)
    with pytest.raises(GitRefused, match="'z/key' is neither a file in the worktree nor tracked"):
        _stage(git, wpolicy, wt, _file(workspace, "p", "a.txt\nz/key"))
    assert _git(wt, "diff", "--cached", "--name-only") == ""
    with pytest.raises(subprocess.CalledProcessError):
        _git(wt, "cat-file", "-e", _git(wt, "hash-object", str(outside / "key")))


@pytest.mark.parametrize("name", [".env", "app/.env.local", ".env.test.local", ".ENV"])
def test_stage_refuses_a_file_the_sandbox_cannot_read(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, name: str
) -> None:
    wt = _linked(git, wpolicy, repo)
    records = f"100644 {_git(wt, 'rev-parse', 'HEAD:one')}\t{name}"
    subprocess.run(
        ["git", "-C", str(wt), "update-index", "--index-info"], input=records, text=True, check=True
    )
    with pytest.MonkeyPatch.context() as patched:
        # The sandbox these tests may run in does not let them write such a file either.
        patched.setattr(git_ops, "_working_file", lambda *_: (stat.S_IFREG | 0o600, b"value"), raising=False)
        with pytest.raises(GitRefused, match="does not let commands read"):
            _stage(git, wpolicy, wt, _file(workspace, "p", name))
    with pytest.raises(subprocess.CalledProcessError):
        _git(wt, "cat-file", "-e", checks.blob_id(b"value"))


def test_stage_records_what_git_add_would(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    """Modes, symlinks, binary content, deletions and a directory replaced by a file or a link."""
    wt = _linked(git, wpolicy, repo)
    for name in ("gone", "was-dir/x", "was-dir/y", "to-link/x", "script", "file"):
        (wt / name).parent.mkdir(exist_ok=True)
        (wt / name).write_text(name)
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "before")
    (wt / "gone").unlink()
    shutil.rmtree(wt / "was-dir")
    (wt / "was-dir").write_text("now a file")
    shutil.rmtree(wt / "to-link")
    (wt / "to-link").symlink_to("elsewhere")
    (wt / "script").chmod(0o755)
    (wt / "file").write_bytes(b"\0\xff\r\n")
    (wt / "spaced name\u00e9").write_text("new")
    names = ["gone", "was-dir/x", "was-dir/y", "was-dir", "to-link/x", "to-link", "script", "./file"]
    _stage(git, wpolicy, wt, _file(workspace, "p", "\n".join([*names, "spaced name\u00e9"])))
    staged = _git(wt, "ls-files", "--stage")
    _git(wt, "read-tree", "HEAD")
    _git(wt, "add", "-A")
    assert staged == _git(wt, "ls-files", "--stage")
    assert "100755" in staged and "120000" in staged


def test_stage_marks_a_conflict_resolved(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    _, onto = _diverged(repo, conflict=True)
    with pytest.raises(subprocess.CalledProcessError):
        _git(repo, "merge", "-q", onto)
    (repo / "one").write_text("resolved")
    _stage(git, wpolicy, repo, _file(workspace, "p", "one"))
    assert _git(repo, "ls-files", "--unmerged") == ""
    assert _git(repo, "show", ":one") == "resolved"


def test_stage_keeps_the_executable_bit_the_file_system_does_not_report(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "script").write_text("a")
    (wt / "script").chmod(0o755)
    _git(wt, "add", "script")
    _git(repo, "config", "core.fileMode", "false")
    (wt / "script").chmod(0o644)
    (wt / "script").write_text("b")
    _stage(git, wpolicy, wt, _file(workspace, "p", "script"))
    assert _git(wt, "ls-files", "--stage", "script").startswith("100755 ")


def test_stage_refuses_a_directory_and_a_file_left_out_by_a_sparse_checkout(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "dir").mkdir()
    (wt / "dir" / "x").write_text("x")
    with pytest.raises(GitRefused, match="list the files of a directory"):
        _stage(git, wpolicy, wt, _file(workspace, "p", "dir"))
    _git(wt, "update-index", "--skip-worktree", "one")
    (wt / "one").unlink()
    with pytest.raises(GitRefused, match="sparse checkout"):
        _stage(git, wpolicy, wt, _file(workspace, "p", "one"))
    assert _git(wt, "diff", "--cached", "--name-only") == ""


def test_stage_dry_run_stores_nothing(git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path) -> None:
    wt = _linked(git, wpolicy, repo)
    (wt / "a.txt").write_text("not stored")
    params = {"worktree": str(wt), "paths_file": _file(workspace, "p", "a.txt")}
    command = git_ops.stage_paths(git, wpolicy, params, True)
    assert "update-index" in command and "a.txt" in command
    with pytest.raises(subprocess.CalledProcessError):
        _git(wt, "cat-file", "-e", checks.blob_id(b"not stored"))


# --- worktree-remove-batch --------------------------------------------------


def _batch(git: Git, wpolicy: LocalPolicy, workspace: Path, paths: list[Path], dry_run: bool = False) -> str:
    listed = _file(workspace, "worktrees", "".join(f"{p}\n" for p in paths) + "\n")
    return git_ops.worktree_remove_batch(git, wpolicy, {"list_file": listed}, dry_run)


def test_worktree_remove_batch_removes_every_listed_worktree(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    paths = [_linked(git, wpolicy, repo, f"wt{i}") for i in range(3)]
    out = _batch(git, wpolicy, workspace, paths)
    assert not any(p.exists() for p in paths)
    assert out.splitlines() == [*(f"removed {p}" for p in paths), "removed 3 of 3 worktrees"]


def test_worktree_remove_batch_keeps_a_worktree_with_changes_and_removes_the_rest(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    kept, *gone = [_linked(git, wpolicy, repo, f"wt{i}") for i in range(3)]
    (kept / "untracked").write_text("x")
    with pytest.raises(GitRefused) as refused:
        _batch(git, wpolicy, workspace, [kept, *gone])
    assert kept.exists()
    assert not any(p.exists() for p in gone)
    lines = str(refused.value).splitlines()
    assert lines[0].startswith(f"refused {kept}: ")
    assert lines[1:] == [*(f"removed {p}" for p in gone), "removed 2 of 3 worktrees"]


@pytest.mark.parametrize("bad", ["foreign", "main"])
def test_worktree_remove_batch_refuses_a_bad_entry_before_removing_anything(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path, tmp_path: Path, bad: str
) -> None:
    paths = [_linked(git, wpolicy, repo, f"wt{i}") for i in range(2)]
    if bad == "main":
        other = repo
    else:
        other = Path(os.path.realpath(tmp_path)) / "elsewhere"
        other.mkdir()
        _git(other, "init", "-q", "-b", "main")
        _commit(other, "one")
    with pytest.raises(GitRefused, match="nothing was removed"):
        _batch(git, wpolicy, workspace, [*paths, other])
    assert all(p.exists() for p in paths)


def test_worktree_remove_batch_refuses_a_duplicate(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    path = _linked(git, wpolicy, repo, "wt")
    with pytest.raises(GitRefused, match="more than once"):
        _batch(git, wpolicy, workspace, [path, path.parent / "." / path.name])
    assert path.exists()


def test_worktree_remove_batch_refuses_an_empty_or_oversized_list(
    git: Git, wpolicy: LocalPolicy, workspace: Path
) -> None:
    with pytest.raises(GitRefused, match="empty"):
        git_ops.worktree_remove_batch(git, wpolicy, {"list_file": _file(workspace, "e", "\n  \n")}, False)
    many = "".join(f"/nonexistent/wt{i}\n" for i in range(git_ops.MAX_WORKTREE_REMOVE_BATCH + 1))
    with pytest.raises(GitRefused, match=f"at most {git_ops.MAX_WORKTREE_REMOVE_BATCH}"):
        git_ops.worktree_remove_batch(git, wpolicy, {"list_file": _file(workspace, "m", many)}, False)


def test_worktree_remove_batch_dry_run_removes_nothing(
    git: Git, wpolicy: LocalPolicy, repo: Path, workspace: Path
) -> None:
    paths = [_linked(git, wpolicy, repo, f"wt{i}") for i in range(2)]
    out = _batch(git, wpolicy, workspace, paths, dry_run=True)
    assert all(p.exists() for p in paths)
    assert all("worktree remove" in line for line in out.splitlines())
    assert len(out.splitlines()) == 2
