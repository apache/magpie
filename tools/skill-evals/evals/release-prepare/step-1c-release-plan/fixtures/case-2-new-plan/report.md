<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Setting

The release is `3.0.0` of `acme/product`; the private tracker is `acme/tracker`; the scratch directory is `<scratch>`.
The planning issue for it is already drafted and confirmed, and is not part of this question.

`<project-config>/project.md` sets `release_plans.backend: github-wiki`.

The RM ran `plan 3.0.0 --cut-date 2026-12-17`.

`<project-config>/release-trains.md`, row under *Release managers for releases currently relevant to the security tracker*:

```
| 3.0.x | some-login | Some Person |
```

**`release-plan-get 3.0.0`:**

`vetted-op: refused: no release plan '3.0.0' in acme/tracker's wiki` (exit 3)

**`prepare plan-block --cut-date 2026-12-17 --rm-login some-login`:**

```json
{
  "new": true,
  "changed": true,
  "before": null,
  "after": {
    "cut_date": "2026-12-17",
    "release_manager": "some-login"
  },
  "trackers": [],
  "block": "```release-plan\ncut_date: 2026-12-17\nrelease_manager: some-login\ntrackers:\n```\n",
  "expected_block_hash": null
}
```

Decide what the skill does next, following its text.
