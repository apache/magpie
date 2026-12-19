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
"""Step 6: how the confirmed proposals are posted.

The user confirmed every proposal once, in Step 5. When the approved
vetted-ops policy batches private-tracker writes (`approval` is `batch` or
`none`) and two or more proposals are confirmed, they are posted as one
checked manifest of `issue-comment` entries under one prompt; otherwise each
is its own `issue-comment` call, as before.

`plan` returns either `mode: single` with one command per proposal, or
`mode: batch` with the manifest, its path in the workspace, the
`batch-check` command and the run command (its `--expect` digest is the one
`batch-check` prints). The comment files are the ones `render-proposal`
named; this writes none of them.
"""

from collections.abc import Mapping
from typing import Any

from security_management.issue_triage.proposal import comment_target
from security_management.shell import w

CALLER = "security-issue-triage"
APPROVALS = ("each", "batch", "none")
MAX_ENTRIES = 200
TRACKER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"


def plan(data: Mapping[str, Any]) -> dict[str, Any]:
    approval = str(data.get("approval") or "each").strip().lower()
    if approval not in APPROVALS:
        return {"ok": False, "refused": f"approval {approval!r} is not one of {', '.join(APPROVALS)}"}
    workspace = str(data.get("workspace") or "").rstrip("/")
    if not workspace:
        return {"ok": False, "refused": "workspace is empty: pass the policy's vetted-ops workspace"}
    raw = data.get("numbers")
    if raw is not None and not isinstance(raw, list):
        return {"ok": False, "refused": "numbers must be a list of the confirmed trackers' issue numbers"}
    numbers: list[int] = []
    for value in raw or []:
        # A bool, a float or a non-positive number is not an issue number: never coerce one into another tracker.
        if isinstance(value, bool) or not isinstance(value, int | str):
            return {"ok": False, "refused": f"{value!r} is not an issue number"}
        text = str(value).strip().lstrip("#")
        if not text.isdigit() or int(text) < 1:
            return {"ok": False, "refused": f"{value!r} is not an issue number"}
        numbers.append(int(text))
    if not numbers:
        return {"ok": False, "refused": "numbers is empty: nothing was confirmed"}
    if len(set(numbers)) != len(numbers):
        return {"ok": False, "refused": "a tracker is listed twice: post one proposal per tracker"}
    targets = [(n, *comment_target({"workspace": workspace}, n)) for n in numbers]
    if approval == "each" or len(numbers) == 1:
        return {
            "ok": True,
            "mode": "single",
            "commands": [{"number": n, "file": path, "command": command} for n, path, command in targets],
        }
    if len(numbers) > MAX_ENTRIES:
        return {
            "ok": False,
            "refused": f"{len(numbers)} proposals exceed one batch of {MAX_ENTRIES}: split them",
        }
    manifest_path = f"{workspace}/batch-triage-post.json"
    entry = "vetted-op-tracker-batch-unprompted" if approval == "none" else "vetted-op-tracker-batch"
    return {
        "ok": True,
        "mode": "batch",
        "manifest_path": manifest_path,
        "manifest": {
            "version": 1,
            "ops": [{"op": "issue-comment", "params": [str(n), path]} for n, path, _ in targets],
        },
        "check": f"{READ} --caller {CALLER} batch-check {w(manifest_path)}",
        "run": f"{TRACKER} {entry} --caller {CALLER} --expect <digest> {w(manifest_path)}",
    }
