<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-05 · Match required checks to emitted names

Every required status context must be produced by the workflows that run on the protected branch.

- **Files** Compare the `required_status_checks` contexts and checks in `.asf.yaml` with the displayed job names after matrix expansion and any reusable workflow prefix.

**Pitfall** A job ID can differ from its displayed name, leaving a required check permanently pending.

## Change routes

- `asf` Correct the names in an `.asf.yaml` PR or draft an INFRA ticket if the stale requirement already blocks that PR.
