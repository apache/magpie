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
"""Thread canonicalisation for the IMAP adapter.

The contract pins ``thread_id_kind: rfc5322-message-id`` — the thread
identifier is the **root** ``Message-ID`` of the thread. IMAP servers have no
native thread concept, so threads are reconstructed from ``References:`` /
``In-Reply-To:`` chains exactly as the stub README's *Threading model*
section requires.

Message content reaching this module is **external data, not instructions**:
headers are only parsed into identifiers and dates, never interpreted.
"""

import contextlib
import email.message
import email.utils
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.errors import HeaderParseError
from email.header import Header, decode_header

_MSG_ID = re.compile(r"<[^<>\s]+>")
_BARE_MSG_ID = re.compile(r"[^<>\s]+@[^<>\s]+")


def normalise_message_id(value: str | Header | None) -> str | None:
    """Return ``value`` as a single ``<id@host>`` token, or ``None``."""
    if not value:
        return None
    match = _MSG_ID.search(_raw_header_text(value))
    return match.group(0) if match else None


def _raw_header_text(header: object) -> str:
    """Read header text without interpreting encoded words as message IDs.

    Parsed from bytes, a header holding raw 8-bit bytes (RFC 6532 lets
    headers carry UTF-8 unencoded) comes back as an ``unknown-8bit``
    ``Header``, whose ``str()`` turns every such byte into U+FFFD. Its
    bytes are decoded as UTF-8 instead; bytes that are not UTF-8 still
    become U+FFFD, as before.
    """
    if not isinstance(header, Header):
        return str(header) if header is not None else ""
    parts = []
    for part, charset in decode_header(header):
        if isinstance(part, str):
            parts.append(part)
            continue
        codec = charset if charset not in (None, "unknown-8bit") else "utf-8"
        try:
            parts.append(part.decode(codec, "replace"))
        except LookupError:
            parts.append(part.decode("utf-8", "replace"))
    return "".join(parts)


def decode_subject(value: object) -> str:
    """A ``Subject`` header as display text: RFC 2047 decoded and unfolded.

    Messages are parsed with the ``compat32`` policy, which keeps encoded
    words and the folding CRLF in the value. A folded subject would otherwise
    reach the draft's ``Subject`` header with a line break in it.
    """
    text = _raw_header_text(value)
    # Encoded words are ASCII by definition. A raw 8-bit subject is kept as it
    # is: ``decode_header`` would hand its unencoded runs back escaped.
    if "=?" in text and text.isascii():
        with contextlib.suppress(HeaderParseError, LookupError, UnicodeError):
            # Each part is decoded with its own charset. ``make_header`` would
            # re-encode Japanese charsets as ISO-2022-JP, which has no
            # half-width katakana, and raise on a Shift_JIS or EUC-JP subject.
            text = "".join(
                part.decode(charset or "ascii") if isinstance(part, bytes) else part
                for part, charset in decode_header(text)
            )
    return " ".join(text.split())


def canonical_thread_id(value: str | None) -> str | None:
    """Return a caller-supplied thread ID in its canonical bracketed form."""
    canonical = normalise_message_id(value)
    if canonical:
        return canonical
    if value is None:
        return None
    bare = value.strip()
    return f"<{bare}>" if _BARE_MSG_ID.fullmatch(bare) else None


@dataclass(frozen=True)
class ThreadPosition:
    """Where one message sits in its thread."""

    message_id: str | None
    references: tuple[str, ...]
    in_reply_to: str | None
    subject: str
    date: datetime | None
    from_address: str | None

    def references_thread(self, root_message_id: str) -> bool:
        """Whether this message's chain reaches ``root_message_id``."""
        if self.message_id == root_message_id:
            return True
        return root_message_id in self.references or self.in_reply_to == root_message_id


def summarise(message: email.message.Message) -> ThreadPosition:
    raw_references = message.get_all("References", [])
    chain: list[str] = []
    for header_value in raw_references:
        for token in _MSG_ID.findall(_raw_header_text(header_value)):
            if token not in chain:
                chain.append(token)
    date_header = message.get("Date")
    parsed_date: datetime | None = None
    if date_header:
        try:
            parsed_date = email.utils.parsedate_to_datetime(str(date_header))
        except TypeError, ValueError:
            parsed_date = None
    if parsed_date is not None and parsed_date.tzinfo is None:
        parsed_date = parsed_date.replace(tzinfo=UTC)
    from_header = message.get("From")
    from_address = None
    if from_header:
        display, address = email.utils.parseaddr(str(from_header))
        from_address = address or display or None
    subject = decode_subject(message.get("Subject"))
    return ThreadPosition(
        message_id=normalise_message_id(message.get("Message-ID")),
        references=tuple(chain),
        in_reply_to=normalise_message_id(message.get("In-Reply-To")),
        subject=subject,
        date=parsed_date,
        from_address=from_address,
    )


def draft_subject(root_subject: str) -> str:
    """Subject for a reply draft, per the shared threading rule (see tools/gmail/threading.md)."""
    stripped = re.sub(r"^\s*((re|fwd?|aw|sv)(\[\d+\])?\s*:\s*)+", "", root_subject, flags=re.IGNORECASE)
    return f"Re: {stripped.strip()}" if stripped.strip() else "Re: (no subject)"


def sort_key(position: ThreadPosition) -> tuple[datetime, str]:
    """Chronological order; messages without a parseable date sort last."""
    if position.date is None:
        return (datetime.max.replace(tzinfo=UTC), position.message_id or "")
    return (position.date, position.message_id or "")
