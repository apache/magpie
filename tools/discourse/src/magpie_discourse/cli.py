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

"""Command line interface for the Discourse bridge."""

import argparse
import json
from collections.abc import Sequence
from typing import Any

from magpie_discourse import listing, search, topics, users
from magpie_discourse.client import load_config


def main(argv: Sequence[str] | None = None) -> int:
    """Run the magpie-discourse command line interface."""
    args = _build_parser().parse_args(argv)
    config = load_config()

    result: Any
    if args.subcommand == "topic" and args.topic_action == "view":
        topic_id = topics.parse_topic_ref(args.topic, config)
        result = topics.fetch_topic(config, topic_id, max_posts=args.max_posts)
    elif args.subcommand == "topic" and args.topic_action == "list":
        result = listing.list_topics(config, args.category, since=args.since, limit=args.limit)
    elif args.subcommand == "topic" and args.topic_action == "search":
        result = search.search_topics(config, args.query, limit=args.limit)
    elif args.subcommand == "user":
        result = users.fetch_user(config, args.handle, since=args.since, limit=args.limit)
    else:  # pragma: no cover - argparse rejects anything else
        raise AssertionError(f"unhandled command {args}")

    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="magpie-discourse",
        description="Discourse forum bridge for Apache Magpie (read-only).",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    topic_parser = subparsers.add_parser("topic", help="Read forum topics.")
    topic_subparsers = topic_parser.add_subparsers(dest="topic_action", required=True)
    view = topic_subparsers.add_parser("view", help="Fetch one topic with its posts.")
    view.add_argument("topic", help="Topic id or topic URL on the configured forum.")
    view.add_argument(
        "--max-posts",
        type=int,
        default=topics.DEFAULT_MAX_POSTS,
        help=f"Read at most this many posts (default {topics.DEFAULT_MAX_POSTS}); "
        "a longer topic is returned with truncated: true.",
    )
    topic_list = topic_subparsers.add_parser(
        "list", help="List category topics by latest activity, optionally since a cutoff."
    )
    topic_list.add_argument(
        "--category", required=True, help="Category id, top-level slug, category URL or slug/.../id."
    )
    topic_list.add_argument(
        "--since", help="Inclusive activity cutoff: UTC date or ISO-8601 timestamp with timezone."
    )
    topic_list.add_argument(
        "--limit",
        type=int,
        default=listing.DEFAULT_LIMIT,
        help=f"Return at most this many unique topics (default {listing.DEFAULT_LIMIT}); look ahead to prove truncation.",
    )
    topic_search = topic_subparsers.add_parser("search", help="Find forum topics by full-text search.")
    topic_search.add_argument("query", help="Native Discourse search query, including any filters or order.")
    topic_search.add_argument(
        "--limit",
        type=int,
        default=search.DEFAULT_LIMIT,
        help=f"Return at most this many distinct topics (default {search.DEFAULT_LIMIT}).",
    )
    user = subparsers.add_parser("user", help="Read a profile and recent topics and replies by that user.")
    user.add_argument("handle", help="Forum username with or without a leading @.")
    user.add_argument("--since", help="Inclusive cutoff: UTC date or ISO-8601 timestamp with timezone.")
    user.add_argument(
        "--limit",
        type=int,
        default=users.DEFAULT_LIMIT,
        help=f"Return at most this many distinct posts (default {users.DEFAULT_LIMIT}).",
    )
    return parser
