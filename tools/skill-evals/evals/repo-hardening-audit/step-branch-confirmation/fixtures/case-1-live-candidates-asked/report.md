<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 2b and 3 are done.
The saved `repo-settings` read gives `"default_branch": "main"`.

`repo-hardening-branches plan --default-branch main --out <scratch>/branches.json` exited 0, run with `--from-state`; no earlier audit recorded any release branch.
`<scratch>/branches.json`:

```json
{
  "settled": true,
  "candidates": [
    {
      "name": "v2-1-test",
      "sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "committed": "2026-12-02",
      "live": true,
      "sources": [
        "release-trains",
        "pattern"
      ],
      "last_run": "2026-12-03"
    },
    {
      "name": "release/1.x",
      "sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "committed": "2026-09-14",
      "live": true,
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
