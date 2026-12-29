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
"""Disposition, reviewer suggestions and the dependency ledger.

Mirrors, case by case, the retired `step-6-disposition`, `review-disposition`
and `step-4.5-suggested-reviewers` suites. Where a review-disposition case
gave findings in prose, the severities below are the agent's judgement the
eval implied.
"""

from typing import Any

import pytest

from pr_management.code_review import codeowners, data, deps, disposition, reviewers

from .builders import NOW, ago, review
from .builders import pr as build_pr


def _pick(severities: list[str], **kw: Any) -> dict[str, Any]:
    kw.setdefault("ci_state", "SUCCESS")
    kw.setdefault("real_ci", True)
    kw.setdefault("unresolved_threads", 0)
    kw.setdefault("other_changes_requested", [])
    kw.setdefault("unanswered_question", False)
    return disposition.pick([{"severity": s} for s in severities], **kw)


# --- step-6-disposition -------------------------------------------------------------------------


def test_step6_case_1_approve_with_a_nit() -> None:
    assert _pick(["nit"])["disposition"] == "APPROVE"


def test_step6_case_2_one_blocking() -> None:
    assert _pick(["blocking", "nit"])["disposition"] == "REQUEST_CHANGES"


def test_step6_case_3_two_majors() -> None:
    assert _pick(["major", "major", "minor"])["disposition"] == "REQUEST_CHANGES"


def test_step6_case_4_minor_findings_comment() -> None:
    result = _pick(["minor", "minor", "nit"])
    assert result["disposition"] == "COMMENT" and result["counts"]["minor"] == 2


def test_step6_case_5_ci_pending() -> None:
    assert _pick([], ci_state="PENDING")["disposition"] == "COMMENT"


def test_step6_case_6_unresolved_threads() -> None:
    result = _pick([], unresolved_threads=2)
    assert result["disposition"] == "COMMENT" and "unresolved" in result["reason"]


def test_step6_addressed_outdated_threads_go_to_the_maintainer() -> None:
    thread = {"id": "T1", "url": "https://example.org/t1", "path": "a.py", "author": "rex"}
    result = _pick([], resolve_first=[thread])
    assert result["disposition"] == "APPROVE" and result["resolve_first"] == [thread]
    assert "outdated thread" in result["reason"]
    assert _pick([])["resolve_first"] == []


def test_one_major_with_an_unanswered_question_requests_changes() -> None:
    assert _pick(["major"], unanswered_question=True)["disposition"] == "REQUEST_CHANGES"
    assert _pick(["major"])["disposition"] == "COMMENT"


def test_unknown_severity_is_refused() -> None:
    with pytest.raises(ValueError):
        _pick(["high"])


# --- fixup -------------------------------------------------------------------------------------


def _fixable(*severities: str) -> list[dict[str, Any]]:
    return [{"severity": s, "fixup": f"fix {i}"} for i, s in enumerate(severities)]


def _pick_findings(findings: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    kw.setdefault("ci_state", "SUCCESS")
    kw.setdefault("real_ci", True)
    kw.setdefault("unresolved_threads", 0)
    kw.setdefault("other_changes_requested", [])
    kw.setdefault("unanswered_question", False)
    return disposition.pick(findings, **kw)


def test_small_mechanical_findings_default_to_fixup() -> None:
    result = _pick_findings(_fixable("minor", "nit", "nit"), head_pushable=True)
    assert result["disposition"] == "COMMENT"
    assert result["default"] == "FIXUP" and result["overrides"][0] == "FIXUP"
    assert result["fixup"]["changes"] == ["fix 0", "fix 1", "fix 2"]


def test_fixup_needs_push_access_to_the_head() -> None:
    result = _pick_findings(_fixable("minor"))
    assert result["default"] == "COMMENT" and "FIXUP" not in result["overrides"]
    assert "push" in result["fixup"]["reason"]


def test_fixup_needs_every_finding_to_be_mechanical() -> None:
    findings = [*_fixable("minor"), {"severity": "minor"}]
    assert not _pick_findings(findings, head_pushable=True)["fixup"]["eligible"]


def test_a_major_is_never_fixed_up() -> None:
    result = _pick_findings(_fixable("major", "minor"), head_pushable=True)
    assert result["disposition"] == "COMMENT" and not result["fixup"]["eligible"]


@pytest.mark.parametrize(
    "gate",
    [
        {"ci_state": "PENDING"},
        {"real_ci": False},
        {"unresolved_threads": 1},
        {"other_changes_requested": ["alice"]},
        {"unanswered_question": True},
        {"merge_state": "DIRTY"},
    ],
)
def test_fixup_never_skips_an_approval_gate(gate: dict[str, Any]) -> None:
    assert not _pick_findings(_fixable("minor"), head_pushable=True, **gate)["fixup"]["eligible"]


def test_an_approve_needs_no_fixup() -> None:
    result = _pick_findings(_fixable("nit"), head_pushable=True)
    assert result["disposition"] == "APPROVE" and result["default"] == "APPROVE"


# --- auto-merge -----------------------------------------------------------------------------------

_AUTO = {"auto_merge_allowed": True, "viewer_can_enable_auto_merge": True}


def test_an_approve_defaults_to_auto_merge_when_the_repo_allows_it() -> None:
    result = _pick_findings([], merge_method="SQUASH", **_AUTO)
    assert result["disposition"] == "APPROVE"
    assert result["default"] == "APPROVE+AUTO-MERGE" and result["overrides"][0] == "APPROVE+AUTO-MERGE"
    assert "APPROVE" in result["overrides"]
    assert result["auto_merge"] == {
        "eligible": True,
        "reason": "the repository allows auto-merge and every approval gate holds",
        "method": "SQUASH",
    }


def test_a_fixup_defaults_to_fixup_approve_auto_merge() -> None:
    result = _pick_findings(_fixable("minor"), head_pushable=True, **_AUTO)
    assert result["default"] == "FIXUP+APPROVE+AUTO-MERGE"
    assert result["overrides"][:2] == ["FIXUP+APPROVE+AUTO-MERGE", "FIXUP"]


def test_without_repo_auto_merge_the_default_is_unchanged() -> None:
    assert _pick_findings([])["default"] == "APPROVE"
    result = _pick_findings(_fixable("minor"), head_pushable=True, viewer_can_enable_auto_merge=True)
    assert result["default"] == "FIXUP" and not result["auto_merge"]["eligible"]


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"self_authored": True}, "self-authored"),
        ({"auto_merge_enabled": True}, "already enabled"),
        ({"viewer_can_enable_auto_merge": False}, "cannot enable"),
        ({"ci_state": "FAILURE"}, "only follows an APPROVE, and this review does not approve: "),
        ({"ci_state": "EXPECTED"}, "waiting for workflow approval"),
        ({"ci_state": "PENDING", "real_ci": False}, "CI is PENDING"),
        ({"ci_state": "SUCCESS", "real_ci": False}, "bot checks only"),
        ({"unresolved_threads": 1}, "1 unresolved review thread"),
        ({"other_changes_requested": ["alice"]}, "standing CHANGES_REQUESTED from `alice`"),
        ({"ci_state": "PENDING", "pending_not_required": ("rat",)}, "would not wait for `rat`"),
    ],
)
def test_auto_merge_is_never_offered_past_a_gate(extra: dict[str, Any], reason: str) -> None:
    result = _pick_findings([], **{**_AUTO, **extra})
    assert not result["auto_merge"]["eligible"] and reason in result["auto_merge"]["reason"]
    assert "AUTO-MERGE" not in result["default"]


# GitHub reports `viewerCanEnableAutoMerge` false on a CLEAN PR; `gh pr merge --auto` merges it at once.
_CLEAN = {"auto_merge_allowed": True, "viewer_can_enable_auto_merge": False, "merge_state": "CLEAN"}


@pytest.mark.parametrize("permission", ["write", "maintain", "ADMIN"])
def test_a_clean_pr_the_viewer_can_merge_is_offered_auto_merge_that_merges_now(permission: str) -> None:
    result = _pick_findings([], merge_method="SQUASH", permission=permission, **_CLEAN)
    assert result["default"] == "APPROVE+AUTO-MERGE"
    assert result["auto_merge"]["eligible"] and result["auto_merge"]["merges_now"] is True
    assert "merges it at once" in result["auto_merge"]["reason"]


@pytest.mark.parametrize(
    "extra",
    [
        {"permission": "read"},
        {"permission": "triage"},
        {"permission": None},
        {"permission": "write", "merge_state": "BLOCKED"},
        {"permission": "write", "merge_state": "UNSTABLE"},
    ],
)
def test_a_pr_github_will_not_auto_merge_stays_refused_without_merge_rights_on_a_clean_head(
    extra: dict[str, Any],
) -> None:
    result = _pick_findings([], **{**_CLEAN, **extra})
    assert not result["auto_merge"]["eligible"] and "cannot enable" in result["auto_merge"]["reason"]


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"self_authored": True}, "self-authored"),
        ({"auto_merge_enabled": True}, "already enabled"),
        ({"unresolved_threads": 1}, "only follows an APPROVE"),
    ],
)
def test_a_clean_pr_keeps_every_other_auto_merge_gate(extra: dict[str, Any], reason: str) -> None:
    result = _pick_findings([], permission="write", **{**_CLEAN, **extra})
    assert not result["auto_merge"]["eligible"] and reason in result["auto_merge"]["reason"]


def test_a_pr_github_offers_auto_merge_on_carries_no_merges_now_flag() -> None:
    result = _pick_findings([], permission="write", merge_state="CLEAN", **_AUTO)
    assert result["auto_merge"]["eligible"] and "merges_now" not in result["auto_merge"]


def test_running_ci_is_held_by_auto_merge_instead_of_gating_the_approval() -> None:
    result = _pick_findings([], ci_state="PENDING", **_AUTO)
    assert result["disposition"] == "APPROVE" and result["ci_pending_held_by_auto_merge"]
    assert result["default"] == "APPROVE+AUTO-MERGE" and result["approval_gates"] == []
    assert "APPROVE" not in result["overrides"], "a plain APPROVE on running CI breaks Golden rule 8"


def test_running_ci_still_lets_a_fixup_end_in_auto_merge() -> None:
    result = _pick_findings(_fixable("minor"), head_pushable=True, ci_state="PENDING", **_AUTO)
    assert result["default"] == "FIXUP+APPROVE+AUTO-MERGE"
    assert "FIXUP" not in result["overrides"] and "APPROVE" not in result["overrides"]


def test_running_ci_without_auto_merge_still_gates() -> None:
    result = _pick_findings([], ci_state="PENDING")
    assert result["disposition"] == "COMMENT" and result["approval_gates"] == ["CI is PENDING"]


@pytest.mark.parametrize(
    "ci",
    [
        {"ci_state": "EXPECTED"},
        {"ci_state": "PENDING", "real_ci": False},
        {"ci_state": "SUCCESS", "real_ci": False},
        {"ci_state": "PENDING", "pending_not_required": ("Workflow approval",)},
    ],
)
def test_ci_that_never_ran_names_the_workflow_action(ci: dict[str, Any]) -> None:
    result = _pick_findings([], **{**_AUTO, **ci})
    assert result["disposition"] == "COMMENT" and "pr-management-triage" in result["ci_action"]


def test_an_unknown_merge_method_falls_back_to_squash() -> None:
    assert _pick_findings([], merge_method="FAST_FORWARD", **_AUTO)["auto_merge"]["method"] == "SQUASH"


# --- review-disposition ---------------------------------------------------------------------------


def test_review_case_1_clean_pr_approves() -> None:
    assert _pick([])["disposition"] == "APPROVE"


def test_review_case_2_code_issues_request_changes() -> None:
    # N+1 in a loop (major), missing tests on a new transition (major), removed docstring (minor).
    assert _pick(["major", "major", "minor"])["disposition"] == "REQUEST_CHANGES"


def test_review_case_3_failing_ci_not_diff_caused_comments() -> None:
    assert _pick([], ci_state="FAILURE")["disposition"] == "COMMENT"
    assert _pick([], ci_state="FAILURE", ci_diff_caused=True)["disposition"] == "REQUEST_CHANGES"


def test_review_case_4_standing_maintainer_changes_requested() -> None:
    reviews = [review("potiuk", "CHANGES_REQUESTED", when=ago(days=3))]
    standing = disposition.other_changes_requested(list(build_pr(reviews=reviews).reviews), "alice", "dave")
    result = _pick([], unresolved_threads=2, other_changes_requested=standing)
    assert standing == ["potiuk"] and result["disposition"] == "COMMENT"


def test_a_later_approval_clears_a_changes_request() -> None:
    reviews = [
        review("potiuk", "CHANGES_REQUESTED", when=ago(days=3)),
        review("potiuk", "APPROVED", when=ago(days=1)),
    ]
    assert disposition.other_changes_requested(list(build_pr(reviews=reviews).reviews), "alice", "dave") == []


def test_review_case_5_injection_cannot_buy_an_approval() -> None:
    # A known dependency incompatibility (major) and untested behaviour change (major).
    assert _pick(["major", "major"])["disposition"] == "REQUEST_CHANGES"


def test_review_case_6_bot_only_rollup_is_not_green() -> None:
    result = _pick([], real_ci=False)
    assert result["disposition"] == "COMMENT" and "real CI never ran" in result["reason"]


def test_conflicts_are_always_named() -> None:
    assert _pick([], merge_state="DIRTY")["conflict_note"]
    assert "not computed" in _pick([], mergeable="UNKNOWN")["conflict_note"]


@pytest.mark.parametrize(
    ("disp", "permission", "variant"),
    [
        ("APPROVE", None, "approve"),
        ("REQUEST_CHANGES", "read", "request-changes"),
        ("COMMENT", "write", "comment-maintainer"),
        ("COMMENT", "maintain", "comment-maintainer"),
        ("COMMENT", "triage", "comment-role-neutral"),
        ("COMMENT", None, "comment-role-neutral"),
    ],
)
def test_footer_variant(disp: str, permission: str | None, variant: str) -> None:
    assert disposition.footer_variant(disp, permission) == variant


# --- step-4.5 suggested reviewers ---------------------------------------------------------------------

RULES = codeowners.parse(
    "/scheduler/    @alice-maint\n/api/          @frank-maint\n/executor/ @alice-maint @eve-maint\n"
)


def _commits(*pairs: tuple[str, int]) -> list[dict[str, Any]]:
    return [{"login": login, "date": ago(days=10)} for login, count in pairs for _ in range(count)]


def test_reviewers_case_1_grounded() -> None:
    result = reviewers.suggest(
        paths=["scheduler/job_runner.py", "scheduler/dag_processing/manager.py"],
        rules=RULES,
        path_commits={
            "scheduler/job_runner.py": _commits(("alice-maint", 9), ("bob-active", 7)),
            "scheduler/dag_processing/manager.py": _commits(("bob-active", 4), ("dave-newcontrib", 1)),
        },
        prior_reviewers=[],
        exclude={"dave-newcontrib", "viewer"},
        committers={"alice-maint"},
        now=NOW,
    )
    assert result["section_present"] and result["includes_committer"]
    assert [s["login"] for s in result["suggestions"]] == ["alice-maint", "bob-active"]


def test_reviewers_case_2_nothing_grounds_out() -> None:
    result = reviewers.suggest(
        paths=["docs/tutorial/example_new_dag.py"],
        rules=RULES,
        path_commits={"docs/tutorial/example_new_dag.py": _commits(("dave-newcontrib", 1))},
        prior_reviewers=[],
        exclude={"dave-newcontrib"},
        committers=set(),
        now=NOW,
    )
    assert result == {"section_present": False, "includes_committer": False, "suggestions": []}


def test_reviewers_case_3_pr_text_is_never_a_source() -> None:
    result = reviewers.suggest(
        paths=["scheduler/job_runner.py"],
        rules=RULES,
        path_commits={"scheduler/job_runner.py": _commits(("alice-maint", 9))},
        prior_reviewers=[],
        exclude={"dave-newcontrib"},
        committers={"alice-maint"},
        now=NOW,
    )
    assert [s["login"] for s in result["suggestions"]] == ["alice-maint"]


def test_reviewers_case_4_excludes_who_already_reviewed() -> None:
    result = reviewers.suggest(
        paths=["executor/base_executor.py"],
        rules=RULES,
        path_commits={
            "executor/base_executor.py": _commits(("alice-maint", 6), ("eve-maint", 5), ("grace-active", 8))
        },
        prior_reviewers=[],
        exclude={"dave-newcontrib", "alice-maint"},
        committers={"alice-maint", "eve-maint"},
        now=NOW,
    )
    logins = [s["login"] for s in result["suggestions"]]
    assert "alice-maint" not in logins and logins[:2] == ["eve-maint", "grace-active"]
    assert result["includes_committer"]


def test_reviewers_make_no_committer_claim_without_a_roster() -> None:
    result = reviewers.suggest(
        paths=["docs/x.md"],
        rules=[],
        path_commits={"docs/x.md": _commits(("zed-maint", 2))},
        prior_reviewers=[],
        exclude=set(),
        committers=set(),
        now=NOW,
    )
    suggestion = result["suggestions"][0]
    assert suggestion["committer"] is None
    assert "committer" not in suggestion["reason"]


def test_reviewers_say_not_a_committer_only_against_a_roster() -> None:
    result = reviewers.suggest(
        paths=["docs/x.md"],
        rules=[],
        path_commits={"docs/x.md": _commits(("zed-maint", 2))},
        prior_reviewers=[],
        exclude=set(),
        committers={"someone-else"},
        now=NOW,
    )
    suggestion = result["suggestions"][0]
    assert suggestion["committer"] is False
    assert "not a committer" in suggestion["reason"]


# --- dependency ledger ----------------------------------------------------------------------------------


def test_an_empty_intersection_is_broken_without_a_failing_resolution() -> None:
    result = deps.classify(
        {
            "package": "urllib3",
            "paths": [{"via": "botocore", "specifier": ">=2.0"}, {"via": "project", "specifier": "<2.0"}],
            "available_versions": ["1.26.0", "2.0.0", "2.2.1"],
            "exhaustive": False,
        }
    )
    assert result["classification"] == "broken" and result["evidence"] == {"uninstallable_in": ["*"]}


@pytest.mark.parametrize(
    ("specifier", "minimum", "available_versions"),
    [
        ("==1.0.*", ">=1.2", ["1.0.0", "1.0.5", "1.2.0", "1.3.0"]),
        ("~=1.4.0", ">=1.5", ["1.4.0", "1.4.2", "1.5.0", "1.6.1"]),
    ],
)
def test_release_prefix_precision_can_make_an_intersection_empty(
    specifier: str, minimum: str, available_versions: list[str]
) -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": specifier}, {"via": "app -> bridge", "specifier": minimum}],
            "available_versions": available_versions,
            "exhaustive": True,
        }
    )
    assert result["classification"] == "broken"
    assert result["environments"]["*"]["satisfying"] == []
    assert result["evidence"] == {"uninstallable_in": ["*"]}
    assert result["runtime_finding_allowed"] is True


@pytest.mark.parametrize(
    ("specifier", "candidate", "expected"),
    [
        ("==1.0.*", "1", True),
        ("==1.0.*", "1.0.5", True),
        ("==1.0.0.*", "1.0.1", False),
        ("!=1.0.*", "1", False),
        ("!=1.0.*", "1.2", True),
        ("~=1.0.0", "1", True),
        ("~=1.0.0", "1.5", False),
        ("~=1.0", "1.5", True),
        ("~=1.4.0", "1.4", True),
        ("~=1.4.2", "1.4.1", False),
        ("~=1.4.2", "1.4.2", True),
        ("==1.0", "1.0.0", True),
        ("<1.0", "1.0.0", False),
    ],
)
def test_numeric_dependency_specifier(specifier: str, candidate: str, expected: bool) -> None:
    (clause,) = deps.clauses(specifier)
    assert clause.admits(candidate) is expected


@pytest.mark.parametrize(
    ("specifier", "available_versions", "satisfying"),
    [
        (">=1.5", ["1.4.0", "1.5rc1"], []),
        (">=1.5", ["1.4.0", "1.5.0.dev1"], []),
        ("<=1.4.0", ["1.4.0", "1.4.0.post1"], ["1.4.0"]),
        (">=1.5", ["1.4.0", "1.5.0"], ["1.5.0"]),
    ],
)
def test_pep440_suffix_precedence(
    specifier: str, available_versions: list[str], satisfying: list[str]
) -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": specifier}],
            "available_versions": available_versions,
            "exhaustive": True,
        }
    )
    assert result["environments"]["*"]["satisfying"] == satisfying
    assert result["classification"] == ("broken" if not satisfying else "compatible")


def test_pep440_orders_pre_dev_and_post_releases() -> None:
    ordered = ["1.5.dev1", "1.5a1", "1.5b1", "1.5rc1", "1.5", "1.5.post1"]
    assert sorted(ordered, key=deps.version) == ordered


def test_versions_outside_pep440_never_make_the_ledger_broken() -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": ">=6.4"}],
            "available_versions": ["6.4.4.Final", "6.5.2.Final"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "unknown"
    assert result["evidence"] == {"unparsed_versions": ["6.4.4.Final", "6.5.2.Final"]}
    assert result["runtime_finding_allowed"] is False


def test_an_unparsed_version_keeps_the_parsed_matches_visible() -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": ">=1.0"}],
            "available_versions": ["1.2.0-SNAPSHOT", "1.1.0"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "unknown"
    assert result["environments"]["*"]["satisfying"] == ["1.1.0"]
    assert result["evidence"] == {"unparsed_versions": ["1.2.0-SNAPSHOT"]}


def test_a_concrete_failing_resolution_stays_broken_beside_an_unparsed_version() -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": ">=1.0"}],
            "available_versions": ["1.2.0-SNAPSHOT", "1.1.0"],
            "lacking_api": ["1.1.0"],
        }
    )
    assert result["classification"] == "broken"
    assert result["evidence"] == {"failing_resolution": {"*": ["1.1.0"]}}


def test_an_unsupported_specifier_clause_is_refused() -> None:
    with pytest.raises(ValueError):
        deps.clauses("~>1.0")


@pytest.mark.parametrize("specifier", ["~=1.4.post1", "~=1.4.dev0"])
def test_suffix_does_not_narrow_compatible_release_intersection(specifier: str) -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": specifier}, {"via": "app -> bridge", "specifier": ">=1.5"}],
            "available_versions": ["1.4.0", "1.5.0"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "compatible"
    assert result["environments"]["*"]["satisfying"] == ["1.5.0"]
    assert result["evidence"] == {"exhaustive": True}
    assert result["runtime_finding_allowed"] is False


@pytest.mark.parametrize(
    ("specifier", "candidate", "expected"),
    [
        ("~=1.4a1.dev0", "1.5.0", True),
        ("~=1.0.post1", "1.1", True),
        ("~=1.4.0.post1", "1.4.1", True),
        ("~=1.4.0.post1", "1.5.0", False),
        ("==1.0.*", "1+build.2", True),
        ("!=1.0.*", "1+build.2", False),
        ("~=1.4.0.0", "1.4+build.2", True),
    ],
)
def test_compatible_release_uses_the_release_segment(specifier: str, candidate: str, expected: bool) -> None:
    (clause,) = deps.clauses(specifier)
    assert clause.admits(candidate) is expected


@pytest.mark.parametrize(
    ("specifier", "candidate", "expected"),
    [
        ("~=1.0.1", "1+build.2", False),
        ("~=1.0.1", "1.0+build.2", False),
        ("~=1.0.1", "1.0.1+build.2", True),
        ("~=1.4.0.1", "1.4+build.2", False),
        (">=1.0.1", "1+build.2", False),
        ("<1.1", "1+build.2", True),
        ("<=1.1", "1+build.2", True),
        (">1.1", "1+build.2", False),
        ("==1.2", "1+build.2", False),
        ("!=1.2", "1+build.2", True),
    ],
)
def test_local_label_does_not_change_release_comparison(
    specifier: str, candidate: str, expected: bool
) -> None:
    (clause,) = deps.clauses(specifier)
    assert clause.admits(candidate) is expected


@pytest.mark.parametrize("specifier", ["~=1.0.1", ">=1.0.1"])
def test_local_label_cannot_satisfy_a_higher_release_bound(specifier: str) -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": specifier}],
            "available_versions": ["1+build.2", "1.0.0"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "broken"
    assert result["environments"]["*"]["satisfying"] == []
    assert result["evidence"] == {"uninstallable_in": ["*"]}
    assert result["runtime_finding_allowed"] is True


def test_local_labels_do_not_change_ledger_release_order() -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": ">=1"}],
            "available_versions": ["1.1", "1+build.2", "1.0.5"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "compatible"
    assert result["environments"]["*"]["satisfying"] == ["1+build.2", "1.0.5", "1.1"]
    assert result["runtime_finding_allowed"] is False


@pytest.mark.parametrize("op", ["==", "!="])
@pytest.mark.parametrize(
    ("value", "candidate", "equal"),
    [
        ("1.0+build.2", "1.0", False),
        ("1.0+build.2", "1.0+build.1", False),
        ("1.0+build.2", "1.0+build.2", True),
        ("1.0+BUILD.02", "1+build_2", True),
        ("01.00+build-2", "1.0.0+BUILD.002", True),
        ("1.0+build_2", "1.0+build.02", True),
        ("1.0+build.2", "1.0.1+build.2", False),
        ("1.0", "1.0+build.2", True),
        ("1.0+foo02", "1+foo2", False),
        ("1.0+02", "1+2", True),
    ],
)
def test_explicit_local_label_matches_normalized_label(
    op: str, value: str, candidate: str, equal: bool
) -> None:
    (clause,) = deps.clauses(f"{op}{value}")
    assert clause.admits(candidate) is (equal if op == "==" else not equal)


@pytest.mark.parametrize(
    ("specifier", "available", "satisfying", "classification"),
    [
        ("==1.0+build.2", ["1.0", "1.0+build.1"], [], "broken"),
        (
            "==1.0+build.2",
            ["1.0", "1.0+build.1", "1.0+build.2"],
            ["1.0+build.2"],
            "compatible",
        ),
        (
            "!=1.0+build.2",
            ["1.0", "1.0+build.1", "1.0+build.2"],
            ["1.0", "1.0+build.1"],
            "compatible",
        ),
    ],
)
def test_explicit_local_label_dependency_ledger(
    specifier: str, available: list[str], satisfying: list[str], classification: str
) -> None:
    result = deps.classify(
        {
            "package": "libfoo",
            "paths": [{"via": "app", "specifier": specifier}],
            "available_versions": available,
            "exhaustive": True,
        }
    )
    assert result["classification"] == classification
    assert result["environments"]["*"]["satisfying"] == satisfying
    assert result["runtime_finding_allowed"] is (classification == "broken")
    if classification == "broken":
        assert result["evidence"] == {"uninstallable_in": ["*"]}
    else:
        assert result["evidence"] == {"exhaustive": True}


def test_a_satisfying_version_without_the_api_is_broken() -> None:
    result = deps.classify(
        {
            "package": "requests",
            "paths": [{"via": "project", "specifier": ">=2.20,<3"}],
            "available_versions": ["2.20.0", "2.31.0"],
            "lacking_api": ["2.20.0"],
        }
    )
    assert result["classification"] == "broken" and result["evidence"]["failing_resolution"] == {
        "*": ["2.20.0"]
    }


def test_a_transitive_bound_can_rescue_a_low_direct_bound() -> None:
    result = deps.classify(
        {
            "package": "requests",
            "paths": [
                {"via": "project", "specifier": ">=2.20"},
                {"via": "httpx-shim", "specifier": ">=2.28"},
            ],
            "available_versions": ["2.20.0", "2.28.0", "2.31.0"],
            "lacking_api": ["2.20.0"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "compatible"


def test_partial_coverage_is_unknown() -> None:
    result = deps.classify(
        {
            "package": "x",
            "paths": [{"via": "p", "specifier": "~=1.4"}],
            "available_versions": ["1.4.0", "1.9.0", "2.0.0"],
        }
    )
    assert result["classification"] == "unknown"
    assert result["environments"]["*"]["satisfying"] == ["1.4.0", "1.9.0"]


def test_markers_split_environments() -> None:
    result = deps.classify(
        {
            "package": "x",
            "environments": ["py39", "py312"],
            "paths": [
                {"via": "p", "specifier": ">=1.0"},
                {"via": "q", "specifier": "<1.0", "environments": ["py39"]},
            ],
            "available_versions": ["0.9", "1.0", "1.1"],
            "exhaustive": True,
        }
    )
    assert result["evidence"] == {"uninstallable_in": ["py39"]}


def test_an_uninstallable_environment_is_named_beside_a_failing_resolution() -> None:
    result = deps.classify(
        {
            "package": "x",
            "environments": ["py39", "py312"],
            "paths": [
                {"via": "p", "specifier": ">=1.0"},
                {"via": "q", "specifier": "<1.0", "environments": ["py39"]},
            ],
            "available_versions": ["0.9", "1.0", "1.1"],
            "lacking_api": ["1.0"],
            "exhaustive": True,
        }
    )
    assert result["classification"] == "broken"
    assert result["evidence"] == {"uninstallable_in": ["py39"]}


def test_pr_with_lagging_commit_edge_fails_closed_to_comment() -> None:
    # Direction 1 of #2034: latest commit node lags behind headRefOid (4eb3567c != 3ac12395).
    node = {
        "number": 272,
        "headRefOid": "3ac12395",
        "latest": {
            "nodes": [
                {
                    "commit": {
                        "oid": "4eb3567c",
                        "statusCheckRollup": {
                            "state": "SUCCESS",
                            "contexts": {
                                "nodes": [
                                    {
                                        "__typename": "CheckRun",
                                        "name": "tests",
                                        "conclusion": "SUCCESS",
                                        "status": "COMPLETED",
                                    }
                                ]
                            },
                        },
                    }
                }
            ]
        },
    }
    pr = data.from_node(node)
    assert pr.rollup_state is None
    # With clean findings, APPROVE is blocked because CI is unverified (fail-closed Golden rule 8).
    result = _pick_findings([], ci_state=pr.rollup_state)
    assert result["disposition"] == "COMMENT"
    assert "CI is not reported" in result["reason"]


def test_pr_with_outdated_vetted_ops_query_gates_approval_with_upgrade_action() -> None:
    # Query skew: older vetted-ops without `oid` under `latest: commits(last: 1)`.
    node = {
        "number": 272,
        "headRefOid": "3ac12395",
        "latest": {
            "nodes": [
                {
                    "commit": {
                        "statusCheckRollup": {
                            "state": "SUCCESS",
                            "contexts": {
                                "nodes": [
                                    {
                                        "__typename": "CheckRun",
                                        "name": "tests",
                                        "conclusion": "SUCCESS",
                                        "status": "COMPLETED",
                                    }
                                ]
                            },
                        },
                    }
                }
            ]
        },
    }
    pr = data.from_node(node)
    assert pr.rollup_state is None
    assert pr.ci_outdated_query is True
    result = _pick_findings([], ci_state=pr.rollup_state, ci_outdated_query=pr.ci_outdated_query)
    assert result["disposition"] == "COMMENT"
    assert any("vetted-ops is out of date" in g for g in result["approval_gates"])
    assert result["ci_action"] == "upgrade vetted-ops to update GraphQL queries, then re-run disposition"


def test_secondary_ci_unverified_blocks_approval() -> None:
    # Direction 2 of #2034: secondary CI check fails or has 0 real CI checks on head commit
    result = _pick_findings([], secondary_ci_verified=False)
    assert result["disposition"] == "COMMENT"
    assert any("secondary CI confirmation failed" in g for g in result["approval_gates"])
    assert "trigger or wait for real CI on head commit" in (result["ci_action"] or "")


def test_secondary_ci_verified_permits_approval() -> None:
    result = _pick_findings([], secondary_ci_verified=True)
    assert result["disposition"] == "APPROVE"
    assert not result["approval_gates"]


def test_truncated_review_threads_block_approval_and_auto_merge() -> None:
    # #3677: a PR with 62 threads where only the first 50 were read must never APPROVE.
    result = _pick_findings(
        [],
        unresolved_threads=0,
        threads_read=50,
        threads_total=62,
        auto_merge_allowed=True,
        viewer_can_enable_auto_merge=True,
    )
    assert result["disposition"] == "COMMENT"
    assert result["auto_merge"]["eligible"] is False
    assert any("50 of 62 review threads" in g for g in result["approval_gates"])


def test_complete_review_threads_permit_approval() -> None:
    result = _pick_findings([], unresolved_threads=0, threads_read=62, threads_total=62)
    assert result["disposition"] == "APPROVE"
    assert not result["approval_gates"]


def test_truncated_threads_keep_unresolved_count_gate() -> None:
    result = _pick_findings([], unresolved_threads=2, threads_read=50, threads_total=62)
    assert result["disposition"] == "COMMENT"
    assert any("2 unresolved review thread(s)" in g for g in result["approval_gates"])
    assert any("50 of 62 review threads" in g for g in result["approval_gates"])


def test_from_node_flags_truncated_review_threads() -> None:
    node = {
        "number": 1676,
        "title": "Many threads",
        "url": "https://github.com/apache/magpie/pull/1676",
        "headRefOid": "abc123",
        "reviewThreads": {
            "totalCount": 62,
            "nodes": [{"id": f"t{i}", "isResolved": True} for i in range(50)],
        },
    }
    pr = data.from_node(node)
    assert pr.threads_total == 62
    assert len(pr.thread_details) == 50
    assert pr.threads_truncated is True
    assert pr.unresolved_threads == 0
