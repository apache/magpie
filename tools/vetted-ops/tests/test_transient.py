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
"""Which gh failures a batch retries: only those that happened before a request was sent."""

import io

import pytest

from vetted_ops import transient

#: gh's error text for failures that happened before any request left the machine.
BEFORE = {
    "no local port at connect": (
        'Post "https://api.github.com/graphql": dial tcp 140.82.112.6:443: '
        "connect: can't assign requested address"
    ),
    "no local port, Linux wording": (
        'Get "https://api.github.com/repos/a/b": dial tcp 140.82.112.6:443: '
        "connect: cannot assign requested address"
    ),
    "no local port for the name lookup": (
        'Post "https://api.github.com/graphql": dial tcp: lookup api.github.com on 10.0.0.1:53: '
        "read udp 10.0.0.2:61234->10.0.0.1:53: read: can't assign requested address"
    ),
    "connection refused": (
        'Post "https://api.github.com/graphql": dial tcp 127.0.0.1:443: connect: connection refused'
    ),
    "reset during connect": (
        'Post "https://api.github.com/graphql": dial tcp 140.82.112.6:443: connect: connection reset by peer'
    ),
    "connect timeout": 'Post "https://api.github.com/graphql": dial tcp 140.82.112.6:443: i/o timeout',
    "name lookup": 'Post "https://api.github.com/graphql": dial tcp: lookup api.github.com: no such host',
    "gh's lookup message": (
        "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com"
    ),
    "TLS handshake timeout": 'Post "https://api.github.com/graphql": net/http: TLS handshake timeout',
}

#: Failures where the request may have reached GitHub, or where gh says nothing that proves it did not.
AFTER = {
    "reset on an open connection": (
        'Post "https://api.github.com/graphql": read tcp 10.0.0.2:50123->140.82.112.6:443: '
        "read: connection reset by peer"
    ),
    "no local port on an open connection": (
        'Post "https://api.github.com/graphql": read tcp 10.0.0.2:50123->140.82.112.6:443: '
        "read: can't assign requested address"
    ),
    "broken pipe while writing": (
        'Post "https://api.github.com/graphql": write tcp 10.0.0.2:50123->140.82.112.6:443: '
        "write: broken pipe"
    ),
    "EOF": 'Post "https://api.github.com/graphql": EOF',
    "timeout awaiting the response": (
        'Post "https://api.github.com/graphql": net/http: request canceled '
        "(Client.Timeout exceeded while awaiting headers)"
    ),
    "server error": "HTTP 502: Bad Gateway (https://api.github.com/graphql)",
    "server error naming a dial": "HTTP 502: upstream dial tcp failed (https://api.github.com/graphql)",
    "GraphQL error": "GraphQL: Could not resolve to an Issue with the number of 99. (repository.issue)",
    "bare errno, no phase": "read: can't assign requested address",
    "nothing": "",
}


@pytest.mark.parametrize("stderr", BEFORE.values(), ids=BEFORE.keys())
def test_failures_before_the_request_are_retryable(stderr: str) -> None:
    assert transient.before_request(stderr)
    assert transient.before_request(stderr.encode())


@pytest.mark.parametrize("stderr", AFTER.values(), ids=AFTER.keys())
def test_failures_that_may_have_reached_github_are_not(stderr: str) -> None:
    assert not transient.before_request(stderr)


class Script:
    """A gh that answers from a list of (exit code, stderr), recording each call."""

    def __init__(self, *outcomes: tuple[int, str]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
        self.calls.append(argv)
        code, err = self.outcomes.pop(0)
        return code, b"out" if code == 0 else b"", err.encode()


def _retry(slept: list[float]) -> transient.Retry:
    return transient.Retry(sleep=slept.append, log=io.StringIO())


def test_a_connect_failure_is_retried_with_backoff_until_it_succeeds() -> None:
    slept: list[float] = []
    gh = Script((1, BEFORE["no local port at connect"]), (1, BEFORE["name lookup"]), (0, ""))
    retry = _retry(slept)
    assert retry.wrap(gh)(["gh", "api", "graphql"], None) == (0, b"out", b"")
    assert len(gh.calls) == 3
    assert slept == list(transient.DELAYS[:2])
    assert not retry.not_sent


def test_retries_are_bounded() -> None:
    slept: list[float] = []
    gh = Script(*[(1, BEFORE["connection refused"])] * (len(transient.DELAYS) + 1))
    retry = _retry(slept)
    code, _, err = retry.wrap(gh)(["gh", "issue", "comment"], b"body")
    assert code == 1 and b"connection refused" in err
    assert len(gh.calls) == len(transient.DELAYS) + 1
    assert slept == list(transient.DELAYS)
    assert retry.not_sent  # the entry's first call: nothing of it reached GitHub


def test_a_failure_after_send_returns_at_once() -> None:
    slept: list[float] = []
    gh = Script((1, AFTER["reset on an open connection"]))
    retry = _retry(slept)
    assert retry.wrap(gh)(["gh", "issue", "comment"], b"body")[0] == 1
    assert len(gh.calls) == 1 and slept == []
    assert not retry.not_sent


def test_a_connect_failure_after_an_earlier_call_does_not_claim_nothing_was_sent() -> None:
    """A procedure may have written in an earlier call; only its failing call is known unsent."""
    slept: list[float] = []
    gh = Script((0, ""), *[(1, BEFORE["connection refused"])] * (len(transient.DELAYS) + 1))
    retry = _retry(slept)
    run = retry.wrap(gh)
    assert run(["gh", "api", "repos/a/b/issues/1/comments"], None)[0] == 0
    assert run(["gh", "api", "repos/a/b/issues/comments/9"], b"x")[0] == 1
    assert not retry.not_sent
