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
"""pr-management-triage mention guard (skill-contributed).

Deterministically enforces author-only notification (Golden rule 12) on what
`pr-management-triage` posts, and on nothing else. A body is triage's when it
carries a triage marker: the `<!-- pr-triage-fold: … -->` block of a folded
note, or the `<!-- pr-triage -->` line every triage comment opens with. Reviews,
comments and API calls from any other skill carry neither and pass untouched:
those skills mention people on purpose.

On a triage body, the PR author is the only login it may @-mention. This applies
identically to the folded triage note (`gh pr edit --body` / `--body-file`) and
to author-directed comments (`pr-comment`, `gh pr/issue comment`) — in both, the author's
@-mention is permitted (it is the intended "your move" signal) and any other
@-mention (a maintainer: operator, reviewer, CODEOWNER, team) is blocked.
Text a non-GET `gh api` call sends that carries a triage marker may @-mention
nobody, not even the author.

Three exceptions lift the block: an explicit ``MAGPIE_ALLOW_MENTIONS=1`` override
(a deliberate one-off, requested by the operator); the operator commenting on
their **own** PR/issue — when the target's author is the authenticated ``gh``
user, mentioning maintainers is a legitimate self-directed nudge to one's own
reviewers, not the drive-by maintainer spam this guard exists to stop; and the
handles in `mention_allowlist` of `.apache-magpie-overrides/pr-management-config.md`
*as GitHub serves it from the target repository's default branch* — the same
key every `pr-management` renderer honours. Only a reviewed, merged change can
put a handle there; a local edit, commit or scratch repository cannot.
Otherwise maintainer handles must be backtick-quoted so they never notify.

A body the guard cannot read (stdin, an unreadable file) is refused, whichever
skill posts it: the guard cannot tell whether it is triage's. Every skill posts
from a readable file, so this costs a legitimate post nothing.

Discovered by
the agent-guard PreToolUse dispatcher from a guards.d directory — see
tools/agent-guard for the engine and the GuardContext API. Uses only ``ctx``
and the stdlib.
"""

import re

TRIGGERS = ["gh", "vetted-op:pr-comment"]

_URL_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([^/]+/[^/#?]+)/(?:pull|issues)/([0-9]+)(?:[/#?].*)?", re.IGNORECASE
)
# A repository as `--repo` takes it, on github.com only.
_REPO_RE = re.compile(
    r"(?:(?:https?://)?(?:www\.)?github\.com/)?([A-Za-z0-9_-]+/(?!\.{1,2}/?$)[A-Za-z0-9._-]+)/?",
    re.IGNORECASE,
)

UNREADABLE = "\x00UNREADABLE_BODY_FILE\x00"
# The markers triage's renderer writes, compared with all whitespace removed.
TRIAGE_MARKERS = ("<!--pr-triage-->", "<!--pr-triage-fold:")


def _is_triage(text):
    """Whether ``text`` is a body `pr-management-triage` rendered."""
    flat = "".join(text.split())
    return any(marker in flat for marker in TRIAGE_MARKERS)


def _uninspectable(what):
    return (
        f"agent-guard[mention]: the text of this {what} cannot be inspected (read from stdin, or an "
        "unreadable file or one this line may write first), so the guard cannot tell whether it is a "
        "triage body that @-mentions a maintainer. Write the file in a command of its own, or override with MAGPIE_ALLOW_MENTIONS=1 for a "
        "deliberate exception."
    )


def _nobody(what, mentions):
    return (
        f"agent-guard[mention]: {what} may not @-mention anyone; refusing to notify {mentions}. "
        "Reference them as backticked `login` (no @), or override with MAGPIE_ALLOW_MENTIONS=1 "
        "for a deliberate exception."
    )


def _mention_handle(login):
    """The handle that @-mentions ``login``, lowercased.

    ``gh pr/issue view --json author`` reports a GitHub App author as
    ``app/<slug>`` and the REST API as ``<slug>[bot]``; either way the App is
    @-mentioned as ``@<slug>`` (``@dependabot rebase``). User logins contain
    neither ``/`` nor ``[``, so they pass through unchanged.
    """
    handle = login.strip().lower()
    handle = handle.removeprefix("app/")
    return handle.removesuffix("[bot]")


def _allowlist(ctx):
    """Handles the project lets every surface keep live: the committed `mention_allowlist`."""
    values = ctx.committed_config_values("pr-management-config.md", "mention_allowlist")
    return {v.strip().lstrip("@").lower() for v in values if v.strip()}


def guard(ctx):
    call = ctx.vetted_op()
    if call and call[0] == "pr-comment":
        if ctx.vetted_dry_run() or ctx.override("MAGPIE_ALLOW_MENTIONS"):
            return None
        body = ctx.vetted_comment_body()
        repo = ctx.target_repo()
        if body is None or not repo:
            return _uninspectable("vetted PR comment")
        return _check_post(ctx, body, "pr", call[1][0], ["--repo", repo], False)

    # Anything a non-GET `gh api` call sends, whatever the endpoint, when it is
    # a triage body. No author exemption here.
    api = ctx.gh_api_posted_text()
    if api is not None:
        if ctx.override("MAGPIE_ALLOW_MENTIONS"):
            return None
        texts, readable = api
        if not readable:
            return _uninspectable("API call")
        triage = [text for text in texts if _is_triage(text)]
        if not triage:
            return None
        mentions = sorted({m for text in triage for m in ctx.mentions(text)} - _allowlist(ctx))
        return _nobody("triage text sent by `gh api`", mentions) if mentions else None

    sub = ctx.gh_subcommand()
    if sub is None:
        return None
    group, name = sub
    is_pr_body_edit = (
        group == "pr"
        and name == "edit"
        and (ctx.opt("-b", "--body") is not None or ctx.opt("-F", "--body-file") is not None)
    )
    is_comment = (group == "pr" and name == "comment") or (group == "issue" and name == "comment")
    if not (is_pr_body_edit or is_comment):
        return None

    if ctx.override("MAGPIE_ALLOW_MENTIONS"):
        return None
    body = ctx.gh_body(read_files=True)
    if ctx.opt("-F", "--body-file") == "-" or UNREADABLE in body:
        return _uninspectable("folded triage note" if is_pr_body_edit else "comment")
    target = ctx.positional_after("edit" if is_pr_body_edit else name)
    return _check_post(ctx, body, group, target, ctx.repo_flag(), is_pr_body_edit)


def _lookup_target(target, repo_flag):
    """The arguments that name ``target`` for the author lookup, or None.

    The lookup runs before the command is approved, so a URL or a ``--repo``
    value is never passed on as the command spells it: only a github.com
    repository is looked up, by its plain ``owner/name``."""
    repo = repo_flag[1] if repo_flag else None
    if "://" in target:
        # `gh` reads the repository from the URL, whatever `--repo` says.
        url = _URL_RE.fullmatch(target)
        if url is None:
            return None
        repo, target = url.groups()
    if repo is None:
        return [target]
    named = _REPO_RE.fullmatch(repo)
    return [target, "--repo", named.group(1)] if named else None


def _check_post(ctx, body, view, target, repo_flag, is_pr_body_edit):
    if not _is_triage(body):
        return None
    mentions = ctx.mentions(body)
    if not set(mentions) - _allowlist(ctx):
        return None

    # Both channels share one rule: only the PR/issue author may be @-mentioned.
    # Resolve the author from the target PR/issue number.
    author = None
    lookup = _lookup_target(target, repo_flag) if target else None
    named = bool(repo_flag) or (target or "").lower().startswith(("https://", "http://"))
    # Without `--repo` or a URL, `gh` resolves the number in the command's
    # working directory. If that directory is unknown or was redirected, the
    # author may be from another PR and is unverifiable.
    if lookup and (named or (ctx.cwd is not None and not ctx.repository_redirected)):
        author = ctx.run(["gh", view, "view", *lookup, "--json", "author", "--jq", ".author.login"])
    surface = "folded triage note" if is_pr_body_edit else "triage comment"
    if not author:
        return (
            f"agent-guard[mention]: this {surface} @-mentions "
            f"{sorted(set(mentions))} but the PR/issue author could not be verified, "
            "so the guard cannot confirm they are not a maintainer. Re-run once the "
            "author is known (name the repository with `--repo`), drop the @-mentions (use backticked `login`), or override "
            "with MAGPIE_ALLOW_MENTIONS=1 if the mention is intentional."
        )
    # Operator's own PR/issue: when the target's author is the authenticated gh
    # user, mentioning maintainers is a self-directed nudge to one's own reviewers
    # (legitimate), not the drive-by maintainer spam this guard blocks. Resolution
    # failing falls through to the normal author-only rule (safe default).
    operator = ctx.run(["gh", "api", "user", "--jq", ".login"])
    if operator and operator.lower() == author.lower():
        return None
    author_handle = _mention_handle(author)
    offenders = sorted({m for m in mentions if m != author_handle} - _allowlist(ctx))
    if offenders:
        return (
            f"agent-guard[mention]: a {surface} may only @-mention the PR author "
            f"(`{author}`); refusing to notify maintainer(s) {offenders}. Reference "
            "them as backticked `login` (no @) so they are not pinged, or override with "
            "MAGPIE_ALLOW_MENTIONS=1 for a deliberate exception."
        )
    return None
