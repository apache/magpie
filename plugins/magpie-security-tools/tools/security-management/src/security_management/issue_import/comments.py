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
"""Step 7, non-import path: how the run's tracker comments are posted.

The rejections-ledger records (item 4) and the cross-thread follow-up
comments on existing trackers (item 2) were confirmed with the rest of the
import. When the approved vetted-ops policy batches private-tracker writes
(`approval` is `batch` or `none`) and there are two or more of them, they are
posted as one checked manifest of `issue-comment` entries under one prompt;
otherwise each is its own `issue-comment` call, as before.

Each comment is `{number, file}`: the tracker it goes on (the ledger issue
for a record) and its body file in the workspace, already written. Two
comments may go on the same tracker (several records on the ledger), but no
body file is used twice: the operation consumes each one it posts.
"""

import posixpath
import re
from collections.abc import Mapping
from typing import Any

from security_management.shell import w

CALLER = "security-issue-import"
APPROVALS = ("each", "batch", "none")
MAX_ENTRIES = 200
SINGLE = (
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op "
    "--caller security-issue-import issue-comment"
)
TRACKER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"
# A Jira or local-files tracker ID (`SEC-0012`); a GitHub issue is a positive number.
_BACKEND_ID = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*-\d+$")


def _tracker_id(value: Any) -> int | str | None:
    """A positive issue number, or a backend tracker ID; None for anything else (bools, floats, 0)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if text.isdigit() and int(text) > 0:
            return int(text)
        if _BACKEND_ID.match(text):
            return text
    return None


def plan(data: Mapping[str, Any]) -> dict[str, Any]:
    approval = str(data.get("approval") or "each").strip().lower()
    if approval not in APPROVALS:
        return {"ok": False, "refused": f"approval {approval!r} is not one of {', '.join(APPROVALS)}"}
    workspace = str(data.get("workspace") or "").strip()
    if not workspace.startswith("/"):
        return {
            "ok": False,
            "refused": "workspace is empty or relative: pass the policy's vetted-ops workspace",
        }
    workspace = posixpath.normpath(workspace)
    items = data.get("comments")
    if items is not None and not isinstance(items, list):
        return {"ok": False, "refused": "comments must be a list of {number, file}"}
    comments: list[tuple[int | str, str]] = []
    for item in items or []:
        if not isinstance(item, Mapping):
            return {"ok": False, "refused": "each comment is {number, file}"}
        number = _tracker_id(item.get("number"))
        if number is None:
            return {"ok": False, "refused": "each comment needs the issue number (or tracker ID) it goes on"}
        raw = str(item.get("file") or "")
        path = posixpath.normpath(raw)
        if "\n" in raw or not path.startswith(workspace + "/") or posixpath.dirname(path) != workspace:
            return {"ok": False, "refused": f"{raw!r} is not a body file in the workspace {workspace}"}
        comments.append((number, path))
    if not comments:
        return {"ok": False, "refused": "comments is empty: nothing to post"}
    files = [path for _, path in comments]
    if len(set(files)) != len(files):
        return {"ok": False, "refused": "a body file is listed twice: each comment has its own file"}
    if approval == "each" or len(comments) == 1:
        return {
            "ok": True,
            "mode": "single",
            "commands": [{"number": n, "file": p, "command": f"{SINGLE} {n} {w(p)}"} for n, p in comments],
        }
    if len(comments) > MAX_ENTRIES:
        return {
            "ok": False,
            "refused": f"{len(comments)} comments exceed one batch of {MAX_ENTRIES}: split them",
        }
    manifest_path = f"{workspace}/batch-import-comments.json"
    entry = "vetted-op-tracker-batch-unprompted" if approval == "none" else "vetted-op-tracker-batch"
    return {
        "ok": True,
        "mode": "batch",
        "manifest_path": manifest_path,
        "manifest": {
            "version": 1,
            "ops": [{"op": "issue-comment", "params": [str(n), p]} for n, p in comments],
        },
        "check": f"{READ} --caller {CALLER} batch-check {w(manifest_path)}",
        "run": f"{TRACKER} {entry} --caller {CALLER} --expect <digest> {w(manifest_path)}",
    }
