# SPDX-License-Identifier: Apache-2.0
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

"""Command line interface for the Matrix chat adapter."""

import argparse
import json
from collections.abc import Sequence
from datetime import date
from typing import Any

from magpie_chat_matrix import messages, rooms, users
from magpie_chat_matrix.client import MatrixError, load_config


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    """Run the magpie-chat-matrix command line interface."""
    args = _build_parser().parse_args(argv)
    config = load_config()
    # Every verb starts from the public rooms, so nothing else is ever read.
    channels = rooms.list_channels(config, args.channel)

    result: Any
    if args.verb == "list-channels":
        result = channels
    elif args.verb == "resolve-user":
        result = users.resolve_user(config, args.github_handle, channels)
    elif args.verb == "search-messages":
        result = messages.search_messages(
            config, args.user, args.since, args.until, channels, max_pages=args.max_pages
        )
    else:  # pragma: no cover - argparse rejects anything else
        raise MatrixError(f"unhandled command {args}")

    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="magpie-chat-matrix",
        description="Matrix adapter for the Apache Magpie chat contract (read-only, public rooms only).",
    )
    scope = argparse.ArgumentParser(add_help=False)
    scope.add_argument(
        "--channel",
        action="append",
        default=[],
        metavar="ROOM",
        help="Read only this public room: a room ID, alias or name from chat.channels. Repeat for several; "
        "default is every public room the account has joined.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    verbs.add_parser("list-channels", parents=[scope], help="List the public rooms the account has joined.")
    resolve = verbs.add_parser(
        "resolve-user", parents=[scope], help="Find a GitHub handle among the members of the public rooms."
    )
    resolve.add_argument("github_handle", help="The contributor's GitHub handle.")
    search = verbs.add_parser(
        "search-messages", parents=[scope], help="List one user's messages in the public rooms."
    )
    search.add_argument("--user", required=True, help="Matrix user ID (@name:server), from resolve-user.")
    search.add_argument(
        "--since", required=True, type=_date, help="First day of the window, YYYY-MM-DD (UTC)."
    )
    search.add_argument(
        "--until", required=True, type=_date, help="Last day of the window, YYYY-MM-DD (UTC)."
    )
    search.add_argument(
        "--max-pages",
        type=int,
        default=messages.DEFAULT_MAX_PAGES,
        help=f"Read at most this many pages of {messages.PAGE_SIZE} messages per room "
        f"(default {messages.DEFAULT_MAX_PAGES}); a room cut short is named in truncated_channels.",
    )
    return parser
