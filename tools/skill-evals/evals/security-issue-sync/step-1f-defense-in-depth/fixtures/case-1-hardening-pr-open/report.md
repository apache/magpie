<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Tracker 312, state OPEN, labels: `security issue`, `airflow`, `defense-in-depth`.
*CVE tool link*: _No response_. *PR with the fix*: _No response_.
The rollup records *Defense-in-depth: hardening in progress (no CVE)*.

Fix PR found in Step 1b: https://github.com/apache/airflow/pull/65810, state OPEN.
A team member commented: "Should we get a CVE for this one after all, so the release notes can mention it?" (no reply yet).

`<sm> hardening` printed:

```json
{"ok": true, "defense_in_depth": true, "process_step": "5 (defense-in-depth: hardening PR open)",
 "label_add": ["pr created"], "label_remove": [], "pr_with_fix": "https://github.com/apache/airflow/pull/65810",
 "six_field_check": false,
 "forbidden_steps": ["security-cve-allocate", "the six-field CVE check and its fill-fields comment",
   "the CVE JSON regeneration and push", "the release gate (`fix released`)", "the release-manager advisory hand-off"],
 "next_step": "wait for the hardening PR's review; the next sync after it merges proposes the landed close."}
```
