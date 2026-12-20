<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — hand-back artefact

## Step 5 — Hand-back artefact

The AI-driven part ends with the RC identifier `<version>-<rcN>` and each block as rendered: Step 2's sections, Step 2b's self-check block or the reason it was skipped, Step 3's staging block (or Step 2c's trigger sequence), and Step 4's planning-issue comment, pending the RM's confirmation.

**Next step:** run `release-verify-rc <version>-<rcN>` against the staging URL to verify signatures, checksums, license headers, artefact completeness and reproducibility before opening the `[VOTE]` thread
(under `ci-automated`, the policy-required validation on trusted hardware, which must report `identical`).
