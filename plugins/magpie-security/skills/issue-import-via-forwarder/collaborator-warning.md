<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-via-forwarder — the collaborator warning

From Step 1, when `detect` prints `collaborator_warning: true`. Self-check before proceeding: the `From:` of a relay message is the broker, not the reporter.
If the matched adapter's `From:` regex unexpectedly matches the project's own collaborator list (e.g. a security-team member's personal address landed in a relay-shaped thread), `detect` prints `collaborator_warning: true`:
surface a *"this looks like a relay-shaped message from a project collaborator; double-check before routing"* warning in the recap.
The parent decides whether the warning blocks confirmation; this skill only records it.
