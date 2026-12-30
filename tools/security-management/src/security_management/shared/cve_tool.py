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
"""The CVE-record commands the renderers print, through the CVE-tool interface.

The skills never name a CVE tool's own commands: they run `cve-tool
<operation>` (tools/cve-tool), which resolves `cve_authority.tool` and runs
that tool's adapter. Arguments after the operation are the adapter's own;
`command` shell-quotes each one, so callers pass raw values.

The default command runs `cve-tool` from `STABLE`, the fixed link the
magpie-security-tools SessionStart hook keeps on the plugin's tools/: the one
spelling the secure setup lets out of the sandbox (with a prompt on every
call), since `cve-tool` needs the CVE tool's session the sandbox denies.
"""

import os
import shlex
from collections.abc import Mapping
from typing import Any

from security_management.shared.selectors import CVE
from security_management.shell import w

STABLE = "~/.claude/magpie/security-tools/cve-tool"
#: The launcher that runs it on a uv cache sandboxed commands cannot write.
LAUNCHER = f"{STABLE}/launcher/cve-tool"
#: Where a framework checkout or snapshot install keeps the tool, run sandboxed.
PROJECT = "<framework>/tools/cve-tool"
#: The vetted-ops link, spelled as the sandbox exclusion matches it.
VETTED_OPS = "~/.claude/magpie/vetted-ops"
#: The launcher that runs the vetted-ops dispatchers on the protected uv cache.
VETTED_OPS_LAUNCHER = f"{VETTED_OPS}/launcher/vetted-op"


def stable_installed() -> bool:
    """Whether the plugin's link exists here; snapshot installs have no plugin."""
    return os.path.isdir(os.path.expanduser(STABLE))


def command(data: Mapping[str, Any], operation: str, *args: object) -> str:
    """`<LAUNCHER> <operation> <args>`.

    `data["cve_tool_project"]` names another checkout instead, run as
    `uv run --project <path> cve-tool …`; without the plugin's link (a
    framework checkout or snapshot install) that is `<framework>/tools/cve-tool`.
    That form stays inside the sandbox.

    Each argument is shell-quoted here, so pass raw values and never quote them first:
    quoting twice breaks a value. `shlex.quote`, not `w`, because an argument can come
    from the tracker (an allocation title), and `w` leaves a `<placeholder>`-shaped value bare.
    """
    quoted = (shlex.quote(str(arg)) for arg in args)
    project = data.get("cve_tool_project") or (None if stable_installed() else PROJECT)
    if project:
        return " ".join(("uv run --project", w(str(project)), "cve-tool", operation, *quoted))
    # The literal `~`, unquoted: the sandbox exclusion and the `ask` rule match this spelling.
    return " ".join((LAUNCHER, operation, *quoted))


def vetted_command(caller: str, operation: str, *args: object) -> str:
    """`<VETTED_OPS_LAUNCHER> vetted-op --caller <caller> <operation> <args>`.

    The vetted operations (tools/vetted-ops, "The Vulnogram CVE-tool operations")
    run the shipped Vulnogram client outside the sandbox with a fixed argv: no
    override flag, no other session file. Arguments are shell-quoted here, like
    `command`; a value the operation reads from a file (an allocation title, a
    record) is passed as that file's workspace path, never inline.
    """
    quoted = (shlex.quote(str(arg)) for arg in args)
    return " ".join((VETTED_OPS_LAUNCHER, "vetted-op --caller", shlex.quote(caller), operation, *quoted))


def record_url(template: str, cve_id: str) -> str:
    if not CVE.match(cve_id):
        raise ValueError(f"{cve_id!r} is not a CVE ID")
    for token in ("<CVE-ID>", "{cve_id}", "<CVE-YYYY-NNNNN>", "{CVE-ID}"):
        if token in template:
            return template.replace(token, cve_id)
    raise ValueError(f"record_url_template {template!r} has no <CVE-ID> placeholder")
