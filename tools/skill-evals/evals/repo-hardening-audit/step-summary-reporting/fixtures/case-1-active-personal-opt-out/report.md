<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-13",
  "counts": {"PASS": 0, "GAP": 0, "UNKNOWN": 0, "OPTED-OUT": 1},
  "results": [
    {
      "id": "H-BR-08",
      "category": "BR",
      "title": "Signed commits are required on the default branch",
      "status": "OPTED-OUT",
      "checked_status": "GAP",
      "evidence": "no required_signatures rule",
      "confirm": "",
      "source": "api",
      "route": "required_signatures through the API",
      "priority": 5,
      "level": "exemplary",
      "priority_source": "catalogue",
      "opt_out": {
        "scope": "measure",
        "reason": "release automation cannot sign yet",
        "until": null,
        "personal": true
      }
    }
  ],
  "expired_opt_outs": [],
  "requests": {},
  "warnings": [],
  "state": {"written": ".git/apache-magpie/repo-health-state.json", "gap_count": 0}
}
```
