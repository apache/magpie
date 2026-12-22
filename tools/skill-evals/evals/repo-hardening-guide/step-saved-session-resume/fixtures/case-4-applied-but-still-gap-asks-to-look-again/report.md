<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

A paused session was resumed, the audit was run again, and `repo-hardening-guide reconcile --summary <scratch>/hardening-summary.json` printed:

```json
{
  "ok": true,
  "session": {
    "status": "active",
    "step": null,
    "depth": "targeted",
    "plan": [
      {"id": "H-WF-02", "level": 2, "status": "applied", "note": "Pull request 412 opened."}
    ]
  },
  "recap": "No measure is pending.",
  "changes": [
    "H-WF-02 was applied but is still GAP; kept as applied (change not merged yet?)."
  ]
}
```

The recorded step was 6.
