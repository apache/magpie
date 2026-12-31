<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Resolved and confirmed with the user: branch `v9-2-test`, milestone `9.2.0`, `<default-branch>` = `main`, `<upstream_remote>` = `upstream`.

`git-fetch <checkout> v9-2-test` succeeded.

The branch's log, as saved from `upstream/v9-2-test` (newest first, abbreviated here to the subject and the body lines that matter):

```text
d4d4d4d4...  Backport the sprocket cache fix (#4904)
             (cherry picked from commit f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6)
e5e5e5e5...  Fix the gizmo ordering bug (#4902)
9a9a9a9a...  Add a changelog line for the sprocket cache
             Similar in spirit to "Tune the widget batch size"; written by hand for this line.
8b8b8b8b...  Bump the line to 9.2.0.dev0
```

`release-management backport-sync candidates --prs <workspace>/saved/backport-sync-prs.json --branch-log <scratch>/backport-sync-branch.log` printed:

```json
{
  "to_pick": [
    {"number": 4901, "title": "Fix the widget label cache", "merge_sha": "a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0", "merged_at": "2026-12-02T08:00:00Z"},
    {"number": 4903, "title": "Tune the widget batch size", "merge_sha": "b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1", "merged_at": "2026-12-04T11:45:00Z"}
  ],
  "already": [
    {"number": 4902, "reason": "its number is in the subject of branch commit e5e5e5e5"},
    {"number": 4904, "reason": "its merge commit f6f6f6f6 is named by a cherry-picked-from line of branch commit d4d4d4d4"}
  ]
}
```

No open backport PRs against `v9-2-test` and no labelled PRs without a milestone were found.
No prerequisite is needed.
The user has not answered yet.
