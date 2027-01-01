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
"""The gateway's policy: what a request may ask for, and what it gets rewritten to.

Everything here is a pure function over parsed requests, with one
exception: ``resolve_bind_source`` stats the host filesystem (it follows
symlinks to decide whether a bind source resolves under a bind root).
Nothing here talks to the backend; the label pre-check that needs
backend I/O lives in relay.py. Canonical-spelling enforcement (case and
duplicate-key ambiguity) lives in ``policy_shape.py``, imported below.

``check_create`` is defensively layered: a total shape guard denies a
non-dict body outright, ``_malformed_shape`` type-guards every field the
rest of the checks read (in both shapes, regardless of which one the URL
says — several checks below read both spellings unconditionally, so the
guard must too), the spelling check then runs, and a final
``try/except`` backstop denies with a generic reason rather than letting
any residual exception cross this function. ``apply_create_rewrites`` is
not similarly hardened: its contract is that the relay calls it only
after ``check_create`` returned ``None`` for the same body and ``libpod``
flag, and it does not re-validate what ``check_create`` already accepted.
"""

import copy
import os
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .canonical import CATALOG_ANCHOR, key_violation
from .labels import with_label
from .layers import git_common_dir
from .policy_shape import (
    CREATE_ALLOWED_FIELDS,
    ENDPOINT_SETTINGS_KEYS,
    EXEC_ALLOWED_FIELDS,
    EXEC_KNOWN_KEYS,
    UPDATE_ALLOWED_FIELDS,
    UPDATE_KNOWN_KEYS,
    Deny,
    allow_list_violation,
    body_level_host_config_violation,
    canonical_spelling_violation,
    object_spelling_violation,
    resource_create_spelling_violation,
)

__all__ = [
    "CATALOG_ANCHOR",
    "NETWORK_MODE_KEYWORDS",
    "PROXY_VARS",
    "Deny",
    "PolicyContext",
    "apply_create_rewrites",
    "check_container_binds",
    "check_create",
    "check_endpoint_settings",
    "check_exec_create",
    "check_network_create",
    "check_update",
    "check_volume_create",
    "has_bind_mount",
    "has_host_bind",
    "inherits_restart",
    "named_containers",
    "named_networks",
    "named_pods",
    "named_volumes",
    "resolve_bind_source",
    "resource_create_spelling_violation",
    "restart_deny",
    "restart_policy_set",
    "restarts_itself",
    "write_protected_paths",
]

PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
_PROXY_VARS_CASEFOLD = frozenset(v.casefold() for v in PROXY_VARS)

# PidMode / IpcMode / UTSMode / UsernsMode / CgroupnsMode and their libpod
# equivalents (pidns / ipcns / utsns / userns / cgroupns): an allow-list, not
# a deny-list, so an unrecognised mode (a new backend feature, a typo, an
# attempt at obfuscation) is refused rather than silently passed through.
_NAMESPACE_ALLOWED_MODES = frozenset({"", "private", "pod", "auto", "keep-id", "nomap", "shareable"})

# A dict-shaped namespace mode (``{"nsmode": ..., "value": ...}``) whose keys
# are not a subset of this set is not a namespace object the policy
# recognises; `_nsmode()` maps it to a sentinel that is in no allow-list, so
# the namespace/network rule denies it even if the spelling check (which
# would normally catch a case-variant or extra key first) were skipped.
_NSMODE_OBJECT_KEYS = frozenset({"nsmode", "value"})
_NSMODE_MALFORMED_SENTINEL = "<malformed>"

# NetworkMode / netns: a fixed set of safe keywords is allowed outright
# (exact match, casefolded); anything that casefold-starts with one of these
# prefixes targets a host, foreign, or otherwise unsafe namespace and is
# refused regardless of spelling case; everything else must look like a
# real network name (see ``_NETWORK_NAME_RE``) to be treated as a named
# network, allowed here and left to the relay's label check (Task 9).
_NETWORK_MODE_KEYWORDS = frozenset(
    {"", "default", "bridge", "none", "private", "slirp4netns", "pasta", "pod"}
)
# The same set under a public name: the build-query check in decisions.py
# allows exactly these (minus ``host``, which is not in the set to begin
# with) as a build's ``networkmode``.
NETWORK_MODE_KEYWORDS = _NETWORK_MODE_KEYWORDS
_NETWORK_DENIED_PREFIXES = ("host", "container", "ns", "path", "from-")

# The docker/podman network-name grammar: an unrecognised value that does not
# even look like a network name is refused rather than treated as one. Always
# matched with `.fullmatch()` (never `.match()`): in a non-MULTILINE regex `$`
# matches just before a trailing newline, so `.match()` would let a value like
# "mynet\n" through.
_NETWORK_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

# NetworkingConfig.EndpointsConfig / libpod networks keys: `host`/`none` (any
# case) are not real networks a project could create — moby promotes a lone
# EndpointsConfig entry to the effective network mode, so attaching to a
# network literally named `host`/`none` is the same host/no-network escape
# NetworkMode itself refuses. `bridge`/`podman` are real built-in networks
# every project can already reach without a label check; a project-created
# network literally named `default` is not the built-in default network and
# must reach the relay's label check like any other named network, so it is
# deliberately absent from this allow-list (unlike `_NETWORK_MODE_KEYWORDS`,
# where a bare `NetworkMode: "default"` genuinely means the built-in one).
_NETWORK_HOST_LIKE_KEY_NAMES = frozenset({"host", "none"})
# `default` is the docker CLI's sentinel for "the default bridge", not a
# user-creatable network: a plain `docker run` sends
# `EndpointsConfig: {"default": {}}` on every create. Treating it as a named
# network made the relay inspect a network that does not exist and refuse
# every create. A project-created network literally named `default` therefore
# goes unchecked here; that is the accepted trade, and such a network is
# still only reachable by a container this project created.
_ENDPOINT_KEY_ALLOWED_KEYWORDS = frozenset({"bridge", "podman", "default"})

# Built-in network names every project can already reach; never treated as a
# *named* (foreign) network the relay needs to label-check. `default` is here
# for the reason given above.
_BUILTIN_NETWORK_NAMES = frozenset({"bridge", "podman", "host", "none", "default"})

# SecurityOpt keys the policy recognises at all; every other key (including
# unmask, proc-opts) is refused outright.
_SECCOMP_ALLOWED_VALUES = frozenset({"", "default"})

_MOUNT_PASSTHROUGH_TYPES = frozenset({"tmpfs"})
_MOUNT_REFUSED_TYPES = frozenset({"image", "devpts", "npipe"})

# --- _malformed_shape's field tables -----------------------------------
# Checked via `host.get(name)`: for compat this is HostConfig, for libpod
# this is the body itself, so a single unconditional check per name covers
# both shapes' real location for that field (and harmlessly looks in the
# "wrong" object for the other shape's spelling, which is never read from
# there anyway).
_LIST_OR_NONE_HOST_FIELDS = (
    "Binds",
    "CapAdd",
    "cap_add",
    "CapDrop",
    "cap_drop",
    "SecurityOpt",
    "security_opt",
    "selinux_opts",
    "Devices",
    "DeviceRequests",
    "DeviceCgroupRules",
    "device_cgroup_rule",
    "MaskedPaths",
    "ReadonlyPaths",
    "mask",
    "unmask",
    "VolumesFrom",
    "volumes_from",
)
_MOUNT_LIST_HOST_FIELDS = ("Mounts", "mounts", "portmappings", "volumes")
_DICT_OR_NONE_HOST_FIELDS = (
    "Sysctls",
    "sysctl",
    "LogConfig",
    "log_configuration",
    "Tmpfs",
    "resource_limits",
)
_NAMESPACE_HOST_FIELDS = (
    "PidMode",
    "IpcMode",
    "UTSMode",
    "UsernsMode",
    "CgroupnsMode",
    "pidns",
    "ipcns",
    "utsns",
    "userns",
    "cgroupns",
    "NetworkMode",
    "netns",
)
# Checked via `body.get(name)`: these are always at the top of the body
# (Env/Labels/NetworkingConfig for compat, env/labels/networks for libpod —
# and for libpod the body *is* `host`, so this is equivalent to host.get()
# there too).
_DICT_OR_NONE_BODY_FIELDS = ("NetworkingConfig", "networks", "Networks", "Volumes")
_STR_LIST_BODY_FIELDS = ("Env",)
_STR_DICT_BODY_FIELDS = ("env", "Labels", "labels")


@dataclass(frozen=True)
class PolicyContext:
    slug: str
    project_root: Path
    bind_roots: tuple[Path, ...]
    proxy_env: dict[str, str] | None
    egress_mode: str = "inject-if-available"
    #: Directories under a bind root that are never a bind source themselves:
    #: the gateway's run directory and the personal config layer.
    excluded_bind_roots: tuple[Path, ...] = ()
    #: Paths no writable bind may be, contain or sit under, as computed when
    #: the gateway started (``write_protected_paths``).  The check recomputes
    #: them from the project root and every bind root on each request as
    #: well, so a context built without them is still protected.
    write_protected: tuple[Path, ...] = ()


def _host(body: dict[str, Any], libpod: bool) -> dict[str, Any]:
    if libpod:
        return body
    host_config = body.get("HostConfig")
    return host_config if isinstance(host_config, dict) else {}


def _nsmode(value: Any) -> str:
    """Namespace mode as a string for both shapes: ``"host"`` or ``{"nsmode": "host"}``.

    A dict whose keys are not a subset of ``{"nsmode", "value"}`` is not a
    namespace object the policy recognises and fails closed to a sentinel
    (see ``_NSMODE_MALFORMED_SENTINEL``) rather than reading ``nsmode`` out
    of it anyway.
    """
    if isinstance(value, dict):
        if not set(value).issubset(_NSMODE_OBJECT_KEYS):
            return _NSMODE_MALFORMED_SENTINEL
        return str(value.get("nsmode", ""))
    return str(value or "")


def _is_path_like(spec: str) -> bool:
    """A ``Binds`` source containing a path separator is a path; otherwise a named volume."""
    return "/" in spec or "\\" in spec


def _is_excluded(real: Path, ctx: PolicyContext) -> bool:
    """Whether resolved `real` is, or is under, an excluded bind root.

    The roots are resolved too: `real` already is, and comparing it with an
    unresolved root (macOS `/var` → `/private/var`, a symlinked checkout)
    would never match and silently drop the exclusion.
    """
    for ex in ctx.excluded_bind_roots:
        try:
            rex = ex.resolve(strict=False)
        except OSError, RuntimeError:
            return True  # cannot tell where it is: treat as excluded
        if real == rex or rex in real.parents:
            return True
    return False


def _source_is_unambiguous(src: str) -> bool:
    """An absolute path with no ``..`` component.

    Python resolves a symlink before it applies the ``..`` after it; the
    daemons fold ``..`` away textually first, so the path checked here and
    the path mounted could differ. A relative source would be resolved
    against the gateway's working directory here and the daemon's there.
    """
    return src.startswith("/") and ".." not in src.split("/")


def resolve_bind_source(src: str, ctx: PolicyContext) -> bool:
    if not _source_is_unambiguous(src):
        return False
    try:
        real = Path(src).resolve(strict=False)
    except OSError, RuntimeError:
        return False
    if _is_excluded(real, ctx):
        return False
    return any(real == root.resolve() or root.resolve() in real.parents for root in ctx.bind_roots)


def _bind_deny(src: str, ctx: PolicyContext) -> Deny:
    """Why `src` was refused as a bind source (after `resolve_bind_source` said no)."""
    if not _source_is_unambiguous(src):
        return Deny(
            f"bind-mount: the source {src} must be an absolute path without `..`, "
            "which the daemon resolves differently"
        )
    try:
        real = Path(src).resolve(strict=False)
    except OSError, RuntimeError:
        real = None
    if real is not None and _is_excluded(real, ctx):
        return Deny(f"bind-mount: {src} is the gateway's run directory or the personal config layer")
    roots = ", ".join(str(r) for r in ctx.bind_roots)
    return Deny(f"bind-mount: {src} is outside the allowed roots ({roots})")


# Paths that configure or run code outside the sandbox.  The agent harness
# refuses sandboxed writes to them, but a container is started by the daemon,
# which the sandbox does not confine, so a writable bind that covers one of
# them would hand that write back.  Relative to the project root and to every
# other bind root.  `.git` is the whole entry: a directory in a main checkout,
# and in a linked worktree or submodule the `gitdir:` file, whose rewrite
# would point git at a directory the container chose.
_WRITE_PROTECTED_IN_TREE = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/hooks",
    ".claude/skills",
    ".claude/commands",
    ".claude/agents",
    ".mcp.json",
    ".git",
    # The other harnesses' workspace config, where each keeps its hooks, MCP
    # servers, plugins, rules or skills (docs/adapters/): the gateway serves
    # whichever harness runs the agent.
    ".agents",  # Antigravity, Codex skills
    ".agent",  # Antigravity, legacy spelling
    ".codex",
    ".github/hooks",  # Copilot CLI
    ".github/copilot",
    ".github/skills",
    ".github/agents",
    ".github/extensions",
    ".github/lsp.json",
    ".github/mcp.json",
    ".github/plugin",
    ".gemini",
    ".grok",
    ".junie",
    ".kiro",
    ".opencode",
    "opencode.json",
    "opencode.jsonc",
    ".pi",
    ".cursor",
    ".aider.conf.yml",  # lint-cmd / test-cmd run commands
    ".env",  # Aider loads it from the git root: AIDER_LINT_CMD, AIDER_TEST_CMD
)
# Where Claude Code keeps a checkout's linked worktrees: each one carries its
# own copy of the paths above, protected in place (the worktree itself stays
# bindable, since the gateway may be serving one of them as its project root).
# The directory itself is never under a writable bind either, even with no
# worktree in it yet: one created while the container runs would get its
# `.claude/` and `.git` from the container.
_NESTED_WORKTREES = ".claude/worktrees"
# The same, inside the repository's common git directory, which for a linked
# worktree sits outside the worktree (and may still sit under a bind root).
_WRITE_PROTECTED_IN_GIT_DIR = ("hooks", "config")


def _worktree_git_dir(root: Path) -> Path | None:
    """The directory a `.git` *file* in `root` names, or `None`."""
    dotgit = root / ".git"
    if not dotgit.is_file():
        return None
    try:
        first = dotgit.read_text(encoding="utf-8").splitlines()[0].strip()
    except OSError, UnicodeDecodeError, IndexError:
        return None
    if not first.startswith("gitdir:"):
        return None
    target = first.removeprefix("gitdir:").strip()
    return Path(os.path.normpath(os.path.join(root, target))) if target else None


def write_protected_paths(*roots: Path) -> tuple[Path, ...]:
    """Every path a writable bind must not be, contain or sit under, for `roots`.

    For each root: the in-tree entries above, spelled both under the
    resolved root and fully resolved (a symlinked `.git` or `.claude` is
    protected where it points as well as where it sits); the common git
    directory's `hooks` and `config`, located through a `.git` file when
    the checkout is a linked worktree; and that worktree's own git
    directory.  Existence does not matter: a path missing today could be
    created through a writable bind of its parent.
    """
    out: list[Path] = []

    def add(path: Path) -> None:
        out.append(path)
        try:
            real = path.resolve(strict=False)
        except OSError, RuntimeError:
            return
        if real != path:
            out.append(real)

    for raw in roots:
        try:
            root = raw.resolve(strict=False)
        except OSError, RuntimeError:
            root = Path(os.path.abspath(raw))
        for rel in _WRITE_PROTECTED_IN_TREE:
            add(root / rel)
        try:
            nested = [p for p in (root / _NESTED_WORKTREES).iterdir() if p.is_dir()]
        except OSError:
            nested = []
        for wt in nested:
            for rel in _WRITE_PROTECTED_IN_TREE:
                add(wt / rel)
        common = git_common_dir(root)
        if common is not None:
            for rel in _WRITE_PROTECTED_IN_GIT_DIR:
                add(common / rel)
        gitdir = _worktree_git_dir(root)
        if gitdir is not None:
            add(gitdir)
    return tuple(dict.fromkeys(out))


def _same_or_ancestor(a: Path, b: Path) -> bool:
    """Whether `a` is `b` or one of `b`'s ancestors.

    By spelling, case-folded (the default macOS and Windows file systems
    are case-insensitive, so `.Claude` names `.claude` there), and by file
    identity against each existing ancestor of `b`, so another spelling of
    the same directory that case-folding does not catch still matches.
    """
    ap, bp = a.parts, b.parts
    if len(ap) <= len(bp) and all(x.casefold() == y.casefold() for x, y in zip(ap, bp, strict=False)):
        return True
    try:
        sa = os.stat(a)
    except OSError:
        return False
    for ancestor in (b, *b.parents):
        try:
            sb = os.stat(ancestor)
        except OSError:
            continue
        if os.path.samestat(sa, sb):
            return True
    return False


def _protected_set(ctx: PolicyContext) -> dict[Path, None]:
    return dict.fromkeys(
        (
            *ctx.write_protected,
            *write_protected_paths(ctx.project_root, *ctx.bind_roots),
            *ctx.excluded_bind_roots,
        )
    )


def _write_protected_hit(src: str, ctx: PolicyContext) -> Path | None:
    """The first write-protected path the bind source `src` is, contains or sits under."""
    try:
        real = Path(src).resolve(strict=False)
    except OSError, RuntimeError:
        return Path(src)  # cannot tell where it is: treat it as covering
    protected = _protected_set(ctx)
    for path in protected:
        if _same_or_ancestor(real, path) or _same_or_ancestor(path, real):
            return path
    # The worktrees directory, and what holds it, but not what sits below it:
    # a writable bind inside one worktree is checked against its own entries.
    # Spelled under the resolved root and fully resolved, like the entries
    # above, so a symlinked `.claude` is protected where it points too.
    # Each existing worktree has a worktrees directory of its own, protected
    # the same way (the in-tree entries above reach the same one level down).
    for root in (ctx.project_root, *ctx.bind_roots):
        try:
            base = root.resolve(strict=False)
        except OSError, RuntimeError:
            base = Path(os.path.abspath(root))
        try:
            worktrees = [p for p in (base / _NESTED_WORKTREES).iterdir() if p.is_dir()]
        except OSError:
            worktrees = []
        for home in (base, *worktrees):
            nested = home / _NESTED_WORKTREES
            try:
                spellings = (nested, nested.resolve(strict=False))
            except OSError, RuntimeError:
                spellings = (nested, nested)
            for spelling in spellings:
                if _same_or_ancestor(real, spelling):
                    return spelling
    return _worktree_component_hit(real)


def _worktree_component_hit(real: Path) -> Path | None:
    """The protected path `real` reaches through a `.claude/worktrees` in its own path.

    Walked at every depth, so a worktree inside a worktree is covered however
    deep it sits: `real` may not be a worktrees directory, nor sit in a
    worktree directory that does not exist yet (`-v` would create it, and the
    container would fill it before a worktree is made there), nor cover one of
    an existing worktree's own in-tree entries.
    """
    parts = real.parts
    folded = [part.casefold() for part in parts]
    for i in range(len(parts) - 1):
        if (folded[i], folded[i + 1]) != (".claude", "worktrees"):
            continue
        if len(parts) == i + 2:
            return real
        worktree = Path(*parts[: i + 3])
        if not worktree.is_dir():
            return worktree
        for rel in _WRITE_PROTECTED_IN_TREE:
            entry = worktree / rel
            if _same_or_ancestor(real, entry) or _same_or_ancestor(entry, real):
                return entry
    return None


def _is_or_under_protected(real: Path, ctx: PolicyContext) -> bool:
    """Whether `real` is a write-protected path or sits under one (not merely contains one)."""
    if any(_same_or_ancestor(path, real) for path in _protected_set(ctx)):
        return True
    hit = _worktree_component_hit(real)
    return hit is not None and _same_or_ancestor(hit, real)


def _is_checkout_root(real: Path, ctx: PolicyContext) -> bool:
    """The project root, another bind root, or any directory holding a `.git` (a checkout or worktree)."""
    roots = [ctx.project_root, *ctx.bind_roots]
    if any(real == root.resolve(strict=False) for root in roots):
        return True
    return (real / ".git").exists() or (real / ".git").is_symlink()


# A writable bind of a checkout root covers that checkout's protected entries, so on
# its own it is refused. It is split instead: the root read-only, and a writable bind
# of every child that covers nothing protected, descending into a child that still
# does. Protected children stay read-only under their read-only parent, and since the
# root is read-only a container cannot create a protected path that is missing today
# (`.mcp.json`, a new `.claude/worktrees/<wt>`). Only checkout roots are split: a
# writable bind of `.claude`, `.git` or any other subdirectory that covers a protected
# path is still refused.
_SPLIT_MAX_DEPTH = 6
_SPLIT_MAX_MOUNTS = 512


def split_writable_bind(src: str, ctx: PolicyContext) -> list[tuple[Path, bool]] | None:
    """The `(host path, read_only)` mounts that replace a writable bind of checkout root `src`.

    `None` when the bind is not a checkout root, has nothing to split, sits under a
    protected path, or exceeds the depth or mount limits; the caller then refuses it.
    Every writable entry returned is a path `_write_protected_hit` accepts on its own.
    """
    try:
        real = Path(src).resolve(strict=True)
    except OSError, RuntimeError:
        return None
    if not real.is_dir() or not _is_checkout_root(real, ctx) or _is_or_under_protected(real, ctx):
        return None
    if _write_protected_hit(str(real), ctx) is None:
        return None
    plan: list[tuple[Path, bool]] = []

    def expand(directory: Path, depth: int) -> bool:
        plan.append((directory, True))
        if depth >= _SPLIT_MAX_DEPTH:
            return False
        try:
            children = sorted(directory.iterdir())
        except OSError:
            return False
        for child in children:
            # A symlink would be followed by the daemon to wherever it points; it stays
            # read-only inside its parent instead. So does anything that is not a plain
            # file or directory.
            if child.is_symlink() or not (child.is_dir() or child.is_file()):
                continue
            if _write_protected_hit(str(child), ctx) is None:
                plan.append((child, False))
            elif _is_or_under_protected(child, ctx) or not child.is_dir():
                continue
            elif not expand(child, depth + 1):
                return False
            if len(plan) > _SPLIT_MAX_MOUNTS:
                return False
        return True

    return plan if expand(real, 0) else None


# Bind specs the split reproduces faithfully on every sub-mount. Anything else (a
# propagation mode, `U`, `BindOptions`, an overlay) keeps the plain refusal.
_SPLITTABLE_BINDS_OPTIONS = frozenset({"rw", "z", "Z", "cached", "delegated", "consistent"})
_SPLITTABLE_COMPAT_MOUNT_KEYS = frozenset({"Type", "Source", "Target", "ReadOnly", "Consistency"})
_SPLITTABLE_LIBPOD_MOUNT_KEYS = frozenset({"type", "source", "destination", "options"})
_SPLITTABLE_LIBPOD_OPTIONS = frozenset({"rw", "bind", "rbind", "z", "Z"})


def _splittable_binds_spec(spec: str) -> bool:
    parts = spec.split(":")
    if len(parts) not in (2, 3) or not parts[0] or not parts[1].startswith("/"):
        return False
    return len(parts) == 2 or set(parts[2].split(",")) <= _SPLITTABLE_BINDS_OPTIONS


def _splittable_compat_mount(entry: dict[str, Any]) -> bool:
    return (
        set(entry) <= _SPLITTABLE_COMPAT_MOUNT_KEYS
        and entry.get("ReadOnly") in (None, False)
        and str(entry.get("Target", "")).startswith("/")
    )


def _splittable_libpod_mount(entry: dict[str, Any]) -> bool:
    options = entry.get("options")
    return (
        set(entry) <= _SPLITTABLE_LIBPOD_MOUNT_KEYS
        and (
            options is None
            or (isinstance(options, list) and {str(o) for o in options} <= _SPLITTABLE_LIBPOD_OPTIONS)
        )
        and str(entry.get("destination", "")).startswith("/")
    )


def _write_protected_deny(
    src: str, read_only: bool, ctx: PolicyContext, *, splittable: bool = False
) -> Deny | None:
    """Refuse a writable bind whose source covers or sits under a protected path.

    With `splittable`, a writable bind of a checkout root that `split_writable_bind`
    can split is allowed: `apply_create_rewrites` replaces it with the split mounts.
    """
    if read_only:
        return None
    hit = _write_protected_hit(src, ctx)
    if hit is None:
        return None
    if splittable and split_writable_bind(src, ctx) is not None:
        return None
    return Deny(
        f"bind-mount: {src} is writable and covers {hit}, which configures or runs code "
        "outside the sandbox; mount it read-only (:ro) or bind a subdirectory that does not contain it"
    )


# Bind options that make a mount read-only, and those that make it writable.
# Exact spellings only: a spelling the daemon does not know would be ignored
# there (a writable mount) while it read as read-only here.  Any writable
# option alongside a read-only one counts as writable.  Only `ro` itself:
# podman hands a libpod mount's options to the runtime as written, and runc
# reads `ro=true` / `readonly` as filesystem data, not as a read-only flag.
# `U` chowns the source on the host before mounting, read-only or not.
_BIND_RO_OPTIONS = frozenset({"ro"})
_BIND_RW_OPTIONS = frozenset({"rw", "rw=true", "ro=false", "readonly=false", "U"})


def _options_read_only(options: Any) -> bool:
    """Whether a bind's option list makes it read-only, with no option undoing that."""
    if not isinstance(options, list):
        return False
    opts = {str(o).strip() for o in options}
    return bool(opts & _BIND_RO_OPTIONS) and not (opts & _BIND_RW_OPTIONS)


def _binds_spec_read_only(spec: str) -> bool:
    """A compat `Binds` entry `src:dst:opts` with `ro` among its comma-separated options."""
    parts = spec.split(":")
    if len(parts) < 3:
        return False
    return _options_read_only(parts[2].split(","))


# Docker Desktop reports a bind source as its VM sees it, below this prefix.
_DESKTOP_HOST_PREFIX = "/host_mnt"


def check_container_binds(info: Any, ctx: PolicyContext, *, upload: bool = False) -> Deny | None:
    """Apply the bind rules to an existing container's mounts, as its sources resolve now.

    ``info`` is the daemon's inspect payload, whose ``Mounts`` has the same
    shape in both APIs. With ``upload``, a read-only bind that covers a
    write-protected path is refused too: which side of the mount an archive
    is unpacked on is the daemon's choice, so the read-only flag is not relied
    on for one.
    """
    mounts = info.get("Mounts") if isinstance(info, dict) else None
    if mounts is None:
        return None
    if not isinstance(mounts, list) or not all(isinstance(m, dict) for m in mounts):
        return Deny("bind-mount: the container's mounts could not be checked")
    for mount in mounts:
        if mount.get("Type") not in (None, "", "bind"):
            continue
        source = str(mount.get("Source") or "")
        if not resolve_bind_source(source, ctx):
            if source.startswith(_DESKTOP_HOST_PREFIX + "/"):
                source = source.removeprefix(_DESKTOP_HOST_PREFIX)
            if not resolve_bind_source(source, ctx):
                return _bind_deny(source, ctx)
        read_only = mount.get("RW") is False
        denial = _write_protected_deny(source, read_only, ctx)
        if denial is not None:
            return denial
        if upload and read_only and _write_protected_hit(source, ctx) is not None:
            return Deny(
                f"archive: the container has {source} mounted, which covers a write-protected path, so files "
                "cannot be copied into it; stream them through an exec instead (`exec -i <container> tar -x`)"
            )
    return None


def _list_of_dicts_deny(name: str, value: Any) -> Deny | None:
    if value is None:
        return None
    if not isinstance(value, list):
        return Deny(f"malformed: {name} has the wrong type")
    for entry in value:
        if not isinstance(entry, dict):
            return Deny(f"malformed: {name} entries must be objects")
    return None


def _malformed_shape(body: dict[str, Any], libpod: bool) -> Deny | None:
    """Type-guard every field the rest of ``check_create`` reads, in both shapes.

    Never lets a wrongly-typed field reach an iteration, ``.items()``, or
    ``.get()`` call that would raise; every such shape is refused as
    ``malformed`` instead. Runs before the spelling check, which itself
    assumes these types are already sound.
    """
    host_config = body.get("HostConfig")
    if host_config is not None and not isinstance(host_config, dict):
        return Deny("malformed: HostConfig has the wrong type")

    host = _host(body, libpod)

    for name in _LIST_OR_NONE_HOST_FIELDS:
        value = host.get(name)
        if value is not None and not isinstance(value, list):
            return Deny(f"malformed: {name} has the wrong type")

    for name in _NAMESPACE_HOST_FIELDS:
        value = host.get(name)
        if value is not None and not isinstance(value, dict | str):
            return Deny(f"malformed: {name} has the wrong type")

    for name in _DICT_OR_NONE_HOST_FIELDS:
        value = host.get(name)
        if value is not None and not isinstance(value, dict):
            return Deny(f"malformed: {name} has the wrong type")

    for name in _DICT_OR_NONE_BODY_FIELDS:
        value = body.get(name)
        if value is not None and not isinstance(value, dict):
            return Deny(f"malformed: {name} has the wrong type")

    for name in _MOUNT_LIST_HOST_FIELDS:
        denial = _list_of_dicts_deny(name, host.get(name))
        if denial is not None:
            return denial

    port_bindings = host.get("PortBindings")
    if port_bindings is not None:
        if not isinstance(port_bindings, dict):
            return Deny("malformed: PortBindings has the wrong type")
        for bindings in port_bindings.values():
            denial = _list_of_dicts_deny("PortBindings", bindings)
            if denial is not None:
                return denial

    for name in _STR_LIST_BODY_FIELDS:
        value = body.get(name)
        if value is not None and (
            not isinstance(value, list) or not all(isinstance(item, str) for item in value)
        ):
            return Deny(f"malformed: {name} has the wrong type")

    for name in _STR_DICT_BODY_FIELDS:
        value = body.get(name)
        if value is not None and (
            not isinstance(value, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
        ):
            return Deny(f"malformed: {name} has the wrong type")

    return None


def _split_security_opt(opt: str) -> tuple[str, str]:
    """Split on the first ``=`` or ``:``, whichever comes first (both separators are legal)."""
    indices = [i for i in (opt.find("="), opt.find(":")) if i != -1]
    if not indices:
        return opt, ""
    idx = min(indices)
    return opt[:idx], opt[idx + 1 :]


# SELinux process types that run a container without SELinux confinement:
# ``label=type:spc_t`` is ``label=disable`` under another name.
_SELINUX_UNCONFINED_TYPES = frozenset({"spc_t", "unconfined_t"})


def _selinux_label_denied(value: str) -> bool:
    """One SELinux label option (``disable``, ``type:spc_t``, ``level:s0``), casefolded."""
    if value == "disable":
        return True
    field, sep, label = value.partition(":")
    return bool(sep) and field.strip() == "type" and label.strip() in _SELINUX_UNCONFINED_TYPES


def _security_opt_denied(opt: str) -> bool:
    raw_key, raw_value = _split_security_opt(opt)
    key = raw_key.casefold().strip()
    value = raw_value.casefold().strip()
    if key == "seccomp":
        return value not in _SECCOMP_ALLOWED_VALUES
    if key == "apparmor":
        return value == "unconfined"
    if key == "label":
        return _selinux_label_denied(value)
    if key == "no-new-privileges":
        return value not in ("", "true")
    if key == "systempaths":
        return value != ""
    # unmask, proc-opts, and any key the policy does not explicitly allow.
    return True


def _endpoint_maps(body: dict[str, Any]) -> list[dict[str, Any]]:
    """Every per-network map in this body, in either shape.

    Three positions carry one: libpod ``Networks`` (podman's own spelling
    since the new network stack), libpod ``networks`` (the older spelling,
    still accepted -- see ``policy_shape.LIBPOD_TOP_ALLOWED``), and compat
    ``NetworkingConfig.EndpointsConfig``. All three are read regardless of
    which URL flavour the request came in on, like every other rule here.
    """
    maps: list[dict[str, Any]] = []
    for key in ("networks", "Networks"):
        value = body.get(key)
        if isinstance(value, dict):
            maps.append(value)
    networking_config = body.get("NetworkingConfig")
    if isinstance(networking_config, dict):
        endpoints_config = networking_config.get("EndpointsConfig")
        if isinstance(endpoints_config, dict):
            maps.append(endpoints_config)
    return maps


# Compat ``LogConfig.Type`` values that cannot name a host path. Everything
# else (``k8s-file``, ``journald`` with a path option, a plugin driver) is
# the same escape libpod's ``log_configuration`` is refused for.
_LOG_DRIVER_ALLOWED = frozenset({"", "json-file", "local", "none"})

# The drivers whose options are worth reading at all: the two that write
# into the daemon's own log store, plus the unset one. ``none`` discards
# the stream, so an option on it asks for nothing this policy can honour
# and is refused with the rest.
_LOG_OPTION_DRIVERS = frozenset({"", "json-file", "local"})

# The rotation / formatting options ``docker run --log-opt`` and compose's
# ``logging.options`` carry. An allow-list, not a deny-list, for the reason
# the create body is one: the option map is the one place a log driver takes
# a host path. ``path`` is deliberately absent -- podman's compat endpoint
# maps a ``path`` option straight onto libpod's ``log_configuration.path``,
# which this policy refuses by name.
_LOG_OPTION_ALLOWED_KEYS = frozenset(
    {
        "compress",
        "env",
        "env-regex",
        "labels",
        "labels-regex",
        "max-buffer-size",
        "max-file",
        "max-size",
        "mode",
        "size",
        "tag",
    }
)


def _log_config_deny(host: dict[str, Any]) -> Deny | None:
    """Compat ``LogConfig``: a safe driver, and only rotation-shaped options.

    libpod's ``log_configuration`` is refused by name (it carries a
    ``path``); compat's ``LogConfig`` is the same capability spelled with a
    driver plus an options map, and podman's compat endpoint maps it onto
    the same libpod field. It cannot be refused by name, because the docker
    CLI sends ``{"Type": "", "Config": {}}`` on every create -- and refusing
    a set ``Config`` outright refuses ``docker run --log-opt max-size=10m``
    and every compose service with a ``logging.options`` block, which is a
    lot of day-one breakage for a field whose danger is one option key.
    """
    log_config = host.get("LogConfig")
    if not isinstance(log_config, dict):
        return None
    driver = str(log_config.get("Type") or "").casefold()
    if driver not in _LOG_DRIVER_ALLOWED:
        return Deny(f"log-configuration: log driver {log_config.get('Type')} is refused")
    options = log_config.get("Config")
    if not options:
        return None
    if driver not in _LOG_OPTION_DRIVERS:
        return Deny("log-configuration: log-driver options are refused")
    if not isinstance(options, dict):
        return Deny("malformed: LogConfig.Config has the wrong type")
    for key in options:
        if str(key).strip().casefold() not in _LOG_OPTION_ALLOWED_KEYS:
            return Deny(f"log-configuration: log-driver option {key} is refused")
    return None


# Annotations are how podman, the OCI runtime and its hooks take settings
# (`io.podman.annotations.*`, `run.oci.*`, `org.systemd.property.*`), and any
# host component may read more of them, so this is an allow-list: only the
# descriptive keys the OCI image specification defines.
_ANNOTATION_ALLOWED_PREFIX = "org.opencontainers.image."


def _annotations_deny(body: dict[str, Any], host: dict[str, Any]) -> Deny | None:
    for source in (body.get("annotations"), host.get("Annotations")):
        if not isinstance(source, dict):
            continue
        for key in source:
            if not str(key).startswith(_ANNOTATION_ALLOWED_PREFIX):
                return Deny(
                    f"annotations: {key} is refused; only {_ANNOTATION_ALLOWED_PREFIX}* is allowed "
                    "(use a label for other metadata)"
                )
    return None


def _security_opt_deny(host: dict[str, Any]) -> Deny | None:
    for opt in (host.get("SecurityOpt") or []) + (host.get("security_opt") or []):
        opt_str = str(opt)
        if _security_opt_denied(opt_str):
            return Deny(f"security-opt: {opt_str} is refused")

    for opt in host.get("selinux_opts") or []:
        if _selinux_label_denied(str(opt).casefold().strip()):
            return Deny(f"security-opt: selinux_opts={opt} is refused")
    apparmor_profile = host.get("apparmor_profile")
    if apparmor_profile is not None and str(apparmor_profile).casefold() == "unconfined":
        return Deny(f"security-opt: apparmor_profile={apparmor_profile} is refused")
    seccomp_policy = host.get("seccomp_policy")
    if seccomp_policy is not None and str(seccomp_policy).casefold() not in _SECCOMP_ALLOWED_VALUES:
        return Deny(f"security-opt: seccomp_policy={seccomp_policy} is refused")
    if host.get("seccomp_profile_path"):
        return Deny(f"security-opt: seccomp_profile_path={host['seccomp_profile_path']} is refused")
    return None


# libpod's ``base_hosts_file``: any other value is a path the daemon reads.
_BASE_HOSTS_FILE_ALLOWED = (None, "", "image", "none")

# libpod's ``healthLogDestination``: any other value is a directory the
# daemon writes to, or the host's event log. podman's client sends ``local``.
_HEALTH_LOG_ALLOWED = (None, "", "local")


# A volume driver configuration is the ``VolumeDriver`` capability reached
# by another name: ``{"type": "none", "device": "/", "o": "bind"}`` handed to
# the stock ``local`` driver is a host-root bind mount, and an anonymous
# volume carrying it has no name for the relay to label-check. Refused
# whatever the driver and whatever the options, since any driver
# configuration is a reference to a host resource.
_VOLUME_DRIVER_DENY_REASON = "volume-driver: a volume driver configuration is refused; use a named volume"

# libpod passes a driver configuration as option strings on the mount (or on
# the named volume): ``volume-opt=device=/``.
_VOLUME_DRIVER_OPTION_KEYS = frozenset({"volume-opt", "volume-driver", "driver"})


def _volume_driver_options(options: Any) -> bool:
    """True when a libpod option list carries a volume driver configuration."""
    if not isinstance(options, list):
        return False
    return any(
        str(option).split("=", 1)[0].strip().casefold() in _VOLUME_DRIVER_OPTION_KEYS for option in options
    )


def _volume_driver_config(entry: dict[str, Any]) -> bool:
    """True when a volume mount entry carries a driver configuration, in either shape.

    compat spells it ``VolumeOptions.DriverConfig``; libpod spells it as
    ``volume-opt=`` entries in the mount's ``options`` list. Both are read
    unconditionally, regardless of which URL flavour the request came in on,
    like every other rule here. ``VolumeOptions``'s own inner keys are not
    covered by the canonical-spelling check (only the mount's own keys are),
    so the inner lookup is casefolded.
    """
    for key, value in entry.items():
        if str(key).casefold() != "volumeoptions" or not isinstance(value, dict):
            continue
        for inner_key, inner_value in value.items():
            if str(inner_key).casefold() == "driverconfig" and inner_value:
                return True
    return _volume_driver_options(entry.get("options"))


_OVERLAY_DENY_REASON = (
    "mount-options: overlay mounts (`O`, `upperdir=`, `workdir=`) are refused; "
    "their writes land in a host directory the bind rules never see"
)


def _overlay_options(options: Any) -> bool:
    """Whether a bind's options ask podman for an overlay mount, whose
    ``upperdir`` / ``workdir`` are host paths outside the bind checks."""
    if not isinstance(options, list):
        return False
    for opt in options:
        text = str(opt).strip()
        if text == "O" or text.casefold().startswith(("upperdir=", "workdir=")):
            return True
    return False


# Options that belong to a bind mount: a tmpfs entry must not carry them,
# since the runtime reads the option before the declared type.
_BIND_LIKE_OPTIONS = frozenset({"bind", "rbind"})


def _tmpfs_options_deny(options: Any) -> Deny | None:
    """Refuse a bind option on a tmpfs, in an option string or (nested) option list."""
    if isinstance(options, list):
        return next((d for d in map(_tmpfs_options_deny, options) if d is not None), None)
    for option in str(options or "").split(","):
        if option.strip().casefold() in _BIND_LIKE_OPTIONS:
            return Deny(f"mount-options: {option.strip()} is refused on a tmpfs mount")
    return None


def _tmpfs_map_deny(tmpfs: Any) -> Deny | None:
    """Compat ``HostConfig.Tmpfs``: container path to option string."""
    for target, options in (tmpfs or {}).items():
        if options is not None and not isinstance(options, str):
            return Deny("malformed: Tmpfs options must be strings")
        if ":" in str(target):
            # podman joins the two as `target:options` and splits them again.
            return Deny(f"mount-options: a tmpfs path must not contain `:` ({target})")
        denial = _tmpfs_options_deny(options)
        if denial is not None:
            return denial
    return None


def _volumes_deny(volumes: Any) -> Deny | None:
    """Compat ``Volumes``: each key is one container path for an anonymous volume.

    podman reads a key like a ``-v`` value, where ``:`` is a separator, so
    only a plain path is accepted; a bind belongs in ``Binds``.
    """
    for key in volumes or {}:
        if not key.startswith("/") or ":" in key or not key.isprintable():
            return Deny(
                f"volumes: {key!r} must be an absolute container path without `:`; use Binds for a bind"
            )
    return None


def _splits_mount_string(value: str) -> bool:
    return any(c == "," or c < " " or c == "\x7f" for c in value)


def _compat_mount_strings_deny(entry: dict[str, Any]) -> Deny | None:
    """Refuse a separator inside a string field of a compat ``Mounts`` entry.

    podman renders the entry as one comma-separated ``--mount`` value and
    parses it again, so each string must hold one value.
    The direct string members of ``BindOptions`` and its siblings count
    too; maps below them (volume labels) are not part of that string.
    """
    for key, value in entry.items():
        members = value.items() if isinstance(value, dict) else [(key, value)]
        for name, text in members:
            if isinstance(text, str) and _splits_mount_string(text):
                return Deny(f"mount-options: {name} must not contain a comma or a control character")
    return None


def _mount_type_deny(
    entry: dict[str, Any], type_key: str, source_key: str, ctx: PolicyContext
) -> Deny | None:
    raw_type = entry.get(type_key)
    mtype = str(raw_type).casefold() if raw_type else ""
    if _overlay_options(entry.get("options")):
        return Deny(_OVERLAY_DENY_REASON)
    if type_key == "type" and raw_type and raw_type != mtype:
        # podman compares the type exactly, so another case is a type it does not know.
        return Deny(f"mount-type: write the mount type in lowercase ({mtype})")
    if type_key == "Type":
        denial = _compat_mount_strings_deny(entry)
        if denial is not None:
            return denial
    if mtype == "bind":
        source = str(entry.get(source_key, ""))
        if not resolve_bind_source(source, ctx):
            return _bind_deny(source, ctx)
        if type_key == "Type":
            read_only = entry.get("ReadOnly") is True
            splittable = _splittable_compat_mount(entry)
        else:
            read_only = _options_read_only(entry.get("options"))
            splittable = _splittable_libpod_mount(entry)
        return _write_protected_deny(source, read_only, ctx, splittable=splittable)
    if mtype == "volume":
        if _volume_driver_config(entry):
            return Deny(_VOLUME_DRIVER_DENY_REASON)
        return None  # a named volume; the relay label-checks it (Task 9)
    if mtype in _MOUNT_PASSTHROUGH_TYPES:
        if entry.get(source_key) not in (None, "", "tmpfs"):
            return Deny("mount-source: a tmpfs mount takes no source")
        denial = _tmpfs_options_deny(entry.get("options"))
        if denial is not None:
            return denial
        # `TmpfsOptions`'s own keys are not covered by the spelling check.
        for value in (entry.get("TmpfsOptions") or {}).values():
            denial = _tmpfs_options_deny(value)
            if denial is not None:
                return denial
        return None
    if mtype in _MOUNT_REFUSED_TYPES:
        return Deny(f"mount-type: {raw_type} is refused")
    return Deny("mount-type: every mount needs an explicit type of bind, volume or tmpfs")


def _mounts_deny(
    body: dict[str, Any], host: dict[str, Any], ctx: PolicyContext, *, libpod: bool
) -> Deny | None:
    if not libpod:
        denial = _volumes_deny(body.get("Volumes")) or _tmpfs_map_deny(host.get("Tmpfs"))
        if denial is not None:
            return denial
        for spec in host.get("Binds") or []:
            parts = str(spec).split(":")
            if len(parts) >= 3 and _overlay_options(parts[2].split(",")):
                return Deny(_OVERLAY_DENY_REASON)
            src = parts[0]
            if src and _is_path_like(src):
                if not resolve_bind_source(src, ctx):
                    return _bind_deny(src, ctx)
                denial = _write_protected_deny(
                    src, _binds_spec_read_only(str(spec)), ctx, splittable=_splittable_binds_spec(str(spec))
                )
                if denial is not None:
                    return denial

    type_key, source_key = ("type", "source") if libpod else ("Type", "Source")
    mounts = body.get("mounts") if libpod else host.get("Mounts")
    for entry in mounts or []:
        # _malformed_shape has already rejected non-dict entries by this point.
        denial = _mount_type_deny(entry, type_key, source_key, ctx)
        if denial is not None:
            return denial
    # libpod's top-level named-volume list carries the same driver
    # configuration under its own key, and an entry with no ``Name`` is
    # invisible to the relay's label check.
    for volume in body.get("volumes") or []:
        if isinstance(volume, dict) and _volume_driver_options(volume.get("Options")):
            return Deny(_VOLUME_DRIVER_DENY_REASON)
        if isinstance(volume, dict) and _overlay_options(volume.get("Options")):
            return Deny(_OVERLAY_DENY_REASON)
    return None


def _field(body: dict[str, Any], name: str) -> Any:
    """The value of ``name`` in any spelling the key check accepted.

    Runs after ``resource_create_spelling_violation``, which has already
    refused a body carrying two spellings of one field, so there is at most
    one match.
    """
    folded = name.casefold()
    return next((v for k, v in body.items() if str(k).casefold() == folded), None)


def check_volume_create(body: dict[str, Any], *, libpod: bool) -> Deny | None:
    """Refuse a volume create that configures its driver.

    The same refusal ``_mount_type_deny`` applies to a mount entry, applied
    where the volume itself is made: a volume created with ``local`` and
    ``{"type": "none", "device": "/", "o": "bind"}`` carries the gateway's
    label, so the relay lets a container mount it by name. Only the stock
    ``local`` driver with no options is allowed. Both CLIs send an empty
    options map and ``local`` on every create, so only a value counts.
    Fields are read in whichever spelling the client used (remote podman
    sends ``Driver`` / ``Options`` to the libpod route).
    """
    driver = _field(body, "driver")
    if _field(body, "options" if libpod else "DriverOpts") or (driver and str(driver) != "local"):
        return Deny(
            "volume-driver: a volume driver or driver options are refused; create a plain local volume"
        )
    if libpod and _field(body, "Label"):
        # podman reads ``Label`` only when ``Labels`` is empty, and the
        # gateway always sets ``Labels``; refused rather than left unread.
        return Deny("volume-label: Label is refused; set Labels instead")
    if not libpod and _field(body, "ClusterVolumeSpec"):
        return Deny("volume-driver: a cluster volume is refused; create a plain local volume")
    return None


# Network drivers a project may create: a bridge, which stays inside the
# daemon's host. macvlan / ipvlan attach containers to a host interface, and
# overlay / any plugin driver reaches past the daemon.
_NETWORK_DRIVERS_ALLOWED = frozenset({"", "bridge"})

# Network driver options that tune the bridge the daemon makes and nothing
# else. Every other option (a bridge name, which reuses an existing host
# bridge; a gateway or masquerade mode; a macvlan parent) is refused.
_NETWORK_OPTIONS_ALLOWED = frozenset(
    {"mtu", "isolate", "metric", "com.docker.network.driver.mtu", "com.docker.network.bridge.enable_icc"}
)

# IPAM drivers: the daemons' built-in address allocators. podman's ``dhcp``
# asks a DHCP server on the host's network.
_IPAM_DRIVERS_ALLOWED = frozenset({"", "default", "host-local"})


def _string_map_deny(value: Any, allowed: frozenset[str], what: str) -> Deny | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        return Deny(f"malformed: network {what} must be a JSON object")
    for key in value:
        if str(key).casefold() not in allowed:
            return Deny(f"network-driver: network {what} {key} is refused")
    return None


def check_network_create(body: dict[str, Any], *, libpod: bool) -> Deny | None:
    """Refuse a network create that reaches past a plain bridge.

    The same allow-list posture as the container create: only the
    ``bridge`` driver, the bridge-tuning options above and the built-in
    IPAM drivers. Runs after ``resource_create_spelling_violation``, which
    has refused any key the daemon's struct does not have.
    """
    driver = _field(body, "driver")
    if str(driver or "").casefold() not in _NETWORK_DRIVERS_ALLOWED:
        return Deny(f"network-driver: the {driver} network driver is refused; create a bridge network")
    denied = _string_map_deny(_field(body, "options"), _NETWORK_OPTIONS_ALLOWED, "option")
    if denied is not None:
        return denied
    if libpod:
        if _field(body, "network_interface"):
            return Deny("network-driver: network_interface names a host interface and is refused")
        if _field(body, "routes"):
            return Deny("network-driver: static network routes are refused; create a plain bridge network")
        ipam = _field(body, "ipam_options")
        if ipam is not None and not isinstance(ipam, dict):
            return Deny("malformed: network ipam_options must be a JSON object")
        for key, value in (ipam or {}).items():
            if str(key).casefold() != "driver" or str(value).casefold() not in _IPAM_DRIVERS_ALLOWED:
                return Deny(f"network-driver: ipam option {key}={value} is refused")
        return None
    if str(_field(body, "Scope") or "").casefold() not in ("", "local"):
        return Deny("network-driver: only a local-scope network is allowed")
    if _field(body, "Ingress") or _field(body, "ConfigOnly") or _field(body, "ConfigFrom"):
        return Deny("network-driver: swarm and config-only networks are refused")
    ipam = _field(body, "IPAM")
    if ipam is not None:
        if not isinstance(ipam, dict):
            return Deny("malformed: network IPAM must be a JSON object")
        if str(ipam.get("Driver") or "").casefold() not in _IPAM_DRIVERS_ALLOWED:
            return Deny(f"network-driver: the {ipam.get('Driver')} IPAM driver is refused")
        if ipam.get("Options"):
            return Deny("network-driver: IPAM driver options are refused")
    return None


def _network_mode_deny(key: str, net: str) -> Deny | None:
    """Exact classifier for a ``NetworkMode``/``netns`` value.

    keyword -> allow; the ``_nsmode`` malformed sentinel -> deny (the netns
    object itself is malformed, not merely a bad name, so this message names
    the object rather than a value); a host/foreign-namespace prefix -> deny;
    otherwise the value must look like a real network name (see
    ``_NETWORK_NAME_RE``) to be treated as a named network, allowed here and
    left to the relay's label check (Task 9) — anything else is refused
    rather than passed through.
    """
    net_cf = net.casefold()
    if net_cf in _NETWORK_MODE_KEYWORDS:
        return None
    if net == _NSMODE_MALFORMED_SENTINEL:
        return Deny(f"network: {key} netns object has unexpected keys")
    if net_cf.startswith(_NETWORK_DENIED_PREFIXES):
        return Deny(f"network: {key}={net} is refused")
    if not _NETWORK_NAME_RE.fullmatch(net):
        return Deny(f"network: {net} is not a valid network name")
    return None


def _network_key_deny(name: str) -> Deny | None:
    """Exact classifier for one ``NetworkingConfig.EndpointsConfig`` / libpod ``networks`` key.

    Mirrors ``_network_mode_deny`` but with a key-shaped allow-list: real
    built-in networks (``bridge``/``podman``) allow, ``host``/``none`` deny
    (moby promotes a lone ``EndpointsConfig`` entry to the effective network
    mode, so this is the same escape ``NetworkMode`` itself refuses), and the
    same denied-prefix / name-grammar checks apply to everything else. Unlike
    ``_network_mode_deny``, a key is always a plain string (a JSON object
    key), never a netns object, so there is no malformed-sentinel branch here
    — a key that happened to equal the sentinel text would fail the grammar
    check below anyway.
    """
    name_cf = name.casefold()
    if name_cf in _ENDPOINT_KEY_ALLOWED_KEYWORDS:
        return None
    if name_cf in _NETWORK_HOST_LIKE_KEY_NAMES or name_cf.startswith(_NETWORK_DENIED_PREFIXES):
        return Deny(f"network: network name {name} is refused")
    if not _NETWORK_NAME_RE.fullmatch(name):
        return Deny(f"network: {name} is not a valid network name")
    return None


def check_endpoint_settings(settings: Any, where: str) -> Deny | None:
    """One compat ``EndpointSettings`` object: known keys only, and no ``NetworkID``.

    The network is the one the map key or the request path names, which is
    what the relay label-checks, so ``NetworkID`` must be empty, as the
    clients send it.
    """
    if settings is None:
        return None
    if not isinstance(settings, dict):
        return Deny(f"malformed: {where} must be a JSON object")
    violation = key_violation(settings, ENDPOINT_SETTINGS_KEYS, where)
    if violation is not None:
        return violation
    if settings.get("NetworkID"):
        return Deny(f"network: {where}.NetworkID is refused; name the network instead")
    return None


def _named_network_candidate(host: dict[str, Any], libpod: bool) -> str | None:
    """The named-network value of ``NetworkMode``/``netns``, if any.

    Deliberately distinct from ``_network_mode_deny`` returning ``None``: a
    fixed keyword (``""``, ``bridge``, ...) is *allowed* by the policy but is
    not a *named* network to report — only a value that clears every check
    and matches the network-name grammar is a genuine candidate.
    """
    net = _nsmode(host.get("netns") if libpod else host.get("NetworkMode"))
    net_cf = net.casefold()
    if net_cf in _NETWORK_MODE_KEYWORDS or net == _NSMODE_MALFORMED_SENTINEL:
        return None
    if net_cf.startswith(_NETWORK_DENIED_PREFIXES):
        return None
    if not _NETWORK_NAME_RE.fullmatch(net):
        return None
    return net


def named_volumes(body: dict[str, Any], libpod: bool) -> list[str]:
    """Named volumes this create body references: the relay label-checks each one (Task 9)."""
    host = _host(body, libpod)
    names: list[str] = []
    if not libpod:
        for spec in host.get("Binds") or []:
            src = str(spec).split(":", 1)[0]
            if src and not _is_path_like(src):
                names.append(src)
    type_key, source_key = ("type", "source") if libpod else ("Type", "Source")
    mounts = body.get("mounts") if libpod else host.get("Mounts")
    for entry in mounts or []:
        if isinstance(entry, dict) and str(entry.get(type_key, "")).casefold() == "volume":
            source = str(entry.get(source_key, ""))
            if source:
                # An empty source is an *anonymous* volume: the daemon
                # invents a fresh name for it, so there is nothing for the
                # relay to label-check and no name to inspect.
                names.append(source)
    if libpod:
        for entry in body.get("volumes") or []:
            if isinstance(entry, dict) and entry.get("Name"):
                names.append(str(entry["Name"]))
    return names


def named_pods(body: dict[str, Any]) -> list[Any]:
    """The pod a libpod container create joins (``pod``): the relay label-checks it.

    Joining a pod shares its namespaces -- network, and whatever else the
    pod shares -- with every container already in it. Read whatever URL the
    body came in on, like every other create rule; a non-string value is
    returned as is, for the relay to refuse.
    """
    pod = body.get("pod")
    return [pod] if pod else []


def named_containers(body: dict[str, Any]) -> list[Any]:
    """Containers a create body names: the relay label-checks each one.

    libpod's ``dependencyContainers`` (``podman run --requires``) makes
    podman start the named containers with this one, and a pod create's
    ``serviceContainerID`` ties the pod to a container. A value of the
    wrong shape is returned as is, for the relay to refuse.
    """
    names: list[Any] = []
    dependencies = body.get("dependencyContainers")
    if isinstance(dependencies, list):
        names.extend(dependencies)
    elif dependencies:
        names.append(dependencies)
    service = body.get("serviceContainerID")
    if service:
        names.append(service)
    return names


def named_networks(body: dict[str, Any], libpod: bool) -> list[str]:
    """Named (foreign) networks this create body attaches to: the relay label-checks each one (Task 9).

    Covers the ``NetworkMode``/``netns`` named-network value, compat
    ``NetworkingConfig.EndpointsConfig`` keys, and libpod top-level
    ``networks`` keys — reading both endpoint-map shapes unconditionally,
    regardless of which URL flavour this request came in on, exactly like
    ``check_create``'s equivalent check. Built-in network names (``bridge``,
    ``podman``, ``host``, ``none``) are excluded — ``check_create`` already
    refuses ``host``/``none`` outright, whether as a ``NetworkMode``/``netns``
    value or as an ``EndpointsConfig``/``networks`` key (moby promotes a lone
    ``EndpointsConfig`` entry to the effective network mode, so a `host`/
    `none` key is the same escape), and ``bridge``/``podman`` are real
    built-in networks every project can already reach without a label check.
    A network literally named ``default`` is a normal named (foreign) network
    like any other — not a built-in — so it is deliberately not excluded here
    and does get a label check; see ``_ENDPOINT_KEY_ALLOWED_KEYWORDS``. This
    helper assumes the same precondition as ``apply_create_rewrites``: it is
    only meaningful on a body ``check_create`` already accepted. Deduplicated,
    first-seen order.
    """
    host = _host(body, libpod)
    candidates: list[str] = []

    network_mode = _named_network_candidate(host, libpod)
    if network_mode is not None:
        candidates.append(network_mode)

    for endpoint_map in _endpoint_maps(body):
        candidates.extend(str(k) for k in endpoint_map)

    seen: set[str] = set()
    result: list[str] = []
    for name in candidates:
        if name.casefold() in _BUILTIN_NETWORK_NAMES or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


# --- Restarts the daemon does on its own ---
#
# A bind source is checked when a client starts the container.  A container the
# daemon restarts by itself mounts its binds again with no call to check, so
# such a restart is allowed only for a container without a host-path bind.

# podman's `health_check_on_failure_action`: 0 none, 2 kill, 3 restart, 4 stop.
_HEALTH_ACTIONS_WITHOUT_RESTART = (None, 0, 2, 4)


def restart_deny() -> Deny:
    return Deny(
        "restart-policy: the daemon would restart this container and mount its host path again without a check; "
        "drop the restart policy or use named volumes"
    )


def restart_policy_set(name: Any) -> bool:
    """Whether a restart policy name asks for restarts."""
    return name not in (None, "", "no")


def _startup_check_restarts(config: Any) -> bool:
    """Whether podman's startup health check restarts the container: it does once
    ``Retries`` attempts failed, and never with 0, the default."""
    if config is None:
        return False
    if not isinstance(config, dict):
        return True
    # The daemon matches member names in any case.
    return any(v not in (None, 0) for k, v in config.items() if str(k).casefold() == "retries")


def restarts_itself(host: dict[str, Any]) -> bool:
    """Whether a create or update asks the daemon to restart the container, in either API's fields."""
    policy = host.get("RestartPolicy")
    if isinstance(policy, dict):
        # The daemons match member names in any case.
        if any(restart_policy_set(v) for k, v in policy.items() if str(k).casefold() == "name"):
            return True
    elif policy is not None:
        return True
    return (
        restart_policy_set(host.get("restart_policy"))
        or host.get("health_check_on_failure_action") not in _HEALTH_ACTIONS_WITHOUT_RESTART
        or _startup_check_restarts(host.get("startupHealthConfig"))
    )


def inherits_restart(body: dict[str, Any]) -> bool:
    """Whether a libpod create leaves the restart policy to its pod."""
    return body.get("restart_policy") in (None, "")


def has_host_bind(host: dict[str, Any]) -> bool:
    """Whether a create body the mount rules accepted binds a host path, in either API's fields."""
    sources = (str(spec).split(":")[0] for spec in host.get("Binds") or [])
    if any(src and _is_path_like(src) for src in sources):
        return True
    entries = [*(host.get("Mounts") or []), *(host.get("mounts") or [])]
    return any(str(e.get("Type") or e.get("type")).casefold() == "bind" for e in entries)


def has_bind_mount(info: Any) -> bool:
    """Whether an inspect payload lists a host-path bind; one that cannot be read counts."""
    if not isinstance(info, dict):
        return True
    mounts = info.get("Mounts")
    if mounts is None:
        return False
    if not isinstance(mounts, list):
        return True
    return any(not isinstance(m, dict) or m.get("Type") in (None, "", "bind") for m in mounts)


def check_create(body: Any, ctx: PolicyContext, *, libpod: bool) -> Deny | None:
    """Entry point: accepts whatever the client sent, unnarrowed.

    ``body`` is typed ``Any`` (not ``dict[str, Any]``) deliberately: callers
    (``decide()`` in ``decisions.py``) pass the request body through exactly
    as received, including a non-dict JSON value, and rely on the
    ``isinstance`` guard below to deny it rather than pre-filtering it
    themselves. ``_check_create`` below is the narrowed, dict-only worker.
    """
    if not isinstance(body, dict):
        return Deny("malformed: request body must be a JSON object")
    try:
        return _check_create(body, ctx, libpod=libpod)
    except TypeError, AttributeError, ValueError, KeyError:
        return Deny("malformed: unexpected request shape")


def _check_create(body: dict[str, Any], ctx: PolicyContext, *, libpod: bool) -> Deny | None:
    malformed = _malformed_shape(body, libpod)
    if malformed is not None:
        return malformed

    spelling_violation = canonical_spelling_violation(body, libpod)
    if spelling_violation is not None:
        return spelling_violation

    # The allow-list (C1): every key the gateway has not learned is refused
    # here, so the value rules below are a second layer over a bounded set
    # of fields rather than the only thing standing between a client and a
    # field nobody thought of.
    field_violation = allow_list_violation(body, CREATE_ALLOWED_FIELDS)
    if field_violation is not None:
        return field_violation
    host_config = body.get("HostConfig")
    if isinstance(host_config, dict):
        field_violation = allow_list_violation(host_config, CREATE_ALLOWED_FIELDS)
        if field_violation is not None:
            return field_violation
    if not libpod:
        field_violation = body_level_host_config_violation(body)
        if field_violation is not None:
            return field_violation

    host = _host(body, libpod)

    if host.get("Privileged") or host.get("privileged"):
        return Deny("privileged: drop --privileged; the gateway never grants it")
    if host.get("CapAdd") or host.get("cap_add"):
        return Deny("cap-add: added capabilities are refused; run without --cap-add")
    if host.get("Capabilities") is not None:
        # API 1.40's replacement capability set: a set value names the
        # container's whole capability list, so it can add as CapAdd does.
        return Deny("capabilities: an explicit capability set is refused; use CapDrop")
    if any(
        host.get(k)
        for k in ("Devices", "DeviceRequests", "DeviceCgroupRules", "devices", "device_cgroup_rule")
    ):
        return Deny("devices: host devices are refused; run without --device / --gpus")
    if any(str(k).casefold() == "devices" and v for k, v in (body.get("resource_limits") or {}).items()):
        return Deny("devices: device rules in resource_limits are refused; run without --device-cgroup-rule")
    if body.get("base_hosts_file") not in _BASE_HOSTS_FILE_ALLOWED:
        return Deny("hosts-file: base_hosts_file may only be `image` or `none`")
    if body.get("healthLogDestination") not in _HEALTH_LOG_ALLOWED:
        return Deny("health-log: a healthLogDestination other than `local` is refused")

    for key in (
        "PidMode",
        "IpcMode",
        "UTSMode",
        "UsernsMode",
        "CgroupnsMode",
        "pidns",
        "ipcns",
        "utsns",
        "userns",
        "cgroupns",
    ):
        mode = _nsmode(host.get(key))
        if mode.casefold() not in _NAMESPACE_ALLOWED_MODES:
            return Deny(
                f"namespace: {key}={mode} is refused; "
                "only private, pod, auto, keep-id, nomap and shareable are allowed"
            )

    for key in ("NetworkMode", "netns"):
        net_deny = _network_mode_deny(key, _nsmode(host.get(key)))
        if net_deny is not None:
            return net_deny

    # Read every endpoint-map shape unconditionally, regardless of which URL
    # flavour this request came in on — like every other rule in this
    # function (see the module docstring): a client could smuggle the
    # "other" shape's field past a check gated on `libpod`.
    for endpoint_map in _endpoint_maps(body):
        for network_key in endpoint_map:
            key_deny = _network_key_deny(str(network_key))
            if key_deny is not None:
                return key_deny
    endpoints = (body.get("NetworkingConfig") or {}).get("EndpointsConfig")
    if endpoints is not None and not isinstance(endpoints, dict):
        return Deny("malformed: EndpointsConfig has the wrong type")
    for settings in (endpoints or {}).values():
        endpoint_deny = check_endpoint_settings(settings, "EndpointsConfig")
        if endpoint_deny is not None:
            return endpoint_deny

    security_opt_deny = _security_opt_deny(host)
    if security_opt_deny is not None:
        return security_opt_deny

    log_config_deny = _log_config_deny(host)
    if log_config_deny is not None:
        return log_config_deny

    annotations_deny = _annotations_deny(body, host)
    if annotations_deny is not None:
        return annotations_deny

    if host.get("Sysctls") or host.get("sysctl"):
        return Deny("sysctls: kernel parameters are refused")
    if host.get("CgroupParent") or host.get("cgroup_parent"):
        return Deny("cgroup-parent: custom cgroup parents are refused")
    if host.get("Runtime") or host.get("oci_runtime"):
        return Deny("runtime: alternative OCI runtimes are refused")
    if host.get("Isolation"):
        return Deny("isolation: the Isolation field is refused")
    if host.get("MaskedPaths") is not None:
        return Deny("masked-paths: MaskedPaths is refused")
    if host.get("mask") is not None:
        return Deny("masked-paths: mask is refused")
    if host.get("ReadonlyPaths") is not None:
        return Deny("readonly-paths: ReadonlyPaths is refused")
    if host.get("unmask") is not None:
        return Deny("security-opt: unmask is refused")

    if host.get("PublishAllPorts") or host.get("publish_image_ports"):
        return Deny("publish-all: publishing every exposed port binds 0.0.0.0; publish ports explicitly")

    mounts_deny = _mounts_deny(body, host, ctx, libpod=libpod)
    if mounts_deny is not None:
        return mounts_deny
    if restarts_itself(host) and has_host_bind(host):
        return restart_deny()

    if host.get("VolumesFrom") or host.get("volumes_from"):
        # The relay would have to label-check every listed container; refuse
        # outright until that is needed — named volumes cover the common case.
        return Deny("volumes-from: --volumes-from is refused; share a named volume instead")

    if ctx.egress_mode == "require" and not ctx.proxy_env:
        return Deny("egress-required: the egress gateway is unreachable and --egress require is set")
    return None


# Fields an exec / update body may not carry, with the same slugs the
# create rules use, so a client sees one vocabulary across endpoints.
_EXEC_DENIED_FIELDS: dict[str, str] = {
    "capadd": "cap-add: added capabilities are refused; run without --cap-add",
    "cap_add": "cap-add: added capabilities are refused; run without --cap-add",
    "capdrop": "cap-drop: capability changes are not accepted on exec",
    "cap_drop": "cap-drop: capability changes are not accepted on exec",
    "devices": "devices: host devices are refused; run without --device / --gpus",
    "devicerequests": "devices: host devices are refused; run without --device / --gpus",
    "devicecgrouprules": "devices: host devices are refused; run without --device / --gpus",
    "device_cgroup_rule": "devices: host devices are refused; run without --device / --gpus",
    "pidmode": "namespace: a namespace change is not accepted on exec",
    "ipcmode": "namespace: a namespace change is not accepted on exec",
    "utsmode": "namespace: a namespace change is not accepted on exec",
    "usernsmode": "namespace: a namespace change is not accepted on exec",
    "cgroupnsmode": "namespace: a namespace change is not accepted on exec",
    "networkmode": "network: a network change is not accepted on exec",
    "pidns": "namespace: a namespace change is not accepted on exec",
    "ipcns": "namespace: a namespace change is not accepted on exec",
    "utsns": "namespace: a namespace change is not accepted on exec",
    "userns": "namespace: a namespace change is not accepted on exec",
    "cgroupns": "namespace: a namespace change is not accepted on exec",
    "netns": "network: a network change is not accepted on exec",
    "securityopt": "security-opt: security options are not accepted on exec",
    "security_opt": "security-opt: security options are not accepted on exec",
    "unmask": "security-opt: unmask is refused",
}


def check_exec_create(body: Any) -> Deny | None:
    """``POST /containers/<id>/exec``: an allow-list over the exec body.

    The exec body is a second create surface — ``{"Privileged": true}``
    grants the exec process everything a privileged container would have —
    and was forwarded unexamined. Both APIs use moby's spelling here
    (libpod's exec endpoint decodes the same struct), so one table covers
    both.
    """
    if not isinstance(body, dict):
        return Deny("malformed: request body must be a JSON object")
    try:
        spelling = object_spelling_violation(body, EXEC_KNOWN_KEYS)
        if spelling is not None:
            return spelling
        denial = allow_list_violation(body, EXEC_ALLOWED_FIELDS, denied=_EXEC_DENIED_FIELDS)
        if denial is not None:
            return denial
        if body.get("Privileged"):
            return Deny("privileged: drop --privileged; the gateway never grants it")
    except TypeError, AttributeError, ValueError, KeyError:
        return Deny("malformed: unexpected request shape")
    return None


def check_update(body: Any) -> Deny | None:
    """``POST /containers/<id>/update``: resource limits and restart policy only.

    moby's ``UpdateConfig`` is ``Resources`` plus ``RestartPolicy``; a
    daemon that accepted more from this endpoint would let a client raise
    limits the create policy bounded, so anything outside that set is
    refused rather than forwarded.
    """
    if not isinstance(body, dict):
        return Deny("malformed: request body must be a JSON object")
    try:
        spelling = object_spelling_violation(body, UPDATE_KNOWN_KEYS)
        if spelling is not None:
            return spelling
        return allow_list_violation(body, UPDATE_ALLOWED_FIELDS, denied=_EXEC_DENIED_FIELDS)
    except TypeError, AttributeError, ValueError, KeyError:
        return Deny("malformed: unexpected request shape")


def _split_target(target: str, root: Path, path: Path) -> str:
    rel = path.relative_to(root).as_posix()
    return target if rel == "." else f"{target.rstrip('/')}/{rel}"


def _split_plan_for(src: str, ctx: PolicyContext) -> tuple[Path, list[tuple[Path, bool]]] | None:
    """The resolved root and split plan, or `None` when a fail-safe read-only bind must replace it."""
    plan = split_writable_bind(src, ctx)
    if plan is None:
        return None
    return plan[0][0], plan


def _normalised_destination(dest: str) -> str:
    """`dest` as the daemon resolves it: repeated separators, `.` and `..` folded away."""
    return "/" + posixpath.normpath(dest).lstrip("/") if dest.startswith("/") else dest


def _explicit_destinations(out: dict[str, Any], *, libpod: bool) -> list[str]:
    """Every container path the request mounts something at, before any split."""
    dests: list[str] = []
    if libpod:
        for entry in out.get("mounts") or []:
            if isinstance(entry, dict):
                dests.append(str(entry.get("destination", "")))
        for entry in out.get("volumes") or []:
            if isinstance(entry, dict):
                dests.append(str(entry.get("Dest", "")))
        for entry in out.get("image_volumes") or []:
            if isinstance(entry, dict):
                dests.append(str(entry.get("Destination", "")))
    else:
        hc = out.get("HostConfig") or {}
        for spec in hc.get("Binds") or []:
            parts = str(spec).split(":")
            if len(parts) >= 2:
                dests.append(parts[1])
        for entry in hc.get("Mounts") or []:
            if isinstance(entry, dict):
                dests.append(str(entry.get("Target", "")))
        tmpfs = hc.get("Tmpfs")
        if isinstance(tmpfs, dict):
            dests.extend(str(t) for t in tmpfs)
        # Anonymous volumes: a generated bind at one of these would replace the volume
        # and send the container's writes into the checkout instead.
        volumes = out.get("Volumes")
        if isinstance(volumes, dict):
            dests.extend(str(v) for v in volumes)
    return [_normalised_destination(d) for d in dests if d.startswith("/")]


def _shadow_filter(target: str, explicit: list[str]) -> Any:
    """A predicate: whether a generated mount at a path stays, given the request's other mounts.

    A generated mount at or below another mount the request names under the split's own
    target is dropped: that explicit mount applies there, and the check has vetted it on
    its own. Docker would otherwise refuse the duplicate destination.
    """
    own = _normalised_destination(target)
    nested = [d for d in explicit if d != own and d.startswith(own.rstrip("/") + "/")]

    def keep(dest: str) -> bool:
        path = _normalised_destination(dest)
        return not any(path == d or path.startswith(d.rstrip("/") + "/") for d in nested)

    return keep


def _split_binds_spec(
    spec: str, ctx: PolicyContext, explicit: list[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """The `Binds` entries and structured `Mounts` entries that replace `spec`.

    A generated entry whose path or target holds a `:` cannot be a `Binds` string, so
    it becomes a structured mount, which cannot carry SELinux relabelling or a
    consistency hint, nor a comma in either path; in those cases it is left out, and
    the path stays read-only under its read-only parent.
    """
    parts = spec.split(":")
    src = parts[0]
    if (
        not src
        or not _is_path_like(src)
        or _binds_spec_read_only(spec)
        or not _splittable_binds_spec(spec)
        or _write_protected_hit(src, ctx) is None
    ):
        return [spec], []
    target = parts[1]
    options = [o for o in (parts[2].split(",") if len(parts) == 3 else []) if o and o != "rw"]

    def render(path: str, dest: str, read_only: bool) -> str:
        opts = [*options, "ro"] if read_only else options
        return f"{path}:{dest}:{','.join(opts)}" if opts else f"{path}:{dest}"

    found = _split_plan_for(src, ctx)
    if found is None:
        return [render(src, target, True)], []  # the tree changed since the check: fail safe
    root, plan = found
    keep = _shadow_filter(target, explicit)
    binds: list[str] = []
    mounts: list[dict[str, Any]] = []
    for path, read_only in plan:
        dest = _split_target(target, root, path)
        if path == root:
            # The read-only root keeps the source as the request spelled it, which the
            # spec parse proved is colon-free, so it is never lost to a resolved path
            # that holds a `:` (a symlink pointing at such a checkout).
            binds.append(render(src, target, True))
            continue
        if not keep(dest):
            continue
        if ":" not in str(path) and ":" not in dest:
            binds.append(render(str(path), dest, read_only))
        elif not options and not _splits_mount_string(str(path) + dest):
            mounts.append({"Type": "bind", "Source": str(path), "Target": dest, "ReadOnly": read_only})
    return binds, mounts


def _split_mount_entry(entry: Any, ctx: PolicyContext, explicit: list[str], *, libpod: bool) -> list[Any]:
    if not isinstance(entry, dict):
        return [entry]
    type_key, source_key, target_key = (
        ("type", "source", "destination") if libpod else ("Type", "Source", "Target")
    )
    if str(entry.get(type_key, "")).casefold() != "bind":
        return [entry]
    source = str(entry.get(source_key, ""))
    if libpod:
        writable = not _options_read_only(entry.get("options")) and _splittable_libpod_mount(entry)
    else:
        writable = entry.get("ReadOnly") is not True and _splittable_compat_mount(entry)
    if not writable or _write_protected_hit(source, ctx) is None:
        return [entry]
    base_options = [o for o in (entry.get("options") or []) if str(o) != "rw"] if libpod else []

    def render(path: str, dest: str, read_only: bool) -> dict[str, Any]:
        out = {**entry, source_key: path, target_key: dest}
        if libpod:
            out["options"] = [*base_options, "ro"] if read_only else list(base_options)
        else:
            out["ReadOnly"] = read_only
        return out

    target = str(entry.get(target_key, ""))
    found = _split_plan_for(source, ctx)
    if found is None:
        return [render(source, target, True)]  # the tree changed since the check: fail safe
    root, plan = found
    keep = _shadow_filter(target, explicit)
    rendered = []
    for path, read_only in plan:
        dest = _split_target(target, root, path)
        # A generated compat mount follows the rule the request's own mounts do
        # (`_compat_mount_strings_deny`): the root keeps the source as the request
        # spelled it, and a child is left out, so read-only under its parent.
        spelled = str(path)
        if not libpod and _splits_mount_string(spelled + dest):
            if path != root:
                continue
            spelled = source
        if keep(dest):
            rendered.append(render(spelled, dest, read_only))
    return rendered


def _apply_bind_splits(out: dict[str, Any], ctx: PolicyContext, *, libpod: bool) -> None:
    explicit = _explicit_destinations(out, libpod=libpod)
    if libpod:
        mounts = out.get("mounts")
        if isinstance(mounts, list):
            out["mounts"] = [
                m for entry in mounts for m in _split_mount_entry(entry, ctx, explicit, libpod=True)
            ]
        return
    hc = out.get("HostConfig") or {}
    extra_mounts: list[dict[str, Any]] = []
    binds = hc.get("Binds")
    if isinstance(binds, list):
        new_binds: list[str] = []
        for spec in binds:
            spec_binds, spec_mounts = _split_binds_spec(str(spec), ctx, explicit)
            new_binds.extend(spec_binds)
            extra_mounts.extend(spec_mounts)
        hc["Binds"] = new_binds
    mounts = hc.get("Mounts")
    if isinstance(mounts, list) or extra_mounts:
        existing = mounts if isinstance(mounts, list) else []
        hc["Mounts"] = [
            *(m for entry in existing for m in _split_mount_entry(entry, ctx, explicit, libpod=False)),
            *extra_mounts,
        ]


def apply_create_rewrites(body: dict[str, Any], ctx: PolicyContext, *, libpod: bool) -> dict[str, Any]:
    """Apply the label / HostIp / proxy-env rewrites.

    Precondition: ``check_create(body, ctx, libpod=libpod)`` must already
    have returned ``None`` for this exact body — the relay always calls the
    two in that order. This function does not re-validate shapes
    ``check_create`` already rejected (e.g. a non-dict ``Env``/``Labels``).
    """
    out = copy.deepcopy(body)
    if libpod:
        out["labels"] = with_label(out.get("labels"), ctx.slug)
        for pm in out.get("portmappings") or []:
            if not pm.get("host_ip"):
                pm["host_ip"] = "127.0.0.1"
        if ctx.proxy_env and ctx.egress_mode != "off":
            env = {
                k: v for k, v in (out.get("env") or {}).items() if k.casefold() not in _PROXY_VARS_CASEFOLD
            }
            env.update(ctx.proxy_env)
            out["env"] = env
            # podman's CLI sets `httpproxy: true` on every run, which asks
            # the *daemon* to add its own proxy variables to the container.
            # The gateway is the one deciding the container's egress, so
            # the daemon's copy is turned off whenever ours goes in.
            out["httpproxy"] = False
    else:
        out["Labels"] = with_label(out.get("Labels"), ctx.slug)
        # `out.setdefault` only fills in an *absent* key; an explicit
        # `"HostConfig": null` (which check_create allows - see
        # `_malformed_shape`) leaves `hc` as `None` and the `.get()` below
        # raises. `or {}` normalises both "absent" and "explicit null".
        hc = out.get("HostConfig") or {}
        out["HostConfig"] = hc
        for bindings in (hc.get("PortBindings") or {}).values():
            for b in bindings or []:
                if not b.get("HostIp"):
                    b["HostIp"] = "127.0.0.1"
        if ctx.proxy_env and ctx.egress_mode != "off":
            env_list: list[str] = [
                e for e in out.get("Env") or [] if e.split("=", 1)[0].casefold() not in _PROXY_VARS_CASEFOLD
            ]
            env_list.extend(f"{k}={v}" for k, v in ctx.proxy_env.items())
            out["Env"] = env_list
    _apply_bind_splits(out, ctx, libpod=libpod)
    return out
