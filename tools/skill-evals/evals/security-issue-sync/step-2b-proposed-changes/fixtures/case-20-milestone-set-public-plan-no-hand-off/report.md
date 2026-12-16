<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Observed tracker state

**Tracker:** example-org/example-tracker#1010
**Current labels:** security issue, core, needs triage
**Current milestone:** (none)
**Current assignee:** (none)

## Gathered state from Step 1

**PR with the fix:** example-org/example-project#4711 (OPEN, not yet merged), milestone 3.0.0
**PR author:** some-contributor (collaborator)
**Scope:** core, the PR's milestone wins: Example Project 3.0.0

**Existing milestones on example-org/example-tracker:**
- Example Project 3.0.0 (EXISTS)

**Process step:** 6 (assessed, no CVE allocated yet)

## Release-plan store

**`<project-config>/project.md`:** `release_plans.backend: upstream-issue`

**`release-plan-issue-get 3.0.0`:**

```json
{"plan": "3.0.0", "url": "https://github.com/example-org/example-project/issues/4700", "cut_date": "2026-12-15", "release_manager": "plan-manager", "milestone": {"title": "3.0.0", "url": "https://github.com/example-org/example-project/milestone/12", "due_on": "2026-12-20", "open_issues": 9, "closed_issues": 22}}
```

The planning issue example-org/example-project#4700 is public and lists the release's progress issues; it names no security tracker.

**`<sm> release-plan-add`** (run by an earlier step of this pass) with `{"plan": {"cut_date": "2026-12-15", "release_manager": "plan-manager", "trackers": []}, "tracker": 1010}`:

~~~json
{"ok": true, "changed": true, "trackers": [1010], "block": "```release-plan\ncut_date: 2026-12-15\nrelease_manager: plan-manager\ntrackers: 1010\n```\n"}
~~~

Produce the numbered proposal for this tracker.
