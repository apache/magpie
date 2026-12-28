#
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
Tracker operations on a non-GitHub security tracker.

The policy's ``[tracker] platform`` selects where the tracker lives (see
``tools/security-tracker/contract.md``). On ``github`` nothing here runs. On
``local-files`` or ``jira`` every catalogue operation that addresses the
tracker is translated into a call of that backend's CLI —
``magpie-local-tracker`` or ``magpie-jira-tracker`` — instead of ``gh``.

The translation keeps every property the ``gh`` builders have:

* The executable, the backend's script name and the backend's code are fixed
  here: the backend runs from the tool directory installed beside vetted-ops
  itself (``tools/<dir>`` in a checkout, ``<install-root>/<dir>`` for the
  installed copy), never from a directory a policy names. A policy file can be
  chosen with ``--config``, so letting it name code would let whoever writes a
  policy run code through the allowlisted read entry point. The policy supplies
  only data: the tracker folder, or the Jira URL, project and security level.
  A caller cannot point an operation at another folder or another Jira project.
* Parameters arrive already validated by the dispatcher, are placed as single
  argv elements, and run without a shell. Free-text values (titles, search
  words) are attached as ``--opt=value``, so even a value that begins with a
  dash is read as the option's value, never as another option.
* Bodies still travel on stdin: every body parameter becomes ``-``, which both
  backends read from stdin.
* An operation with no counterpart on the backend (project boards, milestone
  administration, the collaborator roster, legacy-comment folding) is refused
  by name rather than approximated.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .home import account_home
from .ops import ParamError

PLATFORMS = ("github", "local-files", "jira")

#: platform -> (tool directory name, console script).
BACKEND_SCRIPTS = {
    "local-files": ("local-tracker", "magpie-local-tracker"),
    "jira": ("jira", "magpie-jira-tracker"),
}


#: The stable path the vetted-ops plugin's SessionStart hook points at the
#: installed plugin's ``tools/vetted-ops`` (outside every sandbox-writable root).
#: Resolved from the password database, never ``$HOME``.
STABLE_LINK = account_home() / ".claude" / "magpie" / "vetted-ops"


def backend_dir(platform: str) -> Path:
    """The trusted backend tool directory for ``platform``.

    When this module runs from its source tree — ``.../vetted-ops/src/vetted_ops``,
    which is what ``uv run --project`` on the plugin or a checkout imports — the
    backend is its sibling: the repository's ``tools/<dir>``, or the installed
    plugin's. When it runs from an installed wheel (``uvx --from``) the module
    sits in a uv cache the agent can write to, so its location proves nothing;
    the backend then comes from beside the protected stable link instead.
    """
    tool_dir, _ = BACKEND_SCRIPTS[platform]
    here = Path(__file__).resolve()
    if here.parents[1].name == "src" and (here.parents[2] / "pyproject.toml").is_file():
        return here.parents[3] / tool_dir
    return STABLE_LINK.resolve().parent / tool_dir


@dataclass(frozen=True)
class TrackerBackend:
    """The resolved ``[tracker]`` policy for a non-GitHub backend."""

    platform: str
    #: Absolute path of the backend's tool directory (``tools/local-tracker``).
    project: str
    #: local-files: absolute path of the tracker folder.
    root: str = ""
    #: local-files on SVN: the repository root URL the working copy must belong to.
    svn_repos_root: str = ""
    #: local-files on Git: the URL the tracker's branch must push to.
    git_push_url: str = ""
    #: jira: pinned target.
    jira_url: str = ""
    jira_project: str = ""
    jira_security_level: str = ""
    jira_issue_type: str = "Bug"
    jira_cloud: bool = False
    #: Jira users whose status-rollup comment counts, beside the authenticated user.
    jira_rollup_authors: tuple[str, ...] = ()

    def prefix(self) -> list[str]:
        _, script = BACKEND_SCRIPTS[self.platform]
        # --directory, not --project: uv first looks for the script in its working directory.
        argv = ["uv", "run", "--quiet", "--directory", self.project, script]
        if self.platform == "local-files":
            argv += ["--root", self.root]
            if self.svn_repos_root:
                argv.append(f"--svn-repos-root={self.svn_repos_root}")
            if self.git_push_url:
                argv.append(f"--git-push-url={self.git_push_url}")
            return argv
        argv += [
            "--url",
            self.jira_url,
            "--project",
            self.jira_project,
            "--security-level",
            self.jira_security_level,
            "--issue-type",
            self.jira_issue_type,
        ]
        # Always explicit, so an inherited SECURITY_TRACKER_ROLLUP_AUTHORS
        # cannot add authors the policy does not name; an empty value means
        # "no one beside the authenticated user".
        for author in self.jira_rollup_authors or ("",):
            argv.append(f"--rollup-author={author}")
        # Always explicit, so an inherited JIRA_DEPLOYMENT cannot override
        # the policy's deployment.
        return [*argv, "--deployment", "cloud" if self.jira_cloud else "server"]


@dataclass(frozen=True)
class BackendCall:
    """A translated operation: the argv to run, body (if any) on stdin."""

    argv: list[str]
    op: str


def _close_reason(reason: str) -> str:
    return (
        "not-planned"
        if reason.strip().lower().replace("_", " ") in {"not planned", "not-planned"}
        else "completed"
    )


Translate = Callable[[dict[str, str]], list[str]]

#: Catalogue operation -> contract subcommand argv (after the backend prefix).
#: Keyed by vetted-op name; this is the mapping the security skills' `gh`
#: commands reach through, documented in tools/security-tracker/contract.md.
TRANSLATIONS: dict[str, Translate] = {
    "issue-view": lambda p: ["view", p["number"]],
    "issue-list": lambda p: ["list", "--state", p["state"], "--limit", "1000"],
    "issue-list-label": lambda p: ["list", "--state", p["state"], "--label", p["label"], "--limit", "1000"],
    "issue-list-fix-version": lambda p: [
        "list",
        "--state",
        p["state"],
        "--fix-version",
        p["milestone"],
        "--limit",
        "1000",
    ],
    "issue-comments": lambda p: ["view", p["number"], "--comments"],
    "issue-search": lambda p: ["list", "--state", "all", f"--search={p['query']}", "--limit", "100"],
    "label-list": lambda p: ["labels"],
    "issue-body": lambda p: ["body", p["number"]],
    "issue-attach": lambda p: ["attach", p["number"], "-", f"--name={p['attachment']}"],
    "issue-create": lambda p: ["create", f"--title={p['title']}", "--body-file", "-"],
    "issue-add-label": lambda p: ["edit", p["number"], "--add-label", p["label"]],
    "issue-remove-label": lambda p: ["edit", p["number"], "--remove-label", p["label"]],
    "issue-set-milestone": lambda p: ["edit", p["number"], "--milestone", p["milestone"]],
    "issue-add-assignee": lambda p: ["edit", p["number"], "--add-assignee", p["login"]],
    "issue-remove-assignee": lambda p: ["edit", p["number"], "--remove-assignee", p["login"]],
    "issue-add-link": lambda p: [
        "link",
        p["number"],
        "--link-url",
        f"https://lists.apache.org/thread/{p['thread']}",
        f"--link-title={p['title']}",
    ],
    "issue-comment": lambda p: ["comment", p["number"], "--body-file", "-"],
    "issue-edit-body": lambda p: ["edit", p["number"], "--body-file", "-"],
    "issue-edit-title": lambda p: ["edit", p["number"], f"--title={p['title']}"],
    "issue-close": lambda p: ["close", p["number"], "--reason", _close_reason(p["reason"])],
    "issue-reopen": lambda p: ["reopen", p["number"]],
    "rollup-append": lambda p: [
        "rollup-append",
        p["number"],
        "--action",
        p["action"],
        "--entry-body-file",
        "-",
    ],
    "rollup-amend-latest": lambda p: [
        "rollup-amend-latest",
        p["number"],
        "--action",
        p["action"],
        "--entry-body-file",
        "-",
    ],
    "body-field-get": lambda p: ["field-get", p["number"], p["field"]],
    "body-field-set": lambda p: ["field-set", p["number"], p["field"], "--value-file", "-"],
    "tracker-doctor": lambda p: ["doctor"],
    "tracker-pending": lambda p: ["pending"],
    "tracker-publish": lambda p: ["publish", "--message-file", "-", "--push"],
}

#: Tracker operations with no counterpart on a non-GitHub backend, and why.
NOT_ON_BACKEND: dict[str, str] = {
    "issue-create-labeled": "atomic GitHub labels and node_id are GitHub-specific; use issue-create",
    "issue-list-with-bodies": "the non-GitHub list contract does not return issue bodies; refuse instead of declaring unmatched reports untracked",
    "issue-triage-replies": "a GitHub GraphQL read of the issues' comments; read issue-comments per issue instead",
    "issue-body-contains": "the non-GitHub list contract does not return issue bodies; refuse instead of declaring an id untracked",
    "issue-comments-contain": "a GitHub REST read filtered by gh's jq; read issue-comments and match locally instead",
    "milestone-list": "milestones are free values here; the policy's `milestones` list is the set",
    "milestone-create": "milestones are free values here and need no creating",
    "milestone-close": "milestones are free values here and are never closed",
    "collaborators": "the security-team roster comes from release-trains.md, not the tracker",
    "comment-update": "the status rollup is kept by rollup-append / rollup-amend-latest",
    "rollup-fold": "there are no legacy bot comments to fold on this backend",
    "board-add-item": "this backend has no project board",
    "board-item": "this backend has no project board",
    "board-items": "this backend has no project board",
    "board-archive-item": "this backend has no project board",
    "board-set-status": "this backend has no project board",
    "board-set-area": "this backend has no project board",
    "board-set-product": "this backend has no project board",
    "board-clear-field": "this backend has no project board",
    "wiki-page-put": "the wiki report store needs a GitHub tracker; set report_store.backend to local",
    "wiki-page-get": "the wiki report store needs a GitHub tracker; set report_store.backend to local",
    "wiki-page-list": "the wiki report store needs a GitHub tracker; set report_store.backend to local",
    "release-plan-put": "the wiki release-plan store needs a GitHub tracker; set release_plans.backend to upstream-issue or leave it unset",
    "release-plan-get": "the wiki release-plan store needs a GitHub tracker; set release_plans.backend to upstream-issue or leave it unset",
    "release-plan-list": "the wiki release-plan store needs a GitHub tracker; set release_plans.backend to upstream-issue or leave it unset",
}

#: Listing operations that, on Jira, are scoped to issues at the security level:
#: the project also holds ordinary issues, which are not trackers.
JIRA_RESTRICTED_LISTS = {"issue-list", "issue-list-label", "issue-list-fix-version", "issue-search"}

#: Operations whose backend subcommand exists only on the Jira backend.
JIRA_ONLY = {"issue-add-link", "issue-list-fix-version"}

#: Operations that only exist for a working-copy or non-GitHub backend.
GITHUB_NOT_APPLICABLE = {
    "tracker-doctor": "check the GitHub tracker with `gh api repos/<tracker> --jq .name` and the collaborator roster",
    "tracker-pending": "GitHub tracker writes are visible as soon as they return; there is nothing pending",
    "tracker-publish": "GitHub tracker writes are visible as soon as they return; there is nothing to publish",
}


def is_tracker_op(name: str) -> bool:
    return name in TRANSLATIONS or name in NOT_ON_BACKEND


def translate(backend: TrackerBackend, op_name: str, params: dict[str, str]) -> BackendCall:
    if op_name in NOT_ON_BACKEND:
        raise ParamError(
            f"{op_name!r} is not available on the {backend.platform} tracker: {NOT_ON_BACKEND[op_name]}"
        )
    if op_name in JIRA_ONLY and backend.platform != "jira":
        raise ParamError(f"{op_name!r} is only available on the jira tracker, not {backend.platform}")
    if op_name in {"tracker-pending", "tracker-publish"} and backend.platform != "local-files":
        raise ParamError(
            f"{op_name!r} is not applicable on the {backend.platform} tracker: its writes are immediate"
        )
    translate_fn = TRANSLATIONS.get(op_name)
    if translate_fn is None:  # pragma: no cover - guarded by is_tracker_op
        raise ParamError(f"{op_name!r} has no {backend.platform} translation")
    argv = translate_fn(params)
    if backend.platform == "jira" and op_name in JIRA_RESTRICTED_LISTS:
        argv = [*argv, "--restricted"]
    return BackendCall(argv=[*backend.prefix(), *argv], op=op_name)
