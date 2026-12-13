<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-05 · Give readers read-only credentials

Jobs that only fetch packages or data should have no way to publish with the same credential.

- **Files** Identify read-only jobs and follow their credential references through login actions and reusable workflows.
- **GitHub API** Match the referenced names to the repository or environment inventory and confirm the declared scopes with the issuer or owner.

**Pitfall** A secret named `PULL_ONLY` does not prove its scope.
If only the name is visible, the grant remains UNKNOWN.

## Change routes

- `self-admin` Have an admin provision a read-only grant and replace the credential via the Secrets API.
- `delegated` Draft an admin request identifying the job and the minimum read scope.
- `asf` Draft an INFRA ticket for a read-only replacement in the affected environment.
