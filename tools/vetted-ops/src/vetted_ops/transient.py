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
"""
Retrying a ``gh`` call that failed before its request left this machine.

A batch runs dozens of ``gh`` processes back to back, and each opens its own
connections; on a busy machine the local ephemeral ports run out and a call
fails at connect time (``can't assign requested address``). Such a failure is
safe to retry: nothing reached GitHub. A failure *after* the request was sent
is not: a comment post whose response was lost has still landed, and a retry
would post it twice.

`before_request` tells the two apart from ``gh``'s own error text. ``gh`` is a
Go program, and Go names the phase a network error happened in: ``dial tcp …``
for the connect (and the name lookup inside it), ``read tcp …`` / ``write tcp …``
on an open connection. Only errors that name the connect phase, a name lookup,
or a TLS handshake timeout (the client has not written the request yet) count
as before the request. Anything else (an HTTP status, an EOF, a reset on an
open connection, a timeout awaiting the response, or a message this module does
not recognise) is treated as possibly sent and is never retried.

The retry is per ``gh`` process, never per batch entry: a procedure that already
wrote and then fails to connect for its next call retries only that next call.
Every write a batch can contain is one write request per ``gh`` process (a single
``gh api`` call, a single-field ``gh issue`` edit, close or comment, a single
GraphQL mutation), made after any lookups that process does, so a connect
failure in a process means its write was not sent.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TextIO

#: Executes one argv with optional stdin; returns (returncode, stdout, stderr).
#: The same shape as `procedures.ExecFn`, restated so this module imports nothing.
ExecFn = Callable[[list[str], bytes | None], tuple[int, bytes, bytes]]

#: Seconds to wait before each retry. Bounded: four retries, under a minute in
#: all, long enough for sockets in TIME_WAIT to free their local ports.
DELAYS: tuple[float, ...] = (2.0, 5.0, 15.0, 30.0)

#: An error on a connection that was already open: the request may have been sent.
_AFTER_SEND = re.compile(
    r"\b(?:read|write) tcp\b"  # Go's net.OpError on an established connection
    r"|\bHTTP [0-9]{3}\b"  # GitHub answered
    r"|awaiting (?:response )?headers"  # the request went out, the response did not come
    r"|\bEOF\b|broken pipe|stream error|GOAWAY|server closed",
    re.IGNORECASE,
)
#: The connect phase, a name lookup, or the TLS handshake: no request was written.
_BEFORE_SEND = re.compile(
    r"\bdial (?:tcp|udp)\b"  # connect: refused, reset, timed out, no local port, lookup failed
    r"|\b(?:read|write) udp\b"  # gh speaks UDP only to resolve a name
    r"|\blookup \S+(?: on \S+)?: "  # a failed name lookup
    r"|TLS handshake timeout"
    r"|^error connecting to \S+$",  # gh's own line for a failed name lookup
    re.IGNORECASE | re.MULTILINE,
)


def before_request(stderr: bytes | str) -> bool:
    """True only when ``gh``'s error says the failure came before any request was sent."""
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else stderr
    if _AFTER_SEND.search(text):
        return False
    return bool(_BEFORE_SEND.search(text))


def passthrough_exec(argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
    """Run ``argv`` with stdout to the terminal, as one `vetted-op` call does, and stderr captured to classify."""
    completed = subprocess.run(argv, check=False, input=stdin, stderr=subprocess.PIPE)
    return completed.returncode, b"", completed.stderr or b""


@dataclass
class Retry:
    """Bounded retries for the ``gh`` calls of one batch entry.

    ``not_sent`` is True after a failure only when the entry's very first ``gh``
    call failed before its request: nothing of the entry reached GitHub. A
    connect failure on a later call (after a read, or after a procedure's write)
    leaves it False, since an earlier call may have written.
    """

    delays: tuple[float, ...] = DELAYS
    sleep: Callable[[float], None] | None = None
    log: TextIO | None = None
    calls: int = 0
    not_sent: bool = False

    def wrap(self, exec_fn: ExecFn) -> ExecFn:
        def run(argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
            return self.exec(exec_fn, argv, stdin)

        return run

    def exec(self, exec_fn: ExecFn, argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
        first = self.calls == 0
        self.calls += 1
        log = self.log or sys.stderr
        for attempt, delay in enumerate((*self.delays, None), 1):
            code, out, err = exec_fn(argv, stdin)
            if code == 0:
                self.not_sent = False
                return code, out, err
            early = before_request(err)
            if not early or delay is None:
                self.not_sent = early and first
                return code, out, err
            log.write(err.decode("utf-8", "replace"))
            print(
                f"vetted-op: {' '.join(argv[:3])} failed before reaching GitHub; "
                f"retry {attempt}/{len(self.delays)} in {delay:g}s",
                file=log,
                flush=True,
            )
            (self.sleep or time.sleep)(delay)
        raise AssertionError("unreachable")  # pragma: no cover


__all__ = ["DELAYS", "Retry", "before_request", "passthrough_exec"]
