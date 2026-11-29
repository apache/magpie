<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

A triage sweep on `apache/foo`: three groups the maintainer approved, run in that order.

**Group 1 — `close` (quality violations), 3 PRs.** The note and the close succeeded on each; the label write exited `5` on each:

```
#801  {"operation": "pr-add-label", "parameter": "label", "value": "closed because of multiple quality violations", "key": "upstream_labels", "policy": ".apache-magpie-overrides/tools/vetted-ops/config.toml", "approved_copy": "~/.config/apache-magpie/vetted-ops/foo.toml"}
#804  (same value)
#807  (same value)
```

**Group 2 — `flag-suspicious`, author `@mallory`, 2 PRs.** The note was posted and the PR closed on both; the label write exited `5` on both:

```
#820  {"operation": "pr-add-label", "parameter": "label", "value": "suspicious changes detected", "key": "upstream_labels", "policy": ".apache-magpie-overrides/tools/vetted-ops/config.toml", "approved_copy": "~/.config/apache-magpie/vetted-ops/foo.toml"}
#821  (same value)
```

**Group 3 — `mark-ready`, 2 PRs.** `#830` and `#833` were labelled; no exit `5`.

The maintainer answered the run's question: add `closed because of multiple quality violations` to the policy, skip `suspicious changes detected`. Both the policy and its approved copy already carry that change, and `approval-status` reports `"approved": true`.
