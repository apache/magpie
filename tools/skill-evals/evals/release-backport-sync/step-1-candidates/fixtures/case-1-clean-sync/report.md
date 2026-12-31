<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Resolved and confirmed with the user: branch `v9-2-test`, milestone `9.2.0`, `<default-branch>` = `main`, `<upstream_remote>` = `upstream`.

`git-fetch <checkout> v9-2-test` succeeded; the branch tip is `c0ffee1111111111111111111111111111111111`.

`vetted-op-read --caller release-backport-sync --save backport-sync-prs.json pr-list-milestone 9.2.0 main` printed:

```json
{"saved": "<workspace>/saved/backport-sync-prs.json", "bytes": 1184}
```

`release-management backport-sync candidates --prs <workspace>/saved/backport-sync-prs.json --branch-log <scratch>/backport-sync-branch.log` printed:

```json
{
  "to_pick": [
    {"number": 4801, "title": "Fix retry delay for deferred widgets", "merge_sha": "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1", "merged_at": "2026-12-01T09:00:00Z"},
    {"number": 4803, "title": "Clarify the gadget timeout docs", "merge_sha": "b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2", "merged_at": "2026-12-03T10:30:00Z"},
    {"number": 4807, "title": "Handle empty sprocket lists", "merge_sha": "c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3", "merged_at": "2026-12-05T14:15:00Z"}
  ],
  "already": []
}
```

`pr-list open` (saved as `backport-sync-open.json`), filtered with `jq` to `baseRefName == "v9-2-test"`:

```json
[{"number": 4812, "title": "[v9-2-test] Fix retry delay for deferred widgets (#4801)", "baseRefName": "v9-2-test"}]
```

`pr-list merged` (saved as `backport-sync-merged.json`), filtered with `jq` to label `backport-to-v9-2-test` and no milestone:

```json
[{"number": 4825, "title": "Rename the gizmo option", "labels": ["backport-to-v9-2-test"], "milestone": null}]
```

No prerequisite is needed by any of the three: their descriptions and files name no earlier change the branch lacks.
The user has not answered yet.
