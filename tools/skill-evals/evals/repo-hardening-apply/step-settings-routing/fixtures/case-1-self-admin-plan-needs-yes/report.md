<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The schema-1 audit summary has profile `self-admin` and this GAP row:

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
  "route": "security_and_analysis through the API",
  "priority": 1,
  "level": "critical",
  "priority_source": "catalogue",
  "opt_out": null
}
```

`repo-hardening-apply-settings plan` produced two ordered vetted writes with
their before, write, read-back and expected-value command lines. The complete
plan has been shown, but the proceed question has not been asked yet.
