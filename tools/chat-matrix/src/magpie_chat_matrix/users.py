# SPDX-License-Identifier: Apache-2.0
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

"""`resolve_user`: find a contributor's Matrix account among public-room members."""

import re
from collections.abc import Sequence
from typing import Any

from magpie_chat_matrix.client import MatrixConfig, MatrixError, get_json

_GITHUB_HANDLE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


def resolve_user(
    config: MatrixConfig, github_handle: str, channels: Sequence[dict[str, Any]]
) -> dict[str, Any] | None:
    """Return `{chat_user_id, confirmed_by, other_candidates}` or None.

    Only members of the given public rooms are considered.
    A Matrix profile has no field for a GitHub handle, so a match is only ever a similar name
    and `confirmed_by` is always None.
    """
    if not _GITHUB_HANDLE.fullmatch(github_handle):
        raise MatrixError(f"Not a GitHub handle: {github_handle!r}")
    wanted = github_handle.casefold()
    by_user_name: set[str] = set()
    by_display_name: set[str] = set()
    for channel in channels:
        members = get_json(config, ["rooms", channel["id"], "joined_members"]).get("joined")
        if not isinstance(members, dict):
            continue
        for user_id, profile in members.items():
            # A user ID is "@name:server"; the same name can exist on several servers.
            if user_id[1:].partition(":")[0].casefold() == wanted:
                by_user_name.add(user_id)
                continue
            display_name = profile.get("display_name") if isinstance(profile, dict) else None
            if isinstance(display_name, str) and display_name.casefold() == wanted:
                by_display_name.add(user_id)
    candidates = sorted(by_user_name) + sorted(by_display_name)
    if not candidates:
        return None
    return {"chat_user_id": candidates[0], "confirmed_by": None, "other_candidates": candidates[1:]}
