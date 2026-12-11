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

"""One JSON value on success, no partial stdout on failure."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from . import ArchiveError, GitHubDiscussions


def _dispatch(adapter: GitHubDiscussions, args: argparse.Namespace) -> object:
    match args.operation:
        case "search-thread-url":
            return adapter.search_thread_url(args.year, args.month, args.query)
        case "fetch-thread-by-url":
            return adapter.fetch_thread_by_url(args.url)
        case "list-recent-threads":
            return adapter.list_recent_threads(args.since)
        case "resolve-advisory-announcement-url":
            return adapter.resolve_advisory_announcement_url(args.advisory_id)
        case _:
            return adapter.publication_signal_url()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read a public GitHub Discussions mail archive")
    parser.add_argument("--list", required=True, help="github.com repository Discussions or category URL")
    parser.add_argument("--max-requests", type=int, default=200, help="per-operation API request budget")
    parser.add_argument("--max-messages", type=int, default=10_000, help="per-operation message budget")
    commands = parser.add_subparsers(dest="operation", required=True)
    search = commands.add_parser("search-thread-url", help="build a monthly browser search URL")
    search.add_argument("--year", type=int, required=True)
    search.add_argument("--month", type=int, required=True)
    search.add_argument("--query", required=True, help="native GitHub Discussions search query")
    fetch = commands.add_parser("fetch-thread-by-url", help="read a root, all comments and replies")
    fetch.add_argument("url")
    recent = commands.add_parser("list-recent-threads", help="list activity by actual message creation time")
    recent.add_argument(
        "--since",
        required=True,
        help="ISO-8601 date, timezone-qualified timestamp, or duration (24h, 7d, 2w)",
    )
    advisory = commands.add_parser(
        "resolve-advisory-announcement-url", help="find an exact root announcement title"
    )
    advisory.add_argument("advisory_id")
    commands.add_parser("publication-signal-url", help="return the channel's activity page")
    args = parser.parse_args(argv)
    try:
        adapter = GitHubDiscussions(args.list, max_requests=args.max_requests, max_messages=args.max_messages)
        result = _dispatch(adapter, args)
    except ValueError as error:
        parser.error(str(error))
        return 2
    except ArchiveError as error:
        print(f"GitHub Discussions: {error}", file=sys.stderr)
        return 1
    else:
        print(json.dumps(result, ensure_ascii=True))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
