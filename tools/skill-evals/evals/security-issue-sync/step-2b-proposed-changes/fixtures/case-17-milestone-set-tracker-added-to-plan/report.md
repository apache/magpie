<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Observed tracker state

**Tracker:** example-org/example-tracker#1010
**Current labels:** security issue, core, needs triage
**Current milestone:** (none)
**Current assignee:** (none)

## Gathered state from Step 1

**PR with the fix:** example-org/example-project#4711 (OPEN, not yet merged), milestone Example Project 3.0.0
**PR author:** some-contributor (collaborator)
**Scope:** core, the PR's milestone wins: Example Project 3.0.0

**Existing milestones on example-org/example-tracker:**
- Example Project 3.0.0 (EXISTS)

**Process step:** 6 (assessed, no CVE allocated yet)

## Release-plan store

**`<project-config>/project.md`:** `release_plans.backend: github-wiki`

**`release-plan-get 3.0.0`:**

```json
{"plan": "3.0.0", "url": "https://github.com/example-org/example-tracker/wiki/release-plan-3.0.0", "block_hash": "89b5b2a849544fa0d6320b84c4c0c94384fcf83bc5307c17e30f139dc59fd531", "cut_date": "2026-12-15", "release_manager": "plan-manager", "trackers": [1001, 1003]}
```

**`<sm> release-plan-add`** with `{"plan": {"cut_date": "2026-12-15", "release_manager": "plan-manager", "trackers": [1001, 1003]}, "tracker": 1010}`:

~~~json
{"ok": true, "changed": true, "trackers": [1001, 1003, 1010], "block": "```release-plan\ncut_date: 2026-12-15\nrelease_manager: plan-manager\ntrackers: 1001, 1003, 1010\n```\n"}
~~~

Produce the numbered proposal for this tracker.
