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

"""The managed builder through the relay: the narrow rule set, on-demand start, and the load path.

Names and labels are spelled out here rather than imported from
``builder.py``, so the refusals below run (and fail) against a gateway
that has no builder module at all.
"""

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.builder import BuilderManager
from container_gateway.decisions import Allow, Request, decide
from container_gateway.labels import LABEL_KEY
from container_gateway.policy import Deny, PolicyContext
from container_gateway.relay import Relay

from .fakebackend import FakeBackend, socket_pair

MANAGED = "org.apache.magpie.managed"
# Any project's builder name: `buildx_buildkit_magpie-<12 hex>`.
OURS = "buildx_buildkit_magpie-aaaaaaaaaaaa"
THEIRS = "buildx_buildkit_magpie-bbbbbbbbbbbb"
DIAL = {
    "User": "",
    "Privileged": False,
    "Tty": False,
    "AttachStdin": True,
    "AttachStderr": True,
    "AttachStdout": True,
    "DetachKeys": "",
    "Env": None,
    "WorkingDir": "",
    "Cmd": ["buildctl", "dial-stdio"],
}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture
def ctx(tmp_path: Path) -> PolicyContext:
    return PolicyContext("-p", tmp_path, (tmp_path,), None, "off")


def req(method: str, path: str, query: dict[str, list[str]] | None = None, body: Any = None) -> Request:
    return Request(method, path, query or {}, {}, body)


# ------------------------------------------------------------- decide()
@pytest.mark.parametrize(
    ("path", "query", "body"),
    [
        ("/v1.45/containers/create", {"name": [OURS]}, {"Image": "alpine"}),
        ("/v1.45/containers/create", {"name": [THEIRS]}, {"Image": "alpine"}),
        ("/v1.45/containers/create", {"NAME": [OURS]}, {"Image": "alpine"}),
        ("/v1.45/containers/create", {"name": ["/" + OURS.upper()]}, {"Image": "alpine"}),
        ("/v4.0.0/libpod/containers/create", {}, {"image": "alpine", "name": OURS}),
        ("/v1.45/volumes/create", {}, {"Name": OURS + "_state"}),
        ("/v4.0.0/libpod/volumes/create", {}, {"name": THEIRS + "_state"}),
    ],
)
def test_a_builder_name_is_refused_to_clients(
    ctx: PolicyContext, path: str, query: dict[str, list[str]], body: Any
) -> None:
    verdict = decide(req("POST", path, query, body), ctx)
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason


def test_renaming_a_container_to_a_builder_name_is_refused(ctx: PolicyContext) -> None:
    verdict = decide(req("POST", "/v1.45/containers/mine/rename", {"name": [OURS]}), ctx)
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason


@pytest.mark.parametrize(
    "host",
    [
        {"Binds": [f"{OURS}_state:/x"]},
        {"Mounts": [{"Type": "volume", "Source": f"{THEIRS}_state", "Target": "/x"}]},
    ],
)
def test_mounting_a_builder_state_volume_is_refused(ctx: PolicyContext, host: dict[str, Any]) -> None:
    verdict = decide(
        req("POST", "/v1.45/containers/create", {}, {"Image": "alpine", "HostConfig": host}), ctx
    )
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1.45/containers/create", {"Image": "alpine", "Labels": {MANAGED: "buildkitd"}}),
        ("/v1.45/containers/create", {"Image": "alpine", "Labels": {"Org.Apache.Magpie.Managed": "x"}}),
        ("/v4.0.0/libpod/containers/create", {"image": "alpine", "labels": {MANAGED: "buildkitd"}}),
        ("/v4.0.0/libpod/pods/create", {"name": "p", "labels": {MANAGED: "buildkitd"}}),
        ("/v1.45/volumes/create", {"Name": "v", "Labels": {MANAGED: "buildkitd"}}),
        ("/v1.45/networks/create", {"Name": "n", "Labels": {"org.apache.magpie.other": "1"}}),
    ],
)
def test_a_reserved_label_is_refused_to_clients(ctx: PolicyContext, path: str, body: Any) -> None:
    verdict = decide(req("POST", path, {}, body), ctx)
    assert isinstance(verdict, Deny) and "reserved-label" in verdict.reason


@pytest.mark.parametrize(
    ("path", "labels"),
    [
        ("/v1.45/build", json.dumps({MANAGED: "buildkitd"})),
        ("/v4.0.0/libpod/build", json.dumps([f"{MANAGED}=buildkitd"])),
    ],
)
def test_a_reserved_build_label_is_refused(ctx: PolicyContext, path: str, labels: str) -> None:
    verdict = decide(req("POST", path, {"labels": [labels]}), ctx)
    assert isinstance(verdict, Deny) and "reserved-label" in verdict.reason


def test_the_project_label_and_ordinary_names_still_pass(ctx: PolicyContext) -> None:
    body = {"Image": "alpine", "Labels": {LABEL_KEY: "-p", "app": "x"}}
    assert isinstance(decide(req("POST", "/v1.45/containers/create", {"name": ["app"]}, body), ctx), Allow)
    named = {"name": ["buildx_buildkit_default"]}
    assert isinstance(decide(req("POST", "/v1.45/containers/create", named, {"Image": "a"}), ctx), Allow)


def test_load_returns_images_through_the_shared_image_path(ctx: PolicyContext) -> None:
    """``buildx build --load`` arrives as ``POST /images/load``: allowed, and the image follows the image rules."""
    loaded = decide(req("POST", "/v1.45/images/load", {"quiet": ["1"]}), ctx)
    assert isinstance(loaded, Allow) and loaded.label_check is None
    removed = decide(req("DELETE", "/v1.45/images/myapp:dev"), ctx)
    tagged = decide(req("POST", "/v1.45/images/myapp:dev/tag", {"repo": ["x"], "tag": ["y"]}), ctx)
    assert isinstance(removed, Allow) and removed.label_check == "myapp:dev"
    assert isinstance(tagged, Allow) and tagged.label_check == "myapp:dev"


# --------------------------------------------------------------- relay
class StubBuilder:
    """Stands in for ``BuilderManager``: records ``ensure`` and returns a scripted answer."""

    def __init__(self, name: str, ident: str, why: str | None = None) -> None:
        self.name = name
        self.ident = ident
        self.why = why
        self.ensured = 0

    def known_ids(self) -> frozenset[str]:
        return frozenset({self.ident})

    def dialable(self, ident: object) -> bool:
        return ident == self.ident

    async def ensure(self) -> str | None:
        self.ensured += 1
        return self.why


def stack(root: Path) -> tuple[FakeBackend, Relay]:
    backend = FakeBackend(libpod=True)
    backend.add_network("mynet", {LABEL_KEY: "-p"})
    labels = {LABEL_KEY: "-p", MANAGED: "buildkitd"}
    backend.add_container("bk1", OURS, labels)
    backend.add_container("bk2", THEIRS, {LABEL_KEY: "-q", MANAGED: "buildkitd"})
    backend.add_container("app1", "app", {LABEL_KEY: "-p"})
    # A project container whose image carried the reserved label: restricted, never trusted.
    backend.add_container("spoof1", "spoof", {LABEL_KEY: "-p", MANAGED: "buildkitd"})
    backend.execs["dial1"] = "bk1"
    ctx = PolicyContext("-p", root, (root,), None, "off")
    return backend, Relay(backend.connect, ctx, backend_label=str(root / "d.sock"))


async def call(relay: Relay, raw: bytes) -> tuple[int, bytes]:
    (reader, writer), server = await socket_pair()
    served = asyncio.create_task(relay.handle(*server))
    writer.write(raw)
    await writer.drain()
    writer.write_eof()
    data = await asyncio.wait_for(reader.read(), 5)
    await asyncio.wait_for(served, 5)
    writer.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return int(head.split(b" ")[1]), body


def post(path: str, payload: Any = None) -> bytes:
    body = json.dumps(payload).encode() if payload is not None else b""
    return (
        f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body


def forwarded(backend: FakeBackend, verb: str) -> list[str]:
    return [t for m, t, _ in backend.seen if m == "POST" and t.endswith(verb)]


async def _no_call(method: str, target: str, payload: Any, timeout: float | None) -> tuple[int | None, Any]:
    raise AssertionError(f"unexpected backend call {method} {target}")


def started(ready_id: str | None, egress: str = "off", container_id: str | None = None) -> BuilderManager:
    """A real manager in the state a finished (or unfinished) start leaves it."""
    manager = BuilderManager(_no_call, "-p", None, egress)
    manager.ready_id = ready_id
    manager.container_id = container_id or ready_id
    return manager


@pytest.mark.parametrize("target", [OURS, "bk1"])
def test_dial_stdio_exec_into_the_builder_is_forwarded(tmp_path: Path, target: str) -> None:
    backend, relay = stack(tmp_path)
    relay.builder = started("bk1")
    status, _ = run(call(relay, post(f"/v1.45/containers/{target}/exec", DIAL)))
    assert status != 403
    assert forwarded(backend, "/containers/bk1/exec")


@pytest.mark.parametrize("target", [OURS, "bk1"])
@pytest.mark.parametrize(
    "builder",
    [
        None,  # gateway restarted without --buildkit; the builder is a leftover
        "egress-require",
        "other-id",  # a builder this gateway did not start
        "not-ready",  # created by this gateway, readiness never confirmed
    ],
)
def test_dial_stdio_is_refused_into_a_builder_this_gateway_did_not_start_and_confirm(
    tmp_path: Path, target: str, builder: str | None
) -> None:
    backend, relay = stack(tmp_path)
    relay.builder = {
        None: None,
        "egress-require": started("bk1", egress="require"),
        "other-id": started("bk9"),
        "not-ready": started(None, container_id="bk1"),
    }[builder]
    status, body = run(call(relay, post(f"/v1.45/containers/{target}/exec", DIAL)))
    assert status == 403 and b"managed-builder" in body
    assert not [t for _, t, _ in backend.seen if t.endswith("/exec")]


@pytest.mark.parametrize(
    "path",
    [
        f"/v1.45/volumes/{OURS}_state",
        f"/v1.45/volumes/{THEIRS}_state?force=1",
        f"/v4.0.0/libpod/volumes/{OURS}_state",
    ],
)
def test_removing_a_builder_state_volume_is_refused(ctx: PolicyContext, path: str) -> None:
    clean, _, raw_query = path.partition("?")
    query = {k: [v] for k, v in (p.split("=", 1) for p in raw_query.split("&") if p)}
    verdict = decide(req("DELETE", clean, query), ctx)
    assert isinstance(verdict, Deny) and "managed-builder" in verdict.reason


def test_libpod_forced_state_volume_remove_never_reaches_the_daemon(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    backend.add_volume(f"{OURS}_state", {LABEL_KEY: "-p", MANAGED: "buildkitd"})
    raw = f"DELETE /v4.0.0/libpod/volumes/{OURS}_state?force=true HTTP/1.1\r\nHost: x\r\n\r\n"
    status, _ = run(call(relay, raw.encode()))
    assert status == 403
    assert backend.seen == []


@pytest.mark.parametrize("path", ["/v1.45/volumes/prune", "/v4.0.0/libpod/volumes/prune"])
def test_volume_prune_is_refused_while_the_builder_exists(tmp_path: Path, path: str) -> None:
    backend, relay = stack(tmp_path)
    relay.builder = started(None, container_id="bk1")
    status, body = run(call(relay, post(path)))
    assert status == 403 and b"managed-builder" in body
    assert backend.seen == []


@pytest.mark.parametrize("builder", [None, "idle"])
def test_volume_prune_passes_without_a_builder(tmp_path: Path, builder: str | None) -> None:
    backend, relay = stack(tmp_path)
    relay.builder = None if builder is None else started(None)
    run(call(relay, post("/v1.45/volumes/prune")))
    assert [t for m, t, _ in backend.seen if t.startswith("/v1.45/volumes/prune")]


@pytest.mark.parametrize(
    "change",
    [
        {"Cmd": ["sh"]},
        {"Cmd": ["buildctl", "debug", "workers"]},
        {"Cmd": ["buildctl", "dial-stdio", "--addr", "tcp://10.0.0.1:1"]},
        {"User": "root"},
        {"Privileged": True},
        {"Env": ["BUILDKIT_HOST=tcp://x"]},
        {"WorkingDir": "/"},
        {"Tty": True},
    ],
)
@pytest.mark.parametrize("target", [OURS, "bk1", "spoof"])
def test_any_other_exec_into_a_builder_is_refused(
    tmp_path: Path, change: dict[str, Any], target: str
) -> None:
    backend, relay = stack(tmp_path)
    status, body = run(call(relay, post(f"/v1.45/containers/{target}/exec", {**DIAL, **change})))
    assert status == 403 and b"container-gateway" in body
    assert not [t for m, t, _ in backend.seen if t.endswith("/exec")]


@pytest.mark.parametrize(
    ("method", "verb"),
    [
        ("POST", "start"),
        ("POST", "stop"),
        ("POST", "kill"),
        ("POST", "restart"),
        ("POST", "attach"),
        ("POST", "update"),
        ("PUT", "archive"),
        ("GET", "archive"),
        ("GET", "export"),
        ("POST", "pause"),
    ],
)
def test_lifecycle_and_file_actions_on_the_builder_are_refused(
    tmp_path: Path, method: str, verb: str
) -> None:
    backend, relay = stack(tmp_path)
    raw = f"{method} /v1.45/containers/{OURS}/{verb} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{{}}"
    status, body = run(call(relay, raw.encode()))
    assert status == 403 and b"managed-builder" in body
    assert not [t for _, t, _ in backend.seen if t.endswith(f"/{verb}") or f"/{verb}?" in t]


def test_removing_or_committing_the_builder_is_refused(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    removed, _ = run(
        call(relay, f"DELETE /v1.45/containers/{OURS}?force=1 HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    )
    committed, _ = run(call(relay, post(f"/v1.45/commit?container={OURS}&repo=x", {})))
    renamed, _ = run(call(relay, post(f"/v1.45/containers/{OURS}/rename?name=other")))
    assert removed == committed == renamed == 403
    assert not [m for m, _, _ in backend.seen if m == "DELETE"]
    assert not forwarded(backend, "/rename?name=other") and not [
        t for _, t, _ in backend.seen if "commit" in t
    ]


def test_another_projects_builder_is_out_of_reach(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    inspect, _ = run(call(relay, f"GET /v1.45/containers/{THEIRS}/json HTTP/1.1\r\nHost: x\r\n\r\n".encode()))
    dial, _ = run(call(relay, post(f"/v1.45/containers/{THEIRS}/exec", DIAL)))
    assert inspect == 404 and dial == 403
    assert not [t for _, t, _ in backend.seen if t.endswith("/exec")]


def test_exec_into_an_ordinary_project_container_is_unchanged(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    status, _ = run(call(relay, post("/v1.45/containers/app/exec", {**DIAL, "Cmd": ["sh"], "User": "root"})))
    assert status != 403
    assert forwarded(backend, "/containers/app1/exec")


def test_the_builder_inspect_and_dial_exec_start_pass(tmp_path: Path) -> None:
    _backend, relay = stack(tmp_path)
    relay.builder = started("bk1")
    inspect, _ = run(call(relay, f"GET /v1.45/containers/{OURS}/json HTTP/1.1\r\nHost: x\r\n\r\n".encode()))
    exec_started, _ = run(call(relay, post("/v1.45/exec/dial1/start", {"Detach": False, "Tty": False})))
    assert inspect == 200 and exec_started != 403


def test_inspecting_the_builder_by_name_starts_it_on_demand(tmp_path: Path) -> None:
    _backend, relay = stack(tmp_path)
    stub = StubBuilder(OURS, "bk1")
    relay.builder = stub  # ty: ignore[invalid-assignment]
    status, _ = run(call(relay, f"GET /v1.45/containers/{OURS}/json HTTP/1.1\r\nHost: x\r\n\r\n".encode()))
    assert status == 200 and stub.ensured == 1
    run(call(relay, b"GET /v1.45/containers/app/json HTTP/1.1\r\nHost: x\r\n\r\n"))
    run(call(relay, f"GET /v1.45/containers/{THEIRS}/json HTTP/1.1\r\nHost: x\r\n\r\n".encode()))
    assert stub.ensured == 1


def test_a_builder_that_cannot_start_is_a_403_with_the_reason(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    relay.builder = StubBuilder(OURS, "bk1", why="no image")  # ty: ignore[invalid-assignment]
    status, body = run(call(relay, f"GET /v1.45/containers/{OURS}/json HTTP/1.1\r\nHost: x\r\n\r\n".encode()))
    assert status == 403 and b"no image" in body
    assert backend.seen == []


# ---------------------------------------------------- round 3: execs, attach, prune
@pytest.mark.parametrize("builder", [None, "egress-require", "other-id"])
@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", "/v1.45/exec/dial1/start", {"Detach": False, "Tty": False}),
        ("POST", "/v1.45/exec/dial1/resize?h=10&w=10", None),
        ("GET", "/v1.45/exec/dial1/json", None),
    ],
)
def test_an_exec_left_on_a_builder_is_refused_after_a_restart(
    tmp_path: Path, builder: str | None, method: str, path: str, payload: Any
) -> None:
    """An exec created before a restart: the gateway now runs without --buildkit, under
    --egress require, or with a new builder of its own."""
    backend, relay = stack(tmp_path)
    relay.builder = {
        None: None,
        "egress-require": started("bk1", egress="require"),
        "other-id": started("bk9"),
    }[builder]
    raw = f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode() if method == "GET" else post(path, payload)
    status, body = run(call(relay, raw))
    assert status == 403 and b"managed-builder" in body
    verb = path.split("/")[-1].split("?")[0]
    assert not [t for m, t, _ in backend.seen if t.startswith("/v1.45/exec/") and verb in t]


def test_an_exec_on_an_ordinary_container_is_unchanged(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    backend.execs["app-ex"] = "app1"
    status, _ = run(call(relay, post("/v1.45/exec/app-ex/start", {"Detach": False, "Tty": False})))
    assert status != 403


@pytest.mark.parametrize("verb", ["connect", "disconnect"])
@pytest.mark.parametrize(
    ("prefix", "key", "container"),
    [
        ("/v1.45", "Container", OURS),
        ("/v1.45", "Container", "bk1"),
        ("/v1.45", "Container", "bk2"),  # another project's builder, by ID
        ("/v1.45", "Container", THEIRS),
        ("/v1.45", "Container", "spoof"),  # only claims the label
        ("/v4.0.0/libpod", "container", "bk1"),
        ("/v4.0.0/libpod", "container", "spoof"),
    ],
)
def test_attaching_a_builder_to_a_network_is_refused(
    tmp_path: Path, verb: str, prefix: str, key: str, container: str
) -> None:
    backend, relay = stack(tmp_path)
    status, body = run(call(relay, post(f"{prefix}/networks/mynet/{verb}", {key: container})))
    assert status == 403 and b"managed-builder" in body
    assert not [t for m, t, _ in backend.seen if m == "POST" and t.endswith(f"/{verb}")]


@pytest.mark.parametrize("prefix", ["/v1.45", "/v4.0.0/libpod"])
def test_attaching_an_ordinary_container_is_unchanged(tmp_path: Path, prefix: str) -> None:
    backend, relay = stack(tmp_path)
    key = "container" if "libpod" in prefix else "Container"
    status, _ = run(call(relay, post(f"{prefix}/networks/mynet/connect", {key: "app"})))
    assert status != 403
    assert [t for m, t, _ in backend.seen if m == "POST" and t.endswith("/connect")]


@pytest.mark.parametrize("path", ["/v1.45/volumes/prune", "/v4.0.0/libpod/volumes/prune"])
def test_volume_prune_is_refused_while_the_state_volume_exists(tmp_path: Path, path: str) -> None:
    from container_gateway.builder import volume_name

    backend, relay = stack(tmp_path)
    backend.add_volume(volume_name("-p"), {LABEL_KEY: "-p", MANAGED: "buildkitd"})
    status, body = run(call(relay, post(path)))
    assert status == 403 and b"managed-builder" in body
    assert not [t for m, t, _ in backend.seen if m == "POST" and "prune" in t]


@pytest.mark.parametrize("path", ["/v1.45/volumes/prune", "/v4.0.0/libpod/volumes/prune"])
def test_volume_prune_is_refused_during_a_slow_builder_pull(tmp_path: Path, path: str) -> None:
    """The state volume exists, the image is still pulling, no container ID yet."""
    backend, relay = stack(tmp_path)
    pulling = asyncio.Event()
    volumes: dict[str, Any] = {}

    async def slow(method: str, target: str, payload: Any, timeout: float | None) -> tuple[int | None, Any]:
        if target.startswith("/volumes/create"):
            volumes[payload["Name"]] = payload
            return 201, {"Name": payload["Name"], "Labels": payload["Labels"]}
        if target.startswith("/images/create"):
            pulling.set()
            await asyncio.Event().wait()
        return 404, None

    async def scenario() -> tuple[int, bytes]:
        relay.builder = BuilderManager(slow, "-p", None, "off")
        task = asyncio.create_task(relay.builder.ensure())
        await pulling.wait()
        assert relay.builder.container_id is None and volumes
        try:
            return await call(relay, post(path))
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    status, body = run(scenario())
    assert status == 403 and b"managed-builder" in body
    assert not [t for m, t, _ in backend.seen if m == "POST" and "prune" in t]


# ------------------------------------------------- round 4: prune is serialised
def test_volume_prune_holds_the_builder_lock_until_the_daemon_answers(tmp_path: Path) -> None:
    """Prune checks first; a start that begins meanwhile waits until the prune is answered."""
    from container_gateway.builder import volume_name

    backend, relay = stack(tmp_path)
    prune_seen_at_first_ensure_call: list[bool] = []

    async def ensure_call(
        method: str, target: str, payload: Any, timeout: float | None
    ) -> tuple[int | None, Any]:
        if not prune_seen_at_first_ensure_call:
            prune_seen_at_first_ensure_call.append(any("prune" in t for _, t, _ in backend.seen))
        return 404, None

    manager = BuilderManager(ensure_call, "-p", None, "off")
    relay.builder = manager
    checking = asyncio.Event()
    gate = asyncio.Event()
    real = relay._request_json

    async def paused(method: str, target: str, payload: Any = None, timeout: float | None = None) -> Any:
        if target.endswith(volume_name("-p")):
            checking.set()
            await gate.wait()
        return await real(method, target, payload, timeout)

    relay._request_json = paused  # ty: ignore[invalid-assignment]

    async def scenario() -> int:
        prune = asyncio.create_task(call(relay, post("/v1.45/volumes/prune")))
        await checking.wait()
        ensure = asyncio.create_task(manager.ensure())
        await asyncio.sleep(0.05)
        assert prune_seen_at_first_ensure_call == []  # the start is waiting on the lock
        gate.set()
        status, _ = await prune
        await ensure
        return status

    status = run(scenario())
    assert status != 403
    assert prune_seen_at_first_ensure_call == [True]


# ------------------------------------------- limits stay operator-only
@pytest.mark.parametrize(
    ("path", "query", "body"),
    [
        (
            "/v1.45/containers/create",
            {"name": [OURS]},
            {"Image": "alpine", "HostConfig": {"Memory": 0, "MemorySwap": -1, "PidsLimit": -1}},
        ),
        (
            "/v4.0.0/libpod/containers/create",
            {},
            {
                "image": "alpine",
                "name": OURS,
                "resource_limits": {"memory": {"limit": 0}, "pids": {"limit": 0}},
            },
        ),
    ],
)
def test_a_client_create_naming_a_builder_cannot_set_its_limits(
    ctx: PolicyContext, path: str, query: dict[str, list[str]], body: Any
) -> None:
    verdict = decide(req("POST", path, query, body), ctx)
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason


def test_a_client_cannot_update_the_builder_limits(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    for target in (OURS, "bk1"):
        status, body = run(
            call(relay, post(f"/v1.45/containers/{target}/update", {"Memory": 0, "PidsLimit": -1}))
        )
        assert status == 403 and b"managed-builder" in body
    assert not [t for _, t, _ in backend.seen if "/update" in t]


# ------------------------------------------------------------ ninth round
def raw_post(path: str, payload: Any, content_type: str | None) -> bytes:
    body = json.dumps(payload).encode()
    ctype = f"Content-Type: {content_type}\r\n" if content_type is not None else ""
    return (f"POST {path} HTTP/1.1\r\nHost: x\r\n{ctype}Content-Length: {len(body)}\r\n\r\n").encode() + body


@pytest.mark.parametrize("prefix", ["/v1.45", "/v4.0.0/libpod"])
@pytest.mark.parametrize("verb", ["connect", "disconnect"])
@pytest.mark.parametrize("content_type", [None, "text/plain", "application/x-www-form-urlencoded"])
def test_a_network_attach_body_not_declared_json_is_still_checked(
    tmp_path: Path, prefix: str, verb: str, content_type: str | None
) -> None:
    """Podman decodes the body whatever its type, so an undeclared one is read and checked all the same."""
    backend, relay = stack(tmp_path)
    key = "container" if "libpod" in prefix else "Container"
    raw = raw_post(f"{prefix}/networks/mynet/{verb}", {key: OURS.replace("magpie-", "MAGPIE-")}, content_type)
    status, body = run(call(relay, raw))
    assert status == 403 and b"managed-builder" in body
    assert not [t for m, t, _ in backend.seen if m == "POST" and t.endswith(f"/{verb}")]


@pytest.mark.parametrize("content_type", [None, "text/plain"])
@pytest.mark.parametrize("prefix", ["/v1.45", "/v6.2.1/libpod"])
def test_a_create_body_not_declared_json_is_read_and_forwarded_as_json(
    tmp_path: Path, prefix: str, content_type: str | None
) -> None:
    """Remote podman sends its create body without a JSON Content-Type."""
    backend, relay = stack(tmp_path)
    key = "image" if "libpod" in prefix else "Image"
    path = f"{prefix}/containers/create"
    status, _ = run(call(relay, raw_post(path, {key: "alpine"}, content_type)))
    assert status != 400
    [sent] = [b for m, t, b in backend.seen if m == "POST" and t.startswith(path)]
    assert LABEL_KEY in json.dumps(sent)  # the policy read it and added the project label
    [head] = [h for h in backend.heads if h.start_line.startswith(f"POST {path}")]
    assert (head.get("content-type") or "").split(";")[0].strip() == "application/json"


@pytest.mark.parametrize(
    "path",
    ["/v1.45/containers/create", "/v6.2.1/libpod/containers/create", "/v1.45/networks/mynet/connect"],
)
@pytest.mark.parametrize("content_type", [None, "text/plain", "application/json"])
def test_a_buffered_body_that_is_not_json_is_refused(
    tmp_path: Path, path: str, content_type: str | None
) -> None:
    backend, relay = stack(tmp_path)
    ctype = f"Content-Type: {content_type}\r\n" if content_type is not None else ""
    payload = b"Image=alpine"
    raw = (
        f"POST {path} HTTP/1.1\r\nHost: x\r\n{ctype}Content-Length: {len(payload)}\r\n\r\n".encode() + payload
    )
    status, body = run(call(relay, raw))
    assert status == 400 and b"container-gateway" in body
    assert not [t for m, t, _ in backend.seen if m == "POST" and t.startswith(path)]


def test_a_json_body_with_parameters_in_its_type_is_still_read(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    raw = raw_post("/v1.45/networks/mynet/connect", {"Container": "bk1"}, "application/json; charset=utf-8")
    status, body = run(call(relay, raw))
    assert status == 403 and b"managed-builder" in body
    assert not forwarded(backend, "/connect")


@pytest.mark.parametrize(
    ("prefix", "key"), [("/v1.45", "Container"), ("/v4.0.0/libpod", "container"), ("/v1.45", "container")]
)
def test_the_forwarded_network_attach_names_the_inspected_container_by_id(
    tmp_path: Path, prefix: str, key: str
) -> None:
    backend, relay = stack(tmp_path)
    status, _ = run(call(relay, post(f"{prefix}/networks/mynet/connect", {key: "app"})))
    assert status != 403
    [sent] = [b for m, t, b in backend.seen if m == "POST" and t.endswith("/connect")]
    assert sent == {key: "app1"}


@pytest.mark.parametrize("infra", [OURS, THEIRS, OURS.upper(), "/" + OURS])
@pytest.mark.parametrize("key", ["infra_name", "Infra_Name"])
def test_a_pod_infra_container_named_like_a_builder_is_refused(
    ctx: PolicyContext, infra: str, key: str
) -> None:
    body = {"name": "mypod", key: infra}
    verdict = decide(req("POST", "/v4.0.0/libpod/pods/create", {}, body), ctx)
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason


def test_a_pod_with_an_ordinary_infra_name_passes_the_reservation(ctx: PolicyContext) -> None:
    body = {"name": "mypod", "infra_name": "mypod-infra"}
    verdict = decide(req("POST", "/v4.0.0/libpod/pods/create", {}, body), ctx)
    assert not (isinstance(verdict, Deny) and "reserved" in verdict.reason)


@pytest.mark.parametrize("path", ["/v1.45/containers/app/rename", "/v4.0.0/libpod/containers/app/rename"])
def test_renaming_to_a_builder_name_is_refused_on_both_apis(ctx: PolicyContext, path: str) -> None:
    verdict = decide(req("POST", path, {"name": [THEIRS]}), ctx)
    assert isinstance(verdict, Deny) and "reserved" in verdict.reason
