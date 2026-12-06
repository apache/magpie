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
"""Build, volume / network create and image pull / import parameters are allow-lists too."""

import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.decisions import Allow, Request, decide
from container_gateway.labels import LABEL_KEY
from container_gateway.policy import Deny, PolicyContext

# Captured from podman 6.2.1's remote client (`podman --remote ...`).
PODMAN_VOLUME_CREATE = {
    "Name": "vx",
    "Driver": "local",
    "Label": {},
    "Labels": None,
    "Options": {},
    "IgnoreIfExists": False,
    "UID": None,
    "GID": None,
}
PODMAN_NETWORK_CREATE = {
    "name": "ny",
    "id": "",
    "driver": "bridge",
    "created": "0001-01-01T00:00:00Z",
    "subnets": [{"subnet": "10.9.0.0/24"}],
    "ipv6_enabled": False,
    "internal": False,
    "dns_enabled": True,
    "options": {"mtu": "1400"},
    "ipam_options": {"driver": "host-local"},
}
PODMAN_PULL = {
    "alltags": ["false"],
    "arch": [""],
    "os": [""],
    "policy": ["always"],
    "quiet": ["false"],
    "reference": ["docker.io/library/alpine:3"],
    "variant": [""],
}
DOCKER_NETWORK_CREATE = {
    "Name": "n",
    "CheckDuplicate": True,
    "Driver": "bridge",
    "Scope": "local",
    "EnableIPv6": False,
    "IPAM": {
        "Driver": "default",
        "Options": {},
        "Config": [{"Subnet": "10.8.0.0/24", "Gateway": "10.8.0.1"}],
    },
    "Internal": False,
    "Attachable": False,
    "Ingress": False,
    "ConfigOnly": False,
    "ConfigFrom": None,
    "Options": {},
    "Labels": {},
}


@pytest.fixture
def ctx(tmp_path: Path) -> PolicyContext:
    return PolicyContext("-p", tmp_path, (tmp_path,), None, "off")


def post(path: str, query: dict[str, list[str]] | None = None, body: Any = None) -> Request:
    return Request("POST", path, query or {}, {}, body)


# --- build ---------------------------------------------------------------


@pytest.mark.parametrize("value", ["2", "chroot", "CHROOT", "hyperv", "process", "02", " 0", "4"])
def test_build_isolation_outside_oci_is_refused(ctx: PolicyContext, value: str) -> None:
    d = decide(post("/v6.2.1/libpod/build", {"isolation": [value]}), ctx)
    assert isinstance(d, Deny) and d.reason.startswith("isolation"), d


@pytest.mark.parametrize("value", ["", "0", "1", "3", "default", "oci", "rootless"])
def test_build_isolation_oci_values_pass(ctx: PolicyContext, value: str) -> None:
    assert isinstance(decide(post("/v6.2.1/libpod/build", {"isolation": [value]}), ctx), Allow), value


def test_build_isolation_is_read_in_any_spelling(ctx: PolicyContext) -> None:
    assert isinstance(decide(post("/v1.45/build", {"ISOLATION": ["chroot"]}), ctx), Deny)


@pytest.mark.parametrize(
    "value",
    [
        '{"HostUIDMapping":true,"Frobnicate":1}',
        '{"hostuidmapping":true}',
        '{"AutoUserNs":true,"AutoUserNsOpts":{"Size":1,"Extra":"x"}}',
        "[1]",
        "notjson",
    ],
)
def test_build_idmappingoptions_unknown_members_are_refused(ctx: PolicyContext, value: str) -> None:
    assert isinstance(decide(post("/v6.2.1/libpod/build", {"idmappingoptions": [value]}), ctx), Deny), value


@pytest.mark.parametrize(
    "value",
    [
        '{"x":{"IsURL":false,"IsImage":false,"Value":"/","DownloadedCache":"/Users"}}',
        '{"x":{"IsURL":true,"Value":"https://example.org/c.tar","Path":"/"}}',
        '{"x":{"isurl":true,"Value":"https://example.org/c.tar"}}',
        '{"x":{"IsURL":true,"IsImage":false,"Value":"https://example.org/c.tar"}}',
        '{"x":{"IsURL":true,"Value":"http://169.254.169.254/latest"}}',
        '{"x":{"IsURL":false,"IsImage":false,"Value":"/"}}',
        '{"x":{"Value":"/Users"}}',
        '{"x":"/etc"}',
        "[1]",
    ],
)
def test_build_additional_contexts_are_closed(ctx: PolicyContext, value: str) -> None:
    d = decide(post("/v6.2.1/libpod/build", {"additionalbuildcontexts": [value]}), ctx)
    assert isinstance(d, Deny), value


def test_build_additional_context_image_passes(ctx: PolicyContext) -> None:
    q = {"additionalbuildcontexts": ['{"base":{"IsURL":false,"IsImage":true,"Value":"alpine:3"}}']}
    assert isinstance(decide(post("/v6.2.1/libpod/build", q), ctx), Allow)


def _nsoptions(a: Allow | Deny) -> list[dict[str, Any]]:
    assert isinstance(a, Allow), a
    return json.loads(a.request.query["nsoptions"][0])


@pytest.mark.parametrize("path", ["/v6.2.1/libpod/build", "/v1.45/build"])
def test_build_without_nsoptions_gets_a_private_network(ctx: PolicyContext, path: str) -> None:
    assert _nsoptions(decide(post(path, {"t": ["x"]}), ctx)) == [
        {"Name": "network", "Host": False, "Path": ""}
    ]


def test_podman_build_nsoptions_gain_a_private_network(ctx: PolicyContext) -> None:
    q = {"nsoptions": ['[{"Name":"user","Host":true,"Path":""}]']}
    assert _nsoptions(decide(post("/v6.2.1/libpod/build", q), ctx)) == [
        {"Name": "user", "Host": True, "Path": ""},
        {"Name": "network", "Host": False, "Path": ""},
    ]


def test_build_network_entry_the_client_sent_is_kept(ctx: PolicyContext) -> None:
    # `podman build --network none`.
    sent = [{"Name": "network", "Host": False, "Path": ""}, {"Name": "user", "Host": True, "Path": ""}]
    q = {"nsoptions": [json.dumps(sent)], "networkmode": ["1"]}
    assert _nsoptions(decide(post("/v6.2.1/libpod/build", q), ctx)) == sent


@pytest.mark.parametrize(
    "query",
    [
        {"NSOPTIONS": ['[{"Name":"user","Host":true}]']},
        {"nsoptions": ['[{"Name":"user","Host":true}]', '[{"Name":"user","Host":true}]']},
    ],
)
def test_build_nsoptions_must_be_spelled_once(ctx: PolicyContext, query: dict[str, list[str]]) -> None:
    # The gateway rewrites `nsoptions`; a second spelling or value would
    # leave the daemon choosing between the client's and the gateway's.
    assert isinstance(decide(post("/v6.2.1/libpod/build", query), ctx), Deny)


# --- volume create -------------------------------------------------------


def test_podman_volume_create_passes_and_is_labelled(ctx: PolicyContext) -> None:
    a = decide(post("/v6.2.1/libpod/volumes/create", body=dict(PODMAN_VOLUME_CREATE)), ctx)
    assert isinstance(a, Allow), a
    assert a.request.body["Labels"] == {LABEL_KEY: "-p"}
    assert "labels" not in a.request.body


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1.45/volumes/create", {"Name": "v", "Frobnicate": 1}),
        ("/v1.45/volumes/create", {"Name": "v", "ClusterVolumeSpec": {"Group": "g"}}),
        ("/v6.2.1/libpod/volumes/create", {"Name": "v", "Frobnicate": 1}),
        ("/v6.2.1/libpod/volumes/create", {"Name": "v", "Options": {"device": "/"}}),
        ("/v6.2.1/libpod/volumes/create", {"Name": "v", "Driver": "image"}),
        ("/v6.2.1/libpod/volumes/create", {"Name": "v", "Label": {LABEL_KEY: "-other"}}),
        ("/v6.2.1/libpod/volumes/create", {"Name": "v", "name": "w"}),
    ],
)
def test_volume_create_unknown_or_configured_fields_are_refused(
    ctx: PolicyContext, path: str, body: dict[str, Any]
) -> None:
    assert isinstance(decide(post(path, body=body), ctx), Deny), body


# --- network create ------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1.45/networks/create", DOCKER_NETWORK_CREATE),
        ("/v1.45/networks/create", {"Name": "n"}),
        ("/v6.2.1/libpod/networks/create", PODMAN_NETWORK_CREATE),
        ("/v6.2.1/libpod/networks/create", {"name": "n"}),
    ],
)
def test_bridge_network_create_passes(ctx: PolicyContext, path: str, body: dict[str, Any]) -> None:
    assert isinstance(decide(post(path, body=dict(body)), ctx), Allow), body


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1.45/networks/create", {"Name": "n", "Driver": "macvlan", "Options": {"parent": "eth0"}}),
        ("/v1.45/networks/create", {"Name": "n", "Driver": "ipvlan"}),
        ("/v1.45/networks/create", {"Name": "n", "Driver": "overlay"}),
        ("/v1.45/networks/create", {"Name": "n", "Options": {"com.docker.network.bridge.name": "docker0"}}),
        (
            "/v1.45/networks/create",
            {"Name": "n", "Options": {"com.docker.network.bridge.gateway_mode_ipv4": "routed"}},
        ),
        ("/v1.45/networks/create", {"Name": "n", "ConfigFrom": {"Network": "lan"}}),
        ("/v1.45/networks/create", {"Name": "n", "Ingress": True}),
        ("/v1.45/networks/create", {"Name": "n", "Scope": "swarm"}),
        ("/v1.45/networks/create", {"Name": "n", "IPAM": {"Driver": "dhcp"}}),
        ("/v1.45/networks/create", {"Name": "n", "IPAM": {"Options": {"x": "y"}}}),
        ("/v1.45/networks/create", {"Name": "n", "IPAM": {"Frob": 1}}),
        ("/v1.45/networks/create", {"Name": "n", "IPAM": {"Config": [{"Subnet": "10.0.0.0/8", "X": 1}]}}),
        ("/v1.45/networks/create", {"Name": "n", "Frobnicate": 1}),
        ("/v1.45/networks/create", {"Name": "n", "DriverOpts": {"a": "b"}}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "driver": "macvlan", "network_interface": "eth0"}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "network_interface": "podman0"}),
        (
            "/v6.2.1/libpod/networks/create",
            {"name": "n", "routes": [{"destination": "0.0.0.0/0", "gateway": "10.89.0.254"}]},
        ),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "options": {"mode": "passthru"}}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "ipam_options": {"driver": "dhcp"}}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "subnets": [{"subnet": "10.0.0.0/8", "x": 1}]}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "Driver": "bridge"}),
        ("/v6.2.1/libpod/networks/create", {"name": "n", "frobnicate": 1}),
    ],
)
def test_network_create_past_a_bridge_is_refused(ctx: PolicyContext, path: str, body: dict[str, Any]) -> None:
    assert isinstance(decide(post(path, body=body), ctx), Deny), body


# --- image pull / import / load -------------------------------------------


def test_podman_pull_query_passes(ctx: PolicyContext) -> None:
    assert isinstance(decide(post("/v6.2.1/libpod/images/pull", dict(PODMAN_PULL)), ctx), Allow)


@pytest.mark.parametrize(
    "query",
    [
        {"fromImage": ["alpine"], "tag": ["3"]},
        {"fromImage": ["alpine"], "platform": ["linux/arm64"]},
        {"fromSrc": ["-"], "repo": ["imp"], "tag": ["1"], "message": ["m"], "changes": ['CMD ["sh"]']},
    ],
)
def test_docker_pull_and_import_queries_pass(ctx: PolicyContext, query: dict[str, list[str]]) -> None:
    assert isinstance(decide(post("/v1.45/images/create", query), ctx), Allow), query


@pytest.mark.parametrize(
    ("path", "query"),
    [
        ("/v1.45/images/create", {"fromSrc": ["http://169.254.169.254/latest"]}),
        ("/v1.45/images/create", {"FROMSRC": ["https://example.org/rootfs.tar"]}),
        ("/v1.45/images/create", {"fromImage": ["alpine"], "frobnicate": ["1"]}),
        (
            "/v6.2.1/libpod/images/pull",
            {"reference": ["alpine"], "authfile": ["/Users/me/.docker/config.json"]},
        ),
        ("/v6.2.1/libpod/images/pull", {"reference": ["alpine"], "certDir": ["/etc"]}),
        ("/v1.45/images/load", {"quiet": ["1"], "frobnicate": ["1"]}),
    ],
)
def test_unknown_image_parameters_are_refused(
    ctx: PolicyContext, path: str, query: dict[str, list[str]]
) -> None:
    d = decide(post(path, query), ctx)
    assert isinstance(d, Deny) and d.reason.startswith("denied-image-parameter"), d


def test_build_network_entry_in_another_case_still_gets_ours(ctx: PolicyContext) -> None:
    q = {"nsoptions": ['[{"Name":"NETWORK","Host":false,"Path":""}]']}
    entries = _nsoptions(decide(post("/v6.2.1/libpod/build", q), ctx))
    assert {"Name": "network", "Host": False, "Path": ""} in entries
