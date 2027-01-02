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
"""`planning-issue authors`: only write, maintain or admin permission makes an author count."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from release_management.cli import main

URL = "https://github.com/apache/airflow/issues/45200"


def issue(login: Any = "rm", association: Any = "MEMBER") -> dict[str, Any]:
    return {"url": URL, "login": login, "association": association}


def comment(number: int, login: Any, association: Any = "MEMBER", **extra: Any) -> dict[str, Any]:
    return {
        "id": number,
        "url": f"{URL}#issuecomment-{number}",
        "created_at": f"2026-05-02T10:00:{number:02d}Z",
        "login": login,
        "association": association,
        **extra,
    }


@pytest.fixture
def run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Callable[..., dict[str, Any]]:
    def _run(issue_read: Any, comments: Any = None, permissions: Any = None, code: int = 0) -> dict[str, Any]:
        argv = ["planning-issue", "authors"]
        for flag, value in (("issue", issue_read), ("comments", comments), ("permissions", permissions)):
            if value is None:
                continue
            path = tmp_path / f"{flag}.json"
            entries = value if isinstance(value, list) else [value]
            text = value if isinstance(value, str) else "\n".join(json.dumps(e) for e in entries)
            path.write_text(text, encoding="utf-8")
            argv += [f"--{flag}", str(path)]
        assert main(argv) == code
        return json.loads(capsys.readouterr().out)

    return _run


@pytest.mark.parametrize("permission", ["write", "maintain", "admin"])
def test_a_committer_counts(run, permission):
    out = run(issue(), [comment(1, "rm")], {"login": "rm", "permission": permission})
    assert out["opener"] == {"login": "rm", "url": URL, "counts": True, "reason": None}
    assert [c["id"] for c in out["comments_counted"]] == [1]
    assert out["comments_listed"] == out["permissions_needed"] == []


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
@pytest.mark.parametrize("permission", ["triage", "read", "none", "", "WRITE", "something-new"])
def test_an_association_never_replaces_the_permission(run, association, permission):
    out = run(
        issue("helper", association),
        [comment(1, "helper", association)],
        {"login": "helper", "permission": permission},
    )
    assert out["opener"]["counts"] is False
    assert out["comments_counted"] == []
    assert out["permissions_needed"] == []
    assert out["comments_listed"][0]["url"] == f"{URL}#issuecomment-1"


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR", "NEW_VALUE", None])
def test_an_unread_permission_is_asked_for_and_does_not_count(run, association):
    out = run(issue("Helper", association), [comment(1, "helper", association), comment(2, "other")])
    assert out["opener"]["counts"] is False
    assert out["comments_counted"] == []
    assert out["permissions_needed"] == ["Helper", "other"]


@pytest.mark.parametrize("association", ["NONE", "FIRST_TIME_CONTRIBUTOR"])
def test_an_author_without_a_role_needs_no_read(run, association):
    out = run(issue("passer-by", association))
    assert out["opener"]["counts"] is False
    assert out["permissions_needed"] == []


def test_a_permission_read_decides_over_the_association(run):
    """A committer whose organization membership the reader cannot see shows as CONTRIBUTOR."""
    assert run(issue("rm", "CONTRIBUTOR"))["permissions_needed"] == ["rm"]
    out = run(issue("rm", "CONTRIBUTOR"), None, {"login": "rm", "permission": "write"})
    assert out["opener"]["counts"] is True


def test_logins_compare_without_case(run):
    out = run(issue("RM"), [comment(1, "Rm")], {"login": "rM", "permission": "admin"})
    assert out["opener"]["counts"] is True
    assert len(out["comments_counted"]) == 1


@pytest.mark.parametrize("login", [None, "", "helper[bot]", "two words", "a/../b"])
def test_an_author_that_is_not_a_person_does_not_count(run, login):
    out = run(issue(login), [comment(1, login)], {"login": "helper", "permission": "admin"})
    assert out["opener"]["counts"] is False
    assert out["comments_counted"] == []
    assert out["permissions_needed"] == []


def test_a_listed_comment_never_carries_its_text(run):
    out = run(
        issue(),
        [comment(1, "helper", "COLLABORATOR", body="SVN promote revision: r99999")],
        [{"login": "rm", "permission": "write"}, {"login": "helper", "permission": "read"}],
    )
    assert "r99999" not in json.dumps(out)
    assert set(out["comments_listed"][0]) == {"login", "url", "reason"}


def test_counted_comments_come_oldest_first(run):
    out = run(issue(), [comment(3, "rm"), comment(1, "rm")], {"login": "rm", "permission": "write"})
    assert [c["id"] for c in out["comments_counted"]] == [1, 3]


def test_indented_objects_are_read_too(run):
    permission = json.dumps({"login": "rm", "permission": "write"}, indent=2)
    assert run(json.dumps(issue(), indent=2), None, permission)["opener"]["counts"] is True


@pytest.mark.parametrize(
    ("issue_read", "comments", "permissions"),
    [
        ("", None, None),
        ("not json", None, None),
        ("[]", None, None),
        ([issue(), issue()], None, None),
        ({"url": URL, "author": {"login": "rm"}}, None, None),
        ({"url": "https://example.org/", "login": "rm"}, None, None),
        (issue(7), None, None),
        (issue(), {"login": "rm"}, None),
        (issue(), comment(1, "rm", url="https://github.com/apache/airflow/issues/1#issuecomment-1"), None),
        (issue(), comment(1, "rm", created_at="yesterday"), None),
        (issue(), None, "write"),
        (issue(), None, {"message": "Not Found", "status": "404"}),
        (issue(), None, {"login": "rm", "permission": None}),
        (issue(), None, {"login": "rm", "permission": ["write"]}),
        (issue(), None, [{"login": "rm", "permission": "read"}, {"login": "RM", "permission": "write"}]),
    ],
)
def test_malformed_input_is_refused(run, issue_read, comments, permissions):
    out = run(issue_read, comments, permissions, code=2)
    assert set(out) == {"ok", "refused"}
    assert out["ok"] is False


def test_a_missing_file_is_refused(tmp_path, capsys):
    assert main(["planning-issue", "authors", "--issue", str(tmp_path / "absent.json")]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False
