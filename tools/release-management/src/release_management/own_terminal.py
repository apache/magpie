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
"""The framework tools a rendered command block starts, for the user's own terminal.

Such a command runs outside the sandbox, so it starts the installed plugin's
copy, which a sandboxed command cannot write, never the working copy the
skills run inside the sandbox (`<framework>`).  Its packages come from a cache
of the tool's own, which a sandboxed command cannot write either, unlike uv's
default `~/.cache/uv`.
"""

from pathlib import Path

from release_management.shell import dq

INSTALLED = "~/.claude/magpie/security-tools"
_WRITABLE = frozenset({".apache-magpie", ".cache"})


def tool_command(tool: str, script: str, checkout: str | None = None) -> str:
    """`script` of `tools/<tool>`, from the installed plugin or from the user's own `checkout`."""
    cache = f'UV_CACHE_DIR="$HOME/.local/share/apache-magpie/{tool.rsplit("/", 1)[-1]}/uv-cache"'
    if checkout is None:
        return f"{cache} uvx --from {INSTALLED}/{tool} {script}"
    return f"{cache} uv run --project {dq(f'{checkout.rstrip("/")}/tools/{tool}')} {script}"


def is_working_copy(checkout: str) -> bool:
    """Whether `checkout` is, or leads into, a copy that sandboxed commands can write.

    The unfilled placeholder counts: it stands for that copy.
    """
    if "<framework>" in checkout:
        return True
    path = Path(checkout).expanduser()
    return bool(_WRITABLE & {*path.parts, *path.resolve().parts})
