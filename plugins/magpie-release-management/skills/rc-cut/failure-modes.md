<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — failure modes

Load the file for the case that fired:

- Step 0 blocked: [`classifications/blocked-prep-pr.md`](classifications/blocked-prep-pr.md), [`blocked-tag-exists.md`](classifications/blocked-tag-exists.md),
  [`blocked-archive-unreviewed.md`](classifications/blocked-archive-unreviewed.md), [`blocked-signing-mode.md`](classifications/blocked-signing-mode.md),
  [`blocked-config.md`](classifications/blocked-config.md) (missing `release-build.md`, prohibited digest, empty fingerprint).
- A render refused: [`classifications/refused.md`](classifications/refused.md).
- Step 2b reported `content-identical`, `differs` or `DIFFERS`: [`classifications/self-check-failed.md`](classifications/self-check-failed.md).
