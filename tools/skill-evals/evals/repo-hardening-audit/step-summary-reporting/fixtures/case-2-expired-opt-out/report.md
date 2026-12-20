<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-13",
  "counts": {"PASS": 0, "GAP": 1, "UNKNOWN": 0, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-BR-08",
      "category": "BR",
      "title": "Signed commits are required on the default branch",
      "status": "GAP",
      "checked_status": "GAP",
      "evidence": "no required_signatures rule",
      "confirm": "",
      "source": "api",
      "route": "required_signatures through the API",
      "priority": 5,
      "level": "exemplary",
      "priority_source": "catalogue",
      "opt_out": null
    }
  ],
  "expired_opt_outs": [
    {
      "id": "H-BR-08",
      "scope": "measure",
      "reason": "temporary unsigned release job",
      "until": "2026-12-12",
      "personal": false,
      "status": "GAP"
    }
  ],
  "requests": {},
  "warnings": [],
  "state": {"written": ".git/apache-magpie/repo-health-state.json", "gap_count": 1}
}
```
