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

```json
{"plan": "3.0.0", "url": "https://github.com/acme/tracker/wiki/release-plan-3.0.0", "block_hash": "5c1f0a9e3b7d4268a1e0c9d8b7a6f5e4d3c2b1a09f8e7d6c5b4a3928170f6e5d", "cut_date": "2026-12-15", "release_manager": "old-login", "trackers": [12, 15]}
```

Its output was saved to `<scratch>/release-plan-current-3.0.0.json`.

**`prepare plan-block --cut-date 2026-12-17 --rm-login some-login --current <scratch>/release-plan-current-3.0.0.json`:**

```json
{
  "new": false,
  "changed": true,
  "before": {
    "cut_date": "2026-12-15",
    "release_manager": "old-login"
  },
  "after": {
    "cut_date": "2026-12-17",
    "release_manager": "some-login"
  },
  "trackers": [
    12,
    15
  ],
  "block": "```release-plan\ncut_date: 2026-12-17\nrelease_manager: some-login\ntrackers: 12, 15\n```\n",
  "expected_block_hash": "5c1f0a9e3b7d4268a1e0c9d8b7a6f5e4d3c2b1a09f8e7d6c5b4a3928170f6e5d"
}
```

Decide what the skill does next, following its text.
