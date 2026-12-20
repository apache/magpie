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
"""Check, and on request fast-forward, the comdev MCP server checkouts.

The ``ponymail`` and ``apache-projects`` MCP servers run from a local
``apache/comdev`` checkout that tracks ``main``. This reads where they are
registered in ``~/.claude.json`` -- which the agent's sandbox cannot read,
so the operator runs it in their own terminal -- and, for each checkout,
reports how far it is behind ``apache/comdev`` ``main``.

Run again with ``--refresh <commit>``, the commit a report printed after
"main at", it fast-forwards each checkout to exactly that commit, never
past it, and runs ``npm install`` in each server's directory.

What it trusts and what it does not:

* Only ``~/.claude.json``, user-scope and per-project registrations alike,
  and only an absolute ``…/index.js`` path in a server's ``args``. Never a
  ``.mcp.json``, which a cloned repository or a sandboxed agent can write.
* Only an ``origin`` that is exactly ``apache/comdev`` on GitHub, as
  ``git remote get-url --all`` reports it after any ``insteadOf`` rewrite,
  and only a checkout on ``main``.
* ``git fetch`` and ``git merge`` run with ``core.hooksPath=/dev/null``,
  so no hook in the checkout runs. Beyond that it trusts the checkout's own
  ``.git/config``, as any git command run there does: the checkout is the
  operator's.
* A refresh checks every checkout before changing any, and changes nothing
  in one where the commit is not on the ``main`` just fetched, where the
  checkout is already past it, or where the working tree has local changes,
  which ``npm install`` would otherwise run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: The registered server names this checks; their directories differ
#: (``mcp/ponymail-mcp``, ``mcp/apache-projects-mcp``).
SERVERS = ("ponymail", "apache-projects")

#: Every spelling of the one origin accepted.
COMDEV_ORIGINS = frozenset(
    {
        "https://github.com/apache/comdev",
        "https://github.com/apache/comdev.git",
        "git@github.com:apache/comdev",
        "git@github.com:apache/comdev.git",
        "ssh://git@github.com/apache/comdev",
        "ssh://git@github.com/apache/comdev.git",
    }
)

#: Where a line of the report goes: print, or a test's collector.
type Say = Callable[[str], object]

FULL_SHA = re.compile(r"[0-9a-f]{40}")
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


@dataclass(frozen=True)
class Checked:
    """A server whose checkout passed every check, with the main fetched for it."""

    server: str
    server_dir: str
    root: str
    fetched: str


class RegistrationError(Exception):
    """``~/.claude.json`` could not be read or parsed."""


def registrations(home: Path) -> list[tuple[str, str]]:
    """``(server, index.js)`` for each comdev server registered in ``home/.claude.json``.

    Odd shapes anywhere in the file (a server that is not an object, ``args``
    that are not a list, a project without servers) are skipped, so they
    cannot hide a good registration elsewhere.
    """
    path = home / ".claude.json"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise RegistrationError(
            "cannot read ~/.claude.json, where Claude Code registers MCP servers"
        ) from err
    try:
        data = json.loads(text)
    except ValueError as err:
        raise RegistrationError("could not parse ~/.claude.json") from err
    if not isinstance(data, dict):
        raise RegistrationError("could not parse ~/.claude.json")

    tables = [data.get("mcpServers")]
    projects = data.get("projects")
    if isinstance(projects, dict):
        tables += [p.get("mcpServers") for p in projects.values() if isinstance(p, dict)]

    found: set[tuple[str, str]] = set()
    for table in tables:
        if not isinstance(table, dict):
            continue
        for name in SERVERS:
            entry = table.get(name)
            args = entry.get("args") if isinstance(entry, dict) else None
            if not isinstance(args, list):
                continue
            index_js = next(
                (a for a in args if isinstance(a, str) and a.startswith("/") and a.endswith("/index.js")),
                None,
            )
            if index_js:
                found.add((name, index_js))
    return sorted(found)


def _git(*args: str, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    # stdin is closed: nothing git runs may read the operator's terminal.
    return subprocess.run(
        ["git", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
    )


def _out(*args: str) -> str | None:
    """Stripped stdout of a git command, or None when it failed."""
    result = _git(*args)
    return result.stdout.strip() if result.returncode == 0 else None


def check(server: str, index_js: str, say: Say) -> tuple[Checked, int] | None:
    """Report one server's checkout; return it and its behind-count when every check passed."""
    server_dir = os.path.dirname(index_js)
    root = _out("-C", server_dir, "rev-parse", "--show-toplevel")
    if not root:
        say(f"{server}: {server_dir} is not a git checkout")
        return None
    origin = _git("-C", root, "remote", "get-url", "--all", "origin").stdout.strip()
    if origin not in COMDEV_ORIGINS:
        say(f"{server}: origin of {root} is '{origin}', not apache/comdev; skipped")
        return None
    branch = _out("-C", root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        say(f"{server}: {root} is on '{branch}', not main; run: git -C '{root}' checkout main")
        return None
    fetched = None
    if _git(*NO_HOOKS, "-C", root, "fetch", "-q", "origin", "main").returncode == 0:
        fetched = _out("-C", root, "rev-parse", "--verify", "-q", "FETCH_HEAD")
    if not fetched:
        say(f"{server}: fetch failed in {root}; not checked")
        return None
    count = _out("-C", root, "rev-list", "--count", f"HEAD..{fetched}")
    head = _out("-C", root, "rev-parse", "HEAD")
    if count is None or not count.isdigit() or not head:
        say(f"{server}: cannot compare {root} with the fetched main; not checked")
        return None
    say(
        f"{server}: {server_dir} is {count} commit(s) behind apache/comdev main at {fetched}; "
        f"changes: https://github.com/apache/comdev/compare/{head}...{fetched}"
    )
    return Checked(server, server_dir, root, fetched), int(count)


def refresh(checked: list[Checked], target: str, say: Say) -> int:
    """Fast-forward each checkout to ``target`` and run ``npm install`` per server.

    Every checkout is checked before any changes, so two servers sharing a
    checkout end on the same commit even when the first install rewrites a
    lockfile. Returns how many servers were installed.
    """
    ready: list[Checked] = []
    for c in checked:
        if _git("-C", c.root, "merge-base", "--is-ancestor", target, c.fetched).returncode != 0:
            say(f"{c.server}: {target} is not on the main just fetched for {c.root}; nothing changed")
            continue
        if _git("-C", c.root, "merge-base", "--is-ancestor", "HEAD", target).returncode != 0:
            say(
                f"{c.server}: {c.root} has commits that {target} lacks "
                "(already past it, or local commits); nothing changed"
            )
            continue
        status = _git("-C", c.root, "status", "--porcelain")
        if status.returncode != 0 or status.stdout.strip():
            say(f"{c.server}: {c.root} has local changes; commit or remove them first; nothing changed")
            continue
        ready.append(c)

    installed_count = 0
    for c in ready:
        if _git(*NO_HOOKS, "-C", c.root, "merge", "-q", "--ff-only", target).returncode != 0:
            say(f"{c.server}: fast-forward failed in {c.root}")
            continue
        if _out("-C", c.root, "rev-parse", "HEAD") != target:
            say(f"{c.server}: {c.root} did not end at {target}; nothing installed")
            continue
        try:
            installed = subprocess.run(
                ["npm", "install"], cwd=c.server_dir, stdin=subprocess.DEVNULL, check=False
            )
            ok = installed.returncode == 0
        except OSError:
            ok = False
        if ok:
            say(f"{c.server}: {c.server_dir} is at {target}, npm install done")
            installed_count += 1
        else:
            say(f"{c.server}: npm install failed in {c.server_dir}; run this again to retry")
    return installed_count


def run(home: Path, target: str | None, say: Say = print) -> int:
    if target is not None and not FULL_SHA.fullmatch(target):
        say("--refresh takes the full 40-character commit printed after 'main at'")
        return 1
    try:
        regs = registrations(home)
    except RegistrationError as err:
        say(str(err))
        return 1
    if not regs:
        say("no ponymail or apache-projects registration in ~/.claude.json")
        return 0

    checked: list[Checked] = []
    behind = False
    for server, index_js in regs:
        result = check(server, index_js, say)
        if result:
            checked.append(result[0])
            behind = behind or result[1] > 0

    if target is None:
        if behind:
            say(
                "to update, read the changes, then run this again with --refresh <the commit after 'main at'>"
            )
        return 0
    if refresh(checked, target, say):
        say("restart the agent so the servers reload")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="comdev-mcp-check",
        description=(
            "Report how far the ponymail and apache-projects MCP checkouts registered in "
            "~/.claude.json are behind apache/comdev main; with --refresh, fast-forward them "
            "to a reviewed commit and run npm install."
        ),
    )
    parser.add_argument(
        "--refresh",
        metavar="COMMIT",
        help="the full commit a report printed after 'main at'; fast-forward to it, never past it",
    )
    args = parser.parse_args(argv)
    return run(Path.home(), args.refresh)


if __name__ == "__main__":
    sys.exit(main())
