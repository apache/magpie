<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-03 · Use federated cloud login

Only the job that exchanges an OIDC token needs `id-token: write`.

- **Files** Locate the login action, check its full SHA and job permissions, and trace credential inputs by name for stored cloud keys.

**Pitfall** A federated login can coexist with a fallback key in another step.
The provider's trust and key inventory are separate H-CL checks.

## Change routes

- **All profiles** Propose a workflow PR pinning the login, narrowing the token grant and removing static credential references.
