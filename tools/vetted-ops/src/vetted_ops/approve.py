#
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
"""``vetted-op-approve``: approve the policy of the checkout you are in, in your own terminal.

It discovers the policy exactly as the write entry points do, validates it,
shows it (or its diff against the copy approved now), asks, and on ``y`` writes
the checkout's own approved copy (`config.approved_copy_name`) in one atomic
replace. The main checkout is authoritative: run from a linked worktree, it
approves the main checkout's policy, never the worktree's, so a branch that
changes the policy cannot replace the approval the main checkout and its other
worktrees rely on. A worktree acts while its policy matches that approval.

The approval is the user's act, so this refuses without an interactive
terminal and has no flag that skips the question: an agent's shell has no
terminal, and the sandbox denies writes to the approved directory anyway. No
``excludedCommands`` entry may name it.
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys
import tempfile
from pathlib import Path

from . import config
from .policy_source import ConfigError, Source, TamperedPath, read_regular_file

EXIT_APPROVED = 0
EXIT_DECLINED = 1
EXIT_REFUSED = 2


def _show(policy: Path, data: bytes, current: bytes | None, target: Path) -> None:
    text = data.decode("utf-8", errors="replace").splitlines(keepends=True)
    if current is None:
        print(f"No approved copy for this checkout yet ({target}). The policy, in full:\n")
        sys.stdout.writelines(text)
    else:
        print(f"Changes since the approved copy ({target}):\n")
        old = current.decode("utf-8", errors="replace").splitlines(keepends=True)
        sys.stdout.writelines(difflib.unified_diff(old, text, fromfile="approved", tofile=str(policy)))
    print()


def _write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".approve-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="vetted-op-approve",
        description=(
            "Approve the vetted-ops policy of the checkout you are in: shows it or its diff, "
            "asks, and writes the approved copy. From a worktree it approves the main checkout's policy. Run it yourself, in a terminal."
        ),
    ).parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(
            "vetted-op-approve: refused: approving a policy is your decision; run it yourself in an interactive terminal.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    here = Path.cwd().resolve()
    # The main checkout is authoritative: from a linked worktree, it is still the
    # main checkout's policy that is approved, never the worktree's own.
    base = config.checkout_root(here)
    try:
        found = config._discover_optional(base)
        if found is None:
            print(f"vetted-op-approve: no vetted-ops policy found in {base}.", file=sys.stderr)
            return EXIT_REFUSED
        policy, data = found
        # Validate the very bytes shown and written, so a broken policy is caught
        # here, not at the first write, and no second read can differ from them.
        config.load(source=Source(base=base, policy=policy, data=data))
        target = config.approved_dir() / config.approved_copy_name(base)
        current = read_regular_file(target)
        local = config._discover_optional(here) if here != base else None
    except (ConfigError, TamperedPath, OSError) as exc:
        print(f"vetted-op-approve: refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED

    if here != base:
        print(f"This is a worktree of {base}; approving the main checkout's policy, which its worktrees use.")
        if local is not None and local[1] != data:
            print(
                f"This worktree's policy ({local[0]}) differs from it, so it stays refused here "
                "until the change is in the main checkout and approved from there."
            )
        print()
    print(f"Checkout: {base}\nPolicy:   {policy}\n")
    if current == data:
        print("Already approved: the approved copy matches this policy.")
        return EXIT_APPROVED
    _show(policy, data, current, target)
    try:
        answer = input("Approve this policy for the main checkout and its worktrees? [y/N] ")
    except EOFError, KeyboardInterrupt:
        print()
        answer = ""
    if answer.strip().lower() not in {"y", "yes"}:
        print("Not approved.")
        return EXIT_DECLINED
    try:
        _write(target, data)
    except OSError as exc:
        print(f"vetted-op-approve: could not write {target}: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"Approved: {target}")
    return EXIT_APPROVED
