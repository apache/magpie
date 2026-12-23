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
"""Image names of a build, request bodies outside the JSON routes, and a container's binds after create."""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.decisions import Allow, Request, decide
from container_gateway.labels import LABEL_KEY
from container_gateway.policy import Deny, PolicyContext
from container_gateway.relay import Relay

from .fakebackend import FakeBackend
from .test_relay import call, run

FORM = "application/x-www-form-urlencoded"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    (project / "data").mkdir(parents=True)
    (project / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    return project


@pytest.fixture
def ctx(root: Path) -> PolicyContext:
    return PolicyContext("-p", root, (root,), None, "off")


@pytest.fixture
def backend() -> FakeBackend:
    fake = FakeBackend()
    fake.add_container("aaa111", "mine", {LABEL_KEY: "-p"})
    fake.add_container("bbb222", "theirs", {LABEL_KEY: "-q"})
    return fake


@pytest.fixture
def relay(backend: FakeBackend, ctx: PolicyContext) -> Relay:
    return Relay(backend.connect, ctx)


def post(path: str, query: dict[str, list[str]] | None = None) -> Request:
    return Request("POST", path, query or {}, {}, None)


def raw(method: str, target: str, body: bytes = b"", content_type: str = "", chunked: bool = False) -> bytes:
    head = f"{method} {target} HTTP/1.1\r\nHost: x\r\n"
    if content_type:
        head += f"Content-Type: {content_type}\r\n"
    if chunked:
        framed = b"%x\r\n" % len(body) + body + b"\r\n0\r\n\r\n"
        return head.encode() + b"Transfer-Encoding: chunked\r\n\r\n" + framed
    return head.encode() + b"Content-Length: %d\r\n\r\n" % len(body) + body


def bind(source: Path, *, rw: bool = True, **extra: Any) -> dict[str, Any]:
    return {"Type": "bind", "Source": str(source), "Destination": "/m", "Mode": "", "RW": rw, **extra}


def reached(backend: FakeBackend, method: str, verb: str) -> bool:
    return any(m == method and t.split("?")[0].endswith(verb) for m, t, _ in backend.seen)


# --- Image names in a build query ---


@pytest.mark.parametrize("param", ["t", "T", "tag", "output", "outputs", "manifest", "from"])
@pytest.mark.parametrize(
    "value",
    [
        "oci-archive:/srv/out.tar",
        "docker-archive:/srv/out.tar:x",
        "dir:/srv/out",
        "dir:out",
        "oci:out",
        "oci:out/sub:1",
        "OCI:out",
        "docker://registry.example.org/x:1",
        "docker-daemon:x:1",
        "containers-storage:x",
        "/srv/out",
        "x:1\n",
        "a b",
        "oci-archive:/srv/out=x",
    ],
)
def test_a_build_image_name_must_be_a_plain_one(ctx: PolicyContext, param: str, value: str) -> None:
    verdict = decide(post("/v5.2.0/libpod/build", {param: [value]}), ctx)
    assert isinstance(verdict, Deny), value
    assert verdict.reason.startswith("denied-build-parameter"), verdict.reason


@pytest.mark.parametrize("param", ["t", "output", "manifest", "from"])
@pytest.mark.parametrize(
    "value",
    [
        "",
        "x",
        "img:1",
        "docker:27-dind",
        "localhost/me/img:dev",
        "localhost:5000/img",
        "registry.example.org:5000/a/b_c/d-e:v1.2.3",
        "ghcr.io/me/img@sha256:" + "a" * 64,
        "img:1@sha256:" + "a" * 64,
    ],
)
def test_plain_image_names_pass(ctx: PolicyContext, param: str, value: str) -> None:
    assert isinstance(decide(post("/v5.2.0/libpod/build", {param: [value]}), ctx), Allow), value


def test_every_repeated_tag_is_checked(ctx: PolicyContext) -> None:
    assert isinstance(decide(post("/v1.45/build", {"t": ["a:1", "b:2"]}), ctx), Allow)
    assert isinstance(decide(post("/v1.45/build", {"t": ["a:1", "dir:/srv"]}), ctx), Deny)


def test_an_image_build_context_must_be_a_plain_name(ctx: PolicyContext) -> None:
    value = json.dumps({"base": {"IsURL": False, "IsImage": True, "Value": "oci-archive:/srv/x.tar"}})
    verdict = decide(post("/v5.2.0/libpod/build", {"additionalbuildcontexts": [value]}), ctx)
    assert isinstance(verdict, Deny)


# --- Builds under `--egress require` ---


@pytest.mark.parametrize("proxy", [None, {"HTTP_PROXY": "http://h:1"}])
def test_a_build_is_refused_when_egress_is_required(ctx: PolicyContext, proxy: dict[str, str] | None) -> None:
    strict = dataclasses.replace(ctx, proxy_env=proxy, egress_mode="require")
    verdict = decide(post("/v1.45/build", {"t": ["x"]}), strict)
    assert isinstance(verdict, Deny) and verdict.reason.startswith("egress-required")


# --- Pod prune ---


def test_pod_prune_is_refused(ctx: PolicyContext) -> None:
    verdict = decide(post("/v5.0.0/libpod/pods/prune"), ctx)
    assert isinstance(verdict, Deny) and "pod prune" in verdict.reason


# --- Annotations ---


@pytest.mark.parametrize("body_key", ["annotations", "HostConfig"])
@pytest.mark.parametrize(
    "key", ["org.systemd.property.TimeoutStopUSec", "run.oci.handler", "com.example.note", "note"]
)
def test_only_descriptive_annotations_pass(ctx: PolicyContext, body_key: str, key: str) -> None:
    def create(annotations: dict[str, str]) -> Allow | Deny:
        if body_key == "annotations":
            path, body = "/v5.0.0/libpod/containers/create", {"image": "a", "annotations": annotations}
        else:
            path, body = (
                "/v1.45/containers/create",
                {"Image": "a", "HostConfig": {"Annotations": annotations}},
            )
        return decide(Request("POST", path, {}, {}, body), ctx)

    verdict = create({key: "x"})
    assert isinstance(verdict, Deny) and verdict.reason.startswith("annotations"), verdict
    assert isinstance(create({"org.opencontainers.image.title": "x"}), Allow)


# --- Bodies on routes that take none ---


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize(
    ("target", "body", "content_type"),
    [
        ("/v1.45/containers/prune", b"filters=%7B%7D", FORM),
        ("/v1.45/images/prune", b"filters=%7B%7D", FORM),
        ("/v1.23/containers/mine/start", b'{"Memory":1}', "application/json"),
        ("/v1.45/containers/mine/start", b"{}", "application/json"),
        ("/v1.45/containers/mine/stop", b"t=1", FORM),
    ],
)
def test_a_body_no_route_takes_is_not_forwarded(
    backend: FakeBackend, relay: Relay, target: str, body: bytes, content_type: str, chunked: bool
) -> None:
    run(call(relay, raw("POST", target, body, content_type, chunked)))
    assert backend.seen[-1][0] == "POST"
    assert backend.bodies[-1] == b""
    assert backend.heads[-1].get("content-type") is None
    assert backend.heads[-1].get("transfer-encoding") is None


def test_the_connection_is_reusable_after_a_dropped_body(backend: FakeBackend, relay: Relay) -> None:
    first = raw("POST", "/v1.45/containers/mine/start", b"{}", "application/json")
    run(call(relay, first + raw("GET", "/_ping")))
    assert backend.seen[-1][:2] == ("GET", "/_ping")


@pytest.mark.parametrize(
    "content_type", [FORM, FORM.upper() + "; charset=utf-8", "multipart/form-data; boundary=b"]
)
@pytest.mark.parametrize(
    ("method", "target"),
    [
        ("POST", "/v1.45/build?t=x"),
        ("POST", "/v1.45/images/load"),
        ("PUT", "/v1.45/containers/mine/archive?path=/tmp"),
    ],
)
def test_a_form_body_is_refused_where_a_tar_belongs(
    backend: FakeBackend, relay: Relay, method: str, target: str, content_type: str
) -> None:
    status, _, body = run(call(relay, raw(method, target, b"networkmode=none", content_type)))
    assert status == 403 and b"form data" in body
    assert backend.seen == []


@pytest.mark.parametrize("content_type", ["", "application/tar", "application/json"])
def test_a_build_context_is_forwarded_as_a_tar(backend: FakeBackend, relay: Relay, content_type: str) -> None:
    status, _, _ = run(call(relay, raw("POST", "/v1.45/build?t=x", b"tar-bytes", content_type)))
    assert status == 200
    assert backend.bodies[-1] == b"tar-bytes"
    assert backend.heads[-1].get("content-type") == "application/x-tar"


# --- The container a commit names in its query ---


@pytest.mark.parametrize(
    "name", ["mine%2Flogs%3Fstdout%3D1%26x%3D", "mine%3Fx", "..%2Fmine", "mine%0A", "%25"]
)
@pytest.mark.parametrize("prefix", ["/v1.45", "/v5.0.0/libpod"])
def test_a_commit_container_must_be_a_name(
    backend: FakeBackend, relay: Relay, prefix: str, name: str
) -> None:
    status, _, body = run(call(relay, raw("POST", f"{prefix}/commit?container={name}&repo=r")))
    assert status == 403 and b"malformed" in body
    assert backend.seen == []


# --- A container's binds after create ---


@pytest.mark.parametrize(
    ("method", "target"),
    [
        ("POST", "/v1.45/containers/mine/start"),
        ("POST", "/v1.45/containers/mine/restart"),
        ("POST", "/v1.45/containers/mine/attach"),
        ("POST", "/v5.0.0/libpod/containers/mine/start"),
        ("POST", "/v5.0.0/libpod/containers/mine/init"),
        ("GET", "/v1.45/containers/mine/archive?path=/m"),
    ],
)
def test_a_bind_source_is_checked_again_when_it_is_mounted(
    backend: FakeBackend, relay: Relay, root: Path, method: str, target: str
) -> None:
    source = root / "data"
    backend.containers["aaa111"]["Mounts"] = [bind(source)]
    verb = target.split("?")[0].rsplit("/", 1)[1]
    status, _, _ = run(call(relay, raw(method, target)))
    assert status != 403 and reached(backend, method, f"/aaa111/{verb}")

    backend.seen.clear()
    source.rmdir()
    source.symlink_to(root.parent / "elsewhere")
    status, _, body = run(call(relay, raw(method, target)))
    assert status == 403 and b"bind-mount" in body
    assert not reached(backend, method, f"/aaa111/{verb}")


def test_a_writable_bind_that_now_covers_a_protected_path_is_not_started(
    backend: FakeBackend, relay: Relay, root: Path
) -> None:
    (root / "data").rmdir()
    (root / "data").symlink_to(root / ".git")
    backend.containers["aaa111"]["Mounts"] = [bind(root / "data")]
    status, _, body = run(call(relay, raw("POST", "/v1.45/containers/mine/start")))
    assert status == 403 and b"writable" in body


def test_a_container_with_an_outdated_bind_can_still_be_stopped_and_removed(
    backend: FakeBackend, relay: Relay, root: Path
) -> None:
    backend.containers["aaa111"]["Mounts"] = [bind(root.parent / "elsewhere")]
    for method, target in (("POST", "/v1.45/containers/mine/stop"), ("DELETE", "/v1.45/containers/mine")):
        status, _, _ = run(call(relay, raw(method, target)))
        assert status != 403, target


def test_the_mounts_the_split_and_the_daemon_produce_start(
    backend: FakeBackend, relay: Relay, root: Path
) -> None:
    backend.containers["aaa111"]["Mounts"] = [
        bind(root, rw=False),
        bind(root / "data"),
        bind(Path("/host_mnt" + str(root / "data"))),
        {"Type": "volume", "Name": "v", "Source": "/var/lib/docker/volumes/v/_data", "RW": True},
        {"Type": "tmpfs", "Source": "", "Destination": "/t", "RW": True},
    ]
    status, _, _ = run(call(relay, raw("POST", "/v1.45/containers/mine/start")))
    assert status == 204


@pytest.mark.parametrize("mounts", ["x", ["x"], {"a": 1}])
def test_unreadable_mounts_are_not_started(backend: FakeBackend, relay: Relay, mounts: Any) -> None:
    backend.containers["aaa111"]["Mounts"] = mounts
    status, _, _ = run(call(relay, raw("POST", "/v1.45/containers/mine/start")))
    assert status == 403


@pytest.mark.parametrize("prefix", ["/v1.45", "/v5.0.0/libpod"])
def test_the_containers_started_along_with_one_are_checked(
    backend: FakeBackend, relay: Relay, root: Path, prefix: str
) -> None:
    backend.add_container("ccc333", "dep", {LABEL_KEY: "-p"})
    backend.containers["aaa111"]["Dependencies"] = ["ccc333"]
    backend.containers["ccc333"]["Dependencies"] = ["aaa111"]  # a cycle ends
    start = raw("POST", f"{prefix}/containers/mine/start")
    assert run(call(relay, start))[0] == 204
    backend.containers["ccc333"]["Mounts"] = [bind(root.parent / "elsewhere")]
    assert run(call(relay, start))[0] == 403
    del backend.containers["ccc333"]
    assert run(call(relay, start))[0] == 403


def test_a_daemon_without_the_libpod_api_starts_containers(backend: FakeBackend, relay: Relay) -> None:
    backend.docker = True
    assert run(call(relay, raw("POST", "/v1.45/containers/mine/start")))[0] == 204


@pytest.mark.parametrize("verb", ["start", "restart"])
def test_the_containers_of_a_pod_are_checked(
    backend: FakeBackend, relay: Relay, root: Path, verb: str
) -> None:
    backend.add_pod("pod1", "ppp111", {LABEL_KEY: "-p"})
    backend.pods["pod1"]["Containers"] = [{"Id": "aaa111", "Name": "mine", "State": "exited"}]
    target = f"/v5.0.0/libpod/pods/pod1/{verb}"
    run(call(relay, raw("POST", target)))
    assert reached(backend, "POST", f"/pods/ppp111/{verb}")
    backend.seen.clear()
    backend.containers["aaa111"]["Mounts"] = [bind(root.parent / "elsewhere")]
    status, _, _ = run(call(relay, raw("POST", target)))
    assert status == 403 and not reached(backend, "POST", f"/pods/ppp111/{verb}")


# --- Copying files into a container ---


@pytest.mark.parametrize("prefix", ["/v1.45", "/v5.0.0/libpod"])
@pytest.mark.parametrize("path", ["/m/hooks", "/tmp"])
def test_no_upload_into_a_container_with_a_protected_path_mounted(
    backend: FakeBackend, relay: Relay, root: Path, prefix: str, path: str
) -> None:
    target = f"{prefix}/containers/mine/archive?path={path}"
    for source in (root / ".git", root):
        backend.containers["aaa111"]["Mounts"] = [bind(source, rw=False)]
        status, _, body = run(call(relay, raw("PUT", target, b"tar")))
        assert status == 403 and b"archive" in body
        assert not reached(backend, "PUT", "/archive")
        # Copying out of the same container still works.
        assert run(call(relay, raw("GET", target)))[0] != 403


def test_an_upload_beside_other_binds_passes(backend: FakeBackend, relay: Relay, root: Path) -> None:
    backend.containers["aaa111"]["Mounts"] = [bind(root / "data"), bind(root / "data", rw=False)]
    status, _, _ = run(call(relay, raw("PUT", "/v1.45/containers/mine/archive?path=/tmp", b"tar")))
    assert status == 200
