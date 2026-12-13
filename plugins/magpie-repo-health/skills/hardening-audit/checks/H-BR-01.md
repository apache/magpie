<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-01 · Require fresh approval on the default branch

A change needs a PR and at least one approval that still covers the latest push.

- **GitHub API** Combine active rulesets from `ruleset-list` and `ruleset-get` with `branch-protection-get` for the default branch.
  Check the approval count, dismissal of stale reviews, approval by someone other than the last pusher and any bypass of the push or review rules.

**Pitfall** A PR-only bypass can still skip the approvals in that ruleset.
Keep any CI exception in a separate ruleset.

## Change routes

- `self-admin` Propose the pull request rule in an active default-branch ruleset through the API.
- `delegated` Draft a request listing the review options and the bypass actors for the repository admins.
- `asf` Propose a raw `.asf.yaml` review ruleset with no bypass, keeping any Write role exception confined to CI.
