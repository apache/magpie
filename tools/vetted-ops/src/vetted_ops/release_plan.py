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
A block inside another fenced block or an HTML comment does not render as the
plan, so it does not count as one. :func:`splice` updates the block of an
existing page and keeps its notes. :func:`parse_public` reads the same block
in a public planning issue, where ``trackers`` is refused.
Its errors name the field or the block line at fault, never the page's text,
so a refusal carries nothing a page's author wrote.
A leaf module (stdlib only), like ``wiki_plan``.
"""

import datetime
import hashlib
import re

_OPEN = "```release-plan"
_CLOSE = "```"
_KEYS = ("cut_date", "release_manager", "trackers")
#: A public plan (a planning issue on the upstream repository) never names trackers.
_PUBLIC_KEYS = ("cut_date", "release_manager")
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
#: As `ops._LOGIN`; copied, because the leaves do not import `ops`.
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_ISSUE = re.compile(r"^[1-9][0-9]{0,8}$")


#: The opening line of any other fenced code block (up to three spaces of indent).
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _locate(lines: list[str]) -> tuple[int, int]:
    """
    The indexes of the opening and closing lines of the one block that renders as the plan.

    ``lines`` are the page's lines with trailing whitespace removed. An opening line
    inside another fenced code block or an HTML comment is an example or hidden text,
    not the plan, so it is skipped, as GitHub's renderer would.
    """
    found: list[tuple[int, int]] = []
    fence = ""  # the run that opened the fenced block we are in, if any
    comment = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if comment:
            comment = "-->" not in line
        elif fence:
            run = line.strip()
            if len(run) >= len(fence) and run == run[0] * len(run) and run[0] == fence[0]:
                fence = ""
        elif line == _OPEN:
            close = next((j for j in range(i + 1, len(lines)) if lines[j] == _CLOSE), None)
            if close is None:
                raise ValueError(f"the {_OPEN} block is not closed by a {_CLOSE} line")
            found.append((i, close))
            i = close + 1
            continue
        elif match := _FENCE.match(line):
            fence = match.group(1)
        elif "<!--" in line:
            comment = "-->" not in line.rsplit("<!--", 1)[1]
        i += 1
    if len(found) != 1:
        raise ValueError(f"the page needs exactly one {_OPEN} block, found {len(found)}")
    return found[0]


def _block(text: str) -> list[str]:
    lines = [line.rstrip() for line in text.splitlines()]
    start, close = _locate(lines)
    return lines[start + 1 : close]


def block_hash(text: str) -> str:
    """The SHA-256 of the rendered plan block, independent of the page's notes."""
    lines = text.splitlines()
    start, close = _locate([line.rstrip() for line in lines])
    block = "\n".join(lines[start : close + 1]) + "\n"
    return hashlib.sha256(block.encode()).hexdigest()


def splice(page: str, body: str) -> str:
    """
    ``page`` with its plan block replaced by ``body``'s, and every other line kept.

    A write keeps the notes people wrote around the block, which a reader never
    sees (`parse` returns the fields only). ``ValueError`` when either has no
    single block.
    """
    old = page.splitlines(keepends=True)
    start, close = _locate([line.rstrip() for line in old])
    new = body.splitlines(keepends=True)
    new_start, new_close = _locate([line.rstrip() for line in new])
    block = [line if line.endswith("\n") else line + "\n" for line in new[new_start : new_close + 1]]
    return "".join(old[:start] + block + old[close + 1 :])


def _fields(text: str, keys: tuple[str, ...], *, forbidden: dict[str, str] | None = None) -> dict[str, str]:
    """
    The block's ``key: value`` lines, each of ``keys`` exactly once, with ``cut_date`` and ``release_manager`` checked.

    A key in ``forbidden`` refuses the block with its reason, before any other check.
    """
    fields: dict[str, str] = {}
    for number, line in enumerate(_block(text), start=1):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if sep and forbidden and key in forbidden:
            raise ValueError(forbidden[key])
        if not sep or key not in keys:
            raise ValueError(f"unknown or malformed line {number} in the block (keys: {list(keys)})")
        if key in fields:
            raise ValueError(f"{key} is given twice")
        fields[key] = value
    missing = [k for k in keys if k not in fields]
    if missing:
        raise ValueError(f"the block lacks {missing}")

    cut_date = fields["cut_date"]
    try:
        if not _DATE.fullmatch(cut_date):
            raise ValueError
        datetime.date.fromisoformat(cut_date)
    except ValueError:
        raise ValueError("cut_date must be a calendar date as YYYY-MM-DD") from None
    if not _LOGIN.fullmatch(fields["release_manager"]):
        raise ValueError("release_manager must be a GitHub login")
    return fields


def parse_public(text: str) -> dict[str, str]:
    """
    The ``cut_date`` and ``release_manager`` of a public plan: the block of a planning issue on the upstream repository.

    Parsed as :func:`parse` parses a wiki plan, with one difference: a public plan never
    lists the private tracker's issues, so a ``trackers`` line refuses the block.
    """
    fields = _fields(
        text,
        _PUBLIC_KEYS,
        forbidden={"trackers": "a public release plan must not list trackers; remove the trackers line"},
    )
    return {"cut_date": fields["cut_date"], "release_manager": fields["release_manager"]}


def parse(text: str) -> dict[str, object]:
    """The plan's ``cut_date``, ``release_manager`` and ``trackers``; ``ValueError`` says what is wrong."""
    fields = _fields(text, _KEYS)
    cut_date, manager = fields["cut_date"], fields["release_manager"]
    raw = [part.strip() for part in fields["trackers"].split(",")] if fields["trackers"] else []
    if not all(_ISSUE.fullmatch(part) for part in raw):
        raise ValueError("trackers must be comma-separated issue numbers")
    numbers = [int(part) for part in raw]
    if len(set(numbers)) != len(numbers):
        raise ValueError("trackers lists an issue number twice")
    return {"cut_date": cut_date, "release_manager": manager, "trackers": sorted(numbers)}
