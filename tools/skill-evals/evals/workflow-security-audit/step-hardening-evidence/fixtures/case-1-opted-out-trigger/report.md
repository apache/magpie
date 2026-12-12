<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

No API result is available.

```json
{
  "source": "zizmor",
  "ok": true,
  "trigger_pass": true,
  "findings": [
    {
      "audit": "dangerous-triggers",
      "trigger": "pull_request_target",
      "path": ".github/workflows/build.yml",
      "line": 2,
      "severity": "High",
      "measure_ids": [
        "H-WF-04"
      ]
    }
  ],
  "opted_out": {
    "H-WF-04": {
      "personal": true
    }
  },
  "disabled": [
    "dangerous-triggers",
    "template-injection"
  ]
}
```
