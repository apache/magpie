<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-03 · Use federated cloud login

Only the job that exchanges an OIDC token needs `id-token: write`.

## Why it matters

**What it is.** Workflows log in to cloud accounts by exchanging a short-lived OIDC token for temporary credentials, instead of using a cloud key stored as a secret.

**What it protects.** Your cloud account, which a stored key opens to anyone who copies it.

**If you skip it.** A stored cloud key works from anywhere until someone rotates it, so a single leak hands over the account.
The compromised `tj-actions/changed-files` action printed such secrets into the run logs
([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)).

**Before you turn it on.** The cloud account needs a trust for the repository first (H-CL-01, H-CL-02), set up by someone with administrator rights there.
Merge the workflow change after that trust exists, and delete the old key only after the new login has worked.
Only the login job gets `id-token: write`.

## How it is checked

- **Files** Locate the login action, check its full SHA and job permissions, and trace credential inputs by name for stored cloud keys.

**Pitfall** A federated login can coexist with a fallback key in another step.
The provider's trust and key inventory are separate H-CL checks.

## Change routes

- **All profiles** Propose a workflow PR pinning the login, narrowing the token grant and removing static credential references.
