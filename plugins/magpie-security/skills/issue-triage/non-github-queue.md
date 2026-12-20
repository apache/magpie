<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — Step 1 reads on a non-GitHub tracker

Read from [`SKILL.md` Step 1](SKILL.md#step-1--resolve-selector-to-a-concrete-tracker-list) when `tracker.platform` is not `github`.

Where the read runs through vetted-ops (a non-GitHub tracker, per [`tracker-backend.md`](tracker-backend.md)), the queue is
`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-triage issue-list-label open "<label>"`
and the CVE selector `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-triage issue-search "<CVE-ID>"`.
A refusal naming the caller is a missing grant: stop and tell the user which one to add, never borrow another skill's caller.
