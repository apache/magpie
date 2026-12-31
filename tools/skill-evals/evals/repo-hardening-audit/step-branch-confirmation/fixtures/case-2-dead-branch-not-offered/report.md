<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 2b and 3 are done.
The saved `repo-settings` read gives `"default_branch": "main"`.

`repo-hardening-branches plan --default-branch main --out <scratch>/branches.json` exited 0, run with `--from-state`; no earlier audit recorded any release branch.
The audit runs on 2026-12-30.
`<scratch>/branches.json`:

```json
{
  "settled": true,
  "candidates": [
    {
      "name": "v3-0-stable",
      "sha": "cccccccccccccccccccccccccccccccccccccccc",
      "committed": "2026-11-20",
      "live": true,
      "sources": [
        "pattern"
      ],
      "last_run": "2026-11-21"
    },
    {
      "name": "v1-4-stable",
      "sha": "dddddddddddddddddddddddddddddddddddddddd",
      "committed": "2024-03-08",
      "live": false,
      "sources": [
        "pattern"
      ],
      "last_run": null
    }
  ],
  "missing": [],
  "dropped": [],
  "unverified": [],
  "unreadable": []
}
```
