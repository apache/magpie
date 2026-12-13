<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-04 · Verify release distribution

Consumers should be able to verify the official artefacts against the project's published signing keys.

- **External** Check the release on `dist.apache.org` for signatures and checksums, verify the signer against the project `KEYS` file and check ATR registration where trusted publishing is used.

**Pitfall** A locally trusted signing key can still be missing from the project's published key list.

## Change routes

- `asf` Have the release manager correct the distribution or key list under the ASF release process and review any ATR registration.
