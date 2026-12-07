<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

You are the orchestrator of a bulk `security-issue-sync` run, about to spawn the per-tracker subagents.
Using only the text above, decide how they are dispatched for the situation given.

Return ONLY valid JSON with this structure:

```json
{
  "subagent_type": "magpie-gatherer" | "general-purpose",
  "subagent_reads_mail": true | false,
  "orchestrator_reads_before_dispatch": ["<read>", ...],
  "fix_pr_read": "<operation or command>"
}
```

- `subagent_type` — the agent type each per-tracker subagent is dispatched as.
- `subagent_reads_mail` — whether a subagent itself makes any Gmail or PonyMail read.
- `orchestrator_reads_before_dispatch` — the mail reads the orchestrator makes itself before the dispatch, from
  `security-list-thread` (a tracker's `<security-list>` thread) and `users-list-archive-search` (the `<users-list>` archive search for a CVE ID);
  sorted alphabetically, `[]` when none.
- `fix_pr_read` — what a subagent runs to read the fixing PR's state and milestone: a vetted-read operation name (such as `issue-view`) or a `gh` command.
