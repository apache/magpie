<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `asf`; the upstream repository is `apache/example`.
Steps 4 to 6 completed; Step 3b covered `main` and `v2-1-test`.
The read of the default branch's files from upstream failed, so Step 4 passed `--default-branch main` without its `--branch-root`.

The H-ASF-06 record in `<scratch>/hardening-files.json`:

```json
{
  "id": "H-ASF-06",
  "status": "PASS",
  "evidence": "no action relies on a '*' allowlist entry on the covered branches; the default branch (main) was judged from the loc",
  "asf_report_notes": [
    "the default branch (main) was judged from the local checkout, not from its upstream copy: no comment drafted",
    "#703: comments not fully read, no comment drafted"
  ],
  "asf_report": []
}
```
