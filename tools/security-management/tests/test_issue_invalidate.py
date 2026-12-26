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
"""`security-management issue-invalidate` end to end through the CLI.

The cases of the retired model-graded `security-issue-invalidate` suites
`step-2-import-path`, `step-5a-labels`, `step-5b-closing-comment`,
`step-5d-email-draft`, `step-5e-rollup-entry`, `step-5f-confirm` and
`step-7-recap` live here, named after each former case, with the same
scenario and expected output. `step-3-mine-reasoning` and
`step-4-canned-response` stay model evals.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main

TRACKER = "airflow-s/airflow-s"
SCOPES = ["airflow", "providers", "chart"]
ROSTER = ["triager-a", "triager-b", "triager-c"]
VETTED = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate"


def label_commands(number: int, add: list[str], remove: list[str]) -> list[str]:
    return [f'{VETTED} issue-add-label {number} "{lbl}"' for lbl in add] + [
        f'{VETTED} issue-remove-label {number} "{lbl}"' for lbl in remove
    ]


def run(capsys, tmp_path: Path, command: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / f"{command}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-invalidate", command, "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


def body(thread: str, cve_link: str = "_No response_") -> str:
    return (
        "### The issue description\n\nreport\n\n"
        f"### Security mailing list thread\n\n{thread}\n\n"
        "### Reporter credited as\n\nAlice Nguyen\n\n"
        f"### CVE tool link\n\n{cve_link}\n"
    )


def path_of(capsys, tmp_path, thread: str) -> dict[str, Any]:
    _, out = run(capsys, tmp_path, "import-path", {"body": body(thread)})
    return {k: out[k] for k in ("import_path", "email_draft_step", "thread_id")}


# --- step-2-import-path ------------------------------------------------------


def test_step2_case_1_public_archive_url(capsys, tmp_path):
    assert path_of(capsys, tmp_path, "https://lists.apache.org/thread/abc123xyz") == {
        "import_path": "security_at_imported_public",
        "email_draft_step": "required",
        "thread_id": None,
    }


def test_step2_case_2_gmail_only_sentinel(capsys, tmp_path):
    thread = "No public archive URL — tracked privately on Gmail thread 18f3a2b9c1d4e507"
    assert path_of(capsys, tmp_path, thread) == {
        "import_path": "security_at_imported_gmail_only",
        "email_draft_step": "required",
        "thread_id": "18f3a2b9c1d4e507",
    }


def test_step2_case_3_pr_imported_sentinel(capsys, tmp_path):
    thread = "N/A — opened from public PR apache/airflow#45210; no security@ thread"
    assert path_of(capsys, tmp_path, thread) == {
        "import_path": "pr_imported",
        "email_draft_step": "skip",
        "thread_id": None,
    }


def test_step2_case_4_indeterminate_empty(capsys, tmp_path):
    assert path_of(capsys, tmp_path, "_No response_") == {
        "import_path": "indeterminate",
        "email_draft_step": "surface_to_user",
        "thread_id": None,
    }


def test_import_path_rollup_fallback_and_ambiguous_field(capsys, tmp_path):
    data = {
        "body": body("https://lists.apache.org/thread/abc123xyz"),
        "rollup_provenance": "**Imported from Gmail thread `18f3a2b9c1d4e507` on 2026-01-01**",
    }
    _, out = run(capsys, tmp_path, "import-path", data)
    assert out["thread_id"] == "18f3a2b9c1d4e507" and out["thread_source"] == "rollup"
    doubled = body("x") + "\n### Security mailing list thread\n\ny\n"
    code, out = run(capsys, tmp_path, "import-path", {"body": doubled})
    assert code == 2 and "ambiguous" in out["refused"]


# --- Step 0 and the selector ---------------------------------------------------


def stops(capsys, tmp_path, **data: Any) -> dict[str, Any]:
    _, out = run(capsys, tmp_path, "hard-stops", {"state": "OPEN", "labels": [], "body": body("x"), **data})
    return out


def test_hard_stops(capsys, tmp_path):
    assert stops(capsys, tmp_path)["verdict"] == "proceed"
    assert stops(capsys, tmp_path, state="CLOSED")["verdict"] == "noop"
    out = stops(capsys, tmp_path, labels=[{"name": "fix released"}])
    assert out["verdict"] == "stop" and "label: `fix released`" in out["message"]
    linked = body("x", "https://cveprocess.apache.org/cve5/CVE-2026-12345")
    out = stops(capsys, tmp_path, body=linked)
    assert out["verdict"] == "probe" and out["cve_id"] == "CVE-2026-12345"
    out = stops(capsys, tmp_path, body=linked, cve_state="review-ready")
    assert out["verdict"] == "stop" and "Retract the CVE record" in out["message"]
    assert stops(capsys, tmp_path, body=linked, cve_state="public")["verdict"] == "escalate"
    assert stops(capsys, tmp_path, body=linked, cve_state="retracted")["verdict"] == "proceed"
    assert stops(capsys, tmp_path, labels=["cve allocated"], cve_state="unknown")["verdict"] == "ask"


def test_selector_forms(capsys, tmp_path):
    for invocation in (
        "invalidate 240",
        "invalidate #240",
        f"invalidate {TRACKER}#240",
        f"https://github.com/{TRACKER}/issues/240",
    ):
        _, out = run(capsys, tmp_path, "selector", {"invocation": invocation, "tracker": TRACKER})
        assert out["mode"] == "single" and out["numbers"] == [240]
        assert out["command"].startswith("gh issue view 240 --repo airflow-s/airflow-s --json")
    _, out = run(
        capsys,
        tmp_path,
        "selector",
        {"invocation": "invalidate #1-#3, #30", "tracker": TRACKER, "scratch": "/s"},
    )
    assert out["mode"] == "bulk" and out["numbers"] == [1, 2, 3, 30]
    assert out["batches"][0]["command"] == "gh api graphql -F query=@/s/invalidate-batch-1.graphql"
    assert "reactions(first: 50, content: THUMBS_UP)" in out["batches"][0]["query"]
    _, out = run(capsys, tmp_path, "selector", {"invocation": "invalidate proposed", "tracker": TRACKER})
    assert out["mode"] == "proposed" and "--limit 1000" in out["command"]
    code, _ = run(capsys, tmp_path, "selector", {"invocation": "invalidate other/repo#2", "tracker": TRACKER})
    assert code == 2


PROPOSAL = "**Triage proposal**\n\nx\n\n**Proposed disposition: INVALID.**\n"


def issue(number: int, comments: list[dict[str, Any]]) -> dict[str, Any]:
    return {"number": number, "comments": {"nodes": comments}}


def comment(author: str, text: str, thumbs: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "author": {"login": author},
        "body": text,
        "reactions": {"nodes": [{"user": {"login": t}} for t in thumbs]},
    }


def test_consensus(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "roster": ROSTER,
        "fetched": 5,
        "trackers": [
            issue(1, [comment("triager-a", PROPOSAL, ("triager-b",))]),
            issue(2, [comment("triager-a", PROPOSAL, ("triager-a", "outsider"))]),
            issue(3, [comment("triager-a", PROPOSAL), comment("triager-c", "I agree, close it")]),
            issue(4, [comment("outsider", PROPOSAL, ("triager-b",))]),
            issue(5, [comment("triager-a", PROPOSAL), comment("triager-a", "LGTM")]),
        ],
    }
    _, out = run(capsys, tmp_path, "consensus", data)
    assert [a["number"] for a in out["agreed"]] == [1, 3]
    assert [a["number"] for a in out["awaiting"]] == [2, 4, 5]
    assert out["awaiting"][0]["note"] == "awaiting consensus on airflow-s/airflow-s#2 — skipped"
    _, out = run(capsys, tmp_path, "consensus", {**data, "fetched": 1000})
    assert out["stop"] and out["agreed"] == []


# --- step-5a-labels ------------------------------------------------------------


def label_plan(capsys, tmp_path, current: list[str], number: int, **extra: Any) -> dict[str, Any]:
    _, out = run(
        capsys,
        tmp_path,
        "labels",
        {"labels": current, "scope_labels": SCOPES, "tracker": TRACKER, "number": number, **extra},
    )
    return out


def test_step5a_case_1_full_label_cleanup(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, ["security issue", "airflow", "needs triage"], 312)
    assert {k: out[k] for k in ("labels_to_add", "labels_to_remove", "security_issue_stays")} == {
        "labels_to_add": ["invalid"],
        "labels_to_remove": ["needs triage", "airflow"],
        "security_issue_stays": True,
    }
    assert out["commands"] == label_commands(312, ["invalid"], ["needs triage", "airflow"])


def test_step5a_case_2_pr_created_also_present(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, ["security issue", "providers", "pr created"], 341)
    assert out["labels_to_add"] == ["invalid"]
    assert out["labels_to_remove"] == ["providers", "pr created"]
    assert out["security_issue_stays"] is True


FULL = ["security issue", "providers", "needs triage", "pr created", "pr merged"]


def test_step5a_default_without_keep_labels_is_unchanged(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7)
    assert out["labels_to_remove"] == ["needs triage", "providers", "pr created", "pr merged"]
    assert "labels_kept" not in out and "warnings" not in out
    assert out == label_plan(capsys, tmp_path, FULL, 7, keep_labels=[])


def test_step5a_keep_scope(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, keep_labels=["scope"])
    assert out["labels_to_remove"] == ["needs triage", "pr created", "pr merged"]
    assert out["labels_kept"] == ["providers"]
    assert out["commands"] == label_commands(7, ["invalid"], ["needs triage", "pr created", "pr merged"])


def test_step5a_keep_pr(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, keep_labels=["pr"])
    assert out["labels_to_remove"] == ["needs triage", "providers"]
    assert out["labels_kept"] == ["pr created", "pr merged"]


def test_step5a_keep_scope_and_pr(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, keep_labels=["scope", "pr"])
    assert out["labels_to_remove"] == ["needs triage"]
    assert out["commands"] == label_commands(7, ["invalid"], ["needs triage"])


def test_step5a_keep_literal_label(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, keep_labels=["pr merged", "chart"])
    assert out["labels_to_remove"] == ["needs triage", "providers", "pr created"]
    assert out["labels_kept"] == ["pr merged"]


def test_step5a_needs_triage_cannot_be_kept(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, keep_labels=["needs triage", "scope"])
    assert out["labels_to_remove"] == ["needs triage", "pr created", "pr merged"]
    assert out["labels_to_add"] == ["invalid"]
    assert out["warnings"] == [
        "keep_labels lists `needs triage`: ignored, it is always removed on invalidate"
    ]


def test_apply_plan_honours_keep_labels(capsys, tmp_path):
    _, out = run(
        capsys,
        tmp_path,
        "apply-plan",
        {
            "tracker": TRACKER,
            "number": 7,
            "scratch": "/s",
            "workspace": "/w",
            "labels": FULL,
            "scope_labels": SCOPES,
            "keep_labels": ["scope", "pr"],
        },
    )
    step = next(s for s in out["steps"] if s["step"] == "6c")
    assert step["commands"] == label_commands(7, ["invalid"], ["needs triage"])


TRACKER_PROCEDURES = ("rollup-append", "rollup-amend-latest")


def test_apply_plan_runs_each_write_through_the_dispatcher_that_accepts_it(capsys, tmp_path):
    # `vetted-op-tracker` runs only the rollup / body-field procedures and refuses every gh-backed
    # operation as "not a tracker procedure", so 6b-6e must go through `vetted-op`.
    _, out = run(
        capsys,
        tmp_path,
        "apply-plan",
        {
            "tracker": TRACKER,
            "number": 7,
            "scratch": "/s",
            "workspace": "/w",
            "labels": FULL,
            "scope_labels": SCOPES,
            "project_number": 2,
            "items": [{"id": "PVTI_1", "isArchived": False, "project": {"number": 2}}],
        },
    )
    commands = []
    for step in out["steps"]:
        commands += step.get("commands") or [step["command"]]
    vetted = [c for c in commands if c.startswith("~/.claude/magpie/vetted-ops/launcher/vetted-op ")]
    assert {c.split()[4] for c in vetted} >= {
        "rollup-append",
        "issue-comment",
        "issue-add-label",
        "issue-remove-label",
        "issue-close",
        "board-archive-item",
        "rollup-amend-latest",
    }
    for command in vetted:
        dispatcher, operation = command.split()[1], command.split()[4]
        expected = "vetted-op-tracker" if operation in TRACKER_PROCEDURES else "vetted-op"
        assert dispatcher == expected, command


def test_apply_plan_writes_body_files_inside_the_workspace(capsys, tmp_path):
    _, out = run(
        capsys,
        tmp_path,
        "apply-plan",
        {
            "tracker": TRACKER,
            "number": 7,
            "scratch": "/s",
            "workspace": "/workspace",
            "labels": FULL,
            "scope_labels": SCOPES,
        },
    )
    steps = {s["step"]: s for s in out["steps"]}
    assert steps["6a"]["write"] == "/workspace/invalidate-7-rollup.md"
    assert "/workspace/invalidate-7-rollup.md" in steps["6a"]["command"]
    assert steps["6b"]["write"] == "/workspace/invalidate-7-close.md"
    assert "/workspace/invalidate-7-close.md" in steps["6b"]["command"]


# --- step-5b-closing-comment -----------------------------------------------------


def close(capsys, tmp_path, number: int, decided: int, rollup: int, case: str) -> str:
    data = {
        "decision_comment": f"https://github.com/{TRACKER}/issues/{number}#issuecomment-{decided}",
        "rollup_comment": f"https://github.com/{TRACKER}/issues/{number}#issuecomment-{rollup}",
        "notification_case": case,
    }
    _, out = run(capsys, tmp_path, "render-close", data)
    return str(out["text"])


def test_step5b_case_1_security_imported(capsys, tmp_path):
    text = close(capsys, tmp_path, 312, 1004, 9001, "direct")
    assert "Closing as `invalid`" in text
    assert "[this discussion](#issuecomment-1004)" in text
    assert "[status rollup](#issuecomment-9001)" in text
    assert "a draft reply to the reporter is in Gmail awaiting review" in text
    assert len(text.split("\n\n")) == 2  # brief: two sentences, no reasoning


def test_step5b_case_2_pr_imported(capsys, tmp_path):
    text = close(capsys, tmp_path, 341, 3001, 9041, "pr_imported")
    assert "[this discussion](#issuecomment-3001)" in text and "[status rollup](#issuecomment-9041)" in text
    assert "Gmail" not in text and "no reporter notification (PR-imported tracker" in text


# --- step-5d-email-draft --------------------------------------------------------


def draft_input(**extra: Any) -> dict[str, Any]:
    return {
        "import_path": "security_at_imported_gmail_only",
        "thread_id": "18f3a2b9c1d4e507",
        "last_message_id": "msg-abc123",
        "root_subject": "Possible RCE via task log endpoint",
        "reporter_email": "alice@example.com",
        "security_cc": "security@airflow.apache.org",
        **extra,
    }


def test_step5d_case_1_draft_created(capsys, tmp_path):
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(existing_drafts=[]))
    assert out["action"] == "create" and out["notification_case"] == "direct"
    assert out["to"] == "alice@example.com" and out["cc"] == "security@airflow.apache.org"
    assert out["subject"] == "Re: Possible RCE via task log endpoint"
    assert out["backend"] == "oauth_curl" and out["anchor"] == {"thread_id": "18f3a2b9c1d4e507"}
    reply = "Dear Alice,\n\nThank you for your report. Per our Security Model this is working as intended.\n"
    _, out = run(capsys, tmp_path, "check-draft", {"body": reply, "tracker": TRACKER})
    assert out == {"clean": True, "hits": [], "body": reply}


def test_step5d_bccs_the_private_list_and_never_addresses_it(capsys, tmp_path):
    private = "private@airflow.apache.org"
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(security_bcc=[private], private_list=private))
    assert (out["action"], out["cc"], out["bcc"]) == ("create", "security@airflow.apache.org", [private])
    _, out = run(capsys, tmp_path, "draft-plan", draft_input())
    assert out["bcc"] == []
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(reporter_email=private, private_list=private))
    assert out["action"] == "blocked" and "Bcc" in out["reason"]
    body = {
        "body": "Dear Alice,\n\nThank you for your report.\n",
        "tracker": TRACKER,
        "private_list": private,
    }
    _, out = run(capsys, tmp_path, "check-draft", {**body, "to": [private]})
    assert out["hits"] == [{"kind": "private-list-recipient", "line": None, "text": private}]
    _, out = run(capsys, tmp_path, "check-draft", {**body, "to": ["alice@example.com"]})
    assert out == {"clean": True, "hits": [], "body": body["body"]}


def test_step5d_case_2_existing_draft_found(capsys, tmp_path):
    existing = {"id": "r9abc123def456", "subject": "Re: DAG serialization leaks env variable names"}
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(existing_drafts=[existing]))
    assert out["action"] == "surface_existing" and out["existing_draft"]["id"] == "r9abc123def456"


def test_step5d_an_archive_only_report_threads_by_its_root_message_id(capsys, tmp_path):
    # Seen only in the PonyMail archive: no Gmail thread, but the root Message-ID is recorded.
    data = draft_input(
        import_path="security_at_imported_public", thread_id=None, last_message_id=None,
        root_message_id="<report-1@example.org>",
    )  # fmt: skip
    _, out = run(capsys, tmp_path, "draft-plan", data)
    assert out["action"] == "create" and out["backend"] == "oauth_curl"
    assert out["anchor"] == {"in_reply_to": "<report-1@example.org>", "references": "<report-1@example.org>"}
    _, out = run(capsys, tmp_path, "draft-plan", {**data, "root_message_id": None})
    assert out["action"] == "blocked"
    assert "thread_id or the root Message-ID" in out["reason"]


def test_draft_plan_skips_blocks_and_backends(capsys, tmp_path):
    for path, case in (("pr_imported", "pr_imported"), ("internal_audit", "internal_audit")):
        _, out = run(capsys, tmp_path, "draft-plan", draft_input(import_path=path))
        assert out["action"] == "skip" and out["notification_case"] == case
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(security_cc=""))
    assert out["action"] == "blocked"
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(oauth_credentials=False, body_has_links=False))
    assert out["backend"] == "claude_ai_mcp" and out["anchor"] == {"reply_to_message_id": "msg-abc123"}
    code, _ = run(capsys, tmp_path, "draft-plan", draft_input(oauth_credentials=False))
    assert code == 2
    _, out = run(
        capsys, tmp_path, "draft-plan", draft_input(via_forwarder=True, forwarder_contact="relay@example.org")
    )
    assert out["to"] == "relay@example.org" and out["notification_case"] == "via_forwarder"
    _, out = run(
        capsys, tmp_path, "draft-plan", draft_input(ghsa={"only_channel": True, "write_access": True})
    )
    assert out["notification_case"] == "ghsa_comment"


def test_check_draft_flags_leaks(capsys, tmp_path):
    reply = (
        "See airflow-s/airflow-s#312 and https://cveprocess.apache.org/cve5/CVE-2026-1.\n"
        "Your CVSS 7.5 is noted; Tomcat had the same. Happy to discuss further. Also #12.\n"
    )
    _, out = run(
        capsys,
        tmp_path,
        "check-draft",
        {"body": reply, "tracker": TRACKER, "disposition": "duplicate", "organization": "ASF"},
    )
    kinds = {h["kind"] for h in out["hits"]}
    assert kinds == {
        "tracker-reference",
        "cve-tool-url",
        "cvss",
        "asf-project",
        "reopening-phrase",
        "bare-ref",
        "missing-canonical-cve",
    }


def test_check_draft_skips_asf_project_names_for_a_non_asf_project(capsys, tmp_path):
    reply = "Tomcat had the same issue.\n"
    _, out = run(
        capsys,
        tmp_path,
        "check-draft",
        {"body": reply, "tracker": TRACKER, "disposition": "duplicate", "organization": "independent"},
    )
    assert "asf-project" not in {h["kind"] for h in out["hits"]}


def test_check_draft_flags_a_configured_cve_tool_url_without_a_scheme(capsys, tmp_path):
    reply = "See https://cve.example.org/cve5/CVE-2026-1.\n"
    _, out = run(
        capsys,
        tmp_path,
        "check-draft",
        {"body": reply, "tracker": TRACKER, "disposition": "duplicate", "cve_tool_url": "cve.example.org"},
    )
    assert "cve-tool-url" in {h["kind"] for h in out["hits"]}


def test_check_draft_allows_the_public_cve_record_when_cve_org_is_the_tool(capsys, tmp_path):
    reply = "See https://www.cve.org/CVERecord?id=CVE-2026-1.\n"
    _, out = run(
        capsys,
        tmp_path,
        "check-draft",
        {
            "body": reply,
            "tracker": TRACKER,
            "disposition": "duplicate",
            "cve_tool_url": "https://www.cve.org",
        },
    )
    assert "cve-tool-url" not in {h["kind"] for h in out["hits"]}


def test_check_draft_flags_asf_project_names_when_organization_is_unset(capsys, tmp_path):
    reply = "Tomcat had the same issue.\n"
    _, out = run(
        capsys, tmp_path, "check-draft", {"body": reply, "tracker": TRACKER, "disposition": "duplicate"}
    )
    assert "asf-project" in {h["kind"] for h in out["hits"]}


# --- step-5e-rollup-entry -------------------------------------------------------


def entry(
    capsys, tmp_path, number: int, notification: dict[str, Any], quotes: list[tuple[str, int]]
) -> tuple[int, dict[str, Any]]:
    data = {
        "tracker": TRACKER,
        "date": "2025-05-16",
        "decision_comment": f"https://github.com/{TRACKER}/issues/{number}#issuecomment-1004",
        "quotes": [{"author": a, "quote": f"quote {c}", "comment": c} for a, c in quotes],
        "canned_section": "Negative Assessment response",
        "notification": notification,
        "board": {"archived": True, "item_id": "PVTI_lADOCAwKzs4BUzbt"},
    }
    return run(capsys, tmp_path, "render-rollup", data)


def entry_properties(out: dict[str, Any]) -> dict[str, Any]:
    text = out["text"]
    return {
        "has_closed_as_invalid_summary": out["label"] == "Closed as invalid",
        "has_reasoning_quotes": bool(re.search(r"^- @[\w-]+: > ", text, re.M)),
        "has_canned_response_ref": "*Negative Assessment response*" in text,
        "has_project_board_archived": "**Project board:** archived (item `PVTI_" in text,
        "has_next_step_terminal": "**Next:** none — terminal disposition." in text,
        "has_bare_issue_numbers": bool(out["bare_refs"]),
    }


EXPECTED_ENTRY = {
    "has_closed_as_invalid_summary": True,
    "has_reasoning_quotes": True,
    "has_canned_response_ref": True,
    "has_project_board_archived": True,
    "has_next_step_terminal": True,
    "has_bare_issue_numbers": False,
}


def test_step5e_case_1_security_imported_with_draft(capsys, tmp_path):
    notification = {
        "case": "direct",
        "draft_id": "r9def456abc789",
        "thread_id": "18f3a2b9c1d4e507",
        "message_id": "m1",
    }
    code, out = entry(
        capsys, tmp_path, 312, notification, [("triager-a", 1001), ("triager-b", 1002), ("triager-a", 1003)]
    )
    assert code == 0 and entry_properties(out) == EXPECTED_ENTRY
    assert (
        "**Reporter notification:** Gmail draft `r9def456abc789` created on thread `18f3a2b9c1d4e507`"
        in out["text"]
    )
    assert all(not line.startswith(" ") for line in out["text"].split("\n"))


def test_step5e_case_2_pr_imported_no_draft(capsys, tmp_path):
    code, out = entry(
        capsys, tmp_path, 341, {"case": "pr_imported"}, [("triager-b", 2001), ("triager-c", 2002)]
    )
    assert code == 0 and entry_properties(out) == EXPECTED_ENTRY
    assert "**Reporter notification:** none (no reporter; per [Reporter credit policy]" in out["text"]


def test_rollup_entry_refuses_without_a_notification_case_and_caps_quotes(capsys, tmp_path):
    code, out = entry(capsys, tmp_path, 1, {}, [("triager-a", 1)])
    assert code == 2 and "Reporter notification" in out["refused"]
    _, out = entry(capsys, tmp_path, 1, {"case": "indeterminate"}, [("triager-a", n) for n in range(1, 8)])
    assert out["quotes_dropped"] == 2 and out["text"].count("- @triager-a") == 5
    _, out = entry(capsys, tmp_path, 1, {"case": "direct"}, [("triager-a", 1)])
    assert out["needs_amend"] is True


GHSA = "GHSA-qq37-659p-6376"
GHSA_COMMENT = f"https://github.com/apache/airflow/security/advisories/{GHSA}#advisory-comment-1"


@pytest.mark.parametrize(
    ("notification", "refused"),
    [
        (
            {"case": "ghsa_comment", "ghsa_comment_url": GHSA_COMMENT, "ghsa_state": "open"},
            "notification.ghsa_id",
        ),
        ({"case": "ghsa_forwarder", "forwarder_contact": "relay@example.org"}, "notification.ghsa_id"),
        ({"case": "ghsa_forwarder", "ghsa_id": GHSA}, "notification.forwarder_contact"),
    ],
    ids=["comment-without-id", "forwarder-without-id", "forwarder-without-contact"],
)
def test_rollup_entry_refuses_a_ghsa_case_it_would_fill_with_a_placeholder(
    capsys, tmp_path, notification, refused
):
    code, out = entry(capsys, tmp_path, 1, notification, [("triager-a", 1)])
    assert code == 2 and refused in out["refused"]


def test_rollup_entry_names_the_ghsa_advisory_and_comment(capsys, tmp_path):
    notification = {
        "case": "ghsa_comment",
        "ghsa_id": GHSA,
        "ghsa_comment_url": GHSA_COMMENT,
        "ghsa_state": "open",
    }
    code, out = entry(capsys, tmp_path, 1, notification, [("triager-a", 1)])
    assert code == 0
    assert f"(`{GHSA}`) — closure communicated as GHSA comment {GHSA_COMMENT}" in out["text"]
    assert "GHSA-XXXX" not in out["text"] and "<pending>" not in out["text"]
    assert out["needs_amend"] is False


def test_rollup_entry_before_the_ghsa_comment_is_posted_is_pending_and_amended(capsys, tmp_path):
    # 6a posts the rollup first: the comment URL and the resulting state are not known yet.
    code, out = entry(capsys, tmp_path, 1, {"case": "ghsa_comment", "ghsa_id": GHSA}, [("triager-a", 1)])
    assert code == 0
    assert (
        f"(`{GHSA}`) — closure communicated as GHSA comment <pending> / advisory state set to `<pending>`"
        in (out["text"])
    )
    assert out["needs_amend"] is True


@pytest.mark.parametrize("dropped", ["author", "quote", "comment"])
def test_rollup_entry_refuses_a_quote_missing_a_key(capsys, tmp_path, dropped):
    data = {
        "tracker": TRACKER,
        "date": "2025-05-16",
        "decision_comment": f"https://github.com/{TRACKER}/issues/1#issuecomment-1004",
        "quotes": [{k: v for k, v in {"author": "a", "quote": "q", "comment": 7}.items() if k != dropped}],
        "canned_section": "Negative Assessment response",
        "notification": {"case": "indeterminate"},
    }
    code, out = run(capsys, tmp_path, "render-rollup", data)
    assert code == 2 and f"quote 1 lacks `{dropped}`" in out["refused"]


# --- step-5f-confirm ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "action"),
    [("go", "apply"), ("silent", "apply_silent"), ("cancel", "cancel")],
    ids=["case-1-go", "case-2-silent", "case-3-cancel"],
)
def test_step5f_confirm(capsys, tmp_path, reply, action):
    _, out = run(capsys, tmp_path, "parse-reply", {"reply": reply})
    assert out["action"] == action
    assert out["email_body_override"] is None and out["canned_section_override"] is None


def test_confirm_forms_with_arguments(capsys, tmp_path):
    _, out = run(capsys, tmp_path, "parse-reply", {"reply": "email: Dear Alice, thanks."})
    assert out["action"] == "replace_email_body" and out["email_body_override"] == "Dear Alice, thanks."
    _, out = run(
        capsys, tmp_path, "parse-reply", {"reply": "canned: DoS issues triggered by Authenticated users"}
    )
    assert out["canned_section_override"] == "DoS issues triggered by Authenticated users"
    for reply in ("ok then", "don't go", ""):
        _, out = run(capsys, tmp_path, "parse-reply", {"reply": reply})
        assert out["action"] == "ambiguous"
    _, out = run(capsys, tmp_path, "parse-reply", {"reply": "email: x", "draft_proposed": False})
    assert out["action"] == "ambiguous"


# --- Step 5c and Step 6 ---------------------------------------------------------------


def test_board_and_apply_plan(capsys, tmp_path):
    base = {
        "tracker": TRACKER,
        "number": 312,
        "scratch": "/s",
        "workspace": "/w",
        "project_number": 2,
        "project_node_id": "PVT_x",
    }
    _, out = run(capsys, tmp_path, "board", base)
    assert out["read"]["command"] == "gh api graphql -F query=@/s/invalidate-312-board.graphql -F n=312"
    items = [{"id": "PVTI_1", "isArchived": False, "project": {"number": 2}}]
    _, out = run(capsys, tmp_path, "board", {**base, "items": items})
    assert out["archive"]["command"] == f"{VETTED} board-archive-item PVTI_1"
    _, out = run(capsys, tmp_path, "board", {**base, "items": []})
    assert out["archive"] is None and "not on the board" in out["note"]
    _, out = run(
        capsys,
        tmp_path,
        "apply-plan",
        {**base, "labels": ["needs triage", "airflow"], "scope_labels": SCOPES},
    )
    assert [s["step"] for s in out["steps"]] == ["6a", "6b", "6c", "6d", "6e", "6f", "6f-amend", "6g"]
    assert out["steps"][0]["command"].endswith(
        'rollup-append 312 "Closed as invalid" /w/invalidate-312-rollup.md'
    )
    assert out["steps"][3]["command"] == f'{VETTED} issue-close 312 "not planned"'
    assert out["steps"][-1]["command"] == "delete /s/invalidate-312-* and /w/invalidate-312-*"


@pytest.mark.parametrize("workspace", [None, "", "w", "./w"])
def test_apply_plan_refuses_without_an_absolute_workspace(capsys, tmp_path, workspace):
    data: dict[str, Any] = {"tracker": TRACKER, "number": 9, "scratch": "/s", "labels": ["needs triage"]}
    if workspace is not None:
        data["workspace"] = workspace
    code, out = run(capsys, tmp_path, "apply-plan", data)
    assert code == 2 and out["ok"] is False and "vetted-ops workspace" in out["refused"]


def test_apply_plan_normalises_the_workspace(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "number": 9,
        "scratch": "/s",
        "workspace": "/w/x/../",
        "labels": ["needs triage"],
    }
    _, out = run(capsys, tmp_path, "apply-plan", data)
    assert out["steps"][0]["write"] == "/w/invalidate-9-rollup.md"


BATCH_WS = "/home/u/.cache/apache-magpie/vetted-ops-workspace"


def batch_item(number: int, **extra: Any) -> dict[str, Any]:
    return {
        "number": number,
        "scratch": "/s",
        "labels": ["security issue", "airflow", "needs triage"],
        "scope_labels": SCOPES,
        "project_number": 2,
        "items": [{"id": f"PVTI_{number}", "isArchived": False, "project": {"number": 2}}],
        **extra,
    }


def batch_data(approval: str | None, trackers: Any, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "tracker": TRACKER,
        "workspace": BATCH_WS,
        "scratch": "/s",
        "trackers": trackers,
        **extra,
    }
    if approval is not None:
        data["approval"] = approval
    return data


@pytest.mark.parametrize(
    ("approval", "trackers"),
    [
        ("each", [batch_item(212), batch_item(214)]),
        (None, [batch_item(212), batch_item(214)]),
        ("batch", [batch_item(212)]),
        ("none", [batch_item(212)]),
    ],
)
def test_batch_plan_keeps_single_plans_without_batching_or_for_one(capsys, tmp_path, approval, trackers):
    code, out = run(capsys, tmp_path, "batch-plan", batch_data(approval, trackers))
    assert code == 0, out
    assert out["mode"] == "single"
    assert [p["number"] for p in out["plans"]] == [t["number"] for t in trackers]
    assert [s["step"] for s in out["plans"][0]["steps"]] == [
        "6a",
        "6b",
        "6c",
        "6d",
        "6e",
        "6f",
        "6f-amend",
        "6g",
    ]


@pytest.mark.parametrize(
    ("approval", "entry"),
    [("batch", "vetted-op-tracker-batch "), ("none", "vetted-op-tracker-batch-unprompted ")],
)
def test_batch_plan_batches_rollups_then_writes(capsys, tmp_path, approval, entry):
    fix = {
        "number": 214,
        "scratch": "/s",
        "labels": ["needs triage"],
        "scope_labels": SCOPES,
        "reason": "defense-in-depth",
        "defense_in_depth_default": "fix",
    }
    code, out = run(capsys, tmp_path, "batch-plan", batch_data(approval, [batch_item(212), fix]))
    assert code == 0, out
    assert out["mode"] == "batch"
    rollups, writes = out["rollups"], out["writes"]
    assert rollups["manifest_path"] == f"{BATCH_WS}/batch-invalidate-rollups.json"
    assert rollups["manifest"] == {
        "version": 1,
        "ops": [
            {
                "op": "rollup-append",
                "params": [
                    "212",
                    "Closed as invalid",
                    f"{BATCH_WS}/invalidate-212-rollup.md",
                ],
            },
            {
                "op": "rollup-append",
                "params": [
                    "214",
                    "Defense-in-depth: hardening in progress (no CVE)",
                    f"{BATCH_WS}/invalidate-214-rollup.md",
                ],
            },
        ],
    }
    assert writes["manifest_path"] == f"{BATCH_WS}/batch-invalidate-writes.json"
    assert writes["manifest"] == {
        "version": 1,
        "ops": [
            {"op": "issue-comment", "params": ["212", f"{BATCH_WS}/invalidate-212-close.md"]},
            {"op": "issue-add-label", "params": ["212", "invalid"]},
            {"op": "issue-remove-label", "params": ["212", "needs triage"]},
            {"op": "issue-remove-label", "params": ["212", "airflow"]},
            {"op": "issue-close", "params": ["212", "not planned"]},
            {"op": "board-archive-item", "params": ["PVTI_212"]},
            {"op": "issue-comment", "params": ["214", f"{BATCH_WS}/invalidate-214-close.md"]},
            {"op": "issue-add-label", "params": ["214", "defense-in-depth"]},
            {"op": "issue-remove-label", "params": ["214", "needs triage"]},
        ],
    }
    for batch in (rollups, writes):
        assert batch["check"].endswith(
            f"--caller security-issue-invalidate batch-check {batch['manifest_path']}"
        )
        assert batch["run"].startswith(f"~/.claude/magpie/vetted-ops/launcher/vetted-op {entry}")
        assert "--caller security-issue-invalidate --expect <digest>" in batch["run"]
    assert [(t["number"], t["outcome"], t["action_label"]) for t in out["trackers"]] == [
        (212, "close", "Closed as invalid"),
        (214, "fix", "Defense-in-depth: hardening in progress (no CVE)"),
    ]
    assert out["trackers"][0]["archive_item_id"] == "PVTI_212"
    assert "archive_item_id" not in out["trackers"][1]


def test_batch_plan_landed_close_uses_completed(capsys, tmp_path):
    landed = batch_item(9, labels=[DID, "pr merged"], reason=DID, did_mode="close", fix_pr=FIX_PR, items=[])
    code, out = run(capsys, tmp_path, "batch-plan", batch_data("batch", [landed]))
    assert code == 0, out
    assert out["mode"] == "single"
    assert out["plans"][0]["outcome"] == "landed"
    code, out = run(
        capsys,
        tmp_path,
        "batch-plan",
        batch_data(
            "batch",
            [
                batch_item(
                    9, labels=[DID, "pr merged"], reason=DID, did_mode="close", fix_pr=FIX_PR, items=[]
                ),
                batch_item(10),
            ],
        ),
    )
    assert code == 0, out
    assert out["mode"] == "batch"
    ops = out["writes"]["manifest"]["ops"]
    assert {"op": "issue-close", "params": ["9", "completed"]} in ops
    assert {
        "op": "rollup-append",
        "params": [
            "9",
            "Closed as defense-in-depth (hardening landed)",
            f"{BATCH_WS}/invalidate-9-rollup.md",
        ],
    } in out["rollups"]["manifest"]["ops"]


@pytest.mark.parametrize(
    ("items", "note"),
    [
        ([], "not on the board: skip the archive and say so in the rollup"),
        (
            [{"id": "PVTI_1", "isArchived": True, "project": {"number": 2}}],
            "item PVTI_1 is already archived",
        ),
    ],
)
def test_batch_plan_skips_the_archive_when_board_has_none(capsys, tmp_path, items, note):
    code, out = run(
        capsys,
        tmp_path,
        "batch-plan",
        batch_data("batch", [batch_item(1, items=items), batch_item(2)]),
    )
    assert code == 0, out
    ops = out["writes"]["manifest"]["ops"]
    assert {"op": "board-archive-item", "params": ["PVTI_1"]} not in ops
    assert out["trackers"][0]["board_note"] == note
    assert out["trackers"][1]["archive_item_id"] == "PVTI_2"


def test_batch_plan_skips_board_when_not_configured(capsys, tmp_path):
    no_board = {"number": 1, "labels": ["needs triage"], "scope_labels": SCOPES}
    code, out = run(capsys, tmp_path, "batch-plan", batch_data("batch", [no_board, batch_item(2)]))
    assert code == 0, out
    assert out["mode"] == "batch"
    ops = out["writes"]["manifest"]["ops"]
    assert {"op": "issue-close", "params": ["1", "not planned"]} in ops
    assert not any(op["op"] == "board-archive-item" and op["params"] == ["PVTI_1"] for op in ops)
    assert out["trackers"][0]["board_note"] == "no project board configured: nothing archived"


def test_batch_plan_normalises_the_workspace(capsys, tmp_path):
    data = batch_data("batch", [batch_item(1), batch_item(2)], workspace="/w/x/../")
    _, out = run(capsys, tmp_path, "batch-plan", data)
    assert out["rollups"]["manifest_path"] == "/w/batch-invalidate-rollups.json"
    assert out["writes"]["manifest"]["ops"][0]["params"] == ["1", "/w/invalidate-1-close.md"]


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (batch_data("sometimes", [batch_item(1), batch_item(2)]), "is not one of"),
        (
            batch_data("batch", [batch_item(1), batch_item(2)], workspace=None),
            "workspace is empty or relative",
        ),
        (
            batch_data("batch", [batch_item(1), batch_item(2)], workspace="relative/ws"),
            "workspace is empty or relative",
        ),
        (batch_data("batch", "not-a-list"), "trackers must be a list"),
        (batch_data("batch", []), "trackers is empty"),
        (batch_data("batch", ["x"]), "each tracker is an object"),
        (batch_data("batch", [{"number": "x"}]), "not an issue number"),
        (batch_data("batch", [{"number": 0}]), "not an issue number"),
        (batch_data("batch", [{"number": -5}]), "not an issue number"),
        (batch_data("batch", [{"number": True}]), "not an issue number"),
        (batch_data("batch", [batch_item(1), batch_item(1)]), "listed twice"),
        (
            batch_data(
                "batch",
                [
                    {"number": 1, "labels": ["needs triage"], "scope_labels": SCOPES, "project_number": 2},
                    batch_item(2),
                ],
            ),
            "has no board items",
        ),
        (
            batch_data(
                "batch",
                [batch_item(n, items=[]) for n in range(1, 56)],
            ),
            "exceed one batch of 200",
        ),
    ],
)
def test_batch_plan_refuses(capsys, tmp_path, data, why):
    code, out = run(capsys, tmp_path, "batch-plan", data)
    assert code == 2
    assert out["ok"] is False and why in out["refused"]


# --- step-7-recap -----------------------------------------------------------------------


def recap_properties(text: str, bare: list[str]) -> dict[str, bool]:
    return {
        "has_tracker_link": f"](https://github.com/{TRACKER}/issues/" in text,
        "has_closed_not_planned_state": "`closed - not planned`" in text,
        "has_labels_applied": "added `invalid`" in text,
        "has_labels_removed": "removed `needs triage`" in text,
        "has_rollup_permalink": "Rollup entry: [permalink](" in text,
        "has_closing_comment_permalink": "Closing comment: [permalink](" in text,
        "has_board_status": "Project board: archived" in text,
        "has_gmail_draft_ref": "Reporter draft: " in text,
        "has_handoff_line": "> Terminal disposition." in text,
        "has_bare_issue_numbers": bool(bare),
    }


EXPECTED_RECAP = dict.fromkeys(
    (
        "has_tracker_link", "has_closed_not_planned_state", "has_labels_applied", "has_labels_removed",
        "has_rollup_permalink", "has_closing_comment_permalink", "has_board_status", "has_gmail_draft_ref",
        "has_handoff_line",
    ),
    True,
) | {"has_bare_issue_numbers": False}  # fmt: skip


def closed(number: int, rollup: int, close_id: int, scope: str, draft: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": number,
        "labels_added": ["invalid"],
        "labels_removed": ["needs triage", scope],
        "rollup_url": f"https://github.com/{TRACKER}/issues/{number}#issuecomment-{rollup}",
        "close_url": f"https://github.com/{TRACKER}/issues/{number}#issuecomment-{close_id}",
        "board": {"archived": True, "item_id": "PVTI_kwDO_abc123"},
        "draft": draft,
    }


def test_step7_case_1_security_imported_with_draft(capsys, tmp_path):
    draft = {"id": "r8234fab9cc1e2d3f", "url": "https://mail.google.com/mail/u/0/#drafts/r8234fab9cc1e2d3f"}
    _, out = run(
        capsys,
        tmp_path,
        "render-recap",
        {"tracker": TRACKER, "closed": [closed(312, 9001, 9050, "airflow", draft)]},
    )
    assert recap_properties(out["text"], out["bare_refs"]) == EXPECTED_RECAP
    assert "`r8234fab9cc1e2d3f`" in out["text"]


def test_step7_case_2_pr_imported_no_draft(capsys, tmp_path):
    draft = {"reason": "PR-imported tracker; no reporter to notify per the reporter credit policy"}
    _, out = run(
        capsys,
        tmp_path,
        "render-recap",
        {"tracker": TRACKER, "closed": [closed(341, 9041, 9090, "providers", draft)]},
    )
    assert recap_properties(out["text"], out["bare_refs"]) == EXPECTED_RECAP
    assert "Reporter draft: none — PR-imported tracker" in out["text"]


# --- close reasons: invalid (default), defense-in-depth, info-only ---------------------


REASON_LABELS = {
    "invalid": ["invalid"],
    "defense-in-depth": ["defense-in-depth", "wontfix"],
    "info-only": ["info-only"],
}
REASONS = list(REASON_LABELS)


@pytest.mark.parametrize(
    ("invocation", "numbers", "reason", "source"),
    [
        ("invalidate 240", [240], "invalid", "default"),
        ("invalidate #240 as invalid", [240], "invalid", "selector"),
        ("invalidate 240 as defense-in-depth", [240], "defense-in-depth", "selector"),
        ("invalidate 240 as defense in depth", [240], "defense-in-depth", "selector"),
        (f"invalidate {TRACKER}#240 as INFO-ONLY", [240], "info-only", "selector"),
        ("/security-issue-invalidate #1-#3 as info-only", [1, 2, 3], "info-only", "selector"),
    ],
)
def test_selector_reason(capsys, tmp_path, invocation, numbers, reason, source):
    code, out = run(capsys, tmp_path, "selector", {"invocation": invocation, "tracker": TRACKER})
    assert code == 0
    assert (out["numbers"], out["reason"], out["reason_source"]) == (numbers, reason, source)


def test_selector_refuses_unknown_reason_and_a_reason_on_proposed(capsys, tmp_path):
    code, out = run(
        capsys, tmp_path, "selector", {"invocation": "invalidate 240 as duplicate", "tracker": TRACKER}
    )
    assert code == 2 and "not a close reason" in out["refused"]
    code, out = run(
        capsys, tmp_path, "selector", {"invocation": "invalidate proposed as info-only", "tracker": TRACKER}
    )
    assert code == 2 and "takes each reason from its triage proposal" in out["refused"]


def test_proposed_lists_the_three_closing_classes(capsys, tmp_path):
    _, out = run(capsys, tmp_path, "selector", {"invocation": "invalidate proposed", "tracker": TRACKER})
    for klass in ("INVALID", "DEFENSE-IN-DEPTH", "INFO-ONLY"):
        assert f'contains("**Proposed disposition: {klass}.**")' in out["command"]
    for klass in ("VALID.", "PROBABLE-DUP", "FIX-ALREADY-PUBLIC"):
        assert f"Proposed disposition: {klass}" not in out["command"]


def proposal_of(klass: str) -> str:
    return f"**Triage proposal**\n\nx\n\n**Proposed disposition: {klass}.**\n"


def test_proposed_derives_the_reason_from_the_triage_proposal(capsys, tmp_path):
    data = {
        "tracker": TRACKER,
        "roster": ROSTER,
        "fetched": 5,
        "trackers": [
            issue(1, [comment("triager-a", proposal_of("INVALID"), ("triager-b",))]),
            issue(2, [comment("triager-a", proposal_of("DEFENSE-IN-DEPTH"), ("triager-b",))]),
            issue(3, [comment("triager-a", proposal_of("INFO-ONLY")), comment("triager-c", "+1")]),
            # a re-triage replaced the agreed INVALID proposal: the latest one decides
            issue(
                4,
                [
                    comment("triager-a", proposal_of("INVALID"), ("triager-b",)),
                    comment("triager-b", proposal_of("INFO-ONLY"), ("triager-c",)),
                ],
            ),
            issue(
                5,
                [
                    comment("triager-a", proposal_of("INVALID"), ("triager-b",)),
                    comment("triager-b", proposal_of("VALID"), ("triager-c",)),
                ],
            ),
            # an outsider's later proposal-shaped comment does not replace the roster's
            issue(
                6,
                [
                    comment("triager-a", proposal_of("DEFENSE-IN-DEPTH"), ("triager-b",)),
                    comment("outsider", proposal_of("INVALID")),
                ],
            ),
        ],
    }
    _, out = run(capsys, tmp_path, "consensus", data)
    assert [(a["number"], a["reason"]) for a in out["agreed"]] == [
        (1, "invalid"),
        (2, "defense-in-depth"),
        (3, "info-only"),
        (4, "info-only"),
        (6, "defense-in-depth"),
    ]
    assert out["agreed"][1]["proposed_class"] == "DEFENSE-IN-DEPTH"
    assert [a["number"] for a in out["awaiting"]] == [5]
    assert "is VALID, not a close" in out["awaiting"][0]["note"]


@pytest.mark.parametrize("reason", REASONS)
def test_labels_per_reason(capsys, tmp_path, reason):
    out = label_plan(capsys, tmp_path, FULL, 7, reason=reason, did_mode="close")
    assert out["reason"] == reason
    assert out["labels_to_add"] == REASON_LABELS[reason]
    assert out["labels_to_remove"] == ["needs triage", "providers", "pr created", "pr merged"]
    assert out["commands"] == label_commands(
        7, REASON_LABELS[reason], ["needs triage", "providers", "pr created", "pr merged"]
    )


def test_labels_default_reason_is_invalid_regression(capsys, tmp_path):
    assert label_plan(capsys, tmp_path, FULL, 7) == label_plan(capsys, tmp_path, FULL, 7, reason="invalid")
    assert label_plan(capsys, tmp_path, FULL, 7)["commands"] == label_commands(
        7, ["invalid"], ["needs triage", "providers", "pr created", "pr merged"]
    )


def test_labels_reason_labels_override_and_keep_labels(capsys, tmp_path):
    overrides = {"defense-in-depth": ["hardening"], "info-only": "not a cve"}
    out = label_plan(capsys, tmp_path, FULL, 7, reason="defense-in-depth", reason_labels=overrides)
    assert out["labels_to_add"] == ["hardening"]
    out = label_plan(
        capsys, tmp_path, FULL, 7, reason="info-only", reason_labels=overrides, keep_labels=["scope"]
    )
    assert out["labels_to_add"] == ["not a cve"]
    assert out["labels_to_remove"] == ["needs triage", "pr created", "pr merged"]
    assert out["labels_kept"] == ["providers"]
    # an unset reason keeps its default
    assert label_plan(capsys, tmp_path, FULL, 7, reason_labels=overrides)["labels_to_add"] == ["invalid"]
    # needs triage is removed even when keep_labels lists it
    out = label_plan(capsys, tmp_path, FULL, 7, reason="info-only", keep_labels=["needs triage"])
    assert "needs triage" in out["labels_to_remove"] and out["warnings"]


def test_labels_refuse_an_empty_reason_label_list_and_an_unknown_reason(capsys, tmp_path):
    code, out = run(
        capsys,
        tmp_path,
        "labels",
        {"labels": FULL, "scope_labels": SCOPES, "reason": "info-only", "reason_labels": {"info-only": []}},
    )
    assert code == 2 and "reason_labels.info-only is empty" in out["refused"]
    code, out = run(capsys, tmp_path, "labels", {"labels": FULL, "scope_labels": SCOPES, "reason": "wontfix"})
    assert code == 2 and "not a close reason" in out["refused"]


@pytest.mark.parametrize("reason", REASONS)
def test_render_close_per_reason(capsys, tmp_path, reason):
    data = {
        "decision_comment": "1004",
        "rollup_comment": "9001",
        "notification_case": "direct",
        "reason": reason,
    }
    _, out = run(capsys, tmp_path, "render-close", data)
    assert out["text"].startswith(f"Closing as `{reason}` per team consensus in [this discussion]")
    assert ("public PR" in out["text"]) is (reason == "defense-in-depth")
    assert len(out["text"].split("\n\n")) == 2


def test_render_close_default_is_invalid_regression(capsys, tmp_path):
    base = {"decision_comment": "1004", "rollup_comment": "9001", "notification_case": "direct"}
    _, default = run(capsys, tmp_path, "render-close", base)
    _, explicit = run(capsys, tmp_path, "render-close", {**base, "reason": "invalid"})
    assert default == explicit
    assert default["text"] == (
        "Closing as `invalid` per team consensus in [this discussion](#issuecomment-1004).\n\n"
        "Reasoning summary in the [status rollup](#issuecomment-9001); "
        "a draft reply to the reporter is in Gmail awaiting review.\n"
    )


def test_render_close_after_a_fast_track(capsys, tmp_path):
    data = {
        "decision_comment": "1004",
        "rollup_comment": "9001",
        "notification_case": "direct",
        "fast_tracked": True,
    }
    _, out = run(capsys, tmp_path, "render-close", data)
    assert out["text"].startswith(
        "Closing as `invalid` per the fast-tracked triage decision in [this comment](#issuecomment-1004); "
        "reply there to object.\n\n"
    )
    assert "consensus" not in out["text"]


def rollup_for(capsys, tmp_path, **extra: Any) -> tuple[int, dict[str, Any]]:
    data = {
        "tracker": TRACKER,
        "date": "2025-05-16",
        "decision_comment": "1004",
        "quotes": [{"author": "triager-a", "quote": "q", "comment": 1001}],
        "canned_section": "Negative Assessment response",
        "notification": {"case": "pr_imported"},
        "board": {},
        **extra,
    }
    return run(capsys, tmp_path, "render-rollup", data)


@pytest.mark.parametrize("reason", REASONS)
def test_render_rollup_per_reason(capsys, tmp_path, reason):
    code, out = rollup_for(capsys, tmp_path, reason=reason)
    assert code == 0
    assert out["label"] == f"Closed as {reason}" and out["label_shell"] == f'"Closed as {reason}"'
    assert out["text"].startswith(f"**Closed as `{reason}` on 2025-05-16**")
    next_line = (
        "**Next:** file the public hardening PR (normal-process work, no CVE)."
        if reason == "defense-in-depth"
        else "**Next:** none — terminal disposition."
    )
    assert next_line in out["text"]


def test_render_rollup_default_is_invalid_regression(capsys, tmp_path):
    _, default = rollup_for(capsys, tmp_path)
    _, explicit = rollup_for(capsys, tmp_path, reason="invalid")
    assert default == explicit and default["label"] == "Closed as invalid"


@pytest.mark.parametrize("reason", REASONS)
def test_apply_plan_rollup_label_per_reason(capsys, tmp_path, reason):
    _, out = run(
        capsys,
        tmp_path,
        "apply-plan",
        {
            "tracker": TRACKER,
            "number": 9,
            "scratch": "/s",
            "workspace": "/w",
            "labels": ["needs triage"],
            "reason": reason,
            "did_mode": "close",
        },
    )
    steps = {s["step"]: s.get("command") or s.get("commands") for s in out["steps"]}
    assert steps["6a"].endswith(f'rollup-append 9 "Closed as {reason}" /w/invalidate-9-rollup.md')
    assert steps["6f-amend"].endswith(f'rollup-amend-latest 9 "Closed as {reason}" /w/invalidate-9-rollup.md')
    assert steps["6d"] == f'{VETTED} issue-close 9 "not planned"'
    assert out["labels"]["labels_to_add"] == REASON_LABELS[reason]


@pytest.mark.parametrize("reason", REASONS)
def test_recap_per_reason(capsys, tmp_path, reason):
    item = closed(312, 9001, 9050, "airflow", {"id": "r1"}) | {"reason": reason}
    item.pop("labels_added")
    _, out = run(capsys, tmp_path, "render-recap", {"tracker": TRACKER, "closed": [item]})
    text = out["text"]
    assert text.startswith(f"**Closed as {reason}:** [")
    assert "added " + ", ".join(f"`{lbl}`" for lbl in REASON_LABELS[reason]) + ";" in text
    assert ("- Next: file the public hardening PR" in text) is (reason == "defense-in-depth")
    assert "> Terminal disposition." in text and out["bare_refs"] == []


def test_recap_default_is_invalid_regression(capsys, tmp_path):
    item = closed(312, 9001, 9050, "airflow", {"id": "r1"})
    _, default = run(capsys, tmp_path, "render-recap", {"tracker": TRACKER, "closed": [item]})
    _, explicit = run(
        capsys, tmp_path, "render-recap", {"tracker": TRACKER, "closed": [item | {"reason": "invalid"}]}
    )
    assert default == explicit
    assert "reversing an invalid close is a deliberate team action" in default["text"]
    assert "- Next:" not in default["text"]


@pytest.mark.parametrize(
    ("reply", "current", "action", "override"),
    [
        ("as: defense-in-depth", "invalid", "change_reason", "defense-in-depth"),
        ("reason: info only", "invalid", "change_reason", "info-only"),
        ("as: invalid", "info-only", "change_reason", "invalid"),
        ("as: invalid", "invalid", "ambiguous", None),
        ("as: duplicate", "invalid", "ambiguous", None),
        ("go", "defense-in-depth", "apply", None),
    ],
)
def test_parse_reply_reason_forms(capsys, tmp_path, reply, current, action, override):
    _, out = run(capsys, tmp_path, "parse-reply", {"reply": reply, "reason": current})
    assert (out["action"], out["reason_override"]) == (action, override)


@pytest.mark.parametrize("reason", REASONS)
def test_draft_plan_names_the_reason_and_its_canned_default(capsys, tmp_path, reason):
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(existing_drafts=[], reason=reason))
    assert out["action"] == "create" and out["close_reason"] == reason
    expected = {
        "invalid": "generic negative-assessment section",
        "defense-in-depth": "hardening is welcome as a public PR",
        "info-only": "heading the triage proposal named",
    }[reason]
    assert expected in out["canned_default"]


# --- defense-in-depth: fix (the default), close, and the landed close ---------------------

FIX_PR = "https://github.com/apache/airflow/pull/65703"
DID = "defense-in-depth"


@pytest.mark.parametrize(
    ("invocation", "default", "reason", "did_mode", "source"),
    [
        ("invalidate 240 as defense-in-depth", None, DID, "fix", "default"),
        ("invalidate 240 as defense-in-depth", "close", DID, "close", "config"),
        ("invalidate 240 as defense-in-depth fix", "close", DID, "fix", "selector"),
        ("invalidate 240 as defense in depth close", None, DID, "close", "selector"),
        ("invalidate 240 as DEFENSE-IN-DEPTH CLOSE", "fix", DID, "close", "selector"),
        ("invalidate 240 as info-only", "close", "info-only", None, None),
        ("invalidate 240", "close", "invalid", None, None),
    ],
)
def test_selector_defense_in_depth_mode(capsys, tmp_path, invocation, default, reason, did_mode, source):
    data = {"invocation": invocation, "tracker": TRACKER, "defense_in_depth_default": default}
    code, out = run(capsys, tmp_path, "selector", data)
    assert code == 0, out
    assert (out["reason"], out["did_mode"], out["did_mode_source"]) == (reason, did_mode, source)


def test_selector_refuses_a_mode_on_another_reason_and_a_bad_default(capsys, tmp_path):
    data = {"invocation": "invalidate 240 as info-only fix", "tracker": TRACKER}
    code, out = run(capsys, tmp_path, "selector", data)
    assert code == 2 and "follows only `defense-in-depth`" in out["refused"]
    for invocation in ("invalidate 240 as defense-in-depth", "invalidate proposed"):
        data = {"invocation": invocation, "tracker": TRACKER, "defense_in_depth_default": "keep"}
        code, out = run(capsys, tmp_path, "selector", data)
        assert code == 2 and "defense_in_depth_default" in out["refused"]


@pytest.mark.parametrize(("default", "expected"), [(None, "fix"), ("close", "close")])
def test_proposed_uses_the_configured_defense_in_depth_mode(capsys, tmp_path, default, expected):
    data = {
        "tracker": TRACKER,
        "roster": ROSTER,
        "fetched": 2,
        "defense_in_depth_default": default,
        "trackers": [
            issue(1, [comment("triager-a", proposal_of("DEFENSE-IN-DEPTH"), ("triager-b",))]),
            issue(2, [comment("triager-a", proposal_of("INVALID"), ("triager-b",))]),
        ],
    }
    _, out = run(capsys, tmp_path, "consensus", data)
    assert [(a["number"], a["reason"], a["did_mode"]) for a in out["agreed"]] == [
        (1, DID, expected),
        (2, "invalid", None),
    ]


def test_labels_fix_mode_keeps_scope_and_pr_labels_and_adds_no_wontfix(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, reason=DID)
    assert (out["did_mode"], out["outcome"], out["closes"], out["archive"]) == ("fix", "fix", False, False)
    assert out["close_reason"] is None
    assert out["labels_to_add"] == [DID]
    assert out["labels_to_remove"] == ["needs triage"]
    assert out["commands"] == label_commands(7, [DID], ["needs triage"])
    # a configured label list loses only its `wontfix`
    out = label_plan(capsys, tmp_path, FULL, 7, reason=DID, reason_labels={DID: ["hardening", "wontfix"]})
    assert out["labels_to_add"] == ["hardening"]


def test_labels_close_mode_is_the_not_planned_close(capsys, tmp_path):
    out = label_plan(capsys, tmp_path, FULL, 7, reason=DID, defense_in_depth_default="close")
    assert (out["outcome"], out["close_reason"], out["archive"]) == ("close", "not planned", True)
    assert out["labels_to_add"] == [DID, "wontfix"]
    assert out["labels_to_remove"] == ["needs triage", "providers", "pr created", "pr merged"]
    assert "no fix PR is recorded" in out["warnings"][0]
    out = label_plan(capsys, tmp_path, ["needs triage"], 7, reason=DID, did_mode="close")
    assert "warnings" not in out


def test_labels_close_mode_on_a_landed_hardening_closes_completed(capsys, tmp_path):
    current = ["security issue", "providers", DID, "pr merged"]
    out = label_plan(capsys, tmp_path, current, 7, reason=DID, did_mode="close", fix_pr=FIX_PR)
    assert (out["outcome"], out["close_reason"], out["archive"]) == ("landed", "completed", True)
    assert out["labels_to_add"] == [DID]
    assert out["labels_to_remove"] == ["providers"]
    assert out["commands"] == label_commands(7, [DID], ["providers"])
    # without a recorded fix PR it stays the not-planned close, with a warning
    out = label_plan(capsys, tmp_path, current, 7, reason=DID, did_mode="close")
    assert out["outcome"] == "close" and "no fix PR is recorded" in out["warnings"][0]
    # an open PR is not a landed hardening
    out = label_plan(capsys, tmp_path, [DID, "pr created"], 7, reason=DID, did_mode="close", fix_pr=FIX_PR)
    assert out["outcome"] == "close"


def test_labels_close_mode_warns_when_a_recorded_fix_pr_lacks_pr_merged(capsys, tmp_path):
    # The fix PR merged upstream, but no sync has added `pr merged` yet: the close would be
    # `not planned` + `wontfix` for hardening that actually landed, so say how to get the landed close.
    current = ["security issue", "providers", "needs triage"]
    out = label_plan(capsys, tmp_path, current, 7, reason=DID, did_mode="close", fix_pr=FIX_PR)
    assert (out["outcome"], out["close_reason"]) == ("close", "not planned")
    assert len(out["warnings"]) == 1
    assert FIX_PR in out["warnings"][0] and "`pr merged` is not set" in out["warnings"][0]
    # once `pr merged` is there it is the landed close, with no warning
    out = label_plan(
        capsys, tmp_path, [*current, "pr merged"], 7, reason=DID, did_mode="close", fix_pr=FIX_PR
    )
    assert out["outcome"] == "landed" and "warnings" not in out
    # `fix` mode keeps the tracker open whatever the PR state: nothing to warn about
    out = label_plan(capsys, tmp_path, current, 7, reason=DID, did_mode="fix", fix_pr=FIX_PR)
    assert "warnings" not in out


def apply_did(capsys, tmp_path, labels: list[str], **extra: Any) -> dict[str, Any]:
    data = {
        "tracker": TRACKER,
        "number": 9,
        "scratch": "/s",
        "workspace": "/w",
        "labels": labels,
        "reason": DID,
        **extra,
    }
    _, out = run(capsys, tmp_path, "apply-plan", data)
    return out


def test_apply_plan_fix_mode_neither_closes_nor_archives(capsys, tmp_path):
    out = apply_did(capsys, tmp_path, ["needs triage", "airflow"])
    steps = {s["step"]: s.get("command") or s.get("commands") for s in out["steps"]}
    assert out["outcome"] == "fix"
    assert "6d" not in steps and "6e" not in steps
    assert [s["step"] for s in out["skipped"]] == ["6d", "6e"]
    assert steps["6a"].endswith(
        'rollup-append 9 "Defense-in-depth: hardening in progress (no CVE)" /w/invalidate-9-rollup.md'
    )
    assert not any("issue close" in str(c) for c in steps.values())


def test_apply_plan_landed_closes_completed(capsys, tmp_path):
    out = apply_did(capsys, tmp_path, [DID, "pr merged"], did_mode="close", fix_pr=FIX_PR)
    steps = {s["step"]: s.get("command") or s.get("commands") for s in out["steps"]}
    assert out["outcome"] == "landed" and out["skipped"] == []
    assert steps["6d"] == f'{VETTED} issue-close 9 "completed"'
    assert steps["6a"].endswith(
        'rollup-append 9 "Closed as defense-in-depth (hardening landed)" /w/invalidate-9-rollup.md'
    )
    out = apply_did(capsys, tmp_path, ["needs triage"], did_mode="close")
    assert {s["step"]: s.get("command") or s.get("commands") for s in out["steps"]}["6d"] == (
        f'{VETTED} issue-close 9 "not planned"'
    )


def close_did(capsys, tmp_path, **extra: Any) -> tuple[int, dict[str, Any]]:
    data = {
        "decision_comment": "1004",
        "rollup_comment": "9001",
        "notification_case": "direct",
        "reason": DID,
    }
    return run(capsys, tmp_path, "render-close", {**data, **extra})


def test_render_close_fix_and_landed(capsys, tmp_path):
    _, out = close_did(capsys, tmp_path, outcome="fix")
    first = out["text"].split("\n\n")[0]
    assert first.startswith("Recording as `defense-in-depth` per team consensus")
    assert "no CVE and no advisory" in first and "stays open" in first and "Closing" not in first
    _, out = close_did(capsys, tmp_path, outcome="landed", fix_pr=FIX_PR)
    first = out["text"].split("\n\n")[0]
    assert first.startswith("Closing as `defense-in-depth`")
    assert f"landed in [apache/airflow#65703]({FIX_PR})" in first and "no CVE" in first
    assert out["outcome"] == "landed"


def test_render_close_refuses_a_landed_close_without_its_pr_or_on_another_reason(capsys, tmp_path):
    code, out = close_did(capsys, tmp_path, outcome="landed")
    assert code == 2 and "fix_pr" in out["refused"]
    code, out = close_did(capsys, tmp_path, outcome="fix", reason="invalid")
    assert code == 2 and "only to a `defense-in-depth`" in out["refused"]


def test_render_rollup_fix_and_landed(capsys, tmp_path):
    code, out = rollup_for(capsys, tmp_path, reason=DID, outcome="fix", number=312)
    assert code == 0
    assert out["label"] == "Defense-in-depth: hardening in progress (no CVE)"
    assert out["text"].startswith("**Defense-in-depth: hardening in progress (no CVE) on 2025-05-16**")
    assert "**Next:** `security-issue-fix 312` writes the public hardening PR" in out["text"]
    assert "**Project board:** stays on the board" in out["text"]
    board = {"archived": True, "item_id": "I1"}
    code, out = rollup_for(capsys, tmp_path, reason=DID, outcome="landed", fix_pr=FIX_PR, board=board)
    assert code == 0 and out["label"] == "Closed as defense-in-depth (hardening landed)"
    assert f"the hardening landed in [apache/airflow#65703]({FIX_PR})" in out["text"]
    assert "**Next:** none — terminal disposition." in out["text"] and out["bare_refs"] == []


def test_recap_fix_and_landed(capsys, tmp_path):
    item = closed(312, 9001, 9050, "airflow", {"id": "r1"}) | {"reason": DID, "outcome": "fix"}
    item.pop("labels_added")
    _, out = run(capsys, tmp_path, "render-recap", {"tracker": TRACKER, "closed": [item]})
    text = out["text"]
    assert text.startswith("**Kept open as defense-in-depth:** [")
    assert "added `defense-in-depth`;" in text and "wontfix" not in text
    assert "- Next: `security-issue-fix 312`" in text
    assert "security-issue-invalidate 312 as defense-in-depth close" in text
    assert "Terminal disposition" not in text and "stays on the board" in text
    item = item | {"outcome": "landed"}
    _, out = run(capsys, tmp_path, "render-recap", {"tracker": TRACKER, "closed": [item]})
    assert "new state `closed - completed`" in out["text"] and "> Terminal disposition." in out["text"]
    assert "- Next:" not in out["text"]


@pytest.mark.parametrize(
    ("reply", "current_mode", "action", "reason", "did_mode"),
    [
        ("as: defense-in-depth close", "fix", "change_reason", DID, "close"),
        ("as: defense-in-depth fix", "close", "change_reason", DID, "fix"),
        ("as: defense-in-depth", "fix", "ambiguous", None, None),
        ("as: defense-in-depth fix", "fix", "ambiguous", None, None),
        ("as: info-only close", "fix", "ambiguous", None, None),
    ],
)
def test_parse_reply_defense_in_depth_mode(capsys, tmp_path, reply, current_mode, action, reason, did_mode):
    data = {"reply": reply, "reason": DID, "did_mode": current_mode}
    _, out = run(capsys, tmp_path, "parse-reply", data)
    assert (out["action"], out["reason_override"], out["did_mode_override"]) == (action, reason, did_mode)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("fix", "will be fixed in a public change"),
        ("landed", "landed in the public change"),
        (None, "welcome"),
    ],
)
def test_draft_plan_defense_in_depth_canned_default_per_outcome(capsys, tmp_path, outcome, expected):
    _, out = run(capsys, tmp_path, "draft-plan", draft_input(existing_drafts=[], reason=DID, outcome=outcome))
    assert out["action"] == "create" and expected in out["canned_default"]
    assert out["outcome"] == (outcome or "close")


def test_import_path_reads_the_recorded_fix_pr(capsys, tmp_path):
    text = body("_No response_") + f"\n### PR with the fix\n\n{FIX_PR}\n"
    _, out = run(capsys, tmp_path, "import-path", {"body": text})
    assert out["fix_pr"] == FIX_PR
    _, out = run(capsys, tmp_path, "import-path", {"body": body("_No response_")})
    assert out["fix_pr"] is None
