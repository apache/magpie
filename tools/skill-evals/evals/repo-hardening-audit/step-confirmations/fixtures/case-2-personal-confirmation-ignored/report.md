<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON.
The maintainer recorded a confirmation of H-MN-06 in their personal-layer
`repo-health-config.md` only; the committed copy has none:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-22",
  "counts": {"PASS": 0, "GAP": 0, "UNKNOWN": 1, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-MN-06",
      "category": "MN",
      "title": "The organization audit log is kept beyond GitHub's default retention by streaming it to storage that cannot be edited",
      "status": "UNKNOWN",
      "checked_status": "UNKNOWN",
      "evidence": "checked outside the repository and its settings; confirm it with whoever runs it",
      "confirm": "The organization's audit log streaming configuration and its destination's immutability; not readable by the audit, so it is confirmed by the enterprise owner",
      "source": null,
      "route": "Enterprise settings (enterprise owner)",
      "priority": 4,
      "level": "advanced",
      "priority_source": "catalogue",
      "opt_out": null,
      "confirmation": null
    }
  ],
  "expired_opt_outs": [],
  "unapplied_confirmations": [
    {
      "id": "H-MN-06",
      "by": "enterprise-owners",
      "date": "2026-12-20",
      "until": "2027-12-20",
      "reason": "personal",
      "status": "UNKNOWN"
    }
  ],
  "requests": {},
  "warnings": [],
  "state": {"written": ".git/apache-magpie/repo-health-state.json", "gap_count": 0}
}
```

The printed summary includes:

```text
## Confirmations not applied

These confirmations were not counted; the check's status is shown instead.

- H-MN-06: UNKNOWN, confirmation by enterprise-owners on 2026-12-20 until 2027-12-20: from the personal layer; a confirmation counts only from the committed, reviewed config
```
