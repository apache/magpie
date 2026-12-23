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

"""Check where a pinned snapshot comes from, before `setup` fetches or reuses it.

    python3 -m setup_preflight.snapshot_source [--project-root .]

`install` and `update` fetch what a committed `.apache-magpie.lock` names, and
the fetched skills become the agent's instructions.  The lock is a file in
whatever repository was opened, so anything but `apache/magpie` itself is put
to the user first (`locks.md`), and a snapshot the repository carries is never
used as the fetched one.

Prints `{"ok": bool, "method", "url", "ref", "findings": [{"code", "message"}]}`
and exits 0 when there is nothing to settle, 3 when there is, 2 when the lock
is missing or cannot be read.  Nothing is written or fetched.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from .layers import LOCK_NAME
from .lockfile import Lock, MalformedLock, load

SNAPSHOT_DIR = ".apache-magpie"
GIT_METHODS = frozenset({"git-tag", "git-branch"})
SNAPSHOT_METHODS = GIT_METHODS | {"svn-zip"}
#: The `apache/magpie` repository, in the spellings `git clone` takes. ASCII, or
#: ignoring case would also take another host's `\u0131` for the `i`.
OFFICIAL_REPOSITORY = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)apache/magpie(?:\.git)?/?",
    re.IGNORECASE | re.ASCII,
)
#: Magpie's release area: the current releases and the archive of older ones.
OFFICIAL_RELEASES = re.compile(
    r"https://(?:dist\.apache\.org/repos/dist/release|downloads\.apache\.org|archive\.apache\.org/dist)"
    r"/magpie(?:/[A-Za-z0-9][A-Za-z0-9._+-]*)*/?"
)
#: A branch, a tag or a version; never something a command reads as an option.
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]*")


def official(method: str | None, url: str | None) -> bool:
    """Whether `url` is where `apache/magpie` publishes snapshots for `method`."""
    pattern = OFFICIAL_RELEASES if method == "svn-zip" else OFFICIAL_REPOSITORY
    return url is not None and pattern.fullmatch(url) is not None


def _in_git(root: Path) -> bool:
    return any((parent / ".git").exists() for parent in (root, *root.parents))


def _tracked(root: Path) -> bool | None:
    """Whether the git repository tracks the snapshot directory or anything in it.

    `None` when git cannot say.
    """
    # `ls-files` reads the index, which would start an fsmonitor the project's own config names.
    git = ["git", "-C", str(root), "-c", "core.fsmonitor=false"]
    # Any case: `.Apache-Magpie` is the same directory on a case-insensitive disk.
    try:
        done = subprocess.run(
            [*git, "ls-files", "-z", "--", f":(icase){SNAPSHOT_DIR}"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return None
    return bool(done.stdout) if done.returncode == 0 else None


def findings(root: Path, lock: Lock) -> list[dict[str, str]]:
    """What to settle with the user before the fetch, or before reusing a snapshot."""
    if lock.method not in SNAPSHOT_METHODS:
        return []
    found = []
    if not official(lock.method, lock.url):
        found.append(
            {
                "code": "other-source",
                "message": f"the lock fetches Magpie from {lock.url!r}, which is not the apache/magpie "
                "repository or its release area",
            }
        )
    if lock.ref is None or REF.fullmatch(lock.ref) is None:
        found.append({"code": "bad-ref", "message": f"{lock.ref!r} is not a branch, tag or version"})
    snapshot = root / SNAPSHOT_DIR
    in_git = _in_git(root)
    tracked = _tracked(root) if in_git else False
    if snapshot.is_symlink() or tracked:
        found.append(
            {
                "code": "committed-snapshot",
                "message": f"the repository itself carries {SNAPSHOT_DIR}, or it is a symlink; setup did "
                "not fetch it",
            }
        )
    elif tracked is None:
        found.append(
            {"code": "unknown-snapshot", "message": f"git cannot say whether it tracks {SNAPSHOT_DIR}"}
        )
    elif snapshot.exists() and (lock.method == "svn-zip" or not in_git):
        reason = (
            "an unpacked zip cannot be compared with the lock's sha512"
            if lock.method == "svn-zip"
            else "outside a git repository nothing says whether setup fetched it"
        )
        found.append(
            {"code": "unchecked-snapshot", "message": f"{SNAPSHOT_DIR} is already there, and {reason}"}
        )
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="setup-snapshot-source", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--project-root", default=".", type=Path)
    root = parser.parse_args(argv).project_root.resolve()
    try:
        lock = load(root / LOCK_NAME)
    except (MalformedLock, OSError, UnicodeDecodeError) as exc:
        print(f"setup-snapshot-source: {exc}", file=sys.stderr)
        return 2
    if lock is None:
        print(f"setup-snapshot-source: no {LOCK_NAME} in {root}", file=sys.stderr)
        return 2
    found = findings(root, lock)
    report = {"ok": not found, "method": lock.method, "url": lock.url, "ref": lock.ref, "findings": found}
    print(json.dumps(report, indent=2))
    return 3 if found else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
