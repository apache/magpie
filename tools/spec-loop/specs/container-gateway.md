<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Container gateway (podman / docker inside the sandbox)
status: experimental
kind: feature
mode: infra
source: >
  MISSION.md § Privacy, security and supply-chain integrity ("Layered
  sandbox by default"); RFC-AI-0004 Principle 2 (secure sandbox by
  default) and RFC-AI-0003 § 4.4 (egress-allowlist gateway).
  Implemented in tools/container-gateway/, a SessionStart/SessionEnd/
  PreToolUse hook in tools/agent-isolation/, the reference .claude/settings.json,
  tools/sandbox-lint/expected.json, the setup-isolated-setup-doctor /
  -verify / -install skills, docs/setup/secure-agent-setup.md and
  docs/setup/sandbox-troubleshooting.md.
acceptance:
  - A sandboxed `podman` or `docker` command works with the OS sandbox
    fully on, with no daemon socket, machine identity file or CLI in
    `sandbox.filesystem.allowRead` / `allowUnixSockets` beyond the
    gateway's own sockets.
  - Every container, pod, volume and network created through the
    gateway carries the project label, and every list / inspect /
    exec / logs / stop / remove / prune / connect call is restricted
    to resources carrying that label.
  - A create request that asks for privileged mode, extra
    capabilities, devices, a host or foreign namespace, an
    unconfined security option, or a bind mount outside the project
    root and any `--extra-bind-root` is refused with HTTP 403 and a
    one-line reason.
  - >-
    A writable bind mount whose source is, contains or sits under a
    write-protected path is refused with HTTP 403; the same bind
    read-only is allowed. A writable bind of a checkout root (the project
    root, an extra bind root, or a directory holding a `.git`) is split
    instead: the root read-only, a writable bind for each child covering
    no protected path, the split repeated one level down for a child that
    still covers one, and protected children read-only. The protected paths are `.claude/settings.json`,
    `.claude/settings.local.json`, `.claude/hooks`, `.claude/skills`,
    `.claude/commands`, `.claude/agents`, `.mcp.json` and
    `.git` under every bind root (and inside each of its existing
    `.claude/worktrees/<name>`) and a linked worktree's main checkout,
    the common git directory's `hooks` and `config` and a linked
    worktree's own git directory (located through its `.git` file), the
    run directory and the personal layer. Missing paths count, symlinks
    are resolved, spellings are compared case-folded and by file
    identity, and the set is taken at start and recomputed per request.
    A bind source is an absolute path without a `..` component.
    Only an exact `ro` makes a bind read-only, and `U` beside it counts
    as writable. Overlay mount options (`O`, `upperdir=`, `workdir=`)
    are refused outright.
  - A create, exec, update or build request carrying a field or query
    parameter the gateway has not learned is refused with HTTP 403;
    the create body, the exec body, the update body and the build
    query are all allow-lists. Fields whose value could name a host path,
    another network or a runtime setting have value rules of their own
    (the README's rule table lists them).
  - >-
    Every rule reads request keys through one canonicalisation step
    (`canonical.py`): a JSON object repeating a key, or spelling one
    key two ways, is refused; a key the gateway reads must be spelled
    canonically; the fully-modelled levels refuse unknown keys; a query
    parameter spelled two ways, unless each spelling carries one value and
    the same one, or a single-value one the gateway reads given twice or
    in another spelling, is refused (one shared value reads alike on both
    daemons, and remote podman's attach sends `detachKeys` and
    `detachkeys` so); and the relay
    forwards the parsed body re-serialised, never the client's bytes;
    a chunked body that streams through is re-framed the same way.
  - Containers created through the gateway receive `HTTP_PROXY` /
    `HTTPS_PROXY` / `NO_PROXY` pointing at the egress gateway when it
    is reachable; the `require` mode refuses creation when it is not,
    and always refuses a classic image build.
  - A start, restart, init or attach, and a copy into or out of a
    container, applies the bind rules again to the container's mounts as
    their sources resolve then, and to the containers started with it. A
    copy into a container that has a write-protected path or a checkout
    root mounted is refused with HTTP 403, read-only mounts included.
  - A restart policy, Podman's health check action that restarts the
    container, or its startup health check with retries, is refused with HTTP 403 for a container with a host-path
    bind, on create, on update and through the pod it joins, because the
    daemon's own restarts mount the bind again without a check. Named
    volumes keep their restart policy.
  - The body of an image build, an image load or an archive upload is
    forwarded as `application/x-tar`, form data there is refused, and a
    body on any other route the policy does not read is dropped.
  - Each backend (Podman machine, Docker Desktop, Linux docker.sock,
    Linux rootless podman) is optional; the gateway serves whichever
    exist and exits quietly when none does. The doctor reports ⊘, not
    ✗, in that case.
  - With `serve --buildkit`, the gateway runs one rootless `buildkitd`
    container per project from a create body fixed in `builder.py`
    (image pinned by digest, no insecure entitlement, no host bind, no
    published port, state in a project-labelled volume), starts it when
    a client inspects or execs into it by name, and removes it when the
    gateway exits. A client may only inspect it, read its logs, and exec
    exactly `buildctl dial-stdio` into it, and only into the container
    ID the running gateway created and saw become ready; every other
    exec or action on it is refused with HTTP 403, as is starting or
    inspecting an exec in any other builder and connecting any builder
    to a network. Clients are refused the builder names, a mount or
    remove of a builder's state volume, a volume prune while the gateway
    holds or is starting a builder or the state volume exists, and any
    `org.apache.magpie.` label other than the project label.
---

# Container gateway (podman / docker inside the sandbox)

## What it does

Lets sandboxed shell commands drive `podman` and `docker` without
weakening the sandbox. Today the only ways to use a container runtime
from the sandbox are to exclude the CLI from the sandbox (upstream
Claude Code guidance for `docker`) or to allow the daemon socket in
`sandbox.network.allowUnixSockets`. Both hand the agent the daemon,
and the daemon is root-equivalent over everything it can mount: the
default Podman machine on macOS mounts `/Users`, `/private` and
`/var/folders` read-write, so its API socket is a bind-mount away from
`~/.ssh`. Upstream's own sandbox documentation names the docker socket
as the canonical example of an `allowUnixSockets` entry that grants
host access.

The container gateway is a per-project policy proxy in front of the
daemon socket, in the same family as the egress gateway: it runs
outside the sandbox, listens on unix sockets the sandbox may reach, and
enforces a default-deny policy on the Docker-compatible API that both
CLIs speak. Three properties fall out of the policy:

1. **Containers only.** The agent reaches the daemon exclusively through
   the API surface the gateway forwards, and the gateway strips every
   request shape that would turn a container into host access.
2. **This project's containers only.** Every resource the gateway
   creates is labelled with the project; every read or act call is
   filtered to that label. Two projects on one machine share a daemon
   and see disjoint worlds.
3. **Egress through the gateway.** Containers get the egress
   gateway as their HTTP proxy, so tools that honour proxy variables
   are bound by the gateway's host allow-list, which is separate from the
   sandbox's: the project-local ASF fragment does not extend it, so an ASF
   project runs its own gateway with those hosts in `EGRESS_ALLOW_EXTRA`
   (#1978). This is
   a friction layer, not a wall: a raw socket from inside a container
   bypasses it, exactly as RFC-AI-0004 says of the permission layer.

## Where it lives

- `tools/container-gateway/` — the tool: `pyproject.toml` (stdlib-only
  runtime, `dev` group for pytest / ruff / ty), `src/container_gateway/`
  (`__main__.py` CLI — serve / stop / status, `daemon.py` run directory,
  pid file, sockets, process lifetime and the git-common-dir anchor check,
  `layers.py` personal-layer resolution, `relay.py` and `http.py`
  unix-socket HTTP relay, `routes.py` API path mapping, `decisions.py` /
  `policy.py` / `policy_shape.py` pure request/response policy,
  `backends.py` discovery, `labels.py` project identity, `settings.py`
  the Claude Code settings block and its guarded merge behind
  `container-gateway settings [--apply]`), `tests/`, `README.md` (how-to) and `tool.md`
  (contract). Capability: `substrate:sandbox`. Harness: agnostic.
- `tools/agent-isolation/container-gateway-hook.sh` — Claude Code
  `SessionStart` (`start`) / `SessionEnd` (`stop`) / `PreToolUse` on
  `Bash` (`ensure`, before a `docker` / `podman` command) hook, installed to
  `~/.claude/scripts/` by `setup-isolated-setup-install` like the other
  hook scripts. Other harnesses start the gateway by hand or from their
  wrapper; the hook is a convenience, not the mechanism.
- `.claude/settings.json` (reference, and the copy in
  `docs/setup/secure-agent-setup.md`): `env.CONTAINER_HOST`,
  `env.DOCKER_HOST`, `sandbox.network.allowUnixSockets` entries for the
  two gateway sockets. `tools/sandbox-lint/expected.json` mirrors them.
- `docs/setup/sandbox-troubleshooting.md` → *Docker / Podman command
  fails with a socket error*: rewritten to route through the gateway;
  `plugins/magpie-setup/skills/isolated-setup-doctor/SKILL.md` probe 3
  and `isolated-setup-verify` gain gateway checks;
  `tools/skill-evals/evals/setup-isolated-setup-doctor/` fixtures.
- `docs/rfcs/RFC-AI-0004.md` Principle 2 architecture table: a
  *socket gateways* row naming the egress gateway and the container
  gateway, cross-referencing RFC-AI-0003 § 4.4.

## Behaviour & contract

### Process model

One gateway process per project, keyed by the project root. It listens
on `<run-dir>/podman.sock` (libpod + compat API, for the podman CLI) and
`<run-dir>/docker.sock` (compat API, for the docker CLI), where
`<run-dir>` is the `run/` directory of the personal config layer:
`<project>/.apache-magpie-local/run` for a project that has adopted
Magpie, `<git-common-dir>/apache-magpie/run/<worktree-id>` for one that has not (inside
the git directory, never the working tree; for a linked worktree the
common directory is the main checkout's `.git`, which is then the trust
anchor the run-directory guards walk from). `<worktree-id>` is `main`
for the main working tree and the linked worktree's `.git/worktrees/<name>`
name, validated against `[A-Za-z0-9._-]+` (anything else is refused), so
every worktree has its own gateway. `serve` refuses a socket path over
the 103-byte macOS `sun_path` limit before creating anything. Outside a git repository an
unadopted project has no default and `serve` requires `--run-dir`. The
run directory and the personal layer are never accepted as bind-mount
sources. In a linked worktree of an adopted project, which reads its main
checkout's `.apache-magpie-local/` when it has none of its own, both
that directory and the worktree's own are excluded; the run directory
itself stays per worktree and never falls back to the main checkout.
Every setting that names a gateway socket needs its **absolute**
path. `CONTAINER_HOST` / `DOCKER_HOST` do **not** honour a
project-relative `unix://./…` value: a `unix://` URL's authority is
parsed as a host component, so `unix://./x` dials `/.//x`,
`unix://x` dials `/x/`, and `unix:x` dials `//` (verified against
podman 6.1.0). `sandbox.network.allowUnixSockets` has no relative
form either. The committed baseline therefore carries **neither** —
no gateway `env` block and no gateway-socket entry. The operator
adds both, with absolute paths, to the gitignored, per-project
`.claude/settings.local.json` by hand (the block is in
[Container gateway](../../../docs/setup/secure-agent-setup.md#container-gateway)
in the setup guide, and `setup-isolated-setup-install` Step L proposes
it as a settings diff). `/magpie-setup:setup config` Step 3h offers to
write it: `container-gateway settings` prints the block from the
gateway's own default run directory (it takes no `--run-dir`, and
refuses a run directory `serve` would refuse), and `--apply` merges it
into `.claude/settings.local.json` on the operator's yes, only when git
ignores that file (exit 0 of `git check-ignore`), additively, under an
exclusive lock with a re-read and an inode/mtime/size guard on the path,
never through a symlinked file or directory, never overwriting a
different existing `env` value (exit 3) and never writing the Linux
`allowAllUnixSockets` widening. Step 3h runs it from the operator's own
install with the interpreter the hook vets (the hook's dry run prints
both), never from `<framework>`, because the write leaves the sandbox. The macOS limit of 104 bytes on a socket path is
checked at start and reported.

The gateway must run **outside** the sandbox: it connects to the real
daemon socket, which the sandbox denies by design, and it also has to
`bind()` its own two gateway sockets, an operation the sandbox refuses
unconditionally regardless of the destination path — there is no sandbox
configuration under which the gateway process itself could run inside the
sandbox it exists to let other processes reach through. Start-up order:
discover backends, refuse to start when the run directory is
world-writable, bind the gateway sockets with mode `0600`, write a pid
file, serve. It exits on `SessionEnd`, on `SIGTERM`, or after an idle
timeout (default 4 h) as a backstop for sessions that end without the
hook firing. A second start for the same project is a no-op when the
pid file names a live process.
The hook's `stop` leaves before any of its checks when no pid file
exists in `<root>/.apache-magpie-local/run` or under
`<git-common-dir>/apache-magpie/run/`, since all `SessionEnd` hooks
share one short budget; any pid file there, stale or planted, takes
the full path. Removing one grants nothing: the gateway's own `stop`
finds what to stop through it, and the idle timeout still applies.

The gateway can also exit while a session still needs it — the idle timeout, another
session on the same project ending (its `SessionEnd` stops the one
gateway both share), a crash — so the hook's `ensure` action, wired as a
`PreToolUse` hook on `Bash`, starts it again before a `docker` /
`podman` command finds it gone. `ensure` leaves at once for a command
naming neither CLI nor a word the project declares in
`MAGPIE_CONTAINER_GATEWAY_ENSURE_WORDS` (space-separated plain words such
as `breeze`, for tools that reach the gateway without naming a CLI). The
hook reads that key from the `env` of the session project's
`.claude/settings.json` and `.claude/settings.local.json` itself, regular
files only, because Claude Code starts a managed-settings hook without the
repository settings' `env`; words in its own environment are added, and one
word outside `[A-Za-z0-9_.:-]` drops them all. It then judges the directory the session started in —
`CLAUDE_PROJECT_DIR`, which Claude Code sets on every hook and a
settings `env` entry cannot override — never the payload's `cwd`, which
follows the agent's `cd` and, judged from elsewhere, would leave the
session project's write grants uncounted; without the variable it does
nothing. It runs every check `start`
runs before it executes anything (so on-demand start reaches nothing
`start` would refuse),
asks the gateway's `status` whether it already serves, and otherwise
starts it and waits up to five seconds for it to serve, so the command
does not race the start. It never blocks the command.
"Serve" means `status` reports a serving backend, not merely a live pid:
the gateway takes its pid lock before it discovers backends and binds
its sockets, so waiting on the pid let the command race the bind. The
wait ends early once the gateway has come up and exited again (no
backend) or never came up (#1826). The `PreToolUse` wiring carries no
`if` filter, which missed `docker-compose`, `podman-compose` and
path-qualified CLIs; the script's own check leaves in about 10 ms.

### Hook trust model

The hook runs outside the sandbox, so everything it executes — the
interpreter, the standard library under it and the gateway source — must
live where neither the repository being opened nor a sandboxed command,
which runs without a prompt, can write; otherwise sandboxed code planted
there would run unsandboxed at the next session start (#1784).

- **Writable roots.** A path is refused when it resolves, through every
  symlink hop, under the project root, `~/.cache`, `~/.local`,
  `/tmp/claude*`, `/private/tmp/claude*`, `$CLAUDE_CODE_TMPDIR`, or any
  `sandbox.filesystem.allowWrite`, `permissions.additionalDirectories` or
  `Edit` / `Write` allow-rule path in the user, project, local or managed
  settings (relative entries resolved against their own settings root;
  an entry with `..` refuses everything). In a linked worktree the main
  checkout and its settings count too. A write grant over a system or
  package-manager location (`/usr`, `/opt`, `/Library`, …) refuses the
  gateway outright. A settings path that is not a regular file refuses
  the start without being opened, so a planted FIFO cannot stall the
  hook (#1826).
- **Interpreter.** Never looked up on `PATH`. Candidates, in order: an
  operator pin in `~/.claude/scripts/container-gateway/python`, fixed
  Homebrew and system locations, then uv-managed CPython under
  `~/.local/share/uv/python` (newest first), the one exemption from the
  `~/.local` refusal, holding only for a real, unlinked directory and only
  while no settings scope grants writes over it; the first 3.14+
  interpreter (the gateway's `requires-python`; a test keeps the hook's
  floor equal to it, #2850) outside every writable root wins. A virtualenv or launcher
  stub is never run, `<prefix>/lib/python3.X` must be a real directory,
  and every symlink in the standard library and the libpython beside it
  must stay inside the prefix or pass only through system locations at
  each step. It runs by its canonical path with `-I -S` and a one-line
  bootstrap that puts the source on `sys.path`, so no `PYTHON*`
  variable, site-packages or the opened project reaches it (#1769, #1784).
  `container_gateway stop` recognises that bootstrap command line
  (`HOOK_BOOTSTRAP`, kept identical to the hook by a test) as well as the
  `-m` form.
- **Source.** `$MAGPIE_CONTAINER_GATEWAY_SRC` (absolute, resolved once)
  or `~/.claude/scripts/container-gateway/src`, judged file by file and
  refused if it holds a symlink; a copy inside the repository, an
  `.apache-magpie/` snapshot included, is never used.
  `$MAGPIE_CONTAINER_GATEWAY_ARGS` is allow-listed token by token;
  anything else, notably `--extra-bind-root`, makes the hook ignore the
  whole variable.
- **Environment.** Helpers (`jq`, `git`, `readlink`, `dirname`, `find`)
  come from a fixed root-owned `PATH`; every inherited `GIT_*` variable is
  dropped; the physical cwd and the account database's home (its
  `.cache`, `.local` and user settings, whatever `$HOME` says) count as
  writable (#1789). The checkout root is also derived from the nearest
  directory holding a `.git`, and the hook refuses when git's toplevel
  differs from it or `core.worktree` is set (#1804). The shebang is
  `#!/bin/bash -p`, which ignores `BASH_ENV`, exported functions and
  `SHELLOPTS`, so the hook must be executed directly by its absolute
  path, never as `bash <path>` or through a `~` the launching shell
  expands from `$HOME`; it refuses to start when the account home cannot
  be determined (#1793). The script avoids here-strings, which bash 3.2
  backs with a temporary file and which failed open when that file could
  not be created (#1790).
- **Worktree records.** The first main checkout the hook confirms for a
  linked worktree (its `worktrees/<name>/gitdir` must point back) is
  recorded under `~/.claude/magpie-gateway/worktrees`, keyed by the
  SHA-256 of the path, and a later run deriving a different one refuses
  until the operator deletes the record, so a session cannot hide the
  main checkout's grants by rewriting `.git` metadata. The record
  directory is refused for every checkout when it is sandbox-writable or
  a symlink (#1790).
- **Known gap.** Write grants given only on the command line
  (`--add-dir`, a `--settings` file) or mid-session without saving them
  (`/add-dir`) are invisible to a hook (#1789).

### Backends

Discovery runs once, at start, not on a timer or per-request: a backend
that appears (a Podman machine started, Docker Desktop launched) after the
gateway is already serving is not picked up until the next restart. The
hook's `SessionStart` / `SessionEnd` lifecycle means this is normally a new
session away, not a standalone daemon adopters manage by hand.

Discovery, in order, all optional:

| Backend | Where the socket comes from | Serves |
|---|---|---|
| Podman machine (macOS) | `podman machine inspect --format '{{.ConnectionInfo.PodmanSocket.Path}}'` of the default machine, run by the gateway outside the sandbox | podman.sock (libpod + compat) and docker.sock (compat) when no docker backend exists |
| Rootless podman (Linux) | `$XDG_RUNTIME_DIR/podman/podman.sock`; when absent and `podman` is installed, `podman system service --time=0` is started as a child | same as above |
| Docker Desktop, Colima or another docker context (macOS) | the current context's Unix endpoint, read from `~/.docker/config.json` and the context store (`~/.docker/contexts/meta/<sha256 of the name>/meta.json`) rather than by running `docker`, which is not on the hook's PATH; else `~/.docker/run/docker.sock` | docker.sock (compat) |
| dockerd (Linux) | `/var/run/docker.sock` | docker.sock (compat) |

The podman CLI needs the libpod API and therefore only ever talks to a
podman backend. The docker CLI talks to a docker backend when one
exists, otherwise to podman's compat API. When no backend exists the
gateway logs one line and exits 0; nothing else in the setup depends on
it running.

The gateway never reads the Podman machine's ssh identity, never uses
the `ssh://` connection, and never reads `~/.config/containers/auth.json`.
From `~/.docker/config.json` it takes the `currentContext` name and
nothing else, never `auths`, `credsStore` or `credHelpers`: registry
credentials stay outside the sandbox and pulls are anonymous.

### Request policy

The policy is a pure function `decide(request) -> Allow | Rewrite |
Deny(reason)` over the parsed request (method, normalised path with the
`/v1.NN` or `/v5.x.y/libpod` prefix stripped, query, JSON body). It is
applied identically to the compat and libpod path families.

`Request`, `Allow`, and `decide` live in `decisions.py`, the single entry
point the relay calls per request; `decisions.py` imports from `policy.py`
(the create-time and label rules), which in turn imports from
`policy_shape.py` (the compat/libpod field tables and malformed-shape
detection). Imports are one-way only — `policy.py` never imports back from
`decisions.py`, and `policy_shape.py` never imports from either of the
other two — so the three modules form a strict layering rather than a
cycle.

**Allowed endpoint families** (each with the label rule below):
containers and pods (create, start, stop, kill, restart, pause,
unpause, wait, remove, inspect, list, logs, top, stats, exec create /
start / inspect / resize / remove, attach, archive get / put, commit, export,
rename, update, prune); images (list, inspect, history, pull / create,
build, tag, remove, prune, load, save, search); volumes and networks
(list, inspect, create, remove, connect, disconnect, prune); system
(ping, version, info, events, df); `_ping`, `/version`, `/info`.

**Denied outright**: `auth` (registry login), image push, pod prune
(Podman takes no filters on it, so it cannot be limited to the label), swarm,
services, tasks, nodes, plugins, secrets, configs, distribution, session,
`system/dial-stdio`, and any path not in the allowed families. Unknown
API versions are forwarded as-is after policy; unknown paths are denied,
not forwarded. A single segment after a family (`json`, `create`,
`prune`, `load`, `get`, `search`) is the collection endpoint only under
its own method (`GET` for `json` / `get` / `search`, `POST` for the
rest); under any other method it is the name of a resource and is
label-checked like any other name (`DELETE /containers/json` removes the
container called `json`).

**Label rule.** The gateway derives the project slug from the resolved
project root (the same `/`→`-` slug Claude Code uses for its scratch
tree) and:

- injects `org.apache.magpie.project=<slug>` into every container,
  pod, volume, network and build request (`Labels`, `labels`, and the
  build `labels` query parameter);
- injects `label=org.apache.magpie.project=<slug>` into the `filters`
  of every list, prune and events call, merging with filters the client
  sent and emitting every key in list form, because the daemon rejects a
  mix of the list and object forms as `invalid filter` (#1991); on events
  the client's own `label` values (any case spelling of the key) are
  replaced rather than merged, because podman matches an event against
  any one value of a filter key;
- filters the response of every container, pod, volume and network
  list, and the `Containers` / `Volumes` of `system df`, to entries
  carrying the label, because the daemons ignore the label filter on
  `system df` (df entries need not carry labels, and libpod's never do,
  so they are matched against a label-filtered container and volume
  list); a `system df` answer keeps only known fields, and its newer
  container and volume usage objects carry this project's items and
  count; a list response
  that cannot be parsed is a `502`, never the unfiltered body;
- for every by-name or by-id call, inspects the resource first through
  the backend, checks the label, and re-issues the call by ID, so a name
  that is re-bound between the check and the act cannot escape;
  the relay's own libpod calls (these inspects, a volume pre-create)
  name the `v4.0.0` prefix, because Podman answers an unversioned
  `/libpod/...` path with a 404 that the label check would read as
  "not this project's";
- treats images differently: pull, list, inspect, history, save and
  build are allowed on any image. Remove and tag require the project
  label or an entry in the project's loaded-image ledger. A foreign
  project label always prevents ledger access.
  Every gateway tracks Docker and Podman loads, including BuildKit
  `--load`, with or without `--buildkit`. Before forwarding a load it
  snapshots backend image IDs. On success it checks both tags and
  immutable IDs against digests computed from the uploaded archive:
  a config digest, or, for Docker's containerd image store, the digest
  of the manifest or index that leads to a config in the archive.
  Only new IDs without a foreign project label qualify.
  The gateway records them under the operator's
  `~/.claude/magpie-gateway/loaded-images/` before completing the
  response. Failed verification grants no access. A ledger write
  failure logs a warning and leaves the backend response intact.
  Image prune selects dangling images carrying the project label.
  Without extra client filters, the gateway also inspects ledger
  entries and merges successful dangling-image deletions into the
  prune response. Docker deletes authorised by the ledger, including
  those during prune, force `noprune=1` to preserve parent images.
  Podman's `POST /libpod/images/pull` maps to the same pull action as
  Docker's `POST /images/create`; its `tlsVerify` query parameter must be
  spelled exactly and given once, and any value other than `true` / `1`
  is refused, so a client cannot turn registry TLS verification off.

**The create body is an allow-list.** A container or pod create body
may carry only the fields the gateway has learned — the ones it reasons
about, plus the inert ones real `docker run` / `podman run` bodies send —
and any other key, at the top level or under `HostConfig`, is refused
with `unknown-field`. A deny-list over an unbounded JSON body cannot be
right by construction: libpod's `rootfs`, `overlay_volumes`, `env_host`,
`log_configuration` and `secret_env` each turn a container into host
access on their own, and each was an `Allow` while the policy enumerated
what was forbidden. Those fields keep reasons of their own, and are
refused on a *set* value rather than on mere presence, because both CLIs
serialise the zero value of every member of their create struct on every
request. The exec body and the update body are allow-lists in the same
way. The cost of the posture — a field the gateway has not learned is
unavailable through it — is recorded under *Limits and residual risks*
in [`tools/container-gateway/tool.md`](../../container-gateway/tool.md).

**The build query is an allow-list too.** `POST /build` is a create in
disguise: its `RUN` steps execute with whatever the query asks for.
Parameters that reach the host — `volume`, `remote`, `securityopt`,
`cgroupparent`, `ulimits`, `devices`, `secrets`, `ssh`, `session`,
podman's `addcaps` / `labelopts` / `extrahosts`, a `networkmode` outside
the create path's keyword set, an `nsoptions` entry joining a host
namespace other than `user`, an `output` naming a filesystem
destination, an `isolation` other than the default OCI one (buildah's
`chroot` has no network namespace of its own), an image name (`t`,
`tag`, `manifest`, `from`, a bare `output`, an image build context) with
a transport prefix or a path in it — are refused, and
anything not enumerated is refused as `denied-build-parameter`. The
JSON-valued `nsoptions`, `idmappingoptions` and
`additionalbuildcontexts` entries are closed key sets, and only an
image build context passes: an `IsURL` one is refused like `remote`,
and a local one names a host path. A build whose
`nsoptions` names no network namespace gets
`{"Name":"network","Host":false,"Path":""}` appended (a private
one): podman gives a build sent without `nsoptions` the host network,
and remote podman's own `nsoptions` names only the user namespace.
`nsoptions` must therefore arrive spelled exactly so, once. When the egress mode is not `off` and a proxy
is resolved, `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` are merged into
`buildargs` (client-supplied values for those names dropped first) and
podman's own `httpproxy` is turned off, so property 3 covers the `RUN`
steps of a build. The Dockerfile itself is not read, so `--egress require`
refuses the build.

**Denied outright by action**: `checkpoint`, `restore`, `generate` and
`play` on containers and pods — the first two name a host path for the
daemon to write, the last two hand the daemon a Kubernetes YAML it acts
on wholesale. `export` and `import` are refused as query parameters on
every route, as a backstop for a verb this policy has not enumerated.

**Create-time rules** (containers and pods; the same fields under
`HostConfig` in compat and at top level in libpod):

| Field | Rule |
|---|---|
| `Privileged` | deny |
| `CapAdd` | deny any; `CapDrop` allowed |
| `Capabilities` | deny any non-null value (it names the whole capability set); a case variant of the key is refused as ambiguous |
| HostConfig members at the top level of a compat body | deny any value but `null`, `false`, `0` or `""` (an empty list is a setting for `MaskedPaths` / `ReadonlyPaths`): older dockerd releases read them there when `HostConfig` is absent, and the rules here read only `HostConfig` |
| `Devices`, `DeviceRequests`, `DeviceCgroupRules` | deny |
| `PidMode`, `IpcMode`, `UTSMode`, `UsernsMode`, `CgroupnsMode` | allow-list of safe values (`private`, `pod`, `auto`, `keep-id`, `nomap`, `shareable`, or unset) plus `container:<id>` when `<id>` carries the label; every other value, including `host` and any value the allow-list does not recognise, is denied |
| `NetworkMode` | allow-list of safe keywords (`default`, `bridge`, `none`, `private`, `slirp4netns`, `pasta`, `pod`, or unset) plus a named network that looks like a real network name and carries the label, checked by the relay; `host`, `container:<id>` without the label, and anything else are denied |
| `SecurityOpt` | allow-list per key: `seccomp` only `""` / `default`; `apparmor` denies only `unconfined` (any other value, including a custom profile, is allowed); `label` denies `disable` and the unconfined SELinux types `type:spc_t` / `type:unconfined_t` (libpod `selinux_opts` likewise); `no-new-privileges` allows only `""` / `true` (any other value, including `false`, is denied); `systempaths` allows only `""` (any non-empty value is denied); an unrecognised key (including `unmask`, `proc-opts`) is denied outright |
| `Sysctls`, `CgroupParent`, `Runtime`, `Isolation` | deny |
| `Annotations` | only `org.opencontainers.image.*` |
| `MaskedPaths`, `ReadonlyPaths` | deny when set to an empty list |
| `Binds`, `Mounts[type=bind]`, libpod `mounts` | source must resolve (symlinks followed, on the host) under the project root or a `--extra-bind-root`; anything else denied. A writable bind covering a write-protected path (`.claude/` settings, hooks and skills, `.git`, the git directory's `hooks` / `config`) is denied; read-only is allowed. `tmpfs` allowed |
| `Mounts[type=volume]`, named volumes in `Binds` | the named volume must carry the label, checked (and, for an unknown name, pre-created labelled) by the relay before the backend ever sees the create call |
| `VolumesFrom` | refused outright — sharing another container's mounts would need the same by-id label check the relay does for named volumes/networks, and the common case is already covered by a named volume |
| `PortBindings` / `publish` | allowed; an empty `HostIp` is rewritten to `127.0.0.1` |
| `Env` | proxy variables injected per the egress rule below; a client-supplied value for the same names is replaced |

Named volumes and named networks are the two by-name references the pure
`decide()` function cannot fully resolve on its own — it can validate shape
and queue the label check, but only the relay has a live connection to the
backend to actually perform it. The relay therefore inspects (and, for an
unrecognised **volume** name only, pre-creates labelled) every named volume
and network a create request references before forwarding the request, and
refuses with the same `label-check` reason a by-name act call uses when the
resource exists but does not carry the label. A named **network** that does
not already exist is refused outright — the relay never creates a network on
the caller's behalf, unlike volumes.
The same holds for the pod a libpod create joins (`pod`), the containers
it names in `dependencyContainers`, and a pod create's
`serviceContainerID`: each must exist, carry the label and not be a
managed builder, and is
forwarded by its full ID.

Because the relay trusts any volume that carries the label, a volume created
through the gateway (`POST /volumes/create`, compat or libpod) must not be
able to name a host resource: the create is refused when it names a driver
other than `local` or carries any driver options (compat `DriverOpts`, libpod
`options`), since `local` with `type=none,device=/,o=bind` is a host-root
bind. Empty options and the `local` driver, which both CLIs send on every
plain create, pass. Both volume create bodies are closed key sets: moby's
`CreateOptions` (a `ClusterVolumeSpec` refused), and podman's
`VolumeCreateOptions`, which remote podman sends under its Go field
names (`Name`, `Labels`, ...; the lowercase spellings are accepted too,
never both, and a `Label` value is refused). The project label goes into
the spelling of `labels` the client used.

A network create (compat or libpod) is a closed key set too, with its
IPAM / subnet entries, and makes only a plain bridge: any driver but
`bridge`, a libpod `network_interface`, a driver option outside the
MTU / `isolate` / `metric` / inter-container set, an IPAM driver other
than the built-in one, IPAM options, and a swarm-scope, ingress or
config-only network are refused.

Image pull, import and load queries are allow-lists of the parameters
the CLIs send (`denied-image-parameter` otherwise); a compat import
from a URL (`fromSrc` other than `-`), which the daemon fetches outside
the egress proxy, is refused.

Rewrites are logged at debug level; denials are returned as
`403 {"message": "container-gateway: <rule> — <what to change>; see
docs/setup/sandbox-troubleshooting.md#…"}` so both CLIs print the
reason verbatim. A failed label check on an inspect of a container, pod,
volume or network is returned as `404` with the same body, for a missing
name and for another project's alike, because clients probe for a name
with an inspect and carry on only after a `404`. When the backend gives
neither a 2xx nor a 404 to the label check, the inspect is refused with
`403`, so an outage never reads as "not found".

### Egress rule

At start the gateway resolves the egress gateway address for each
backend: the egress gateway's listen port plus the host alias the
backend gives containers (`host.containers.internal` for Podman
machine, `host.docker.internal` for Docker Desktop, the bridge or
`host-gateway` address on Linux, where the egress gateway must be
listening on that address rather than loopback). It probes the address
from the host once. Modes:

- `inject-if-available` (default): inject `HTTP_PROXY`, `HTTPS_PROXY`,
  `NO_PROXY=localhost,127.0.0.1,<host alias>` when the probe
  succeeded; otherwise create without them and log one warning per
  session. The doctor surfaces the warning.
- `require`: refuse container creation with 403 while the egress
  gateway is unreachable.
- `off`: never inject. For adopters who run their own filtering.

The proxy variables are the extent of the network control. `--network
host` is denied above; custom DNS and extra hosts are forwarded
unchanged.

### BuildKit builder

`POST /grpc` and `/session` stay refused. With `--buildkit` (off by
default; the session hook never passes it) the gateway owns one
BuildKit builder per project, which buildx's `docker-container`
driver reaches through `docker exec <builder> buildctl dial-stdio`.
`builder.py` fixes everything about it: the `moby/buildkit` rootless
image pinned by digest; an entrypoint that writes a `buildkitd.toml`
inside the container with `insecure-entitlements = []` and, by
default, only the official Dockerfile frontend allowed as a `# syntax=`
image (a default, not a boundary: BuildKit checks the frontend name
before resolving named contexts, so a client's `--build-context
docker/dockerfile=docker-image://...` runs another frontend; a frontend
has a `RUN` step's isolation and the client's own build API, so it
gains nothing; kept so a Dockerfile cannot choose its frontend); the
seccomp, AppArmor and system-path profiles BuildKit documents for
rootless `buildkitd`, and nothing else (no privilege, capability, bind,
device or port); limits of 4 GiB memory (`MemorySwap` equal, so no
swap on top) and 4096 processes by default, no CPU limit; state in the
volume `buildx_buildkit_<node>_state`,
labelled with the project and the gateway-only
`org.apache.magpie.managed=buildkitd`. The node name is `magpie-` plus
the first 12 hex digits of the SHA-256 of the project slug, so each
worktree has its own builder.

The relaxed profiles are the set BuildKit's `docs/rootless.md` gives
for rootless `buildkitd` without `--privileged`: `seccomp=unconfined`
for the `unshare` and `mount` syscalls rootlesskit and runc make,
`apparmor=unconfined` for the filesystem mounts (AppArmor hosts only),
and `systempaths=unconfined` so each `RUN` step gets its own `/proc`.
The Engine API has no `SecurityOpt` for system paths (the daemon
refuses it; the docker CLI rewrites it client-side), so the create body
carries `SecurityOpt` `seccomp=unconfined` and `apparmor=unconfined`
plus `MaskedPaths: []` and `ReadonlyPaths: []`; with a Podman backend,
whose compat API ignores those lists, `SecurityOpt` also carries
`systempaths=unconfined`, which Podman's parser accepts, and
`label=disable`, since the Podman machine's SELinux policy refuses the
nested `/proc` mount each `RUN` step makes. Clients stay
refused all of these. A start step the daemon refuses reports the
daemon's `message` (control characters removed, about 300 characters)
in the 403 reason and the log.
The builder is still never privileged, has no added capability, host
bind, device or port, runs `buildkitd` as uid 1000 in a user
namespace, and is granted no entitlement; each `RUN` step still gets
BuildKit's default seccomp profile, which `executor/oci/spec_linux.go`
applies unless `security.insecure` is granted. The cost is that a
compromised `buildkitd` can make those syscalls against the backend
VM's or host's kernel, which the gateway's other containers cannot;
this is why the builder is off by default and operator-only. buildx's
own `docker-container` driver runs its builder `--privileged`.
`--oci-worker-no-process-sandbox` was rejected: it lets `RUN` steps
kill or ptrace `buildkitd` and still needs seccomp and AppArmor
relaxed.

The limits are the operator's alone: `--buildkit-memory SIZE` (bytes
or a binary `k`/`m`/`g` suffix, case-insensitive; at least 512 MiB, at
most the host's physical memory when it can be read) and
`--buildkit-pids N` (at least 256), with `0` / `unlimited` lifting the
limit (no `Memory` / `MemorySwap` sent, which both daemons read as no
limit; `PidsLimit: -1`, because Podman fills a missing one with its
2048 default), and the environment equivalents
`MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY` /
`MAGPIE_CONTAINER_GATEWAY_BUILDKIT_PIDS` (the flag wins). The flags are
refused without `--buildkit`; the variables are then ignored, because
the hook starts gateways in an environment project settings can set.
`MemorySwap` equals `Memory` whenever `Memory` is set. A build that
hits the memory cap is killed partway; large image builds may need
8 GiB or more. Clients cannot change the limits: a create naming a
builder is refused, and so is any action on it but inspect, `exists`,
logs and the `dial-stdio` exec.

One manager, and one lock, serve every socket that reaches the same
daemon: managers are keyed by the backend socket's resolved path, so a
symlinked socket or a docker socket served by podman shares the
builder instead of starting a rival that would remove it.

The builder starts on the first client inspect, `exists` or exec that
names it, and is recreated, never reused, whenever it is not the
running container this gateway process created; a container squatting
the name without the gateway's labels, or a state volume without them,
makes the start fail with a 403 that names the reason. The gateway
waits for `buildctl debug workers` (its own detached exec) before
answering, and removes the container when it exits. It records the
container ID as soon as the create is answered, so a start that is
cancelled is still removed at exit. If the exit cancels a create before
its answer, the gateway looks the builder up by its fixed name, up to
five times over about 2 s while the daemon may still be finishing the
create, and removes it when it carries both of this project's gateway
labels; if it never appears, a warning names it, and the next
`--buildkit` gateway's first start removes it. A start that fails or never
becomes ready removes the container at once, and the next request
starts afresh. A removal the daemon does not confirm (anything but a
2xx or a 404) keeps the ID: the next start and the gateway's exit retry
it, and no new builder starts until it succeeds. Only a confirmed
answer (a 404, or a valid inspect whose `State.Running` is false)
replaces the ready builder; an inspect that times out, fails or is
malformed leaves it alone and refuses that request with the reason.
`--egress
require` refuses the builder, since build steps cannot be given the
proxy; otherwise the builder daemon gets the proxy variables.

A container that is, or claims to be, a managed builder (the ID the
gateway created, a `buildx_buildkit_magpie-*` name, or the managed
label, which a client image can carry) accepts only `inspect`,
`exists`, `logs`, and an exec whose `Cmd` is exactly
`["buildctl", "dial-stdio"]` with every other field at its zero value,
and that exec only into the container ID this gateway process created
and confirmed ready: with no `--buildkit`, under `--egress require`,
or into any other ID (a builder left by an earlier gateway, one whose
start did not finish) it is refused. The same holds for the exec
instance routes (`/exec/<id>/start`, `json`, `resize`, `remove`): when
the exec's container is a builder, they pass only when that container
is the ready one, so an exec created before a restart cannot be started
after it. Exec into the project's other containers is unchanged.
`POST /networks/<id>/connect` and `disconnect` are refused when the
body's container resolves to a builder of any project (by ID, name or
managed label), and when the container is missing or does not carry
the label; otherwise the forwarded body names the container by the
full ID the gateway inspected. A non-empty body on a buffered route
(create, exec, update, rename, connect, disconnect, pull, commit, wait)
is read as JSON whatever its declared type, since podman decodes it
regardless (remote `podman` declares none on a create); the checked body
is forwarded as `application/json`, and one that is not JSON is refused
with a 400. A client may not remove a `buildx_buildkit_magpie-*`
volume (podman's `--force` would remove the builder with it), and
volume prune is refused while the gateway holds or is starting a
builder, from the first step of a start (the state volume exists
before the container does) to its end, and whenever this project's
state volume exists. The prune takes the lock `ensure()` holds for a
whole start and keeps it until the daemon has answered, so a start
cannot create the state volume between the prune's check and the
prune. Clients are
refused a `buildx_buildkit_magpie-*` name on a container, pod or volume
create (query or body, any case), as a pod's `infra_name`, a rename to one, a mount of such a
volume, and any label key under `org.apache.magpie.` other than the
project label on a create or build. `--load` returns the image through
`POST /images/load`. The same snapshot, archive verification and
per-project ledger rules apply as for a plain `docker load` or
`podman load`.

### Streaming and hijacking

Logs, events, stats, pull / build progress and `wait` are streamed
response bodies (chunked or `application/vnd.docker.raw-stream`); the
relay forwards them incrementally. `exec start` and `attach` upgrade
the connection to a raw bidirectional stream after the policy check;
the relay switches to byte pass-through for that connection and holds
the label decision made at upgrade time. Request bodies for `archive
put`, `load` and `build` are streamed to the backend without
buffering the whole tarball, after the path / label checks that need
only the URL.

### Configuration surface

CLI flags with environment-variable equivalents, no config file:
`--project <root>` (default: cwd), `--run-dir` (default
`<root>/.apache-magpie-local/run` when adopted, else
`<git-common-dir>/apache-magpie/run/<worktree-id>`), `--backend podman|docker|auto`
(repeatable; default auto), `--egress inject-if-available|require|off`,
`--egress-port` (default: the egress gateway's), `--extra-bind-root
<path>` (repeatable; for adopters whose tests need a data directory
outside the tree — each one is logged at start so it shows up in a
`setup verify` run), `--idle-timeout`, `--buildkit` (the BuildKit
builder above; off by default), `--buildkit-memory` / `--buildkit-pids`
(its limits; only with `--buildkit`), `--log-level`, `--pid-file`.

Reference settings. The `hooks` half goes in the machine's managed-settings
drop-in `managed-settings.d/50-magpie-container-gateway.json` (macOS
`/Library/Application Support/ClaudeCode/`, Linux `/etc/claude-code/`): it is
per machine, never synced and root-owned. Managed settings apply to every
account, so it runs the root-owned dispatcher `<managed-settings dir>/magpie/container-gateway-dispatch`, which runs
the invoking account's own hook script only when that account alone can write it.
`~/.claude/settings.local.json` is not an option, because Claude Code does
not load it, and a `~` in the command is expanded from `$HOME`, which the
session environment can redirect. The `env` half is
per-project and belongs in the gitignored `.claude/settings.local.json`,
because it needs absolute socket paths:

```jsonc
// .claude/settings.local.json — per machine
{
  "env": {
    "CONTAINER_HOST": "unix:///<project>/.apache-magpie-local/run/podman.sock",
    "DOCKER_HOST":    "unix:///<project>/.apache-magpie-local/run/docker.sock",
    "BUILDX_CONFIG":  "<project>/.apache-magpie-local/run/buildx"
  }
}

// <managed-settings dir>/managed-settings.d/50-magpie-container-gateway.json — per machine
{
  "hooks": {
    "SessionStart": [{ "hooks": [{ "type": "command",
      "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' start" }] }],
    "SessionEnd":   [{ "hooks": [{ "type": "command", "timeout": 10,
      "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' stop" }] }],
    "PreToolUse":   [{ "matcher": "Bash", "hooks": [{ "type": "command", "timeout": 30,
      "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' ensure" }] }]
  }
}
```

This section once recorded both open questions as resolved in favour
of a project-relative `unix://./…` value, on the strength of the URL
*parsing* rather than a connection. That was wrong, and the committed
`env` block it justified could never have worked: the CLIs read the
authority as a host component and dial a path that does not exist.
Neither `CONTAINER_HOST` / `DOCKER_HOST` nor
`sandbox.network.allowUnixSockets` has a usable relative form, so all
socket values are **absolute** per-project paths in the gitignored
`.claude/settings.local.json`, never in the committed baseline, added
by the operator (see *Known gaps*):

```jsonc
// <project>/.claude/settings.local.json
{
  "sandbox": {
    "network": {
      "allowUnixSockets": [
        "/absolute/path/to/<project>/.apache-magpie-local/run/podman.sock",
        "/absolute/path/to/<project>/.apache-magpie-local/run/docker.sock"
      ]
    }
  }
}
```

`container-gateway settings` also proposes the absolute path
`<run-dir>/buildx` as `BUILDX_CONFIG` for project-local client state.
As with the socket variables, `--apply` reports conflicting values
and preserves the operator's choice.

### Binaries inside the sandbox

The CLIs must be executable from inside the sandbox on both Seatbelt
and bubblewrap; the gateway does nothing for a CLI the sandbox cannot
run. `podman` from Homebrew or a distro package lives outside every
denied path. Docker Desktop installs `docker` under `~/.docker/bin/`
and its plugins under `~/.docker/cli-plugins/`, both inside the
`~/.docker` read denial.
The reference `sandbox.filesystem.allowRead` grants exactly those two paths by default (#1404), so `docker`, `docker compose` and `docker buildx` start inside the sandbox out of the box.
The rest of `~/.docker` (auth tokens, saved contexts) stays denied to the sandbox, and `Read(~/.docker/**)` still denies it to the agent's file tools; sandbox-lint asserts both the grant and that no broader `~/.docker` entry appears.
A settings file that predates the default adds the two exact paths itself, as the catalog entry says.
A Homebrew `docker` CLI needs neither, and the two entries are harmless no-ops for it.
On Linux both CLIs are under `/usr/bin`.

## Out of scope

- Hardening against a malicious image: the container runtime remains
  the boundary between a container and the VM or host kernel.
- Network filtering beyond proxy-variable injection; raw sockets and
  DNS from inside a container are not intercepted.
- Running rootless podman natively inside bubblewrap (nested user
  namespaces, fuse-overlayfs); the Linux path is always a remote client
  against a service the gateway proxies.
- Multiple Podman machines, machine lifecycle (`podman machine init` /
  `start`), and Kubernetes / compose orchestration beyond what
  `podman compose` and `docker compose` already do through the API.
- Per-project *daemons*; isolation is by label on a shared daemon.

## Acceptance criteria

See the frontmatter `acceptance:` list. Additionally:

- `uv run --project tools/container-gateway --group dev pytest` passes
  with no backend installed; the integration module is skipped, not
  failed, when no backend socket exists.
- `tools/sandbox-lint` accepts the reference settings with the new
  entries and rejects a project that lists a daemon socket directly in
  `allowUnixSockets`.
- The doctor's probe 3 reports ✓ when the gateway answers `_ping` on
  its sockets, ✗ with the catalog anchor when a backend exists but the
  gateway is not running or its socket is not allowed, and ⊘ when no
  backend is installed.

## Validation

```bash
# Unit + relay tests (no backend needed; integration auto-skips)
(cd tools/container-gateway && uv run --group dev pytest)
# Session hook: trust model, ensure, worktree records
uv run --project tools/agent-isolation --group dev pytest \
    tools/agent-isolation/tests/test_container_gateway_hook.py
# Integration against whichever backend is installed
(cd tools/container-gateway && uv run --group dev pytest -m integration)
# Reference settings still lint clean with the gateway entries
uv run --project tools/sandbox-lint --group dev sandbox-lint
# Doctor fixtures for the new probe-3 shapes
PYTHONPATH=tools/skill-evals/src magpie-python -m skill_evals.runner \
    tools/skill-evals/evals/setup-isolated-setup-doctor/
```

- Unit tests: one table-driven test module per policy family
  (`test_policy_create.py`, `test_policy_labels.py`,
  `test_policy_build.py`, `test_policy_images.py`) over request dicts,
  covering compat and libpod shapes for every row in the tables above,
  plus the bodies a real `docker run`, `podman run`, `podman pod
  create`, `podman exec` and `podman build` actually send.
- Relay tests against an in-process fake backend on a unix socket:
  plain JSON round trip, chunked streaming, raw-stream upgrade for exec
  and attach, streamed request bodies, backend-down → 502, unknown path
  → 403.
- Integration (`-m integration`, auto-skipped): against whichever real
  backend is present, `podman run --rm` of a small image with a
  project bind mount succeeds; a bind mount of `$HOME` is refused; a
  container created in a second project directory is invisible from
  the first.
- Skill evals: `setup-isolated-setup-doctor/interpret-probes` gains
  fixtures for the three new probe-3 shapes.

## Known gaps

- **Residual risk — a forged worktree layout.** In a linked worktree
  of a project that has not adopted Magpie, the run directory's anchor
  (the git common directory) is located from the worktree's `.git`
  file. The gateway verifies ownership and mode, `HEAD` and `objects/`,
  and a back-link to the checkout: the `worktrees/<name>/gitdir` file for
  a linked worktree, or, when the `.git` file names the common directory
  itself (the submodule layout), a `core.worktree` in `<common>/config`
  that resolves to the checkout (#1537).
  A `.git` file naming another repository's git directory outright is
  refused and points at `--run-dir`.
  The ownership check does not tell the agent from the operator (both
  run as the same user); the back-link is what ties the anchor to the
  checkout. But an agent able to
  write files can forge a complete layout inside directories it can
  already write, so the check cannot distinguish it from a real
  worktree. The consequences are bounded: sockets only land where the
  agent could already create files, are reachable only if that exact
  path is allowlisted in settings the agent cannot edit, and container
  binds remain limited to the worktree's bind roots. Mitigation: pass
  `--run-dir` explicitly, or adopt (per-worktree in-tree run dir).
  <!-- gap-closes-when: none (narrative) -->
- A create, exec or build field the gateway has not learned is refused,
  so a daemon feature that arrives after this table is unavailable
  through the gateway until the allow-list learns it. The refusal names
  the field, which is the signal to add it.
  <!-- gap-closes-when: none (narrative) -->
- The egress alias for Linux depends on the backend's bridge
  configuration and on the egress gateway listening on a non-loopback
  address; it binds loopback by default, so Linux adopters start it
  with `--host <bridge address>`.
  <!-- gap-closes-when: none (narrative) -->
- Docker Desktop's file-sharing settings, not the gateway, decide
  which host paths the VM can see; a project root outside the shared
  set fails at mount time with Docker's own error.
  <!-- gap-closes-when: none (narrative) -->
- An SSH agent can be forwarded into a build: `buildx build --ssh`
  sends the client's `SSH_AUTH_SOCK` over the `dial-stdio` session, a
  BuildKit gRPC stream the gateway does not inspect. `agent-guard`
  mitigates this for visible Docker CLI commands whose selected host
  matches a gateway socket. It cannot see scripts, `buildctl`,
  `podman build` or `nerdctl`, or resolve saved contexts or builders.
  The builder remains off by default and operator-only.
  <!-- gap-closes-when: none (narrative) -->
- A BuildKit build step is held to the egress proxy only through the
  `--build-arg` values the client passes, and can use what the client
  forwards into the build session (`--ssh`). agent-guard's client
  checks (`--ssh`, `--allow`, an active SSH socket, config-driven
  builds) cannot enforce policy inside that stream. The builder has
  no internal network yet.
  <!-- gap-closes-when: none (narrative) -->
- `podman compose` shells out to an external compose provider whose
  own socket handling (e.g. `docker-compose` reading `DOCKER_HOST`) is
  outside the gateway's control; the labels the gateway injects
  coexist with compose's own.
  <!-- gap-closes-when: none (narrative) -->
