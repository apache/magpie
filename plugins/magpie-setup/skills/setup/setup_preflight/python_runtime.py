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
"""Whether the installed `magpie-python` launcher is the one this Magpie ships.

Every tool, skill step and hook starts Python through `magpie-python`
(`plugins/magpie-setup/bin/magpie-python`), installed once to `~/.local/bin`
from a terminal, outside the sandbox that may not write there. When it is
missing the pre-flight command itself cannot start, and the pre-flight block's
rules send the user to `/magpie-setup:upgrade`. When it is there but older than
the one this Magpie ships, it still runs, so this check reports it.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable

from .core import Finding

#: The Python every launcher runs (the workspace's `.python-version`).
REQUIRED_PYTHON = "3.14"
#: `MAGPIE_PYTHON_LAUNCHER_VERSION` in the launcher this package ships with.
#: A test keeps the two in step; bump both when the launcher changes.
LAUNCHER_VERSION = "4"

Runner = Callable[..., subprocess.CompletedProcess[str]]


def findings(
    which: Callable[[str], str | None] = shutil.which, run: Runner = subprocess.run
) -> list[Finding]:
    """A `launcher-outdated` finding when `magpie-python` reports another version."""
    launcher = which("magpie-python")
    if launcher is None:
        return []  # pre-flight was started some other way; nothing to compare
    try:
        done = run([launcher, "--launcher-version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    installed = done.stdout.strip() if done.returncode == 0 else ""
    if installed == LAUNCHER_VERSION:
        return []
    return [
        Finding(
            "machine",
            "launcher-outdated",
            "launcher-outdated",
            {"installed": installed or "unknown", "expected": LAUNCHER_VERSION, "path": launcher},
        )
    ]
