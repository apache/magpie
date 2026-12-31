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
"""Relay one client connection to the backend under the policy in decisions.py.

Two rules hold everywhere in this module:

*Nothing is forwarded that the policy has not seen.* Every path out of
``_one``/``_forward`` either returns before the backend connection is
opened, or forwards exactly the request ``decide()`` approved -- the start
line is rebuilt from the parsed method and ``Request.raw_target()``, never
copied from the client's own start line, so a target the policy read
differently than the daemon would cannot survive the trip.

*A failed label check on a by-name call never tells "no such resource"
from "another project's".* The client is inside the sandbox and the daemon is
root-equivalent on the host; one status for the first and another for the
second would turn the gateway into an existence oracle for every other
project's containers. Both get 403, except on an inspect of a container,
pod, volume or network, where both get 404: the docker CLI, compose and
buildx probe for a name with an inspect and carry on only when the answer
is 404 (an untyped ``docker inspect <image>`` asks for a container of that
name first). The same reasoning makes every indeterminate backend answer
(unreachable, unparsable, an error status) deny rather than pass: the
check fails closed, and with a 403 on every route, so that an outage never
reads as "not found".
"""

import asyncio
import contextlib
import functools
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .builder import BuilderManager, builder_action_deny, is_reserved_name, looks_like_builder, volume_name
from .canonical import dumps, loads
from .decisions import Allow, Request, decide
from .http import Head, HttpError, error_response, parse_request_line, pipe, pump, read_body, read_head
from .labels import LABEL_KEY, has_label, label_filter_value
from .ledger import (
    ImageLedger,
    LoadArchiveInspector,
    LoadResponseParser,
    is_immutable_image_id,
)
from .policy import (
    Deny,
    PolicyContext,
    check_container_binds,
    has_bind_mount,
    has_host_bind,
    inherits_restart,
    named_containers,
    named_networks,
    named_pods,
    named_volumes,
    restart_deny,
    restart_policy_set,
    restarts_itself,
)
from .routes import Family, Route, name_span
from .routes import route as route_of

log = logging.getLogger("container-gateway")

#: The version the relay's own libpod calls name: the first libpod v4 API,
#: which every Podman since 4.0 serves.
LIBPOD_API_VERSION = "v4.0.0"

# Actions whose request body is JSON the policy must see.
_BUFFERED_ACTIONS = frozenset(
    {
        "create",
        "exec",
        "exec_start",
        "exec_resize",
        "update",
        "rename",
        "connect",
        "disconnect",
        "pull",
        "commit",
        "wait",
    }
)

# The routes whose body is a tar stream, passed through after the URL checks
# and always declared as one. A body on any other route outside
# `_BUFFERED_ACTIONS` is read and dropped: no such call needs one, and the
# policy has not looked at it.
_STREAMED_ROUTES = frozenset(
    {(Family.BUILD, "build"), (Family.IMAGES, "load"), (Family.CONTAINERS, "archive")}
)
_STREAMED_CONTENT_TYPE = "application/x-tar"

# Content types under which a daemon reads request parameters from the body.
_FORM_CONTENT_TYPES = ("application/x-www-form-urlencoded", "multipart/")

# Actions that make the daemon mount a container's binds, or reach into their
# sources. podman's attach prepares a container that is not running.
_MOUNTING_ACTIONS = frozenset({"start", "restart", "init", "attach", "archive"})

_NOT_JSON_BODY = "malformed: a request body here must be JSON"
_FORM_BODY = "malformed: a request body here must be a tar archive, not form data"

# List responses the relay filters to the project label itself, on top of
# the label filter `decide()` puts in the query: a daemon that ignores a
# filter (both ignore it on `system/df`), or matches a second label value
# with OR, must not hand the client another project's resources. Images
# are shared across projects by design and are not filtered.
_FILTERED_LISTS = frozenset(
    {
        (Family.CONTAINERS, "list"),
        (Family.PODS, "list"),
        (Family.VOLUMES, "list"),
        (Family.NETWORKS, "list"),
        (Family.SYSTEM, "df"),
    }
)

# The largest list response the relay buffers to filter.
_LIST_LIMIT = 64 * 1024 * 1024

# A resource identifier read back out of a daemon inspect payload, before it
# is spliced into the forwarded request target. Digests (``sha256:...``) and
# fully-qualified image references are legal here; a path separator, a space
# or a percent sign is not -- those would change how the daemon parses the
# request line the gateway just rebuilt.
_IDENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@-]{0,254}")

# A volume / network name taken out of a create body, before it is spliced
# into an inspect URL. Narrower than `_IDENT_RE` (this one is entirely
# client-controlled, and `decide()` does not validate body-borne resource
# names the way it validates the request path).
_RESOURCE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")

# Hop-by-hop headers belong to the client <-> gateway connection and must
# not be copied onto the gateway <-> daemon one (RFC 7230 6.1). `Connection`
# is dropped too unless it names the upgrade the relay is about to hijack.
_HOP_BY_HOP = ("Keep-Alive", "TE", "Trailer", "Proxy-Authorization", "Proxy-Connection")

# How many interim (1xx) heads the relay will consume before deciding the
# backend is never going to produce a final one. A real daemon sends at
# most one 100 Continue; the cap keeps a misbehaving or hostile one from
# holding a client connection open indefinitely.
_MAX_INTERIM_HEADS = 8

Connector = Callable[[], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]
Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


def unix_connector(path: Path) -> Connector:
    """The production connector: a fresh unix-socket connection per backend call."""
    return functools.partial(asyncio.open_unix_connection, str(path))


class Relay:
    def __init__(
        self,
        connect: Connector,
        ctx: PolicyContext,
        *,
        backend_label: str = "",
        json_limit: int = 8 * 1024 * 1024,
        backend_timeout: float | None = None,
        builder: BuilderManager | None = None,
        ledger: ImageLedger | None = None,
    ) -> None:
        self.connect = connect
        # The gateway-owned BuildKit builder (``--buildkit``), or None when
        # it is off; shared by every relay on the same backend.
        self.builder = builder
        # Per-project ledger of image IDs loaded via ``POST /images/load``.
        self.ledger = ledger
        self.ctx = ctx
        self.backend_label = backend_label
        self.json_limit = json_limit
        # Bounds every short request/response round trip the relay makes on
        # its own behalf (label-check inspects, volume/network pre-creates)
        # and the connect + first response head of a forwarded request.
        # Streaming bodies and hijacked pipes are deliberately NOT bounded
        # by this: a long ``logs -f`` or an attached shell is legitimate.
        self.backend_timeout = backend_timeout

    # ------------------------------------------------------------ backend
    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if self.backend_timeout is None:
            return await self.connect()
        return await asyncio.wait_for(self.connect(), self.backend_timeout)

    async def _read_first_head(self, backend_reader: asyncio.StreamReader) -> Head | None:
        """Read the backend's first response head, bounded by ``backend_timeout``.

        Only the *first* head is bounded here -- a chatty backend sending
        several interim (1xx) heads before its final one is read by the
        unbounded loop in ``_exchange`` below, on the theory that a backend
        that answered at all within the timeout is unlikely to then stall
        indefinitely between interim heads.
        """
        if self.backend_timeout is None:
            return await read_head(backend_reader)
        return await asyncio.wait_for(read_head(backend_reader), self.backend_timeout)

    async def _request_json(
        self, method: str, target: str, payload: Any | None = None, timeout: float | None = None
    ) -> tuple[int | None, Any]:
        """One short JSON call the relay makes on its own behalf (never the client's).

        Returns ``(status, parsed body)``. ``status`` is ``None`` when the
        call could not be completed at all -- the connector refused, the
        response was unframable, the connection died mid-body, or the
        round trip timed out -- and the body is ``None`` when it was absent
        or not JSON. Every caller treats an unknown status as a failure,
        which is what makes a timeout here fail closed the same way a
        connection refusal does.
        """
        if target.startswith("/libpod/"):
            # Podman serves libpod endpoints only under a version prefix and
            # answers an unversioned /libpod/... with a 404, which the label
            # check would read as "not this project's".
            target = f"/{LIBPOD_API_VERSION}{target}"
        try:
            reader, writer = await self._connect()
        except OSError as exc:
            log.debug("backend call %s %s could not connect: %s", method, target, exc)
            return None, None
        status: int | None = None

        async def _round_trip() -> tuple[int | None, Any]:
            nonlocal status
            head = Head(f"{method} {target} HTTP/1.1", [("Host", "docker"), ("Connection", "close")])
            body = b""
            if payload is not None:
                body = json.dumps(payload).encode()
                head.set("Content-Type", "application/json")
                head.set("Content-Length", str(len(body)))
            writer.write(head.encode() + body)
            await writer.drain()
            resp = await read_head(reader)
            if resp is None:
                return None, None
            status = int(resp.start_line.split(" ")[1])
            framed = resp.content_length is not None or resp.chunked
            raw = await read_body(reader, resp, self.json_limit) if framed else await reader.read()
            return status, (json.loads(raw) if raw else None)

        limit = timeout if timeout is not None else self.backend_timeout
        try:
            if limit is None:
                return await _round_trip()
            return await asyncio.wait_for(_round_trip(), limit)
        except (HttpError, OSError, ValueError, asyncio.IncompleteReadError) as exc:
            # TimeoutError is a subclass of OSError (since Python 3.11 it is
            # also what ``asyncio.wait_for`` raises), so it is caught here
            # too and folded into the same "call did not complete" outcome.
            log.debug("backend call %s %s failed: %s", method, target, exc)
            return status, None
        finally:
            writer.close()

    async def backend_call(
        self, method: str, target: str, payload: Any | None, timeout: float | None
    ) -> tuple[int | None, Any]:
        """The gateway's own JSON call to the backend, for the builder manager."""
        return await self._request_json(method, target, payload, timeout)

    async def resource_id_if_labelled(self, route: Route, name: str) -> tuple[str | None, bool]:
        """The resource's ID when it carries this project's label, and whether the backend answered.

        A ``None`` ID covers "no such resource" and "someone else's resource"
        alike -- the caller gives both the same answer. The flag is false
        when the backend gave neither a 2xx nor a 404, so that an outage is
        never reported to the client as "not found".
        """
        ident, answered, _, _ = await self._resolve(route, name)
        return ident, answered

    async def _owned_image(self, family: Family, status: int | None, info: Any) -> bool:
        """Whether ``info`` describes an image in this project's loaded-image ledger.

        Refuses any image that carries another project's ``LABEL_KEY``, even if
        its ID somehow appears in the ledger.
        """
        if (
            family is not Family.IMAGES
            or self.ledger is None
            or not _ok(status)
            or not isinstance(info, dict)
        ):
            return False
        labels = _labels_of(info)
        if labels is not None and LABEL_KEY in labels and labels[LABEL_KEY] != self.ctx.slug:
            return False
        ident = _ident_of(info)
        if not ident or not _IDENT_RE.fullmatch(ident):
            return False
        return await asyncio.to_thread(self.ledger.contains, ident)

    async def _list_image_ids(self, libpod: bool) -> set[str] | None:
        """Snapshot all image IDs on the backend before ``POST /images/load``."""
        target = "/libpod/images/json?all=true" if libpod else "/images/json?all=1"
        status, listing = await self._request_json("GET", target)
        if not _ok(status) or not isinstance(listing, list):
            return None
        ids: set[str] = set()
        for entry in listing:
            ident = _ident_of(entry)
            if ident:
                ids.add(ident)
        return ids

    async def _record_loaded_images(
        self,
        parser: LoadResponseParser,
        archive: LoadArchiveInspector,
        before_ids: set[str],
        libpod: bool,
    ) -> None:
        """Verify loaded refs against the uploaded archive and record newly loaded IDs."""
        if self.ledger is None:
            return
        verified_ids = archive.verified_image_ids
        new_ids: list[str] = []
        seen: set[str] = set()

        async def _try_claim(target_ref: str, allowed: frozenset[str]) -> bool:
            status, info = await self._request_json("GET", _inspect_target(Family.IMAGES, target_ref, libpod))
            if not _ok(status) or not isinstance(info, dict):
                return False
            ident = _ident_of(info)
            if not ident or not _IDENT_RE.fullmatch(ident):
                return False
            if ident not in allowed:
                return False
            if ident in before_ids:
                return False
            labels = _labels_of(info)
            if labels is not None and LABEL_KEY in labels and labels[LABEL_KEY] != self.ctx.slug:
                return False
            if ident not in seen:
                seen.add(ident)
                new_ids.append(ident)
            return True

        for ref in parser.refs:
            if is_immutable_image_id(ref):
                if ref not in verified_ids:
                    continue
                await _try_claim(ref, frozenset({ref}))
                continue
            expected_for_tag = archive.tag_to_ids.get(ref)
            allowed = expected_for_tag if expected_for_tag is not None else verified_ids
            if not allowed:
                # Never trust a mutable tag when no image config digest could be
                # verified from the uploaded archive.
                continue
            if not await _try_claim(ref, allowed) and expected_for_tag:
                # The mutable tag may have been overwritten concurrently; verify our
                # own archive-authenticated immutable ID directly instead.
                for own_id in sorted(expected_for_tag):
                    await _try_claim(own_id, frozenset({own_id}))

        if new_ids:
            try:
                await asyncio.to_thread(self.ledger.record, new_ids)
            except OSError as exc:
                # The backend already loaded the image. Finish the response even
                # when the project cannot retain permission to manage it.
                log.warning("failed recording loaded images in %s: %s", self.ledger.path, exc)

    async def _resolve(self, route: Route, name: str) -> tuple[str | None, bool, Any, bool]:
        """``resource_id_if_labelled``, owning inspect payload, and whether
        authorization came from the loaded-image ledger rather than a project label.

        For an exec instance the payload is the container it runs in, so the
        managed-builder rule can tell an exec into the builder from any other.
        """
        if route.family is Family.EXEC:
            status, info = await self._request_json("GET", _inspect_target(Family.EXEC, name, route.libpod))
            answered = _answered(status)
            cid = info.get("ContainerID") if isinstance(info, dict) and _ok(status) else None
            if not isinstance(cid, str) or not _IDENT_RE.fullmatch(cid):
                return None, answered, None, False
            owner = await self._request_json("GET", _inspect_target(Family.CONTAINERS, cid, route.libpod))
            if not self._owned(*owner):
                return None, _answered(owner[0]), None, False
            return name, True, owner[1], False
        status, info = await self._request_json("GET", _inspect_target(route.family, name, route.libpod))
        via_ledger = False
        if not self._owned(status, info):
            if await self._owned_image(route.family, status, info):
                via_ledger = True
            else:
                if route.family is Family.IMAGES and status == 404 and self.ledger is not None:
                    await asyncio.to_thread(self.ledger.discard, name)
                return None, _answered(status), None, False
        ident = str(info.get("Id") or info.get("ID") or info.get("Name") or name)
        return (ident if _IDENT_RE.fullmatch(ident) else name), True, info, via_ledger

    async def _start_builder_for(self, allow: Allow) -> bytes | None:
        """Start the managed builder when a client looks it up by name; a 403 when that fails.

        buildx's ``docker-container`` driver inspects its builder container
        by name before anything else, so that inspect is the on-demand
        trigger. Only this project's own builder name starts anything.
        """
        route = allow.route
        if (
            self.builder is None
            or route.family is not Family.CONTAINERS
            or route.action not in ("inspect", "exists", "exec")
            or allow.label_check != self.builder.name
        ):
            return None
        why = await self.builder.ensure()
        if why is None:
            return None
        log.warning("BuildKit builder %s unavailable: %s", self.builder.name, why)
        return _denial(f"managed-builder: the BuildKit builder could not be started: {why}")

    def _builder_denial(self, allow: Allow, info: Any) -> bytes | None:
        """The narrow rule set for a container that is, or claims to be, a managed builder."""
        route = allow.route
        if route.family not in (Family.CONTAINERS, Family.EXEC):
            return None
        known = self.builder.known_ids() if self.builder is not None else frozenset()
        if not looks_like_builder(info, known):
            return None
        if route.family is not Family.EXEC:
            denied = builder_action_deny(route.action, allow.request.body)
            if denied is not None:
                return _denial(denied.reason)
        # An exec into a builder -- creating one, or starting, inspecting,
        # resizing or removing an existing one -- only while the builder is
        # the one this gateway started and saw become ready. An exec created
        # before a restart belongs to a container this process did not start.
        if route.action in ("exec", *_EXEC_ACTIONS) and (
            self.builder is None or not self.builder.dialable(_ident_of(info))
        ):
            return _denial(
                "managed-builder: this builder was not started and confirmed ready by the running gateway "
                "(start it with --buildkit, not under --egress require)"
            )
        return None

    async def _mount_denial(self, allow: Allow, info: Any) -> bytes | None:
        """Check the binds of every container the call mounts, as their sources resolve now.

        The create call checked them too, but the daemon mounts them on this
        one, and a source can change in between. Starting a pod starts its
        containers, and podman starts a container's dependencies with it (its
        pod's infra container among them), so those are checked as well. Only
        the libpod API names them, so it is asked whichever API the client uses.
        """
        route = allow.route
        if route.action not in _MOUNTING_ACTIONS or route.family not in (Family.CONTAINERS, Family.PODS):
            return None
        info = info if isinstance(info, dict) else {}
        pending: list[Any] = []
        if route.family is Family.PODS:
            pending += [c.get("Id") if isinstance(c, dict) else None for c in info.get("Containers") or []]
        else:
            upload = (route.action, allow.request.method) == ("archive", "PUT")
            denied = check_container_binds(info, self.ctx, upload=upload)
            if denied is not None:
                return _denial(denied.reason)
            if route.action == "archive":
                return None
            pending += (info.get("Dependencies") or []) if route.libpod else [_ident_of(info)]
        seen: set[str] = set()
        while pending:
            ident = pending.pop()
            if not isinstance(ident, str) or not _IDENT_RE.fullmatch(ident):
                return _denial("bind-mount: a container this call starts could not be checked")
            if ident in seen:
                continue
            seen.add(ident)
            status, other = await self._request_json("GET", _inspect_target(Family.CONTAINERS, ident, True))
            if status == 404 and not route.libpod and len(seen) == 1:
                return None  # Docker: no libpod API, and no dependencies
            if not _ok(status) or not isinstance(other, dict):
                return _denial(f"bind-mount: container {ident}, which this call starts, could not be checked")
            denied = check_container_binds(other, self.ctx)
            if denied is not None:
                return _denial(denied.reason)
            pending += other.get("Dependencies") or []
        return None

    def _restart_update_denial(self, allow: Allow, info: Any) -> bytes | None:
        """Refuse an update that adds a restart policy to a container with a host-path bind.

        The compat API takes the policy in the body, libpod in the query.
        """
        route = allow.route
        if route.action != "update":
            return None
        body = allow.request.body
        in_body = isinstance(body, dict) and restarts_itself(body)
        in_query = any(
            restart_policy_set(v)
            for k, values in allow.request.query.items()
            if k.casefold() == "restartpolicy"
            for v in values
        )
        if not in_body and not in_query:
            return None
        # A pod's inspect payload does not list its containers' mounts.
        if route.family is Family.PODS or has_bind_mount(info):
            return _denial(restart_deny().reason)
        return None

    async def _pod_restart_denial(self, body: dict[str, Any]) -> bytes | None:
        """The restart rule for a container that joins a pod.

        podman gives it the pod's restart policy when it names none, and the
        mounts of the pod's infra container.
        """
        for pod in named_pods(body):
            status, info = await self._request_json("GET", _inspect_target(Family.PODS, str(pod), True))
            if not _ok(status) or not isinstance(info, dict):
                return _denial(f"restart-policy: pod {pod} could not be checked")
            inherited = inherits_restart(body) and restart_policy_set(info.get("RestartPolicy"))
            if not inherited and not restarts_itself(body):
                continue
            if has_host_bind(body):
                return _denial(restart_deny().reason)
            infra = info.get("InfraContainerID")
            if not infra:
                continue
            if not isinstance(infra, str) or not _IDENT_RE.fullmatch(infra):
                return _denial(f"restart-policy: pod {pod} could not be checked")
            status, container = await self._request_json(
                "GET", _inspect_target(Family.CONTAINERS, infra, True)
            )
            if not _ok(status) or has_bind_mount(container):
                return _denial(restart_deny().reason)
        return None

    async def _network_attach_denial(self, allow: Allow) -> bytes | None:
        """Label-check the container a network connect / disconnect names in its body.

        ``POST /networks/<id>/connect`` / ``disconnect`` name the container
        in the body; ``label_check`` covers only the network. The container
        must carry this project's label (a missing one gets the same
        refusal as a foreign one), must not be a managed builder of any
        project, and is pinned by its full ID.
        """
        route = allow.route
        if route.family is not Family.NETWORKS or route.action not in ("connect", "disconnect"):
            return None
        body = allow.request.body
        if not isinstance(body, dict) or not any(str(k).casefold() == "container" for k in body):
            return None
        refused = _denial(
            "managed-builder: the gateway's BuildKit builder cannot be connected or disconnected"
        )
        pinned: dict[Any, str] = {}
        for key, value in body.items():
            if str(key).casefold() != "container":
                continue
            if not isinstance(value, str) or not _IDENT_RE.fullmatch(value):
                return _denial("malformed: network connect needs a container name or ID")
            if is_reserved_name(value):
                return refused
            status, info = await self._request_json(
                "GET", _inspect_target(Family.CONTAINERS, value, route.libpod)
            )
            if status == 404:
                return _label_denial("container", value)
            if not _ok(status):
                return _denial(f"label-check: container {value} could not be checked")
            known = self.builder.known_ids() if self.builder is not None else frozenset()
            if looks_like_builder(info, known):
                return refused
            if not self._owned(status, info):
                return _label_denial("container", value)
            # The container just checked, by its full ID, so the daemon
            # acts on that one and not on whatever holds the name by then.
            ident = info.get("Id") or info.get("ID") if isinstance(info, dict) else None
            if not isinstance(ident, str) or not _IDENT_RE.fullmatch(ident):
                return _denial(f"label-check: container {value} could not be checked")
            pinned[key] = ident
        body.update(pinned)
        return None

    async def _volume_prune_denial(self, allow: Allow) -> bytes | None:
        """Refuse a volume prune while a builder is held or starting, or its state volume exists.

        A prune skips volumes in use, but a builder being started has its
        state volume before its container: a prune in between would delete
        it, and the container create would then make it again without the
        gateway's labels. So prune is refused while the manager holds or is
        starting a builder, and whenever this project's state volume
        exists; remove other volumes one by one instead.
        """
        route = allow.route
        if (route.family, route.action) != (Family.VOLUMES, "prune"):
            return None
        refused = _denial(_PRUNE_REFUSED)
        # Called with the manager's lock held (see `_forward`), so no start
        # can create the state volume between this check and the prune.
        if self.builder is not None and self.builder.known_ids():
            return refused
        status, _ = await self._request_json(
            "GET", _inspect_target(Family.VOLUMES, volume_name(self.ctx.slug), route.libpod)
        )
        return None if status == 404 else refused

    async def _resource_denial(self, allow: Allow) -> bytes | None:
        """403 payload for a named volume / network / pod / container this project does not own.

        Container and pod create bodies reference resources by name without
        naming them in the path, so they need this second pass;
        ``label_check`` covers every act-by-name route, and
        ``_network_attach_denial`` the container a network connect names.
        A pod or container the body names is pinned by its ID.
        """
        route = allow.route
        if (route.family, route.action) not in ((Family.CONTAINERS, "create"), (Family.PODS, "create")):
            return None
        body = allow.request.body
        if not isinstance(body, dict):
            return None
        # Networks first: they are never auto-created, so checking them
        # before the volume pass means a request that is going to be refused
        # leaves no freshly-created volume behind.
        for name in named_networks(body, route.libpod):
            denial = await self._network_denial(name, route.libpod)
            if denial is not None:
                return denial
        # Pods and containers next: like networks they are never created on
        # the caller's behalf, so they too go before the volume pass.
        denial = await self._pin_named(body, route.libpod) or await self._pod_restart_denial(body)
        if denial is not None:
            return denial
        for name in named_volumes(body, route.libpod):
            denial = await self._volume_denial(name, route.libpod)
            if denial is not None:
                return denial
        return None

    async def _owned_ident(self, family: Family, name: Any, libpod: bool) -> str | None:
        """``name``'s full ID when it is this project's, else ``None`` (missing and foreign alike).

        A container that is, or claims to be, a managed builder of any
        project counts as not owned: naming it in a create body would have
        the daemon start it or tie it to the new container, which the
        builder's narrow action set does not allow.
        """
        if not isinstance(name, str) or not _IDENT_RE.fullmatch(name) or is_reserved_name(name):
            return None
        status, info = await self._request_json("GET", _inspect_target(family, name, libpod))
        if not self._owned(status, info):
            return None
        known = self.builder.known_ids() if self.builder is not None else frozenset()
        if family is Family.CONTAINERS and looks_like_builder(info, known):
            return None
        ident = _ident_of(info)
        return ident if ident is not None and _IDENT_RE.fullmatch(ident) else None

    async def _pin_named(self, body: dict[str, Any], libpod: bool) -> bytes | None:
        """Label-check the pod and containers a create body names, and pin each by its ID."""
        for pod in named_pods(body):
            # Pods exist only in libpod, whatever URL the body came in on.
            ident = await self._owned_ident(Family.PODS, pod, True)
            if ident is None:
                return _label_denial("pod", str(pod))
            body["pod"] = ident
        pinned: dict[str, str] = {}
        for name in named_containers(body):
            ident = await self._owned_ident(Family.CONTAINERS, name, libpod)
            if ident is None:
                return _label_denial("container", str(name))
            pinned[name] = ident
        dependencies = body.get("dependencyContainers")
        if isinstance(dependencies, list):
            body["dependencyContainers"] = [pinned[name] for name in dependencies]
        elif dependencies:
            return _denial("malformed: dependencyContainers must be a list")
        service = body.get("serviceContainerID")
        if service:
            body["serviceContainerID"] = pinned[service]
        return None

    def _owned(self, status: int | None, info: Any) -> bool:
        """A 2xx inspect payload carrying this project's label. Anything else is not ours."""
        return status is not None and 200 <= status < 300 and has_label(_labels_of(info), self.ctx.slug)

    async def _volume_denial(self, name: str, libpod: bool) -> bytes | None:
        """An unknown volume is created labelled; a foreign one is refused."""
        if not _RESOURCE_NAME_RE.fullmatch(name):
            return _label_denial("volume", name)
        status, info = await self._request_json("GET", _inspect_target(Family.VOLUMES, name, libpod))
        if self._owned(status, info):
            return None
        if status != 404:
            return _label_denial("volume", name)
        return await self._precreate_volume(name, libpod)

    async def _precreate_volume(self, name: str, libpod: bool) -> bytes | None:
        """Create the volume labelled, so the daemon cannot create it unlabelled.

        Fails closed: anything but a successful create refuses the request
        that referenced the volume. A 409 means somebody won the race
        between the inspect above and this create -- possibly another
        project -- so the label test is re-run against whatever now exists
        rather than assuming the winner was us.
        """
        target = "/libpod/volumes/create" if libpod else "/volumes/create"
        label = {LABEL_KEY: self.ctx.slug}
        payload = {"name": name, "labels": label} if libpod else {"Name": name, "Labels": label}
        status, created = await self._request_json("POST", target, payload)
        if status is not None and 200 <= status < 300:
            # A 201 is not proof the volume is ours: docker-compat's create
            # is idempotent and answers 201 with the *existing* volume, so
            # a name another project created between the inspect above and
            # this call comes back looking like a success. Test the labels
            # the daemon actually returned.
            if self._owned(status, created):
                return None
            if _labels_of(created) is None:
                return await self._recheck_volume(name, libpod)
            return _label_denial("volume", name)
        if status == 409:
            log.info("volume %s was created concurrently; re-checking its label", name)
            return await self._recheck_volume(name, libpod)
        log.warning("pre-creating volume %s returned %s; refusing the request", name, status)
        return _denial(f"label-check: volume {name} could not be prepared")

    async def _recheck_volume(self, name: str, libpod: bool) -> bytes | None:
        """Re-inspect a volume whose create response did not settle ownership."""
        again = await self._request_json("GET", _inspect_target(Family.VOLUMES, name, libpod))
        return None if self._owned(*again) else _label_denial("volume", name)

    async def _network_denial(self, name: str, libpod: bool) -> bytes | None:
        """Networks are never auto-created, so an unknown one is refused too."""
        if not _RESOURCE_NAME_RE.fullmatch(name):
            return _label_denial("network", name)
        status, info = await self._request_json("GET", _inspect_target(Family.NETWORKS, name, libpod))
        if status == 404:
            return _denial(f"label-check: network {name} does not exist")
        return None if self._owned(status, info) else _label_denial("network", name)

    # ------------------------------------------------------------- client
    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Serve one client connection: keep-alive requests until close, upgrade or error."""
        try:
            while True:
                head = await read_head(reader)
                if head is None or not await self._one(head, reader, writer):
                    return
        except HttpError as exc:
            log.info("framing error from the client: %s", exc)
            with contextlib.suppress(OSError, RuntimeError):
                writer.write(error_response(400, f"container-gateway: {exc}"))
        except (OSError, asyncio.IncompleteReadError, ConnectionError) as exc:
            log.debug("client connection dropped: %s", exc)
        finally:
            writer.close()

    async def _one(self, head: Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
        """Serve one request. Returns False when the connection must not be reused."""
        method, path, query = parse_request_line(head.start_line)
        req = Request(method, path, query, {k.lower(): v for k, v in head.headers}, None)
        buffered = self._should_buffer(req)
        raw_body = b""
        if buffered:
            await _continue_if_expected(head, writer)
            raw_body = await read_body(reader, head, self.json_limit)
        if buffered and raw_body.strip():
            # Read as JSON whatever its Content-Type: Podman decodes these
            # bodies regardless of the type (remote `podman` sends its create
            # body with none), so a body the policy skipped for its type
            # would reach the daemon unexamined. The checked body is what is
            # forwarded, declared JSON (see `_forward_checked`); one that is
            # not JSON at all is refused.
            try:
                req.body = loads(raw_body)
            except json.JSONDecodeError:
                log.info("deny %s %s: body is not JSON", method, path)
                return await _refuse(writer, _denial(_NOT_JSON_BODY, 400))

        verdict = decide(req, self.ctx)
        if isinstance(verdict, Deny):
            log.info("deny %s %s: %s", method, path, verdict.reason)
            return await _refuse(writer, error_response(verdict.status, verdict.message))
        if not buffered and (head.chunked or head.content_length):
            if (verdict.route.family, verdict.route.action) in _STREAMED_ROUTES:
                if _content_type(head).startswith(_FORM_CONTENT_TYPES):
                    log.info("deny %s %s: form-encoded body", method, path)
                    return await _refuse(writer, _denial(_FORM_BODY))
                head.set("Content-Type", _STREAMED_CONTENT_TYPE)
            else:
                await _continue_if_expected(head, writer)
                await read_body(reader, head, self.json_limit)
                head.remove("Transfer-Encoding")
                head.remove("Content-Type")
                head.set("Content-Length", "0")
        return await self._forward(verdict, head, raw_body, buffered, reader, writer)

    def _should_buffer(self, req: Request) -> bool:
        """Whether the policy needs the whole body in hand before anything is forwarded.

        The action decides, never the Content-Type: a client that labels a
        build context or a tar archive ``application/json`` would otherwise
        have it buffered (and re-encoded) on its say-so.
        """
        return route_of(req.method, req.path).action in _BUFFERED_ACTIONS

    async def _forward(
        self,
        allow: Allow,
        head: Head,
        raw_body: bytes,
        buffered: bool,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> bool:
        """Serialise a volume prune with the builder's start, then forward under the policy.

        The prune takes the manager's lock -- the one ensure() holds for a
        whole start -- and keeps it until the daemon has answered, so the
        state volume cannot appear between the prune's check and the prune.
        A prune that arrives while a start is under way is refused rather
        than left waiting on an image pull.
        """
        route = allow.route
        if (route.family, route.action) == (Family.VOLUMES, "prune") and self.builder is not None:
            if self.builder.holds_builder():
                log.info("deny %s %s: managed builder volume", allow.request.method, allow.request.path)
                return await _refuse(writer, _denial(_PRUNE_REFUSED))
            async with self.builder.lock:
                return await self._forward_checked(allow, head, raw_body, buffered, reader, writer)
        if (route.family, route.action) == (Family.IMAGES, "load") and self.ledger is not None:
            async with self.ledger.load_lock:
                return await self._forward_checked(allow, head, raw_body, buffered, reader, writer)
        return await self._forward_checked(allow, head, raw_body, buffered, reader, writer)

    async def _forward_checked(
        self,
        allow: Allow,
        head: Head,
        raw_body: bytes,
        buffered: bool,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> bool:
        req = allow.request
        resolved_ident: str | None = None
        via_ledger = False
        if allow.label_check is not None:
            name = allow.label_check
            if not name:
                # `/containers/start` and friends: a verb with no name in
                # front of it. Nothing to inspect, so nothing to authorise.
                log.info("deny %s %s: empty resource name", req.method, req.path)
                return await _refuse(writer, _denial("label-check: empty resource name"))
            if allow.name_in_query is not None and not _IDENT_RE.fullmatch(name):
                # A path segment cannot hold a `/`, `?` or `%`; a query value can.
                log.info("deny %s %s: malformed container name", req.method, req.path)
                return await _refuse(
                    writer, _denial(f"malformed: {allow.name_in_query} must be a container name or ID")
                )
            started = await self._start_builder_for(allow)
            if started is not None:
                log.info("deny %s %s: managed builder unavailable", req.method, req.path)
                return await _refuse(writer, started)
            ident, answered, info, via_ledger = await self._resolve(allow.route, name)
            if ident is None:
                log.info("deny %s %s: label-check on %s", req.method, req.path, name)
                status = 404 if answered and allow.route.action == "inspect" else 403
                return await _refuse(
                    writer, _denial(f"label-check: {name} does not belong to this project", status)
                )
            builder_denied = self._builder_denial(allow, info)
            if builder_denied is not None:
                log.info("deny %s %s: managed builder", req.method, req.path)
                return await _refuse(writer, builder_denied)
            mounts_denied = await self._mount_denial(allow, info)
            if mounts_denied is not None:
                log.info("deny %s %s: the container's mounts", req.method, req.path)
                return await _refuse(writer, mounts_denied)
            restart_denied = self._restart_update_denial(allow, info)
            if restart_denied is not None:
                log.info("deny %s %s: restart policy with a bind", req.method, req.path)
                return await _refuse(writer, restart_denied)
            resolved_ident = ident
            if allow.name_in_query is not None:
                # The name came out of the query (compat
                # `POST /commit?container=<id>`), so the resolved id goes
                # back there; the path carries no name to splice.
                req.query[allow.name_in_query] = [ident]
            else:
                rewritten = _rewrite_name(req.method, req.path, name, ident)
                if rewritten is None:
                    log.info(
                        "deny %s %s: target cannot be rewritten to the resolved id", req.method, req.path
                    )
                    return await _refuse(writer, _denial("label-check: cannot rewrite request target"))
                req.path = rewritten
            if (
                via_ledger
                and (allow.route.family, allow.route.action) == (Family.IMAGES, "remove")
                and not allow.route.libpod
            ):
                # Ledger ownership applies only to the target image itself: stop
                # classic Docker image deletion from auto-pruning unlabelled parents.
                for key in [k for k in req.query if k.casefold() == "noprune"]:
                    del req.query[key]
                req.query["noprune"] = ["1"]
        pruned = await self._volume_prune_denial(allow)
        if pruned is not None:
            log.info("deny %s %s: managed builder volume", req.method, req.path)
            return await _refuse(writer, pruned)
        attached = await self._network_attach_denial(allow)
        if attached is not None:
            log.info("deny %s %s: managed builder network attach", req.method, req.path)
            return await _refuse(writer, attached)
        denial = await self._resource_denial(allow)
        if denial is not None:
            log.info("deny %s %s: label-check on a named resource", req.method, req.path)
            return await _refuse(writer, denial)

        before_ids: set[str] | None = None
        if (allow.route.family, allow.route.action) == (Family.IMAGES, "load") and self.ledger is not None:
            before_ids = await self._list_image_ids(allow.route.libpod)

        try:
            backend_reader, backend_writer = await self._connect()
        except TimeoutError:
            return await _refuse(writer, error_response(502, "container-gateway: backend timed out"))
        except OSError as exc:
            where = f" {self.backend_label}" if self.backend_label else ""
            return await _refuse(
                writer, error_response(502, f"container-gateway: backend{where} is unreachable ({exc})")
            )
        try:
            return await self._exchange(
                allow.route,
                req,
                head,
                raw_body,
                buffered,
                reader,
                writer,
                backend_reader,
                backend_writer,
                before_ids=before_ids,
                resolved_ident=resolved_ident,
            )
        finally:
            backend_writer.close()

    async def _exchange(
        self,
        route: Route,
        req: Request,
        head: Head,
        raw_body: bytes,
        buffered: bool,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        backend_reader: asyncio.StreamReader,
        backend_writer: asyncio.StreamWriter,
        *,
        before_ids: set[str] | None = None,
        resolved_ident: str | None = None,
    ) -> bool:
        """Write the approved request to the backend and relay the response back."""
        out_head = Head(f"{req.method} {req.raw_target()} HTTP/1.1", list(head.headers))
        out_head.set("Host", "docker")
        _strip_hop_by_hop(out_head)
        # The relay answers the client's 100-continue handshake itself (see
        # `_continue_if_expected`), so the daemon must not be asked for a
        # second interim head that nobody is waiting for.
        out_head.remove("Expect")
        track_load = (route.family, route.action) == (Family.IMAGES, "load") and before_ids is not None
        archive_inspector = LoadArchiveInspector() if track_load else None
        if buffered:
            # The parsed body, re-serialised: never the client's own bytes.
            body = dumps(req.body).encode() if req.body is not None else raw_body
            if req.body is not None:
                out_head.set("Content-Type", "application/json")
            out_head.remove("Transfer-Encoding")
            out_head.set("Content-Length", str(len(body)))
            backend_writer.write(out_head.encode() + body)
            await backend_writer.drain()
        else:
            backend_writer.write(out_head.encode())
            await backend_writer.drain()
            if head.chunked or head.content_length:
                await _continue_if_expected(head, writer)
                # On a truncated client body this raises HttpError; the
                # `finally` in _forward closes the half-written backend
                # connection rather than leaving the daemon mid-request.
                await pump(
                    reader,
                    backend_writer,
                    head,
                    on_chunk=archive_inspector.feed if archive_inspector is not None else None,
                )

        try:
            resp = await self._read_first_head(backend_reader)
        except TimeoutError:
            return await _refuse(writer, error_response(502, "container-gateway: backend timed out"))
        interim = 0
        while resp is not None and _is_interim(resp):
            # 100 Continue and friends are bookkeeping between the gateway
            # and the daemon; the client is sent the final head only.
            interim += 1
            if interim > _MAX_INTERIM_HEADS:
                return await _refuse(
                    writer,
                    error_response(502, "container-gateway: backend sent too many interim responses"),
                )
            resp = await read_head(backend_reader)
        if resp is None:
            return await _refuse(
                writer, error_response(502, "container-gateway: backend closed without a response")
            )
        status = resp.start_line.split(" ")[1]
        if (route.family, route.action) in _FILTERED_LISTS and status == "200" and not resp.upgrade:
            return await self._relay_filtered_list(route, resp, backend_reader, writer)
        if (
            (route.family, route.action) == (Family.IMAGES, "prune")
            and self.ledger is not None
            and status == "200"
            and not resp.upgrade
            and self._only_gateway_prune_filters(req.query)
        ):
            return await self._relay_pruned_images(route, resp, backend_reader, writer)
        writer.write(resp.encode())
        await writer.drain()

        if status == "101" or resp.upgrade:
            try:
                await pipe(reader, backend_writer, backend_reader, writer)
            except HttpError as exc:
                log.debug("hijacked connection ended: %s", exc)
            return False
        # Every other 1xx has been consumed by the interim loop above.
        if status not in ("204", "304") and req.method != "HEAD":
            # Neither Content-Length nor chunked means the body is delimited
            # by EOF, so nothing can follow it on this connection.
            eof_framed = resp.content_length is None and not resp.chunked
            commit_load = track_load and archive_inspector is not None and status == "200"
            response_parser = LoadResponseParser() if commit_load else None

            async def _commit_loaded() -> None:
                assert archive_inspector is not None
                assert response_parser is not None
                assert before_ids is not None
                await asyncio.to_thread(response_parser.finish)
                await asyncio.to_thread(archive_inspector.finish)
                if not response_parser.has_error:
                    await self._record_loaded_images(
                        response_parser, archive_inspector, before_ids, route.libpod
                    )

            try:
                await pump(
                    backend_reader,
                    writer,
                    resp,
                    on_chunk=response_parser.feed if response_parser is not None else None,
                    before_finish=_commit_loaded if commit_load else None,
                )
            except HttpError as exc:
                log.info("backend response body truncated: %s", exc)
                return False
            if (
                (route.family, route.action) == (Family.IMAGES, "remove")
                and self.ledger is not None
                and resolved_ident is not None
            ):
                if status == "404":
                    await asyncio.to_thread(self.ledger.discard, resolved_ident)
                elif status.isdigit() and 200 <= int(status) < 300:
                    recheck_status, _ = await self._request_json(
                        "GET", _inspect_target(Family.IMAGES, resolved_ident, route.libpod)
                    )
                    if recheck_status == 404:
                        await asyncio.to_thread(self.ledger.discard, resolved_ident)
            if eof_framed:
                return False
        return (resp.get("connection") or "").lower() != "close"

    def _only_gateway_prune_filters(self, query: dict[str, list[str]]) -> bool:
        """Whether ``POST /images/prune`` carries no client filters beyond the
        gateway's own ``label`` and ``dangling`` entries."""
        if set(query) - {"filters"}:
            return False
        raw = query.get("filters")
        if not raw or len(raw) != 1:
            return False
        try:
            parsed = loads(raw[0].encode("utf-8"))
        except ValueError:
            return False
        if not isinstance(parsed, dict):
            return False
        if not set(parsed) <= {"label", "dangling"}:
            return False
        return parsed.get("label") == [label_filter_value(self.ctx.slug)]

    async def _relay_pruned_images(
        self, route: Route, resp: Head, backend_reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bool:
        """Merge dangling loaded-image deletions into a ``POST /images/prune`` response."""
        assert self.ledger is not None
        try:
            framed = resp.content_length is not None or resp.chunked
            raw = (
                await read_body(backend_reader, resp, _LIST_LIMIT)
                if framed
                else await _read_to_eof(backend_reader)
            )
            payload = loads(raw) if raw.strip() else ({} if not route.libpod else [])
        except (HttpError, OSError, ValueError, asyncio.IncompleteReadError) as exc:
            log.info("image prune response could not be read: %s", exc)
            return await _refuse(
                writer, error_response(502, "container-gateway: image prune response could not be read")
            )

        pruned_extra: list[tuple[str, int, Any]] = []
        for ident in sorted(await asyncio.to_thread(self.ledger.ids)):
            inspect_status, info = await self._request_json(
                "GET", _inspect_target(Family.IMAGES, ident, route.libpod)
            )
            if inspect_status == 404:
                await asyncio.to_thread(self.ledger.discard, ident)
                continue
            if not _ok(inspect_status) or not isinstance(info, dict):
                continue
            labels = _labels_of(info)
            if labels is not None and LABEL_KEY in labels and labels[LABEL_KEY] != self.ctx.slug:
                continue
            if not _is_dangling_image(info):
                continue
            del_target = f"/libpod/images/{ident}" if route.libpod else f"/images/{ident}?noprune=1"
            del_status, del_body = await self._request_json("DELETE", del_target)
            if del_status == 404:
                await asyncio.to_thread(self.ledger.discard, ident)
                continue
            if _ok(del_status):
                await asyncio.to_thread(self.ledger.discard, ident)
                raw_size = info.get("Size")
                size = raw_size if isinstance(raw_size, int) else 0
                pruned_extra.append((ident, size, del_body))

        merged = _merge_prune_payload(payload, pruned_extra, route.libpod)
        body = dumps(merged).encode()
        out = Head(resp.start_line, list(resp.headers))
        out.remove("Transfer-Encoding")
        out.set("Content-Type", "application/json")
        out.set("Content-Length", str(len(body)))
        writer.write(out.encode() + body)
        await writer.drain()
        return framed and (resp.get("connection") or "").lower() != "close"

    async def _relay_filtered_list(
        self, route: Route, resp: Head, backend_reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bool:
        """Send the client a list response holding only this project's resources.

        Fails closed: a body that cannot be read or parsed, or a libpod
        ``system df`` whose owned set cannot be looked up, is a 502 rather
        than the unfiltered list.
        """
        try:
            framed = resp.content_length is not None or resp.chunked
            raw = (
                await read_body(backend_reader, resp, _LIST_LIMIT)
                if framed
                else await _read_to_eof(backend_reader)
            )
            payload = loads(raw) if raw.strip() else None
            filtered = await self._filter_listing(route, payload)
        except (HttpError, OSError, ValueError, asyncio.IncompleteReadError) as exc:
            log.info(
                "list response for %s %s could not be filtered: %s", route.family.value, route.action, exc
            )
            return await _refuse(
                writer, error_response(502, "container-gateway: list response could not be filtered")
            )
        body = dumps(filtered).encode()
        out = Head(resp.start_line, list(resp.headers))
        out.remove("Transfer-Encoding")
        out.set("Content-Type", "application/json")
        out.set("Content-Length", str(len(body)))
        writer.write(out.encode() + body)
        await writer.drain()
        return framed and (resp.get("connection") or "").lower() != "close"

    async def _filter_listing(self, route: Route, payload: Any) -> Any:
        """Keep the entries carrying this project's label; raise ``ValueError`` on an unknown shape."""
        mine = self._owned_entries
        if route.family is Family.VOLUMES and isinstance(payload, dict):
            # Compat: `{"Volumes": [...], "Warnings": [...]}`.
            return {**payload, "Volumes": mine(payload.get("Volumes"))}
        if route.family is not Family.SYSTEM:
            return mine(payload)
        if not isinstance(payload, dict):
            raise ValueError("system df response is not an object")
        # df entries need not carry labels (libpod's never do, nor do
        # podman's compat ones): keep those this project owns, by the IDs /
        # names a label-filtered list returns. Images and build cache are
        # shared across projects, as image lists are.
        ids = await self._owned_names(Family.CONTAINERS, "Id", route.libpod)
        names = await self._owned_names(Family.VOLUMES, "Name", route.libpod)
        id_key, name_key = ("ContainerID", "VolumeName") if route.libpod else ("Id", "Name")
        containers = payload.get("Containers") or []
        volumes = payload.get("Volumes") or []
        if not isinstance(containers, list) or not isinstance(volumes, list):
            raise ValueError("system df entries are not lists")
        # Built from known keys only, so a field a newer daemon adds is left out.
        out = {k: v for k, v in payload.items() if k in _DF_SHARED_KEYS}
        out["Containers"] = [c for c in containers if isinstance(c, dict) and _str_in(c.get(id_key), ids)]
        out["Volumes"] = [v for v in volumes if isinstance(v, dict) and _str_in(v.get(name_key), names)]
        for keys, item_key, owned in (
            (_DF_CONTAINER_USAGE_KEYS, "Id", ids),
            (_DF_VOLUME_USAGE_KEYS, "Name", names),
        ):
            for key in keys:
                if payload.get(key) is not None:
                    out[key] = _owned_usage(payload[key], item_key, owned)
        return out

    def _owned_entries(self, entries: Any) -> list[Any]:
        if entries is None:
            return []
        if not isinstance(entries, list):
            raise ValueError("list response is not a list")
        return [e for e in entries if has_label(_labels_of(e), self.ctx.slug)]

    async def _owned_names(self, family: Family, key: str, libpod: bool) -> set[str]:
        """The ``key`` of every ``family`` resource carrying this project's label."""
        filters = quote(json.dumps({"label": [label_filter_value(self.ctx.slug)]}), safe="")
        if libpod:
            target = f"/libpod/{family.value}/json?all=true&filters={filters}"
        elif family is Family.CONTAINERS:
            target = f"/containers/json?all=1&filters={filters}"
        else:
            target = f"/{family.value}?filters={filters}"
        status, listing = await self._request_json("GET", target)
        if not _ok(status):
            raise ValueError(f"listing this project's {family.value} failed")
        if isinstance(listing, dict):  # compat volumes: {"Volumes": [...]}
            listing = listing.get("Volumes")
        return {str(e.get(key)) for e in self._owned_entries(listing) if isinstance(e, dict)}


async def _read_to_eof(reader: asyncio.StreamReader) -> bytes:
    """An EOF-delimited body, refused past ``_LIST_LIMIT`` like a framed one."""
    data = b""
    while len(data) <= _LIST_LIMIT:
        more = await reader.read(_LIST_LIMIT + 1 - len(data))
        if not more:
            return data
        data += more
    raise HttpError("body too large")


_PRUNE_REFUSED = (
    "managed-builder: volume prune is refused while the gateway's BuildKit builder or its "
    "state volume exists; remove volumes by name instead"
)

# Exec-instance actions (``/exec/<id>/...``), checked against the container the exec runs in.
_EXEC_ACTIONS = ("exec_start", "exec_inspect", "exec_resize", "exec_remove")


# ``system df`` members about images and the build cache, which projects share.
_DF_SHARED_KEYS = frozenset(
    {
        "LayersSize",
        "ImagesSize",
        "Images",
        "BuildCache",
        "BuilderSize",
        "ImageUsage",
        "ImagesUsage",
        "BuildCacheUsage",
    }
)
# Docker API 1.52's usage objects; its changelog and its code spell the names differently.
_DF_CONTAINER_USAGE_KEYS = ("ContainerUsage", "ContainersUsage")
_DF_VOLUME_USAGE_KEYS = ("VolumeUsage", "VolumesUsage")


def _owned_usage(usage: Any, item_key: str, owned: set[str]) -> dict[str, Any]:
    """A ``system df`` usage object for this project: its items and their count.

    The daemon's other totals cover the whole host, so they are left out.
    """
    if not isinstance(usage, dict):
        raise ValueError("system df usage is not an object")
    items = usage.get("Items")
    if items is None:
        return {"TotalCount": len(owned)}
    if not isinstance(items, list):
        raise ValueError("system df usage items are not a list")
    kept = [i for i in items if isinstance(i, dict) and _str_in(i.get(item_key), owned)]
    return {"TotalCount": len(kept), "Items": kept}


def _str_in(value: Any, owned: set[str]) -> bool:
    """Whether ``value`` is one of ``owned``; a non-string (an object or a
    list a malformed response holds) is never owned, and never raises."""
    return isinstance(value, str) and value in owned


def _ident_of(info: Any) -> str | None:
    ident = info.get("Id") or info.get("ID") if isinstance(info, dict) else None
    return ident if isinstance(ident, str) else None


def _is_dangling_image(info: dict[str, Any]) -> bool:
    tags = info.get("RepoTags")
    if not tags:
        return True
    if isinstance(tags, list):
        return all(not t or t == "<none>:<none>" for t in tags if isinstance(t, str))
    return False


def _merge_prune_payload(payload: Any, extra: list[tuple[str, int, Any]], libpod: bool) -> Any:
    if not extra:
        return payload
    if libpod and isinstance(payload, list):
        existing = {entry.get("Id") for entry in payload if isinstance(entry, dict)}
        out = list(payload)
        for ident, size, _ in extra:
            if ident not in existing:
                out.append({"Id": ident, "Size": size})
                existing.add(ident)
        return out
    if isinstance(payload, dict):
        deleted = list(payload.get("ImagesDeleted") or [])
        seen_deleted = {
            entry.get("Deleted") for entry in deleted if isinstance(entry, dict) and entry.get("Deleted")
        }
        reclaimed = payload.get("SpaceReclaimed")
        total_reclaimed = reclaimed if isinstance(reclaimed, int) else 0
        for ident, size, del_body in extra:
            added_from_body = False
            if isinstance(del_body, list):
                for item in del_body:
                    if isinstance(item, dict):
                        val = item.get("Deleted")
                        if isinstance(val, str) and val in seen_deleted:
                            continue
                        if isinstance(val, str):
                            seen_deleted.add(val)
                        deleted.append(item)
                        added_from_body = True
            if not added_from_body and ident not in seen_deleted:
                deleted.append({"Deleted": ident})
                seen_deleted.add(ident)
            total_reclaimed += size
        return {**payload, "ImagesDeleted": deleted, "SpaceReclaimed": total_reclaimed}
    return payload


def _inspect_target(family: Family, name: str, libpod: bool) -> str:
    """Where the backend exposes ``name``'s inspect payload.

    libpod spells every family the same way; the compat API drops the
    ``/json`` verb for volumes and networks (``/volumes/<name>/json`` is a
    404 there, which would read as "not this project's" and deny a request
    that should have been allowed).
    """
    if libpod:
        return f"/libpod/{family.value}/{name}/json"
    if family in (Family.VOLUMES, Family.NETWORKS):
        return f"/{family.value}/{name}"
    return f"/{family.value}/{name}/json"


def _labels_of(inspect: Any) -> dict[str, str] | None:
    """The label map of an inspect payload, in each of the three places it lives."""
    if not isinstance(inspect, dict):
        return None
    config = inspect.get("Config")
    labels = (config or {}).get("Labels") if isinstance(config, dict) else None
    labels = labels or inspect.get("Labels") or inspect.get("labels")
    return labels if isinstance(labels, dict) else None


def _rewrite_name(method: str, path: str, name: str, ident: str) -> str | None:
    """Point the forwarded path at the resolved ID instead of the client's name.

    Closes the window between the label check and the forwarded request in
    which the client could rename the resource or recreate it under another
    project's ownership. The ID is spliced over exactly the segments
    ``routes.name_span`` reports, never over the first textual occurrence of
    the name: a container legally named ``containers``, ``libpod`` or
    ``v1.45`` appears earlier in its own request target than the position
    the daemon acts on. Returns ``None`` -- and the caller refuses the
    request -- when the span is missing or does not spell the name the
    policy checked: the route and the policy disagreeing about which
    segments are the name is exactly the situation in which forwarding the
    client's own name would act on something nobody authorised.
    """
    if ident == name:
        return path
    span = name_span(method, path)
    if span is None:
        return None
    start, end = span
    segments = [s for s in path.split("/") if s]
    if "/".join(segments[start:end]) != name:
        return None
    segments[start:end] = [ident]
    return "/" + "/".join(segments)


async def _continue_if_expected(head: Head, writer: asyncio.StreamWriter) -> None:
    """Answer a client's ``Expect: 100-continue`` before its body is read.

    The relay -- not the daemon -- is this client's HTTP peer, and nothing
    downstream reads the body until the relay has read it, so the handshake
    has to be completed here or the client waits for an interim head that
    never arrives (curl sends ``Expect`` by default for bodies over 1 KiB,
    which is every real build context or archive upload). Sending 100 and
    then a final status -- including a 403 for a request the policy refuses
    -- is exactly what RFC 7231 5.1.1 allows.
    """
    if "100-continue" in (head.get("expect") or "").lower():
        writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        await writer.drain()


def _strip_hop_by_hop(head: Head) -> None:
    """Drop the headers that belong to the client's own connection, not the daemon's."""
    connection = (head.get("connection") or "").lower()
    for name in _HOP_BY_HOP:
        head.remove(name)
    if "upgrade" not in connection:
        head.remove("Connection")


def _is_interim(head: Head) -> bool:
    """A 1xx response head the relay consumes itself -- everything but the 101 hijack."""
    status = head.start_line.split(" ")[1]
    return status.startswith("1") and status != "101"


def _content_type(head: Head) -> str:
    return (head.get("content-type") or "").split(";")[0].strip().lower()


def _ok(status: int | None) -> bool:
    return status is not None and 200 <= status < 300


def _answered(status: int | None) -> bool:
    """The backend settled whether the resource exists: it sent a 2xx or a 404."""
    return _ok(status) or status == 404


def _denial(reason: str, status: int = 403) -> bytes:
    return error_response(status, Deny(reason).message)


def _label_denial(kind: str, name: str) -> bytes:
    return _denial(f"label-check: {kind} {name} does not belong to this project")


async def _refuse(writer: asyncio.StreamWriter, payload: bytes) -> bool:
    """Answer the client without ever having opened a backend connection."""
    writer.write(payload)
    await writer.drain()
    return False


async def serve_unix(path: Path, handler: Handler) -> asyncio.AbstractServer:
    """Bind ``path`` with mode 0600 and serve ``handler`` on it.

    The caller (the daemon) guarantees ``path.parent`` already exists as a
    checked, owned, non-symlinked directory -- this function does not
    create it, so it never has to decide what to do about a parent that
    does not yet exist or is something other than a plain directory. It
    also does not unlink a pre-existing ``path`` itself: the daemon does
    that (via ``check_socket_type`` first, then the unlink) only once the
    pid-file lock is held, so nothing here silently removes a file the
    caller had not already decided was safe to remove.
    """
    old_umask = os.umask(0o177)
    try:
        server = await asyncio.start_unix_server(handler, path=str(path))
    finally:
        os.umask(old_umask)
    os.chmod(path, 0o600)
    return server
