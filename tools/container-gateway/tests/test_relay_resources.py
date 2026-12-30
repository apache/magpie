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
"""Resources named in a request body are label-checked; list responses hold only this project's."""

import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.labels import LABEL_KEY
from container_gateway.policy import PolicyContext
from container_gateway.relay import Relay, _str_in
from container_gateway.routes import route as route_of

from .fakebackend import FakeBackend
from .test_relay import call, run


def stack(root: Path) -> tuple[FakeBackend, Relay]:
    backend = FakeBackend(libpod=True)
    backend.add_container("aaa111", "mine", {LABEL_KEY: "-p"})
    backend.add_container("bbb222", "theirs", {LABEL_KEY: "-q"})
    backend.add_container("ccc333", "unlabelled", {})
    backend.add_volume("myvol", {LABEL_KEY: "-p"})
    backend.add_volume("theirvol", {LABEL_KEY: "-q"})
    backend.add_network("mynet", {LABEL_KEY: "-p"})
    backend.add_network("theirnet", {LABEL_KEY: "-q"})
    backend.add_pod("mypod", "pod111", {LABEL_KEY: "-p"})
    backend.add_pod("theirpod", "pod222", {LABEL_KEY: "-q"})
    ctx = PolicyContext("-p", root, (root,), None, "off")
    return backend, Relay(backend.connect, ctx)


def get(path: str) -> bytes:
    return f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode()


def post(path: str, payload: Any) -> bytes:
    body = json.dumps(payload).encode()
    head = f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    return head.encode() + body


def forwarded(backend: FakeBackend, suffix: str) -> list[Any]:
    return [b for m, t, b in backend.seen if m == "POST" and t.split("?")[0].endswith(suffix)]


# --- list responses ------------------------------------------------------


@pytest.mark.parametrize("path", ["/v1.45/containers/json", "/v6.2.1/libpod/containers/json?all=true"])
def test_container_list_holds_only_this_projects(tmp_path: Path, path: str) -> None:
    _, relay = stack(tmp_path)
    status, head, body = run(call(relay, get(path)))
    assert status == 200
    assert [c["Id"] for c in json.loads(body)] == ["aaa111"]
    assert f"Content-Length: {len(body)}".encode() in head


def test_compat_volume_list_holds_only_this_projects(tmp_path: Path) -> None:
    _, relay = stack(tmp_path)
    status, _, body = run(call(relay, get("/v1.45/volumes")))
    assert status == 200
    payload = json.loads(body)
    assert [v["Name"] for v in payload["Volumes"]] == ["myvol"]
    assert "Warnings" in payload


@pytest.mark.parametrize(
    ("path", "key", "expected"),
    [
        ("/v6.2.1/libpod/volumes/json", "Name", ["myvol"]),
        ("/v1.45/networks", "Name", ["mynet"]),
        ("/v6.2.1/libpod/networks/json", "Name", ["mynet"]),
        ("/v6.2.1/libpod/pods/json", "Id", ["pod111"]),
    ],
)
def test_other_lists_hold_only_this_projects(
    tmp_path: Path, path: str, key: str, expected: list[str]
) -> None:
    _, relay = stack(tmp_path)
    status, _, body = run(call(relay, get(path)))
    assert status == 200
    assert [e[key] for e in json.loads(body)] == expected


def test_compat_system_df_holds_only_this_projects_containers_and_volumes(tmp_path: Path) -> None:
    _, relay = stack(tmp_path)
    status, _, body = run(call(relay, get("/v1.45/system/df")))
    assert status == 200
    df = json.loads(body)
    assert [c["Id"] for c in df["Containers"]] == ["aaa111"]
    assert [v["Name"] for v in df["Volumes"]] == ["myvol"]
    assert df["Images"] == [{"Id": "img1", "Labels": {}}]  # images are shared by design


@pytest.mark.parametrize(
    ("containers", "volumes"), [("ContainerUsage", "VolumeUsage"), ("ContainersUsage", "VolumesUsage")]
)
def test_system_df_usage_objects_hold_only_this_projects(
    tmp_path: Path, containers: str, volumes: str
) -> None:
    backend, relay = stack(tmp_path)
    totals = {"ActiveCount": 3, "TotalCount": 3, "TotalSize": 9, "Reclaimable": 9}
    images = {"TotalCount": 1, "TotalSize": 5}
    backend.list_body = json.dumps(
        {
            "ImageUsage": images,
            containers: {**totals, "Items": [{"Id": i} for i in ("aaa111", "bbb222", "ccc333")]},
            volumes: {**totals, "Items": [{"Name": n} for n in ("myvol", "theirvol")]},
            "FutureUsage": {"Items": [{"Id": "bbb222"}]},
        }
    ).encode()
    # The fake serves `list_body` for the container list too, so the owned set is given here.
    owned = {"containers": {"aaa111"}, "volumes": {"myvol"}}

    async def owned_names(family: Any, key: str, libpod: bool) -> set[str]:
        return owned[family.value]

    relay._owned_names = owned_names  # type: ignore[method-assign]
    status, _, body = run(call(relay, get("/v1.52/system/df?verbose=1")))
    assert status == 200
    assert json.loads(body) == {
        "ImageUsage": images,
        "Containers": [],
        "Volumes": [],
        containers: {"TotalCount": 1, "Items": [{"Id": "aaa111"}]},
        volumes: {"TotalCount": 1, "Items": [{"Name": "myvol"}]},
    }


def test_system_df_usage_without_items_counts_this_projects(tmp_path: Path) -> None:
    _, relay = stack(tmp_path)
    payload = {"ContainerUsage": {"TotalCount": 3, "TotalSize": 9}, "VolumeUsage": {"TotalCount": 2}}
    route = route_of("GET", "/v1.52/system/df")
    df = run(relay._filter_listing(route, payload))
    assert df["ContainerUsage"] == {"TotalCount": 1}
    assert df["VolumeUsage"] == {"TotalCount": 1}


@pytest.mark.parametrize("usage", [[], {"Items": {}}])
def test_a_system_df_usage_of_an_unknown_shape_is_not_forwarded(tmp_path: Path, usage: Any) -> None:
    _, relay = stack(tmp_path)
    with pytest.raises(ValueError):
        run(relay._filter_listing(route_of("GET", "/v1.52/system/df"), {"ContainerUsage": usage}))


def test_libpod_system_df_holds_only_this_projects_containers_and_volumes(tmp_path: Path) -> None:
    _, relay = stack(tmp_path)
    status, _, body = run(call(relay, get("/v6.2.1/libpod/system/df")))
    assert status == 200
    df = json.loads(body)
    assert [c["ContainerID"] for c in df["Containers"]] == ["aaa111"]
    assert [v["VolumeName"] for v in df["Volumes"]] == ["myvol"]


@pytest.mark.parametrize("raw", [b"not json", b'{"a": 1}', b"[1, 2"])
def test_a_list_response_that_cannot_be_filtered_is_502(tmp_path: Path, raw: bytes) -> None:
    backend, relay = stack(tmp_path)
    backend.list_body = raw
    status, _, body = run(call(relay, get("/v1.45/containers/json")))
    assert status == 502 and b"could not be filtered" in body


# --- network connect / disconnect ------------------------------------------


@pytest.mark.parametrize("verb", ["connect", "disconnect"])
@pytest.mark.parametrize(("prefix", "key"), [("/v1.45", "Container"), ("/v6.2.1/libpod", "container")])
@pytest.mark.parametrize("container", ["theirs", "bbb222", "unlabelled", "ghost"])
def test_network_attach_of_a_container_not_ours_is_refused(
    tmp_path: Path, verb: str, prefix: str, key: str, container: str
) -> None:
    backend, relay = stack(tmp_path)
    status, _, body = run(call(relay, post(f"{prefix}/networks/mynet/{verb}", {key: container})))
    assert status == 403 and b"label-check: container" in body
    assert not forwarded(backend, f"/{verb}")


@pytest.mark.parametrize("verb", ["connect", "disconnect"])
def test_network_attach_of_our_container_is_pinned_by_id(tmp_path: Path, verb: str) -> None:
    backend, relay = stack(tmp_path)
    run(call(relay, post(f"/v1.45/networks/mynet/{verb}", {"Container": "mine"})))
    assert forwarded(backend, f"/{verb}") == [{"Container": "aaa111"}]


# --- create bodies: pod, dependency and service containers ---------------------


@pytest.mark.parametrize("pod", ["theirpod", "pod222", "ghostpod", 7, ["mypod"]])
def test_joining_a_pod_not_ours_is_refused(tmp_path: Path, pod: Any) -> None:
    backend, relay = stack(tmp_path)
    status, _, body = run(
        call(relay, post("/v6.2.1/libpod/containers/create", {"image": "alpine", "pod": pod}))
    )
    assert status == 403 and b"label-check: pod" in body
    assert not forwarded(backend, "/containers/create")


def test_joining_our_pod_is_pinned_by_id(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    run(call(relay, post("/v6.2.1/libpod/containers/create", {"image": "alpine", "pod": "mypod"})))
    [sent] = forwarded(backend, "/containers/create")
    assert sent["pod"] == "pod111"


@pytest.mark.parametrize(
    "body",
    [
        {"image": "alpine", "dependencyContainers": ["mine", "theirs"]},
        {"image": "alpine", "dependencyContainers": ["ghost"]},
        {"image": "alpine", "dependencyContainers": ["unlabelled"]},
        {"image": "alpine", "dependencyContainers": "mine"},
        {"image": "alpine", "dependencyContainers": [{"x": 1}]},
    ],
)
def test_dependency_containers_not_ours_are_refused(tmp_path: Path, body: dict[str, Any]) -> None:
    backend, relay = stack(tmp_path)
    status, _, _ = run(call(relay, post("/v6.2.1/libpod/containers/create", body)))
    assert status in (400, 403)
    assert not forwarded(backend, "/containers/create")


def test_our_dependency_containers_are_pinned_by_id(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    body = {"image": "alpine", "dependencyContainers": ["mine", "aaa111"]}
    run(call(relay, post("/v6.2.1/libpod/containers/create", body)))
    [sent] = forwarded(backend, "/containers/create")
    assert sent["dependencyContainers"] == ["aaa111", "aaa111"]


@pytest.mark.parametrize(("service", "allowed"), [("theirs", False), ("ghost", False), ("mine", True)])
def test_a_pod_service_container_is_label_checked(tmp_path: Path, service: str, allowed: bool) -> None:
    backend, relay = stack(tmp_path)
    status, _, _ = run(
        call(relay, post("/v6.2.1/libpod/pods/create", {"name": "p2", "serviceContainerID": service}))
    )
    if allowed:
        [sent] = forwarded(backend, "/pods/create")
        assert sent["serviceContainerID"] == "aaa111"
    else:
        assert status == 403
        assert not forwarded(backend, "/pods/create")


def test_an_eof_delimited_list_response_is_filtered(tmp_path: Path) -> None:
    backend, relay = stack(tmp_path)
    backend.list_body = json.dumps([{"Id": "aaa111", "Labels": {LABEL_KEY: "-p"}}, {"Id": "bbb222"}]).encode()
    backend.list_unframed = True
    status, _, body = run(call(relay, get("/v1.45/containers/json")))
    assert status == 200 and [c["Id"] for c in json.loads(body)] == ["aaa111"]


def test_an_eof_delimited_list_response_over_the_limit_is_502(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from container_gateway import relay as relay_module

    monkeypatch.setattr(relay_module, "_LIST_LIMIT", 16)
    backend, relay = stack(tmp_path)
    backend.list_body = b"[" + b" " * 64 + b"]"
    backend.list_unframed = True
    status, _, _ = run(call(relay, get("/v1.45/containers/json")))
    assert status == 502


@pytest.mark.parametrize("key", ["dependencyContainers", "serviceContainerID"])
@pytest.mark.parametrize("name", ["claimsbuilder", "buildx_buildkit_magpie-x"])
def test_a_builder_cannot_be_named_in_a_create_body(tmp_path: Path, key: str, name: str) -> None:
    from container_gateway.builder import MANAGED_LABEL_KEY

    backend, relay = stack(tmp_path)
    backend.add_container("ddd444", "claimsbuilder", {LABEL_KEY: "-p", MANAGED_LABEL_KEY: "buildkitd"})
    backend.add_container("eee555", "buildx_buildkit_magpie-x", {LABEL_KEY: "-p"})
    value: Any = [name] if key == "dependencyContainers" else name
    path = (
        "/v6.2.1/libpod/containers/create" if key == "dependencyContainers" else "/v6.2.1/libpod/pods/create"
    )
    body = {"image": "alpine", key: value} if key == "dependencyContainers" else {"name": "p3", key: value}
    status, _, _ = run(call(relay, post(path, body)))
    assert status == 403
    assert not forwarded(backend, "/create")


@pytest.mark.parametrize("value", [{"a": 1}, ["aaa111"], None, 7])
def test_a_df_entry_whose_id_is_not_a_string_is_not_owned_and_does_not_raise(value: Any) -> None:
    assert _str_in(value, {"aaa111"}) is False
    assert _str_in("aaa111", {"aaa111"}) is True
