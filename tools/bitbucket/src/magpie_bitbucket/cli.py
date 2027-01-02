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

"""Command line interface for the Bitbucket bridge."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from magpie_bitbucket import cloud, datacenter, normalize, proposal
from magpie_bitbucket.client import BitbucketConfig, BitbucketError, load_config


def _read_body_file(
    value: str,
    *,
    empty_message: str = "Comment body file must not be empty",
    allow_empty: bool = False,
) -> str:
    """Read a confirmed write body from disk."""
    path = Path(value)
    try:
        body = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise BitbucketError(f"Body file not found: {path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise BitbucketError(f"Failed to read body file {path}: {exc}") from exc

    if not body.strip() and not allow_empty:
        raise BitbucketError(empty_message)

    return body


def _validate_pull_request_create(
    source: str,
    target: str,
    title: str,
) -> tuple[str, str, str]:
    """Validate same-repository pull-request creation arguments."""
    source = source.strip()
    target = target.strip()
    title = title.strip()

    if not source:
        raise BitbucketError("Pull request source branch must not be empty")
    if not target:
        raise BitbucketError("Pull request target branch must not be empty")
    if not title:
        raise BitbucketError("Pull request title must not be empty")
    if source == target:
        raise BitbucketError("Pull request source and target branches must be different")

    for label, branch in (("source", source), ("target", target)):
        if branch.startswith("refs/"):
            raise BitbucketError(f"Pull request {label} must be a short branch name, not a full ref")

    return source, target, title


def _validate_pull_request_edit(
    pull_request_id: str,
    title: str | None,
    body_file: str | None,
) -> tuple[str, str | None]:
    """Validate requested pull-request metadata edits."""
    if not pull_request_id.isascii() or not pull_request_id.isdecimal() or int(pull_request_id) <= 0:
        raise BitbucketError("Pull request ID must be a positive decimal integer")

    if title is None and body_file is None:
        raise BitbucketError("Specify --title and/or --body-file")

    if title is not None:
        title = title.strip()
        if not title:
            raise BitbucketError("Pull request title must not be empty")

    return str(int(pull_request_id)), title


def _nonnegative_int(value: str) -> int:
    """Parse a non-negative decimal integer for argparse."""
    if not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("must be a non-negative decimal integer")
    return int(value)


def _author(value: str) -> str:
    """Reject an empty author filter before fetching the queue."""
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("author must not be empty")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """Run the magpie-bitbucket command line interface."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    config = load_config()

    result = _dispatch(args, config)
    _print_json(result)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="magpie-bitbucket",
        description="Bitbucket Cloud and Data Center bridge for Apache Magpie.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    subparsers.add_parser("auth-check", help="Verify configured Bitbucket repository access.")

    repo_parser = subparsers.add_parser("repo", help="Interact with Bitbucket repositories.")
    repo_subparsers = repo_parser.add_subparsers(dest="repo_action", required=True)
    repo_subparsers.add_parser("get", help="Fetch repository metadata.")
    repo_subparsers.add_parser("restrictions", help="Fetch repository branch restrictions.")

    pipeline_parser = subparsers.add_parser("pipeline", help="Read Bitbucket Cloud pipeline runs.")
    pipeline_subparsers = pipeline_parser.add_subparsers(dest="pipeline_action", required=True)
    pipeline_get = pipeline_subparsers.add_parser("get", help="Fetch a pipeline run by UUID.")
    pipeline_get.add_argument("uuid", help="Pipeline UUID with or without braces.")

    issue_parser = subparsers.add_parser(
        "issue",
        help="Native issue commands (compatibility stubs; Bitbucket Cloud removed its issue tracker).",
    )
    issue_subparsers = issue_parser.add_subparsers(dest="issue_action", required=True)
    issue_subparsers.add_parser(
        "list-open", help="List open issues. Bitbucket Cloud removed its native issue tracker; fails closed."
    )

    issue_get = issue_subparsers.add_parser(
        "get", help="Fetch one issue. Bitbucket Cloud removed its native issue tracker; fails closed."
    )
    issue_get.add_argument("issue_id", help="Issue ID to fetch.")

    issue_comments = issue_subparsers.add_parser(
        "comments",
        help="Fetch issue comments. Bitbucket Cloud removed its native issue tracker; fails closed.",
    )
    issue_comments.add_argument("issue_id", help="Issue ID to fetch comments for.")

    issue_comment = issue_subparsers.add_parser(
        "comment",
        help="Create a comment on an issue. Bitbucket Cloud removed its native issue tracker; fails closed.",
    )
    issue_comment.add_argument(
        "issue_id",
        help="Issue ID to comment on.",
    )
    issue_comment.add_argument(
        "--body-file",
        required=True,
        help="Path to the confirmed comment body.",
    )

    issue_attachments = issue_subparsers.add_parser(
        "attachments",
        help="Fetch issue attachment metadata and links. Bitbucket Cloud removed its native issue tracker; fails closed.",
    )
    issue_attachments.add_argument(
        "issue_id",
        help="Issue ID whose attachment metadata to fetch.",
    )

    pr_parser = subparsers.add_parser("pr", help="Interact with Bitbucket pull requests.")
    pr_subparsers = pr_parser.add_subparsers(dest="pr_action", required=True)
    pr_list = pr_subparsers.add_parser(
        "list-open", help="List open pull requests, most recently updated first."
    )
    pr_list.add_argument("--author", type=_author, help="Match the author's login or Cloud account ID.")
    pr_list.add_argument(
        "--age-days", type=_nonnegative_int, metavar="N", help="Created at least N days ago."
    )
    pr_list.add_argument(
        "--stale-days", type=_nonnegative_int, metavar="N", help="Last updated at least N days ago."
    )

    pr_create = pr_subparsers.add_parser(
        "create",
        help="Create a pull request after caller-side confirmation.",
    )
    pr_create.add_argument(
        "--source",
        required=True,
        help="Source branch in the configured repository.",
    )
    pr_create.add_argument(
        "--target",
        required=True,
        help="Target branch in the configured repository.",
    )
    pr_create.add_argument(
        "--title",
        required=True,
        help="Pull request title.",
    )
    pr_create.add_argument(
        "--body-file",
        help="Optional path to the confirmed pull request description.",
    )

    pr_edit = pr_subparsers.add_parser(
        "edit",
        help="Edit pull-request metadata after caller-side confirmation.",
    )
    pr_edit.add_argument("pull_request_id", help="Pull request ID to edit.")
    pr_edit.add_argument("--title", help="Replacement pull request title.")
    pr_edit.add_argument(
        "--body-file",
        help="Replacement description; an empty or whitespace-only file clears it.",
    )
    pr_edit.add_argument(
        "--expected-version",
        required=True,
        type=_nonnegative_int,
        help="Pull request version the caller read with `pr get` before confirming.",
    )

    pr_get = pr_subparsers.add_parser("get", help="Fetch one pull request.")
    pr_get.add_argument("pull_request_id", help="Pull request ID to fetch.")
    pr_get.add_argument(
        "--proposal",
        action="store_true",
        help="Include the diff, commits and checks, as the change-request `get` operation.",
    )

    pr_commits = pr_subparsers.add_parser("commits", help="Fetch pull request commits.")
    pr_commits.add_argument("pull_request_id", help="Pull request ID to fetch commits for.")

    pr_jira_issues = pr_subparsers.add_parser(
        "jira-issues",
        help="Fetch Jira issues associated with a pull request.",
    )
    pr_jira_issues.add_argument(
        "pull_request_id",
        help="Pull request ID whose linked Jira issues to fetch.",
    )

    pr_diff = pr_subparsers.add_parser("diff", help="Fetch pull request diff.")
    pr_diff.add_argument("pull_request_id", help="Pull request ID to fetch diff for.")

    pr_discussion = pr_subparsers.add_parser("discussion", help="Fetch pull request discussion.")
    pr_discussion.add_argument("pull_request_id", help="Pull request ID to fetch discussion for.")

    pr_comment = pr_subparsers.add_parser(
        "comment",
        help="Create a pull request comment after caller-side confirmation.",
    )
    pr_comment.add_argument(
        "pull_request_id",
        help="Pull request ID to comment on.",
    )
    pr_comment.add_argument(
        "--body-file",
        required=True,
        help="Path to the confirmed comment body.",
    )

    pr_review = pr_subparsers.add_parser(
        "review",
        help="Post a pull request review after caller-side confirmation.",
    )
    pr_review.add_argument(
        "pull_request_id",
        help="Pull request ID to review.",
    )
    pr_review.add_argument(
        "--verdict",
        required=True,
        choices=("comment", "approve", "request-changes"),
        help="Review verdict required by the change-request post_review contract.",
    )
    pr_review.add_argument(
        "--body-file",
        required=True,
        help="Path to the confirmed review body.",
    )

    pr_reviews = pr_subparsers.add_parser("reviews", help="Fetch pull request review-state activity.")
    pr_reviews.add_argument("pull_request_id", help="Pull request ID to fetch review state for.")

    pr_approve = pr_subparsers.add_parser(
        "approve",
        help="Approve a pull request after caller-side confirmation.",
    )
    pr_approve.add_argument(
        "pull_request_id",
        help="Pull request ID to approve.",
    )

    pr_unapprove = pr_subparsers.add_parser(
        "unapprove",
        help="Withdraw pull request approval after caller-side confirmation.",
    )
    pr_unapprove.add_argument(
        "pull_request_id",
        help="Pull request ID whose approval to withdraw.",
    )

    pr_request_changes = pr_subparsers.add_parser(
        "request-changes",
        help="Request changes on a pull request after caller-side confirmation.",
    )
    pr_request_changes.add_argument(
        "pull_request_id",
        help="Pull request ID to request changes on.",
    )

    pr_remove_request_changes = pr_subparsers.add_parser(
        "remove-request-changes",
        help="Remove your change request after caller-side confirmation.",
    )
    pr_remove_request_changes.add_argument(
        "pull_request_id",
        help="Pull request ID whose change request to remove.",
    )

    pr_reject = pr_subparsers.add_parser(
        "reject",
        help="Reject a pull request with a reason after caller-side confirmation.",
    )
    pr_reject.add_argument(
        "pull_request_id",
        help="Pull request ID to reject.",
    )
    pr_reject.add_argument(
        "--reason-file",
        required=True,
        help="Path to the confirmed rejection reason.",
    )

    pr_decline = pr_subparsers.add_parser(
        "decline",
        help="Decline a pull request after caller-side confirmation.",
    )
    pr_decline.add_argument(
        "pull_request_id",
        help="Pull request ID to decline.",
    )

    pr_merge = pr_subparsers.add_parser(
        "merge",
        help="Merge a pull request after caller-side confirmation.",
    )
    pr_merge.add_argument(
        "pull_request_id",
        help="Pull request ID to merge.",
    )
    pr_merge.add_argument(
        "--strategy",
        required=True,
        choices=("merge", "squash", "rebase"),
        help="Merge strategy required by the change-request land contract.",
    )
    pr_merge.add_argument(
        "--expected-source-commit",
        required=True,
        help="Source commit confirmed by the caller before merging.",
    )

    pr_merge_task_status = pr_subparsers.add_parser(
        "merge-task-status",
        help="Fetch one asynchronous Bitbucket Cloud pull-request merge task.",
    )
    pr_merge_task_status.add_argument(
        "pull_request_id",
        help="Pull request ID whose merge task to fetch.",
    )
    pr_merge_task_status.add_argument(
        "task_id",
        help="Merge task ID returned by Bitbucket Cloud.",
    )

    pr_tasks = pr_subparsers.add_parser("tasks", help="List pull request tasks.")
    pr_tasks.add_argument("pull_request_id", help="Pull request ID whose tasks to fetch.")

    pr_task = pr_subparsers.add_parser("task", help="Fetch one pull request task.")
    pr_task.add_argument("pull_request_id", help="Pull request ID containing the task.")
    pr_task.add_argument("task_id", help="Task ID to fetch.")

    pr_merge_checks = pr_subparsers.add_parser("merge-checks", help="Fetch pull request merge-check context.")
    pr_merge_checks.add_argument("pull_request_id", help="Pull request ID to fetch merge-check context for.")

    pr_status = pr_subparsers.add_parser("status", help="Fetch pull request build/status checks.")
    pr_status.add_argument("pull_request_id", help="Pull request ID to fetch status checks for.")

    return parser


def _dispatch(args: argparse.Namespace, config: BitbucketConfig) -> dict[str, Any] | None:
    """Dispatch parsed CLI arguments to the selected backend."""
    backend = _backend(config)

    if args.subcommand == "auth-check":
        raw = backend.get_repository(config)
        return {
            "ok": True,
            "backend": "bitbucket-cloud" if config.kind == "cloud" else "bitbucket-datacenter",
            "repository": normalize.repository(config.kind, raw),
        }

    if args.subcommand == "repo" and args.repo_action == "get":
        raw = backend.get_repository(config)
        return normalize.repository(config.kind, raw)

    if args.subcommand == "repo" and args.repo_action == "restrictions":
        raw = backend.get_repository_restrictions(config)
        return normalize.repository_restrictions(config.kind, raw)

    if args.subcommand == "pipeline" and args.pipeline_action == "get":
        raw = backend.get_pipeline(config, args.uuid)
        return normalize.pipeline(raw)

    if args.subcommand == "issue" and args.issue_action == "list-open":
        raw = backend.list_open_issues(config)
        return normalize.issue_list(config.kind, raw)

    if args.subcommand == "issue" and args.issue_action == "get":
        raw = backend.get_issue(config, args.issue_id)
        return normalize.issue(config.kind, raw)

    if args.subcommand == "issue" and args.issue_action == "comments":
        raw = backend.get_issue_comments(config, args.issue_id)
        return normalize.issue_comments(config.kind, raw)

    if args.subcommand == "issue" and args.issue_action == "comment":
        if config.kind == "cloud":
            # Report the removal, not a body-file error, before touching the file.
            raise cloud.removed_native_issue_tracker()
        body = _read_body_file(args.body_file)
        raw = backend.create_issue_comment(config, args.issue_id, body)
        return normalize.created_issue_comment(config.kind, raw)

    if args.subcommand == "issue" and args.issue_action == "attachments":
        raw = backend.get_issue_attachments(config, args.issue_id)
        return normalize.issue_attachments(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "list-open":
        raw = backend.list_open_pull_requests(config)
        return normalize.pull_request_list(
            config.kind, raw, author=args.author, age_days=args.age_days, stale_days=args.stale_days
        )

    if args.subcommand == "pr" and args.pr_action == "create":
        source, target, title = _validate_pull_request_create(
            args.source,
            args.target,
            args.title,
        )
        description = (
            _read_body_file(
                args.body_file,
                empty_message="Pull request body file must not be empty",
            )
            if args.body_file is not None
            else None
        )
        raw = backend.create_pull_request(
            config,
            source,
            target,
            title,
            description,
        )
        return normalize.created_pull_request(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "edit":
        if config.kind == "cloud":
            # Report the unsupported backend, not a body-file error, before touching the file.
            raise cloud.pull_request_edit_unsupported()
        pr_id, edit_title = _validate_pull_request_edit(
            args.pull_request_id,
            args.title,
            args.body_file,
        )
        description = None
        if args.body_file is not None:
            description = _read_body_file(args.body_file, allow_empty=True)
            if not description.strip():
                # An editor's "empty" file usually holds a newline: treat it as a clear.
                description = ""
        raw = backend.edit_pull_request(config, pr_id, edit_title, description, args.expected_version)
        return normalize.edited_pull_request(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "get":
        if args.proposal:
            return proposal.get_proposal(backend, config, args.pull_request_id)
        raw = backend.get_pull_request(config, args.pull_request_id)
        return normalize.pull_request(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "commits":
        raw = backend.get_pull_request_commits(config, args.pull_request_id)
        return normalize.pull_request_commits(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "jira-issues":
        raw = backend.get_pull_request_jira_issues(
            config,
            args.pull_request_id,
        )
        return normalize.pull_request_jira_issues(
            config.kind,
            raw,
        )

    if args.subcommand == "pr" and args.pr_action == "diff":
        raw = backend.get_pull_request_diff(config, args.pull_request_id)
        return normalize.pull_request_diff(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "discussion":
        raw = backend.get_pull_request_discussion(config, args.pull_request_id)
        return normalize.pull_request_discussion(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "comment":
        body = _read_body_file(args.body_file)
        raw = backend.create_pull_request_comment(
            config,
            args.pull_request_id,
            body,
        )
        return normalize.created_pull_request_comment(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "review":
        body = _read_body_file(args.body_file)
        raw = backend.post_pull_request_review(
            config,
            args.pull_request_id,
            args.verdict,
            body,
        )
        return normalize.posted_pull_request_review(
            config.kind,
            raw,
        )

    if args.subcommand == "pr" and args.pr_action == "reviews":
        raw = backend.get_pull_request_reviews(config, args.pull_request_id)
        return normalize.pull_request_reviews(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "approve":
        raw = backend.approve_pull_request(config, args.pull_request_id)
        return normalize.pull_request_approval(
            config.kind,
            raw,
            approved=True,
        )

    if args.subcommand == "pr" and args.pr_action == "unapprove":
        raw = backend.unapprove_pull_request(config, args.pull_request_id)
        return normalize.pull_request_approval(
            config.kind,
            raw,
            approved=False,
        )

    if args.subcommand == "pr" and args.pr_action == "request-changes":
        raw = backend.request_pull_request_changes(
            config,
            args.pull_request_id,
        )
        return normalize.pull_request_change_request(
            config.kind,
            raw,
            requested=True,
        )

    if args.subcommand == "pr" and args.pr_action == "remove-request-changes":
        raw = backend.remove_pull_request_changes_request(
            config,
            args.pull_request_id,
        )
        return normalize.pull_request_change_request(
            config.kind,
            raw,
            requested=False,
        )

    if args.subcommand == "pr" and args.pr_action == "reject":
        reason = _read_body_file(args.reason_file)
        raw = backend.reject_pull_request(
            config,
            args.pull_request_id,
            reason,
        )
        return normalize.rejected_pull_request(
            config.kind,
            raw,
        )

    if args.subcommand == "pr" and args.pr_action == "decline":
        raw = backend.decline_pull_request(
            config,
            args.pull_request_id,
        )
        return normalize.declined_pull_request(
            config.kind,
            raw,
        )

    if args.subcommand == "pr" and args.pr_action == "merge":
        raw = backend.merge_pull_request(
            config,
            args.pull_request_id,
            args.strategy,
            args.expected_source_commit,
        )
        return normalize.merged_pull_request(
            config.kind,
            raw,
        )

    if args.subcommand == "pr" and args.pr_action == "merge-task-status":
        raw = backend.get_pull_request_merge_task_status(
            config,
            args.pull_request_id,
            args.task_id,
        )
        return normalize.merged_pull_request(
            config.kind,
            raw,
            operation="pull-request-merge-task-status",
        )

    if args.subcommand == "pr" and args.pr_action == "tasks":
        raw = backend.get_pull_request_tasks(config, args.pull_request_id)
        return normalize.pull_request_tasks(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "task":
        raw = backend.get_pull_request_task(config, args.pull_request_id, args.task_id)
        return normalize.pull_request_task(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "merge-checks":
        raw = backend.get_pull_request_merge_checks(config, args.pull_request_id)
        return normalize.pull_request_merge_checks(config.kind, raw)

    if args.subcommand == "pr" and args.pr_action == "status":
        raw = backend.get_pull_request_status(config, args.pull_request_id)
        return normalize.pull_request_status(config.kind, raw)

    msg = "Unsupported command"
    raise ValueError(msg)


def _backend(config: BitbucketConfig) -> Any:
    """Return the module implementing the configured Bitbucket backend."""
    if config.kind == "cloud":
        return cloud
    return datacenter


def _print_json(data: dict[str, Any] | None) -> None:
    """Print JSON output to stdout."""
    print(json.dumps(data, indent=2, sort_keys=True))
