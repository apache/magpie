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
"""`vetted-op-read host-probes`: facts about this machine's secure setup that the sandbox hides.

`setup-upgrade`, `setup-isolated-setup-update` and `setup-isolated-setup-verify`
need a few facts that live in files the sandbox denies, and used to hand the
operator a command to paste for each. `vetted-op-read` runs outside the
sandbox, allowlisted, so this subcommand reads them and prints one JSON object
of **derived facts**, never a file's content:

- ``rc``: for ``~/.bashrc`` and ``~/.zshrc``, the path each `agent-iso.sh` /
  `claude-iso.sh` source line names, and whether ``alias claude=claude-iso`` is set;
- ``uv_config``: the ``cache-dir`` value of ``~/.config/uv/uv.toml`` and nothing
  else from that file (it can also hold index credentials);
- ``agent_iso``: whether ``~/.config/apache-magpie/agent-iso.sh`` is byte for byte
  the installed plugin's copy, with both SHA-256 digests;
- ``comdev_mcp``: for each ``ponymail`` / ``apache-projects`` server registered in
  ``~/.claude.json``, whether its checkout is an ``apache/comdev`` clone on
  ``main`` and at upstream ``main``.

It is a read, so it writes nothing: the comdev comparison asks upstream with
``git ls-remote`` instead of fetching into the operator's checkout, and every
git call runs with hooks and the file-system monitor turned off and without the
caller's ``GIT_*`` variables.
Refreshing a checkout stays with ``comdev-mcp-check --refresh``, run by the user.
It takes no option or parameter, so it cannot be aimed at another file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

from .git_ops import clean_env

#: The shell rc files `setup-isolated-setup-verify` check 4 reads.
RC_FILES = (".bashrc", ".zshrc")
#: The same source-line and alias rules as `setup_preflight.isolated_verify`: a `source` or `.`
#: at the start of a line or after `&&`, `||`, `;` or `then` (the documented `[ -f … ] && . …`).
SOURCE_RE = re.compile(
    r"""(?:^|&&|\|\||;|\bthen\b)\s*(?:source|\.)\s+["']?([^"'\s;]*(?:agent|claude)-iso\.sh)""", re.MULTILINE
)
ALIAS_RE = re.compile(r"""^\s*alias\s+claude=["']?claude-iso\b""", re.MULTILINE)
UV_CONFIG = Path(".config/uv/uv.toml")
AGENT_ISO = Path(".config/apache-magpie/agent-iso.sh")
#: Where the `magpie-security-tools` plugin's session hook links its agent-isolation scripts.
AGENT_ISO_SOURCE = Path(".claude/magpie/security-tools/agent-isolation/agent-iso.sh")
CLAUDE_JSON = Path(".claude.json")
#: The registered comdev server names (their directories differ: `mcp/ponymail-mcp`, …).
COMDEV_SERVERS = ("ponymail", "apache-projects")
COMDEV_URL = "https://github.com/apache/comdev.git"
#: Every spelling of the one origin accepted, as `comdev-mcp-check` accepts it.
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
#: Nothing configured in the checkout may run: no hook, no file-system monitor.
SAFE_GIT = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=")
#: A larger file is not one of these; reading it would only cost time.
MAX_BYTES = 4 * 1024 * 1024
#: A value longer than this is reported as too long rather than echoed.
MAX_VALUE = 1024
FULL_SHA = re.compile(r"[0-9a-f]{40}")
GIT_TIMEOUT = 30


def _read(path: Path) -> tuple[str, bytes | None]:
    """`(state, bytes)`: ``read``, ``absent``, ``unreadable`` or ``too-large``.

    Opened non-blocking and checked with `fstat`, so a FIFO at the path
    (directly or through a symlink) cannot block the probe.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return "absent", None
    except OSError:
        return ("absent" if not os.path.lexists(path) else "unreadable"), None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return "unreadable", None
        if info.st_size > MAX_BYTES:
            return "too-large", None
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return "read", handle.read(MAX_BYTES + 1)
    except OSError:
        return "unreadable", None
    finally:
        os.close(fd)


def _value(text: str) -> str | None:
    return text if len(text) <= MAX_VALUE and text.isprintable() else None


def rc_files(home: Path) -> dict[str, dict[str, object]]:
    """Per rc file: its state, the agent-iso paths it sources, and the claude-iso alias."""
    report: dict[str, dict[str, object]] = {}
    for name in RC_FILES:
        state, raw = _read(home / name)
        entry: dict[str, object] = {"state": state}
        if raw is not None:
            text = raw.decode("utf-8", errors="replace")
            entry["sources"] = [v for m in SOURCE_RE.finditer(text) if (v := _value(m.group(1)))]
            entry["alias_claude_iso"] = ALIAS_RE.search(text) is not None
        report[name] = entry
    return report


def uv_config(home: Path) -> dict[str, object]:
    """The ``cache-dir`` of ``~/.config/uv/uv.toml``; ``invalid`` when it is not TOML."""
    state, raw = _read(home / UV_CONFIG)
    if raw is None:
        return {"state": state, "cache_dir": None}
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, tomllib.TOMLDecodeError:
        return {"state": "invalid", "cache_dir": None}
    cache = data.get("cache-dir")
    return {"state": "read", "cache_dir": _value(cache) if isinstance(cache, str) else None}


def _digest(path: Path) -> tuple[str, str | None]:
    state, raw = _read(path)
    return state, (hashlib.sha256(raw).hexdigest() if raw is not None else None)


def agent_iso(home: Path) -> dict[str, object]:
    """``same`` / ``differs`` / ``absent`` / ``no-source`` / ``unreadable`` against the plugin's copy."""
    copy_state, copy_sha = _digest(home / AGENT_ISO)
    _, source_sha = _digest(home / AGENT_ISO_SOURCE)
    if copy_state == "absent":
        state = "absent"
    elif copy_sha is None:
        state = "unreadable"
    elif source_sha is None:
        state = "no-source"
    else:
        state = "same" if copy_sha == source_sha else "differs"
    return {"state": state, "copy_sha256": copy_sha, "source_sha256": source_sha}


def comdev_registrations(home: Path) -> tuple[str, list[tuple[str, str]]]:
    """`(state, [(server, index.js)])` from ``~/.claude.json``, as `comdev-mcp-check` reads it.

    Only user-scope and per-project registrations there, and only an absolute
    ``…/index.js`` path in a server's ``args``: never a ``.mcp.json``, which a
    cloned repository or a sandboxed agent can write.
    """
    state, raw = _read(home / CLAUDE_JSON)
    if raw is None:
        return state, []
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, ValueError:
        return "invalid", []
    if not isinstance(data, dict):
        return "invalid", []
    tables = [data.get("mcpServers")]
    projects = data.get("projects")
    if isinstance(projects, dict):
        tables += [p.get("mcpServers") for p in projects.values() if isinstance(p, dict)]
    found: set[tuple[str, str]] = set()
    for table in tables:
        if not isinstance(table, dict):
            continue
        for name in COMDEV_SERVERS:
            entry = table.get(name)
            args = entry.get("args") if isinstance(entry, dict) else None
            if not isinstance(args, list):
                continue
            index_js = next(
                (
                    a
                    for a in args
                    if isinstance(a, str) and a.startswith("/") and a.endswith("/index.js") and _value(a)
                ),
                None,
            )
            if index_js:
                found.add((name, index_js))
    return "read", sorted(found)


def _git(args: list[str], cwd: str | None = None) -> str | None:
    """Stripped stdout of one git call with nothing configured allowed to run, or None."""
    try:
        done = subprocess.run(
            ["git", *SAFE_GIT, *args],
            cwd=cwd,
            env=clean_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def upstream_main() -> str | None:
    """The commit ``apache/comdev`` ``main`` is at, asked of the fixed URL, from no checkout."""
    out = _git(["ls-remote", COMDEV_URL, "refs/heads/main"], cwd="/")
    sha = out.split()[0] if out else None
    return sha if sha and FULL_SHA.fullmatch(sha) else None


def comdev_checkout(server: str, index_js: str, upstream: str | None) -> dict[str, object]:
    """One server's checkout: ``current``, ``differs``, or why it was not compared."""
    server_dir = os.path.dirname(index_js)
    entry: dict[str, object] = {"server": server, "server_dir": server_dir}
    root = _git(["-C", server_dir, "rev-parse", "--show-toplevel"])
    if not root:
        return {**entry, "state": "not-a-checkout"}
    entry["root"] = root
    origin = _git(["-C", root, "remote", "get-url", "--all", "origin"]) or ""
    if origin not in COMDEV_ORIGINS:
        return {**entry, "state": "foreign-origin"}
    branch = _git(["-C", root, "rev-parse", "--abbrev-ref", "HEAD"])
    if branch != "main":
        return {**entry, "state": "not-on-main", "branch": _value(branch or "")}
    head = _git(["-C", root, "rev-parse", "HEAD"])
    if not head or not FULL_SHA.fullmatch(head) or upstream is None:
        return {**entry, "state": "unknown", "head": head}
    entry.update(head=head, upstream=upstream)
    if head == upstream:
        return {**entry, "state": "current"}
    return {
        **entry,
        "state": "differs",
        "compare": f"https://github.com/apache/comdev/compare/{head}...{upstream}",
    }


def comdev_mcp(home: Path) -> dict[str, object]:
    state, regs = comdev_registrations(home)
    if not regs:
        return {"state": state, "upstream_main": None, "servers": []}
    upstream = upstream_main()
    return {
        "state": state,
        "upstream_main": upstream,
        "servers": [comdev_checkout(server, index_js, upstream) for server, index_js in regs],
    }


def probe(home: Path | None = None) -> dict[str, object]:
    """Every probe, as the one JSON object `vetted-op-read host-probes` prints."""
    root = home or Path(os.path.expanduser("~"))
    return {
        "rc": rc_files(root),
        "uv_config": uv_config(root),
        "agent_iso": agent_iso(root),
        "comdev_mcp": comdev_mcp(root),
    }
