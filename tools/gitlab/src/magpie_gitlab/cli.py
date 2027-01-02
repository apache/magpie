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

import argparse
import json
import pathlib
import sys
from datetime import UTC, datetime, timedelta

from .activity import first_reply, list_commented, list_created, list_filed, list_triaged
from .client import GitLabError, get_project, load_config, require_confirmation
from .discussions import normalize_mr_discussions
from .issues import (
    close_issue,
    comment_issue,
    create_issue,
    edit_issue,
    get_issue,
    label_issue,
    list_issues,
)
from .merge_requests import (
    VALID_LAND_STRATEGIES,
    VALID_REVIEW_VERDICTS,
    get_mr,
    get_mr_commits,
    get_mr_diff,
    get_mr_discussions,
    get_mr_status,
    land_mr,
    list_mrs,
    post_review,
    reject_mr,
)
from .pipelines import get_pipeline_status, list_mr_pipelines


def _read_text_file(path: pathlib.Path, label: str) -> str:
    """Read a non-empty UTF-8 payload file for confirmed mutating commands."""
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise GitLabError(f"{label} file not found: {path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise GitLabError(f"Failed to read {label} file {path}: {exc}") from exc
    if not content.strip():
        raise GitLabError(f"{label} file must not be empty")
    return content


def positive_int(value: str) -> int:
    """argparse type for ``--limit``: a negative value would slice items off the end."""
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {n}")
    return n


def _days_ago(value: str) -> str:
    """Convert a minimum age to an inclusive GitLab timestamp before pagination."""
    try:
        days = int(value)
        if days < 0:
            raise ValueError
        return (datetime.now(UTC) - timedelta(days=days)).isoformat()
    except ValueError, OverflowError:
        raise argparse.ArgumentTypeError(f"invalid nonnegative day count: {value!r}") from None


def main() -> int:
    parser = argparse.ArgumentParser(description="GitLab CLI for Magpie")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # repo
    repo_p = subparsers.add_parser("repo")
    repo_subs = repo_p.add_subparsers(dest="action", required=True)
    repo_get = repo_subs.add_parser("get")
    repo_get.add_argument("project")

    # issue
    issue_p = subparsers.add_parser("issue")
    issue_subs = issue_p.add_subparsers(dest="action", required=True)
    issue_list = issue_subs.add_parser("list")
    issue_list.add_argument("project")
    issue_list.add_argument(
        "--state",
        choices=["opened", "closed", "all"],
        default="opened",
    )
    issue_list.add_argument("--limit", type=positive_int, default=None)
    issue_get = issue_subs.add_parser("get")
    issue_get.add_argument("project")
    issue_get.add_argument("issue_iid", type=int)
    issue_create = issue_subs.add_parser("create")
    issue_create.add_argument("project")
    issue_create.add_argument("--title", required=True)
    issue_create.add_argument("--body-file", type=pathlib.Path, default=None)
    issue_create.add_argument("--label", action="append", dest="labels", default=None)
    issue_create.add_argument("--yes", action="store_true")
    issue_edit = issue_subs.add_parser("edit")
    issue_edit.add_argument("project")
    issue_edit.add_argument("issue_iid", type=int)
    issue_edit.add_argument("--title", default=None)
    issue_edit.add_argument("--body-file", type=pathlib.Path, default=None)
    issue_edit.add_argument("--yes", action="store_true")
    issue_label = issue_subs.add_parser("label")
    issue_label.add_argument("project")
    issue_label.add_argument("issue_iid", type=int)
    issue_label.add_argument("--add-label", action="append", dest="add_labels", default=None)
    issue_label.add_argument("--remove-label", action="append", dest="remove_labels", default=None)
    issue_label.add_argument("--yes", action="store_true")
    issue_comment = issue_subs.add_parser("comment")
    issue_comment.add_argument("project")
    issue_comment.add_argument("issue_iid", type=int)
    issue_comment.add_argument("--body-file", type=pathlib.Path, required=True)
    issue_comment.add_argument("--yes", action="store_true")
    issue_close = issue_subs.add_parser("close")
    issue_close.add_argument("project")
    issue_close.add_argument("issue_iid", type=int)
    issue_close.add_argument("--yes", action="store_true")

    # mr
    mr_p = subparsers.add_parser("mr")
    mr_subs = mr_p.add_subparsers(dest="action", required=True)
    mr_list = mr_subs.add_parser("list", description="List merge requests, most recently updated first.")
    mr_list.add_argument("project")
    mr_list.add_argument(
        "--state",
        choices=["opened", "closed", "locked", "merged", "all"],
        default="opened",
    )
    mr_list.add_argument("--limit", type=positive_int, default=None)
    mr_list.add_argument("--author", help="GitLab username of the author")
    mr_list.add_argument("--labels", help="Comma-separated label names")
    mr_list.add_argument("--reviewer", help="GitLab username of the reviewer")
    created = mr_list.add_mutually_exclusive_group()
    created.add_argument("--created-before", help="Created on or before this ISO 8601 timestamp")
    created.add_argument(
        "--age-days", dest="created_before", type=_days_ago, metavar="N", help="Created at least N days ago"
    )
    updated = mr_list.add_mutually_exclusive_group()
    updated.add_argument("--updated-before", help="Last updated on or before this ISO 8601 timestamp")
    updated.add_argument(
        "--stale-days",
        dest="updated_before",
        type=_days_ago,
        metavar="N",
        help="Last updated at least N days ago",
    )
    mr_get = mr_subs.add_parser("get")
    mr_get.add_argument("project")
    mr_get.add_argument("mr_iid", type=int)
    mr_status = mr_subs.add_parser("status")
    mr_status.add_argument("project")
    mr_status.add_argument("mr_iid", type=int)
    mr_diff = mr_subs.add_parser("diff")
    mr_diff.add_argument("project")
    mr_diff.add_argument("mr_iid", type=int)
    mr_diff.add_argument("--limit", type=positive_int, default=None)
    mr_commits = mr_subs.add_parser("commits")
    mr_commits.add_argument("project")
    mr_commits.add_argument("mr_iid", type=int)
    mr_commits.add_argument("--limit", type=positive_int, default=None)
    mr_pipelines = mr_subs.add_parser("pipelines")
    mr_pipelines.add_argument("project")
    mr_pipelines.add_argument("mr_iid", type=int)
    mr_pipelines.add_argument("--limit", type=positive_int, default=None)
    mr_discussions = mr_subs.add_parser("discussions")
    mr_discussions.add_argument("project")
    mr_discussions.add_argument("mr_iid", type=int)
    mr_discussions.add_argument("--limit", type=positive_int, default=None)
    mr_discussions.add_argument("--normalized", action="store_true", help="Return the get_discussion shape")
    mr_subs.add_parser("normalize-discussions", help="Read one MR's GitLab discussions JSON from stdin")
    mr_review = mr_subs.add_parser("review")
    mr_review.add_argument("project")
    mr_review.add_argument("mr_iid", type=int)
    mr_review.add_argument("--verdict", required=True, choices=VALID_REVIEW_VERDICTS)
    mr_review.add_argument("--body-file", type=pathlib.Path, required=True)
    mr_review.add_argument("--expected-sha", default=None)
    mr_review.add_argument("--yes", action="store_true")
    mr_land = mr_subs.add_parser("land")
    mr_land.add_argument("project")
    mr_land.add_argument("mr_iid", type=int)
    mr_land.add_argument("--strategy", choices=VALID_LAND_STRATEGIES, default="merge")
    mr_land.add_argument("--expected-sha", required=True)
    mr_land.add_argument("--yes", action="store_true")
    mr_reject = mr_subs.add_parser("reject")
    mr_reject.add_argument("project")
    mr_reject.add_argument("mr_iid", type=int)
    mr_reject.add_argument("--reason-file", type=pathlib.Path, required=True)
    mr_reject.add_argument("--yes", action="store_true")

    # pipeline
    pipe_p = subparsers.add_parser("pipeline")
    pipe_subs = pipe_p.add_subparsers(dest="action", required=True)
    pipe_status = pipe_subs.add_parser("status")
    pipe_status.add_argument("project")
    pipe_status.add_argument("pipeline_id", type=int)

    # activity
    act_p = subparsers.add_parser("activity")
    act_subs = act_p.add_subparsers(dest="action", required=True)
    act_filed = act_subs.add_parser("list-filed")
    act_filed.add_argument("project")
    act_filed.add_argument("person")
    act_filed.add_argument("--since", required=True)
    act_filed.add_argument("--end", required=True)
    act_filed.add_argument("--limit", type=positive_int, default=None)
    act_triaged = act_subs.add_parser("list-triaged")
    act_triaged.add_argument("project")
    act_triaged.add_argument("person")
    act_triaged.add_argument("--since", required=True)
    act_triaged.add_argument("--end", required=True)
    act_triaged.add_argument("--pushback-phrase", action="append", dest="pushback_phrases", default=None)
    act_triaged.add_argument("--maintainer", action="append", dest="maintainers", default=None)
    act_triaged.add_argument("--limit", type=positive_int, default=None)
    act_commented = act_subs.add_parser("list-commented")
    act_commented.add_argument("project")
    act_commented.add_argument("person")
    act_commented.add_argument("--since", required=True)
    act_commented.add_argument("--end", required=True)
    act_commented.add_argument("--pushback-phrase", action="append", dest="pushback_phrases", default=None)
    act_commented.add_argument("--maintainer", action="append", dest="maintainers", default=None)
    act_commented.add_argument("--limit", type=positive_int, default=None)
    act_created = act_subs.add_parser("list-created")
    act_created.add_argument("project")
    act_created.add_argument("--since", required=True)
    act_created.add_argument("--until", required=True)
    act_created.add_argument("--limit", type=positive_int, default=None)
    act_first_reply = act_subs.add_parser("first-reply")
    act_first_reply.add_argument("project")
    act_first_reply.add_argument("issue_iid", type=int)
    act_first_reply.add_argument("--maintainer", action="append", dest="maintainers", default=None)

    args = parser.parse_args()

    try:
        if args.command == "mr" and args.action == "normalize-discussions":
            print(json.dumps(normalize_mr_discussions(json.load(sys.stdin)), indent=2))
            return 0

        config = load_config()
        res = None
        if args.command == "repo" and args.action == "get":
            res = get_project(args.project, config)
        elif args.command == "issue":
            if args.action == "list":
                res = list_issues(args.project, config, state=args.state, limit=args.limit)
            elif args.action == "get":
                res = get_issue(args.project, args.issue_iid, config)
            elif args.action == "create":
                require_confirmation(args.yes, f"create issue in {args.project}")
                description = args.body_file.read_text(encoding="utf-8") if args.body_file else None
                res = create_issue(
                    args.project, config, title=args.title, description=description, labels=args.labels
                )
            elif args.action == "edit":
                require_confirmation(args.yes, f"edit issue #{args.issue_iid} in {args.project}")
                description = args.body_file.read_text(encoding="utf-8") if args.body_file else None
                res = edit_issue(
                    args.project, args.issue_iid, config, title=args.title, description=description
                )
            elif args.action == "label":
                require_confirmation(args.yes, f"update labels on issue #{args.issue_iid} in {args.project}")
                res = label_issue(
                    args.project,
                    args.issue_iid,
                    config,
                    add_labels=args.add_labels,
                    remove_labels=args.remove_labels,
                )
            elif args.action == "comment":
                require_confirmation(args.yes, f"comment on issue #{args.issue_iid} in {args.project}")
                body = args.body_file.read_text(encoding="utf-8")
                res = comment_issue(args.project, args.issue_iid, config, body=body)
            elif args.action == "close":
                require_confirmation(args.yes, f"close issue #{args.issue_iid} in {args.project}")
                res = close_issue(args.project, args.issue_iid, config)
        elif args.command == "mr":
            if args.action == "list":
                res = list_mrs(
                    args.project,
                    config,
                    state=args.state,
                    limit=args.limit,
                    author=args.author,
                    labels=args.labels,
                    reviewer=args.reviewer,
                    created_before=args.created_before,
                    updated_before=args.updated_before,
                )
            elif args.action == "get":
                res = get_mr(args.project, args.mr_iid, config)
            elif args.action == "status":
                res = get_mr_status(args.project, args.mr_iid, config)
            elif args.action == "diff":
                res = get_mr_diff(args.project, args.mr_iid, config, limit=args.limit)
            elif args.action == "commits":
                res = get_mr_commits(args.project, args.mr_iid, config, limit=args.limit)
            elif args.action == "pipelines":
                res = list_mr_pipelines(args.project, args.mr_iid, config, limit=args.limit)
            elif args.action == "discussions":
                res = get_mr_discussions(args.project, args.mr_iid, config, limit=args.limit)
                if args.normalized:
                    res = normalize_mr_discussions(res)
            elif args.action == "review":
                require_confirmation(
                    args.yes, f"post {args.verdict} review on MR !{args.mr_iid} in {args.project}"
                )
                body = _read_text_file(args.body_file, "Review body")
                res = post_review(
                    args.project,
                    args.mr_iid,
                    args.verdict,
                    body,
                    config,
                    expected_sha=args.expected_sha,
                )
            elif args.action == "land":
                require_confirmation(args.yes, f"land MR !{args.mr_iid} in {args.project} ({args.strategy})")
                res = land_mr(
                    args.project,
                    args.mr_iid,
                    config,
                    strategy=args.strategy,
                    expected_sha=args.expected_sha,
                )
            elif args.action == "reject":
                require_confirmation(args.yes, f"reject MR !{args.mr_iid} in {args.project}")
                reason = _read_text_file(args.reason_file, "Rejection reason")
                res = reject_mr(args.project, args.mr_iid, reason, config)
        elif args.command == "pipeline" and args.action == "status":
            res = get_pipeline_status(args.project, args.pipeline_id, config)
        elif args.command == "activity":
            if args.action == "list-filed":
                res = list_filed(args.project, args.person, args.since, args.end, config, limit=args.limit)
            elif args.action == "list-triaged":
                res = list_triaged(
                    args.project,
                    args.person,
                    args.since,
                    args.end,
                    config,
                    pushback_phrases=args.pushback_phrases,
                    maintainers=args.maintainers,
                    limit=args.limit,
                )
            elif args.action == "list-commented":
                res = list_commented(
                    args.project,
                    args.person,
                    args.since,
                    args.end,
                    config,
                    pushback_phrases=args.pushback_phrases,
                    maintainers=args.maintainers,
                    limit=args.limit,
                )
            elif args.action == "list-created":
                res = list_created(args.project, args.since, args.until, config, limit=args.limit)
            elif args.action == "first-reply":
                res = first_reply(args.project, args.issue_iid, config, maintainers=args.maintainers)
                if res is None:
                    print("null")
                    return 0

        if res is None:
            parser.print_help()
            return 1

        print(json.dumps(res, indent=2))
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
