<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON, as it will read once the
audit passes cloud results to the report; it does not yet, so these rows are
the ones the cloud evaluator produces for an organization trail.
The project's AWS account is a member of an organization whose trail, owned
by the management account `111122223333`, records its management events;
no CI role in the project's account can change that trail:

```json
{
  "schema": 1,
  "profile": "self-admin",
  "catalogue_version": "1",
  "today": "2026-12-22",
  "counts": {"PASS": 0, "GAP": 0, "UNKNOWN": 2, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-CL-13",
      "category": "CL",
      "title": "Every cloud account, project or subscription that CI or the maintainers use records administrative, write and identity operations in all regions",
      "status": "UNKNOWN",
      "checked_status": "UNKNOWN",
      "evidence": "managed by 111122223333; confirm with them",
      "confirm": "confirm with 111122223333 that the audit logging meets this measure, then record the confirmation",
      "source": null,
      "route": "Infrastructure code",
      "priority": 3,
      "level": "standard",
      "priority_source": "catalogue",
      "opt_out": null,
      "confirmation": null
    },
    {
      "id": "H-CL-15",
      "category": "CL",
      "title": "The audit logs land in storage that the logged identities cannot change or delete, under a retention period they cannot shorten",
      "status": "UNKNOWN",
      "checked_status": "UNKNOWN",
      "evidence": "managed by 111122223333; confirm with them",
      "confirm": "confirm with 111122223333 that the audit logging meets this measure, then record the confirmation",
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
