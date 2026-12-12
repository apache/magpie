<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CC-02 · Give the team access to private reports

Private reporting must be enabled and reachable by the people responsible for triage.

- **GitHub API** Confirm the repository's private vulnerability reporting setting and the project team's access with an authorised admin if either field is unavailable.
  No report contents are needed.

**Pitfall** Seeing the reporting button as a visitor says nothing about who can receive reports.

## Change routes

- `self-admin` Have an admin enable private reporting through the API and verify team access.
- `delegated` Draft an admin request covering both intake and access for the named team.
- `asf` Draft an INFRA ticket for private reporting and the project's access to it.
