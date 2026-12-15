<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-05 · Match session length to job duration

A CI session should cover the longest job that uses it without outliving the work unnecessarily.

- **External** Compare each identity's effective session limit in seconds and its source with the longest required job duration, including retries within that session.

**Pitfall** Raising a workflow timeout first can leave the job running after its credentials expire.

## Change routes

- **All profiles** Draft the limit change in the infrastructure code that defines the identity.
  Confirm the new limit is in effect before the workflow relies on it.
