<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-02 · Bind trust to one repository and environment

Each login should identify the intended issuer, audience, repository, owner and deployment environment.

- **External** Inspect the normalised trust conditions for every allowed subject and audience.
  Check numeric repository and owner IDs wherever the provider can match them.

**Pitfall** A precise condition in one trust statement leaves any broader alternative in effect.

## Change routes

- **All profiles** Draft the trust change where the identity is declared, in the access layer for plan and apply or the workload layer for publishing.
