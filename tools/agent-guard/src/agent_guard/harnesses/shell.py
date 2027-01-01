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
"""Harness-neutral entry points for scripts and wrappers: ``--check`` and ``--exec``."""

import os
import shlex
import subprocess
import sys

from .. import ALLOW_EXIT, DENY_EXIT, USAGE_EXIT, evaluate, write_reason

# Cap on ``--exec`` self-re-entry. A wrapper named e.g. ``git`` placed earlier on
# ``$PATH`` that calls ``--exec git`` will have ``os.execvp`` re-resolve the bare
# name back to itself and loop; this bound turns that runaway into a clear error.
_EXEC_DEPTH_VAR = "_AGENT_GUARD_EXEC_DEPTH"
_EXEC_DEPTH_MAX = 20


def check_main(argv: list[str]) -> int:
    """Harness-neutral check-only entry point (``--check``).

    Takes the command to inspect as ``argv`` (the remaining arguments after the
    ``--check`` flag), joins them into a command string, and runs
    :func:`dispatch`. On a deny it writes the reason to *stdout* and exits
    ``DENY_EXIT``; on allow it exits ``ALLOW_EXIT`` silently.

    Stdout is used (matching the ``--opencode`` convention) so callers can
    capture the reason::

        reason=$(PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --check git push origin main)
        if [ $? -eq 2 ]; then echo "blocked: $reason"; exit 1; fi
        git push origin main

    **Fail-open on decision, like every other entry point:** a *present*
    command that matches no guard rule — or one the engine cannot evaluate
    (a :func:`dispatch` error) — returns ``ALLOW_EXIT`` so a misconfigured
    wrapper never hard-blocks the user. Invoking with **no command at all** is
    a usage error and returns ``USAGE_EXIT`` (not ``DENY_EXIT``), so a caller
    testing ``$? -eq 2`` for a policy deny never mistakes a misinvocation for a
    block.
    """
    if not argv:
        sys.stderr.write("agent-guard --check: no command specified\n")
        return USAGE_EXIT
    command = shlex.join(argv)
    cwd = os.getcwd()
    try:
        verdict = evaluate(command, cwd, can_ask=False)
        reason = verdict.reason if verdict else None
    except Exception as exc:  # fail-open: a guard glitch never blocks the user
        sys.stderr.write(f"agent-guard --check: guard engine error, allowing: {exc}\n")
        return ALLOW_EXIT
    if reason:
        write_reason(sys.stdout, reason)
        return DENY_EXIT
    return ALLOW_EXIT


#: Characters ``cmd.exe`` acts on when it reads a batch file's command line,
#: which it does by its own rules rather than the ones ``shlex.join`` quoted for.
_BATCH_SPECIAL = frozenset('"%!^&|<>()\r\n')
_BATCH_SUFFIXES = (".bat", ".cmd")


def _windows_program(argv0: str, search_path: str) -> str | None:
    """The file ``--exec`` runs for ``argv0`` on Windows, or ``None``.

    As ``CreateProcess`` would, a name without an extension gets ``.exe``. An
    explicit path is taken as given; a bare name is looked up in the absolute
    entries of ``search_path`` only, never in the working directory, so a file
    in the opened project cannot stand in for the program that was checked.
    """
    name = argv0 if os.path.splitext(argv0)[1] else argv0 + ".exe"
    if os.path.dirname(argv0):
        found = os.path.abspath(name)
        return found if os.path.isfile(found) else None
    for directory in search_path.split(os.pathsep):
        if directory and os.path.isabs(directory):
            candidate = os.path.join(directory, name)
            if os.path.isfile(candidate):
                return candidate
    return None


def _windows_name_is_plain(argv0: str) -> bool:
    """Whether Windows opens the file ``argv0`` names, and no other.

    Windows drops trailing dots and spaces from a file name and reads
    ``name:stream`` as a data stream, so ``x.cmd.`` or ``x.cmd::$DATA`` would
    run ``x.cmd`` past an extension check.  A drive prefix sits before the
    last component and is not affected.
    """
    base = os.path.basename(argv0.replace("\\", "/"))
    return bool(base) and base == base.rstrip(". \t") and ":" not in base


def _run_on_windows(argv: list[str]) -> int:
    """Run an allowed command on Windows: resolved as above, no batch reparse."""
    if not _windows_name_is_plain(argv[0]):
        sys.stderr.write(
            f"agent-guard --exec: refusing to run {argv[0]!r}: a program name ending in a dot or a space, "
            "or holding ':' after the drive, is not run on Windows\n"
        )
        return 1
    program = _windows_program(argv[0], os.environ.get("PATH", ""))
    if program is None:
        sys.stderr.write(
            f"agent-guard --exec: {argv[0]}: not found on PATH (the working directory is not searched; "
            "pass a path to run a program from it)\n"
        )
        return 1
    if program.lower().endswith(_BATCH_SUFFIXES) and any(
        _BATCH_SPECIAL.intersection(arg) for arg in argv[1:]
    ):
        sys.stderr.write(
            f"agent-guard --exec: refusing to run batch file {program}: cmd.exe would read its arguments "
            'again, and one contains a character it acts on (" % ! ^ & | < > ( ) or a line break)\n'
        )
        return 1
    # `executable` picks the file; the command line keeps the name the guard saw.
    return subprocess.run(argv, executable=program, check=False).returncode


def exec_main(argv: list[str]) -> int:
    """Harness-neutral check-then-exec entry point (``--exec``).

    Takes the command to execute as ``argv`` (remaining arguments after
    ``--exec``), runs :func:`dispatch`, and either exec-replaces this process
    with the command (allow) or prints the deny reason to *stderr* and exits
    ``DENY_EXIT`` (deny). On allow the process image is replaced via
    :func:`os.execvp` (or executed via :func:`subprocess.run` on Windows, so
    arguments with spaces are quoted properly), so the command's own exit code
    and output are indistinguishable from a direct invocation. On Windows a
    bare name is resolved through ``PATH`` alone, never the working directory,
    and a ``.bat`` / ``.cmd`` target is refused when an argument carries a
    character ``cmd.exe`` would act on (see :func:`_run_on_windows`).

    Any harness or shell integration that can substitute this as the executor
    for ``git`` and ``gh`` commands enforces guard rules without a
    harness-specific hook adapter::

        # As a shell alias (project .bashrc / .zshrc). Safe: aliases are
        # invisible to os.execvp, so the bare name resolves to the real binary.
        alias git='PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec git'
        alias gh='PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec gh'

        # As a wrapper script named 'git' earlier on $PATH than the real one.
        # It MUST exec the real git by absolute path — otherwise --exec would
        # re-resolve the bare name 'git' through $PATH, find this wrapper again,
        # and loop. Adjust the path to your real git.
        #!/usr/bin/env bash
        exec env PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec /usr/bin/git "$@"

    On allow, ``argv[0]`` is passed to :func:`os.execvp`, which resolves a bare
    name through ``$PATH``; pass an absolute path when a same-named wrapper
    shadows the real binary (see above). As a backstop, runaway self-re-entry is
    bounded by ``_EXEC_DEPTH_MAX`` and turned into a clear error rather than an
    unbounded loop.

    **Fail-open on decision, like every other entry point:** if the guard
    engine itself errors (a :func:`dispatch` exception) the command is still
    executed. Invoking with no command is a usage error (``USAGE_EXIT``).
    """
    if not argv:
        sys.stderr.write("agent-guard --exec: no command specified\n")
        return USAGE_EXIT
    command = shlex.join(argv)
    cwd = os.getcwd()
    try:
        verdict = evaluate(command, cwd, can_ask=False)
        reason = verdict.reason if verdict else None
    except Exception as exc:  # fail-open: a guard glitch never blocks the user
        sys.stderr.write(f"agent-guard --exec: guard engine error, allowing: {exc}\n")
        reason = None
    if reason:
        write_reason(sys.stderr, f"agent-guard: {reason}")
        return DENY_EXIT
    # Backstop against a same-named PATH wrapper re-resolving into agent-guard.
    depth = 0
    try:
        depth = int(os.environ.get(_EXEC_DEPTH_VAR, "0"))
    except ValueError:
        depth = 0
    if depth >= _EXEC_DEPTH_MAX:
        sys.stderr.write(
            "agent-guard --exec: refusing to exec — self-re-entry depth "
            f"({depth}) exceeded. A PATH wrapper is re-resolving the bare "
            "command name back to agent-guard; point it at the real binary by "
            "absolute path.\n"
        )
        return 1
    os.environ[_EXEC_DEPTH_VAR] = str(depth + 1)
    # On Windows, subprocess.run quotes arguments properly; on POSIX, execvp
    # replaces the process image on success; on failure either raises OSError
    # and control falls through to the explicit return below.
    try:
        if os.name == "nt":
            return _run_on_windows(argv)
        os.execvp(argv[0], argv)
    except OSError as exc:
        sys.stderr.write(f"agent-guard --exec: {exc}\n")
    return 1
