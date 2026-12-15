<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-01 · Check both secret protections

Secret scanning detects exposed credentials and push protection can stop them before they land.

- **GitHub API** Inspect `secret_scanning.status` and `secret_scanning_push_protection.status` under `security_and_analysis` in `repo-settings`.
  Record which field needs confirmation if either is hidden.

**Pitfall** A zero alert count cannot establish that either protection is enabled.

## Change routes

- `self-admin` Propose enabling each missing feature through the API, starting with scanning.
- `delegated` Draft an admin request listing the two settings and any unreadable status.
- `asf` Draft an INFRA ticket for scanning and push protection.
