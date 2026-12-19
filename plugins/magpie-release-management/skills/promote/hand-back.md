<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-promote — hand-back artefact

## Step 3 — Hand-back artefact

The AI-driven part ends with a hand-back artefact containing:

- **Release identifier** — `<product-name> <version>` (from `<version>-rc<N>`).
- **Staging → release mapping** — the staging URL and target URL, side by side.
- **Backend-shaped promotion command set** — the paste-ready block from Step 2.
- **Nexus lifecycle note** (JVM artefacts only) — which of close, promote or drop still applies, and that the RM performs it ([`nexus-staging.md`](nexus-staging.md)).
- **PMC membership note** — either "RM is on PMC roster, proceed" or the full hand-off note.
- **Proposed label** — `promoted`; reminder to the RM to apply it to the planning issue after the promotion command confirms success.
- **Mirror and announce timing note** — always present (see the mirror note in Step 2).
- **Next steps** — `release-announce-draft` to draft the `[ANNOUNCE]` email and site-bump PR after the `[ANNOUNCE]` timing gate passes;
  then `release-archive-sweep` to move old RC artefacts out of `dist/dev/` (for `release_dist_backend = svnpubsub`);
  then `release-audit-report`.
