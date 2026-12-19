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

"""Tests for the skill-owned guards, exercised end-to-end through the agent-guard
discovery path — exactly how an adopter runs them. ``MAGPIE_GUARD_DIRS`` points
the dispatcher at the canonical plugin or skill guard directories in this repo, so
these tests fail if a guard file is moved, renamed, or broken."""

import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import agent_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
TRIAGE_GUARDS = (
    REPO_ROOT / "plugins" / "magpie-pr-management" / "skills" / "pr-triage" / "guards"
    if (REPO_ROOT / "plugins" / "magpie-pr-management" / "skills" / "pr-triage" / "guards").is_dir()
    else REPO_ROOT / "skills" / "pr-management-triage" / "guards"
)
SECURITY_GUARDS = (
    REPO_ROOT / "plugins" / "magpie-security" / "skills" / "issue-fix" / "guards"
    if (REPO_ROOT / "plugins" / "magpie-security" / "skills" / "issue-fix" / "guards").is_dir()
    else REPO_ROOT / "skills" / "security-issue-fix" / "guards"
)
SETUP_GUARDS = (
    REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "isolated-setup-install" / "guards"
    if (REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "isolated-setup-install" / "guards").is_dir()
    else REPO_ROOT / "skills" / "setup-isolated-setup-install" / "guards"
)


@pytest.fixture(autouse=True)
def _wire_skill_guards(monkeypatch):
    for name in (
        "MAGPIE_GUARD_OFF",
        "MAGPIE_ALLOW_MENTIONS",
        "MAGPIE_ALLOW_MARK_READY",
        "MAGPIE_ALLOW_EMBARGO_TERMS",
        "MAGPIE_ALLOW_LEFTHOOK_HOOKS_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(
        "MAGPIE_GUARD_DIRS",
        f"{TRIAGE_GUARDS}{os.pathsep}{SECURITY_GUARDS}{os.pathsep}{SETUP_GUARDS}",
    )


def fake_run(handler):
    def _stub(args, cwd=None):
        return handler(args)

    return _stub


def gh_stub(*, author, operator="operator-bot"):
    """Distinguish the guard's two lookups: ``gh api user`` (operator identity)
    vs. ``gh pr/issue view`` (target author). Default operator differs from the
    author so a bare stub keeps the author-only rule in force."""

    def handler(args):
        if "api" in args and "user" in args:
            return operator
        return author

    return handler


def dispatch(command):
    return agent_guard.dispatch(command, cwd=None)


def test_guard_files_exist():
    assert (TRIAGE_GUARDS / "mention.py").is_file()
    assert (TRIAGE_GUARDS / "mark_ready.py").is_file()
    assert (SECURITY_GUARDS / "public_surface.py").is_file()
    assert (SETUP_GUARDS / "lefthook_hooks_path.py").is_file()


# --- mention guard (skill-owned) ------------------------------------------- #


def test_mention_author_allowed(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert dispatch('gh pr comment 5 --body "<!-- pr-triage --> @alice thanks"') is None


def test_mention_non_author_denied(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    reason = dispatch('gh pr comment 5 --body "<!-- pr-triage --> @bob please review"')
    assert reason and "bob" in reason and "mention" in reason


def test_mention_own_pr_allows_maintainers(monkeypatch):
    # Operator commenting on their own PR may @-mention maintainers/reviewers.
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice", operator="alice")))
    assert dispatch('gh pr comment 5 --body "<!-- pr-triage --> @bob @carol please take a look"') is None


def test_mention_own_pr_case_insensitive(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="Alice", operator="alice")))
    assert dispatch('gh pr comment 5 --body "<!-- pr-triage --> @bob review please"') is None


def test_mention_others_pr_still_denied_when_operator_known(monkeypatch):
    # Author is someone else; operator resolving successfully must not relax the rule.
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice", operator="carol")))
    reason = dispatch('gh pr comment 5 --body "<!-- pr-triage --> @bob ping"')
    assert reason and "bob" in reason and "mention" in reason


@pytest.mark.parametrize(
    "command",
    [
        'GH_REPO=apache/up gh pr comment 5 --body "<!-- pr-triage --> @maint ping"',
        'export GH_REPO=apache/up; gh pr comment 5 --body "<!-- pr-triage --> @maint ping"',
        'cd "$D" && gh pr comment 5 --body "<!-- pr-triage --> @maint ping"',
        'echo 5 | xargs gh pr comment --body "<!-- pr-triage --> @maint ping"',
    ],
)
def test_mention_author_is_unverifiable_where_the_default_repository_is_unknown(monkeypatch, command):
    # Without `--repo`, `gh pr view 5` here would read the PR of this
    # directory's default repository, while the comment may land on another:
    # the own-PR exemption must not widen from that answer.
    calls = []

    def handler(args):
        calls.append(args)
        return "alice"

    monkeypatch.setattr(agent_guard, "_run", fake_run(handler))
    reason = dispatch(command)
    assert reason and "could not be verified" in reason and "--repo" in reason
    assert not any(args[:3] == ["gh", "pr", "view"] for args in calls)


def test_mention_named_repository_resolves_the_author_where_the_directory_is_unknown(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice", operator="alice")))
    command = 'cd "$D" && gh pr comment 5 --repo apache/up --body "<!-- pr-triage --> @maint ping"'
    assert dispatch(command) is None
    url = 'cd "$D" && gh pr comment https://github.com/apache/up/pull/5 --body "<!-- pr-triage --> @maint"'
    assert dispatch(url) is None


def test_mention_body_file_where_the_directory_is_unknown_is_uninspectable(monkeypatch, tmp_path):
    # The relative file `gh` opens is in a directory the guard cannot know;
    # one of the same name here is not it.
    (tmp_path / "note.md").write_text("plain text", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    reason = dispatch('cd "$D" && gh pr comment 5 --body-file note.md')
    assert reason and "cannot be inspected" in reason
    assert dispatch("gh pr comment 5 --body-file note.md") is None


def test_mention_app_author_allowed(monkeypatch):
    # `gh pr view --json author` reports a GitHub App author as `app/<slug>`,
    # while its @-mention handle is `<slug>`: `@dependabot rebase` on a
    # Dependabot PR addresses the author.
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="app/dependabot")))
    assert dispatch('gh pr comment 5 --body "<!-- pr-triage --> @dependabot rebase"') is None


def test_mention_bot_suffix_author_allowed(monkeypatch):
    # The REST spelling of the same author is `dependabot[bot]`.
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="dependabot[bot]")))
    assert dispatch('gh pr comment 5 --body "<!-- pr-triage --> @dependabot rebase"') is None


def test_mention_app_author_others_still_denied(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="app/dependabot")))
    reason = dispatch('gh pr comment 5 --body "<!-- pr-triage --> @dependabot rebase, @bob please merge"')
    # Only the maintainer is refused; the App author stays allowed.
    assert reason and "maintainer(s) ['bob']" in reason


def test_fold_any_mention_denied(monkeypatch):
    # Hermetic: a non-author maintainer @-mention in a fold edit is denied.
    # Stubbed so it never depends on a real `gh pr view` (and so the own-PR
    # exemption, author == operator, is not accidentally triggered).
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="bob", operator="carol")))
    reason = dispatch('gh pr edit 5 --body "<!-- pr-triage --> @alice heads up"')
    assert reason and "fold" in reason


def test_fold_clean_allowed():
    assert dispatch('gh pr edit 5 --body "<!-- pr-triage --> rebased onto main, fixed conflicts"') is None


def test_mention_body_file(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    body = tmp_path / "b.md"
    body.write_text("<!-- pr-triage --> @bob please look", encoding="utf-8")
    assert dispatch(f"gh pr comment 5 --body-file {body}") is not None


def test_mention_author_unresolved_fails_closed(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(lambda a: None))
    reason = dispatch('gh pr comment 5 --body "<!-- pr-triage --> @bob hi"')
    assert reason and "could not be verified" in reason


def test_mention_override(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert dispatch('MAGPIE_ALLOW_MENTIONS=1 gh pr comment 5 --body "<!-- pr-triage --> @bob ping"') is None


def test_graphql_review_payload_is_scanned(tmp_path):

    payload = tmp_path / "review.json"
    payload.write_text(
        json.dumps(
            {
                "query": "mutation($body: String!) { addPullRequestReview(input: {}) { clientMutationId } }",
                "variables": {
                    "body": "Summary",
                    "threads": [{"body": "ask `@carol`"}, {"body": "<!-- pr-triage --> @dave look"}],
                },
            }
        ),
        encoding="utf-8",
    )
    reason = dispatch(f"gh api graphql --input {payload.as_posix()}")
    assert reason and "dave" in reason and "carol" not in reason


def test_any_graphql_write_is_scanned_not_just_reviews(tmp_path):
    """No mutation list: any GraphQL call sending an @-mention is refused."""

    payload = tmp_path / "q.json"
    payload.write_text(
        json.dumps(
            {
                "query": "mutation { somethingNew(input: {}) { ok } }",
                "variables": {"note": "<!-- pr-triage --> @x"},
            }
        )
    )
    assert dispatch(f"gh api graphql --input {payload.as_posix()}")


def _git(repo, *args):
    import subprocess

    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def served(files, *, author="alice", repo="acme/product"):
    """A `_run` stub whose GitHub serves `files` (name → text) from `repo`'s default branch.

    The guard reads widening config only from there; any other repository,
    or a file not listed, is not found.
    """
    base = gh_stub(author=author)

    def _stub(args, cwd=None):
        for a in args:
            if "/contents/.apache-magpie-overrides/" in a:
                prefix = f"repos/{repo}/contents/.apache-magpie-overrides/"
                return files.get(a[len(prefix) :]) if a.startswith(prefix) else None
        if args[:3] == ["gh", "repo", "view"]:
            return repo
        return base(args)

    return _stub


def _allow(*handles):
    cell = " ".join(f"`{h}`" for h in handles)
    return {
        "pr-management-config.md": f"| Key | Value | Notes |\n|---|---|---|\n| `mention_allowlist` | {cell} | x |\n"
    }


def _local_commit(tmp_path, name, text):
    """A config the agent wrote and committed itself, in a checkout it controls."""
    _git(tmp_path, "init", "-q")
    overrides = tmp_path / ".apache-magpie-overrides"
    overrides.mkdir(exist_ok=True)
    (overrides / name).write_text(text, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(
        tmp_path,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "config",
    )


def test_allowlisted_handle_passes_in_a_comment(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@release-bot", "@acme/docs-team")))
    assert (
        agent_guard.dispatch(
            'gh pr comment 5 --repo acme/product --body "<!-- pr-triage --> @alice see @release-bot"',
            cwd=str(tmp_path),
        )
        is None
    )
    reason = agent_guard.dispatch(
        'gh pr comment 5 --repo acme/product --body "<!-- pr-triage --> @release-bot and @bob"',
        cwd=str(tmp_path),
    )
    assert reason and "bob" in reason and "release-bot" not in reason


def test_allowlisted_handle_passes_in_api_writes(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@acme/docs-team")))
    assert (
        agent_guard.dispatch(
            'gh api repos/acme/product/issues/5/comments -f body="<!-- pr-triage --> cc @acme/docs-team"',
            cwd=str(tmp_path),
        )
        is None
    )


def test_a_locally_committed_allowlist_is_ignored(monkeypatch, tmp_path):
    ((name, text),) = _allow("@bob").items()
    _local_commit(tmp_path, name, text)
    monkeypatch.setattr(agent_guard, "_run", served({}))
    assert agent_guard.dispatch(
        'gh pr comment 5 --repo acme/product --body "<!-- pr-triage --> @bob"', cwd=str(tmp_path)
    )


def test_the_allowlist_of_the_api_endpoint_repository_governs(monkeypatch, tmp_path):
    """An API write to another repository does not borrow the checkout's allowlist."""
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@bob")))
    assert agent_guard.dispatch(
        'gh api repos/victim/other/issues/5/comments -f body="<!-- pr-triage --> @bob"', cwd=str(tmp_path)
    )


@pytest.mark.parametrize(
    "command",
    [
        'gh pr comment 5 --body "<!-- pr-triage --> @bob"',
        'gh pr comment https://github.com/victim/other/pull/5 --repo acme/product --body "<!-- pr-triage --> @bob"',
        'gh pr comment 5 --repo acme/product --repo victim/other --body "<!-- pr-triage --> @bob"',
        'gh pr comment 5 --repo acme/product -Rvictim/other --body "<!-- pr-triage --> @bob"',
        'gh pr comment 5 --body "<!-- pr-triage --> -Racme/product @bob"',
        'gh pr comment 5 -b "<!-- pr-triage --> --repo=acme/product @bob"',
        'gh pr comment 5 --repo acme/product --unknown-flag x --body "<!-- pr-triage --> @bob"',
        'gh api --unknown x repos/acme/product/issues/5/comments -f body="<!-- pr-triage --> @bob"',
        'gh api repos/acme/product/issues/5/comments repos/victim/other/x -f body="<!-- pr-triage --> @bob"',
        'gh api repos/acme/product/../../victim/other/issues/5/comments -f body="<!-- pr-triage --> @bob"',
        'gh api repos/acme/product%2F..%2F../victim/issues/5/comments -f body="<!-- pr-triage --> @bob"',
        'gh api repos/{owner}/{repo}/issues/5/comments -f body="<!-- pr-triage --> @bob"',
        'gh pr comment 5 --body "<!-- pr-triage --> @bob, see https://github.com/acme/product/pull/1"',
    ],
)
def test_no_allowlist_unless_the_target_is_explicit_and_unambiguous(monkeypatch, tmp_path, command):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@bob")))
    assert agent_guard.dispatch(command, cwd=str(tmp_path))


def test_the_attached_short_repo_flag_names_the_target(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@bob")))
    assert (
        agent_guard.dispatch(
            'gh pr comment 5 -Racme/product --body "<!-- pr-triage --> @alice @bob"', cwd=str(tmp_path)
        )
        is None
    )


def test_a_pr_url_names_the_target(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@bob")))
    assert (
        agent_guard.dispatch(
            'gh pr comment https://github.com/acme/product/pull/5 --body "<!-- pr-triage --> @alice @bob"',
            cwd=str(tmp_path),
        )
        is None
    )


def test_graphql_writes_get_no_allowlist(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "_run", served(_allow("@bob")))
    assert agent_guard.dispatch(
        'gh api graphql -f query="mutation { x(body: \\"<!-- pr-triage --> @bob\\") }"', cwd=str(tmp_path)
    )


# --- bodies the guard cannot read, and text posted through `gh api` --------- #


def test_rest_comment_through_gh_api_is_scanned(tmp_path):
    body = tmp_path / "c.md"
    body.write_text("<!-- pr-triage --> ping @bob", encoding="utf-8")
    reason = dispatch(f"gh api repos/acme/product/issues/5/comments -F body=@{body.as_posix()}")
    assert reason and "bob" in reason


def test_rest_review_field_through_gh_api_is_scanned():
    reason = dispatch(
        'gh api -X POST repos/acme/product/pulls/5/reviews -f body="<!-- pr-triage --> cc @carol" -f event=COMMENT'
    )
    assert reason and "carol" in reason


def test_graphql_comment_mutation_in_a_field_is_scanned():
    reason = dispatch(
        'gh api graphql -f query="mutation { addComment(input: {subjectId: \\"X\\", body: \\"<!-- pr-triage --> @dave hi\\"}) '
        '{ clientMutationId } }"'
    )
    assert reason and "dave" in reason


@pytest.mark.parametrize(
    "command",
    [
        'gh api -XPOST repos/acme/product/issues/5/comments -f body="<!-- pr-triage --> hi @bob"',
        'gh api --method=PATCH repos/acme/product/issues/comments/9 -f body="<!-- pr-triage --> hi @bob"',
        'gh api repos/acme/product/issues/5/comments -fbody="<!-- pr-triage --> <!-- pr-triage --> hi @bob"',
        'gh api repos/acme/product/issues/5/comments --raw-field=body="<!-- pr-triage --> hi @bob"',
        'gh api repos/acme/product/issues/5/comments --field=body="<!-- pr-triage --> hi @bob"',
        'gh api repos/acme/product/some/new/endpoint -f note="<!-- pr-triage --> hi @bob"',
    ],
)
def test_every_spelling_of_a_gh_api_write_is_scanned(command):
    reason = dispatch(command)
    assert reason and "bob" in reason


def test_a_field_file_in_attached_form_is_read(tmp_path):
    body = tmp_path / "c.md"
    body.write_text("<!-- pr-triage --> ping @bob", encoding="utf-8")
    assert dispatch(f"gh api repos/acme/product/issues/5/comments --field=body=@{body}")


def test_an_explicit_get_is_not_scanned():
    assert dispatch('gh api -X GET search/issues -f q="mentions:@bob"') is None


def test_api_reads_are_not_scanned():
    assert dispatch("gh api repos/acme/product/issues/5/comments") is None
    assert dispatch('gh api graphql -f query="query { viewer { login } }"') is None


def test_api_text_without_mentions_passes():
    assert (
        dispatch('gh api repos/acme/product/issues/5/comments -f body="<!-- pr-triage --> thanks, merged"')
        is None
    )


# --- only triage bodies are checked ------------------------------------------ #


def test_a_comment_without_a_triage_marker_may_mention_anyone(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert dispatch('gh pr comment 5 --body "@bob @carol please take a look"') is None


def test_a_review_is_never_checked(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert dispatch('gh pr review 5 --request-changes --body "As @dpol1 said, see @bob"') is None


def test_a_body_edit_without_a_fold_may_mention_anyone():
    assert dispatch('gh pr edit 5 --body "Supersedes the work @alice started"') is None


def test_api_text_without_a_triage_marker_may_mention_anyone(tmp_path):

    payload = tmp_path / "review.json"
    payload.write_text(
        json.dumps({"event": "COMMENT", "body": "cc @carol", "comments": []}), encoding="utf-8"
    )
    assert dispatch(f"gh api repos/acme/product/pulls/5/reviews -X POST --input {payload.as_posix()}") is None


def test_a_mentoring_hand_off_is_not_triage(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert dispatch('gh issue comment 7 --body "@acme/committers — handing this off: q"') is None


def test_a_folded_note_is_recognised_by_its_fold_marker(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="bob", operator="carol")))
    reason = dispatch('gh pr edit 5 --body "<!-- pr-triage-fold: triaged=x --> @alice heads up"')
    assert reason and "fold" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr comment 5 --body-file -",
        "gh issue comment 5 --body-file -",
        "gh pr edit 5 --body-file {missing}",
        "gh api graphql --input -",
    ],
)
def test_a_body_the_guard_cannot_read_is_refused_whoever_posts_it(monkeypatch, tmp_path, command):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    reason = dispatch(command.format(missing=tmp_path / "missing.md"))
    assert reason and "cannot be inspected" in reason


def test_an_unreadable_body_passes_with_the_override(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    # The public-surface scrub refuses an unreadable body on its own.
    reason = dispatch("MAGPIE_ALLOW_MENTIONS=1 gh pr comment 5 --body-file -")
    assert reason and "public-surface" in reason and "mention" not in reason.split(":")[0]
    monkeypatch.setenv("MAGPIE_ALLOW_EMBARGO_TERMS", "1")
    assert dispatch("MAGPIE_ALLOW_MENTIONS=1 gh pr comment 5 --body-file -") is None


# --- mark-ready guard (skill-owned) ---------------------------------------- #


def _mark_ready_handler(pending):
    def handler(args):
        if "headRefOid" in args:
            return "deadbeefcafebabe1234"
        if any("actions/runs" in a for a in args):
            return pending
        return None

    return handler


def test_mark_ready_pending_denied(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(_mark_ready_handler("2")))
    reason = dispatch('gh pr edit 5 --repo o/r --add-label "ready for maintainer review"')
    assert reason and "awaiting approval" in reason


@pytest.mark.parametrize(
    "labels",
    [
        pytest.param('--add-label triaged --add-label "ready for maintainer review"', id="repeated-flag"),
        pytest.param('--add-label "triaged,ready for maintainer review"', id="comma-separated"),
        pytest.param('--add-label=triaged --add-label="ready for maintainer review"', id="equals-form"),
        pytest.param("--add-label 'triaged,\"ready for maintainer review\"'", id="csv-quoted"),
        # gh reads the first --add-label as the --body value; the second adds the label.
        pytest.param('--body --add-label --add-label "ready for maintainer review"', id="flag-as-value"),
    ],
)
def test_mark_ready_pending_denied_for_every_add_label_form(monkeypatch, labels):
    monkeypatch.setattr(agent_guard, "_run", fake_run(_mark_ready_handler("2")))
    reason = dispatch(f"gh pr edit 5 --repo o/r {labels}")
    assert reason and "awaiting approval" in reason


def test_mark_ready_clean_allowed(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(_mark_ready_handler("0")))
    assert dispatch('gh pr edit 5 --repo o/r --add-label "ready for maintainer review"') is None


def test_mark_ready_other_label_allowed(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(lambda a: None))
    assert dispatch('gh pr edit 5 --repo o/r --add-label "area:scheduler"') is None


def test_mark_ready_override(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(_mark_ready_handler("3")))
    cmd = 'MAGPIE_ALLOW_MARK_READY=1 gh pr edit 5 --repo o/r --add-label "ready for maintainer review"'
    assert dispatch(cmd) is None


# The triage actions add the label through the vetted `pr-add-label` operation;
# rule 1b has to hold there too, so the guard reads the operation's arguments.
VETTED_READY = (
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
    'pr-add-label 5 "ready for maintainer review"'
)

POLICY_RELATIVE = Path("tools/vetted-ops/config.toml")


def write_policy(base, upstream, layer=".apache-magpie-overrides"):
    """A policy at one config layer of ``base``, as the dispatcher discovers it."""
    path = base / layer / POLICY_RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'[repos]\nupstream = "{upstream}"\n', encoding="utf-8")
    return path


def in_checkout(cwd, monkeypatch, handler):
    """Dispatch as if the session ran in ``cwd`` — where the policy is read."""
    monkeypatch.setattr(agent_guard, "_run", fake_run(handler))

    def _dispatch(command):
        return agent_guard.dispatch(command, cwd=str(cwd))

    return _dispatch


VETTED_COMMENT = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "


@pytest.mark.parametrize(
    ("body", "denied"),
    [
        ("<!-- pr-triage --> @alice", False),
        ("<!-- pr-triage --> @reviewer", True),
        ("<!-- pr-triage --> @allowed", False),
        ("Other skill @reviewer", False),
    ],
)
def test_vetted_comment_checks_mentions_on_the_policy_upstream(tmp_path, monkeypatch, body, denied):
    site = tmp_path / "site"
    write_policy(tmp_path, "other/project")
    policy = write_policy(site, "apache/up")
    policy.write_text('workspace = "notes"\n' + policy.read_text())
    write_operator(tmp_path / "home", [site])
    with_home(tmp_path / "home", monkeypatch)
    note = site / "notes" / "pr 5.md"
    note.parent.mkdir()
    note.write_text(body)
    calls = []

    def handler(args):
        calls.append(args)
        if args[:2] == ["gh", "api"] and args[2].startswith("repos/apache/up/contents/"):
            return "| `mention_allowlist` | `allowed` |"
        return gh_stub(author="alice")(args)

    command = VETTED_COMMENT + f'--policy-from "{site}" pr-comment 5 "{note}"'
    reason = in_checkout(tmp_path, monkeypatch, handler)(command)
    if denied:
        assert reason and "reviewer" in reason and "mention" in reason
    else:
        assert reason is None
    if "pr-triage" not in body:
        assert not calls
    elif "@allowed" not in body:
        assert any(args[:6] == ["gh", "pr", "view", "5", "--repo", "apache/up"] for args in calls)


@pytest.fixture
def comment_note(tmp_path):
    policy = write_policy(tmp_path, "apache/up")
    policy.write_text('workspace = "notes"\n' + policy.read_text())
    note = tmp_path / "notes" / "pr.md"
    note.parent.mkdir()
    note.write_text("<!-- pr-triage --> @alice")
    return note


@pytest.mark.parametrize("number", ["1", "0005", "9999999999"])
def test_vetted_comment_accepts_pr_number_boundaries(tmp_path, monkeypatch, comment_note, number):
    command = VETTED_COMMENT + f'pr-comment {number} "{comment_note}"'
    assert in_checkout(tmp_path, monkeypatch, gh_stub(author="alice"))(command) is None


@pytest.mark.parametrize("number", ["other/repo#5", "10000000000", "+5", "5_0", "\N{FULLWIDTH DIGIT FIVE}"])
def test_vetted_comment_refuses_bad_number_before_lookup(tmp_path, monkeypatch, comment_note, number):
    calls = []
    command = VETTED_COMMENT + f'pr-comment "{number}" "{comment_note}"'
    reason = in_checkout(tmp_path, monkeypatch, calls.append)(command)
    assert reason and "cannot be inspected" in reason
    assert not calls


def test_vetted_comment_preview_needs_no_lookup(tmp_path, monkeypatch, comment_note):
    calls = []
    check = in_checkout(tmp_path, monkeypatch, calls.append)
    op = f'pr-comment 5 "{comment_note}"'
    assert check(VETTED_COMMENT + "--dry-run " + op) is None
    assert check(VETTED_COMMENT + op + " --dry-run") is None
    assert not calls
    # After -- this is a file name, not permission to skip the guard.
    assert check(VETTED_COMMENT + "-- pr-comment 5 --dry-run")


def test_vetted_comment_windows_workspace_uses_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(agent_guard, "account_home", lambda: None)
    assert agent_guard._vetted_path("~/notes", tmp_path / "checkout") == tmp_path / "notes"


@pytest.mark.parametrize("invalid", ["missing", "symlink", "outside", "unknown-policy"])
def test_vetted_comment_refuses_an_uncertain_body_or_target(tmp_path, monkeypatch, invalid):
    if invalid != "unknown-policy":
        policy = write_policy(tmp_path, "apache/up")
        policy.write_text('workspace = "notes"\n' + policy.read_text())
    note = tmp_path / "notes" / "pr.md"
    note.parent.mkdir()
    outside = tmp_path / "other.md"
    outside.write_text("<!-- pr-triage --> @reviewer")
    if invalid == "symlink":
        note.symlink_to(outside)
    elif invalid == "outside":
        note = outside
    elif invalid != "missing":
        note.write_text("<!-- pr-triage --> @alice")
    calls = []
    command = VETTED_COMMENT + f'pr-comment 5 "{note}"'
    reason = in_checkout(tmp_path, monkeypatch, calls.append)(command)
    assert reason and "cannot be inspected" in reason
    assert not calls


def write_operator(home, checkouts, upstream="apache/up"):
    """The operator's own git table, the only file that authorises a checkout."""
    path = home / ".config/apache-magpie/vetted-ops/operator-git.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    listed = ", ".join(f'"{checkout.as_posix()}"' for checkout in checkouts)
    path.write_text(f'["{upstream}"]\ncheckouts = [{listed}]\n', encoding="utf-8")
    return path


def with_home(home, monkeypatch):
    """Put the account's home at ``home`` — where `--policy-from` is authorised."""
    monkeypatch.setattr(agent_guard, "account_home", lambda: str(home))


def _vetted_handler(pending, calls, *, head="deadbeefcafebabe1234"):
    """`gh` answers for the vetted lookups, recording every call."""

    def handler(args):
        calls.append(args)
        if args[:3] == ["gh", "repo", "view"]:
            return "fork/checkout"  # the checkout, which the guard must not use
        if args[:3] == ["gh", "pr", "view"]:
            return head
        if args[:2] == ["gh", "api"]:
            return pending
        return None

    return handler


def test_mark_ready_checks_the_policy_upstream_not_the_checkout(monkeypatch, tmp_path):
    # `pr-add-label` writes to the policy's upstream; the PR head must be read
    # there, not in the checkout the session happens to run in.
    write_policy(tmp_path, "apache/up")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(VETTED_READY)
    assert reason and "awaiting approval" in reason and "apache/up" in reason
    view = next(args for args in calls if args[:3] == ["gh", "pr", "view"])
    assert view[view.index("--repo") + 1] == "apache/up"
    api = next(args for args in calls if args[:2] == ["gh", "api"])
    assert api[2].startswith("repos/apache/up/actions/runs?")
    assert not any(args[:3] == ["gh", "repo", "view"] for args in calls)


def test_mark_ready_holds_on_the_unprompted_label_dispatcher(monkeypatch, tmp_path):
    # `vetted-op-label` adds the same label without a prompt: rule 1b must still hold.
    write_policy(tmp_path, "apache/up")
    command = VETTED_READY.replace("vetted-op vetted-op --caller", "vetted-op vetted-op-label --caller")
    assert "vetted-op-label" in command
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", []))(command)
    assert reason and "awaiting approval" in reason
    assert in_checkout(tmp_path, monkeypatch, _vetted_handler("0", []))(command) is None


def test_mark_ready_allows_a_clean_target_upstream(monkeypatch, tmp_path):
    # The policy's upstream has no run awaiting approval: the label may go on.
    write_policy(tmp_path, "apache/up")
    calls = []
    assert in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(VETTED_READY) is None
    api = next(args for args in calls if args[:2] == ["gh", "api"])
    assert api[2].startswith("repos/apache/up/actions/runs?")


def test_mark_ready_denies_when_the_target_upstream_is_unknown(monkeypatch, tmp_path):
    # No policy: nothing says which repository the write reaches, so there is no
    # head to check — the label may not be added.
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(VETTED_READY)
    assert reason and "cannot tell which repository" in reason
    assert calls == []


def test_mark_ready_uses_the_committed_policy_over_a_personal_layer(monkeypatch, tmp_path):
    # `candidates()` is first-match-wins with the committed file first, so a
    # personal layer below it is never the policy the write acts on. Demanding
    # agreement across layers would block a label the dispatcher would write.
    write_policy(tmp_path, "apache/up")
    write_policy(tmp_path, "personal/other", layer=".apache-magpie-local")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(VETTED_READY)
    assert reason and "awaiting approval" in reason and "apache/up" in reason
    api = next(args for args in calls if args[:2] == ["gh", "api"])
    assert api[2].startswith("repos/apache/up/actions/runs?")


def test_mark_ready_uses_the_personal_layer_when_the_committed_one_is_absent(monkeypatch, tmp_path):
    # With no committed policy the personal layer is the one that takes effect.
    write_policy(tmp_path, "personal/other", layer=".apache-magpie-local")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(VETTED_READY)
    assert reason and "personal/other" in reason
    api = next(args for args in calls if args[:2] == ["gh", "api"])
    assert api[2].startswith("repos/personal/other/actions/runs?")


def test_mark_ready_denies_when_the_policy_read_raises(monkeypatch, tmp_path):
    # The dispatcher skips a contributed guard that raises, which would let the
    # write through: a policy read that throws has to become a denial instead.
    write_policy(tmp_path, "apache/up")
    calls = []

    def boom(_base):
        raise OSError("denied")

    monkeypatch.setattr(agent_guard, "personal_layers", boom)
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(VETTED_READY)
    assert reason and "reading the policy raised OSError" in reason
    assert calls == []


def test_mark_ready_reads_the_policy_behind_policy_from(monkeypatch, tmp_path):
    # `--policy-from` moves the policy the operation reads, so it moves the
    # repository the guard checks with it — once the operator listed it.
    site = tmp_path / "site"
    write_policy(site, "site/up")
    write_operator(tmp_path / "home", [site], upstream="site/up")
    with_home(tmp_path / "home", monkeypatch)
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        f'--policy-from "{site.as_posix()}" pr-add-label 5 "ready for maintainer review"'
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd)
    assert reason and "site/up" in reason
    api = next(args for args in calls if args[:2] == ["gh", "api"])
    assert api[2].startswith("repos/site/up/actions/runs?")


def test_mark_ready_refuses_an_unlisted_policy_from_before_reading_it(monkeypatch, tmp_path):
    # The dispatcher refuses a directory the operator did not list before it
    # touches the file system, so no policy in it is read here either — the
    # guard runs the dispatcher's own `policy_source.policy_from_checkout`.
    site = tmp_path / "site"
    write_policy(site, "site/up")
    write_operator(tmp_path / "home", [tmp_path / "elsewhere"], upstream="site/up")
    with_home(tmp_path / "home", monkeypatch)
    reads = []
    original = agent_guard.policy_source.read_regular_file

    def counting(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(agent_guard.policy_source, "read_regular_file", counting)
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        f'--policy-from "{site.as_posix()}" pr-add-label 5 "ready for maintainer review"'
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(cmd)
    assert reason and "is not a checkout your" in reason
    # The operator's own table is read — it is the authorisation — but nothing
    # inside the unlisted checkout is.
    assert not [path for path in reads if path.name == "config.toml"]
    assert calls == []


def test_mark_ready_refuses_a_policy_from_when_no_operator_table_can_be_read(monkeypatch, tmp_path):
    # No account home (Windows) means the authorisation cannot be checked: the
    # guard says so instead of reading a policy it cannot vouch for.
    site = tmp_path / "site"
    write_policy(site, "site/up")
    monkeypatch.setattr(agent_guard, "account_home", lambda: None)
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        f'--policy-from "{site.as_posix()}" pr-add-label 5 "ready for maintainer review"'
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(cmd)
    assert reason and "operator-git.toml cannot be read" in reason
    assert calls == []


def test_mark_ready_denies_a_policy_from_whose_policy_names_another_upstream(monkeypatch, tmp_path):
    # The policy found in an authorised checkout must be for an upstream whose
    # operator table lists that checkout — the dispatcher refuses it otherwise.
    site = tmp_path / "site"
    write_policy(site, "other/up")
    write_operator(tmp_path / "home", [site], upstream="apache/up")
    with_home(tmp_path / "home", monkeypatch)
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        f'--policy-from "{site.as_posix()}" pr-add-label 5 "ready for maintainer review"'
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(cmd)
    assert reason and "does not list" in reason and "as a checkout" in reason
    assert calls == []


def test_mark_ready_denies_when_the_head_cannot_be_read(monkeypatch, tmp_path):
    write_policy(tmp_path, "apache/up")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler(None, calls, head=None))(VETTED_READY)
    assert reason and "cannot read the head SHA" in reason


def test_mark_ready_denies_when_the_runs_cannot_be_read(monkeypatch, tmp_path):
    write_policy(tmp_path, "apache/up")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler(None, calls))(VETTED_READY)
    assert reason and "cannot read the GitHub Actions runs" in reason


def test_mark_ready_denies_a_gh_write_whose_repository_is_unknown(monkeypatch, tmp_path):
    # `gh repo view` cannot name the default repository: the head is unknown, so
    # neither is the workflow state, and the label stays off.
    calls = []

    def handler(args):
        calls.append(args)
        return None

    reason = in_checkout(tmp_path, monkeypatch, handler)(
        'gh pr edit 5 --add-label "ready for maintainer review"'
    )
    assert reason and "could not resolve the repository" in reason


def test_mark_ready_gh_form_resolves_the_default_where_a_cd_moved_it(monkeypatch, tmp_path):
    # `cd sub && gh pr edit <N>` writes to sub's default repository: the guard
    # asks gh there, not in the directory the line started in.
    seen = []

    def stub(args, cwd=None):
        seen.append((args[:3], cwd))
        if args[:3] == ["gh", "repo", "view"]:
            return "fork/checkout"
        if args[:3] == ["gh", "pr", "view"]:
            return "deadbeefcafebabe1234"
        if args[:2] == ["gh", "api"]:
            return "0"
        return None

    monkeypatch.setattr(agent_guard, "_run", stub)
    (tmp_path / "sub").mkdir()
    command = 'cd sub && gh pr edit 5 --add-label "ready for maintainer review"'
    assert agent_guard.dispatch(command, cwd=str(tmp_path)) is None
    assert (["gh", "repo", "view"], os.path.join(str(tmp_path), "sub")) in seen


@pytest.mark.parametrize(
    "command",
    [
        'cd "$PR_DIR" && gh pr edit 5 --add-label "ready for maintainer review"',
        'false || cd sub; gh pr edit 5 --add-label "ready for maintainer review"',
        'echo --repo other/x | xargs gh pr edit 5 --add-label "ready for maintainer review"',
        'GH_REPO=other/repo gh pr edit 5 --add-label "ready for maintainer review"',
        'export GH_REPO=other/repo; gh pr edit 5 --add-label "ready for maintainer review"',
    ],
)
def test_mark_ready_gh_form_refuses_where_the_default_repository_is_unknown(monkeypatch, tmp_path, command):
    # The directory is unknown, or the environment may repoint gh: the default
    # `gh repo view` reports would be a guess, so the label stays off.
    calls = []

    def handler(args):
        calls.append(args)
        return "fork/checkout"

    reason = in_checkout(tmp_path, monkeypatch, handler)(command)
    assert reason and "repository this command writes to is unknown" in reason
    assert calls == []


def test_mark_ready_vetted_form_refuses_where_the_directory_is_unknown(monkeypatch, tmp_path):
    # The policy, and so the upstream the label goes to, is read from the
    # directory the dispatcher runs in.
    write_policy(tmp_path, "apache/up")
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))("cd $DIR && " + VETTED_READY)
    assert reason and "the directory it runs in is unknown" in reason
    assert calls == []


def test_mark_ready_gh_form_keeps_the_checkout_default(monkeypatch, tmp_path):
    # `gh pr edit <N>` without --repo writes to the checkout's repo, so that is
    # the repository the guard resolves (and never the policy's).
    calls = []

    def handler(args):
        calls.append(args)
        if args[:3] == ["gh", "repo", "view"]:
            return "fork/checkout"
        if args[:3] == ["gh", "pr", "view"]:
            return "deadbeefcafebabe1234"
        if args[:2] == ["gh", "api"]:
            return "0"
        return None

    command = 'gh pr edit 5 --add-label "ready for maintainer review"'
    assert in_checkout(tmp_path, monkeypatch, handler)(command) is None
    assert any(args[:3] == ["gh", "repo", "view"] for args in calls)


def test_mark_ready_pending_denied_through_the_uvx_spelling(monkeypatch, tmp_path):
    write_policy(tmp_path, "apache/up")
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        'pr-add-label 5 "ready for maintainer review"'
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd)
    assert reason and "awaiting approval" in reason


def test_mark_ready_vetted_operation_honours_the_override(monkeypatch, tmp_path):
    # The override is the human escape hatch, read before the target is: it
    # works even when no policy can be resolved.
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(
        f"MAGPIE_ALLOW_MARK_READY=1 {VETTED_READY}"
    )
    assert reason is None
    assert calls == []


def test_mark_ready_denies_when_the_shared_resolver_is_not_installed(monkeypatch):
    # A hand-assembled copy of the engine without the generated resolver: every
    # other rule keeps working, and this one refuses instead of the hook dying.
    monkeypatch.setattr(agent_guard, "policy_source", None)
    monkeypatch.setattr(agent_guard, "_run", fake_run(lambda a: None))
    reason = dispatch(VETTED_READY)
    assert reason and "shared policy resolver" in reason
    assert dispatch('gh pr edit 5 --repo o/r --add-label "area:scheduler"') is None


def test_mark_ready_fails_closed_where_the_policy_cannot_be_read_safely(monkeypatch, tmp_path):
    # The real reader needs `O_NOFOLLOW` and `O_DIRECTORY`. Where they are
    # missing it raises on its first open, and the write is refused: the guard
    # must not then fall back to the checkout's default repository, which can be
    # another project's fork. (`conftest.py` stands the reader in for every
    # other test on such a platform; this one puts the real one back.)
    if hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        pytest.skip("the real reader runs here; this pins its POSIX-only refusal")
    write_policy(tmp_path, "fork/checkout")
    spec = importlib.util.spec_from_file_location(
        "agent_guard_policy_source_unpatched", Path(agent_guard.__file__).with_name("policy_source.py")
    )
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = fresh
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(agent_guard, "policy_source", fresh)
    calls = []
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("0", calls))(VETTED_READY)
    assert reason and "reading the policy raised" in reason
    assert calls == []


@pytest.mark.parametrize(
    "options",
    [
        pytest.param(
            "--caller=pr-management-triage --config=/tmp/policy.toml",
            id="equals-form",
        ),
        pytest.param("--caller pr-management-triage --dry-run", id="dry-run"),
    ],
)
def test_mark_ready_vetted_operation_reads_every_option_form(monkeypatch, tmp_path, options):
    write_policy(tmp_path, "apache/up")
    calls = []
    cmd = f"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op {options} pr-add-label 5 'ready for maintainer review'"
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd)
    assert reason and "awaiting approval" in reason


def test_mark_ready_vetted_operation_behind_the_end_of_options(monkeypatch, tmp_path):
    # `argparse` ends the options at `--`, so the operation still runs and the
    # rule still applies.
    write_policy(tmp_path, "apache/up")
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        "-- pr-add-label 5 'ready for maintainer review'"
    )
    reason = in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd)
    assert reason and "awaiting approval" in reason


def test_mark_ready_other_label_through_the_vetted_operation_allowed(monkeypatch, tmp_path):
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage "
        "pr-add-label 5 'area:scheduler'"
    )
    assert in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd) is None


def test_mark_ready_ignores_the_vetted_reads(monkeypatch, tmp_path):
    # `vetted-op-read` runs no operation a guard has a rule for, so it stays on
    # the fast path even with runs awaiting approval.
    calls = []
    cmd = (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage "
        "--save recovery-5.json pr-triage-recovery-state 5"
    )
    assert in_checkout(tmp_path, monkeypatch, _vetted_handler("2", calls))(cmd) is None
    assert calls == []


# --- public-surface guard (skill-owned) ------------------------------------ #
# The whole command surface is exercised by the shared corpus in
# test_public_surface_corpus.py; these pin the private-destination exemption
# and the override, which the guard shares with ctx.private_destination.


def test_public_surface_cve_in_pr_create_denied():
    reason = dispatch('gh pr create --title "Fix CVE-2026-1234" --body "patch"')
    assert reason and "public-surface" in reason and "`CVE id`" in reason


def test_public_surface_keyword_in_pr_body_denied():
    assert dispatch('gh pr create --title "fix" --body "patches a SQL injection"') is not None


def test_public_surface_clean_pr_create_allowed():
    assert dispatch('gh pr create --title "Add retry policy" --body "implements an AIP"') is None


@pytest.mark.parametrize(
    "body",
    [
        "prevents SSRF in the connection test endpoint",
        "blocks path traversal in the log endpoint",
    ],
)
def test_public_surface_class_names_denied(body):
    reason = dispatch(f'gh pr create --title "fix" --body "{body}"')
    assert reason and "public-surface" in reason


def test_public_surface_scans_comments_too():
    # A comment is as public as the PR it is on.
    assert dispatch('gh pr comment 5 --body "this looks like a SQL injection risk"') is not None


def test_public_surface_override_comes_only_from_the_hook_environment(monkeypatch):
    cmd = 'gh pr create --title "Fix CVE-2026-1234" --body "x"'
    assert dispatch(f"MAGPIE_ALLOW_EMBARGO_TERMS=1 {cmd}") is not None
    monkeypatch.setenv("MAGPIE_ALLOW_EMBARGO_TERMS", "1")
    assert dispatch(cmd) is None


def test_public_surface_fails_closed_on_an_internal_error(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(agent_guard, "find_forbidden_terms", broken)
    reason = dispatch('gh pr create --title "Add retry policy" --body "x"')
    assert reason and "could not check" in reason


@pytest.mark.parametrize("value", ["0", "no", "off", "false", "true", "yes", "1 ", "01"])
def test_public_surface_override_must_be_exactly_1(monkeypatch, value):
    monkeypatch.setenv("MAGPIE_ALLOW_EMBARGO_TERMS", value)
    assert dispatch('gh pr create --title "Fix CVE-2026-1234" --body "x"') is not None


def _public_surface_module():
    spec = importlib.util.spec_from_file_location(
        "public_surface_reader", SECURITY_GUARDS / "public_surface.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_public_surface_reads_only_regular_files_of_bounded_size(tmp_path):
    guard = _public_surface_module()
    regular = tmp_path / "msg.txt"
    regular.write_text("Fix CVE-2026-1234", encoding="utf-8")
    assert guard._read_file(str(regular)) == "Fix CVE-2026-1234"
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    start = time.monotonic()
    # No writer: a blocking open would hang the hook.
    assert guard._read_file(str(fifo)) is None
    assert time.monotonic() - start < 1
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * (guard.MAX_FILE_BYTES + 1))
    assert guard._read_file(str(big)) is None
    linked = tmp_path / "linked"
    linked.symlink_to("/dev/zero")
    assert guard._read_file(str(linked)) is None
    assert guard._read_file(str(tmp_path)) is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_public_surface_blocks_a_fifo_message_file(tmp_path):
    os.mkfifo(tmp_path / "msg")
    start = time.monotonic()
    reason = agent_guard.dispatch("git commit -F msg", cwd=str(tmp_path))
    assert reason and "cannot be read" in reason
    assert time.monotonic() - start < 2


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
@pytest.mark.parametrize(
    "command",
    [
        "gh gist create --public up",
        "gh gist edit abc --add up",
        "gh release upload v1 up -R org/proj",
        "gh release create v1 up -R org/proj --notes x",
        "gh issue develop 5 -R org/proj up",
    ],
)
@pytest.mark.parametrize("kind", ["fifo", "large", "device"])
def test_public_surface_blocks_a_file_word_it_cannot_read(tmp_path, command, kind):
    # A word that names a file is read; one that exists but cannot be read blocks,
    # whether gh uploads it or only the scan reads it.
    target = tmp_path / "up"
    if kind == "fifo":
        os.mkfifo(target)
    elif kind == "large":
        target.write_text("x" * _public_surface_module().MAX_FILE_BYTES + " CVE-2026-1234", encoding="utf-8")
    else:
        target.symlink_to("/dev/zero")
    start = time.monotonic()
    reason = agent_guard.dispatch(command, cwd=str(tmp_path))
    assert reason and "`up`, cannot be read" in reason
    assert time.monotonic() - start < 2


def test_public_surface_a_directory_blocks_only_where_gh_uploads_it(tmp_path):
    # gh reads no plain word of `gh issue develop` as a file, so a directory there passes;
    # a directory gh is asked to upload cannot be checked.
    (tmp_path / "up").mkdir()
    assert agent_guard.dispatch("gh issue develop 5 -R org/proj up", cwd=str(tmp_path)) is None
    reason = agent_guard.dispatch("gh gist create --public up", cwd=str(tmp_path))
    assert reason and "cannot be read" in reason


def test_public_surface_lookups_share_one_deadline_across_segments(monkeypatch, tmp_path):
    # Tracker comments whose exemption lookups are slow, then a public pull request:
    # the line must be decided within one budget, and the public command blocked.
    monkeypatch.chdir(tmp_path)
    world = github({TRACKER: _manifest()}, {TRACKER})
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.5)
    monkeypatch.setattr(agent_guard, "_run", _slow(world, 0.2))
    line = " ; ".join(
        [f'gh issue comment {i} -R {TRACKER} -b "CVE-2026-1234"' for i in range(4)]
        + ['gh pr create -R apache/airflow -t "Fix CVE-2026-1234" -b x']
    )
    start = time.monotonic()
    reason = agent_guard.dispatch(line, cwd=str(tmp_path))
    assert time.monotonic() - start < 1.2
    assert reason and "public-surface" in reason


def _remote_world(remotes):
    stub = github({TRACKER: _manifest()}, {TRACKER})

    def run(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        if _without_lookup_options(args) == ["git", "remote", "-v"]:
            stub.calls.append(args)
            return remotes
        return stub(args, cwd, timeout)

    run.calls = stub.calls
    return run


def _checkout(tmp_path, url):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {url}\n', encoding="utf-8")


def test_public_surface_remote_pass_reads_git_remote(monkeypatch, tmp_path):
    _checkout(tmp_path, "https://github.com/other/lib.git")
    remotes = (
        "origin\thttps://github.com/other/lib.git (fetch)\norigin\tgit@github.com:other/lib.git (push)\n"
    )
    monkeypatch.setattr(agent_guard, "_run", _remote_world(remotes))
    assert agent_guard.dispatch('git commit -m "Fix CVE-2026-1234"', cwd=str(tmp_path)) is None
    # git resolves the push URL to the upstream (`pushurl`, `insteadOf`): scanned.
    pushes_upstream = (
        "origin\thttps://github.com/other/lib.git (fetch)\norigin\tgit@github.com:apache/airflow (push)\n"
    )
    monkeypatch.setattr(agent_guard, "_run", _remote_world(pushes_upstream))
    assert agent_guard.dispatch('git commit -m "Fix CVE-2026-1234"', cwd=str(tmp_path)) is not None
    # A local-path remote names no repository: scanned.
    monkeypatch.setattr(agent_guard, "_run", _remote_world("origin\t/srv/lib (fetch)\n"))
    assert agent_guard.dispatch('git commit -m "Fix CVE-2026-1234"', cwd=str(tmp_path)) is not None


def test_public_surface_no_remote_pass_where_the_harness_named_no_directory(monkeypatch, tmp_path):
    _checkout(tmp_path, "https://github.com/other/lib.git")
    monkeypatch.chdir(tmp_path)
    world = _remote_world("origin\thttps://github.com/other/lib.git (fetch)\n")
    monkeypatch.setattr(agent_guard, "_run", world)
    # The hook's own directory is only where the session started.
    assert dispatch('git commit -m "Fix CVE-2026-1234"') is not None
    assert world.calls == []
    assert agent_guard.dispatch('git commit -m "Fix CVE-2026-1234"', cwd=str(tmp_path)) is None


def test_public_surface_no_remote_pass_for_gh(monkeypatch, tmp_path):
    _checkout(tmp_path, "https://github.com/other/lib.git")
    world = _remote_world("origin\thttps://github.com/other/lib.git (fetch)\n")
    monkeypatch.setattr(agent_guard, "_run", world)
    assert agent_guard.dispatch('gh pr create -t "Fix CVE-2026-1234" -b x', cwd=str(tmp_path)) is not None
    assert world.calls == []


def test_remote_repositories_parse_git_remote(monkeypatch, tmp_path):
    lines = (
        "a\thttps://github.com/Org/One.git (fetch)\n"
        "a\tssh://git@github.com/org/two (push)\n"
        "b\tgit@github.com:org/three.git (fetch)\n"
        "c\tgit://github.com:9418/org/four/ (fetch)\n"
    )
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: lines)
    ctx = agent_guard.GuardContext(agent_guard.split_segments("true", cwd=str(tmp_path))[0])
    assert ctx.remote_repositories() == {"org/one", "org/two", "org/three", "org/four"}
    # a remote on another host, or behind an ssh host alias, may be another
    # repository of the same name on github.com, where the lookups ask
    for bad in (
        "",
        "a\t/srv/repo (fetch)\n",
        "a\thttps://github.com/org (fetch)\n",
        "a\tgit@alias:org/proj.git (fetch)\n",
        "a\thttps://ghe.example.com/org/proj.git (fetch)\n",
        "garbage\n",
    ):
        monkeypatch.setattr(
            agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None, out=bad: out
        )
        ctx = agent_guard.GuardContext(agent_guard.split_segments("true", cwd=str(tmp_path))[0])
        assert ctx.remote_repositories() is None, bad
    seg = agent_guard.split_segments("GIT_DIR=/x true", cwd=str(tmp_path))[0]
    assert agent_guard.GuardContext(seg).remote_repositories() is None


@pytest.mark.parametrize("name", ["GIT", "Git", "Gh", "GH.EXE", "/usr/bin/GIT", "SUDO"])
def test_command_name_reads_guarded_names_in_any_case(name):
    assert agent_guard.command_name(name) == name.rsplit("/", 1)[-1].lower().removesuffix(".exe")


def test_command_name_keeps_other_names_as_written():
    assert agent_guard.command_name("Rscript") == "Rscript"


def _manifest(tracker="airflow-s/airflow-s", private=None, upstream="apache/airflow"):
    rows = f"| Key | Value | Purpose |\n|---|---|---|\n| `tracker_repo` | `{tracker}` | |\n"
    if upstream:
        rows += f"| `upstream_repo` | `{upstream}` | |\n"
    if private is not None:
        rows += f"| `private_repos` | {private} | |\n"
    return rows


def _without_lookup_options(args):
    """``args`` of a lookup's ``git`` command without the options every one carries."""
    options = list(agent_guard.GIT_LOOKUP_OPTIONS)
    if args[:1] == ["git"] and args[1 : 1 + len(options)] == options:
        return ["git", *args[1 + len(options) :]]
    return args


def github(manifests, private_repos=()):
    """A `_run` stub for a GitHub that serves each repository's committed project.md
    (``manifests``: repo -> text, or an exception to raise) and reports
    ``private_repos`` as private; anything else is not found. The checkout the
    command runs in has ``manifests["__local__"]`` committed at HEAD, by default
    the tracker's manifest (the adopter's tracker checkout)."""

    def _stub(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        _stub.calls.append(args)
        _stub.cwds.append(cwd)
        if args[:2] == ["git", "show"]:
            local = manifests.get("__local__", manifests.get(TRACKER))
            if isinstance(local, BaseException):
                raise local
            return local
        for a in args:
            if a.startswith("repos/") and a.endswith("/contents/.apache-magpie-overrides/project.md"):
                answer = manifests.get(
                    a[len("repos/") : -len("/contents/.apache-magpie-overrides/project.md")]
                )
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        if args[:2] == ["gh", "api"] and args[-2:] == ["--jq", agent_guard.REPOSITORY_NAMES_JQ]:
            # GitHub gives each repository its own name: no rename, not a fork.
            return json.dumps([args[2][len("repos/") :], None, None])
        if args[:2] == ["gh", "api"] and "--jq" in args and args[2].startswith("repos/"):
            repo = args[2][len("repos/") :]
            return (
                private_repos.get(repo, "private")
                if isinstance(private_repos, dict)
                else ("private" if repo in private_repos else "public")
            )
        return None

    _stub.calls = []
    _stub.cwds = []
    return _stub


TRACKER = "airflow-s/airflow-s"
PRIVATE = "airflow-s/airflow-private"
#: A private repository the tracker lists whose name is the upstream's: the
#: pass for an unrelated repository cannot let a command aimed at it through,
#: so only the private-destination exemption can.
MIRROR = "airflow-s/airflow"
SECURITY_PR = '--title "Fix CVE-2026-1234" --body "backports the SSRF security fix"'


@pytest.fixture
def private_world(monkeypatch, tmp_path):
    for name in ("GH_HOST", "GH_REPO", "GH_CONFIG_DIR", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    # A directory with no checkout: no remote names the repository a bare command acts on.
    monkeypatch.chdir(tmp_path)
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`, `{MIRROR}`"), PRIVATE: _manifest()}
    stub = github(manifests, {TRACKER, PRIVATE, MIRROR})
    monkeypatch.setattr(agent_guard, "_run", stub)
    return stub


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"gh pr create -R {MIRROR} {SECURITY_PR}",
        f"gh pr create --repo={MIRROR} --head fix-1 --draft -B main --label bug --reviewer bob {SECURITY_PR}",
        f"gh pr create -R {MIRROR} --title=Fix --body-file notes.md --no-maintainer-edit --milestone 1",
        f"gh pr edit 7 --repo {TRACKER} {SECURITY_PR}",
        f"gh pr edit --repo {MIRROR} 7 --add-label bug --remove-reviewer bob {SECURITY_PR}",
        f'gh pr comment 7 --repo {MIRROR} --body "CVE-2026-1234"',
        f'gh issue create --repo {TRACKER} --title "CVE-2026-1234" --body "SSRF"',
        f"gh --repo {TRACKER} pr create {SECURITY_PR}",
        f"gh pr edit https://github.com/{TRACKER}/pull/7 {SECURITY_PR}",
        f'gh pr create --repo {TRACKER} --title "Fix CVE-2026-1234 (backport) {{a,b}}"',
    ],
)
def test_public_surface_passes_a_simple_command_on_a_private_destination(private_world, tmp_path, command):
    (tmp_path / "notes.md").write_text("Fix CVE-2026-1234", encoding="utf-8")
    assert dispatch(command) is None


@pytest.mark.parametrize(
    "command",
    [
        f"env gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"command gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"nohup gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"sudo gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"bash -c 'gh pr create --repo {MIRROR} --title \"Fix CVE-2026-1234\"'",
        f"eval 'gh pr create --repo {MIRROR} --title \"Fix CVE-2026-1234\"'",
        f"FOO=1 gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"GH_HOST=ghe.example.com gh pr create --repo {MIRROR} {SECURITY_PR}",
        f"export GH_REPO=apache/airflow; gh pr create --repo {MIRROR} {SECURITY_PR}",
        f'gh pr create --repo {MIRROR} --title "Fix CVE-2026-1234 $HOME"',
        f"gh pr create --repo {MIRROR} --repo {MIRROR} {SECURITY_PR}",
        f"gh pr create --repo {MIRROR} -R {TRACKER} {SECURITY_PR}",
        f'gh pr create --body "-R{MIRROR}" --title "Fix CVE-2026-1234"',
        f"gh pr create -dR {MIRROR} {SECURITY_PR}",
        f"gh pr create -l bug -R {MIRROR} {SECURITY_PR}",
        f"gh pr create --repo {MIRROR} -- {SECURITY_PR}",
        f"gh pr create --repo https://github.com/{MIRROR} {SECURITY_PR}",
        f"gh pr create --repo {MIRROR}/x {SECURITY_PR}",
        f"gh pr comment https://github.com/apache/airflow/pull/7 --repo {MIRROR} --body CVE-2026-1234",
        f"gh pr create {SECURITY_PR}",
    ],
)
def test_public_surface_disqualifiers_keep_the_block(private_world, command):
    reason = dispatch(command)
    assert reason and "public-surface" in reason


@pytest.mark.parametrize("name", ["GH_HOST", "GH_CONFIG_DIR", "GH_ENTERPRISE_TOKEN", "XDG_CONFIG_HOME"])
def test_public_surface_gh_context_in_the_environment_keeps_the_block(private_world, monkeypatch, name):
    monkeypatch.setenv(name, "x")
    assert dispatch(f"gh pr create --repo {TRACKER} {SECURITY_PR}") is not None


@pytest.mark.parametrize("repo", ["apache/airflow", "someone/airflow"])
def test_public_surface_never_exempts_an_upstream_or_a_fork(monkeypatch, tmp_path, repo):
    monkeypatch.chdir(tmp_path)
    manifests = {TRACKER: _manifest(private=f"`{repo}`"), repo: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, repo}))
    assert dispatch(f"gh pr create --repo {repo} {SECURITY_PR}") is not None


def test_public_surface_private_mirror_needs_github_to_report_private(private_world, monkeypatch):
    assert dispatch(f"gh pr create --repo {MIRROR} {SECURITY_PR}") is None
    manifests = {TRACKER: _manifest(private=f"`{MIRROR}`")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER: "private", MIRROR: "internal"}))
    assert dispatch(f"gh pr create --repo {MIRROR} {SECURITY_PR}") is not None


# The pass for a repository unrelated to the upstream. It narrows the scan, so
# the upstream set comes only from the tracker's manifest on GitHub (a local
# manifest may add upstreams, never establish them), and GitHub must report the
# tracker private.


def test_public_surface_passes_an_unrelated_repository(private_world):
    assert dispatch('gh issue create --repo someone/docs --title "CVE-2026-1234" --body "x"') is None


def test_public_surface_unrelated_needs_the_upstream_from_github(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    command = 'gh issue create --repo someone/docs --title "CVE-2026-1234" --body "x"'
    manifests = {"__local__": _manifest(), TRACKER: _manifest(upstream=None)}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    assert dispatch(command) is not None
    # ...and a tracker GitHub reports private
    manifests = {TRACKER: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER: "public"}))
    assert dispatch(command) is not None


def test_public_surface_a_local_upstream_only_widens(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    manifests = {"__local__": _manifest(upstream="someone/docs"), TRACKER: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    assert dispatch('gh issue create --repo someone/docs --title "CVE-2026-1234" --body "x"') is not None
    assert dispatch('gh issue create --repo other/docs --title "CVE-2026-1234" --body "x"') is not None
    assert dispatch('gh issue create --repo someone/site --title "CVE-2026-1234" --body "x"') is None


@pytest.mark.parametrize(
    "failure",
    [
        None,
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        OSError("gone"),
        ValueError("x"),
    ],
)
def test_public_surface_unreadable_manifest_keeps_the_block(monkeypatch, tmp_path, failure):
    monkeypatch.chdir(tmp_path)
    manifests = {TRACKER: failure, "__local__": _manifest(private=f"`{MIRROR}`")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, MIRROR}))
    for repo in (TRACKER, MIRROR, "someone/docs"):
        reason = dispatch(f"gh pr create --repo {repo} {SECURITY_PR}")
        assert reason and "public-surface" in reason


def test_public_surface_asks_github_only_when_needed(private_world):
    # No hits: nothing to exempt, nothing asked.
    assert dispatch(f'gh pr create --repo {TRACKER} --title "Add retry" --body "x"') is None
    # Hits, but the command does not qualify: nothing asked.
    assert dispatch(f"gh pr create -l bug --repo {TRACKER} {SECURITY_PR}") is not None
    assert dispatch(f"FOO=1 gh pr create --repo {TRACKER} {SECURITY_PR}") is not None
    assert private_world.calls == []


def test_public_surface_tracker_comes_from_the_local_checkout(monkeypatch, tmp_path):
    # A private repository whose own manifest names itself the tracker is not exempt:
    # the tracker is the one the local checkout's committed manifest names.
    monkeypatch.chdir(tmp_path)
    rogue = "someone/airflow"
    manifests = {TRACKER: _manifest(), rogue: _manifest(tracker=rogue)}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, rogue}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is not None
    # Run from the rogue repository's checkout, whose HEAD names itself, it is.
    local = dict(manifests, __local__=_manifest(tracker=rogue))
    monkeypatch.setattr(agent_guard, "_run", github(local, {TRACKER, rogue}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is None
    # ...but a public one never is.
    monkeypatch.setattr(agent_guard, "_run", github(local, {TRACKER}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is not None


@pytest.mark.parametrize("local", [None, "no table here", _manifest(tracker="TODO: e.g. `foo-s/foo-s`")])
def test_public_surface_no_local_tracker_no_exemption(monkeypatch, tmp_path, local):
    monkeypatch.chdir(tmp_path)
    manifests = {TRACKER: _manifest(private=f"`{MIRROR}`"), "__local__": local}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, MIRROR}))
    for repo in (TRACKER, MIRROR, "someone/docs"):
        assert dispatch(f"gh pr create --repo {repo} {SECURITY_PR}") is not None


def _ctx():
    return agent_guard.GuardContext(agent_guard.split_segments("true", cwd=os.getcwd())[0])


def test_private_destination_tracker_and_private_repos_entry(private_world):
    ctx = _ctx()
    assert ctx.private_destination(TRACKER) is True
    assert ctx.private_destination(PRIVATE.upper()) is True
    assert ctx.private_destination("airflow-s/unlisted") is False


@pytest.mark.parametrize("repo", ["apache/airflow", "someone/airflow", "apache/magpie"])
def test_private_destination_refuses_the_public_side(monkeypatch, repo):
    manifests = {TRACKER: _manifest(private=f"`{repo}`")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, repo}))
    assert _ctx().private_destination(repo) is False


def test_private_destination_upstream_comes_from_both_manifests(monkeypatch):
    # The local manifest may only add upstreams; the GitHub one keeps its own.
    manifests = {
        TRACKER: _manifest(private="`airflow-s/x`, `someone/x`"),
        "__local__": _manifest(private=None, upstream="apache/x"),
    }
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, "airflow-s/x", "someone/x"}))
    assert _ctx().private_destination("someone/x") is False
    assert _ctx().private_destination("airflow-s/x") is True


def test_private_destination_needs_github_to_report_private(monkeypatch):
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER: "private", PRIVATE: "public"}))
    assert _ctx().private_destination(PRIVATE) is False


def test_private_destination_needs_the_head_manifest(monkeypatch):
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), "__local__": None}
    stub = github(manifests, {TRACKER, PRIVATE})
    monkeypatch.setattr(agent_guard, "_run", stub)
    assert _ctx().private_destination(TRACKER) is False
    assert _ctx().private_destination(PRIVATE) is False
    assert [a for a in stub.calls if a[:2] != ["git", "show"]] == []


def test_private_destination_refuses_a_tracker_github_manifest_naming_another(monkeypatch):
    manifests = {
        TRACKER: _manifest(tracker="airflow-s/other", private=f"`{PRIVATE}`"),
        "__local__": _manifest(),
    }
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, PRIVATE}))
    assert _ctx().private_destination(TRACKER) is False
    assert _ctx().private_destination(PRIVATE) is False


@pytest.mark.parametrize("repo", [None, "", "not-a-slug", "a/b/c", "https://github.com/a/b"])
def test_private_destination_refuses_a_malformed_repo_without_asking(private_world, repo):
    assert _ctx().private_destination(repo) is False
    assert private_world.calls == []


def _slow(stub, delay):
    """``stub`` answering only after ``delay`` seconds."""

    def _run(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        time.sleep(delay)
        return stub(args, cwd)

    return _run


def test_private_destination_refuses_a_true_answer_after_the_budget(monkeypatch):
    world = github({TRACKER: _manifest(private=f"`{PRIVATE}`")}, {TRACKER, PRIVATE})
    monkeypatch.setattr(agent_guard, "_run", _slow(world, 0))
    assert _ctx().private_destination(PRIVATE) is True
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.2)
    monkeypatch.setattr(agent_guard, "_run", _slow(world, 0.3))
    start = time.monotonic()
    assert _ctx().private_destination(PRIVATE) is False
    assert time.monotonic() - start < 1


POSIX_SH = pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="lookup children here run POSIX /bin/sh"
)


def _gone(pid, within):
    """Whether process ``pid`` exits within ``within`` seconds; it is killed otherwise."""
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    os.kill(pid, 9)
    return False


@POSIX_SH
def test_private_destination_kills_a_lookup_at_the_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.3)
    real_run = agent_guard._run
    pidfile = tmp_path / "pid"

    def run(args, cwd=None, timeout=agent_guard.GUARD_TIMEOUT, spawn=None):
        # The child's own timer never fires: only the waiting thread can kill it.
        return real_run(
            ["sh", "-c", f'echo $$ > "{pidfile}"; exec sleep 5'], cwd=cwd, timeout=60, spawn=spawn
        )

    monkeypatch.setattr(agent_guard, "_run", run)
    start = time.monotonic()
    assert _ctx().private_destination(TRACKER) is False
    assert time.monotonic() - start < 1
    # Killed before `private_destination` returns; the grace is only for the
    # kernel to tear the process down.
    assert _gone(int(pidfile.read_text()), 0.2), "the lookup's child outlived the deadline"


@POSIX_SH
def test_private_destination_no_started_lookup_child_outlives_the_hook(tmp_path):
    """The OpenCode hook in its own process, with a `gh` that has started but never answers in time."""
    repo = tmp_path / "repo"
    (repo / ".apache-magpie-overrides").mkdir(parents=True)
    (repo / ".apache-magpie-overrides" / "project.md").write_text(_manifest(), encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "manifest"], check=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    pids = tmp_path / "pids"
    (bindir / "gh").write_text(
        f'#!/bin/sh\n[ "$1" = warm ] && exit 0\necho $$ >> "{pids}"\nexec sleep 20\n', encoding="utf-8"
    )
    (bindir / "gh").chmod(0o755)
    # The first start of a new script can be slow (macOS assesses it), and
    # a `gh` still starting at the deadline never writes its pid.
    subprocess.run([bindir / "gh", "warm"], check=True, timeout=30)
    gdir = tmp_path / "guards.d"
    gdir.mkdir()
    (gdir / "private.py").write_text(
        'TRIGGERS = ["gh"]\n'
        "def guard(ctx):\n"
        "    return 'private' if ctx.private_destination(ctx.opt('-R', '--repo')) else None\n",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k not in ("GH_HOST", "GH_REPO", "GH_CONFIG_DIR")}
    env |= {
        "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
        "MAGPIE_GUARD_DIRS": str(gdir),
        "PYTHONPATH": str(Path(agent_guard.__file__).parents[1]),
    }
    # `python -m agent_guard --opencode`, with a shorter budget so the test is quick,
    # finding the fake `gh` that `find_program` skips as a file below the checkout.
    hook = (
        "import shutil, sys, agent_guard; agent_guard.PRIVATE_DESTINATION_BUDGET = 1.0; "
        "agent_guard.find_program = lambda name, cwd=None: shutil.which(name); "
    )
    run = "sys.exit(agent_guard.opencode_main())"
    # The child's own timer fires just after the deadline, a race against the
    # hook's exit; with that timer pushed out, only the hook can kill the child.
    late_timer = (
        "real = agent_guard._run; agent_guard._run = lambda *a, **k: real(*a, **{**k, 'timeout': 60}); "
    )
    event = json.dumps({"command": f"gh pr view 1 --repo {TRACKER}", "cwd": str(repo)})
    for script in (hook + run, hook + late_timer + run):
        pids.unlink(missing_ok=True)
        done = subprocess.run(
            [sys.executable, "-c", script],
            input=event,
            text=True,
            cwd=repo,
            env=env,
            capture_output=True,
            timeout=30,
        )
        assert done.returncode == 0, done
        # The fake `gh` ran (the deadline was not spent before it) ...
        assert pids.exists(), done
        # ... and did not survive the hook.
        for pid in pids.read_text().split():
            assert _gone(int(pid), 0.2), "a lookup child outlived the hook"


def _late_timer(monkeypatch):
    """``_run`` with the child's own timer pushed out: only the deadline can kill it."""
    real_run = agent_guard._run

    def run(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        return real_run(args, cwd=cwd, timeout=60, spawn=spawn)

    monkeypatch.setattr(agent_guard, "_run", run)


@POSIX_SH
def test_private_destination_does_not_wait_for_a_slow_child_start(monkeypatch, tmp_path):
    """A child whose start stalls past the deadline, as on a hung mount on PATH,
    does not hold up the answer, and while the process still runs it does not
    survive it either."""
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.3)
    _late_timer(monkeypatch)
    real_popen = subprocess.Popen
    children = []
    started = threading.Event()

    def slow_popen(args, **kwargs):
        try:
            time.sleep(1.5)
            child = real_popen(["sh", "-c", "exec sleep 20"], **kwargs)
            children.append(child)
            return child
        finally:
            started.set()

    monkeypatch.setattr(agent_guard.subprocess, "Popen", slow_popen)
    start = time.monotonic()
    assert _ctx().private_destination(TRACKER) is False
    assert time.monotonic() - start < 0.8
    assert started.wait(5)
    (child,) = children
    try:
        # Started after the deadline, so killed by the lookup that started it.
        assert child.wait(timeout=1) == -9
    finally:
        child.kill()
        child.wait()


def test_private_destination_starts_no_child_after_the_deadline(monkeypatch):
    """A lookup still in Python at the deadline starts no ``git`` / ``gh`` after it."""
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.2)
    real_run = agent_guard._run
    real_popen = subprocess.Popen
    popened = []
    done = threading.Event()

    def popen(args, **kwargs):
        popened.append(args)
        return real_popen(args, **kwargs)

    def run(args, cwd=None, timeout=None, spawn=None):
        try:
            time.sleep(0.5)
            return real_run([sys.executable, "-c", ""], cwd=cwd, timeout=60, spawn=spawn)
        finally:
            done.set()

    monkeypatch.setattr(agent_guard.subprocess, "Popen", popen)
    monkeypatch.setattr(agent_guard, "_run", run)
    assert _ctx().private_destination(TRACKER) is False
    assert done.wait(5)
    assert popened == []


@POSIX_SH
def test_private_destination_kills_what_a_wrapper_started_at_the_deadline(monkeypatch, tmp_path):
    """A ``gh`` that runs the real tool without ``exec`` loses that process too."""
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.3)
    real_run = agent_guard._run
    pidfile = tmp_path / "pid"

    def run(args, cwd=None, timeout=None, spawn=None):
        return real_run(
            ["sh", "-c", f'sleep 20 & echo $! > "{pidfile}"; wait'], cwd=cwd, timeout=60, spawn=spawn
        )

    monkeypatch.setattr(agent_guard, "_run", run)
    assert _ctx().private_destination(TRACKER) is False
    assert _gone(int(pidfile.read_text()), 0.5), "the wrapper's own child outlived the deadline"


@POSIX_SH
def test_lookup_timeout_kills_what_a_wrapper_started(tmp_path):
    pidfile = tmp_path / "pid"
    args = ["sh", "-c", f'sleep 20 & echo $! > "{pidfile}"; wait']
    assert agent_guard._run(args, timeout=0.3, spawn=agent_guard._PrivateLookups().spawn) is None
    assert _gone(int(pidfile.read_text()), 0.5), "the wrapper's own child outlived its timeout"


def test_private_destination_refuses_a_late_visibility_answer(monkeypatch):
    """Only the last lookup is slow; it ignores its timeout and then says private.
    The wait for the lookup thread itself has to end at the deadline."""
    world = github({TRACKER: _manifest(private=f"`{PRIVATE}`")}, {TRACKER, PRIVATE})

    def run(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        answer = world(args, cwd)
        if "--jq" in args:
            time.sleep(1.5)
        return answer

    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.2)
    monkeypatch.setattr(agent_guard, "_run", run)
    start = time.monotonic()
    assert _ctx().private_destination(PRIVATE) is False
    assert time.monotonic() - start < 1
    assert [a for a in world.calls if "--jq" in a]


@pytest.fixture
def private_destination_guard(monkeypatch, tmp_path):
    """Only a guard denying a ``gh`` segment whose one ``--repo`` is a private destination."""
    gdir = tmp_path / "guards.d"
    gdir.mkdir()
    (gdir / "private.py").write_text(
        'TRIGGERS = ["gh"]\n'
        "def guard(ctx):\n"
        "    repo = ctx.opt('-R', '--repo')\n"
        "    if repo and ctx.private_destination(repo):\n"
        "        return 'private ' + repo\n"
        "    return None\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(gdir))


def test_private_destination_one_deadline_per_dispatched_command(monkeypatch, private_destination_guard):
    # Every lookup succeeds, slowly; GitHub reports each repository public.
    repos = [f"airflow-s/r{i}" for i in range(4)]
    world = github({TRACKER: _manifest(private=", ".join(f"`{r}`" for r in repos))}, {TRACKER})
    monkeypatch.setattr(agent_guard, "PRIVATE_DESTINATION_BUDGET", 0.5)
    monkeypatch.setattr(agent_guard, "_run", _slow(world, 0.15))
    start = time.monotonic()
    assert dispatch(" ; ".join(f"gh pr view 1 --repo {r}" for r in repos)) is None
    # A budget per context would let each segment's lookups run in turn.
    assert time.monotonic() - start < 0.9
    time.sleep(0.2)
    assert len(world.calls) < 6


def test_private_destination_answers_once_per_dispatched_command(monkeypatch, private_destination_guard):
    world = github({TRACKER: _manifest(private=f"`{PRIVATE}`")}, {TRACKER})
    monkeypatch.setattr(agent_guard, "_run", world)
    assert dispatch(f"gh pr view 1 --repo {PRIVATE} ; gh pr view 2 --repo {PRIVATE.upper()}") is None
    # The tracker's visibility as well: only a private tracker may list a repository.
    assert [a[:3] for a in world.calls if "--jq" in a] == [
        ["gh", "api", f"repos/{TRACKER}"],
        ["gh", "api", f"repos/{PRIVATE}"],
    ]
    # A failed manifest fetch is kept for the command too.
    world = github({TRACKER: None, "__local__": _manifest()}, {TRACKER, PRIVATE})
    monkeypatch.setattr(agent_guard, "_run", world)
    assert dispatch(f"gh pr view 1 --repo {PRIVATE} ; gh pr view 2 --repo {TRACKER}") is None
    assert len([a for a in world.calls if any("/contents/" in x for x in a)]) == 1


def test_private_destination_reads_the_head_manifest_once_per_dispatched_command(
    monkeypatch, private_destination_guard
):
    world = github({TRACKER: _manifest(private="`airflow-s/r0`, `airflow-s/r1`")}, {TRACKER})
    monkeypatch.setattr(agent_guard, "_run", world)
    assert dispatch(" ; ".join(f"gh pr view 1 --repo airflow-s/r{i}" for i in range(3))) is None
    assert len([a for a in world.calls if a[:2] == ["git", "show"]]) == 1
    assert dispatch("gh pr view 1 --repo airflow-s/r0") is None
    assert len([a for a in world.calls if a[:2] == ["git", "show"]]) == 2


def test_private_destination_failed_manifest_fetch_ends_with_the_command(monkeypatch):
    answers = [None, _manifest(private=f"`{PRIVATE}`")]

    def run(args, cwd=None, timeout=None, spawn=None):
        args = _without_lookup_options(args)
        if args[:2] == ["git", "show"]:
            return _manifest()
        if "--jq" in args:
            return "private"
        # A third fetch would fail: the successful read must come from the cache.
        return answers.pop(0) if answers else None

    monkeypatch.setattr(agent_guard, "_run", run)
    ctx = _ctx()
    assert ctx.private_destination(PRIVATE) is False
    assert ctx.private_destination(PRIVATE) is False
    ctx = _ctx()
    assert ctx.private_destination(PRIVATE) is True
    assert answers == []
    assert ctx.private_destination(TRACKER) is True
    assert ctx._lookups.manifests == {TRACKER: _manifest(private=f"`{PRIVATE}`")}


def test_private_destination_matches_ascii_before_lowercasing(monkeypatch):
    # U+212A KELVIN SIGN lowercases to an ASCII "k".
    kelvin = "airflow-s/\u212aafka"
    world = github({TRACKER: _manifest(private="`airflow-s/kafka`")}, {TRACKER, "airflow-s/kafka"})
    monkeypatch.setattr(agent_guard, "_run", world)
    assert _ctx().private_destination("airflow-s/Kafka") is True
    world.calls.clear()
    assert _ctx().private_destination(kelvin) is False
    assert world.calls == []
    assert agent_guard._config_slugs(f"`{kelvin}`") == set()


def test_private_destination_local_manifest_cannot_drop_the_github_upstream(monkeypatch):
    manifests = {
        TRACKER: _manifest(private="`someone/airflow`", upstream="apache/airflow"),
        "__local__": _manifest(upstream="apache/x"),
    }
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, "someone/airflow"}))
    assert _ctx().private_destination("someone/airflow") is False


def test_private_destination_reads_the_head_manifest_in_the_context_cwd(private_world, tmp_path):
    ctx = agent_guard.GuardContext(agent_guard.split_segments("true", cwd=str(tmp_path))[0])
    assert ctx.private_destination(PRIVATE) is True
    assert private_world.calls[0][:2] == ["git", "show"]
    assert private_world.cwds == [str(tmp_path)] * len(private_world.calls)


@pytest.mark.parametrize("command", ["true", "GH_REPO=apache/airflow true", "export GIT_DIR=/x; true"])
def test_private_destination_refuses_an_unknown_or_redirected_directory(private_world, tmp_path, command):
    cwd = None if command == "true" else str(tmp_path)
    ctx = agent_guard.GuardContext(agent_guard.split_segments(command, cwd=cwd)[-1])
    assert ctx.cwd is None or ctx.repository_redirected
    assert ctx.private_destination(TRACKER) is False
    assert private_world.calls == []


def test_private_destination_budget_is_below_every_shipped_hook_timeout():
    def timeouts(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("timeout", "timeoutSec"):
                    yield value
                yield from timeouts(value)
        elif isinstance(node, list):
            for value in node:
                yield from timeouts(value)

    found = []
    for path in (
        REPO_ROOT / "plugins" / "magpie-agent-guard" / "hooks" / "hooks.json",
        REPO_ROOT / "plugins" / "magpie-setup" / "templates" / "snapshot-agent-guard-hooks.json",
        REPO_ROOT / "plugins" / "magpie-setup" / "templates" / "grok-agent-guard-hook.json",
    ):
        found += list(timeouts(json.loads(path.read_text(encoding="utf-8"))))
    assert found
    assert agent_guard.PRIVATE_DESTINATION_BUDGET < min(found)


def test_verified_upstreams_come_from_the_tracker_manifest_on_github(monkeypatch):
    manifests = {TRACKER: _manifest(), "__local__": _manifest(upstream="apache/airflow-site")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    # The local manifest adds to the set GitHub establishes.
    assert _ctx().verified_upstreams() == {"apache/airflow", "apache/airflow-site"}
    # GitHub's manifest names none: any repository may be the upstream.
    manifests[TRACKER] = _manifest(upstream=None)
    assert _ctx().verified_upstreams() is None
    # A public repository can name itself a tracker too.
    manifests[TRACKER] = _manifest()
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER: "public"}))
    assert _ctx().verified_upstreams() is None


def test_verified_upstreams_need_a_known_unredirected_directory(private_world):
    seg = agent_guard.split_segments("true && cd x && gh pr view", cwd=os.getcwd())[-1]
    assert agent_guard.GuardContext(seg).verified_upstreams() is None
    seg = agent_guard.split_segments("GH_REPO=a/b gh pr view", cwd=os.getcwd())[-1]
    assert agent_guard.GuardContext(seg).verified_upstreams() is None
    assert private_world.calls == []


def test_private_destination_reads_each_manifest_once(private_world):
    assert dispatch(f"gh pr create --repo {PRIVATE} {SECURITY_PR}") is None
    fetched = [a for a in private_world.calls if any("/contents/" in x for x in a)]
    # Only the tracker's manifest is fetched from GitHub; the target's is never read.
    assert fetched == [
        [
            "gh",
            "api",
            f"repos/{TRACKER}/contents/.apache-magpie-overrides/project.md",
            "-H",
            "Accept: application/vnd.github.raw",
        ]
    ]
    assert [a for a in private_world.calls if a[:2] == ["git", "show"]] == [
        ["git", "show", "HEAD:.apache-magpie-overrides/project.md"]
    ]


@pytest.mark.parametrize("prefix", ["env ", "env -i ", "env FOO=1 ", "command ", "env command "])
def test_prefix_wrappers_reach_the_mention_guard(monkeypatch, prefix):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    reason = dispatch(f'{prefix}gh pr comment 5 --body "<!-- pr-triage --> @bob please review"')
    assert reason and "bob" in reason and "mention" in reason


def test_an_override_on_env_still_counts(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(gh_stub(author="alice")))
    assert (
        dispatch('env MAGPIE_ALLOW_MENTIONS=1 gh pr comment 5 --body "<!-- pr-triage --> @bob ping"') is None
    )


# --- lefthook hooks-path guard (skill-owned) ------------------------------- #

FRAMEWORK_HOOKS = "~/.claude/git-hooks"


def hooks_path_stub(value):
    def handler(args):
        if args[:2] == ["git", "config"]:
            return value
        return None

    return handler


@pytest.mark.parametrize("hooks_path", [FRAMEWORK_HOOKS, "~/.claude-config/git-hooks"])
@pytest.mark.parametrize(
    "command, flag",
    [
        ("lefthook install --force", "--force"),
        ("lefthook install -f", "--force"),
        ("lefthook install --force=true", "--force"),
        ("lefthook install --force=1", "--force"),
        ("lefthook install --reset-hooks-path", "--reset-hooks-path"),
        ("lefthook install --reset-hooks-path=true", "--reset-hooks-path"),
        ("lefthook install -r", "--reset-hooks-path"),
        ("lefthook install -fr", "--force"),
        ("lefthook install -fr=false", "--force"),
        ("lefthook install -rf=false", "--reset-hooks-path"),
        ("lefthook --verbose install --force", "--force"),
        ("./node_modules/.bin/lefthook install --force", "--force"),
        ("lefthook --colors off install --force", "--force"),
        ("lefthook --colors off install -r", "--reset-hooks-path"),
        ("lefthook install pre-commit --force", "--force"),
        ("npx lefthook install --force", "--force"),
        ("npx -y lefthook@1.11.0 install -f", "--force"),
        ("npx @evilmartians/lefthook install --force", "--force"),
        ("npm exec -- lefthook install --force", "--force"),
        ("pnpm exec lefthook install --reset-hooks-path", "--reset-hooks-path"),
        ("pnpm --filter app exec lefthook install -f", "--force"),
        ("pnpm dlx lefthook install --force", "--force"),
        ("yarn exec lefthook install -f", "--force"),
        ("yarn dlx lefthook install --force", "--force"),
        ("bunx lefthook install -r", "--reset-hooks-path"),
        ("env CI=1 npx lefthook --colors off install --force", "--force"),
        ("npx -c 'lefthook install --force'", "--force"),
        ("npm exec -c 'lefthook install --force'", "--force"),
        ("npm exec --call='lefthook install -f'", "--force"),
        ("pnpm exec --shell-mode 'lefthook install -r'", "--reset-hooks-path"),
        ("pnpm exec bash -c 'lefthook install --force'", "--force"),
        ("npx sh -c 'cd app && lefthook install --force'", "--force"),
        ("corepack pnpm exec lefthook install --force", "--force"),
        ("npx.cmd lefthook install --force", "--force"),
        ("pnpm.CMD exec lefthook install -r", "--reset-hooks-path"),
        ("lefthook.bat install --force", "--force"),
        ("bun -c bunfig.toml x lefthook install --force", "--force"),
        ("pnpm --filter sh exec lefthook install --force", "--force"),
    ],
)
def test_lefthook_destructive_install_denied(monkeypatch, hooks_path, command, flag):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(hooks_path)))
    reason = dispatch(command)
    assert reason and "lefthook-hooks-path" in reason and flag in reason


@pytest.mark.parametrize(
    "command",
    [
        "lefthook install",
        "lefthook install --verbose",
        "lefthook run pre-commit",
        "lefthook --version",
        "lefthook --colors off install",
        "npx lefthook install",
        "npx lefthook run pre-commit --force",
        "npm install --save-dev lefthook --force",
        "pnpm add -D lefthook",
        "npx prettier --write install",
        "npx -c 'lefthook install'",
        "npx -c 'prettier --write .'",
        "pnpm exec bash -c 'lefthook run pre-commit'",
        "corepack pnpm exec lefthook install",
    ],
)
def test_lefthook_plain_invocations_allowed(monkeypatch, command):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(FRAMEWORK_HOOKS)))
    assert dispatch(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "lefthook install --force=false",
        "lefthook install --reset-hooks-path=false",
        "lefthook install -f=false",
    ],
)
def test_lefthook_switched_off_destructive_flag_allowed(monkeypatch, command):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(FRAMEWORK_HOOKS)))
    assert dispatch(command) is None


def test_lefthook_destructive_install_allowed_for_another_global_path(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub("/opt/other-hooks")))
    assert dispatch("lefthook install --force") is None


def test_lefthook_destructive_install_allowed_without_a_global_path(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(None)))
    assert dispatch("lefthook install --reset-hooks-path") is None


def test_lefthook_destructive_install_override(monkeypatch):
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(FRAMEWORK_HOOKS)))
    assert dispatch("MAGPIE_ALLOW_LEFTHOOK_HOOKS_PATH=1 lefthook install --force") is None


def test_lefthook_framework_path_comparison_ignores_case(monkeypatch):
    monkeypatch.setattr(os.path, "normcase", str.lower)
    monkeypatch.setattr(agent_guard, "_run", fake_run(hooks_path_stub(FRAMEWORK_HOOKS.upper())))
    reason = dispatch("lefthook install --force")
    assert reason and "lefthook-hooks-path" in reason


# The rules the public-surface scrub shares with the corpus, where a case
# cannot express them: the reason text, the lookups asked, the slug readers.


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("`Org/Proj`", "org/proj"),
        ("org/proj.git", "org/proj"),
        ("https://github.com/org/proj.git", "org/proj"),
        ("git@github.com:org/proj.git", "org/proj"),
        ("github.com/org/proj", "org/proj"),
        ("https://ghe.example.com:8443/org/proj", "ghe.example.com/org/proj"),
        ("git@ghe.example.com:proj", "ghe.example.com/proj"),
        ("github.com/org", "github.com/org"),
        ("org/proj/tree/main", "org/proj/tree/main"),
        ("org/proj?tab=readme", "org/proj"),
        ("https://gitserver/proj", None),
        ("git@gitserver:proj", None),
        ("org//proj", None),
        ("see:", None),
        ("TBD", None),
        ("TODO: org/proj", None),
        ("<owner>/<name>", None),
    ],
)
def test_public_surface_reads_a_local_repository_value(raw, want):
    assert _public_surface_module()._clean_slug(raw) == want


@pytest.mark.parametrize(
    ("repo", "plain"),
    [
        ("org/proj", True),
        ("org/proj.js", True),
        ("org.io/proj", False),
        ("github.com/org", False),
        ("org/proj.git", False),
        ("org/proj.wiki", False),
        ("-org/proj", False),
        ("ghe.example.com/org/proj", False),
    ],
)
def test_public_surface_compares_only_a_plain_slug(repo, plain):
    assert _public_surface_module().plain_slug(repo) is plain
    assert agent_guard._plain_repo_slug(repo) is plain


def test_repository_names_reads_the_names_github_gives(monkeypatch, tmp_path):
    answers = {
        "org/one": '["Org/One", null, null]',
        "org/fork": '["org/fork", "up/proj", "up/proj"]',
        "org/short": '["org/short"]',
        "org/num": '["org/num", 5, null]',
        "org/bad": "not json",
    }

    def run(args, cwd=None, timeout=None, spawn=None):
        assert args[-2:] == ["--jq", agent_guard.REPOSITORY_NAMES_JQ]
        return answers.get(args[2].removeprefix("repos/"))

    monkeypatch.setattr(agent_guard, "_run", run)
    ctx = agent_guard.GuardContext(agent_guard.split_segments("true", cwd=str(tmp_path))[0])
    assert ctx.repository_names("org/one") == ("org/one",)
    assert ctx.repository_names("org/fork") == ("org/fork", "up/proj", "up/proj")
    for repo in ("org/short", "org/num", "org/bad", "org/missing", "org/proj.git", "Org/One"):
        assert ctx.repository_names(repo) is None, repo


def test_lookups_never_fetch_a_missing_object(monkeypatch, tmp_path):
    calls = []

    def run(args, cwd=None, timeout=None, spawn=None):
        calls.append(args)
        return None

    monkeypatch.setattr(agent_guard, "_run", run)
    ctx = agent_guard.GuardContext(agent_guard.split_segments("true", cwd=str(tmp_path))[0])
    assert ctx.private_destination(TRACKER) is False
    assert ctx.remote_repositories() is None
    git = [a for a in calls if a[0] == "git"]
    assert git and all(a[1] == "--no-lazy-fetch" for a in git)
    assert {"protocol.ext.allow=never", "protocol.file.allow=never"} <= set(agent_guard._GIT_SAFE_CONFIG)


def _tracker_checkout(tmp_path, tracker):
    _checkout(tmp_path, f"https://github.com/{tracker}.git")
    local = tmp_path / ".apache-magpie-local"
    local.mkdir()
    (local / "project.md").write_text(
        f"| Key | Value |\n|---|---|\n| `tracker_repo` | `{tracker}` |\n| `upstream_repo` | `apache/airflow` |\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("tracker", "hinted"), [(TRACKER, True), ("ghe.example.com/airflow-s/airflow-s", False)]
)
def test_public_surface_names_the_tracker_only_when_plain(monkeypatch, tmp_path, tracker, hinted):
    _tracker_checkout(tmp_path, tracker)
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    reason = agent_guard.dispatch('gh pr create -t "Fix CVE-2026-1234" -b x', cwd=str(tmp_path))
    assert reason and "public-surface" in reason
    assert ("name it explicitly: `--repo" in reason) is hinted
    if hinted:
        assert f"`--repo {tracker}`" in reason


def test_public_surface_says_why_where_the_harness_named_no_directory(monkeypatch, tmp_path):
    _tracker_checkout(tmp_path, TRACKER)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    reason = dispatch('git commit -m "Fix CVE-2026-1234"')
    assert reason and "could not be determined" in reason and "--repo" not in reason
    reason = dispatch('gh pr create -t "Fix CVE-2026-1234" -b x')
    assert reason and f"`--repo {TRACKER}`" in reason
    # Run where the harness named the directory, a git command is a remote-pass candidate instead.
    reason = agent_guard.dispatch('git commit -m "Fix CVE-2026-1234"', cwd=str(tmp_path))
    assert reason and "could not be determined" not in reason


def test_public_surface_explains_a_framework_name_it_could_not_place(monkeypatch, tmp_path):
    _checkout(tmp_path, "https://github.com/apache/magpie.git")
    local = tmp_path / ".apache-magpie-local"
    local.mkdir()
    (local / "project.md").write_text(
        "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    reason = dispatch('git commit -m "fix(generate-cve-json): tidy"')
    assert reason and "framework name" in reason
    # Established as the framework, it passes; a real term gets no hint.
    assert agent_guard.dispatch('git commit -m "fix(generate-cve-json): tidy"', cwd=str(tmp_path)) is None
    reason = dispatch('git commit -m "Fix CVE-2026-1234"')
    assert reason and "framework name" not in reason


# --- the spellings gh accepts for the same call ---------------------------- #


@pytest.mark.parametrize(
    "command",
    [
        'gh pr new --title "Fix path traversal" --body x',
        'gh pr create -dt "Fix path traversal" -b x',
        'gh pr create -t x -db "Fix path traversal"',
        'gh pr create -t x -dwb"Fix path traversal"',
        "gh pr create -t x -dF {body}",
        "gh pr create -t x -dF{body}",
    ],
)
def test_public_surface_reads_every_spelling_of_a_pull_request(monkeypatch, tmp_path, command):
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    body = tmp_path / "body.md"
    body.write_text("Fixes a path traversal.\n")
    reason = dispatch(command.format(body=body))
    assert reason and "public-surface" in reason and "path traversal" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create -t x --body-file -",
        "gh pr create -t x -dF -",
        "gh pr create -t x -F /dev/stdin",
        "MAGPIE_ALLOW_MENTIONS=1 gh pr edit 5 --body-file -",
        "gh pr create --fill",
        "gh pr create -f",
        "gh pr create -df",
        "gh pr create --fill-first --title x",
        "gh pr create --fill-verbose --body x",
    ],
)
def test_public_surface_refuses_pull_request_text_it_cannot_read(monkeypatch, command):
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    reason = dispatch(command)
    assert reason and "public-surface" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create -t x -b y --draft",
        "gh pr create -t -df -b y",  # `-df` is the title
        "gh pr edit 5 --add-label area:docs",
    ],
)
def test_public_surface_lets_readable_pull_request_text_through(monkeypatch, command):
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None, timeout=None, spawn=None: None)
    assert dispatch(command) is None


TRIAGE_POST = "gh pr comment {target} --body '<!-- pr-triage --> @alice thanks'"
READY_ADD = "gh pr edit {target} --add-label 'ready for maintainer review'"


def _record_lookups(monkeypatch):
    calls = []

    def handler(args):
        calls.append(list(args))
        if args[:3] == ["gh", "pr", "view"]:
            return "alice" if "author" in args else "deadbeefcafebabe1234"
        return "0" if args[:2] == ["gh", "api"] else None

    monkeypatch.setattr(agent_guard, "_run", fake_run(handler))
    return calls


@pytest.mark.parametrize("command", [TRIAGE_POST, READY_ADD])
@pytest.mark.parametrize(
    "target",
    [
        "5 --repo acme/product",
        "5 --repo github.com/acme/product",
        "5 --repo https://github.com/acme/product",
        "https://github.com/acme/product/pull/5",
        "https://github.com/acme/product/pull/5/files --repo acme/product",
    ],
)
def test_a_github_pull_request_is_looked_up_by_its_plain_name(monkeypatch, command, target):
    calls = _record_lookups(monkeypatch)
    assert dispatch(command.format(target=target)) is None
    views = [c[:6] for c in calls if c[:3] == ["gh", "pr", "view"]]
    assert views == [["gh", "pr", "view", "5", "--repo", "acme/product"]]


@pytest.mark.parametrize("command", [TRIAGE_POST, READY_ADD])
@pytest.mark.parametrize(
    "target",
    [
        "5 --repo example.invalid/acme/product",
        "5 -Rexample.invalid/acme/product",
        "5 --repo https://example.invalid/acme/product",
        "5 --repo git@example.invalid:acme/product.git",
        "5 --repo github.com.example.invalid/acme/product",
        "5 --repo acme/..",
        "https://example.invalid/acme/product/pull/5",
        "HTTPS://example.invalid/acme/product/pull/5",
        "https://github.com@example.invalid/acme/product/pull/5",
        "https://example.invalid/acme/product/pull/5 --repo acme/product",
    ],
)
def test_a_pull_request_on_another_host_is_not_looked_up(monkeypatch, command, target):
    """The lookup runs before the command is approved, so it never sends what the command spells."""
    calls = _record_lookups(monkeypatch)
    reason = dispatch(command.format(target=target))
    assert reason and ("could not be verified" in reason or "could not resolve the repository" in reason)
    assert [c for c in calls if c[:3] == ["gh", "pr", "view"]] == []
    assert not any("example.invalid" in arg for c in calls for arg in c)


ISSUE_WRITE = "gh api {endpoint} -X PATCH -f body='Fixes a path traversal'"
ISSUE_READY_WRITE = "gh api {endpoint} -X POST -f labels[]='ready for maintainer review'"


@pytest.mark.parametrize(
    ("endpoint", "looked_up"),
    [
        ("repos/acme/product/issues/5/labels", "repos/acme/product/issues/5"),
        ("/repos/acme/product/issues/5/labels", "repos/acme/product/issues/5"),
        ("'repos/{owner}/{repo}/issues/5/labels'", "repos/acme/product/issues/5"),
    ],
)
def test_an_api_ready_label_checks_its_issue_by_its_api_path(monkeypatch, tmp_path, endpoint, looked_up):
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        if args[:3] == ["gh", "repo", "view"]:
            return "acme/product"
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    assert agent_guard.dispatch(ISSUE_READY_WRITE.format(endpoint=endpoint), cwd=str(tmp_path)) is None
    assert [c for c in calls if c[:2] == ["gh", "api"]] == [
        ["gh", "api", looked_up, "--jq", ".pull_request != null"]
    ]


def test_public_surface_blocks_disclosure_text_in_a_regular_issue_write(monkeypatch):
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    reason = dispatch(ISSUE_WRITE.format(endpoint="repos/acme/product/issues/5"))
    assert reason and "public-surface" in reason
    assert [c for c in calls if c[:2] == ["gh", "api"]] == []


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.invalid/notes/issues/1",
        "https://api.github.com/repos/acme/product/issues/5",
        "HTTPS://example.invalid/repos/acme/product/issues/5",
        "//example.invalid/repos/acme/product/issues/5",
        "repos/acme/product/issues/5?x=1",
        "repos/acme/product%2Fextra/issues/5",
        "repos/acme/./issues/5",
        "repos/acme/product/issues/5/",
        "repos/acme/product/extra/issues/5",
        "repositories/42/issues/5",
        "repos/acme/product/issues/notes",
    ],
)
def test_public_surface_does_not_probe_an_endpoint_when_blocking_issue_write(monkeypatch, endpoint):
    """A blocked write's endpoint is not sent as a lookup before the block."""
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    reason = dispatch(ISSUE_WRITE.format(endpoint=f"'{endpoint}'"))
    assert reason and "public-surface" in reason
    assert [c for c in calls if c[:2] == ["gh", "api"]] == []


@pytest.mark.parametrize(
    "endpoint",
    [
        "repos/acme/product/issues/5/comments",
        "repos/acme/product/issues/5/labels/ready",
        "repos/acme/product/pulls/5",
        "https://example.invalid/notes/issues/1",
    ],
)
def test_an_unrecognized_api_write_endpoint_is_not_looked_up(monkeypatch, tmp_path, endpoint):
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    assert agent_guard.dispatch(ISSUE_READY_WRITE.format(endpoint=f"'{endpoint}'"), cwd=str(tmp_path)) is None
    assert [c for c in calls if c[:2] == ["gh", "api"]] == []


def test_mark_ready_without_a_number_checks_the_current_pull_request(monkeypatch):
    def handler(args):
        if args[:3] == ["gh", "repo", "view"]:
            return "o/r"
        if args[:3] == ["gh", "pr", "view"] and "number" in args:
            return "5"
        return _mark_ready_handler("2")(args)

    monkeypatch.setattr(agent_guard, "_run", fake_run(handler))
    reason = dispatch('gh pr edit --add-label "ready for maintainer review"')
    assert reason and "awaiting approval" in reason


@pytest.mark.parametrize("repo", ["", " --repo o/r"])
def test_mark_ready_refuses_a_pull_request_it_cannot_name(monkeypatch, repo):
    def handler(args):
        return "o/r" if args[:3] == ["gh", "repo", "view"] else None

    monkeypatch.setattr(agent_guard, "_run", fake_run(handler))
    reason = dispatch(f'gh pr edit{repo} --add-label "ready for maintainer review"')
    assert reason and "which pull request" in reason
