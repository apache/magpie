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
"""Host-side client for contract:agent-identity. See tools/agent-identity.

Stdlib only. The independently installed egress gateway carries an exact
copy, checked by its tests. Neither the project nor a request selects the
adapter, a credential file, an executable, or a human principal.
"""

import json
import os
import re
import socket
import stat
import sys
from pathlib import Path
from typing import Any

INSTANCE = "MAGPIE_AGENT_INSTANCE"
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:@-]{0,127}")
_MAX_REPLY = 8192


class IdentityError(Exception):
    """Report only a fixed refusal, never adapter data."""


def _endpoint() -> Path:
    if sys.platform == "win32":
        raise IdentityError
    import pwd

    uid = os.getuid()
    directory = Path(pwd.getpwuid(uid).pw_dir) / ".config" / "apache-magpie" / "agent-identity"
    info = directory.lstat()
    endpoint = directory / "adapter.sock"
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise IdentityError
    peer = endpoint.lstat()
    if not stat.S_ISSOCK(peer.st_mode) or peer.st_uid != uid:
        raise IdentityError
    return endpoint


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise IdentityError
    return value


def _exchange(**request: object) -> dict[str, Any]:
    """One newline-delimited JSON exchange. A missing or broken adapter refuses the call."""
    try:
        path = _endpoint()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(path))
            client.sendall(json.dumps({"version": 1, **request}).encode() + b"\n")
            with client.makefile("rb") as stream:
                line = stream.readline(_MAX_REPLY + 1)
        if len(line) > _MAX_REPLY or not line.endswith(b"\n"):
            raise IdentityError
        reply = json.loads(line)
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise IdentityError
        _identifier(reply.get("principal_id"))
        _identifier(reply.get("instance_id"))
        return reply
    except OSError, ValueError, KeyError, RecursionError:
        raise IdentityError from None


def issue(kind: str) -> str:
    """The trusted launcher records a new instance with the organisation's adapter."""
    if kind not in ("session", "subagent", "worktree"):
        raise IdentityError
    parent = None if kind == "session" else _identifier(os.environ.get(INSTANCE))
    reply = _exchange(event=kind, parent_id=parent)
    if (
        reply.get("parent_id") != parent
        or reply["instance_id"] == parent
        or "credential" in reply
        or "relay" in reply
    ):
        raise IdentityError
    return reply["instance_id"]


def bind(event: str, operation: str, audience: str | None = None) -> dict[str, Any] | None:
    """Associate a validated call with the current instance. No adapter by default."""
    if INSTANCE not in os.environ:
        return None
    instance = _identifier(os.environ[INSTANCE])
    reply = _exchange(event=event, instance_id=instance, operation=operation, audience=audience)
    if reply["instance_id"] != instance:
        raise IdentityError
    if "relay" in reply and event != "egress":
        raise IdentityError
    if "credential" in reply and (event != "dispatch" or not audience):
        raise IdentityError
    return reply
