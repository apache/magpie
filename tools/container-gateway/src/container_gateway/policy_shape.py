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
"""Key-spelling rules and allow-lists for create, exec and update bodies.

Both dockerd and podman decode JSON with Go's ``encoding/json``: object
keys match struct fields case-insensitively, and when two keys collide
under that comparison the last one wins. A client can therefore smuggle
a policy-relevant field past every check in ``policy.py`` by spelling it
differently than the checks look for (``hostconfig`` instead of
``HostConfig``, ``PRIVILEGED`` instead of ``Privileged``), or can make
the gateway rewrite one spelling of a field while the daemon honours a
second, client-supplied spelling of the same field (``Labels`` and
``labels`` both present).

This module is pure and stateless: it only inspects key spellings, never
values. The per-level check itself is ``canonical.key_violation``; this
module says which ``KeySet`` applies at each level of each body shape. It is split out of ``policy.py`` to keep that module below the
file's target size.
"""

from typing import Any

from .canonical import OPEN, Deny, KeySet, key_violation

# The top level of each create shape and compat's ``HostConfig`` take
# their known keys from the allow-lists further down (``_COMPAT_TOP``,
# ``_COMPAT_HOSTCONFIG``, ``_LIBPOD_TOP``): every key the gateway accepts
# there has one canonical spelling, so every rule's exact-case read sees
# the field the daemon decodes. The nested levels below are open unless
# marked closed: the gateway models only the members it reads, and passes
# the rest through.

COMPAT_MOUNT_KEYS = frozenset(
    {"Type", "Source", "Target", "ReadOnly", "BindOptions", "VolumeOptions", "TmpfsOptions"}
)

COMPAT_PORT_BINDING_KEYS = frozenset({"HostIp", "HostPort"})

# moby's ``LogConfig``: a driver name and its option map. Closed, because
# the struct has no other member; the option map's own keys are an
# allow-list in policy.py.
LOG_CONFIG_KEYS = KeySet(frozenset({"Type", "Config"}), closed=True)

# moby's ``NetworkingConfig`` has one member; its ``EndpointsConfig`` is a
# map keyed by network name, so only collisions count there.
NETWORKING_CONFIG_KEYS = KeySet(frozenset({"EndpointsConfig"}), closed=True)

# moby's ``EndpointSettings``: an ``EndpointsConfig`` value, and the
# ``EndpointConfig`` of a network connect. Closed: the clients marshal the
# whole struct, zero values included, and it has no other member.
ENDPOINT_SETTINGS_KEYS = KeySet(
    frozenset(
        {
            "IPAMConfig",
            "Links",
            "Aliases",
            "MacAddress",
            "DriverOpts",
            "GwPriority",
            "NetworkID",
            "EndpointID",
            "Gateway",
            "IPAddress",
            "IPPrefixLen",
            "IPv6Gateway",
            "GlobalIPv6Address",
            "GlobalIPv6PrefixLen",
            "DNSNames",
        }
    ),
    closed=True,
)

LIBPOD_MOUNT_KEYS = frozenset({"type", "source", "destination", "options"})

LIBPOD_PORTMAPPING_KEYS = frozenset({"host_ip", "host_port", "container_port", "protocol", "range"})

# The six libpod namespace objects (``{"nsmode": "...", "value": "..."}``):
# NetworkMode's libpod sibling ``netns`` is namespace-shaped too, so it is
# inspected the same way even though the network check itself lives in
# policy.py.
NAMESPACE_OBJECT_FIELDS = ("pidns", "ipcns", "utsns", "userns", "cgroupns", "netns")
NAMESPACE_OBJECT_KEYS = frozenset({"nsmode", "value"})

# libpod's ``image_volumes`` entries (podman's ``specgen.ImageVolume``),
# whose ``Destination`` the bind-split rewrite reads.
LIBPOD_IMAGE_VOLUME_KEYS = frozenset({"Source", "Destination", "ReadWrite", "subPath"})

# libpod's top-level named-volume list: ``volumes: [{"Name": ..., "Dest": ...}]``.
# Mixed-case keys inside an otherwise snake_case body — that is podman's own
# SpecGenerator shape, not a spelling choice made here.
LIBPOD_VOLUME_KEYS = frozenset({"Name", "Dest", "Options"})

# The volume and network create bodies, closed: every member of each
# daemon's struct, so an unknown key is refused rather than forwarded.
#
# moby's ``volume.CreateOptions``.
VOLUME_COMPAT_KEYS = KeySet(
    frozenset({"Name", "Driver", "DriverOpts", "Labels", "ClusterVolumeSpec"}), closed=True
)
# podman's ``entities.VolumeCreateOptions`` has no JSON tags, so remote
# podman sends the Go field names (podman 6.2.1: ``Name``, ``Driver``,
# ``Label``, ``Labels``, ``Options``, ``IgnoreIfExists``, ``UID``, ``GID``).
# The lowercase spellings of the four fields the gateway has always read are
# accepted too; a body that carries both spellings of one is still refused.
VOLUME_LIBPOD_KEYS = KeySet(
    frozenset(
        {
            "Name",
            "name",
            "Driver",
            "driver",
            "Label",
            "Labels",
            "labels",
            "Options",
            "options",
            "IgnoreIfExists",
            "UID",
            "GID",
        }
    ),
    closed=True,
)
# moby's ``network.CreateRequest``.
NETWORK_COMPAT_KEYS = KeySet(
    frozenset(
        {
            "Name",
            "CheckDuplicate",
            "Driver",
            "Scope",
            "EnableIPv4",
            "EnableIPv6",
            "IPAM",
            "Internal",
            "Attachable",
            "Ingress",
            "ConfigOnly",
            "ConfigFrom",
            "Options",
            "Labels",
        }
    ),
    closed=True,
)
# moby's ``network.IPAM`` and its ``IPAMConfig`` entries.
NETWORK_IPAM_KEYS = KeySet(frozenset({"Driver", "Config", "Options"}), closed=True)
NETWORK_IPAM_CONFIG_KEYS = KeySet(
    frozenset({"Subnet", "IPRange", "Gateway", "AuxiliaryAddresses"}), closed=True
)
# podman's ``types.Network``, which remote ``podman network create`` sends
# whole (``id`` and ``created`` included), and its ``subnets`` entries.
NETWORK_LIBPOD_KEYS = KeySet(
    frozenset(
        {
            "name",
            "id",
            "driver",
            "network_interface",
            "created",
            "subnets",
            "routes",
            "ipv6_enabled",
            "internal",
            "dns_enabled",
            "network_dns_servers",
            "options",
            "ipam_options",
            "labels",
        }
    ),
    closed=True,
)
NETWORK_LIBPOD_SUBNET_KEYS = KeySet(frozenset({"subnet", "gateway", "lease_range"}), closed=True)


def _spelling_violation_in(obj: dict[str, Any], known: frozenset[str] | KeySet) -> Deny | None:
    """``canonical.key_violation`` for one object level.

    ``known`` may carry more than one accepted spelling for the same
    casefolded name (``networks`` and ``Networks``): podman's own
    SpecGenerator renamed that field's JSON tag between releases, so both
    spellings are canonical for some client the gateway must serve. A body
    carrying *both* at once is still refused as a collision.
    """
    keys = known if isinstance(known, KeySet) else KeySet(known)
    return key_violation(obj, keys)


def object_spelling_violation(obj: dict[str, Any], known: frozenset[str]) -> Deny | None:
    """``_spelling_violation_in`` for callers outside this module.

    Used by the exec / update body checks in ``policy.py``, whose bodies
    are a single flat object rather than the nested create shape
    ``canonical_spelling_violation`` walks.
    """
    return _spelling_violation_in(obj, known)


def canonical_spelling_violation(body: dict[str, Any], libpod: bool) -> Deny | None:
    """Deny a body carrying a case-variant or duplicate spelling of a known field.

    Inspected objects: the top-level body, ``HostConfig`` (compat only),
    every entry of ``Mounts`` / ``mounts``, every entry of the
    ``PortBindings`` value lists / ``portmappings``, every libpod namespace
    object (``pidns``/``ipcns``/``utsns``/``userns``/``cgroupns``/``netns``),
    every entry of libpod ``volumes`` and ``image_volumes``, libpod
    ``networks`` (collision-only: a map keyed by network name), compat
    ``HostConfig.LogConfig`` (closed), ``NetworkingConfig`` (closed) and its
    ``EndpointsConfig`` (collision-only).
    """
    if libpod:
        violation = _spelling_violation_in(body, _LIBPOD_TOP)
        if violation is not None:
            return violation
        for mount in body.get("mounts") or []:
            if isinstance(mount, dict):
                violation = _spelling_violation_in(mount, LIBPOD_MOUNT_KEYS)
                if violation is not None:
                    return violation
        for mapping in body.get("portmappings") or []:
            if isinstance(mapping, dict):
                violation = _spelling_violation_in(mapping, LIBPOD_PORTMAPPING_KEYS)
                if violation is not None:
                    return violation
        for volume in body.get("volumes") or []:
            if isinstance(volume, dict):
                violation = _spelling_violation_in(volume, LIBPOD_VOLUME_KEYS)
                if violation is not None:
                    return violation
        for volume in body.get("image_volumes") or []:
            if isinstance(volume, dict):
                violation = _spelling_violation_in(volume, LIBPOD_IMAGE_VOLUME_KEYS)
                if violation is not None:
                    return violation
        for field in NAMESPACE_OBJECT_FIELDS:
            namespace_obj = body.get(field)
            if isinstance(namespace_obj, dict):
                violation = _spelling_violation_in(namespace_obj, NAMESPACE_OBJECT_KEYS)
                if violation is not None:
                    return violation
        for key in ("networks", "Networks"):
            networks = body.get(key)
            if isinstance(networks, dict):
                violation = _spelling_violation_in(networks, OPEN)
                if violation is not None:
                    return violation
        return None

    violation = _spelling_violation_in(body, _COMPAT_TOP)
    if violation is not None:
        return violation

    host_config = body.get("HostConfig")
    if isinstance(host_config, dict):
        violation = _spelling_violation_in(host_config, _COMPAT_HOSTCONFIG)
        if violation is not None:
            return violation
        log_config = host_config.get("LogConfig")
        if isinstance(log_config, dict):
            violation = key_violation(log_config, LOG_CONFIG_KEYS, "LogConfig")
            if violation is not None:
                return violation
        for mount in host_config.get("Mounts") or []:
            if isinstance(mount, dict):
                violation = _spelling_violation_in(mount, COMPAT_MOUNT_KEYS)
                if violation is not None:
                    return violation
        port_bindings = host_config.get("PortBindings")
        if isinstance(port_bindings, dict):
            for bindings in port_bindings.values():
                for binding in bindings or []:
                    if isinstance(binding, dict):
                        violation = _spelling_violation_in(binding, COMPAT_PORT_BINDING_KEYS)
                        if violation is not None:
                            return violation

    networking_config = body.get("NetworkingConfig")
    if isinstance(networking_config, dict):
        violation = key_violation(networking_config, NETWORKING_CONFIG_KEYS, "NetworkingConfig")
        if violation is not None:
            return violation
        endpoints_config = networking_config.get("EndpointsConfig")
        if isinstance(endpoints_config, dict):
            violation = _spelling_violation_in(endpoints_config, OPEN)
            if violation is not None:
                return violation

    return None


def resource_create_spelling_violation(
    body: dict[str, Any], libpod: bool, *, network: bool = False
) -> Deny | None:
    """Key check for a volume/network create body.

    Mirrors ``canonical_spelling_violation`` for containers/pods: without
    it, a second spelling of the label field (``labels`` *and* ``Labels``
    both present, or ``LABELS``) would let a client's value collide with
    the gateway's injected project label under the daemon's
    case-insensitive JSON decode. Both bodies are closed, so a key neither
    daemon's struct has is refused too, and so are the nested IPAM and
    subnet objects of a network create.
    """
    if network:
        violation = key_violation(body, NETWORK_LIBPOD_KEYS if libpod else NETWORK_COMPAT_KEYS)
        if violation is not None:
            return violation
        if libpod:
            for subnet in _dict_entries(body.get("subnets")):
                violation = key_violation(subnet, NETWORK_LIBPOD_SUBNET_KEYS, "subnets")
                if violation is not None:
                    return violation
            return None
        ipam = body.get("IPAM")
        if isinstance(ipam, dict):
            violation = key_violation(ipam, NETWORK_IPAM_KEYS, "IPAM")
            if violation is not None:
                return violation
            for config in _dict_entries(ipam.get("Config")):
                violation = key_violation(config, NETWORK_IPAM_CONFIG_KEYS, "IPAM.Config")
                if violation is not None:
                    return violation
        return None
    return key_violation(body, VOLUME_LIBPOD_KEYS if libpod else VOLUME_COMPAT_KEYS)


def _dict_entries(value: Any) -> list[dict[str, Any]]:
    """The object entries of a list value; a non-list or non-object entry is the value check's to refuse."""
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


# --- The create-body allow-list ----------------------------------------
#
# The posture is an allow-list, not a deny-list: a create body may carry
# only the fields enumerated here, and every other key is refused as
# ``unknown-field``. A deny-list over an unbounded JSON body cannot be
# right by construction -- both daemons grow fields faster than this
# policy can learn them, and several of the ones already shipped (libpod
# ``rootfs``, ``overlay_volumes``, ``env_host``, ``log_configuration``)
# turn a container into host access on their own.
#
# The cost of the posture is that a field the gateway has not learned is
# unavailable through it until it is added here; that is deliberate and
# documented in the tool's "Limits and residual risks" section.
#
# The three sets below are merged into one casefolded allow-list applied
# to the top level of both shapes and to compat's ``HostConfig``. They are
# not kept apart per position because the policy already reads both
# shapes' spellings out of both positions unconditionally (see the module
# docstring in policy.py): a field in the "wrong" position is inert for
# the daemon, which decodes into one struct or the other, and splitting
# the tables would only add a way for the two halves to disagree. The one
# exception is a HostConfig member at the top of a compat body, which an
# older dockerd does read: ``body_level_host_config_violation`` refuses it.

# moby's container.Config plus the create request's own keys. Every one of
# these is sent (at its Go zero value) by a plain ``docker run``.
COMPAT_TOP_ALLOWED = frozenset(
    {
        "ArgsEscaped",
        "AttachStderr",
        "AttachStdin",
        "AttachStdout",
        "Cmd",
        "Domainname",
        "Entrypoint",
        "Env",
        "ExposedPorts",
        "Healthcheck",
        "HostConfig",
        "Hostname",
        "Image",
        "Labels",
        "MacAddress",
        "NetworkDisabled",
        "NetworkingConfig",
        "OnBuild",
        "OpenStdin",
        "Platform",
        "Shell",
        "StdinOnce",
        "StopSignal",
        "StopTimeout",
        "Tty",
        "User",
        "Volumes",
        "WorkingDir",
        "name",
    }
)

# moby's container.HostConfig. The dangerous members are in the table
# above's company only by name: they stay in this set because a real
# ``docker run`` sends every one of them at its zero value, and the
# value-level rules in policy.py are what actually refuse them.
COMPAT_HOSTCONFIG_ALLOWED = frozenset(
    {
        "Annotations",
        "AutoRemove",
        "Binds",
        "BlkioDeviceReadBps",
        "BlkioDeviceReadIOps",
        "BlkioDeviceWriteBps",
        "BlkioDeviceWriteIOps",
        "BlkioWeight",
        "BlkioWeightDevice",
        "CapAdd",
        "CapDrop",
        "Capabilities",
        "Cgroup",
        "CgroupParent",
        "CgroupnsMode",
        "ConsoleSize",
        "ContainerIDFile",
        "CpuCount",
        "CpuPercent",
        "CpuPeriod",
        "CpuQuota",
        "CpuRealtimePeriod",
        "CpuRealtimeRuntime",
        "CpuShares",
        "CpusetCpus",
        "CpusetMems",
        "DeviceCgroupRules",
        "DeviceRequests",
        "Devices",
        "Dns",
        "DnsOptions",
        "DnsSearch",
        "ExtraHosts",
        "GroupAdd",
        "IOMaximumBandwidth",
        "IOMaximumIOps",
        "Init",
        "IpcMode",
        "Isolation",
        "KernelMemory",
        "KernelMemoryTCP",
        "Links",
        "LogConfig",
        "MaskedPaths",
        "Memory",
        "MemoryReservation",
        "MemorySwap",
        "MemorySwappiness",
        "Mounts",
        "NanoCpus",
        "NetworkMode",
        "OomKillDisable",
        "OomScoreAdj",
        "PidMode",
        "PidsLimit",
        "PortBindings",
        "Privileged",
        "PublishAllPorts",
        "ReadonlyPaths",
        "ReadonlyRootfs",
        "RestartPolicy",
        "Runtime",
        "SecurityOpt",
        "ShmSize",
        "StorageOpt",
        "Sysctls",
        "Tmpfs",
        "UTSMode",
        "Ulimits",
        "UsernsMode",
        "VolumeDriver",
        "VolumesFrom",
    }
)

# podman's SpecGenerator (container create) and PodSpecGenerator (pod
# create). Taken from the bodies podman 6.1's remote client actually
# sends, plus the SpecGenerator members a flag can set.
LIBPOD_TOP_ALLOWED = frozenset(
    {
        "Networks",
        "annotations",
        "apparmor_profile",
        "cap_add",
        "cap_drop",
        "cgroup_parent",
        "cgroupns",
        "cgroups_mode",
        "command",
        "conmon_pid_file",
        "containerCreateCommand",
        "dependencyContainers",
        "device_cgroup_rule",
        "devices",
        "dns_option",
        "dns_search",
        "dns_server",
        "entrypoint",
        "env",
        "env_merge",
        "expose",
        "groups",
        "healthLogDestination",
        "healthMaxLogCount",
        "healthMaxLogSize",
        "health_check_on_failure_action",
        "health_config",
        "healthconfig",
        "startupHealthConfig",
        "base_hosts_file",
        "hostadd",
        "hostname",
        "hostusers",
        "httpproxy",
        "idmappings",
        "image",
        "image_arch",
        "image_os",
        "image_variant",
        "image_volume_mode",
        "image_volumes",
        "init",
        "init_container_type",
        "ipcns",
        "labels",
        "manage_password",
        "mask",
        "mounts",
        "name",
        "netns",
        "networkOrder",
        "networks",
        "no_hosts",
        "no_new_privileges",
        "oci_runtime",
        "oom_score_adj",
        "passwd_entry",
        "pidns",
        "pod",
        "portmappings",
        "privileged",
        "publish_image_ports",
        "raw_image_name",
        "read_only_filesystem",
        "read_write_tmpfs",
        "remove",
        "remove_image",
        "resource_limits",
        "restart_policy",
        "restart_tries",
        "sdnotifyMode",
        "seccomp_policy",
        "seccomp_profile_path",
        "security_opt",
        "selinux_opts",
        "shm_size",
        "shm_size_systemd",
        "static_ip",
        "static_ipv6",
        "static_mac",
        "stdin",
        "stop_signal",
        "stop_timeout",
        "sysctl",
        "systemd",
        "terminal",
        "timeout",
        "timezone",
        "umask",
        "unified",
        "unmask",
        "unsetenv",
        "unsetenvall",
        "use_image_hostname",
        "use_image_hosts",
        "use_image_resolve_conf",
        "user",
        "userns",
        "utsns",
        "volatile",
        "volumes",
        "volumes_from",
        "weight_device",
        "work_dir",
        # ``podman run --ulimit`` (and every run at all when containers.conf
        # sets ``default_ulimits``); the camelCase device-limit members of
        # podman's resource spec, which the snake_case spellings above miss.
        "r_limits",
        "weightDevice",
        "throttleReadBpsDevice",
        "throttleWriteBpsDevice",
        "throttleReadIOPSDevice",
        "throttleWriteIOPSDevice",
        "personality",
        # PodSpecGenerator's own members (pod create shares this policy).
        "exit_policy",
        "infra_command",
        "infra_image",
        "infra_name",
        "no_infra",
        "no_manage_hostname",
        "no_manage_hosts",
        "no_manage_resolv_conf",
        "pid",
        "pod_create_command",
        "serviceContainerID",
        "share_parent",
        "shared_namespaces",
    }
)

# Fields refused with a reason of their own rather than a bare
# ``unknown-field``. Each is refused only when it carries a *set* value:
# both CLIs serialise the zero value of every member of their create
# struct on every request (``"env_host": false``, ``"log_configuration":
# {}``), so refusing on mere presence would refuse every create.
#
# Keys are casefolded, because that is the only form ``allow_list_violation``
# looks them up by: a mixed-case key here would be reachable only by a
# client that spelled the field exactly that way, and ``LINKS`` -- which
# Go's decoder binds to the same struct field -- would walk past the table
# into the allow-list and be forwarded.
DENIED_CREATE_FIELDS: dict[str, str] = {
    "rootfs": "rootfs: a host path as the container root filesystem is refused",
    "rootfs_overlay": "rootfs: an overlay over a host root filesystem is refused",
    "overlay_volumes": "overlay-volumes: overlay mounts of host paths are refused",
    "env_host": "env-host: exporting the host environment into the container is refused",
    "log_configuration": "log-configuration: a custom log driver can write to a host path and is refused",
    "secret_env": "secrets: daemon secrets are refused",
    "secrets": "secrets: daemon secrets are refused",
    "cni_networks": "network: cni_networks is refused; attach networks through networks",
    "chroot_directories": "chroot-directories: host directories to chroot into are refused",
    "init_path": "init-path: a host path as the container init binary is refused",
    "conmon_pid_file": "pid-file: writing a pid file on the host is refused",
    "infra_conmon_pid_file": "pid-file: writing a pid file on the host is refused",
    "containeridfile": "container-id-file: writing a container id file on the host is refused",
    "links": "links: --link reaches another project's container and is refused",
    "cgroup": "cgroup-parent: joining another container's cgroup is refused",
    "volumedriver": "volume-driver: a custom volume driver is refused",
}

# HostConfig members spelled at the top level of a compat create body.
# Older dockerd releases decode the body into a wrapper that embeds
# HostConfig, and take these from the top level when ``HostConfig`` itself
# is absent. The rules in policy.py read only ``HostConfig``, so a set value here is refused rather
# than forwarded unread.
COMPAT_BODY_LEVEL_HOSTCONFIG_FIELDS = frozenset(
    {name.casefold() for name in COMPAT_HOSTCONFIG_ALLOWED} - {name.casefold() for name in COMPAT_TOP_ALLOWED}
)


def _is_zero_scalar(value: Any) -> bool:
    """``null``, ``false``, ``0`` or ``""``: a value that leaves a HostConfig member at its default."""
    return value is None or (not isinstance(value, (list, dict)) and not value)


def body_level_host_config_violation(body: dict[str, Any]) -> Deny | None:
    """Refuse a compat create body that sets a HostConfig member at its top level.

    Only a zero scalar passes. An empty list or object is refused too,
    because for some members it is a setting rather than the default:
    ``MaskedPaths: []`` unmasks every path the daemon masks by default.
    """
    for key, value in body.items():
        if (
            isinstance(key, str)
            and key.casefold() in COMPAT_BODY_LEVEL_HOSTCONFIG_FIELDS
            and not _is_zero_scalar(value)
        ):
            return Deny(f"host-config: {key} belongs inside HostConfig and is refused at the top level")
    return None


# The known keys of each create shape's top level and of compat's
# ``HostConfig``: the allow-list for that position, in its canonical
# spellings. Open here, because the merged allow-list below is what
# refuses an unknown key (with its own reason). The refused-by-name fields
# are left out: ``allow_list_violation`` refuses a set one in any spelling,
# with its own reason, and an unset one asks the daemon for nothing.
def _known(names: frozenset[str]) -> KeySet:
    return KeySet(frozenset(n for n in names if n.casefold() not in DENIED_CREATE_FIELDS))


_COMPAT_TOP = _known(COMPAT_TOP_ALLOWED)
_COMPAT_HOSTCONFIG = _known(COMPAT_HOSTCONFIG_ALLOWED)
_LIBPOD_TOP = _known(LIBPOD_TOP_ALLOWED)


CREATE_ALLOWED_FIELDS = frozenset(
    name.casefold()
    for name in (
        COMPAT_TOP_ALLOWED | COMPAT_HOSTCONFIG_ALLOWED | LIBPOD_TOP_ALLOWED | frozenset(DENIED_CREATE_FIELDS)
    )
)

# ``POST /containers/<id>/exec``: the whole body, in the one shape both
# APIs use (libpod's exec endpoint takes moby's spelling).
EXEC_KNOWN_KEYS = frozenset(
    {
        "AttachStderr",
        "AttachStdin",
        "AttachStdout",
        "Cmd",
        "ConsoleSize",
        "DetachKeys",
        "Env",
        "Privileged",
        "Tty",
        "User",
        "WorkingDir",
    }
)
EXEC_ALLOWED_FIELDS = frozenset(name.casefold() for name in EXEC_KNOWN_KEYS)

# ``POST /containers/<id>/update``: moby's UpdateConfig, which is
# container.Resources plus RestartPolicy. Nothing here can reach the host;
# everything else in an update body can.
UPDATE_KNOWN_KEYS = frozenset(
    {
        "BlkioDeviceReadBps",
        "BlkioDeviceReadIOps",
        "BlkioDeviceWriteBps",
        "BlkioDeviceWriteIOps",
        "BlkioWeight",
        "BlkioWeightDevice",
        "CpuCount",
        "CpuPercent",
        "CpuPeriod",
        "CpuQuota",
        "CpuRealtimePeriod",
        "CpuRealtimeRuntime",
        "CpuShares",
        "CpusetCpus",
        "CpusetMems",
        "IOMaximumBandwidth",
        "IOMaximumIOps",
        "KernelMemory",
        "KernelMemoryTCP",
        "Memory",
        "MemoryReservation",
        "MemorySwap",
        "MemorySwappiness",
        "NanoCpus",
        "OomKillDisable",
        "PidsLimit",
        "RestartPolicy",
        "Ulimits",
    }
)
UPDATE_ALLOWED_FIELDS = frozenset(name.casefold() for name in UPDATE_KNOWN_KEYS)


def allow_list_violation(
    obj: dict[str, Any], allowed: frozenset[str], *, denied: dict[str, str] | None = None
) -> Deny | None:
    """Refuse a key that is not in ``allowed``, or a ``denied`` one that is set.

    Keys are compared casefolded, because that is how both daemons' JSON
    decoders bind an object key to a struct field: a deny keyed on the
    exact spelling would be sidestepped by ``ROOTFS``. Every ``denied``
    table is therefore keyed casefolded too, and is looked up only that
    way. The canonical-spelling check runs first and refuses a case
    variant of a field the policy reasons about; this check is what
    refuses everything the policy has never heard of.
    """
    denied_fields = DENIED_CREATE_FIELDS if denied is None else denied
    for key, value in obj.items():
        if not isinstance(key, str):
            return Deny("malformed: object keys must be strings")
        casefolded = key.casefold()
        reason = denied_fields.get(casefolded)
        if reason is not None and value:
            return Deny(reason)
        if casefolded not in allowed:
            return Deny(f"unknown-field: {key} is not accepted by the gateway")
    return None
