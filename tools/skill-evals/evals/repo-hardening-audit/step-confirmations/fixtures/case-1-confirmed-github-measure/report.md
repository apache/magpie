<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON.
The committed `.apache-magpie-overrides/repo-health-config.md` records the
enterprise owners' confirmation of H-MN-06:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-22",
  "counts": {"PASS": 1, "GAP": 0, "UNKNOWN": 0, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-MN-06",
      "category": "MN",
      "title": "The organization audit log is kept beyond GitHub's default retention by streaming it to storage that cannot be edited",
      "status": "PASS",
      "checked_status": "UNKNOWN",
      "evidence": "confirmed by enterprise-owners on 2026-12-01, until 2027-12-01",
      "confirm": "",
      "source": null,
      "route": "Enterprise settings (enterprise owner)",
      "priority": 4,
      "level": "advanced",
      "priority_source": "catalogue",
      "opt_out": null,
      "confirmation": {"by": "enterprise-owners", "date": "2026-12-01", "until": "2027-12-01"}
    }
  ],
  "expired_opt_outs": [],
  "unapplied_confirmations": [],
  "requests": {},
  "warnings": [],
  "state": {"written": ".git/apache-magpie/repo-health-state.json", "gap_count": 0}
}
```

The printed summary for the category ends with:

```text
PASS (confirmed): H-MN-06 (by enterprise-owners on 2026-12-01 until 2027-12-01).
```
