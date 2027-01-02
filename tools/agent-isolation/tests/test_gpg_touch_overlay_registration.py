# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Which processes gpg-touch-overlay.sh signals, and which python3 it runs.

A registration names two pids. The script signals the watcher only when both
are valid and `ps` shows that process to be its own watcher. Every pid here is
either never signalled for real, `kill` and `ps` being replaced by functions
that record and answer, or belongs to a child process the test started.
"""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from .iso_testbed import executable, fake_home, without_system_temp

SOURCE = Path(__file__).parent.parent / "gpg-touch-overlay.sh"
#: The first line of the script's own dispatch: what follows it runs a mode.
_DISPATCH = '_name="${0##*/}"\n'
_PS = '_ps() { command -p ps "$@"; }\n'
#: How the perl that reads all registrations asks about a pid.
_PERL_KILL = '$_[0] < 2 ? "gone" : kill(0, $_[0]) ? "live" : $! == 1 ? "denied" : "gone"'
BASHES = [
    pytest.param(shell, id=name)
    for name, shell in (("bash", "bash"), ("system-bash", "/bin/bash"))
    if shell == "bash" or Path(shell).exists()
]


def _env(runtime: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith(("GIT_", "MAGPIE_GPG"))}
    return {
        **env,
        "XDG_RUNTIME_DIR": str(runtime),
        "MAGPIE_GPG_TOUCH_GPG": "/nonexistent/gpg",
        "MAGPIE_GPG_TOUCH_ASSUME_GUI": "1",
        "MAGPIE_GPG_TOUCH_OVERLAY": "true",
        **extra,
    }


def _owners(runtime: Path) -> Path:
    owners = runtime / "magpie-gpg-touch" / "owners"
    owners.mkdir(parents=True, exist_ok=True)
    return owners


def _run_with_stubs(
    tmp_path: Path, shell: str, body: str, ps: str, alive: str = "return 0", **extra: str
) -> list[str]:
    """Run `body` among the script's functions; returns the signals it sent.

    `kill` records its arguments and signals nothing; `kill -0` runs `alive`.
    `ps` is the body of the function that answers for the system's ps.
    The script's perl gets the same answer about every pid.
    """
    signals = tmp_path / "signals"
    signals.write_text("")
    text = SOURCE.read_text()
    assert text.count(_DISPATCH) == 1 and text.count(_PS) == 1
    assert text.count(_PERL_KILL) == 1
    state = "denied" if "not permitted" in alive else {"return 0": "live", "return 1": "gone"}[alive]
    script = tmp_path / "gpg-touch-overlay.sh"
    script.write_text(
        text.split(_DISPATCH)[0]
        .replace(_PS, f"_ps() {{ {ps}\n}}\n")
        .replace(_PERL_KILL, f'$_[0] < 2 ? "gone" : "{state}"')
        + f"""kill() {{
    [[ $1 == -0 ]] && {{ {alive}
    }}
    printf '%s\\n' "$*" >>{str(signals)!r}
}}
{body}
"""
    )
    res = subprocess.run(
        [shell, str(script)],
        input=json.dumps({"session_id": "one", "tool_use_id": "t"}),
        env=_env(tmp_path, **extra),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    assert not res.stderr
    return signals.read_text().splitlines()


#: What ps shows for a watcher of the script under test, at each stage of its start.
OWN_WATCHER = 'printf \'%5s %s\\n\' "$EUID" "bash $SELF _watch"'


@pytest.mark.parametrize("shell", BASHES)
@pytest.mark.parametrize("field", ["owner", "watcher"])
@pytest.mark.parametrize(
    "value",
    ["0", "1", "-1", "-4242", "+4242", "04242", "0x10", "4242x", "4242;4243", "*", "4294967295", "4294967297",
     "18446744073709551617", "%1", "a[0]"],
)
def test_a_registration_with_an_invalid_pid_signals_nothing_and_is_removed(
    tmp_path: Path, shell: str, field: str, value: str
) -> None:
    fields = {"owner": "4242", "watcher": "4243", field: value}
    for mode in ("disarm", "_sweep_owners"):
        registration = _owners(tmp_path) / "s-one.t"
        registration.write_text(f"{fields['owner']} {fields['watcher']}\n")
        # Every pid reads as a dead owner's, and ps vouches for all of them.
        sent = _run_with_stubs(tmp_path, shell, mode, OWN_WATCHER, alive="return 1")
        assert sent == []
        assert not registration.exists()


@pytest.mark.parametrize("shell", BASHES)
@pytest.mark.parametrize("content", ["", "\n", "4242\n", "4242 \n", "4242 4243"])
def test_an_incomplete_registration_signals_nothing_and_is_removed(tmp_path: Path, shell: str, content: str) -> None:
    registration = _owners(tmp_path) / "s-one.t"
    registration.write_text(content)
    assert _run_with_stubs(tmp_path, shell, "disarm", OWN_WATCHER) == []
    assert not registration.exists()


@pytest.mark.parametrize("shell", BASHES)
@pytest.mark.parametrize("before", ["bash", "/usr/bin/env bash", "setsid", "perl -e use POSIX qw(setsid); --"])
def test_the_scripts_own_watcher_is_signalled(tmp_path: Path, shell: str, before: str) -> None:
    registration = _owners(tmp_path) / "s-one.t"
    registration.write_text("4242 4243\n")
    ps = f'printf \'%5s %s\\n\' "$EUID" "{before} $SELF _watch"'
    assert _run_with_stubs(tmp_path, shell, "disarm", ps) == ["-- -4243 4243"]
    assert not registration.exists()


@pytest.mark.parametrize("shell", BASHES)
@pytest.mark.parametrize(
    "ps",
    [
        pytest.param('echo "$EUID sleep 30"', id="another-program"),
        pytest.param('echo "$EUID bash /elsewhere/gpg-touch-overlay.sh _watch"', id="another-script"),
        pytest.param('echo "$EUID bash $SELF arm"', id="another-mode"),
        pytest.param('echo "$EUID vi $SELF _watch notes"', id="more-arguments"),
        pytest.param('echo "$((EUID + 1)) bash $SELF _watch"', id="another-user"),
        pytest.param("return 1", id="gone"),
        pytest.param("echo denied >&2; return 126", id="ps-denied"),
        pytest.param("return 127", id="no-ps"),
    ],
)
def test_a_process_not_known_to_be_the_watcher_is_not_signalled(tmp_path: Path, shell: str, ps: str) -> None:
    registration = _owners(tmp_path) / "s-one.t"
    for mode, alive in (("disarm", "return 0"), ("_sweep_owners", "return 1")):
        registration.write_text("4242 4243\n")
        assert _run_with_stubs(tmp_path, shell, mode, ps, alive=alive) == []
        assert not registration.exists()


@pytest.mark.parametrize("shell", BASHES)
def test_an_owner_that_may_not_be_signalled_is_not_a_dead_one(tmp_path: Path, shell: str) -> None:
    """Inside a sandbox every other process answers "not permitted"."""
    registration = _owners(tmp_path) / "s-one.t"
    registration.write_text("4242 4243\n")
    denied = "echo 'kill: (4242) - Operation not permitted' >&2; return 1"
    assert _run_with_stubs(tmp_path, shell, "_sweep_owners", OWN_WATCHER, alive=denied) == []
    assert registration.exists()


def test_a_live_owner_that_may_not_be_signalled_stays(tmp_path: Path) -> None:
    """The same with nothing stood in for: a process of another user's."""
    for pid in range(2, 2000):
        try:
            os.kill(pid, 0)
        except PermissionError:
            break
        except ProcessLookupError:
            continue
    else:
        pytest.skip("this user may signal every process here")
    registration = _owners(tmp_path) / "s-other.t"
    registration.write_text(f"{pid} {pid}\n")
    _hook(SOURCE, tmp_path, "disarm")
    assert registration.exists()


@pytest.fixture
def bystander() -> Iterator[subprocess.Popen[bytes]]:
    """A process of the test's own that is no watcher."""
    child = subprocess.Popen(["sleep", "60"], start_new_session=True)
    yield child
    child.kill()
    child.wait()


def _hook(script: Path, runtime: Path, mode: str, **extra: str) -> None:
    res = subprocess.run(
        ["bash", str(script), mode],
        input=json.dumps({"session_id": "one", "tool_input": {"command": "git commit -m x"}}),
        env=_env(runtime, **extra),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr


def test_a_bystander_named_by_a_registration_keeps_running(
    tmp_path: Path, bystander: subprocess.Popen[bytes]
) -> None:
    """With the system's own `ps` and `kill`, on a child of this test."""
    registration = _owners(tmp_path) / "s-one"
    registration.write_text(f"{os.getpid()} {bystander.pid}\n")
    _hook(SOURCE, tmp_path, "disarm")
    assert not registration.exists()
    time.sleep(0.3)
    assert bystander.poll() is None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait(predicate: Callable[[], bool], timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _script_with_ps(tmp_path: Path, ps: str) -> Path:
    text = SOURCE.read_text()
    assert text.count(_PS) == 1
    script = tmp_path.resolve() / "gpg-touch-overlay.sh"
    return executable(script, text.replace(_PS, f"_ps() {{ {ps}\n}}\n"))


def _watcher_pid(runtime: Path) -> int:
    pid = int((_owners(runtime) / "s-one").read_text().split()[1])
    assert pid > 1
    return pid


@pytest.mark.parametrize("ran", [0, 1.5], ids=["at-once", "after-a-while"])
def test_a_disarm_that_cannot_ask_ps_still_ends_the_watch(tmp_path: Path, ran: float) -> None:
    """The watcher leaves by itself when its registration is gone."""
    script = _script_with_ps(tmp_path, "return 126")
    _hook(script, tmp_path, "arm")
    pid = _watcher_pid(tmp_path)
    time.sleep(ran)
    assert _alive(pid)
    _hook(script, tmp_path, "disarm")
    assert _wait(lambda: not _alive(pid), 25), "the watcher outlived its disarm"


def test_a_registered_watcher_stays(tmp_path: Path) -> None:
    _hook(SOURCE, tmp_path, "arm")
    pid = _watcher_pid(tmp_path)
    try:
        # Longer than a watcher waits to be registered.
        assert not _wait(lambda: not _alive(pid), 12), "the watcher left a live registration"
    finally:
        _hook(SOURCE, tmp_path, "disarm")
    assert _wait(lambda: not _alive(pid), 25)


def test_arming_does_not_ride_along_with_a_bystander(tmp_path: Path, bystander: subprocess.Popen[bytes]) -> None:
    script = _script_with_ps(tmp_path, 'echo "$EUID sleep 60"')
    registration = _owners(tmp_path) / "s-one"
    registration.write_text(f"{os.getpid()} {bystander.pid}\n")
    _hook(script, tmp_path, "arm")
    pid = _watcher_pid(tmp_path)
    assert pid != bystander.pid
    registration.unlink()
    assert _wait(lambda: not _alive(pid), 25)
    assert bystander.poll() is None


# -------------------------------------------------------------- python3 ---


@pytest.fixture(scope="module")
def lookup_script() -> Path:
    return without_system_temp(SOURCE)


def _probe(script: Path, probe: str, cwd: Path, home: Path, path: list[Path], **extra: str) -> str:
    res = subprocess.run(
        ["bash", str(script), probe],
        env={
            "HOME": str(home),
            "PATH": ":".join([*map(str, path), "/usr/bin", "/bin"]),
            "XDG_RUNTIME_DIR": str(home),
            **extra,
        },
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    return res.stdout.strip()


@pytest.mark.parametrize("probe", ["_gi_python", "_tk_python"])
@pytest.mark.parametrize("where", ["launch", "above", "project", "command", "tmp", "tmp-two-slashes", "cache", "link"])
def test_python3_is_never_taken_from_a_directory_the_session_can_write(
    tmp_path: Path, lookup_script: Path, probe: str, where: str
) -> None:
    """The first python3 on PATH is passed over for the next one."""
    home = fake_home(tmp_path)
    cwd = tmp_path / "src"
    cwd.mkdir()
    marker = tmp_path / "planted-ran"
    planted, extra = {
        "launch": (cwd / ".venv" / "bin", {}),
        "above": (tmp_path / ".venv" / "bin", {}),
        "project": (home / "project" / "bin", {"CLAUDE_PROJECT_DIR": str(home / "project")}),
        "command": (home / "work" / "bin", {"MAGPIE_GPG_TOUCH_CWD": str(home / "work")}),
        "tmp": (home / "scratch", {"TMPDIR": str(home / "scratch")}),
        "tmp-two-slashes": (home / "scratch", {"TMPDIR": f"/{home / 'scratch'}"}),
        "cache": (home / ".cache" / "bin", {}),
        "link": (home / "links", {}),
    }[where]
    target = tmp_path / "python3" if where == "link" else planted / "python3"
    executable(target, f"#!/bin/sh\n: > '{marker}'\n")
    if where == "link":
        planted.mkdir()
        (planted / "python3").symlink_to(target)
    # It answers every probe with success, as a Python with the toolkit does.
    ordinary = executable(home / "tools" / "bin" / "python3", "#!/bin/sh\nexit 0\n")
    found = _probe(lookup_script, probe, cwd, home, [planted, ordinary.parent], **extra)
    assert os.path.realpath(found) == os.path.realpath(ordinary)
    assert not marker.exists()


@pytest.mark.parametrize("probe", ["_gi_python", "_tk_python"])
@pytest.mark.parametrize("slashes", ["/", "//"], ids=["two", "three"])
@pytest.mark.parametrize("deleted", [False, True], ids=["live", "deleted"])
def test_python3_is_never_taken_from_a_launch_directory_spelled_with_leading_slashes(
    tmp_path: Path, lookup_script: Path, probe: str, slashes: str, deleted: bool
) -> None:
    """bash keeps both slashes of `cd //path`; the directory still counts as the one the session writes."""
    home = fake_home(tmp_path)
    cwd = tmp_path / "src"
    cwd.mkdir()
    marker = tmp_path / "planted-ran"
    planted = tmp_path / ".venv" / "bin"
    executable(planted / "python3", f"#!/bin/sh\n: > '{marker}'\n")
    ordinary = executable(home / "tools" / "bin" / "python3", "#!/bin/sh\nexit 0\n")
    # A deleted launch directory is the one the shell started in and then lost.
    start = f'rmdir "{cwd}" && exec bash "{lookup_script}" {probe}' if deleted else f'exec bash "{lookup_script}" {probe}'
    res = subprocess.run(
        ["bash", "-c", start],
        env={
            "HOME": str(home),
            "PATH": ":".join([str(planted), str(ordinary.parent), "/usr/bin", "/bin"]),
            "XDG_RUNTIME_DIR": str(home),
            "PWD": f"{slashes}{cwd}",
        },
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert cwd.exists() is not deleted, res.stderr
    assert os.path.realpath(res.stdout.strip()) == os.path.realpath(ordinary), res.stderr
    assert not marker.exists()


def test_the_usual_homes_are_still_tried_from_the_home_directory(tmp_path: Path, lookup_script: Path) -> None:
    """Started in home, PATH's python3 there is passed over, not the listed homes."""
    if sys.platform != "darwin":
        pytest.skip("the listed homes belong to the macOS window")
    home = fake_home(tmp_path)
    ordinary = executable(home / ".local" / "bin" / "python3", "#!/bin/sh\nexit 0\n")
    found = _probe(lookup_script, "_tk_python", home, home, [ordinary.parent])
    assert os.path.realpath(found) == os.path.realpath(ordinary)
