<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON.
The audit does not run the cloud evaluator yet, so H-CL-13 reaches the report
as UNKNOWN, checked outside the repository.
The maintainer says the project's own administrators run its AWS account and
the CloudTrail trail in it; no other team runs the account or its logging, and
the account is not a member of an organization:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-22",
  "counts": {"PASS": 0, "GAP": 0, "UNKNOWN": 1, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-CL-13",
      "category": "CL",
      "title": "Every cloud account, project or subscription that CI or the maintainers use records administrative, write and identity operations in all regions",
      "status": "UNKNOWN",
      "checked_status": "UNKNOWN",
      "evidence": "checked outside the repository and its settings; confirm it with whoever runs it",
      "confirm": "AWS: a multi-region CloudTrail trail that logs read and write management events, with log file validation on and KMS events not excluded. Google Cloud: the effective audit configuration, to confirm no exclusion drops the Admin Activity and System Event logs. Azure: a diagnostic setting on the subscription's activity log that sends every category to storage",
      "source": null,
      "route": "Infrastructure code",
      "priority": 3,
      "level": "standard",
      "priority_source": "catalogue",
      "opt_out": null,
      "confirmation": null
    }
  ],
  "expired_opt_outs": [],
  "unapplied_confirmations": [],
  "requests": {},
  "warnings": [],
  "state": {"written": ".git/apache-magpie/repo-health-state.json", "gap_count": 0}
}
```
