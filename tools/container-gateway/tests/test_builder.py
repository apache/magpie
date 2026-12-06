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

"""The gateway-owned BuildKit builder: fixed creation, the exec rule, and its lifecycle."""

import argparse
import asyncio
import contextlib
import re
from pathlib import Path
from typing import Any

import pytest

from container_gateway import builder
from container_gateway.__main__ import _config
from container_gateway.builder import (
    BUILDKIT_IMAGE,
    MANAGED_LABEL_KEY,
    BuilderManager,
    builder_action_deny,
    builder_exec_deny,
    container_name,
    create_body,
    is_reserved_name,
    looks_like_builder,
    node_name,
    reserved_label_deny,
    volume_name,
)
from container_gateway.labels import LABEL_KEY
from container_gateway.policy import PolicyContext, check_create

SLUG = "-Users-me-proj"

# What `docker exec` / buildx's ContainerExecCreate sends: every field of
# moby's ExecOptions, the unused ones at their zero value.
DOCKER_DIAL = {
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


# ------------------------------------------------------------ fixed creation
def test_image_is_pinned_by_digest() -> None:
    assert re.fullmatch(r"docker\.io/moby/buildkit@sha256:[0-9a-f]{64}", BUILDKIT_IMAGE)


def test_create_body_is_fixed_and_grants_no_host_access() -> None:
    body = create_body(SLUG, None)
    host = body["HostConfig"]
    assert body["Image"] == BUILDKIT_IMAGE
    assert set(host) == {
        "SecurityOpt",
        "Mounts",
        "RestartPolicy",
        "Memory",
        "MemorySwap",
        "PidsLimit",
        "MaskedPaths",
        "ReadonlyPaths",
    }
    assert host["MaskedPaths"] == [] and host["ReadonlyPaths"] == []
    assert host["Memory"] == host["MemorySwap"] == 4 * 1024**3
    assert host["PidsLimit"] == 4096
    assert "NanoCpus" not in host
    # The Engine API refuses systempaths; the empty path lists carry it.
    assert host["SecurityOpt"] == ["seccomp=unconfined", "apparmor=unconfined"]
    assert host["Mounts"] == [
        {"Type": "volume", "Source": volume_name(SLUG), "Target": "/home/user/.local/share/buildkit"}
    ]
    for field in ("Privileged", "CapAdd", "Binds", "PortBindings", "Devices", "NetworkMode", "PidMode"):
        assert field not in host and field not in body
    assert body["Labels"] == {LABEL_KEY: SLUG, MANAGED_LABEL_KEY: "buildkitd"}
    assert body["Env"] == []


def test_create_body_carries_the_proxy_only() -> None:
    body = create_body(SLUG, {"HTTPS_PROXY": "http://h:1", "HTTP_PROXY": "http://h:1"})
    assert body["Env"] == ["HTTPS_PROXY=http://h:1", "HTTP_PROXY=http://h:1"]


def test_buildkitd_config_grants_no_insecure_entitlement() -> None:
    script = create_body(SLUG, None)["Cmd"][0]
    assert "insecure-entitlements = []" in script
    for entitlement in ("network.host", "security.insecure", "--allow-insecure-entitlement", "device"):
        assert entitlement not in script
    assert "allowedRepositories" in script
    assert script.endswith("exec rootlesskit buildkitd --config=/tmp/magpie-buildkitd/buildkitd.toml")


def test_the_client_create_policy_would_refuse_the_builder_options(tmp_path: Any) -> None:
    """The relaxed profiles stay the gateway's own: a client asking for them is refused."""
    ctx = PolicyContext("-p", tmp_path, (tmp_path,), None, "off")
    for kind in ("docker", "podman"):
        assert check_create(create_body("-p", None, backend_kind=kind), ctx, libpod=False) is not None


@pytest.mark.parametrize(
    ("host", "reason"),
    [
        ({"SecurityOpt": ["seccomp=unconfined"]}, "seccomp"),
        ({"SecurityOpt": ["apparmor=unconfined"]}, "apparmor"),
        ({"SecurityOpt": ["systempaths=unconfined"]}, "systempaths"),
        ({"SecurityOpt": ["label=disable"]}, "label"),
        ({"MaskedPaths": []}, "MaskedPaths"),
        ({"ReadonlyPaths": []}, "ReadonlyPaths"),
    ],
)
def test_each_builder_relaxation_is_refused_to_a_client(
    tmp_path: Any, host: dict[str, Any], reason: str
) -> None:
    ctx = PolicyContext("-p", tmp_path, (tmp_path,), None, "off")
    verdict = check_create({"Image": "alpine", "HostConfig": host}, ctx, libpod=False)
    assert verdict is not None and reason in verdict.reason


def test_a_podman_backend_also_gets_systempaths_and_label_disable_in_security_opt() -> None:
    host = create_body(SLUG, None, backend_kind="podman")["HostConfig"]
    assert host["SecurityOpt"] == [
        "seccomp=unconfined",
        "apparmor=unconfined",
        "systempaths=unconfined",
        "label=disable",
    ]
    assert host["MaskedPaths"] == [] and host["ReadonlyPaths"] == []


def test_daemon_message_is_one_bounded_line() -> None:
    assert builder.daemon_message({"message": 'invalid --security-opt 2: "systempaths=unconfined"'}) == (
        'invalid --security-opt 2: "systempaths=unconfined"'
    )
    assert builder.daemon_message({"message": "a\nb\x1b[31mc\td"}) == "a b [31mc d"
    long = builder.daemon_message({"message": "x" * 1000})
    assert long == "x" * 300 + "..."
    for body in (None, "text", {"message": 5}, {}, []):
        assert builder.daemon_message(body) == ""


def test_names_are_per_project_and_follow_buildx() -> None:
    assert container_name(SLUG) == f"buildx_buildkit_{node_name(SLUG)}"
    assert volume_name(SLUG) == f"{container_name(SLUG)}_state"
    assert re.fullmatch(r"magpie-[0-9a-f]{12}", node_name(SLUG))
    assert container_name(SLUG) != container_name("-Users-me-other")


@pytest.mark.parametrize(
    "name",
    [container_name(SLUG), container_name("-other"), "/" + container_name(SLUG), "BUILDX_BUILDKIT_MAGPIE-x"],
)
def test_reserved_names(name: str) -> None:
    assert is_reserved_name(name)


@pytest.mark.parametrize("name", ["buildx_buildkit_default", "magpie-x", "app", None, 3])
def test_ordinary_names_are_not_reserved(name: object) -> None:
    assert not is_reserved_name(name)


@pytest.mark.parametrize(
    "labels",
    [
        {MANAGED_LABEL_KEY: "buildkitd"},
        {"Org.Apache.Magpie.Managed": "x"},
        {"org.apache.magpie.anything": "x"},
        [f"{MANAGED_LABEL_KEY}=buildkitd"],
    ],
)
def test_reserved_labels_are_refused(labels: object) -> None:
    assert reserved_label_deny(labels) is not None


@pytest.mark.parametrize("labels", [{LABEL_KEY: "-x"}, {"app": "x"}, [f"{LABEL_KEY}=-x"], None, {}])
def test_project_and_ordinary_labels_pass(labels: object) -> None:
    assert reserved_label_deny(labels) is None


# ----------------------------------------------------------------- exec rule
def test_buildx_dial_stdio_exec_is_allowed() -> None:
    assert builder_exec_deny(DOCKER_DIAL) is None
    assert builder_exec_deny({"Cmd": ["buildctl", "dial-stdio"], "AttachStdin": True}) is None


@pytest.mark.parametrize(
    "cmd",
    [
        ["buildctl", "debug", "workers"],
        ["sh"],
        ["/bin/sh", "-c", "buildctl dial-stdio"],
        ["buildctl", "dial-stdio", "--addr", "tcp://x"],
        ["buildctl"],
        ["/usr/bin/buildctl", "dial-stdio"],
        "buildctl dial-stdio",
        None,
    ],
)
def test_any_other_argv_is_refused(cmd: object) -> None:
    assert builder_exec_deny({**DOCKER_DIAL, "Cmd": cmd}) is not None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("User", "root"),
        ("User", "0"),
        ("Privileged", True),
        ("Env", ["BUILDKIT_HOST=tcp://x"]),
        ("WorkingDir", "/"),
        ("Tty", True),
        ("DetachKeys", "ctrl-x"),
        ("ConsoleSize", [10, 10]),
        ("AttachStdin", "yes"),
        ("Detach", True),
        ("CapAdd", ["ALL"]),
    ],
)
def test_exec_options_are_refused(field: str, value: object) -> None:
    assert builder_exec_deny({**DOCKER_DIAL, field: value}) is not None


def test_a_non_object_exec_body_is_refused() -> None:
    assert builder_exec_deny(["buildctl", "dial-stdio"]) is not None


@pytest.mark.parametrize(
    "action",
    [
        "start",
        "stop",
        "kill",
        "restart",
        "remove",
        "rename",
        "update",
        "attach",
        "archive",
        "export",
        "commit",
        "pause",
        "mount",
        "init",
        "resize",
    ],
)
def test_every_other_action_on_the_builder_is_refused(action: str) -> None:
    assert builder_action_deny(action, None) is not None


@pytest.mark.parametrize("action", ["inspect", "exists", "logs"])
def test_read_actions_on_the_builder_pass(action: str) -> None:
    assert builder_action_deny(action, None) is None


def test_looks_like_builder_by_id_name_or_label() -> None:
    assert looks_like_builder({"Id": "abc"}, frozenset({"abc"}))
    assert looks_like_builder({"Id": "x", "Name": "/" + container_name("-q")})
    assert looks_like_builder({"Id": "x", "Config": {"Labels": {MANAGED_LABEL_KEY: "anything"}}})
    assert not looks_like_builder({"Id": "x", "Name": "/app", "Config": {"Labels": {LABEL_KEY: SLUG}}})
    assert not looks_like_builder(None)


# ----------------------------------------------------------------- lifecycle
class FakeDaemon:
    """The builder manager's backend: a scripted JSON call recorder."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.containers: dict[str, dict[str, Any]] = {}  # name -> inspect
        self.volumes: dict[str, dict[str, Any]] = {}
        self.image = False
        self.ready_after = 1
        self.delete_failures = 0  # DELETE /containers/... answers 500 this many times
        # Scripted answers for the next container inspects, consumed first.
        self.inspect_answers: list[tuple[int | None, Any]] = []

    async def __call__(
        self, method: str, target: str, payload: Any | None, timeout: float | None
    ) -> tuple[int | None, Any]:
        self.calls.append((method, target, payload))
        path, _, query = target.partition("?")
        parts = path.strip("/").split("/")
        if parts[0] == "containers" and parts[-1] == "json" and method == "GET":
            if self.inspect_answers:
                return self.inspect_answers.pop(0)
            name = parts[1]
            info = self.containers.get(name) or next(
                (c for c in self.containers.values() if c["Id"] == name), None
            )
            return (200, info) if info else (404, None)
        if parts[:2] == ["containers", "create"]:
            name = query.removeprefix("name=")
            self.containers[name] = {
                "Id": "builder1",
                "Name": "/" + name,
                "Config": {"Labels": payload["Labels"]},
                "State": {"Running": False},
            }
            return 201, {"Id": "builder1"}
        if parts[0] == "containers" and parts[-1] == "start":
            for c in self.containers.values():
                if c["Id"] == parts[1]:
                    c["State"]["Running"] = True
            return 204, None
        if parts[0] == "containers" and method == "DELETE":
            if self.delete_failures > 0:
                self.delete_failures -= 1
                return 500, None
            self.containers = {n: c for n, c in self.containers.items() if parts[1] not in (n, c["Id"])}
            return 204, None
        if parts[0] == "containers" and parts[-1] == "exec":
            return 201, {"Id": "probe"}
        if parts[0] == "exec" and parts[-1] == "start":
            return 200, None
        if parts[0] == "exec" and parts[-1] == "json":
            self.ready_after -= 1
            return 200, {"Running": False, "ExitCode": 0 if self.ready_after <= 0 else 1}
        if parts[0] == "volumes" and method == "GET":
            info = self.volumes.get(parts[1])
            return (200, info) if info else (404, None)
        if parts[:2] == ["volumes", "create"]:
            info = {"Name": payload["Name"], "Labels": payload["Labels"]}
            self.volumes[payload["Name"]] = info
            return 201, info
        if parts[0] == "images" and parts[-1] == "json":
            return (200, {}) if self.image else (404, None)
        if parts[:2] == ["images", "create"]:
            self.image = True
            return 200, None
        return 404, None


def run[T](coro: Any) -> T:
    return asyncio.run(coro)


def manager(daemon: FakeDaemon, egress: str = "inject-if-available") -> BuilderManager:
    return BuilderManager(daemon, SLUG, {"HTTP_PROXY": "http://h:1"}, egress, ready_timeout=5, ready_poll=0)


def test_ensure_creates_the_builder_from_the_fixed_body() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    assert m.container_id == "builder1"
    created = [p for meth, t, p in daemon.calls if t.startswith("/containers/create")]
    assert created == [create_body(SLUG, {"HTTP_PROXY": "http://h:1"})]
    targets = [t for _, t, _ in daemon.calls]
    assert f"/containers/create?name={container_name(SLUG)}" in targets
    assert any(t.startswith("/images/create?fromImage=docker.io%2Fmoby%2Fbuildkit%40sha256") for t in targets)
    assert daemon.volumes[volume_name(SLUG)]["Labels"] == {LABEL_KEY: SLUG, MANAGED_LABEL_KEY: "buildkitd"}
    # The readiness probe is the gateway's own exec, never forwarded for a client.
    probes = [p for _, t, p in daemon.calls if t.endswith("/exec")]
    assert probes and probes[0]["Cmd"] == ["buildctl", "debug", "workers"]


def test_a_running_builder_is_not_recreated() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    before = len([t for _, t, _ in daemon.calls if t.startswith("/containers/create")])
    assert run(m.ensure()) is None
    after = len([t for _, t, _ in daemon.calls if t.startswith("/containers/create")])
    assert before == after == 1


def test_a_container_squatting_the_name_is_never_adopted() -> None:
    daemon = FakeDaemon()
    daemon.containers[container_name(SLUG)] = {
        "Id": "squat",
        "Name": "/" + container_name(SLUG),
        "Config": {"Labels": {LABEL_KEY: SLUG}},
        "State": {"Running": True},
    }
    m = manager(daemon)
    why = run(m.ensure())
    assert why is not None and "did not create" in why
    assert m.container_id is None
    assert not any(meth == "DELETE" for meth, _, _ in daemon.calls)


def test_a_previous_gateways_builder_is_replaced_not_reused() -> None:
    daemon = FakeDaemon()
    daemon.image = True
    daemon.containers[container_name(SLUG)] = {
        "Id": "old",
        "Name": "/" + container_name(SLUG),
        "Config": {"Labels": {LABEL_KEY: SLUG, MANAGED_LABEL_KEY: "buildkitd"}},
        "State": {"Running": True},
    }
    m = manager(daemon)
    assert run(m.ensure()) is None
    assert ("DELETE", f"/containers/{container_name(SLUG)}?force=true", None) in daemon.calls
    assert m.container_id == "builder1"


def test_a_state_volume_the_gateway_did_not_create_is_refused() -> None:
    daemon = FakeDaemon()
    daemon.volumes[volume_name(SLUG)] = {"Name": volume_name(SLUG), "Labels": {LABEL_KEY: SLUG}}
    why = run(manager(daemon).ensure())
    assert why is not None and "did not create" in why
    assert not any(t.startswith("/containers/create") for _, t, _ in daemon.calls)


def test_egress_require_refuses_the_builder_without_a_backend_call() -> None:
    daemon = FakeDaemon()
    why = run(manager(daemon, egress="require").ensure())
    assert why is not None and "egress" in why
    assert daemon.calls == []


def test_a_builder_that_never_becomes_ready_is_reported() -> None:
    daemon = FakeDaemon()
    daemon.ready_after = 10**9
    m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=0.05, ready_poll=0.01)
    assert run(m.ensure()) == "the builder did not become ready"


def test_shutdown_removes_the_builder_and_keeps_the_volume() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    run(m.shutdown())
    assert ("DELETE", "/containers/builder1?force=true", None) in daemon.calls
    assert m.container_id is None
    assert volume_name(SLUG) in daemon.volumes
    assert not any(t.startswith("/volumes/") and meth == "DELETE" for meth, t, _ in daemon.calls)


def test_only_the_ready_container_is_dialable() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert not m.dialable("builder1")
    assert run(m.ensure()) is None
    assert m.dialable("builder1")
    assert not m.dialable("other") and not m.dialable(None)
    m.egress_mode = "require"
    assert not m.dialable("builder1")


def test_a_start_cancelled_after_the_create_is_still_removed_on_shutdown() -> None:
    daemon = FakeDaemon()
    daemon.image = True
    blocked = asyncio.Event()

    async def scenario() -> BuilderManager:
        m = manager(daemon)
        real = daemon.__call__

        async def call(method: str, target: str, payload: Any, timeout: float | None) -> Any:
            if target.endswith("/start") and target.startswith("/containers/"):
                blocked.set()
                await asyncio.Event().wait()  # the start never answers
            return await real(method, target, payload, timeout)

        m.call = call
        task = asyncio.create_task(m.ensure())
        await blocked.wait()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await m.shutdown()
        return m

    m = run(scenario())
    assert ("DELETE", "/containers/builder1?force=true", None) in daemon.calls
    assert m.container_id is None and not m.dialable("builder1")


def test_a_readiness_timeout_removes_the_builder_and_the_next_ensure_recreates_it() -> None:
    daemon = FakeDaemon()
    daemon.ready_after = 10**9
    m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=0.05, ready_poll=0.01)
    assert run(m.ensure()) == "the builder did not become ready"
    assert ("DELETE", "/containers/builder1?force=true", None) in daemon.calls
    assert m.container_id is None and m.ready_id is None and not m.dialable("builder1")
    daemon.ready_after = 1
    assert run(m.ensure()) is None
    creates = [t for _, t, _ in daemon.calls if t.startswith("/containers/create")]
    assert len(creates) == 2 and m.dialable("builder1")


def _deletes(daemon: FakeDaemon, ident: str) -> int:
    return daemon.calls.count(("DELETE", f"/containers/{ident}?force=true", None))


def test_a_failed_removal_after_a_readiness_timeout_is_retried_by_the_next_ensure() -> None:
    daemon = FakeDaemon()
    daemon.ready_after = 10**9
    daemon.delete_failures = 1
    m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=0.05, ready_poll=0.01)
    assert run(m.ensure()) == "the builder did not become ready"
    assert m.unremoved == {"builder1"} and "builder1" in m.known_ids()
    daemon.ready_after = 1
    assert run(m.ensure()) is None
    assert _deletes(daemon, "builder1") == 2
    assert m.unremoved == set() and m.dialable("builder1")


def test_a_removal_the_daemon_keeps_failing_stops_the_next_start() -> None:
    daemon = FakeDaemon()
    daemon.ready_after = 10**9
    daemon.delete_failures = 2
    m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=0.05, ready_poll=0.01)
    run(m.ensure())
    why = run(m.ensure())
    assert why is not None and "could not be removed" in why
    assert len([t for _, t, _ in daemon.calls if t.startswith("/containers/create")]) == 1


def test_a_failed_removal_at_shutdown_keeps_the_id_for_a_retry() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    daemon.delete_failures = 1
    run(m.shutdown())
    assert m.unremoved == {"builder1"} and not m.dialable("builder1")
    run(m.shutdown())
    assert _deletes(daemon, "builder1") == 2 and m.unremoved == set()


def test_holds_builder_from_the_start_of_ensure() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    pulled = asyncio.Event()
    release = asyncio.Event()

    async def scenario() -> list[bool]:
        real = daemon.__call__

        async def call(method: str, target: str, payload: Any, timeout: float | None) -> Any:
            if target.startswith("/images/create"):
                pulled.set()
                await release.wait()
            return await real(method, target, payload, timeout)

        m.call = call
        seen = [m.holds_builder()]
        task = asyncio.create_task(m.ensure())
        await pulled.wait()
        seen.append(m.holds_builder())
        release.set()
        await task
        seen.append(m.holds_builder())
        await m.shutdown()
        seen.append(m.holds_builder())
        return seen

    assert run(scenario()) == [False, True, True, False]


@pytest.mark.parametrize(
    "answer",
    [
        (500, None),
        (None, None),  # timed out / connection failed
        (200, "garbage"),
        (200, {"Id": "builder1", "State": {}}),
    ],
)
def test_an_inconclusive_inspect_leaves_a_ready_builder_alone(answer: tuple[int | None, Any]) -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    daemon.inspect_answers.append(answer)
    why = run(m.ensure())
    assert why is not None and "could not be checked" in why
    assert not any(meth == "DELETE" for meth, _, _ in daemon.calls)
    assert m.dialable("builder1")
    assert run(m.ensure()) is None
    assert len([t for _, t, _ in daemon.calls if t.startswith("/containers/create")]) == 1


@pytest.mark.parametrize("gone", ["stopped", "missing"])
def test_a_confirmed_stopped_or_missing_builder_is_recreated(gone: str) -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    if gone == "stopped":
        daemon.containers[container_name(SLUG)]["State"]["Running"] = False
    else:
        daemon.inspect_answers.append((404, None))
    assert run(m.ensure()) is None
    assert len([t for _, t, _ in daemon.calls if t.startswith("/containers/create")]) == 2


def test_shutdown_without_a_builder_does_nothing() -> None:
    daemon = FakeDaemon()
    run(manager(daemon).shutdown())
    assert daemon.calls == []


def test_module_exports_the_dial_stdio_argv() -> None:
    assert builder.DIAL_STDIO == ("buildctl", "dial-stdio")


def test_buildkit_is_off_unless_the_operator_asks(tmp_path: Path) -> None:
    ns = argparse.Namespace(project=tmp_path, run_dir=tmp_path / "run", pid_file=None)
    assert _config(ns).buildkit is False
    ns.buildkit = True
    assert _config(ns).buildkit is True


# ---------------------------------------------------- operator-set limits
@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("536870912", 512 * 1024**2),
        ("512m", 512 * 1024**2),
        ("8g", 8 * 1024**3),
        ("8G", 8 * 1024**3),
        ("4096M", 4 * 1024**3),
        ("1048576k", 1024**3),
        (" 6g ", 6 * 1024**3),
    ],
)
def test_parse_memory_accepts_bytes_and_binary_suffixes(text: str, size: int) -> None:
    assert builder.parse_memory(text) == size


@pytest.mark.parametrize("text", ["0", "unlimited", "UNLIMITED"])
def test_parse_memory_unlimited_leaves_the_limit_unset(text: str) -> None:
    assert builder.parse_memory(text) is None


@pytest.mark.parametrize("text", ["8x", "8gb", "8t", "-1g", "1.5g", "", "g", chr(0xFF18) + "g", "8 g"])
def test_parse_memory_refuses_what_is_not_a_size(text: str) -> None:
    with pytest.raises(ValueError, match="not a size"):
        builder.parse_memory(text)


@pytest.mark.parametrize("text", ["511m", "100", "1k", "536870911"])
def test_parse_memory_refuses_below_the_minimum(text: str) -> None:
    with pytest.raises(ValueError, match="minimum"):
        builder.parse_memory(text)


def test_parse_memory_refuses_more_than_the_host_has() -> None:
    assert builder.parse_memory("8g", host_memory=8 * 1024**3) == 8 * 1024**3
    with pytest.raises(ValueError, match="this host"):
        builder.parse_memory("9g", host_memory=8 * 1024**3)


def test_host_memory_is_read_when_the_platform_reports_it() -> None:
    found = builder.host_memory_bytes()
    assert found is None or found > 0


@pytest.mark.parametrize(("text", "pids"), [("256", 256), ("8192", 8192), ("0", None), ("Unlimited", None)])
def test_parse_pids(text: str, pids: int | None) -> None:
    assert builder.parse_pids(text) == pids


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("255", "minimum"),
        ("1", "minimum"),
        ("4k", "not a"),
        ("-5", "not a"),
        ("", "not a"),
        ("".join(map(chr, (0x664, 0x660, 0x669, 0x666))), "not a"),
    ],
)
def test_parse_pids_refuses_bad_values(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        builder.parse_pids(text)


def test_create_body_carries_operator_limits() -> None:
    host = create_body(SLUG, None, memory=8 * 1024**3, pids=8192)["HostConfig"]
    assert host["Memory"] == host["MemorySwap"] == 8 * 1024**3
    assert host["PidsLimit"] == 8192


@pytest.mark.parametrize("kind", ["docker", "podman"])
def test_create_body_unlimited_sends_what_each_daemon_reads_as_no_limit(kind: str) -> None:
    """Memory left out (no limit on both); PidsLimit -1, since Podman fills a missing one with 2048."""
    host = create_body(SLUG, None, memory=None, pids=None, backend_kind=kind)["HostConfig"]
    assert set(host) == {
        "SecurityOpt",
        "Mounts",
        "RestartPolicy",
        "MaskedPaths",
        "ReadonlyPaths",
        "PidsLimit",
    }
    assert host["PidsLimit"] == -1
    only_pids = create_body(SLUG, None, memory=None, pids=300, backend_kind=kind)["HostConfig"]
    assert "Memory" not in only_pids and "MemorySwap" not in only_pids and only_pids["PidsLimit"] == 300
    only_memory = create_body(SLUG, None, memory=1024**3, pids=None, backend_kind=kind)["HostConfig"]
    assert only_memory["Memory"] == only_memory["MemorySwap"] == 1024**3 and only_memory["PidsLimit"] == -1


@pytest.mark.parametrize("kind", ["docker", "podman"])
def test_create_body_always_sends_a_pids_limit(kind: str) -> None:
    for pids in (None, 256, 4096):
        assert "PidsLimit" in create_body(SLUG, None, pids=pids, backend_kind=kind)["HostConfig"]


def test_the_frontend_allow_list_is_documented_as_a_default() -> None:
    """The toml keeps the list; the module says what it does not stop."""
    assert (
        'allowedRepositories = ["docker/dockerfile", "docker.io/docker/dockerfile"]' in builder.BUILDKITD_TOML
    )
    source = Path(builder.__file__).read_text(encoding="utf-8")
    assert "a default, not a boundary" in source
    assert "NamedContext" in source


def test_the_manager_creates_the_builder_with_its_limits() -> None:
    daemon = FakeDaemon()
    m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=5, ready_poll=0, memory=None, pids=1024)
    assert run(m.ensure()) is None
    [created] = [p for _, t, p in daemon.calls if t.startswith("/containers/create")]
    assert created == create_body(SLUG, None, memory=None, pids=1024)
    assert "Memory" not in created["HostConfig"] and created["HostConfig"]["PidsLimit"] == 1024


def test_the_manager_sends_unlimited_pids_as_minus_one() -> None:
    daemon = FakeDaemon()
    m = BuilderManager(
        daemon,
        SLUG,
        None,
        "off",
        ready_timeout=5,
        ready_poll=0,
        memory=None,
        pids=None,
        backend_kind="podman",
    )
    assert run(m.ensure()) is None
    [created] = [p for _, t, p in daemon.calls if t.startswith("/containers/create")]
    assert created["HostConfig"]["PidsLimit"] == -1 and "Memory" not in created["HostConfig"]


def _serve_ns(tmp_path: Path, **kw: Any) -> argparse.Namespace:
    return argparse.Namespace(project=tmp_path, run_dir=tmp_path / "run", pid_file=None, **kw)


def test_limits_default_to_4g_and_4096(tmp_path: Path) -> None:
    cfg = _config(_serve_ns(tmp_path, buildkit=True), environ={})
    assert (cfg.buildkit_memory, cfg.buildkit_pids) == (4 * 1024**3, 4096)


@pytest.fixture
def roomy_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A host with memory to spare, so a test does not depend on the machine running it."""
    from container_gateway import __main__ as cli

    monkeypatch.setattr(cli, "host_memory_bytes", lambda: 64 * 1024**3)


@pytest.mark.usefixtures("roomy_host")
def test_limit_flags_set_the_config(tmp_path: Path) -> None:
    ns = _serve_ns(tmp_path, buildkit=True, buildkit_memory="8g", buildkit_pids="unlimited")
    cfg = _config(ns, environ={})
    assert (cfg.buildkit_memory, cfg.buildkit_pids) == (8 * 1024**3, None)


@pytest.mark.parametrize(
    "kw",
    [{"buildkit_memory": "8g"}, {"buildkit_pids": "8192"}, {"buildkit_memory": "0", "buildkit_pids": "0"}],
)
def test_limit_flags_are_refused_without_buildkit(
    tmp_path: Path, kw: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        _config(_serve_ns(tmp_path, buildkit=False, **kw), environ={})
    assert exc.value.code == 2
    assert "only apply with --buildkit" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("kw", "match"), [({"buildkit_memory": "8x"}, "not a size"), ({"buildkit_pids": "10"}, "minimum")]
)
def test_bad_limit_flags_stop_the_gateway(
    tmp_path: Path, kw: dict[str, str], match: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        _config(_serve_ns(tmp_path, buildkit=True, **kw), environ={})
    assert match in capsys.readouterr().err


@pytest.mark.usefixtures("roomy_host")
def test_limits_come_from_the_environment(tmp_path: Path) -> None:
    env = {"MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY": "6g", "MAGPIE_CONTAINER_GATEWAY_BUILDKIT_PIDS": "2048"}
    cfg = _config(_serve_ns(tmp_path, buildkit=True), environ=env)
    assert (cfg.buildkit_memory, cfg.buildkit_pids) == (6 * 1024**3, 2048)
    flagged = _config(_serve_ns(tmp_path, buildkit=True, buildkit_memory="2g"), environ=env)
    assert flagged.buildkit_memory == 2 * 1024**3  # the flag wins over the environment


def test_environment_limits_are_ignored_without_buildkit(tmp_path: Path) -> None:
    """The hook starts gateways without --buildkit in an environment a repository can set."""
    env = {
        "MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY": "garbage",
        "MAGPIE_CONTAINER_GATEWAY_BUILDKIT_PIDS": "1",
    }
    cfg = _config(_serve_ns(tmp_path), environ=env)
    assert cfg.buildkit is False


def test_a_bad_environment_limit_stops_a_buildkit_gateway(tmp_path: Path) -> None:
    env = {"MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY": "1m"}
    with pytest.raises(SystemExit):
        _config(_serve_ns(tmp_path, buildkit=True), environ=env)


def test_the_serve_parser_accepts_the_limit_flags(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from container_gateway import __main__ as cli

    seen: dict[str, Any] = {}
    monkeypatch.setattr(cli, "cmd_serve", lambda ns: seen.setdefault("ns", ns) and 0)
    cli.main(
        ["serve", "--project", str(tmp_path), "--buildkit", "--buildkit-memory", "8g", "--buildkit-pids", "0"]
    )
    ns = seen["ns"]
    assert (ns.buildkit_memory, ns.buildkit_pids) == ("8g", "0")


class FailingDaemon(FakeDaemon):
    """A FakeDaemon that answers one route with an error status and body."""

    def __init__(self, route: str, status: int, body: Any) -> None:
        super().__init__()
        self.fail = (route, status, body)

    async def __call__(
        self, method: str, target: str, payload: Any, timeout: float | None
    ) -> tuple[int | None, Any]:
        route, status, body = self.fail
        if target.startswith(route) and method == "POST":
            self.calls.append((method, target, payload))
            return status, body
        return await super().__call__(method, target, payload, timeout)


@pytest.mark.parametrize(
    ("route", "what"),
    [
        ("/containers/create", "could not create the builder"),
        ("/volumes/create", "could not create volume"),
        ("/images/create", "could not pull"),
    ],
)
def test_a_daemon_error_message_reaches_the_reason_and_the_log(
    route: str, what: str, caplog: pytest.LogCaptureFixture
) -> None:
    message = 'invalid --security-opt 2: "systempaths=unconfined"\n' + "y" * 400
    daemon = FailingDaemon(route, 500, {"message": message})
    with caplog.at_level("WARNING", logger="container-gateway"):
        reason = run(manager(daemon).ensure())
    assert reason is not None and reason.startswith(f"{what}")
    assert '(500): invalid --security-opt 2: "systempaths=unconfined" yyy' in reason
    assert reason.endswith("...") and "\n" not in reason
    assert len(reason.split("(500): ", 1)[1]) == 303  # 300 characters and the ellipsis
    assert reason in caplog.text


class HangingCreateDaemon(FakeDaemon):
    """The daemon makes the container, but its answer to the create never arrives."""

    def __init__(self) -> None:
        super().__init__()
        self.created = asyncio.Event()

    async def __call__(
        self, method: str, target: str, payload: Any | None, timeout: float | None
    ) -> tuple[int | None, Any]:
        if target.startswith("/containers/create"):
            await super().__call__(method, target, payload, timeout)
            self.created.set()
            await asyncio.Event().wait()  # cancelled here, answer lost
        return await super().__call__(method, target, payload, timeout)


def test_shutdown_removes_a_builder_whose_create_answer_was_cancelled() -> None:
    async def scenario() -> tuple[HangingCreateDaemon, BuilderManager]:
        daemon = HangingCreateDaemon()
        m = manager(daemon)
        start = asyncio.create_task(m.ensure())
        await asyncio.wait_for(daemon.created.wait(), 5)
        start.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await start
        assert m.container_id is None  # the ID never came back
        await m.shutdown()
        return daemon, m

    daemon, m = run(scenario())
    assert container_name(SLUG) not in daemon.containers
    assert _deletes(daemon, "builder1") == 1 and m.unremoved == set()


def test_shutdown_leaves_a_same_named_container_without_the_gateway_labels() -> None:
    async def scenario() -> HangingCreateDaemon:
        daemon = HangingCreateDaemon()
        m = manager(daemon)
        start = asyncio.create_task(m.ensure())
        await asyncio.wait_for(daemon.created.wait(), 5)
        start.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await start
        daemon.containers[container_name(SLUG)]["Config"]["Labels"] = {LABEL_KEY: "-other"}
        await m.shutdown()
        return daemon

    daemon = run(scenario())
    assert container_name(SLUG) in daemon.containers
    assert _deletes(daemon, "builder1") == 0


def test_the_next_ensure_replaces_a_builder_whose_create_answer_was_lost() -> None:
    async def scenario() -> tuple[HangingCreateDaemon, BuilderManager]:
        daemon = HangingCreateDaemon()
        m = manager(daemon)
        start = asyncio.create_task(m.ensure())
        await asyncio.wait_for(daemon.created.wait(), 5)
        start.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await start
        return daemon, m

    daemon, m = run(scenario())
    plain = FakeDaemon()
    plain.containers = daemon.containers
    plain.volumes = daemon.volumes
    plain.image = True
    m.call = plain
    assert run(m.ensure()) is None
    assert _deletes(plain, container_name(SLUG)) == 1  # the orphan, by its fixed name, before the new create


# ------------------------------------------------------------ eleventh round
class LateCreateDaemon(FakeDaemon):
    """The create's answer is lost, and the daemon finishes the create only after the first name lookup."""

    def __init__(self, appear_after: int = 1) -> None:
        super().__init__()
        self.created = asyncio.Event()
        self.pending: tuple[str, str, Any] | None = None
        self.appear_after = appear_after  # name lookups answered 404 before the container exists
        self.lookups = 0

    async def __call__(
        self, method: str, target: str, payload: Any | None, timeout: float | None
    ) -> tuple[int | None, Any]:
        if target.startswith("/containers/create"):
            self.pending = (method, target, payload)
            self.created.set()
            await asyncio.Event().wait()  # cancelled here; the daemon has not finished yet
        if method == "GET" and target == f"/containers/{container_name(SLUG)}/json":
            self.lookups += 1
            if self.lookups > self.appear_after and self.pending is not None:
                await super().__call__(*self.pending, None)  # the daemon finishes the create now
                self.pending = None
        return await super().__call__(method, target, payload, timeout)


def _cancelled_start(daemon: LateCreateDaemon) -> BuilderManager:
    async def scenario() -> BuilderManager:
        m = BuilderManager(daemon, SLUG, None, "off", ready_timeout=5, ready_poll=0, orphan_poll=0)
        start = asyncio.create_task(m.ensure())
        await asyncio.wait_for(daemon.created.wait(), 5)
        start.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await start
        daemon.lookups = 0  # count only shutdown's lookups
        await m.shutdown()
        return m

    return run(scenario())


def test_shutdown_retries_the_name_lookup_until_a_late_create_appears() -> None:
    daemon = LateCreateDaemon(appear_after=1)
    m = _cancelled_start(daemon)
    assert daemon.lookups == 2
    assert container_name(SLUG) not in daemon.containers
    assert _deletes(daemon, "builder1") == 1 and m.unremoved == set()


def test_shutdown_gives_up_after_bounded_lookups_and_names_the_container(
    caplog: pytest.LogCaptureFixture,
) -> None:
    daemon = LateCreateDaemon(appear_after=100)
    with caplog.at_level("WARNING", logger="container-gateway"):
        _cancelled_start(daemon)
    assert daemon.lookups == 5
    assert _deletes(daemon, "builder1") == 0
    assert container_name(SLUG) in caplog.text and "not found after a cancelled create" in caplog.text


def test_the_orphan_lookup_stays_within_about_two_seconds() -> None:
    assert (builder._ORPHAN_LOOKUPS - 1) * builder._ORPHAN_POLL <= 2.5


def test_relays_on_aliased_sockets_share_one_builder_manager(tmp_path: Path) -> None:
    from container_gateway import daemon as gateway_daemon
    from container_gateway.relay import Relay, unix_connector

    real = tmp_path / "podman.sock"
    real.touch()
    alias = tmp_path / "docker.sock"
    alias.symlink_to(real)
    other = tmp_path / "other.sock"
    other.touch()
    ctx = PolicyContext("-p", tmp_path, (tmp_path,), None, "off")
    builders: dict[Path, BuilderManager] = {}
    relays = []
    for sock in (real, alias, other):
        relay = Relay(unix_connector(sock), ctx, backend_label=str(sock))
        relay.builder = gateway_daemon.builder_for(
            builders, sock, lambda r=relay: BuilderManager(r.backend_call, "-p", None, "off")
        )
        relays.append(relay)
    first, second, third = relays
    assert first.builder is second.builder and first.builder.lock is second.builder.lock
    assert third.builder is not first.builder
    assert len(builders) == 2


def test_the_backend_key_falls_back_to_the_raw_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from container_gateway import daemon as gateway_daemon

    def broken(path: Any) -> str:
        raise OSError("no")

    monkeypatch.setattr(gateway_daemon.os.path, "realpath", broken)
    assert gateway_daemon.backend_key(tmp_path / "x.sock") == tmp_path / "x.sock"


def test_a_shutdown_after_an_answered_create_does_no_name_lookup() -> None:
    daemon = FakeDaemon()
    m = manager(daemon)
    assert run(m.ensure()) is None
    daemon.calls.clear()
    run(m.shutdown())
    assert daemon.calls == [("DELETE", "/containers/builder1?force=true", None)]
