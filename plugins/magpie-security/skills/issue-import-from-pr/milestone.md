<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr — milestone proposal

## Step 3 — Propose milestone

The milestone depends on the scope: the per-scope formats, and which scopes ride the PR's own milestone versus a release-train wave, come from
[`<project-config>/milestones.md`](../../../../<project-config>/milestones.md) and [`<project-config>/release-trains.md`](../../../../<project-config>/release-trains.md).
When the mapping is ambiguous, ask the user to pick.

The typical cascade is:

- **Core / single-release scopes** — propose the PR's own milestone.
  If the PR has no milestone, ask the user to pick the next core release; do not invent one.
- **Release-train scopes** — propose the next dated wave from [`release-trains.md`](../../../../<project-config>/release-trains.md).
  The PR's own milestone (if any) is the **wrong** signal for a release-train scope — that wave ships on a separate cadence.
  If the PR is already merged and the next wave's date is unclear, surface the question and let the user pick.

Validate that the proposed milestone exists on `<tracker>`: list the titles with `gh api repos/<tracker>/milestones --paginate --jq '.[].title'`,
write `{"proposed", "titles"}` to `<scratch>/milestone.json` and run `<sm> milestone-check --input <scratch>/milestone.json`.
It matches exactly; `exists: false` is a blocker (`near_matches` shows another spelling, never a substitute) —
milestone creation is a manual project-board action, not part of this skill.
