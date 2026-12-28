#!/usr/bin/env magpie-python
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
Commit the working tree's changes through GitHub's API, signed by GitHub.

Why not `git commit` + `git push`: a commit made by a workflow with `git` is
unsigned, and a branch that requires signatures rejects it. Commits created
through its API are signed by GitHub itself and show as **Verified**, with no
key material anywhere in CI.

`createCommitOnBranch` takes file *contents* and nothing else: an existing
file keeps its mode, a new one always becomes a plain `100644` file. So a
change with a new executable, a changed mode or a symlink goes through the REST
Git API instead (tree, commit, then the branch), which takes modes and is
signed by GitHub too when a workflow's token creates the commit. Either way the
tree GitHub made must be the one the working tree has, or this fails.

The real index is left alone and nothing is pushed: the commit is created
server-side on a branch that must already exist.

Usage:

    gh-signed-commit.py --branch <name> --message-file <path> [--repo owner/name]

`--repo` defaults to `GITHUB_REPOSITORY`. The branch's tip must be the commit
that is checked out, so a concurrent push makes the call fail rather than
silently clobber.
"""

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

#: The mutation. `fileChanges` carries whole file contents; GitHub computes the
#: tree, and signs the commit with its own key.
MUTATION = """
mutation ($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) {
    commit {
      url
      tree {
        oid
      }
    }
  }
}
"""


#: Git's mode for a path that is not in a tree.
ABSENT = "000000"
REGULAR = "100644"
EXECUTABLE = "100755"
SUBMODULE = "160000"


class CommitError(RuntimeError):
    """Raised when the working tree or the arguments cannot produce a commit."""


class Change(NamedTuple):
    """One path that differs between `HEAD` and the working tree."""

    path: str
    old_mode: str
    new_mode: str
    blob: str

    @property
    def deleted(self) -> bool:
        return self.new_mode == ABSENT


def split_message(text: str) -> tuple[str, str]:
    """
    Split a commit message into its headline and body.

    The headline is the first line; the body is everything after the blank
    line that follows it. A message with no body yields an empty body, which
    the mutation accepts.
    """
    stripped = text.strip("\n")
    if not stripped.strip():
        raise CommitError("commit message is empty")
    headline, _, body = stripped.partition("\n")
    return headline.strip(), body.lstrip("\n")


def collect_changes(root: Path) -> tuple[str, list[Change]]:
    """
    Return the working tree as a git tree id, and what it changes from `HEAD`.

    The tree is written through a temporary index, so ignored files stay out,
    new directories expand to their files, and the real index is left alone.
    A rename is a deletion and an addition, because neither API has renames.
    """
    with tempfile.TemporaryDirectory() as scratch:
        env = os.environ | {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        _run(["git", "read-tree", "HEAD"], cwd=root, env=env)
        _run(["git", "add", "--all"], cwd=root, env=env)
        tree = _run(["git", "write-tree"], cwd=root, env=env).strip()
    raw = _run(["git", "diff-tree", "-r", "-z", "--no-renames", "--no-abbrev", "HEAD", tree], cwd=root)
    fields = raw.split("\0")[:-1]
    changes = []
    for meta, path in zip(fields[::2], fields[1::2], strict=True):
        old_mode, new_mode, _, blob, _ = meta.removeprefix(":").split()
        if new_mode == SUBMODULE:
            raise CommitError(f"cannot commit the submodule or nested repository {path!r}")
        changes.append(Change(path, old_mode, new_mode, blob))
    return tree, changes


def mutation_keeps_mode(change: Change) -> bool:
    """Whether `createCommitOnBranch` gives this path the mode it has in the working tree."""
    if change.deleted:
        return True
    if change.new_mode == REGULAR:
        return change.old_mode in (ABSENT, REGULAR)
    return change.new_mode == EXECUTABLE and change.old_mode == EXECUTABLE


def read_blob(root: Path, change: Change) -> bytes:
    """Return the content git stores for the path: a symlink's is its target."""
    result = subprocess.run(
        ["git", "cat-file", "blob", change.blob], cwd=root, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise CommitError(f"cannot read {change.path!r}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def build_payload(
    *,
    repo: str,
    branch: str,
    expected_head_oid: str,
    headline: str,
    body: str,
    additions: list[tuple[str, bytes]],
    deletions: list[str],
) -> dict:
    """Build the `gh api graphql --input` document for the mutation."""
    if not additions and not deletions:
        raise CommitError("nothing to commit")
    file_changes: dict[str, list[dict[str, str]]] = {}
    if additions:
        file_changes["additions"] = [
            {"path": path, "contents": base64.b64encode(content).decode("ascii")}
            for path, content in additions
        ]
    if deletions:
        file_changes["deletions"] = [{"path": path} for path in deletions]
    return {
        "query": MUTATION,
        "variables": {
            "input": {
                "branch": {
                    "repositoryNameWithOwner": repo,
                    "branchName": branch,
                },
                "expectedHeadOid": expected_head_oid,
                "message": {"headline": headline, "body": body},
                "fileChanges": file_changes,
            }
        },
    }


def _run(
    args: list[str], *, cwd: Path | None = None, stdin: str | None = None, env: dict[str, str] | None = None
) -> str:
    result = subprocess.run(
        args, cwd=cwd, input=stdin, env=env, capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise CommitError(f"{' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _api(endpoint: str, payload: dict, *, method: str = "POST") -> dict:
    return json.loads(_run(["gh", "api", "-X", method, endpoint, "--input", "-"], stdin=json.dumps(payload)))


def _check_tree(made: str, expected: str) -> None:
    if made != expected:
        raise CommitError(f"GitHub made tree {made}, but the working tree is {expected}")


def commit_through_mutation(
    root: Path, repo: str, branch: str, head: str, message: str, tree: str, changes: list[Change]
) -> str:
    """Commit with `createCommitOnBranch` and return the commit's URL."""
    headline, body = split_message(message)
    payload = build_payload(
        repo=repo,
        branch=branch,
        expected_head_oid=head,
        headline=headline,
        body=body,
        additions=[(c.path, read_blob(root, c)) for c in changes if not c.deleted],
        deletions=[c.path for c in changes if c.deleted],
    )
    commit = _api("graphql", payload)["data"]["createCommitOnBranch"]["commit"]
    _check_tree(commit["tree"]["oid"], tree)
    return commit["url"]


def commit_through_git_api(
    root: Path, repo: str, branch: str, head: str, message: str, tree: str, changes: list[Change]
) -> str:
    """
    Commit with the REST Git API, which takes file modes, and return the commit's URL.

    The branch moves last, and only forward: a tree that differs, a commit
    GitHub did not sign or a concurrent push leaves it where it was.
    """
    entries: list[dict[str, str | None]] = []
    for change in changes:
        entry: dict[str, str | None] = {"path": change.path, "type": "blob"}
        if change.deleted:
            entry |= {"mode": change.old_mode, "sha": None}
        else:
            entry["mode"] = change.new_mode
            content = read_blob(root, change)
            try:
                # In the tree call itself: one request, however many files.
                entry["content"] = content.decode("utf-8")
            except UnicodeDecodeError:
                blob = {"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"}
                entry["sha"] = _api(f"repos/{repo}/git/blobs", blob)["sha"]
        entries.append(entry)
    base_tree = _run(["git", "rev-parse", "HEAD^{tree}"], cwd=root).strip()
    made = _api(f"repos/{repo}/git/trees", {"base_tree": base_tree, "tree": entries})
    _check_tree(made["sha"], tree)
    headline, body = split_message(message)
    # No author or committer: GitHub signs a bot's commit only without them.
    commit = _api(
        f"repos/{repo}/git/commits",
        {"message": f"{headline}\n\n{body}".strip(), "tree": tree, "parents": [head]},
    )
    if not commit["verification"]["verified"]:
        raise CommitError(f"GitHub did not sign {commit['sha']}: {commit['verification']['reason']}")
    _api(f"repos/{repo}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": False}, method="PATCH")
    return commit["html_url"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branch", required=True, help="branch to commit onto; must already exist")
    parser.add_argument("--message-file", required=True, type=Path, help="commit message file")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), help="owner/name")
    parser.add_argument(
        "--expected-head-oid",
        help=(
            "commit the branch must still point at; the mutation fails if it has moved. "
            "Defaults to whatever the branch points at right now, which is a weaker "
            "guarantee — pass the sha the work was based on where you have it."
        ),
    )
    args = parser.parse_args(argv)

    if not args.repo:
        parser.error("--repo is required when GITHUB_REPOSITORY is unset")

    root = Path(_run(["git", "rev-parse", "--show-toplevel"]).strip())
    message = args.message_file.read_text(encoding="utf-8")
    split_message(message)
    tree, changes = collect_changes(root)
    if not changes:
        print("gh-signed-commit: working tree is clean; nothing to commit")
        return 0

    tip = args.expected_head_oid or _run(
        ["gh", "api", f"repos/{args.repo}/git/ref/heads/{args.branch}", "--jq", ".object.sha"]
    )
    head = _run(["git", "rev-parse", "HEAD"], cwd=root).strip()
    if tip.strip() != head:
        raise CommitError(f"{args.branch} is at {tip.strip()}, but {head} is checked out")
    commit = (
        commit_through_mutation
        if all(mutation_keeps_mode(change) for change in changes)
        else commit_through_git_api
    )
    print(commit(root, args.repo, args.branch, head, message, tree, changes))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CommitError as exc:
        print(f"gh-signed-commit: {exc}", file=sys.stderr)
        sys.exit(1)
