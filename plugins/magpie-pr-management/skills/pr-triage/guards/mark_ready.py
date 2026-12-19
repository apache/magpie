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

"""pr-management-triage mark-ready guard (skill-contributed).

Deterministically enforces Golden rule 1b: never add the "ready for maintainer
review" label while the PR head SHA still has GitHub Actions runs awaiting
approval (the real CI has not run yet). The label is added through the vetted
`pr-add-label` operation, so the rule is read from that call as well as from the
`gh pr edit --add-label` it runs.

The operation names no repository — it writes to the one the policy's
`[repos] upstream` names — so the guard resolves the target from that same
policy (`ctx.vetted_policy`), never from the checkout. The two differ whenever
the operator triages another project from their own checkout, and reading the
wrong repository reports the wrong PR as clean. The policy is found the way the
write entry point finds it: a `--policy-from` directory is authorised against
the operator's own `operator-git.toml` before anything inside it is read, the
committed policy takes precedence over a personal layer, and a policy adopted
through `--policy-from` must be for an upstream that lists that checkout.

Fails **closed** when the target or the check cannot be established: a label
added on an unchecked head is the very thing the rule forbids, so the write
stops with the reason rather than passing. `MAGPIE_ALLOW_MARK_READY=1` stays
the explicit human override.

Discovered by the agent-guard PreToolUse dispatcher; import-free (uses ``ctx``).
"""

TRIGGERS = ["gh", "vetted-op:pr-add-label"]


def _policy(ctx):
    """The policy the write reads, with an unreadable one reported, never raised.

    The dispatcher skips a contributed guard that raises, which would let the
    write through — the one outcome rule 1b must not have here. A resolution
    failure is turned into the ``error`` the deny reason quotes.
    """
    if ctx.cwd is None:
        return {"error": "the directory it runs in is unknown (an earlier `cd` the guard cannot follow)"}
    try:
        return ctx.vetted_policy() or {}
    except Exception as exc:
        return {"error": f"reading the policy raised {exc.__class__.__name__}: {exc}"}


def _ready_add(ctx):
    """``(PR selector, repository or None, spelling, policy)`` when this command
    adds the ready label, else None.

    The triage actions add the label through the vetted `pr-add-label` operation,
    which runs the same ``gh pr edit --add-label``; both spellings are read here,
    so moving the write into the operation does not move it out of the guard.
    """
    if ctx.gh_subcommand() == ("pr", "edit"):
        # gh accepts the flag repeatedly, each value a CSV list ("a,b" or 'a,"b"').
        values = [value.replace('"', "") for value in ctx.opts("", "--add-label")]
        labels = [label.strip().lower() for value in values for label in value.split(",")]
        if ctx.ready_label.strip().lower() not in labels:
            return None
        return ctx.positional_after("edit"), ctx.opt("-R", "--repo"), "gh", None
    call = ctx.vetted_op()
    if call is None or call[0] != "pr-add-label":
        return None
    arguments = call[1]
    if len(arguments) < 2:
        return None
    number, label = arguments[0], arguments[1]
    if not number or label.strip().lower() != ctx.ready_label.strip().lower():
        return None
    policy = _policy(ctx)
    upstream = policy.get("upstream_repo")
    return number, upstream if isinstance(upstream, str) else None, "vetted", policy


def _target_unknown(spelling, policy):
    """Why the write's repository is not known, in the operator's terms."""
    if spelling == "vetted":
        detail = policy.get("error") if isinstance(policy, dict) else None
        return (
            "agent-guard[mark-ready]: cannot tell which repository this vetted label write "
            f"targets — {detail or 'the policy names no [repos] upstream'}. `pr-add-label` "
            "writes to the policy's upstream, so that repository's PR head cannot be checked "
            "here. Nothing was labelled: fix what the message names (the policy, or the "
            "operator's checkout list) and retry. Override: MAGPIE_ALLOW_MARK_READY=1."
        )
    return (
        "agent-guard[mark-ready]: the repository this command writes to is unknown (`gh` "
        "could not resolve it, or a `cd` or environment change earlier on the line may "
        "repoint it), so the PR head and its workflow-approval state cannot be checked. Nothing was "
        "labelled: name it with `--repo OWNER/REPO` (or fix the checkout's default remote) "
        "and retry. Override: MAGPIE_ALLOW_MARK_READY=1."
    )


def guard(ctx):
    added = _ready_add(ctx)
    if added is None:
        return None
    ready = ctx.ready_label
    if ctx.override("MAGPIE_ALLOW_MARK_READY"):
        return None

    target, repo, spelling, policy = added
    if spelling == "gh" and not repo and ctx.cwd is not None and not ctx.repository_redirected:
        # `gh pr edit <N>` without `--repo` writes to the checkout's default
        # repository, which `gh repo view` reports for the same working
        # directory: the resolution gh itself makes, not a guess. With the
        # directory unknown, or an environment that may repoint gh, it is one.
        repo = ctx.run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"])
    if not repo:
        return _target_unknown(spelling, policy)

    if not target and not ctx.opt("-R", "--repo"):
        # `gh pr edit` without a number edits the current branch's pull request;
        # `gh pr view` picks the same one.
        target = ctx.run(["gh", "pr", "view", "--json", "number", "--jq", ".number"])
    if not target:
        return (
            "agent-guard[mark-ready]: cannot tell which pull request this command labels, so its "
            "workflow-approval state cannot be checked. Nothing was labelled: name the pull request "
            "number and retry. Override: MAGPIE_ALLOW_MARK_READY=1."
        )

    head = ctx.run(
        ["gh", "pr", "view", target, "--repo", repo, "--json", "headRefOid", "--jq", ".headRefOid"]
    )
    if not head:
        return (
            f"agent-guard[mark-ready]: cannot read the head SHA of PR #{target} in {repo}, so "
            "whether its real CI has run is unknown. Nothing was labelled: check `gh auth` and "
            "network access, then retry. Override: MAGPIE_ALLOW_MARK_READY=1."
        )

    pending = ctx.run(
        [
            "gh",
            "api",
            f"repos/{repo}/actions/runs?head_sha={head}&per_page=20",
            "--jq",
            '[.workflow_runs[] | select(.conclusion == "action_required")] | length',
        ]
    )
    if not pending or not pending.isdigit():
        return (
            f"agent-guard[mark-ready]: cannot read the GitHub Actions runs of {repo} at head "
            f"{head[:7]}, so whether they await approval is unknown. Nothing was labelled: "
            "check `gh auth` and network access, then retry. Override: MAGPIE_ALLOW_MARK_READY=1."
        )
    if int(pending) > 0:
        return (
            f"agent-guard[mark-ready]: PR has {pending} GitHub Actions run(s) awaiting "
            f"approval at head {head[:7]} in {repo}; adding '{ready}' now is premature "
            "(Golden rule 1b) — the real CI has not run. Approve/await the workflow first. "
            "Override: MAGPIE_ALLOW_MARK_READY=1."
        )
    return None
