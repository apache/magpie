# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""Tests for the `jira-bridge` write subcommands, run against a local mock Jira."""

import json
from pathlib import Path

import pytest

from tests._mock_jira import TOKEN, MockJira
from tests.conftest import BridgeRunner


def _body(tmp_path: Path, text: str = "x") -> str:
    path = tmp_path / "comment.txt"
    path.write_text(text)
    return str(path)


class TestComment:
    def test_post_comment(
        self, jira: MockJira, bridge: BridgeRunner, tmp_path: Path
    ) -> None:
        jira.on("POST /rest/api/2/issue/FOO-1/comment", 201, {"id": "12345"})
        result = bridge(
            "comment", "FOO-1", "--body-file", _body(tmp_path, "A test comment.")
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {
            "ok": True,
            "key": "FOO-1",
            "commentId": "12345",
        }
        req = jira.requests[-1]
        assert req["method"] == "POST"
        assert req["body"] == {"body": "A test comment."}

    def test_missing_body_file_flag(self, bridge: BridgeRunner) -> None:
        result = bridge("comment", "FOO-1")
        assert result.returncode == 2
        assert "--body-file" in result.stderr

    def test_nonexistent_body_file(self, bridge: BridgeRunner) -> None:
        result = bridge("comment", "FOO-1", "--body-file", "/no/such/file")
        assert result.returncode == 2
        assert "not found" in result.stderr

    def test_invalid_key(self, bridge: BridgeRunner, tmp_path: Path) -> None:
        result = bridge("comment", "bad-key", "--body-file", _body(tmp_path))
        assert result.returncode == 2
        assert "not a valid" in result.stderr


class TestTransition:
    TRANSITIONS = {
        "transitions": [
            {"id": "11", "name": "Start Progress"},
            {"id": "21", "name": "Resolve Issue"},
        ]
    }

    def test_transition_by_name(self, jira: MockJira, bridge: BridgeRunner) -> None:
        jira.on("GET /rest/api/2/issue/FOO-2/transitions", 200, self.TRANSITIONS)
        jira.on("POST /rest/api/2/issue/FOO-2/transitions", 204)
        result = bridge("transition", "FOO-2", "Resolve Issue")
        assert result.returncode == 0, result.stderr
        out = json.loads(result.stdout)
        assert out["transition"] == "Resolve Issue"
        assert out["transitionId"] == "21"
        assert jira.requests[-1]["body"] == {"transition": {"id": "21"}}

    def test_case_insensitive_match(
        self, jira: MockJira, bridge: BridgeRunner
    ) -> None:
        jira.on("GET /rest/api/2/issue/FOO-2/transitions", 200, self.TRANSITIONS)
        jira.on("POST /rest/api/2/issue/FOO-2/transitions", 204)
        result = bridge("transition", "FOO-2", "start progress")
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["transition"] == "Start Progress"

    def test_unknown_transition(self, jira: MockJira, bridge: BridgeRunner) -> None:
        jira.on("GET /rest/api/2/issue/FOO-2/transitions", 200, self.TRANSITIONS)
        result = bridge("transition", "FOO-2", "NoSuchTransition")
        assert result.returncode == 3
        assert "not found" in result.stderr
        assert "Start Progress" in result.stderr

    def test_missing_transition_name(self, bridge: BridgeRunner) -> None:
        result = bridge("transition", "FOO-2")
        assert result.returncode == 2
        assert "transition requires" in result.stderr


class TestLabel:
    @pytest.mark.parametrize(
        ("args", "added", "removed", "ops"),
        [
            (["--add", "new"], ["new"], [], [{"add": "new"}]),
            (["--remove", "drop"], [], ["drop"], [{"remove": "drop"}]),
            (
                ["--add", "c", "--remove", "a"],
                ["c"],
                ["a"],
                [{"add": "c"}, {"remove": "a"}],
            ),
        ],
    )
    def test_labels(
        self,
        jira: MockJira,
        bridge: BridgeRunner,
        args: list[str],
        added: list[str],
        removed: list[str],
        ops: list[dict[str, str]],
    ) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-3", 204)
        result = bridge("label", "FOO-3", *args)
        assert result.returncode == 0, result.stderr
        out = json.loads(result.stdout)
        assert (out["added"], out["removed"]) == (added, removed)
        req = jira.requests[-1]
        assert req["method"] == "PUT"
        assert req["body"] == {"update": {"labels": ops}}

    def test_no_flags(self, bridge: BridgeRunner) -> None:
        result = bridge("label", "FOO-3")
        assert result.returncode == 2
        assert "--add or --remove" in result.stderr


class TestAssign:
    def test_assign_user(self, jira: MockJira, bridge: BridgeRunner) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-4/assignee", 204)
        result = bridge("assign", "FOO-4", "jdoe")
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["assignee"] == "jdoe"
        assert jira.requests[-1]["body"] == {"name": "jdoe"}

    def test_missing_username(self, bridge: BridgeRunner) -> None:
        result = bridge("assign", "FOO-4")
        assert result.returncode == 2
        assert "username" in result.stderr


class TestField:
    @pytest.mark.parametrize(
        ("field", "flag", "raw", "value"),
        [
            ("customfield_10100", "--value", "high", "high"),
            ("priority", "--value-json", '{"name":"High"}', {"name": "High"}),
            (
                "fixVersions",
                "--value-json",
                '[{"name":"1.2.3"}]',
                [{"name": "1.2.3"}],
            ),
        ],
    )
    def test_set_field(
        self,
        jira: MockJira,
        bridge: BridgeRunner,
        field: str,
        flag: str,
        raw: str,
        value: object,
    ) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-5", 204)
        result = bridge("field", "FOO-5", field, flag, raw)
        assert result.returncode == 0, result.stderr
        out = json.loads(result.stdout)
        assert (out["field"], out["value"]) == (field, value)
        assert jira.requests[-1]["body"] == {"fields": {field: value}}

    def test_missing_field_name(self, bridge: BridgeRunner) -> None:
        result = bridge("field", "FOO-5")
        assert result.returncode == 2
        assert "field requires" in result.stderr

    def test_missing_value(self, bridge: BridgeRunner) -> None:
        result = bridge("field", "FOO-5", "customfield_10100")
        assert result.returncode == 2
        assert "--value" in result.stderr

    def test_invalid_json(self, jira: MockJira, bridge: BridgeRunner) -> None:
        result = bridge("field", "FOO-5", "priority", "--value-json", "{nope")
        assert result.returncode == 2
        assert "not valid JSON" in result.stderr
        assert jira.requests == []


class TestAttach:
    def test_attach_file(
        self, jira: MockJira, bridge: BridgeRunner, tmp_path: Path
    ) -> None:
        attachment = tmp_path / "report.txt"
        attachment.write_text("file content here")
        jira.on(
            "POST /rest/api/2/issue/FOO-6/attachments",
            200,
            [{"id": "99", "filename": "report.txt", "size": 17}],
        )
        result = bridge("attach", "FOO-6", str(attachment))
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["attachments"] == [
            {"id": "99", "filename": "report.txt"}
        ]
        req = jira.requests[-1]
        assert req["method"] == "POST"
        assert req["headers"]["X-Atlassian-Token"] == "no-check"
        assert req["headers"]["Authorization"] == f"Basic {TOKEN}"
        assert b"file content here" in req["body_raw"]
        assert b'filename="report.txt"' in req["body_raw"]

    def test_nonexistent_file(self, bridge: BridgeRunner) -> None:
        result = bridge("attach", "FOO-6", "/no/such/file.txt")
        assert result.returncode == 2
        assert "not found" in result.stderr

    def test_missing_file_arg(self, bridge: BridgeRunner) -> None:
        result = bridge("attach", "FOO-6")
        assert result.returncode == 2
        assert "file path" in result.stderr


class TestAuth:
    def test_write_without_token_is_refused(
        self, jira: MockJira, bridge: BridgeRunner, tmp_path: Path
    ) -> None:
        result = bridge("comment", "FOO-1", "--body-file", _body(tmp_path), token="")
        assert result.returncode == 2
        assert "JIRA_API_TOKEN" in result.stderr
        assert jira.requests == []

    @pytest.mark.parametrize("token_host", ["", "jira.example.org"])
    def test_token_for_another_host_is_withheld(
        self, jira: MockJira, bridge: BridgeRunner, token_host: str
    ) -> None:
        """The token goes only to its confirmed host: writes are refused, reads go out anonymously."""
        result = bridge("assign", "FOO-1", "jdoe", token_host=token_host)
        assert result.returncode == 2
        assert "writes need a Jira token confirmed for '127.0.0.1'" in result.stderr
        assert jira.requests == []

        jira.on("GET /rest/api/2/project", 200, [])
        result = bridge("projects", token_host=token_host)
        assert result.returncode == 0, result.stderr
        assert "reading anonymously" in result.stderr
        assert "Authorization" not in jira.requests[-1]["headers"]
        assert TOKEN not in result.stderr

    def test_basic_auth_header(self, jira: MockJira, bridge: BridgeRunner) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-1/assignee", 204)
        result = bridge("assign", "FOO-1", "jdoe")
        assert result.returncode == 0, result.stderr
        assert jira.requests[-1]["headers"]["Authorization"] == f"Basic {TOKEN}"

    def test_bearer_auth_scheme(self, jira: MockJira, bridge: BridgeRunner) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-1/assignee", 204)
        result = bridge(
            "assign",
            "FOO-1",
            "jdoe",
            token="my-pat-token",
            env_extra={"JIRA_AUTH_SCHEME": "Bearer"},
        )
        assert result.returncode == 0, result.stderr
        assert jira.requests[-1]["headers"]["Authorization"] == "Bearer my-pat-token"

    def test_jira_user_encodes_raw_token(
        self, jira: MockJira, bridge: BridgeRunner
    ) -> None:
        jira.on("PUT /rest/api/2/issue/FOO-1/assignee", 204)
        result = bridge(
            "assign", "FOO-1", "jdoe", token="raw", env_extra={"JIRA_USER": "me"}
        )
        assert result.returncode == 0, result.stderr
        # base64("me:raw")
        assert jira.requests[-1]["headers"]["Authorization"] == "Basic bWU6cmF3"


class TestUsage:
    def test_unknown_subcommand(self, bridge: BridgeRunner) -> None:
        result = bridge("bogus")
        assert result.returncode == 2
        assert "unknown subcommand" in result.stderr

    def test_no_args(self, bridge: BridgeRunner) -> None:
        result = bridge()
        assert result.returncode == 2
        assert "usage" in result.stderr

    @pytest.mark.parametrize("flag", ["--help", "-h"])
    def test_help(self, bridge: BridgeRunner, flag: str) -> None:
        # The packaged-tools probe starts every script with `--help`; it needs no
        # tracker URL and exits 0.
        result = bridge(flag)
        assert result.returncode == 0, result.stderr
        assert result.stdout.startswith("usage: jira-bridge")


class TestTrackerUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "http://jira.example.org",
            "http://jira.example.org/jira",
            "ftp://jira.example.org",
            "https://user:pw@jira.example.org",
            "jira.example.org",
        ],
    )
    def test_unsafe_url_is_refused(
        self, bridge: BridgeRunner, tmp_path: Path, url: str
    ) -> None:
        result = bridge("comment", "FOO-1", "--body-file", _body(tmp_path), url=url)
        assert result.returncode == 2
        assert "ISSUE_TRACKER_URL" in result.stderr
        assert TOKEN not in result.stderr

    def test_http_localhost_is_accepted(
        self, jira: MockJira, bridge: BridgeRunner
    ) -> None:
        port = jira.url.rsplit(":", 1)[1]
        jira.on("GET /rest/api/2/project", 200, [])
        result = bridge(
            "projects", url=f"http://localhost:{port}", token_host="localhost"
        )
        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("status", [301, 302, 307])
    def test_redirect_is_refused_on_write(
        self, jira: MockJira, bridge: BridgeRunner, tmp_path: Path, status: int
    ) -> None:
        jira.on(
            "POST /rest/api/2/issue/FOO-1/comment",
            status,
            headers={"Location": f"{jira.url}/elsewhere"},
        )
        result = bridge("comment", "FOO-1", "--body-file", _body(tmp_path))
        assert result.returncode == 3
        assert f"refusing HTTP {status} redirect" in result.stderr
        # The redirect target never sees a request, so the token never reaches it.
        assert [r["path"] for r in jira.requests] == [
            "/rest/api/2/issue/FOO-1/comment"
        ]
        assert TOKEN not in result.stderr

    def test_redirect_is_refused_on_read(
        self, jira: MockJira, bridge: BridgeRunner
    ) -> None:
        jira.on(
            "GET /rest/api/2/project",
            301,
            headers={"Location": f"{jira.url}/elsewhere"},
        )
        result = bridge("projects")
        assert result.returncode == 3
        assert "refusing HTTP 301 redirect" in result.stderr
        assert [r["path"] for r in jira.requests] == ["/rest/api/2/project"]
