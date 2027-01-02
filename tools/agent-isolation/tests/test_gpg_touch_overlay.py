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

"""Tests for gpg-touch-overlay.sh.

The hook reads a JSON tool-use payload on stdin and decides whether the
command about to run could produce a signature. ``MAGPIE_GPG_TOUCH_DRY_RUN``
makes ``arm`` print its decision instead of spawning a watcher, so the
matcher is exercisable with no X display and nothing left running.
"""

import ast
import contextlib
import json
import pytest

fcntl = pytest.importorskip("fcntl")
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

# One xdist worker runs this whole module, one test at a time. Its watchers
# look for signers across the whole machine (`pgrep`), so a look-alike
# signer that a test on another worker started is one these tests see:
# with several workers on several cores, a watch never ended, a record was
# not cleaned up, a "no signer running" check found one. `--dist loadgroup`
# (this project's `addopts`) honours the group; the other modules still
# spread over every worker.
pytestmark = pytest.mark.xdist_group("host-wide-signers")

SCRIPT = Path(__file__).parent.parent / "gpg-touch-overlay.sh"

# The card is never asked: a gpg that is not there makes the touch policy
# unknown, which is the behaviour every test below except the touch-policy
# ones is about. A real card whose slots are all `off` would otherwise
# turn each "arms" expectation into silence.
NO_CARD = {"MAGPIE_GPG_TOUCH_GPG": "/nonexistent/gpg"}

# Where the dry-run arms below keep their state, so a touch-policy answer
# cached by real use on this machine cannot reach them.
_ARM_RUNTIME = tempfile.mkdtemp(prefix="gpg-touch-arm-")


@pytest.fixture(autouse=True)
def _terminal_not_agent(monkeypatch):
    """Run every test as from a terminal, not from an agent.

    The suite also runs from the pre-commit hook of an agent's own commit,
    where Claude Code exports CLAUDECODE=1. `wrap` stands aside on that
    variable, so every test that builds its environment from `os.environ`
    saw no watcher and no signer record. The tests about standing aside
    set it explicitly.
    """
    monkeypatch.delenv("CLAUDECODE", raising=False)


@pytest.fixture(autouse=True)
def _no_real_window(monkeypatch):
    """Never raise the real overlay on the screen of whoever runs the suite.

    Many tests start real watchers from an environment built on
    `os.environ` (the wrap and ownership tests, the commit signed through
    the wrapper), and a watcher draws its window with
    `gpg-touch-overlay.sh _overlay` unless MAGPIE_GPG_TOUCH_OVERLAY names a
    stand-in. Any watcher that sees a signature block past SHOW_DELAY, such
    as one stuck on an ssh agent that never answers or a fake signer on
    another xdist worker, would put the full-screen touch prompt over the
    developer's desktop, whether or not they own a security key. `true`
    runs in its place: it exits 0, which the watcher reads as the signature
    being dismissed. The tests about the window pass their own stand-in.
    """
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_OVERLAY", "true")


# What the suite's look-alike signers are called. A real watcher looks for
# gpg, gpg2 and ssh-keygen across the whole machine, so fakes under those
# names raised the real touch prompt for any watcher armed while the suite
# ran: an agent pushing in another worktree, a commit from a terminal. The
# script under test is told these names instead, and no real watcher knows
# them. Each stays within the 15 characters Linux keeps of a process name.
_FAKE_SIGNER_PREFIX = "t-"
_FAKE_SIGNER_NAMES = "t-gpg|t-gpg2|t-ssh-keygen"


@pytest.fixture(autouse=True)
def _fake_signer_names(monkeypatch):
    """Point every script the suite runs at the fake signers' names."""
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_SIGNER_NAMES", _FAKE_SIGNER_NAMES)


@pytest.fixture(autouse=True)
def _no_real_scdaemon_log(monkeypatch, tmp_path):
    """Keep the watchers off the developer's own scdaemon log.

    A machine whose scdaemon.conf sets `debug ipc` and `log-file` would
    otherwise put every watcher the suite starts on that log, and ask the
    real agent for scdaemon's pid. A path that does not exist means no
    log; the tests about the log name their own.
    """
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_SCD_LOG", str(tmp_path / "no-scdaemon.log"))


_WARM_UP = "MAGPIE_TEST_WARM_UP"


def _executable(path: Path, script: str) -> None:
    """Write a fake program and run it once, so the test does not pay for
    its first exec inside a timed wait.

    macOS checks every new executable on its first exec. That takes about
    0.4 s on a quiet machine, and several seconds while the rest of the
    workspace suite creates its own scripts in parallel -- longer than
    the waits below, which then fail for a window that "never closed" or
    a signer that "never started". Later execs take milliseconds. The
    warm-up run exits before the script body, so it records nothing.
    """
    shebang, _, body = script.partition("\n")
    path.write_text(f'{shebang}\n[ -n "${{{_WARM_UP}:-}}" ] && exit 0\n{body}')
    path.chmod(0o755)
    subprocess.run(
        [str(path)], env={**os.environ, _WARM_UP: "1"}, check=False, timeout=60
    )


def _script_with(directory: Path, script: Path | None = None) -> Path:
    """A copy of the script that finds the commands in *directory* first.

    It takes none of its own commands from the caller's PATH, so a stand-in for
    `lsof` or `mv` goes into the script's own list, and its /bin/pwd may be
    stood in for too. A copy of a copy adds to it.
    """
    text = (script or SCRIPT).read_text()
    assert text.count("\nPATH=") == 1
    text = text.replace("\nPATH=", f"\nPATH={directory}:")
    if (directory / "pwd").exists():
        text = text.replace("$(/bin/pwd ", f"$({directory}/pwd ")
    copy = Path(tempfile.mkdtemp(dir=directory, prefix="script-")).resolve() / SCRIPT.name
    copy.write_text(text)
    copy.chmod(0o755)
    return copy


@pytest.fixture
def stand_ins(monkeypatch) -> Callable[[Path], None]:
    """Make the script under test find the commands in a directory first."""

    def use(directory: Path) -> None:
        monkeypatch.setattr(sys.modules[__name__], "SCRIPT", _script_with(directory))

    return use


def _arm(command: str) -> str:
    env = {
        **os.environ,
        **NO_CARD,
        "XDG_RUNTIME_DIR": _ARM_RUNTIME,
        "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps({"tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'x'",
        "git commit --amend --no-edit",
        "git -C /some/repo commit -m 'x'",
        # Global options whose value is quoted and holds spaces, or is
        # joined with `=`, still put the subcommand in front of the key.
        'git -c user.name="Jane Doe" -c user.email="jane@example.com" commit -q -am x',
        "git -c user.name='Jane Doe' commit -m x",
        "git -c core.hooksPath=/dev/null rebase --continue",
        "git --git-dir=/some/repo/.git commit -m x",
        'GIT_EDITOR=true git -c user.name="Jane Doe" commit --amend --no-edit',
        # A backslash-escaped quote opens no quoted span.
        "git -c user.name=O\\'Brien commit -m x",
        'git -c user.name="Jane \\"JD\\" Doe" commit -m x',
        # bash's ANSI-C quoting, where a backslash escapes the quote too.
        "git -c user.name=$'O\\'Brien' commit -m x",
        "cd /tmp/repo && git commit -m 'x'",
        "git tag -s v1.0.0 -m 'release'",
        "git rebase --continue",
        "git cherry-pick abc1234",
        "git merge --no-ff feature",
        # The subcommand ended by a shell separator, not by whitespace.
        "git commit; echo done",
        "(git commit)",
        "git commit|tee log",
        "git commit&&echo done",
        # Transport over an ssh remote asks the key for its authentication
        # touch before anything is transferred.
        "git pull",
        "git pull --rebase upstream main",
        "git fetch --all --prune",
        "git push origin HEAD",
        "git clone git@github.com:apache/magpie.git",
        "git ls-remote origin",
        "git remote update",
        "git submodule update --init",
    ],
)
def test_arms_for_commands_that_can_reach_the_key(command: str) -> None:
    assert _arm(command) == "arm"


@pytest.mark.parametrize(
    "command",
    [
        "git status --short",
        "git log --oneline -5",
        "git diff HEAD",
        'git -c user.name="Jane Doe" log --oneline -1',
        "git -c color.ui=always status",
        "ls -la",
        "echo 'committing to the plan'",
        "grep -r commit .",
        # A path component, not a command: the character before the name
        # is not one that can end a shell word.
        "cat ~/.ssh/config",
        "ls -la ~/.ssh",
        # Longer names that merely start with one of the key commands.
        "sshuttle --dns -r host 0/0",
        # Starting an agent is not a request to the key.
        "ssh-agent -s",
        # A path into an ssh directory, not the command.
        "cat /etc/ssh/sshd_config",
        # gh talking to the API only, never through git.
        "gh pr view 1234",
        "gh repo view apache/magpie",
        "gh -R apache/magpie pr view 1234",
        "gh pr -R apache/magpie list",
        "gh pr comment 1234 --body done",
        "gh codespace list",
        # A script whose name merely starts with git-, not git itself.
        "./scripts/git-push-helper.sh origin main",
    ],
)
def test_stays_quiet_for_commands_that_cannot_sign(command: str) -> None:
    assert _arm(command) == ""


@pytest.mark.parametrize(
    "command",
    [
        # ssh transports reach the key for the authentication touch
        # without git ever being involved.
        "ssh git@github.com",
        "ssh -T git@github.com",
        "scp report.txt host:/tmp/",
        "sftp host",
        "rsync -avz -e ssh src/ host:/dst",
        "sshfs host:/remote /mnt",
        "svn commit -m 'release'",
        # Signing and decryption straight through the OpenPGP card.
        "gpg --detach-sign --armor apache-magpie-0.2.0.tar.gz",
        "gpg2 --clearsign message.txt",
        "gpg --decrypt secrets.asc",
        # The vetted git dispatcher pushes over ssh, started by its launcher.
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller x git-push-branch ~/code/p b fork b new verify",
        # The ssh-format signer and the agent query, invoked directly.
        "ssh-keygen -Y sign -f ~/.ssh/id_rsa_yubikey.pub -n file x",
        "ssh-add -l",
        # The same shell-word rule the git matcher follows.
        "cd /tmp && scp file host:/path",
        "ssh host; echo done",
        "(ssh host)",
        "git fetch && ssh host",
        # Named by path rather than found on PATH.
        "/usr/bin/git push origin main",
        "/opt/homebrew/bin/ssh -T git@github.com",
        # A quoted path or name: the quote closes before the arguments.
        '"/usr/bin/git" push origin main',
        '"git" commit -m x',
        "'ssh' host",
        '"gh" pr checkout 1234',
        '"/opt/homebrew/bin/gh" repo clone apache/magpie',
        # Handed to a shell as a string.
        'bash -c "git push origin main"',
        "sh -c 'ssh host uptime'",
        "echo `git ls-remote origin`",
        # Remote-talking git that is neither fetch nor push.
        "git archive --remote=git@github.com:apache/magpie.git HEAD",
        "git fetch-pack git@github.com:apache/magpie.git",
        "git send-pack git@github.com:apache/magpie.git main",
        "git lfs pull",
        "git subtree push --prefix=docs origin gh-pages",
        "git svn dcommit",
        "git maintenance run --task=prefetch",
        "git request-pull v1.0 origin",
        # gh runs git for these, over ssh under git_protocol=ssh.
        "gh repo clone apache/magpie",
        "gh repo fork apache/magpie --clone",
        "gh repo sync",
        "gh pr checkout 1234",
        # Options before or inside the command group, and gh's alias.
        "gh -R apache/magpie pr checkout 1234",
        "gh pr -R apache/magpie checkout 1234",
        "gh pr co 1234",
        "gh co 1234",
        # Pushes the branch first when it is not on GitHub yet.
        "gh pr create --fill",
        "gh repo create apache/x --source=. --push",
        "gh repo clone apache/magpie -- --depth=1",
    ],
)
def test_arms_for_non_git_commands_that_can_reach_the_key(command: str) -> None:
    assert _arm(command) == "arm"


def test_agent_sockets_include_ssh_auth_sock() -> None:
    """The system ssh-agent counts too, not only gpg-agent's socket."""
    result = subprocess.run(
        ["bash", str(SCRIPT), "_agent_sockets"],
        capture_output=True,
        text=True,
        env={**os.environ, "SSH_AUTH_SOCK": "/nonexistent/agent.sock"},
    )
    assert result.returncode == 0
    listed = result.stdout.split()
    assert "/nonexistent/agent.sock" in listed
    assert len(listed) == len(set(listed)), "socket paths are listed once each"


def _agent_socket_rows(path: str) -> int:
    result = subprocess.run(
        ["bash", str(SCRIPT), "_agent_socket_rows", path],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return int(result.stdout.strip())


def test_agent_socket_rows_follow_the_connections_held_open() -> None:
    """A request that waits on the key holds its agent connection open.

    ssh and `ssh-keygen -Y sign` connect to the agent, ask, and close
    once answered; while the key waits for a touch the connection stays.
    The watcher reads that as rows in the kernel's socket table for the
    agent's path, one per accepted connection, against a baseline.
    """
    # A short directory: sun_path is 104 bytes on macOS and pytest's
    # tmp_path can be longer than that.
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "agent.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(path)
        except PermissionError:
            # The sandbox lets a command connect to the listed agent
            # sockets and nothing else; it cannot listen on one of its own.
            server.close()
            pytest.skip("cannot create a unix socket here")
        server.listen(1)
        try:
            baseline = _agent_socket_rows(path)
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect(path)
            accepted, _ = server.accept()
            try:
                assert _agent_socket_rows(path) > baseline
            finally:
                client.close()
                accepted.close()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and _agent_socket_rows(path) > baseline:
                time.sleep(0.1)
            assert _agent_socket_rows(path) == baseline
        finally:
            server.close()


def test_agent_socket_rows_without_sockets_is_zero() -> None:
    assert _agent_socket_rows("") == 0


def test_payload_without_a_command_is_ignored() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps({"tool_input": {}}),
        capture_output=True,
        text=True,
        env={**os.environ, "MAGPIE_GPG_TOUCH_DRY_RUN": "1"},
    )
    assert result.returncode == 0
    assert result.stdout == ""


# --- the card's touch policy -------------------------------------------
#
# `gpg --card-status --with-colons` reports the policies as
# `uif:<sign>:<decrypt>:<auth>:`, 0 for off; ykman's `cached` is 3.


def _card(tmp_path: Path, listing: str | None) -> str:
    """A gpg that prints ``listing`` for ``--card-status`` (None: fails)."""
    gpg = tmp_path / "fake-gpg"
    if listing is None:
        _executable(gpg, "#!/bin/sh\necho 'gpg: selecting card failed' >&2\nexit 2\n")
    else:
        _executable(gpg, f"#!/bin/sh\ncat <<'EOF'\n{listing}\nEOF\n")
    return str(gpg)


def _arm_with_card(tmp_path: Path, gpg: str, command: str = "git commit -m x") -> str:
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps({"tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
            "MAGPIE_GPG_TOUCH_GPG": gpg,
            "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
        },
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


CARD = "Reader:Yubico YubiKey:AID:openpgp-card:\nversion:0304:\nuif:{}:\nsigcount:12:::"


@pytest.mark.parametrize(
    ("uif", "decision"),
    [
        # Signing and authentication both off: no touch is ever asked for.
        ("0:0:0", ""),
        # Decryption is not on either path, so its policy alone changes nothing.
        ("0:1:0", ""),
        # `cached` still needs the first touch.
        ("3:0:0", "arm"),
        ("0:0:1", "arm"),
        ("0:0:3", "arm"),
        ("2:0:4", "arm"),
    ],
)
def test_arm_follows_the_signing_and_authentication_touch_policies(
    tmp_path: Path, uif: str, decision: str
) -> None:
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format(uif))) == decision


@pytest.mark.parametrize(
    "listing",
    [
        None,  # no card, or gpg cannot reach it
        "Reader:Nitrokey:AID:openpgp-card:\nversion:0201:",  # no `uif:` record
        "uif:::",  # a record with nothing in it
        "uif:x:0:0:",
    ],
)
def test_an_unknown_touch_policy_keeps_the_watcher(
    tmp_path: Path, listing: str | None
) -> None:
    assert _arm_with_card(tmp_path, _card(tmp_path, listing)) == "arm"


def test_a_missing_gpg_keeps_the_watcher(tmp_path: Path) -> None:
    assert _arm_with_card(tmp_path, str(tmp_path / "no-such-gpg")) == "arm"


def test_a_touch_policy_of_on_is_cached_and_unknown_is_not(tmp_path: Path) -> None:
    calls = tmp_path / "calls"
    gpg = tmp_path / "counting-gpg"
    _executable(gpg, f"#!/bin/sh\necho x >>'{calls}'\nprintf 'uif:1:0:1:\\n'\n")

    assert _arm_with_card(tmp_path, str(gpg)) == "arm"
    assert _arm_with_card(tmp_path, str(gpg)) == "arm"
    assert calls.read_text().count("x") == 1
    cache = tmp_path / "run" / "magpie-gpg-touch" / "touch-policy"
    assert cache.read_text().strip() == "on on"

    cache.unlink()
    assert _arm_with_card(tmp_path, _card(tmp_path, None)) == "arm"
    assert not cache.exists()


def _age(path: Path, minutes: float) -> None:
    then = time.time() - minutes * 60
    os.utime(path, (then, then))


def test_an_off_is_never_believed_from_the_cache(tmp_path: Path) -> None:
    # `ykman openpgp keys set-touch sig on` seconds after an `off` was read:
    # a remembered `off` would leave the very next commit waiting for a touch
    # with nothing on screen.
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:0"))) == ""
    cache = tmp_path / "run" / "magpie-gpg-touch" / "touch-policy"
    assert cache.read_text().strip() == "off off"

    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("1:0:0"))) == "arm"
    assert cache.read_text().strip() == "on off"


def test_a_cached_on_is_trusted_for_ten_minutes(tmp_path: Path) -> None:
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:3"))) == "arm"
    cache = tmp_path / "run" / "magpie-gpg-touch" / "touch-policy"
    _age(cache, 5)

    # The card now says off, but a five-minute-old `on` is still believed:
    # the worst a stale `on` does is show a window nobody needed.
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:0"))) == "arm"
    assert cache.read_text().strip() == "off on"


def test_wrap_runs_the_program_without_a_watcher_when_touch_is_off(
    tmp_path: Path, process_named
) -> None:
    runtime = tmp_path / "rt"
    program = tmp_path / "ssh-keygen"
    # Reports whether a watcher registered itself for this wrapper.
    _executable(
        program,
        '#!/bin/sh\n[ -n "$MAGPIE_GPG_TOUCH_REGISTRATION" ] && echo watched || echo bare\n',
    )
    env = {
        **_wrap_env(runtime),
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format("0:0:0")),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "ssh-keygen", "-Y", "sign", "-n", "git"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "bare"
    assert _no_registrations(runtime)


def test_disarm_is_silent_when_nothing_is_armed(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "disarm"],
        capture_output=True,
        text=True,
        env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)},
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def _runtime_dir(env_overrides: dict[str, str]) -> str:
    """Where the script itself says it keeps its state."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
    env.update(env_overrides)
    result = subprocess.run(
        ["bash", str(SCRIPT), "_runtime_dir"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_runtime_dir_prefers_xdg_runtime_dir(tmp_path: Path) -> None:
    assert _runtime_dir({"XDG_RUNTIME_DIR": str(tmp_path)}) == (
        f"{tmp_path}/magpie-gpg-touch"
    )


def test_runtime_dir_never_falls_back_to_world_writable_tmp(tmp_path: Path) -> None:
    # /tmp is world-writable, so another local user can pre-create the
    # directory and sit on the pid files and the window lease. It is also
    # outside the write set of the sandbox the framework ships, which made
    # a signed commit die at `watcher.pid: Operation not permitted` before
    # the watcher ever started -- no window, no touch, refused signature.
    resolved = _runtime_dir({"HOME": str(tmp_path)})
    assert resolved == f"{tmp_path}/.cache/magpie-gpg-touch"
    assert resolved not in ("/tmp/magpie-gpg-touch", "/private/tmp/magpie-gpg-touch")


def test_runtime_dir_honours_xdg_cache_home(tmp_path: Path) -> None:
    cache = tmp_path / "elsewhere"
    assert _runtime_dir({"HOME": str(tmp_path), "XDG_CACHE_HOME": str(cache)}) == (
        f"{cache}/magpie-gpg-touch"
    )


def test_unknown_mode_is_rejected() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "wibble"], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "arm|disarm" in result.stderr


def test_gi_python_only_reports_an_interpreter_that_can_import_gi() -> None:
    """Whatever the resolver picks must actually be able to import gi.

    `python3` alone is not a reliable probe: a Homebrew, pyenv or asdf
    python ahead of the system one on PATH has no PyGObject, while a
    distro's python3-gi is bound to /usr/bin/python3. Probing only the
    PATH python there reports "no PyGObject" while a working gi sits one
    path away, and the overlay silently degrades to the zenity box.
    """
    result = subprocess.run(
        ["bash", str(SCRIPT), "_gi_python"], capture_output=True, text=True
    )
    if result.returncode != 0:
        assert result.stdout.strip() == ""
        pytest.skip("no interpreter on this machine can import gi")

    interpreter = result.stdout.strip()
    assert interpreter
    probe = subprocess.run([interpreter, "-c", "import gi"], capture_output=True)
    assert probe.returncode == 0, f"{interpreter} was selected but cannot import gi"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    # A commit made under the overlay's own `wrap` exports
    # MAGPIE_GPG_TOUCH_WRAPPED_SIGNER to its hooks, and with it set the script
    # reports a signature in flight whatever is running; the probes here must
    # see only the processes the test starts.
    env = {
        k: v for k, v in os.environ.items() if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
    }
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env
    )


@pytest.fixture
def process_named(tmp_path):
    """Start a sleeping look-alike signer, and clean it up.

    The detector matches on the process name and the command line, so the
    only way to exercise it is a harmless process with both. `name` is the
    program it stands for (`gpg`, `ssh-keygen`); the process itself runs
    under the fake name `_FAKE_SIGNER_NAMES` lists for it, which no real
    watcher looks for. By default its command line signs the way git's
    does; `signing=False` gives it one that does not (`--verify`,
    `-Y verify`), as a check or a fingerprint lookup would. Every pytest
    worker sees the same process table, so under `-n auto` one test's
    signer is another's signature in flight: the tests that start one take
    turns. A test that runs a signer some other way requests this fixture
    only to take its turn.

    Where pgrep cannot list processes (a sandbox that denies it) the test
    is skipped before anything starts: a fake started first lived for the
    whole wait for a pgrep that could never see it.
    """
    if not _pgrep_works():
        pytest.skip("pgrep cannot list processes here")
    lock = open(
        Path(tempfile.gettempdir()) / f"magpie-gpg-touch-signers-{os.getuid()}.lock",
        "w",
    )
    fcntl.flock(lock, fcntl.LOCK_EX)
    started = []

    def start(
        name: str, seconds: float = 30, *, signing: bool = True
    ) -> subprocess.Popen:
        fake = _FAKE_SIGNER_PREFIX + name
        if name.endswith("ssh-keygen"):
            args = ["-Y", "sign" if signing else "verify", "-n", "git"]
        else:
            args = ["--status-fd=2", "-bsau", "KEY"] if signing else ["--verify"]
        # A symlink to the interpreter, not a copy: the process name follows
        # the path it was exec'd under, a copied system binary is killed on a
        # code-signing platform, and an interpreter, unlike `sleep`, takes the
        # signer's arguments without complaint.
        binary = tmp_path / fake
        binary.symlink_to(os.path.realpath(sys.executable))
        proc = subprocess.Popen(
            [
                str(binary),
                "-I",
                "-c",
                "import sys,time;time.sleep(float(sys.argv[1]))",
                str(seconds),
                *args,
            ]
        )
        started.append(proc)
        deadline = time.monotonic() + 5
        while subprocess.run(["pgrep", "-x", fake]).returncode != 0:
            if time.monotonic() >= deadline:
                pytest.skip(f"pgrep never saw {fake}")
            time.sleep(0.05)
        return proc

    try:
        yield start
    finally:
        for proc in started:
            proc.kill()
            proc.wait()
        lock.close()


def _pgrep_works() -> bool:
    """Whether pgrep can list processes: 0 or 1 for itself, not 2 or 3."""
    if shutil.which("pgrep") is None:
        return False
    probe = subprocess.run(
        ["pgrep", "-x", "-u", str(os.getuid()), "pgrep"],
        capture_output=True,
        check=False,
    )
    return probe.returncode in (0, 1)


# The probe sees the whole machine, so a test that needs it to report
# nothing, or only the signers the test started, cannot run beside a real
# signature or PIN prompt. The check runs once, at collection.
def _no_signer_in_flight() -> bool:
    """Whether pgrep works and sees no signer or pinentry on this machine.

    pgrep exits 1 for no match. 0 is a real signature or PIN prompt, and
    2 or 3 is a pgrep that cannot list processes (a sandbox that denies
    it): the watcher cannot see the test's own signers either, so the
    test would fail rather than test anything.
    """
    if shutil.which("pgrep") is None:
        return False
    probe = subprocess.run(
        ["pgrep", "-x", f"{_FAKE_SIGNER_NAMES}|pinentry.*"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 1


_needs_a_quiet_signer = pytest.mark.skipif(
    not _no_signer_in_flight(),
    reason="needs a working pgrep and no real signature or PIN prompt in flight",
)


@pytest.mark.parametrize(
    ("status", "quiet"),
    [
        pytest.param(1, True, id="no-match"),
        pytest.param(0, False, id="a-real-signer"),
        pytest.param(3, False, id="cannot-list-processes"),
    ],
)
def test_quiet_signer_check_needs_a_working_pgrep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, quiet: bool
) -> None:
    """A sandboxed pgrep (exit 3) skips the tests instead of failing them."""
    pgrep = tmp_path / "pgrep"
    pgrep.write_text(f"#!/bin/sh\nexit {status}\n")
    pgrep.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert _no_signer_in_flight() is quiet


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_signing_in_flight_sees_an_ssh_keygen_signature(process_named) -> None:
    """`gpg.format=ssh` signs through gpg-agent without ever running gpg."""
    process_named("ssh-keygen")
    assert _run("_signing_in_flight").returncode == 0


@_needs_a_quiet_signer
def test_signing_in_flight_matches_the_whole_process_name(process_named) -> None:
    """A name that only starts with `ssh-keygen` is not a signature.

    The probe sees the whole machine, so any real signer would make it
    report one anyway. The guard skips the test if one ran at collection,
    and the check below skips it if one is running now.
    """
    if _run("_signing_in_flight").returncode == 0:
        pytest.skip("a real signature is in flight on this machine")
    process_named("ssh-keygenx")
    assert _run("_signing_in_flight").returncode != 0


@pytest.mark.parametrize(
    ("argv", "signs"),
    [
        pytest.param(["gpg", "--status-fd=2", "-bsau", "KEY"], True, id="git-sign"),
        pytest.param(
            ["/usr/bin/gpg2", "-b", "-s", "-u", "KEY"], True, id="split-cluster"
        ),
        pytest.param(["gpg", "--detach-sign", "file"], True, id="detach-sign"),
        pytest.param(["gpg", "--clearsign", "file"], True, id="clearsign"),
        pytest.param(["gpg", "--quick-sign-key", "FPR"], True, id="certify"),
        pytest.param(["ssh-keygen", "-Y", "sign", "-n", "git"], True, id="ssh-sign"),
        pytest.param(
            ["gpg", "--keyid-format=long", "--status-fd=1", "--verify", "sig", "-"],
            False,
            id="git-verify",
        ),
        pytest.param(
            ["gpg", "--card-status", "--with-colons"], False, id="card-status"
        ),
        pytest.param(["gpg", "--list-secret-keys"], False, id="list-keys"),
        pytest.param(["gpg", "-uSB", "--export"], False, id="value-holds-s"),
        pytest.param(["gpg", "--", "-s"], False, id="after-double-dash"),
        pytest.param(
            ["ssh-keygen", "-Y", "verify", "-n", "git"], False, id="ssh-verify"
        ),
        pytest.param(["ssh-keygen", "-l", "-f", "key.pub"], False, id="fingerprint"),
    ],
)
def test_signing_args_tells_a_signature_from_a_check(
    argv: list[str], signs: bool
) -> None:
    """Only a command line that signs can be waiting on the key's touch.

    gpg and ssh-keygen also verify, list keys and read the card; matched by
    name alone, every one of those that ran past SHOW_DELAY raised the
    window while a watcher was armed.
    """
    assert (_run("_signing_args", *argv).returncode == 0) is signs


@_needs_a_quiet_signer
@pytest.mark.parametrize("name", ["gpg", "ssh-keygen"])
def test_signing_in_flight_ignores_a_signer_that_only_checks(
    process_named, name: str
) -> None:
    """A gpg or ssh-keygen that verifies is not a signature in flight."""
    if _run("_signing_in_flight").returncode == 0:
        pytest.skip("another signature is in flight on this machine")
    process_named(name, signing=False)
    assert _run("_signing_in_flight").returncode != 0


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_signing_in_flight_looks_only_for_the_names_it_is_given(
    process_named, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The suite's fakes are invisible to a watcher with the real names.

    A watcher armed anywhere on the machine while the suite ran used to
    raise the real touch prompt for the suite's look-alike signers.
    """
    process_named("gpg")
    assert _run("_signing_in_flight").returncode == 0
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_SIGNER_NAMES", "magpie-no-such-signer")
    assert _run("_signing_in_flight").returncode != 0


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_watcher_outlives_a_signature_that_ends(process_named) -> None:
    """One signature ending is not the end of the watch.

    A hook may run a look-alike before git signs at all — this very
    suite starts a process named ssh-keygen under the pre-commit hook —
    and a rebase signs every commit it replays. A watcher that left with
    the first one would be gone when the real signature blocked.
    """
    watcher = subprocess.Popen(["bash", str(SCRIPT), "_watch"])
    try:
        # Shorter than SHOW_DELAY, so nothing is drawn on a host with a
        # display.
        process_named("ssh-keygen", seconds=1)
        time.sleep(2.5)
        assert watcher.poll() is None, "the watcher left with the first signature"
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


def test_spawn_session_makes_the_backgrounded_pid_the_group_leader() -> None:
    """arm records `$!` as the group disarm later kills.

    So the backgrounded command has to *become* the session leader under
    that same pid. Anything that leaves a shell in between — a wrapper
    function, say — records a pid that leads no group, and disarm then
    kills nothing and leaves the window on screen.

    Until the script reaches its `exec`, the pid still sits in the caller's
    group, so poll for the change rather than sampling once: a single
    sample after a fixed delay loses that race on a loaded CI runner.
    """
    result = subprocess.run(
        [
            "bash",
            "-c",
            (
                f'"{SCRIPT}" _spawn_session sleep 5 & '
                "pid=$!; "
                'for _ in $(seq 50); do pgid=$(ps -o pgid= -p "$pid" 2>/dev/null); '
                '[[ ${pgid// /} == "$pid" ]] && break; sleep 0.1; done; '
                'echo "$pid $pgid"; '
                'kill -- -"$pid" 2>/dev/null; kill "$pid" 2>/dev/null; true'
            ),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    fields = result.stdout.split()
    if len(fields) < 2:
        # ps could not report on the spawned process: a sandbox that hides
        # other processes, as the framework's own does for the pre-commit
        # run. Nothing to assert on, and nothing wrong with the script.
        pytest.skip("ps cannot see the spawned process here")
    pid, pgid = fields
    assert pid == pgid


def test_tk_python_reports_a_resolved_interpreter_with_a_current_tk() -> None:
    """Importing tkinter is not enough — the macOS window calls Tk().

    A uv or pyenv python ships the module without the Tcl/Tk framework
    behind it, so an import-only probe hands back an interpreter that
    dies the moment it tries to draw. Tcl also finds its own library
    relative to the executable path without following symlinks, so the
    `python3` symlink uv puts on PATH fails where the interpreter behind
    it works: the probe has to report the resolved path. And Apple's
    Tk 8.5 starts and then draws nothing for this window, so 8.6 is the
    floor.
    """
    result = _run("_tk_python")
    if result.returncode != 0:
        pytest.skip("no python with Tk 8.6 on this host")
    interpreter = result.stdout.strip()
    assert Path(interpreter).resolve() == Path(interpreter), (
        "the probe must report the resolved path"
    )
    started = subprocess.run(
        [
            interpreter,
            "-c",
            (
                "import tkinter; t = tkinter.Tk(); "
                "print(t.tk.call('info', 'patchlevel')); t.withdraw(); t.destroy()"
            ),
        ],
        capture_output=True,
        text=True,
    )
    assert started.returncode == 0, started.stderr
    major, minor = (int(p) for p in started.stdout.strip().split(".")[:2])
    assert (major, minor) >= (8, 6)


# ---------------------------------------------------------------- wrap ---
#
# `wrap` is the entry point git uses directly — as `gpg.ssh.program`,
# `gpg.program` or `core.sshCommand` — so that a commit or push made from
# a terminal, where no hook of the agent's runs, gets the window too. The
# dry-run seam skips the display probe (there is no display under the
# pre-commit sandbox) but still starts a real watcher, so its lifetime
# can be observed. Every wrapped program here ends well inside
# SHOW_DELAY, so nothing is drawn on a host that has a display.


def _wrap_env(runtime_root: Path) -> dict[str, str]:
    # A terminal's environment, not an agent's and not a git hook's: this
    # suite runs under the agent's own pre-commit hook too, where
    # CLAUDECODE=1 would make the wrapper stand aside and every test below
    # see no watcher, and where git exports GIT_INDEX_FILE / GIT_DIR to
    # the hook -- inherited by the scratch repository below, those point
    # its `git init` and `git commit` at the real repository.
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDECODE" and not k.startswith("GIT_")
    }
    return {
        **env,
        **NO_CARD,
        "XDG_RUNTIME_DIR": str(runtime_root),
        "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
    }


def _no_registrations(runtime_root: Path) -> bool:
    """Every signing context cleaned up after itself."""
    owners = runtime_root / "magpie-gpg-touch" / "owners"
    return not owners.exists() or not any(owners.iterdir())


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_wrap_returns_the_wrapped_programs_status(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "sh", "-c", "exit 7"],
        capture_output=True,
        text=True,
        env=_wrap_env(tmp_path),
    )
    assert result.returncode == 7, result.stderr


def test_wrap_tears_the_watcher_down_with_the_program(tmp_path: Path) -> None:
    """The watcher lives exactly as long as the wrapped program."""
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "wrap",
            "sh",
            "-c",
            'cat "$MAGPIE_GPG_TOUCH_REGISTRATION"',
        ],
        capture_output=True,
        text=True,
        env=_wrap_env(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    watcher = int(result.stdout.split()[1])
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and _alive(watcher):
        time.sleep(0.05)
    assert not _alive(watcher), "the watcher outlived the program it was wrapping"
    assert _no_registrations(tmp_path)


def test_wrap_symlink_name_selects_the_program(tmp_path: Path) -> None:
    """`gpg.ssh.program` is exec'd as one path, not shell-split.

    So the argument-free form of `wrap <program>` is a symlink named
    `gpg-touch-wrap-<program>`, and the script reads the program to wrap
    from its own name.
    """
    link = tmp_path / "gpg-touch-wrap-true"
    link.symlink_to(SCRIPT)
    result = subprocess.run(
        [str(link)], capture_output=True, text=True, env=_wrap_env(tmp_path)
    )
    assert result.returncode == 0, result.stderr
    assert _no_registrations(tmp_path)


def _shim(tmp_path: Path, name: str) -> tuple[Path, dict[str, str]]:
    """A shim directory ahead of a directory holding the real program.

    This is the PATH layout the native wrapper installs into: a symlink
    named for the program itself, early on PATH, with the real binary
    behind it.
    """
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / name).symlink_to(SCRIPT)
    real_dir = tmp_path / "bin"
    real_dir.mkdir()
    real = real_dir / name
    _executable(real, f'#!/bin/sh\necho "real-{name} $*"\n')
    env = {
        **_wrap_env(tmp_path),
        "PATH": f"{shims}:{real_dir}:/usr/bin:/bin",
        # The hook owns the watcher inside an agent session; this test is
        # about which program the shim resolves to, not about watchers.
        "CLAUDECODE": "1",
    }
    return shims / name, env


@pytest.mark.parametrize("name", ["ssh", "scp", "sftp", "rsync"])
def test_a_shim_named_for_a_key_command_runs_the_real_program(
    tmp_path: Path, name: str
) -> None:
    """A bare `ssh` typed in a terminal has to reach `wrap`.

    `gpg.ssh.program` can name `gpg-touch-wrap-<program>`, but nothing
    names the ssh a person types — only PATH does. So the script also
    answers to a key command's own name, and must find the real program
    behind its own shim rather than itself.
    """
    shim, env = _shim(tmp_path, name)
    result = subprocess.run(
        [str(shim), "-T", "host"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"real-{name} -T host"


def test_wrap_fails_rather_than_exec_the_name_it_could_not_resolve(
    tmp_path: Path,
) -> None:
    """Falling back to the bare name is what recursion is made of.

    A shim puts this script on PATH under the real program's name, so
    `exec "$program"` finds the shim again and the process re-execs
    itself forever with the terminal hung and nothing on screen. When
    no real program can be found, say so and stop.
    """
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "magpie-no-such-program", "--version"],
        capture_output=True,
        text=True,
        env=_wrap_env(tmp_path),
        timeout=30,
    )
    assert result.returncode == 127
    assert "magpie-no-such-program" in result.stderr


def test_a_wrapper_does_not_chain_into_a_shim(tmp_path: Path) -> None:
    """One connection, one wrapper, one window.

    `core.sshCommand` already names `wrap ssh`, and a shim directory
    puts another wrapper on PATH under the name `ssh`. If `wrap`
    resolved to the shim, git would get two nested wrapping contexts
    for a single connection -- two watchers, and a second window the
    moment the lease changed hands. The self-skip in the lookup is what
    keeps that from happening, so the real program has to run exactly
    once.
    """
    shim, env = _shim(tmp_path, "ssh")
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "ssh", "-T", "host"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "real-ssh -T host"
    assert result.stdout.count("real-ssh") == 1, "the real program ran more than once"
    assert shim.exists()


def test_a_shim_named_for_an_unrelated_command_is_refused(tmp_path: Path) -> None:
    """Only the commands that can reach the key dispatch by name.

    A symlink named for anything else is a mistake, and exec'ing the
    thing behind it would hide that mistake for as long as the link
    lived.
    """
    shim, env = _shim(tmp_path, "curl")
    result = subprocess.run(
        [str(shim), "--version"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 2
    assert "real-curl" not in result.stdout
    assert "expected arm|disarm|wrap" in result.stderr


def _agent_env(tmp_path: Path, session: str = "sess-1") -> dict[str, str]:
    """A command inside an agent session, as Claude Code runs it."""
    return {
        **_wrap_env(tmp_path),
        "CLAUDECODE": "1",
        "CLAUDE_CODE_SESSION_ID": session,
    }


WATCHED = 'echo "${MAGPIE_GPG_TOUCH_REGISTRATION:-bare}"; exit 3'


@pytest.mark.parametrize("registration", ["s-sess-1", "s-sess-1.toolu_01"])
def test_wrap_stands_aside_when_the_sessions_hook_watcher_is_alive(
    tmp_path: Path, registration: str
) -> None:
    """One signature, one window: in an agent session the hook owns it.

    The PreToolUse hook armed a watcher for this session before the
    command started; a second one from the wrapper would be a second
    window. So with this session's hook watcher alive, the wrapper only
    runs the program.
    """
    hook_watcher = subprocess.Popen(["sleep", "30"])
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    (owners / registration).write_text(f"{os.getpid()} {hook_watcher.pid}\n")
    try:
        result = subprocess.run(
            ["bash", str(SCRIPT), "wrap", "sh", "-c", WATCHED],
            capture_output=True,
            text=True,
            env=_agent_env(tmp_path),
        )
        assert result.returncode == 3, result.stderr
        assert result.stdout.strip() == "bare"
        assert sorted(p.name for p in owners.iterdir()) == [registration]
    finally:
        hook_watcher.kill()
        hook_watcher.wait()


def test_wrap_arms_its_own_watcher_for_a_bang_command(tmp_path: Path) -> None:
    """A `!` command typed into the session gets a window too.

    Claude Code sets CLAUDECODE=1 for it as well, but it is not a tool
    call: no PreToolUse hook fires and nothing is armed. Standing aside
    there left the signature blocked on a touch with nothing on screen.
    """
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "sh", "-c", WATCHED],
        capture_output=True,
        text=True,
        env=_agent_env(tmp_path),
    )
    assert result.returncode == 3, result.stderr
    assert result.stdout.strip() != "bare", "no watcher was armed"
    assert _no_registrations(tmp_path), "the wrapper left its registration behind"


def test_another_sessions_hook_watcher_does_not_count(tmp_path: Path) -> None:
    """Another agent session's watcher is not this command's window.

    It closes when that session's command ends, whatever this signature
    is still waiting for.
    """
    other = subprocess.Popen(["sleep", "30"])
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    (owners / "s-sess-2").write_text(f"{os.getpid()} {other.pid}\n")
    try:
        result = subprocess.run(
            ["bash", str(SCRIPT), "wrap", "sh", "-c", WATCHED],
            capture_output=True,
            text=True,
            env=_agent_env(tmp_path, session="sess-1"),
        )
        assert result.returncode == 3, result.stderr
        assert result.stdout.strip() != "bare", "no watcher was armed"
        assert other.poll() is None, "the other session's watcher was killed"
    finally:
        other.kill()
        other.wait()


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen")
def test_wrap_passes_a_verify_call_straight_through(
    tmp_path: Path, process_named
) -> None:
    """`git log --show-signature` runs the signing program once per commit.

    Those calls never reach the key, so they get no watcher and no
    display probe — `wrap` execs the program at once.
    """
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "ssh-keygen", "-Y", "verify"],
        capture_output=True,
        text=True,
        env=_wrap_env(tmp_path),
    )
    assert result.returncode != 0
    assert "verify" in result.stderr, "ssh-keygen itself did not run"
    assert not (tmp_path / "magpie-gpg-touch").exists()


def _verify_through_wrapper(
    tmp_path: Path, mode: int, *args: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run `wrap gpg ARGS` over a trust database with *mode*, with a gpg that reports its call."""
    home, shim, temp = tmp_path / "gnupg", tmp_path / "shim", tmp_path / "temp"
    for folder in (home, shim, temp):
        folder.mkdir()
    db = home / "trustdb.gpg"
    db.write_text("trust")
    db.chmod(mode)
    _executable(
        shim / "gpg",
        '#!/bin/bash\necho "args $*"\nwhile [ $# -gt 0 ]; do\n'
        'if [ "$1" = --trustdb-name ]; then echo "copy $(cat "$2") $(ls -l "$2" | cut -c1-10)"; fi\n'
        'shift\ndone\nexit 3\n',
    )
    env = {
        **_wrap_env(tmp_path),
        "GNUPGHOME": str(home),
        "TMPDIR": str(temp),
        "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}",
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "gpg", *args], capture_output=True, text=True, env=env
    )
    return result, temp


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file")
def test_wrap_verifies_with_a_copy_of_a_read_only_trust_database(tmp_path: Path) -> None:
    """gpg stops when it cannot open trustdb.gpg for writing, as under the sandbox."""
    result, temp = _verify_through_wrapper(
        tmp_path, 0o400, "--status-fd=1", "--verify", "a b.sig", "-"
    )
    assert "copy trust -rw-------" in result.stdout
    assert "--status-fd=1 --verify a b.sig -" in result.stdout
    assert result.returncode == 3, "gpg's own status is the answer"
    assert not list(temp.iterdir()), "the copy is removed"


@pytest.mark.parametrize(
    ("mode", "args"),
    [
        (0o600, ["--verify", "a.sig"]),
        (0o000, ["--verify", "a.sig"]),
        (0o400, ["--list-keys"]),
        (0o400, ["--homedir", "elsewhere", "--verify", "a.sig"]),
        (0o400, ["--trustdb-name=own.gpg", "--verify", "a.sig"]),
    ],
)
def test_wrap_leaves_other_gpg_calls_alone(tmp_path: Path, mode: int, args: list[str]) -> None:
    result, _temp = _verify_through_wrapper(tmp_path, mode, *args)
    assert result.stdout == f"args {' '.join(args)}\n"
    assert result.returncode == 3


@pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("ssh-keygen") is None,
    reason="needs git and ssh-keygen",
)
def test_git_signs_a_commit_through_the_wrapper(tmp_path: Path, process_named) -> None:
    """End to end: `gpg.ssh.program` names the symlink and git commits.

    A software key stands in for the hardware one, so the real
    `ssh-keygen -Y sign` signs without a touch.
    A shim ahead of it on PATH waits until the watcher observes the
    operation, rather than racing its startup against a fixed delay.
    """
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    link = scripts / "gpg-touch-wrap-ssh-keygen"
    link.symlink_to(SCRIPT)

    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    real_ssh_keygen = shutil.which("ssh-keygen")
    assert real_ssh_keygen is not None
    shim = shim_dir / "ssh-keygen"
    release = tmp_path / "release-signer"
    os.mkfifo(release)
    _executable(
        shim,
        f'#!/bin/bash\nif ! IFS= read -r -t 45 observed < "{release}"; then\n'
        'echo "timed out waiting for watcher observation" >&2\nexit 1\nfi\n'
        '[ "$observed" = sign ] || exit 1\n'
        f'exec "{real_ssh_keygen}" "$@"\n',
    )

    key = tmp_path / "key"
    subprocess.run(
        [real_ssh_keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
        check=True,
    )

    repo = tmp_path / "repo"
    repo.mkdir()
    window, _shown = _fake_window(tmp_path, 0)
    env = {
        **_wrap_env(tmp_path),
        "MAGPIE_GPG_TOUCH_DEBUG": "1",
        # The handshake reads the watcher's xtrace for "+ saw_operation=1";
        # pin the prefix so an exported PS4 cannot hide it.
        "PS4": "+ ",
        # A stalled handshake must not draw a real window on the host.
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
        "PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    # The key file is the only key this signature may reach. With
    # SSH_AUTH_SOCK set, `ssh-keygen -Y sign` first asks that agent whether
    # it holds the key, and an agent that never answers (a launchd
    # ssh-agent that keeps failing to start, say) blocks the signature
    # forever while the watcher reads the wait as a touch.
    env.pop("SSH_AUTH_SOCK", None)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        # Run git in its own session with a deadline. If a signature blocks,
        # the test fails and git, the wrapper and the signer are killed,
        # instead of hanging the suite and the pre-commit run around it.
        proc = subprocess.Popen(
            ["git", *args],
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            # The group may have ended between the deadline and the kill.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            pytest.fail(f"git {args[0]} was still running after 60 s\n{stdout}{stderr}")
        return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)

    assert git("init", "-q").returncode == 0
    for key_name, value in [
        ("gpg.format", "ssh"),
        ("user.signingkey", str(key)),
        ("commit.gpgsign", "true"),
        ("gpg.ssh.program", str(link)),
    ]:
        assert git("config", key_name, value).returncode == 0

    log = tmp_path / "magpie-gpg-touch" / "watcher.log"

    def observed() -> bool:
        return log.exists() and "+ saw_operation=1" in log.read_text()

    # RDWR keeps the FIFO open without blocking before the shim starts.
    # Its own descriptor, not git's stdin, carries the release: git still
    # supplies the real commit payload to ssh-keygen for signing.
    with (
        os.fdopen(os.open(release, os.O_RDWR | os.O_NONBLOCK), "wb", buffering=0) as go,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        pending = executor.submit(
            git, "commit", "-q", "--allow-empty", "-m", "signed through the wrapper"
        )
        try:
            assert _wait_for(lambda: observed() or pending.done(), timeout=30), (
                "watcher did not observe signing within 30 seconds:\n"
                + (log.read_text() if log.exists() else "no watcher log")
            )
            assert observed(), "git finished before the watcher observed signing:\n" + (
                log.read_text() if log.exists() else "no watcher log"
            )
        finally:
            # Also release on assertion failure so git can exit and the
            # wrapper can tear down its watcher and registration normally.
            go.write(b"sign\n")
            commit = pending.result()
        trace = log.read_text() if log.exists() else "no watcher log"
    assert commit.returncode == 0, f"{commit.stderr}\n{trace}"

    shown = git("cat-file", "-p", "HEAD")
    assert "gpgsig " in shown.stdout, "the commit was not signed"

    assert _no_registrations(tmp_path)
    assert log.exists(), "no watcher ran for the signature"
    assert "signing_in_flight" in log.read_text()


# --------------------------------------------------------- ownership ---
#
# Every signing context owns its own watcher and can only ever tear down
# that one. The tests below are the concurrency the single shared
# `watcher.pid` could not survive: two agent sessions signing at once, a
# terminal git signing next to one, and a session that died without
# disarming.


def _hook_env(runtime_root: Path) -> dict[str, str]:
    """A hook's environment with the display probe short-circuited.

    ``MAGPIE_GPG_TOUCH_DRY_RUN`` is no use here: it makes ``arm`` report
    its decision instead of spawning, and what these tests exercise is
    the spawning.
    """
    # A global FIDO signing key would skip the OpenPGP touch-policy cache.
    env = _isolated_git_env()
    env.pop("CLAUDECODE", None)
    return {
        **env,
        **NO_CARD,
        "XDG_RUNTIME_DIR": str(runtime_root),
        "MAGPIE_GPG_TOUCH_ASSUME_GUI": "1",
    }


def _owners_dir(runtime_root: Path) -> Path:
    return runtime_root / "magpie-gpg-touch" / "owners"


def _registration(runtime_root: Path, session: str) -> Path:
    return _owners_dir(runtime_root) / f"s-{session}"


def _read_registration(runtime_root: Path, session: str) -> tuple[int, int]:
    owner, watcher = _registration(runtime_root, session).read_text().split()[:2]
    return int(owner), int(watcher)


def _arm_session(runtime_root: Path, session: str, command: str = "git commit -m x"):
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps({"session_id": session, "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        env=_hook_env(runtime_root),
    )
    assert result.returncode == 0, result.stderr
    return result


def _disarm_session(runtime_root: Path, session: str):
    result = subprocess.run(
        ["bash", str(SCRIPT), "disarm"],
        input=json.dumps({"session_id": session}),
        capture_output=True,
        text=True,
        env=_hook_env(runtime_root),
    )
    assert result.returncode == 0, result.stderr
    return result


def _hook(
    runtime_root: Path,
    mode: str,
    session: str,
    tool: str,
    command: str,
    extra: dict[str, object] | None = None,
    background_wait: int | None = None,
) -> None:
    """One hook call as the harness makes it: the session and the tool call.

    ``extra`` holds payload fields the harness sends for some calls only;
    ``background_wait`` shortens the watch on a command in the background.
    """
    env = _hook_env(runtime_root)
    if background_wait is not None:
        env["MAGPIE_GPG_TOUCH_BACKGROUND_WAIT"] = str(background_wait)
    result = subprocess.run(
        ["bash", str(SCRIPT), mode],
        input=json.dumps(
            {
                "session_id": session,
                "tool_use_id": tool,
                "tool_input": {"command": command},
                **(extra or {}),
            }
        ),
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr


def _wait_gone(pid: int, timeout: float = 5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _alive(pid):
        time.sleep(0.05)
    return not _alive(pid)


def test_two_sessions_get_their_own_watchers(tmp_path: Path) -> None:
    """Arming twice registers two owners, not one that overwrote the other.

    The single pid file this replaces kept one pid, so the watcher armed
    first became unreachable the moment the second one registered -- and
    an unreachable watcher is one nothing can take down.
    """
    _arm_session(tmp_path, "aaa")
    _arm_session(tmp_path, "bbb")
    try:
        _, first = _read_registration(tmp_path, "aaa")
        _, second = _read_registration(tmp_path, "bbb")
        assert first != second
        assert _alive(first) and _alive(second)
    finally:
        _disarm_session(tmp_path, "aaa")
        _disarm_session(tmp_path, "bbb")


def test_disarm_leaves_another_sessions_watcher_alone(tmp_path: Path) -> None:
    """One session finishing a command must not blind another mid-signature."""
    _arm_session(tmp_path, "aaa")
    _arm_session(tmp_path, "bbb")
    _, mine = _read_registration(tmp_path, "aaa")
    _, theirs = _read_registration(tmp_path, "bbb")
    try:
        _disarm_session(tmp_path, "bbb")
        assert _wait_gone(theirs), "disarm left its own watcher running"
        assert _alive(mine), "another session's disarm killed this session's watcher"
        assert _registration(tmp_path, "aaa").exists()
        assert not _registration(tmp_path, "bbb").exists()
    finally:
        _disarm_session(tmp_path, "aaa")


def test_rearming_the_same_session_keeps_one_watcher(tmp_path: Path) -> None:
    """A second command in the same session reuses that session's watcher."""
    _arm_session(tmp_path, "aaa")
    _, first = _read_registration(tmp_path, "aaa")
    try:
        _arm_session(tmp_path, "aaa")
        _, second = _read_registration(tmp_path, "aaa")
        assert first == second
        assert _alive(first)
    finally:
        _disarm_session(tmp_path, "aaa")


def test_a_parallel_command_does_not_disarm_its_sibling(tmp_path: Path) -> None:
    """A tool call that ends takes down its own watcher and no sibling's.

    An agent runs Bash calls in parallel, and every one of them ends in a
    disarm, an `ls` that armed nothing included. Keyed by session alone,
    that disarm took down the watcher of the `git fetch` still waiting for
    its touch.
    """
    _hook(tmp_path, "arm", "par", "toolu_fetch", "git fetch origin")
    _hook(tmp_path, "arm", "par", "toolu_commit", "git commit -m x")
    try:
        fetch = _read_registration(tmp_path, "par.toolu_fetch")[1]
        commit = _read_registration(tmp_path, "par.toolu_commit")[1]
        assert fetch != commit
        _hook(tmp_path, "disarm", "par", "toolu_ls", "ls")
        assert _alive(fetch) and _alive(commit), "an unrelated command disarmed them"

        _hook(tmp_path, "disarm", "par", "toolu_commit", "git commit -m x")
        assert _wait_gone(commit), "disarm left its own watcher running"
        assert _alive(fetch), "a sibling's disarm killed this command's watcher"
        assert _context_file(tmp_path, "par.toolu_fetch").exists()

        _hook(tmp_path, "disarm", "par", "toolu_fetch", "git fetch origin")
        assert _wait_gone(fetch)
        assert _no_registrations(tmp_path)
    finally:
        _disarm_session(tmp_path, "par")


#: What Claude Code sends when a command went to the background: the call has
#: "finished", with a task id and no output, while the command still runs.
_BACKGROUNDED: dict[str, object] = {
    "hook_event_name": "PostToolUse",
    "tool_response": {"stdout": "", "stderr": "", "backgroundTaskId": "b1"},
}


def test_a_command_in_the_background_stays_watched_for_a_while(tmp_path: Path) -> None:
    """The call ends at launch, before the command has asked for its touch."""
    fetch = ("bg", "toolu_1", "git fetch origin")
    _hook(tmp_path, "arm", *fetch, background_wait=3)
    try:
        watcher = _read_registration(tmp_path, "bg.toolu_1")[1]
        _hook(tmp_path, "disarm", *fetch, extra=_BACKGROUNDED)
        time.sleep(1)
        assert _alive(watcher), "launching in the background ended the watch"
        assert _context_file(tmp_path, "bg.toolu_1").exists()

        assert _wait_gone(watcher, timeout=15), "the watch never ended"
        assert _no_registrations(tmp_path), "the ended watch left its registration"
        assert not _context_file(tmp_path, "bg.toolu_1").exists()
    finally:
        _disarm_session(tmp_path, "bg")


@pytest.mark.parametrize("event", ["PostToolUseFailure", "PermissionDenied"])
def test_a_background_command_that_never_started_is_not_kept(
    tmp_path: Path, event: str
) -> None:
    """Asking for the background is not enough: nothing runs, so nothing waits."""
    fetch = ("no", "toolu_1", "git fetch origin")
    asked: dict[str, object] = {
        "hook_event_name": event,
        "tool_input": {"command": fetch[2], "run_in_background": True},
    }
    _hook(tmp_path, "arm", *fetch)
    try:
        watcher = _read_registration(tmp_path, "no.toolu_1")[1]
        _hook(tmp_path, "disarm", *fetch, extra=asked)
        assert _wait_gone(watcher)
        assert _no_registrations(tmp_path)
    finally:
        _disarm_session(tmp_path, "no")


def test_a_background_command_that_armed_nothing_leaves_nothing(tmp_path: Path) -> None:
    """Only a command that has a watcher gets a mark to keep it."""
    _hook(tmp_path, "arm", "nil", "toolu_1", "git fetch origin")
    try:
        _hook(tmp_path, "disarm", "nil", "toolu_ls", "sleep 60", extra=_BACKGROUNDED)
        assert not list(tmp_path.rglob("*toolu_ls*"))
    finally:
        _disarm_session(tmp_path, "nil")


@pytest.mark.skipif(
    Path("/proc/net/unix").exists(),
    reason="the kernel's socket table cannot be stubbed, lsof's rows can",
)
def test_a_background_watch_never_ends_under_a_waiting_touch(
    tmp_path: Path, monkeypatch, stand_ins
) -> None:
    """A touch asked for just before the time is up keeps its window."""
    probes = tmp_path / "probes"
    probes.mkdir()
    rows = tmp_path / "rows"
    sock = "/nonexistent/agent.sock"
    _executable(probes / "gpgconf", "#!/bin/sh\nexit 0\n")
    _executable(probes / "lsof", f"#!/bin/sh\ncat '{rows}'\n")
    stand_ins(probes)
    monkeypatch.setenv("SSH_AUTH_SOCK", sock)

    fetch = ("wait", "toolu_1", "git fetch origin")
    rows.write_text("")
    _hook(tmp_path, "arm", *fetch, background_wait=2)
    try:
        watcher = _read_registration(tmp_path, "wait.toolu_1")[1]
        rows.write_text(f"{sock}\n")
        _hook(tmp_path, "disarm", *fetch, extra=_BACKGROUNDED)
        time.sleep(5)
        assert _alive(watcher), "the watch ended while the key was waiting"

        rows.write_text("")
        assert _wait_gone(watcher, timeout=15), "the watch outlived the touch"
        assert _no_registrations(tmp_path)
    finally:
        _disarm_session(tmp_path, "wait")


def test_ending_the_session_ends_a_background_watch(tmp_path: Path) -> None:
    """A disarm that names no command still takes everything down at once."""
    fetch = ("end", "toolu_1", "git fetch origin")
    _hook(tmp_path, "arm", *fetch)
    try:
        watcher = _read_registration(tmp_path, "end.toolu_1")[1]
        _hook(tmp_path, "disarm", *fetch, extra=_BACKGROUNDED)
        assert _alive(watcher)
    finally:
        _disarm_session(tmp_path, "end")
    assert _wait_gone(watcher)
    assert _no_registrations(tmp_path)


def test_a_disarm_without_a_tool_call_ends_the_whole_session(tmp_path: Path) -> None:
    """With no command named, every watcher of that session goes, no other's."""
    _hook(tmp_path, "arm", "all", "toolu_1", "git commit -m x")
    _hook(tmp_path, "arm", "all", "toolu_2", "git commit -m y")
    _hook(tmp_path, "arm", "all-2", "toolu_3", "git commit -m z")
    try:
        mine = [_read_registration(tmp_path, f"all.toolu_{n}")[1] for n in (1, 2)]
        other = _read_registration(tmp_path, "all-2.toolu_3")[1]
        _disarm_session(tmp_path, "all")
        assert all(_wait_gone(pid) for pid in mine)
        assert _alive(other), "a session whose name starts the same was disarmed"
    finally:
        _disarm_session(tmp_path, "all")
        _disarm_session(tmp_path, "all-2")


@pytest.mark.skipif(
    Path("/proc/net/unix").exists(),
    reason="the kernel's socket table cannot be stubbed, lsof's rows can",
)
def test_a_sibling_counts_from_the_sessions_first_baseline(
    tmp_path: Path, monkeypatch, stand_ins
) -> None:
    """A command armed while another waits must not count that one's connection.

    Its own count would include it, so once the first touch lands the count
    is back at that baseline and the second command, still waiting, would
    have no window.
    """
    probes = tmp_path / "probes"
    probes.mkdir()
    rows = tmp_path / "rows"
    sock = "/nonexistent/agent.sock"
    _executable(probes / "gpgconf", "#!/bin/sh\nexit 0\n")
    _executable(probes / "lsof", f"#!/bin/sh\ncat '{rows}'\n")
    stand_ins(probes)
    monkeypatch.setenv("SSH_AUTH_SOCK", sock)

    def baseline(owner: str) -> str:
        return _registration(tmp_path, owner).read_text().split()[2]

    try:
        rows.write_text(f"{sock}\n")
        _hook(tmp_path, "arm", "base", "toolu_a", "git fetch origin")
        rows.write_text(f"{sock}\n{sock}\n")
        _hook(tmp_path, "arm", "base", "toolu_b", "git push origin main")
        assert (baseline("base.toolu_a"), baseline("base.toolu_b")) == ("1", "1")

        # Another session has no sibling to take a count from.
        _hook(tmp_path, "arm", "lone", "toolu_c", "git push origin main")
        assert baseline("lone.toolu_c") == "2"
    finally:
        _disarm_session(tmp_path, "base")
        _disarm_session(tmp_path, "lone")


def test_watcher_outlives_the_shell_the_hook_ran_in(tmp_path: Path) -> None:
    """The owner is the harness, not the ``sh -c`` it runs the hook through.

    Claude Code on Linux wraps a hook command in a shell that exits as
    soon as the hook returns; a watcher that took that shell for its
    owner ended on its first poll, before the key had blocked.
    """
    result = subprocess.run(
        ["sh", "-c", f"bash '{SCRIPT}' arm"],
        input=json.dumps(
            {"session_id": "wrapped", "tool_input": {"command": "git commit -m x"}}
        ),
        capture_output=True,
        text=True,
        env=_hook_env(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    try:
        owner, watcher = _read_registration(tmp_path, "wrapped")
        assert owner == os.getpid()
        time.sleep(1)
        assert _alive(watcher)
    finally:
        _disarm_session(tmp_path, "wrapped")


def _arm_with_transcript(
    runtime_root: Path, transcript: Path, session: str, tool: str, **payload: str
) -> int:
    """Arm for a fetch as Claude Code does, naming the transcript; the watcher's pid."""
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps(
            {
                "session_id": session,
                "tool_use_id": tool,
                "transcript_path": str(transcript),
                "tool_input": {"command": "git fetch origin"},
                **payload,
            }
        ),
        capture_output=True,
        text=True,
        env=_hook_env(runtime_root),
    )
    assert result.returncode == 0, result.stderr
    return _read_registration(runtime_root, f"{session}.{tool}")[1]


def _record(transcript: Path, *results: dict[str, object]) -> None:
    """Append one line of tool results, as Claude Code writes them."""
    content = [{"type": "tool_result", **result} for result in results]
    line = {"type": "user", "message": {"role": "user", "content": content}}
    transcript.parent.mkdir(parents=True, exist_ok=True)
    with transcript.open("a") as f:
        f.write(json.dumps(line, separators=(",", ":")) + "\n")


def _refused(tool: str) -> dict[str, object]:
    return {"tool_use_id": tool, "is_error": True, "content": "blocked by a hook"}


def test_a_command_that_never_ran_ends_its_watch(tmp_path: Path) -> None:
    """Blocked by another hook, or rejected at the prompt: no disarm comes."""
    transcript = tmp_path / "sess.jsonl"
    transcript.write_text("{}\n")
    refused = _arm_with_transcript(tmp_path, transcript, "nr", "toolu_1")
    waiting = _arm_with_transcript(tmp_path, transcript, "nr", "toolu_2")
    try:
        _record(transcript, _refused("toolu_1"))
        assert _wait_gone(refused, timeout=15), "a refused command stayed watched"
        assert not _registration(tmp_path, "nr.toolu_1").exists()
        assert not _context_file(tmp_path, "nr.toolu_1").exists()
        assert _alive(waiting), "its sibling's watcher went with it"
        assert _registration(tmp_path, "nr.toolu_2").exists()
    finally:
        _disarm_session(tmp_path, "nr")


def test_only_a_refusal_of_this_very_command_ends_its_watch(tmp_path: Path) -> None:
    """Not a launch in the background, not another call's error, not a quote of the id."""
    transcript = tmp_path / "sess.jsonl"
    # Older than the command, so never looked at.
    _record(transcript, _refused("toolu_1"))
    watcher = _arm_with_transcript(tmp_path, transcript, "own", "toolu_1")
    try:
        launched: dict[str, object] = {**_refused("toolu_1"), "is_error": False}
        quoted = json.dumps(_refused("toolu_1"), separators=(",", ":"))
        _record(transcript, launched, _refused("toolu_2"))
        _record(transcript, {**_refused("toolu_3"), "content": quoted})
        with transcript.open("a") as f:
            f.write('{"half a line": "tool_use_id":"toolu_1"')
        time.sleep(4)
        assert _alive(watcher)
        assert _registration(tmp_path, "own.toolu_1").exists()
    finally:
        _disarm_session(tmp_path, "own")


def test_a_subagents_refusal_is_read_from_its_own_transcript(tmp_path: Path) -> None:
    """The payload names the main transcript; the subagent's calls are beside it."""
    transcript = tmp_path / "sess.jsonl"
    transcript.write_text("{}\n")
    watcher = _arm_with_transcript(
        tmp_path, transcript, "sub", "toolu_1", agent_id="a1"
    )
    try:
        _record(tmp_path / "sess" / "subagents" / "agent-a1.jsonl", _refused("toolu_1"))
        assert _wait_gone(watcher, timeout=15)
        assert _no_registrations(tmp_path)
    finally:
        _disarm_session(tmp_path, "sub")


def test_a_watcher_without_a_transcript_waits_for_its_disarm(tmp_path: Path) -> None:
    watcher = _arm_with_transcript(tmp_path, tmp_path / "missing", "none", "toolu_1")
    try:
        time.sleep(3)
        assert _alive(watcher)
    finally:
        _disarm_session(tmp_path, "none")


@pytest.mark.skipif(
    Path("/proc/net/unix").exists(),
    reason="the kernel's socket table cannot be stubbed, lsof can",
)
def test_the_longest_wait_is_counted_in_time_not_in_polls(
    tmp_path: Path, monkeypatch, stand_ins
) -> None:
    """Each poll runs lsof, and a slow one must not stretch the limit."""
    probes = tmp_path / "probes"
    probes.mkdir()
    _executable(probes / "gpgconf", "#!/bin/sh\nexit 0\n")
    _executable(probes / "lsof", "#!/bin/sh\nsleep 1\n")
    stand_ins(probes)
    monkeypatch.setenv("SSH_AUTH_SOCK", "/nonexistent/agent.sock")
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_MAX_WAIT", "3")
    _hook(tmp_path, "arm", "max", "toolu_1", "git fetch origin")
    try:
        watcher = _read_registration(tmp_path, "max.toolu_1")[1]
        assert _wait_gone(watcher, timeout=9), "the limit counted polls, not seconds"
        assert _no_registrations(tmp_path), "the ended watch left its registration"
    finally:
        _disarm_session(tmp_path, "max")


def test_a_dead_owners_watcher_is_swept(tmp_path: Path) -> None:
    """A session that died without disarming leaves nothing behind.

    Without the sweep the watcher stays up to MAX_WAIT, and so does any
    window it had raised -- the overlay that will not go away.
    """
    dead = subprocess.Popen(["true"])
    dead.wait()
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    # A real watcher: nothing else is ever signalled. Where `ps` is denied it
    # is not signalled either, and leaves once its registration is gone.
    context = tmp_path / "magpie-gpg-touch" / "context" / "s-ghost"
    orphan = subprocess.Popen(
        ["bash", str(SCRIPT.resolve()), "_watch"],
        env={**_hook_env(tmp_path), "MAGPIE_GPG_TOUCH_CONTEXT": str(context)},
        start_new_session=True,
    )
    (owners / "s-ghost").write_text(f"{dead.pid} {orphan.pid}\n")
    try:
        _arm_session(tmp_path, "live")
        assert not (owners / "s-ghost").exists(), "the dead owner was not swept"
        # Reaped rather than signalled: a zombie child still answers
        # kill(pid, 0), so only wait() tells us it is really gone.
        try:
            orphan.wait(timeout=20)
        except subprocess.TimeoutExpired:  # pragma: no cover - failure path
            pytest.fail("the orphaned watcher was left running")
    finally:
        _disarm_session(tmp_path, "live")
        if orphan.poll() is None:
            orphan.kill()
        orphan.wait()


class _LeaseProbe:
    """One ``_lease-probe``, which keeps a lease it won until it is let go.

    ``pause`` names commands and patterns, each separated by ``|``: the probe
    stops right before (``before``) or after (``after``) its first call of
    such a command with an argument a pattern matches, until ``resume``. That forces an
    interleaving instead of hoping for it.
    """

    def __init__(self, root: Path, pause: tuple[str, str, str] | None = None) -> None:
        env = _hook_env(root)
        script = SCRIPT
        self._paused = self._go = None
        if pause:
            when, commands, patterns = pause
            matches = " || ".join(f"$arg == {pattern}" for pattern in patterns.split("|"))
            shims = Path(tempfile.mkdtemp(dir=root, prefix="shims-"))
            self._paused, self._go = shims / "paused", shims / "go"
            for command in commands.split("|"):
                real = shutil.which(command)
                shim = shims / command
                shim.write_text(
                    "#!/bin/bash\n"
                    f'run() {{ "{real}" "$@"; }}\n'
                    "stop() {\n"
                    f'    [[ -e "{self._paused}" ]] && return\n'
                    f'    : >"{self._paused}"\n'
                    f'    for _ in {{1..1500}}; do [[ -e "{self._go}" ]] && return; sleep 0.02; done\n'
                    "}\n"
                    "hit=0\n"
                    f'for arg in "$@"; do [[ {matches} ]] && hit=1; done\n'
                    + (
                        '(( hit )) && stop\nrun "$@"\n'
                        if when == "before"
                        else 'run "$@"; status=$?\n(( hit )) && stop\nexit "$status"\n'
                    )
                )
                shim.chmod(0o755)
            script = _script_with(shims)
        self._process = subprocess.Popen(
            ["bash", str(script), "_lease-probe", "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )

    @property
    def pid(self) -> int:
        return self._process.pid

    def wait_paused(self) -> None:
        assert self._paused is not None
        deadline = time.monotonic() + 20
        while not self._paused.exists():
            assert self._process.poll() is None, "the probe ended before the pause"
            assert time.monotonic() < deadline, "the probe never reached the pause"
            time.sleep(0.01)

    def resume(self) -> None:
        assert self._go is not None
        self._go.touch()

    def verdict(self) -> str:
        assert self._process.stdout is not None
        return self._process.stdout.readline().strip()

    def let_go(self) -> None:
        """End the hold and wait for the probe to give the lease back."""
        assert self._process.stdin is not None
        self._process.stdin.close()
        assert self._process.wait(timeout=30) == 0

    def close(self) -> None:
        if self._go is not None:
            self._go.touch()
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait()
        for stream in (self._process.stdin, self._process.stdout):
            if stream is not None:
                stream.close()


@pytest.fixture
def lease_probe(tmp_path: Path) -> Iterator[Callable[..., _LeaseProbe]]:
    (tmp_path / "magpie-gpg-touch").mkdir()
    probes: list[_LeaseProbe] = []

    def start(pause: tuple[str, str, str] | None = None) -> _LeaseProbe:
        probes.append(_LeaseProbe(tmp_path, pause))
        return probes[-1]

    yield start
    for probe in probes:
        probe.close()


def _dead_lease(root: Path) -> None:
    lock = root / "magpie-gpg-touch" / "window.lock"
    lock.mkdir()
    dead = subprocess.Popen(["true"])
    dead.wait()
    (lock / "holder").symlink_to(str(dead.pid))


# Right before a caller that saw a dead holder takes the lease over.
_BEFORE_TAKEOVER = ("before", "ln|perl", "*/after.*")


def test_only_one_watcher_holds_the_window_lease(lease_probe) -> None:
    """The window is the one thing that must stay single.

    Watchers are per owner, so the lease is what keeps two of them from
    drawing two windows for the same touch. The winner keeps the lease
    until both have answered, however far apart they start.
    """
    probes = [lease_probe(), lease_probe()]
    assert sorted(p.verdict() for p in probes) == ["held", "taken"]


def test_a_lease_is_never_seen_without_its_holder(lease_probe) -> None:
    """A caller stopped between creating the directory and claiming the
    lease does not hold it, so another may take it, and then only that one."""
    slow = lease_probe(("after", "mkdir", "*/window.lock"))
    slow.wait_paused()
    fast = lease_probe()
    assert fast.verdict() == "held"
    slow.resume()
    assert slow.verdict() == "taken"


def test_an_empty_lease_directory_does_not_block_the_window(tmp_path: Path, lease_probe) -> None:
    """Left by a watcher that died before it claimed the lease."""
    (tmp_path / "magpie-gpg-touch" / "window.lock").mkdir()
    assert lease_probe().verdict() == "held"


def test_the_lease_is_reclaimed_from_a_dead_holder(tmp_path: Path, lease_probe) -> None:
    """A holder that died mid-touch must not lock the window out for good,
    nor must the one that took over from it."""
    _dead_lease(tmp_path)
    for _ in range(2):
        heir = lease_probe()
        assert heir.verdict() == "held"
        assert lease_probe().verdict() == "taken"
        heir.close()
    assert lease_probe().verdict() == "held"


def test_only_one_caller_reclaims_a_dead_holders_lease(tmp_path: Path, lease_probe) -> None:
    """Both see the dead holder; the slower one must not undo the faster
    one's takeover."""
    _dead_lease(tmp_path)
    slow = lease_probe(_BEFORE_TAKEOVER)
    slow.wait_paused()
    fast = lease_probe()
    assert fast.verdict() == "held"
    slow.resume()
    assert slow.verdict() == "taken"
    assert lease_probe().verdict() == "taken", "the takeover was undone"


def test_a_late_reclaim_leaves_a_newer_lease_alone(tmp_path: Path, lease_probe) -> None:
    """The dead lease was taken over, given back and taken afresh while the
    slow caller was still about to reclaim it."""
    _dead_lease(tmp_path)
    slow = lease_probe(_BEFORE_TAKEOVER)
    slow.wait_paused()
    heir = lease_probe()
    assert heir.verdict() == "held"
    heir.let_go()
    newer = lease_probe()
    assert newer.verdict() == "held"
    slow.resume()
    assert slow.verdict() == "taken"
    assert lease_probe().verdict() == "taken", "the newer lease was undone"


def test_a_slow_release_leaves_the_next_lease_alone(tmp_path: Path, lease_probe) -> None:
    """Giving a lease back takes its directory away in one step, so clearing
    it up cannot reach the lease of whoever comes next."""
    first = lease_probe(("before", "rmdir", "*.released.*"))
    assert first.verdict() == "held"
    assert first._process.stdin is not None
    first._process.stdin.close()
    first.wait_paused()
    lock = tmp_path / "magpie-gpg-touch" / "window.lock"
    if lock.exists():
        pytest.fail("the lease was still in place when its remains were cleared")
    second = lease_probe()
    assert second.verdict() == "held"
    first.resume()
    assert first._process.wait(timeout=30) == 0
    assert lease_probe().verdict() == "taken", "the release undid the next lease"


def test_wrap_registers_itself_and_leaves_other_owners_alone(tmp_path: Path) -> None:
    """A terminal git gets its own watcher beside any session's.

    It used to reuse whatever watcher happened to be up, which made a
    terminal signature's window depend on an unrelated agent session's
    disarm timing.
    """
    other = subprocess.Popen(["sleep", "30"])
    alive_owner = os.getpid()
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    (owners / "s-elsewhere").write_text(f"{alive_owner} {other.pid}\n")
    try:
        result = subprocess.run(
            [
                "bash",
                str(SCRIPT),
                "wrap",
                "sh",
                "-c",
                'cat "$MAGPIE_GPG_TOUCH_REGISTRATION"',
            ],
            capture_output=True,
            text=True,
            env=_wrap_env(tmp_path),
        )
        assert result.returncode == 0, result.stderr
        mine = int(result.stdout.split()[1])
        assert mine != other.pid, "the wrapper reused somebody else's watcher"
        assert _wait_gone(mine), "the wrapper's own watcher outlived it"
        assert (owners / "s-elsewhere").read_text().split()[1] == str(other.pid)
        assert other.poll() is None, "the other owner's watcher was killed"
    finally:
        other.kill()
        other.wait()


# ---------------------------------------------------------------- context ---
#
# What the window says the touch is *for*. The window scripts themselves
# are display code this package does not import (see the pyproject note);
# what is tested here is the shell half — what gets recorded, when it is
# refreshed, and that it is gone once nothing is signing.


def _context_file(runtime_root: Path, session: str) -> Path:
    return runtime_root / "magpie-gpg-touch" / "context" / f"s-{session}"


def _context(runtime_root: Path, session: str) -> tuple[str, str]:
    """The recorded (cwd, command) for a session."""
    cwd, command = _context_file(runtime_root, session).read_text().split("\n")[:2]
    return cwd, command


def _arm_session_in(
    runtime_root: Path, session: str, cwd: str, command: str = "git commit -m x"
):
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps(
            {"session_id": session, "cwd": cwd, "tool_input": {"command": command}}
        ),
        capture_output=True,
        text=True,
        env=_hook_env(runtime_root),
    )
    assert result.returncode == 0, result.stderr
    return result


def _transform(mode: str, text: str) -> str:
    result = subprocess.run(
        ["bash", str(SCRIPT), mode, text],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.rstrip("\n")


def test_arm_records_the_directory_and_command(tmp_path: Path) -> None:
    _arm_session_in(tmp_path, "ctx", "/srv/checkout", "git commit -m hello")
    try:
        assert _context(tmp_path, "ctx") == ("/srv/checkout", "git commit -m hello")
    finally:
        _disarm_session(tmp_path, "ctx")


def test_a_payload_without_a_cwd_still_records_the_command(tmp_path: Path) -> None:
    """A harness that sends no cwd loses the line, not the window.

    The hook's own directory is not a stand-in: it is the harness's,
    which is not where the blocked command runs.
    """
    _arm_session(tmp_path, "nocwd", command="git push origin main")
    try:
        assert _context(tmp_path, "nocwd") == ("", "git push origin main")
    finally:
        _disarm_session(tmp_path, "nocwd")


def test_a_rider_refreshes_the_context_under_the_same_watcher(tmp_path: Path) -> None:
    """The second command in a session is the one the window should name.

    It arms into a watcher that already exists and returns early, so the
    context has to be written before that return — and read by the
    watcher from the file rather than held in its environment.
    """
    _arm_session_in(tmp_path, "ride", "/first", "git commit -m one")
    first_watcher = _read_registration(tmp_path, "ride")[1]
    try:
        _arm_session_in(tmp_path, "ride", "/second", "git push origin main")
        assert _read_registration(tmp_path, "ride")[1] == first_watcher
        assert _context(tmp_path, "ride") == ("/second", "git push origin main")
    finally:
        _disarm_session(tmp_path, "ride")


def test_disarm_forgets_the_context(tmp_path: Path) -> None:
    _arm_session_in(tmp_path, "gone", "/srv/checkout")
    _disarm_session(tmp_path, "gone")
    assert not _context_file(tmp_path, "gone").exists()


def test_the_context_of_a_dead_owner_is_swept(tmp_path: Path) -> None:
    """A crashed session leaves no stale command behind for the next window."""
    dead = subprocess.Popen(["sh", "-c", "exit 0"])
    dead.wait()
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    (owners / "s-crashed").write_text(f"{dead.pid} {dead.pid}\n")
    context = _context_file(tmp_path, "crashed")
    context.parent.mkdir(parents=True, exist_ok=True)
    context.write_text("/gone\ngit commit -m stale\n")

    _arm_session_in(tmp_path, "live", "/srv/checkout")
    try:
        assert not context.exists()
    finally:
        _disarm_session(tmp_path, "live")


def test_wrap_records_its_own_directory_and_command(tmp_path: Path) -> None:
    """The wrapper is the command's own process, so `$PWD` is the answer."""
    workdir = tmp_path / "work"
    workdir.mkdir()
    runtime = tmp_path / "run"
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "sh", "-c", "exit 0"],
        capture_output=True,
        text=True,
        cwd=workdir,
        env={**_wrap_env(runtime), "MAGPIE_GPG_TOUCH_ASSUME_GUI": "1"},
    )
    assert result.returncode == 0, result.stderr
    # The wrapper cleans up on exit, so the file is read back from the
    # wrapped program rather than after the fact.
    probe = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "wrap",
            "sh",
            "-c",
            'cat "${MAGPIE_GPG_TOUCH_REGISTRATION%/owners/*}/context/${MAGPIE_GPG_TOUCH_REGISTRATION##*/}"',
        ],
        capture_output=True,
        text=True,
        cwd=workdir,
        env={**_wrap_env(runtime), "MAGPIE_GPG_TOUCH_ASSUME_GUI": "1"},
    )
    assert probe.returncode == 0, probe.stderr
    recorded_cwd, recorded_command = probe.stdout.split("\n")[:2]
    assert Path(recorded_cwd).resolve() == workdir.resolve()
    assert recorded_command.startswith("sh -c ")


@pytest.mark.parametrize(
    "raw,flattened",
    [
        ("git commit -F -\nbody line\n", "git commit -F - body line"),
        ("git commit\t-m\tx", "git commit -m x"),
        ("git   commit    -m  x", "git commit -m x"),
        ("  git commit  ", "git commit"),
    ],
)
def test_a_command_is_recorded_as_one_line(raw: str, flattened: str) -> None:
    """A two-line file cannot hold a command that carries newlines itself.

    An agent's `git commit -F -` heredoc is the everyday case.
    """
    assert _transform("_flatten", raw) == flattened


def test_a_long_command_is_capped_before_it_is_written() -> None:
    assert len(_transform("_flatten", "git commit -m " + "x" * 5000)) == 400


@pytest.mark.parametrize(
    "raw,scrubbed",
    [
        (
            "git push https://jarek:ghp_secret@github.com/apache/magpie main",
            "git push https://jarek:***@github.com/apache/magpie main",
        ),
        (
            "git clone ssh://user:pw@host:22/repo.git",
            "git clone ssh://user:***@host:22/repo.git",
        ),
        # No password, nothing to do — and `ssh git@host` has no scheme
        # for the pattern to anchor on in the first place.
        (
            "git push https://github.com/apache/magpie main",
            "git push https://github.com/apache/magpie main",
        ),
        ("ssh git@github.com", "ssh git@github.com"),
    ],
)
def test_a_password_in_a_url_is_not_put_on_screen(raw: str, scrubbed: str) -> None:
    """The overlay covers the whole screen at the moment most likely to be shared."""
    assert _transform("_scrub", raw) == scrubbed


def test_the_two_windows_share_one_copy_of_the_context_helpers() -> None:
    """The GTK and Aqua windows are twins by design — these parts must not drift.

    They are different toolkits and duplicate their drawing on purpose,
    but `elide` and `context` are toolkit-independent and are meant to be
    the same text in both files. Neither is imported by this package (see
    the pyproject note), so nothing else would notice them diverging.
    """
    windows = [
        SCRIPT.parent / "gpg-touch-overlay-window.py",
        SCRIPT.parent / "gpg-touch-overlay-window-macos.py",
    ]
    wanted = ("elide", "context")
    helpers = []
    for window in windows:
        source = window.read_text()
        tree = ast.parse(source)
        found = {
            node.name: ast.get_source_segment(source, node)
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in wanted
        }
        assert set(found) == set(wanted), f"{window.name} is missing {wanted}"
        helpers.append([found[name] for name in wanted])
    assert helpers[0] == helpers[1], "the two windows' context helpers have drifted"


def test_the_aqua_window_closes_when_it_loses_the_keyboard() -> None:
    """An overlay that is no longer listening must not stay on screen.

    ``take_focus`` takes the keyboard once, on the way up, and the window
    is ``-topmost``. Anything that takes the keyboard afterwards leaves it
    painted over the screen with Esc going elsewhere and nothing but a
    kill to get rid of it — which is what this binding exists to prevent.

    It has to be ``<Deactivate>``: Tk's focus events track the keyboard
    moving between widgets inside one application, and nothing moves
    between widgets here. ``<FocusOut>`` does not fire when a different
    application takes over, so binding it instead reads correct and does
    nothing.
    """
    window = SCRIPT.parent / "gpg-touch-overlay-window-macos.py"
    tree = ast.parse(window.read_text())
    build = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_window"
    )
    bound = {
        node.args[0].value
        for node in ast.walk(build)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "bind"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert "<Deactivate>" in bound, (
        "the Aqua overlay does not close when another application takes the "
        f"keyboard; it binds only {sorted(map(str, bound))}"
    )
    assert "<Escape>" in bound, "the Aqua overlay no longer closes on Esc"


def test_the_aqua_window_covers_the_screen_borderless_under_tk_9() -> None:
    """The overlay covers the screen, not a titled or tiny window, on Tk 9 too.

    Tk 9 on Aqua does not apply ``overrideredirect`` to a window it has
    not mapped since: the overlay came up as an ordinary window with a
    title bar. Withdrawing and showing the window once, after
    ``overrideredirect`` and the screen-sized ``geometry``, makes it
    borderless at the full size (2056x1329+0+0 on Tk 9.0.4).

    The ``plain`` MacWindowStyle is not the fix: under Tk 9.0.4 a window
    with that style ignores ``geometry``, ``wm geometry``, ``minsize``
    and a screen-sized child alike, and stays at Tk's default 200x200.
    CI cannot draw an Aqua window, so the order is what is checked here.
    """
    window = SCRIPT.parent / "gpg-touch-overlay-window-macos.py"
    tree = ast.parse(window.read_text())
    build = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_window"
    )

    def calls(name: str) -> list[int]:
        return [
            node.lineno
            for node in ast.walk(build)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == name
        ]

    plain = [
        node
        for node in ast.walk(build)
        if isinstance(node, ast.Constant)
        and node.value in ("plain", "::tk::unsupported::MacWindowStyle")
    ]
    assert not plain, "the plain MacWindowStyle pins the Tk 9 overlay at 200x200"
    redirect, geometry = calls("overrideredirect"), calls("geometry")
    withdraw, deiconify = calls("withdraw"), calls("deiconify")
    assert redirect and geometry and withdraw and deiconify, (
        "the Aqua overlay no longer withdraws and re-shows itself once"
    )
    assert max(redirect[0], geometry[0]) < withdraw[0] < deiconify[0], (
        "the window must be withdrawn after overrideredirect and geometry, then shown"
    )


def test_the_aqua_window_shows_whether_or_not_it_is_activated() -> None:
    """Visibility must not hang on activation, which macOS may refuse.

    Since macOS 14 activation is cooperative: a process started in the
    background can be refused it. An inactive application's window stays
    behind the terminal, or on another Space, so the touch prompt is up
    and nobody sees it. The window has to be ordered front with the one
    call that works without being active, at a level above normal and
    floating windows, on every Space -- and before activation is asked
    for, so a refusal has nothing left to hide.
    """
    window = SCRIPT.parent / "gpg-touch-overlay-window-macos.py"
    tree = ast.parse(window.read_text())
    functions = {
        node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)
    }
    selectors = {
        node.value
        for node in ast.walk(functions["float_above_everything"])
        if isinstance(node, ast.Constant) and isinstance(node.value, bytes)
    }
    assert {
        b"orderFrontRegardless",
        b"setLevel:",
        b"setCollectionBehavior:",
    } <= selectors

    order: list[tuple[int, str]] = []
    for node in ast.walk(functions["take_focus"]):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "float_above_everything"
        ):
            order.append((node.lineno, "float"))
        if isinstance(node, ast.Constant) and node.value in (
            b"activate",
            b"activateIgnoringOtherApps:",
        ):
            order.append((node.lineno, "activate"))
    names = [name for _, name in sorted(order)]
    assert names and names[0] == "float", (
        "take_focus asks for activation before ordering the window front; "
        f"a refused activation then leaves it hidden ({names})"
    )


def test_the_aqua_window_takes_termination_signals_back_from_tk() -> None:
    """The watcher's SIGTERM must reach the flag, never Tk's own handler.

    Aqua Tk's initialisation installs a SIGINT/SIGHUP/SIGTERM handler that
    calls ``Tcl_Exit`` from inside the signal. Landing mid-redraw it tears
    the windows down while the interrupted draw holds CoreAnimation's
    backing-store lock, and the teardown blocks on that lock: the overlay
    hangs on screen until force-quit. Python handlers installed *before*
    ``tk.Tk()`` are silently replaced, so the order is the whole fix —
    ``take_back_signals`` has to run after the root exists, and nothing
    may install a handler ahead of it.
    """
    window = SCRIPT.parent / "gpg-touch-overlay-window-macos.py"
    tree = ast.parse(window.read_text())
    functions = {
        node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)
    }

    def calls(node: ast.AST) -> list[str]:
        found: list[tuple[int, str]] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                func = sub.func
                if isinstance(func, ast.Attribute):
                    found.append((sub.lineno, func.attr))
                elif isinstance(func, ast.Name):
                    found.append((sub.lineno, func.id))
        return [name for _, name in sorted(found)]

    build = calls(functions["build_window"])
    assert "Tk" in build and "take_back_signals" in build, (
        "build_window no longer creates the root and then takes the signals back"
    )
    assert build.index("take_back_signals") > build.index("Tk"), (
        "signal handlers installed before tk.Tk() are replaced by Tk's own, "
        "which deadlocks the window when SIGTERM lands mid-draw"
    )
    assert "signal" not in calls(functions["main"]), (
        "main() installs a signal handler before tk.Tk() exists; Tk replaces it"
    )

    handled = {
        sub.attr
        for sub in ast.walk(functions["take_back_signals"])
        if isinstance(sub, ast.Attribute) and sub.attr.startswith("SIG")
    }
    assert {"SIGTERM", "SIGINT", "SIGHUP"} <= handled, (
        f"Tk's handler still owns {sorted({'SIGTERM', 'SIGINT', 'SIGHUP'} - handled)}"
    )


def test_a_window_that_loses_the_keyboard_reports_it_unanswered() -> None:
    """Losing focus is not a dismissal, and the window has to say so.

    Esc and a click answer the window; the operator saw it. Another
    application taking the keyboard -- a click on the terminal, a
    notification -- closes it without that, and a watcher that read the
    close as a dismissal would leave every later touch with no window.
    The status the window reports must be the one the watcher tests for.
    """
    window = SCRIPT.parent / "gpg-touch-overlay-window-macos.py"
    tree = ast.parse(window.read_text())
    constants = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    shell = {
        line.split("=", 1)[0].split()[-1]: line.split("=", 1)[1].strip()
        for line in SCRIPT.read_text().splitlines()
        if line.startswith("readonly OVERLAY_UNANSWERED=")
    }
    assert constants.get("UNANSWERED") not in (None, 0)
    assert str(constants["UNANSWERED"]) == shell["OVERLAY_UNANSWERED"]

    functions = {
        node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }
    deactivate = next(
        node
        for node in ast.walk(functions["build_window"])
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "bind"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "<Deactivate>"
    )
    handler = deactivate.args[1]
    assert isinstance(handler, ast.Name), (
        "the focus-loss close no longer records itself"
    )
    records = {
        node.func.value.id
        for node in ast.walk(functions[handler.id])
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "append"
        and isinstance(node.func.value, ast.Name)
    }
    assert "unanswered" in records
    returned = {
        sub.id
        for node in ast.walk(functions["main"])
        if isinstance(node, ast.Return)
        for sub in ast.walk(node)
        if isinstance(sub, ast.Name)
    }
    assert "UNANSWERED" in returned, "main() no longer reports an unanswered close"


def _fake_window(tmp_path: Path, status: int) -> tuple[Path, Path]:
    """A stand-in for the window that records each showing and exits *status*."""
    shown = tmp_path / "shown"
    window = tmp_path / "window"
    _executable(window, f"#!/bin/sh\necho shown >> '{shown}'\nexit {status}\n")
    return window, shown


def _showings(shown: Path) -> int:
    return len(shown.read_text().splitlines()) if shown.exists() else 0


def _start_watcher(tmp_path: Path, window: Path) -> subprocess.Popen:
    env = {
        k: v for k, v in os.environ.items() if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
    }
    env.update(
        {
            "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
            "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
        }
    )
    # `arm` creates the state directory before it spawns a watcher; the
    # window lease is a mkdir inside it.
    (tmp_path / "runtime" / "magpie-gpg-touch").mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(["bash", str(SCRIPT), "_watch"], env=env)


def _wait_for(predicate, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


@_needs_a_quiet_signer
@pytest.mark.parametrize(
    "status",
    [pytest.param(3, id="lost-the-keyboard"), pytest.param(1, id="crashed")],
)
def test_a_window_that_closes_unanswered_is_shown_again(
    tmp_path: Path, process_named, status: int
) -> None:
    window, shown = _fake_window(tmp_path, status)
    watcher = _start_watcher(tmp_path, window)
    try:
        process_named("ssh-keygen", seconds=30)
        assert _wait_for(lambda: _showings(shown) >= 2, timeout=15), (
            "a window that closed without an answer was not shown again"
        )
        assert not (tmp_path / "runtime" / "magpie-gpg-touch" / "dismissed").exists()
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_a_dismissal_answers_only_its_own_signature(
    tmp_path: Path, process_named, _isolated_agent_sockets
) -> None:
    """Dismissed once, a window stays down -- until the next signature.

    The marker used to outlive the signature for as long as any session
    stayed armed, so one dismissal silenced every touch after it.
    """
    window, shown = _fake_window(tmp_path, 0)
    marker = tmp_path / "runtime" / "magpie-gpg-touch" / "dismissed"
    watcher = _start_watcher(tmp_path, window)
    try:
        first = process_named("ssh-keygen")
        assert _wait_for(marker.exists, timeout=10), "the dismissal was not recorded"
        assert str(first.pid) in marker.read_text().split(), (
            "the dismissal does not name the signature it answered"
        )
        time.sleep(3)
        assert _showings(shown) == 1, (
            "a dismissed window was shown again for the same signature"
        )

        # End the signer only after observing the dismissal, then reap it
        # so pgrep cannot keep seeing it as a zombie.
        first.kill()
        first.wait(timeout=5)
        # Another signer for the next signature: the fixture names one
        # process per name.
        process_named("gpg", seconds=30)
        assert _wait_for(lambda: _showings(shown) == 2, timeout=10), (
            "the next signature got no window"
        )
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_a_dismissal_does_not_carry_over_to_an_overlapping_signature(
    tmp_path: Path, process_named
) -> None:
    """A rebase can start the next signer before the watcher sees one idle poll.

    The dismissal names the signers it answered, so a signature that began
    while the dismissed one was still waiting gets its own window once the
    dismissed one is gone, without the watcher ever seeing nothing signing.
    """
    window, shown = _fake_window(tmp_path, 0)
    marker = tmp_path / "runtime" / "magpie-gpg-touch" / "dismissed"
    watcher = _start_watcher(tmp_path, window)
    try:
        first = process_named("ssh-keygen", seconds=30)
        assert _wait_for(marker.exists, timeout=10), "the dismissal was not recorded"
        process_named("gpg", seconds=30)
        time.sleep(1)
        first.kill()
        first.wait(timeout=5)
        assert _wait_for(lambda: _showings(shown) == 2, timeout=10), (
            "the dismissal of one signature silenced the next one"
        )
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


@pytest.mark.skipif(
    os.uname().sysname == "Darwin"
    or subprocess.run(
        ["bash", str(SCRIPT), "_gi_python"], capture_output=True
    ).returncode
    == 0,
    reason="the zenity fallback is the Linux window without PyGObject",
)
@pytest.mark.parametrize(
    ("zenity_status", "overlay_status"),
    [
        pytest.param(0, 0, id="button"),
        pytest.param(1, 0, id="esc-or-closed"),
        pytest.param(255, 3, id="never-showed"),
    ],
)
def test_zenity_cancel_is_a_dismissal_and_a_failure_is_not(
    tmp_path: Path, zenity_status: int, overlay_status: int
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    zenity = bin_dir / "zenity"
    _executable(zenity, f"#!/bin/sh\nexit {zenity_status}\n")
    result = subprocess.run(
        ["bash", str(_script_with(bin_dir)), "_overlay"],
        capture_output=True,
    )
    assert result.returncode == overlay_status


@pytest.mark.skipif(
    os.uname().sysname == "Darwin"
    or subprocess.run(
        ["bash", str(SCRIPT), "_gi_python"], capture_output=True
    ).returncode
    == 0,
    reason="the zenity fallback is the Linux window without PyGObject",
)
def test_taking_the_zenity_window_down_closes_the_dialog(tmp_path: Path) -> None:
    """The watcher kills the overlay shell; the dialog must not outlive it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    pid_file = tmp_path / "zenity.pid"
    zenity = bin_dir / "zenity"
    _executable(zenity, f"#!/bin/sh\necho $$ > '{pid_file}'\nexec sleep 30\n")
    overlay = subprocess.Popen(
        ["bash", str(_script_with(bin_dir)), "_overlay"],
    )
    assert _wait_for(pid_file.exists, timeout=5), "the dialog never started"
    dialog = int(pid_file.read_text())
    overlay.terminate()
    overlay.wait(timeout=5)
    assert _wait_for(lambda: not _alive(dialog), timeout=5), (
        "the dialog outlived its overlay"
    )


@_needs_a_quiet_signer
def test_the_dismissal_names_the_signers_the_window_was_shown_for(
    tmp_path: Path, process_named
) -> None:
    """A signer started after the window was drawn is not the one dismissed."""
    window = tmp_path / "window"
    shown = tmp_path / "shown"
    go = tmp_path / "go"
    # A window that stays up until told to close, so a later signer can
    # start while it is on screen.
    _executable(
        window,
        f"#!/bin/sh\necho shown >> '{shown}'\n"
        # Answered once: shown again for the later signer, it stays up,
        # so the marker read below is the first dismissal's.
        f"[ \"$(wc -l < '{shown}')\" -gt 1 ] && exec sleep 30\n"
        f"while [ ! -e '{go}' ]; do sleep 0.1; done\nexit 0\n",
    )
    marker = tmp_path / "runtime" / "magpie-gpg-touch" / "dismissed"
    watcher = _start_watcher(tmp_path, window)
    try:
        first = process_named("ssh-keygen", seconds=30)
        assert _wait_for(lambda: _showings(shown) == 1, timeout=10)
        second = process_named("gpg", seconds=30)
        go.touch()
        assert _wait_for(marker.exists, timeout=10), "the dismissal was not recorded"
        named = marker.read_text().split()
        assert str(first.pid) in named
        assert str(second.pid) not in named, "the dismissal swallowed a later signature"
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_another_watcher_waits_out_the_delay_of_an_unanswered_close(
    tmp_path: Path, process_named
) -> None:
    """The delay is the screen's, not one watcher's.

    Released at the close, the lease went to a watcher with no delay of
    its own, and the window took the keyboard straight back.
    """
    window, shown = _fake_window(tmp_path, 3)
    watchers = [_start_watcher(tmp_path, window) for _ in range(2)]
    try:
        process_named("ssh-keygen", seconds=30)
        assert _wait_for(lambda: _showings(shown) >= 1, timeout=10)
        time.sleep(1.5)
        assert _showings(shown) == 1, (
            "the other watcher redrew before the delay ran out"
        )
        assert _wait_for(lambda: _showings(shown) >= 2, timeout=10), (
            "the window never came back after the delay"
        )
    finally:
        for watcher in watchers:
            watcher.terminate()
            watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_an_ssh_authentication_dismissal_does_not_cover_a_later_signer(
    tmp_path: Path, process_named
) -> None:
    """Dismissed with no signer to name, the marker holds by age alone.

    A signature that starts within that minute is not the one dismissed,
    and must get its window.
    """
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    (state / "dismissed").write_text("\n")
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
        },
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
    }

    def holds() -> bool:
        probe = [str(SCRIPT), "_dismissal_holds"]
        return subprocess.run(["bash", *probe], env=env).returncode == 0

    assert holds(), "a fresh ssh-authentication dismissal no longer holds"
    process_named("ssh-keygen", seconds=30)
    assert _wait_for(lambda: not holds(), timeout=5), (
        "the dismissal of an ssh authentication covered the next signature"
    )


@_needs_a_quiet_signer
def test_a_dismissal_ends_with_its_own_signer_not_a_bystander(
    tmp_path: Path, process_named
) -> None:
    """A long-lived gpg running beside the signer is named too, and must not keep the dismissal."""
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    signer = process_named("ssh-keygen", seconds=30)
    bystander = process_named("gpg", seconds=30)
    (state / "dismissed").write_text(f"{signer.pid}\n{bystander.pid}\n")
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
        },
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
    }

    def holds() -> bool:
        probe = [str(SCRIPT), "_dismissal_holds"]
        return subprocess.run(["bash", *probe], env=env).returncode == 0

    assert holds(), "a dismissal stopped holding while its signer still waits"
    signer.kill()
    signer.wait()
    assert not holds(), "a bystander kept the dismissal alive after its signer ended"
    assert bystander.poll() is None


@_needs_a_quiet_signer
def test_a_superseded_ssh_authentication_dismissal_does_not_come_back(
    tmp_path: Path, process_named
) -> None:
    """Once a signer has shown that a dismissal is stale, it stays gone."""
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    marker = state / "dismissed"
    marker.write_text("\n")
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
        },
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
    }

    def holds() -> bool:
        probe = [str(SCRIPT), "_dismissal_holds"]
        return subprocess.run(["bash", *probe], env=env).returncode == 0

    signer = process_named("ssh-keygen", seconds=30)
    assert not holds()
    signer.kill()
    signer.wait()
    assert not holds(), (
        "the dismissal came back once the signer that superseded it ended"
    )
    assert not marker.exists()


def _dismissal_holds(
    tmp_path: Path, marker: str, script: Path | None = None, age_minutes: float = 0
) -> bool:
    """Probe `dismissal_holds` against a marker naming *marker*'s pids, *age_minutes* old."""
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True, exist_ok=True)
    (state / "dismissed").write_text(marker)
    if age_minutes:
        then = time.time() - age_minutes * 60
        os.utime(state / "dismissed", (then, then))
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
        },
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
    }
    probe = [str(script or SCRIPT), "_dismissal_holds"]
    return subprocess.run(["bash", *probe], env=env).returncode == 0


@_needs_a_quiet_signer
def test_a_dismissal_does_not_cover_a_signer_it_does_not_name(
    tmp_path: Path, process_named
) -> None:
    """Another session's signature, started while this one is dismissed, gets its window."""
    dismissed = process_named("ssh-keygen", seconds=30)
    assert _dismissal_holds(tmp_path, f"{dismissed.pid}\n")
    process_named("gpg", seconds=30)
    assert not _dismissal_holds(tmp_path, f"{dismissed.pid}\n"), (
        "a dismissal covered a signature it was never shown for"
    )


def test_signers_are_this_users_processes_only(tmp_path: Path) -> None:
    """Another user's gpg cannot be signalled, and would read as an ended signature."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "pgrep.args"
    _executable(bin_dir / "pgrep", f"#!/bin/sh\necho \"$*\" >> '{calls}'\nexit 1\n")
    _dismissal_holds(tmp_path, "\n", script=_script_with(bin_dir))
    assert calls.exists(), "dismissal_holds never looked for signers"
    assert f"-u {os.getuid()}" in calls.read_text()


@_needs_a_quiet_signer
def test_no_dismissal_outlasts_its_minute(tmp_path: Path, process_named) -> None:
    """A long-lived gpg the marker happened to name cannot keep a dismissal for good.

    Dismissing an ssh authentication names whatever gpg is running, a
    `gpg --card-edit` say; the authentications after it have no signer to
    tell them apart, so only the age limit ends it.
    """
    bystander = process_named("gpg", seconds=30)
    assert _dismissal_holds(tmp_path, f"{bystander.pid}\n")
    assert not _dismissal_holds(tmp_path, f"{bystander.pid}\n", age_minutes=2), (
        "a dismissal outlived its minute because a named process stayed alive"
    )


def _wrapped_test_signer(
    tmp_path: Path, window: Path
) -> tuple[subprocess.Popen, Path, dict]:
    """Run a real named child through the wrapper, without a key or display."""
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    named_dir = tmp_path / "named"
    named_dir.mkdir()
    named = named_dir / "ssh-keygen"
    # The interpreter, as in `process_named`: a multi-call `sleep` (Ubuntu 26.04)
    # refuses to run under another name.
    named.symlink_to(os.path.realpath(sys.executable))
    pid_file = tmp_path / "actual-signer"
    program = binary_dir / "ssh-keygen"
    _executable(
        program,
        f'#!/bin/sh\nprintf "%s\\n" "$$" > "{pid_file}"\n'
        f'exec "{named}" -I -c "import time;time.sleep(30)"\n',
    )
    env = {
        **os.environ,
        **NO_CARD,
        "PATH": f"{binary_dir}:{os.environ['PATH']}",
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
    }
    proc = subprocess.Popen(
        ["bash", str(SCRIPT), "wrap", "ssh-keygen", "-Y", "sign"],
        env=env,
        start_new_session=True,
    )
    return proc, pid_file, env


def _end_wrapped_test_signer(proc: subprocess.Popen) -> None:
    """Also end an orphaned signer after the abnormal-owner test."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        # The group already exited; proc.wait() below still reaps the wrapper.
        pass
    proc.wait(timeout=5)


@_needs_a_quiet_signer
def test_wrapped_and_hook_watchers_share_one_dismissal(
    tmp_path: Path, process_named
) -> None:
    """Both watchers answer one real signature, then remind for the next."""
    window, shown = _fake_window(tmp_path, 0)
    wrapper, actual, _env = _wrapped_test_signer(tmp_path, window)
    hook = None
    marker = tmp_path / "runtime" / "magpie-gpg-touch" / "dismissed"
    try:
        assert _wait_for(actual.exists, timeout=5)
        signer = int(actual.read_text())
        assert (
            subprocess.run(
                ["pgrep", "-x", "ssh-keygen"], capture_output=True, check=False
            ).returncode
            == 0
        )
        hook = _start_watcher(tmp_path, window)
        assert _wait_for(marker.exists, timeout=10)
        # Give the second watcher several polls to reject an inconsistent
        # marker. This fails on the base by observing the duplicate window.
        time.sleep(2)
        assert wrapper.poll() is None and hook.poll() is None
        assert _showings(shown) == 1, (
            "the other watcher re-showed the dismissed signature"
        )
        assert marker.read_text().split() == [str(signer)]
        os.kill(signer, signal.SIGTERM)
        wrapper.wait(timeout=5)
        process_named("gpg", seconds=30)
        assert _wait_for(lambda: _showings(shown) >= 2, timeout=10), (
            "the next signature got no reminder"
        )
    finally:
        _end_wrapped_test_signer(wrapper)
        if hook is not None:
            hook.terminate()
            hook.wait(timeout=5)


@pytest.fixture
def _isolated_agent_sockets(tmp_path: Path, monkeypatch, stand_ins) -> None:
    """These watchers observe test-owned sockets, never the operator's agent.

    Signer tests need no agent sockets. The authentication tests supply
    their own socket and still inspect real kernel rows, but on macOS
    lsof need only enumerate the pytest worker that owns those sockets.
    Host-wide scans made each poll depend on unrelated machine activity.
    """
    probes = tmp_path / "agent-probes"
    probes.mkdir()
    _executable(probes / "gpgconf", "#!/bin/sh\nexit 0\n")
    if sys.platform == "darwin":
        real_lsof = shutil.which("lsof")
        assert real_lsof is not None, "macOS socket observation needs lsof"
        _executable(
            probes / "lsof",
            f'#!/bin/sh\nexec "{real_lsof}" -a -p {os.getpid()} "$@"\n',
        )
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    stand_ins(probes)
    # For _slow_first_lsof, which goes in front of it.
    monkeypatch.setenv("PATH", f"{probes}:{os.environ['PATH']}")


@pytest.fixture
def agent_sock() -> Iterator[str]:
    """An agent socket path short enough to bind.

    sun_path is 104 bytes on macOS, and pytest's tmp_path under the default
    TMPDIR (/private/var/folders/...) can be longer than that.
    """
    with tempfile.TemporaryDirectory() as tmp:
        yield os.path.join(tmp, "agent.sock")


@_needs_a_quiet_signer
def test_each_ssh_authentication_gets_its_own_reminder(
    tmp_path: Path, process_named, agent_sock: str, _isolated_agent_sockets
) -> None:
    """Actual accepted Unix connections end and restart inside the TTL."""
    window, shown = _fake_window(tmp_path, 0)
    path = agent_sock
    runtime = tmp_path / "runtime" / "magpie-gpg-touch"
    runtime.mkdir(parents=True)
    trace = tmp_path / "trace"
    env = {
        **os.environ,
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "SSH_AUTH_SOCK": path,
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
        "MAGPIE_GPG_TOUCH_DEBUG": "1",
    }
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server,
        trace.open("w") as output,
    ):
        server.bind(path)
        server.listen()
        watcher = subprocess.Popen(
            ["bash", str(SCRIPT), "_watch"], env=env, stderr=output
        )
        try:
            assert _wait_for(lambda: "+ baseline=" in trace.read_text(), timeout=5)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(path)
                accepted, _address = server.accept()
                with accepted:
                    assert _wait_for((runtime / "dismissed").exists, timeout=10)
                    assert _showings(shown) == 1
                    offset = len(trace.read_text())
            # Wait for the watcher's actual idle branch, not a guessed delay.
            assert _wait_for(
                lambda: "+ reshow_at=0" in trace.read_text()[offset:], timeout=5
            )
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(path)
                accepted, _address = server.accept()
                with accepted:
                    assert _wait_for(lambda: _showings(shown) >= 2, timeout=10), (
                        "the first authentication's empty dismissal hid the second"
                    )
        finally:
            watcher.terminate()
            watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_a_watcher_armed_mid_authentication_keeps_its_dismissal(
    tmp_path: Path, process_named, agent_sock: str, _isolated_agent_sockets
) -> None:
    """A watcher whose baseline already counts the connection never saw it end."""
    window, shown = _fake_window(tmp_path, 0)
    path = agent_sock
    runtime = tmp_path / "runtime" / "magpie-gpg-touch"
    runtime.mkdir(parents=True)
    trace_first, trace_late = tmp_path / "trace-first", tmp_path / "trace-late"
    env = {
        **os.environ,
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "SSH_AUTH_SOCK": path,
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
        "MAGPIE_GPG_TOUCH_DEBUG": "1",
    }
    env.pop("MAGPIE_GPG_TOUCH_WRAPPED_SIGNER", None)
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server,
        trace_first.open("w") as first_out,
        trace_late.open("w") as late_out,
    ):
        server.bind(path)
        server.listen()
        first = subprocess.Popen(
            ["bash", str(SCRIPT), "_watch"], env=env, stderr=first_out
        )
        late = None
        try:
            assert _wait_for(
                lambda: "+ baseline=" in trace_first.read_text(), timeout=5
            )
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(path)
                accepted, _address = server.accept()
                with accepted:
                    assert _wait_for((runtime / "dismissed").exists, timeout=10)
                    assert _showings(shown) == 1
                    # Armed while the authentication is still in flight, so its
                    # baseline counts that connection and it is idle at once.
                    late = subprocess.Popen(
                        ["bash", str(SCRIPT), "_watch"], env=env, stderr=late_out
                    )
                    assert _wait_for(
                        lambda: "+ reshow_at=0" in trace_late.read_text(), timeout=10
                    )
                    time.sleep(2)
                    assert (runtime / "dismissed").exists(), (
                        "the late watcher cleared a live dismissal"
                    )
                    assert _showings(shown) == 1, (
                        "the dismissed authentication got a second window"
                    )
        finally:
            for watcher in (first, late):
                if watcher is not None:
                    watcher.terminate()
                    watcher.wait(timeout=5)


@_needs_a_quiet_signer
def test_a_watcher_counts_from_the_baseline_it_is_given(
    tmp_path: Path, process_named, agent_sock: str, _isolated_agent_sockets
) -> None:
    """The count taken before the command started is the one that holds.

    The command's connection is already open when the watcher starts, as
    it is when ssh wins the race against a slow first ``lsof``. A watcher
    that counted for itself would include it and never see it.
    """
    window, shown = _fake_window(tmp_path, 0)
    path = agent_sock
    (tmp_path / "runtime" / "magpie-gpg-touch").mkdir(parents=True)
    env = {
        **os.environ,
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "SSH_AUTH_SOCK": path,
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
    }
    env.pop("MAGPIE_GPG_TOUCH_WRAPPED_SIGNER", None)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(path)
        server.listen()
        before = _agent_socket_rows(path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(path)
            accepted, _address = server.accept()
            with accepted:
                assert _wait_for(lambda: _agent_socket_rows(path) > before, timeout=5)
                watcher = subprocess.Popen(
                    ["bash", str(SCRIPT), "_watch"],
                    env={**env, "MAGPIE_GPG_TOUCH_BASELINE": str(before)},
                )
                try:
                    assert _wait_for(lambda: _showings(shown) >= 1, timeout=10), (
                        "the watcher counted the connection it was waiting for"
                    )
                finally:
                    watcher.terminate()
                    watcher.wait(timeout=5)


def _slow_first_lsof(tmp_path: Path, stand_ins) -> None:
    """Make the first ``lsof`` of a test slow, as on a loaded host.

    Whichever count comes first then finishes well after a command started
    beside it has connected. Sits in front of ``_isolated_agent_sockets``'
    own stub, which keeps the scan to this test's sockets.
    """
    behind = shutil.which("lsof")
    assert behind is not None, "macOS socket observation needs lsof"
    slow = tmp_path / "slow-lsof"
    slow.mkdir()
    marker = tmp_path / "lsof-ran"
    _executable(
        slow / "lsof",
        "#!/bin/sh\n"
        f"if [ ! -e '{marker}' ]; then : > '{marker}'; sleep 2; fi\n"
        f"exec '{behind}' \"$@\"\n",
    )
    stand_ins(slow)


def _hold_a_connection(path: str, seconds: float) -> str:
    """A shell command that connects to *path* and holds it, like ssh waiting on a touch."""
    return (
        f"'{sys.executable}' -c 'import socket, time; "
        f"s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); "
        f's.connect("{path}"); time.sleep({seconds})\''
    )


@_needs_a_quiet_signer
@pytest.mark.skipif(
    sys.platform != "darwin", reason="the slow count is lsof's, which only macOS uses"
)
def test_wrap_counts_the_connections_before_the_program_starts(
    tmp_path: Path, process_named, agent_sock: str, _isolated_agent_sockets, monkeypatch, stand_ins
) -> None:
    """A terminal `git pull` over ssh gets its window when ssh connects first."""
    _slow_first_lsof(tmp_path, stand_ins)
    window, shown = _fake_window(tmp_path, 0)
    path = agent_sock
    runtime = tmp_path / "runtime"
    env = {
        **_wrap_env(runtime),
        "SSH_AUTH_SOCK": path,
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
    }
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        server.bind(path)
        server.listen()
        accepted = pool.submit(server.accept)
        result = subprocess.run(
            ["bash", str(SCRIPT), "wrap", "sh", "-c", _hold_a_connection(path, 5)],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        accepted.result(timeout=5)[0].close()
    assert result.returncode == 0, result.stderr
    assert _showings(shown) >= 1, "the wrapped ssh blocked with no window"


@_needs_a_quiet_signer
@pytest.mark.skipif(
    sys.platform != "darwin", reason="the slow count is lsof's, which only macOS uses"
)
def test_arm_counts_the_connections_before_the_command_starts(
    tmp_path: Path, process_named, agent_sock: str, _isolated_agent_sockets, monkeypatch, stand_ins
) -> None:
    """An agent's `git push` gets its window when ssh connects first."""
    _slow_first_lsof(tmp_path, stand_ins)
    window, shown = _fake_window(tmp_path, 0)
    path = agent_sock
    monkeypatch.setenv("SSH_AUTH_SOCK", path)
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_OVERLAY", str(window))
    runtime = tmp_path / "runtime"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(path)
        server.listen()
        _arm_session(runtime, "sess-baseline", "git push origin main")
        try:
            # The command starts the moment the hook returns.
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(path)
                accepted, _address = server.accept()
                with accepted:
                    assert _wait_for(lambda: _showings(shown) >= 1, timeout=10), (
                        "the agent's ssh blocked with no window"
                    )
        finally:
            _disarm_session(runtime, "sess-baseline")


@_needs_a_quiet_signer
@pytest.mark.parametrize(
    "abnormal", [False, True], ids=["group-signal", "dead-owner-sweep"]
)
def test_wrapped_signer_record_is_cleaned_up(
    tmp_path: Path, process_named, abnormal: bool
) -> None:
    """Normal signalling or sweeping a dead owner forgets its signer PID."""
    window, _shown = _fake_window(tmp_path, 0)
    wrapper, actual, env = _wrapped_test_signer(tmp_path, window)
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    record = state / "context" / f"p-{wrapper.pid}.signer"
    registration = state / "owners" / f"p-{wrapper.pid}"
    try:
        assert _wait_for(actual.exists, timeout=5)
        assert _wait_for(record.exists, timeout=5)
        assert record.read_text().strip() == actual.read_text().strip()
        if abnormal:
            wrapper.kill()
            wrapper.wait(timeout=5)
            subprocess.run(
                ["bash", str(SCRIPT), "disarm"],
                input=json.dumps({"session_id": "cleanup-other-owner"}),
                text=True,
                env=env,
                check=True,
            )
        else:
            os.killpg(wrapper.pid, signal.SIGTERM)
            wrapper.wait(timeout=5)
        assert not record.exists()
        assert not registration.exists()
    finally:
        _end_wrapped_test_signer(wrapper)


@_needs_a_quiet_signer
def test_failed_signer_publication_preserves_input_status_and_reminder(
    tmp_path: Path, process_named, _isolated_agent_sockets
) -> None:
    """An obstructed context directory costs no input, status or reminder."""
    window, shown = _fake_window(tmp_path, 0)
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    (state / "context").write_text(
        "obstruct publication without relying on permissions"
    )
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    received = tmp_path / "received"
    program = binary_dir / "gpg"
    release = tmp_path / "release-signer"
    os.mkfifo(release)
    _executable(
        program,
        f'#!/bin/bash\ncat > "{received}"\n'
        f'if ! read -r -t 30 observed < "{release}"; then exit 1; fi\nexit 7\n',
    )
    env = {
        **os.environ,
        **NO_CARD,
        "PATH": f"{binary_dir}:{os.environ['PATH']}",
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
        "MAGPIE_GPG_TOUCH_OVERLAY": str(window),
    }
    release_fd = os.open(release, os.O_RDWR | os.O_NONBLOCK)
    wrapper = subprocess.Popen(
        ["bash", str(SCRIPT), "wrap", "gpg", "-bsau"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        assert wrapper.stdin is not None
        wrapper.stdin.write("synthetic signing input\n")
        wrapper.stdin.close()
        wrapper.stdin = None
        marker = state / "dismissed"
        assert _wait_for(marker.exists, timeout=10), (
            "the watcher did not record the fallback signer dismissal"
        )
        assert marker.read_text().split() == [str(wrapper.pid)]
        assert _showings(shown) >= 1
        os.write(release_fd, b"observed\n")
        _stdout, stderr = wrapper.communicate(timeout=6)
        assert wrapper.returncode == 7
        assert received.read_text() == "synthetic signing input\n"
        assert stderr == ""
    finally:
        os.close(release_fd)
        _end_wrapped_test_signer(wrapper)


@_needs_a_quiet_signer
def test_idle_watcher_preserves_a_nonempty_signer_dismissal(
    tmp_path: Path, process_named
) -> None:
    """Only empty auth markers are cleared; a named live bystander remains."""
    window, _shown = _fake_window(tmp_path, 0)
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    marker = state / "dismissed"
    with subprocess.Popen(["sleep", "30"]) as bystander:
        marker.write_text(f"{bystander.pid}\n")
        watcher = _start_watcher(tmp_path, window)
        try:
            time.sleep(1)
            assert marker.read_text() == f"{bystander.pid}\n"
        finally:
            watcher.terminate()
            watcher.wait(timeout=5)
            bystander.terminate()


# ------------------------------------------------------ runtime files ---


def _module_that_records_its_import(directory: Path, name: str, marker: Path) -> None:
    """A module *name* in *directory* that creates *marker* when imported."""
    (directory / f"{name}.py").write_text(
        f"open({str(marker)!r}, 'w').close()\nraise SystemExit(1)\n"
    )


@pytest.mark.parametrize(
    ("probe", "module"), [("_gi_python", "gi"), ("_tk_python", "tkinter")]
)
def test_the_probe_result_does_not_depend_on_the_working_directory(
    tmp_path: Path, probe: str, module: str
) -> None:
    """The Python probes run with -I from /: a module of the same name in
    the working directory is not imported."""
    work = tmp_path / "work"
    work.mkdir()
    marker = tmp_path / "imported"
    _module_that_records_its_import(work, module, marker)
    env = {
        k: v for k, v in os.environ.items() if k != "MAGPIE_GPG_TOUCH_WRAPPED_SIGNER"
    }
    subprocess.run(
        ["bash", str(SCRIPT), probe], capture_output=True, text=True, env=env, cwd=work
    )
    assert not marker.exists()


def test_the_overlay_windows_run_with_dash_i() -> None:
    text = SCRIPT.read_text()
    assert 'exec "$py" -I "$OVERLAY_WINDOW_MACOS"' in text
    assert 'exec "$py" -I "$OVERLAY_WINDOW"' in text


def test_an_existing_debug_log_link_is_replaced_not_written_through(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "magpie-gpg-touch"
    runtime.mkdir()
    target = tmp_path / "target"
    target.write_text("keep\n")
    (runtime / "watcher.log").symlink_to(target)
    env = {**_hook_env(tmp_path), "MAGPIE_GPG_TOUCH_DEBUG": "1"}
    try:
        result = subprocess.run(
            ["bash", str(SCRIPT), "arm"],
            input=json.dumps(
                {"session_id": "log", "tool_input": {"command": "git commit -m x"}}
            ),
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
    finally:
        _disarm_session(tmp_path, "log")
    assert target.read_text() == "keep\n"
    assert not (runtime / "watcher.log").is_symlink()


# The names `_overlay` writes to its debug log, and nothing else.
_LOGGED_ENV = {
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "DISPLAY",
    "HOME",
    "LANG",
    "MAGPIE_GPG_TOUCH_COMMAND",
    "MAGPIE_GPG_TOUCH_CWD",
    "PATH",
    "SHELL",
    "SSH_AUTH_SOCK",
    "TERM",
    "TMPDIR",
    "USER",
    "WAYLAND_DISPLAY",
    "XPC_SERVICE_NAME",
    "__CFBundleIdentifier",
}


def _run_overlay_window(tmp_path: Path, env: dict[str, str]) -> Path:
    """Run `_overlay` so that no window can appear, and return its log.

    The script runs from a copy with no window programs beside it, so a
    toolkit python that is found exits at once on the missing file, and
    a fake zenity answers the fallback dialog.
    """
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    _executable(copy_dir / "zenity", "#!/bin/sh\nexit 1\n")
    script = _script_with(copy_dir)
    runtime = tmp_path / "runtime" / "magpie-gpg-touch"
    runtime.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["bash", str(script), "_overlay"],
        env={
            **env,
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        },
        capture_output=True,
        timeout=60,
    )
    return runtime / "watcher.log"


def test_the_overlay_debug_log_names_only_the_listed_variables(
    tmp_path: Path,
) -> None:
    env = {
        "MAGPIE_GPG_TOUCH_DEBUG": "1",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_SESSION_ID": "listed-session",
        "MAGPIE_GPG_TOUCH_COMMAND": "git commit\n-m x",
        "CLAUDE_CODE_OAUTH_TOKEN": "unlisted-value",
        "CLAUDE_UNLISTED": "unlisted-value",
        "ANTHROPIC_API_KEY": "unlisted-value",
        "MAGPIE_GPG_TOUCH_UNLISTED": "unlisted-value",
    }
    log = _run_overlay_window(tmp_path, env)
    lines = [
        line
        for line in log.read_text().splitlines()
        if line.startswith("overlay env: ")
    ]
    assert len(lines) == 1, log.read_text()
    assert "unlisted-value" not in log.read_text()
    names = {
        item.split("=", 1)[0]
        for item in lines[0].removeprefix("overlay env: ").split(" ")
        if "=" in item
    }
    assert names <= _LOGGED_ENV, names - _LOGGED_ENV
    assert {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "HOME", "PATH"} <= names
    assert "MAGPIE_GPG_TOUCH_COMMAND=git commit -m x" in lines[0]


def test_a_debug_marker_file_does_not_turn_on_logging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only MAGPIE_GPG_TOUCH_DEBUG switches the log on."""
    # The arm helper passes os.environ on, so a runner with the variable
    # set would turn the log on by the variable, not the marker.
    monkeypatch.delenv("MAGPIE_GPG_TOUCH_DEBUG", raising=False)
    runtime = tmp_path / "runtime" / "magpie-gpg-touch"
    runtime.mkdir(parents=True)
    (runtime / "debug").touch()
    env = dict(os.environ)
    try:
        _arm_session(tmp_path / "runtime", "marker")
    finally:
        _disarm_session(tmp_path / "runtime", "marker")
    assert not (runtime / "watcher.log").exists()
    assert not _run_overlay_window(tmp_path, env).exists()


def _files_under(directory: Path) -> list[Path]:
    return [p for p in directory.rglob("*") if not p.is_dir()]


@pytest.mark.parametrize(
    "linked",
    ["magpie-gpg-touch", "magpie-gpg-touch/owners", "magpie-gpg-touch/context"],
)
def test_a_symlinked_runtime_directory_is_not_used(tmp_path: Path, linked: str) -> None:
    """No file is written through the link, and `wrap` still runs the
    command it was given."""
    root = tmp_path / "root"
    root.mkdir()
    if linked != "magpie-gpg-touch":
        (root / "magpie-gpg-touch").mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / linked).symlink_to(elsewhere)
    try:
        _arm_session(root, "linked")
        assert _files_under(elsewhere) == []
    finally:
        _disarm_session(root, "linked")
    wrapped = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "wrap",
            "sh",
            "-c",
            'find "$1" -type f; echo signed',
            "_",
            str(elsewhere),
        ],
        capture_output=True,
        text=True,
        env=_wrap_env(root),
    )
    assert wrapped.returncode == 0, wrapped.stderr
    assert wrapped.stdout.strip() == "signed"
    assert _files_under(elsewhere) == []


def test_a_symlinked_touch_policy_cache_is_not_read(tmp_path: Path) -> None:
    runtime = tmp_path / "run" / "magpie-gpg-touch"
    runtime.mkdir(parents=True)
    target = tmp_path / "target"
    target.write_text("off off\n")
    (runtime / "touch-policy").symlink_to(target)
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:3"))) == "arm"
    assert target.read_text() == "off off\n"


def test_the_touch_policy_cache_is_written_through_a_temporary_file(
    tmp_path: Path,
) -> None:
    """An existing link at the cache name is replaced, not written through."""
    runtime = tmp_path / "run" / "magpie-gpg-touch"
    runtime.mkdir(parents=True)
    target = tmp_path / "target"
    target.write_text("keep\n")
    cache = runtime / "touch-policy"
    cache.symlink_to(target)
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:0"))) == ""
    assert target.read_text() == "keep\n"
    assert not cache.is_symlink()
    assert cache.read_text().strip() == "off off"
    assert [
        p.name for p in runtime.iterdir() if p.name.startswith(".touch-policy.")
    ] == []


# --- which slot an operation waits on -----------------------------------
#
# A card has one touch policy per slot. OpenPGP signing waits on `sig`;
# the ssh transport and `gpg.format=ssh` signing wait on `aut`. The tests
# below set the card to one slot on and the other off, and check that only
# the operations reaching the "on" slot arm a watcher. `uif:<sig>:0:<aut>`.

SIG_ON_AUT_OFF = "3:0:0"
SIG_OFF_AUT_ON = "0:0:3"


def _isolated_git_env() -> dict[str, str]:
    """The environment without the operator's own git configuration.

    A global `tag.gpgsign` or `gpg.format` on the machine running the suite
    would otherwise decide what these repositories sign.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _signing_repo(tmp_path: Path, **config: str) -> Path:
    """A scratch repository with the given git config (dotted keys, `_` for `.`)."""
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    env = _isolated_git_env()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    for key, value in config.items():
        subprocess.run(
            ["git", "-C", str(repo), "config", key.replace("_", "."), value],
            check=True,
            env=env,
        )
    return repo


def _arm_in(tmp_path: Path, uif: str, command: str, cwd: Path | None) -> str:
    """`arm` for ``command`` run in ``cwd``, against a card reporting ``uif``."""
    payload: dict = {"tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    env = _isolated_git_env()
    result = subprocess.run(
        ["bash", str(SCRIPT), "arm"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={
            **env,
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
            "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format(uif)),
            "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
        },
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize(
    ("uif", "command", "decision"),
    [
        # OpenPGP signing waits on `sig` only: with `sig` off the commit is
        # silent even though `aut` asks, and the push is not.
        (SIG_OFF_AUT_ON, "git commit -m x", ""),
        (SIG_OFF_AUT_ON, "git push origin main", "arm"),
        (SIG_OFF_AUT_ON, "git commit -m x && git push", "arm"),
        (SIG_ON_AUT_OFF, "git commit -m x", "arm"),
        (SIG_ON_AUT_OFF, "git push origin main", ""),
        (SIG_ON_AUT_OFF, "git fetch origin", ""),
        (SIG_ON_AUT_OFF, "git tag -s v1 -m v1", "arm"),
        (SIG_ON_AUT_OFF, "gpg --detach-sign f", "arm"),
        (SIG_OFF_AUT_ON, "gpg --detach-sign f", ""),
        (SIG_OFF_AUT_ON, "ssh git@github.com", "arm"),
        (SIG_ON_AUT_OFF, "ssh git@github.com", ""),
    ],
)
def test_openpgp_signing_waits_on_the_signature_slot_only(
    tmp_path: Path, uif: str, command: str, decision: str
) -> None:
    repo = _signing_repo(tmp_path, commit_gpgsign="true", tag_gpgsign="true")
    assert _arm_in(tmp_path, uif, command, repo) == decision


@pytest.mark.parametrize(
    ("uif", "command", "decision"),
    [
        # `gpg.format=ssh` signs with the key the agent serves from `aut`,
        # so the commit waits on the same slot as the push.
        (SIG_OFF_AUT_ON, "git commit -m x", "arm"),
        (SIG_ON_AUT_OFF, "git commit -m x", ""),
        (SIG_OFF_AUT_ON, "git push", "arm"),
    ],
)
def test_ssh_signing_waits_on_the_authentication_slot(
    tmp_path: Path, uif: str, command: str, decision: str
) -> None:
    key = tmp_path / "card.pub"
    key.write_text("ssh-rsa AAAAB3Nza cardno:000123\n")
    repo = _signing_repo(
        tmp_path, commit_gpgsign="true", gpg_format="ssh", user_signingkey=str(key)
    )
    assert _arm_in(tmp_path, uif, command, repo) == decision


def test_a_fido_signing_key_always_asks(tmp_path: Path) -> None:
    # An `sk-` key asks for its own touch on every signature, whatever the
    # OpenPGP card's policies say -- even with both slots off.
    key = tmp_path / "id_ed25519_sk.pub"
    key.write_text("sk-ssh-ed25519@openssh.com AAAAGnNr user\n")
    repo = _signing_repo(
        tmp_path, commit_gpgsign="true", gpg_format="ssh", user_signingkey=str(key)
    )
    assert _arm_in(tmp_path, "0:0:0", "git commit -m x", repo) == "arm"


@pytest.mark.parametrize(
    ("command", "decision"),
    [
        # Signing is not configured: a commit never reaches the key...
        ("git commit -m x", ""),
        ("git rebase main", ""),
        # ...unless the command asks for a signature itself.
        ("git commit -S -m x", "arm"),
        ("git -c commit.gpgsign=true commit -m x", "arm"),
        ("git tag -s v1 -m v1", "arm"),
        ("git tag v1", ""),
    ],
)
def test_a_repository_that_does_not_sign_arms_nothing_for_a_commit(
    tmp_path: Path, command: str, decision: str
) -> None:
    repo = _signing_repo(tmp_path, commit_gpgsign="false")
    assert _arm_in(tmp_path, SIG_ON_AUT_OFF, command, repo) == decision


def test_no_gpg_sign_overrides_the_configuration(tmp_path: Path) -> None:
    repo = _signing_repo(tmp_path, commit_gpgsign="true")
    assert (
        _arm_in(tmp_path, SIG_ON_AUT_OFF, "git commit --no-gpg-sign -m x", repo) == ""
    )


def test_x509_signing_never_reaches_the_card(tmp_path: Path) -> None:
    repo = _signing_repo(tmp_path, commit_gpgsign="true", gpg_format="x509")
    assert _arm_in(tmp_path, "3:0:3", "git commit -m x", repo) == ""


def test_a_leading_cd_moves_where_the_configuration_is_read(tmp_path: Path) -> None:
    # The payload's directory signs nothing; the repository the command
    # changes into does.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    repo = _signing_repo(tmp_path, commit_gpgsign="true")
    assert (
        _arm_in(tmp_path, SIG_ON_AUT_OFF, f"cd {repo} && git commit -m x", elsewhere)
        == "arm"
    )
    assert (
        _arm_in(tmp_path, SIG_ON_AUT_OFF, f"git -C {repo} commit -m x", elsewhere)
        == "arm"
    )


def test_without_a_directory_both_slots_are_asked_about(tmp_path: Path) -> None:
    # No payload cwd: the signing format is unknown, so a commit counts as
    # reaching either slot -- the conservative answer.
    assert _arm_in(tmp_path, SIG_OFF_AUT_ON, "git commit -m x", None) == "arm"
    assert _arm_in(tmp_path, SIG_ON_AUT_OFF, "git commit -m x", None) == "arm"


@pytest.mark.parametrize(
    ("program", "args", "uif", "watched"),
    [
        ("gpg", ["--status-fd=2", "-bsau", "KEY"], SIG_OFF_AUT_ON, False),
        ("gpg", ["--status-fd=2", "-bsau", "KEY"], SIG_ON_AUT_OFF, True),
        ("ssh-keygen", ["-Y", "sign", "-n", "git"], SIG_ON_AUT_OFF, False),
        ("ssh-keygen", ["-Y", "sign", "-n", "git"], SIG_OFF_AUT_ON, True),
        ("ssh", ["git@github.com"], SIG_ON_AUT_OFF, False),
        ("ssh", ["git@github.com"], SIG_OFF_AUT_ON, True),
    ],
)
def test_wrap_asks_about_the_slot_its_program_uses(
    tmp_path: Path, program: str, args: list[str], uif: str, watched: bool
) -> None:
    runtime = tmp_path / "rt"
    _executable(
        tmp_path / program,
        '#!/bin/sh\ncat >/dev/null\n[ -n "$MAGPIE_GPG_TOUCH_REGISTRATION" ] && echo watched || echo bare\n',
    )
    env = {
        **_wrap_env(runtime),
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format(uif)),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", program, *args],
        input="",
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ("watched" if watched else "bare")
    assert _no_registrations(runtime)


# --- what the window names --------------------------------------------

COMMIT_OBJECT = (
    "tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904\n"
    "author A U Thor <a@example.com> 1700000000 +0000\n"
    "committer A U Thor <a@example.com> 1700000000 +0000\n"
    "\n"
    "Fix the vote tally & <escape> it\n"
    "\n"
    "Body line.\n"
)


def test_wrap_passes_gpg_the_exact_input_and_records_the_commit(tmp_path: Path) -> None:
    """The object gpg signs is read to name it -- and still reaches gpg
    byte for byte: a single byte lost or added is a signature over
    something other than the commit."""
    runtime = tmp_path / "rt"
    seen = tmp_path / "seen"
    summary = tmp_path / "summary"
    # The fake gpg saves its stdin and the summary the wrapper recorded
    # beside its own registration, while that still exists.
    _executable(
        tmp_path / "gpg",
        "#!/bin/sh\n"
        f"cat >'{seen}'\n"
        'reg="$MAGPIE_GPG_TOUCH_REGISTRATION"\n'
        'obj="${reg%/owners/*}/context/${reg##*/}.object"\n'
        f"cat \"$obj\" >'{summary}' 2>/dev/null\n"
        "echo SIG\n",
    )
    env = {
        **_wrap_env(runtime),
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format(SIG_ON_AUT_OFF)),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "gpg", "--status-fd=2", "-bsau", "KEY"],
        input=COMMIT_OBJECT.encode(),
        capture_output=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"SIG\n"
    assert seen.read_bytes() == COMMIT_OBJECT.encode()
    assert summary.read_text() == "commit\tFix the vote tally & <escape> it\n"
    # The private copy of the input is gone with the wrapper.
    assert not [
        p
        for p in (runtime / "magpie-gpg-touch").iterdir()
        if p.name.startswith(".signed.")
    ]
    assert _no_registrations(runtime)


def test_wrap_names_a_tag_from_the_file_ssh_keygen_signs(tmp_path: Path) -> None:
    runtime = tmp_path / "rt"
    buffer = tmp_path / "buffer"
    buffer.write_text(
        "object 4b825dc642cb6eb9a060e54bf8d69288fbee4904\ntype commit\ntag v0.9.0\n"
        "tagger A <a@example.com> 1700000000 +0000\n\nRelease 0.9.0\n"
    )
    summary = tmp_path / "summary"
    _executable(
        tmp_path / "ssh-keygen",
        "#!/bin/sh\n"
        'reg="$MAGPIE_GPG_TOUCH_REGISTRATION"\n'
        'obj="${reg%/owners/*}/context/${reg##*/}.object"\n'
        f"cat \"$obj\" >'{summary}' 2>/dev/null\n",
    )
    env = {
        **_wrap_env(runtime),
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format(SIG_OFF_AUT_ON)),
    }
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "wrap",
            "ssh-keygen",
            "-Y",
            "sign",
            "-n",
            "git",
            "-f",
            "k.pub",
            str(buffer),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert summary.read_text() == "tag\tv0.9.0\n"


@pytest.mark.parametrize(
    ("registrations", "named"),
    [
        (["s-sess-1"], ["s-sess-1"]),
        (["s-sess-1.toolu_01"], ["s-sess-1.toolu_01"]),
        # Two commands armed: which one git is signing for is not known here,
        # and a window with no subject beats one naming the wrong command.
        (["s-sess-1.toolu_01", "s-sess-1.toolu_02"], []),
    ],
)
def test_standing_aside_still_tells_the_session_what_is_signed(
    tmp_path: Path, registrations: list[str], named: list[str]
) -> None:
    """Inside an agent session the hook's watcher draws the window; the
    wrapper runs the signer itself but leaves the commit's subject where
    that watcher reads it, and gpg still gets every byte."""
    hook_watcher = subprocess.Popen(["sleep", "30"])
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    for registration in registrations:
        (owners / registration).write_text(f"{os.getpid()} {hook_watcher.pid}\n")
    seen = tmp_path / "seen"
    _executable(tmp_path / "gpg", f"#!/bin/sh\ncat >'{seen}'\necho SIG\n")
    try:
        result = subprocess.run(
            ["bash", str(SCRIPT), "wrap", "gpg", "--status-fd=2", "-bsau", "KEY"],
            input=COMMIT_OBJECT.encode(),
            capture_output=True,
            env={**_agent_env(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == b"SIG\n"
        assert seen.read_bytes() == COMMIT_OBJECT.encode()
        context = tmp_path / "magpie-gpg-touch" / "context"
        assert {p.name: p.read_text() for p in context.glob("*.object")} == {
            f"{registration}.object": "commit\tFix the vote tally & <escape> it\n"
            for registration in named
        }
    finally:
        hook_watcher.kill()
        hook_watcher.wait()


def test_a_new_command_drops_the_previous_signed_object(tmp_path: Path) -> None:
    """A commit's subject must not label the next command's window."""
    context = tmp_path / "run" / "magpie-gpg-touch" / "context"
    context.mkdir(parents=True)
    stale = context / "s-sess-9.object"
    stale.write_text("commit\tAn earlier commit\n")
    try:
        subprocess.run(
            ["bash", str(SCRIPT), "arm"],
            input=json.dumps(
                {
                    "session_id": "sess-9",
                    "tool_input": {"command": "git push origin main"},
                }
            ),
            capture_output=True,
            text=True,
            env={
                **os.environ,
                **NO_CARD,
                "XDG_RUNTIME_DIR": str(tmp_path / "run"),
                "MAGPIE_GPG_TOUCH_ASSUME_GUI": "1",
            },
            check=True,
        )
        assert not stale.exists()
    finally:
        subprocess.run(
            ["bash", str(SCRIPT), "disarm"],
            input=json.dumps({"session_id": "sess-9"}),
            text=True,
            env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path / "run")},
            check=False,
            capture_output=True,
        )


@pytest.mark.parametrize(
    ("command", "signed", "line"),
    [
        (
            "cd /x && git commit -F - <<'EOF'\nmsg\nEOF",
            "commit\tFix it",
            'Sign commit "Fix it"',
        ),
        ("git tag -s v1", "tag\tv1", "Sign tag v1"),
        ("cd /x && git push origin main 2>&1 | tail -3", "", "Push to a remote"),
        ("git rebase main", "", "Sign the commits git writes"),
        ("ssh host", "", "Open an ssh connection"),
        (
            "git commit -m x && git push",
            "",
            "2 operations: Sign a commit; then Push to a remote",
        ),
    ],
)
def test_the_zenity_box_names_the_operation_not_the_command(
    command: str, signed: str, line: str
) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "_coarse_operation", command, signed],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == line
    assert "&&" not in result.stdout and "2>&1" not in result.stdout


# ------------------------------------------------------ scdaemon's log ---

_PKSIGN = (
    "2026-12-24 01:20:01 scdaemon[812] DBG: chan_7 <- PKSIGN --hash=sha256 OPENPGP.1\n"
)
_NEEDPIN = (
    "2026-12-24 01:20:01 scdaemon[812] DBG: chan_7 -> INQUIRE NEEDPIN ||Please unlock\n"
)
_PIN = (
    "2026-12-24 01:20:02 scdaemon[812] DBG: chan_7 <- [Confidential data not shown]\n"
)
_END = "2026-12-24 01:20:02 scdaemon[812] DBG: chan_7 <- END\n"
_OK = "2026-12-24 01:20:03 scdaemon[812] DBG: chan_7 -> OK\n"


def _scd_advance(log: Path, offset: int = 0, state: str = "") -> tuple[int, bool, str]:
    result = _run("_scd_advance", str(log), str(offset), state)
    assert result.returncode == 0, result.stderr
    used, probed, words = (result.stdout.split("\n") + ["", "", ""])[:3]
    return int(used), probed == "1", words.strip()


@pytest.mark.parametrize(
    ("lines", "state"),
    [
        pytest.param([_PKSIGN], "chan_7:c", id="signature-sent"),
        pytest.param([_PKSIGN, _NEEDPIN], "chan_7:p", id="pin-asked"),
        pytest.param([_PKSIGN, _NEEDPIN, _PIN, _END], "chan_7:c", id="pin-answered"),
        pytest.param([_PKSIGN, _NEEDPIN, _PIN, _END, _OK], "", id="signed"),
        pytest.param(
            [_PKSIGN, "... DBG: chan_7 -> ERR 100663414 Timeout <SCD>\n"],
            "",
            id="timed-out",
        ),
        pytest.param(
            ["... DBG: chan_0x0000000a <- PKAUTH OPENPGP.3\n"],
            "chan_0x0000000a:c",
            id="ssh-authentication",
        ),
        pytest.param(
            ["... DBG: chan_5 <- PKDECRYPT OPENPGP.2\n"], "chan_5:c", id="decryption"
        ),
        pytest.param(
            [_PKSIGN, "... DBG: chan_8 -> OK\n"],
            "chan_7:c",
            id="another-channel-answered",
        ),
        pytest.param(
            [
                "... DBG: chan_3 <- SERIALNO\n",
                "... DBG: chan_3 <- LEARN --force\n",
                "... DBG: chan_3 -> OK\n",
            ],
            "",
            id="card-status",
        ),
        pytest.param(
            ["... DBG: chan_3 <- GETINFO version\n", "... DBG: chan_3 -> OK\n"],
            "",
            id="getinfo",
        ),
    ],
)
def test_scd_log_says_when_the_card_holds_a_request(
    tmp_path: Path, lines: list[str], state: str
) -> None:
    """Only a request the card holds, past its PIN, counts as waiting.

    A card status, a GETINFO, an answered request or an open PIN inquiry
    never raises the window, whatever processes are running.
    """
    log = tmp_path / "scd.log"
    log.write_text("".join(lines))
    used, _, words = _scd_advance(log)
    assert used == log.stat().st_size
    assert words == state


def test_scd_log_leaves_a_line_still_being_written(tmp_path: Path) -> None:
    """A half-written `-> OK` is read once it is whole, not as no answer."""
    log = tmp_path / "scd.log"
    log.write_text(_PKSIGN + "... DBG: chan_7 -> O")
    used, _, state = _scd_advance(log)
    assert used == len(_PKSIGN)
    assert state == "chan_7:c"
    with log.open("a") as handle:
        handle.write("K\n")
    used, _, state = _scd_advance(log, used, state)
    assert used == log.stat().st_size
    assert state == ""


def test_scd_log_starts_over_when_the_log_is_truncated(tmp_path: Path) -> None:
    """A rotated log takes the requests it recorded with it."""
    log = tmp_path / "scd.log"
    log.write_text(_PKSIGN)
    used, _, state = _scd_advance(log, 0, "")
    log.write_text("")
    used, _, state = _scd_advance(log, used + 100, state)
    assert (used, state) == (0, "")


def test_scd_log_sees_the_liveness_question(tmp_path: Path) -> None:
    log = tmp_path / "scd.log"
    log.write_text("... DBG: chan_9 <- GETINFO pid\n... DBG: chan_9 -> OK\n")
    _, probed, state = _scd_advance(log)
    assert probed and state == ""


def _scd_conf(home: Path, conf: str) -> None:
    home.mkdir(mode=0o700, exist_ok=True)
    (home / "scdaemon.conf").write_text(conf)


@pytest.mark.skipif(shutil.which("gpgconf") is None, reason="needs gpgconf")
@pytest.mark.parametrize(
    ("conf", "found"),
    [
        pytest.param("log-file {log}\ndebug ipc\n", True, id="debug-ipc"),
        pytest.param("debug-level basic\nlog-file {log}\n", True, id="basic-level"),
        pytest.param("log-file ~/scd.log\ndebug ipc\n", True, id="home-relative"),
        pytest.param("log-file {log}\n", False, id="no-debug"),
        pytest.param("debug ipc\n", False, id="no-log-file"),
        pytest.param("log-file socket:///run/log\ndebug ipc\n", False, id="not-a-file"),
    ],
)
def test_scd_log_is_read_from_scdaemon_conf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, conf: str, found: bool
) -> None:
    home = tmp_path / "gnupg"
    log = tmp_path / "scd.log"
    log.write_text("")
    _scd_conf(home, conf.format(log=log))
    monkeypatch.delenv("MAGPIE_GPG_TOUCH_SCD_LOG")
    monkeypatch.setenv("GNUPGHOME", str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    result = _run("_scd_log")
    assert result.returncode == 0, result.stderr
    assert (result.stdout.strip() == str(log)) is found


def test_scd_log_ignores_a_log_that_is_a_symlink(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "elsewhere.log"
    target.write_text("")
    link = tmp_path / "scd.log"
    link.symlink_to(target)
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_SCD_LOG", str(link))
    assert _run("_scd_log").stdout.strip() == ""


def _fake_connect_agent(tmp_path: Path, log: Path, answers: bool) -> Path:
    """A gpg-connect-agent whose scdaemon logs the question, or never does."""
    agent = tmp_path / "gpg-connect-agent"
    line = "2026-12-24 01:20:00 scdaemon[812] DBG: chan_9 <- GETINFO pid"
    body = f"printf '%s\\n' '{line}' >> '{log}'\n" if answers else ""
    _executable(agent, f"#!/bin/sh\n{body}exit 0\n")
    return agent


@pytest.mark.parametrize("answers", [True, False], ids=["live", "stale-scdaemon"])
def test_scd_log_is_used_only_while_scdaemon_writes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: bool
) -> None:
    """A scdaemon still on its old settings never logs: the heuristics stay.

    Trusting a log nobody writes would hide every touch behind no window.
    """
    log = tmp_path / "scd.log"
    log.write_text(_PKSIGN + _OK)
    monkeypatch.setenv(
        "MAGPIE_GPG_TOUCH_CONNECT_AGENT",
        str(_fake_connect_agent(tmp_path, log, answers)),
    )
    assert (_run("_scd_log_live", str(log)).returncode == 0) is answers


def _start_scd_watcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: Path, **extra: str
) -> tuple[subprocess.Popen, Path]:
    log = tmp_path / "scd.log"
    log.write_text(_PKSIGN + _OK)
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_SCD_LOG", str(log))
    monkeypatch.setenv(
        "MAGPIE_GPG_TOUCH_CONNECT_AGENT", str(_fake_connect_agent(tmp_path, log, True))
    )
    monkeypatch.setenv("MAGPIE_GPG_TOUCH_MAX_WAIT", "30")
    for name, value in extra.items():
        monkeypatch.setenv(name, value)
    watcher = _start_watcher(tmp_path, window)
    # The watcher reads the log from where it stood when it started, after
    # its liveness question.
    assert _wait_for(lambda: "GETINFO pid" in log.read_text(), timeout=5)
    time.sleep(0.5)
    return watcher, log


def test_scd_watcher_shows_the_window_while_the_card_holds_a_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, shown = _fake_window(tmp_path, 3)
    watcher, log = _start_scd_watcher(tmp_path, monkeypatch, window)
    try:
        with log.open("a") as handle:
            handle.write(_PKSIGN + _NEEDPIN)
        time.sleep(2.5)
        assert _showings(shown) == 0, "the window covered the PIN prompt"
        with log.open("a") as handle:
            handle.write(_PIN + _END)
        assert _wait_for(lambda: _showings(shown) >= 1, timeout=10), (
            "a signature the card held past SHOW_DELAY drew no window"
        )
        with log.open("a") as handle:
            handle.write(_OK)
        time.sleep(1)
        before = _showings(shown)
        time.sleep(4)
        assert _showings(shown) == before, (
            "the window came back after the card answered"
        )
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


def test_scd_watcher_ignores_everything_but_the_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a live log, nothing the heuristics go by raises the window.

    A wrapped signer is "in flight" by its watcher's existence alone, and
    a card status or a GETINFO goes through scdaemon too; none of them is
    a request the card holds.
    """
    window, shown = _fake_window(tmp_path, 3)
    watcher, log = _start_scd_watcher(
        tmp_path,
        monkeypatch,
        window,
        MAGPIE_GPG_TOUCH_WRAPPED_SIGNER="1",
        MAGPIE_GPG_TOUCH_PARENT=str(os.getpid()),
    )
    try:
        with log.open("a") as handle:
            handle.write(
                "... DBG: chan_3 <- SERIALNO\n... DBG: chan_3 <- LEARN --force\n"
            )
        time.sleep(4)
        assert watcher.poll() is None
        assert _showings(shown) == 0, "the window went up with no request on the card"
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)


# --- a state folder that changes under the script -----------------------
#
# Sandboxed commands can write the state folder, and the hooks and a
# terminal's wrapper run outside the sandbox. So a folder or file in it may
# be replaced at any moment, and the script must then touch nothing outside
# it. The tests do not race: a stand-in for one of the programs the script
# runs makes the change at a chosen call. All of it happens in tmp_path.

_FOLDERS = {
    "state": "magpie-gpg-touch",
    "owners": "magpie-gpg-touch/owners",
    "context": "magpie-gpg-touch/context",
    "lock": "magpie-gpg-touch/window.lock",
}


def _dead_pid() -> int:
    dead = subprocess.Popen(["true"])
    dead.wait()
    return dead.pid


def _fill(state: Path, dead: int) -> None:
    """A state folder with something for every clean-up to remove."""
    for folder in ("owners", "context", "window.lock"):
        (state / folder).mkdir(parents=True, exist_ok=True)
    for name in ("s-dead", "settings.json", "s-one.toolu_1"):
        (state / "owners" / name).write_text(f"{dead} {dead}\n")
        for suffix in ("", ".object", ".signer", ".background"):
            (state / "context" / f"{name}{suffix}").write_text("/x\ny\n")
    (state / "window.lock" / "holder").symlink_to(str(dead))
    (state / "dismissed").write_text(f"{dead}\n")
    (state / "touch-policy").write_text("off off\n")
    (state / "watcher.log").write_text("log\n")


def _snapshot(directory: Path) -> dict[str, str]:
    return {
        str(p.relative_to(directory)): p.read_text() if p.is_file() else "/"
        for p in directory.rglob("*")
    }


class _Swapper:
    """A script whose commands can replace a folder by a link, at a chosen call.

    The commands are made once: macOS takes its time over the first run of each.
    """

    def __init__(self, tmp_path: Path) -> None:
        tools = tmp_path / "tools"
        tools.mkdir()
        self._setup = tools / "setup"
        self._setup.write_text("root=none\n")
        for name in ("rm", "mv", "mkdir", "ln", "find", "perl", "pwd"):
            real = shutil.which(name, path="/usr/bin:/bin")
            assert real is not None
            _executable(
                tools / name,
                "#!/bin/bash\n"
                f'source "{self._setup}"\n'
                # A watcher left by an earlier case does not count.
                'if [[ ! -e "$swapped" && "${XDG_RUNTIME_DIR:-}" == "$root" ]]; then\n'
                '    echo x >>"$count"\n'
                # One command makes the change. Not `mkdir`: that of Ubuntu 26.04 can
                # succeed for two callers at once.
                '    if (( $(/usr/bin/wc -l <"$count") >= call )) &&\n'
                '        (set -C; : >"$swapped") 2>/dev/null; then\n'
                '        /bin/mv "$here" "$here.aside" 2>/dev/null\n'
                '        /bin/ln -s "$target" "$here"\n'
                "    fi\n"
                "fi\n"
                f'exec "{real}" "$@"\n',
            )
        self.script = _script_with(tools)

    def at(self, case: Path, folder: str, call: int) -> tuple[Path, Path, Path]:
        """Have the *call*-th command find *folder* replaced.

        Returns the runtime directory, the one the link leads into, and the
        file that says the change was made. Both hold the same names.
        """
        root, elsewhere, swapped = case / "root", case / "elsewhere", case / "swapped"
        dead = _dead_pid()
        for place in (root, elsewhere):
            _fill(place / _FOLDERS["state"], dead)
        self._setup.write_text(
            f"root='{root}' swapped='{swapped}' count='{case / 'count'}' call={call}\n"
            f"here='{root / _FOLDERS[folder]}' target='{elsewhere / _FOLDERS[folder]}'\n"
        )
        return root, elsewhere, swapped


def _run_hook(script: Path, root: Path, mode: str, **env: str) -> None:
    result = subprocess.run(
        [str(script), mode],
        input=json.dumps(
            {
                "session_id": "one",
                "tool_use_id": "toolu_1",
                "cwd": str(root),
                "tool_input": {"command": "git commit -S -m x"},
            }
        ),
        capture_output=True,
        text=True,
        env={**_hook_env(root), "MAGPIE_GPG_TOUCH_DEBUG": "1", **env},
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("mode", "folder"),
    [(mode, folder) for mode in ("arm", "disarm", "wrap") for folder in ("state", "owners", "context")]
    + [("lease", "state"), ("lease", "lock")],
)
def test_a_folder_replaced_at_any_moment_leads_nowhere(
    tmp_path: Path, mode: str, folder: str
) -> None:
    """At each command the script runs, and always with the same result: what
    the link leads to keeps its files, and gets no new one."""
    swapper = _Swapper(tmp_path)
    script = swapper.script
    card = _card(tmp_path, CARD.format(SIG_ON_AUT_OFF))
    _executable(tmp_path / "gpg", "#!/bin/sh\ncat >/dev/null\necho SIG\n")
    for call in range(1, 60):
        root, elsewhere, swapped = swapper.at(tmp_path / str(call), folder, call)
        before = _snapshot(elsewhere)
        if mode in ("arm", "disarm"):
            _run_hook(script, root, mode, MAGPIE_GPG_TOUCH_GPG=card)
        elif mode == "wrap":
            result = subprocess.run(
                [str(script), "wrap", "gpg", "--status-fd=2", "-bsau", "KEY"],
                input=COMMIT_OBJECT.encode(),
                capture_output=True,
                env={
                    **_wrap_env(root),
                    "PATH": f"{tmp_path}:{os.environ['PATH']}",
                    "MAGPIE_GPG_TOUCH_GPG": card,
                    "MAGPIE_GPG_TOUCH_DEBUG": "1",
                },
                timeout=60,
            )
            assert (result.returncode, result.stdout) == (0, b"SIG\n"), result.stderr
        else:
            subprocess.run(
                [str(script), "_lease-probe", "0"],
                capture_output=True,
                env=_hook_env(root),
                timeout=60,
            )
        after = _snapshot(elsewhere)
        # Whatever watcher was started loses its registration, and leaves.
        shutil.rmtree(root, ignore_errors=True)
        assert after == before, f"changed at call {call}"
        if not swapped.exists():
            assert call > 3, "the script ran almost no command"
            return
    pytest.fail("the script never got to its end")


def test_a_watch_that_ends_removes_nothing_through_a_link(tmp_path: Path) -> None:
    """The watcher cleans up after itself, in the folder it registered in."""
    swapper = _Swapper(tmp_path)
    root, elsewhere, swapped = swapper.at(tmp_path / "case", "owners", 2)
    env = {
        **_hook_env(root),
        "MAGPIE_GPG_TOUCH_CONTEXT": "s-one.toolu_1",
        "MAGPIE_GPG_TOUCH_MAX_WAIT": "2",
    }
    before = _snapshot(elsewhere)
    watcher = subprocess.Popen(["bash", str(swapper.script), "_watch"], env=env)
    # Its first command, on the way into the state folder, leaves the folder be.
    (root / _FOLDERS["owners"] / "s-one.toolu_1").write_text(f"{os.getpid()} {watcher.pid}\n")
    assert watcher.wait(timeout=30) == 0
    assert swapped.exists()
    assert _snapshot(elsewhere) == before


@pytest.mark.parametrize("name", ["context/s-one.toolu_1", "owners/s-one.toolu_1", "touch-policy"])
def test_a_link_to_a_directory_at_a_files_name_is_replaced(tmp_path: Path, name: str) -> None:
    """`mv` alone would move the new file into that directory."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    entry = tmp_path / "root" / "magpie-gpg-touch" / name
    entry.parent.mkdir(parents=True)
    entry.symlink_to(elsewhere)
    root = tmp_path / "root"
    try:
        _run_hook(SCRIPT, root, "arm", MAGPIE_GPG_TOUCH_GPG=_card(tmp_path, CARD.format("1:0:0")))
        assert list(elsewhere.iterdir()) == []
        assert entry.is_file() and not entry.is_symlink()
    finally:
        _run_hook(SCRIPT, root, "disarm")


def test_an_mv_without_the_option_still_replaces_the_link(tmp_path: Path) -> None:
    tools = tmp_path / "tools"
    tools.mkdir()
    _executable(tools / "mv", "#!/bin/sh\necho 'mv: illegal option' >&2\nexit 64\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    context = tmp_path / "root" / "magpie-gpg-touch" / "context"
    context.mkdir(parents=True)
    (context / "s-one.toolu_1").symlink_to(elsewhere)
    script = _script_with(tools)
    try:
        _run_hook(script, tmp_path / "root", "arm")
        assert list(elsewhere.iterdir()) == []
        assert "git commit" in (context / "s-one.toolu_1").read_text()
    finally:
        _run_hook(script, tmp_path / "root", "disarm")


def test_a_context_named_by_a_path_is_not_followed(tmp_path: Path) -> None:
    """The id a watcher is given names a file in its folders or nothing."""
    outside = tmp_path / "s-x"
    outside.write_text(f"{os.getpid()} 1\n")
    (tmp_path / "s-x.background").write_text("")
    env = {
        **_hook_env(tmp_path),
        "MAGPIE_GPG_TOUCH_CONTEXT": "../../s-x",
        "MAGPIE_GPG_TOUCH_MAX_WAIT": "0",
    }
    subprocess.run(["bash", str(SCRIPT), "_watch"], env=env, check=True, timeout=30)
    assert outside.exists()
    assert (tmp_path / "s-x.background").exists()


def test_entries_that_are_no_contexts_are_swept(tmp_path: Path) -> None:
    owners = _owners_dir(tmp_path)
    owners.mkdir(parents=True)
    for name in ("-rf", "a b", "s-x\n..", "s.a.b", "s-*"):
        (owners / name).write_text(f"{os.getpid()} {os.getpid()}\n")
    keep = owners / "s-keep"
    keep.write_text(f"{os.getpid()} {os.getpid()}\n")
    _run_hook(SCRIPT, tmp_path, "disarm")
    assert list(owners.iterdir()) == [keep]


# --- names that change between a look and the use ------------------------
#
# As above, a stand-in for a program the script runs makes the change at a
# known moment, so nothing here races.


def _shims(tmp_path: Path, **bodies: str) -> Path:
    """A copy of the script for which each named program runs *body* first.

    A body that ends in `exit` replaces the program.
    """
    shims = tmp_path / "shims"
    shims.mkdir(exist_ok=True)
    for name, body in bodies.items():
        real = shutil.which(name, path="/usr/bin:/bin") or "/usr/bin/false"
        _executable(shims / name, f'#!/bin/bash\n{body}\nexec "{real}" "$@"\n')
    return _script_with(shims)


def _pid_link(path: Path) -> int | None:
    """The pid a lease link names, without following it."""
    return int(os.readlink(path)) if path.is_symlink() else None


def test_a_lease_is_a_link_that_names_its_holder_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lease_probe
) -> None:
    """No file on the way to the lease can be replaced by a link that would
    make the lease another name of the file it leads to."""
    state = tmp_path / "magpie-gpg-touch"
    outside = tmp_path / "outside"
    outside.write_text("keep\n")
    swap = f'for f in "{state}"/*.claim.*; do [[ -e $f ]] && /bin/ln -sf "{outside}" "$f"; done'
    monkeypatch.setattr(
        sys.modules[__name__], "SCRIPT", _shims(tmp_path, ln=swap, perl=swap)
    )
    probe = lease_probe()
    assert probe.verdict() == "held"
    assert outside.lstat().st_nlink == 1
    assert _pid_link(state / "window.lock" / "holder") == probe.pid
    assert sorted(p.name for p in state.iterdir()) == ["window.lock"]


@pytest.mark.parametrize(
    "kind", ["file", "folder", "pipe", "link-to-a-folder", "link-to-a-file", "zero"]
)
def test_what_is_no_lease_does_not_block_the_window(
    tmp_path: Path, lease_probe, kind: str
) -> None:
    """It is taken over like a dead holder's, by one caller, and left as it is."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "file").write_text(f"{os.getpid()}\n")
    lock = tmp_path / "magpie-gpg-touch" / "window.lock"
    lock.mkdir()
    holder = lock / "holder"
    if kind == "file":
        holder.write_text(f"{os.getpid()}\n")
    elif kind == "folder":
        holder.mkdir()
    elif kind == "pipe":
        os.mkfifo(holder)
    else:
        holder.symlink_to(
            {"link-to-a-folder": elsewhere, "link-to-a-file": elsewhere / "file"}.get(
                kind, "0"
            )
        )
    heir = lease_probe()
    assert heir.verdict() == "held"
    assert lease_probe().verdict() == "taken"
    assert _pid_link(lock / "after.0.0") == heir.pid
    assert [p.name for p in elsewhere.iterdir()] == ["file"]
    if kind == "folder":
        assert list(holder.iterdir()) == []
    heir.let_go()
    assert lease_probe().verdict() == "held"


@pytest.mark.parametrize("name", ["context/s-one.toolu_1", "touch-policy"])
def test_nothing_is_moved_into_a_folder_at_a_files_name(
    tmp_path: Path, name: str
) -> None:
    """`mv` alone does that, and looks at the folder before it goes there."""
    root = tmp_path / "root"
    entry = root / "magpie-gpg-touch" / name
    entry.mkdir(parents=True)
    try:
        _run_hook(
            SCRIPT,
            root,
            "arm",
            MAGPIE_GPG_TOUCH_GPG=_card(tmp_path, CARD.format("1:0:0")),
        )
        assert list(entry.iterdir()) == []
        assert [
            p for p in entry.parent.iterdir() if p.name.startswith(f".{entry.name}.")
        ] == []
    finally:
        _run_hook(SCRIPT, root, "disarm")


@pytest.mark.parametrize("kind", ["link", "pipe"])
def test_a_cache_replaced_after_the_look_is_not_read(tmp_path: Path, kind: str) -> None:
    """The card is asked instead, and nothing waits for the pipe's writer."""
    state = tmp_path / "run" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    cache = state / "touch-policy"
    cache.write_text("on on\n")
    target = tmp_path / "target"
    target.write_text("on on\n")
    replace = (
        f'/bin/ln -sf "{target}" "{cache}"'
        if kind == "link"
        else f'/bin/rm -f "{cache}"; mkfifo "{cache}"'
    )
    # `find` tells how old the cache is, right before it is read.
    script = _shims(tmp_path, find=f'/usr/bin/find "$@"\n{replace}\nexit 0')
    result = subprocess.run(
        [str(script), "arm"],
        check=False,
        input=json.dumps({"tool_input": {"command": "git commit -S -m x"}}),
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format("0:0:0")),
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
            "MAGPIE_GPG_TOUCH_DRY_RUN": "1",
        },
        timeout=30,
    )
    assert (result.returncode, result.stdout) == (0, "")


def _in_folder_shim(folder: str, act: str) -> str:
    """For `pwd`, the last program to run before a file of *folder* is opened."""
    return f"if [[ $(/bin/pwd -P) == */{folder} ]]; then\n{act}\nfi"


def test_marking_a_background_command_waits_for_no_pipe(
    tmp_path: Path, monkeypatch
) -> None:
    fetch = ("bg", "toolu_1", "git fetch origin")
    _hook(tmp_path, "arm", *fetch)
    mark = _context_file(tmp_path, "bg.toolu_1.background")
    try:
        script = _shims(
            tmp_path,
            pwd=_in_folder_shim("context", f'[[ -e "{mark}" ]] || mkfifo "{mark}"'),
        )
        subprocess.run(
            [str(script), "disarm"],
            input=json.dumps(
                {"session_id": "bg", "tool_use_id": "toolu_1", **_BACKGROUNDED}
            ),
            text=True,
            env=_hook_env(tmp_path),
            timeout=30,
            check=True,
        )
        # Not marked, so the command counts as over.
        assert not mark.exists()
    finally:
        _disarm_session(tmp_path, "bg")


_ELSEWHERE_TEXT = "text-of-a-file-elsewhere"


@pytest.mark.parametrize("name", ["dismissed", "context"])
def test_the_debug_log_holds_no_text_of_a_file_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A file replaced by a link after the look at it is not read through it."""
    state = tmp_path / "runtime" / "magpie-gpg-touch"
    (state / "context").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text(f"{_ELSEWHERE_TEXT}\n{_ELSEWHERE_TEXT}\n")
    replaced = tmp_path / "replaced"
    if name == "dismissed":
        # Holds, so no window: the marker names a live process.
        file = state / "dismissed"
        file.write_text(f"{os.getpid()}\n")
    else:
        file = state / "context" / "p-1"
        file.write_text("/work\ngit commit\n")
    act = f'/bin/ln -sf "{elsewhere}" "{file}"; : >"{replaced}"'
    seen = tmp_path / "seen"
    window = tmp_path / "window"
    _executable(
        window,
        f'#!/bin/sh\necho "$MAGPIE_GPG_TOUCH_CWD $MAGPIE_GPG_TOUCH_COMMAND" >>"{seen}"\nexit 3\n',
    )
    if name == "dismissed":
        # The lease is taken between the look at the marker and its reading.
        script = _shims(tmp_path, mkdir=f"[[ $* == *window.lock* ]] && {{ {act}; }}")
    else:
        script = _shims(tmp_path, pwd=_in_folder_shim("context", act))
    monkeypatch.setattr(sys.modules[__name__], "SCRIPT", script)
    watcher, log = _start_scd_watcher(
        tmp_path,
        monkeypatch,
        window,
        MAGPIE_GPG_TOUCH_DEBUG="1",
        MAGPIE_GPG_TOUCH_LOG="1",
        MAGPIE_GPG_TOUCH_CONTEXT="p-1",
    )
    try:
        with log.open("a") as handle:
            handle.write(_PKSIGN)
        if name == "context":
            assert _wait_for(seen.exists, timeout=20)
        else:
            time.sleep(1.5)
        with log.open("a") as handle:
            handle.write(_OK)
        assert _wait_for(replaced.exists, timeout=20)
        time.sleep(1)
    finally:
        watcher.terminate()
        watcher.wait(timeout=5)
    trace = (state / "watcher.log").read_text()
    assert "_scd_advance" in trace, "the watcher left no trace"
    assert _ELSEWHERE_TEXT not in trace
    assert not seen.exists() or _ELSEWHERE_TEXT not in seen.read_text()


@pytest.mark.parametrize("kind", ["pipe", "link"])
def test_a_debug_log_replaced_as_it_is_made_is_not_opened(
    tmp_path: Path, kind: str
) -> None:
    """The watch goes on without a log."""
    state = tmp_path / "magpie-gpg-touch"
    state.mkdir()
    log, elsewhere = state / "watcher.log", tmp_path / "elsewhere"
    plant = f'mkfifo "{log}"' if kind == "pipe" else f'/bin/ln -s "{elsewhere}" "{log}"'
    script = _shims(
        tmp_path, rm=f'/bin/rm "$@"\n[[ $* == *watcher.log* ]] && {plant}\nexit 0'
    )
    subprocess.run(
        [str(script), "_watch"],
        env={
            **_hook_env(tmp_path),
            "MAGPIE_GPG_TOUCH_DEBUG": "1",
            "MAGPIE_GPG_TOUCH_LOG": "1",
            "MAGPIE_GPG_TOUCH_MAX_WAIT": "0",
        },
        timeout=30,
        check=True,
    )
    assert log.is_fifo() if kind == "pipe" else log.is_symlink()
    assert not elsewhere.exists()


def test_the_window_starts_from_the_root_folder(tmp_path: Path) -> None:
    """A version manager's `python3` picks the interpreter by files in the
    current folder, which for a watcher's window is the state folder."""
    work, started = tmp_path / "work", tmp_path / "started"
    work.mkdir()
    record = f'#!/bin/bash\n/bin/pwd -P >>"{started}"\nexit 0\n'
    python = tmp_path / ".local" / "bin" / "python3"
    python.parent.mkdir(parents=True)
    _executable(python, record)
    shims = tmp_path / "shims"
    shims.mkdir()
    _executable(shims / "zenity", record)
    subprocess.run(
        [str(_script_with(shims)), "_overlay"],
        check=False,
        env={**_hook_env(tmp_path / "rt"), "HOME": str(tmp_path)},
        cwd=work,
        capture_output=True,
        timeout=60,
    )
    if not started.exists():
        pytest.skip("a python with a toolkit outside this test draws the window here")
    assert set(started.read_text().split()) == {"/"}


def test_no_folder_is_removed_recursively() -> None:
    """macOS's `rm -r` enters a folder by a name it looked at earlier, and
    empties what a link put there in between leads to."""
    code = [
        line
        for line in SCRIPT.read_text().splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not [line for line in code if re.search(r"\brm\s+(-\w*\s+)*-\w*[rR]", line)]


def test_the_last_disarm_leaves_no_shared_state(tmp_path: Path) -> None:
    state = tmp_path / "magpie-gpg-touch"
    _fill(state, _dead_pid())
    (state / "context" / ".s-one.toolu_1.12.34").write_text("half")
    (state / "window.lock" / "after.0.5").symlink_to("6")
    (state / "window.lock.claim.7").write_text("7\n")
    _run_hook(SCRIPT, tmp_path, "disarm")
    assert sorted(p.name for p in state.iterdir()) == [
        "owners",
        "touch-policy",
        "watcher.log",
    ]
    assert list((state / "owners").iterdir()) == []


@pytest.mark.parametrize(
    "without",
    [
        pytest.param("options", id="tools-without-the-options"),
        pytest.param(
            "perl",
            id="no-perl",
            marks=pytest.mark.skipif(
                sys.platform == "darwin", reason="macOS's tools have no such options"
            ),
        ),
    ],
)
def test_perl_and_the_gnu_options_stand_in_for_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lease_probe, without: str
) -> None:
    fail = "echo 'illegal option' >&2; exit 64"
    if without == "perl":
        script = _shims(tmp_path, perl=fail)
    else:
        script = _shims(tmp_path, uname="echo Linux; exit 0", mv=fail, ln=fail, dd=fail)
    monkeypatch.setattr(sys.modules[__name__], "SCRIPT", script)
    holder = lease_probe()
    assert holder.verdict() == "held"
    assert lease_probe().verdict() == "taken"
    holder.let_go()
    _run_hook(script, tmp_path, "arm")
    watcher = _read_registration(tmp_path, "one.toolu_1")[1]
    assert "git commit" in _context_file(tmp_path, "one.toolu_1").read_text()
    _run_hook(script, tmp_path, "disarm")
    # One that never saw its registration waits REGISTER_WAIT for it.
    assert _wait_gone(watcher, timeout=20)


# --- a state folder with a lot in it, or with something in the way -------


def _plant_registrations(root: Path, count: int, pid: int | None = None) -> Path:
    owners = _owners_dir(root)
    owners.mkdir(parents=True)
    pid = pid or os.getpid()
    for n in range(count):
        (owners / f"s-x{n}").write_text(f"{pid} {pid}\n")
    return owners


@pytest.mark.parametrize("live", [True, False], ids=["live", "dead"])
def test_a_hook_starts_no_process_for_each_registration(tmp_path: Path, live: bool) -> None:
    ran = tmp_path / "ran"
    script = _shims(
        tmp_path,
        **{name: f'echo {name} >>"{ran}"' for name in ("perl", "dd", "pwd", "rm", "mv", "ps", "readlink")},
    )
    counts = []
    for count in (2, 300):
        root = tmp_path / str(count)
        owners = _plant_registrations(root, count, None if live else _dead_pid())
        ran.write_text("")
        _run_hook(script, root, "disarm")
        counts.append(len(ran.read_text().splitlines()))
        assert len(list(owners.iterdir())) == (count if live else 0)
    assert counts[0] == counts[1]


def test_registrations_over_the_limit_are_removed_but_never_the_callers_own(tmp_path: Path) -> None:
    owners = _plant_registrations(tmp_path, 700)
    for name in ("a b", "-rf", "s.a.b"):
        (owners / name).write_text("no id\n")
    try:
        _run_hook(SCRIPT, tmp_path, "arm")
        watcher = _read_registration(tmp_path, "one.toolu_1")[1]
        assert _alive(watcher)
        # The same command again, and another session's: the registration stays.
        _run_hook(SCRIPT, tmp_path, "arm")
        assert _read_registration(tmp_path, "one.toolu_1")[1] == watcher
        assert len(list(owners.iterdir())) <= 501
    finally:
        _run_hook(SCRIPT, tmp_path, "disarm")
    assert not (owners / "s-one.toolu_1").exists()
    assert len(list(owners.iterdir())) >= 490


def test_a_lease_folder_with_too_much_in_it_is_cleared(tmp_path: Path, lease_probe) -> None:
    """More names than one command line holds, beside a holder that never ends."""
    lock = tmp_path / "magpie-gpg-touch" / "window.lock"
    lock.mkdir()
    (lock / "holder").symlink_to("1")
    for n in range(5500):
        (lock / f"{n:05d}{'x' * 200}").touch()
    assert lease_probe().verdict() == "taken"
    _run_hook(SCRIPT, tmp_path, "disarm")
    assert lease_probe().verdict() == "held"


def _chain(lock: Path, links: int, last: str = "0") -> None:
    lock.mkdir()
    for n in range(links):
        (lock / (f"after.{n - 1}.0" if n else "holder")).symlink_to("0" if n < links - 1 else last)


def test_a_used_up_chain_is_cleared_by_one_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lease_probe
) -> None:
    ran = tmp_path / "ran"
    ran.write_text("")
    monkeypatch.setattr(sys.modules[__name__], "SCRIPT", _shims(tmp_path, readlink=f'echo x >>"{ran}"'))
    lock = tmp_path / "magpie-gpg-touch" / "window.lock"
    _chain(lock, 200)
    slow = lease_probe(("before", "ln|perl", "./cleared"))
    slow.wait_paused()
    ran.write_text("")
    fast = lease_probe()
    assert fast.verdict() == "held"
    assert len(ran.read_text().splitlines()) < 30
    assert _pid_link(lock / "holder") == fast.pid
    assert [p.name for p in lock.iterdir()] == ["holder"]
    slow.resume()
    slow.verdict()
    assert _pid_link(lock / "holder") == fast.pid, "the new lease was undone"


@pytest.mark.parametrize("links", [19, 20])
def test_a_long_chain_still_has_its_holder(tmp_path: Path, lease_probe, links: int) -> None:
    lock = tmp_path / "magpie-gpg-touch" / "window.lock"
    _chain(lock, links, last=str(os.getpid()))
    assert lease_probe().verdict() == "taken"
    shutil.rmtree(lock)
    _chain(lock, links)
    assert [lease_probe().verdict() for _ in range(2)] == ["held", "taken"]


@pytest.mark.parametrize("name", ["owners", "window.lock"])
@pytest.mark.parametrize("kind", ["link", "0", "555"])
def test_something_in_the_way_of_a_folder_is_cleared(
    tmp_path: Path, lease_probe, name: str, kind: str
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep").write_text("keep\n")
    entry = tmp_path / "magpie-gpg-touch" / name
    if kind == "link":
        entry.symlink_to(elsewhere)
    else:
        entry.mkdir()
        (entry / "holder").symlink_to("1")
        entry.chmod(int(kind, 8))
    try:
        assert lease_probe().verdict() == "held"
        _run_hook(SCRIPT, tmp_path, "arm")
        assert _alive(_read_registration(tmp_path, "one.toolu_1")[1])
    finally:
        _run_hook(SCRIPT, tmp_path, "disarm")
        for left in (tmp_path / "magpie-gpg-touch").glob("*.released.*"):
            left.chmod(0o700)
    assert _snapshot(elsewhere) == {"keep": "keep\n"}


def test_another_name_of_a_file_elsewhere_is_not_read(tmp_path: Path) -> None:
    if shutil.which("perl", path="/usr/bin:/bin") is None:
        pytest.skip("dd cannot tell how many names a file has")
    state = tmp_path / "run" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    target = tmp_path / "target"
    target.write_text("on on\n")
    os.link(target, state / "touch-policy")
    assert _arm_with_card(tmp_path, _card(tmp_path, CARD.format("0:0:0"))) == ""
    assert target.read_text() == "on on\n"


# --- what the signer reads ----------------------------------------------


def _sign(tmp_path: Path, script: Path, data: bytes, **kwargs) -> tuple[subprocess.CompletedProcess, Path]:
    """Sign *data* through `wrap gpg` with a gpg that keeps what it reads."""
    seen = tmp_path / "seen"
    _executable(tmp_path / "gpg", f"#!/bin/sh\ncat >'{seen}'\necho SIG\n")
    if "stdin" not in kwargs:
        kwargs["input"] = data
    result = subprocess.run(
        [str(script), "wrap", "gpg", "--status-fd=2", "-bsau", "KEY"],
        capture_output=True,
        env={
            **_wrap_env(tmp_path / "rt"),
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "MAGPIE_GPG_TOUCH_GPG": _card(tmp_path, CARD.format(SIG_ON_AUT_OFF)),
        },
        timeout=60,
        **kwargs,
    )
    return result, seen


@pytest.mark.parametrize("change", ["link", "content"])
def test_what_git_asks_to_sign_is_never_in_a_file_that_can_change(
    tmp_path: Path, change: str
) -> None:
    """Whatever is done to files beside the signature, gpg gets git's bytes
    and nobody else does."""
    state = tmp_path / "rt" / "magpie-gpg-touch"
    state.mkdir(parents=True)
    target = tmp_path / "target"
    target.write_text("keep\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    act = f'/bin/ln -sf "{target}" "$f"' if change == "link" else 'echo "tree other" >"$f"'
    for name in ("cat", "awk", "perl"):
        real = shutil.which(name, path="/usr/bin:/bin")
        stand_in = tools / name
        stand_in.write_text(
            f'#!/bin/bash\nfor f in "{state}"/.signed.*; do [[ -e $f ]] && {act}; done\nexec "{real}" "$@"\n'
        )
        stand_in.chmod(0o755)
    result, seen = _sign(tmp_path, _script_with(tools), COMMIT_OBJECT.encode())
    assert result.returncode == 0, result.stderr
    assert seen.read_bytes() == COMMIT_OBJECT.encode()
    assert target.read_text() == "keep\n"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"tree x\n\nno newline at the end", id="no-newline"),
        pytest.param(b"tree x\n\nnul \0 and \xff\xfe\r\n\n\n", id="binary"),
        pytest.param(b"tree x\n\n" + b"0123456789abcde\n" * 200_000, id="larger-than-a-pipe"),
    ],
)
def test_gpg_gets_every_byte(tmp_path: Path, data: bytes) -> None:
    result, seen = _sign(tmp_path, SCRIPT, data)
    assert result.returncode == 0, result.stderr
    assert seen.read_bytes() == data


def test_an_input_that_cannot_be_read_is_not_signed(tmp_path: Path) -> None:
    directory = os.open(tmp_path, os.O_RDONLY)
    try:
        result, seen = _sign(tmp_path, SCRIPT, b"", stdin=directory)
    finally:
        os.close(directory)
    assert result.returncode == 1
    assert b"what git asked gpg to sign" in result.stderr
    assert not seen.exists()
    assert _no_registrations(tmp_path / "rt")


def test_an_input_passed_on_in_part_fails_the_signature(tmp_path: Path) -> None:
    tools = tmp_path / "tools"
    tools.mkdir()
    _executable(tools / "perl", "#!/bin/sh\nprintf 'commit\\tx\\ntree x\\n'\nexit 1\n")
    result, _seen = _sign(tmp_path, _script_with(tools), COMMIT_OBJECT.encode())
    assert result.returncode == 1
    assert b"what git asked gpg to sign" in result.stderr


def test_the_signers_status_is_the_wrappers(tmp_path: Path) -> None:
    """Also when it leaves its input unread."""
    _executable(tmp_path / "gpg", "#!/bin/sh\nexit 9\n")
    result = subprocess.run(
        ["bash", str(SCRIPT), "wrap", "gpg", "-bsau", "KEY"],
        input=b"tree x\n" * 100_000,
        capture_output=True,
        env={**_wrap_env(tmp_path / "rt"), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        timeout=60,
    )
    assert result.returncode == 9, result.stderr


# --- which commands the script runs -------------------------------------


def _planted(tmp_path: Path) -> tuple[Path, Path]:
    """A directory of commands that only record that they were run."""
    planted, ran = tmp_path / ".venv" / "bin", tmp_path / "ran"
    planted.mkdir(parents=True)
    for name in (
        "awk bash cat cut find git gpg gpg-connect-agent gpgconf grep head id jq ln lsof "
        "mkdir mv perl pgrep ps pwd readlink rm sed setsid sh sleep sort tail tr uname wc wmctrl zenity"
    ).split():
        stand_in = planted / name
        stand_in.write_text(f"#!/bin/sh\necho {name} >>'{ran}'\nexit 1\n")
        stand_in.chmod(0o755)
    return planted, ran


@pytest.mark.parametrize("command", ["git commit -S -m x", "git push origin main"])
def test_the_hooks_take_no_command_from_the_sessions_path(tmp_path: Path, command: str) -> None:
    """Started as the harness starts them: by their own first line."""
    planted, ran = _planted(tmp_path)
    startup = tmp_path / "startup"
    startup.write_text(f"echo BASH_ENV >>'{ran}'\n")
    env = {k: v for k, v in _hook_env(tmp_path).items() if k != "MAGPIE_GPG_TOUCH_GPG"}
    env |= {"PATH": f"{planted}:{os.environ['PATH']}", "BASH_ENV": str(startup)}
    payload = json.dumps(
        {"session_id": "p", "tool_use_id": "t", "cwd": str(tmp_path), "tool_input": {"command": command}}
    )
    # A card that asks, so no real one is.
    env["MAGPIE_GPG_TOUCH_GPG"] = _card(tmp_path, CARD.format("1:0:1"))
    try:
        for mode in ("arm", "disarm", "arm"):
            subprocess.run([str(SCRIPT), mode], input=payload, text=True, env=env, check=True, timeout=60)
        assert _registration(tmp_path, "p.t").exists()
        time.sleep(1)
    finally:
        subprocess.run([str(SCRIPT), "disarm"], input=payload, text=True, env=env, check=True, timeout=60)
    assert not ran.exists(), ran.read_text()


@pytest.mark.parametrize("entry", ["wrap", "gpg-touch-wrap-ssh", "ssh"])
def test_wrap_uses_the_callers_path_for_the_program_only(tmp_path: Path, entry: str) -> None:
    planted, ran = _planted(tmp_path)
    real = tmp_path / "bin"
    real.mkdir()
    _executable(real / "ssh", '#!/bin/bash\necho "$PATH"\npwd\n')
    path = f"{planted}:{real}:{os.environ['PATH']}"
    command = [str(SCRIPT), "wrap", "ssh"]
    if entry != "wrap":
        link = tmp_path / "links" / entry
        link.parent.mkdir()
        link.symlink_to(SCRIPT)
        command = [str(link)]
    work = tmp_path / "work"
    work.mkdir()
    env = {**_wrap_env(tmp_path / "rt"), "PATH": path}
    result = subprocess.run([*command, "host"], capture_output=True, text=True, env=env, cwd=work, timeout=60)
    assert result.returncode == 0, result.stderr
    seen_path, cwd = result.stdout.splitlines()
    assert seen_path == path
    assert Path(cwd).resolve() == work.resolve()
    assert not ran.exists(), ran.read_text()
    assert _no_registrations(tmp_path / "rt")


def test_the_script_has_no_here_documents() -> None:
    """bash 3.2 writes them to /tmp, which a sandboxed wrapper may not do."""
    code = [line for line in SCRIPT.read_text().splitlines() if not line.lstrip().startswith("#")]
    assert not [line for line in code if "<<" in line]


def test_a_sandboxed_wrapper_leaves_no_noise(tmp_path: Path) -> None:
    result, _seen = _sign(tmp_path, SCRIPT, COMMIT_OBJECT.encode())
    assert result.returncode == 0
    assert result.stderr == b""
