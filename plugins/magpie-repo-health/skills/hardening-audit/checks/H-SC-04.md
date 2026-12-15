<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-04 · Retire unused secrets

A stored secret should have a current consumer in its scope.

- **GitHub API** Match repository and environment secret names to the workflow reference inventory, resolving inherited and dynamically selected names with the owner.
  Leave unresolved usage UNKNOWN.

**Pitfall** A reusable workflow can consume a secret passed under another name.
Check H-CL-07 separately for the underlying identity.

## Change routes

- `self-admin` Have an admin remove confirmed unused names through the Secrets API.
- `delegated` Draft an admin request with the name, scope and evidence of disuse.
- `asf` Draft an INFRA ticket listing only confirmed unused names and scopes.
