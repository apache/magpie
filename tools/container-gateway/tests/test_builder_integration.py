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

"""The ``--buildkit`` builder end to end, against a real backend. Skipped otherwise.

Each gateway runs as a subprocess with ``--buildkit`` over its own short,
adopted temp project, so it binds its own sockets and its builder gets a
name of its own. The docker CLI and buildx are driven at the gateway's
``docker.sock``; ``BUILDX_CONFIG`` sits in the gateway's run directory, as
the README documents, so ``~/.docker/buildx`` is never touched. Checks that
must not go through the gateway (the builder is gone after the gateway
exits; cleanup) talk to the backend socket directly.

The first build pulls ``moby/buildkit`` and ``alpine``, so timeouts are
generous.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from container_gateway import backends
from container_gateway.builder import (
    BUILDER_MEMORY_BYTES,
    BUILDER_PIDS_LIMIT,
    container_name,
    node_name,
    volume_name,
)
from container_gateway.labels import project_slug

from .test_integration import (
    _check_socket_path_length,
    _exists,
    _short_project_dir,
    _wait_for_socket,
    backend_args,
    wanted_kinds,
)

pytestmark = pytest.mark.integration
SRC = Path(__file__).resolve().parents[1] / "src"

# A small base image pinned by digest (alpine 3.20, multi-platform index).
BASE = "docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc"
BUILD_TIMEOUT = 900
GIVEN_MEMORY = BUILDER_MEMORY_BYTES
GIVEN_PIDS = BUILDER_PIDS_LIMIT
CLI_TIMEOUT = 120


@dataclass
class Stack:
    project: Path
    kind: str  # the backend the gateway relays to: docker or podman
    docker: str
    backend_sock: Path
    gateway_sock: Path
    buildx_config: Path
    builder: str  # the buildx builder entry's name
    container: str  # the managed builder container
    volume: str
    proc: subprocess.Popen[bytes]
    images: list[str]

    def env(self) -> dict[str, str]:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DOCKER_CONTEXT", "BUILDX_BUILDER", "SSH_AUTH_SOCK")
        }
        env["DOCKER_HOST"] = f"unix://{self.gateway_sock}"
        env["BUILDX_CONFIG"] = str(self.buildx_config)
        env["BUILDKIT_PROGRESS"] = "plain"
        return env

    def docker_cli(self, *args: str, timeout: float = CLI_TIMEOUT) -> subprocess.CompletedProcess[str]:
        """The docker CLI through the gateway."""
        return subprocess.run(
            [self.docker, *args], capture_output=True, text=True, env=self.env(), timeout=timeout, check=False
        )

    def direct(self, *args: str) -> subprocess.CompletedProcess[str]:
        """The docker CLI straight at the backend socket, bypassing the gateway."""
        env = {k: v for k, v in os.environ.items() if k != "DOCKER_CONTEXT"}
        env["DOCKER_HOST"] = f"unix://{self.backend_sock}"
        return subprocess.run(
            [self.docker, *args], capture_output=True, text=True, env=env, timeout=CLI_TIMEOUT, check=False
        )


def _docker_side_backend() -> backends.Backend | None:
    """The backend the gateway's ``docker.sock`` relays to: docker when found, else podman."""
    found = backends.discover(platform.system(), os.environ, backends.default_runner, _exists, wanted_kinds())
    by_kind = {b.kind: b for b in found}
    return by_kind.get("docker") or by_kind.get("podman")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    """SIGTERM, with time for the gateway to remove its builder; a hard kill only as a last resort."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(90)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(10)


def _start(project: Path, kind: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "container_gateway",
            "serve",
            "--project",
            str(project),
            "--egress",
            "off",
            "--buildkit",
            # The defaults, passed explicitly: the inspect below checks the
            # limits the gateway was given.
            "--buildkit-memory",
            str(GIVEN_MEMORY),
            "--buildkit-pids",
            str(GIVEN_PIDS),
            "--backend-timeout",
            "120",
            *backend_args(kind),
        ],
        env={**os.environ, "PYTHONPATH": str(SRC)},
    )


def _cleanup(stack: Stack) -> None:
    """Remove everything a run may have left, whatever state it reached."""
    _stop(stack.proc)
    stack.direct("rm", "-f", stack.container)
    stack.direct("volume", "rm", "-f", stack.volume)
    for image in stack.images:
        stack.direct("image", "rm", "-f", image)
    shutil.rmtree(stack.project, ignore_errors=True)


def _make_stack() -> Stack:
    b = _docker_side_backend()
    docker = shutil.which("docker")
    if b is None or docker is None:
        pytest.skip("no podman/docker backend or no docker CLI on this host")
    probe = subprocess.run([docker, "buildx", "version"], capture_output=True, text=True, check=False)
    if probe.returncode != 0:
        pytest.skip(f"docker buildx is not usable here: {probe.stderr.strip()}")
    project = _short_project_dir()
    gateway_sock = _check_socket_path_length(project, "docker")
    slug = project_slug(project)
    stack = Stack(
        project=project,
        kind=b.kind,
        docker=docker,
        backend_sock=b.socket,
        gateway_sock=gateway_sock,
        buildx_config=gateway_sock.parent / "buildx",
        builder=f"magpie-it-{uuid.uuid4().hex[:8]}",
        container=container_name(slug),
        volume=volume_name(slug),
        proc=_start(project, b.kind),
        images=[],
    )
    if not _wait_for_socket(gateway_sock, attempts=100):
        _cleanup(stack)
        pytest.fail("gateway did not come up")
    created = stack.docker_cli(
        "buildx", "create", "--name", stack.builder, "--driver", "docker-container", "--node", node_name(slug)
    )
    if created.returncode != 0:
        _cleanup(stack)
        pytest.fail(f"buildx create failed: {created.stderr}")
    return stack


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    s = _make_stack()
    try:
        yield s
    finally:
        _cleanup(s)


def _build(stack: Stack, tmp_path: Path, dockerfile: str, *extra: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return stack.docker_cli(
        "buildx",
        "build",
        "--builder",
        stack.builder,
        "--progress=plain",
        *extra,
        str(tmp_path),
        timeout=BUILD_TIMEOUT,
    )


def test_a_buildkit_build_through_the_managed_builder_succeeds(stack: Stack, tmp_path: Path) -> None:
    """Also proves the pinned image pulls and buildkitd accepts its configuration."""
    tag = f"magpie-it-{uuid.uuid4().hex[:8]}:dev"
    stack.images.append(tag)
    done = _build(stack, tmp_path, f"FROM {BASE}\nRUN echo magpie-buildkit-ok\n", "--load", "-t", tag)
    assert done.returncode == 0, done.stdout + done.stderr
    assert stack.direct("image", "inspect", tag).returncode == 0
    rm = stack.docker_cli("image", "rm", tag)
    assert rm.returncode == 0, rm.stdout + rm.stderr
    assert stack.direct("image", "inspect", tag).returncode != 0


def test_the_builder_container_runs_with_the_fixed_settings(stack: Stack, tmp_path: Path) -> None:
    ready = _build(stack, tmp_path, f"FROM {BASE}\nRUN true\n")
    assert ready.returncode == 0, ready.stdout + ready.stderr
    done = stack.docker_cli("inspect", stack.container)
    assert done.returncode == 0, done.stderr
    [info] = json.loads(done.stdout)
    host = info["HostConfig"]
    if stack.kind == "docker":
        assert sorted(host.get("SecurityOpt") or []) == sorted(["seccomp=unconfined", "apparmor=unconfined"])
        # systempaths=unconfined, as the Engine API takes it.
        assert host.get("MaskedPaths") == []
        assert host.get("ReadonlyPaths") == []
    else:
        # Podman reports the options in its own spelling; the relaxations it
        # was given must be there, and the RUN-step test below proves /proc.
        opts = set(host.get("SecurityOpt") or [])
        assert {"seccomp=unconfined", "label=disable"} <= opts, opts
    assert host.get("Privileged") is False
    assert not host.get("CapAdd")
    assert host.get("Memory") == GIVEN_MEMORY
    assert host.get("MemorySwap") == GIVEN_MEMORY
    assert host.get("PidsLimit") == GIVEN_PIDS
    # Podman also reports the named state volume under Binds; nothing else may be there.
    assert all(b.split(":", 1)[0] == stack.volume for b in host.get("Binds") or []), host.get("Binds")
    assert all(m.get("Type") == "volume" for m in info.get("Mounts") or [])
    assert not host.get("PortBindings")


def test_a_run_step_keeps_the_default_seccomp_profile(stack: Stack, tmp_path: Path) -> None:
    done = _build(stack, tmp_path, f"FROM {BASE}\nRUN grep Seccomp: /proc/self/status\n", "--no-cache")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Seccomp:\t2" in done.stdout + done.stderr


def test_a_shell_exec_and_a_volume_prune_are_refused(stack: Stack, tmp_path: Path) -> None:
    ready = _build(stack, tmp_path, f"FROM {BASE}\nRUN true\n")
    assert ready.returncode == 0, ready.stdout + ready.stderr
    shell = stack.docker_cli("exec", stack.container, "sh", "-c", "true")
    assert shell.returncode != 0
    assert "managed-builder" in shell.stderr or "403" in shell.stderr, shell.stderr
    # The filter matches no real volume, so a broken guard could not delete the operator's
    # volumes; the gateway refuses a volume prune on its route, whatever the filters.
    prune = stack.docker_cli(
        "volume", "prune", "-f", "--filter", f"label=org.apache.magpie.test={stack.volume}"
    )
    assert prune.returncode != 0
    assert "managed-builder" in prune.stderr, prune.stderr
    assert stack.direct("volume", "inspect", stack.volume).returncode == 0


def test_the_builder_is_removed_when_the_gateway_exits(tmp_path: Path) -> None:
    """A gateway of its own, so stopping it does not affect the module's other tests."""
    s = _make_stack()
    try:
        ready = _build(s, tmp_path, f"FROM {BASE}\nRUN true\n")
        assert ready.returncode == 0, ready.stdout + ready.stderr
        assert s.direct("inspect", s.container).returncode == 0
        s.proc.terminate()
        assert s.proc.wait(90) is not None  # a clean exit on SIGTERM, not a kill
        gone = s.direct("inspect", s.container)
        assert gone.returncode != 0, gone.stdout
    finally:
        _cleanup(s)
