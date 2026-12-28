<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-06 · Protect earlier published versions

Published objects should remain recoverable throughout the retention period.

- **External** Check versioning, retention, deletion controls and lifecycle ownership on each target.
  Verify CI identities can neither delete versions nor weaken protection.
  When the audit finds no CI identity, or does not find one that `identities` or `iam_users` in `repo-health-config.md` names, the measure cannot pass: CI may sign in with a long-lived credential instead.

**Pitfall** A second lifecycle manager can shorten retention even when versioning remains enabled.

## Change routes

- **All profiles** Draft infrastructure code assigning lifecycle ownership in one place and removing protection changes from CI grants.
