<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-14 · Disable PR creation and approval by Actions

The repository should withhold PR creation and approval from its workflow token.

## Why it matters

**What it is.** A repository setting that stops the workflow token from creating or approving pull requests.

**What it protects.** Your review rule, whose approvals should come from people.

**If you skip it.** A workflow, or code that has taken over one of its steps, can approve a pull request with the workflow token, so an approval your branch rule counts may come from no person at all.

**Before you turn it on.** Workflows that open pull requests with the default token, such as version-bump or release-note bots, stop working until they use a GitHub App or another token.
An admin changes the setting, together with H-WF-01's read-only default, since one setting call covers both.
<!-- asf-only -->
Under the ASF profile the setting is changed by INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **GitHub API** Confirm `can_approve_pull_request_reviews` is explicitly false in `actions-workflow-permissions`.

**Pitfall** The read-only token default is a separate setting.
A missing approval field leaves this check UNKNOWN.

## Change routes

- `self-admin` The vetted API operation also makes the default token read-only (H-WF-01).
  Propose both changes for approval together only when neither is opted out.
- `delegated` Draft an admin request to turn off the combined creation and approval option.
- `asf` Draft an INFRA ticket for the Actions creation and approval setting.
