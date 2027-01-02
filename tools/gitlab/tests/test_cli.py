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

import json
from datetime import UTC, datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from magpie_gitlab.cli import main

from .conftest import build_mock_response


def test_cli_issue_get(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"id": 1, "title": "CLI Test"})
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "get", "group/project", "1"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res["title"] == "CLI Test"


def test_cli_repo_get(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"id": 99, "name": "repo-test"})
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "repo", "get", "group/repo-test"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res["id"] == 99
    assert res["name"] == "repo-test"


def test_cli_mr_list_filters(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"iid": 8}, {"iid": 3}])
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "list",
            "group/project",
            "--state=merged",
            "--limit=1",
            "--author=alice",
            "--labels=bug,needs review",
            "--reviewer=bob",
            "--created-before=2026-02-01T12:00:00Z",
            "--updated-before=2026-03-01T12:00:00Z",
        ],
    )

    assert main() == 0
    assert json.loads(capsys.readouterr().out) == [{"iid": 8}]
    query = parse_qs(urlsplit(mock_urlopen.call_args.args[0].full_url).query)
    assert query["state"] == ["merged"]
    assert query["author_username"] == ["alice"]
    assert query["labels"] == ["bug,needs review"]
    assert query["reviewer_username"] == ["bob"]
    assert query["created_before"] == ["2026-02-01T12:00:00Z"]
    assert query["updated_before"] == ["2026-03-01T12:00:00Z"]


def test_cli_mr_list_relative_cutoffs(mock_urlopen, mock_env, monkeypatch):
    mock_urlopen.return_value = build_mock_response([])
    monkeypatch.setattr(
        "sys.argv", ["magpie-gitlab", "mr", "list", "group/project", "--age-days", "14", "--stale-days", "0"]
    )
    with patch("magpie_gitlab.cli.datetime") as clock:
        clock.now.return_value = datetime(2026, 3, 1, 12, tzinfo=UTC)
        result = main()

    assert result == 0
    query = parse_qs(urlsplit(mock_urlopen.call_args.args[0].full_url).query)
    assert query["created_before"] == ["2026-02-15T12:00:00+00:00"]
    assert query["updated_before"] == ["2026-03-01T12:00:00+00:00"]


@pytest.mark.parametrize(
    "filters",
    [
        ["--age-days=-1"],
        ["--stale-days=0.5"],
        ["--age-days=999999999"],
        ["--age-days=2", "--created-before=2026-02-01T12:00:00Z"],
        ["--stale-days=2", "--updated-before=2026-03-01T12:00:00Z"],
    ],
)
def test_cli_mr_list_rejects_invalid_cutoffs(mock_urlopen, monkeypatch, filters):
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "list", "group/project", *filters])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    mock_urlopen.assert_not_called()


def test_cli_mr_diff(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"diff": "@@ -1 +1 @@", "new_path": "a.py"}])
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "diff", "group/project", "5"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) == 1
    assert res[0]["new_path"] == "a.py"


def test_cli_mr_commits(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"id": "c1", "message": "feat: init"}])
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "commits", "group/project", "5"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) == 1
    assert res[0]["id"] == "c1"


def test_cli_mr_pipelines(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"id": 101, "status": "success"}])
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "pipelines", "group/project", "5"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) == 1
    assert res[0]["id"] == 101
    assert res[0]["status"] == "success"


def test_cli_mr_discussions(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"id": "d1", "notes": [{"body": "nit"}]}, {"id": "d2"}])
    monkeypatch.setattr(
        "sys.argv", ["magpie-gitlab", "mr", "discussions", "group/project", "5", "--limit", "1"]
    )

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) == 1
    assert res[0]["id"] == "d1"


def test_cli_pipeline_status(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"id": 55, "status": "running"})
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "pipeline", "status", "group/project", "55"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res["id"] == 55
    assert res["status"] == "running"


def test_cli_issue_list_limit(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response([{"id": 1}, {"id": 2}])
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "list", "group/project", "--limit", "2"])

    assert main() == 0

    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) == 2


@pytest.mark.parametrize("limit", ["0", "-5", "abc"])
def test_cli_limit_below_one_fails(monkeypatch, limit):
    """A negative --limit would silently slice items off the end; reject it."""
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "list", "group/project", "--limit", limit])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0


def test_cli_issue_get_invalid_id_type_fails(monkeypatch):
    """Passing a non-integer for an ID positional must fail argument parsing."""
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "get", "group/project", "notanint"])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0


def test_cli_mr_diff_invalid_id_type_fails(monkeypatch):
    """Path traversal attempt via ID string must fail argument parsing."""
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "mr", "diff", "group/project", "../../admin"])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0


def test_cli_state_invalid_choice_fails(monkeypatch):
    """Unsupported state choice must fail argument parsing."""
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "issue", "list", "group/project", "--state", "invalid_state"],
    )
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0


def test_cli_no_args_fails(monkeypatch):
    monkeypatch.setattr("sys.argv", ["magpie-gitlab"])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0


def test_cli_mr_review_requires_yes(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    body_file = tmp_path / "review.md"
    body_file.write_text("Looks good", encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "review",
            "group/project",
            "4",
            "--verdict",
            "comment",
            "--body-file",
            str(body_file),
        ],
    )
    assert main() == 1
    assert "without explicit confirmation" in capsys.readouterr().err
    mock_urlopen.assert_not_called()


def test_cli_mr_review_with_yes(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    body_file = tmp_path / "review.md"
    body_file.write_text("LGTM", encoding="utf-8")
    mock_urlopen.side_effect = [
        build_mock_response({"id": 1}),
        build_mock_response({"approved": True}),
    ]
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "review",
            "group/project",
            "4",
            "--verdict",
            "approve",
            "--body-file",
            str(body_file),
            "--expected-sha",
            "abc123",
            "--yes",
        ],
    )
    assert main() == 0
    res = json.loads(capsys.readouterr().out)
    assert res["verdict"] == "approve"
    assert res["approval"]["approved"] is True


def test_cli_mr_review_missing_and_empty_body_file(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    missing = tmp_path / "missing.md"
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "review",
            "group/project",
            "4",
            "--verdict",
            "comment",
            "--body-file",
            str(missing),
            "--yes",
        ],
    )
    assert main() == 1
    assert "not found" in capsys.readouterr().err

    empty = tmp_path / "empty.md"
    empty.write_text("  \n", encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "review",
            "group/project",
            "4",
            "--verdict",
            "comment",
            "--body-file",
            str(empty),
            "--yes",
        ],
    )
    assert main() == 1
    assert "must not be empty" in capsys.readouterr().err
    mock_urlopen.assert_not_called()


def test_cli_mr_land_requires_expected_sha(mock_urlopen, mock_env, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv", ["magpie-gitlab", "mr", "land", "group/project", "7", "--strategy", "squash", "--yes"]
    )
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code != 0
    assert "--expected-sha" in capsys.readouterr().err
    mock_urlopen.assert_not_called()


def test_cli_mr_land_requires_yes_and_runs(mock_urlopen, mock_env, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "land",
            "group/project",
            "7",
            "--strategy",
            "squash",
            "--expected-sha",
            "abc",
        ],
    )
    assert main() == 1
    assert "without explicit confirmation" in capsys.readouterr().err
    mock_urlopen.assert_not_called()

    mock_urlopen.return_value = build_mock_response(
        {"state": "merged", "squash": True, "squash_commit_sha": "def"}
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "mr",
            "land",
            "group/project",
            "7",
            "--strategy",
            "squash",
            "--expected-sha",
            "abc",
            "--yes",
        ],
    )
    assert main() == 0
    res = json.loads(capsys.readouterr().out)
    assert res["strategy_used"] == "squash"
    assert res["landed_ref"] == "def"
    assert res["merge"]["state"] == "merged"


def test_cli_mr_reject_requires_yes_and_runs(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    reason_file = tmp_path / "reason.md"
    reason_file.write_text("Superseded by !10", encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "mr", "reject", "group/project", "9", "--reason-file", str(reason_file)],
    )
    assert main() == 1
    assert "without explicit confirmation" in capsys.readouterr().err
    mock_urlopen.assert_not_called()

    mock_urlopen.side_effect = [
        build_mock_response({"id": 5}),
        build_mock_response({"state": "closed"}),
    ]
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "mr", "reject", "group/project", "9", "--reason-file", str(reason_file), "--yes"],
    )
    assert main() == 0
    res = json.loads(capsys.readouterr().out)
    assert res["merge_request"]["state"] == "closed"


def test_cli_issue_create_requires_yes(mock_urlopen, mock_env, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "create", "group/project", "--title", "Bug"])
    assert main() == 1
    assert "without explicit confirmation" in capsys.readouterr().err
    mock_urlopen.assert_not_called()


def test_cli_issue_create_with_yes(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    body_file = tmp_path / "body.md"
    body_file.write_text("Issue body", encoding="utf-8")
    mock_urlopen.return_value = build_mock_response({"iid": 7, "title": "Bug"})
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "issue",
            "create",
            "group/project",
            "--title",
            "Bug",
            "--body-file",
            str(body_file),
            "--label",
            "bug",
            "--yes",
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["iid"] == 7


def test_cli_issue_close_with_yes(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"iid": 7, "state": "closed"})
    monkeypatch.setattr("sys.argv", ["magpie-gitlab", "issue", "close", "group/project", "7", "--yes"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["state"] == "closed"


def test_cli_issue_edit_with_yes(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"iid": 7, "title": "Updated"})
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "issue", "edit", "group/project", "7", "--title", "Updated", "--yes"],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["title"] == "Updated"


def test_cli_issue_label_with_yes(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response({"iid": 7, "labels": ["bug"]})
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "issue", "label", "group/project", "7", "--add-label", "bug", "--yes"],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["labels"] == ["bug"]


def test_cli_issue_comment_with_yes(mock_urlopen, mock_env, monkeypatch, capsys, tmp_path):
    body_file = tmp_path / "comment.md"
    body_file.write_text("Looks good", encoding="utf-8")
    mock_urlopen.return_value = build_mock_response({"id": 42, "body": "Looks good"})
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "issue",
            "comment",
            "group/project",
            "7",
            "--body-file",
            str(body_file),
            "--yes",
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["id"] == 42


def test_cli_activity_list_filed(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.return_value = build_mock_response(
        [
            {
                "iid": 4,
                "web_url": "https://gitlab.example.com/group/project/-/issues/4",
                "created_at": "2026-01-04T00:00:00Z",
                "closed_at": None,
                "labels": ["bug"],
            }
        ]
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "magpie-gitlab",
            "activity",
            "list-filed",
            "group/project",
            "alice",
            "--since",
            "2026-01-01T00:00:00Z",
            "--end",
            "2026-01-31T00:00:00Z",
        ],
    )
    assert main() == 0
    res = json.loads(capsys.readouterr().out)
    assert res[0]["id"] == "4"


def test_cli_activity_first_reply_null(mock_urlopen, mock_env, monkeypatch, capsys):
    mock_urlopen.side_effect = [
        build_mock_response({"iid": 4, "web_url": "https://gitlab.example.com/group/project/-/issues/4"}),
        build_mock_response([]),
    ]
    monkeypatch.setattr(
        "sys.argv",
        ["magpie-gitlab", "activity", "first-reply", "group/project", "4", "--maintainer", "maint"],
    )
    assert main() == 0
    assert capsys.readouterr().out.strip() == "null"
