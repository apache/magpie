<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-04 · Verify release distribution

Consumers should be able to verify the official artefacts against the project's published signing keys.

## Why it matters

<!-- asf-only -->
**What it is.** Each release on `dist.apache.org` is signed with a key listed in the project's `KEYS` file and has a published checksum.
Where the project uses trusted publishing, it is registered in ATR.

**What it protects.** Users' ability to check that what they downloaded is what the project released.

**If you skip it.** A signature made with a key missing from `KEYS`, or an artefact without a checksum, cannot be checked by users, so a tampered copy from any download source looks no different from the real one.

**Before you turn it on.** Each release manager adds their key to `KEYS` before signing, and every release needs the signing and checksum step.
Corrections to an existing release go through the release manager, under the ASF release process.
<!-- /asf-only -->

## How it is checked

- **External** Check the release on `dist.apache.org` for signatures and checksums, verify the signer against the project `KEYS` file and check ATR registration where trusted publishing is used.

**Pitfall** A locally trusted signing key can still be missing from the project's published key list.

## Change routes

- `asf` Have the release manager correct the distribution or key list under the ASF release process and review any ATR registration.
