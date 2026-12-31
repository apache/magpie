<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Agent identity](#agent-identity)
  - [Prerequisites](#prerequisites)
  - [Lifecycle](#lifecycle)
  - [Adapter protocol, version 1](#adapter-protocol-version-1)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Agent identity

**Capability:** contract:agent-identity

**Kind:** interface

**Vendor:** agnostic

An organisation can attribute a call to one person and one instance acting for that person.
The organisation supplies the adapter, authenticates the person and keeps the instance records.
Magpie supplies the hooks. There is no default provider.
With `MAGPIE_AGENT_INSTANCE` unset, tools neither look up an adapter nor send attribution data.

## Prerequisites

- **Runtime:** Python 3.14+ with [vetted-ops](../vetted-ops/README.md) installed on the trusted host.
- **CLIs:** The host launcher calls the Python module directly.
- For the supplied Unix client, an owner-only directory `~/.config/apache-magpie/agent-identity/`
  (mode `0700`) and an account-owned Unix stream socket `adapter.sock` inside it.
  The home is the account database entry. No project file, environment path or adapter command selects it.
- **Credentials / auth:** Keep provider credentials under `~/.config/apache-magpie/<adapter>/`, inaccessible to sandboxed agents.
  The adapter owns authentication and declares any external destinations to the operator.
- **Network:** The client talks only to the local socket.

## Lifecycle

A trusted harness invokes the hook once at session start and once per new sub-agent or worktree.
Run from a trusted host directory with a protected uv cache. Replace `/opt/magpie` with the trusted framework installation path.

```sh
MAGPIE_AGENT_INSTANCE=$(uv run --project /opt/magpie/tools/vetted-ops python -I -m vetted_ops.identity_cli session) || exit 1
export MAGPIE_AGENT_INSTANCE
# In a child launch context, before starting the sub-agent:
(
  MAGPIE_AGENT_INSTANCE=$(uv run --project /opt/magpie/tools/vetted-ops python -I -m vetted_ops.identity_cli subagent) || exit 1
  export MAGPIE_AGENT_INSTANCE
  # Start the child and its own gateway here.
)
```

Use `uv run --project /opt/magpie/tools/vetted-ops python -I -m vetted_ops.identity_cli worktree` in the same way for a worktree.
Propagate the resulting ID to that instance's trusted dispatchers and dedicated gateway.
Do not put it in the repository. A child must inherit the parent's ID at registration.
Only the new opaque instance ID goes to standard output. Registration failure exits nonzero.

The ID is a correlation key. It confers no authority.
The adapter must authenticate its local peer, bind it to the individual and launch context,
refuse unknown, expired or unrelated IDs and prevent cross-principal parent links.
Use a trusted supervisor for enforcement. A caller can unset or change an environment variable.
Protect the socket and its parent directories from sandbox reads and writes.
Do not give the agent direct access to the adapter.

## Adapter protocol, version 1

One UTF-8 JSON object per line, one exchange per connection.
The client uses a two-second socket timeout and accepts at most 8192 bytes including the newline.
Return `{"ok":false}` to refuse. Unavailable adapters and invalid responses fail closed when enabled.
IDs are opaque ASCII strings matching `[a-zA-Z0-9][a-zA-Z0-9._:@-]{0,127}`.

On `session`, `subagent` or `worktree`, issue and record a fresh ID before replying.
A session has a null parent. Record the stable individual principal from the identity provider,
the instance ID, kind and parent. A child keeps its parent's principal and gets its own ID.

```json
{"version":1,"event":"subagent","parent_id":"s1"}
{"ok":true,"principal_id":"p42","instance_id":"s2","parent_id":"s1"}
```

On `dispatch` or `egress`, resolve the registered instance and record the association.
Echo the instance ID with its principal. The adapter receives no prompt, body, path, query or command arguments.

```json
{"version":1,"event":"dispatch","instance_id":"s2","operation":"osv-get-vuln","audience":"https://inventory.example:443"}
{"ok":true,"principal_id":"p42","instance_id":"s2"}
```

- **Dispatch** runs after catalogue validation, including for Git, cloud and individual batch entries.
  Previews that only print a command skip the hook. Procedure and wiki previews still read remote
  state, and approved Git previews can query the forge, so those bind the instance before execution.
  A resumable batch stops at a refused entry. Cloud plans check every read before
  opening the provider session, so a refusal stops the whole plan.
  Subprocess operations send a null audience and get no credential.
  Only a native HTTPS read can receive an optional `credential` object.
  The adapter must limit this to explicitly approved internal services and bind the assertion to the
  person, instance, exact HTTPS origin including port, operation and expiry.
  The fields are `audience`, `operation`, `expires_at` (Unix seconds, at most 300 seconds ahead)
  and `token` (1–4096 ASCII letters, digits or `._~-`).
  The dispatcher checks scope and expiry and adds `X-Magpie-Identity` only to the original request.
  The recipient must verify the assertion. Keep existing authentication and human approval checks.
- **Egress** runs once per allowed upstream connection in the Magpie egress gateway.
  The operation is `connect` or `http` with an audience such as `connect://internal.example:443`.
  The gateway leaves TLS content untouched and never forwards an adapter credential.
  For a trusted local HTTP relay only, the adapter can return `"relay":"http://127.0.0.1:9123"`
  matching the exact destination. The gateway supplies `X-Magpie-Principal` and `X-Magpie-Instance`
  after removing client-supplied identity headers. Use a dedicated, isolated listener and relay per instance.
  Treat these headers as attribution only. The relay must authenticate its peer and must not forward
  the headers to arbitrary destinations.

The host must leave the feature disabled on shared proxies and on runtimes that cannot isolate peers.
No provider, credential store, remote telemetry collector or automatic harness installation ships here.
