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
"""Attach an adapter-issued assertion only to its original HTTPS request."""

import re
import time
from urllib.parse import urlsplit
from urllib.request import Request

from .agent_identity import IdentityError, bind


def attach(request: Request, operation: str) -> None:
    # Never derive the audience from userinfo, a Host override or a proxy.
    try:
        url = urlsplit(request.full_url)
        host = url.hostname
        port = url.port
    except ValueError:
        raise IdentityError from None
    if (
        url.scheme != "https"
        or not host
        or not re.fullmatch(r"[a-z0-9.-]+", host)
        or port == 0
        or url.netloc.lower() != (host if port is None else f"{host}:{port}")
        or request.host.lower() != url.netloc.lower()
        or request.has_header("Host")
    ):
        raise IdentityError
    audience = f"https://{host}:{port or 443}"
    reply = bind("dispatch", operation, audience)
    if not reply or "credential" not in reply:
        return
    credential = reply["credential"]
    if not isinstance(credential, dict):
        raise IdentityError
    expires = credential.get("expires_at")
    token = credential.get("token")
    now = time.time()
    if (
        credential.get("audience") != audience
        or credential.get("operation") != operation
        or not isinstance(expires, int)
        or not now < expires <= now + 300
        or not isinstance(token, str)
        or not re.fullmatch(r"[a-zA-Z0-9._~-]{1,4096}", token)
        or request.has_header("X-magpie-identity")
    ):
        raise IdentityError
    # urllib drops unredirected headers when it builds a redirected request.
    # Preserve any existing application authentication.
    request.add_unredirected_header("X-Magpie-Identity", token)
