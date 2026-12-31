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
"""`security-management unused-cve`, and the three skills' own commands that use its rules, through the CLI."""

import json
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main

TRACKER = "airflow-s/airflow-s"
WS = "/ws/vetted"
CVE = "CVE-2026-11111"
OTHER = "CVE-2026-22222"
URL = "https://cveprocess.apache.org/cve5/<CVE-ID>"
FREE = {"cve_id": CVE, "state": "allocated", "shared": False, "ledger": 9}


def run(capsys, tmp_path: Path, command: str, data: dict[str, Any], family: str = "unused-cve"):
    path = tmp_path / f"{command}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code = main([family, command, "--input", str(path)])
    return code, json.loads(capsys.readouterr().out)


def ok(capsys, tmp_path, command: str, data: dict[str, Any], family: str = "unused-cve") -> dict[str, Any]:
    code, out = run(capsys, tmp_path, command, data, family)
    assert code == 0, out
    return out


def record(cve: str, status: str, tracker: int, ident: int = 0) -> dict[str, Any]:
    link = f"[{TRACKER}#{tracker}](https://github.com/{TRACKER}/issues/{tracker})"
    text = f"<!-- unused-cve-v1 -->\ncve: {cve}\nstatus: {status}\ntracker: {link}\ndate: 2026-12-30\n"
    return {"body": text, **({"id": ident} if ident else {})}


# --- decide ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "action"),
    [
        ({}, "keep"),
        ({"unused_ids": "reuse"}, "keep"),
        ({"unused_ids": "retract"}, "retract"),
        ({"state": None}, "probe"),
        ({"state": "unknown"}, "ask"),
        ({"state": "review-ready"}, "retract"),
        ({"state": "publish-ready"}, "retract"),
        ({"state": "public"}, "retract"),
        ({"shared": True}, "retract"),
        ({"shared": None}, "ask"),
        ({"ledger": None}, "ask"),
    ],
)
def test_decide(capsys, tmp_path, change, action):
    assert ok(capsys, tmp_path, "decide", {**FREE, **change})["action"] == action


@pytest.mark.parametrize("change", [{"unused_ids": "recycle"}, {"shared": "no"}, {"cve_id": "CVE-1; x"}])
def test_decide_refuses_a_value_it_does_not_know(capsys, tmp_path, change):
    assert run(capsys, tmp_path, "decide", {**FREE, **change})[0] == 2


# --- keep-plan ---------------------------------------------------------------

KEEP: dict[str, Any] = {
    **FREE,
    "tracker": TRACKER,
    "number": 12,
    "caller": "security-issue-invalidate",
    "workspace": WS,
    "date": "2026-12-30",
}


def test_keep_plan_takes_the_claim_off_the_tracker_before_it_offers_the_id(capsys, tmp_path):
    out = ok(capsys, tmp_path, "keep-plan", {**KEEP, "labels": ["cve allocated", "airflow"]})
    assert [op["op"] for op in out["ops"]] == ["body-field-set", "issue-remove-label", "issue-comment"]
    assert out["ops"][-1]["params"][0] == "9"
    assert out["files"][0]["text"] == "_No response_\n"
    assert out["files"][1]["text"] == record(CVE, "kept", 12)["body"]
    assert out["commands"][0] == (
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-invalidate "
        f'body-field-set 12 "CVE tool link" {WS}/unused-cve-12-field.md'
    )
    assert out["commands"][1].endswith(
        'vetted-op --caller security-issue-invalidate issue-remove-label 12 "cve allocated"'
    )


def test_keep_plan_leaves_a_label_that_is_not_set_alone(capsys, tmp_path):
    out = ok(capsys, tmp_path, "keep-plan", {**KEEP, "labels": ["airflow"]})
    assert [op["op"] for op in out["ops"]] == ["body-field-set", "issue-comment"]


def test_keep_plan_points_a_joining_tracker_at_the_other_cve(capsys, tmp_path):
    data = {**KEEP, "joined_cve": OTHER, "record_url_template": URL, "labels": ["cve allocated"]}
    out = ok(capsys, tmp_path, "keep-plan", data)
    assert out["files"][0]["text"] == f"https://cveprocess.apache.org/cve5/{OTHER}\n"
    assert [op["op"] for op in out["ops"]] == ["body-field-set", "issue-comment"]
    assert run(capsys, tmp_path, "keep-plan", {**data, "joined_cve": CVE})[0] == 2


@pytest.mark.parametrize(
    "change",
    [
        {"shared": None},
        {"shared": True},
        {"state": "review-ready"},
        {"unused_ids": "retract"},
        {"workspace": "scratch"},
        {"date": "today"},
        {"number": 9},
        {"caller": "x; y"},
    ],
)
def test_keep_plan_refuses(capsys, tmp_path, change):
    assert run(capsys, tmp_path, "keep-plan", {**KEEP, **change})[0] == 2


# --- pick --------------------------------------------------------------------

READER = {"caller": "security-cve-allocate", "issues": [30]}


def test_pick_walks_from_the_ledger_lookup_to_the_proposal(capsys, tmp_path):
    out = ok(capsys, tmp_path, "pick", READER)
    assert out["verdict"] == "find-ledger"
    assert out["command"].endswith("issue-list-label open rejections-ledger")
    out = ok(capsys, tmp_path, "pick", {**READER, "ledger": 9})
    assert out["verdict"] == "read-ledger"
    assert out["command"].endswith("issue-comments-contain 9 unused-cve-v1")
    kept = {**READER, "ledger": 9, "comments": [record(CVE, "kept", 12)]}
    out = ok(capsys, tmp_path, "pick", kept)
    assert out["verdict"] == "probe" and "--state-only" in out["commands"][CVE]
    out = ok(capsys, tmp_path, "pick", {**kept, "states": {CVE: "allocated"}})
    assert out["verdict"] == "reuse"
    assert out["assigned"] == {"30": CVE} and out["given_up_by"] == {CVE: "12"}


@pytest.mark.parametrize(
    "change",
    [
        {"unused_ids": "retract"},
        {"ledger": None},
        {"ledger": 9, "comments": []},
        {"ledger": 9, "comments": ""},
        {"ledger": 9, "comments": [record(CVE, "kept", 12)], "states": {CVE: "retracted"}},
        {"ledger": 9, "comments": [record(CVE, "kept", 12), record(CVE, "used", 20)]},
    ],
)
def test_pick_reserves_when_nothing_can_be_reused(capsys, tmp_path, change):
    out = ok(capsys, tmp_path, "pick", {**READER, **change})
    assert out["verdict"] == "reserve" and out["reserve"] == ["30"]


def test_pick_passes_over_a_record_that_moved_on_and_names_it(capsys, tmp_path):
    comments = [record(CVE, "kept", 12), record(OTHER, "kept", 13)]
    data = {**READER, "ledger": 9, "comments": comments, "states": {CVE: "retracted"}}
    out = ok(capsys, tmp_path, "pick", data)
    assert out["verdict"] == "probe" and list(out["commands"]) == [OTHER]
    out = ok(capsys, tmp_path, "pick", {**data, "states": {CVE: "retracted", OTHER: "allocated"}})
    assert out["assigned"] == {"30": OTHER}
    assert out["skipped"] == [{"cve_id": CVE, "state": "retracted"}]


def test_pick_gives_a_batch_one_id_each_and_reserves_the_rest(capsys, tmp_path):
    comments = "\n".join(json.dumps(record(c, "kept", n)) for c, n in ((CVE, 12), (OTHER, 13)))
    states = {CVE: "allocated", OTHER: "allocated"}
    data = {**READER, "issues": [30, 31, 32], "ledger": 9, "comments": comments, "states": states}
    out = ok(capsys, tmp_path, "pick", data)
    assert out["assigned"] == {"30": CVE, "31": OTHER} and out["reserve"] == ["32"]


def test_pick_resumes_an_issue_that_already_claimed_an_id(capsys, tmp_path):
    comments = [record(CVE, "kept", 12), record(CVE, "used", 30)]
    out = ok(capsys, tmp_path, "pick", {**READER, "ledger": 9, "comments": comments})
    assert out["verdict"] == "reuse" and out["resume"] == {"30": CVE} and out["assigned"] == {}


def test_only_the_holder_can_free_an_id_again(capsys, tmp_path):
    base = [record(CVE, "kept", 12, 1), record(CVE, "used", 20, 2)]
    late = {**READER, "ledger": 9, "states": {CVE: "allocated"}}
    # A repeated post of the first record, listed out of order: the ids put it last, and it frees nothing.
    out = ok(capsys, tmp_path, "pick", {**late, "comments": [record(CVE, "kept", 12, 3), *base]})
    assert out["verdict"] == "reserve" and out["ignored"]
    out = ok(capsys, tmp_path, "pick", {**late, "comments": [*base, record(CVE, "kept", 20, 3)]})
    assert out["assigned"] == {"30": CVE}


@pytest.mark.parametrize(
    "body",
    [
        "Quoted:\n" + record(CVE, "kept", 12)["body"],
        f"<!-- rejection v1 -->\ntitle: unused-cve-v1\ncve: {CVE}\nstatus: kept\n",
        f"<!-- unused-cve-v1 -->\ncve: {CVE}\nstatus: kept\ntracker: whoever\n",
        "<!-- unused-cve-v1 -->\ncve: CVE-1\nstatus: kept\n",
    ],
)
def test_text_that_is_not_a_record_offers_nothing(capsys, tmp_path, body):
    data = {**READER, "ledger": 9, "comments": [{"body": body, "url": "u"}], "states": {CVE: "allocated"}}
    out = ok(capsys, tmp_path, "pick", data)
    assert out["verdict"] == "reserve" and out["ignored"]


def test_a_backend_tracker_reads_every_comment_and_keeps_its_ids(capsys, tmp_path):
    base = {"caller": "security-cve-allocate", "platform": "jira", "issues": ["SEC-30"], "ledger": "SEC-9"}
    assert ok(capsys, tmp_path, "pick", base)["command"].endswith("issue-comments SEC-9")
    kept = ok(
        capsys, tmp_path, "keep-plan", {**KEEP, "platform": "jira", "number": "SEC-12", "ledger": "SEC-9"}
    )
    page = {"comments": [{"body": kept["files"][1]["text"]}]}
    out = ok(capsys, tmp_path, "pick", {**base, "comments": page, "states": {CVE: "allocated"}})
    assert out["assigned"] == {"SEC-30": CVE} and out["given_up_by"] == {CVE: "SEC-12"}


# --- claim -------------------------------------------------------------------

CLAIM: dict[str, Any] = {
    "tracker": TRACKER,
    "caller": "security-cve-allocate",
    "cve_id": CVE,
    "issue": 30,
    "ledger": 9,
    "state": "allocated",
    "workspace": WS,
    "date": "2026-12-30",
    "comments": [record(CVE, "kept", 12)],
}


def test_a_claim_takes_the_id_off_the_ledger(capsys, tmp_path):
    out = ok(capsys, tmp_path, "claim", CLAIM)
    assert out["files"][0]["text"] == record(CVE, "used", 30)["body"]
    assert out["commands"][0].endswith(f"issue-comment 9 {WS}/unused-cve-30-used.md")
    after = [*CLAIM["comments"], {"body": out["files"][0]["text"]}]
    assert ok(capsys, tmp_path, "check-claim", {**CLAIM, "comments": after})["won"] is True
    assert run(capsys, tmp_path, "claim", {**CLAIM, "issue": 31, "comments": after})[0] == 2


def test_two_claims_on_one_id_have_one_winner(capsys, tmp_path):
    comments = [*CLAIM["comments"], record(CVE, "used", 30), record(CVE, "used", 31)]
    assert ok(capsys, tmp_path, "check-claim", {**CLAIM, "comments": comments})["won"] is True
    lost = ok(capsys, tmp_path, "check-claim", {**CLAIM, "issue": 31, "comments": comments})
    assert lost["won"] is False and lost["holder"] == "30"


def test_a_claim_that_is_not_on_the_ledger_yet_is_not_won(capsys, tmp_path):
    out = ok(capsys, tmp_path, "check-claim", CLAIM)
    assert out["won"] is False and out["holder"] is None


@pytest.mark.parametrize("change", [{"state": "review-ready"}, {"state": None}, {"unused_ids": "retract"}])
def test_claim_refuses(capsys, tmp_path, change):
    assert run(capsys, tmp_path, "claim", {**CLAIM, **change})[0] == 2


# --- issue-invalidate --------------------------------------------------------


def stops(capsys, tmp_path, **data: Any) -> dict[str, Any]:
    body = f"### CVE tool link\n\n{URL.replace('<CVE-ID>', CVE)}\n"
    base = {"state": "OPEN", "labels": ["cve allocated"], "body": body, "cve_state": "allocated"}
    return ok(capsys, tmp_path, "hard-stops", {**base, **data}, "issue-invalidate")


def test_the_hard_stop_offers_to_keep_the_id(capsys, tmp_path):
    out = stops(capsys, tmp_path, shared=False, ledger=9)
    assert out["verdict"] == "keep" and out["cve_id"] == CVE
    assert stops(capsys, tmp_path, ledger=9)["verdict"] == "ask"
    assert stops(capsys, tmp_path, shared=True, ledger=9)["verdict"] == "stop"
    out = stops(capsys, tmp_path, shared=False, ledger=9, unused_ids="retract")
    assert out["verdict"] == "stop" and "Retract the CVE record" in out["message"]


def test_a_tracker_that_gave_its_id_up_closes_like_any_other(capsys, tmp_path):
    body = "### CVE tool link\n\n_No response_\n"
    assert stops(capsys, tmp_path, labels=[], body=body, cve_state=None)["verdict"] == "proceed"


INVALID: dict[str, Any] = {
    "number": 12,
    "labels": ["cve allocated", "airflow"],
    "scope_labels": ["airflow"],
    "keep_cve": {**FREE, "date": "2026-12-30"},
}


def test_invalidate_gives_the_id_up_before_it_closes(capsys, tmp_path):
    data: dict[str, Any] = {**INVALID, "tracker": TRACKER, "scratch": "/s", "workspace": WS}
    out = ok(capsys, tmp_path, "apply-plan", data, "issue-invalidate")
    assert out["steps"][0]["step"] == "6-cve" and len(out["steps"][0]["commands"]) == 3
    assert out["steps"][1]["step"] == "6a"
    shared = {**data, "keep_cve": {**data["keep_cve"], "shared": True}}
    assert run(capsys, tmp_path, "apply-plan", shared, "issue-invalidate")[0] == 2


def test_the_invalidate_batch_carries_the_kept_id(capsys, tmp_path):
    second = {"number": 13, "labels": ["airflow"], "scope_labels": ["airflow"]}
    data = {"tracker": TRACKER, "scratch": "/s", "workspace": WS, "approval": "batch"}
    out = ok(capsys, tmp_path, "batch-plan", {**data, "trackers": [INVALID, second]}, "issue-invalidate")
    ops = [(op["op"], op["params"][0]) for op in out["writes"]["manifest"]["ops"]]
    assert ops[:4] == [
        ("body-field-set", "12"),
        ("issue-remove-label", "12"),
        ("issue-comment", "9"),
        ("issue-comment", "12"),
    ]
    assert out["trackers"][0]["kept_cve"]["cve_id"] == CVE and "kept_cve" not in out["trackers"][1]


# --- issue-deduplicate -------------------------------------------------------

MERGE: dict[str, Any] = {
    "tracker": TRACKER,
    "keep": {"number": 42},
    "drop": {"number": 67, "labels": ["cve allocated"]},
    "cve_id": OTHER,
    "retract_cve": CVE,
    "unused_action": "keep",
    "keep_cve": {"state": "allocated", "shared": False, "ledger": 9, "date": "2026-12-30"},
    "workspace": WS,
    "scratch": "/s",
    "items": [5, 7],
}


def dedupe(capsys, tmp_path, command: str, **change: Any) -> dict[str, Any]:
    return ok(capsys, tmp_path, command, {**MERGE, **change}, "issue-deduplicate")


def test_classify_says_what_happens_to_the_dropped_id(capsys, tmp_path):
    def side(number: int, cve: str, **extra: Any) -> dict[str, Any]:
        link = URL.replace("<CVE-ID>", cve)
        return {"number": number, "state": "OPEN", "labels": ["airflow"], "cve_link": link, **extra}

    keep = side(42, OTHER, cve_state="review-ready")
    for shared, action in ((False, "keep"), (None, "ask"), (True, "retract")):
        drop = side(67, CVE, cve_state="allocated", cve_shared=shared)
        data = {"tracker": TRACKER, "scope_labels": ["airflow"], "keep": keep, "drop": drop, "ledger": 9}
        out = ok(capsys, tmp_path, "classify", data, "issue-deduplicate")
        assert out["retract"] == CVE and out["unused"]["action"] == action


def test_dedupe_proposes_and_applies_the_kept_id(capsys, tmp_path):
    item = dedupe(capsys, tmp_path, "proposal")["items"][-1]
    assert item["key"] == "keep" and "ledger issue" in item["text"]
    step = dedupe(capsys, tmp_path, "apply-plan")["steps"][-1]
    assert step["item"] == 7 and len(step["commands"]) == 3 and "gate" not in step
    assert "Kept for the next issue" in dedupe(capsys, tmp_path, "render-recap", applied=[7])["text"]


@pytest.mark.parametrize("change", [{"unused_action": "ask"}, {"keep_cve": None}, {"cve_id": CVE}])
def test_dedupe_refuses_an_unsettled_or_wrong_id(capsys, tmp_path, change):
    assert run(capsys, tmp_path, "apply-plan", {**MERGE, **change}, "issue-deduplicate")[0] == 2


def test_the_dedupe_batch_keeps_the_id_before_the_close(capsys, tmp_path):
    data = {"tracker": TRACKER, "approval": "batch", "workspace": WS, "merges": [MERGE]}
    out = ok(capsys, tmp_path, "batch-plan", data, "issue-deduplicate")
    ops = [op["op"] for op in out["manifest"]["ops"]]
    assert ops == ["body-field-set", "issue-remove-label", "issue-comment", "issue-close"]
    assert [f["path"] for f in out["kept_files"]] == out["files"] and out["after"] == []
    retract = {**MERGE, "unused_action": "retract"}
    out = ok(capsys, tmp_path, "batch-plan", {**data, "merges": [retract]}, "issue-deduplicate")
    assert out["after"] == [{"item": 7, "keep": "42", "drop": "67"}]
    assert run(capsys, tmp_path, "batch-plan", {**data, "tracker": None}, "issue-deduplicate")[0] == 2


# --- cve-allocate ------------------------------------------------------------


def test_the_rollup_says_the_id_was_reused(capsys, tmp_path):
    data = {"tracker": TRACKER, "issue": 30, "date": "2026-12-30", "cve_id": CVE, "record_url_template": URL}
    out = ok(capsys, tmp_path, "render-rollup", {**data, "allocated_by": "reuse"}, "cve-allocate")
    assert "old title and text until this CVE JSON is pushed" in out["text"]
