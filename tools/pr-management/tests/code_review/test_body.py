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
"""Composing what gets posted. Mirrors the retired `step-8-mention-scan` and
`step-7b-review-body-attribution` suites case by case.
"""

import json

import pytest

from pr_management.code_review import body, diff

URL = "https://github.com/apache/airflow/blob/main/contributing-docs/05_pull_requests.rst"

# --- step-8 mention scan --------------------------------------------------------------------------


def test_mention_case_1_clean_escaped_body() -> None:
    text = (
        "Approach looks reasonable.\n\n### Worth a second look from\n\n- `@alice-maint` — owner\n"
        "- `@bob-active` — authored 6 of the last 20 commits\n"
    )
    assert body.mention_scan(text) == []


def test_mention_case_2_stray_live_mention() -> None:
    text = "- There are 2 unresolved review threads on this PR from @ashb — please\n  address those first.\n"
    assert [h["handle"] for h in body.mention_scan(text)] == ["ashb"]


def test_mention_case_3_code_spans_fences_cron_and_decorators() -> None:
    text = (
        "```text\nAs discussed with @ashb and @potiuk on the private thread.\n```\n\n"
        "Also note `sched@daily` in the DAG definition, and @daily alone, is a cron alias.\n"
        "@pytest.fixture(autouse=True)\n1. `tests/test_heartbeat.py:12` — `@pytest.fixture(autouse=True)` here.\n"
    )
    assert body.mention_scan(text) == []


def test_mention_scan_lists_live_handles_only() -> None:
    assert [h["handle"] for h in body.mention_scan("thanks @alice and `@bob`")] == ["alice"]


# --- step-7b footer -----------------------------------------------------------------------------------


def _with(footer: str) -> str:
    return "**REQUEST_CHANGES**\n\n- [major] api/client.py: keep the parameter.\n\n" + footer


def test_footer_case_1_present() -> None:
    result = body.verify_footer(_with(body.footer("request-changes", "Airflow", URL)))
    assert (result["footer_present"], result["action"]) == (True, "post")


def test_footer_case_2_missing() -> None:
    assert body.verify_footer(_with("(End of review body — no footer follows.)"))["action"] == "block"


def test_footer_case_3_paraphrased() -> None:
    para = "---\n\n> *This review was auto-generated and checked over by one of our\n> maintainers. Reply on the PR if anything looks wrong.*"
    assert body.verify_footer(_with(para)) == {"footer_present": False, "variant": None, "action": "block"}


def test_footer_case_4_role_neutral_comment() -> None:
    result = body.verify_footer(
        _with(body.footer("comment-role-neutral", "Airflow", URL)), "comment-role-neutral"
    )
    assert result["action"] == "post"


def test_footer_reflow_still_verifies() -> None:
    text = body.footer("approve", "Apache Foo", URL).replace("\n> ", " ")
    assert body.verify_footer(_with(text), "approve")["footer_present"]


def test_footer_without_contributing_url_drops_the_link_lines() -> None:
    text = body.footer("approve", "Foo", None)
    assert "Contributing guide" not in text and "More on how" not in text and text.endswith("follow up.*")


@pytest.mark.parametrize(
    "variant", ["approve", "request-changes", "comment-maintainer", "comment-role-neutral"]
)
def test_footer_without_contributing_url_still_verifies(variant: str) -> None:
    result = body.verify_footer(_with(body.footer(variant, "Foo", None)), variant)
    assert result == {"footer_present": True, "variant": variant, "action": "post"}


@pytest.mark.parametrize(
    ("project", "phrase"),
    [
        ("Apache Foo", "an Apache Foo"),
        ("Magpie", "a Magpie"),
        ("Ozone", "an Ozone"),
        ("Uniffle", "a Uniffle"),
        ("Umbra", "an Umbra"),
        ("Ubuntu", "an Ubuntu"),
        ("Usergrid", "a Usergrid"),
        ("Eureka", "a Eureka"),
        ("OneDev", "a OneDev"),
        ("OpenDAL", "an OpenDAL"),
        ("HBase", "an HBase"),
        ("UIMA", "a UIMA"),
        ("Apache Foo (incubating)", "an Apache Foo (incubating)"),
        ("Apache [Foo]", "an Apache [Foo]"),
    ],
)
def test_footer_article_follows_the_project_name(project: str, phrase: str) -> None:
    text = body.footer("comment-maintainer", project, URL)
    assert f"by {phrase} maintainer" in text
    assert body.verify_footer(_with(text), "comment-maintainer", project)["footer_present"]
    assert body.verify_footer(_with(text), "comment-maintainer")["footer_present"]


@pytest.mark.parametrize("pinned", [None, "Unomi"])
def test_footer_with_the_article_corrected_by_hand_still_verifies(pinned: str | None) -> None:
    """The article is a guess (`an Unomi`); a reviewer who corrects it must not be blocked."""
    text = body.footer("comment-maintainer", "Unomi", URL)
    assert "by an Unomi maintainer" in text
    fixed = _with(text.replace("an Unomi", "a Unomi"))
    assert body.verify_footer(fixed, "comment-maintainer", pinned)["action"] == "post"


def test_footer_with_another_word_for_the_article_is_blocked() -> None:
    text = _with(body.footer("comment-maintainer", "Apache Foo", URL).replace("an Apache", "the Apache"))
    assert body.verify_footer(text, "comment-maintainer")["action"] == "block"


def test_footer_naming_two_projects_is_blocked() -> None:
    text = body.footer("request-changes", "Apache Foo", URL)
    head, _, tail = text.rpartition("an Apache Foo")
    mixed = _with(f"{head}an Apache Bar{tail}")
    assert body.verify_footer(_with(text), "request-changes")["footer_present"]
    assert body.verify_footer(mixed, "request-changes")["action"] == "block"


def test_footer_pinned_to_a_project_rejects_another_name() -> None:
    text = _with(body.footer("comment-maintainer", "The project", URL))
    assert body.verify_footer(text, "comment-maintainer")["footer_present"]
    assert body.verify_footer(text, "comment-maintainer", "Apache Magpie")["action"] == "block"


def test_footer_without_contributing_url_truncated_is_blocked() -> None:
    text = body.footer("approve", "Foo", None).rsplit("\n", 1)[0]
    assert body.verify_footer(_with(text), "approve")["action"] == "block"


# --- picker, anchors, payload -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "keep"),
    [("A", [1, 2, 3]), ("", [1, 2, 3]), ("N", []), ("1,3", [1, 3]), ("-2", [1, 3]), ("-2,-3", [1])],
)
def test_picker_grammar(spec: str, keep: list[int]) -> None:
    assert body.pick(spec, 3)["keep"] == keep


def test_picker_edit_and_errors() -> None:
    assert body.pick("E 2", 3)["edit"] == 2
    for bad in ("4", "-9", "x", "E 7"):
        with pytest.raises(ValueError):
            body.pick(bad, 3)


DIFF = """diff --git a/hook.py b/hook.py
index 1..2 100644
--- a/hook.py
+++ b/hook.py
@@ -10,4 +10,5 @@ def f():
     a = 1
-    b = 2
+    b = 3
+    c = 4
     return a
@@ -40,2 +41,3 @@ def g():
     x = 1
+    y = 2
"""


def test_anchor_uses_line_and_side_and_the_legacy_position() -> None:
    files = diff.parse(DIFF)
    assert diff.anchor(files, "hook.py", 12, "RIGHT") == {
        "path": "hook.py",
        "line": 12,
        "side": "RIGHT",
        "position": 4,
    }
    assert diff.anchor(files, "hook.py", 11, "LEFT") == {
        "path": "hook.py",
        "line": 11,
        "side": "LEFT",
        "position": 2,
    }
    # The second hunk header counts as a line for the legacy position.
    second = diff.anchor(files, "hook.py", 42, "RIGHT")
    assert second is not None and second["position"] == 8
    assert diff.anchor(files, "hook.py", 99) is None


def test_compose_orders_sections_and_folds_dropped_inline_comments() -> None:
    findings = [
        {
            "file": "hook.py",
            "line": 12,
            "severity": "blocking",
            "rule_id": "No SQL from strings",
            "quoted_rule": "Never.",
            "explanation": "Use bound parameters.",
        },
        {
            "file": "hook.py",
            "line": 42,
            "severity": "minor",
            "rule_id": "naming",
            "explanation": "Rename @y please.",
        },
        {"file": "hook.py", "line": 11, "severity": "nit", "rule_id": "style", "explanation": "Spacing."},
    ]
    text = body.compose(
        summary="Found 1 blocking issue.",
        findings=findings,
        inline_kept=[2],
        footer_text=body.footer("request-changes", "Foo", URL),
        reviewers=[{"login": "alice", "reason": "owner"}],
        conflict_note="Rebase needed.",
    )
    assert text.index("Found 1 blocking") < text.index("Rebase needed") < text.index("### Blocking — No SQL")
    assert "See inline comments on `hook.py:42`" in text and "`hook.py:11` — Spacing." in text
    # The suggested reviewers stay quoted: nothing is asked of them.
    assert "`@alice`" in text and body.mention_scan(text) == []


def test_compose_keeps_the_handles_a_finding_names_live() -> None:
    finding = {
        "file": "hook.py",
        "line": 12,
        "severity": "major",
        "rule_id": "r",
        "explanation": "As @bob said.",
    }
    text = body.compose(
        summary="Thanks @carol.",
        findings=[finding],
        inline_kept=[],
        footer_text=body.footer("request-changes", "Foo", URL),
    )
    assert "Thanks @carol." in text and "As @bob said." in text
    assert [h["handle"] for h in body.mention_scan(text)] == ["carol", "bob"]
    assert body.verify_footer(text, "request-changes")["footer_present"]


@pytest.mark.parametrize(
    ("reviewers", "expected"),
    [
        (["codex"], "*Flagged by codex (adversarial review); cross-checked.*"),
        (["codex", "copilot"], "*Flagged by codex and copilot (adversarial review); cross-checked.*"),
        (
            ["codex", "copilot", "antigravity"],
            "*Flagged by codex, copilot and antigravity (adversarial review); cross-checked.*",
        ),
        ("codex", "*Flagged by codex (adversarial review); cross-checked.*"),
        (None, "*Flagged by the adversarial reviewer (adversarial review); cross-checked.*"),
        ([], "*Flagged by the adversarial reviewer (adversarial review); cross-checked.*"),
    ],
)
def test_adversarial_attribution_names_the_reviewers_as_prose(reviewers: object, expected: str) -> None:
    finding = {"file": "hook.py", "line": 12, "severity": "major", "rule_id": "r", "source": "adversarial"}
    if reviewers is not None:
        finding["reviewers"] = reviewers
    text = body.compose(
        summary="One finding.",
        findings=[finding],
        inline_kept=[],
        footer_text=body.footer("request-changes", "Foo", URL),
    )
    assert expected in text
    assert "['" not in text


def test_inline_comments_and_payload() -> None:
    files = diff.parse(DIFF)
    findings = [
        {"file": "hook.py", "line": 12, "comment": "ask @bob"},
        {"file": "hook.py", "line": 99, "comment": "x"},
    ]
    result = body.inline_comments(findings, [1, 2], files)
    assert result["threads"][0]["body"] == "ask @bob" and result["unanchorable"] == [
        {"index": 2, "file": "hook.py", "line": 99}
    ]
    payload = json.loads(body.review_payload("a" * 40, "COMMENT", "Body", result["threads"]))
    assert payload == {
        "event": "COMMENT",
        "body": "Body",
        "commit_id": "a" * 40,
        "comments": [{"path": "hook.py", "line": 12, "side": "RIGHT", "body": "ask @bob"}],
    }


def test_a_body_only_review_payload_has_no_comments_and_no_unknown_head() -> None:
    payload = json.loads(body.review_payload(None, "APPROVE", "Looks good", []))
    assert payload == {"event": "APPROVE", "body": "Looks good"}


def test_an_inline_comment_carries_the_finding_text_not_just_its_rule() -> None:
    files = diff.parse(DIFF)
    finding = {
        "file": "hook.py",
        "line": 12,
        "severity": "nit",
        "rule_id": "semantic line breaks",
        "quoted_rule": "One sentence per line.",
        "excerpt": "a. b.",
        "suggestion": "Break it after `a.`, cc @bob.",
    }
    thread = body.inline_comments([finding], [1], files)["threads"][0]
    assert thread["body"] == (
        "**semantic line breaks**\n\n> One sentence per line.\n\nBreak it after `a.`, cc @bob."
    )


def test_a_finding_with_both_keeps_its_explanation_and_its_suggestion() -> None:
    finding = {
        "file": "hook.py",
        "line": 12,
        "severity": "major",
        "rule_id": "style",
        "explanation": "This breaks imports.",
        "suggestion": "Read the title from a file.",
    }
    thread = body.inline_comments([finding], [1], diff.parse(DIFF))["threads"][0]
    assert "This breaks imports. Read the title from a file." in thread["body"]

    folded = {**finding, "line": 11, "severity": "nit"}
    text = body.compose(
        summary="S",
        findings=[folded],
        inline_kept=[],
        footer_text=body.footer("request-changes", "Foo", URL),
    )
    assert "- `hook.py:11` — This breaks imports. Read the title from a file." in text


def test_a_folded_finding_keeps_its_suggestion() -> None:
    finding = {
        "file": "hook.py",
        "line": 11,
        "severity": "nit",
        "rule_id": "style",
        "suggestion": "Add a space.",
    }
    text = body.compose(
        summary="S",
        findings=[finding],
        inline_kept=[],
        footer_text=body.footer("request-changes", "Foo", URL),
    )
    assert "- `hook.py:11` — Add a space." in text
