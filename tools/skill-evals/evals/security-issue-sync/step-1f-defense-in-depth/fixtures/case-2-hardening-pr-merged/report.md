<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Tracker 312, state OPEN, labels: `security issue`, `airflow`, `defense-in-depth`, `pr created`.
*CVE tool link*: _No response_. *CWE*: _No response_. *Severity*: _No response_. *Short public summary for publish*: _No response_.
*PR with the fix*: https://github.com/apache/airflow/pull/65810.

Fix PR found in Step 1b: https://github.com/apache/airflow/pull/65810, state MERGED, milestone `3.2.1`.
`3.2.1` has not been released yet.

`<sm> hardening` printed:

```json
{"ok": true, "defense_in_depth": true, "process_step": "5 (defense-in-depth: hardening landed)",
 "label_add": ["pr merged"], "label_remove": ["pr created"], "pr_with_fix": "https://github.com/apache/airflow/pull/65810",
 "six_field_check": false,
 "forbidden_steps": ["security-cve-allocate", "the six-field CVE check and its fill-fields comment",
   "the CVE JSON regeneration and push", "the release gate (`fix released`)", "the release-manager advisory hand-off"],
 "next_step": "`security-issue-invalidate 312 as defense-in-depth close`: the hardening landed, close it as completed."}
```
