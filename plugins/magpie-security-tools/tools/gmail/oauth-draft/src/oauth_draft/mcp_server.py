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
"""An MCP-server frontend for the ``oauth-draft`` Gmail helpers.

This exposes the same OAuth+REST plain-text drafting that
``oauth-draft-create`` provides on the command line as a single MCP
tool, ``create_draft``, so any MCP-speaking agent can create Gmail
drafts **without** going through the claude.ai Gmail connector.

Why an agent should prefer this over the claude.ai Gmail MCP
------------------------------------------------------------
The claude.ai Gmail connector's ``create_draft`` silently rewrites
embedded URLs into Google tracking redirects
(``https://www.google.com/url?...``) and can attach open/click
tracking. This server POSTs a raw RFC822 message straight to Gmail's
``drafts.create`` endpoint, so links go out **verbatim** and no
tracking is added. See ``tools/gmail/draft-backends.md``.

Plain text only, by construction
--------------------------------
The one tool exposes **no** HTML / rich-text parameter, and the
message is built by :func:`oauth_draft.create_draft.build_mime`, which
uses ``EmailMessage.set_content(str)`` — a single
``text/plain; charset="utf-8"`` part, never ``text/html`` or a
``multipart/alternative``. There is deliberately no code path here
that can emit HTML. (The test suite asserts this.)

Auth is built in. ``setup_credentials`` runs the one-time OAuth consent
flow and writes the credentials file; ``check_auth`` verifies the stored
token still works; ``create_draft`` then authenticates on its own. All
three reuse the shared ``oauth-draft`` credential handling and the same
``~/.config/apache-magpie/gmail-oauth.json`` file (overridable via
``$GMAIL_OAUTH_CREDENTIALS`` or the ``credentials_path`` argument), so the
CLI (``oauth-draft-setup``) and this server are interchangeable. See
``tools/gmail/oauth-draft/README.md``.

Run
---
    uvx --from "$HOME/.claude/magpie/security-tools/gmail/oauth-draft[mcp]" \\
        oauth-draft-mcp

Register with Claude Code (user scope, so every project sees it), from the
installed ``magpie-security-tools`` plugin, never from the materialised
framework copy under ``~/.cache/apache-magpie/framework/``::

    claude mcp add gmail-plaintext -s user \\
      --env UV_CACHE_DIR="$HOME/.local/share/apache-magpie/oauth-draft/uv-cache" -- \\
        uvx --from "$HOME/.claude/magpie/security-tools/gmail/oauth-draft[mcp]" \\
        oauth-draft-mcp

The server name ``gmail-plaintext`` makes the tool available to agents
as ``mcp__gmail-plaintext__create_draft``.
"""

import contextlib
import functools
import json
import os
import pathlib
from collections.abc import Callable, Generator
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from oauth_draft import create_draft as _cd
from oauth_draft import setup_creds as _setup
from oauth_draft.credentials import (
    DEFAULT_CREDENTIALS_DIR,
    DEFAULT_CREDENTIALS_PATH,
    Credentials,
    locate_credentials,
    refresh_access_token,
)

mcp = MCPServer("gmail-plaintext")


def _tool[F: Callable[..., Any]](fn: F) -> F:
    """Register ``fn`` as a tool whose failures reach the caller with their text.

    The SDK reports any exception other than ``ToolError`` as a crash: the
    client sees only ``Error executing tool <name>``, and the reason (a Gmail
    API error, a rejected Message-ID, a missing credentials file) stays in
    the server log. Every failure these tools raise on purpose is a
    ``ValueError`` or the ``RuntimeError`` of :func:`_as_tool_error`, so the
    registered wrapper re-raises those as ``ToolError`` with the same message.
    The undecorated function is returned for direct calls.
    """

    @functools.wraps(fn)
    def reported(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (ValueError, RuntimeError) as exc:
            raise ToolError(str(exc) or type(exc).__name__) from exc

    mcp.tool()(reported)
    return fn


def _vetted_credentials_path(credentials_path: str | None, arg_name: str = "credentials_path") -> str | None:
    """A caller-supplied credentials path, confined to the operator's credential directories.

    This server runs outside the agent's sandbox, and the path is a tool
    argument, so whoever drives the agent chooses it. Unconfined,
    `setup_credentials` would write the refresh token wherever a sandboxed
    command can read it, and the other tools would load a planted file. So a
    path is accepted only as a `.json` file directly in the default directory
    (~/.config/apache-magpie/) or in the directory of $GMAIL_OAUTH_CREDENTIALS,
    which comes from this server's own configuration; and never through a
    symlink, at the file or on the way to it. `None` keeps the default lookup.
    `setup_credentials` applies the same rule to `client_secrets_path`;
    `arg_name` names the argument in the error.
    """
    if credentials_path is None:
        return None
    path = pathlib.Path(credentials_path).expanduser()
    if not path.is_absolute() or path.suffix != ".json":
        raise ValueError(f"{arg_name} must be an absolute path to a .json file: {credentials_path}")
    allowed = {DEFAULT_CREDENTIALS_DIR}
    env = os.environ.get("GMAIL_OAUTH_CREDENTIALS")
    if env:
        allowed.add(pathlib.Path(env).expanduser().parent)
    parent = path.parent
    real_parent = pathlib.Path(os.path.realpath(parent))
    if (
        parent != real_parent
        or path.is_symlink()
        or not any(real_parent == pathlib.Path(os.path.realpath(d)) for d in allowed)
    ):
        raise ValueError(
            f"{arg_name} must sit directly in {', '.join(sorted(str(d) for d in allowed))} "
            f"(no symlinks): {credentials_path}"
        )
    return str(path)


# The OAuth endpoints in the client-secrets files the Google Cloud Console
# issues: the consent flow sends the auth code and the client secret only here.
GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


def _check_client_secrets(secrets: pathlib.Path) -> None:
    """Accept a client-secrets file only when it names Google's OAuth endpoints.

    The consent flow (``google_auth_oauthlib``) reads the ``web`` section,
    else the ``installed`` one: it opens that section's ``auth_uri`` in the
    browser and posts the auth code and the client secret to its
    ``token_uri``. So every such section present must name exactly
    :data:`GOOGLE_AUTH_URI` and :data:`GOOGLE_TOKEN_URI`.
    """
    try:
        raw = json.loads(secrets.read_text())
    except (OSError, ValueError) as exc:
        raise ValueError(f"client_secrets is not readable JSON: {secrets}") from exc
    sections = [raw[k] for k in ("web", "installed") if isinstance(raw, dict) and k in raw]
    if not sections:
        raise ValueError(f"client_secrets has no 'installed' or 'web' section: {secrets}")
    for section in sections:
        if (
            not isinstance(section, dict)
            or section.get("auth_uri") != GOOGLE_AUTH_URI
            or section.get("token_uri") != GOOGLE_TOKEN_URI
        ):
            raise ValueError(
                f"client_secrets must use auth_uri {GOOGLE_AUTH_URI} and token_uri {GOOGLE_TOKEN_URI}: {secrets}"
            )


@contextlib.contextmanager
def _as_tool_error() -> Generator[None]:
    """Convert the CLI helpers' ``SystemExit`` into a normal tool error.

    ``create_draft.py`` / ``credentials.py`` raise ``SystemExit`` (they are
    also console scripts). ``SystemExit`` is a ``BaseException``, not an
    ``Exception``, so without this it would propagate past MCPServer and kill
    the server process instead of surfacing as a failed tool call.
    """
    try:
        yield
    except SystemExit as e:
        raise RuntimeError(str(e) if e.code is not None else "operation failed") from e


def _create_draft_impl(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None,
    bcc: list[str] | None,
    thread_id: str | None,
    no_reply_headers: bool,
    credentials_path: str | None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> dict[str, str]:
    """Shared implementation, kept plain so the tests can call it directly."""
    credentials_path = _vetted_credentials_path(credentials_path)
    if no_reply_headers and in_reply_to:
        raise ValueError("no_reply_headers and in_reply_to are mutually exclusive")
    explicit = _cd.explicit_reply_headers(in_reply_to, references)
    with _as_tool_error():
        creds = Credentials.load(locate_credentials(credentials_path))
        assert creds.from_address is not None  # require_from_address=True default
        access_token = refresh_access_token(creds)

        in_reply_to, references = _cd.choose_reply_headers(
            access_token, thread_id, explicit, no_reply_headers
        )

        raw = _cd.build_mime(
            from_addr=creds.from_address,
            to=to,
            cc=cc or [],
            bcc=bcc or [],
            subject=subject,
            body=body,
            in_reply_to=in_reply_to,
            references=references,
        )
        result = _cd.create_draft(access_token, thread_id, raw)
    message: dict[str, Any] = result.get("message", {}) or {}
    draft_message_id = str(message.get("id", ""))
    return {
        "draft_id": str(result.get("id", "")),
        "message_id": draft_message_id,
        "thread_id": str(message.get("threadId", "")),
        "gmail_url": f"https://mail.google.com/mail/u/0/#drafts/{draft_message_id}",
        "content_type": "text/plain",
    }


@_tool
def create_draft(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    thread_id: str | None = None,
    no_reply_headers: bool = False,
    credentials_path: str | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> dict[str, str]:
    """Create a Gmail draft as PLAIN TEXT ONLY (no HTML, no tracking).

    The draft is created in the authenticated account and left
    **unsent** — the human reviews it and sends it from Gmail. The body
    is transmitted verbatim as a single ``text/plain`` part; links are
    NOT rewrapped into tracking redirects.

    Args:
        to: Primary recipient addresses (plain ``user@host``, no display name).
        subject: Subject line (typically ``Re: <root subject>`` when replying).
        body: Plain-text message body. Sent exactly as given.
        cc: Optional Cc recipients.
        bcc: Optional Bcc recipients.
        thread_id: Optional Gmail ``threadId`` to attach the draft to. When
            set (and ``no_reply_headers`` is false), the server reads the
            thread's last message and sets ``In-Reply-To`` / ``References``
            so the draft threads reliably on every mail client.
        no_reply_headers: Skip the thread lookup / reply headers. Only useful
            for smoke tests — production replies always want the headers.
            Cannot be combined with ``in_reply_to``.
        credentials_path: Override the OAuth credentials JSON path. Defaults
            to ``$GMAIL_OAUTH_CREDENTIALS`` or
            ``~/.config/apache-magpie/gmail-oauth.json``.
        in_reply_to: Optional RFC-5322 ``Message-ID`` this draft replies to
            (``<local@domain>``; angle brackets optional). Use it when the
            message is not in this Gmail account — e.g. a report that exists
            only in the PonyMail archive — so there is no ``thread_id`` to
            derive the headers from. Sets ``In-Reply-To``. When ``thread_id``
            is also given, the draft is still attached to that thread, but
            these explicit headers win over the thread-derived ones; Gmail
            must know that thread, or the call fails with its API error.
        references: Optional space-separated ``Message-ID`` chain for the
            ``References`` header, root first (the parent message's own
            ``References``). Needs ``in_reply_to``, which is appended when the
            chain does not already name it. Defaults to ``in_reply_to`` alone.
            Whitespace, CR / LF or anything not shaped ``local@domain`` in
            either value is rejected.

    Returns:
        ``{draft_id, message_id, thread_id, gmail_url, content_type}``.
    """
    return _create_draft_impl(
        to=to,
        subject=subject,
        body=body,
        cc=cc,
        bcc=bcc,
        thread_id=thread_id,
        no_reply_headers=no_reply_headers,
        credentials_path=credentials_path,
        in_reply_to=in_reply_to,
        references=references,
    )


@_tool
def setup_credentials(
    client_secrets_path: str,
    from_address: str | None = None,
    credentials_path: str | None = None,
) -> dict[str, str]:
    """Authenticate this server with Gmail (one-time OAuth consent).

    Runs Google's installed-app consent flow: a browser tab opens **on the
    host running this MCP server**, you pick the Gmail account and grant the
    `mail.google.com` scope, and the resulting refresh token is written to a
    credentials file (mode 600). Run this once per machine; afterwards
    `create_draft` authenticates on its own from the stored token. This is
    the same flow as the `oauth-draft-setup` CLI — building it in means an
    agent can bootstrap auth without a separate shell step.

    Args:
        client_secrets_path: Path to the client_secrets.json downloaded from
            the Google Cloud Console (OAuth 2.0 Client ID, "Desktop app" type).
            Only a .json file directly in ~/.config/apache-magpie/ or in the
            directory of $GMAIL_OAUTH_CREDENTIALS is accepted, and only when
            its auth_uri and token_uri are Google's OAuth endpoints.
        from_address: From: address baked into outgoing drafts. Defaults to
            $GMAIL_FROM, then `git config user.email`.
        credentials_path: Where to write the credentials JSON. Defaults to
            $GMAIL_OAUTH_CREDENTIALS or ~/.config/apache-magpie/gmail-oauth.json.
            Only a .json file directly in ~/.config/apache-magpie/ or in the
            directory of $GMAIL_OAUTH_CREDENTIALS is accepted.

    Returns:
        ``{credentials_path, from_address, scopes}``.
    """
    credentials_path = _vetted_credentials_path(credentials_path)
    secrets = pathlib.Path(str(_vetted_credentials_path(client_secrets_path, "client_secrets_path")))
    resolved_from = from_address or _setup.detect_from_address()
    if not resolved_from:
        raise ValueError(
            "Could not determine from_address (no $GMAIL_FROM env, no git user.email). "
            "Pass from_address explicitly."
        )
    if not secrets.is_file():
        raise ValueError(f"client_secrets not found: {secrets}")
    _check_client_secrets(secrets)

    with _as_tool_error():
        creds = _setup.run_consent_flow(secrets)
        client_id, client_secret = _setup.read_client_app(secrets)
        out_path = (
            pathlib.Path(credentials_path).expanduser() if credentials_path else DEFAULT_CREDENTIALS_PATH
        )
        _setup.write_credentials(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=creds.refresh_token,
            from_address=resolved_from,
            out_path=out_path,
        )
    return {
        "credentials_path": str(out_path),
        "from_address": resolved_from,
        "scopes": " ".join(creds.scopes or _setup.SCOPES),
    }


@_tool
def check_auth(credentials_path: str | None = None) -> dict[str, str]:
    """Report whether this server can authenticate to Gmail right now.

    Loads the stored credentials and exchanges the refresh token for a
    short-lived access token — exercising the whole `create_draft` auth
    path without sending or drafting anything. Use it to confirm setup (or
    diagnose a failure) before drafting.

    Args:
        credentials_path: Override the credentials JSON path. Defaults to
            $GMAIL_OAUTH_CREDENTIALS or ~/.config/apache-magpie/gmail-oauth.json.
            Only a .json file directly in ~/.config/apache-magpie/ or in the
            directory of $GMAIL_OAUTH_CREDENTIALS is accepted.

    Returns:
        ``{status: "ok", credentials_path, from_address}`` when auth works;
        raises with a helpful message when credentials are missing or invalid.
    """
    credentials_path = _vetted_credentials_path(credentials_path)
    with _as_tool_error():
        path = locate_credentials(credentials_path)
        creds = Credentials.load(path, require_from_address=False)
        refresh_access_token(creds)  # raises on failure -> tool error
    return {
        "status": "ok",
        "credentials_path": str(path),
        "from_address": creds.from_address or "",
    }


def main() -> None:
    """Console-script entry point: run the stdio MCP server."""
    mcp.run()


if __name__ == "__main__":
    main()
