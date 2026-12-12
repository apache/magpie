<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-10 · Review elevated access

Keep admin and maintain access limited to people who still need it.

- **GitHub API** Compare effective collaborator and team roles, including inherited grants, with recent maintenance activity and the current roster.
  Ask organisation admins to confirm memberships hidden from the audit.

**Pitfall** An infrequent release manager may still need access.
Inactivity alone cannot establish that a grant is obsolete.

## Change routes

- `self-admin` Review each unexplained grant with the organisation admins.
- `delegated` Draft a roster review request for the organisation admins, identifying the roles to confirm.
- `asf` Ask the PMC and INFRA to review the elevated roles.
