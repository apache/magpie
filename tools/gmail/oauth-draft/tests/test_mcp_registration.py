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
"""Every page that registers the MCP server gives the same command."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
PAGES = (
    "tools/gmail/oauth-draft/README.md",
    "tools/gmail/oauth-draft/src/oauth_draft/mcp_server.py",
    "plugins/magpie-setup/skills/setup/install.md",
    "plugins/magpie-setup/skills/isolated-setup-update/gmail-mcp-drift.md",
)
CACHE = '--env UV_CACHE_DIR="$HOME/.local/share/apache-magpie/oauth-draft/uv-cache"'
SERVER = 'uvx --from "$HOME/.claude/magpie/security-tools/gmail/oauth-draft[mcp]" oauth-draft-mcp'


def registrations(text: str) -> list[str]:
    """Each `claude mcp add gmail-plaintext -s …` command, on one line."""
    joined = text.replace("\\\\\n", " ").replace("\\\n", " ")
    return [
        " ".join(line.split())
        for line in joined.splitlines()
        if line.strip().startswith("claude mcp add gmail-plaintext -s")
    ]


@pytest.mark.parametrize("page", PAGES)
def test_the_registration_sets_its_own_package_cache(page: str) -> None:
    commands = registrations((ROOT / page).read_text(encoding="utf-8"))
    assert commands, f"{page} no longer shows the registration"
    for command in commands:
        options, separator, server = command.partition(" -- ")
        assert separator and CACHE in options and server == SERVER, command
