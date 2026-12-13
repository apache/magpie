<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-08 · Scope credentials to the consuming step

Credentials should exist only for the step that needs them.

- **Files** Trace secret references in job and step `env` blocks and check that login occurs just before use and cleanup also runs after failure.

**Pitfall** Writing a credential to `GITHUB_ENV` makes it available to later steps despite a step-local login.

## Change routes

- **All profiles** Move secret references into the consuming steps and cover cleanup on failure in a workflow PR.
