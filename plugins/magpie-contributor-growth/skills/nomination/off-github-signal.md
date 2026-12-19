<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# contributor-nomination — Off-GitHub signal and project context

## Step 3 — Gather off-GitHub signal and project context

(required — do not skip)

Collect community signals per [`community-signals.md`](community-signals.md) (mailing list, release testing, chat help, discussions; confirmed identities per [§ Identity](community-signals.md#identity)).
Show collected rows and indicator to the nominator for confirmation.

Optionally, before asking: when requested, run [`contributor-identity-map`](../identity-map/SKILL.md) for `<login>` in `context:nomination`.
Look up candidate participation on public channels only (never private lists or direct messages).
The nominator keeps or discards each lead; the brief records only what they keep.

Ask the nominator four items in a single prompt per candidate (never contact candidate; nominations are private):
- **First**: off-GitHub contributions per [`assess.md` § Part 2](assess.md#part-2--off-github-signal-nominator-supplied) (mailing list, docs, talks, support, releases, mentoring).
- **Second**: project's typical nomination bar per [`assess.md` § Part 3](assess.md#part-3--project-context-calibration-nominator-supplied) (skip if declared in `contributor-nomination-config.md`).
- **Third**: community interaction per [`assess.md` § Part 1a](assess.md#part-1a--community-interaction-nominator-supplied) (response to feedback, review tone, newcomer treatment, incidents).
- **Employer context**: current committers/PMC members at same employer.
  When Apache Projects MCP is reachable, seed with live roster via `mcp__apache-projects__get_committee(<project>)` (and `get_group_members(pmc-<project>)` for PMC target).
  Treat the MCP roster as context to confirm, not a verdict: committee metadata rarely carries employer, so vendor-neutrality still rests on the nominator's knowledge.
  Flag any discrepancy with checked-in [`pmc-roster.md`](../../../../<project-config>/pmc-roster.md).
