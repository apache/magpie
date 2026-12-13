<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-01 · Remove static CI credentials

CI identities authenticate only through the GitHub Actions OIDC issuer.

- **External** Compare each discovered or configured identity's trust with its static credential inventory, using key metadata only.
  Confirm there are no other login paths.

**Pitfall** Discovery by issuer alone misses identities that still use only a static key.

## Change routes

- **All profiles** Draft an infrastructure code change for federated access and coordinate retirement of the old credentials with the cloud administrator.
