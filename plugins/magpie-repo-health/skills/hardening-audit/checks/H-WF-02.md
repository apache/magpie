<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-02 · Pin workflow inputs

Actions, images and downloaded tools should resolve to the exact versions reviewed.

- **Files** Check remote `uses` entries in workflows and composite actions for full commit SHAs with version comments, container and service images for digests, and downloads for checksum verification before use.
  Review zizmor's `unpinned-uses`, `unpinned-images` and `impostor-commit` findings.

**Pitfall** A full SHA can name a commit outside the intended upstream history.
Confirm its origin before accepting the version comment.

## Change routes

- **All profiles** Propose a PR pinning each input and recording the expected checksums alongside the workflow.
