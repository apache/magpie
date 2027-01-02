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
`gh pr edit --add-label` it runs. Two more commands label a pull request and are
read too: `gh issue edit --add-label`, which takes pull request numbers, and a
`gh api` write to an issue or its labels. A number that is an issue passes.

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

import re
import urllib.parse

TRIGGERS = ["gh", "vetted-op:pr-add-label"]

_NUMBER_RE = re.compile(r"#?([0-9]+)")
_URL_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([^/]+/[^/#?]+)/(?:pull|issues)/([0-9]+)(?:[/#?].*)?", re.IGNORECASE
)
# A repository as `--repo` takes it, on github.com only.
_REPO_RE = re.compile(
    r"(?:(?:https?://)?(?:www\.)?github\.com/)?([A-Za-z0-9_-]+/(?!\.{1,2}/?$)[A-Za-z0-9._-]+)/?",
    re.IGNORECASE,
)
# The REST endpoints that add labels: an issue's labels, or the issue itself.
_API_RE = re.compile(r"(?:repos/([^/]+/[^/]+)|repositories/[^/]+)/issues/([^/]+)(/labels)?", re.IGNORECASE)
_API_HOST_RE = re.compile(r"^(?:https?://[^/]+/+(?:api/v3/+)?|/+)", re.IGNORECASE)


def _policy(ctx):
    """The policy the write reads, with an unreadable one reported, never raised.

    The dispatcher refuses a command whose guard raises, but can only name the
    guard; an engine from before 0.9.0 skips the guard instead. A resolution
    failure is turned into the ``error`` the deny reason quotes.
    """
    if ctx.cwd is None:
        return {"error": "the directory it runs in is unknown (an earlier `cd` the guard cannot follow)"}
    try:
        return ctx.vetted_policy() or {}
    except Exception as exc:
        return {"error": f"reading the policy raised {exc.__class__.__name__}: {exc}"}


def _is_ready(ctx, label):
    return label.strip().lower() == ctx.ready_label.strip().lower()


def _api_adds(ctx):
    """:func:`_ready_adds` for a ``gh api`` call."""
    read_endpoint = getattr(ctx, "gh_api_endpoint", None)
    posted = ctx.gh_api_posted_text() if read_endpoint is not None else None
    if posted is None:
        return []
    texts, readable = posted
    adds = any(_is_ready(ctx, text) for text in texts)
    endpoint = read_endpoint() if read_endpoint is not None else None
    path = urllib.parse.unquote((endpoint or "").split("?", 1)[0].split("#", 1)[0])
    path = _API_HOST_RE.sub("", path, count=1).rstrip("/")
    match = _API_RE.fullmatch(path)
    if match is None or ".." in path.split("/"):
        # an endpoint the shell or `gh` still has to complete may be a pull request's
        unknown = endpoint is None or ".." in path.split("/") or any(c in path for c in "$`")
        return [(None, "", "api", None)] if adds and unknown else []
    repo, number, labels = match.groups()
    if not adds and (readable or not labels):
        return []
    if repo is None or any(c in repo for c in "$`"):
        repo = ""
    elif "{" in repo:
        repo = None  # `{owner}/{repo}`: the checkout's own, as `gh` fills it in
    return [(number, repo, "api", None)]


def _ready_adds(ctx):
    """``(selector, repository, spelling, policy)`` of every pull request or issue
    this command adds the ready label to.

    The repository is the one the command names, None for the checkout's default
    and ``""`` for one that cannot be told. The triage actions add the label
    through the vetted `pr-add-label` operation, which runs the same
    ``gh pr edit --add-label``; both spellings are read here, so moving the write
    into the operation does not move it out of the guard.
    """
    sub = ctx.gh_subcommand()
    if sub is not None and sub[0] == "api":
        return _api_adds(ctx)
    if sub in (("pr", "edit"), ("issue", "edit")):
        # gh accepts the flag repeatedly, each value a CSV list ("a,b" or 'a,"b"').
        values = [value.replace('"', "") for value in ctx.opts("", "--add-label")]
        if not any(_is_ready(ctx, label) for value in values for label in value.split(",")):
            return []
        repo = ctx.opt("-R", "--repo")
        if sub[0] == "pr":
            return [(ctx.positional_after("edit"), repo, "gh", None)]
        several = getattr(ctx, "positionals_after", None)
        targets = several("edit") if several is not None else [ctx.positional_after("edit") or ""]
        # The value of a flag this engine does not know reads as a target; one
        # that is no number, URL or expansion is nothing `gh` can edit.
        return [
            (target, repo, "issue", None)
            for target in targets
            if _NUMBER_RE.fullmatch(target) or "://" in target or any(c in target for c in "$`*?[{")
        ]
    call = ctx.vetted_op()
    if call is None or call[0] != "pr-add-label":
        return []
    arguments = call[1]
    if len(arguments) < 2:
        return []
    number, label = arguments[0], arguments[1]
    if not number or not _is_ready(ctx, label):
        return []
    policy = _policy(ctx)
    upstream = policy.get("upstream_repo")
    return [(number, upstream if isinstance(upstream, str) else None, "vetted", policy)]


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
        "could not resolve the repository, or a `cd` or environment change earlier on the line may "
        "repoint it), so the PR head and its workflow-approval state cannot be checked. Nothing was "
        "labelled: name it with `--repo OWNER/REPO` (or fix the checkout's default remote) "
        "and retry. Override: MAGPIE_ALLOW_MARK_READY=1."
    )


def guard(ctx):
    adds = _ready_adds(ctx)
    if not adds or ctx.override("MAGPIE_ALLOW_MARK_READY"):
        return None
    for added in adds:
        reason = _check(ctx, *added)
        if reason:
            return reason
    return None


def _github_repo(repo):
    """``repo`` as a plain ``owner/name`` on github.com, or ``""``.

    The lookups run before the command is approved, so a repository is never
    passed on as the command spells it."""
    named = _REPO_RE.fullmatch(repo)
    return named.group(1) if named else ""


def _check(ctx, target, repo, spelling, policy):
    """The refusal for one pull request the label would go on, or None."""
    ready = ctx.ready_label
    if repo:
        repo = _github_repo(repo)
        if not repo:
            return _target_unknown(spelling, policy)
    if spelling != "vetted" and target and "://" in target:
        # `gh` writes to the repository of the URL, whatever `--repo` says.
        url = _URL_RE.fullmatch(target)
        if url is None:
            return _target_unknown(spelling, policy)
        if repo and repo.lower() != url.group(1).lower():
            return (
                f"agent-guard[mark-ready]: this command names {url.group(1)} in the URL and {repo} in "
                "`--repo`, so which pull request it labels is not certain. Nothing was labelled: "
                "name the repository once and retry. Override: MAGPIE_ALLOW_MARK_READY=1."
            )
        repo, target = _github_repo(url.group(1)), url.group(2)
    if spelling in ("gh", "issue", "api") and repo is None:
        if ctx.cwd is None or ctx.repository_redirected:
            return _target_unknown(spelling, policy)
        # `gh pr edit <N>` without `--repo` writes to the checkout's default
        # repository, which `gh repo view` reports for the same working
        # directory: the resolution gh itself makes, not a guess. With the
        # directory unknown or redirected, it is not safe to infer.
        repo = ctx.run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"])
    if not repo:
        return _target_unknown(spelling, policy)

    if spelling in ("issue", "api"):
        number = _NUMBER_RE.fullmatch(target or "")
        target = number.group(1) if number else None
        if target:
            is_pull = ctx.run(["gh", "api", f"repos/{repo}/issues/{target}", "--jq", ".pull_request != null"])
            if is_pull == "false":
                return None  # an issue has no head to check
    if not target and spelling == "gh" and not ctx.opt("-R", "--repo"):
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
