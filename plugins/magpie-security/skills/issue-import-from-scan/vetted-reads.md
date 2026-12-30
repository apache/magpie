<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step B reads through vetted-ops

Read from [Step B](SKILL.md#step-b--triage-every-finding-mandatory-reuse-the-existing-machinery) when its reads run through vetted-ops. They use this skill's own caller, never the caller of the skill whose step they reuse.

## The commands

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan --save open-trackers.json issue-list-with-bodies
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan issue-search "<key>"
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan issue-view <N>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan repo-pr-search "<words>"
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan repo-issue-search "<words>"
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan repo-issue-view <N>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan pr-view <PR>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan pr-diff <PR>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan compare <scan-commit> <merge-commit>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan tags <prefix>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan release-list
```

`issue-list-with-bodies` is the open-tracker list (keep the `open` entries), `issue-search` the Step 2a and Step 2.6 searches (no `:` qualifiers: filter the returned `state` and `labels`), and `issue-view` the Step 2a follow-up reads.
For the fixed-since-the-scan check, `repo-pr-search` finds candidate PRs, `pr-view` gives each one's state, files and merge commit, `pr-diff` shows whether it addresses the finding,
and `compare` with the scan's commit as base and the merge commit as head prints `ahead` when the fix landed after the scan.
For the [open-work check](open-work.md), `repo-issue-search` finds the upstream issues and `repo-issue-view` reads one; the PRs come from `repo-pr-search`, `pr-view` and `pr-diff`. Keep the results whose `state` is open.
`tags` (the upstream tags under a prefix) and `release-list` (the GitHub releases) list the final releases for the [release check](../issue-triage/release-check.md);
the per-release checks then run in the local `<upstream>` clone, and a missing grant makes the verdict `unknown`.
