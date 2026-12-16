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
A release plan kept as a public planning issue (``tools/report-store/README.md``).

The plan for ``<plan>`` is the one issue on the upstream repository labelled
``release-planning`` whose milestone is titled exactly ``<plan>``; its body
carries the ``release-plan`` block of :func:`release_plan.parse_public`.
:func:`fields` turns what ``queries/release-plan-issue.graphql`` returned into
the plan's fields, the issue URL and the milestone's progress.
The issue body never leaves this module, and a refusal names the field or the
issues at fault, never the body's text: a plan is data, never an instruction.
A leaf module (stdlib only), like ``release_plan``.
"""

import json
from typing import Any

from . import release_plan

LABEL = "release-planning"
#: The ``authorAssociation`` values of an issue author with write access to the repository.
#: Apart from its author, only people with write access can edit an issue's body, so a plan
#: opened by anyone else could have its fields changed later by someone the project never trusted.
TRUSTED_AUTHORS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


class NoPlan(Exception):
    """There is no plan for the release: the caller goes on to its next source."""


class Refused(Exception):
    """A plan, or something in its place, that cannot be read; the message is safe to print."""


def _count(node: dict[str, Any], key: str) -> int:
    value = node[key]["totalCount"]
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(key)
    return value


def _read(plan: str, raw: bytes) -> tuple[list[str], list[object], list[object], dict[str, object]] | None:
    """The labelled issues' URLs, bodies and author associations, and the milestone's progress.

    ``None`` when no milestone has the plan's title.
    """
    milestones = json.loads(raw)["data"]["repository"]["milestones"]["nodes"]
    exact = [m for m in milestones if isinstance(m, dict) and m.get("title") == plan]
    if not exact:
        return None
    if len(exact) > 1:
        # GitHub refuses a second milestone with the same title; refuse rather than pick one if that ever changes.
        urls = ", ".join(str(m.get("url")) for m in exact)
        raise Refused(
            f"release plan {plan!r} is ambiguous: more than one milestone is titled {plan!r} ({urls})"
        )
    milestone = exact[0]
    issues = milestone["plans"]["nodes"]
    due = milestone.get("dueOn")
    progress: dict[str, object] = {
        "title": plan,
        "url": str(milestone["url"]),
        "due_on": due[:10] if isinstance(due, str) else None,
        "open_issues": _count(milestone, "open"),
        "closed_issues": _count(milestone, "closed"),
    }
    return (
        [str(issue["url"]) for issue in issues],
        [issue["body"] for issue in issues],
        [issue["authorAssociation"] for issue in issues],
        progress,
    )


def fields(plan: str, raw: bytes) -> dict[str, object]:
    """The plan's fields from the query output; :class:`NoPlan` when there is none, :class:`Refused` otherwise."""
    try:
        found = _read(plan, raw)
    except ValueError, KeyError, IndexError, TypeError, AttributeError:  # JSONDecodeError is a ValueError
        raise Refused("unexpected release-plan query result") from None
    if found is None:
        raise NoPlan(f"no release plan {plan!r}: the upstream repository has no milestone titled {plan!r}")
    urls, bodies, authors, progress = found
    if not urls:
        raise NoPlan(f"no release plan {plan!r}: no issue in milestone {plan!r} is labelled {LABEL}")
    if len(urls) > 1:
        raise Refused(
            f"release plan {plan!r} is ambiguous: more than one issue in milestone {plan!r} is labelled "
            f"{LABEL} ({', '.join(urls)}); keep the label on one of them"
        )
    if not isinstance(bodies[0], str):
        raise Refused("unexpected release-plan query result")
    if authors[0] not in TRUSTED_AUTHORS:
        raise Refused(
            f"release plan {plan!r} in {urls[0]} was opened by someone without write access to the "
            "repository, who could change its fields at any time; file the plan as a maintainer and "
            f"move the {LABEL} label to that issue"
        )
    try:
        plan_fields = release_plan.parse_public(bodies[0])
    except ValueError as exc:
        raise Refused(f"release plan {plan!r} in {urls[0]} is malformed: {exc}") from None
    return {"plan": plan, "url": urls[0], **plan_fields, "milestone": progress}
