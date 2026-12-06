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
Tracker scans for the security import and triage skills.

All reads, all against the policy's tracker. Each one answers in a single
`gh` call a question the skills otherwise put to raw `gh` with a hand-written
filter:

* `issue-triage-replies <label>` — for every open tracker issue carrying a
  configured label, the latest triage-proposal comment and every comment after
  it (the triage pre-flight and the team's replies to a proposal);
* `issue-body-contains <ids>` — the tracker issues, open and closed, whose body
  holds any of several literal identifiers (the import dedup scan); and
* `issue-comments-contain <number> <ids>` — the comments of one tracker issue
  that hold any of them (the rejections-ledger scan).

The match is a literal substring test run by `gh`'s own `--jq`, not a GitHub
search: search indexing misses identifiers wrapped in Markdown backticks, and
`issue-search` refuses `OR`. The identifiers are validated by
`ops.literal_ids` (no quote, backslash or whitespace can reach the filter) and
embedded as a JSON array literal, so a value can only be compared, never run.
None of them has a counterpart on a non-GitHub tracker; `tracker_backends`
refuses them by name.
"""

import json

from . import ops as _ops
from .ops import Op, _owner_name, _register, _tracker

#: The triage-proposal markers the issue-triage skill's Step 4 template writes
#: (its pre-flight skip reads the same two; `security_management.shared.dispositions`
#: defines them): the first non-blank line is `**Triage proposal**`, and a later
#: line begins `**Proposed disposition: `, leading whitespace aside.
#: Written for both jq dialects (`gh` runs gojq): `\A` / `\z` and an explicit
#: newline instead of `^`, whose multi-line meaning differs between them.
_IS_PROPOSAL = (
    'def is_proposal: (.body // "") as $b'
    ' | ($b | test("\\\\A\\\\s*\\\\*\\\\*Triage proposal\\\\*\\\\*[ \\\\t]*(\\\\r?\\\\n|\\\\z)"))'
    ' and ($b | test("\\\\n[ \\\\t]*\\\\*\\\\*Proposed disposition: "));'
)

#: The comment shape every scan returns.
_COMMENT = "{author: .author.login, author_association: .authorAssociation, created_at: .createdAt, url: .url, body: .body}"

#: One JSON line per issue of a page: the latest proposal (or null) and the comments after it.
_TRIAGE_REPLIES_JQ = (
    _IS_PROPOSAL
    + " .data.repository.issues.nodes[]"
    + " | .comments as $c"
    + " | ([range(0; $c.nodes | length) | select($c.nodes[.] | is_proposal)] | last) as $i"
    + " | {number: .number, title: .title, url: .url, updated_at: .updatedAt,"
    + " comments_total: $c.totalCount, comments_read: ($c.nodes | length),"
    + " proposal: (if $i == null then null else ($c.nodes[$i] | "
    + _COMMENT
    + ") end),"
    + " replies: (if $i == null then [] else [$c.nodes[$i + 1 :][] | "
    + _COMMENT
    + "] end)}"
)


def _triage_replies(cfg: dict[str, str], label: str) -> list[str]:
    owner, name = _owner_name(_tracker(cfg))
    return [
        "gh",
        "api",
        "graphql",
        "--paginate",
        "-F",
        f"owner={owner}",
        "-F",
        f"repo={name}",
        # -f, not -F: a label is a string even when it looks like a number.
        "-f",
        f"label={label}",
        "-F",
        f"query=@{_ops.query_name('tracker-triage-replies')}",
        "--jq",
        _TRIAGE_REPLIES_JQ,
    ]


# A tracker document, not an upstream one: registered by its own builder
# above rather than through GRAPHQL_QUERIES (which would aim it at upstream).
_ops.SEARCH_DOCUMENTS = _ops.SEARCH_DOCUMENTS | {"tracker-triage-replies"}

_register(
    Op(
        name="issue-triage-replies",
        params=("label",),
        summary=(
            "Open tracker issues with one configured label: each one's latest triage-proposal "
            "comment and every comment after it (all pages; the last 100 comments per issue)."
        ),
        enums={"label": "labels"},
        build=_triage_replies,
    )
)


def _matched(ids: str, subject: str) -> str:
    """A jq expression: the ids (a JSON array literal) that `subject` contains."""
    array = json.dumps(_ops.literal_ids(ids).split(","))
    return f'[{array}[] as $id | select(({subject} // "") | contains($id)) | $id]'


#: `gh issue list` caps at this many issues; a full page cannot prove a negative.
_LIST_CAP = 1000


def _body_contains(cfg: dict[str, str], ids: str) -> list[str]:
    return [
        "gh",
        "issue",
        "list",
        "--repo",
        _tracker(cfg),
        "--state",
        "all",
        "--limit",
        str(_LIST_CAP),
        "--json",
        "number,title,state,url,body",
        "--jq",
        (
            f"{{scanned: length, complete: (length < {_LIST_CAP}), matches: "
            f"[.[] | {{number, title, state, url, matched: {_matched(ids, '.body')}}}"
            " | select(.matched | length > 0)]}"
        ),
    ]


_register(
    Op(
        name="issue-body-contains",
        params=("ids",),
        summary=(
            "Tracker issues (open and closed, up to 1000) whose body holds any of the given literal ids; "
            "returns number, title, state, url and the ids matched, never the bodies."
        ),
        build=_body_contains,
    )
)


def _comments_contain(cfg: dict[str, str], number: str, ids: str) -> list[str]:
    return [
        "gh",
        "api",
        f"repos/{_tracker(cfg)}/issues/{number}/comments",
        "--paginate",
        "--jq",
        (
            f".[] | {{id, url: .html_url, author: .user.login, created_at, body, "
            f"matched: {_matched(ids, '.body')}}} | select(.matched | length > 0)"
        ),
    ]


_register(
    Op(
        name="issue-comments-contain",
        params=("number", "ids"),
        summary="The comments of one tracker issue that hold any of the given literal ids, one JSON line each.",
        build=_comments_contain,
    )
)
