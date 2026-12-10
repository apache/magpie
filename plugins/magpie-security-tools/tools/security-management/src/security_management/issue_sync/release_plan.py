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
"""Step 2b: the release-plan block with one more tracker (`release-plan-add`).

The fields are what `vetted-op-read release-plan-get` printed; the block is the
fixed one `release-plan-put` writes (`vetted_ops/release_plan.py`, which stays
the gate: it re-validates the block). The model never formats the block.
A plan is data from a wiki page, so a refusal names the field, never its value.
"""

import datetime
import re
from collections.abc import Mapping
from typing import Any, TypeGuard

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# The same shapes as `vetted_ops/release_plan.py` (copied: the tools do not import each other).
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_MAX_ISSUE = 999_999_999


def _refuse(field: str, why: str) -> dict[str, Any]:
    return {"ok": False, "refused": f"{field} {why}"}


def _issue(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= _MAX_ISSUE


def add(data: Mapping[str, Any]) -> dict[str, Any]:
    plan = data.get("plan")
    if not isinstance(plan, Mapping):
        return _refuse("plan", "must be the fields object release-plan-get printed")
    cut_date, manager, trackers = plan.get("cut_date"), plan.get("release_manager"), plan.get("trackers")
    try:
        if not (isinstance(cut_date, str) and _DATE.fullmatch(cut_date)):
            raise ValueError
        datetime.date.fromisoformat(cut_date)
    except ValueError:
        return _refuse("plan.cut_date", "must be a calendar date as YYYY-MM-DD")
    if not (isinstance(manager, str) and _LOGIN.fullmatch(manager)):
        return _refuse("plan.release_manager", "must be a GitHub login")
    if not (isinstance(trackers, list) and all(_issue(n) for n in trackers)):
        return _refuse("plan.trackers", "must be a list of positive issue numbers")
    tracker = data.get("tracker")
    if not _issue(tracker):
        return _refuse("tracker", "must be a positive issue number")

    listed = sorted(set(trackers))
    if tracker in listed:
        return {"ok": True, "changed": False, "trackers": listed}
    listed = sorted({*listed, tracker})
    block = (
        "```release-plan\n"
        f"cut_date: {cut_date}\n"
        f"release_manager: {manager}\n"
        f"trackers: {', '.join(map(str, listed))}\n"
        "```\n"
    )
    return {"ok": True, "changed": True, "trackers": listed, "block": block}
