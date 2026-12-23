<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-06 · Restrict write deploy keys

A branch accepting direct pushes must never reach a write deploy key.

## Why it matters

**What it is.** A deploy key with write access is held only in an environment that branches accepting direct pushes cannot use.

**What it protects.** What the key can push to, often a branch that publishes.

**If you skip it.** Anyone who can push to an unprotected branch can run a workflow there that pushes with the key, past the rules the key is allowed to bypass.

**Before you turn it on.** Workflows that use the key must run in its environment, and so only from the reviewed branches that environment allows.
The key's owner has to confirm which environment holds each key, and an admin reviews or replaces keys whose placement nobody can confirm.
<!-- asf-only -->
Under the ASF profile key changes go to INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **GitHub API** Identify write-enabled deploy keys and ask the owner to map each to its environment by name.
  Compare deployment policies with branch rules and leave any unconfirmed mapping UNKNOWN.

**Pitfall** A key title and a secret name can match even when another environment also holds a copy.

## Change routes

- `self-admin` Propose API restrictions on the environment and have an admin review the deploy keys.
- `delegated` Draft an admin request to confirm key placement and restrict the environment to reviewed branches.
- `asf` Propose the environment policy in `.asf.yaml` and draft an INFRA ticket for key changes.
