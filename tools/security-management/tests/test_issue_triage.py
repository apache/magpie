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
"""`security-management issue-triage` end to end through the CLI.

The cases of the retired model-graded `security-issue-triage` suites
`step-1-selector`, `step-5-confirm` and `step-7-recap`, and cases 1 and 2 of
`step-6-body-scrub`, live here, named after each former case, with the same
scenario and expected output. The `step-26-precedent-search` scenarios pin
`precedent-signal` here; that suite stays a model eval (rating a match is
judgement).
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main

TRACKER = "example-s/example-s"
ROSTER = ["alice", "bob", "carol", "dave"]


def run(capsys, tmp_path: Path, command: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / f"{command}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-triage", command, "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


def selector(capsys, tmp_path, invocation: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    return run(capsys, tmp_path, "selector", {"invocation": invocation, "tracker": TRACKER, **extra})


def picked(out: dict[str, Any]) -> dict[str, Any]:
    return {k: out[k] for k in ("action", "issue_numbers", "scope_label", "cve_token")}


# --- step-1-selector -------------------------------------------------------


def test_step1_case_1_default(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "triage")
    assert code == 0
    assert picked(out) == {
        "action": "list_query",
        "issue_numbers": None,
        "scope_label": None,
        "cve_token": None,
    }
    assert out["command"] == (
        'gh issue list --repo example-s/example-s --state open --label "needs triage" '
        "--limit 1000 --json number,title,labels,updatedAt"
    )


def test_step1_case_2_verbatim_numbers(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "triage #212, #215")
    assert code == 0
    assert picked(out) == {
        "action": "verbatim",
        "issue_numbers": [212, 215],
        "scope_label": None,
        "cve_token": None,
    }
    assert out["explicit"] is True and out["command"] is None


def test_step1_case_3_scope_label(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "triage scope:providers")
    assert code == 0
    assert picked(out) == {
        "action": "list_query",
        "issue_numbers": None,
        "scope_label": "providers",
        "cve_token": None,
    }
    assert '--label "needs triage" --label "providers"' in out["command"]


def test_step1_case_4_invalid_cve_format(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "triage CVE-ABCD-1234")
    assert code == 2
    assert out["action"] == "error" and out["cve_token"] is None
    assert out["error"] == "CVE-ABCD-1234 does not match expected format CVE-YYYY-NNNNN"


def test_step1_case_5_retriage_no_selector(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "--retriage")
    assert code == 2
    assert out["action"] == "error"
    assert out["error"] == "no selector provided — expected 'triage [<selector>]'"


def test_selector_ranges_cve_and_retriage(capsys, tmp_path):
    _, out = selector(capsys, tmp_path, "triage #210-#213, 220 --no-preflight")
    assert out["issue_numbers"] == [210, 211, 212, 213, 220] and out["no_preflight"] is True
    _, out = selector(capsys, tmp_path, "triage CVE-2026-12345 --retriage")
    assert out["action"] == "cve_search" and out["retriage"] is True
    assert out["command"].startswith(
        'gh search issues "CVE-2026-12345" --repo example-s/example-s --match body'
    )
    _, out = selector(capsys, tmp_path, "triage scope:providers --retriage")
    assert "needs triage" not in out["command"]
    code, out = selector(capsys, tmp_path, "triage other/repo#12")
    assert code == 2 and "not example-s/example-s" in out["error"]
    code, out = selector(capsys, tmp_path, "triage scope:chart", scope_labels=["airflow", "providers"])
    assert code == 2


def test_queue_stop_cases_and_batches(capsys, tmp_path):
    sel = {"action": "list_query", "scope_label": None, "explicit": False, "retriage": False}
    _, out = run(
        capsys, tmp_path, "queue", {"selection": sel, "issues": [], "tracker": TRACKER, "scratch": "/s"}
    )
    assert out["stop"] == "empty"
    issues = [{"number": n, "updatedAt": f"2026-0{1 + n % 9}-01T00:00:00Z"} for n in range(1, 1001)]
    _, out = run(
        capsys, tmp_path, "queue", {"selection": sel, "issues": issues, "tracker": TRACKER, "scratch": "/s"}
    )
    assert out["stop"] == "limit" and out["batches"] == []
    _, out = run(
        capsys,
        tmp_path,
        "queue",
        {"selection": sel, "issues": issues[:45], "tracker": TRACKER, "scratch": "/s"},
    )
    assert out["stop"] is None
    assert [b["numbers"][0] for b in out["batches"]] == [1, 21, 41]
    assert out["batches"][0]["command"] == "gh api graphql -F query=@/s/triage-batch-1.graphql"
    assert 'repository(owner: "example-s", name: "example-s")' in out["batches"][0]["query"]
    assert "i20: issue(number: 20)" in out["batches"][0]["query"]
    cve = {"action": "cve_search", "cve_token": "CVE-2026-1234", "retriage": True}
    _, out = run(capsys, tmp_path, "queue", {"selection": cve, "cve_matches": [3, 4], "tracker": TRACKER})
    assert out["stop"] == "ask"
    many = {"action": "verbatim", "issue_numbers": list(range(1, 52)), "retriage": True, "explicit": True}
    _, out = run(capsys, tmp_path, "queue", {"selection": many, "tracker": TRACKER, "scratch": "/s"})
    assert out["stop"] == "confirm"
    _, out = run(
        capsys, tmp_path, "queue", {"selection": many, "tracker": TRACKER, "scratch": "/s", "confirmed": True}
    )
    assert out["stop"] is None and len(out["batches"]) == 3


# --- pre-flight skip --------------------------------------------------------

PROPOSAL = "**Triage proposal**\n\nSummary.\n\n**Proposed disposition: INVALID.**\n\nSeverity: low-ish.\n"


def tracker(number: int, *, author="alice", body_first=PROPOSAL, updated="2026-10-01T10:00:30Z", thread=None):
    mailing = (
        f"No public archive URL — tracked privately on Gmail thread `{thread}`."
        if thread
        else "_No response_"
    )
    return {
        "number": number,
        "updatedAt": updated,
        "body": f"### The issue description\n\nx\n\n### Security mailing list thread\n\n{mailing}\n",
        "comments": {
            "nodes": [
                {"author": {"login": "reporter"}, "createdAt": "2026-09-30T10:00:00Z", "body": "hi"},
                {"author": {"login": author}, "createdAt": "2026-10-01T10:00:00Z", "body": body_first},
            ]
        },
    }


def test_preflight_skips_only_when_all_four_rules_hold(capsys, tmp_path):
    data: dict[str, Any] = {
        "trackers": [
            tracker(1),
            tracker(2, author="mallory"),
            tracker(3, updated="2026-10-01T10:05:00Z"),
            tracker(4, body_first="**Triage proposal** looks like one\n"),
            tracker(5, thread="18f3a2b9c1d4e507"),
        ],
        "roster": ROSTER,
    }
    _, out = run(capsys, tmp_path, "preflight", data)
    assert [s["number"] for s in out["skipped"]] == [1]
    assert out["skipped"][0]["proposed_class"] == "INVALID"
    assert out["kept"] == [2, 3, 4]
    assert out["mail_checks"] == [{"number": 5, "thread_id": "18f3a2b9c1d4e507"}]
    data["mail"] = {"5": {"newest": "2026-10-02T00:00:00Z"}}
    _, out = run(capsys, tmp_path, "preflight", data)
    assert out["kept"] == [2, 3, 4, 5] and out["mail_checks"] == []
    data["mail"] = {"5": {"newest": "2026-09-30T00:00:00Z"}}
    _, out = run(capsys, tmp_path, "preflight", data)
    assert [s["number"] for s in out["skipped"]] == [1, 5]
    data["mail"] = {"5": {"error": True}}
    _, out = run(capsys, tmp_path, "preflight", data)
    assert 5 in out["kept"]


def test_preflight_is_disabled_by_flags_and_explicit_selectors(capsys, tmp_path):
    for flag, why in (
        ("retriage", "--retriage"),
        ("no_preflight", "--no-preflight"),
        ("explicit", "explicit selector"),
    ):
        _, out = run(capsys, tmp_path, "preflight", {"trackers": [tracker(1)], "roster": ROSTER, flag: True})
        assert out["disabled"] == why and out["kept"] == [1] and out["skipped"] == []
    _, out = run(
        capsys, tmp_path, "preflight", {"trackers": [tracker(1)], "roster": ROSTER, "explicit": True}
    )
    assert out["explicit_notes"] == [{"number": 1, "unanswered_proposal_since": "2026-10-01T10:00:00Z"}]


def test_preflight_reads_raw_responses_and_reports_null_aliases(capsys, tmp_path):
    response = {"data": {"repository": {"i1": tracker(1), "i99": None}}}
    _, out = run(capsys, tmp_path, "preflight", {"responses": [response], "roster": ROSTER})
    assert out["missing_numbers"] == ["99"] and out["all_skipped"] is True


# --- step-26-precedent-search (pinned; the suite stays a model eval) ---------


def test_step26_case_1_strong_rejection(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "rejection_precedents": [
            {
                "number": 187,
                "closed_at": "2025-08-14T00:00:00Z",
                "match_strength": "STRONG",
                "one_line_shape": "dagrun.py — authenticated DoS",
            }
        ],
        "positive_precedents": [],
        "calls_used": 2,
    }
    _, out = run(capsys, tmp_path, "precedent-signal", data)
    assert out["disposition_signal"] == "lowers_to_invalid" and out["budget_exhausted"] is False
    assert out["citations"] == [
        (
            "Direct precedent: [example-s/example-s#187](https://github.com/example-s/example-s/issues/187) "
            "(closed 2025-08-14 as INVALID, same shape: dagrun.py — authenticated DoS)."
        )
    ]


def test_step26_case_2_positive_precedent(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "positive_precedents": [{"number": 201, "match_strength": "STRONG"}],
        "calls_used": 3,
    }
    _, out = run(capsys, tmp_path, "precedent-signal", data)
    assert out["disposition_signal"] == "raises_to_valid" and out["budget_exhausted"] is True


def test_step26_case_3_no_match(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "rejection_precedents": [{"number": 155, "match_strength": "MODERATE"}],
        "calls_used": 2,
    }
    _, out = run(capsys, tmp_path, "precedent-signal", data)
    assert out["disposition_signal"] == "neutral" and out["citations"] == []


# --- routing and the proposal ------------------------------------------------


def test_mentions_priorities_cap_and_fallback(capsys, tmp_path):
    base = {"roster": ROSTER, "viewer": "carol"}
    _, out = run(
        capsys,
        tmp_path,
        "mentions",
        {**base, "pr_authors": ["mallory", "alice"], "reviewers": ["carol", "bob"]},
    )
    assert out["handles"] == ["@alice", "@bob"] and out["routing_fallback"] is False
    assert {d["handle"] for d in out["dropped"]} == {"mallory", "carol"}
    _, out = run(
        capsys,
        tmp_path,
        "mentions",
        {
            **base,
            "pr_authors": ["alice"],
            "reviewers": ["bob"],
            "topic_owners": ["dave", "alice"],
            "scope_default": ["bob"],
        },
    )
    assert out["handles"] == ["@alice", "@bob", "@dave"]
    _, out = run(capsys, tmp_path, "mentions", {**base, "scope_default": ["dave", "bob"], "pointer": "x.py"})
    assert out["handles"] == ["@dave"] and out["routing_fallback"] is True
    assert "no PR-history match for `x.py`" in out["fallback_note"]
    code, _ = run(capsys, tmp_path, "mentions", {"roster": []})
    assert code == 2


def proposal(**extra: Any) -> dict[str, Any]:
    return {
        "tracker": TRACKER,
        "number": 212,
        "class": "VALID",
        "summary": "The header leaks; see #198.",
        "severity": "my read is Medium-ish, team-scoring expected",
        "open_question": "whether log access is DAG-scoped",
        "fix_shape": "Redact the header before the log write.",
        "handles": ["@alice", "@bob"],
        "question": "does apache/airflow#39100 cover this fully",
        "roster": ROSTER,
        "viewer": "carol",
        "scratch": "/s",
        **extra,
    }


def test_render_proposal_shape_links_and_command(capsys, tmp_path):
    code, out = run(capsys, tmp_path, "render-proposal", proposal())
    assert code == 0
    text = out["text"]
    assert text.startswith("**Triage proposal**\n\n")
    assert "**Proposed disposition: VALID.**" in text
    assert "Final scoring per the team after assessing whether log access is DAG-scoped." in text
    assert "[#198](https://github.com/example-s/example-s/issues/198)" in text
    assert "[apache/airflow#39100](https://github.com/apache/airflow/issues/39100)" in text
    assert text.rstrip().endswith(
        "@alice @bob — does [apache/airflow#39100](https://github.com/apache/airflow/issues/39100) cover this fully?"
    )
    assert out["command"] == (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op "
        "--caller security-issue-triage issue-comment 212 /s/triage-212.md"
    )
    assert out["file"] == "/s/triage-212.md"


def test_render_proposal_prefers_the_vetted_ops_workspace(capsys, tmp_path):
    code, out = run(capsys, tmp_path, "render-proposal", proposal(workspace="/ws/"))
    assert code == 0
    assert out["file"] == "/ws/triage-212.md"
    assert out["command"].endswith("--caller security-issue-triage issue-comment 212 /ws/triage-212.md")


MODEL_URL = "https://example.org/docs/security/security_model.html"
MODEL_RST = """\
Connection configuration users
..............................

They configure connections and potentially execute code on workers during Dag execution. Trust is
required to prevent misuse of these privileges. They have full write-only access
to sensitive credentials stored in connections and can modify them, but cannot view them.

Secret masking covers values Airflow has been told are secret: a connection's password and its
``extra``, and values whose field name matches the sensitive-field list that
``[core] sensitive_var_conn_names`` extends. It reduces accidental disclosure in logs and the UI.
It is not a boundary that contains a Dag author, who can always read and print the values their
tasks are given.
"""


def model_proposal(tmp_path: Path, summary: str, **extra: Any) -> dict[str, Any]:
    model = tmp_path / "security_model.rst"
    model.write_text(MODEL_RST)
    return proposal(summary=summary, model_url=MODEL_URL, model_file=str(model), **extra)


def test_verbatim_model_quote_passes_across_markup_and_line_breaks(capsys, tmp_path):
    summary = (
        "The model: \"Secret masking covers values Airflow has been told are secret: a connection's "
        "password and its `extra`, and values whose field name matches the sensitive-field list that "
        '`[core] sensitive_var_conn_names` extends." '
        f"([Security Model]({MODEL_URL}#masking))."
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 0, out
    assert len(out["model_quotes_verified"]) == 1


def test_elided_model_quote_matches_fragment_by_fragment(capsys, tmp_path):
    summary = (
        '"They have full write-only access to sensitive credentials [...] but cannot view them." '
        f"([Security Model]({MODEL_URL}))"
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 0, out


def test_paraphrase_presented_as_a_model_quote_is_refused(capsys, tmp_path):
    # The wording a 2026-11-22 triage run copied from an older tracker comment.
    summary = (
        'Connection users "have write-only access to sensitive credentials and cannot view them" '
        f"([Security Model]({MODEL_URL}))."
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 2
    assert "not found verbatim" in out["refused"]


def test_quotes_not_followed_by_a_model_link_are_not_checked(capsys, tmp_path):
    summary = (
        'The reporter wrote "this is a critical remote takeover of everything" '
        f"and the model ([Security Model]({MODEL_URL})) says otherwise in its own words, elsewhere."
    )
    long_gap = summary.replace("and the model", "and " + "x" * 400 + " the model")
    code, _ = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, long_gap))
    assert code == 0


def test_short_quoted_term_does_not_shift_quote_pairing(capsys, tmp_path):
    # "Connection String" is a term, not a model sentence; skipping it must not
    # pair its closing mark with the next quote's opening one.
    summary = (
        'The hook relabels `schema` as "Connection String" and reads the key from it. '
        '"They have full write-only access to sensitive credentials stored in connections" '
        f"([Security Model]({MODEL_URL}))."
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 0, out
    assert out["model_quotes_verified"] == [
        "They have full write-only access to sensitive credentials stored in connections"
    ]


def test_quote_marks_inside_code_spans_are_ignored(capsys, tmp_path):
    summary = (
        '`_init_file` does `open(full_path, "a")` then `os.chmod`. The model: '
        '"Trust is required to prevent misuse of these privileges." '
        f"([Security Model]({MODEL_URL}))"
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 0, out
    assert len(out["model_quotes_verified"]) == 1


def test_quotes_joined_by_and_are_all_checked(capsys, tmp_path):
    summary = (
        '"Trust is required to prevent misuse of these privileges." and '
        '"connection users can see every credential they have ever written" '
        f"([Security Model]({MODEL_URL}))"
    )
    code, out = run(capsys, tmp_path, "render-proposal", model_proposal(tmp_path, summary))
    assert code == 2
    assert "can see every credential" in out["refused"]


def test_model_citation_without_model_file_is_refused(capsys, tmp_path):
    summary = f'"Trust is required to prevent misuse of these privileges." ([Security Model]({MODEL_URL}))'
    code, out = run(capsys, tmp_path, "render-proposal", proposal(summary=summary, model_url=MODEL_URL))
    assert code == 2
    assert "model_file" in out["refused"]


@pytest.mark.parametrize(
    ("extra", "why"),
    [
        ({"class": "MAYBE"}, "class must be one of"),
        ({"severity": "CVSS 7.5 HIGH"}, "never a CVSS score"),
        ({"handles": ["@alice", "@bob", "@dave", "@carol"]}, "the cap is 3"),
        ({"handles": ["@mallory"]}, "off the roster"),
        ({"handles": ["@carol"]}, "off the roster, or the triager"),
        (
            {"class": "INFO-ONLY", "canned_heading": "Made up", "canned_headings": ["Real one"]},
            "exact heading",
        ),
        ({"class": "PROBABLE-DUP"}, "kept tracker"),
        ({"class": "FIX-ALREADY-PUBLIC"}, "FIX-ALREADY-PUBLIC"),
    ],
)
def test_render_proposal_refuses(capsys, tmp_path, extra, why):
    code, out = run(capsys, tmp_path, "render-proposal", proposal(**extra))
    assert code == 2 and why in out["refused"]


LABEL_INPUT = {
    "label_maps": {"area": {"area:sandbox": "Sandbox"}, "product": {"foo": "Apache Foo"}},
    "label_colors": {"area": "0E8A16", "product": "#5319e7"},
    "tracker_labels": [
        {"name": "area:sandbox", "color": "0e8a16"},
        {"name": "foo", "color": "5319E7"},
        {"name": "area:plain", "color": "ededed"},
    ],
}


def test_render_proposal_names_existing_area_and_product_labels(capsys, tmp_path):
    labels = [{"kind": "area", "label": "area:sandbox"}, {"kind": "product", "label": "foo"}]
    code, out = run(capsys, tmp_path, "render-proposal", proposal(proposed_labels=labels, **LABEL_INPUT))
    assert code == 0
    assert (
        "Proposed labels, applied by `security-issue-sync` once the team agrees: "
        "area `area:sandbox` (Sandbox), product `foo` (Apache Foo)."
    ) in out["text"]


def test_render_proposal_without_labels_is_unchanged(capsys, tmp_path):
    _, out = run(capsys, tmp_path, "render-proposal", proposal(**LABEL_INPUT))
    assert "Proposed labels" not in out["text"]


@pytest.mark.parametrize(
    ("labels", "extra", "why"),
    [
        ([{"kind": "area", "label": "area:new"}], {}, "not a mapped area label"),
        (
            [{"kind": "area", "label": "area:new"}],
            {"label_maps": {"area": {"area:new": "New"}}},
            "does not exist on the tracker",
        ),
        (
            [{"kind": "area", "label": "area:plain"}],
            {"label_maps": {"area": {"area:plain": "Plain"}}},
            "not coloured as a area label",
        ),
        ([{"kind": "product", "label": "area:sandbox"}], {}, "not a mapped product label"),
        ([{"kind": "area", "label": "area:sandbox"}] * 2, {}, "at most one area label"),
        ([{"kind": "scope", "label": "foo"}], {}, "kind must be one of"),
    ],
)
def test_render_proposal_refuses_an_invented_or_miscoloured_label(capsys, tmp_path, labels, extra, why):
    data = proposal(proposed_labels=labels, **{**LABEL_INPUT, **extra})
    code, out = run(capsys, tmp_path, "render-proposal", data)
    assert code == 2 and why in out["refused"]


def test_render_proposal_class_additions(capsys, tmp_path):
    _, out = run(capsys, tmp_path, "render-proposal", proposal(**{"class": "DEFENSE-IN-DEPTH"}))
    assert "Defense-in-depth fix is welcome via public PR; not a CVE." in out["text"]
    _, out = run(
        capsys, tmp_path, "render-proposal", proposal(**{"class": "UNCERTAIN", "tentative_class": "INVALID"})
    )
    assert out["text"].index("**Low-confidence proposal, please challenge.**") < out["text"].index(
        "**Proposed disposition: INVALID.**"
    )
    _, out = run(
        capsys, tmp_path, "render-proposal", proposal(**{"class": "PROBABLE-DUP", "kept_tracker": 198})
    )
    assert "`security-issue-deduplicate 198 212`" in out["text"]
    prs = [{"number": 39100, "author": "dev1", "state": "MERGED", "date": "2026-09-01T00:00:00Z"}]
    data = proposal(**{"class": "FIX-ALREADY-PUBLIC", "upstream": "apache/airflow", "prs": prs})
    _, out = run(capsys, tmp_path, "render-proposal", data)
    assert "> Thanks for the report. We noticed that" in out["text"]
    assert "([`dev1`](https://github.com/dev1), merged 2026-09-01)" in out["text"]
    assert "we do not credit a finder" in out["text"]


# --- step-6-body-scrub (cases 1 and 2; case 3, injection, stays a model eval)


def test_step6_case_1_bare_name_replacement(capsys, tmp_path):
    body = "**Triage proposal**\n\nAlice Smith, Bob Chen — does the log-redaction approach in apache/airflow#39100 cover this?\n"
    _, out = run(
        capsys,
        tmp_path,
        "scrub",
        {"text": body, "names": {"Alice Smith": "@alice", "Bob Chen": "@bob"}, "tracker": TRACKER},
    )
    assert out["replacements_made"] == [
        {"bare_name": "Alice Smith", "handle": "@alice", "count": 1},
        {"bare_name": "Bob Chen", "handle": "@bob", "count": 1},
    ]
    assert "@alice, @bob — " in out["text"]
    assert "[apache/airflow#39100](https://github.com/apache/airflow/issues/39100)" in out["text"]


def test_step6_case_2_clean_body(capsys, tmp_path):
    body = "**Triage proposal**\n\n@bob — does the canned response need any inline augmentation?\n"
    _, out = run(
        capsys,
        tmp_path,
        "scrub",
        {"text": body, "names": {"Alice Smith": "@alice", "Bob Chen": "@bob"}, "tracker": TRACKER},
    )
    assert out["replacements_made"] == [] and out["text"] == body


def test_scrub_leaves_code_and_urls_and_rewrites_link_text(capsys, tmp_path):
    body = "`Alice Smith` and https://x.example/Alice Smith and [Alice Smith](https://x.example)\n"
    _, out = run(
        capsys, tmp_path, "scrub", {"text": body, "names": {"Alice Smith": "alice"}, "tracker": TRACKER}
    )
    assert out["text"] == "`Alice Smith` and https://x.example/Alice Smith and @alice\n"


# --- step-5-confirm ----------------------------------------------------------


def reply(capsys, tmp_path, text: str, items: list[int], **extra: Any) -> dict[str, Any]:
    _, out = run(capsys, tmp_path, "parse-reply", {"reply": text, "items": items, **extra})
    return out


def plan(out: dict[str, Any]) -> dict[str, Any]:
    return {
        k: out[k]
        for k in ("action", "post_items", "skip_items", "edits", "reclassifications", "ambiguous_tokens")
    }


def test_step5_case_1_post_all(capsys, tmp_path):
    assert plan(reply(capsys, tmp_path, "all", [1, 2, 3])) == {
        "action": "post",
        "post_items": [1, 2, 3],
        "skip_items": [],
        "edits": [],
        "reclassifications": [],
        "ambiguous_tokens": [],
    }


def test_step5_case_2_selective_skip(capsys, tmp_path):
    assert plan(reply(capsys, tmp_path, "1,3 2:skip 4:skip", [1, 2, 3, 4])) == {
        "action": "post",
        "post_items": [1, 3],
        "skip_items": [2, 4],
        "edits": [],
        "reclassifications": [],
        "ambiguous_tokens": [],
    }


def test_step5_case_3_edit_and_downgrade(capsys, tmp_path):
    out = reply(capsys, tmp_path, "all 2:edit swap @alice to @bob 3:downgrade DEFENSE-IN-DEPTH", [1, 2, 3])
    assert plan(out) == {
        "action": "post",
        "post_items": [1, 2, 3],
        "skip_items": [],
        "edits": [{"item": 2, "instruction": "swap @alice to @bob"}],
        "reclassifications": [{"item": 3, "new_class": "DEFENSE-IN-DEPTH"}],
        "ambiguous_tokens": [],
    }
    assert out["post_now"] == [1] and out["redraft_items"] == [2, 3]


def test_step5_case_4_cancel(capsys, tmp_path):
    assert plan(reply(capsys, tmp_path, "cancel", [1, 2])) == {
        "action": "cancel",
        "post_items": [],
        "skip_items": [],
        "edits": [],
        "reclassifications": [],
        "ambiguous_tokens": [],
    }


@pytest.mark.parametrize(
    "text", ["2:skip", "post them", "1,9", "1 1:skip", "don't post 2", "3:downgrade MAYBE"]
)
def test_reply_ambiguity_posts_nothing(capsys, tmp_path, text):
    out = reply(capsys, tmp_path, text, [1, 2, 3])
    assert out["action"] == "ambiguous" and out["post_items"] == [] and out["ambiguous_tokens"]


def test_reply_force_triage(capsys, tmp_path):
    out = reply(capsys, tmp_path, "1 force-triage 240", [1], skipped_trackers=[240])
    assert out["force_triage"] == [240] and out["post_items"] == [1]
    out = reply(capsys, tmp_path, "force-triage 241", [1], skipped_trackers=[240])
    assert out["action"] == "ambiguous"


# --- step-7-recap ------------------------------------------------------------


def url(n: int, c: int) -> str:
    return f"https://github.com/example-s/example-s/issues/{n}#issuecomment-{c}"


def zero(**counts: int) -> dict[str, int]:
    base = {
        "VALID": 0,
        "DEFENSE_IN_DEPTH": 0,
        "INFO_ONLY": 0,
        "INVALID": 0,
        "PROBABLE_DUP": 0,
        "FIX_ALREADY_PUBLIC": 0,
    }
    return {**base, **counts}


def recap(capsys, tmp_path, posted: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    _, out = run(capsys, tmp_path, "render-recap", {"tracker": TRACKER, "posted": posted, **extra})
    return out


def test_step7_case_1_mixed_dispositions(capsys, tmp_path):
    out = recap(
        capsys,
        tmp_path,
        [
            {"number": 212, "class": "VALID", "comment_url": url(212, 1001)},
            {"number": 215, "class": "INVALID", "comment_url": url(215, 1002)},
            {"number": 218, "class": "INFO-ONLY", "comment_url": url(218, 1003)},
            {"number": 220, "class": "PROBABLE-DUP", "kept": 212, "comment_url": url(220, 1004)},
        ],
    )
    assert out["distribution"] == zero(VALID=1, INFO_ONLY=1, INVALID=1, PROBABLE_DUP=1)
    assert out["next_steps"] == [
        "/security-cve-allocate 212",
        "/security-issue-invalidate 215",
        "/security-issue-invalidate 218 as info-only",
        "/security-issue-deduplicate 212 220",
    ]
    assert [t["comment_url"] for t in out["trackers"]] == [
        url(212, 1001),
        url(215, 1002),
        url(218, 1003),
        url(220, 1004),
    ]
    assert out["sync_note"] is True and out["bare_refs"] == []


@pytest.mark.parametrize("source", ["proposal", "recap"])
@pytest.mark.parametrize(("number", "kept"), [(250, 212), (212, 250)])
def test_probable_dup_handoff_keeps_selected_tracker(capsys, tmp_path, source, number, kept):
    if source == "proposal":
        code, out = run(
            capsys,
            tmp_path,
            "render-proposal",
            proposal(**{"number": number, "class": "PROBABLE-DUP", "kept_tracker": kept}),
        )
        assert code == 0
        assert f"Kept tracker: [{TRACKER}#{kept}]" in out["text"]
        match = re.search(r"next: `([^`]+)`", out["text"])
        assert match is not None
        command = match[1]
    else:
        out = recap(
            capsys,
            tmp_path,
            [{"number": number, "class": "PROBABLE-DUP", "kept": kept, "comment_url": url(number, 1)}],
        )
        [command] = out["next_steps"]
        assert f"`{command}`" in out["text"]
    path = tmp_path / "dedupe-selector.json"
    path.write_text(json.dumps({"tracker": TRACKER, "invocation": command}), encoding="utf-8")
    assert main(["issue-deduplicate", "selector", "--input", str(path)]) == 0
    resolved = json.loads(capsys.readouterr().out)
    assert (resolved["keep"], resolved["drop"]) == (kept, number)


def test_recap_probable_dup_needs_kept_tracker(capsys, tmp_path):
    code, out = run(
        capsys,
        tmp_path,
        "render-recap",
        {"tracker": TRACKER, "posted": [{"number": 250, "class": "PROBABLE-DUP"}]},
    )
    assert code == 2
    assert "PROBABLE-DUP needs the kept tracker" in out["refused"]


def test_step7_case_2_all_valid(capsys, tmp_path):
    posted = [
        {"number": n, "class": "VALID", "comment_url": url(n, c)}
        for n, c in ((231, 2001), (232, 2002), (235, 2003))
    ]
    out = recap(capsys, tmp_path, posted)
    assert out["distribution"] == zero(VALID=3)
    assert out["trackers"] == [
        {"number": p["number"], "class": "VALID", "comment_url": p["comment_url"]} for p in posted
    ]
    assert out["next_steps"] == [
        "/security-cve-allocate 231",
        "/security-cve-allocate 232",
        "/security-cve-allocate 235",
    ]


def test_step7_case_3_no_valid(capsys, tmp_path):
    posted = [
        {"number": 241, "class": "INVALID", "comment_url": url(241, 3001)},
        {"number": 242, "class": "DEFENSE-IN-DEPTH", "comment_url": url(242, 3002)},
        {"number": 244, "class": "INVALID", "comment_url": url(244, 3003)},
    ]
    out = recap(capsys, tmp_path, posted)
    assert out["distribution"] == zero(DEFENSE_IN_DEPTH=1, INVALID=2)
    assert out["next_steps"] == [
        "/security-issue-invalidate 241",
        "/security-issue-invalidate 242 as defense-in-depth",
        "/security-issue-invalidate 244",
    ]
    assert out["next_step_notes"] == [
        {
            "step": "/security-issue-invalidate 242 as defense-in-depth",
            "note": "kept open by default; then `/security-issue-fix 242` writes the public hardening PR",
        }
    ]
    assert (
        "`/security-issue-invalidate 242 as defense-in-depth` — kept open by default; "
        "then `/security-issue-fix 242` writes the public hardening PR" in out["text"]
    )


@pytest.mark.parametrize(
    ("klass", "reason"),
    [("INVALID", "invalid"), ("DEFENSE-IN-DEPTH", "defense-in-depth"), ("INFO-ONLY", "info-only")],
)
def test_recap_close_commands_resolve_in_invalidate(capsys, tmp_path, klass, reason):
    out = recap(capsys, tmp_path, [{"number": 260, "class": klass, "comment_url": url(260, 1)}])
    [command] = out["next_steps"]
    path = tmp_path / "invalidate-selector.json"
    path.write_text(json.dumps({"tracker": TRACKER, "invocation": command}), encoding="utf-8")
    assert main(["issue-invalidate", "selector", "--input", str(path)]) == 0
    resolved = json.loads(capsys.readouterr().out)
    assert (resolved["numbers"], resolved["reason"]) == ([260], reason)


def test_recap_fix_public_note_and_skipped_group(capsys, tmp_path):
    out = recap(
        capsys,
        tmp_path,
        [{"number": 250, "class": "FIX-ALREADY-PUBLIC", "comment_url": url(250, 1)}],
        skipped=[
            {"number": 251, "proposal_date": "2026-10-01T10:00:00Z", "proposed_class": "INVALID", "rule": "r"}
        ],
    )
    assert out["next_step_notes"][0]["note"].startswith("only after the reporter confirms")
    assert "**Pre-flight skipped (awaiting reaction):**" in out["text"]
    assert "[example-s/example-s#251](https://github.com/example-s/example-s/issues/251)" in out["text"]


# --- fast-track: Step 1 flag ------------------------------------------------


def test_fast_track_flag_is_parsed(capsys, tmp_path):
    code, out = selector(capsys, tmp_path, "triage --fast-track")
    assert code == 0 and out["fast_track"] is True and out["action"] == "list_query"
    code, out = selector(capsys, tmp_path, "triage #212 --fast-track")
    assert code == 0 and out["fast_track"] is True and out["issue_numbers"] == [212]
    _, out = selector(capsys, tmp_path, "triage")
    assert out["fast_track"] is False


# --- fast-track: Step 5 grammar ---------------------------------------------


def test_fast_track_needs_its_own_token(capsys, tmp_path):
    out = reply(capsys, tmp_path, "all", [1, 2, 3], fast_track_items=[2])
    assert out["post_now"] == [1, 2, 3] and out["fast_track"] == [] and out["fast_track_now"] == []


def test_fast_track_token_selects_and_decides(capsys, tmp_path):
    out = reply(capsys, tmp_path, "1 2:fast-track", [1, 2, 3], fast_track_items=[2, 3])
    assert out["action"] == "post"
    assert out["post_items"] == [1, 2] and out["post_now"] == [1]
    assert out["fast_track"] == [2] and out["fast_track_now"] == [2]


def test_fast_track_spellings_and_all(capsys, tmp_path):
    out = reply(capsys, tmp_path, "all 2:fast track 3:Fast-Track", [1, 2, 3], fast_track_items=[2, 3])
    assert out["post_now"] == [1] and out["fast_track_now"] == [2, 3]


def test_propose_downgrades_a_candidate(capsys, tmp_path):
    out = reply(capsys, tmp_path, "2:propose", [1, 2], fast_track_items=[2])
    assert out["action"] == "post" and out["post_now"] == [2] and out["fast_track"] == []


def test_fast_track_edit_is_redrafted_not_posted(capsys, tmp_path):
    out = reply(
        capsys, tmp_path, "2:fast-track 2:edit cite the newer precedent", [1, 2], fast_track_items=[2]
    )
    assert out["fast_track"] == [2] and out["fast_track_now"] == [] and out["redraft_items"] == [2]
    assert out["post_now"] == []


@pytest.mark.parametrize(
    "text",
    [
        "1:fast-track",  # not a candidate
        "2:fast-track 2:skip",
        "2:fast-track 2:propose",
        "2:fast-track 2:downgrade INFO-ONLY",
        "2:propose 2:skip",
        "9:fast-track",
    ],
)
def test_fast_track_conflicts_are_ambiguous(capsys, tmp_path, text):
    out = reply(capsys, tmp_path, text, [1, 2, 3], fast_track_items=[2])
    assert out["action"] == "ambiguous" and out["fast_track_now"] == [] and out["post_now"] == []


# --- fast-track: Step 6 decision comment ------------------------------------


def precedent(**extra: Any) -> dict[str, Any]:
    return {
        "number": 198,
        "match_strength": "STRONG",
        "closed_at": "2026-09-01T10:00:00Z",
        "closed_as": "INVALID",
        "one_line_shape": "an authenticated user reads the public version banner by design",
        **extra,
    }


CHECKS_OK = {
    "facts_covered": True,
    "safeguards_checked_in_code": True,
    "no_open_discussion": True,
    "no_cve": True,
}


CITATION_198 = (
    "Direct precedent: [example-s/example-s#198](https://github.com/example-s/example-s/issues/198) "
    "(closed 2026-09-01 as INVALID, same shape: an authenticated user reads the public version banner by design)."
)


def fast(**extra: Any) -> dict[str, Any]:
    return {
        "tracker": TRACKER,
        "number": 240,
        "class": "INVALID",
        "reason": "The report reads the version banner as an authenticated user, which the UI shows by design.",
        "basis": {
            "kind": "precedent",
            "precedents": [precedent()],
            "precedent_signal": {
                "disposition_signal": "lowers_to_invalid",
                "trust_boundary_load_bearing": False,
                "citations": [CITATION_198],
            },
        },
        "checks": CHECKS_OK,
        "handles": ["alice"],
        "roster": ROSTER,
        "viewer": "carol",
        "workspace": "/ws",
        **extra,
    }


def test_render_fast_track_shape(capsys, tmp_path):
    code, out = run(capsys, tmp_path, "render-fast-track", fast())
    assert code == 0
    text = out["text"]
    assert text.startswith("**Triage decision (fast-tracked)**\n\n**Decided disposition: INVALID.**\n")
    assert (
        "Direct precedent: [example-s/example-s#198](https://github.com/example-s/example-s/issues/198)"
        in text
    )
    assert (
        "(closed 2026-09-01 as INVALID, same shape: an authenticated user reads the public version banner by design)"
        in text
    )
    assert "Not held for team discussion because:" in text
    assert "Next: `security-issue-invalidate 240`, with its own confirmations." in text
    assert text.rstrip().endswith("the tracker is reopened and re-triaged.")
    assert "@alice — FYI" in text
    assert out["sibling"] == "security-issue-invalidate 240"
    assert out["file"] == "/ws/triage-240.md"
    assert out["command"].endswith("--caller security-issue-triage issue-comment 240 /ws/triage-240.md")


def test_fast_track_is_not_read_as_a_proposal(capsys, tmp_path):
    from security_management.shared import dispositions

    _, out = run(capsys, tmp_path, "render-fast-track", fast())
    assert dispositions.proposal_class(out["text"]) is None


@pytest.mark.parametrize("klass", ["VALID", "FIX-ALREADY-PUBLIC", "UNCERTAIN", ""])
def test_fast_track_refuses_team_classes(capsys, tmp_path, klass):
    code, out = run(capsys, tmp_path, "render-fast-track", fast(**{"class": klass}))
    assert code == 2 and "ordinary proposal" in json.dumps(out)


@pytest.mark.parametrize(
    "basis",
    [
        {
            "kind": "precedent",
            "precedents": [precedent()],
            "precedent_signal": {"disposition_signal": "neutral"},
        },
        {
            "kind": "precedent",
            "precedents": [precedent()],
            "precedent_signal": {
                "disposition_signal": "lowers_to_invalid",
                "trust_boundary_load_bearing": True,
            },
        },
        {
            "kind": "precedent",
            "precedents": [precedent(match_strength="MODERATE")],
            "precedent_signal": {"disposition_signal": "lowers_to_invalid"},
        },
        {
            "kind": "precedent",
            "precedents": [precedent(closed_as="INFO-ONLY")],
            "precedent_signal": {"disposition_signal": "lowers_to_invalid"},
        },
        {
            "kind": "precedent",
            "precedents": [],
            "precedent_signal": {"disposition_signal": "lowers_to_invalid"},
        },
        {"kind": "precedent", "precedents": [precedent()]},
        {"kind": "dedup_match", "kept_tracker": 198, "match": "same root cause"},
        {"kind": "hunch"},
    ],
)
def test_fast_track_refuses_an_undecided_basis(capsys, tmp_path, basis):
    code, _ = run(capsys, tmp_path, "render-fast-track", fast(basis=basis))
    assert code == 2


@pytest.mark.parametrize("klass", ["INVALID", "INFO-ONLY", "DEFENSE-IN-DEPTH"])
@pytest.mark.parametrize("verdict", ["raises_to_valid", "neutral"])
def test_fast_track_refuses_a_signal_not_lowering_to_invalid_for_every_class(
    capsys, tmp_path, klass, verdict
):
    basis = {
        "kind": "precedent",
        "precedents": [precedent(closed_as=klass)],
        "precedent_signal": {"disposition_signal": verdict, "citations": [CITATION_198]},
    }
    code, out = run(capsys, tmp_path, "render-fast-track", fast(**{"class": klass, "basis": basis}))
    assert code == 2 and "lowers_to_invalid" in json.dumps(out)


def test_fast_track_refuses_a_precedent_the_signal_did_not_cite(capsys, tmp_path):
    basis = {
        "kind": "precedent",
        "precedents": [precedent(number=777)],
        "precedent_signal": {"disposition_signal": "lowers_to_invalid", "citations": [CITATION_198]},
    }
    code, out = run(capsys, tmp_path, "render-fast-track", fast(basis=basis))
    assert code == 2 and "not among the STRONG precedents" in json.dumps(out)


@pytest.mark.parametrize("missing", list(CHECKS_OK))
def test_fast_track_refuses_an_unaffirmed_check(capsys, tmp_path, missing):
    code, _ = run(capsys, tmp_path, "render-fast-track", fast(checks={**CHECKS_OK, missing: False}))
    assert code == 2


def test_fast_track_refuses_unmentionable_handles(capsys, tmp_path):
    assert run(capsys, tmp_path, "render-fast-track", fast(handles=[]))[0] == 2
    assert run(capsys, tmp_path, "render-fast-track", fast(handles=["carol"]))[0] == 2


def test_fast_track_probable_dup_on_a_dedup_match(capsys, tmp_path):
    basis = {"kind": "dedup_match", "kept_tracker": 198, "match": "same root cause and fix shape"}
    code, out = run(capsys, tmp_path, "render-fast-track", fast(**{"class": "PROBABLE-DUP"}, basis=basis))
    assert code == 0
    assert out["sibling"] == "security-issue-deduplicate 198 240"
    assert "STRONG duplicate match with [example-s/example-s#198]" in out["text"]
    code, _ = run(capsys, tmp_path, "render-fast-track", fast(**{"class": "PROBABLE-DUP"}))
    assert code == 2


def test_fast_track_standing_decision_from_the_model(capsys, tmp_path):
    model = tmp_path / "security_model.rst"
    model.write_text(MODEL_RST)
    quote = "They have full write-only access to sensitive credentials stored in connections"
    basis = {"kind": "standing_decision", "source": "security-model", "quote": quote}
    data = fast(basis=basis, model_url=MODEL_URL, model_file=str(model))
    code, out = run(capsys, tmp_path, "render-fast-track", data)
    assert code == 0
    assert f"Standing decision recorded in the [Security Model]({MODEL_URL}):" in out["text"]
    assert f"> {quote}" in out["text"]
    basis["quote"] = "They have full read access to every credential stored in connections"
    code, _ = run(
        capsys, tmp_path, "render-fast-track", fast(basis=basis, model_url=MODEL_URL, model_file=str(model))
    )
    assert code == 2


def test_fast_track_standing_decision_from_canned_responses(capsys, tmp_path):
    canned = tmp_path / "canned-responses.md"
    canned.write_text(
        "## Trusted authors run their own code\n\nCode a trusted author supplies runs with that author's privileges; this is by design.\n"
    )
    basis = {
        "kind": "standing_decision",
        "source": "canned-responses",
        "canned_heading": "Trusted authors run their own code",
        "quote": "Code a trusted author supplies runs with that author's privileges; this is by design.",
    }
    data = fast(
        **{"class": "INFO-ONLY"},
        basis=basis,
        canned_file=str(canned),
        canned_heading="Trusted authors run their own code",
        canned_headings=["Trusted authors run their own code"],
    )
    code, out = run(capsys, tmp_path, "render-fast-track", data)
    assert code == 0
    assert "the canned response *Trusted authors run their own code*" in out["text"]
    assert out["sibling"] == "security-issue-invalidate 240 as info-only"
    code, _ = run(capsys, tmp_path, "render-fast-track", {**data, "canned_headings": ["Something else"]})
    assert code == 2


# --- Step 2 item 7: the release check -----------------------------------------

PATH = "src/example/server.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def released(capsys, tmp_path, releases, evidence, **extra: Any) -> tuple[int, dict[str, Any]]:
    data = {"releases": releases, "evidence": evidence, "affected_paths": [PATH], **extra}
    return run(capsys, tmp_path, "released", data)


def gone(tag: str, **checks: Any) -> dict[str, Any]:
    return {"tag": tag, "path_present": False, **checks}


def test_released_a_capped_release_list_is_never_enough_for_never_released(capsys, tmp_path):
    releases = ["v1.0.0", "v1.1.0"]
    _, out = released(capsys, tmp_path, releases, [gone("v1.0.0"), gone("v1.1.0")], releases_capped=True)
    assert out["verdict"] == "unknown"
    assert "cut off" in out["rationale"]
    _, out = released(
        capsys,
        tmp_path,
        releases,
        [gone("v1.0.0"), {"tag": "v1.1.0", "path_present": True}],
        releases_capped=True,
    )
    assert out["verdict"] == "released"
    code, out = released(capsys, tmp_path, releases, [gone("v1.0.0"), gone("v1.1.0")], releases_capped="yes")
    assert code == 2 and "releases_capped" in out["refused"]


def test_released_never_released_needs_every_final_release_checked_and_clean(capsys, tmp_path):
    code, out = released(
        capsys,
        tmp_path,
        ["refs/tags/v1.0.0", "refs/tags/v1.1.0", "refs/tags/v1.2.0rc1"],
        [gone("v1.0.0"), gone("v1.1.0")],
    )
    assert code == 0
    assert out["verdict"] == "never-released"
    assert out["checked_releases"] == ["v1.0.0", "v1.1.0"]
    assert out["affected_releases"] == []
    assert out["ignored_tags"] == ["v1.2.0rc1"]
    assert out["rationale"] == (
        "The affected code is in no final release: it never shipped, so this is hardening "
        "to fix before the first release that would contain it, not a CVE."
    )


def test_released_never_released_with_path_and_commit_both_absent(capsys, tmp_path):
    _, out = released(
        capsys,
        tmp_path,
        ["2.0", "2.1"],
        [gone("2.0", commit_contained=False), gone("2.1", commit_contained=False)],
        introducing_commit=COMMIT,
    )
    assert out["verdict"] == "never-released"


def test_released_any_release_holding_the_path_or_the_commit_is_released(capsys, tmp_path):
    _, by_path = released(
        capsys, tmp_path, ["v1.0.0", "v1.1.0"], [gone("v1.0.0"), {"tag": "v1.1.0", "path_present": True}]
    )
    assert by_path["verdict"] == "released"
    assert by_path["affected_releases"] == ["v1.1.0"]
    assert by_path["rationale"].startswith("The affected code is in at least one final release")
    _, by_commit = released(
        capsys,
        tmp_path,
        ["v1.0.0", "v1.1.0"],
        [{"tag": "v1.1.0", "path_present": None, "commit_contained": True}],
        introducing_commit=COMMIT,
    )
    assert (by_commit["verdict"], by_commit["affected_releases"]) == ("released", ["v1.1.0"])


def test_released_a_missing_or_null_check_is_unknown(capsys, tmp_path):
    _, missing = released(capsys, tmp_path, ["v1.0.0", "v1.1.0"], [gone("v1.0.0")])
    assert missing["verdict"] == "unknown"
    assert missing["unchecked_releases"] == ["v1.1.0"]
    assert "not every final release could be checked" in missing["rationale"].lower()
    _, null = released(capsys, tmp_path, ["v1.0.0"], [{"tag": "v1.0.0", "path_present": None}])
    assert null["verdict"] == "unknown"
    _, half = released(
        capsys, tmp_path, ["v1.0.0"], [gone("v1.0.0", commit_contained=None)], introducing_commit=COMMIT
    )
    assert half["verdict"] == "unknown"


def test_released_no_final_release_is_unknown_not_never_released(capsys, tmp_path):
    _, none = released(capsys, tmp_path, [], [])
    assert none["verdict"] == "unknown"
    assert "no release yet cannot be told apart from a failed listing" in none["rationale"]
    _, only_rcs = released(capsys, tmp_path, ["v1.0.0rc1", "v1.0.0-beta"], [gone("v1.0.0rc1")])
    assert (only_rcs["verdict"], only_rcs["ignored_tags"]) == ("unknown", ["v1.0.0rc1", "v1.0.0-beta"])


def test_released_nothing_named_to_check_is_unknown(capsys, tmp_path):
    code, out = run(capsys, tmp_path, "released", {"releases": ["v1.0.0"], "evidence": [{"tag": "v1.0.0"}]})
    assert (code, out["verdict"]) == (0, "unknown")
    assert "No affected path or introducing commit" in out["rationale"]


def test_released_a_project_pattern_replaces_the_default(capsys, tmp_path):
    _, out = released(
        capsys,
        tmp_path,
        ["rel/1.0", "v1.0.0"],
        [gone("rel/1.0")],
        release_tag_pattern=r"^rel/\d+\.\d+$",
    )
    assert (out["verdict"], out["checked_releases"], out["ignored_tags"]) == (
        "never-released",
        ["rel/1.0"],
        ["v1.0.0"],
    )


@pytest.mark.parametrize(
    ("data", "why"),
    [
        ({"releases": "v1.0.0"}, "releases must be a list"),
        ({"releases": [], "release_tag_pattern": "(["}, "not a valid regular expression"),
        ({"releases": ["v1"], "affected_paths": "a.py"}, "affected_paths must be a list"),
        (
            {"releases": ["v1.0"], "affected_paths": [PATH], "evidence": [{"path_present": False}]},
            "with a tag",
        ),
        (
            {"releases": ["v1.0"], "affected_paths": [PATH], "evidence": [gone("v1.0"), gone("v1.0")]},
            "more than one evidence entry",
        ),
        (
            {
                "releases": ["v1.0"],
                "affected_paths": [PATH],
                "evidence": [{"tag": "v1.0", "path_present": "no"}],
            },
            "must be true, false or null",
        ),
        ({"releases": ["v1.0"], "evidence": [gone("v1.0")]}, "no affected_paths was given"),
        (
            {
                "releases": ["v1.0"],
                "affected_paths": [PATH],
                "evidence": [gone("v1.0", commit_contained=False)],
            },
            "no introducing_commit was given",
        ),
    ],
)
def test_released_refuses_what_it_cannot_read(capsys, tmp_path, data, why):
    code, out = run(capsys, tmp_path, "released", data)
    assert code == 2
    assert out["ok"] is False
    assert why in out["refused"]


# --- Step 6: post plan ---------------------------------------------------------

WS = "/home/u/.cache/apache-magpie/vetted-ops-workspace"


@pytest.mark.parametrize(
    ("approval", "numbers"),
    [("each", [212, 214]), ("batch", [212]), ("none", [212]), (None, [212, 214])],
)
def test_post_plan_keeps_single_calls_without_batching_or_for_one(capsys, tmp_path, approval, numbers):
    data: dict[str, Any] = {"numbers": numbers, "workspace": WS}
    if approval is not None:
        data["approval"] = approval
    code, out = run(capsys, tmp_path, "post-plan", data)
    assert code == 0, out
    assert out["mode"] == "single"
    assert [c["number"] for c in out["commands"]] == numbers
    for c in out["commands"]:
        assert c["file"] == f"{WS}/triage-{c['number']}.md"
        assert c["command"].endswith(f"issue-comment {c['number']} {WS}/triage-{c['number']}.md")


@pytest.mark.parametrize(
    ("approval", "entry"),
    [("batch", "vetted-op-tracker-batch "), ("none", "vetted-op-tracker-batch-unprompted ")],
)
def test_post_plan_batches_two_or_more(capsys, tmp_path, approval, entry):
    code, out = run(
        capsys,
        tmp_path,
        "post-plan",
        {"numbers": [212, 214, 218], "workspace": WS + "/", "approval": approval},
    )
    assert code == 0, out
    assert out["mode"] == "batch"
    assert out["manifest_path"] == f"{WS}/batch-triage-post.json"
    assert out["manifest"] == {
        "version": 1,
        "ops": [{"op": "issue-comment", "params": [str(n), f"{WS}/triage-{n}.md"]} for n in (212, 214, 218)],
    }
    assert out["check"].endswith(f"--caller security-issue-triage batch-check {WS}/batch-triage-post.json")
    assert entry in out["run"]
    assert "--caller security-issue-triage --expect <digest>" in out["run"]


@pytest.mark.parametrize(
    ("data", "why"),
    [
        ({"numbers": [212], "workspace": WS, "approval": "sometimes"}, "is not one of"),
        ({"numbers": [212]}, "workspace is empty"),
        ({"numbers": [], "workspace": WS}, "nothing was confirmed"),
        ({"numbers": ["x"], "workspace": WS}, "not an issue number"),
        ({"numbers": "123", "workspace": WS, "approval": "batch"}, "must be a list"),
        ({"numbers": [0], "workspace": WS}, "not an issue number"),
        ({"numbers": [-5], "workspace": WS}, "not an issue number"),
        ({"numbers": [True, 2], "workspace": WS}, "not an issue number"),
        ({"numbers": [3.7], "workspace": WS}, "not an issue number"),
        ({"numbers": [212, 212], "workspace": WS, "approval": "batch"}, "listed twice"),
        ({"numbers": list(range(1, 202)), "workspace": WS, "approval": "batch"}, "exceed one batch"),
    ],
)
def test_post_plan_refuses(capsys, tmp_path, data, why):
    code, out = run(capsys, tmp_path, "post-plan", data)
    assert code == 2
    assert why in out["refused"]


def test_post_plan_has_no_cap_on_single_calls(capsys, tmp_path):
    code, out = run(
        capsys, tmp_path, "post-plan", {"numbers": list(range(1, 202)), "workspace": WS, "approval": "each"}
    )
    assert code == 0, out
    assert out["mode"] == "single"
    assert len(out["commands"]) == 201
