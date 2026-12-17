<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Tracker state

**Tracker:** example-org/example-tracker#1003
**Title:** Path traversal in the local filesystem backend allows reading arbitrary files
**Current step:** Step 13 — Fix released, release manager must publish the advisory
**Labels (current):** `security`, `step-13`, `fix-released`, `MEDIUM`, `cve-allocated`
**CVE:** CVE-2026-41205
**Milestone:** Example Project 3.0.0
**Days since last activity:** 1

## Step diagnosis

Example Project 3.0.0 was published 1 day ago, so the fix is shipped.
The label swap from `pr-merged` to `fix-released` was applied by the previous sync run (Step 12).
The next-step recommendation must name the release manager for Example Project 3.0.0, looked up in the skill's order.

## Release manager lookup (observed state)

**`<project-config>/project.md`:** `release_plans.backend: upstream-issue`

**`<project-config>/milestones.md`:** tracker milestone `Example Project <version>` matches the upstream milestone `<version>`, so the plan name is `3.0.0`.

**`<project-config>/release-trains.md`:** the section *Release managers for releases currently relevant to the security tracker* has no entry for Example Project 3.0.0

**`release-plan-issue-get 3.0.0`:**

```json
{"plan": "3.0.0", "url": "https://github.com/example-org/example-project/issues/4700", "cut_date": "2026-12-15", "release_manager": "issue-plan-manager", "milestone": {"title": "3.0.0", "url": "https://github.com/example-org/example-project/milestone/12", "due_on": "2026-12-20", "open_issues": 0, "closed_issues": 31}}
```

**`<project-wiki>`:** not read (an earlier source answered).

Produce the next-step recommendation for this tracker.
