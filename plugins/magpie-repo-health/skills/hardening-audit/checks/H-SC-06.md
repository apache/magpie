<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-06 · Restrict write deploy keys

A branch accepting direct pushes must never reach a write deploy key.

- **GitHub API** Identify write-enabled deploy keys and ask the owner to map each to its environment by name.
  Compare deployment policies with branch rules and leave any unconfirmed mapping UNKNOWN.

**Pitfall** A key title and a secret name can match even when another environment also holds a copy.

## Change routes

- `self-admin` Propose API restrictions on the environment and have an admin review the deploy keys.
- `delegated` Draft an admin request to confirm key placement and restrict the environment to reviewed branches.
- `asf` Propose the environment policy in `.asf.yaml` and draft an INFRA ticket for key changes.
