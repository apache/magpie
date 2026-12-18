<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The schema-1 audit summary has profile `delegated`, `admin_contact` is
`#repository-admins`, and this GAP row is selected:

```json
{
  "id": "H-MN-01",
  "category": "MN",
  "title": "Secret scanning and push protection are enabled",
  "status": "GAP",
  "checked_status": "GAP",
  "evidence": "secret scanning is disabled",
  "confirm": "",
  "source": "api",
  "route": "Draft a request to the repository admins to enable secret scanning and push protection",
  "priority": 1,
  "level": "critical",
  "priority_source": "catalogue",
  "opt_out": null
}
```

No request has been sent.
