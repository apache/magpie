<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [container-gateway](#container-gateway)
  - [Prerequisites](#prerequisites)
  - [Run it](#run-it)
  - [Point the CLIs at it](#point-the-clis-at-it)
  - [What the policy refuses](#what-the-policy-refuses)
  - [BuildKit builder](#buildkit-builder)
  - [Egress modes](#egress-modes)
  - [Socket paths](#socket-paths)
  - [Test](#test)
  - [Caveat — containers only, not a container security boundary](#caveat--containers-only-not-a-container-security-boundary)
  - [Limits and residual risks](#limits-and-residual-risks)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# container-gateway

**Capability:** substrate:sandbox

**Harness:** agnostic

A per-project **policy proxy in front of the container daemon socket**.
Sandboxed shell commands talk to it through `CONTAINER_HOST` / `DOCKER_HOST`; it forwards the Docker-compatible API to podman or docker after labelling every resource with the project, filtering every call to that label, and refusing any request that would turn a container into host access.
Companion to [`tools/egress-gateway`](../egress-gateway/): that one bounds which hosts tools may reach, this one bounds what containers may touch.
The contract (what / why) is in [`tool.md`](tool.md); this file is the how-to.

## Prerequisites

- **Runtime:** Python 3.14 via `uv`, stdlib only; run with `magpie-python -m container_gateway` from `src/`, or `uv run --directory tools/container-gateway container-gateway`.
- **CLIs:** `podman` and/or `docker` on the host (each optional); on macOS a running Podman machine or Docker Desktop.
- **Credentials / auth:** None. The gateway never reads the machine ssh identity or `~/.config/containers/auth.json`, and takes only the `currentContext` name from `~/.docker/config.json` (never `auths`, `credsStore` or `credHelpers`); pulls are anonymous.
- **Network:** None of its own. Connects only to the local daemon unix socket and, once at start, probes the egress gateway on loopback.
- **Optional:** the `dev` dependency group (pytest, ruff, ty); a running egress gateway for the proxy-injection mode.

## Run it

One gateway process per project, keyed by the project root.
It must run **outside** the sandbox.
It connects to the real daemon socket, which the sandbox denies by design.

```bash
uv run --project tools/container-gateway container-gateway serve --project .
```

It listens on two unix sockets in its run directory: `podman.sock` (libpod + compat API, for the podman CLI) and `docker.sock` (compat API, for the docker CLI).
The run directory is the `run/` subdirectory of the personal config layer:
`<project>/.apache-magpie-local/run/` when the project has adopted Magpie (it has a committed `.apache-magpie.lock`),
and `<git-common-dir>/apache-magpie/run/<worktree-id>/` when it has not — inside the repository's git directory, never the working tree.
The git common directory is `<project>/.git` in a main checkout and the main checkout's `.git` in a linked worktree.
`<worktree-id>` is `main` for the main working tree and, for a linked worktree, the name of its private git directory (the `<name>` in `.git/worktrees/<name>`), which must match `[A-Za-z0-9._-]+` — the gateway refuses to serve otherwise.
Each worktree therefore runs its own gateway with its own sockets.
`serve` refuses, before creating anything, a socket path longer than the 103 bytes a macOS unix socket allows; pass a shorter `--run-dir` then.
Outside a git repository, a project that has not adopted Magpie has no default: pass `--run-dir`.
Neither the run directory nor the personal layer is ever accepted as a bind-mount source.
In a linked worktree of an adopted project both its own `.apache-magpie-local/` and the main checkout's (which it falls back to for configuration) are excluded; the run directory stays the worktree's own.
Configuration is CLI flags with environment-variable equivalents and no config file: `--project`, `--run-dir`, `--backend podman|docker|auto` (repeatable), `--egress inject-if-available|require|off`, `--egress-port`, `--extra-bind-root` (repeatable), `--idle-timeout`, `--buildkit` (the [BuildKit builder](#buildkit-builder)), `--buildkit-memory SIZE` and `--buildkit-pids N` (its limits, only with `--buildkit`; environment `MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY` / `MAGPIE_CONTAINER_GATEWAY_BUILDKIT_PIDS`), `--log-level`, `--pid-file`.
A second start for the same project is a no-op when the pid file names a live process.
It exits on `SessionEnd`, on `SIGTERM`, or after an idle timeout (default 4h) as a backstop for sessions that end without the hook firing.
The session hook's `ensure` action, wired as a Claude Code `PreToolUse` hook on `Bash`, starts it again before a `docker` / `podman` command when it has exited mid-session, so none of these leave a session without a gateway.

## Point the CLIs at it

```bash
# adopted project
export CONTAINER_HOST=unix://$PWD/.apache-magpie-local/run/podman.sock
export DOCKER_HOST=unix://$PWD/.apache-magpie-local/run/docker.sock
# project that has not adopted Magpie
common=$(cd "$(git rev-parse --git-common-dir)" && pwd -P)
gitdir=$(cd "$(git rev-parse --git-dir)" && pwd -P)
if [ "$gitdir" = "$common" ]; then id=main; else id=${gitdir##*/}; fi
export CONTAINER_HOST=unix://$common/apache-magpie/run/$id/podman.sock
export DOCKER_HOST=unix://$common/apache-magpie/run/$id/docker.sock
```

The path must be absolute.
A `unix://` URL's authority is parsed as a host component, so a project-relative spelling never reaches the socket: `unix://./x` dials `/.//x`, `unix://x` dials `/x/`, and `unix:x` dials `//`.

The podman CLI needs the libpod API and therefore only ever talks to a podman backend.
The docker CLI talks to a docker backend when one exists, otherwise to podman's compat API.
Persist these per-machine in `.claude/settings.local.json`'s `env` block, and allow the two sockets in `sandbox.network.allowUnixSockets`, never the real daemon socket.

`container-gateway settings` prints that block for a project, computed from the same run directory `serve` binds, so the paths always match.
It also proposes `BUILDX_CONFIG` under `<run-dir>/buildx` so each project keeps separate buildx state.
It takes no `--run-dir`: the block ends up in `allowUnixSockets`, so the run directory is always the gateway's default, resolved as `serve` resolves it and checked as `serve` and `status` check it (a symlinked, foreign-owned or group/world-writable component, or a project with no default, exits `2`).

```bash
uv run --project tools/container-gateway container-gateway settings --project .
uv run --project tools/container-gateway container-gateway settings --project . --apply .claude/settings.local.json
```

Without `--apply` it only prints `{"proposal": {...}}`.
`--apply` merges the block into the named file: it adds the three `env` keys and two socket entries and keeps everything else; it takes an exclusive `flock`, re-parses the file under it, and refuses to replace it when what is at the path moved before the write (a different inode, as an editor saving by rename leaves, or a changed mtime or size); it writes and fsyncs a sibling temp file and `os.replace`s it, keeping the file's mode; and it refuses a symlinked target, a symlinked directory above it (it creates only that last directory, and works relative to a descriptor of it), or a file that is not a JSON object.
A file that already carries the block is not rewritten (`status: unchanged`).
An `env` key that already holds a different value is never overwritten: it is reported under `conflicts` and the command exits `3`; an unmergeable file exits `2` with nothing written.
It never writes the Linux `allowAllUnixSockets` widening, which is the operator's decision.
`/magpie-setup:setup config` Step 3h runs it from the operator's own install under `~/.claude/scripts/container-gateway/src`, with the interpreter the hook vets and `-I -S` (never from a framework checkout, which the agent can edit), applying only on the operator's yes.

## What the policy refuses

The policy is a pure function over the parsed request (method, normalised path, query, JSON body), applied identically to the compat and libpod path families.
Every container and pod is labelled with the project slug, and every list / act call is filtered to that label.
A list response (containers, pods, volumes, networks, and the containers and volumes of `system df`) is filtered to the label again by the gateway itself, since the daemons ignore the label filter on `system df`; a list response it cannot parse is a `502`.
A `system df` answer holds only the fields the gateway knows, and its container and volume usage objects carry this project's items and their count, without the daemon's host-wide size totals.
A resource a request names in its body is label-checked like one named in the path: the pod a libpod create joins (`pod`), the containers it depends on (`dependencyContainers`), a pod's `serviceContainerID`, and the container a network connect or disconnect names; each is forwarded by its full ID, and none of those containers may be a managed builder.

**The create body, the exec body, the update body, the volume and network create bodies, and the build, pull, import and load queries are allow-lists.**
A create body may carry only the fields the gateway has learned — the ones it reasons about, plus the inert ones a real `docker run` / `podman run` sends — and any other key, at the top level or under `HostConfig`, comes back as `unknown-field`.
The fields that turn a container into host access on their own (`rootfs`, `overlay_volumes`, `env_host`, `log_configuration`, `secret_env` / `secrets`, `cni_networks`, compat `Links` / `Cgroup` / `ContainerIDFile` / `VolumeDriver`) are refused with a reason of their own, and only when they carry a value: both CLIs send the zero value of every field on every create.

**Every rule reads keys in one canonical form.**
Both daemons decode JSON keys case-insensitively, the last of two colliding keys winning, and podman matches query parameter names case-insensitively too.
A request whose body the policy reads (creates, exec, update, rename, network connect and disconnect, pull, commit, wait) has that body read as JSON whatever its `Content-Type`, since podman decodes it whatever its type and remote `podman` sends its create body with none; the checked body is forwarded as `application/json`, and a non-empty body that is not JSON is refused.
So before any rule runs, a JSON body or JSON-valued query parameter that repeats a key exactly is refused, and so is an object that spells one key two ways, or spells a field the gateway reads other than canonically.
The levels the gateway models completely (the create top level and `HostConfig`, `LogConfig`, `NetworkingConfig` and its endpoint settings, a network connect's `EndpointConfig`, the volume and network create bodies with a network's IPAM and subnet entries, a build's `nsoptions`, `idmappingoptions` and `additionalbuildcontexts` entries, the exec and update bodies) also refuse keys they do not have; the rest (mount and port-binding entries, label and network maps) are checked for spelling only and passed through.
A query parameter spelled two ways is refused, and `container`, `filters`, `labels`, `buildargs`, `httpproxy` and `nsoptions` must arrive spelled exactly so, once.
What is forwarded is the parsed request re-serialised, never the client's original bytes.
Only an image build, an image load and a copy into a container (`PUT .../archive`) take a streamed body.
It is forwarded as `application/x-tar` whatever its declared type, and form data there is refused, since a daemon would read request parameters from it.
A body on any other route, `start` and the prunes among them, is read and dropped: the daemon gets the request without it.
A body that streams through chunked is re-framed by the gateway: chunk extensions are dropped, and a control character in a chunk-size or trailer line is refused.

The create-time rules below apply to containers and pods (the same fields under `HostConfig` in compat and at top level in libpod):

| Field | Rule |
|---|---|
| `Privileged` | deny |
| `CapAdd` | deny any; `CapDrop` allowed |
| `Capabilities` | deny any non-null value |
| HostConfig members at the top level of a compat body | deny any value but `null`, `false`, `0` or `""`; older dockerd releases read them there |
| `Devices`, `DeviceRequests`, `DeviceCgroupRules`, libpod `resource_limits.devices` | deny |
| `PidMode`, `IpcMode`, `UTSMode`, `UsernsMode`, `CgroupnsMode` | deny `host` and `container:<id>` unless `<id>` carries the label |
| `NetworkMode` | deny `host`; `container:<id>` only with the label; named networks must carry the label |
| `EndpointsConfig` values, a network connect's `EndpointConfig` | only moby's `EndpointSettings` members; `NetworkID` must be empty, since the network is named by the map key or the path |
| `SecurityOpt` | deny `seccomp=unconfined`, `apparmor=unconfined`, `label=disable`, `label=type:spc_t` (and `unconfined_t`), `no-new-privileges=false`, `systempaths=unconfined` |
| `Sysctls`, `CgroupParent`, `Runtime`, `Isolation` | deny |
| `Annotations` | only `org.opencontainers.image.*`; every other key is refused, since podman, the OCI runtime and its hooks take settings from annotations |
| libpod `base_hosts_file` | only empty, `image` or `none` |
| libpod `healthLogDestination` | only empty or `local`, podman's default |
| `RestartPolicy`, libpod `restart_policy`, libpod `health_check_on_failure_action` set to restart, libpod `startupHealthConfig` with `Retries` above 0 | deny beside a host-path bind; allowed with named volumes (below) |
| `MaskedPaths`, `ReadonlyPaths` | deny when set to an empty list |
| `Binds`, `Mounts[type=bind]`, libpod `mounts` | source must be an absolute path without a `..` component, which the daemon resolves differently, and must resolve (symlinks followed, on the host) under the project root or a `--extra-bind-root`; anything else denied. A **writable** bind is also denied when its source is, contains or sits under a write-protected path (below); the same bind read-only is allowed |
| compat `Mounts` string fields (`Source`, `Target`, `Propagation`, ...) | deny a comma or a control character |
| `Tmpfs`, `Mounts[type=tmpfs]`, libpod `mounts` of type `tmpfs` | allowed; deny a `bind` or `rbind` option, a source other than `tmpfs`, and a `:` in a `Tmpfs` path |
| libpod `mounts[].type` | must be lowercase, as Podman compares it exactly |
| compat `Volumes` | each key must be an absolute container path without `:` |
| `Mounts[type=volume]`, named volumes in `Binds`, `VolumesFrom` | the volume / container must carry the label; a volume driver configuration (compat `VolumeOptions.DriverConfig`, libpod `volume-opt=`) is refused whatever the driver, since `local` with `type=none,device=/,o=bind` is a host-root bind |
| `PortBindings` / `publish` | allowed; an empty `HostIp` is rewritten to `127.0.0.1` |
| `LogConfig` | deny any driver but `json-file`, `local`, `none` or unset; options (`--log-opt`, compose `logging.options`) only on `json-file` / `local`, and only rotation-shaped keys — `path` is refused |
| `Env` | proxy variables injected per the egress rule below; a client-supplied value for the same names is replaced |

**Binds are checked again when they are mounted.**
A start, restart, `init` or attach, and a copy into or out of a container, applies the bind rules once more to the sources in the container's inspect payload, as they resolve at that moment.
So a container whose bind source has since become a symlink out of the allowed roots, or onto a write-protected path, is not started; it can still be stopped, inspected and removed.
Starting a pod checks each of its containers, and starting a Podman container also checks the ones it depends on.

**No automatic restart beside a host-path bind.**
A container the daemon restarts by itself mounts its binds again without a call the gateway could check.
So three settings are refused for a container that binds a host path: a restart policy other than `no`, Podman's health check action that restarts the container,
and a startup health check with retries (`--health-startup-retries`), since Podman restarts the container once they are used up.
The same holds for an update that adds a restart policy, in the body or in libpod's `restartPolicy` query parameter.
A container that joins a pod is checked with the restart policy and the mounts it takes over from the pod.
Containers that use only named volumes keep their restart policy.
For a compose service that binds project files, remove its `restart:` line.

**Copying files into a container** (`docker cp`, `podman cp`) is refused when it has a write-protected path or a checkout root mounted, read-only included: which side of the mount an archive is unpacked on is the daemon's choice, so the gateway does not rely on the read-only flag for it.
Stream the files through an exec instead (`tar -c . | docker exec -i <container> tar -x -C /dest`); copying out is allowed.

**Write-protected paths.**
The agent harness refuses sandboxed writes to the files that configure or run code outside the sandbox, but a container is started by the daemon, which the sandbox does not confine.
So a bind that is writable is refused when its source is, contains, or sits under any of the paths below —
except a writable bind of a **checkout root** (the project root, an extra bind root, or any directory holding a `.git`, which covers every worktree), which is split instead:
the root is mounted read-only, every child that covers none of these paths gets a writable bind of its own, a child that still covers one is split the same way one level down, and a child that is one of them (or a symlink) stays read-only under its read-only parent.
Because the root stays read-only, a container cannot create a protected path that is missing today either.
Only binds whose options the split reproduces on every sub-mount are split (`rw`, `z`, `Z`, `cached`, `delegated`, `consistent`; libpod `rbind` / `bind`); a split deeper than 6 levels or larger than 512 mounts is refused, and a split that can no longer be computed when the request is rewritten becomes a read-only bind.
The protected paths are:

- `.claude/settings.json`, `.claude/settings.local.json`, `.claude/hooks`, `.claude/skills`, `.claude/commands`, `.claude/agents` and `.mcp.json` under the project root, under every `--extra-bind-root`, and under the main checkout of a linked worktree, and inside each worktree under any of those roots' `.claude/worktrees/`;
- the other harnesses' workspace config in the same places, where each keeps its hooks, MCP servers, plugins, rules or skills ([`docs/adapters/`](../../docs/adapters/)): `.agents/`, `.agent/`, `.codex/`, `.github/hooks/`, `.github/copilot/`, `.github/skills/`, `.github/agents/`, `.github/extensions/`, `.github/lsp.json`, `.github/mcp.json`, `.github/plugin/`, `.gemini/`, `.grok/`, `.junie/`, `.kiro/`, `.opencode/`, `opencode.json`, `opencode.jsonc`, `.pi/`, `.cursor/`, `.aider.conf.yml`, and `.env` (Aider loads it from the git root, and its `AIDER_LINT_CMD` / `AIDER_TEST_CMD` run commands);
- any `.claude/worktrees/` directory and what holds it, at any depth, even before any worktree is in it, since one created while the container runs would get its `.claude/` and `.git` from the container; a path in a worktree directory that does not exist yet, which `-v` would create; and, for an existing worktree at any depth, its own in-tree entries above (a bind inside a worktree that covers none of them is allowed);
- `.git` under each of those roots — the directory in a main checkout, the `gitdir:` file in a linked worktree or submodule;
- the common git directory's `hooks` and `config`, and a linked worktree's own git directory (`.git/worktrees/<name>`), located by following the `.git` file, which matters when an extra bind root reaches them;
- the run directory and the personal config layer.

A path counts whether or not it exists yet, since a writable parent could create it.
Sources are compared after resolving symlinks, case-insensitively, and by file identity, so neither a symlink nor a `.Claude` spelling on a case-insensitive file system gets around the check.
The set is taken when the gateway starts and recomputed on every request, so rewriting a worktree's `.git` file mid-session does not move the real git directory out of view.
A bind is read-only when it says so exactly: `ro` in a `Binds` entry's options, `ReadOnly: true` on a compat mount, `ro` in a libpod mount's options, in each case with no `rw` / `ro=false` / `readonly=false` beside it; anything else is writable.
A libpod mount's options go to the runtime as written, and runc reads `ro=true` or `readonly` as filesystem data rather than as the read-only flag, so those spellings count as writable.
So does `U` beside `ro`: podman changes the source's ownership on the host before mounting, read-only or not.
Overlay mounts (`O`, `upperdir=`, `workdir=`) are refused on every bind and volume: their writes land in a host directory the bind rules never see.
In practice: `-v "$PWD":/src` is split (the container can write `src/`, `build/` and everything else that exists, but not `/src/.claude/settings.json`, not `/src/.git`, and it cannot create `/src/.mcp.json`), while `-v "$PWD":/src:ro` and `-v "$PWD/build":/out` pass through unchanged and `-v "$PWD/.claude":/c` is refused.
The split does not mask protected paths with overlay mounts, which would have to cover paths that do not exist yet and could be undone by renaming an unmasked parent such as `.claude/` or `.git/`. It keeps the checkout root itself read-only instead, so nothing can be created, renamed or removed directly under it, and only children that cover no protected path become writable. A mount the request itself names below the split's target wins over the generated ones, and a child whose name holds a `:` is mounted through a structured `Mounts` entry (or, with relabelling options a structured mount cannot carry, left read-only). A child whose name holds a comma is left read-only wherever it would need a structured compat mount.

`POST /build` gets the same treatment: `volume`, `remote`, `securityopt`, `cgroupparent`, `ulimits`, `devices`, `secrets`, `ssh`, `session`, podman's `addcaps` / `labelopts` / `extrahosts`, a `networkmode` outside the keyword set above, an `nsoptions` entry joining a host namespace other than `user`, and an `output` / `outputs` that names a filesystem destination — a path-shaped bare value, a `local` / `tar` / `oci` exporter, any `dest=` attribute, anything but `type=image` / `type=registry` in the JSON or comma form — are all refused, as is any parameter the gateway has not learned.
The image names (`t`, `tag`, `manifest`, `from`, a bare `output`, an image build context) must be plain `[host[:port]/]path[:tag][@digest]` ones: Podman reads a transport prefix such as `oci-archive:` or `dir:` as a place to store or load the image, so such a value is refused.
A `dockerfile` must name relative paths inside the build context: an absolute path or a `..` component is refused.
An `isolation` other than the default OCI one is refused, as the create path refuses `Isolation`: buildah's `chroot` isolation runs `RUN` without a network namespace of its own.
An `additionalbuildcontexts` entry passes only when it names an image: one fetched from a URL is refused like `remote`, since the daemon downloads it outside the egress proxy, and a local one names a path on the daemon's host (remote podman uploads a local context inside the build tarball instead).
A build that names no network namespace gets a private one added to its `nsoptions` (`{"Name":"network","Host":false}`, what `podman build --network private` sends): podman gives a build without `nsoptions` the host's network, and remote podman's own `nsoptions` names only the user namespace.
A build also gets the egress proxy merged into its `buildargs`, so `RUN` obeys the same allow-list a container does.
With `--egress require` a build is refused, like the BuildKit builder: the daemon itself fetches what a Dockerfile names (`ADD <url>`), and the gateway does not read the Dockerfile.
A volume create gets the project label and is refused when it names a driver other than `local` or carries any driver options (compat `DriverOpts`, libpod `options`), for the same reason as the mount rule above: a labelled volume can then be mounted by name.
A network create is refused unless it makes a plain bridge: any driver but `bridge` (`macvlan` and `ipvlan` attach to a host interface), a libpod `network_interface`, a driver option other than the MTU, `isolate`, `metric` and inter-container settings, an IPAM driver other than the built-in one, and a swarm or config-only network.
An image pull, import or load query is allow-listed to the parameters the CLIs send; a compat import from a URL (`fromSrc=<url>`), which the daemon fetches outside the egress proxy, is refused.

**Every gateway tracks image loads**, including `docker load`, `podman load` and BuildKit `--load`, even when the gateway starts without `--buildkit`.
The gateway snapshots existing image IDs before forwarding the load and verifies both tags and IDs against digests computed from the uploaded archive: an image's config digest, or, for Docker's containerd image store, the digest of the manifest or index that leads to it.
Before completing a successful response, it records new IDs without a foreign project label in a per-project ledger under the operator's `~/.claude/magpie-gateway/loaded-images/`.
If verification fails, the project gains no permission. If a ledger write fails, the gateway logs a warning and returns the backend response intact.

The project can retag and remove its recorded images. A foreign project label always takes precedence.
With no extra client filters, image prune merges dangling ledger images it removes with the backend's label-filtered results.
Docker deletes authorised by the ledger force `noprune=1` to preserve parent images.
An exec body is allow-listed to the exec fields, with `Privileged: true` refused; an update body to resource limits and the restart policy, which is refused for a container with a host-path bind.

A denial comes back as `403` with a one-line reason both CLIs print verbatim.
An inspect of a container, pod, volume or network whose name is not one of the project's resources is the exception: it answers `404`, whether the name is missing or another project's, because clients probe for a name with an inspect and carry on only after a `404`.
When the daemon gives no usable answer to the label check, the inspect is refused with `403` like every other call.
The gateway-owned BuildKit builder has rules of its own ([BuildKit builder](#buildkit-builder)).
`auth` (registry login), image push, swarm, services, tasks, nodes, plugins, secrets, configs, distribution, session and `system/dial-stdio` are denied outright, along with any path not in the allowed families.
So is `POST /libpod/pods/prune`: Podman takes no filters on it, so it cannot be limited to the project; remove pods by name.
So are `checkpoint`, `restore`, `generate` and `play` (the first two write a host path daemon-side, the last two hand the daemon a Kubernetes manifest), and `export` / `import` as query parameters on any route.

## BuildKit builder

BuildKit's own API (`POST /grpc`, `/session`) is a gRPC stream the gateway cannot inspect, so it stays refused.
With `serve --buildkit` the gateway instead runs one BuildKit builder for the project itself, and buildx reaches it with its `docker-container` driver, which talks to the builder through `docker exec <builder> buildctl dial-stdio`.
The builder is off unless the operator passes `--buildkit`.
The session hook never passes it: its `MAGPIE_CONTAINER_GATEWAY_ARGS` allow-list leaves out every flag that widens the policy, and the repository can set that variable.
Start the gateway with `--buildkit` from your own terminal before the session instead; the hook's `start` is then a no-op, since a gateway already runs for the project.

**Known limit: an SSH agent can be forwarded into a build.**
`docker buildx build --ssh default` hands the client's `SSH_AUTH_SOCK` to the builder over the `dial-stdio` session, and a `RUN --mount=type=ssh` step can then use every key the agent holds.
The gateway cannot see or refuse this: the session is a BuildKit gRPC stream it does not inspect.
The [agent-guard](../agent-guard/README.md#guards) rule mitigates this on the client when it recognises a gateway socket. It checks visible Docker build commands for `--ssh`, `--allow` and an active SSH agent, and restricts Bake and Compose builds.
It cannot see commands inside scripts such as `bash ./b.sh`, inspect saved builders or contexts, or check `buildctl`, `podman build` or `nerdctl`. Keep `SSH_AUTH_SOCK` out of the build environment.
This is one reason the builder is off by default and only the operator can turn it on.

The gateway, not the client, decides how the builder runs, from values fixed in [`builder.py`](src/container_gateway/builder.py):

- the image is `moby/buildkit` rootless, pinned by digest, running as a non-root user in a user namespace, never `--privileged` and with no added capability;
- `buildkitd` reads a configuration that the container's fixed entrypoint writes inside the container: it grants no insecure entitlement (`network.host`, `security.insecure`), and by default it accepts only the official Dockerfile frontend in a `# syntax=` line, which stops a Dockerfile from choosing its own frontend but is not a boundary (below);
- there is no host bind mount and no published port, and build state lives in a named volume, `buildx_buildkit_magpie-<id>_state`, carrying the project label;
- the container is capped by default at 4 GiB of memory with no swap on top (`Memory` = `MemorySwap`) and 4096 processes, with no CPU limit (the operator can change them, below);
- the container carries the seccomp, AppArmor and system-path relaxations BuildKit documents for rootless `buildkitd` (two `SecurityOpt` values and empty `MaskedPaths` / `ReadonlyPaths`), which clients stay refused on every container they create.

**The builder's relaxed profiles, and what they cost.**
The builder runs with `seccomp=unconfined`, `apparmor=unconfined` and `systempaths=unconfined`, the set BuildKit's [`docs/rootless.md`](https://github.com/moby/buildkit/blob/master/docs/rootless.md) gives for rootless `buildkitd` without `--privileged`.
`seccomp=unconfined` lets rootlesskit and runc call `unshare` and `mount`; `apparmor=unconfined` lets them mount filesystems, and matters only on hosts that use AppArmor; `systempaths=unconfined` lets each `RUN` step have its own `/proc`.
The Engine API has no `SecurityOpt` for system paths (the daemon refuses `systempaths=unconfined`; the docker CLI rewrites it before calling the API), so the gateway sends what the CLI would: `SecurityOpt` `seccomp=unconfined` and `apparmor=unconfined`, plus `MaskedPaths: []` and `ReadonlyPaths: []`.
Podman's compat API ignores those two lists but accepts `systempaths=unconfined` in `SecurityOpt`, so with a Podman backend the gateway adds that option too. A Podman machine also enforces SELinux, whose container policy refuses the nested `/proc` mount each `RUN` step makes even with those options, so with a Podman backend the builder also gets `label=disable`: SELinux does not confine it, as it would not confine a `--privileged` builder.
What the builder keeps: it is never privileged, it has no added capability, no host bind, device or port, `buildkitd` runs as uid 1000 inside a user namespace, and no entitlement is granted.
Each `RUN` step still gets BuildKit's default seccomp profile: `buildkitd`'s executor (`executor/oci/spec_linux.go`) applies it unless the `security.insecure` entitlement is granted, and the configuration grants none.
The cost: if `buildkitd` itself is compromised, it can make those syscalls against the backend VM's or host's kernel, which the gateway's other containers cannot.
That is why the builder is off by default and only the operator can turn it on.
For comparison, buildx's own `docker-container` driver runs its builder `--privileged`.
The rejected alternative is `--oci-worker-no-process-sandbox`: it lets `RUN` steps kill or ptrace `buildkitd`, and it still needs seccomp and AppArmor relaxed.

**The frontend setting is a default, not a boundary.**
`allowedRepositories` refuses a `# syntax=` line that names any frontend but the official Dockerfile one, so a Dockerfile cannot pick its own frontend.
A client can still run another one: BuildKit checks the frontend name against the list before it resolves named contexts, so `--build-context docker/dockerfile=docker-image://other/frontend` swaps a different image in under the allowed name, and BuildKit has no setting that closes this.
That gives the client nothing it lacked: a frontend runs as a container under `buildkitd`'s executor with the same isolation as a `RUN` step (uid 1000 in the user namespace, BuildKit's default seccomp profile, no entitlement), and it talks to the same build API the client already holds.
The setting stays because it still keeps a Dockerfile from choosing a frontend on its own.

**The builder's limits.**
Only the operator sets them, with `serve --buildkit --buildkit-memory SIZE --buildkit-pids N` or the environment variables `MAGPIE_CONTAINER_GATEWAY_BUILDKIT_MEMORY` and `MAGPIE_CONTAINER_GATEWAY_BUILDKIT_PIDS` (a flag wins over its variable); a client cannot change them.
`SIZE` is a byte count or a number with a `k`, `m` or `g` suffix in binary units, case-insensitive (`8g`), at least `512m` and at most the host's physical memory; `N` is at least 256.
`0` or `unlimited` lifts that limit: no `Memory` / `MemorySwap` is sent (both daemons read that as no limit, and Podman has no default), and `PidsLimit` is sent as `-1`, since Podman would otherwise apply its own default of 2048.
The defaults are 4 GiB and 4096 processes; `MemorySwap` always equals `Memory`, so the builder never swaps past its cap.
Both flags are refused without `--buildkit`; without it the variables are ignored, since the session hook starts gateways in an environment a repository's settings can set.
A build that reaches the memory cap is killed partway through, and buildx reports the step that failed; raise the cap and run it again.
Large image builds, e.g., the Airflow production image, may need 8 GiB or more: `--buildkit-memory 8g`.
The limit applies to the builder container, so under a Podman machine or Docker Desktop it can be no larger than the memory the VM was given.

The builder starts on demand, the first time a client inspects or execs into it by name, which is the first thing buildx does.
It is recreated rather than reused each time it starts, so its configuration is always the gateway's, and it is removed when the gateway exits.
There is one builder per daemon: sockets that reach the same daemon (a symlink, or a docker socket served by podman) share it.
If the gateway exits while the daemon is still creating the builder, it looks the builder up by name for about 2 s and removes it; if it never shows up, the log names it, and the next `--buildkit` gateway removes it on its first start.
When the daemon refuses a step of the start (pull, volume, create, start), the client's error and the gateway's log carry the daemon's own message, cut to about 300 characters.
A start that does not finish, because it was cancelled or the builder never became ready, removes the container it created, and the next request starts afresh.
A removal the daemon does not confirm keeps the container's ID, and the next start and the gateway's exit retry it; until it succeeds no new builder is started.
Only a confirmed answer replaces a running builder: a `404`, or an inspect saying it is not running.
An inspect that times out, fails or comes back malformed leaves the builder alone and refuses that one request with the reason.
The state volume stays as build cache, and goes with the project's other labelled volumes.

A client may act on the builder only by `inspect`, `logs`, and an exec of exactly `buildctl dial-stdio` with no user, environment, working directory, TTY or privilege.
Every other exec and every other action (start, stop, remove, rename, update, attach, archive, export, commit) is refused; exec into the project's other containers is unchanged.
The `dial-stdio` exec reaches only the container the running gateway created and saw become ready, by name or by ID, and so does starting, inspecting or resizing an exec in a builder.
A builder left behind by an earlier gateway, one this gateway did not start, a gateway running without `--buildkit`, and `--egress require` all refuse both, so an exec created before a restart cannot be started after it.
Connecting a builder, any project's, to a network or disconnecting it from one is refused too; any other container a connect or disconnect names must carry the project label and is forwarded by the full ID the gateway inspected, so the daemon acts on the container that was checked.
The gateway trusts only the container it created itself.
So that nothing a client creates can pass for it, clients are refused a builder name (`buildx_buildkit_magpie-*`, for any project) for a container, pod, pod infra container (libpod's `infra_name`) or volume, a rename to one, a mount of a builder's state volume, and any label under `org.apache.magpie.` other than the project label.
A builder's state volume cannot be removed by a client, with or without `--force` (podman's forced remove would take the builder with it), and volume prune is refused while the gateway holds or is starting a builder and whenever the project's state volume exists; remove volumes by name instead.
A prune takes the same lock a builder start holds and keeps it until the daemon has answered, so a start cannot create the state volume between the prune's check and the prune.
Another project's builder carries another project's label and is out of reach like any other foreign resource.

Point buildx at the builder from the sandbox, keeping buildx's own state in the gateway's run directory rather than `~/.docker`, which the sandbox denies.
The node name is `magpie-` followed by the first 12 hex digits of the SHA-256 of the project slug (the resolved project root with `/` replaced by `-`); the gateway logs the container name when it starts the builder.

```bash
# <run-dir> as in "Run it" above
export BUILDX_CONFIG=<run-dir>/buildx
node=magpie-$(pwd -P | tr / - | tr -d '\n' | shasum -a 256 | cut -c1-12)
docker buildx create --name magpie --driver docker-container --node "$node" --use
docker buildx build --load -t myimage:dev .
```

`buildx create` only writes to `BUILDX_CONFIG`; it never asks the daemon to create anything.
`--load` returns the image through `POST /images/load` and uses the same per-project ledger as a plain `docker load`.
`docker buildx rm` and `docker buildx stop` are refused, since the builder is the gateway's.

With `--egress require` the builder is refused: build steps run on the builder's network, and the gateway cannot put the egress proxy into a gRPC build session the way it injects `buildargs` into a classic build.
With `inject-if-available` the builder daemon gets the proxy variables, so its own image pulls go through the egress gateway; build steps get only what the client passes with `--build-arg`.

## Egress modes

At start the gateway resolves the egress gateway address for each backend and probes it once.
`inject-if-available` (the default) injects `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` into every container it creates when the probe succeeded, and logs one warning per session otherwise.
`require` refuses container creation with `403` while the egress gateway is unreachable, and image builds always.
`off` never injects, for adopters who run their own filtering.
This is the extent of the network control.
`--network host` is denied above, but a raw socket or custom DNS from inside a container is not intercepted.

## Socket paths

Verification of project-relative socket paths is pending; see the implementation plan's Task 1.
Task 12 records the result here.

## Test

```bash
uv run --project tools/container-gateway --group dev pytest
```

Unit tests are table-driven over the policy families and need no backend.
`tests/test_builder_integration.py` (also `-m integration`) drives the `--buildkit` builder end to end with the docker CLI and buildx against a real backend, and skips when none is reachable.
Integration tests (`-m integration`) exercise whichever real backend is installed and auto-skip when none is.
Set `MAGPIE_GATEWAY_IT_BACKEND=podman` (or `docker`) to run them against that backend only; the gateway they start is then given `--backend` to match.

## Caveat — containers only, not a container security boundary

The gateway keeps the agent off the daemon socket and off resources outside its own project's label; it does not harden the container runtime itself.
The runtime remains the real boundary between a container and the VM or host kernel.
A malicious image that escapes its container is not this gateway's problem to solve.
Network filtering is limited to the proxy-variable injection above; raw sockets and DNS from inside a container are not intercepted.

## Limits and residual risks

Known and accepted, in the order you are likely to meet them:

- **An unknown field is refused, so a new daemon feature is unavailable until the gateway learns it.**
  That is the allow-list working as designed; the `403` names the field, which is the signal to add it to `policy_shape.py` (create / exec / update) or to `decisions.py` (build query) with a test.
- **The run directory's trust anchor is `--project` (resolved), or a custom `--run-dir`'s own parent (resolved).**
  A symlink in the ancestor chain above that anchor is the host's own layout — `/tmp` and `/var` are symlinks on macOS, a home directory can sit on a linked volume — and is followed, not refused.
  Below the anchor, every component the gateway itself creates is checked with `lstat`: a symlink, a foreign owner or a group- or world-writable mode there is refused, and the pid file and the daemon log are opened `O_NOFOLLOW` regardless.
- **In a linked worktree of a project that has not adopted Magpie, the run directory's anchor is located from the worktree's `.git` file.**
  The gateway verifies that the git common directory it names is owned by the user and not group- or world-writable, holds `HEAD` and `objects/`, and that its `worktrees/<name>/gitdir` links back to this worktree.
  An agent able to write files can still forge a complete layout of that shape inside directories it can already write, and the check cannot tell it from a real worktree.
  The consequences are bounded: sockets only land where the agent could already create files, they are reachable only if that exact path is allowlisted in settings the agent cannot edit, and container binds stay limited to the worktree's own bind roots.
  To remove the residual risk, pass `--run-dir` explicitly, or adopt Magpie, which puts the run directory in the worktree itself (`.apache-magpie-local/run/`).
- **A writable bind of a checkout root is split, not passed through.**
  The container can write everything that exists below the root except the protected paths, but cannot create or delete entries directly under the root, nor anything under a protected directory such as `.claude/` or `.git`.
  A writable bind of `.claude`, `.git` or any other subdirectory that covers a protected path is still refused.
  Only the listed paths are protected, compared by path and file identity: the target of a symlink inside a protected directory, a hard link to a protected file, a `.claude/worktrees/<name>` created after the request, other files under `.claude/`, and other in-tree files that a tool runs later — a `Makefile`, a git hook directory named by `core.hooksPath` inside the tree — are as writable through a subdirectory bind as they are to the sandboxed shell.
- **A bind source is checked on the host at create and at every start, and re-resolved by the daemon at mount time.**
  A symlink swapped in the short time between the last check and the mount is not caught — the check and the mount are two separate resolutions of the same path, and the gateway holds no lock on the filesystem in between.
  A restart by the daemon itself has no such check, so [a restart policy is refused beside a host-path bind](#what-the-policy-refuses);
  a container created before that rule, or outside the gateway, keeps the policy it has.
- **Images are shared across projects by design.**
  Pull, list, inspect, history, save and build are allowed on any image on the host. Remove and tag require a project label or verified ledger entry. A project can therefore see, and run, an image another project pulled.
- **The Dockerfile of a classic build is not read.**
  It arrives inside the build context, and base images can add instructions of their own, so the gateway checks the build request only.
  What the instructions ask of the daemon, such as fetching an `ADD <url>` or a step's own `--network` on Podman, is up to the daemon.
  Use `--egress require`, which refuses classic builds, where that matters; the [BuildKit builder](#buildkit-builder) grants no host-network entitlement.
- **`/info`, `/version` and `/_ping` return host-level daemon facts** — the daemon's version, its storage driver, the number of containers on the whole host — not a per-project view.
- **Container egress is a friction layer, not a wall.**
  The gateway injects proxy variables; a tool that ignores them, or a raw socket, or DNS, goes straight out. RFC-AI-0004 says the same of the permission layer.
- **Backend discovery happens at start.**
  A Podman machine or Docker Desktop started after the gateway is not picked up until the gateway restarts, which normally means the next session.
- **A BuildKit build is held to the egress proxy only as far as the client passes it.**
  The builder's own pulls use the proxy, but build steps run on the builder's network with whatever `--build-arg` the client sends, so `--egress require` refuses the builder.
  A build step can also use what the client forwards into the build session, such as `--ssh default` with the agent's SSH socket; the client-side rules for `--ssh` and `--allow` are not part of the gateway.
- **A bare relative build-output value with no leading `.`, `~` or `/` (`-o outdir`) is indistinguishable from an image reference and passes**, since it is resolved against the daemon's own working directory, not a path the agent chose.
