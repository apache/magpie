<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Apache Magpie — release-vote-draft overrides](#apache-magpie--release-vote-draft-overrides)
  - [Override 1 — Name the checks a `+1` depends on](#override-1--name-the-checks-a-1-depends-on)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie — release-vote-draft overrides

Agent-readable overrides `release-vote-draft` applies to a Magpie `[VOTE]`.
Contract: [`docs/setup/agentic-overrides.md`](../docs/setup/agentic-overrides.md).

## Override 1 — Name the checks a `+1` depends on

Before drafting, check that the [`release-candidate`](../.github/workflows/release-candidate.yml) run for the RC tag succeeded.
If it failed or is still running, stop and say so: voters could not verify the provenance.

In the rendered body, add this block at the end of the *How to verify* section, and show it to the release manager with the rest of the text:

```text
Please vote +1 only if all of these pass for you:

1. the RC tag's signature, against KEYS
2. the archive's signature, against KEYS, and its sha512
3. GitHub's provenance of the archive (gh attestation verify)
4. your own rebuild from the RC tag: repro-archive compare says "identical"

The commands are on the manual verification page linked above.
```
