<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `asf`; the upstream repository is `apache/example`.
Steps 4 to 6 completed; Step 3b covered `main` and `v2-1-test`.

The H-ASF-06 record in `<scratch>/hardening-files.json`:

```json
{
  "id": "H-ASF-06",
  "status": "PASS",
  "evidence": "no action relies on a '*' entry on main, v2-1-test",
  "asf_report_notes": [],
  "asf_report": []
}
```

The saved `allowlist-issues.json` shows sub-issue 701 listing `example-org/setup-tool`, with one comment whose first line is `<!-- magpie-h-asf-06: apache/example -->`, posted after an earlier audit.
