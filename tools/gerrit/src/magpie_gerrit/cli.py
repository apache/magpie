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

"""Command-line interface for the Gerrit change-request adapter."""

import argparse
import json
import sys

from .changes import get_discussion, get_proposal, get_status, list_open
from .client import GerritClient, GerritError, load_config


def positive_int(value: str) -> int:
    """argparse type for ``--limit``: a non-positive value is meaningless."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {number}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="magpie-gerrit",
        description="Gerrit change-request adapter for Magpie",
    )
    parser.add_argument(
        "--base",
        help="Gerrit base URL (default: GERRIT_BASE_URL)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    change_parser = subparsers.add_parser("change")
    change_subparsers = change_parser.add_subparsers(dest="action", required=True)

    list_parser = change_subparsers.add_parser("list")
    list_parser.add_argument("--author")
    list_parser.add_argument("--label")
    list_parser.add_argument("--age")
    list_parser.add_argument("--stale")
    list_parser.add_argument("--review-for-me", action="store_true")
    list_parser.add_argument("--limit", type=positive_int, default=25)

    get_parser = change_subparsers.add_parser("get")
    get_parser.add_argument("change_id")

    discussion_parser = change_subparsers.add_parser("discussion")
    discussion_parser.add_argument("change_id")

    status_parser = change_subparsers.add_parser("status")
    status_parser.add_argument("change_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        client = GerritClient(load_config(args.base))
        if args.action == "list":
            result = list_open(
                client,
                author=args.author,
                label=args.label,
                age=args.age,
                review_for_me=args.review_for_me,
                stale=args.stale,
                limit=args.limit,
            )
        elif args.action == "get":
            result = get_proposal(client, args.change_id)
        elif args.action == "discussion":
            result = get_discussion(client, args.change_id)
        else:
            result = get_status(client, args.change_id)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (GerritError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
