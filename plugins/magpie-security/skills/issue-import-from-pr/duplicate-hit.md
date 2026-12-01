<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr — the duplicate guard found something

From Step 4, after `dup-query --hits <file>`. `truncated: true` (30 hits) means the bare number matches too broadly to rule a duplicate out —
list the hits and ask the user rather than treating the absence of a `pull/<N>` hit as conclusive.

If the search returns a hit (`duplicate: true`):

- Surface the existing tracker(s) to the user with their `link`.
- **Stop** — do not create a duplicate tracker. The user re-invokes `security-issue-sync NNN` to refresh it,
  or, when it is closed and the fix needs re-tracking, invokes this skill again with an explicit `force` argument.
