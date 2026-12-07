<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — defense-in-depth trackers

## Defense-in-depth trackers — hardening without a CVE

An **open** tracker labelled `defense-in-depth` was kept open by [`security-issue-invalidate`](../issue-invalidate/defense-in-depth.md) (its `fix` mode) as no-CVE hardening work:
the team decided the report is real hardening outside the Security Model, to be fixed in a public PR, with no CVE and no advisory.
A **closed** one is finished: sync proposes nothing for it.

Write `{number, state, labels, fix_pr: {state, url}}` (the fix PR from Step 1b: `OPEN`, `MERGED`, `CLOSED` or `NONE`) and run `<sm> hardening`.
It prints `defense_in_depth`, the `process_step`, the `label_add` / `label_remove` to propose, the `pr_with_fix` value, `six_field_check` (always `false` here), the `forbidden_steps` and the `next_step`:

| Fix PR | Propose | Next step |
|---|---|---|
| none yet | nothing on the labels | `security-issue-fix <N>` writes the public hardening PR |
| open | `pr created`; record the PR in *PR with the fix*, as usual | wait for review |
| merged | swap `pr created` → `pr merged`, **without** the six-field CVE check and without any fill-fields comment | `security-issue-invalidate <N> as defense-in-depth close`: the landed close, `completed` |
| closed unmerged | remove `pr created` | ask whether another PR follows (`security-issue-fix <N>`) |

**Never propose a CVE or advisory step on it**, whatever the signals say:
no [`security-cve-allocate`](../cve-allocate/SKILL.md), no CVE JSON regeneration or push ([`cve-regen-push.md`](cve-regen-push.md)), no release gate (`fix released`), no release-manager advisory hand-off ([`release-manager-comments.md`](release-manager-comments.md)), and no CVE allocation link in the recap.
If the team now wants a CVE after all, that is a re-triage (`security-issue-triage --retriage`), not a sync proposal.

Everything else runs as usual: the reporter thread, the assignee, the scope label, the board column and the status rollup.
In the bulk state summary such a tracker lists under *Hardening in progress*, never under the CVE groups.
