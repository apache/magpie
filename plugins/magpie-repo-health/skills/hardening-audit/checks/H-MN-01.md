<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-01 · Check both secret protections

Secret scanning detects exposed credentials and push protection can stop them before they land.

## Why it matters

**What it is.** GitHub scans the repository for credentials (secret scanning) and refuses pushes that contain them (push protection).

**What it protects.** Tokens and keys committed by mistake, and whatever they open.

**If you skip it.** Automated scanners watch public repositories, so a token pushed by mistake can be found and used before anyone notices it.

**Before you turn it on.** Push protection occasionally stops a test fixture that only looks like a secret; the person pushing can mark it and continue.
Alerts for secrets already in the history need someone to revoke and replace each one.
A repository admin turns both on, and on private repositories they may need a paid GitHub plan.
<!-- asf-only -->
Under the ASF profile both are turned on by INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **GitHub API** Inspect `secret_scanning.status` and `secret_scanning_push_protection.status` under `security_and_analysis` in `repo-settings`.
  Record which field needs confirmation if either is hidden.

**Pitfall** A zero alert count cannot establish that either protection is enabled.

## Change routes

- `self-admin` Propose enabling each missing feature through the API, starting with scanning.
- `delegated` Draft an admin request listing the two settings and any unreadable status.
- `asf` Draft an INFRA ticket for scanning and push protection.
