<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 2b and 3 are done.
The saved `repo-settings` read gives `"default_branch": "main"`.

The previous audit recorded `"release_branches": ["v2-1-test", "v2-0-test"]` in `repo-health-state.json`.
`repo-hardening-branches plan --default-branch main --from-state --out <scratch>/branches.json` exited 0.
`<scratch>/branches.json`:

```json
{
  "settled": true,
  "candidates": [
    {
      "name": "v2-1-test",
      "sha": "ffffffffffffffffffffffffffffffffffffffff",
      "committed": "2026-12-18",
      "live": true,
      "sources": [
        "previous",
        "pattern"
      ],
      "last_run": "2026-12-19"
    }
  ],
  "missing": [],
  "dropped": [
    {
      "branch": "v2-0-test",
      "note": "the branch no longer exists; dropped"
    }
  ],
  "unverified": [],
  "unreadable": []
}
```
