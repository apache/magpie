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
"""The gateway-owned BuildKit builder: one rootless ``buildkitd`` per project.

BuildKit's own API (``POST /grpc``, ``/session``) is a gRPC stream the
gateway cannot inspect, so clients never get it. Instead the gateway runs
the builder itself, from arguments fixed in this module, and buildx reaches
it with its ``docker-container`` driver: ``docker exec <builder> buildctl
dial-stdio``, through the gateway's ordinary exec path. Everything the
builder may do is decided here, not by the client:

* the image is pinned by digest and runs rootless (uid 1000 inside a user
  namespace), never ``--privileged`` and with no added capability;
* ``buildkitd`` reads a configuration written by the container's own fixed
  entrypoint, which grants no insecure entitlement (``network.host``,
  ``security.insecure``, ``device``) and by default accepts only the
  official Dockerfile frontend in a ``# syntax=`` line (a default, not a
  boundary: see ``BUILDKITD_TOML``);
* there is no host bind mount and no published port; build state lives in a
  named volume carrying the project label;
* the container is recreated, never reused, each time the gateway starts it,
  so the configuration is always the one written here.

Rootless ``buildkitd`` needs the relaxed seccomp, AppArmor and system-path
profiles BuildKit documents for running it unprivileged (see
``_BUILDER_SECURITY_OPT`` for what that costs). Clients stay refused those
options on every container they create; only the container this module
launches carries them, and clients cannot act on it beyond ``inspect``,
``logs`` and the one exec (``builder_action_deny``).

Identity: the gateway trusts only the container ID it created itself in
this process. Labels are not proof -- a client image can carry any label,
and containers inherit their image's labels -- so they are used only to
*restrict*: anything that looks like a managed builder gets the narrow rule
set, whatever its origin. Clients are refused the reserved names and the
reserved label keys outright, so nothing they create through the gateway
can stand in for the builder.
"""

import asyncio
import contextlib
import hashlib
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import quote

from .canonical import Deny
from .labels import LABEL_KEY

log = logging.getLogger("container-gateway")

#: moby/buildkit v0.35.1-rootless, pinned by its multi-platform index digest.
BUILDKIT_IMAGE = (
    "docker.io/moby/buildkit@sha256:7d02292556e66feea6d2d89b7ec143503b57e4f59a4efc6b7ece8547e4d3e5be"
)
BUILDKIT_IMAGE_TAG = "v0.35.1-rootless"

#: Labels only the gateway may set. ``LABEL_KEY`` itself is always
#: overwritten with the project slug, so a client value for it is harmless.
RESERVED_LABEL_PREFIX = "org.apache.magpie."
MANAGED_LABEL_KEY = "org.apache.magpie.managed"
MANAGED_LABEL_VALUE = "buildkitd"

#: Every managed builder's node name starts with this, whatever the
#: project; the container and its state volume follow buildx's own naming
#: (``buildx_buildkit_<node>`` and ``buildx_buildkit_<node>_state``), so
#: buildx's ``docker-container`` driver finds the container by name.
NODE_PREFIX = "magpie-"
CONTAINER_PREFIX = f"buildx_buildkit_{NODE_PREFIX}"

#: The one command a client may exec in the builder: buildx's transport.
DIAL_STDIO = ("buildctl", "dial-stdio")

#: Where the rootless image keeps its state (its own ``VOLUME``).
STATE_DIR = "/home/user/.local/share/buildkit"

# Written by the container's entrypoint to a path inside the container,
# never read from the host. `insecure-entitlements = []` keeps every
# entitlement a build could ask for (`RUN --network=host`,
# `RUN --security=insecure`, devices) refused.
# `allowedRepositories` is a default, not a boundary: it refuses a
# `# syntax=` line naming any frontend but the official Dockerfile one, so a
# Dockerfile cannot pick its own frontend, but a client can still run
# another. BuildKit's gateway frontend checks the `source` option against
# the list before it resolves named contexts (frontend/gateway/gateway.go,
# Solve: checkSourceIsAllowed, then dc.NamedContext(source, ...)), so
# `--build-context docker/dockerfile=docker-image://other/frontend` swaps
# in another image under an allowed name. BuildKit has no setting that
# closes this. It gives the client nothing new: a frontend runs as a
# container under buildkitd's executor with the same isolation as a RUN
# step (uid 1000 in the user namespace, BuildKit's default seccomp
# profile, no entitlement), and the build API it talks to is the one the
# client already holds. Kept because it still stops a Dockerfile from
# choosing a frontend on its own.
BUILDKITD_TOML = """\
insecure-entitlements = []

[worker.oci]
  enabled = true

[worker.containerd]
  enabled = false

[frontend."dockerfile.v0"]
  enabled = true

[frontend."gateway.v0"]
  enabled = true
  allowedRepositories = ["docker/dockerfile", "docker.io/docker/dockerfile"]
"""

_CONFIG_PATH = "/tmp/magpie-buildkitd/buildkitd.toml"

ENTRYPOINT_SCRIPT = (
    "set -eu; umask 077; mkdir -p /tmp/magpie-buildkitd; "
    f"cat > {_CONFIG_PATH} <<'MAGPIE_EOF'\n{BUILDKITD_TOML}MAGPIE_EOF\n"
    f"exec rootlesskit buildkitd --config={_CONFIG_PATH}"
)

# The set BuildKit's docs/rootless.md gives for rootless buildkitd without
# --privileged:
#   seccomp=unconfined     -- rootlesskit and runc need unshare(2) and mount(2);
#   apparmor=unconfined    -- the default profile forbids those filesystem
#                             mounts (it matters only on AppArmor hosts);
#   systempaths=unconfined -- each RUN step gets its own /proc, which the
#                             masked /proc paths would prevent.
# The Engine API has no SecurityOpt for systempaths: the docker CLI turns
# `--security-opt systempaths=unconfined` into HostConfig.MaskedPaths = [] and
# ReadonlyPaths = [] before it calls the API (cli/command/container/opts.go,
# parseSystemPaths), and the daemon refuses the option itself ("invalid
# --security-opt"). So the builder sends those two empty lists
# (_UNMASKED_PATHS). Podman's compat create ignores both fields but passes
# SecurityOpt to its own parser, which does accept systempaths=unconfined
# (pkg/specgenutil), so a Podman backend gets that option as well.
# A Podman machine also enforces SELinux, and the container_t policy refuses
# the nested /proc mount every RUN step needs ("can't mount proc on /proc:
# Permission denied", with the three options above in place), so a Podman
# backend also gets label=disable: the builder runs unconfined by SELinux,
# as a --privileged buildx builder would. Docker Desktop has no SELinux.
# What the builder keeps: never --privileged, no added capability, no host
# bind, device or port, buildkitd as uid 1000 inside a user namespace, and
# no entitlement granted (BUILDKITD_TOML). Each RUN step still runs under
# BuildKit's default seccomp profile: buildkitd's executor
# (executor/oci/spec_linux.go) applies it unless the security.insecure
# entitlement is granted, and none is.
# The cost: if buildkitd itself is compromised, it can make those syscalls
# against the backend VM's or host's kernel, which the gateway's other
# containers cannot. That is why the builder is off by default and only the
# operator turns it on. (buildx's own docker-container driver runs its
# builder --privileged.) Rejected: --oci-worker-no-process-sandbox, which
# lets RUN steps kill or ptrace buildkitd and still needs seccomp and
# AppArmor relaxed.
_BUILDER_SECURITY_OPT = ("seccomp=unconfined", "apparmor=unconfined")
_PODMAN_SECURITY_OPT = ("systempaths=unconfined", "label=disable")
_UNMASKED_PATHS = ("MaskedPaths", "ReadonlyPaths")
_DAEMON_MESSAGE_LIMIT = 300
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def daemon_message(body: Any) -> str:
    """The ``message`` of a daemon error body, single-line and at most ~300 characters."""
    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str):
        return ""
    text = _CONTROL.sub(" ", message).strip()
    if len(text) > _DAEMON_MESSAGE_LIMIT:
        text = text[:_DAEMON_MESSAGE_LIMIT].rstrip() + "..."
    return text


def _failed(what: str, status: int | None, body: Any = None) -> str:
    """A start failure's reason, with the daemon's own message when it sent one; also logged."""
    message = daemon_message(body)
    reason = f"{what} ({status}): {message}" if message else f"{what} ({status})"
    log.warning("BuildKit builder: %s", reason)
    return reason


#: Default resource limits for the builder container (no CPU limit). The
#: operator may change them with --buildkit-memory / --buildkit-pids; a
#: client never can. MemorySwap always equals Memory: no swap on top.
BUILDER_MEMORY_BYTES = 4 * 1024**3
BUILDER_PIDS_LIMIT = 4096
MIN_BUILDER_MEMORY_BYTES = 512 * 1024**2
MIN_BUILDER_PIDS = 256
UNLIMITED_PIDS = -1  # PidsLimit's "no limit" on Docker and Podman alike
_UNLIMITED = ("0", "unlimited")
_SIZE = re.compile(r"([0-9]+)([kmg]?)", re.IGNORECASE)
_UNIT = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def host_memory_bytes() -> int | None:
    """This host's physical memory, or None when it cannot be read cheaply."""
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except ValueError, OSError, AttributeError:
        return None
    return total if total > 0 else None


def parse_memory(text: str, host_memory: int | None = None) -> int | None:
    """A ``--buildkit-memory`` value in bytes; None for ``0`` / ``unlimited``.

    A plain byte count or a k/m/g suffix in binary units, case-insensitive.
    At least 512 MiB; at most ``host_memory`` when it is known.
    """
    value = text.strip().lower()
    if value in _UNLIMITED:
        return None
    match = _SIZE.fullmatch(value)
    if match is None:
        raise ValueError(f"{text!r} is not a size: use bytes or a k/m/g suffix (e.g. 8g), or 0 / unlimited")
    size = int(match.group(1)) * _UNIT[match.group(2).lower()]
    if size < MIN_BUILDER_MEMORY_BYTES:
        raise ValueError(f"{text!r} is below the minimum of 512m")
    if host_memory is not None and size > host_memory:
        raise ValueError(f"{text!r} is more than this host's {host_memory} bytes of memory")
    return size


def parse_pids(text: str) -> int | None:
    """A ``--buildkit-pids`` value; None for ``0`` / ``unlimited``. At least 256."""
    value = text.strip().lower()
    if value in _UNLIMITED:
        return None
    if not value.isdigit() or not value.isascii():
        raise ValueError(f"{text!r} is not a process count: use a number, or 0 / unlimited")
    pids = int(value)
    if pids < MIN_BUILDER_PIDS:
        raise ValueError(f"{text!r} is below the minimum of {MIN_BUILDER_PIDS}")
    return pids


# Exec fields a client's dial-stdio exec may carry, each only at its zero
# value (the docker CLI sends every field of its ExecOptions struct).
_EXEC_ZERO_FIELDS = ("User", "WorkingDir", "DetachKeys", "Env", "ConsoleSize", "Privileged", "Tty")
_EXEC_ATTACH_FIELDS = ("AttachStdin", "AttachStdout", "AttachStderr")

#: Container actions a client may take on the managed builder; with
#: ``exec`` further limited to ``DIAL_STDIO``. Every other action -- start,
#: stop, kill, restart, remove, rename, update, attach, archive, export,
#: commit, ... -- is the gateway's alone.
BUILDER_CLIENT_ACTIONS = frozenset({"inspect", "exists", "logs", "exec"})

_READY_TIMEOUT = 60.0
_READY_POLL = 0.5
# Shutdown's name lookups for a builder whose create was cancelled: the
# daemon may still be finishing the create when the first one is answered.
_ORPHAN_LOOKUPS = 5
_ORPHAN_POLL = 0.5  # between lookups: about 2 s in all, well inside shutdown's budget
_PULL_TIMEOUT = 600.0

Call = Callable[[str, str, Any | None, float | None], Awaitable[tuple[int | None, Any]]]


def _digest(slug: str) -> str:
    return hashlib.sha256(slug.encode()).hexdigest()[:12]


def node_name(slug: str) -> str:
    """The buildx node name for this project's builder: ``magpie-<12 hex>``."""
    return f"{NODE_PREFIX}{_digest(slug)}"


def container_name(slug: str) -> str:
    return f"buildx_buildkit_{node_name(slug)}"


def volume_name(slug: str) -> str:
    return f"{container_name(slug)}_state"


def is_reserved_name(name: object) -> bool:
    """A name only the gateway may give a container or volume: any project's builder."""
    return isinstance(name, str) and name.lstrip("/").casefold().startswith(CONTAINER_PREFIX.casefold())


def _label_keys(labels: object) -> list[str]:
    if isinstance(labels, Mapping):
        return [str(k) for k in labels]
    if isinstance(labels, list):
        return [str(item).split("=", 1)[0] for item in labels]
    return []


def reserved_label_deny(labels: object) -> Deny | None:
    """Refuse a client label under ``org.apache.magpie.`` other than the project label."""
    for key in _label_keys(labels):
        folded = key.strip().casefold()
        if folded.startswith(RESERVED_LABEL_PREFIX) and folded != LABEL_KEY:
            return Deny(f"reserved-label: {key} is set by the gateway only")
    return None


def reserved_name_deny(name: object, what: str) -> Deny | None:
    if is_reserved_name(name):
        return Deny(f"managed-builder: {what} name {name} is reserved for the gateway's BuildKit builder")
    return None


def looks_like_builder(info: Any, known_ids: frozenset[str] = frozenset()) -> bool:
    """Whether an inspect payload is, or claims to be, a managed builder.

    Deliberately broad: it only ever narrows what a client may do, so a
    client container that merely *claims* the label gets the narrow rules
    too, and nothing is widened on its say-so.
    """
    if not isinstance(info, dict):
        return False
    ident = info.get("Id") or info.get("ID")
    if isinstance(ident, str) and ident in known_ids:
        return True
    if is_reserved_name(info.get("Name")):
        return True
    config = info.get("Config")
    labels = config.get("Labels") if isinstance(config, dict) else None
    if labels is None:
        labels = info.get("Labels")
    return isinstance(labels, Mapping) and any(str(k).strip().casefold() == MANAGED_LABEL_KEY for k in labels)


def builder_action_deny(action: str, body: Any) -> Deny | None:
    """What a client may do to the managed builder: inspect, logs and ``buildctl dial-stdio``."""
    if action not in BUILDER_CLIENT_ACTIONS:
        return Deny(
            f"managed-builder: {action} is not available on the gateway's BuildKit builder; "
            "it accepts inspect, logs and buildctl dial-stdio only"
        )
    if action == "exec":
        return builder_exec_deny(body)
    return None


def builder_exec_deny(body: Any) -> Deny | None:
    """The exec body must be exactly buildx's ``buildctl dial-stdio``, every other field at zero."""
    refused = Deny("managed-builder: only `buildctl dial-stdio` may run in the gateway's BuildKit builder")
    if not isinstance(body, dict):
        return refused
    cmd = body.get("Cmd")
    if not isinstance(cmd, list) or tuple(cmd) != DIAL_STDIO:
        return refused
    for key, value in body.items():
        if key == "Cmd":
            continue
        if key in _EXEC_ATTACH_FIELDS:
            if not isinstance(value, bool):
                return refused
            continue
        if key in _EXEC_ZERO_FIELDS:
            if value in (None, "", False, []):
                continue
            return Deny(
                f"managed-builder: {key} is not accepted on an exec into the gateway's BuildKit builder"
            )
        return refused
    return None


def create_body(
    slug: str,
    proxy_env: Mapping[str, str] | None,
    *,
    memory: int | None = BUILDER_MEMORY_BYTES,
    pids: int | None = BUILDER_PIDS_LIMIT,
    backend_kind: str = "docker",
) -> dict[str, Any]:
    """The builder's create body: fixed here or set by the operator, nothing from a client.

    ``memory`` of None leaves Memory / MemorySwap unset: unlimited on both
    daemons (Docker reads 0 as no limit; Podman's compat create sets a
    memory limit only for a value above 0 and has no default).
    ``pids`` of None sends ``PidsLimit: -1``, unlimited on both (the
    Engine API: "Set 0 or -1 for unlimited"). Leaving it out would not do:
    Podman then applies its containers.conf default (2048), below this
    module's own default (InitResourceLimits, pkg/specgen).
    ``backend_kind`` "podman" adds ``systempaths=unconfined``, which Podman's
    compat API reads in place of the two empty path lists, and
    ``label=disable``, without which SELinux refuses each RUN step's /proc.
    """
    labels = {LABEL_KEY: slug, MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE}
    security_opt = list(_BUILDER_SECURITY_OPT)
    if backend_kind == "podman":
        security_opt.extend(_PODMAN_SECURITY_OPT)
    host: dict[str, Any] = {
        "SecurityOpt": security_opt,
        "Mounts": [{"Type": "volume", "Source": volume_name(slug), "Target": STATE_DIR}],
        "RestartPolicy": {"Name": "no"},
    }
    for field in _UNMASKED_PATHS:
        host[field] = []
    if memory is not None:
        host["Memory"] = memory
        host["MemorySwap"] = memory  # no swap on top of the memory limit
    host["PidsLimit"] = UNLIMITED_PIDS if pids is None else pids
    return {
        "Image": BUILDKIT_IMAGE,
        "Entrypoint": ["/bin/sh", "-c"],
        "Cmd": [ENTRYPOINT_SCRIPT],
        "Labels": labels,
        "Env": [f"{k}={v}" for k, v in sorted((proxy_env or {}).items())],
        "HostConfig": host,
    }


def _labels_of(info: Any) -> Mapping[str, Any]:
    if not isinstance(info, dict):
        return {}
    config = info.get("Config")
    labels = config.get("Labels") if isinstance(config, dict) else info.get("Labels")
    return labels if isinstance(labels, Mapping) else {}


def _gateway_made(info: Any, slug: str) -> bool:
    """Carries both labels a gateway for this project gives its builder resources."""
    labels = _labels_of(info)
    return labels.get(LABEL_KEY) == slug and labels.get(MANAGED_LABEL_KEY) == MANAGED_LABEL_VALUE


def _ok(status: int | None) -> bool:
    return status is not None and 200 <= status < 300


class BuilderManager:
    """Starts, tracks and removes one project's builder on one backend.

    ``call`` is the relay's own JSON round trip to the backend (never a
    client request). One manager serves every relay that shares a backend,
    so the podman and docker sockets never race to create two builders.
    """

    def __init__(
        self,
        call: Call,
        slug: str,
        proxy_env: Mapping[str, str] | None,
        egress_mode: str,
        *,
        ready_timeout: float = _READY_TIMEOUT,
        ready_poll: float = _READY_POLL,
        orphan_poll: float = _ORPHAN_POLL,
        memory: int | None = BUILDER_MEMORY_BYTES,
        pids: int | None = BUILDER_PIDS_LIMIT,
        backend_kind: str = "docker",
    ) -> None:
        self.call = call
        self.backend_kind = backend_kind
        self.orphan_poll = orphan_poll
        self.memory = memory
        self.pids = pids
        self.slug = slug
        self.proxy_env = dict(proxy_env) if proxy_env else None
        self.egress_mode = egress_mode
        self.ready_timeout = ready_timeout
        self.ready_poll = ready_poll
        # The container this process created, from the moment the daemon
        # answered the create, so shutdown can remove it whatever state the
        # start reached; and the same ID once readiness was confirmed, the
        # only container a client may dial into.
        self.container_id: str | None = None
        self.ready_id: str | None = None
        # Builder containers whose removal the daemon has not confirmed
        # (anything but a 2xx or a 404): retried by the next ensure() and
        # by shutdown, and still recognised as builders meanwhile.
        self.unremoved: set[str] = set()
        # True while a create has been sent and not answered: a create whose
        # answer never arrived (cancelled by shutdown) can still have made
        # the container, so shutdown then also looks it up by its fixed name.
        # An answered create needs no lookup: its ID is recorded, or there
        # is no container.
        self._create_sent = False
        self._lock = asyncio.Lock()

    @property
    def name(self) -> str:
        return container_name(self.slug)

    def known_ids(self) -> frozenset[str]:
        """Every builder container this process created: recognised as a builder, ready or not."""
        return frozenset(i for i in (self.container_id, self.ready_id, *self.unremoved) if i)

    def holds_builder(self) -> bool:
        """Whether a builder exists or is being started: from ensure()'s first step to its last."""
        return self._lock.locked() or bool(self.known_ids())

    @property
    def lock(self) -> asyncio.Lock:
        """Held by ensure() for a whole start, and by a volume prune until its answer is back."""
        return self._lock

    def dialable(self, ident: object) -> bool:
        """Whether a client may run ``buildctl dial-stdio`` in the container ``ident``.

        Only the container this process created and saw become ready, and
        never under ``--egress require``: a builder left behind by an earlier
        gateway, or one whose start did not finish, is not reachable however
        it is named or labelled.
        """
        return (
            self.egress_mode != "require"
            and self.ready_id is not None
            and isinstance(ident, str)
            and ident == self.ready_id
        )

    async def ensure(self) -> str | None:
        """Make sure the builder runs; ``None`` on success, else why not."""
        async with self._lock:
            if self.egress_mode == "require":
                # Build steps run on the builder's network and the gateway
                # cannot put the proxy into a gRPC session, so a build
                # could not be held to --egress require.
                return "BuildKit build steps cannot be held to the egress proxy under --egress require"
            if self.ready_id is not None:
                state = await self._state(self.ready_id)
                if state == "running":
                    return None
                if state == "unknown":
                    # A timeout, a 5xx or a malformed answer says nothing
                    # about the builder: leave a healthy one alone.
                    return "the builder's state could not be checked; try again"
            self.ready_id = None
            stale, self.container_id = self.container_id, None
            if stale is not None:
                self.unremoved.add(stale)
            for ident in sorted(self.unremoved):
                await self._remove(ident)
            if self.unremoved:
                return "a previous builder container could not be removed yet"
            return await self._start_fresh()

    async def _state(self, ident: str) -> str:
        """``running``, ``gone`` (a 404, or a valid answer saying it is not running) or ``unknown``."""
        status, info = await self.call("GET", f"/containers/{quote(ident, safe='')}/json", None, None)
        if status == 404:
            return "gone"
        if not _ok(status) or not isinstance(info, dict):
            return "unknown"
        state = info.get("State")
        running = state.get("Running") if isinstance(state, dict) else None
        if not isinstance(running, bool) or not _gateway_made(info, self.slug):
            return "unknown"
        return "running" if running else "gone"

    async def _start_fresh(self) -> str | None:
        name = quote(self.name, safe="")
        status, info = await self.call("GET", f"/containers/{name}/json", None, None)
        if _ok(status):
            if not _gateway_made(info, self.slug):
                return f"a container named {self.name} exists that the gateway did not create"
            # Never reused: recreated so its configuration is the one written here.
            status, removed = await self.call("DELETE", f"/containers/{name}?force=true", None, None)
            if not _ok(status) and status != 404:
                return _failed("could not remove the previous builder", status, removed)
        elif status != 404:
            return _failed(f"could not inspect {self.name}", status, info)
        why = await self._volume()
        if why is not None:
            return why
        why = await self._image()
        if why is not None:
            return why
        body = create_body(
            self.slug, self.proxy_env, memory=self.memory, pids=self.pids, backend_kind=self.backend_kind
        )
        self._create_sent = True
        status, created = await self.call("POST", f"/containers/create?name={name}", body, None)
        self._create_sent = False
        ident = created.get("Id") if isinstance(created, dict) else None
        if not _ok(status) or not isinstance(ident, str) or not ident:
            return _failed("could not create the builder", status, created)
        # Recorded before anything else is awaited: a start cancelled from
        # here on still leaves shutdown the ID to remove.
        self.container_id = ident
        status, started = await self.call("POST", f"/containers/{quote(ident, safe='')}/start", None, None)
        if not _ok(status) and status != 304:
            await self._discard(ident)
            return _failed("could not start the builder", status, started)
        if not await self._ready(ident):
            log.warning("BuildKit builder %s did not answer within %.0fs", self.name, self.ready_timeout)
            await self._discard(ident)
            return "the builder did not become ready"
        self.ready_id = ident
        log.info("BuildKit builder %s started (%s)", self.name, ident[:12])
        return None

    async def _discard(self, ident: str) -> None:
        """Remove a builder whose start did not complete, so the next ensure() starts afresh.

        A removal the daemon does not confirm keeps the ID in ``unremoved``
        for the next ensure() and for shutdown to retry.
        """
        if self.container_id == ident:
            self.container_id = None
        await self._remove(ident)

    async def _volume(self) -> str | None:
        vol = volume_name(self.slug)
        status, info = await self.call("GET", f"/volumes/{quote(vol, safe='')}", None, None)
        if _ok(status):
            return (
                None
                if _gateway_made(info, self.slug)
                else f"volume {vol} exists but the gateway did not create it"
            )
        if status != 404:
            return _failed(f"could not inspect volume {vol}", status, info)
        labels = {LABEL_KEY: self.slug, MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE}
        status, created = await self.call("POST", "/volumes/create", {"Name": vol, "Labels": labels}, None)
        if _ok(status) and _gateway_made(created, self.slug):
            return None
        return _failed(f"could not create volume {vol}", status, None if _ok(status) else created)

    async def _image(self) -> str | None:
        status, _ = await self.call("GET", f"/images/{BUILDKIT_IMAGE}/json", None, None)
        if _ok(status):
            return None
        status, pulled = await self.call(
            "POST", f"/images/create?fromImage={quote(BUILDKIT_IMAGE, safe='')}", None, _PULL_TIMEOUT
        )
        if not _ok(status):
            return _failed(f"could not pull {BUILDKIT_IMAGE}", status, pulled)
        status, info = await self.call("GET", f"/images/{BUILDKIT_IMAGE}/json", None, None)
        return (
            None
            if _ok(status)
            else _failed(f"{BUILDKIT_IMAGE} is not available after the pull", status, info)
        )

    async def _ready(self, ident: str) -> bool:
        """Poll ``buildctl debug workers`` (run by the gateway, detached) until it succeeds."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.ready_timeout
        target = quote(ident, safe="")
        probe = {"Cmd": ["buildctl", "debug", "workers"], "AttachStdout": False, "AttachStderr": False}
        while True:
            status, made = await self.call("POST", f"/containers/{target}/exec", probe, None)
            exec_id = made.get("Id") if isinstance(made, dict) else None
            if _ok(status) and isinstance(exec_id, str) and exec_id:
                eid = quote(exec_id, safe="")
                await self.call("POST", f"/exec/{eid}/start", {"Detach": True, "Tty": False}, None)
                while loop.time() < deadline:
                    status, info = await self.call("GET", f"/exec/{eid}/json", None, None)
                    if not _ok(status) or not isinstance(info, dict):
                        break
                    if info.get("Running") is False:
                        if info.get("ExitCode") == 0:
                            return True
                        break
                    await asyncio.sleep(self.ready_poll)
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(self.ready_poll)

    async def _remove(self, ident: str) -> bool:
        """Force-remove ``ident``; true once the daemon confirms it (a 2xx or a 404)."""
        self.unremoved.add(ident)
        status, _ = await self.call("DELETE", f"/containers/{quote(ident, safe='')}?force=true", None, None)
        if _ok(status) or status == 404:
            self.unremoved.discard(ident)
            return True
        log.warning("removing BuildKit builder container %s returned %s; will retry", ident[:12], status)
        return False

    async def _lookup_orphan(self) -> tuple[int | None, Any]:
        """Inspect the builder by name, retrying a 404 a bounded number of times."""
        target = f"/containers/{quote(self.name, safe='')}/json"
        status, info = await self.call("GET", target, None, None)
        for _ in range(_ORPHAN_LOOKUPS - 1):
            if status != 404:
                break
            await asyncio.sleep(self.orphan_poll)
            status, info = await self.call("GET", target, None, None)
        if status == 404:
            log.warning(
                "BuildKit builder %s was not found after a cancelled create; if it appears, "
                "remove it with `docker rm -f %s` (the next --buildkit gateway also removes it)",
                self.name,
                self.name,
            )
        return status, info

    async def shutdown(self) -> None:
        """Remove the builder this gateway created, whatever state its start reached.

        Not under the lock: the daemon cancels every handler, and with it any
        ensure() in flight, before calling this, and the ID is recorded as
        soon as the create is answered. The labelled state volume stays as
        build cache.
        """
        idents = sorted(self.known_ids())
        self.unremoved.update(idents)
        self.container_id = self.ready_id = None
        for ident in idents:
            with contextlib.suppress(Exception):
                if await self._remove(ident):
                    log.info("BuildKit builder %s removed", self.name)
        if self._create_sent:
            # A create cancelled before its answer: the container may exist
            # under the fixed name with no ID recorded, or may appear only
            # once the daemon finishes the create, so a 404 is retried a few
            # times. Removed only when it carries both of this project's
            # gateway labels. If it is still missing, a warning names it; a
            # later gateway's first ensure() removes such a labelled
            # same-named container anyway (_start_fresh).
            with contextlib.suppress(Exception):
                status, info = await self._lookup_orphan()
                ident = info.get("Id") if isinstance(info, dict) else None
                if (
                    _ok(status)
                    and _gateway_made(info, self.slug)
                    and isinstance(ident, str)
                    and ident
                    and ident not in idents
                ):
                    self.unremoved.add(ident)
                    if await self._remove(ident):
                        log.info("BuildKit builder %s removed", self.name)
