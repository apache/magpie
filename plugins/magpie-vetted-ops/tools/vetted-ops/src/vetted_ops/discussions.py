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

"""Run the public Discussions adapter shipped beside the installed dispatcher."""

import os
import shutil
from pathlib import Path

from .home import account_home

TOOL_SUBDIR = "mail-archive-github-discussions"
SCRIPT = "magpie-github-discussions"
OPERATIONS = frozenset(
    {
        "search-thread-url",
        "fetch-thread-by-url",
        "list-recent-threads",
        "resolve-advisory-announcement-url",
        "publication-signal-url",
    }
)
STABLE_LINK = account_home() / ".claude" / "magpie" / "vetted-ops"


def tool_dir() -> Path:
    """Use the shipped sibling, including when vetted-ops itself runs from a wheel."""
    here = Path(__file__).resolve()
    if here.parents[1].name == "src" and (here.parents[2] / "pyproject.toml").is_file():
        return here.parents[3] / TOOL_SUBDIR
    return STABLE_LINK.resolve().parent / TOOL_SUBDIR


def executable(name: str) -> str:
    """Resolve uv/gh from the harness's PATH, before scrubbing the child's environment."""
    found = shutil.which(name)
    if found is None:
        raise FileNotFoundError(f"{name} is not on PATH; the Discussions operations require it")
    return str(Path(found).resolve())


def argv(channel: str, operation: str, *args: str) -> list[str]:
    if operation not in OPERATIONS:
        raise ValueError("Not a vetted Discussions operation")
    return [
        executable("uv"),
        "run",
        "--quiet",
        "--directory",
        str(tool_dir()),
        SCRIPT,
        "--list",
        channel,
        operation,
        *args,
    ]


def is_argv(command: list[str]) -> bool:
    return (
        len(command) >= 9
        and command[:6] == [executable("uv"), "run", "--quiet", "--directory", str(tool_dir()), SCRIPT]
        and command[6] == "--list"
        and command[8] in OPERATIONS
    )


def child_env() -> dict[str, str]:
    """Keep GitHub auth, but no caller-selected Python, uv project or gh config file.

    As with the CVE-tool backend, the bare installed dispatcher prefix supplies
    the harness's PATH. HOME comes from the account database, not the caller.
    """
    passed = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "GH_TOKEN", "GITHUB_TOKEN", "UV_CACHE_DIR")
    env = {key: os.environ[key] for key in passed if key in os.environ}
    env["HOME"] = str(account_home())
    env["PATH"] = os.pathsep.join(
        dict.fromkeys(
            [
                str(Path(executable("uv")).parent),
                str(Path(executable("gh")).parent),
                "/usr/bin",
                "/bin",
            ]
        )
    )
    return env
