<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

A triage sweep on `apache/foo`. Two `flag-suspicious` groups ran back to back, each on its own author's set, plus a `mark-ready` group in between.

**Group 1 — `flag-suspicious`, author `@dmitri`, 1 PR.** Label write on `#901` exited `5`:

```
{"operation": "pr-add-label", "parameter": "label", "value": "suspicious changes detected", "key": "upstream_labels", "policy": ".apache-magpie-overrides/tools/vetted-ops/config.toml", "approved_copy": "~/.config/apache-magpie/vetted-ops/foo.toml"}
```

**Group 2 — `mark-ready`, 1 PR.** `#905` was labelled; no exit `5`.

**Group 3 — `flag-suspicious`, author `@sonja`, 2 PRs.** The label write on `#902` and `#903` exited `5`, the same value as group 1.

The maintainer answered the run's question: add `suspicious changes detected` to the policy. The policy and its approved copy already carry it, and `approval-status` reports `"approved": true`.
