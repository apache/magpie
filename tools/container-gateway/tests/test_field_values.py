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
"""Value rules for create, network-connect and build fields whose keys are already allow-listed."""

import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.decisions import Allow, Request, decide
from container_gateway.policy import Deny, PolicyContext, apply_create_rewrites, check_create


@pytest.fixture
def ctx(tmp_path: Path) -> PolicyContext:
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    return PolicyContext("-p", root, (root,), None, "off")


def compat(**host: Any) -> dict[str, Any]:
    return {"Image": "alpine", "HostConfig": host}


def libpod(**top: Any) -> dict[str, Any]:
    return {"image": "alpine", **top}


def post(path: str, query: dict[str, list[str]] | None = None, body: Any = None) -> Request:
    return Request("POST", path, query or {}, {}, body)


def check(body: dict[str, Any], ctx: PolicyContext) -> Deny | None:
    return check_create(body, ctx, libpod="image" in body)


def assert_denied(verdict: object, rule: str) -> None:
    assert isinstance(verdict, Deny)
    assert verdict.reason.startswith(rule), verdict.reason


# --- Compat `Volumes` keys ---


@pytest.mark.parametrize(
    "key", ["/src:/dst", "/src:/dst:ro", "/data:ro", "name:/dst", "data", "./data", "", "/a\n", "/a\x00"]
)
def test_a_volumes_key_must_be_one_absolute_container_path(ctx: PolicyContext, key: str) -> None:
    assert_denied(check({"Image": "alpine", "Volumes": {"/ok": {}, key: {}}}, ctx), "volumes")


@pytest.mark.parametrize("volumes", [["/data"], "/data"])
def test_volumes_of_the_wrong_type_is_malformed(ctx: PolicyContext, volumes: Any) -> None:
    assert_denied(check({"Image": "alpine", "Volumes": volumes}, ctx), "malformed")


@pytest.mark.parametrize(
    "volumes", [None, {}, {"/data": {}}, {"/var/lib/my data": {}, "/w/node_modules": {}}]
)
def test_anonymous_volumes_pass(ctx: PolicyContext, volumes: Any) -> None:
    assert check({"Image": "alpine", "Volumes": volumes}, ctx) is None


# --- Bind sources ---


def _bind_bodies(source: str) -> list[dict[str, Any]]:
    return [
        compat(Binds=[f"{source}:/d:ro"]),
        compat(Binds=[f"{source}:/d"]),
        compat(Mounts=[{"Type": "bind", "Source": source, "Target": "/d", "ReadOnly": True}]),
        compat(Mounts=[{"Type": "bind", "Source": source, "Target": "/d"}]),
        libpod(mounts=[{"type": "bind", "source": source, "destination": "/d", "options": ["ro"]}]),
        libpod(mounts=[{"type": "bind", "source": source, "destination": "/d"}]),
    ]


@pytest.mark.parametrize("tail", ["data/..", "data/../data", "../proj/data", "link/../../data", "data/../"])
def test_a_bind_source_with_a_parent_component_is_refused(ctx: PolicyContext, tail: str) -> None:
    # Each one resolves under the project root on this host, but the daemon
    # folds `..` away before it follows the symlink.
    (ctx.project_root / "deep" / "er").mkdir(parents=True)
    (ctx.project_root / "link").symlink_to(ctx.project_root / "deep" / "er")
    for body in _bind_bodies(f"{ctx.project_root}/{tail}"):
        assert_denied(check(body, ctx), "bind-mount")


@pytest.mark.parametrize("source", ["data/", "./data", "data/sub", "~/data", " /data"])
def test_a_relative_bind_source_is_refused(
    ctx: PolicyContext, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    monkeypatch.chdir(ctx.project_root)  # where a relative source would resolve inside the root
    for body in _bind_bodies(source):
        assert_denied(check(body, ctx), "bind-mount")


@pytest.mark.parametrize("source", ["", ".", "data"])
def test_a_structured_bind_without_an_absolute_source_is_refused(
    ctx: PolicyContext, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    monkeypatch.chdir(ctx.project_root)
    for body in _bind_bodies(source)[2:]:
        assert_denied(check(body, ctx), "bind-mount")


@pytest.mark.parametrize("tail", ["data", "data/", "data/.", "./data", "data//", "a..b", "..data", "data..."])
def test_an_absolute_bind_source_without_parent_components_passes(ctx: PolicyContext, tail: str) -> None:
    for body in _bind_bodies(f"{ctx.project_root}/{tail}"):
        assert check(body, ctx) is None, body


# --- Compat structured mounts: one value per string field ---


@pytest.mark.parametrize("sep", [",", "\n", "\r", "\x00"])
@pytest.mark.parametrize("mtype", ["bind", "volume", "tmpfs"])
@pytest.mark.parametrize("field", ["Source", "Target"])
def test_a_separator_in_a_compat_mount_string_is_refused(
    ctx: PolicyContext, mtype: str, field: str, sep: str
) -> None:
    source = str(ctx.project_root / "data") if mtype == "bind" else "vol"
    mount = {"Type": mtype, "Source": source, "Target": "/d", "ReadOnly": True}
    mount[field] = f"{mount[field]}{sep}x=y"
    assert_denied(check(compat(Mounts=[mount]), ctx), "mount-options")


@pytest.mark.parametrize(
    "extra",
    [
        {"BindOptions": {"Propagation": "rprivate,x=y"}},
        {"VolumeOptions": {"Subpath": "a,x=y"}},
        {"Consistency": "cached,x=y"},
    ],
)
def test_a_comma_in_another_compat_mount_string_is_refused(ctx: PolicyContext, extra: dict[str, Any]) -> None:
    mount = {"Type": "bind", "Source": str(ctx.project_root / "data"), "Target": "/d", **extra}
    assert_denied(check(compat(Mounts=[mount]), ctx), "mount-options")


def test_ordinary_compat_mounts_pass(ctx: PolicyContext) -> None:
    mounts = [
        {
            "Type": "bind",
            "Source": str(ctx.project_root / "data"),
            "Target": "/d",
            "BindOptions": {"Propagation": "rprivate", "CreateMountpoint": True},
        },
        {"Type": "volume", "Source": "v", "Target": "/v", "VolumeOptions": {"Labels": {"a": "b,c"}}},
        {"Type": "volume", "Target": "/anon", "VolumeOptions": {"NoCopy": True, "Subpath": "a/b"}},
        {"Type": "tmpfs", "Target": "/t", "TmpfsOptions": {"SizeBytes": 1048576, "Mode": 1023}},
    ]
    assert check(compat(Mounts=mounts), ctx) is None


def test_a_comma_in_a_binds_path_still_passes(ctx: PolicyContext) -> None:
    (ctx.project_root / "a,b").mkdir()
    assert check(compat(Binds=[f"{ctx.project_root}/a,b:/d"]), ctx) is None


def test_a_split_never_generates_a_structured_mount_with_a_comma(ctx: PolicyContext) -> None:
    root = ctx.project_root
    (root / ".git").mkdir()
    (root / "a,b").mkdir()
    (root / "c,d:e").mkdir()
    body = compat(Mounts=[{"Type": "bind", "Source": str(root), "Target": "/w"}])
    assert check(body, ctx) is None
    mounts = apply_create_rewrites(body, ctx, libpod=False)["HostConfig"]["Mounts"]
    assert {(m["Target"], m["ReadOnly"]) for m in mounts} == {("/w", True), ("/w/data", False)}

    body = compat(Binds=[f"{root}:/w"])
    assert check(body, ctx) is None
    host = apply_create_rewrites(body, ctx, libpod=False)["HostConfig"]
    assert f"{root.resolve()}/a,b:/w/a,b" in host["Binds"]
    assert not host.get("Mounts")


def test_a_split_root_that_resolves_to_a_path_with_a_comma_stays_read_only(tmp_path: Path) -> None:
    real = tmp_path / "real,checkout"
    (real / ".git").mkdir(parents=True)
    (real / "src").mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    ctx = PolicyContext("-p", real, (real,), None, "off")
    body = compat(Mounts=[{"Type": "bind", "Source": str(link), "Target": "/w"}])
    assert check(body, ctx) is None
    mounts = apply_create_rewrites(body, ctx, libpod=False)["HostConfig"]["Mounts"]
    assert mounts == [{"Type": "bind", "Source": str(link), "Target": "/w", "ReadOnly": True}]


# --- tmpfs options ---


@pytest.mark.parametrize("option", ["bind", "rbind", "RBIND", " rbind", "size=1m,rbind"])
def test_a_tmpfs_mount_with_a_bind_option_is_refused(ctx: PolicyContext, option: str) -> None:
    for body in (
        libpod(mounts=[{"type": "tmpfs", "source": "tmpfs", "destination": "/t", "options": ["rw", option]}]),
        compat(Tmpfs={"/t": option}),
        compat(Mounts=[{"Type": "tmpfs", "Target": "/t", "TmpfsOptions": {"Options": [[option]]}}]),
    ):
        assert_denied(check(body, ctx), "mount-options")


@pytest.mark.parametrize("option", ["U", "z", "Z"])
def test_a_tmpfs_mount_with_a_source_is_refused(ctx: PolicyContext, option: str) -> None:
    mount = {"type": "tmpfs", "source": "/etc", "destination": "/t", "options": [option]}
    assert_denied(check(libpod(mounts=[mount]), ctx), "mount-source")
    assert_denied(
        check(compat(Mounts=[{"Type": "tmpfs", "Source": "/etc", "Target": "/t"}]), ctx), "mount-source"
    )


@pytest.mark.parametrize("mtype", ["Tmpfs", "TMPFS", "Bind", "Volume"])
def test_a_libpod_mount_type_is_lowercase(ctx: PolicyContext, mtype: str) -> None:
    mount = {"type": mtype, "source": "tmpfs", "destination": "/t", "options": ["U"]}
    assert_denied(check(libpod(mounts=[mount]), ctx), "mount-type")


@pytest.mark.parametrize("target", ["/t:rbind", "/t:/d"])
def test_a_tmpfs_target_with_a_colon_is_refused(ctx: PolicyContext, target: str) -> None:
    assert_denied(check(compat(Tmpfs={target: ""}), ctx), "mount-options")


def test_tmpfs_of_the_wrong_type_is_malformed(ctx: PolicyContext) -> None:
    assert_denied(check(compat(Tmpfs=["/t"]), ctx), "malformed")
    assert_denied(check(compat(Tmpfs={"/t": ["rbind"]}), ctx), "malformed")


def test_ordinary_tmpfs_mounts_pass(ctx: PolicyContext) -> None:
    options = ["rprivate", "nosuid", "nodev", "tmpcopyup", "size=64m", "mode=1777"]
    mount = {"type": "tmpfs", "source": "tmpfs", "destination": "/t", "options": options}
    assert check(libpod(mounts=[mount]), ctx) is None
    assert check(compat(Tmpfs={"/t": "rw,noexec,size=64m", "/u": ""}), ctx) is None
    mount = {"Type": "tmpfs", "Target": "/t", "TmpfsOptions": {"Options": [["noexec"], ["uid", "1000"]]}}
    assert check(compat(Mounts=[mount]), ctx) is None


# --- Other libpod values ---


@pytest.mark.parametrize("value", ["/etc/hosts", "Image", "none ", ["none"], "hosts"])
def test_a_base_hosts_file_path_is_refused(ctx: PolicyContext, value: Any) -> None:
    assert_denied(check(libpod(base_hosts_file=value), ctx), "hosts-file")


@pytest.mark.parametrize("value", [None, "", "image", "none"])
def test_base_hosts_file_keywords_pass(ctx: PolicyContext, value: Any) -> None:
    assert check(libpod(base_hosts_file=value), ctx) is None


@pytest.mark.parametrize("value", ["/var/log", "events_logger", "LOCAL", ["local"]])
def test_a_custom_health_log_destination_is_refused(ctx: PolicyContext, value: Any) -> None:
    assert_denied(check(libpod(healthLogDestination=value), ctx), "health-log")


@pytest.mark.parametrize("value", [None, "", "local"])
def test_the_default_health_log_destination_passes(ctx: PolicyContext, value: Any) -> None:
    assert check(libpod(healthLogDestination=value), ctx) is None


@pytest.mark.parametrize("key", ["run.oci.handler", "run.oci.hooks.stdout", "RUN.OCI.handler"])
def test_runtime_annotations_are_refused(ctx: PolicyContext, key: str) -> None:
    assert_denied(check(libpod(annotations={key: "x"}), ctx), "annotations")
    assert_denied(check(compat(Annotations={key: "x"}), ctx), "annotations")


def test_ordinary_annotations_pass(ctx: PolicyContext) -> None:
    annotations = {"org.opencontainers.image.title": "x", "org.opencontainers.image.source": "y"}
    assert check(libpod(annotations=annotations), ctx) is None


@pytest.mark.parametrize("key", ["devices", "Devices"])
def test_resource_limit_devices_are_refused(ctx: PolicyContext, key: str) -> None:
    limits = {key: [{"allow": True, "type": "b", "major": 8, "minor": 0, "access": "rwm"}]}
    assert_denied(check(libpod(resource_limits=limits), ctx), "devices")


def test_resource_limits_of_the_wrong_type_is_malformed(ctx: PolicyContext) -> None:
    assert_denied(check(libpod(resource_limits=[{"devices": []}]), ctx), "malformed")


@pytest.mark.parametrize(
    "limits", [None, {}, {"devices": None}, {"devices": [], "memory": {"limit": 1048576}}]
)
def test_ordinary_resource_limits_pass(ctx: PolicyContext, limits: Any) -> None:
    assert check(libpod(resource_limits=limits), ctx) is None


# --- Endpoint settings ---

# moby's `EndpointSettings` as `docker run --network mynet --network-alias web`
# marshals it: every member, zero values included.
DOCKER_ENDPOINT = {
    "IPAMConfig": None,
    "Links": None,
    "Aliases": ["web"],
    "MacAddress": "",
    "DriverOpts": None,
    "GwPriority": 0,
    "NetworkID": "",
    "EndpointID": "",
    "Gateway": "",
    "IPAddress": "",
    "IPPrefixLen": 0,
    "IPv6Gateway": "",
    "GlobalIPv6Address": "",
    "GlobalIPv6PrefixLen": 0,
    "DNSNames": None,
}
COMPOSE_ENDPOINT = {
    **DOCKER_ENDPOINT,
    "Aliases": ["proj-web-1", "web"],
    "IPAMConfig": {"IPv4Address": "172.28.0.5"},
}


def _endpoint_verdicts(settings: Any, ctx: PolicyContext) -> list[Allow | Deny]:
    create = {**compat(NetworkMode="mynet"), "NetworkingConfig": {"EndpointsConfig": {"mynet": settings}}}
    connect = "/v1.47/networks/mynet/connect"
    return [
        decide(post("/v1.47/containers/create", body=create), ctx),
        decide(post(connect, body={"Container": "app", "EndpointConfig": settings}), ctx),
        decide(post(connect, body={"Container": "app", "endpointconfig": settings}), ctx),
    ]


@pytest.mark.parametrize(
    ("settings", "rule"),
    [
        ({**DOCKER_ENDPOINT, "NetworkID": "deadbeef"}, "network"),
        ({"networkid": "deadbeef"}, "ambiguous-field"),
        ({"NetworkID": "", "networkID": "deadbeef"}, "ambiguous-field"),
        ({"NetworkName": "other"}, "unknown-field"),
        ("other", "malformed"),
        ([], "malformed"),
    ],
)
def test_endpoint_settings_that_name_a_network_are_refused(
    ctx: PolicyContext, settings: Any, rule: str
) -> None:
    for verdict in _endpoint_verdicts(settings, ctx):
        assert_denied(verdict, rule)


@pytest.mark.parametrize("settings", [None, {}, DOCKER_ENDPOINT, COMPOSE_ENDPOINT])
def test_endpoint_settings_the_clients_send_pass(ctx: PolicyContext, settings: Any) -> None:
    for verdict in _endpoint_verdicts(settings, ctx):
        assert isinstance(verdict, Allow)


# --- Build `dockerfile` ---


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ("../Dockerfile", "denied-build-parameter"),
        ("a/../../Dockerfile", "denied-build-parameter"),
        ("..", "denied-build-parameter"),
        ("/etc/Dockerfile", "denied-build-parameter"),
        ("..\\Dockerfile", "denied-build-parameter"),
        ("\\Dockerfile", "denied-build-parameter"),
        ('["../Containerfile"]', "denied-build-parameter"),
        ('["Containerfile","/etc/Containerfile"]', "denied-build-parameter"),
        ('["\\u002e\\u002e/Containerfile"]', "denied-build-parameter"),
        (' ["../Containerfile"]', "denied-build-parameter"),
        ('["Containerfile"', "malformed"),
        ("[1]", "malformed"),
    ],
)
@pytest.mark.parametrize("path", ["/v1.47/build", "/v5.2.0/libpod/build"])
@pytest.mark.parametrize("key", ["dockerfile", "DockerFile"])
def test_a_dockerfile_outside_the_context_is_refused(
    ctx: PolicyContext, path: str, key: str, value: str, rule: str
) -> None:
    assert_denied(decide(post(path, {key: [value]}), ctx), rule)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "Dockerfile",
        "./docker/Dockerfile.dev",
        ".dockerfile.0123456789",
        "docker/my..file",
        '["Containerfile"]',
        json.dumps(["Containerfile", "ci/Containerfile.test"]),
        "[]",
        "null",
    ],
)
def test_a_dockerfile_inside_the_context_passes(ctx: PolicyContext, value: str) -> None:
    for path in ("/v1.47/build", "/v5.2.0/libpod/build"):
        assert isinstance(decide(post(path, {"dockerfile": [value]}), ctx), Allow)
