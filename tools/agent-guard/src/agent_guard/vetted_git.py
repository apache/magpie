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
"""The ``vetted-git-redirect`` check: a plain branch-moving ``git`` command the
harness would run inside its sandbox is asked about, naming the
``vetted-op-git`` operation that does the same outside it.

A harness sandbox keeps some files read-only, such as the harness's own
settings, hooks and skills. A rebase, merge, pull, switch or branch checkout
whose new commit changes one of them fails half-way: git has already
rewritten the rest of the working tree, and HEAD and the index stay behind.
`vetted-op-git` runs the same moves outside the sandbox, so the guard names
it before the plain command runs.

Only the harness knows whether it runs a line inside its sandbox and what
that sandbox keeps read-only, so its adapter passes both to `evaluate` as a
:class:`Sandbox`; a harness that passes none never gets this ask.
"""

import os
from collections.abc import Callable, Collection
from pathlib import Path
from typing import NamedTuple

from . import (
    Segment,
    _argument_indices,
    _git_start_dir,
    _run,
    find_repo_root,
    git_subcommand_index,
    guarded_head,
    policy_source,
    split_segments,
)
from .layers import main_worktree, personal_layers

VETTED_GIT_OVERRIDE = "MAGPIE_ALLOW_SANDBOXED_GIT"
VETTED_GIT_LAUNCH = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller <skill>"
#: Options that act on a rebase / merge already under way, not start one.
_GIT_IN_PROGRESS = {
    "rebase": frozenset({"--abort", "--quit", "--continue", "--skip", "--edit-todo", "--show-current-patch"}),
    "merge": frozenset({"--abort", "--quit", "--continue"}),
}
_GIT_HELP = frozenset({"-h", "--help"})
_SWITCH_CREATE = frozenset({"-c", "-C", "--create", "--force-create", "--orphan"})
_CHECKOUT_CREATE = frozenset({"-b", "-B", "--orphan"})
#: `git checkout` forms that restore files, never move HEAD.
_CHECKOUT_RESTORE = frozenset({"-p", "--patch"})
_CHECKOUT_VALUE_OPTIONS = frozenset({"-b", "-B", "--orphan", "--pathspec-from-file"})


class Sandbox(NamedTuple):
    """What an adapter tells the engine about the sandbox its harness runs commands in."""

    #: Whether the harness runs this command line inside the sandbox.
    runs_inside: Callable[[str], bool]
    #: What the sandbox keeps read-only, as a phrase for the agent: "the harness files (…)".
    read_only: str


def _approved_git_policy(root: Path, home: Path) -> bool:
    """Whether `vetted-op-git` would act on the policy discovered from ``root``, with `[git]` values.

    The policy is found the way the dispatcher finds it (`policy_source.discover_optional`:
    the committed layer, then a protected personal layer) and must be, byte for byte,
    the checkout's own approved copy in `~/.config/apache-magpie/vetted-ops/`, as the
    write entry points require (`policy_source.is_approved`): an unapproved policy makes every
    vetted operation refuse, so naming one would send the agent to a command that
    fails too. It must also give git operations values: a `[git]` table, or the
    operator's own `operator-git.toml` table for its upstream. Anything missing,
    unreadable or tampered with counts as no: this guard only advises.
    """
    ps = policy_source
    if ps is None:
        return False
    try:
        found = ps.discover_optional(root, personal_layers(root))
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False
    if found is None:
        return False
    data = found[1]
    approved = ps.approved_dir(home)
    checkout = ps.checkout_root(root, main_worktree=main_worktree)
    if not ps.is_approved(data, approved, checkout):
        return False
    try:
        raw = ps.parse_toml(data, "the vetted-ops policy")
        if isinstance(raw.get("git"), dict):
            return True
        upstream = ps.upstream_of(raw)
        table = ps.read_regular_file(approved / ps.OPERATOR_GIT_FILE)
        if table is None:
            return False
        return isinstance(ps.parse_toml(table, ps.OPERATOR_GIT_FILE).get(upstream), dict)
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False


def _checkout_target(
    argv: list[str], idx: int, cwd: str | None, redirections: Collection[int] | None = None
) -> str | None:
    """`create` or `switch` for a `git checkout` that moves HEAD, None for a file restore."""
    rest = [argv[k] for k in _argument_indices(argv, redirections) if k > idx]
    if "--" in rest or any(t in _CHECKOUT_RESTORE or t.startswith("--pathspec-from-file") for t in rest):
        return None
    if any(t in _CHECKOUT_CREATE for t in rest):
        return "create"
    positionals: list[str] = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _CHECKOUT_VALUE_OPTIONS:
            i += 2
            continue
        if not tok.startswith("-") or tok == "-":
            positionals.append(tok)
        i += 1
    if "--detach" in rest and len(positionals) <= 1:
        return "switch"
    if len(positionals) != 1:
        return None  # nothing to switch to, or `<tree-ish> <path>…`: a file restore
    target = positionals[0]
    if target == "-":
        return "switch"
    # One word is a branch or commit when git resolves it as one, else a path.
    start = str(_git_start_dir(argv, idx, cwd, redirections))
    if _run(["git", "rev-parse", "--verify", "--quiet", f"{target}^{{commit}}"], cwd=start):
        return "switch"
    return None


def _vetted_git_op(seg: Segment, cwd: str | None) -> tuple[str, str] | None:
    """The plain command ``seg`` runs and the vetted operation to use instead, or None."""
    idx = git_subcommand_index(seg.argv, seg.redirections)
    if idx is None:
        return None
    sub = seg.argv[idx]
    rest = seg.argv[idx + 1 :]
    if any(t in _GIT_HELP for t in rest):
        return None
    if sub in _GIT_IN_PROGRESS and any(t in _GIT_IN_PROGRESS[sub] for t in rest):
        return None
    if sub == "rebase":
        return (
            "git rebase",
            (
                "`git-rebase <worktree> <onto> <expected>` (`onto` a full SHA on upstream's `pr_base`, "
                "`expected` the branch's current full SHA; finish a conflicting one with `git-cherry-pick`)"
            ),
        )
    if sub == "merge":
        return (
            "git merge",
            (
                "`git-merge-upstream <worktree> <onto> <expected> <pr>` to merge upstream's `pr_base` "
                "into a topic branch (`pr` a pull request number, or `none` for your own branch)"
            ),
        )
    if sub == "pull":
        return (
            "git pull",
            (
                "`git-fetch <checkout> <branch>` and then `git-rebase <worktree> <onto> <expected>` for a topic "
                "branch, or `git-worktree-sync <worktree> <commit>` to move a clean worktree to the fetched commit"
            ),
        )
    if sub == "switch":
        if any(t in _SWITCH_CREATE for t in rest):
            return (
                "git switch -c",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if not [t for t in rest if not t.startswith("-") or t == "-"]:
            return None  # `git switch` alone switches nothing
        return "git switch", "`git-switch <worktree> <branch>`"
    if sub == "checkout":
        kind = _checkout_target(seg.argv, idx, cwd, seg.redirections)
        if kind == "create":
            return (
                "git checkout -b",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if kind == "switch":
            return "git checkout <branch>", "`git-switch <worktree> <branch>`"
    return None


def vetted_git_ask(
    command: str,
    cwd: str | None,
    sandbox: Sandbox,
    *,
    home: str | None = None,
) -> str | None:
    """A reason to confirm a plain branch-moving `git` command the harness would run sandboxed, or None.

    ``sandbox.runs_inside`` is the harness's own answer to whether it runs
    ``command`` inside its sandbox; it is consulted only once the line holds
    such a command. It asks only when that answer is yes and the project's vetted-ops
    policy is approved and configures git operations, so the vetted operation
    it names is one that can run here.
    """
    found: list[tuple[Segment, str, str, str]] = []
    line_cwd = cwd or str(Path.cwd())
    for seg in split_segments(command, cwd=line_cwd):
        if not seg.argv or guarded_head(seg.argv) != "git":
            continue
        # Each command's own directory, after any `cd` earlier on the line;
        # the check only asks, so an unknown one falls back to the line's.
        seg_cwd = seg.cwd if seg.cwd is not None else line_cwd
        op = _vetted_git_op(seg, seg_cwd)
        if op is not None and not seg.override(VETTED_GIT_OVERRIDE):
            found.append((seg, seg_cwd, *op))
    if not found or not sandbox.runs_inside(command):
        return None
    root_home = Path(home or os.path.expanduser("~"))
    for seg, seg_cwd, plain, vetted in found:
        idx = git_subcommand_index(seg.argv, seg.redirections)
        start = _git_start_dir(seg.argv, idx, seg_cwd, seg.redirections) if idx is not None else Path(seg_cwd)
        root = find_repo_root(start)
        if root is None or not _approved_git_policy(root, root_home):
            continue
        return (
            f"agent-guard[vetted-git-redirect]: `{plain}` would run inside the sandbox, which keeps "
            f"{sandbox.read_only} read-only. "
            "If the new commit changes one of them, git fails half-way and leaves the working tree out of "
            "step with HEAD and the index. Use the vetted operation instead, which runs outside the sandbox: "
            f"`{VETTED_GIT_LAUNCH} …` with {vetted}; `vetted-op-git list-ops` lists them all. "
            "Confirm the plain command only if none of them differs between the two commits. "
            f"Override: {VETTED_GIT_OVERRIDE}=1."
        )
    return None
