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
"""
The fixed block of a release-plan page (``tools/report-store/README.md``).

A plan page carries exactly one fenced block::

    ```release-plan
    cut_date: 2026-12-15
    release_manager: some-login
    trackers: 12, 15, 30
    ```

:func:`parse` reads those three fields and nothing else: the notes around the
block never leave it, so a plan is data a skill reads, never an instruction.
Its errors name the field or the block line at fault, never the page's text,
so a refusal carries nothing a page's author wrote.
A leaf module (stdlib only), like ``wiki_plan``.
"""

import datetime
import re

_OPEN = "```release-plan"
_CLOSE = "```"
_KEYS = ("cut_date", "release_manager", "trackers")
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
#: As `ops._LOGIN`; copied, because the leaves do not import `ops`.
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_ISSUE = re.compile(r"^[1-9][0-9]{0,8}$")


def _block(text: str) -> list[str]:
    lines = [line.rstrip() for line in text.splitlines()]
    opens = [i for i, line in enumerate(lines) if line == _OPEN]
    if len(opens) != 1:
        raise ValueError(f"the page needs exactly one {_OPEN} block, found {len(opens)}")
    inner: list[str] = []
    for line in lines[opens[0] + 1 :]:
        if line == _CLOSE:
            return inner
        inner.append(line)
    raise ValueError(f"the {_OPEN} block is not closed by a {_CLOSE} line")


def parse(text: str) -> dict[str, object]:
    """The plan's ``cut_date``, ``release_manager`` and ``trackers``; ``ValueError`` says what is wrong."""
    fields: dict[str, str] = {}
    for number, line in enumerate(_block(text), start=1):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or key not in _KEYS:
            raise ValueError(f"unknown or malformed line {number} in the block (keys: {list(_KEYS)})")
        if key in fields:
            raise ValueError(f"{key} is given twice")
        fields[key] = value
    missing = [k for k in _KEYS if k not in fields]
    if missing:
        raise ValueError(f"the block lacks {missing}")

    cut_date = fields["cut_date"]
    try:
        if not _DATE.fullmatch(cut_date):
            raise ValueError
        datetime.date.fromisoformat(cut_date)
    except ValueError:
        raise ValueError("cut_date must be a calendar date as YYYY-MM-DD") from None
    manager = fields["release_manager"]
    if not _LOGIN.fullmatch(manager):
        raise ValueError("release_manager must be a GitHub login")
    raw = [part.strip() for part in fields["trackers"].split(",")] if fields["trackers"] else []
    if not all(_ISSUE.fullmatch(part) for part in raw):
        raise ValueError("trackers must be comma-separated issue numbers")
    numbers = [int(part) for part in raw]
    if len(set(numbers)) != len(numbers):
        raise ValueError("trackers lists an issue number twice")
    return {"cut_date": cut_date, "release_manager": manager, "trackers": sorted(numbers)}
