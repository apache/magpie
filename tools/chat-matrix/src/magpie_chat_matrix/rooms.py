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

"""`list_channels`: the public rooms the adapter's account has joined."""

from collections.abc import Sequence
from typing import Any

from magpie_chat_matrix.client import MatrixConfig, MatrixError, MatrixNotFoundError, get_json


def _state(config: MatrixConfig, room_id: str, event_type: str) -> dict[str, Any]:
    """Read one state event's content; a room that never set it gives an empty object."""
    try:
        return get_json(config, ["rooms", room_id, "state", event_type, ""])
    except MatrixNotFoundError:
        return {}


def _public_room(config: MatrixConfig, room_id: str) -> dict[str, Any] | None:
    """Describe a room, or return None when it is not a public, readable chat room."""
    # A room with no join rule is invite-only, so anything but an explicit "public" is private.
    if _state(config, room_id, "m.room.join_rules").get("join_rule") != "public":
        return None
    if _state(config, room_id, "m.room.create").get("type") == "m.space":
        return None
    # Messages of an encrypted room cannot be read without the room keys.
    if _state(config, room_id, "m.room.encryption"):
        return None
    alias = _state(config, room_id, "m.room.canonical_alias").get("alias")
    name = _state(config, room_id, "m.room.name").get("name")
    alias = alias if isinstance(alias, str) and alias else None
    name = name if isinstance(name, str) and name else None
    return {"id": room_id, "name": name or alias or room_id, "alias": alias}


def list_channels(config: MatrixConfig, only: Sequence[str] = ()) -> list[dict[str, Any]]:
    """Return `[{id, name, is_private}]` for joined public rooms, optionally only the named ones.

    `only` holds room IDs, aliases or names from `chat.channels`.
    A name that matches no joined public room is an error, not a silent skip.
    """
    joined = get_json(config, ["joined_rooms"]).get("joined_rooms")
    if not isinstance(joined, list):
        raise MatrixError("The homeserver's joined_rooms answer has no room list")
    rooms = []
    for room_id in sorted(room for room in joined if isinstance(room, str)):
        room = _public_room(config, room_id)
        if room is not None:
            rooms.append(room)
    if only:
        wanted = set(only)
        matched = {
            key for room in rooms for key in (room["id"], room["alias"], room["name"]) if key in wanted
        }
        missing = sorted(wanted - matched)
        if missing:
            raise MatrixError("Not a public room the account has joined: " + ", ".join(missing))
        rooms = [room for room in rooms if wanted & {room["id"], room["alias"], room["name"]}]
    return [{"id": room["id"], "name": room["name"], "is_private": False} for room in rooms]
