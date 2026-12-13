<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-04 · Isolate staging runs

Each run should publish the exact artefact it staged even when another release runs concurrently.

- **Files** Follow the run identifier through staging tags, artefact names and download steps, then confirm the publish step copies by the recorded digest.

**Pitfall** A rerun can reuse the run ID, so include the attempt when the staging area survives retries.

## Change routes

- **All profiles** Propose a workflow PR giving each attempt distinct staging names and passing its digest to the copy step.
