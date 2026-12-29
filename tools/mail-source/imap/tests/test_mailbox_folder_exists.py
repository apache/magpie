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
"""``Mailbox.folder_exists`` parses RFC 3501 / RFC 5258 ``LIST`` responses."""

import imaplib
from collections.abc import Buffer
from typing import override
from unittest import mock

import pytest

from imap_source.mailbox import Mailbox


def _mailbox_with_list(status: str, data: list[object]) -> Mailbox:
    connection = mock.MagicMock(spec=imaplib.IMAP4_SSL)
    connection.list.return_value = (status, data)
    return Mailbox(connection)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        # Dovecot / Cyrus / Fastmail emit simple atoms unquoted (RFC 3501 section 7.2.2).
        ("Drafts", [b'(\\HasNoChildren \\Drafts) "/" Drafts']),
        ("Sent", [b'(\\HasNoChildren \\Sent) "." Sent']),
        ("Drafts", [b'() "/" Drafts']),
        # NIL and escaped-backslash hierarchy delimiters.
        ("Drafts", [b"(\\HasNoChildren) NIL Drafts"]),
        ("Drafts", [b'(\\HasNoChildren) "\\\\" Drafts']),
        # Quoted names, including spaces, path separators, and escaped quotes / backslashes.
        ("[Gmail]/Drafts", [b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"']),
        ("Sent Items", [b'(\\HasNoChildren) "/" "Sent Items"']),
        ('Team "Drafts"', [b'(\\HasNoChildren) "/" "Team \\"Drafts\\""']),
        ("Back\\Slash", [b'(\\HasNoChildren) "/" "Back\\\\Slash"']),
        ("Trailing\\", [b'(\\HasNoChildren) "/" "Trailing\\\\"']),
        # Multiple LIST entries (e.g. wildcard expansion): exact entry still matches.
        (
            "Drafts*",
            [b'(\\HasNoChildren) "/" "Drafts/Old"', b'(\\HasNoChildren) "/" "Drafts*"'],
        ),
        # IMAP literal responses (imaplib yields a (prefix, literal) tuple followed by b"").
        ('Team "Draft"', [(b'(\\HasNoChildren) "/" {12}', b'Team "Draft"'), b""]),
        ('"QuotedLiteral"', [(b'(\\HasNoChildren) "/" {15}', b'"QuotedLiteral"'), b""]),
        # RFC 3501 section 5.1: INBOX is case-insensitive.
        ("inbox", [b'(\\HasNoChildren) "/" INBOX']),
        ("INBOX", [b'(\\HasNoChildren) "/" Inbox']),
    ],
)
def test_folder_exists_accepts_valid_list_responses(name: str, data: list[object]) -> None:
    assert _mailbox_with_list("OK", data).folder_exists(name) is True


@pytest.mark.parametrize(
    ("name", "status", "data"),
    [
        ("Missing", "OK", [None]),
        ("Missing", "OK", []),
        ("Drafts", "NO", [b'(\\HasNoChildren) "/" Drafts']),
        # Delimiter token must not match a folder named after the delimiter.
        ("/", "OK", [b'(\\HasNoChildren) "/" "INBOX"']),
        # Wildcards in name must not match a sibling or child folder.
        ("Drafts*", "OK", [b'(\\HasNoChildren) "/" "Drafts/Old"']),
        ("Drafts", "OK", [b'(\\HasNoChildren) "/" "Archive/Drafts"']),
        # Case sensitivity holds for folders other than INBOX.
        ("drafts", "OK", [b'(\\HasNoChildren) "/" Drafts']),
        # RFC 5258 section 3.1: \NonExistent means the mailbox does not exist.
        ("Drafts", "OK", [b'(\\NonExistent \\HasChildren) "/" Drafts']),
        ("Drafts", "OK", [b'(\\NonExistent) "/" "Drafts"']),
        ("Drafts", "OK", [(b'(\\NonExistent) "/" {6}', b"Drafts"), b""]),
        # RFC 3501 section 6.3.4 / RFC 5258 section 3.1: \Noselect names cannot be selected.
        ("Drafts", "OK", [b'(\\Noselect \\HasChildren) "/" Drafts']),
        ("Drafts", "OK", [b'(\\NoSelect) "/" "Drafts"']),
        ("Drafts", "OK", [(b'(\\NOSELECT) "/" {6}', b"Drafts"), b""]),
        # Malformed quoted mailbox names are rejected.
        ("Drafts", "OK", [b'(\\HasNoChildren) "/" "Drafts']),
        ("Drafts", "OK", [b'(\\HasNoChildren) "/" "Drafts\\"']),
        ("Drafts", "OK", [b'(\\HasNoChildren) "/" "Drafts" extra']),
        ('a" "b', "OK", [b'(\\HasNoChildren) "/" "a" "b"']),
    ],
)
def test_folder_exists_rejects_missing_and_mismatched_responses(
    name: str, status: str, data: list[object]
) -> None:
    assert _mailbox_with_list(status, data).folder_exists(name) is False


def test_folder_exists_rejects_empty_name_without_querying_server() -> None:
    """``LIST "" ""`` queries the hierarchy delimiter (RFC 3501 section 6.3.8), not a folder."""
    connection = mock.MagicMock(spec=imaplib.IMAP4_SSL)
    assert Mailbox(connection).folder_exists("") is False
    connection.list.assert_not_called()


class _WireIMAP(imaplib.IMAP4):
    """Minimal in-memory ``imaplib.IMAP4`` fed raw RFC 3501 wire bytes."""

    def __init__(self, list_lines: list[bytes]) -> None:
        self._list_lines = list(list_lines)
        self._queue: list[bytes] = [b"* OK ready.\r\n"]
        super().__init__("dummy")

    @override
    def open(self, host: str = "", port: int = 143, timeout: float | None = None) -> None:
        pass

    @override
    def send(self, data: Buffer) -> None:
        tag, _, rest = bytes(data).partition(b" ")
        if rest.startswith(b"CAPABILITY"):
            self._queue.extend([b"* CAPABILITY IMAP4rev1\r\n", tag + b" OK cap\r\n"])
        elif rest.startswith(b"LIST"):
            self._queue.extend(self._list_lines)
            self._queue.append(tag + b" OK List completed.\r\n")

    @override
    def readline(self) -> bytes:
        return self._queue.pop(0)

    @override
    def read(self, size: int) -> bytes:
        chunk = self._queue.pop(0)
        assert len(chunk) == size
        return chunk


def test_folder_exists_against_real_imaplib_wire_parsing() -> None:
    """Real ``imaplib.IMAP4`` wire parsing for unquoted Dovecot responses and IMAP literals."""
    unquoted = _WireIMAP([b'* LIST (\\HasNoChildren \\Drafts) "/" Drafts\r\n'])
    unquoted.state = "AUTH"
    assert Mailbox(unquoted).folder_exists("Drafts") is True

    literal = _WireIMAP([b'* LIST (\\HasNoChildren) "/" {12}\r\n', b'Team "Draft"', b"\r\n"])
    literal.state = "AUTH"
    assert Mailbox(literal).folder_exists('Team "Draft"') is True
