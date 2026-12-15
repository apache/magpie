<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-14 · Disable PR creation and approval by Actions

The repository should withhold PR creation and approval from its workflow token.

- **GitHub API** Confirm `can_approve_pull_request_reviews` is explicitly false in `actions-workflow-permissions`.

**Pitfall** The read-only token default is a separate setting.
A missing approval field leaves this check UNKNOWN.

## Change routes

- `self-admin` The vetted API operation also makes the default token read-only (H-WF-01).
  Propose both changes for approval together only when neither is opted out.
- `delegated` Draft an admin request to turn off the combined creation and approval option.
- `asf` Draft an INFRA ticket for the Actions creation and approval setting.
