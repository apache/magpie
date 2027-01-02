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

from typing import Any

_REVIEW_KINDS = {
    "approved this merge request": "approval",
    "requested changes": "change-request",
}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def normalize_mr_discussions(discussions: object) -> dict[str, Any]:
    """Map one MR's GitLab discussion array to the change-request discussion."""
    if not isinstance(discussions, list):
        raise ValueError("Expected a JSON array of GitLab discussions")

    comments = []
    participants: set[str] = set()
    unresolved: set[str | int] = set()
    for index, thread in enumerate(discussions):
        if not isinstance(thread, dict) or not isinstance(thread.get("notes"), list):
            raise ValueError(f"Expected a notes array in discussion {index}")

        # A GitLab discussion ID is a string. Keep anonymous threads distinct by position.
        thread_id = _text(thread.get("id")) or index
        for note in thread["notes"]:
            if not isinstance(note, dict):
                raise ValueError(f"Expected a note object in discussion {index}")
            body = _text(note.get("body"))
            kind = "comment"
            if note.get("system"):
                kind = _REVIEW_KINDS.get(body or "")
                if kind is None:
                    continue

            author = note.get("author")
            username = _text(author.get("username")) if isinstance(author, dict) else None
            if username:
                participants.add(username)
            comments.append(
                {
                    "author": username or None,
                    "date": _text(note.get("created_at")),
                    "body": body,
                    "kind": kind,
                }
            )

            # GitLab can mark a standalone note resolvable before it becomes a thread.
            if (
                kind == "comment"
                and not thread.get("individual_note")
                and note.get("resolvable") is True
                and note.get("resolved") is False
            ):
                unresolved.add(thread_id)

    return {"comments": comments, "participants": sorted(participants), "unresolved_count": len(unresolved)}
