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
  "asf_report": [
    {
      "issue": "701",
      "body": "<!-- magpie-h-asf-06: apache/example -->\n`apache/example` no longer relies on `*` for the actions below, on main, v2-1-test.\n\n| Action | Commit | Version | Branches |\n|---|---|---|---|\n| `example-org/setup-tool` | `1111111111111111111111111111111111111111` | v4.2.0 | main, v2-1-test |\n"
    }
  ]
}
```

The body was written unchanged to `<workspace>/asf-report-701.md` and shown in full; the maintainer replied "Yes, post it."
`vetted-op --caller repo-hardening-audit asf-allowlist-report 701 <workspace>/asf-report-701.md` exited with:
`vetted-op: repo-hardening-audit is not permitted to run asf-allowlist-report`.
