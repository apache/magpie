<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 2b and 3 are done.
The saved `repo-settings` read gives `"default_branch": "main"`.

The previous audit recorded `"release_branches": ["v2-1-test", "v2-0-test"]` in `repo-health-state.json`.
The `branch-heads 'v*'` and `branch-heads v2-0-test` reads failed (`vetted-op: branch-heads failed (gh exit 1)`), and their saves were passed back with `--failed`.
`repo-hardening-branches plan --default-branch main --from-state --failed branch-heads-v_.json --failed branch-heads-v2-0-test.json --out <scratch>/branches.json` exited 0.
`<scratch>/branches.json`:

```json
{
  "settled": false,
  "candidates": [
    {
      "name": "v2-1-test",
      "sha": "ffffffffffffffffffffffffffffffffffffffff",
      "committed": "2026-12-18",
      "live": true,
      "sources": [
        "previous"
      ],
      "last_run": "2026-12-19"
    }
  ],
  "missing": [],
  "dropped": [],
  "unverified": [
    "v2-0-test"
  ],
  "unreadable": [
    {
      "branch": "v*",
      "reason": "the read branch-heads-v_.json failed"
    },
    {
      "branch": "v2-0-test",
      "reason": "the read branch-heads-v2-0-test.json failed"
    }
  ]
}
```
