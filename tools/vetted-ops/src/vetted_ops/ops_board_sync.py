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
The issue-board-sync reads.

All reads, saved with `--save` for the `board-sync` tool. They are separate
from the `board-*` operations, which address one board, the security
tracker's, that the policy names. The skill's changes stay confirmed `gh`
calls.
"""

from . import ops as _ops
from .ops import Op, _owner_name, _register, _upstream


def _board_items(cfg: dict[str, str], **params: str) -> list[str]:
    owner, _ = _owner_name(_upstream(cfg))
    return [
        "gh",
        "api",
        "graphql",
        "--paginate",
        "--slurp",
        "-F",
        f"owner={owner}",
        "-F",
        f"number={params['number']}",
        "-F",
        f"query=@{_ops.query_name('board-items')}",
    ]


_ops.GRAPHQL_QUERIES["board-items"] = ("number",)
_register(
    Op(
        name="gql-board-items",
        params=("number",),
        summary="One Projects V2 board of the upstream's owner: its fields, and every item with its state.",
        build=_board_items,
    )
)

for _query, _summary in (
    ("board-open-issues", "Every open upstream issue, with the boards it is on (all pages)."),
    ("board-open-prs", "Every open upstream pull request, with the boards it is on (all pages)."),
):
    _ops.GRAPHQL_QUERIES[_query] = ()
    _ops.PAGINATED_QUERIES = _ops.PAGINATED_QUERIES | {_query}
    _register(Op(name=f"gql-{_query}", params=(), summary=_summary, build=_ops._graphql_builder(_query)))
