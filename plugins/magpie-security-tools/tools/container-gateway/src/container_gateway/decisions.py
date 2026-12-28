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
"""``decide()``: the single entry point the relay calls for every request.

Split out of ``policy.py`` to keep that module below its target size.
``decide()`` is the request-level counterpart to ``check_create`` /
``apply_create_rewrites``: it classifies a parsed request via
``routes.route``, applies the deny lists, injects the project label into
create bodies / list filters / build labels, and marks which act-by-name
requests still need the relay's backend label check.

Dependencies are strictly one-way: this module imports from ``policy.py``
(which imports from ``policy_shape.py``); neither of those two imports
anything back from here. Callers reach ``Allow``, ``Request`` and
``decide`` through ``container_gateway.decisions`` directly — there is no
re-export via ``container_gateway.policy``.

Like ``check_create``, ``decide`` is defensively layered against
attacker-controlled input it cannot fully type-check statically: every
JSON-parsing branch (``build`` labels, list-filters) denies on invalid JSON
or the wrong top-level type rather than letting the exception propagate,
and a total ``try/except`` backstop around the whole function denies with a
generic ``malformed`` reason rather than ever raising into the relay.
"""

import json as _json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from .builder import reserved_label_deny, reserved_name_deny
from .canonical import KeySet, key_violation, loads, query_violation
from .labels import LABEL_KEY, merge_filters, with_label
from .policy import (
    NETWORK_MODE_KEYWORDS,
    PROXY_VARS,
    Deny,
    PolicyContext,
    apply_create_rewrites,
    check_create,
    check_endpoint_settings,
    check_exec_create,
    check_network_create,
    check_update,
    check_volume_create,
    named_volumes,
    resource_create_spelling_violation,
)
from .routes import ACT_BY_NAME, LIST_LIKE, Family, Route
from .routes import route as _route

__all__ = ["Allow", "Request", "decide"]

_PROXY_VARS_CASEFOLD = frozenset(v.casefold() for v in PROXY_VARS)

# Control characters (C0 plus DEL) that make a path suspect regardless of
# where they appear.
_CONTROL_CHARS = frozenset(chr(c) for c in range(0x20)) | {"\x7f"}


@dataclass
class Request:
    """One parsed request, as the relay hands it to ``decide()``.

    ``path`` is the raw request-target path exactly as received on the
    wire — not percent-decoded, not otherwise normalised. ``decide()``
    refuses (rather than routes) anything that is not already normalised
    (see ``_path_is_malformed``); the relay must not percent-decode ``path``
    before calling ``decide()``, or a malicious `%2e%2e` segment would
    already look safe by the time this module ever sees it.

    ``decide()`` mutates ``query`` and ``body`` on this object in place (to
    inject the project label / proxy env / loopback host, or to merge a
    filter) rather than returning a copy; the ``request`` carried on the
    returned ``Allow`` is this same object, already rewritten.
    """

    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: Any | None

    def raw_target(self) -> str:
        # Guard on the built `pairs`, not on `self.query` being non-empty: a
        # query dict like {"a": []} is a non-empty dict with nothing to
        # render, and must still produce the bare path, not "path?".
        pairs = [f"{quote(k, safe='')}={quote(v, safe='')}" for k, vs in self.query.items() for v in vs]
        if not pairs:
            return self.path
        return f"{self.path}?{'&'.join(pairs)}"


@dataclass(frozen=True)
class Allow:
    """A request the policy admits, and what (if anything) the relay must still label-check.

    ``request`` is the same ``Request`` object passed to ``decide()`` — see
    ``Request``'s docstring on in-place mutation.
    """

    request: Request
    route: Route
    label_check: str | None = None
    # When the resource the relay must label-check is named by a query
    # parameter rather than by a path segment (compat
    # ``POST /commit?container=<id>``), this is that parameter's name: the
    # relay splices the resolved id back into it instead of into the path.
    name_in_query: str | None = None


# Images are shared across every project on the host: reading one, pulling
# one, or tagging *from* one needs no label check. Only removing an image or
# retagging it (the ``tag`` verb's target, handled via ACT_BY_NAME below)
# touches what another project might still be using.
_IMAGE_READS = frozenset({"list", "pull", "inspect", "history", "save", "search", "load"})

# Endpoints that are reachable by name but do something the gateway cannot
# bound: checkpoint / restore name a host path to write the archive to
# (``?export=/Users/me/x.tar``, acted on by the daemon), and generate /
# play take a Kubernetes YAML the daemon reads and acts on wholesale. They
# stay in ``routes._VERBS`` so name parsing is unchanged, and are refused
# here before anything else looks at them.
_DENIED_ACTIONS: frozenset[tuple[Family, str]] = frozenset(
    {(f, a) for f in (Family.CONTAINERS, Family.PODS) for a in ("checkpoint", "restore", "generate", "play")}
)

# Query parameters that name a host path for the daemon to read or write,
# refused on every route as a backstop for a verb this module has not
# enumerated.
_DENIED_QUERY_PARAMS = frozenset({"export", "import"})

# --- Build-query policy (C2) -------------------------------------------
#
# `POST /build` is a create in disguise: its `RUN` steps execute with
# whatever the query asks for. The query is therefore an allow-list, like
# the create body: these parameters are forwarded, the table below is
# refused by name, and anything else is refused as unknown. The list
# covers what the docker CLI's classic builder and podman 6.x's remote
# client actually send, plus the flags that are bounded by construction.
_BUILD_ALLOWED_PARAMS = frozenset(
    name.casefold()
    for name in (
        "additionalbuildcontexts",
        "allplatforms",
        "annotations",
        "buildargs",
        "buildid",
        "buildkit",
        "cachefrom",
        "cacheto",
        "cachettl",
        "compressionFormat",
        "createdannotation",
        "cpuperiod",
        "cpuquota",
        "cpusetcpus",
        "cpusetmems",
        "cpushares",
        "dnsoptions",
        "dnssearch",
        "dnsservers",
        "dockerfile",
        "dropcaps",
        "excludes",
        "forceCompressionFormat",
        "forcerm",
        "httpproxy",
        "identitylabel",
        "idmappingoptions",
        "ignorefile",
        "inheritannotations",
        "isolation",
        "jobs",
        "labelannotations",
        "labels",
        "layerlabels",
        "layers",
        "memory",
        "memswap",
        "nocache",
        "nohosts",
        "omithistory",
        "outputformat",
        "platform",
        "pull",
        "pullpolicy",
        "q",
        "quiet",
        "retry",
        "retry-delay",
        "rewritetimestamp",
        "rm",
        "shmsize",
        "skipunusedstages",
        "squash",
        "squashlayers",
        "target",
        "timestamp",
        "unsetlabel",
        "version",
    )
)

# Build parameters whose value is an image name (see ``_image_name_deny``).
_BUILD_IMAGE_NAME_PARAMS = frozenset({"from", "manifest", "t", "tag"})

# Refused by name, with the reason the client sees. Each is refused only
# when it carries a value: both CLIs send some of these empty on every
# build (`cgroupparent=`), and an empty one asks for nothing.
_BUILD_DENIED_PARAMS: dict[str, str] = {
    "addcaps": "added capabilities",
    "addhost": "extra hosts",
    "apparmor": "an apparmor profile",
    "cgroupparent": "a custom cgroup parent",
    "device": "host devices",
    "devices": "host devices",
    "extrahosts": "extra hosts",
    "labelopts": "selinux label options",
    "remote": "a remote build context",
    "runtime": "an alternative OCI runtime",
    "runtimeflags": "OCI runtime flags",
    "seccomp": "a seccomp profile",
    "secrets": "build secrets",
    "securityopt": "security options",
    "session": "a buildkit session",
    "sessionid": "a buildkit session",
    "ssh": "an ssh agent forward",
    "ulimits": "ulimits",
    "unmask": "unmasked kernel paths",
    "unsetenv": "unset environment variables",
    "volume": "a host bind mount",
    "volumes": "a host bind mount",
}

# Values that mean "this parameter asks for nothing", so a denied
# parameter carrying one is left alone rather than refused.
_EMPTY_QUERY_VALUES = frozenset({"", "0", "false", "null", "[]", "{}"})

# libpod's build `networkmode` is buildah's integer policy (0 default,
# 1 disabled, 2 enabled); compat's is the string NetworkMode. Host
# networking for a libpod build rides in `nsoptions`, not here.
_BUILD_NETWORKMODE_INTS = frozenset({"0", "1", "2"})
_BUILD_NETWORKMODE_KEYWORDS = frozenset(k for k in NETWORK_MODE_KEYWORDS if k != "host")

# The one `nsoptions` entry a rootless build legitimately carries: podman
# sends `{"Name": "user", "Host": true}` on every build. Any other
# host-joined namespace, and any namespace joined by path, is refused.
_NSOPTION_HOST_ALLOWED = frozenset({"user"})

# buildah's `NamespaceOption`, which has exactly these three members.
_NSOPTION_KEYS = KeySet(frozenset({"Name", "Host", "Path"}), closed=True)

# The network namespace entry the gateway adds to a build that names none.
# podman gives a build without `nsoptions` the host's network namespace
# (and remote podman's own `nsoptions` carries only the user namespace), so
# the gateway always names a private one: what `podman build --network
# private` sends.
_NSOPTION_PRIVATE_NETWORK = {"Name": "network", "Host": False, "Path": ""}

# A build's `isolation`: only the values that keep `RUN` in an OCI runtime
# container, as the create path's `Isolation` rule allows only the default.
# buildah's integers are 0 default, 1 oci, 2 chroot, 3 oci-rootless; `chroot`
# runs a step without its own network namespace. Docker's compat value is
# `default` (Linux has no other).
_BUILD_ISOLATION_ALLOWED = frozenset({"", "0", "1", "3", "default", "oci", "rootless"})

# buildah's `IDMappingOptions` and its `AutoUserNsOpts`: closed, so a member
# neither struct has is refused rather than forwarded unread.
_IDMAPPING_KEYS = KeySet(
    frozenset({"HostUIDMapping", "HostGIDMapping", "UIDMap", "GIDMap", "AutoUserNs", "AutoUserNsOpts"}),
    closed=True,
)
_AUTO_USERNS_KEYS = KeySet(
    frozenset(
        {"Size", "InitialSize", "PasswdFile", "GroupFile", "AdditionalUIDMappings", "AdditionalGIDMappings"}
    ),
    closed=True,
)

# One entry of a build's `additionalbuildcontexts` map (buildah's
# `AdditionalBuildContext`). `DownloadedCache` is a path the daemon fills in
# itself and is refused when a client sets it; an `IsURL` context is refused
# like a `remote` one, since the daemon fetches it outside the egress proxy,
# and a local one names a host path. Only an image context passes.
_BUILD_CONTEXT_KEYS = KeySet(frozenset({"IsURL", "IsImage", "Value", "DownloadedCache"}), closed=True)

# An exporter entry of a build `output` / `outputs` JSON value. Both case
# spellings of its two members are accepted (buildkit's struct and the
# docker CLI's JSON tags differ); any other member is an attribute.
_BUILD_OUTPUT_ENTRY_KEYS = KeySet(frozenset({"Type", "type", "Attrs", "attrs"}))

# Query parameters some rule reads as one exact-case value. dockerd reads a
# parameter by its exact name and takes the first value; podman matches the
# name case-insensitively and takes the last value. Each of these must
# therefore arrive spelled exactly so, once (see `canonical.query_violation`).
_SINGLE_VALUE_QUERY_PARAMS = (
    "buildargs",
    "container",
    "filters",
    "httpproxy",
    "labels",
    "nsoptions",
    "tlsVerify",
)

# Exporter types that always write to a host path, regardless of what other
# attributes accompany them -- buildkit's `local` and `tar` exporters. `image`
# and `registry` (and anything else not in this set) stay inside the daemon
# unless an explicit destination attribute says otherwise (see
# `_BUILD_OUTPUT_DEST_KEYS`).
_BUILD_OUTPUT_FS_TYPES = frozenset({"local", "tar"})

# Attribute keys that name a host destination on any exporter type -- present
# alongside `type=image` this is still a write to a host path (buildah's
# `-o <path>` behaves this way), so it is refused independent of the type.
_BUILD_OUTPUT_DEST_KEYS = frozenset({"dest", "output"})

# An attribute name in the comma form (`type=image,oci-mediatypes=true`).
_OUTPUT_ATTR_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")

# A bare `output` value that names a place on the host rather than an image.
# podman puts the *image name* in `output` on every `podman build -t x`, so a
# bare value is refused only when it is path-shaped: absolute, home- or
# dot-relative, a Windows path, or `-` (stdout). An image reference can carry
# slashes (`quay.io/me/img`) but never starts with one.
_BUILD_OUTPUT_PATH_PREFIXES = ("/", "~", ".", "\\")

# A plain image name: `[host[:port]/]path[:tag][@digest]`.
_NAME_PART = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_IMAGE_NAME_RE = re.compile(
    rf"{_NAME_PART}(?::[0-9]+(?=/))?(?:/{_NAME_PART})*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@[A-Za-z][A-Za-z0-9+._-]*:[0-9A-Fa-f]{32,})?"
)

# containers/image's transports: podman reads `<transport>:<rest>` as a place
# to store or load the image rather than as a name and a tag. `docker` is not
# listed: that transport needs a `//`, which no image name has, and
# `docker:27` is an ordinary name.
_IMAGE_TRANSPORTS = frozenset(
    {
        "atomic",
        "containers-storage",
        "dir",
        "docker-archive",
        "docker-daemon",
        "oci",
        "oci-archive",
        "ostree",
        "sif",
        "tarball",
    }
)

# The query parameters of an image pull / import / load: allow-lists, like
# the build query's, compared casefolded (podman reads names in any case).
# Compat `POST /images/create` is both a pull (`fromImage`) and an import
# (`fromSrc`); libpod's pull is `POST /libpod/images/pull`, its load
# `POST /libpod/images/load`.
_IMAGE_CREATE_ALLOWED_PARAMS = frozenset(
    n.casefold() for n in ("fromImage", "fromSrc", "repo", "tag", "message", "changes", "platform")
)
_LIBPOD_PULL_ALLOWED_PARAMS = frozenset(
    n.casefold()
    for n in (
        "reference",
        "allTags",
        "arch",
        "os",
        "variant",
        "policy",
        "quiet",
        "compatMode",
        "tlsVerify",
        "retry",
        "retryDelay",
    )
)
_IMAGE_LOAD_ALLOWED_PARAMS = frozenset({"quiet", "platform", "reference"})


def _first(query: dict[str, list[str]], key: str) -> str | None:
    """The first value of a (possibly absent, possibly empty) query parameter."""
    values = query.get(key)
    return values[0] if values else None


def _path_is_malformed(path: str) -> bool:
    """A path this module refuses to route rather than classify.

    Percent-encoding, backslashes, control characters, and doubled slashes
    are all ways a client (or a proxy ahead of this one) could smuggle a
    segment past the plain ``/``-split classifier in ``routes.route`` — a
    ``%2e%2e`` or a doubled slash can decode differently downstream than it
    parses here. A ``.``/``..`` path segment is refused outright rather than
    resolved, since resolving it would mean this module's classification and
    the backend's own path handling could disagree about what request is
    actually being made.
    """
    if "%" in path or "\\" in path or "//" in path:
        return True
    if any(c in _CONTROL_CHARS for c in path):
        return True
    return any(segment in (".", "..") for segment in path.split("/"))


def _is_empty_value(value: str) -> bool:
    return value.strip().casefold() in _EMPTY_QUERY_VALUES


def _image_name_deny(param: str, value: str) -> Deny | None:
    """Refuse a build value that is not a plain image name (an empty one asks for nothing)."""
    if not value:
        return None
    if _IMAGE_NAME_RE.fullmatch(value) and value.split(":", 1)[0].casefold() not in _IMAGE_TRANSPORTS:
        return None
    return Deny(f"denied-build-parameter: {param}={value} is not a plain image name")


def _nsoptions_deny(raw: str) -> Deny | None:
    """Refuse a libpod build that joins a host (or path-named) namespace."""
    try:
        parsed = loads(raw)
    except _json.JSONDecodeError as exc:
        return Deny(f"malformed: build nsoptions is not valid JSON: {exc}")
    if not isinstance(parsed, list):
        return Deny("malformed: build nsoptions must be a JSON array")
    for entry in parsed:
        if not isinstance(entry, dict):
            return Deny("malformed: build nsoptions entries must be objects")
        spelling = key_violation(entry, _NSOPTION_KEYS, "nsoptions")
        if spelling is not None:
            return spelling
        name = str(entry.get("Name", "")).casefold()
        if entry.get("Host") and name not in _NSOPTION_HOST_ALLOWED:
            return Deny(f"denied-build-parameter: the host {name or 'unnamed'} namespace is refused")
        if entry.get("Path"):
            return Deny(
                f"denied-build-parameter: joining the {name or 'unnamed'} namespace by path is refused"
            )
    return None


def _json_param(name: str, raw: str) -> tuple[Any, Deny | None]:
    try:
        return loads(raw), None
    except _json.JSONDecodeError as exc:
        return None, Deny(f"malformed: build {name} is not valid JSON: {exc}")


def _idmapping_deny(raw: str) -> Deny | None:
    """Refuse an ``idmappingoptions`` member buildah's struct does not have."""
    if _is_empty_value(raw):
        return None
    parsed, malformed = _json_param("idmappingoptions", raw)
    if malformed is not None:
        return malformed
    if not isinstance(parsed, dict):
        return Deny("malformed: build idmappingoptions must be a JSON object")
    spelling = key_violation(parsed, _IDMAPPING_KEYS, "idmappingoptions")
    if spelling is not None:
        return spelling
    auto = parsed.get("AutoUserNsOpts")
    if auto is not None:
        if not isinstance(auto, dict):
            return Deny("malformed: build idmappingoptions.AutoUserNsOpts must be a JSON object")
        return key_violation(auto, _AUTO_USERNS_KEYS, "idmappingoptions.AutoUserNsOpts")
    return None


def _build_contexts_deny(raw: str) -> Deny | None:
    """Refuse an ``additionalbuildcontexts`` entry with a member buildah does not have."""
    if _is_empty_value(raw):
        return None
    parsed, malformed = _json_param("additionalbuildcontexts", raw)
    if malformed is not None:
        return malformed
    if not isinstance(parsed, dict):
        return Deny("malformed: build additionalbuildcontexts must be a JSON object")
    for name, entry in parsed.items():
        if not isinstance(entry, dict):
            return Deny("malformed: build additionalbuildcontexts entries must be objects")
        spelling = key_violation(entry, _BUILD_CONTEXT_KEYS, "additionalbuildcontexts")
        if spelling is not None:
            return spelling
        if entry.get("DownloadedCache"):
            return Deny(f"denied-build-parameter: a DownloadedCache for build context {name} is refused")
        if entry.get("IsURL"):
            # The daemon downloads the URL itself, outside the egress proxy,
            # as it would a `remote` build context.
            return Deny(f"denied-build-parameter: build context {name} from a URL is refused")
        if not entry.get("IsImage"):
            # A local context names a path on the daemon's host. Remote
            # podman uploads a local `--build-context` inside the build
            # tarball and never names one here.
            return Deny(f"denied-build-parameter: build context {name} from a host path is refused")
        image_denied = _image_name_deny(f"build context {name}", str(entry.get("Value") or ""))
        if image_denied is not None:
            return image_denied
    return None


def _dockerfile_deny(raw: str) -> Deny | None:
    """Refuse a ``dockerfile`` that is not a path inside the build context.

    Docker takes one plain path; podman takes a JSON array of them, or the
    value as it is when it is not one. Both readings are checked.
    """
    paths = [raw]
    if raw.strip().startswith("["):
        parsed, malformed = _json_param("dockerfile", raw)
        if malformed is not None:
            return malformed
        if not all(isinstance(item, str) for item in parsed):
            return Deny("malformed: build dockerfile entries must be strings")
        paths.extend(parsed)
    for path in paths:
        parts = path.replace("\\", "/").split("/")
        if ".." in parts or (len(parts) > 1 and not parts[0]):
            return Deny(
                f"denied-build-parameter: the dockerfile {path} must be a relative path inside the build context"
            )
    return None


def _ensure_build_network(query: dict[str, list[str]]) -> None:
    """Make every build name its network namespace (see ``_NSOPTION_PRIVATE_NETWORK``).

    Runs after ``_build_query_deny`` and the query-spelling check: any
    ``nsoptions`` here is a single, exactly-spelled JSON array whose
    entries passed ``_nsoptions_deny``, so a network entry already in it is
    a private one and is kept as sent.
    """
    raw = _first(query, "nsoptions")
    entries = loads(raw) if raw else []
    # Exact name: buildah matches a namespace name exactly, so a `NETWORK`
    # entry would leave its default in place and still gets ours beside it.
    if any(entry.get("Name") == "network" for entry in entries):
        return
    entries.append(dict(_NSOPTION_PRIVATE_NETWORK))
    query["nsoptions"] = [_json.dumps(entries, separators=(",", ":"))]


def _image_query_deny(query: dict[str, list[str]], allowed: frozenset[str]) -> Deny | None:
    """Allow-list an image pull / import / load query."""
    for key, values in query.items():
        if key.casefold() not in allowed:
            return Deny(f"denied-image-parameter: {key} is not accepted by the gateway")
        if key.casefold() == "fromsrc" and any(v not in ("", "-") for v in values):
            # `fromSrc=<url>` has the daemon fetch the URL itself, outside
            # the egress proxy; `-` imports the request body.
            return Deny("denied-image-parameter: importing from a URL is refused; import a local file")
    return None


def _build_output_deny(value: str) -> Deny | None:
    """Refuse a build ``output`` / ``outputs`` that names a host destination.

    Three spellings reach these parameters: buildkit's JSON array
    (``[{"Type":"local","Attrs":{"dest":"/Users/me"}}]``), the comma form
    (``type=local,dest=/Users/me``), and a bare value (``-o
    /Users/me/out``). The first two are judged on the destination, not on
    the attribute set: refused when the exporter type itself always writes
    to the host (``local``, ``tar`` -- see ``_BUILD_OUTPUT_FS_TYPES``), or
    when any attribute names a destination (``dest``, ``output`` -- see
    ``_BUILD_OUTPUT_DEST_KEYS``), including when no ``type`` is given at
    all. Any other attribute (``name``, ``push``, ``compression``,
    ``oci-mediatypes``, ...) alongside a safe type such as ``image`` or
    ``registry`` is a normal ``buildx`` invocation and is allowed. A bare
    value is podman's image name on every ``podman build -t x`` and must be
    a plain one (see ``_image_name_deny``), so a path-shaped value (see
    ``_BUILD_OUTPUT_PATH_PREFIXES``) is refused.
    """
    if _is_empty_value(value):
        return None
    refused = Deny(f"denied-build-parameter: writing build output to {value} is refused")
    stripped = value.strip()
    if stripped.startswith(("[", "{")):
        try:
            parsed = loads(stripped)
        except _json.JSONDecodeError:
            return refused
        entries = parsed if isinstance(parsed, list) else [parsed]
        for entry in entries:
            if not isinstance(entry, dict):
                return refused
            spelling = key_violation(entry, _BUILD_OUTPUT_ENTRY_KEYS, "output")
            if spelling is not None:
                return spelling
            entry_type = str(entry.get("Type") or entry.get("type") or "").strip().casefold()
            attr_keys = {str(k).strip().casefold() for k in entry} - {"type", "attrs"}
            attrs = entry.get("Attrs")
            if attrs is None:
                attrs = entry.get("attrs")
            if isinstance(attrs, dict):
                attr_keys |= {str(k).strip().casefold() for k in attrs}
            elif attrs:
                # Attrs present but not an object this parser can inspect --
                # refuse rather than guess whether it names a destination.
                return refused
            if attr_keys & _BUILD_OUTPUT_DEST_KEYS:
                return refused
            if entry_type in _BUILD_OUTPUT_FS_TYPES:
                return refused
        return None
    if "=" not in stripped:
        if stripped == "-" or stripped.startswith(_BUILD_OUTPUT_PATH_PREFIXES):
            return refused
        return _image_name_deny("output", value)
    seen_type = ""
    attr_keys = set()
    for directive in stripped.split(","):
        item = directive.strip()
        if not item:
            continue
        name, sep, attr_value = item.partition("=")
        key = name.strip().casefold()
        if not sep or not _OUTPUT_ATTR_RE.fullmatch(key):
            return refused
        if key == "type":
            seen_type = attr_value.strip().casefold()
        else:
            attr_keys.add(key)
    if attr_keys & _BUILD_OUTPUT_DEST_KEYS:
        return refused
    if seen_type in _BUILD_OUTPUT_FS_TYPES:
        return refused
    return None


def _build_query_deny(query: dict[str, list[str]]) -> Deny | None:
    """Allow-list the build query: anything not enumerated is refused."""
    for key, values in query.items():
        casefolded = key.casefold()
        what = _BUILD_DENIED_PARAMS.get(casefolded)
        if what is not None:
            if any(not _is_empty_value(v) for v in values):
                return Deny(f"denied-build-parameter: {what} ({key}) is refused")
            continue
        if casefolded == "networkmode":
            for value in values:
                if value.strip() in _BUILD_NETWORKMODE_INTS:
                    continue
                if value.strip().casefold() in _BUILD_NETWORKMODE_KEYWORDS:
                    continue
                return Deny(f"network: build networkmode={value} is refused")
            continue
        if casefolded == "nsoptions":
            for value in values:
                denial = _nsoptions_deny(value)
                if denial is not None:
                    return denial
            continue
        if casefolded in ("output", "outputs"):
            for value in values:
                denial = _build_output_deny(value)
                if denial is not None:
                    return denial
            continue
        if casefolded in _BUILD_IMAGE_NAME_PARAMS:
            for value in values:
                denial = _image_name_deny(key, value)
                if denial is not None:
                    return denial
            continue
        if casefolded == "isolation":
            for value in values:
                if value.casefold() not in _BUILD_ISOLATION_ALLOWED:
                    return Deny(
                        f"isolation: build isolation={value} is refused; only the default OCI isolation is allowed"
                    )
            continue
        if casefolded == "idmappingoptions":
            for value in values:
                denial = _idmapping_deny(value)
                if denial is not None:
                    return denial
            continue
        if casefolded == "dockerfile":
            for value in values:
                denial = _dockerfile_deny(value)
                if denial is not None:
                    return denial
            continue
        if casefolded == "additionalbuildcontexts":
            for value in values:
                denial = _build_contexts_deny(value)
                if denial is not None:
                    return denial
            continue
        if casefolded not in _BUILD_ALLOWED_PARAMS:
            return Deny(f"denied-build-parameter: {key} is not accepted by the gateway")
    return None


def _label_build(req: Request, ctx: PolicyContext, *, libpod: bool) -> Deny | None:
    """Inject the project label into the build query, in the shape that API takes.

    The compat build takes ``labels`` as a JSON object; libpod's takes a
    JSON array of ``k=v`` strings. The shape the client sent wins when it
    sent one, so a client using the other spelling than its URL suggests
    still gets a body its daemon can parse.
    """
    raw_labels = _first(req.query, "labels")
    try:
        labels = loads(raw_labels) if raw_labels else ([] if libpod else {})
    except _json.JSONDecodeError as exc:
        return Deny(f"malformed: build labels is not valid JSON: {exc}")
    if isinstance(labels, list):
        as_list = [str(item) for item in labels]
        as_list.append(f"{LABEL_KEY}={ctx.slug}")
        req.query["labels"] = [_json.dumps(as_list, separators=(",", ":"))]
        return None
    if not isinstance(labels, dict):
        return Deny("malformed: build labels must be a JSON object")
    req.query["labels"] = [_json.dumps(with_label(labels, ctx.slug), separators=(",", ":"))]
    return None


def _inject_build_proxy(query: dict[str, list[str]], ctx: PolicyContext) -> Deny | None:
    """Put the egress proxy into ``buildargs`` so ``RUN`` obeys it too.

    Client-supplied values for the same names are dropped first, exactly
    as the create rewrite does for ``Env``. podman's own ``httpproxy=1``
    (the daemon adding *its* proxy variables) is turned off for the same
    reason: the gateway decides the container's egress.
    """
    if not ctx.proxy_env or ctx.egress_mode == "off":
        return None
    raw = _first(query, "buildargs")
    try:
        args = loads(raw) if raw else {}
    except _json.JSONDecodeError as exc:
        return Deny(f"malformed: build buildargs is not valid JSON: {exc}")
    if not isinstance(args, dict):
        return Deny("malformed: build buildargs must be a JSON object")
    merged = {k: v for k, v in args.items() if str(k).casefold() not in _PROXY_VARS_CASEFOLD}
    merged.update(ctx.proxy_env)
    query["buildargs"] = [_json.dumps(merged, separators=(",", ":"))]
    if "httpproxy" in query:
        query["httpproxy"] = ["0"]
    return None


_LABELLED_CREATES = frozenset(
    {
        (Family.CONTAINERS, "create"),
        (Family.PODS, "create"),
        (Family.VOLUMES, "create"),
        (Family.NETWORKS, "create"),
    }
)


def _query_names(query: dict[str, list[str]]) -> list[str]:
    # podman matches query parameter names case-insensitively.
    return [v for k, vs in query.items() if k.casefold() == "name" for v in vs]


def _reserved_deny(req: Request, r: Route) -> Deny | None:
    """Names and labels only the gateway gives its own resources (``builder.py``).

    A client may not name a container or volume like a managed BuildKit
    builder -- of this project or any other -- nor rename one to such a
    name, mount a builder's state volume, or set a label under
    ``org.apache.magpie.`` other than the project label, so that nothing it
    creates through the gateway can pass for the builder.
    """
    key = (r.family, r.action)
    body = req.body if isinstance(req.body, dict) else {}
    if key in _LABELLED_CREATES:
        for field, value in body.items():
            if str(field).casefold() == "labels":
                denied = reserved_label_deny(value)
                if denied is not None:
                    return denied
        names = [*_query_names(req.query), *(v for k, v in body.items() if str(k).casefold() == "name")]
        for name in names:
            denied = reserved_name_deny(name, r.family.value.rstrip("s"))
            if denied is not None:
                return denied
        # A pod create names its infra container too (libpod's
        # PodSpecGenerator ``infra_name``).
        for k, v in body.items():
            if str(k).casefold() == "infra_name":
                denied = reserved_name_deny(v, "container")
                if denied is not None:
                    return denied
    if key == (Family.VOLUMES, "remove"):
        # podman's `volume rm --force` also removes every container using the
        # volume, the builder among them.
        denied = reserved_name_deny(r.name, "volume")
        if denied is not None:
            return Deny(
                f"managed-builder: volume {r.name} is the gateway's BuildKit state; it cannot be removed"
            )
    if key == (Family.CONTAINERS, "rename"):
        for name in _query_names(req.query):
            denied = reserved_name_deny(name, "container")
            if denied is not None:
                return denied
    if r.family is Family.BUILD:
        for k, values in req.query.items():
            if k.casefold() != "labels":
                continue
            for raw in values:
                try:
                    parsed = loads(raw) if raw else None
                except _json.JSONDecodeError as exc:
                    return Deny(f"malformed: build labels is not valid JSON: {exc}")
                denied = reserved_label_deny(parsed)
                if denied is not None:
                    return denied
    return None


def decide(req: Request, ctx: PolicyContext) -> Allow | Deny:
    try:
        return _decide(req, ctx)
    except TypeError, AttributeError, ValueError, KeyError:
        return Deny("malformed: unexpected request shape")


def _decide(req: Request, ctx: PolicyContext) -> Allow | Deny:
    if _path_is_malformed(req.path):
        return Deny("malformed: path is not normalised")

    r = _route(req.method, req.path)
    if r.family is Family.DENIED:
        return Deny(f"denied-endpoint: {r.action} is not available through the gateway")
    if r.family is Family.UNKNOWN or r.action == "unknown":
        return Deny(f"unknown-endpoint: {req.method} {req.path} is not available through the gateway")

    key = (r.family, r.action)
    if key in _DENIED_ACTIONS:
        return Deny(f"denied-endpoint: {r.action} is not available through the gateway")
    for name in req.query:
        if name.casefold() in _DENIED_QUERY_PARAMS:
            return Deny(f"denied-query: {name} is not available through the gateway")
    if key == (Family.PODS, "prune"):
        # podman takes no filters on this call, so it cannot be limited to
        # the project the way the other prunes are.
        return Deny("denied-endpoint: pod prune cannot be limited to this project; remove pods by name")
    query_denied = query_violation(req.query, _SINGLE_VALUE_QUERY_PARAMS)
    if query_denied is not None:
        return query_denied
    reserved = _reserved_deny(req, r)
    if reserved is not None:
        return reserved
    if key in ((Family.CONTAINERS, "create"), (Family.PODS, "create")):
        denied = check_create(req.body, ctx, libpod=r.libpod)
        if denied:
            return denied
        # check_create only returns None for a body that is already a dict
        # (see its docstring); this narrows the type for apply_create_rewrites
        # without pre-filtering req.body before check_create sees it (I4).
        assert isinstance(req.body, dict)
        for volume in named_volumes(req.body, r.libpod):
            reserved_volume = reserved_name_deny(volume, "volume")
            if reserved_volume is not None:
                return reserved_volume
        req.body = apply_create_rewrites(req.body, ctx, libpod=r.libpod)
        return Allow(req, r)
    if key in ((Family.VOLUMES, "create"), (Family.NETWORKS, "create")):
        if not isinstance(req.body, dict):
            return Deny("malformed: request body must be a JSON object")
        network = r.family is Family.NETWORKS
        spelling_violation = resource_create_spelling_violation(req.body, r.libpod, network=network)
        if spelling_violation is not None:
            return spelling_violation
        check = check_network_create if network else check_volume_create
        driver_denied = check(req.body, libpod=r.libpod)
        if driver_denied is not None:
            return driver_denied
        body = dict(req.body)
        # The label goes into the spelling the client used (remote podman
        # sends `Labels` to the libpod volume route), so the body never
        # carries two spellings of it.
        k = next((key for key in body if key.casefold() == "labels"), "labels" if r.libpod else "Labels")
        body[k] = with_label(body.get(k), ctx.slug)
        req.body = body
        return Allow(req, r)
    if key in ((Family.CONTAINERS, "exec"), (Family.PODS, "exec")):
        exec_denied = check_exec_create(req.body)
        if exec_denied is not None:
            return exec_denied
    if key in ((Family.CONTAINERS, "update"), (Family.PODS, "update")):
        update_denied = check_update(req.body)
        if update_denied is not None:
            return update_denied
    if key == (Family.NETWORKS, "connect") and isinstance(req.body, dict):
        for field, settings in req.body.items():
            if str(field).casefold() == "endpointconfig":
                endpoint_denied = check_endpoint_settings(settings, "EndpointConfig")
                if endpoint_denied is not None:
                    return endpoint_denied
    if r.family is Family.BUILD:
        build_denied = _build_query_deny(req.query)
        if build_denied is not None:
            return build_denied
        if ctx.egress_mode == "require":
            # The daemon fetches what a Dockerfile names (`ADD <url>`) itself,
            # and the Dockerfile sits in the context, which is not read here.
            return Deny("egress-required: a build cannot be held to the egress gateway; pull a built image")
        _ensure_build_network(req.query)
        label_denied = _label_build(req, ctx, libpod=r.libpod)
        if label_denied is not None:
            return label_denied
        proxy_denied = _inject_build_proxy(req.query, ctx)
        if proxy_denied is not None:
            return proxy_denied
        return Allow(req, r)

    if key in LIST_LIKE:
        raw_filters = _first(req.query, "filters")
        try:
            merged = merge_filters(raw_filters, ctx.slug, replace_label=key == (Family.SYSTEM, "events"))
            if key == (Family.IMAGES, "prune"):
                f = _json.loads(merged)
                f["dangling"] = ["true"]
                merged = _json.dumps(f, separators=(",", ":"))
        except (ValueError, TypeError) as exc:
            return Deny(f"malformed: {exc}")
        req.query["filters"] = [merged]
        return Allow(req, r)

    if key == (Family.CONTAINERS, "commit") and r.name is None:
        # The compat spelling: the container is in the query.
        container = _first(req.query, "container")
        if not container:
            return Deny("malformed: commit needs a container")
        return Allow(req, r, label_check=container, name_in_query="container")
    if key == (Family.IMAGES, "pull"):
        image_denied = _image_query_deny(
            req.query, _LIBPOD_PULL_ALLOWED_PARAMS if r.libpod else _IMAGE_CREATE_ALLOWED_PARAMS
        )
        if image_denied is not None:
            return image_denied
    if key == (Family.IMAGES, "load"):
        image_denied = _image_query_deny(req.query, _IMAGE_LOAD_ALLOWED_PARAMS)
        if image_denied is not None:
            return image_denied
    if key == (Family.IMAGES, "pull") and r.libpod:
        # libpod lets the client turn registry TLS verification off for one
        # pull; Docker leaves that to the daemon's own configuration.
        for value in req.query.get("tlsVerify", []):
            if value.strip().lower() not in ("true", "1"):
                return Deny("tls-verify: a pull with tlsVerify off is not allowed through the gateway")
    if r.family is Family.IMAGES and r.action in _IMAGE_READS:
        return Allow(req, r)
    if key in ACT_BY_NAME:
        return Allow(req, r, label_check=r.name)
    if r.name is not None:
        # Fail closed: any other named route (a verb ``routes._VERBS`` knows
        # about but this module's tables do not yet enumerate) still gets
        # label-checked by name. The bare ``Allow`` below is reached only by
        # unnamed routes (system endpoints, bare-family list calls already
        # handled above).
        return Allow(req, r, label_check=r.name)
    return Allow(req, r)
