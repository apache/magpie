# SPDX-License-Identifier: Apache-2.0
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
"""A restart policy is allowed only for a container without a host-path bind."""

import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.labels import LABEL_KEY
from container_gateway.policy import Deny, PolicyContext, check_create, check_update
from container_gateway.relay import Relay

from .fakebackend import FakeBackend
from .test_relay import call, run

BIND = {"Type": "bind", "Source": "/proj/data", "Destination": "/d", "RW": True}
VOLUME = {"Type": "volume", "Name": "myvol", "Source": "/var/lib/v", "Destination": "/d", "RW": True}
MINE = {LABEL_KEY: "-p"}


@pytest.fixture
def ctx(tmp_path: Path) -> PolicyContext:
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    return PolicyContext("-p", root, (root,), None, "off")


def compat_mounts(ctx: PolicyContext) -> dict[str, dict[str, Any]]:
    source = str(ctx.project_root / "data")
    return {
        "binds": {"Binds": [f"{source}:/d"]},
        "read-only binds": {"Binds": [f"{source}:/d:ro"]},
        "mounts": {"Mounts": [{"Type": "bind", "Source": source, "Target": "/d"}]},
    }


def libpod_bind(ctx: PolicyContext) -> dict[str, Any]:
    return {"mounts": [{"type": "bind", "source": str(ctx.project_root / "data"), "destination": "/d"}]}


def refused(verdict: Deny | None) -> bool:
    return verdict is not None and verdict.reason.startswith("restart-policy:")


# --- create ---


@pytest.mark.parametrize("shape", ["binds", "read-only binds", "mounts"])
@pytest.mark.parametrize("member", ["Name", "name"])
@pytest.mark.parametrize("policy", ["always", "unless-stopped", "on-failure"])
def test_compat_create_with_a_bind_and_a_restart_policy(
    ctx: PolicyContext, shape: str, member: str, policy: str
) -> None:
    host = {**compat_mounts(ctx)[shape], "RestartPolicy": {member: policy}}
    assert refused(check_create({"Image": "a", "HostConfig": host}, ctx, libpod=False))


@pytest.mark.parametrize("policy", [None, {}, {"Name": ""}, {"Name": "no", "MaximumRetryCount": 0}])
def test_compat_create_with_a_bind_and_no_restart(ctx: PolicyContext, policy: Any) -> None:
    host = {**compat_mounts(ctx)["binds"], "RestartPolicy": policy}
    assert check_create({"Image": "a", "HostConfig": host}, ctx, libpod=False) is None


def test_compat_create_with_named_volumes_keeps_its_restart_policy(ctx: PolicyContext) -> None:
    host = {
        "Binds": ["myvol:/d"],
        "Mounts": [{"Type": "volume", "Source": "other", "Target": "/e"}, {"Type": "tmpfs", "Target": "/t"}],
        "RestartPolicy": {"Name": "always"},
    }
    assert check_create({"Image": "a", "HostConfig": host}, ctx, libpod=False) is None


RESTARTS = [
    {"restart_policy": "always"},
    {"restart_policy": "on-failure"},
    {"health_check_on_failure_action": 3},
    {"startupHealthConfig": {"Test": ["CMD", "false"], "Retries": 1}},
    {"startupHealthConfig": {"Test": ["CMD", "false"], "retries": 3}},
    {"startupHealthConfig": [1]},
]


@pytest.mark.parametrize("restart", RESTARTS)
def test_libpod_create_restarts_only_without_a_bind(ctx: PolicyContext, restart: dict[str, Any]) -> None:
    assert refused(check_create({"image": "a", **libpod_bind(ctx), **restart}, ctx, libpod=True))
    volumes = {"volumes": [{"Name": "myvol", "Dest": "/d"}]}
    assert check_create({"image": "a", **volumes, **restart}, ctx, libpod=True) is None


@pytest.mark.parametrize(
    "restart",
    [
        {},
        {"restart_policy": ""},
        {"restart_policy": "no"},
        *({"health_check_on_failure_action": n} for n in (0, 2, 4)),
        {"startupHealthConfig": None},
        {"startupHealthConfig": {}},
        {"startupHealthConfig": {"Test": ["CMD", "true"], "Retries": 0, "Successes": 2}},
    ],
)
def test_libpod_create_with_a_bind_and_no_restart(ctx: PolicyContext, restart: dict[str, Any]) -> None:
    assert check_create({"image": "a", **libpod_bind(ctx), **restart}, ctx, libpod=True) is None


# --- requests through the relay ---


def post(path: str, payload: Any) -> bytes:
    body = json.dumps(payload).encode()
    head = f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    return head.encode() + body


def send(ctx: PolicyContext, backend: FakeBackend, path: str, payload: Any) -> tuple[int, bool]:
    """The status, and whether the daemon got the request."""
    status, _, body = run(call(Relay(backend.connect, ctx), post(path, payload)))
    sent = any(m == "POST" and t.split("?")[0].endswith(("/update", "/create")) for m, t, _ in backend.seen)
    if status == 403:
        assert b"restart-policy:" in body
    return status, sent


UPDATES: list[tuple[str, dict[str, Any]]] = [
    ("/v1.45/containers/aaa111/update", {"RestartPolicy": {"Name": "always"}}),
    ("/v5.6.0/libpod/containers/aaa111/update?restartPolicy=always", {}),
    ("/v5.6.0/libpod/containers/aaa111/update?RestartPolicy=on-failure&restartRetries=3", {}),
]


@pytest.mark.parametrize(("path", "payload"), UPDATES)
def test_an_update_adds_a_restart_policy_only_without_a_bind(
    ctx: PolicyContext, path: str, payload: dict[str, Any]
) -> None:
    for mounts, allowed in (([VOLUME, BIND], False), ([VOLUME], True), (None, True)):
        backend = FakeBackend(libpod=True)
        backend.add_container("aaa111", "web", MINE, Mounts=mounts)
        status, sent = send(ctx, backend, path, payload)
        assert (status != 403, sent) == (allowed, allowed)


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1.45/containers/aaa111/update", {"Memory": 1024, "RestartPolicy": {"Name": "no"}}),
        ("/v1.45/containers/aaa111/update", {"Memory": 1024}),
        ("/v5.6.0/libpod/containers/aaa111/update?restartPolicy=no", {}),
    ],
)
def test_an_update_without_a_restart_passes_beside_a_bind(
    ctx: PolicyContext, path: str, payload: dict[str, Any]
) -> None:
    backend = FakeBackend(libpod=True)
    backend.add_container("aaa111", "web", MINE, Mounts=[BIND])
    status, sent = send(ctx, backend, path, payload)
    assert status != 403 and sent


def test_an_update_body_does_not_take_a_health_action() -> None:
    assert check_update({"health_on_failure": "restart"}) is not None


@pytest.mark.parametrize(
    ("pod_policy", "infra_mounts", "bind", "restart", "allowed"),
    [
        ("always", [], True, {}, False),  # the pod's policy, the container's bind
        ("no", [BIND], False, {"restart_policy": "always"}, False),  # the pod's bind
        ("always", [BIND], False, {}, False),
        ("no", [BIND], False, {"health_check_on_failure_action": 3}, False),
        ("always", [], True, {"restart_policy": "no"}, True),
        ("always", [VOLUME], False, {}, True),
        ("no", [BIND], True, {}, True),
    ],
)
def test_a_container_that_joins_a_pod(
    ctx: PolicyContext,
    pod_policy: str,
    infra_mounts: list[dict[str, Any]],
    bind: bool,
    restart: dict[str, Any],
    allowed: bool,
) -> None:
    backend = FakeBackend(libpod=True)
    backend.add_container("abc999", "infra", MINE, Mounts=infra_mounts)
    backend.add_pod("mypod", "abc111", MINE, RestartPolicy=pod_policy, InfraContainerID="abc999")
    body = {"image": "a", "pod": "mypod", **(libpod_bind(ctx) if bind else {}), **restart}
    status, sent = send(ctx, backend, "/v5.6.0/libpod/containers/create", body)
    assert (status != 403, sent) == (allowed, allowed)


def test_a_pod_create_with_a_bind_and_a_restart_policy(ctx: PolicyContext) -> None:
    body = {"name": "p", "restart_policy": "always"}
    assert refused(check_create({**body, **libpod_bind(ctx)}, ctx, libpod=True))
    assert check_create(body, ctx, libpod=True) is None
