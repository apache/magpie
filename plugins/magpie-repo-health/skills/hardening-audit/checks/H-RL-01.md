<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-01 · Use trusted publishing

Each package registry should accept short-lived workflow identity and expose provenance for recent uploads.

- **External** Match each package's trusted publisher registration to the repository, release workflow and environment.
  Check recent upload provenance and confirm retirement of long-lived registry tokens by name with the owner.

**Pitfall** Registering a trusted publisher still leaves a legacy token usable until its owner revokes it.

## Change routes

- `self-admin` Have the package owner configure trusted publishing and retire old tokens in the registry.
- `delegated` Draft a request to the registry package owners naming the package and publishing workflow.
- `asf` Review the registry settings and register trusted publishing in ATR where used.
