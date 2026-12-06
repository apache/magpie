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

"""The whole-user dispatcher chains to each repository's own hook."""

import os
import subprocess
from pathlib import Path

import pytest

DISPATCHER = Path(__file__).parent.parent / "git-hook-dispatcher.sh"


@pytest.fixture(autouse=True)
def _isolated_git_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test in this module reads the user's real git configuration."""
    global_config = tmp_path / "global.gitconfig"
    global_config.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    for key in tuple(os.environ):
        if key.startswith("GIT_CONFIG_") and key not in (
            "GIT_CONFIG_GLOBAL",
            "GIT_CONFIG_SYSTEM",
        ):
            monkeypatch.delenv(key, raising=False)


def _repo_with_local_hook(
    tmp_path: Path,
    config: str | None = ".pre-commit-config.yaml",
    home_var: str = "PREK_HOME",
) -> tuple[Path, Path, Path]:
    """A repository whose own pre-commit records the home variable it was given.

    `config` is the hook-manager config at its root, or None for a repository
    that has none.
    """
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    if config is not None:
        (repo / config).write_text("repos: []\n")
    seen = tmp_path / "seen"
    local = repo / ".git" / "hooks" / "pre-commit"
    local.write_text(
        f'#!/bin/sh\nprintf "%s" "${{{home_var}-<unset>}}" > {seen}\n'
        f'printf "%s" "${{XDG_CACHE_HOME-<unset>}}" > {seen}.xdg\n'
    )
    local.chmod(0o755)
    hooks = tmp_path / "global-hooks"
    hooks.mkdir()
    (hooks / "pre-commit").symlink_to(DISPATCHER)
    return repo, hooks / "pre-commit", seen


def _common_dir(repo: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", 'cd "$(git rev-parse --git-common-dir)" && pwd -P'],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _run(repo: Path, hook: Path, env_extra: dict[str, str]) -> None:
    dropped = ("PREK_HOME", "PRE_COMMIT_HOME", "SANDBOX_RUNTIME", "XDG_CACHE_HOME")
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in dropped and not k.startswith("GIT_CONFIG_")
    }
    env.update(env_extra)
    subprocess.run(["bash", str(hook)], cwd=repo, env=env, check=True)


def _git_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    global_config = tmp_path / "e2e.gitconfig"
    global_config.write_text("")
    return {
        **os.environ,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_SYSTEM": os.devnull,
    }


def _shared_dispatcher(tmp_path: Path, env: dict[str, str], *names: str) -> Path:
    hooks = tmp_path / "shared-hooks"
    hooks.mkdir()
    assert DISPATCHER.is_file()
    for name in names:
        (hooks / name).symlink_to(DISPATCHER)
    subprocess.run(["git", "config", "--global", "core.hooksPath", str(hooks)], env=env, check=True)
    return hooks


def _init_repo(path: Path, env: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(path)], env=env, check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], env=env, check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.invalid"],
        env=env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "commit.gpgsign", "false"],
        env=env,
        check=True,
    )
    return path


def _husky_wrapper(repo: Path, name: str) -> Path:
    wrapper = repo / ".husky" / "_" / name
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        "#!/bin/sh\n"
        'name="$(basename "$0")"\n'
        'root="$(cd "$(dirname "$0")/../.." && pwd -P)"\n'
        'test ! -f "$root/.husky/$name" || exec sh -e "$root/.husky/$name" "$@"\n'
    )
    wrapper.chmod(0o755)
    return wrapper


def _commit(repo: Path, env: dict[str, str], message: str) -> subprocess.CompletedProcess[str]:
    subprocess.run(["git", "-C", str(repo), "add", "tracked"], env=env, check=True)
    return subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", message],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_husky_saved_path_chains_through_real_git_and_preserves_failure(
    tmp_path: Path,
) -> None:
    env = _git_env(tmp_path)
    hooks = _shared_dispatcher(tmp_path, env, "pre-commit", "pre-push")
    assert hooks.is_dir()
    repo = _init_repo(tmp_path / "repo", env)
    subprocess.run(
        ["git", "-C", str(repo), "config", "magpie.localHooksPath", ".husky/_"],
        env=env,
        check=True,
    )
    seen = tmp_path / "pre-commit-seen"
    _husky_wrapper(repo, "pre-commit")
    (repo / ".husky" / "pre-commit").write_text(f"printf ran > {seen}\n")
    (repo / "tracked").write_text("one\n")
    assert _commit(repo, env, "passes").returncode == 0
    assert seen.is_file() and seen.read_text() == "ran"

    (repo / ".husky" / "pre-commit").write_text("exit 7\n")
    (repo / "tracked").write_text("two\n")
    failed = _commit(repo, env, "fails")
    assert failed.returncode != 0
    count = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "--count", "HEAD"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert count.stdout.strip() == "1"

    args_seen = tmp_path / "args-seen"
    stdin_seen = tmp_path / "stdin-seen"
    pre_push = _husky_wrapper(repo, "pre-push")
    (repo / ".husky" / "pre-push").write_text(f'printf "%s\\n" "$@" > {args_seen}\ncat > {stdin_seen}\n')
    done = subprocess.run(
        [str(hooks / "pre-push"), "origin", "example"],
        cwd=repo,
        env=env,
        input="local remote refs\n",
        text=True,
        check=False,
    )
    assert done.returncode == 0 and pre_push.is_file()
    assert args_seen.read_text().splitlines() == ["origin", "example"]
    assert stdin_seen.read_text() == "local remote refs\n"


def test_a_different_saved_path_is_ignored(tmp_path: Path) -> None:
    env = _git_env(tmp_path)
    _shared_dispatcher(tmp_path, env, "pre-commit")
    repo = _init_repo(tmp_path / "repo", env)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "config",
            "magpie.localHooksPath",
            "frontend/.husky/_",
        ],
        env=env,
        check=True,
    )
    husky_seen = tmp_path / "husky-seen"
    local_seen = tmp_path / "local-seen"
    _husky_wrapper(repo, "pre-commit")
    (repo / ".husky" / "pre-commit").write_text(f"touch {husky_seen}\n")
    local = repo / ".git" / "hooks" / "pre-commit"
    assert local.parent.is_dir()
    local.write_text(f"#!/bin/sh\ntouch {local_seen}\n")
    local.chmod(0o755)
    (repo / "tracked").write_text("one\n")
    assert _commit(repo, env, "local").returncode == 0
    assert local_seen.is_file() and not husky_seen.exists()


def test_a_missing_husky_wrapper_directory_falls_back_to_git_hooks(
    tmp_path: Path,
) -> None:
    env = _git_env(tmp_path)
    _shared_dispatcher(tmp_path, env, "pre-commit")
    repo = _init_repo(tmp_path / "repo", env)
    subprocess.run(
        ["git", "-C", str(repo), "config", "magpie.localHooksPath", ".husky/_"],
        env=env,
        check=True,
    )
    seen = tmp_path / "fallback-seen"
    local = repo / ".git" / "hooks" / "pre-commit"
    assert local.parent.is_dir()
    local.write_text(f"#!/bin/sh\ntouch {seen}\n")
    local.chmod(0o755)
    (repo / "tracked").write_text("one\n")
    assert _commit(repo, env, "fallback").returncode == 0
    assert seen.is_file()


def test_a_linked_worktree_uses_its_own_husky_wrappers(tmp_path: Path) -> None:
    env = _git_env(tmp_path)
    _shared_dispatcher(tmp_path, env, "pre-commit")
    main = _init_repo(tmp_path / "main", env)
    (main / "tracked").write_text("one\n")
    assert _commit(main, env, "initial").returncode == 0
    subprocess.run(
        ["git", "-C", str(main), "config", "magpie.localHooksPath", ".husky/_"],
        env=env,
        check=True,
    )
    worktree = tmp_path / "linked"
    subprocess.run(
        [
            "git",
            "-C",
            str(main),
            "worktree",
            "add",
            "-q",
            "-b",
            "linked",
            str(worktree),
        ],
        env=env,
        check=True,
    )
    seen = tmp_path / "linked-seen"
    _husky_wrapper(worktree, "pre-commit")
    (worktree / ".husky" / "pre-commit").write_text(f"touch {seen}\n")
    (worktree / "tracked").write_text("two\n")
    assert _commit(worktree, env, "linked").returncode == 0
    assert seen.is_file()


HOST_HOME = "{home}/.local/share/prek-host"


@pytest.mark.parametrize(
    "given", [None, "~/.cache/prek", "{home}/.cache/prek", "{home}/.cache/prek-sandbox"]
)
def test_outside_the_sandbox_prek_gets_the_host_home(
    tmp_path: Path, given: str | None
) -> None:
    """A terminal or bypassed commit must not run environments the sandbox could write."""
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    home = os.environ["HOME"]
    _run(repo, hook, {} if given is None else {"PREK_HOME": given.format(home=home)})
    assert seen.read_text() == HOST_HOME.format(home=home)


PRE_COMMIT_HOST_HOME = "{home}/.local/share/pre-commit-host"


def test_outside_the_sandbox_pre_commit_gets_the_host_home(tmp_path: Path) -> None:
    """pre-commit's environments run outside the sandbox from a home nothing sandboxed writes."""
    repo, hook, seen = _repo_with_local_hook(tmp_path, home_var="PRE_COMMIT_HOME")
    home = os.environ["HOME"]
    _run(repo, hook, {})
    assert seen.read_text() == PRE_COMMIT_HOST_HOME.format(home=home)


def test_inside_the_sandbox_pre_commit_keeps_its_absolute_home(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path, home_var="PRE_COMMIT_HOME")
    sandbox_home = str(tmp_path / "home" / ".cache" / "pre-commit-sandbox")
    _run(repo, hook, {"SANDBOX_RUNTIME": "1", "PRE_COMMIT_HOME": sandbox_home})
    assert seen.read_text() == sandbox_home


@pytest.mark.parametrize("given", [None, "~/.cache/prek"])
def test_inside_the_sandbox_prek_keeps_its_home(
    tmp_path: Path, given: str | None
) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    env = {"SANDBOX_RUNTIME": "1"} | ({} if given is None else {"PREK_HOME": given})
    _run(repo, hook, env)
    assert seen.read_text() == ("<unset>" if given is None else given)


def test_an_operator_prek_home_outside_the_cache_is_left_alone(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    _run(repo, hook, {"PREK_HOME": "/opt/prek-home"})
    assert seen.read_text() == "/opt/prek-home"


def test_an_overcommit_hook_gets_the_repository_hooks_path(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path, config=".overcommit.yml")
    local = repo / ".git" / "hooks" / "pre-commit"
    local.write_text(
        f'#!/bin/sh\n# overcommit\nprintf "%s" "${{GIT_CONFIG_VALUE_0-<unset>}}" > {seen}\n'
    )
    local.chmod(0o755)
    _run(repo, hook, {})
    assert seen.read_text() == f"{_common_dir(repo)}/hooks"


def test_an_overcommit_hook_preserves_existing_git_config(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path, config=".overcommit.yml")
    local = repo / ".git" / "hooks" / "pre-commit"
    local.write_text(
        "#!/bin/sh\n# overcommit\n"
        'printf "%s\\n" "${GIT_CONFIG_COUNT-}" "${GIT_CONFIG_KEY_0-}" '
        '"${GIT_CONFIG_VALUE_0-}" "${GIT_CONFIG_KEY_1-}" '
        f'"${{GIT_CONFIG_VALUE_1-}}" > {seen}\n'
    )
    local.chmod(0o755)
    _run(
        repo,
        hook,
        {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "Someone",
        },
    )
    assert seen.read_text().splitlines() == [
        "2",
        "user.name",
        "Someone",
        "core.hooksPath",
        f"{_common_dir(repo)}/hooks",
    ]


def test_a_hook_without_the_overcommit_marker_keeps_the_shared_path(
    tmp_path: Path,
) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    local = repo / ".git" / "hooks" / "pre-commit"
    local.write_text(
        f'#!/bin/sh\nprintf "%s" "${{GIT_CONFIG_VALUE_0-<unset>}}" > {seen}\n'
    )
    local.chmod(0o755)
    _run(repo, hook, {})
    assert seen.read_text() == "<unset>"


def test_a_repository_without_its_own_hook_is_a_no_op(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    (repo / ".git" / "hooks" / "pre-commit").unlink()
    _run(repo, hook, {})
    assert not seen.exists()


@pytest.mark.parametrize("given", [None, "{home}/.cache"])
def test_outside_the_sandbox_tool_caches_move_too(
    tmp_path: Path, given: str | None
) -> None:
    """pip, go, npm and uv caches under ~/.cache would be sandbox-written too."""
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    home = os.environ["HOME"]
    env = {} if given is None else {"XDG_CACHE_HOME": given.format(home=home)}
    _run(repo, hook, env)
    assert Path(f"{seen}.xdg").read_text() == f"{home}/.local/share/prek-host/cache"


def test_inside_the_sandbox_tool_caches_stay(tmp_path: Path) -> None:
    repo, hook, seen = _repo_with_local_hook(tmp_path)
    _run(repo, hook, {"SANDBOX_RUNTIME": "1"})
    assert Path(f"{seen}.xdg").read_text() == "<unset>"


def test_a_repository_without_a_detected_manager_still_gets_the_host_home(
    tmp_path: Path,
) -> None:
    """Fail closed: a hook can reach prek through a script detection never sees."""
    repo, hook, seen = _repo_with_local_hook(tmp_path, config=None)
    _run(repo, hook, {"PREK_HOME": "~/.cache/prek-sandbox"})
    assert seen.read_text() == HOST_HOME.format(home=os.environ["HOME"])


PNPM_DIRS = (
    "PNPM_HOME",
    "npm_config_cache_dir",
    "npm_config_state_dir",
    "npm_config_store_dir",
)
GLOBAL_VIRTUAL_STORE = "npm_config_enable_global_virtual_store"


def _pnpm_env_seen(tmp_path: Path, env_extra: dict[str, str]) -> dict[str, str]:
    """The pnpm directories a repository's own pre-commit was given."""
    repo, hook, _ = _repo_with_local_hook(tmp_path)
    seen = tmp_path / "pnpm-seen"
    local = repo / ".git" / "hooks" / "pre-commit"
    local.write_text(
        "#!/bin/sh\n"
        + "".join(
            f'printf "%s=%s\\n" {v} "${{{v}-<unset>}}" >> {seen}\n' for v in (*PNPM_DIRS, GLOBAL_VIRTUAL_STORE)
        )
    )
    clean = {v: "" for v in (*PNPM_DIRS, GLOBAL_VIRTUAL_STORE)}
    _run(repo, hook, clean | env_extra)
    return dict(line.split("=", 1) for line in seen.read_text().splitlines())


@pytest.mark.parametrize("var", PNPM_DIRS)
@pytest.mark.parametrize(
    "value",
    [
        "~/.local/share/pnpm-sandbox/demo",
        "~/.local/share/pnpm-sandbox/demo/cache",
        "{home}/.local/share/pnpm-sandbox/demo/store",
    ],
)
def test_outside_the_sandbox_pnpm_leaves_the_sandbox_home(
    tmp_path: Path, var: str, value: str
) -> None:
    """A host pnpm must not run the pnpm versions sandboxed commands downloaded."""
    given = value.format(home=os.environ["HOME"])
    assert _pnpm_env_seen(tmp_path, {var: given})[var] == "<unset>"


@pytest.mark.parametrize("var", PNPM_DIRS)
def test_inside_the_sandbox_pnpm_keeps_the_sandbox_home(
    tmp_path: Path, var: str
) -> None:
    seen = _pnpm_env_seen(
        tmp_path, {"SANDBOX_RUNTIME": "1", var: "~/.local/share/pnpm-sandbox/demo"}
    )
    assert seen[var] == "~/.local/share/pnpm-sandbox/demo"


@pytest.mark.parametrize(
    "value", ["/opt/pnpm", "~/.local/share/pnpm-sandboxed", "~/Library/pnpm"]
)
def test_outside_the_sandbox_an_operator_pnpm_directory_stays(
    tmp_path: Path, value: str
) -> None:
    assert _pnpm_env_seen(tmp_path, {"PNPM_HOME": value})["PNPM_HOME"] == value


def test_outside_the_sandbox_the_global_virtual_store_goes_with_the_sandbox_home(
    tmp_path: Path,
) -> None:
    seen = _pnpm_env_seen(
        tmp_path,
        {"PNPM_HOME": "~/.local/share/pnpm-sandbox/demo", GLOBAL_VIRTUAL_STORE: "true"},
    )
    assert seen[GLOBAL_VIRTUAL_STORE] == "<unset>"


@pytest.mark.parametrize(
    "extra", [{"PNPM_HOME": "/opt/pnpm"}, {"SANDBOX_RUNTIME": "1", "PNPM_HOME": "~/.local/share/pnpm-sandbox/demo"}]
)
def test_the_global_virtual_store_stays_without_a_sandbox_home_to_drop(
    tmp_path: Path, extra: dict[str, str]
) -> None:
    """An operator's own setting, or a sandboxed hook, keeps it."""
    seen = _pnpm_env_seen(tmp_path, extra | {GLOBAL_VIRTUAL_STORE: "true"})
    assert seen[GLOBAL_VIRTUAL_STORE] == "true"
