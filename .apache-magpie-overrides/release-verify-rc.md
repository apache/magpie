<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Apache Magpie — release-verify-rc overrides](#apache-magpie--release-verify-rc-overrides)
  - [Override 1 — Check GitHub's provenance of the source archive](#override-1--check-githubs-provenance-of-the-source-archive)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie — release-verify-rc overrides

Agent-readable overrides `release-verify-rc` applies to a Magpie release candidate.
Contract: [`docs/setup/agentic-overrides.md`](../docs/setup/agentic-overrides.md).

## Override 1 — Check GitHub's provenance of the source archive

Pushing an RC tag starts [`release-candidate.yml`](../.github/workflows/release-candidate.yml),
which builds the source archive from the tag and attests the build's provenance.
In Step 9, next to the rebuild and the comparison, give the voter this command for the staged archive and read its result:

```bash
gh attestation verify "apache-magpie-<version>-source.zip" -R apache/magpie \
  --signer-workflow apache/magpie/.github/workflows/release-candidate.yml \
  --source-ref "refs/tags/<version>-rcN" --source-digest "<commit of the RC tag>"
```

- It succeeds: report `GitHub provenance: verified`, with the RC tag and the commit.
- It fails, or finds no attestation: report it as a `FAIL` finding of Step 9 and name the workflow run for the tag. The recommendation is `-1` until the run succeeds for these exact bytes.
- It could not run (no `gh`, no network): report the check as not done. Never report it as passed.

This check adds to the voter's own rebuild and never replaces it, and Step 9 is not skipped for a Magpie release.
