<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-07 · Separate building from publishing

The build has a read-only token and no secrets, and the publisher transfers the resulting artefact by digest without executing project code.

- **Files** Follow permissions, secret references, artefact identifiers and commands across the two jobs, including called workflows.

**Pitfall** A publish step that rebuilds a package may run project hooks with the publisher's credentials.

## Change routes

- **All profiles** Propose a workflow PR that builds once and gives only the digest-verified transfer job publishing access.
