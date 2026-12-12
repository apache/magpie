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
The report store on the tracker's GitHub wiki (``tools/report-store/README.md``).

``wiki-page-put`` writes ``reports/<name>.md`` and pushes it; it runs on
``vetted-op-tracker``, outside the sandbox, because the push needs the user's
SSH key. ``wiki-page-get`` and ``wiki-page-list`` are reads. All three run
through ``wiki.WikiRunner``, which admits only git calls on the tracker's wiki.

The release-plan store is the contract's second page kind, in the same wiki and
through the same runner: ``release-plan-put`` (writes, ``vetted-op-tracker``),
``release-plan-get`` and ``release-plan-list`` (reads) work on
``release-plans/release-plan-<plan>.md`` only.
"""

from collections.abc import Callable

from .ops import Op, _register, _tracker
from .wiki_plan import WikiPlan


def _wiki_plan(op: str) -> Callable[..., WikiPlan]:
    def _build(cfg: dict[str, str], **params: str) -> WikiPlan:
        # The body arrives through wiki.execute, not as a parameter.
        bound = {k: v for k, v in params.items() if k != "body"}
        return WikiPlan(op=op, tracker=_tracker(cfg), params=bound)

    return _build


_register(
    Op(
        name="wiki-page-put",
        params=("name", "title", "body"),
        backend="wiki",
        writes=True,
        tracker_entry=True,
        summary="Write a report page reports/<name>.md to the private tracker's wiki and push it.",
        body_files=("body",),
        title_files=("title",),
        build=_wiki_plan("wiki-page-put"),
    )
)

_register(
    Op(
        name="wiki-page-get",
        params=("name",),
        backend="wiki",
        summary="Print the report page reports/<name>.md from the private tracker's wiki.",
        build=_wiki_plan("wiki-page-get"),
    )
)

_register(
    Op(
        name="wiki-page-list",
        params=(),
        backend="wiki",
        summary="List the report pages under reports/ in the private tracker's wiki, as JSON.",
        build=_wiki_plan("wiki-page-list"),
    )
)

_register(
    Op(
        name="release-plan-put",
        params=("plan", "body"),
        backend="wiki",
        writes=True,
        tracker_entry=True,
        summary="Write a release-plan page release-plans/release-plan-<plan>.md to the private tracker's wiki and push it.",
        body_files=("body",),
        build=_wiki_plan("release-plan-put"),
    )
)

_register(
    Op(
        name="release-plan-get",
        params=("plan",),
        backend="wiki",
        summary="Print the parsed fields of the release plan release-plans/release-plan-<plan>.md from the private tracker's wiki, as JSON.",
        build=_wiki_plan("release-plan-get"),
    )
)

_register(
    Op(
        name="release-plan-list",
        params=(),
        backend="wiki",
        summary="List the release-plan pages under release-plans/ in the private tracker's wiki, as JSON.",
        build=_wiki_plan("release-plan-list"),
    )
)
