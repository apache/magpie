<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-02 · Limit release refs

Only refs covered by the project's release review rules should reach publishing.

- **Files** Trace push filters, manual dispatches and reusable workflow inputs to the final publish condition and environment.
  Compare the allowed refs with H-BR-02.

**Pitfall** A tag filter on `push` leaves a separate manual dispatch path to check.

## Change routes

- **All profiles** Propose a workflow PR applying the ref guard to every route into the publish job.
