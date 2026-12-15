<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-10 · Review the plan and apply separately

Only an approved default-branch run can apply its own saved plan using a separate write identity.

- **Files** Follow the plan artefact through both jobs and verify the same run and commit, the default-branch guard and the absence of a fresh plan at apply time.
- **GitHub API** Check two distinct environments with required reviewers and self-review blocked for apply.
- **External** Verify separate identities, each trusting only its own environment, with read-only access for plan.

**Pitfall** Different environment names give little separation when both identities trust both environments.

## Change routes

- `self-admin` Draft the trust and workflow changes and propose environment protections through the API.
- `delegated` Draft the trust and workflow changes plus an admin request for both environment gates.
- `asf` Draft the trust changes and propose the workflow and `.asf.yaml` environment protections by PR.
