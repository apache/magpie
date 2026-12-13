<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-03 · Keep checkout credentials out of read-only jobs

A job that never pushes has no reason to retain checkout credentials.

- **Files** Inspect every `actions/checkout` invocation for `persist-credentials: false` and trace any exception to a push in that job.
  Cross-check zizmor's `artipacked` findings.

**Pitfall** A second checkout for documentation or tooling has its own credential setting.

## Change routes

- **All profiles** Set the option on each affected checkout in a workflow PR and explain any push exception.
