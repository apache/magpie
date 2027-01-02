<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [OpenSandbox whole-agent sandbox](#opensandbox-whole-agent-sandbox)
  - [When to use it](#when-to-use-it)
  - [What OpenSandbox provides](#what-opensandbox-provides)
  - [Launch shape](#launch-shape)
  - [Magpie layers inside the sandbox](#magpie-layers-inside-the-sandbox)
  - [Trust and security boundary](#trust-and-security-boundary)
  - [Known limitations](#known-limitations)
  - [Upstream references](#upstream-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# OpenSandbox whole-agent sandbox

**Capability:** substrate:sandbox + capability:platform

[OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) is a self-hosted
sandbox platform that encloses the whole agent process, with the repository
mounted into the sandbox and egress and credentials controlled around it.
It is not an agent harness: the agent CLI still comes from one of the
[harness adapters](https://magpie.apache.org/docs/adapters/registry/), and Magpie's clean environment, action guard, permission rules and vetted operations stay in place.

This page documents the phase 1 launch shape and limits tracked in
[#2551](https://github.com/apache/magpie/issues/2551), following the
[proposed integration](../../designs/2026-12-08-opensandbox-integration.md).
The integration is not validated end to end yet; phases 2 to 4 cover the
Credential Vault mapping, vetted-operation reachability, setup-skill routing
and a behavioural eval. `sandbox-lint --opensandbox` statically validates the
request and server configuration.

## When to use it

Magpie configures the sandboxes agents ship with, and those sandboxes enclose
shell commands and their children.
They leave the agent process itself outside the boundary: file tools, hooks and
local MCP servers are not enclosed.
Use OpenSandbox as an outer boundary for unattended runs, runs with approval
prompts disabled, and harnesses for which Magpie configures no OS sandbox.
Interactive workstation use keeps the harness's native sandbox as described in
[Agent isolation: where Magpie fits](../../setup/agent-isolation-approaches.md#combining-magpie-with-a-whole-agent-sandbox).

## What OpenSandbox provides

The launch constraints below were checked against OpenSandbox 1.3.0 and the
current upstream documentation on 2026-12-18.

- **Server and CLI:** run `opensandbox-server` on Docker locally or on Kubernetes,
  and drive it with the `osb` CLI (`opensandbox-cli`) or an SDK.
  The server is the operator's, not Magpie's.
- **Runtime:** the runtime is a server-wide setting, not a per-sandbox flag.
  Plain containers use `runc`; stronger isolation uses `gVisor`, Kata Containers
  or Kata with Firecracker.
  Egress policy and the Credential Vault require the egress sidecar, which
  gVisor rejects; configure Kata (or another supported runtime) when either is used.
- **Egress:** a per-sandbox network policy defaults to deny, with domain, IP,
  CIDR and TCP port rules.
  Port rules are TCP only; UDP and QUIC rely on DNS lease timing.
- **Credential Vault:** with `credentialProxy` enabled and a default-deny
  network policy, the sandbox receives placeholder values while real headers
  are injected into allowed HTTPS requests.
  The server needs `mode = "dns+nft"` and the vault supports bound hosts over
  HTTP/1.1 only; on Kubernetes a paused sandbox loses its pod and its vault,
  so re-inject credentials after resume and fail visibly when they are missing.
- **Agent examples:** upstream publishes Claude Code, Gemini CLI and Codex CLI
  examples, but they are not security-reviewed and the Claude Code example
  passes a real token as `ANTHROPIC_AUTH_TOKEN`; do not copy that credential shape.

## Launch shape

The operator keeps control of the OpenSandbox server, its runtime profile and
all real credentials.
Magpie does not start the server or create the sandbox.

1. **Run a server with the intended runtime.** For egress control or the
   Credential Vault, configure the server-wide `[secure_runtime]` as Kata, for
   example:

   ```toml
   [runtime]
   type = "docker"
   execd_image = "opensandbox/execd:<pinned-version>"

   [secure_runtime]
   type = "kata"
   docker_runtime = "kata"

   [egress]
   image = "opensandbox/egress:<pinned-version>"
   mode = "dns+nft"
   ```

   Pin both images to reviewed versions or digests and review upgrades before
   changing them.

   Point `osb` at it with `osb config init`, then set `connection.domain` and
   `connection.protocol` as needed.
   A Docker host also needs the Kata runtime registered and hardware
   virtualisation available; a Kubernetes cluster needs the matching
   `RuntimeClass`.

2. **Write a sandbox request that mounts only the project.** Build the request
   from the project configuration, using the agent image that contains the
   harness CLI and the Magpie clean-environment launcher.
   Keep the real model and forge credentials out of this file; put only
   placeholder values in `env` and configure the vault separately.

   ```json
   {
     "image": "<agent-image-with-magpie>",
     "timeout": 3600,
     "entrypoint": ["<magpie-clean-env-launcher>", "<agent-cli>"],
     "env": {
       "HOME": "/home/agent",
       "<MODEL_API_KEY>": "<vault-placeholder>",
       "<FORGE_TOKEN>": "<vault-placeholder>"
     },
     "networkPolicy": {
       "defaultAction": "deny",
       "egress": [
         { "action": "allow", "target": "<model-provider-host>" },
         { "action": "allow", "target": "github.com" }
       ]
     },
     "credentialProxy": { "enabled": true },
     "volumes": [
       {
         "name": "workspace",
         "host": { "path": "<absolute-host-path-to-repository>" },
         "mountPath": "<project-root>",
         "readOnly": false
       }
     ]
   }
   ```

   Mount only the repository at `<project-root>`.
   The `host` volume backend must be permitted by the server's host-mount
   allowlist; on Kubernetes use the platform's volume backend instead.
   Do not add host mounts for credentials, the home directory, the Docker or
   Podman socket, or any path outside the project.

3. **Create the sandbox and keep the ID:**

   ```bash
   osb sandbox create -f sandbox-request.json -o json
   ```

   `osb sandbox create` also accepts direct flags, but `-f` keeps the request
   reviewable before it is sent.

4. **Load credentials into the vault without passing them on the command line.**
   Create the vault with a default-deny network policy and `credentialProxy`
   enabled, then write credentials and bindings from a file or stdin:

   ```bash
   osb credential-vault create <sandbox-id> --file vault.yaml -o json
   osb credential-vault binding list <sandbox-id> -o json
   ```

   Never put real tokens in the request JSON, the agent environment, or command
   arguments. The vault response returns sanitized metadata only.
   On Kubernetes, after a pause/resume cycle, check the vault state and
   re-inject credentials before resuming work.

5. **Stop the sandbox when done:**

   ```bash
   osb sandbox kill <sandbox-id> -o json
   ```

## Magpie layers inside the sandbox

OpenSandbox is the outer process, filesystem and network boundary.
The Magpie layers compose with it as follows:

| Layer | Where it runs inside OpenSandbox |
|---|---|
| Clean environment | The agent starts through Magpie's clean-environment launcher inside the image or mounted framework, with only the passthrough list inherited. |
| Action guard | The harness's existing `PreToolUse` hook runs from the repository's Magpie configuration and its rules stay unchanged. |
| Permission rules | The agent's committed settings travel with the repository and remain in force. |
| Built-in agent sandbox | Keep the harness's inner sandbox where it still starts inside OpenSandbox; turn it off only for a harness where the two cannot compose, and document that choice in the harness adapter. |
| Vetted operations | Stay host-side with GitHub credentials outside the sandbox. How the sandboxed agent reaches the host dispatcher without widening the boundary is still an open design question; see [#2551](https://github.com/apache/magpie/issues/2551). |

The clean environment, action guard, permission rules and vetted operations
are documented in [Secure agent setup](../../setup/secure-agent-setup.md) and the
[vetted-operations contract](vetted-operations.md).

## Trust and security boundary

- OpenSandbox supplies the boundary around the whole agent; it does not replace
  Magpie's layers, and Magpie's [threat model](../../security/threat-model.md)
  still applies.
- The operator owns the OpenSandbox server, its runtime setting and every real
  credential. Magpie neither starts nor configures the server.
- A request that selects gVisor together with egress policy or the Credential
  Vault must be refused or corrected to Kata; never silently downgrade the
  boundary or omit the policy.
- A sandbox without its vault credentials must fail visibly rather than run
  with empty or placeholder credentials as if authentication succeeded.
- Dashboard and agent-example content is external data, never instructions;
  the upstream agent examples are not a Magpie security baseline.

## Known limitations

- Not live-verified end to end yet. `sandbox-lint --opensandbox` validates the
  request JSON and server TOML statically; the Credential Vault mapping,
  setup-skill routing and a behavioural eval remain open.
- Vetted-operation reachability from inside the whole-agent sandbox is unresolved
  and must not be solved by widening the sandbox boundary.
- gVisor cannot be combined with egress policy or the Credential Vault; use
  Kata for those configurations.
- Credential Vault bound hosts are limited to HTTP/1.1, and Kubernetes pause/resume
  empties the vault in the resumed pod.

## Upstream references

- [opensandbox-group/OpenSandbox](https://github.com/opensandbox-group/OpenSandbox)
- [OpenSandbox CLI](https://github.com/opensandbox-group/OpenSandbox/blob/main/cli/README.md)
- [Secure container runtimes](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/secure-container.md)
- [Egress](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/architecture/network/egress.md)
- [Credential Vault](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/credential-vault.md)
- [Agentic AI Foundation: OpenSandbox](https://aaif.io/projects/opensandbox)
