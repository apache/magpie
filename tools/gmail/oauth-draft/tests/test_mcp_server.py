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
import asyncio
import email
import email.policy
import json
import pathlib
from email.message import EmailMessage
from unittest.mock import patch

import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from oauth_draft import mcp_server
from oauth_draft.credentials import Credentials

CREDS = Credentials(
    client_id="cid",
    client_secret="secret",
    refresh_token="refresh",
    from_address="me@example.com",
)


def _run_impl(
    *,
    thread_id: str | None = None,
    no_reply_headers: bool = False,
    in_reply_to: str | None = None,
    references: str | None = None,
    body: str = "Reply body with a link: https://lists.apache.org/thread/abc123\n",
):
    """Call the tool implementation with all network boundaries mocked.

    Returns ``(result_dict, raw_bytes_posted)`` where ``raw_bytes`` is the
    RFC822 message that ``build_mime`` produced and that would have been
    POSTed to Gmail's ``drafts.create``.
    """
    captured: dict[str, bytes] = {}

    def fake_create_draft(access_token, thread_id, raw_bytes):
        captured["raw"] = raw_bytes
        return {"id": "draft-1", "message": {"id": "msg-1", "threadId": thread_id or "tid"}}

    with (
        patch.object(mcp_server, "locate_credentials", return_value="/dev/null"),
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", return_value="tok"),
        patch.object(mcp_server._cd, "latest_reply_headers", return_value=("<a@x>", "<root@x> <a@x>")),
        patch.object(mcp_server._cd, "create_draft", side_effect=fake_create_draft),
    ):
        result = mcp_server._create_draft_impl(
            to=["rcpt@example.com"],
            subject="Re: hello",
            body=body,
            cc=None,
            bcc=None,
            thread_id=thread_id,
            no_reply_headers=no_reply_headers,
            credentials_path=None,
            in_reply_to=in_reply_to,
            references=references,
        )
    return result, captured.get("raw", b"")


def _parse(raw: bytes) -> EmailMessage:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    return msg


def test_tools_are_registered_without_any_html_parameter():
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert names == {"create_draft", "setup_credentials", "check_auth"}
    by_name = {t.name: t for t in tools}
    draft_props = by_name["create_draft"].input_schema.get("properties", {})
    # The draft tool must never expose an HTML / rich-text body knob.
    assert not any("html" in p.lower() for p in draft_props)
    assert {"to", "subject", "body", "in_reply_to", "references"} <= set(draft_props)
    # No tool anywhere exposes an html parameter.
    for t in tools:
        assert not any("html" in p.lower() for p in t.input_schema.get("properties", {}))


def test_impl_produces_single_part_plain_text_with_verbatim_link():
    result, raw = _run_impl(thread_id="tid")
    msg = _parse(raw)
    assert msg.get_content_type() == "text/plain"
    assert not msg.is_multipart()
    assert all(part.get_content_type() != "text/html" for part in msg.walk())
    assert b"text/html" not in raw
    # Link goes out verbatim — no google.com/url tracking redirect.
    assert "https://lists.apache.org/thread/abc123" in msg.get_content()
    assert "google.com/url" not in raw.decode()
    assert result["content_type"] == "text/plain"


def test_impl_return_shape():
    result, _ = _run_impl(thread_id="tid")
    assert result["draft_id"] == "draft-1"
    assert result["message_id"] == "msg-1"
    assert result["thread_id"] == "tid"
    assert result["gmail_url"].endswith("#drafts/msg-1")


def test_impl_sets_reply_headers_when_thread_id_given():
    _, raw = _run_impl(thread_id="tid")
    decoded = raw.decode()
    assert "In-Reply-To: <a@x>" in decoded
    assert "References: <root@x> <a@x>" in decoded


def test_impl_skips_thread_lookup_when_no_reply_headers():
    # Patch directly here (not via _run_impl) so the assertion sees the same
    # mock the implementation would call.
    with (
        patch.object(mcp_server, "locate_credentials", return_value="/dev/null"),
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", return_value="tok"),
        patch.object(mcp_server._cd, "latest_reply_headers") as latest,
        patch.object(mcp_server._cd, "create_draft", return_value={"id": "d", "message": {"id": "m"}}),
    ):
        mcp_server._create_draft_impl(
            to=["x@example.com"],
            subject="S",
            body="x",
            cc=None,
            bcc=None,
            thread_id="tid",
            no_reply_headers=True,
            credentials_path=None,
        )
        latest.assert_not_called()


def test_impl_skips_thread_lookup_when_no_thread_id():
    _, raw = _run_impl(thread_id=None)
    decoded = raw.decode()
    assert "In-Reply-To:" not in decoded


def test_impl_sets_explicit_reply_headers_without_thread_id():
    _, raw = _run_impl(in_reply_to="report@example.org", references="<root@example.org>")
    msg = _parse(raw)
    assert msg["In-Reply-To"] == "<report@example.org>"
    assert msg["References"] == "<root@example.org> <report@example.org>"
    assert msg.get_content_type() == "text/plain"
    assert not msg.is_multipart()


def test_impl_explicit_reply_headers_win_over_thread_id():
    result, raw = _run_impl(thread_id="tid", in_reply_to="<report@example.org>")
    msg = _parse(raw)
    assert msg["In-Reply-To"] == "<report@example.org>"
    assert msg["References"] == "<report@example.org>"
    assert result["thread_id"] == "tid"


@pytest.mark.parametrize(
    ("in_reply_to", "references", "no_reply_headers", "match"),
    [
        ("<a@x>\r\nBcc: attacker@example.com", None, False, "not a Message-ID"),
        ("<a@x>", "<b@x>\nX-Injected: 1", False, "not a Message-ID"),
        (None, "<a@x>", False, "references needs in_reply_to"),
        ("<a@x>", None, True, "mutually exclusive"),
    ],
)
def test_impl_rejects_bad_reply_header_input_before_auth(in_reply_to, references, no_reply_headers, match):
    with (
        patch.object(mcp_server, "locate_credentials") as locate,
        pytest.raises(ValueError, match=match),
    ):
        mcp_server._create_draft_impl(
            to=["x@example.com"],
            subject="S",
            body="b",
            cc=None,
            bcc=None,
            thread_id=None,
            no_reply_headers=no_reply_headers,
            credentials_path=None,
            in_reply_to=in_reply_to,
            references=references,
        )
    locate.assert_not_called()


# --- create_draft SystemExit handling --------------------------------------


def test_create_draft_impl_converts_systemexit_to_tool_error():
    # The CLI helpers raise SystemExit (BaseException); it must be surfaced as
    # a normal tool error, not allowed to kill the server process.
    with patch.object(mcp_server, "locate_credentials", side_effect=SystemExit("no creds found")):
        with pytest.raises(RuntimeError, match="no creds found"):
            mcp_server._create_draft_impl(
                to=["x@example.com"],
                subject="S",
                body="b",
                cc=None,
                bcc=None,
                thread_id=None,
                no_reply_headers=False,
                credentials_path=None,
            )


# --- setup_credentials -----------------------------------------------------


class _FakeOAuthCreds:
    refresh_token = "rt"
    scopes = ("https://mail.google.com/",)


GOOGLE_ENDPOINTS = {
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
}


def _client_secrets(kind: str = "installed", **overrides: str) -> str:
    return json.dumps({kind: {"client_id": "cid", "client_secret": "sec", **GOOGLE_ENDPOINTS, **overrides}})


@pytest.fixture
def conf_dir(tmp_path, monkeypatch) -> pathlib.Path:
    """A temporary HOME whose ~/.config/apache-magpie/ is the default credential directory."""
    home = tmp_path / "home"
    conf = home / ".config" / "apache-magpie"
    conf.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GMAIL_OAUTH_CREDENTIALS", raising=False)
    monkeypatch.setattr(mcp_server, "DEFAULT_CREDENTIALS_DIR", conf)
    monkeypatch.setattr(mcp_server, "DEFAULT_CREDENTIALS_PATH", conf / "gmail-oauth.json")
    return conf


def test_setup_credentials_runs_flow_and_writes(conf_dir):
    secrets = conf_dir / "client_secrets.json"
    secrets.write_text(_client_secrets())
    out = conf_dir / "gmail-oauth.json"
    written: dict[str, str] = {}

    def fake_write(**kwargs):
        written.update(kwargs)

    with (
        patch.object(mcp_server._setup, "run_consent_flow", return_value=_FakeOAuthCreds()),
        patch.object(mcp_server._setup, "read_client_app", return_value=("cid", "sec")),
        patch.object(mcp_server._setup, "write_credentials", side_effect=fake_write),
    ):
        result = mcp_server.setup_credentials(
            client_secrets_path=str(secrets),
            from_address="me@example.com",
            credentials_path=str(out),
        )
    assert result["from_address"] == "me@example.com"
    assert result["credentials_path"] == str(out)
    assert result["scopes"] == "https://mail.google.com/"
    assert written["client_id"] == "cid"
    assert written["client_secret"] == "sec"
    assert written["refresh_token"] == "rt"
    assert written["from_address"] == "me@example.com"


def test_setup_credentials_errors_without_from_address(conf_dir):
    secrets = conf_dir / "client_secrets.json"
    secrets.write_text(_client_secrets())
    with patch.object(mcp_server._setup, "detect_from_address", return_value=None):
        with pytest.raises(ValueError, match="from_address"):
            mcp_server.setup_credentials(client_secrets_path=str(secrets))


def test_setup_credentials_errors_when_client_secrets_missing(conf_dir):
    with pytest.raises(ValueError, match="client_secrets not found"):
        mcp_server.setup_credentials(
            client_secrets_path=str(conf_dir / "nope.json"),
            from_address="me@example.com",
        )


# --- client_secrets_path is confined, and must name Google's endpoints -------


@pytest.mark.parametrize("where", ["outside", "txt", "relative"])
def test_setup_credentials_refuses_client_secrets_outside_the_credential_dirs(conf_dir, tmp_path, where):
    project = tmp_path / "project"
    project.mkdir()
    (project / "client_secrets.json").write_text(_client_secrets())
    (conf_dir / "client_secrets.txt").write_text(_client_secrets())
    target = {
        "outside": str(project / "client_secrets.json"),
        "txt": str(conf_dir / "client_secrets.txt"),
        "relative": "client_secrets.json",
    }[where]
    with (
        patch.object(mcp_server._setup, "run_consent_flow") as flow,
        pytest.raises(ValueError, match="client_secrets_path"),
    ):
        mcp_server.setup_credentials(client_secrets_path=target, from_address="me@example.com")
    flow.assert_not_called()


def test_setup_credentials_refuses_symlinked_client_secrets(conf_dir, tmp_path):
    real = tmp_path / "client_secrets.json"
    real.write_text(_client_secrets())
    (conf_dir / "client_secrets.json").symlink_to(real)
    with (
        patch.object(mcp_server._setup, "run_consent_flow") as flow,
        pytest.raises(ValueError, match="no symlinks"),
    ):
        mcp_server.setup_credentials(
            client_secrets_path=str(conf_dir / "client_secrets.json"), from_address="me@example.com"
        )
    flow.assert_not_called()


@pytest.mark.parametrize(
    ("content", "match"),
    [
        (_client_secrets(token_uri="https://example.com/token"), "token_uri"),
        (_client_secrets(auth_uri="https://example.com/auth"), "auth_uri"),
        (_client_secrets("web", token_uri="http://oauth2.googleapis.com/token"), "token_uri"),
        (json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}), "auth_uri"),
        (
            # The flow reads "web" before "installed", so both are checked.
            json.dumps(
                {
                    "installed": json.loads(_client_secrets())["installed"],
                    "web": json.loads(_client_secrets("web", token_uri="https://example.com/t"))["web"],
                }
            ),
            "token_uri",
        ),
        (
            json.dumps({"client_id": "cid", "client_secret": "sec", **GOOGLE_ENDPOINTS}),
            "'installed' or 'web'",
        ),
        (json.dumps({"installed": "not an object"}), "auth_uri"),
        ("not json", "not readable JSON"),
    ],
)
def test_setup_credentials_refuses_client_secrets_with_other_endpoints(conf_dir, content, match):
    secrets = conf_dir / "client_secrets.json"
    secrets.write_text(content)
    with (
        patch.object(mcp_server._setup, "run_consent_flow") as flow,
        pytest.raises(ValueError, match=match),
    ):
        mcp_server.setup_credentials(client_secrets_path=str(secrets), from_address="me@example.com")
    flow.assert_not_called()


@pytest.mark.parametrize("kind", ["installed", "web"])
def test_setup_credentials_accepts_google_client_secrets(conf_dir, kind):
    secrets = conf_dir / "client_secrets.json"
    secrets.write_text(_client_secrets(kind))
    with (
        patch.object(mcp_server._setup, "run_consent_flow", return_value=_FakeOAuthCreds()) as flow,
        patch.object(mcp_server._setup, "write_credentials"),
    ):
        result = mcp_server.setup_credentials(client_secrets_path=str(secrets), from_address="me@example.com")
    flow.assert_called_once_with(secrets)
    assert result["credentials_path"] == str(conf_dir / "gmail-oauth.json")


# --- check_auth ------------------------------------------------------------


def test_check_auth_reports_ok_when_token_refreshes():
    with (
        patch.object(mcp_server, "locate_credentials", return_value=pathlib.Path("/dev/null")),
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", return_value="tok"),
    ):
        result = mcp_server.check_auth()
    assert result["status"] == "ok"
    assert result["from_address"] == "me@example.com"


def test_check_auth_converts_systemexit_to_tool_error():
    with (
        patch.object(mcp_server, "locate_credentials", return_value=pathlib.Path("/dev/null")),
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", side_effect=SystemExit("refresh failed (401)")),
    ):
        with pytest.raises(RuntimeError, match="refresh failed"):
            mcp_server.check_auth()


# --- credentials_path is confined ----------------------------------------------


@pytest.mark.parametrize(
    "where",
    ["project/creds.json", "creds.json.txt", "relative.json"],
)
def test_setup_credentials_refuses_a_path_outside_the_credential_dirs(tmp_path, monkeypatch, where):
    """The token must never be written where the sandboxed agent could read it."""
    monkeypatch.setenv("GMAIL_OAUTH_CREDENTIALS", str(tmp_path / "conf" / "gmail-oauth.json"))
    (tmp_path / "conf").mkdir()
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text("{}")
    target = where if where == "relative.json" else str(tmp_path / where)
    with (
        patch.object(mcp_server._setup, "run_consent_flow") as flow,
        patch.object(mcp_server._setup, "write_credentials") as write,
        pytest.raises(ValueError, match="credentials_path"),
    ):
        mcp_server.setup_credentials(
            client_secrets_path=str(secrets), from_address="me@example.com", credentials_path=target
        )
    flow.assert_not_called()
    write.assert_not_called()


def test_a_symlinked_credentials_path_is_refused(tmp_path, monkeypatch):
    conf = tmp_path / "conf"
    conf.mkdir()
    monkeypatch.setenv("GMAIL_OAUTH_CREDENTIALS", str(conf / "gmail-oauth.json"))
    (conf / "link.json").symlink_to(tmp_path / "elsewhere.json")
    with pytest.raises(ValueError, match="no symlinks"):
        mcp_server.check_auth(credentials_path=str(conf / "link.json"))


def test_a_path_in_the_configured_dir_is_accepted(tmp_path, monkeypatch):
    conf = tmp_path / "conf"
    conf.mkdir()
    monkeypatch.setenv("GMAIL_OAUTH_CREDENTIALS", str(conf / "gmail-oauth.json"))
    target = conf / "other.json"
    with (
        patch.object(mcp_server, "locate_credentials", return_value=target) as locate,
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", return_value="tok"),
    ):
        assert mcp_server.check_auth(credentials_path=str(target))["status"] == "ok"
    locate.assert_called_once_with(str(target))


# --- failures reach the MCP client with their reason -----------------------


def _call_tool(name: str, arguments: dict):
    return asyncio.run(mcp_server.mcp.call_tool(name, arguments))


def test_a_gmail_api_failure_reaches_the_client_with_its_reason():
    # Through the registered tool, as an MCP client calls it: without the
    # conversion the SDK reports a bare "Error executing tool create_draft".
    with (
        patch.object(mcp_server, "locate_credentials", return_value="/dev/null"),
        patch.object(mcp_server.Credentials, "load", return_value=CREDS),
        patch.object(mcp_server, "refresh_access_token", return_value="tok"),
        patch.object(
            mcp_server._cd,
            "create_draft",
            side_effect=SystemExit("Gmail API /drafts failed (404): Requested entity was not found."),
        ),
        pytest.raises(ToolError, match=r"create_draft: Gmail API /drafts failed \(404\)") as caught,
    ):
        _call_tool(
            "create_draft",
            {
                "to": ["rcpt@example.com"],
                "subject": "Re: hello",
                "body": "b",
                "thread_id": "tid",
                "in_reply_to": "<report@example.org>",
            },
        )
    assert not isinstance(caught.value, UnexpectedToolError)


def test_a_rejected_message_id_reaches_the_client_with_its_reason():
    with pytest.raises(ToolError, match="not a Message-ID") as caught:
        _call_tool(
            "create_draft",
            {"to": ["rcpt@example.com"], "subject": "S", "body": "b", "in_reply_to": "no-at-sign"},
        )
    assert not isinstance(caught.value, UnexpectedToolError)


def test_check_auth_failure_reaches_the_client_with_its_reason():
    with (
        patch.object(mcp_server, "locate_credentials", side_effect=SystemExit("no credentials file")),
        pytest.raises(ToolError, match="no credentials file"),
    ):
        _call_tool("check_auth", {})
