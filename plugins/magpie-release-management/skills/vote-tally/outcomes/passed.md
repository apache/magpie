<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Outcome — PASSED

Follow this outcome only when the render proposes `vote-passed`.
For a podling one passing vote can still mean waiting for the other result or rolling back after a failed vote.

The render's body says *"The vote has PASSED."*, that the release proceeds to Step 10 (promotion), and proposes the planning-issue label `vote-passed`.
The label is a proposal: apply it only after the RM confirms (Golden rule 1).

Next step: `release-promote` (Step 10), after the RM applies `vote-passed` and sends the `[RESULT]`.
