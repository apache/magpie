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
"""The security import and triage tracker scans, and `repo-file-text`."""

import base64
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, ops, tracker_backends

POLICY = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"
tracker = "acme/tracker"

[values]
labels = ["needs triage", "rejections-ledger"]

[callers]
"security-issue-triage" = ["issue-triage-replies"]
"security-issue-import" = ["issue-body-contains", "issue-comments-contain", "repo-file-text"]
"""

SCANS = ("issue-triage-replies", "issue-body-contains", "issue-comments-contain")
IDS = "GHSA-wxyz-wxyz-wxyz,19d2f402867e957e"


@pytest.fixture()
def policy_path(tmp_path: Path) -> Path:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    path = tmp_path / "config.toml"
    path.write_text(POLICY.format(workspace=workspace))
    return path


@pytest.fixture()
def policy(policy_path: Path) -> config.Config:
    return config.load(policy_path)


def _argv(policy: config.Config, name: str, *values: str) -> list[str]:
    op = ops.resolve(name)
    params, _ = cli._validate_params(op, list(values), policy)
    built = cli.build_argv(op, params, policy)
    assert isinstance(built, list)
    return built


def _jq_program(argv: list[str]) -> str:
    return argv[argv.index("--jq") + 1]


# --- shape ---------------------------------------------------------------------


@pytest.mark.parametrize("name", [*SCANS, "repo-file-text"])
def test_the_new_operations_are_reads(name: str) -> None:
    assert not ops.OPS[name].writes


def test_triage_replies_reads_the_policy_tracker_on_every_page(policy: config.Config) -> None:
    argv = _argv(policy, "issue-triage-replies", "needs triage")
    assert argv[:4] == ["gh", "api", "graphql", "--paginate"]
    assert "--slurp" not in argv  # `--jq` runs per page
    assert "owner=acme" in argv and "repo=tracker" in argv and "label=needs triage" in argv
    assert argv[argv.index("label=needs triage") - 1] == "-f"
    assert "acme/product" not in " ".join(argv) and "product" not in argv


def test_triage_replies_takes_only_a_policy_label(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main_read(
        [
            "--config",
            str(policy_path),
            "--caller",
            "security-issue-triage",
            "--dry-run",
            "issue-triage-replies",
            "not configured",
        ]
    )
    assert code == cli.EXIT_UNLISTED
    assert '"key": "labels"' in capsys.readouterr().err


def test_the_triage_document_has_one_page_info_and_is_not_an_upstream_query() -> None:
    text = (ops.QUERIES_DIR / "tracker-triage-replies.graphql").read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert code.count("pageInfo") == 1
    assert "$endCursor" in code
    assert "tracker-triage-replies" not in ops.GRAPHQL_QUERIES
    assert "gql-tracker-triage-replies" not in ops.OPS


def test_body_contains_reads_every_state_of_the_tracker(policy: config.Config) -> None:
    argv = _argv(policy, "issue-body-contains", IDS)
    assert argv[:5] == ["gh", "issue", "list", "--repo", "acme/tracker"]
    assert argv[argv.index("--state") + 1] == "all"
    assert argv[argv.index("--limit") + 1] == "1000"


def test_comments_contain_reads_one_tracker_issue(policy: config.Config) -> None:
    argv = _argv(policy, "issue-comments-contain", "12", IDS)
    assert argv[:5] == ["gh", "api", "repos/acme/tracker/issues/12/comments", "--paginate", "--jq"]


def test_repo_file_text_reads_the_upstream_with_get(policy: config.Config) -> None:
    argv = _argv(policy, "repo-file-text", "docs/security.rst", "main")
    assert argv[:5] == ["gh", "api", "repos/acme/product/contents/docs/security.rst", "-X", "GET"]
    assert "ref=main" in argv


@pytest.mark.parametrize("name", SCANS)
def test_the_scans_are_refused_on_a_non_github_tracker(name: str) -> None:
    assert name in tracker_backends.NOT_ON_BACKEND


# --- the identifiers -----------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "19d2f402867e957e",  # a Gmail thread id
        "GHSA-wxyz-wxyz-wxyz",  # a GHSA id without a digit
        "GHSA-2c8m-3x4v-5q6r",
        "CVE-2026-12345",
        "kq3m9c7x1p0z5v2b8n4l6j0h3g7f1d9s",  # an archive thread hash
        "CAF+abc123=x.y@mail.example.com",  # a Message-ID, brackets dropped
        IDS,
    ],
)
def test_ids_accepts_literal_identifiers(value: str) -> None:
    assert ops.literal_ids(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "deserialization",  # a plain word: no digit
        "abc123",  # too short
        "19d2f402867e957e,",  # an empty entry
        '19d2f402867e957e"',
        "19d2f402867e957e\\",
        "19d2f402 867e957e",
        "19d2f402867e957e\n",
        "-19d2f402867e957e",
        "19d2f402867e957e) or (true",
        "a" * 199 + "1" + "a",  # 201 characters
        ",".join(f"thread{n:04d}" for n in range(51)),
    ],
)
def test_ids_refuses_anything_else(value: str) -> None:
    with pytest.raises(ops.ParamError):
        ops.literal_ids(value)


def test_ids_drops_repeats_in_order() -> None:
    assert ops.literal_ids("19d2f402867e957e,CVE-2026-1234,19d2f402867e957e") == (
        "19d2f402867e957e,CVE-2026-1234"
    )


def test_the_ids_reach_the_filter_as_one_json_array(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "issue-body-contains", IDS))
    assert json.dumps(IDS.split(",")) in program


# --- the filters, run through a real jq ----------------------------------------

JQ = shutil.which("jq")
needs_jq = pytest.mark.skipif(JQ is None, reason="jq is not installed")


def _jq(program: str, document: object) -> list[Any]:
    assert JQ is not None
    result = subprocess.run(
        [JQ, "-c", program], input=json.dumps(document), capture_output=True, text=True, check=True
    )
    return [json.loads(line) for line in result.stdout.splitlines() if line]


def _comment(login: str | None, at: str, body: str) -> dict[str, object]:
    return {
        "author": {"login": login} if login else None,
        "authorAssociation": "MEMBER" if login else "NONE",
        "createdAt": at,
        "url": f"https://example.invalid/{at}",
        "body": body,
    }


PROPOSAL = "**Triage proposal**\n\nSummary.\n\n**Proposed disposition: VALID.**\n"


def _page(*issues: dict[str, object]) -> dict[str, object]:
    return {"data": {"repository": {"issues": {"pageInfo": {"hasNextPage": False}, "nodes": list(issues)}}}}


def _issue(number: int, *comments: dict[str, object], total: int | None = None) -> dict[str, object]:
    return {
        "number": number,
        "title": f"t{number}",
        "url": f"u{number}",
        "updatedAt": "2026-12-01T00:00:00Z",
        "comments": {"totalCount": len(comments) if total is None else total, "nodes": list(comments)},
    }


@needs_jq
def test_triage_replies_returns_the_latest_proposal_and_what_follows(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "issue-triage-replies", "needs triage"))
    page = _page(
        _issue(
            1,
            _comment("alice", "1", PROPOSAL.replace("VALID", "INVALID")),
            _comment("bob", "2", "  \n" + PROPOSAL),
            _comment("carol", "3", "Agree."),
            _comment(None, "4", "Reply from a deleted account."),
        ),
        _issue(2, _comment("alice", "1", "Not a proposal."), total=140),
    )
    first, second = _jq(program, page)
    assert first["proposal"]["author"] == "bob"
    assert first["proposal"]["created_at"] == "2"
    assert [r["author"] for r in first["replies"]] == ["carol", None]
    assert second == {
        "number": 2,
        "title": "t2",
        "url": "u2",
        "updated_at": "2026-12-01T00:00:00Z",
        "comments_total": 140,
        "comments_read": 1,
        "proposal": None,
        "replies": [],
    }


@needs_jq
@pytest.mark.parametrize(
    ("body", "is_proposal"),
    [
        (PROPOSAL, True),
        ("\r\n**Triage proposal**\r\n\r\n  **Proposed disposition: INFO-ONLY.**", True),
        ("**Triage proposal** of mine\n**Proposed disposition: VALID.**", False),  # header not alone
        ("Quoting:\n**Triage proposal**\n**Proposed disposition: VALID.**", False),  # header not first
        ("**Triage proposal**\n\nNo disposition line.", False),
        ("**Triage proposal**\nsee **Proposed disposition: VALID.**", False),  # not at a line start
    ],
)
def test_the_proposal_markers_match_the_triage_template(
    policy: config.Config, body: str, is_proposal: bool
) -> None:
    program = _jq_program(_argv(policy, "issue-triage-replies", "needs triage"))
    (result,) = _jq(program, _page(_issue(1, _comment("alice", "1", body))))
    assert (result["proposal"] is not None) is is_proposal


@needs_jq
def test_body_contains_names_the_ids_each_issue_holds(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "issue-body-contains", IDS))
    issues = [
        {"number": 1, "title": "a", "state": "OPEN", "url": "u1", "body": "thread `19d2f402867e957e`"},
        {
            "number": 2,
            "title": "b",
            "state": "CLOSED",
            "url": "u2",
            "body": "GHSA-wxyz-wxyz-wxyz, 19d2f402867e957e",
        },
        {"number": 3, "title": "c", "state": "OPEN", "url": "u3", "body": "nothing here"},
        {"number": 4, "title": "d", "state": "OPEN", "url": "u4", "body": None},
    ]
    (result,) = _jq(program, issues)
    assert result["scanned"] == 4 and result["complete"] is True
    assert result["matches"] == [
        {"number": 1, "title": "a", "state": "OPEN", "url": "u1", "matched": ["19d2f402867e957e"]},
        {
            "number": 2,
            "title": "b",
            "state": "CLOSED",
            "url": "u2",
            "matched": ["GHSA-wxyz-wxyz-wxyz", "19d2f402867e957e"],
        },
    ]
    assert "body" not in json.dumps(result["matches"])


@needs_jq
def test_body_contains_says_a_full_page_is_incomplete(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "issue-body-contains", IDS))
    issues = [{"number": n, "title": "", "state": "OPEN", "url": "", "body": ""} for n in range(1000)]
    (result,) = _jq(program, issues)
    assert result["complete"] is False


@needs_jq
def test_comments_contain_returns_the_matching_comments(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "issue-comments-contain", "12", IDS))
    page = [
        {
            "id": 1,
            "html_url": "c1",
            "user": {"login": "alice"},
            "created_at": "1",
            "body": "thread: 19d2f402867e957e",
        },
        {"id": 2, "html_url": "c2", "user": {"login": "bob"}, "created_at": "2", "body": "unrelated"},
        {"id": 3, "html_url": "c3", "user": None, "created_at": "3", "body": "GHSA-wxyz-wxyz-wxyz"},
    ]
    found = _jq(program, page)
    assert [(c["id"], c["author"], c["matched"]) for c in found] == [
        (1, "alice", ["19d2f402867e957e"]),
        (3, None, ["GHSA-wxyz-wxyz-wxyz"]),
    ]


@needs_jq
def test_repo_file_text_decodes_a_wrapped_file_and_refuses_a_directory(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "repo-file-text", "README.md", "main"))
    text = "line one\n" * 20 + "café\n"
    wrapped = base64.encodebytes(text.encode()).decode()  # newline every 76 characters
    assert "\n" in wrapped.rstrip("\n")
    (decoded,) = _jq(program, {"type": "file", "encoding": "base64", "content": wrapped})
    assert decoded == text
    assert JQ is not None
    refused = subprocess.run([JQ, program], input="[]", capture_output=True, text=True)
    assert refused.returncode != 0 and "repo-file-text" in refused.stderr


@needs_jq
def test_repo_file_prints_a_file_and_refuses_a_directory_by_name(policy: config.Config) -> None:
    program = _jq_program(_argv(policy, "repo-file", "content/security/json", "main"))
    wrapped = base64.encodebytes(b'{"a": 1}\n').decode()
    (content,) = _jq(program, {"type": "file", "encoding": "base64", "content": wrapped})
    assert content == wrapped  # still base64, exactly as the contents API returns it
    assert JQ is not None
    for answer in (
        '[{"type": "file", "name": "a.json"}]',  # a directory
        '{"type": "file", "encoding": "none", "content": ""}',  # too large for the contents API
        '{"type": "submodule", "name": "lib"}',
    ):
        refused = subprocess.run([JQ, program], input=answer, capture_output=True, text=True)
        assert refused.returncode != 0, answer
        assert "repo-file: not a file" in refused.stderr and "repo-tree" in refused.stderr
        assert "Cannot index" not in refused.stderr
        assert refused.stdout == ""


# --- docs ------------------------------------------------------------------------


@pytest.mark.repo_docs
def test_the_markers_are_the_ones_the_triage_skill_documents() -> None:
    gather = Path(__file__).resolve().parents[3] / "plugins/magpie-security/skills/issue-triage/gather.md"
    text = gather.read_text(encoding="utf-8")
    assert "`**Triage proposal**`" in text and "`**Proposed disposition: `" in text
    assert re.search(r"issue-triage-replies", text)
