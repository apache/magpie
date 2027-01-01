# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Where agent-iso.sh takes the commands it runs from.

The agent, git and node are resolved like the script's other commands: the
first match on PATH that is not in a directory the session can write. `env` is
named by its path.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from .iso_testbed import SCRIPT, SOURCE, executable, fake_bin, fake_home

GIT = shutil.which("git") or "git"
SHELLS = [
    pytest.param(shell, id=name)
    for name, shell in (
        ("bash", shutil.which("bash")),
        ("system-bash", "/bin/bash"),
        ("zsh", shutil.which("zsh")),
    )
    if shell and Path(shell).exists()
]
#: `sh` alone resolves nothing on PATH here, so the fake CLIs use builtins only.
REPORT = '#!/bin/sh\necho "RAN:$0"\nfor a in "$@"; do echo "ARG:$a"; done\n'


def _marker(path: Path, marker: Path) -> Path:
    """A command that records that it ran."""
    return executable(path, f"#!/bin/sh\n: > '{marker}'\n")


def _launch(
    shell: str,
    cwd: Path,
    home: Path,
    path: list[Path | str],
    command: str = "claude-iso",
    script: Path = SCRIPT,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Source the launcher in `shell`, in `cwd`, and run `command`."""
    return subprocess.run(
        [shell, "-c", f'source "{script}"\n{command}\necho "RC=$?"\n'],
        env={"PATH": ":".join(map(str, path)), "HOME": str(home), "TERM": "xterm", **(extra_env or {})},
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    subprocess.run([GIT, "init", "-q", str(tmp_path)], check=True)
    return tmp_path


@pytest.fixture
def planted(checkout: Path) -> Path:
    """A PATH directory inside the checkout, as an active virtualenv's."""
    bindir = checkout / ".venv" / "bin"
    bindir.mkdir(parents=True)
    return bindir


# ------------------------------------------------------------ the agent ---


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("below", ["", "src/deep"])
def test_an_agent_in_the_checkout_is_passed_over_for_the_next_one(
    checkout: Path, planted: Path, tmp_path: Path, shell: str, below: str
) -> None:
    marker = tmp_path / "planted-ran"
    _marker(planted / "claude", marker)
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    launch = checkout / below
    launch.mkdir(parents=True, exist_ok=True)
    res = _launch(shell, launch, fake_home(tmp_path), [planted, agent.parent, "/usr/bin", "/bin"])
    assert f"RAN:{agent}" in res.stdout, res.stderr
    assert "RC=0" in res.stdout
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("entry", ["absolute", "relative", "empty", "two slashes"])
def test_an_agent_found_only_in_the_checkout_stops_the_launch(
    checkout: Path, planted: Path, tmp_path: Path, shell: str, entry: str
) -> None:
    marker = tmp_path / "planted-ran"
    where, directory = {
        "absolute": (planted, str(planted)),
        "relative": (planted, ".venv/bin"),
        "empty": (checkout, ""),
        "two slashes": (planted, f"/{planted}"),
    }[entry]
    _marker(where / "claude", marker)
    res = _launch(shell, checkout, fake_home(tmp_path), [directory, "/usr/bin", "/bin"])
    assert "RC=126" in res.stdout, res.stderr
    assert "claude-iso: not running " in res.stderr
    assert os.path.realpath(where) in os.path.realpath(res.stderr.split("not running ")[1].split(": it is")[0])
    assert "Install 'claude' outside those" in res.stderr
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_an_agent_in_a_temporary_directory_or_the_cache_stops_the_launch(tmp_path: Path, shell: str) -> None:
    home = fake_home(tmp_path)
    marker = tmp_path / "planted-ran"
    scratch = home / "scratch"
    for where in (scratch, home / ".cache" / "bin"):
        _marker(where / "claude", marker)
        res = _launch(shell, tmp_path, home, [where, "/usr/bin", "/bin"], extra_env={"TMPDIR": str(scratch)})
        assert "RC=126" in res.stdout, res.stderr
        assert f"not running {where}/claude" in res.stderr
    # The script as shipped also knows the system's own temporary directories.
    if any(str(tmp_path.resolve()).startswith(d) for d in ("/tmp/", "/private/tmp/", "/private/var/folders/")):
        agent = executable(fake_bin(tmp_path) / "claude", REPORT)
        res = _launch(shell, tmp_path, home, [agent.parent, "/usr/bin", "/bin"], script=SOURCE)
        assert "RC=126" in res.stdout, res.stderr
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "directory",
    [
        ".local/bin",
        ".claude/local",
        ".npm-global/bin",
        ".nvm/versions/node/v24.1.0/bin",
        ".local/state/fnm_multishells/123_456/bin",
        ".volta/bin",
        ".local/share/mise/shims",
        ".bun/bin",
    ],
)
def test_an_agent_in_an_ordinary_install_location_runs(tmp_path: Path, shell: str, directory: str) -> None:
    home = fake_home(tmp_path)
    agent = executable(home / directory / "claude", REPORT)
    project = home / "code" / "project"
    project.mkdir(parents=True)
    res = _launch(shell, project, home, [agent.parent, "/usr/bin", "/bin"])
    assert f"RAN:{agent}" in res.stdout, res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_a_shim_is_called_by_its_own_name(tmp_path: Path, shell: str) -> None:
    """mise and volta link every command to one program that acts by its name."""
    home = fake_home(tmp_path)
    program = executable(home / "opt" / "mise", REPORT)
    shims = home / ".local" / "share" / "mise" / "shims"
    shims.mkdir(parents=True)
    (shims / "claude").symlink_to(program)
    res = _launch(shell, tmp_path, home, [shims, "/usr/bin", "/bin"])
    assert f"RAN:{shims / 'claude'}" in res.stdout, res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_a_link_counts_by_where_it_is_and_by_where_it_leads(
    checkout: Path, planted: Path, tmp_path: Path, shell: str
) -> None:
    home = fake_home(tmp_path)
    marker = tmp_path / "planted-ran"
    ordinary = executable(home / "opt" / "other", REPORT)
    links = home / "links"
    links.mkdir()
    # Relative, through a second link, to a file in the checkout.
    (links / "claude").symlink_to("hop")
    (links / "hop").symlink_to(_marker(checkout / "tool", marker))
    (planted / "claude").symlink_to(ordinary)
    for directory in (links, planted):
        res = _launch(shell, checkout, home, [directory, "/usr/bin", "/bin"])
        assert "RC=126" in res.stdout, res.stderr
        assert "RAN:" not in res.stdout
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_a_working_directory_spelled_with_two_leading_slashes_is_still_in_the_checkout(
    checkout: Path, tmp_path: Path, shell: str
) -> None:
    """bash keeps both slashes of `cd //path`; the directory and those above it must still be refused."""
    marker = tmp_path / "planted-ran"
    _marker(checkout / "claude", marker)
    launch = checkout / "src" / "deep"
    launch.mkdir(parents=True)
    command = f'cd "/{launch}" && claude-iso'
    res = _launch(shell, checkout, fake_home(tmp_path), [checkout, "/usr/bin", "/bin"], command=command)
    assert "RC=126" in res.stdout, res.stderr
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_a_renamed_parent_of_the_working_directory_is_listed_by_its_new_name(tmp_path: Path, shell: str) -> None:
    if shell.endswith("zsh"):
        pytest.skip("zsh resolves from its own $PWD, which a rename leaves stale")
    place = tmp_path / "place"
    (place / "deep").mkdir(parents=True)
    moved = tmp_path / "moved"
    mv = Path(shutil.which("mv") or "mv").parent
    command = f'mv "{place}" "{moved}"\n_agent_iso_writable_dirs ""'
    res = _launch(shell, place / "deep", fake_home(tmp_path), [mv, "/usr/bin", "/bin"], command=command)
    assert str((moved / "deep").resolve()) in res.stdout.splitlines(), res.stderr


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("pwd", ["", "PWD=some/thing; "], ids=["absolute", "relative"])
def test_a_launch_from_a_deleted_directory_still_ends(tmp_path: Path, shell: str, pwd: str) -> None:
    """The listing ends, with the chain above the directory when `$PWD` still names it."""
    gone = tmp_path / "work" / "gone"
    gone.mkdir(parents=True)
    tools = [Path(found).parent for name in ("rmdir", "head") if (found := shutil.which(name))]
    command = f'rmdir "{gone}" && {{ {pwd}_agent_iso_writable_dirs ""; echo DONE; }} | head -50'
    res = _launch(shell, gone, fake_home(tmp_path), [*tools, "/usr/bin", "/bin"], command=command)
    lines = res.stdout.splitlines()
    assert "DONE" in lines, res.stderr
    assert pwd or str(tmp_path / "work") in lines


@pytest.mark.parametrize("shell", SHELLS)
def test_a_missing_directory_in_the_checkout_comes_last_whatever_its_leading_slashes(
    checkout: Path, tmp_path: Path, shell: str
) -> None:
    """A directory the session can still create is untrusted, however its path starts."""
    agent = executable(fake_bin(tmp_path) / "claude", '#!/bin/sh\necho "PATH:$PATH"\n')
    entry = f"//{checkout / 'newbin'}"
    res = _launch(shell, checkout, fake_home(tmp_path), [agent.parent, entry, "/usr/bin", "/bin"])
    assert "RC=0" in res.stdout, res.stderr
    entries = next(line for line in res.stdout.splitlines() if line.startswith("PATH:"))[len("PATH:") :].split(":")
    assert entries.index("/usr/bin") < entries.index(entry)


@pytest.mark.parametrize("shell", SHELLS)
def test_a_temporary_directory_spelled_with_two_leading_slashes_is_still_one(
    checkout: Path, tmp_path: Path, shell: str
) -> None:
    home = fake_home(tmp_path)
    marker = tmp_path / "planted-ran"
    place = home / "place"
    _marker(place / "claude", marker)
    res = _launch(shell, checkout, home, [place, "/usr/bin", "/bin"], extra_env={"TMPDIR": f"/{place}"})
    assert "RC=126" in res.stdout, res.stderr
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_started_in_the_home_directory_the_agent_there_runs_with_a_warning(
    tmp_path: Path, shell: str
) -> None:
    """A session started in home can write ~/.local/bin, where installers put the agent."""
    home = fake_home(tmp_path)
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    res = _launch(shell, home, home, [agent.parent, "/usr/bin", "/bin"])
    assert f"RAN:{agent}" in res.stdout, res.stderr
    assert f"warning: running {agent}" in res.stderr
    assert "project directory" in res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_started_in_the_home_directory_another_install_comes_first(tmp_path: Path, shell: str) -> None:
    home = fake_home(tmp_path)
    executable(fake_bin(tmp_path) / "claude", REPORT)
    outside = executable(tmp_path / "system" / "claude", REPORT)
    res = _launch(shell, home, home, [fake_bin(tmp_path), outside.parent, "/usr/bin", "/bin"])
    assert f"RAN:{outside}" in res.stdout, res.stderr
    assert "warning: running" not in res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_started_in_the_home_directory_a_cache_is_still_refused(tmp_path: Path, shell: str) -> None:
    home = fake_home(tmp_path)
    cached = executable(home / ".cache" / "bin" / "claude", REPORT)
    res = _launch(shell, home, home, [cached.parent, "/usr/bin", "/bin"])
    assert "RC=126" in res.stdout
    assert f"not running {cached}" in res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_the_home_walk_ends_for_a_relative_home(tmp_path: Path, shell: str) -> None:
    """The walk ends for a `HOME` that is not absolute; `_launch` times out on one that does not."""
    command = 'HOME=no/such/home; _agent_iso_holds_home "$PWD"'
    res = _launch(shell, tmp_path, fake_home(tmp_path), ["/usr/bin", "/bin"], command=command)
    # zsh resolves the relative path against the working directory, which then holds it.
    expected = "RC=0" if shell.endswith("zsh") else "RC=1"
    assert expected in res.stdout.splitlines(), res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_an_agent_named_by_its_path_is_run_as_given(tmp_path: Path, shell: str) -> None:
    agent = executable(tmp_path / "build" / "my-agent", REPORT)
    res = _launch(shell, tmp_path, fake_home(tmp_path), ["/usr/bin", "/bin"], command=f"agent-iso {agent}")
    assert f"RAN:{agent}" in res.stdout, res.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_a_missing_agent_is_still_reported_as_missing(tmp_path: Path, shell: str) -> None:
    res = _launch(shell, tmp_path, fake_home(tmp_path), ["/usr/bin", "/bin"], command="agent-iso no-such-agent")
    assert "RC=127" in res.stdout
    assert "'no-such-agent' not found on PATH" in res.stderr


# ------------------------------------------------- git, env and the rest ---


def _allow_read(res: subprocess.CompletedProcess[str]) -> list[str]:
    args = [line[4:] for line in res.stdout.splitlines() if line.startswith("ARG:")]
    if "--settings" not in args:
        return []
    return json.loads(args[args.index("--settings") + 1])["sandbox"]["filesystem"]["allowRead"]


@pytest.mark.parametrize("shell", SHELLS)
def test_the_commands_of_a_launch_never_come_from_the_checkout(
    checkout: Path, planted: Path, tmp_path: Path, shell: str
) -> None:
    marker = tmp_path / "planted-ran"
    for name in ("git", "env", "dirname", "basename", "readlink", "realpath"):
        _marker(planted / name, marker)
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    path = [planted, agent.parent, Path(GIT).parent, "/usr/bin", "/bin"]
    res = _launch(shell, checkout, fake_home(tmp_path), path, command="claude-iso --worktree")
    assert f"RAN:{agent}" in res.stdout, res.stderr
    assert [os.path.realpath(p) for p in _allow_read(res)] == [os.path.realpath(checkout)]
    assert not marker.exists()


def test_the_commands_of_a_direct_launch_never_come_from_the_checkout(
    checkout: Path, planted: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "planted-ran"
    for name in ("git", "env", "dirname", "basename"):
        _marker(planted / name, marker)
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    res = subprocess.run(
        ["/bin/bash", str(SCRIPT), "-w"],
        env={
            "PATH": f"{planted}:{agent.parent}:{Path(GIT).parent}:/usr/bin:/bin",
            "HOME": str(fake_home(tmp_path)),
        },
        cwd=checkout,
        capture_output=True,
        text=True,
        check=False,
    )
    assert f"RAN:{agent}" in res.stdout, res.stderr
    assert _allow_read(res)
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_git_found_only_in_the_checkout_stops_the_launch(
    checkout: Path, planted: Path, tmp_path: Path, shell: str
) -> None:
    marker = tmp_path / "planted-ran"
    _marker(planted / "git", marker)
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    res = _launch(shell, checkout, fake_home(tmp_path), [planted, agent.parent])
    assert "RC=126" in res.stdout, res.stderr
    assert f"not running {planted}/git" in res.stderr
    assert "RAN:" not in res.stdout
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_without_any_git_the_agent_starts_without_the_grant(checkout: Path, tmp_path: Path, shell: str) -> None:
    agent = executable(fake_bin(tmp_path) / "claude", REPORT)
    res = _launch(shell, checkout, fake_home(tmp_path), [agent.parent])
    assert f"RAN:{agent}" in res.stdout, res.stderr
    assert _allow_read(res) == []


# ------------------------------------------------------------ Goose's node ---


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("fallback", [True, False])
def test_node_for_goose_never_comes_from_the_checkout(
    checkout: Path, planted: Path, tmp_path: Path, shell: str, fallback: bool
) -> None:
    home = fake_home(tmp_path)
    marker = tmp_path / "planted-ran"
    _marker(planted / "node", marker)
    goose = executable(fake_bin(tmp_path) / "goose", REPORT)
    launch = home / "plugin" / "tools" / "agent-isolation" / "goose" / "launch.ts"
    launch.parent.mkdir(parents=True)
    launch.write_text("")
    node = home / "node" / "bin" / "node"
    if fallback:
        executable(node, REPORT)
    res = _launch(
        shell,
        checkout,
        home,
        [planted, goose.parent, node.parent, "/usr/bin", "/bin"] if fallback else [planted, goose.parent],
        command="goose-iso session",
        extra_env={"MAGPIE_GOOSE_PLUGIN": str(home / "plugin")},
    )
    if fallback:
        assert f"RAN:{node}\nARG:{launch}\nARG:{goose}\nARG:session" in res.stdout, res.stderr
    else:
        assert "RC=126" in res.stdout
        assert f"goose-iso: not running {planted}/node" in res.stderr
    assert not marker.exists()
