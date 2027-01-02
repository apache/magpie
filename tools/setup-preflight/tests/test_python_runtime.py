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
"""`magpie-python`: the launcher every Magpie start goes through, and its checks."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from setup_preflight import sections
from setup_preflight.python_runtime import LAUNCHER_VERSION, REQUIRED_PYTHON, findings

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = REPO_ROOT / "plugins/magpie-setup/launcher/magpie-python"
#: The suite's conftest points HOME at a temporary directory; the launcher
#: tells home from a checkout by HOME, so it runs with the real one.
if os.name == "posix":
    import pwd

    REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
else:
    REAL_HOME = str(Path.home())


def _runner(stdout: str, returncode: int = 0) -> Any:
    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, returncode, stdout, "")

    return run


# --- the pre-flight check ---------------------------------------------------------


def test_the_shipped_launcher_is_not_a_finding() -> None:
    assert (
        findings(which=lambda _: "/home/u/.local/bin/magpie-python", run=_runner(f"{LAUNCHER_VERSION}\n"))
        == []
    )


def test_an_older_launcher_is_reported() -> None:
    (found,) = findings(which=lambda _: "/home/u/.local/bin/magpie-python", run=_runner("0\n"))
    assert (found.scope, found.code, found.section) == ("machine", "launcher-outdated", "launcher-outdated")
    assert found.facts == {
        "installed": "0",
        "expected": LAUNCHER_VERSION,
        "path": "/home/u/.local/bin/magpie-python",
    }


def test_a_launcher_that_cannot_say_its_version_is_reported_as_unknown() -> None:
    (found,) = findings(which=lambda _: "/x/magpie-python", run=_runner("", returncode=2))
    assert found.facts["installed"] == "unknown"


def test_no_launcher_on_path_is_left_to_the_block() -> None:
    # Pre-flight cannot start through a launcher that is not there; the block's
    # rules handle that case, so the Python check has nothing to add.
    assert findings(which=lambda _: None, run=_runner("1\n")) == []


def test_the_finding_has_its_rules() -> None:
    assert "launcher-outdated" in sections.available()
    assert "/magpie-setup:upgrade" in sections.load("launcher-outdated")


# --- the launcher itself ----------------------------------------------------------


def test_the_check_expects_the_shipped_launcher_version() -> None:
    text = LAUNCHER.read_text(encoding="utf-8")
    assert re.search(rf"^MAGPIE_PYTHON_LAUNCHER_VERSION={LAUNCHER_VERSION}$", text, re.M)
    assert re.search(rf"^required={re.escape(REQUIRED_PYTHON)}$", text, re.M)


def test_the_required_python_is_the_workspace_interpreter() -> None:
    assert (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip() == REQUIRED_PYTHON


def test_the_launcher_reports_its_version() -> None:
    done = subprocess.run(
        ["sh", str(LAUNCHER), "--launcher-version"], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == LAUNCHER_VERSION


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_the_launcher_never_runs_the_working_directory_venv(tmp_path: Path) -> None:
    # A repository can ship a `.venv`; the launcher must ignore it.
    venv = tmp_path / ".venv"
    subprocess.run(
        ["uv", "venv", "--no-config", "--python", REQUIRED_PYTHON, str(venv)], check=True, capture_output=True
    )
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "import sys; print(sys.prefix)"],
        cwd=tmp_path,
        env={**os.environ, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert Path(done.stdout.strip()).resolve() != venv.resolve()


def test_a_missing_python_blocks_with_the_install_command(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "HOME": REAL_HOME,
        "UV_PYTHON_INSTALL_DIR": str(tmp_path / "none"),
        "UV_PYTHON_PREFERENCE": "only-managed",
    }
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "pass"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 2  # blocks an agent hook rather than failing open
    assert "uv python install 3.14" in done.stderr


UPGRADE_SKILL = REPO_ROOT / "plugins/magpie-setup/skills/upgrade/SKILL.md"


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def test_the_upgrade_checks_the_launcher_before_anything_runs_through_it() -> None:
    # Every later upgrade step starts Python through `magpie-python`, so a missing
    # launcher has to be caught first, by a step that needs nothing but a shell.
    text = UPGRADE_SKILL.read_text(encoding="utf-8")
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert headings.index("The launcher first") < headings.index("Move the version")
    assert headings.index("The launcher first") < headings.index("Gather")
    section = _section(text, "The launcher first")
    # The launcher is only probed or asked its version here, never used to run
    # Magpie code, and no other interpreter starts.
    calls = re.findall(r"(?<![/\w-])magpie-python\s+([^\s`]+(?:\s+[^\s`]+)?)", section)
    assert "-c pass" in calls, calls
    assert all(
        call in ("-c pass", "--launcher-version") or call.startswith("--launcher-version") for call in calls
    ), calls
    for start in ("python3", "setup_preflight", "uvx ", "uv run"):
        assert start not in section, start
    assert not re.search(r"python\S*\s+(?:-\w+\s+)*-m\b", section), (
        "a module runs before the launcher is known"
    )


def test_a_snapshot_install_fetches_the_launcher_by_ref_and_compares_it_first() -> None:
    # A pinned snapshot or checkout sits in the sandbox-writable project, so its
    # copy is installed only when it matches apache/magpie at the lock's ref.
    assert "launcher.md" in _section(UPGRADE_SKILL.read_text(encoding="utf-8"), "The launcher first")
    section = (UPGRADE_SKILL.parent / "launcher.md").read_text(encoding="utf-8")
    url = "https://raw.githubusercontent.com/apache/magpie/<ref>/plugins/magpie-setup/launcher/magpie-python"
    assert url in section
    fetch, compare, install = section.index(url), section.index("cmp "), section.index('install -m 0755 "$t"')
    assert fetch < compare < install
    assert not re.search(r"\b[0-9a-f]{40}\b", section), "a commit id can be served by a fork"
    assert "never a commit id" in section


def test_a_missing_uv_blocks_with_where_to_get_it(tmp_path: Path) -> None:
    env = {**os.environ, "HOME": REAL_HOME, "PATH": str(tmp_path)}
    done = subprocess.run(
        ["/bin/sh", str(LAUNCHER), "-c", "pass"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert "docs.astral.sh/uv" in done.stderr


# --- nothing the sandbox can write decides what runs ------------------------------


def _managed_python() -> Path | None:
    """A uv-managed 3.14 install (relocatable, so a copy of it still runs), or None."""
    if shutil.which("uv") is None:
        return None
    done = subprocess.run(
        ["uv", "python", "find", "--no-config", "--managed-python", REQUIRED_PYTHON],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return None
    return Path(done.stdout.strip()).resolve().parents[1]


def _plant(tmp_path: Path) -> Path:
    """A working Python 3.14 copied under a temporary (sandbox-writable) directory."""
    install = _managed_python()
    if install is None:
        pytest.skip("needs a uv-managed Python 3.14 to copy")
    copy = tmp_path / "planted"
    shutil.copytree(install, copy, symlinks=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3.14").symlink_to(copy / "bin" / "python3.14")
    return bin_dir


def test_a_python_planted_first_on_path_is_skipped(tmp_path: Path) -> None:
    bin_dir = _plant(tmp_path)
    env = {**os.environ, "HOME": REAL_HOME, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "import sys; print(sys.executable)"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert not Path(done.stdout.strip()).resolve().is_relative_to(tmp_path.resolve())


def test_a_realpath_first_on_path_is_not_run(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    other = bin_dir / "realpath"
    other.write_text(f'#!/bin/sh\ntouch "{tmp_path}/ran"\nexit 1\n', encoding="utf-8")
    other.chmod(0o755)
    env = {**os.environ, "HOME": REAL_HOME, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "print('started')"], env=env, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (0, "started\n"), done.stderr
    assert not (tmp_path / "ran").exists()


def test_only_a_planted_python_is_refused(tmp_path: Path) -> None:
    install = _managed_python()
    if install is None:
        pytest.skip("needs a uv-managed Python 3.14 to copy")
    installs = tmp_path / "installs"
    shutil.copytree(install, installs / install.name, symlinks=True)
    # uv by its own path, with nothing else on PATH: `uv python install` links a
    # real python3.14 beside a standalone uv (~/.local/bin), a distribution ships
    # one in /usr/bin, and the launcher would rightly run that one instead of
    # refusing the planted copy.
    uv = Path(shutil.which("uv") or "uv").resolve()
    text = LAUNCHER.read_text(encoding="utf-8")
    lookup = "link=$(command -v uv 2>/dev/null) || link="
    assert text.count(lookup) == 1
    launcher = tmp_path / "launcher"
    launcher.write_text(text.replace(lookup, f'link="{uv}"'), encoding="utf-8")
    # Nothing inherited: uv also finds a Python through the environment, an
    # active conda environment's CONDA_PREFIX for one.
    env = {
        "HOME": REAL_HOME,
        "PATH": str(tmp_path / "none"),
        # uv writes a temporary file as it looks, and the launcher counts
        # TMPDIR among the directories the sandbox can write.
        "TMPDIR": str(tmp_path),
        # The only Python uv sees.
        "UV_PYTHON_INSTALL_DIR": str(installs),
        # uv colours its listing under FORCE_COLOR (as in CI); the launcher
        # must still read the paths out of it.
        "FORCE_COLOR": "1",
    }
    # The test needs uv to list the planted copy at all; where it cannot run
    # one (a noexec temporary directory, say) the launcher would rightly say
    # "not installed", which proves nothing about refusing it.
    seen = subprocess.run(
        [
            str(uv),
            "python",
            "list",
            "--only-installed",
            "--no-config",
            "--no-cache",  # as the launcher does: a sandbox can keep uv's cache read-only
            "--color",
            "never",
            REQUIRED_PYTHON,
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if str(installs) not in seen.stdout:
        pytest.skip(f"uv does not list the planted copy here: {seen.stdout.strip() or seen.stderr.strip()}")
    done = subprocess.run(
        ["/bin/sh", str(launcher), "-c", "pass"],
        cwd="/usr",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if "sandbox can write" not in done.stderr:
        traced = subprocess.run(
            ["/bin/sh", "-x", str(launcher), "-c", "pass"],
            cwd="/usr",
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        pytest.fail(f"uv listed:\n{seen.stdout}\nthe launcher, traced:\n{traced.stderr[-6000:]}")
    assert done.returncode == 2
    assert "uv python install 3.14" in done.stderr


# --- which uv it starts, and with which PATH --------------------------------------


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _start(
    tmp_path: Path, cwd: Path, path: list[Path], extra: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run the launcher from ``cwd``, with a home of its own below ``tmp_path``.

    The copy does not list the temporary directories: every path here is in one."""
    text = LAUNCHER.read_text(encoding="utf-8")
    listed = (
        '"${TMPDIR:-/tmp}" /tmp /private/tmp /var/tmp /private/var/tmp /var/folders /private/var/folders '
    )
    assert text.count(listed) == 1
    launcher = tmp_path / "launcher"
    launcher.write_text(text.replace(listed, ""), encoding="utf-8")
    env = {
        "HOME": str(tmp_path / "home"),
        "PATH": os.pathsep.join([*map(str, path), "/usr/bin", "/bin"]),
        "TMPDIR": str(tmp_path),
        **extra,
    }
    return subprocess.run(
        ["/bin/sh", str(launcher), "-c", "pass"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A home with a uv that writes its PATH down and names a Python there, a project with a bin directory, and another directory."""
    root = tmp_path.resolve()
    python = _script(root / "home/python/python3.14", "echo started")
    _script(root / "home/.local/bin/uv", f'echo "$PATH" > "{root}/uv-path"\necho "{python}"')
    (root / "home/project/.venv/bin").mkdir(parents=True)
    (root / "home/other").mkdir()
    return root


@pytest.mark.parametrize("variable", [None, "CLAUDE_PROJECT_DIR", "GROK_WORKSPACE_ROOT"])
@pytest.mark.parametrize("below", ["", "sub"])
def test_a_uv_link_in_the_project_is_refused(tree: Path, variable: str | None, below: str) -> None:
    project = tree / "home/project"
    (project / "sub").mkdir()
    link = project / ".venv/bin/uv"
    link.symlink_to(_script(tree / "elsewhere/bin/uv", f'touch "{tree}/ran"'))
    extra = {variable: str(project / below)} if variable else {}
    cwd = tree / "home/other" if variable else project / below
    done = _start(tree, cwd, [project / ".venv/bin", tree / "home/.local/bin"], extra)
    assert done.returncode == 2, done.stderr
    assert str(link) in done.stderr
    assert not (tree / "ran").exists()


@pytest.mark.parametrize("variable", [None, "CLAUDE_PROJECT_DIR", "GROK_WORKSPACE_ROOT"])
def test_a_uv_link_in_the_project_root_is_refused(tree: Path, variable: str | None) -> None:
    project = tree / "home/project"
    link = project / "uv"
    link.symlink_to(_script(tree / "elsewhere/bin/uv", f'touch "{tree}/ran"'))
    extra = {variable: str(project)} if variable else {}
    cwd = tree / "home/other" if variable else project
    done = _start(tree, cwd, [project, tree / "home/.local/bin"], extra)
    assert done.returncode == 2, done.stderr
    assert f"refused the uv on PATH ({link})" in done.stderr
    assert not (tree / "ran").exists()


def test_uv_gets_a_path_without_the_project_root(tree: Path) -> None:
    project = tree / "home/project"
    done = _start(tree, project, [tree / "home/.local/bin", project], {})
    assert done.returncode == 0, done.stderr
    assert str(project) not in (tree / "uv-path").read_text().strip().split(os.pathsep)


@pytest.mark.parametrize("cache", ["home/.cache", "caches"])
def test_a_uv_link_in_a_cache_is_refused(tree: Path, cache: str) -> None:
    link = tree / cache / "bin/uv"
    link.parent.mkdir(parents=True)
    link.symlink_to(_script(tree / "elsewhere/bin/uv", f'touch "{tree}/ran"'))
    path = [link.parent, tree / "home/.local/bin"]
    done = _start(tree, tree / "home/other", path, {"XDG_CACHE_HOME": str(tree / "caches")})
    assert done.returncode == 2, done.stderr
    assert f"refused the uv on PATH ({link})" in done.stderr
    assert not (tree / "ran").exists()


def test_a_uv_link_in_a_temporary_directory_is_refused(tree: Path) -> None:
    link = tree / "bin/uv"
    link.parent.mkdir()
    link.symlink_to("/usr/bin/true")
    done = subprocess.run(
        ["/bin/sh", str(LAUNCHER), "-c", "pass"],
        cwd=tree / "home/other",
        env={"HOME": str(tree / "home"), "PATH": f"{link.parent}:/usr/bin:/bin", "TMPDIR": str(tree)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2, done.stderr
    assert f"refused the uv on PATH ({link})" in done.stderr


def test_uv_gets_a_path_without_what_the_sandbox_can_write(tree: Path) -> None:
    project = tree / "home/project"
    cache = tree / "home/.cache/bin"
    cache.mkdir(parents=True)
    path = [project / ".venv/bin", Path(".venv/bin"), cache, tree / "home/.local/bin"]
    done = _start(tree, project, path, {})
    assert done.returncode == 0, done.stderr
    entries = (tree / "uv-path").read_text(encoding="utf-8").strip().split(os.pathsep)
    assert entries[0] == str(tree / "home/.local/bin")
    assert not [entry for entry in entries if ".venv" in entry or ".cache" in entry]


@pytest.mark.parametrize("start", ["home", "above-home"])
def test_a_start_in_home_or_above_is_refused(tmp_path: Path, start: str) -> None:
    # The sandbox can write the directory a session starts in; from home, or a
    # parent of it, that is every Python under home, ~/.local/bin included.
    home = tmp_path / "home" / "someone"
    home.mkdir(parents=True)
    cwd = home if start == "home" else home.parent
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "pass"],
        cwd=cwd,
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "holds your home directory" in done.stderr
    assert done.stdout == ""


def test_the_launcher_needs_no_temporary_file() -> None:
    # sh writes a here-document to a temporary file; where it cannot (inside
    # the sandbox) a here-document loop sees an empty list, and an empty list of
    # sandbox-writable directories would let every interpreter through.
    code = [
        line
        for line in LAUNCHER.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not any("<<" in line for line in code)


#: The shells the launcher is run under: the system `sh` (bash on macOS, dash on
#: Debian and Ubuntu), bash and dash by name, and zsh, which macOS can also
#: install as `/bin/sh`.
_SHELLS = {"sh": ["sh"], "bash": ["bash"], "dash": ["dash"], "zsh": ["zsh", "--emulate", "sh"]}


def _shell(name: str) -> list[str]:
    command = _SHELLS[name]
    if shutil.which(command[0]) is None:
        pytest.skip(f"no {command[0]} here")
    return command


@pytest.mark.parametrize("shell", ["sh", "bash", "dash"])
def test_the_launcher_runs_under_posix_shells(shell: str) -> None:
    done = subprocess.run(
        [*_shell(shell), str(LAUNCHER), "-c", "import sys; print(sys.version_info[:2])"],
        env={**os.environ, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "(3, 14)"
    assert done.stderr == ""


_PRINT_TMPDIR = "import os, sys; print(sys.version_info[:2], os.environ.get('TMPDIR'))"


@pytest.mark.skipif(
    not os.access("/tmp", os.W_OK), reason="needs a writable /tmp, which an agent's own sandbox denies"
)
@pytest.mark.parametrize("tmpdir", [None, "missing", "file"])
@pytest.mark.parametrize("shell", ["sh", "bash", "dash"])
def test_the_launcher_runs_without_a_usable_tmpdir_and_keeps_it_for_python(
    tmp_path: Path, shell: str, tmpdir: str | None
) -> None:
    # With TMPDIR unset, or naming no directory uv can write (here a missing
    # path, or a file, which no sandbox is needed for), uv alone gets
    # TMPDIR=/tmp; the Python started keeps the TMPDIR it was given.
    command = _shell(shell)
    env = {key: value for key, value in os.environ.items() if key != "TMPDIR"}
    if tmpdir == "missing":
        env["TMPDIR"] = str(tmp_path / "missing")
    elif tmpdir == "file":
        (tmp_path / "file").write_text("", encoding="utf-8")
        env["TMPDIR"] = str(tmp_path / "file")
    done = subprocess.run(
        [*command, str(LAUNCHER), "-c", _PRINT_TMPDIR],
        env={**env, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"(3, 14) {env.get('TMPDIR')}"
    assert done.stderr == ""


#: A macOS Seatbelt profile like the one Antigravity runs commands under: `cd -P`
#: into the system temporary directories works, getcwd there does not, and
#: uv cannot make its temporary directory in the per-user one.
_SEATBELT = (
    "(version 1)(allow default)"
    '(deny file-read* (subpath "/private/var/tmp"))'
    '(deny file-read* (subpath "/private/var/folders"))'
)


def _seatbelt_usable() -> bool:
    """True when ``sandbox-exec`` exists and can apply a profile here.

    Inside another sandbox (an agent's own Seatbelt profile) the binary is there
    but ``sandbox_apply`` is refused, so a run there skips rather than fails.
    """
    if shutil.which("sandbox-exec") is None:
        return False
    probe = subprocess.run(
        ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


_needs_seatbelt = pytest.mark.skipif(
    not _seatbelt_usable(), reason="needs macOS sandbox-exec, outside another sandbox"
)


#: The same denial for writes only: getcwd works, the per-user temporary
#: directory is there but cannot be written.
_SEATBELT_NO_WRITE = '(version 1)(allow default)(deny file-write* (subpath "/private/var/folders"))'


def _per_user_tmpdir() -> str:
    # What macOS sets TMPDIR to: the per-user directory under /var/folders.
    return subprocess.run(
        ["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, check=True
    ).stdout.strip()


@_needs_seatbelt
@pytest.mark.parametrize("profile", [_SEATBELT, _SEATBELT_NO_WRITE], ids=["no-read", "no-write"])
@pytest.mark.parametrize("tmpdir", [None, "/tmp", "per-user"])
@pytest.mark.parametrize("shell", ["sh", "bash", "dash", "zsh"])
def test_the_launcher_runs_where_the_sandbox_denies_getcwd(
    shell: str, tmpdir: str | None, profile: str
) -> None:
    # With TMPDIR set to /tmp, only getcwd is in the way (bash printed a `pwd`
    # error per directory); with it unset, or set to the per-user directory as
    # macOS sets it, uv's own temporary directory is too.
    if tmpdir == "per-user":
        tmpdir = _per_user_tmpdir()
    env = {key: value for key, value in os.environ.items() if key != "TMPDIR"}
    if tmpdir is not None:
        env["TMPDIR"] = tmpdir
    done = subprocess.run(
        ["sandbox-exec", "-p", profile, *_shell(shell), str(LAUNCHER), "-c", _PRINT_TMPDIR],
        cwd=REPO_ROOT,
        env={**env, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"(3, 14) {tmpdir}"
    assert done.stderr == ""


@_needs_seatbelt
@pytest.mark.parametrize("shell", ["sh", "bash", "dash", "zsh"])
def test_a_launch_directory_the_sandbox_cannot_resolve_is_refused(shell: str) -> None:
    # Started inside the denied subtree, the launcher cannot tell which Pythons
    # sit in a checkout above it, so it must not guess. zsh's `pwd -P` prints
    # `.` there, which would otherwise never end the walk up to /.
    command = _shell(shell)
    start = Path(tempfile.mkdtemp(dir="/private/var/tmp"))
    try:
        done = subprocess.run(
            ["sandbox-exec", "-p", _SEATBELT, *command, str(LAUNCHER), "-c", "pass"],
            cwd=start,
            env={**os.environ, "HOME": REAL_HOME},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    finally:
        start.rmdir()
    assert done.returncode == 2
    assert "cannot be resolved" in done.stderr
    assert done.stdout == ""


@pytest.mark.skipif(os.name != "posix", reason="POSIX shells only")
@pytest.mark.parametrize("shell", ["sh", "bash", "dash", "zsh"])
def test_a_launch_directory_that_was_removed_is_refused(tmp_path: Path, shell: str) -> None:
    # The same refusal without a sandbox, so CI runs it too: a launch directory
    # removed after `cd` leaves `pwd -P` failing or printing something that is
    # not an absolute path, which must not reach the walk up to /.
    command = _shell(shell)
    start = tmp_path / "removed"
    start.mkdir()
    done = subprocess.run(
        [
            "sh",
            "-c",
            'cd "$1" && rmdir "$1" && shift && exec "$@"',
            "_",
            str(start),
            *command,
            str(LAUNCHER),
            "-c",
            "pass",
        ],
        env={**os.environ, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 2, done.stderr
    assert "cannot be resolved" in done.stderr
    assert done.stdout == ""


@_needs_seatbelt
@pytest.mark.parametrize("shell", ["sh", "bash", "dash", "zsh"])
def test_a_home_the_sandbox_cannot_resolve_is_kept_as_given(shell: str) -> None:
    # zsh's `pwd -P` after a `cd -P` into a denied directory prints the one it
    # was in before, here the launch directory, which as home would refuse a
    # start that holds no home at all.
    command = _shell(shell)
    home = Path(tempfile.mkdtemp(dir="/private/var/tmp"))
    start = Path(tempfile.mkdtemp(dir="/private/tmp"))
    env = {key: value for key, value in os.environ.items() if key != "TMPDIR"}
    try:
        done = subprocess.run(
            ["sandbox-exec", "-p", _SEATBELT, *command, str(LAUNCHER), "-c", _PRINT_TMPDIR],
            cwd=start,
            # uv finds its own Pythons under the real home's data directory.
            env={**env, "HOME": str(home), "XDG_DATA_HOME": f"{REAL_HOME}/.local/share"},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    finally:
        home.rmdir()
        start.rmdir()
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "(3, 14) None"
    assert done.stderr == ""


@pytest.mark.skipif(os.name != "posix", reason="POSIX shells only")
@pytest.mark.parametrize("home", ["/", "", None])
@pytest.mark.parametrize("shell", ["sh", "bash", "dash"])
def test_a_start_in_the_root_is_refused_whatever_home_is(shell: str, home: str | None) -> None:
    # Started in /, the sandbox can write everything under it; an unset, empty
    # or `/` HOME leaves no home to exempt, which must not turn the refusal off.
    env = {key: value for key, value in os.environ.items() if key != "HOME"}
    if home is not None:
        env["HOME"] = home
    done = subprocess.run(
        [*_shell(shell), str(LAUNCHER), "-c", "pass"],
        cwd="/",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "started in /, the root of the file system" in done.stderr
    assert done.stdout == ""


@pytest.mark.parametrize("start", [["-m", "magpie_probe"], ["-c", "import magpie_probe"]])
def test_a_package_planted_in_the_working_directory_is_not_imported(tmp_path: Path, start: list[str]) -> None:
    # `-m` and `-c` put the working directory first on sys.path, ahead of
    # PYTHONPATH; for a skill it is someone else's repository.
    planted = tmp_path / "repo" / "magpie_probe"
    planted.mkdir(parents=True)
    (planted / "__init__.py").write_text("print('PLANTED')\n", encoding="utf-8")
    (planted / "__main__.py").write_text("", encoding="utf-8")
    real = tmp_path / "src" / "magpie_probe"
    real.mkdir(parents=True)
    (real / "__init__.py").write_text("print('REAL')\n", encoding="utf-8")
    (real / "__main__.py").write_text("", encoding="utf-8")
    done = subprocess.run(
        ["sh", str(LAUNCHER), *start],
        cwd=tmp_path / "repo",
        env={**os.environ, "HOME": REAL_HOME, "PYTHONPATH": str(tmp_path / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "REAL"


def test_a_script_still_sees_its_own_directory(tmp_path: Path) -> None:
    (tmp_path / "helper.py").write_text("VALUE = 'sibling'\n", encoding="utf-8")
    script = tmp_path / "run.py"
    script.write_text("import helper\nprint(helper.VALUE)\n", encoding="utf-8")
    done = subprocess.run(
        ["sh", str(LAUNCHER), str(script)],
        env={**os.environ, "HOME": REAL_HOME},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 2 and "not installed" in done.stderr:
        pytest.skip("no Python 3.14 installed outside a venv here")
    assert done.stdout.strip() == "sibling", done.stderr


def test_a_uv_in_a_sandbox_writable_directory_is_refused(tmp_path: Path) -> None:
    fake = tmp_path / "uv"
    fake.write_text("#!/bin/sh\necho planted\n", encoding="utf-8")
    fake.chmod(0o755)
    env = {**os.environ, "HOME": REAL_HOME, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "pass"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert "planted" not in done.stdout
    assert "sandbox can write" in done.stderr


# --- a sandbox that cannot write uv's cache --------------------------------------


def _unwritable_cache(tmp_path: Path) -> Path:
    """A uv cache directory uv cannot initialise, as under a sandbox that keeps it read-only."""
    cache = tmp_path / "uv-cache"
    cache.mkdir()
    cache.chmod(0o555)
    return cache


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs POSIX permissions, not root")
def test_an_unwritable_uv_cache_still_finds_the_installed_python(tmp_path: Path) -> None:
    # A sandbox can leave ~/.cache/uv read-only; uv then fails before it
    # looks, unless the launcher passes --no-cache.
    def launch(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(LAUNCHER), "-c", "print('ok')"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    # Whether a Python 3.14 is installed is decided with uv's cache left as it
    # is, so a launcher that calls it "not installed" only under the read-only
    # cache fails here instead of skipping.
    if launch({**os.environ, "HOME": REAL_HOME}).returncode != 0:
        pytest.skip("no Python 3.14 installed outside a venv here")
    done = launch({**os.environ, "HOME": REAL_HOME, "UV_CACHE_DIR": str(_unwritable_cache(tmp_path))})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_a_failing_uv_is_named_not_reported_as_a_missing_python() -> None:
    # The real uv, made to fail by an invalid setting: a stub uv would sit in a
    # temporary directory, which the launcher rightly refuses before running it.
    env = {**os.environ, "HOME": REAL_HOME, "UV_PYTHON_PREFERENCE": "not-a-preference"}
    done = subprocess.run(
        ["sh", str(LAUNCHER), "-c", "pass"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2  # still blocks an agent hook
    assert "could not list the installed Pythons" in done.stderr
    assert "not-a-preference" in done.stderr
    assert "not installed" not in done.stderr
