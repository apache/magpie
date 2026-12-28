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
import os
import sys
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
        "MAGPIE_ALLOW_SECURITY_LANG",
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
    assert (SECURITY_GUARDS / "security_language.py").is_file()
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
    import json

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
    import json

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
    import json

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


# --- security-language guard (skill-owned) --------------------------------- #


def test_security_cve_in_pr_create_denied():
    reason = dispatch('gh pr create --title "Fix CVE-2026-1234" --body "patch"')
    assert reason and "security" in reason.lower()


def test_security_keyword_in_pr_body_denied():
    assert dispatch('gh pr create --title "fix" --body "patches a SQL injection"') is not None


def test_security_clean_pr_create_allowed():
    assert dispatch('gh pr create --title "Add retry policy" --body "implements an AIP"') is None


@pytest.mark.parametrize(
    "body",
    [
        "prevents SSRF in the connection test endpoint",
        "blocks path traversal in the log endpoint",
    ],
)
def test_security_class_names_denied(body):
    # The vulnerability class is embargoed on a public PR (AGENTS.md); the
    # skill's 5c list forbids the same names.
    reason = dispatch(f'gh pr create --title "fix" --body "{body}"')
    assert reason and "security-language" in reason


def test_security_language_in_comment_allowed():
    # Comments are out of scope (avoids colliding with the triage security warning).
    assert dispatch('gh pr comment 5 --body "this looks like a SQL injection risk"') is None


def test_security_override():
    cmd = 'MAGPIE_ALLOW_SECURITY_LANG=1 gh pr create --title "Fix CVE-2026-1234" --body "x"'
    assert dispatch(cmd) is None


def _manifest(tracker="airflow-s/airflow-s", private=None, upstream="apache/airflow"):
    rows = f"| Key | Value | Purpose |\n|---|---|---|\n| `tracker_repo` | `{tracker}` | |\n"
    if upstream:
        rows += f"| `upstream_repo` | `{upstream}` | |\n"
    if private is not None:
        rows += f"| `private_repos` | {private} | |\n"
    return rows


def github(manifests, private_repos=()):
    """A `_run` stub for a GitHub that serves each repository's committed project.md
    (``manifests``: repo -> text, or an exception to raise) and reports
    ``private_repos`` as private; anything else is not found. The checkout the
    command runs in has ``manifests["__local__"]`` committed at HEAD, by default
    the tracker's manifest (the adopter's tracker checkout)."""

    def _stub(args, cwd=None):
        _stub.calls.append(args)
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
        if args[:2] == ["gh", "api"] and "--jq" in args and args[2].startswith("repos/"):
            repo = args[2][len("repos/") :]
            return (
                private_repos.get(repo, "private")
                if isinstance(private_repos, dict)
                else ("private" if repo in private_repos else "public")
            )
        return None

    _stub.calls = []
    return _stub


TRACKER = "airflow-s/airflow-s"
PRIVATE = "airflow-s/airflow-private"
SECURITY_PR = '--title "Fix CVE-2026-1234" --body "backports the SSRF security fix"'


@pytest.fixture
def private_world(monkeypatch):
    for name in ("GH_HOST", "GH_REPO", "GH_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), PRIVATE: _manifest()}
    stub = github(manifests, {TRACKER, PRIVATE})
    monkeypatch.setattr(agent_guard, "_run", stub)
    return stub


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"gh pr create -R {PRIVATE} {SECURITY_PR}",
        f"gh pr create --repo={PRIVATE} --head fix-1 --draft -B main -l bug -a alice -r bob {SECURITY_PR}",
        f"gh pr create -R {PRIVATE} --title=Fix --body-file notes.md --no-maintainer-edit -m 1 -p board",
        f"gh pr edit 7 --repo {TRACKER} {SECURITY_PR}",
        f"gh pr edit --repo {PRIVATE} 7 --add-label bug --remove-reviewer bob {SECURITY_PR}",
    ],
)
def test_security_language_passes_a_plain_pr_on_a_private_destination(
    private_world, tmp_path, monkeypatch, command
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.md").write_text("Fix CVE-2026-1234", encoding="utf-8")
    assert dispatch(command) is None


@pytest.mark.parametrize(
    "command",
    [
        f"env gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"command gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"bash -c 'gh pr create --repo {TRACKER} --title \"Fix CVE-2026-1234\"'",
        f"FOO=1 gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"GH_HOST=ghe.example.com gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"true; gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"true && gh pr create --repo {TRACKER} {SECURITY_PR}",
        f"true\ngh pr create --repo {TRACKER} {SECURITY_PR}",
        f'gh pr create --repo {TRACKER} --title "Fix CVE-2026-1234 {{a,b}}"',
        f'gh pr create --repo {TRACKER} --title "Fix CVE-2026-1234 $HOME"',
        f'gh pr create --repo {TRACKER} --title "Fix CVE-2026-1234 (backport)"',
        f'gh pr create --repo {TRACKER} --title "Fix CVE-2026-1234" > out.txt',
        f"gh pr create --repo {TRACKER} --fill-first {SECURITY_PR}",
        f"gh pr create --repo {TRACKER} --repo {TRACKER} {SECURITY_PR}",
        f"gh pr create --repo {TRACKER} -R {PRIVATE} {SECURITY_PR}",
        f'gh pr create --body "-R{TRACKER}" --title "Fix CVE-2026-1234"',
        f"gh pr create -dR {TRACKER} {SECURITY_PR}",
        f"gh pr create --repo {TRACKER} extra {SECURITY_PR}",
        f"gh pr edit https://github.com/{TRACKER}/pull/7 {SECURITY_PR}",
        f"gh pr edit 7 8 --repo {TRACKER} {SECURITY_PR}",
        f"gh --repo {TRACKER} pr create {SECURITY_PR}",
        f"gh pr create --repo https://github.com/{TRACKER} {SECURITY_PR}",
        f"gh pr create --repo {TRACKER}/x {SECURITY_PR}",
        f"gh pr create {SECURITY_PR}",
    ],
)
def test_security_language_disqualifiers_keep_the_block(private_world, command):
    reason = dispatch(command)
    assert reason and "security-language" in reason


def test_security_language_explicit_repo_refuses_wrapped_lines():
    """`sudo` and `eval` lines never reach the guard as `gh pr` (agent-guard does
    not unwrap them); the exemption's own parser refuses them as well."""
    from types import SimpleNamespace

    spec = importlib.util.spec_from_file_location(
        "security_language_under_test", SECURITY_GUARDS / "security_language.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def ctx(line, wrapped=False, env=None):
        return SimpleNamespace(seg=SimpleNamespace(command=line, wrapped=wrapped, env=env or {}))

    plain = f"gh pr create --repo {TRACKER} --title Fix"
    assert module._explicit_repo(ctx(plain)) == TRACKER
    for line in (f"sudo {plain}", f"eval {plain}", f"exec {plain}", f"nohup {plain}"):
        assert module._explicit_repo(ctx(line)) is None, line
    assert module._explicit_repo(ctx(plain, wrapped=True)) is None
    assert module._explicit_repo(ctx(plain, env={"X": "1"})) is None


@pytest.mark.parametrize("name", ["GH_HOST", "GH_REPO", "GH_CONFIG_DIR"])
def test_security_language_gh_context_in_the_environment_keeps_the_block(private_world, monkeypatch, name):
    monkeypatch.setenv(name, "x")
    assert dispatch(f"gh pr create --repo {TRACKER} {SECURITY_PR}") is not None


def test_security_language_repository_listing_itself_is_ignored(monkeypatch):
    repo = "someone/public-repo"
    manifests = {TRACKER: _manifest(), repo: _manifest(private=f"`{repo}`")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, repo}))
    assert dispatch(f"gh pr create --repo {repo} {SECURITY_PR}") is not None


@pytest.mark.parametrize("repo", ["apache/airflow", "someone/airflow", "apache/magpie"])
def test_security_language_never_exempts_upstream_fork_or_framework(monkeypatch, repo):
    manifests = {TRACKER: _manifest(private=f"`{repo}`"), repo: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, repo}))
    assert dispatch(f"gh pr create --repo {repo} {SECURITY_PR}") is not None


def test_security_language_private_mirror_under_the_tracker_owner(monkeypatch):
    mirror = "airflow-s/airflow"
    manifests = {TRACKER: _manifest(private=f"`{mirror}`"), mirror: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, mirror}))
    assert dispatch(f"gh pr create --repo {mirror} {SECURITY_PR}") is None
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    assert dispatch(f"gh pr create --repo {mirror} {SECURITY_PR}") is not None


def test_security_language_needs_github_to_report_private(monkeypatch):
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), PRIVATE: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    assert dispatch(f"gh pr create --repo {PRIVATE} {SECURITY_PR}") is not None
    monkeypatch.setattr(agent_guard, "_run", github({"someone/x": _manifest(tracker="someone/x")}))
    assert dispatch(f"gh pr create --repo someone/x {SECURITY_PR}") is not None


@pytest.mark.parametrize(
    "cell",
    ["TODO: e.g. `foo-s/x`", "e.g. `foo-s/x`", "`<owner/name>`", "*TODO*", "`foo-s/x` (see notes)"],
)
def test_security_language_placeholder_cells_declare_nothing(monkeypatch, cell):
    manifests = {TRACKER: _manifest(private=cell), "foo-s/x": _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, "foo-s/x"}))
    assert dispatch(f"gh pr create --repo foo-s/x {SECURITY_PR}") is not None


@pytest.mark.parametrize(
    "failure",
    [
        None,
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        OSError("gone"),
        ValueError("x"),
    ],
)
def test_security_language_unreadable_manifest_keeps_the_block(monkeypatch, failure):
    manifests = {TRACKER: failure, PRIVATE: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, PRIVATE}))
    for repo in (TRACKER, PRIVATE):
        reason = dispatch(f"gh pr create --repo {repo} {SECURITY_PR}")
        assert reason and "security-language" in reason


def test_security_language_internal_visibility_is_not_private(monkeypatch):
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), PRIVATE: _manifest()}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER: "private", PRIVATE: "internal"}))
    assert dispatch(f"gh pr create --repo {PRIVATE} {SECURITY_PR}") is not None
    assert dispatch(f"gh pr create --repo {TRACKER} {SECURITY_PR}") is None


def test_security_language_asks_github_only_when_needed(private_world):
    # No hits: nothing to exempt, nothing asked.
    assert dispatch(f'gh pr create --repo {TRACKER} --title "Add retry" --body "x"') is None
    # Hits, but the command does not qualify (or names the framework): nothing asked.
    assert dispatch(f"gh pr create --repo {TRACKER} --fill-first {SECURITY_PR}") is not None
    assert dispatch(f"gh pr create --repo apache/magpie {SECURITY_PR}") is not None
    assert private_world.calls == []


def _guard_module():
    spec = importlib.util.spec_from_file_location(
        "security_language_under_test", SECURITY_GUARDS / "security_language.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_security_language_lookups_share_one_budget(monkeypatch):
    import threading
    from types import SimpleNamespace

    module = _guard_module()
    monkeypatch.setattr(module, "LOOKUP_BUDGET", 0.2)
    for name in ("GH_HOST", "GH_REPO", "GH_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    release = threading.Event()

    def slow_run(args):
        release.wait(5)
        return None

    ctx = SimpleNamespace(
        seg=SimpleNamespace(command=f"gh pr create --repo {TRACKER} --title x", wrapped=False, env={}),
        run=slow_run,
    )
    try:
        assert module._exempt(ctx) is False
    finally:
        release.set()


def test_security_language_failed_manifest_fetch_is_not_cached():
    from types import SimpleNamespace

    module = _guard_module()
    answers = [None, "text"]
    ctx = SimpleNamespace(run=lambda args: answers.pop(0))
    assert module._manifest(ctx, TRACKER) is None
    assert module._manifest(ctx, TRACKER) == "text"
    assert module._manifest(ctx, TRACKER) == "text"


def test_security_language_reads_each_manifest_once(private_world):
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


def test_security_language_tracker_comes_from_the_local_checkout(monkeypatch):
    # A private repository whose own manifest names itself the tracker is not exempt:
    # the tracker is the one the local checkout's committed manifest names.
    rogue = "someone/private-thing"
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), rogue: _manifest(tracker=rogue)}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, PRIVATE, rogue}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is not None
    # Run from the rogue repository's checkout, whose HEAD names itself, it is.
    local = dict(manifests, __local__=_manifest(tracker=rogue))
    monkeypatch.setattr(agent_guard, "_run", github(local, {TRACKER, PRIVATE, rogue}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is None
    # ...but a public one never is.
    monkeypatch.setattr(agent_guard, "_run", github(local, {TRACKER, PRIVATE}))
    assert dispatch(f"gh pr create --repo {rogue} {SECURITY_PR}") is not None


def test_security_language_tracker_must_confirm_itself_on_github(monkeypatch):
    # Local HEAD names X the tracker, but X's committed manifest on GitHub does not.
    other = "someone/elsewhere"
    for remote in (None, _manifest(tracker=other), "no table here"):
        manifests = {"__local__": _manifest(), TRACKER: remote}
        monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
        assert dispatch(f"gh pr create --repo {TRACKER} {SECURITY_PR}") is not None
    # An upstream named only in the tracker's GitHub manifest is refused as well.
    manifests = {"__local__": _manifest(upstream=None), TRACKER: _manifest(upstream="airflow-s/airflow-s")}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER}))
    assert dispatch(f"gh pr create --repo {TRACKER} {SECURITY_PR}") is not None


@pytest.mark.parametrize("local", [None, "no table here", _manifest(tracker="TODO: e.g. `foo-s/foo-s`")])
def test_security_language_no_local_tracker_no_exemption(monkeypatch, local):
    manifests = {TRACKER: _manifest(private=f"`{PRIVATE}`"), "__local__": local}
    monkeypatch.setattr(agent_guard, "_run", github(manifests, {TRACKER, PRIVATE}))
    for repo in (TRACKER, PRIVATE):
        assert dispatch(f"gh pr create --repo {repo} {SECURITY_PR}") is not None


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
def test_security_language_is_read_in_every_spelling(tmp_path, command):
    body = tmp_path / "body.md"
    body.write_text("Fixes a path traversal.\n")
    reason = dispatch(command.format(body=body))
    assert reason and "security-language" in reason and "path traversal" in reason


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
def test_security_language_refuses_text_it_cannot_read(command):
    reason = dispatch(command)
    assert reason and "security-language" in reason and "cannot be checked" in reason
    assert dispatch(f"MAGPIE_ALLOW_SECURITY_LANG=1 {command}") is None


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --fill --title x --body y",
        "gh pr create -t x -b y --draft",
        "gh pr create -t -df -b y",  # `-df` is the title
        "gh pr edit 5 --add-label area:docs",
        "gh pr create --web",
    ],
)
def test_security_language_lets_readable_text_through(command):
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


@pytest.mark.parametrize(
    ("endpoint", "looked_up"),
    [
        ("repos/acme/product/issues/5", "repos/acme/product/issues/5"),
        ("/repos/acme/product/issues/5", "repos/acme/product/issues/5"),
        ("'repos/{owner}/{repo}/issues/5'", "repos/{owner}/{repo}/issues/5"),
    ],
)
def test_an_issue_edit_is_looked_up_by_its_plain_path(monkeypatch, endpoint, looked_up):
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    assert dispatch(ISSUE_WRITE.format(endpoint=endpoint)) is None
    assert [c[2] for c in calls if c[:2] == ["gh", "api"]] == [looked_up]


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
def test_no_other_issue_endpoint_is_requested(monkeypatch, endpoint):
    """The lookup runs before the call is approved, so it never sends what the call spells."""
    calls = []

    def run(args, *_, **__):
        calls.append(list(args))
        return "false"

    monkeypatch.setattr(agent_guard, "_run", run)
    reason = dispatch(ISSUE_WRITE.format(endpoint=f"'{endpoint}'"))
    assert reason and "security-language" in reason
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
