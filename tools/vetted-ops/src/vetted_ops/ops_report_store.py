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
"""

from collections.abc import Callable

from . import wiki
from .ops import Op, _register, _tracker


def _wiki_plan(op: str, run: Callable[..., int]) -> Callable[..., wiki.WikiPlan]:
    def _build(cfg: dict[str, str], **params: str) -> wiki.WikiPlan:
        # The body arrives through WikiPlan.execute, not as a parameter.
        bound = {k: v for k, v in params.items() if k != "body"}
        return wiki.WikiPlan(op=op, tracker=_tracker(cfg), run=run, params=bound)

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
        build=_wiki_plan("wiki-page-put", wiki.page_put),
    )
)

_register(
    Op(
        name="wiki-page-get",
        params=("name",),
        backend="wiki",
        summary="Print the report page reports/<name>.md from the private tracker's wiki.",
        build=_wiki_plan("wiki-page-get", wiki.page_get),
    )
)

_register(
    Op(
        name="wiki-page-list",
        params=(),
        backend="wiki",
        summary="List the report pages under reports/ in the private tracker's wiki, as JSON.",
        build=_wiki_plan("wiki-page-list", wiki.page_list),
    )
)
