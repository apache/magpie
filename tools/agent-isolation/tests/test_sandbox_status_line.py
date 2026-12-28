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

"""Tests for sandbox-status-line.sh.

The helper reads the Claude Code statusLine JSON payload on stdin and
prints one line: the sandbox tag, the folder, the branch, the PR, the
model. The cases that matter here are the sandbox tag (it must never
claim a sandbox the session does not have) and the folder segment
inside a linked git worktree, where the project settings that decide
the tag live in the *main* checkout rather than in <cwd>.

Claude-Code-specific by construction, so `.claude/` is the only
settings directory under test: the script is wired through Claude
Code's `statusLine` setting, is fed Claude Code's statusLine payload on
stdin, and reads Claude Code's `sandbox.enabled` schema. No other
harness the framework supports has a status-line hook of that shape —
Codex, Antigravity, OpenCode and Kiro carry their sandbox posture in their
own config files and surface it (when they surface it at all) through
their own UI. A harness that grows one gets its own helper and its own
tests; see `docs/adapters/add-a-harness.md`.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "sandbox-status-line.sh"

ANSI = re.compile(r"\x1b\[[0-9;]*m")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


# Ignore the operator's own git config: a global `commit.gpgsign` (or a
# signing key this process cannot read) would fail every fixture commit.
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    # Hermetic: an inherited GIT_CONFIG_COUNT or GIT_CONFIG_PARAMETERS (e.g.
    # safe.bareRepository=explicit from an agent harness or the terminal it
    # opens) would make `worktree add` on a bare repo fail.
    "GIT_CONFIG_COUNT": "0",
    "GIT_CONFIG_PARAMETERS": "",
    "GIT_AUTHOR_NAME": "T",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "T",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=GIT_ENV,
    )


def _init_repo(path: Path) -> Path:
    """Create a git repo at *path* with one commit, ready for worktrees."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-q", "-b", "main", str(path)],
        check=True,
        capture_output=True,
        text=True,
        env=GIT_ENV,
    )
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path


def _settings(path: Path, sandbox: dict) -> None:
    """Write <path>/.claude/settings.local.json with a sandbox block."""
    claude = path / ".claude"
    claude.mkdir(parents=True, exist_ok=True)
    (claude / "settings.local.json").write_text(json.dumps({"sandbox": sandbox}))


def _settings_json(path: Path, content: dict) -> None:
    """Write <path>/.claude/settings.local.json with *content* as is."""
    claude = path / ".claude"
    claude.mkdir(parents=True, exist_ok=True)
    (claude / "settings.local.json").write_text(json.dumps(content))


LAUNCHER = (
    Path(__file__).resolve().parents[3]
    / "plugins"
    / "magpie-setup"
    / "launcher"
    / "magpie-python"
)


def _script_with(tmp_path: Path, *bin_dirs: Path) -> Path:
    """The script with *bin_dirs* ahead of its own fixed directories.

    It takes no command from the caller's PATH, so a test that stands in for
    `gh` or `git` adds the stand-in to the script's own list.
    """
    text = SCRIPT.read_text()
    assert text.count("\nPATH=/opt/homebrew/bin:") == 1
    dirs = "".join(f"{d}:" for d in bin_dirs)
    copy = tmp_path / SCRIPT.name
    copy.write_text(text.replace("\nPATH=/opt/homebrew/bin:", f"\nPATH={dirs}/opt/homebrew/bin:"))
    copy.chmod(0o755)
    return copy


def _install_launcher(home: Path) -> None:
    """The launcher where an installed machine has it, with the uv it looks up.

    It refuses a uv linked into a temporary directory, so it gets the real one's.
    """
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv")
    assert uv, "uv is not on PATH"
    launcher = bin_dir / "magpie-python"
    launcher.write_text(
        f'#!/bin/sh\nPATH="$PATH:{Path(uv).resolve().parent}" exec /bin/sh "{LAUNCHER}" "$@"\n'
    )
    launcher.chmod(0o755)


def _fake_gh(tmp_path: Path, pr: str | None = None) -> Path:
    """A `gh` that prints *pr*, or fails so the PR segment stays silent."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\nprintf '%s' '{pr}'\n" if pr else "#!/bin/sh\nexit 1\n")
    gh.chmod(0o755)
    return bin_dir


# uv's Python directory, resolved before a test moves HOME, so the launcher
# still finds the installed Python 3.14.
UV_PYTHON_DIR = subprocess.run(
    ["uv", "python", "dir", "--no-config", "--color", "never"], capture_output=True, text=True, check=False
).stdout.strip()


def _run(
    cwd: Path,
    home: Path,
    tmp_path: Path,
    *,
    launcher: bool = True,
    parent_args: tuple[str, ...] = (),
    pr: str | None = None,
    extra_env: dict[str, str] | None = None,
    project_dir: Path | None = None,
    bin_dirs: tuple[Path, ...] = (),
) -> str:
    env = dict(GIT_ENV)
    env["HOME"] = str(home)
    env["XDG_CACHE_HOME"] = str(tmp_path / "cache")
    env["UV_PYTHON_INSTALL_DIR"] = UV_PYTHON_DIR
    env.update(extra_env or {})
    script = _script_with(tmp_path, *bin_dirs, _fake_gh(tmp_path, pr))
    if launcher:
        _install_launcher(home)
    data: dict = {"cwd": str(cwd), "model": {"display_name": "Opus 5"}}
    if project_dir is not None:
        data["workspace"] = {"current_dir": str(cwd), "project_dir": str(project_dir)}
    payload = json.dumps(data)
    start = tmp_path / "session"
    start.mkdir(exist_ok=True)
    # `parent_args` stands in for the `claude` command line the script runs
    # under: a parent shell carrying them, which the script finds with `ps`.
    # The trailing `exit` keeps bash from exec-ing the child in its place.
    argv = (
        ["bash", "-c", '"$1"; exit $?', "claude", str(script), *parent_args]
        if parent_args
        else [str(script)]
    )
    result = subprocess.run(
        argv,
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        # Started from outside the checkout, as the harness does from the
        # session's directory: with HOME moved, a start from inside this repo
        # would make the launcher see the real home as a checkout. Not from
        # tmp_path itself either: that holds the fake home, and the launcher
        # refuses to start in a directory above home.
        cwd=start,
    )
    assert result.returncode == 0, result.stderr
    return ANSI.sub("", result.stdout)


def test_without_the_launcher_the_line_still_renders(tmp_path: Path) -> None:
    """No launcher: the parsed segments go silent, and the line still prints, exit 0."""
    home = tmp_path / "home"
    home.mkdir()
    out = _run(tmp_path, home, tmp_path, launcher=False)
    assert out.strip()
    assert "Opus 5" not in out


def test_programs_on_the_session_path_are_never_run(tmp_path: Path) -> None:
    """The script itself, unchanged: programs of the same name earlier in PATH are not started."""
    home = tmp_path / "home"
    _settings(home, {})
    (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
    _install_launcher(home)
    repo = _init_repo(tmp_path / "repo")
    ran = tmp_path / "ran"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    names = "awk basename bash cat cksum date gh git gtimeout magpie-python mkdir mktemp mv perl"
    for name in f"{names} ps python3 rm sed stat timeout tr uv".split():
        (bin_dir / name).write_text(f'#!/bin/sh\necho {name} >>"{ran}"\n')
        (bin_dir / name).chmod(0o755)
    startup = tmp_path / "startup"
    startup.write_text(f'echo startup >>"{ran}"\n')
    start = tmp_path / "session"
    start.mkdir()
    env = GIT_ENV | {
        "HOME": str(home),
        "UV_PYTHON_INSTALL_DIR": UV_PYTHON_DIR,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "BASH_ENV": str(startup),
    }
    payload = json.dumps({"cwd": str(repo), "model": {"display_name": "Opus 5"}})
    result = subprocess.run(
        [str(SCRIPT)], input=payload, capture_output=True, text=True, env=env, cwd=start, check=True
    )
    assert not ran.exists(), ran.read_text()
    assert ANSI.sub("", result.stdout) == "[sandbox] repo | main | Opus 5"


def test_a_missing_program_drops_only_its_own_segment(tmp_path: Path, home: Path) -> None:
    """No git and no gh anywhere the script looks: the tag, folder and model stay."""
    _install_launcher(home)
    repo = _init_repo(tmp_path / "repo")
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in "awk basename cat cksum date id mkdir mktemp mv perl ps realpath rm sed sh stat".split():
        found = shutil.which(name, path="/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin")
        assert found, name
        (tools / name).symlink_to(found)
    text = SCRIPT.read_text()
    fixed = next(line for line in text.splitlines() if line.startswith("PATH=/opt/homebrew/bin:"))
    script = tmp_path / SCRIPT.name
    script.write_text(text.replace(fixed, f"PATH={tools}"))
    script.chmod(0o755)
    start = tmp_path / "session"
    start.mkdir()
    env = GIT_ENV | {"HOME": str(home), "UV_PYTHON_INSTALL_DIR": UV_PYTHON_DIR}
    payload = json.dumps({"cwd": str(repo), "model": {"display_name": "Opus 5"}})
    result = subprocess.run(
        [str(script)], input=payload, capture_output=True, text=True, env=env, cwd=start, check=True
    )
    assert ANSI.sub("", result.stdout) == "[sandbox] repo | Opus 5"


def test_only_the_launcher_searches_the_per_user_nix_profile(tmp_path: Path, home: Path) -> None:
    """The launcher searches the per-user Nix profile; the script's own PATH does not.

    A test cannot put files under /etc, so it reads the search lists: the
    launcher's, and the script's own as `git` receives it.
    """
    launcher_path = tmp_path / "launcher-path"
    launcher = home / ".local" / "bin" / "magpie-python"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$PATH" >>"{launcher_path}"\nexit 1\n')
    launcher.chmod(0o755)
    script_path = tmp_path / "script-path"
    bin_dir = tmp_path / "recording-bin"
    bin_dir.mkdir()
    (bin_dir / "git").write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$PATH" >"{script_path}"\nexit 1\n')
    (bin_dir / "git").chmod(0o755)

    _run(tmp_path, home, tmp_path, launcher=False, bin_dirs=(bin_dir,), extra_env={"USER": "someone-else"})

    user = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
    per_user = f"/etc/profiles/per-user/{user}/bin"
    searched = launcher_path.read_text().splitlines()
    assert searched
    for line in searched:
        dirs = line.split(":")
        assert dirs[-2:] == [f"{home}/.nix-profile/bin", per_user]
    assert per_user not in script_path.read_text().strip().split(":")


@pytest.mark.parametrize("id_script", ["printf 12345; exit 1", "exit 0"], ids=["fails", "prints-nothing"])
def test_without_a_user_name_the_per_user_nix_profile_is_not_searched(
    tmp_path: Path, home: Path, id_script: str
) -> None:
    """A user with no name adds no `/etc/profiles/per-user//bin` entry."""
    launcher_path = tmp_path / "launcher-path"
    launcher = home / ".local" / "bin" / "magpie-python"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$PATH" >>"{launcher_path}"\nexit 1\n')
    launcher.chmod(0o755)
    bin_dir = tmp_path / "fake-id-bin"
    bin_dir.mkdir()
    (bin_dir / "id").write_text(f"#!/bin/sh\n{id_script}\n")
    (bin_dir / "id").chmod(0o755)

    _run(tmp_path, home, tmp_path, launcher=False, bin_dirs=(bin_dir,))

    searched = launcher_path.read_text().splitlines()
    assert searched
    for line in searched:
        assert line.split(":")[-1] == f"{home}/.nix-profile/bin"


def _folder(out: str) -> str:
    """The folder segment: everything between the tag and the first ' | '."""
    return out.split("] ", 1)[1].split(" | ", 1)[0]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A user scope that says the sandbox is ON — the drift-prone default."""
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    (h / ".claude" / "settings.json").write_text(
        json.dumps({"sandbox": {"enabled": True}})
    )
    return h


# ---------------------------------------------------------------------------
# sandbox tag — plain (non-worktree) checkout
# ---------------------------------------------------------------------------


class TestSandboxTag:
    def test_project_scope_true_renders_sandbox(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True})
        assert _run(repo, home, tmp_path).startswith("[sandbox] ")

    def test_project_scope_false_beats_user_scope_true(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        assert _run(repo, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_auto_allow_gets_its_own_tag(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True, "autoAllowBashIfSandboxed": True})
        assert _run(repo, home, tmp_path).startswith("[sandbox-auto] ")


# ---------------------------------------------------------------------------
# skipped-permissions tag — leads the sandbox tag, never replaces it
# ---------------------------------------------------------------------------


def _ps_works() -> bool:
    """The agent's Bash sandbox refuses `ps` outright; the harness runs the
    status line outside it, and CI has no sandbox, so only the flag cases
    that need `ps` skip there."""
    try:
        return subprocess.run(["ps", "-o", "pid=", "-p", str(os.getpid())], capture_output=True).returncode == 0
    except OSError:
        return False


needs_ps = pytest.mark.skipif(not _ps_works(), reason="ps is not permitted here (agent sandbox)")


class TestSkippedPermissionsTag:
    TAG = "!!! PERMISSIONS SKIPPED !!! "

    def test_no_signal_no_tag(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        assert "PERMISSIONS SKIPPED" not in _run(repo, home, tmp_path)

    @needs_ps
    def test_skip_flag_on_an_ancestor_leads_the_line(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        out = _run(repo, home, tmp_path, parent_args=("--dangerously-skip-permissions",))
        assert out.startswith(self.TAG + "[sandbox] ")

    @needs_ps
    @pytest.mark.parametrize(
        "args",
        [("--permission-mode", "bypassPermissions"), ("--permission-mode=bypassPermissions",)],
    )
    def test_bypass_permission_mode_flag(
        self, tmp_path: Path, home: Path, args: tuple[str, ...]
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        assert _run(repo, home, tmp_path, parent_args=args).startswith(self.TAG)

    def test_a_safe_permission_mode_flag_is_not_flagged(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        out = _run(repo, home, tmp_path, parent_args=("--permission-mode", "acceptEdits"))
        assert "PERMISSIONS SKIPPED" not in out

    def test_bypass_default_mode_in_settings(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        (home / ".claude" / "settings.json").write_text(
            json.dumps(
                {"sandbox": {"enabled": True}, "permissions": {"defaultMode": "bypassPermissions"}}
            )
        )
        assert _run(repo, home, tmp_path).startswith(self.TAG + "[sandbox] ")

    def test_first_default_mode_in_the_walk_wins(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        claude = repo / ".claude"
        claude.mkdir(parents=True, exist_ok=True)
        (claude / "settings.local.json").write_text(
            json.dumps({"permissions": {"defaultMode": "default"}})
        )
        (home / ".claude" / "settings.json").write_text(
            json.dumps(
                {"sandbox": {"enabled": True}, "permissions": {"defaultMode": "bypassPermissions"}}
            )
        )
        out = _run(repo, home, tmp_path)
        assert "PERMISSIONS SKIPPED" not in out
        # The sandbox tag still comes from the first file that sets it.
        assert out.startswith("[sandbox] ")

    def test_falls_through_to_user_scope(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        assert _run(repo, home, tmp_path).startswith("[sandbox] ")

    # Claude Code never loads ~/.claude/settings.local.json, so an
    # `enabled` there must not decide the tag.

    def test_home_settings_local_is_not_read(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {}}))
        _settings(home, {"enabled": True, "autoAllowBashIfSandboxed": True})
        repo = _init_repo(tmp_path / "repo")
        assert _run(repo, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_home_settings_local_does_not_shadow_settings_json(
        self, tmp_path: Path
    ) -> None:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"sandbox": {"enabled": False}})
        )
        _settings(home, {"enabled": True})
        repo = _init_repo(tmp_path / "repo")
        assert _run(repo, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_non_git_directory_still_renders(self, tmp_path: Path, home: Path) -> None:
        plain = tmp_path / "plain"
        plain.mkdir()
        out = _run(plain, home, tmp_path)
        assert out.startswith("[sandbox] ")
        assert "plain" in out


# ---------------------------------------------------------------------------
# sandbox tag — linked worktrees
#
# Claude Code scopes a linked worktree's project settings to the main
# checkout: `/sandbox` writes `enabled` there, and the worktree's own
# .claude/settings.local.json usually holds only the per-worktree
# filesystem allowlist. Reading <cwd> alone falls through to user scope
# and claims a sandbox the session does not have.
# ---------------------------------------------------------------------------


class TestLinkedWorktreeSandboxTag:
    def test_worktrunk_worktree_reads_main_checkout(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        # What the post-checkout hook writes: filesystem only, no `enabled`.
        _settings(wt, {"filesystem": {"allowRead": [str(wt)]}})
        assert _run(wt, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_worktree_subdirectory_reads_main_checkout(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        sub = wt / "src" / "deep"
        sub.mkdir(parents=True)
        assert _run(sub, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_main_checkout_beats_a_hand_written_worktree_setting(
        self, tmp_path: Path, home: Path
    ) -> None:
        """The main checkout's value wins when both it and the worktree set the key.

        Claude Code reads the worktree's own `settings.local.json` too, but
        the repository root's value applies when both set `enabled`.
        Preferring the worktree's because it is "more specific" would paint
        a green [sandbox] over a session that has none -- the one thing this
        line must never do.
        """
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings(wt, {"enabled": True})
        assert _run(wt, home, tmp_path).startswith("[NO SANDBOX] ")

    def test_bare_repo_worktree_does_not_read_the_bare_dir_s_parent(
        self, tmp_path: Path, home: Path
    ) -> None:
        """`clone --bare` + worktrees has no main checkout to read.

        The common dir is `<repo>.git`, so its parent is whatever directory
        happens to contain it -- an unrelated project's settings, or none.
        Falling through to user scope is the honest answer.
        """
        container = tmp_path / "container"
        container.mkdir()
        # The trap: a `.claude` belonging to the containing directory.
        _settings(container, {"enabled": False})
        bare = container / "proj.git"
        seed = _init_repo(tmp_path / "seed")
        subprocess.run(
            ["git", "clone", "-q", "--bare", str(seed), str(bare)],
            check=True,
            capture_output=True,
            text=True,
            env=GIT_ENV,
        )
        wt = container / "feature-x"
        _git(bare, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        out = _run(wt, home, tmp_path)
        # User scope says on, and nothing legitimate overrides it.
        assert out.startswith("[sandbox] ")
        # The repo name comes from the bare dir, not from its parent.
        assert _folder(out) == "proj/feature-x"

    def test_main_checkout_subdirectory_is_not_a_worktree(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        sub = repo / "src"
        sub.mkdir()
        out = _run(sub, home, tmp_path)
        assert out.startswith("[NO SANDBOX] ")
        # Not a linked worktree, so no "<source>/<worktree>" split — the
        # folder segment stays the plain basename it has always been.
        assert _folder(out) == "src"


# ---------------------------------------------------------------------------
# sandbox tag — the project the session started in
# ---------------------------------------------------------------------------


@pytest.fixture
def bare_home(tmp_path: Path) -> Path:
    """A user scope with no sandbox key: nothing to fall back on."""
    h = tmp_path / "bare-home"
    (h / ".claude").mkdir(parents=True)
    (h / ".claude" / "settings.json").write_text("{}")
    return h


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A scratch directory that is neither a repository nor holds any `.claude/`."""
    d = tmp_path / "scratch"
    d.mkdir()
    return d


class TestProjectScope:
    """`workspace.project_dir` stays put when a Bash `cd` moves <cwd>, and its settings are the loaded ones."""

    def test_project_settings_apply_when_cwd_left_the_project(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True})
        out = _run(outside, bare_home, tmp_path, project_dir=repo)
        assert out.startswith("[sandbox] ")

    def test_auto_allow_in_the_project_gets_its_own_tag(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True, "autoAllowBashIfSandboxed": True})
        out = _run(outside, bare_home, tmp_path, project_dir=repo)
        assert out.startswith("[sandbox-auto] ")

    def test_committed_project_settings_apply_too(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
        out = _run(outside, bare_home, tmp_path, project_dir=repo)
        assert out.startswith("[sandbox] ")

    def test_a_project_that_is_not_a_repository_applies(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        project = tmp_path / "plain"
        project.mkdir()
        _settings(project, {"enabled": True})
        out = _run(outside, bare_home, tmp_path, project_dir=project)
        assert out.startswith("[sandbox] ")

    def test_project_that_says_off_stays_red_over_a_user_scope_that_says_on(
        self, tmp_path: Path, home: Path, outside: Path
    ) -> None:
        """A really unsandboxed session must stay red, whatever user scope says."""
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        out = _run(outside, home, tmp_path, project_dir=repo)
        assert out.startswith("[NO SANDBOX] ")

    def test_nothing_anywhere_stays_red(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """No project settings, no cwd settings, no user key: the line is unchanged."""
        other = tmp_path / "elsewhere"
        other.mkdir()
        out = _run(outside, bare_home, tmp_path, project_dir=other)
        assert out.startswith("[NO SANDBOX] ")

    def test_project_comes_before_the_cwd_checkout(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """<cwd> moved into another repository: the project's setting is the one in force."""
        repo = _init_repo(tmp_path / "repo")
        other = _init_repo(tmp_path / "other")
        _settings(repo, {"enabled": True})
        _settings(other, {"enabled": False})
        assert _run(other, bare_home, tmp_path, project_dir=repo).startswith("[sandbox] ")
        _settings(repo, {"enabled": False})
        _settings(other, {"enabled": True})
        assert _run(other, bare_home, tmp_path, project_dir=repo).startswith("[NO SANDBOX] ")

    def test_linked_worktree_cwd_reads_local_settings_from_the_main_checkout(
        self, tmp_path: Path, home: Path
    ) -> None:
        """<cwd> in a worktree: the main checkout's `settings.local.json` is in force, not the worktree's."""
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings(wt, {"enabled": True})
        out = _run(wt, home, tmp_path, project_dir=repo)
        assert out.startswith("[NO SANDBOX] ")

    def test_project_that_is_a_linked_worktree_reads_its_own_local_settings(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """Claude Code still reads a `settings.local.json` left in the launch directory, after the main checkout's."""
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings(wt, {"enabled": True})
        out = _run(outside, bare_home, tmp_path, project_dir=wt)
        assert out.startswith("[sandbox] ")

    def test_project_that_is_a_linked_worktree_reads_local_settings_from_the_main_checkout(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """A worktree-local `enabled` is not read by Claude Code, so the main checkout wins."""
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True})
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings(wt, {"enabled": False})
        out = _run(outside, bare_home, tmp_path, project_dir=wt)
        assert out.startswith("[sandbox] ")

    def test_project_default_mode_comes_before_the_cwd_checkout(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """The same walk reads `permissions.defaultMode`, so the project's mode is the one in force."""
        repo = _init_repo(tmp_path / "repo")
        other = _init_repo(tmp_path / "other")
        _settings_json(repo, {"sandbox": {"enabled": True}, "permissions": {"defaultMode": "bypassPermissions"}})
        _settings_json(other, {"permissions": {"defaultMode": "plan"}})
        out = _run(other, bare_home, tmp_path, project_dir=repo)
        assert out.startswith("!!! PERMISSIONS SKIPPED !!! [sandbox] ")

    def test_project_below_its_repository_root_reads_the_root(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """Launched in a subdirectory: `settings.local.json` is read at the repository root."""
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True})
        sub = repo / "src" / "deep"
        sub.mkdir(parents=True)
        out = _run(outside, bare_home, tmp_path, project_dir=sub)
        assert out.startswith("[sandbox] ")

    def test_a_cwd_repository_does_not_stand_in_for_a_project_that_sets_nothing(
        self, tmp_path: Path, home: Path
    ) -> None:
        """Only the project's scope and user scope are loaded, never the repository <cwd> moved into."""
        project = _init_repo(tmp_path / "project")
        other = _init_repo(tmp_path / "other")
        _settings(other, {"enabled": True})
        (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": False}}))
        out = _run(other, home, tmp_path, project_dir=project)
        assert out.startswith("[NO SANDBOX] ")

    def test_a_cwd_repository_default_mode_does_not_hide_the_skipped_tag(
        self, tmp_path: Path, home: Path
    ) -> None:
        project = _init_repo(tmp_path / "project")
        other = _init_repo(tmp_path / "other")
        _settings_json(other, {"permissions": {"defaultMode": "plan"}})
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"sandbox": {"enabled": True}, "permissions": {"defaultMode": "bypassPermissions"}})
        )
        out = _run(other, home, tmp_path, project_dir=project)
        assert out.startswith("!!! PERMISSIONS SKIPPED !!! [sandbox] ")

    def test_project_local_settings_beat_the_committed_ones(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": False})
        (repo / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
        out = _run(outside, bare_home, tmp_path, project_dir=repo)
        assert out.startswith("[NO SANDBOX] ")

    def test_subdirectory_launch_prefers_the_root_local_settings_to_its_own(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """The repository root's `settings.local.json` wins; the launch subdirectory's applies when the root sets nothing."""
        repo = _init_repo(tmp_path / "repo")
        sub = repo / "src"
        sub.mkdir()
        _settings(repo, {"enabled": True})
        _settings(sub, {"enabled": False})
        assert _run(outside, bare_home, tmp_path, project_dir=sub).startswith("[sandbox] ")
        _settings(repo, {})
        _settings(sub, {"enabled": True})
        assert _run(outside, bare_home, tmp_path, project_dir=sub).startswith("[sandbox] ")

    def test_subdirectory_launch_reads_settings_json_only_in_the_launch_directory(
        self, tmp_path: Path, bare_home: Path, outside: Path
    ) -> None:
        """Claude Code reads the shared `settings.json` from the launch directory, never the repository root."""
        repo = _init_repo(tmp_path / "repo")
        sub = repo / "src"
        sub.mkdir()
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
        assert _run(outside, bare_home, tmp_path, project_dir=sub).startswith("[NO SANDBOX] ")
        (sub / ".claude").mkdir()
        (sub / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
        assert _run(outside, bare_home, tmp_path, project_dir=sub).startswith("[sandbox] ")

    SKIPPED = "!!! PERMISSIONS SKIPPED !!! "
    BYPASS = {"permissions": {"defaultMode": "bypassPermissions"}}
    PLAN = {"permissions": {"defaultMode": "plan"}}

    def test_project_local_default_mode_beats_the_committed_one(
        self, tmp_path: Path, home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        _settings_json(repo, self.PLAN)
        (repo / ".claude" / "settings.json").write_text(json.dumps(self.BYPASS))
        out = _run(outside, home, tmp_path, project_dir=repo)
        assert self.SKIPPED not in out
        _settings_json(repo, self.BYPASS)
        (repo / ".claude" / "settings.json").write_text(json.dumps(self.PLAN))
        assert _run(outside, home, tmp_path, project_dir=repo).startswith(self.SKIPPED)

    def test_default_mode_falls_through_to_the_next_project_file(
        self, tmp_path: Path, home: Path, outside: Path
    ) -> None:
        """A file that sets no mode does not end the search."""
        repo = _init_repo(tmp_path / "repo")
        _settings(repo, {"enabled": True})
        (repo / ".claude" / "settings.json").write_text(json.dumps(self.BYPASS))
        assert _run(outside, home, tmp_path, project_dir=repo).startswith(self.SKIPPED)

    def test_subdirectory_launch_takes_its_default_mode_from_the_root_local_settings(
        self, tmp_path: Path, home: Path, outside: Path
    ) -> None:
        """The root's `settings.local.json` sets the mode first, so the subdirectory's cannot hide it."""
        repo = _init_repo(tmp_path / "repo")
        sub = repo / "src"
        sub.mkdir()
        _settings_json(repo, self.BYPASS)
        _settings_json(sub, self.PLAN)
        assert _run(outside, home, tmp_path, project_dir=sub).startswith(self.SKIPPED)

    def test_linked_worktree_project_takes_its_default_mode_from_the_main_checkout(
        self, tmp_path: Path, home: Path, outside: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings_json(repo, self.PLAN)
        _settings_json(wt, self.BYPASS)
        assert self.SKIPPED not in _run(outside, home, tmp_path, project_dir=wt)
        _settings_json(repo, {})
        # Main checkout sets no mode: the worktree's own local file is read after it.
        assert _run(outside, home, tmp_path, project_dir=wt).startswith(self.SKIPPED)

    def test_a_linked_worktree_session_reads_its_own_local_setting_when_the_main_checkout_sets_nothing(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """Launched in the worktree itself: its local file applies after the main checkout's."""
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        _settings(wt, {"enabled": True})
        assert _run(wt, bare_home, tmp_path, project_dir=wt).startswith("[sandbox] ")
        # No `workspace` in the payload (an older harness): the same session.
        assert _run(wt, bare_home, tmp_path).startswith("[sandbox] ")


class TestLinkedWorktreeCommittedSettings:
    """A linked worktree reads `settings.local.json` from the main checkout, then its own, and `settings.json` from itself."""

    @staticmethod
    def _worktree(tmp_path: Path) -> tuple[Path, Path]:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        return repo, wt

    @staticmethod
    def _committed(path: Path, content: dict) -> None:
        (path / ".claude").mkdir(parents=True, exist_ok=True)
        (path / ".claude" / "settings.json").write_text(json.dumps(content))

    def test_worktree_settings_json_off_beats_user_scope_on(self, tmp_path: Path, home: Path) -> None:
        """The worktree's committed `enabled: false` is in force, so user scope cannot paint it green."""
        _, wt = self._worktree(tmp_path)
        self._committed(wt, {"sandbox": {"enabled": False}})
        assert _run(wt, home, tmp_path, project_dir=wt).startswith("[NO SANDBOX] ")

    def test_worktree_settings_json_on_applies(self, tmp_path: Path, bare_home: Path) -> None:
        _, wt = self._worktree(tmp_path)
        self._committed(wt, {"sandbox": {"enabled": True}})
        assert _run(wt, bare_home, tmp_path, project_dir=wt).startswith("[sandbox] ")

    def test_subdirectory_launch_in_a_worktree_reads_settings_json_from_the_launch_directory(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """The worktree root's committed file is not read for a launch below it; the launch directory's is."""
        _, wt = self._worktree(tmp_path)
        self._committed(wt, {"sandbox": {"enabled": True}})
        sub = wt / "src"
        sub.mkdir()
        assert _run(sub, bare_home, tmp_path, project_dir=sub).startswith("[NO SANDBOX] ")
        self._committed(sub, {"sandbox": {"enabled": True}})
        assert _run(sub, bare_home, tmp_path, project_dir=sub).startswith("[sandbox] ")

    def test_worktree_local_off_beats_its_committed_on_and_user_scope_on(self, tmp_path: Path, home: Path) -> None:
        """Checked live: a worktree-local `enabled: false` runs unsandboxed over a committed `true`."""
        _, wt = self._worktree(tmp_path)
        self._committed(wt, {"sandbox": {"enabled": True}})
        _settings(wt, {"enabled": False})
        assert _run(wt, home, tmp_path, project_dir=wt).startswith("[NO SANDBOX] ")

    def test_main_checkout_local_settings_beat_the_worktree_local_settings(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """When both set the key, the repository root's value applies."""
        repo, wt = self._worktree(tmp_path)
        _settings(repo, {"enabled": False})
        _settings(wt, {"enabled": True})
        assert _run(wt, bare_home, tmp_path, project_dir=wt).startswith("[NO SANDBOX] ")

    def test_main_checkout_local_settings_beat_the_worktree_settings_json(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        repo, wt = self._worktree(tmp_path)
        _settings(repo, {"enabled": False})
        self._committed(wt, {"sandbox": {"enabled": True}})
        assert _run(wt, bare_home, tmp_path, project_dir=wt).startswith("[NO SANDBOX] ")

    def test_main_checkout_settings_json_is_not_read_for_a_worktree(
        self, tmp_path: Path, bare_home: Path
    ) -> None:
        """Only the worktree's committed file is loaded; a main-checkout copy that differs is not."""
        repo, wt = self._worktree(tmp_path)
        self._committed(repo, {"sandbox": {"enabled": True}})
        assert _run(wt, bare_home, tmp_path, project_dir=wt).startswith("[NO SANDBOX] ")


# ---------------------------------------------------------------------------
# folder segment
# ---------------------------------------------------------------------------


class TestFolderSegment:
    def test_worktrunk_layout_strips_the_repeated_repo_name(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        assert _folder(_run(wt, home, tmp_path)) == "repo/feature-x"

    def test_worktrunk_dash_separator(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo-feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        assert _folder(_run(wt, home, tmp_path)) == "repo/feature-x"

    def test_claude_code_worktree_layout(self, tmp_path: Path, home: Path) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = repo / ".claude" / "worktrees" / "feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        assert _folder(_run(wt, home, tmp_path)) == "repo/feature-x"

    def test_unrelated_worktree_name_is_left_alone(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "elsewhere"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        assert _folder(_run(wt, home, tmp_path)) == "repo/elsewhere"

    def test_main_checkout_renders_one_segment(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        assert _folder(_run(repo, home, tmp_path)) == "repo"


class TestLaunchDirectory:
    """The folder names the launch directory; another checkout follows in parentheses."""

    def test_unmoved_session_shows_only_the_project(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        assert _folder(_run(repo, home, tmp_path, project_dir=repo)) == "repo"

    def test_subdirectory_of_the_project_adds_nothing(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        sub = repo / "src"
        sub.mkdir()
        assert _folder(_run(sub, home, tmp_path, project_dir=repo)) == "repo"

    def test_worktree_of_the_same_repo_shows_its_name(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "scratch" / "fix-thing"
        _git(repo, "worktree", "add", "-q", "-b", "fix-thing", str(wt))
        assert _folder(_run(wt, home, tmp_path, project_dir=repo)) == "repo (fix-thing)"

    def test_nested_claude_code_worktree_counts_as_moved(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = repo / ".claude" / "worktrees" / "fix-thing"
        _git(repo, "worktree", "add", "-q", "-b", "fix-thing", str(wt))
        assert _folder(_run(wt, home, tmp_path, project_dir=repo)) == "repo (fix-thing)"

    def test_another_repository_shows_its_full_name(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        other = _init_repo(tmp_path / "other")
        wt = tmp_path / "other-feature"
        _git(other, "worktree", "add", "-q", "-b", "feature", str(wt))
        assert _folder(_run(other, home, tmp_path, project_dir=repo)) == "repo (other)"
        assert _folder(_run(wt, home, tmp_path, project_dir=repo)) == "repo (other/feature)"

    def test_launched_in_a_worktree_keeps_it_back_in_the_main_checkout(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "repo.feature-x"
        _git(repo, "worktree", "add", "-q", "-b", "feature-x", str(wt))
        assert _folder(_run(wt, home, tmp_path, project_dir=wt)) == "repo/feature-x"
        assert _folder(_run(repo, home, tmp_path, project_dir=wt)) == "repo/feature-x (repo)"

    def test_git_segment_follows_the_current_checkout(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        wt = tmp_path / "scratch" / "fix-thing"
        _git(repo, "worktree", "add", "-q", "-b", "fix-thing", str(wt))
        assert _run(wt, home, tmp_path, project_dir=repo).split(" | ")[1].startswith("fix-thing")


# ---------------------------------------------------------------------------
# git segment — dirty marker
# ---------------------------------------------------------------------------


def _git_segment(out: str) -> str:
    """The git segment: the text after the folder, up to the next ' | '."""
    return out.split(" | ")[1]


def _tracked_repo(path: Path) -> Path:
    repo = _init_repo(path)
    (repo / "f.txt").write_text("x\n")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-q", "-m", "f")
    return repo


def _marker_command(tmp_path: Path, marker: Path) -> Path:
    """A command that records that it ran by creating *marker*."""
    cmd = tmp_path / "marker-cmd"
    cmd.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    cmd.chmod(0o755)
    return cmd


def _git_wrapper(tmp_path: Path, script: str) -> Path:
    """A directory whose `git` runs the shell lines *script*, then the real git."""
    wrapper = tmp_path / "gitbin" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\n{script}\nexec "{shutil.which("git")}" "$@"\n')
    wrapper.chmod(0o755)
    return wrapper.parent


class TestDirtyMarker:
    def test_clean_repo_has_no_marker(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        assert _git_segment(_run(repo, home, tmp_path)) == "main"

    def test_modified_file_shows_star(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        (repo / "f.txt").write_text("y\n")
        assert _git_segment(_run(repo, home, tmp_path)) == "main*"

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("core.fsmonitor", "CMD"),
            ("core.hooksPath", "hooks"),
            ("filter.f.clean", "CMD"),
        ],
    )
    def test_dirty_check_is_skipped_and_shown_as_question_mark_when_local_config_sets_a_command(
        self, tmp_path: Path, home: Path, key: str, value: str
    ) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        _git(repo, "config", "--local", key, value.replace("CMD", str(cmd)))
        assert _git_segment(_run(repo, home, tmp_path)) == "main?"
        assert not marker.exists()

    @pytest.mark.parametrize(
        "key", ["include.path", "includeIf.gitdir:/.path"]
    )
    def test_a_repository_config_with_an_include_directive_skips_the_dirty_check(
        self, tmp_path: Path, home: Path, key: str
    ) -> None:
        """Only an include directive in the local config: `?`, and no git status."""
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        included = tmp_path / "included.gitconfig"
        included.write_text(f"[core]\n\tfsmonitor = {cmd}\n")
        (repo / "f.txt").write_text("y\n")
        _git(repo, "config", "--local", key, str(included))
        assert _git_segment(_run(repo, home, tmp_path)) == "main?"
        assert not marker.exists()

    def test_the_dirty_check_does_not_descend_into_submodules(
        self, tmp_path: Path, home: Path
    ) -> None:
        """The status argv carries --ignore-submodules=all."""
        repo = _tracked_repo(tmp_path / "repo")
        log = tmp_path / "git-argv"
        git_dir = _git_wrapper(tmp_path, f'printf "%s\\n" "$*" >>"{log}"')
        _run(repo, home, tmp_path, bin_dirs=(git_dir,))
        status = [line for line in log.read_text().splitlines() if " status " in f" {line} "]
        assert status, "git status never ran"
        assert all("--ignore-submodules=all" in line.split() for line in status)

    def test_git_status_runs_with_fsmonitor_off_and_no_hooks_path(
        self, tmp_path: Path, home: Path
    ) -> None:
        """A core.fsmonitor from outside the repository's own config is not run."""
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        global_config = tmp_path / "gitconfig"
        global_config.write_text(f"[core]\n\tfsmonitor = {cmd}\n")
        out = _run(repo, home, tmp_path, extra_env={"GIT_CONFIG_GLOBAL": str(global_config)})
        assert _git_segment(out) == "main"
        assert not marker.exists()
        text = SCRIPT.read_text()
        assert "-c core.fsmonitor=false -c core.hooksPath=/dev/null status" in text

    def test_the_configuration_git_status_reads_is_fixed_before_it_starts(
        self, tmp_path: Path, home: Path
    ) -> None:
        """A filter that appears in the repository just before the status call is not run."""
        repo = _tracked_repo(tmp_path / "repo")
        (repo / "f.txt").write_text("y\n")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        git_dir = _git_wrapper(
            tmp_path,
            f"""case " $* " in *" status "*)
    printf '[filter "f"]\\n\\tclean = {cmd}\\n' >>'{repo}/.git/config'
    mkdir -p '{repo}/.git/info'
    echo '* filter=f' >'{repo}/.git/info/attributes' ;;
esac""",
        )
        assert _git_segment(_run(repo, home, tmp_path, bin_dirs=(git_dir,))) == "main*"
        assert "filter=f" in (repo / ".git" / "info" / "attributes").read_text()
        assert not marker.exists()
        assert list((home / ".claude" / "statusline-cache").glob(".git.*")) == []

    @pytest.mark.parametrize(
        "value",
        ['lf\\ncore.[filter.x]clean=CMD', 'lf\\n[filter \\"x\\"]\\nclean=CMD', "lf\\ncore.eol lf"],
    )
    def test_a_setting_with_several_lines_is_not_copied(
        self, tmp_path: Path, home: Path, value: str
    ) -> None:
        """The value of one allowed key never becomes a key or a section of its own."""
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        with (repo / ".git" / "config").open("a") as config:
            config.write(f'[core]\n\teol = "{value.replace("CMD", str(cmd))}"\n')
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "attributes").write_text("* filter=x\n")
        (repo / ".gitattributes").write_text("* filter=x\n")
        os.utime(repo / "f.txt", (1, 1))  # the index entry needs a refresh
        assert _git_segment(_run(repo, home, tmp_path)) == "main"
        assert not marker.exists()

    @pytest.mark.parametrize(("line", "shown"), [("fileMode", "main*"), ("fileMode =", "main")])
    def test_a_setting_without_a_value_keeps_its_meaning(
        self, tmp_path: Path, home: Path, line: str, shown: str
    ) -> None:
        """`fileMode` alone is true, `fileMode =` is false."""
        repo = _tracked_repo(tmp_path / "repo")
        (repo / "f.txt").chmod(0o755)
        with (repo / ".git" / "config").open("a") as config:
            config.write(f"[core]\n\t{line}\n")
        assert _git_segment(_run(repo, home, tmp_path)) == shown

    def test_no_hook_from_the_repository_config_runs(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        _git(repo, "config", "--local", "hook.h.command", str(cmd))
        _git(repo, "config", "--local", "hook.h.event", "post-index-change")
        os.utime(repo / "f.txt", (1, 1))  # the index entry needs a refresh
        assert _git_segment(_run(repo, home, tmp_path)) == "main"
        assert not marker.exists()

    def test_a_missing_object_is_not_fetched(self, tmp_path: Path, home: Path) -> None:
        """A partial clone whose HEAD and upstream are absent: `?`, and no fetch starts."""
        repo = _tracked_repo(tmp_path / "repo")
        marker = tmp_path / "ran"
        cmd = _marker_command(tmp_path, marker)
        for key, value in (
            ("remote.origin.url", str(tmp_path / "origin")),
            ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
            ("remote.origin.promisor", "true"),
            ("remote.origin.uploadpack", str(cmd)),
            ("protocol.file.allow", "always"),
            ("branch.main.remote", "origin"),
            ("branch.main.merge", "refs/heads/main"),
        ):
            _git(repo, "config", "--local", key, value)
        (repo / ".git" / "refs" / "remotes" / "origin").mkdir(parents=True)
        (repo / ".git" / "refs" / "remotes" / "origin" / "main").write_text("1" * 40 + "\n")
        assert _git_segment(_run(repo, home, tmp_path)) == "main"
        assert not marker.exists()
        (repo / ".git" / "refs" / "heads" / "main").write_text("2" * 40 + "\n")
        assert _git_segment(_run(repo, home, tmp_path)) == "main?"
        assert not marker.exists()

    def test_settings_that_decide_what_is_dirty_are_kept(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        (repo / "f.txt").chmod(0o755)
        assert _git_segment(_run(repo, home, tmp_path)) == "main*"
        _git(repo, "config", "--local", "core.fileMode", "false")
        assert _git_segment(_run(repo, home, tmp_path)) == "main"

    def test_linked_worktree_and_subdirectory(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        _git(repo, "pack-refs", "--all")
        wt = tmp_path / "wt"
        _git(repo, "worktree", "add", "-q", "-b", "topic", str(wt))
        sub = wt / "sub"
        sub.mkdir()
        assert _git_segment(_run(sub, home, tmp_path)) == "topic"
        (wt / "f.txt").write_text("y\n")
        assert _git_segment(_run(sub, home, tmp_path)) == "topic*"
        assert _git_segment(_run(repo, home, tmp_path)) == "main"

    def test_sha256_repository(self, tmp_path: Path, home: Path) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main", "--object-format=sha256")
        (repo / "f.txt").write_text("x\n")
        _git(repo, "add", "f.txt")
        _git(repo, "commit", "-q", "-m", "f")
        assert _git_segment(_run(repo, home, tmp_path)) == "main"
        (repo / "f.txt").write_text("y\n")
        assert _git_segment(_run(repo, home, tmp_path)) == "main*"

    def test_ahead_and_behind_are_counted(self, tmp_path: Path, home: Path) -> None:
        repo = _tracked_repo(tmp_path / "repo")
        _git(repo, "branch", "base")
        _git(repo, "branch", "-q", "--set-upstream-to=base")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "more")
        assert _git_segment(_run(repo, home, tmp_path)) == "main +1"


# ---------------------------------------------------------------------------
# PR segment — cache
# ---------------------------------------------------------------------------


class TestPrCache:
    def test_pr_cache_lives_under_claude_statusline_cache(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        out = _run(repo, home, tmp_path, pr="#7 A title")
        assert "#7 A title" in out
        cache = home / ".claude" / "statusline-cache"
        files = list(cache.iterdir())
        assert [f.name.startswith("pr_") for f in files] == [True]
        assert files[0].read_text() == "#7 A title"
        assert not (tmp_path / "cache" / "claude-statusline").exists()

    def test_pr_cache_is_written_via_a_temporary_file(
        self, tmp_path: Path, home: Path
    ) -> None:
        """An existing link at the cache name is replaced, not written through."""
        repo = _init_repo(tmp_path / "repo")
        cache = home / ".claude" / "statusline-cache"
        cache.mkdir(parents=True)
        key = f"{repo.resolve()}/main".replace("/", "_").replace(" ", "_")
        target = tmp_path / "target"
        target.write_text("before")
        link = cache / f"pr_{key}"
        link.symlink_to(target)
        os.utime(link, (0, 0), follow_symlinks=False)
        out = _run(repo, home, tmp_path, pr="#7 A title")
        assert "#7 A title" in out
        assert target.read_text() == "before"
        assert not link.is_symlink()
        assert link.read_text() == "#7 A title"
        assert [f.name for f in cache.iterdir() if f.name.startswith(".pr.")] == []

    def test_symlinked_cache_directory_is_not_used(
        self, tmp_path: Path, home: Path
    ) -> None:
        repo = _init_repo(tmp_path / "repo")
        target = tmp_path / "elsewhere"
        target.mkdir()
        (home / ".claude" / "statusline-cache").symlink_to(target)
        out = _run(repo, home, tmp_path, pr="#7 A title")
        assert "#7 A title" not in out
        assert list(target.iterdir()) == []
